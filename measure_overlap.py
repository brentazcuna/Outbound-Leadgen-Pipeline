"""Temporal overlap between code-67 scrapes, read from cached Apify datasets.

WHAT THIS ANSWERS. `measure_replenishment.py` reads Run_Log and measures novelty
against the CUMULATIVE spreadsheet, which means it cannot say anything about a
config's first cycle -- that cycle skims a backlog nobody had scraped, so its
`fresh` is a backlog size, not a daily rate, and the reader excludes it by
design. This script measures the other thing: how much of one scrape was already
visible in an EARLIER scrape of the same population. Two code-67 snapshots taken
15-22 hours apart give a day-over-day delta directly, without waiting for a
second production cycle to make the Run_Log reader usable.

WHY IT EXISTS AT ALL. The 2026-07-27 cycle -- the first production code-67 run --
logged CrossRun_Dupes = 0. That is partly an ARTIFACT, not a finding: arms D and
H had already scraped code 67 the previous day, but the probe writes nothing to
the sheet ("no sheet writes" is printed by its own workflow), so production's
Layer 2 dedup had never heard of those posts. Its 337 `fresh` therefore
overstates what a second production cycle will see, and the cached probe datasets
are the only record that can quantify by how much.

COST: $0. Dataset GETs only. This module never calls run_scrape(), never imports
anything that talks to Anthropic, and never writes to the sheet. It cannot start
an actor run: the only Apify entry point it touches is fetch_items(), a GET
against an existing dataset id. Like recompute(), it deliberately does NOT call
budget_ok() -- that guard refuses to start when Apify is at its billing cap, and
blocking a free GET on a spend cap would be a bug.

WHAT IT CANNOT TELL YOU -- read before quoting a number.
Every query is capped at maxPosts (20 for all three snapshots below). LinkedIn
search ranking is not stable between runs, so a post sitting at rank 25 yesterday
and rank 15 today enters the newer dataset without being a new post. This
inflates apparent novelty and there is no way to correct for it from the datasets
alone. So the novelty figure here is an UPPER BOUND on replenishment, not a point
estimate. The same confound applies to Run_Log's `fresh`, so neither instrument
escapes it -- but a bound stated as a rate is how a sourcing decision gets made
on a number that was never measured.

Run:  python measure_overlap.py           (needs APIFY_TOKEN; workflow supplies it)
"""
from __future__ import annotations

import itertools
import os
import sys

sys.path.insert(0, ".")
from src import apify_client
from src.core import extract_activity_id, normalize_url

# Ordered oldest -> newest. `raw` is the item count each dataset MUST return; it
# is the only way to verify that an id belongs to the snapshot it is labelled
# with, exactly as scrape_probe.recompute() verifies its cached arms. A mismatch
# skips the snapshot rather than silently comparing the wrong population.
#
# All three are code 67 at maxPosts 20. D's 11 queries are the production
# literacy set and H's 12 are the KB mandate topics, so D+H is essentially the
# 22-query lane-A configuration production ran on 07-27 -- close, NOT identical
# (H carries 12 where MANDATE_QUERIES carries 11), which is why the union is
# reported as an approximation and the pairwise numbers are printed too.
SNAPSHOTS = [
    {"key": "D", "dataset": "Oj4x5z9CcsFOXd4md", "raw": 187, "queries": 11,
     "taken": "2026-07-26T15:31Z",
     "label": "arm D -- prod/literacy queries, code 67 (probe, no sheet writes)"},
    {"key": "H", "dataset": "M0yEbmgUnipAQ8esn", "raw": 197, "queries": 12,
     "taken": "2026-07-26T22:20Z",
     "label": "arm H -- KB mandate topics, code 67 (probe, no sheet writes)"},
    {"key": "P0727", "dataset": "lrT5G7zjRgYmAWczv", "raw": 386, "queries": 22,
     "taken": "2026-07-27T13:15Z",
     "label": "production lane A, FIRST code-67 cycle (Run_Log: 386 scraped, 337 fresh)"},
]

# The union treated as "everything visible before the newest snapshot". Named
# rather than computed as "all but the last" so that adding tomorrow's cycle to
# SNAPSHOTS does not silently redefine the baseline: on 07-28 the prior set
# should become D, H, P0727, and that is a decision to make explicitly.
PRIOR_KEYS = ["D", "H"]
TARGET_KEY = "P0727"


def dedup_key(url: str) -> str | None:
    """PRODUCTION's dedup key, not a lookalike.

    scoring.dedup() keys on extract_activity_id falling back to normalize_url,
    so anything else here would produce a number that cannot be compared to
    Run_Log's CrossQuery_Dupes / CrossRun_Dupes. Verified on the 07-27 dataset:
    386 raw -> 337 distinct, matching Run_Log's 386 - 49 = 337 exactly.
    """
    if not url:
        return None
    return extract_activity_id(url) or normalize_url(url)


def keys_of(items: list[dict]) -> tuple[set[str], int, int]:
    """-> (distinct keys, rows with a usable url, rows without one).

    Blank urls are counted, not dropped silently: a snapshot whose blank count is
    non-trivial has a mapping problem, and that would otherwise present as low
    overlap (i.e. as high replenishment), which is the direction that argues for
    a generation cap. A measurement bug must not be readable as a finding.
    """
    keys, usable, blank = set(), 0, 0
    for it in items:
        k = dedup_key(it.get("linkedinUrl") or "")
        if k is None:
            blank += 1
            continue
        usable += 1
        keys.add(k)
    return keys, usable, blank


