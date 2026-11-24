"""Apify REST client for harvestapi/linkedin-post-search.

DESIGN NOTE, TOON: the chat-era pipeline received "toon" formatted output
because it read datasets through the Apify MCP tool. This orchestrator calls
Apify's REST API directly, which returns JSON (`?format=json&clean=true`),
so no TOON tokenizer exists here. This claim is part of the item-4
parallel-run diff: if a diff ever shows the REST path missing data the MCP
path had, revisit this module first.

Load-bearing quirks kept from the live pipeline:
- Never trust reported item counts. Fetch offset batches until a short page,
  and count what actually arrived.
- `content` can be null (image-only, some reposts, link-only shares).
  Null content is an auto-skip downstream, never the string "null".
- author.experience is a LIST, not a dict -- AUTHOR_CURRENT_COMPANY is NOT
  structurally absent. Measured 2026-08-04 over the full 383-row production
  dataset ZCnLAn19TGz0qr1Gc: recoverable on 99.0% of rows via
  `experience[0].companyName`. It read blank on ~100% of rows before this
  fix only because `_dig` walked `author.experience` as a dict, which it
  never is; `map_record` now sources the 7 author fields from
  `author_profile.build(...).as_rubric_fields()`, which reads the list
  correctly (see src/author_profile.py for the experience[0]-as-primary-role
  proxy and what it misses).
- SCRAPE_TIME = the run's finishedAt, never wall clock. With more than one lane
  it is the MAX finishedAt across the lanes that ran (main.py), because an
  earlier clock understates Age_Hours and misdates Scrape_Date.
"""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import requests

from . import author_profile

APIFY_BASE = "https://api.apify.com/v2"
ACTOR_ID = "harvestapi~linkedin-post-search"
FETCH_PAGE_SIZE = 50

# Retry policy, split by failure class (same contract as sheets.py):
# - fetch GETs are idempotent -> bounded exponential backoff.
# - the actor-start POST is NOT idempotent -> retried only on 429/5xx/
#   connection-class failures, fewer attempts. Accepted risk, deliberate:
#   an ambiguous failure (request landed, response lost) can orphan a
#   duplicate actor run. That costs cents and nothing else -- we only ever
#   read the dataset of the run whose id WE hold, so a stray run can never
#   inject data into the cycle.
# - the status poll gets NO per-call backoff: its 20s cadence IS the
#   backoff. It tolerates POLL_FAULT_TOLERANCE consecutive failed ticks
#   (~100s of continuous API unavailability) instead; one success resets
#   the counter. Before this, ONE transient blip among the ~90 polls of a
#   long run crashed the whole cycle while the actor itself was fine.
MAX_RETRIES = 4            # idempotent GETs: ~1+2+4+8 = 15s worst case
START_RETRIES = 2          # non-idempotent actor start
BASE_DELAY_S = 1.0
MAX_DELAY_S = 8.0
POLL_FAULT_TOLERANCE = 5
_RETRYABLE_STATUS = (429, 500, 502, 503, 504)
_TRANSPORT_ERRORS = (requests.ConnectionError, requests.Timeout)

# Same lifecycle as sheets._retry_stats: module-level, reset by main.py at
# cycle start, surfaced in Run_Log notes as "apify retries: N".
_retry_stats = {"retries": 0, "backoff_s": 0.0, "by_status": {}}


def reset_retry_stats() -> None:
    _retry_stats.update(retries=0, backoff_s=0.0, by_status={})


def snapshot_retry_stats() -> dict:
    return dict(_retry_stats, by_status=dict(_retry_stats["by_status"]))


def _count_retry(key: str, wait: float) -> None:
    _retry_stats["retries"] += 1
    _retry_stats["backoff_s"] += wait
    _retry_stats["by_status"][key] = _retry_stats["by_status"].get(key, 0) + 1


def _classify(resp_or_exc) -> str:
    return (str(resp_or_exc.status_code) if hasattr(resp_or_exc, "status_code")
            else type(resp_or_exc).__name__)


def _request_with_retry(method: str, url: str, *, max_retries: int, **kw):
    """Bounded-backoff HTTP for the non-poll calls. Retries transport errors
    and _RETRYABLE_STATUS; a non-retryable status raises immediately via
    raise_for_status. Returns the successful Response."""
    for attempt in range(max_retries + 1):
        try:
            resp = requests.request(method, url, **kw)
        except _TRANSPORT_ERRORS as exc:
            if attempt == max_retries:
                raise
            wait = min(BASE_DELAY_S * 2 ** attempt, MAX_DELAY_S)
            _count_retry(_classify(exc), wait)
            print(f"Apify {type(exc).__name__} on {method} "
                  f"(attempt {attempt + 1}/{max_retries}); backing off {wait:.1f}s.")
            time.sleep(wait)
            continue
        if resp.status_code in _RETRYABLE_STATUS and attempt < max_retries:
            wait = min(BASE_DELAY_S * 2 ** attempt, MAX_DELAY_S)
            _count_retry(_classify(resp), wait)
            print(f"Apify API {resp.status_code} on {method} "
                  f"(attempt {attempt + 1}/{max_retries}); backing off {wait:.1f}s.")
            time.sleep(wait)
            continue
        resp.raise_for_status()
        return resp
    raise RuntimeError("unreachable")  # loop always returns or raises

# P81, 2026-08-09: CUT FROM 22 QUERIES TO 15 on measured per-keyword yield.
# Every query below was scraped in ITS OWN Apify run (one run per query, so
# attribution is by construction, not by trusting the actor's query.search),
# maxPosts 50, postedLimit "week" -- run 31296918242, measured 05:43 UTC.
# Full table: docs/keyword_effectiveness_2026-08-09.md.
#
# The seven cut, with what each returned in a FULL WEEK:
#   "literacy coaching"                       0 posts
#   "Title I reading intervention"            0 posts
#   "literacy coach interventionist"          0 posts
#   "district professional learning"          0 posts
#   "career pathways students"               50+ posts, ~1 eligible (rate 0.02)
#   "professional development follow through" 10 posts, 0 eligible (modal
#                                             auto-skip: hiring/recruiting)
#   "instructional coaching implementation"    6 posts, 0 eligible
#
# *** THE PARAGRAPH BELOW IS WRONG. SUPERSEDED BY P83, 2026-08-11. ***
# It is kept because its ERROR is the most expensive one in this file's
# history: it is the reasoning that deleted a working query, and the same
# reasoning is still sitting under three other cuts.
#
# "all 22 runs succeeded, so an empty return is a measurement" IS FALSE. The
# actor intermittently returns zero rows for an individual query while the run
# SUCCEEDS -- the bug P82's scrape_lane() now retries. Run success says nothing
# about whether a query's zero is real. Only REPETITION does.
#
# "literacy coaching" is RESTORED at P83: 18 posts/week, 72.2% US, 2-4
# eligible, reproduced twice. The phrasing was never dead; the query did not
# return that day.
#
# The other three zeros were retested at three replicates each on 2026-08-11
# (run 31469998351, both controls passing). RESULT: ONE MORE WAS ALIVE.
#   "district professional learning"   50 posts (SATURATED), 92.0% US,
#                                      7 eligible, x3 identical -> RESTORED at P84
#   "Title I reading intervention"     0 on 3 run occasions -> plausibly dead
#   "literacy coach interventionist"   0 on 2 run occasions -> plausibly dead
# NOT "confirmed dead", and NOT a count of independent calls -- replicates
# inside one run are correlated. See the replicate warning in the P84 block.
#
# TWO OF THE FOUR ZERO-CUTS WERE WRONG. Together they cost ~9-11 eligible
# posts/week -- over 10% of total supply -- deleted on artifacts.
#
# ---- THE OTHER THREE CUTS: RE-MEASURED 2026-08-11, ALL STAY CUT ----
# Run 31472464856, three replicates each, both controls passing. The volumes
# match P81 EXACTLY, which is the point: P81's yield-based judgments were
# sound and only its zero-based ones were wrong.
#   "professional development follow through"  10 posts, 20.0% US, 1 eligible
#   "instructional coaching implementation"     6 posts, 66.7% US, 1 eligible
#   "career pathways students"                 50 posts, 52.0% US, 4 eligible
#                                              (measured run 31468795909; read
#                                               0 on all 3 replicates of
#                                               31472464856 -- see the
#                                               replicate warning)
# The two "0 eligible" figures in the table above are really 1 -- a one-post
# difference inside a 16.7% scoring flip rate, so not a finding. "career
# pathways students" is 8%, not the 0.02 recorded, and it is the closest call
# here: ~4 eligible/week is ~5% of supply but costs 50 posts of scoring at 52%
# US. 8% does not overturn the decision; cite 8%, not 0.02.
#
# SEVEN CUTS, ALL RE-MEASURED: two wrong, five right. Every error was
# zero-based; every yield-based cut held.
#
# Original text, retained verbatim:
# > The four zeros are REAL zeros, not failures -- all 22 runs succeeded, so an
# > empty return is a measurement. Note "literacy coaching" returned 0 while
# > "teacher coaching cycles" returned 8 and is KEPT: the topic is not too
# > narrow, that exact phrasing is dead on LinkedIn. A query returning nothing
# > still costs an actor run every cycle.
#
# "AI policy schools" is DELIBERATELY KEPT despite a 0.07 rate: 46 posts/week
# is real volume on a real topic, so the phrasing is attracting the wrong
# authors rather than the topic being wrong. The recommendation was to REWORD
# it and no replacement has been chosen. Do not cut it as an obvious follow-up.
TIER1_QUERIES = [
    "#scienceofreading", "MTSS literacy", "literacy implementation",
    "phonics instruction", "#structuredliteracy",
]
# P83, 2026-08-11: RESTORE "literacy coaching" AND ADD "Fundations AND district".
# 15 -> 17 queries. Both measured; neither is speculative.
#
# ---- "literacy coaching": P81 CUT IT ON AN ARTIFACT ----
# P81 cut it citing 0 posts in a full week (run 31296918242) and reasoned:
# "The four zeros are REAL zeros, not failures -- all 22 runs succeeded, so an
# empty return is a measurement." THAT INFERENCE IS FALSIFIED. A run can
# SUCCEED and still return zero rows for an individual query -- the actor bug
# that P82's scrape_lane() now retries. A successful run is NOT evidence that a
# query's zero is real.
#
# Re-measured 2026-08-11, TWICE, runs 31468079996 and 31468795909:
#   18 posts/week, 72.2% US, 4 and 2 eligible. Both runs identical on volume
#   and US share; the eligible difference is inside the 16.7% scoring flip rate
#   the same runs measured.
# P81 also reasoned that "literacy coaching" returning 0 while
# "teacher coaching cycles" returned 8 proved "the phrase is not too niche, it
# is dead as written". The phrase is not dead. Nothing about it was ever
# measured -- the query simply did not return that day.
#
# ---- "Fundations AND district": Boolean AND, and it is NOT a general pattern ----
# The actor supports Boolean operators (its README says so; verified end to
# end 2026-08-11 -- `#scienceofreading OR #structuredliteracy` returned 50
# against 43 and 18 for the terms alone, a real union).
#
# Bare "Fundations" was measured as an arm-P candidate and is NOT shipped:
# 50 posts/week at 12-36% US with 0 OF 50 ELIGIBLE (runs 31456646188,
# 31459474416, 31467316451). The string collides with non-education content --
# modal skips were Pakistani digital-marketing and generic motivational posts.
# The AND form returned 37 posts, 75.7% US, 9 eligible -- IDENTICAL across
# three runs (31466349204, 31467316451, 31468795909).
#
# It is not filtering the bare query's results: 32 of 37 were sole-source and
# 27 were novel to the whole corpus. It retrieves a DIFFERENT population.
#
# **"AND district" IS A PROXY for US-district vocabulary, and it is a PROXY
# THAT MOSTLY FAILS. Do NOT bolt it onto other queries.** Measured 1 for 6 on
# 2026-08-11: `career pathways students AND district` (10 posts, 90% US, 10
# sole-source, 0 eligible -- county-board campaign announcements),
# `Really Great Reading AND district`, `professional development follow
# through AND district`, `Heggerty AND district` all returned 0, and
# `literacy coaching AND district` returned 2 at 0 sole-source (a pure subset
# of its own bare query, so it adds nothing). High US share and high
# sole-source were BOTH present on the career-pathways variant that yielded
# zero eligible posts -- neither is sufficient. Eligibility is the only test.
#
# Rejected alternatives:
#   1. Ship bare "Fundations" too. Rejected: 0 of 50 eligible over three runs,
#      and it costs ~50 posts of scoring per cycle to produce nothing.
#   2. Apply "AND district" across the low-yield queries. Rejected on the
#      1-for-6 measurement above -- it would have cut supply, not raised it.
#   3. Restore all four P81 zero-cuts at once. Rejected: only this one is
#      confirmed. "Title I reading intervention", "literacy coach
#      interventionist" and "district professional learning" are under a
#      three-replicate retest (run 31469998351) and stay cut until it reports.
TIER2_QUERIES = [
    "classroom phonics instruction", "district literacy team",
    "elementary reading teacher", "literacy coaching",
    "Fundations AND district",
]

