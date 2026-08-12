# Scrape-stage planning — reading index

**Assembled 2026-08-12.** This is a **map, not a plan**. It exists so the next
planning session opens the right documents in the right order instead of
re-deriving what is already measured. It makes no proposal and changes nothing.

Every status below is copied from the document's own header, with the date that
document stamped on itself. **Where a number appears here it is a pointer, not a
fresh measurement** — re-read the source before quoting it.

---

## 0. Read first, always

| Doc | Why |
|---|---|
| [`scrape_stage_guide.md`](scrape_stage_guide.md) | **The standing guide. Read before changing the schedule, the window, the query list, the actor, or adding a lane.** Undated on purpose — it is a reference, not a snapshot, and every claim inside carries its own measured clock time. Records which alternative sources are CLOSED and why, the rule against editing the query list on single observations, and that the 24h window is ROLLING and does not self-heal. |

Everything else in this index is downstream of that file.

---

## 1. The new material this index was created for

| Doc | Status | What it gives the planning |
|---|---|---|
| [`linkedin_keyword_research_k12_literacy_2026-08-12.md`](linkedin_keyword_research_k12_literacy_2026-08-12.md) | **Researched 2026-08-12. NOT measured.** Desk research only — no Apify run, no billed call, no config edit. | A source-cited candidate pool for lane A: SoR/phonics/structured literacy, MTSS, implementation-stage language, LETRS, Lexia + named programs, coaching/PD-after-training, hashtags, state mandates. **§2 is the part to read first** — it cross-references the 18 live queries, the 26 measured candidates, the P81/P83/P84 cuts, the "do not bother" list, and arms F/R as proposed-but-never-run, so nothing gets re-presented as new. §4 (LETRS internal vocabulary) is the one arm with no prior coverage. §10 is anti-patterns; §11 is what could not be verified. |

**Its own stated caveat, carried here so it is not lost:** these are hypotheses
with citations, not yield. §12 sets out what testing them would involve.

---

## 2. Measured evidence — the load-bearing floor

Anything proposing a query-list change argues against these.

| Doc | Status | Hook |
|---|---|---|
| [`keyword_effectiveness_2026-08-09.md`](keyword_effectiveness_2026-08-09.md) | **Measured 2026-08-09 05:43 UTC**, run `31296918242`. 22 Apify runs, one keyword each, ~$4.40. | The 22 code-67 queries scored against 1,582 keyed rows. Zero runs failed, **so every zero is a real zero, not an error.** Has a CORRECTION and a Confounds section — read both. |
| [`keyword_candidates_measured_2026-08-11.md`](keyword_candidates_measured_2026-08-11.md) | **Measured 2026-08-11 ~04:50 UTC**, run `31459474416`. arms S+P, 26 keywords. | The measured companion to the 08-11 research. **Read "Run-to-run volatility" at the bottom before quoting any per-keyword number** — an identical run an hour later disagreed. |
| [`architecture_review_measurements.md`](architecture_review_measurements.md) | **Measured 2026-08-04.** | The whole funnel. Headline: eligible supply ~11/day against ~25/day posting capacity — **supply, not pacing or caps, is the binding constraint.** Read before proposing any throughput change. |
| [`geography_audit_bounded_2026-08-06.md`](geography_audit_bounded_2026-08-06.md) | **Measured 2026-08-06.** | The Non-US auto-skip firing at 0/53 false positives across two eras. **Now partly superseded as policy — see §5 below — but its method and its `AUTHOR_LOCATION` finding still stand.** |

---

## 3. Researched hypotheses — citations, not yield

| Doc | Status | Hook |
|---|---|---|
| [`keyword_candidates_research_2026-08-11.md`](keyword_candidates_research_2026-08-11.md) | **Written 2026-08-11.** Desk research. | The proposal the 08-11 measurement tested. Its "Do not bother" list is cross-referenced by §2d of the new research doc. |
| [`research_linkedin_post_sourcing_2026-08-11.md`](research_linkedin_post_sourcing_2026-08-11.md) | **Written 2026-08-11.** Desk research, every external claim carries a URL and a read date. | Sourcing at scale — the primary-source study behind the supply plan. |
| [`apify_capability_map.md`](apify_capability_map.md) | **Written 2026-08-04.** Nothing built or changed. | The actor/API surface, so a review argues about design rather than re-deriving the API. Companion: [`unipile_capability_map.md`](unipile_capability_map.md). |

---

## 4. Plans — what has already been tried, and how it ended

**Read these before proposing anything adjacent; two of the three closed with a
negative result that is easy to re-propose by accident.**

