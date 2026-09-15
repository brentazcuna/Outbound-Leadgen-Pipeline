# Spec — Stance-critique pass (fix P104 projection + closer monoculture at the root)

**Status:** DRAFT for Brent → Derek gate. Nothing built. 2026-09-15.
**Owner surface:** generation loop (model-facing) → `rubric-patcher`, Derek voice call.
**Tracker:** org control panel issue #1 (post-migration; the old #319 is the source repo).

---

## 1. Problem (measured today, v1.43 live output)

Read the newest 24 posted survivors (Queue 861–884, all rubric v1.43). On
**substantive** posts (~17 of 24) the generator runs one house template:

> affirm ("you named the part most people skip") → "the part I'd add is…" →
> **a projected gap the author never raised** → reflexive "How do you…?" question.

Verified against 4 source posts (Scored Posts H-col):

| Q# | Author's actual point | Gap the closer imported | Verdict |
|---|---|---|---|
| 863 Keegan | one educator turning a score into a Tuesday decision | "no shared place to see how those calls played out across kids / other adults" | projected |
| 876 Arrica | celebrating a within-team PLC visit | "they stay inside that team / spread to the next school" | projected |
| 864 Wright | his own Q3 = "what evidence shows the change is real?" | "no way to tell six months later whether it held" | partial |
| 879 Tiffanie | her rubric IS her observability answer; she raises Some→Most | "depends on someone being in the room / shared read between conversations" | partial |

**Smoking gun:** the imported gap is the *same one every time regardless of
topic* — shared visibility across adults / over time / between the moments =
HuddleUp's own product thesis. The generator isn't finding each post's real
tension; it bolts on a house gap.

Two defects, one cause:
- **P104 projection** — a problem/goal the author didn't raise.
- **Closer monoculture** — the question-closer is the projection vehicle, and
  it is also what P57 (`check_closer_novelty`) keeps dropping for bigram reuse.
  Fix the closer reflex and you relieve both.

## 2. Why rules alone won't fix it (the key finding)

**v1.43 ALREADY states P104.1 and P104.3** (rubric lines ~188/190; governing
rule P114 line ~184). The model reads them and still projects. Adding more
"don't project" text is the exact intervention just shown to fail. A rule is a
lossy compression of taste; obeying "find THIS author's real tension" needs the
judgment the rule was trying to encode.

Confirmed not a model gap: the pipeline generator runs **the same model as an
in-session Claude — `claude-opus-4-8`** (`src/claude_api.py:14`). The
difference is scaffold, not brains:
- in-session reasons from the live Drive KB + ideals; the pipeline gets a
  distilled rulebook + post + author fields, **no KB, no ideals, no examples**
  (`src/generation.py:440`);
- worked examples are withheld **by design** (P61 — they get copied verbatim);
- the house template is an *evolved solution to the pipeline's own gates*
  (F-scores + P57 + advisory verifier) under batch/cap pressure;
- the verifier is **advisory** (P71) — it flags the reuse (see the
  Reviewer_Notes on 864/866/868/869/871/872/875/876/877/879/880/882) but cannot
  kill, so projecting drafts post anyway.

## 3. Proposal — a semantic self-critique pass

Add ONE `claude-opus-4-8` turn after the generator writes a draft, BEFORE the
mechanical/verifier gates. Sibling of the existing `repair_system.md` pass,
except repair is mechanical and this is semantic.

The turn:
1. State the author's actual point/tension from the post, in one line.
2. Check the draft against two failure modes:
   - **P104:** does the closer raise a problem/goal/gap the author did NOT?
   - **Closer reflex:** is it a "How do you…?" question that should be a
     statement / affirmation?
3. If either trips, rewrite once — closer anchored to the author's own words.
   Otherwise pass the draft through unchanged.

**Why this over sharpening the rubric:** it forces the judgment instead of
re-stating the rule. Same model, self-critique (not scoring), P61-safe
(negative check, no positive examples), attacks the root of both defects.