# The KB mandate/consultant topics, measured as probe arm H against code 67:
# 190 distinct posts, 124 US, the best of the SIX arms actually measured
# (A, B, D, F, G, H). There were never eight: seven were defined, arm C was
# dropped before running -- only n=2 in its tier -- and arm E returned HTTP 403
# and produced no run, no dataset and no data. NOT invented -- the first
# seven are the sourcing areas named verbatim in the Drive KB's
# `Post_Quality_Screening_Criteria.md` Section 1 (SoR/dyslexia, AI guidance, cell
# phone policy, chronic absenteeism, school improvement, mental health/MTSS,
# career pathways), which production covered roughly one of; the last five are
# the pain points ICP 02.2 states about itself in `02 ICP Playbooks`.
#
# `cell phone policy school district` is the eighth mandate area and is
# DELIBERATELY ABSENT: it returned 0 posts in code 67 and 1 in code 105.
#
# THE ARITHMETIC, RESTATED FOR P84. It used to read: twelve topics minus that
# dead one = 11, and 11 + the 11 literacy queries above = 22. P81 then cut four
# of these mandate queries and three literacy ones on measured yield, taking the
# count to 11 - 4 = 7 mandate + (6-1) TIER1 + (5-2) TIER2 = 15. P83 put
# "literacy coaching" back (P81 cut it on an actor artifact, not a measurement)
# and added "Fundations AND district", taking TIER2 3 -> 5 and the count to 17.
# P84 put "district professional learning" back on the same grounds, taking
# mandate 7 -> 8, so the count is now
# **8 mandate + 5 TIER1 + 5 TIER2 = 18**, and P86 adds 13 CANDIDATE
# strings on trial, so LANE A is now **31**. The candidates are a
# SEPARATE list precisely so this arithmetic stays readable when they are cut.
# This arithmetic was CORRECT when P94 checked it and nothing was binding it;
# the same block's B7 illustration below had already drifted. Marked now:
# count: mandate_queries = 8
# count: tier1_queries = 5
# count: tier2_queries = 5
# count: candidate_queries = 13
# LIVE_QUERIES is the WHOLE-CONFIG sum across LANES, not lane A alone: with the
# V2 arm (#312), the V2P Accreditation/Strategic-Planning-candidate split
# (2026-09-22), and both profile watchlists active, it is lane A's 31 + V2's
# 71 (28 P1+P2-non-lit + 43 Literacy+P3, now scraped across V2P/V2PA/V2 --
# see the #388 LANE SPLIT and V2PA_LANE/V2PS_LANE blocks) + V2PS's 5 new
# candidate strings + PW's 50 rural-leader URLs + PWC's 8 organization-leader
# URLs = 165.
# count: live_queries = 165
# `cell phone policy school district` is still excluded and is now one of FOUR
# mandate topics that are not queried -- it was excluded on measurement before
# ever shipping, the other three on measurement after. It was FIVE until P84
# restored one of them.
#
# DUPLICATION IS INTENTIONAL, AND P81 WIDENED THE GAP ON PURPOSE.
# scrape_probe.BROAD_QUERIES still holds the ORIGINAL 11 strings plus the dead
# query, and must NOT be updated to match this list. The probe is a frozen
# record of an experiment: arms G and H stay reproducible only while their
# query list is exactly what they ran with. The two lists were never derived
# from each other and now differ by four more strings -- that divergence is
# correct and is not drift.
# P84, 2026-08-11: RESTORE "district professional learning". 17 -> 18 queries.
# The SECOND of P81's four zero-cuts to be measured alive, and the larger one.
#
# P81 cut it on 0 posts in one week (run 31296918242) under the same reasoning
# P83 already falsified. Retested 2026-08-11 with THREE independent replicate
# calls in one run (31469998351), because a single observation cannot establish
# a zero once the actor is known to return empty at random:
#
#   50 posts, 92.0% US, 7 eligible -- IDENTICAL on all three replicates.
#
# Both controls in that same run passed, which is what makes the zeros in it
# trustworthy too: "Fundations AND district" returned 37/75.7%/9 for the fourth
# consecutive time and "literacy coaching" 18/72.2% for the third.
#
# 50 IS A FLOOR, NOT ITS VOLUME -- it saturated maxPosts=50 on every replicate,
# so the true weekly figure is censored and unknown. At production's 24h window
# that is ~7/day against maxPosts=20, so the cap should not bind there; if a
# cycle ever shows this query at exactly 20, the cap HAS started binding and the
# number to revisit is maxPosts for this lane, not the query.
#
# 92.0% US is the highest share measured anywhere in this project -- above
# "#scienceofreading" (~80%) and above "Fundations AND district" (75.7%). The
# residual skips are role/topic misses (a high-school counselor posting about a
# semiconductor PD trip), not geography.
#
# THE OTHER TWO ZERO-CUTS stay cut, on WEAKER evidence than this comment
# originally claimed. It read "0 across FIVE independent calls" / "0 across
# THREE". **THOSE CALLS WERE NOT INDEPENDENT**, and the correction matters more
# than the verdicts do -- see the replicate warning below.
#   "Title I reading intervention"     0 on THREE separate run occasions
#   "literacy coach interventionist"   0 on TWO
# Both are plausibly dead. Neither is proven. Do not spend another sweep on
# either without a reason, and do not write either down as settled.
#
# *** WITHIN-RUN REPLICATES ARE CORRELATED. DO NOT COUNT THEM AS INDEPENDENT
# SAMPLES. *** Demonstrated 2026-08-11 and it cost a wrong claim in this very
# comment: "career pathways students" was measured ALIVE at 50 posts / 4
# eligible in run 31468795909, then returned 0 on all THREE replicates of run
# 31472464856 ninety minutes later. Three zeros in one run therefore prove
# nothing -- a live query produced exactly that.
#
# The empty return is per-query-per-OCCASION, not per-call: replicates fired
# seconds apart sample the same failure state and detect nothing a single call
# would not. Counting them as independent inflates confidence by exactly the
# replicate factor. **Repetition only counts across runs SEPARATED IN TIME.**
#
# SCORE FOR P81's FOUR ZERO-CUTS: two wrong, two right. Both errors were the
# same error -- a single sample written down as a fact.
MANDATE_QUERIES = [
    "chronic absenteeism district", "school improvement plan", "AI policy schools",
    "MTSS implementation", "dyslexia screening",
    "sustaining implementation schools", "teacher coaching cycles",
    "district professional learning",
]

# The actor's valid `postedLimit` / `commentsPostedLimit` values, verbatim from
# its input-schema enum (harvestapi/linkedin-post-search, re-read 2026-08-24).
# There is NO "48h": the V2 lane once set that and the actor answered 400 Bad
# Request, crashing the whole daily cycle (see V2_LANE). Any lane whose overrides
# set postedLimit MUST use one of these -- tests_logic.py guards it.
ACTOR_POSTED_LIMITS = frozenset(
    {"any", "1h", "24h", "week", "month", "3months", "6months", "year"})

BASE_INPUT = {
    # Code 67 = "Primary and Secondary Education", where US K-12 district staff
    # are classified. Was ["69"] until 2026-07-27 -- "Education Administration
    # Programs", which LinkedIn defines as government bodies coordinating
    # education policy and funding, and which excluded our ICP by construction.
    # That single wrong integer is what produced 1 eligible post on 2026-07-26:
    # probe arm D held every other variable fixed and 156 of 156 returned posts
    # were novel, against 43 of 292 for the same queries on code 69.
    "authorsIndustryId": ["67"],
    # "24h" as of 2026-08-05 (Brent, asked and confirmed). Was "month" from
    # 2026-07-19, chosen then to overshoot Derek's 21-day eligibility window on
    # the reasoning that over-scraping is safer than missing eligible posts.
    #
    # Valid values, read from the actor's own input schema 2026-08-05, not
    # guessed: any / 1h / 24h / week / month / 3months / 6months / year. There
    # is no 21-day bucket, which is why "month" was the old approximation.
    # `postedLimitDate` also exists and takes an exact ISO/epoch-ms cutoff if a
    # precise window is ever wanted again.
    #
    # WHAT THIS CHANGES, and the third one is the one that can bite:
    #
    # 1. Volume and cost fall. Apify bills ~$0.004/post and the old window
    #    delivered ~384 posts/cycle for ~$1.535, of which 283 were cross-run
    #    duplicates we had already scored. Those duplicates are exactly what a
    #    24h window stops paying for.
    # 2. The 504-hour (21-day) age auto-skip becomes nearly unreachable, and
    #    F5 recency scores rise, because almost everything arriving is now less
    #    than a day old. That is a scoring side effect of a sourcing change --
    #    expect eligible RATE to move even if eligible COUNT does not.
    # 3. **THE WINDOW NO LONGER SELF-HEALS.** With "month", a failed or skipped
    #    cycle cost nothing: the next run's window still covered those posts and
    #    picked them up. With "24h", anything published during a gap longer than
    #    24 hours is never seen again. The daily cycle has been reliable, but it
    #    has also never been load-bearing in this way before. If cycles start
    #    failing, this is the setting that turns an outage into permanent
    #    missed supply.
    #
    # NOT MEASURED: how many posts each query actually has in a 24h window.
    # `maxPosts` is 20 per query; the sparse mandate queries may now return far
    # fewer, and fresh supply is already the binding constraint (~11 eligible/day
    # against ~25/day of posting capacity). Count fresh on the first cycle after
    # this ships before drawing any conclusion -- see docs/architecture_review_measurements.md.
    "postedLimit": "24h",
    "sortBy": "date",
    "maxPosts": 20,
    "profileScraperMode": "main",
    "scrapeComments": False,
    # NEVER add authorKeywords (0 results with these filters, tested 2026-06).
    # authorsCompanyPublicIdentifiers does not exist on this actor.
}

# P86, 2026-08-12: ADD 13 CANDIDATE STRINGS AND MEASURE THEM IN PRODUCTION.
# 18 -> 31 queries.
#
# WHY THIS LIST IS SEPARATE FROM THE TIERS. These strings are ON TRIAL. Keeping
# them in their own list means cutting the duds after measurement is a
# single-list edit, and it keeps the measured tiers above uncontaminated by
# strings that have never returned anything. Do NOT fold survivors into
# TIER1/TIER2/MANDATE without re-reading what those tiers mean.
#
# WHY IN PRODUCTION RATHER THAN A PAID SWEEP. Two facts, both established
# 2026-08-12:
#   1. `Query` is Scored Posts column AA as of P80 (2026-08-09). Production
#      records which string produced each row, semicolon-joined when several
#      matched. Verified on cycle 31607801791: 37 of 40 rows sole-source, and
#      eligible-per-query reconciles EXACTLY with Run_Log (4 Engage + 5 Usually
#      Engage = 9). The sweep's one structural advantage -- clean attribution
#      from one-keyword-per-call -- no longer exists.
#   2. The candidate sweep does NOT write to Scored Posts (cross-run dedup keys
#      off written rows), so it pays to find good posts and then discards them.
#      Lane A measures AND captures.
#
# COST. A zero-returning query is billed $0.001 per query per cycle even inside
# a batched call (vendor pay-per-event schedule, confirmed 2026-08-12), so 13
# dead strings cost ~$0.013/cycle. The expensive failure is not a dead string,
# it is a LIVE-BUT-JUNK one: "career pathways students" returns 50 posts/cycle
# at $0.20 and converts 0 eligible. That is what the 3-cycle read is for.
#
# HOW TO READ THE RESULT -- and this is the part to get right.
#
# --- eligibility-guidance:begin ---
#   ELIGIBLE IS `action_tier.is_eligible(ACTION)`. Canonical definition and the
#   reasoning behind it: CONTEXT.md > Scoring output > Eligibility. Cited, NOT
#   restated -- this block asserted its own rival definition until 2026-08-13
#   and nothing compared the two. Do not put a threshold back here; P96's
#   check_eligibility_guidance will fail the build if you do.
#   Group by column AA. Exclude multi-query cells or count them as shared
#   credit; do not silently assign them to one string.
# --- eligibility-guidance:end ---
#
# WHAT THIS BLOCK USED TO SAY, kept because the error is instructive: "ELIGIBLE
# IS `Total_Score >= 45`, COLUMN I. Not the ACTION label." Every harness
# computed the ACTION version, so the documented method for a live keyword study
# was one nothing implemented. Three separate defects in four lines --
#   * it cited "src/scoring.py:324" for a sentence that lives at 388, and that
#     sentence was itself a claim about TIERS, not eligibility (now corrected
#     in place);
#   * it offered ">= 45 excludes auto-skips for free" as an advantage, but
#     `is_eligible(ACTION)` already excludes them -- an auto-skipped row is
#     ACTION = Skip. The stated advantage was not an advantage;
#   * it conceded, four lines later, that "the 45 floor sits exactly where the
#     variance is", which undercuts its own stability argument.
# MEASURED 2026-08-13 before choosing: the two definitions disagree on ONE row
# in 346 post-guard rows. Neither was wrong enough to notice, which is why this
# survived. That measurement is OWNED by
# docs/adr/0001-eligibility-stays-in-action-tier.md; the number above is a
# restatement, held in agreement with the owner by check_measurement_claims
# [P97].
#
# THE ERROR BAR IS ~1 ELIGIBLE POST. Per-string counts run 0-3 per cycle and
# scoring flips ACTION on ~16.7% of rows at identical input, with the 45 floor
# sitting exactly where the variance is. COMPARE ON TOTALS ACROSS 3+ CYCLES.
# A difference smaller than ~1 eligible post is not a finding.
#
# VOLUME IS NOT ELIGIBILITY. On cycle 31607801791 "AI policy schools" returned
# 5 rows and 0 eligible. Do not promote a string on post count.
#
# THE THREE ARMS.
#   L -- LETRS internals. The only category no prior sweep touched. "Bridge to
#        Practice" is LETRS's own name for the between-sessions classroom
#        application task: un-typeable by a non-US-educator and it names
#        implementation by definition. "LETRS training" and "#LETRS" are
#        RETESTS, not new: each read zero exactly once, and at a 30.0% serial
#        zero rate (docs/step1_serial_baseline_2026-08-12.md) one zero leaves a
#        30% chance the string is simply a lost draw. "LETRS Volume 2" and
#        "LETRS facilitator" are the TAIL -- highest auto-skip exposure
#        (milestone posts, job postings). READ THEIR POST TEXT, not their counts.
#   T -- statutory REGISTER, not statute names. Arm S measured statute names and
#        was recorded dead on 1 post; that figure was the low draw of two (the
#        other occasion returned 15). These are the vocabulary those statutes
#        created: Texas's exact TEA term, Wisconsin Act 20's exact statutory
#        phrase, and Act 20's exact artefact.
#   I -- implementation-stage language. "sustaining professional learning" is
#        Learning Forward's own wording and is the rephrasing test for the live
#        dead string "sustaining implementation schools".
#
# NOT INCLUDED, deliberately: bare product names that are ordinary words
# (Fundations bare: 0 of 50 eligible over three runs), "Orton-Gillingham" bare
# (hits Non-US author and the private-school skip at once), bare bill numbers
# (repeat across 50 states), and anything with more than ONE Boolean operator
# (LinkedIn truncates silently on logged-out search, which is indistinguishable
# from the zero-return bug).
CANDIDATE_QUERIES = [
    # L -- LETRS internals
    "Bridge to Practice", "LETRS cohort", "LETRS training", "#LETRS",
    "LETRS Volume 2", "LETRS facilitator",
    # T -- statutory register
    "science of teaching reading", "science-based early literacy instruction",
    "personal reading plan",
    # I -- implementation stage
    "implementation fidelity", "year two of implementation",
    "curriculum rollout", "sustaining professional learning",
]