| Doc | Status | Outcome |
|---|---|---|
| [`scrape_supply_plan_2026-08-11.md`](scrape_supply_plan_2026-08-11.md) | **v3. Reviewed twice, both rounds applied. B2a HAS RUN AND PASSED (~$0.015).** No config change; production untouched. | The live improvement plan. Its v1 had five blocking findings upheld — three were the plan violating rules it had itself stated. |
| [`actor_test_and_recycle_plan_2026-08-12.md`](actor_test_and_recycle_plan_2026-08-12.md) | **EXECUTED AND STOPPED AT S0. Both candidate actors FAIL.** $0.08981 spent against a $2 ceiling. | New-actor evaluation — closed negative. §7 records where v1's design was contradicted by architecture review and was wrong. |
| [`lane_b_resa_isd_plan_2026-08-10.md`](lane_b_resa_isd_plan_2026-08-10.md) | **Phases 0–4 HAVE RUN. Measured 2026-08-10.** ~$0.62 total (~$0.21 Apify + ~$0.41 Anthropic). | Lane B RESA/ISD. **Measured and REJECTED — sourcing works, the supply is junk.** §1 records what v1 got wrong. |

---

## 5. ⚠️ Changed 2026-08-12 — this planning must account for it

Two scoring rules moved **today**, after most of the documents above were
written. Both change what supply is worth sourcing, and neither is reflected in
the older docs.

- **Patch 56 — geography widened to US + Canada + UK + Australia.** In-scope
  `AUTHOR_LOCATION` codes are now `US`, `CA`, `GB`, `AU` (the UK is `GB`, never
  `UK`). A CA/GB/AU author is no longer auto-skipped on geography.
  - **The new research doc's §10 anti-patterns is now partly stale**: it flags
    non-US authors as noise, which was correct when written that morning and is
    no longer true for those three countries.
  - Sizing pointer only: Patch 52's census of 383 scraped authors (2026-08-04)
    found GB 28, AU 13, CA 3 = **44 rows, 11.5%**. That is a ceiling on the
    population touched, **not a yield** — Patch 9 still caps non-US-oriented
    content at F2 = 14.
  - UK/CA/AU keyword vocabulary is **not covered anywhere in this index.** The
    research doc is US-only by construction (state DOEs, US mandates). If the
    widening is meant to produce supply, that is an open sourcing question.
- **Patch 57 — the private-school auto-skip was removed entirely**, settling
  Derek's 7/5/26 note. Private/independent/religious/parochial authors are now
  scored like anyone else. Sized at ~5–10 rows across 1,315 — **a correctness
  change, not a supply lever; do not cite it as one.**

Both patches are **documentation-only and NOT deployed**, and **no rescore has
been run for either.** Neither has decided a live batch yet.

---

## 6. Tooling

| Script | Use | Cost |
|---|---|---|
| `measure_keyword_candidates.py` | Runs candidate arms; produced `keyword_candidates_measured_2026-08-11.md`. Honours a `KEYWORD_CANDIDATES_QUERIES` override. | **Billed Apify** |
| `keyword_yield.py` | Yield analysis over scored rows. | free |
| `scrape_probe.py` | Scrape-side probing. | **Billed Apify** |
| `rescore_sample.py` | Stratified rescore. Its `private_school_keyword` stratum is **frozen deliberately** — post-Patch-57 it selects the rows the deleted rule *would* have skipped, which is the population a Patch 57 blast-radius rescore must examine. | **Billed Anthropic** |

**`probe_generation.py` and `test_stem_ablation.py` make live billed calls —
never run either to "check something quickly."**

---

## 7. Open threads a planning session should decide

1. **Two rescores are owed and unrun** — Patch 56 (needs a CONTROL arm; scoring
   flips ACTION on 4 of 12 rows at identical input) and Patch 57. Both billed.
2. **Does the geography widening get a sourcing arm at all**, or does it just
   let existing queries return more? No UK/CA/AU query vocabulary exists yet.
3. **The LETRS arm (§4 of the new research doc) is untested** and carries a
   named risk: unit-level posts may be exactly the `Personal announcement`
   auto-skip genre, so the strings could match perfectly and still yield zero
   eligible — the trap `career pathways students` already fell into.
4. **Hashtag volumes are unverified.** LinkedIn's hashtag pages return a login
   wall and LinkedIn documents no hashtag-search behaviour. Any hashtag plan is
   working blind on volume.
5. **The Scoring Rubric Cheat Sheet tab is stale** and has no parity check.
   Human handoff; it cannot be fixed from the repo.

---

## 8. Adjacent — read only if the planning turns that way

[`derek_update_2026-08-09_keyword_effectiveness.md`](derek_update_2026-08-09_keyword_effectiveness.md) ·
[`derek_update_2026-08-08_sourcing_and_scoring.md`](derek_update_2026-08-08_sourcing_and_scoring.md) — what Derek has already been told, so an update does not contradict a prior one.

[`gtm_kb_vs_scoring_rubric.md`](gtm_kb_vs_scoring_rubric.md) — the ICP/topic divergences between the Drive KB and what the rubric actually allows. Relevant if the planning proposes sourcing a topic the rubric will then score down.

[`scoring_mechanism_map.md`](scoring_mechanism_map.md) — how a scraped row becomes a score, if the planning needs to reason about where a query's output lands.
