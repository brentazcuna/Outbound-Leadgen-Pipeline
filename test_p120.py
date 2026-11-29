"""Offline tests for rubric P120: the code-requested "visible implementation"
closer. Rotation arithmetic, check_p120, the two new hard fingerprints, the
never-drop repair route, the P74 thesis exemption, caller telemetry, run()'s
Config persistence, and Derek's 8 approved example closings used as FIXTURES
ONLY (they are deliberately absent from every model-facing surface, P61).
No network: complete_json and every sheet/Config call are stubbed."""
from datetime import date

from src import generation as _gen
from src.config import Config
from src.mechanical_checks import (P120_CONNECTION_PHRASES as PH, check_comment, check_p120,
                                   p120_phrases_present)

_failures = 0


def check(label, cond, detail=""):
    global _failures
    print(("PASS " if cond else "FAIL ") + label + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        _failures += 1


# --- Rotation arithmetic ------------------------------------------------------
def simulate(pool_flags, land=lambda i: True):
    # Mirrors the caller: a request in the pool SPENDS the slot; `applied` in
    # the log is whether it also landed.
    rot = _gen.load_p120_rotation({})
    log = []
    for i, in_pool in enumerate(pool_flags):
        req, phrase = _gen.next_p120_request(rot)
        spent = bool(req and in_pool)
        _gen.advance_p120_rotation(rot, in_pool, spent, spent and phrase is not None)
        log.append((in_pool, req, phrase, bool(spent and land(i))))
    return rot, log


rot, log = simulate([True] * 16)
used_at = [i + 1 for i, (_, _, _, a) in enumerate(log) if a]
conn_at = [i + 1 for i, (_, _, p, a) in enumerate(log) if a and p]
check("rotation: P120 lands on exactly 1 of every 4 pool posts (4th, 8th, 12th, 16th)", used_at == [4, 8, 12, 16], str(used_at))
check("rotation: connection sentence on exactly 1 of every 2 P120 uses (8th, 16th)", conn_at == [8, 16], str(conn_at))
_phr = [p for (_, _, p, a) in log if a and p]
check("rotation: code cycles the approved phrases in order, never repeating back to back",
      _phr == [PH[0], PH[1]] and rot["phrase"] == 2, f"{_phr} {rot}")
rot, log = simulate([True, False, True, False, False, True, True])
check("rotation: non-pool posts never advance the counter; the due slot WAITS for the next pool post",
      [a for *_, a in log] == [False] * 6 + [True] and rot["pool"] == 4, f"{log} {rot}")
rot, log = simulate([True] * 9, land=lambda i: i != 3)
check("rotation: a requested P120 that did NOT land SPENDS the slot (next request is 4 pool posts later, not the next post)",
      [i + 1 for i, (_, r, _, _) in enumerate(log) if r] == [4, 8], str(log))
check("rotation BOUNDED: a backlogged cell (pool 651, used 9: live 2026-11-25) loads owing ONE slot (pool 39)",
      _gen.load_p120_rotation({"p120_rotation": '{"pool": 651, "used": 9, "conn": 4, "phrase": 0}'})
      == {"pool": 39, "used": 9, "conn": 4, "phrase": 0})
_rot = _gen.load_p120_rotation({"p120_rotation": '{"pool": 651, "used": 9}'})
_log = []
for _i in range(12):
    _req, _ph = _gen.next_p120_request(_rot)
    _gen.advance_p120_rotation(_rot, True, _req, _req and _ph is not None)
    _log.append(_req)
check("rotation BOUNDED: after a backlog, 12 always-landing pool posts get P120 on 3 (1st, 5th, 9th), never back to back",
      [i + 1 for i, r in enumerate(_log) if r] == [1, 5, 9], str(_log))
_rot = {"pool": 0, "used": 0, "conn": 0, "phrase": 0}
for _i in range(40):
    _gen.advance_p120_rotation(_rot, True, False, False)
check("rotation BOUNDED: 40 pool posts that never land still owe only one slot (pool 3, used 0)",
      _rot["pool"] == 3 and _gen.next_p120_request(_rot)[0], str(_rot))
check("rotation: an absent / garbage Config cell loads as zeros (never raises)",
      _gen.load_p120_rotation({}) == {"pool": 0, "used": 0, "conn": 0, "phrase": 0}
      and _gen.load_p120_rotation({"p120_rotation": "not json"})["pool"] == 0
      and _gen.load_p120_rotation({"p120_rotation": '{"pool": "x", "used": -3}'}) == {"pool": 0, "used": 0, "conn": 0, "phrase": 0})
check("rotation: a stored cell round-trips",
      _gen.load_p120_rotation({"p120_rotation": '{"conn": 1, "phrase": 3, "pool": 9, "used": 2}'})
      == {"pool": 9, "used": 2, "conn": 1, "phrase": 3})

# --- check_p120 ---------------------------------------------------------------
Q = "Teams back in the buildings kept trying things this week. How are you thinking about keeping that visible?"
check("check_p120: requested, question present, no phrase requested -> ok", check_p120(Q, True, None).ok)
check("check_p120: requested phrase present -> ok", check_p120(Q + " " + PH[2], True, PH[2]).ok)
check("check_p120: requested phrase matches with a curly apostrophe",
      check_p120(Q + " " + PH[2].replace("'", "’"), True, PH[2]).ok)
r = check_p120(Q, True, PH[0])
check("check_p120: requested phrase MISSING -> fails, naming it", not r.ok and "missing" in r.failures[0], str(r.failures))
r = check_p120("Teams kept trying things this week. That is worth building on.", True, None)
check("check_p120: requested closer with NO question -> fails", not r.ok and "question" in r.failures[0], str(r.failures))
r = check_p120(Q + " " + PH[1], True, PH[0])
check("check_p120: a DIFFERENT approved phrase than the one requested -> fails",
      not r.ok and any("not requested" in f for f in r.failures), str(r.failures))
r = check_p120(Q + " " + PH[3], False, None)
check("check_p120: connection language on a comment with NO request -> fails (only where code put it)",
      not r.ok and "not requested" in r.failures[0], str(r.failures))
check("check_p120: an ordinary comment with no request and no phrase -> ok", check_p120(Q, False, None).ok)

# --- The two new account-wide hard fingerprints --------------------------------
PAD = " This response stays with one concrete detail in the post and adds a single plain observation for the author."
for bad in ["I'd love to connect with you on this.", "I hope we can connect soon.", "I’d love to connect sometime."]:
    res = check_comment(bad + PAD)
    check(f"hard fingerprint rejected account-wide: {bad!r}",
          not res.ok and any("P117 comment fingerprint" in f for f in res.failures), str(res.failures))

# --- Derek's 8 example closings: FIXTURES ONLY --------------------------------
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location("p120_examples_fixture", "tests_fixtures_p120_examples.py")
_fx = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_fx)
EX = _fx.EXAMPLES
check("fixtures: all 8 approved examples are present", len(EX) == 8)
for i, (kind, conn, text) in enumerate(EX, 1):
    present = p120_phrases_present(text)
    check(f"fixture #{i} ({kind}/{conn}): connection examples use exactly ONE approved phrase, others none",
          len(present) == (1 if conn == "conn" else 0), str(present))
    expected_ok = i != 5
    ok = check_p120(text, True, present[0] if present else None).ok
    check(f"fixture #{i}: P120 structure check {'passes' if expected_ok else 'FAILS (no question -- pinned known conflict)'}",
          ok is expected_ok, str(check_p120(text, True, present[0] if present else None).failures))
