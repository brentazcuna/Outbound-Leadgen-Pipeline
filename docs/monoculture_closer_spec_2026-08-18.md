# Spec: the "quietly reverted" monoculture closer — 2026-08-18

**Status:** proposed (five-gated-steps: grill → THIS SPEC → tickets → implement → review).
**Origin:** Derek flagged QID 436 (Paige) as reading like "an asshole." Root cause
turned out broader — a measured **closer monoculture**. Charter memory:
`monoculture-closer-quietly-reverted`. This is outbound-voice calibration
(effort #210), routes through the **rubric-patcher** skill.

## Problem

Measured off `Comment_Review_Queue` 2026-08-18, window = last 37 posts
(QIDs 409–445, sheet rows 410–446):

- **13 of 37 (35%)** close on the near-identical construction: "which [x]
  actually **took/held/shifted** vs. which **quietly reverted/faded/went
  back/slid back**."
- The literal word **"quietly" appears in 18 of 37 (49%)**.
- The broader "did it survive to October, or fade" theme ≈ **19 of 37 (~51%)**.

All 13 are live/public. To anyone scrolling Derek's comment history this is the
**#1 thing that reads as templated/automated.**

### Mechanism (verified against the 37 rows, not assumed)

Two machinery pieces **combine** to manufacture the cluster:

1. **VP1's description seeds the phrase verbatim.** `prompts/generation_system.md:18`
   (and `rubrics/comment_rubric_v1_27.md:200`) describe value-proposition #1 as:
   > VP1. **Visible Implementation** (the Missing Middle): … nobody can tell
   > which parts **took and which quietly reverted** — so the next decision is
   > made assuming all of it took.

   QID 420's live closer is that sentence, barely disguised: *"…which teachers
   actually shifted their practice and which quietly reverted… because the next
   decision gets made assuming the whole change took."* This is the **P61
   mechanism** in the flesh — specimen text in a model-facing surface gets
   reproduced (~15× measured historically, vs ~0 for banned text). The VP1 seed
   even carries a banned em-dash, so it violates rule 5 as well.

2. **Closer family 3 is the structural slot.** 15 of 37 (41%) declared
   `Closer_Move = 3` ("Land a sharper diagnosis… NO question",
   `generation_system.md:38`). VP1's "after" *is* "nobody can tell which took vs
   which faded," so **family-3 + VP1 = "end by stating nobody can tell which
   parts took and which quietly reverted."** Nearly every flagged closer is a
   family-3 (a few family-1).

### Why it is not self-correcting

- **v1.26 (Arm B+) did not touch it** — that pass fixed the *opening* voice; this
  is a *closing* move and sailed through. The first v1.26 comment (#442) uses it.
- **The verifier flags it but is advisory-only since P71** — it cannot kill.
- **The existing frame machinery structurally cannot catch it.**
  `check_semantic_novelty` and `cross_comment_sentence_sim`
  (`src/mechanical_checks.py`) compare each output to *prior outputs*. Here every
  comment independently derives the phrase from the shared *prompt* seed (VP1) —
  so it is not "copying a prior closer," it is "all copying the rubric." An
  output-vs-output check cannot see a prompt-driven monoculture. This is the
  single most important finding: **a real defect walked past real machinery, and
  the reason points straight at the fix.**

## What this builds

Two surgical rubric-patcher edits, primary + backstop. No new code path, no new
mechanical gate.

### Lever 1 (PRIMARY) — de-seed VP1

Rewrite VP1's description in the two surfaces that carry it — the rubric
(`comment_rubric_v1_27.md` → v1_28, VP list) and `prompts/generation_system.md`
— so it **names the dynamic without handing over a liftable closing sentence**,
matching the abstraction level the rubric's own rule already demands
("no phrase from a description is meant to be lifted… if one is, it has become a
worked example and P61 applies", `generation_system.md:30`). Remove the em-dash.
This removes the driver; the frame machinery already in place then has something
it *can* catch (model-invented residue) rather than a seed it cannot.

### Lever 2 (BACKSTOP) — name the construction as banned

Add "the *which-took-vs-which-quietly-reverted/faded* binary" as a **named
over-used closing construction** in the rule-5 "NO AI TELLS / construction-level"
family, across the three generation-side surfaces (rubric 3h + `generation_system.md`
+ `prompts/repair_system.md`) — exactly the surface set and treatment P99 used for
rule 5, and a direct sibling of the existing "NO ANTITHESIS AS A MOVE" clause
(`generation_system.md:54`). Negative examples only (P61-safe: a banned
construction cannot become a template). The clause must be explicit that the
**visible-implementation IDEA stays wanted** (it is core positioning, `generation_system.md:11`)
— what is banned is the reused closing FRAME and the "quietly" reversion cadence,
not the value prop.

## Decisions (resolved by self-grill; requester pre-approved the direction)

Brent's standing default this session: "Agree with what you'll be recommending."
Recorded so each can be reviewed at the code-review gate.

1. **Target = the monoculture (templating), not the tone.** Derek's QID-436
   "asshole" read is a *tone* signal on one comment; the measurement is a
   *repetition* defect across the batch. This effort fixes the repetition. The
   tone is surfaced to Derek separately, not folded in.

2. **Primary lever is de-seeding VP1, not a phrase ban.** P61 measures that a
   surface teaching the phrase beats a surface banning it. Banning "quietly
   reverted" while VP1 still hands it over would fight the seed with a
   prohibition and lose. Kill the seed first; the ban is a backstop for residue.

3. **Backstop lives on 3 surfaces (rubric + generation + repair), NOT the
   verifier.** Precedent: P50 (verifier is post-blind), P98/P99 (rule 5 is a
   3-surface rule). Additional reason specific to this defect: "over-used" is a
   *cross-comment* property a single-comment verifier cannot judge. The clause is
   written as a **single-comment named-frame ban** (like antithesis), which *is*
   enforceable at generation time.

4. **No new mechanical gate; measure first.** Validation is a re-census, not a
   code check (see below).

## Rejected / deferred alternatives

- **Flip `SEMANTIC_CHECK_ENFORCING = True`** (promote the report-only closer
  template check to enforcing). *Deferred.* It is calibrated on one 34-comment
  batch on one topic; every false positive costs a regeneration, which is the
  road back to a B4 halt on a live pipeline. Measure the de-seed effect first —
  if de-seeding drops the rate to baseline, no gate is needed. The flip is "one
  reviewable line" (its own comment says so) and stays available.

- **A hard regex gate on "quietly reverted/faded".** *Rejected.* The construction
  is fuzzy (reverted/faded/went back/slid back/stopped), "quietly" has legitimate
  uses, and the code already warns this is "a phrase list wearing a construction
  costume" (`mechanical_checks.py:778`) — the exact anti-pattern P34/P39/P40/P41
  exist to replace. False positives on a live account are not worth it for a
  monoculture the seed removal should largely dissolve.

- **Cap VP1's selection share** (a value-prop cap like the closer-family cap).
  *Flagged for Derek, out of scope.* VP1 dominance (~51%) may be genuine supply —
  the eligible posts are overwhelmingly "we ran PD / training" posts, for which
  "does it stick?" is honestly the most-fitting angle. Capping could force
  worse-fitting value props onto posts. The rubric already tries to suppress VP1
  selection in prose (`generation_system.md:16,32`); whether that is enough is a
  separate, measured question and a Derek call.

- **De-seed VP2–VP12 too** (all twelve carry full-sentence specimens with
  em-dashes). *Flagged, out of scope.* Only VP1 is *measured* as leaking. Fixing
  all twelve without measurement is exactly the un-gated over-reach these steps
  exist to prevent. Follow-on if a second VP monoculture appears.

- **Edit `prompts/generation_system_armB.md`.** *Skip.* It is a dead archive — no
  `src/` code path loads it (grep-verified), and it is not one of the four
  parity-checked surfaces. Left untouched.

## Validation

1. **Surface parity** — `src/surface_preflight.check_surfaces()` stays green;
   VP1's de-seeded text must be identical across the surfaces that carry it, and
   the new rule-5 clause must satisfy the rule-5 parity check (mirror the P99
   pattern). Mutation-verify any new/changed check by diffing the file, not by
   trusting a green counter (CLAUDE.md).
2. **Suites** — this is a guidance + de-seed patch that adds **no new
   mechanical check**, so no test is added, floors stay put (1987/96/25), and
   there is nothing to mutation-verify. IF a later revision adds a code check,
   that check gets mutation-verified and the floor raised then — not here.
3. **Effect measurement (the real gate)** — after the next live generation cycle,
   re-run the closer census / a targeted count of the "quietly + took-vs-faded"
   construction over the fresh batch and compare to this spec's baseline
   (35% construction / 49% "quietly" / 51% theme). Report-only; **Derek eyeballs
   the first post-fix batch for voice**, same human gate as #210 / P98.

## Non-goals

Tone calibration, value-prop selection-share policy, any change to the verifier,
any new mechanical gate, and any edit to VP2–VP12. Each is named above and left
for a separate, measured decision.
