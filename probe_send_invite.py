"""T1 [2026-09-09] -- the single make-or-break invite (vertical-slice bottom).

Sends EXACTLY ONE LinkedIn connection request (Justin Walker, L-0453, from
Brent's testing account) via `UnipileClient.send_invite` -> POST
/api/v1/users/invite, then logs `Connection_Request_Sent_Date` +
`Connection_Status` on his Engagement Log row. That single AF write un-inerts the
ALREADY-SCHEDULED acceptance watch (main.detect -> detection.run_acceptance_watch,
run by detect_replies.yml ~3x/day) for that one row, so on acceptance the next
`detect` wake writes `Connection_Accepted_Date` with no further code.

WHY A PROBE, NOT THE CONNECTOR: the general auto-connector (5/day cap, ICP
ranking, per-person dedup) is T3. This sends to ONE hardcoded person, once, and
refuses to re-send. It proves POST /users/invite works on the account and the
accept chain fires BEFORE the connector is built on top -- see
docs/send_detection_poll_spec_2026-09-09.md, ticket T1.

SENDS + WRITES (not read-only, unlike the shape probes): needs UNIPILE_* AND
GOOGLE_SERVICE_ACCOUNT_JSON. NO Anthropic/Apify key -- no model call, no scrape,
by construction.

IDEMPOTENT + row-safe: resolves the target row by Author_Provider_ID (never a
hardcoded row number -- #205 row-identity lesson), cross-checks Lead_ID, and
refuses to send if Connection_Request_Sent_Date is already set on that row.
"""
from __future__ import annotations

import os

from src import sheets
from src.core import now_et
from src.unipile import UnipileClient

ACCOUNT_ID = os.environ.get("PROBE_ACCOUNT_ID", "rQIliTedRbOpg93c7373TA")
PROVIDER_ID = os.environ.get(
    "PROBE_PROVIDER_ID", "ACoAAA3VeJoBwP0EdUFOtt0D0lEvQ4-ABGv_bXw"
)
EXPECT_LEAD_ID = os.environ.get("PROBE_LEAD_ID", "L-0453")


def _resolve_row(eng_schema) -> int:
    """The Engagement Log row for EXPECT_LEAD_ID, cross-checked to carry
    PROVIDER_ID. Keys on Lead_ID (the UNIQUE key), NOT provider: one PERSON can
    hold several rows -- Justin is L-0453 (row 454) AND L-0514 (row 515), both
    the same provider_id -- so resolving by provider is ambiguous (the first run
    refused here, 2026-09-09). #205: the row is found by MATCHING the Lead_ID
    value in column A on live data, never by arithmetic on the number. `col()`
    ranges start at sheet row 2, so list index i -> sheet row i+2. Sending ONE
    invite per PERSON across their many rows is the connector's job (T3 dedup);
    T1 invites the one named lead."""
    lead_ids = sheets.get_values(eng_schema.col("Lead_ID"))
    providers = sheets.get_values(eng_schema.col("Author_Provider_ID"))
    matches = [
        i + 2 for i, row in enumerate(lead_ids)
        if (row[0] if row else "").strip() == EXPECT_LEAD_ID
    ]
    if len(matches) != 1:
        raise SystemExit(
            f"REFUSE: expected exactly 1 row for Lead_ID {EXPECT_LEAD_ID}, "
            f"found {len(matches)}: {matches}"
        )
    sheet_row = matches[0]
    idx = sheet_row - 2
    prov = (providers[idx][0].strip() if idx < len(providers) and providers[idx] else "")
    if prov != PROVIDER_ID:
        raise SystemExit(
            f"REFUSE: row {sheet_row} Author_Provider_ID {prov!r} != expected {PROVIDER_ID!r}"
        )
    return sheet_row


def main():
    print(f"account_id  = {ACCOUNT_ID}")
    print(f"provider_id = {PROVIDER_ID}")

    eng_schema = sheets.load_engagement_schema()
    sheet_row = _resolve_row(eng_schema)
    print(f"resolved row = {sheet_row} (Lead {EXPECT_LEAD_ID})")

    # Idempotency: refuse if this row was already invited.
    af = sheets.get_values(eng_schema.cell("Connection_Request_Sent_Date", sheet_row))
    already = af and af[0] and str(af[0][0]).strip()
    if already:
        print(f"ALREADY SENT: Connection_Request_Sent_Date = {af[0][0]!r}. "
              f"Refusing (idempotent). No invite sent.")
        return

    # The note = the KB 14.5 connection draft already on the row.
    cd = sheets.get_values(eng_schema.cell("Connection_Draft", sheet_row))
    message = (str(cd[0][0]).strip() if cd and cd[0] and cd[0][0] else "") or None
    print(f"note ({0 if message is None else len(message)} chars) = {message!r}")

    client = UnipileClient(ACCOUNT_ID)
    print("\n===== POST /api/v1/users/invite (SENDS ONE INVITE) =====")
    body = client.send_invite(PROVIDER_ID, message=message)
    print(f"response body = {body}")

    # Log AF + AE, re-verifying header freshness first (#205).
    sheets.verify_engagement_schema_fresh(eng_schema)
    stamp = now_et().isoformat(timespec="seconds")
    sheets.update_values(eng_schema.cell("Connection_Request_Sent_Date", sheet_row), [[stamp]])
    sheets.update_values(eng_schema.cell("Connection_Status", sheet_row), [["Request sent (T1 probe)"]])
    print(f"\nlogged Connection_Request_Sent_Date = {stamp}")
    print("logged Connection_Status = 'Request sent (T1 probe)'")

    print("\n===== DONE =====")
    print("VERIFY NEXT:")
    print("  1. Run connection-shape-probe.yml on this provider -> expect invitation:{type:SENT}.")
    print("  2. Did the note attach? (LinkedIn free-tier may drop it -- check the pending invite in-app.)")
    print("  3. On acceptance, the next `detect` wake writes Connection_Accepted_Date. Chain proven.")


if __name__ == "__main__":
    main()
