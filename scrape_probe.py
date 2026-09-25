"""Scrape probe: which lever actually restores novel-post supply?

READ-ONLY against the spreadsheet. Runs the Apify actor and writes NOTHING to
any tab. ANTHROPIC_API_KEY is deliberately absent from the probe workflow's
env, so a billed scoring call is impossible by construction.

WHY. The pipeline produced 1 eligible post on 2026-07-26. Not a volume problem
-- we scrape ~190/run against a 200-300 goal -- but a novelty problem: 139 of
190 were posts we had already seen. BASE_INPUT pins maxPosts=20, sortBy=date,
postedLimit=month, so each of 11 queries returns its 20 newest posts from a
30-day window, every day. Run daily, that set barely moves.

Seven arms, each changing ONE thing against production. SIX were measured
(A, B, D, F, G, H): arm C was dropped before running -- only n=2 in its tier --
and arm E returned HTTP 403 and produced nothing, so the question it was built
to answer is still open.

  A  depth      11 topic queries, code 69, maxPosts 50
                -> is there backlog below the 20-post cutoff?
  B  breadth    10 NEW topic queries, code 69, maxPosts 20
                -> is the topic space bigger than our 11 terms?
  D  industry   11 topic queries, code 67, maxPosts 20     <-- lead hypothesis
                -> code 69 is "Education Administration Programs" (government
                   policy bodies). Code 67 is "Primary and Secondary
                   Education", where US K-12 district staff actually live. If
                   69 excludes our ICP by construction, D beats A decisively.
  E  discovery  11 topic queries, NO industry filter, maxPosts 20
                -> which industry codes do qualified authors actually carry?
                   NEVER RAN -- HTTP 403. This question is STILL OPEN.
  F  industry   11 topic queries, code 105, maxPosts 20
                -> does "Professional Training and Coaching" hold our ICP?
  G  both       12 KB topic queries, code 105, maxPosts 20
                -> breadth AND the alternate population together.
  H  both       12 KB topic queries, code 67, maxPosts 20   <-- what shipped
                -> the winning population against the winning topics. Best of
                   the six measured arms; became lane A's mandate half.

Arm C (role-anchored queries) was dropped: Step 0 calibration found only n=2
rows in the F1~14 regional-agency tier it targets, so its result would have
been uninterpretable without extra scoring spend.

SPEND GATE (P89): live mode refuses to run unless SCRAPE_PROBE_CONFIRM=yes.
It prints the worst-case cost and exits 2 having made no network call at all.
Before P89 this script had NO confirmation gate -- the only guard was
budget_ok(), which refuses solely when the account is ALREADY at its billing
cap and which fails OPEN by design, so a bare `python scrape_probe.py` started
an actor run per arm and spent. PROBE_MODE=recompute is unaffected: it is the
$0 path, returns before the gate, and never calls scrape_lane() (nor any
scrape function at all -- see recompute()'s own docstring).

TWO MODES (PROBE_MODE, default "live"):

  live       start an actor run per selected arm. Spends Apify credit.
             Gated on SCRAPE_PROBE_CONFIRM=yes.
  recompute  re-report arms whose datasets are already cached, by GETting the
             dataset instead of starting a run. Costs $0 -- the dataset was
             paid for when the arm ran -- and NEVER calls scrape_lane() (nor
             any scrape function at all).

Recompute exists because arms A and B were reported before the Layer 1
cross-query dedup fix (2026-07-27), and because arm D's widely-quoted figures
(156 distinct / 103 US / 37.0) were a hand-correction of its one real run rather
than an output of it. Run 30228692372 settled all three ARMS: B was overcounted,
A's decision-relevant numbers did not move, and D's two COUNTS were confirmed
exactly -- 156 distinct and 103 US.

D's THIRD figure was not. The quoted 37.0 predicted-eligible does not appear in
that run or any other; the run printed 36.7 and its own output line says "the
quoted 156/103/37.0 is hand-derived". An earlier version of this paragraph said
all of D's quoted figures were "exactly right", citing the very run that
contradicts one of them. Two counts confirmed, one projection not.

Read the 45.3 -> 36.7 move with care as well: the conversion RATES were
remeasured between those two numbers, so that delta mixes the Layer 1 dedup fix
with a different rate table and is not a clean before/after. The run says so
itself ("PREDICTED IS NOT COMPARABLE").

Results and the arithmetic are recorded on CACHED_ARMS.
"""
from __future__ import annotations

import collections
import json
import os
import sys

sys.path.insert(0, ".")
from src import apify_client, scoring, spend_gate
from src.apify_client import _auth_headers
from src.core import extract_activity_id, normalize_url
from src.pricing import COST_PER_POST_USD
from calibrate_icp_proxy import ORDER, tier_of

NEW_TOPIC_QUERIES = [
    "decodable texts", "reading intervention data", "dyslexia screening district",
    "early literacy assessment", "literacy walkthrough", "reading curriculum adoption",
    "foundational skills block", "literacy PLC", "benchmark assessment reading",
    "small group reading instruction",
]

PROD_QUERIES = apify_client.TIER1_QUERIES + apify_client.TIER2_QUERIES

# Lane A's LIVE query list, in production order.
#
# DELIBERATELY NOT `PROD_QUERIES`. That name is TIER1 + TIER2 = 10 strings and
# stopped tracking the lane when P83, P84 and P86 took it to 31 -- the same
# drift P94 caught in prose, here in a variable an arm would otherwise have
# silently measured the wrong population with. Read from LANES so it cannot
# drift again.
LANE_A_QUERIES = list(apify_client.LANES[0][1])
LANE_A_OVERRIDES = dict(apify_client.LANES[0][2])

