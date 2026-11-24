"""Offline tests for src/d1_store.py and the D1_TABS routing in src/sheets.py.

No network, no keys, no spend: the store runs on an in-memory sqlite3
(SqliteExecutor), the Sheets API is a fake that records every call, and the
D1 REST executor is driven by a fake HTTP session.

Run: python tests_d1_store.py
"""
import json
import os
import sys

sys.path.insert(0, ".")
for _k in ("D1_TABS", "D1_ACCOUNT_ID", "D1_DATABASE_ID", "CLOUDFLARE_API_TOKEN",
           "D1_LOCAL_PATH"):
    os.environ.pop(_k, None)

from src import d1_store as d1      # noqa: E402
from src import sheets              # noqa: E402
from src import queue_sync          # noqa: E402

fails = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name
          + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        fails.append(name)


def raises(fn, exc=Exception):
    try:
        fn()
    except exc:
        return True
    except Exception:  # noqa: BLE001 -- wrong type is a fail, not a crash
        return False
    return False


def attempt(fn):
    """Run fn; return its value, or the exception it raised. Lets a routing
    check FAIL BY NAME when a mutant makes the call raise, instead of the
    traceback aborting the suite before the check can say what broke."""
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001
        return exc


def fresh():
    ex = d1.SqliteExecutor()
    d1.set_executor(ex)
    d1.reset_stats()
    return ex


def stored_rows(ex, tab):
    return [r for (r,) in ex.conn.execute(
        "SELECT r FROM grid_rows WHERE tab = ? ORDER BY r", (tab,))]


# --- A1 parsing -------------------------------------------------------------

check("split_tab: quoted name with a space",
      d1.split_tab("'Scored Posts'!A2:D") == ("Scored Posts", "A2:D"))
check("split_tab: unquoted name", d1.split_tab("Run_Log!A2:D") == ("Run_Log", "A2:D"))
check("split_tab: doubled quote unescapes", d1.split_tab("'It''s'!A1") == ("It's", "A1"))
check("split_tab: bare whole-tab name", d1.split_tab("Queue") == ("Queue", ""))
check("split_tab: quoted whole tab", d1.split_tab("'Scored Posts'") == ("Scored Posts", ""))
for _bare in ("A2:D", "W9:X9", "X9", "1:1", "A:A"):
    check(f"split_tab: bare reference {_bare} has no tab (first sheet)",
          d1.split_tab(_bare) == (None, _bare), d1.split_tab(_bare))
check("split_tab: trailing junk after quoted name raises",
      raises(lambda: d1.split_tab("'Tab'A1"), d1.D1Error))

check("col_index: A=1, Z=26, AA=27, AF=32",
      [d1.col_index(x) for x in ("A", "Z", "AA", "AF")] == [1, 26, 27, 32])
check("parse_box: whole tab", d1.parse_box("") == (1, 1, None, None, False))
check("parse_box: 1:1 is row 1, every column", d1.parse_box("1:1") == (1, 1, 1, None, False))
check("parse_box: A:A is column A, every row", d1.parse_box("A:A") == (1, 1, None, 1, False))
check("parse_box: A2:D open-ended rows", d1.parse_box("A2:D") == (2, 1, None, 4, False))
check("parse_box: A957:AF966 bounded", d1.parse_box("A957:AF966") == (957, 1, 966, 32, False))
check("parse_box: single cell X9 is an anchor", d1.parse_box("X9") == (9, 24, 9, 24, True))
check("parse_box: lower-case letters", d1.parse_box("b2:c3") == (2, 2, 3, 3, False))
check("parse_box: end before start raises", raises(lambda: d1.parse_box("A5:B2"), d1.D1Error))
check("parse_box: three parts raise", raises(lambda: d1.parse_box("A1:B2:C3"), d1.D1Error))
check("parse_box: garbage raises", raises(lambda: d1.parse_box("A-1"), d1.D1Error))

# --- value conversion -------------------------------------------------------

check("cell_str: bools are TRUE/FALSE",
      (d1.cell_str(True, False), d1.cell_str(False, True)) == ("TRUE", "FALSE"))
check("cell_str: integral float drops .0", d1.cell_str(5.0, False) == "5")
check("cell_str: fractional float keeps digits", d1.cell_str(2.5, False) == "2.5")
check("cell_str: int", d1.cell_str(7, False) == "7")
check("cell_str: RAW keeps a leading apostrophe", d1.cell_str("'0123", False) == "'0123")
check("cell_str: USER_ENTERED strips one apostrophe", d1.cell_str("''x", True) == "'x")

# --- the store --------------------------------------------------------------

ex = fresh()
# First narrow (projected) read in the suite, via attempt(): if projection
# breaks by raising, this FAILS BY NAME before later reads crash the run.
d1.add_tab("T0")
d1.update_values("'T0'!A1", [["v", "w"]])
check("projection: a narrow read round-trips (named guard, runs first)",
      attempt(lambda: d1.get_values("'T0'!A1:B1")) == [["v", "w"]],
      attempt(lambda: d1.get_values("'T0'!A1:B1")))
d1.drop_tab("T0")
check("unknown tab: tab_exists is False", d1.tab_exists("T") is False)
check("unknown tab: get raises like Sheets' unparseable range",
      raises(lambda: d1.get_values("'T'!A1"), d1.D1Error))
check("unknown tab: update raises", raises(lambda: d1.update_values("'T'!A1", [["x"]]), d1.D1Error))
d1.add_tab("T")
check("add_tab: tab now exists", d1.tab_exists("T"))
check("add_tab: second add raises (addSheet does)", raises(lambda: d1.add_tab("T"), d1.D1Error))
check("empty tab reads []", d1.get_values("'T'!A:Z") == [])

