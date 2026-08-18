"""Read-only liveness check for the posting pipeline. Alerts on ABSENCE.

WHY THIS EXISTS. Every alert this pipeline has is an alert about something
that HAPPENED -- a breaker trip, a post failure, a schema drift. Nothing
alerts when the poster simply stops running, and that is the failure mode the
external dispatcher introduces: an expired token makes the Cloudflare Worker
return 401 forever, posting silently falls back to GitHub's own cron (~10% of
scheduled runs actually get created), and every run that does happen still
exits 0 with a green check. There is no red anywhere. That is the same shape
as the ~3 weeks this project ran with alerting misconfigured.

So this checks two things, and it needs BOTH:

  1. DISPATCHER LIVENESS -- how many workflow_dispatch-triggered poster runs
     GitHub created in the trailing 24h. This is the only signal that catches
     a dead Worker, because a dead Worker does NOT stop posting: poster.yml
     keeps its own cron as a backstop, so output degrades to ~a third rather
     than to zero. A post-count check alone would call that healthy.

  2. END-TO-END OUTPUT -- how many comments actually posted in the trailing
     24h, read off Comment_Review_Queue. Catches everything downstream of the
     wake: a tripped breaker, an empty approved backlog, a Unipile outage.

TRAILING 24 HOURS, NOT "YESTERDAY". Deliberate. The check is scheduled from
both Cloudflare cron (daily, reliable) and GitHub cron (hourly, ~10%
reliable) -- see .github/workflows/poster-canary.yml for why both. A window
anchored to "the previous calendar day" would give a different answer
depending on which schedule happened to fire it. A trailing window gives the
same answer whenever it runs, so an unpredictable trigger is fine.

READ-ONLY BY CONSTRUCTION. It calls sheets.get_values() and the GitHub REST
API, and imports no write function. ANTHROPIC_API_KEY and APIFY_TOKEN are
absent from its workflow env, so a billed model call or a scrape is
impossible here regardless of what this file does.

Run:  python poster_canary.py
"""
from __future__ import annotations

import os
import statistics
import sys
from datetime import datetime, timedelta, timezone

import requests

sys.path.insert(0, ".")
from src import ledger, run_log, sheets
from src.core import ET, QUEUE, now_et

WINDOW_HOURS = 24
GH_TIMEOUT = 30

# Thresholds are floors well BELOW the expected value, not targets -- the job
# is to catch "this stopped", not to police a slow day. Overrideable from the
# workflow so a threshold change never needs a code edit.
#
#   Dispatches: 32/day expected (Cloudflare cron, */30 across a 16-hour
#   window). 20 tolerates a handful of transient GitHub 5xx -- two were
#   observed in a single session on 2026-08-06 -- without crying wolf, while
#   still being unreachable if the Worker is dead (that gives 0).
MIN_DISPATCHES = int(os.environ.get("CANARY_MIN_DISPATCHES", "20"))

