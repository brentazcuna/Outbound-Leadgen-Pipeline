"""Entrypoints.

  python -m src.main daily    -> Stages 0-5 + 7 (scrape, score, generate,
                                 verify, sync, log). Runs once per day.
  python -m src.main post     -> Stage 6 wake. Runs every 15 min inside the
                                 posting window; posts up to MAX_POSTS_PER_WAKE
                                 comments per wake, bounded to
                                 MAX_POSTS_PER_HOUR posts/hour overall
                                 regardless of wake cadence (see poster.py).
  python -m src.main detect   -> Inbound Stage 4 + 5 wake (wayfinder #170,
                                 #177). Read-only wrt posting: watches
                                 already-posted comments for an author reply
                                 and captures it, AND watches sent connection
                                 requests for acceptance. No ET-window gate,
                                 no cap, no breaker -- see src/detection.py.
  python -m src.main generate-replies -> Inbound Stage 3 + Stage 6 wake
                                 (wayfinder #168, #179). DRAFTS ONLY, run as
                                 two passes in one wake: reply-gen writes
                                 Strategy_Note, Reply_Draft and
                                 Connection_Draft for rows detection captured
                                 a reply on; DM-gen writes DM_Draft for rows
                                 whose connection request was accepted. Never
                                 posts, never calls Unipile, no ET-window
                                 gate, no cap, no breaker -- see
                                 src/inbound_generation.py.
  python -m src.main monitor  -> Account-safety monitor (wayfinder #185).
                                 READ-ONLY: checks every ENABLED account on
                                 the Accounts roster against the live Unipile
                                 account-status endpoint and alerts once when
                                 any is restricted. Never posts, never writes
                                 the sheet, no cap, no breaker, no latch --
                                 see src/account_monitor.py.

Stage order in `daily` deliberately runs QUEUE SYNC twice: once BEFORE
generation (so yesterday's decisions gate today's eligibility, per the v1.7
routing rule) and once AFTER the verifier (so today's decisions land on
Scored Posts in the same cycle)."""
from __future__ import annotations

import os
import sys
from datetime import datetime