# === V2 MULTI-TOPIC ARM (#298 go-live wiring) ===============================
#
# Derek's RATIFIED conversation-lane taxonomy (2026-08-23), captured as DATA.
# Each entry is (lane name, priority, concept terms). Priority is P1/P2/P3 or
# INACTIVE, exactly as Derek confirmed: P1 = Strategic Planning, Accreditation;
# P2 = Literacy, School Improvement, Curriculum; P3 = Prof Learning, Stakeholder,
# Culture, Leadership; Inactive = Other. Priority is a SELECTION-ORDER input
# only -- it adds zero points to Core (spec #292) -- and the code that consumes
# it (the Classify -> Prioritize -> Select steps) is DEFERRED to a phase-2 effort
# (see the 2026-08-24 handoff): today nothing sorts by it, so V2 rows carry a
# BLANK Lane_Priority / Conversation_Lane (a scrape lane spans every topic; only
# per-post classification -- the model output that is currently dropped -- could
# fill them honestly). The taxonomy lives here so the query pool below is derived
# from it and so the ratified structure is pinned by a test, not so anything
# routes on it yet.
#
# THE "terms" ARE CONCEPTS, NOT TUNED QUERIES. Derek's column is headed "typical
# terms / concepts"; many entries ("standards", "evidence", "culture",
# "leadership") are far too broad to scrape as-is and would pull noise. They are
# recorded verbatim, not curated by this session -- query curation is a
# measurement/Derek call (the literacy lane took P81-P86 to settle its 31), and
# is explicitly left open (Brent, 2026-08-24: "flip on once queries are settled").
LANE_PRIORITY_P1 = "P1"
LANE_PRIORITY_P2 = "P2"
LANE_PRIORITY_P3 = "P3"
LANE_PRIORITY_INACTIVE = "Inactive"

# (name, priority, terms). Was Derek's ratified table verbatim (#304
# fire-verbatim); #389 SUPERSEDES fire-verbatim FOR TERM SELECTION on the P1+P2
# lanes: 15 measured wrong-population terms are pruned (see below). Fire-verbatim
# still governs how the surviving terms ship (no reweighting, no hygiene) -- only
# the membership of the P1+P2 lanes changed, on measured evidence, Brent-owned.
#
# #389 PRUNED, 15 terms total (V2_QUERIES 86 -> 71):
#   13 mode-2 wrong-population (0 eligible AND 0 ICP authors):
#     Strategic Planning: "board/community input tied to future direction"
#     Accreditation: "WASC", "Middle States / MSA-CESS", "Cognia", "CIS",
#       "re-accreditation", "criteria", "commendations", "action plan",
#       "progress report" (homonym/international-accreditor/generic-jargon noise)
#     School Improvement: "change management", "evidence of progress"
#     Curriculum: "program rollout"
#   2 borderline mode-1, cut after the author re-check (#389 action item 3):
#     Accreditation: "NEASC" (1 unique ICP author but otherwise international-
#       accreditor noise, same failure mode as WASC/Cognia), "recommendations"
#       (0 UNIQUE ICP authors -- its one real author is also caught by
#       "institutional priorities" -- rest generic-word student/SEO/intl tail).
# Evidence: 'V2 Industry Code Probe' tab §8 (depth-10 month probe, code 67) x
# 'V2 Yield Rollup' tab (live 7-day, depth 3), cross-validated; the borderline
# re-check joined dataset lKIUVl9DxxvTipea6 per-query to author F1/geo. See #389.
# The 7 mode-1 author-discovery survivors are named in V2_AUTHOR_DISCOVERY_TERMS.
V2_CONVERSATION_LANES: list[tuple[str, str, tuple[str, ...]]] = [
    ("Strategic Planning", LANE_PRIORITY_P1, (
        "strategic plan", "strategic planning", "institutional priorities",
        "mission/vision", "future priorities", "planning process",
        "strategy retreat", "schoolwide goals", "action planning")),
    ("Accreditation", LANE_PRIORITY_P1, (
        "accreditation", "self-study", "visiting team",
        "visiting committee", "accreditation review", "standards",
        "evidence")),
    ("Literacy / Science of Reading", LANE_PRIORITY_P2, (
        "literacy", "Science of Reading", "SoR", "structured literacy",
        "phonics", "LETRS", "reading implementation", "literacy coaching",
        "reading improvement")),
    ("School Improvement / Change", LANE_PRIORITY_P2, (
        "school improvement", "continuous improvement", "organizational change",
        "improvement plan", "schoolwide initiative", "implementation")),
    ("Curriculum / Initiative Implementation", LANE_PRIORITY_P2, (
        "curriculum adoption", "curriculum implementation", "new initiative",
        "instructional framework", "implementation fidelity",
        "putting plans into practice")),
    ("Professional Learning / Coaching", LANE_PRIORITY_P3, (
        "professional development", "PD", "professional learning", "coaching",
        "instructional coaching", "workshops", "PLCs",
        "follow-through after training", "leadership development")),
    ("Stakeholder Engagement", LANE_PRIORITY_P3, (
        "stakeholder voice", "faculty voice", "student voice", "parent input",
        "community consultation", "board engagement", "surveys", "focus groups",
        "shared decision-making")),
    ("Culture / Collaboration", LANE_PRIORITY_P3, (
        "culture", "collaboration", "ownership", "silos", "teamwork",
        "cross-team learning", "shared accountability", "collective efficacy",
        "knowledge sharing")),
    ("Leadership / Organizational Learning", LANE_PRIORITY_P3, (
        "leadership", "organizational learning", "innovation", "decision-making",
        "leadership teams", "learning organizations", "capacity building")),
    # Inactive: not scraped, not selected for comments unless manually activated.
    # No concrete terms -- it is the catch-all bucket, so it contributes nothing
    # to the query pool.
    ("Other", LANE_PRIORITY_INACTIVE, ()),
]


# #389 mode-1 "author-discovery" terms: they survive the prune but their ROLE is
# to surface real F1>=30 ICP buyers who post non-engageable content
# (celebratory/announcement) -- 0 eligible POSTS, but valuable AUTHORS that feed
# the #387 F1=45 tracked-author promotion loop. They are kept in the query pool
# for that reason, NOT because they yield comment supply; do not read a low
# eligible-post yield on these as a reason to cut them (that is the #387 signal,
# not noise). The 4 originally-borderline terms were re-checked against live
# author data (#389 action item 3): "visiting team" and "visiting committee" are
# KEPT -- each surfaces unique US school leaders (a Head of School at F1=45, two
# Exec Directors), and "visiting team" even yielded an eligible post; "NEASC" and
# "recommendations" were CUT (see the prune header above). This set is a proper
# subset of V2_QUERIES; a test pins that so the annotation cannot drift out of
# the pool silently.
V2_AUTHOR_DISCOVERY_TERMS: frozenset[str] = frozenset({
    "mission/vision", "planning process", "strategy retreat", "action planning",
    "continuous improvement",
    "visiting team", "visiting committee",  # re-checked, kept (#389 item 3)
})


# name -> priority, derived from the ratified taxonomy so the two cannot drift.
# The lane NAMES here are exactly the strings the V2 rubric's Lane Classification
# table tells the model to emit as Primary_Conversation_Lane (rubric rows for
# Strategic Planning ... Other), which is what makes the model's classification
# resolvable here without a translation table.
_LANE_PRIORITY_BY_NAME: dict[str, str] = {
    name: priority for name, priority, _terms in V2_CONVERSATION_LANES
}


def lane_priority_for(lane_name: str) -> str:
    """Resolve a conversation-lane NAME to its ratified Lane_Priority. Pure, no I/O.
    The taxonomy (V2_CONVERSATION_LANES) is the single source of truth for the
    priority; the model's own Lane_Priority output is NOT trusted (#382). An
    unknown/blank/unmatched name -> "" (blank), never a guessed priority: a lane
    the model invents outside the taxonomy carries no priority rather than a
    fabricated one."""
    return _LANE_PRIORITY_BY_NAME.get((lane_name or "").strip(), "")


def _v2_dedup_terms(include) -> list[str]:
    """Deduped, order-preserved terms of every ACTIVE (non-Inactive) conversation
    lane for which include(name, priority) is True. The single scan both the full
    pool and each #388 sub-pool are derived from, so their dedup/order rule cannot
    drift apart. Pure, derived from the taxonomy."""
    seen: dict[str, None] = {}
    for name, priority, terms in V2_CONVERSATION_LANES:
        if priority == LANE_PRIORITY_INACTIVE:
            continue
        if not include(name, priority):
            continue
        for term in terms:
            seen.setdefault(term, None)
    return list(seen)


def _v2_query_pool() -> list[str]:
    """The full V2 topic pool: every term of every ACTIVE conversation lane,
    deduped and order-preserved. These were Derek's concept terms verbatim (#304
    fire-verbatim), and the SURVIVORS still ship exactly as written -- no hygiene,
    no reweighting. #389 is the one authorised exception to "no dropping": 15
    P1+P2 terms measured wrong-population (13 mode-2 with 0 eligible AND 0 ICP
    authors, plus 2 borderline cut after an author re-check -- see the prune
    header on V2_CONVERSATION_LANES) were pruned, Brent-owned, because the trial
    has now produced the data #304 was waiting on. Since #388 this union is no
    longer a lane's query list itself -- it is the P94 marker source and the thing
    the two sub-pools partition -- but it is still derived from the same one scan
    (_v2_dedup_terms), so it cannot drift from them."""
    return _v2_dedup_terms(lambda _name, _priority: True)


# count: v2_queries = 71
V2_QUERIES = _v2_query_pool()

# #388 LANE SPLIT: the V2 topic pool divides into TWO sourcing lanes on measured
# evidence, WITHOUT touching the taxonomy or the 71-term union (V2_QUERIES stays
# the P94 marker source and the two sub-pools partition it exactly). The split
# axis is priority x population:
#   * P1+P2 non-literacy (28 terms) -> V2P_LANE, the pipeline's best-converting
#     queries. #388 measured them PINNING the maxPosts=3 cap 75% of query-days
#     (live Scored Posts, ET 08-24..31) while already yielding ~8.7 eligible/day
#     -- depth 3 was truncating them. So they get their OWN lane at maxPosts 10,
#     paired industry codes ["67","69"] (#381 probe §8: code 69 = 12.2% US/CA-
#     eligible -- 2nd-densest after 67; 93% of its 14 eligibles land in P1+P2;
#     cross-code dup with 67 = ZERO by construction -> a ["67","69"] union is
#     cleanly additive, only the existing post-id dedup needed).
#   * Literacy + all P3 (43 terms) -> V2_LANE: code ["67"] UNCHANGED, maxPosts
#     raised 3->10 [2026-09-22, Derek, see V2_LANE's own comment -- UNMEASURED,
#     reopens the #388 "P3 was unprobed" call on instruction, not evidence].
#     The CODE stays ["67"] because code 69 adds no LITERACY supply (the
#     industry-code-lanes-add-no-eligible finding still holds for that
#     population) and P3 was never probed for it either. The DEPTH originally
#     stayed 3 because Literacy is already scraped at maxPosts 20 by Lane A
#     (code 67), so more depth here was redundant FOR LITERACY specifically,
#     and P3 had no measured saturation pin (unlike V2P's P1+P2 terms, which
#     #388 measured pinning the cap 75% of query-days before raising it).
#     Neither reason has been re-examined by a measurement -- the 2026-09-22
#     raise is a direct instruction, not a #388-style measured finding.
# Population-breadth (67+69) and depth (maxPosts) are ORTHOGONAL levers that
# STACK (#388): 69 feeds exactly the P1+P2 lanes V2P deepens. This is the
# ticket's preferred "dedicated P1+P2 lane" cut, NOT a lane-wide maxPosts bump
# (which would pay depth on the weak-converting P3/Literacy terms and ~double the
# cost). Analytics do NOT separate V2P from V2 -- both score on the V2 rubric and
# both carry Discovery_Source "Topic Discovery"; the P1+P2 slice is recoverable
# from the Query column (its terms are disjoint from V2_LANE's), which is all the
# #291 measurement needs. A dedicated Discovery_Source is out of scope here.
_LITERACY_LANE_NAME = "Literacy / Science of Reading"


def _v2_is_p1p2_nonlit(name: str, priority: str) -> bool:
    """True iff a conversation lane belongs to the #388 P1+P2 DEPTH lane: a P1 or
    P2 lane OTHER than Literacy. Literacy is P2 but stays with V2_LANE (code 69
    adds no literacy supply). Pure; derived from the taxonomy so the split cannot
    drift from it. A test pins that _LITERACY_LANE_NAME names a real lane, so a
    rename of the literacy lane cannot silently fold it into V2P."""
    return (priority in (LANE_PRIORITY_P1, LANE_PRIORITY_P2)
            and name != _LITERACY_LANE_NAME)


def _v2_query_subpool(want_p1p2_nonlit: bool) -> list[str]:
    """One side of the #388 split of _v2_query_pool(), via the SAME scan
    (_v2_dedup_terms) so the dedup/order rule cannot diverge. want_p1p2_nonlit
    True -> the 28 P1+P2-non-literacy terms (V2P_LANE); False -> the 43
    Literacy+P3 terms (V2_LANE). The two are disjoint and their union is
    V2_QUERIES (a test pins both)."""
    return _v2_dedup_terms(
        lambda name, priority: _v2_is_p1p2_nonlit(name, priority) == want_p1p2_nonlit)


# count: v2p_queries = 28
V2_P1P2_QUERIES = _v2_query_subpool(True)     # P1 + P2-non-literacy -> V2P_LANE
# count: v2_remainder_queries = 43
V2_REMAINDER_QUERIES = _v2_query_subpool(False)  # Literacy + P3 -> V2_LANE

