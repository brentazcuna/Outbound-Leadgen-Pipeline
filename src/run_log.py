"""Stage 7: Run_Log append + alerting. Silence means green: an alert fires
only on breaker trips, post failures, unresolved syncs, preflight failures.

Alerting opens a GitHub Issue rather than sending SMTP [2026-08-04]. The SMTP
path was never configured in the ~3 weeks this pipeline ran live, so every
alert it ever raised went to an Actions log nobody reads while the run exited
0 with a green check. Issues need no credential (`GITHUB_TOKEN` is already in
every workflow), GitHub emails watchers on creation, and a missed alert stays
visible as an open issue instead of scrolling away. It also removes a real
hazard: SMTP auth failures raised from inside `except:` blocks, so a
misconfigured mail server would have replaced the failure being reported with
an SMTPAuthenticationError."""
from __future__ import annotations

import os
import statistics
from datetime import date, timedelta

import requests

from . import ledger, sheets
from .core import (RUN_LOG_TAB, RUBRIC_VERSION, SCORING_RUBRIC_VERSION,
                    RUN_LOG_COST_COLUMNS, col_letter)

# 26 original columns + the six cost columns (#278, 2026-08-21) + one
# trailing Regen_Dropped column (#319, 2026-09-15) -- the width is DERIVED
# (not a second literal) so it and the column list cannot drift apart the
# way PR #54 let a pacing default and the sheet's own value drift. Value
# tickets #279-281 filled the cost cells in; this prefactor only reserves the
# positions and writes them blank. Regen_Dropped goes LAST, after the cost
# block (sheet column AG, 0-based 32), so no hardcoded index in this file
# (_SCRAPED_IDX=3, _GENERATED_IDX=14, _COST_TOTAL_IDX=31) and no historical
# row alignment shifts -- append-never-insert.
RUN_LOG_WIDTH = 26 + len(RUN_LOG_COST_COLUMNS) + 1

ALERT_TITLE_PREFIX = "[HuddleUp pipeline]"
ALERT_TIMEOUT = 30

# Max characters the Run_Log `notes` cell holds. A single literal here (was an
# inline `[:2000]` at main.daily's append call) so compose_notes and any future
# caller share one number. #282: the cap silently ate the cost_per_post partial
# marker; compose_notes now reserves room for a pinned note under this cap.
NOTES_CAP = 2000

# Run_Log column D is `scraped` -- see append()'s row order, index 3 of the
# 26-column row (A=run_date, B=cycle_status, C=lanes, D=scraped, ...).
# A:D is read (not D alone) so the regime cutoff below can be applied; only
# A (run_date) and D (scraped) are ever looked at.
_SCRAPED_RANGE = "A2:D"
_RUN_DATE_IDX, _SCRAPED_IDX = 0, 3

# [B, #319] Generation pacing reads Comments_Generated (column O, index 14 of
# append()'s row -- the per-cycle SURVIVOR count) over recent OK cycles, to size
# the generation limit to what the batch's diversity actually survives instead
# of the whole daily cap (see generation.recommended_limit). B (cycle_status) is
# read too so a FAILED/TRIAGE row -- whose generated cell is blank or partial and
# does not represent a real diversity ceiling -- is excluded. Index 14 is
# hardcoded with this note exactly as _SCRAPED_IDX=3 is; append()'s row order is
# the single source and a reorder there moves both.
_GENERATED_RANGE = "A2:O"
_STATUS_IDX, _GENERATED_IDX = 1, 14
# Cycle_Status of a hand-written triage note (breaker-triage skill). Not a cycle:
# ran_today_utc skips it. Compared upper-cased, so "triage"/"Triage" also match.
TRIAGE_STATUS = "TRIAGE"

# Trailing OK cycles the survivor median is taken over, and the minimum usable
# history before pacing engages at all. Same fail-open convention as the scrape
# volume floor (SCRAPE_VOLUME_MIN_HISTORY): below MIN_HISTORY, a thin Run_Log and
# a genuinely low survivor rate are indistinguishable, so recommended_limit falls
# back to the full cap rather than throttling a pipeline it cannot yet measure.
GEN_LIMIT_WINDOW = 7
GEN_LIMIT_MIN_HISTORY = 3

