"""Steady-state replenishment: how many NOVEL posts arrive per cycle.

READ-ONLY. Reads eight columns of 'Run_Log' and writes nothing, anywhere.
Neither ANTHROPIC_API_KEY nor APIFY_TOKEN is placed in this job's env, so
neither a billed model call nor a scrape is possible by construction. The only
cost is a free Sheets read.

WHY THIS EXISTS
Lane A (code 67, 22 queries) is PROJECTED to take eligible-per-day from ~1 to
~84, against a posting ceiling of 4-11/day. If that projection holds, 88-96% of
generation spend writes comments that expire unposted at day 21.

READ ~84 AS A PROJECTION, NOT A MEASUREMENT -- an earlier version of this
paragraph said lane A "took" eligible-per-day to ~84 "on its first cycles",
which was false in two ways at once. It was written 2026-07-27 05:04 UTC and
lane A's first cycle did not start until 13:15 UTC, eight hours later; and the
number is the SUM OF TWO ICP-PROXY PREDICTIONS (arm D 36.7 + arm H 47.6 = 84.3),
not an observed count. No run has ever confirmed an eligible-per-day figure for
lane A -- src.main prints no such count and Run_Log has no column for it. The
proxy is also known to be blind to F2/F4, which are 40 of the 80 scoring points.
This module exists precisely because projections were being quoted as outcomes;
its own docstring doing it was the sharpest possible illustration.

That may be a one-week artifact rather than a permanent leak. Probe arms D and H
both returned 100% NOVEL because neither population had ever been scraped, so
~84 is a skim of a 30-day backlog, not a rate. Once the backlog is absorbed,
eligible collapses to the REPLENISHMENT rate -- how many genuinely new posts the
population produces per day. Code 69 is believed to replenish ~12/day; code 67
has never been measured. If code 67 is similar, steady-state eligible lands near
posting capacity on its own and there is nothing to fix.

NO NEW SCRAPING IS NEEDED. Run_Log already records the inputs every cycle:

    replenishment (fresh) = scraped - xquery_dupes - xrun_dupes
    scorable              = fresh - null_content

...which is exactly what scoring.dedup() computes, logged per cycle since the
pipeline started. So this is a reader, not a measurement run.

TWO TRAPS THIS GUARDS
1. BLANK CELLS. run_log.append writes "" for every count when a cycle fails
   before scoring (there are FAILED cycles on 2026-07-24 and 2026-07-25). A bare
   int(cell) crashes on them, so counts parse to None and those cycles are
   reported separately instead of silently poisoning a mean.
2. THE FIRST CYCLE OF A CONFIG IS NOT A RATE. After any population change the
   first cycle is a backlog skim by construction -- its xrun_dupes is near zero
   because nothing has been seen before. Averaging it into a steady-state figure
   is the single easiest way to get this wrong, so each config's first cycle is
   excluded from the median and called out.

Configs are told apart by Run_Log's `lanes` column: "Tier 1 + Tier 2" is the
old code-69 pipeline, "A: code 67, ..." is lane A. That column only became a
derived value in the lane A change; before that it was a hardcoded literal, which
is why history and the new config are distinguishable at all.

Run: python3 measure_replenishment.py
"""
from __future__ import annotations

import statistics
import sys

sys.path.insert(0, ".")
from src import config as config_mod, sheets
from src.core import RUN_LOG_TAB

# Run_Log columns A..H, read off run_log.append's row literal. Note a regex over
# that function drops cycle_status and lanes and shifts every letter two left --
# this mapping is from the list literal directly, and it agrees with the
# independent check that I/J are Engage / Usually Engage.
COL_DATE, COL_STATUS, COL_LANES = 0, 1, 2
COL_SCRAPED, COL_XQUERY, COL_XRUN, COL_NULL, COL_SCORED = 3, 4, 5, 6, 7

# The posting ceiling every number here is compared against. DERIVED from the
# Config tab, not written down: it is a function of posting_window and
# spacing_minutes, and a literal would go stale the moment Derek widens the
# window or tightens the spacing -- the same trap the B7 ceiling had. The
# fallback below is the documented default, used only when the Config read
# fails, and the report says when it is in play.
DEFAULT_WINDOW = ("08:30", "17:30")
DEFAULT_SPACING = (50, 140)


