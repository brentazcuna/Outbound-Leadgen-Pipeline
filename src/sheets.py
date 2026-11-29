"""Google Sheets client. Service-account auth, existing pipeline discipline:
34-row write batches, header verification before positional writes, read-back
after writes. All ranges are against normalized tabs (queue header = row 1).

Every API call routes through _execute(), which applies bounded exponential
backoff. Retry policy is split by failure class because they differ in safety:
  - 429 rate-limit: request was REJECTED, never executed -> always safe to
    retry, including appends. This is the class that crashed run 29740476930
    (Sheets 'Write requests per minute per user' quota = 60).
  - 5xx / transport error (dropped connection, DNS, TLS reset): the write MAY
    have committed before the error surfaced -> retried ONLY for idempotent
    ops (get / update a fixed range); never for a non-idempotent append, which
    a blind retry would duplicate.
  - 409 ABORTED ("The operation was aborted."): Google's transient concurrency
    abort, not a real conflict. It crashed Stage 4 of run 46302466243 on the
    idempotent header GET in verify_header. Treated like a 5xx: retried for
    idempotent ops only, since an aborted write is not proven uncommitted.
  - other 4xx: deterministic, re-raised immediately.
"""
from __future__ import annotations

import json
import os
import random
import ssl
import time
from functools import lru_cache

import httplib2
from google.auth.exceptions import TransportError as _GoogleTransportError
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from .core import (
    ENGAGEMENT_LOG_REQUIRED_COLUMNS,
    ENGAGEMENT_LOG_TAB,
    SPREADSHEET_ID,
    Schema,
    SchemaDriftError,
)

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
WRITE_BATCH_ROWS = 34  # existing pipeline limit, kept

RETRY_5XX = frozenset({500, 502, 503, 504})
RETRY_ABORTED = frozenset({409})  # ABORTED: transient, idempotent ops only (P150)
RETRY_IDEMPOTENT_ONLY = RETRY_5XX | RETRY_ABORTED
MAX_RETRIES = 6            # ~1+2+4+8+16+30 ≈ 61s worst case ≈ one write-quota window
BASE_DELAY_S = 1.0
MAX_DELAY_S = 30.0
MAX_RETRY_AFTER_S = 60.0   # one quota window; bounds an absurd server Retry-After

# Statusless transport failures. httplib2.HttpLib2Error is NOT an OSError, so it
# must be listed explicitly; socket.timeout is a TimeoutError alias in Py3.10+;
# ssl.SSLError is an OSError but not a ConnectionError; google-auth has its own
# TransportError hierarchy (raised during token refresh).
_TRANSPORT_ERRORS = (
    httplib2.HttpLib2Error,
    TimeoutError,
    ConnectionError,
    ssl.SSLError,
    _GoogleTransportError,
)


@lru_cache(maxsize=1)
def _service():
    raw = os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"]
    info = json.loads(raw)
    creds = service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
    return build("sheets", "v4", credentials=creds, cache_discovery=False)


def _status(exc: HttpError) -> int | None:
    try:
        return int(exc.resp.status)
    except (AttributeError, ValueError, TypeError):
        return None


def _retry_after_s(exc: HttpError) -> float | None:
    """Honor a server-provided Retry-After (seconds), if present. httplib2
    lowercases header keys, so the lowercase lookup is the correct one."""
    try:
        val = exc.resp.get("retry-after")
        return float(val) if val is not None else None
    except (AttributeError, ValueError, TypeError):
        return None


# Retry observability. Module-level because _execute is a leaf primitive and the
# alternative (threading a stats object through every caller) is far more
# invasive. The process is single-threaded per invocation, so no lock is needed;
# it IS long-lived, so main.py calls reset_retry_stats() at the start of each
# cycle. All accounting here is on the FREE Sheets path -- no bearing on credits.
_retry_stats = {"retries": 0, "backoff_s": 0.0, "by_status": {}, "max_single_call": 0}


def reset_retry_stats() -> None:
    _retry_stats.update(retries=0, backoff_s=0.0, by_status={}, max_single_call=0)


def snapshot_retry_stats() -> dict:
    return dict(_retry_stats, by_status=dict(_retry_stats["by_status"]))


def _note_retry(key: str, wait: float) -> None:
    _retry_stats["retries"] += 1
    _retry_stats["backoff_s"] += wait
    _retry_stats["by_status"][key] = _retry_stats["by_status"].get(key, 0) + 1


