# HuddleUp Pipeline Field Map
**Last synced:** 2026-08-27

## PATCH LOG

| Patch | Date | Description |
|---|---|---|
| v1.0 | 2026-06-29 | Initial version |
| v1.1 | 2026-07-13 | Post_Text write contract made explicit after root-causing the gist-in-sheet bug: the sheet must receive raw Apify `content`, never the scoring pass's 400-char string or any summary. Added null-content guard. Confirmed empirically (live actor run 2026-07-13) that `content` returns full untruncated post text. |
| v1.2 | 2026-07-19 | ENGAGE_BEFORE changed from SCRAPE_DATE + 2 calendar days to POST_DATE + 21 calendar days — universal 3-week window for scraping and comment eligibility, per Derek. Set 2026-07-19 per Derek: may tighten to 2 weeks later as this becomes a recurring automation. |
| v1.3 | 2026-07-22 | **Date_Added appended to Comment_Review_Queue (col Y, 24→25 cols)** per Derek's request. Semantics: the date the queue row was CREATED (generation time, ET date), NOT the post's Scrape_Date — backlog and manually-reset rows generate days after scraping, and conflating the two would misdate them. Written by `_plan_queue_rows` at append; all four queue readers widened A2:X→A2:Y; `verify_header` now requires the 25-col header. One-time backfill of Queue_ID 1–71 from Run_Log generation dates (6–37: 2026-07-20; 38–52: 2026-07-21; 53–71: 2026-07-22; 1–5 are chat-era calibration rows with no Run_Log record — backfilled "pre-2026-07-19" rather than a fabricated date). Old 24-cell rows read safely under the 25-col schema (`rows_to_dicts` pads). Derek's companion ask — "Post Date once live" — already exists as `Posted_At` (col V), poster-written. |
| v1.4 | 2026-07-22 | **Competitor suppression REMOVED entirely (Derek's decision, full code removal chosen over config-empty).** `Comment_Status` loses a writable value: `Suppressed_Competitor` is RETIRED — no code path writes it anymore; historical Scored Posts rows retain it and `read_eligible` never admits it, so the constant stays in core.py marked retired. Deleted: `apply_competitor_suppression` (scoring), `Config.competitor_terms` (config), `COMPETITOR_ALIASES` (core). The Config tab `competitor_list` key is now ignored (cell cleared at deploy). Run_Log column N (`Suppressed_Competitor`) keeps its position, reported as literal 0, so the append mapping never shifts. Consequences accepted at sign-off: competitor authors score and flow normally, can reach the queue, and — once Phase B raises the cap — get public comments; the per-author weekly cap still limits each to 1/week. Companion sheet ops: still-eligible `Suppressed_Competitor` rows manually reset to `Not_Queued` (TRIAGE-logged), out-of-window rows left as history. |
| v1.5 | 2026-08-04 | **Mapping table now distinguishes rubric inputs from sheet-only columns, and the split is mechanically enforced.** **Gap identified:** the `## Apify field → Rubric field` table listed `AUTHOR_LOCATION`, `POST_URL` and `QUERY` identically to genuine rubric inputs, but none of the three has ever reached the scoring prompt — `src/scoring.py:_post_block` emits 12 keys and none of them is among these. Only the `type` row was hand-annotated as internal. Triggering case: **Patch 8's non-US geography auto-skip.** That rule tells the model to skip when "author or org is based outside the US" — and per the Patch 47 blast-radius report it genuinely fires (Esther Ekemezie, Kekereowo Omowunmi, Nicolle Dupree "remain auto-skipped on the independent non-US geography rule"). The model performs that auto-skip by inferring geography from names and post text, while `author.location.parsed.countryCode` — an exact country code this pipeline already scrapes and writes to Scored Posts column G — is withheld from it. A reader of this file could not have detected that, because the table presented the field as a rubric input. **Resolution:** unmarked rows are rubric inputs; `[sheet-only]` rows reach the sheet and never the scoring prompt; a legend under the heading states the convention and names the enforcing check. New `src.surface_preflight.check_scoring_input_contract()` asserts exact set equality on two legs — the rubric's own `**Input format:**` fenced block vs. what `_post_block` emits, and this table's unmarked rows vs. that same emitted set minus `POST_NUMBER`/`SCRAPE_TIME` (orchestrator-synthesized, no Apify source row). Emitted keys are obtained by CALLING `_post_block`, not by regexing its body, so the check cannot drift from what is actually sent. **Rejected alternative:** deleting the three rows outright — they are real mappings that produce real sheet columns, and deleting them would trade a misleading table for an incomplete one. **Verified blast radius — class 1, codifies existing practice: no rescore needed.** Nothing the scoring model receives changes; this patch only makes the existing contract checkable. Preflight returns the same two long-standing baseline problems, unchanged, and `KNOWN_SURFACE_PROBLEMS` was NOT touched. Mutation-verified: removing the `[sheet-only]` marker from the `AUTHOR_LOCATION` row fails two named tests. **Withholding the country code from the prompt is NOT fixed here** — that is a deliberate follow-up, and this patch is what will force the rubric and this table to move together when it lands. **Deployed:** code + docs only, live-verified 2026-08-04 by running the preflight and the full offline suite; no pipeline behavior change to verify against a live run. |
| v1.6 | 2026-08-05 | **Three measured-false claims in this document corrected; `AUTHOR_CURRENT_COMPANY` now actually populates.** **Gap identified:** (a) the mapping table gave the source path as `author.experience.companyName`, but `experience` is a **LIST**, so `_dig` bailed on the first hop and the field read `""` on **100% of every row this pipeline has ever scored**; (b) the "Known gaps" section blamed the scraper — *"frequently null or missing from the toon output"* — which sent every previous reader looking in the wrong place; (c) the Patch 18 override claimed scoring "happens in-context, not via API. No batch limit", which was true of the chat-era pipeline and false of this one — `src/scoring.py` has batched to the Messages API at `BATCH_SIZE = 12` throughout, and its own docstring said so. Triggering case: the whole 383-row dataset. **Resolution:** source path corrected to `author.experience[0].companyName` and flagged as a list; the Known-gaps entry replaced with the measurement (**99.0% recoverable** across dataset `ZCnLAn19TGz0qr1Gc`, with the genuine residue being **4 rows / 1.0%** that carry no `experience` array at all); the Patch 18 override marked RETIRED with the code named as the authority. `map_record` now sources its seven author fields from `src/author_profile.py` rather than `_dig`. **Rejected alternative:** teach `_dig` to index into lists. Rejected — "which element" is a LinkedIn-career domain rule with no business inside a generic dict walker used by nine other call sites; it would move the complexity rather than concentrate it. **Verified blast radius — class 3, and the measurement is the point.** Two re-scores of 60 posts against the free production baseline (runs `30907366409`, `30925024338`) returned −1 and −4 eligible; a stability sweep (`30925956606`) then measured the noise floor at **sd ≈ 2.25 on 60 rows**, putting both inside it (0.44σ, 1.78σ). **So the effect is below what the measurement can resolve — which excludes a large effect but is NOT the same as zero.** Ship for correctness, never for throughput. Qualitatively the fix is a clear win: the private-school auto-skip fires on rows it should and costs zero eligible supply, and Patch 43's consultant gate finally sees real company names. Full write-up in `docs/architecture_review_measurements.md` §4 and §10 item 4. **No scoring-rubric change ships with this** — the prompt's key set is unchanged at 12, so `check_scoring_input_contract` needed no update; `AUTHOR_LOCATION` and `AUTHOR_CONCURRENT_COMPANIES` stay `[sheet-only]`/unsent until the rubric rules that govern them ship alongside them. **Deployed:** code + docs, live-verified 2026-08-05 by running `map_record` over all 383 production rows (company 99.0%, headline 97.7%, location 100%, key set unchanged at 15) and the full offline suite; the next daily cycle is the first to score with the field populated. |
| v1.7 | 2026-08-05 | **`AUTHOR_LOCATION`, `AUTHOR_CONCURRENT_COMPANIES` and `AUTHOR_DATA_GAPS` now reach the scoring prompt — the shipment v1.6 said was still pending.** **Gap identified:** v1.6 shipped `AUTHOR_CURRENT_COMPANY` populating correctly but left the prompt's key set unchanged at 12, explicitly noting "`AUTHOR_LOCATION` and `AUTHOR_CONCURRENT_COMPANIES` stay `[sheet-only]`/unsent until the rubric rules that govern them ship alongside them." This is that shipment: `src/apify_client.py:map_record` now seeds `AUTHOR_CONCURRENT_COMPANIES` and `AUTHOR_DATA_GAPS` in its initial `record` dict (they used to be dropped by the `if key in record` guard), `src/scoring.py:_post_block` now emits all three new fields, and the scoring rubric (Patches 52/53/54) states the rules governing them. **Resolution:** removed the `[sheet-only]` marker from the `AUTHOR_LOCATION` row (it is now a genuine rubric input) and added two new unmarked rows for `AUTHOR_CONCURRENT_COMPANIES` and `AUTHOR_DATA_GAPS`, sourced from `author.experience[1:]` via `src/author_profile.py`'s `build()` — not a single Apify field, so the source column names the real derivation rather than a fake dotted path. **Rejected alternative:** none — this is a companion, mechanical shipment of what v1.6 already flagged as pending; there was nothing to design here. **Verified blast radius — class 3, same measurement as v1.6/Patch 52-54: the plumbing effect (−4 eligible / 60 rows, 1.78σ, inside the measured noise floor) is measured; the new judgment (Patch 52's geography rule, Patch 54's concurrent-employer conflict) is NOT measured by that run, because it was sent with no governing rubric text at the time.** `check_scoring_input_contract` now requires exact 15-key parity across `_post_block`, the rubric's Input format block, and this table's unmarked rows — mutation-verified. **Deployed:** documentation + code only — NOT deployed to production scoring. Measured separately by Brent via a dedicated `rescore-sample.yml` dispatch before this contract scores a live batch. |
| v1.8 | 2026-08-09 | **`QUERY`'s `[sheet-only]` marker was aspirational, not true — it reached no sheet. P80 made it true; this records what the column actually contains.** **Gap identified:** v1.5 introduced the `[sheet-only]` convention meaning "written to the Scored Posts sheet, never sent to the scoring prompt", and applied it to `AUTHOR_LOCATION`, `POST_URL` and `QUERY`. It was correct for the first two. For `QUERY` it was **false in the other direction**: there was no `Query` column in `SCORED_POSTS_COLUMNS` and `assemble_row` never read the key, so `map_record`'s `QUERY` value was computed and silently discarded on every row this pipeline has ever scraped — reaching neither the sheet nor `_post_block`. Triggering case: the keyword-effectiveness study (2026-08-09), which set out to ask which of the 22 code-67 queries produced qualified posts and found the question **unanswerable from stored data**, because the field that would have answered it was being thrown away. That cost a $4.40 per-query Apify sweep to reconstruct what the pipeline could have been recording for free. **Resolution:** P80 appended `Query` to `SCORED_POSTS_COLUMNS` (column AA) and wired `assemble_row` to copy the key through, so `[sheet-only]` is now accurate. This row now also states what the cell CONTAINS, which is not simply "the query that matched": (a) `scoring.dedup()` Layer 1 accumulates every cross-query duplicate's `QUERY` onto the surviving row, so the cell may be a **semicolon-joined, sorted, deduplicated list** when several queries matched one post — sorted so the same set always renders identically and the sheet stays diffable; (b) it may **rarely** hold the lane-fallback marker `lane:<id> (unattributed, <n> queries)` written by `src/main.py`, which fires only when the actor omits `query.search`. **The rarity is measured, not assumed:** `item["query"]["search"]` was populated on **383 of 383 rows** in production dataset `ZCnLAn19TGz0qr1Gc` (run `31296918242`, 2026-08-09 05:43 UTC). **Rejected alternatives:** (1) `[sheet-only, column AA]` — the form proposed in `docs/PENDING_field_map_query_patch.md`, **rejected because it would have broken the preflight**: `check_scoring_input_contract` tests for the exact substring `[sheet-only]`, which `[sheet-only, column AA]` does not contain, so the row would have been reclassified as a rubric input and the check would have failed claiming field_map declares a key `_post_block` never emits. The column number goes after the marker, never inside it. (2) Passing the full 15-query list as `map_record`'s fallback instead of a lane marker — rejected: it would look like real per-post attribution while being none, which is worse than an honest "unknown which". **Verified blast radius — class 1, codifies existing practice: no rescore needed.** Nothing the scoring model receives changes; `QUERY` was never a rubric input and still is not, the emitted key set is unchanged at 15, and the unmarked-row set this table contributes to `check_scoring_input_contract` is untouched because the row keeps its marker. Preflight returns the same two long-standing baseline entries and `KNOWN_SURFACE_PROBLEMS` was NOT touched. **Deployed:** documentation only — the code half (P80) shipped separately at master `dd42883` and the live `AA1` header was added by hand 2026-08-09 (grid widened 26→27 first; a bare cell write fails with "exceeds grid limits" — see `docs/P80_deploy_order.md`). **NOT live-verified:** no daily cycle has yet written a `Query` value. Read column AA on the next cycle before treating the multi-query join or the fallback rarity as confirmed in production. |
| v1.9 | 2026-08-27 | **Geography now reads the RAW `location.countryCode`, not the mis-firing `parsed` sub-object (#354 Defect 1).** **Gap identified:** `author_profile.build()` filled `AUTHOR_LOCATION` from `location.parsed.countryCode`, a geocode that can be wrong while the sibling raw `location.countryCode` is right. Triggering case: **Craig Davis** (`/in/craig-davis-55631b12`, Head of School, International School of Vancouver) on the 2026-08-27 `main`-mode validation scrape (dataset `w9t61NvjFAEKnY4hf`) — raw `CA` (correct), `parsed` `SV` (El Salvador). `action_tier.v2_geo_verdict` drops any present code outside {US, CA}, so parsed's `SV` wrongly GEO_DROP'd him → silent eligible-supply loss, recurring on any profile the geocoder fumbles. **Resolution:** `build()` prefers `location.countryCode` (raw ISO code) and falls back to `parsed.countryCode` only when raw is absent/blank. Raw was correct on all 20 validation handles and specifically right where parsed was wrong, so it is strictly better. **Blank→GEO_UNKNOWN preserved** — neither code present still yields `""` + `GAP_NO_COUNTRY` (default-CLOSED: a blank is never a spurious allow). **Rejected alternative:** cross-checking raw vs parsed and flagging disagreements — no consumer for the flag, and raw is unambiguously the better single source; a proxy with no appeal path is just noise. **Verified blast radius — class 3 (can change ACTION on affected rows), but strictly toward correctness:** the only rows that move are mis-geocoded non-US/CA parses that were being wrongly dropped; Craig Davis flips GEO_DROP→GEO_ALLOW. No row that was correctly US/CA changes (raw==parsed everywhere in both validation datasets). Effect measured only on the 20-handle validation set — the PW lane is still inert; the first live PW cycle is where this scores. **Deployed:** code + docs, mutation-verified in `tests_logic.py` (reverting to `parsed` fails the named Craig Davis test); NOT live-verified — no PW cycle has run. |
| v1.10 | 2026-08-27 | **Profile-lane items now filtered to the target's OWN posts; org-page + reshare items dropped (#354 Defect 2).** **Gap identified:** an `authorUrls` (profile) scrape returns more than the person's own posts — **org-page posts** (`author.type=="company"`: Prince George's County Public Schools, Landmark Outreach, Consulate General of France, Chesapeake Bay Academy, International Schools Services) and **reshares** the actor attributes to the ORIGINAL author, not the watchlisted person (Mara Huber under Brian Graham; Patrick Hurworth/UK under Amy Foley; Bakkegard under Cinde Lock; Helfant + Stinehart under Sarah Sims). `map_record` read `item["author"]` verbatim, so on a PERSON watchlist this comments on the wrong author (sometimes the wrong geography, e.g. Hurworth UK), treats a school's page as the head's voice, and pollutes net-new/dedup + eligible-rate stats. Measured on the 2026-08-27 validation datasets `LNgu3XIgttdA1BHwr` + `w9t61NvjFAEKnY4hf`. **Resolution:** new `apify_client.is_own_profile_post(item)` keeps an item only when `author.publicIdentifier` matches the handle in `query.targetUrl` (present on every profile item). Org posts (null/company id) and reshares (a different id) both fail the one match, so a single filter drops both — cleaner than special-casing `type=="company"` + `repostedBy` separately. `main.py`'s lane loop applies it before `map_record` and surfaces an off-target drop count in Notes. **FAIL-OPEN:** an item with no derivable target handle is kept — that covers every keyword-lane item (no `query.targetUrl`, so this is a no-op there) and degrades a URL-format change to "keep" rather than a silent supply collapse; it only DROPS on a positively-named mismatch. **Rejected alternative:** special-casing `type=="company"` and `repostedBy` as two checks — the handle match subsumes both and cannot miss a new org/reshare shape. **Verified blast radius — class 3 (changes what posts):** on a person watchlist these items should never have produced comments; dropping them removes wrong-author supply, it does not remove eligible own-author supply. Note: this correctly zeroes **Krishna R.D.** (`/in/krishna-r-d-794a7811`), whose in-window content was entirely org reposts — flag for possible drop from the 20 during the pilot. **Deployed:** code + docs, mutation-verified in `tests_logic.py` (reshare/org/keyword-noop cases); NOT live-verified — no PW cycle has run. |
| — | 2026-07-20 | **Manual data backfill (not a rubric/code patch):** Engage_Before backfilled to POST_DATE+21 days on 2026-07-20 to align existing rows with Patch 50 (ratified 2026-07-19). Does not confirm the live scrape cycle is applying Patch 50 correctly — verify separately. Scope: all 64 ACTION-eligible (Engage/Usually Engage, Actioned≠TRUE, Comment_Status blank/Not_Queued) rows in Scored Posts as of 2026-07-20, both the 21 "fresh" rows and the 43-row pre-Patch-50 backlog. All 64 values changed. Result: 46 of 64 now fall inside the 21-day window from 2026-07-20, 18 remain outside (their POST_DATE was already >21 days old, so even the new formula doesn't bring them back into eligibility). |

---

Bridges Apify output → Rubric input fields

## Apify field → Rubric field

Unmarked rows are rubric inputs — they are part of the field set sent to the
scoring prompt. `[sheet-only]` rows are written to the Scored Posts sheet but
never reach the scoring prompt. `src.surface_preflight.check_scoring_input_contract`
enforces this split against what `src/scoring.py:_post_block` actually emits.

author.name                        → AUTHOR_NAME
author.headline                    → AUTHOR_HEADLINE
author.followerCount               → AUTHOR_FOLLOWERS
author.linkedinUrl                 → AUTHOR_LINKEDIN_URL
author.type                        → ORG_ACCOUNT (company=True, profile=False)
author.location.countryCode (RAW; falls back to author.location.parsed.countryCode) → AUTHOR_LOCATION   [Patch 52 — governed by the AUTHOR_LOCATION note under Auto-Skip Rules; v1.9 — raw preferred over parsed, see below]
author.experience[0].companyName   → AUTHOR_CURRENT_COMPANY   ⚠️ `experience` is a LIST — see v1.6
author.experience[1:] (via src/author_profile.py build()) → AUTHOR_CONCURRENT_COMPANIES   [Patch 54] comma-joined, deduplicated OTHER current (endDate.text == "Present") company names, primary excluded
author.experience + author.headline + author.location (via src/author_profile.py build()) → AUTHOR_DATA_GAPS   [Patch 53] semicolon-joined fixed GAP_* vocabulary strings that fired for this author, or "none"
content                            → POST_TEXT   ⚠️ see "POST_TEXT write contract" below — sheet gets RAW content, not the scoring string
postedAt.date                      → POST_DATE
engagement.likes                   → POST_LIKES_COUNT
engagement.comments                → POST_COMMENTS_COUNT
linkedinUrl                        → POST_URL  [sheet-only]
query.search                       → QUERY  [sheet-only] ⚠️ see v1.8 — Scored Posts column AA as of P80. Populated by the actor on 100% of rows (383/383, measured 2026-08-09). May hold a SEMICOLON-JOINED, SORTED, DEDUPLICATED list of several queries; RARELY holds the lane-fallback marker `lane:<id> (unattributed, <n> queries)`
type                               → (internal, not passed to rubric)

## POST_TEXT write contract [v1.1 — READ THIS]

`content` feeds TWO different consumers, and they must stay separate:

1. **Scoring pass** gets a 400-character truncation of `content` (the
   `[...]` cut described in the project-instructions PARSING step). This
   exists only to protect scoring-context budget. It NEVER leaves the
   scoring step.
2. **Sheet write** gets the RAW, UNTRUNCATED `content` string for that
   record (capped only at the 5,000-char sheet ceiling). Pull it from the
   original Apify record, matched by Post_URL / row order — NOT from
   whatever compressed or summarized version the scoring pass was working
   with.

**Root cause this prevents:** the Scored Posts sheet was found holding
editorialized gists (e.g. `"Here's a number... [Post about the 4th-grade
reading cliff, addressed to administrators]"`) instead of full posts. That
string is neither the full text nor a clean 400-char cut — it's the
scoring pass's compressed working representation, written to the sheet by
mistake. Comment generation then ran on gists, producing comments aimed at
a summary rather than the real post. The two variables above got collapsed
into one at write time. Keep them separate: **scoring reads the short
string; the sheet stores raw `content`.**

Verification (do this every run, cheap): after the write, spot-check that
at least one Post_Text cell contains more than 400 characters and does NOT
contain a hand-written bracketed summary like `[Post about ...]`. If every
cell is ≤400 chars or contains bracket-summaries, the write pulled the
wrong variable — abort and re-map to raw `content`.

## Null / empty content guard [v1.1]

`content` can be `null` (confirmed live: image-only posts, some reposts,
and link-only shares return null content even when the post exists). When
`content` is null or empty:
- Do NOT write the literal string "null" or a blank into Post_Text.
- Set Post_Text to "" AND set Auto_Skip_Triggered = Yes with
  Auto_Skip_Reason = "Null post content — no text to score or comment on".
- A post with no text body cannot be scored on substance (F3) or commented
  on, so it should not occupy an Engage/Usually-Engage slot. Skip it for
  audit-trail purposes rather than scoring it on empty text.

## Known gaps from this scraper

AUTHOR_CURRENT_COMPANY: **this entry was wrong and is corrected at v1.6.**
It claimed the field is "frequently null or missing from the toon output."
Measured 2026-08-04 over all 383 rows of production dataset
`ZCnLAn19TGz0qr1Gc`: a company name is recoverable on **99.0%** of rows. The
field read blank on ~100% of scored rows only because `_dig` walked
`author.experience` as a dict when it is a **list** — a code defect, not a
gap in the scraper. Fixed; `src/author_profile.py` now reads it.

The genuine residue is small: **4 rows (1.0%)** carry no `experience` array at
all. Those are the only ones where the rubric's `ICP_Unverified` fallback is
doing what this section originally described.

CONTENT FIELD NAME: the harvestapi output field is `content` (confirmed
via live run 2026-07-13). Do not confuse with `article.description` or
`header.text`, which are separate fields for newsletter/repost headers and
are NOT the post body. Map only `content` → POST_TEXT.

## Patch 18 batch size — this override is RETIRED [v1.6]

Patch 18 in the rubric sets a 10–15 post batch limit for API calls. This
section used to say the limit "does NOT apply in this pipeline — scoring
happens in-context, not via API. No batch limit on scoring."

**That was true of the chat-era pipeline and is false of this one.** Scoring is
an API call: `src/scoring.py:score_batch()` sends batches to the Messages API,
and that file's own module docstring has said so all along — *"Patch 18 batch
limit (12/call) applies: this is API scoring, exactly the case the patch was
written for. The field_map override covered in-context scoring only."*

**The code is right and this document was wrong.** The live limit is
`BATCH_SIZE = 12` in `src/scoring.py`. Two surfaces disagreed for months with
no check between them; the code annotated the contradiction rather than
resolving it, which is why it survived.

## SCRAPE_TIME source
Use the Apify run result's finishedAt field (ISO timestamp).
Not the current time. Not the startedAt field.

## ENGAGE_BEFORE
POST_DATE + 21 calendar days (date only, no time). [v1.2]
Set 2026-07-19 per Derek: 3-week universal window for scraping and response
eligibility, may tighten to 2 weeks later as this becomes a recurring
automation.
Example: post dated 2026-07-03 → Engage_Before = 2026-07-24.
