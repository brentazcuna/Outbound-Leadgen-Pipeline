"""Stage 6: the poster. Runs on its own schedule (every 15 min inside the
posting window), stateless across wakes: all pacing state lives in Config.

Per wake, up to MAX_POSTS_PER_WAKE comments post, and across however many
wakes fire in an hour, at most MAX_POSTS_PER_HOUR actually land -- see
MAX_POSTS_PER_HOUR's comment for the arithmetic on why MAX_POSTS_PER_WAKE
alone (catch-up throughput, 2026-08-03) was not a rate limit, and run()'s
loop / the anchor-clamp comment for the catch-up scheduling itself:
1. Gate, ONCE at wake start: pipeline_enabled, breaker latch clear, inside ET
   window, verify_schemas, stale sentinel check, daily cap not reached,
   now >= next_post_not_before, B2 (_consecutive_failures). The rolling-hour
   count (MAX_POSTS_PER_HOUR) is checked fresh before EACH post in the loop,
   not just once at wake start, because it changes as this wake posts.
2. Pick the oldest Approved row with blank Posted_Status, excluding rows
   already posted (or marked expired) earlier in this same wake. A stale
   "posting" sentinel from a crashed wake alerts and is never blindly
   retried (retrying blind is how the same comment posts twice).
3. Resolve the post via Unipile, read social_id FRESH off the response
   (urn:li:ugcPost:... and urn:li:activity:... both observed live; never
   derive from the URL).
4. Write the "posting" sentinel, then POST the comment as multipart/form-data
   (account_id + text), expect HTTP 201 {"object": "CommentSent"}.
5. Verify: re-fetch the post, comment_counter must have incremented (B3).
6. Write back in order: Posted_Status=Posted + Posted_At + Posted_Comment_ID,
   then Actioned=TRUE on Scored Posts, then append the Engagement Log row
   directly (the simple onEdit trigger does not fire on API writes; the two
   writer paths are disjoint, so no double-append). Posted_At (and the
   Engagement Log timestamp) is a FRESH now_et() taken per post, not the
   `now` frozen at wake start -- see post_now in run()'s loop.
7. Draw the next spacing (uniform min/max_spacing_minutes) and persist
   next_post_not_before, anchored from the previous schedule (not `now`) when
   behind schedule, so a run of dropped wakes catches back up instead of
   permanently forfeiting slots.

The FIRST failure (an exception, or a B3 non-increment) stops the wake
immediately -- no further posts are attempted even if capacity/schedule
would otherwise allow more. Both the exception path and the B3 path write a
real Posted_At alongside the Failed: status, not just Posted_Status -- see
_consecutive_failures's docstring for why that matters for B2.

B2: two consecutive Failed posts trip the latch."""
from __future__ import annotations

import os
import random
from datetime import date, datetime, timedelta

import requests

from . import config as config_mod
from . import sheets
from .config import Config
from .core import (
    CS_EXPIRED, ENGAGEMENT, ENGAGEMENT_LOG_COLUMNS, ENGAGEMENT_LOG_TAB, ET,
    PS_FAILED_PREFIX, PS_POSTED, PS_POSTING, PS_SKIPPED_EXPIRED, QUEUE,
    QUEUE_COLUMNS, SCORED, extract_activity_id, normalize_url, now_et,
    parse_date, rows_to_dicts,
)

# NOTE [2026-08-04]: this constant's name used to claim a guarantee it did
# not provide -- the loop posts back-to-back with no sleep between posts in
# the same wake, so nothing here prevents two posts seconds apart. It is also
# inert as a floor: spacing_minutes defaults to (20, 40), so
# max(randint(20,40), 20) can never bind (randint already returns >= 20).
# The real intra-wake rate limit is MAX_POSTS_PER_HOUR below, enforced by
# counting actual Posted_At timestamps, not by this floor. Kept only as the
# minimum gap the scheduler DRAWS between one post and the next-eligible slot
# (i.e. a lower bound on the random draw, not a guarantee about elapsed wall
# time between actual posts).
MIN_GAP_HARD_FLOOR_MIN = 20

