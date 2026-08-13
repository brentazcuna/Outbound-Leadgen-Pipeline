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
| `rescore-sample.yml`, run `30907366409` | §4's first re-score, 12-key contract — ~$0.74 |
| `rescore-sample.yml`, run `30925024338` | §4's second re-score, 15-key extended contract — ~$0.74 |
| `rescore-sample.yml`, run `30925956606` | §10 item 4's stability sweep, K=10 — ~$1.50. **The one that bounds the other two.** |

**Three billed API calls stand behind this document**, all on 2026-08-04/05 and
totalling **~$2.98**: two re-scores and the stability sweep that turned out to
be the one that mattered, because it showed both re-scores were inside the
noise. Every other source here is read-only, and each re-score's "before" side
was free because production had already scored those posts. The separate $0.01
Apify run belongs to `apify_capability_map.md`. (This paragraph once read "No
billed API call was made for this document"; that was true until the first gate
ran, and the count has been corrected each time rather than left to rot.)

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

> **STALE ABOVE THE FRESH LINE as of 2026-08-05.** `postedLimit` changed from
> `"month"` to `"24h"` (Brent, asked and confirmed —
> `src/apify_client.py:BASE_INPUT`). The `~384 scraped` and `−283 cross-run
> dupes` lines below describe a rolling-month window that no longer exists:
> cross-run duplicates are most of what a 24h window stops fetching, so both
> numbers should fall sharply and Apify cost (~$0.004/post) falls with them.
>
> **What happens to FRESH is the open question and is NOT predicted here.**
> Fresh is by definition what appeared since the last scrape, so in principle a
> 24h window captures it — but `maxPosts` is 20 per query and nobody has counted
> how many posts the sparse mandate queries actually have in 24 hours. Supply is
> the binding constraint, so this is the number that matters. **Count fresh on
> the first cycle after the change ships and rewrite this block from the
> measurement — do not carry these figures forward.**
>
> Two knock-on effects to expect: the 504-hour age auto-skip becomes nearly
> unreachable, and F5 recency scores rise, because almost everything arriving is
> under a day old. Eligible RATE may move even if eligible COUNT does not.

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

## 4. The ICP defect is real, is smaller than it looks, and cannot close the gap

> **READ THIS FIRST — 2026-08-05. Both gate numbers below are inside the noise
> floor, and the noise floor has now been measured.** The re-score sweep
> (`--stability 10`, run `30925956606`; full result at §10 item 4) found **4 of
> 12 rows flipping ELIGIBLE across ten runs at fixed configuration**, giving
> **sd ≈ 2.25 on a 60-row sample.** So:
>
> | | delta | in sd | |
> |---|---|---|---|
> | gate 1, 12-key contract (`30907366409`) | −1 | 0.44σ | not detectable |
> | gate 2, 15-key contract (`30925024338`) | −4 | 1.78σ | not detectable |
> | difference between the two contracts | −3 | 1.33σ | not detectable |
>
> **The conclusion for shipping does not change, but its justification does.**
> This is not "we measured the ICP fix at roughly zero" — it is **"the effect is
> below what a 60-row sample can resolve (~±4.5 eligible rows)."** A large
> effect *is* excluded, which disfavours the top of the old +1 to +5/day
> projection without excluding the bottom of it. **Ship the fix for correctness
> and defensibility; do not quote either gate delta as a measured effect size.**
>
> **Gate 2 also carried a limitation worth stating:** it sent the three new
> fields (`AUTHOR_LOCATION`, `AUTHOR_CONCURRENT_COMPANIES`, `AUTHOR_DATA_GAPS`)
> against an **unmodified rubric** — the four rubric edits PR3 proposes did not
> exist yet. It measured fields without rules, which is not what PR3 ships, and
> it therefore clears neither of the two rules-dependent patches.
>
> Qualitatively, the 15-key contract moved rows in both directions and the
> reasoning read as competent each time — e.g. Chien Nee `Skip → Monitor`
> (*"District Systemic Improvement Specialist… systems-level district leadership
> role scores F1=20"*) and Megan Kenley `Skip → Monitor` (Patch 48's public-
> charter override firing correctly for the first time). Those are correctness
> wins that the noise floor prevents us from scoring.