# #281 cost_per_post: the trailing window, in ET days, over which spend is
# divided by posted comments. The read must reach column A (run_date) AND the
# derived cost_total cell (#280). Both bounds are DERIVED from
# RUN_LOG_COST_COLUMNS -- never a hardcoded index or A1 literal, the same
# anti-drift discipline as RUN_LOG_WIDTH. _COST_TOTAL_IDX is cost_total's
# 0-based sheet column; the range end is its 1-based A1 letter (col_letter,
# which +1s for the base-26 index). The 2026-08-22 column-UX revision moved
# cost_total to the LAST position, and because the end follows the tuple this
# range widened from AE to AF with no edit here -- a future reorder can never
# leave the read short of cost_total.
COST_PER_POST_WINDOW_DAYS = 7
_COST_TOTAL_IDX = 26 + RUN_LOG_COST_COLUMNS.index("cost_total")
_COST_ROWS_RANGE = f"A2:{col_letter(_COST_TOTAL_IDX + 1)}"

# Cycles before this date are NOT COMPARABLE and are excluded from the volume
# baseline. On 2026-08-05 `postedLimit` went month -> 24h (see
# apify_client.BASE_INPUT): the same configuration that returned ~384
# records/cycle on a month window returns ~53-97 on a 24h one. Both are
# healthy; they are simply different populations.
#
# THIS IS NOT CONFIG-CHANGE DETECTION, which _scrape_volume_problems'
# docstring correctly calls out of scope -- nothing here infers which edits
# matter. It is one dated fact about this tab's history, recorded once.
#
# MEASURED, and it is why this exists: on 2026-08-11 the floor fired on cycle
# 31484319955 at 53 records against a median of 383 (floor 191.5). That median
# was ~half pre-08-05 rows. The alert was RIGHT that the cycle was thin -- 6 of
# 18 queries returned nothing -- but every recent healthy cycle (65-97) also
# sits under a 191.5 floor, so the check would have fired EVERY day until the
# window aged out, and a daily alert is an ignored alert. Widening
# SCRAPE_VOLUME_TRIP_FRACTION was rejected: that discards sensitivity
# permanently to fix something transient.
#
# WHEN TO REMOVE: once no Run_Log row older than this remains inside
# SCRAPE_VOLUME_WINDOW, this constant stops doing anything. Harmless to leave;
# it documents the discontinuity. If `postedLimit` (or another volume-shifting
# scrape setting) changes again, MOVE THIS DATE in the same commit.
SCRAPE_REGIME_START = "2026-08-05"

# How many trailing rows recent_scraped_counts() looks back over. Wider than
# SCRAPE_VOLUME_MIN_HISTORY on purpose: blanks and non-numeric junk are
# skipped, so a shallow window could starve the check on a tab with gaps even
# once the pipeline has real history.
SCRAPE_VOLUME_WINDOW = 14

# Minimum USABLE (parseable) prior cycles required before the volume floor
# can fire at all. Below this, a low count and an ordinary early-history read
# are indistinguishable -- fail open, same convention as
# apify_client.MIN_RECORDS_FOR_POPULATION_CHECK: inert on a fresh or short
# Run_Log rather than alerting on every early cycle.
SCRAPE_VOLUME_MIN_HISTORY = 5

# Judgment margin, NOT a measurement -- same status as B7_HEADROOM in
# apify_client.py. Alert when this cycle's scraped count falls below this
# fraction of the trailing median. 0.5 is a STARTING GUESS: production runs
# postedLimit=24h at maxPosts=20, and there is no measured baseline for that
# regime -- every volume figure elsewhere in this repo was measured at
# week/month windows and/or maxPosts=50, so none of it transfers. Re-tune
# once enough 24h/maxPosts=20 cycles have accumulated in Run_Log to judge a
# real distribution; do not treat 0.5 as calibrated.
SCRAPE_VOLUME_TRIP_FRACTION = 0.5


