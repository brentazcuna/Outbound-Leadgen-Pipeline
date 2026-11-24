"""Unipile API **v2** adapter [2026-11-24], used by `src.unipile.UnipileClient`
for any account whose id is a v2 id (`acc_...`).

WHY AN ADAPTER, NOT A NEW CLIENT. Eleven call sites already read the v1 shapes
(`social_id`, `author_details.id`, `sources[].status`,
`connection_params.im.publicIdentifier`, `invited_user_id`, `is_relationship`,
...). This module calls the v2 routes and converts each v2 response back into the
v1 shape those callers read, so no caller changes and a roster can mix v1 and v2
accounts. Routing is per account in `UnipileClient._v2()`; the v1 code path is
untouched.

SOURCE OF THE SHAPES. Routes, bodies and response fields come from Unipile's v2
docs (developer.unipile.com/v2.0, the v1->v2 migration guide) and the generated
`unipile-python` SDK model docs, read 2026-11-24. NONE of it has been executed
against the live provider yet, and this project has been burned by
spec-vs-provider disagreement before (docs/unipile_capability_map.md §1a, the
list_invitations_sent 250-vs-100 limit). `account-health.yml` with
HEALTH_ACCOUNT_ID=<acc_...> is the first live read; treat any field this module
reads as UNCONFIRMED until that run shows it.

v2 essentials (all from the docs above):
  - base https://api.unipile.com/v2, no per-tenant DSN; every account-scoped
    route is /v2/{account_id}/...; auth header X-API-KEY, same as v1.
  - JSON bodies (v1's multipart comment form is gone).
  - Post ids: "Get a Post" accepts LinkedIn native ids (`activity:<n>`,
    `ugcPost:<n>`); every OTHER post route wants Unipile's own id, which is the
    `id` field of that Get a Post response. So resolve_post's returned id is the
    one the comment/reply routes take -- the same contract v1's `social_id` had.
  - The key is a separate secret, UNIPILE_V2_API_KEY: a v1 key is not valid on
    v2 and v2 lives in a different Unipile app.
"""
from __future__ import annotations

import os
import urllib.parse

from .core import ACTIVITY_ID_RE

V2_BASE_DEFAULT = "https://api.unipile.com/v2"

# v2 account `status` -> the v1 source-status vocabulary the health/monitor
# callers compare against ({"OK"} healthy; account_monitor also treats
# CONNECTING as benign). Only `running` maps to OK. Every other value, known or
# not, maps to something that is NOT OK, so an unrecognised status fails the
# health check instead of passing it.
_ACCOUNT_STATUS_TO_V1 = {
    "running": "OK",
    "errored": "ERROR",
    "disconnected": "CREDENTIALS",
    "degraded": "DEGRADED",
    "partial": "PARTIAL",
}

# v2 `specifics.network_distance` -> the v1 comment-author enum that
# detection.NETWORK_DISTANCE_LABELS keys on (v1 put DISTANCE_n on comment
# authors). get_user keeps the v2 value as-is, because v1's user read already
# used FIRST_DEGREE/SECOND_DEGREE there (backfill_providers compares FIRST_DEGREE).
_DISTANCE_TO_V1_COMMENT = {
    "FIRST_DEGREE": "DISTANCE_1",
    "SECOND_DEGREE": "DISTANCE_2",
    "THIRD_DEGREE": "DISTANCE_3",
    "OUT_OF_NETWORK": "OUT_OF_NETWORK",
}

_MAX_PAGES = 40


def is_v2_account_id(account_id: str) -> bool:
    """PURE. v2 account ids are prefixed `acc_` (every v2 doc example and the
    v2 dashboard); v1 ids never are. A proxy for "which API owns this account":
    it misses nothing today because the two apps issue disjoint id formats, but
    if Unipile ever issues unprefixed v2 ids this returns False and the call
    goes to v1, where it fails loudly (404/401) rather than silently."""
    return str(account_id or "").strip().startswith("acc_")


