"""Stage 6: the poster. Runs on its own schedule (every 30 min inside the
posting window), stateless across wakes: all pacing state lives in Config.

Per wake, at most ONE comment posts:
1. Gate: pipeline_enabled, breaker latch clear, inside ET window, daily cap
   not reached, now >= next_post_not_before.
2. Pick the oldest Approved row with blank Posted_Status. A stale "posting"
   sentinel from a crashed wake alerts and is never blindly retried
   (retrying blind is how the same comment posts twice).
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
7. Draw the next spacing (uniform 50-140 min) and persist next_post_not_before.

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

MIN_GAP_HARD_FLOOR_MIN = 35  # never 2 posts within 35 minutes, whatever the draw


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


def _inside_window(cfg: Config, now: datetime) -> bool:
    start_s, end_s = cfg.posting_window
    start = now.replace(hour=int(start_s[:2]), minute=int(start_s[3:5]), second=0, microsecond=0)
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
    if _posted_today(rows, now) >= cap:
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

    candidates = [
        r for r in rows
        if r["Reviewer_Decision"].strip() == "Approve"
        and r["Sync_Status"].strip() == "Synced"
        and not r["Posted_Status"].strip()
    ]
    if not candidates:
        summary["skipped_reason"] = "no approved unposted rows"
        return summary
    # Phase B freshness guard: mark expired/unverifiable candidates out of
    # candidacy FIRST (durable even if this wake later crashes), then post the
    # oldest fresh one.
    target, skip_marks = _select_fresh_target(candidates, _scored_eb_index(), now.date())
    if skip_marks:
        sheets.batch_update_values(skip_marks)
        summary["expired_skipped"] = len(skip_marks)
    if target is None:
        summary["skipped_reason"] = "no FRESH approved rows (expired ones marked)"
        return summary

    account_id = cfg.unipile_account_id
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
            return summary
        stamp = now.isoformat(timespec="seconds")
        sheets.update_values(QUEUE.span("Posted_Status", "Posted_At", sheet_row), [[PS_POSTED, stamp]])
        sheets.update_values(QUEUE.cell("Posted_Comment_ID", sheet_row), [[comment_id]])
        _set_actioned(target["Post_URL"])
        _append_engagement_log(target, now)
        lo, hi = cfg.spacing_minutes
        gap = max(random.randint(lo, hi), MIN_GAP_HARD_FLOOR_MIN)
        config_mod.set_value("next_post_not_before", (now + timedelta(minutes=gap)).isoformat())
        summary["posted"] = 1
        summary["queue_id"] = target["Queue_ID"]
    except Exception as exc:  # noqa: BLE001 - every failure becomes sheet state
        sheets.update_values(QUEUE.cell("Posted_Status", sheet_row), [[PS_FAILED_PREFIX + str(exc)[:200]]])
        summary["failures"] = 1
        summary["error"] = str(exc)
    return summary
