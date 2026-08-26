# 08 — Planner: approved criteria into a WorkPlan (§4, §7)

**Lane:** reversible (new isolated infra module + its own test; pure parsing plus
an injected loader). No model call, no plan usage.

**What it is:** the §4 planner seat and the §7 acceptance-criteria entry gate,
made mechanical. `make_planner(load_text)` returns the `(Ticket) -> WorkPlan |
None` callable `GitWorker(plan=…)` expects; `parse_plan(text)` is the pure parser
underneath.

**The load-bearing §7 rule:** the planner NEVER invents criteria. A ticket must
carry an explicit, machine-checkable `verify` command (the human-approved output
of `to-tickets`). No `verify` ⇒ `None` ⇒ the build seam is inert ⇒ the ticket is
PARKED for a human. This is what keeps the loop working only against finish lines
a person already signed off.

Ticket contract (plain lines, not bold; value may be `backtick`-wrapped):
`verify: <command>` (REQUIRED) · `goal: <text>` (OPTIONAL, falls back to the H1).

**Blocked by:** #04 (`Ticket`), #07 (`WorkPlan`). All merged.

**Status:** ready-for-agent

- [ ] `parse_plan(text)` returns a `WorkPlan(scoped_goal, verify_cmd)` only when a
      `verify` command is present; otherwise `None` (the park gate).
- [ ] `verify` is split with `shlex`; an empty value, a value that splits to
      nothing, or an empty executable token all yield `None`.
- [ ] `goal` comes from the `goal:` directive, else the H1 title with any
      `NN — ` prefix stripped; a ticket with neither is not actionable.
- [ ] A directive is a plain `name:` line (a leading list marker is allowed,
      markdown bold is NOT), so prose mentioning the word is never mistaken for it.
- [ ] `make_planner(load_text)` adapts to the `GitWorker` plan shape; a loader that
      finds no text yields `None` (fail-closed park). `ticket_file_loader` reads
      `<id>*.md` and returns `None` when missing.
- [ ] Pure and deterministic; the park gate and the empty-executable guard are
      mutation-verified.
