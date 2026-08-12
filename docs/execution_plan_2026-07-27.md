# Execution plan — 2026-07-27

Everything outstanding, sequenced. Written 2026-07-27 after the scrape-probe
investigation. Execute in order; each phase is independently shippable.

---

## Where we got to

**Root cause of the 1-eligible-post-per-day funnel: we were filtering LinkedIn
to the wrong industry.** `authorsIndustryId: ["69"]` is *"Education
Administration Programs"* — government bodies coordinating education policy and
funding. Code **67, "Primary and Secondary Education"**, is where US K-12
district staff sit. We had never scraped it.

Arm D (same 11 queries, code 67, one variable changed):

| | code 69 | code 67 |
|---|---|---|
| Distinct posts | — | **156** |
| Novel | 43 of 292 (15%) | **156 of 156 (100%)** |
| US | 26 | **103 (66%)** |
| Predicted eligible | 10.8 | **~37** |

Corrected from the first report: the probe counted 187 rows, but 26 posts
matched multiple queries — **156 distinct**, predicted eligible **37, not 45**.

---

## Phase A — corrections (free, ~30 min, no external spend)

**A1. Fix the Layer 1 dedup bug in `scrape_probe.py`.**
`classify()` dedupes against the spreadsheet but not within the run. Production
does both (`scoring.dedup()` Layer 1 then Layer 2; the `CrossQuery_Dupes` column
logs 28-39/cycle). Dedupe on the same key production uses — `extract_activity_id`
falling back to `normalize_url` — *before* classifying. Every arm is currently
overcounted ~17%.

**A2. Recompute Arms A and B on distinct posts.** Datasets are cached in Apify
(`LYkYrHuLyj248byA2` = A, `AZzY4XBCHhmGf2II2` = B, `Oj4x5z9CcsFOXd4md` = D), so
this costs nothing. Puts all three arms on an honest basis.

**A3. Rebuild Derek's PDF at ~37.** The REVISED PDF currently says ~45.

**A4. Add a regression test** so a future probe cannot silently overcount again.

---

## Phase B — ship the industry code (the actual fix)

**B1.** `src/apify_client.py:113` — `authorsIndustryId: ["67", "69"]`.
Add, do not replace: 69 plausibly carries the F1=14 regional agencies
(ISD/RESA/ESD/IU/BOCES/ESC, Patch 49), and Arm D returned only 2 of those.

**B2. Do NOT raise `maxPosts`.** Measured age distribution of Arm D: median 4.9
days, but post 21+ in each query is progressively older, and past day 21
`Engage_Before` (POST_DATE + 21) kills it outright. The marginal post is worth
less and eventually nothing.

**B3. No B7 change needed.** 11 queries x 20 = 220, under the 400 ceiling
(`src/main.py:57`). This only becomes mandatory if B2 is ever reversed.

**B4. Decide the scoring-cost guard BEFORE merging.** Nothing caps
posts-scored-per-run. The next daily cycle after B1 scores ~150 novel posts
instead of 12 — roughly **12x the Anthropic bill**, on Opus at high effort,
arriving the moment this works. Either accept it explicitly or add a temporary
per-run cap and ramp. **This is the one decision that must precede the merge.**

**B5.** Tests, PR, merge. Suite must stay green (currently 261/261).

**B6.** Watch the first live cycle: `Posts_Scraped`, `CrossRun_Dupes` as a
*fraction*, `Posts_Scored`, and Engage/Usually_Engage in Run_Log columns I/J.

---

## Phase C — validate the number

**C1. Step 2 from the probe plan.** Score ~30 random Arm D posts against the
real rubric and compare to the predicted 37. The proxy was calibrated on
code-69 posts; code 67 is a different population, so the estimate carries
out-of-population risk. Small spend, decisive.

**C2. ICP eyeball sample for Derek.** 10 of the 156 with headline + opening
lines, so he can confirm code 67 actually surfaces HuddleUp's buyers. I read a
taxonomy; he knows the market. **Highest-value check in the whole plan.**