def _minutes(hhmm: str) -> int:
    h, _, m = str(hhmm).strip().partition(":")
    return int(h) * 60 + int(m or 0)


def posting_ceiling(cfg=None) -> dict:
    """Posts/day the poster can physically place on one account.

    window / spacing gives the mechanical bound; daily_post_cap can bind tighter
    and currently does -- posting is paused at 0, so the effective ceiling today
    is zero and the report must not imply otherwise."""
    src = "Config tab"
    if cfg is None:
        try:
            cfg = config_mod.load()
        except Exception as exc:  # noqa: BLE001 -- context, not correctness
            print(f"  (could not read Config for the posting ceiling: "
                  f"{type(exc).__name__}: {exc}; using documented defaults)")
            cfg = None
    if cfg is None:
        window, spacing, cap, src = DEFAULT_WINDOW, DEFAULT_SPACING, None, "defaults"
    else:
        window, spacing, cap = cfg.posting_window, cfg.spacing_minutes, cfg.daily_post_cap
    span = _minutes(window[1]) - _minutes(window[0])
    lo_sp, hi_sp = spacing
    return {
        "source": src,
        "window_min": span,
        "spacing": (lo_sp, hi_sp),
        "daily_post_cap": cap,
        # Widest spacing -> fewest posts, and vice versa.
        "lo": span // hi_sp + 1,
        "hi": span // lo_sp + 1,
    }


def _int(cell) -> int | None:
    """Run_Log count -> int, or None when the cell is blank or unparseable.

    A FAILED cycle writes "" for every count, so this is the difference between
    a usable row and a crash."""
    text = str(cell).strip() if cell is not None else ""
    if not text:
        return None
    try:
        return int(float(text))
    except ValueError:
        return None


def parse_rows(values: list[list]) -> tuple[list[dict], list[dict]]:
    """Run_Log values -> (usable cycles, skipped cycles).

    A cycle is usable when scraped/xquery/xrun all parsed; null_content is
    optional (it is blank on cycles that had none). Returns dicts rather than
    tuples so the report code reads as prose."""
    usable: list[dict] = []
    skipped: list[dict] = []
    for row in values:
        def cell(i):
            return row[i] if i < len(row) else ""

        rec = {
            "date": str(cell(COL_DATE)).strip(),
            "status": str(cell(COL_STATUS)).strip(),
            "lanes": str(cell(COL_LANES)).strip() or "(blank)",
            "scraped": _int(cell(COL_SCRAPED)),
            "xquery": _int(cell(COL_XQUERY)),
            "xrun": _int(cell(COL_XRUN)),
            "null_content": _int(cell(COL_NULL)) or 0,
            "scored": _int(cell(COL_SCORED)),
        }
        if rec["scraped"] is None or rec["xquery"] is None or rec["xrun"] is None:
            rec["skip_reason"] = "blank counts (cycle failed before scoring)"
            skipped.append(rec)
            continue
        rec["fresh"] = rec["scraped"] - rec["xquery"] - rec["xrun"]
        rec["scorable"] = rec["fresh"] - rec["null_content"]
        if rec["fresh"] < 0 or rec["scorable"] < 0:
            # Cannot happen from a healthy cycle: dedup layers are subsets of
            # scraped. A negative means the row is corrupt (hand-edited, or
            # columns shifted), and averaging it would silently drag the median.
            rec["skip_reason"] = (f"negative fresh/scorable "
                                  f"({rec['fresh']}/{rec['scorable']}) -- corrupt row")
            skipped.append(rec)
            continue
        # Cross-check against what scoring actually wrote. scored < scorable means
        # batches failed and their records deferred (the FM-2 signal), so `fresh`
        # is still the right replenishment number but the cycle was not clean.
        rec["deferred"] = (rec["scorable"] - rec["scored"]
                           if rec["scored"] is not None else None)
        # The success metric from the lane A checklist: dupes must fall as a
        # FRACTION of scraped, not in absolute terms.
        rec["fresh_pct"] = (rec["fresh"] / rec["scraped"]) if rec["scraped"] else 0.0
        usable.append(rec)
    return usable, skipped


def group_by_config(cycles: list[dict]) -> dict[str, list[dict]]:
    """Group cycles by their `lanes` string, preserving sheet order within each
    group so 'first cycle' means what it says."""
    groups: dict[str, list[dict]] = {}
    for c in cycles:
        groups.setdefault(c["lanes"], []).append(c)
    return groups


