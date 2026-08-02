"""Read-only row dump: show a slice of a sheet tab in the run log.

WHY THIS EXISTS. Reviewing the model's behaviour means reading the rows it
produced -- "go through 10 posts and ask whether the model is acting the way
we want" (Derek, 2026-08-02). Nothing in this repo could show a specific row
range: every reader either feeds the pipeline or writes a dedicated tab. This
does one thing, reads.

READ-ONLY BY CONSTRUCTION, at three levels:
  1. It calls sheets.get_values() and nothing else. There is no write path in
     this file -- no update_values, no append_rows, no batch_update_values,
     not even an import of them.
  2. Its workflow places GOOGLE_SERVICE_ACCOUNT_JSON in the env and NOT
     ANTHROPIC_API_KEY, so a billed model call is impossible by construction.
  3. It cannot reach Apify: no token, no import.

Run:  DUMP_TAB='Scored Posts' DUMP_FROM=957 DUMP_TO=966 python dump_rows.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, ".")
from src import sheets
from src.core import (QUEUE_COLUMNS, QUEUE_TAB, SCORED_POSTS_COLUMNS,
                      SCORED_POSTS_TAB, rows_to_dicts)

# Column sets per tab. Chosen for REVIEW, not completeness: the fields a human
# needs to judge whether a scoring decision was right, in the order they are
# needed. Post_Text last because it is long.
VIEWS = {
    SCORED_POSTS_TAB: (SCORED_POSTS_COLUMNS, [
        "Author_Name", "Author_Headline", "Post_Date", "Total_Score", "ACTION",
        "F1_Score", "F2_Score", "F3_Score", "F4_Score", "F5_Score",
        "ICP_Unverified", "Auto_Skip_Triggered", "Auto_Skip_Reason",
        "Comment_Status", "Suppression_Reason", "F4_Reason",
        "Comment_Suggestion", "Post_URL", "Post_Text",
    ]),
    QUEUE_TAB: (QUEUE_COLUMNS, [
        "Queue_ID", "Author_Name", "Total", "ACTION", "Reviewer_Decision",
        "Reviewed_By", "Closer_Move", "Posted_Status", "Generated_Comment",
    ]),
}
POST_TEXT_CAP = 1800   # long enough to judge a post, short enough to scan


def col_letter(n: int) -> str:
    """PURE: 1-indexed column number -> A1 letters. 26 -> Z, 27 -> AA.

    Replaces `chr(ord("A") + n - 1)`, which this file shipped with and which is
    correct only to 26. QUEUE_COLUMNS is 27 wide -- Human_Review_Notes landed at
    AA with P71 -- so that arithmetic produced chr(91) = "[" and every queue
    dump died with `Unable to parse range: 'Comment_Review_Queue'!A215:[234`.
    Scored Posts is 24 wide, so the bug was invisible on the only tab anyone
    had dumped, and shipped.

    Base-26 with no zero digit: 1..26 maps to A..Z with no symbol for "zero",
    which is why this is divmod(n - 1, 26) rather than divmod(n, 26)."""
    if n < 1:
        raise ValueError(f"column number must be 1 or more, got {n}")
    out = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(ord("A") + rem) + out
    return out


def main() -> int:
    tab = os.environ.get("DUMP_TAB", SCORED_POSTS_TAB).strip()
    try:
        lo = int(os.environ["DUMP_FROM"])
        hi = int(os.environ["DUMP_TO"])
    except (KeyError, ValueError):
        print("DUMP_FROM and DUMP_TO must be integer sheet row numbers.", file=sys.stderr)
        return 2
    if hi < lo:
        print(f"DUMP_TO ({hi}) is before DUMP_FROM ({lo}).", file=sys.stderr)
        return 2
    if hi - lo > 60:
        # A guard, not a limit for its own sake: this prints whole post bodies,
        # and a 500-row dump is unreadable in a run log rather than useful.
        print(f"Refusing {hi - lo + 1} rows -- this prints post bodies and is "
              "meant for a reviewable slice. Ask for 60 or fewer.", file=sys.stderr)
        return 2
    if tab not in VIEWS:
        print(f"No review view defined for tab {tab!r}. Known: {sorted(VIEWS)}",
              file=sys.stderr)
        return 2

    columns, view = VIEWS[tab]
    last_col = col_letter(len(columns))
    values = sheets.get_values(f"'{tab}'!A{lo}:{last_col}{hi}")
    rows = rows_to_dicts(values, columns)

    print("=" * 78)
    print(f"{tab} rows {lo}-{hi}  ({len(rows)} returned)   READ ONLY -- nothing written")
    print("=" * 78)
    for n, r in zip(range(lo, hi + 1), rows):
        print(f"\n{'-' * 78}\nROW {n}")
        for col in view:
            val = str(r.get(col, "") or "")
            if col == "Post_Text" and len(val) > POST_TEXT_CAP:
                val = val[:POST_TEXT_CAP] + f"... [truncated from {len(val):,} chars]"
            if not val.strip():
                continue          # blank cells are noise in a review dump
            if col in ("Post_Text", "F4_Reason", "Comment_Suggestion",
                       "Generated_Comment"):
                print(f"  {col}:\n    {val}")
            else:
                print(f"  {col:22} {val}")
    if len(rows) < hi - lo + 1:
        print(f"\nNOTE: asked for {hi - lo + 1} rows, sheet returned {len(rows)} -- "
              "the range runs past the last populated row.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
