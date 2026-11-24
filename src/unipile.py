"""Stage 3 of the multi-account posting plan [2026-08-06]: the Unipile HTTP
transport seam, extracted out of src/poster.py and check_account_health.py so
both callers stop duplicating the base-URL/header/status/shape logic and so
that logic finally gets tested at the level where it actually lives.

THE SEAM SITS AT THE RAW HTTP CALL, NOT AT THE CLIENT. `HttpTransport` is a
one-method adapter (`request`) that is the ONLY thing in this module (and,
after this change, the only thing anywhere in the posting path) that imports
`requests`. `UnipileClient` holds ALL the logic that used to live loose in
poster.py: base-URL derivation (the QID-53 scheme scar), path building,
`social_id` URL-encoding, status-code checks, response-shape validation. That
placement is deliberate, not incidental -- a sibling FAKE CLIENT (something
that hands back canned `(social_id, count)` tuples instead of a fake
transport) would let a test swap out the client and never touch any of that
logic at all: the DSN-scheme bug (QID 53, 2026-07-23) and the %-encoding path
would both still be completely untested, just as they were before this stage.
`FakeTransport` fakes the one thing that is genuinely external -- the network
-- and leaves every line of this module's own logic in the path a real test
exercises.

Environment reads (UNIPILE_DSN, UNIPILE_API_KEY) are LAZY: they happen inside
whichever method call first needs them, not at import time and not in
`__init__` unless `base`/`api_key` are already given. Importing this module,
or constructing a `UnipileClient` with `base=`/`api_key=` supplied explicitly,
never touches `os.environ` -- see the `python -c "import src.unipile"` check
in this stage's test plan, which is the whole point: a live-service-adjacent
module should be importable (by tests, by tooling) without the secrets it
needs only once it actually talks to Unipile.

NOT INCLUDED: a general `list_comments`. The multi-account plan listed one for
Stage 6 -- its response shape came only from Unipile's OpenAPI spec and had
never been executed against the live provider, and this project has already
been burned once by spec-vs-provider disagreement (see
docs/unipile_capability_map.md). Stage 6 deferred it for exactly that reason.

`list_comment_replies` NOW EXISTS (built Inbound Stage 4, wayfinder #170),
because #160's read-only probe (`docs/unipile_capability_map.md` §1a)
LIVE-CONFIRMED the shape first: `GET
/api/v1/posts/{social_id}/comments?account_id=<acct>&comment_id=<our
Posted_Comment_ID>` returns `{"object":"CommentList","items":[...]}`, replier
identity readable off `author_details.id`. This is still not the general
`list_comments` the plan sketched -- it is the narrow, already-verified read
of replies threaded under OUR OWN posted comment, and it exists only because
the shape was confirmed live before this method was written, not from the
spec alone.
"""
from __future__ import annotations

import json
import os
import urllib.parse
from dataclasses import dataclass

import requests

from .core import extract_activity_id
from .unipile_v2 import V2Api, is_v2_account_id


@dataclass(frozen=True)
class Response:
    """The transport boundary's return value -- everything `UnipileClient`'s
    logic needs, and nothing that ties it to `requests`. `body` is the parsed
    JSON (or `None` when the payload was not JSON at all, e.g. an HTML error
    page from a proxy in front of Unipile); `text` is the raw response text,
    kept alongside `body` because every error message in this module quotes
    the raw text, not the parsed body (a non-JSON error page has no body to
    quote from)."""
    status: int
    body: dict | None
    text: str


class HttpTransport:
    """Production adapter. Talks to the real Unipile API over `requests`.
    This class -- and only this class -- may import or call into `requests`;
    every other line in this module works purely off `Response`."""

    def request(self, method, url, *, headers, params=None, files=None, json=None, timeout=60) -> Response:
        # `json` and `files` are mutually exclusive: `files` sends
        # multipart/form-data, `json` sends an application/json body (requests
        # sets that Content-Type itself). The comment endpoint needs JSON when
        # it carries a `mentions` array -- multipart cannot express an array of
        # objects in a shape Unipile accepts (live 400, #402).
        r = requests.request(method, url, headers=headers, params=params, files=files, json=json, timeout=timeout)
        try:
            body = r.json()
        except (ValueError, json.JSONDecodeError):
            # ValueError already covers json.JSONDecodeError (a subclass), but
            # naming both is cheaper than a future reader having to check --
            # this line has one job and should say so on its face.
            body = None
        return Response(status=r.status_code, body=body, text=r.text)