d1.update_values("'T'!A1", [["Id", "Name", "Status"]])
check("single-cell anchor grows to fit the header",
      d1.get_values("'T'!1:1") == [["Id", "Name", "Status"]])
d1.update_values("'T'!A3:C3", [["a", None, "c"]])
check("interior empty row reads as [], None-skipped cell reads as ''",
      d1.get_values("'T'!A1:C") == [["Id", "Name", "Status"], [], ["a", "", "c"]],
      d1.get_values("'T'!A1:C"))
d1.update_values("'T'!B3", [["x"]])
d1.update_values("'T'!A3:C3", [["q", None, "z"]])
check("None leaves the stored cell alone", d1.get_values("'T'!A3:C3") == [["q", "x", "z"]])
d1.update_values("'T'!C3", [[""]])
check("'' clears a cell and the row is trimmed", d1.get_values("'T'!A3:C3") == [["q", "x"]])
check("column read A:A", d1.get_values("'T'!A:A") == [["Id"], [], ["q"]])
check("offset box B2:C returns from column B, row 2",
      d1.get_values("'T'!B2:C") == [[], ["x"]])
check("whole-tab read", d1.get_values("T") == [["Id", "Name", "Status"], [], ["q", "x"]])
d1.update_values("'T'!A3:B3", [["", ""]])
check("a row cleared to nothing is deleted, not stored empty",
      stored_rows(ex, "T") == [1], stored_rows(ex, "T"))
check("trailing empty rows are trimmed from a read", d1.get_values("'T'!A1:C9") == [["Id", "Name", "Status"]])

check("bounded range: too many columns raises",
      raises(lambda: d1.update_values("'T'!A5:B5", [["1", "2", "3"]]), d1.D1Error))
check("bounded range: too many rows raises",
      raises(lambda: d1.update_values("'T'!A5:B5", [["1"], ["2"]]), d1.D1Error))
check("open-ended rows A5:B take any row count",
      not raises(lambda: d1.update_values("'T'!A5:B", [["1"], ["2"], ["3"]])))
check("RAW write keeps the apostrophe", (d1.update_values("'T'!D1", [["'x"]], raw=True)
                                         or d1.get_values("'T'!D1")) == [["'x"]])
d1.update_values("'T'!D1", [["'y"]], raw=False)
check("USER_ENTERED write strips the apostrophe", d1.get_values("'T'!D1") == [["y"]])
d1.update_values("'T'!D1", [[""]])
check("unicode round-trips", (d1.update_values("'T'!B5", [["café — ✓"]])
                              or d1.get_values("'T'!B5")) == [["café — ✓"]])

d1.clear_values("'T'!A2:Z")
check("clear A2:Z keeps the header, drops the data rows",
      d1.get_values("T") == [["Id", "Name", "Status"]] and stored_rows(ex, "T") == [1])
d1.update_values("'T'!A2:C2", [["k", "l", "m"]])
d1.clear_values("'T'!B2:B")
check("clear one column leaves its neighbours", d1.get_values("'T'!A2:C2") == [["k", "", "m"]])
check("a narrowed read trims the cut row's trailing empty cell",
      d1.get_values("'T'!A2:B2") == [["k"]], d1.get_values("'T'!A2:B2"))

# append
ex = fresh()
d1.add_tab("L")
d1.update_values("'L'!A1", [["a", "b"]])
_before = ex.requests
check("append: width mismatch raises before any request",
      raises(lambda: d1.append_rows("L", [["1", "2"], ["3"]], 2), ValueError)
      and ex.requests == _before)
_before = ex.requests
check("append: returns the row count", d1.append_rows("L", [[str(i), "v"] for i in range(70)], 2) == 70)
check("append: 70 rows go out in 34-row batches (3 requests)", ex.requests - _before == 3,
      ex.requests - _before)
_rows = d1.get_values("'L'!A2:B")
check("append: rows land in order after the header",
      len(_rows) == 70 and _rows[0] == ["0", "v"] and _rows[-1] == ["69", "v"])
d1.update_values("'L'!A80", [["gap-end", "x"]])
d1.append_rows("L", [["after", "gap"]], 2)
check("append: lands after the LAST non-empty row", d1.get_values("'L'!A81:B81") == [["after", "gap"]])
d1.append_rows("L", [["'007", True]], 2)
check("append: USER_ENTERED + value conversion", d1.get_values("'L'!A82:B82") == [["007", "TRUE"]])
check("append: missing tab raises", raises(lambda: d1.append_rows("Nope", [["1"]], 1), d1.D1Error))

# batch get / update
ex = fresh()
for _t in ("P", "Q"):
    d1.add_tab(_t)
d1.update_values("'P'!A1", [["p1"], ["p2"]])
d1.update_values("'Q'!A1", [["q1"]])
_before = ex.requests
_got = d1.batch_get_values(["'Q'!A:A", "'P'!A2", "'P'!A:A"])
check("batch_get: aligned by index across tabs", _got == [[["q1"]], [["p2"]], [["p1"], ["p2"]]], _got)
check("batch_get: one request for N ranges", ex.requests - _before == 1)
check("batch_get: empty input, no request", d1.batch_get_values([]) == [])

d1.update_values("'P'!B1", [["keep"]])
_resp = d1.batch_update_values([{"range": "'P'!B1", "values": [[None]]},
                                {"range": "'Q'!B1", "values": [["Synced"]]}], echo=True)
check("batch_update echo is READ BACK (a None write echoes the stored value)",
      _resp["responses"][0]["updatedData"]["values"] == [["keep"]], _resp)
check("batch_update echo carries the written value",
      _resp["responses"][1]["updatedData"]["values"] == [["Synced"]])
