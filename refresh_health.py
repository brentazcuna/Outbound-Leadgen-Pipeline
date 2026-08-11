"""Regenerate the 'Pipeline Health' tab from Run_Log and Config. $0.

WHY. The health tab is what Derek reads to see how each stage is doing. Built by
hand it is correct for about a day: the 07-27 cycle's numbers were stale within
24 hours, and every rebuild is an opportunity to retype a figure wrong. This
reads the two most recent real cycles and rewrites the tab from them, so
updating Derek is one dispatch instead of a reconstruction.

COST: $0 by construction. Reads Run_Log columns A:Z and the Config tab; writes
one tab. The workflow places only GOOGLE_SERVICE_ACCOUNT_JSON in the env, so
neither Anthropic nor Apify can be charged -- the same guarantee
measure_replenishment.py has, and for the same reason.

WHAT IT WILL NOT DO. It never writes to Scored Posts, Comment_Review_Queue,
Run_Log or Config, and it does not touch the Data Dashboard -- that is Derek's
curated layout and appending to it would wreck the thing it is for.

DERIVED, NOT HARDCODED -- the point of the exercise:
  * fresh      = scraped - xquery_dupes - xrun_dupes  (same identity as
                 measure_replenishment.py, so the two agree by construction)
  * eligible   = Engage + Usually Engage
  * capacity   = posting window / spacing, read from Config, so it stays right
                 if Derek changes the window instead of silently claiming 4-11
  * pause text = read from Config, so an un-pause shows up here without an edit
A number typed into this file is a number that will be wrong later.

WHICH CYCLES. The newest row with Cycle_Status OK and a real `lanes` string is
"today"; the one before it is the contrast column. TRIAGE rows and the
`lanes = n/a` rows written by run_stage3_5.py are skipped -- they carry no
counts, and including one would blank the tab.

Run:  python refresh_health.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone

sys.path.insert(0, ".")
from src import config as config_mod
from src import sheets
from src.core import RUN_LOG_TAB

HEALTH_TAB = "Pipeline Health"

# The write is an OVERWRITE of a fixed range, and the range must be at least as
# tall as anything previously written or the leftovers survive underneath. The
# hand-built first version of this tab was 32 rows; build() returns 18, so a
# naive A1:H18 write would have left 14 rows of superseded narrative sitting
# below fresh numbers -- stale text that reads as current. Padding to a constant
# height makes every refresh idempotent regardless of what was there before.
TAB_HEIGHT = 48

# Run_Log column indices. Named rather than inlined, and the first eight match
# measure_replenishment.py's constants exactly so the two modules cannot drift
# into reading different columns for the same quantity.
C_DATE, C_STATUS, C_LANES = 0, 1, 2
C_SCRAPED, C_XQUERY, C_XRUN, C_NULL, C_SCORED = 3, 4, 5, 6, 7
C_ENGAGE, C_UENGAGE, C_MONITOR, C_SKIP = 8, 9, 10, 11
C_GENERATED, C_BREAKERS, C_RUBRICS = 14, 21, 22


def _int(v) -> int | None:
    try:
        return int(float(str(v).strip()))
    except (TypeError, ValueError):
        return None


def parse_cycles(values: list[list]) -> list[dict]:
    """Run_Log rows -> real cycles, newest last. Skips anything without counts."""
    out = []
    for row in values[1:]:
        def cell(i):
            return row[i] if i < len(row) else ""
        status = str(cell(C_STATUS)).strip().upper()
        lanes = str(cell(C_LANES)).strip()
        scraped = _int(cell(C_SCRAPED))
        # A cycle needs a status, a real lane string and a scrape count. TRIAGE
        # rows and run_stage3_5's "n/a" rows fail all three and are dropped --
        # the blank-cell guard is load-bearing, not defensive.
        if status != "OK" or not lanes or lanes.lower().startswith("n/a") or scraped is None:
            continue
        out.append({
            "date": str(cell(C_DATE)).strip(), "lanes": lanes, "scraped": scraped,
            "xquery": _int(cell(C_XQUERY)) or 0, "xrun": _int(cell(C_XRUN)) or 0,
            "null": _int(cell(C_NULL)) or 0, "scored": _int(cell(C_SCORED)) or 0,
            "engage": _int(cell(C_ENGAGE)) or 0, "uengage": _int(cell(C_UENGAGE)) or 0,
            "generated": _int(cell(C_GENERATED)) or 0,
            "breakers": str(cell(C_BREAKERS)).strip() or "none",
            "rubrics": str(cell(C_RUBRICS)).strip(),
        })
    return out


def derive(c: dict) -> dict:
    """Add the quantities the tab reports but Run_Log does not store."""
    fresh = c["scraped"] - c["xquery"] - c["xrun"]
    eligible = c["engage"] + c["uengage"]
    return dict(c, fresh=fresh, eligible=eligible,
                seen_before=c["xrun"],
                fresh_pct=(fresh / c["scraped"] * 100) if c["scraped"] else 0.0,
                elig_pct=(eligible / c["scored"] * 100) if c["scored"] else 0.0)


def posting_capacity(cfg) -> tuple[int, int]:
    """Posts/day from the window and spacing, both read from Config.

    Hardcoding "4-11" would go stale the moment Derek widens the window, and
    would do it silently, in the one place he looks to check.
    """
    start, end = cfg.posting_window
    lo_gap, hi_gap = cfg.spacing_minutes

    def mins(hhmm: str) -> int:
        h, m = (hhmm.split(":") + ["0"])[:2]
        return int(h) * 60 + int(m)

    window = max(0, mins(end) - mins(start))
    if window == 0 or hi_gap <= 0 or lo_gap <= 0:
        return (0, 0)
    # POSTS, not intervals: n gaps fit n+1 posts. At 540 minutes and 140-minute
    # spacing the posts land at 0/140/280/420 -- four of them, not three. The
    # first version of this returned window//gap and shipped 3-10 into Derek's
    # tab against the 4-11 on record everywhere else. The recorded figure was
    # right and the derivation was wrong; an off-by-one that reads as plausible
    # is exactly the kind that survives.
    return (window // hi_gap + 1, window // lo_gap + 1)


def pause_state(cfg) -> dict:
    """Human-readable pause status, read live so an un-pause needs no edit."""
    gen_on = cfg.generation_enabled
    cap = cfg.daily_post_cap
    return {
        "gen_status": "RUNNING" if gen_on else "PAUSED BY US",
        "gen_note": ("Generating normally." if gen_on else
                     "Paused deliberately -- no comments are written until the "
                     "closer-rubric change has been reviewed (Stem_Ablation tab)."),
        "post_status": "RUNNING" if cap > 0 else "PAUSED BY US",
        "latched": cfg.breaker_tripped or "",
    }


def build(cur: dict, prev: dict | None, cfg) -> list[list]:
    """The whole tab, as rows. Pure -- no I/O, so it is testable offline."""
    lo, hi = posting_capacity(cfg)
    ps = pause_state(cfg)
    prev_col = (lambda k, fmt=str: fmt(prev[k])) if prev else (lambda k, fmt=str: "n/a")
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    # A cycle is "the first on a new config" when there is NO PREVIOUS CYCLE to
    # contrast against -- NOT when cross-run duplicates happen to be zero.
    #
    # MEASURED 2026-08-11, and this had been wrong for a week. Since
    # postedLimit went month -> 24h on 2026-08-05, `xrun == 0` is the NORMAL,
    # DESIGNED state: we ask LinkedIn only for the last day, so there is very
    # little left to re-see. Keying the caution to it meant the top line of the
    # tab told Derek to discount a REAL daily rate as "a one-off backlog skim"
    # on every cycle -- on 08-10 (2 eligible) and again on 08-11 (12 eligible).
    # A false caution on the one line he is told to read first is worse than no
    # banner at all. `prev` is the honest signal and build() already has it.
    first_cycle = prev is None

    if first_cycle:
        banner = (f"CAUTION: there is no earlier cycle to compare against, so this "
                  f"cycle's {cur['fresh']} 'new' posts may be a one-off backlog skim "
                  f"rather than a daily rate. Wait for the next cycle.")
    elif cur["xrun"] == 0:
        banner = (f"Seeing 0 posts we already had is EXPECTED at a 24-hour scrape "
                  f"window -- we ask only for the last day, so there is little to "
                  f"re-see. These {cur['fresh']} new posts ARE a daily rate, not a "
                  f"backlog skim. Nothing here needs action.")
    else:
        banner = (f"THE BACKLOG IS GONE. Cycle-to-cycle, we re-scrape a similar number "
                  f"of posts and most are ones we already have: {cur['seen_before']} of "
                  f"{cur['scraped']} were already in the sheet, leaving {cur['fresh']} "
                  f"new ({cur['fresh_pct']:.0f}%). Read TODAY, not any single earlier "
                  f"cycle -- the first cycle after a sourcing change always looks huge "
                  f"because it skims a backlog nobody had touched.")

    rows = [
        ["PIPELINE HEALTH -- one row per stage", "", "", "", "", "", "", ""],
        [f"Auto-generated {stamp} from Run_Log by refresh_health.py. Latest cycle: "
         f"{cur['date']} ({cur['lanes']}). Contrast column: "
         f"{prev['date'] if prev else 'none available'}.", "", "", "", "", "", "", ""],
        ["", "", "", "", "", "", "", ""],
        ["READ THIS FIRST:", "", "", "", "", "", "", ""],
        [banner, "", "", "", "", "", "", ""],
        ["", "", "", "", "", "", "", ""],
        ["Stage", "What it does", f"TODAY ({cur['date']})",
         f"Previous ({prev['date'] if prev else 'n/a'})", "Your target", "Status",
         "What it means", "Blocking / next"],
        ["1. SCRAPE", "Pulls LinkedIn posts matching our queries",
         f"{cur['scraped']} posts", prev_col("scraped", lambda v: f"{v} posts"),
         "200-300", "ABOVE TARGET" if cur["scraped"] >= 200 else "BELOW TARGET",
         f"Lane: {cur['lanes']}.", "Nothing. Working." if cur["scraped"] >= 200
         else "Volume below target -- check the scrape config."],
        ["2. DEDUP", "Drops posts we have already seen",
         f"{cur['seen_before']} already seen, {cur['fresh']} new",
         prev_col("fresh", lambda v: f"{v} new"), "--",
         "FIRST CYCLE -- NOT A RATE" if first_cycle else
         ("NOW MEANINGFUL" if cur["xrun"] > 0 else "AS EXPECTED AT A 24h WINDOW"),
         f"About {cur['fresh_pct']:.0f}% of each daily scrape is new.",
         "Two more cycles to confirm the trend."],
        ["3. SCORE", "Rates every post 0-80 on fit", f"{cur['scored']} scored",
         prev_col("scored", lambda v: f"{v} scored"), "50+ selected", "AS EXPECTED",
         "Only new posts are scored, so this tracks dedup.", "Nothing. Working."],
        ["4. ELIGIBLE", "Posts clearing the 45-point bar, worth a comment",
         f"{cur['eligible']} ({cur['engage']} Engage + {cur['uengage']} Usually Engage)",
         prev_col("eligible"), "50+ per batch", "THE KEY NUMBER",
         f"{cur['elig_pct']:.0f}% of scored posts clear the bar. Posting capacity on one "
         f"account is {lo}-{hi}/day, so supply is "
         + ("INSIDE capacity." if lo <= cur["eligible"] <= hi else
            "ABOVE capacity." if cur["eligible"] > hi else "BELOW capacity."),
         "Watch for 2-3 more cycles."],
        ["5. GENERATE", "Writes the comment",
         f"{cur['generated']} comments", prev_col("generated"), "100% of eligible",
         ps["gen_status"], ps["gen_note"],
         "YOUR REVIEW -- 20 pairs in Stem_Ablation." if ps["gen_status"] != "RUNNING"
         else "Nothing. Working."],
        ["6. VERIFY", "Second AI pass that rejects weak comments",
         "0 (nothing to verify)" if cur["generated"] == 0 else "see Run_Log",
         "--", "95%+ approved", "READY",
         f"Versions in the last cycle: {cur['rubrics'] or 'n/a'}.", "Nothing. Working."],
        # NOT A COUNT, DELIBERATELY. This cell read "0 -- paused since launch"
        # as a hardcoded literal. That was true once and became false the
        # moment posting went live; on 2026-08-11 it claimed 0 while the
        # pipeline was posting to its 25/day cap.
        #
        # THE NUMBER IS NOT KNOWABLE FROM HERE, which is why nothing is
        # computed: posting happens in poster wakes, and poster.py never calls
        # run_log.append -- verified 2026-08-11, no run_log reference in that
        # module. Run_Log's `posted` column is therefore blank on every daily
        # row. Reading it would print 0 just as falsely, only with arithmetic
        # behind it. Say where the truth lives instead of inventing a figure.
        ["7. POST", "Publishes to LinkedIn", "not recorded in Run_Log -- see right",
         "--", "50-80/day", ps["post_status"],
         f"Capacity on ONE account is {lo}-{hi}/day, derived from the "
         f"{cfg.posting_window[0]}-{cfg.posting_window[1]} window and "
         f"{cfg.spacing_minutes[0]}-{cfg.spacing_minutes[1]} min spacing. "
         f"50-80/day needs 5-8 accounts.",
         "Posting runs in separate poster wakes, which do not write Run_Log. "
         "Count Posted_At in Comment_Review_Queue for the real figure."],
        ["", "", "", "", "", "", "", ""],
        ["BREAKERS: " + ("NONE -- pipeline healthy." if not ps["latched"]
                         else f"LATCHED -- {ps['latched']}"), "", "", "", "", "", "", ""],
        ["", "", "", "", "", "", "", ""],
        ["This tab is regenerated by refresh_health.py. Do not hand-edit it -- edits are "
         "overwritten on the next refresh. Narrative that must survive belongs in the "
         "script.", "", "", "", "", "", "", ""],
    ]
    if len(rows) > TAB_HEIGHT:
        raise RuntimeError(
            f"build() produced {len(rows)} rows but TAB_HEIGHT is {TAB_HEIGHT}. "
            f"Raise TAB_HEIGHT -- silently truncating would drop the bottom of the "
            f"tab, and the bottom is where the caveats live.")
    # Pad to a constant height so the overwrite always covers every row any
    # previous version wrote. Without this, a shorter run leaves the tail of a
    # longer one in place and it reads as current.
    return rows + [[""] * 8 for _ in range(TAB_HEIGHT - len(rows))]


def main() -> int:
    print("REFRESH HEALTH -- $0, reads Run_Log + Config, writes one tab.")
    values = sheets.get_values(f"'{RUN_LOG_TAB}'!A1:Z")
    cycles = parse_cycles(values)
    if not cycles:
        print("No usable cycle rows in Run_Log (all TRIAGE / blank). Nothing written.")
        return 4
    cur = derive(cycles[-1])
    prev = derive(cycles[-2]) if len(cycles) > 1 else None
    cfg = config_mod.load()

    rows = build(cur, prev, cfg)
    sheets.update_values(f"'{HEALTH_TAB}'!A1:H{len(rows)}", rows)
    print(f"  latest cycle : {cur['date']} -- {cur['scraped']} scraped, "
          f"{cur['fresh']} fresh, {cur['scored']} scored, {cur['eligible']} eligible")
    if prev:
        print(f"  contrast     : {prev['date']} -- {prev['eligible']} eligible")
    lo, hi = posting_capacity(cfg)
    print(f"  capacity     : {lo}-{hi}/day (derived from Config)")
    print(f"  wrote {len(rows)} rows to '{HEALTH_TAB}'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
