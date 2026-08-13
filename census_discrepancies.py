"""Census the whole Comment_Review_Queue for rows whose posting sources
disagree, and count what has actually posted. READ ONLY. [2026-08-13]

WHY THIS EXISTS. `src/ledger.py`'s live alarm reports only what is actionable
NOW: evidence-without-status of any date, plus status-without-evidence stamped
today. That scoping is deliberate -- an alarm that fires on years of legacy
rows every wake becomes noise and loses the next real sighting. But it means
the live alarm is NOT an audit, and `Ledger.discrepancies()` is unscoped
precisely so an audit can exist. This is that audit.

TWO QUESTIONS IT ANSWERS, both of which the repo has wanted and could not get:

1. WHAT WILL THE ALARM FIRE ON? Before shipping a change to the alarm,
   "repairing the three known rows makes it quiet" is an assumption. This
   measures it. Run it BEFORE merging, not after: finding out from the issue
   comments spends the alarm's credibility to learn something a read could
   have told you.

2. HOW MANY COMMENTS HAVE ACTUALLY POSTED, EVER? CLAUDE.md has carried a
   running total that was wrong three times, always too low, always because a
   count was taken once and written down as a standing fact. It said a real
   total "needs a Posted_At census across the whole queue, which nothing in
   this repo can run" -- true until `dump_rows` gained the posting columns
   (PR #119), and false since. Counting is now cheaper than re-deriving.
   **Whoever wants the lifetime number: run this, do not add up the daily
   rows.**

HOW TO DISPATCH IT -- and the first version of this file got this WRONG, so
read it rather than assuming. GitHub reads the workflow FILE from the ref you
dispatch, not from the default branch. So every piece has to be on the SAME
ref: this script, `.github/workflows/discrepancy-census.yml`, and
`src/ledger.py`. Until they are, a dispatch either 422s (no such workflow on
that ref) or dies in the interpreter before the guard below can say anything
useful.

    gh workflow run discrepancy-census.yml --ref <ref that has all three>

READ ONLY, enforced three ways: this module imports no write function, the
workflow that runs it passes only GOOGLE_SERVICE_ACCOUNT_JSON (no
ANTHROPIC_API_KEY, no APIFY_TOKEN, no UNIPILE_* -- so no billed call and no
post are possible by construction), and it takes no input that could select a
write target.

WHY IT COUNTS THROUGH THE LEDGER RATHER THAN ITS OWN PREDICATE. A census that
re-implemented "what counts as posted" would be a seventh site answering that
question, and the divergence between such sites is the whole reason
src/ledger.py exists. If this script and the poster ever disagree about a row,
that must be a bug in one shared function, not a difference of opinion between
two.
"""
from __future__ import annotations

import sys
from collections import Counter

from src import sheets
from src.core import QUEUE, QUEUE_COLUMNS, rows_to_dicts


def _load_ledger():
    """Import the Ledger, or explain how to run this instead of crashing.

    LAZY, and that is not style. At module scope this import made the whole
    file unimportable on any ref without src/ledger.py -- which meant the
    counting below could not be driven by a test at all, and a cold review
    found two mutants surviving in exactly that untested arithmetic. Importing
    inside a function lets the tests stub this out and drive main() on any
    ref, while a real dispatch still gets the message below.
    """
    try:
        from src import config as config_mod
        from src import ledger
    except ImportError as exc:
        print(
            f"This census needs src/ledger.py, which is not on this ref ({exc}).\n"
            "GitHub reads the workflow file from the ref you dispatch, so the\n"
            "script, the workflow and src/ledger.py must all be on the SAME ref:\n"
            "    gh workflow run discrepancy-census.yml --ref <ref with all three>",
            file=sys.stderr,
        )
        raise SystemExit(2)
    return ledger, config_mod


def _iso_day(stamp: str) -> str | None:
    """The ET day of a Posted_At, or None when it is not an ISO date.

    NOT STRIPPED, deliberately, matching `ledger._stamp_text` -- which carries
    its own comment saying so, because the cap's daily counter does a prefix
    match on the raw cell. If this stripped and the counter did not, a
    Posted_At with a leading space would bucket to a real day here and to NO
    day there: two sites answering the same question differently, which is the
    divergence this script exists not to create.

    A non-ISO stamp (a hand edit like `8/9/2026 13:05`) returns None rather
    than inventing a bucket. The docstring's ET-ISO guarantee holds for
    poster-written rows only; the 2026-07-23 launch rows and anything repaired
    by hand are not covered by it.
    """
    if len(stamp) >= 10 and stamp[4] == "-" and stamp[7] == "-":
        return stamp[:10]
    return None


