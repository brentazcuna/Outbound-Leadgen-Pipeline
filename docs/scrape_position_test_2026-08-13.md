# Scrape zero-rate: position test — the gradient is the QUERIES, not the order

**Measured 2026-08-13, 08:27–08:33 ET (12:27–12:33 UTC). Cost $0.55 Apify, $0
Anthropic** (`scrape-probe.yml` carries no `ANTHROPIC_API_KEY` by construction
and writes nothing to the sheet). Workflow run `31700113759`, arms N and R.

**Headline: zeros follow the QUERY. Position in the lane, position in the
batch, which batch, and time of day are all ruled out by direct experiment.**
Reversing the lane order inverts the by-position profile completely and leaves
the by-query profile unchanged.

**Do not re-order, re-batch, or pace the scrape stage to fix zeros.** That
lever was measured and it does nothing.

---

## 1. Why the test was needed

Both production cycles on 2026-08-13 showed first-call zero rates rising with
batch position — 20/60/90% at 00:48 ET, 40/50/90% at 07:03 ET. That looked like
depletion or rate-limiting.

**It could not be attributed, because position and query character are
perfectly collinear in the live lane order.** Positions 21–30 are exactly the
sparse LETRS/mandate strings. A gradient over position is also a gradient over
query quality, and production data cannot separate them.

Context: the actor's author reported (2026-08-13) that a LinkedIn change
"decreased daily capacity, which has resulted in hitting rate limits", and a
user thread claimed the failure rate scales with concurrency. Neither claim is
testable from production logs alone.

## 2. Design

Two arms, **one experiment**, back-to-back in a single invocation:

| Arm | Queries | Order |
|---|---|---|
| N (control) | lane A, all 31 | production order |
| R | lane A, all 31 | **reversed** |

Reversal inverts both which batch a query lands in and where it sits inside
that batch (`scrape_lane` batches at `SCRAPE_BATCH_SIZE`).

- **Paired, not compared to production.** The zero rate varies by *occasion*
  (`step1_serial_baseline_2026-08-12.md`), so an arm compared against a cycle
  hours earlier confounds order with occasion.
- **N ran first, deliberately.** Any depletion-within-invocation penalises R —
  the arm whose hypothesis is "position does not matter" — so the design is
  biased *against* its own expected answer.
- Predictions fixed in advance: zeros follow the query → R's per-batch profile
  is the MIRROR of N's; zeros follow position → R matches N batch-for-batch.

## 3. Result — by batch position

| Batch position | Arm N | Arm R |
|---|---|---|
| 1st | 30% | **100%** |
| 2nd | 80% | 70% |
| 3rd | **90%** | **30%** |
| 4th | 0% | 0% |

**Completely inverted.** First batch 30% → 100%; third batch 90% → 30%.
Arm R's first batch — the LETRS/mandate block, running first, on a fresh
invocation — returned **zero items across all ten queries** (dataset
`RGCGAmR5ovgTIq3Ag`, 0 rows).

## 4. Result — by query block

Same data, aggregated by *which strings* rather than where they ran, and
pooled with both production cycles for four differently-ordered occasions:

| Block | Queries | 00:48 ET | 07:03 ET | Arm N | Arm R | Pooled |
|---|---|---|---|---|---|---|
| **A** core literacy | 1–10 | 2/10 | 4/10 | 3/10 | 3/10 | **12/40 = 30.0%** |
| **B** mixed | 11–20 | 6/10 | 5/10 | 8/10 | 6/10 | **25/40 = 62.5%** |
| **C** LETRS/mandate | 21–30 | 9/10 | 9/10 | 9/10 | 10/10 | **37/40 = 92.5%** |

Block A holds at 30% whether it runs first (N, prod) or last (R). Block C
holds at 90–100% whether it runs third (N, prod) or first (R).

**The lane order happens to be sorted roughly by query productivity, which is
the entire reason the gradient looked like a position effect.**

Whole-lane first-call zeros were **20/31 in both arms**, and 18/31 in both
production cycles — the aggregate is stable while the *membership* shifts,
which is the signature of per-query draw loss on a fixed sparse block.

## 5. A correction to an earlier reading

An earlier note in this session said the zero rate had "roughly doubled on
comparable queries — 40–45% against the 30% baseline." **That was an artifact
of pooling blocks A and B.** Resolved by block, **block A is 30.0% across all
four occasions — exactly the serial-arm baseline** of
`step1_serial_baseline_2026-08-12.md`.

**There is no measurable degradation in the core literacy queries.** Whatever
the vendor changed is not visible in block A.

## 6. What this does NOT establish

- **All four occasions are the same day.** Block C's 92.5% is four orderings,
  not four days. It is not grounds to cut those strings.
