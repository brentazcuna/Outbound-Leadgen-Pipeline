"""Census the whole Comment_Review_Queue for rows whose posting sources
disagree, and count what has actually posted. READ ONLY. [2026-08-13]

WHY THIS EXISTS. `src/ledger.py`'s live alarm reports only what is actionable
NOW: evidence-without-status of any date, plus status-without-evidence stamped
today. That scoping is deliberate -- an alarm that fires on years of legacy
rows every wake becomes noise and loses the next real sighting. But it means
the live alarm is NOT an audit, and `Ledger.discrepancies()` is unscoped
precisely so an audit can exist. This is that audit.

TWO QUESTIONS IT ANSWERS, both of which the repo has wanted and could not get:

1. WHAT WILL THE ALARM FIRE ON? Before shipping the alarm, "repairing the
   three known rows makes it quiet" is an assumption. This measures it. Run it
   BEFORE merging a change to the alarm, not after: finding out from the issue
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

READ ONLY, enforced three ways: this module imports no write function, the
workflow that runs it passes only GOOGLE_SERVICE_ACCOUNT_JSON (no
ANTHROPIC_API_KEY, no APIFY_TOKEN, so no billed call is possible by
construction), and it takes no input that could select a write target.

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

# The Ledger lives on the branch that introduces it. This script is on master
# so that GitHub exposes its workflow for dispatch at all (workflow_dispatch is
# only offered for workflows present on the default branch) -- but it is meant
# to be dispatched against a ref that HAS the Ledger:
#
#     gh workflow run discrepancy-census.yml --ref <branch>
#
# A guarded import so that running it on a ref without the module gives an
# instruction instead of a traceback.
try:
    from src import ledger
    from src import config as config_mod
except ImportError as exc:  # pragma: no cover - exercised by ref choice, not tests
    print(
        f"This census needs src/ledger.py, which is not on this ref ({exc}).\n"
        "Dispatch it against a branch that has the Posting Ledger:\n"
        "    gh workflow run discrepancy-census.yml --ref <branch>",
        file=sys.stderr,
    )
    raise SystemExit(2)


def main() -> int:
    cfg = config_mod.load()
    fallback = cfg.unipile_account_id
    rows = rows_to_dicts(sheets.get_values(QUEUE.all()), QUEUE_COLUMNS)
    rows = [r for r in rows if str(r.get("Queue_ID", "")).strip()]

    led = ledger.Ledger.from_rows(rows, fallback)
    anomalies = led.discrepancies()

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
        print(f"  Queue_ID {a.queue_id}  account={a.account_id}")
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
        print(f"  Queue_ID {a.queue_id}  Posted_At={a.posted_at or '(blank)'}  "
              f"status={a.posted_status!r}")

    # The lifetime count, bucketed by ET day. `Posted_At` is written as ET-ISO
    # by the poster, so the date prefix IS the ET day -- no conversion, and no
    # opportunity to repeat the UTC/ET mix-up that has already produced one
    # wrong claim in this repo.
    print(f"\n{'=' * 78}")
    print("LIFETIME POSTED CENSUS, bucketed by ET day")
    print("Counted through ledger.counts_as_posted: a row counts if EITHER its")
    print("status or its posting evidence says it posted, so a swept row is")
    print("still counted here.")
    print("=" * 78)
    per_day = Counter()
    undated = 0
    for r in rows:
        if not ledger.counts_as_posted(r):
            continue
        stamp = (r.get("Posted_At") or "").strip()
        if len(stamp) >= 10:
            per_day[stamp[:10]] += 1
        else:
            undated += 1
    for day in sorted(per_day):
        print(f"  {day}  {per_day[day]:>3}")
    total = sum(per_day.values()) + undated
    print(f"\n  LIFETIME TOTAL: {total}"
          + (f"   ({undated} with no parseable Posted_At)" if undated else ""))
    print("\nWrite this number down WITH the clock time it was measured, or do")
    print("not write it down -- every version of that total which omitted one")
    print("was wrong inside a day.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