def pairwise(a: set[str], b: set[str]) -> dict:
    """Overlap of two snapshots, with both directions reported.

    `b_seen_pct` is the number that matters -- what FRACTION of the newer scrape
    was already visible in the older one -- but a_only is printed too, because a
    large a_only alongside a large b_only is the signature of ranking churn under
    the maxPosts cap rather than of genuine turnover.
    """
    inter = a & b
    return {
        "a": len(a), "b": len(b), "overlap": len(inter),
        "a_only": len(a - b), "b_only": len(b - a),
        "b_seen_pct": (len(inter) / len(b) * 100) if b else 0.0,
    }


def novelty_vs_priors(target: set[str], priors: list[set[str]]) -> dict:
    """How much of `target` no earlier snapshot had seen."""
    seen = set().union(*priors) if priors else set()
    novel = target - seen
    return {
        "target": len(target), "prior_union": len(seen),
        "already_seen": len(target & seen), "novel": len(novel),
        "novel_pct": (len(novel) / len(target) * 100) if target else 0.0,
    }


def load() -> tuple[dict[str, set[str]], list[str]]:
    """Fetch every snapshot, dropping any whose item count fails its guard."""
    loaded: dict[str, set[str]] = {}
    notes: list[str] = []
    for s in SNAPSHOTS:
        print(f"\n--- {s['key']}: dataset {s['dataset']} ({s['taken']}, "
              f"{s['queries']} queries) ---")
        print(f"    {s['label']}")
        try:
            items = apify_client.fetch_items(s["dataset"])
        except Exception as exc:  # noqa: BLE001 -- one bad id must not kill the rest
            msg = f"{s['key']}: FETCH FAILED ({type(exc).__name__}: {exc}) -- skipped"
            print(f"    {msg}")
            notes.append(msg)
            continue
        if len(items) != s["raw"]:
            msg = (f"{s['key']}: GUARD FAILED -- returned {len(items)} items, "
                   f"expected {s['raw']}. This id may not be this snapshot; "
                   f"skipped rather than compared.")
            print(f"    {msg}")
            notes.append(msg)
            continue
        keys, usable, blank = keys_of(items)
        loaded[s["key"]] = keys
        print(f"    raw {len(items)}  ->  distinct {len(keys)}"
              f"   (in-run dupes {usable - len(keys)}"
              + (f", BLANK URLS {blank}" if blank else "") + ")")
        if blank:
            notes.append(f"{s['key']}: {blank} rows had no linkedinUrl")
    return loaded, notes


def report(loaded: dict[str, set[str]], notes: list[str]) -> int:
    if TARGET_KEY not in loaded:
        print(f"\nTarget snapshot {TARGET_KEY} did not load. Nothing to compare.")
        return 4
    priors = [k for k in PRIOR_KEYS if k in loaded]
    if not priors:
        print(f"\nNo prior snapshot loaded (wanted {PRIOR_KEYS}). Nothing to compare.")
        return 4

    print("\n" + "=" * 72)
    print("PAIRWISE OVERLAP")
    print("=" * 72)
    print(f"{'pair':14} {'older':>7} {'newer':>7} {'both':>7} {'newer-only':>11} "
          f"{'% of newer already seen':>24}")
    for a, b in itertools.combinations([s["key"] for s in SNAPSHOTS if s["key"] in loaded], 2):
        p = pairwise(loaded[a], loaded[b])
        print(f"{a + ' -> ' + b:14} {p['a']:>7} {p['b']:>7} {p['overlap']:>7} "
              f"{p['b_only']:>11} {p['b_seen_pct']:>23.1f}%")

    n = novelty_vs_priors(loaded[TARGET_KEY], [loaded[k] for k in priors])
    print("\n" + "=" * 72)
    print(f"HEADLINE -- {TARGET_KEY} against the union of {priors}")
    print("=" * 72)
    _w = 44
    print(f"  {'prior union (distinct posts visible earlier)':<{_w}}: {n['prior_union']}")
    print(f"  {TARGET_KEY + ' distinct':<{_w}}: {n['target']}")
    print(f"  {'already seen in a prior snapshot':<{_w}}: {n['already_seen']}")
    print(f"  {'NOT seen before':<{_w}}: {n['novel']}  ({n['novel_pct']:.1f}%)")

    print("\nHow to read this:")
    print("  This is an UPPER BOUND on replenishment, not a rate. Every query is")
    print("  capped at maxPosts 20 and LinkedIn's ranking is not stable between")
    print("  runs, so a post that merely rose above the cutoff counts as 'not seen")
    print("  before' here. Treat the novel figure as 'no more than this'.")
    print("  The prior union is an APPROXIMATION of the lane-A query set: arm H")
    print("  ran 12 KB topics where production runs 11, so a little of the overlap")
    print("  gap is query-set difference rather than time.")
    print("  Run_Log's CrossRun_Dupes cannot see any of this -- the probe writes")
    print("  nothing to the sheet, so production had no memory of D or H.")
    if notes:
        print("\nNotes:")
        for m in notes:
            print(f"  - {m}")
    return 0


def main() -> int:
    print("OVERLAP mode -- $0, dataset GETs only, no actor runs, no sheet writes.")
    if not os.environ.get("APIFY_TOKEN"):
        print("APIFY_TOKEN is not set. This reads existing datasets only, but the "
              "Apify API still requires a token.")
        return 2
    loaded, notes = load()
    return report(loaded, notes)


if __name__ == "__main__":
    raise SystemExit(main())