check("batch_update: totalUpdatedCells counts non-None cells", _resp["totalUpdatedCells"] == 1)
check("batch_update: empty data is a no-op", d1.batch_update_values([]) ==
      {"totalUpdatedCells": 0, "responses": []})
check("batch_update: bounded overflow raises before writing",
      raises(lambda: d1.batch_update_values([{"range": "'P'!C1", "values": [["ok"]]},
                                             {"range": "'P'!A1:A1", "values": [["a", "b"]]}]),
             d1.D1Error) and d1.get_values("'P'!C1") == [])

# column projection: a narrow read asks for just its cells, not whole rows
class _Spy:
    """Wraps an executor, keeps every SQL statement and every returned row."""
    def __init__(self, inner):
        self.inner, self.sql, self.rows = inner, [], []

    def execute(self, stmts, *, idempotent):
        res = self.inner.execute(stmts, idempotent=idempotent)
        self.sql += [s for s, _ in stmts]
        for r in res:
            self.rows += r["rows"]
        return res


ex = fresh()
d1.add_tab("W")
d1.copy_rows_in("W", [["h1", "h2", "h3", "h4", "h5", "h6"],
                      ["a", "", "c"],
                      [],
                      ["", "", "", "", "", "f"],
                      ["x", "y"],
                      ["", "", "", "", "e"]])
_ranges = ["'W'!A:A", "'W'!B:B", "'W'!C2:C", "'W'!E:E", "'W'!F2:F", "'W'!G:G",
           "'W'!A2:B", "'W'!B:C", "'W'!C2:F", "'W'!D3:E5", "'W'!A1:A1", "'W'!F6",
           "'W'!A2:F", "'W'!A:Z", "W", "'W'!2:4"]
_projected = d1.batch_get_values(_ranges)
_saved = d1.PROJECT_MAX_COLS
d1.PROJECT_MAX_COLS = 0          # the whole-row path is the reference
_reference = d1.batch_get_values(_ranges)
d1.PROJECT_MAX_COLS = _saved
for _rng, _p, _ref in zip(_ranges, _projected, _reference):
    check(f"projection: {_rng} reads the same as the whole-row path", _p == _ref,
          f"{_p} != {_ref}")
check("projection: reference path is not trivially empty",
      _reference[0] == [["h1"], ["a"], [], [], ["x"]] and _reference[4] == [[], [], ["f"]],
      _reference[:5])

_spy = _Spy(ex)
d1.set_executor(_spy)
d1._schema_ready = True
d1.get_values("'W'!B:B")
check("projection: a one-column read never selects the whole-row vals",
      _spy.rows and all("vals" not in r for r in _spy.rows)
      and not any(s == d1._ROWS_SQL for s in _spy.sql), _spy.sql)
check("projection: the one-column read asks json_extract for that column only",
      any("json_extract(vals, '$[1]')" in s and "$[0]" not in s and "$[2]" not in s
          for s in _spy.sql), _spy.sql)
_spy.sql, _spy.rows = [], []
d1.get_values("'W'!A:D")
check(f"projection: {d1.PROJECT_MAX_COLS} columns is still projected",
      any("json_extract" in s for s in _spy.sql), _spy.sql)
_spy.sql, _spy.rows = [], []
d1.get_values("'W'!A:E")
check(f"projection: {d1.PROJECT_MAX_COLS + 1} columns reads whole rows",
      d1._ROWS_SQL in _spy.sql and not any("json_extract" in s for s in _spy.sql), _spy.sql)
_spy.sql, _spy.rows = [], []
d1.get_values("W")
check("projection: an unbounded whole-tab read reads whole rows",
      d1._ROWS_SQL in _spy.sql, _spy.sql)
_spy.sql, _spy.rows = [], []
d1.update_values("'W'!B5", [["y2"]])
check("projection: writes still merge into whole stored rows",
      d1.get_values("'W'!A5:C5") == [["x", "y2"]] and any(s == d1._ROWS_SQL for s in _spy.sql),
      _spy.sql)
d1.set_executor(ex)
d1._schema_ready = True

d1.copy_rows_in("Copy", [["h1", "h2"], [], ["x", ""], ["y", "z"]])
check("copy_rows_in loads a tab as-is", d1.get_values("Copy") == [["h1", "h2"], [], ["x"], ["y", "z"]])
d1.drop_tab("Copy")
check("drop_tab removes tab and rows",
      not d1.tab_exists("Copy") and stored_rows(ex, "Copy") == [])
check("stats count requests and rows", d1.stats["requests"] > 0 and d1.stats["rows_written"] > 0)

# executor selection
d1.set_executor(None)
check("no backend configured: fails closed (never falls back to Sheets)",
      raises(lambda: d1.tab_exists("T"), RuntimeError))
os.environ["D1_LOCAL_PATH"] = ":memory:"
check("D1_LOCAL_PATH selects SqliteExecutor", isinstance(d1.executor_from_env(), d1.SqliteExecutor))
os.environ.pop("D1_LOCAL_PATH")

# --- routing through src/sheets.py ----------------------------------------

class _Req:
    def __init__(self, log, kind, kw, answer):
        self.log, self.kind, self.kw, self.answer = log, kind, kw, answer

    def execute(self):
        self.log.append((self.kind, self.kw))
        return self.answer(self.kind, self.kw)


