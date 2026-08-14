"""Inbound Stage 4: the reply-detection wake (wayfinder #170).

READ + a NARROW SHEET WRITE. This module must never post, never halt
posting, never touch the frozen legacy 15 columns of the Engagement Log or
any Comment_Review_Queue posting cell. It runs on its own schedule
(detect_replies.yml), independent of the poster wake.

SCOPE, DECIDED, DO NOT WIDEN: reply detection only. The connection-
acceptance-watch (`Connection_Accepted_Date`) read is DEFERRED -- its
endpoint is unverified against the live provider (open fog per wayfinder
#170's scope decision). `Connection_Accepted_Date` stays blank/human-filled;
nothing here calls an acceptance/invitation endpoint.

Shape: mirror poster.run's split of PURE helpers (unit-testable, no I/O)
from an I/O orchestrator, same discipline as pacing/ledger/limits.

WHAT IT DOES, per wake:
  1. Read the Engagement Log (all inbound rows) and the queue's join columns
     (Post_URL, Posted_Comment_ID, Posted_At, Posted_By_Account) ONCE.
  2. For each Engagement Log row, apply the WATCH-GATE (see run()) -- every
     failure mode is a silent skip, never raised, because a read-only stage
     skipping a row costs nothing and a row it should not have watched
     costs nothing either.
  3. For each watched row, resolve the post via the OWNING account's
     UnipileClient (only the posting account can read in-thread replies),
     list replies under our own comment, and look for the FIRST reply
     matching the post's author (#159: provider_id match, name fallback).
  4. On a match, write exactly the 4 capture columns
     (Author_Reply_ID..Author_Network_Distance) BY POSITION, one write, and
     nothing else -- not Reply_Date/Current_Status, which are the human/SOC
     lane (#164).

FAIL-SOFT PER ROW. A single row's Unipile call raising (resolve_post,
list_comment_replies, anything) is caught, recorded, and the loop continues
-- this stage must survive one bad post URL, one 404, one malformed reply
shape, without losing every other row's detection this wake. Only errors
accumulated this way are reported (one alert, once, naming the count); no
latch, no breaker, no raise. A TOP-LEVEL failure (schema drift via
verify_schemas, a Sheets outage on the two bulk reads) is NOT caught here
and propagates, exactly like poster.run's header check -- see main.detect's
docstring for why that one case is allowed to fail loud."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from . import run_log
from . import sheets
from . import unipile
from .core import (
    ENGAGEMENT,
    ENGAGEMENT_LOG_COLUMNS,
    ET,
    QUEUE,
    normalize_url,
    now_et,
    rows_to_dicts,
)

HORIZON_DAYS = 14


def is_expired(posted_at: str, now: datetime) -> bool:
    """PURE. True when `now` is more than HORIZON_DAYS after `posted_at`.

    `posted_at` is whatever text sits in the queue's Posted_At cell -- in
    practice a full ISO-8601 datetime with an offset (poster.py writes
    `post_now.isoformat(timespec="seconds")`), but parsed DEFENSIVELY here
    rather than assumed: a bare ISO date is also accepted (midnight local),
    and anything else -- blank, malformed, a stray human note -- is treated
    as expired. That is a deliberate fail-closed choice for THIS check only:
    a row this function cannot date is a row detection should stop watching
    rather than watch forever, and the caller (run()) treats it as an
    ordinary watch-gate skip, not an error -- it is never alerted per-row.

    BOUNDARY, documented per the spec's requirement: exactly HORIZON_DAYS
    after `posted_at` is NOT yet expired (the gate is `now > posted_at +
    HORIZON_DAYS`, strictly greater) -- the horizon is inclusive of its own
    last day, matching how QUEUE.py's own freshness language ("within N
    days") reads elsewhere in this codebase.

    A naive (tz-less) parse is assumed ET -- every timestamp this module
    reads was written by poster.py's now_et(), which is always tz-aware, so
    a naive parse only happens on a hand-typed or otherwise unusual cell,
    and treating it as ET (this pipeline's one timezone, see
    docs/work_in_et...) is the least-surprising assumption available."""
    text = (posted_at or "").strip()
    if not text:
        return True
    dt: datetime | None = None
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        try:
            dt = datetime.combine(date.fromisoformat(text), datetime.min.time())
        except ValueError:
            return True
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ET)
    return now > dt + timedelta(days=HORIZON_DAYS)


def match_author_reply(replies: list[dict], author_provider_id: str, author_name: str) -> dict | None:
    """PURE. Returns the FIRST reply in `replies` whose author matches the
    post's author, or None. Match rule (#159), decided ONCE per call, not
    per-reply:
      - `author_provider_id` non-blank -> exact-equal (str-compare, both
        sides stripped) against `reply["author_details"]["id"]`. This is the
        precise match -- provider ids do not collide across LinkedIn
        identities the way display names can.
      - `author_provider_id` blank -> FALL BACK to name-match:
        case-insensitive, stripped equality of `author_name` against
        `reply["author"]` (the display-name string on the reply). A blank
        `author_name` in this mode can never match anything (an empty
        pattern matching every reply would be worse than matching none).

    Defensive throughout: a non-dict reply, a missing/non-dict
    `author_details`, or a non-string `author` field is simply "does not
    match" for that reply -- never a crash. First match wins, which is the
    first-reply-only dedup #159 specifies."""
    apid = (author_provider_id or "").strip()
    if apid:
        for reply in replies:
            if not isinstance(reply, dict):
                continue
            details = reply.get("author_details")
            rid = details.get("id") if isinstance(details, dict) else None
            if rid is not None and str(rid).strip() == apid:
                return reply
        return None
    aname = (author_name or "").strip().lower()
    if not aname:
        return None
    for reply in replies:
        if not isinstance(reply, dict):
            continue
        ra = reply.get("author")
        if isinstance(ra, str) and ra.strip().lower() == aname:
            return reply
    return None