def partition_by_day(group: list[dict]) -> tuple[list[dict], list[dict]]:
    """Split a config's cycles into first-of-day and same-day re-runs.

    A second cycle on the same date scrapes a population it saw hours earlier,
    so its xrun_dupes is inflated and its `fresh` is not a daily replenishment
    rate. Measured on real code-69 history: first-of-day cycles run ~30
    fresh/cycle while same-day repeats run ~7.5, so mixing them pulls the median
    down by about a fifth and understates the surplus.

    Relies on Run_Log being append-only, which makes sheet order chronological --
    run_date carries no time component, so position is the only ordering signal
    within a date."""
    seen: set[str] = set()
    first_of_day: list[dict] = []
    repeats: list[dict] = []
    for c in group:
        if c["date"] in seen:
            repeats.append(c)
        else:
            first_of_day.append(c)
            seen.add(c["date"])
    return first_of_day, repeats


def _declining(fresh: list[int]) -> dict | None:
    """Is the series still falling rather than sitting at a rate?

    A median over a decaying series is the midpoint of the decay, not a steady
    state -- it overstates the current rate. Compares the first half's mean to
    the second half's; needs at least 4 points for the halves to mean anything."""
    if len(fresh) < 4:
        return None
    half = len(fresh) // 2
    early = sum(fresh[:half]) / half
    late = sum(fresh[half:]) / len(fresh[half:])
    if late < early * 0.75:
        return {"early": early, "late": late, "latest": fresh[-1],
                "drop_pct": 1 - (late / early) if early else 0.0}
    return None


def steady_state(group: list[dict]) -> dict:
    """Median/mean fresh for a config, from FIRST-OF-DAY cycles only, and
    excluding the config's first cycle.

    Two exclusions, for two different reasons. The config's first cycle after a
    population change is a backlog skim -- nothing has been seen before, so
    xrun_dupes is near zero and `fresh` is the backlog rather than the rate.
    Same-day re-runs are excluded because they re-measure a population already
    scraped that day. One cycle alone therefore yields no steady state at all,
    which is reported rather than papered over with a single data point."""
    first_of_day, repeats = partition_by_day(group)
    body = first_of_day[1:]
    rep_fresh = [c["fresh"] for c in repeats]
    base = {
        "first_excluded": first_of_day[0]["fresh"] if first_of_day else None,
        "repeats_n": len(repeats),
        "repeats_median": statistics.median(rep_fresh) if rep_fresh else None,
    }
    if not body:
        return {**base, "n": 0, "median": None, "mean": None, "trend": [],
                "declining": None}
    fresh = [c["fresh"] for c in body]
    return {
        **base,
        "n": len(fresh),
        "median": statistics.median(fresh),
        "mean": sum(fresh) / len(fresh),
        "trend": fresh,
        "declining": _declining(fresh),
    }


