#!/usr/bin/env python3
"""Offline runner for the dev_loop test suite, for CI.

`run_suites.py` cannot host these: it invokes each suite by PATH
(`python dev_loop/test_x.py`), but the dev_loop tests do `from dev_loop import
...`, which only resolves under module invocation (`python -m dev_loop.test_x`).
So they live here, run the same way, and are gated the same way run_suites gates
its three: exit code, no FAIL lines, and floors that turn a silently-shrinking
suite into a red build.

Two floors, both cheap to maintain:
  * TOTAL_PASS_FLOOR -- the summed `^PASS` count. A suite that stops running most
    of its checks still exits 0; this catches that. Raise it freely when adding
    tests (that is the whole point); lowering it is a deliberate edit that should
    say why.
  * MODULE_FLOOR -- the number of test_*.py modules discovered. Catches a whole
    test file being deleted or renamed out of discovery even if survivors gain
    enough PASSes to hold the total.

No secrets, no network, no spend: every dev_loop test is offline (throwaway git
repos in temp dirs, check_surfaces() in a subprocess, fakes for gh/git). Safe to
run on every push, same as run_suites.py.
"""
from __future__ import annotations

import glob
import os
import re
import subprocess
import sys

# Floors as of 2026-08-26 (measured: 10 modules, 226 PASS). RECOUNTED from
# `python -m dev_loop.test_x | grep -c '^PASS'` summed, not derived by addition.
TOTAL_PASS_FLOOR = 226
MODULE_FLOOR = 10

PASS_RE = re.compile(r"^PASS", re.M)
FAIL_RE = re.compile(r"^FAIL", re.M)
_ROOT = os.path.dirname(os.path.abspath(__file__))


def _modules() -> list[str]:
    paths = sorted(glob.glob(os.path.join(_ROOT, "dev_loop", "test_*.py")))
    return [f"dev_loop.{os.path.basename(p)[:-3]}" for p in paths]


def run_one(module: str) -> tuple[bool, int, str]:
    proc = subprocess.run([sys.executable, "-m", module], cwd=_ROOT,
                          capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    out = (proc.stdout or "") + (proc.stderr or "")
    passes = len(PASS_RE.findall(out))
    fails = FAIL_RE.findall(out)
    problems = []
    if proc.returncode != 0:
        problems.append(f"exit {proc.returncode}")
    if fails:
        problems.append(f"{len(fails)} FAIL line(s)")
    status = "OK " if not problems else "BAD"
    print(f"  {status} {module:32} {passes:>4} PASS"
          + ("   <-- " + "; ".join(problems) if problems else ""))
    return (not problems), passes, out


def main() -> int:
    print("DEV_LOOP OFFLINE SUITE -- no secrets, no network, no spend.\n")
    modules = _modules()
    ok = True
    total = 0
    logs = {}
    for module in modules:
        good, passes, out = run_one(module)
        ok = ok and good
        total += passes
        logs[module] = out

    print(f"\n  {len(modules)} modules, {total} PASS total.")
    if len(modules) < MODULE_FLOOR:
        ok = False
        print(f"  BAD: only {len(modules)} modules, floor is {MODULE_FLOOR} "
              "-- a test file vanished from discovery.")
    if total < TOTAL_PASS_FLOOR:
        ok = False
        print(f"  BAD: only {total} PASS, floor is {TOTAL_PASS_FLOOR} "
              "-- COVERAGE DROPPED.")

    if ok:
        print("\nALL DEV_LOOP SUITES PASS, all floors met.")
        return 0
    print("\nFAILING SUITE OUTPUT")
    for module, out in logs.items():
        bad = [l for l in out.splitlines()
               if l.startswith("FAIL") or "Traceback" in l]
        if bad:
            print(f"\n--- {module} ---")
            for line in bad[:25]:
                print("  " + line)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