# Vendor pay-per-event schedule, confirmed 2026-08-12: post $0.002 + main
# profile $0.002. IMPORTED, not declared here, as of #277 -- it moved on to
# src/pricing.py, the one home for every dollar-cost figure in this repo.
# keyword_yield.py imports it from THIS module (it already imports RATES and
# tier_of from here too), and measure_keyword_candidates reads it through
# keyword_yield -- so the import chain is keyword_yield -> scrape_probe ->
# src/pricing, unchanged in shape from the P89 scrape_probe -> keyword_yield
# leg, just one hop longer at the bottom.

# Spend gate [P89]. Every OTHER billed harness in this repo refuses to spend
# without an explicit per-script confirmation; this one had none. budget_ok()
# is not a substitute and was never meant to be: it refuses only when the
# account is ALREADY at its billing cap, and it FAILS OPEN by design (see its
# docstring), so an unreachable limits endpoint proceeds. PROBE_MODE defaults
# to "live". The net effect until now was that a bare `python scrape_probe.py`
# started an actor run per arm and spent, with nothing to leave unset.
#
# Deliberately NOT named *_CONFIRM_SCRAPE or *_CONFIRM: the gate names across
# the billed harnesses must stay mutually exclusive, so that no script's
# confirmation can ever authorise another's spend. tests_logic asserts the
# disjointness.
SCRAPE_PROBE_CONFIRM = "SCRAPE_PROBE_CONFIRM"

# Arm G's queries. NOT invented -- both halves are lifted from HuddleUp's own
# documents, so a weak result indicts the documents rather than my guesswork.
#
# First seven: the mandate areas named verbatim in the Drive KB's
# `Post_Quality_Screening_Criteria.md` Section 1, which directs sourcing at
# "SoR/dyslexia, AI guidance, cell phone policy, chronic absenteeism, school
# improvement, mental health/MTSS, career pathways". Our 11 production queries
# cover roughly one of those seven.
#
# Last five: the pain points ICP 02.2 states about itself in `02 ICP Playbooks`
# -- limited implementation visibility, travel demands, sustaining momentum,
# demonstrating impact, and the quoted common thought "I can't be in every
# school every week".
BROAD_QUERIES = [
    "chronic absenteeism district", "school improvement plan", "AI policy schools",
    "cell phone policy school district", "MTSS implementation",
    "career pathways students", "dyslexia screening",
    "instructional coaching implementation", "professional development follow through",
    "sustaining implementation schools", "teacher coaching cycles",
    "district professional learning",
]

ARMS = [
    # --- THE POSITION TEST [2026-08-13] ---------------------------------
    # N and R are ONE experiment and are meaningless apart. Same 31 queries,
    # same overrides, run back-to-back minutes apart; the ONLY difference is
    # the order, and therefore which batch each query lands in and where it
    # sits inside that batch (scrape_lane batches at <= SCRAPE_BATCH_SIZE).
    #
    # WHAT IT DISCRIMINATES. Both of today's production cycles (00:48 and
    # 07:03 ET) showed first-call zero rates of 20/60/90% by batch, rising
    # with position -- but positions 21-30 are exactly the sparse LETRS and
    # mandate strings, so position and query character are perfectly collinear
    # in the live order and that gradient cannot be attributed to either.
    #
    #   Zeros follow the QUERY -> the mandate strings stay ~90% even though
    #   they now run FIRST, core literacy stays ~40% running last, and R's
    #   per-batch profile is the MIRROR of N's.
    #   Zeros follow the POSITION -> R's profile matches N's batch-for-batch,
    #   third batch ~90% whatever is in it.
    #
    # WHY A PAIRED CONTROL RATHER THAN COMPARING R TO PRODUCTION. The zero
    # rate varies by OCCASION -- that is the whole finding of the 08-11 study
    # and of docs/step1_serial_baseline_2026-08-12.md -- so an arm compared
    # against a cycle hours earlier confounds order with occasion. Running the
    # control inside the same invocation is the repo's own practice: "both
    # controls in that same run passed" is what made the P83/P84 zero
    # measurements usable at all.
    #
    # N RUNS FIRST, deliberately. If any depletion-within-invocation exists it
    # penalises R -- the arm whose hypothesis is "position does not matter" --
    # so the experiment is biased AGAINST the answer it expects.
    ("N", "position test CONTROL: lane A queries, production order, code 67",
     LANE_A_QUERIES, LANE_A_OVERRIDES),
    ("R", "position test: lane A queries REVERSED, code 67",
     LANE_A_QUERIES[::-1], LANE_A_OVERRIDES),
    ("A", "depth: prod queries, code 69, maxPosts 50", PROD_QUERIES, {"maxPosts": 50}),
    ("B", "breadth: 10 new topics, code 69", NEW_TOPIC_QUERIES, {}),
    ("D", "industry: prod queries, code 67", PROD_QUERIES, {"authorsIndustryId": ["67"]}),
    ("E", "discovery: prod queries, NO industry filter", PROD_QUERIES,
     {"authorsIndustryId": None}),
    # Code 105 = "Professional Training and Coaching", where KB ICP 02.2
    # (Literacy Consultants) lives. Never scraped. F isolates industry against
    # arm D (same queries, one variable); G then isolates topic breadth against
    # F. Running G alone would confound the two and tell us nothing about which
    # lever moved.
    ("F", "industry: prod queries, code 105", PROD_QUERIES,
     {"authorsIndustryId": ["105"]}),
    ("G", "industry + breadth: KB mandate/consultant topics, code 105",
     BROAD_QUERIES, {"authorsIndustryId": ["105"]}),
    # Arm H closes a 2x2 that D/F/G left with one empty cell:
    #
    #                 literacy queries      KB broad queries
    #   code 67       D  156 / 103 US       H  <- this arm
    #   code 105      F  109 /  57 US       G  143 /  69 US
    #
    # G beat F, so topic breadth helps inside 105. D beat both, so 67 is the
    # better population. Nobody has run the winning population against the
    # winning topics. If breadth carries the same lift inside 67 that it did
    # inside 105, H is the best sourcing configuration available and every
    # earlier arm was measuring one variable at a time on the way to it.
    ("H", "breadth on the good population: KB topics, code 67",
     BROAD_QUERIES, {"authorsIndustryId": ["67"]}),
]