from . import account_monitor, apify_client, scrape_backend, auto_connect, auto_reply, claude_api, config as config_mod, core, detection, generation, icp_autoconnect, inbound_generation, poster, pricing, queue_sync, run_log, scoring, sheets, verifier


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
    claude_api.reset_cache_stats()  # prompt-cache hit/miss accounting, same lifecycle
    preflight(cfg)
    # Same-UTC-day double-run guard. daily-cycle is PRIMARY-driven by the
    # Cloudflare dispatcher (dispatcher/) with daily_cycle.yml's GitHub cron kept
    # as backstop; on the ~10% of days both fire, this stops the second cycle
    # BEFORE any Apify scrape (post-id dedup already stops a double-POST, but
    # Apify runs before dedup, so an unguarded second cycle re-bills ~$1-2 for
    # nothing). AFTER preflight so a paused day still exits there unchanged -- a
    # paused cycle raises in preflight and writes no Run_Log row, so it never
    # trips this. ANY today-dated row blocks (a mid-scrape failure still wrote one
    # and already spent on scraping, so re-running would re-scrape). FORCE_DAILY
    # (workflow_dispatch `force`) overrides for a deliberate manual re-scrape.
    if os.environ.get("FORCE_DAILY", "").strip().lower() not in ("true", "1"):
        if run_log.ran_today_utc():
            print("daily cycle already ran today (UTC); skipping. "
                  "FORCE_DAILY=true to override.")
            return
    notes, breakers = [], []
    counts: dict = {}
    status = "OK"
    # Declared out here so the finally block can name the lanes that actually
    # produced this cycle's numbers even when a lane raised mid-scrape.
    lanes_run: list[str] = []
    # Summed ACTUAL Apify vendor USD across every run this cycle (#279,
    # 2026-08-21) -- every ScrapeRun.usage_total_usd from every lane's
    # ScrapeResult.runs, first-pass batches AND retries alike. Declared here,
    # same as lanes_run, so a lane that raises mid-scrape still leaves the
    # partial total available to the finally block's run_log.append call --
    # partial cost data is strictly better than none for a cycle that failed
    # partway through. A run whose usage_total_usd came back None (the vendor
    # did not report it) contributes 0, not a crash -- see the loop below.
    apify_cost_total = 0.0
    # Anthropic per-stage USD (#280, 2026-08-21). Declared here for the same
    # reason as apify_cost_total: a lane or stage that raises mid-cycle must
    # still leave whatever was measured before the raise available to the
    # finally block's run_log.append call. 0.0, not None -- a stage that
    # never ran (or ran and made no calls) genuinely cost $0, and 0.0 is
    # what makes run_log.append's "any stage cost given" gate fire so
    # cost_total gets written rather than left blank.
    cost_scoring = cost_generation = cost_verifier = 0.0

    def _stage_cost(before: dict) -> float:
        """Prices everything the Anthropic client billed BETWEEN `before`
        (a claude_api.snapshot_cache_stats() taken right before the stage
        call) and right now. Bracketing tightly around each of the three
        stage calls -- not around larger spans of daily() -- is what keeps
        a call from one stage off another stage's bill; nothing else in
        daily()'s try block calls claude_api (queue_sync and apify_client do
        not import it), so there is no non-stage call to accidentally
        attribute here."""
        after = claude_api.snapshot_cache_stats()
        return pricing.price_snapshot(claude_api.cache_stats_delta(before, after))

    try:
        # Pre-generation sync (v1.7: automatic first step).
        pre_sync = queue_sync.run()
        if pre_sync["unresolved"]:
            notes.append(f"pre-sync unresolved: {pre_sync['unresolved']}")

        # Stage 1: one Apify run per lane (apify_client.LANES), merged. Lanes are
        # data, so adding lane B or C changes no control flow here.
        records = []
        scrape_time = None
        still_missing_all: list[str] = []
        for label, queries, overrides in apify_client.LANES:
            # scrape_lane_for() dispatches the lane to its scrape path by lane id
            # (#348) and returns a ScrapeResult either way, so this loop stays
            # path-agnostic. A KEYWORD lane runs scrape_lane(), which detects any
            # query that came back with exactly zero rows (the actor's intermittent
            # per-query empty-return bug -- see its docstring) and retries that
            # subset once. A PROFILE lane (e.g. "PW") runs _run_profile_scrape() on
            # the authorUrls axis, which has no per-query empty signal, so its
            # adapted result reports empty missing/still_missing (absences, not
            # zeros). finished_at is already the max across the lane's own calls;
            # see scrape_lane()'s docstring for why an earlier clock never wins.
            # scrape_backend picks the vendor (SCRAPE_BACKEND; unset = Apify, the
            # production path). Both return the same ScrapeResult shape.
            result = scrape_backend.scrape_lane_for(label, queries, overrides=overrides)
            # Sum this lane's actual vendor cost (#279) -- see
            # apify_client.total_usage_usd's docstring for the None handling.
            apify_cost_total += apify_client.total_usage_usd(result.runs)
            # MAX across lanes, not the last one seen. scrape_time is NOT what
            # anchors Engage_Before -- Patch 50 anchors that on POST_DATE
            # (scoring.compute_times) -- but it does set two things that an
            # understated clock corrupts: Age_Hours, which feeds the 504-hour age
            # auto-skip, and Scrape_Date, which FM-1's freshness partition uses to
            # decide which rows are "this cycle's". Taking the earlier of two
            # lanes would make every post look younger than it is and misdate the
            # whole batch.
            scrape_time = (result.finished_at if scrape_time is None
                          else max(scrape_time, result.finished_at))
            # map_record's query_fallback is a single STRING, and this lane
            # runs `queries` (plural, currently 22) as one Apify call -- the
            # actor's response only tells us which lane a post came from, not
            # which of the 22 keywords matched it (query.search is populated
            # by the actor itself, when it is populated at all; this fallback
            # only fires when it is not). Passing all 22 queries joined would
            # look like real per-post attribution and would not be: it is
            # noise dressed up as data. Passing nothing (the "" default)
            # keeps the QUERY cell silently blank, which is worse -- it reads
            # as "no query info exists" rather than "info was lost". The lane
            # id (the part of `label` before ":") plus the query count is
            # honest about exactly what is known: one of these N queries
            # found this post, unknown which. Rejected alternative: the full
            # joined query list -- it does not rescue attribution on its own,
            # it just makes the column noisy; a short marker makes the column
            # honest about the loss instead.
            lane_id = apify_client.lane_id_of(label)
            query_fallback = f"lane:{lane_id} (unattributed, {len(queries)} queries)"
            # PROFILE-lane attribution guard (#354 Defect 2): an authorUrls scrape
            # also returns the target's reshares (attributed to the ORIGINAL author)
            # and org-page posts (company id) -- the wrong author on a person
            # watchlist. is_own_profile_post keeps only the target's own posts, and
            # is a no-op on keyword lanes (no query.targetUrl -> fail-open keep), so
            # this stays a single path with no lane branch.
            own_items = [i for i in result.items if apify_client.is_own_profile_post(i)]
            off_target = len(result.items) - len(own_items)
            records.extend(
                apify_client.map_record(i, query_fallback, lane_id) for i in own_items)
            lanes_run.append(label)
            # Surface off-target drops the same way the empty-query note does, so a
            # profile lane whose supply was mostly org/reshare noise is visible after
            # the fact rather than silently thin.
            if off_target:
                notes.append(
                    f"apify lane '{lane_id}': dropped {off_target} off-target "
                    f"item{'s' if off_target != 1 else ''} "
                    f"(org-page/reshare, not the watchlisted profile)")
            still_missing_all.extend(result.still_missing)
            # Surface the empty-query recovery so a cycle that lost supply is
            # visible after the fact, same channel as every other per-cycle
            # note. Silent when nothing was missing -- the common case.
            #
            # result.missing / result.still_missing are TUPLES on ScrapeResult
            # (frozen-dataclass idiom, see apify_client.ScrapeResult), but the
            # Notes string below is a byte-for-byte-preserved instrument --
            # P85's batching hypothesis was falsified against it and P86's
            # candidate read depends on it staying identical. A tuple
            # interpolates as `('a', 'b')`; the list it replaces interpolated
            # as `['a', 'b']`. list(...) here is not a style choice, it is
            # what keeps the rendered string unchanged.
            if result.missing:
                n = len(result.missing)
                note = (f"apify lane '{lane_id}': {n} quer{'y' if n == 1 else 'ies'} "
                        f"returned 0 on the first call {list(result.missing)}, "
                        f"retried once")
                recovered = sorted(result.retry_counts)
                if recovered:
                    note += f"; recovered {recovered}"
                if result.still_missing:
                    note += f"; still empty after retry: {list(result.still_missing)}"
                notes.append(note)
        if scrape_time is None:
            raise RuntimeError("No scrape completed")

        # Author-field population check. DELIBERATELY DOES NOT HALT, same
        # reasoning as B7 immediately below: a population collapse means the
        # SCORES built from these records will be wrong (a blank
        # AUTHOR_CURRENT_COMPANY degrades scoring the same way it did before
        # this field was fixed), but halting here destroys the batch that is
        # the only evidence of what actually collapsed and why. Report and
        # let scoring/queueing continue; state stays truthful.
        population_problems = apify_client.check_author_population(records)
        if population_problems:
            run_log.alert("Author field population below floor",
                          "\n".join(population_problems))

        # B7 volume anomaly. The ceiling is DERIVED from the lane config
        # (apify_client.b7_ceiling()), so adding queries cannot silently arm the
        # breaker -- see the derivation comment in apify_client.
        #
        # B7 DELIBERATELY DOES NOT SHORT-CIRCUIT. It reads like a missing return;
        # it is load-bearing. breaker_runbook.md B7 triages by reading this run's
        # Scored Posts rows -- "skim ACTION and Auto_Skip_Reason distribution" --
        # and resolves on "if the batch scored normally (skip rates in the usual
        # band), it was a legitimate busy day: clear the latch." Halting before
        # Stage 2 would save one scoring run and destroy the only evidence that
        # can clear the latch. Posting is already halted by the latch itself.
        ceiling = apify_client.b7_ceiling()
        if len(records) > ceiling:
            detail = (f"{len(records)} records scraped (ceiling {ceiling} = "
                      f"{apify_client.theoretical_max_records()} theoretical max "
                      f"x {apify_client.B7_HEADROOM})")
            config_mod.trip_breaker("B7", detail)
            breakers.append("B7")
            # B1 alerts on trip (below); B7 did not, so the only signals for a
            # breaker that halts the NEXT cycle were a Run_Log column and a
            # non-zero exit.
            run_log.alert("B7 tripped", detail + ". Scoring and queueing continued "
                          "(state stays truthful); posting is latched until the "
                          "breaker_tripped cell is cleared.")

        # Scrape volume floor -- the under-delivery counterpart to B7's
        # ceiling. scrape_lane() (apify_client) already retries a query that
        # comes back empty on one call, but that only recovers a query that
        # fails ONCE; it does not catch a query empty on both attempts, nor a
        # lane thin for any other reason. B7 is a ceiling with no floor, so a
        # cycle that loses a large fraction of its supply exits green with no
        # alert -- and with postedLimit=24h the missed posts are never
        # recoverable. ALERT, not a breaker, and report-and-continue like the
        # two checks above: see run_log.check_scrape_volume's docstring for
        # why. self-calibrated off Run_Log history rather than a hardcoded
        # number -- see run_log.SCRAPE_VOLUME_TRIP_FRACTION's comment.
        volume_problems = run_log.check_scrape_volume(len(records), still_missing_all)
        if volume_problems:
            run_log.alert("Scrape volume below floor", "\n".join(volume_problems))

        # Stage 2.
        _snap = claude_api.snapshot_cache_stats()
        score_summary = scoring.run(records, scrape_time, cfg)
        cost_scoring = _stage_cost(_snap)
        counts.update(score_summary)
        counts.pop("rows", None)
        sbf = counts.pop("score_batches_failed", "")
        if sbf:
            # A minority of scoring batches failed and their records deferred
            # to tomorrow's scrape -- noted, not fatal (majority = FM-2 raise).
            notes.append(f"scoring batches failed: {sbf}")
        # Patch 58: F4 tier distribution, report-only, so the F4 re-anchor's
        # live shift is watchable per cycle for the one-week watch it lands with.
        f4_dist = counts.pop("f4_dist", "")
        if f4_dist:
            notes.append(f"F4: {f4_dist}")
        # Fix A / #322: V2 geography enforcement telemetry, report-only. Present
        # only when the code geo gate dropped or blank-flagged at least one V2
        # row, so a V1-only cycle adds nothing.
        geo_scope = counts.pop("geo_scope", "")
        if geo_scope:
            notes.append(geo_scope)

        # Stage 3.
        #
        # The gate is an operator pause, not a breaker: it does not latch, does
        # not alert, and does not stop the cycle. Scrape and scoring still run,
        # so the pool stays current and the day's Run_Log numbers stay
        # comparable -- which is the whole point of gating HERE rather than
        # setting pipeline_enabled FALSE, and the reason it is a separate key
        # from the master switch.
        #
        # Two side effects of skipping the whole stage, both accepted and both
        # self-correcting on the next ungated cycle:
        #   - the freshness-expiry sweep (generation.mark_expired) does not run,
        #     so rows that should go terminal today stay eligible one extra day.
        #     Candidate selection re-evaluates expiry every cycle, so tomorrow
        #     marks them; nothing is lost, the transition is only deferred.
        #   - FM-1 (batch-staleness halt) cannot fire, because it is measured
        #     during candidate selection. FM-1 protects generation quality, and
        #     nothing is being generated, so there is no quality to protect.
        #
        # counts["generated"] is still written, as 0. Leaving the key out would
        # make a gated cycle indistinguishable from an older Run_Log schema; 0
        # with the note below says "we chose not to", which is what a reader a
        # week from now needs to know.
        if not cfg.generation_enabled:
            counts["generated"] = 0
            # Regen_Dropped (#319): 0, not blank -- nothing was generated, so
            # nothing could be dropped, and "reported zero" is the honest value
            # for a gated cycle (matches counts["generated"] = 0 just above).
            counts["dropped"] = 0
            notes.append("Stage 3 SKIPPED: generation_enabled=FALSE (operator pause, "
                         "not a breaker). Scrape and scoring ran normally.")
        else:
            _snap = claude_api.snapshot_cache_stats()
            # [B, #319] Pace generation to what the batch's diversity actually
            # SURVIVES, not the full daily cap. [#433] first paced to the cap
            # (limit=cfg.daily_post_cap) on the reasoning that the cap is "what one
            # ET day can put out." Run_Log disproved that: survivors are
            # closer-DIVERSITY-bound (the P57 ceiling, ~11-20/day through Sep 2026)
            # far below the cap (45), so feeding the full cap generates ~25-34 rows
            # that CANNOT survive -- each is generated, fails P57, and is dropped,
            # paying its whole regen budget for nothing, and its Scored Posts row
            # stays Not_Queued so the next cycle re-reads and re-pays it. That is
            # the wasted spend behind the 2026-09 B4 ratchet (~90% of drops P57).
            #
            # recommended_limit reads the recent survivor median from Run_Log and
            # feeds ~30% more than that (see generation.GEN_LIMIT_MARGIN/_FLOOR).
            # This changes NO posting throughput -- survivors are diversity-bound
            # below the limit, so the same ~11-20 post either way -- it only
            # converts the doomed-but-paid surplus into never-attempted held_back
            # rows that carry forward at $0 (the same carry-forward the cap already
            # relied on). It SELF-SCALES: as A1 (#319) or better scraping raises
            # the survival rate, the median rises and the limit loosens back toward
            # the cap, so a future 50-100/day supply is not throttled. Cold start /
            # Sheets error -> the full cap (pre-B behaviour). The P57/P73/P59 cap
            # CONSTANTS are still untouched -- loosening those is a Derek voice call
            # (see #319).
            gen_limit = generation.recommended_limit(cfg)
            gen_summary = generation.run(cfg, limit=gen_limit)
            if gen_limit < cfg.daily_post_cap:
                notes.append(f"generation paced to {gen_limit} "
                             f"(recent-survivor median; cap {cfg.daily_post_cap})")
            cost_generation = _stage_cost(_snap)
            counts["generated"] = gen_summary["generated"]
            # Regen_Dropped (#319): the per-cycle regeneration-drop count, into
            # its own Run_Log column so Dashboard v2 reads it directly instead of
            # parsing the truncated notes cell (the "dropped after regen" note
            # below still carries the row detail).
            counts["dropped"] = len(gen_summary["dropped"])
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
            if gen_summary.get("b4_tripped"):
                # [#433] B4 regeneration exhaustion (>50% of the batch dropped) is
                # now a NON-LATCHING ALERT, not a halt -- the same disposition as
                # the scrape-volume floor and the sheets near-miss below, and the
                # precedent generation.run()'s own comment cites. Deliberately NOT
                # appended to `breakers`: that list drives the end-of-cycle
                # SystemExit and its "posting stays halted until breaker_tripped is
                # cleared" message, and NEITHER is true here -- B4 never latched
                # the Config cell, and the whole point of #433 is that a
                # supply/diversity signal must not take posting down. The
                # survivors are queued and Stage 4/5 below still verify + sync them
                # so they post; the signal rides the Run_Log note + a GitHub alert
                # issue. Raising (or latching) here is exactly what stranded 49
                # clean survivors and halted posting on ET 2026-09-09..10.
                notes.append(gen_summary["b4_detail"])
                run_log.alert("B4 regeneration exhaustion", gen_summary["b4_detail"])

        # Stage 4.
        #
        # The gate lives inside verifier.run() itself, not here, because it
        # must cover BOTH callers of that function -- this call and
        # run_stage3_5.py's live phase -- and a check placed only in main.py
        # would leave the standalone script verifying a live queue during a
        # pause. kill_rate 0.0 from a paused verifier is indistinguishable
        # from a healthy batch it approved in full, so the pause has to say
        # so explicitly here rather than trusting the number to read as absence.
        _snap = claude_api.snapshot_cache_stats()
        ver_summary = verifier.run(cfg)
        cost_verifier = _stage_cost(_snap)
        counts["verifier_approved"] = ver_summary["approved"]
        counts["verifier_rejected"] = ver_summary["rejected"]
        counts["kill_rate"] = ver_summary["kill_rate"]
        if not cfg.verifier_enabled:
            notes.append(
                "Stage 4 SKIPPED: verifier_enabled=FALSE (operator pause for manual "
                "review, not a breaker). Comments were generated and queued; every "
                "row awaits a hand-written Reviewer_Decision."
            )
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
        # queue_sync already computed "decided" with nothing reading it; the
        # same silence applied to "undecided", so nothing anywhere signaled a
        # growing backlog of rows awaiting a decision. Reported only when
        # non-zero -- a paused verifier or a reviewer falling behind both show
        # up here the cycle it starts, not discovered later by someone
        # scrolling the sheet.
        if sync_summary.get("undecided"):
            notes.append(f"queue undecided: {sync_summary['undecided']}")

        # Auto ICP non-replier connect lane (Derek 2026-09-30): drafts AND stamps
        # ready a connection note for rank-1/2 non-repliers on Derek/Adam rows
        # after auto_connect_nonreplier_days. Last, and fully fail-soft: an
        # outbound-prep lane must never fail or delay the posting cycle, so any
        # top-level error alerts (non-latching) and the cycle carries on.
        _snap = claude_api.snapshot_cache_stats()
        try:
            icp_summary = icp_autoconnect.run(cfg)
            icp_note = icp_autoconnect.summary_note(icp_summary, _stage_cost(_snap))
            if icp_note:
                notes.append(icp_note)
        except Exception as exc:  # noqa: BLE001 - fail-soft by design, see above
            notes.append(f"icp auto-connect FAILED: {type(exc).__name__}: {exc}")
            run_log.alert("ICP auto-connect lane FAILED", f"{type(exc).__name__}: {exc}")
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
        # Prompt-cache behavior. Unlike the two retry notes above -- where
        # silence means green -- this one is UNCONDITIONAL whenever a call was
        # made, because here the number IS the deliverable: a missing cache
        # note would be indistinguishable from a broken accumulator. It stays
        # silent only when no API call happened at all (offline suites).
        cache_note = claude_api.format_cache_note(claude_api.snapshot_cache_stats())
        if cache_note:
            notes.append(cache_note)
        if rstats["max_single_call"] >= sheets.MAX_RETRIES - 1:
            run_log.alert(
                "Sheets near-miss: a single write nearly exhausted its retry budget",
                f"max {rstats['max_single_call']}/{sheets.MAX_RETRIES} retries on one "
                f"call; batching (#3) is now load-bearing. by_status={rstats['by_status']}",
            )
        # cost_per_post (#281): a trailing-7-ET-day JOIN, NOT an in-row
        # division -- the daily row's `posted` cell is blank because posts land
        # in the queue's Posted_At (written by separate poster wakes), not here.
        # Numerator = this cycle's own cost_total (the daily row is not appended
        # yet, so it is added by hand) + prior Run_Log cost_totals in the
        # window; denominator = queue rows posted in the SAME window. Wrapped
        # end to end: a headline monitoring number must NEVER cost the cycle its
        # Run_Log row, so any Sheets read or parse failure degrades to a blank
        # cell (None), exactly what a zero denominator or cold start also write.
        cost_per_post = None
        # #282: the partial-window marker is PINNED (see compose_notes below),
        # not appended to `notes` -- notes routinely overflows the 2000-char cap
        # (Apify/F4/P59 diagnostics), and a trailing append() was silently
        # truncated away, losing exactly the "this rate is still a partial
        # window" signal on the days it matters most.
        cost_note = ""
        try:
            today_et = datetime.now(core.ET).date().isoformat()
            today_total = (apify_cost_total + cost_scoring
                           + cost_generation + cost_verifier)
            cost_rows = run_log.recent_cost_totals() + [(today_et, today_total)]
            queue_rows = core.rows_to_dicts(
                sheets.get_values(core.QUEUE.all()), core.QUEUE_COLUMNS)
            cost_per_post, days_with_cost = run_log.cost_per_post_rate(
                cost_rows, run_log.posted_days(queue_rows), today_et)
            if cost_per_post is not None and days_with_cost < run_log.COST_PER_POST_WINDOW_DAYS:
                cost_note = f"cost_per_post partial ({days_with_cost}-day window)"
        except Exception:  # noqa: BLE001 -- monitoring metric, never fail the cycle log
            cost_per_post = None
        run_log.append(
            run_date=datetime.now().date().isoformat(),
            cycle_status=status,
            # Derived from the lanes that actually ran. A literal here ("Tier 1 +
            # Tier 2" until 2026-07-27) keeps asserting itself long after the
            # lanes change, and Run_Log is the record of what produced the counts.
            lanes="; ".join(lanes_run) or "none",
            counts=counts,
            breakers="; ".join(breakers) or "none",
            verifier_version=cfg.verifier_version,
            offenders="",  # P43 offender words: populated by verifier notes review, Phase B item
            notes=run_log.compose_notes(notes, cost_note),
            apify_cost=apify_cost_total,
            scoring_cost=cost_scoring,
            generation_cost=cost_generation,
            verifier_cost=cost_verifier,
            cost_per_post=cost_per_post,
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
    # poster.run's own `except Exception` turns per-post failures into sheet
    # state, so this used to be unreachable in practice. It is not any more:
    # the header check runs OUTSIDE that try (deliberately -- catching a drift
    # inside it would write "Failed: ..." by position into the very tab whose
    # header is suspect, and feed B2), so a mismatch now propagates out of
    # run(). Without this, the only symptom is a red workflow, and poster.yml
    # wakes 56x/day (4/hour at minutes 7,22,37,52 across the scheduled cron
    # span) -- GitHub notifies
    # on the first failure and then goes quiet. summary["failures"] cannot
    # cover this: an exception never sets it.
    try:
        summary = poster.run(cfg)
    except Exception as exc:  # noqa: BLE001 - alert, then fail the run loudly
        run_log.alert("Post attempt ABORTED", f"{type(exc).__name__}: {exc}")
        raise
    print(summary)
    if summary.get("failures"):
        run_log.alert("Post attempt failed", str(summary))


def detect() -> None:
    """Inbound Stage 4 + 5 wake (wayfinder #170, #177): runs BOTH
    reply-detection AND the connection-acceptance-watch, read-only wrt
    posting. Wrapped the same shape as post() -- detection.run() and
    detection.run_acceptance_watch() each already alert and fail-soft their
    OWN per-row errors (never raising for a single bad Unipile call), so the
    only exception that can reach here is a top-level one from either pass:
    schema drift (verify_schemas) or a Sheets outage on their bulk reads.
    That case alerts (a distinct subject from either pass's own per-row
    alert, so nothing dedupes into one misleading issue) and re-raises,
    exactly like post()'s own abort path -- a top-level failure should be
    loud, not swallowed into an empty summary. Both passes run inside the
    SAME try so one wake covers both; a top-level failure in either aborts
    the wake (the second pass then simply does not run this wake, same as
    any other top-level abort here)."""
    cfg = config_mod.load()
    try:
        summary = detection.run(cfg)
        accept_summary = detection.run_acceptance_watch(cfg)
    except Exception as exc:  # noqa: BLE001 - alert, then fail the run loudly
        run_log.alert("Reply detection ABORTED", f"{type(exc).__name__}: {exc}")
        raise
    print(summary)
    print(accept_summary)


def generate_replies() -> None:
    """Inbound Stage 3 + Stage 6 wake (wayfinder #168, #179): DRAFTS ONLY,
    wrt posting. Runs BOTH reply-generation AND DM-generation in one wake,
    the same fold-in shape detect() uses for detection.run() +
    detection.run_acceptance_watch(): inbound_generation.run() and
    inbound_generation.run_dm() each already alert and fail-soft their OWN
    per-row errors (a bad completion or malformed JSON on one row never
    aborts either batch), so the only exception that can reach here is a
    top-level one: schema drift (verify_schemas), a Sheets outage on the
    bulk reads, or a missing ANTHROPIC_API_KEY. That case alerts (a distinct
    subject, so it never dedupes into either pass's own per-row alert) and
    re-raises -- a top-level failure should be loud, not swallowed into
    "0 eligible, 0 generated". Both passes run inside the SAME try so one
    wake covers both; a top-level failure in either aborts the wake (the
    second pass then simply does not run this wake, same as detect())."""
    cfg = config_mod.load()
    try:
        summary = inbound_generation.run(cfg)
        dm_summary = inbound_generation.run_dm(cfg)
    except Exception as exc:  # noqa: BLE001 - alert, then fail the run loudly
        run_log.alert("Reply generation ABORTED", f"{type(exc).__name__}: {exc}")
        raise
    print(summary)
    print(dm_summary)


def monitor() -> None:
    """Account-safety monitor (wayfinder #185): READ-ONLY, no cap, no
    breaker, no latch. account_monitor.run() already fails soft per account
    (one bad fetch never costs the sweep the other accounts) and alerts on
    its own alarms, so the only exception that can reach here is a top-level
    one -- the roster read itself (a real Sheets outage or schema drift
    inside posting_account.load_roster). That case alerts (a distinct
    subject from account_monitor.run()'s own per-sweep alert, so it never
    dedupes into a misleading issue) and re-raises, exactly like detect()'s
    and generate_replies()'s own abort paths -- a top-level failure should be
    loud, not swallowed into an empty summary."""
    try:
        summary = account_monitor.run()
    except Exception as exc:  # noqa: BLE001 - alert, then fail the run loudly
        run_log.alert("Account health monitor ABORTED", f"{type(exc).__name__}: {exc}")
        raise
    print(summary)


def auto_connect_run() -> None:
    """Auto-connector wake (T3 step 3): DRY-RUN selection of connection invites
    it WOULD send (top-5-by-ICP/account/ET-day from plan-verified `ready` rows),
    logged, sending and writing NOTHING. Live send is T3 step 4 (behind the
    autosend_connect Config gate). Same top-level shape as detect(): the dry-run
    does no per-row alerting of its own, so a top-level failure (schema drift via
    load_engagement_schema, or a Sheets outage on the bulk read) propagates loud
    rather than being swallowed."""
    cfg = config_mod.load()
    try:
        summary = auto_connect.run(cfg, dry_run=True)
    except Exception as exc:  # noqa: BLE001 - alert, then fail the run loudly
        run_log.alert("Auto-connect (dry-run) ABORTED", f"{type(exc).__name__}: {exc}")
        raise
    print(summary)


def auto_connect_live() -> None:
    """Auto-connector LIVE wake (T3 step 4): SENDS the selected connection
    requests -- but only through auto_connect.run's two fail-closed gates (the
    autosend_connect Config flag AND the ALLOWED_LIVE_ACCOUNTS allowlist). Both
    default OFF, so this is a no-op until deliberately enabled. `daily_cap` comes
    from AUTOSEND_CAP -- the GLOBAL DEFAULT (3) for accounts with no per-account
    override; per-account invite ceilings live on the Accounts tab's
    Connect_Daily_Cap (Brent 9, Derek 3, Adam 5) and are resolved inside run().
    Fail-soft per send inside run(); a top-level failure (schema drift / Sheets
    outage) alerts and re-raises loud, same as detect()."""
    cfg = config_mod.load()
    try:
        cap = int(os.environ.get("AUTOSEND_CAP", "3") or "3")
    except ValueError:
        cap = 3
    try:
        summary = auto_connect.run(cfg, dry_run=False, daily_cap=cap)
    except Exception as exc:  # noqa: BLE001 - alert, then fail the run loudly
        run_log.alert("Auto-connect (live) ABORTED", f"{type(exc).__name__}: {exc}")
        raise
    print(summary)


def auto_reply_run() -> None:
    """Auto-reply DRY-RUN wake (T2): logs the threaded replies it WOULD post
    (plan-verified Reply_Status="ready" rows), sending/writing nothing. Same
    top-level shape as auto_connect_run."""
    cfg = config_mod.load()
    try:
        summary = auto_reply.run(cfg, dry_run=True)
    except Exception as exc:  # noqa: BLE001 - alert, then fail the run loudly
        run_log.alert("Auto-reply (dry-run) ABORTED", f"{type(exc).__name__}: {exc}")
        raise
    print(summary)


def auto_reply_live() -> None:
    """Auto-reply LIVE wake (T2): POSTS the ready replies, gated by
    auto_reply.run's two fail-closed checks (autosend_reply Config flag +
    ALLOWED_LIVE_ACCOUNTS) and the reply spacing. daily_cap from AUTOSEND_REPLY_CAP
    (default 20). No-op until the flag is set. Fail-soft per send inside run()."""
    cfg = config_mod.load()
    try:
        cap = int(os.environ.get("AUTOSEND_REPLY_CAP", "20") or "20")
    except ValueError:
        cap = 20
    try:
        summary = auto_reply.run(cfg, dry_run=False, daily_cap=cap)
    except Exception as exc:  # noqa: BLE001 - alert, then fail the run loudly
        run_log.alert("Auto-reply (live) ABORTED", f"{type(exc).__name__}: {exc}")
        raise
    print(summary)


def _campaign(module_name: str, *, live: bool) -> None:
    """Accreditation campaign wake (src/campaign_*.py). Dry-run logs only;
    live sends only when Config campaign_accred_live is TRUE (detect sends
    nothing either way). Fail-soft per contact inside run(); a top-level
    failure alerts and fails the run loudly."""
    import importlib
    module = importlib.import_module(f"src.{module_name}")
    cfg = config_mod.load()
    try:
        module.run(cfg, dry_run=not live)
    except Exception as exc:  # noqa: BLE001 - alert, then fail the run loudly
        run_log.alert(f"{module_name} ({'live' if live else 'dry-run'}) ABORTED", f"{type(exc).__name__}: {exc}")
        raise


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "daily"
    {"daily": daily, "post": post, "detect": detect,
     "generate-replies": generate_replies, "monitor": monitor,
     "auto-connect": auto_connect_run, "auto-connect-live": auto_connect_live,
     "auto-reply": auto_reply_run, "auto-reply-live": auto_reply_live,
     "campaign-connect": lambda: _campaign("campaign_connect", live=False),
     "campaign-connect-live": lambda: _campaign("campaign_connect", live=True),
     "campaign-detect": lambda: _campaign("campaign_detect", live=False),
     "campaign-detect-live": lambda: _campaign("campaign_detect", live=True),
     "campaign-followup": lambda: _campaign("campaign_followup", live=False),
     "campaign-followup-live": lambda: _campaign("campaign_followup", live=True)}[mode]()
