"""Offline test for the publish glue (dev_loop/publish.py).

Runnable with no deps: `python -m dev_loop.test_publish`. No real `git push` or
`gh` runs — the subprocess runner is a recording fake, and the journal writes to a
temp file. The load-bearing property — DRY-RUN pushes nothing and opens nothing —
is asserted directly.
"""
from __future__ import annotations

import datetime as _dt
import os
import sys
import tempfile

from dev_loop.adapters import Journal
from dev_loop.harness import Run
from dev_loop.orchestrator import Ticket
from dev_loop.publish import Published, Publisher, pr_content, _pr_url_from
from dev_loop.worker import WorkPlan

_failures = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global _failures
    if condition:
        print(f"PASS  {name}")
    else:
        _failures += 1
        print(f"FAIL  {name}" + (f" -- {detail}" if detail else ""))


def _journal():
    fd, path = tempfile.mkstemp(prefix="devloop-pub-", suffix=".log")
    os.close(fd)
    return Journal(path, clock=lambda: _dt.datetime(2026, 8, 26, 12, 0, 0))


def _read(j):
    with open(j.path, encoding="utf-8") as fh:
        return fh.read()


class RunScript:
    """Answers a queue of (rc, out) in order and records the commands seen."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, cmd, cwd=None):
        self.calls.append(cmd)
        rc, out = self.responses.pop(0)
        return Run(rc, out)


_T = Ticket("09-x", ready=True)
_PLAN = WorkPlan(scoped_goal="do the thing", verify_cmd=["python", "-m", "dev_loop.test_gate"])
_BRANCH = "dev-loop/09-x"


# --- pr_content is factual and states the verify command ---
_title, _body = pr_content(_T, _PLAN)
check("PR title carries the scoped goal", _title == "dev-loop: do the thing")
check("PR body names the ticket and verify command",
      "09-x" in _body and "python -m dev_loop.test_gate" in _body)
check("PR body is honest that the loop opened it", "autonomous dev loop" in _body)

# --- URL extraction ---
check("pr url parsed from gh output",
      _pr_url_from("some noise\nhttps://github.com/o/r/pull/42\n")
      == "https://github.com/o/r/pull/42")
check("pr url None when absent", _pr_url_from("nothing here") is None)

# --- DRY-RUN pushes nothing, opens nothing, records both intents ---
j = _journal()
spy = RunScript()  # empty: any call would IndexError -> proves nothing ran
pub = Publisher(live=False, journal=j, run=spy)
res = pub.publish(_T, _PLAN, _BRANCH)
check("dry-run runs no subprocess at all", spy.calls == [], str(spy.calls))
check("dry-run reports not pushed, no PR, but ok (no-op completed)",
      res.pushed is False and res.pr_ref is None and res.ok is True)
check("dry-run journals the push intent tagged DRY-RUN",
      "DRY-RUN\tpublish\t09-x\twould push" in _read(j))
check("dry-run journals the PR-open intent", "would open PR dev-loop/09-x" in _read(j))

# --- LIVE happy path: push then create, PR url captured ---
j = _journal()
spy = RunScript((0, ""), (0, "https://github.com/o/r/pull/77\n"))
pub = Publisher(live=True, journal=j, run=spy)
res = pub.publish(_T, _PLAN, _BRANCH)
check("live runs push then gh pr create, in that order",
      spy.calls[0][:2] == ["git", "push"] and spy.calls[1][:3] == ["gh", "pr", "create"])
check("live returns pushed + the PR url + ok",
      res.pushed and res.pr_ref == "https://github.com/o/r/pull/77" and res.ok)
check("live journals the opened PR", "LIVE\tpublish\t09-x\topened PR https" in _read(j))

# --- LIVE push failure: no PR is opened for an unpushed branch ---
j = _journal()
spy = RunScript((1, "rejected"))
pub = Publisher(live=True, journal=j, run=spy)
res = pub.publish(_T, _PLAN, _BRANCH)
check("a failed push does NOT attempt to open a PR", len(spy.calls) == 1)
check("a failed push reports not-ok, not-pushed", not res.ok and not res.pushed)
check("a failed push is journalled", "push FAILED" in _read(j))

# --- LIVE PR-create failure: pushed True but not ok ---
j = _journal()
spy = RunScript((0, ""), (1, "a pull request already exists"))
pub = Publisher(live=True, journal=j, run=spy)
res = pub.publish(_T, _PLAN, _BRANCH)
check("a failed PR create still reports the branch pushed but publish not ok",
      res.pushed is True and res.ok is False)
check("a failed PR create is journalled", "PR create FAILED" in _read(j))

print(f"\n{'FAILED' if _failures else 'OK'}: {_failures} failure(s)")
sys.exit(1 if _failures else 0)
