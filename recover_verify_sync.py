"""One-off recovery: run Stage 4 (verifier) -> Stage 5 (sync) ONLY, against
comments that are ALREADY in the Comment_Review_Queue, WITHOUT re-running
Stage 3 (generation).

Why this exists, and why it is NOT run_stage3_5.py:
  run_stage3_5.py always calls generation.run() first. When generation is
  tripping B4 (regeneration exhaustion, >50% of a batch dropped -- see
  src/generation.py's B4 raise), every path that starts with generation
  re-trips B4 and aborts before Stage 4/5 -- which is exactly the failure that
  stranded the survivors this script recovers. Worse, re-running generation
  would bill for and queue a NEW batch. This script skips generation entirely:
  it verifies and syncs whatever is already pending, so the poster can drain
  the existing survivors with no regeneration and no duplicates.

Concretely (the incident that motivated it, 2026-09-11): daily_cycle FAILED on
ET 09-09 and 09-10 because generation.run() raised B4 at main.py:335, so Stage
4 (verifier, which stamps Reviewer_Decision="Approve") and Stage 5 (queue_sync)
never ran. ~49 already-generated queue rows sat with a blank Reviewer_Decision,
so poster.run() reported "no approved unposted rows" and posting halted. This
script stamps those rows and syncs them; nothing is generated.

verifier.run() and queue_sync.run() both re-derive their own work from the
sheet (verifier.read_pending() = every queue row with a blank
Reviewer_Decision; queue_sync = every decided-but-unsynced row), so this script
passes no IDs in -- whatever is pending at run time is what gets processed.

SAFETY DESIGN -- two-phase, dry run is the default (mirrors run_stage3_5.py):

  Phase 1 (default, no flags): prints the pending rows verifier.run() WOULD
    process (verifier.read_pending()). Makes ZERO Anthropic calls and ZERO
    sheet writes -- one sheet READ only. Lets you eyeball the batch first.

  Phase 2 (--live flag only): runs verifier.run(cfg) -> queue_sync.run() for
    real. This spends money (verifier is a live billed model call) and writes
    to the production sheet (Reviewer_Decision/Reviewer_Notes/Reviewed_By/
    Reviewed_At on the queue, Comment_Status on Scored Posts).

  --live refuses if breaker_tripped is set (mirrors main.py's preflight and
  run_stage3_5.py: a manual verify+sync must not run on top of unresolved
  latched state), and refuses if verifier_enabled is FALSE (the run would be a
  silent no-op -- fail loud instead).

This script does NOT touch daily_post_cap/weekend_post_cap or post anything
itself; Stage 6 (posting) stays with poster.yml, which will pick up the
newly-Approved rows on its own schedule, cap and spacing unchanged.

Run:
  python3 recover_verify_sync.py          -> Phase 1 only (dry run, free, no writes)
  python3 recover_verify_sync.py --live    -> Phase 1, then Phase 2 (live; costs
                                              money and writes to the sheet)

Requires GOOGLE_SERVICE_ACCOUNT_JSON always (Phase 1 already reads the sheet).
Requires ANTHROPIC_API_KEY only for --live.
"""
from __future__ import annotations

import sys

sys.path.insert(0, ".")
from src import config as config_mod
from src import queue_sync, verifier


def print_pending(rows: list[dict]) -> None:
    if not rows:
        print("No pending rows (nothing has a blank Reviewer_Decision).")
        return
    print(f"{'Queue_ID':10} {'Date_Added':12} {'ACTION':16} Author")
    for r in rows:
        print(
            f"{str(r.get('Queue_ID','')):10} {str(r.get('Date_Added','')):12} "
            f"{str(r.get('ACTION','')):16} {str(r.get('Author_Name',''))[:40]}"
        )
    print(f"\n{len(rows)} pending row(s) would be verified.")


def main() -> int:
    live = "--live" in sys.argv

    # --- Phase 1: dry run, always runs, zero cost, one sheet read ---
    print("=== Phase 1: what a --live run would verify (read-only, no API calls) ===\n")
    pending = verifier.read_pending()
    print_pending(pending)

    if not pending:
        return 0

    if not live:
        print(
            "\nDry run only -- no verifier or sync calls made. Re-run with "
            "--live to verify the rows above and sync them (this spends money "
            "and writes to the sheet)."
        )
        return 0

    # --- Phase 2: live, only with explicit --live flag ---
    cfg = config_mod.load()

    # Breaker latch gate: mirror main.py's preflight() and run_stage3_5.py.
    if cfg.breaker_tripped:
        print(f"\nRefusing --live: breaker latch set: {cfg.breaker_tripped}")
        print("Resolve the breaker and clear the latch (Config tab) before running live.")
        return 1

    # A paused verifier reads nothing and stamps nothing, so --live would be a
    # silent no-op that looks like success. Fail loud instead.
    if not cfg.verifier_enabled:
        print("\nRefusing --live: verifier_enabled is FALSE -- verifier.run() would "
              "be a no-op and stamp nothing. Enable it (Config tab) first.")
        return 1

    print("\n=== Phase 2: LIVE -- verifier -> sync (no generation) ===")
    print("(--live passed; proceeding with real API calls and sheet writes)\n")

    print("--- Stage 4: verifier ---")
    ver_summary = verifier.run(cfg)
    print(
        f"pending={ver_summary.get('pending', 'n/a')} "
        f"approved={ver_summary['approved']} rejected={ver_summary['rejected']} "
        f"flagged={ver_summary.get('flagged', 0)} "
        f"flag_rate={ver_summary.get('flag_rate', 0.0):.2f}"
    )
    if ver_summary.get("reject_detail"):
        print("advisory flags:", "; ".join(ver_summary["reject_detail"]))

    print("\n--- Stage 5: sync ---")
    sync_summary = queue_sync.run()
    print(
        f"scored_updated={sync_summary['scored_updated']} "
        f"unresolved={sync_summary['unresolved']} "
        f"consistency_flags={sync_summary['consistency_flags']}"
    )

    print(
        "\nDone. Posting is untouched by this script -- poster.yml will pick up "
        "the newly-Approved rows on its own schedule (cap and spacing unchanged)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
