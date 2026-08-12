# P61 — we removed the worked closer examples, and tested whether that was right

**For Derek · 2026-07-28 · Status: comment generation PAUSED pending your review**

---

## What you decided, and what we did

You asked on 26 July: *"May we remove the worked examples, keeping only the move
descriptions?"* — and answered yes.

That shipped as **P61 (comment rubric v1.9)**. The eight closer families keep
their descriptions, Derek's weighting, and your own characterisations of each
move. The worked example sentences underneath each one are gone.

Nothing has been generated under the new rubric yet. Generation is paused on
purpose so you see this first.

---

## Why the examples had to go — the measurement

Across the 62 comments generated under the previous version:

| How text was presented in the rubric | How often the model reproduced it |
|---|---|
| As a **good example** | **15 times** |
| As **banned** | **~0 times** |

The banned figure is the striking one. *"Walk into… / Picture… / Imagine…"*
appeared **17 times in 45 comments** before we banned it, and **zero times in the
62 comments after**. Text the rubric praises gets copied. Text the rubric
prohibits does not.

Three separate collapses trace to that one mechanism — the corpus piling onto the
rubric's own PASS anchors (P57), then onto the family-3 example (P59), then onto
the family-7 and family-6 examples (P60). **Each fix moved the collapse instead
of stopping it, because each one handed the model fresh text to copy.**

We also had to abandon the main argument for keeping examples. P60 predicted that
giving *every* family an example would make the unused families reachable.
Measured: families 2, 4 and 8 were used **zero times with examples**, exactly as
they had been without them. It simply was not true.

---

## We then tested the change instead of assuming it

Your decision removes copying. The open question was whether it makes the
comments **flat** — the risk P60 was reaching for when it added examples
everywhere.

So we ran the same 20 real posts twice: once through the old rubric (with
examples), once through the new one (without). Same posts, same model, same
settings. The only difference was the rubric.

### Copying — eliminated

| | With examples | Without |
|---|---|---|
| Closest match to a rubric example | **0.97** (near-verbatim) | 0.47 |
| Comments closely reusing an example | **4 of 20** | **0** |

One comment in the old arm reproduced a rubric example almost word for word.
That is the problem, caught live rather than argued about.

### Variety — improved

| | With examples | Without |
|---|---|---|
| Share on the single most-used family | **80%** (16 of 20) | **45%** |

Sixteen of twenty comments used the same closing move when the examples were
present. That is the monoculture we have been chasing through four consecutive
patches since 21 July, reproduced on demand. Without the examples it drops to 45%
and spreads across four moves.

### The thing that could have proved us wrong — it didn't

The real risk was that with no examples to copy, the model would **invent its own
template** and repeat that instead. We measured how similar the comments were to
*each other*:

| | With examples | Without |
|---|---|---|
| Most similar pair | 0.68 | **0.54** |
| Pairs flagged as too similar | **1** | **0** |

The new version is not more repetitive. The failure we were watching for did not
happen.

---

## The honest cost

Comments written without the examples failed our automatic sentence checks more
often — **10 of 20, against 6 of 20**.

That sounds like a point against the change until you look at *which* checks
failed:

- **Without examples:** all 10 were sentence-length rules (a sentence over 30
  words, or no short sentence for rhythm). Our repair step is built for exactly
  these — it edits the sentence rather than rewriting the comment.
- **With examples:** 4 were sentence-length, and **2 were pitch-guard breaches** —
  comments drifting into "we/our" company framing.

A long sentence is a formatting fix. A pitch-guard breach is the one line we said
is absolute. **We would rather have ten of the first than two of the second.**

---

## What we need from you

**Twenty side-by-side pairs are waiting in the `Stem_Ablation` tab.** Same post,
both versions, one row each.

**The comparison is blind, deliberately.** The columns are labelled `Comment_A`
and `Comment_B`, and which version sits in which column changes from row to row.
If we labelled them "with" and "without" you would know which one you are
supposed to prefer before reading a word.

1. Read `Comment_A` and `Comment_B`.
2. Fill **`Preference (A/B/Tie)`** and **`Reviewer_Notes`**.
3. **Then** read the last column, which reveals which was which.

The numbers above can tell us the comments are more varied and less copied. They
cannot tell us they are **better**. That judgment is yours, and it is the only
thing standing between here and turning generation back on.

---

## Status

| | |
|---|---|
| Comment rubric | **v1.9** (P61) |
| Comment generation | **PAUSED** — nothing generated under v1.9 |
| Posting | **PAUSED** — unchanged, cap 0 |
| Blocking on | your blind review of the 20 pairs |

One thing worth flagging: the quick-reference tab was still showing a target of
*"~20-25% of comments should end with no question."* That number came from the
**first draft** of your 26 July email, not the final list you sent — you replaced
it with "most frequently used" and "weight heavily". We removed it from the rubric
and the prompts when we caught it, but it survived on that tab until today. It is
gone now. There is no percentage target.
