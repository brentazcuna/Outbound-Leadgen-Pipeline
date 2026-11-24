"""Operate one tab's move between Google Sheets and D1 (docs/d1_migration_plan.md).

Modes (run via .github/workflows/d1-tab.yml, which carries the secrets):

  check     READ-ONLY. Compare the Sheets tab with its D1 copy. After a cutover
            the Sheets copy is frozen, so the healthy state is: the Sheets rows
            are an exact prefix of the D1 rows (D1 may have more -- rows written
            since the cutover). Rows that exist ONLY in Sheets mean something
            appended to Sheets after the copy (a run without D1_TABS): exit 1.
  tail      READ-ONLY. Print the last N rows of the D1 copy, labelled by the
            header row. This is how to read "the latest Run_Log row" once
            Run_Log lives in D1.
  copy-in   WRITE (D1). Copy the Sheets tab into D1, then verify cell for cell.
            Refuses while the tab is routed (it is in D1_TABS: D1 is then the
            live copy, and copying the frozen Sheets rows over it would delete
            every row written since), and refuses if D1 already holds rows for
            the tab unless --replace.
  copy-out  WRITE (Sheets). Rollback: append the D1 rows that Sheets lacks to
            the Sheets tab, below its last row. Refuses while the tab is routed
            (unset the D1_TABS repo variable first, so no new D1 rows arrive),
            and refuses unless the Sheets rows are an exact prefix of the D1 rows.
  tabs      READ-ONLY. List every tab in the spreadsheet: its Sheets row
            count, whether D1 holds a copy, and whether it is routed.
  copy-all  WRITE (D1). copy-in for every tab in the spreadsheet, one after
            another, each verified cell for cell. Skips routed tabs (D1 is
            live there) and tabs D1 already holds unless --replace, which
            REFRESHES the unrouted copies. Changes NO routing: a copied tab the
            pipeline still writes in Sheets is a snapshot and goes stale until
            it is copied again. Needs --confirm ALL.
  append    WRITE (wherever the tab is routed). Append ONE row given as
            --cell Header=value pairs and/or --cells-json '{"Header": "value"}',
            placed by the tab's own header row.
            This is how a hand-written row (a breaker-triage `TRIAGE` row in
            Run_Log) reaches the live copy: after a cutover the Sheets tab is
            frozen, and a row typed into it is invisible to D1 and makes
            `check` fail. Refuses unknown headers and values starting with
            "=" (they would be entered as formulas on the Sheets path).

Write modes need --confirm TAB (the tab name typed again); copy-all needs
--confirm ALL.

Exit codes: 0 ok, 1 mismatch / refused, 2 not configured.
Never prints a credential. Sheets reads force the Sheets path whatever
D1_TABS says; D1 reads call src/d1_store.py directly.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass

from src import d1_store, sheets


def q(tab: str) -> str:
    return "'" + tab.replace("'", "''") + "'"


def _norm(row) -> list[str]:
    """A row as Sheets returns it: strings, trailing empties trimmed."""
    out = ["" if v is None else str(v) for v in row]
    while out and out[-1] == "":
        out.pop()
    return out


@dataclass(frozen=True)
class Compare:
    sheets_rows: int
    d1_rows: int
    first_mismatch: int | None   # 1-based sheet row of the first differing row
    sheets_only: int             # rows past D1's end that only Sheets has
    d1_only: int                 # rows past Sheets' end that only D1 has


def compare(sheet_rows: list[list], d1_rows: list[list]) -> Compare:
    """PURE. Compare row by row over the common length, then count the tails."""
    common = min(len(sheet_rows), len(d1_rows))
    first = next((i + 1 for i in range(common)
                  if _norm(sheet_rows[i]) != _norm(d1_rows[i])), None)
    return Compare(len(sheet_rows), len(d1_rows), first,
                   len(sheet_rows) - common, len(d1_rows) - common)


def healthy_after_cutover(c: Compare) -> bool:
    """Sheets is an exact prefix of D1 (D1 may be longer)."""
    return c.first_mismatch is None and c.sheets_only == 0


def identical(c: Compare) -> bool:
    return healthy_after_cutover(c) and c.d1_only == 0


def describe(c: Compare) -> str:
    parts = [f"Sheets {c.sheets_rows} rows, D1 {c.d1_rows} rows"]
    if c.first_mismatch is not None:
        parts.append(f"FIRST MISMATCH at row {c.first_mismatch}")
    if c.sheets_only:
        parts.append(f"{c.sheets_only} row(s) ONLY IN SHEETS (written after the copy)")
    if c.d1_only:
        parts.append(f"{c.d1_only} row(s) only in D1 (written since the cutover)")
    return "; ".join(parts)


def copy_out_rows(sheet_rows: list[list], d1_rows: list[list]) -> list[list]:
    """PURE. The rows a rollback appends to Sheets. Raises unless Sheets is an
    exact prefix of D1 -- appending onto a diverged tab would interleave two
    histories."""
    c = compare(sheet_rows, d1_rows)
    if not healthy_after_cutover(c):
        raise ValueError("refusing copy-out: " + describe(c))
    return [_norm(r) for r in d1_rows[len(sheet_rows):]]


def build_row(header: list, cells: dict) -> list[str]:
    """PURE. One row in header order from {header: value}. Raises ValueError
    on an empty dict, an unknown or duplicate-named header, or a value that
    starts with '=' (USER_ENTERED would make it a formula on the Sheets path)."""
    names = [str(h).strip() for h in header]
    if not cells:
        raise ValueError("no cells given")
    unknown = [k for k in cells if k not in names]
    if unknown:
        raise ValueError(f"unknown header(s) {unknown}; header is {names}")
    for k in cells:
        if names.count(k) > 1:
            raise ValueError(f"header {k!r} appears more than once")
    formula = [k for k, v in cells.items() if str(v).startswith("=")]
    if formula:
        raise ValueError(f"value(s) for {formula} start with '='")
    return [str(cells.get(n, "")) if n else "" for n in names]


def parse_cells(pairs: list[str]) -> dict:
    """PURE. ['A=1', 'B=x=y'] -> {'A': '1', 'B': 'x=y'} (split on the first '=')."""
    out = {}
    for p in pairs:
        if "=" not in p:
            raise ValueError(f"cell {p!r} is not Header=value")
        k, v = p.split("=", 1)
        k = k.strip()
        if k in out:
            raise ValueError(f"header {k!r} given twice")
        out[k] = v
    return out


def cells_from_args(pairs: list[str], cells_json: str) -> dict:
    """PURE. Merge --cell pairs with a --cells-json object (the workflow's
    single text input). A header given in both is refused, not overwritten."""
    out = parse_cells(pairs)
    if cells_json.strip():
        try:
            obj = json.loads(cells_json)
        except json.JSONDecodeError as exc:
            raise ValueError(f"cells JSON does not parse: {exc}") from None
        if not isinstance(obj, dict):
            raise ValueError("cells JSON must be an object of Header: value")
        for k, v in obj.items():
            k = str(k).strip()
            if k in out:
                raise ValueError(f"header {k!r} given twice")
            out[k] = "" if v is None else str(v)
    return out


def routed_tabs() -> frozenset:
    return frozenset(t.strip() for t in os.environ.get("D1_TABS", "").split(",") if t.strip())


def routed(tab: str) -> bool:
    return tab in routed_tabs()


# ------------------------------------------------------------------ I/O

def read_sheets(tab: str) -> list[list]:
    saved = os.environ.get("D1_TABS")
    os.environ["D1_TABS"] = ""            # force the Sheets path
    try:
        return sheets.get_values(q(tab))
    finally:
        if saved is None:
            os.environ.pop("D1_TABS", None)
        else:
            os.environ["D1_TABS"] = saved


def read_d1(tab: str) -> list[list] | None:
    if not d1_store.tab_exists(tab):
        return None
    return d1_store.read_tab(tab)   # chunked: one query can pass D1's 50 MB cap


def write_sheets_below(tab: str, start_row: int, rows: list[list]) -> None:
    """Write rows at A{start_row}, USER_ENTERED like sheets.append_rows, so a
    number written back is a number again (Sheets returned it formatted)."""
    saved = os.environ.get("D1_TABS")
    os.environ["D1_TABS"] = ""
    try:
        for i in range(0, len(rows), 200):
            sheets.update_values(f"{q(tab)}!A{start_row + i}", rows[i:i + 200], raw=False)
    finally:
        if saved is None:
            os.environ.pop("D1_TABS", None)
        else:
            os.environ["D1_TABS"] = saved


def _cell_line(header: list[str], row: list[str]) -> str:
    cells = []
    for i, v in enumerate(row):
        if v != "":
            name = header[i] if i < len(header) and header[i] else _col_letters(i)
            cells.append(f"{name}={v}")
    return " | ".join(cells)


def _col_letters(i: int) -> str:
    n, s = i + 1, ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


# ---------------------------------------------------------------- modes

def sheet_tab_titles() -> list[str]:
    """Every tab title in the spreadsheet, in sheet order (one metadata read)."""
    meta = sheets._execute(
        sheets._service().spreadsheets().get(
            spreadsheetId=sheets.SPREADSHEET_ID, fields="sheets.properties.title"),
        idempotent=True,
    )
    return [s["properties"]["title"] for s in meta.get("sheets", [])]


def plan_copy_all(titles: list[str], routed_set, in_d1, replace: bool) -> list[tuple[str, str, str]]:
    """(tab, "copy" | "skip", why) for every tab, in sheet order. A routed tab is
    ALWAYS skipped: D1 is its live copy and the Sheets rows are frozen, so
    copying them in would delete every row written since the cutover."""
    plan = []
    for t in titles:
        if t in routed_set:
            plan.append((t, "skip", "routed: D1 is already the live copy"))
        elif t in in_d1 and not replace:
            plan.append((t, "skip", "D1 already holds a copy (replace refreshes it)"))
        else:
            plan.append((t, "copy", "refresh" if t in in_d1 else "new"))
    return plan


def mode_tabs() -> int:
    rset = routed_tabs()
    titles = sheet_tab_titles()
    print(f"{len(titles)} tabs in the spreadsheet:")
    for t in titles:
        n = len(read_sheets(t))
        where = "ROUTED (D1 live)" if t in rset else ("in D1 (snapshot)" if d1_store.tab_exists(t) else "Sheets only")
        print(f"  {t!r:40} {n:6} rows   {where}")
    return 0


def mode_copy_all(replace: bool) -> int:
    titles = sheet_tab_titles()
    rset = routed_tabs()
    in_d1 = {t for t in titles if t not in rset and d1_store.tab_exists(t)}
    plan = plan_copy_all(titles, rset, in_d1, replace)
    for t, action, why in plan:
        print(f"  {action:4}  {t!r}: {why}")
    results = []
    for t, action, _ in plan:
        if action != "copy":
            continue
        print(f"\n--- {t}")
        try:
            rc = mode_copy_in(t, t in in_d1)
        except Exception as exc:  # one bad tab must not stop the rest
            print(f"RESULT: FAIL -- {type(exc).__name__}: {exc}")
            rc = 1
        results.append((t, rc))
    bad = [t for t, rc in results if rc != 0]
    print(f"\ncopy-all: {len(results) - len(bad)} copied and verified, {len(bad)} failed, "
          f"{len(plan) - len(results)} skipped")
    for t in bad:
        print(f"  FAILED: {t!r} -- D1 may hold a partial copy; re-run copy-in for it with replace")
    print("Routing is unchanged: only D1_TABS moves a tab's writes to D1.")
    return 1 if bad else 0


def mode_check(tab: str) -> int:
    d1 = read_d1(tab)
    if d1 is None:
        print(f"D1 has no tab {tab!r}. Nothing copied yet.")
        return 1
    c = compare(read_sheets(tab), d1)
    print(f"check {tab}: {describe(c)}")
    print(f"routed to D1 in this run's D1_TABS: {routed(tab)}")
    ok = healthy_after_cutover(c)
    print("RESULT:", "OK -- Sheets is an exact prefix of D1" if ok else "PROBLEM -- see above")
    return 0 if ok else 1


def mode_tail(tab: str, n: int) -> int:
    d1 = read_d1(tab)
    if d1 is None:
        print(f"D1 has no tab {tab!r}.")
        return 1
    header = _norm(d1[0]) if d1 else []
    print(f"tail {tab}: {len(d1)} rows in D1 (row 1 is the header)")
    for r in range(max(2, len(d1) - n + 1), len(d1) + 1):
        print(f"  row {r}: {_cell_line(header, _norm(d1[r - 1]))}")
    return 0


def mode_copy_in(tab: str, replace: bool) -> int:
    if routed(tab):
        print(f"REFUSED: {tab!r} is in D1_TABS, so D1 is the live copy. Copying the "
              "frozen Sheets rows over it would delete every row written since.")
        return 1
    existing = read_d1(tab)
    if existing and not replace:
        print(f"REFUSED: D1 already holds {len(existing)} rows for {tab!r}. "
              "Re-run with replace only if those rows are disposable.")
        return 1
    rows = read_sheets(tab)
    print(f"copy-in {tab}: read {len(rows)} rows from Sheets")
    d1_store.reset_stats()
    d1_store.copy_rows_in(tab, rows)
    c = compare(rows, read_d1(tab) or [])
    print(f"after copy: {describe(c)}; D1 rows written by the copy {d1_store.stats['rows_written']}")
    if not identical(c):
        print("RESULT: FAIL -- the D1 copy does not match what was read")
        return 1
    # Re-read Sheets: a writer that appended during the copy shows up here.
    late = compare(read_sheets(tab), read_d1(tab) or [])
    if not healthy_after_cutover(late):
        print(f"RESULT: FAIL -- Sheets changed during the copy: {describe(late)}")
        return 1
    print(f"RESULT: OK -- {tab} copied and verified. It is NOT routed until the "
          f"D1_TABS repo variable includes {tab!r}.")
    return 0


def mode_copy_out(tab: str) -> int:
    if routed(tab):
        print(f"REFUSED: {tab!r} is still in D1_TABS. Remove it from the D1_TABS "
              "repo variable first so no new rows land in D1, then copy out.")
        return 1
    d1 = read_d1(tab)
    if d1 is None:
        print(f"D1 has no tab {tab!r}. Nothing to copy out.")
        return 1
    sheet_rows = read_sheets(tab)
    try:
        extra = copy_out_rows(sheet_rows, d1)
    except ValueError as exc:
        print(f"RESULT: {exc}")
        return 1
    if not extra:
        print(f"copy-out {tab}: Sheets already has every D1 row. Nothing to do.")
        return 0
    write_sheets_below(tab, len(sheet_rows) + 1, extra)
    c = compare(read_sheets(tab), d1)
    print(f"copy-out {tab}: wrote {len(extra)} rows; now {describe(c)}")
    print("RESULT:", "OK" if identical(c) else "FAIL -- re-run check")
    return 0 if identical(c) else 1


def mode_append(tab: str, cells: dict) -> int:
    """Through the router (src/sheets.py), so the row lands where the pipeline
    itself would write it: D1 when the tab is in D1_TABS, else Sheets."""
    where = "D1" if routed(tab) else "Sheets"
    before = sheets.get_values(q(tab))
    if not before:
        print(f"REFUSED: {tab!r} has no header row in {where}.")
        return 1
    header = _norm(before[0])
    try:
        row = build_row(header, cells)
    except ValueError as exc:
        print(f"REFUSED: {exc}")
        return 1
    sheets.append_rows(tab, [row], expected_width=len(header))
    after = sheets.get_values(q(tab))
    print(f"append {tab} ({where}): {len(before)} -> {len(after)} rows")
    if len(after) != len(before) + 1:
        print("RESULT: CHECK BY HAND -- the row count did not grow by exactly one. "
              "Do NOT re-run blindly: the append may have landed (run tail).")
        return 1
    print(f"  row {len(after)}: {_cell_line(header, _norm(after[-1]))}")
    print("RESULT: OK")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=["check", "tail", "tabs", "copy-in", "copy-all", "copy-out", "append"])
    ap.add_argument("--tab", default="Run_Log")
    ap.add_argument("--confirm", default="")
    ap.add_argument("--replace", action="store_true")
    ap.add_argument("-n", type=int, default=5)
    ap.add_argument("--cell", action="append", default=[],
                    help="append only: Header=value (repeat per cell)")
    ap.add_argument("--cells-json", default="",
                    help='append only: {"Header": "value", ...}')
    a = ap.parse_args(argv)

    if a.mode == "copy-all" and a.confirm != "ALL":
        print("REFUSED: copy-all writes every unrouted tab; pass --confirm ALL.")
        return 1
    if a.mode in ("copy-in", "copy-out", "append") and a.confirm != a.tab:
        print(f"REFUSED: {a.mode} writes; pass --confirm {a.tab} to confirm the tab.")
        return 1
    need = ["D1_ACCOUNT_ID", "D1_DATABASE_ID", "CLOUDFLARE_API_TOKEN",
            "GOOGLE_SERVICE_ACCOUNT_JSON"]
    if a.mode == "tail":
        need = need[:3]
    missing = [k for k in need if not os.environ.get(k, "").strip()]
    if missing:
        print(f"Not configured: {', '.join(missing)} unset.")
        return 2
    if a.mode == "check":
        return mode_check(a.tab)
    if a.mode == "tail":
        return mode_tail(a.tab, a.n)
    if a.mode == "tabs":
        return mode_tabs()
    if a.mode == "copy-all":
        return mode_copy_all(a.replace)
    if a.mode == "copy-in":
        return mode_copy_in(a.tab, a.replace)
    if a.mode == "append":
        try:
            cells = cells_from_args(a.cell, a.cells_json)
        except ValueError as exc:
            print(f"REFUSED: {exc}")
            return 1
        return mode_append(a.tab, cells)
    return mode_copy_out(a.tab)


if __name__ == "__main__":
    sys.exit(main())
