"""Stage 4: the run-level review pass. ADVISORY as of P71 -- it cannot reject.

What changed at P71, and why [account owner's decision, 2026-08-02]:
- Seven of this stage's eight tests were ALREADY stated in
  prompts/generation_system.md (pitch guard :11, Hormozi :14, teacher
  uniformity :53, say-it-out-loud :54, milestone :13, opener structure :55,
  closer families :34-50). Applying them here was a second opinion on rules
  the generator already owns, and rejecting on them killed fresh comments over
  rules that should have been fixed at generation instead. They are now
  enforced in ONE place: the generator.
- The eighth -- run-level WORDING reuse -- is the only test this stage can do
  and the generator cannot: the P46 whitelist gives the generator one post per
  call, so it never sees two comments at once (P62 established this test
  cannot be promoted into it).

Contract:
- ADVISORY ONLY. Reviewer_Decision is written as "Approve" for every comment,
  unconditionally. This stage cannot kill a comment. The flag goes to
  Reviewer_Notes for a human to act on by changing the generator's rules.
- P50 context isolation still enforced physically: the API call contains ONLY
  prompts/verifier_system.md and the finished comments. No posts, no scores,
  no drafting reasoning.
- Writes Reviewer_Decision / Reviewer_Notes / Reviewed_By / Reviewed_At
  (columns Q-T). Sync (Stage 5) then applies them unchanged.
- B1 RE-AIMED [P71]. It used to trip on kill rate, which is now permanently
  0.0 and could never fire again -- a dead breaker that still reads as
  protection is worse than no breaker. It now trips on the FLAG rate: a batch
  more than cfg.verifier_kill_rate_breaker of which is flagged for wording
  reuse blocks Stage 6 for the cycle. No individual comment is rejected (that
  is the whole point of P71); a systemically templated batch still stops
  before it posts, and a human clears the latch.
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

# [P71] The only value this stage ever writes to Reviewer_Decision. Named as a
# constant so the "advisory means always Approve" invariant is one grep away
# and cannot be reintroduced as a branch by accident. queue_sync.run() matches
# this string EXACTLY and case-sensitively (queue_sync.py:137) -- a row whose
# decision is anything else, including "approved" or a trailing space, never
# syncs and never posts, silently. That hazard is why auto-approve writes it
# from code rather than leaving it to a human.
APPROVE = "Approve"


def read_pending() -> list[dict]:
    values = sheets.get_values(f"'{QUEUE_TAB}'!A2:AA")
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
        "Review the following finished comments for run-level WORDING reuse, "
        "per your instructions. You are advisory: you do not decide whether "
        "any comment ships. Return ONLY a JSON array, one object per comment: "
        '[{"queue_id": <int>, "wording_reuse": true|false, '
        '"note": "<what repeats and which comments share it, empty if false>"}]'
        "\n\n" + numbered
    )
    result = complete_json(system, user, max_tokens=4000)
    if not isinstance(result, list) or len(result) != len(pending):
        raise RuntimeError("Verifier returned malformed or incomplete results")
    by_id = {str(r["Queue_ID"]).strip(): r for r in pending}
    decisions = []
    for obj in result:
        qid = str(obj.get("queue_id", "")).strip()
        flagged = obj.get("wording_reuse")
        # Strict on shape for the same reason the old decision parse was: a
        # missing or non-boolean flag must raise, not silently read as
        # "clean". A malformed response that degraded to unflagged would make
        # B1 unfireable and look exactly like a healthy batch.
        if qid not in by_id or not isinstance(flagged, bool):
            raise RuntimeError(f"Verifier result malformed: {obj}")
        decisions.append({
            "row": by_id[qid],
            # NOT parsed from the model. P71: this stage cannot reject, so the
            # decision is a constant, not a response field. There is no input
            # the verifier could return that changes it.
            "decision": APPROVE,
            "flagged": flagged,
            "note": (obj.get("note", "") or "") if flagged else "",
        })
    return decisions


def _plan_decisions(decisions: list[dict], cfg: Config, stamp: str) -> list[dict]:
    """PURE: build the batchUpdate payload for the Q-T writes
    (Reviewer_Decision, Reviewer_Notes, Reviewed_By, Reviewed_At). No I/O, so
    the row->range mapping is unit-testable as data in, data out. stamp is
    passed in rather than read from the clock, keeping this deterministic.

    [P71] Column Q is ALWAYS the APPROVE constant -- never d["decision"]
    dereferenced from a model response, never a branch. Column R carries the
    advisory note, which is the only thing that varies per row. Column AA
    (Human_Review_Notes) is deliberately NOT written here: it belongs to the
    human's retrospective pass and a machine write would clobber it."""
    return [
        {
            "range": f"'{QUEUE_TAB}'!Q{d['row']['_sheet_row']}:T{d['row']['_sheet_row']}",
            "values": [[APPROVE, d["note"], cfg.verifier_version, stamp]],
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
        return {"pending": 0, "approved": 0, "rejected": 0, "kill_rate": 0.0,
                "flagged": 0, "flag_rate": 0.0, "b1_tripped": False}
    pending = read_pending()
    if not pending:
        return {"pending": 0, "approved": 0, "rejected": 0, "kill_rate": 0.0,
                "flagged": 0, "flag_rate": 0.0, "b1_tripped": False}
    decisions = verify_batch(pending, cfg)
    write_decisions(decisions, cfg)
    flagged = sum(1 for d in decisions if d["flagged"])
    flag_rate = flagged / len(decisions)
    # [P71] B1 fires on the FLAG rate, not the kill rate. kill_rate is now
    # structurally 0.0 forever (nothing writes Reject), so leaving B1 keyed to
    # it would have left a breaker in the code that can never fire -- which
    # reads as protection while providing none. Same threshold key, same latch,
    # same operator clearance; only the signal changed. Note the asymmetry this
    # preserves deliberately: no individual comment is rejected, but a batch
    # that is systemically templated still does not post.
    b1 = flag_rate > cfg.verifier_kill_rate_breaker
    if b1:
        config_mod.trip_breaker(
            "B1",
            f"run-level wording reuse flagged on {flag_rate:.0%} of "
            f"{len(decisions)} comments (threshold "
            f"{cfg.verifier_kill_rate_breaker:.0%}). Stage 6 blocked. No "
            "comment was rejected -- the batch reads as templated, so fix the "
            "generator's rules and regenerate rather than clearing blind.",
        )
    return {
        "pending": len(pending),
        # Every comment is approved, by construction. Kept as a key (rather
        # than removed) so main.py's counts[...] writes cannot KeyError.
        "approved": len(decisions),
        "rejected": 0,
        "kill_rate": 0.0,
        "flagged": flagged,
        "flag_rate": flag_rate,
        "b1_tripped": b1,
        # Same key main.py already reads, so the advisory notes surface in
        # Run_Log through the existing path with no new plumbing.
        "reject_detail": [
            f"Queue_ID {d['row']['Queue_ID']} ({d['row']['Author_Name']}): "
            f"wording reuse -- {d['note']}"
            for d in decisions if d["flagged"]
        ],
    }
