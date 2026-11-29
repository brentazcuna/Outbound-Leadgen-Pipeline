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
  python3 run_stage3_5.py --live --limit 20
                                     -> as above, but generate only the TOP 20
                                        eligible rows by Total_Score
  python3 run_stage3_5.py --live --limit 8 --hold
                                     -> as above, but every queue row is BORN
                                        held: Posted_Status "Skipped: test hold
                                        (no post) YYYY-MM-DD", so the poster
                                        never picks it [P131]. For testing
                                        comment wording live without posting.

--limit exists because the backlog outgrew this script's assumptions. The
paragraph above still says "~21 rows"; on 2026-08-02 the real figure was 107,
because the operator pause ran from July with pipeline_enabled TRUE, so scoring
kept filling Scored Posts while generation was off. At that size verifier.run()
is the thing that breaks, not generation -- see the note on the limit parameter
in src/generation.run(). Held-back rows stay eligible; nothing is marked.

Requires GOOGLE_SERVICE_ACCOUNT_JSON always (Phase 1 already needs sheet
read access). Requires ANTHROPIC_API_KEY only for --live.
"""
from __future__ import annotations

import sys
from datetime import date

sys.path.insert(0, ".")
from src import config as config_mod
from src import claude_api, generation, queue_sync, verifier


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


def parse_limit(argv: list[str]) -> int | None:
    """PURE: read --limit N off argv. None when absent, so the default is the
    long-standing "process everything workable" behaviour.

    Raises on a missing, non-positive or unparseable value rather than silently
    falling back to None -- a typo'd --limit that quietly meant "no limit" would
    spend the whole backlog, which is the exact outcome the flag exists to
    prevent. Fail loud is the safe direction for a spend bound."""
    if "--limit" not in argv:
        return None
    i = argv.index("--limit")
    if i + 1 >= len(argv):
        raise ValueError("--limit needs a number, e.g. --limit 20")
    n = int(argv[i + 1])
    if n < 1:
        raise ValueError(f"--limit must be 1 or more, got {n}")
    return n


def parse_hold(argv: list[str]) -> str:
    """PURE [P131]: the Posted_Status a --hold run stamps on every queue row it
    writes, or "" (no hold, the long-standing default) when the flag is absent.

    A "Skipped: " value is the one Posted_Status that is terminal for posting
    candidacy, never counts toward the cap and never feeds B2, so a held row is
    reviewed and synced like any other but can never reach LinkedIn. It is
    stamped at append time, so the hourly poster never sees the row unheld."""
    if "--hold" not in argv:
        return ""
    return f"{generation.TEST_HOLD_PREFIX} (no post) {date.today().isoformat()}"


def main() -> int:
    live = "--live" in sys.argv
    limit = parse_limit(sys.argv)
    hold = parse_hold(sys.argv)

    # --- Phase 1: dry run, always runs, zero cost ---
    # Mirrors generation.run()'s real funnel exactly (read_eligible ->
    # staleness_filter -> gist_flag exclusion) -- NOT just read_eligible()
    # alone. An earlier version of this script only called read_eligible(),
    # which overstated the row count (showed 64 when only ~21 would survive
    # staleness_filter) -- caught via a real workflow run on 2026-07-19.
    print("=== Phase 1: what a --live run would actually process (read-only, no API calls) ===\n")
    # ONE shared funnel with generation.run() and the cost estimator, so this
    # preview cannot drift from what --live actually processes. catch_fm1=True:
    # the dry run must always produce a report rather than crash. NOTE: catching
    # it here does NOT make --live safe -- run() uses catch_fm1=False and will
    # halt on the identical condition, so Phase 2 refuses on this flag below.
    workable, funnel = generation.eligible_funnel(catch_fm1=True)
    fm1_halted = funnel["fm1_halted"]

    print(f"Stage: ACTION/Comment_Status eligible -> {funnel['candidates']} row(s)\n")
    if fm1_halted:
        print(f"NOTE: staleness_filter() FM-1 halt caught: {funnel['fm1_detail']}")
        print("Reporting the split manually and continuing the read-only dry run.\n")
    print(f"Stage: staleness_filter (Engage_Before not yet passed) -> "
          f"{funnel['candidates'] - funnel['expired_skipped']} row(s) survive, "
          f"{funnel['expired_skipped']} expired/unknown dropped\n")
    if funnel["gist_flagged"]:
        print(f"Stage: gist_flag exclusion -> {funnel['gist_flagged']} row(s) dropped "
              f"(pre-v1.3 gist rows, never commented on)\n")
    if funnel["inflight_skipped"]:
        print(f"Stage: regen guard -> {len(funnel['inflight_skipped'])} row(s) skipped "
              f"(a comment is already in flight for them)\n")

    print_eligible(workable, "would actually reach generation")

    if limit is not None and limit < len(workable):
        print(f"\n--limit {limit}: the TOP {limit} by Total_Score would be "
              f"generated, {len(workable) - limit} held back for a later run "
              "(they stay eligible -- nothing is marked or discarded).")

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

    if hold:
        print(
            f"--hold: every queue row is written with Posted_Status {hold!r}; "
            "the poster will never pick these rows.\n"
        )

    print("--- Stage 3: generation ---")
    gen_summary = generation.run(cfg, limit=limit, hold_note=hold)
    print(
        f"candidates={gen_summary['candidates']} "
        f"expired_skipped={gen_summary['expired_skipped']} "
        f"gist_flagged={gen_summary['gist_flagged']} "
        f"held_back={gen_summary['held_back']} "
        f"generated={gen_summary['generated']} queued={gen_summary['queued']}"
    )
    if gen_summary["dropped"]:
        print(f"dropped after regen: {gen_summary['dropped']}")
    if gen_summary["mirror_exceptions"]:
        print(f"P35 mirror exceptions: {gen_summary['mirror_exceptions']}")
    # generation.run() has always returned these three and this script has
    # always dropped them on the floor. Printing them is the difference between
    # "the batch reads templated" and knowing WHICH layer is collapsing:
    # p36_note is run-level mechanical, family_note is the closer-family
    # distribution plus P60's report-only template flags, and vp_note is the
    # value-proposition spread -- the one that matters when the repetition is
    # in the ARGUMENT rather than the closing move, which is what the 2026-08-02
    # Stage A runs showed (13 of 13 flagged for a shared "did it quietly
    # revert / can anyone still see" frame that no closer rule can catch).
    if gen_summary.get("p36_note"):
        print(f"P36 run-level: {gen_summary['p36_note']}")
    if gen_summary.get("family_note"):
        print(f"closer families: {gen_summary['family_note']}")
    if gen_summary.get("vp_note"):
        print(f"value propositions: {gen_summary['vp_note']}")

    if gen_summary["generated"] == 0:
        print("\nNothing generated -- stopping before verifier/sync.")
        print(claude_api.format_cache_note(claude_api.snapshot_cache_stats()))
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
    # Which backend paid: "N of M via plan" on CLAUDE_BACKEND=plan.
    print(claude_api.format_cache_note(claude_api.snapshot_cache_stats()))

    print(
        "\nDone. Note: daily_post_cap/weekend_post_cap were not touched by "
        "this script -- Stage 6 (posting) stays inert regardless of caps."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
