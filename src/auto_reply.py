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

from . import denylist as denylist_mod
from .mechanical_checks import COMMENT_FINGERPRINT_RES
from .auto_connect import (
    _et_date_of,
    is_spaced_out,
    live_allowed,
    order_candidates,
    parse_not_before,
    pick_batch,
)

REPLY_READY_STATUS = "ready"
# 20/account/ET-day (raised 5 -> 20, 2026-09-12). Replies are COMMENTS, a higher
# LinkedIn limit than the invite lane's cannot_resend_yet cooldown (Benjamin +
# Eduardo sent clean, no throttle, 2026-09-09), and the per-wake spacing gate
# (<=1/account/wake + next_reply_not_before, 20-40 min) still bounds the RATE --
# 20 bounds the DAY only, to drain the /reply-prep-stamped backlog faster.
#
# This is the GLOBAL DEFAULT / fallback. Per-account ceilings live in the Accounts
# tab's Reply_Daily_Cap column (col M, 2026-09-13): run() reads them via
# posting_account.load_roster() and passes caps_by_account to select(), so an
# account with a filled cell uses THAT number and one with a blank cell falls
# back here. Live as of 2026-09-13 (Brent): Brent 20, Derek 15, Adam 5.
REPLY_DAILY_CAP = 20

# Reply live-send allowlist -- SEPARATE from auto_connect.ALLOWED_LIVE_ACCOUNTS.
# Brent's testing account, Derek's real account (eKQKCexvSMGP3V5ss9GbQQ), and, as of
# 2026-09-11 (Brent), Adam Spencer's real FREE account (jdyHpu_eTqeQbQWoQoaUaA,
# publicIdentifier adam-spencer-5221b6285, identity confirmed via account-health).
# Derek opened on replies first (2026-09-09, "Derek can send replies, just not the
# connection yet"); Adam was added as a third participant across all three surfaces
# at once. A reply is lower-stakes than an invite (a public comment vs a network
# request). Fail-closed: this allowlist only PERMITS; nothing sends until
# autosend_reply is TRUE and a reply is stamped ready.
REPLY_ALLOWED_ACCOUNTS = {
    "rQIliTedRbOpg93c7373TA",
    "eKQKCexvSMGP3V5ss9GbQQ",
    "jdyHpu_eTqeQbQWoQoaUaA",
}


# [P121, Derek 2026-10-05] Voice bans that also apply to REPLIES. Replies are
# drafted on plan usage (/process-replies, /reply-prep), so no generation-time
# check ever sees them; this send-time guard is the only mechanical gate. A
# ready reply containing one is HELD (never sent) and reported by row in both
# the dry-run and live summaries -- a person re-drafts it, the sender never
# edits text. The patterns are COMMENT_FINGERPRINT_RES's own entries, selected
# by label, so comments and replies share one definition; a label missing there
# fails at import rather than silently guarding nothing. Deliberately a SUBSET:
# the rest of the comment fingerprint list was measured on comments, not replies.
REPLY_BANNED_LABELS: tuple[str, ...] = (
    "quietly", "cabinet", "what's the read", "keep turning over", "keep coming back to",
)
_REPLY_BANNED_RES = [(label, pat) for label, pat in COMMENT_FINGERPRINT_RES
                     if label in REPLY_BANNED_LABELS]
if len(_REPLY_BANNED_RES) != len(REPLY_BANNED_LABELS):
    raise ImportError("REPLY_BANNED_LABELS names a label COMMENT_FINGERPRINT_RES lacks: "
                      f"{sorted(set(REPLY_BANNED_LABELS) - {l for l, _ in _REPLY_BANNED_RES})}")


def reply_banned_phrases(text: str) -> list[str]:
    """PURE. The REPLY_BANNED_LABELS present in `text`, in COMMENT_FINGERPRINT_RES order."""
    return [label for label, pat in _REPLY_BANNED_RES if pat.search(str(text or ""))]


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


def _profile_slug(profile_url: str) -> str:
    """PURE. The /in/<slug> vanity id from a LinkedIn profile_url, lowercased, or
    '' -- the last non-empty path segment of the URL."""
    url = (profile_url or "").strip().lower().rstrip("/")
    return url.rsplit("/", 1)[-1] if url else ""


