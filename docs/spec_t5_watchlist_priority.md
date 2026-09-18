# Spec — T5: Watchlist priority + cluster swap

Status: DRAFT for Derek sign-off. Gated dev step 2 (spec). Grill (step 1) complete.
Owner call: Derek. Routes through the `rubric-patcher` discipline (scrape config +
scoring/generation touch). Effort tracked in control-panel issue #1.

## Problem

Derek wants to engage ~10 named leaders of K-12 "collaboration/implementation"
orgs (ISTE+ASCD, Digital Promise, InnovateEDU, Education Reimagined, NYSCATE,
AESA, Learning Forward, SETDA, MACUL, VSTE). The scraper **cannot target
organizations** — only keywords, industry codes, and a profile-URL watchlist of
specific *people* (lane PW).

Two measured constraints frame the whole design:
1. **Output volume is fixed by the closer-diversity ratchet (B4), not supply.**
   Adding targets cannot make us comment *more* — it changes *who*.
2. **Watchlist authors get NO priority today.** They compete on `Total_Score`
   and usually lose to keyword supply; the one watchlist-specific mechanism is an
   *eligibility rescue* that admits their *low*-scoring rows, parking them at the
   bottom of the sort (`action_tier.v2_tier`, the design explicitly states
   "lane priority is deliberately NOT a parameter… sourcing, never priority").
   Measured yield confirms it: the current 20-author watchlist produced ~17
   comments over weeks, only 2 authors converting to any inbound.

So a naive "add the leaders" does nothing. T5 = **swap** weak targets for the
cluster leaders **and** give the watchlist a real generation-time priority.

## Settled decisions (from the grill)

| # | Decision |
|---|----------|
| Objective | SWAP (retire dead weight, add better targets); T5 changes *who*, not *how many*. |
| Targets | Cluster leaders as profile-URL watchlist authors. Orgs can't be scraped; org hashtag lanes deferred. |
| Scope | Cluster-first (~10 leaders of the 10 collaboration/implementation orgs). |
| Swap | Drop the 8 hard-zero incumbents (Elgut, Hobbs, Schoenwald, Krishna R.D., Davis, Lafrance, Sims, Hackl); keep Jackie + Nick + the 10 near-zeros; add ~10 cluster leaders. Footprint ~20. |
| Priority mechanism | **Ordering priority** (watchlist-first in the generation sort), NOT a `Total_Score` boost. |
| Where | At **generation** (`read_eligible`, the binding cap). Poster needs no change (see Boundaries). |
| Cap | **None.** Watchlist supply is naturally tiny (~1–2/day) so ordering self-limits; on a rare spike (a conference), letting watchlist take a bigger share IS the intended prioritization, and displaced keyword rows recover as `Not_Queued` backlog next run (within the 21-day `Engage_Before` window). No re-scoring — scoring is once-per-post (dedup). |
| Scope of priority | The **whole** watchlist (incumbents + cluster) gets the ordering priority. |
| Measurement tag | The new cluster leaders carry a **distinct `Discovery_Source`** ("Watchlist Cluster") so their yield is measured separately from incumbents. |
| URLs | Claude drafts candidate profile URLs (org/role cross-check); **Derek verifies every one before any go live** (wrong-person scraping is the one irreversible error). |
| Success gate | After ~2 weeks: cluster cohort's (replies+connections)/comments ≥ the incumbent watchlist rate, plus Derek's fit eyeball. Below → cut. |

## Design

### 1. A distinct lane + Discovery_Source for the cluster cohort
- New lane `PWC` ("profile watchlist — cluster"), identical mechanics to `PW`
  (same actor `harvestapi~linkedin-post-search`, `authorUrls` axis,
  `profileScraperMode:"main"`, `maxPosts:3`), but a separate author-URL list and
  a distinct `Discovery_Source`.
- New constant `DISCOVERY_WATCHLIST_CLUSTER = "Watchlist Cluster"` alongside
  `DISCOVERY_PROFILE_WATCHLIST` (`src/apify_client.py:915`), wired in
  `LANE_DISCOVERY` (`:966-968`).
