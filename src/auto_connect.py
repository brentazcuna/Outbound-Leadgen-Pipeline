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

import random
from datetime import date, datetime, timedelta

from . import denylist as denylist_mod
from .core import ET

FREE_NOTE_CAP = 200
PREMIUM_NOTE_CAP = 300
# GLOBAL DEFAULT invite cap -- the fallback for an account with a blank
# Connect_Daily_Cap on the Accounts tab. Per-account caps are set THERE (col L),
# read via posting_account.load_roster() in run() and passed as caps_by_account;
# Brent=9, Derek=3, Adam=5 as of 2026-09-12. This constant only governs an
# account with no override. Kept conservative at 3 (the 2026-09-09 value): the
# cut to 3 was itself a misdiagnosis -- the 422 was cannot_resend_yet, a
# per-person RESEND cooldown from sheet<->LinkedIn drift (fixed by PRs #451/#446),
# NOT a volume throttle -- but 3 is a fine floor for an un-tuned new account.
# Realized rate is bounded below the cap by supply, connect_spacing_minutes
# (60-90), and <=1/account/wake x 9 piggyback wakes/day.
DAILY_INVITE_CAP = 3
READY_STATUS = "ready"

# Terminal status written to a row when LinkedIn refuses the invite as
# already-invited (either 422 subtype -- see is_already_invited_error). The
# label is subtype-agnostic on purpose: BOTH subtypes mean "already invited,
# do not resend", and the specific token stays in the Run_Log / alert detail.
# See is_already_invited_error + run()'s send loop (#446, extended 2026-09-13).
ALREADY_INVITED_STATUS = "Skipped: already invited"

# LinkedIn/Unipile 422 error-type tokens that mean "an invite to this recipient
# already exists / was sent recently -- do not resend". Matched as stable
# provider tokens, never on prose that could be reworded:
#   - cannot_resend_yet          -- cooldown after a recent invite (#446)
#   - already_invited_recently   -- "Should delay new invitation to this
#                                    recipient" (added 2026-09-13; live 422 on
#                                    Engagement Log row 208, Derek's account,
#                                    run 34731985736 -- it was looping unmatched)
_ALREADY_INVITED_TOKENS = ("cannot_resend_yet", "already_invited_recently")


def is_already_invited_error(message: str) -> bool:
    """PURE. True when a send_invite failure is LinkedIn refusing because the
    recipient was ALREADY INVITED (either 422 subtype in _ALREADY_INVITED_TOKENS
    -- a `cannot_resend_yet` cooldown or an `already_invited_recently` throttle).
    This must be treated as TERMINAL for the row (mark it skipped, LinkedIn as
    truth), NOT as a transient error to retry every wake: leaving the row `ready`
    is the #442 loop -- the sender re-picks it, 422s again, alerts every run, and
    burns a daily invite slot forever (issues #442/#446). Matched on the
    provider's stable error-type tokens, never on prose that could be reworded.
    Neither token proves a currently-pending invite, so the row is marked skipped
    (no send date fabricated)."""
    msg = message or ""
    return any(token in msg for token in _ALREADY_INVITED_TOKENS)

# Live send is restricted to these Unipile accounts until each is explicitly
# cleared for auto-send. Brent's TESTING account (rQIliTedRbOpg93c7373TA), Derek's
# real account (eKQKCexvSMGP3V5ss9GbQQ, cleared 2026-09-10), and Adam Spencer's
# real FREE account (jdyHpu_eTqeQbQWoQoaUaA, publicIdentifier adam-spencer-5221b6285,
# added 2026-09-11 (Brent), identity confirmed via account-health) are cleared for
# connection requests. A pick on any other account is skipped, never sent -- a
# second, independent gate on top of the autosend_connect Config flag (fail-closed:
# this allowlist only PERMITS; nothing sends until autosend_connect is flipped TRUE
# and notes are stamped ready).
ALLOWED_LIVE_ACCOUNTS = {
    "rQIliTedRbOpg93c7373TA",
    "eKQKCexvSMGP3V5ss9GbQQ",
    "jdyHpu_eTqeQbQWoQoaUaA",
}