# Rolling-hour rate bound [2026-08-04]: MAX_POSTS_PER_WAKE alone is NOT a rate
# limit. poster.yml's cron fires every 15 minutes (see run()'s per-post check
# below), and next_post_not_before's catch-up anchor (below) means each wake
# can be "behind schedule" independently of the last. Concretely: an `npnb`
# that is stale but from TODAY is anchored unclamped (clamp only fires when
# npnb < window_start), and each wake advances npnb by only one gap-width
# (~30 min) per post while the wall clock advances a full 15 min per wake --
# so the schedule "catches up" at roughly 8x realtime and consecutive wakes
# each post a full MAX_POSTS_PER_WAKE back-to-back. Simulated: 18 comments
# inside 61 minutes, in four back-to-back bursts, with the old
# MAX_POSTS_PER_WAKE=4 and no rolling-hour bound. MAX_POSTS_PER_HOUR counts
# actual Posted_At timestamps within the trailing 60 minutes -- from the
# wake-start snapshot AND any posts this wake has already made -- so the cap
# holds regardless of how many wakes fire in that hour or how they interact
# with the catch-up anchor.
MAX_POSTS_PER_HOUR = 3

# Catch-up throughput [2026-08-03]: up to this many posts in a single wake,
# so a run of dropped GitHub Actions wakes can be recovered instead of
# permanently forfeiting slots. See the loop in run() and the anchor-clamp
# comment below for how this interacts with the daily cap and the schedule.
# Reduced 4 -> 2 [2026-08-04]: MAX_POSTS_PER_WAKE alone used to be the only
# per-wake bound, which is how a single wake could burst 4 posts in seconds.
# It no longer needs to carry that job (MAX_POSTS_PER_HOUR does), but a
# single wake still should not be ABLE to emit a 4-in-seconds burst on its
# own, so it stays a real (lower) ceiling rather than being removed.
MAX_POSTS_PER_WAKE = 2


def _unipile_base() -> str:
    """Scheme-safe [2026-07-23]: the live UNIPILE_DSN secret is stored without
    a scheme ("api56.unipile.com:18612"), which requests rejects with
    "No connection adapters were found" -- discovered on the FIRST live post
    attempt (QID 53, first wake of Phase B). Prepend https:// when missing
    rather than requiring the secret to change."""
    dsn = os.environ["UNIPILE_DSN"].strip().rstrip("/")
    if not dsn.lower().startswith(("http://", "https://")):
        dsn = "https://" + dsn
    return dsn


def _headers() -> dict:
    return {"X-API-KEY": os.environ["UNIPILE_API_KEY"], "accept": "application/json"}


def _window_start(cfg: Config, now: datetime) -> datetime:
    """Today's date (from `now`, already ET) combined with posting_window_start.
    Shared by _inside_window and the catch-up anchor clamp in run()."""
    start_s, _end_s = cfg.posting_window
    return now.replace(hour=int(start_s[:2]), minute=int(start_s[3:5]), second=0, microsecond=0)


def _inside_window(cfg: Config, now: datetime) -> bool:
    _start_s, end_s = cfg.posting_window
    start = _window_start(cfg, now)
    end = now.replace(hour=int(end_s[:2]), minute=int(end_s[3:5]), second=0, microsecond=0)
    return start <= now <= end


def _todays_cap(cfg: Config, now: datetime) -> int:
    return cfg.weekend_post_cap if now.weekday() >= 5 else cfg.daily_post_cap


def _queue_rows() -> list[dict]:
    values = sheets.get_values(QUEUE.all())
    rows = rows_to_dicts(values, QUEUE_COLUMNS)
    return [dict(r, _sheet_row=i + 2) for i, r in enumerate(rows) if str(r["Queue_ID"]).strip()]


def _posted_today(rows: list[dict], now: datetime) -> int:
    today = now.date().isoformat()
    return sum(
        1 for r in rows
        if r["Posted_Status"].strip() == PS_POSTED and r["Posted_At"].startswith(today)
    )


