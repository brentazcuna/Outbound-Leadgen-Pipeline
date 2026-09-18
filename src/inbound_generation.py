"""Inbound Stage 3: reply-time generation surface + writeback (wayfinder #168).
Also Inbound Stage 6: DM-generation surface + writeback (wayfinder #179),
added alongside the reply path in this same module -- see `run_dm` below.

DRAFTS ONLY. This module must never post, never call Unipile, and never
touch the frozen legacy 15 columns of the Engagement Log or any
Comment_Review_Queue posting cell. The reply path writes exactly 3 cells per
row, BY POSITION: Strategy_Note (22), Reply_Draft (23), Connection_Draft
(26). The DM path writes exactly 1 cell per row, BY POSITION: DM_Draft (30).
Every draft is human-gated downstream; nothing this module writes sends on
its own.

SCOPE, DECIDED, DO NOT WIDEN: the reply path is reply + connection-request
DRAFTING only, unchanged since #168. The DM path is DM DRAFTING only, gated
on a connection-acceptance signal (#177's `run_acceptance_watch`) rather than
a reply capture -- it never posts, never sends, and never writes any column
but DM_Draft. #166's REUSE-vs-SIBLING design put the DM surface on its own
prompt (`prompts/inbound_dm_system.md`) precisely so this stage's strategy
could live in one place without disturbing the reply prompt.

Shape: mirror generation.py's REUSE-surface pattern (same rubric embed, same
byte-identical system prompt across the whole batch so the cache hits) and
detection.py's split of PURE helpers from an I/O orchestrator, plus its
fail-soft-per-row discipline -- one row's bad completion or malformed JSON
must not cost every other row's draft this wake.

WHAT IT DOES, per wake:
  1. Read the Engagement Log once, and derive `eligible_rows`: a captured
     author reply (detection's output, #170) with both draft cells still
     blank -- the row-state gate that makes this IDEMPOTENT. A row already
     drafted is never regenerated, even if a human has since started editing
     the drafts by hand.
  2. Build the two context indexes ONCE (Scored Posts for Post_Text/
     Author_Headline, the queue for our own posted comment, falling back to
     the Log's own Comment_Final) -- the Engagement Log row itself carries
     neither the author's original post text nor our comment, only what
     detection captured about their reply.
  3. Build the system prompt ONCE, from the SAME rubric embed generation.py
     uses -- byte-identical across the whole batch, so the prompt cache
     actually hits (per-row context lives only in the user message).
  4. Per eligible row with resolvable context, one `complete_json` call
     returning `{strategy_note, reply_draft, connection_draft}`. A row whose
     context cannot be resolved (no Post_Text on file) is skipped and
     counted, never guessed at. A row whose completion raises is caught,
     recorded, and the loop continues.
  5. NO-DASH DETECT-AND-FLAG (#166/#168): `reply_draft`/`connection_draft`
     containing an em or en dash are flagged in the summary. REPORT ONLY --
     no auto-rewrite, no retry, the row still writes. This is a NEW,
     inbound-only rule; the comment pipeline itself lifted its own dash ban
     at P59 (mechanical_checks.count_dash_separators measures, never gates),
     so this is deliberately a separate, narrower check rather than a reuse
     of that one -- "no dash at all" and "moderate use is fine" are two
     different rules that happen to share a glyph.
  6. One batched write for the whole batch's drafts, by position, nothing
     else. One alert (never a latch, never a breaker) if any row errored.

FAIL-SOFT PER ROW, same contract as detection.py: a single row's API call
raising is caught, recorded in summary["errors"], and the loop continues. A
TOP-LEVEL failure (schema drift, a Sheets outage on the bulk reads, a missing
ANTHROPIC_API_KEY) is NOT caught here and propagates -- see main.py's
generate_replies() docstring for why that one case stays loud.

WHAT run_dm DOES, per wake -- the same shape as `run` above, one signal and
one output column narrower:
  1. Read the Engagement Log once (the SAME read `run` performs; `generate_
     replies()` in main.py calls both passes in one wake) and derive
     `dm_eligible_rows`: a captured connection acceptance (#177's `run_
     acceptance_watch`) with DM_Draft still blank -- the row-state gate that
     makes this IDEMPOTENT the same way the reply gate is.
  2. Reuse the SAME two context indexes `run` builds (Scored Posts, the
     queue) -- the DM needs the identical author/post/our-comment context
     the reply does, so `_scored_context_index`, `_queue_comment_index` and
     `_row_context` are shared, not duplicated.
  3. Build the DM system prompt ONCE, from the SAME rubric embed, substituted
     into `prompts/inbound_dm_system.md` instead of the reply prompt.
  4. Per eligible row with resolvable context, one `complete_json` call
     returning `{dm_draft}`. Same skip/error accounting as `run`.
  5. Same NO-DASH DETECT-AND-FLAG rule, applied to `dm_draft`.
  6. One batched write of exactly ONE cell per row (DM_Draft, 30) -- never
     DM_Status or DM_Sent_Date, which are downstream-of-send columns this
     drafting stage has no business touching. One alert if any row errored,
     same fail-soft contract as `run`."""
