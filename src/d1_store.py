"""Cloudflare D1 grid store: the Sheets values API, emulated over SQLite.

Phase 1 of docs/d1_migration_plan.md. `src/sheets.py` routes a call here when
its tab is listed in the D1_TABS environment variable; every caller keeps
speaking A1 ranges and never learns which backend answered. Unset D1_TABS and
nothing in this module runs.

Storage is a grid, not real tables (that is phase 5):

    grid_tabs (tab TEXT PRIMARY KEY)
    grid_rows (tab TEXT, r INTEGER, vals TEXT, PRIMARY KEY (tab, r))

`vals` is a JSON array of strings, trailing "" trimmed. A row with no
non-empty cell is DELETED rather than stored, so MAX(r) is always the last
non-empty row -- append_rows depends on that.

WHAT THIS APPROXIMATES (a proxy, stated as one). It reproduces what the
pipeline reads back from Sheets, not everything Sheets does:
  - Reads return strings, trailing empty cells/rows trimmed, leading and
    interior empty rows kept as [] (Sheets' FORMATTED_VALUE shape).
  - Writes: None skips the cell, "" clears it, True/False -> "TRUE"/"FALSE",
    an integral float -> "5", other numbers -> repr. USER_ENTERED strips one
    leading apostrophe and evaluates NOTHING else: no formulas, dates, number
    formats or "1.50" -> "1.5" coercion. Nothing in the pipeline writes those
    today; grep a tab's writers for them before routing it here.
  - append_rows appends after the last non-empty row. Sheets' table detection
    can differ on a tab with gaps; the pipeline's tabs have none.
  - An update is read-modify-write in two requests. The D1 REST API does not
    promise a batch is atomic, and two writers on one row can race. Workflow
    `concurrency:` groups serialise writers; that is what makes this safe.

Backends (an Executor runs a list of (sql, params) statements, returns one
result per statement):
  - SqliteExecutor: local sqlite3, for the offline suite and as the reference
    the live vertical test compares D1 against.
  - D1HttpExecutor: the D1 REST API. Retry policy mirrors sheets._execute: 429
    always (rejected, never executed); 5xx / transport only when idempotent,
    because an append may have committed before the error surfaced.

Configuration (read when the executor is first needed):
  D1_ACCOUNT_ID + D1_DATABASE_ID + CLOUDFLARE_API_TOKEN -> D1HttpExecutor
  else D1_LOCAL_PATH                                    -> SqliteExecutor(path)
  else                                                  -> RuntimeError
A tab routed to D1 with no backend configured fails closed: it never falls
back to Sheets, which would split one tab's rows across two stores.
"""
from __future__ import annotations

import json
import os
import random
import re
import sqlite3
import time

WRITE_BATCH_ROWS = 34          # same batch contract as sheets.append_rows
MAX_RETRIES = 6
BASE_DELAY_S = 1.0
MAX_DELAY_S = 30.0
_UNBOUNDED = 10 ** 9           # stands in for "to the end of the grid"

SCHEMA_SQL = (
    "CREATE TABLE IF NOT EXISTS grid_tabs (tab TEXT PRIMARY KEY)",
    "CREATE TABLE IF NOT EXISTS grid_rows ("
    "tab TEXT NOT NULL, r INTEGER NOT NULL, vals TEXT NOT NULL, "
    "PRIMARY KEY (tab, r))",
)


class D1Error(RuntimeError):
    """A D1 request failed, or a call asked for something Sheets would refuse
    (unknown tab, values overflowing a bounded range)."""

    def __init__(self, msg: str, status: int | None = None):
        super().__init__(msg)
        self.status = status


# ---------------------------------------------------------------- A1 parsing

_CELL_RE = re.compile(r"^([A-Za-z]*)(\d*)$")
_BARE_A1_RE = re.compile(r"^[A-Za-z]{0,3}\d*(:[A-Za-z]{0,3}\d*)?$")


def col_index(letters: str) -> int:
    """'A' -> 1, 'Z' -> 26, 'AA' -> 27."""
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - 64)
    return n


