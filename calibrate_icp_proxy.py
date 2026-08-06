"""Step 0 of the scrape probe: calibrate the ICP headline proxy against history.

READ-ONLY. Reads four columns of 'Scored Posts' and writes nothing, anywhere.
No Anthropic key is placed in this job's env, so a billed model call is
impossible by construction; the only cost is a free Sheets read.

WHY THIS EXISTS
The probe needs to judge "is this post qualified" on ~1300 fetched posts
without paying to score them. A headline regex can estimate F1 (author tier)
and nothing else -- it is blind to F2 topic relevance, F3 substance, F4 HU
problem-signal and F5 recency. Eligibility is F1+F2+F3+F4+F5 >= 45, so a
director of curriculum posting about bus routes is F1=20 and never eligible.
Tier shape alone therefore cannot tell us whether an arm found what we want.

The fix is to stop guessing what the proxy is worth and measure it. 'Scored
Posts' already holds ~489 rows we have PAID to score, each carrying the
headline the proxy reads and the ACTION the rubric actually returned. Running
the proxy over that history yields a conversion rate with a real denominator,
which turns "12 proxy-positive posts" into a predicted eligible count.

This is also the go/no-go gate on the whole probe: if proxy-positive rows
convert no better than proxy-negative ones, the instrument has no predictive
power, the arm comparison would be meaningless, and we stop having spent
nothing.

WHAT THE PROXY IS A PROXY FOR
Stated explicitly, per the rubric-patcher house rule. It is a stand-in for
"would this author score F1 >= 4 in the real rubric" -- nothing more. It is an
AGGREGATE comparator for ranking probe arms. It must never be used to decide
anything about a single post.
"""
from __future__ import annotations

import re
import sys

sys.path.insert(0, ".")
from src import sheets
from src.action_tier import ELIGIBLE_ACTIONS as ELIGIBLE
from src.core import SCORED, SCORED_POSTS_TAB

# Tiers from rubrics/HuddleUp_Claude_Scoring_Prompt_v7_patched54.md, most
# valuable first. A headline matching several tiers takes the highest.
#
# Acronym care: IU / ESC / ESD are short enough to false-positive inside
# ordinary words, so each is anchored on a word boundary and IU additionally
# requires a trailing digit (the real ones read "IU08"). Over-matching here
# would inflate the F1=14 tier and corrupt the very rate we are measuring.
TIER_20 = re.compile(
    r"\b(superintendent|principal|chief academic officer"
    r"|director of (curriculum|literacy|academics|teaching and learning)"
    r"|curriculum director|literacy director)\b",
    re.I,
)
TIER_14 = re.compile(
    r"(\bISD\b|\bRESA\b|\bESD\b|\bBOCES\b|\bESC\b|\bIU\s*\d+\b"
    r"|intermediate school district|intermediate unit"
    r"|regional education service|educational service (district|center))",
    re.I,
)
TIER_4_7 = re.compile(
    r"\b(literacy coach|reading coach|instructional coach|literacy specialist"
    r"|reading specialist|interventionist|instructional specialist"
    r"|curriculum coordinator|literacy coordinator)\b",
    re.I,
)
# CONSULTANT / PD PROVIDER -- KB ICP 02.2 "Literacy Consultants".
#
# Added 2026-07-27 to answer one question before we spend anything on LinkedIn
# industry code 105 ("Professional Training and Coaching"), which is where this
# ICP lives and which we have never scraped.
#
# 02.2 is a first-class ICP in `02 ICP Playbooks` -- own playbook, discovery
# questions, desired next step -- and the Signal Intake folder shows Derek
# meeting them repeatedly (Reading Science Academy, Third Space, EduPaths,
# ERDI). But the rubric caps them at F1 = 4 via Patch 43 (vendor tier) and
# Patch 47 (educator-facing PD providers), and Patch 47 additionally sets
# ICP_Unverified = Yes, which Patch 30 uses to downgrade Engage -> Usually
# Engage.
#
# F1 = 4 is NOT disqualifying: 4 + 20 + 10 + 20 + 10 = 64, so a consultant
# needs 41 of 60 content points to clear the 45 threshold, and Usually Engage
# is still eligible. Whether they actually get there is empirical, and the 488
# already-scored rows can answer it for free.
#
# Ordered AFTER the district tiers deliberately: a "Literacy Consultant at
# Char-Em ISD" is an ISD person first. Only headlines with no district/agency
# signal fall through to here.
CONSULTANT = re.compile(
    r"\b(consultant|consulting|founder|co-founder|owner|president|CEO"
    r"|trainer|facilitator|keynote|speaker|author"
    r"|professional (learning|development) (provider|partner|consultant)"
    r"|educational consultant|literacy consultant"
    r"|Academy|Institute|Group|Partners|Solutions|Advisors)\b",
    re.I,
)
# Patch 24: a grade-level classroom literacy teacher scores F1=0, not 4.
NEGATIVE = re.compile(r"\b(\d(st|nd|rd|th)[- ]grade|classroom teacher|tutor)\b", re.I)


