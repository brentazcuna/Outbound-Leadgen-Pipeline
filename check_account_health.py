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
  - Unipile: GET only (account lookup, resolve_social_id's post lookup, and
    [2026-11-24] the comment-replies, user-profile and sent-invitations
    reads). Never POST /comments, never send a reply or an invitation.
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
POSTER_READ = "poster read path: resolve_social_id on a real queue URL"
# [2026-11-24] The other three read routes the pipeline depends on, checked
# read-only so a Unipile v2 cutover is verified BEFORE detection, auto-reply
# and the connection log first touch them live. Each walks the same input its
# real caller uses (see the comments in _extra_reads()).
REPLIES_READ = "replies read path: list_comment_replies on a posted comment"
PROFILE_READ = "profile read path: get_user on the resolved post's author"
INVITES_READ = "invites read path: list_invitations_sent"
EXTRA_READS = (REPLIES_READ, PROFILE_READ, INVITES_READ)
DOWNSTREAM = ("shape", "sources", "identity", POSTER_READ) + EXTRA_READS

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


# [2026-11-24] How many posted comments check 8 walks back through looking for
# one that HAS replies. The first live run read a single comment with 0
# replies: the route was proven, the reply SHAPE never seen. Bounded because
# every step is two live reads (resolve + list) on the account under test.
REPLY_WALK_MAX = 6

# A well-formed comment id that belongs to nothing. Read once, only when every
# walked comment came back empty, to tell "the stored ids were recognised and
# simply have no replies" from "this route returns [] for ANY id" -- the open
# question for ids written through the v1 API. Informational, never a FAIL.
CONTROL_COMMENT_ID = "7000000000000000000"


def _posted_comments(rows: list[dict], limit: int = REPLY_WALK_MAX) -> list[tuple[str, str]]:
    """(Post_URL, Posted_Comment_ID) pairs of queue rows carrying both, NEWEST
    Queue_ID first, at most `limit`. These are exactly the pairs detection
    feeds to list_comment_replies (src/detection.py: resolve_post(Post_URL),
    then list_comment_replies(social_id, comment_id)), so the check exercises
    comment ids as they are actually stored -- including ids written through
    an EARLIER API version, which is the cutover question. Newest first
    because detection only watches recent comments (the reply-watch horizon).
    Rows with an unparseable Queue_ID are skipped, never raised on."""
    posted = [
        r for r in rows
        if str(r.get("Posted_Comment_ID", "")).strip()
        and str(r.get("Post_URL", "")).strip()
        and _qid(r.get("Queue_ID")) is not None
    ]
    posted.sort(key=lambda r: _qid(r["Queue_ID"]), reverse=True)
    return [(str(r["Post_URL"]).strip(), str(r["Posted_Comment_ID"]).strip())
            for r in posted[:max(0, limit)]]


def _pick_posted_comment(rows: list[dict]) -> tuple[str, str] | None:
    """The newest pair _posted_comments returns, else None."""
    pairs = _posted_comments(rows, 1)
    return pairs[0] if pairs else None


def assess_replies(replies) -> tuple[bool, str]:
    """PURE, never raises. list_comment_replies' result as detection reads it:
    a list, and every item carries a non-empty `id` and `author_details.id`
    (match_author_reply matches on the latter; a blank one never matches, so
    an author reply would be missed silently). An empty list PASSES -- most
    comments have no replies."""
    if not isinstance(replies, list):
        return False, f"not a list: {type(replies).__name__}"
    bad = []
    for i, r in enumerate(replies):
        d = r.get("author_details") if isinstance(r, dict) else None
        if not (isinstance(r, dict) and str(r.get("id", "") or "").strip()
                and isinstance(d, dict) and str(d.get("id", "") or "").strip()):
            bad.append(i)
    if bad:
        return False, f"{len(bad)} of {len(replies)} replies lack id/author_details.id (indexes {bad[:5]})"
    return True, f"{len(replies)} reply(ies), all with id + author_details.id"


def assess_user(user) -> tuple[bool, str]:
    """PURE, never raises. get_user's result as detection.is_accepted reads it:
    a dict with a non-empty `provider_id` and a non-empty `network_distance`
    -- `is_relationship` is derived from the distance, so a blank one means
    an accepted connection can never be recorded, silently."""
    if not isinstance(user, dict):
        return False, f"not a dict: {type(user).__name__}"
    pid = str(user.get("provider_id", "") or "").strip()
    nd = str(user.get("network_distance", "") or "").strip()
    if not pid or not nd:
        return False, f"provider_id={pid!r} network_distance={nd!r} (both must be non-empty)"
    return True, (f"provider_id={pid[:12]}... network_distance={nd} "
                  f"is_relationship={user.get('is_relationship')!r}")


