"""Refresh LinkedIn connection status (columns Q-V) on the Rural K-12 lead sheet.

For every row of "Master Prospects" with a profile URL in column H, classify
Derek's relationship to that person from Unipile and write six columns:

    Q LI Status        Connected / Pending / Not Invited / No LinkedIn URL
    R Invite Sent Date (Pending: approximate -- see below)
    S Connected Date   (exact: the relation's created_at)
    T LI Profile ID    (the ACo... provider id)
    U Last Checked     (this run, ET)
    V LI Notes

A row with no URL is "No LinkedIn URL" -- never matched by name.

LINKEDIN: READ-ONLY. Every Unipile call here is a GET: the account read (identity
guard), the relation list, the pending sent-invitation list, and -- only for a
URL whose slug is in neither list -- one SILENT profile read (notify=False) to
catch a changed vanity slug. Nothing is sent, withdrawn, or messaged.

SHEET: writes ONLY Q1:V<n>. A-P are read, never written. Before writing it
re-reads D and H and refuses if they moved since classification (a row shift
would put one person's status on another), refuses if Q1:V1 holds headers other
than ours, then reads Q:V back and compares.

Dates:
  - Invite Sent Date is LinkedIn's relative text ("Sent 2 weeks ago") turned into
    a date by Unipile, so it is approximate. A date already in column R is KEPT
    in preference to a fresh one: the estimate taken while the invite was young
    is the more precise one, and it survives the invite being accepted. Known
    miss: a withdrawn-and-resent invite keeps the first send's date.
  - Connected Date is the relation's created_at, converted to ET.

First run 2026-10-12 (Derek, ~9.8k relations): 18 Connected / 29 Pending /
3 Not Invited / 59 No LinkedIn URL.

Usage (needs UNIPILE_DSN, UNIPILE_API_KEY, GOOGLE_SERVICE_ACCOUNT_JSON; locally
`set -a; source ~/.config/huddle-up/unipile.env; set +a`):
    python3 refresh_li_status.py              # dry run: classify, print, save CSV
    python3 refresh_li_status.py --write      # also write Q:V and verify
"""
from __future__ import annotations

import argparse
import csv
import urllib.parse
from collections import Counter
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from src import sheets
from src.campaign_common import DEREK_ACCOUNT_ID
from src.unipile import UnipileClient

SPREADSHEET_ID = "17KeFQALDKg50nspdQ0TM1gSXAXEPrj2OnTvQq4U3de4"
TAB = "Master Prospects"
EXPECTED_ACCOUNT_NAME = "Derek Luebbe"
NAME_COL, URL_COL = 3, 7          # D, H (0-based)
URL_HEADER = "LinkedIn"
OUT_HEADERS = ["LI Status", "Invite Sent Date", "Connected Date",
               "LI Profile ID", "Last Checked", "LI Notes"]
ET = ZoneInfo("America/New_York")

CONNECTED, PENDING, NOT_INVITED, NO_URL = "Connected", "Pending", "Not Invited", "No LinkedIn URL"


def profile_slug(url: str) -> str:
    """PURE. Lower-cased, URL-decoded /in/<slug>, '' if the cell is not a
    profile URL."""
    v = (url or "").strip().rstrip("/")
    if "/in/" not in v:
        return ""
    v = v.split("/in/", 1)[1].split("/")[0].split("?")[0]
    return urllib.parse.unquote(v).lower().strip()


def _et_date_from_ms(ms) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).astimezone(ET).strftime("%Y-%m-%d")


def _et_date_from_iso(value: str) -> str:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(ET).strftime("%Y-%m-%d")


def unmatched_slugs(rows: list[list[str]], relations: list[dict], invites: list[dict]) -> list[str]:
    """PURE. Slugs in column H found in neither list -- the only profiles this
    script reads individually."""
    known = {(r.get("public_identifier") or "").lower() for r in relations}
    known |= {(i.get("invited_user_public_id") or "").lower() for i in invites}
    out = []
    for r in rows[1:]:
        s = profile_slug(r[URL_COL] if len(r) > URL_COL else "")
        if s and s not in known and s not in out:
            out.append(s)
    return out


