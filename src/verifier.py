"""Stage 4: the verifier. Takes the human reviewer's exact seat.

Contract:
- Kill-only. Approve or Reject per comment, failing rule named on Reject.
  Never edits, never suggests rewrites.
- P50 context isolation enforced physically: the API call contains ONLY the
  finished comments, the Step 4 checklist, and the P35.4 anchors (all inside
  prompts/verifier_system.md). No posts, no scores, no drafting reasoning.
  The v1.4 lesson is the constraint: a generator judging its own drafts
  passed 7 of 7 comments the human rejected.
- Writes Reviewer_Decision / Reviewed_By (verifier version) / Reviewed_At /
  Reviewer_Notes on the queue. Sync (Stage 5) then applies them unchanged.
- B1: batch kill rate above cfg.verifier_kill_rate_breaker trips the latch
  and blocks Stage 6 for the cycle. Approvals still sync (state stays
  truthful); they just don't post until a human clears the breaker.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from . import config as config_mod
from . import sheets
from .claude_api import complete_json
from .config import Config
from .core import QUEUE_COLUMNS, QUEUE_TAB, rows_to_dicts

VERIFIER_SYSTEM_PATH = Path(__file__).parent.parent / "prompts" / "verifier_system.md"


def read_pending() -> list[dict]:
    values = sheets.get_values(f"'{QUEUE_TAB}'!A2:Z")
    rows = rows_to_dicts(values, QUEUE_COLUMNS)
    return [
        dict(r, _sheet_row=i + 2)
        for i, r in enumerate(rows)
        if str(r["Queue_ID"]).strip() and not r["Reviewer_Decision"].strip()
    ]


def verify_batch(pending: list[dict], cfg: Config) -> list[dict]:
    system = VERIFIER_SYSTEM_PATH.read_text(encoding="utf-8")
    numbered = "\n\n".join(
        f"COMMENT {r['Queue_ID']}:\n{r['Generated_Comment']}" for r in pending
    )
    user = (
        "Verify the following finished comments against the checklist in your "
        "instructions. Return ONLY a JSON array, one object per comment: "
        '[{"queue_id": <int>, "decision": "Approve"|"Reject", '
        '"failing_rule": "<rule name or empty>"}]\n\n' + numbered
    )
    result = complete_json(system, user, max_tokens=4000)
    if not isinstance(result, list) or len(result) != len(pending):
        raise RuntimeError("Verifier returned malformed or incomplete decisions")
    by_id = {str(r["Queue_ID"]).strip(): r for r in pending}
    decisions = []
    for obj in result:
        qid = str(obj.get("queue_id", "")).strip()
        decision = obj.get("decision", "").strip()
        if qid not in by_id or decision not in ("Approve", "Reject"):
            raise RuntimeError(f"Verifier decision malformed: {obj}")
        decisions.append({
            "row": by_id[qid],
            "decision": decision,
            "failing_rule": obj.get("failing_rule", "") or "",
        })
    return decisions


def _plan_decisions(decisions: list[dict], cfg: Config, stamp: str) -> list[dict]:
    """PURE: build the batchUpdate payload for the Q-T writes
    (Reviewer_Decision, Reviewer_Notes, Reviewed_By, Reviewed_At). No I/O, so
    the row->range mapping is unit-testable as data in, data out. stamp is
    passed in rather than read from the clock, keeping this deterministic."""
    return [
        {
            "range": f"'{QUEUE_TAB}'!Q{d['row']['_sheet_row']}:T{d['row']['_sheet_row']}",
            "values": [[d["decision"], d["failing_rule"], cfg.verifier_version, stamp]],
        }
        for d in decisions
    ]


def write_decisions(decisions: list[dict], cfg: Config) -> None:
    """ONE batchUpdate for every decision (was one update call per row: N -> 1
    write request against the 60/min quota). Also strictly safer than the old
    loop: the batch is atomic, so decisions land all-or-none instead of leaving
    a half-written set behind if the call fails."""
    stamp = datetime.now().isoformat(timespec="seconds")
    sheets.batch_update_values(_plan_decisions(decisions, cfg, stamp))


def run(cfg: Config) -> dict:
    # The gate lives HERE, not in main.py, because it must cover BOTH callers
    # of this function -- main.py:165 and run_stage3_5.py's live phase -- and a
    # check placed at only one call site would leave the other reading and
    # deciding the live queue during a pause. Returns the exact same shape as
    # the empty-queue path below: to every consumer of this dict, a paused
    # verifier and an empty queue are the same "nothing to report" case, so
    # main.py needs no new counts[...] keys and cannot KeyError on either path.
    if not cfg.verifier_enabled:
        return {"pending": 0, "approved": 0, "rejected": 0, "kill_rate": 0.0, "b1_tripped": False}
    pending = read_pending()
    if not pending:
        return {"pending": 0, "approved": 0, "rejected": 0, "kill_rate": 0.0, "b1_tripped": False}
    decisions = verify_batch(pending, cfg)
    write_decisions(decisions, cfg)
    rejected = sum(1 for d in decisions if d["decision"] == "Reject")
    kill_rate = rejected / len(decisions)
    b1 = kill_rate > cfg.verifier_kill_rate_breaker
    if b1:
        config_mod.trip_breaker(
            "B1",
            f"verifier kill rate {kill_rate:.0%} on {len(decisions)} comments "
            f"(threshold {cfg.verifier_kill_rate_breaker:.0%}). Stage 6 blocked.",
        )
    return {
        "pending": len(pending),
        "approved": len(decisions) - rejected,
        "rejected": rejected,
        "kill_rate": kill_rate,
        "b1_tripped": b1,
        "reject_detail": [
            f"Queue_ID {d['row']['Queue_ID']} ({d['row']['Author_Name']}): {d['failing_rule']}"
            for d in decisions if d["decision"] == "Reject"
        ],
    }