def _execute(request, *, idempotent: bool):
    """Execute a Sheets request with bounded exponential backoff. See the
    module docstring for the per-class retry policy. After MAX_RETRIES the
    last error is re-raised, so a persistent failure still fails the run
    (fail-closed into main.py's FAILED-run handling)."""
    delay = BASE_DELAY_S
    retries_here = 0  # retries this single call needed; feeds the near-miss signal
    for attempt in range(MAX_RETRIES + 1):
        try:
            result = request.execute()
            if retries_here:
                _retry_stats["max_single_call"] = max(
                    _retry_stats["max_single_call"], retries_here
                )
            return result
        except HttpError as exc:
            status = _status(exc)
            retryable = status == 429 or (status in RETRY_IDEMPOTENT_ONLY and idempotent)
            if not retryable or attempt == MAX_RETRIES:
                raise
            wait = _retry_after_s(exc)
            if wait is None:
                wait = min(delay, MAX_DELAY_S) * (0.5 + random.random() * 0.5)
                delay *= 2
            else:
                wait = min(wait, MAX_RETRY_AFTER_S)  # honor server value, but bounded
            retries_here += 1
            _note_retry(str(status), wait)
            print(f"Sheets API {status} (attempt {attempt + 1}/{MAX_RETRIES}); "
                  f"backing off {wait:.1f}s.")
            time.sleep(wait)
        except _TRANSPORT_ERRORS as exc:
            # No HTTP status at all. Ambiguous like a 5xx: the request may have
            # reached the server before the socket died, so retry ONLY
            # idempotent ops; never blind-retry a possibly-committed append.
            # No Retry-After on a transport failure, so always exponential.
            if not idempotent or attempt == MAX_RETRIES:
                raise
            wait = min(delay, MAX_DELAY_S) * (0.5 + random.random() * 0.5)
            delay *= 2
            retries_here += 1
            _note_retry(type(exc).__name__, wait)
            print(f"Sheets transport error {type(exc).__name__} "
                  f"(attempt {attempt + 1}/{MAX_RETRIES}); backing off {wait:.1f}s.")
            time.sleep(wait)


# ------------------------------------------------------------ D1 routing
# Phase 1 of docs/d1_migration_plan.md. A tab listed in D1_TABS (comma-separated)
# is served by src/d1_store.py instead of the Sheets API; every caller keeps its
# A1 ranges. D1_TABS unset or empty = every call below takes its original Sheets
# path, byte for byte. Read per call (not cached) so a run can be re-pointed by
# its environment alone, and so tests can toggle it.

def _d1_tabs() -> frozenset:
    raw = os.environ.get("D1_TABS", "")
    return frozenset(t.strip() for t in raw.split(",") if t.strip())


def _d1_tab(tab) -> bool:
    tabs = _d1_tabs()
    return bool(tabs) and tab in tabs


def _d1_range(range_a1: str) -> bool:
    tabs = _d1_tabs()
    if not tabs:
        return False
    from . import d1_store
    return d1_store.tab_of(range_a1) in tabs


def _tab_exists(tab: str) -> bool:
    if _d1_tab(tab):
        from . import d1_store
        return d1_store.tab_exists(tab)
    meta = _execute(
        _service().spreadsheets().get(
            spreadsheetId=SPREADSHEET_ID, fields="sheets.properties.title"
        ),
        idempotent=True,
    )
    return tab in {s["properties"]["title"] for s in meta.get("sheets", [])}


def _add_tab(tab: str) -> None:
    if _d1_tab(tab):
        from . import d1_store
        d1_store.add_tab(tab)
        return
    # addSheet is NOT idempotent -- a retried request that already succeeded
    # returns 400 "already exists" rather than a duplicate tab, but we do not
    # rely on that: idempotent=False keeps _execute from retrying it at all.
    _execute(
        _service().spreadsheets().batchUpdate(
            spreadsheetId=SPREADSHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": tab}}}]},
        ),
        idempotent=False,
    )


def get_values(range_a1: str) -> list[list]:
    if _d1_range(range_a1):
        from . import d1_store
        return d1_store.get_values(range_a1)
    req = _service().spreadsheets().values().get(
        spreadsheetId=SPREADSHEET_ID, range=range_a1,
    )
    return _execute(req, idempotent=True).get("values", [])


