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
from src.core import (QUEUE, QUEUE_COLUMNS, QUEUE_TAB, SCORED,
                      SCORED_POSTS_COLUMNS, SCORED_POSTS_TAB, rows_to_dicts)

# Column sets per tab. Chosen for REVIEW, not completeness: the fields a human
# needs to judge whether a scoring decision was right, in the order they are
# needed. Post_Text last because it is long.
VIEWS = {
    SCORED_POSTS_TAB: (SCORED_POSTS_COLUMNS, [
        "Author_Name", "Author_Headline", "Post_Date", "Total_Score", "ACTION",
        "F1_Score", "F2_Score", "F3_Score", "F4_Score", "F5_Score",
        "ICP_Unverified", "Auto_Skip_Triggered", "Auto_Skip_Reason",
        "Comment_Status", "Suppression_Reason", "F4_Reason",
        "F1_Reason", "F2_Reason",
        "Comment_Suggestion", "Post_URL", "Post_Text",
    ]),
    # Posted_At, Posted_Comment_ID and Posted_By_Account ADDED 2026-08-12.
    #
    # WHY: this view could show WHETHER a row says Posted, and nothing about
    # when, as whom, or with what evidence. No workflow in this repo could
    # read those three cells -- sheet-maintenance reads Config only, and the
    # poster writes them without ever reading them back. So the column
    # `pacing.posted_today` actually counts (Posted_At) was unreadable, and
    # every posted-count claim had to be reconstructed from run summaries.
    #
    # That gap is not theoretical. On ET 2026-08-08 the daily cap was
    # overshot (28 against 25) because three already-Posted rows were
    # overwritten to "Skipped: superseded (...)" by a writer that exists
    # nowhere in this repository. Deciding whether the overwrite also
    # destroyed the EVIDENCE of those posts -- Posted_Comment_ID is only ever
    # written when Unipile returned an id -- is what sizes the fix, and it
    # could not be asked with the tools here. Posted_By_Account joins the
    # same set because a per-account count is meaningless without it.
    #
    # Read-only, like everything in this script.
    QUEUE_TAB: (QUEUE_COLUMNS, [
        "Queue_ID", "Author_Name", "Total", "ACTION", "Reviewer_Decision",
        "Reviewed_By", "Closer_Move", "Posted_Status", "Posted_At",
        "Posted_Comment_ID", "Posted_By_Account", "Generated_Comment",
    ]),
}
SCHEMAS = {SCORED_POSTS_TAB: SCORED, QUEUE_TAB: QUEUE}
POST_TEXT_CAP = 1800   # long enough to judge a post, short enough to scan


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
    if lo < 2:
        print(f"DUMP_FROM ({lo}) is row 1 or earlier -- row 1 is the header, "
              "there is nothing to dump there. Ask for row 2 or later.", file=sys.stderr)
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
    values = sheets.get_values(SCHEMAS[tab].rect(lo, hi))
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