- Incumbent lane `PW` keeps `"Profile Watchlist"`. The tag is for **measurement
  only** — functionally both are "watchlist" (below).

### 2. One "is this a watchlist source" predicate, two callers
Introduce `WATCHLIST_DISCOVERY_SOURCES = {DISCOVERY_PROFILE_WATCHLIST,
DISCOVERY_WATCHLIST_CLUSTER}`. Both of these must treat a row as watchlist:
- **Scoring rescue** — `action_tier.is_watchlist_source` (`action_tier.py:247`,
  currently keys on the single `V2_WATCHLIST_DISCOVERY_SOURCE`) → recognize the
  set, so cluster authors get the same relaxed watchlist qualification path the
  incumbents do.
- **Generation ordering** (new; below).

### 3. The priority: watchlist-first ordering at generation
`generation.read_eligible` (`src/generation.py:132-153`) currently sorts:
```
eligible.sort(key=lambda r: -int(float(r["Total_Score"] or 0)))   # line 152
```
Change to a **two-part key: watchlist-first, then Total_Score**:
```
eligible.sort(key=lambda r: (0 if is_watchlist(r) else 1,
                             -int(float(r["Total_Score"] or 0))))
```
so all eligible watchlist rows sort ahead of keyword rows, then the existing
`workable[:limit]` slice (`generation.py:1441-1443`) naturally takes them first.
No cap, no `Total_Score` change.

**This is the deliberate override.** The `action_tier` principle ("sourcing,
never priority") stays intact — qualification still carries no sort consequence.
The new priority lives ONLY in `generation`'s ordering, a different locus. Spec
records this as an intentional, narrowly-scoped exception, Derek-approved.

### 4. The swap (scrape config)
- Remove the 8 hard-zero URLs from `PW_AUTHOR_URLS` (`apify_client.py:851-872`)
  and `docs/pw_watchlist_authors_seed.md`.
- Add the ~10 Derek-verified cluster leader URLs to the new `PWC` list + a
  provenance doc. **Gated on Derek's URL verification.**

## Boundaries / non-goals (documented, not bugs)
- **Poster is untouched.** The posting cap (45) sits far above supply and rarely
  binds, so a generation-prioritized watchlist row posts like any other. If the
  posting cap ever became the binding constraint, watchlist would compete there
  too — out of scope for v1; revisit only if posting-cap contention appears.
- **No re-scoring, no added scoring cost.** The change is generation-side only.
- **Displaced keyword rows** recover as `Not_Queued` backlog next run, bounded by
  the 21-day `Engage_Before` window; at the margin the oldest keyword rows age
  out sooner — the intended reallocation.
- **Volume does not rise.** T5 changes *who*, per the B4 constraint.

## Risks
- **Wrong-person scrape** (irreversible) → mitigated by Derek's URL verification gate.
- **A watchlist entry that floods generation** → bounded by the diversity ratchet
  + Derek's first-live-batch review; a spike is self-correcting and intended.
- **Cluster authors may just not post much** (the incumbents barely did) → the
  2-week success gate catches this and cuts.

## Proposed tickets (step 3 preview)
- **T5-1** New `DISCOVERY_WATCHLIST_CLUSTER` + `PWC` lane + `LANE_DISCOVERY` map +
  `WATCHLIST_DISCOVERY_SOURCES` set. (rubric-patcher)
- **T5-2** `action_tier.is_watchlist_source` → recognize the set (both tags).
  Tests + mutation-verify.
- **T5-3** `generation.read_eligible` watchlist-first ordering (whole-watchlist,
  no cap). Tests + mutation-verify; floor raise.
- **T5-4** The swap: drop 8 hard-zeros, add verified cluster URLs to `PWC` +
  provenance doc. (rubric-patcher; **Derek URL-verify gate**)
- **T5-5** Measurement: confirm the yield-by-`Discovery_Source` readout splits
  "Watchlist Cluster" from "Profile Watchlist"; set the 2-week review date + gate.

## Open before build
1. Derek verifies the drafted cluster leader URLs (parallel task, in progress).
2. Derek signs off this spec.
