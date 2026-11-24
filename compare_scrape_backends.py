"""Side-by-side scrape: Apify vs Firecrawl on the SAME lane slice. BILLED.

READ-ONLY against the spreadsheet: it scrapes, maps and compares, and writes
nothing to any tab. No ANTHROPIC_API_KEY is read. It spends on BOTH vendors:
  Apify      ~$0.004/post plus ~$0.001 per run
  Firecrawl  4 credits per posts call + 10 per enriched author (see
             src/firecrawl_client.py for the proxy USD rate)
so it refuses to start without --yes-spend. Default slice: 3 queries from lane
A and 2 authors from PW, which keeps a run around $0.30 on Apify and ~150
Firecrawl credits.

WHAT IT ANSWERS -- is Firecrawl a drop-in for Apify on this pipeline?
  1. post overlap      the same posts? (by URL, then by activity id)
  2. per-query yield   does any query read empty on one side only?
  3. author floors     check_author_population on each side's mapped records
                       (the production tripwire: a collapse here = not a drop-in)
  4. field agreement   on posts both returned: company / country / headline /
                       followers equal? (verifies the EnrichLayer field mapping
                       the Firecrawl client documents as unverified)
  5. cost              each side's total_usage_usd (Firecrawl's is a proxy)

Both sides scrape at the same moment with the same lane overrides, but they are
two different crawls of a live feed sorted by date -- a post published between
the two calls legitimately differs. Read low overlap together with per-query
yield, not alone.

Run:
  python compare_scrape_backends.py --yes-spend
  python compare_scrape_backends.py --yes-spend --lane A --n 5 --lane-profile PW --n-profile 3
  python compare_scrape_backends.py --yes-spend --firecrawl-only   (no Apify spend)
Writes a JSON report to scrape_compare_<UTC timestamp>.json.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, ".")
from src import apify_client, firecrawl_client  # noqa: E402

FIELDS = ("AUTHOR_CURRENT_COMPANY", "AUTHOR_LOCATION", "AUTHOR_HEADLINE",
          "AUTHOR_FOLLOWERS", "AUTHOR_NAME")
_ACTIVITY_RE = re.compile(r"(?:activity|share|ugcPost)[:-](\d{10,})")


def post_key(record: dict) -> str:
    """Stable identity across vendors: the LinkedIn activity id when the URL
    carries one, else the URL itself minus query string and trailing slash."""
    url = str(record.get("POST_URL") or "")
    m = _ACTIVITY_RE.search(url)
    if m:
        return m.group(1)
    return url.split("?")[0].rstrip("/")


def lane_by_id(lane_id: str):
    for label, queries, overrides in apify_client.LANES:
        if apify_client.lane_id_of(label) == lane_id:
            return label, list(queries), overrides
    raise SystemExit(f"no live lane with id {lane_id!r}; have "
                     f"{[apify_client.lane_id_of(l) for l, _, _ in apify_client.LANES]}")


def mapped(result, label: str) -> list[dict]:
    lane_id = apify_client.lane_id_of(label)
    items = list(result.items)
    if apify_client.is_profile_lane(lane_id):
        items = [i for i in items if apify_client.is_own_profile_post(i)]
    return [apify_client.map_record(i, query_fallback=label, lane_id=lane_id)
            for i in items]


def compare_records(a: list[dict], f: list[dict]) -> dict:
    """PURE. Overlap and field agreement between two mapped record lists."""
    ak = {post_key(r): r for r in a}
    fk = {post_key(r): r for r in f}
    both = sorted(set(ak) & set(fk))
    agree = {}
    for field in FIELDS:
        same = sum(1 for k in both if ak[k].get(field) == fk[k].get(field))
        agree[field] = {"equal": same, "of": len(both)}
    disagreements = []
    for k in both[:25]:
        diff = {fld: [ak[k].get(fld), fk[k].get(fld)]
                for fld in FIELDS if ak[k].get(fld) != fk[k].get(fld)}
        if diff:
            disagreements.append({"post": k, "apify_vs_firecrawl": diff})
    return {
        "apify_posts": len(ak), "firecrawl_posts": len(fk),
        "both": len(both),
        "apify_only": sorted(set(ak) - set(fk)),
        "firecrawl_only": sorted(set(fk) - set(ak)),
        "field_agreement": agree,
        "disagreement_sample": disagreements,
    }


def side_summary(result, records: list[dict]) -> dict:
    return {
        "items": len(result.items),
        "records": len(records),
        "first_call_counts": dict(result.first_call_counts),
        "missing": list(result.missing),
        "still_missing": list(result.still_missing),
        "retried": result.retried,
        "calls": len(result.runs),
        "cost_usd": round(apify_client.total_usage_usd(result.runs), 4),
        "author_population_problems": apify_client.check_author_population(records),
        "gap_counts": _gap_counts(records),
    }


def _gap_counts(records: list[dict]) -> dict:
    out: dict[str, int] = {}
    for r in records:
        for g in filter(None, str(r.get("AUTHOR_DATA_GAPS") or "").split(";")):
            g = g.strip()
            if g and g != "none":       # as_rubric_fields writes "none" when clean
                out[g] = out.get(g, 0) + 1
    return out


def run_lane(label, queries, overrides, firecrawl_only: bool) -> dict:
    print(f"\n== {label}  ({len(queries)} keys) ==")
    out = {"label": label, "keys": queries}
    f_res = firecrawl_client.scrape_lane_for(label, queries, overrides=overrides)
    f_rec = mapped(f_res, label)
    out["firecrawl"] = side_summary(f_res, f_rec)
    print(f"  firecrawl: {len(f_rec)} records, ${out['firecrawl']['cost_usd']} (proxy)")
    if not firecrawl_only:
        a_res = apify_client.scrape_lane_for(label, queries, overrides=overrides)
        a_rec = mapped(a_res, label)
        out["apify"] = side_summary(a_res, a_rec)
        out["compare"] = compare_records(a_rec, f_rec)
        print(f"  apify:     {len(a_rec)} records, ${out['apify']['cost_usd']}")
        print(f"  overlap:   {out['compare']['both']} posts in both")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--yes-spend", action="store_true",
                    help="required: this makes billed Apify and Firecrawl calls")
    ap.add_argument("--lane", default="A")
    ap.add_argument("--n", type=int, default=3)
    ap.add_argument("--lane-profile", default="PW")
    ap.add_argument("--n-profile", type=int, default=2)
    ap.add_argument("--firecrawl-only", action="store_true")
    args = ap.parse_args(argv)
    if not args.yes_spend:
        print("REFUSING: this run bills Apify and Firecrawl. Re-run with --yes-spend.")
        return 2

    report = {"started_utc": datetime.now(timezone.utc).isoformat(), "lanes": []}
    for lane_id, n in ((args.lane, args.n), (args.lane_profile, args.n_profile)):
        if not lane_id or n <= 0:
            continue
        label, keys, overrides = lane_by_id(lane_id)
        report["lanes"].append(run_lane(label, keys[:n], overrides, args.firecrawl_only))

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = f"scrape_compare_{stamp}.json"
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, default=str)
    print(f"\nreport: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