def append(run_date: str, cycle_status: str, lanes: str, counts: dict,
           breakers: str, verifier_version: str, offenders: str, notes: str,
           apify_cost: float | None = None, scoring_cost: float | None = None,
           generation_cost: float | None = None,
           verifier_cost: float | None = None,
           cost_per_post: float | None = None) -> None:
    """`apify_cost` (#279, 2026-08-21) is the cycle's summed ACTUAL Apify
    vendor USD -- the caller sums `ScrapeRun.usage_total_usd` across every
    run in the cycle (see main.daily's lane loop) and hands the total here.
    `None` (the default) means "not measured this cycle" and writes a blank
    cell -- the same seam `cost_per_post` (#281) is filled through. This keyword
    stays backward compatible on purpose: every existing caller (and every
    #278 regression test) that does not pass it gets the identical all-blank
    six-cell tail it got before this ticket.

    `scoring_cost` / `generation_cost` / `verifier_cost` (#280, 2026-08-21)
    are the cycle's Anthropic spend for each of the three stages that call
    the model, in USD -- the caller (main.daily()) snapshots
    claude_api.snapshot_cache_stats() before and after each stage, diffs the
    two with claude_api.cache_stats_delta(), and prices the delta with
    pricing.price_snapshot(). `generation_cost` covers repair too: repair is
    the SAME call site as generation (src/generation.py:696, only the system
    prompt swaps), so there is no separate boundary to snapshot around.

    `cost_total` is DERIVED here, not passed in, and only when at least one
    of the three stage costs is given -- so it can never disagree with its
    own parts the way a caller-summed value could drift from them. None
    stage costs are treated as 0 in the sum (not "unknown"): a stage that
    genuinely made no calls this cycle (e.g. generation_enabled=FALSE) truly
    cost $0, and reporting that is more honest than leaving cost_total blank
    over a stage that was deliberately skipped. Passing `apify_cost` alone,
    with none of the three stage costs, leaves cost_total (and the other
    four cost cells) blank exactly as before #280 -- the #279 regression
    test pins this and must keep passing."""
    actions = counts.get("actions", {})
    row = [
        run_date, cycle_status, lanes,
        counts.get("scraped", ""), counts.get("xquery_dupes", ""),
        counts.get("xrun_dupes", ""), counts.get("null_content", ""),
        counts.get("scored", ""),
        actions.get("Engage", ""), actions.get("Usually Engage", ""),
        actions.get("Monitor", ""), actions.get("Skip", ""),
        counts.get("author_suppressed", ""), counts.get("competitor_suppressed", ""),
        counts.get("generated", ""),
        counts.get("verifier_approved", ""), counts.get("verifier_rejected", ""),
        f"{counts.get('kill_rate', 0):.0%}" if counts.get("kill_rate") is not None else "",
        counts.get("synced", ""), counts.get("posted", ""),
        counts.get("post_failures", ""),
        breakers, f"{SCORING_RUBRIC_VERSION} / {RUBRIC_VERSION}",
        verifier_version, offenders, notes,
    ]
    # Six trailing cost cells (#278, 2026-08-21): one per RUN_LOG_COST_COLUMNS,
    # in that order, blank unless a value is supplied. #279 is the first
    # ticket to fill one in (cost_apify); #280/#281 will extend this same
    # `costs` dict the same way -- DERIVED from RUN_LOG_COST_COLUMNS so the
    # write order can never drift from the column list, same anti-drift
    # discipline as RUN_LOG_WIDTH above.
    costs = {col: "" for col in RUN_LOG_COST_COLUMNS}
    if apify_cost is not None:
        # round(..., 6): six decimals resolves the vendor's per-call
        # granularity (a zero-result Apify run bills $0.00105 -- see
        # ScrapeRun.usage_total_usd) without trailing float noise. #280/#281
        # should format their USD cells the same way for a consistent column.
        costs["cost_apify"] = str(round(apify_cost, 6))
    # #280: the three Anthropic stage costs, and cost_total derived from them
    # (see the docstring above for why derived rather than caller-summed).
    # Gated on "any of the three stage costs given" so an #279-only caller
    # (apify_cost alone, no stage kwargs -- still exercised by the #279
    # regression test) keeps writing all five OTHER cells blank, unchanged.
    if scoring_cost is not None or generation_cost is not None or verifier_cost is not None:
        scoring_cost = scoring_cost or 0.0
        generation_cost = generation_cost or 0.0
        verifier_cost = verifier_cost or 0.0
        costs["cost_scoring"] = str(round(scoring_cost, 6))
        costs["cost_generation"] = str(round(generation_cost, 6))
        costs["cost_verifier"] = str(round(verifier_cost, 6))
        costs["cost_total"] = str(round(
            (apify_cost or 0.0) + scoring_cost + generation_cost + verifier_cost, 6))
    # #281: cost_per_post is INDEPENDENT of the stage-cost gate above -- it is
    # a trailing-window JOIN the caller computes (see cost_per_post_rate), not
    # a function of this row's own costs, so it can be present when they are
    # not and vice versa. None (default) writes a blank cell: the metric is
    # undefined with no posts in the window (zero denominator) and during the
    # forward-only cold start, and a blank is the honest value for both --
    # never 0, which would read as "free".
    if cost_per_post is not None:
        costs["cost_per_post"] = str(round(cost_per_post, 6))
    row.extend(costs[col] for col in RUN_LOG_COST_COLUMNS)
    # Regen_Dropped (#319, 2026-09-15): the per-cycle count of rows dropped
    # after regeneration exhaustion (len(gen_summary["dropped"])), so Dashboard
    # v2 can read it from its own column instead of parsing the NOTES_CAP-
    # truncated notes cell. LAST cell, after the cost block. Blank when the
    # caller omits "dropped" (older callers, gated cycles set it explicitly to
    # 0) and 0 when the cycle genuinely dropped nothing -- do NOT coerce, the
    # two states are distinct: blank == "not reported", 0 == "reported zero".
    row.append(counts.get("dropped", ""))
    sheets.append_rows(RUN_LOG_TAB, [row], expected_width=RUN_LOG_WIDTH)


