"""Census the queue for comments that quote their source POST verbatim, and
report the quote RATE for pending and posted comments. READ ONLY. [2026-08-17]

WHY THIS EXISTS. Rule 5 "prefer paraphrase over verbatim quoting" (P99, #229)
is generation-time GUIDANCE. It was deliberately kept out of
`mechanical_checks.rule5_flags` and out of the verifier because both are
post-blind (P50): they never see the source post, so they structurally cannot
tell a paraphrase from a quotation OF THE POST. The consequence is that nothing
in the pipeline MEASURES whether the rule is working -- the only gate is "Derek
reviews the first live batch," a one-shot human read, not a standing number.

This is the standing number. It is a DIFFERENT surface from the four
model-facing ones: a post-hoc monitor that DOES have the post (via the
Post_URL join to Scored Posts), so it can do the join the post-blind surfaces
cannot. It answers "did the comment quote the post back," quoted or not, and
prints the rate for:
  * PENDING -- Approve + not-yet-posted rows: catch a quote BEFORE it posts.
  * POSTED  -- rows that `ledger.counts_as_posted`: the "still quote you back"
               set, and the rate to track over time against Derek's ~10%.

READ ONLY, enforced three ways -- the same discipline as
`census_discrepancies.py`: this module imports no write function, the workflow
that runs it passes only GOOGLE_SERVICE_ACCOUNT_JSON (no ANTHROPIC_API_KEY, no
APIFY_TOKEN, no UNIPILE_* -- so no billed call and no post are possible by
construction), and it takes no input that could select a write target.

NOT A GATE. It never blocks, drops, or rejects a comment. Rule 5 stays
report-only; this is measurement, matching the #217/#161 posture. Alerting on a
high rate is a deliberate follow-up (#234), gated on first measuring the
detector's false-positive rate on real data -- an alerter wired before that
risks crying wolf, the poster-canary #208 failure.

DISPATCH -- every piece (this script, src/quote_detect.py, and the workflow)
must be on the SAME ref, because GitHub reads the workflow file from the ref you
dispatch, not from the default branch:

    gh workflow run quote-census.yml --ref <ref with all three>
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone

from src import ledger, sheets
from src.core import (QUEUE, QUEUE_COLUMNS, SCORED, SCORED_POSTS_COLUMNS,
                      normalize_url, rows_to_dicts)
from src.quote_detect import quote_spans


@dataclass
class Bucket:
    label: str
    evaluable: int = 0                       # in-scope rows that HAD a post-text join
    flagged: list = field(default_factory=list)  # (row, spans) for the flagged subset


@dataclass
class CensusResult:
    posted: Bucket
    pending: Bucket
    not_evaluable: list                      # (row, bucket_label) -- no post-text join

    def in_scope(self) -> int:
        """Every row that entered a bucket: the partition total. evaluable rows
        (posted + pending) plus not-evaluable rows sum to exactly this."""
        return self.posted.evaluable + self.pending.evaluable + len(self.not_evaluable)


def bucket_rows(rows: list[dict], post_by_url: dict[str, str]) -> CensusResult:
    """Pure classification -- no I/O, so the whole thing is unit-testable.

    A row is IN SCOPE if it has a Generated_Comment and is either posted
    (`counts_as_posted`) or pending (Reviewer_Decision == "Approve" and not
    posted). Rejected / not-queued rows are out of scope -- they will not post,
    so whether they quote is moot. An in-scope row with no joinable Post_Text is
    NOT-EVALUABLE and reported separately, never dropped: evaluable +
    not-evaluable = in-scope, a strict partition.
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
        spans = quote_spans(comment, post)
        if spans:
            bucket.flagged.append((r, spans))
    return CensusResult(posted, pending, not_evaluable)


def _rate(bucket: Bucket) -> str:
    if bucket.evaluable == 0:
        return "n/a (0 evaluable)"
    pct = 100 * len(bucket.flagged) / bucket.evaluable
    return f"{len(bucket.flagged)}/{bucket.evaluable} = {pct:.0f}%"


def _load_post_text() -> dict[str, str]:
    """Post_Text keyed by normalized Post_URL, read from Scored Posts. Header
    check BEFORE the positional read -- the census discipline: inserting one
    column before Post_Text would shift every cell and the join would silently
    read the wrong field."""
    sheets.verify_schemas(SCORED)
    rows = rows_to_dicts(sheets.get_values(SCORED.all()), SCORED_POSTS_COLUMNS)
    out: dict[str, str] = {}
    for r in rows:
        url = normalize_url(r.get("Post_URL") or "")
        if url:
            out.setdefault(url, r.get("Post_Text") or "")
    return out


def _print_bucket(bucket: Bucket, row_of) -> None:
    print(f"\n{'-' * 78}")
    print(f"{bucket.label}: quote rate {_rate(bucket)}")
    print("-" * 78)
    if not bucket.flagged:
        print("  (no verbatim post-quotes found)")
        return
    for r, spans in bucket.flagged:
        qid = str(r.get("Queue_ID", "")).strip()
        print(f"  Queue_ID {qid}  sheet row {row_of.get(qid, '?')}  "
              f"author={r.get('Author_Name', '')!r}")
        for s in spans:
            print(f"    lifted: \"{s}\"")


def main() -> int:
    sheets.verify_schemas(QUEUE)
    post_by_url = _load_post_text()
    raw = rows_to_dicts(sheets.get_values(QUEUE.all()), QUEUE_COLUMNS)
    rows = [dict(r, _sheet_row=i + 2) for i, r in enumerate(raw)
            if str(r.get("Queue_ID", "")).strip()]
    row_of = {str(r.get("Queue_ID", "")).strip(): r.get("_sheet_row") for r in rows}

    result = bucket_rows(rows, post_by_url)
    measured = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    print("=" * 78)
    print(f"VERBATIM POST-QUOTE CENSUS -- measured {measured}   READ ONLY, nothing written")
    print(f"{len(rows)} queue rows; {result.in_scope()} in scope "
          f"(posted or approved-pending, with a comment)")
    print("A 'quote' = a verbatim lift of the post that, after boundary stopwords")
    print("are trimmed, is still >=4 words. Report-only: rule 5 never gates. See P99/#229.")
    print("=" * 78)

    _print_bucket(result.posted, row_of)
    _print_bucket(result.pending, row_of)

    print(f"\n{'-' * 78}")
    print(f"NOT EVALUABLE: {len(result.not_evaluable)} in-scope row(s) had no "
          "joinable Post_Text")
    print("Counted here, never dropped: evaluable + not-evaluable = in scope.")
    print("-" * 78)
    for r, label in result.not_evaluable:
        qid = str(r.get("Queue_ID", "")).strip()
        print(f"  Queue_ID {qid}  sheet row {row_of.get(qid, '?')}  bucket={label}")

    by = Counter()
    by["posted flagged"] = len(result.posted.flagged)
    by["pending flagged"] = len(result.pending.flagged)
    print(f"\n{'=' * 78}")
    print(f"SUMMARY  posted {_rate(result.posted)}   pending {_rate(result.pending)}   "
          f"not-evaluable {len(result.not_evaluable)}")
    print("Write any rate down WITH the clock time above, or do not write it down.")
    print("=" * 78)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