def update_values(range_a1: str, values: list[list], raw: bool = True) -> None:
    if _d1_range(range_a1):
        from . import d1_store
        d1_store.update_values(range_a1, values, raw=raw)
        return
    req = _service().spreadsheets().values().update(
        spreadsheetId=SPREADSHEET_ID,
        range=range_a1,
        valueInputOption="RAW" if raw else "USER_ENTERED",
        body={"values": values},
    )
    _execute(req, idempotent=True)


def clear_values(range_a1: str) -> None:
    """Clear all values in an A1 range (values only -- formatting and the tab
    itself survive). Idempotent: clearing an already-clear range is a no-op, so
    _execute may retry it safely on 429/5xx/transport ambiguity.

    Exists for the daily-refreshed report tabs (census_v2.py's rollup tab): the
    row COUNT shrinks between runs, so an overwrite of A2 downward would leave a
    previous, longer run's tail rows stranded below the new data. Clearing the
    open-ended data range first -- e.g. 'Tab'!A2:Z -- removes that tail. Scope it
    to ONE tab's range at the call site; this function does not, and must not,
    reach across tabs."""
    if _d1_range(range_a1):
        from . import d1_store
        d1_store.clear_values(range_a1)
        return
    req = _service().spreadsheets().values().clear(
        spreadsheetId=SPREADSHEET_ID,
        range=range_a1,
        body={},
    )
    _execute(req, idempotent=True)


def append_rows(tab: str, rows: list[list], expected_width: int) -> int:
    """Append in batches of 34, INSERT_ROWS + USER_ENTERED (existing contract).
    Every row is validated to exactly expected_width before any call: column
    count errors cause silent row-level data shifts, so this is a hard check.
    Appends are non-idempotent: _execute retries them on 429 only (rejected,
    never executed), not on 5xx/transport ambiguity."""
    for i, row in enumerate(rows):
        if len(row) != expected_width:
            raise ValueError(
                f"Row {i} has {len(row)} columns, expected {expected_width}. "
                "Refusing to write: width mismatch shifts data silently."
            )
    if _d1_tab(tab):
        from . import d1_store
        return d1_store.append_rows(tab, rows, expected_width)
    written = 0
    for start in range(0, len(rows), WRITE_BATCH_ROWS):
        batch = rows[start : start + WRITE_BATCH_ROWS]
        req = _service().spreadsheets().values().append(
            spreadsheetId=SPREADSHEET_ID,
            range=f"'{tab}'!A:A",
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body={"values": batch},
        )
        _execute(req, idempotent=False)
        written += len(batch)
    return written


def verify_header(tab: str, expected) -> None:
    """Abort-before-write discipline: the header must match the schema exactly.

    `expected` is NORMALIZED to a list before comparing, and that is
    load-bearing, not tidiness. A list never equals a tuple in Python, so
    passing `Schema.columns` -- which is a tuple, deliberately, so the single
    order-of-truth cannot be mutated through a Schema -- would raise
    "Header mismatch" against a PERFECTLY CORRECT header, on every call. The
    fix lives here rather than at the call sites because the trap is set for
    every future caller, not just today's three."""
    expected = list(expected)
    if not expected:
        # An empty schema would verify vacuously: actual_row[:0] == [] for ANY
        # header, so the check would pass while comparing nothing. Refuse it --
        # a caller reaching here with nothing to compare is a bug at the caller.
        raise ValueError(f"verify_header on '{tab}' with an empty column list: "
                         "nothing to compare, which would pass vacuously.")
    actual = get_values(f"'{tab}'!1:1")
    actual_row = actual[0] if actual else []
    if [c.strip() for c in actual_row[: len(expected)]] != expected:
        raise RuntimeError(
            f"Header mismatch on '{tab}'.\nExpected: {expected}\nFound:    {actual_row}\n"
            "Aborting: never write blindly by position."
        )


def verify_schemas(*schemas) -> None:
    """verify_header for each Schema a stage writes to, before it writes any
    of them. One call site per stage, listing every tab that stage touches.

    Stages write by DERIVED position (core.Schema turns a column name into a
    letter), so a header that has drifted from the column list means those
    writes land in the wrong column -- silently, since the API accepts any
    valid A1 range. This is the only thing that compares the code's idea of
    the schema against the live sheet.

    Call it BEFORE the stage's first read and outside any try/except that
    turns an exception into sheet state: poster.run's handler writes
    "Failed: ..." by position and counts toward B2, so a drift caught inside
    it would both write into the suspect tab and latch the breaker."""
    for schema in schemas:
        verify_header(schema.tab, schema.columns)