_ex1 = check_comment(EX[0][2])
check("fixture #1 KNOWN CONFLICT pinned: 'keep coming back to' is a P117/P118 hard fingerprint",
      not _ex1.ok and any("keep coming back to" in f for f in _ex1.failures), str(_ex1.failures))

# --- Ladder: _generate_one with a scripted model --------------------------------
ROW = {"Post_Text": "Our PLC day brought math and English teachers together. " + "x" * 300, "Author_Name": "A",
       "Author_Headline": "", "Post_Date": "2026-09-01", "Post_URL": "https://x/p120", "Total_Score": "50",
       "ACTION": "Engage", "Engage_Before": "2099-01-01", "_sheet_row": 2, "Qualification_Type": "",
       "Scrape_Date": date.today().isoformat()}
BODY = ("Putting math and English teachers at one table for a whole PLC day is a real commitment to learning "
        "across subjects.")
P120_OK = BODY + " I'm curious how that work stays visible between sessions. How are you thinking about it?"
P120_CONN = P120_OK + " " + PH[0]
NORMAL = BODY + " What made you decide to start with a shared student-ownership goal?"
calls = []


def script(outs):
    outs = list(outs)

    def f(system, user, max_tokens=2000):
        calls.append((system, user))
        o = outs.pop(0)
        return o if isinstance(o, dict) else {"comment": o, "p120_pool": True}
    return f


