# T5 tickets — watchlist priority + cluster swap (gated step 3)

Spec: `docs/spec_t5_watchlist_priority.md` (signed off Derek 2026-09-18).
Author list: `docs/pwc_cluster_authors_seed_DRAFT.md` (one per org, 10; URL-verify gated).
All rubric/scrape-config touches route through the **rubric-patcher** skill.
Ship order: T5-1 → T5-2 → T5-3 (mechanism, no live effect) can land first; T5-4
(the live author list) is gated on Derek's URL verification; T5-5 is measurement.

---

## T5-1 — Cluster lane + distinct Discovery_Source
**Goal:** a `PWC` lane and a `"Watchlist Cluster"` tag, so the cohort is scraped
like PW but measured separately.
**Touch-points (`src/apify_client.py`):**
- New constant `DISCOVERY_WATCHLIST_CLUSTER = "Watchlist Cluster"` beside
  `DISCOVERY_PROFILE_WATCHLIST` (~:915).
- New `PWC_AUTHOR_URLS` list (empty until T5-4) + `PWC_LANE` mirroring `PW_LANE`
  (`authorUrls`, `profileScraperMode:"main"`, `maxPosts:3`); add to `LANES`.
- Wire `PWC` → `"Watchlist Cluster"` in `LANE_DISCOVERY` (~:966-968).
- New `WATCHLIST_DISCOVERY_SOURCES = frozenset({DISCOVERY_PROFILE_WATCHLIST,
  DISCOVERY_WATCHLIST_CLUSTER})` for the two callers below.
**Acceptance:** a PWC record carries `Discovery_Source == "Watchlist Cluster"`;
PW unchanged. **Tests:** lane wiring + tag mapping; floor raise.
**Rubric-patcher.**

## T5-2 — Scoring rescue recognizes both watchlist tags
**Goal:** cluster authors get the same relaxed watchlist qualification path
incumbents get.
**Touch-points (`src/action_tier.py`):** `is_watchlist_source` (~:247) →
membership in `WATCHLIST_DISCOVERY_SOURCES` instead of the single
`V2_WATCHLIST_DISCOVERY_SOURCE`.
**Acceptance:** a `"Watchlist Cluster"` row qualifies via the watchlist path
exactly as `"Profile Watchlist"` does; a non-watchlist row is unaffected.
**Tests + mutation-verify:** a cluster row that should rescue does; mutate the
predicate to the old single-value check → the cluster-rescue test fails.

## T5-3 — Generation ordering priority (the mechanism)
**Goal:** watchlist rows generate before keyword rows. **No cap. No Total_Score
change.** This is the deliberate, Derek-approved override of "sourcing, never
priority" — priority lives ONLY in generation's ordering.
**Touch-points (`src/generation.py`):** `read_eligible` sort (~:152) →
two-part key `(0 if is_watchlist(r) else 1, -Total_Score)`, where `is_watchlist`
tests `Discovery_Source in WATCHLIST_DISCOVERY_SOURCES`. The existing
`workable[:limit]` slice (~:1441-1443) then takes watchlist first.
**Acceptance:** with a limit smaller than the eligible pool, every eligible
watchlist row is selected before any keyword row; within each group the existing
Total_Score order holds; displaced keyword rows stay Not_Queued (backlog).
**Tests + mutation-verify:** a low-score watchlist row beats a high-score keyword
row under a binding limit; mutate the key back to score-only → that test fails.
Floor raise. **Comment must cite the spec** as the override's rationale.

## T5-4 — The swap (LIVE author list) — GATED on Derek URL-verify
**Goal:** retire dead weight, add the verified cluster leaders.
**Touch-points:** remove the 8 hard-zero URLs from `PW_AUTHOR_URLS`
(`apify_client.py:851-872`) + `docs/pw_watchlist_authors_seed.md`; populate
`PWC_AUTHOR_URLS` from the ✅-verified rows of
`docs/pwc_cluster_authors_seed_DRAFT.md` and promote it to a clean provenance doc.
**Gate:** does NOT proceed until Derek marks the draft list verified (esp. SETDA
ED; URN-vs-vanity URL form confirmed acceptable by the post-search actor).
**Acceptance:** PW = incumbents minus 8; PWC = the verified ~10; both scrape.
**Rubric-patcher.**

## T5-5 — Measurement + go-live gate
**Goal:** judge the cohort cleanly after ~2 weeks.
**Touch-points:** confirm the yield-by-`Discovery_Source` readout splits
`"Watchlist Cluster"` from `"Profile Watchlist"` (the readout already buckets by
Discovery_Source — verify, don't rebuild). Set the review date.
**Gate (Q8):** cohort (replies+connections)/comments ≥ incumbent watchlist rate,
+ Derek fit eyeball. Below → cut. **First live batch = Derek review.**

---

## Dependency / gate summary
- T5-1 → T5-2 → T5-3: pure mechanism, safe to land + deploy with an EMPTY
  `PWC_AUTHOR_URLS` (no live effect until T5-4 adds authors).
- T5-4: **blocked on Derek URL verification.**
- T5-5: after T5-4 has run ~2 weeks.
- Every mechanism ticket: tests + mutation-verify + floor raise; the override in
  T5-3 is documented, not silent.