> **REVISED AGAIN 2026-08-04, and this time it is not an estimate.** Everything
> below this banner reasoned about what the fix *might* be worth from an
> addressable pool. It has now been **directly measured by re-scoring**, and the
> measurement lands *below* the bottom of the predicted range. The estimate said
> **+1 to +5/day**; the measurement says **no detectable gain** — and the
> 2026-08-05 banner above sharpens that further to *below the resolution of a
> 60-row sample*, which is a weaker claim than "zero". Section 9's row
> and section 10's closed-item are updated to match. The estimate is kept below
> because the review should see that a carefully bounded projection still came
> out on the wrong side of zero.
>
> **Run `30907366409`** (`rescore_sample.py`, the gate for the wiring PR; ~$0.74,
> 5 batches of 12, 0 failures). 60 posts re-scored with `AUTHOR_CURRENT_COMPANY`
> populated from `src/author_profile.py`, diffed against the free production
> baseline those same posts already have in `Scored Posts`. **Single-variable:**
> the prompt carried exactly the 12 keys `_post_block` emits today — the only
> difference from production was the recovered company (and the `"--"` headline
> normalisation).
>
> | stratum | n | eligible before → after |
> |---|---|---|
> | private_school_keyword | 26 | 2 → 2 (**0**) |
> | district_signal | 10 | 4 → 5 (**+1**) |
> | concurrent_roles | 6 | 3 → 1 (**−2**) |
> | non_us / no_experience / random control | 18 | no change |
> | **total** | **60** | **11 → 10 (−1)** |
>
> 17 of 60 rows changed `ACTION`; 43 did not. Mean F1 delta **−0.73**.
> **Engage ↔ Usually Engage moves: 0**, consistent with Patch 30 costing zero
> throughput.
>
> **The sample was deliberately oversampled toward the cases the fix should help
> most** (all 26 private-school rows, 10 of 50 district rows), so **−1 is a
> ceiling on the benefit, not a pessimistic reading.** Stratified counts are not
> population rates.
>
> **Three findings worth more than the headline number:**
>
> 1. **The private-school auto-skip fires 11 times and costs ZERO eligible
>    supply.** It kills rows already sitting at `Monitor`/`Skip`. The stratum
>    that looked most dangerous — the only near-irreversible scoring outcome, and
>    the reason all 26 rows were sampled — is throughput-neutral.
> 2. **The eligibility losses are the consultant gate working correctly.** Given
>    a real company name the model identifies *Core Plus Coaching and Consulting*
>    and *The Science of Reading Formula* as consultants and applies the Patch 43
>    vendor cap — its own words: *"Consultant gate fails on followers (<2,000)
>    and scope."* The fix is not breaking anything; it is letting an existing
>    rule finally see the data it was written for.
> 3. **Per-row `ACTION` is NOT deterministic, and this run measured it by
>    accident.** The raw dataset carries duplicate posts (10.7% of it — see §10
>    item 5, where this is measured and closed), and `rescore_sample.py` does not
>    dedup, so 4 URLs were scored 2–3 times. **2 of those 4 groups scored
>    differently against identical input inside the same job**
>    (`['Usually Engage','Monitor','Monitor']` and `['Monitor','Skip']`), one of
>    them flipping eligible-vs-not. **A ±1 delta is inside the noise floor.**
>    Read the result as *no measurable effect*, not as a small negative — and
>    never treat a small `ACTION` delta from a single scoring pass as signal.
>    (The de-duplicated net delta is also −1, so the headline is unaffected.)
>
> **What this changes:** ship the fix for **correctness and defensibility**, and
> do not let a PR title claim throughput. Adding scrape lanes is the only
> remaining measured supply lever.

> **REVISED 2026-08-04, after measuring `Scored Posts` (1,256 rows).** The first
> version of this section argued the `_dig` defect was suppressing the
> eligibility rate and might be worth a lot. **Two of its steps were wrong.** The
> corrected version is below; the original reasoning is kept underneath it,
> marked, because the review should see which parts survived measurement.

**First, a cross-check that validates everything else in this document.**
`Scored Posts`, restricted to the seven steady-state lane-A days, gives
**77 eligible over 7 days = 11.0/day.** `Run_Log`, an entirely separate
instrument, gave 11.0/day. **Two independent sources agree exactly.** Section 1
is solid.

**What was wrong:**

1. **`ICP_Unverified` is `Yes` on 39.3% of lane-A rows, not on nearly all of
   them** (302 of 768). The rubric's escape at `:42` — a US district named in
   the post text — fires often. The blank company field does not automatically
   set the flag.
2. **Patch 30 does not reduce supply at all.** It downgrades `Engage` to
   `Usually Engage`, and **both are eligible** (`generation.py:109`). The
   downgrade relabels inside the eligible set; it never pushes a row out of it.
   The measured effect is stark and real — `ICP_Unverified = Yes` yields
   **0 `Engage` out of 302 rows, ever** — but it costs zero throughput.

