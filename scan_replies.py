"""Reply scan [inbound-engagement strategy test, 2026-08-14]: across a batch of
comments we have already posted, find which ones the POST AUTHOR replied to, and
print the reply text -- so the #161 reply strategy can be dry-run against real
replies, and so we get the project's first-ever author-reply-rate measurement.

READ-ONLY BY CONSTRUCTION, exactly like probe_reply_shape.py. It calls only two
GET endpoints per target:
  * resolve_post -> GET /api/v1/posts/{activity_id}
  * comments     -> GET /api/v1/posts/{social_id}/comments?comment_id=<ours>
It never imports post_comment, never touches the sheet, and the workflow that
runs it carries ONLY the Unipile secrets (no ANTHROPIC/APIFY/GOOGLE key), so a
post, a billed model call, a scrape and any sheet write are all impossible by
construction. The only side effect is billed Unipile READS against the account.

Targets come from scan_targets.json (committed alongside; built off the queue's
Posted rows). Author-match is by normalized display name -- historical rows do
NOT carry the author provider_id yet (that is the #159 build item), so name is
the only signal available here; every reply is printed regardless so a human
makes the final author call.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.parse

from src.unipile import UnipileClient, HttpTransport, derive_base

ACCOUNT_ID = os.environ.get("SCAN_ACCOUNT_ID", "rQIliTedRbOpg93c7373TA")
MAX_TARGETS = int(os.environ.get("SCAN_MAX_TARGETS", "56"))

_TITLES = {"dr", "prof", "mr", "mrs", "ms", "phd", "edd", "med", "ma", "mba",
           "jr", "sr", "ii", "iii"}


def _norm_name(name: str) -> set[str]:
    """Lowercase alphabetic tokens minus titles/suffixes -- for a loose,
    order-independent author match (display names vary: 'Dr. Jane Roe, EdD'
    vs 'Jane Roe')."""
    toks = re.findall(r"[a-zA-Z]+", (name or "").lower())
    return {t for t in toks if t not in _TITLES and len(t) > 1}


def _looks_like_author(reply_author: str, row_author: str) -> bool:
    a, b = _norm_name(reply_author), _norm_name(row_author)
    if not a or not b:
        return False
    # author replies as themselves: require the smaller name set to be covered
    return a <= b or b <= a


def _items(body):
    if isinstance(body, dict):
        for key in ("items", "comments", "data"):
            if isinstance(body.get(key), list):
                return body[key]
        return []
    return body if isinstance(body, list) else []


def main() -> None:
    targets = json.load(open("scan_targets.json", encoding="utf-8"))[:MAX_TARGETS]
    print(f"account_id = {ACCOUNT_ID}")
    print(f"targets    = {len(targets)} posted comments (read-only scan)\n")

    client = UnipileClient(ACCOUNT_ID)
    base = derive_base(os.environ["UNIPILE_DSN"])
    headers = {"X-API-KEY": os.environ["UNIPILE_API_KEY"], "accept": "application/json"}
    transport = HttpTransport()

    scanned = author_hits = other_hits = errors = 0
    author_reply_rows = []

    for t in targets:
        qid, url, cid, row_author = (
            t["queue_id"], t["post_url"], t["comment_id"], t["author_name"])
        try:
            social_id, _ = client.resolve_post(url)
            encoded = urllib.parse.quote(social_id, safe="")
            resp = transport.request(
                "GET", f"{base}/api/v1/posts/{encoded}/comments",
                headers=headers,
                params={"account_id": ACCOUNT_ID, "comment_id": cid, "limit": 100},
            )
            scanned += 1
            if resp.body is None:
                print(f"[QID {qid}] non-JSON / HTTP {resp.status}: {resp.text[:160]}")
                errors += 1
                continue
            replies = _items(resp.body)
            if not replies:
                continue
            for r in replies:
                r_author = r.get("author", "")
                is_author = _looks_like_author(r_author, row_author)
                tag = "AUTHOR" if is_author else "other"
                if is_author:
                    author_hits += 1
                else:
                    other_hits += 1
                ad = r.get("author_details", {}) or {}
                print(f"\n===== REPLY [{tag}] on QID {qid} =====")
                print(f"  our comment id : {cid}")
                print(f"  post_url       : {url}")
                print(f"  row author     : {row_author}")
                print(f"  reply author   : {r_author}")
                print(f"  reply headline : {ad.get('headline')!r}")
                print(f"  network_dist   : {ad.get('network_distance')!r}")
                print(f"  provider_id    : {ad.get('id')!r}")
                print(f"  reply date     : {r.get('date')!r}")
                print(f"  reply text     : {r.get('text')!r}")
                if is_author:
                    author_reply_rows.append(qid)
            time.sleep(0.3)
        except Exception as exc:  # noqa: BLE001 -- keep scanning past one bad post
            errors += 1
            print(f"[QID {qid}] ERROR: {type(exc).__name__}: {str(exc)[:160]}")

    print("\n" + "=" * 60)
    print(f"SUMMARY: scanned={scanned}  author_reply_hits={author_hits}  "
          f"other_reply_hits={other_hits}  errors={errors}")
    print(f"AUTHOR-REPLY QIDs: {author_reply_rows}")
    if scanned:
        print(f"author-reply rate (this batch) = {author_hits}/{scanned} "
              f"= {author_hits / scanned:.1%}")


if __name__ == "__main__":
    main()
