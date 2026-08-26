# 04 — Orchestrator: the loop's control logic (§4, §7, §8, §9)

**Lane:** reversible (new isolated infra module + its own test). The module
performs NO side effects itself — running `implement`, `gh merge`, and writing
`attention.log` are injected adapters — so it changes no pipeline behaviour, no
model-facing surface, no live state on its own.

**Why the side effects are injected:** this is the seat where a merge actually
happens (§6b: "the loop must never declare its own work good"). Keeping the
decision pure and the outward actions behind an `Adapters` boundary is what lets
the whole cycle be mutation-verified with fakes and keeps the loop unable to
widen its own authority.

**Blocked by:** #02 (the gate it decides with) and #03 (the evidence it decides
over). Stacked on #03.

**Status:** ready-for-agent

- [ ] **Task selection (§7):** `select_next` picks only a `ready-for-agent`
      ticket whose blockers are all done (the frontier), deterministically
      (ties break by id); a fuzzy/unready ticket is never picked.
- [ ] **Action (§6b/§9):** `decide_action` maps a `GateDecision` + tier onto
      MERGE (auto), HUMAN_MERGE (gate green but ATTENDED tier / DOCS lane), or
      ESCALATE (blocked or vetoed), exhaustively and exclusively.
- [ ] **Tripwire (§8):** `check_halt` HALTS the loop (not merely alerts) on a
      surface-parity break, a CI regression, or N consecutive auto-merges; the
      halt is sticky and names its reason; the budget is small by default.
- [ ] **Cycle:** `run_cycle` is a no-op once halted; picks a frontier ticket or
      goes IDLE; performs exactly one outward action via the adapters; increments
      the merge streak on MERGE and resets it otherwise; applies the tripwire
      from the same evidence the gate saw (a proven False regression halts; an
      unverified None does not).
- [ ] **Default autonomy is ATTENDED (§9):** a fresh loop asks a human and never
      auto-merges until the tier is deliberately raised.
- [ ] Pure decisions unit + mutation-verified; the cycle proven end-to-end with
      recording fake adapters.