def split_tab(range_a1: str) -> tuple[str | None, str]:
    """('Tab', 'A2:D') from "'Tab'!A2:D" / "Tab!A2:D"; ('Tab', '') for a whole
    tab named bare; (None, 'A2:D') for a bare range, which Sheets resolves
    against the FIRST sheet -- never a D1 tab."""
    s = range_a1.strip()
    if s.startswith("'"):
        i, name = 1, []
        while i < len(s):
            if s[i] == "'":
                if i + 1 < len(s) and s[i + 1] == "'":
                    name.append("'")
                    i += 2
                    continue
                break
            name.append(s[i])
            i += 1
        rest = s[i + 1:]
        if rest.startswith("!"):
            rest = rest[1:]
        elif rest:
            raise D1Error(f"Unable to parse range: {range_a1}")
        return "".join(name), rest
    if "!" in s:
        tab, rest = s.split("!", 1)
        return tab, rest
    # No '!': a cell reference ("A2", "A2:D", "1:1") or a whole tab ("Queue").
    # Sheets reads a reference against the first sheet; a name needs letters
    # beyond a column reference to be taken as a tab.
    if _BARE_A1_RE.match(s) and (":" in s or any(c.isdigit() for c in s)):
        return None, s
    return s, ""


def tab_of(range_a1: str) -> str | None:
    return split_tab(range_a1)[0]


def parse_box(rest: str) -> tuple[int, int, int | None, int | None, bool]:
    """(r0, c0, r1, c1, single) for the cell part of a range; r1/c1 None =
    unbounded. `single` marks a one-cell range, which Sheets treats as an
    anchor that writes may grow from."""
    if rest == "":
        return 1, 1, None, None, False
    parts = rest.split(":")
    if len(parts) > 2:
        raise D1Error(f"Unable to parse range: {rest}")
    m0 = _CELL_RE.match(parts[0])
    if not m0 or (not m0.group(1) and not m0.group(2)):
        raise D1Error(f"Unable to parse range: {rest}")
    c0 = col_index(m0.group(1)) if m0.group(1) else 1
    r0 = int(m0.group(2)) if m0.group(2) else 1
    if len(parts) == 1:
        if not (m0.group(1) and m0.group(2)):
            raise D1Error(f"Unable to parse range: {rest}")
        return r0, c0, r0, c0, True
    m1 = _CELL_RE.match(parts[1])
    if not m1 or (not m1.group(1) and not m1.group(2)):
        raise D1Error(f"Unable to parse range: {rest}")
    c1 = col_index(m1.group(1)) if m1.group(1) else None
    r1 = int(m1.group(2)) if m1.group(2) else None
    # A:A (no rows) and 1:1 (no columns) need nothing extra: a missing start
    # defaults to 1 and a missing end to unbounded, above.
    if r1 is not None and r1 < r0 or c1 is not None and c1 < c0:
        raise D1Error(f"Range end precedes start: {rest}")
    return r0, c0, r1, c1, False


# ------------------------------------------------------------ value handling

def cell_str(v, user_entered: bool) -> str:
    """The FORMATTED_VALUE string Sheets would hand back for a written value."""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else repr(v)
    s = str(v)
    if user_entered and s.startswith("'"):
        return s[1:]
    return s


def _trim(row: list[str]) -> list[str]:
    end = len(row)
    while end and row[end - 1] == "":
        end -= 1
    return row[:end]


def _shape(rows: dict[int, list[str]], r0: int, c0: int,
           r1: int | None, c1: int | None) -> list[list[str]]:
    """Cut the box out of stored rows and trim it the way Sheets does."""
    if not rows:
        return []
    last = max(rows) if r1 is None else min(r1, max(rows))
    out: list[list[str]] = []
    for r in range(r0, last + 1):
        vals = rows.get(r, [])
        out.append(_trim(vals[c0 - 1: c1] if c1 is not None else vals[c0 - 1:]))
    while out and not out[-1]:
        out.pop()
    return out


# ----------------------------------------------------------------- executors

class SqliteExecutor:
    """Local sqlite3. Each execute() runs in one transaction -- stronger than
    D1's REST batch, which is why it is the reference, not the target."""

    def __init__(self, path: str = ":memory:"):
        self.conn = sqlite3.connect(path)
        self.requests = 0

    def execute(self, stmts, *, idempotent: bool):
        self.requests += 1
        out = []
        with self.conn:
            for sql, params in stmts:
                cur = self.conn.execute(sql, params)
                cols = [d[0] for d in cur.description] if cur.description else []
                rows = [dict(zip(cols, t)) for t in cur.fetchall()]
                changes = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
                out.append({"rows": rows, "changes": changes,
                            "rows_read": len(rows), "rows_written": changes})
        return out


