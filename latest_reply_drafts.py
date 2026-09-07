"""Read-only: show the N latest reply drafts for authors who replied to us.

WHY THIS EXISTS. Derek wants to eyeball how the drafted replies are looking --
"give me the 10 latest reply drafts from authors who have replied to our
comments" (Brent, 2026-09-07). The Engagement Log carries, per lead, the
author's inbound reply (Author_Reply_Text/Author_Reply_Date) and the reply we
drafted back (Reply_Draft). Nothing in this repo could surface just those:
dump_rows.py has no Engagement Log view and wants a fixed row range, and every
other reader feeds a pipeline stage. This does one thing -- reads that tab and
prints the most recent drafts.

READ-ONLY BY CONSTRUCTION, same discipline as dump_rows.py:
  1. It calls sheets.get_values() and nothing else. No update/append/clear is
     imported or called in this file.
  2. Its workflow puts GOOGLE_SERVICE_ACCOUNT_JSON in the env and NOT
     ANTHROPIC_API_KEY or APIFY_TOKEN, so no billed model call or scrape is
     possible by construction.

"Latest" is keyed on Author_Reply_Date. That cell is human-friendly text
(detection.friendly_reply_date, e.g. "Wednesday, 5 August 2026, 2:39 PM ET"),
occasionally a raw ISO timestamp when the friendly formatter passed an
unparseable value through. We parse both shapes; anything we still can't parse
falls back to sheet-row order (the tab is append-only, so a later row is a
later capture), which keeps an unparseable date from silently sorting to the
top or bottom.

Run:  REPLY_DRAFTS_N=10 python latest_reply_drafts.py
"""
from __future__ import annotations

import os
import sys
from datetime import datetime

sys.path.insert(0, ".")
from src import sheets
from src.core import ENGAGEMENT_LOG_TAB, rows_to_dicts

# Friendly format written by detection.friendly_reply_date. Weekday and the
# day-of-month have no leading zero; strptime accepts a non-padded %d/%I on the
# platforms this runs on (Linux CI). Trailing " ET" is a literal in the string.
_FRIENDLY_FMT = "%A, %d %B %Y, %I:%M %p ET"


def _parse_reply_date(raw: str) -> datetime | None:
    """Best-effort parse of an Author_Reply_Date cell. Returns None when the
    cell is blank or in a shape we don't recognise -- the caller falls back to
    sheet-row order for those, never guessing a position."""
    text = (raw or "").strip()
    if not text:
        return None
    try:
        return datetime.strptime(text, _FRIENDLY_FMT)
    except ValueError:
        pass
    try:
        # friendly_reply_date passes an unparseable value through unchanged, so
        # a raw ISO (possibly trailing 'Z') can still land here. Drop tzinfo so
        # these sort alongside the (naive) friendly-format datetimes -- Python
        # refuses to order aware against naive, and this is a coarse recency
        # sort, not a precise cross-timezone comparison.
        return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def main() -> int:
    try:
        n = int(os.environ.get("REPLY_DRAFTS_N", "10"))
    except ValueError:
        print("REPLY_DRAFTS_N must be an integer.", file=sys.stderr)
        return 2
    if n < 1:
        print("REPLY_DRAFTS_N must be 1 or more.", file=sys.stderr)
        return 2

    values = sheets.get_values(f"'{ENGAGEMENT_LOG_TAB}'")
    if not values:
        print(f"'{ENGAGEMENT_LOG_TAB}' is empty.", file=sys.stderr)
        return 1
    header = [c.strip() for c in values[0]]
    rows = rows_to_dicts(values[1:], header)

    # An author who replied to our comment => Author_Reply_Text present; a
    # drafted reply back => Reply_Draft present. Both are required: the ask is
    # specifically for the DRAFTS, so a reply we haven't drafted for yet is out.
    candidates = []
    for i, r in enumerate(rows):
        reply_text = str(r.get("Author_Reply_Text", "") or "").strip()
        draft = str(r.get("Reply_Draft", "") or "").strip()
        if reply_text and draft:
            candidates.append((i, r, _parse_reply_date(r.get("Author_Reply_Date", ""))))

    total = len(candidates)
    # Newest first. Rows with a parsed date sort ahead of undated ones (an
    # undated row can't claim to be "latest"); ties and undated rows fall back
    # to sheet-row index (append-only tab => higher index is more recent).
    candidates.sort(key=lambda c: (c[2] is not None, c[2] or datetime.min, c[0]),
                    reverse=True)
    top = candidates[:n]

    print("=" * 78)
    print(f"{ENGAGEMENT_LOG_TAB}: {total} row(s) have BOTH an author reply and a "
          f"drafted reply.")
    print(f"Showing the {len(top)} latest by Author_Reply_Date.   "
          f"READ ONLY -- nothing written.")
    print("=" * 78)
    for rank, (idx, r, _dt) in enumerate(top, start=1):
        sheet_row = idx + 2  # +1 for header, +1 for 1-based sheet rows
        print(f"\n{'-' * 78}\n#{rank}  (Engagement Log row {sheet_row})")
        for col in ("Author_Name", "Author_Network_Distance", "Author_Reply_Date",
                    "Posted_By", "Posted_By_Account",
                    "Reply_Status", "Reply_Sent_Date", "Current_Status", "Post_URL"):
            val = str(r.get(col, "") or "").strip()
            if val:
                print(f"  {col:24} {val}")
        our_comment = str(r.get("Comment_Final", "") or "").strip()
        if our_comment:
            print(f"  Our comment:\n    {our_comment}")
        print(f"  Author's reply:\n    {r.get('Author_Reply_Text', '')}")
        print(f"  Reply draft:\n    {r.get('Reply_Draft', '')}")

    if total == 0:
        print("\nNo rows yet have both an author reply and a drafted reply.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
