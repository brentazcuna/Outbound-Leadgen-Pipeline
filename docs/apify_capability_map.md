# Apify capability map — the scraping stage

**Written 2026-08-04.** Input for the scraping-stage architecture review.
Nothing here has been built or changed.

Companion to `docs/unipile_capability_map.md` (the feedback signal). Same
purpose: the review should argue about design, not re-derive the API surface.

## Provenance — and this one is partly MEASURED

Unlike the Unipile map, which is spec-only, this document mixes two sources and
**labels every claim**:

- **[SPEC]** — read from the Actor input schema, Apify pricing metadata, and
  `docs.apify.com`. Contract, not observation.
- **[MEASURED]** — read from our own Apify account's run history on 2026-08-04
  (33 runs total; the ten most recent inspected) and from GitHub Actions run
  history. These are observations of the live pipeline.

**Caveat on the account.** The run list was read through the Apify MCP server,
which authenticates as user `mFN7m8ZXgINN89Mkt`. Every run it returned is
`actId: buIWk2uOUzTmcLsuB` (`harvestapi/linkedin-post-search`) with
`meta.origin: API`, and the timestamps line up run-for-run with our
`daily-cycle` GitHub Actions runs. That is strong evidence it is the same
account as the `APIFY_TOKEN` secret, but it has **not** been proved — the two
credentials were never compared, and I cannot read the secret.

**Timestamp discipline** (per CLAUDE.md): every measurement below is dated. The
run history changes daily. Do not carry these numbers forward without re-reading.

---

## 1. The cost model, exactly

**[MEASURED] The daily cycle costs $1.53–$1.54 in Apify spend, and the figure
is fully explained.** Ten runs, `usageTotalUsd`:

| Date (2026) | Cost | Duration |
|---|---|---|
| 07-26 (probe) | $0.592, $0.789 | — |
| 07-27 | $1.54405 | 7m13s |
| 07-28 | $1.53205 | 4m14s |
| 07-29 | $1.53205 | 4m30s |
| 07-30 | $1.53605 | 4m07s |
| 07-31 | $1.54005 | 3m43s |
| 08-01 | $1.54005 | 4m14s |
| 08-02 | $1.53605 | 2m44s |
| 08-03 | $1.53205 | 2m59s |

**[MEASURED] The 08-03 run returned 383 items.** Against the [SPEC] BRONZE-tier
pay-per-event prices:

```
$0.00005  Actor Start   x 1
$0.002    Post          x 383  = $0.766
$0.002    Main profile  x 383  = $0.766
                                --------
                                 $1.53205   <- exactly usageTotalUsd
```

This reconciles to the cent, which tells us three things at once:

1. **`$0.004/post` is confirmed** — it is two separate charged events, `Post`
   plus `Main profile`, not one $0.004 event. The memory note recording
   `$0.004/post` is right but was hiding a decomposition.
2. **`profileScraperMode: "main"` is half the bill.** `BASE_INPUT` sets it
   (`apify_client.py:160`). Dropping to `"short"` would cost ~$0.77/cycle
   instead of ~$1.53 — see open question 1 before doing it.
3. **We are paying zero `0-result query` charges** ([SPEC] $0.001 each). The
   deliberate exclusion of `cell phone policy school district` from
   `MANDATE_QUERIES` is doing its job. Any new query that returns nothing is
   cheap but not free.

Annualised: ~$1.535/day ≈ **$46/month, ~$560/year** at the current 22-query,
`maxPosts: 20`, `main`-mode configuration. Lane B and lane C, if added at the
same shape, each add roughly the same again.

**[MEASURED] Saturation is 383/440 = 87%** of `theoretical_max_records()`
(22 queries × 20). The B7 ceiling is 594. Headroom is real, not borrowed.

**[SPEC] Compute is not the cost.** The 08-03 run used 0.0124 compute units and
peaked at 68 MB RAM. Under pay-per-event the compute is already priced into the
events; there is nothing to optimise by tuning memory.

---

## 2. Input schema — what we use, and what exists

`BASE_INPUT` + `LANES` currently set: `authorsIndustryId`, `postedLimit`,
`sortBy`, `maxPosts`, `profileScraperMode`, `scrapeComments`, `searchQueries`.

**[SPEC] The full input surface is 24 fields.** The unused ones, ranked by how
much they could change the design:

| Field | Type | Why it matters here |
|---|---|---|
| `postedLimitDate` | string | **Exact date cutoff.** See finding A below. |
| `authorUrls` | array | Posts by named profiles or companies. A **follow-the-author lane** — once we know who engages, source from them directly instead of by keyword. |
| `scrapePages` / `startPage` | integer | 100 posts/page pagination, independent of `maxPosts`. The lever for depth, and the one to test against the unmeasured replenishment question. |
| `authorsCompanies` | array | Posts by employees of named companies. District-name targeting. |
| `mentioningMember` / `mentioningCompany` | array | Posts mentioning a given person or company — the only listed way to catch mentions of HuddleUp or Derek. |
| `contentType` | enum | `all`/`videos`/`images`/`jobs`/`live_videos`/`documents`/`collaborative_articles`. Could exclude post types that comment badly. |
| `scrapeReactions`, `maxReactions`, `reactionsProfileScraperMode` | — | Who reacted to a post, at $0.002/reaction. |
| `scrapeComments`, `maxComments`, `commentsPostedLimit`, `commentsProfileScraperMode` | — | Comments on a post, at $0.002/comment. **Relevant to the feedback signal — see section 4.** |
| `authorKeywords` | **string**, not array | We already know this returns 0 with our filters (tested 2026-06, `apify_client.py:162`). Note the type: the code comment does not say we passed an array, but if we did, that alone could explain the zero. Not worth re-testing without a reason. |
| `postNestedReactions`, `postNestedComments` | boolean | [SPEC] marked "legacy, not recommended" — nesting can blow the max item size and silently lose the whole post. Do not enable. |

### Finding A — `postedLimit: "month"` is no longer the only option

`apify_client.py:151-157` says, in a load-bearing comment:

> the actor's postedLimit only accepts fixed buckets … no 21-day option exists.
> "month" intentionally overshoots the 21-day target

**[SPEC] `postedLimitDate` exists and takes an exact date**, ISO string or epoch
ms: *"Scrape posts from now up to and including this date."* Derek's window is
21 days (set 2026-07-19). A computed `now - 21d` matches it exactly.

That comment is now stale and should be corrected whatever the review decides.
Whether to *use* the field is a separate call — overshooting costs money on
posts that get age-filtered downstream, but it also provides slack if the
eligibility window is ever loosened. Quantify the overshoot before changing it:
we do not currently log how many scraped posts fail the age filter.

### Finding B — `AUTHOR_CURRENT_COMPANY` is not structurally absent

`apify_client.py:15-16` states:

> author.experience.companyName (AUTHOR_CURRENT_COMPANY) is structurally
> absent. Treat missing as blank, apply ICP_Unverified fallback downstream.

**[MEASURED] `author.experience.companyName` IS in the 08-03 dataset's field
list**, along with `author.experience.position`, `.companyLinkedinUrl`,
`.startDate.year`, and a dozen more.

The likely mechanism is our own reader, not the actor. `map_record` calls
`_dig(item, "author", "experience", "companyName")`, and `_dig` returns the
default the moment a level is not a `dict` (`apify_client.py:340`).
`author.experience` is near-certainly a **list** of experience entries — that is
how every other repeated section in this schema is shaped (`author.education`,
`author.skills`, `author.certifications`). A list is not a dict, so `_dig` bails
and returns `""` on every row, forever, with no error.

**This is stated as a hypothesis, not a fact.** It has not been confirmed
against an actual item — the field-name list proves the key exists somewhere in
the dataset, not that it is an array or that any given row is populated.
Confirming costs one `get-dataset-items` call with `fields=author.experience`
and no Actor run, so it is cheap; it just has not been done.

If it holds, it is a **silent data defect with a downstream consequence**: every
row takes the `ICP_Unverified` fallback for a reason that was never true. That
touches scoring, so it belongs in the review rather than in a drive-by fix, and
`docs/comment_defect_register.md` should get an entry either way.

### Finding C — a third profile mode may exist

**[SPEC] `profileScraperMode` enum is `["short", "main"]`, but the pricing table
charges three distinct profile events**: `Main profile` $0.002 and `Full
profile` $0.004 alongside the plain `Post` event. The field description also
talks about *"Short mode … Full mode"* while the enum offers short and main.

Either the enum is stale, or `full` is reachable another way, or the pricing
table is aspirational. Unresolved. It matters only if Finding B's fix needs
richer profile data than `main` returns.