class D1HttpExecutor:
    """The D1 REST API: POST .../d1/database/{db}/query with {"batch": [...]}."""

    def __init__(self, account_id: str, database_id: str, token: str,
                 session=None, sleep=time.sleep):
        import requests  # local: the offline suite never needs it
        self.url = (f"https://api.cloudflare.com/client/v4/accounts/{account_id}"
                    f"/d1/database/{database_id}/query")
        self.session = session or requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {token}",
                                     "Content-Type": "application/json"})
        self.sleep = sleep
        self.requests = 0
        self._transport = (requests.ConnectionError, requests.Timeout)

    def execute(self, stmts, *, idempotent: bool):
        body = {"batch": [{"sql": s, "params": list(p)} for s, p in stmts]}
        delay = BASE_DELAY_S
        for attempt in range(MAX_RETRIES + 1):
            try:
                self.requests += 1
                resp = self.session.post(self.url, json=body, timeout=60)
            except self._transport:
                if not idempotent or attempt == MAX_RETRIES:
                    raise
                self.sleep(min(delay, MAX_DELAY_S) * (0.5 + random.random() * 0.5))
                delay *= 2
                continue
            status = resp.status_code
            retryable = status == 429 or (status >= 500 and idempotent)
            if retryable and attempt < MAX_RETRIES:
                self.sleep(min(delay, MAX_DELAY_S) * (0.5 + random.random() * 0.5))
                delay *= 2
                continue
            try:
                payload = resp.json()
            except ValueError:
                payload = {}
            if status >= 400 or not payload.get("success", False):
                errs = payload.get("errors") or resp.text[:300]
                raise D1Error(f"D1 HTTP {status}: {errs}", status=status)
            results = payload.get("result") or []
            if len(results) != len(stmts):
                raise D1Error(f"D1 returned {len(results)} results for "
                              f"{len(stmts)} statements", status=status)
            out = []
            for res in results:
                meta = res.get("meta") or {}
                out.append({"rows": res.get("results") or [],
                            "changes": int(meta.get("changes") or 0),
                            "rows_read": int(meta.get("rows_read") or 0),
                            "rows_written": int(meta.get("rows_written") or 0)})
            return out
        raise D1Error("unreachable: retry loop exhausted")  # pragma: no cover


# ------------------------------------------------------- module-level wiring

_executor = None
_schema_ready = False
stats = {"requests": 0, "statements": 0, "rows_read": 0, "rows_written": 0}


def reset_stats() -> None:
    stats.update(requests=0, statements=0, rows_read=0, rows_written=0)


def set_executor(executor) -> None:
    """Install a backend (tests, the vertical test). Resets schema bootstrap."""
    global _executor, _schema_ready
    _executor = executor
    _schema_ready = False


def executor_from_env():
    acct = os.environ.get("D1_ACCOUNT_ID", "").strip()
    db = os.environ.get("D1_DATABASE_ID", "").strip()
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    if acct and db and token:
        return D1HttpExecutor(acct, db, token)
    local = os.environ.get("D1_LOCAL_PATH", "").strip()
    if local:
        return SqliteExecutor(local)
    raise RuntimeError(
        "A tab is routed to D1 (D1_TABS) but no D1 backend is configured: set "
        "D1_ACCOUNT_ID + D1_DATABASE_ID + CLOUDFLARE_API_TOKEN, or D1_LOCAL_PATH. "
        "Refusing to fall back to Sheets for a D1-routed tab."
    )


def _run(stmts, *, idempotent: bool):
    global _executor, _schema_ready
    if _executor is None:
        _executor = executor_from_env()
    if not _schema_ready:
        _executor.execute([(s, []) for s in SCHEMA_SQL], idempotent=True)
        _schema_ready = True
    results = _executor.execute(stmts, idempotent=idempotent)
    stats["requests"] += 1
    stats["statements"] += len(stmts)
    for r in results:
        stats["rows_read"] += r["rows_read"]
        stats["rows_written"] += r["rows_written"]
    return results


_EXISTS_SQL = "SELECT COUNT(*) AS n FROM grid_tabs WHERE tab = ?"
_ROWS_SQL = ("SELECT r, vals FROM grid_rows WHERE tab = ? AND r >= ? AND r <= ? "
             "ORDER BY r")

