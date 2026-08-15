"""Inbound Stage 4: the reply-detection wake (wayfinder #170).

READ + a NARROW SHEET WRITE. This module must never post, never halt
posting, never touch the frozen legacy 15 columns of the Engagement Log or
any Comment_Review_Queue posting cell. It runs on its own schedule
(detect_replies.yml), independent of the poster wake.

SCOPE: reply detection (below) plus, as of Inbound Stage 5 (wayfinder #177),
a sibling connection-acceptance-watch (`run_acceptance_watch`). The
acceptance-watch was DEFERRED here through Stage 4 because its endpoint
(`GET /users/{identifier}`) was unverified against the live provider; #174's
probe (`probe_connection_shape.py`, `docs/unipile_capability_map.md` §1b)
confirmed the shape -- `is_relationship` is the one solid boolean, so the
watch builds on that alone and nothing else the probe left uncertain.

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
docstring for why that one case is allowed to fail loud. As of issue #205
(2026-08-15), a MID-WAKE Engagement Log header drift is the same kind of
top-level failure even though it is only discoverable per-row: the per-row
try/except below special-cases core.SchemaDriftError (raised by
sheets.verify_engagement_schema_fresh, called immediately before the capture
write) and re-raises it rather than recording it as an ordinary row error --
a drifted schema is unsafe to keep resolving MORE writes from this wake."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from . import run_log
from . import sheets
from . import unipile
from .core import (
    ET,
    QUEUE,
    SchemaDriftError,
    normalize_url,
    now_et,
    rows_to_dicts,
)

HORIZON_DAYS = 14
ACCEPT_HORIZON_DAYS = 28


def is_expired(posted_at: str, now: datetime, horizon_days: int = HORIZON_DAYS) -> bool:
    """PURE. True when `now` is more than `horizon_days` after `posted_at`
    (default HORIZON_DAYS, the reply-watch horizon -- every existing caller
    keeps its behavior unchanged). The acceptance-watch (below) passes
    `horizon_days=ACCEPT_HORIZON_DAYS` to reuse the exact same parse/boundary
    logic against its own, wider window.

    `posted_at` is whatever text sits in the queue's Posted_At cell -- in
    practice a full ISO-8601 datetime with an offset (poster.py writes
    `post_now.isoformat(timespec="seconds")`), but parsed DEFENSIVELY here
    rather than assumed: a bare ISO date is also accepted (midnight local),
    and anything else -- blank, malformed, a stray human note -- is treated
    as expired. That is a deliberate fail-closed choice for THIS check only:
    a row this function cannot date is a row detection should stop watching
    rather than watch forever, and the caller (run()) treats it as an
    ordinary watch-gate skip, not an error -- it is never alerted per-row.

    BOUNDARY, documented per the spec's requirement: exactly `horizon_days`
    after `posted_at` is NOT yet expired (the gate is `now > posted_at +
    horizon_days`, strictly greater) -- the horizon is inclusive of its own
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
    return now > dt + timedelta(days=horizon_days)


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


# Human-facing formatting for the Engagement Log capture columns (Brent's
# request, 2026-08-15). NOTHING in the codebase branches on either raw value:
# capture_fields stores them and inbound_generation only passes them to the
# model as free-text context, so replacing the raw enum/timestamp with a
# reviewer-friendly string is safe. Both helpers PASS UNRECOGNISED INPUT
# THROUGH UNCHANGED -- a new enum or an unparseable date is never silently lost.
NETWORK_DISTANCE_LABELS = {
    "DISTANCE_1": "1st degree connection",
    "DISTANCE_2": "2nd degree",
    "DISTANCE_3": "Not in your network",
    "OUT_OF_NETWORK": "Not in your network",
}


def friendly_network_distance(raw: str) -> str:
    """PURE. Map a Unipile network_distance enum to its human label. DISTANCE_2
    and _3 drop the word 'connection' on purpose: only a 1st-degree contact is
    actually your connection. Unrecognised values pass through unchanged."""
    return NETWORK_DISTANCE_LABELS.get(raw, raw)