def compose_notes(parts: list[str], pinned: str = "", cap: int = NOTES_CAP) -> str:
    """PURE: assemble the Run_Log `notes` cell -- ' | '-join the non-empty
    `parts`, capped at `cap` chars -- but ALWAYS keep a non-empty `pinned`
    note, appended after (a truncated) diagnostics so it survives even when
    the diagnostics alone would overflow.

    #282, found in production: the cost_per_post 'partial (N-day window)'
    marker was appended LAST to a `parts` list that routinely overflows 2000
    chars (Apify empty-query lists, F4, P59 closers, ...), so a plain
    ' | '.join(parts)[:cap] silently dropped exactly the signal it carried.
    Reserving room for `pinned` fixes that at the root for the cost marker.

    With `pinned` empty this is exactly the old behaviour -- ' | '-join then
    truncate -- so callers that pin nothing are unchanged. A `pinned` longer
    than `cap` is trimmed to `cap` (never raises); when it fits, the
    diagnostics are trimmed to leave room for it plus one ' | ' separator."""
    body = " | ".join(p for p in parts if p)
    if not pinned:
        return body[:cap]
    sep = " | "
    room = cap - len(pinned) - len(sep)
    if room <= 0:
        return pinned[:cap]
    body = body[:room]
    return body + sep + pinned if body else pinned