class FakeTransport:
    """Test adapter. Never touches the network. Records every call it
    receives -- method, url, headers, params, files, timeout -- in
    `self.calls` (a list of dicts), so a test can assert on exactly what
    `UnipileClient` BUILT, not just on what it returned. Responses are
    supplied in advance via `queue()` (consumed in FIFO order, one per call)
    or, when a test needs the response to depend on the request, via
    `set_responder()`."""

    def __init__(self, responses: list[Response] | None = None):
        self.calls: list[dict] = []
        self._responses: list[Response] = list(responses) if responses else []
        self._responder = None

    def queue(self, response: Response) -> None:
        self._responses.append(response)

    def set_responder(self, fn) -> None:
        """`fn(method, url, *, headers, params, files, json, timeout) -> Response`,
        called instead of popping from the queue. Set once; overrides
        `queue()` entirely for the lifetime of this transport."""
        self._responder = fn

    def request(self, method, url, *, headers, params=None, files=None, json=None, timeout=60) -> Response:
        self.calls.append({
            "method": method, "url": url, "headers": headers,
            "params": params, "files": files, "json": json, "timeout": timeout,
        })
        if self._responder is not None:
            return self._responder(method, url, headers=headers, params=params, files=files, json=json, timeout=timeout)
        if not self._responses:
            raise AssertionError(f"FakeTransport: no queued response for {method} {url}")
        return self._responses.pop(0)


def derive_base(dsn: str) -> str:
    """PURE. Scheme-safe [2026-07-23, carried over from poster.py's
    `_unipile_base`]: the live UNIPILE_DSN secret is stored without a scheme
    ("api56.unipile.com:18612"), which `requests` rejects with "No connection
    adapters were found" -- discovered on the FIRST live post attempt (QID 53,
    first wake of Phase B). Prepend https:// when missing rather than
    requiring the secret to change. Exposed as a standalone function (not
    buried inside `UnipileClient`) so a test can exercise the exact derivation
    the client uses in production without needing a live env var or a full
    client construction."""
    dsn = dsn.strip().rstrip("/")
    if not dsn.lower().startswith(("http://", "https://")):
        dsn = "https://" + dsn
    return dsn