def assess_invites(items) -> tuple[bool, str]:
    """PURE, never raises. list_invitations_sent's result as
    connection_queue_log indexes it: a list whose items each carry a non-empty
    `invited_user_id` or `invited_user_public_id` (an item with neither can
    never be reconciled to a sheet row). An empty list PASSES -- no pending
    invites is a normal state."""
    if not isinstance(items, list):
        return False, f"not a list: {type(items).__name__}"
    bad = [
        i for i, it in enumerate(items)
        if not (isinstance(it, dict)
                and (str(it.get("invited_user_id", "") or "").strip()
                     or str(it.get("invited_user_public_id", "") or "").strip()))
    ]
    if bad:
        return False, f"{len(bad)} of {len(items)} invitations lack invited_user_id/public_id (indexes {bad[:5]})"
    return True, f"{len(items)} pending sent invitation(s), all identifiable"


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
    name = POSTER_READ
    rows: list[dict] = []
    author_provider_id = ""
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
                social_id, comment_count, author_provider_id = unipile.UnipileClient(account_id).resolve_post(url)
                check(name, bool(social_id), f"url={url} social_id={social_id!r} comment_count={comment_count}")
            except Exception as exc:  # noqa: BLE001
                check(name, False, f"{type(exc).__name__}: {exc}")

    # 8-10. The other read routes. Reads only -- never a POST. When the
    # account itself was not retrievable these are SKIPPED, not run: every
    # one would fail for the same reason and bury the real verdict.
    if not fetched:
        for n in EXTRA_READS:
            skip(n, "account not retrievable -- see 'account retrievable' above")
    else:
        _extra_reads(account_id, rows, author_provider_id)

    print()
    print("ALL PASS" if not fails else f"FAILURES: {fails}")
    return 1 if fails else 0


def _report(name: str, result: tuple[bool, str]) -> None:
    ok, detail = result
    check(name, ok, detail)
    if ok and detail:
        print(f"INFO    {detail}")


def _extra_reads(account_id: str, rows: list[dict], author_provider_id: str) -> None:
    client = unipile.UnipileClient(account_id)

    # 8. Replies: detection's own pair -- resolve_post(Post_URL), then
    # list_comment_replies(social_id, Posted_Comment_ID) -- walked newest
    # first until a comment HAS replies, so the reply shape is actually seen.
    # Every listing read is assessed; a malformed one or a raise FAILS. SKIP
    # when no row has posted yet (a fresh queue).
    pairs = _posted_comments(rows)
    if not pairs:
        skip(REPLIES_READ, "no queue row carries Post_URL + Posted_Comment_ID")
    else:
        _replies_walk(client, pairs)
    _profile_and_invites(client, author_provider_id)


def _replies_walk(client, pairs: list[tuple[str, str]]) -> None:
    social_ids: dict[str, str] = {}
    url = comment_id = ""
    scanned = 0
    try:
        for url, comment_id in pairs:
            if url not in social_ids:
                social_ids[url] = client.resolve_post(url)[0]
            replies = client.list_comment_replies(social_ids[url], comment_id)
            scanned += 1
            ok, detail = assess_replies(replies)
            if not ok:
                check(REPLIES_READ, False, f"comment_id={comment_id}: {detail}")
                return
            if replies:
                _report(REPLIES_READ, (True,
                        f"comment {comment_id}: {detail} -- reply shape seen live "
                        f"({scanned} of {len(pairs)} posted comment(s) read)"))
                return
    except Exception as exc:  # noqa: BLE001
        check(REPLIES_READ, False, f"url={url} comment_id={comment_id}: {type(exc).__name__}: {exc}")
        return
    _report(REPLIES_READ, (True,
            f"0 replies on all {scanned} newest posted comment(s) -- route OK, "
            f"reply shape NOT observed live"))
    # The control read: informational only, so it can neither pass nor fail
    # the check. Its result is what makes the empty lists above mean something.
    first_sid = social_ids[pairs[0][0]]
    try:
        ctl = client.list_comment_replies(first_sid, CONTROL_COMMENT_ID)
        if isinstance(ctl, list) and not ctl:
            print("INFO    control: a made-up comment id ALSO returns [] -- this route "
                  "cannot tell a recognised stored id from an unknown one")
        else:
            print(f"INFO    control: a made-up comment id returned {type(ctl).__name__} "
                  f"len={len(ctl) if isinstance(ctl, list) else '?'} -- unexpected; read by hand")
    except Exception as exc:  # noqa: BLE001
        print(f"INFO    control: a made-up comment id is REJECTED ({type(exc).__name__}: "
              f"{str(exc)[:160]}) -- so the stored ids above were recognised")


def _profile_and_invites(client, author_provider_id: str) -> None:
    # 9. Profile: get_user on the author id check 7's resolve returned --
    # the same kind of id detection's acceptance watch passes. SKIP when
    # check 7 did not resolve a post (empty queue or its own failure).
    if not str(author_provider_id or "").strip():
        skip(PROFILE_READ, "no post author id -- check 7 did not resolve a post")
    else:
        try:
            _report(PROFILE_READ, assess_user(client.get_user(author_provider_id)))
        except Exception as exc:  # noqa: BLE001
            check(PROFILE_READ, False, f"{type(exc).__name__}: {exc}")

    # 10. Sent invitations: needs nothing from the queue, so it always runs.
    try:
        _report(INVITES_READ, assess_invites(client.list_invitations_sent()))
    except Exception as exc:  # noqa: BLE001
        check(INVITES_READ, False, f"{type(exc).__name__}: {exc}")


if __name__ == "__main__":
    sys.exit(main())
