# Ch3 Person Watchlist (#343) — net-new measurement RESULT

Run 2026-08-27 (posts dated 08-25/26 ET). Actor `harvestapi/linkedin-post-search`,
`authorUrls` (123 seed URLs from #259, 13 batches of ≤10 — the actor caps
authorUrls at 10), **`profileScraperMode: "main"`**, `postedLimit: "24h"` (Brent's
call — production-realistic per-cycle window), `sortBy: date`, `maxPosts: 0`.
Scored against the **V2 Profile-Watchlist rubric** in-session (plan-replica; NOT
the metered gate — carries #260's ~16.7% ACTION flip caveat). Cost ≈ **$0.30**.

## Instrument validation (resolves H5)

`main` mode returns the full author enrichment the V2 rubric scores F1 on —
`author.headline`, `author.location.parsed.countryCode`, `author.followerCount`,
`author.experience.companyName/position`, `author.industries`, all populated with
real values. **H5 is answered YES: the profile lane gives valid F1** — #260's
`short`-mode F1 Default-CLOSED artifact does NOT recur. (This alone was a real
open risk; now closed.)

## Yield (24h, 123 authors)

| Bucket | Count |
|---|---|
| Raw records | 42 |
| Reposts of others (excluded — not own voice) | ~14 |
| Own posts by target authors | ~28 |
| Own posts clearing the V2 ICP gate (F1≥30, F2≥22, F3≥10) | **2** |
| Near-miss (F2/F3 just under; generous-F4-type flips) | ~4 |

Most own content is Skip-tier: devotional/motivational (Hobbs, Wade Stanford),
personal announcement/celebration (Amanda Morin, Texier, Terri Pham, Carver
ceremony), or thin/link-only (Darlow, Weiss, Graham "Truly innovative work!").
Consistent with #260's core finding — high raw volume, ~1% clears.

## The two eligible

1. **Brian Graham** — Superintendent, Grand Island Central SD (US). Substantive
   post on UB's National AI Institute for Exceptional Education: AI dyslexia/
   dysgraphia screening tools, a call for district implementation partners.
   F1=45, F2 strong (AI-in-schools implementation + evidence), F3 strong
   (partnership invitation). **Eligible.**
2. **Shawn Joseph** — Superintendent, PGCPS (US). "Excellence by Design": school
   visit, design principles, internal case studies, scaling what works. F1=45,
   F2 strong (school improvement / evidence), F3 strong. **Eligible.**

## Net-new dedup — MEASURED, and it's HIGH (this reverses a preliminary guess)

I first reasoned these two would be keyword-reachable (superintendents on
dyslexia / school-improvement topics the keyword lane targets), so net-new looked
low. **The dedup disproved that.** Pulled the whole live Scored Posts queue
(2,672 rows) and searched `Author_Name` + `Post_URL`:

- **Shawn Joseph: ABSENT. Brian Graham: ABSENT.** Neither eligible author appears
  anywhere in 2,672 keyword-sourced rows. Both eligible post IDs: absent.
- **All seed watchlist authors checked (Lundström, Mosbacker, Hobbs, Nick Angel,
  Wright Sims, Hackl, Carver, Texier, Weiss, Tormala, Rath): ABSENT** — 0 hits
  each (the "Joseph"/"Graham"/"Angel" string hits are unrelated people).
- The keyword queue is dominated by the lane's known ~30% non-US literacy
  population (ABPS SIDHI, Amit Kumar, Aakash Pandey…) — a population **near-
  disjoint** from the ed-leader watchlist.

**Empirically the two feeds barely overlap.** Topic-adjacency did NOT translate to
keyword capture: the narrow live strings (`dyslexia screening`,
`school improvement plan`, `#scienceofreading`…) don't match how these
superintendents actually write, so the keyword lane misses them entirely. This
dedup is **pause-independent** (it's all-time queue history, not a fresh cycle) —
the strongest single piece of evidence here.

**Corrected read: person-feed eligible ≈ net-new eligible.** The gross rate #260
measured (~4.3–6.7 elig/day @885 scale) is therefore ~additive to keyword's
~11/day, not overlapping — i.e. a genuine ~40–60% supplementary lift.

## Honest caveats (do not over-read the daily number)

- n is tiny: 42 posts, ONE day, 2 eligible + ~4 near-miss. #260's month-window
  rate (~4.3–6.7/day @885, weekly-capped) is the stable estimate; treat this run
  as confirming order-of-magnitude + settling the net-new question, not as its own
  rate.
- Scoring is my in-session plan-replica, not the metered gate (~16.7% ACTION flip;
  the near-misses — Mosbacker, Lundström, Weiss, Carver — hinge on generous F2/F4).
- The **dedup itself is robust** (exact author/URL match over the full queue).

## Bottom line for the #343 build gate

The measurement now points **in favour** of the feed adding real supply: eligible
person-feed posts are essentially all net-new (0/2672 keyword overlap), and the
economics (#260) already clear cost. What it does NOT settle is the *magnitude*
per day at the metered gate. **Recommend: a bounded live pilot** — the #262
curated ~20–40 substantive-superintendent allow-list (Joseph, Graham, Lundström,
Nick Angel, Wright Sims, Hackl, + #260 list), `main` mode, continuous 24h cadence,
`Discovery_Source = Profile Watchlist` stamp, scored on the metered V2 gate, over
a ≥2-week / ≥50-row window (the #291 measurement frame) — to convert this
one-day, plan-replica signal into a metered net-new/day number. This is now step
2→5 of the five gated steps.
