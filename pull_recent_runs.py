"""Pull already-completed Apify actor runs and dedup them locally. NOT part
of the pipeline -- not wired into any workflow that runs automatically.
NEVER calls run_scrape() (no new scrape,
no new Apify cost): only GET https://api.apify.com/v2/acts/.../runs (list
recent runs) and the real src.apify_client.fetch_items() (a GET on a
dataset already paid for). Never touches the Sheet, never calls Anthropic.

1. Lists recent SUCCEEDED runs for harvestapi~linkedin-post-search.
2. Selects the runs whose finishedAt falls in the 2026-07-19 19:16-20:33
   window (printed before any data pull, for confirmation against the
   Apify console's own run list).
3. Pulls each selected run's dataset via fetch_items(), map_record()s
   every item, and combines all records into one list.
4. Runs that combined list through the real src.scoring.dedup() (Layer 1
   only -- existing_urls/existing_activity_ids both empty, since this is
   purely a within-batch check across the 6 datasets combined).
5. Separately classifies each dedup-caught duplicate as "caught by
   normalize_url()" vs "caught only by extract_activity_id()" (i.e. would
   have slipped through the pre-hardening dedup()), by replaying the same
   seen-sets logic dedup() itself uses.

This docstring said "not imported by tests_logic.py" until P95, when the suite
began importing classify_duplicates to bind it to the real dedup(). MODULE
IMPORT MUST STAY SIDE-EFFECT FREE AND OFFLINE for that to hold: every network
call lives inside a function, and the token (_auth_headers) is never read at import. Keep it
that way, or the offline suite acquires a network dependency.

Run: python3 pull_recent_runs.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone

import requests

sys.path.insert(0, ".")
from src.apify_client import ACTOR_ID, APIFY_BASE, _auth_headers, fetch_items, map_record
from src.core import extract_activity_id, normalize_url
from src.scoring import dedup

WINDOW_START = datetime(2026, 7, 19, 19, 16, tzinfo=timezone.utc)
WINDOW_END = datetime(2026, 7, 19, 20, 33, tzinfo=timezone.utc)


def list_recent_runs(limit: int = 20, desc: bool = False) -> list[dict]:
    """Apify returns runs OLDEST-first by default, so a bare limit=20 is the
    twenty oldest runs, not the twenty most recent. This script's date-window
    filter is order-independent, hence the False default; pass desc=True when
    "recent" is meant literally (scrape_probe's recompute does)."""
    params = {"status": "SUCCEEDED", "limit": limit}
    if desc:
        params["desc"] = "1"
    r = requests.get(
        f"{APIFY_BASE}/acts/{ACTOR_ID}/runs",
        params=params,
        headers=_auth_headers(),
        timeout=60,
    )
    r.raise_for_status()
    return r.json()["data"]["items"]


def parse_ts(s: str | None) -> datetime | None:
    if not s:
        return None
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def classify_duplicates(records: list[dict]) -> tuple[int, int]:
    """Replays dedup()'s own matching logic to count, separately: dupes
    caught by normalize_url() alone, vs dupes that normalize_url() would
    have MISSED and only extract_activity_id() caught (the new hardening,
    commit d7ba5b3). Mirrors dedup()'s exact seen-set order so the totals
    agree with the real function."""
    seen_urls: set[str] = set()
    seen_activity_ids: set[str] = set()
    url_dupes = 0
    activity_only_dupes = 0
    for r in records:
        url_key = normalize_url(r["POST_URL"])
        activity_key = extract_activity_id(r["POST_URL"])
        url_hit = url_key in seen_urls
        activity_hit = activity_key is not None and activity_key in seen_activity_ids
        if url_hit:
            url_dupes += 1
        elif activity_hit:
            activity_only_dupes += 1
        if not (url_hit or activity_hit):
            seen_urls.add(url_key)
            if activity_key is not None:
                seen_activity_ids.add(activity_key)
    return url_dupes, activity_only_dupes


def main() -> int:
    print(f"Listing recent SUCCEEDED runs for {ACTOR_ID} ...")
    runs = list_recent_runs()
    print(f"{len(runs)} SUCCEEDED runs returned.\n")

    print("All runs (id, finishedAt, datasetItemCount):")
    for run in runs:
        finished = run.get("finishedAt")
        count = (run.get("stats") or {}).get("datasetItemCount")
        print(f"  {run['id']}  finishedAt={finished}  items={count}")
    print()

    selected = []
    for run in runs:
        finished = parse_ts(run.get("finishedAt"))
        if finished is not None and WINDOW_START <= finished <= WINDOW_END:
            selected.append(run)

    print(f"Selected {len(selected)} runs in the 2026-07-19 19:16-20:33 UTC window:")
    for run in selected:
        count = (run.get("stats") or {}).get("datasetItemCount")
        print(f"  {run['id']}  dataset={run['defaultDatasetId']}  finishedAt={run['finishedAt']}  items={count}")
    print()

    if len(selected) != 6:
        print(f"WARNING: expected 6 runs in this window, found {len(selected)}. "
              "Proceeding with what matched -- verify against the Apify console before trusting totals.\n")

    all_records = []
    for run in selected:
        items = fetch_items(run["defaultDatasetId"])
        print(f"  fetched {len(items)} raw items from dataset {run['defaultDatasetId']} (run {run['id']})")
        all_records.extend(map_record(item) for item in items)

    print(f"\nTotal raw records pulled (pre-dedup, combined across {len(selected)} datasets): {len(all_records)}")

    fresh, xquery, xrun = dedup(all_records, set(), set())
    print(f"Survived dedup() (genuinely unique pool): {len(fresh)}")
    print(f"Caught as within-batch duplicates (xquery): {xquery}")

    url_dupes, activity_only_dupes = classify_duplicates(all_records)
    print(f"\nOf those {xquery} duplicates:")
    print(f"  caught by normalize_url() (would have been caught before the hardening): {url_dupes}")
    print(f"  caught ONLY by extract_activity_id() (normalize_url() alone would have MISSED these): {activity_only_dupes}")

    assert url_dupes + activity_only_dupes == xquery, "classification total must match dedup()'s own xquery count"

    return 0


if __name__ == "__main__":
    sys.exit(main())