class _FakeSheets:
    """Records every Sheets call; answers values reads with a fixed grid."""

    def __init__(self):
        self.log = []

    def _answer(self, kind, kw):
        if kind == "get":
            return {"values": [["sheets:" + kw["range"]]]}
        if kind == "batchGet":
            return {"valueRanges": [{"values": [["sheets:" + r]]} for r in kw["ranges"]]}
        if kind == "batchUpdate":
            data = kw["body"]["data"]
            return {"totalUpdatedCells": len(data),
                    "responses": [{"updatedRange": d["range"]} for d in data]}
        if kind == "meta":
            return {"sheets": [{"properties": {"title": "Sheet1"}}]}
        return {}

    def spreadsheets(self):
        fake = self

        class _S:
            def values(self):
                class _V:
                    def __getattr__(self, kind):
                        return lambda **kw: _Req(fake.log, kind, kw, fake._answer)
                return _V()

            def get(self, **kw):
                return _Req(fake.log, "meta", kw, fake._answer)

            def batchUpdate(self, **kw):
                return _Req(fake.log, "addSheet", kw, fake._answer)
        return _S()


_real_service = sheets._service
fake = _FakeSheets()
sheets._service = lambda: fake
ex = fresh()

os.environ.pop("D1_TABS", None)
check("D1_TABS unset: nothing routes", not sheets._d1_range("'Run_Log'!A1") and sheets._d1_tabs() == frozenset())
check("D1_TABS unset: get_values goes to Sheets",
      sheets.get_values("'Run_Log'!A1") == [["sheets:'Run_Log'!A1"]] and ex.requests == 0)
fake.log.clear()
attempt(lambda: sheets.append_rows("Run_Log", [["a"]], 1))
attempt(lambda: sheets.ensure_tab("Sheet1", ["sheets:'Sheet1'!1:1"]))
check("D1_TABS unset: append_rows and ensure_tab go to Sheets, D1 untouched",
      [k for k, _ in fake.log] == ["append", "meta", "get"] and ex.requests == 0,
      ([k for k, _ in fake.log], ex.requests))

os.environ["D1_TABS"] = " Run_Log , Probe Tab "
check("D1_TABS parses a comma list and trims", sheets._d1_tabs() == frozenset({"Run_Log", "Probe Tab"}))
check("bare range never routes to D1 (Sheets' first sheet)", not sheets._d1_range("A2:D"))
check("unlisted tab stays on Sheets", not sheets._d1_range("'Queue'!A1"))
fake.log.clear()
sheets.append_rows("Queue", [["a"]], 1)
check("unlisted tab: append_rows goes to Sheets", [k for k, _ in fake.log] == ["append"]
      and ex.requests == 0)
fake.log.clear()
check("ensure_tab on a D1 tab creates it there",
      attempt(lambda: sheets.ensure_tab("Run_Log", ["Ts", "Stage", "Note"])) is True)
check("ensure_tab on a D1 tab: second call verifies, no create",
      attempt(lambda: sheets.ensure_tab("Run_Log", ["Ts", "Stage", "Note"])) is False)
check("ensure_tab on a D1 tab never asked Sheets for its tab list", fake.log == [], fake.log)
check("ensure_tab prefix widening works on D1",
      attempt(lambda: sheets.ensure_tab("Run_Log", ["Ts", "Stage", "Note", "Extra"])) is False
      and attempt(lambda: sheets.get_values("Run_Log!1:1")) == [["Ts", "Stage", "Note", "Extra"]])
check("ensure_tab mismatch still raises on D1",
      raises(lambda: sheets.ensure_tab("Run_Log", ["Stage", "Ts"]), RuntimeError))
check("ensure_columns appends a missing column on D1",
      attempt(lambda: sheets.ensure_columns("Run_Log", ["Stage", "New"]))
      == ["Ts", "Stage", "Note", "Extra", "New"])
check("ensure_columns creates a missing D1 tab",
      attempt(lambda: sheets.ensure_columns("Probe Tab", ["a", "b"])) == ["a", "b"])
check("append_rows routes to D1",
      attempt(lambda: sheets.append_rows("Run_Log", [["1", "s", "n", "", ""]] * 3, 5)) == 3)
check("row_count reads D1", attempt(lambda: sheets.row_count("Run_Log")) == 4)
check("verify_header reads D1", not raises(lambda: sheets.verify_header(
      "Run_Log", ("Ts", "Stage", "Note", "Extra", "New"))))
attempt(lambda: sheets.update_values("Run_Log!B2", [["edited"]]))
attempt(lambda: sheets.clear_values("Run_Log!C2:C"))
check("update/clear route to D1", attempt(lambda: sheets.get_values("Run_Log!A2:C2")) == [["1", "edited"]])
check("no D1-routed call touched the Sheets API", fake.log == [], fake.log)

_got = sheets.batch_get_values(["'Queue'!A1", "Run_Log!B2", "'Other'!A1"])
check("mixed batch_get: order preserved, Sheets part gets only its ranges",
      _got == [[["sheets:'Queue'!A1"]], [["edited"]], [["sheets:'Other'!A1"]]]
      and fake.log[-1][1]["ranges"] == ["'Queue'!A1", "'Other'!A1"], _got)
fake.log.clear()
_resp = attempt(lambda: sheets.batch_update_values(
    [{"range": "'Queue'!A1", "values": [["s"]]},
     {"range": "Run_Log!D2", "values": [["d1"]]}], echo=True))
_resp = _resp if isinstance(_resp, dict) else {"responses": [{}, {"updatedData": {}}]}
check("mixed batch_update: responses in request order, totals summed",
      _resp["responses"][0] == {"updatedRange": "'Queue'!A1"}
      and _resp["responses"][1]["updatedData"]["values"] == [["d1"]]
      and _resp["totalUpdatedCells"] == 2, _resp)
check("mixed batch_update: Sheets saw only its own range",
      [[d["range"] for d in kw["body"]["data"]] for _k, kw in fake.log] == [["'Queue'!A1"]],
      fake.log)