def load_engagement_schema() -> Schema:
    """Read the Engagement Log's LIVE header row and build a Schema from it --
    issue #201 (2026-08-15, ACTIVE INCIDENT). Call this ONCE per stage `run()`
    (same placement discipline as verify_schemas: before the stage's first
    other read, so a missing column aborts having written nothing) and use
    the Schema it returns for every read/write against this tab for the rest
    of that wake -- NOT the module-level `core.ENGAGEMENT`, which is the
    static 32-name list and is no longer what any stage resolves ranges from.

    UNLIKE verify_header/verify_schemas (still used for QUEUE and SCORED,
    unchanged, exact position match): this only asserts every name in
    core.ENGAGEMENT_LOG_REQUIRED_COLUMNS is PRESENT somewhere in the live
    header. A human inserting a column anywhere, reordering columns, or
    renaming a column that is NOT in that required list, no longer halts the
    pipeline -- the returned Schema simply resolves each required name to
    whatever physical position it holds today, and treats every other column
    in the live header as extra data this code never names.

    Raises RuntimeError naming the missing column(s) if any required name is
    absent -- this is the one way this tab can still abort a wake, and it is
    deliberate: a required name silently absent would mean some OTHER read or
    write in this stage resolves to the wrong column, or raises its own
    unrelated-looking ValueError deep in a call chain instead of a clear
    message naming the real problem up front."""
    header = get_values(f"'{ENGAGEMENT_LOG_TAB}'!1:1")
    row = [c.strip() for c in (header[0] if header else [])]
    missing = [c for c in ENGAGEMENT_LOG_REQUIRED_COLUMNS if c not in row]
    if missing:
        raise RuntimeError(
            f"Missing required column(s) on '{ENGAGEMENT_LOG_TAB}': {missing}\n"
            f"Live header: {row}\n"
            "Aborting: a required column must be present under its exact name "
            "somewhere in the header -- position, order and any extra or "
            "renamed non-required column are no longer checked for this tab."
        )
    return Schema(ENGAGEMENT_LOG_TAB, tuple(row))


def verify_engagement_schema_fresh(eng_schema: Schema) -> None:
    """Re-reads the Engagement Log's live header RIGHT NOW and asserts it is
    byte-for-byte IDENTICAL (same names, same order, same count) to
    `eng_schema.columns` -- the snapshot a stage's own load_engagement_schema()
    call captured at the top of ITS wake. Call this immediately before any
    write already PLANNED from `eng_schema`'s resolved column letters --
    detection.run's per-row capture write, inbound_generation.run/run_dm's
    batched draft write -- so a write in flight against a now-stale schema is
    caught before it lands, not after.

    UNLIKE load_engagement_schema (which only checks that every REQUIRED name
    is present SOMEWHERE, tolerant of extra/renamed/reordered non-required
    columns -- issue #201's fix): this is exact-equality on the WHOLE header,
    because a write already planned against `eng_schema` trusts every one of
    its resolved letters, required or not, and a single column inserted or
    reordered ANYWHERE before the columns this write touches shifts every
    position after it.

    THE INCIDENT THIS EXISTS FOR (issue #205, 2026-08-15): 6 Engagement Log
    rows had both detection's capture write AND generation's draft write land
    ONE physical column left of where the CURRENT header said they belonged.
    Root cause, mechanically reproduced: each stage's run() builds its Schema
    ONCE via load_engagement_schema() and reuses it for the rest of that
    wake's writes; a human inserting a column into the live header between
    that snapshot and the write executing leaves the write resolving letters
    against a layout that no longer matches reality, with nothing to catch
    it. This function is that catch.

    Raises core.SchemaDriftError (a RuntimeError subclass) naming the drift
    if the live header no longer equals the snapshot. The caller's job is to
    treat that as FATAL -- abort the write, let it propagate -- rather than
    swallow it as an ordinary per-row failure: a schema that has drifted once
    is not safe to keep resolving MORE writes from in the same wake."""
    header = get_values(f"'{ENGAGEMENT_LOG_TAB}'!1:1")
    row = [c.strip() for c in (header[0] if header else [])]
    expected = list(eng_schema.columns)
    if row != expected:
        raise SchemaDriftError(
            f"Engagement Log header drifted mid-wake -- the schema this wake's "
            f"writes were planned from no longer matches the live header.\n"
            f"Schema snapshot ({len(expected)} cols): {expected}\n"
            f"Live header now ({len(row)} cols):      {row}\n"
            "Aborting: a write already planned from the stale schema would "
            "land in the wrong physical column (see issue #205)."
        )