def we_replied(thread_replies, our_public_ids) -> bool:
    """PURE. True iff a reply in the thread is from ONE OF OUR accounts (Brent or
    Derek) -- matched by the /in/<slug> in the reply author's profile_url against
    `our_public_ids` (the set of our accounts' publicIdentifiers). This is the
    CORRECT already-replied signal: a manual reply by us skips the auto-reply,
    but the post author's own reply and a THIRD PARTY jumping in do NOT
    (Brent 2026-09-09: over-skipping on a third party makes no sense -- we only
    skip when WE actually replied). Empty `our_public_ids` (identities
    unresolved) -> False, i.e. post rather than over-skip. Uses the reply's
    profile_url (live-verified present, #160) + get_account's publicIdentifier
    (already used in production by account-health)."""
    ours = {s for s in (our_public_ids or set()) if s}
    if not ours:
        return False
    for reply in thread_replies or []:
        if not isinstance(reply, dict):
            continue
        details = reply.get("author_details")
        purl = details.get("profile_url") if isinstance(details, dict) else ""
        if _profile_slug(purl) in ours:
            return True
    return False


def _account_public_id(client) -> str:
    """Our account's LinkedIn publicIdentifier (the /in/<slug>), lowercased, from
    get_account -> connection_params.im.publicIdentifier (the same field
    check_account_health reads). '' when unavailable."""
    resp = client.get_account()
    body = resp.body if isinstance(getattr(resp, "body", None), dict) else {}
    im = (body.get("connection_params") or {}).get("im") or {}
    return str(im.get("publicIdentifier", "")).strip().lower()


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


def select(rows, today, daily_cap: int = REPLY_DAILY_CAP,
           caps_by_account: dict | None = None,
           denied: "denylist_mod.Denylist | None" = None) -> dict:
    """PURE. The reply selection: ready rows -> ordered -> per-account daily cap.
    No dedup (replies are per-thread). `today` is the current ET date.

    An account present in `caps_by_account` (its Accounts-tab Reply_Daily_Cap)
    uses that ceiling; one absent falls to the global `daily_cap` -- fail-open to
    the default, never to zero, exactly as auto_connect does with
    Connect_Daily_Cap.

    `denied` is an optional denylist.Denylist (the Do_Not_Comment list): a row
    whose author is on it is dropped from candidates, so a denied author is never
    auto-replied. Default None keeps this byte-identical for every existing
    caller/test (the same back-compat pattern as caps_by_account)."""
    ready = [r for r in rows
             if is_reply_ready(r) and not (denied and denied.row_denied(r))]
    # [P121] Ready but carrying a banned phrase: held, reported, never picked.
    blocked = [r for r in ready if reply_banned_phrases(r.get("Reply_Draft", ""))]
    candidates = [r for r in ready if not reply_banned_phrases(r.get("Reply_Draft", ""))]
    ordered = order_candidates(candidates)  # input order until a rank exists
    sent_today = sent_reply_today_by_account(rows, today)
    picks = pick_batch(ordered, sent_today, daily_cap=daily_cap,
                       caps_by_account=caps_by_account)
    return {"ready_candidates": len(candidates), "sent_today": sent_today, "picks": picks,
            "blocked_banned": [{"row": r.get("_sheet_row"), "name": r.get("Author_Name", ""),
                                "phrases": reply_banned_phrases(r.get("Reply_Draft", ""))}
                               for r in blocked]}


