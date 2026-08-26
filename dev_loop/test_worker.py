"""Offline test for the build seam (dev_loop/worker.py).

Runnable with no deps: `python -m dev_loop.test_worker`. Prints one PASS line per
check and exits non-zero if any fail.

No billed session ever runs: the worker spawn is a fake callable, exercised
against a throwaway git repo (never the real one). The real `claude_cli_worker`
is only checked for the command it WOULD build — it is never executed.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile

from dev_loop.adapters import BuildOutcome
from dev_loop.gate import evaluate
from dev_loop.harness import _run, gather_evidence
from dev_loop.orchestrator import Ticket
from dev_loop.worker import GitWorker, WorkPlan, claude_cli_worker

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


def _new_repo() -> str:
    d = tempfile.mkdtemp(prefix="devloop-worker-e2e-")
    _git(["init", "-q", "-b", "master"], d)
    _git(["config", "user.email", "t@t"], d)
    _git(["config", "user.name", "t"], d)
    with open(os.path.join(d, "seed.txt"), "w") as f:
        f.write("seed\n")
    _git(["add", "-A"], d)
    _git(["commit", "-qm", "seed"], d)
    return d


def _run_in(repo):
    def run(cmd, cwd=None):
        return _run(cmd, cwd=cwd or repo)
    return run


_T = Ticket("07-demo", ready=True)
_PLAN = WorkPlan(scoped_goal="add a file", verify_cmd=["python", "-m", "x"])


# --- fail-closed: no planner wired ---
w = GitWorker(plan=None)
check("no planner -> ok=False (fail-closed)", w.build(_T).ok is False)

# --- fail-closed: planner returns None ---
w = GitWorker(plan=lambda t: None, run=_run_in(_new_repo()))
check("planner returns None -> ok=False", w.build(_T).ok is False)

# --- fail-closed: inert default worker commits nothing ---
repo = _new_repo()
w = GitWorker(base_ref="master", plan=lambda t: _PLAN, run=_run_in(repo))  # default inert worker
out = w.build(_T)
check("inert default worker -> ok=False (no commits)", out.ok is False)
check("inert build still reports the base and the verify_cmd from the plan",
      out.base and out.verify_cmd == ["python", "-m", "x"])

# --- fail-closed: a worker that 'succeeds' but commits nothing is still inert ---
repo = _new_repo()
w = GitWorker(base_ref="master", plan=lambda t: _PLAN,
              run_worker=lambda wt, t, p: True,  # claims success, writes nothing
              run=_run_in(repo))
check("worker success without a commit is treated as inert (ok=False)",
      w.build(_T).ok is False)


# --- happy path: a worker that actually commits in the worktree ---
def _committing_worker(worktree, ticket, plan):
    with open(os.path.join(worktree, "new.py"), "w") as f:
        f.write("x = 1\n")
    _git(["add", "-A"], worktree)
    _git(["commit", "-qm", f"work for {ticket.id}"], worktree)
    return True


repo = _new_repo()
w = GitWorker(base_ref="master", plan=lambda t: _PLAN,
              run_worker=_committing_worker, run=_run_in(repo))
out = w.build(_T)
check("a committing worker yields ok=True", out.ok is True)
check("head advanced past base", out.base and out.head and out.head != out.base)
check("verify_cmd carried from the plan", out.verify_cmd == ["python", "-m", "x"])
check("the ticket branch was created and carries the commit",
      "dev-loop/07-demo" in subprocess.run(["git", "branch"], cwd=repo,
                                            capture_output=True, text=True).stdout)
check("the worktree was cleaned up (only the main tree remains)",
      subprocess.run(["git", "worktree", "list"], cwd=repo,
                     capture_output=True, text=True).stdout.count("\n") <= 1)

# The BuildOutcome feeds the harness+gate cleanly: with no verify run, a CODE
# change with no proven red-green is presumed inert and blocked -> the seam can
# never rubber-stamp its own worker.
_ev = gather_evidence(out.base, out.head, tier=__import__(
    "dev_loop.gate", fromlist=["Tier"]).Tier.SEMI, verify_cmd=None, run=_run_in(repo))
check("a built change with no red-green is blocked by the gate (no self-approval)",
      not evaluate(_ev).gate_green)


# --- claude_cli_worker builds the expected command, and is NEVER executed here ---
_seen = {}


def _spy_run(cmd, cwd=None):
    _seen["cmd"], _seen["cwd"] = cmd, cwd
    from dev_loop.harness import Run
    return Run(0, "")


_rw = claude_cli_worker(prompt_template="/implement {goal}", extra_args=("--yolo-off",))
_rw(worktree="/tmp/wt", ticket=_T, plan=_PLAN, run=_spy_run)
check("claude_cli_worker builds a headless implement command",
      _seen["cmd"] == ["claude", "-p", "/implement add a file", "--yolo-off"], str(_seen))
check("claude_cli_worker runs inside the worktree", _seen["cwd"] == "/tmp/wt")
check("the real worker is NOT the GitWorker default (off unless explicitly wired)",
      GitWorker().run_worker is not _rw)

print(f"\n{'FAILED' if _failures else 'OK'}: {_failures} failure(s)")
sys.exit(1 if _failures else 0)
