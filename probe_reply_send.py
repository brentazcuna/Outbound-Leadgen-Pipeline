"""T2 threaded-reply probe [2026-09-09] -- the make-or-break for auto-reply.

Posts ONE real threaded reply (Justin, L-0453) via UnipileClient.send_reply ->
POST /posts/{social_id}/comments with a `comment_id` (parent) field, then logs
Reply_Sent_Date + Reply_Status. Confirms Unipile can post a REPLY to a comment
(not just a top-level comment) BEFORE the auto-reply sender (T2) is built -- the
same spec-vs-provider discipline T1 used for send_invite.

The parent is OUR top-level comment on Justin's post (Posted_Comment_ID from the
queue); his reply sits in that thread (thread_id == our comment id, capability
map 1a), so a reply into that thread continues the exchange.

SENDS + WRITES: needs UNIPILE_* AND GOOGLE_SERVICE_ACCOUNT_JSON. NO Anthropic/
Apify key. Idempotent: refuses if Reply_Sent_Date is already set. Row resolved by
Lead_ID (#205), never arithmetic on the number.
"""
from __future__ import annotations

import os

from src import sheets
from src.core import QUEUE, normalize_url, now_et
from src.unipile import UnipileClient

ACCOUNT_ID = os.environ.get("PROBE_ACCOUNT_ID", "rQIliTedRbOpg93c7373TA")
EXPECT_LEAD_ID = os.environ.get("PROBE_LEAD_ID", "L-0453")


def _resolve_row(eng_schema) -> int:
    lead_ids = sheets.get_values(eng_schema.col("Lead_ID"))
    matches = [
        i + 2 for i, row in enumerate(lead_ids)
        if (row[0] if row else "").strip() == EXPECT_LEAD_ID
    ]
    if len(matches) != 1:
        raise SystemExit(f"REFUSE: expected exactly 1 row for {EXPECT_LEAD_ID}, found {matches}")
    return matches[0]


def _posted_comment_id(post_url: str) -> str:
    """Our Posted_Comment_ID for this post, joined from the queue by normalized
    Post_URL (first non-blank match)."""
    urls = sheets.get_values(QUEUE.col("Post_URL"))
    cids = sheets.get_values(QUEUE.col("Posted_Comment_ID"))
    want = normalize_url(post_url)
    for i, u in enumerate(urls):
        if u and normalize_url(u[0]) == want:
            cid = cids[i][0].strip() if i < len(cids) and cids[i] else ""
            if cid:
                return cid
    return ""


def _cell(eng_schema, name, row) -> str:
    v = sheets.get_values(eng_schema.cell(name, row))
    return str(v[0][0]).strip() if v and v[0] and v[0][0] else ""


def main():
    eng_schema = sheets.load_engagement_schema()
    row = _resolve_row(eng_schema)
    print(f"resolved row = {row} (Lead {EXPECT_LEAD_ID})")

    if _cell(eng_schema, "Reply_Sent_Date", row):
        print(f"ALREADY SENT: Reply_Sent_Date set. Refusing (idempotent). No reply sent.")
        return

    post_url = _cell(eng_schema, "Post_URL", row)
    draft = _cell(eng_schema, "Reply_Draft", row)
    if not post_url or not draft:
        raise SystemExit(f"REFUSE: missing Post_URL ({bool(post_url)}) or Reply_Draft ({bool(draft)})")
    print(f"post_url = {post_url}")
    print(f"reply_draft ({len(draft)} chars) = {draft[:140]}...")

    client = UnipileClient(ACCOUNT_ID)
    social_id, _count, _author = client.resolve_post(post_url)
    parent = _posted_comment_id(post_url)
    if not parent:
        raise SystemExit("REFUSE: no Posted_Comment_ID found in queue for this post")
    print(f"social_id = {social_id}\nparent comment_id (ours) = {parent}")

    print("\n===== POST threaded reply (SENDS ONE PUBLIC REPLY) =====")
    new_id = client.send_reply(social_id, draft, parent)
    print(f"new reply comment_id = {new_id!r}")

    sheets.verify_engagement_schema_fresh(eng_schema)
    stamp = now_et().isoformat(timespec="seconds")
    sheets.update_values(eng_schema.cell("Reply_Sent_Date", row), [[stamp]])
    sheets.update_values(eng_schema.cell("Reply_Status", row), [["Sent (T2 probe)"]])
    print(f"\nlogged Reply_Sent_Date={stamp}, Reply_Status='Sent (T2 probe)'")
    print("VERIFY IN-APP: is our reply THREADED under Justin's reply, not a new top-level comment?")


if __name__ == "__main__":
    main()
