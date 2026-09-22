"""Per-lane eligible-post census over the last 7 days, from already-scored
Scored Posts rows. READ ONLY. [2026-09-22]

WHY THIS EXISTS. "Which of our 5 scrape lanes is actually producing eligible
posts" could not be answered from the sheet directly: `Discovery_Source`
(Scored Posts) has only THREE values -- "Topic Discovery", "Profile
Watchlist", "Watchlist Cluster" -- so it collapses Lane A, the V2 lane and the
V2P lane into one bucket. `keyword_yield.py` answers a related but different
question (per-KEYWORD yield) via fresh, BILLED re-scrapes; this script asks
per-LANE yield from data the pipeline has already paid for and already
scored. Nothing here spends anything.

HOW LANES ARE RESOLVED. `Discovery_Source` alone separates PW and PWC exactly
(both are profile-targeted lanes with no Query string). Splitting "Topic
Discovery" into Lane A / V2P / V2 is NOT exact: since #388 the query pools are
disjoint BY THE TAXONOMY, but Lane A's own TIER2_QUERIES independently
contains "literacy coaching" verbatim -- the same string V2's Literacy
conversation-lane carries -- so a row whose Query cell names that string
(alone or dedup-merged with another) cannot be assigned to Lane A vs V2 from
the string alone. This script does the best available split --

  1. exactly one of {Lane A, V2P, V2 remainder}'s query set matches every
     semicolon-joined part of the row's Query cell -> attributed to that lane;
  2. more than one lane's set matches -> "Topic Discovery (ambiguous)",
     reported separately, never guessed into one lane;
  3. none match (blank Query, or the apify_client lane-fallback marker
     `lane:<id> (unattributed, ...)`) -> "Topic Discovery (unattributed)".

-- and reports (2) and (3) as their own rows rather than folding them into
whichever lane looks most plausible. Read the CAVEATS block the report prints
before treating a Lane A vs V2 SPLIT as more precise than it is; the
Topic-Discovery-vs-PW-vs-PWC split above it is exact.

WINDOW. Trailing 7 CALENDAR days by `Scrape_Date` (today in ET, per
`core.ET`, back 6 days -- 7 days inclusive), matching "how many eligible
posts is each lane actually producing" -- a PRODUCTION-rate question, so this
keys on when the pipeline captured the row, not `Post_Date`. A row with a
missing or unparseable `Scrape_Date` is excluded from the window and reported
separately, never silently dropped from the printed total.

READ ONLY, enforced the same three ways as census_discrepancies.py /
dump_rows.py: this module imports no write function; its workflow passes only
GOOGLE_SERVICE_ACCOUNT_JSON (no ANTHROPIC_API_KEY, no APIFY_TOKEN, no
UNIPILE_* -- a billed call, a scrape and a POST are all impossible by
construction); it takes no input that could select a write target.

DISPATCH -- same rule as every other census in this repo: GitHub reads the
workflow FILE from the ref you dispatch, not the default branch, so this
script, `.github/workflows/lane-yield-census.yml`, and `src/apify_client.py`
must all be on the same ref:

    gh workflow run lane-yield-census.yml --ref <ref with all three>
"""
from __future__ import annotations

from collections import Counter
from datetime import timedelta

from src import action_tier, apify_client, sheets
from src.core import SCORED, SCORED_POSTS_COLUMNS, now_et, parse_date, rows_to_dicts

WINDOW_DAYS = 7

# Query sets per keyword lane, imported (not hand-copied) so this can never
# drift from what actually shipped. PW/PWC are profile-targeted -- no query
# set, resolved by Discovery_Source alone (exact).
LANE_QUERY_SETS: dict[str, set[str]] = {
    "Lane A": set(
        apify_client.TIER1_QUERIES + apify_client.TIER2_QUERIES
        + apify_client.MANDATE_QUERIES + apify_client.CANDIDATE_QUERIES
    ),
    "V2P": set(apify_client.V2_P1P2_QUERIES),
    "V2": set(apify_client.V2_REMAINDER_QUERIES),
}

AMBIGUOUS = "Topic Discovery (ambiguous -- Query matches >1 lane)"
UNATTRIBUTED = "Topic Discovery (unattributed -- blank/fallback Query)"


def _lane_for_topic_discovery_row(query_cell: str) -> str:
    """Best-effort Lane A / V2P / V2 split of a Topic-Discovery row from its
    Query cell. See the module docstring for why this is best-effort, not
    exact, and what the three return buckets mean."""
    parts = {p.strip() for p in (query_cell or "").split(";") if p.strip()}
    if not parts:
        return UNATTRIBUTED
    hits = [lane for lane, qset in LANE_QUERY_SETS.items() if parts & qset]
    if len(hits) == 1:
        return hits[0]
    if len(hits) == 0:
        return UNATTRIBUTED
    return AMBIGUOUS


