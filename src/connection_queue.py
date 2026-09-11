"""Connection-queue reconciliation -- PURE core (no I/O, no network, no sheet).

The connection-queue LOG is a read-only report that reconciles what our
Engagement Log RECORDS about each connection request against what LinkedIn
ACTUALLY has pending (Unipile GET /users/invite/sent). Its whole value is the
DIFF: the two drift silently, and that drift is a real incident -- three rows
whose invites had landed on LinkedIn but whose send our sheet never recorded, so
the auto-connector re-picked them every wake, 422'd `cannot_resend_yet` forever,
alerted every run, and starved the account's daily invite slots (issues #442 /
#446). A log that surfaces that drift by construction is the point.

This module holds ONLY the pure reconciliation, so the bucketing is unit-tested
where it lives, exactly like `auto_connect.py`'s selection core. The orchestrator
(`connection_queue_log.py`) does the sheet read, the per-account Unipile calls,
and the tab write; it imports nothing here that touches the network or the sheet.

`invite/sent` returns only PENDING invitations, so LinkedIn alone cannot tell an
accepted invite from a withdrawn/expired one -- the sheet's own sent/accepted
stamps disambiguate. That is why this is a reconciliation of two sources and not
a dump of either.
"""
from __future__ import annotations

# ---- States -------------------------------------------------------------
# Anomalies first in DISPLAY order so they sort to the top of the tab.
DRIFT_ZOMBIE = "DRIFT-zombie"        # LinkedIn has a pending invite, sheet has NO send record
DRIFT_VANISHED = "DRIFT-vanished"    # sheet says sent, LinkedIn not pending, never accepted
QUEUED = "QUEUED"                    # sheet ready, not sent, not pending on LinkedIn
DRAFT = "DRAFT"                      # in the lane with some other non-ready/sent/skipped status
SENT_PENDING = "SENT-pending"        # sheet recorded a send AND LinkedIn confirms it pending
SENT_UNVERIFIED = "SENT-unverified"  # sheet says sent, but LinkedIn was not reachable for this account
ACCEPTED = "ACCEPTED"                # sheet sent, gone from pending, acceptance stamped
SKIPPED = "SKIPPED"                  # deliberately taken out of the queue by hand/code

# Display/sort rank: drift on top, terminal states last.
STATE_ORDER = [
    DRIFT_ZOMBIE, DRIFT_VANISHED, QUEUED, DRAFT,
    SENT_PENDING, SENT_UNVERIFIED, ACCEPTED, SKIPPED,
]
_RANK = {s: i for i, s in enumerate(STATE_ORDER)}


def state_rank(state: str) -> int:
    """PURE. Display rank for a state (drift first). An unknown state sorts
    last, so a future state added without touching this list is still stable."""
    return _RANK.get(state, len(STATE_ORDER))


def is_connection_intent(row: dict) -> bool:
    """PURE. True iff this Engagement Log row is in the connection-request
    lifecycle: it carries a Connection_Status OR a Connection_Request_Sent_Date.
    A bare Connection_Draft with no status is deliberately EXCLUDED -- non-B/C
    rows still hold old billed-generator drafts that were never stamped and will
    never send (the same reason auto_connect trusts status, not a bare draft),
    and listing them would flood the tab with rows that are not really queued."""
    return bool(
        str(row.get("Connection_Status", "")).strip()
        or str(row.get("Connection_Request_Sent_Date", "")).strip()
    )


def _sheet_sent(row: dict) -> bool:
    """PURE. Did our SHEET record that this invite was sent? True when a send
    date is stamped OR the status is the auto-connector's `Request sent (auto)`.
    A hand `Skipped:` status is NOT a send record (that path is handled by the
    SKIPPED state, which takes precedence)."""
    if str(row.get("Connection_Request_Sent_Date", "")).strip():
        return True
    return str(row.get("Connection_Status", "")).strip().lower().startswith("request sent")


def classify(*, li_known: bool, li_pending: bool, sheet_sent: bool,
             accepted: bool, status_lower: str) -> str:
    """PURE. The one state for a row, from the reconciled facts.

      li_known    -- was LinkedIn's pending list retrieved for this account AND
                     do we have a provider_id to match? (False -> cannot reconcile)
      li_pending  -- is this provider_id currently pending on LinkedIn?
      sheet_sent  -- does our sheet record a send (see `_sheet_sent`)?
      accepted    -- is Connection_Accepted_Date stamped?
      status_lower-- Connection_Status, lowercased.

    LINKEDIN IS TRUTH: when LinkedIn's pending list is known, its pending state
    is decided FIRST, before any sheet status. A currently-pending invite is
    SENT-pending (or DRIFT-zombie if the sheet has no send record) even when the
    row is hand-marked `Skipped:` or carries a stale accepted date -- the sheet
    does not get to hide what LinkedIn actually has outstanding. Only once
    LinkedIn confirms the invite is NOT pending does the sheet decide the rest
    (a deliberate `Skipped:` then stands, so a reconciled row is not re-flagged
    as drift every run). When LinkedIn is unreachable for the account there is
    nothing to be truth about, so the sheet's own state is reported as-is."""
    ready = status_lower == "ready"
    skipped = status_lower.startswith("skipped")
    if li_known:
        if li_pending:
            return SENT_PENDING if sheet_sent else DRIFT_ZOMBIE
        if skipped:
            return SKIPPED
        if sheet_sent:
            return ACCEPTED if accepted else DRIFT_VANISHED
        return QUEUED if ready else DRAFT
    if skipped:
        return SKIPPED
    if sheet_sent:
        return SENT_UNVERIFIED
    return QUEUED if ready else DRAFT