**Why it dodges the dropped judge (#360):** that track died because the judge
couldn't *rank* ideal-vs-draft (delta 0.00). This is not ranking — it is a
generator critiquing its own single draft against a named failure mode, a far
easier task, and it changes the draft rather than scoring it.

## 4. Cost

Supply ~11–30 eligible/day, so ~11–30 extra Opus calls/day, only on drafts that
would otherwise post. Negligible against current spend. B4 is non-fatal now, so
a rewrite-loop cannot halt a cycle.

## 5. Design questions to resolve before building

1. **Surface parity / no fifth surface.** The pass introduces new model-facing
   text. Decide where it lives (own prompt file vs. section of an existing one)
   and how `check_surfaces()` / the preflight covers it, so it can't drift.
   This is a hard requirement, not a nicety (CLAUDE.md "do not add a fifth
   surface").
2. **One rewrite or a bounded loop?** Start with exactly one rewrite (simplest,
   deterministic cost). Revisit only with evidence.
3. **Switch.** Ship default-CLOSED behind a Config flag; flip only after the
   before/after read and Derek's first-batch review.
4. **Interaction with P57/A1.** A less reflexive closer should *raise* survivor
   count (fewer forced-question bigrams). Confirm it doesn't fight
   `saturated_closers()` (#178).

## 6. Measurement plan (before flipping)

- Baseline: last 2 cycles — P57 drop rate, survivor count, and a hand-read of
  the projection rate on a sample (I can label ~15).
- After (flag on, one cycle): same three. Success = projection rate down AND
  survivors flat-or-up (not a throughput regression).
- Read it, don't trust green — mutation-verify any new check.

## 7. Gates (all must clear)

- Model-facing change → **`rubric-patcher`**, not a raw edit.
- **Derek voice call** — he owns his voice; surface the wording, don't settle
  it. Derek reviews the first live batch.
- Default-closed switch; before/after measured; parity check in place.

## 8. Decisions this needs FROM Derek

- Is a semantic rewrite pass an acceptable addition to the pipeline (vs. leaving
  the closer as-is and accepting P57 drops)?
- Exact wording of the two failure-mode checks (his voice).
- Where the ideal closer lands when the reflex is removed — statement,
  affirmation, or a *genuinely* author-anchored question.

## 9. Post-review resolution (PR #181, code-review 2026-09-15)

The two-axis `/code-review` (Standards + Spec) raised three findings; all three
are addressed in the shipped branch:

1. **Parity check overclaimed (both axes, the central finding).** The prompt
   *operationalizes* P104/#366 (spelling out the projection shapes + the P108
   direction and P115 whose-knowledge tests) rather than merely citing it, and
   the check only asserted the `P104/#366` token was present. Fixed:
   `check_stance_critique_surface` now pins **P104/#366, P108 and P115** on both
   sides (a renamed/removed canonical rule fires it), and the docstrings/comments
   state honestly that this is anchor parity — reworded-cue drift is a hand
   obligation, the same residual `repair_system.md` carries. It is not claimed to
   be a pure cite-not-restate surface.
2. **Provenance drift — CLOSED.** On a rewrite, `value_prop` / `vp_anchor` /
   `vp_why_not` are reset to UNKNOWN (`None`/`""`): a closer rewrite may drop the
   VP's language, so a stale label is neither persisted nor fed into
   `recent_value_props` diversity budgeting. Matches `_parse_value_prop`'s "an
   unknown argument cannot be budgeted." `closer_move` is still re-declared.
3. **Attempt-0-only coverage — CLOSED.** The pass now runs on **every fresh
   generation** (`not repairing`), so a full regen can no longer re-introduce a
   projected closer. Repair (a minimal edit that never changes the closer) is
   correctly still skipped. Cost: one extra call per fresh generation (a row that
   regens twice pays twice), bounded by the same `max_cycles` budget.

Fail-open was reviewed as correct. No scope creep found. Tests: +4 over the
initial +8 (floor 2643 → 2655), all mutation-verified.
