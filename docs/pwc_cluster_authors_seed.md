# Watchlist Cluster — ed-org leaders allow-list (T5-4)

**Status: LIVE.** This is the artifact `apify_client.PWC_AUTHOR_URLS` /
`PWC_LANE` are sourced from. The lane is ACTIVE in `LANES`; records carry
`Discovery_Source = "Watchlist Cluster"` and score on V2 with the watchlist
rescue + generation priority (T5-1..T5-3). Effort: `docs/spec_t5_watchlist_priority.md`,
tracked in org issue #1. (The DRAFT verification workbook is
`docs/pwc_cluster_authors_seed_DRAFT.md`.)

## Scope
One leader per K-12 "collaboration/implementation" org (the cluster Derek flagged
as highest-fit). Chosen because their model depends on members learning from one
another and applying ideas across many schools/districts — the collaboration
problem HuddleUp is built for. Orgs cannot be scraped as entities (the actor has
no company axis), so we target the named *leader* of each.

## The list (8 live — verified current role + slug, 2026-09-18)
Verified against each org's own site / reliable 2026 sources (see the DRAFT
workbook for per-person source URLs). Vanity `/in/` slugs, same form as PW.

| # | Author | Org | Role | URL |
|---|--------|-----|------|-----|
| 1 | Richard Culatta | ISTE+ASCD | CEO | https://www.linkedin.com/in/rculatta |
| 2 | Jean-Claude Brizard | Digital Promise | President & CEO | https://www.linkedin.com/in/jean-claude-brizard-0080a810 |
| 3 | Erin Mote | InnovateEDU | CEO | https://www.linkedin.com/in/erinmote |
| 4 | Demi Edwards | Education Reimagined | CEO & Co-Founder | https://www.linkedin.com/in/demi-edwards-06b4b964 |
| 5 | Amy DelCorvo | NYSCATE | CEO / Executive Director | https://www.linkedin.com/in/amyperrydelcorvo |
| 6 | Joan Wade | AESA | Executive Director | https://www.linkedin.com/in/joan-wade-668b4610 |
| 7 | Tammy Maginity | MACUL | Executive Director | https://www.linkedin.com/in/tammy-maginity-23645351 |
| 8 | Craig Spraggins | VSTE | Executive Director | https://www.linkedin.com/in/craig-spraggins-86b142256 |

- **#8 Spraggins:** the `-86b142256` slug is the VSTE ED. THREE same-name profiles
  exist; `-087890130` (Arlington Public Schools) is the WRONG person — a
  tests_logic.py guard asserts the wrong slug never appears.
- **#2 Brizard:** high confidence (aggregators + 2021 appointment, no contrary
  signal); the one to spot-check if zero-risk is wanted.

## Pending (NOT wired — add later)
- **Frederick Brown — Learning Forward** (current President & CEO; succeeded the
  retired Denise Glyn Borders). Person confirmed, but his LinkedIn `/in/` slug
  could NOT be resolved from a reliable source (the only `/in/brownfrederick` hit
  is a different Frederick Brown). HELD until the slug is confirmed — we do not
  guess a profile URL. Adding him = one line in `PWC_AUTHOR_URLS` + here.
- **SETDA** — DEFERRED. Julia Fallon (prior ED) departed; incumbent Greg Wilson is
  *interim* only, permanent search underway. Add a permanent ED later.

## Measurement / go-live gate (T5-5)
Yield sliced on `Discovery_Source = "Watchlist Cluster"` (distinct from the
incumbent "Profile Watchlist"). After ~2 weeks: cohort (replies+connections)/
comments ≥ the incumbent watchlist rate + Derek's fit eyeball, else cut. First
live batch = Derek review.
