"""Offline test for the loop orchestrator (dev_loop/orchestrator.py).

Runnable with no deps: `python -m dev_loop.test_orchestrator`. Prints one PASS
line per check and exits non-zero if any fail.

The three pure decisions (selection, action, tripwire) are mutation-verified by
positive+negative cases; `run_cycle` is driven end-to-end with fake adapters that
record their calls, so the state machine and the "exactly one outward action"
contract are proven without touching git, gh, or a real worker.
"""
from __future__ import annotations

import dataclasses
import sys

from dev_loop.allowlist import Verdict
from dev_loop.gate import ChangeClass, GateEvidence, Tier
from dev_loop.orchestrator import (
    Action, Adapters, LoopConfig, LoopState, Ticket,
    check_halt, decide_action, run_cycle, select_next,
)
from dev_loop.gate import evaluate

_failures = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global _failures
    if condition:
        print(f"PASS  {name}")
    else:
        _failures += 1
        print(f"FAIL  {name}" + (f" -- {detail}" if detail else ""))


# =========================================================================
# §7 task selection
# =========================================================================

_A = Ticket("01-a", ready=True)
_B = Ticket("02-b", ready=True, blockers=("01-a",))
_C = Ticket("03-c", ready=False)  # no ready-for-agent label

check("selects the only ready unblocked ticket",
      select_next([_A], done_ids=set()) is _A)
check("does NOT select a non-ready ticket", select_next([_C], set()) is None)
check("does NOT select a ticket with an unmet blocker",
      select_next([_B], set()) is None)
check("selects a ticket once its blocker is done",
      select_next([_B], {"01-a"}) is _B)
check("does NOT reselect a done ticket", select_next([_A], {"01-a"}) is None)
check("empty board yields None", select_next([], set()) is None)
check("deterministic tie-break by id",
      select_next([Ticket("09-z", True), Ticket("04-m", True)], set()).id == "04-m")


# =========================================================================
# §6b / §9 action decision
# =========================================================================

def _green(**kw) -> GateEvidence:
    base = GateEvidence(
        allowlist=Verdict(allowed=True, blocked=[]),
        pytest_green=True, run_suites_passed=True, surface_parity_ok=True,
        change_class=ChangeClass.CODE, red_green_proven=True,
        floor_lowered=False, known_surface_problem_added=False,
        sheet_key_default_edited=False, new_check_without_mutation_kill=False,
        claim_without_discriminating_test=False, reviewer_veto=False,
        tier=Tier.SEMI,
    )
    return dataclasses.replace(base, **kw)


_auto = evaluate(_green(tier=Tier.SEMI))
check("auto-mergeable verdict -> MERGE", decide_action(_auto, Tier.SEMI)[0] is Action.MERGE)

_attended = evaluate(_green(tier=Tier.ATTENDED))
check("green under ATTENDED -> HUMAN_MERGE",
      decide_action(_attended, Tier.ATTENDED)[0] is Action.HUMAN_MERGE)

_vetoed = evaluate(_green(tier=Tier.SEMI, reviewer_veto=True))
check("green but vetoed -> ESCALATE", decide_action(_vetoed, Tier.SEMI)[0] is Action.ESCALATE)

_red = evaluate(_green(tier=Tier.SEMI, pytest_green=False))
check("deterministic failure -> ESCALATE", decide_action(_red, Tier.SEMI)[0] is Action.ESCALATE)
check("ESCALATE reason names the blocker",
      "pytest_green" in decide_action(_red, Tier.SEMI)[1])


# =========================================================================
# §8 tripwire
# =========================================================================

_s0 = LoopState()
check("clean state does not halt",
      not check_halt(_s0, ci_regression=False, parity_break=False,
                     max_consecutive_merges=3).halted)
check("parity break halts",
      check_halt(_s0, ci_regression=False, parity_break=True,
                 max_consecutive_merges=3).halt_reason == "surface parity break")
check("CI regression halts",
      check_halt(_s0, ci_regression=True, parity_break=False,
                 max_consecutive_merges=3).halt_reason == "CI regression")
