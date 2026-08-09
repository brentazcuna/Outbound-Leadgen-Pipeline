# P80 deploy order — THE SHEET EDIT COMES FIRST

**Merging this PR before adding a `Query` header cell to the live Scored Posts
tab will HALT THE DAILY CYCLE.** Not degrade it, not silently no-op it — halt
it, on the first write of the first cycle after merge.

## The mechanism

`write_rows` (`src/scoring.py`) calls
`sheets.verify_header(SCORED_POSTS_TAB, SCORED_POSTS_COLUMNS)` before it writes
anything. `verify_header` (`src/sheets.py:193`) compares

```
[c.strip() for c in actual_row[: len(expected)]] != expected
```

and raises `RuntimeError("Header mismatch ... Aborting: never write blindly by
position.")` on any difference.

P80 grows `SCORED_POSTS_COLUMNS` from 26 to 27. The live tab has 26. So
`actual_row[:27]` yields a 26-item list, which cannot equal a 27-item list, and
every scoring write aborts.

**Measured, not inferred — the live header was read directly on 2026-08-09:**
`'Scored Posts'!1:1` returns `columnCount: 26`, ending `... F1_Reason,
F2_Reason`. There is no `Query` column and nothing in the repo creates one.

## Why nothing self-heals this

`sheets.ensure_columns` exists and does exactly this job — appends missing
required columns at the end, by name, leaving human-added columns alone. **It is
never called for Scored Posts.** Its only production caller is
`sheet_maintenance.py:299`, and that call passes `QUEUE_TAB` / `QUEUE_COLUMNS`.
The Queue tab is provisioned automatically; Scored Posts is not.

This is the asymmetry to remember: **a Queue column append is self-healing, a
Scored Posts column append is a manual sheet edit.** The two tabs do not behave
the same way and the code gives no hint of it at the call site.

## The fix, in order

1. **First**, add `Query` as the header of column **AA** on the Scored Posts
   tab — cell `AA1`, exact string `Query`, no trailing space. Nothing else; the
   26 existing headers must not move.
2. **Then** merge this PR.

Step 1 alone is harmless while the code is still at 26 columns: `verify_header`
compares only `actual_row[:26]`, so a 27th header it does not know about is
ignored. That is what makes this ordering safe rather than a coordinated
deploy — **there is no window in which the pipeline is broken, provided the
sheet edit lands first.** Doing it in the other order breaks every cycle in
between.

## Verifying after both steps

Dispatch `dump-rows.yml` on `Scored Posts` for a fresh slice and confirm column
AA is populated on rows written after the merge. Rows written before it will
have an empty AA forever — this is backfill-free by design, and the sweep in
PR #96 is what covers the historical question.

## Why this file exists

CLAUDE.md's standing lesson is that the sheet is authoritative at runtime and
nothing keeps it in step with the code by itself — the `verifier_version` drift
and the inert-pacing-defaults of PR #54 are both instances. This is the same
class of problem pointing the other way: PR #54 was a code change that did
nothing because the sheet overrode it; **P80 is a code change that breaks
everything because the sheet has not caught up.** Same root cause, opposite
symptom, and the failure here is loud rather than silent — which is the better
direction, but only if someone reads this before merging.
