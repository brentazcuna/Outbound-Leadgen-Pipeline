"""Auto-reply (T2) -- posts the drafted V2 replies as THREADED replies.

Mirrors auto_connect: a WORKFLOW that sends, gated + spaced, sending ONLY
plan-verified `Reply_Status="ready"` drafts (the old-draft safeguard), from the
ALLOWED_LIVE_ACCOUNTS testing allowlist, at most one per account per wake, spaced
by next_reply_not_before. Sends via UnipileClient.send_reply -- the T2 probe
(2026-09-09) verified it posts a correctly THREADED reply under our comment.
Logs Reply_Sent_Date + Reply_Status.

NO per-person dedup (unlike connect): a reply is per THREAD, so replying to the
same author on two different posts is two separate, wanted conversations. The
parent for each reply is OUR Posted_Comment_ID (joined from the queue by
Post_URL) -- the top of the thread the author replied in.

Pure selection reuses auto_connect's helpers; the live path adds the reply's own
spacing key and the queue join for parent comment ids.
"""
from __future__ import annotations

import random
from datetime import timedelta

from .auto_connect import (
    _et_date_of,
    is_spaced_out,
    live_allowed,
    order_candidates,
    parse_not_before,
    pick_batch,
)

REPLY_READY_STATUS = "ready"
REPLY_DAILY_CAP = 5

# Reply live-send allowlist -- SEPARATE from auto_connect.ALLOWED_LIVE_ACCOUNTS.
# Brent's testing account AND Derek's real account (eKQKCexvSMGP3V5ss9GbQQ):
# Brent 2026-09-09 "Derek can send [replies], just not the connection yet" -- so
# REPLIES post from both accounts, but connections stay Brent-only (Derek held in
# auto_connect). A reply is lower-stakes than an invite (a public comment vs a
# network request), which is why Derek opens on replies first.
REPLY_ALLOWED_ACCOUNTS = {"rQIliTedRbOpg93c7373TA", "eKQKCexvSMGP3V5ss9GbQQ"}


def is_reply_ready(row: dict) -> bool:
    """PURE. Send this row's reply iff a plan pass stamped Reply_Status="ready"
    (the old-draft safeguard -- a bare non-blank Reply_Draft is NOT enough), the
    draft is non-blank, and Reply_Sent_Date is blank (not already sent). Replies
    carry a link and can be long (they are comments), so -- unlike the connection
    note -- there is no length cap here."""
    if str(row.get("Reply_Status", "")).strip().lower() != REPLY_READY_STATUS:
        return False
    if str(row.get("Reply_Sent_Date", "")).strip():
        return False
    return bool(str(row.get("Reply_Draft", "")).strip())


def already_replied(thread_replies, author_provider_id: str) -> bool:
    """PURE. True when we must NOT auto-post a reply because the thread under our
    comment already has a reply from someone OTHER than the post author -- i.e.
    we (or Derek/Brent) already replied by hand, or a third party jumped in.
    Prevents a duplicate reply on top of a manual one, without any manual checking.

    Fail-CLOSED: any reply whose author is not clearly the post author
    (`author_provider_id`), any reply with a missing/odd author id, and a blank
    `author_provider_id` (we cannot tell who the author is) all return True ->
    skip. Only when EVERY thread reply is clearly the post author's (or there are
    none) does it return False = safe to auto-post. Uses only what we already
    hold: the thread (list_comment_replies, live-verified shape #160) and the
    row's Author_Provider_ID -- no need to resolve our own account identity."""
    apid = (author_provider_id or "").strip()
    if not apid:
        return True
    for reply in thread_replies or []:
        if not isinstance(reply, dict):
            return True
        details = reply.get("author_details")
        rid = details.get("id") if isinstance(details, dict) else None
        if rid is None or str(rid).strip() != apid:
            return True
    return False


def next_reply_key(account_id: str) -> str:
    """PURE. Config key for an account's next-reply-not-before stamp -- separate
    from posting (next_post_not_before) and connecting (next_connect_not_before)
    so all three pace independently."""
    return f"next_reply_not_before:{account_id}"


def sent_reply_today_by_account(rows, today) -> dict:
    """PURE. Per-account count of replies already SENT today (ET), from
    Reply_Sent_Date stamps -- the daily-cap input. Same shape as
    auto_connect.sent_today_by_account, reading the reply column."""
    counts: dict = {}
    for row in rows:
        d = _et_date_of(str(row.get("Reply_Sent_Date", "")).strip())
        if d is not None and d == today:
            acct = str(row.get("Posted_By_Account", "")).strip()
            counts[acct] = counts.get(acct, 0) + 1
    return counts


def select(rows, today, daily_cap: int = REPLY_DAILY_CAP) -> dict:
    """PURE. The reply selection: ready rows -> ordered -> per-account daily cap.
    No dedup (replies are per-thread). `today` is the current ET date."""
    candidates = [r for r in rows if is_reply_ready(r)]
    ordered = order_candidates(candidates)  # input order until a rank exists
    sent_today = sent_reply_today_by_account(rows, today)
    picks = pick_batch(ordered, sent_today, daily_cap=daily_cap)
    return {"ready_candidates": len(candidates), "sent_today": sent_today, "picks": picks}


