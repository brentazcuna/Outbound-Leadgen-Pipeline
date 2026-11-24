"""Backfill Author_Provider_ID for salvageable Brent/Adam connection candidates,
and report how many still resolve ("still good").

CONTEXT (#319, 2026-09-16): Derek's account-conditional rule lets Brent and Adam
draft a connection note on ANY author reply. A chunk of eligible historical rows
carry NO Author_Provider_ID, so the auto-connector cannot send them. This script
resolves each such author's LinkedIn profile via Unipile (GET /users/{slug},
read-only) and writes back the provider_id, and buckets the outcome so we can see
how many are still connectable.

SCOPE / SAFETY:
  - Targets ONLY rows where: Posted_By in {Brent Azcuna, Adam Spencer}, a reply
    was captured (Author_Reply_ID non-blank), NOT already invited
    (Connection_Request_Sent_Date blank), no Connection_Status yet,
    Author_Provider_ID BLANK, and Author_LI_URL is a /in/<slug> profile URL.
  - Writes EXACTLY ONE cell per resolved row: Author_Provider_ID. Never a status,
    sent-date, draft, or any other column. Never sends an invite, never withdraws.
  - Resolves from the row's OWN Posted_By_Account (the account that engaged), so
    network_distance is that account's view.
  - Idempotent: only fills a blank provider cell; a row resolved once is skipped
    on re-run (it now has a provider).
"""
from __future__ import annotations

import re
import time

from src import sheets
from src.core import rows_to_dicts
from src.unipile import UnipileClient

BRENT = "Brent Azcuna"
ADAM = "Adam Spencer"
_SLUG_RE = re.compile(r"/in/([^/?#]+)", re.IGNORECASE)


def _slug(url: str) -> str:
    m = _SLUG_RE.search(url or "")
    return m.group(1).strip() if m else ""


def _targets(rows: list[dict]) -> list[dict]:
    out = []
    for i, r in enumerate(rows):
        if not str(r.get("Lead_ID", "")).strip():
            continue
        if str(r.get("Posted_By", "")).strip() not in (BRENT, ADAM):
            continue
        if not str(r.get("Author_Reply_ID", "")).strip():
            continue
        if str(r.get("Connection_Request_Sent_Date", "")).strip():
            continue
        if str(r.get("Connection_Status", "")).strip():
            continue
        if str(r.get("Author_Provider_ID", "")).strip():
            continue
        if not _slug(r.get("Author_LI_URL", "")):
            continue
        out.append(dict(r, _sheet_row=i + 2))
    return out


def _status_from_error(msg: str) -> str:
    m = re.search(r"returned (\d{3})", msg)
    return m.group(1) if m else "err"


def run() -> None:
    eng = sheets.load_engagement_schema()
    rows = rows_to_dicts(sheets.get_values(eng.all()), list(eng.columns))
    targets = _targets(rows)
    print(f"backfill targets (Brent/Adam, replied, not invited, no provider, has /in/ URL): {len(targets)}")

    writes: list[dict] = []
    good = gone = restricted = other = 0
    first_degree = pending = 0
    clients: dict[str, UnipileClient] = {}

    for t in targets:
        acct = str(t.get("Posted_By_Account", "")).strip()
        slug = _slug(t.get("Author_LI_URL", ""))
        name = t.get("Author_Name", "")
        if not acct:
            other += 1
            print(f"  row {t['_sheet_row']} {name!r}: SKIP (no Posted_By_Account)")
            continue
        client = clients.get(acct) or clients.setdefault(acct, UnipileClient(acct))
        try:
            body = client.get_user(slug)
        except Exception as exc:  # noqa: BLE001 - one bad profile must not sink the run
            code = _status_from_error(str(exc))
            if code == "404":
                gone += 1
                tag = "GONE (404)"
            elif code == "403":
                restricted += 1
                tag = "RESTRICTED (403)"
            else:
                other += 1
                tag = f"ERROR ({code})"
            print(f"  row {t['_sheet_row']} {name!r} [{slug}]: {tag}")
            time.sleep(1.5)
            continue

        pid = str(body.get("provider_id", "") or "").strip()
        nd = str(body.get("network_distance", "") or "")
        inv = body.get("invitation") or {}
        inv_status = str(inv.get("status", "") or "") if isinstance(inv, dict) else ""
        if pid:
            good += 1
            note = f"nd={nd}"
            if nd == "FIRST_DEGREE":
                first_degree += 1
                note += " ALREADY-CONNECTED"
            if inv_status == "PENDING":
                pending += 1
                note += " INVITE-PENDING"
            writes.append({
                "range": eng.cell("Author_Provider_ID", t["_sheet_row"]),
                "values": [[pid]],
            })
            print(f"  row {t['_sheet_row']} {name!r} [{slug}]: GOOD provider={pid} {note}")
        else:
            other += 1
            print(f"  row {t['_sheet_row']} {name!r} [{slug}]: resolved but NO provider_id in body")
        time.sleep(1.5)

    if writes:
        sheets.verify_engagement_schema_fresh(eng)
        sheets.batch_update_values(writes)

    print("\n=== BACKFILL SUMMARY ===")
    print(f"targets:                 {len(targets)}")
    print(f"resolved (still good):   {good}   -> provider_id written")
    print(f"  of which already 1st-degree (no invite needed): {first_degree}")
    print(f"  of which invite already pending:                {pending}")
    print(f"gone (404):              {gone}")
    print(f"restricted (403):        {restricted}")
    print(f"other/none:              {other}")
    sendable_new = good - first_degree - pending
    print(f"\nnet NEW sendable after backfill (good minus already-connected/pending): {sendable_new}")


if __name__ == "__main__":
    run()
