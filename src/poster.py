"""Stage 6: the poster. Runs on its own schedule (every 15 min inside the
posting window), stateless across wakes: all pacing state lives in Config.

Per wake, up to MAX_POSTS_PER_WAKE comments post (catch-up throughput,
2026-08-03 -- see run()'s loop and the anchor-clamp comment for why):
1. Gate, ONCE at wake start: pipeline_enabled, breaker latch clear, inside ET
   window, verify_schemas, stale sentinel check, daily cap not reached,
   now >= next_post_not_before, B2 (_consecutive_failures).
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
   writer paths are disjoint, so no double-append).
7. Draw the next spacing (uniform min/max_spacing_minutes) and persist
   next_post_not_before, anchored from the previous schedule (not `now`) when
   behind schedule, so a run of dropped wakes catches back up instead of
   permanently forfeiting slots.

The FIRST failure (an exception, or a B3 non-increment) stops the wake
immediately -- no further posts are attempted even if capacity/schedule
would otherwise allow more.

B2: two consecutive Failed posts trip the latch."""
from __future__ import annotations

import os
import random
from datetime import datetime, timedelta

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

MIN_GAP_HARD_FLOOR_MIN = 20  # never 2 posts within 20 minutes, whatever the draw

# Catch-up throughput [2026-08-03]: up to this many posts in a single wake,
# so a run of dropped GitHub Actions wakes can be recovered instead of
# permanently forfeiting slots. See the loop in run() and the anchor-clamp
# comment below for how this interacts with the daily cap and the schedule.
MAX_POSTS_PER_WAKE = 4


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


def _consecutive_failures(rows: list[dict]) -> int:
    attempted = [r for r in rows if r["Posted_Status"].strip() and r["Posted_Status"].strip() != PS_POSTING]
    attempted.sort(key=lambda r: r["Posted_At"] or "")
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
    marking never covers, and the poster picks OLDEST-first — so without this,
    day one of Phase B would post the oldest approved comment onto a weeks-dead
    post ("expired is expired" predates automation and stands). Walk candidates
    oldest-first; any whose post is past Engage_Before — or whose Engage_Before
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

    Returns (first fresh target or None, the batchUpdate payload for the marks)."""
    ordered = sorted(candidates, key=lambda r: int(float(r["Queue_ID"])))
    skip_marks: list[dict] = []
    reason = f"Approved comment expired before posting (swept {today.isoformat()})"
    for cand in ordered:
        url = cand["Post_URL"]
        entry = eb_index.get(normalize_url(url))
        if entry is None:
            aid = extract_activity_id(url)
            entry = eb_index.get(f"aid:{aid}") if aid is not None else None
        eb, scored_row = entry if entry is not None else (None, None)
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


def _append_engagement_log(queue_row: dict, now: datetime) -> None:
    """Direct append (API writes do not fire the simple onEdit trigger).
    Posted text goes to Comment_Final: what posted is final by definition.
    Relationship-tracking columns stay blank for the humans/SOC process."""
    row = {c: "" for c in ENGAGEMENT_LOG_COLUMNS}
    row.update({
        "Lead_ID": _next_lead_id(),
        "Author_Name": queue_row["Author_Name"],
        "Author_LI_URL": "",  # not on the queue schema; joined from Scored Posts below
        "Post_URL": queue_row["Post_URL"],
        "Initial_Engagement_Date": now.date().isoformat(),
        "Comment_Final": queue_row["Generated_Comment"],
        "Current_Status": "Commented (auto)",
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

    while True:
        if posts_this_wake >= MAX_POSTS_PER_WAKE:
            break
        if posted_today_snapshot + posts_this_wake >= cap:
            break
        if npnb is not None and npnb > now:
            # Caught up to schedule (or never behind) -- one post was enough
            # for this wake, stop pacing normally rather than bursting.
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
            summary["expired_skipped"] = summary.get("expired_skipped", 0) + len(skip_marks)
            # `rows` is not refetched mid-wake, so without this the same
            # expired candidates would be re-walked (and re-marked) on every
            # remaining iteration of this loop.
            excluded_rows |= {
                cand["_sheet_row"] for cand in candidates
                for mark in skip_marks
                if mark["range"] == QUEUE.cell("Posted_Status", cand["_sheet_row"])
            }
        if target is None:
            if posts_this_wake == 0:
                summary["skipped_reason"] = "no FRESH approved rows (expired ones marked)"
            break

        sheet_row = target["_sheet_row"]
        try:
            social_id, count_before = resolve_social_id(target["Post_URL"], account_id)
            sheets.update_values(QUEUE.cell("Posted_Status", sheet_row), [[PS_POSTING]])  # sentinel
            comment_id = post_comment(social_id, account_id, target["Generated_Comment"])
            _, count_after = resolve_social_id(target["Post_URL"], account_id)
            if count_after <= count_before:
                sheets.update_values(
                    QUEUE.cell("Posted_Status", sheet_row), [[PS_FAILED_PREFIX + "unverified (counter did not increment)"]]
                )
                config_mod.trip_breaker("B3", f"Queue_ID {target['Queue_ID']}: 201 returned but comment_counter did not increment")
                summary["failures"] = 1
                break  # breaker just tripped -- `cfg` is stale in-memory and
                # would not see it, so the loop must stop itself here.
            stamp = now.isoformat(timespec="seconds")
            sheets.update_values(QUEUE.span("Posted_Status", "Posted_At", sheet_row), [[PS_POSTED, stamp]])
            sheets.update_values(QUEUE.cell("Posted_Comment_ID", sheet_row), [[comment_id]])
            _set_actioned(target["Post_URL"])
            _append_engagement_log(target, now)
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
            sheets.update_values(QUEUE.cell("Posted_Status", sheet_row), [[PS_FAILED_PREFIX + str(exc)[:200]]])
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
