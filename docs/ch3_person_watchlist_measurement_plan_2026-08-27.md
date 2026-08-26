# Ch3 Person Watchlist (#343) — measurement plan

Status: **PLAN / scope step only** (Brent, 2026-08-27). No build, no spend yet.
Parent #289. Sibling carves: #344 (Ch4 org watchlist).

> **UPDATE 2026-08-27 — the "Derek ICP-scope" blocker is DISSOLVED, not pending.**
> The V2 rubric (`…V2_multitopic_v2_patched0.md`) — the rubric the Person Watchlist
> feed scores on — **already answers** #262's open private/independent-school ICP
> question, in the affirmative, and it is Derek-ratified (finalized V2 tab, his
> design session, 2026-08-23, *after* #262's 08-19 question):
> - Auto-skip "Unrelated industry" (line 99): in scope includes **private,
>   independent, religious, and international schools**, explicitly.
> - F1 Tier A (line 111): **Head of School** = **45** (top tier) — the exact title
>   of the ~15 private-school heads #262 worried were out-of-scope.
> - F1 International note (line 128): geography does not lower F1; functional
>   equivalence across countries.
>
> #262's gate was written against the **V1 literacy** rubric, which still had the
> private-school skip / no explicit tier. The Person Watchlist is a **V2**-scored
> feed, so that gate does not apply to it. **#343 is measurement-only now, not
> decision-gated.** The sections below marked "gated on Derek" are superseded by
> this note.

## TL;DR

The #343 gate has **two jobs; #260 (corrected, twice) already answers one and
brackets the other.**
- **Job 2 (economics): effectively DONE.** #260's corrected ceiling is **~4.3–6.7
  eligible/day at full 885 scale** (~40–60% of keyword's ~11/day), ~$0.06/eligible
  — **cost is not the constraint, scale is.** A viable *supplementary* source.
- **Job 1 (net-new / incremental recall): still genuinely UNMEASURED**, and it is
  the only quantity a fresh run would add. It needs per-post keyword-overlap data
  that no longer exists locally (see below).
- **But the build decision is gated on a DECISION, not a measurement:** Derek's
  private/independent-school ICP-scope call (#262). ~15 of the ~19 eligible-
  producing authors are private/independent-school heads. If they are out of ICP,
  the ceiling collapses to ~3–4 public superintendents and the feed is thin;
  if in, ~19 authors / ~6.7-day stands. **No amount of re-scoring resolves that.**

## What #260 already measured — corrected read (do NOT re-run this)

Same 123 `/sales/lead/` URLs (#259 comment). `harvestapi/linkedin-post-search`,
`authorUrls`, `short` mode, `postedLimit:month` → **812 posts / 123 authors, ~$1.8**.
Plan-based production-gate replica (not metered API). **Comment 1's ~1% verdict was
retracted** — it was depressed by two `short`-mode/backfill artifacts:

| Basis | Eligible | per 100 auth/mo | ≈ elig/day @885 |
|---|---|---|---|
| As-harvested (both artifacts firing) | 5–8 | 4–6.5 | ~0.2–0.3 |
| **Confirmed-ICP + fresh, weekly-capped (real ceiling)** | **28 auth-wk** | **22.8** | **~6.7** |
| Lower bracket (F1=20 only w/ named institution) | 18 | ~14 | **~4.3** |

- **19 distinct eligible authors**; the other ~99 produced **zero**. Concentration
  is the dominant fact.
- ~509 own posts/100 authors/mo (raw supply is high; ~99% just doesn't clear F2/F4).
- **Net-new after dedup: NOT measured** (deferred as "moot" pre-correction).
- Two artifacts that a real feed removes: **age auto-skip** on backfill (177/626
  posts, continuous scraping fixes) and **F1 Default-CLOSED** from `short` mode
  (main-mode enrichment fixes → confirmed superintendents score F1=20, not 4).

## Why #343 is not simply "#260 again" — and one claim I am NOT making

Two real deltas remain vs #260, plus one I explicitly retract:

1. **Enrichment mode.** A faithful V2 Profile-Watchlist score needs
   `profileScraperMode: "main"` (#260 used `short`; +~$0.002/prof). This is what
   turns the artifact-depressed 5–8 into the ~6.7/day ceiling — #260 *modelled*
   it but never scraped it. Only a `main`-mode run measures it directly.
2. **The dedup #260 deferred.** Net-new = the count of eligible person-feed rows
   NOT already keyword-surfaced (existing `scoring.dedup()` + `read_existing_urls()`
   on normalized `Post_URL` + activity-ID), isolated by a `Discovery_Source` stamp.
   This is the gate number and it is unmeasured.
3. **RETRACTED overclaim (my first draft):** I wrote net-new is "high by
   construction" via geography. That is wrong. The keyword lane admits **US *and*
   Canada** (`CA`), and most of the 19 are US/Canada private-school heads, so
   geography is NOT the separator. #262 names the gate as **ICP-scope, not
   geography.** The genuine net-new drivers are narrower and unmeasured: (a) the
   handful of truly non-US/CA authors (e.g. French-American), (b) named authors
   LinkedIn does not classify in code 67 (keyword lane never sees them), and
   (c) eligible leadership posts whose text matches no scrape keyword. Whether
   those net to a meaningful daily number is exactly what is unmeasured — do not
   assume it is large. Shawn Joseph (literacy superintendent) is plausibly
   *already* keyword-surfaced, i.e. NOT net-new.

## Measurement design (build only if approved)

Read-only w.r.t. production sheet. No writes to Scored Posts / queue. Two harness
outputs: a CSV/table of scored rows + a summary.

1. **Source.** 123 URLs from #259 comment. Actor `harvestapi/linkedin-profile-posts`
   (`A3cAPGpwBEG8RJwse`), `main` mode, `postedLimit: "month"` (matches #260 window
   so the two are comparable), exclude reposts (`author.publicIdentifier == target`).
   - **Zero-spend reuse is NOT available.** Checked 2026-08-27: #260's local
     artifacts (`probe260_*.json/csv`) are gone (session scratchpad, never
     git-tracked) and #260's comments never recorded the Apify dataset id. So the
     net-new measurement requires a **fresh `main`-mode scrape (~$1–2 Apify) +
     scoring**, or reconstructing #260's dataset. There is no free path to job 1.
2. **Score.** V2 rubric, `Discovery_Source = Profile Watchlist` stamped on every
   row (geography unrestricted). Production model `claude-opus-4-8`. **H5 check
   (free):** confirm the actor returns the author fields we score on
   (followers/headline/experience/location) — open risk, `research…08-11.md:302`.
3. **Dedup.** Run each row through existing dedup keys against a recent-keyword-queue
   snapshot (timestamp it — the queue moves). Count eligible rows that are NOT
   already keyword-surfaced. **This is the gate number: net-new eligible/day.**
4. **Economics (job 2).** Cost/cycle at the person-actor price for the active-ICP
   population (11k → ~900 active-in-a-month) vs eligible yield. Inputs already
   measured: #303 (cost/B7 envelope), #259 (~$0.01/lead harvest), $0.002/post.

## What clears the gate — updated after the rubric unblock

The ICP-scope decision is settled by the ratified V2 rubric (see top note), so the
path is now purely:
1. **Economics (Job 2): already cleared.** #260 corrected ceiling ~4.3–6.7
   eligible/day @ 885 scale under exactly the ICP the V2 rubric ratifies
   (private/independent/international heads = Tier A). ~$0.06/eligible; cost is not
   the constraint. A viable *supplementary* source.
2. **Net-new (Job 1): the one remaining measurement.** A ~$1–2 `main`-mode scrape
   of the 123 (or the curated subset) + V2 scoring + per-row dedup against the
   recent keyword queue. Gives the measured net-new eligible/day. Likely material:
   the genuinely non-US/CA heads are auto-skipped by the keyword Topic-Discovery
   lane's geography rule but admitted by the Profile-Watchlist lane → net-new by
   construction for that subset; the US/CA heads' net-new status turns on keyword
   overlap, which this run measures.
3. **Shape:** #260's concentration (19 of 118 authors eligible, 0 from the rest)
   says the build is the **#262 curated ~20–40 allow-list on `main` mode +
   continuous cadence, NOT a broad 885 feed.** Broad harvesting buys ~99
   zero-yield authors per 118.

**Recommendation: #343 is now measurement-only. The next action is the ~$1–2
`main`-mode net-new run (Brent's spend call), scoped to the curated high-yield
subset first.** No Derek gate remains for the ICP-scope question — the V2 rubric
already ratified it. (A quick Derek confirm that line 111's "Head of School =
Tier A" reflects his intent is a courtesy, not a blocker.)

## Build artifacts (only after the gate passes)

- `Discovery_Source` stamp column on Scored Posts + queue (mirror the
  `Scoring_Rubric_Version` isolation pattern, #293). **Net-new vs V2 today.**
- A `linkedin-profile-posts` lane/source in `apify_client.py` fed by the profile
  list (freshness 48h → `postedLimitDate`, since the enum has no 48h — see V2_LANE).
- Fix the stale `BASE_INPUT` comment (`apify_client.py:410`,
  "authorsCompanyPublicIdentifiers does not exist") — confirmed wrong by #343.

## Open risks / do-not-assume

- **H5 unproven:** does `linkedin-profile-posts` return scoreable author fields?
  Answer it from the run output before trusting any eligible count.
- **Concentration:** if the signal is ~19 authors, a broad feed is the wrong shape.
- **Private-school ICP scope is Derek's** — gates the whole economic case (#262).
- Prior "no eligible supply" verdicts were for the **literacy** population; the
  ed-leader population is different — re-open with care, don't assume (per #343).