# A read of at most this many columns asks D1 for just those cells
# (json_extract per column) instead of every whole row. Measured 2026-11-24 on
# the real Queue (2,661 rows x 34 cols): a whole-row column read took ~2.0 s on
# D1 against ~0.45 s on Sheets, while a bounded 50-row read was at parity, so
# the cost is the payload of full rows, not the row scan. Rows READ (the
# billed unit) are unchanged; only the bytes returned shrink. Wider ranges
# (QUEUE.all() is 32 columns) keep the whole-row read: they need most of the
# row anyway, and one json_extract per column would cost more than it saves.
PROJECT_MAX_COLS = 4


def _rows_stmt(tab: str, r0: int, c0: int, r1: int | None, c1: int | None):
    """(sql, params, projected) for the stored rows a read box needs."""
    hi = _UNBOUNDED if r1 is None else r1
    if c1 is not None and c1 - c0 + 1 <= PROJECT_MAX_COLS:
        # Column indexes are ints from parse_box, never caller text, so
        # inlining them into the JSON path is safe.
        cols = ", ".join(f"json_extract(vals, '$[{c - 1}]') AS c{c}"
                         for c in range(c0, c1 + 1))
        return (f"SELECT r, {cols} FROM grid_rows "
                "WHERE tab = ? AND r >= ? AND r <= ? ORDER BY r",
                [tab, r0, hi], True)
    return _ROWS_SQL, [tab, r0, hi], False


def _grid(rows: list[dict], c0: int, c1: int | None,
          projected: bool) -> dict[int, list[str]]:
    """Stored rows -> {r: vals}. A projected row is rebuilt as a full-width
    row (blank up to c0) so _shape cuts it exactly as it cuts a whole row. An
    index past the end of the stored array comes back NULL -> ""."""
    if not projected:
        return {int(x["r"]): json.loads(x["vals"]) for x in rows}
    out = {}
    for x in rows:
        cells = [x[f"c{c}"] for c in range(c0, c1 + 1)]
        out[int(x["r"])] = [""] * (c0 - 1) + ["" if v is None else str(v)
                                               for v in cells]
    return out


def _need_tab(tab: str | None, range_a1: str) -> str:
    if tab is None:
        raise D1Error(f"Range has no tab and cannot be routed to D1: {range_a1}")
    return tab


def _read_rows(tab: str, lo: int, hi: int) -> dict[int, list[str]]:
    exists, rows = _run([(_EXISTS_SQL, [tab]), (_ROWS_SQL, [tab, lo, hi])],
                        idempotent=True)
    if not exists["rows"] or not exists["rows"][0]["n"]:
        raise D1Error(f"Unable to parse range: no tab '{tab}' in D1")
    return {int(x["r"]): json.loads(x["vals"]) for x in rows["rows"]}


# ------------------------------------------------------------- the API

def tab_exists(tab: str) -> bool:
    res = _run([(_EXISTS_SQL, [tab])], idempotent=True)[0]
    return bool(res["rows"] and res["rows"][0]["n"])


# A whole-tab read in ONE query can exceed D1's 50 MB response cap (Scored
# Posts, ~31k rows, did on 2026-11-24). read_tab pages by sheet row instead.
READ_CHUNK_ROWS = 2000


def read_tab(tab: str, chunk_rows: int = READ_CHUNK_ROWS) -> list[list]:
    """The whole tab, as get_values("'tab'") returns it, read in row chunks.
    Chunks follow sheet row numbers up to MAX(r), so a gap of blank rows longer
    than a chunk cannot end the read early."""
    res = _run([(_EXISTS_SQL, [tab]),
                ("SELECT MAX(r) AS m FROM grid_rows WHERE tab = ?", [tab])],
               idempotent=True)
    if not res[0]["rows"] or not res[0]["rows"][0]["n"]:
        raise D1Error(f"Unable to parse range: no tab '{tab}' in D1")
    last = res[1]["rows"][0]["m"] if res[1]["rows"] else None
    if last is None:
        return []
    rows: dict[int, list[str]] = {}
    for lo in range(1, int(last) + 1, chunk_rows):
        rows.update(_read_rows(tab, lo, lo + chunk_rows - 1))
    return _shape(rows, 1, 1, None, None)


