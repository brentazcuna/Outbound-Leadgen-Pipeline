"""Driver — the capstone that runs one loop pass (#324 §4).

Every other brick is a part; this wires them into a single attended/dry-run pass
over the ticket board and renders the digest. It is the one place the whole
sequence is visible:

    select (§7) -> plan (§7) -> build in a worktree (§4) -> publish (§8)
                -> gather evidence (§6) -> gate (§5/§6b) -> act (§9) -> tripwire (§8)

Nothing here loosens a guard. Both switches that make the loop *do* something stay
off by default: `run_worker` is inert (no commits) and `live=False` (nothing
pushed, opened, or merged). A default DevLoop therefore runs end to end and
changes nothing outward — the correct state until the §9 go-live gate is met.

The driver owns two things the pure orchestrator cannot:
  * COMPOSED EVIDENCE — it threads build -> publish -> gather into the single
    `evidence` seat `run_cycle` calls, so a fail-closed build never publishes and
    never gathers.
  * HALT JOURNALLING — when the tripwire flips, the driver writes the halt to the
    operator journal, which is what lets the (journal-sourced) digest show it.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .adapters import Adapters, Journal, LiveAdapters, _fail_closed_evidence
from .digest import build_digest
from .gate import GateEvidence, Tier
from .harness import _run, gather_evidence
from .orchestrator import (
    CycleResult, LoopConfig, LoopState, Ticket, run_cycle,
)
from .publish import Publisher
from .worker import GitWorker, _inert_worker


@dataclass
class DevLoop:
    planner: "callable"                      # (Ticket) -> WorkPlan | None
    journal: Journal
    config: LoopConfig = field(default_factory=LoopConfig)
    live: bool = False                       # OFF: nothing pushed/opened/merged
    run_worker: "callable" = _inert_worker    # OFF: worker commits nothing
    base_ref: str = "master"
    reviewer_veto: "callable | None" = None
    gather: "callable" = gather_evidence
    run: "callable" = _run

    def __post_init__(self):
        self.worker = GitWorker(base_ref=self.base_ref, plan=self.planner,
                                run_worker=self.run_worker, run=self.run)
        self.publisher = Publisher(live=self.live, base_ref=self.base_ref,
                                   journal=self.journal, run=self.run)
        self._live_adapters = LiveAdapters(journal=self.journal, live=self.live,
                                           run=self.run)

    # --- the composed evidence seat -------------------------------------
    def _evidence(self, ticket: Ticket, tier: Tier) -> GateEvidence:
        outcome = self.worker.build(ticket)
        if not outcome.ok:
            self.journal.record("evidence", ticket.id,
                                "build not ok -> fail-closed", live=self.live)
            return _fail_closed_evidence(tier)
        plan = self.planner(ticket)
        if plan is not None:
            # publish so a human / the merge adapter has a PR (dry-run: intent only)
            self.publisher.publish(ticket, plan, self.worker.branch_for(ticket))
        veto = self.reviewer_veto(ticket, outcome) if self.reviewer_veto else None
        return self.gather(outcome.base, outcome.head, tier=tier,
                           verify_cmd=outcome.verify_cmd, reviewer_veto=veto,
                           run=self.run)

    def _adapters(self) -> Adapters:
        return Adapters(evidence=self._evidence,
                        merge=self._live_adapters.merge,
                        escalate=self._live_adapters.escalate)

    # --- one pass -------------------------------------------------------
    def run_once(self, board, done_ids, state: LoopState) -> CycleResult:
        """Run a single cycle and journal a fresh halt so the digest can show it.
        The halt is recorded only on the transition into halted (a state that was
        already halted is a no-op cycle and must not re-log)."""
        result = run_cycle(board, done_ids, self._adapters(), state, self.config)
        if result.state.halted and not state.halted:
            tid = result.ticket.id if result.ticket else "-"
            self.journal.record("halt", tid, result.state.halt_reason or "halted",
                                live=self.live)
        return result

    def digest(self, since=None) -> str:
        return build_digest(self.journal.path, since=since)
