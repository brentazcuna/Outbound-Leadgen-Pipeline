"""Census the queue for comments whose CLOSER imports HuddleUp's thesis instead
of growing from the post, and report the fitted-import RATE for pending and
posted comments. READ ONLY. [issue #250, 2026-08-19]

WHY THIS EXISTS. The retargeted "found, not fitted" rule (#252) is generation-
time GUIDANCE: reach any destination -- the visibility/spread thesis included --
through THIS post's own content, worded fresh; never bolt the same on-thesis
closer onto every post. Like rule 5 (#229/quote-census), it is deliberately kept
out of the post-blind surfaces: generation and the verifier never see the source
post, so they structurally cannot tell a FOUND on-thesis closer from a FITTED
one. Nothing in the pipeline therefore MEASURES whether the rule is working --
the only sign-off is "Derek reads a fresh batch," a one-shot human read.

This is the standing number. A post-hoc monitor that DOES have the post (via the
Post_URL join to Scored Posts), so it can do the found-not-fitted check the
post-blind surfaces cannot: it flags a thesis-cluster term in the closer that the
source post does not itself use (see `src/thesis_detect.thesis_import_spans`). It
prints the fitted-import rate for:
  * PENDING -- Approve + not-yet-posted rows: catch an import BEFORE it posts.
  * POSTED  -- rows that `ledger.counts_as_posted`: the live rate to track over
               time as the retargeted prompt takes effect.

This is the SAME structure and read-only discipline as `quote_census.py`
(cloned, not abstracted -- lower blast radius on the working quote-census). The
module imports no write function; the workflow that runs it passes only
GOOGLE_SERVICE_ACCOUNT_JSON; it takes no input that could select a write target.

NOT A GATE. It never blocks, drops, or rejects a comment -- the retargeted rule
stays report-only; this is measurement, matching the #217/#161 posture. Alerting
on a high rate is a deliberate follow-up (the #234 posture for the quote-census),
gated on first measuring the detector's false-positive rate on real data -- an
alerter wired before that risks crying wolf, the poster-canary #208 failure.

NOT gate, NOT alerter: it prints a report. The `main()` wiring and the workflow
land in #253; this file's classifier is pure and unit-tested (#251).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from src import ledger
from src.core import normalize_url
from src.thesis_detect import thesis_import_spans


@dataclass
class Bucket:
    label: str
    evaluable: int = 0                            # in-scope rows that HAD a post-text join
    flagged: list = field(default_factory=list)   # (row, spans) for the flagged subset


@dataclass
class CensusResult:
    posted: Bucket
    pending: Bucket
    not_evaluable: list                           # (row, bucket_label) -- no post-text join

    def in_scope(self) -> int:
        """Every row that entered a bucket: the partition total. evaluable rows
        (posted + pending) plus not-evaluable rows sum to exactly this."""
        return self.posted.evaluable + self.pending.evaluable + len(self.not_evaluable)


def bucket_rows(rows: list[dict], post_by_url: dict[str, str]) -> CensusResult:
    """Pure classification -- no I/O, so the whole thing is unit-testable.

    A row is IN SCOPE if it has a Generated_Comment and is either posted
    (`counts_as_posted`) or pending (Reviewer_Decision == "Approve" and not
    posted). Rejected / not-queued rows are out of scope -- they will not post,
    so whether their closer imports the thesis is moot. An in-scope row with no
    joinable Post_Text is NOT-EVALUABLE and reported separately, never dropped:
    evaluable + not-evaluable = in-scope, a strict partition (the census
    discipline). Mirrors `quote_census.bucket_rows` exactly.
    """
    posted, pending, not_evaluable = Bucket("POSTED"), Bucket("PENDING"), []
    for r in rows:
        comment = (r.get("Generated_Comment") or "").strip()
        if not comment:
            continue
        is_posted = ledger.counts_as_posted(r)
        is_pending = (not is_posted) and (r.get("Reviewer_Decision") or "").strip() == "Approve"
        if not (is_posted or is_pending):
            continue
        bucket = posted if is_posted else pending
        post = post_by_url.get(normalize_url(r.get("Post_URL") or ""), "")
        if not post.strip():
            not_evaluable.append((r, bucket.label))
            continue
        bucket.evaluable += 1
        spans = thesis_import_spans(comment, post)
        if spans:
            bucket.flagged.append((r, spans))
    return CensusResult(posted, pending, not_evaluable)
