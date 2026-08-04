# Measured baseline for the architecture review

**Measured 2026-08-04, 07:35–08:10 UTC.** Every number here has a date on it,
because this project has now been burned three separate times by a
point-in-time read written down as a permanent fact (see CLAUDE.md). **Re-measure
before quoting any of this a week from now.**

Companion to `docs/apify_capability_map.md` (what the scraper *can* do) and
`docs/unipile_capability_map.md` (what the feedback signal *can* observe). Those
two describe capability. **This one describes what the pipeline actually does**,
end to end, so the review argues from measurements instead of intentions.

## Sources

| Source | What it gave |
|---|---|
| `Run_Log` tab, 35 rows | the per-cycle funnel since 2026-07-19 |
| `measure-replenishment.yml`, run `30889621114` | replenishment, read-only, free |
| `Comment_Review_Queue`, all 307 data rows | queue state, counted in code, not by eye |
| Apify run history, 34 runs | cost and item counts |
| `gh run list`, `daily_cycle` + `poster` | scheduling reality |

No billed API call was made for this document. The one $0.01 Apify run belongs
to `apify_capability_map.md`.

---

## 1. The headline: supply is the binding constraint, and it is not close

Everything done on 2026-08-04 — the pacing change, the cron offsets, the cap
raises, the wake-rate investigation — was aimed at **posting capacity**. Posting
capacity is now roughly 25/day.

**Eligible comment supply is ~11/day.**

| | per day |
|---|---|
| Posting capacity after the 2026-08-04 changes | **~25** |
| Eligible posts produced by scoring, steady state | **~11** (median 13, range 5–15) |
| Deficit | **~12–14/day** |

Eligible means `ACTION` in (`Engage`, `Usually Engage`) — confirmed as the
generation gate at `src/generation.py:109`. `Monitor` and `Skip` never generate.

Measured over the seven steady-state lane-A cycles (2026-07-27 excluded as a
backlog skim):

| Date | Engage | Usually Engage | **Eligible** |
|---|---|---|---|
| 07-28 | 2 | 6 | 8 |
| 07-29 | 2 | 13 | 15 |
| 07-30 | 0 | 14 | 14 |
| 07-31 | 1 | 12 | 13 |
| 08-01 | 3 | 11 | 14 |
| 08-02 | 0 | 5 | 5 |
| 08-03 | 0 | 8 | 8 |

**Mean 11.0, median 13.** Against a cap of 25.

**This reframes the whole day's work.** The cap does not bind because spacing
allows 25 — it binds because nothing upstream produces 25. Raising
`daily_post_cap`, fixing wake reliability, tightening `max_spacing_minutes`, and
building an external scheduler are all optimisations of a stage that is already
running ~2× faster than its input. **The architecture review should start here.**

### The buffer, and how long it lasts

**[MEASURED 2026-08-04 ~08:00 UTC]** `Comment_Review_Queue`, 307 data rows,
counted in code:

| Reviewer_Decision | rows |
|---|---|
| Approve | 205 |
| Reject | 46 |
| Void_Diagnostic | 41 |
| Superseded | 15 |

**83 rows are `Approve` with a blank `Posted_Status`** — the postable backlog:

| Date_Added | Queue_IDs | rows |
|---|---|---|
| 2026-07-25 | 181–202 | 20 |
| 2026-07-26 | 203–215 | 12 |
| 2026-08-02 | 257–273 | 17 |
| 2026-08-03 | 274–307 | 34 |

At 25/day the recent 51 rows drain in **about two days**, after which throughput
falls to the ~11/day supply rate. The older 32 may already be unusable — see
section 5.

**CLAUDE.md's "42 Approve, 18 Void_Diagnostic" is not wrong** — re-verified
exactly for the QID window 239–298 it names. It is just a window, and the queue
has grown past it. The whole-queue numbers are above.

---

## 2. The funnel, per cycle

Lane A (code 67, 22 queries), steady state, 2026-07-28 → 2026-08-03:

```
   ~384  scraped          (22 queries x maxPosts 20, 87% of the 440 bound)
   - 41  cross-query dupes
  - 283  cross-run dupes
  ------
    ~63  FRESH            <- replenishment
   -  0  null content     (0 or 2 per cycle; negligible)
  ------
    ~63  scored
    ~11  ELIGIBLE         <- 17.5% of fresh
  ------
     ~4  posted           (08-03 actual, under the OLD 50-140 spacing)
```