def add_tab(tab: str) -> None:
    """Sheets' addSheet. Raises if the tab already exists, as addSheet does."""
    res = _run([("INSERT OR IGNORE INTO grid_tabs (tab) VALUES (?)", [tab])],
               idempotent=False)[0]
    if not res["changes"]:
        raise D1Error(f"A sheet with the name '{tab}' already exists.")


def get_values(range_a1: str) -> list[list]:
    return batch_get_values([range_a1])[0]


def batch_get_values(ranges: list[str]) -> list[list]:
    """One request for N ranges, results aligned by index."""
    if not ranges:
        return []
    stmts, boxes = [], []
    for rng in ranges:
        tab, rest = split_tab(rng)
        tab = _need_tab(tab, rng)
        r0, c0, r1, c1, _ = parse_box(rest)
        sql, params, projected = _rows_stmt(tab, r0, c0, r1, c1)
        boxes.append((tab, r0, c0, r1, c1, projected))
        stmts.append((_EXISTS_SQL, [tab]))
        stmts.append((sql, params))
    results = _run(stmts, idempotent=True)
    out = []
    for i, (tab, r0, c0, r1, c1, projected) in enumerate(boxes):
        exists, rows = results[2 * i], results[2 * i + 1]
        if not exists["rows"] or not exists["rows"][0]["n"]:
            raise D1Error(f"Unable to parse range: no tab '{tab}' in D1")
        out.append(_shape(_grid(rows["rows"], c0, c1, projected), r0, c0, r1, c1))
    return out


def _plan_write(range_a1: str, values: list[list], user_entered: bool, cells):
    """Add (tab, r, c) -> str|None (None = clear) for one range's write into
    `cells`. Raises on overflow of a bounded range, as Sheets does."""
    tab, rest = split_tab(range_a1)
    tab = _need_tab(tab, range_a1)
    r0, c0, r1, c1, single = parse_box(rest)
    if not single:
        if r1 is not None and len(values) > r1 - r0 + 1:
            raise D1Error(f"Requested writing within range {range_a1}, but tried "
                          f"writing {len(values)} rows")
        widest = max((len(v) for v in values), default=0)
        if c1 is not None and widest > c1 - c0 + 1:
            raise D1Error(f"Requested writing within range {range_a1}, but tried "
                          f"writing {widest} columns")
    for i, row in enumerate(values):
        for j, v in enumerate(row):
            if v is None:
                continue
            s = cell_str(v, user_entered)
            cells[(tab, r0 + i, c0 + j)] = s if s != "" else None
    return tab


def _apply(cells: dict):
    """Read the touched rows, merge `cells`, write them back. Two requests."""
    if not cells:
        return
    by_tab: dict[str, dict[int, dict[int, str | None]]] = {}
    for (tab, r, c), s in cells.items():
        by_tab.setdefault(tab, {}).setdefault(r, {})[c] = s
    reads = []
    for tab, rows in by_tab.items():
        reads.append((_EXISTS_SQL, [tab]))
        reads.append((_ROWS_SQL, [tab, min(rows), max(rows)]))
    results = _run(reads, idempotent=True)
    writes = []
    for k, (tab, rows) in enumerate(by_tab.items()):
        exists, stored = results[2 * k], results[2 * k + 1]
        if not exists["rows"] or not exists["rows"][0]["n"]:
            raise D1Error(f"Unable to parse range: no tab '{tab}' in D1")
        grid = {int(x["r"]): json.loads(x["vals"]) for x in stored["rows"]}
        for r, cols in sorted(rows.items()):
            vals = list(grid.get(r, []))
            for c, s in cols.items():
                if c > len(vals):
                    vals.extend([""] * (c - len(vals)))
                vals[c - 1] = "" if s is None else s
            vals = _trim(vals)
            if vals:
                writes.append(("INSERT OR REPLACE INTO grid_rows (tab, r, vals) "
                               "VALUES (?, ?, ?)",
                               [tab, r, json.dumps(vals, ensure_ascii=False)]))
            elif r in grid:
                writes.append(("DELETE FROM grid_rows WHERE tab = ? AND r = ?",
                               [tab, r]))
    if writes:
        _run(writes, idempotent=True)


