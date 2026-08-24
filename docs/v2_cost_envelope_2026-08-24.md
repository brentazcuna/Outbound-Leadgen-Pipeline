# V2 cost / B7 envelope at scale (research, ticket #303)

**Read-only investigation, 2026-08-24.** No billed runs, no actor runs, no
`gh workflow run`. Sources: `src/apify_client.py`, `src/pricing.py`,
`src/spend_gate.py`, `src/main.py`, `docs/scrape_stage_guide.md`,
`docs/apify_capability_map.md`, the live sheet Config tab, and the
`daily-cycle` workflow. Part of map #301; gates the trial-query-cap + batching
ticket.

Bottom line up front: **B7 is NOT the constraint — it self-adjusts and cannot
falsely trip on 86 queries. COST is the constraint.** The full 86-term set at
`maxPosts 20` costs up to **~$6.88/cycle (= /day) ≈ ~$206/month** at
saturation, against a **~$35/month Apify platform cap** with no in-code budget
gate in production. It must be capped (query count and/or `maxPosts`) before
the V2 lane is flipped on.

---

## 1. Current B7 cap and how it is enforced

**B7 is a volume-anomaly guard, derived from config, not a stored number.**

- `apify_client.theoretical_max_records()` = `Σ_lanes len(queries) × that
  lane's maxPosts`. Today, lane A only: **31 queries × 20 = 620**
  (`src/apify_client.py:724-737`). This 620 is the *theoretical max*, i.e. the
  "620" #298 referenced — **not** the trip threshold.
- `apify_client.b7_ceiling()` = `int(theoretical_max_records() × B7_HEADROOM)`,
  `B7_HEADROOM = 1.35`. Today: **`int(620 × 1.35) = 837`** — the actual trip
  threshold (`src/apify_client.py:721,740-743`).
- **Enforcement** (`src/main.py:199-211`): after scrape, `if len(records) >
  ceiling:` → `config.trip_breaker("B7", …)` + `run_log.alert(...)`. It
  **deliberately does not short-circuit**: scoring and queueing still run so the
  batch survives as triage evidence; the breaker latch (`breaker_tripped`
  Config cell) halts the *next* cycle's posting until a human clears it.
- The ceiling is **derived precisely so adding queries cannot arm B7**. A
  literal would "move the trap" (the module comment records that 620 was once
  written as `440` and drifted). `theoretical_max_records()` sums **per lane**
  and honours each lane's `maxPosts` override, matching `_run_scrape`'s
  precedence.

**B7 is not in the Config tab.** Confirmed by reading all 22 Config rows
2026-08-24 — there is no B7 key; it lives entirely in code.

## 2. Apify unit cost + spend headroom

**Actor:** `harvestapi~linkedin-post-search` (`src/apify_client.py:40`).
**Vendor pay-per-event schedule, confirmed 2026-08-12** (reconstructed exactly
from a production bill, `src/apify_client.py:891-916`,
`docs/scrape_stage_guide.md:134,143`):

| Event | Price |
|---|---|
| Returned post | **$0.002 post + $0.002 main-profile fetch = $0.004/post** (`pricing.COST_PER_POST_USD`) |
| Zero-result query | **$0.001/query — billed even inside a batched call** (`apify_client.py:426`) |
| Actor start | **$0.00005/run** |
| Zero-result single-query run | **$0.00105** (= $0.001 query + $0.00005 start; `apify_client.py:1028-1032, 992`) |

The `$0.004/post` figure includes profile enrichment; a cheaper flat-rate actor
would drop it and make F1 (20/80 pts) unscoreable — do not "save money" by
switching actors (`docs/scrape_stage_guide.md:143-146`).

**Spend headroom vs the monthly cap — STALE, needs a live re-read.**
- The ~$35/month cap and the ~$29.70 spend figure are **not stored in the repo
  or the Config tab** — they are Apify-platform account settings. Memory
  (`scrape-zeros-follow-the-query`, 2026-08-13) flagged **~$29.70 of $35.00**.
  That is >10 days old and unverifiable from the allowed read surface.
- **Before any go decision, re-read live Apify account spend + monthly cap on
  the Apify dashboard.** This ticket could not (read-only, no billed/dashboard
  calls in scope).
- Historical anchors for sanity: an execution plan cited a **$29.00** cap
  (`docs/execution_plan_2026-07-27.md:160`); lane A's daily cycle measured
  **$1.53–$1.54** in the old `month` window (`docs/apify_capability_map.md:36`)
  and far less at `24h`.

**Load-bearing consequence:** at the platform cap, **scraping returns ZERO for
every lane** (memory `scrape-zeros-follow-the-query`). There is **no in-code
Apify budget gate in production** — `src/spend_gate.py` gates only the seven
offline measurement harnesses; `src/main.py` scrapes ungated because gating the
daily cycle on a confirm var would halt the pipeline every morning
(`spend_gate.py:31-40`). So an over-budget V2 lane silently **starves lane A**
too.

## 3. Projected cost of the ~86-term V2 set