def report(cycles: list[dict], skipped: list[dict]) -> None:
    print(f"Replenishment -- '{RUN_LOG_TAB}', {len(cycles)} usable cycles, "
          f"{len(skipped)} skipped\n")

    groups = group_by_config(cycles)
    for lanes, group in groups.items():
        print(f"=== config: {lanes}  ({len(group)} cycles) ===")
        print(f"  {'date':12} {'scraped':>8} {'xquery':>7} {'xrun':>6} "
              f"{'FRESH':>6} {'scorable':>9} {'fresh%':>7}")
        _fod, _reps = partition_by_day(group)
        _first = _fod[0] if _fod else None
        _rep_ids = {id(c) for c in _reps}
        for c in group:
            marks = []
            if c is _first:
                marks.append("config's first cycle (backlog skim, excluded)")
            if id(c) in _rep_ids:
                marks.append("same-day re-run (excluded from the rate)")
            if c["deferred"]:
                # scoring wrote fewer rows than were scorable -> failed batches.
                marks.append(f"{c['deferred']} deferred (batches failed)")
            mark = ("  <- " + "; ".join(marks)) if marks else ""
            print(f"  {c['date']:12} {c['scraped']:>8} {c['xquery']:>7} {c['xrun']:>6} "
                  f"{c['fresh']:>6} {c['scorable']:>9} {c['fresh_pct']:>6.0%}{mark}")

        ss = steady_state(group)
        if ss["n"] == 0:
            print(f"\n  NO STEADY STATE YET: this config has run once. Its {ss['first_excluded']}"
                  f" fresh posts are a backlog skim, not a rate.")
            print("  Re-run after the config's SECOND cycle -- that is the first cycle whose")
            print("  xrun_dupes reflects a population already seen.")
        elif ss["n"] == 1:
            # Honest labelling: one post-backlog cycle is the first real
            # observation of the rate, but it is not yet a steady state and a
            # "median" over one point would overstate it.
            print(f"\n  FIRST CLEAN OBSERVATION: {ss['median']:.0f} fresh/cycle (n=1).")
            print("  This is the first cycle whose xrun_dupes reflect a seen population, so it")
            print("  is a real reading -- but it is one data point, not a steady state. Treat it")
            print("  as an order of magnitude and re-run after another cycle or two.")
        else:
            print(f"\n  steady-state fresh/cycle: median {ss['median']:.0f}, "
                  f"mean {ss['mean']:.1f}  (n={ss['n']} first-of-day cycles, "
                  f"config's first excluded)")
            print(f"  trend (oldest to newest): {ss['trend']}")
            dec = ss["declining"]
            if dec:
                # A median over a decaying series is the midpoint of the decay,
                # not a rate. Saying "steady state 30" while the series runs
                # 45->12 would overstate the current number by 2.5x.
                print(f"\n  NOT YET STEADY -- still declining: first half averages "
                      f"{dec['early']:.1f}, second half {dec['late']:.1f} "
                      f"({dec['drop_pct']:.0%} lower).")
                print(f"  The median OVERSTATES the current rate. Best current estimate is the")
                print(f"  latest first-of-day cycle: {dec['latest']} fresh. Backlog is likely")
                print("  still being absorbed; re-run once the series flattens.")
        if ss["repeats_n"]:
            print(f"\n  same-day re-runs excluded: {ss['repeats_n']} "
                  f"(median {ss['repeats_median']:.0f} fresh -- they re-scrape a "
                  f"population seen hours earlier,")
            print("  so they measure re-scrape overlap rather than daily replenishment)")
        print()

    if skipped:
        print("SKIPPED:")
        for s in skipped:
            print(f"  {s['date']:12} status={s['status'] or '(blank)':10} "
                  f"lanes={s['lanes']}  -- {s['skip_reason']}")
        print()

    pc = posting_ceiling()
    lo, hi = pc["lo"], pc["hi"]
    cap = pc["daily_post_cap"]
    print("=" * 72)
    print("HOW TO READ THIS")
    print(f"  Posting ceiling, derived from the {pc['source']}: {lo}-{hi}/day on one account")
    print(f"  ({pc['window_min']}-min window at {pc['spacing'][0]}-{pc['spacing'][1]} min spacing).")
    if cap is not None and cap < lo:
        # The mechanical bound is not the binding one. Saying "compare to 4-11"
        # while the cap is 0 would misstate the whole comparison.
        print(f"  BUT daily_post_cap is {cap}, which binds tighter -- the effective ceiling")
        print(f"  today is {cap}/day"
              + (" (posting is paused)." if cap == 0 else "."))
        print(f"  The {lo}-{hi} figure is what it becomes when the cap is raised.")
    print("  Compare each config's steady-state fresh/cycle to it:")
    print(f"    fresh/cycle near {lo}-{hi}   -> eligible lands near posting capacity on its own;")
    print("                            the generation cap is unnecessary.")
    print("    fresh/cycle >> 30       -> the surplus is structural and permanent;")
    print("                            cap generation before posting resumes.")
    print("  fresh is posts SCRAPED and novel -- eligible is lower still, since scoring")
    print("  rejects most of them. Treat fresh as the ceiling on eligible, not as eligible.")


def main() -> int:
    print(f"Reading '{RUN_LOG_TAB}' columns A:H (read-only)...")
    values = sheets.get_values(f"'{RUN_LOG_TAB}'!A2:H")
    if not values:
        print(f"  No rows in '{RUN_LOG_TAB}'. Nothing to measure.")
        return 2
    print(f"  {len(values)} rows\n")
    cycles, skipped = parse_rows(values)
    if not cycles:
        print("  No usable cycles: every row had blank counts. Nothing to measure.")
        return 2
    report(cycles, skipped)
    return 0


if __name__ == "__main__":
    sys.exit(main())