_orig = _gen.complete_json
try:
    calls.clear(); st = {}
    _gen.complete_json = script([P120_CONN])
    c, *_ = _gen._generate_one("GENSYS", ROW, 2, p120_request=(True, PH[0]), p120_stats=st)
    check("ladder: requested + in pool + exact phrase + question -> accepted in 1 call", c == P120_CONN and len(calls) == 1)
    check("ladder: the request clause and the EXACT phrase reach the model",
          "P120 REQUESTED" in calls[0][1] and PH[0] in calls[0][1], calls[0][1][-300:])
    check("ladder: the declared pool membership is recorded", st.get("pool") is True, str(st))

    calls.clear(); st = {}
    _gen.complete_json = script([{"comment": NORMAL, "p120_pool": False}])
    c, *_ = _gen._generate_one("GENSYS", ROW, 2, p120_request=(True, PH[0]), p120_stats=st)
    check("ladder: requested but declared OUT of the pool -> a normal closer is accepted, no P120 demanded",
          c == NORMAL and len(calls) == 1 and st.get("pool") is False)

    calls.clear()
    _gen.complete_json = script([P120_OK, P120_CONN])
    c, *_ = _gen._generate_one("GENSYS", ROW, 2, p120_request=(True, PH[0]), p120_stats={})
    check("ladder: requested phrase missing -> REPAIR names it, repaired draft accepted",
          c == P120_CONN and len(calls) == 2 and "mechanical-repair" in calls[1][0] and PH[0] in calls[1][1])

    calls.clear()
    _gen.complete_json = script([{"comment": P120_OK, "p120_pool": True}, {"comment": P120_CONN},
                                 {"comment": P120_CONN}, {"comment": P120_CONN}])  # spares: fail, don't crash
    c, *_ = _gen._generate_one("GENSYS", ROW, 2, p120_request=(True, PH[0]), p120_stats={})
    check("ladder: pool membership is STICKY -- a repair that omits p120_pool still gets the P120 check (2 calls)",
          c == P120_CONN and len(calls) == 2, f"c={c!r} calls={len(calls)}")

    calls.clear()
    # [P146] 4 calls: fresh, repair, fresh, then ONE extra repair of the last fresh draft.
    _gen.complete_json = script([{"comment": NORMAL + " " + PH[2], "p120_pool": False}] * 4)
    c, note, *_ = _gen._generate_one("GENSYS", ROW, 2, p120_request=(False, None), p120_stats={})
    check("ladder: UNREQUESTED connection language is routed to repair and, if it persists, QUEUED -- never dropped",
          c is not None and len(calls) == 4 and "not requested" in calls[1][1]
          and "mechanical-repair" in calls[3][0] and "not requested" in calls[3][1], f"c={c!r} calls={len(calls)}")

    calls.clear()
    _gen.complete_json = script([P120_OK, P120_OK, P120_OK])  # spares: a lost exemption fails, not crashes
    c, *_ = _gen._generate_one("GENSYS", ROW, 2, recent_thesis=[True, True, True],
                               p120_request=(True, None), p120_stats={})
    check("ladder: a requested P120 closer is EXEMPT from the P74 thesis budget (accepted in 1 call)",
          c == P120_OK and len(calls) == 1, f"calls={len(calls)}")
    calls.clear()
    _gen.complete_json = script([{"comment": P120_OK, "p120_pool": True}, {"comment": P120_OK, "p120_pool": True},
                                 {"comment": P120_OK, "p120_pool": True},
                                 {"comment": P120_OK, "p120_pool": True}])  # [P146] spare for the extra repair
    c, *_ = _gen._generate_one("GENSYS", ROW, 2, recent_thesis=[True, True, True],
                               p120_request=(False, None), p120_stats={})
    check("ladder: the SAME visibility-vocabulary comment WITHOUT a request is still held to the P74 budget",
          len(calls) > 1, f"calls={len(calls)}")
