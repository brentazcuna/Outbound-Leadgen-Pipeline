# Patch 56 measured — geography widening, live rescore

**Measured 2026-08-12 17:17–17:24 ET (21:17–21:24 UTC)**, run
[`31641930922`](https://github.com/brentazcuna/huddleup-pipeline/actions/runs/31641930922),
`rescore-sample.yml` at `rows=60 confirm=yes`. **$0.84**, one billed Anthropic
pass, 5 batches of 12. Nothing was written to any sheet — `rescore_sample.py`
is read-only by construction.

Run against `master` **after** P56/57 merged (#128), so the "new" arm is
`v7_patched57` and the baseline is production's stored scores from the
`patched55`-era. Dataset `ZCnLAn19TGz0qr1Gc`, 383 items, 382 with a baseline
row, scrape time 2026-08-03.

**The GitHub artifact expires. The numbers below are the record.**

---

## Headline

**P56 applies its rule with zero errors on this sample, and is worth roughly
+11 eligible rows per corpus refresh (~+3% of 383).**

| | |
|---|---|
| Rows geography-skipped under the old rubric | **20 of 60** |
| Freed by P56 | **7** |
| Freed rows that were **out of scope** (a false positive) | **0** |
| In-scope rows **still** geo-skipped (a false negative) | **0** |
| Freed rows that became eligible (`Engage`/`Usually Engage`) | **2** |

### The 7 freed rows

| Loc | Author | Employer | ACTION |
|---|---|---|---|
| AU | Melinda Mavros | Department of Education, Western Australia | Skip → Monitor |
| AU | Josh Bourke | Dandenong West Primary School | **Skip → Usually Engage** |
| CA | Olana Thomson | FFCA North Middle School | Skip → Monitor |
| GB | Stephanie Clifton | Laurus Trust | **Skip → Usually Engage** |
| GB | Claire Green | Association of School and College Leaders | Skip → Monitor |
| GB | Annabel Louise Walker | UK-based SEND tutor | Skip → Monitor |
| GB | Chris Calder | UK schools/MAT AI strategy | Skip → Monitor |

All seven had geography as the **sole** baseline reason and now carry **no
auto-skip at all**.

Still skipped, correctly: **EG, GH, GR, IN, MY, NA, NZ, PH, QA, ZA**.

### The supply number, and what it assumes

2 of 20 sampled geo-skipped rows became eligible = **10% within the stratum**.
The `non_us` stratum is 20 sampled of **114** in the corpus, so ~**11 newly
eligible rows**. That is a within-stratum rate projected onto its own
population — the only projection in this document that is safe to quote, and
it is still an estimate from n=20.

---

## Method — read the rule layer, not the score layer

**The finding rests on `Auto_Skip_Reason`, not on `ACTION`.** Auto-skip is
deterministic rule application; ACTION is a model judgment with known
instability. Reading the rule layer is what made a control arm unnecessary for
this verdict.

**The ACTION layer alone is uninterpretable here, and the numbers say so:
19 of 60 rows changed ACTION = 31.7%, against a measured flip rate of 4 of 12
= ~33% on IDENTICAL input** (2026-08-11). The aggregate change is
indistinguishable from the model's own nondeterminism.

**Do not quote the naive per-stratum projection.** It totals **−118 rows**,
driven entirely by `random_remainder` projecting −2 from n=6 onto 328 rows
(−109 by itself) and `concurrent_roles` at −2 of 16. Both sit inside the
noise band above. There is no measured evidence that P56/57 reduced supply,
and this document does not claim any.

### A trap, recorded because it produced a false finding

**`Auto_Skip_Reason` is free text and may name SEVERAL rules in one string.**
It cannot be classified by substring.

The first pass of this analysis reported an eighth freed row and an
`AUTHOR_LOCATION` scope bug: an Egypt-based author at *"GEMS British
International School Madinaty"*, apparently freed because "British" appeared
in the employer name. **That was an artifact.** The baseline read *"Hiring
post — excluded from engagement (Patch 51); … **Also** non-US author"*, and
the new score listed only the primary reason. The row was a hiring-post skip
in both, never geography-freed. A Patch 58 was drafted against it and
abandoned at Step 1 of the patch workflow.

Anyone repeating this analysis must check whether the rule was the **sole**
reason before counting a row as freed.

---

## Patch 57 is UNMEASURED — and the sample cannot measure it

**Only 1 of 60 rows had ever tripped the private-school auto-skip.** The rule
is confirmed gone for it; that row still Skips for other reasons.

The `private_school_keyword` stratum is 8 rows sampled of 26, but it is
stratified on the **keyword**, not on the **skip firing** — and the skip was
firing far more rarely than the stratum size implies. At n=1 there is nothing
to measure.

Measuring P57 needs a sample drawn on rows whose baseline `Auto_Skip_Reason`
actually names the private-school rule. That is a different sweep, and billed.
**Not done. Do not infer from this document that P57 works or does not.**

---

## What this does NOT establish

- **No control arm was run.** The P56 verdict does not need one — it rests on
  the deterministic rule layer. Any claim about the *marginal* strata
  (`concurrent_roles`, `district_signal`, `random_remainder`) does need one,
  and none is made here.
- **The corpus is one dataset snapshot** scraped 2026-08-03, not a live daily
  cycle. The ~+3% should reappear per cycle if the non-US share holds, but
  that is an expectation, not a measurement.
- **P56/57 shipped without the class-3 rescore** the patch workflow calls for
  (#128, Brent's explicit instruction, for supply). This document is that
  rescore, run after the fact, and it covers P56 only.
