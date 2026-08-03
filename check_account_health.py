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
Run (needs UNIPILE_DSN, UNIPILE_API_KEY, GOOGLE_SERVICE_ACCOUNT_JSON):
    python check_account_health.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, ".")
import requests

from src import config as config_mod
from src import poster
from src import sheets
from src.core import QUEUE, QUEUE_COLUMNS, rows_to_dicts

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


def assess(account: dict) -> list[tuple[bool, str, str]]:
    """PURE -- no network, no I/O. Interprets one Unipile /accounts/{id}
    response dict into (ok, name, detail) triples for checks 4 (shape), 5
    (every source OK) and 6 (identity, always ok=True -- a REPORT, never a
    pass/fail: which account is *correct* is Derek's and Brent's call, not
    this script's, so it is surfaced and not settled).

    Never raises on a malformed/partial dict -- a missing connection_params
    (or a missing im within it) must still emit the identity line rather than
    KeyError, since an account genuinely missing that block is exactly the
    kind of surprise this check exists to surface, not crash on."""
    results: list[tuple[bool, str, str]] = []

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
    else:
        bad = [
            (s.get("id", "?"), s.get("status", "?"))
            for s in sources
            if s.get("status") not in SOURCE_STATUSES_OK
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
        # Blank/unparseable Queue_IDs are filtered BEFORE the sort, not left to
        # int(float(...)) to raise inside the key function -- a preflight that
        # dies on a traceback instead of printing FAILURES is worse than one
        # that quietly skips a malformed row. poster._queue_rows applies the
        # same filter for the same reason.
        and str(r.get("Queue_ID", "")).strip().isdigit()
    ]
    if approved:
        approved.sort(key=lambda r: int(r["Queue_ID"].strip()))
        return approved[0]["Post_URL"]
    for r in rows:
        if r.get("Post_URL", "").strip():
            return r["Post_URL"]
    return None


def main() -> int:
    # 1. Env present. Never print either value.
    dsn = os.environ.get("UNIPILE_DSN", "").strip()
    key = os.environ.get("UNIPILE_API_KEY", "").strip()
    check("env: UNIPILE_DSN present", bool(dsn))
    check("env: UNIPILE_API_KEY present", bool(key))
    if not (dsn and key):
        for name in ("account retrievable",) + DOWNSTREAM:
            skip(name, "UNIPILE_DSN/UNIPILE_API_KEY missing -- cannot reach Unipile")
        print()
        print("ALL PASS" if not fails else f"FAILURES: {fails}")
        return 1 if fails else 0

    # 2. Config reachable: config.load(), and cfg.unipile_account_id resolves
    # (the property raises when the key is missing; catch and FAIL with the
    # message).
    try:
        cfg = config_mod.load()
        account_id = cfg.unipile_account_id
        check("config: unipile_account_id resolves", True)
    except Exception as exc:  # noqa: BLE001 - any failure here is a real problem
        check("config: unipile_account_id resolves", False, f"{type(exc).__name__}: {exc}")
        for name in ("account retrievable",) + DOWNSTREAM:
            skip(name, "unipile_account_id unresolved -- cannot reach Unipile")
        print()
        print("ALL PASS" if not fails else f"FAILURES: {fails}")
        return 1 if fails else 0

    # 3. Account retrievable: GET {base}/api/v1/accounts/{account_id}.
    # Reuses poster._unipile_base() and poster._headers() -- do not re-derive
    # the scheme-prepend logic, that is a documented 2026-07-23 scar.
    account: dict | None = None
    try:
        r = requests.get(
            f"{poster._unipile_base()}/api/v1/accounts/{account_id}",
            headers=poster._headers(),
            timeout=60,
        )
        if r.status_code == 401:
            check("account retrievable", False, "key rejected (401)")
        elif r.status_code == 404:
            check("account retrievable", False, "no such account id (404)")
        elif r.status_code != 200:
            check("account retrievable", False, f"HTTP {r.status_code}: {r.text[:300]}")
        else:
            account = r.json()
            check("account retrievable", True)
    except Exception as exc:  # noqa: BLE001
        check("account retrievable", False, f"{type(exc).__name__}: {exc}")

    # 4-6. Shape, every source OK, identity -- computed by the pure assess()
    # from the plain dict just fetched.
    if account is None:
        for name in DOWNSTREAM[:3]:
            skip(name, "account not retrievable -- see 'account retrievable' above")
    else:
        for ok, name, detail in assess(account):
            if name == "identity":
                print(f"INFO  IDENTITY  {detail}")
            else:
                check(name, ok, detail)

    # 7. The poster's own read path: resolve_social_id on one real Post_URL,
    # oldest Approved-and-unposted queue row first, else any non-empty Queue
    # Post_URL. Proves resolve + social_id extraction end to end, not just
    # auth. SKIP (not FAIL) when the queue has no usable URL -- an empty
    # queue is the pipeline's normal paused state.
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
                social_id, comment_count = poster.resolve_social_id(url, account_id)
                check(name, bool(social_id), f"url={url} social_id={social_id!r} comment_count={comment_count}")
            except Exception as exc:  # noqa: BLE001
                check(name, False, f"{type(exc).__name__}: {exc}")

    print()
    print("ALL PASS" if not fails else f"FAILURES: {fails}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
