# Spec — P112: strip inline per-rule provenance from the generation embed

**Status:** PARKED (Brent, 2026-09-05) — deferred indefinitely, not started.
P111 already captured the safe reclaim (the clean 8 KB); P112's marginal ~3k-token
gain does not justify the per-line rule-preservation risk on a LIVE pipeline, and
the dilution benefit is unproven (P72's own A/B sat inside the n=20 noise floor).
Kept as a record only. Resume ONLY if a future measurement shows the dilution
benefit is real and worth the risk — and then start with P112.0 + a one-section
pilot (§7), never the full 40-line rewrite. Follows P111 (WHY vX behind
MODEL-SKIP, v1.39).
**Author account impact:** class-3 (changes what the model reads → writes).
**Owner gate:** Derek sign-off required before any merge — live pipeline.

---

## 1. Problem (measured this session)

The `MODEL-SKIP` strip (P72) removed the standalone patch-log changelog from the
generation embed. But provenance has re-accreted *inside the rule bodies* of
STEP 2 / STEP 3, where it cannot be reached by a contiguous skip region.

Live embed after P111 = **117,689 chars / ~29k tokens** (rubric) + ~9k tokens
(`generation_system.md`). Measured provenance residue still in that embed:

| Residue | Count in live embed |
|---|---|
| `[P##]` / `#issue` / `QID` citations | 437 |
| explicit calendar dates (`2026-..`) | 48 |
| 10-digit run-IDs (`30693210475`) | 9 |
| provenance verbs (`REVERSES` / `SUPERSEDED` / `RECALIBRATED` / `REMOVED at` / `struck`) | 43 |

Consequence: individual rule lines run **8–10 KB each** because the operative
rule (1–2 sentences) is buried inside its own genealogy. This is the exact
salience-dilution mechanism P62 and P72 were written to fight — an instruction
"stayed buried in the ~400-line rubric embed, where instruction dilution loses
it" (P62). Estimated reclaim: **~10–15 KB / ~3k tokens** if fully worked.

**This is smaller than P111's clean 8 KB and higher-risk. Section 8 states the
cost/benefit honestly; the go decision is Derek's, not assumed here.**

---

## 2. Goal / non-goals

**Goal:** move *archaeological* provenance (version history that does not shape
model behavior) out of the rule bodies and into the already-skipped patch log,
so the model reads the rule, not its changelog. Rule text unchanged.

**Non-goals:**
- NOT deleting provenance — the log is the record; P72 rejected trimming it
  ("deleting history to save tokens trades a permanent loss for a recoverable
  one"). This effort **relocates**, it does not delete.
- NOT touching load-bearing rationale (see §3).
- NOT the `generation_system.md ↔ rubric` duplication (bloat #1) — that is a
  separate salience-vs-tokens judgment for Derek.

---

## 3. The crux — removable provenance vs load-bearing rationale

This is where the effort lives or dies. Distinguishing the two is a **per-line
human judgment**, not a regex (see §4 Option C). The decision rule:

**RELOCATE to patch log (archaeology — does not change how the model writes):**
- run-IDs (`run 30693210475`), specific dates (`2026-08-01`)
- measured stats about past batches (`2 of 6 comments imported…`, `15x across 62`)
- version-history verbs about *this file's* evolution (`REVERSES P41`,
  `SUPERSEDED at P68`, `used to read`, `this line's rationale is void`,
  `REMOVED at P65 on Derek's decision`)
- cross-references naming superseded versions/patches for lineage only

**KEEP inline (rationale that shapes compliance — load-bearing):**
- the rule itself, always
- **negative examples** (P61: a banned construction can't become a template)
- **"stated as a proxy" notes** — what a heuristic approximates and knowingly
  misses (the rubric's own discipline; tells the model where the rule's edge is)
- the **one-sentence reason a rule exists** when that reason changes behavior
  (e.g. "examples become templates" justifies the no-examples rule and is why
  the model complies) — as opposed to *when* it was decided, by whom, on what run
- bare `[P##]` tags — 4 chars, cheap, and the only anchor a future editor has
  to find the story in the log. **Keep the tag, move the narrative.**

The test for a span: *does removing this change what the model writes, or only
what a human historian learns?* Historian-only → relocate.

---

## 4. Design options

### Option A — multiple inline skip regions (extend the stripper)
Teach `_rubric_for_model` to strip N disjoint `MODEL-SKIP` pairs; wrap each
inline provenance snippet in markers in place.
- **Reject.** The current single-region design fails open on *duplicate*
  markers precisely because one region is verifiable end-to-end. N scattered
  regions multiply the "no RULE inside the markers → rule goes invisible"
  hazard from 1 span to ~40, each needing its own anchor check. Inline markers
  in prose are error-prone to place. High rule-swallow risk on a live pipeline,
  for a modest reclaim. **No stripper change is worth this.**

### Option B — relocate narrative to the patch log (RECOMMENDED)
Rule body keeps the rule + bare `[P##]`; the narrative moves into the existing
(already-skipped) patch-log region as/into its `P##` row.
- **No stripper change** — the single-region design is untouched, so P111's
  verified strip keeps working unmodified.
- Respects "one rule, one place" and the canonical-source rule: the story lives
  in the log (where provenance belongs), the rule lives in the STEP.
- Cost: a hand-rewrite of ~40 rule lines. Risk is *rule-preservation per line*,
  but there is **no marker-swallow risk** and no code change.
- The patch log grows — fine, it is skipped from the embed.

### Option C — programmatic provenance stripping (regex at embed time)
Strip `[P\d+ …]`, run-IDs, dates by pattern in `_rubric_for_model`.
- **Reject.** CLAUDE.md is explicit: "a regex over a whole file matches the
  first occurrence anywhere… a bug this repo hit twice on 2026-08-01." Worse,
  some bracketed content is load-bearing rationale (§3) and some is archaeology;
  no pattern separates `[P61: negative examples are safe]` (keep) from
  `[P68: measured 2026-08-01, run …]` (drop). Mechanizing that judgment is the
  fragile thing the repo warns against.

**Recommendation: Option B.** It needs no change to the risky stripper, keeps
the safety property P111 relies on, and confines risk to a reviewable per-line
rewrite.

---

## 5. Verification strategy

The hard question: how do we prove **no rule was lost**? There is no mechanical
"the rule survived" check for free-text rule bodies. Layered defense:

1. **Relocate-don't-delete invariant (new, mechanical).** The effort only MOVES
   text. A check script asserts that every provenance span removed from a rule
   body still appears verbatim somewhere inside the file's `MODEL-SKIP` region.
   Nothing is deleted; provenance is conserved, only its side of the marker
   changes. This bounds the worst case.
2. **Before/after embed diff, reviewed span-by-span.** Run `_rubric_for_model`
   on the branch vs master; the diff must be *removals only*, and each removed
   span must be confirmed archaeology (§3), not rule. This is the primary human
   gate.
3. **`check_surfaces()` stays `[]`.** Catches any drift in the things it checks
   — banned-vocab parity, closer-family names, threshold-in-prose vs constants,
   embed integrity, active-rule-label pin. Green does not prove *every* rule
   survived (it only knows the rules it checks), so it is a floor, not a proof —
   §5.1/§5.2 carry the rest.
4. **Full offline suites + dev_loop suites PASS** (floors: logic 2459, main 109,
   stage3_5 25, dev_loop 226).
5. **Optional A/B (billed).** `test_stem_ablation.py`, stripped-provenance arm
   vs current, ~20 posts/arm, to confirm comment quality does not regress. P72
   ran this. **Spend decision — Derek/Brent** (§8). If skipped, the gate is
   Derek's live-batch read post-merge.

---

## 6. Blast radius & gate

- **Class-3** (changes embed → output), same as P72. No scoring change, no
  ACTION change, no verifier edit (Stage 4 never receives the rubric).
- **Version bump per phase** (audit records stamp `RUBRIC_VERSION`).
- **Not merged until Derek signs off.** No Config flag gates rubric version, so
  merge = live next cycle. Each phase lands on its own branch, gated.

---

## 7. Phasing (do NOT do all 40 lines in one patch)

~40 rule lines across STEP 2/3 is too large for one atomic, safely-reviewable
change. Phase it; each phase is its own patch number, branch, and gate:

- **P112.0 — harness + decision rule.** Build the relocate-don't-delete check
  (§5.1) and the before/after embed-diff tool. Write the §3 decision rule into
  `docs/comment_construction_guide.md` so future patches inherit it. No rule
  bodies touched yet. Class-1.
- **P112.1 — pilot on STEP 3e (closers).** The densest section (~31 KB). Relocate
  its provenance, run §5 verification, measure the token delta, **Derek eyeball
  on a live batch**. If quality holds and the reclaim is real, proceed.
- **P112.2 — roll out to STEP 2 + remaining STEP 3** only if the pilot validates.
- **STOP condition:** if the pilot shows no measurable dilution improvement and
  a real reclaim under ~2k tokens, close the effort — the risk stops being worth
  it. Say so and stop; do not finish for completeness.

---

## 8. Cost/benefit — the honest decision surface

**For:** the salience mechanism (P62/P72) is real and the residue is re-accreting;
denser rule bodies read cleaner to the model; ~3k tokens/call × every generation.

**Against:** the reclaim (~3k tokens) is smaller than P111's 8 KB and the risk is
higher (40 hand-edited *rule-bearing* lines vs one marker move). The embed is
already 68% withheld. A rule accidentally softened or dropped here posts to a
real account with no downstream catch (the verifier is advisory, P71).

**Recommendation:** worth **P112.0 + P112.1 (pilot only)** to *measure* whether
the dilution benefit is real before committing to 40 lines. Treat P112.2 as
conditional on the pilot. This matches P72's own posture — it shipped the strip
mechanism but held the content cut for a measured "second pass."

**Open decisions for Derek/Brent:**
1. Do the pilot at all, or is ~3k tokens not worth the rule-preservation risk?
2. Billed A/B (§5.5), or Derek live-read as the only quality gate?
3. Is any inline provenance something Derek *wants* the model to see (e.g. a
   "why" that he judges shapes voice)? His call per §3's keep-list.

---

## 9. Rejected alternatives (summary)
- Multi-region stripper (Opt A) — rule-swallow risk ×40, live pipeline.
- Regex strip (Opt C) — can't separate rationale from archaeology mechanically.
- Delete provenance — P72 rejected; the log is the record.
- Do all 40 lines in one patch — unreviewable; phased instead (§7).