def tier_of(headline: str) -> str:
    h = (headline or "").strip()
    if not h:
        return "blank"
    if TIER_20.search(h):
        return "F1~20 district leadership"
    if TIER_14.search(h):
        return "F1~14 regional agency"
    if TIER_4_7.search(h):
        return "F1~4-7 coach/specialist"
    if CONSULTANT.search(h):
        return "F1~4 consultant/PD (02.2)"
    if NEGATIVE.search(h):
        return "negative (teacher/tutor)"
    return "unmatched"


ORDER = [
    "F1~20 district leadership",
    "F1~14 regional agency",
    "F1~4-7 coach/specialist",
    "F1~4 consultant/PD (02.2)",
    "negative (teacher/tutor)",
    "unmatched",
    "blank",
]


def _col(rng: str) -> list[str]:
    return [(r[0] if r else "") for r in sheets.get_values(rng)]


def _pad(cols: list[list[str]]) -> int:
    return max(len(c) for c in cols)


def _rate(hits: int, n: int) -> str:
    return f"{hits}/{n}" + (f" = {hits / n:6.1%}" if n else " =      -")


def main() -> int:
    # Row 2 onward; header is row 1.
    headlines = _col(SCORED.col("Author_Headline"))
    locations = _col(SCORED.col("Author_Location"))
    actions = _col(SCORED.col("ACTION"))
    n = _pad([headlines, locations, actions])
    headlines += [""] * (n - len(headlines))
    locations += [""] * (n - len(locations))
    actions += [""] * (n - len(actions))

    rows = [
        {"tier": tier_of(h), "us": (loc or "").strip().upper() == "US",
         "eligible": (a or "").strip() in ELIGIBLE}
        for h, loc, a in zip(headlines, locations, actions)
    ]

    total = len(rows)
    elig = sum(r["eligible"] for r in rows)
    print(f"ICP proxy calibration -- '{SCORED_POSTS_TAB}', {total} rows\n")
    print(f"Base rate (all rows):        {_rate(elig, total)}")
    us_rows = [r for r in rows if r["us"]]
    print(f"Base rate (US rows only):    "
          f"{_rate(sum(r['eligible'] for r in us_rows), len(us_rows))}")
    print(f"US share of history:         {_rate(len(us_rows), total)}\n")

    print(f"{'proxy tier':28} {'all rows':>22}   {'US rows only':>22}")
    print("-" * 78)
    for t in ORDER:
        grp = [r for r in rows if r["tier"] == t]
        gus = [r for r in grp if r["us"]]
        print(f"{t:28} {_rate(sum(r['eligible'] for r in grp), len(grp)):>22}   "
              f"{_rate(sum(r['eligible'] for r in gus), len(gus)):>22}")

    # The control the gate turns on: proxy-positive vs proxy-negative.
    pos = [r for r in rows if r["tier"].startswith("F1~")]
    neg = [r for r in rows if not r["tier"].startswith("F1~")]
    pos_us = [r for r in pos if r["us"]]
    neg_us = [r for r in neg if r["us"]]
    print("\n" + "-" * 78)
    print(f"{'proxy POSITIVE (any F1 tier)':28} "
          f"{_rate(sum(r['eligible'] for r in pos), len(pos)):>22}   "
          f"{_rate(sum(r['eligible'] for r in pos_us), len(pos_us)):>22}")
    print(f"{'proxy NEGATIVE':28} "
          f"{_rate(sum(r['eligible'] for r in neg), len(neg)):>22}   "
          f"{_rate(sum(r['eligible'] for r in neg_us), len(neg_us)):>22}")

    print("\nGATE 1 (proxy validity): the probe is only worth running if")
    print("proxy-positive converts materially better than proxy-negative. Read the")
    print("DENOMINATORS -- a high rate on a handful of rows is not a finding.")

    # GATE 2 decides whether we spend anything on LinkedIn industry code 105.
    con = [r for r in rows if r["tier"] == "F1~4 consultant/PD (02.2)"]
    con_us = [r for r in con if r["us"]]
    base = elig / total if total else 0.0
    print("\nGATE 2 (is code 105 worth scraping?)")
    print(f"  consultant/PD tier, all rows: "
          f"{_rate(sum(r['eligible'] for r in con), len(con))}")
    print(f"  consultant/PD tier, US only:  "
          f"{_rate(sum(r['eligible'] for r in con_us), len(con_us))}")
    print(f"  base rate for comparison:     {base:.1%}")
    if len(con) < 15:
        print(f"  -> n={len(con)} is too small to conclude from. Treat as NO SIGNAL,")
        print("     the same call made on the F1~14 tier at n=2. Do not spend on")
        print("     arms F/G on the strength of this alone.")
    elif con and sum(r["eligible"] for r in con) / len(con) < base * 0.5:
        print("  -> converts far below base rate. Code 105 is an F1 problem, not a")
        print("     sourcing one. STOP; do not spend on arms F/G.")
    else:
        print("  -> converts at or near base rate. Code 105 has real upside; arms")
        print("     F and G are justified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
