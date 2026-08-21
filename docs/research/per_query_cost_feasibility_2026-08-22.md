# Per-query Apify cost — accurate capture vs uniform-allocation proxy

Research ticket **#287** (part of map #284, the Derek Strategy tab). Question:
can accurate **per-query** Apify scrape cost be recovered **without adding new
capture**, or must the per-query cut/keep/add lever (decision (iv)) fall back to
a uniform-allocation proxy (`cycle Apify $ / #queries`)?

Read-only investigation against the live code (`origin/master`) and Apify's own
API reference. No billed calls, no pipeline run.

## Recommendation: **(b) — accurate per-query cost is available and effectively free**

But *not* by the route the ticket's sub-question assumes, and *not* by uniform
allocation. The path is:

> **Per-query cost = `$0.004 × posts_returned_by_that_query` (+ `$0.001` for a
> query that returned zero).** `posts_returned_by_that_query` is already
> recorded — `Query` is Scored Posts column AA (P80) — so per-query cost is a
> **derivation from data the pipeline already captures**, not a new measurement.

No new field on the scored/queue row is required. Uniform allocation is
**rejected** as actively misleading (see §4). Wiring cost: a formula in the
trailing-7-ET-day join that already computes `Cost / post $` — of order an hour,
zero new capture.

## 1. The decisive fact: production runs queries in BATCHES, so run cost is per-batch, not per-query

The pivotal sub-question was whether a cycle's queries are issued as **separate**
Apify actor calls (each with its own attributable `usageTotalUsd`) or **one
batched** call (not attributable).

**Answer: batched — up to 10 queries per actor call.**

- `SCRAPE_BATCH_SIZE = 10` (`src/apify_client.py:794`). `scrape_lane()`
  partitions the lane with `_batched()` and issues **one `_run_scrape(batch)`
  per chunk** (`src/apify_client.py:955-968`). Each `_run_scrape` sets
  `payload["searchQueries"] = batch` and POSTs **one** actor run
  (`:612-627`).
- The live lane is **31 queries** (`LANES`, `:516-520`; count asserted at
  `:534`), so a cycle fires **4 first-pass runs** (10+10+10+1) plus one retry
  run per non-empty `missing` batch. Each run's `usageTotalUsd` therefore covers
  **up to 10 queries pooled**.
- `main.py` sums exactly these per-run figures into the single aggregate
  Run_Log value: `apify_cost_total += apify_client.total_usage_usd(result.runs)`
  (`src/main.py:117`), and `total_usage_usd` is `sum(r.usage_total_usd ...)`
  over every `ScrapeRun` (`src/apify_client.py:872-880`).

