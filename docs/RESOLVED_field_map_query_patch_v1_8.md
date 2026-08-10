# RESOLVED 2026-08-09 — applied as field_map **v1.8**

**This file is history. The correction it describes has SHIPPED**, via the
`rubric-patcher` skill, as field_map patch v1.8. Read `rubrics/field_map.md`
for the live text; nothing here is outstanding.

## The trap this file contained, kept because it nearly shipped

The "Proposed replacement text" below reads
`QUERY  [sheet-only, column AA] — ...`. **That form would have broken
`check_scoring_input_contract`.** The parser tests for the *exact substring*
`[sheet-only]` (`src/surface_preflight.py`, Leg 2):

```python
if "[sheet-only]" in target:
    continue
```

`[sheet-only, column AA]` does **not** contain `[sheet-only]` — the closing
bracket moved. The row would have been reclassified as a rubric input and the
preflight would have failed with "field_map.md ... maps ['QUERY'] as rubric
inputs but _post_block never emits them". Mutation-verified before shipping;
the mutation reproduces that exact error.

**The general rule: `[sheet-only]` is a machine-read token, not a label.**
Extra detail goes AFTER the closing bracket, never inside it. v1.8 records
this as a rejected alternative so the next reader of this table does not
reinvent it.

This is also a small lesson about hand-off notes: a document written to
specify an edit can carry a defect that the edit itself would surface, and
this one was only caught because the skill's Step 5 says to run the preflight
rather than trust the write-up.

---

**Original content follows, unchanged apart from the correction already
recorded inside it. Do not apply this directly.** `rubrics/field_map.md` is one of the
model-facing/field-map surfaces CLAUDE.md's "Editing rules" section covers --
every edit to it goes through the `rubric-patcher` skill, which is out of
scope for a plain code change. This file records precisely what that skill
run needs to change, so it isn't lost.

## Current text, line 43

```
query.search                       → QUERY  [sheet-only]
```

## Why it's wrong (twice over)

1. **It was already wrong before P80.** `[sheet-only]` claims QUERY reaches
   the Scored Posts sheet and stops there (as POST_URL genuinely does, one
   line above it). That was never true: `SCORED_POSTS_COLUMNS`
   (`src/core.py`) had no `Query` column, and `assemble_row()`
   (`src/scoring.py`) never copied the `QUERY` key into the row dict.
   `map_record()` (`src/apify_client.py:411`) computed
   `_dig(item, "query", "search", default=query_fallback)` and the value was
   silently discarded on every single row -- it reached neither the sheet
   nor the scoring prompt. `[sheet-only]` was describing an aspiration, not
   a measurement.

2. **P80 (2026-08-09) made half of that true and changed the other half.**
   `Query` is now `SCORED_POSTS_COLUMNS`' 27th column (AA), and
   `assemble_row()` copies `record["QUERY"]` into the row dict, so QUERY
   genuinely does reach the sheet now and does stop there (confirmed:
   `src/scoring.py`'s `_post_block` never references `QUERY`, so it still
   never reaches the scoring prompt). But the cell's VALUE is no longer
   simply "the query that matched this post":

   - **It may be more than one query.** Layer 1 (cross-query, in-batch)
     dedup in `scoring.dedup()` collapses a post matched by several keyword
     queries down to a single surviving row, and as of P80 it accumulates
     every collapsed record's `QUERY` value onto that survivor via a
     `_merge_queries()` helper -- sorted, deduplicated, semicolon-joined
     (e.g. `"literacy coaching;mandate compliance"`). A reader expecting one
     query string per cell will see this and should not assume it means
     several distinct posts or an error.
   - **It may not be a real query at all -- but this is now known to be
     RARE.** `src/main.py`'s per-lane loop passes a `query_fallback` string
     to `map_record()`: `f"lane:{lane_id} (unattributed, {len(queries)}
     queries)"` (e.g. `"lane:A (unattributed, 15 queries)"`). It fires only
     when the Apify actor did not populate `query.search` on the item.
     This marker is deliberately NOT a specific keyword: it says "one of
     these N queries found this post, unknown which" rather than looking
     like real per-keyword attribution it cannot back up.

     **CORRECTION, 2026-08-09.** An earlier version of this bullet said the
     fallback fires "empirically, most of the time", and that the cell would
     have been blank on nearly every row before P80. **Both were wrong.**
     The keyword-yield study's free pre-check (run 31296918242, 05:43 UTC)
     read an already-billed production dataset and found
     `item["query"]["search"]` populated on **383 of 383 rows -- 100%**.
     The actor does supply per-post attribution, so the `Query` cell will
     normally carry a real keyword string and the lane marker is the edge
     case, not the norm.

     The error came from inferring the actor's behaviour from OUR code: no
     caller passed a fallback, and no `Query` column existed, so the value
     was discarded either way -- which says nothing about whether the actor
     sent one. **A field being thrown away is not evidence that it was never
     populated.** The measurement was available for the cost of a dataset
     read the whole time.

## Proposed replacement text for line 43

```
query.search                       → QUERY  [sheet-only, column AA] — populated by the actor on 100% of rows (383/383, measured 2026-08-09); may be a SEMICOLON-JOINED, SORTED, DEDUPLICATED list of multiple queries (scoring.dedup() Layer-1 accumulates every cross-query duplicate's QUERY value onto the surviving row, src/scoring.py); RARELY reads a lane-fallback marker of the form `lane:<id> (unattributed, <n> queries)` (src/main.py) when the actor did not populate query.search on an item
```

A shorter alternative, if the skill run prefers to keep the table row
terse and move the detail into prose below the table:

```
query.search                       → QUERY  [sheet-only, column AA — see note below]
```

with a new note (mirroring the existing "POST_TEXT write contract" section
style) explaining the multi-query and lane-fallback cases above.

## Source of truth for this change

- `src/core.py` — `SCORED_POSTS_COLUMNS` (Query appended as column AA, P80)
- `src/apify_client.py:411` — `map_record()`, the `QUERY` key and
  `query_fallback` parameter
- `src/scoring.py` — `dedup()` (`_merge_queries()` accumulation, Layer 1
  only) and `assemble_row()` (`"Query": record["QUERY"]`)
- `src/main.py` (~line 70) — the lane-fallback marker construction
- `src/surface_preflight.py` — `check_scoring_input_contract()` docstring,
  corrected in the same P80 change to stop claiming QUERY was "written to
  the sheet and stop[ped] there" before it actually was
