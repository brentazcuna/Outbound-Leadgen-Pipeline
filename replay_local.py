"""Offline synthetic replay harness for the Patch 50 Engage_Before fix.

No network calls: never calls run_scrape() (Apify) or claude_api.complete*()
(Anthropic). Builds hand-written, Apify-shaped items in memory and runs them
through the real src.apify_client.map_record(), src.scoring.compute_times(),
and src.generation.staleness_filter() functions to visually confirm that a
missing/malformed POST_DATE now produces a null Engage_Before instead of a
faked SCRAPE_TIME-based date, and that generation's staleness filter treats
that null as not-yet-eligible rather than always-eligible.

Run: python3 replay_local.py --synthetic
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, ".")
from src.apify_client import map_record
from src.core import parse_date
from src.generation import staleness_filter
from src.scoring import compute_times

SCRAPE_TIME = datetime(2026, 7, 20, 0, 0, tzinfo=timezone.utc)

SYNTHETIC_ITEMS = [
    {
        "label": "normal post, POST_DATE present",
        "item": {
            "author": {"name": "Jane Doe", "headline": "Superintendent", "type": "person"},
            "content": "A normal post about literacy.",
            "postedAt": {"date": "2026-07-01"},
            "engagement": {"likes": 5, "comments": 1},
            "linkedinUrl": "https://linkedin.com/posts/jane-doe_1",
        },
    },
    {
        "label": "missing POST_DATE (postedAt.date absent)",
        "item": {
            "author": {"name": "No Date Nancy", "headline": "Principal", "type": "person"},
            "content": "A post with no date field at all.",
            "postedAt": {},
            "engagement": {"likes": 0, "comments": 0},
            "linkedinUrl": "https://linkedin.com/posts/no-date-nancy_1",
        },
    },
    {
        "label": "malformed POST_DATE string",
        "item": {
            "author": {"name": "Bad Date Bob", "headline": "Coach", "type": "person"},
            "content": "A post with a garbage date string.",
            "postedAt": {"date": "not-a-real-date"},
            "engagement": {"likes": 2, "comments": 0},
            "linkedinUrl": "https://linkedin.com/posts/bad-date-bob_1",
        },
    },
    {
        "label": "post exactly 504h / 21 days old at scrape time",
        "item": {
            "author": {"name": "Boundary Bea", "headline": "Director", "type": "person"},
            "content": "A post exactly 21 days old at scrape time.",
            "postedAt": {"date": (SCRAPE_TIME.date() - timedelta(days=21)).isoformat()},
            "engagement": {"likes": 1, "comments": 0},
            "linkedinUrl": "https://linkedin.com/posts/boundary-bea_1",
        },
    },
]


def pre_fix_engage_before(record: dict, scrape_time: datetime) -> str:
    """The buggy pre-fix formula, reproduced here ONLY for the printed
    comparison below. Never imported from src, never runs against real
    data -- purely illustrates what the bug used to produce."""
    post_date = parse_date(record.get("POST_DATE", ""))
    if post_date is None:
        return (scrape_time.date() + timedelta(days=21)).isoformat()
    return (post_date + timedelta(days=21)).isoformat()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--synthetic", action="store_true",
                     help="run against built-in synthetic items (the only mode this harness supports)")
    args = ap.parse_args()
    if not args.synthetic:
        print("This harness only supports --synthetic: no live Apify or Anthropic calls are wired up.")
        return 1

    print(f"SCRAPE_TIME = {SCRAPE_TIME.isoformat()}\n")

    flagged = []
    scored_rows = []
    for case in SYNTHETIC_ITEMS:
        record = map_record(case["item"])
        age_hours, engage_before = compute_times(record, SCRAPE_TIME)
        old_eb = pre_fix_engage_before(record, SCRAPE_TIME)
        # age_hours is None exactly when POST_DATE failed to parse -- covers
        # both missing (empty string) and malformed (garbage string) dates.
        # record.get("POST_DATE") alone would miss the malformed case: a
        # non-empty unparseable string is still truthy.
        date_invalid = age_hours is None

        print(f"- {case['label']}")
        print(f"    POST_DATE                     = {record.get('POST_DATE')!r}")
        print(f"    age_hours (current)           = {age_hours}")
        print(f"    Engage_Before (current)        = {engage_before!r}")
        print(f"    Engage_Before (pre-fix formula) = {old_eb!r}")
        if date_invalid and old_eb != engage_before:
            print(f"    -> pre-fix bug: would have faked {old_eb!r} off SCRAPE_TIME here (now correctly null)")
        if date_invalid and engage_before is not None:
            flagged.append(f"{case['label']}: invalid POST_DATE but Engage_Before is not null ({engage_before!r})")
        print()

        scored_rows.append({
            "Post_Text": record.get("POST_TEXT_FULL") or "",
            "Author_Name": record.get("AUTHOR_NAME"),
            "Author_Headline": record.get("AUTHOR_HEADLINE"),
            "Post_Date": record.get("POST_DATE"),
            "Post_URL": record.get("POST_URL"),
            "Total_Score": "50",
            "ACTION": "Engage",
            "Engage_Before": engage_before or "",
        })

    inside, expired = staleness_filter(scored_rows)
    inside_urls = {r["Post_URL"] for r in inside}
    print(f"staleness_filter: {len(inside)} eligible, {len(expired)} expired/unknown out of {len(scored_rows)}")
    for r in scored_rows:
        if r["Engage_Before"] == "" and r["Post_URL"] in inside_urls:
            flagged.append(
                f"{r['Post_URL']}: null Engage_Before but staleness_filter treated it as eligible"
            )

    print()
    print("FLAGGED:")
    if flagged:
        for f in flagged:
            print(f"  - {f}")
    else:
        print("  (none)")

    return 1 if flagged else 0


if __name__ == "__main__":
    sys.exit(main())