**What survived:** the only route from this defect to lost supply is the
**`F1 = 4` default**, which lowers totals and can drop a row below the
`Usually Engage` floor of 45.

**So here is the addressable pool, measured.** Rows that are `Monitor` **and**
`ICP_Unverified = Yes` **and** `F1 = 4` — the only rows a company-field fix
could possibly promote:

**89 rows over 7 days = 12.7/day**, median total 33, max 45.

| If the fix moves F1 | gap closed | rows converting | **per day** |
|---|---|---|---|
| 4 → 7 | +3 | 6 | **+0.9** |
| 4 → 14 | +10 | 38 | **+5.4** |
| 4 → 20 | +16 | 74 | **+10.6** |

**Against a gap of ~12–14/day.** F1 = 20 is the top district-leadership tier and
is not where most of these authors will land; 4 → 7 (consultant, vendor,
specialist) is the likeliest destination for many. **Realistic upside is
roughly +1 to +5/day. The ICP fix cannot close the gap.**

> **⚠ SUPERSEDED — this paragraph is the estimate, not the answer.** The
> re-scores at the top of this section returned **−1 and −4 on 60 rows, both
> inside a measured noise floor of sd ≈ 2.25** — so the honest statement is
> *below the resolution of this sample*, not "zero", and certainly not the
> +1 to +5/day range projected here. Kept because the reasoning was sound and
> still came out on the wrong side of zero — which is the argument for measuring
> rather than projecting. **Do not quote the +1 to +5/day figure.**

**This flips the recommendation.** Fix it because a silently-blank field feeding
a scoring branch is a correctness defect that will keep producing wrong
decisions — not because it is the throughput answer. It is not.
**The re-score only strengthens this paragraph** — it is the one conclusion in
this section that survived measurement intact.

**One more measurement the review should weigh before adding lanes:** lane A
(code 67) converts **worse** than the code-69 population it replaced —
**16.4% eligible (126/768) against 23.6% (115/488)**. Code 67 buys far more
volume at a lower eligible rate. More lanes of the same shape inherit that rate.

<details>
<summary>Original (pre-measurement) reasoning, kept for the review</summary>

### The eligibility rate is suppressed by a defect, and the defect is fixable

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
2. The scoring rubric, `HuddleUp_Claude_Scoring_Prompt_v7_patched54.md:42`,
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

</details>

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

Current is **v1.24 / verifier_v8** (rubric bumped at P76, 2026-08-08).

**32 rows — 39% of the backlog — were generated under rubric v1.8 by
verifier_v5, on 2026-07-25/26.** They predate the P59 closer-family reset, the
P60 frame reset, and P61. They are marked `Approve` and, as far as the poster is
concerned, are as postable as this morning's.

They survived the reset sweeps by falling outside the QID windows those sweeps
covered — the P60 sweep hit **QIDs 141–174 and marked 34 rows superseded**
(measured 2026-08-14 off the queue; see CLAUDE.md); these sit at 181–215, which
is entirely ABOVE that window.

**This paragraph said "the P60 sweep hit QIDs 149–208 and marked 26 rows … these
sit at 181–215 and partly escaped."** Both numbers were wrong and so was the
mechanism: at the real window nothing "partly escaped" — 181–215 was never in
range at all. The conclusion is unchanged (these rows are postable and 26 of
them shipped on 08-04/05), which is exactly why the error would have survived.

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

**Anthropic spend is NOT measured, and is deliberately out of scope** — Brent,
2026-08-04, asked and confirmed. `Run_Log` has no cost column and
`estimate_stage3_5_cost.py` was not run. Noted here only so nobody later reads
its absence as an oversight.

Note the shape: scraping cost is fixed per cycle, so **cost per eligible post
falls as the eligible rate rises.** If section 4's defect is suppressing
eligibility, fixing it improves unit economics without spending another cent on
Apify.

---

## 9. What each candidate intervention is actually worth

Ranked by measured evidence, not by appeal.