# The POST floor is DYNAMIC -- it self-calibrates to recent throughput -- and
# that is a deliberate correction of a defect this exact line caused.
#
# It used to be a static MIN_POSTS=5, sized to the 15-24/day seen 2026-08-04..06
# while the approved backlog was draining. Once the backlog cleared on 08-11 and
# throughput settled to the supply-bound steady state the architecture review
# predicted (~11/day eligible, delivered ~8/day), a trailing-24h read taken
# mid-morning -- posts cluster in the 08:00-10:00 ET window, so the prior day's
# cluster has just aged out while today's is only half-in -- dipped to 4 and
# opened a "throughput collapsed" issue (#232) on a completely healthy pipeline.
# The static number went stale exactly as the old comment here warned it might.
#
# So the floor is now `max(ABS_MIN, round(FRACTION * median(recent days)))`,
# computed each run from the same queue read (_dynamic_post_floor). It tracks
# whatever the current supply-bound rate is and cannot go stale.
#
# STATED PROXY (CLAUDE.md: state a proxy as a proxy). A floor derived from
# recent throughput LOWERS ITSELF if throughput declines gradually, so this
# will NOT fire on a slow multi-week supply erosion -- by design. It
# approximates "did posting essentially stop", not "is supply as high as we'd
# like". Gradual decline is a generation/supply signal (the known-unfixed P59
# family-allowance ratchet) and belongs to rubric-patcher, not an absence-canary.
#
#   FRACTION 0.25: a quarter of a typical day. A mid-morning trailing-24h
#   partial can be as low as ~a quarter of a day right at window open, so the
#   floor sits under even that, while a true stoppage (-> 0/1) still trips it.
#   ABS_MIN 1: the floor is never 0, so the check is never inert and a genuine
#   zero always alerts. FALLBACK 3: used only with < MIN_BASELINE_DAYS of
#   history (cold start / first deploy); the live pipeline has months.
#   CANARY_MIN_POSTS, if set, pins a static floor -- an operator escape hatch
#   that keeps "a threshold change never needs a code edit" true.
POST_LOOKBACK_DAYS = int(os.environ.get("CANARY_POST_LOOKBACK_DAYS", "7"))
POST_FLOOR_FRACTION = float(os.environ.get("CANARY_POST_FLOOR_FRACTION", "0.25"))
POST_FLOOR_ABS_MIN = int(os.environ.get("CANARY_POST_FLOOR_ABS_MIN", "1"))
POST_FLOOR_FALLBACK = int(os.environ.get("CANARY_POST_FLOOR_FALLBACK", "3"))
POST_MIN_BASELINE_DAYS = int(os.environ.get("CANARY_POST_MIN_BASELINE_DAYS", "3"))

# The Cloudflare Worker's first scheduled dispatch: 12:00 UTC on 2026-08-07,
# the first */30 slot after its cron triggers were registered.
#
# WHY THIS EXISTS. The dispatch check measures a TRAILING 24h window, and for
# the first day that window straddles hours in which no dispatcher existed.
# A canary firing at 13:41 UTC on launch day would see ~4 dispatches against a
# floor of 20 and open an issue -- a true reading of a meaningless number,
# because most of the window predates the thing being measured. The hourly
# GitHub cron makes that near-certain rather than hypothetical.
#
# A FALSE ALARM ON DAY ONE IS THE FASTEST WAY TO GET A CANARY MUTED, and a
# muted canary is worse than no canary: it looks like coverage. So the
# dispatch half is suppressed until a full window has elapsed since launch.
#
# Note what this does NOT do: the POST check stays live throughout, because
# posting was already running before the dispatcher existed. And this expires
# by itself -- there is no manual step to remember to undo, which is why it is
# a date and not a threshold override. Past 2026-08-08 12:00 UTC it is inert.
DISPATCHER_LIVE_FROM = datetime(2026, 8, 7, 12, 0, tzinfo=timezone.utc)


def _dispatched_runs_since(repo: str, token: str, cutoff: datetime) -> int | None:
    """Count workflow_dispatch-triggered poster runs created since `cutoff`.

    Returns None -- NOT 0 -- when the count cannot be taken. A failed API call
    must not look like a dead dispatcher; that would alert on the wrong thing
    and teach you to ignore the alert. The caller reports the unknown instead.

    `event=workflow_dispatch` is the whole point of the query. Counting all
    runs would include the scheduled ones that poster.yml still fires, and
    those keep arriving whether or not the Worker is alive.
    """
    try:
        resp = requests.get(
            f"https://api.github.com/repos/{repo}/actions/workflows/poster.yml/runs",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            params={"event": "workflow_dispatch", "per_page": 100},
            timeout=GH_TIMEOUT,
        )
        resp.raise_for_status()
        payload = resp.json()
        runs = payload.get("workflow_runs", [])
        total = payload.get("total_count", 0)
    except Exception as exc:  # noqa: BLE001 - an unknown is reported, not raised
        print(f"[canary] could not read poster runs: {type(exc).__name__}: {exc}")
        return None
    # An EMPTY page is not a real reading for this workflow, so report unknown
    # rather than 0. poster.yml fires workflow_dispatch every 30 min and GitHub
    # retains those runs for ~90 days, so hundreds always exist: even a dead
    # dispatcher returns a full page of historical runs (with none inside the
    # window -- a true 0 that still alerts, see below). An empty workflow_runs
    # array from a 200 is instead the Actions runs API's eventual-consistency
    # blip -- a stale/empty shard while total_count still reports the real
    # backlog. Counting it as 0 trips the floor and opens a phantom "Worker is
    # dead" issue; that happened twice (2026-08-15/16, issue #208) while the
    # dispatcher was healthy at 35/day. An unknown never alerts; a phantom 0
    # does, and a false alarm is the fastest way to get a canary muted.
    if not runs:
        print(f"[canary] empty workflow_runs page (total_count={total}); "
              f"treating as unknown, not 0 -- eventual-consistency blip")
        return None
    # created_at is UTC with a trailing Z, which fromisoformat rejects on
    # older Pythons and accepts on 3.11+. Normalise rather than depend on it.
    count = 0
    for run in runs:
        stamp = (run.get("created_at") or "").replace("Z", "+00:00")
        try:
            created = datetime.fromisoformat(stamp)
        except ValueError:
            continue
        if created >= cutoff:
            count += 1
    return count