def _posted_in_last_hour(rows: list[dict], now: datetime, extra_stamps: list[datetime]) -> int:
    """MAX_POSTS_PER_HOUR bound: count posts whose Posted_At falls within the
    trailing 60 minutes of `now`. `rows` is the wake-start snapshot (posts
    from before this wake started); `extra_stamps` are the fresh per-post
    timestamps this wake has already made (rows is not refetched mid-wake, so
    those would otherwise be invisible to this count). Robust to a stray
    unparsable Posted_At (skipped, not counted, not raised)."""
    cutoff = now - timedelta(minutes=60)
    count = 0
    for r in rows:
        if r["Posted_Status"].strip() != PS_POSTED or not r["Posted_At"]:
            continue
        try:
            ts = datetime.fromisoformat(r["Posted_At"])
        except ValueError:
            continue
        if ts.tzinfo is None:
            # Every real Posted_At written by run() is tz-aware ET (`now`
            # comes from now_et()). A naive value here is either legacy sheet
            # data or a test fixture -- treat it as ET rather than raising or
            # silently miscomparing offset-aware vs offset-naive datetimes.
            ts = ts.replace(tzinfo=ET)
        if ts >= cutoff:
            count += 1
    count += sum(1 for ts in extra_stamps if ts >= cutoff)
    return count


def _consecutive_failures(rows: list[dict]) -> int:
    """B2: count the trailing run of Failed: rows, most-recent-first.

    [2026-08-04] The failure path in run() used to write only Posted_Status,
    never Posted_At -- so every Failed: row's sort key was "", which sorts
    BEFORE every real timestamp. reversed() therefore started at the most
    recent SUCCESS (which has a real Posted_At), never matched the Failed:
    prefix, and broke immediately: this returned 0 whenever any successful
    post existed anywhere in the sheet, i.e. always, on a live queue. B2 could
    never trip. The failure path now writes a real Posted_At (see run()), so
    the primary sort key is chronological again. Queue_ID is kept as a
    fallback tiebreaker (not `or ""`) so rows that still have a blank
    Posted_At -- legacy rows written before this fix -- sort by insertion
    order relative to each other instead of all colliding on "".
    """
    attempted = [r for r in rows if r["Posted_Status"].strip() and r["Posted_Status"].strip() != PS_POSTING]
    attempted.sort(key=lambda r: ((r["Posted_At"] or "").strip(), int(float(r["Queue_ID"]))))
    streak = 0
    for r in reversed(attempted):
        if r["Posted_Status"].startswith(PS_FAILED_PREFIX.strip(": ")) or r["Posted_Status"].startswith("Failed"):
            streak += 1
        else:
            break
    return streak


def _scored_eb_index() -> dict[str, "object"]:
    """Resolver keys -> (Engage_Before date, Scored Posts sheet row), joined from
    Scored Posts (cols C, K). Same dual-key resolution the sync and dedup layers
    use. The ROW NUMBER is carried alongside the date [2026-07-26] so the expiry
    sweep can close the scored side too -- see _select_fresh_target."""
    urls = sheets.get_values(SCORED.col("Post_URL"))
    ebs = sheets.get_values(SCORED.col("Engage_Before"))
    index: dict[str, object] = {}
    for i, row in enumerate(urls):
        if not (row and row[0]):
            continue
        eb = parse_date(ebs[i][0]) if i < len(ebs) and ebs[i] else None
        entry = (eb, i + 2)
        index.setdefault(normalize_url(row[0]), entry)
        aid = extract_activity_id(row[0])
        if aid is not None:
            index.setdefault(f"aid:{aid}", entry)
    return index


