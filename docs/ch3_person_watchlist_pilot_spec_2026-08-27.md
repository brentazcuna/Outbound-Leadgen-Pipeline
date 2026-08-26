# Ch3 Person Watchlist (#343) — bounded live pilot SPEC

Step **2 of the five gated steps** (to-spec). Discovery earned it: net-new
MEASURED 2026-08-27 (`ch3_person_watchlist_measurement_result_2026-08-27.md`) —
0/2672 keyword overlap, H5 resolved YES, economics cleared (#260). The one thing
the measurement did NOT settle is **metered net-new eligible/day at scale**; this
pilot converts the 1-day plan-replica signal into that number. Next gate:
`/to-tickets`.

Parent #289 / [[v2-multi-topic-effort]]. Sheet `1B7V9o1SWgZBNl8TsVLvcRPP4qlGW1WJ7auxOtsgT5Rg`.
Scored Posts: C=Post_URL, D=Author_Name.

## Goal (one sentence)

Run a curated ~20–40 ed-leader profile watchlist as a **live scrape lane** into
the real daily cycle — V2-scored on the **metered gate** (not plan-replica),
`Discovery_Source`-stamped, over ≥2wk / ≥50 rows — to measure metered net-new
eligible/day and eligible-per-dollar, additive to the keyword lane.

## Non-goals (explicit)

- NOT the broad 885/123-author harvest. Concentration (19 of 118 authors = all
  eligible) says curated allow-list, `main` mode, continuous. Broad buys ~99
  zero-yield authors per 118.
- NOT a rubric change. The V2 rubric already ratifies private/independent heads
  in-ICP (Derek, 2026-08-23) — the #262 "Derek gate" is DISSOLVED, do not reopen.
- NOT a go-live decision. This measures; the keep/kill call is a later gate on
  the ≥2wk result.
- NOT a keyword-lane touch. Additive only; lane A and V2 keyword lane unchanged.

## Success criteria (the #291 frame)

| # | Metric | Source | Pass signal |
|---|---|---|---|
| M1 | **Metered net-new eligible/day** (primary) | `Discovery_Source=Profile Watchlist` slice, metered ACTION, dedup'd vs keyword queue | materially > 0 and in #260's ~4.3–6.7/day bracket |
| M2 | Net-new share | dedup: PW-eligible rows absent from keyword `Post_URL`/`Author_Name` | confirms ~additive (measured 0/2672 one-shot; hold under load?) |
| M3 | Eligible-per-dollar | `src/pricing.py` cost cells vs PW eligible count | ≤ keyword lane's (~$0.06/elig ceiling from #260) |
| M4 | ACTION-flip stability | rescore control on PW rows | flip rate ≈ keyword lane's ~16.7%, not worse |

Window: **≥2 weeks continuous AND ≥50 PW-lane scored rows**, whichever is later
(#291). n<50 or <14 days = not a finding — the one-day run's error bar is ~1
eligible post; PW rows accrue slowly at ~20–40 authors × depth-3 × 24h.

## Architecture — build changes

Ordered by risk. The first is the only genuinely new mechanism; the rest mirror
existing patterns.

### C1. Profile-URL scrape path (NEW mechanism — highest risk)

Today every lane is keyword-based: `_run_scrape` hard-sets
`payload["searchQueries"] = queries` (`apify_client.py:820`) and the actor is
`harvestapi~linkedin-post-search` (`:40`). The watchlist scrapes by **`authorUrls`**,
same actor, `profileScraperMode: "main"` — the exact input the 2026-08-27 run
validated (H5 YES: full author enrichment → valid F1).

Two things a data-only LANES entry can't express, so this needs code:
- **Input axis swap:** send `authorUrls`, omit `searchQueries` + `authorsIndustryId`.
- **10-cap batching:** the actor caps `authorUrls` at **10**. Curated ~20–40 →
  2–4 batches per cycle; concatenate datasets before dedup/scoring.

Design: a `_run_profile_scrape(author_urls, overrides)` that chunks ≤10, calls the
run/poll loop per batch (reuse the existing retry/poll machinery — do NOT fork
it), unions dataset items. Keep the BASE_INPUT-copy isolation guarantee
(`:819`, tests assert it both ways) — never mutate shared input in place.
Ticket must include a test that batching of N>10 issues ⌈N/10⌉ runs and unions.

### C2. Register the lane (DATA)

- `PW_LANE = ("PW: profile watchlist ed-leaders", <author-url list>, {profileScraperMode:"main", postedLimit:"24h", maxPosts:<depth>})`.
  Author URLs, not queries — main.py's scrape dispatch must route a PW-tagged
  lane through C1 rather than `_run_scrape`. (Cleanest: a lane carries which
  scrape fn it uses, OR main.py branches on `lane_id_of(label)=="PW"`. Pick in
  to-tickets; the branch is control-flow, so it needs a test either way.)
- Add `PW_LANE` to `LANES` (`:671`) as a commentable one-liner — **revert = re-comment
  the line, control-flow-free**, exactly like V2 (`:675`).
- `LANE_RUBRICS["PW"] = RUBRIC_V2` (`:708`). Fail-safe default is V1, so a wiring
  slip can't route PW through an untrusted rubric — keep that property.

### C3. `Discovery_Source` stamp (NEW column — the isolation key)

PW rows score on V2 **just like the keyword V2 lane**, so `Scoring_Rubric_Version`
CANNOT separate them, and `Conversation_Lane` is the keyword-topic taxonomy —
neither slices sourcing. A dedicated column is required for M1/M2. Mirror the
#293 isolation pattern exactly:
- Append `Discovery_Source` to `SCORED_COLUMNS` (`core.py:237–238`) and
  `QUEUE_COLUMNS` — **append-only, at the very end** (every A1 range is derived
  from list order; inserting shifts Comment_Status/Suppression_Reason out from
  under every reader — the P67 failure).
- Values: `"Profile Watchlist"` for PW rows; blank/`"Topic Discovery"` for keyword
  rows (default). Stamp beside where `Conversation_Lane`/`Scoring_Rubric_Version`
  are set on the record.
- Extend the live-sheet headers on **both** tabs and `verify_schemas` — a header
  mismatch halts the poster (Engagement-Log incident, #201). Header edit via MCP
  BEFORE the code that writes the column ships.

### C4. B7 ceiling auto-derivation

`theoretical_max_records()` (`:758`) must include the PW lane:
`+ N_authors × maxPosts_pw`. Derive from config, no literal (the `count:` markers
at `:740–742` are P94-checked — update them, or better, keep the derivation live
so appending an author can't trip B7). Test: adding an author bumps the bound.

## Cost & safety bounds

- **Spend:** measured ~$0.30 for 123 authors × main × 24h one-shot. Curated
  ~20–40 × depth-3 × daily ≈ well under that/cycle. Stays inside the Apify cap —
  and the cap caveat bites: **at the $ cap all supply → 0** (`scrape-zeros-follow-the-query`),
  so PW must not be what tips the cap. Verify against the current V1+V2 envelope
  (~$21–31/mo, #303) before activating.
- **Posting cap unchanged:** PW feeds the SAME queue → same `daily_post_cap` 25 on
  **Brent's testing account**. The cap/`unipile_account_id` pair is untouched;
  PW adds supply, not posting headroom. Cap still binds; nothing to re-decide.
- **B2 breaker:** PW rows post through the same path; a PW post 422 (deleted/
  privated author) is external+permanent, correctly never retried — no new breaker.
- **Actions overage:** does NOT add a workflow (rides the existing daily cycle),
  so no new Actions-minutes burn. But the trial only accrues if `daily_cycle` is
  actually RUNNING — see the V2-trial-not-accumulating open item
  ([[v2-multi-topic-effort]]); PW inherits the same dependency. **Pilot clock
  starts only once cycles are confirmed firing.**

## Curated list (C2 input) — where it comes from

The ~20–40 is #262's curation deliverable, not invented here. Seed = the **19
eligible-producing authors** from #260 + the 2 measured-eligible (Shawn Joseph,
Brian Graham) + named substantive supts/heads (Lundström, Nick Angel, Wright
Sims, Hackl). Source URLs: #259 comment (123 `/sales/lead/` → public profile
URLs). Curation rule: substantive posters (F2/F4-clearing), drop the ~99
zero-yield. Final list lands as a reviewed artifact referenced by `PW_LANE`.

## Open decisions (for to-tickets / Brent)

1. **Scrape depth** `maxPosts_pw`: propose **3** (matches V2 cost-fit #309). Lower
   depth = cheaper, but per-author supply already thin; 3 balances.
2. **Lane routing mechanism** (C2): lane-carries-scrape-fn vs main.py branch on
   lane id. Recommend lane-carries-fn (keeps main.py control flow lane-agnostic,
   the LANES-as-DATA principle). Decide in to-tickets.
3. **`Discovery_Source` default value** on keyword rows: blank vs `"Topic Discovery"`.
   Recommend explicit `"Topic Discovery"` (legible slices, no NULL ambiguity).
4. **Author-URL freshness:** the list is static for the pilot; refresh cadence is
   a post-pilot concern, out of scope.

## Ticketable units (preview of step 3)

- T1: `_run_profile_scrape` + batching (C1) — the risk unit, TDD the batching.
- T2: `PW_LANE` + routing + `LANE_RUBRICS` (C2).
- T3: `Discovery_Source` column across schema/queue/verify_schemas + stamp (C3);
  live-header MCP edit as a paired manual step.
- T4: B7 derivation + `count:` guard (C4).
- T5: curated list artifact (depends on #262 curation).
- T6: activation + `#291` measurement view (census slice by `Discovery_Source`).

T1–T4 are pure-code (TDD-able, the dev-loop-eligible shape). T5 is a data/scope
task. T6 is activation — the human gate before the clock starts.

## Exit / kill

Revert = re-comment the `PW_LANE,` line in `LANES` (one line, no control-flow
change), same as the V2 arm. The `Discovery_Source` column and `_run_profile_scrape`
stay (inert, harmless) — no schema rollback needed. Keep/kill decided on the
≥2wk M1–M4 read, not before.
