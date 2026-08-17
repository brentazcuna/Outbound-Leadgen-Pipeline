# Spec: verbatim-quote census (rule 5 "prefer paraphrase") — 2026-08-17

**Status:** proposed (five-gated-steps: grill → THIS SPEC → tickets → implement → review).
**Origin:** the P99 follow-up recorded on issue #229 / the #228 blind pass, and the
"watch whether any still quote you back, and flag them" note logged for Derek in
`Notes: B & D` (2026-08-17). Requested to be built as a standing workflow.

## Problem

P99 added rule 5 "prefer paraphrase over verbatim quoting of the post" as
**generation-time guidance only**. It was *deliberately* kept out of
`mechanical_checks.rule5_flags` and out of `prompts/verifier_system.md`, for one
structural reason: both surfaces are **post-blind (P50)** — they never receive
the source post, so they cannot tell a paraphrase from a quotation *of the
post*. That decision is correct and stays. Its consequence is that **nothing in
the pipeline measures whether the rule is working.** The only validation gate
today is "Derek eyeballs the first live batch" — a one-shot human read, not a
standing measurement.

## What this builds

A **read-only census** — same shape and safety posture as
`census_discrepancies.py` / `discrepancy-census.yml` — that:

1. reads the `Comment_Review_Queue` and `Scored Posts` tabs,
2. joins each comment to its source post text by `Post_URL`,
3. flags comments containing a **verbatim lift of the post's wording**, and
4. prints a report partitioned into PENDING vs POSTED, with an overall **quote
   rate** so the effect of P99 can be tracked over time.

It is the complement P99 pointed at: a **different surface** from the four
model-facing ones — a post-hoc monitor that *does* see the post, so it *can* do
the join the post-blind surfaces structurally cannot.

## Decisions (resolved by self-grill, standing in for the requester)

Every decision below was made to the requester's stated default ("your
recommendation is what I'll agree to") and is recorded so it can be reviewed.

1. **Definition of a "quote" = the rubric's own definition.** A run of **≥4
   consecutive words** shared verbatim between comment and post (after
   normalization: lowercase, strip punctuation, collapse whitespace), OR a
   quotation-marked span of ≥2 words that also appears in the post. Four is the
   rubric's number (3h RULE 5: "an unmistakable four-plus-word lift"), not an
   invented threshold.

2. **The mirror-term false positive is handled BY the threshold, not by a term
   list.** Allowed mirror terms (Hard Rule 3 / 3i Check 1) are short — a program
   name, an acronym, a single noun ("5E", "MTSS", "science of reading" = 3
   words). They fall *below* a 4-word run by construction. A 4+ word verbatim
   run is almost never an innocent shared term; it is a lifted phrase. So the
   threshold does the mirror-exclusion work directly. `mirrored_terms` is **not
   persisted to the queue** (confirmed: absent from `QUEUE_COLUMNS`), so the
   detector could not read the model's declaration even if it wanted to — and
   does not need it.

