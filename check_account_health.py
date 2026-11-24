"""Read-only Unipile account-health preflight.

Why this exists (docs/handoff_2026-08-02.md open item 1): a wrong
unipile_account_id or a rotated/bad key is not caught until post time, and B2
latches after 2 consecutive failures -- so a typo costs the latch plus a
triage cycle. This is the "one GET via resolve_social_id, no writes, no
billing" check that was offered and not built. The handoff's five-cell
unpause list changes unipile_account_id to a new value; nothing has verified
that value or its key against Unipile yet. First contact is currently a live
post attempt -- this script exists to make first contact something safer.

READS ONLY. NEVER WRITES, NEVER SPENDS.
  - Sheet: config.load() and one Post_URL column read (QUEUE.all()). No
    update_values, no batch_update_values, no set_value, no trip_breaker.
  - Unipile: GET only (account lookup + resolve_social_id's post lookup).
    Never POST /comments.
  - ANTHROPIC_API_KEY and APIFY_TOKEN are absent from the workflow env, so a
    billed model call is impossible by construction -- the same guarantee
    smoke-sheets.yml documents for its own live checks.

The interpretation of one account payload (shape + per-source status +
identity) is a PURE function, assess(), so it is unit-testable with no
network -- see tests_logic.py. main() does all the I/O and printing; it never
interprets the account dict itself.

Modelled on smoke_sheets.py: PASS/FAIL/SKIP lines, skips are not failures,
exit 0 clean / 1 real problem.
Run (needs GOOGLE_SERVICE_ACCOUNT_JSON, plus the Unipile credentials for the
account under test -- UNIPILE_DSN + UNIPILE_API_KEY for a v1 account,
UNIPILE_V2_API_KEY for a v2 `acc_...` account; see unipile_env_names()):
    python check_account_health.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, ".")

from src import config as config_mod
from src import sheets
from src import unipile
from src.core import QUEUE, QUEUE_COLUMNS, rows_to_dicts
from src.unipile_v2 import is_v2_account_id

# Unipile's AccountSourceServiceStatus enum is
# OK | STOPPED | ERROR | CREDENTIALS | PERMISSIONS | CONNECTING. Only OK means
# ready; CREDENTIALS in particular is exactly the rotated-key failure this
# script exists to catch, and CONNECTING means "not yet", which for a
# pre-unpause preflight is also not ready.
SOURCE_STATUSES_OK = {"OK"}

# Everything downstream of the Unipile fetch, in report order. Named once so
# the two early-return paths cannot drift from the checks they stand in for.
DOWNSTREAM = ("shape", "sources", "identity",
              "poster read path: resolve_social_id on a real queue URL")

fails: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(("PASS  " if cond else "FAIL  ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        fails.append(name)


def skip(name: str, why: str) -> None:
    print(f"SKIP  {name}  [{why}]")


def unipile_env_names(account_id: str) -> tuple[str, ...]:
    """PURE. The env credentials the account under test needs [2026-11-24]:
    a Unipile v2 account (`acc_...`) talks to api.unipile.com/v2 with its own
    key and no DSN; anything else is v1 and needs the DSN + v1 key. Decided
    per account, AFTER the account is known, so checking a v2 account never
    fails on an absent v1 secret and vice versa."""
    if is_v2_account_id(account_id):
        return ("UNIPILE_V2_API_KEY",)
    return ("UNIPILE_DSN", "UNIPILE_API_KEY")


def assess(account: dict) -> list[tuple[bool, str, str]]:
    """PURE -- no network, no I/O. Interprets one Unipile /accounts/{id}
    response dict into (ok, name, detail) triples for checks 4 (shape), 5
    (every source OK) and 6 (identity, always ok=True -- a REPORT, never a
    pass/fail: which account is *correct* is Derek's and Brent's call, not
    this script's, so it is surfaced and not settled).

    Never raises, on any input. A malformed or partial payload is exactly the
    kind of surprise this check exists to SURFACE, not to crash on: a
    preflight that dies on a traceback prints no FAILURES line at all, and
    the operator is left with a red run and no verdict. So a non-dict
    `account`, a non-list `sources`, and non-dict entries within `sources`
    all report as a failed check rather than propagating."""
    results: list[tuple[bool, str, str]] = []

    if not isinstance(account, dict):
        return [
            (False, "shape", f"payload is not a JSON object: {type(account).__name__} {account!r:.120}"),
            (False, "sources", "no payload to read sources[] from"),
            (True, "identity", "unavailable -- payload is not a JSON object"),
        ]

    # 4. Shape: object == "Account" and type == "LINKEDIN". A MAIL or
    # WHATSAPP account under this id would resolve fine and post nothing.
    obj = account.get("object")
    typ = account.get("type")
    shape_ok = obj == "Account" and typ == "LINKEDIN"
    results.append((
        shape_ok, "shape",
        "" if shape_ok else f"expected object='Account' type='LINKEDIN', got object={obj!r} type={typ!r}",
    ))

    # 5. Every source OK. Empty sources is a FAIL, not a vacuous pass (same
    # trap as verify_header's empty column list) -- checked BEFORE iterating
    # the (possibly empty) list, and the loop below never stops at sources[0]:
    # it collects every offending source, not just the first.
    sources = account.get("sources")
    if not sources:
        results.append((False, "sources", "sources[] is empty -- no source to verify (vacuous pass trap)"))
    elif not isinstance(sources, list):
        results.append((False, "sources", f"sources is not a list: {type(sources).__name__}"))
    else:
        # A non-dict entry is reported, not skipped and not raised on: an
        # unreadable source is an unverified source, which is the same verdict
        # as a bad one.
        bad = [
            (s.get("id", "?"), s.get("status", "?")) if isinstance(s, dict) else ("?", f"unreadable entry {s!r:.60}")
            for s in sources
            if not (isinstance(s, dict) and s.get("status") in SOURCE_STATUSES_OK)
        ]
        results.append((
            not bad, "sources",
            "; ".join(f"source {sid}: status={status!r}" for sid, status in bad) if bad else "",
        ))

    # 6. Identity -- REPORT, never a pass/fail. Which account is *correct* is
    # Derek's and Brent's call, not this script's, so surface it loudly and
    # do not settle it.
    name = account.get("name", "")
    connection_params = account.get("connection_params") or {}
    im = connection_params.get("im") or {}
    username = im.get("username", "")
    public_identifier = im.get("publicIdentifier", "")
    results.append((
        True, "identity",
        f"comments would post as: {name} (@{username}) [publicIdentifier: {public_identifier}]",
    ))

    return results


def _qid(raw) -> int | None:
    """Queue_ID as the POSTER parses it -- int(float(x)) -- or None when it
    cannot be parsed at all. poster._select_fresh_target (src/poster.py:141)
    uses int(float(...)) bare and would raise; this returns None so the caller
    can filter instead."""
    try:
        return int(float(str(raw).strip()))
    except (TypeError, ValueError):
        return None


def _pick_queue_url(rows: list[dict]) -> str | None:
    """Oldest Approved-and-unposted queue row's Post_URL first (by Queue_ID),
    else any non-empty Queue Post_URL. Returns None when the queue has no
    usable URL at all -- an empty queue is the pipeline's normal paused
    state, so the caller SKIPs rather than FAILs on None."""
    approved = [
        r for r in rows
        if r.get("Reviewer_Decision", "").strip() == "Approve"
        and not r.get("Posted_Status", "").strip()
        and r.get("Post_URL", "").strip()
        # Unparseable Queue_IDs are filtered BEFORE the sort, not left to raise
        # inside the key function -- a preflight that dies on a traceback
        # instead of printing FAILURES is worse than one that skips a malformed
        # row.
        #
        # _qid MATCHES THE POSTER, deliberately: poster._select_fresh_target
        # sorts on int(float(...)), which accepts "3.0" -- and a numeric-
        # formatted Queue_ID column renders exactly that. An isdigit() filter
        # here would reject every row, empty this branch, and fall silently
        # through to the any-URL fallback, so check 7 would exercise a
        # different row than the poster would pick while still printing PASS.
        # The whole claim of check 7 is that it walks the POSTER'S read path.
        and _qid(r.get("Queue_ID")) is not None
    ]
    if approved:
        approved.sort(key=lambda r: _qid(r["Queue_ID"]))
        return approved[0]["Post_URL"]
    for r in rows:
        if r.get("Post_URL", "").strip():
            return r["Post_URL"]
    return None


def main() -> int:
    # 1. Env present. Never print any of these values. GOOGLE_SERVICE_ACCOUNT_JSON
    # is checked alongside the Unipile pair because check 2 reads the Config tab:
    # without it, a Sheets auth failure surfaces under a check named for
    # unipile_account_id and sends triage at the wrong system.
    # The Unipile credentials are checked further down, once the account under
    # test is known: which secrets it needs depends on whether it is a v1 or
    # a v2 account (unipile_env_names).
    check("env: GOOGLE_SERVICE_ACCOUNT_JSON present",
          bool(os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()))

    # 2. Config reachable: config.load(), and cfg.unipile_account_id resolves
    # (the property raises when the key is missing; catch and FAIL with the
    # message).
    try:
        cfg = config_mod.load()
        account_id = cfg.unipile_account_id
        check("config: Config tab readable and unipile_account_id resolves", True)
    except Exception as exc:  # noqa: BLE001 - any failure here is a real problem
        check("config: Config tab readable and unipile_account_id resolves", False, f"{type(exc).__name__}: {exc}")
        for name in ("account retrievable",) + DOWNSTREAM:
            skip(name, "unipile_account_id unresolved -- cannot reach Unipile")
        print()
        print("ALL PASS" if not fails else f"FAILURES: {fails}")
        return 1 if fails else 0

    # Optional override: HEALTH_ACCOUNT_ID (the workflow's `account_id` input)
    # points checks 3 and 7 at an ARBITRARY Unipile account instead of the live
    # Config one -- so an operator can verify a new account read-only (does this
    # id resolve? is it a LINKEDIN account? whose identity does it post as?)
    # BEFORE it is ever written into Config or enabled on the Accounts roster.
    # Blank/absent => check the live Config account, byte-for-byte as before.
    # The override changes only WHICH id is read; it never writes anything, and
    # it still needs Config readable above because check 7 walks the live queue.
    # account_id is a Unipile-internal id, not a secret (it already sits in the
    # Accounts tab), so unlike the env credentials it is safe to print here.
    override = os.environ.get("HEALTH_ACCOUNT_ID", "").strip()
    if override and override != account_id:
        print(f"INFO  ACCOUNT UNDER TEST  {override}  "
              f"[OVERRIDE via HEALTH_ACCOUNT_ID -- NOT the live Config account {account_id}]")
        account_id = override
    else:
        print(f"INFO  ACCOUNT UNDER TEST  {account_id}  [live Config unipile_account_id]")

    # 1b. Unipile credentials for THIS account's API version. Never print values.
    needed = unipile_env_names(account_id)
    missing = [n for n in needed if not os.environ.get(n, "").strip()]
    for n in needed:
        check(f"env: {n} present", n not in missing)
    if missing:
        for name in ("account retrievable",) + DOWNSTREAM:
            skip(name, f"{'/'.join(missing)} missing -- cannot reach Unipile")
        print()
        print("ALL PASS" if not fails else f"FAILURES: {fails}")
        return 1 if fails else 0

    # 3. Account retrievable: GET {base}/api/v1/accounts/{account_id}.
    # [2026-08-06] Goes through unipile.UnipileClient(account_id).get_account()
    # now -- the base-URL derivation (the scheme-prepend logic) and the header
    # shape are UnipileClient's job, not re-derived here. Do not re-derive
    # that logic; it is a documented 2026-07-23 scar (see unipile.derive_base).
    #
    # `fetched` is a separate flag from `account` ON PURPOSE. Collapsing them
    # -- testing `account is None` to decide whether a payload arrived -- makes
    # a 200 whose body is JSON `null` print "PASS account retrievable" and then
    # SKIP everything it was supposed to verify, ending in ALL PASS and exit 0
    # having verified nothing. That is the one outcome a preflight must never
    # produce, and the transcript contradicts itself on adjacent lines.
    account = None
    fetched = False
    try:
        resp = unipile.UnipileClient(account_id).get_account()
        # 401 is NOT only "bad key": Unipile returns it for
        # errors/invalid_credentials, errors/expired_credentials AND
        # errors/disconnected_account. Only the body's `type` separates them,
        # so the body is printed here as it is for every other status -- the
        # one ambiguous code is the last place to withhold the evidence.
        if resp.status == 401:
            check("account retrievable", False,
                  f"401 -- key rejected, credentials expired, or account disconnected: {resp.text[:300]}")
        elif resp.status == 404:
            check("account retrievable", False, f"404 -- no such account id: {resp.text[:300]}")
        elif resp.status != 200:
            check("account retrievable", False, f"HTTP {resp.status}: {resp.text[:300]}")
        else:
            account = resp.body
            fetched = True
            check("account retrievable", True)
    except Exception as exc:  # noqa: BLE001
        check("account retrievable", False, f"{type(exc).__name__}: {exc}")

    # 4-6. Shape, every source OK, identity -- computed by the pure assess()
    # from whatever the body turned out to be. assess() never raises, so a
    # list, a scalar or null reports as a failed check rather than a traceback
    # with no FAILURES line.
    if not fetched:
        for name in DOWNSTREAM[:3]:
            skip(name, "account not retrievable -- see 'account retrievable' above")
    else:
        for ok, name, detail in assess(account):
            if name == "identity":
                print(f"INFO  IDENTITY  {detail}")
            else:
                check(name, ok, detail)

    # 7. The poster's own read path: UnipileClient.resolve_post on one real
    # Post_URL, oldest Approved-and-unposted queue row first, else any
    # non-empty Queue Post_URL. Proves resolve + social_id extraction end to
    # end, not just auth. SKIP (not FAIL) when the queue has no usable URL --
    # an empty queue is the pipeline's normal paused state.
    name = DOWNSTREAM[-1]
    try:
        # rows_to_dicts maps BY POSITION, so a drifted Queue header would hand
        # _pick_queue_url some other column's contents and this check would
        # fail pointing at Unipile when the problem is the sheet. Header-check
        # first, inside this try, so drift reports as a clean FAIL here rather
        # than a traceback. Read-only: verify_schemas only reads row 1.
        sheets.verify_schemas(QUEUE)
        values = sheets.get_values(QUEUE.all())
        rows = rows_to_dicts(values, QUEUE_COLUMNS)
    except Exception as exc:  # noqa: BLE001
        check(name, False, f"{type(exc).__name__}: {exc}")
    else:
        url = _pick_queue_url(rows)
        if url is None:
            skip(name, "queue has no usable Post_URL -- an empty queue is the pipeline's normal paused state")
        else:
            try:
                social_id, comment_count, _author_provider_id = unipile.UnipileClient(account_id).resolve_post(url)
                check(name, bool(social_id), f"url={url} social_id={social_id!r} comment_count={comment_count}")
            except Exception as exc:  # noqa: BLE001
                check(name, False, f"{type(exc).__name__}: {exc}")

    print()
    print("ALL PASS" if not fails else f"FAILURES: {fails}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