# Arms whose Apify dataset still exists, so they can be re-reported for $0.
#
# Until now these ids lived ONLY in an untracked plan doc. `raw` is what the
# arm's own workflow log reported as "returned", and the recompute asserts it
# against len(fetch_items(dataset)) -- that assertion is what VERIFIES the id
# mapping, since nothing else in the repo can confirm which dataset belongs to
# which arm.
#
# `reported` is what each arm published at the time, and `basis` says how it was
# arrived at. A, B and D all predate the Layer 1 fix, so their novel counts can
# be inflated by cross-query duplicates.
#
# MEASURED 2026-07-27 by workflow run 30228692372, baseline 488/483:
#
#   arm   recorded (rows/novel/US/pred)   recomputed (distinct/novel/US/pred)
#   A     292 /  43 /  26 / 10.8          266 /  43 /  26 / 10.9
#   B     136 / 112 /  37 / 14.0          126 / 103 /  32 / 12.5
#   D     187 / 187 / 127 / 45.3          156 / 156 / 103 / 36.7
#
# Arm B was the one genuinely overcounted: 9 of its duplicate rows were novel
# posts, 5 of them US. Arm A's decision-relevant numbers did not move at all --
# all 26 of its duplicate rows were posts already in the sheet -- so only its
# denominator changes, and "do NOT raise maxPosts" is untouched (43 novel of 266).
#
# Arm D's quoted 156 distinct and 103 US are MEASURED AND CONFIRMED. The quoted
# 37.0 predicted-eligible is NOT: run 30228692372 printed 36.7 and its own output
# labelled the trio hand-derived, so the run cited as confirming 37.0 refutes it.
# Treat 45.3 -> 36.7 as NOT a clean before/after either -- the conversion rates
# were remeasured in between, so it mixes the dedup fix with a rate change.
# [Both corrected 2026-07-28; an earlier draft of this comment said "all three
# figures" were confirmed.]
#
# On the 103 specifically, an earlier draft argued it had to be a scaled
# estimate because 127 x 156/187 is ~106; that reasoning was wrong. It assumed
# duplicates were distributed like the population, and they were not -- 24 of the
# 31 excess rows were US (77% against a 66% base rate). Whoever derived the 103
# ran the real dedup, not a scaling.
#
# Keep D in every recompute as the CONTROL: it is the arm with an independently
# claimed distinct count, so it is the only one that can tell you the recompute
# itself is right.
CACHED_ARMS = {
    "A": {"label": "depth: prod queries, code 69, maxPosts 50",
          "dataset": "LYkYrHuLyj248byA2", "raw": 292, "run": 30207622115,
          "reported": (43, 26, 10.8), "basis": "measured, no Layer 1, old rates"},
    "B": {"label": "breadth: 10 new topics, code 69",
          "dataset": "AZzY4XBCHhmGf2II2", "raw": 136, "run": 30207622115,
          "reported": (112, 37, 14.0), "basis": "measured, no Layer 1, old rates"},
    "D": {"label": "industry: prod queries, code 67",
          "dataset": "Oj4x5z9CcsFOXd4md", "raw": 187, "run": 30208361498,
          # basis is PRINTED inside a fixed-width row (see report table below),
          # so it stays one short clause. The 37.0 correction lives in the
          # comment block above, not here.
          "reported": (187, 127, 45.3), "basis": "measured, no Layer 1, old rates; "
                                                 "156+103 confirmed, 37.0 was not"},
}
CONTROL_ARM = "D"

# The distinct count arm D is quoted at everywhere downstream, and the reason D
# is the control. Data rather than a literal buried in a print statement, because
# confirming or refuting it is the point of running the control at all.
CONTROL_CLAIMED_DISTINCT = 156

# Every arm -- A, B, D, F, G, H -- was measured against exactly this dedup
# baseline (all four probe workflow runs logged "488 known URLs, 483 known
# activity ids"). Novelty is only comparable across arms on a FIXED baseline,
# so a recompute against a grown sheet would change the numbers for a second
# reason and silently pass it off as the Layer 1 correction. Assert, do not
# assume.
#
# THIS WILL GO STALE, AND THAT IS THE DESIGN. The first daily cycle on the code-67
# lane writes a few hundred rows to Scored Posts, after which recompute aborts on
# every invocation and live mode notes the drift. Nothing is broken when that
# happens: the arms' novelty simply stops being reproducible, which is a fact
# about the measurement and not a fault in the code. The durable artifact is the
# recorded table on CACHED_ARMS above -- do not "fix" an abort by bumping these
# numbers to today's sheet, because that would silently reinterpret every arm
# against a baseline it was never measured on.
EXPECTED_BASELINE = (488, 483)

