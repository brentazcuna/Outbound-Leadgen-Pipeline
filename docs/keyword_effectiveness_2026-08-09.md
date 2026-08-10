# Keyword effectiveness — the 22 code-67 queries

**Measured 2026-08-09 05:43 UTC**, run
[31296918242](https://github.com/brentazcuna/huddleup-pipeline/actions/runs/31296918242).
22 separate Apify runs, one keyword each, `maxPosts=50`, `postedLimit=week`.
Joined against 1,582 keyed Scored Posts rows. Zero keyword runs failed, so every
zero below is a real zero, not an error. Cost ~$4.40.

## Headline

**The `maxPosts` cap of 20 is not costing us anything measurable. Cut the dead
keywords and fix the non-US problem instead.**

Three findings, in order of how much they should change what we do:

1. **Four of the 22 keywords return literally nothing** in a full week.
2. **The cap barely binds.** The busiest keyword supplies ~6.4 posts/day against
   a cap of 20 — roughly 3x headroom. See the correction below.
3. **`Non-US author, no US district scope` is the modal kill reason on 13 of
   the 18 keywords that returned anything.** That is the real yield problem, and
   it is a sourcing-filter problem, not a keyword problem.

## CORRECTION — `neglected` and `missed_qualified_per_day` are overstated

The script computes `neglected = available - 20`, comparing a **7-day** haul
against a **per-run** cap. Production runs daily on a **24h** window, so the cap
applies to each day's slice, not the week's total. The correct comparison is
`available / 7` against 20.

Re-derived that way, **no keyword is capped**:

| Keyword | Posts/week | Posts/day | vs cap 20 |
|---|---|---|---|
| career pathways students | ≥50 | ≥7.1 | 2.8x headroom |
| AI policy schools | 46 | 6.6 | 3.0x headroom |
| #scienceofreading | 45 | 6.4 | 3.1x headroom |
| literacy implementation | 28 | 4.0 | 5x headroom |
| school improvement plan | 28 | 4.0 | 5x headroom |
| phonics instruction | 22 | 3.1 | 6x headroom |
| *(all others)* | ≤18 | ≤2.6 | ≥7x headroom |

So the `missed_qualified/day` column in the run output — topped by
`#scienceofreading` at 1.74 — **is an artifact of the probe window, not a live
loss.** The true figure is at or near zero for every keyword. The report's own
caveat 3 says the per-day figures are "relative headroom, not absolute posts/day
the pipeline would gain"; that caveat was correct and is doing more work than
intended.

**This is the second time in this project that a metric was compared against a
cap measured over a different period.** The pattern to keep: a rate and a cap
have to be normalized to the same window *before* they are subtracted, not
after. Raising `maxPosts` would move nothing.

Residual: this uses the weekly mean. A bursty day could exceed 20 on the top
three keywords. Unmeasured, and worth one check against live `Date_Added` counts
before treating "never binds" as settled.

## Ranking 1 — precision (which keywords produce qualified posts)

`qualified_rate` = eligible ÷ posts joinable to a scored row. `n` is that
denominator; a rate off n=1 is not evidence.

| Keyword | Rate | n | ~Eligible/wk | Verdict |
|---|---|---|---|---|
| MTSS implementation | 1.00 | 5 | 5 | **Keep** — small but perfect |
| dyslexia screening | 1.00 | 1 | 1 | Keep, n=1, no signal |
| chronic absenteeism district | 0.60 | 5 | 3 | **Keep** |
| MTSS literacy | 0.50 | 10 | 5 | **Keep** |
| teacher coaching cycles | 0.50 | 8 | 4 | **Keep** |
| **#scienceofreading** | 0.49 | 41 | **20** | **Keep — the workhorse** |
| phonics instruction | 0.36 | 22 | 8 | **Keep** |
| literacy implementation | 0.33 | 27 | 9 | **Keep** |
| district literacy team | 0.33 | 15 | 5 | **Keep** |
| elementary reading teacher | 0.29 | 14 | 4 | Keep |
| classroom phonics instruction | 0.25 | 8 | 2 | Keep — but 0 sole_source |
| school improvement plan | 0.19 | 26 | 5 | Marginal |
| #structuredliteracy | 0.18 | 17 | 3 | Marginal |
| AI policy schools | 0.07 | 40 | 3 | **Cut or re-word** — 40 scored for 3 |
| career pathways students | 0.02 | 43 | 1 | **Cut** — highest volume, lowest yield |
| instructional coaching implementation | 0.00 | 6 | 0 | **Cut** |
| professional development follow through | 0.00 | 9 | 0 | **Cut** — modal skip is *hiring posts* |
| sustaining implementation schools | 0.00 | 1 | 0 | **Cut** |
| literacy coaching | n/a | 0 | 0 | **CUT — returns nothing** |
| Title I reading intervention | n/a | 0 | 0 | **CUT — returns nothing** |
| literacy coach interventionist | n/a | 0 | 0 | **CUT — returns nothing** |
| district professional learning | n/a | 0 | 0 | **CUT — returns nothing** |

Eligible/wk is derived from the rounded rate × n and is approximate.

**`#scienceofreading` alone produces ~20 of the ~82 eligible posts/week** across
the whole corpus — about a quarter of all supply from one of 22 keywords.

**The four zero-return keywords are the cleanest finding here.** Three are
`TIER2_QUERIES` (`literacy coaching`, `Title I reading intervention`,
`literacy coach interventionist`) and one is a mandate query
(`district professional learning`). They cost an actor run each, every cycle,
and have returned nothing. Note `literacy coaching` returning 0 while
`instructional coaching implementation` and `teacher coaching cycles` return 6
and 8 — the phrase is not too niche, it is dead as written.

## Ranking 2 — headroom

Superseded by the correction above. Every `missed_qualified/day` figure in the
run output should be read as ~0. The ranking's *ordering* still identifies which
keywords have the deepest tails if the window were ever widened, but no action
follows from it at the live 24h window.

## Overlap

- Sum of per-keyword returns: **321**
- Distinct posts: **272**
- **Overlap: 15.3%** — low. The keywords are mostly finding *different* posts,
  which means cutting one genuinely removes its posts rather than shifting them
  to a sibling query.

`sole_source` confirms this per keyword: `career pathways students` is 50/50
sole-source (nothing else finds those posts — they are just bad posts), while
`classroom phonics instruction` is 0/8 sole-source (every post it finds, another
keyword already found — it is pure redundancy).

**Cutting `classroom phonics instruction` costs nothing.** Cutting
`career pathways students` removes 50 posts/week of which ~1 is eligible.

## Total supply, for calibration

272 distinct posts/week ≈ **38.9/day raw**, against ~11/day eligible from
`docs/architecture_review_measurements.md`. The ~30% average qualified rate here
is consistent with that, which is a decent cross-check that this probe and the
funnel measurement are describing the same pipeline.

## `query.search` IS populated — 383/383 rows

The pre-check settled the open question from the architecture review: the actor
**does** emit per-post query attribution, on 100% of rows in the sampled
production dataset. Consequences:

1. **Future runs of this study are free.** Per-keyword yield can be recomputed
   from any cached dataset instead of a $4.40 sweep. This sweep did not need to
   be paid for — it was paid because the field was unverified, and verifying it
   was the first thing it did.
2. **P80's lane-fallback marker will almost never fire.** It fires only when the
   actor omits `query.search`, which is apparently rare. The `Query` column will
   carry real keyword strings.
3. **`docs/PENDING_field_map_query_patch.md` needs updating before the
   rubric-patcher run** — it currently says the fallback is "empirically, most
   of the time". That was a reasonable inference and it is wrong.

## Recommended action (no config change made)

1. **Cut the four zero-return keywords.** 22 → 18. Free, no downside.
2. **Cut `career pathways students`** (43 scored posts for ~1 eligible) and
   **`sustaining implementation schools`**, **`instructional coaching
   implementation`** (0 eligible each).
3. **Re-word rather than cut `AI policy schools`** — 46 posts/week is real
   volume with a real topic behind it; a 0.07 rate says the phrasing is
   attracting the wrong authors, not that the topic is wrong.
4. **Do not raise `maxPosts`.** It is not binding.
5. **The real lever is the non-US filter**, which is upstream of all of this and
   out of scope for a keyword study.

Cutting 7 keywords costs ~5 eligible posts/week (~0.7/day) against ~82/week, and
removes 7 actor runs per cycle plus the Apify cost of ~110 scored-then-discarded
posts/week.

## Pass 2 not run

One keyword saturated at 50: `career pathways students`. Pass 2 would cost
**$1.00**. **Not worth spending** — the correction above means its true ceiling
does not matter; at a 0.02 qualified rate the recommendation is to cut it
regardless of how deep its tail goes.

## Confounds

- `sortBy: date` plus a per-query cap means each keyword's sample is
  recency-truncated (`measure_overlap.py:27-35`).
- LinkedIn search ranking is not stable between runs; re-running would not
  reproduce these sets exactly.
- `qualified_rate` is measured only on posts that already reached the sheet, so
  it is biased toward what the live pipeline already chose to surface.
- A 7-day probe window is not the live 24h window. **Only relative ranking
  transfers** — see the correction.
