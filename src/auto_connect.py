"""Auto-connect (T3) -- PURE selection core.

The auto-connector is the WORKFLOW that sends the top-N-by-ICP connection
requests per account per ET day. This module holds ONLY its pure, side-effect-
free selection logic (no Unipile call, no sheet write, no I/O) so the gating,
dedup, and cap arithmetic are unit-tested at the level they live, exactly like
detection.py's pure helpers. The I/O orchestrator + the workflow that sends are a
LATER step; this file must import nothing that touches the network or the sheet.

The load-bearing design decisions (docs/send_detection_poll_spec_2026-09-09.md,
ticket T3):

  * SEND ONLY PLAN-VERIFIED NOTES. The workflow never trusts a bare non-blank
    Connection_Draft -- the V2 pass only overwrote B/C rows, so non-B/C rows
    still hold OLD billed-generator drafts, and content cannot tell an old bridge
    from a V2 bridge. So a row is send-ready only once a PLAN pass has verified it
    (current KB-14.5, trimmed <cap, ranked) and stamped Connection_Status="ready".
    Old drafts are never stamped ready, so they can never be auto-sent.

  * ONE INVITE PER PERSON. An author holds several rows (Justin is L-0453 AND
    L-0514, same provider_id); dedup is by Author_Provider_ID, and a provider
    already invited on ANY row is skipped on all of them.

  * PER-ACCOUNT-TIER NOTE CAP. T1 verified LinkedIn rejects an over-length note
    (275 chars 400'd too_many_characters on the free testing account). Free tier
    <200, Premium <300.

  * 5 INVITES / ACCOUNT / ET DAY, best-ICP first.
"""
from __future__ import annotations

from datetime import date, datetime

from .core import ET

FREE_NOTE_CAP = 200
PREMIUM_NOTE_CAP = 300
DAILY_INVITE_CAP = 5
READY_STATUS = "ready"

# Premium accounts get LinkedIn's 300-char note limit; free accounts get <200
# (T1-verified 2026-09-09). We do NOT hold Derek's Unipile account_id in-repo
# (CLAUDE.md), so tier is keyed on Posted_By as a PROXY: known-premium display
# names below, everything else FREE. STATED AS A PROXY: a display name is editable
# free text; when Derek's account_id is known, add it to PREMIUM_ACCOUNT_IDS and
# prefer it. Fail-closed to the STRICTER free cap when unknown -- a note under 200
# is valid on both tiers, so misclassifying premium as free only over-tightens,
# never over-sends.
PREMIUM_POSTED_BY = {"derek luebbe"}
PREMIUM_ACCOUNT_IDS: set[str] = set()


def account_note_cap(posted_by: str, posted_by_account: str) -> int:
    """PURE. The connection-note character cap for the account that posted this
    row: PREMIUM_NOTE_CAP for a known-premium account, else FREE_NOTE_CAP. See
    the PREMIUM_* proxy note above for why this keys on the display name today."""
    acct = (posted_by_account or "").strip()
    name = (posted_by or "").strip().lower()
    if acct in PREMIUM_ACCOUNT_IDS or name in PREMIUM_POSTED_BY:
        return PREMIUM_NOTE_CAP
    return FREE_NOTE_CAP


def is_send_ready(row: dict) -> bool:
    """PURE. True iff the auto-connector may send this row's connection request:
      1. a plan pass stamped Connection_Status == "ready" (case-insensitive) --
         THE old-draft safeguard; a bare non-blank Connection_Draft is NOT enough;
      2. Connection_Request_Sent_Date is blank (not already invited);
      3. Connection_Draft is non-blank; and
      4. its length is under the account's cap.
    (4) is a belt-and-suspenders re-check of what the plan pass should already
    have trimmed -- the workflow refuses to send an over-cap note even if one were
    wrongly stamped ready, since LinkedIn 400s it (T1)."""
    if str(row.get("Connection_Status", "")).strip().lower() != READY_STATUS:
        return False
    if str(row.get("Connection_Request_Sent_Date", "")).strip():
        return False
    draft = str(row.get("Connection_Draft", "")).strip()
    if not draft:
        return False
    cap = account_note_cap(row.get("Posted_By", ""), row.get("Posted_By_Account", ""))
    return len(draft) < cap


def dedup_by_provider(candidates: list[dict], invited_providers: set[str]) -> list[dict]:
    """PURE. Collapse to ONE row per person (Author_Provider_ID). Drops, in one
    pass that preserves input order:
      - any provider already in `invited_providers` (invited on SOME row already,
        even one not among `candidates` -- the caller builds this from every row
        that has a Connection_Request_Sent_Date), so no person is double-invited;
      - later duplicates of a provider within `candidates` (the FIRST survives, so
        order `candidates` best-first before calling); and
      - blank-provider rows (an invite needs a provider_id -- fail-closed)."""
    seen = set(invited_providers)
    out: list[dict] = []
    for row in candidates:
        pid = str(row.get("Author_Provider_ID", "")).strip()
        if not pid or pid in seen:
            continue
        seen.add(pid)
        out.append(row)
    return out


def _et_date_of(stamp: str) -> date | None:
    """PURE. The ET calendar date of a Connection_Request_Sent_Date stamp, or
    None if it does not parse. The connector/T1 write `now_et().isoformat(
    timespec="seconds")` (tz-aware ET), which `fromisoformat` parses; a naive
    stamp is assumed ET; a bare ISO date is taken as-is. Anything else -> None,
    and an uncounted stamp does not consume a cap slot. That fail-open direction
    is acceptable because every stamp THIS pipeline writes parses; only a
    hand-typed oddity would miss, and the plan-ready gate + dedup are the primary
    guards, the daily cap the secondary."""
    text = (stamp or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ET)
    return dt.astimezone(ET).date()