def _select_fresh_target(candidates: list[dict], eb_index: dict, today) -> tuple[dict | None, list[dict]]:
    """PURE — the Phase B freshness guard [2026-07-22; scored side closed
    2026-07-26]. Approved queue rows are the one state the scored-side Expired
    marking never covers — so without this, day one of Phase B would post an
    approved comment onto a weeks-dead post ("expired is expired" predates
    automation and stands). Walk candidates most-urgent-first (see below);
    any whose post is past Engage_Before — or whose Engage_Before
    cannot be resolved at all (never post unverifiable, the Patch 50 doctrine) —
    is marked PS_SKIPPED_EXPIRED, which ends its candidacy without ever counting
    toward B2 (only "Failed:" values do).

    BOTH SIDES ARE MARKED. The original version wrote only the queue's
    Posted_Status, which left the source row on Scored Posts still reading
    Comment_Status='Approved' forever — the two tabs then disagreed about the
    same post. It was inert (read_eligible admits only blank/Not_Queued, and the
    poster skips any non-blank Posted_Status), but it accumulated one stale group
    per expiry sweep and made "how many approved comments are outstanding?"
    unanswerable from Scored Posts alone. The sweep now also writes
    Comment_Status=Expired + a Suppression_Reason, matching what
    generation.mark_expired already does for rows that expire before generation.
    A row whose Scored Posts position cannot be resolved gets the queue mark
    only — its candidacy still ends, which is the safety-critical half.

    MOST-URGENT-FIRST, NOT LOWEST-Queue_ID-FIRST [2026-08-04]. Queue_ID order is
    approval order, and approval order is NOT deadline order -- a batch approved
    in one pass contains posts of wildly different ages, so its Queue_IDs say
    nothing about which comment dies first. Measured on the 2026-07-26 batch (35
    rows): 8 expired unposted, and the split by remaining runway AT APPROVAL was
    total -- all 8 deaths had <= 6 days left, all 26 survivors had >= 10, no
    overlap. Queue latency was 7-9 days, so anything thinner than the queue is
    depth-charged no matter how many wakes fire. Under Queue_ID order the poster
    spent its scarce capacity on whichever row happened to be approved earliest:
    QID 177 (1 day of runway) waited behind QIDs 175 and 176 (16 and 19 days)
    and died while they posted with over a week to spare. Sorting on
    Engage_Before spends the next post on the row that has the least time left.

    Ties break on Queue_ID, so the order stays total and deterministic (and the
    int(float(...)) parse a numeric-formatted Queue_ID column needs is preserved
    -- account_health's _pick_queue_url asserts parity with it).

    UNRESOLVABLE ROWS SORT FIRST, deliberately. They can never post (Patch 50),
    so they belong ahead of everything: marking them costs one batched write and
    ends their candidacy immediately. A side effect worth naming -- because
    every expired row now sorts ahead of every fresh one, a single pass marks
    ALL of them rather than only those that happened to sit below the first
    fresh row in Queue_ID order. That is the intended fix, not a cost: under the
    old order an expired row above no fresh row was never swept at all, which is
    how QID 209 sat 6 days past its Engage_Before still reading Approve.

    Returns (first fresh target or None, the batchUpdate payload for the marks)."""
    resolved: list[tuple] = []
    for cand in candidates:
        url = cand["Post_URL"]
        entry = eb_index.get(normalize_url(url))
        if entry is None:
            aid = extract_activity_id(url)
            entry = eb_index.get(f"aid:{aid}") if aid is not None else None
        eb, scored_row = entry if entry is not None else (None, None)
        resolved.append((eb, scored_row, cand))
    # (eb is not None) puts the unresolvable rows first; date.min is only a
    # placeholder to keep the tuple comparable -- it is never compared against a
    # real Engage_Before, because the first element already separated them.
    ordered = sorted(
        resolved,
        key=lambda t: (t[0] is not None, t[0] or date.min, int(float(t[2]["Queue_ID"]))),
    )
    skip_marks: list[dict] = []
    reason = f"Approved comment expired before posting (swept {today.isoformat()})"
    for eb, scored_row, cand in ordered:
        if eb is None or eb < today:
            skip_marks.append(
                {"range": QUEUE.cell("Posted_Status", cand["_sheet_row"]), "values": [[PS_SKIPPED_EXPIRED]]}
            )
            if scored_row is not None:
                skip_marks.append(
                    {"range": SCORED.span("Comment_Status", "Suppression_Reason", scored_row),
                     "values": [[CS_EXPIRED, reason]]}
                )
            continue
        return cand, skip_marks
    return None, skip_marks


