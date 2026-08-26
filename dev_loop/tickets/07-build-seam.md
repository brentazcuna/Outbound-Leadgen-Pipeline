# 07 — The build seam: spawn a worker, isolated, off by default (§4)

**Lane:** reversible (new isolated infra module + its own test). It *can* spawn a
worker that writes code — but only when a real `run_worker` is explicitly passed;
the default is inert and produces nothing.

**What it is:** the one live edge of the loop — `GitWorker.build(ticket)` is the
callable the live adapter's `build` seam expects. It plans the ticket, runs the
worker in an isolated worktree, and returns the `BuildOutcome(base, head,
verify_cmd, ok)` the harness measures.

**Plan usage, not a billed API call:** the worker is spawned through the `claude`
CLI (`claude_cli_worker`), so it draws on Claude Code PLAN usage. There is no
`ANTHROPIC_API_KEY` path in this module.

**Blocked by:** #03 (harness worktree/`repo_root`), #04 (`Ticket`), #05
(`BuildOutcome`). All merged.

**Status:** ready-for-agent

- [ ] **Isolated:** the worker runs in its own `git worktree` on a fresh branch
      off the base — never the shared checkout; the worktree is always removed,
      the branch kept for the PR.
- [ ] **Off by default:** the planner (`plan`) and worker spawn (`run_worker`)
      are injected; both default to inert, so a wired-but-unconfigured seam
      produces no commits and the gate blocks fail-closed.
- [ ] **No self-approval:** a worker that reports success but commits nothing (no
      advance past base) is treated as inert (`ok=False`); a built change with no
      red-green is still blocked by the gate.
- [ ] **Plan usage:** `claude_cli_worker` builds a headless `claude -p` command;
      it is returned, never executed by the module, and drawing on plan usage is
      an explicit line of code, never a default.
- [ ] Fail-closed on every step (no planner, no plan, unresolvable base, worker
      failure, no commit). Proven end-to-end against a throwaway git repo; the
      no-commit-is-inert and no-planner guards mutation-verified; the CLI command
      shape asserted without ever running it.