def recent_scraped_counts(limit: int = SCRAPE_VOLUME_WINDOW) -> list[int]:
    """READ-ONLY: up to `limit` trailing PARSEABLE `scraped` values from the
    Run_Log tab, oldest first / most recent last. Reads sheets.get_values
    only -- never writes, never touches any other column or tab.

    Rows dated before SCRAPE_REGIME_START are EXCLUDED -- they were measured
    on a different `postedLimit` and are not comparable; see that constant.
    ISO dates (`datetime.date.isoformat()`, what append() writes) compare
    correctly as strings, so no date parsing is needed. A row whose date is
    blank or unparseable is KEPT, not dropped: the regime filter must fail
    OPEN, exactly like the junk-tolerance below and like this check's other
    two fail-open paths, or a tab with messy dates would silently starve the
    baseline and disable the floor.

    Tolerates blanks and non-numeric junk by skipping them (a header cell
    that slipped into the range, a hand-typed note, an empty row) and
    tolerates a short or empty tab by returning fewer than `limit` values, or
    []. Never raises on malformed CONTENT; a transport/API failure from
    sheets.get_values still propagates -- callers that must not lose the
    cycle to a Sheets outage (check_scrape_volume) catch it themselves."""
    rows = sheets.get_values(f"{RUN_LOG_TAB}!{_SCRAPED_RANGE}")
    values: list[int] = []
    for row in rows:
        if not row or len(row) <= _SCRAPED_IDX:
            continue
        run_date = str(row[_RUN_DATE_IDX]).strip() if row[_RUN_DATE_IDX:] else ""
        # Only a well-formed date can exclude a row -- anything else keeps it.
        if len(run_date) == 10 and run_date[4] == "-" and run_date[7] == "-":
            if run_date < SCRAPE_REGIME_START:
                continue
        try:
            values.append(int(str(row[_SCRAPED_IDX]).strip()))
        except (ValueError, TypeError):
            continue
    return values[-limit:] if limit > 0 else []


def recent_generated_counts(limit: int = GEN_LIMIT_WINDOW) -> list[int]:
    """READ-ONLY [B, #319]: up to `limit` trailing PARSEABLE Comments_Generated
    (survivor) values from OK cycles, oldest first / most recent last. Reads
    sheets.get_values only -- never writes, never touches any other tab.

    OK-cycle only: a FAILED or TRIAGE row carries a blank or partial generated
    cell (the cycle did not complete Stage 3 normally), which is not a diversity
    ceiling and would bias the median. NO regime filter, unlike
    recent_scraped_counts: survivor counts are bounded by closer-diversity, not
    by postedLimit, so an old row is still comparable.

    Same fail-open posture as recent_scraped_counts: blanks and non-numeric junk
    are skipped, a short or empty tab returns fewer than `limit` values (or []),
    and it never raises on malformed CONTENT. A transport/API failure from
    sheets.get_values propagates; recommended_limit swallows it so a Sheets blip
    never aborts the cycle over a pacing metric."""
    rows = sheets.get_values(f"{RUN_LOG_TAB}!{_GENERATED_RANGE}")
    values: list[int] = []
    for row in rows:
        if not row or len(row) <= _GENERATED_IDX:
            continue
        status = str(row[_STATUS_IDX]).strip().upper() if len(row) > _STATUS_IDX else ""
        if status != "OK":
            continue
        try:
            values.append(int(str(row[_GENERATED_IDX]).strip()))
        except (ValueError, TypeError):
            continue
    return values[-limit:] if limit > 0 else []


def ran_today_utc() -> bool:
    """READ-ONLY: True if the most recent Run_Log row is dated today's (UTC on
    CI) day. Guards main.daily() against a SECOND same-day cycle when the
    Cloudflare dispatcher and daily_cycle.yml's GitHub-cron backstop both fire.

    TRIAGE rows are skipped: a hand-written triage note is not a cycle and must
    never make the guard think today's cycle already ran [2026-09-26].

    Compares column A (run_date), which append() writes as datetime.now().date()
    -- the runner's UTC day on CI -- against date.today(), the SAME clock, so
    guard and write never disagree by timezone. Both daily fires land on one UTC
    day (dispatch ~10:xx UTC, backstop delayed to <=~21:xx UTC), so UTC-day
    equality is exact here: no ET conversion, no midnight wrap. Reads the same
    A2:D range as recent_scraped_counts and never writes.

    FAIL-OPEN, deliberately asymmetric: any read/parse failure -- OR an empty tab
    -- returns False so the cycle PROCEEDS. A missed guard costs one extra Apify
    scrape; a false positive would silently skip the ONLY cycle of the day.
    Unlike recent_scraped_counts, a transport failure is swallowed here too (not
    re-raised): this runs before the cycle's try/finally, so an escaping error
    would abort the day rather than degrade a metric."""
    try:
        rows = sheets.get_values(f"{RUN_LOG_TAB}!{_SCRAPED_RANGE}")
    except Exception:  # noqa: BLE001 -- a Sheets outage must not skip the day
        return False
    today = date.today().isoformat()
    for row in reversed(rows):
        run_date = str(row[_RUN_DATE_IDX]).strip() if row and row[_RUN_DATE_IDX:] else ""
        if not run_date:
            continue
        # [2026-09-26] A hand-written TRIAGE row is NOT a cycle. Counting it made
        # the guard read "already ran today" whenever a triage note was logged
        # after 00:00 UTC but before that day's cycle -- silently skipping the
        # only cycle of the day (the breaker-triage skill tells every session to
        # append one). Skip it and keep scanning to the newest CYCLE row. Only
        # TRIAGE is excluded: main.daily writes OK/FAILED, and a same-day FAILED
        # cycle still blocks a second fire, exactly as before.
        status = str(row[_STATUS_IDX]).strip().upper() if len(row) > _STATUS_IDX else ""
        if status == TRIAGE_STATUS:
            continue
        return run_date == today
    return False