from __future__ import annotations

import re
from pathlib import Path

from . import denylist as denylist_mod
from . import run_log
from . import sheets
from .claude_api import complete_json
from .core import (
    BANNED_DASH_RE,
    QUEUE,
    SCORED,
    normalize_url,
    rows_to_dicts,
)
from .generation import RUBRIC_PATH, _rubric_for_model

REPLY_SYSTEM_PATH = Path(__file__).parent.parent / "prompts" / "inbound_reply_system.md"
DM_SYSTEM_PATH = Path(__file__).parent.parent / "prompts" / "inbound_dm_system.md"

# En dash / em dash only -- the plain hyphen is untouched, deliberately. This
# is a "read as hand-typed" rule (#166, Brent 2026-08-14), not the comment
# pipeline's own P59 dash-as-separator measurement
# (mechanical_checks.count_dash_separators), which counts a much wider glyph
# range including the plain hyphen used as a clause separator and never
# gates. Conflating the two would either under-flag (missing hyphen-only
# separators the rubric explicitly allows in moderation) or over-flag
# (banning ordinary hyphenated words) -- neither is the rule asked for. The
# glyph set is shared with the comment surface's rule 5 via core.BANNED_DASH_RE
# so the two report-only checks cannot drift.


def eligible_rows(eng_rows: list[dict]) -> list[dict]:
    """PURE. Engagement Log rows this stage should draft for, each carrying
    its 1-based sheet row as `_sheet_row` (same convention as
    generation.read_eligible).

    Three gates, all must hold:
      - Lead_ID non-blank -- a real row, not a blank tail inside the read
        range (same guard detection.run applies).
      - Author_Reply_ID non-blank -- detection (#170) captured an author
        reply; that capture IS this stage's input signal. A row with no
        captured reply has nothing to draft against.
      - Strategy_Note AND Reply_Draft both blank -- the row-state gate.
        IDEMPOTENT, first-generation-only: a row already drafted (even if a
        human has since started editing it) is never regenerated and never
        silently overwritten. Checking both cells, not one, means a row
        cleared for a redraft has to be cleared honestly on both."""
    out: list[dict] = []
    for i, row in enumerate(eng_rows):
        sheet_row = i + 2
        if not str(row.get("Lead_ID", "")).strip():
            continue
        if not str(row.get("Author_Reply_ID", "")).strip():
            continue
        if str(row.get("Strategy_Note", "")).strip() or str(row.get("Reply_Draft", "")).strip():
            continue  # already drafted -- idempotent, first generation only
        out.append(dict(row, _sheet_row=sheet_row))
    return out


def _scored_context_index() -> dict[str, dict]:
    """One read of Scored Posts' Post_URL/Post_Text/Author_Headline,
    parallel-column fetch (same idiom as detection._queue_join_index),
    indexed by normalize_url.

    TIE-BREAK: if more than one Scored Posts row normalizes to the same
    Post_URL, the first one carrying a non-blank Post_Text wins, and a
    blank-Post_Text row never overwrites an already-found one -- same shape
    as detection._queue_join_index's comment_id tie-break, applied to the
    field this join actually needs."""
    ranges = sheets.batch_get_values([
        SCORED.col("Post_URL"),
        SCORED.col("Post_Text"),
        SCORED.col("Author_Headline"),
    ])
    urls, texts, heads = (ranges + [[], [], []])[:3]
    index: dict[str, dict] = {}
    for i, url_row in enumerate(urls):
        url = url_row[0] if url_row else ""
        if not url:
            continue
        text = texts[i][0] if i < len(texts) and texts[i] else ""
        head = heads[i][0] if i < len(heads) and heads[i] else ""
        key = normalize_url(url)
        existing = index.get(key)
        if existing is None or (not existing["post_text"].strip() and text.strip()):
            index[key] = {"post_text": text, "author_headline": head}
    return index


