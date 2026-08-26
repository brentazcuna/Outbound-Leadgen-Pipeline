"""Offline test for the driver (dev_loop/driver.py) — the whole loop, one pass.

Runnable with no deps: `python -m dev_loop.test_driver`. The worker's git runs
for real against a THROWAWAY repo; evidence is a fake so the gate outcome is
controlled without needing `run_suites` in the sandbox; publish/merge stay
dry-run (they never touch the runner). No real `gh`, no plan usage.
"""
from __future__ import annotations

import dataclasses
import datetime as _dt
import os
import subprocess
import sys
import tempfile

from dev_loop.adapters import Journal
from dev_loop.allowlist import Verdict
from dev_loop.driver import DevLoop
from dev_loop.gate import ChangeClass, GateEvidence, Tier
from dev_loop.harness import _run
from dev_loop.orchestrator import Action, LoopConfig, LoopState, Ticket
from dev_loop.worker import WorkPlan

_failures = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global _failures
    if condition:
        print(f"PASS  {name}")
    else:
        _failures += 1
        print(f"FAIL  {name}" + (f" -- {detail}" if detail else ""))


def _git(args, cwd):
    subprocess.run(["git"] + args, cwd=cwd, check=True, capture_output=True, text=True)


def _repo() -> str:
    d = tempfile.mkdtemp(prefix="devloop-driver-")
    _git(["init", "-q", "-b", "master"], d)
    _git(["config", "user.email", "t@t"], d)
    _git(["config", "user.name", "t"], d)
    with open(os.path.join(d, "seed.txt"), "w") as f:
        f.write("seed\n")
    _git(["add", "-A"], d)
    _git(["commit", "-qm", "seed"], d)
    return d


def _run_in(repo):
    return lambda cmd, cwd=None: _run(cmd, cwd=cwd or repo)


def _journal():
    fd, path = tempfile.mkstemp(prefix="devloop-drv-", suffix=".log")
    os.close(fd)
    return Journal(path, clock=lambda: _dt.datetime(2026, 8, 26, 12, 0, 0))


def _committing_worker(worktree, ticket, plan):
    with open(os.path.join(worktree, "new.py"), "w") as f:
        f.write("x = 1\n")
    _git(["add", "-A"], worktree)
    _git(["commit", "-qm", f"work {ticket.id}"], worktree)
    return True


def _green(**kw) -> GateEvidence:
    base = GateEvidence(
        allowlist=Verdict(True, []), pytest_green=True, run_suites_passed=True,
        surface_parity_ok=True, change_class=ChangeClass.CODE, red_green_proven=True,
        floor_lowered=False, known_surface_problem_added=False,
        sheet_key_default_edited=False, new_check_without_mutation_kill=False,
        claim_without_discriminating_test=False, reviewer_veto=False, tier=Tier.SEMI,
    )
    return dataclasses.replace(base, **kw)


def _fake_gather(result):
    def gather(base, head, *, tier, verify_cmd, reviewer_veto, run):
        return dataclasses.replace(result, tier=tier)
    return gather


_PLANNER = lambda t: WorkPlan(scoped_goal="do the thing", verify_cmd=["true"])
_BOARD = [Ticket("10-x", ready=True)]


# =========================================================================
# A. dry-run, real committing worker, evidence green, SEMI -> MERGE intent only
# =========================================================================
repo = _repo()
j = _journal()
loop = DevLoop(planner=_PLANNER, journal=j, config=LoopConfig(tier=Tier.SEMI),
               live=False, run_worker=_committing_worker,
               gather=_fake_gather(_green(tier=Tier.SEMI)), run=_run_in(repo))
res = loop.run_once(_BOARD, set(), LoopState())
_log = open(j.path, encoding="utf-8").read()
check("A: a clean pass decides MERGE", res.action is Action.MERGE, str(res.action))
check("A: the worker really created the ticket branch",
      "dev-loop/10-x" in subprocess.run(["git", "branch"], cwd=repo,
                                         capture_output=True, text=True).stdout)
check("A: publish recorded a DRY-RUN push intent (nothing pushed)",
      "DRY-RUN\tpublish\t10-x\twould push" in _log)
check("A: merge recorded a DRY-RUN intent (nothing merged)",
      "DRY-RUN\tmerge\t10-x\twould run: gh pr merge" in _log)
check("A: the digest shows the dry-run merge intent",
      "[dry-run] merge intents" in loop.digest())

# =========================================================================
# B. dry-run, inert default worker -> fail-closed -> ESCALATE
# =========================================================================
repo = _repo()
j = _journal()
loop = DevLoop(planner=_PLANNER, journal=j, config=LoopConfig(tier=Tier.SEMI),
               live=False, gather=_fake_gather(_green()), run=_run_in(repo))  # inert worker
res = loop.run_once(_BOARD, set(), LoopState())
_log = open(j.path, encoding="utf-8").read()
check("B: an inert worker yields no mergeable evidence -> ESCALATE",
      res.action is Action.ESCALATE)
check("B: the fail-closed build is journalled", "build not ok -> fail-closed" in _log)
check("B: nothing was pushed or merged (no publish/merge lines)",
      "push" not in _log and "would run: gh pr merge" not in _log)
check("B: the digest surfaces the escalation", "[!] escalations" in loop.digest())

# =========================================================================
# C. a parity break halts the loop AND the driver journals the halt
# =========================================================================
repo = _repo()
j = _journal()
loop = DevLoop(planner=_PLANNER, journal=j, config=LoopConfig(tier=Tier.SEMI),
               live=False, run_worker=_committing_worker,
               gather=_fake_gather(_green(surface_parity_ok=False)), run=_run_in(repo))
res = loop.run_once(_BOARD, set(), LoopState())
_log = open(j.path, encoding="utf-8").read()
check("C: a parity break halts the loop", res.state.halted
      and res.state.halt_reason == "surface parity break")
check("C: the driver journals the halt (so the digest can show it)",
      "halt\t10-x\tsurface parity break" in _log)
check("C: the digest leads with the HALT", "[HALTED]" in loop.digest())

# =========================================================================
# D. a halted state is a no-op that re-logs nothing
# =========================================================================
repo = _repo()
j = _journal()
loop = DevLoop(planner=_PLANNER, journal=j, live=False, run=_run_in(repo))
res = loop.run_once(_BOARD, set(), LoopState(halted=True, halt_reason="earlier"))
check("D: a halted loop returns HALTED and does nothing", res.action is Action.HALTED)
check("D: a halted loop writes no new journal lines",
      open(j.path, encoding="utf-8").read() == "")

# =========================================================================
# E. defaults are safe: a bare DevLoop never pushes/merges/commits
# =========================================================================
_bare = DevLoop(planner=_PLANNER, journal=_journal())
check("E: default live is False", _bare.live is False)
check("E: default worker is inert (off until explicitly wired)",
      _bare.run_worker.__name__ == "_inert_worker")
check("E: default tier is ATTENDED", _bare.config.tier is Tier.ATTENDED)

print(f"\n{'FAILED' if _failures else 'OK'}: {_failures} failure(s)")
sys.exit(1 if _failures else 0)