---

## 3. Platform capabilities we are not using

**[SPEC] Run webhooks exist**, and unlike Unipile there is no gap here:
`ACTOR.RUN.CREATED`, `.SUCCEEDED`, `.FAILED`, `.ABORTED`, `.TIMED_OUT`,
`.RESURRECTED`. Payload is `{actorId, actorTaskId, actorRunId}`.

We do not need them. `run_scrape()` polls to completion inside the same job and
the caller wants the dataset synchronously. A webhook would only help a design
that decouples scraping from scoring — worth remembering if the review proposes
that, and worth nothing otherwise. **Same infrastructure blocker as Unipile:
there is no public HTTPS endpoint in this project to receive a POST.**

**[SPEC] `maxTotalChargeUsd` and `maxItems` are run options** accepted on the
run-start call, on Actor tasks, and on Schedules. We pass neither.

This is the most directly useful thing on this page. Our only spend guard today
is B7, which trips *after* the run finishes and the money is spent — it is an
anomaly detector, not a budget. `maxTotalChargeUsd` is a hard ceiling enforced
by Apify. At a measured $1.535/cycle, something like $3.00 would be invisible in
normal operation and would cap the blast radius of a config mistake — a query
list typo, a `maxPosts` fat-finger, an actor that starts over-delivering. Cheap,
and it does not change behaviour on any run that behaves.

**[SPEC] Apify Schedules exist** and could run the actor without GitHub Actions.
Not obviously useful: the scrape is step one of a cycle whose remaining stages
live in `main.daily`, so scheduling the actor separately would split the cycle
across two schedulers. Noted only because section 5 makes GitHub's scheduling
look bad, and this is *not* the fix for that.

**[SPEC] Rate limits: 60 req/s per resource** (per actor, per run, per dataset),
200 for key-value record CRUD, 400 for dataset pushes. Every endpoint returns
`X-RateLimit-Limit`. **We are nowhere near any of these** — one run start, ~9
status polls at 20s, ~8 dataset pages per cycle. `apify_client.py` already
retries 429 with backoff. This answers the equivalent of Unipile open question 6
outright: rate limits are not a design constraint for the scraping stage.

**[SPEC] Unnamed storages are deleted after the account's retention period**
(`dataRetentionDays`; the ten most recent runs are kept indefinitely regardless).
Our datasets are unnamed. Operationally fine — we read each dataset minutes
after the run — but it means **historical datasets are not a durable audit
trail**. If the review wants to re-derive anything from past scrapes, that
capability expires. Our actual retention setting was not read.

---

## 4. The overlap with the feedback signal

`docs/unipile_capability_map.md` records that Unipile has **no comment or post
webhook**, so comment-level feedback must be polled. Apify offers a second,
independent path to the same data:

**[SPEC] `scrapeComments: true` with `maxComments` and `commentsPostedLimit`**
returns comments on a post at $0.002 each. Point it at the posts we commented
on, and our own comment comes back with its engagement — without touching the
Unipile account at all.

Two things make this worth putting in front of the review rather than dismissing:

- **It does not consume LinkedIn account actions.** Every Unipile poll is API
  traffic against Brent's testing account, which is already posting 25/day.
  Apify scrapes cookielessly and carries no account risk.
- **It is a cross-check.** Two independent measurements of the same comment's
  reactions would catch a whole class of silent-wrong-number bug that neither
  path can catch alone.

Against it: `scrapeComments` returns *all* comments on the post, not ours, so we
pay for every sibling comment to find one of ours, and matching our comment
means author + text matching — the fragile path Unipile open question 1 exists
to avoid. Cost scales with how busy the post is, which is exactly what we do not
control.

**No recommendation.** This is a real option with a real cost shape, and the
review should price it against the Unipile poll rather than assume one.

Also note `harvestapi/linkedin-profile-posts` ([SPEC] $0.002/post, same
developer, 99.9% success, 7.6k monthly users) takes `targetUrls` and supports
`scrapeComments` — a narrower tool for the same job if the search-based actor is
the wrong shape.

---

## 5. A timing coupling nobody has written down

**[MEASURED] The daily cycle does not start when its cron says, and it
sometimes finishes after the posting window has opened.**

`daily_cycle.yml` is `cron: "0 10 * * *"`, documented as 06:00 ET. Eight
consecutive scheduled runs:

| Date (2026) | Started (UTC) | Finished (UTC) | Finished (ET) | Late by |
|---|---|---|---|---|
| 07-27 | 13:14 | 13:50 | 09:50 | 3h14m |
| 07-28 | 12:01 | 12:12 | 08:12 | 2h01m |
| 07-29 | 12:05 | 12:16 | 08:16 | 2h05m |
| 07-30 | 11:55 | 12:06 | 08:06 | 1h55m |
| 07-31 | 12:04 | 12:16 | 08:16 | 2h04m |
| 08-01 | 11:22 | 11:32 | 07:32 | 1h22m |
| 08-02 | 11:20 | 11:28 | 07:28 | 1h20m |
| 08-03 | 12:57 | 13:18 | **09:18** | 2h57m |

**Every single run started late — never once on time, by 1h20m to 3h14m.** This
is the same GitHub Actions scheduling delay that drops poster wakes, showing up
as latency instead of loss.

**Why it matters now:** the posting window opened at 08:30 ET until 2026-08-04
and opens at **08:00 ET** from today. On five of these eight days the cycle
finished after 08:00 ET; on two it finished after 09:00. So the poster's first
wakes of the day run against **yesterday's** generated queue.

This is not currently causing harm — 42 approved rows are banked, so there is
plenty to post from. It is a **latent coupling**: the day the queue runs thin,
the pipeline will starve in the morning for a reason that has nothing to do with
pacing, caps, or wake reliability, and everything to do with a cron that has
never once fired on time. The fix, if one is wanted, is to move the cycle
earlier — there is no way to make GitHub start it on time.

**[MEASURED] Also: the 180-minute timeout is ~9× the observed runtime.** These
runs took 8–21 minutes wall clock (36 on 07-27). The comment at
`daily_cycle.yml:17-32` predicts 50–75 minutes of scoring and generation. The
prediction is off by a lot, and nobody has revisited it. That is not a bug — the
headroom is deliberate and harmless — but the review should know the real number
before reasoning about generation capacity from that comment.

---

## 6. Open questions for the architecture review

1. **What does `profileScraperMode: "short"` actually drop?** Halving the
   scraping bill turns on this and nothing else. Scoring consumes
   `author.headline`, `author.followerCount`, `author.location.parsed.countryCode`
   and `author.type`. If `short` keeps those four, `main` is $0.77/cycle for
   nothing. **Testable for ~$0.05** on a one-query run — cheapest high-value
   experiment on this page.
2. **Is `author.experience` an array?** (Finding B.) One dataset read, no run,
   no cost. Blocks any decision about `AUTHOR_CURRENT_COMPANY` and `ICP_Unverified`.
3. **Do we adopt `maxTotalChargeUsd`?** Recommendation: yes, and it is close to
   free. Included as a question only because picking the number is a judgment
   call and spend guards are Brent's decision, not ours.
4. **`postedLimit: "month"` → `postedLimitDate: now-21d`?** Needs the overshoot
   measured first: how many scraped posts fail the 21-day age filter downstream?
   We do not log it today.
5. **`scrapePages` versus more queries** for the replenishment problem. Code 69
   still has no measured steady-state replenishment (open since 2026-07-27).
   Pagination is a second lever on the same question and has never been tried.
6. **Feedback signal: Apify or Unipile, or both?** Section 4. Do not let this
   default by inertia to Unipile just because that map was written first.
7. **Does the daily cycle need to move earlier?** Section 5. Cheap to change,
   and it stops being latent the first quiet day.

## 7. What this does not cover

- **No Actor run was started for this document.** Everything measured came from
  existing run history and existing datasets. No billed scrape was incurred.
- **Item-level shapes were not inspected**, only the dataset's field-name list.
  That is why Finding B is a hypothesis.
- **The `APIFY_TOKEN` secret was never read**, so the account identity in the
  provenance note above is inferred from matching timestamps, not proved.
- **Actor version drift is unaddressed.** [MEASURED] the actor moved from build
  `0.0.100` to `0.0.101` between the 07-29 and 07-30 runs with no action from us, because
  `run_scrape` pins no build. A third-party actor silently changing its output
  shape mid-cycle is a live risk this pipeline currently accepts without
  recording that it does. [SPEC] `build` is a run option; pinning it is possible
  and has an obvious cost (we would stop getting fixes).