def _queue_comment_index() -> dict[str, str]:
    """One read of the queue's Post_URL/Generated_Comment, indexed by
    normalize_url -- the primary source for "our posted comment" (the
    Engagement Log's own Comment_Final is the fallback, applied by the
    caller). Same tie-break shape as `_scored_context_index`: the first
    non-blank Generated_Comment for a given URL wins."""
    ranges = sheets.batch_get_values([QUEUE.col("Post_URL"), QUEUE.col("Generated_Comment")])
    urls, comments = (ranges + [[], []])[:2]
    index: dict[str, str] = {}
    for i, url_row in enumerate(urls):
        url = url_row[0] if url_row else ""
        if not url:
            continue
        comment = comments[i][0] if i < len(comments) and comments[i] else ""
        key = normalize_url(url)
        existing = index.get(key)
        if existing is None or (not existing.strip() and comment.strip()):
            index[key] = comment
    return index


def _row_context(row: dict, scored_index: dict[str, dict],
                  queue_index: dict[str, str]) -> dict | None:
    """PURE. Resolves one Engagement Log row's generation context, or None
    when it cannot be drafted at all: no Post_Text on file means no post to
    respond to, and the caller counts that as skipped_no_context rather than
    guessing.

    our_comment: the queue's Generated_Comment, falling back to the Log
    row's own Comment_Final when the queue side is absent or blank -- the
    queue is the primary source (it is what was actually posted, verbatim),
    the Log's Comment_Final is what generation originally drafted and is
    close enough when the queue join comes up empty."""
    key = normalize_url(row.get("Post_URL", ""))
    scored = scored_index.get(key) or {}
    post_text = scored.get("post_text", "")
    if not post_text.strip():
        return None
    our_comment = queue_index.get(key, "") or row.get("Comment_Final", "")
    return {
        "post_text": post_text,
        "author_headline": scored.get("author_headline", ""),
        "our_comment": our_comment,
    }


def _has_banned_dash(text: str) -> bool:
    """PURE: does this draft contain an em or en dash (see core.BANNED_DASH_RE)?
    Report-only signal -- the caller flags, never rewrites or retries."""
    return bool(BANNED_DASH_RE.search(text or ""))


def _build_user_message(row: dict, ctx: dict) -> str:
    """PURE: the per-row user message. System stays constant across the
    whole batch (cache hit); everything that varies by row lives here."""
    return (
        "Draft a reply to this author's response to our comment, per the "
        'rubric. Return JSON: {"strategy_note": "...", "reply_draft": "...", '
        '"connection_draft": "..."}\n\n'
        f"Author_Name: {row.get('Author_Name', '')}\n"
        f"Author_Headline: {ctx['author_headline']}\n"
        f"Author_Network_Distance: {row.get('Author_Network_Distance', '')}\n"
        f"Original Post_Text: {ctx['post_text']}\n"
        f"Our_Comment: {ctx['our_comment']}\n"
        f"Author_Reply_Text: {row.get('Author_Reply_Text', '')}\n"
    )


def _parse_reply_result(result) -> tuple[str, str, str]:
    """PURE: defensive parse of the model's JSON into
    (strategy_note, reply_draft, connection_draft), every field coerced to a
    stripped str, missing/non-str/non-dict -> "". Mirrors
    detection.capture_fields' defensiveness: a malformed reply must degrade
    to blank cells, never crash the row."""
    if not isinstance(result, dict):
        return "", "", ""

    def _s(v) -> str:
        return v.strip() if isinstance(v, str) else ""

    return (_s(result.get("strategy_note")), _s(result.get("reply_draft")),
            _s(result.get("connection_draft")))


