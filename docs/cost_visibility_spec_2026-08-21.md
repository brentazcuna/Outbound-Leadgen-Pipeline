# Cost visibility spec — per-cycle Apify + Anthropic spend

**Status:** decided, ready for `/to-spec` → `/to-tickets` → `/implement`.
**Source:** wayfinder map [#270](https://github.com/brentazcuna/huddleup-pipeline/issues/270) (tickets #271–#275), decided 2026-08-20/21 with Brent.
**Scope guard:** this is cost *visibility* (see the pipeline getting expensive / cost per posted comment), not cost *control*.

---

## 1. Goal

Surface, per daily generate cycle, the cost of every **Apify** scrape and every **Anthropic** call (scoring, generation+repair, verifier), plus a headline **cost-per-posted-comment**. Primary consumer: ops monitoring. Reconciliation against the Console Cost page ($94.80 MTD at spec time) stays a **manual eyeball** — an org account (which would unlock the programmatic Cost API) was declined; even with it, the Cost API can't attribute to a pipeline stage, isn't per-cycle, and can't see posted comments, so the in-code capture is required regardless.

## 2. Capture (the data already exists; today it's discarded)

- **Anthropic — one central client.** Every model call funnels through `_send()` at `src/claude_api.py:135`. `_note_usage()` (`:48-66`) already accumulates cache-read / cache-write / uncached-in / output tokens per cycle. Multiply by the rate table (§3) and attribute to the calling stage. Stages and their call sites: scoring `src/scoring.py:277`; generation+repair `src/generation.py:696` (same call site — repair only swaps the system prompt); verifier `src/verifier.py:160`. Repair is folded into `cost_generation`.
- **Apify — actual vendor cost.** `usageTotalUsd` is already captured per run into `ScrapeRun.usage_total_usd` (`src/apify_client.py:959`) and surfaced on `ScrapeResult.runs` — but has **no consumer**. Sum `run.usage_total_usd for run in result.runs` where the lane result is consumed (`src/main.py:84`). Confirmed all-in for the owning account (proxy + compute + transfer included), so it is genuine actual cost, not a floor.
- **Asymmetry to preserve:** Apify = actual USD; Anthropic = token × rate proxy. Only the Anthropic total is subject to Console drift.

## 3. Pricing home — `src/pricing.py` (new)

One code-owned module holds **all** prices — not Config-tab keys (prices are vendor facts, not runtime knobs; a stale Config cell would silently mis-cost fail-open, the exact failure `CLAUDE.md` warns against). A price change is a reviewed PR — correct friction for something that moves ~twice a year.

- **Anthropic `claude-opus-4-8`, per M tokens (confirmed 2026-08-20, ticket #271):** input $5.00, output $25.00, 5-min cache-write $6.25, cache-read $0.50. **Price all four classes exactly** — the accumulator already holds them (free accuracy), and simplifying would systematically overstate the heavily-cached verifier/scoring stages and break reconciliation for a non-real reason.
- **Apify:** `COST_PER_POST_USD = 0.004` moves here from `scrape_probe.py:119` as the **fallback/estimation** figure; live runs use actual `usageTotalUsd`.
- **Guard:** one single-declaration test (mirror the existing Apify one). **De-triplicate** the three estimation scripts (`estimate_stage3_5_cost.py`, `score_roster_sample.py`, `rescore_sample.py`) to import from `pricing.py` — no redeclaration; the test covers them.

## 4. Surface — six new Run_Log columns

New columns on the Run_Log row (`src/run_log.py:84` `append()`), written by the daily generate cycle:

| column | value |
|---|---|
| `cost_scoring` | Stage-4 scoring spend |
| `cost_generation` | generation + repair (same call site) |
| `cost_verifier` | verifier spend |
| `cost_apify` | actual `usageTotalUsd` summed over the cycle's runs |
| `cost_total` | sum of the above |
| `cost_per_post` | trailing-window rate — see §5 |

`RUN_LOG_WIDTH` 26 → **32** (`src/run_log.py:23`); add the six cells in `append()`; update the header via `sheets.ensure_columns` / `verify_header`; extend the header-parity tests in `tests_logic.py`. Chosen over a prose notes-cell (not chartable/joinable) and a dedicated tab (2nd write + cross-tab join); per-stage granularity gives "which vendor/stage spiked" for free.

## 5. Headline metric — `cost_per_post`

**A trailing-7-ET-day ratio, computed at daily-cycle write, posted-only denominator.**

```
cost_per_post[day D] = ( Σ cost_total over Run_Log rows in the trailing 7 ET days incl. D )
                       ÷ ( count of queue rows whose Posted_At falls in that same 7-ET-day span )
```

**Grounding fact (ticket #274):** the daily Run_Log row's `posted` cell is **blank** — `counts['posted']` is never set in `main.py`, and the poster runs in separate wakes that write no Run_Log row (posts live only in the queue `Posted_At`). So `cost_per_post` is a **join**, not an in-row division: spend from Run_Log cost columns, posts from the queue via `ledger.counts_as_posted` day-bucketing (the census logic).

- **Why trailing-window, not same-day:** same-day divides today's spend (comments post later) by today's posts (paid earlier) — misleading during the backlog drains this pipeline regularly has. Attribute-at-generation (true unit cost) was rejected: needs a new per-queue-row cost field + a sunk-cost rule, more build than a monitoring metric warrants.
- **Denominator = posted only** (the metric is cost-per-*posted*-comment). Drops/expiries are real sunk cost but belong to a separate future metric, not this column.
- **Window includes today** (7-day smoother; partial-today artifact self-corrects next day; numerator and denominator use the same day span).
- **Cold start:** cost columns exist forward-only (no backfill), so for the first 7 days compute over available days-with-cost-data (a 1-day window on day 1, converging to 7), marked partial in the notes string.
- **Computed at daily-cycle write** — both inputs are already read by the cycle (trailing `cost_total` from prior Run_Log rows, like `run_log.recent_scraped_counts`; trailing posts from the queue). One division, no new workflow.

## 6. Reconciliation

Manual: periodically compare summed `cost_total` (Anthropic portion) against the Console Cost page. No programmatic pull (org account declined). If a cheap in-sheet sanity note is wanted later, it's an additive follow-up, not part of this spec.

## 7. Domain model

At implement time, add to `CONTEXT.md`: `cost_per_post` (the trailing-window rate) and "cost capture" / "pricing home", each with the `<!-- binds: verb:target -->` line `check_domain_glossary` resolves. These can't be added before the code exists (the binding must import/call a real symbol), so they land in `/implement`, not earlier.

## 8. Explicitly out of scope

- Spend **control** / cost breaker / gate (`src/spend_gate.py` exists; building a cap is a separate effort).
- Unipile posting, Google Sheets API, Cloudflare Worker cost — known-flat / ~$0, don't vary with activity.
- Finance reconciliation to the cent against Console; org-account setup for the programmatic Cost API (declined).
- Backfilling historical cost.
- **Wrinkle, not out of scope but deferred:** inbound reply generation (`src/inbound_generation.py`) is a separate workflow (`generate_replies`), so it has no column in the daily-cycle row. A `cost_inbound` column (or inbound cost row) is the "room to grow" path if inbound is later folded in.

## 9. Confirmed pricing reference

Ticket #271 research: `docs/research/pricing_confirmation_2026-08-20.md` on branch `research/confirm-pricing`. Bonus (out of scope, for a later cost-*reduction* effort): 1-hour cache tier ($10/M write) and batch tier (50% off, stacks with caching) both exist.