**Two conversion rates matter and only one has ever been discussed:**

- **fresh → eligible: ~17.5%.** Never previously measured. This is the number
  that decides whether more scraping helps.
- **scraped → fresh: ~16%.** Dominated by cross-run dupes, which is expected —
  we re-scrape a rolling month every day.

---

## 3. Replenishment: 63/day, and one week cannot tell you why it is falling

`measure_replenishment.py` (run `30889621114`, free, read-only) on lane A:

| Date | scraped | xquery | xrun | **fresh** | fresh% |
|---|---|---|---|---|---|
| 07-27 Mon | 386 | 49 | 0 | *337* | 87% ← first cycle, backlog skim, excluded |
| 07-28 Tue | 383 | 48 | 263 | 72 | 19% |
| 07-29 Wed | 383 | 40 | 273 | 70 | 18% |
| 07-30 Thu | 384 | 40 | 273 | 71 | 18% |
| 07-31 Fri | 385 | 38 | 268 | 79 | 21% |
| 08-01 Sat | 385 | 40 | 282 | 63 | 16% |
| 08-02 Sun | 384 | 41 | 293 | 50 | 13% |
| 08-03 Mon | 383 | 41 | 304 | 38 | 10% |

**Median 70, mean 63.3.** The script reports those and stops there. The trend it
prints — `[72, 70, 71, 79, 63, 50, 38]` — has **two readings that one week of
data cannot separate**, and the difference between them is the difference
between "fine" and "the pipeline is dying":

- **Weekly seasonality.** A scrape on day D sees the previous ~24h of posting.
  Sat/Sun/Mon scrapes see Fri/Sat/Sun posting, and K-12 educators post less at
  weekends. Under this reading the true weekday rate is ~70–79 and last week's
  tail is normal.
- **Backlog depletion.** `xrun_dupes` rose monotonically, 263 → 304, every
  single day. Under this reading the 30-day backlog is still being absorbed and
  fresh is genuinely decaying toward a lower floor.

**A falsifiable prediction settles it.** The 2026-08-05 cycle is a Tuesday and
sees Monday's posting.

- Seasonality → **fresh lands near 70.**
- Depletion → **fresh lands near 30–40.**

Re-run `measure-replenishment.yml` after the 08-05 cycle. It is free. **Do not
let the review conclude anything about scraping volume until this is read.**

---

## 4. The eligibility rate is suppressed by a defect, and the defect is fixable

`ACTION` across the whole queue, all 307 rows:

| ACTION | rows | share |
|---|---|---|
| Usually Engage | 276 | **90%** |
| Engage | 31 | 10% |

In the postable backlog it is starker: **81 `Usually Engage` to 2 `Engage`
(97.6%)**.

That is not a coincidence, and it connects directly to finding B in
`apify_capability_map.md`:

1. `AUTHOR_CURRENT_COMPANY` is blank on **every row ever scraped**, because
   `_dig` bails when `author.experience` turns out to be a list
   (`apify_client.py:340`). **Confirmed 2026-08-04.**
2. The scoring rubric, `HuddleUp_Claude_Scoring_Prompt_v7_patched51.md:42`,
   says a blank `AUTHOR_CURRENT_COMPANY` sets `ICP_Unverified = Yes` and
   **defaults `F1 = 4`** unless the post text names a US district.
3. Patch 30 (`:43`, re-enforced in code at `scoring.py:147`) then **downgrades
   every `Engage` to `Usually Engage`** whenever `ICP_Unverified = Yes`.
4. `generation.py:304` refuses `ICP_Unverified` rows at `Engage` outright.

So a single unreached dict key is feeding a rubric branch that caps the author
factor and forcibly demotes the top tier. **The 90/10 split is what that
pipeline would produce by construction.**

**What this is worth is NOT measured, and must not be guessed.** Plausibly it
raises eligible/day by lifting `Monitor` rows (13–23/day, a real pool) across
the 44/45 boundary and restoring genuine `Engage`s. Equally plausibly most
authors' companies are not ICP once actually read, and the rate barely moves —
in which case the current numbers are *correct* and the supply gap is real and
structural. **Both outcomes are decision-relevant and neither is guessable.**

