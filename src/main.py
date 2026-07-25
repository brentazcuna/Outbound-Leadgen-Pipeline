"""Entrypoints.

  python -m src.main daily    -> Stages 0-5 + 7 (scrape, score, generate,
                                 verify, sync, log). Runs once per day.
  python -m src.main post     -> Stage 6 wake. Runs every 30 min inside the
                                 posting window; posts at most one comment.

Stage order in `daily` deliberately runs QUEUE SYNC twice: once BEFORE
generation (so yesterday's decisions gate today's eligibility, per the v1.7
routing rule) and once AFTER the verifier (so today's decisions land on
Scored Posts in the same cycle)."""
from __future__ import annotations

import sys
from datetime import timezone, datetime

from . import apify_client, config as config_mod, generation, poster, queue_sync, run_log, scoring, sheets, verifier


def preflight(cfg) -> None:
    if not cfg.pipeline_enabled:
        raise SystemExit("pipeline_enabled FALSE: nothing runs. (Not an error.)")
    if cfg.breaker_tripped:
        run_log.alert("Cycle blocked by breaker latch", cfg.breaker_tripped)
        raise SystemExit(f"Breaker latch set: {cfg.breaker_tripped}")


def daily() -> None:
    cfg = config_mod.load()
    sheets.reset_retry_stats()  # count Sheets backoff pressure for THIS cycle only
    apify_client.reset_retry_stats()  # same lifecycle for Apify retry pressure
    preflight(cfg)
    notes, breakers = [], []
    counts: dict = {}
    status = "OK"
    try:
        # Pre-generation sync (v1.7: automatic first step).
        pre_sync = queue_sync.run()
        if pre_sync["unresolved"]:
            notes.append(f"pre-sync unresolved: {pre_sync['unresolved']}")

        # Stage 1: scrape Tier 1 + Tier 2 as separate runs, merged.
        records = []
        scrape_time = None
        for queries in (apify_client.TIER1_QUERIES, apify_client.TIER2_QUERIES):
            run = apify_client.run_scrape(queries)
            finished = run.get("finishedAt", "")
            scrape_time = datetime.fromisoformat(finished.replace("Z", "+00:00"))
            items = apify_client.fetch_items(run["defaultDatasetId"])
            records.extend(apify_client.map_record(i) for i in items)
        if scrape_time is None:
            raise RuntimeError("No scrape completed")
        if scrape_time.tzinfo is None:
            scrape_time = scrape_time.replace(tzinfo=timezone.utc)

        # B7 volume anomaly: crude trailing check via Run_Log is Phase B work;
        # v1 guard is an absolute ceiling.
        if len(records) > 400:
            config_mod.trip_breaker("B7", f"{len(records)} records scraped (ceiling 400)")
            breakers.append("B7")

        # Stage 2.
        score_summary = scoring.run(records, scrape_time, cfg)
        counts.update(score_summary)
        counts.pop("rows", None)
        sbf = counts.pop("score_batches_failed", "")
        if sbf:
            # A minority of scoring batches failed and their records deferred
            # to tomorrow's scrape -- noted, not fatal (majority = FM-2 raise).
            notes.append(f"scoring batches failed: {sbf}")

        # Stage 3.
        gen_summary = generation.run(cfg)
        counts["generated"] = gen_summary["generated"]
        if gen_summary.get("expired_marked"):
            # Routine bookkeeping (#2B), noted for the audit trail: these rows
            # went terminal and will not appear in future candidate counts.
            notes.append(f"expired marked terminal: {gen_summary['expired_marked']}")
        if gen_summary["dropped"]:
            notes.append(f"dropped after regen: {gen_summary['dropped']}")
        if gen_summary["gist_flagged"]:
            notes.append(f"gist-flagged rows skipped: {gen_summary['gist_flagged']}")
        if gen_summary["inflight_skipped"]:
            # Not routine noise: a guard skip is evidence a previous write_queue
            # append landed without its Comment_Status write-back.
            notes.append(f"regen guard skipped: {gen_summary['inflight_skipped']}")
        if gen_summary.get("mirror_exceptions"):
            notes.append(f"P35 mirror exceptions: {gen_summary['mirror_exceptions']}")
        if gen_summary.get("family_note"):
            # P59: the closer-family histogram plus the REPORTED statement and
            # expertise-ask shares. Reported every cycle, never gated -- a share
            # is a property of the batch, not a fault in any one comment, and
            # the bands are unsatisfiable at small batch sizes. This note is how
            # a drift back toward monoculture becomes visible the cycle it
            # starts, instead of two B4 halts later.
            notes.append(f"P59 closers: {gen_summary['family_note']}")
        if gen_summary.get("p36_note"):
            # Reported, never enforced [P36 decision 2026-07-22]: clustering
            # evidence for the P55 trial review, visible the cycle it happens.
            notes.append(f"P36 length clustering: {gen_summary['p36_note']}")

        # Stage 4.
        ver_summary = verifier.run(cfg)
        counts["verifier_approved"] = ver_summary["approved"]
        counts["verifier_rejected"] = ver_summary["rejected"]
        counts["kill_rate"] = ver_summary["kill_rate"]
        if ver_summary.get("b1_tripped"):
            breakers.append("B1")
            run_log.alert("B1 tripped", "\n".join(ver_summary.get("reject_detail", [])))
        if ver_summary.get("reject_detail"):
            notes.append("; ".join(ver_summary["reject_detail"]))

        # Stage 5: post-verifier sync.
        sync_summary = queue_sync.run()
        counts["synced"] = sync_summary["scored_updated"]
        if sync_summary["unresolved"]:
            notes.append(f"unresolved syncs: {sync_summary['unresolved']}")
            run_log.alert("Unresolved queue syncs", str(sync_summary["unresolved"]))
        if sync_summary["consistency_flags"]:
            notes.append(f"consistency: {sync_summary['consistency_flags']}")
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        status = "FAILED"
        notes.append(str(exc))
        run_log.alert("Daily cycle FAILED", str(exc))
        raise
    finally:
        cfg2 = config_mod.load()
        if cfg2.breaker_tripped and cfg2.breaker_tripped not in breakers:
            breakers.append(cfg2.breaker_tripped)
        # Sheets retry pressure (free path; no credit bearing). Silent on a clean
        # run. A near-miss -- a single write nearly exhausting its retry budget --
        # alerts (non-latching): it means batching (#3) is now load-bearing, and
        # unlike a total-count threshold it needs no baseline to be meaningful.
        rstats = sheets.snapshot_retry_stats()
        if rstats["retries"]:
            notes.append(
                f"sheets retries: {rstats['retries']} "
                f"({rstats['backoff_s']:.0f}s backoff; {rstats['by_status']})"
            )
        astats = apify_client.snapshot_retry_stats()
        if astats["retries"]:
            # Same observability contract as the sheets note: silent on a clean
            # run, a count when transient Apify pressure was absorbed.
            notes.append(
                f"apify retries: {astats['retries']} "
                f"({astats['backoff_s']:.0f}s backoff; {astats['by_status']})"
            )
        if rstats["max_single_call"] >= sheets.MAX_RETRIES - 1:
            run_log.alert(
                "Sheets near-miss: a single write nearly exhausted its retry budget",
                f"max {rstats['max_single_call']}/{sheets.MAX_RETRIES} retries on one "
                f"call; batching (#3) is now load-bearing. by_status={rstats['by_status']}",
            )
        run_log.append(
            run_date=datetime.now().date().isoformat(),
            cycle_status=status,
            lanes="Tier 1 + Tier 2",
            counts=counts,
            breakers="; ".join(breakers) or "none",
            verifier_version=cfg.verifier_version,
            offenders="",  # P43 offender words: populated by verifier notes review, Phase B item
            notes=" | ".join(notes)[:2000],
        )

    # Notification lever (runs only on a non-crashing cycle; a crash already
    # re-raised above and exits non-zero). A breaker that latches WITHOUT
    # crashing -- B1 kill-rate, B7 volume -- otherwise returns exit 0 and is
    # invisible: GitHub only notifies on a failed run, and alert() is SMTP-only.
    # So convert "breaker latched" into a failed run AFTER the Run_Log is
    # written, and emit a GitHub error annotation. Exit code != Cycle_Status by
    # design: the cycle DID its bookkeeping (logged OK); the non-zero exit means
    # "needs attention", and the Run_Log's Breakers column says which.
    if breakers:
        joined = "; ".join(breakers)
        print(f"::error title=Breaker tripped::Daily cycle latched a breaker: {joined}. "
              "Bookkeeping completed and the Run_Log was written; posting stays halted "
              "until the breaker_tripped cell is cleared.")
        raise SystemExit(f"Breaker(s) tripped this cycle: {joined}")


def post() -> None:
    cfg = config_mod.load()
    summary = poster.run(cfg)
    print(summary)
    if summary.get("failures"):
        run_log.alert("Post attempt failed", str(summary))


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "daily"
    {"daily": daily, "post": post}[mode]()