check("N consecutive merges halts at the budget",
      check_halt(LoopState(consecutive_merges=3), ci_regression=False,
                 parity_break=False, max_consecutive_merges=3).halted)
check("below the budget does not halt",
      not check_halt(LoopState(consecutive_merges=2), ci_regression=False,
                     parity_break=False, max_consecutive_merges=3).halted)
check("an already-halted state stays halted and is not overwritten",
      check_halt(LoopState(halted=True, halt_reason="first"), ci_regression=True,
                 parity_break=True, max_consecutive_merges=3).halt_reason == "first")


# =========================================================================
# run_cycle — the state machine with fake adapters
# =========================================================================

class Recorder:
    def __init__(self, evidence):
        self._evidence = evidence
        self.merged = []
        self.escalated = []

    def as_adapters(self):
        return Adapters(
            evidence=lambda ticket, tier: (
                self._evidence(ticket) if callable(self._evidence) else self._evidence),
            merge=lambda ticket, ev: self.merged.append(ticket.id),
            escalate=lambda ticket, dec: self.escalated.append(ticket.id),
        )


_cfg = LoopConfig(tier=Tier.SEMI, max_consecutive_merges=3)

# HALTED state is a no-op that touches nothing.
_r = Recorder(_green())
_res = run_cycle([_A], set(), _r.as_adapters(),
                 LoopState(halted=True, halt_reason="x"), _cfg)
check("a halted loop returns HALTED and acts on nothing",
      _res.action is Action.HALTED and not _r.merged and not _r.escalated)

# No eligible ticket -> IDLE, no action.
_r = Recorder(_green())
_res = run_cycle([_C], set(), _r.as_adapters(), LoopState(), _cfg)
check("no frontier ticket -> IDLE", _res.action is Action.IDLE and not _r.merged)

# A clean CODE change under SEMI -> MERGE, streak increments, merge adapter fired.
_r = Recorder(_green(tier=Tier.SEMI))
_res = run_cycle([_A], set(), _r.as_adapters(), LoopState(), _cfg)
check("clean change auto-merges and calls the merge adapter",
      _res.action is Action.MERGE and _r.merged == ["01-a"])
check("a merge increments the consecutive-merge streak",
      _res.state.consecutive_merges == 1)
check("a merge does NOT escalate", not _r.escalated)

# A vetoed change -> ESCALATE, streak reset, escalate adapter fired, no merge.
_r = Recorder(_green(tier=Tier.SEMI, reviewer_veto=True))
_res = run_cycle([_A], set(), _r.as_adapters(),
                 LoopState(consecutive_merges=2), _cfg)
check("a vetoed change escalates and does not merge",
      _res.action is Action.ESCALATE and _r.escalated == ["01-a"] and not _r.merged)
check("a non-merge resets the consecutive-merge streak",
      _res.state.consecutive_merges == 0)

# A parity break this cycle halts the whole loop (not just the ticket).
_r = Recorder(_green(tier=Tier.SEMI, surface_parity_ok=False))
_res = run_cycle([_A], set(), _r.as_adapters(), LoopState(), _cfg)
check("a parity break halts the loop", _res.state.halted
      and _res.state.halt_reason == "surface parity break")

# The 3rd consecutive auto-merge trips the budget and halts for the next cycle.
_r = Recorder(_green(tier=Tier.SEMI))
_res = run_cycle([_A], set(), _r.as_adapters(),
                 LoopState(consecutive_merges=2), _cfg)
check("the merge at the budget both merges AND halts",
      _res.action is Action.MERGE and _r.merged == ["01-a"] and _res.state.halted)

# Default config is ATTENDED — a fresh loop never auto-merges.
_r = Recorder(_green(tier=Tier.ATTENDED))
_res = run_cycle([_A], set(), _r.as_adapters(), LoopState(), LoopConfig())
check("the default tier is ATTENDED, so a fresh loop asks a human, never auto-merges",
      _res.action is Action.HUMAN_MERGE and not _r.merged)

print(f"\n{'FAILED' if _failures else 'OK'}: {_failures} failure(s)")
sys.exit(1 if _failures else 0)