| Intervention | Effect on the 25/day goal | Evidence |
|---|---|---|
| **Add scrape lanes** (code 69, code 105) | **The only lever that can close a 12–14/day gap.** ~2.3× fresh needed. ~+$1.5/day per lane. Note code 69 converted at 23.6% vs code 67's 16.4%. | fresh→eligible measured both eras |
| **Fix `AUTHOR_CURRENT_COMPANY`** (§4) | **Below the measurable floor.** Two re-scores returned −1 and −4 eligible on 60 rows; the measured noise is sd ≈ 2.25 at that sample size, so both are inside it (0.44σ, 1.78σ). A *large* effect is excluded; a small one cannot be resolved. Ship for correctness and defensibility, never for throughput, and do not quote either delta as an effect size. | two re-scores (`30907366409`, `30925024338`) **plus the stability sweep that bounds them** (`30925956606`) |
| **Move `daily_cycle` earlier** (§7) | Removes a latent morning starvation. Free. | 8/8 runs late, measured |
| **`maxTotalChargeUsd`** | No throughput effect. Caps blast radius of a config error. Free. | Spec; exercised on the test run |
| Tighten `max_spacing_minutes` 40→36 | Makes the cap bind reliably — **on capacity we do not have.** | Supply is 11/day |
| External `workflow_dispatch` scheduler | ~+2 posts/day at best, on a stage already 2× oversupplied. | Wake rate ~37%, measured |
| Raise `daily_post_cap` above 25 | **Nothing.** | Supply is 11/day |

The bottom three are the ones the pipeline has been spending its attention on.

---

## 10. Still unmeasured — the review's real open list

**One item genuinely blocks a decision:**

1. **Is replenishment seasonal or decaying?** §3. **Blocks the add-lanes
   decision**, which is now the primary lever. Free to settle after the 08-05
   cycle — re-run `measure-replenishment.yml`.

**Everything else is a refinement, not a blocker:**

2. **Post-age distribution in the backlog.** §5. Decides whether the buffer is
   83 rows or 51. Changes the timeline by ~a day, not the conclusion.
3. **Anthropic cost per cycle.** §8. **Explicitly descoped by Brent, 2026-08-04**
   — not needed for this review.

**Two items the 2026-08-04 measurement created — BOTH now closed, and one of
them closed loudly enough to create a third:**

4. ~~**Scoring is nondeterministic and nobody has sized it.**~~ **MEASURED
   2026-08-05, run `30925956606`** (`--stability 10`, ~$1.50). It is large, and
   it invalidates both gate results in §4.
   - **7 of 12 rows flip `ACTION` across 10 runs at fixed configuration. 4 of
     12 flip `ELIGIBLE`.** Same batch, same order, same prompt, identical input.
   - **The number the funnel rates depend on:** eligible count on that fixed
     12-row batch came back `[3, 5, 5, 3, 5, 4, 4, 6, 3, 5]` — **sd 1.00 on 12
     rows, scaling to sd ≈ 2.25 on 60** (sd grows as √n; the *range* does not
     scale linearly, and an earlier working note that scaled it that way was
     wrong).
   - **Both gates were inside the noise.** Gate 1's −1 is **0.44 sd**; gate 2's
     −4 is **1.78 sd**; the difference between the two contracts is **1.33 sd**.
     None is detectable. **At n=60 this instrument cannot resolve anything
     smaller than about ±4.5 eligible rows.**
   - **The mechanism is a threshold, not confusion about the author.** For
     **6 of the 7** flipping rows, `F1` is *identical in all ten runs* — ICP
     identification is stable. What moves is `Total_Score`, by up to 15 points,
     and it moves rows across the **`Usually Engage` floor of 45**: row 9
     ranged 39–45, row 11 35–45, row 1 39–53. Rows far from 45 never flipped
     (`Skip:10`, `Usually Engage:10`). Tracy Cannella's ten `F1_Reason` strings
     say the same thing ten times in ten different sentences.
   - **What it does NOT say.** "Below resolution" is not "measured at zero." A
     large effect is excluded — it would have moved the sample by more than
     ~4.5 — which disfavours the top of the old +1 to +5/day projection but
     does not exclude the bottom of it.
   - The pre-declared interpretation held: ≥1 eligible flip meant *"the gate's
     delta is confirmed noise and every single-pass funnel rate needs an error
     bar."* The gate's motivating 2-of-4 duplicate observation is **not pooled**
     into any rate above.