def native_post_id(post_url: str) -> str | None:
    """PURE. The LinkedIn native post id v2's Get a Post accepts --
    `ugcPost:<n>` when the URL names a ugcPost, else `activity:<n>` -- or None
    when the URL carries no id. Same regex as core.extract_activity_id, so a URL
    v1 could resolve is one v2 can resolve."""
    m = ACTIVITY_ID_RE.search(post_url or "")
    if not m:
        return None
    kind = "ugcPost" if m.group(0).lower().startswith("ugcpost") else "activity"
    return f"{kind}:{m.group(1)}"


def _d(x) -> dict:
    return x if isinstance(x, dict) else {}


def _specifics(user: dict) -> dict:
    return _d(_d(user).get("specifics"))


def account_to_v1(account: dict, me: dict | None) -> dict:
    """PURE. v2 Account (+ the optional /users/me profile) -> the v1 Account
    shape check_account_health / account_monitor / auto_reply read. `me` is the
    only source of the account's public identifier in v2 (the Account object no
    longer carries connection_params); when it is missing the identity fields
    are blank, which those callers already treat as "unavailable".

    `is_locked` overrides `status`: a locked account cannot be used through the
    API whatever its connection state, so it must not read as OK."""
    acc = _d(account)
    me = _d(me)
    raw_status = str(acc.get("status", "") or "")
    status = _ACCOUNT_STATUS_TO_V1.get(raw_status, raw_status.upper() or "UNKNOWN")
    if acc.get("is_locked") is True:
        status = "LOCKED"
    return {
        "object": "Account",
        "id": acc.get("id", ""),
        "type": str(acc.get("provider", "") or "").upper(),
        "name": acc.get("name", "") or me.get("display_name", ""),
        "sources": [{"id": acc.get("id", "?"), "status": status}],
        "connection_params": {"im": {
            "id": me.get("id", ""),
            # v1's im.username was the LinkedIn HANDLE, not the display name
            # (account-health printed "@Brent Azcuna" until 2026-11-24). v2's
            # /me carries the handle only as public_identifier.
            "username": me.get("public_identifier", ""),
            "publicIdentifier": me.get("public_identifier", ""),
        }},
        "v2": {"account": acc, "me": me},
    }


def comment_to_v1(c: dict) -> dict:
    """PURE. v2 Comment -> the v1 comment-list item detection / auto_reply read:
    `id`, `text`, `date`, `author` (display NAME string -- detection's
    name-fallback match reads it), and `author_details` {id, network_distance,
    profile_url, public_identifier}."""
    c = _d(c)
    a = _d(c.get("author"))
    nd = str(_specifics(a).get("network_distance", "") or "")
    return {
        "id": c.get("id", ""),
        "text": c.get("text", ""),
        "date": c.get("created_at", ""),
        "author": a.get("display_name", ""),
        "author_details": {
            "id": a.get("id", ""),
            "network_distance": _DISTANCE_TO_V1_COMMENT.get(nd, nd),
            "profile_url": a.get("profile_url", ""),
            "public_identifier": a.get("public_identifier", ""),
        },
        "v2": c,
    }


def user_to_v1(u: dict) -> dict:
    """PURE. v2 user profile -> the v1 fields callers read, ADDED onto the raw
    v2 body (nothing removed): `provider_id` (v2 renamed it `id`),
    `network_distance` (moved under `specifics`), `is_relationship` (True only
    for FIRST_DEGREE -- fail-closed, same as detection.is_connected), and
    `invitation.status` from `specifics.relation_request_status`."""
    u = dict(_d(u))
    sp = _specifics(u)
    nd = str(sp.get("network_distance", "") or "")
    out = dict(u)
    out["provider_id"] = u.get("id", "")
    out["network_distance"] = nd
    out["is_relationship"] = nd == "FIRST_DEGREE"
    rrs = str(sp.get("relation_request_status", "") or "")
    if rrs:
        out["invitation"] = {"status": rrs.upper()}
    return out