def classify(rows: list[list[str]], relations: list[dict], invites: list[dict],
             resolved: dict[str, dict], checked: str,
             existing: list[list[str]] | None = None) -> list[list[str]]:
    """PURE. The Q:V block (header + one row per data row, in sheet order).
    `resolved` maps slug -> GET /users body, or {"error": text}. `existing` is
    the current Q:V block, used only to keep an earlier Invite Sent Date."""
    rel = {(r.get("public_identifier") or "").lower(): r for r in relations}
    rel_by_id = {r.get("member_id"): r for r in relations if r.get("member_id")}
    inv = {(i.get("invited_user_public_id") or "").lower(): i for i in invites}
    inv_by_id = {i.get("invited_user_id"): i for i in invites if i.get("invited_user_id")}
    existing = existing or []

    out = [list(OUT_HEADERS)]
    for n, r in enumerate(rows[1:], start=1):
        url = (r[URL_COL] if len(r) > URL_COL else "").strip()
        slug = profile_slug(url)
        status = sent = connected = pid = note = ""
        if not url:
            status = NO_URL
        elif not slug:
            status, note = NOT_INVITED, "Column H is not a /in/ profile URL; could not resolve"
        else:
            R, I, U = rel.get(slug), inv.get(slug), resolved.get(slug)
            if U and U.get("provider_id"):
                pid = U["provider_id"]
                R = R or rel_by_id.get(pid)
                I = I or inv_by_id.get(pid)
            if R:
                status, pid = CONNECTED, R.get("member_id", pid)
                if R.get("created_at"):
                    connected = _et_date_from_ms(R["created_at"])
                else:
                    note = "Connection date not provided by LinkedIn"
            elif I:
                status, pid = PENDING, I.get("invited_user_id", pid)
                if I.get("parsed_datetime"):
                    sent = _et_date_from_iso(I["parsed_datetime"])
                rel_text = I.get("date") or ""
                if rel_text and "today" not in rel_text.lower():
                    note = f'Sent date approximate (LinkedIn says "{rel_text}")'
            else:
                status = NOT_INVITED
                if U and "error" in U:
                    note = ("Profile could not be resolved (Unipile 422: recipient cannot be "
                            "reached); URL may be outdated") if "422" in U["error"] else \
                           f"Profile lookup failed: {U['error'][:120]}"
                elif U and (U.get("invitation") or {}).get("status") == "WITHDRAWN":
                    note = "Earlier invite was withdrawn; not currently pending"
        prior = existing[n] if n < len(existing) else []
        prior_sent = (prior[1] if len(prior) > 1 else "").strip()
        if status in (CONNECTED, PENDING) and prior_sent:
            sent = prior_sent
        out.append([status, sent, connected, pid, checked, note])
    return out


def _get(svc, a1: str) -> list[list[str]]:
    req = svc.spreadsheets().values().get(spreadsheetId=SPREADSHEET_ID, range=f"'{TAB}'!{a1}")
    return sheets._execute(req, idempotent=True).get("values", [])


def _pad(rows: list[list[str]], width: int, height: int) -> list[list[str]]:
    rows = [(list(r) + [""] * width)[:width] for r in rows]
    return rows + [[""] * width for _ in range(height - len(rows))]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--write", action="store_true", help="write Q:V to the sheet (default: dry run)")
    ap.add_argument("--csv", default="li_status_Q-V.csv", help="where to save the Q:V block")
    args = ap.parse_args()

    client = UnipileClient(DEREK_ACCOUNT_ID)
    acct = client.get_account()
    name = (acct.body or {}).get("name") if acct.status == 200 else None
    if name != EXPECTED_ACCOUNT_NAME:
        raise SystemExit(f"account {DEREK_ACCOUNT_ID} reads as {name!r} (HTTP {acct.status}), "
                         f"expected {EXPECTED_ACCOUNT_NAME!r}; refusing to classify")

    svc = sheets._service()
    rows = _get(svc, "A1:P")
    if len(rows[0]) <= URL_COL or rows[0][URL_COL].strip() != URL_HEADER:
        raise SystemExit(f"column H header is not {URL_HEADER!r}; sheet layout changed, refusing")
    existing = _get(svc, "Q1:V")

    relations = client.list_relations()
    invites = client.list_invitations_sent()
    print(f"account {name}: {len(relations)} relations, {len(invites)} pending sent invites")

    resolved: dict[str, dict] = {}
    for slug in unmatched_slugs(rows, relations, invites):
        try:
            resolved[slug] = client.get_user(slug, notify=False)
        except RuntimeError as e:
            resolved[slug] = {"error": str(e)}
    print(f"{len(resolved)} profile(s) read individually (silent)")

    checked = datetime.now(ET).strftime("%Y-%m-%d %H:%M ET")
    block = classify(rows, relations, invites, resolved, checked, existing)

    with open(args.csv, "w", newline="") as f:
        csv.writer(f).writerows(block)
    tally = Counter(r[0] for r in block[1:])
    c, p = tally[CONNECTED], tally[PENDING]
    print(f"{c} Connected / {p} Pending / {tally[NOT_INVITED]} Not Invited / "
          f"{tally[NO_URL]} No LinkedIn URL  (of {len(block) - 1} rows)")
    if c + p:
        print(f"acceptance {c}/{c + p} = {100 * c / (c + p):.1f}%")
    print(f"saved {args.csv}")
    if not args.write:
        print("dry run: sheet not written (pass --write)")
        return 0

    head = (existing[0] + [""] * 6)[:6] if existing else [""] * 6
    if any(head) and head != OUT_HEADERS:
        raise SystemExit(f"Q1:V1 holds {head}, not our headers; refusing to overwrite")
    now_rows = _get(svc, "A1:P")
    key = lambda rs: [tuple(_pad([r], 16, 1)[0][i] for i in (NAME_COL, URL_COL)) for r in rs]
    if key(now_rows) != key(rows):
        raise SystemExit("columns D/H changed during the run; refusing to write misaligned statuses")

    height = max(len(block), len(existing))   # blank out any stale rows below
    payload = _pad(block, 6, height)
    req = svc.spreadsheets().values().update(
        spreadsheetId=SPREADSHEET_ID, range=f"'{TAB}'!Q1:V{height}",
        valueInputOption="RAW", body={"values": payload})
    sheets._execute(req, idempotent=True)
    back = _pad(_get(svc, f"Q1:V{height}"), 6, height)
    if back != payload:
        raise SystemExit("read-back of Q:V does not match what was written")
    print(f"wrote and verified '{TAB}'!Q1:V{height}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
