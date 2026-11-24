# Google Sheets → Cloudflare D1: migration plan

Written 2026-11-24. Status: **phase 1 built and live-verified (Parts A and B, on Run_Log and Queue); column projection added.**
Offline: `tests_d1_store.py` (131 PASS; 18 + 6 mutants, each killed by a named FAIL).

**First live run, 2026-11-24 (tab `VT 20261124T202642`): PASS, exit 0.**
Against D1 database `huddleup-d1-vertical` (location hint ENAM), token scoped to
Account · D1 · Edit on the one account. Part A matched local SQLite on all 17
steps; 11.3 s live over the scenario, 365 rows read, 103 written. Per-step
latency is ~300 ms per HTTP request (a write step is 2–3 requests because of
the read-back echo, so ~600–900 ms); the first `ensure_tab` was 2.7 s (cold
start). Part B was skipped on that first run (no `GOOGLE_SERVICE_ACCOUNT_JSON`).

**Second live run, 2026-11-24 (tab `VT 20261124T203814`): PASS, exit 0, Parts
A and B.** Part A again 17/17. Part B copied the real Run_Log (203 rows × 33
cols, read-only on Sheets; pipeline paused, so no concurrent writer) into D1 in
1.4 s / 2 requests, then compared six ranges — whole tab, `1:1`, `A:A`,
`A2:C20`, the last 50 rows, `B:B` — and every one was cell-for-cell equal.

Latency, measured (one run, so indicative): bounded reads are at parity with
Sheets (~300–370 ms both). **Whole-column and whole-tab reads are 2–4× slower
on D1** (`A:A` 845 ms vs 336, `B:B` 1020 vs 357, whole tab 1572 vs 414),
because a column read still scans and returns every full row (`vals` is one
JSON blob per row; 204 rows read for one column). Fine at Run_Log's size; on
Queue (2,659 rows) it should be measured before cutover, and if it matters the
fix is server-side `json_extract` for column ranges, not a schema change.

**Third live run, 2026-11-24 (tab `VT 20261124T213831`): PASS, exit 0, Part B
on the real Queue** (`Comment_Review_Queue`, 2,661 rows × 34 cols, read-only on
Sheets, pipeline paused). Part A 17/17 again. The copy-in took 12.7 s over 14
requests (5,324 rows written: each row counts twice, table + primary-key
index). All six ranges cell-for-cell equal. Latency, Sheets vs D1:

| Range | Sheets | D1 (whole rows) |
|---|---|---|
| whole tab | 1074 ms | 2453 ms |
| `1:1` | 782 ms | 309 ms |
| `A:A` | 440 ms | 2017 ms |
| `A2:C20` | 352 ms | 301 ms |
| last 50 rows | 479 ms | 402 ms |
| `B:B` | 474 ms | 1895 ms |

Bounded reads are at parity or faster; **column reads were ~4× slower**,
because each one returned all 2,661 full rows. The pipeline does read Queue
columns on their own (`QUEUE.col(...)` in auto_reply, inbound_generation,
generation), and a `batch_get_values` of N columns paid for N full copies.