def _read_queue_posts() -> list:
    """The queue's Posted_Status..Posted_Comment_ID range (U:X).

    A narrow column range, not the whole tab: this runs on a schedule and has
    no reason to pull 29 columns of every row to count timestamps. Read ONCE
    per run and handed to both the trailing-window count and the dynamic-floor
    baseline, so the two never disagree about what the sheet held.
    """
    return sheets.get_values(QUEUE.cols("Posted_Status", "Posted_Comment_ID"))


def _posted_stamps(values):
    """Yield the tz-aware ET post time of every row that COUNTS AS POSTED.

    COUNTS THROUGH ledger.counts_as_posted [2026-08-13]. This was a SIXTH
    place deciding what a completed post looks like, and it read Posted_Status
    alone -- so the same external writer that caused the 2026-08-08 cap
    overshoot would also lower this count and could push the canary under its
    floor, opening a "throughput collapsed" issue on a day when nothing
    collapsed. The U:X range carries the evidence column (Posted_Comment_ID at
    offset 3) so a swept row still counts.

    Rows come back ragged: a trailing-blank cell is dropped, so a row with no
    Posted_At is ["Posted"] or [], not ["Posted", ""]. Indexing blind would
    raise inside a scheduled job and the canary would go silent -- hence the
    length guards.
    """
    for row in values:
        cells = {
            "Posted_Status": row[0] if len(row) > 0 else "",
            "Posted_Comment_ID": row[3] if len(row) > 3 else "",
        }
        stamp = (row[1] if len(row) > 1 else "").strip()
        if not ledger.counts_as_posted(cells) or not stamp:
            continue
        try:
            ts = datetime.fromisoformat(stamp)
        except ValueError:
            continue
        if ts.tzinfo is None:
            # Every real Posted_At is tz-aware ET (poster.run uses now_et()).
            # A naive value is legacy sheet data; treat it as ET rather than
            # raising or comparing aware against naive. Same choice
            # ledger._parse_stamp makes, for the same reason.
            ts = ts.replace(tzinfo=ET)
        yield ts


def _count_posts_since(values, cutoff: datetime) -> int:
    """Posted rows in `values` whose ET post time is at/after `cutoff`."""
    return sum(1 for ts in _posted_stamps(values) if ts >= cutoff)


def _posts_since(cutoff: datetime) -> int:
    """Comments posted since `cutoff`. Thin wrapper: reads the queue, counts.

    Kept as the single-read entry point the tests drive; main() reads once and
    calls _count_posts_since directly so the floor baseline sees the same rows.
    """
    return _count_posts_since(_read_queue_posts(), cutoff)


def _daily_posts(values) -> dict:
    """Posted counts bucketed by ET calendar day: {date: count}."""
    counts: dict = {}
    for ts in _posted_stamps(values):
        day = ts.astimezone(ET).date()
        counts[day] = counts.get(day, 0) + 1
    return counts


def _dynamic_post_floor(values, now: datetime):
    """The self-calibrating post floor, and the baseline it came from.

    Returns (floor, baseline) where baseline is the median day used, or None
    when a static floor was used (env override, or too little history). See the
    POST_* block above for the design and the stated proxy.
    """
    override = os.environ.get("CANARY_MIN_POSTS")
    if override:
        return int(override), None
    today = now.astimezone(ET).date()
    # Complete ET days strictly before today (today is partial), most recent
    # POST_LOOKBACK_DAYS of them, in date order.
    recent = [c for day, c in sorted(_daily_posts(values).items()) if day < today]
    recent = recent[-POST_LOOKBACK_DAYS:]
    if len(recent) < POST_MIN_BASELINE_DAYS:
        return POST_FLOOR_FALLBACK, None
    baseline = statistics.median(recent)
    floor = max(POST_FLOOR_ABS_MIN, round(POST_FLOOR_FRACTION * baseline))
    return floor, baseline


