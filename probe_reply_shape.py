"""Stage-6 gate probe [wayfinder #160, 2026-08-14]: confirm the Unipile
reply-read SHAPE against ONE live post we have already commented on, so the
detection stage is built against the real provider response, not the OpenAPI
spec (spec-vs-provider has burned this project before -- see
docs/unipile_capability_map.md and src/unipile.py's docstring on why
list_comments is deliberately unbuilt).

READ-ONLY BY CONSTRUCTION. It calls exactly two kinds of Unipile endpoint,
both GET:
  * resolve_post  -> GET /api/v1/posts/{activity_id}
  * comments      -> GET /api/v1/posts/{social_id}/comments
It never imports or calls post_comment, never writes the sheet, and the
workflow that runs it carries no ANTHROPIC/APIFY key, so neither a post nor a
billed model call is possible from here. The only side effect is a billed
Unipile READ against the account named below.

Target defaults to QID 391 (Keisha Averett) -- a Posted row whose author
replied to our comment, so the comment_id-filtered call actually has a reply
thread to return (that is the one question, Q2, that needs a reply to exist).
Override via the PROBE_* env vars / workflow inputs.

It answers the four load-bearing questions the docs research left open:
  Q1  Is the comment_id our POST returned (Posted_Comment_ID) the same string
      the comments-list endpoint returns as `id` for that same comment?
  Q2  Does ?comment_id=<ours> return the replies UNDER our comment, vs all
      top-level comments?
  Q3  Which `anyOf` Comment shape does LinkedIn actually return?
  Q4  Are the spec-optional fields (impressions_counter, thread_id,
      network_distance) actually populated on a real LinkedIn reply?
"""
from __future__ import annotations

import json
import os
import urllib.parse

from src.unipile import UnipileClient, HttpTransport, derive_base

# --- target (QID 391, Keisha Averett; overridable) ---------------------------
ACCOUNT_ID = os.environ.get("PROBE_ACCOUNT_ID", "rQIliTedRbOpg93c7373TA")
POST_URL = os.environ.get(
    "PROBE_POST_URL",
    "https://www.linkedin.com/posts/keisha-averett-a2270146_"
    "federal-science-of-reading-bill-advances-activity-7492565205286137856-duRs",
)
OUR_COMMENT_ID = os.environ.get("PROBE_COMMENT_ID", "7492928129771077632")


def _dump(label, resp):
    print(f"\n===== {label}: HTTP {resp.status} =====")
    if resp.body is None:
        print("(non-JSON body)")
        print(resp.text[:4000])
        return None
    text = json.dumps(resp.body, indent=2, ensure_ascii=False)
    print(text[:20000])
    if len(text) > 20000:
        print(f"...[truncated, {len(text)} chars total]")
    return resp.body


def _items(body):
    """Unipile list endpoints wrap rows under `items` (spec) -- fall back to a
    bare list or an `object`-less dict so the probe reports the real shape
    instead of assuming it."""
    if isinstance(body, dict):
        for key in ("items", "comments", "data"):
            if isinstance(body.get(key), list):
                return body[key], key
        return [], None
    if isinstance(body, list):
        return body, "(bare list)"
    return [], None


def main():
    print(f"account_id     = {ACCOUNT_ID}")
    print(f"post_url       = {POST_URL}")
    print(f"our comment_id = {OUR_COMMENT_ID}")

    client = UnipileClient(ACCOUNT_ID)
    social_id, comment_counter, author_provider_id = client.resolve_post(POST_URL)
    print(f"\nresolve_post -> social_id={social_id!r}  comment_counter={comment_counter}  author_provider_id={author_provider_id!r}")

    base = derive_base(os.environ["UNIPILE_DSN"])
    headers = {"X-API-KEY": os.environ["UNIPILE_API_KEY"], "accept": "application/json"}
    transport = HttpTransport()
    encoded = urllib.parse.quote(social_id, safe="")
    url = f"{base}/api/v1/posts/{encoded}/comments"

    # --- top-level comments: answers Q1, Q3, Q4, and reads our reply_counter ---
    top = transport.request(
        "GET", url, headers=headers,
        params={"account_id": ACCOUNT_ID, "limit": 100},
    )
    top_body = _dump("TOP-LEVEL comments (no comment_id filter)", top)

    ours = None
    if top_body is not None:
        rows, wrapper = _items(top_body)
        print(f"\n[Q3] list wrapper key = {wrapper!r}; {len(rows)} top-level rows")
        if rows:
            print(f"[Q3] first row keys   = {sorted(rows[0].keys())}")
        for row in rows:
            if str(row.get("id")) == OUR_COMMENT_ID:
                ours = row
                break
        # [Q1] is the id the list returns for our comment == our Posted_Comment_ID?
        if ours is not None:
            print(f"[Q1] MATCH: a top-level row has id == our Posted_Comment_ID ({OUR_COMMENT_ID})")
            print(f"[Q1] our comment keys = {sorted(ours.keys())}")
            print(f"[Q1] our reply_counter = {ours.get('reply_counter')!r}")
        else:
            ids = [str(r.get("id")) for r in rows]
            print(f"[Q1] NO top-level row equals our Posted_Comment_ID.")
            print(f"[Q1] top-level ids seen = {ids}")
            print("[Q1] -> either our comment is not top-level here, or the POST-time "
                  "id differs from the list id (would force fragile author+text matching)")

    # --- replies under OUR comment: answers Q2 (and Q4 on a real reply) --------
    replies = transport.request(
        "GET", url, headers=headers,
        params={"account_id": ACCOUNT_ID, "comment_id": OUR_COMMENT_ID, "limit": 100},
    )
    rep_body = _dump("REPLIES under our comment (?comment_id=<ours>)", replies)

    if rep_body is not None:
        rows, wrapper = _items(rep_body)
        print(f"\n[Q2] wrapper key = {wrapper!r}; {len(rows)} rows returned under comment_id filter")
        if rows:
            r0 = rows[0]
            print(f"[Q2] first reply keys = {sorted(r0.keys())}")
            details = r0.get("author_details") if isinstance(r0.get("author_details"), dict) else {}
            print(f"[Q4] network_distance = {details.get('network_distance')!r}")
            print(f"[Q4] impressions_counter present = {'impressions_counter' in r0}")
            print(f"[Q4] thread_id present           = {'thread_id' in r0}")
            print("[Q2] -> confirm these are replies UNDER our comment, not the "
                  "post's top-level comments (compare ids against the top-level list above)")
        else:
            print("[Q2] comment_id filter returned zero rows -- if this post has a known "
                  "reply, the filter semantics differ from the spec; re-check target")

    print("\n===== DONE (read-only; no post, no sheet write) =====")


if __name__ == "__main__":
    main()