5. ~~**The scrape dataset contains duplicate posts** — are they scored and
   billed twice?~~ **CLOSED the same day, and the answer is no.** Measured
   directly against all 383 raw `linkedinUrl` values: **342 distinct URLs, 36
   duplicated, 41 redundant rows (10.7%)**. `normalize_url()` and
   `extract_activity_id()` agree exactly, so it is genuine duplication, not a
   URL-shape artifact.
   - **41 is the same number this document already recorded at §2** as the
     cycle's `xquery` count. Two independent instruments — `Run_Log`'s logged
     `xquery_dupes` and a direct URL analysis of the dataset — agree exactly.
   - **Nothing downstream is affected.** `scoring.dedup()` Layer 1 removes them
     before scoring, so no Anthropic money is spent on them, and
     `measure_replenishment.py:160` already computes
     `fresh = scraped − xquery − xrun`, so **no rate in this document was ever
     inflated by them.** The concern that replenishment might be overcounting
     was unfounded.
   - **The only real cost is the Apify scrape fee** for rows that are then
     thrown away: 41 × ($0.002 Post + $0.002 Main profile) ≈ **$0.16/cycle,
     ~10.7% of the $1.53 Apify spend**, ~$4.90/month. It is inherent to running
     several search queries that can match the same post, not a defect — the
     dedup is working exactly as designed. Recorded as a priced cost, not a bug.
   - **One place it does bite: `rescore_sample.py` does not dedup**, so the gate
     run scored 60 rows covering only **55 distinct posts** — ~$0.06 of the
     $0.74 spent on redundant rows. Harmless to the result (the de-duplicated
     net delta is also −1), and it is what produced item 4's nondeterminism
     evidence for free. A future run should dedup but deliberately retain a few
     repeats as a noise probe.

**One new open item this created:**

6. ~~**The `Usually Engage` floor of 45 sits exactly where the scoring variance
   lives.**~~ **PARKED by Brent, 2026-08-05. Do not re-raise this as an open
   item; it is a decision, not an oversight.**

   The finding stands and is not in doubt: §10 item 4's mechanism means daily
   eligible counts carry a structural wobble of roughly ±2 per 12 scored posts
   that no upstream work removes — a property of a hard threshold cutting
   through a noisy score, not of supply. Softening the boundary (a band, a
   tie-break, or scoring stability as an explicit input) remains a **rubric
   question for Derek**, not a code fix.

   **Why parked rather than pursued:** the wobble is symmetric and costs
   nothing at current volumes — eligible supply (~11/day) already runs at less
   than half of posting capacity (~25/day), so a row that lands on the wrong
   side of 45 on a given day is not displacing a better row; it is leaving
   capacity idle that was going to be idle anyway. The threshold only starts to
   matter if supply ever approaches capacity. **Revisit when it does, and not
   before.**

   **What NOT to do in the meantime:** do not soften, band, or tie-break the 45
   boundary as a throughput fix. It would trade a measured, symmetric wobble
   for an unmeasured change in what gets posted, on Derek's account, to solve a
   problem that is not binding.

### Closed since the first draft

- ~~What the ICP fix is worth~~ — **bounded, not measured: the effect is below
  what a 60-row sample can resolve (~±4.5 eligible rows).** Two re-scores gave
  −1 and −4; the measured noise is sd ≈ 2.25 at n=60, so both sit inside it.
  §4. This closes the item the project notes flagged as "must be measured, do
  not guess in either direction" — the honest answer turned out to be *"a large
  effect is excluded; a small one is unresolvable at this sample size."*
- ~~`author.experience` population rate across the 383 rows~~ — **measured:
  99.0%** recoverable, `about` 88.3%, tenure 94.8%, and `currentPosition` empty
  on **all 383 rows**. See `docs/apify_capability_map.md` and
  `src/author_profile.py`'s docstring.
- ~~Are `Monitor` rows near-miss?~~ — **measured.** Median total 33 against a
  floor of 45; only 12 rows in seven days sat within 1 point. The `Monitor` pool
  is **not** a near-miss population, which is exactly why §4's upside is small.
- ~~The 08-02 discrepancy~~ — **resolved, and neither column was lying.**
  **Five successful manual `run-stage3-5` dispatches ran on 2026-08-02**
  (17:35, 17:42, 17:44, 18:11, 19:20 UTC, plus three failures). That workflow
  calls `generation.run() → verifier.run() → queue_sync.run()` directly and
  **never reaches `run_log.append`, which lives only in the `main.daily` path
  (`src/main.py:251`)**. So the 08-02 cycle row correctly says 0 generated, and
  58 queue rows correctly carry that date.
  - **The architectural finding is bigger than the discrepancy.** `Run_Log` is
    the only instrument this pipeline has for its own funnel, and **one of the
    two write paths bypasses it entirely** — spending Anthropic money and
    writing queue rows with no trace in the log. Every rate in this document is
    derived from `Run_Log` and is therefore an **undercount** whenever manual
    dispatches are used. On 08-02 that hid 58 generated comments and five billed
    runs. **This belongs on the review's agenda as an instrumentation defect.**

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