# The V2 lane. Same keyword actor and industry code (67) as literacy; since #388
# it carries the REMAINDER pool (Literacy + all P3), NOT the full 71 -- the 28
# P1+P2-non-literacy terms moved to V2P_LANE (codes 67+69, maxPosts 10). See the
# #388 LANE SPLIT block above.
#
# OVERRIDES (third tuple), per spec #298:
#   postedLimit 24h -- WAS "48h" (#298's intended V2 freshness), but "48h" is NOT
#     a valid actor value: the schema's postedLimit enum is
#     any/1h/24h/week/month/3months/6months/year (see BASE_INPUT, and
#     ACTOR_POSTED_LIMITS below). Sending "48h" got a 400 Bad Request that
#     crashed the whole daily cycle on the first live V2 scrape (2026-08-24).
#     Set to "24h" (= lane A) at Brent's call; if V2 supply proves thin, the
#     faithful 48h is a rolling `postedLimitDate` cutoff, not this enum.
#   authorsIndustryId ["67"] -- same population as lane A, stated explicitly so
#     the lane is self-describing.
#
# GEOGRAPHY IS NOT AN OVERRIDE HERE, and #298's wording is corrected on this
# point: this actor has no country input (BASE_INPUT never had one). Geography
# has always been a SCORING-RUBRIC auto-skip reading AUTHOR_LOCATION. V2's
# geography (Topic Discovery = US/CA) is encoded in the V2 rubric FILE, so it is
# handled by the lane->rubric binding (#296), not by a third-tuple key. Nothing
# to add on the actor side.
V2_LANE = ("V2: multi-topic Topic Discovery",
           V2_REMAINDER_QUERIES,
           # maxPosts 10 [2026-09-22, Derek, explicit instruction]. Was 3, the
           # #309 cost-fit (raised 2->3 on activation, 2026-08-24). THIS
           # REOPENS A DELIBERATE, CITED PRIOR DECISION WITH NO NEW
           # MEASUREMENT: #388 raised ONLY V2P's depth to 10 because it had
           # MEASURED the P1+P2 terms pinning the maxPosts=3 cap 75% of
           # query-days (i.e. saturating); it explicitly left this remainder
           # (Literacy + all P3) at 3 because "P3 was unprobed" -- no
           # equivalent saturation measurement exists for these 43 terms.
           # Nothing has been measured since to say whether they saturate at
           # 3 either. Flagged, not blocking, per direct instruction to ship
           # it. Cost: worst case (full saturation at the new cap on every
           # query) is +7 posts x 43 queries x ~$0.004/post =~ $1.20/cycle
           # (~$36/mo) over the old cap; if these queries are NOT currently
           # saturating at 3, the realized cost rises less than that and
           # yield does not rise at all -- unmeasured either way. Re-measure
           # (live Scored Posts, Query column, cap-saturation rate) before
           # citing this as an intentional depth decision the way #388's is.
           # Applied LANE-WIDE -- one key on the lane's overrides -- and
           # _run_scrape + theoretical_max_records both honour a lane's own
           # maxPosts, so B7's ceiling recomputes automatically, no hand edit.
           {"authorsIndustryId": ["67"], "postedLimit": "24h", "maxPosts": 10})

# The #388 P1+P2 DEPTH lane. Same actor/rubric/discovery axis as V2_LANE (it is a
# keyword lane, scores on the V2 rubric, sources by Topic Discovery), differing
# only in its two DECISION values: paired industry codes ["67","69"] and maxPosts
# 10. Lane id "V2P" (label before the first ':'), distinct from "V2", so
# lane_id_of/rubric_id_for_lane/discovery_source_for_lane/is_profile_lane all key
# off it exactly. authorsIndustryId is an ARRAY -> a clean OR-union of the two
# author populations (#381 §7); no per-code attribution in production, which is
# fine (we only needed arms separate to MEASURE). postedLimit "24h" matches
# lane A / V2. maxPosts 10 = the probe-saturated depth (#381: 36/43 P1+P2 queries
# filled at cap 10), a bounded ~+$21/mo of Apify at ~$0.004/returned post.
#
# SECOND SPLIT [2026-09-22, Derek]: the Accreditation terms carry their OWN
# industry-code treatment now (V2PA_LANE, below) -- codes 67+69 excluded real
# ICP supply once before (this exact file's BASE_INPUT comment: "69" alone
# was live for a month and produced 1 eligible post), so Accreditation moved
# to 67+68 (Higher Ed, verified against the actor's own live taxonomy -- see
# V2PA_LANE) instead of guessing wider. V2P_LANE keeps the REMAINDER of the
# P1+P2-non-lit pool (Strategic Planning + School Improvement + Curriculum,
# 21 of the 28 terms) at the original 67+69. V2_P1P2_QUERIES itself is
# UNCHANGED -- still the full 28-term taxonomy union; only which ACTOR CALL
# each term is scraped through moved.
V2P_ACCREDITATION_QUERIES: list[str] = _v2_dedup_terms(
    lambda name, _priority: name == "Accreditation")
# count: v2p_accreditation_queries = 7

V2P_REST_QUERIES: list[str] = [
    q for q in V2_P1P2_QUERIES if q not in V2P_ACCREDITATION_QUERIES]
# count: v2p_rest_queries = 21

V2P_LANE = ("V2P: P1+P2 depth minus Accreditation (codes 67+69)",
            V2P_REST_QUERIES,
            {"authorsIndustryId": ["67", "69"], "postedLimit": "24h",
             "maxPosts": 10})

# Accreditation's own lane [2026-09-22, Derek]. Codes 67 (Primary/Secondary)
# + 68 (Higher Education) -- BOTH verified 2026-09-22 against the actor's
# live industry taxonomy (github.com/HarvestAPI/linkedin-industry-codes-v2,
# the same source docs/keyword_candidates_research_2026-08-11.md already
# cites for this actor; cross-checked against this file's own documented 67
# and 69 to confirm the source agrees with what's already live). Derek
# explicitly declined a third code standing in for "Education Management" --
# that name does not exist in the current taxonomy at all (it is a pre-2023
# LinkedIn category the 2023 taxonomy refresh split into several current
# ones, none of them a clean match), so this stays 67+68, not a guess.
V2PA_LANE = ("V2PA: accreditation (codes 67+68)",
             V2P_ACCREDITATION_QUERIES,
             {"authorsIndustryId": ["67", "68"], "postedLimit": "24h",
              "maxPosts": 10})

# Strategic Planning CANDIDATES [2026-09-22, Derek] -- ON TRIAL, same posture
# as Lane A's CANDIDATE_QUERIES (P86): these 5 strings are new, unmeasured
# phrasing, deliberately NOT added to V2_CONVERSATION_LANES / V2_P1P2_QUERIES
# / V2_QUERIES. Folding untested strings into the ratified taxonomy is a
# #389-style move that needs MEASURED evidence first; this list is how that
# evidence gets produced, not a substitute for it. The ratified Strategic
# Planning terms ("strategic plan", "strategic planning", "institutional
# priorities", ...) are UNCHANGED and keep running in V2P_REST_QUERIES above
# -- this is an ADDITION, not a replacement.
#
# HYPOTHESIS: the ratified terms are too generic to isolate people ACTIVELY
# doing plan-implementation work (vs. anyone who mentions strategy), so these
# substitute more specific, implementation-focused phrasing. Run at a
# BROADER industry pool than the rest of V2P to also test whether consultants
# doing this work (not just K-12 staff) are reachable this way -- codes 67 +
# 11 (Business Consulting and Services) + 102 (Strategic Management Services,
# a CHILD of 11 whose name is a near-literal match for this topic), both
# verified 2026-09-22 against the same live taxonomy as V2PA_LANE above.
# Derek explicitly excluded code 1810 (Professional Services, the broad
# top-level umbrella -- legal/accounting/engineering/advertising/etc., not
# just consulting) as too wide.
#
# "school improvement plan" DUPLICATES Lane A's MANDATE_QUERIES entry
# verbatim -- DELIBERATE, not an oversight (matching this file's own
# "DUPLICATION IS INTENTIONAL" precedent, TIER1_QUERIES section above): Lane
# A scrapes it at code 67 only; this lane scrapes it at 67+11+102, so the two
# calls reach genuinely different populations despite the identical string.
# Sheet-level dedup collapses any actual duplicate POST; it does not collapse
# the Query-column attribution, so a post either call finds will show both
# entries there.
V2P_STRATEGIC_PLANNING_CANDIDATE_QUERIES: list[str] = [
    "school improvement plan", "action plan implementation",
    "strategic facilitation", "district strategic plan",
    "improvement planning process",
]
# count: v2p_strategic_planning_candidate_queries = 5

V2PS_LANE = ("V2PS: strategic planning candidates (codes 67+11+102)",
             V2P_STRATEGIC_PLANNING_CANDIDATE_QUERIES,
             {"authorsIndustryId": ["67", "11", "102"], "postedLimit": "24h",
              "maxPosts": 10})
# === end V2 wiring =========================================================

# Scrape lanes as DATA, so main.py's control flow does not change when a lane is
# added. Each entry is (label, queries, overrides): the label goes to Run_Log's
# lanes column, and the overrides go to _run_scrape() per lane.
#
# Lane A's override repeats what BASE_INPUT already says. That is deliberate: it
# makes the lane self-describing about its population, which is the entire point
# once lane B (code 69, for the F1~14 RESA/ISD tier) or lane C (code 105, for the
# ICP 02.2 consultants) lands on a different code. Both are measured and pending
# -- B needs the replenishment measurement, C needs the F1=4 rubric question
# settled -- so neither is here yet.
#
# V2 GO-LIVE FLIP (#298 wiring, #312 activation): the V2 arm is now LIVE. It was
# wired inert on 2026-08-24 (#298) and ACTIVATED the same day at maxPosts 3
# (Brent's call, accepting that a cap exhaustion can starve the live V1 lane
# until the Apify reset). main.py scrapes V2_LANE exactly like lane A, records
# carry LANE "V2", rubric_id_for_lane routes them to the V2 rubric (LANE_RUBRICS),
# and scoring stamps every row V2. Since #388 the V2 topic terms are SPLIT across
# two lanes -- V2P (28 P1+P2-non-lit terms, codes 67+69, maxPosts 10) and V2 (43
# Literacy+P3 terms, code 67, maxPosts 3) -- so theoretical_max_records is now
# 31x20 + 28x10 + 43x3 + 58x3 = 1203 and B7's ceiling recomputes automatically
# (no hand-edited threshold).
#
# TO REVERT: re-comment the `V2_LANE,` line below -- a one-line, control-flow-free
# flip back to lane A only (live theoretical_max returns to 620). The observation
# census (census_v2.py / "V2 Yield Rollup" tab) reports what this lane surfaces.
# --- Profile Watchlist lane (#348, Ch3 Person Watchlist pilot) --------------
# WIRED INERT: PW_LANE is defined here and fully mapped (LANE_RUBRICS,
# LANE_DISCOVERY, scrape-dispatch via is_profile_lane), but COMMENTED OUT of the
# active LANES list below -- exactly as the V2 arm was wired at #298. Uncommenting
# the `PW_LANE,` line is the ONE activation edit; that flip is a later human gate
# (T6/#343), deliberately NOT this ticket. Revert = re-comment that one line,
# control-flow-free.
#
# TUPLE SHAPE. Same 3-tuple as a keyword lane -- (label, <second>, overrides) --
# but the SECOND element holds AUTHOR URLs, not queries. Keeping the shape
# identical is what lets theoretical_max_records() count this lane with no special
# case: its `len(second) * maxPosts` derivation reads len(author_urls) x maxPosts
# automatically (T4/#349), and lane_id_of()/rubric_id_for_lane()/discovery_source_
# for_lane() all key off the label's "PW" id exactly as they do for a keyword lane.
#
# ROUTING (spec C2, lane-carries-its-scrape-fn). Lane id "PW" is a PROFILE lane
# (is_profile_lane), so scrape_lane_for dispatches it through _run_profile_scrape
# (the authorUrls axis, #346) instead of the keyword scrape_lane. main.py's lane
# loop calls scrape_lane_for and stays path-agnostic -- LANES-as-DATA holds; no
# main.py branch on lane id.
#
# OVERRIDES. profileScraperMode "main" is LOAD-BEARING for F1 author enrichment
# (see _run_profile_scrape's docstring -- `short` mode forces F1 Default-CLOSED);
# postedLimit "24h" matches lane A and the V2 arm; maxPosts 3 is the V2 cost-fit
# depth (#309). No authorsIndustryId/searchQueries here -- _run_profile_scrape
# deletes them (a keyword+industry filter is meaningless for a fixed author list).
#
# RURAL EDUCATION LEADERS (2026-09-22). The prior 12-person PW list was
# replaced in full with the 50 LinkedIn profiles supplied by Derek from
# "Rural K-12 Education Association 110 email verified Prospects sept 6 2025".
# URLs are canonicalised to HTTPS and preserved by profile slug. Source artifact
# and the complete active list: docs/pw_watchlist_authors_seed.md.
# The lane remains ACTIVE (#343 T6). It now runs in five author batches because
# the actor accepts at most 10 authorUrls per call. PWC_AUTHOR_URLS remains a
# separate, unchanged eight-person educational-organization leader cohort.
PW_AUTHOR_URLS: list[str] = [
    "https://www.linkedin.com/in/nancy-mangum-lel",  # Nancy Mangum
    "https://www.linkedin.com/in/edward-albert-ed-d-8b769733",  # Edward Albert, Ed.D.
    "https://www.linkedin.com/in/christopher-lagoni-81812820",  # Christopher Lagoni
    "https://www.linkedin.com/in/bill-tarleton-399b3a70",  # Bill Tarleton
    "https://www.linkedin.com/in/bonniemillswalker",  # Bonnie Walker
    "https://www.linkedin.com/in/jason-marshall-26802a1b",  # Jason Marshall
    "https://www.linkedin.com/in/greg-wyman-ba114b34",  # Greg Wyman
    "https://www.linkedin.com/in/jaime-festa-daigle",  # Jaime Festa-Daigle
    "https://www.linkedin.com/in/jen-rehse-84188b111",  # Jen Rehse
    "https://www.linkedin.com/in/aaron-fischer-25974414",  # Aaron Fischer
    "https://www.linkedin.com/in/amanda-cisar",  # Amanda Cisar
    "https://www.linkedin.com/in/kaylaschoenberg",  # Kayla Schoenberg
    "https://www.linkedin.com/in/ray-patrick-669b0840",  # Ray Patrick
    "https://www.linkedin.com/in/jeff-eide-841517134",  # Jeff Eide
    "https://www.linkedin.com/in/brandon-robinson-educleader",  # Brandon Robinson
    "https://www.linkedin.com/in/piper-riddle",  # Piper Riddle, Ed.S.
    "https://www.linkedin.com/in/hailey-winkleman",  # Hailey Winkleman
    "https://www.linkedin.com/in/jaleesacjones",  # Dr. Jaleesa Jones-Thompson
    "https://www.linkedin.com/in/patti-permenter-ed-d-2942a569",  # Dr. Patti Permenter
    "https://www.linkedin.com/in/michelle-boyle",  # Michelle Boyle
    "https://www.linkedin.com/in/erin-lafary-6b7210196",  # Erin Lafary
    "https://www.linkedin.com/in/jennyceesay",  # Jenny Ceesay
    "https://www.linkedin.com/in/margo-lababdeh-roberston",  # Margo Lababdeh-Harris
    "https://www.linkedin.com/in/rebecca-tucker-pri",  # Rebecca Tucker
    "https://www.linkedin.com/in/dreamagentry",  # Dreama Gentry
    "https://www.linkedin.com/in/johnarodgersgpc",  # Johna Rodgers
    "https://www.linkedin.com/in/bob-moore-lexington",  # Bob Moore
    "https://www.linkedin.com/in/ameliamm",  # Amelia Maniscalco
    "https://www.linkedin.com/in/alixandracarter",  # Alixandra Carter
    "https://www.linkedin.com/in/jane-hodgdon",  # Jane Hodgdon
    "https://www.linkedin.com/in/cearraselbrade",  # Cearra Sears
    "https://www.linkedin.com/in/megan-cremeans-867763b3",  # Megan Cremeans
    "https://www.linkedin.com/in/stephen-kostyo-48989238",  # Stephen Kostyo
    "https://www.linkedin.com/in/angie-boggs",  # Angie Boggs
    "https://www.linkedin.com/in/shane-garver-51458064",  # Shane Garver
    "https://www.linkedin.com/in/allen-pratt-5913688b",  # Allen Pratt
    "https://www.linkedin.com/in/velaeducationalconsultants",  # Melissa Sadorf
    "https://www.linkedin.com/in/kelli-moore5",  # Kelli Moore
    "https://www.linkedin.com/in/shondranise-rhine-lpc-phr-835b52116",  # Shondranise Rhine
    "https://www.linkedin.com/in/gary-funk-97428678",  # Gary Funk
    "https://www.linkedin.com/in/mcornettmedia",  # Michael Cornett
    "https://www.linkedin.com/in/tevinshouse",  # Tevin Shouse
    "https://www.linkedin.com/in/meautivation1221",  # Meau Jones
    "https://www.linkedin.com/in/ismaila-ceesay-jd-mpa",  # Ismaila Ceesay
    "https://www.linkedin.com/in/cici-clanton",  # Courtney Clanton
    "https://www.linkedin.com/in/sarahehakes",  # Sarah Hakes
    "https://www.linkedin.com/in/megan-parker-sutton-550954151",  # Megan Sutton
    "https://www.linkedin.com/in/taylor-mccabe-juhnke",  # Taylor McCabe-Juhnke
    "https://www.linkedin.com/in/dr-regina-washington-arthur-drph-85b0581b",  # Regina Washington-Arthur
    "https://www.linkedin.com/in/darryl-k-lester-437b64332",  # Darryl Lester
]
PW_LANE = ("PW: profile watchlist ed-leaders",
           PW_AUTHOR_URLS,
           {"profileScraperMode": "main", "postedLimit": "24h", "maxPosts": 3})

