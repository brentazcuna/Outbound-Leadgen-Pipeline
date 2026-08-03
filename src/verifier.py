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
- B1 DEMOTED TO A REPORTED METRIC [2026-08-02, Brent's decision]. It has no
  latch. The flag rate is computed, written to Run_Log, and stops there.

  P71 re-aimed B1 from kill rate (structurally 0.0 forever, so it could never
  fire) to FLAG rate, and kept cfg.verifier_kill_rate_breaker at 0.40 -- "same
  threshold, only the signal changed". Those are different scales: 0.40 was
  calibrated for "fraction of comments bad enough to destroy" and was then
  applied to "fraction sharing phrasing with a sibling". MEASURED baseline
  across three live batches: 88%, 100%, 94%. The alarm sat below the noise
  band, so it fired on every batch the system can produce -- the identical
  defect P71 named in the old B1, arriving inverted. One could never fire;
  this one could never stay silent.

  What settled it was not the arithmetic. Brent READ the 17 comments of the
  94% batch and judged them fine (defect register V2). The flag rate measures
  similarity BETWEEN SIBLINGS, and every actual reader sees one comment, under
  one post, alone. Sibling similarity is invisible to them.

  SAY THE CONSEQUENCE PLAINLY: there is now NO automated signal meaning "the
  comments have gone bad". None was ever validated against a human judgment,
  and the one time a human judged, the signal was wrong. Batch quality is a
  retrospective human read -- which is the posture Derek asked for at P71
  ("manual review is a way to improve the rules"), not a gap left by accident.
  B4 (regeneration exhaustion) and B2 (consecutive post failures) still latch;
  they measure mechanics, not meaning.

  The flag detail still reaches Run_Log every cycle, and reads louder than it
  did -- an unlatched signal nobody looks at is worse than no signal.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from . import sheets
from .claude_api import complete_json
from .config import Config
from .core import QUEUE, QUEUE_COLUMNS, rows_to_dicts

VERIFIER_SYSTEM_PATH = Path(__file__).parent.parent / "prompts" / "verifier_system.md"

# [P71] The only value this stage ever writes to Reviewer_Decision. Named as a
# constant so the "advisory means always Approve" invariant is one grep away
# and cannot be reintroduced as a branch by accident. queue_sync.run() matches
# this string EXACTLY and case-sensitively (queue_sync.py:137) -- a row whose
# decision is anything else, including "approved" or a trailing space, never
# syncs and never posts, silently. That hazard is why auto-approve writes it
# from code rather than leaving it to a human.
APPROVE = "Approve"

# [2026-08-03] Documented live failure (reset_queue_decisions.py's docstring):
# voiding 30 rows made 30 comments pending again, and the next Stage 4 sent
# ~41 comments in ONE call at max_tokens=4000 and raised "Verifier returned
# malformed or incomplete results" -- the response truncated, the array came
# back short, and the whole cycle aborted. This constant chunks verify_batch
# so no single call scales with the queue depth.
#
# WHY 15. The only hard datum is the failure above: ~41 objects overran
# max_tokens=4000, so real cost exceeded ~97 response tokens per object on that
# batch -- and that is a floor, not an average, since the response was cut off.
# Budget 150/object against the measured flag rate of 88-100% (register V2),
# which means nearly every object carries a note, and the prompt requires the
# note to quote the repeated string verbatim. 15 x 150 = 2250, about 56% of
# 4000. That is headroom, not a squeeze.
#
# A FIRST VERSION OF THIS CONSTANT WAS 20, justified as keeping
# calibrate_verifier.py's 18-row set in a single call. That was wrong twice
# over and is recorded so nobody reinstates it: calibrate_verifier.py has been
# RETIRED since P71 (read its first line), so it imposes no constraint at all;
# and the skill that governs verifier changes says the calibration set GROWS,
# so a floor of 18 was two rows from silently breaking anyway. If that harness
# is ever rebuilt, its own spec says to score on whether the flag FIRES rather
# than on per-comment verdicts -- at which point batch size becomes an input to
# that design, not a constraint leaking backwards into this one.
VERIFIER_CHUNK_SIZE = 15


def read_pending() -> list[dict]:
    values = sheets.get_values(QUEUE.all())
    rows = rows_to_dicts(values, QUEUE_COLUMNS)
    return [
        dict(r, _sheet_row=i + 2)
        for i, r in enumerate(rows)
        if str(r["Queue_ID"]).strip() and not r["Reviewer_Decision"].strip()
    ]


def verify_batch(pending: list[dict], cfg: Config) -> list[dict]:
    """STATE THE PROXY: this test is run-level wording reuse, and chunking it
    means the model only ever sees comments WITHIN one chunk at a time. Reuse
    across a chunk boundary is invisible to it -- the model that reads chunk 2
    never saw chunk 1's text. This is a narrower proxy for "reuse across the
    whole run" than a single call would be.

    THE WINDOW IS SHEET-ROW ORDER OF PENDING ROWS, NOT QUEUE_ID ORDER, and not
    "this run's batch". read_pending() returns every row with a blank
    Reviewer_Decision, oldest sheet row first, so the chunks are cut through
    whatever happens to be undecided -- which need not be one run's output and
    need not be contiguous in Queue_ID.

    THE KNOWN-WORST CASE IS THE ONE THAT MOTIVATED THIS PATCH. When voided rows
    re-enter read_pending() (reset_queue_decisions.py), the oldest chunks are
    stale comments and the fresh batch lands in a fragment at the end -- so the
    one test this stage owns runs mostly over old text and compares the new
    batch only against part of itself. That is a real loss of signal in exactly
    the scenario that produced the truncation failure. It is accepted because
    the alternative is the stage aborting the cycle outright, and because the
    flag rate is not a validated quality signal: register V2 records a human
    reading the 94% batch and judging it fine.

    ATOMICITY OVER SALVAGE: every chunk is verified before write_decisions is
    ever called (write_decisions is invoked by run(), after this function
    returns in full). A raise on a later chunk discards the billing already
    spent on earlier chunks in this call -- that cost is accepted on purpose,
    the same way the pre-chunking version accepted paying for a batch that
    then failed validation. No partial-write recovery is added here.
    """
    if not pending:
        return []
    system = VERIFIER_SYSTEM_PATH.read_text(encoding="utf-8")
    chunks = [pending[i:i + VERIFIER_CHUNK_SIZE]
              for i in range(0, len(pending), VERIFIER_CHUNK_SIZE)]
    decisions = []
    for chunk_idx, chunk in enumerate(chunks, start=1):
        numbered = "\n\n".join(
            f"COMMENT {r['Queue_ID']}:\n{r['Generated_Comment']}" for r in chunk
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
        if not isinstance(result, list) or len(result) != len(chunk):
            raise RuntimeError(
                f"Verifier returned malformed or incomplete results for chunk "
                f"{chunk_idx} of {len(chunks)} ({len(chunk)} comments)")
        # Scoped to THIS chunk, not built once over all of pending. A global
        # by_id would let a chunk's response reference a queue_id it never
        # actually saw (leaked from another chunk's prompt) and validate --
        # silently attaching a decision to a row that call was never shown.
        by_id = {str(r["Queue_ID"]).strip(): r for r in chunk}
        decisions_by_id = {}
        for obj in result:
            qid = str(obj.get("queue_id", "")).strip()
            flagged = obj.get("wording_reuse")
            # Strict on shape for the same reason the old decision parse was: a
            # missing or non-boolean flag must raise, not silently read as
            # "clean". A malformed response that degraded to unflagged would make
            # B1 unfireable and look exactly like a healthy batch.
            if qid not in by_id or not isinstance(flagged, bool):
                raise RuntimeError(
                    f"Verifier result malformed in chunk {chunk_idx} of "
                    f"{len(chunks)}: {obj}")
            decisions_by_id[qid] = {
                "row": by_id[qid],
                # NOT parsed from the model. P71: this stage cannot reject, so the
                # decision is a constant, not a response field. There is no input
                # the verifier could return that changes it.
                "decision": APPROVE,
                "flagged": flagged,
                "note": (obj.get("note", "") or "") if flagged else "",
            }
        # A response can satisfy the length check and still not cover the
        # chunk: N objects where one queue_id appears twice and another is
        # missing. Without this, the reorder below dies on a bare KeyError --
        # an uncaught exception type nothing upstream expects, instead of the
        # named "malformed" error every other shape failure here produces.
        if len(decisions_by_id) != len(chunk):
            raise RuntimeError(
                f"Verifier result malformed in chunk {chunk_idx} of "
                f"{len(chunks)}: {len(result)} objects covering only "
                f"{len(decisions_by_id)} of {len(chunk)} comments (duplicate "
                "queue_id)")
        # Append in the CHUNK's pending order (not the model's response
        # order), so the overall return preserves pending's order even if a
        # chunk's response comes back permuted.
        for r in chunk:
            decisions.append(decisions_by_id[str(r["Queue_ID"]).strip()])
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
            "range": QUEUE.span("Reviewer_Decision", "Reviewed_At", d["row"]["_sheet_row"]),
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
    # Q:T is written by derived position, so the header has to match. Checked
    # HERE rather than in write_decisions, and the difference is money: this
    # sits above verify_batch, which is a LIVE BILLED model call. Checking at
    # the write meant a drifted header aborted the run after paying for the
    # batch it was about to throw away. Below the verifier_enabled gate on
    # purpose -- a paused stage reads nothing and so verifies nothing.
    sheets.verify_schemas(QUEUE)
    pending = read_pending()
    if not pending:
        return {"pending": 0, "approved": 0, "rejected": 0, "kill_rate": 0.0,
                "flagged": 0, "flag_rate": 0.0, "b1_tripped": False}
    decisions = verify_batch(pending, cfg)
    write_decisions(decisions, cfg)
    flagged = sum(1 for d in decisions if d["flagged"])
    flag_rate = flagged / len(decisions)
    # [2026-08-02] NO LATCH. See the module docstring: the threshold sat below
    # the measured baseline (88/100/94%), so it fired on every batch, and a
    # human read the 94% batch and judged it fine. cfg.verifier_kill_rate_breaker
    # is still READ -- it is retained purely as the line at which the Run_Log
    # note calls the rate high, so the operator keeps a dial without a trigger.
    # Deliberately NOT deleted from Config: an orphaned key silently falls back
    # to the code default, which is how verifier_version sat at v5 through the
    # v6 bump.
    b1 = False   # kept in the return dict so main.py's `if ver_summary.get(...)`
                 # and every counts[...] write keep working unchanged.
    if flag_rate > cfg.verifier_kill_rate_breaker:
        print(f"  [B1-report] run-level wording reuse flagged on {flag_rate:.0%} "
              f"of {len(decisions)} comments, above the {cfg.verifier_kill_rate_breaker:.0%} "
              "reporting line. NOT a halt and NOT by itself evidence of a "
              "generation problem -- measured baseline is ~90% and the one batch "
              "a human read at 94% was judged fine (register V2). Read the "
              "comments before patching the generator.")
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
