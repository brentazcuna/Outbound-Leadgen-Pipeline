"""Stage 5: QUEUE SYNC, the v1.7 procedure in code, against the normalized
tab (header row 1 since 2026-07-18; no row-3 offset anywhere).

Reads only Reviewer_Decision, Post_URL, Sync_Status from the queue.
Writes only Comment_Status on Scored Posts and Sync_Status on the queue.
Never touches Reviewer_* or Posted_* fields: those belong to the verifier
(Stage 4) and the poster (Stage 6).

Order of operations per spec: write Scored Posts first, confirm, then mark
Synced. A crash between the two leaves the row Not_Synced for retry, never
silently lost."""
from __future__ import annotations

from . import sheets
from .core import (
    CS_APPROVED, CS_QUEUED, CS_REJECTED, QUEUE_COLUMNS, QUEUE_TAB,
    SCORED_POSTS_COLUMNS, SCORED_POSTS_TAB, normalize_url, rows_to_dicts,
)


def _read_queue() -> list[dict]:
    values = sheets.get_values(f"'{QUEUE_TAB}'!A2:X")
    rows = rows_to_dicts(values, QUEUE_COLUMNS)
    return [dict(r, _sheet_row=i + 2) for i, r in enumerate(rows) if str(r["Queue_ID"]).strip()]


def _scored_index() -> dict[str, int]:
    """normalized Post_URL -> sheet row number on Scored Posts."""
    values = sheets.get_values(f"'{SCORED_POSTS_TAB}'!C2:C")
    return {
        normalize_url(row[0]): i + 2
        for i, row in enumerate(values)
        if row and row[0]
    }


def run() -> dict:
    queue = _read_queue()
    decided = [
        r for r in queue
        if r["Reviewer_Decision"].strip() in ("Approve", "Reject")
        and r["Sync_Status"].strip() in ("", "Not_Synced")
    ]
    summary = {
        "queue_rows": len(queue),
        "decided": sum(1 for r in queue if r["Reviewer_Decision"].strip()),
        "already_synced": sum(1 for r in queue if r["Sync_Status"].strip() == "Synced"),
        "approved": 0,
        "rejected": 0,
        "unresolved": [],
        "consistency_flags": [],
        "missing_reviewed_at": [],
        "scored_updated": 0,
        "queue_marked": 0,
    }
    if not decided:
        return summary

    index = _scored_index()
    for row in decided:
        if not row["Reviewed_At"].strip():
            # Data-quality flag, not a block: a real decision still syncs.
            summary["missing_reviewed_at"].append(str(row["Queue_ID"]))
        target = index.get(normalize_url(row["Post_URL"]))
        if target is None:
            summary["unresolved"].append(f"Queue_ID {row['Queue_ID']} / {row['Post_URL']}")
            continue  # stays Not_Synced, retried next run

        # Expected prior state is Queued; anything else is flagged, not fatal.
        current = sheets.get_values(f"'{SCORED_POSTS_TAB}'!W{target}")
        current_status = current[0][0] if current and current[0] else ""
        if current_status.strip() != CS_QUEUED:
            summary["consistency_flags"].append(
                f"Queue_ID {row['Queue_ID']}: Scored Posts row {target} had "
                f"Comment_Status='{current_status}', expected 'Queued'"
            )

        decision = row["Reviewer_Decision"].strip()
        new_status = CS_APPROVED if decision == "Approve" else CS_REJECTED
        sheets.update_values(f"'{SCORED_POSTS_TAB}'!W{target}", [[new_status]])
        confirm = sheets.get_values(f"'{SCORED_POSTS_TAB}'!W{target}")
        if not confirm or confirm[0][0] != new_status:
            summary["unresolved"].append(
                f"Queue_ID {row['Queue_ID']}: Scored Posts write did not confirm"
            )
            continue
        summary["scored_updated"] += 1
        summary["approved" if decision == "Approve" else "rejected"] += 1

        sheets.update_values(f"'{QUEUE_TAB}'!W{row['_sheet_row']}", [["Synced"]])
        summary["queue_marked"] += 1
    return summary