**C3. Steady-state measurement.** The 100% novelty is a one-time skim of a
30-day backlog we had never touched. Daily numbers will be lower once absorbed.
Do not promise Derek a daily figure until ~a week of data exists.

---

## Phase D — topic expansion (new thread, Derek's call)

Derek's point: literacy is one search vertical. Accreditation, strategic
planning and others target the same buyers.

**The constraint:** F2 (topic relevance) and F4 (HU alignment) are **40 of the
80 points** and both are literacy-gated. A pure accreditation post by a
superintendent scores roughly F1 20 + F2 0-7 + F3 7-10 + F4 0-6 + F5 10 ≈ **43
— Monitor, just under the 45 threshold.**

**D1. Hybrid queries** keep the literacy thread that F2's 14-tier explicitly
requires (*"instructional leadership, organizational change, school improvement…
tied explicitly to literacy"*): `strategic planning literacy`,
`accreditation reading achievement`, `curriculum adoption literacy`,
`school improvement plan reading`, `district assessment literacy data`.

**D2. Test with REAL SCORING, not the proxy.** The headline proxy measures F1
only and is structurally blind to F2/F4. The industry test worked because it was
an F1 question; this is not. ~20 posts from one hybrid query, scored live.

**D3. If Derek wants non-literacy verticals *as such*** — engaging district
leaders on accreditation regardless of literacy — that is an **F2/F4 rubric
patch**, i.e. a positioning decision about what HuddleUp sells, not a query
change. Route through `rubric-patcher`, not through the scraper.

---

## Phase E — open items predating this investigation

| # | Item | State |
|---|---|---|
| E1 | **PR #24** — rubric-patcher calibration doc sync + row-14 correction | open, unmerged |
| E2 | **`patch/row-4-flip-rate-harness`** — `--stability` harness, 4 commits | pushed, no PR |
| E3 | **Data Dashboard rebuild** — Derek's structure + duplicates column + two-block split | not started |
| E4 | **Jul 19 vs Jul 25 comment side-by-side** — Derek asked twice | not started |
| E5 | **Sheet hygiene** — hide `Tier2_Test`, format dates sheet-wide (`46218` = Jul 15) | not started |
| E6 | **`Project Dashboard` is stale** — says rubric v1.7 / verifier_v4; actual is v1.8 / verifier_v5, calibrated 18/18 | not started |
| E7 | **P61** — Derek chose "strip the sentence stems, keep the 8 moves" | decided, not built |
| E8 | **Row 462 anomaly** — Readonna Howell, 56 pts, Usually Engage, `Comment_Status = Not_Queued`. An eligible post that never got a comment while a 45-pt row did | unexplained |

E6 matters most of these: it is the tab Derek naturally reads and it currently
misreports the live rubric version. E8 is the only one that might be a live bug
rather than a tidy-up.

*(Sunday meeting dropped 2026-07-27 — Brent's call, not needed.)*

---

## Decisions needed before execution

1. **Scoring cost** (B4) — accept ~12x, or cap and ramp? Blocks the merge.
2. **Does code 67 give the right people?** (C2) — Derek eyeballs 10 posts.
3. **Non-literacy verticals** (D3) — sourcing tweak or positioning change?
4. **Is the 21-day engage window still right?** Set 2026-07-19 with a note it
   "may tighten to 2 weeks." 96% of Arm D clears 21 days; at 14 days more dies.

## Suggested order for the session

A1-A4 (free) → B4 decision → B1-B6 → C2 to Derek → C1 → E6 + E5 (quick wins)
→ E1/E2 merges → D1/D2 → E3/E4 → E7.

## Costs

- Phase A: **$0** (cached datasets)
- Phase B: one production cycle, unchanged Apify (~$0.76/day); **scoring +~12x**
- Phase C1: ~30 scored posts, small
- Phase D2: ~20 scored posts, small
- Apify budget: **$2.47 of $29.00** used this cycle — healthy
