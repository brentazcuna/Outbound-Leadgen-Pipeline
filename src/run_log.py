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

import requests

from . import sheets
from .core import (RUN_LOG_TAB, RUBRIC_VERSION, SCORING_RUBRIC_VERSION,
                    RUN_LOG_COST_COLUMNS)

# 26 original columns + the six cost columns (#278, 2026-08-21) -- DERIVED
# from RUN_LOG_COST_COLUMNS, not a second literal, so the width and the
# column list cannot drift apart the way PR #54 let a pacing default and
# the sheet's own value drift. Value tickets #279-281 fill these in; this
# prefactor only reserves the positions and writes them blank.
RUN_LOG_WIDTH = 26 + len(RUN_LOG_COST_COLUMNS)

ALERT_TITLE_PREFIX = "[HuddleUp pipeline]"
ALERT_TIMEOUT = 30

# Run_Log column D is `scraped` -- see append()'s row order, index 3 of the
# 26-column row (A=run_date, B=cycle_status, C=lanes, D=scraped, ...).
# A:D is read (not D alone) so the regime cutoff below can be applied; only
# A (run_date) and D (scraped) are ever looked at.
_SCRAPED_RANGE = "A2:D"
_RUN_DATE_IDX, _SCRAPED_IDX = 0, 3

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
           verifier_cost: float | None = None) -> None:
    """`apify_cost` (#279, 2026-08-21) is the cycle's summed ACTUAL Apify
    vendor USD -- the caller sums `ScrapeRun.usage_total_usd` across every
    run in the cycle (see main.daily's lane loop) and hands the total here.
    `None` (the default) means "not measured this cycle" and writes a blank
    cell, same as every other cost column still does -- #281 fills
    `cost_per_post` the same way, through the same seam, later. This keyword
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
    row.extend(costs[col] for col in RUN_LOG_COST_COLUMNS)
    sheets.append_rows(RUN_LOG_TAB, [row], expected_width=RUN_LOG_WIDTH)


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
