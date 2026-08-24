"""V2 observation census (#311): roll up the V2 arm's yield funnel and land it
where Derek reads everything else. READ-MOSTLY -- reads Scored Posts and the
queue, writes ONE dedicated rollup tab and nothing else. [2026-08-24]

WHY THIS EXISTS. Spec #308 turns the V2 multi-topic lane on as an OBSERVED
trial: Derek wants to see how his conversation-lane model behaves in production
without anyone steering the outcome. The pure rollup (src/v2_report.v2_rollup,
#310) computes the funnel scored -> eligible -> queued -> posted per scrape-day,
per conversation-lane, and per sole-source query; this thin wrapper loads the
live rows, calls it, and renders the result to two surfaces: a Derek-facing
rollup tab and the Actions log. It never cuts, drops, reweights, or steers
query selection -- observation only (user stories 2/3/4/19).

SAFETY BY CONSTRUCTION -- the same discipline as census_discrepancies.py, with
ONE deliberate difference (it writes a single rollup tab). The workflow that
runs this passes GOOGLE_SERVICE_ACCOUNT_JSON and nothing else: no APIFY_TOKEN,
no ANTHROPIC_API_KEY, no UNIPILE_* -- so a scrape, a billed scoring call and a
POST are all impossible, not merely unused (acceptance criterion / user story
10). The write is tab-scoped by construction too: every write below targets the
rollup tab by name via sheets.ensure_tab / clear_values / update_values, so the
queue and Scored Posts are never touched and the Apps Script onEdit trigger --
which fires only on the queue -- cannot be involved.

WHY IT COUNTS THROUGH src/v2_report AND src/ledger RATHER THAN ITS OWN LOGIC.
posted is counted through ledger.counts_as_posted (status OR posting-evidence
union), the same rule the poster's daily cap counts by; a census that
re-implemented "what counts as posted" would be another site answering that
question, and the divergence between such sites is why src/ledger.py exists. The
funnel arithmetic lives in src/v2_report.py, unit-tested with in-memory rows;
this file is deliberately thin so it needs no live sheet to trust.

DISPATCH -- every piece must be on the SAME ref (GitHub reads the workflow file
from the ref you dispatch, not from the default branch), so this script,
.github/workflows/v2-census.yml, src/v2_report.py and src/ledger.py all have to
be on it:

    gh workflow run v2-census.yml --ref <ref with all of them>
"""
from __future__ import annotations

from datetime import datetime, timezone

from src import sheets, v2_report
from src.core import (
    SCORED, QUEUE, SCORED_POSTS_COLUMNS, QUEUE_COLUMNS,
    Schema, rows_to_dicts,
)

# This script OWNS this tab outright (see sheets.ensure_tab's "offline
# probe/report scripts that own their own tab" note). It is not a pipeline tab:
# no stage reads or writes it, so auto-creating it here papers over nothing.
ROLLUP_TAB = "V2 Yield Rollup"
# Ranges come from a Schema, never hand-typed A1 -- the same order-of-truth
# discipline every other tab uses, so the clear/write range cannot drift from
# the header ensure_tab writes. Its columns ARE v2_report.SHEET_COLUMNS.
ROLLUP = Schema(ROLLUP_TAB, tuple(v2_report.SHEET_COLUMNS))


def main() -> int:
    # Header check BEFORE any read, the house discipline everywhere a tab is read
    # by POSITION (rows_to_dicts is a bare zip: one inserted column shifts every
    # cell). Both tabs are read positionally below, so both are verified first --
    # and outside any try/except, so a drift aborts having written nothing. If
    # this passed a drifted header through, the census would report a large,
    # confident, entirely fabricated funnel, and this tool exists to be believed
    # about those numbers.
    sheets.verify_schemas(SCORED, QUEUE)

    scored = rows_to_dicts(sheets.get_values(SCORED.all()), SCORED_POSTS_COLUMNS)
    raw_queue = rows_to_dicts(sheets.get_values(QUEUE.all()), QUEUE_COLUMNS)
    # Same blank-Queue_ID filter poster._queue_rows and census_discrepancies use:
    # trailing empty rows carry no Queue_ID and are not real queue entries.
    queue = [r for r in raw_queue if str(r.get("Queue_ID", "")).strip()]

    rollup = v2_report.v2_rollup(scored, queue)
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 1) Actions log.
    print(v2_report.to_text(rollup, generated_at))

    # 2) The Derek-facing rollup tab. ensure_tab creates it (or verifies its
    # header) -- never trusting the write, it reads the header back. Then clear
    # the whole data range before writing: the row count SHRINKS between runs
    # (fewer active lanes/queries on a quiet day), so an overwrite alone would
    # strand a longer previous run's tail rows below the new data. The clear is
    # scoped to this tab's own columns.
    #
    # clear-then-write is NOT atomic: if the update fails after the clear
    # succeeds, the tab is left empty until the next run. Acceptable here -- the
    # tab is fully regenerated every dispatch and daily run, so an empty tab
    # self-heals on the next wake and can never be mistaken for real yield (the
    # footer disclaimer is gone too). It is a report, not a source of truth.
    sheets.ensure_tab(ROLLUP_TAB, v2_report.SHEET_COLUMNS)
    sheets.clear_values(ROLLUP.all())      # 'V2 Yield Rollup'!A2:<lastcol>
    data_rows = v2_report.to_sheet_rows(rollup, generated_at)
    sheets.update_values(ROLLUP.all(), data_rows)  # anchors at A2, expands down

    print(f"\nWrote {len(data_rows)} row(s) to the '{ROLLUP_TAB}' tab "
          f"(observation-only; queue and Scored Posts untouched).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
