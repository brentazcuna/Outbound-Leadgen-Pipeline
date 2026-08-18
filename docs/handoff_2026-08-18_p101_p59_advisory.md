# Handoff 2026-08-18 — P101: P59 closer-family gate → ADVISORY (#247)

**MERGED to master 2026-08-18** as squash `8bcb135` (PR
[#248](https://github.com/brentazcuna/huddleup-pipeline/pull/248)); issue #247
CLOSED; remote branch deleted. Both `/code-review` axes clean, CI suites green.
Rubric **v1.29 (P101) is now LIVE** in production generation. FM-10 sheet synced
to v1.29. **The only thing LEFT is the report-only week + Derek taste call**
(§ "What's LEFT" below). NOT yet live-verified — that is what the report-only
week measures.

## What shipped

Issue #247 / spec `docs/spec_p59_advisory_2026-08-18.md`, implemented via the
`rubric-patcher` skill = **P101, rubric v1.28 → v1.29**.

- **Merged:** squash `8bcb135` on `master` (PR #248, off origin/master
  `94f7e99`). Original branch commit was `8f9adb0`; branch now deleted.
- **The whole change is ONE operator** in `src/generation.py` `_generate_one`:
  `hard_ok = check.ok and novelty.ok and vp_budget.ok and thesis.ok` — `budget.ok`
  (P59 closer FAMILY) removed. A draft whose only fault is a repeated closer
  family is now accepted (queued) on attempt 0 instead of force-regenerated then
  dropped. Same advisory move P71 made to the verifier.
- Everything else in the ladder is UNCHANGED on purpose:
  - `budget` still computed → feeds report-only telemetry (`P59 closers:` /
    UNPREVENTED line, `retroactive_block_count`) AND the corrective nudge
    (`feedback` + `draft_needs_new_closer`), so a family failure that CO-OCCURS
    with a real failure still carries "vary your closer" into its
    already-happening regen, and P77's invariant (family nudge never reaches a
    contradictory repair) holds.
  - A family-only draft can no longer return `None` → can never enter `run()`'s
    B4 `len(dropped)/len(workable) > 0.5` set. **B4 disconnected from family
    drops with zero B4 code change.**
  - Real hard failures (vocab, length, mirror, P57 scaffold `novelty`) still drop.
- **Scope, decided explicitly:** only the closer FAMILY loses its gate.
  `vp_budget` (P73) and `thesis` (P74) stay HARD — out of scope for #247.
  `regen_max_cycles` unchanged (spend cap stays put). `CLOSER_FAMILY_MAX_SHARE`
  (0.40) / min-allowance (2) are code constants, left as-is (change is at the
  CALL SITE, not the pure checks).

## Surfaces touched
- `rubrics/comment_rubric_v1_29.md` (renamed from v1_28): 3e "**Enforced** —
  family concentration" → "**Guided, not gated**"; Step-4 checklist line "an
  aim, not a drop"; P101 patch-log entry; header v1.29. **Preserved the
  `family exceeds ~40%` / `family over ~35–40%` substrings** that
  `check_threshold_parity` anchors on.
- `src/generation.py` (`hard_ok`, P101 rationale block, `RUBRIC_PATH` → v1_29),
  `src/core.py` (`RUBRIC_VERSION` → "v1.29").
- **Deliberately NOT touched:** `src/mechanical_checks.py` (pure checks stay for
  telemetry), `prompts/generation_system.md` + `repair_system.md` (already guide
  variety correctly — this IS the "guide the model" Derek wanted),
  `prompts/verifier_system.md` (verifier not a party; the "code catches
  closer-family concentration" clause left as-is — "catches"="detects", still
  true; flagged as an optional Derek follow-up, NOT a bug).

## Verification
- `check_surfaces()` = exactly the **2 frozen** `KNOWN_SURFACE_PROBLEMS`, no fork.
- Suites **2000 / 96 / 25** (tests_logic floor raised 1995 → 2000).
- **Mutation-verified by diff, both directions:**
  - Re-add `budget.ok` to `hard_ok` → the P101 accept test + both P77(f) retro
    tests flip to drop (FAIL).
  - Drop `budget` from `draft_needs_new_closer` → updated P77(b) co-occurring
    test flips to repair (FAIL).
- Updated the two existing P77 tests my change legitimately broke: (b) now
  co-occurs a real failure to keep exercising budget's retained
  `draft_needs_new_closer` clause; (f)'s otherwise-clean retro drafts are now
  accepted-not-dropped while the report-only retro counter still fires.

## What's LEFT (the gate — per spec, do NOT skip)
1. ~~**Merge** `feat/247-p59-advisory-impl` (push, PR, `/code-review` both
   axes).~~ **DONE 2026-08-18** — PR #248 squash-merged `8bcb135`, both axes
   clean, CI green, #247 closed.
2. ~~**FM-10 spreadsheet sync**~~ **DONE 2026-08-18** — Cheat Sheet `A2` +
   Project Dashboard `B11/B22/B25` → v1.29/P101; also corrected the stale
   "family concentration capped in code" wording in each to "advisory / guided,
   not gated". (`google-sheets` MCP, spreadsheetId
   `1B7V9o1SWgZBNl8TsVLvcRPP4qlGW1WJ7auxOtsgT5Rg`.)
3. **Report-only week (the real gate — STILL OPEN, started at merge):** after the next live cycles, re-census
   the closer-family shares from Run_Log `P59 closers:` vs the **P100 baseline**
   (family-3 41%, "quietly" 49%, took-vs-faded 51%). After ~7 cycles:
   - shares stay <~40% unaided → gate was redundant → follow-up removes
     `check_family_budget` from the ladder (#242 territory).
   - shares spike (monoculture returns) → model still needs the rail → reinstate
     as gate OR keep advisory + tighten rubric/prompt prose.
4. **Derek taste call:** closer variety is his public closing style — surface the
   report-only results to Derek/Brent BEFORE removing the gate for real.

## Gotchas for next session
- **origin/master** is now `8bcb135` (this P101 merge, on top of P100/#243 and
  dynamic canary #244). Local `master` may be stale — always `git fetch` and
  build on `origin/master`, not local master.
- Two P100 implementations existed: `53da90b` (#243, in origin/master — the real
  one) and `2427998` (#241, duplicate/abandoned branch). Don't build on #241.
- `_gen` and `_gen217` in tests_logic.py both alias `src.generation`.
- `closer_signature` is imported as `_csig` in the tests.