def resolve_social_id(post_url: str, account_id: str) -> tuple[str, int]:
    """Returns (social_id, current comment count). Fresh resolve every time."""
    activity_id = extract_activity_id(post_url)
    if not activity_id:
        raise RuntimeError(f"No activity id extractable from {post_url}")
    r = requests.get(
        f"{_unipile_base()}/api/v1/posts/{activity_id}",
        headers=_headers(),
        params={"account_id": account_id},
        timeout=60,
    )
    r.raise_for_status()
    data = r.json()
    social_id = data.get("social_id")
    if not social_id:
        raise RuntimeError(f"Resolve returned no social_id for {post_url}")
    return social_id, int(data.get("comment_counter", 0) or 0)


def post_comment(social_id: str, account_id: str, text: str) -> str:
    """POST the comment. multipart/form-data, social_id URL-encoded in path.
    Returns Unipile comment_id."""
    encoded = requests.utils.quote(social_id, safe="")
    r = requests.post(
        f"{_unipile_base()}/api/v1/posts/{encoded}/comments",
        headers=_headers(),
        files={"account_id": (None, account_id), "text": (None, text)},
        timeout=60,
    )
    if r.status_code != 201:
        raise RuntimeError(f"Unipile returned {r.status_code}: {r.text[:300]}")
    body = r.json()
    if body.get("object") != "CommentSent":
        raise RuntimeError(f"Unexpected Unipile body: {body}")
    return body.get("comment_id", "")


def _next_lead_id() -> str:
    values = sheets.get_values(ENGAGEMENT.col("Lead_ID"))
    nums = []
    for row in values:
        if row and row[0].strip().upper().startswith("L-"):
            try:
                nums.append(int(row[0].strip()[2:]))
            except ValueError:
                continue
    return f"L-{(max(nums) + 1 if nums else 1):04d}"


def _append_engagement_log(queue_row: dict, now: datetime, account_id: str) -> None:
    """Direct append (API writes do not fire the simple onEdit trigger).
    Posted text goes to Comment_Final: what posted is final by definition.
    Relationship-tracking columns stay blank for the humans/SOC process.

    Posted_By [2026-08-05] is the human-facing attribution column, and it is
    supposed to hold a DISPLAY NAME. It currently receives the raw account id,
    which is an INTERIM value and is stated as one rather than dressed up: the
    Accounts-tab roster (src/posting_account.py) exists but is not wired into
    the poster yet, so there is nothing here that can turn an id into a name.
    When the roster is wired in, resolve() the id and pass the display name --
    the column's meaning does not change, only the quality of what fills it.
    Writing the id in the meantime is deliberate: a blank column would look
    like "we don't know", when in fact we do know and simply cannot spell it
    nicely yet."""
    row = {c: "" for c in ENGAGEMENT_LOG_COLUMNS}
    row.update({
        "Lead_ID": _next_lead_id(),
        "Author_Name": queue_row["Author_Name"],
        "Author_LI_URL": "",  # not on the queue schema; joined from Scored Posts below
        "Post_URL": queue_row["Post_URL"],
        "Initial_Engagement_Date": now.date().isoformat(),
        "Comment_Final": queue_row["Generated_Comment"],
        "Current_Status": "Commented (auto)",
        "Posted_By": account_id,
    })
    # Join Author_LI_URL from Scored Posts (column F) by normalized URL.
    urls = sheets.get_values(SCORED.cols("Post_URL", "Author_LI_URL"))
    want = normalize_url(queue_row["Post_URL"])
    for vals in urls:
        if vals and normalize_url(vals[0]) == want and len(vals) >= 4:
            row["Author_LI_URL"] = vals[3]
            break
    sheets.append_rows(
        ENGAGEMENT_LOG_TAB,
        [[row[c] for c in ENGAGEMENT_LOG_COLUMNS]],
        expected_width=len(ENGAGEMENT_LOG_COLUMNS),
    )