def ensure_tab(tab: str, header: list[str]) -> bool:
    """Create `tab` with `header` if it does not exist; verify it if it does.
    Returns True when it created the tab, False when it already existed.

    Why this exists rather than "just add the tab by hand": a probe/report tab
    whose header a human has to transcribe is a silent-corruption risk. Every
    writer in this codebase appends BY POSITION (see append_rows's
    expected_width and verify_header's "never write blindly by position"), so a
    single mistyped or transposed column name does not fail loudly -- it shifts
    every value one column left and produces a table that looks plausible and
    is wrong. That failure mode is worse for a provenance tab than for most,
    because the whole point of one is to be trusted later about what produced
    what.

    Deliberately NOT used by any pipeline stage. The daily stages write to tabs
    that must already exist with a reviewed schema, and auto-creating one there
    would paper over a misconfigured sheet -- exactly the class of thing
    verify_header is there to catch. This is for offline probe/report scripts
    that own their own tab outright.

    Idempotent: safe to call every run. When the tab exists it delegates to
    verify_header, so a drifted header still aborts before any write."""
    if _tab_exists(tab):
        actual = [c.strip() for c in ((get_values(f"'{tab}'!1:1") or [[]])[0])]
        if actual == header:
            return False
        # SAFE WIDENING, and only this one shape. When the existing header is an
        # exact PREFIX of the new one, the schema grew to the right: every
        # existing column keeps its index, and older rows simply carry blanks in
        # the added columns. Nothing shifts, so the append-by-position contract
        # every writer here depends on still holds.
        #
        # Any OTHER mismatch -- a rename, a reorder, a removal -- would move data
        # underneath rows already written, which is the exact silent corruption
        # verify_header exists to prevent. Those still raise.
        #
        # Concretely: Generation_Probe went 23 -> 28 columns at P67 when the
        # value-proposition columns landed. Without this the next probe run
        # aborts against a tab written by the previous one, and the fix a hurried
        # operator reaches for -- deleting the tab -- throws away the only
        # provenance rows we have.
        if header[: len(actual)] == actual:
            update_values(f"'{tab}'!A1", [header])
            verify_header(tab, header)  # read back; never trust the write
            return False
        verify_header(tab, header)  # not a prefix -> raises, with its own diff
        return False
    _add_tab(tab)
    update_values(f"'{tab}'!A1", [header])
    verify_header(tab, header)  # read back: never trust the write
    return True


def ensure_columns(tab: str, required: list[str]) -> list[str]:
    """Append any column in `required` that is not already present in `tab`'s
    header, at the END, in the order given. Returns the ACTUAL resulting
    header -- read back after the write, per this module's own read-back
    discipline (see append_rows/ensure_tab); never trust the write call's own
    response.

    Never reorders, never removes, never renames. A human-added column (P68:
    Derek and the owner hand-added `Revised comment` to `Generation_Probe`)
    keeps whatever position it already has and survives untouched -- this
    function only ever adds to the header, never edits an existing cell in it.

    Why this exists instead of `ensure_tab`'s SAFE WIDENING: that widening
    fires only when the existing header is an exact PREFIX of the caller's
    target header, i.e. the schema only ever grew by appending to a fixed
    constant. Two things break that assumption: a patch that INSERTS new
    columns mid-schema instead of appending (P67 put five value-prop columns
    after `Closer_Family_Name` instead of at the end, so the old header
    stopped being a prefix of the new one), and a human adding their own
    column out of band (legitimate -- Derek/the owner use this tab, and
    their column must not move or vanish). `ensure_columns` sidesteps both:
    it never compares the actual header to a fixed target header at all, it
    only asks "which of my required columns is missing from whatever is
    actually there" and appends those, so a human column that is not in
    `required` is simply never touched, wherever it sits.

    If the tab does not exist yet, it is created with `required` as its
    header (reuses `ensure_tab`'s creation path)."""
    if not _tab_exists(tab):
        ensure_tab(tab, required)
        actual = [c.strip() for c in ((get_values(f"'{tab}'!1:1") or [[]])[0])]
        return actual

    actual = [c.strip() for c in ((get_values(f"'{tab}'!1:1") or [[]])[0])]
    missing = [c for c in required if c not in actual]
    if not missing:
        return actual

    new_header = actual + missing
    update_values(f"'{tab}'!A1", [new_header])
    written = [c.strip() for c in ((get_values(f"'{tab}'!1:1") or [[]])[0])]  # read back; never trust the write
    return written