def update_values(range_a1: str, values: list[list], raw: bool = True) -> None:
    cells: dict = {}
    _plan_write(range_a1, values, not raw, cells)
    _apply(cells)


def batch_update_values(data: list[dict], *, echo: bool = False,
                        raw: bool = True) -> dict:
    """Same response shape as Sheets' batchUpdate: totalUpdatedCells and, with
    echo, responses[i].updatedData.values -- read back from D1 after the write,
    never from the request, so the echo is a real confirmation."""
    if not data:
        return {"totalUpdatedCells": 0, "responses": []}
    cells: dict = {}
    for d in data:
        _plan_write(d["range"], d["values"], not raw, cells)
    _apply(cells)
    total = sum(1 for d in data for row in d["values"] for v in row if v is not None)
    responses = [{"updatedRange": d["range"]} for d in data]
    if echo:
        back = batch_get_values([d["range"] for d in data])
        for resp, vals in zip(responses, back):
            resp["updatedData"] = {"range": resp["updatedRange"], "values": vals}
    return {"totalUpdatedCells": total, "responses": responses}


def clear_values(range_a1: str) -> None:
    tab, rest = split_tab(range_a1)
    tab = _need_tab(tab, range_a1)
    r0, c0, r1, c1, _ = parse_box(rest)
    grid = _read_rows(tab, r0, _UNBOUNDED if r1 is None else r1)
    cells = {}
    for r, vals in grid.items():
        hi = len(vals) if c1 is None else min(c1, len(vals))
        for c in range(c0, hi + 1):
            cells[(tab, r, c)] = None
    _apply(cells)


_APPEND_SQL = (
    "INSERT INTO grid_rows (tab, r, vals) "
    "SELECT ?, (SELECT COALESCE(MAX(r), 0) + 1 FROM grid_rows WHERE tab = ?), ? "
    "WHERE EXISTS (SELECT 1 FROM grid_tabs WHERE tab = ?)"
)


def append_rows(tab: str, rows: list[list], expected_width: int) -> int:
    """Same contract as sheets.append_rows: width-checked before anything is
    sent, 34-row batches, USER_ENTERED, non-idempotent (no 5xx retry). Each
    statement computes its own row number in SQL, so a batch never reads a
    stale MAX(r) from an earlier request."""
    for i, row in enumerate(rows):
        if len(row) != expected_width:
            raise ValueError(
                f"Row {i} has {len(row)} columns, expected {expected_width}. "
                "Refusing to write: width mismatch shifts data silently."
            )
    written = 0
    for start in range(0, len(rows), WRITE_BATCH_ROWS):
        batch = rows[start:start + WRITE_BATCH_ROWS]
        stmts = []
        for row in batch:
            vals = _trim(["" if v is None else cell_str(v, True) for v in row])
            # An all-empty row is stored as [""] so MAX(r) still advances past
            # it (it reads back as []). The pipeline never appends one; this
            # only keeps the row count equal to what was sent.
            stmts.append((_APPEND_SQL, [tab, tab, json.dumps(vals or [""],
                                                             ensure_ascii=False), tab]))
        results = _run(stmts, idempotent=False)
        if any(not r["changes"] for r in results):
            raise D1Error(f"append to '{tab}' failed: no such tab in D1")
        written += len(batch)
    return written


def copy_rows_in(tab: str, rows: list[list]) -> None:
    """Load a whole tab as-is (rows[0] = sheet row 1), creating it if needed.
    For the vertical test's Sheets -> D1 parity copy, not for the pipeline."""
    stmts = [("INSERT OR IGNORE INTO grid_tabs (tab) VALUES (?)", [tab]),
             ("DELETE FROM grid_rows WHERE tab = ?", [tab])]
    for i, row in enumerate(rows, start=1):
        vals = _trim([str(v) for v in row])
        if vals:
            stmts.append(("INSERT INTO grid_rows (tab, r, vals) VALUES (?, ?, ?)",
                          [tab, i, json.dumps(vals, ensure_ascii=False)]))
    for start in range(0, len(stmts), 200):
        _run(stmts[start:start + 200], idempotent=True)


def drop_tab(tab: str) -> None:
    """Remove a tab and its rows (vertical-test cleanup)."""
    _run([("DELETE FROM grid_rows WHERE tab = ?", [tab]),
          ("DELETE FROM grid_tabs WHERE tab = ?", [tab])], idempotent=True)