# The crash-safety gate reads the echo shape: a D1 echo must satisfy it.
os.environ["D1_TABS"] = "Scored Posts"
d1.add_tab("Scored Posts")
_planned = [{"new_status": "Approved", "queue_sheet_row": 5, "queue_id": "Q5"},
            {"new_status": "Approved", "queue_sheet_row": 6, "queue_id": "Q6"}]
_resp = sheets.batch_update_values([{"range": "'Scored Posts'!A2", "values": [["Approved"]]},
                                    {"range": "'Scored Posts'!A3", "values": [[None]]}], echo=True)
_q, _ok, _bad = queue_sync._confirmed_marks(_planned, _resp)
check("queue_sync gate: confirms the row D1 echoed, refuses the one it did not",
      [p["queue_id"] for p in _ok] == ["Q5"] and len(_bad) == 1, (_ok, _bad))

os.environ.pop("D1_TABS", None)
sheets._service = _real_service

# --- D1 REST executor (fake transport) ------------------------------------

class _Resp:
    def __init__(self, status, payload=None, text=""):
        self.status_code, self._payload, self.text = status, payload, text

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class _Session:
    def __init__(self, script):
        self.script, self.calls, self.headers = list(script), [], {}

    def post(self, url, json=None, timeout=None):
        self.calls.append((url, json))
        nxt = self.script.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


import requests  # noqa: E402

_ok = _Resp(200, {"success": True, "errors": [], "result": [
    {"results": [{"n": 1}], "meta": {"changes": 0, "rows_read": 1, "rows_written": 0}}]})


def _http(script):
    s = _Session(script)
    return d1.D1HttpExecutor("acct", "db", "dummy-not-a-token", session=s,
                             sleep=lambda _s: None), s


hx, sess = _http([_ok])
_out = hx.execute([("SELECT ?", [1])], idempotent=True)
check("http: posts a batch body to the database's /query URL",
      sess.calls[0][0].endswith("/accounts/acct/d1/database/db/query")
      and sess.calls[0][1] == {"batch": [{"sql": "SELECT ?", "params": [1]}]})
check("http: bearer header set", sess.headers.get("Authorization", "").startswith("Bearer "))
check("http: rows and meta parsed",
      _out == [{"rows": [{"n": 1}], "changes": 0, "rows_read": 1, "rows_written": 0}], _out)
hx, sess = _http([_Resp(429, {"success": False}), _ok])
check("http: 429 is retried even when non-idempotent",
      hx.execute([("x", [])], idempotent=False) and len(sess.calls) == 2)
hx, sess = _http([_Resp(503, {"success": False}), _ok])
check("http: 5xx retried when idempotent",
      hx.execute([("x", [])], idempotent=True) and len(sess.calls) == 2)
hx, sess = _http([_Resp(503, {"success": False}), _ok])
check("http: 5xx NOT retried when non-idempotent (append may have committed)",
      raises(lambda: hx.execute([("x", [])], idempotent=False), d1.D1Error) and len(sess.calls) == 1)
hx, sess = _http([requests.ConnectionError("reset"), _ok])
check("http: transport error retried when idempotent",
      hx.execute([("x", [])], idempotent=True) and len(sess.calls) == 2)
hx, sess = _http([requests.ConnectionError("reset"), _ok])
check("http: transport error NOT retried when non-idempotent",
      raises(lambda: hx.execute([("x", [])], idempotent=False), requests.ConnectionError)
      and len(sess.calls) == 1)
hx, sess = _http([_Resp(400, {"success": False, "errors": [{"message": "bad sql"}]})])
check("http: 4xx raises at once with the API's error",
      raises(lambda: hx.execute([("x", [])], idempotent=True), d1.D1Error) and len(sess.calls) == 1)
hx, sess = _http([_Resp(200, {"success": False, "errors": ["nope"]})])
check("http: success:false on a 200 still raises",
      raises(lambda: hx.execute([("x", [])], idempotent=True), d1.D1Error))
hx, sess = _http([_ok])
check("http: result count must match statement count",
      raises(lambda: hx.execute([("x", []), ("y", [])], idempotent=True), d1.D1Error))
hx, sess = _http([_Resp(500, None, "x")] * 7)
check("http: persistent 5xx gives up after MAX_RETRIES",
      raises(lambda: hx.execute([("x", [])], idempotent=True), d1.D1Error)
      and len(sess.calls) == d1.MAX_RETRIES + 1, len(sess.calls))

# read_tab: the whole tab in row chunks (one query can pass D1's 50 MB cap).
fresh()
_rt = [["h1", "h2"], ["a"], [], [], [], [], ["b", "", "c"], [], ["d"]]
d1.copy_rows_in("RT", _rt)
for _n in (1, 2, 3, 4, 100):
    check(f"read_tab: chunk {_n} equals the one-query whole-tab read (gaps cross chunks)",
          d1.read_tab("RT", _n) == d1.get_values("'RT'") == [["h1", "h2"], ["a"], [], [], [], [], ["b", "", "c"], [], ["d"]],
          d1.read_tab("RT", _n))
d1.copy_rows_in("RT0", [])
check("read_tab: an empty tab reads as []", d1.read_tab("RT0") == [])
check("read_tab: a missing tab raises", raises(lambda: d1.read_tab("Nope"), d1.D1Error))

# ---------------------------------------------------------------- d1_tab.py
# The cutover tool (copy-in / check / tail / rollback copy-out). Sheets is a
# list in memory; D1 is the in-memory sqlite store.
import d1_tab  # noqa: E402

H = ["Run_ID", "Status", "Count"]
base = [H, ["r1", "ok", "3"], ["r2", "ok", ""], ["r3", "fail", "0"]]
more = base + [["r4", "ok", "7"], ["r5", "ok", "1"]]

