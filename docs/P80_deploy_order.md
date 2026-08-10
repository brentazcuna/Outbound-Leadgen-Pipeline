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
   tab. This is **TWO API calls, not one** — see below. Exact string `Query`,
   no trailing space. Nothing else; the 26 existing headers must not move.
2. **Then** merge this PR.

### Step 1 is two calls: widen the grid, THEN write the cell

**Writing `AA1` directly fails.** A Google Sheet has a fixed grid size, and the
Scored Posts tab's grid was exactly 26 columns wide — so cell `AA1` did not
exist to be written to. The first attempt returned:

```
Range ('Scored Posts'!AA1) exceeds grid limits. Max rows: 2582, max columns: 26
```

The working sequence, performed 2026-08-09:

1. `spreadsheets.batchUpdate` → `updateSheetProperties` with
   `gridProperties.columnCount = 27` on `sheetId: 0` (Scored Posts). Widening
   the grid alone adds an empty, unnamed column and is harmless.
2. `spreadsheets.values.update` on `'Scored Posts'!AA1` = `Query`.
3. Re-read `'Scored Posts'!1:1` and confirm 27 headers in `SCORED_POSTS_COLUMNS`
   order. **Read it back — do not assume the write landed**, which is the same
   discipline the v1.6 incident taught.

**This is exactly what `sheets.ensure_columns` does for you** and why the
asymmetry above matters more than it first appears: `ensure_columns` handles the
grid resize *and* the header write, so a Queue column append is genuinely one
call, while a Scored Posts append is two plus a verification. Doing it by hand
means doing both halves.

A note for whoever adds column AB: the grid is now 27 wide, so the next append
needs the same widen-first sequence. This does not get easier until Scored Posts
is wired to `ensure_columns` the way the Queue tab is.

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