def row_count(tab: str) -> int:
    return len(get_values(f"'{tab}'!A:A"))


def batch_update_values(data: list[dict], *, echo: bool = False, raw: bool = True) -> dict:
    """One values.batchUpdate for N ranges -- a SINGLE write request against the
    60/min quota, replacing N update_values calls. data = [{"range": A1,
    "values": [[...]]}, ...].

    Overwrites (like update_values), never appends, so it is idempotent:
    _execute retries it on 429/5xx/transport safely -- a retry re-writes the same
    values. (This is why the append path uses idempotent=False and this does NOT.)

    echo=True sets includeValuesInResponse so the response echoes the written
    values per range (responseValueRenderOption=UNFORMATTED_VALUE for a clean
    equality check) -- write + per-range confirm in one call, no separate read.
    Returns the raw BatchUpdateValuesResponse (has totalUpdatedCells and, when
    echo, responses[].updatedData.values). Empty data is a no-op, no request."""
    if not data:
        return {"totalUpdatedCells": 0, "responses": []}
    if _d1_tabs():
        to_d1 = [i for i, d in enumerate(data) if _d1_range(d["range"])]
        if to_d1:
            # Split by backend, run each, reassemble responses in request order.
            # A mixed batch is NOT atomic across the two stores; callers that
            # need all-or-nothing must keep a batch on one backend.
            from . import d1_store
            d1_idx = set(to_d1)
            rest = [d for i, d in enumerate(data) if i not in d1_idx]
            d1_resp = d1_store.batch_update_values(
                [data[i] for i in to_d1], echo=echo, raw=raw)
            sh_resp = (batch_update_values(rest, echo=echo, raw=raw) if rest
                       else {"totalUpdatedCells": 0, "responses": []})
            d1_it = iter(d1_resp.get("responses") or [])
            sh_it = iter(sh_resp.get("responses") or [])
            responses = [next(d1_it, {}) if i in d1_idx else next(sh_it, {})
                         for i in range(len(data))]
            return {"totalUpdatedCells": (d1_resp.get("totalUpdatedCells", 0)
                                          + sh_resp.get("totalUpdatedCells", 0)),
                    "responses": responses}
    req = _service().spreadsheets().values().batchUpdate(
        spreadsheetId=SPREADSHEET_ID,
        body={
            "valueInputOption": "RAW" if raw else "USER_ENTERED",
            "data": data,
            "includeValuesInResponse": echo,
            "responseValueRenderOption": "UNFORMATTED_VALUE",
        },
    )
    return _execute(req, idempotent=True)


def batch_get_values(ranges: list[str]) -> list[list]:
    """One values.batchGet for N ranges (a single read request). Returns a list
    aligned by index with `ranges` -- each element the range's rows, [] if the
    range is empty. Empty ranges input is a no-op, no request."""
    if not ranges:
        return []
    if _d1_tabs():
        to_d1 = [i for i, r in enumerate(ranges) if _d1_range(r)]
        if to_d1:
            from . import d1_store
            d1_idx = set(to_d1)
            rest = [r for i, r in enumerate(ranges) if i not in d1_idx]
            d1_vals = iter(d1_store.batch_get_values([ranges[i] for i in to_d1]))
            sh_vals = iter(batch_get_values(rest) if rest else [])
            return [next(d1_vals) if i in d1_idx else next(sh_vals, [])
                    for i in range(len(ranges))]
    req = _service().spreadsheets().values().batchGet(
        spreadsheetId=SPREADSHEET_ID, ranges=ranges,
    )
    resp = _execute(req, idempotent=True)
    return [vr.get("values", []) for vr in resp.get("valueRanges", [])]
