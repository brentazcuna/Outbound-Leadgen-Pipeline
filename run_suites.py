"""Run every offline suite and enforce BOTH exit code and test count. $0.

WHY A SCRIPT AND NOT THREE `run:` LINES. Exit code alone is not enough here, and
this repo has the scar to prove it. From the 2026-07-27 handoff:

    "An uncaught raise at module level in tests_logic.py /
     tests_main_integration.py kills the file before any FAIL prints, so a real
     regression greps as zero failures."

That specific trap is now handled inside the suites (they wrap risky assertions),
but its sibling is not: a suite that silently stops running most of its checks
still exits 0. Delete half of tests_logic.py and CI goes green. Every count in
this session was verified by hand-counting `^PASS` lines for exactly that reason,
and hand-counting does not survive contact with a busy week.

So each suite must clear a FLOOR. The floor is a minimum, not an equality --
adding tests must never break the build. Lowering a floor is a deliberate edit
with a reason, which is the point: removing coverage should cost a commit
message.

NO SECRETS, NO NETWORK, NO SPEND. These three suites are offline by
construction: no ANTHROPIC_API_KEY, no APIFY_TOKEN, no
GOOGLE_SERVICE_ACCOUNT_JSON. If a suite ever starts needing one, it does not
belong here.

Run:  python run_suites.py        (identical locally and in CI, on purpose)
"""
from __future__ import annotations

import re
import subprocess
import sys

# (file, floor). Floors are the counts as of 2026-07-29. Raise them freely when
# adding tests; lowering one is a deliberate act that should say why.
SUITES = [
    ("tests_logic.py", 501),  # 488 -> 501: [2026-08-02] version-scan precision.
                              # The first live run flagged 17 cells; 14 were the Cheat
                              # Sheet's CHANGELOG, which is supposed to contain old
                              # versions. +13 tests, fixtures taken from that run's
                              # ACTUAL cells. Mutation-verified, five mutants; one
                              # survived because the fixture for the prose case was
                              # truncated in the run log and lost its version token --
                              # the discriminating case is now stated explicitly.  # 470 -> 488: [2026-08-02] sheet_maintenance.py, which
                              # runs with live WRITE credentials against the production
                              # sheet. +18 tests on its two guards: the posting-decision
                              # keys are unwritable in every mode, and no verifier_version
                              # older than the sheet's may be written. Mutation-verified,
                              # five mutants. TWO SURVIVED the first pass and both were
                              # real gaps: the downgrade predicate was only ever tested in
                              # ISOLATION, so deleting it from report_config's diff filter
                              # left every test green while the regression was still
                              # written; and the unparseable-value case asserted a
                              # protection that did not exist. Both fixed, then re-killed.
    ("tests_main_integration.py", 60),
    ("tests_run_stage3_5.py", 11),
]

PASS_RE = re.compile(r"^PASS", re.M)
FAIL_RE = re.compile(r"^FAIL", re.M)


def run_one(path: str, floor: int) -> tuple[bool, str]:
    proc = subprocess.run([sys.executable, path], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    out = (proc.stdout or "") + (proc.stderr or "")
    passes = len(PASS_RE.findall(out))
    fails = FAIL_RE.findall(out)
    problems = []
    if proc.returncode != 0:
        problems.append(f"exit {proc.returncode}")
    if fails:
        problems.append(f"{len(fails)} FAIL line(s)")
    if passes < floor:
        # The check that exit code cannot make: the suite ran, said nothing was
        # wrong, and quietly stopped testing most of what it used to.
        problems.append(f"only {passes} PASS, floor is {floor} -- COVERAGE DROPPED")
    status = "OK " if not problems else "BAD"
    print(f"  {status} {path:32} {passes:>4} PASS (floor {floor})"
          + ("   <-- " + "; ".join(problems) if problems else ""))
    return (not problems), out


def main() -> int:
    print("OFFLINE SUITES -- no secrets, no network, no spend.\n")
    ok = True
    logs = {}
    for path, floor in SUITES:
        good, out = run_one(path, floor)
        ok = ok and good
        logs[path] = out
    if ok:
        print("\nALL SUITES PASS, all floors met.")
        return 0
    print("\nFAILING SUITE OUTPUT")
    for path, out in logs.items():
        bad = [l for l in out.splitlines() if l.startswith("FAIL") or "Traceback" in l]
        if bad:
            print(f"\n--- {path} ---")
            for line in bad[:25]:
                print("  " + line)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