def run(cfg=None, *, dry_run: bool = True, daily_cap: int = REPLY_DAILY_CAP) -> dict:
    """I/O orchestrator. DRY-RUN logs what it would post; live (dry_run=False)
    posts, gated by TWO fail-closed checks -- `cfg.autosend_reply` (default FALSE)
    and the ALLOWED_LIVE_ACCOUNTS allowlist -- with the reply's own spacing
    (<=1/account/wake + next_reply_not_before). Fail-soft per pick."""
    from . import config as _config_mod, posting_account, run_log, sheets
    from .core import QUEUE, normalize_url, now_et, rows_to_dicts
    from .unipile import UnipileClient

    eng_schema = sheets.load_engagement_schema()
    rows = rows_to_dicts(sheets.get_values(eng_schema.all()), list(eng_schema.columns))
    for i, r in enumerate(rows):
        r["_sheet_row"] = i + 2

    # Per-account reply ceilings from the Accounts tab's Reply_Daily_Cap (col M).
    # An account with a blank cell is simply absent here, so pick_batch falls to
    # the global `daily_cap` for it (fail-open to the default, never to zero). A
    # roster read failure is non-fatal: caps_by_account stays empty and every
    # account uses the global default -- the reply sender must not be halted by an
    # Accounts-tab hiccup, mirroring auto_connect's Connect_Daily_Cap read.
    caps_by_account: dict[str, int] = {}
    try:
        for acct in posting_account.load_roster():
            if acct.reply_daily_cap is not None:
                caps_by_account[acct.account_id] = acct.reply_daily_cap
    except Exception as exc:  # noqa: BLE001 - Accounts-tab read must not halt the reply sender
        print(f"WARN: could not read Reply_Daily_Cap from Accounts tab ({exc}); "
              f"using global default {daily_cap} for all accounts.")

    now = now_et()
    # Do_Not_Comment denylist -- fail-open to EMPTY (deny nobody) if unreadable,
    # so an unreachable tab never halts the reply sender. Applied to select so
    # BOTH the dry-run log and the live send drop denied authors identically.
    denied = denylist_mod.load()
    sel = select(rows, now.date(), daily_cap=daily_cap,
                 caps_by_account=caps_by_account, denied=denied)
    picks = sel["picks"]
    for b in sel["blocked_banned"]:
        print(f"HELD row {b['row']} {b['name']!r}: ready reply contains banned "
              f"phrase(s) {b['phrases']} [P121] -- re-draft it; not sent.")

    if dry_run:
        print(f"DRY-RUN auto-reply: {sel['ready_candidates']} ready, "
              f"sent_today={sel['sent_today']}, would send {len(picks)} "
              f"(cap {daily_cap}/account/ET-day):")
        for p in picks:
            print(f"  row {p['_sheet_row']} {p.get('Author_Name','')!r} "
                  f"acct={p.get('Posted_By_Account','')} "
                  f"draft={len(str(p.get('Reply_Draft','')))}ch")
        return {"dry_run": True, "ready_candidates": sel["ready_candidates"],
                "would_send": len(picks), "blocked_banned": sel["blocked_banned"],
                "picks": [{"row": p["_sheet_row"], "name": p.get("Author_Name", ""),
                           "account": p.get("Posted_By_Account", "")} for p in picks]}

    # ---- LIVE ----
    summary = {"dry_run": False, "autosend_reply": bool(getattr(cfg, "autosend_reply", False)),
               "picked": len(picks), "sent": 0, "skipped_account": 0,
               "skipped_spacing": 0, "skipped_no_parent": 0,
               "skipped_already_replied": 0, "errors": [],
               "blocked_banned": sel["blocked_banned"]}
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

    # Resolve OUR accounts' public identifiers ONCE, so the already-replied guard
    # recognizes a reply from Brent or Derek (and ONLY them -- a third party or
    # the post author does not count). An identity we cannot resolve just cannot
    # be matched (we post rather than over-skip).
    our_public_ids: set = set()
    for _acct in REPLY_ALLOWED_ACCOUNTS:
        try:
            pid = _account_public_id(UnipileClient(_acct))
            if pid:
                our_public_ids.add(pid)
        except Exception:  # noqa: BLE001 - unresolved identity is unmatched, not fatal
            pass
    print(f"our public ids (for already-replied guard): {sorted(our_public_ids)}")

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
            if we_replied(thread, our_public_ids):
                summary["skipped_already_replied"] += 1
                sheets.verify_engagement_schema_fresh(eng_schema)
                sheets.update_values(eng_schema.cell("Reply_Status", p["_sheet_row"]),
                                     [["already replied (Brent/Derek)"]])
                print(f"ALREADY REPLIED row {p['_sheet_row']} {p.get('Author_Name','')!r}: "
                      f"our account already replied in this thread -> skipping (no duplicate)")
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