# PWC: profile watchlist -- CLUSTER (T5). The ed-org collaboration/implementation
# leaders, one per org. LIVE since T5-4 (2026-09-18): the 8 below are wired and
# PWC_LANE is ACTIVE in LANES. Identical scrape mechanics to PW_LANE (authorUrls
# axis, main mode, maxPosts 3); the only differences are this author list and the
# Discovery_Source tag (LANE_DISCOVERY below -> "Watchlist Cluster"), which keeps
# the cohort's yield measurable apart from the incumbent PW authors. Each of the 8
# was verified for current role + slug against the org's own site (2026);
# provenance docs/pwc_cluster_authors_seed.md. HELD pending, NOT below: Frederick
# Brown (Learning Forward -- person confirmed, LinkedIn slug unresolved, refused to
# guess) and SETDA's permanent ED (deferred; incumbent is interim).
PWC_AUTHOR_URLS: list[str] = [
    "https://www.linkedin.com/in/rculatta",                      # Richard Culatta (ISTE+ASCD, CEO)
    "https://www.linkedin.com/in/jean-claude-brizard-0080a810",  # Jean-Claude Brizard (Digital Promise, Pres & CEO)
    "https://www.linkedin.com/in/erinmote",                      # Erin Mote (InnovateEDU, CEO)
    "https://www.linkedin.com/in/demi-edwards-06b4b964",         # Demi Edwards (Education Reimagined, CEO & Co-Founder)
    "https://www.linkedin.com/in/amyperrydelcorvo",              # Amy DelCorvo (NYSCATE, CEO/ED)
    "https://www.linkedin.com/in/joan-wade-668b4610",            # Joan Wade (AESA, Executive Director)
    "https://www.linkedin.com/in/tammy-maginity-23645351",       # Tammy Maginity (MACUL, Executive Director)
    "https://www.linkedin.com/in/craig-spraggins-86b142256",     # Craig Spraggins (VSTE, Executive Director) -- NOT the -087890130 same-name profile
]
PWC_LANE = ("PWC: profile watchlist cluster",
            PWC_AUTHOR_URLS,
            {"profileScraperMode": "main", "postedLimit": "24h", "maxPosts": 3})

LANES = [
    ("A: code 67, literacy + mandate",
     TIER1_QUERIES + TIER2_QUERIES + MANDATE_QUERIES + CANDIDATE_QUERIES,
     {"authorsIndustryId": ["67"]}),
    V2P_LANE,  # <-- ACTIVE (#388). P1+P2 depth minus Accreditation, codes 67+69, maxPosts 10. Re-comment to turn off.
    V2_LANE,   # <-- ACTIVE (#312). Now the Literacy+P3 remainder (#388). Re-comment to turn the V2 arm off.
    PW_LANE,   # <-- ACTIVE (#343 T6). Re-comment this line to turn the Profile Watchlist arm off.
    PWC_LANE,  # <-- ACTIVE (T5-4, 2026-09-18). Cluster ed-org leaders. Re-comment to turn the cluster arm off.
    # APPENDED, not inserted, so every LANES[i]-indexed test above stays valid
    # (T4's "V2P at index 1" etc.) -- these two are the 2026-09-22 V2P split.
    V2PA_LANE,  # <-- ACTIVE. Accreditation, codes 67+68, maxPosts 10.
    V2PS_LANE,  # <-- ACTIVE. Strategic planning CANDIDATES (on trial), codes 67+11+102, maxPosts 10.
]


# LANE -> SCORING-RUBRIC BINDING, as DATA (#296). Which scoring rubric a lane's
# posts are scored on is a property OF THE LANE, declared here beside LANES
# rather than branched in scoring.run(). Keyed by LANE ID -- the part of a
# LANES label before the first ":" (lane_id_of below), the same id main.py
# already stamps into every record's QUERY fallback and now onto record["LANE"]
# (map_record's lane_id arg). scoring resolves record -> lane -> rubric id ->
# rubric FILE + version pin.
#
# TWO RUBRIC IDS. "v1" is the legacy literacy /80 rubric; "v2" is the multi-topic
# /100 arm (#294/#295). They are strings, not the rubric FILES, so this module
# stays free of scoring's file paths -- scoring owns the id->path registry
# (RUBRIC_PATHS).
#
# TOMBSTONE (#385, 2026-09-01): no ACTIVE lane scores on "v1" any more -- Lane A
# was repointed to RUBRIC_V2 when the V1 literacy scorer was retired. RUBRIC_V1
# and the v7_patched59 rubric FILE are KEPT DELIBERATELY: DEFAULT_RUBRIC_ID below
# still resolves every unmapped lane to v1 (the fail-safe), and surface_preflight
# + the offline suite still read the rubric FILE. Deletion is a separate follow-up.
RUBRIC_V1 = "v1"
RUBRIC_V2 = "v2"

# Discovery_Source values (#347, PW pilot) -- the exact analytics strings written
# into the Scored Posts / queue Discovery_Source column (core.SCORED_POSTS_COLUMNS).
# TOPIC_DISCOVERY is the default assemble_row writes for every keyword lane (A and
# the V2 arm both source by keyword); PROFILE_WATCHLIST is set by the #348 PW lane
# on its own records. Named here, beside the lane wiring that assigns them, so the
# slice the #291 measurement reads has one canonical spelling.
DISCOVERY_TOPIC_DISCOVERY = "Topic Discovery"
DISCOVERY_PROFILE_WATCHLIST = "Profile Watchlist"
# Watchlist Cluster (T5-1) -- the distinct sourcing tag for the CLUSTER lane
# (PWC_LANE below): the ed-org leaders added 2026-09. Functionally a watchlist
# source exactly like Profile Watchlist (same scoring-rescue path, same
# generation priority -- action_tier.V2_WATCHLIST_DISCOVERY_SOURCES covers both);
# the SEPARATE string exists only so the cohort's yield is measured apart from
# the incumbent PW authors (the T5 success gate slices on it). Pinned equal to
# action_tier.V2_WATCHLIST_CLUSTER_DISCOVERY_SOURCE by a tests_logic.py parity
# check, same as DISCOVERY_PROFILE_WATCHLIST.
DISCOVERY_WATCHLIST_CLUSTER = "Watchlist Cluster"

# FAIL-SAFE DEFAULT (#296 acceptance): an unmapped or unknown lane resolves to
# the V1 rubric, never V2. A lane added without a LANE_RUBRICS entry scores as
# V1 -- the live, trusted arm -- so a wiring slip can never silently route real
# supply through the experimental rubric. Making V2 the default would invert
# that risk; do not.
DEFAULT_RUBRIC_ID = RUBRIC_V1

# The binding itself. Lane A is bound to RUBRIC_V2 (#385): the V1 literacy scorer
# was retired by repointing Lane A here -- a one-line DATA edit, no control-flow
# change in scoring.run(). V2 is now the sole ACTIVE scorer across every lane
# (A, V2, PW). The V2 Topic-Discovery lane (V2_LANE, lane id "V2") and the PW
# lane are bound to RUBRIC_V2 as well; the binding is present even while a lane
# is commented out of LANES, so uncommenting stays one flip, not two.
LANE_RUBRICS: dict[str, str] = {
    "A": RUBRIC_V2,   # #385: repointed from RUBRIC_V1 (V1 literacy scorer retired)
    "V2": RUBRIC_V2,
    "V2P": RUBRIC_V2,  # #388: P1+P2 depth lane -- same V2 rubric as V2_LANE
    "V2PA": RUBRIC_V2,  # 2026-09-22: Accreditation split of V2P -- same V2 rubric
    "V2PS": RUBRIC_V2,  # 2026-09-22: Strategic Planning candidates -- same V2 rubric
    "PWC": RUBRIC_V2,  # T5: cluster watchlist scores on V2, same as PW. Present
                       # while PWC_LANE is commented out of LANES (harmless when
                       # no record carries LANE "PWC"), so T5-4 stays one flip.

    # PW (#348): the Profile Watchlist arm scores on the SAME multi-topic V2
    # rubric as the keyword V2 lane -- the pilot's economic case is measured
    # against V2 scoring. Present even while PW_LANE is commented out of LANES
    # (harmless when no record ever carries LANE "PW"), so the arm is fully routed
    # the instant the lane is uncommented -- one flip, not two. What separates the
    # two V2-scored arms in analytics is Discovery_Source (#347), not the rubric.
    "PW": RUBRIC_V2,
}


def lane_id_of(label: str) -> str:
    """The lane id: the label up to its first ':' , stripped. Pure. main.py
    computes this inline for the QUERY fallback; shared here so the id that
    keys LANE_RUBRICS is derived exactly one way."""
    return label.split(":", 1)[0].strip()


def rubric_id_for_lane(lane_id: str) -> str:
    """Resolve a lane id to its scoring-rubric id. The small pure function the
    #296 spec calls for: LANE_RUBRICS lookup with the fail-safe DEFAULT_RUBRIC_ID
    for any unmapped/blank/unknown lane (never V2). No I/O."""
    return LANE_RUBRICS.get((lane_id or "").strip(), DEFAULT_RUBRIC_ID)


# LANE -> DISCOVERY-SOURCE BINDING, as DATA (#347/#348), mirroring LANE_RUBRICS.
# The sourcing axis is a property of the LANE. Only NON-DEFAULT lanes appear here:
# every keyword lane sources by Topic Discovery, which assemble_row supplies as
# the fail-safe default (record.get(..., DISCOVERY_TOPIC_DISCOVERY)), so listing
# them would be a second source of truth for that default. The Profile Watchlist
# arm (lane id "PW") is the one lane whose source differs, so map_record stamps
# DISCOVERY_SOURCE onto its records from this map.
LANE_DISCOVERY: dict[str, str] = {
    "PW": DISCOVERY_PROFILE_WATCHLIST,
    "PWC": DISCOVERY_WATCHLIST_CLUSTER,  # T5: cluster arm's distinct sourcing tag
}


def discovery_source_for_lane(lane_id: str) -> str:
    """Resolve a lane id to its Discovery_Source analytics string. Pure, no I/O.
    Unmapped/blank/unknown -> DISCOVERY_TOPIC_DISCOVERY (the keyword default), so a
    wiring slip is labelled Topic Discovery, never blank and never mislabelled
    Profile Watchlist."""
    return LANE_DISCOVERY.get((lane_id or "").strip(), DISCOVERY_TOPIC_DISCOVERY)


# PROFILE lanes scrape by authorUrls (#346), not keyword queries. Which scrape
# PATH a lane runs on is a property of the lane, kept as DATA here (mirrors
# LANE_RUBRICS/LANE_DISCOVERY) so scrape_lane_for dispatches without main.py
# branching on lane id. FAIL-SAFE: an unmapped lane is a KEYWORD lane -- a wiring
# slip scrapes by keyword (the live, trusted path), never silently by author URL.
#
# That fail-safe is also how PWC shipped broken: T5-4 (2026-09-18) activated
# PWC_LANE and gave it LANE_RUBRICS + LANE_DISCOVERY entries but never added it
# here, so its 8 author URLs went out as keyword `searchQueries` (industry 67, no
# `authorUrls`) and returned 0 every cycle -- read as routine empty-query noise.
# A lane whose tuple holds author URLs MUST be listed here; tests_logic.py pins
# that invariant over every active LANES entry.
PROFILE_LANE_IDS = frozenset({"PW", "PWC"})


def is_profile_lane(lane_id: str) -> bool:
    """True if this lane's second tuple element holds author URLs (profile scrape),
    not keyword queries. Pure."""
    return (lane_id or "").strip() in PROFILE_LANE_IDS

