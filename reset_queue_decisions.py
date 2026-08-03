"""Clear Reviewer_Decision on a range of queue rows, and say why in the sheet.

WHY THIS EXISTS. `_closer_counts` (generation.py) builds the 30-day closer
census from rows where `Reviewer_Decision == "Approve"`, and P71 auto-approves
everything. So a diagnostic batch that never posted still tightens the P57/P59
budget for every batch generated after it. Measured 2026-08-02: drops went 3 ->
7 between two Stage A runs an hour apart, and reading that as a regression
would have been wrong. Before any before/after measurement, the previous
batch's decisions have to come off the books.

SCOPE, deliberately narrow -- this writes TWO columns and no others:
  Q  Reviewer_Decision  -> VOID_DECISION (see below)
  AA Human_Review_Notes -> an audit line saying who cleared it and why

WHY A SENTINEL AND NOT A BLANK [corrected 2026-08-02, after the first version
of this file shipped the blank and broke a live run]. Clearing the cell removed
the row from the closer census -- and put it straight back into
`verifier.read_pending()`, which selects on `not Reviewer_Decision.strip()`.
Voiding 30 rows therefore made 30 finished comments PENDING again, and the next
Stage 4 sent ~41 comments in one call at max_tokens=4000 and raised
"Verifier returned malformed or incomplete results". The reset caused the
outage it was written to prevent measuring.

The lesson is the checklist, not the constant: `Reviewer_Decision` has FOUR
consumers and a change to it has to be walked against all four.

  | consumer                        | matches                  | Void behaviour |
  |---------------------------------|--------------------------|----------------|
  | generation._closer_counts       | == "Approve"             | not counted    |
  | verifier.read_pending           | blank                    | not pending    |
  | queue_sync (:139)               | in ("Approve", "Reject") | ignored        |
  | poster candidates               | == "Approve"             | never posts    |

A sentinel is the only value inert to all four. Blank fails the second; "Reject"
fails the third and is a lie besides -- it would sync Comment_Status=Rejected,
which is TERMINAL on Scored Posts and would permanently kill posts nothing was
ever wrong with.

NOT touched, and each for a reason:
  - Posted_Status / Posted_At: the poster owns them. A row this script is
    willing to touch has never posted (it refuses otherwise, see below).
  - Comment_Status on Scored Posts: that is the ELIGIBILITY switch. Clearing a
    decision un-books a comment; clearing Comment_Status re-opens the post for
    regeneration, and the breaker-triage rails are explicit that re-opening is
    only correct after a material change. Two different decisions, so two
    different tools. This one is always safe; that one is a judgement call.
  - Reviewed_By / Reviewed_At: left as the audit trail of what actually
    happened. A blank decision beside `verifier_v7` is an honest state --
    "decided, then deliberately un-decided" -- and erasing it would destroy the
    only record that the verifier ever saw the row.
  - breaker_tripped: clearing the latch is the RESUME action and stays a
    human's deliberate call, per the runbook's "always the LAST step".

REFUSES rather than guesses, on any of:
  - a row whose Posted_Status is non-empty (posted, failed, or mid-post): the
    sheet cannot tell you whether a comment reached LinkedIn, and a row with a
    posting history is not a diagnostic row.
  - a Queue_ID outside the requested range appearing inside it (schema drift).
  - a read-back that does not match what was written.

The Apps Script trigger fires on a human flipping `Actioned` in the UI. This
writes via the API and touches neither `Actioned` nor the Engagement Log, so
there is no double-append path here.

Run:  RESET_FROM=216 RESET_TO=245 RESET_REASON='P73 A/B' python reset_queue_decisions.py
      RESET_APPLY=1 to actually write; default is a dry run that shows the plan.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime

sys.path.insert(0, ".")
from src import sheets
from src.core import QUEUE, QUEUE_COLUMNS, QUEUE_TAB, rows_to_dicts

DECISION_COL = QUEUE.letter("Reviewer_Decision")    # Reviewer_Decision
# Any string that is neither blank nor "Approve"/"Reject" is inert to all four
# consumers above. Self-describing on purpose: a human reading column Q should
# not have to look this up.
VOID_DECISION = "Void_Diagnostic"
NOTES_COL = QUEUE.letter("Human_Review_Notes")      # Human_Review_Notes
MAX_ROWS = 60         # same ceiling as dump_rows: this is a surgical tool


def plan(rows: list[dict], lo: int, hi: int, reason: str, stamp: str
         ) -> tuple[list[dict], list[str]]:
    """PURE: (batchUpdate payload, refusals). Data in, data out, so the row ->
    range mapping is unit-testable without a sheet. Returns refusals rather
    than raising so the caller can show every problem at once instead of
    surfacing them one run at a time."""
    updates: list[dict] = []
    refusals: list[str] = []
    for r in rows:
        qid = str(r.get("Queue_ID", "")).strip()
        if not qid:
            continue
        try:
            qid_n = int(float(qid))
        except ValueError:
            refusals.append(f"row {r['_sheet_row']}: unparseable Queue_ID {qid!r}")
            continue
        if not (lo <= qid_n <= hi):
            refusals.append(
                f"row {r['_sheet_row']}: Queue_ID {qid_n} is outside the "
                f"requested {lo}-{hi} -- the sheet is not laid out the way this "
                "call assumed, so nothing is written"
            )
            continue
        posted = str(r.get("Posted_Status", "")).strip()
        if posted:
            refusals.append(
                f"row {r['_sheet_row']} (Queue_ID {qid_n}): Posted_Status is "
                f"{posted!r}. A row with posting history is not a diagnostic "
                "row, and the sheet cannot tell you whether it reached LinkedIn."
            )
            continue
        if str(r.get("Reviewer_Decision", "")).strip() == VOID_DECISION:
            continue          # already void; not an error, just nothing to do
        n = r["_sheet_row"]
        note = (f"[{stamp}] Reviewer_Decision voided by reset_queue_decisions "
                f"({reason}). Was: {r['Reviewer_Decision'].strip()}. The row is "
                "unchanged otherwise, this post is NOT re-opened for "
                "regeneration, and the comment can never post.")
        prior = str(r.get("Human_Review_Notes", "")).strip()
        updates.append({"range": f"'{QUEUE_TAB}'!{DECISION_COL}{n}",
                        "values": [[VOID_DECISION]]})
        updates.append({"range": f"'{QUEUE_TAB}'!{NOTES_COL}{n}",
                        "values": [[f"{prior}\n{note}".strip()]]})
    return updates, refusals


def main() -> int:
    try:
        lo, hi = int(os.environ["RESET_FROM"]), int(os.environ["RESET_TO"])
    except (KeyError, ValueError):
        print("RESET_FROM and RESET_TO must be integer Queue_IDs.", file=sys.stderr)
        return 2
    if hi < lo:
        print(f"RESET_TO ({hi}) is before RESET_FROM ({lo}).", file=sys.stderr)
        return 2
    if hi - lo + 1 > MAX_ROWS:
        print(f"Refusing {hi - lo + 1} rows -- this clears decisions on live "
              f"queue rows. Ask for {MAX_ROWS} or fewer.", file=sys.stderr)
        return 2
    reason = os.environ.get("RESET_REASON", "").strip()
    if not reason:
        print("RESET_REASON is required -- an unexplained state edit is "
              "invisible to the next session.", file=sys.stderr)
        return 2
    apply = os.environ.get("RESET_APPLY", "").strip() == "1"
    stamp = datetime.now().isoformat(timespec="seconds")

    values = sheets.get_values(QUEUE.all())
    rows = [dict(r, _sheet_row=i + 2)
            for i, r in enumerate(rows_to_dicts(values, QUEUE_COLUMNS))]
    scoped = [r for r in rows
              if str(r.get("Queue_ID", "")).strip().isdigit()
              and lo <= int(r["Queue_ID"]) <= hi]

    updates, refusals = plan(scoped, lo, hi, reason, stamp)
    print("=" * 78)
    print(f"RESET Reviewer_Decision  Queue_IDs {lo}-{hi}  "
          f"{'APPLY' if apply else 'DRY RUN -- nothing will be written'}")
    print("=" * 78)
    for r in scoped:
        print(f"  Queue_ID {str(r['Queue_ID']):>5}  row {r['_sheet_row']:>4}  "
              f"decision={r['Reviewer_Decision'].strip()!r:<18} "
              f"posted={r['Posted_Status'].strip()!r}")
    if refusals:
        print("\nREFUSALS -- nothing is written while any of these stand:")
        for f in refusals:
            print(f"  - {f}")
        return 1
    print(f"\n{len(updates) // 2} row(s) would have Reviewer_Decision cleared "
          f"({len(updates)} cell writes incl. the audit note).")
    if not apply:
        print("Dry run. Set RESET_APPLY=1 to write.")
        return 0
    if not updates:
        print("Nothing to do.")
        return 0

    # DECISION_COL/NOTES_COL are derived from QUEUE_COLUMNS, so these writes are
    # positional. The read-back below cannot substitute for this check: it
    # re-maps through rows_to_dicts(after, QUEUE_COLUMNS), the same column list
    # the write used, so a drifted header produces a read-back that confirms a
    # consistently-wrong write. Verify against the LIVE header first.
    sheets.verify_schemas(QUEUE)
    sheets.batch_update_values(updates)
    # Read back. The pipeline's own writes all read back; a manual fix does not
    # get to skip that (breaker-triage rails).
    after = sheets.get_values(QUEUE.all())
    still = [r["Queue_ID"] for r in
             (dict(x, _sheet_row=i + 2)
              for i, x in enumerate(rows_to_dicts(after, QUEUE_COLUMNS)))
             if str(r.get("Queue_ID", "")).strip().isdigit()
             and lo <= int(r["Queue_ID"]) <= hi
             and str(r.get("Reviewer_Decision", "")).strip() != VOID_DECISION]
    if still:
        print(f"\nREAD-BACK FAILED: {len(still)} row(s) are not voided: "
              f"{still}", file=sys.stderr)
        return 1
    print(f"\nRead-back OK: every Queue_ID in {lo}-{hi} now reads "
          f"{VOID_DECISION!r} -- out of the closer census, out of the verifier's "
          "pending set, ignored by sync, unpostable. Comment_Status on Scored "
          "Posts is UNCHANGED, so no post has been re-opened.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
