# Spec: `closer_anchor` — make the closing move hook THIS post (#319 follow-on)

**Status:** DRAFT — Derek-gated, and **DEMOTED 2026-09-15**. The ideal-vs-draft
reconciliation (`docs/judge_reconciliation_2026-09-15.md`) showed the defect that
actually separates the operators' ideals from the pipeline drafts is **P104 —
projecting a problem or goal the author never raised** (e.g. Kristen: the draft
argued a goal she explicitly disclaimed). `closer_anchor` would NOT catch that:
it anchors to the author's real words and can still project. So this spec is
**one component, not the fix** — the priority lever is P104 stance enforcement,
upstream of the closer. Build `closer_anchor` only AFTER (a) a P104 pass, (b) A1
(#178)/B (#179) have run ~2–3 cycles for a post-A1 baseline, and (c) Derek signs
off. Note also: the judge track this spec leaned on for measurement was DROPPED
(the `quality_judge` did not discriminate ideals from drafts) — there is no
automated quality metric yet, so "measure closer_anchor's effect" currently means
a human read. Implementation goes through the `rubric-patcher` skill.

**Author:** session 2026-09-14. Evidence: Engagement Log rows L-0195…L-0201
(pipeline `Comment_Final` col H vs MCP+KB ideal cols L/N, with the operator's own
steering notes in cols K/M).

---

## 1. Problem

The pipeline's closers have collapsed onto a handful of generic Wh-question stems
("What have you seen…", "Curious what…"), reaching the pipeline's own visibility
thesis regardless of the post (the P102 monoculture). This is ~85–90% of every B4
drop via P57 (`docs/b4_regen_exhaustion_research_2026-09-14.md`).

P57 caps opening-**bigram** reuse — a crude string proxy. It is the wrong slot:
it would flag Derek's *own* ideal ("…what have you seen separate schools…") while
missing a differently-worded-but-equally-generic closer. Loosening P57 (option C)
just lets more generic questions through; it does not make closers *found*.

## 2. What the ideal comments do that the pipeline does not

Read the MCP+KB ideals against the pipeline output for the same posts:

| Post | Pipeline closer (col H) | MCP+KB ideal closer (col L/N) |
|---|---|---|
| Kristen | projects a goal she disclaims ("can't be in every building") | "As you talk with PA districts, are you **hearing** much about…" (her word) |
| Stephanie | "the usual fix is X… nobody notices…" (know-it-all statement) | "In your work, what have you seen separate schools that **build** CTE from those that **adopt the language**" (her distinction) |
| Pflugerville | "I'd wonder whether the harder work this year is…" (projected next-problem) | "…what would it look like for what **Timmerman or Westview** figured out to…" (his named campuses, his "keep going") |
| Dawn | "It's the only part anyone can see moving." (on-thesis statement) | "In your literacy work, do you see that same gap between training teachers and **building teacher efficacy**" (her concept) |

The operator's own saved rule (col K, Dawn row) states the mechanism exactly:

> "if we have a closing question or a point, it should explicitly tie back to the
> author's goal / words, not just be a standard HU question about implementation."

Three observable properties of every ideal closer:
1. It references **the author's own goal, word, or a named specific from THIS
   post** (not the house thesis).
2. It leads with a **post-specific context clause** ("In your work,", "As you
   talk with PA districts,", "As you keep going,") before the question/point.
3. It **keeps the closing move** (question or a pointed statement) — that move is
   Derek's genuine voice, confirmed across the ideals. The defect is *generic*,
   not *question*.

This is already a named concept in the generation prompt — **P108
"CLOSER-ANCHORING (1) — it picks up a real phrase from the post"**
(`prompts/generation_system.md`) and P115 — but those rules are **prose only,
unenforced**. This spec makes the checkable half mechanical.

## 3. The mechanism already exists — `vp_anchor` (#371)

`vp_anchor` forces the generator to quote a verbatim post span the *value
proposition* hooks onto, verified as a normalized substring of the post
(`src/mechanical_checks.py`: `check_vp_anchor`, `vp_anchor_grounded`,
`_normalize_span`, `VP_ANCHOR_MIN_WORDS=4`; `src/generation.py`: `_parse_vp_anchor`,
the `GENERATION_USER_CONTRACT`). It is two-sided, evidence-bound, and it *works*.

`closer_anchor` applies the **same proven pattern to the CLOSER slot** — a
different slot from the argument (`vp_anchor` grounds *what you argue*;
`closer_anchor` grounds *what your closing move hooks*).

## 4. The rule (mirrors `check_vp_anchor` exactly)

New declared field `closer_anchor` (string), parsed like `_parse_vp_anchor`.
`check_closer_anchor(closer_move, closer_anchor, post_text)` is a no-op unless a
closer is declared, and two-sided on `closer_move`:

- **`closer_move` 1–8 (a directed closer — question or pointed move):**
  `closer_anchor` must be a **verbatim span of the post**, ≥ the same
  `VP_ANCHOR_MIN_WORDS` (4) words, normalized-substring verified exactly as
  `vp_anchor_grounded` does — and it should be the **author's own words / stated
  goal** the closer addresses. If the model can only produce a closer hooked to
  the house thesis (no post span), that is the tell → regenerate.

- **`closer_move` 0 (deliberate no-closer / a pointed closing *statement*, e.g.
  Derek's GKB-v1 ideal):** `closer_anchor` must be **non-empty** — state, in the
  model's own words, the post-specific thing the closing statement lands on. Same
  shape as `check_vp_anchor`'s `value_prop == 0` branch (speak the judgment, don't
  leave it blank).

- **`closer_move` None (undeclared):** EXEMPT — the same live-outage exemption
  every declared-field check makes (`_parse_closer_move`): an unknown move cannot
  be anchored, and treating a missing key as a failure would turn one dropped
  JSON field into a whole-batch regen loop.

- **`post_text` None:** trust (offline-harness posture, mirroring `_mirror_honored`
  / `check_vp_anchor`). Production passes `row["Post_Text"]`; a `tests_logic.py`
  source assertion pins the call site, exactly as it does for `vp_anchor`.

**Honest ceiling (state it in the docstring, per house rule):** this verifies the
declared span is really in the post (PRESENCE), not that the closer genuinely uses
it or that the hook is non-generic (RELEVANCE). A model can name a real span and
still write a generic question. `closer_anchor` raises the floor; the residual
"found vs fitted" judgment stays with the #360 quality judge (the mechanical
equivalent of the operator's by-eye v1→v2 selection). This is the identical
honest ceiling `vp_anchor` carries.

**Why this will NOT feed the B4 ratchet the way P57 does:** the failure has a
*satisfiable escape*. Unlike P57 (which demands a novel opening bigram from a
saturated vocabulary and drops when the model can't), `closer_anchor`'s feedback
tells the model to anchor to the author's own words — which every real post
supplies — or to switch to a pointed post-specific statement (`closer_move` 0).
Both are always reachable, so the ladder converges instead of dropping. Same
convergence property that let `vp_anchor` ship hard without a drop spike.

## 5. Enforcement disposition — phased

1. **Phase 1 — REPORT-ONLY** (ship first). `closer_anchor` is parsed, carried,
   and a run-summary line reports the anchor-miss rate per batch (mirroring the
   `family_note` optional segments). It does NOT gate. Purpose: measure the real
   miss rate on the post-A1 batch before adding any drop pressure — the P60/
   semantic-novelty precedent ("measured first, enforced once its hit rate is
   known") and the standing lesson from this whole effort (no new hard gate mid-
   ratchet).
2. **Phase 2 — HARD** (promote only after Phase-1 evidence). Add `anchor.ok` to
   `_generate_one`'s `hard_ok`, same rail as `check_vp_anchor`. Promotion GATE:
   Phase-1 miss rate is low enough that regen cost stays affordable AND Derek has
   read a live batch. A single reviewable constant flips it (the P60
   `SEMANTIC_CHECK_ENFORCING` pattern), so enforcing is one line.

## 6. Interaction with existing guards

- **P108 / P115 (prose):** `closer_anchor` is the enforcement teeth for P108
  "CLOSER-ANCHORING (1)". Reword P108 to reference the mechanical check; do NOT
  add a fourth uncompared copy of the rule (QID-116 drift).
- **P57 (`check_closer_novelty`):** UNCHANGED. `closer_anchor` attacks *generic*;
  P57 attacks *bigram reuse*. As closers become genuinely post-anchored they vary
  naturally, so the P57 ceiling rises on its own — this is the durable fix that
  makes option C (loosening `CLOSER_MAX_REUSE`/census) unnecessary. Re-measure
  P57 drop rate after Phase 2 before touching its constants.
- **`vp_anchor` (#371):** distinct slot; both may fire. OPEN QUESTION (§9):
  should `closer_anchor` be required to differ from the `vp_anchor` span, to force
  the closer to hook something other than the argument? Default: no (avoid over-
  constraint); revisit if closers collapse onto the vp span.
- **Closer families 1–8:** unchanged. `closer_anchor` grounds whichever family
  the model picks; it does not touch the taxonomy.

## 7. Surfaces to touch (four-surface parity + CONTEXT.md)

Per `src/surface_preflight.check_surfaces()` and the four-surface rule:
- `rubrics/comment_rubric_v1_XX.md` — the rule text (version bump; embed reaches
  the generator via `{{RUBRIC}}`).
- `prompts/generation_system.md` — the `closer_anchor` instruction + reword P108.
- `prompts/repair_system.md` — carry `closer_anchor` across a minimal edit (as
  repair already carries `vp_anchor`); a closer-anchor FAILURE routes to full
  regen, not repair (join `draft_needs_new_closer`, exactly as the anchor failure
  does at `src/generation.py`).
- `prompts/verifier_system.md` — leave to the #360 judge unless Derek wants the
  verifier to speak on closer genuineness (that would be a `verifier_version`
  bump; calibration harness is retired, so avoid unless asked).
- `GENERATION_USER_CONTRACT` (`src/generation.py`) — add the `closer_anchor` key,
  described two-sidedly like `vp_anchor`/`vp_why_not`.
- `CONTEXT.md` — add a `closer_anchor` term with a `<!-- binds: verb:target -->`
  line resolving to `check_closer_anchor` (`check_domain_glossary`).
- `src/core.py` `RUBRIC_VERSION` + the cheat-sheet tab / dashboard version lines.

## 8. Tests + mutation plan (mirror the `vp_anchor` block)

Pure `check_closer_anchor`: closer_move 1–8 with a grounded span → ok; with a
span absent from the post → fail; with a <4-word span → fail; closer_move 0 with a
non-empty anchor → ok, blank → fail; closer_move None → ok (exempt); post_text
None → ok (trust). A `_parse_closer_anchor` parser test. A `tests_logic.py`
source assertion that the production call site passes `row["Post_Text"]`. If
Phase 2: the ladder wiring (a closer-anchor failure regenerates and, on
exhaustion, drops; a grounded one is accepted) over the mocked `complete_json`
seam, plus proof `anchor.ok`-for-closer is in `hard_ok`. Mutation-verify every
new check by diff (break the substring check, the min-words, the 0-branch — each
must fail a *named* test). Raise the `run_suites.py` floor by the recounted PASS.

## 9. Open questions for Derek

1. **Lead-in clause:** require the closer to *lead* with a post-specific context
   clause (as every ideal does), or only require the anchor span? (Spec assumes
   anchor-only for Phase 1; the lead-in is a prose nudge, not mechanically
   verifiable.)
2. **Author's-own-words preference:** should the anchor be *preferentially* a
   phrase the author wrote (verifiable), over any post span? The ideals all use
   the author's words; leaning this way sharpens the "tie to their goal" rule.
3. **Distinct-from-vp_anchor span:** §6 open question.
4. **Statement vs question mix:** the ideals run ~5:1 question:statement. Any
   target, or leave `closer_move` free (reported, never gated — the P59 posture)?

## 10. Explicitly NOT in scope

- Loosening P57 constants (option C) — superseded by this if Phase 2 lands.
- Removing the closing question / cutting Wh-closers (original "A2") — WRONG per
  the ideals; the move is Derek's voice.
- Mechanizing the human v1→v2 *taste* selection — that residual stays with the
  #360 judge.
- Loading the full Drive KB into the generator — the principles are already in
  the rubric (P110 follow-energy, P66 extend-don't-replace, P108/P115 anchoring);
  the gap is ENFORCEMENT, which this spec supplies, not KB content.
