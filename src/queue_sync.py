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
    CS_APPROVED, CS_QUEUED, CS_REJECTED, QUEUE, QUEUE_COLUMNS, SCORED,
    SCORED_POSTS_COLUMNS, extract_activity_id, normalize_url, rows_to_dicts,
)


def _read_queue() -> list[dict]:
    values = sheets.get_values(QUEUE.all())
    rows = rows_to_dicts(values, QUEUE_COLUMNS)
    return [dict(r, _sheet_row=i + 2) for i, r in enumerate(rows) if str(r["Queue_ID"]).strip()]


def _scored_index() -> dict[str, int]:
    """Resolver keys -> Scored Posts sheet row. Keyed on BOTH the normalized
    Post_URL and the extracted activity id -- the same defense-in-depth
    scoring.dedup() already uses. normalize_url() is string-level only and does
    not canonicalize different URL shapes for the same post
    (/posts/...-activity-N-xxx vs /feed/update/urn:li:activity:N/), so a
    reshaped or hand-edited URL on either tab would otherwise fail to match and
    strand the row as an unresolved sync. Activity ids resolve both shapes.
    An unextractable id is None and is never indexed, so unparseable URLs can
    never false-match. The 'aid:' prefix keeps the two keyspaces disjoint."""
    values = sheets.get_values(SCORED.col("Post_URL"))
    index: dict[str, int] = {}
    for i, row in enumerate(values):
        if not (row and row[0]):
            continue
        target = i + 2
        index.setdefault(normalize_url(row[0]), target)
        aid = extract_activity_id(row[0])
        if aid is not None:
            index.setdefault(f"aid:{aid}", target)
    return index


def _resolve(index: dict[str, int], post_url: str) -> int | None:
    """Match by normalized URL first, then by activity id (shape-independent)."""
    hit = index.get(normalize_url(post_url))
    if hit is not None:
        return hit
    aid = extract_activity_id(post_url)
    return index.get(f"aid:{aid}") if aid is not None else None


def _plan_sync(decided: list[dict], index: dict[str, int]) -> dict:
    """PURE: resolve each decided queue row to its Scored Posts row and build
    the Scored Posts update batch. No I/O. Returns the batch plus metadata
    aligned by index with it, so the confirm step can map results back to the
    originating queue rows."""
    updates, planned, unresolved, missing_reviewed_at = [], [], [], []
    for row in decided:
        if not row["Reviewed_At"].strip():
            # Data-quality flag, not a block: a real decision still syncs.
            missing_reviewed_at.append(str(row["Queue_ID"]))
        target = _resolve(index, row["Post_URL"])
        if target is None:
            unresolved.append(f"Queue_ID {row['Queue_ID']} / {row['Post_URL']}")
            continue  # stays Not_Synced, retried next run
        decision = row["Reviewer_Decision"].strip()
        new_status = CS_APPROVED if decision == "Approve" else CS_REJECTED
        updates.append({"range": SCORED.cell("Comment_Status", target), "values": [[new_status]]})
        planned.append({
            "queue_id": row["Queue_ID"],
            "queue_sheet_row": row["_sheet_row"],
            "target": target,
            "decision": decision,
            "new_status": new_status,
        })
    return {"updates": updates, "planned": planned, "unresolved": unresolved,
            "missing_reviewed_at": missing_reviewed_at}


def _consistency_flags(planned: list[dict], current: list[list]) -> list[str]:
    """PURE: flag any Scored Posts row whose prior status was not 'Queued'.
    Diagnostic only, never fatal -- same semantics as the per-row version,
    just read in one batch. `current` is aligned by index with `planned`."""
    flags = []
    for p, vals in zip(planned, current):
        cur = vals[0][0] if vals and vals[0] else ""
        if str(cur).strip() != CS_QUEUED:
            flags.append(
                f"Queue_ID {p['queue_id']}: Scored Posts row {p['target']} had "
                f"Comment_Status='{cur}', expected '{CS_QUEUED}'"
            )
    return flags


