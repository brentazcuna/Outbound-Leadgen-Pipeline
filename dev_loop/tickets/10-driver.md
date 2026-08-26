# 10 — Driver: the capstone that runs one loop pass (§4)

**Lane:** reversible (new isolated infra module + its own test + a package
README). It composes existing bricks; it adds no new outward action and loosens
no guard.

**What it is:** `DevLoop` wires planner → build seam → publish into the
orchestrator's `evidence` seat, runs one `run_cycle` pass, and renders the digest.
It owns the two things the pure orchestrator cannot: the composed
build→publish→gather evidence path, and journalling a halt so the digest can show
it.

**Blocked by:** all prior bricks (#04 orchestrator, #05 adapters, #06 digest, #07
worker, #08 planner, #09 publish). All merged.

**Status:** ready-for-agent

- [ ] `DevLoop.run_once(board, done_ids, state)` runs one cycle and returns the
      `CycleResult`.
- [ ] **Composed evidence:** build → (on ok) publish → gather; a fail-closed build
      never publishes and never gathers, and is journalled.
- [ ] **Halt journalling:** on the transition into halted (not a re-log of an
      already-halted state), the driver writes the halt to the journal so the
      (journal-sourced) digest surfaces it.
- [ ] **Safe defaults:** `live=False`, `run_worker` inert, tier ATTENDED — a bare
      `DevLoop` runs the whole pass and changes nothing outward.
- [ ] `digest()` renders the operator summary from the journal.
- [ ] End-to-end proof against a throwaway git repo: a real committing worker
      creates the branch while publish/merge stay dry-run intents; an inert worker
      escalates; a parity break halts and is journalled; a halted loop is a
      silent no-op. The halt-transition guard and the composed fail-closed are
      mutation-verified.
- [ ] A package `README.md` documents the pass, the modules, the three off-by-
      default switches, and the §9 go-live procedure.