def sent_today_by_account(rows: list[dict], today: date) -> dict[str, int]:
    """PURE. How many invites each account has ALREADY sent today (ET), read from
    Connection_Request_Sent_Date stamps across `rows`. Feeds the per-account daily
    cap. `today` is the current ET date (caller passes `now_et().date()`)."""
    counts: dict[str, int] = {}
    for row in rows:
        d = _et_date_of(str(row.get("Connection_Request_Sent_Date", "")).strip())
        if d is not None and d == today:
            acct = str(row.get("Posted_By_Account", "")).strip()
            counts[acct] = counts.get(acct, 0) + 1
    return counts


def order_candidates(candidates: list[dict]) -> list[dict]:
    """PURE. Best-ICP first: a STABLE sort by ICP_Rank ascending (lower number =
    stronger ICP; written by the plan pass). A missing or unparseable rank sorts
    LAST. Because the sort is stable, ties keep input order -- so until the
    ICP_Rank column exists every row ties and input order (which the caller can
    make 'freshest first') wins, a safe interim ordering."""
    def key(row: dict) -> int:
        raw = str(row.get("ICP_Rank", "")).strip()
        try:
            return int(float(raw))
        except (ValueError, TypeError):
            return 10 ** 9
    return sorted(candidates, key=key)


def pick_batch(ordered_candidates: list[dict], sent_today: dict[str, int],
               daily_cap: int = DAILY_INVITE_CAP) -> list[dict]:
    """PURE. From `ordered_candidates` (already best-first AND deduped), take up
    to `daily_cap` invites PER ACCOUNT this ET day, subtracting each account's
    `sent_today` count. Returns the rows to invite this run, in order. A candidate
    whose account is already at cap is SKIPPED, not a stop -- a lower-ranked
    candidate on a different account still gets its slot."""
    remaining: dict[str, int] = {}
    picks: list[dict] = []
    for row in ordered_candidates:
        acct = str(row.get("Posted_By_Account", "")).strip()
        if acct not in remaining:
            remaining[acct] = max(0, daily_cap - sent_today.get(acct, 0))
        if remaining[acct] > 0:
            picks.append(row)
            remaining[acct] -= 1
    return picks


def select(rows: list[dict], today: date) -> dict:
    """PURE. The whole selection, composed: from every Engagement Log row (each
    carrying `_sheet_row`), compute the invites to send this run. Returns a dict
    with the picks and the intermediate counts, so both the dry-run log and (T3
    step 4) the live sender read the SAME selection. No I/O -- the caller reads
    the sheet and passes `rows` + `today` (the current ET date)."""
    invited_providers = {
        str(r.get("Author_Provider_ID", "")).strip()
        for r in rows
        if str(r.get("Connection_Request_Sent_Date", "")).strip()
        and str(r.get("Author_Provider_ID", "")).strip()
    }
    candidates = [r for r in rows if is_send_ready(r)]
    deduped = dedup_by_provider(order_candidates(candidates), invited_providers)
    sent_today = sent_today_by_account(rows, today)
    picks = pick_batch(deduped, sent_today)
    return {
        "ready_candidates": len(candidates),
        "after_dedup": len(deduped),
        "sent_today": sent_today,
        "picks": picks,
    }


def run(cfg=None, *, dry_run: bool = True) -> dict:
    """I/O orchestrator (T3 step 3). DRY-RUN ONLY for now: it reads the
    Engagement Log, runs `select`, and LOGS the invites it WOULD send -- writing
    nothing, sending nothing. This is the safe way to verify dedup/cap/picks on
    live data before any real send. The live-send path is deliberately NOT in
    this function yet (T3 step 4 adds it behind the `autosend_connect` Config
    gate + real-send auth); calling with dry_run=False raises rather than
    silently doing nothing, so the gap is loud.

    Read-only: the ONLY thing it touches is a bulk Engagement Log read. It never
    calls Unipile (the workflow that runs it carries no UNIPILE key, so a send is
    impossible by construction, not merely unused)."""
    if not dry_run:
        raise NotImplementedError(
            "auto_connect.run live send is T3 step 4 (not wired). Run dry_run=True."
        )
    from . import sheets
    from .core import now_et, rows_to_dicts

    eng_schema = sheets.load_engagement_schema()
    rows = rows_to_dicts(sheets.get_values(eng_schema.all()), list(eng_schema.columns))
    for i, r in enumerate(rows):
        r["_sheet_row"] = i + 2

    sel = select(rows, now_et().date())
    picks = sel["picks"]
    print(f"DRY-RUN auto-connect: {sel['ready_candidates']} ready, "
          f"{sel['after_dedup']} after dedup, sent_today={sel['sent_today']}, "
          f"would send {len(picks)} (cap {DAILY_INVITE_CAP}/account/ET-day):")
    for p in picks:
        note = str(p.get("Connection_Draft", "")).strip()
        print(f"  row {p['_sheet_row']} {p.get('Author_Name','')!r} "
              f"acct={p.get('Posted_By_Account','')} "
              f"provider={p.get('Author_Provider_ID','')} note={len(note)}ch")
    return {
        "dry_run": True,
        "ready_candidates": sel["ready_candidates"],
        "after_dedup": sel["after_dedup"],
        "sent_today": sel["sent_today"],
        "would_send": len(picks),
        "picks": [
            {"row": p["_sheet_row"], "name": p.get("Author_Name", ""),
             "account": p.get("Posted_By_Account", ""),
             "provider": p.get("Author_Provider_ID", "")}
            for p in picks
        ],
    }
