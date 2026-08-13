# Handoff — candidate 3: `_verify_scores`. **BUILT 2026-08-13 as P93.**

**BUILT. Read this header before acting on anything below it.** Both halves
shipped on branch `candidate-3-verify-scores`; suites **1450 / 78 / 25**.
Everything below is the brief as written the day before, preserved because its
measurements were right and its instructions were followed — with **two
corrections**, both marked inline:

- **The ordering claim was wrong.** "Nothing mechanically checks that
  ordering. A reordering would pass the entire suite" — it does not. The
  guard already existed and kills the reorder mutation on pristine
  `origin/master`. No test was added. See Half 2.
- **The real gap was one this brief did not predict**, and reading would not
  have found it: raising `F4_REASON_CAP` survived the whole suite. Mutation
  found it; the constant is now pinned to its value. See Half 1.

The truncation fix chosen was the third option, not either of the two the
brief listed: reserve the trail whole and cut only the overflow from the
prose (`scoring._fit_with_audit`), so an under-cap row is byte-identical and
no arbitrary budget gets picked. Decided with Brent.

Original text follows, unedited except for those two marks.

---

**Written 2026-08-13, end of the P90/P91/P92 session. Brent's instruction: do
this in a NEW session.** Master is `560b87f`, suites **1446 / 78 / 25**, all
green. Nothing is in flight; there is no branch to resume.

This file exists so the next session does not re-derive what was already
measured, and does not repeat a claim that turned out to be wrong.

---

## What candidate 3 is

From the first architecture review (scrape → scoring), recorded in
`docs/handoff_scrape_seam_refactor_2026-08-12.md`:

> **`_verify_scores`: five correction rules behind a `-> None`.** Docstring says
> three, `core.py` says four. Order load-bearing but invisible in the outcome.
> Audit trail appended into a model-authored field that gets truncated at 2000
> chars — the correction is at the end, so it is what gets cut. *Strong.*

**Two halves, and they are not equally settled. Read both before deciding
scope.**

---

## Half 1 — the truncation defect. MEASURED, DEMONSTRATED, UNFIXED.

`_verify_scores` **appends** its override audit trail to the end of
`obj["F1_Reason"]`. `assemble_row` **truncates** that same field at
`F4_REASON_CAP` (2000). So a model that writes a long `F1_Reason` produces a
row whose `ACTION` was silently corrected **with no record that it was**.