def _plan_writes(entries: list[dict], eng_schema) -> list[dict]:
    """PURE: batch_update_values payload writing EXACTLY the three draft
    cells per entry, BY POSITION resolved from `eng_schema` -- the LIVE-
    header Schema `run()` loaded this wake via sheets.load_engagement_schema
    (issue #201, 2026-08-15), NOT the module-level static core.ENGAGEMENT --
    and nothing else: never Reply_Status, Reply_Sent_Date, Connection_Status,
    Connection_Request_Sent_Date, or any other Engagement Log column.

    Strategy_Note and Reply_Draft are adjacent in the frozen 32-name layout
    (positions 22/23), so one span write covers both; Connection_Draft (26)
    is not adjacent to either -- Reply_Status (24) and Reply_Sent_Date (25)
    sit between -- so it is a separate single-cell write per entry. Their
    PHYSICAL columns today are whatever `eng_schema` resolves those three
    names to.

    ISSUE #205 (2026-08-15, OBSERVED LIVE, no longer hypothetical): a human
    column inserted anywhere before this span, between `eng_schema` being
    snapshotted at the top of `run()` and this function's output actually
    reaching the sheet, shifts every position this Schema resolves after the
    insertion point -- 6 Engagement Log rows shipped with Strategy_Note/
    Reply_Draft one physical column left of where the current header said
    they belonged, `Reply_Draft` landing empty. `_plan_writes` itself stays
    PURE and cannot defend against this (it only turns `eng_schema` into A1
    ranges, faithfully); the guard is `run()`'s job -- see the
    `sheets.verify_engagement_schema_fresh` call immediately before this
    function's output is passed to `sheets.batch_update_values`."""
    writes: list[dict] = []
    for e in entries:
        sheet_row = e["row"]["_sheet_row"]
        writes.append({
            "range": eng_schema.span("Strategy_Note", "Reply_Draft", sheet_row),
            "values": [[e["strategy_note"], e["reply_draft"]]],
        })
        writes.append({
            "range": eng_schema.cell("Connection_Draft", sheet_row),
            "values": [[e["connection_draft"]]],
        })
    return writes


def run(cfg) -> dict:
    """I/O orchestrator. `cfg` is accepted for signature parity with
    generation.run/detection.run -- unused today, same reasoning detection.run
    gives for its own unused cfg: no Config gate exists for this stage yet."""
    eng_schema = sheets.load_engagement_schema()
    sheets.verify_schemas(SCORED, QUEUE)

    eng_values = sheets.get_values(eng_schema.all())
    eng_rows = rows_to_dicts(eng_values, list(eng_schema.columns))
    rows = eligible_rows(eng_rows)

    summary = {
        "eligible": len(rows), "generated": 0, "skipped_no_context": 0,
        "dash_flags": [], "errors": [], "embed_note": "",
    }
    if not rows:
        return summary

    scored_index = _scored_context_index()
    queue_index = _queue_comment_index()

    rubric_text, embed_note = _rubric_for_model(RUBRIC_PATH.read_text(encoding="utf-8"))
    summary["embed_note"] = embed_note
    system = REPLY_SYSTEM_PATH.read_text(encoding="utf-8").replace("{{RUBRIC}}", rubric_text)

    entries: list[dict] = []
    for row in rows:
        ctx = _row_context(row, scored_index, queue_index)
        if ctx is None:
            summary["skipped_no_context"] += 1
            continue
        user = _build_user_message(row, ctx)
        try:
            # 2000 matches generation.py's own reply budget: three fields, one
            # of them a 4-part strategy note, must not truncate mid-JSON (a
            # truncated reply raises in complete_json -> the row errors and
            # alerts, so a tight cap would surface as spurious per-row failures).
            result = complete_json(system, user, max_tokens=2000)
        except Exception as exc:  # noqa: BLE001 - fail-soft per row, must never halt the batch
            summary["errors"].append((row["_sheet_row"], f"{type(exc).__name__}: {exc}"))
            continue
        strategy_note, reply_draft, connection_draft = _parse_reply_result(result)
        if _has_banned_dash(reply_draft) or _has_banned_dash(connection_draft):
            summary["dash_flags"].append(row["_sheet_row"])
        entries.append({
            "row": row, "strategy_note": strategy_note,
            "reply_draft": reply_draft, "connection_draft": connection_draft,
        })

    if entries:
        # FAIL-BEFORE-WRITE (issue #205, 2026-08-15): `eng_schema` was
        # snapshotted once at the top of this run(); re-verify it still
        # matches the LIVE header immediately before trusting its resolved
        # column letters for the batched draft write. A human inserting a
        # column into the Engagement Log between that snapshot and this
        # write is exactly the incident that shipped 6 rows' Strategy_Note/
        # Reply_Draft one physical column left of where the current header
        # says they belong. NOT wrapped in the per-row try/except above (that
        # only covers complete_json) -- a drift here is a top-level failure,
        # same as schema drift via verify_schemas, and propagates uncaught;
        # see main.generate_replies' docstring for why that stays loud.
        sheets.verify_engagement_schema_fresh(eng_schema)
        sheets.batch_update_values(_plan_writes(entries, eng_schema))
    summary["generated"] = len(entries)

    if summary["errors"]:
        detail = "\n".join(f"Engagement Log row {r}: {e}" for r, e in summary["errors"])
        run_log.alert(
            f"Reply generation: {len(summary['errors'])} row error(s)",
            detail,
        )

    return summary


