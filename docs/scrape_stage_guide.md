# Scrape stage — the standing guide

**Read this before changing anything about how supply is sourced**: the schedule,
the window, the query list, the actor, or a new lane.

Undated on purpose — this is a standing reference, not a snapshot. **Every claim
inside carries the clock time it was measured.** Where a detail lives in another
doc, this links rather than restates.

**All times are ET (Derek's timezone), with UTC in parentheses.** Run logs,
`gh run list`, Apify timestamps and cron expressions are all UTC, so the
parenthetical is never dropped. **Per-day counts bucket by ET day** — CLAUDE.md
records the error of pairing UTC-day wake counts with ET-day posting counts.

---

## 0. State as of 2026-08-13 02:54 ET (06:54 UTC)

**`daily-cycle` is ACTIVE again** — verified by `gh workflow list` on
2026-08-13. The table below is otherwise the 2026-08-12 07:06 ET snapshot and
its remaining rows have NOT been re-measured; treat them as dated, not current.
Re-read before relying on any of them.

| | |
|---|---|
| `daily-cycle` workflow | **ACTIVE** (re-enabled after the 2026-08-12 ~06:02 ET disable; confirmed 2026-08-13) |
| `pipeline_enabled` (Config) | **`TRUE`** — the pause is GitHub-side only |
| Poster | **running** — `poster-wake` active, Worker dispatching ~32/day |
| Last successful scrape | **Tue 08-11 06:55 ET** (10:55 UTC), run `31484319955` |
| **Unscraped gap** | **Tue 08-11 06:55 ET → now — Tuesday's entire workday, and `24h` does not self-heal** |

**To resume:** `gh workflow enable daily-cycle`

---

## 1. Schedule, in ET

| | ET | (UTC / cron) |
|---|---|---|
| Daily cycle | **06:00 ET** | `0 10 * * *` |
| Poster wakes | **08:00 → 00:59 ET** | `7,22,37,52 12-23,0-4` |
| Posting window (Config) | **08:00 – 23:59 ET** | ET-native in the sheet |
| Cycle runtime | **5–8 minutes** | measured: 8m01s, 4m38s, 6m41s |

### 1a. LATENT BUG: the crons are UTC-anchored and do not shift with DST

`0 10 * * *` is **06:00 ET in summer (EDT) and 05:00 ET in winter (EST).** The
scrape silently slides an hour earlier against Derek's day every November, and
back every March. **The poster cron has the same property, but the posting
window in Config is ET-native** — so the cron and the window it serves drift
*relative to each other* twice a year. Nothing in the repo notices.

**Fix this whenever the schedule is next touched.** Not urgent; it is an hour,
and the window has slack at both ends today.

### 1b. The 24h window is ROLLING, and this is the most misread thing here

`postedLimit: "24h"` captures a rolling 24 hours ending at scrape time — **not
"today so far."** A 06:00 ET scrape covers **06:00 ET yesterday → 06:00 ET
today**, which is a *complete* workday, just the previous one.

**Consequence, and it is a real defect:** each cycle reports on *yesterday*.
Monday's 06:00 ET cycle draws **Sunday's** posting — a weekend day.

**But moving to an evening scrape does NOT raise volume.** Both schedules
capture 5 workdays and 2 weekend days per week; an evening scrape just shifts
*which* cycles are the thin ones (Sat/Sun scrapes instead of Sun/Mon scrapes).
Net volume is flat. **Do not fund an evening move on a volume argument.**

### 1c. What an evening scrape WOULD buy, and what eats it

**Two real gains:**
1. **Freshness.** Posts 0–14h old instead of 6–30h. The 24h window already
   raises F5 recency scores (`src/apify_client.py:367-371`); this raises them
   further, and an early comment on a live post is worth more than a late one.
2. **Day-alignment.** Each cycle would cover its own ET day, ending the
   one-hop-out-of-phase reporting that has caused day-boundary errors before.

**What eats gain 1 — check this before believing any freshness argument:**
`_select_fresh_target` sorts **most-urgent-first** by `Engage_Before`
(= `Post_Date + 21`). **A fresher post has a LATER deadline, so it sorts to the
BACK of the queue.** Making posts fresher at scrape time makes them post
*later*, not sooner.

And queue latency dominates: ~83 rows at ~15–25/day ≈ **4–5 days** (measured
2026-08-06, **needs re-measuring**). **A 7-hour scrape shift against a ~5-day
queue is noise.** The backlog is the freshness lever; the scrape hour is not.

**Also note:** the cycle runs in 5–8 minutes, so "scrape at night, post at 6am"
is a choice about when comments are *seen*, not a processing requirement.
Posting at 06:00 ET would need `posting_window_start` moved from `08:00` — a
Config edit, and that key is **not** one of the five BLOCKED keys.

**Unmeasured, and it argues the other way:** if LinkedIn's search index lags
publication by hours, an evening scrape may *miss* recent posts a next-morning
scrape would catch. Nothing in the repo measures this. **Settle it before
moving the cron.**

### 1d. `24h` does not self-heal — every paused day is lost permanently

Changed month → 24h on 2026-08-05. `src/apify_client.py:363` states the
consequence: *"anything published during a gap longer than 24 hours is never
seen again."* A skipped or failed cycle is permanent missed supply.

**Recovery exists and is cheap: `postedLimitDate`** takes an exact ISO cutoff
(verified on the live schema 2026-08-12). A one-off backdated run closes a gap.
Budget ~$0.30–0.60 for a two-day catch-up at $0.004/post.

**Any schedule change opens a gap of exactly this kind** — moving 06:00 → 23:00
ET leaves the intervening hours uncovered. Plan the catch-up as part of the
change, not after it.

---

## 2. Sources — every alternative is closed. Do not re-open without new evidence.

| Source | Status | Where |
|---|---|---|
| **harvestapi/linkedin-post-search** | **LIVE — the only viable one** | — |
| Phase B author rostering | **CLOSED** — recall, not precision | `scrape_supply_plan_2026-08-11.md §3i` |
| sandhive/linkedin-posts-parser | **CLOSED** — no author fields | `actor_test_and_recycle_plan_2026-08-12.md §9` |
| lofomachines/linkedin-post-search-scraper | **CLOSED** — Google SERP wrapper | same, §9f |

### 2a. The capability map (all three re-read live 2026-08-12)

| Capability | harvestapi | sandhive | lofomachines |
|---|---|---|---|
| Keyword | `searchQueries[]` | `query` | `keywords[]` |
| **Author industry** | **`authorsIndustryId[]`** ← `["67"]` | none | none |
| Geography | **none** | `country` (inert) | `country` (inert) |
| Author enrichment | `profileScraperMode: short\|main` | none | none |
| Window | `postedLimit` + **`postedLimitDate`** | `postedWithinHours` | `publishedAfter/Before` |
| Cap key | `maxPosts` | **`limit`** | `maxPostsPerKeyword` |
| Price | $0.002 post **+ $0.002 main profile** | $0.0035 flat | $0.0038 **+ hidden child** |

### 2b. The three findings that should stop a repeat attempt

1. **A `country` filter on a post-search actor is probably a Google/locale
   parameter, not an author filter.** Both candidates had one; neither returned
   author geography. Proven twice — an Indian company and a **verified Canadian
   academic** (Saint Mary's, Halifax) both came back from `country: "us"` runs.
2. **A flat per-result price means no profile enrichment.** harvestapi bills
   `Main profile` as a *separate* $0.002 event because it is a second fetch.
   Cheaper flat-rate actors are cheaper because they skip it — and without
   headline/company/location, **F1 (20 of 80 points) is unscoreable.**
   **Check the pricing structure before the schema; it predicts the schema.**
3. **`authorsIndustryId: ["67"]` is the most load-bearing filter in lane A.**
   Both candidates lacked it and both returned vendor-heavy, off-ICP
   populations immediately (9 of 10 vendor promos on sandhive). Code 69 instead
   of 67 once produced **1 eligible post in a day** — but that was code 69 as a
   *replacement* for 67 on the **literacy** lane. #381 §8 / #388 measured code 69
   *paired with* 67 on the **P1+P2** query set at **12.2% US/CA-eligible** (2nd
   after 67), so it now runs as an ADDITIVE code on `V2P_LANE` (`["67","69"]`).
   The "1/day" finding is scoped to literacy-lane replacement; do not read it as
   an argument against the P1+P2 pairing.

**Also: undisclosed child actors exist.** lofomachines silently spawns a Google
SERP scraper billed separately; it made a $0.073 estimate land at $0.090.
`callOptions.maxTotalChargeUsd` **caps the parent call only, not a child run.**
Reconcile against `usageTotalUsd` across the whole run list, always.

---

## 3. Keywords

**Live set: 122 queries** — lane A's 31 (`TIER1_QUERIES` 5 + `TIER2_QUERIES` 5 +
`MANDATE_QUERIES` 8 + `CANDIDATE_QUERIES` 13, on trial since P86) plus the V2
multi-topic arm's 71 (`V2_QUERIES`), active since #312 (2026-08-24) and pruned
from 86 by #389 (15 measured wrong-population terms cut: 13 mode-2 + 2 borderline
after an author re-check), plus the Profile Watchlist arm's 20 curated author
URLs (`PW_AUTHOR_URLS`), active since #343 T6 — author URLs occupy the `queries`
slot, so they count here. `src/apify_client.py`.

