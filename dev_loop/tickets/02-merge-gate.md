# 02 — Merge gate: the deterministic authority (§5, §6, §6b)

**Lane:** reversible (new isolated infra module + its own test; no pipeline
behaviour, no model-facing surface, no outward effect, no live state).

**Why the harness owns this and not `implement`:** the spec is explicit (§4b) —
`implement` ends by committing *regardless of what code-review found*, so a loop
that trusts a worker's own commit **is** the loop self-certifying, the one
forbidden thing. The merge authority must therefore live in the harness, OUTSIDE
any skill. This ticket builds that authority as a **pure decision**: the live
I/O that produces the evidence (running pytest, checking out the parent commit
for red-green) is a separate, later brick — it collides with the shared-working
-tree hazard and needs a worktree, and it must not contaminate the decision core.

**What to build:** a pure function `evaluate(evidence)` that takes structured
evidence about a candidate change and returns the gate verdict. It composes the
whole trust stack with two load-bearing asymmetries from §6b:

- **Deterministic only authorizes.** The deterministic gate (path authority §3 +
  red-green §6 + `run_suites` floors + `surface_preflight` parity + pytest) is
  the *only* thing that can turn merge on.
- **The reviewer can only subtract.** The advisory `/code-review` layer may VETO
  (block auto-merge, route to digest) but a clean review NEVER blesses on its own
  — it cannot remove a deterministic blocker.

**Blocked by:** #01 (reuses `allowlist.classify_change`'s `Verdict` as the §3
input). Merged, so unblocked.

**Status:** ready-for-agent

- [ ] `evaluate(evidence)` returns a decision with `.gate_green` (deterministic
      authority passed), `.vetoed` (advisory veto fired), `.auto_merge_authorized`
      (final, tier-aware), and `.blockers` (list of `(code, reason)`).
- [ ] **Fail-closed:** any evidence field left unknown (`None`) blocks with an
      `unverified:<field>` reason — absence of proof is never proof.
- [ ] **Path authority (§3):** a non-allowed `allowlist` Verdict blocks.
- [ ] **Deterministic green (§5):** `pytest_green`, `run_suites_passed`,
      `surface_parity_ok` each must be True; False or None blocks.
- [ ] **Anti-inert (§6), class-tiered:** a CODE change with no proven red-green is
      presumed inert and blocked; a DOCS change needs a `no_behavior_change_ack`
      to be gate-green and never auto-merges in any tier (always routes to a
      human / digest ack — the §6-vs-§9 conflict resolved toward §2 safety).
- [ ] **Learned-RED (§5) each blocks even when pytest is green:** floor lowered,
      `KNOWN_SURFACE_PROBLEMS` entry added, a sheet-defined key's `raw.get()`
      default edited, a new check with no mutation-kill, a claim with no
      discriminating test.
- [ ] **Advisory asymmetry (§6b):** `reviewer_veto=True` blocks auto-merge; a
      clean review (`False`) authorizes nothing on its own; `None` blocks
      (review must have run).
- [ ] **Tier policy (§9):** ATTENDED never auto-merges (human merges) even when
      the gate is green; SEMI/HANDS_OFF auto-merge only when gate green AND not
      vetoed AND the class rule permits.
- [ ] Pure: no I/O, no network, importable anywhere. Red-green proven and every
      branch mutation-verified.
