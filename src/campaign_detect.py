"""Accreditation campaign: acceptance watch + DM reply detection (daily).

ACCEPTANCE follows detection.run_acceptance_watch: one silent GET /users per
"Invited" contact; when `is_relationship` reads exactly True the row becomes
"Connected" with connected_at from detection.accepted_date (the provider's
connected_at when present, else this run's clock). An invite unaccepted after
ACCEPT_HORIZON_DAYS becomes "Invite expired" and is no longer read.

REPLIES: for every Connected / Touch 2 Sent / Touch 3 Sent contact, find the
1:1 chat (the row's chat_id, else the account's chat list keyed by
attendee_provider_id) and look for a message FROM the contact after
connected_at. Any reply makes the row "Replied" -- terminal, so no further
touch is ever sent -- and records last_reply_at.

This job sends nothing to anyone, so it is not gated on campaign_accred_live;
live mode only writes the campaign tab. Dry-run reads and logs, writes nothing.
"""
from __future__ import annotations

from datetime import timedelta

from . import campaign_common as cc

REPLY_WATCH_STATUSES = (cc.CONNECTED, cc.TOUCH2_SENT, cc.TOUCH3_SENT)


def invite_expired(row: dict, now) -> bool:
    """PURE. An Invited row whose invite is older than the watch horizon, or
    whose invited_at is unreadable (nothing to measure from; stop watching)."""
    sent = cc.parse_ts(cc.s(row, "invited_at"))
    return sent is None or (now - sent) > timedelta(days=cc.ACCEPT_HORIZON_DAYS)


def reply_watch_rows(rows: list[dict]) -> list[dict]:
    """PURE. Rows whose conversation is watched for a reply."""
    return [r for r in rows if any(cc.is_status(r, st) for st in REPLY_WATCH_STATUSES)
            and cc.s(r, "provider_id")]


class ChatFinder:
    """Resolves a contact's chat id: the row's own chat_id first, else one
    lazy read of the account's chat list (shared by every row in a run)."""

    def __init__(self, api, after: str | None):
        self._api = api
        self._after = after
        self._index: dict[str, str] | None = None

    def chat_for(self, row: dict) -> str:
        if cc.s(row, "chat_id"):
            return cc.s(row, "chat_id")
        if self._index is None:
            self._index = cc.chat_index(self._api.list_chats(after=self._after))
        return self._index.get(cc.s(row, "provider_id"), "")


def check_reply(api, finder: ChatFinder, row: dict):
    """(chat_id, newest inbound datetime after connected_at or None). Raises
    on an unreadable message shape -- callers treat that as 'do not send'."""
    chat_id = finder.chat_for(row)
    if not chat_id:
        return "", None
    since = cc.parse_ts(cc.s(row, "connected_at"))
    return chat_id, cc.latest_inbound(api.list_chat_messages(chat_id), since)


def earliest_connected(rows: list[dict]) -> str | None:
    """PURE. ISO stamp one day before the earliest connected_at among `rows`,
    the lower bound for the chat-list read; None if none parse."""
    stamps = [cc.parse_ts(cc.s(r, "connected_at")) for r in rows]
    stamps = [t for t in stamps if t is not None]
    return (min(stamps) - timedelta(days=1)).isoformat(timespec="seconds") if stamps else None


def run(cfg=None, *, dry_run: bool = True, clock=None) -> dict:
    from . import run_log
    from .core import now_et
    from .detection import accepted_date, is_accepted

    clock = clock or now_et
    now = clock()
    tab = cc.load_tab()
    summary = {"dry_run": dry_run, "watched_invites": 0, "accepted": 0, "expired": 0,
               "watched_replies": 0, "replied": 0, "errors": []}

    def write(sheet_row: int, values: dict) -> None:
        if dry_run:
            print(f"  DRY-RUN would write row {sheet_row}: {values}")
        else:
            cc.write_cells(tab, sheet_row, values)

    api = cc.client()
    for row in tab.rows:
        if not cc.is_status(row, cc.INVITED):
            continue
        sheet_row = row["_sheet_row"]
        if invite_expired(row, now):
            write(sheet_row, {"touch_status": cc.INVITE_EXPIRED})
            summary["expired"] += 1
            continue
        if not cc.s(row, "provider_id"):
            summary["errors"].append((sheet_row, "Invited row has no provider_id"))
            continue
        summary["watched_invites"] += 1
        try:
            body = api.get_user(cc.s(row, "provider_id"))
        except Exception as exc:  # noqa: BLE001 - fail-soft per contact
            summary["errors"].append((sheet_row, f"{type(exc).__name__}: {exc}"))
            continue
        if is_accepted(body):
            connected = accepted_date(body, now)
            write(sheet_row, {"touch_status": cc.CONNECTED, "connected_at": connected})
            row.update(touch_status=cc.CONNECTED, connected_at=connected)
            summary["accepted"] += 1

    watch = reply_watch_rows(tab.rows)
    finder = ChatFinder(api, earliest_connected(watch))
    for row in watch:
        sheet_row = row["_sheet_row"]
        summary["watched_replies"] += 1
        try:
            chat_id, latest = check_reply(api, finder, row)
        except Exception as exc:  # noqa: BLE001 - fail-soft per contact
            summary["errors"].append((sheet_row, f"{type(exc).__name__}: {exc}"))
            continue
        if latest is not None:
            write(sheet_row, {"touch_status": cc.REPLIED, "last_reply_at": cc.stamp(latest), "chat_id": chat_id})
            summary["replied"] += 1
        elif chat_id and chat_id != cc.s(row, "chat_id"):
            write(sheet_row, {"chat_id": chat_id})

    if summary["errors"] and not dry_run:
        run_log.alert(f"Campaign detect: {len(summary['errors'])} error(s)",
                      "\n".join(f"{cc.TAB} row {r}: {e}" for r, e in summary["errors"]))
    print(summary)
    return summary
