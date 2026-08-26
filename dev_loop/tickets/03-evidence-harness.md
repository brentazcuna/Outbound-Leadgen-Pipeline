# 03 — Live evidence-gathering harness (§6 mechanism)

**Lane:** reversible (new isolated infra module + its own test). It *executes*
git and subprocesses, but only ever reads the repo and operates in throwaway
worktrees; it changes no pipeline behaviour, no model-facing surface, no live
state, and opens/merges nothing.

**What to build:** the I/O layer that turns a real `base..head` change into the
`GateEvidence` the pure gate (brick 02) decides over. It measures every signal
the gate needs that can be measured, and leaves the ones that cannot as inputs
so they reach the gate as unverified (fail-closed).

**Blocked by:** #02 (produces the `GateEvidence` this fills). Stacked on it.

**Status:** ready-for-agent

- [ ] `gather_evidence(base, head, *, tier, …)` returns a `GateEvidence`.
- [ ] **Shared-tree safety:** never `git checkout` the main tree. The parent
      commit (for red-green) is materialised in a `git worktree` that is always
      removed in a `finally`; other revs are read via `git show`.
- [ ] **Path authority** from `git diff --name-only base...head` → `classify_change`.
- [ ] **Suite + parity** from `run_suites.py` exit and `check_surfaces()==[]`,
      run in the head checkout.
- [ ] **Red-green (§6)** proven in a worktree: the change's own test(s) laid over
      the BASE source must FAIL, and the same command on HEAD must PASS. Isolate
      both directions in tests (a non-discriminating test must be refused).
- [ ] **Diff-computable learned-RED:** a lowered `run_suites` floor, a grown
      `KNOWN_SURFACE_PROBLEMS`, an edited `raw.get` default — each parsed across
      revs; an *unchanged* file yields a clean False, not None.
- [ ] **Honest gaps:** "new check without mutation-kill" and "claim without a
      discriminating test" are NOT mechanically computable; they stay inputs
      defaulting to None so the gate blocks until a verifier supplies them.
- [ ] Documented proxies stated as proxies (lane classification; the broad
      `raw.get` default rule that cannot see the sheet).
- [ ] Pure parsers unit-tested with injected text and mutation-verified; the
      worktree red-green path proven end-to-end against a throwaway git repo.