So `usageTotalUsd` is a **real, all-in, per-run** number — confirmed by the
sibling pricing-confirmation research (ticket #271,
`docs/research/pricing_confirmation_2026-08-20.md`, §2: "safe to treat as the
complete per-run cost … not a floor", citing
<https://docs.apify.com/api/v2/actor-run-get>). But "per run" = "per batch of ≤10
queries", **not per query.** Reading run metadata alone cannot attribute cost to
a single query. That is the fact that kills the naive run-metadata route.

## 2. Why per-query cost is nonetheless recoverable for free — Apify bills pay-per-event

Apify prices this actor on a **pay-per-event** schedule, confirmed against the
vendor 2026-08-12 and declared once in `src/pricing.py:41-46`:

- returned post = post event `$0.002` + main-profile event `$0.002` = **`$0.004`
  per returned post** (`COST_PER_POST_USD = 0.004`);
- a query that returns **zero** rows is billed **`$0.001`** (the `ScrapeRun`
  docstring records the exact figure `$0.00105`, `src/apify_client.py:816-821`);
- actor start ≈ `$0.00005` (`SCRAPE_BATCH_SIZE` comment, `:743`).

Because billing is per-event and **each returned post carries its own
`query.search`** (that is precisely what populates column AA — verified
reconciling exactly against Run_Log on cycle 31607801791,
`src/apify_client.py:414-419`), every `$0.004` post-charge is attributable to
the query that produced it. Per-query cost is thus a **deterministic function of
per-query yield**, which is already stored:

```
cost(query q) = 0.004 * (posts q returned)          # attributed queries
cost(query q) = 0.001                               # zero-return queries
```

The only genuinely un-attributable sliver is the actor-start charge
(`$0.00005 × #batches` ≈ `$0.0002/cycle`), which is below the measurement noise
and can be dropped or spread uniformly without consequence.

This was in fact how the 2026-08-12 batching decision was justified — solving
`cost = 0.004·posts + 0.001·zeros + 0.00005` against the bill recovered the exact
per-query 8/1/7 split (`SCRAPE_BATCH_SIZE` comment, `:719-748`). The point for
#287: that inversion is only necessary from a *bill*; **from column AA the yield
is already in hand**, so the same per-query cost falls out with no reconstruction.

## 3. Reconciliation is available as a free check (belt and suspenders)

The captured per-**batch** `usageTotalUsd` (already on `ScrapeResult.runs`, just
not persisted per-query) is not useless: it reconciles the derivation. For any
batch,

```
usageTotalUsd(batch) ≈ 0.004·(posts in batch) + 0.001·(zeros in batch) + 0.00005
```

so the yield-derived per-query costs must sum to the batch's actual vendor
charge. If they ever diverge, the pay-per-event schedule has changed and the
derivation should be re-confirmed. This gives an accurate per-query number **and**
a self-check, both from data already captured.

## 4. Why uniform allocation (option (a)) is rejected, not merely dispreferred

Uniform allocation assigns `cycle Apify $ / #queries` to every query. Per-query
cost actually spans roughly **80×**: a zero-return query costs `$0.001`; a query
saturating `maxPosts=20` costs `$0.08`. And that variation is **perfectly
correlated with yield**, which is the exact axis decision (iv) turns on.

The keep/cut lever's whole job is to find the query that **costs a lot and
converts little** — e.g. `career pathways students`: 50 posts/cycle ≈ `$0.20`,
~0-4 eligible, the "expensive failure" the candidate read exists to catch
(`src/apify_client.py:426-428`, `:465-467`). Uniform allocation would price that
query identically to a `$0.001` dead string, **erasing the one signal the
decision needs.** On the live 31-query lane, uniform assigns each query
~`cycle$/31`; the true figure for a saturating query is ~23× higher and for a
dead one ~3× lower. Uniform is not a conservative approximation here — it
inverts the ranking that matters. Since the accurate figure is free (§2),
there is no cost argument for accepting the misleading one.

## 5. What accurate capture would cost to *add* (for completeness)

Nothing, in the "new capture" sense the ticket asks about:

- **Per-query yield**: already captured (column AA).
- **Rate**: already declared once (`src/pricing.py`, `COST_PER_POST_USD`), and
  the zero-return rate is a one-line constant.
- **Wiring**: add `cost_q = 0.004 * posts_q (+ 0.001 if posts_q == 0)` to the
  same trailing-7-ET-day join that already produces `Cost / post $`
  (`src/main.py:389+`, `src/pricing.py`, ledger day-bucketing). No new sheet
  column on the scored/queue row; the Strategy-tab per-query region reads yield
  and applies the formula.
- **Optional hardening**: persist each batch's `usageTotalUsd` (already on
  `ScrapeResult.runs`) to Run_Log as a reconciliation total (§3). Nice-to-have,
  not required for the lever.

If a *literal* per-query dollar field were ever wanted on the row, it would still
be a derived write, not a new external measurement — but it is unnecessary:
storing yield and pricing at read time keeps a single source of truth (the rate
lives once in `src/pricing.py`) instead of freezing a dollar figure that goes
stale if the schedule moves.

## Bottom line

- Queries are **batched (≤10/actor call)** → `usageTotalUsd` is per-batch, so
  run metadata alone gives **no** per-query cost.
- But Apify bills **pay-per-event** at a confirmed flat schedule, and per-query
  **yield is already recorded** (column AA) → per-query cost is an **exact
  derivation** (`$0.004 × posts + $0.001 for zeros`) with **no new capture**.
- **Uniform allocation is misleading** (≈80× intra-cycle variation, correlated
  with yield) and is dominated by the free derived figure.
- **Recommendation (b):** launch decision (iv) on per-query yield **and** the
  yield-derived per-query cost, labelling the actor-start sliver (~`$0.0002/cycle`)
  as the only un-attributed remainder.

### Sources

- `src/apify_client.py` (`origin/master`): `SCRAPE_BATCH_SIZE` (:794), lane
  batching (:955-991), `LANES`/31-query count (:516-534), `ScrapeRun` /
  `usage_total_usd` (:808-824), `total_usage_usd` (:872-880), column-AA
  attribution (:414-419), pay-per-event figures (:719-748, :816-821).
- `src/main.py` (`origin/master`): per-run cost summing (:66-117), trailing-7-day
  cost_per_post join (:389+).
- `src/pricing.py` (`origin/master`): `COST_PER_POST_USD = 0.004` and the
  pay-per-event note (:41-46).
- `docs/research/pricing_confirmation_2026-08-20.md` (branch
  `research/confirm-pricing`, #271): `usageTotalUsd` is the all-in per-run
  total, citing <https://docs.apify.com/api/v2/actor-run-get> and
  <https://docs.apify.com/api/v2/act-runs-get>.
- Issue #284 (map) and #287 (this ticket).