def relation_request_to_v1(r: dict) -> dict:
    """PURE. v2 RelationRequest (type=sent) -> the v1 InvitationSent item
    connection_queue_log indexes: `invited_user_id`, `invited_user_public_id`,
    `invited_user`, `date`."""
    r = _d(r)
    u = _d(r.get("user"))
    return {
        "id": r.get("id", ""),
        "invited_user_id": u.get("id", ""),
        "invited_user_public_id": u.get("public_identifier", ""),
        "invited_user": u.get("display_name", ""),
        "date": r.get("created_at", ""),
        "message": r.get("message", ""),
        "v2": r,
    }


def mention_text(text: str, mentions: list[dict] | None) -> str:
    """PURE. v2 has no `mentions` array: a mention is `@<id>` inline in the text
    (system id `ACo...` or public identifier). Mirrors v1's contract -- only
    mentions[0] is ever referenced, prepended once -- so the posted comment
    reads the same on both APIs. No usable id -> text unchanged (degrade closed;
    never a bare `@`)."""
    if mentions:
        pid = str(_d(mentions[0]).get("profile_id", "") or "").strip()
        if pid:
            return f"@{pid} {text}"
    return text


class V2Api:
    """The v2 half of `UnipileClient`. Same transport seam, same RuntimeError
    idiom, same lazy env reads (nothing touches os.environ until a call)."""

    def __init__(self, account_id: str, transport, *, base: str | None = None,
                 api_key: str | None = None):
        self.account_id = account_id
        self._transport = transport
        self._base = base
        self._api_key = api_key

    def _root(self) -> str:
        if self._base is not None:
            return self._base.rstrip("/")
        return os.environ.get("UNIPILE_V2_BASE", V2_BASE_DEFAULT).strip().rstrip("/")

    def _acct(self) -> str:
        return f"{self._root()}/{urllib.parse.quote(self.account_id, safe='')}"

    def _headers(self) -> dict:
        key = self._api_key if self._api_key is not None else os.environ["UNIPILE_V2_API_KEY"]
        return {"X-API-KEY": key, "accept": "application/json"}

    def _get(self, url, params=None):
        return self._transport.request("GET", url, headers=self._headers(), params=params, timeout=60)

    def _post(self, url, body):
        return self._transport.request("POST", url, headers=self._headers(), json=body, timeout=60)

    @staticmethod
    def _ok(resp) -> bool:
        return 200 <= resp.status < 300

    def get_account(self):
        """GET /v2/accounts/{id}, then (best-effort) GET /v2/{id}/users/me for
        the identity. Returns a transport `Response` like v1's: a non-2xx on the
        account read comes back RAW (the callers branch on 401/404 themselves);
        a 2xx comes back with its body converted to the v1 Account shape. A
        failed /users/me read only blanks the identity -- it never fails the
        health check, which is about the account, not the profile."""
        from .unipile import Response  # local: unipile imports this module
        resp = self._get(f"{self._root()}/accounts/{urllib.parse.quote(self.account_id, safe='')}")
        if not self._ok(resp) or not isinstance(resp.body, dict):
            return resp
        me = None
        try:
            me_resp = self._get(f"{self._acct()}/users/me")
            if self._ok(me_resp) and isinstance(me_resp.body, dict):
                me = me_resp.body
        except Exception:  # noqa: BLE001 - identity is a report line, never a failure
            me = None
        return Response(status=resp.status, body=account_to_v1(resp.body, me), text=resp.text)

    def resolve_post(self, post_url: str) -> tuple[str, int, str]:
        native = native_post_id(post_url)
        if not native:
            raise RuntimeError(f"No activity id extractable from {post_url}")
        resp = self._get(f"{self._acct()}/posts/{urllib.parse.quote(native, safe=':')}")
        if not self._ok(resp):
            raise RuntimeError(f"Unipile v2 returned {resp.status} resolving {post_url}: {resp.text[:300]}")
        data = _d(resp.body)
        post_id = data.get("id")
        if not post_id:
            raise RuntimeError(f"v2 resolve returned no id for {post_url}")
        author_id = str(_d(data.get("author")).get("id", "") or "")
        return str(post_id), int(data.get("comments_counter") or 0), author_id

    def list_comment_replies(self, post_id: str, comment_id: str) -> list[dict]:
        """CURSOR-paginated (`next_cursor`), like the other v2 lists.
        [2026-11-24] This was offset-paginated at first, on the docs' generic
        "use next_cursor if supported, else offset" note; the live API REJECTS
        `offset` on this route with 400 api/invalid_parameters, "This feature
        uses cursor for pagination" (account-health run 45382520534). Stops
        when there is no next_cursor or a page is empty; capped at
        _MAX_PAGES."""
        url = (f"{self._acct()}/posts/{urllib.parse.quote(post_id, safe='')}"
               f"/comments/{urllib.parse.quote(comment_id, safe='')}/replies")
        out: list[dict] = []
        cursor = None
        for _ in range(_MAX_PAGES):
            params = {"limit": 50}
            if cursor:
                params["cursor"] = cursor
            resp = self._get(url, params=params)
            if not self._ok(resp):
                raise RuntimeError(
                    f"Unipile v2 returned {resp.status} listing replies for comment "
                    f"{comment_id} on {post_id}: {resp.text[:300]}"
                )
            body = _d(resp.body)
            page = body.get("data")
            if isinstance(page, list):
                out.extend(comment_to_v1(c) for c in page if isinstance(c, dict))
            cursor = body.get("next_cursor") or None
            if not cursor or not page:
                break
        return out

    def get_user(self, identifier: str) -> dict:
        resp = self._get(f"{self._acct()}/users/{urllib.parse.quote(identifier, safe='')}")
        if not self._ok(resp):
            raise RuntimeError(
                f"Unipile returned {resp.status} reading user {identifier} "
                f"on account {self.account_id}: {resp.text[:300]}"
            )
        return user_to_v1(resp.body) if isinstance(resp.body, dict) else {}

    def list_invitations_sent(self, *, limit: int = 100) -> list[dict]:
        """GET /users/me/relation-requests?type=sent, cursor-paginated
        (`next_cursor`). The 100 clamp is carried over from v1's live cap; v2's
        own maximum is not documented."""
        limit = min(limit, 100)
        url = f"{self._acct()}/users/me/relation-requests"
        out: list[dict] = []
        cursor = None
        for _ in range(_MAX_PAGES):
            params = {"type": "sent", "limit": limit}
            if cursor:
                params["cursor"] = cursor
            resp = self._get(url, params=params)
            if not self._ok(resp):
                raise RuntimeError(
                    f"Unipile v2 returned {resp.status} listing sent invitations "
                    f"on account {self.account_id}: {resp.text[:300]}"
                )
            body = _d(resp.body)
            page = body.get("data")
            if isinstance(page, list):
                out.extend(relation_request_to_v1(r) for r in page if isinstance(r, dict))
            cursor = body.get("next_cursor") or None
            if not cursor or not page:
                break
        return out

    def _comment_id(self, resp) -> str:
        if resp.status != 201:
            raise RuntimeError(f"Unipile v2 returned {resp.status}: {resp.text[:300]}")
        cid = _d(resp.body).get("id")
        if not cid:
            raise RuntimeError(f"Unexpected Unipile v2 body: {resp.body}")
        return str(cid)

    def post_comment(self, post_id: str, text: str, mentions: list[dict] | None = None) -> str:
        url = f"{self._acct()}/posts/{urllib.parse.quote(post_id, safe='')}/comments"
        return self._comment_id(self._post(url, {"text": mention_text(text, mentions)}))

    def send_reply(self, post_id: str, text: str, parent_comment_id: str) -> str:
        url = (f"{self._acct()}/posts/{urllib.parse.quote(post_id, safe='')}"
               f"/comments/{urllib.parse.quote(parent_comment_id, safe='')}")
        return self._comment_id(self._post(url, {"text": text}))

    def send_invite(self, provider_id: str, message: str | None = None) -> dict:
        resp = self._post(
            f"{self._acct()}/users/me/relation-requests",
            {"user_id": provider_id, **({"message": message} if message else {})},
        )
        if not self._ok(resp):
            raise RuntimeError(
                f"Unipile returned {resp.status} inviting {provider_id} "
                f"on account {self.account_id}: {resp.text[:300]}"
            )
        return resp.body if isinstance(resp.body, dict) else {}