def main() -> int:
    ledger, config_mod = _load_ledger()

    # Header check BEFORE the read, the house discipline everywhere a tab is
    # read by POSITION (poster.run, generation, scoring, check_account_health,
    # reset_queue_decisions). rows_to_dicts is a bare zip: insert one column
    # before Posted_Status and every cell shifts, so Posted_Status would read
    # Sync_Status and Posted_Comment_ID would read Date_Added. The census
    # would then report a large, confident, entirely fabricated set of
    # anomalies -- and this tool exists to be BELIEVED about that number.
    # dump_rows.py omits this check and this script was copied from it, but
    # dump_rows prints raw rows a human sanity-checks; this prints one
    # aggregate that gets written down as fact. Different tolerance.
    sheets.verify_schemas(QUEUE)

    cfg = config_mod.load()
    fallback = cfg.unipile_account_id
    raw = rows_to_dicts(sheets.get_values(QUEUE.all()), QUEUE_COLUMNS)
    # _sheet_row mirrors poster._queue_rows: same blank-Queue_ID filter, same
    # +2 offset. Carried into the output because repairing a row by hand needs
    # the sheet row number, and without it the operator does a second lookup.
    rows = [dict(r, _sheet_row=i + 2) for i, r in enumerate(raw)
            if str(r.get("Queue_ID", "")).strip()]

    led = ledger.Ledger.from_rows(rows, fallback)
    anomalies = led.discrepancies()
    row_of = {str(r.get("Queue_ID", "")).strip(): r.get("_sheet_row") for r in rows}

    print("=" * 78)
    print(f"DISCREPANCY CENSUS -- {len(rows)} queue rows   READ ONLY, nothing written")
    print(f"fallback account (blank Posted_By_Account attributes here): {fallback}")
    print("=" * 78)

    by_kind = Counter(a.kind for a in anomalies)
    print(f"\nTOTAL DISAGREEING ROWS: {len(anomalies)}")
    for kind, n in sorted(by_kind.items()):
        print(f"  {kind}: {n}")

    # EVIDENCE_WITHOUT_STATUS is the one that is never benign -- a real,
    # public comment whose status cell no longer says so. It is also the kind
    # the live alarm reports regardless of date, so this list IS what the
    # alarm will fire on every wake until these rows are repaired.
    evidence_only = [a for a in anomalies if a.kind == ledger.EVIDENCE_WITHOUT_STATUS]
    print(f"\n{'-' * 78}")
    print(f"EVIDENCE WITHOUT STATUS -- {len(evidence_only)} row(s)")
    print("The live alarm reports these EVERY WAKE, at any date, until repaired.")
    print("Each is a comment that is public on LinkedIn with no Posted row.")
    print("-" * 78)
    for a in evidence_only:
        print(f"  Queue_ID {a.queue_id}  sheet row {row_of.get(a.queue_id, '?')}  "
              f"account={a.account_id}")
        print(f"    Posted_At         : {a.posted_at or '(BLANK -- counts toward no day)'}")
        print(f"    Posted_Comment_ID : {a.posted_comment_id}")
        print(f"    Posted_Status     : {a.posted_status!r}")

    status_only = [a for a in anomalies if a.kind == ledger.STATUS_WITHOUT_EVIDENCE]
    print(f"\n{'-' * 78}")
    print(f"STATUS WITHOUT EVIDENCE -- {len(status_only)} row(s)")
    print("Mostly legacy: rows posted before the Posted_Comment_ID column")
    print("existed read this way forever. The live alarm reports these ONLY")
    print("when stamped today, which is why they are not a source of noise.")
    print("-" * 78)
    for a in status_only:
        print(f"  Queue_ID {a.queue_id}  sheet row {row_of.get(a.queue_id, '?')}  "
              f"Posted_At={a.posted_at or '(blank)'}  status={a.posted_status!r}")

    # The lifetime count, bucketed by ET day. `Posted_At` is written as ET-ISO
    # by the poster, so the date prefix IS the ET day -- no conversion, and no
    # opportunity to repeat the UTC/ET mix-up that has already produced one
    # wrong claim in this repo. Rows whose stamp is missing or not ISO are
    # counted in the total and reported separately rather than bucketed, so
    # the total is a partition of the counts_as_posted set: every posted row
    # lands in exactly one of per_day or unbucketed.
    print(f"\n{'=' * 78}")
    print("LIFETIME POSTED CENSUS, bucketed by ET day")
    print("Counted through ledger.counts_as_posted: a row counts if EITHER its")
    print("status or its posting evidence says it posted, so a swept row is")
    print("still counted here.")
    print("=" * 78)
    per_day: Counter = Counter()
    unbucketed = []
    for r in rows:
        if not ledger.counts_as_posted(r):
            continue
        day = _iso_day(r.get("Posted_At") or "")
        if day is None:
            unbucketed.append(r)
        else:
            per_day[day] += 1
    for day in sorted(per_day):
        print(f"  {day}  {per_day[day]:>3}")
    if unbucketed:
        print(f"\n  {len(unbucketed)} posted row(s) with a missing or non-ISO "
              "Posted_At, counted in the total but not bucketed:")
        for r in unbucketed:
            print(f"    Queue_ID {str(r.get('Queue_ID', '')).strip()}  "
                  f"sheet row {r.get('_sheet_row')}  "
                  f"Posted_At={(r.get('Posted_At') or '')!r}")
    total = sum(per_day.values()) + len(unbucketed)
    print(f"\n  LIFETIME TOTAL: {total}")
    print("\nWrite this number down WITH the clock time it was measured, or do")
    print("not write it down -- every version of that total which omitted one")
    print("was wrong inside a day.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