3. **One tiny proxy guard, stated as a proxy (CLAUDE.md rule).** A matched run
   must contain **≥2 non-stopword tokens**, so an all-function-word 4-gram ("the
   fact that the") does not flag. The stoplist is small, documented, and
   knowingly non-exhaustive; it is a precision aid, never a correctness claim.

4. **Both populations, one census, partitioned.**
   - **PENDING** — `Reviewer_Decision == "Approve"` with blank `Posted_Status`
     (not yet posted): catch a quote *before* it posts.
   - **POSTED** — rows that `ledger.counts_as_posted`: the literal "still quote
     you back" set, and the source of the quote **rate** over time.
   Report the rate (flagged ÷ evaluable) prominently — it is what the
   requester's "~10%" refers to.

5. **Rows with no joinable post text are reported separately, never dropped.**
   Same partition discipline as the discrepancy census: evaluable + not-evaluable
   = total. A missing `Post_Text` join (Post_URL mismatch, swept row) makes a
   comment not-evaluable; it must not silently vanish or distort the rate.

6. **Strictly read-only and print-only.** No sheet write, no new column, no
   schema change — so no interaction with the Apps Script `onEdit` trigger, the
   breaker state machine, or the append-never-insert rule. Enforced three ways,
   exactly like the discrepancy census: the module imports no write function,
   the workflow passes only `GOOGLE_SERVICE_ACCOUNT_JSON` (no `ANTHROPIC_API_KEY`,
   `APIFY_TOKEN`, or `UNIPILE_*`, so no billed call / scrape / post is possible
   by construction), and it takes no input that could select a write target.

7. **Alerting is DEFERRED to a follow-up ticket.** v1 prints a report on manual
   dispatch and an optional weekly schedule. It does **not** open GitHub issues
   yet: an alerter wired before the detector's false-positive rate is measured on
   real data would risk crying wolf (cf. `poster-canary`'s empty-page false
   alarms, #208). Measure precision first, then alert.

8. **Architecture: a new post-aware module, kept away from the post-blind one.**
   The pure detection function lives in a NEW `src/quote_detect.py`. It must NOT
   go in `src/mechanical_checks.py`: that module is where the *post-blind*
   `rule5_flags` lives, and adding a post-aware function there would blur the
   P50/P99 seam and invite someone to wire post-quote detection back into
   generation — the exact thing P99 rejected. Keeping them in separate modules
   makes the boundary structural, not conventional.

## Non-goals (explicit)

- **Not a gate.** It never blocks, drops, or rejects a comment. Rule 5 stays
  report-only; this is a measurement, matching the #217/#161 "Derek reviews live
  output" posture.
- **Not a rubric/prompt/verifier change.** Touches none of the four
  model-facing surfaces; no rubric-patcher, no `check_surfaces` impact, no
  version bump.
- **Not a sheet writer.** No `Posted_Status`/queue mutation; no persistent flag
  column in v1 (a persistent flag is a possible follow-up, gated on wanting it).
- **No numeric cap encoded.** "~10%" is Derek's shorthand for "rarely," per
  #228 — the census reports the rate; it does not enforce one.

## Surfaces / files

- **NEW** `src/quote_detect.py` — pure functions: `quote_spans(comment, post)`
  returning the matched verbatim runs, plus the normalization and stopword-guard
  helpers. Offline-testable, no I/O.
- **NEW** `quote_census.py` (repo root, mirroring `census_discrepancies.py`) —
  reads both tabs via `sheets`, joins by `Post_URL`, buckets PENDING/POSTED/
  not-evaluable, prints the report and the rate. Imports no write function.
- **NEW** `.github/workflows/quote-census.yml` — `workflow_dispatch` (+ optional
  weekly `schedule`), `GOOGLE_SERVICE_ACCOUNT_JSON` only, mirroring
  `discrepancy-census.yml`.
- **NEW** tests in `tests_logic.py` (or a dedicated block) — unit tests for
  `quote_spans` and the census bucketing, **mutation-verified** per CLAUDE.md
  (break the threshold 4→3, break normalization, break the stopword guard, break
  the PENDING/POSTED partition; each mutant killed by a named test, each reverted
  by diff). Raise the `run_suites.py` floor.

## How it will be run

```
gh workflow run quote-census.yml --ref <ref with the script, module and workflow>
```

Read-only by construction; safe to run against live at any time. Prints the
PENDING/POSTED quote lists, the not-evaluable count, and the quote rate, tagged
with the clock time it was measured (the standing CLAUDE.md discipline for any
count taken off the live queue).

## Follow-ups (separate tickets, out of scope for v1)

- **Alerter:** open/update a GitHub issue (poster-canary pattern) when the
  POSTED quote rate exceeds a bound — after the false-positive rate is measured.
- **Persistent flag:** if wanted, write a review-only note column; requires the
  append-never-insert + `onEdit` care that v1 avoids entirely.

---

## Precision pass v1.1 (#239, added 2026-08-17 after the first live run)

**Measured, not hypothetical.** First live run of `quote-census.yml` (run
`32050479786`, 2026-08-17 17:28 UTC, master): POSTED 86/206 = 42%, PENDING
41/137 = 30%, **0 not-evaluable** (the Post_URL join covered every in-scope
row). A scan of the 156 flagged spans shows the raw rate is dominated by false
positives; the true distinctive-phrase-lift rate looks ~10-15% (near Derek's
~10%). The v1 assumption "the 4-word threshold IS the mirror exclusion" is only
mostly true: a 3-word domain term crosses 4 words when an article rides along.

**Three FP classes, and the principled fix for each (all in `src/quote_detect.py`,
no denylist):**

1. **Article-inflated domain terms** (`"the science of reading"`) and
   **generic boundary-function-word 4-grams** (`"the right side of"`,
   `"to the connected text"`) -> **trim leading/trailing stopword tokens, then
   require the TRIMMED run >= MIN_RUN_WORDS (4).** `"the science of reading"` ->
   `"science of reading"` (3) -> drops. `"move from insights to implementation"`
   (5, no boundary stops) -> survives. `"right support at the right time"` (6
   after trimming a leading `the`) -> survives. Report the trimmed span.
2. **Contraction artifacts** (`"and then doesn t"`) -> **strip intra-word
   apostrophes (straight and typographic) before tokenizing**, so `doesn't` is
   one token.
3. **Short quoted terms** (`"small groups"`, `"zero minutes"`) -> **unify the
   quoted path under the same trimmed->=4 rule** via one shared `_qualifies()`
   helper used by both paths (also removes the run/quoted duplication the #236
   review flagged). This DROPS the v1 "quoted >=2-word span flags" behavior;
   the corresponding test flips to "a quoted short span does NOT flag, a quoted
   >=4-word lift does."

**Precision over recall, deliberately.** This is an ALERT-RATE metric; losing a
few borderline true positives to make the number mean something is the right
trade. Stated here as the proxy it is.

**Still:** read-only, no gate, no surface/rubric/core change, no version bump;
mutation-verified; floor updated; re-run the census after merge and record the
new rate on #239. **Blocks #234** (do not wire the alerter until the rate is
precise).