def recent_cost_totals(limit: int = COST_PER_POST_WINDOW_DAYS) -> list[tuple[str, float]]:
    """READ-ONLY: up to `limit` trailing (run_date, cost_total) pairs from the
    Run_Log tab, oldest first / most recent last. run_date is column A; the
    derived per-cycle cost_total (#280) is at _COST_TOTAL_IDX. A row whose
    cost_total is blank or unparseable is SKIPPED -- cost columns exist
    forward-only (#278), so pre-#278 history simply carries none and
    contributes nothing; that is the cold start, not an error. Mirrors
    recent_scraped_counts' fail-open tolerance: never writes, never raises on
    malformed CONTENT (a transport failure from sheets.get_values still
    propagates, and cost_per_post's caller catches it -- a monitoring metric
    must not lose the cycle its Run_Log row).

    NOTE the caller must ADD this cycle's own (day, cost_total) before pricing:
    the daily row is not appended when cost_per_post is computed, so it is not
    in this reader's output yet."""
    rows = sheets.get_values(f"{RUN_LOG_TAB}!{_COST_ROWS_RANGE}")
    out: list[tuple[str, float]] = []
    for row in rows:
        if len(row) <= _COST_TOTAL_IDX:
            continue
        run_date = str(row[_RUN_DATE_IDX]).strip() if row else ""
        try:
            out.append((run_date, float(str(row[_COST_TOTAL_IDX]).strip())))
        except (ValueError, TypeError):
            continue
    return out[-limit:] if limit > 0 else []


def posted_days(rows: list[dict]) -> list[str]:
    """PURE: the ET-day ('YYYY-MM-DD') of every queue row that counts as posted
    (ledger.counts_as_posted -- a row counts if its status OR its posting
    evidence says so) and carries an ISO Posted_At. One entry PER posted row,
    so the number of entries for a day IS that day's posted count -- the
    denominator cost_per_post divides by.

    A row with a missing or non-ISO Posted_At is DROPPED: it cannot be
    bucketed to a day, exactly as census_discrepancies handles it, and is a
    reporting gap rather than a reason to mis-bucket. Posted_At is written
    ET-ISO by the poster, so its date prefix IS the ET day -- no timezone
    conversion, no chance to repeat the UTC/ET mix-up this codebase has hit
    before."""
    out: list[str] = []
    for row in rows:
        if not ledger.counts_as_posted(row):
            continue
        day = (row.get("Posted_At") or "")[:10]
        try:
            date.fromisoformat(day)
        except ValueError:
            continue
        out.append(day)
    return out