# Premium accounts get LinkedIn's 300-char note limit; free accounts get <200
# (T1-verified 2026-09-09). Derek (Premium) is now a live sender, so his account
# id is added to PREMIUM_ACCOUNT_IDS below -- tier resolves by account id first
# (robust), with the Posted_By display name kept as a secondary PROXY. STATED AS
# A PROXY: a display name is editable free text. Fail-closed to the STRICTER free
# cap when unknown -- a note under 200 is valid on both tiers, so misclassifying
# premium as free only over-tightens, never over-sends. (This account id was
# already public in the connector's dry-run logs; it is NOT the poster's
# unipile_account_id, which stays Brent's testing account per CLAUDE.md.)
# Adam Spencer (jdyHpu_eTqeQbQWoQoaUaA) is a FREE account and is deliberately NOT
# listed here, so his connection notes fall to the stricter <200 free cap. Do not
# add him unless his account is upgraded to Premium.
PREMIUM_POSTED_BY = {"derek luebbe"}
PREMIUM_ACCOUNT_IDS: set[str] = {"eKQKCexvSMGP3V5ss9GbQQ"}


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
               daily_cap: int = DAILY_INVITE_CAP,
               caps_by_account: dict[str, int] | None = None) -> list[dict]:
    """PURE. From `ordered_candidates` (already best-first AND deduped), take up
    to the PER-ACCOUNT cap this ET day, subtracting each account's `sent_today`
    count. Returns the rows to invite this run, in order. A candidate whose
    account is already at cap is SKIPPED, not a stop -- a lower-ranked candidate
    on a different account still gets its slot.

    The cap for an account is `caps_by_account[acct]` when present (its Accounts-
    tab Connect_Daily_Cap override), else `daily_cap` (the global default). This
    is what makes per-account ceilings -- Brent 9, Derek 3, Adam 5 -- work off one
    selection pass; an account absent from `caps_by_account` falls to the global
    default, so the mechanism is fail-open to the default, never to zero."""
    caps = caps_by_account or {}
    remaining: dict[str, int] = {}
    picks: list[dict] = []
    for row in ordered_candidates:
        acct = str(row.get("Posted_By_Account", "")).strip()
        if acct not in remaining:
            cap = caps.get(acct, daily_cap)
            remaining[acct] = max(0, cap - sent_today.get(acct, 0))
        if remaining[acct] > 0:
            picks.append(row)
            remaining[acct] -= 1
    return picks


def select(rows: list[dict], today: date, daily_cap: int = DAILY_INVITE_CAP,
           caps_by_account: dict[str, int] | None = None,
           denied: "denylist_mod.Denylist | None" = None) -> dict:
    """PURE. The whole selection, composed: from every Engagement Log row (each
    carrying `_sheet_row`), compute the invites to send this run. Returns a dict
    with the picks and the intermediate counts, so both the dry-run log and the
    live sender read the SAME selection. `daily_cap` lets the live vertical slice
    run at 1 before opening to DAILY_INVITE_CAP. No I/O -- the caller reads the
    sheet and passes `rows` + `today` (the current ET date)."""
    invited_providers = {
        str(r.get("Author_Provider_ID", "")).strip()
        for r in rows
        if str(r.get("Connection_Request_Sent_Date", "")).strip()
        and str(r.get("Author_Provider_ID", "")).strip()
    }
    candidates = [r for r in rows
                  if is_send_ready(r) and not (denied and denied.row_denied(r))]
    deduped = dedup_by_provider(order_candidates(candidates), invited_providers)
    sent_today = sent_today_by_account(rows, today)
    picks = pick_batch(deduped, sent_today, daily_cap=daily_cap,
                       caps_by_account=caps_by_account)
    return {
        "ready_candidates": len(candidates),
        "after_dedup": len(deduped),
        "sent_today": sent_today,
        "picks": picks,
    }


def live_allowed(picks: list[dict], allowed_accounts: set[str]) -> tuple[list[dict], list[dict]]:
    """PURE. Split `picks` into (to_send, skipped) by the live-account allowlist:
    a pick whose Posted_By_Account is in `allowed_accounts` may be sent live;
    anything else is HELD BACK (dry-run-only accounts, e.g. Derek's real account
    until it is cleared). Preserves order within each list."""
    to_send: list[dict] = []
    skipped: list[dict] = []
    for p in picks:
        acct = str(p.get("Posted_By_Account", "")).strip()
        (to_send if acct in allowed_accounts else skipped).append(p)
    return to_send, skipped


# ---- Spacing (mirror the poster's next_post_not_before pacing) ----
# The daily cap bounds the DAY; spacing bounds the RATE. The live path sends at
# most ONE invite per account per wake, and only once the account's
# next_connect_not_before has passed, then advances that stamp by a random
# min..max_spacing_minutes draw. So even at daily_cap=5 a single wake never
# bursts -- 5 invites can only go out across 5 spaced wakes. Separate Config key
# from the poster's next_post_not_before so connecting and posting pace
# independently.
def next_connect_key(account_id: str) -> str:
    """PURE. The Config key holding an account's next-invite-not-before stamp.
    Always suffixed by account (no bare-key fallback -- the auto-connector is new,
    so there is no legacy cell to preserve, unlike the poster's npnb)."""
    return f"next_connect_not_before:{account_id}"