c = d1_tab.compare(base, base)
check("d1_tab compare: identical tabs are identical",
      d1_tab.identical(c) and c.first_mismatch is None, c)
c = d1_tab.compare(base, more)
check("d1_tab compare: D1 longer = healthy, d1_only counted, not identical",
      d1_tab.healthy_after_cutover(c) and not d1_tab.identical(c)
      and c.d1_only == 2 and c.sheets_only == 0, c)
c = d1_tab.compare(more, base)
check("d1_tab compare: rows only in Sheets = NOT healthy (split brain)",
      not d1_tab.healthy_after_cutover(c) and c.sheets_only == 2, c)
c = d1_tab.compare(base, [H, ["r1", "ok", "3"], ["r2", "ok", "X"], ["r3", "fail", "0"]])
check("d1_tab compare: an interior cell difference is found at its sheet row",
      c.first_mismatch == 3 and not d1_tab.healthy_after_cutover(c), c)
c = d1_tab.compare([["a", "", ""], ["b"]], [["a"], ["b", None]])
check("d1_tab compare: trailing blanks / None are not differences",
      d1_tab.identical(c), c)
check("d1_tab copy_out_rows: returns exactly the D1-only tail",
      d1_tab.copy_out_rows(base, more) == [["r4", "ok", "7"], ["r5", "ok", "1"]])
check("d1_tab copy_out_rows: refuses when Sheets has rows D1 lacks",
      raises(lambda: d1_tab.copy_out_rows(more, base), ValueError))
check("d1_tab copy_out_rows: refuses on an interior mismatch",
      raises(lambda: d1_tab.copy_out_rows(base, [H, ["r1", "BAD", "3"]] + more[2:]), ValueError))

# read_sheets must take the Sheets path even when the tab is routed, and put
# D1_TABS back afterwards.
_seen = {}
_real_get = sheets.get_values
sheets.get_values = lambda rng: (_seen.update(rng=rng, tabs=os.environ.get("D1_TABS")), [["x"]])[1]
os.environ["D1_TABS"] = "Run_Log"
got = d1_tab.read_sheets("Run_Log")
check("d1_tab read_sheets: forces the Sheets path (D1_TABS empty during the read)",
      _seen.get("tabs") == "" and got == [["x"]], _seen)
check("d1_tab read_sheets: restores D1_TABS afterwards",
      os.environ.get("D1_TABS") == "Run_Log")
check("d1_tab read_sheets: quotes the tab name", _seen.get("rng") == "'Run_Log'", _seen)
os.environ.pop("D1_TABS", None)
d1_tab.read_sheets("Run_Log")
check("d1_tab read_sheets: leaves D1_TABS unset when it was unset",
      "D1_TABS" not in os.environ)
sheets.get_values = _real_get

# Modes, against a fake Sheets list and the sqlite store.
_sheet = {"rows": []}
_real_rs, _real_wb = d1_tab.read_sheets, d1_tab.write_sheets_below
d1_tab.read_sheets = lambda tab: [list(r) for r in _sheet["rows"]]


def _write_below(tab, start_row, rows):
    if start_row != len(_sheet["rows"]) + 1:   # recorded, not asserted: a
        _sheet["bad_start"] = start_row         # mutant must FAIL BY NAME
    _sheet["rows"].extend(rows)


d1_tab.write_sheets_below = _write_below

fresh()
_sheet["rows"] = [list(r) for r in base]
check("d1_tab copy-in: copies and verifies (exit 0)", d1_tab.mode_copy_in("Run_Log", False) == 0)
check("d1_tab copy-in: D1 now equals the Sheets tab",
      d1_tab.identical(d1_tab.compare(base, d1.get_values("'Run_Log'"))))
check("d1_tab check: exit 0 right after copy-in", d1_tab.mode_check("Run_Log") == 0)
d1.append_rows("Run_Log", [["r4", "ok", "7"]], expected_width=3)
check("d1_tab copy-in: refuses when D1 already holds rows (no --replace)",
      d1_tab.mode_copy_in("Run_Log", False) == 1
      and len(d1.get_values("'Run_Log'")) == 5)
os.environ["D1_TABS"] = "Run_Log"
check("d1_tab copy-in: refuses while the tab is routed, even with --replace",
      d1_tab.mode_copy_in("Run_Log", True) == 1
      and len(d1.get_values("'Run_Log'")) == 5)
check("d1_tab check: D1 ahead of frozen Sheets is healthy (exit 0)",
      d1_tab.mode_check("Run_Log") == 0)
_sheet["rows"].append(["stray", "sheets-only"])
check("d1_tab check: a Sheets-only row is a problem (exit 1)",
      d1_tab.mode_check("Run_Log") == 1)
_sheet["rows"].pop()
check("d1_tab copy-out: refuses while the tab is routed",
      d1_tab.mode_copy_out("Run_Log") == 1 and len(_sheet["rows"]) == 4)
os.environ.pop("D1_TABS", None)
check("d1_tab copy-out: appends the D1-only rows and ends identical (exit 0)",
      d1_tab.mode_copy_out("Run_Log") == 0
      and _sheet["rows"] == base + [["r4", "ok", "7"]] and "bad_start" not in _sheet,
      _sheet)
check("d1_tab copy-out: second run is a no-op",
      d1_tab.mode_copy_out("Run_Log") == 0 and len(_sheet["rows"]) == 5)
_sheet["rows"][2] = ["r2", "EDITED"]
check("d1_tab copy-out: refuses onto a diverged Sheets tab",
      d1_tab.mode_copy_out("Run_Log") == 1 and len(_sheet["rows"]) == 5)
