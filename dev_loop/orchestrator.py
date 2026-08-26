"""Orchestrator — the loop's control logic (#324 §4, §7, §8, §9).

This is the seat that decides what the loop DOES: which ticket to pick, whether a
gate verdict authorises a merge, and when to HALT the whole loop. It is the most
consequential brick — it is where a merge actually happens — so it follows the
same rule as the rest: the decision is PURE and mutation-verified here; the
side effects (running `implement`, `gh merge`, writing `attention.log`) are thin
injected adapters, never hardwired, so this module can be exercised end-to-end
with fakes and can never widen its own authority.

Three pure decisions, then a cycle that composes them with the gate (brick 02)
over evidence (brick 03):

  * TASK SELECTION (§7) — only a `ready-for-agent` ticket whose blockers are all
    done (the "frontier") is eligible. A fuzzy ticket without approved criteria
    is simply never picked; proposing criteria is the human producer's seat.
  * ACTION (§6b/§9) — the gate's verdict + the autonomy tier decide MERGE (auto),
    HUMAN_MERGE (gate green but a human must merge: ATTENDED tier or the DOCS
    lane), or ESCALATE (blocked or vetoed ⇒ route to the digest).
  * TRIPWIRE (§8) — the loop HALTS (not merely alerts) on a surface-parity break,
    a CI regression, or N consecutive auto-merges. Halting is fail-closed: the
    default budget is small and any of the three stops the loop until a human
    resumes it.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum

from .gate import GateDecision, GateEvidence, Tier, evaluate


class Action(Enum):
    MERGE = "merge"              # auto-merge authorised (§6b + a permitting tier)
    HUMAN_MERGE = "human_merge"  # gate green, but a human merges (ATTENDED / DOCS)
    ESCALATE = "escalate"        # blocked or vetoed ⇒ attention.log + digest
    IDLE = "idle"                # no eligible ticket this cycle
    HALTED = "halted"            # the tripwire has stopped the loop


# --- §7 task selection ----------------------------------------------------

@dataclass(frozen=True)
class Ticket:
    id: str
    ready: bool                    # carries the `ready-for-agent` label
    blockers: tuple[str, ...] = ()  # ids that must be done first


def select_next(tickets, done_ids) -> Ticket | None:
    """The next eligible ticket, or None. Eligible = `ready-for-agent` AND every
    blocker already done (the frontier rule). Deterministic: ties break by id, so
    the same board yields the same pick — a loop must be reproducible."""
    done = set(done_ids)
    eligible = [t for t in tickets
                if t.ready and t.id not in done and all(b in done for b in t.blockers)]
    return min(eligible, key=lambda t: t.id) if eligible else None


# --- §6b / §9 action decision ---------------------------------------------

def decide_action(decision: GateDecision, tier: Tier) -> tuple[Action, str]:
    """Map a gate verdict + tier onto what the loop should do. The three outcomes
    are exhaustive and mutually exclusive."""
    if decision.auto_merge_authorized:
        return Action.MERGE, "gate green, review clean, tier permits auto-merge"
    if decision.gate_green and not decision.vetoed:
        # Deterministically mergeable, but auto-merge is withheld — ATTENDED tier
        # (a human merges) or the DOCS lane (never auto-merges). Ready, not auto.
        return Action.HUMAN_MERGE, "gate green; a human must merge (tier/lane)"
    # Blocked by a deterministic failure, or vetoed by the advisory reviewer.
    reasons = "; ".join(f"{c}: {why}" for c, why in decision.blockers) or "vetoed"
    return Action.ESCALATE, reasons


# --- §8 tripwire ----------------------------------------------------------

@dataclass(frozen=True)
class LoopState:
    consecutive_merges: int = 0
    halted: bool = False
    halt_reason: str | None = None


@dataclass(frozen=True)
class LoopConfig:
    tier: Tier = Tier.ATTENDED          # earned autonomy starts attended (§9)
    max_consecutive_merges: int = 3     # small on purpose; a human checks in


def check_halt(state: LoopState, *, ci_regression: bool, parity_break: bool,
               max_consecutive_merges: int) -> LoopState:
    """Return the state with the tripwire applied. Any one of the three halts the
    loop; the reason names which, so the digest is actionable. A HALT is sticky —
    it clears only when a human resumes the loop."""
    if state.halted:
        return state
    if parity_break:
        return replace(state, halted=True, halt_reason="surface parity break")
    if ci_regression:
        return replace(state, halted=True, halt_reason="CI regression")
    if state.consecutive_merges >= max_consecutive_merges:
        return replace(state, halted=True,
                       halt_reason=f"{state.consecutive_merges} consecutive "
                                   f"auto-merges (budget {max_consecutive_merges})")
    return state


# --- the cycle ------------------------------------------------------------

@dataclass
class CycleResult:
    action: Action
    ticket: Ticket | None
    decision: GateDecision | None
    state: LoopState


@dataclass(frozen=True)
class Adapters:
    """The loop's side effects, injected so the control logic never performs them
    itself. `evidence` runs the worker + harness + review for a ticket and returns
    the assembled GateEvidence; `merge` and `escalate` are the outward actions."""

    evidence: "callable"                    # (Ticket, Tier) -> GateEvidence
    merge: "callable"                       # (Ticket, GateEvidence) -> None
    escalate: "callable"                    # (Ticket, GateDecision) -> None


def run_cycle(tickets, done_ids, adapters: Adapters, state: LoopState,
              config: LoopConfig) -> CycleResult:
    """One loop iteration. Never acts once halted; picks a frontier ticket;
    gathers evidence; lets the pure gate decide; performs exactly one outward
    action through the adapters; then applies the tripwire. Returns everything an
    operator (or the digest) needs to see what happened."""
    if state.halted:
        return CycleResult(Action.HALTED, None, None, state)

    ticket = select_next(tickets, done_ids)
    if ticket is None:
        return CycleResult(Action.IDLE, None, None, state)

    evidence: GateEvidence = adapters.evidence(ticket, config.tier)
    decision = evaluate(evidence)
    action, _reason = decide_action(decision, config.tier)

    if action is Action.MERGE:
        adapters.merge(ticket, evidence)
        state = replace(state, consecutive_merges=state.consecutive_merges + 1)
    else:
        # Any non-merge breaks the auto-merge streak; ESCALATE also routes out.
        if action is Action.ESCALATE:
            adapters.escalate(ticket, decision)
        state = replace(state, consecutive_merges=0)

    # §8 — a parity break or a red suite this cycle halts the whole loop, not just
    # this ticket. Derived from the same evidence the gate saw; a False (not None)
    # is a proven regression, whereas None (unverified) is not treated as a halt.
    state = check_halt(
        state,
        ci_regression=evidence.run_suites_passed is False,
        parity_break=evidence.surface_parity_ok is False,
        max_consecutive_merges=config.max_consecutive_merges,
    )
    return CycleResult(action, ticket, decision, state)
