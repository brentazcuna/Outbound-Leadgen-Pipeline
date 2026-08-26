"""Publish glue — push the worker's branch and open a PR (#324 §4, §8).

The build seam leaves the worker's commits on a local branch; the merge adapter
acts on a PR. This closes that gap: it pushes the branch and opens the PR so a
human (attended tier) or the merge adapter (semi/hands-off) has something to act
on. Pushing and opening a PR are OUTWARD actions, so this obeys the same rule as
the merge adapter:

  * DRY-RUN BY DEFAULT. `live=False` records what it WOULD push/open and does
    neither. A dry-run cycle can still do real local work (a committing worker on
    a branch) while nothing leaves the machine.
  * JOURNALLED. Every push/PR intent goes to the operator journal (§8), tagged
    LIVE/DRY-RUN, so the digest shows exactly what was published.

The subprocess runner is an injected seam, so this is exercised with fakes — no
real `git push` or `gh` in tests.
"""
from __future__ import annotations

from dataclasses import dataclass

from .adapters import Journal
from .harness import Run, _run
from .orchestrator import Ticket
from .worker import WorkPlan


@dataclass(frozen=True)
class Published:
    branch: str
    pushed: bool           # branch was actually pushed (always False in dry-run)
    pr_ref: str | None     # the PR URL, or None (dry-run, or creation failed)
    ok: bool               # the publish step completed (a dry-run no-op counts)


def pr_content(ticket: Ticket, plan: WorkPlan) -> tuple[str, str]:
    """Title + body for the ticket's PR — factual, and honest that the loop opened
    it. The verify command is stated so a reviewer sees the finish line the gate
    checked against."""
    title = f"dev-loop: {plan.scoped_goal}"
    body = (
        f"Opened by the autonomous dev loop for ticket `{ticket.id}` "
        f"(attended / dry-run unless stated otherwise).\n\n"
        f"**Goal:** {plan.scoped_goal}\n\n"
        f"**Verify:** `{' '.join(plan.verify_cmd)}`\n\n"
        f"The deterministic gate authorises a merge; a clean review never does. "
        f"Do not merge on green alone — see the gate verdict."
    )
    return title, body


def _pr_url_from(out: str) -> str | None:
    """`gh pr create` prints the PR URL; take the last http(s) line."""
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("http://") or line.startswith("https://"):
            return line
    return None


@dataclass
class Publisher:
    live: bool = False
    base_ref: str = "master"
    remote: str = "origin"
    journal: Journal | None = None
    run: "callable" = _run

    def _record(self, ticket_id: str, detail: str) -> None:
        if self.journal is not None:
            self.journal.record("publish", ticket_id, detail, live=self.live)

    def publish(self, ticket: Ticket, plan: WorkPlan, branch: str) -> Published:
        """Push `branch` and open its PR. Dry-run records both intents and performs
        neither. Live pushes first; only on a successful push does it open the PR,
        so a PR is never opened for a branch the remote does not have."""
        title, body = pr_content(ticket, plan)
        push_cmd = ["git", "push", "-u", self.remote, branch]
        pr_cmd = ["gh", "pr", "create", "--base", self.base_ref,
                  "--head", branch, "--title", title, "--body", body]

        if not self.live:
            self._record(ticket.id, "would push: " + " ".join(push_cmd))
            self._record(ticket.id, f"would open PR {branch} -> {self.base_ref}")
            return Published(branch=branch, pushed=False, pr_ref=None, ok=True)

        push: Run = self.run(push_cmd)
        if push.rc != 0:
            self._record(ticket.id, f"push FAILED rc={push.rc}: {push.out.strip()}")
            return Published(branch=branch, pushed=False, pr_ref=None, ok=False)
        self._record(ticket.id, f"pushed {branch}")

        create: Run = self.run(pr_cmd)
        pr_ref = _pr_url_from(create.out)
        if create.rc != 0 or pr_ref is None:
            self._record(ticket.id, f"PR create FAILED rc={create.rc}: {create.out.strip()}")
            return Published(branch=branch, pushed=True, pr_ref=pr_ref, ok=False)
        self._record(ticket.id, f"opened PR {pr_ref}")
        return Published(branch=branch, pushed=True, pr_ref=pr_ref, ok=True)