class UnipileClient:
    """One posting account's view of the Unipile API. `account_id` is a bare
    `str`, NOT a `PostingAccount` -- deliberate deviation from
    docs/multi_account_plan_2026-08-05.md's Stage 3 sketch (which wrote
    `UnipileClient(account: PostingAccount)`). The client needs exactly the
    one thing Unipile keys on (the id); requiring the richer `PostingAccount`
    value would force `poster.run()` to fabricate one before the roster is
    actually wired into posting (that wiring is Stage 5 of the plan, not done
    yet). Once the roster lands, callers pass `PostingAccount.account_id`
    here, not the object itself.

    `transport` defaults to a real `HttpTransport` -- production callers never
    pass one. `base`/`api_key`, when given, skip the env-var read entirely
    (see the module docstring on laziness); when omitted, `UNIPILE_DSN` /
    `UNIPILE_API_KEY` are read fresh on every call that needs them, not cached
    at construction time -- there is no live scenario where they change
    mid-process, but re-reading is free and keeps this module honest about
    never touching `os.environ` until a method that needs Unipile actually
    runs."""

    def __init__(self, account_id: str, *, transport: object | None = None,
                 base: str | None = None, api_key: str | None = None):
        self.account_id = account_id
        self._transport = transport if transport is not None else HttpTransport()
        self._base = base
        self._api_key = api_key

    def _v2(self) -> V2Api | None:
        """The v2 adapter when this account is a Unipile v2 account (`acc_...`,
        see src/unipile_v2.py), else None and the v1 code below runs unchanged.
        Per account, so one roster can mix v1 and v2 accounts. `base`/`api_key`
        given at construction pass through (they are then the v2 base/key)."""
        if not is_v2_account_id(self.account_id):
            return None
        return V2Api(self.account_id, self._transport, base=self._base, api_key=self._api_key)

    def _resolved_base(self) -> str:
        if self._base is not None:
            return self._base
        return derive_base(os.environ["UNIPILE_DSN"])

    def _headers(self) -> dict:
        key = self._api_key if self._api_key is not None else os.environ["UNIPILE_API_KEY"]
        return {"X-API-KEY": key, "accept": "application/json"}

    def get_account(self) -> Response:
        """GET {base}/api/v1/accounts/{account_id}. No params, no body.
        Returns the raw `Response` -- unlike `resolve_post`/`post_comment`,
        this call's caller (check_account_health.py) interprets status codes
        and shape itself (401 is ambiguous, 404 vs other-non-200 get
        different messages), so there is no single "raise on failure" this
        method could do on its caller's behalf without losing that
        branching."""
        v2 = self._v2()
        if v2 is not None:
            return v2.get_account()
        return self._transport.request(
            "GET",
            f"{self._resolved_base()}/api/v1/accounts/{self.account_id}",
            headers=self._headers(),
            timeout=60,
        )

    def resolve_post(self, post_url: str) -> tuple[str, int, str]:
        """Returns (social_id, current comment count, author_provider_id).
        Fresh resolve every time -- moved verbatim from poster.py's old
        `resolve_social_id`, only the transport underneath changed.
        `social_id` is read FRESH off this response and never derived from
        the URL (urn:li:ugcPost:... and urn:li:activity:... have both been
        observed live).

        The tuple widened (Inbound Stage 2, wayfinder #165) to also surface
        the POST AUTHOR's provider_id, read from this same response -- no
        extra request. The exact field the provider uses for this is
        UNCONFIRMED against the live API, so extraction is best-effort and
        defensive: it tries a few known-shaped paths and falls back to an
        empty string when none match. An empty string means "absent, fall
        back to name-match downstream" -- this never raises on a missing
        author."""
        v2 = self._v2()
        if v2 is not None:
            return v2.resolve_post(post_url)
        activity_id = extract_activity_id(post_url)
        if not activity_id:
            raise RuntimeError(f"No activity id extractable from {post_url}")
        resp = self._transport.request(
            "GET",
            f"{self._resolved_base()}/api/v1/posts/{activity_id}",
            headers=self._headers(),
            params={"account_id": self.account_id},
            timeout=60,
        )
        # Equivalent of the old `r.raise_for_status()`. A RuntimeError, not
        # `requests.HTTPError`, on purpose: raising the `requests` exception
        # type here would mean this LOGIC layer needs `requests` imported
        # after all, which is exactly the coupling this module exists to
        # remove (see the module docstring -- only HttpTransport imports
        # requests). Every other error in this class is already a
        # RuntimeError; this keeps the type consistent throughout.
        if not (200 <= resp.status < 300):
            raise RuntimeError(f"Unipile returned {resp.status} resolving {post_url}: {resp.text[:300]}")
        data = resp.body if isinstance(resp.body, dict) else {}
        social_id = data.get("social_id")
        if not social_id:
            raise RuntimeError(f"Resolve returned no social_id for {post_url}")
        author_provider_id = ""
        author_details = data.get("author_details")
        if isinstance(author_details, dict):
            candidate = author_details.get("id") or author_details.get("provider_id")
            if candidate:
                author_provider_id = str(candidate)
        if not author_provider_id:
            author = data.get("author")
            if isinstance(author, dict):
                candidate = author.get("id") or author.get("provider_id")
                if candidate:
                    author_provider_id = str(candidate)
            elif isinstance(author, str) and author:
                author_provider_id = author
        if not author_provider_id:
            candidate = data.get("author_provider_id")
            if candidate:
                author_provider_id = str(candidate)
        return social_id, int(data.get("comment_counter", 0) or 0), author_provider_id

    def list_comment_replies(self, social_id: str, comment_id: str) -> list[dict]:
        """GET the replies threaded under OUR OWN posted comment (Inbound
        Stage 4, wayfinder #170). `social_id` is the same resolve_post value
        every other method here uses (fresh off the resolve response, never
        derived from the URL); `comment_id` is OUR `Posted_Comment_ID` from
        the queue, not the replier's.

        Read-only: no state changes, nothing latches on a bad response. A
        non-2xx raises RuntimeError (same idiom as resolve_post -- not
        requests.HTTPError, so this logic layer stays free of a `requests`
        import). The live shape (#160, docs/unipile_capability_map.md §1a) is
        `{"object":"CommentList","items":[...]}`; a body that is not a dict,
        or has no `items` list, returns `[]` defensively rather than
        crashing a detection wake over a shape surprise -- detection must
        never halt posting, and a malformed body here is exactly the kind of
        surprise that should degrade to "no replies seen this wake", not an
        exception."""
        v2 = self._v2()
        if v2 is not None:
            return v2.list_comment_replies(social_id, comment_id)
        encoded = urllib.parse.quote(social_id, safe="")
        resp = self._transport.request(
            "GET",
            f"{self._resolved_base()}/api/v1/posts/{encoded}/comments",
            headers=self._headers(),
            params={"account_id": self.account_id, "comment_id": comment_id},
            timeout=60,
        )
        if not (200 <= resp.status < 300):
            raise RuntimeError(
                f"Unipile returned {resp.status} listing replies for comment "
                f"{comment_id} on {social_id}: {resp.text[:300]}"
            )
        body = resp.body
        if isinstance(body, dict) and isinstance(body.get("items"), list):
            return body["items"]
        return []

    def get_user(self, identifier: str, *, notify: bool = False) -> dict:
        """GET /api/v1/users/{identifier} -- the connection/relationship read
        live-verified in wayfinder #174 (docs/unipile_capability_map.md §1b).
        Read-only. `identifier` is the person's provider_id. Returns the
        parsed user body dict; a non-2xx raises RuntimeError (same idiom as
        resolve_post/list_comment_replies -- NOT requests.HTTPError, keeping
        this logic layer free of a requests import). A body that is not a
        dict returns {} defensively rather than crashing an
        acceptance-watch wake over a shape surprise.

        A profile read IS a LinkedIn profile visit (Unipile docs: `notify` =
        "whether the profile visit should be notified to the viewee", default
        false). notify=False (the default, what the acceptance-watch uses) keeps
        the visit silent; notify=True is the deliberate post-invite visit on
        free-tier accounts (auto_connect, Derek 2026-09-25). How LinkedIn surfaces
        a notified visit is UNVERIFIED live.

        A v2 (acc_) account ignores `notify`: v2's equivalent parameter is not
        documented, so the read stays silent (the default-closed side) rather
        than sending a guessed parameter. The post-invite visit therefore does
        not notify on a v2 account."""
        v2 = self._v2()
        if v2 is not None:
            return v2.get_user(identifier)
        encoded = urllib.parse.quote(identifier, safe="")
        resp = self._transport.request(
            "GET",
            f"{self._resolved_base()}/api/v1/users/{encoded}",
            headers=self._headers(),
            params={"account_id": self.account_id, **({"notify": "true"} if notify else {})},
            timeout=60,
        )
        if not (200 <= resp.status < 300):
            raise RuntimeError(
                f"Unipile returned {resp.status} reading user {identifier} "
                f"on account {self.account_id}: {resp.text[:300]}"
            )
        return resp.body if isinstance(resp.body, dict) else {}

    def list_invitations_sent(self, *, limit: int = 100) -> list[dict]:
        """GET /api/v1/users/invite/sent -- every PENDING connection invitation
        this account has SENT (LinkedIn returns only the still-pending ones).
        Read-only. Follows the response `cursor` until it is exhausted and
        returns the flat list of InvitationSent items -- each carries
        `invited_user_id` (the ACo... provider id), `invited_user_public_id`, and
        the invite `date`. Returns [] when nothing is pending.

        A non-2xx raises RuntimeError with the raw text (same idiom as
        `get_user`/`resolve_post` -- a RuntimeError, never requests.HTTPError, so
        this logic layer stays free of a `requests` import). The cursor walk is
        capped at `_MAX_PAGES` as a belt-and-suspenders guard: LinkedIn's pending
        count is small (hundreds at most, and 250/page), so a cursor that never
        clears is a provider bug, not a real page, and must not spin forever."""
        v2 = self._v2()
        if v2 is not None:
            return v2.list_invitations_sent(limit=limit)
        # LIVE CAP 100, NOT the spec's 250: `limit=250` returned a 400
        # errors/invalid_parameters ("maximum":100) on both accounts the first
        # time this ran live (2026-09-11), even though the OpenAPI spec advertises
        # a 250 max -- the same spec-vs-provider disagreement §1a/§1b warn about.
        # Clamp to 100 so a caller passing a spec-legal-but-provider-illegal value
        # can never re-trigger the 400.
        limit = min(limit, 100)
        _MAX_PAGES = 40
        items: list[dict] = []
        cursor: str | None = None
        for _ in range(_MAX_PAGES):
            params = {"account_id": self.account_id, "limit": limit}
            if cursor:
                params["cursor"] = cursor
            resp = self._transport.request(
                "GET",
                f"{self._resolved_base()}/api/v1/users/invite/sent",
                headers=self._headers(),
                params=params,
                timeout=60,
            )
            if not (200 <= resp.status < 300):
                raise RuntimeError(
                    f"Unipile returned {resp.status} listing sent invitations "
                    f"on account {self.account_id}: {resp.text[:300]}"
                )
            body = resp.body if isinstance(resp.body, dict) else {}
            page = body.get("items")
            if isinstance(page, list):
                items.extend(x for x in page if isinstance(x, dict))
            cursor = body.get("cursor") or None
            if not cursor:
                break
        return items

    def list_relations(self, *, limit: int = 100, max_pages: int = 500) -> list[dict]:
        """GET /api/v1/users/relations -- every 1st-degree connection of this
        account. Read-only. Each UserRelation carries `public_identifier`,
        `member_id` (the ACo... provider id) and `created_at` (epoch ms, the
        connection date).

        Live-run 2026-10-12 on Derek's account: 9,822 relations, ~99 pages at
        limit 100. The spec allows 1000/page, but /invite/sent's spec max was
        provider-illegal (see list_invitations_sent), so this stays at 100 until
        a larger page is observed to work.

        UNLIKE `_paged_items`, hitting `max_pages` with a cursor still set RAISES
        instead of returning a partial list. A truncated relation list makes
        connected people read as "not connected" with no error -- the opposite
        of failing closed. A non-2xx raises RuntimeError, same idiom as above."""
        url = f"{self._resolved_base()}/api/v1/users/relations"
        items: list[dict] = []
        cursor: str | None = None
        for _ in range(max_pages):
            params = {"account_id": self.account_id, "limit": limit}
            if cursor:
                params["cursor"] = cursor
            resp = self._transport.request("GET", url, headers=self._headers(),
                                           params=params, timeout=60)
            if not (200 <= resp.status < 300):
                raise RuntimeError(
                    f"Unipile returned {resp.status} listing relations "
                    f"on account {self.account_id}: {resp.text[:300]}"
                )
            body = resp.body if isinstance(resp.body, dict) else {}
            page = body.get("items")
            if isinstance(page, list):
                items.extend(x for x in page if isinstance(x, dict))
            cursor = body.get("cursor") or None
            if not cursor:
                return items
        raise RuntimeError(
            f"relations list still had a cursor after {max_pages} pages "
            f"({len(items)} read) on account {self.account_id}; refusing a partial list"
        )

    def post_comment(
        self, social_id: str, text: str, mentions: list[dict] | None = None
    ) -> str:
        """POST the comment. multipart/form-data, social_id URL-encoded in
        path. Returns Unipile comment_id. Moved verbatim from poster.py's old
        `post_comment`, except the URL-encoding now goes through
        `urllib.parse.quote` instead of `requests.utils.quote` -- identical
        behaviour (`requests.utils.quote` is itself a thin wrapper around
        urllib's `quote`), and it means this class has no need to import
        `requests` at all.

        `mentions` (#402) is an optional list of Unipile mention objects, each
        `{"name": <display name>, "profile_id": <ACo/ADo...>}` (LinkedIn only;
        docs/unipile_capability_map.md, Unipile sendComment reference). When a
        non-empty list is passed this method OWNS the placeholder anchoring: it
        prepends a single `{{0}}` to `text` (referencing `mentions[0]`) and
        sends the whole comment as an application/json body carrying
        `account_id`, `text` and `mentions` -- the placeholder and the array
        travel together so they can never fall out of sync. Only `mentions[0]`
        is ever referenced (v1 mentions the post author only), so exactly one
        `{{0}}` is emitted regardless of list length.

        WHY JSON, not multipart: the mention-free path below sends
        multipart/form-data (unchanged, as it has always posted). But an array
        of objects cannot be expressed in multipart in a shape Unipile's
        comment endpoint accepts -- a JSON-string multipart field returned a
        live 400 `errors/invalid_parameters` on the mentions param (#402, first
        real testing-account attempt). Unipile's own sendComment example sends
        `mentions` in an application/json body, so the mention path does too.

        When `mentions` is None or empty the payload is byte-for-byte the old
        text-only multipart form: same two fields, no placeholder, no JSON
        body. The caller degrades closed (passes None when it has no confident
        individual provider_id); this method adds no fallback of its own."""
        v2 = self._v2()
        if v2 is not None:
            return v2.post_comment(social_id, text, mentions)
        encoded = urllib.parse.quote(social_id, safe="")
        url = f"{self._resolved_base()}/api/v1/posts/{encoded}/comments"
        if mentions:
            resp = self._transport.request(
                "POST",
                url,
                headers=self._headers(),
                json={
                    "account_id": self.account_id,
                    "text": "{{0}} " + text,
                    "mentions": mentions,
                },
                timeout=60,
            )
        else:
            resp = self._transport.request(
                "POST",
                url,
                headers=self._headers(),
                files={"account_id": (None, self.account_id), "text": (None, text)},
                timeout=60,
            )
        if resp.status != 201:
            raise RuntimeError(f"Unipile returned {resp.status}: {resp.text[:300]}")
        body = resp.body if isinstance(resp.body, dict) else {}
        if body.get("object") != "CommentSent":
            raise RuntimeError(f"Unexpected Unipile body: {body}")
        return body.get("comment_id", "")

    def send_invite(self, provider_id: str, message: str | None = None) -> dict:
        """POST /api/v1/users/invite -- send a LinkedIn connection request FROM
        this account TO `provider_id`, with an optional note (`message`).
        Returns the parsed response body dict.

        ⚠️ SHAPE UNVERIFIED against the live provider. docs/unipile_capability_map.md
        §3 lists this endpoint from the OpenAPI spec ONLY; it has never been
        executed, and this project has been burned by spec-vs-provider disagreement
        before (§1a). This method is written to the best-known spec -- a JSON body
        of {provider_id, account_id, message} -- and T1's probe
        (`probe_send_invite.py`) is the make-or-break that confirms it live. A
        wrong field name or endpoint surfaces as a 4xx whose raw text this method
        raises verbatim, so the probe log shows exactly what to correct. Same
        status/body discipline as `post_comment` above.

        The note may NOT attach on a free LinkedIn seat (LinkedIn restricts
        connection-request notes by tier) -- that is a provider-side outcome the
        probe checks, not a failure this method can see."""
        v2 = self._v2()
        if v2 is not None:
            return v2.send_invite(provider_id, message)
        resp = self._transport.request(
            "POST",
            f"{self._resolved_base()}/api/v1/users/invite",
            headers=self._headers(),
            json={
                "provider_id": provider_id,
                "account_id": self.account_id,
                **({"message": message} if message else {}),
            },
            timeout=60,
        )
        if not (200 <= resp.status < 300):
            raise RuntimeError(
                f"Unipile returned {resp.status} inviting {provider_id} "
                f"on account {self.account_id}: {resp.text[:300]}"
            )
        return resp.body if isinstance(resp.body, dict) else {}

    # ---- Direct messages (Accreditation campaign, 2026-10-01) ----------------
    # ⚠️ ALL FOUR SHAPES BELOW ARE SPEC-ONLY, never executed against the live
    # provider (docs/unipile_capability_map.md §3 lists /chats and /messages
    # from the spec only). Same discipline as send_invite: a wrong field
    # surfaces as a raised 4xx with the raw text, never a silent success.

    def start_chat(self, provider_id: str, text: str) -> dict:
        """POST /api/v1/chats -- open (or continue) a 1:1 LinkedIn conversation
        with `provider_id` and send `text` as its first message. multipart/
        form-data with account_id, text, attendees_ids. Returns the body dict;
        the caller reads `chat_id` from it. A non-2xx raises RuntimeError."""
        resp = self._transport.request(
            "POST",
            f"{self._resolved_base()}/api/v1/chats",
            headers=self._headers(),
            files={"account_id": (None, self.account_id), "text": (None, text),
                   "attendees_ids": (None, provider_id)},
            timeout=60,
        )
        if not (200 <= resp.status < 300):
            raise RuntimeError(
                f"Unipile returned {resp.status} starting a chat with {provider_id} "
                f"on account {self.account_id}: {resp.text[:300]}"
            )
        return resp.body if isinstance(resp.body, dict) else {}

    def send_chat_message(self, chat_id: str, text: str) -> dict:
        """POST /api/v1/chats/{chat_id}/messages -- send `text` into an existing
        conversation. multipart/form-data with text. Returns the body dict. A
        non-2xx raises RuntimeError."""
        encoded = urllib.parse.quote(chat_id, safe="")
        resp = self._transport.request(
            "POST",
            f"{self._resolved_base()}/api/v1/chats/{encoded}/messages",
            headers=self._headers(),
            files={"text": (None, text)},
            timeout=60,
        )
        if not (200 <= resp.status < 300):
            raise RuntimeError(
                f"Unipile returned {resp.status} messaging chat {chat_id} "
                f"on account {self.account_id}: {resp.text[:300]}"
            )
        return resp.body if isinstance(resp.body, dict) else {}

    def _paged_items(self, url: str, params: dict, *, max_pages: int, what: str) -> list[dict]:
        """GET `url` following `cursor` until it clears or `max_pages` is hit.
        Returns the flat list of dict items. A non-2xx raises RuntimeError."""
        items: list[dict] = []
        cursor: str | None = None
        for _ in range(max_pages):
            page_params = dict(params, **({"cursor": cursor} if cursor else {}))
            resp = self._transport.request("GET", url, headers=self._headers(),
                                           params=page_params, timeout=60)
            if not (200 <= resp.status < 300):
                raise RuntimeError(
                    f"Unipile returned {resp.status} listing {what} "
                    f"on account {self.account_id}: {resp.text[:300]}"
                )
            body = resp.body if isinstance(resp.body, dict) else {}
            page = body.get("items")
            if isinstance(page, list):
                items.extend(x for x in page if isinstance(x, dict))
            cursor = body.get("cursor") or None
            if not cursor:
                break
        return items

    def list_chats(self, *, after: str | None = None, max_pages: int = 10) -> list[dict]:
        """GET /api/v1/chats -- this account's conversations, newest first,
        optionally only those active since `after` (ISO 8601). Read-only. Each
        1:1 chat is expected to carry `id` and `attendee_provider_id`."""
        params = {"account_id": self.account_id, "limit": 100}
        if after:
            params["after"] = after
        return self._paged_items(f"{self._resolved_base()}/api/v1/chats", params,
                                 max_pages=max_pages, what="chats")

    def list_chat_messages(self, chat_id: str, *, max_pages: int = 5) -> list[dict]:
        """GET /api/v1/chats/{chat_id}/messages -- the messages in one
        conversation. Read-only. Each is expected to carry `timestamp` and
        `is_sender` (1 when this account sent it)."""
        encoded = urllib.parse.quote(chat_id, safe="")
        return self._paged_items(f"{self._resolved_base()}/api/v1/chats/{encoded}/messages",
                                 {"limit": 100}, max_pages=max_pages, what=f"messages in chat {chat_id}")

    def send_reply(self, social_id: str, text: str, parent_comment_id: str) -> str:
        """POST a THREADED reply -- a reply to comment `parent_comment_id` under
        the post `social_id` -- and return the new reply's comment_id. Same
        `POST /posts/{social_id}/comments` multipart form as `post_comment`, PLUS
        a `comment_id` field naming the parent comment (that field is what turns a
        top-level comment into a reply).

        ⚠️ SHAPE UNVERIFIED against the live provider -- the `comment_id`-to-reply
        mapping comes from the OpenAPI spec only, never executed (like send_invite
        before T1). `probe_reply_send.py` is the make-or-break that confirms it: a
        wrong field or a comment that lands top-level instead of threaded shows in
        the probe. Same 201/CommentSent discipline as `post_comment`."""
        v2 = self._v2()
        if v2 is not None:
            return v2.send_reply(social_id, text, parent_comment_id)
        encoded = urllib.parse.quote(social_id, safe="")
        url = f"{self._resolved_base()}/api/v1/posts/{encoded}/comments"
        resp = self._transport.request(
            "POST",
            url,
            headers=self._headers(),
            files={
                "account_id": (None, self.account_id),
                "text": (None, text),
                "comment_id": (None, parent_comment_id),
            },
            timeout=60,
        )
        if resp.status != 201:
            raise RuntimeError(f"Unipile returned {resp.status}: {resp.text[:300]}")
        body = resp.body if isinstance(resp.body, dict) else {}
        if body.get("object") != "CommentSent":
            raise RuntimeError(f"Unexpected Unipile body: {body}")
        return body.get("comment_id", "")
