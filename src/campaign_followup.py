"""Accreditation campaign: Touch 2 and Touch 3 direct messages (daily).

Touch 2 goes to a "Connected" contact once TOUCH2_AFTER (3 days) has passed
since connected_at. Touch 3 goes to a "Touch 2 Sent" contact once TOUCH3_AFTER
(7 days) has passed since touch2_sent_at. Both go ONLY if the contact has not
replied: the conversation is re-read immediately before each send (not just
trusted from the last detect run), any message from the contact after
connected_at marks the row "Replied" instead, and an unreadable message shape
blocks the send (alerted) rather than being guessed as "no reply".

Gated like campaign_connect: live mode AND campaign_accred_live TRUE.
"""
from __future__ import annotations

import random
import time

from . import campaign_common as cc
from .campaign_detect import ChatFinder, check_reply, earliest_connected

MAX_MESSAGES_PER_RUN = 15
SEND_GAP_SECONDS = (60, 180)


def due(rows: list[dict], now) -> list[tuple[dict, str]]:
    """PURE. [(row, "touch2" | "touch3")] for every row whose next touch is due
    now, in sheet order. A row with an unreadable anchor stamp is never due."""
    out = []
    for r in rows:
        if not cc.s(r, "provider_id"):
            continue
        if cc.is_status(r, cc.CONNECTED):
            anchor, after, touch = cc.parse_ts(cc.s(r, "connected_at")), cc.TOUCH2_AFTER, "touch2"
        elif cc.is_status(r, cc.TOUCH2_SENT):
            anchor, after, touch = cc.parse_ts(cc.s(r, "touch2_sent_at")), cc.TOUCH3_AFTER, "touch3"
        else:
            continue
        if anchor is not None and now - anchor >= after:
            out.append((r, touch))
    return out


TOUCHES = {
    "touch2": (cc.TOUCH2, "touch2_sent_at", cc.TOUCH2_SENT),
    "touch3": (cc.TOUCH3, "touch3_sent_at", cc.TOUCH3_SENT),
}


def run(cfg, *, dry_run: bool = True, clock=None, sleep=time.sleep, rng=random) -> dict:
    from . import run_log
    from .core import now_et

    clock = clock or now_et
    now = clock()
    tab = cc.load_tab()
    pending = due(tab.rows, now)
    summary = {"dry_run": dry_run, "due": len(pending), "sent": {"touch2": 0, "touch3": 0},
               "replied": 0, "errors": []}

    if dry_run or not cfg.campaign_accred_live:
        if not dry_run:
            print("Campaign follow-up LIVE refused: campaign_accred_live is not TRUE. Nothing sent.")
            summary["refused"] = True
        print(f"Campaign follow-up: {len(pending)} due (reply re-check happens only in live mode):")
        for r, touch in pending[:MAX_MESSAGES_PER_RUN]:
            print(f"  row {r['_sheet_row']} {cc.s(r, 'first_name')} {cc.s(r, 'last_name')} -> {touch}")
        return summary

    api = cc.client()
    finder = ChatFinder(api, earliest_connected([r for r, _ in pending]))
    sent = 0
    for row, touch in pending:
        if sent >= MAX_MESSAGES_PER_RUN:
            break
        sheet_row = row["_sheet_row"]
        template, stamp_col, next_status = TOUCHES[touch]
        try:
            chat_id, latest = check_reply(api, finder, row)
            if latest is not None:
                cc.write_cells(tab, sheet_row, {"touch_status": cc.REPLIED,
                                                "last_reply_at": cc.stamp(latest), "chat_id": chat_id})
                summary["replied"] += 1
                continue
            text = cc.render(template, row)
            if text is None:
                raise RuntimeError("no first_name to address the message")
            if sent:
                sleep(rng.uniform(*SEND_GAP_SECONDS))
            if chat_id:
                api.send_chat_message(chat_id, text)
            else:
                body = api.start_chat(cc.s(row, "provider_id"), text)
                chat_id = str(body.get("chat_id", "") or "").strip()
            cc.write_cells(tab, sheet_row, {"touch_status": next_status, stamp_col: cc.stamp(clock()),
                                            "chat_id": chat_id})
            sent += 1
            summary["sent"][touch] += 1
            print(f"SENT {touch} row {sheet_row} {cc.s(row, 'first_name')} {cc.s(row, 'last_name')}")
        except Exception as exc:  # noqa: BLE001 - fail-soft per contact
            summary["errors"].append((sheet_row, f"{type(exc).__name__}: {exc}"))

    if summary["errors"]:
        run_log.alert(f"Campaign follow-up: {len(summary['errors'])} error(s)",
                      "\n".join(f"{cc.TAB} row {r}: {e}" for r, e in summary["errors"]))
    print(summary)
    return summary