def dm_eligible_rows(eng_rows: list[dict],
                     denied: "denylist_mod.Denylist | None" = None) -> list[dict]:
    """PURE. Engagement Log rows Stage 6 should draft a DM for, each carrying
    its 1-based sheet row as `_sheet_row` (same convention as `eligible_rows`
    above and generation.read_eligible).

    `denied` is an optional denylist.Denylist (the Do_Not_Comment list). It is
    the DM path's backstop for the one case the invite-gate cannot catch: a
    person who was ALREADY connected to us before being denylisted still carries
    a Connection_Accepted_Date, so without this check Stage 6 would draft (and
    the sender could send) one DM to them. A denied author is dropped here so no
    DM is ever drafted for them. Default None keeps this byte-identical for
    every existing caller/test.

    Gates, all must hold:
      - not on the Do_Not_Comment denylist (when `denied` is supplied).
      - Lead_ID non-blank -- a real row, not a blank tail inside the read
        range (same guard `eligible_rows` and detection.run apply).
      - Connection_Accepted_Date non-blank -- #177's `run_acceptance_watch`
        captured an accepted connection; that capture IS this stage's input
        signal, the DM equivalent of the reply path's Author_Reply_ID gate.
        A row whose connection was never accepted (or never sent) has no
        signal to draft a DM against.
      - DM_Draft blank -- the row-state gate. IDEMPOTENT, first-generation-
        only: a row already drafted (even if a human has since started
        editing it) is never regenerated and never silently overwritten.
        Unlike the reply gate (which checks two cells), the DM path writes
        only one cell, so one check is the honest equivalent."""
    out: list[dict] = []
    for i, row in enumerate(eng_rows):
        sheet_row = i + 2
        if not str(row.get("Lead_ID", "")).strip():
            continue
        if denied and denied.row_denied(row):
            continue  # Do_Not_Comment denylist -- never DM this author
        if not str(row.get("Connection_Accepted_Date", "")).strip():
            continue
        if str(row.get("DM_Draft", "")).strip():
            continue  # already drafted -- idempotent, first generation only
        out.append(dict(row, _sheet_row=sheet_row))
    return out


def _build_dm_user_message(row: dict, ctx: dict) -> str:
    """PURE: the per-row user message for the DM pass. Same context fields
    as `_build_user_message` above (the DM needs the identical author/post/
    our-comment/their-reply context the reply draft does); system stays
    constant across the whole batch (cache hit)."""
    return (
        "Draft a DM to this author, now a first-degree connection, per the "
        'rubric. Return JSON: {"dm_draft": "..."}\n\n'
        f"Author_Name: {row.get('Author_Name', '')}\n"
        f"Author_Headline: {ctx['author_headline']}\n"
        f"Author_Network_Distance: {row.get('Author_Network_Distance', '')}\n"
        f"Original Post_Text: {ctx['post_text']}\n"
        f"Our_Comment: {ctx['our_comment']}\n"
        f"Author_Reply_Text: {row.get('Author_Reply_Text', '')}\n"
    )