def parse_not_before(raw: str) -> datetime | None:
    """PURE. Parse a next_connect_not_before stamp to a tz-aware datetime, or
    None when blank/unparseable. A naive stamp is assumed ET (this pipeline's one
    timezone); an unparseable one returns None, which `is_spaced_out` treats as
    'no gate' -- fail-open, matching the poster, because the stamp is only ever
    written by this code as an ET isoformat, so a miss means a hand-edit."""
    text = (raw or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=ET)


def is_spaced_out(nnb: datetime | None, now: datetime) -> bool:
    """PURE. True when it is OK to send now: either no not-before stamp, or `now`
    has reached it. `now >= nnb` (inclusive), same boundary the poster's spacing
    gate uses."""
    return nnb is None or now >= nnb


def run(cfg=None, *, dry_run: bool = True, daily_cap: int = DAILY_INVITE_CAP) -> dict:
    """I/O orchestrator. Reads the Engagement Log, runs `select`, and either
    LOGS the picks (dry_run, the default) or SENDS them (dry_run=False).

    DRY-RUN: writes nothing, sends nothing -- the safe verification of
    dedup/cap/picks. The workflow that runs it carries no UNIPILE key, so a send
    is impossible by construction there.

    LIVE (dry_run=False): TWO independent gates, both fail-closed --
      1. `cfg.autosend_connect` must be TRUE (Config flag, defaults FALSE); and
      2. each pick's account must be in ALLOWED_LIVE_ACCOUNTS (Brent testing +
         Derek, both cleared for connection requests as of 2026-09-10).
    A pick that clears both is sent via `send_invite` and its
    Connection_Request_Sent_Date + Connection_Status logged. Fail-soft per pick
    (one bad invite is caught, recorded, alerted; the loop continues), same
    contract as detection.run. `daily_cap` starts the live slice at 1."""
    from . import posting_account, run_log, sheets
    from .core import now_et, rows_to_dicts

    eng_schema = sheets.load_engagement_schema()
    rows = rows_to_dicts(sheets.get_values(eng_schema.all()), list(eng_schema.columns))
    for i, r in enumerate(rows):
        r["_sheet_row"] = i + 2

    # Per-account invite ceilings from the Accounts tab's Connect_Daily_Cap (col
    # L). An account with a blank cell is simply absent here, so pick_batch falls
    # to the global `daily_cap` for it (fail-open to the default, never to zero).
    # A roster read failure is non-fatal: caps_by_account stays empty and every
    # account uses the global default -- the connector must not be halted by an
    # Accounts-tab hiccup, same fail-open spirit as the poster's load_roster.
    caps_by_account: dict[str, int] = {}
    try:
        for acct in posting_account.load_roster():
            if acct.connect_daily_cap is not None:
                caps_by_account[acct.account_id] = acct.connect_daily_cap
    except Exception as exc:  # noqa: BLE001 - Accounts-tab read must not halt the connector
        print(f"WARN: could not read Connect_Daily_Cap from Accounts tab ({exc}); "
              f"using global default {daily_cap} for all accounts.")

    now = now_et()
    # Do_Not_Comment denylist -- fail-open to EMPTY (deny nobody) if unreadable,
    # so an unreachable tab never halts the connector. Applied via select so both
    # the dry-run log and the live send drop denied authors identically.
    denied = denylist_mod.load()
    sel = select(rows, now.date(), daily_cap=daily_cap,
                 caps_by_account=caps_by_account, denied=denied)
    picks = sel["picks"]

    if dry_run:
        print(f"DRY-RUN auto-connect: {sel['ready_candidates']} ready, "
              f"{sel['after_dedup']} after dedup, sent_today={sel['sent_today']}, "
              f"would send {len(picks)} (cap {daily_cap}/account/ET-day):")
        for p in picks:
            note = str(p.get("Connection_Draft", "")).strip()
            print(f"  row {p['_sheet_row']} {p.get('Author_Name','')!r} "
                  f"acct={p.get('Posted_By_Account','')} "
                  f"provider={p.get('Author_Provider_ID','')} note={len(note)}ch")
        return {
            "dry_run": True, "ready_candidates": sel["ready_candidates"],
            "after_dedup": sel["after_dedup"], "sent_today": sel["sent_today"],
            "would_send": len(picks),
            "picks": [{"row": p["_sheet_row"], "name": p.get("Author_Name", ""),
                       "account": p.get("Posted_By_Account", ""),
                       "provider": p.get("Author_Provider_ID", "")} for p in picks],
        }

    # ---- LIVE SEND (dry_run=False) ----
    summary = {"dry_run": False, "autosend_connect": bool(getattr(cfg, "autosend_connect", False)),
               "picked": len(picks), "sent": 0, "skipped_account": 0, "errors": []}
    if not summary["autosend_connect"]:
        print("LIVE send REFUSED: autosend_connect Config flag is OFF. Nothing sent.")
        return summary

    to_send, held = live_allowed(picks, ALLOWED_LIVE_ACCOUNTS)
    summary["skipped_account"] = len(held)
    summary["skipped_spacing"] = 0
    for p in held:
        print(f"HELD (account not in live allowlist) row {p['_sheet_row']} "
              f"acct={p.get('Posted_By_Account','')} {p.get('Author_Name','')!r}")

    from . import config as _config_mod
    from .unipile import UnipileClient
    min_min, max_min = cfg.connect_spacing_minutes if cfg is not None else (120, 240)
    raw = getattr(cfg, "raw", {}) or {}
    sent_accounts: set[str] = set()  # SPACING gate A: at most ONE invite/account/wake
    for p in to_send:
        acct = str(p.get("Posted_By_Account", "")).strip()
        if acct in sent_accounts:
            summary["skipped_spacing"] += 1
            print(f"SPACED (already sent 1 this wake) row {p['_sheet_row']} acct={acct}")
            continue
        # SPACING gate B: this account's next-invite-not-before must have passed.
        nnb = parse_not_before(raw.get(next_connect_key(acct), ""))
        if not is_spaced_out(nnb, now):
            summary["skipped_spacing"] += 1
            print(f"SPACED (not before {nnb}) row {p['_sheet_row']} acct={acct}")
            continue
        provider = str(p.get("Author_Provider_ID", "")).strip()
        note = str(p.get("Connection_Draft", "")).strip() or None
        try:
            UnipileClient(acct).send_invite(provider, message=note)
            sheets.verify_engagement_schema_fresh(eng_schema)
            stamp = now.isoformat(timespec="seconds")
            sheets.update_values(eng_schema.cell("Connection_Request_Sent_Date", p["_sheet_row"]), [[stamp]])
            sheets.update_values(eng_schema.cell("Connection_Status", p["_sheet_row"]), [["Request sent (auto)"]])
            # Advance the spacing stamp: next invite from THIS account not before
            # now + a random min..max_spacing_minutes draw (reuses the poster's
            # min/max_spacing_minutes Config keys).
            nxt = now + timedelta(minutes=random.uniform(min_min, max_min))
            _config_mod.set_value(
                next_connect_key(acct), nxt.isoformat(timespec="seconds"),
                note="Auto-connect spacing: next invite not before (orchestrator-managed).",
            )
            sent_accounts.add(acct)
            summary["sent"] += 1
            print(f"SENT row {p['_sheet_row']} {p.get('Author_Name','')!r} acct={acct} at {stamp}; "
                  f"next not before {nxt.isoformat(timespec='seconds')}")
        except Exception as exc:  # noqa: BLE001 - fail-soft per pick, must never halt the batch
            # LinkedIn as truth (#446): a cannot_resend_yet is TERMINAL, not an
            # error to retry. Mark the row skipped so is_send_ready drops it --
            # otherwise it stays `ready`, is re-picked every wake, 422s forever,
            # alerts every run, and burns this account's daily slot (#442). No
            # send date is written (cannot_resend_yet is a cooldown, not proof of
            # a currently-pending invite). If the mark-skipped write itself fails,
            # fall through to the normal error path so nothing is lost silently.
            if is_already_invited_error(str(exc)):
                try:
                    sheets.verify_engagement_schema_fresh(eng_schema)
                    sheets.update_values(
                        eng_schema.cell("Connection_Status", p["_sheet_row"]),
                        [[ALREADY_INVITED_STATUS]])
                    summary["skipped_already_invited"] = summary.get("skipped_already_invited", 0) + 1
                    print(f"SKIPPED (cannot_resend_yet, terminal) row {p['_sheet_row']} "
                          f"{p.get('Author_Name','')!r} acct={acct}")
                    continue
                except Exception as exc2:  # noqa: BLE001 - the mark failed; report both, never lose it
                    exc = RuntimeError(f"cannot_resend_yet, and failed to mark row skipped: {exc2}")
            summary["errors"].append((p["_sheet_row"], f"{type(exc).__name__}: {exc}"))
            print(f"ERROR row {p['_sheet_row']}: {exc}")

    if summary["errors"]:
        run_log.alert(
            f"Auto-connect: {len(summary['errors'])} invite error(s)",
            "\n".join(f"Engagement Log row {r}: {e}" for r, e in summary["errors"]),
        )
    print(summary)
    return summary