def cost_per_post_rate(cost_by_day: list[tuple[str, float]], post_days: list[str],
                       day: str, window: int = COST_PER_POST_WINDOW_DAYS
                       ) -> tuple[float | None, int]:
    """PURE: the trailing-`window`-ET-day cost-per-posted-comment rate for
    `day` (ISO 'YYYY-MM-DD'), as (rate, days_with_cost).

    Numerator: sum of cost_total over `cost_by_day` -- (iso_day, cost) pairs
    that MUST already include THIS cycle's own cost_total keyed to `day` (the
    daily row is not appended when this runs, so the caller adds it by hand;
    see recent_cost_totals) -- whose day falls in the window
    [day-window+1 .. day] inclusive.
    Denominator: count of `post_days` (one ISO day per posted queue row, from
    posted_days) in the SAME window. Numerator and denominator share the one
    window computed here, so 'same span' is structural, not two parallel
    filters that could drift apart.

    Returns (rate, days_with_cost):
    - `rate` is USD per post, or None when NO post falls in the window. A None
      denominator is a real state (a quiet stretch, or the very first cycles),
      not an error: the caller writes a blank cell, never a 0 (which reads as
      'free') and never a divide-by-zero crash.
    - `days_with_cost` is how many DISTINCT in-window days carry a cost row.
      < window means the forward-only cost history (#278) is still filling in
      -- the caller marks the row 'partial' so a 3-day average is not read as
      a 7-day one. On the first live day this is 1 and converges to `window`.

    A `day` that will not parse yields (None, 0) rather than raising -- the
    metric is best-effort and must never take down the cycle's Run_Log write.

    PROXY, stated per the project rule: Run_Log run_date is written in the
    runner's LOCAL (UTC on CI) day, while post_days are ET. Over a `window`-day
    span the at-most-one-day boundary skew between the two bases moves the
    average negligibly; the alternative (re-timezoning historical run_dates)
    is not worth it for a monitoring number. `day` itself should be passed as
    the ET day so the window and the posts agree at the recent edge."""
    try:
        end = date.fromisoformat(day)
    except (ValueError, TypeError):
        return (None, 0)
    lo = (end - timedelta(days=window - 1)).isoformat()
    hi = end.isoformat()
    cost_sum = 0.0
    cost_days: set[str] = set()
    for d, cost in cost_by_day:
        if lo <= d <= hi:
            cost_sum += cost
            cost_days.add(d)
    posts = sum(1 for d in post_days if lo <= d <= hi)
    if posts == 0:
        return (None, len(cost_days))
    return (cost_sum / posts, len(cost_days))


def _scrape_volume_problems(this_cycle: int, history: list[int],
                             still_missing: list[str] | None = None) -> list[str]:
    """PURE: no I/O. Same shape/contract as apify_client.check_author_population
    -- [] means clean (including "not enough history to judge", fail open).

    Compares `this_cycle` against the MEDIAN of `history`, not the mean: a
    couple of already-degraded cycles sitting in the trailing window must not
    drag a mean-based threshold down to where the check stops firing on a
    THIRD bad cycle. The median moves only when more than half the window is
    bad, so a small number of outliers on either side cannot relocate it --
    a mean-based threshold would keep sliding toward every new low reading.

    KNOWN FALSE POSITIVE, documented rather than solved: a deliberate config
    change (adding/removing queries, changing maxPosts or postedLimit) shifts
    the TRUE expected volume, and the trailing median lags behind it -- the
    first cycle (or few) after such a change can trip this spuriously. The
    correct response is to confirm the config change and ignore that one
    alert, not to widen SCRAPE_VOLUME_TRIP_FRACTION. Detecting config changes
    here would be guessing at which edits matter and is deliberately out of
    scope."""
    if len(history) < SCRAPE_VOLUME_MIN_HISTORY:
        return []
    median = statistics.median(history)
    floor = median * SCRAPE_VOLUME_TRIP_FRACTION
    if this_cycle >= floor:
        return []
    detail = (
        f"scraped {this_cycle} records this cycle, below "
        f"{SCRAPE_VOLUME_TRIP_FRACTION:.0%} of the trailing "
        f"{len(history)}-cycle median ({median:g}; floor {floor:g})"
    )
    if still_missing:
        detail += ("; queries still empty after retry: "
                    f"{sorted(still_missing)}")
    return [detail]


