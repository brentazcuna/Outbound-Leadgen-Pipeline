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


def _setup(*, argv, eligible, fm1, breaker, gen_called):
    """Wire the mocks for one scenario. gen_called is a 1-element list flipped
    True if generation.run() actually runs (the live path was entered)."""
    sys.argv = argv
    R.generation.read_eligible = lambda: eligible
    if fm1:
        def _raise(rows):
            raise RuntimeError("FM-1 batch-staleness halt: simulated")
        R.generation.staleness_filter = _raise
    else:
        R.generation.staleness_filter = lambda rows: (list(rows), 0)
    R.generation.gist_flag = lambda r: False
    R.generation.parse_date = lambda s: FUTURE if s else None  # manual-split fallback
    R.config_mod.load = lambda: _Cfg(breaker=breaker)

    def _gen_run(cfg):
        gen_called[0] = True
        return {"candidates": 1, "expired_skipped": 0, "gist_flagged": 0,
                "generated": 1, "dropped": [], "queued": 1, "mirror_exceptions": []}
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

print()
print(f"{'ALL PASS' if not fails else 'FAILURES: ' + str(fails)}")
sys.exit(1 if fails else 0)