fresh()
_sheet["rows"] = [list(r) for r in base]
d1_tab.mode_copy_in("Run_Log", False)
d1.append_rows("Run_Log", [["r4", "ok", "7"]], expected_width=3)
check("d1_tab copy-in --replace: overwrites D1 with the Sheets rows",
      d1_tab.mode_copy_in("Run_Log", True) == 0
      and d1_tab.identical(d1_tab.compare(base, d1.get_values("'Run_Log'"))))
check("d1_tab main: write modes need --confirm TAB",
      d1_tab.main(["copy-in", "--tab", "Run_Log", "--confirm", "Run_Lo"]) == 1)
# copy-all: every unrouted tab, never a routed one, verified per tab.
P = d1_tab.plan_copy_all(["A", "Run_Log", "B", "C"], {"Run_Log"}, {"B"}, False)
check("d1_tab plan_copy_all: routed skipped, held skipped, new copied, sheet order",
      [(t, a) for t, a, _ in P] == [("A", "copy"), ("Run_Log", "skip"), ("B", "skip"), ("C", "copy")], P)
P = d1_tab.plan_copy_all(["Run_Log", "B"], {"Run_Log"}, {"Run_Log", "B"}, True)
check("d1_tab plan_copy_all: replace refreshes held copies but NEVER a routed tab",
      [(t, a, w) for t, a, w in P][0][1] == "skip" and P[1][1:] == ("copy", "refresh"), P)
check("d1_tab main: copy-all needs --confirm ALL",
      d1_tab.main(["copy-all", "--confirm", "all"]) == 1)

_tabs = {"Run_Log": [list(r) for r in base], "Config": [["Key", "Value"], ["k", "v"]],
         "Boom": [["x"]], "Empty": []}
_real_titles = d1_tab.sheet_tab_titles
d1_tab.sheet_tab_titles = lambda: list(_tabs)
d1_tab.read_sheets = lambda tab: [list(r) for r in _tabs[tab]]
_real_cri = d1.copy_rows_in


def _copy_boom(tab, rows):
    if tab == "Boom":
        raise RuntimeError("simulated D1 failure")
    return _real_cri(tab, rows)


d1.copy_rows_in = _copy_boom
fresh()
d1.copy_rows_in("Run_Log", [H, ["live-only", "ok", "1"]])   # D1 is ahead: routed
os.environ["D1_TABS"] = "Run_Log"
rc = d1_tab.mode_copy_all(False)
check("d1_tab copy-all: one failing tab makes the run exit 1",
      rc == 1, rc)
check("d1_tab copy-all: the tabs after a failure are still copied and match",
      d1.get_values("'Config'") == [["Key", "Value"], ["k", "v"]])
check("d1_tab copy-all: never touches a routed tab",
      d1.get_values("'Run_Log'") == [H, ["live-only", "ok", "1"]])
_tabs.pop("Boom")
_tabs["Config"].append(["k2", "v2"])
check("d1_tab copy-all: second run skips the held copy (no replace) and exits 0",
      d1_tab.mode_copy_all(False) == 0 and len(d1.get_values("'Config'")) == 2)
check("d1_tab copy-all --replace: refreshes the held copy, routed tab untouched",
      d1_tab.mode_copy_all(True) == 0 and len(d1.get_values("'Config'")) == 3
      and d1.get_values("'Run_Log'") == [H, ["live-only", "ok", "1"]])
os.environ.pop("D1_TABS", None)
d1.copy_rows_in = _real_cri
d1_tab.sheet_tab_titles = _real_titles

d1_tab.read_sheets, d1_tab.write_sheets_below = _real_rs, _real_wb

# append: one hand-written row (a breaker-triage TRIAGE row) through the
# router, so after the cutover it lands in D1, not in the frozen Sheets tab.
check("d1_tab build_row: places cells by header, blanks elsewhere",
      d1_tab.build_row(H, {"Count": "4", "Run_ID": "t1"}) == ["t1", "", "4"])
check("d1_tab build_row: refuses an unknown header",
      raises(lambda: d1_tab.build_row(H, {"Nope": "x"}), ValueError))
check("d1_tab build_row: refuses an empty cell set",
      raises(lambda: d1_tab.build_row(H, {}), ValueError))
check("d1_tab build_row: refuses a value starting with '=' (formula on Sheets)",
      raises(lambda: d1_tab.build_row(H, {"Status": "=1+1"}), ValueError))
check("d1_tab build_row: refuses a header name that appears twice",
      raises(lambda: d1_tab.build_row(["A", "A"], {"A": "x"}), ValueError))
check("d1_tab parse_cells: splits on the first '=' only",
      d1_tab.parse_cells(["Status=a=b", " Run_ID =t1"]) == {"Status": "a=b", "Run_ID": "t1"})
check("d1_tab parse_cells: refuses a pair with no '='",
      raises(lambda: d1_tab.parse_cells(["Status"]), ValueError))
check("d1_tab cells_from_args: merges pairs and JSON",
      d1_tab.cells_from_args(["Run_ID=t1"], '{"Status": "TRIAGE", "Count": 2}')
      == {"Run_ID": "t1", "Status": "TRIAGE", "Count": "2"})
check("d1_tab cells_from_args: a header in both is refused, not overwritten",
      raises(lambda: d1_tab.cells_from_args(["Status=a"], '{"Status": "b"}'), ValueError))
check("d1_tab cells_from_args: refuses JSON that is not an object",
      raises(lambda: d1_tab.cells_from_args([], '["Status", "b"]'), ValueError))
check("d1_tab cells_from_args: refuses JSON that does not parse",
      raises(lambda: d1_tab.cells_from_args([], '{"Status": '), ValueError))