finally:
    _gen.complete_json = _orig


# --- Caller: rotation threaded, advanced, reported ----------------------------
class _Cfg:
    regen_max_cycles = 2
    stance_critique_enabled = False
    verdict_opener_repair_enabled = False


seen = []
_orig_one = _gen._generate_one


def _fake_one(system, row, max_cycles, closer_counts=None, family_counts=None, allowance=10 ** 6,
              recent_families=None, recent_value_props=None, recent_thesis=None, stance_critique=False,
              recent_style_comments=None, opener_counts=None, verdict_repair=False, verdict_stats=None,
              p120_request=None, p120_stats=None):
    seen.append(p120_request)
    if p120_stats is not None:
        p120_stats["pool"] = row["_pool"]
    out = row["_out"](p120_request) if callable(row["_out"]) else row["_out"]
    return out, "", [], None, None, 0, False


try:
    _gen._generate_one = _fake_one
    rows = [dict(ROW, Author_Name=f"R{i}", Post_URL=f"https://x/{i}", _pool=True,
                 _out=lambda req: (P120_CONN if req[1] else P120_OK) if req and req[0] else NORMAL)
            for i in range(8)]
    rot = _gen.load_p120_rotation({})
    ents, dropped, _m, _p36, fam, _vp = _gen.generate_comments(rows, _Cfg(), p120_rotation=rot)
    check("caller: over 8 pool posts the rotation requests P120 on exactly the 4th and 8th",
          [bool(r and r[0]) for r in seen] == [False, False, False, True, False, False, False, True], str(seen))
    check("caller: the rotation state is advanced in place (pool 8, used 2, conn 1)",
          rot == {"pool": 8, "used": 2, "conn": 1, "phrase": 1}, str(rot))
    check("caller: the run summary carries the P120 line with batch and long-run counts",
          "P120: pool 8, requested 2, used 2, connection 1" in fam and "long-run pool 8 used 2 conn 1" in fam, fam[-240:])
    # A requested P120 that does NOT land (phrase missing) SPENDS the slot
    # [2026-11-26]: it is reported as missed and NOT re-requested on the next
    # pool post (live 2026-11-25: a re-ask on every pool post, 4 of 4, 0 landed).
    seen.clear()
    miss_rows = [dict(ROW, Author_Name=f"M{i}", Post_URL=f"https://x/m{i}", _pool=True,
                      _out=lambda req: P120_OK if req and req[0] else NORMAL) for i in range(5)]
    rot2 = {"pool": 7, "used": 1, "conn": 0, "phrase": 0}   # next pool post is due, WITH a connection phrase
    ents, dropped, _m, _p36, fam2, _vp = _gen.generate_comments(miss_rows[:1], _Cfg(), p120_rotation=rot2)
    check("caller: a requested P120 missing its phrase SPENDS the slot, is reported as missed, and is not re-asked",
          rot2 == {"pool": 8, "used": 2, "conn": 1, "phrase": 1} and "missed 1" in fam2
          and "used 0" in fam2 and not _gen.next_p120_request(rot2)[0], f"{rot2} {fam2[-160:]}")
    # A DROPPED comment (no comment produced) spends nothing: the slot is still owed.
    drop_rows = [dict(ROW, Author_Name="D0", Post_URL="https://x/d0", _pool=True, _out=None)]
    rot3 = {"pool": 7, "used": 1, "conn": 0, "phrase": 0}
    _gen.generate_comments(drop_rows, _Cfg(), p120_rotation=rot3)
    check("caller: a requested P120 whose comment was DROPPED spends nothing; the next pool post is still due",
          rot3["used"] == 1 and _gen.next_p120_request(rot3)[0], str(rot3))
    seen.clear()
    _gen.generate_comments(rows[:4], _Cfg(), p120_rotation=None)
    check("caller: kill switch OFF (no rotation) -> P120 is NEVER requested", all(not (r and r[0]) for r in seen), str(seen))
