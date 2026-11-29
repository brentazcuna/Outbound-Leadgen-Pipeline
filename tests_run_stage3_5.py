"""Integration test for run_stage3_5.py's control flow (fixes #1 and #2).

Drives the REAL run_stage3_5.main() with generation / config / verifier /
queue_sync mocked, so the two safety branches are executed, not just inspected:
  #1  Phase 1 catches the FM-1 staleness halt instead of crashing (the dry run
      is meant to always survive), and a caught FM-1 makes --live refuse rather
      than crash inside generation.run().
  #2  --live refuses to start when the breaker latch is set.
No network, no sheets, no credits.
Run: python3 tests_run_stage3_5.py
"""
import sys
from datetime import date, timedelta
sys.path.insert(0, ".")
import run_stage3_5 as R

fails = []
def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond: fails.append(name)

FUTURE = date.today() + timedelta(days=10)

def _row(url):
    return {"Author_Name": "A", "ACTION": "Engage", "Total_Score": "50",
            "Engage_Before": FUTURE.isoformat(), "Post_URL": url}


class _Cfg:
    def __init__(self, breaker=""):
        self.breaker_tripped = breaker
        self.verifier_version = "verifier_v1"


def _setup(*, argv, eligible, fm1, breaker, gen_called, inflight=frozenset()):
    """Wire the mocks for one scenario. gen_called is a 1-element list flipped
    True if generation.run() actually runs (the live path was entered).
    `inflight` seeds the regen guard's key set (Phase 1 must mirror run()'s
    funnel, guard included, or the preview overstates the batch)."""
    sys.argv = argv
    R.generation.read_eligible = lambda: eligible
    R.generation.read_inflight_keys = lambda: set(inflight)
    if fm1:
        def _raise(rows):
            raise RuntimeError("FM-1 batch-staleness halt: simulated")
        R.generation.staleness_filter = _raise
    else:
        R.generation.staleness_filter = lambda rows: (list(rows), [])
    R.generation.gist_flag = lambda r: False
    R.generation.parse_date = lambda s: FUTURE if s else None  # manual-split fallback
    R.config_mod.load = lambda: _Cfg(breaker=breaker)

    def _gen_run(cfg, limit=None, hold_note=""):
        gen_called[0] = True
        # Element 1 records the limit main() forwarded, so a test can assert the
        # flag actually reaches generation rather than only being parsed. A
        # 1-element list still works (older call sites); index 1 is optional.
        # Element 2 (optional) records the P131 hold_note the same way.
        if len(gen_called) > 1:
            gen_called[1] = limit
        if len(gen_called) > 2:
            gen_called[2] = hold_note
        return {"candidates": 1, "expired_skipped": 0, "expired_marked": 0,
                "gist_flagged": 0, "held_back": 0, "generated": 1,
                "dropped": [], "queued": 1, "mirror_exceptions": [],
                "p36_note": "P36 note here", "family_note": "family note here",
                "vp_note": "VP1 x3, VP7 x1"}
    R.generation.run = _gen_run
    R.verifier.run = lambda cfg: {"approved": 1, "rejected": 0, "kill_rate": 0.0}
    R.queue_sync.run = lambda: {"scored_updated": 1, "unresolved": [], "consistency_flags": []}


# S1 -- dry run, clean: returns 0, no live work.
gen = [False]
_setup(argv=["run_stage3_5.py"], eligible=[_row("u1")], fm1=False, breaker="", gen_called=gen)
check("S1 dry clean -> exit 0", R.main() == 0)
check("S1 dry clean -> generation never called", gen[0] is False)

# S2 -- dry run, FM-1 halt: Phase 1 SURVIVES (does not crash), returns 0.  [#1]
gen = [False]
_setup(argv=["run_stage3_5.py"], eligible=[_row("u1")], fm1=True, breaker="", gen_called=gen)
try:
    rc = R.main()
    check("S2 dry + FM-1 -> Phase 1 survives, exit 0", rc == 0, str(rc))
except Exception as exc:
    check("S2 dry + FM-1 -> Phase 1 survives (no crash)", False, f"{type(exc).__name__}: {exc}")

# S3 -- --live + FM-1: refuses Phase 2 (return 1), generation.run NOT called.  [#1]
gen = [False]
_setup(argv=["run_stage3_5.py", "--live"], eligible=[_row("u1")], fm1=True, breaker="", gen_called=gen)
check("S3 --live + FM-1 -> refuses (exit 1)", R.main() == 1)
check("S3 --live + FM-1 -> generation NOT called (no crash into Stage 3)", gen[0] is False)

# S4 -- --live + breaker latch set: refuses Phase 2 (return 1), no live work.  [#2]
gen = [False]
_setup(argv=["run_stage3_5.py", "--live"], eligible=[_row("u1")], fm1=False,
       breaker="B1 @ ...: simulated", gen_called=gen)
check("S4 --live + breaker -> refuses (exit 1)", R.main() == 1)
check("S4 --live + breaker -> generation NOT called", gen[0] is False)

# S5 -- --live, clean: proceeds through Stage 3, returns 0, generation called.
gen = [False]
_setup(argv=["run_stage3_5.py", "--live"], eligible=[_row("u1")], fm1=False, breaker="", gen_called=gen)
check("S5 --live clean -> exit 0", R.main() == 0)
check("S5 --live clean -> generation WAS called (live path entered)", gen[0] is True)