def _parse_dm_result(result) -> str:
    """PURE: defensive parse of the model's JSON into a single dm_draft str,
    coerced and stripped, missing/non-str/non-dict -> "". Mirrors
    `_parse_reply_result`'s defensiveness, narrowed to the DM path's one
    field: a malformed reply must degrade to a blank cell, never crash the
    row."""
    if not isinstance(result, dict):
        return ""
    v = result.get("dm_draft")
    return v.strip() if isinstance(v, str) else ""


def _plan_dm_writes(entries: list[dict], eng_schema) -> list[dict]:
    """PURE: batch_update_values payload writing EXACTLY the one DM_Draft
    cell per entry, BY POSITION resolved from `eng_schema` (the LIVE-header
    Schema `run_dm()` loaded this wake -- see `_plan_writes`'s docstring),
    and nothing else -- never DM_Status, DM_Sent_Date, or any other
    Engagement Log column. Unlike `_plan_writes` above (three fields across
    two writes, one a two-column span), the DM path drafts a single field,
    so one single-cell write per entry is the whole payload."""
    writes: list[dict] = []
    for e in entries:
        sheet_row = e["row"]["_sheet_row"]
        writes.append({
            "range": eng_schema.cell("DM_Draft", sheet_row),
            "values": [[e["dm_draft"]]],
        })
    return writes


def run_dm(cfg) -> dict:
    """I/O orchestrator for Inbound Stage 6 (#179). `cfg` is accepted for
    signature parity with `run`/generation.run/detection.run -- unused today,
    same reasoning `run` gives for its own unused cfg: no Config gate exists
    for this stage yet."""
    eng_schema = sheets.load_engagement_schema()
    sheets.verify_schemas(SCORED, QUEUE)

    eng_values = sheets.get_values(eng_schema.all())
    eng_rows = rows_to_dicts(eng_values, list(eng_schema.columns))
    # Do_Not_Comment denylist -- fail-open to EMPTY (deny nobody) if unreadable,
    # so an unreachable tab never halts DM drafting. Backstops the already-
    # connected case the invite-gate cannot catch (see dm_eligible_rows).
    rows = dm_eligible_rows(eng_rows, denied=denylist_mod.load())

    summary = {
        "eligible": len(rows), "generated": 0, "skipped_no_context": 0,
        "dash_flags": [], "errors": [], "embed_note": "",
    }
    if not rows:
        return summary

    scored_index = _scored_context_index()
    queue_index = _queue_comment_index()

    rubric_text, embed_note = _rubric_for_model(RUBRIC_PATH.read_text(encoding="utf-8"))
    summary["embed_note"] = embed_note
    system = DM_SYSTEM_PATH.read_text(encoding="utf-8").replace("{{RUBRIC}}", rubric_text)

    entries: list[dict] = []
    for row in rows:
        ctx = _row_context(row, scored_index, queue_index)
        if ctx is None:
            summary["skipped_no_context"] += 1
            continue
        user = _build_dm_user_message(row, ctx)
        try:
            # 2000 matches `run`'s own budget -- one field, but the same
            # truncation-must-error-not-truncate reasoning applies: a tight
            # cap would surface as spurious per-row failures rather than a
            # deliberate limit.
            result = complete_json(system, user, max_tokens=2000)
        except Exception as exc:  # noqa: BLE001 - fail-soft per row, must never halt the batch
            summary["errors"].append((row["_sheet_row"], f"{type(exc).__name__}: {exc}"))
            continue
        dm_draft = _parse_dm_result(result)
        if _has_banned_dash(dm_draft):
            summary["dash_flags"].append(row["_sheet_row"])
        entries.append({"row": row, "dm_draft": dm_draft})

    if entries:
        # FAIL-BEFORE-WRITE (issue #205, 2026-08-15) -- see `run`'s own write
        # site above for the full reasoning; same guard, same DM_Draft-only
        # write it protects here.
        sheets.verify_engagement_schema_fresh(eng_schema)
        sheets.batch_update_values(_plan_dm_writes(entries, eng_schema))
    summary["generated"] = len(entries)

    if summary["errors"]:
        detail = "\n".join(f"Engagement Log row {r}: {e}" for r, e in summary["errors"])
        run_log.alert(
            f"DM generation: {len(summary['errors'])} row error(s)",
            detail,
        )

    return summary