def friendly_reply_date(raw: str) -> str:
    """PURE. Format a Unipile reply timestamp (ISO-8601, typically UTC with a
    trailing 'Z', e.g. '2026-08-05T18:39:57.201Z') as a readable Eastern-time
    string, e.g. 'Wednesday, 5 August 2026, 2:39 PM ET'. ET is this pipeline's
    one timezone (docs/work_in_et...); a naive timestamp is assumed UTC (what
    Unipile stamps). Blank or unparseable input passes through UNCHANGED so a
    new shape is never lost. Built without platform-specific strftime codes
    (%-d/%-I) so it formats identically on Linux CI and a Windows dev box."""
    text = (raw or "").strip()
    if not text:
        return text
    try:
        dt = datetime.fromisoformat(text)  # 3.11+ parses the trailing 'Z'
    except ValueError:
        return text
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    et = dt.astimezone(ET)
    hour12 = et.hour % 12 or 12
    ampm = "AM" if et.hour < 12 else "PM"
    return (f"{et.strftime('%A')}, {et.day} {et.strftime('%B')} {et.year}, "
            f"{hour12}:{et.minute:02d} {ampm} ET")


def capture_fields(reply: dict) -> dict:
    """PURE. Pulls the 4 capture-column values off one matched reply, coerced
    to str, missing/None -> "". `network_distance` sits one level down, under
    `author_details` (live shape, #160). Network distance and reply date are
    stored as human-facing labels (friendly_network_distance /
    friendly_reply_date), not the raw enum/ISO timestamp."""
    def _s(v) -> str:
        return str(v) if v not in (None, "") else ""

    details = reply.get("author_details")
    network_distance = details.get("network_distance") if isinstance(details, dict) else None
    return {
        "Author_Reply_ID": _s(reply.get("id")),
        "Author_Reply_Text": _s(reply.get("text")),
        "Author_Reply_Date": friendly_reply_date(_s(reply.get("date"))),
        "Author_Network_Distance": friendly_network_distance(_s(network_distance)),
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
    eng_schema = sheets.load_engagement_schema()
    sheets.verify_schemas(QUEUE)

    eng_values = sheets.get_values(eng_schema.all())
    eng_rows = rows_to_dicts(eng_values, list(eng_schema.columns))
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
            # FAIL-BEFORE-WRITE (issue #205, 2026-08-15): `eng_schema` was
            # snapshotted once at the top of this run(); re-verify it still
            # matches the LIVE header immediately before trusting its
            # resolved column letters. A human inserting a column into the
            # Engagement Log between that snapshot and this write is exactly
            # the incident that shipped 6 rows' captured fields one physical
            # column left of where the current header says they belong.
            sheets.verify_engagement_schema_fresh(eng_schema)
            sheets.update_values(
                eng_schema.span("Author_Reply_ID", "Author_Network_Distance", sheet_row),
                [[fields["Author_Reply_ID"], fields["Author_Reply_Text"],
                  fields["Author_Reply_Date"], fields["Author_Network_Distance"]]],
            )
            summary["captured"] += 1
        except SchemaDriftError:
            # NOT a per-row failure: a drifted schema is unsafe to keep
            # resolving MORE writes from this wake, so this must abort the
            # whole run rather than become one more line in summary["errors"]
            # -- see main.detect's docstring for how the abort surfaces.
            raise
        except Exception as exc:  # noqa: BLE001 - fail-soft per row, must never halt posting
            summary["errors"].append((sheet_row, f"{type(exc).__name__}: {exc}"))

    if summary["errors"]:
        detail = "\n".join(f"Engagement Log row {r}: {e}" for r, e in summary["errors"])
        run_log.alert(
            f"Reply detection: {len(summary['errors'])} row error(s)",
            detail,
        )

    return summary


def is_accepted(user_body: dict) -> bool:
    """PURE. True only when `user_body` is a dict and its `is_relationship`
    field reads exactly `True`. STRICT `is True`, not a truthy check -- #174's
    probe confirmed `is_relationship` as a real boolean field on the live
    provider, but nothing else about this endpoint's shape is confirmed, so
    this stays defensive: any non-boolean-True value (missing, `False`, `1`,
    a string) reads as "not yet accepted" rather than being coerced."""
    return isinstance(user_body, dict) and user_body.get("is_relationship") is True


def accepted_date(user_body: dict, now: datetime) -> str:
    """PURE. The value to write into `Connection_Accepted_Date` once
    `is_accepted` is True. Per #174's residual (the field's exact live
    behavior is inferred, not spec-confirmed): prefer the provider's own
    `connected_at` when it is a non-blank string, else fall back to stamping
    this run's own clock (`now`, already tz-aware ET -- see `now_et()`) so
    the row still records SOMETHING rather than staying blank on a positive
    match. `now.isoformat(timespec="seconds")` matches the format every other
    timestamp in this pipeline is written in (poster.py's own convention)."""
    if isinstance(user_body, dict):
        candidate = user_body.get("connected_at")
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    return now.isoformat(timespec="seconds")


def run_acceptance_watch(cfg) -> dict:
    """I/O orchestrator, sibling to `run()` above (Inbound Stage 5, wayfinder
    #177). READ + a NARROW SHEET WRITE, same discipline as `run()`: never
    posts, never halts posting, never touches the frozen legacy 15 columns or
    any Comment_Review_Queue posting cell, no latch, no breaker. `cfg` is
    accepted for signature parity with `run()`/poster.run/generation.run --
    unused today, same reasoning as `run()`'s own docstring.

    Needs only the Engagement Log -- unlike `run()`, no queue join, because
    the owning account (`Posted_By_Account`) and the row's own
    `Connection_Request_Sent_Date` already live on the Log row itself.

    WATCH-GATE, in order, every failure a silent skip (never raised):
      1. blank Lead_ID -> blank row inside the read range, skip.
      2. blank Posted_By_Account -> skipped_no_account (fail-closed: the API
         call needs an account_id, and there is no owning account to read as).
      3. Connection_Accepted_Date already non-blank -> dedup, skip (already
         recorded, never re-checked).
      4. blank Connection_Request_Sent_Date -> skipped_not_sent (nothing sent
         yet, so nothing to watch for).
      5. blank Author_Provider_ID -> skipped_no_provider (GET /users needs
         the id; this endpoint has no name-match fallback the way reply
         detection does).
      6. `is_expired(..., horizon_days=ACCEPT_HORIZON_DAYS)` on
         Connection_Request_Sent_Date -> past the acceptance-watch window,
         skip (read-only, safe to give up watching).

    For each row that clears the gate: one UnipileClient.get_user call,
    wrapped in its own try/except -- a single bad call (404, malformed body,
    a transient Unipile error) is caught, recorded, and the loop continues,
    exactly like `run()`'s per-row failure handling. On `is_accepted`, write
    exactly the single `Connection_Accepted_Date` cell and nothing else.
    Errors accumulated this way are reported in ONE alert naming the count,
    same shape as `run()`; a top-level failure (schema drift via
    verify_schemas, a Sheets outage on the one bulk read) is NOT caught here
    and propagates -- see main.detect's docstring for why that case stays
    loud."""
    now = now_et()
    eng_schema = sheets.load_engagement_schema()

    eng_values = sheets.get_values(eng_schema.all())
    eng_rows = rows_to_dicts(eng_values, list(eng_schema.columns))

    summary = {
        "watched": 0, "accepted": 0,
        "skipped_no_account": 0, "skipped_no_provider": 0, "skipped_not_sent": 0,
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

        if str(row.get("Connection_Accepted_Date", "")).strip():
            continue  # already accepted -- dedup, done

        sent_at = str(row.get("Connection_Request_Sent_Date", "")).strip()
        if not sent_at:
            summary["skipped_not_sent"] += 1
            continue

        author_provider_id = str(row.get("Author_Provider_ID", "")).strip()
        if not author_provider_id:
            summary["skipped_no_provider"] += 1
            continue

        if is_expired(sent_at, now, horizon_days=ACCEPT_HORIZON_DAYS):
            continue  # past the acceptance-watch horizon; read-only, safe to skip

        summary["watched"] += 1
        try:
            client = unipile.UnipileClient(posted_by_account)
            user = client.get_user(author_provider_id)
            if not is_accepted(user):
                continue  # watched, not yet accepted
            sheets.update_values(
                eng_schema.cell("Connection_Accepted_Date", sheet_row),
                [[accepted_date(user, now)]],
            )
            summary["accepted"] += 1
        except Exception as exc:  # noqa: BLE001 - fail-soft per row, must never halt posting
            summary["errors"].append((sheet_row, f"{type(exc).__name__}: {exc}"))

    if summary["errors"]:
        detail = "\n".join(f"Engagement Log row {r}: {e}" for r, e in summary["errors"])
        run_log.alert(
            f"Connection-acceptance watch: {len(summary['errors'])} row error(s)",
            detail,
        )

    return summary
