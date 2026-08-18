# Spec — P59 closer-family: gate → advisory (guide, don't restrict)

Issue: #247. Date: 2026-08-18. **Execute via the `rubric-patcher` skill in a
FRESH session** (this was specced at ~270k context; do not implement in the
specced session). This file is self-contained — a fresh session should be able
to run rubric-patcher against it without re-deriving anything.

## Problem / motivation

The P59 closer-family ratchet is a HARD gate: if a comment's closer family is
over its per-run allowance and the regen ladder can't escape it, the row is
**dropped** (stays Not_Queued), and if >50% of a batch drops, breaker **B4**
halts the cycle.

Born from the #232/#244 canary triage (2026-08-17): the pipeline is
supply-bound (~8/day), so batches are small (6–8). The allowance
`family_allowance(batch) = max(2, int(batch*0.40))` tightens as the batch
shrinks (recomputed per row against the *projected* final size,
`generation.py:396`) and floors at 2, so small batches hit it hard. Measured
drop rate climbed 0→20→18→25→**50%** across 08-13..08-17; 08-17 grazed the B4
threshold (4 of 8 dropped). P59-as-sole-cause is steady at ~1/day; the problem
is the compounding small-batch × tight-allowance × drop loop.

Derek's request: make it work "like an MCP" — **guide the model, don't restrict
it.** Let the model choose the best closer given context, rather than dropping
its output.

## The cost reasoning (this is the crux — do not lose it)

The worry was: won't "let the model choose" loop it and burn billed calls?
**No — the loop bound is `regen_max_cycles` (Config, =2 → 3 attempts), not the
drop.** The drop happens AFTER the cap. Facts:

- A P59 drop today pays for ~3 billed generations (initial + a repair pass that
  *cannot* fix a family issue, see `generation.py:651` — "check_family_budget
  is one of the things repair can't help" — + a full regen) and queues NOTHING.
  It is the most wasteful branch, not the thrifty one.
- Making family advisory is **same-or-cheaper**: a clean-but-repeated-family
  draft passes `hard_ok` on attempt 1 instead of being force-regenerated to
  escape the family; exhausted rows are queued instead of discarded, so the
  spend already made produces usable output.
- **Keep `regen_max_cycles` unchanged as the hard spend cap.** Optionally LOWER
  it for the family case later, since we no longer force-escape a family.

The naive version to AVOID: "regenerate until the model produces a diverse
closer" (unbounded). Advisory must keep the existing bounded ladder and only
change the terminal action (drop → queue) + gate status (hard → report-only).

## Precedent

P71 already did exactly this to the verifier: Stage 4 is ADVISORY — it flags,
it cannot kill a comment. Same move, applied to closers. CLAUDE.md documents
the cost (V1 in the defect register): once nothing downstream re-checks, you
bet the model self-regulates. P59 exists *because* the model measurably did NOT
self-diversify historically (P57 monoculture, family 3) — but that was an older
model; Opus 4.8 may self-regulate far better. That is the thing to MEASURE, not
assume. NOTE the tension: P100/#243 (just merged) fights the family-3 / "quietly
reverted" monoculture at the rubric level — do not silently undo it.

## Design (report-only first)

1. **Keep the guide-and-retry.** On a family repeat, the model still gets the
   corrective note ("family N already used Nx — use a different closing move")
   and regenerates within the existing bounded ladder. This is the "guiding".
2. **Queue, don't drop.** When the ladder exhausts on a family-ONLY failure,
   accept/queue the last hard-clean draft instead of returning None. A failure
   that is ALSO a real hard failure (banned vocab, length, mirror, etc.) still
   drops as today — only the P59 family reason loses its drop power.
3. **Disconnect B4 from family drops.** Family concentration must not halt a
   cycle.
4. **Report-only telemetry.** Keep computing `check_closer_families` /
   `check_family_budget` and LOG what it *would* have dropped (the pipeline
   already emits `P59 closers:` and `UNPREVENTED: ...` lines — extend, don't
   remove). No gating.
5. **`regen_max_cycles` unchanged** = the spend cap stays put.

### Exact code touch-points (verify line numbers when you start)

- `src/generation.py:396` — allowance recompute (leave the computation; it
  becomes advisory input).
- `src/generation.py` ladder ~740–780 — `budget = check_family_budget(...)` is
  currently ANDed into `hard_ok` (line ~765). Remove `budget.ok` (and the
  value-prop/thesis family-adjacent gates ONLY if in scope — decide explicitly)
  from `hard_ok` so a family repeat no longer blocks acceptance; keep computing
  `budget` for the report and for the ONE corrective nudge.
- `src/generation.py` drop path ~402–415 — a None return caused by family-only
  exhaustion must instead queue the fallback draft. Preserve real-hard-failure
  drops.
- `src/mechanical_checks.py:556 check_closer_families`, `:603 family_allowance`,
  `:618 check_family_budget` — keep as pure functions for the report; do not
  delete (tests + telemetry depend on them). The change is at the CALL SITE
  (what generation.py does with the result), not the checks themselves.
- B4 wiring — find where drop-rate >50% trips B4 and exclude family-only drops
  from that count (or, simplest: since family no longer drops, the drop count
  naturally falls — verify B4 no longer sees family drops).

### Model-facing surface parity (rubric-patcher's core discipline)

`src/surface_preflight.check_surfaces()` checks parity across the four surfaces.
Closer-family rules live in the comment rubric (3e) and are referenced in
`prompts/generation_system.md` / `prompts/repair_system.md`. If the RULE's
status changes from "hard" to "preferred/guidance", the prose on the surfaces
that state it may need to say "vary your closer — strongly preferred" rather
than implying a hard cap. **Run `check_surfaces()` and follow what it says;**
do not add a fifth surface. `CLOSER_FAMILY_MAX_SHARE` (0.40) and the min
allowance (2) are CODE constants (mechanical_checks), verified absent from the
Config tab — editing them is real, not inert.

## Tests (mutation-verified, per CLAUDE.md)

- Family-only over-allowance draft is now QUEUED, not dropped (drive
  `generate_comments` over the mocked `complete_json` seam; assert the row
  reaches the queue). Mutation: re-add `budget.ok` to `hard_ok` → this fails.
- A draft that fails a REAL hard check (banned vocab/length) STILL drops even
  if its family is fine — proves we only removed the family drop power.
- B4 does not trip on a batch whose only drops would have been family — assert
  no halt on a fixture that previously tripped.
- Billed-call count does not increase: a clean-but-repeated-family draft is
  accepted on attempt 1 (assert `complete_json` called once for that row, not 3).
- Report-only telemetry still fires (`P59 closers:` / would-have-dropped line
  present) with a family concentration, without gating.
- Raise the `run_suites.py` tests_logic floor by the number of checks added.

## Measurement plan (the report-only week)

After merge, each daily cycle logs realized closer-family shares (already in
Run_Log Notes `P59 closers:`). After ~7 cycles:
- If max family share stays <~40% unaided → the gate was redundant; a follow-up
  removes `check_family_budget` from the ladder entirely.
- If shares spike (monoculture returns) → the model still needs the rail;
  reinstate as a gate, or keep advisory + tighten the rubric prose. Either way
  you have a number, not a guess.

Reconcile with the P100/#243 monoculture work before concluding.

## Escalation / ownership

Rubric-patcher job (mechanical-check + generation behavior + possible surface
prose). **Derek-voice taste call** — closer variety is his public closing
style; surface the report-only results to Derek/Brent before removing the gate
for real. Do NOT flip generation_enabled or any Config key as part of this.