# B7 (volume anomaly) ceiling, DERIVED from the configuration it bounds rather
# than written down. A literal just moves the trap: the live config is now lane A
# (31 queries x 20) + the V2P split (21 queries x 10 + 7 Accreditation x 10 +
# 5 Strategic-Planning-candidates x 10, 2026-09-22) + the V2 arm (43
# queries x 10, raised from x3 2026-09-22 -- see V2_LANE's own comment) + the
# profile arms (58 authors x 3) = 1554, so a literal tuned to a
# prior total would trip on the first run, and any literal trips again the
# moment someone changes a lane -- and whoever changes it will not be thinking
# about B7.
#
# THIS BLOCK USED TO SAY "22 queries ... is 440" IN THREE PLACES, and by
# 2026-08-13 the lane was 31 and the function returned 620; the V2 activation
# (#312) then took it to 878. The argument was right and its own illustration had
# gone stale twice -- a literal moved the trap exactly as predicted. The `count:`
# markers below are what P94 checks; see
# surface_preflight.check_query_count_claims.
#
# THESE READ THE LIVE, ACTIVE CONFIG (lane A + V2 + PW + PWC). Both profile
# watchlist arms are ACTIVE -- its 20 curated author URLs occupy the `queries`
# slot, so it adds N_authors (20) to live_queries and N_authors x maxPosts_pw
# (20 x 3 = 60) to theoretical_max_records, exactly as T4/#349 derived. max_posts
# is unchanged: it reads BASE_INPUT["maxPosts"], not the lanes, and PW's maxPosts
# 3 is below lane A's 20 anyway. check_query_count_claims derives all three by
# CALLING the code, so a stale marker fails the build.
# count: live_queries = 165
# count: max_posts = 20
# count: theoretical_max_records = 1554
#
# Derived, B7 is structurally untrippable by any legitimate config change, while
# still catching exactly what it was built for: the actor returning far more than
# we asked for. That is the only case in which len(records) can exceed the
# theoretical bound at all, and the runbook's stated reason for B7 (a query going
# viral, or the actor changing its postedLimit semantics) is precisely that case.
#
# Empirically: arms D and H together returned 384 raw records (187 + 197) against
# a 440 bound and a 594 ceiling, so the headroom is proportional rather than
# borrowed. These are FUNCTIONS, not module constants, so the derivation is live
# -- a constant computed at import cannot be shown to track the config, and
# tests_logic.py proves the tracking by appending a query and re-checking.
B7_HEADROOM = 1.35   # judgment margin for benign over-delivery, not a measurement


def theoretical_max_records() -> int:
    """The most records one cycle can legitimately return: every query in every
    lane saturating that LANE'S maxPosts cap. Lane A (31 x 20) + V2P-rest
    (21 x 10) + V2PA Accreditation (7 x 10) + V2PS Strategic-Planning
    candidates (5 x 10, 2026-09-22) + V2 (43 x 10, raised from x3
    2026-09-22 -- unmeasured, see V2_LANE's own comment) + profile watchlists
    (58 x 3) = 1554 today, with the V2P/V2PA/V2PS/V2 arms (the #388 split of
    the #312/#389 topic pool, further split 2026-09-22) and both PW/PWC
    profile arms active.

    Per-lane, not BASE_INPUT-wide, because maxPosts is an overridable key and
    _run_scrape applies each lane's overrides to the payload (scrape_probe's arm A
    already raises it to 50 through the same mechanism). Reading the global would
    understate the bound for any lane that raised it -- a lane of 31 queries at
    maxPosts 50 has a true bound of 1550, and a global read computes 620 and arms
    B7 at 837 on a perfectly legitimate configuration. That is the exact trap
    deriving the ceiling exists to remove, so the derivation has to follow the
    same override precedence _run_scrape does.

    A PROFILE lane (the Profile Watchlist arm, #348) is counted by this SAME
    expression with NO special case: its author-URL list lives in the second tuple
    element -- the `queries` slot a keyword lane uses -- so `len(queries)` reads
    N_authors and the term is N_authors x maxPosts_pw (T4/#349). That is the whole
    reason PW_LANE keeps the keyword lane's tuple shape. Now that PW is active
    (#343 T6) it contributes N_authors x maxPosts_pw; adding one author URL raises
    the bound by exactly maxPosts_pw, with no literal to hand-edit -- so the
    watchlist can never grow its way into a B7 trip. Any change to the curated list
    size must re-bump the `count:` markers above (they read the LIVE, active
    config)."""
    return sum(len(queries) * (overrides or {}).get("maxPosts", BASE_INPUT["maxPosts"])
               for _, queries, overrides in LANES)


def b7_ceiling() -> int:
    """B7's trip threshold. Above the theoretical max by B7_HEADROOM, so only an
    actor anomaly can cross it."""
    return int(theoretical_max_records() * B7_HEADROOM)


def _token() -> str:
    return os.environ["APIFY_TOKEN"]


def _auth_headers() -> dict:
    """The Apify credential as an `Authorization: Bearer` HEADER (Apify supports
    both this and a `?token=` query param). NEVER send it as a query param: a
    requests HTTPError's message embeds the full request URL, main.py writes that
    message into Run_Log Notes, and run_log.alert can put it in a GitHub issue.
    That is how the live token sat in plain text in three Run_Log cells
    (2026-08-24, 09-17, 09-25) until redacted by hand on 2026-09-25. A header
    never appears in the URL, so an error message cannot carry it."""
    return {"Authorization": f"Bearer {_token()}"}


_TERMINAL = ("SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT")


# PRIVATE as of this refactor: scrape_lane is now THE ONE SEAM, and every
# substitution point in the repo used to sit one level below it, at this
# function. That is not a hypothetical risk -- it is exactly how three
# measurement harnesses (keyword_yield.py, measure_keyword_candidates.py and
# scrape_probe.py) ended up on the un-retried path without anyone
# deciding that on purpose, and every "measured dead keyword" verdict this
# project holds was taken that way. Renaming this private does not close that
# hole by itself -- it is a CONVENTION, not enforcement. Python does not stop
# `from .apify_client import _run_scrape`, and scrape_probe.py already imports
# `_token`, a private of exactly this shape, for its own probing needs. What
# the underscore buys is that reaching the raw path now requires writing an
# explicit, greppable, code-reviewable import of a name that says "private" on
# its face -- instead of calling a function that looked like the normal way in.
def _run_scrape(queries: list[str], timeout_s: int = 1800,
                overrides: dict | None = None) -> dict:
    """Start an actor run and poll to completion. Returns the run object
    (contains defaultDatasetId and finishedAt). Retry policy per the module
    header: bounded retry on start, fault-tolerant ticks on the poll.

    overrides carries each lane's own actor input. PRODUCTION USES IT as of
    2026-07-27 (main.py passes LANES[i][2]); before that it was probe-only. A key
    mapped to None is DELETED from the payload rather than sent as null, which is
    how scrape_probe's arm E drops authorsIndustryId to see the unfiltered author
    population.

    BASE_INPUT is module-level and shared. dict() copies it shallowly, and the
    loop below only ever rebinds keys -- it never mutates a nested value in
    place -- so an override cannot leak into the next call. That guarantee is now
    load-bearing for LIVE SCRAPING, not just for the probe: a leak would carry one
    lane's industry code into the next lane and into every later cycle, with
    nothing in the diff to show for it. tests_logic.py asserts it both ways."""
    payload = dict(BASE_INPUT)
    payload["searchQueries"] = queries
    for key, value in (overrides or {}).items():
        if value is None:
            payload.pop(key, None)
        else:
            payload[key] = value
    resp = _request_with_retry(
        "POST", f"{APIFY_BASE}/acts/{ACTOR_ID}/runs",
        max_retries=START_RETRIES,
        headers=_auth_headers(),
        json=payload,
        timeout=60,
    )
    run = resp.json()["data"]
    run_id = run["id"]

    deadline = time.time() + timeout_s
    consecutive_failures = 0
    while time.time() < deadline:
        try:
            r = requests.get(
                f"{APIFY_BASE}/actor-runs/{run_id}", headers=_auth_headers(), timeout=60
            )
            if r.status_code in _RETRYABLE_STATUS:
                raise requests.HTTPError(f"{r.status_code} on poll", response=r)
            r.raise_for_status()
        except (_TRANSPORT_ERRORS + (requests.HTTPError,)) as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if isinstance(exc, requests.HTTPError) and status not in _RETRYABLE_STATUS:
                raise  # a real 4xx (bad token, deleted run) will not heal
            consecutive_failures += 1
            _count_retry(_classify(getattr(exc, "response", None) or exc), 0.0)
            if consecutive_failures > POLL_FAULT_TOLERANCE:
                raise RuntimeError(
                    f"Apify poll for run {run_id}: {consecutive_failures} consecutive "
                    f"failures (last: {exc}); giving up."
                ) from exc
            print(f"Apify poll blip {consecutive_failures}/{POLL_FAULT_TOLERANCE} "
                  f"({exc}); next tick retries.")
            time.sleep(20)
            continue
        consecutive_failures = 0
        run = r.json()["data"]
        if run["status"] in _TERMINAL:
            break
        time.sleep(20)
    if run["status"] not in _TERMINAL:
        # Deadline hit while the actor is still running: without an abort the
        # orphan keeps burning Apify credit invisibly. Best-effort only -- the
        # abort failing must not mask the timeout error itself.
        try:
            requests.post(f"{APIFY_BASE}/actor-runs/{run_id}/abort",
                          headers=_auth_headers(), timeout=30)
        except requests.RequestException:
            pass
        raise RuntimeError(
            f"Apify run {run_id} still {run['status']} after {timeout_s}s; abort requested"
        )
    if run["status"] != "SUCCEEDED":
        raise RuntimeError(f"Apify run {run_id} ended {run['status']}")
    return run


def fetch_items(dataset_id: str) -> list[dict]:
    """Offset-paginated fetch. Stops on a short page; sums actual items."""
    items: list[dict] = []
    offset = 0
    while True:
        r = _request_with_retry(
            "GET", f"{APIFY_BASE}/datasets/{dataset_id}/items",
            max_retries=MAX_RETRIES,
            headers=_auth_headers(),
            params={
                "format": "json",
                "clean": "true",
                "offset": offset,
                "limit": FETCH_PAGE_SIZE,
            },
            timeout=120,
        )
        page = r.json()
        items.extend(page)
        if len(page) < FETCH_PAGE_SIZE:
            return items
        offset += FETCH_PAGE_SIZE


def _dig(d: dict, *path, default=None):
    cur = d
    for key in path:
        if not isinstance(cur, dict) or key not in cur or cur[key] is None:
            return default
        cur = cur[key]
    return cur


def _profile_handle(url: object) -> str:
    """The LinkedIn public identifier in a `/in/<handle>` profile URL, normalised
    (lower-cased, surrounding slashes stripped). "" when `url` is not a string or
    carries no `/in/` segment. Shared by is_own_profile_post so the target handle
    and the author's own publicIdentifier are compared after the same
    normalisation."""
    if not isinstance(url, str):
        return ""
    match = re.search(r"/in/([^/?#]+)", url)
    return _norm_handle(match.group(1)) if match else ""


def _norm_handle(value: object) -> str:
    return value.strip().strip("/").lower() if isinstance(value, str) else ""


def is_own_profile_post(item: dict) -> bool:
    """PROFILE-lane data-quality guard (#354 Defect 2). An `authorUrls` scrape
    returns more than the target's own posts: the target's RESHARES (which the
    actor attributes to the ORIGINAL author, not the watchlisted person) and
    ORG-PAGE posts (author.type=="company", null publicIdentifier). Both are the
    WRONG author for a PERSON watchlist -- commenting on them means addressing the
    wrong voice (and sometimes the wrong geography, e.g. a UK reshare under a US
    head) and polluting net-new/dedup + eligible-rate stats.

    The queried profile is carried on every profile item as `query.targetUrl`.
    Keep an item only when `author.publicIdentifier` matches that URL's handle;
    org posts (null/company id) and reshares (a different id) both fail the one
    match, so a single filter drops both -- cleaner than special-casing
    `type=="company"` and `repostedBy` separately.

    FAIL-OPEN by construction: an item with no derivable target handle returns
    True. That covers every KEYWORD-lane item (no `query.targetUrl`), making this
    a no-op off the profile lanes, and it means a URL-format change degrades to
    "keep" rather than a silent supply collapse. This only ever DROPS when it can
    positively name a mismatch."""
    target_handle = _profile_handle(_dig(item, "query", "targetUrl"))
    if not target_handle:
        return True
    author = item.get("author")
    pid = _norm_handle(author.get("publicIdentifier")) if isinstance(author, dict) else ""
    return pid == target_handle


# ICP_Watchlist [2026-09-22]. IDENTITY, not lane. DISCOVERY_SOURCE (defined
# above, PW_LANE/PWC_LANE section) names how a post was SCRAPED -- the PW/PWC
# lanes target these URLs directly. It says nothing about a post that reaches
# Scored Posts some OTHER way: same person, same topic, but surfaced by a
# keyword lane (A/V2/V2P) instead. That post carries
# Discovery_Source="Topic Discovery" today, and if the PW lane ALSO caught it
# the same cycle, dedup() keeps whichever copy sorts first in LANES (Lane A
# precedes PW), so the watchlist identity can be lost entirely -- a PW
# author's post that scores too low to Engage becomes invisible with no way
# to filter it back into view. is_icp_watchlist_author answers "is this
# author on the list", independent of lane, so map_record can stamp it
# regardless of which lane's copy survives.
#
# PW ONLY, not PW+PWC (Derek, 2026-09-22): PWC is a deliberately separate
# cohort whose yield T5-1 exists to measure apart from PW; folding it into
# one combined flag would blur that split. Extend the frozenset below (not a
# second flag) if that scope ever changes.
#
# Reuses _profile_handle/_norm_handle (#354, both defined above) so an
# author's publicIdentifier and a watchlist URL are compared after the exact
# same normalisation is_own_profile_post already relies on -- one
# canonicalisation, not two.
_PW_WATCHLIST_HANDLES: frozenset[str] = frozenset(
    _profile_handle(u) for u in PW_AUTHOR_URLS)


def is_icp_watchlist_author(item: dict) -> bool:
    """True when `item`'s author is on the PW watchlist, by publicIdentifier
    -- independent of which lane `item` was actually scraped through (a
    keyword-lane item can match this just as a PW-lane item can). Reads
    `item["author"]["publicIdentifier"]` directly rather than a pre-built
    author_fields dict so this has no ordering dependency on map_record's
    other author-field construction. Default-CLOSED: a missing/malformed
    author or publicIdentifier normalises to "", which cannot match any real
    watchlist handle (the frozenset never contains ""), so this only ever
    returns True on a positive, exact handle match -- never a guess."""
    author = item.get("author")
    pid = _norm_handle(author.get("publicIdentifier")) if isinstance(author, dict) else ""
    return bool(pid) and pid in _PW_WATCHLIST_HANDLES