**#388 split the 71 V2 terms across TWO lanes (query total unchanged):** the 28
P1+P2-non-literacy terms (`V2_P1P2_QUERIES`) run in **`V2P_LANE`** at **codes
`["67","69"]`, maxPosts 10** — measured pinning the depth-3 cap 75% of query-days
at ~8.7 eligible/day (#388), with code 69 measured 12.2% US/CA-eligible and 93%
of its eligibles in P1+P2 (#381 §8). The 43 Literacy+P3 terms
(`V2_REMAINDER_QUERIES`) stay in **`V2_LANE`** at **code `["67"]`, maxPosts 3**.
So `theoretical_max_records` is now **1089** (31×20 + 28×10 + 43×3 + 20×3), up
from 893. Both lanes score on the V2 rubric and carry Discovery_Source "Topic
Discovery"; the P1+P2 slice is recoverable from the Query column.
<!-- count: live_queries=122 --><!-- count: tier1_queries=5 -->
<!-- count: tier2_queries=5 --><!-- count: mandate_queries=8 -->
<!-- count: candidate_queries=13 --><!-- count: v2_queries=71 -->
<!-- count: v2p_queries=28 --><!-- count: v2_remainder_queries=43 -->

**This line said 18 until 2026-08-13** — it predated P86's 13 candidate
strings and understated the live set by 42%, in the file CLAUDE.md and the
memory index both name as read-first before any scrape work. The markers above
are checked by `surface_preflight.check_query_count_claims` [P94]; update the
number and the marker together.

### 3a. THE RULE: no query-list edit on single observations

**Three cycles of per-keyword yield before cutting or adding.** This exists
because **P81 cut four keywords on single observations and two of the four were
wrong** (P83/P84 restored them). One cycle settles *retry efficacy*; three are
needed for a *query*. `scrape_supply_plan_2026-08-11.md §2 A3`.

**The daily cycle being disabled means zero cycles are accumulating.** A
keyword change made now would rest on exactly the evidence that caused the last
two mistakes.

### 3b. The empty-return bug makes every zero suspect

The actor intermittently returns zero rows for an individual query, no error.
~35% pooled; **9 of 18 on first call** in the 08-11 cycle — 18 was the whole
lane *then*; it is 31 now, so this is a rate, not a current fraction.
`scrape_lane()`
retries the empty subset once and **recovered 3 of 9 (33%)** on its first
production run.

**A zero is not evidence until it repeats across occasions separated in time.**

### 3c. 26 candidates were measured 2026-08-11 and mostly returned nothing

`docs/keyword_candidates_measured_2026-08-11.md`, run `31459474416`, $0.29.

| Arm | Keywords | Returned | Eligible | Rate |
|---|---|---|---|---|
| **S** — state mandates | 15 | **1** | **0** | 0% |
| **P** — products/programs | 11 | 66 | **3** | 4.5% |

Against lane A's ~15–20% eligible. **Arm S is the important negative:** Virginia
Literacy Act, Wisconsin Act 20, Right to Read Act, Georgia/Tennessee acts, Texas
Reading Academies, IMRA, IREAD-3 — all zero. **That was the "make the keyword
itself US-specific" route to fixing geography, and it failed.**

Only clean signals: `UFLI Foundations` 2/2 and `95 Percent Group` 1/1 — n=2 and
n=1, far too small. `Fundations` pulled 50 posts for **zero** eligible at 30% US.

**The doc's own headline caveat: an identical run an hour earlier disagreed
substantially.** Treat these numbers as one occasion (§3b).

### 3d. The cheaper target: 6 of the then-18 live queries returned zero

On the 08-11 cycle, still empty *after retry*: `MTSS literacy`,
`classroom phonics instruction`, `dyslexia screening`, `phonics instruction`,
`sustaining implementation schools`, `teacher coaching cycles`.

**A third of the live query set produced nothing that day.** This is supply
already paid for and not received — the supply plan's **Problem A (free)**
rather than Problem B (buy more). **Attack this before adding keywords.**

### 3e. Deferred: the Boolean operator cap (H5)

LinkedIn caps operator *count* on logged-out search without disclosing it, and
fails by **silent truncation**. Production ships `Fundations AND district`.
**A silently truncated Boolean and a per-query zero are indistinguishable in the
diagnostics.** If that query shows up disproportionately among `missing`, this
moves up immediately.

---

## 4. Constraints any scrape change must obey

- **Route through `rubric-patcher`.** The query list and `BASE_INPUT` are scrape
  config; that skill governs them. Not a drive-by edit.
- **B7's ceiling is DERIVED** from query count × `maxPosts`
  (`apify_client.py:429-448`), so adding queries self-adjusts. **But it reads
  the key named `maxPosts`** — a source using a different cap key (sandhive's
  `limit`) silently falls back to 20 and mis-arms B7.
- **The scrape volume floor's median is contaminated** by the 08-05 month→24h
  change and **fires on normal cycles until ~8 more roll through**. Do not widen
  `SCRAPE_VOLUME_TRIP_FRACTION` to silence it.
- **Cost:** ~$0.08/cycle per added keyword (20 × $0.004) ≈ **$2.40/month**.
- **A new lane with no `searchQueries` contributes zero to
  `theoretical_max_records()` and trips B7 on its first record.** Check before
  adding any lane.
- **`scrape_lane()`'s empty-query detector reads the incumbent's raw per-item
  query echo.** A source that does not echo per item reads as every-query-empty
  and triggers a **paid full-lane retry**.

---

## 5. Recommended sequence when this work resumes

1. **Catch up the lost day** — one `postedLimitDate` run backdated to
   Tue 08-11 06:55 ET. ~$0.30–0.60.
2. **Re-enable** — `gh workflow enable daily-cycle`. Nothing else can be
   measured while it is off.
3. **Three cycles of per-keyword yield.** Free; the diagnostics already reach
   Run_Log (`src/main.py:96-106`). Note the dataset ids — nothing in the repo
   records them, and a retried cycle has **two** datasets.
4. **Attack the 6 dead queries** (§3d) before adding anything.
5. **Then** add keywords, chosen on measured yield, through `rubric-patcher`.
6. **Schedule/DST change last** (§1a, §1c) — and only after settling the
   index-lag question, with a catch-up planned for the gap it opens.

**The backlog, not the scrape hour, is the freshness lever.** Re-measure it
before optimizing anything about timing.

---

## 6. Where the detail lives

| Doc | What it has |
|---|---|
| `scrape_supply_plan_2026-08-11.md` | Retry efficacy, Phase B closure, the 6 design rules |
| `actor_test_and_recycle_plan_2026-08-12.md` | The two-actor test, §9 results, Part 2 recycler design |
| `keyword_candidates_measured_2026-08-11.md` | The 26-candidate study |
| `keyword_effectiveness_2026-08-09.md` | Earlier per-keyword work |
| `architecture_review_measurements.md` | The measured funnel — **re-measure before quoting** |
| `apify_capability_map.md` | Actor capability findings |
