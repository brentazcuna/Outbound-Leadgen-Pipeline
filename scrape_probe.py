"""Scrape probe: which lever actually restores novel-post supply?

READ-ONLY against the spreadsheet. Runs the Apify actor and writes NOTHING to
any tab. ANTHROPIC_API_KEY is deliberately absent from the probe workflow's
env, so a billed scoring call is impossible by construction.

WHY. The pipeline produced 1 eligible post on 2026-07-26. Not a volume problem
-- we scrape ~190/run against a 200-300 goal -- but a novelty problem: 139 of
190 were posts we had already seen. BASE_INPUT pins maxPosts=20, sortBy=date,
postedLimit=month, so each of 11 queries returns its 20 newest posts from a
30-day window, every day. Run daily, that set barely moves.

Four arms, each changing ONE thing against production:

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

Arm C (role-anchored queries) was dropped: Step 0 calibration found only n=2
rows in the F1~14 regional-agency tier it targets, so its result would have
been uninterpretable without extra scoring spend.
"""
from __future__ import annotations

import collections
import json
import os
import sys

sys.path.insert(0, ".")
from src import apify_client, scoring
from src.apify_client import _token
from src.core import extract_activity_id, normalize_url
from calibrate_icp_proxy import ORDER, tier_of

NEW_TOPIC_QUERIES = [
    "decodable texts", "reading intervention data", "dyslexia screening district",
    "early literacy assessment", "literacy walkthrough", "reading curriculum adoption",
    "foundational skills block", "literacy PLC", "benchmark assessment reading",
    "small group reading instruction",
]

PROD_QUERIES = apify_client.TIER1_QUERIES + apify_client.TIER2_QUERIES

ARMS = [
    ("A", "depth: prod queries, code 69, maxPosts 50", PROD_QUERIES, {"maxPosts": 50}),
    ("B", "breadth: 10 new topics, code 69", NEW_TOPIC_QUERIES, {}),
    ("D", "industry: prod queries, code 67", PROD_QUERIES, {"authorsIndustryId": ["67"]}),
    ("E", "discovery: prod queries, NO industry filter", PROD_QUERIES,
     {"authorsIndustryId": None}),
]

# Conversion rates measured by calibrate_icp_proxy.py against 488 already-scored
# rows (workflow run 30207116045, 2026-07-26). (us_rate, non_us_rate) per tier.
#
# Non-US converts at ~1% in every tier (2 eligible of 188 non-US rows), which is
# the auto-skip working: Patch 8 kills non-US authors with no US district scope.
# So predicted eligible is effectively a US-only quantity, and an arm that lifts
# raw volume without lifting US volume has not helped.
#
# F1~14 carries n=2 and therefore NO signal -- it is scored at the unmatched
# rate and flagged in the output rather than pretending 0.0% is a measurement.
RATES = {
    "F1~20 district leadership": (0.704, 0.0),
    "F1~14 regional agency":     (0.339, 0.006),   # n=2, no signal: unmatched fallback
    "F1~4-7 coach/specialist":   (0.440, 0.200),
    "negative (teacher/tutor)":  (0.143, 0.100),
    "unmatched":                 (0.339, 0.006),
    "blank":                     (0.339, 0.006),   # n=2, treated as unmatched
}
NO_SIGNAL_TIERS = {"F1~14 regional agency", "blank"}


def classify(records: list[dict], existing_urls: set, existing_ids: set) -> list[dict]:
    out = []
    for r in records:
        key = normalize_url(r["POST_URL"])
        aid = extract_activity_id(r["POST_URL"])
        novel = key not in existing_urls and not (aid is not None and aid in existing_ids)
        out.append({
            "query": r.get("QUERY", ""),
            "novel": novel,
            "us": (r.get("AUTHOR_LOCATION") or "").strip().upper() == "US",
            "tier": tier_of(r.get("AUTHOR_HEADLINE", "")),
        })
    return out


def predict_eligible(rows: list[dict]) -> float:
    total = 0.0
    for r in rows:
        if not r["novel"]:
            continue
        us_rate, non_us_rate = RATES.get(r["tier"], RATES["unmatched"])
        total += us_rate if r["us"] else non_us_rate
    return total


def report(arm: str, label: str, rows: list[dict]) -> dict:
    n = len(rows)
    novel = [r for r in rows if r["novel"]]
    novel_us = [r for r in novel if r["us"]]
    pred = predict_eligible(rows)
    print(f"\n=== ARM {arm} -- {label} ===")
    print(f"  returned          {n}")
    print(f"  novel             {len(novel)}" + (f" ({len(novel)/n:.0%})" if n else ""))
    print(f"  novel AND US      {len(novel_us)}"
          + (f" ({len(novel_us)/n:.0%} of returned)" if n else ""))
    print(f"  PREDICTED ELIGIBLE  {pred:.1f}   <-- the number that decides")
    tiers = collections.Counter(r["tier"] for r in novel)
    print("  novel by proxy tier:")
    for t in ORDER:
        if tiers.get(t):
            flag = "   [n=2 in calibration, NO SIGNAL]" if t in NO_SIGNAL_TIERS else ""
            us_t = sum(1 for r in novel if r["tier"] == t and r["us"])
            print(f"    {t:28} {tiers[t]:4}  (US {us_t}){flag}")
    per_q = collections.Counter(r["query"] for r in novel)
    tot_q = collections.Counter(r["query"] for r in rows)
    print("  novel/total per query:")
    for q, tot in tot_q.most_common():
        print(f"    {q[:44]:44} {per_q.get(q, 0):4}/{tot}")
    return {"arm": arm, "returned": n, "novel": len(novel),
            "novel_us": len(novel_us), "predicted": round(pred, 1)}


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
                            params={"token": _token()}, timeout=30)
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


def main() -> int:
    # Which arms to run. Default is every arm; the workflow passes PROBE_ARMS so
    # a single arm can be re-run without re-spending on ones already measured.
    wanted = [a.strip().upper() for a in os.environ.get("PROBE_ARMS", "").split(",")
              if a.strip()]
    arms = [a for a in ARMS if not wanted or a[0] in wanted]
    if not arms:
        print(f"No arms matched PROBE_ARMS={os.environ.get('PROBE_ARMS')!r}. "
              f"Valid: {[a[0] for a in ARMS]}")
        return 2
    print(f"Arms selected: {[a[0] for a in arms]}"
          + (f"  (PROBE_ARMS={os.environ.get('PROBE_ARMS')!r})" if wanted else " (all)"))

    if not budget_ok():
        return 3

    print("Reading dedup baseline from 'Scored Posts' (read-only)...")
    existing_urls, existing_ids = scoring.read_existing_urls()
    print(f"  {len(existing_urls)} known URLs, {len(existing_ids)} known activity ids\n")

    summary = []
    industry_dumped = False
    for arm, label, queries, overrides in arms:
        print(f"--- running arm {arm} ({len(queries)} queries, overrides={overrides}) ---")
        try:
            run = apify_client.run_scrape(queries, overrides=overrides)
            items = apify_client.fetch_items(run["defaultDatasetId"])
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
        summary.append(report(arm, label, classify(records, existing_urls, existing_ids)))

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
