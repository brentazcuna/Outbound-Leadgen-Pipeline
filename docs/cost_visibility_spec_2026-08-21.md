# Cost visibility spec — per-cycle Apify + Anthropic spend

**Status:** ready-for-agent. Produced by `/to-spec` from wayfinder map [#270](https://github.com/brentazcuna/huddleup-pipeline/issues/270) (tickets #271–#275), decided 2026-08-20/21 with Brent. Seams verified against the live tree 2026-08-21.
**Scope guard:** this is cost *visibility* (watch the pipeline get expensive / know the cost per posted comment), **not** cost *control*.

> **Revision — 2026-08-22 (column UX):** the six cost columns already shipped (tickets #277–#282, live on master). This revision is a **follow-up UX change to the existing columns**, not a greenfield build — implementers *modify* what's live. The changes: (1) reorder the columns to read Apify → Scoring → Generation → Verifier → Cost/post → Cost total; (2) display each cost as currency (`$`); (3) name the biller in each header (Anthropic vs Apify). It also records one clarification: `cost_per_post` **already includes Apify** (see below). The canonical column table in *Surface* below has been updated in place; the new **Revision — column UX** section at the end holds the delta, the two implementation constraints, and the manual sheet step.

---

## Problem Statement

As the operator of the HuddleUp pipeline, I can see that money is going out the door — the Anthropic Console shows an MTD figure (~$94.80 at spec time) and Apify has its own dashboard — but I have **no per-cycle, per-stage breakdown and no unit cost**. When a daily generate cycle runs, I can't tell how much the scrape cost versus scoring versus generation versus verification, I can't see a single "cost per posted comment" number, and I can't tell whether a spend spike came from Apify or Anthropic, or from which stage. The raw data to answer all of this is *already produced inside the run* — Anthropic token counts are accumulated every cycle, and Apify's actual USD is captured per run — but both are **discarded** without ever reaching a durable, chartable surface.

## Solution

Surface, on every daily generate cycle's Run_Log row, the USD cost of each Apify scrape and each Anthropic stage (scoring, generation+repair, verifier), a cycle total, and a headline **cost-per-posted-comment** rate. The token and USD data already exists in the run; this spec prices it, attributes it to the calling stage, and writes it to columns that can be charted and joined. Reconciliation against the Anthropic Console stays a deliberate **manual eyeball** — the org account that would unlock the programmatic Cost API was declined, and even with it the Cost API cannot attribute to a pipeline stage, is not per-cycle, and cannot see posted comments, so the in-code capture is required regardless.

The design lands on **two new pure, unit-testable seams** (`src/pricing.py`; a `cost_per_post` join function). Everything else is wiring at points that already exist — no new instrumentation in the Anthropic client, no new workflow, no second sheet write.

## User Stories

1. As the operator, I want each daily cycle's Run_Log row to show the Anthropic **scoring** spend in USD, so that I can see what candidate scoring costs per day.
2. As the operator, I want each row to show the **generation+repair** spend (folded together — repair only swaps the system prompt at the same call site), so that I can see what drafting comments costs.
3. As the operator, I want each row to show the **verifier** spend, so that I can see what the advisory verification stage costs.
4. As the operator, I want each row to show the **Apify** spend as *actual* vendor USD (not an estimate), so that scrape cost is exact and not a floor.
5. As the operator, I want a **cycle total** cost cell, so that I can chart total daily spend without summing four columns by hand.
6. As the operator, I want a **cost-per-posted-comment** cell, so that I have a single unit-economics number that survives backlog drains.
7. As the operator, I want the cost-per-post number computed over a **trailing 7-ET-day window**, so that it isn't distorted by the routine mismatch between spend-today and post-today during backlog drains.
8. As the operator, I want the cost-per-post **denominator to count only posted comments**, so that the number is genuinely cost-per-*posted*-comment and not diluted by drops/expiries.
9. As the operator, I want per-stage granularity rather than one lumped number, so that "which vendor and which stage spiked" is answerable from the sheet for free.
10. As the operator, I want all prices to live in **one code-owned module** rather than the Config tab, so that a stale sheet cell can never silently mis-cost fail-open (the exact failure `CLAUDE.md` warns against), and a price change is a reviewed PR.
11. As the operator, I want all four Anthropic token classes (uncached input, output, cache-write, cache-read) priced **exactly** at their distinct rates, so that heavily-cached stages (verifier, scoring) aren't systematically overstated and Console reconciliation stays possible.
12. As a developer, I want the three existing estimation scripts to import their rates from the one pricing module instead of re-declaring them, so that prices can't drift across copies.
13. As a developer, I want a single-declaration guard test on the pricing module (mirroring the existing `COST_PER_POST_USD` one), so that a re-declared rate fails the suite.
14. As the operator, I want the cost columns to exist **forward-only** with a sensible cold-start behavior, so that the metric is usable from day one and converges to a full 7-day window without a historical backfill.
15. As the operator, I want the whole thing computed **at the daily-cycle write** with no new workflow, so that operational surface area doesn't grow.
16. As the operator, I want reconciliation against the Console to be a documented **manual** step, so that I know the intended check without expecting a programmatic pull that was deliberately declined.
17. As a developer, I want `CONTEXT.md` glossary entries for the new concepts (with resolvable `binds:` lines) added at implement time, so that the domain model stays honest and `check_domain_glossary` passes.
18. As the operator, I want inbound reply-generation cost explicitly noted as a **deferred wrinkle**, so that the "room to grow" path is recorded rather than silently missing.

## Implementation Decisions

### Capture — the data already exists; today it's discarded

- **Anthropic per-stage tokens come from a snapshot-diff in `main.daily()`, not from the client.** Every model call funnels through `complete_json` → `_send()` → `_note_usage()` in `src/claude_api.py`, which accumulates cache-read / cache-write / uncached-in / output tokens into a process-global `_cache_stats`. **Crucially, `_note_usage` is keyed by content hash and cannot self-attribute to a calling stage.** Per-stage attribution is therefore done at the **single highest orchestration seam**: `main.daily()` runs the stages strictly sequentially (score → generate+repair → verify) and already calls `reset_cache_stats()` at cycle start and `snapshot_cache_stats()` at the end. Taking a `snapshot_cache_stats()` **delta at each stage boundary** yields per-stage token counts with **zero new instrumentation in `claude_api`**. Stage call sites for reference: scoring `src/scoring.py:277`; generation+repair `src/generation.py:696` (one call site — repair swaps only the system prompt); verifier `src/verifier.py:160`.
- **Apify cost is actual vendor USD.** `usageTotalUsd` is already captured per run into `ScrapeRun.usage_total_usd` (`src/apify_client.py:824/959`) and surfaced on `ScrapeResult.runs`, but has **no consumer**. Sum `run.usage_total_usd for run in result.runs` where the lane result is consumed (`src/main.py:84`). Confirmed all-in for the owning account (proxy + compute + transfer included) — genuine actual cost, not a floor.
- **Asymmetry to preserve:** Apify = actual USD; Anthropic = token × rate proxy. Only the Anthropic total is subject to Console drift. Document this at the surface.

### Pricing home — new module `src/pricing.py`

- One code-owned module holds **all** prices — **not** Config-tab keys. Prices are vendor facts, not runtime knobs; a stale Config cell would silently mis-cost fail-open. A price change is a reviewed PR — correct friction for something that moves ~twice a year.
- **Anthropic `claude-opus-4-8`, per M tokens (confirmed 2026-08-20, ticket #271):** input $5.00, output $25.00, 5-min cache-write $6.25, cache-read $0.50. **Price all four classes exactly** — the accumulator already holds them (free accuracy); simplifying would systematically overstate the heavily-cached stages and break reconciliation for a non-real reason.
- **Apify:** `COST_PER_POST_USD = 0.004` moves here from `scrape_probe.py:119` as the **fallback/estimation** figure; live runs use actual `usageTotalUsd`.
- **De-triplication:** the three estimation scripts that currently hardcode the rates (`estimate_stage3_5_cost.py`, `score_roster_sample.py`, `rescore_sample.py`) import from `pricing.py`. No redeclaration.
- **Interface shape:** pure functions, `token-snapshot-delta → USD` and the price constants — no I/O, no sheet reads.

### Surface — six new Run_Log columns

New columns on the Run_Log row (`src/run_log.py:84` `append()`), written by the daily generate cycle. **Order and header labels revised 2026-08-22** — biller-first reading, Apify leading, `cost_total` last:

| position | key (`RUN_LOG_COST_COLUMNS`) | sheet header label | value | cell display |
|---|---|---|---|---|
| 1 | `cost_apify` | Apify · Scrape $ | actual `usageTotalUsd` summed over the cycle's runs | `$0.05` |
| 2 | `cost_scoring` | Anthropic · Scoring $ | Stage-4 scoring spend | `$0.42` |
| 3 | `cost_generation` | Anthropic · Generation $ | generation + repair (same call site) | `$1.80` |
| 4 | `cost_verifier` | Anthropic · Verifier $ | verifier spend | `$0.31` |
| 5 | `cost_per_post` | Cost / post $ | trailing-window rate — see the metric decision below | `$0.29` |
| 6 | `cost_total` | Cost total $ | sum of the four stage costs (Apify + scoring + generation + verifier) | `$2.58` |

- `RUN_LOG_WIDTH` 26 → **32** (`src/run_log.py:23`, derived from `len(RUN_LOG_COST_COLUMNS)` — already live); the six cells are written in `append()`; header verified via `sheets` parity and the header-parity tests in `tests_logic.py`.
- Chosen over a prose notes-cell (not chartable/joinable) and a dedicated cost tab (a 2nd write + a cross-tab join). Per-stage granularity gives "which vendor/stage spiked" for free.
- **Biller in the header** so a spend spike is attributable to a vendor at a glance: the three Anthropic stages carry an `Anthropic ·` prefix, the scrape carries `Apify ·`. `cost_per_post` and `cost_total` are cross-vendor rollups and carry no biller prefix.
- **`$` is a sheet currency number-format, applied to the six cost cells — NOT a literal `$` written into the stored value.** The stored cell stays a bare float (`2.58`); the sheet *displays* `$2.58`. This is load-bearing: `cost_per_post_rate` reads and `float()`-parses the `cost_total` column (`_COST_TOTAL_IDX`), and a `"$"` prefix in the stored string would raise on parse and silently break the trailing-window join. Apply the format at the grid level (the manual sheet step), leave `append()` writing bare `round(x, 6)` strings.

### Headline metric — `cost_per_post`

**A trailing-7-ET-day ratio, computed at daily-cycle write, posted-only denominator.**

```
cost_per_post[day D] = ( Σ cost_total over Run_Log rows in the trailing 7 ET days incl. D )
                       ÷ ( count of queue rows whose Posted_At falls in that same 7-ET-day span )
```

- **It is a JOIN, not an in-row division.** Grounding fact (ticket #274): the daily Run_Log row's `posted` cell is **blank** — `counts['posted']` is never set in `main.py`, and the poster runs in separate wakes that write no Run_Log row (posts live only in the queue `Posted_At`). So the numerator is Run_Log cost columns and the denominator is the queue via `ledger.counts_as_posted` day-bucketing (the census logic).
- **Trailing-window, not same-day:** same-day divides today's spend (comments post later) by today's posts (paid earlier) — misleading during the backlog drains this pipeline regularly has. Attribute-at-generation (true unit cost) was **rejected**: needs a new per-queue-row cost field + a sunk-cost rule — more build than a monitoring metric warrants.
- **Denominator = posted only** (metric is cost-per-*posted*-comment). Drops/expiries are real sunk cost but belong to a separate future metric.
- **Window includes today** (7-day smoother; partial-today artifact self-corrects next day; numerator and denominator use the same day span).
- **Cold start:** cost columns exist forward-only (no backfill), so for the first 7 days compute over available days-with-cost-data (a 1-day window on day 1, converging to 7), marked partial in the notes string.
- **Computed at daily-cycle write** — both inputs are already read by the cycle (trailing `cost_total` from prior Run_Log rows, like `run_log.recent_scraped_counts`; trailing posts from the queue). One division, no new workflow.

### Domain model

At implement time, add to `CONTEXT.md`: `cost_per_post` (the trailing-window rate) and "cost capture" / "pricing home", each with the `<!-- binds: verb:target -->` line `check_domain_glossary` resolves. These **can't** be added before the code exists (the binding must import/call a real symbol), so they land in `/implement`, not earlier.

## Testing Decisions

**A good test here asserts external behavior — a USD number out for known tokens/runs in, a rate out for known cost rows and post dates in — never the shape of the accumulator or the column order for its own sake.** The two new seams are pure functions, which is exactly where the discriminating tests go; the Sheets I/O is covered by parity, not by mocking the network.

- **`src/pricing.py` (new) — the primary tested seam.**
  - Cost-of-tokens: given a token snapshot delta with all four classes populated, assert the returned USD equals the hand-computed `Σ class × rate`. Include a case that would pass under a "lump all input together" simplification but fail under exact per-class pricing, so the four-rate decision is discriminated (not merely asserted in prose — per `CLAUDE.md`, a boundary in prose isn't tested until a test discriminates it).
  - **Single-declaration guard:** mirror the existing `COST_PER_POST_USD` test (`tests_logic.py:11554`, P89) — assert each rate is declared in `pricing.py` **only**, that the three estimation scripts import rather than redeclare, and that all readers resolve to the *same* object.
- **`cost_per_post` join function — the second tested seam.** Pure `(cost_rows, post_dates, day) → rate`. Cases: full 7-day window; cold-start partial windows (1-day on day 1, converging); a backlog-drain shape where same-day would mislead but the trailing window doesn't; zero-posts denominator (define and assert the guard, e.g. blank/NA rather than a divide error); ET day-bucketing boundary (a `Posted_At` either side of the ET midnight lands in the right day).
- **Run_Log surface — parity, not mocks.** Extend the existing header-parity tests in `tests_logic.py` for the 26→32 width and the six new column names/positions. Prior art: the current `RUN_LOG_WIDTH` / header-parity checks.
- **Mutation-verify every new check** (per `CLAUDE.md`): break each deliberately, confirm a *named* test fails, verify by diffing — a rename-based mutation reports a false SURVIVED. Raise the `run_suites.py` floors when adding tests.

## Out of Scope

- **Spend control** / cost breaker / gate. `src/spend_gate.py` exists; building a cap is a separate effort.
- **Unipile posting, Google Sheets API, Cloudflare Worker cost** — known-flat / ~$0, don't vary with activity.
- **Finance-grade reconciliation** to the cent against the Console; **org-account setup** for the programmatic Cost API (declined).
- **Backfilling historical cost** — cost columns are forward-only.
- **Individual → Admin/Cost API path** — out (token proxy stands in).

## Further Notes

- **Deferred wrinkle (not a gap):** inbound reply generation (`src/inbound_generation.py`) is a separate workflow (`generate_replies`), so it has **no column** in the daily-cycle row. A `cost_inbound` column (or inbound cost row) is the "room to grow" path if inbound is later folded in.
- **Confirmed pricing reference:** ticket #271 research — `docs/research/pricing_confirmation_2026-08-20.md` on branch `research/confirm-pricing`. Bonus, out of scope, for a later cost-*reduction* effort: a 1-hour cache tier ($10/M write) and a batch tier (50% off, stacks with caching) both exist.
- **Estimated build:** ~half a day (per the effort memo).
- **Seam count:** two new pure seams (`pricing.py`, the `cost_per_post` join); all capture points reuse existing accumulators/fields. This is the intended minimum.

## Revision — column UX (2026-08-22)

Small follow-up to the shipped columns. Three user-facing wants (reorder, `$`, biller labels) plus one clarification. Keep it minimal — no new seams, no new logic.

- **`cost_per_post` already includes Apify — no change.** It divides trailing-7-day Σ `cost_total` by posted comments, and `cost_total = apify + scoring + generation + verifier` (`run_log.append`). Apify is already in the rate. This spec now just says so.
- **Reorder** `RUN_LOG_COST_COLUMNS` (`src/core.py:211`) to `("cost_apify", "cost_scoring", "cost_generation", "cost_verifier", "cost_per_post", "cost_total")`. `RUN_LOG_WIDTH`, `_COST_TOTAL_IDX`, and the `costs`-dict write in `append()` are all derived from this tuple, so they follow automatically — the only hand-edit is the tuple.
- **One non-derived spot to fix:** `_COST_ROWS_RANGE = "A2:AE"` (`src/run_log.py`) is a hardcoded range. With `cost_total` now last (col AF), widen it to `"A2:AF"` or the join stops reading `cost_total`. This is the single easy-to-miss edit.
- **`$` = sheet currency number-format on the six cost cells, not a stored literal** (see the *Surface* note above for why: the float parse in `cost_per_post_rate` would break on a `"$"` string). `append()` keeps writing bare floats.
- **Tests:** update the header-parity test to the new column order/labels; the width test is unchanged (still 32). Mutation-verify per `CLAUDE.md`.
- **Manual sheet step** (live grid, done by hand as with the original #278 grid widen): physically reorder columns AA–AF to match the new tuple, set the six header labels (`Apify · Scrape $`, `Anthropic · Scoring $`, `Anthropic · Generation $`, `Anthropic · Verifier $`, `Cost / post $`, `Cost total $`), and apply currency format to the six cost columns. Existing rows' values move with their columns.
