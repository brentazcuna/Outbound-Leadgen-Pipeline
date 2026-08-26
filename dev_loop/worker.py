"""The build seam — spawn a worker on a ticket, in isolation, OFF by default
(#324 §4).

This is the one live edge of the loop: it runs the `implement` worker, which is a
Claude session that writes and commits code. The worker is spawned through the
`claude` CLI, so it draws on the Claude Code PLAN usage — NOT a separate Anthropic
API call (there is no `ANTHROPIC_API_KEY` path here). Wiring it means building the
plumbing that *can* spawn a worker — not turning autonomous runs on. Two guards,
matching the rest of the loop:

  * ISOLATED. The worker runs in its own `git worktree` on a fresh branch off the
    base, never the shared checkout (the same shared-working-tree rule the harness
    follows). The worktree is always removed; the branch is kept for the PR.
  * OFF BY DEFAULT. The planner (`plan`) and the worker spawn (`run_worker`) are
    injected. Their defaults are inert: no plan, or a worker that does nothing,
    yields `BuildOutcome(ok=False)` — no commits, so the gate blocks fail-closed.
    A real worker is switched on only by passing `run_worker` explicitly, which
    starts drawing on Claude Code plan usage and is gated by §9 (not until go-live).

`GitWorker.build` is the callable the live adapter's `build` seam expects; it
returns the `BuildOutcome(base, head, verify_cmd, ok)` the harness measures.
"""
from __future__ import annotations

import shutil
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass

from .adapters import BuildOutcome
from .harness import Run, _run, repo_root
from .orchestrator import Ticket


@dataclass(frozen=True)
class WorkPlan:
    """The planner's output for one ticket (the §4 planner seat): what to build
    and the machine-checkable command that proves it. `verify_cmd` becomes the
    red-green command the harness runs — so a plan with no real check cannot yield
    a mergeable change."""

    scoped_goal: str
    verify_cmd: list[str]


def _inert_worker(worktree: str, ticket: Ticket, plan: WorkPlan) -> bool:
    """Default worker: does NOTHING and reports no work. With this in place the
    seam is wired but produces no commits, so nothing can merge. Replace with a
    real spawn (e.g. `claude_cli_worker`) only at go-live."""
    return False


def claude_cli_worker(prompt_template: str = "/implement {goal}",
                      extra_args: tuple[str, ...] = ()):
    """Build a `run_worker` that spawns a headless `implement` session via the
    `claude` CLI in the worktree — so it runs on Claude Code PLAN usage, not a
    separate Anthropic API call. Returned but NOT invoked here; passing it to
    `GitWorker` is what turns on autonomous work. The command shape is the starting
    point; the caller owns the exact CLI flags, tool allowlist, and any limits.

    Kept as a factory (not the default) precisely so that turning the loop live is
    an explicit line of code, never an accident of a default."""
    def run_worker(worktree: str, ticket: Ticket, plan: WorkPlan, run=_run) -> bool:
        prompt = prompt_template.format(goal=plan.scoped_goal, ticket=ticket.id)
        cmd = ["claude", "-p", prompt, *extra_args]
        return run(cmd, cwd=worktree).rc == 0
    return run_worker


@contextmanager
def _worktree_branch(base: str, branch: str, run=_run):
    """A throwaway worktree checked out to a NEW branch off `base`. The worktree
    is always removed; the branch survives (it carries the worker's commits for a
    PR). NEVER a checkout of the shared tree."""
    root = repo_root(run=run)
    path = tempfile.mkdtemp(prefix="devloop-worker-")
    add = run(["git", "worktree", "add", "-b", branch, path, base], cwd=root)
    if add.rc != 0:
        shutil.rmtree(path, ignore_errors=True)
        raise RuntimeError(f"worktree add failed: {add.out.strip()}")
    try:
        yield path
    finally:
        run(["git", "worktree", "remove", "--force", path], cwd=root)
        shutil.rmtree(path, ignore_errors=True)


def _rev_parse(ref: str, cwd: str | None, run) -> str | None:
    r = run(["git", "rev-parse", ref], cwd=cwd)
    return None if r.rc != 0 else r.out.strip()


@dataclass
class GitWorker:
    base_ref: str = "master"
    plan: "callable | None" = None          # (Ticket) -> WorkPlan | None
    run_worker: "callable" = _inert_worker   # (worktree, Ticket, WorkPlan) -> bool
    run: "callable" = _run

    def branch_for(self, ticket: Ticket) -> str:
        return f"dev-loop/{ticket.id}"

    def build(self, ticket: Ticket) -> BuildOutcome:
        """Plan → isolate → run the worker → report. Fail-closed at every step: no
        planner, no plan, an unresolvable base, a worker that fails, or a worker
        that produced NO new commit all yield `ok=False` — and `ok=False` evidence
        is what the gate blocks."""
        plan = self.plan(ticket) if self.plan else None
        if plan is None:
            return BuildOutcome(base="", head="", verify_cmd=[], ok=False)

        base = _rev_parse(self.base_ref, cwd=None, run=self.run)
        if base is None:
            return BuildOutcome(base="", head="", verify_cmd=plan.verify_cmd, ok=False)

        branch = self.branch_for(ticket)
        with _worktree_branch(base, branch, run=self.run) as wt:
            worked = self.run_worker(wt, ticket, plan)
            head = _rev_parse("HEAD", cwd=wt, run=self.run)

        # ok requires BOTH a successful worker AND a real advance past base — a
        # worker that reports success but commits nothing is inert, not done.
        ok = bool(worked) and head is not None and head != base
        return BuildOutcome(base=base, head=head or "", verify_cmd=plan.verify_cmd, ok=ok)
