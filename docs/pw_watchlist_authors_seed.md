# Profile Watchlist — curated author allow-list (seed)

**Status: SEED PLACEHOLDER for the #348 PW lane (wired inert).** The reviewed
~20–40 ed-leader allow-list is **T5 / #262's curation deliverable**; this file is
the artifact `apify_client.PW_AUTHOR_URLS` is sourced from, and it holds a
placeholder seed until that curation lands. The lane is commented out of the
active `LANES` list, so nothing here is scraped yet — activation is the T6/#343
human gate.

## What the final list is (from the spec + measurement)

- Source pool: the **19 eligible-producing authors** from #260 + the 2
  measured-eligible private/independent-school heads (Shawn Joseph and one other),
  minus the ~99-per-118 zero-yield authors the broad harvest carries.
- Scope: private/independent-school heads are **in-ICP** under the V2 rubric
  (Derek, 2026-08-23) — the #262 "Derek gate" is dissolved. Do not re-litigate.
- Shape: LinkedIn **profile URLs** (`https://www.linkedin.com/in/<handle>`), one
  per curated author. `_run_profile_scrape` chunks them ≤10 per actor call.

## Seed entries (PLACEHOLDER — replace in T5/#262)

The probe260 scratchpad artifacts that held the resolved profile URLs are gone
(never committed). The reviewed list with real handles is T5's deliverable; the
two placeholders below exist only so the wiring is complete and testable while
the lane is inert. **Do not activate the lane against placeholder URLs.**

- `https://www.linkedin.com/in/PLACEHOLDER-seed-ed-leader-1`
- `https://www.linkedin.com/in/PLACEHOLDER-seed-ed-leader-2`