V2 lane wiring (`src/apify_client.py:580-616`): `V2_QUERIES` = 86 deduped
concept terms from Derek's ratified taxonomy; overrides
`{"authorsIndustryId": ["67"], "postedLimit": "48h"}`. **It does NOT override
`maxPosts`, so V2 runs at `BASE_INPUT["maxPosts"] = 20`.** Note the 48h window
(vs lane A's 24h) roughly doubles per-query volume, pushing more of the 86
broad terms to saturate the cap.

**Cadence:** the scrape runs in the daily cycle, `cron: "0 10 * * *"` —
**once per ET day** (`.github/workflows/daily_cycle.yml:7`). The ~32 poster
wakes/day do not scrape. So **per-cycle ≈ per-day** for scrape cost.

Per cycle (= per day), V2 alone at `maxPosts 20`:

| Scenario | Records | Apify cost/cycle | /month (×30) |
|---|---|---|---|
| **Saturation ceiling** (all 86 × 20) | 1,720 | **$6.88** | **~$206** |
| Midpoint (~10 posts/term avg) | ~860 | ~$3.44 | ~$103 |
| All-zero floor | 0 | ~$0.086 + starts | ~$2.8 |

Derek's terms skew toward the **high** end: many are very broad
(`leadership`, `culture`, `standards`, `evidence`, `collaboration`,
`innovation`, `professional development`) and will saturate 20 easily — these
are Derek's verbatim concepts, explicitly **not** curated queries
(`apify_client.py:520-527`). Lane A adds ~$0.18–0.20/cycle on top (45 posts ×
$0.004 on a measured cycle).

**Any plausible V2 figure ($100–$206/month) blows the ~$35/month cap by
3–6×.** The per-keyword rule of thumb is **$0.08/cycle = $2.40/month per query
at saturation** (`docs/scrape_stage_guide.md:247`); 86 × $2.40 = $206/month
confirms the ceiling.

**Pre-screened-N / trial-query-cap numbers** (full-saturation worst case,
`maxPosts 20`, run every day):

| N terms | $/cycle (=/day) | $/month | Fits $35 cap w/ lane A (~$6/mo)? |
|---|---|---|---|
| 86 | $6.88 | $206 | no (6×) |
| 20 | $1.60 | $48 | no |
| 15 | $1.20 | $36 | borderline over |
| **12** | **$0.96** | **$29** | **yes (~$35 total)** |
| 10 | $0.80 | $24 | yes (~$30 total) |

So on a *fresh* month (full $35, lane A ~$6): a daily V2 trial fits at roughly
**≤10–12 concurrent terms at `maxPosts 20`**. On the memory's ~$5 residual
headroom it fits **~2 terms** — i.e. effectively nothing until the month rolls
or the cap is raised.

**Second lever — lower `maxPosts` for the V2 lane** (keeps all 86 terms):

| 86 terms at maxPosts | $/cycle | $/month |
|---|---|---|
| 20 | $6.88 | $206 |
| 3 | $1.03 | $31 |
| 2 | $0.69 | $21 |

`maxPosts 2` on the full set fits ~$35 with lane A. Trade-off: fewer posts/term
means the broad terms are heavily censored, weakening the yield signal the
trial is meant to produce. A **shorter trial window** (run V2 for a few days,
not a full month) is a third lever that multiplies the affordable N/`maxPosts`.

**Do not forget the Anthropic scoring cost.** Every scraped record is scored
(Stage 2). 1,720 extra posts/cycle is a large Anthropic token increase on top
of the Apify spend — the cost envelope is not Apify-only. Quantify against
`docs/architecture_review_measurements.md` before a go decision.

## 4. B7 interaction — does 86 queries breach 620?

**No false trip.** With V2 active, `theoretical_max_records()` recomputes
automatically to **`(31 + 86) × 20 = 2,340`** and `b7_ceiling()` to
**`int(2,340 × 1.35) = 3,159`** (`apify_client.py:636` states this exact
expectation). Because the ceiling is *derived*, the 86 new queries **raise the
ceiling in lockstep** — B7 stays "structurally untrippable by any legitimate
config change" and only fires on genuine actor over-delivery
(`apify_client.py:710-714`).

- The 620 is a *theoretical-max* number, not a cap that 86 queries "breach."
  The trip threshold today is 837; with V2 it becomes 3,159.
- **Nothing needs to be raised by hand.** There is no manual B7 value to edit —
  editing a literal is exactly the anti-pattern the derivation exists to
  prevent. Adding `V2_LANE` to `LANES` is sufficient; B7 tracks it.
- The one B7 caveat is unrelated to volume: a new lane with an **empty**
  `searchQueries` contributes 0 to the bound and would trip B7 on its first
  record (`docs/scrape_stage_guide.md:248-250`). V2 ships 86 real queries, so
  this does not apply.

**Is the volume "safe" on the testing account?** Two different senses:
- **Posting safety: yes, independent of scrape volume.** Downstream,
  `daily_post_cap = 25` (Config, read 2026-08-24) bounds posts/day regardless
  of how many records are scraped. Scraping 1,720 posts does not post 1,720 —
  it feeds scoring. And `unipile_account_id` is still **Brent's testing
  account** (`rQIliTedRbOpg93c7373TA`, Config), so nothing lands on Derek.
- **Budget safety: no.** The only real risk is **cost** — Apify $ (§2/§3) and
  Anthropic scoring $ — with no production budget gate to stop it. That is the
  decision this envelope hands to the trial-query-cap ticket.

---

## Recommendation for the trial-query-cap ticket

1. **Re-read live Apify spend + monthly cap first** (dashboard) — every $
   headroom number here is stale.
2. On a fresh month, a daily full-`maxPosts` V2 trial fits at **~10–12 terms**;
   the full 86 fits only at **`maxPosts` 2–3** or in a **short (few-day) burst**.
3. **B7 needs no change** — do not touch the ceiling; it self-adjusts. The
   guard to add is a **spend/query-count cap on the V2 lane**, which the repo
   does not currently have in production.
4. Budget the Anthropic scoring cost alongside the Apify cost — it scales with
   the same 86 × 20 record volume.