fresh()
d1.copy_rows_in("Run_Log", [list(r) for r in base])
os.environ["D1_TABS"] = "Run_Log"
_real_append = sheets.append_rows
_sheets_appends = []
check("d1_tab append (routed): exit 0",
      attempt(lambda: d1_tab.mode_append("Run_Log", {"Run_ID": "t1", "Status": "TRIAGE"})) == 0)
got = d1.get_values("'Run_Log'")
check("d1_tab append (routed): the row is the last D1 row, in header order",
      len(got) == 5 and d1_tab._norm(got[-1]) == ["t1", "TRIAGE"], got)
check("d1_tab append (routed): frozen Sheets is still an exact prefix of D1",
      d1_tab.healthy_after_cutover(d1_tab.compare(base, got)))
check("d1_tab append: refuses an unknown header and writes nothing",
      d1_tab.mode_append("Run_Log", {"Bogus": "x"}) == 1
      and len(d1.get_values("'Run_Log'")) == 5)
os.environ.pop("D1_TABS", None)
_fake_sheet = [list(r) for r in base]
_real_get = sheets.get_values
sheets.get_values = lambda rng: [list(r) for r in _fake_sheet]
sheets.append_rows = lambda tab, rows, expected_width: (
    _sheets_appends.append((tab, rows, expected_width)), _fake_sheet.extend(rows))[1]
check("d1_tab append (not routed): goes to Sheets, exit 0",
      attempt(lambda: d1_tab.mode_append("Run_Log", {"Status": "TRIAGE"})) == 0
      and _sheets_appends == [("Run_Log", [["", "TRIAGE", ""]], 3)], _sheets_appends)
check("d1_tab append (not routed): D1 untouched",
      len(d1.get_values("'Run_Log'")) == 5)
sheets.append_rows = lambda tab, rows, expected_width: None   # write lost
check("d1_tab append: a row count that did not grow is exit 1, not OK",
      d1_tab.mode_append("Run_Log", {"Status": "TRIAGE"}) == 1)
sheets.get_values, sheets.append_rows = _real_get, _real_append
_n = len(d1.get_values("'Run_Log'"))
os.environ["D1_TABS"] = "Run_Log"
_env_set = [k for k in ("D1_ACCOUNT_ID", "D1_DATABASE_ID", "CLOUDFLARE_API_TOKEN",
                        "GOOGLE_SERVICE_ACCOUNT_JSON") if k not in os.environ]
for _k in _env_set:
    os.environ[_k] = "test-only"   # main's env gate; the store is sqlite
check("d1_tab main: append needs --confirm TAB and writes nothing without it",
      d1_tab.main(["append", "--tab", "Run_Log", "--cell", "Status=TRIAGE"]) == 1
      and len(d1.get_values("'Run_Log'")) == _n)
check("d1_tab main: append --cells-json reaches the routed store",
      attempt(lambda: d1_tab.main(["append", "--tab", "Run_Log", "--confirm", "Run_Log",
                                   "--cells-json", '{"Run_ID": "t2"}'])) == 0
      and d1_tab._norm(d1.get_values("'Run_Log'")[-1]) == ["t2"])
check("d1_tab main: a bad --cells-json is refused (exit 1), nothing written",
      d1_tab.main(["append", "--tab", "Run_Log", "--confirm", "Run_Log",
                   "--cells-json", "not json"]) == 1
      and len(d1.get_values("'Run_Log'")) == _n + 1)
os.environ.pop("D1_TABS", None)
for _k in _env_set:
    os.environ.pop(_k, None)

# ------------------------------------------------- workflow wiring (D1 env)
# Once D1_TABS names a tab, any job that reaches the Sheets store without the
# D1 credentials fails on that tab (routing never falls back to Sheets). So
# every env block that carries the Sheets key must carry the D1 four with it.
import pathlib  # noqa: E402

_GSA = "GOOGLE_SERVICE_ACCOUNT_JSON: ${{ secrets.GOOGLE_SERVICE_ACCOUNT_JSON }}"
_D1 = ["D1_TABS: ${{ vars.D1_TABS }}",
       "D1_ACCOUNT_ID: ${{ secrets.D1_ACCOUNT_ID }}",
       "D1_DATABASE_ID: ${{ secrets.D1_DATABASE_ID }}",
       "CLOUDFLARE_API_TOKEN: ${{ secrets.D1_API_TOKEN }}"]


def wiring_problems(text: str) -> list[str]:
    lines = text.split("\n")
    out = []
    for i, ln in enumerate(lines):
        if ln.strip() == _GSA:
            ind = ln[:len(ln) - len(ln.lstrip())]
            got = [x.rstrip("\r") for x in lines[i + 1:i + 1 + len(_D1)]]
            if got != [ind + d for d in _D1]:
                out.append(f"line {i + 1}")
    return out


_wf = sorted(pathlib.Path(".github/workflows").glob("*.yml"))
_bad = {p.name: wiring_problems(p.read_text(encoding="utf-8")) for p in _wf}
_bad = {k: v for k, v in _bad.items() if v}
_n = sum(p.read_text(encoding="utf-8").count(_GSA) for p in _wf)
check("wiring: every Sheets-key env line is followed by the four D1 lines",
      not _bad and _n >= 40, f"{_bad} ({_n} GSA lines)")
check("wiring: the checker flags a missing D1 block",
      wiring_problems(f"    env:\n      {_GSA}\n      OTHER: x\n") == ["line 2"])
check("wiring: the checker flags a wrong indent",
      wiring_problems(f"  {_GSA}\n" + "".join(f"    {d}\n" for d in _D1)) == ["line 1"])
check("wiring: the checker accepts a correct block (CRLF too)",
      wiring_problems(f"  {_GSA}\r\n" + "".join(f"  {d}\r\n" for d in _D1)) == [])

print(f"\n{len(fails)} FAIL")
sys.exit(1 if fails else 0)