def main() -> int:
    now = now_et()
    cutoff = now - timedelta(hours=WINDOW_HOURS)
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GITHUB_TOKEN", "")

    # One queue read, shared by the trailing-window count and the floor's
    # baseline, so the two can never disagree about what the sheet held.
    queue_values = _read_queue_posts()
    posts = _count_posts_since(queue_values, cutoff)
    post_floor, baseline = _dynamic_post_floor(queue_values, now)
    dispatches = (
        _dispatched_runs_since(repo, token, cutoff) if repo and token else None
    )

    warming_up = now < DISPATCHER_LIVE_FROM + timedelta(hours=WINDOW_HOURS)
    base_txt = (
        "fallback -- <%d days of history" % POST_MIN_BASELINE_DAYS
        if baseline is None
        else "median %g/day x %g" % (baseline, POST_FLOOR_FRACTION)
    )

    print("=" * 78)
    print(f"Poster canary   trailing {WINDOW_HOURS}h to {now.isoformat()}")
    print("=" * 78)
    print(f"  dispatched poster runs : "
          f"{'unknown' if dispatches is None else dispatches}  (floor {MIN_DISPATCHES}"
          f"{', SUPPRESSED -- warming up' if warming_up else ''})")
    print(f"  comments posted        : {posts}  "
          f"(dynamic floor {post_floor}, {base_txt})")
    if warming_up:
        print(f"  dispatcher went live {DISPATCHER_LIVE_FROM.isoformat()}; the "
              f"trailing window is not yet fully after it, so the dispatch "
              f"floor is not applied. It applies from "
              f"{(DISPATCHER_LIVE_FROM + timedelta(hours=WINDOW_HOURS)).isoformat()}.")

    problems = []
    if dispatches is not None and not warming_up and dispatches < MIN_DISPATCHES:
        problems.append(
            f"Only {dispatches} workflow_dispatch poster runs in the last "
            f"{WINDOW_HOURS}h, against ~32 expected (floor {MIN_DISPATCHES}).\n"
            f"The Cloudflare Worker is probably not firing. Posting has NOT "
            f"stopped -- poster.yml's own cron is still a backstop -- but it is "
            f"running at roughly a third of the intended rate.\n"
            f"Check: `curl https://<worker>.workers.dev/` for token_configured, "
            f"then the Worker's Logs tab. Most likely the cron triggers were "
            f"never registered -- code and triggers are saved separately in "
            f"the Cloudflare dashboard. See dispatcher/README.md."
        )
    if posts < post_floor:
        expected = "an unknown baseline" if baseline is None else f"a recent median of ~{baseline:g}/day"
        problems.append(
            f"Only {posts} comments posted in the last {WINDOW_HOURS}h, against "
            f"{expected} (dynamic floor {post_floor}).\n"
            f"The floor self-calibrates to recent throughput, so this is a "
            f"near-stoppage, not a merely slow supply day: wakes firing but not "
            f"posting points downstream of the schedule -- a tripped breaker, an "
            f"empty approved backlog, or Unipile failing. Check "
            f"Config!breaker_tripped and the most recent poster run log."
        )

    if not problems:
        print("\nOK -- both floors cleared, nothing alerted.")
        return 0

    body = "\n\n".join(problems) + (
        f"\n\nMeasured {now.isoformat()} over the trailing {WINDOW_HOURS}h."
    )
    # Stable subject so run_log.alert's title dedupe collapses a multi-day
    # outage onto ONE issue with comments, rather than one issue per firing.
    run_log.alert("poster canary below floor", body)
    print(f"\nALERTED:\n{body}")
    # Red as well as an issue. The issue is the durable signal; a failed run
    # is the one you notice while looking at something else.
    return 1


if __name__ == "__main__":
    sys.exit(main())