# Conversion rates, (us_rate, non_us_rate) per tier.
#
# REMEASURED 2026-08-10 by workflow run 31404184535 against 1620 scored rows,
# under the FIXED TIER_14 (the ISD disambiguation, defect register S3).
# Supersedes run 30222395403 (488 rows, 2026-07-27), which superseded run
# 30207116045.
#
# THE WHOLE TABLE IS REMEASURED TOGETHER, ALWAYS. Editing one line leaves the
# others quietly stale, because the tiers share a row population: pulling rows
# out of one bucket changes the rate of whichever bucket they land in. That was
# true when the consultant tier was added (218 rows out of `unmatched`) and it
# is true here.
#
# TWO CHANGES ARE MIXED IN THIS TABLE AND ONLY ONE OF THEM IS THE ISD FIX.
# The row count grew 488 -> 1620 between measurements, and that -- not the
# regex -- moved almost every number. Do not read this table as the effect of
# S3. The ISD fix was isolated separately, by two runs over the SAME 1620 rows
# on the same day (31401515482 old regex vs 31404184535 fixed):
#
#   F1~14      4/13 = 30.8%  ->  4/8 = 50.0%   (-5 rows, ZERO eligible lost)
#   unmatched  80/782        ->  80/786        (+4 rows, no eligible gained)
#   consultant 154/591       ->  154/592       (+1 row,  no eligible gained)
#   every other tier         ->  byte-identical
#
# All five displaced rows were INELIGIBLE, which is the finding: the Texas
# independent districts were pure noise diluting the tier, not conversions
# being reassigned. Five moved rather than seven because TIER_20 is checked
# first and had already claimed two of the seven on their leadership titles --
# 15 RAW REGEX MATCHES is a different quantity from 13 ROWS ASSIGNED to the
# tier, and conflating them is how this repo has miscounted before.
#
# Non-US still converts near zero in every tier (11 eligible of 591 non-US
# rows) -- the auto-skip working, Patch 8 killing non-US authors with no US
# district scope. So predicted eligible remains effectively a US-only
# quantity, and an arm that lifts raw volume without lifting US volume has not
# helped.
#
# PREDICTED-ELIGIBLE FIGURES ARE NOW ON A DIFFERENT RATE TABLE than every arm
# recorded on CACHED_ARMS. Those were computed against the 488-row rates. A new
# prediction is NOT comparable to A/B/D/F/G/H's recorded numbers -- the counts
# (returned, novel, novel_us) still are, because they are counted facts rather
# than derived ones. This is the same trap the 45.3 -> 36.7 note at the top of
# this file describes; re-reading it before quoting any delta is cheaper than
# re-learning it.
RATES = {
    "F1~20 district leadership": (0.529, 0.083),   # 46/87 US,   2/24 non-US
    "F1~14 regional agency":     (0.183, 0.003),   # NO SIGNAL: unmatched fallback
    "F1~4-7 coach/specialist":   (0.329, 0.111),   # 26/79 US,   1/9 non-US
    "F1~4 consultant/PD (02.2)": (0.355, 0.039),   # 147/414 US, 7/178 non-US
    "negative (teacher/tutor)":  (0.125, 0.000),   # 1/8 US,     0/19 non-US
    "unmatched":                 (0.183, 0.003),   # 79/431 US,  1/355 non-US
    "blank":                     (0.183, 0.003),   # n=8, treated as unmatched
}
# n < 15 in calibration -- report the number but do not let it decide anything.
#
# F1~14 STAYS FLAGGED, and the remeasurement settled it rather than leaving it
# a judgement call. Its n had grown 2 -> 13 as the sheet grew, within sight of
# this threshold -- but the count was CONTAMINATED, not informative. Under the
# fixed regex (run 31404184535) the tier MEASURES n=8, still under 15, and 4 of
# those 8 are one independent Wilson Dyslexia Therapist whose headline merely
# names Bucks County Intermediate Unit. So the honest count of genuine regional
# agencies is 4, exactly as predicted before the run.
#
# A rising denominator is not rising signal. Un-flagging on the raw 13 would
# have promoted a bucket that was 5/13 Texas districts to a decision input.
# Revisit only when the CORRECTED n reaches 15.
NO_SIGNAL_TIERS = {"F1~14 regional agency", "blank"}

# HOW TO READ ARMS F AND G. Splitting the consultant tier out of `unmatched`
# made the proxy visibly weaker: proxy-positive vs proxy-negative fell from
# 47.7%/19.9% (2.4x) to 29.3%/15.6% (1.9x), and on US rows only to 39.5% vs
# 32.6% -- a 1.21x lift, barely better than chance. Gate 1 still passes, but
# the tiers no longer separate cleanly, because much of what the proxy was
# "detecting" was US-ness and that is now visible.
#
# So for arms F and G, read NOVELTY and US RATE first -- those are counted
# facts. Treat predicted-eligible as a tiebreaker, not the decider. That is a
# deliberate reversal of how arm D was read, and it is the honest consequence
# of a better-calibrated instrument turning out to be a weaker one.