def _parse_finished_at(finished: str) -> datetime:
    """Normalise a run's `finishedAt` string to an aware UTC datetime. Shared
    by scrape_lane's two calls (initial + retry) so the max() below is well
    defined regardless of which one the API happens to answer first."""
    finished_at = datetime.fromisoformat(finished.replace("Z", "+00:00"))
    if finished_at.tzinfo is None:
        finished_at = finished_at.replace(tzinfo=timezone.utc)
    return finished_at


# P85, 2026-08-12: SPLIT EACH LANE CALL INTO BATCHES OF <= SCRAPE_BATCH_SIZE.
#
# THE MEASUREMENT. Cycle 31607801791 (2026-08-12), reconstructed from the Apify
# bill because nothing in the repo records per-query outcomes for a production
# cycle. The vendor's pay-per-event schedule makes this exact: post $0.002 +
# main profile $0.002 = $0.004/post, 0-result query $0.001, actor start
# $0.00005. Solving cost = 0.004*posts + 0.001*zeros + 0.00005 against
# Run_Log's 45 posts and the 11 distinct strings in Scored Posts column AA has
# ONE solution:
#
#   main call   18 queries -> 10 returned (25 posts),  8 returned ZERO  (44%)
#   retry call   8 queries ->  1 returned (20 posts),  7 returned ZERO
#   net         18 queries -> 11 produced posts,       7 still empty    (39%)
#
# Three independent checks agree: posts sum to Run_Log's 45, zero-charges sum
# to the $0.015 residual, producing queries sum to column AA's 11 distinct.
#
# WHY BATCH. The serial arm -- one query per actor call, which is what
# keyword_yield.py and measure_keyword_candidates.py both do
# (`_run_scrape([keyword])`) -- reads a 30.0% zero rate on demonstrably-alive
# keywords, 12 of 40 draws across two designs
# (docs/step1_serial_baseline_2026-08-12.md). Production at 18-in-one-call read
# 44% first-pass on the cycle above. If that gap is concurrency, a smaller
# batch recovers supply for almost nothing: one extra actor start is $0.00005,
# so 18 queries in two batches costs a twentieth of a cent more than one.
#
# 10 IS NOT DERIVED FROM ANYTHING. It is below production's 18 and above the
# serial 1, and it splits the current lane into two even-ish batches. What
# WOULD derive it is a batch-size sweep, which nobody has run. Do not write
# this number down as measured.
#
# THIS IS A PARTITION, NOT A LOOP. scrape_lane's docstring says "RETRY EXACTLY
# ONCE. NEVER LOOP", and that policy is untouched: every query appears in
# exactly one first-pass batch and at most one retry batch, so it is still
# attempted at most twice, exactly as before.
#
# B7 IS UNAFFECTED, and this is the check to redo if the function changes
# again. theoretical_max_records() bounds a lane at len(queries) * maxPosts.
# Batching repartitions which call a query rides in; it does not let any query
# ride in two first-pass calls. A query still contributes records from at most
# one first call plus at most one retry, so the merged count still cannot
# exceed the bound and a legitimate cycle still cannot arm B7.
#
# MEASURED 2026-08-12, SAME DAY, AND THE HYPOTHESIS DID NOT HOLD. Cycle
# 31615609253 ran the first batched lane 90 minutes after 31607801791 ran the
# last unbatched one. Read off Run_Log's Notes column, which records this in
# plain text -- no billing reconstruction needed (the reconstruction was done
# anyway and agreed exactly, 8/1/7, which is how the method got validated):
#
#   |                     | unbatched (18) | batched (10+8) |
#   | first-pass zeros    | 8 of 18 (44%)  | 11 of 18 (61%) |
#   | recovered by retry  | 1              | 4              |
#   | STILL EMPTY AFTER   | 7              | 7              |
#
# **Net identical -- and the SAME seven queries both times**, byte for byte:
# #scienceofreading, MTSS literacy, classroom phonics instruction, district
# literacy team, chronic absenteeism district, dyslexia screening, sustaining
# implementation schools. An identical still-missing set across two different
# batch structures is evidence those seven are GENUINELY EMPTY in the 24h
# window, not draw-lost -- so the zero-return bug matters less in production
# than the serial studies implied, and the retry was already absorbing it.
# Confounded: cycle 2 ran on the same 24h window, 37 of 43 posts cross-run
# duplicates. One dirty datapoint, not a verdict.
#
# **THE ORIGINAL "REVERT IF IT DOES NOT MOVE" INSTRUCTION IS WITHDRAWN, AND
# THE REASON THIS CODE STAYS HAS CHANGED. Do not revert it on the zero rate.**
# It is kept because P86 takes the lane to 31 queries, and batching bounds
# concurrency at <= 10 instead of 31 -- a variable nobody has measured at 31,
# on a lane whose supply is the pipeline's binding constraint. That reason is
# independent of the zero-rate hypothesis, which is why it survives the
# hypothesis failing. Cost of keeping it is ~$0.003/cycle (two extra actor
# starts plus the 3 extra first-pass zero charges), about $1/year.
#
# If P86's candidates are ever cut back to a lane of <= 10, this constant stops
# doing anything and CAN be reverted -- on that ground, not on the zero rate.
SCRAPE_BATCH_SIZE = 10


def _batched(queries: list[str]) -> list[list[str]]:
    """Consecutive chunks of at most SCRAPE_BATCH_SIZE, order preserved.

    An EMPTY query list yields one empty batch, not zero batches, so
    scrape_lane makes exactly the same single call it made before P85 for that
    input. Returning [] instead would silently make an empty lane do nothing
    and leave finished_at unset."""
    return [queries[i:i + SCRAPE_BATCH_SIZE]
            for i in range(0, len(queries), SCRAPE_BATCH_SIZE)] or [list(queries)]


@dataclass(frozen=True)
class ScrapeRun:
    """One actor call's own facts -- one instance per `_run_scrape`
    invocation, first-pass batch or retry batch alike. Exists so per-run
    metadata (what did THIS call cost, what dataset did it write) survives
    past the merge into ScrapeResult.items, instead of being discarded the
    moment the items are pooled.

    `usage_total_usd` is why this is worth keeping at all: the vendor's
    pay-per-event schedule prices a zero-result run at exactly $0.00105,
    which makes per-query zero rates readable for free straight off this
    field, retention-proof, instead of being reconstructed after the fact
    from an Apify bill (which is how the 2026-08-12 measurement that led to
    batching had to be done -- see SCRAPE_BATCH_SIZE's comment)."""
    run_id: str | None
    dataset_id: str | None
    usage_total_usd: float | None


@dataclass(frozen=True)
class ScrapeResult:
    """What one scrape_lane call produced. It reports; it decides nothing --
    facts and named absences only, same register as AuthorProfile and
    PostingAccount. Nothing here judges whether a lane's yield was good,
    whether a query is dead, or what to do about it; that judgment stays
    with the caller.

    `runs` carries ONE ENTRY PER ACTOR CALL, across every batch AND the
    retry pass -- there are N runs per scrape_lane call, not one.
    SCRAPE_BATCH_SIZE alone makes a 31-query lane four first-pass runs
    before any retry batch is even counted.

    `retried` is a NAMED ABSENCE, and it exists because `still_missing == ()`
    is ambiguous on its own: it means "nothing stayed empty" when a retry ran
    and "no retry was attempted" (raw=True) when one did not. `retried` is
    the only thing that separates those two readings. A caller that reads
    `still_missing` without reading `retried` can silently treat a raw,
    un-retried result as a clean one -- which is the exact failure mode this
    whole refactor exists to make impossible to reach by accident.

    `first_call_counts` / `retry_counts` stay plain dicts, not frozen ones:
    `frozen=True` on the dataclass prevents rebinding the FIELD, not
    mutating the mapping it points to, and typing them as some frozen-map
    wrapper would be a claim about immutability the type does not actually
    make.

    Per-run metadata lives here, on `runs`, rather than being dug out of the
    Apify run-list API after the fact, because it carries a measurement that
    is otherwise expensive to recover: a zero-result run costs exactly
    $0.00105 on the vendor's pay-per-event schedule, which makes per-query
    zero rates readable for free off `runs` and retention-proof -- no need
    to reconstruct them from a bill days later, the way the batching change
    above had to be justified."""
    items: tuple[dict, ...]
    finished_at: datetime | None
    requested: tuple[str, ...]
    first_call_counts: dict[str, int]
    missing: tuple[str, ...]
    retry_counts: dict[str, int]
    still_missing: tuple[str, ...]
    runs: tuple[ScrapeRun, ...]
    retried: bool


def total_usage_usd(runs: "tuple[ScrapeRun, ...]") -> float:
    """Sum `usage_total_usd` across `runs` -- the ACTUAL Apify vendor USD for
    every actor call a lane made, first-pass batches and retries alike (#279,
    2026-08-21). A run whose usage_total_usd is None (the vendor did not
    report it for that call) contributes 0, not a skip and not a crash: one
    unreported run must not silently swallow every other run's real cost.
    Pure and total -- an empty `runs` sums to 0.0, never raises."""
    return sum(r.usage_total_usd for r in runs if r.usage_total_usd is not None)


# --- Profile Watchlist scrape (#346, Ch3 Person Watchlist pilot) -----------
# The actor caps `authorUrls` at 10 per run (measured 2026-08-27: 123 seed URLs
# required 13 batches). This is the ACTOR'S HARD INPUT CAP on the author axis,
# and it is DELIBERATELY a separate constant from SCRAPE_BATCH_SIZE -- that one
# is a concurrency choice for keyword queries (see its comment), this one is a
# vendor limit on a different input. Both are 10 today; do not collapse them,
# and do not "derive" one from the other -- a change to either must not silently
# move the other.
PROFILE_AUTHOR_URLS_MAX = 10


def _author_batched(urls: list[str]) -> list[list[str]]:
    """Consecutive chunks of at most PROFILE_AUTHOR_URLS_MAX, order preserved.
    An EMPTY list yields one empty batch, not zero -- mirrors `_batched`, so a
    caller still makes exactly one honest actor call rather than silently doing
    nothing (which would also leave finished_at unset)."""
    return [urls[i:i + PROFILE_AUTHOR_URLS_MAX]
            for i in range(0, len(urls), PROFILE_AUTHOR_URLS_MAX)] or [list(urls)]


@dataclass(frozen=True)
class ProfileScrapeResult:
    """What one `_run_profile_scrape` produced -- facts only, same reporting
    register as ScrapeResult (it reports, it decides nothing).

    It carries NONE of ScrapeResult's per-query missing/retry fields on purpose:
    the profile lane scrapes by `authorUrls`, which the actor does not echo per
    item the way it echoes `query.search`, so there is no keyword-empty signal
    to detect and no single-retry policy to run here. Fabricating those fields
    would be a claim about a mechanism this lane does not have.

    `runs` carries ONE ScrapeRun per batch call (ceil(N/10) of them), so
    `total_usage_usd(result.runs)` reads the vendor cost for free, exactly as it
    does for the keyword lane."""
    items: tuple[dict, ...]
    finished_at: datetime | None
    runs: tuple[ScrapeRun, ...]


def _run_profile_scrape(author_urls: list[str], overrides: dict | None = None,
                        timeout_s: int = 1800) -> ProfileScrapeResult:
    """Scrape posts BY AUTHOR PROFILE URL (#346, Person Watchlist pilot).

    Same actor as the keyword lanes (harvestapi~linkedin-post-search) on a
    DIFFERENT input axis: `authorUrls` + `profileScraperMode: "main"`, with
    `searchQueries` and `authorsIndustryId` REMOVED -- a keyword+industry filter
    is meaningless for a fixed author list. `main` mode is LOAD-BEARING: it
    returns the author enrichment F1 scores on (headline/country/followers/
    experience), validated 2026-08-27 (resolves H5). The cheaper `short` mode
    drops it and forces F1 Default-CLOSED (#260) -- do not switch to it to save
    the ~$0.002/profile.

    The actor caps `authorUrls` at PROFILE_AUTHOR_URLS_MAX (10), so this
    partitions the list into ceil(N/10) batches, runs each through `_run_scrape`'s
    own start/poll/retry/abort machinery, and UNIONS the datasets. It does NOT
    reuse `scrape_lane`: that function's per-query empty-return retry keys off the
    actor's echoed `query.search`, which a profile scrape does not produce, so the
    detection would read every item as unattributed and fire a paid full retry.

    ISOLATION: each batch builds its OWN fresh `overrides` dict, so one batch's
    `authorUrls` can never leak into the next -- the same guarantee `_run_scrape`
    makes with its BASE_INPUT copy, preserved one level up here."""
    items: list[dict] = []
    runs: list[ScrapeRun] = []
    finished_at: datetime | None = None
    for batch in _author_batched(list(author_urls)):
        ov = {
            "searchQueries": None,      # delete: not a keyword scrape
            "authorsIndustryId": None,  # delete: the author list is already fixed
            "authorUrls": list(batch),
            "profileScraperMode": "main",
        }
        ov.update(overrides or {})      # caller (e.g. maxPosts depth) wins, per batch
        run = _run_scrape([], overrides=ov, timeout_s=timeout_s)
        ds = run.get("defaultDatasetId")
        if ds:
            items.extend(fetch_items(ds))
        finished = run.get("finishedAt")
        if finished:
            fa = _parse_finished_at(finished)
            finished_at = fa if finished_at is None else max(finished_at, fa)
        runs.append(ScrapeRun(run_id=run.get("id"), dataset_id=ds,
                              usage_total_usd=run.get("usageTotalUsd")))
    return ProfileScrapeResult(items=tuple(items), finished_at=finished_at,
                               runs=tuple(runs))


