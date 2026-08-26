"""Live adapters — the loop's side effects behind the orchestrator's boundary
(#324 §4, §8). DRY-RUN BY DEFAULT.

The orchestrator (brick 04) performs no side effects itself; it calls three
injected adapters. This module is the *live* implementation of that boundary:
run the worker + gather evidence, `gh pr merge`, and write the operator journal
(`attention.log`, the §8 digest source). Because these are the only outward,
hard-to-reverse actions in the whole loop, two independent guards apply:

  1. DRY-RUN DEFAULT. `live=False` unless explicitly set. A dry-run adapter
     RECORDS the command it would run and does NOT run it. This is a second lock
     on top of the orchestrator's tier gate — even if the orchestrator decided
     MERGE, a dry-run adapter still will not merge.
  2. FAIL-CLOSED EVIDENCE. If the worker did not run or its build is not ready,
     the evidence adapter returns an all-unverified `GateEvidence`, which the
     gate blocks. A missing worker can never become a merge.

The genuinely environment-specific step — spawning the `implement` worker — is an
injected `build` callable, never hardwired here; and the evidence gathering and
subprocess runner are injected seams so this module is exercised with fakes.
"""
from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass

from .gate import GateDecision, GateEvidence, Tier
from .harness import Run, _run, gather_evidence
from .orchestrator import Adapters, Ticket


# --- operator journal (§8: the digest you actually read) ------------------

@dataclass
class Journal:
    """Append-only operator log. Local and in-repo, so it is written in BOTH
    dry-run and live modes — its whole purpose is visibility, and a loop that
    escalates into the void repeats the #86/#87 scar. Each line is tagged with
    the mode, so a dry-run is never mistaken for a real action."""

    path: str
    clock: "callable" = _dt.datetime.now

    def record(self, kind: str, ticket_id: str, detail: str, *, live: bool) -> str:
        mode = "LIVE" if live else "DRY-RUN"
        line = f"{self.clock().isoformat(timespec='seconds')}\t{mode}\t{kind}\t{ticket_id}\t{detail}"
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        return line


# --- build outcome (the worker seat) --------------------------------------

@dataclass(frozen=True)
class BuildOutcome:
    """What an `implement` worker run produced for a ticket. `ok=False` (the
    worker failed, or nothing was built) yields fail-closed evidence."""

    base: str
    head: str
    verify_cmd: list[str]
    ok: bool = True


def _fail_closed_evidence(tier: Tier) -> GateEvidence:
    """All-unverified evidence: every signal is None, so the gate blocks on every
    axis. The safe value when there is nothing real to measure."""
    return GateEvidence(tier=tier)


def _default_merge_cmd(ticket: Ticket) -> list[str]:
    """The merge command for a ticket's PR. `gh` resolves the PR from the branch;
    squash + delete-branch keeps history linear and the branch list clean. Named
    branch convention: `dev-loop/<ticket-id>`. Override via `merge_cmd` if a repo
    numbers or targets its PRs differently."""
    return ["gh", "pr", "merge", f"dev-loop/{ticket.id}",
            "--squash", "--delete-branch"]


# --- the live adapters ----------------------------------------------------

@dataclass
class LiveAdapters:
    journal: Journal
    live: bool = False                       # DRY-RUN unless explicitly enabled
    build: "callable | None" = None          # (Ticket) -> BuildOutcome; None ⇒ dry
    reviewer_veto: "callable | None" = None   # (Ticket, GateEvidence) -> bool|None
    merge_cmd: "callable" = _default_merge_cmd
    run: "callable" = _run
    gather: "callable" = gather_evidence

    def evidence(self, ticket: Ticket, tier: Tier) -> GateEvidence:
        """Run the worker (if wired) and gather evidence. No worker, or a failed
        build ⇒ fail-closed evidence the gate rejects — a merge can never rest on
        an unrun worker."""
        if self.build is None:
            self.journal.record("evidence", ticket.id,
                                 "no worker wired ⇒ fail-closed", live=self.live)
            return _fail_closed_evidence(tier)
        outcome: BuildOutcome = self.build(ticket)
        if not outcome.ok:
            self.journal.record("evidence", ticket.id,
                                 "worker build failed ⇒ fail-closed", live=self.live)
            return _fail_closed_evidence(tier)
        veto = self.reviewer_veto(ticket, outcome) if self.reviewer_veto else None
        return self.gather(outcome.base, outcome.head, tier=tier,
                           verify_cmd=outcome.verify_cmd, reviewer_veto=veto,
                           run=self.run)

    def merge(self, ticket: Ticket, evidence: GateEvidence) -> None:
        """Merge the ticket's PR. Dry-run records the intended command and stops;
        live runs it and raises on a non-zero exit so a failed merge is loud, not
        silently treated as done."""
        cmd = self.merge_cmd(ticket)
        if not self.live:
            self.journal.record("merge", ticket.id,
                                 "would run: " + " ".join(cmd), live=False)
            return
        r: Run = self.run(cmd)
        self.journal.record("merge", ticket.id,
                            f"rc={r.rc}: {' '.join(cmd)}", live=True)
        if r.rc != 0:
            raise RuntimeError(f"merge failed for {ticket.id}: {r.out.strip()}")

    def escalate(self, ticket: Ticket, decision: GateDecision) -> None:
        """Route a blocked/vetoed ticket to the operator journal. Always written
        (visibility is the point), tagged with the current mode."""
        detail = "; ".join(f"{c}: {why}" for c, why in decision.blockers) or "vetoed"
        self.journal.record("escalate", ticket.id, detail, live=self.live)

    def as_adapters(self) -> Adapters:
        return Adapters(evidence=self.evidence, merge=self.merge, escalate=self.escalate)