_NOTES = {
    DRIFT_ZOMBIE: "LinkedIn has a pending invite but the sheet has no send record "
                  "-- the #442 drift class; if the row is still 'ready' the sender "
                  "re-picks and 422s until reconciled.",
    DRIFT_VANISHED: "Sheet says sent but LinkedIn shows no pending invite and no "
                    "acceptance -- likely withdrawn, expired, or declined.",
    SENT_UNVERIFIED: "Sheet says sent; LinkedIn could not be reached for this "
                     "account, so pending/accepted was not confirmed.",
    QUEUED: "Staged and ready; waiting on the sender's cap/spacing.",
    DRAFT: "In the connection lane with a non-ready status; not sendable yet.",
    SENT_PENDING: "Sent and confirmed pending on LinkedIn; awaiting acceptance.",
    ACCEPTED: "Accepted -- no longer pending, acceptance recorded.",
    SKIPPED: "Deliberately removed from the queue.",
}


def reconcile(rows: list[dict], pending_by_account: dict[str, dict[str, str]],
              send_allowlist: set[str]) -> dict:
    """PURE. Reconcile the Engagement Log against LinkedIn's pending invites.

    rows                -- every Engagement Log row dict (each carrying a
                           `_sheet_row`); non-connection rows are filtered out.
    pending_by_account  -- {account_id: {provider_id: invite_date}} for the
                           accounts whose pending list was retrieved. An account
                           ABSENT from this dict is treated as "LinkedIn unknown"
                           (the query failed); an account present with an empty
                           map means "known, nothing pending" -- the two must not
                           be conflated, so absence is the signal, never {}.
    send_allowlist      -- auto_connect.ALLOWED_LIVE_ACCOUNTS; an account with
                           queued/draft work that is NOT in it is flagged for
                           onboarding drift (staged but the sender cannot fire).

    Returns {"entries": [...], "summary": {account_id: {...}}}. `entries` is
    sorted drift-first (state rank), then account, then author, so anomalies land
    at the top of the tab."""
    entries: list[dict] = []
    for row in rows:
        if not is_connection_intent(row):
            continue
        acct = str(row.get("Posted_By_Account", "")).strip()
        pid = str(row.get("Author_Provider_ID", "")).strip()
        status_lower = str(row.get("Connection_Status", "")).strip().lower()
        accepted = bool(str(row.get("Connection_Accepted_Date", "")).strip())
        sheet_sent = _sheet_sent(row)

        # li_known requires BOTH a retrieved list for this account AND a
        # provider_id to match against it -- a blank provider_id cannot be
        # reconciled even when the account's list came back.
        pending = pending_by_account.get(acct)
        li_known = pending is not None and bool(pid)
        li_pending = bool(li_known and pid in pending)
        li_invite_date = pending.get(pid, "") if (pending and pid) else ""

        state = classify(li_known=li_known, li_pending=li_pending,
                         sheet_sent=sheet_sent, accepted=accepted,
                         status_lower=status_lower)

        onboarding_flag = bool(acct and acct not in send_allowlist)

        if pending is None and pid:
            li_pending_cell = "unknown"
        elif not pid:
            li_pending_cell = "no provider_id"
        else:
            li_pending_cell = "yes" if li_pending else "no"

        entries.append({
            "account_id": acct,
            "account_name": str(row.get("Posted_By", "")).strip(),
            "author": str(row.get("Author_Name", "")).strip(),
            "provider_id": pid,
            "state": state,
            "onboarding_flag": onboarding_flag,
            "sheet_status": str(row.get("Connection_Status", "")).strip(),
            "sheet_sent_date": str(row.get("Connection_Request_Sent_Date", "")).strip(),
            "accepted_date": str(row.get("Connection_Accepted_Date", "")).strip(),
            "li_pending": li_pending_cell,
            "li_invite_date": li_invite_date,
            "sheet_row": row.get("_sheet_row", ""),
            "note": _NOTES.get(state, ""),
        })

    entries.sort(key=lambda e: (state_rank(e["state"]), e["account_name"], e["author"]))

    # Per-account summary: counts by state + whether the sender is cleared for
    # this account + whether LinkedIn was reachable. `has_staged` drives the
    # onboarding flag at the account level.
    summary: dict[str, dict] = {}
    for e in entries:
        acct = e["account_id"]
        s = summary.setdefault(acct, {
            "name": e["account_name"],
            "in_send_allowlist": acct in send_allowlist,
            "li_known": pending_by_account.get(acct) is not None,
            "counts": {},
            "total": 0,
        })
        if not s["name"] and e["account_name"]:
            s["name"] = e["account_name"]
        s["counts"][e["state"]] = s["counts"].get(e["state"], 0) + 1
        s["total"] += 1
    for acct, s in summary.items():
        staged = s["counts"].get(QUEUED, 0) + s["counts"].get(DRAFT, 0)
        s["onboarding_drift"] = bool(staged and not s["in_send_allowlist"])

    return {"entries": entries, "summary": summary}
