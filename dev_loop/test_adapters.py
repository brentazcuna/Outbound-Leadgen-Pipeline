"""Offline test for the live adapters (dev_loop/adapters.py).

Runnable with no deps: `python -m dev_loop.test_adapters`. Prints one PASS line
per check and exits non-zero if any fail.

No real `gh`, `git`, or worker runs: the subprocess runner and the evidence
gatherer are injected fakes, and the journal writes to a temp file read back for
assertions. The load-bearing property — DRY-RUN never performs an outward action
even when the orchestrator decides MERGE — is proven end-to-end through the real
`run_cycle`.
"""
from __future__ import annotations

import dataclasses
import os
import sys
import tempfile

from dev_loop.adapters import BuildOutcome, Journal, LiveAdapters, _default_merge_cmd
from dev_loop.gate import ChangeClass, GateEvidence, Tier, evaluate
from dev_loop.harness import Run
from dev_loop.orchestrator import LoopConfig, LoopState, Ticket, Action, run_cycle

_failures = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global _failures
    if condition:
        print(f"PASS  {name}")
    else:
        _failures += 1
        print(f"FAIL  {name}" + (f" -- {detail}" if detail else ""))


def _journal():
    fd, path = tempfile.mkstemp(prefix="devloop-journal-", suffix=".log")
    os.close(fd)
    # a fixed clock keeps lines deterministic
    import datetime
    return Journal(path, clock=lambda: datetime.datetime(2026, 8, 26, 12, 0, 0))


def _read(j: Journal) -> str:
    with open(j.path, encoding="utf-8") as fh:
        return fh.read()


class RunSpy:
    def __init__(self, rc=0, out=""):
        self.calls = []
        self._rc, self._out = rc, out

    def __call__(self, cmd, cwd=None):
        self.calls.append(cmd)
        return Run(self._rc, self._out)


_T = Ticket("02-b", ready=True)


def _green_evidence(**kw) -> GateEvidence:
    base = GateEvidence(
        allowlist=__import__("dev_loop.allowlist", fromlist=["Verdict"]).Verdict(True, []),
        pytest_green=True, run_suites_passed=True, surface_parity_ok=True,
        change_class=ChangeClass.CODE, red_green_proven=True,
        floor_lowered=False, known_surface_problem_added=False,
        sheet_key_default_edited=False, new_check_without_mutation_kill=False,
        claim_without_discriminating_test=False, reviewer_veto=False,
        tier=Tier.SEMI,
    )
    return dataclasses.replace(base, **kw)


# --- default merge command shape ---
check("default merge cmd targets the ticket's branch, squash + delete",
      _default_merge_cmd(_T) == ["gh", "pr", "merge", "dev-loop/02-b",
                                 "--squash", "--delete-branch"])

# --- merge: DRY-RUN records intent, runs NOTHING ---
j = _journal()
spy = RunSpy()
la = LiveAdapters(journal=j, live=False, run=spy)
la.merge(_T, _green_evidence())
check("dry-run merge invokes no subprocess", spy.calls == [], str(spy.calls))
check("dry-run merge records the intended command tagged DRY-RUN",
      "DRY-RUN\tmerge" in _read(j) and "would run: gh pr merge" in _read(j))

# --- merge: LIVE runs the command and records rc ---
j = _journal()
spy = RunSpy(rc=0)
la = LiveAdapters(journal=j, live=True, run=spy)
la.merge(_T, _green_evidence())
check("live merge runs exactly the merge command once",
      spy.calls == [_default_merge_cmd(_T)], str(spy.calls))
check("live merge is journalled as LIVE with rc", "LIVE\tmerge\t02-b\trc=0" in _read(j))

# --- merge: LIVE failure raises (loud, not silently 'done') ---
j = _journal()
la = LiveAdapters(journal=j, live=True, run=RunSpy(rc=1, out="boom"))
_raised = False
try:
    la.merge(_T, _green_evidence())
except RuntimeError:
    _raised = True
check("a failed live merge raises rather than reporting success", _raised)
check("the failed merge is journalled before raising", "rc=1" in _read(j))

# --- evidence: no worker wired ⇒ fail-closed (gate blocks) ---
j = _journal()
la = LiveAdapters(journal=j, build=None)
ev = la.evidence(_T, Tier.SEMI)
check("no-worker evidence is all-unverified and the gate blocks it",
      not evaluate(ev).gate_green)
check("no-worker evidence is journalled as fail-closed", "fail-closed" in _read(j))

# --- evidence: failed build ⇒ fail-closed ---
j = _journal()
la = LiveAdapters(journal=j,
                  build=lambda t: BuildOutcome("B", "H", ["true"], ok=False))
check("failed-build evidence is fail-closed",
      not evaluate(la.evidence(_T, Tier.SEMI)).gate_green)

# --- evidence: successful build ⇒ delegates to the injected gatherer ---
_gather_calls = []


def _fake_gather(base, head, *, tier, verify_cmd, reviewer_veto, run):
    _gather_calls.append((base, head, verify_cmd, reviewer_veto))
    return _green_evidence(tier=tier)


j = _journal()
la = LiveAdapters(
    journal=j, live=True,
    build=lambda t: BuildOutcome("BASE", "HEAD", ["python", "-m", "x"]),
    reviewer_veto=lambda t, outcome: False,
    gather=_fake_gather,
)
ev = la.evidence(_T, Tier.SEMI)
check("successful build routes base/head/verify/veto into the gatherer",
      _gather_calls == [("BASE", "HEAD", ["python", "-m", "x"], False)], str(_gather_calls))
check("gathered evidence passes the gate", evaluate(ev).gate_green)

# --- escalate: always writes, tagged by mode ---
j = _journal()
LiveAdapters(journal=j, live=False).escalate(
    _T, evaluate(_green_evidence(pytest_green=False)))
check("escalate journals the blocker reasons", "escalate" in _read(j)
      and "pytest_green" in _read(j))


# =========================================================================
# END-TO-END: DRY-RUN never merges, even when the orchestrator says MERGE
# =========================================================================
j = _journal()
spy = RunSpy(rc=0)
dry = LiveAdapters(
    journal=j, live=False,   # DRY-RUN
    build=lambda t: BuildOutcome("BASE", "HEAD", ["python", "-m", "x"]),
    reviewer_veto=lambda t, o: False,
    gather=_fake_gather,
    run=spy,
)
res = run_cycle([_T], set(), dry.as_adapters(),
                LoopState(), LoopConfig(tier=Tier.SEMI))
check("orchestrator DID decide MERGE on the clean change", res.action is Action.MERGE)
check("but DRY-RUN performed no real merge subprocess", spy.calls == [], str(spy.calls))
check("the dry-run merge intent was still journalled",
      "DRY-RUN\tmerge\t02-b" in _read(j))

print(f"\n{'FAILED' if _failures else 'OK'}: {_failures} failure(s)")
sys.exit(1 if _failures else 0)