def classify(records: list[dict], existing_urls: set, existing_ids: set
             ) -> tuple[list[dict], int, int]:
    """Both dedup layers, in production's order.

    Returns (rows, xquery_dupe_rows, xquery_dupe_posts). The two dupe counts are
    DIFFERENT quantities and conflating them has already caused a documented
    arithmetic error: arm D's 187 rows collapsed to 156 distinct posts, which is
    31 excess ROWS, arising from 26 POSTS that matched more than one query (some
    matched three). "187 - 26 = 156" does not work, and an execution plan
    published exactly that subtraction.

    LAYER 1 (cross-query) was missing until 2026-07-27 and every arm overcounted
    because of it. A post carrying #scienceofreading #structuredliteracy #phonics
    matches three of our queries and came back three times; arm D reported 187
    rows that were only 156 distinct posts, inflating predicted-eligible from 37
    to 45. Production has always done this -- scoring.dedup() runs Layer 1 then
    Layer 2, and Run_Log's CrossQuery_Dupes column logs 28-39 of them per cycle.
    The probe reused production's dedup KEYS and forgot its first LAYER.

    Keyed exactly as production: activity id when parseable (it resolves the
    /posts/...-activity-NNN/ and /feed/update/urn:li:activity:NNN/ shapes to the
    same id), normalized URL otherwise.
    """
    seen: set[str] = set()
    unique: list[dict] = []
    xquery = 0
    dupe_keys: set[str] = set()
    for r in records:
        url = r.get("POST_URL", "")
        key = extract_activity_id(url) or normalize_url(url)
        if key in seen:
            xquery += 1
            dupe_keys.add(key)   # counts the POST once however often it repeats
            continue
        seen.add(key)
        unique.append(r)

    out = []
    for r in unique:
        url = r.get("POST_URL", "")
        key = normalize_url(url)
        aid = extract_activity_id(url)
        novel = key not in existing_urls and not (aid is not None and aid in existing_ids)
        out.append({
            "query": r.get("QUERY", ""),
            "novel": novel,
            "us": (r.get("AUTHOR_LOCATION") or "").strip().upper() == "US",
            "tier": tier_of(r.get("AUTHOR_HEADLINE", "")),
        })
    return out, xquery, len(dupe_keys)


def predict_eligible(rows: list[dict]) -> float:
    total = 0.0
    for r in rows:
        if not r["novel"]:
            continue
        us_rate, non_us_rate = RATES.get(r["tier"], RATES["unmatched"])
        total += us_rate if r["us"] else non_us_rate
    return total


def report(arm: str, label: str, rows: list[dict], xquery: int = 0,
           dupe_posts: int = 0) -> dict:
    n = len(rows)
    novel = [r for r in rows if r["novel"]]
    novel_us = [r for r in novel if r["us"]]
    pred = predict_eligible(rows)
    print(f"\n=== ARM {arm} -- {label} ===")
    # Both dupe quantities, named for what they are. The old wording -- "N
    # matched more than one query" against a count of excess ROWS -- is what
    # produced the published "187 - 26 = 156".
    print(f"  returned          {n + xquery} rows -> {n} DISTINCT "
          f"({xquery} duplicate rows across {dupe_posts} posts)")
    print(f"  novel             {len(novel)}" + (f" ({len(novel)/n:.0%})" if n else ""))
    print(f"  novel AND US      {len(novel_us)}"
          + (f" ({len(novel_us)/n:.0%} of returned)" if n else ""))
    print(f"  PREDICTED ELIGIBLE  {pred:.1f}   <-- the number that decides")
    tiers = collections.Counter(r["tier"] for r in novel)
    print("  novel by proxy tier:")
    for t in ORDER:
        if tiers.get(t):
            # Do NOT restate n here. It was hardcoded "n=2" and went stale
            # silently while the real count grew to 13 -- a number printed
            # beside a warning is read as the warning's evidence.
            flag = "   [NO SIGNAL in calibration]" if t in NO_SIGNAL_TIERS else ""
            us_t = sum(1 for r in novel if r["tier"] == t and r["us"])
            print(f"    {t:28} {tiers[t]:4}  (US {us_t}){flag}")
    per_q = collections.Counter(r["query"] for r in novel)
    tot_q = collections.Counter(r["query"] for r in rows)
    print("  novel/total per query:")
    for q, tot in tot_q.most_common():
        print(f"    {q[:44]:44} {per_q.get(q, 0):4}/{tot}")
    return {"arm": arm, "returned": n, "novel": len(novel),
            "novel_us": len(novel_us), "predicted": round(pred, 1),
            "dupe_rows": xquery, "dupe_posts": dupe_posts}


def budget_ok() -> bool:
    """Pre-flight: refuse to start if Apify has already capped the account.

    The 2026-07-26 probe discovered the billing cap by hitting it -- arms A and
    B spent $1.72 (more than two days of production scraping), then D aborted
    with "You've reached the maximum usage for your current billing cycle" and
    E 403'd. The run was sized in POSTS and never checked remaining BUDGET.

    Fails OPEN by design: if the limits endpoint is unreachable or its shape is
    not what we expect, warn loudly and continue, because an over-cap arm now
    fails safely for $0.00005 (caught per-arm, see main). The only case worth
    blocking is one we can read with confidence."""
    import requests
    try:
        resp = requests.get("https://api.apify.com/v2/users/me/limits",
                            headers=_auth_headers(), timeout=30)
        resp.raise_for_status()
        data = resp.json().get("data", {})
    except Exception as exc:  # noqa: BLE001 -- see docstring: fail open
        print(f"  [budget] could not read Apify limits ({type(exc).__name__}: {exc})")
        print("  [budget] proceeding -- an over-cap arm fails safely and cheaply")
        return True

    limits = data.get("limits", {}) or {}
    current = data.get("current", {}) or {}
    used = current.get("monthlyUsageUsd")
    cap = limits.get("maxMonthlyUsageUsd")
    if used is None or cap is None:
        print(f"  [budget] limits payload lacked the expected fields "
              f"(keys: {sorted(data.keys())}) -- proceeding")
        return True

    print(f"  [budget] Apify monthly usage ${used:.2f} of ${cap:.2f} cap")
    if used >= cap:
        print("  [budget] ABORT -- account is already at its billing-cycle cap. "
              "Every arm would abort. Not spending the run.")
        return False
    return True