**Cheapest way to find out, and it costs nothing:** re-score a sample of already-
scraped rows with `AUTHOR_CURRENT_COMPANY` populated from
`author.experience[*].companyName` and compare the ACTION distribution. The
dataset is already on Apify; only the scoring call is billed. Size it before
building anything.

**Note for whoever fixes it:** picking the "current" company is a judgment call
(`experience[0]` vs `endDate.text == "Present"` vs the `author.currentPosition`
field, which exists and was empty on the sampled row). Per CLAUDE.md that choice
gets written down **as a proxy**, with what it approximates and what it misses.

---

## 5. The backlog is not homogeneous, and a third of it is stale

**[MEASURED 2026-08-04]** The 83 postable rows, by what produced them:

| Rubric_Version | rows | | Reviewed_By | rows |
|---|---|---|---|---|
| v1.22 | 34 | | verifier_v7 | 51 |
| v1.21 | 17 | | verifier_v5 | 32 |
| v1.8 | 32 | | | |

Current is **v1.23 / verifier_v8**.

**32 rows — 39% of the backlog — were generated under rubric v1.8 by
verifier_v5, on 2026-07-25/26.** They predate the P59 closer-family reset, the
P60 frame reset, and P61. They are marked `Approve` and, as far as the poster is
concerned, are as postable as this morning's.

They survived the reset sweeps by falling outside the QID windows those sweeps
covered — the P60 sweep hit QIDs 149–208 and marked 26 rows superseded; these
sit at 181–215 and partly escaped.

**Two things the review has to decide, and neither is ours to settle alone:**

- **Are they still good?** Nine rubric versions and three deliberate resets
  happened after them. If P59/P60/P61 mattered, these rows are exactly what
  those patches were meant to stop shipping.
- **Are they even postable?** Derek's eligibility window is 21 days *on the
  post*. These comments target posts scraped on or before 07-26, which under
  `postedLimit: month` could already have been up to 30 days old then. Several
  will hit `Skipped: expired before posting` when the poster reaches them — five
  rows already carry that status. **This is stated as likely, not measured:**
  post age was not read per row.

**If both concerns hold, the real buffer is 51 rows, not 83** — two days at
25/day, not three and a bit.

---

## 6. Posting: what actually happened, and what actually bound it

**[MEASURED 2026-08-04]** Exactly **eight** comments have ever posted:

| Queue_ID | Posted_At (ET) |
|---|---|
| 53, 54, 56 | 2026-07-23 11:29, 14:09, 15:52 |
| 175 | 2026-08-02 17:14 |
| 176, 178, 179, 180 | 2026-08-03 10:09, 12:43, 14:30, 16:11 |

*(CLAUDE.md records these as "~52, ~53, ~55" for launch day; the exact IDs are
53, 54 and 56.)*

08-03 delivered **4 posts** with 34 approved rows available — so supply did not
bind that day. Under the then-current 50–140 min spacing in a 540-min window the
expectation was ~6, and wake drops cost the rest. **That is the last day on
which pacing was the constraint.** From 2026-08-04 the window is 720 min at
20–40 min spacing, so capacity is ~25 and supply becomes binding immediately.

---

## 7. Scheduling: the daily cycle has never once started on time

**[MEASURED 2026-08-04]** `daily_cycle.yml` is `cron: "0 10 * * *"` (06:00 ET).
Eight consecutive scheduled runs:

| Date | Started (UTC) | Finished (ET) | Late by |
|---|---|---|---|
| 07-27 | 13:14 | 09:50 | 3h14m |
| 07-28 | 12:01 | 08:12 | 2h01m |
| 07-29 | 12:05 | 08:16 | 2h05m |
| 07-30 | 11:55 | 08:06 | 1h55m |
| 07-31 | 12:04 | 08:16 | 2h04m |
| 08-01 | 11:22 | 07:32 | 1h22m |
| 08-02 | 11:20 | 07:28 | 1h20m |
| 08-03 | 12:57 | 09:18 | 2h57m |

**Never on time. Five of eight finished after the 08:00 ET posting window
opened.** Same GitHub scheduling problem as the poster wakes, expressed as
latency rather than loss. Currently masked by the backlog; it becomes a morning
starvation the first day the queue runs thin — which, per section 1, is roughly
two days after the backlog drains.