def capture_fields(reply: dict) -> dict:
    """PURE. Pulls the 4 capture-column values off one matched reply,
    coerced to str, missing/None -> "". `network_distance` sits one level
    down, under `author_details` (live shape, #160)."""
    def _s(v) -> str:
        return str(v) if v not in (None, "") else ""

    details = reply.get("author_details")
    network_distance = details.get("network_distance") if isinstance(details, dict) else None
    return {
        "Author_Reply_ID": _s(reply.get("id")),
        "Author_Reply_Text": _s(reply.get("text")),
        "Author_Reply_Date": _s(reply.get("date")),
        "Author_Network_Distance": _s(network_distance),
    }


def _queue_join_index() -> dict[str, dict]:
    """One read of the queue's join columns, keyed by normalized Post_URL.
    Parallel-column fetch (same idiom as poster._scored_eb_index): four
    single-column ranges in one batch_get_values call, indexed together with
    bounds checks because a Sheets column read can come back shorter than
    its neighbours when trailing rows are blank in that column specifically.

    TIE-BREAK, documented per the spec's requirement: if more than one queue
    row normalizes to the same Post_URL, the one with a non-blank
    Posted_Comment_ID wins -- that is the row that actually posted, and a
    duplicate URL with no evidence is very likely a superseded/expired
    sibling row (see CLAUDE.md's supersede-writer history) that should not
    shadow the real one. Only the FIRST non-blank-comment_id row is kept if
    more than one exists (arbitrary among posted duplicates, which should not
    occur); a blank-comment_id row never overwrites an already-found
    non-blank one."""
    ranges = sheets.batch_get_values([
        QUEUE.col("Post_URL"),
        QUEUE.col("Posted_Comment_ID"),
        QUEUE.col("Posted_At"),
        QUEUE.col("Posted_By_Account"),
    ])
    urls, comment_ids, posted_ats, accounts = (ranges + [[], [], [], []])[:4]
    index: dict[str, dict] = {}
    for i, url_row in enumerate(urls):
        url = url_row[0] if url_row else ""
        if not url:
            continue
        cid = comment_ids[i][0] if i < len(comment_ids) and comment_ids[i] else ""
        pat = posted_ats[i][0] if i < len(posted_ats) and posted_ats[i] else ""
        acct = accounts[i][0] if i < len(accounts) and accounts[i] else ""
        key = normalize_url(url)
        existing = index.get(key)
        if existing is None or (not existing["comment_id"].strip() and cid.strip()):
            index[key] = {"comment_id": cid, "posted_at": pat, "account": acct}
    return index


def run(cfg) -> dict:
    """I/O orchestrator. `cfg` is accepted for signature parity with
    poster.run/generation.run -- unused today, because no Config gate exists
    for this stage (deliberate, per the wayfinder #170 build spec: detection
    is read-only with respect to posting, so it needs no ET-window gate and
    no operator pause of its own)."""
    now = now_et()
    sheets.verify_schemas(ENGAGEMENT, QUEUE)

    eng_values = sheets.get_values(ENGAGEMENT.all())
    eng_rows = rows_to_dicts(eng_values, ENGAGEMENT_LOG_COLUMNS)
    queue_index = _queue_join_index()

    summary = {
        "watched": 0, "captured": 0,
        "skipped_no_account": 0, "skipped_no_join": 0,
        "errors": [],
    }

    for i, row in enumerate(eng_rows):
        sheet_row = i + 2
        if not str(row.get("Lead_ID", "")).strip():
            continue  # blank row inside the read range; nothing to watch

        posted_by_account = str(row.get("Posted_By_Account", "")).strip()
        if not posted_by_account:
            summary["skipped_no_account"] += 1
            continue

        if str(row.get("Author_Reply_ID", "")).strip():
            continue  # already captured -- first-reply-only dedup, done

        joined = queue_index.get(normalize_url(row.get("Post_URL", "")))
        if joined is None or not joined["comment_id"].strip() or not joined["posted_at"].strip():
            summary["skipped_no_join"] += 1
            continue

        if is_expired(joined["posted_at"], now):
            continue  # past the reply-watch horizon; read-only, safe to skip

        summary["watched"] += 1
        try:
            client = unipile.UnipileClient(posted_by_account)
            social_id, _count, _author = client.resolve_post(row.get("Post_URL", ""))
            replies = client.list_comment_replies(social_id, joined["comment_id"])
            reply = match_author_reply(
                replies, row.get("Author_Provider_ID", ""), row.get("Author_Name", ""),
            )
            if reply is None:
                continue  # watched, no author reply yet
            fields = capture_fields(reply)
            sheets.update_values(
                ENGAGEMENT.span("Author_Reply_ID", "Author_Network_Distance", sheet_row),
                [[fields["Author_Reply_ID"], fields["Author_Reply_Text"],
                  fields["Author_Reply_Date"], fields["Author_Network_Distance"]]],
            )
            summary["captured"] += 1
        except Exception as exc:  # noqa: BLE001 - fail-soft per row, must never halt posting
            summary["errors"].append((sheet_row, f"{type(exc).__name__}: {exc}"))

    if summary["errors"]:
        detail = "\n".join(f"Engagement Log row {r}: {e}" for r, e in summary["errors"])
        run_log.alert(
            f"Reply detection: {len(summary['errors'])} row error(s)",
            detail,
        )

    return summary