- **The likely explanation for block C is mundane and is not a defect.** Those
  are niche program names (`#LETRS`, `LETRS Volume 2`, `personal reading plan`,
  `curriculum rollout`) against a **24-hour** window. The historical studies
  that found such strings alive used a **week** window. Zero-in-24h is probably
  the correct answer for a niche string on most days. This is a window/yield
  question, not a keyword-death question.
- **It does not test concurrency.** Our runs are already sequential (~21 s
  apart, each after the last finishes), so the user thread's concurrency
  hypothesis has no purchase here — we never fire in parallel.
- **It does not refute the vendor's rate-limit statement**, only shows that if
  a limit is being hit it does not express itself as a position or time effect
  in our lane.
- `elementary reading teacher` read zero in 3 of the 4 occasions — and it is
  the string §3a of the serial baseline resurrected after it scored **71** off
  a production cycle. **Zero is still not death.**

## 7. Run and dataset ids

Kept because nothing else in the repo records which dataset belongs to which
arm, and these can be re-read for $0.

| Arm | Batch | Queries | Run | Dataset | Rows |
|---|---|---|---|---|---|
| N | 1 | 1–10 | `TsbwSbJX2DmmAdABS` | `V6faCFNDGAkFQ8jXZ` | 24 |
| N | 2 | 11–20 | `MGrsqs3TcGYGMUTXj` | `3UKFbNb2JvgWHBuwB` | 9 |
| N | 3 | 21–30 | `5ErwLNis9hip1rYmV` | `ZEcU27HipgQGa90tV` | 3 |
| N | 4 | 31 | `YP36aWdgKwRbQKS2d` | `JHeUK4VO63999FRhK` | 2 |
| N | retry | — | `Vuzg5ry6yaMHZXhV4`, `FnZnBG5iHau2wdHUX` | `yRhtCt2loedXIcBY9`, `fLAk5PNWLu6BbcQUn` | |
| R | 1 | 31–22 | `QKvOGwqyTH2qt5S7l` | `RGCGAmR5ovgTIq3Ag` | **0** |
| R | 2 | 21–12 | `78KBrOKRzANFJMKed` | `QBJ6oHk1LljPTp06G` | 14 |
| R | 3 | 11–2 | `qd8DtM19QpeGrwVSy` | `JNqoXanTNhyTY3psX` | 20 |
| R | 4 | 1 | `91cY9Lqzu1XPxCbCH` | `TmCFzjHiPaSLpwVd5` | 3 |
| R | retry | — | `HzTvAkQDxb8C3XlJ6`, `CWyNmiHbPAgvyFhiB` | `CffrXo0fwhSLCCIHC`, `qUJivEcLUez1UZRiU` | |

**These arms are NOT added to `CACHED_ARMS`, deliberately.** That structure maps
one dataset per arm, which the P85 batching seam broke — an arm now spans four
first-call datasets plus retries. `recompute` therefore works only for arms
measured before batching (A, B, D, 2026-07-27). Recording that here so the next
session does not try.

## 8. Two findings that came out of running it

**APIFY IS NEAR ITS MONTHLY CAP.** The probe's own budget gate printed
`Apify monthly usage $29.70 of $35.00 cap` at 08:27 ET, *before* this run.
This run added ~$0.55. Production burns ~$0.60/day across two cycles, so the
remaining ~$4.20 is **roughly a week**. `budget_ok()` aborts every arm at the
cap and production's scrape would fail outright — **supply goes to zero, not
down**. The billing-cycle reset date is not recorded anywhere in this repo and
needs a human to check. **This is the most consequential number measured
today.**

**THE P89 SPEND GATE COULD NOT BE SATISFIED FROM THE WORKFLOW.**
`scrape_probe.py` has refused to run live without `SCRAPE_PROBE_CONFIRM=yes`
since P89, and `scrape-probe.yml` never put that variable in its env — so live
mode was unreachable from CI for as long as the gate has existed. Surfaced as a
`workflow_dispatch` input defaulting to `"no"`, so it stays a real gate rather
than being hardcoded open.

Also fixed while building the arms: `PROD_QUERIES` is `TIER1 + TIER2` = **10**
strings and stopped tracking lane A when P83/P84/P86 took it to **31**. Any arm
built on it silently measures the wrong population. The new arms read
`apify_client.LANES` directly.

## 9. What to do with this

1. **Do not re-order or re-batch the scrape stage.** Measured, no effect.
2. **Check the Apify billing-cycle reset date.** Above everything else here.
3. **Do not cut block C on this evidence** — same-day, and the 24h window is
   the more likely explanation. If those strings are to be judged, judge them
   on **yield across separate days**, which is the class of cut that survived
   re-measurement in the P81 post-mortem.
4. **The P86 three-cycle read is unaffected for block A/B** and should still
   run its cycles on **separate days** for independence.