def _bucket_for(row: dict) -> str:
    source = (row.get("Discovery_Source") or "").strip()
    if source == apify_client.DISCOVERY_PROFILE_WATCHLIST:
        return "PW (Profile Watchlist)"
    if source == apify_client.DISCOVERY_WATCHLIST_CLUSTER:
        return "PWC (Watchlist Cluster)"
    # "Topic Discovery" or blank -- assemble_row's own default (record.get(
    # "DISCOVERY_SOURCE", DISCOVERY_TOPIC_DISCOVERY)) means a blank cell here
    # IS a Topic Discovery row, not an unknown one. Mirrored explicitly.
    return _lane_for_topic_discovery_row(row.get("Query", ""))


def main() -> int:
    # Header check BEFORE the read -- same discipline as census_discrepancies.py
    # and census_v2.py: rows_to_dicts is a bare zip, so a drifted header would
    # make every column below read the WRONG cell and this would print a
    # confident, fabricated per-lane breakdown. This tool exists to be
    # believed about that number.
    sheets.verify_schemas(SCORED)

    rows = rows_to_dicts(sheets.get_values(SCORED.all()), SCORED_POSTS_COLUMNS)

    today = now_et().date()
    window_start = today - timedelta(days=WINDOW_DAYS - 1)

    in_window: list[dict] = []
    out_of_window = 0
    unparseable: list[dict] = []
    for r in rows:
        d = parse_date(r.get("Scrape_Date", ""))
        if d is None:
            unparseable.append(r)
            continue
        if window_start <= d <= today:
            in_window.append(r)
        else:
            out_of_window += 1

    print("=" * 78)
    print(f"LANE YIELD CENSUS -- Scrape_Date {window_start.isoformat()}..{today.isoformat()} "
          f"({WINDOW_DAYS} days, ET)   READ ONLY, nothing written")
    print(f"Scored Posts: {len(rows)} total rows -- {len(in_window)} in window, "
          f"{out_of_window} outside it, {len(unparseable)} with an unparseable/"
          f"missing Scrape_Date")
    print("=" * 78)

    totals: Counter = Counter()
    eligible: Counter = Counter()
    for r in in_window:
        bucket = _bucket_for(r)
        totals[bucket] += 1
        if action_tier.is_eligible(r.get("ACTION", "")):
            eligible[bucket] += 1

    print(f"\n{'lane':46} {'total':>8} {'eligible':>10} {'rate':>8}")
    print("-" * 78)
    row_order = (
        ["Lane A", "V2P", "V2", AMBIGUOUS, UNATTRIBUTED,
         "PW (Profile Watchlist)", "PWC (Watchlist Cluster)"]
    )
    grand_total = grand_eligible = 0
    for bucket in row_order:
        t = totals.get(bucket, 0)
        e = eligible.get(bucket, 0)
        grand_total += t
        grand_eligible += e
        rate = f"{e / t:.0%}" if t else "n/a"
        print(f"{bucket[:46]:46} {t:>8} {e:>10} {rate:>8}")
    print("-" * 78)
    rate = f"{grand_eligible / grand_total:.0%}" if grand_total else "n/a"
    print(f"{'TOTAL':46} {grand_total:>8} {grand_eligible:>10} {rate:>8}")
    if grand_total != len(in_window):
        print(f"\n  !! PARTITION CHECK FAILED: buckets sum to {grand_total}, "
              f"in-window rows are {len(in_window)}. Do not trust the table "
              "above until this is fixed.")
    else:
        print(f"\n  Partition check OK: buckets sum to exactly the "
              f"{len(in_window)} in-window rows.")

    if unparseable:
        print(f"\n{len(unparseable)} row(s) excluded for a missing/unparseable "
              "Scrape_Date (not counted above, listed so they are not silently "
              "lost):")
        for r in unparseable[:20]:
            print(f"    Post_URL={r.get('Post_URL', '')!r}  "
                  f"Scrape_Date={r.get('Scrape_Date', '')!r}")
        if len(unparseable) > 20:
            print(f"    ... and {len(unparseable) - 20} more")

    print(f"\n{'-' * 78}")
    print("CAVEATS -- read before quoting a per-lane number:")
    print("-" * 78)
    print(
        "  1. PW / PWC / Topic-Discovery-as-a-whole are EXACT (Discovery_Source "
        "is an unambiguous stamp). The Lane A / V2P / V2 split WITHIN Topic "
        "Discovery is BEST-EFFORT: Lane A's own 'literacy coaching' query is "
        "verbatim identical to a V2 Literacy-lane term, so a row whose Query "
        "cell names it cannot be assigned by string alone. Rows like that land "
        f"in {AMBIGUOUS!r}, not guessed into one lane."
    )
    print(
        f"  2. {UNATTRIBUTED!r} covers a blank Query cell or the apify_client "
        "lane-fallback marker ('lane:<id> (unattributed, ...)') -- both mean "
        "the row's own data does not say which keyword(s) found it, not that "
        "it is uncounted."
    )
    print(
        "  3. Window is by Scrape_Date (when the pipeline captured the row), "
        "not Post_Date -- this measures PRODUCTION rate, matching 'how many "
        "eligible posts is each lane actually producing', not the age "
        "distribution of what it finds."
    )
    print(
        "  4. Eligible = action_tier.is_eligible(ACTION) -- Engage or Usually "
        "Engage. An auto-skipped or Monitor row is not eligible regardless of "
        "Total_Score."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