# S6 -- Phase 1 mirrors run()'s regen guard: a row whose post already has an
# undecided queue row must be filtered OUT of the preview too, or the dry run
# overstates what --live would process (the same class of bug the staleness
# mirroring note in the script's docstring records).
from src.core import normalize_url as _nurl
gen = [False]
_guarded = _row("https://www.linkedin.com/posts/x_y-activity-7483587371322671104-K-2V")
_setup(argv=["run_stage3_5.py"], eligible=[_guarded], fm1=False, breaker="", gen_called=gen,
       inflight={_nurl(_guarded["Post_URL"])})
check("S6 dry: regen guard applied in Phase 1 -> nothing left to process (exit 0)", R.main() == 0)
check("S6 dry: guard did not trigger live work", gen[0] is False)

# S7 -- --limit parsing. The flag bounds spend, so every way of getting it
# wrong must RAISE rather than fall back to "no limit": a typo that silently
# meant unbounded would spend the whole backlog, which is the one outcome the
# flag exists to prevent.
check("S7 no --limit -> None (unbounded, the long-standing default)",
      R.parse_limit(["run_stage3_5.py", "--live"]) is None)
check("S7 --limit 20 -> 20", R.parse_limit(["run_stage3_5.py", "--live", "--limit", "20"]) == 20)
check("S7 --limit 1 -> 1 (the floor is usable, not off-by-one)",
      R.parse_limit(["run_stage3_5.py", "--limit", "1"]) == 1)
for _bad, _why in [(["--limit"], "missing value"), (["--limit", "0"], "zero"),
                   (["--limit", "-3"], "negative"), (["--limit", "twenty"], "not a number"),
                   (["--limit", ""], "empty string")]:
    try:
        R.parse_limit(["run_stage3_5.py"] + _bad)
        check(f"S7 --limit rejects {_why}", False, "returned instead of raising")
    except (ValueError, TypeError):
        check(f"S7 --limit rejects {_why}", True)

# S8 -- the flag must REACH generation.run(), not merely parse. Without this a
# limit could be read, printed, and then dropped on the floor -- and the failure
# mode is spending the whole backlog while the log says "limit 20".
gen = [False, "unset"]
_setup(argv=["run_stage3_5.py", "--live", "--limit", "20"], eligible=[_row("u1")],
       fm1=False, breaker="", gen_called=gen)
check("S8 --live --limit 20 -> exit 0", R.main() == 0)
check("S8 limit is FORWARDED to generation.run()", gen[1] == 20, str(gen[1]))

gen = [False, "unset"]
_setup(argv=["run_stage3_5.py", "--live"], eligible=[_row("u1")],
       fm1=False, breaker="", gen_called=gen)
R.main()
check("S8 no --limit -> generation.run() receives None, not a number", gen[1] is None, str(gen[1]))

# S9 -- the three diagnostic notes generation.run() returns must actually be
# PRINTED. They were computed and dropped on the floor for the whole life of
# this script, which is why the 2026-08-02 Stage A runs could show a templated
# batch without showing which layer collapsed. A note that is computed and not
# surfaced is the same as no note.
import io as _io, contextlib as _ctx
gen = [False, "unset"]
_setup(argv=["run_stage3_5.py", "--live"], eligible=[_row("u1")],
       fm1=False, breaker="", gen_called=gen)
_buf = _io.StringIO()
with _ctx.redirect_stdout(_buf):
    R.main()
_out = _buf.getvalue()
for _label, _needle in (("vp_note", "VP1 x3, VP7 x1"),
                        ("family_note", "family note here"),
                        ("p36_note", "P36 note here")):
    check(f"S9 {_label} reaches stdout", _needle in _out,
          f"missing from {len(_out)} chars of output")

# S10 -- P131 --hold. A held run writes every queue row already terminal for
# the poster, so live wording tests never reach LinkedIn. The flag must reach
# generation.run(), and without it nothing is held (the default stays a normal
# postable run).
from src.generation import check_hold_note as _chk
check("S10 no --hold -> blank hold", R.parse_hold(["run_stage3_5.py", "--live"]) == "")
_h = R.parse_hold(["run_stage3_5.py", "--live", "--hold"])
check("S10 --hold -> dated 'Skipped: test hold (no post) DATE'",
      _h == f"Skipped: test hold (no post) {date.today().isoformat()}", _h)
# [P147] the stamp is built from generation.TEST_HOLD_PREFIX, the same constant
# the census exclusion matches on, so a held row can never re-enter the census.
from src.generation import TEST_HOLD_PREFIX as _thp
check("S10 P147 the --hold value starts with generation.TEST_HOLD_PREFIX", _h.startswith(_thp), _h)
try:
    _chk(_h)
    check("S10 the --hold value passes generation.check_hold_note", True)
except ValueError as _e:
    check("S10 the --hold value passes generation.check_hold_note", False, str(_e))
gen = [False, "unset", "unset"]
_setup(argv=["run_stage3_5.py", "--live", "--limit", "8", "--hold"], eligible=[_row("u1")],
       fm1=False, breaker="", gen_called=gen)
with _ctx.redirect_stdout(_io.StringIO()):
    _rc = R.main()
check("S10 --live --limit 8 --hold -> exit 0", _rc == 0, str(_rc))
check("S10 hold is FORWARDED to generation.run()", gen[2] == _h, repr(gen[2]))
check("S10 limit still forwarded alongside --hold", gen[1] == 8, str(gen[1]))
gen = [False, "unset", "unset"]
_setup(argv=["run_stage3_5.py", "--live"], eligible=[_row("u1")],
       fm1=False, breaker="", gen_called=gen)
with _ctx.redirect_stdout(_io.StringIO()):
    R.main()
check("S10 no --hold -> generation.run() receives a blank hold", gen[2] == "", repr(gen[2]))

print()
print(f"{'ALL PASS' if not fails else 'FAILURES: ' + str(fails)}")
sys.exit(1 if fails else 0)