**This is no longer a prediction.** P92 (PR #132, master `560b87f`) composed the
write path and demonstrated it. Neither half is wrong alone, which is why
nothing saw it for as long as it existed.

**THERE IS A PINNED TEST AND IT WILL FAIL WHEN YOU FIX THIS. THAT IS BY
DESIGN.** In `tests_logic.py`, search for:

    composed write path [KNOWN DEFECT, pinned]

It asserts today's behaviour — ACTION corrected, audit trail gone, field
exactly at the cap. **Rewrite it to assert the fix; do not delete it.** Its own
comment says so. Same ratchet as P88's inverted glossary binding, which fired
exactly as intended when `ScrapeResult` landed.

**Two candidate fixes, neither chosen.** This is a real decision, not a
mechanical one:
- **Prepend** the audit trail instead of appending. Cheapest, and it inverts
  which half gets cut — the model's prose becomes the sacrifice. Ask whether
  that is acceptable before assuming it is.
- **Cap the model's prose**, then append, so the trail is always inside the
  budget. More code, preserves both, needs a number nobody has picked.

**Do not widen `F4_REASON_CAP` as the fix without checking the cell limit it
exists for.** The cap is a write-boundary constant shared with `F4_Reason`;
raising it changes two columns.

> **THIS WARNING WAS RIGHT AND NOTHING ENFORCED IT, P93.** Raising the cap
> 2000 → 50000 **survived the entire suite** — every assertion about it was
> written `<= _sc.F4_REASON_CAP` and moved with the constant, so the wrong fix
> for this very defect would have shipped green. Found by mutation, not by
> reading; the brief above named the hazard and still could not see that
> nothing caught it. `tests_logic.py` now pins the value, and it is three
> columns, not two: `F1_Reason`, `F2_Reason` and `F4_Reason` all share it.

---

## Half 2 — the count. MEASURED THIS SESSION, AND THE REVIEW WAS RIGHT.

Counted directly off `src/scoring.py` on 2026-08-13. **Three surfaces state how
many correction rules there are, and all three disagree:**

| Surface | Says | Omits |
|---|---|---|
| `_verify_scores`' own docstring | **three** — Patch 41, invalid-Skip, Patch 30 | band-mismatch, Patch 46 |
| `src/core.py:196-197` | **four** — Patch 41, invalid-Skip, band-mismatch, Patch 30 | Patch 46 |
| **the code** | **five** | — |

The five, in execution order: **(1)** Patch 41 arithmetic, **(2)** invalid-Skip,
**(3)** band-mismatch, **(4)** Patch 46 content-maximal promotion, **(5)** Patch
30 ICP downgrade.

**`Patch 46 content-maximal promotion` is the rule both prose surfaces forgot.**
That is the finding, and it is a claims-surface defect of exactly the kind P88
was built for: two statements of one fact, neither derived, both stale in
different directions.

**ORDER IS LOAD-BEARING and the code already says so** — rule 4's comment
explains it must run ABOVE rule 5, because a content-maximal 62 with
`ICP_Unverified=Yes` must be promoted before the ICP downgrade looks at it.
~~Nothing mechanically checks that ordering. **A reordering would pass the entire
suite**, which is worth a test whatever else you do here.~~

> **CORRECTED 2026-08-13, P93. That was wrong.** `tests_logic.py`'s check
> `P46 then P30: promoted row with ICP_Unverified lands on Usually Engage`
> already discriminates the ordering, and its own comment says so. Verified by
> moving the Patch 30 block above the Patch 46 block on **pristine
> `origin/master`** — the reorder fails that named check and nothing else.
> No test was added. The claim was written from reading the code, and the
> code was not the thing to read.

---

## The trap this session kept hitting. Do not lose an hour to it.

**A mutation that CRASHES the suite is not a killed mutation.** It happened
twice in one session, both times reading as success to anything checking exit
codes:
- a stand-in returning `None` made the code under test die on attribute access;
- making `write_rows` skip its append tripped `write_rows`' own row-count
  verify, which propagated out of `run()`.

**Check for a named `FAIL` line, never just a non-zero exit.** Where a raise is
the realistic failure mode, drive the call through a helper that turns it into
a named check — `tests_logic.py`'s `_comp_run` is the worked example.

**And one mutation SURVIVED because it only hit one of two identical code
sites.** Defaulting `usage_total_usd` at the first-pass capture site passed
everything; the coverage only reached the retry site. If a rule appears twice,
mutate both.

---

## Constraints that apply here

- **`_verify_scores` is a mechanical check, so the `rubric-patcher` skill
  applies.** CLAUDE.md: *"Every rubric, prompt, or mechanical-check edit goes
  through the `rubric-patcher` skill. Not 'when it's a big change' — always."*
  Note the skill is recorded as stale about `calibrate_verifier.py`, which is
  retired.
- **`KNOWN_SURFACE_PROBLEMS` is a frozen equality baseline, not a TODO list.**
  Never add an entry to make a build green.
- **Mutation-verify every new check**, and verify by DIFFING the file back, not
  by trusting a counter.
- **`run_suites.py` floors: RECOUNT from `grep -c '^PASS'`. Never add deltas.**
  That rule has already cost this repo one wrong number.
- **The composed write-path test from P92 is your instrument.** It fakes only
  `complete_json` and `sheets` and runs everything between for real, so a fix to
  `_verify_scores` can be observed all the way to the row dict rather than
  asserted on the model object and hoped for.

---

## State you can rely on, as of 2026-08-13

- Master `560b87f`. Suites 1446 / 78 / 25.
- **P90** (`scrape_lane` is the one seam, returns a frozen `ScrapeResult`) and
  **P91** (`src/spend_gate.py`) are merged AND verified live on run
  `31668181031` — cycle `OK`, Run_Log Notes shape intact, exactly 6 Apify runs
  (4 first-pass batches + 2 retry) as predicted, one billed `$0.00105`.
- **P92** is merged, test-only, nothing to dispatch.
- **The P86 three-cycle keyword read is MID-FLIGHT.** The 08-13 cycle had 18 of
  31 queries empty on the first call and 12 still empty after retry, ten of them
  P86 candidates. **That is one cycle, not a verdict — no query-list edit on
  single observations.** Leave it alone unless you are deliberately doing that
  measurement.
- Still unbuilt after this: candidate 5 (scrape config, 356 comment lines around
  24 lines of query strings) and candidate 6 (`dedup`'s return contract —
  the review itself rated it speculative, one production caller).
