"""Accreditation campaign, Touch 1: connection requests from Derek's account.

Sends up to CAMPAIGN_DAILY_CAP invites per ET day to rows whose touch_status is
"Not Started", in sheet order, with Derek's Touch 1 note. The day's budget also
respects COMBINED_DAILY_CAP: Derek's main-pipeline invites already sent today
(Engagement Log, his account) count against it, so the two senders together
stay at or under the combined ceiling. See campaign_common for the gates.

Per contact, before any invite: resolve the profile (a silent read), then skip
-- with a terminal status, never retried -- anyone already connected to Derek,
with an invite already pending, already invited by the pipeline from any
account, or on the Do_Not_Comment denylist. A skipped contact does not use a
slot of the day's budget.
"""
from __future__ import annotations

import random
import time

from . import campaign_common as cc

SKIP_BAD_URL = "Skipped: no profile in linkedin_url"
SKIP_NO_FIRST_NAME = "Skipped: no first_name"

SEND_GAP_SECONDS = (120, 300)  # pause between two live invites in one run


def campaign_sent_today(rows: list[dict], today) -> int:
    """PURE. Campaign invites already stamped today (ET)."""
    return sum(1 for r in rows if cc.et_date(cc.s(r, "invited_at")) == today)


def daily_budget(campaign_today: int, pipeline_today: int) -> int:
    """PURE. How many more campaign invites may go out today: the campaign's
    own cap and the combined cap with Derek's pipeline invites, whichever is
    tighter. Never negative."""
    return max(0, min(cc.CAMPAIGN_DAILY_CAP - campaign_today,
                      cc.COMBINED_DAILY_CAP - pipeline_today - campaign_today))


def candidates(rows: list[dict]) -> list[dict]:
    """PURE. "Not Started" rows, in sheet order."""
    return [r for r in rows if cc.is_status(r, cc.NOT_STARTED)]


def precheck(row: dict) -> tuple[str | None, str | None]:
    """PURE. (note, None) when the row can be attempted, else (None, terminal
    skip status). Runs before any network call."""
    if not cc.public_identifier(cc.s(row, "linkedin_url")):
        return None, SKIP_BAD_URL
    note = cc.render(cc.TOUCH1, row)
    if note is None:
        return None, SKIP_NO_FIRST_NAME
    if len(note) >= cc.NOTE_CAP:
        return None, cc.SKIP_NOTE_TOO_LONG
    return note, None


def profile_skip(body: dict, provider_id: str, pipeline_invited: set[str], denied: bool) -> str | None:
    """PURE. The terminal skip status a resolved profile earns, or None to send."""
    if denied:
        return cc.SKIP_DENYLIST
    if provider_id in pipeline_invited:
        return cc.SKIP_PIPELINE_INVITED
    if body.get("is_relationship") is True:
        return cc.SKIP_ALREADY_CONNECTED
    inv = body.get("invitation")
    if isinstance(inv, dict) and str(inv.get("status", "")).strip().upper() == "PENDING":
        return cc.SKIP_INVITE_PENDING
    return None


def _pipeline_state(today) -> tuple[int, set[str]]:
    """Derek's pipeline invites sent today, and every provider the pipeline
    has invited on any account."""
    from . import sheets
    from .auto_connect import sent_today_by_account
    from .core import rows_to_dicts
    eng = sheets.load_engagement_schema()
    rows = rows_to_dicts(sheets.get_values(eng.all()), list(eng.columns))
    invited = {cc.s(r, "Author_Provider_ID") for r in rows
               if cc.s(r, "Connection_Request_Sent_Date") and cc.s(r, "Author_Provider_ID")}
    return sent_today_by_account(rows, today).get(cc.DEREK_ACCOUNT_ID, 0), invited


def run(cfg, *, dry_run: bool = True, clock=None, sleep=time.sleep, rng=random) -> dict:
    from . import denylist as denylist_mod
    from . import run_log
    from .auto_connect import is_already_invited_error
    from .core import now_et

    clock = clock or now_et
    now = clock()
    tab = cc.load_tab()
    pipeline_today, pipeline_invited = _pipeline_state(now.date())
    campaign_today = campaign_sent_today(tab.rows, now.date())
    budget = daily_budget(campaign_today, pipeline_today)
    pool = candidates(tab.rows)
    summary = {"dry_run": dry_run, "pool": len(pool), "campaign_today": campaign_today,
               "pipeline_today": pipeline_today, "budget": budget, "sent": 0,
               "skipped": {}, "errors": []}

    if dry_run or not cfg.campaign_accred_live:
        if not dry_run:
            print("Campaign connect LIVE refused: campaign_accred_live is not TRUE. Nothing sent.")
            summary["refused"] = True
        print(f"Campaign connect: {len(pool)} Not Started; today campaign={campaign_today} "
              f"pipeline={pipeline_today}; budget {budget}. Next in line:")
        for r in pool[:budget]:
            note, skip = precheck(r)
            print(f"  row {r['_sheet_row']} {cc.s(r, 'first_name')} {cc.s(r, 'last_name')} "
                  f"{cc.s(r, 'linkedin_url')} -> {skip or f'note {len(note)}ch'}")
        return summary

    denied_list = denylist_mod.load()
    api = cc.client()
    attempts = 0
    for row in pool:
        if summary["sent"] >= budget or attempts >= budget * 3:
            break
        sheet_row = row["_sheet_row"]

        def mark(status: str, **extra: str) -> None:
            cc.write_cells(tab, sheet_row, {"touch_status": status, **extra})
            summary["skipped"][status] = summary["skipped"].get(status, 0) + 1

        note, skip = precheck(row)
        if skip:
            mark(skip)
            continue
        attempts += 1
        try:
            body = api.get_user(cc.public_identifier(cc.s(row, "linkedin_url")))
            pid = str(body.get("provider_id", "") or "").strip()
            if not pid:
                raise RuntimeError(f"profile read returned no provider_id (keys={sorted(body)[:12]})")
            denied = denied_list.row_denied({"Author_LI_URL": cc.s(row, "linkedin_url"), "Author_Provider_ID": pid})
            skip = profile_skip(body, pid, pipeline_invited, denied)
            if skip:
                mark(skip, provider_id=pid)
                continue
            if summary["sent"]:
                sleep(rng.uniform(*SEND_GAP_SECONDS))
            try:
                api.send_invite(pid, note)
            except RuntimeError as exc:
                if is_already_invited_error(str(exc)):
                    mark(cc.SKIP_ALREADY_INVITED, provider_id=pid)
                    continue
                raise
            cc.write_cells(tab, sheet_row, {"touch_status": cc.INVITED, "invited_at": cc.stamp(clock()),
                                            "provider_id": pid})
            summary["sent"] += 1
            print(f"INVITED row {sheet_row} {cc.s(row, 'first_name')} {cc.s(row, 'last_name')} ({len(note)}ch note)")
        except Exception as exc:  # noqa: BLE001 - fail-soft per contact
            summary["errors"].append((sheet_row, f"{type(exc).__name__}: {exc}"))

    if summary["errors"]:
        run_log.alert(f"Campaign connect: {len(summary['errors'])} error(s)",
                      "\n".join(f"{cc.TAB} row {r}: {e}" for r, e in summary["errors"]))
    print(summary)
    return summary
