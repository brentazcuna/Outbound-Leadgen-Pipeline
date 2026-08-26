# 05 — Live adapters: the loop's side effects, dry-run first (§4, §8)

**Lane:** reversible (new isolated infra module + its own test). It *can* perform
outward actions (`gh pr merge`) — but only when explicitly set `live=True`, and
even then only the orchestrator decides whether `merge` is called at all.

**What to build:** the live implementation of the orchestrator's `Adapters`
boundary — run the worker + gather evidence, merge a PR, and write the operator
journal — with dry-run as the default and safety guards that make an accidental
merge structurally impossible.

**Blocked by:** #02 (gate), #03 (harness/gather), #04 (orchestrator/Adapters).
Stacked on #04.

**Status:** ready-for-agent

- [ ] **Dry-run default:** `live=False` unless explicitly enabled. A dry-run
      `merge` records the intended command and runs NOTHING — a second lock on
      top of the orchestrator's tier gate.
- [ ] **Fail-closed evidence:** no worker wired, or a failed build, yields an
      all-unverified `GateEvidence` the gate blocks. An unrun worker can never
      become a merge.
- [ ] **Live merge is loud:** runs the command and RAISES on a non-zero exit, so
      a failed merge is never silently treated as done; journalled either way.
- [ ] **Operator journal (§8):** append-only, written in BOTH modes (visibility
      is the point), every line tagged LIVE/DRY-RUN so the two are never confused.
- [ ] **Injected seams:** the worker spawn (`build`), the subprocess `run`, and
      the evidence `gather` are injected — the environment-specific `implement`
      spawn is never hardwired — so the module is exercised entirely with fakes.
- [ ] End-to-end proof: driven through the real `run_cycle`, a DRY-RUN adapter
      performs no real merge even when the orchestrator decides MERGE. Both the
      dry-run guard and the fail-closed default are mutation-verified.