def read_baseline() -> tuple[set, set, bool]:
    """Read the dedup baseline and say whether it still matches EXPECTED_BASELINE.

    Read-only, as everywhere in this file. The boolean is the guard, not an
    exception, so the caller decides what to do with a drifted sheet."""
    existing_urls, existing_ids = scoring.read_existing_urls()
    got = (len(existing_urls), len(existing_ids))
    print(f"  {got[0]} known URLs, {got[1]} known activity ids")
    return existing_urls, existing_ids, got == EXPECTED_BASELINE


def print_cached_dataset_ids() -> None:
    """Best-effort: print recent runs with their dataset ids and item counts.

    Byproduct of the recompute, and the reason it is here: arms F, G and H have
    cached datasets whose ids are recorded NOWHERE, so re-reporting them later
    would need a fresh $ scrape.

    Identify them by finishedAt against the probe workflow runs, then confirm
    with the raw counts those arms logged -- F 129 rows, G 148, H 197 -- which is
    the same check CACHED_ARMS["raw"] performs. Prints only: guessing the arm
    mapping is exactly the kind of unverified constant this exercise corrects.

    The list endpoint does NOT carry stats.datasetItemCount (the first version of
    this printed items=None for every run), so the count has to come from a
    dataset read, not from here."""
    try:
        from pull_recent_runs import list_recent_runs
        runs = list_recent_runs(limit=20, desc=True)   # desc: the default is oldest-first
    except Exception as exc:  # noqa: BLE001 -- a byproduct must never fail the run
        print(f"  (could not list runs: {type(exc).__name__}: {exc})")
        return
    known = {m["dataset"]: a for a, m in CACHED_ARMS.items()}
    print(f"  {len(runs)} most recent SUCCEEDED runs (newest first):")
    for run in runs:
        ds = run.get("defaultDatasetId")
        tag = f"  <-- arm {known[ds]}, already recorded" if ds in known else ""
        print(f"    {run['id']}  dataset={ds}  finishedAt={run.get('finishedAt')}"
              f"  usd={run.get('usageTotalUsd')}{tag}")


def recompute(wanted: list[str]) -> int:
    """Re-report cached arms through the CURRENT classify()/report(), for $0.

    Never calls run_scrape(). Never calls budget_ok(): that guard refuses to
    start when Apify is at its billing cycle cap, which is the state the
    2026-07-26 probe left the account in, and blocking a free dataset GET on a
    spend cap would be a bug.

    Exit codes: 0 all arms reported, 2 nothing selected, 4 baseline drifted
    (nothing published), 5 one or more arms withheld by a guard."""
    arms = [a for a in CACHED_ARMS if not wanted or a in wanted]
    if not arms:
        print(f"No cached arms matched PROBE_ARMS={os.environ.get('PROBE_ARMS')!r}. "
              f"Cached: {sorted(CACHED_ARMS)}")
        return 2
    print("RECOMPUTE mode -- $0, dataset GETs only, no actor runs.")
    print(f"Arms selected: {arms}")
    if CONTROL_ARM not in arms:
        print(f"  WARNING: control arm {CONTROL_ARM} is NOT selected. Its recomputed "
              f"distinct count is the check on whether the recompute itself is right; "
              f"without it these numbers have no anchor.")

    print("\nReading dedup baseline from 'Scored Posts' (read-only)...")
    existing_urls, existing_ids, baseline_ok = read_baseline()
    if not baseline_ok:
        print(f"  ABORT -- baseline is not {EXPECTED_BASELINE}, the value every arm "
              f"was measured against. Novelty computed against a grown sheet would "
              f"move for TWO reasons (Layer 1 and baseline drift) and be published as "
              f"the Layer 1 correction alone. Publishing nothing.")
        print("  This is EXPECTED once the code-67 lane has run a cycle -- the sheet "
              "grew, so these arms are no longer reproducible. Nothing is broken. The "
              "recorded results live on CACHED_ARMS; do not raise EXPECTED_BASELINE to "
              "make this pass.")
        return 4

    summary, failed = [], []
    for arm in arms:
        meta = CACHED_ARMS[arm]
        print(f"\n--- recomputing arm {arm} from dataset {meta['dataset']} "
              f"(run {meta['run']}, no spend) ---")
        try:
            items = apify_client.fetch_items(meta["dataset"])
        except Exception as exc:  # noqa: BLE001 -- one arm must not kill the rest
            print(f"  ARM {arm} FETCH FAILED ({type(exc).__name__}: {exc}) -- skipping")
            failed.append(arm)
            continue
        if len(items) != meta["raw"]:
            # This IS the dataset-id verification: nothing else in the repo can
            # confirm that this id belongs to this arm.
            print(f"  ARM {arm} GUARD FAILED -- dataset returned {len(items)} items, "
                  f"but arm {arm} reported {meta['raw']} raw rows. Either the id is "
                  f"wrong or the dataset changed. Publishing no numbers for {arm}.")
            failed.append(arm)
            continue
        records = [apify_client.map_record(i) for i in items]
        rows, xquery, dupe_posts = classify(records, existing_urls, existing_ids)
        summary.append(report(arm, meta["label"], rows, xquery, dupe_posts))

    print("\n" + "=" * 78)
    # The recorded column's first number is ROWS, not distinct posts: these arms
    # ran before Layer 1 existed, so a distinct count was never computed for
    # them. Labelling it "distinct" would repeat the conflation this change is
    # here to fix.
    print("RECORDED (rows / novel / novel+US / predicted)  vs  "
          "RECOMPUTED (DISTINCT / novel / novel+US / predicted)")
    print(f"{'arm':4} {'recorded':>28}   {'recomputed':>28}")
    for s in summary:
        meta = CACHED_ARMS[s["arm"]]
        novel_r, us_r, pred_r = meta["reported"]
        rec = f"{meta['raw']:>4} / {novel_r:>4} / {us_r:>4} / {pred_r:>6}"
        new = (f"{s['returned']:>4} / {s['novel']:>4} / {s['novel_us']:>4} / "
               f"{s['predicted']:>6}")
        print(f"{s['arm']:4} {rec:>28}   {new:>28}   [{meta['basis']}]")
    if failed:
        print(f"\nARMS WITHHELD (guard or fetch failed): {failed}")
    print("\nHOW TO READ THIS.")
    print("  novel and novel+US ARE comparable across the two columns: the baseline is")
    print(f"  pinned at {EXPECTED_BASELINE[0]}/{EXPECTED_BASELINE[1]}, so the only thing "
          f"that changed is Layer 1 dedup.")
    print("  rows -> DISTINCT is the correction itself, not a comparison.")
    print("  PREDICTED IS NOT COMPARABLE: RATES was remeasured 2026-07-27 (run")
    print("  30222395403 superseded 30207116045) and gained the consultant tier, so a")
    print("  predicted delta mixes the dedup fix with a different rate table.")
    if CONTROL_ARM in [s["arm"] for s in summary]:
        got = next(s["returned"] for s in summary if s["arm"] == CONTROL_ARM)
        verdict = "CONFIRMS" if got == CONTROL_CLAIMED_DISTINCT else "CONTRADICTS"
        print(f"\nCONTROL: arm {CONTROL_ARM} recomputes to {got} distinct. This {verdict} "
              f"the {CONTROL_CLAIMED_DISTINCT} quoted in the handoff, the merged #30 "
              f"commit message and Derek's PDFs.")

    print("\nCached dataset ids for arms not yet recorded:")
    print_cached_dataset_ids()
    return 5 if failed else 0