Runtime is 8–21 minutes (36 on 07-27), against a 180-minute timeout and a code
comment predicting 50–75 minutes. The timeout is fine; **the comment is a bad
basis for reasoning about generation capacity** and should not be quoted in the
review.

---

## 8. Unit economics, as far as they are measured

**Scraping: $1.535/cycle**, reconciled to the cent (see the Apify map).

| Per what | Cost |
|---|---|
| per cycle | $1.535 |
| per fresh post (~63) | $0.024 |
| **per eligible post (~11)** | **$0.14** |
| per posted comment, if all eligible posted | $0.14 |
| per posted comment, actual to date (8 posts, ~$14 of scraping since 07-27) | **~$1.75** |

Annualised scraping at the current config: **~$46/month, ~$560/year.**

**Anthropic spend is NOT measured** and is the larger number. `Run_Log` records
no cost column, and `estimate_stage3_5_cost.py` exists but was not run. **The
review cannot do cost/benefit on generation without this**, and it is the single
biggest hole in this document.

Note the shape: scraping cost is fixed per cycle, so **cost per eligible post
falls as the eligible rate rises.** If section 4's defect is suppressing
eligibility, fixing it improves unit economics without spending another cent on
Apify.

---

## 9. What each candidate intervention is actually worth

Ranked by measured evidence, not by appeal.

| Intervention | Effect on the 25/day goal | Evidence |
|---|---|---|
| **Fix `AUTHOR_CURRENT_COMPANY`** (§4) | Unknown, plausibly large. Only lever that raises supply without more spend. | Defect confirmed; magnitude unmeasured |
| **Add scrape lanes** (code 69, code 105) | ~2.3× fresh needed to reach 25 eligible/day. ~+$1.5/day per lane. | fresh→eligible 17.5% measured |
| **Move `daily_cycle` earlier** (§7) | Removes a latent morning starvation. Free. | 8/8 runs late, measured |
| **`maxTotalChargeUsd`** | No throughput effect. Caps blast radius of a config error. Free. | Spec; exercised on the test run |
| Tighten `max_spacing_minutes` 40→36 | Makes the cap bind reliably — **on capacity we do not have.** | Supply is 11/day |
| External `workflow_dispatch` scheduler | ~+2 posts/day at best, on a stage already 2× oversupplied. | Wake rate ~37%, measured |
| Raise `daily_post_cap` above 25 | **Nothing.** | Supply is 11/day |

The bottom three are the ones the pipeline has been spending its attention on.

---

## 10. Still unmeasured — the review's real open list

1. **Anthropic cost per cycle.** §8. Biggest hole.
2. **Is replenishment seasonal or decaying?** §3. Free to settle on 08-05.
3. **What the ICP fix is worth.** §4. Needs one sampled re-score.
4. **Post-age distribution in the backlog.** §5. Decides whether the buffer is
   83 or 51.
5. **`author.experience` population rate** across the 383 rows. One row proved
   the mechanism, not the recovery size.
6. **The 08-02 discrepancy.** `Run_Log` records `Comments_Generated = 0` for
   2026-08-02, but **58 queue rows carry `Date_Added = 2026-08-02`.** Either a
   manual stage-3-5 run wrote rows without a `Run_Log` entry, or `Date_Added`
   does not mean what it appears to. **Resolve before trusting either column as
   a funnel measurement** — one of them is lying, and both are used above.
7. **Whether `Monitor` rows are genuinely near-miss** or structurally different.
   Decides whether §4's fix can convert them.

---

## 11. Corrections this measurement forces

- **CLAUDE.md: "Rows generated before 2026-08-03 carry `Reviewed_By = verifier_v7`"
  is wrong.** 32 of the 83 postable rows carry **`verifier_v5`**, at rubric
  v1.8. Corrected in CLAUDE.md alongside this document.
- **CLAUDE.md's launch-day queue IDs "~52, ~53, ~55" are 53, 54 and 56.**
  The tildes were honest about the uncertainty; the exact values are now known.
- **CLAUDE.md's "42 Approve / 18 Void_Diagnostic" is correct** for QIDs 239–298
  and re-verified. It is a window, not the backlog — the backlog is 83.
- **`apify_client.py:15` ("structurally absent") and `:151` ("no 21-day option
  exists") are both wrong.** See the Apify map, findings A and B.