def scrape_lane(queries: list[str], overrides: dict | None = None,
                 timeout_s: int = 1800, raw: bool = False) -> ScrapeResult:
    """Run one lane end-to-end -- start, fetch, detect and recover per-query
    empty returns -- and hand back everything main.py's lane loop needs.

    THE BUG THIS EXISTS FOR: harvestapi/linkedin-post-search intermittently
    returns ZERO rows for an individual query with no error -- the run
    SUCCEEDS, the dataset just has nothing for that query. Measured
    2026-08-11 across two runs of the live 15-query lane, 7 minutes apart:
    the SAME 6 queries returned byte-identical counts both times (ruling out
    ordinary ranking noise) while the other 7-9 queries read 0 in one run
    and their normal count in the other. Production runs a whole lane as ONE
    actor call, so a per-query empty return used to be invisible -- the lane
    just looked like a slightly thin day.

    Detection reads `query.search` off the RAW item via `_dig`, BEFORE
    map_record() is called on it. map_record()'s QUERY field falls back to
    a lane-level placeholder when `query.search` is absent, which would make
    every item look "attributed" and erase exactly the signal this function
    needs -- so this function must look at the raw items itself.

    RETRY EXACTLY ONCE. NEVER LOOP. A query can be legitimately empty --
    "sustaining implementation schools" returned 0 in both measurement runs
    above and 1 post in a whole week in the 2026-08-09 keyword-effectiveness
    study -- and a genuinely-dead query would retry every cycle forever
    under a looping policy. That is accepted deliberately: retrying an empty
    query costs about $0.001 (one more actor run returning ~0 posts against
    ~$0.004/post), so paying it once per cycle for a structurally-quiet
    query is cheap. Do not add a max-retry constant or a while-loop here --
    "retry once" is the entire policy, by design, forever.

    finished_at is the MAX across the initial call and the retry call (if
    one ran), for the same reason main.py already maxes across lanes: an
    earlier clock understates Age_Hours and misdates Scrape_Date (see the
    module docstring and main.py's own comment on the lane loop). A retry
    that happens to finish EARLIER than the first call must not pull the
    clock backward.

    B7 NOTE (read theoretical_max_records()'s derivation comment first): the
    retry re-runs ONLY the queries that came back with exactly zero, so a
    query can contribute records from at most one of the two calls, never
    both. The merged item count therefore cannot exceed
    theoretical_max_records()'s per-lane bound (len(queries) * that lane's
    maxPosts) -- a legitimate retry can never arm B7. If any change to this
    function could ever make that false, fix the function; do not loosen the
    ceiling to compensate.

    B7 PRECONDITION, STATED BUT NOT VERIFIED: the bound above only holds if
    `missing` is computed correctly, and `missing` is computed by EXACT
    STRING MATCH against the actor's own echoed `query.search`. Nothing here
    verifies that field stays present and unnormalised. If the actor ever
    stops echoing it, or starts echoing a normalised form (case-folded,
    trimmed, reordered), every query would read as missing, a full retry
    would fire every cycle at doubled spend, silently, and unattributed
    items would arrive from BOTH the first-pass and retry calls -- which
    breaks the very non-overlap the B7 note above depends on. This is a
    known unverified precondition, not something this change fixes.

    THE `raw` ARGUMENT. `raw=False` (the default) is retry-on: it is
    unabridged from this function's pre-refactor behaviour, and production
    reads this path. `raw=True` runs the first pass only and returns
    whatever came back, no retry call made at all.

    Both readings are wanted, but they answer different questions: retried
    answers "what is this string worth IN PRODUCTION", raw answers "how
    UNRELIABLE is the actor on this string". `retried` being the *default*,
    and the *easiest* path to reach (a bare `_run_scrape([keyword])` call,
    no retry logic to opt into), is what corrupted the dead-keyword corpus
    this project has been correcting ever since P82 added the retry here.
    The trigger case, worth naming so it is not repeated: "elementary
    reading teacher" read zero on the un-retried path in two separate paid
    studies, then scored 71 (Engage) in production hours later. Prefer
    `raw=False` for any claim about whether a keyword is alive; reach for
    `raw=True` only when the question is explicitly about the actor's own
    reliability, not about a specific string's worth.

    Returns a ScrapeResult (see its docstring for what each field reports
    and, for `retried`, why it exists as a named absence rather than being
    inferred from `still_missing`)."""
    items: list[dict] = []
    finished_at = None
    first_call_counts: dict[str, int] = {}
    runs: list[ScrapeRun] = []
    for batch in _batched(queries):
        run = _run_scrape(batch, timeout_s=timeout_s, overrides=overrides)
        runs.append(ScrapeRun(run_id=run.get("id"),
                              dataset_id=run.get("defaultDatasetId"),
                              usage_total_usd=run.get("usageTotalUsd")))
        batch_finished = _parse_finished_at(run.get("finishedAt", ""))
        finished_at = (batch_finished if finished_at is None
                       else max(finished_at, batch_finished))
        batch_items = fetch_items(run["defaultDatasetId"])
        for item in batch_items:
            q = _dig(item, "query", "search")
            if q is not None:
                first_call_counts[q] = first_call_counts.get(q, 0) + 1
        items.extend(batch_items)
    missing = [q for q in queries if q not in first_call_counts]

    retry_counts: dict[str, int] = {}
    still_missing: list[str] = []
    retried = False
    if missing and not raw:
        retried = True
        # The retry is batched too, on the same ceiling. Each missing query
        # appears in exactly ONE retry batch, so this is still "retry once"
        # per query -- a partition, not a loop.
        for batch in _batched(missing):
            retry_run = _run_scrape(batch, timeout_s=timeout_s, overrides=overrides)
            runs.append(ScrapeRun(run_id=retry_run.get("id"),
                                  dataset_id=retry_run.get("defaultDatasetId"),
                                  usage_total_usd=retry_run.get("usageTotalUsd")))
            retry_finished_at = _parse_finished_at(retry_run.get("finishedAt", ""))
            finished_at = max(finished_at, retry_finished_at)
            retry_items = fetch_items(retry_run["defaultDatasetId"])
            for item in retry_items:
                q = _dig(item, "query", "search")
                if q is not None:
                    retry_counts[q] = retry_counts.get(q, 0) + 1
            items.extend(retry_items)
        still_missing = [q for q in missing if q not in retry_counts]

    return ScrapeResult(
        items=tuple(items),
        finished_at=finished_at,
        requested=tuple(queries),
        first_call_counts=first_call_counts,
        missing=tuple(missing),
        retry_counts=retry_counts,
        still_missing=tuple(still_missing),
        runs=tuple(runs),
        retried=retried,
    )


def scrape_lane_for(label: str, queries: list[str], overrides: dict | None = None,
                    timeout_s: int = 1800) -> ScrapeResult:
    """Dispatch ONE lane to its scrape path by lane id, returning a ScrapeResult
    either way so main.py's lane loop stays path-agnostic (spec C2,
    lane-carries-its-scrape-fn -- no branch in main.py).

    KEYWORD lanes -> scrape_lane unchanged (production's path, byte-for-byte).

    A PROFILE lane (is_profile_lane, e.g. "PW", #348) -> _run_profile_scrape (the
    authorUrls axis, #346). Its `queries` slot holds AUTHOR URLs (same tuple shape,
    T4/#349). The ProfileScrapeResult is adapted into a ScrapeResult whose per-query
    missing/retry fields are EMPTY -- ABSENCES, not zeros: the author axis has no
    echoed `query.search`, so there is no per-query empty-return signal to detect
    and no single-retry pass to run (see ProfileScrapeResult's docstring). retried
    is False because no retry mechanism exists on this path, which is the truthful
    reading of retried per ScrapeResult's docstring (a raw, un-retried result).
    `requested` carries the author URLs -- what this lane actually asked for."""
    if is_profile_lane(lane_id_of(label)):
        pr = _run_profile_scrape(list(queries), overrides=overrides,
                                 timeout_s=timeout_s)
        return ScrapeResult(
            items=pr.items,
            finished_at=pr.finished_at,
            requested=tuple(queries),
            first_call_counts={},
            missing=(),
            retry_counts={},
            still_missing=(),
            runs=pr.runs,
            retried=False,
        )
    return scrape_lane(list(queries), overrides=overrides, timeout_s=timeout_s)


def map_record(item: dict, query_fallback: str = "", lane_id: str = "") -> dict:
    """Apify record -> rubric fields per field_map.md. POST_TEXT_FULL and
    POST_TEXT_SCORING are created here as two distinct values and must never
    be collapsed (the gist-in-sheet bug this pipeline already paid for once).

    `lane_id` (#296) stamps record["LANE"] with the lane the post was scraped
    from, so scoring.run() can group records by their lane's scoring rubric
    (rubric_id_for_lane). Defaults to "" -- an unstamped record resolves to the
    fail-safe V1 rubric, which keeps every existing caller and test that omits
    it scoring exactly as before."""
    content = item.get("content")  # may be None: null-content guard downstream
    full = content if isinstance(content, str) else None
    scoring = None
    if full is not None:
        scoring = full if len(full) <= 400 else full[:400] + "[...]"
    record = {
        # 7 author fields, placeholder values overwritten below by
        # author_profile.build(...).as_rubric_fields() -- kept here so the
        # key SET (what downstream, the sheet writer and _post_block, see)
        # is defined in one place, independent of what the profile builder
        # returns.
        "AUTHOR_NAME": "",
        "AUTHOR_HEADLINE": "",
        "AUTHOR_FOLLOWERS": None,
        "AUTHOR_LINKEDIN_URL": "",
        "ORG_ACCOUNT": False,
        "AUTHOR_LOCATION": "",
        "AUTHOR_CURRENT_COMPANY": "",
        "AUTHOR_CONCURRENT_COMPANIES": "",
        "AUTHOR_DATA_GAPS": "",
        "POST_TEXT_FULL": full,          # raw content -> the sheet (5000 cap at write)
        "POST_TEXT_SCORING": scoring,    # 400-char cut -> scoring ONLY, never the sheet
        "POST_DATE": _dig(item, "postedAt", "date", default=""),
        "POST_LIKES_COUNT": _dig(item, "engagement", "likes"),
        "POST_COMMENTS_COUNT": _dig(item, "engagement", "comments"),
        "POST_URL": item.get("linkedinUrl", ""),
        "QUERY": _dig(item, "query", "search", default=query_fallback),
        "TYPE": item.get("type", ""),
        # LANE (#296): the scrape lane this post came from. Scoring resolves it
        # to a rubric id via rubric_id_for_lane(); blank -> fail-safe V1.
        "LANE": lane_id,
    }
    # The 7 author fields come from author_profile.build(), not _dig(): _dig
    # is dict-only and author.experience is a LIST (see module docstring),
    # which is why AUTHOR_CURRENT_COMPANY used to read blank on ~100% of
    # rows. as_rubric_fields() returns 9 keys and record now carries all 9 of
    # those keys up front, so map_record()'s output key set is 17 (was 15).
    #
    # Historically (through Patch 51) AUTHOR_CONCURRENT_COMPANIES and
    # AUTHOR_DATA_GAPS were deliberately dropped here by the `if key in
    # record` guard: they were not part of map_record()'s existing key set,
    # and this record feeds both the sheet writer and _post_block, so adding
    # keys was treated as a schema change out of scope for that fix.
    # Patches 52/53/54 shipped the 15-key scoring contract that needs both
    # fields, so that reasoning has expired -- both are now seeded above and
    # pass the guard like every other author field.
    # rescore_sample.build_fixed_record() still has the same `if key in
    # fixed_record or key in extra_keys` guard shape, but as of this patch
    # its normal (non-extended) path is unaffected by the distinction: since
    # map_record() itself now carries all 17 keys, `key in fixed_record` is
    # already true for AUTHOR_CONCURRENT_COMPANIES/AUTHOR_DATA_GAPS before
    # `extra_keys` is even consulted. `extended_only_keys()` -- the source of
    # `extra_keys` -- now computes to the empty set for the same reason this
    # comment describes, and extended mode is retired (see rescore_sample.py's
    # module docstring).
    author_fields = author_profile.build(item.get("author")).as_rubric_fields()
    for key, value in author_fields.items():
        if key in record:
            record[key] = value
    # DISCOVERY_SOURCE (#347/#348): the sourcing axis, resolved from the lane.
    # Stamped ONLY for a non-default lane (the Profile Watchlist arm, "PW"),
    # leaving every keyword lane's record without the key -- assemble_row supplies
    # the "Topic Discovery" default there, so stamping it here too would be a
    # second source of truth for the default. So keyword records keep their 17-key
    # shape byte-for-byte; a PW record carries the one extra key with "Profile
    # Watchlist". assemble_row reads record.get("DISCOVERY_SOURCE", ...) either way.
    discovery = discovery_source_for_lane(lane_id)
    if discovery != DISCOVERY_TOPIC_DISCOVERY:
        record["DISCOVERY_SOURCE"] = discovery
    # ICP_WATCHLIST (2026-09-22): identity, not lane -- see
    # is_icp_watchlist_author's docstring. Same conditional-stamp pattern as
    # DISCOVERY_SOURCE just above and for the same reason: only a True match
    # sets the key, so every non-watchlist record's key set is unchanged
    # byte-for-byte and assemble_row supplies the single "No" default.
    if is_icp_watchlist_author(item):
        record["ICP_WATCHLIST"] = "Yes"
    return record


# Measured 2026-08-04 over the full 383-row production dataset ZCnLAn19TGz0qr1Gc:
# AUTHOR_NAME 100.0%, AUTHOR_HEADLINE 97.7% (after the "--" normalisation),
# AUTHOR_CURRENT_COMPANY 99.0%, AUTHOR_LOCATION 100.0%, AUTHOR_FOLLOWERS 100.0%.
# The floors below sit far under those on purpose: this exists to catch a
# COLLAPSE (Apify renaming or dropping a field), not ordinary variation. No unit
# test can catch that -- the payload changes on someone else's schedule, and the
# last time it happened the field read "" on 100% of rows for weeks with every
# test still green.
AUTHOR_FIELD_FLOORS = {
    "AUTHOR_NAME": 0.90,
    "AUTHOR_HEADLINE": 0.80,
    "AUTHOR_CURRENT_COMPANY": 0.80,
    "AUTHOR_LOCATION": 0.80,
    "AUTHOR_FOLLOWERS": 0.80,
}
MIN_RECORDS_FOR_POPULATION_CHECK = 20


def check_author_population(records: list[dict]) -> list[str]:
    """PURE: no I/O, no alerting -- returns human-readable problem strings,
    empty list means clean. Caller decides what to do with a non-empty
    result (main.py alerts and continues; see the comment there for why this
    reports rather than halts).

    Returns [] when len(records) < MIN_RECORDS_FOR_POPULATION_CHECK: a small
    batch cannot distinguish a real collapse from an ordinarily quiet day, so
    there is nothing this check can say with any confidence below that size.

    A field counts as populated when its value is truthy, EXCEPT
    AUTHOR_FOLLOWERS, which counts when it is not None -- 0 followers is a
    real, populated value, not a gap."""
    n = len(records)
    if n < MIN_RECORDS_FOR_POPULATION_CHECK:
        return []
    problems = []
    for field, floor in AUTHOR_FIELD_FLOORS.items():
        if field == "AUTHOR_FOLLOWERS":
            populated = sum(1 for r in records if r.get(field) is not None)
        else:
            populated = sum(1 for r in records if r.get(field))
        rate = populated / n
        if rate < floor:
            problems.append(
                f"{field}: populated on {rate:.1%} of {n} records, "
                f"below floor {floor:.0%}"
            )
    return problems