def _confirmed_marks(planned: list[dict], response: dict) -> tuple[list[dict], list[dict], list[str]]:
    """PURE -- THE CRASH-SAFETY GATE.

    Given the echoed batchUpdate response, decide which queue rows earned
    Sync_Status=Synced. Judged PER RANGE (each range's own echoed value), never
    from an aggregate count: a count cannot say *which* rows landed. A row is
    marked only if its own range echoed back exactly the status we wrote.
    Anything else -- wrong value, missing echo, short response -- stays
    Not_Synced and is retried next cycle, which is safe because the Scored Posts
    write is an idempotent overwrite.

    This preserves the invariant: Synced is set only after that row's Scored
    Posts write is confirmed durable."""
    responses = response.get("responses") or []
    queue_updates, confirmed, unconfirmed = [], [], []
    for i, p in enumerate(planned):
        echoed = None
        if i < len(responses):
            vals = (responses[i].get("updatedData") or {}).get("values") or []
            echoed = vals[0][0] if vals and vals[0] else None
        if echoed is not None and str(echoed) == p["new_status"]:
            queue_updates.append(
                {"range": QUEUE.cell("Sync_Status", p["queue_sheet_row"]), "values": [["Synced"]]}
            )
            confirmed.append(p)
        else:
            unconfirmed.append(
                f"Queue_ID {p['queue_id']}: Scored Posts write did not confirm"
            )
    return queue_updates, confirmed, unconfirmed


def run() -> dict:
    # Both tabs this stage writes by derived position: SCORED (_plan_sync sets
    # Comment_Status) and QUEUE (_confirmed_marks sets Sync_Status). Before the
    # first read, so a drift aborts having written neither -- this stage's whole
    # safety property is that the two writes are ordered and confirmed, and a
    # half-applied sync against a drifted header is the state it exists to avoid.
    sheets.verify_schemas(SCORED, QUEUE)
    queue = _read_queue()
    decided = [
        r for r in queue
        if r["Reviewer_Decision"].strip() in ("Approve", "Reject")
        and r["Sync_Status"].strip() in ("", "Not_Synced")
    ]
    summary = {
        "queue_rows": len(queue),
        "decided": sum(1 for r in queue if r["Reviewer_Decision"].strip()),
        # Nothing reads this today, and that is the gap: a paused verifier (or
        # a human reviewer falling behind) accumulates undecided rows with no
        # visible signal anywhere. main.py surfaces this in Run_Log so the
        # backlog is seen the cycle it starts, not discovered later.
        "undecided": sum(1 for r in queue if not r["Reviewer_Decision"].strip()),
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
    plan = _plan_sync(decided, index)
    summary["unresolved"].extend(plan["unresolved"])
    summary["missing_reviewed_at"].extend(plan["missing_reviewed_at"])
    planned = plan["planned"]
    if not planned:
        return summary

    # 1 read: prior statuses for the Queued consistency diagnostic (was N reads).
    current = sheets.batch_get_values([u["range"] for u in plan["updates"]])
    summary["consistency_flags"].extend(_consistency_flags(planned, current))

    # 1 write: every Scored Posts status, echoed back so each range is confirmed
    # in the same call -- no separate read-back, and no race between write and
    # confirm (was N writes + N confirm reads).
    response = sheets.batch_update_values(plan["updates"], echo=True)

    # PURE gate: only rows whose own range echoed correctly earn Synced.
    queue_updates, confirmed, unconfirmed = _confirmed_marks(planned, response)
    summary["unresolved"].extend(unconfirmed)
    summary["scored_updated"] = len(confirmed)
    for p in confirmed:
        summary["approved" if p["decision"] == "Approve" else "rejected"] += 1

    # 1 write: mark ONLY confirmed rows Synced, strictly after their Scored Posts
    # write confirmed. The ordering invariant is preserved at batch granularity:
    # anything unconfirmed stays Not_Synced and is safely re-processed next run.
    sheets.batch_update_values(queue_updates)
    summary["queue_marked"] = len(queue_updates)
    return summary
