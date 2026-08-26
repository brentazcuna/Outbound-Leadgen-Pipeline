# Thesis-census false-positive audit + alerting decision (#256)

**Measured:** 2026-08-26. **Source census run:** `32735460446` (scheduled,
2026-08-24 13:55 UTC) — POSTED 68/262 = 26%, PENDING 32/159 = 20%, 0
not-evaluable. **Detector:** `src/thesis_detect.thesis_import_spans`. **Parent:**
#250 (P102 thematic closer monoculture). **Posture applied:** #234 (defer the
alerter until the detector's FP rate on real data is known — the #208 cry-wolf
lesson).

## Method

Read 25 of the 100 flagged closers in full comment context, stratified across the
three dominant labels (`quietly-fade`, `took-vs-reverted`, `stay-visible`) plus
the singletons (`spread`, `cross-classroom`, `in-isolation`). Each closer judged
on two questions: (a) did the pattern match a real thesis-cluster term (lexical
precision), and (b) is the closer a genuine *fitted* import vs. an on-thesis
closer *legitimately earned by the post* ("found, not fitted", the #252 rule).

## Finding 1 — lexical precision ~24/25 = 96%

24 of 25 flags land on a genuine visibility / survive / spread-across-classrooms
closer. **One clean lexical false positive:**

| QID | Match | Why it is a false positive |
|---|---|---|
| 179 | `quietly-fade: 'quietly'` | "good intentions **quietly** turn into homework nobody knows how to help with" — the adverb is innocent; the closer is about a parent-engagement skill gap, not the implementation-visibility thesis. |

The only FP source is `quietly-fade` firing on a bare adverbial "quietly" with no
fade/revert/drift verb nearby. It also produces weak-span matches where the
matched word is innocent even though the closer *is* on-thesis (e.g. QID296,
"...the day is **quietly** expected to carry the whole year" — the closer is the
thesis, but "quietly" is not the reason). Every other label matched correctly.

## Finding 2 — precision-on-cluster is NOT defect detection (the important one)

Under the destination-agnostic rule (#252), an on-thesis closer *grown from the
post* is **legal** ("found"). Several flagged closers **are** individually
anchored to their own post:

- QID262 → the 11th grader who wanted to keep reading ("did that spark carry, or
  quietly revert?")
- QID279 → "a plan cannot resign" / the retaught-standard wall
- QID181 → Lexington as a curriculum-label counterexample

Per-comment, those are not rule violations — a per-comment alerter would fire on
legally-earned closers.

But read back-to-back, the flagged set is **one voice**: nearly every closer is
some variant of *"once teachers are back in their own rooms, alone, how does
anyone see whether the practice actually held / stuck / took / stayed visible /
spread across classrooms six months later?"* That aggregate sameness is exactly
the thematic monoculture #250 targets, and **it persists in post-patch v1.31
rows** — e.g. QID508 ("...how does the honest miss **stay visible** enough...
they're the ones people **quietly** stop sharing", v1.31, 2026-08-24) and QID516
("...whether the shared commitment **held** in the daily work, or just held on
paper", v1.31, 2026-08-24).

**The detector reads the aggregate monoculture accurately; it cannot adjudicate a
single comment.** That is the crux of the alerting decision.

## Decision — do NOT wire an alerter; keep report-only, weekly

1. The metric is only meaningful **in aggregate and against a human read.** A
   per-comment or threshold alert fires on individually-legal on-thesis closers →
   cry-wolf, the #208 failure the #234 posture exists to avoid.
2. The rate is **confounded by rubric-version mixing** — the live queue blends
   v1.6 through v1.31 (sampled pre-patch rows: row44 v1.6.2, row154 v1.7, row438
   v1.25; post-patch: rows 509–521 v1.31). A raw threshold is noisy by
   construction.
3. The real gate is Derek's eyeball, which #250 already stipulates ("do not close
   it on a counter going green").

If automation is ever added, it should be a **trend nudge** ("post-patch
fitted-import rate rose vs. a trailing baseline"), computed **only after filtering
the census by `Rubric_Version`** — never a per-comment gate.

### Optional cheap precision fix (deferred)

Require `quietly-fade`'s bare "quietly" to sit adjacent to a fade/revert/drift
verb. Removes the one clean FP (QID179) and the weak-span matches (QID296). Not
worth a `rubric-patcher` cycle while the census stays report-only; revisit only if
the rate gets surfaced more prominently.

## Spillover for #257

The census rate **mixes rubric eras**, so the raw 26%/20% cannot be read as the
retarget's effect. To judge whether v1.30/v1.31 dissolved the monoculture, filter
the census to **post-patch rows only**. The v1.31 08-24 batch still shows the
move → the prompt lever alone has **not** dissolved the monoculture, supporting
the #250 hypothesis that this is inherently a human-judgment gate. This does not
close anything; it is input to Derek's taste call.
