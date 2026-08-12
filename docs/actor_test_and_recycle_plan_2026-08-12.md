# New-actor test + eligible-post recycling — plan v3, 2026-08-12

**Status: EXECUTED AND STOPPED AT S0. Both candidate actors FAIL. Total spend $0.08981 against a $2 ceiling. See §9.**

**v2 revises Part 2 after an architecture review** (report:
`…/scratchpad/architecture-review-20260812.html`, 2026-08-12). The review's top
recommendation contradicted v1's §3b design and v1 was wrong — see **§7**.
Costs and Part 1 are unchanged.

**v2.1 (same day, Brent's question): S1 had no recency window specified.**
Fixed to an explicit 7 days in §2a — unbounded, both actors could have reached
back a year and produced born-expired rows the recycler would discard. Costs
unchanged.

**v2.2 (same day, Brent's question): full input map of all three actors, and
connectivity verified (§6).** The map found that **neither candidate has an
industry filter**, so the trade is a *swap* of `authorsIndustryId` for
`country`, not an upgrade — v2 called it pure upside and was wrong. **New gate
G2b**; see §2a-i. Two cost claims corrected in §2a-ii. Costs unchanged.

**v2.3 (architecture review round 2): G2b had no instrument.** Rewritten to use
the existing `calibrate_icp_proxy.tier_of()` ladder (§2a-iii), new window-matched
comparison **G7** (§2b), and wiring a second source now requires a population
monitor first (§5) — because dropping `authorsIndustryId` would trip **nothing**
at runtime. Full record in **§7e**. Costs unchanged.

**v2.4 — PRE-FLIGHT, and it changes what is runnable. See §8.** S3 and Part 2
**cannot run from a local session** (no `ANTHROPIC_API_KEY`; workflow-only), and
**S2 must wait for today's incumbent cycle** or G5/G7 produce a false positive.
Costs unchanged.
Awaiting Brent's go-ahead per his instruction ("I'll say when to execute this").

Budget ceiling stated by Brent: **$2 hard, $1–2 target.** This plan costs
**~$1.43 if every gate passes** and **~$0.36 if the first gate fails**.

Two requests, deliberately kept separable:

| | Ask | Spend |
|---|---|---|
| **Part 1** | Test `sandhive/linkedin-posts-parser` and `lofomachines/linkedin-post-search-scraper` as supply sources | ~$0.90 Apify + ~$0.50 Anthropic |
| **Part 2** | Recycle already-paid-for posts scoring ≥45 into the live sheet | **$0.00 extra** — it consumes Part 1's output |

Part 2 is not a separate purchase. It is the thing that stops Part 1's spend
from being thrown away, which is exactly how Brent framed it.

---

## 0. Why these two actors are worth $1 at all

`docs/scrape_supply_plan_2026-08-11.md` closed Phase B with a specific,
measured finding: **geography is the binding precision problem, and lane A
cannot reach it.** `Non-US author` is the modal kill reason on **13 of 18**
productive keywords, and lane A runs at **63.5% US**. The incumbent
`harvestapi/linkedin-post-search` has **no geography filter of any kind**.

Phase B tried to solve this by rostering US authors. It worked on geography
(100% US) and failed on recall — ICP individuals post ~0.1–0.8 posts/week, of
which ~0 are literacy-substantive (§3i). The lane closed.

**Both candidate actors expose a `country` field on a keyword search.** That is
the one combination Phase B could never assemble: keyword recall *and*
geography, on the same call. Verified against the live input schemas
2026-08-12:

| | sandhive | lofomachines | incumbent |
|---|---|---|---|
| Keyword search | `query` (indexed English tokens) | `keywords` (array, bulk) | `searchQueries` |
| **Geography** | **`country` (ISO-2)** | **`country` (ISO-2)** | **none** |
| Recency | `postedWithinHours` (max 8760) | `publishedAfter`/`publishedBefore` | `postedLimit` |
| Author-type filter | **`authorType: person\|company`** | none | none |
| Hiring filter | **`isHiring: true\|false`** | none | none |
| Price/result (BRONZE) | **$0.0035** | **$0.0038** | $0.004 |

Two of those extras map directly onto measured kill reasons in this repo:
`authorType: person` against org accounts, and `isHiring: false` against
hiring/recruiting posts — **the modal auto-skip for `professional development
follow through`** (`src/apify_client.py:126-127`). We currently pay to scrape
those, pay to score them, and then discard them.

### The two ways this fails, stated up front

1. **`country` may not mean author country.** sandhive documents it as
   *"LinkedIn country/subdomain code"* — that is plausibly a property of the
   **post**, not the **author**. lofomachines is weaker still: *"the market you
   want to target… Results and language are tuned to this market"* reads like a
   search **locale**, not a filter. Our kill reason is `Non-US **author**`.
   **A locale hint that does not bind on author country is worth nothing to
   us.** This is S1's primary gate.
2. **Author fields may not survive.** `map_record()` needs
   `AUTHOR_NAME / AUTHOR_HEADLINE / AUTHOR_CURRENT_COMPANY / AUTHOR_LOCATION /
   AUTHOR_FOLLOWERS` at the floors in `AUTHOR_FIELD_FLOORS`
   (`src/apify_client.py:750`). F1 is unscoreable without them. This is the
   moved-H3 risk from `scrape_supply_plan §3d`, and it killed a lane once
   already. **Also S1's gate.**

Both actors are **low-usage** (63 and 60 total users) against harvestapi's
production track record. sandhive is a **hosted index** (*"indexed English word
tokens"*), not a live LinkedIn search — so its corpus may be stale or partial
in ways a single probe cannot reveal. Treated as a risk, not a disqualifier.

---

## 1. Design rules this plan inherits

Carried verbatim from `scrape_supply_plan_2026-08-11.md §4`, because each one
is an error this project has already paid for:

1. **Repetition across runs SEPARATED IN TIME, never within-run replicates.**
2. **Every arm carries a CONTROL.** An actor's empty-return and a real negative
   are otherwise indistinguishable.
3. **The scoring flip rate is the error bar — ~16.7% (4 of 12).** Any
   eligible-rate difference smaller than that is not a finding.
4. **Read the artifact, not the aggregate.** Quote post text and
   `F1_Reason`/`F4_Reason`, not just totals.
5. **Do not extrapolate from small n.** This plan answers *whether*, not
   *how much*.
6. **Normalize window before subtracting.** Run everything at a 24h-equivalent
   window to match production, or say loudly that you did not.
7. **Timestamp every measurement.**

Two more, specific to this plan:

8. **A gate that two readings can disagree about decides nothing.**
   `scrape_supply_plan §3g` wrote *"≥80% US K-12 literacy/instruction roles"*
   and got ~90% on one reading and ~16% on the other. Every gate below states
   the exact field and the exact arithmetic.
9. **The control keyword is `#scienceofreading`**, measured stable at 43 on
   the incumbent (`keyword_candidates_measured_2026-08-11.md:117`). It is the
   only cross-actor yardstick we own.

---

## 2. Part 1 — the gated test sequence

Strictly ordered. **Each gate must pass before the next is funded.** Abort at
any failure; the stop-cost column is the real downside.

| # | Step | Question | Spend | Cumulative | Gate |
|---|---|---|---|---|---|
| **S1** | Field + geography probe, **both actors, 4 runs** | Does `country` bind on *author* country, and do author fields survive? | **~$0.36** | $0.36 | see §2a |
| **S2** | Yield + overlap, **winner only** | Does it return production-relevant volume that lane A is missing? | **~$0.57** | $0.93 | see §2b |
| **S3** | Score winner's output through production scoring | What is the eligible rate, and which rows are ≥45? | **~$0.50** | **$1.43** | see §2c |

**Hard abort at $1.60 cumulative** regardless of gate state. If a run bills
more than its estimate, stop and report rather than continuing.

> **Budget protection, confirmed by the architecture review.** S1 and S2 call
> the candidate actors **directly**, not through `scrape_lane()`. That matters
> for cost: `scrape_lane` detects a "missing" query by reading the *incumbent's*
> per-item query echo on the **raw** item (`src/apify_client.py:650, 663`), and
> **an actor that does not echo the query per item would read as every-query-
> empty and trigger a paid full-lane retry.** Neither candidate documents a
> per-item query echo. Calling them directly sidesteps this entirely. **Do not
> route a candidate actor through `scrape_lane` during the test.**

### 2a. S1 — the probe that decides everything. ~$0.36

Four runs, **one variable changed per pair** — the §7a/B2a shape that makes a
zero attributable:

| Arm | Actor | Input | Purpose |
|---|---|---|---|
| A1 | sandhive | `query: "#scienceofreading"`, `limit: 25`, **`postedWithinHours: 168`**, no country | control |
| A2 | sandhive | same **+ `country: "us"`** | test |
| B1 | lofomachines | `keywords: ["#scienceofreading"]`, `maxPostsPerKeyword: 25`, **`publishedAfter: <today − 7d>`**, no country | control |
| B2 | lofomachines | same **+ `country: "us"`** | test |

> **The 7-day window is explicit on purpose, and v2 of this plan omitted it.**
> Left empty, **neither actor has a floor**: sandhive ignores empty fields and
> sorts `newest` over an index reaching back **up to a year**
> (`postedWithinHours` max 8760); lofomachines *"automatically search[es] the
> most recent posts first"* with no lower bound either. Newest-first makes it
> *likely* recent — it does not make it *bounded*.
>
> **7 days, not production's 24h, and the trade is deliberate:**
>
> | | Why not tighter | Why not wider |
> |---|---|---|
> | **24h** | On a low-usage actor a 24h window may return ~2 rows, and then G1/G2 fail for lack of sample rather than for cause — an unattributable zero, which is what rule 2 exists to prevent | — |
> | **7d** | ✓ enough rows to make the gate attributable | ✓ every row keeps **~14 days of runway**, so S1's output stays recyclable |
> | **unbounded** | — | rows can be **born expired** (`Engage_Before = Post_Date + 21`), and §3b would drop them — we would pay to scrape posts the recycler throws away |
>
> **Consequence, stated per rule 6: no rate from S1 may be compared to a lane A
> figure.** Lane A is measured at 24h. S1 answers two window-insensitive
> questions — *does the payload carry author fields* (schema) and *does
> `country` bind on author location* (geography). **S2 is the window-matched
> arm** and the only one whose numbers are comparable.
>
> **Bonus diagnostic, free.** sandhive is a hosted index, not a live search. If
> it cannot fill 25 rows on `#scienceofreading` within 7 days — a keyword
> measured at **43/run** on the incumbent — **its index is stale, and that is
> disqualifying for a daily pipeline** regardless of how G1/G2 read. Record the
> row count per arm, not just the pass/fail.

25 results × 4 = 100 results. sandhive 50 × $0.0035 = $0.175; lofomachines
50 × $0.0038 = $0.19. **Total $0.365** plus negligible start events.

> **lofomachines carries a documented free-plan trap:** *"on the Apify free
> plan a run stops at 10 results in total."* **Confirm the account is on a paid
> plan before running B1/B2**, or those two arms silently return 10 and the
> comparison is invalid. This is free to check and must be checked first.

**Gate — all three conditions, each stated as exact arithmetic:**

| # | Condition | Measured how |
|---|---|---|
| G1 | **Author fields present** | Map every test-arm row through an adapter to `map_record()`'s 17-key shape. All five `AUTHOR_FIELD_FLOORS` keys populate at ≥0.80, `AUTHOR_NAME` at ≥0.90 |
| G2 | **`country` binds on AUTHOR location** | ≥85% of test-arm rows have an author location parsing to US. **Read `AUTHOR_LOCATION` on the author object — not a post-level or URL-level country field.** Baseline to beat: lane A's **63.5%** |
| **G2b** | **The population is still K-12 education** | **Run `calibrate_icp_proxy.tier_of(AUTHOR_HEADLINE)` over every test-arm row and report the full 7-bucket `ORDER` distribution. Screening gate: ICP-positive share (the top four buckets) ≥60%.** Plus an eyeball control on 10 rows — see §2a-iii |
| G3 | **The filter is doing work** | Test arm's US share is meaningfully above its own control arm's. If control ≈ test, `country` is inert and G2 passed by accident of sample |

**G1, G2 and G2b are all hard. G3 is diagnostic** — a control that is already 90%
US means the keyword happens to draw US, not that the filter works; record it
and re-probe on a second occasion rather than declaring victory.

#### 2a-i. THE TRADE IS A SWAP, NOT AN UPGRADE. Added v2.2.

**Neither candidate has an industry filter.** All three schemas re-read live
2026-08-12; `authorsIndustryId` exists only on the incumbent.

**`authorsIndustryId: ["67"]` is the most load-bearing filter in lane A**, and
this repo has already paid for getting it wrong. From
`src/apify_client.py:342-350`: code 69 instead of 67 produced **1 eligible post
on 2026-07-26**, and probe arm D measured **156 of 156** returned posts novel on
code 67 against **43 of 292** on code 69 — *"that single wrong integer"*.

So the honest framing is a **swap**:

| | Incumbent | Candidates |
|---|---|---|
| Author industry (K-12) | **✓ `authorsIndustryId`** | **✗ none** |
| Author geography (US) | ✗ none | **✓ `country`** |

**v2 of this plan treated the country filter as pure upside. It is not.** Losing
the industry code could cost more ICP precision than the country code buys, and
**G2 as written could not detect that** — US share can read 95% while the
population drifts to corporate L&D, higher ed, or edtech vendors. Hence **G2b**.

**What partially compensates, stated as a partial:** the keyword text does some
of the industry filter's work, because our queries are literacy- and
district-specific. **It does not do all of it** — the repo's own measurement is
that keyword-matched supply is *topically* substantive **and** only 63.5% US,
which means the industry code is what keeps it **educator** supply rather than
anyone-posting-about-reading. sandhive's `authorType: person` and
`isHiring: false` help at the margin; neither is an industry filter.

**Consequence for the decision, not just the test:** even a clean pass does not
make a candidate a drop-in replacement for lane A. The realistic shape of a win
is a **second lane alongside the incumbent**, not a swap of it — which is a
`rubric-patcher` decision (§5), and now a better-informed one.

#### 2a-iii. G2b USES AN EXISTING INSTRUMENT, NOT AN EYE. Added v2.3.

**v2.2 wrote G2b as "plausibly US K-12 staff, by eye". That was a gate with no
instrument**, and the architecture review named why: this repo has **no module
representing the target population**, so the plan reached for a human instead of
a measurement. It also fails this plan's own §4 rule 8 — "by eye" and "≥70%"
cannot both be checked.

**`calibrate_icp_proxy.tier_of(headline)` already exists and is already
load-bearing.** It is imported as a library by `scrape_probe.py:80` and
transitively by `keyword_yield.py:58`, and `tests_logic.py:9446-9527` pins its
tiers. It maps a headline into seven buckets:

```
F1~20 district leadership · F1~14 regional agency · F1~4-7 coach/specialist
F1~4 consultant/PD (02.2) · negative (teacher/tutor) · unmatched · blank
```

**It costs nothing, it is deterministic, and it is the same instrument prior
studies in this repo used** — so G2b's number is comparable to them rather than
being a fresh judgment call.

**STATED AS A PROXY, per CLAUDE.md's rule and because this one has already
drifted.** `tier_of` reads the **headline only** — not company, not location —
and `docs/comment_defect_register.md:76` records a shipped bug where a bare
`\bISD\b` matched Texas *independent* school districts at ~47% contamination.
**So the ladder is a screen, not a verdict.** Two consequences:

1. **Report the whole 7-bucket distribution, never just the pass/fail share.**
   A candidate landing mostly in `unmatched` is a different finding from one
   landing in `negative (teacher/tutor)`, and the share hides that.
2. **Read 10 rows by eye as a control** — headline *and* company *and* location.
   Rule 4: read the artifact, not the aggregate. The eye is now the control on
   the instrument, which is the right job for it; in v2.2 it *was* the
   instrument, which was not.

**The decisive comparison happens at S2, not S1.** S1's 60% is a screen against
an absolute number I am partly inventing. **S2 runs `tier_of` over both the
candidate's 24h output and the incumbent's same-day 24h dataset** — same
instrument, same window, and the incumbent dataset is already needed for G5, so
it is free. That comparison is what rule 6 asks for and it is the number a
wiring decision should cite.

> **Window caveat, stated rather than hand-waved:** S1 runs at 7 days and lane A
> at 24h. Tier mix is *probably* far less window-sensitive than volume or
> recency, since it describes who posts rather than when — but that is an
> expectation, not a measurement. **No S1 tier number may be subtracted from a
> lane A figure.** S2's is window-matched and may.

#### 2a-ii. Two corrections to v2's cost claims

Both from the live pricing read, 2026-08-12:

1. **The incumbent's $0.004 is composite**, not a flat post price:
   `Post $0.002` **+** `Main profile $0.002` (we run
   `profileScraperMode: "main"`). The candidates quote a **flat** per-result
   price. **So their price edge exists only if G1 passes** — if their flat rate
   excludes author fields, they are not cheaper, they are unusable. **Price is
   downstream of G1 and must not be cited before it.**
2. **The incumbent bills `$0.001` per 0-result query.** Neither candidate lists
   a 0-result charge. Minor, and it is the retry cost `scrape_lane()`'s
   docstring already cites.

Unchanged: sandhive's cap key is **`limit`**, not `maxPosts` — the
`theoretical_max_records` / B7 trap in §7b, confirmed against the live schema.

**Fail branch, and it is deliberately soft.** A disappointing S1 on **one**
occasion does not close an actor. `scrape_supply_plan §3e` records why: P81 cut
four live keywords on single observations and **two of the four were wrong**,
and the empty-return bug is measured at ~35% pooled on the incumbent. **An
actor is closed only after a second probe separated in time**, or immediately
if G1 fails on populated rows (a missing field is a schema fact, not a sampling
artifact — that one *is* decidable on n=1).

**Winner selection.** If both pass, take the one with the higher US share; on a
tie, sandhive, for `authorType` and `isHiring` — two filters that map onto
measured kill reasons and that the incumbent cannot express. Cheaper per result
too. **Do not run S2 on both.** That doubles spend to answer a question S3
would have to re-answer anyway.

### 2b. S2 — yield and overlap on the winner. ~$0.57

Three **live production keywords** (from `src/apify_client.py`, not invented
ones), 50 results each, `country: "us"`, window set to the 24h equivalent
(`postedWithinHours: 24` / `publishedAfter: <yesterday>`) **to match
production** — rule 6. 150 results ≈ **$0.53–0.57**.

**Gate:**

| # | Condition |
|---|---|
| G4 | **Volume** — ≥60 rows returned across the three keywords. Below that the lane cannot move an ~11/day supply figure regardless of quality |
| G5 | **Not just a duplicate feed** — <70% of returned post URLs overlap the incumbent's same-day dataset. **This is the question that decides whether the actor ADDS supply or merely re-buys it.** A 95% overlap means we would be paying twice for the same posts |
| G6 | **Empty-return rate** — record how many of the three keywords return exactly zero. The incumbent runs ~35% pooled. Report it; do not gate on it at n=3 |
| **G7** | **THE DECISIVE POPULATION COMPARISON.** Run `tier_of` over the candidate's 24h output **and** over the incumbent's same-day 24h dataset. Same instrument, same window, both distributions reported side by side. **This is the number a wiring decision cites** — G2b's absolute 60% is only a screen. Free: the incumbent dataset is already needed for G5 |

G5 needs a same-day incumbent dataset. **The daily cycle already produces one
for free** (cron `0 10 * * *`) — run S2 the same day and read that dataset via
`fetch_items()`, which is a free GET against already-collected data. **Do not
pay for a fresh incumbent run to build a baseline.**

### 2c. S3 — score it, and this is where Part 2 begins. ~$0.50 Anthropic

Score up to **40** of S2's rows through **production's own scoring path** —
`src/scoring.build_system_prompt()` + `score_batch()`, batches of 12, exactly
as `score_roster_sample.py` does. Not a reimplementation.

**Mandatory: a CONTROL rescore** (MEMORY.md standing requirement; the 08-11
lane B instrument had one and v1 of the supply plan dropped it). Re-score a
handful of rows the incumbent already scored and confirm the ACTION matches.
Without it, a difference in eligible rate is unattributable between "better
supply" and "the model flipped".

**Report, per rule 4:** the eligible rate **bounded as n≤40 against a 16.7pp
flip rate**, the `F1_Reason`/`F4_Reason` distribution, and the actual post text
for a sample. **No decision may cite the rate as though it settles anything** —
detecting a real difference against lane A needs ~475/arm.

**S3's output is the input to Part 2.** Every row it scores ≥45 is a post we
have already paid to scrape and already paid to score.

---

## 3. Part 2 — recycling ≥45 rows into the live sheet. $0.00 extra

### 3a. The problem is structural, not an oversight

**Every measurement script in this repo is forbidden from writing to the
sheet, and the ban is enforced by a static test.** `rescore_sample.py` and
`score_roster_sample.py` both carry it in their docstrings, and
`tests_logic.py` **statically scans their source** for any `sheets` import or
`update_values` / `append_rows` / `batch_update_values` / `ensure_tab` /
`ensure_columns` call.

That ban is correct and must not be weakened. It is why a measurement run can
never corrupt production state. **But it is also exactly why Brent's money is
being wasted:** a script scores 40 real posts with real billed calls, finds the
eligible ones, prints them, and exits. Nothing downstream ever sees them.

**So the recycle path is a NEW module, not a patch to either script.**
Weakening the static ban to let a measurement script write would trade a
load-bearing safety property for a convenience, and the next session would
inherit a measurement tool that can mutate the live pipeline.

### 3b. What the module does — REVISED IN v2. Read §7 first.

**v1 of this section listed six rules the recycler would re-implement. That was
the wrong design and it is withdrawn.** The architecture review found that
those rules are not in the write path at all — they are *sequencing* inside
`scoring.run()`'s body (`src/scoring.py:723-770`), and `write_rows` itself
(`:695`) enforces only a header check and the gist guard. **A second caller
re-implementing them is precisely the bypass surface**, and the static write
ban does not even list `write_rows` among its forbidden symbols
(`tests_logic.py:8261`).

**So the work is one step earlier: deepen the intake, then write a thin
caller.**

**Step 1 — give Scored Posts one intake interface.** Absorb the three
protections that today live in `run()`'s body behind a single `intake()`
function in `src/scoring.py`, and make `write_rows` private to it:

| Protection | Lives today | Moves behind |
|---|---|---|
| Dual-key dedup (URL *and* activity id) | `scoring.dedup` `:75`, called at `:724` | `intake()` |
| Author weekly cap (`AUTHOR_ELIGIBLE_POSTS_PER_WEEK = 1`) | `apply_weekly_cap` `:438`, called at `:768` | `intake()` |
| `Engage_Before` / runway | `compute_times` `:416` via `assemble_row` | `intake()` |

`scoring.run` becomes a caller of `intake()` and its behaviour must not change
— this is a pure deepening, verified by the existing suite plus a mutation
check per the repo's verification rules.

**Step 2 — `recycle_scored.py` becomes thin.** It then only:

1. Takes an **Apify dataset id**, maps through `map_record()` (or the S1
   adapter), scores through production's path or reuses S3's scores.
2. Filters to `Total_Score >= 45` **and** `action_tier.is_eligible(ACTION)`.
   Both, not either — the repo records **eleven rows with `Total >= 45`
   labelled Monitor or Skip** (`src/scoring.py:324`). Score and tier are not
   the same test.
3. Calls `intake()`. **Dedup, author cap and runway come for free and cannot
   be forgotten** — that is the whole point of step 1.
4. Writes **only** to Scored Posts. No queue row, no `Approve`. The pipeline's
   own stages do their own jobs.
5. **Dry-run by default**, writing only on `RECYCLE_CONFIRM=yes`, mirroring
   `RESCORE_CONFIRM` / `ROSTER_CONFIRM`. Dry run prints each row with its
   dedup verdict and drop reason.

**The born-expired problem is now intake's, not the recycler's.** A recycled
post from an old dataset can arrive with its 21-day runway already spent;
today nothing catches that until `generation._plan_expiry_writes`
(`src/generation.py:721`) — *after* a comment has been generated for it. The
504-hour auto-skip **has no code path at all**; it exists only as rubric prose
(`rubrics/…v7_patched55.md:67`). Intake should drop anything with under ~3 days
of runway and report the count. **Any change to the rubric-side rule routes
through `rubric-patcher`; the intake-side runway check does not.**

### 3c. Checks that must happen before the first write

- **B7 / `theoretical_max_records()`** (`apify_client.py:441`) — lane B's build
  landmine. Confirm an out-of-band row append does not trip it. Flagged in the
  supply plan as *"must be checked, not assumed."*
- **The 27-column Scored Posts schema** (`core.py:179`) — write through
  `SCORED_POSTS_COLUMNS`, never by position.
- **Run `sheet-maintenance.yml mode=report` first** to confirm live state, and
  read the Config tab directly for anything outside the five BLOCKED keys.

### 3d. The consequence to be explicit about

Rows written to Scored Posts as eligible **will** be generated into comments
and **will** post, on the live pipeline, to whichever account
`unipile_account_id` names. Measured 2026-08-06 and unchanged: that is
**Brent's testing account**, not Derek's.

**Assumption I am proceeding under:** that is what "put them in the live sheet"
means, and it is fine because the account is the testing account. **If
`unipile_account_id` moves to Derek before this runs, this step must be
re-decided in the same breath** — CLAUDE.md names that cell as the
highest-consequence cell in the sheet.

The dry-run default is the safety valve: nothing writes until Brent sees the
exact list.

### 3e. Backfilling older datasets — possible, deliberately NOT in scope

Once `recycle_scored.py` exists, it takes any dataset id, so the historical
measurement datasets (B1's `beXR1GxAeISUYBiig`, B2b's runs, the P84 sweep's
`1dR4z3kIwpQYnXgf4`, the daily cycles' datasets) become candidates. Reading
them is **free**.

**Not funded here, for two reasons.** Scoring them costs real Anthropic money
per dataset, and most of those posts are from 2026-08-10 or earlier — **at
Post_Date + 21 they are inside the last few days of runway or already past it**
(§3b step 5 would drop them). Worth one cheap check *after* the module exists
and has been used once on fresh data. **Check Apify dataset retention before
assuming any of it is still there.**

---

## 4. Total cost, and what stops it running away

| Stage | Apify | Anthropic | Cumulative | Stop-cost if it fails here |
|---|---|---|---|---|
| S1 | $0.365 | — | $0.37 | **$0.37** |
| S2 | $0.57 | — | $0.94 | $0.94 |
| S3 | — | ~$0.50 | **$1.43** | $1.43 |
| Part 2 | $0.00 | $0.00 | **$1.43** | — |

**Hard abort at $1.60.** Under Brent's $2 ceiling with ~$0.57 of headroom, and
under his $1–2 target.

**Read `usageTotalUsd` off every Apify run and record it.** The 08-11 keyword
study did exactly this (26/26 runs reported it, actual $0.2893) and it is the
only way to know the estimate held.

**Reuse `measure_keyword_candidates.reconcile_cost(run_metas, gate_estimate)`
rather than hand-tallying.** It already prints estimate vs. summed
`usageTotalUsd`, and its own comment records why it exists: *"the 08-09 study
never did this and its '$4.40' figure was never checked against a bill."*

> **Context from the architecture review, worth knowing while spending:** `src/`
> contains **zero price constants, zero reads of `usageTotalUsd`, and zero spend
> ceilings.** The only real budget ceiling in the repo is
> `scrape_probe.budget_ok()`, which is not on the production path. **The $2
> ceiling in this plan is prose enforced by me, not by code** — which is
> acceptable for a hand-run test and would not be for a wired lane.

---

## 5. What this plan deliberately does NOT do

- **No production config change.** No lane added, no `BASE_INPUT` edit, no
  query-list change. If an actor wins, wiring it in is a **separate, later
  decision** that routes through `rubric-patcher` (scrape config is one of the
  files that skill governs).
  - **NEW PREREQUISITE, v2.3: wiring a second source requires a population
    monitor first.** The architecture review measured that **dropping
    `authorsIndustryId` would trip nothing at runtime** — `surface_preflight`
    has zero hits for `industry`/`BASE_INPUT`/`67`, B7 counts records, the
    volume floor counts records, and `check_author_population` checks *field
    presence*, so a 100% non-US batch with populated location codes passes
    every guard. **Only one test literal (`tests_logic.py:3487`) pins the
    industry code, and a swap would change it and go silent.**
    A lane whose precision can collapse invisibly must not ship on a live
    pipeline that posts to a real account. **This is a prerequisite for
    wiring, not for testing** — S1/S2 are read-only and measure by hand.
- **No weakening of the measurement-script write ban** (§3a).
- **No rubric change.** If recycled posts land at 43–44, that is an F1/F2
  weighting question and Derek's positioning call, not a scraper change.
- **No `authorType`/`isHiring` tuning in S1.** Both are left at defaults so S1
  measures one thing. They are the *reason* to prefer sandhive on a tie, and a
  follow-up question if it wins.
- **No claim that either actor beats the incumbent on quality.** S3 reports a
  bounded rate that decides nothing on its own (rule 3).
- **No re-opening of Phase B.** Closed on two independent rosters.

---

## 6. Connectivity and account — VERIFIED 2026-08-12

| Check | Result |
|---|---|
| Apify MCP reachable | **✅** — `get-actor-run-list` returned **233 runs** |
| Account | `mFN7m8ZXgINN89Mkt`, tier **BRONZE** |
| Right account | ✅ — the runs this project's docs cite are present and mine: `v3D3AeEQ3gV7FEI25`, `8fKQTvrq2ErbkNwhb` (the 08-11 retry pair), `EJuKvXgttYrfLOV8u`, `ycHwffcgt3vQ7qNCm`, `CIUHY7BhOtO2epTc0` |
| All three actor schemas readable | ✅ — incumbent, sandhive, lofomachines, all re-read live |

**v2's open question is CLOSED.** lofomachines' 10-result cap applies to the
**FREE** plan; the account is **BRONZE**, a paid tier. Arms B1/B2 are valid.

**All BRONZE prices in this plan are the authenticated account's own tier**, not
list prices — the pricing API returns `userTier` per call. No estimate here is a
guess at what we would be charged.

---

## 9. S0 RESULT — BOTH CANDIDATES FAIL. Measured 2026-08-12 09:49-09:50 UTC.

**Total spend: $0.08981. The plan is stopped at S0. S1, S2, S3 are not funded.**

S0 was added this session on the "cheapest path" instruction: a 10-row shape
probe per actor answering **G1 only**, before the $0.36 four-arm S1. It cost
7% of the plan's budget and closed the question.

| Actor | Run | Dataset | Items | Cost |
|---|---|---|---|---|
| sandhive | `6dJeFXNzvMusHDhLX` | `b5FQwWTggdBF8zFPA` | 10 | **$0.03504** |
| lofomachines | `iZGiqcffuWIyVlmgv` | `P3ouXrhu3okDOSXe4` | 10 | **$0.03820** |
| **lofomachines child actor** | `BIzVOwMrRAXawBsj6` | — | — | **$0.01657** |

Input: `#scienceofreading`, `country: "us"`, 7-day window, 10 items, with
`callOptions.maxTotalChargeUsd: 0.10` as a hard per-call belt.

### 9a. THE PREMISE IS REFUTED: neither actor returns author geography

**This is the finding.** Both actors were candidates *solely* because they
expose a `country` filter on a keyword search (§0). **Neither returns the
author's location.**

| | sandhive | lofomachines |
|---|---|---|
| Geography field | `geo` | **none exists** |
| Value observed | **`"www"` on 10 of 10** | `searchCountry: "us"` (our own input, echoed) · `locale: "en_US"` (post language) |

`"www"` is the LinkedIn **subdomain**, not a country — a constant carrying zero
geographic information. `searchCountry` is a tautology: it returns what we
passed in, on every row, whatever the truth.

**So `country` is unverifiable on both, and `AUTHOR_LOCATION` would be blank on
100% of rows.** That is worse than no improvement — Patch 52 feeds
`AUTHOR_LOCATION` to the model for the non-US auto-skip
(`src/scoring.py:255`), so adopting either actor would **remove** the geography
signal production has today and revert the skip to pre-Patch-52 inference.

> **The irony is worth keeping.** The incumbent has **no geography filter** and
> is the only one of the three that returns **author geography**
> (`author.location.parsed.countryCode`) — which is how we know lane A is 63.5%
> US at all. **We went looking for a filter and gave up the measurement.**

### 9b. G1 fails on both, on SCHEMA facts — no second probe needed

§2a's fail branch is deliberately soft and requires a second occasion before
closing an actor — **except** where "a missing field is a schema fact, not a
sampling artifact." Both close on that branch:

| `AUTHOR_FIELD_FLOORS` | floor | sandhive | lofomachines |
|---|---|---|---|
| `AUTHOR_NAME` | 0.90 | `author` — **null on 7 of 10 (0.30)** | `authorName` ✅ 1.00 |
| `AUTHOR_HEADLINE` | 0.80 | **absent from schema** | `authorHeadline` ✅ 1.00 |
| `AUTHOR_CURRENT_COMPANY` | 0.80 | **absent** | **absent** |
| `AUTHOR_LOCATION` | 0.80 | `geo` present but constant `"www"` → **0.00 usable** | **absent** |
| `AUTHOR_FOLLOWERS` | 0.80 | **absent** | **absent** (except as a headline string, see below) |

sandhive's full field list is 16 keys and contains no headline, no follower
count and no experience array. **It also nulls `author` and `authorUrl` on 70%
of rows** — a populated-ness failure on top of the schema failure.

**Neither actor needs a repeat run.** Absent fields are decidable on n=1, which
is exactly the exception §2a wrote for this case.

### 9c. Free bonus — G2b evidence, and it is also negative

Read per rule 4 (the artifact, not the aggregate), from lofomachines' 10 rows:

- **4 of 10 are `authorType: company`** — org accounts, F1 capped at 14 and
  frequently auto-skipped.
- **For companies, `authorHeadline` holds a follower-count string** —
  `"56,074 followers"`, `"10,903 followers"`, `"3 followers"`. The field is not
  merely absent-for-companies, it is **wrong**, and `tier_of()` would read those
  strings as headlines and bucket them `unmatched`.
- The person rows are **consultants, founders and advocates** — a Science of
  Reading consultant, a dyslexia consultant, a literacy-formula founder — plus
  **one university professor** (Saint Mary's). F1~4 consultant tier and higher
  ed. **Not district staff.**

So even setting geography aside, the population is off-ICP — the §2a-i worry
about losing `authorsIndustryId` showing up immediately, for free.

### 9d. COST FINDING: lofomachines spawns an undisclosed child actor

Estimate was $0.073. Actual **$0.08981 — 23% over**, entirely from
`BIzVOwMrRAXawBsj6`, a **separate actor run lofomachines starts internally**
($0.01657). Nothing on its pricing page discloses it.

**True lofomachines cost: $0.0548 for 10 items = $0.0055/item — 44% above its
advertised $0.0038, and MORE expensive than the incumbent's $0.004.** The
price advantage in §0's table was never real.

**Only `usageTotalUsd` across the run list reveals this**, which is precisely
the argument for §4's reconcile step and for architecture-review candidate 8
(production reads no bill). The per-call `maxTotalChargeUsd` belt did not catch
it either — **it caps the parent call, not a child run.**

### 9f. MECHANISM: lofomachines is a GOOGLE SERP WRAPPER, not a LinkedIn scraper

**Read from the child actor's own dataset (`fgLlfchXluYdVVNch`, 118 items),
2026-08-12.** Every row carries the query it ran:

```
"#scienceofreading" (site:linkedin.com/posts OR site:linkedin.com/feed/update)
  after:2026-08-04 before:2026-08-13     country: us   language: en
```

Rows are **`rank`, `position`, `domain`, `url`, `title`, `snippet`, `favicon`** —
a **Google search-results page**. lofomachines runs a `site:linkedin.com` Google
query, takes the URLs, and fetches those posts. It never visits a profile.

**This explains every gap at once, and it is architectural, not configurable:**

| Symptom | Cause |
|---|---|
| No `AUTHOR_LOCATION`, no followers, no company | It never fetches the author's profile |
| `country: "us"` unverifiable | It is Google's `gl` locale on the **search**, not a filter on the **author** |
| `searchCountry: "us"` echoed on every row | The `gl` parameter, reflected back |
| The undisclosed child charge (§9d) | The Google SERP scraper it pays for |

**Direct proof the country filter does not bind on the author: a `country:
"us"` run returned `AptYou Services Private Limited`** — an Indian company. The
filter localized a Google search; it did nothing to the population.

**And the corpus is Google-indexed LinkedIn posts only** — the public,
SEO-visible subset, which is structurally skewed toward marketing content. That
is the mechanism behind the vendor skew in §9g, not bad luck on one keyword.

**sandhive's `geo: "www"` is almost certainly the same class of artifact** —
the host prefix of `www.linkedin.com`, parsed from the URL.

> **This closes the lane harder than a failed gate would.** A missing field can
> be added by a vendor. **A Google SERP wrapper can never return author
> geography**, because Google's index does not carry it. No configuration,
> pricing tier, or future version of this actor fixes that.

### 9g. QUALIFICATION READ — 0 of 20 qualify. Free, by reading the artifact.

Per rule 4, all 20 posts read rather than scored. **Scoring them would have
measured our own field gaps, not the posts** (see §9h).

**sandhive — 10 posts, 0 qualify.** Nine are commercial or organizational:
a TeachersPayTeachers bundle launch, a MATRS assessment sell ("*Invest in this
essential tool now*"), a BrightPath tool promo, Read Naturally content
marketing, a Voyager Sopris webinar, Cascade Reading product marketing, a
Michigan agency news repost, a K-State course promo (higher ed), and a district
-barriers poll from a null author. **One is substantive** — Malia Hollowell on
intervention quality — **but it closes by selling her own program**, and she is
a consultant (F1~4), not district staff.

**lofomachines — 10 posts, 0 qualify.** Four are company accounts posting
vendor content (95 Percent Group, Wilson Language Training, ALLIED Hub, AptYou);
one is a **sponsor spotlight** for a conference's Diamond Sponsor; one a
podcast-episode promo; one a university professor promoting a Canadian
conference; one a one-line post with a product link. **One is genuinely
substantive with no sell** — Clarice Jackson on why read-alouds are not
instruction — **and she is a consultant/advocate (F1~4).**

**`tier_of()` over lofomachines' 10 headlines** (sandhive has no headline field,
so G2b is unmeasurable there):

| Bucket | n |
|---|---|
| F1~20 district leadership | **0** |
| F1~14 regional agency | **0** |
| F1~4 consultant/PD | 3 |
| unmatched | 7 |

The 7 `unmatched` include **5 company follower-count strings** — the ladder
cannot read what is not a headline (§9c).

**Zero US K-12 district or agency staff across 20 posts, on either actor.**
Two borderline rows, both consultants at F1~4, both needing near-perfect
F2/F4/F5 to reach 45 with 16 of F1's 20 points already gone.

**Cross-actor overlap, n=1:** Malia Hollowell's intervention post appears in
**both** datasets — the only observed duplicate.

### 9h. Why we did NOT pay to score these

Two independent reasons, either sufficient:

1. **`map_record()` cannot read either payload.** It reads `content`,
   `postedAt.date`, `engagement.likes`, `linkedinUrl`, `author{}`; sandhive
   emits `text`, `createdAt`, `likes`, `postUrl` and a flat `author` string.
   Records would come back essentially empty. **An adapter is a prerequisite,
   and it is code.**
2. **Even adapted, the score would measure our field gaps, not the posts.** F1
   is 20 of 80 points and reads headline + company + location. With those blank,
   every row is depressed by a constant and the non-US auto-skip fires on
   absence. **The instrument cannot answer the question** — and a number
   produced anyway would look like evidence.

**The free read answers it: 0 of 20.** Paying ~$0.30 to convert "0 by eye" into
"0 with error bars" buys nothing a decision needs.

### 9i. HAND-COLLECTED PROFILES — n=4, and one of them is a hard proof

Brent pasted 4 records by hand into `docs/pasted_posts_2026-08-12.md`
(2026-08-12), including **full LinkedIn experience blocks** — richer than the
headline-only ask, and it is the experience data that makes this decisive.
This is the author information neither actor returns.

| Author | Employer (from experience) | Location | `tier_of` |
|---|---|---|---|
| ALLIED Hub | company — Drexel-affiliated training provider | Philadelphia, PA | `unmatched` |
| Brett Tingley | **President of three nonprofits** — Parents For Reading Justice, Our Dyslexic Children, UAKid | Columbus, OH | `unmatched` |
| **Nicole Conrad** | **Saint Mary's University** — 21 yrs, plus Brandon University | **Halifax, Nova Scotia, CANADA** | `unmatched` |
| Clarice Jackson | Founder/CEO, Institute for Black Literacy + Voice Advocacy Center; Commissioner, State of Nebraska | Omaha, NE | `F1~4 consultant/PD` |

**0 district leadership. 0 regional agency. 0 of 4 are employed by a US K-12
district or agency.** One company, two nonprofit founders/advocates, one
Canadian university dean.

#### The hard proof: a `country: "us"` query returned a Canadian academic

**Nicole Conrad's entire career is Canadian** — Saint Mary's University in
Halifax for 21 years, Brandon University before it. She was returned by a
lofomachines run with `country: "us"`.

§9f argued from mechanism that `country` is a Google `gl` locale rather than an
author filter. **This is the same claim measured directly, on a verified
profile**, and it is stronger than the AptYou example because the location is
now confirmed rather than inferred from a company name. She would hit the
**Patch 8 non-US auto-skip** on sight — if `AUTHOR_LOCATION` reached the model,
which on this actor it never would.

**1 of 4 non-US in a US-filtered sample.** n=4, so this is an existence proof,
not a rate — but an existence proof is all §9f needed.

#### A methodological point worth keeping: the headline would have misled

Clarice Jackson was **"Councilwoman, Learning Community of Douglas and Sarpy
Counties"** — a quasi-governmental education body that could plausibly read as
the **F1~14 regional agency** tier. **It ended January 2023.** Only the
experience block shows that; the headline shows neither the role nor its expiry.

**This cuts both ways and both are worth recording:** a headline-only instrument
(which is all `tier_of` is, and all sandhive could ever support) would have
missed a possible tier-14 signal *and* missed that it was stale. The pipeline's
own **Primary Company** proxy — `experience[0].companyName` — reads correctly
here (Institute for Black Literacy, current), which is a small live
corroboration of that proxy on a hand-verified profile.

#### Qualification: 0 of 4, 1 borderline

Assessed by eye against the rubric's gates, **not scored** (§9h):

- **ALLIED Hub** — org account (F1 capped at 14) and a training-registration
  promo. No.
- **Brett Tingley** — nonprofit advocacy president, and the post is a podcast
  episode promo. F1 low, F2/F4 low. No.
- **Nicole Conrad** — **non-US auto-skip.** Hard no.
- **Clarice Jackson** — **the borderline one.** The post is genuinely
  substantive with no sell, so F2/F4 could score well; but at F1~4 of 20 it
  needs ~41 of the remaining 60, and `ICP_Unverified` would likely downgrade it.
  Most likely lands **35-45** — at or under the floor, in exactly the band where
  the ~16.7% flip rate lives.

**Consistent with the n=20 read (§9g) and the n=118 title read. Three
independent samples, same answer.**

**Phase "new actor" is CLOSED on both candidates, for $0.09 against a $2
ceiling.** Do not fund S1, S2 or S3. Do not re-probe: these are schema facts.

**What survives, and it is not nothing:**
- **The incumbent's author enrichment is worth its $0.002 event.** Both flat-rate
  alternatives are cheaper *because* they do not fetch profiles. The plan
  suspected this in §2a-ii; it is now measured.
- **`authorsIndustryId` is more valuable than v2.2 credited.** Both actors
  lacked it and both returned off-ICP populations immediately.
- **Part 2 is untouched by this result** — the `intake()` deepening and the
  recycler never depended on a new actor. **But its input pool shrank**: with no
  S3, the only recyclable material is historical measurement datasets, most of
  which §3e already flagged as born-expired. **Re-scope before funding.**
- **The 2026-08-11 datasets are 1 day old and still inside the 18-day runway** —
  the one recycle pool worth enumerating (free). Note §3h already read its 8
  posts and rated them 0-of-8 worth commenting on.

---

## 8. Pre-flight — checked 2026-08-12 09:37 UTC, before any spend

### 8a. BLOCKER: S3 and Part 2 cannot run from a local session

`src/claude_api.py:109` reads `os.environ["ANTHROPIC_API_KEY"]` — **a hard
subscript with no fallback.** It is **not set locally**; it exists only as a
GitHub Actions secret (23 workflows reference it). Sheets creds are the same
story per prior sessions.

| Stage | Runnable from this session? |
|---|---|
| **S1** | ✅ Apify MCP — verified, 233 runs |
| **S2** | ✅ Apify MCP |
| **S3** | ❌ **needs a workflow** |
| **Part 2** | ❌ **needs a workflow** (Anthropic *and* Sheets) |

**And no workflow scores an arbitrary dataset today.** The closest is
`score_roster_sample.py` / `score-roster-sample.yml`, which is already ~90% of
S3's spec: reads existing datasets via `fetch_items()` (free), maps with
`map_record`, scores with production's `score_batch()`, caps at `ROSTER_MAX`
(40, refuses above 60), gated on `ROSTER_CONFIRM=yes`, and is statically
banned from writing to sheets.

**Cheapest path: give it a dataset-id input rather than write a new script.**
That is a small code change, and it must land **before** S3 is funded.

### 8b. TIMING TRAP: G5 and G7 fail in the dangerous direction

**It is 09:37 UTC. The daily cron is `0 10 * * *` and drifts up to ~90 minutes**
(the 08-11 cycle fired at 10:55). **No Apify run exists for 2026-08-12** — the
most recent is `8fKQTvrq2ErbkNwhb`, 2026-08-11 10:56.

G5 (overlap) and G7 (tier comparison) both need **the incumbent's same-day 24h
dataset**. Run S2 before today's cycle lands and the only baseline available is
yesterday's — **whose 24h window does not overlap today's at all.** Overlap
would then read near zero, G5 would pass, and the plan would conclude *"this
actor adds supply"* when it had only compared two different days.

**That is a false positive in the direction that spends money**, and it is the
same shape as the errors §4 rules 1 and 6 exist to prevent.

> **HARD SEQUENCING CONSTRAINT: S2 must not run until today's incumbent cycle
> has produced a dataset, and must use that cycle's dataset.** S1 has no such
> dependency and can run at any time.

### 8c. FREE, do before spending: read both candidates' output shapes

**G1 is entirely about output shape, and I have only INPUT schemas.** Neither
candidate's output field names are known. Fetching each actor's README /
`outputSchema` is **free** and may let the S1 adapter be written *before* the
run rather than after — which is the difference between one probe and two.

**Do not treat an absent `outputSchema` as informative.** Both harvestapi
actors publish empty ones (`scrape_supply_plan §3d`), and that fact was
correctly recorded as inert. If the shape cannot be learned for free, S1
discovers it — that is what S1 is for.

### 8d. Process, per standing requirements

- **Branch, not `master`.** The working tree is currently on `master` and
  **sessions share one working tree** — use `git worktree` to isolate rather
  than switching branches under another session.
- **Part 2's `intake()` refactor is a code change to a LIVE pipeline.** Own PR,
  mutation-verified (break it deliberately, confirm a named test fails, verify
  by diffing the file), and coded by a subagent with this session reviewing —
  all standing requirements, none of them optional here.
- **Part 1 and Part 2 are probably separate sessions.** Part 1 is measurement,
  Part 2 is a build behind a code change and two workflow runs.

---

## 7. v2 revisions — what the architecture review changed

Review scoped to the supply/scrape path and the Scored Posts write seam,
2026-08-12. Five candidates; the top recommendation contradicted v1.

### 7a. Adopted — the top recommendation

> **"Give Scored Posts one intake interface."** `write_rows` is shallow: dedup,
> the author weekly cap and the runway rule sit upstream in `scoring.run()`'s
> body, so any second caller reaching the write gets none of them.

**v1's §3b had `recycle_scored.py` re-implementing all three. That is the
bypass, not a mitigation** — and it is the same failure class as the 2026-08-08
cap overshoot, one step earlier: there, a working gate was fed a bad count;
here, a working gate would have had no gate in front of the door. The static
write ban would not have caught it either — it scans three named files for five
helper names, and `scoring.write_rows` is not among them.

**§3b is rewritten:** deepen `scoring.py` with `intake()` first, then the
recycler is a thin caller. **This adds work to Part 2 and removes risk.** It
costs no extra spend — it is code, not API calls.

### 7b. Adopted — the double-spend trap

Candidate 3 found that `scrape_lane`'s empty-query detector reads the
incumbent's raw payload shape, so a non-echoing actor triggers a paid full-lane
retry. **Folded into §2 as a hard constraint on the test.** v1 did not route
the test through `scrape_lane`, but it did not say so on purpose; now it does.

Its twin: `theoretical_max_records` (`apify_client.py:429`) reads `maxPosts`,
and **sandhive's cap key is `limit`** — so a wired-in sandhive lane silently
falls back to 20 and mis-arms B7. **Blocking for any future wiring; not for
this test.**

### 7c. Noted, not adopted now

- **Candidate 2 — a Post Source adapter port.** The incumbent's shape leaks
  into six places and `LANES` has no actor slot, so a second source is a fork,
  not a lane. **Correct, and deliberately out of scope**: §5 already defers
  wiring to a separate `rubric-patcher` decision. S1's throwaway adapter is the
  right amount of adapter for a test. **If an actor wins, this becomes the
  first build task** — "one adapter is a hypothetical seam, two is a real one",
  and a winner would be the second.
- **Candidate 4 — replace the source-scan write ban with a read-only sheets
  handle.** Real gap; the ban misses any script written after it. Not needed
  for this plan, and the review's own advice is to keep the scan while adding
  the handle rather than trade a weak guard for none.
- **Candidate 5 — the 504-hour rule has no implementation.** Absorbed into
  §3b's runway check rather than pursued as a rubric change. Project
  instructions warn against adding a fifth surface; `rubric-patcher` owns
  anything model-facing.

### 7e. v2.3 — architecture review round 2

Round 2 was scoped to what v2.2 introduced: target population and the cost
model. Top recommendation: **"Name the Target Population, with the population
monitor as its first member."**

**The finding that drove the revision:** the population this pipeline targets is
encoded **four times in four vocabularies that share no code** — an integer in
the scrape payload, ~15 prose rules in the rubric, two `ICP_Unverified`
downgrade checks, and a regex ladder in `calibrate_icp_proxy.py`. `CONTEXT.md`
names none of them; it defines `ICP_Unverified`, which is a *verdict about* the
population, not the population. **And the fourth encoding has already drifted**
— the `\bISD\b` Texas contamination in the defect register.

**What changed here:**

| # | Change |
|---|---|
| **G2b** | Rewritten (§2a-iii). Was "by eye"; now `tier_of()` over the full 7-bucket distribution, with the eye demoted to a control on 10 rows. **v2.2's gate had no instrument, and it failed this plan's own rule 8** |
| **G7** | New (§2b). The window-matched candidate-vs-incumbent tier comparison. **This, not G2b, is the number a wiring decision cites** |
| **§5** | Wiring a second source now requires a **population monitor first** — because the review measured that dropping `authorsIndustryId` trips nothing at runtime |
| **§4** | Reuse `reconcile_cost()`; recorded that the $2 ceiling is prose, not code |

**Why the eyeball was there at all, recorded because it is the useful lesson:**
v2.2 reached for a human because **no module owns the question**. That is what
an unnamed concept looks like from inside a plan — you write a gate you cannot
mechanize and do not notice, because there is nothing to point at.

**Also noted, and it affects G2's reading:** `CONTEXT.md:86-88` claims the model
performs the non-US skip *"by inference because the field never reaches it."*
**Stale — it reaches the model now** (`src/scoring.py:255` emits
`AUTHOR_LOCATION`; rubric Patch 52 consumes it). This *strengthens* G2:
measuring `AUTHOR_LOCATION` is not a proxy for what the model sees, it **is**
what the model sees.

**NOT adopted here:** the Target Population module itself, and the cost model.
Both are real and both are build work, not test work. **This plan stays a
read-only measurement**; naming the population is the follow-on that a win
would justify — and S1 is what makes it concrete rather than speculative,
because a source with `country` and no industry code is the **second**
definition of the population, and two is what turns a hypothetical seam into a
real one.

### 7d. What did NOT change

Part 1's design, all gates, and every cost figure. The review found no problem
with the test sequence — only with what v1 proposed doing with its output.
</content>
</invoke>