def _set_actioned(post_url: str) -> None:
    values = sheets.get_values(SCORED.col("Post_URL"))
    want = normalize_url(post_url)
    for i, row in enumerate(values):
        if row and normalize_url(row[0]) == want:
            sheets.update_values(SCORED.cell("Actioned", i + 2), [["TRUE"]])
            return
    raise RuntimeError(f"Actioned write: no Scored Posts row for {post_url}")


def run(cfg: Config) -> dict:
    now = now_et()
    summary = {"posted": 0, "skipped_reason": "", "failures": 0}

    if not cfg.pipeline_enabled:
        summary["skipped_reason"] = "pipeline_enabled FALSE"
        return summary
    if cfg.breaker_tripped:
        summary["skipped_reason"] = f"breaker latch: {cfg.breaker_tripped}"
        return summary
    if not _inside_window(cfg, now):
        summary["skipped_reason"] = "outside posting window"
        return summary

    # Header check for all THREE tabs this stage writes by derived position:
    # QUEUE (Posted_Status / Posted_At / Posted_Comment_ID), SCORED (the
    # expiry sweep in _select_fresh_target and _set_actioned), and ENGAGEMENT
    # (_append_engagement_log appends by position). Placed here on purpose:
    # AFTER the cheap early returns, so a wake that will no-op anyway spends
    # no reads, and BEFORE _queue_rows() and the try below, so a drift aborts
    # having written nothing. Inside the try it would write "Failed: ..." by
    # position into the very tab whose header is suspect, and count toward B2.
    sheets.verify_schemas(QUEUE, SCORED, ENGAGEMENT)

    rows = _queue_rows()

    stale_sentinels = [r for r in rows if r["Posted_Status"].strip() == PS_POSTING]
    if stale_sentinels:
        config_mod.trip_breaker(
            "B3-adjacent",
            f"stale 'posting' sentinel on Queue_ID(s) "
            f"{[r['Queue_ID'] for r in stale_sentinels]}: a wake crashed mid-post. "
            "Verify on LinkedIn whether the comment landed, resolve the row by "
            "hand (Posted or Failed), then clear this latch.",
        )
        summary["skipped_reason"] = "stale posting sentinel, latched"
        return summary

    cap = _todays_cap(cfg, now)
    posted_today_snapshot = _posted_today(rows, now)
    if posted_today_snapshot >= cap:
        summary["skipped_reason"] = f"daily cap {cap} reached"
        return summary
    npnb = cfg.next_post_not_before
    if npnb is not None and now < npnb:
        summary["skipped_reason"] = f"spacing: next post not before {npnb.isoformat()}"
        return summary
    if _consecutive_failures(rows) >= 2:
        config_mod.trip_breaker("B2", "2 consecutive Unipile post failures")
        summary["skipped_reason"] = "B2 tripped"
        return summary

    # _scored_eb_index() is an expensive sheet read (2 full-column fetches).
    # Fetched lazily -- on the first iteration that actually has a candidate
    # to evaluate -- but cached in this variable and reused across every
    # remaining loop iteration, so a 4-post wake still reads it only once
    # (not zero, and not four). A wake with no candidates at all never reads
    # it, same as before this change.
    eb_index: dict | None = None
    window_start = _window_start(cfg, now)
    account_id = cfg.unipile_account_id

    # `rows` (and posted_today_snapshot, taken from it above) is a wake-start
    # snapshot and goes stale as we post within this wake -- posts_this_wake
    # tracks what THIS wake has added, on top of that snapshot, for the cap
    # comparison below. Neither is refetched mid-wake.
    posts_this_wake = 0
    posted_ids: list[str] = []
    excluded_rows: set[int] = set()  # sheet rows posted or expiry-marked this wake
    posted_stamps: list[datetime] = []  # fresh per-post timestamps made THIS wake

    while True:
        if posts_this_wake >= MAX_POSTS_PER_WAKE:
            break
        if posted_today_snapshot + posts_this_wake >= cap:
            break
        if npnb is not None and npnb > now:
            # Caught up to schedule (or never behind) -- one post was enough
            # for this wake, stop pacing normally rather than bursting.
            break
        if _posted_in_last_hour(rows, now, posted_stamps) >= MAX_POSTS_PER_HOUR:
            # The actual rate limit: MAX_POSTS_PER_WAKE alone is not one,
            # because the cron fires every 15 min and the catch-up anchor
            # lets consecutive wakes each look "behind schedule" independent
            # of each other. See MAX_POSTS_PER_HOUR's comment above.
            if posts_this_wake == 0:
                summary["skipped_reason"] = f"rolling hourly cap {MAX_POSTS_PER_HOUR} reached"
            break

        candidates = [
            r for r in rows
            if r["Reviewer_Decision"].strip() == "Approve"
            and r["Sync_Status"].strip() == "Synced"
            and not r["Posted_Status"].strip()
            and r["_sheet_row"] not in excluded_rows
        ]
        if not candidates:
            if posts_this_wake == 0:
                summary["skipped_reason"] = "no approved unposted rows"
            break
        # Phase B freshness guard: mark expired/unverifiable candidates out of
        # candidacy FIRST (durable even if this wake later crashes), then post
        # the oldest fresh one.
        if eb_index is None:
            eb_index = _scored_eb_index()
        target, skip_marks = _select_fresh_target(candidates, eb_index, now.date())
        if skip_marks:
            sheets.batch_update_values(skip_marks)
            # `_select_fresh_target` writes up to TWO entries per expired row
            # (the queue mark, and -- when the Scored Posts row resolves -- a
            # second mark there too), so len(skip_marks) is between n and 2n
            # expired rows, not n. [2026-08-04] `expired_skipped` reads as a
            # ROW count, so count the queue-side marks only (exactly one per
            # skipped row, always written) rather than every mark written.
            expired_rows_this_pass = {
                cand["_sheet_row"] for cand in candidates
                for mark in skip_marks
                if mark["range"] == QUEUE.cell("Posted_Status", cand["_sheet_row"])
            }
            summary["expired_skipped"] = summary.get("expired_skipped", 0) + len(expired_rows_this_pass)
            # `rows` is not refetched mid-wake, so without this the same
            # expired candidates would be re-walked (and re-marked) on every
            # remaining iteration of this loop.
            excluded_rows |= expired_rows_this_pass
        if target is None:
            if posts_this_wake == 0:
                summary["skipped_reason"] = "no FRESH approved rows (expired ones marked)"
            break

        sheet_row = target["_sheet_row"]
        try:
            social_id, count_before = resolve_social_id(target["Post_URL"], account_id)
            sheets.update_values(QUEUE.cell("Posted_Status", sheet_row), [[PS_POSTING]])  # sentinel
            comment_id = post_comment(social_id, account_id, target["Generated_Comment"])
            # Fresh timestamp per post [2026-08-04]: `now` is frozen at wake
            # start and stays that way for the gate checks and the rolling-
            # hour count above (mid-wake re-gating is not wanted -- see the
            # comment on the rolling-hour check) -- but every post in a wake
            # was previously stamped with that SAME frozen `now`, which made
            # MAX_POSTS_PER_HOUR's counting worthless within a single wake
            # (every post this wake would look simultaneous instead of
            # spread across however long the wake actually took to run).
            post_now = now_et()
            _, count_after = resolve_social_id(target["Post_URL"], account_id)
            if count_after <= count_before:
                fail_stamp = now_et().isoformat(timespec="seconds")
                sheets.update_values(
                    QUEUE.span("Posted_Status", "Posted_At", sheet_row),
                    [[PS_FAILED_PREFIX + "unverified (counter did not increment)", fail_stamp]],
                )
                config_mod.trip_breaker("B3", f"Queue_ID {target['Queue_ID']}: 201 returned but comment_counter did not increment")
                summary["failures"] = 1
                break  # breaker just tripped -- `cfg` is stale in-memory and
                # would not see it, so the loop must stop itself here.
            stamp = post_now.isoformat(timespec="seconds")
            sheets.update_values(QUEUE.span("Posted_Status", "Posted_At", sheet_row), [[PS_POSTED, stamp]])
            sheets.update_values(QUEUE.cell("Posted_Comment_ID", sheet_row), [[comment_id]])
            # Attribution [2026-08-05]: record WHICH account this posted from,
            # on the success path only. A SEPARATE write, not a widened span --
            # Posted_Status/Posted_At are U/V and Posted_By_Account is AC, so a
            # span across them would clobber Sync_Status, Posted_Comment_ID,
            # Date_Added, Closer_Move and Human_Review_Notes on the way past.
            sheets.update_values(QUEUE.cell("Posted_By_Account", sheet_row), [[account_id]])
            _set_actioned(target["Post_URL"])
            _append_engagement_log(target, post_now, account_id)
            posted_stamps.append(post_now)
            lo, hi = cfg.spacing_minutes
            gap = max(random.randint(lo, hi), MIN_GAP_HARD_FLOOR_MIN)
            # Catch-up anchor [2026-08-03]: anchor from the PREVIOUS schedule
            # (npnb), not `now`, whenever that previous schedule is still
            # inside today's posting window. On schedule, npnb is already in
            # the future or None/today-ish, so this is a no-op vs anchoring on
            # `now`. Behind schedule (npnb <= now, which is why we're in this
            # loop at all), anchoring on npnb rather than `now` keeps the
            # accumulated gaps from a run of dropped wakes stacking up so the
            # NEXT wake still looks "due" until the schedule is caught up,
            # instead of every wake silently resetting the clock to `now` and
            # permanently forfeiting the missed slots.
            #
            # The clamp to window_start is required, not cosmetic: if npnb is
            # STALE (e.g. from days ago, because the pipeline was paused or
            # every wake in between failed the earlier gates), anchoring on it
            # unclamped would make the gap arithmetic think we are days behind
            # schedule -- `now` would look "due" for many more gap-widths than
            # actually elapsed today, and a single wake could burn straight
            # through daily_post_cap in one burst instead of pacing across the
            # rest of today's window. Clamping the anchor to max(npnb,
            # window_start) means a stale npnb behaves as "on schedule from
            # window start today", which is the correct fallback: caught up,
            # not catastrophically behind.
            anchor = npnb if (npnb is not None and npnb >= window_start) else now
            npnb = anchor + timedelta(minutes=gap)
            config_mod.set_value("next_post_not_before", npnb.isoformat())
            posts_this_wake += 1
            posted_ids.append(str(target["Queue_ID"]))
            excluded_rows.add(sheet_row)
        except Exception as exc:  # noqa: BLE001 - every failure becomes sheet state
            # Posted_At on the failure path too [2026-08-04]: previously this
            # wrote ONLY Posted_Status, leaving Posted_At blank on every
            # Failed: row. That made _consecutive_failures's sort key ("" for
            # every failure) sort BEFORE every real Posted_At timestamp, so
            # reversed() always started at the most recent SUCCESS instead of
            # the most recent attempt -- B2 could never trip on a live queue
            # (see _consecutive_failures's docstring). A real timestamp here
            # makes that sort chronological again.
            #
            # Posted_By_Account is deliberately NOT written here [2026-08-05].
            # Attribution is a fact about a post that HAPPENED; a failed attempt
            # has no account to attribute to, and stamping one would make the
            # column read as "this account posted here" on a row where nothing
            # landed. The account that attempted is already recoverable from the
            # Failed: detail and the Actions log.
            fail_stamp = now_et().isoformat(timespec="seconds")
            sheets.update_values(
                QUEUE.span("Posted_Status", "Posted_At", sheet_row),
                [[PS_FAILED_PREFIX + str(exc)[:200], fail_stamp]],
            )
            summary["failures"] = 1
            summary["error"] = str(exc)
            break  # stop the wake on the first failure; do not attempt
            # further posts even if capacity/schedule would otherwise allow
            # more -- the summary above still reflects whatever posted
            # successfully before this failure.

    summary["posted"] = posts_this_wake
    if posted_ids:
        summary["queue_id"] = ",".join(posted_ids)
    return summary