def run(cfg=None, *, dry_run: bool = True, daily_cap: int = REPLY_DAILY_CAP) -> dict:
    """I/O orchestrator. DRY-RUN logs what it would post; live (dry_run=False)
    posts, gated by TWO fail-closed checks -- `cfg.autosend_reply` (default FALSE)
    and the ALLOWED_LIVE_ACCOUNTS allowlist -- with the reply's own spacing
    (<=1/account/wake + next_reply_not_before). Fail-soft per pick."""
    from . import config as _config_mod, run_log, sheets
    from .core import QUEUE, normalize_url, now_et, rows_to_dicts
    from .unipile import UnipileClient

    eng_schema = sheets.load_engagement_schema()
    rows = rows_to_dicts(sheets.get_values(eng_schema.all()), list(eng_schema.columns))
    for i, r in enumerate(rows):
        r["_sheet_row"] = i + 2

    now = now_et()
    sel = select(rows, now.date(), daily_cap=daily_cap)
    picks = sel["picks"]

    if dry_run:
        print(f"DRY-RUN auto-reply: {sel['ready_candidates']} ready, "
              f"sent_today={sel['sent_today']}, would send {len(picks)} "
              f"(cap {daily_cap}/account/ET-day):")
        for p in picks:
            print(f"  row {p['_sheet_row']} {p.get('Author_Name','')!r} "
                  f"acct={p.get('Posted_By_Account','')} "
                  f"draft={len(str(p.get('Reply_Draft','')))}ch")
        return {"dry_run": True, "ready_candidates": sel["ready_candidates"],
                "would_send": len(picks),
                "picks": [{"row": p["_sheet_row"], "name": p.get("Author_Name", ""),
                           "account": p.get("Posted_By_Account", "")} for p in picks]}

    # ---- LIVE ----
    summary = {"dry_run": False, "autosend_reply": bool(getattr(cfg, "autosend_reply", False)),
               "picked": len(picks), "sent": 0, "skipped_account": 0,
               "skipped_spacing": 0, "skipped_no_parent": 0,
               "skipped_already_replied": 0, "errors": []}
    if not summary["autosend_reply"]:
        print("LIVE reply REFUSED: autosend_reply Config flag is OFF. Nothing sent.")
        return summary

    to_send, held = live_allowed(picks, REPLY_ALLOWED_ACCOUNTS)
    summary["skipped_account"] = len(held)

    # Parent comment id per post: our Posted_Comment_ID, joined from the queue.
    qranges = sheets.batch_get_values([QUEUE.col("Post_URL"), QUEUE.col("Posted_Comment_ID")])
    qurls, qcids = (qranges + [[], []])[:2]
    parent_by_url: dict = {}
    for i, u in enumerate(qurls):
        url = u[0] if u else ""
        if not url:
            continue
        cid = qcids[i][0] if i < len(qcids) and qcids[i] else ""
        key = normalize_url(url)
        if cid.strip() and key not in parent_by_url:
            parent_by_url[key] = cid.strip()

    min_min, max_min = cfg.spacing_minutes if cfg is not None else (20, 40)
    raw = getattr(cfg, "raw", {}) or {}
    sent_accounts: set = set()
    for p in to_send:
        acct = str(p.get("Posted_By_Account", "")).strip()
        if acct in sent_accounts:
            summary["skipped_spacing"] += 1
            continue
        nnb = parse_not_before(raw.get(next_reply_key(acct), ""))
        if not is_spaced_out(nnb, now):
            summary["skipped_spacing"] += 1
            print(f"SPACED (not before {nnb}) row {p['_sheet_row']} acct={acct}")
            continue
        post_url = str(p.get("Post_URL", "")).strip()
        parent = parent_by_url.get(normalize_url(post_url), "")
        if not parent:
            summary["skipped_no_parent"] += 1
            print(f"NO PARENT comment_id (no queue join) row {p['_sheet_row']}")
            continue
        text = str(p.get("Reply_Draft", "")).strip()
        try:
            client = UnipileClient(acct)
            social_id, _count, _author = client.resolve_post(post_url)
            # ALREADY-REPLIED GUARD: if the thread under our comment already has a
            # reply from anyone but the post author (a manual reply by us, or a
            # third party), skip -- never post a duplicate on top of a hand reply.
            thread = client.list_comment_replies(social_id, parent)
            if already_replied(thread, str(p.get("Author_Provider_ID", "")).strip()):
                summary["skipped_already_replied"] += 1
                sheets.verify_engagement_schema_fresh(eng_schema)
                sheets.update_values(eng_schema.cell("Reply_Status", p["_sheet_row"]),
                                     [["already replied (thread active)"]])
                print(f"ALREADY REPLIED row {p['_sheet_row']} {p.get('Author_Name','')!r}: "
                      f"thread has a non-author reply -> skipping (no duplicate)")
                continue
            client.send_reply(social_id, text, parent)
            sheets.verify_engagement_schema_fresh(eng_schema)
            stamp = now.isoformat(timespec="seconds")
            sheets.update_values(eng_schema.cell("Reply_Sent_Date", p["_sheet_row"]), [[stamp]])
            sheets.update_values(eng_schema.cell("Reply_Status", p["_sheet_row"]), [["Sent (auto)"]])
            nxt = now + timedelta(minutes=random.uniform(min_min, max_min))
            _config_mod.set_value(next_reply_key(acct), nxt.isoformat(timespec="seconds"),
                                  note="Auto-reply spacing: next reply not before (orchestrator-managed).")
            sent_accounts.add(acct)
            summary["sent"] += 1
            print(f"SENT reply row {p['_sheet_row']} {p.get('Author_Name','')!r} acct={acct} at {stamp}; "
                  f"next not before {nxt.isoformat(timespec='seconds')}")
        except Exception as exc:  # noqa: BLE001 - fail-soft per pick
            summary["errors"].append((p["_sheet_row"], f"{type(exc).__name__}: {exc}"))
            print(f"ERROR row {p['_sheet_row']}: {exc}")

    if summary["errors"]:
        run_log.alert(
            f"Auto-reply: {len(summary['errors'])} error(s)",
            "\n".join(f"Engagement Log row {r}: {e}" for r, e in summary["errors"]),
        )
    print(summary)
    return summary
