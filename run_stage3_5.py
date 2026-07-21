"""One-off: run Stage 3 (generation) -> Stage 4 (verifier) -> Stage 5 (sync)
against whatever rows are already sitting eligible in Scored Posts, without
touching Stage 1 (scrape) or Stage 2 (scoring). First-ever live completion
of these stages for this pipeline, as of 2026-07-20.

Confirmed before writing this script (read-only investigation, no live
calls): main.py's only entrypoints are `daily` (always starts with
apify_client.run_scrape()) and `post` -- there is no existing Stage-3-only
path. generation.py / verifier.py / queue_sync.py have zero apify
dependency; they only touch the sheet (via src.sheets) and the Claude API.
generation.run(cfg) re-derives eligibility itself via read_eligible(), so
this script does not need to pass row IDs in -- whatever is eligible at
run time is what gets processed.

Standalone: not wired into any workflow. Not a replacement for main.py's
daily() -- daily_post_cap/weekend_post_cap stay at whatever Config already
has them (0, last checked), so Stage 6 (posting) is untouched regardless
of what this script does.

SAFETY DESIGN -- two-phase, dry run is the default:

  Phase 1 (default, no flags): runs the SAME funnel generation.run() uses --
    read_eligible() -> staleness_filter() -> gist_flag exclusion -- and
    lists exactly the rows that would reach generation. Makes ZERO API
    calls (no sheets writes, no Anthropic calls). Lets you eyeball the
    real batch before anything is spent. (An earlier version of this
    script only called read_eligible() and skipped staleness_filter(),
    which overstated the eligible count -- fixed after being caught via
    a real workflow run.)

  Phase 2 (--live flag only): runs generation.run(cfg) -> verifier.run(cfg)
    -> queue_sync.run() for real. This spends money (rough estimate at
    time of writing: ~$0.35-0.80 for ~21 rows, given caching is live) and
    writes to the production sheet (Comment_Review_Queue rows, Scored
    Posts' Comment_Status column).

Run:
  python3 run_stage3_5.py            -> Phase 1 only (dry run, safe, free)
  python3 run_stage3_5.py --live     -> Phase 1, then Phase 2 (live, costs
                                         money, writes to the sheet)

Requires GOOGLE_SERVICE_ACCOUNT_JSON always (Phase 1 already needs sheet
read access). Requires ANTHROPIC_API_KEY only for --live.
"""
from __future__ import annotations

import sys
from datetime import date

sys.path.insert(0, ".")
from src import config as config_mod
from src import generation, queue_sync, verifier


def print_eligible(rows: list[dict], label: str) -> None:
    if not rows:
        print(f"No {label} rows.")
        return
    print(f"{'Author':32} {'ACTION':16} {'Score':6} {'Engage_Before':14} Post_URL")
    for r in rows:
        print(
            f"{r['Author_Name'][:32]:32} {r['ACTION']:16} "
            f"{str(r['Total_Score']):6} {str(r['Engage_Before']):14} {r['Post_URL']}"
        )
    print(f"\n{len(rows)} {label} row(s).")