def check_scrape_volume(this_cycle: int,
                         still_missing: list[str] | None = None) -> list[str]:
    """Scrape volume floor. [] means clean, not enough history, OR the
    history read itself failed -- same fail-open contract as every other
    report-and-continue check in this pipeline (apify_client's B7 and author-
    population checks, both called from main.py the same way).

    This is an ALERT, not a breaker (main.py calls run_log.alert on a
    non-empty result, never config_mod.trip_breaker): under-delivery is
    lossy, not dangerous, so latching the pipeline over a thin cycle would
    throw away the supply the cycle DID collect for no safety gained. A
    latching breaker would also need a runbook entry and a triage path for a
    condition whose only correct response is "look at why volume was low" --
    exactly what B7's own comment says about NOT halting on a volume anomaly,
    just pointed the other direction (too few, not too many).

    The Run_Log read can fail like any other Sheets call, and by the time
    this runs the scrape has already happened -- its records are already in
    memory (main.py calls this before scoring). Losing the WHOLE cycle to a
    failed history read would be strictly worse than skipping this one
    check, so the read is wrapped here and degrades to "check skipped",
    printed, never raised -- mirroring alert()'s own must-never-raise
    contract just above."""
    try:
        history = recent_scraped_counts(SCRAPE_VOLUME_WINDOW)
    except Exception as exc:  # noqa: BLE001 - must never cost the cycle
        print(f"[scrape volume check skipped: Run_Log read failed: "
              f"{type(exc).__name__}: {exc}]")
        return []
    return _scrape_volume_problems(this_cycle, history, still_missing)


def _gh_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _run_url() -> str:
    """Link back to the Actions run, or "" when not running under Actions."""
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if not repo or not run_id:
        return ""
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    return f"{server}/{repo}/actions/runs/{run_id}"


def _open_alert_issue(token: str, repo: str, title: str) -> int | None:
    """Number of an OPEN issue with this exact title, or None.

    Dedupes deliberately: a latched breaker alerts on every wake, and 25 wakes
    a day would otherwise open 25 identical issues and bury the one that
    matters. A recurrence becomes a comment on the existing issue instead.

    `/issues` returns PULL REQUESTS as well as issues -- anything carrying a
    "pull_request" key is a PR. Without that filter a PR whose title happened
    to match would swallow every subsequent alert as a comment on itself, and
    the alert would look delivered while being invisible.
    """
    resp = requests.get(
        f"https://api.github.com/repos/{repo}/issues",
        headers=_gh_headers(token),
        params={"state": "open", "per_page": 100},
        timeout=ALERT_TIMEOUT,
    )
    resp.raise_for_status()
    for item in resp.json():
        if "pull_request" in item:
            continue
        if item.get("title") == title:
            return item.get("number")
    return None


def alert(subject: str, body: str) -> None:
    """Best-effort GitHub Issue. Unconfigured env = log-only, NEVER a crash.

    This function must not raise, and the blanket except below is the point,
    not an oversight. Callers alert from inside `except:` blocks
    (`main.daily`'s failure handler, the poster's abort path) -- an exception
    escaping here would replace the failure being reported with an alerting
    failure, losing the original. Every branch prints, so the Actions log
    remains a complete record even when the API call fails.
    """
    title = f"{ALERT_TITLE_PREFIX} {subject}"
    printed = f"{title}\n{body}"
    token = os.environ.get("GITHUB_TOKEN")
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not token or not repo:
        print(f"[ALERT unconfigured] {printed}")
        return
    url = _run_url()
    full = f"{body}\n\nRun: {url}" if url else body
    try:
        existing = _open_alert_issue(token, repo, title)
        if existing is not None:
            requests.post(
                f"https://api.github.com/repos/{repo}/issues/{existing}/comments",
                headers=_gh_headers(token), json={"body": full},
                timeout=ALERT_TIMEOUT,
            ).raise_for_status()
            print(f"[ALERT recurred -> issue #{existing}] {printed}")
            return
        resp = requests.post(
            f"https://api.github.com/repos/{repo}/issues",
            headers=_gh_headers(token),
            json={"title": title, "body": full}, timeout=ALERT_TIMEOUT,
        )
        resp.raise_for_status()
        print(f"[ALERT -> issue #{resp.json().get('number')}] {printed}")
    except Exception as exc:  # noqa: BLE001 - must never mask the reported failure
        print(f"[ALERT FAILED: {type(exc).__name__}: {exc}] {printed}")