def main() -> int:
    mode = os.environ.get("PROBE_MODE", "live").strip().lower() or "live"
    if mode not in ("live", "recompute"):
        print(f"Unknown PROBE_MODE={mode!r}. Valid: live, recompute.")
        return 2

    # Which arms to run. Default is every arm; the workflow passes PROBE_ARMS so
    # a single arm can be re-run without re-spending on ones already measured.
    wanted = [a.strip().upper() for a in os.environ.get("PROBE_ARMS", "").split(",")
              if a.strip()]
    if mode == "recompute":
        return recompute(wanted)
    arms = [a for a in ARMS if not wanted or a[0] in wanted]
    if not arms:
        print(f"No arms matched PROBE_ARMS={os.environ.get('PROBE_ARMS')!r}. "
              f"Valid: {[a[0] for a in ARMS]}")
        return 2
    print(f"Arms selected: {[a[0] for a in arms]}"
          + (f"  (PROBE_ARMS={os.environ.get('PROBE_ARMS')!r})" if wanted else " (all)"))

    # --- SPEND GATE [P89] ------------------------------------------------
    # At the CALL SITE, and before budget_ok(), so an unconfirmed run makes no
    # network call at all. Reached only in live mode: recompute returned above,
    # and it is the $0 path by construction (it never calls scrape_lane, nor
    # any scrape function at all).
    #
    # Worst case, not expected case: each arm can return len(queries) *
    # maxPosts posts, so that product is what an operator has to be willing to
    # spend. Arms that return less cost less; none can cost more.
    # Same override precedence scrape_lane (and the _run_scrape it wraps)
    # applies, and the same expression apify_client.theoretical_max_records
    # uses -- `.get(key, default)`, never
    # `or`, which would silently treat an explicit maxPosts=0 as "unset".
    # That function itself is not reusable here: it is scoped to LANES and
    # takes no arguments, while this sums over the SELECTED ARMS.
    est_posts = sum(
        len(queries) * (overrides or {}).get("maxPosts",
                                             apify_client.BASE_INPUT["maxPosts"])
        for _arm, _label, queries, overrides in arms
    )
    est_cost = est_posts * COST_PER_POST_USD
    # Read through the registry (src/spend_gate.py) rather than off os.environ
    # directly, so this script's gate is one of the nine the registry knows
    # about and the parity/disjointness checks can DERIVE it instead of
    # restating it. THE GATE HAS NOT MOVED: it is still here, at the call
    # site, still before budget_ok(), still before any network call. This
    # script does not take an authorization further in because it calls
    # scrape_lane directly rather than through the shared run_pass -- and
    # scrape_lane must NOT require one, because production calls it and
    # gating the daily cycle on a confirmation variable would halt the
    # pipeline every morning.
    if spend_gate.require(SCRAPE_PROBE_CONFIRM) is None:
        print()
        print(f"SPEND GATE -- {SCRAPE_PROBE_CONFIRM} is not 'yes'. Nothing scraped, "
              "nothing spent.")
        print(f"  {len(arms)} arm(s), up to {est_posts} posts "
              f"x ${COST_PER_POST_USD}/post = ${est_cost:.2f} worst case.")
        print(f"  Set {SCRAPE_PROBE_CONFIRM}=yes to actually spend and run.")
        print(f"  Or set PROBE_MODE=recompute to re-report cached arms for $0.")
        return 2

    print(f"  [spend] {SCRAPE_PROBE_CONFIRM}=yes -- up to {est_posts} posts, "
          f"${est_cost:.2f} worst case.")

    if not budget_ok():
        return 3

    print("Reading dedup baseline from 'Scored Posts' (read-only)...")
    existing_urls, existing_ids, baseline_ok = read_baseline()
    if not baseline_ok:
        # Live mode does NOT abort on drift -- a live arm measures a fresh
        # population and is allowed to run against a moved baseline. It is only
        # cross-arm comparison that needs the baseline pinned, so this is a
        # warning here and a hard stop in recompute().
        print(f"  NOTE: baseline differs from {EXPECTED_BASELINE}, the value arms "
              f"A/B/D/F/G/H were measured against. This arm's novelty is not "
              f"directly comparable to theirs.")
    print()

    summary = []
    industry_dumped = False
    for arm, label, queries, overrides in arms:
        print(f"--- running arm {arm} ({len(queries)} queries, overrides={overrides}) ---")
        try:
            # This module keeps its OWN loop over scrape_lane deliberately --
            # it is a genuine second adapter (per-arm overrides with
            # None-deletion, its own budget gate above, arm-E raw-item
            # industry discovery below, tier proxy instead of scoring), not a
            # candidate for the shared keyword_yield.run_pass body. That
            # body is for the two near-identical per-keyword harnesses;
            # this is a per-arm, multi-query probe with its own reporting.
            #
            # CONSEQUENCE OF THE COLLAPSE, WRITTEN DOWN HERE SO IT IS NOT
            # MISREAD AS A FINDING LATER: arms now go through scrape_lane,
            # which BATCHES (<= SCRAPE_BATCH_SIZE) AND RETRIES a zero-row
            # query once, where previously each arm was exactly one
            # un-retried apify_client._run_scrape() call. Arms A/B/D/F/G/H
            # were all measured on the old, un-batched, un-retried path (see
            # the module docstring above). Re-running an arm now is NOT
            # directly comparable to its recorded figure: it should return
            # the same or more (retry can only add rows, never drop them),
            # and it costs one extra actor start per extra batch plus one
            # more per retried query. This is intended -- a retried arm is
            # the production-truthful number -- but do not compare an old
            # arm figure to a new one and call the difference a finding;
            # some of the delta is this seam, not the ICP or the queries.
            result = apify_client.scrape_lane(queries, overrides=overrides)
            items = list(result.items)
        except Exception as exc:  # noqa: BLE001 -- one arm failing must not kill the probe
            print(f"  ARM {arm} FAILED ({type(exc).__name__}: {exc}) -- skipping")
            continue

        # Arm E's whole purpose is finding which industry codes our authors
        # carry. map_record() does not extract industry, and the actor's
        # published outputSchema is empty, so confirm the field exists on a raw
        # item before trusting the discovery arm.
        if arm == "E" and items and not industry_dumped:
            industry_dumped = True
            author = items[0].get("author", {}) or {}
            print(f"  [arm E] raw author keys: {sorted(author.keys())}")
            for k in ("industry", "industryId", "industryV2", "industryName"):
                if k in author:
                    print(f"  [arm E] author.{k} = {json.dumps(author[k])[:120]}")
            codes = collections.Counter()
            for it in items:
                a = (it.get("author") or {})
                for k in ("industryId", "industry", "industryName"):
                    if a.get(k):
                        codes[f"{k}={a[k]}"] += 1
                        break
            if codes:
                print("  [arm E] industry distribution (top 10):")
                for code, cnt in codes.most_common(10):
                    print(f"      {code}: {cnt}")
            else:
                print("  [arm E] NO industry field on items -- discovery arm is "
                      "inconclusive; treat E as an unfiltered-volume comparison only")

        records = [apify_client.map_record(i) for i in items]
        rows, xquery, dupe_posts = classify(records, existing_urls, existing_ids)
        summary.append(report(arm, label, rows, xquery, dupe_posts))

    print("\n" + "=" * 66)
    print(f"{'arm':4} {'returned':>9} {'novel':>7} {'novel+US':>9} {'predicted eligible':>19}")
    for s in summary:
        print(f"{s['arm']:4} {s['returned']:>9} {s['novel']:>7} {s['novel_us']:>9} "
              f"{s['predicted']:>19}")
    print("\nGATES (fixed before the run):")
    print("  D >> A  -> code 69 excludes our ICP; change authorsIndustryId in production")
    print("  D ~= A  -> taxonomy reading was wrong; say so, fall back to query levers")
    print("  A novel high -> real backlog below the cutoff; raise maxPosts")
    print("  A novel low  -> supply-exhausted, not cap-limited; do NOT raise maxPosts")
    print("  B predicted high -> topic space still has room")
    print("Judge on PREDICTED ELIGIBLE, not raw novelty. Novelty without")
    print("eligibility is what we already have too much of.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
