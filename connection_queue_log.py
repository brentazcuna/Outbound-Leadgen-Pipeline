"""Connection-queue log -- I/O orchestrator for the read-only reconciliation.

Reads the Engagement Log, asks LinkedIn (Unipile GET /users/invite/sent) which
invites are actually pending PER ACCOUNT, reconciles the two via the pure core
(`src/connection_queue.py`), and rewrites a `Connection Queue` tab that buckets
every connection request into a state and flags drift -- most importantly the
#442 pattern (a pending invite on LinkedIn that the sheet never recorded, which
makes the auto-connector 422 forever) and onboarding drift (an account with
staged connection work that the sender is not cleared to fire for).

ACCOUNTS ARE DISCOVERED FROM THE DATA, not a hardcoded list: it groups the
connection-lane rows by their `Posted_By_Account` and queries each distinct
account. A newly onboarded sender (e.g. Adam Spencer) appears automatically the
moment it has connection rows -- no code change. The only fixed list it consults
is auto_connect.ALLOWED_LIVE_ACCOUNTS, and only to FLAG accounts that are staged
but not yet cleared to auto-send (it never gates the report on it).

Writes ONLY the `Connection Queue` tab (its own report tab, via ensure_tab). It
never posts, never invites, never touches any pipeline-stage tab. The one
side-effect beyond that tab is a billed Unipile READ per discovered account.
Needs UNIPILE_DSN / UNIPILE_API_KEY (the account REST creds) and
GOOGLE_SERVICE_ACCOUNT_JSON (to read the log + write the tab).
"""
from __future__ import annotations

from src import connection_queue as cq
from src import sheets
from src.auto_connect import ALLOWED_LIVE_ACCOUNTS
from src.core import col_letter, now_et, rows_to_dicts
from src.unipile import UnipileClient

TAB = "Connection Queue"
HEADER = [
    "State", "Account", "Author", "LinkedIn_Pending", "Sheet_Status",
    "Sent_Date", "Invite_Date", "Accepted_Date", "Onboarding_Flag",
    "Eng_Log_Row", "Provider_ID", "Note", "Generated_ET",
]

# Identifier fields on a Unipile InvitationSent item that can carry the value we
# store as Author_Provider_ID -- we index the invite date under EACH so a match
# lands whichever identifier the sheet holds.
_PROVIDER_KEYS = ("invited_user_id", "invited_user_public_id", "invited_user")


def _index_pending(items: list[dict]) -> dict[str, str]:
    """{provider_identifier: invite_date} for one account's pending invites."""
    out: dict[str, str] = {}
    for it in items:
        date = str(it.get("date", "") or "")
        for k in _PROVIDER_KEYS:
            v = it.get(k)
            if v:
                out[str(v)] = date
    return out


def run() -> dict:
    eng = sheets.load_engagement_schema()
    rows = rows_to_dicts(sheets.get_values(eng.all()), list(eng.columns))
    for i, r in enumerate(rows):
        r["_sheet_row"] = i + 2

    # Distinct accounts that actually carry connection-lane rows -> query each.
    accounts: dict[str, str] = {}
    for r in rows:
        if cq.is_connection_intent(r):
            acct = str(r.get("Posted_By_Account", "")).strip()
            if acct:
                accounts.setdefault(acct, str(r.get("Posted_By", "")).strip())

    pending_by_account: dict[str, dict[str, str]] = {}
    for acct, name in accounts.items():
        try:
            items = UnipileClient(acct).list_invitations_sent()
            pending_by_account[acct] = _index_pending(items)
            print(f"LinkedIn: {acct} ({name or '?'}) -> {len(items)} pending sent invitation(s)")
        except Exception as exc:  # noqa: BLE001 - one bad account must not sink the report
            print(f"LinkedIn: {acct} ({name or '?'}) -> QUERY FAILED ({type(exc).__name__}: {exc}); "
                  f"its rows will read 'unknown'")

    result = cq.reconcile(rows, pending_by_account, set(ALLOWED_LIVE_ACCOUNTS))
    entries, summary = result["entries"], result["summary"]

    stamp = now_et().isoformat(timespec="seconds")
    grid = [[
        e["state"],
        e["account_name"] or e["account_id"],
        e["author"],
        e["li_pending"],
        e["sheet_status"],
        e["sheet_sent_date"],
        e["li_invite_date"],
        e["accepted_date"],
        "NOT CLEARED TO SEND" if e["onboarding_flag"] else "",
        e["sheet_row"],
        e["provider_id"],
        e["note"],
        stamp,
    ] for e in entries]

    sheets.ensure_tab(TAB, HEADER)
    # Full rewrite: clear old data rows, then write the fresh grid under the
    # header. Idempotent -- the tab reflects exactly this run, never a stale mix.
    sheets.clear_values(f"'{TAB}'!A2:{col_letter(len(HEADER))}")
    if grid:
        sheets.batch_update_values([{"range": f"'{TAB}'!A2", "values": grid}])

    # Summary to stdout (the tab carries the per-row detail; this is the eyeball).
    print(f"\n=== Connection Queue @ {stamp} -- {len(entries)} row(s) across {len(summary)} account(s) ===")
    for acct, s in sorted(summary.items(), key=lambda kv: kv[1]["name"] or kv[0]):
        li = "LinkedIn OK" if s["li_known"] else "LinkedIn UNKNOWN"
        cleared = "cleared-to-send" if s["in_send_allowlist"] else "NOT-cleared-to-send"
        drift = "  <-- ONBOARDING DRIFT (staged but sender not cleared)" if s["onboarding_drift"] else ""
        counts = ", ".join(f"{k}={v}" for k, v in sorted(s["counts"].items()))
        print(f"  {s['name'] or acct}: {counts}  [{li}, {cleared}]{drift}")
    zombies = sum(1 for e in entries if e["state"] == cq.DRIFT_ZOMBIE)
    vanished = sum(1 for e in entries if e["state"] == cq.DRIFT_VANISHED)
    if zombies or vanished:
        print(f"  DRIFT: {zombies} zombie (LinkedIn-pending, sheet-unrecorded), "
              f"{vanished} vanished (sheet-sent, not pending, not accepted)")

    return {"entries": len(entries), "accounts": len(summary),
            "zombies": zombies, "vanished": vanished}


if __name__ == "__main__":
    run()