**Fix (PR #462): column projection.** A read of at most
`PROJECT_MAX_COLS` (4) columns now asks D1 for just those cells
(`json_extract(vals, '$[i]')` per column) instead of whole rows. Rows *read*
(the billed unit) are unchanged; only the payload shrinks. Wider reads, such as
`QUEUE.all()` (32 columns) and whole-tab reads, still fetch whole rows, so the
whole-tab gap (~2.3×) remains. That is a payload cost that a 32-column read
cannot avoid; if it matters at cutover, phase 3's Worker binding or phase 5's
real tables are the levers, not this grid.

**Fourth live run, 2026-11-24 (tab `VT 20261124T215146`), with projection: PASS,
exit 0.** Part A 17/17; Queue copy-in 12.0 s; all six ranges cell-for-cell equal.

| Range | Sheets | D1 before | D1 projected |
|---|---|---|---|
| whole tab | 1140 ms | 2453 ms | 2058 ms |
| `1:1` | 425 ms | 309 ms | 325 ms |
| `A:A` (Queue_ID) | 439 ms | 2017 ms | **430 ms** |
| `A2:C20` | 448 ms | 301 ms | 333 ms |
| last 50 rows | 430 ms | 402 ms | 421 ms |
| `B:B` (Post_URL) | 477 ms | 1895 ms | **1360 ms** |

`A:A` is now at parity. `B:B` improved by about 30% but is still ~3× Sheets,
because Post_URL is a long string on every row: the payload is the column
itself, which projection cannot shrink further. Rows read are unchanged (2,662
for a column, as before). The whole-tab gap is unchanged, as expected; the
move between runs is noise. Each figure is one run, so treat it as indicative.

Write budget, measured: copying the Queue once wrote 5,324 rows against a
100,000/day free-tier cap. Daily pipeline writes are a few hundred rows, so the
cap is not a constraint, but a whole-tab rewrite loop would be.

Measured cost implication: a cycle's worth of whole-tab reads is cheap against
the 5M rows-read/day free tier, but latency is per *request*, not per row —
callers that loop row-by-row would be slow; batch reads/writes as today.

Run it (PowerShell, from the repo root, token never pasted into chat):

```
$env:D1_ACCOUNT_ID = "<account id>"; $env:D1_DATABASE_ID = "<database id>"
$env:CLOUDFLARE_API_TOKEN = Read-Host -MaskInput "D1 token"
python d1_vertical_test.py            # add --no-parity to skip the Sheets copy
```

## What moves and what stays

| Tab | Where | Why |
|---|---|---|
| Queue, Run_Log, Engagement_Log, probe/census/report tabs | **D1** | Machine-written, large, read in whole ranges every cycle. These hit the Sheets quota (60 writes/min, run 29740476930) and grow without bound (Queue: 2,659 rows on 2026-11-24). |
| Config | **Sheets** | Hand-edited by design. The five BLOCKED keys move only by deliberate hand edit, and D1 has no spreadsheet view to edit in. |
| Comment review queue / anything Derek reads by eye | **Sheets** (for now) | Human-facing. Moving it needs a view (a small Worker page or a read-only export) first. |

This is a hybrid on purpose. "No more Sheets at all" would need a UI for
Config before it is safe; that is phase 4, not phase 1.

## The seam: route by tab, keep every caller

`src/sheets.py` is the only module that talks to the Sheets API. Callers speak
the **Sheets values API** — A1 ranges like `'Queue'!A2:AF`, `'Tab'!1:1`,
`W9:X9` — in about 75 `get_values` calls and ~60 files.

Phase 1 does **not** rewrite those callers. `src/d1_store.py` implements the
same functions (`get_values`, `update_values`, `clear_values`, `append_rows`,
`batch_get_values`, `batch_update_values`, plus tab existence for
`ensure_tab` / `ensure_columns`) over a **grid table** in SQLite:

```sql
grid_tabs (tab TEXT PRIMARY KEY)
grid_rows (tab TEXT, r INTEGER, vals TEXT /* JSON array of strings */, PRIMARY KEY (tab, r))
```

`sheets.py` sends a call to D1 when its tab is listed in the `D1_TABS`
environment variable, and to Sheets otherwise. **Unset `D1_TABS` = today's
behaviour exactly**, so the switch is per tab, reversible, and off by default.

### What the emulation approximates (a proxy, stated as one)

The grid store reproduces what the code reads back from Sheets, not
everything Sheets does:

- Reads return strings, trailing empty cells and rows trimmed, leading/interior
  empty rows kept as `[]` — Sheets' `FORMATTED_VALUE` shape.
- Writes: `None` skips the cell (Sheets skips nulls); `True/False` → `TRUE/FALSE`;
  integral floats → `"5"`, other numbers → `repr`. **Number formats, dates and
  formulas are not evaluated**: a `USER_ENTERED` `=SUM(...)` is stored as text.
  Nothing in the pipeline writes formulas today; a grep for `"=` writes is the
  check before routing a new tab.
- `append_rows` appends after the last non-empty row. Sheets' "table detection"
  can differ on a tab with gaps; the pipeline's tabs have none.
- Each write is read-modify-write in one D1 batch. The REST API does **not**
  guarantee a batch is atomic (cloudflare/developer-platform#79), and two
  writers on the same row can race. The pipeline already serialises writers
  with workflow `concurrency:` groups; that is what makes this safe, not D1.

## Access path

Phase 1 uses the **D1 REST API** (`POST /accounts/{acct}/d1/database/{db}/query`,
body `{"batch": [{sql, params}]}`) with a Cloudflare API token scoped to
**Account → D1 → Edit**. No Worker deploy is needed (wrangler does not install
here, and dispatcher auto-deploy is off).

Limits that shape the design:
- **Free tier daily read/write caps are enforced since 2026-09-01**; over the cap,
  queries fail until 00:00 UTC. A full-Queue read costs ~2.7k rows read. The
  vertical test prints rows read/written per operation so the daily budget can
  be computed from measurement, not guessed.
- Cloudflare API rate limit (~1,200 requests / 5 min per user). Per-row writes
  are batched into one request.
- 100 bound parameters per statement; each statement here binds ≤ 3.

If the REST rate limit or latency bites, phase 3 moves access behind a D1
binding on a Worker endpoint — the executor interface in `d1_store.py` is the
only thing that changes.

## Phases

1. **Grid store + vertical test** (this change). Offline suite against local
   SQLite. Live test: synthetic tab through every function, identical results
   on D1 and local SQLite; then a **read-only** copy of a real tab from Sheets
   into D1 and the same real ranges read from both must match cell for cell.
2. **Shadow one tab.** Route `Run_Log` (append-mostly, low blast radius) to D1
   while also writing Sheets; a daily census diffs them. Gate: 7 days, zero diff.
3. **Cut over machine tabs** (Run_Log, then Engagement_Log, then Queue last —
   it carries the cap ledger, see `ledger.counts_as_posted`). Discrepancy census
   and the posted-count check must read D1 before Queue moves.
4. **Human views.** A read-only export or Worker page for the queue; only then
   consider Config.
5. **Normalise.** Replace the grid table with real tables per tab (typed
   columns, indexes on Queue_ID / Post_URL). Callers move off A1 ranges one
   module at a time. Not before phase 3 is stable.

## What this does not change

The cap, pacing, breakers and ledger logic are untouched: they read the same
values through the same functions. Config keys stay in Sheets, so every
"the sheet wins" rule in CLAUDE.md still holds.