def main() -> int:
    live = "--live" in sys.argv

    # --- Phase 1: dry run, always runs, zero cost ---
    # Mirrors generation.run()'s real funnel exactly (read_eligible ->
    # staleness_filter -> gist_flag exclusion) -- NOT just read_eligible()
    # alone. An earlier version of this script only called read_eligible(),
    # which overstated the row count (showed 64 when only ~21 would survive
    # staleness_filter) -- caught via a real workflow run on 2026-07-19.
    print("=== Phase 1: what a --live run would actually process (read-only, no API calls) ===\n")
    candidates = generation.read_eligible()
    print(f"Stage: ACTION/Comment_Status eligible -> {len(candidates)} row(s)\n")

    # Phase 1 is the always-safe dry run, so it must survive an FM-1 halt and
    # still report rather than crash -- estimate_stage3_5_cost.py applies the
    # identical catch. Recompute the split by hand so the preview still lists
    # the fresh rows. NOTE: catching it here does NOT make --live safe;
    # generation.run() calls staleness_filter() with no such catch and will
    # hit the identical halt until the backlog is resolved (Phase 2 refuses to
    # proceed on this flag below, rather than crashing inside generation.run()).
    fm1_halted = False
    try:
        fresh, expired = generation.staleness_filter(candidates)
    except RuntimeError as exc:
        fm1_halted = True
        print(f"NOTE: staleness_filter() FM-1 halt caught: {exc}")
        print("Reporting the split manually and continuing the read-only dry run.\n")
        today = date.today()
        fresh, expired = [], 0
        for r in candidates:
            eb = generation.parse_date(r["Engage_Before"])
            if eb is None or eb < today:
                expired += 1
            else:
                fresh.append(r)

    print(f"Stage: staleness_filter (Engage_Before not yet passed) -> "
          f"{len(fresh)} row(s) survive, {expired} expired/unknown dropped\n")

    workable = [r for r in fresh if not generation.gist_flag(r)]
    gists = [r for r in fresh if generation.gist_flag(r)]
    if gists:
        print(f"Stage: gist_flag exclusion -> {len(gists)} row(s) dropped "
              f"(pre-v1.3 gist rows, never commented on)\n")

    print_eligible(workable, "would actually reach generation")

    if not workable:
        return 0

    if not live:
        print(
            "\nDry run only -- no generation, verifier, or sync calls made. "
            "Re-run with --live to actually process the rows above "
            "(this spends money and writes to the sheet)."
        )
        return 0

    # --- Phase 2: live, only with explicit --live flag ---
    # Safety gates before any live API call or sheet write.
    cfg = config_mod.load()

    # Breaker latch gate: mirror main.py's preflight(). run_stage3_5 --live is a
    # manual backlog push, disproportionately likely to be invoked right after a
    # breaker trip while state is being repaired by hand -- exactly when a fresh
    # generate -> verify -> sync must NOT run on top of unresolved state.
    if cfg.breaker_tripped:
        print(f"\nRefusing --live: breaker latch set: {cfg.breaker_tripped}")
        print("Resolve the breaker and clear the latch (Config tab) before running live.")
        return 1

    # If Phase 1 already hit FM-1, generation.run() will raise the identical
    # halt with no catch. Stop cleanly here instead of crashing mid-Stage-3.
    if fm1_halted:
        print(
            "\nRefusing --live: Phase 1 hit the FM-1 batch-staleness halt, and "
            "generation.run() has no catch for it. Resolve the upstream "
            "staleness backlog before running live."
        )
        return 1

    print("\n=== Phase 2: LIVE -- generation -> verifier -> sync ===")
    print("(--live passed; proceeding with real API calls and sheet writes)\n")

    print("--- Stage 3: generation ---")
    gen_summary = generation.run(cfg)
    print(
        f"candidates={gen_summary['candidates']} "
        f"expired_skipped={gen_summary['expired_skipped']} "
        f"gist_flagged={gen_summary['gist_flagged']} "
        f"generated={gen_summary['generated']} queued={gen_summary['queued']}"
    )
    if gen_summary["dropped"]:
        print(f"dropped after regen: {gen_summary['dropped']}")
    if gen_summary["mirror_exceptions"]:
        print(f"P35 mirror exceptions: {gen_summary['mirror_exceptions']}")

    if gen_summary["generated"] == 0:
        print("\nNothing generated -- stopping before verifier/sync.")
        return 0

    print("\n--- Stage 4: verifier ---")
    ver_summary = verifier.run(cfg)
    print(
        f"pending={ver_summary.get('pending', 'n/a')} "
        f"approved={ver_summary['approved']} rejected={ver_summary['rejected']} "
        f"kill_rate={ver_summary['kill_rate']:.2f}"
    )
    if ver_summary.get("b1_tripped"):
        print("B1 BREAKER TRIPPED -- kill rate exceeded threshold. Posting stays blocked.")
    if ver_summary.get("reject_detail"):
        print("reject detail:", "; ".join(ver_summary["reject_detail"]))

    print("\n--- Stage 5: sync ---")
    sync_summary = queue_sync.run()
    print(
        f"scored_updated={sync_summary['scored_updated']} "
        f"unresolved={sync_summary['unresolved']} "
        f"consistency_flags={sync_summary['consistency_flags']}"
    )

    print(
        "\nDone. Note: daily_post_cap/weekend_post_cap were not touched by "
        "this script -- Stage 6 (posting) stays inert regardless of caps."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
