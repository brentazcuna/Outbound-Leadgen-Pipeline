"""Connection/InMail-gate probe [wayfinder #174, 2026-08-15]: confirm the
Unipile GET /users/{identifier} SHAPE against a live DISTANCE_3 replier, so the
connection-request gate, the DM gate, and the connection-acceptance-watch are
built against the real provider response, not the OpenAPI spec. Spec-vs-provider
has burned this project before -- #160 already found `network_distance` reads
`DISTANCE_3`, NOT the spec's `THIRD_DEGREE`. This is the same style of gate,
one endpoint over.

READ-ONLY BY CONSTRUCTION. It calls exactly one Unipile endpoint, GET:
  * profile -> GET /api/v1/users/{identifier}?account_id=<posting account>
`notify` is left unset (default false), so the profile visit is NOT notified to
the viewee. It never imports or calls post_comment or /users/invite or /chats,
never writes the sheet, and the workflow that runs it carries no
ANTHROPIC/APIFY/GOOGLE key, so a post, an invite, a DM, a billed model call AND
any sheet write are all impossible by construction. The only side effect is a
billed Unipile READ against the account named below.

Target defaults to the DISTANCE_3 replier #160 already observed inline on the
reply (Keisha Averett, author_details.id). Override via the PROBE_* env vars /
workflow inputs.

It answers the load-bearing questions the docs research + #160 left open --
the four connection/InMail gate fields are ALL spec-OPTIONAL (not in the
`required` list), so the only way to know whether we can gate on them is to
read one live:
  Q1  Is `is_relationship` present, and what does it read for a DISTANCE_3
      (not-connected) profile?
  Q2  Is `network_distance` present, and does it read `DISTANCE_3` here too
      (confirming the #160 spelling on THIS endpoint, not just /comments)?
  Q3  Is `invitation` present at all when no invite exists (baseline), or does
      it only appear once an invite is SENT/RECEIVED? (This decides whether
      the acceptance-watch can read acceptance from THIS call.)
  Q4  Is `can_send_inmail` present, and what does it read on the free test
      account (InMail is the connection-bypass path #156 flagged)?
  Q5  Are `connected_at` / `is_self` present? (`is_self` disambiguates the
      #160 caveat that our OWN comment nonsensically read DISTANCE_3.)
"""
from __future__ import annotations

import json
import os
import urllib.parse

from src.unipile import HttpTransport, derive_base

# --- target (Keisha Averett provider_id, a DISTANCE_3 replier; overridable) ---
ACCOUNT_ID = os.environ.get("PROBE_ACCOUNT_ID", "rQIliTedRbOpg93c7373TA")
IDENTIFIER = os.environ.get(
    "PROBE_IDENTIFIER", "ACoAAAm3AHoB082k80H97HnWSxTyw48UQgFAoQA"
)

# The four connection/InMail gate fields (all spec-optional) plus the two that
# interpret them. Reported present/absent + value, without dumping the rest of
# the profile PII (work history, education, etc. are deliberately not printed).
GATE_FIELDS = [
    "is_relationship",
    "network_distance",
    "invitation",
    "can_send_inmail",
    "connected_at",
    "is_self",
    "provider",
    "provider_id",
    "public_identifier",
    "object",
]


def main():
    print(f"account_id  = {ACCOUNT_ID}")
    print(f"identifier  = {IDENTIFIER}")

    base = derive_base(os.environ["UNIPILE_DSN"])
    headers = {"X-API-KEY": os.environ["UNIPILE_API_KEY"], "accept": "application/json"}
    transport = HttpTransport()
    encoded = urllib.parse.quote(IDENTIFIER, safe="")
    url = f"{base}/api/v1/users/{encoded}"

    resp = transport.request(
        "GET", url, headers=headers, params={"account_id": ACCOUNT_ID}
    )
    print(f"\n===== GET /users/{{identifier}}: HTTP {resp.status} =====")

    if resp.body is None:
        print("(non-JSON body)")
        print(resp.text[:4000])
        print("\n===== DONE (read-only; no post, no invite, no DM, no sheet write) =====")
        return

    body = resp.body
    if not isinstance(body, dict):
        print(f"(unexpected top-level type: {type(body).__name__})")
        print(json.dumps(body, ensure_ascii=False)[:4000])
        return

    keys = sorted(body.keys())
    print(f"\n[shape] top-level key count = {len(keys)}")
    print(f"[shape] top-level keys      = {keys}")

    print("\n----- connection / InMail gate fields (present? value) -----")
    for f in GATE_FIELDS:
        present = f in body
        val = body.get(f)
        # invitation is a nested {type,status}; print it whole (no PII)
        print(f"  {f:<20} present={str(present):<5} value={json.dumps(val, ensure_ascii=False)}")

    # Explicit gate readouts so the log answers the ticket directly.
    print("\n----- gate readout -----")
    nd = body.get("network_distance")
    print(f"[Q2] network_distance = {nd!r}  "
          f"({'matches #160 DISTANCE_3' if nd == 'DISTANCE_3' else 'DIFFERENT from #160'})")
    print(f"[Q1] is_relationship present={'is_relationship' in body} -> {body.get('is_relationship')!r}")
    inv_present = "invitation" in body
    print(f"[Q3] invitation present={inv_present} -> {json.dumps(body.get('invitation'), ensure_ascii=False)}")
    if not inv_present:
        print("[Q3] -> `invitation` ABSENT at baseline: it likely only appears once an "
              "invite is SENT/RECEIVED. If so, an acceptance-watch CAN read the "
              "PENDING->connected transition from THIS call once we send one.")
    print(f"[Q4] can_send_inmail present={'can_send_inmail' in body} -> {body.get('can_send_inmail')!r}")
    print(f"[Q5] connected_at present={'connected_at' in body} -> {body.get('connected_at')!r}; "
          f"is_self present={'is_self' in body} -> {body.get('is_self')!r}")

    print("\n===== DONE (read-only; no post, no invite, no DM, no sheet write) =====")


if __name__ == "__main__":
    main()