finally:
    _gen._generate_one = _orig_one

# --- run(): Config persistence -------------------------------------------------
check("Config.p120_enabled: missing -> TRUE (live on merge, Derek 2026-09-26)", Config(raw={}).p120_enabled is True)
check("Config.p120_enabled: FALSE disables; blank/typo stays ON",
      Config(raw={"p120_enabled": "false"}).p120_enabled is False
      and Config(raw={"p120_enabled": ""}).p120_enabled is True)


def run_with(cfg, set_value):
    orig = (_gen.sheets.verify_schemas, _gen.eligible_funnel, _gen.mark_expired, _gen.read_prior_closers,
            _gen.generate_comments, _gen.write_queue, _gen.config_mod.set_value)

    def _gc(*a, p120_rotation=None, **k):
        if p120_rotation is not None:
            _gen.advance_p120_rotation(p120_rotation, True, False, False)
        return [], [], [], "", "", ""
    try:
        _gen.sheets.verify_schemas = lambda *s: None
        _gen.eligible_funnel = lambda: ([ROW], {"candidates": 0, "expired_rows": [], "expired_skipped": 0, "gist_flagged": 0, "inflight_skipped": 0})
        _gen.mark_expired = lambda rows: 0
        _gen.read_prior_closers = lambda: ({}, [])
        _gen.generate_comments = _gc
        _gen.write_queue = lambda e, c: 0
        _gen.config_mod.set_value = set_value
        return _gen.run(cfg)
    finally:
        (_gen.sheets.verify_schemas, _gen.eligible_funnel, _gen.mark_expired, _gen.read_prior_closers,
         _gen.generate_comments, _gen.write_queue, _gen.config_mod.set_value) = orig


saved = []
run_with(Config(raw={"p120_rotation": '{"pool": 2}'}), lambda k, v, note="": saved.append((k, v)))
check("run(): ON -> the advanced rotation is saved to Config p120_rotation as JSON",
      saved and saved[0][0] == "p120_rotation" and '"pool": 3' in saved[0][1], str(saved))
saved.clear()
run_with(Config(raw={"p120_enabled": "FALSE"}), lambda k, v, note="": saved.append((k, v)))
check("run(): OFF -> no rotation write at all", saved == [], str(saved))


def _boom(k, v, note=""):
    raise RuntimeError("sheets down")


try:
    res = run_with(Config(raw={}), _boom)
    _ok = (True, "")
except Exception as exc:
    _ok = (False, f"run raised {type(exc).__name__}: {exc}")
check("run(): a rotation SAVE failure never fails the cycle", *_ok)

raise SystemExit(1 if _failures else 0)
