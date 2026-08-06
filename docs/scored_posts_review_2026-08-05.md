# Scored Posts — whole-tab review

**Reviewed:** 2026-08-05 · **Tab:** `Scored Posts`, data rows 2–1316 (1,315 rows)
· **Rubric:** `HuddleUp_Claude_Scoring_Prompt_v7_patched54.md`
· **Brief:** *"review the scored posts tab for inconsistencies, gaps, and other
related issues that the scoring rubric is missing out — and is it doing its job
correctly scoring and qualifying eligible posts."*

Companions: `docs/scoring_review_957-966.md` (ten rows, deep) and
`docs/scoring_mechanism_map.md` (the machine). **This one is the first review at
whole-tab scale.** Where it repeats those documents it says so; the new material
is §1, §2 and §6.

## Scope and honesty about it

Everything below is either read from code on `master` on 2026-08-05, or read
from the sheet on 2026-08-05. **Timestamp any queue/tab claim or do not write it
down** — this tab changes under you.

The full mechanical census **did not complete**. Two background attempts died on
context/session limits after loading `Total_Score` and `ACTION`. What that means
concretely:

| Verified across all 1,315 rows | Verified on a 43-row targeted read | Not verified |
|---|---|---|
| `ACTION` vs `Total_Score` band; score histogram; ACTION counts | `Total == ΣF1..F5`; legal factor values; Patch 30; Patch 46 | duplicates; `Engage_Before` arithmetic; geography audit; factor histograms; `Comment_Status`/`Actioned`; empty/gist `Post_Text` |

§7 lists what is still owed and the method that will actually finish it.

---

## 1. Eleven rows earned an eligible score and never became comment candidates

**This is the finding with a cost attached, and it is new.**

258 rows score ≥ 45 — the threshold that decides whether a post becomes a
comment candidate. The engaged set (`ACTION ∈ {Engage, Usually Engage}`) is 248
rows, of which one scores 43. So **11 rows scored into an eligible tier and were
assigned `Monitor` or `Skip` instead.** Two independent derivations agree on the
number: the score histogram (258 − 247) and the row-by-row adjudication below.

Every one of these was re-read directly from the sheet across columns I–Q on
2026-08-05. All eleven have `Total == ΣF1..F5`, so this is not an arithmetic
fault — the factors and the total agree, and the label does not follow them.

| Row | Total | Assigned | Should be | F1 | ICP_Unverified |
|---|---|---|---|---|---|
| 290 | 45 | Monitor | Usually Engage | **20** | No |
| 1250 | 47 | Monitor | Usually Engage | **20** | No |
| 702 | 57 | Monitor | Usually Engage | **14** | No |
| 703 | 49 | Monitor | Usually Engage | **14** | No |
| 730 | 47 | Monitor | Usually Engage | 4 | Yes |
| 696 | 49 | Monitor | Usually Engage | 4 | Yes |
| 368 | 50 | Monitor | Usually Engage | 4 | No |
| 577 | 50 | Monitor | Usually Engage | 4 | Yes |
| 1267 | 51 | Monitor | Usually Engage | 4 | Yes |
| 1063 | 45 | Monitor | Usually Engage | 4 | Yes |
| **734** | **53** | **Skip** | Usually Engage | 4 | Yes |

**Four of the eleven are the exact authors this pipeline is starved of** — two at
`F1 = 20` (district leader) and two at `F1 = 14` (regional service agency). Set
against the measured supply picture (~11 eligible/day against ~25/day of posting
capacity, `docs/architecture_review_measurements.md`), these are not rounding
noise. Row 734 is the worst single case: a 53 assigned `Skip`.

No rule in the rubric permits any of these. Patch 34 is explicit that the
tiebreaker zone is **43–44 and 62–63 only**, and that 45 "is unambiguously above
the boundary". None of the eleven totals is in a tiebreaker zone.

### Why the existing guard does not catch them

`src/scoring.py:_verify_scores` already enforces an invalid-`Skip` invariant, and
it is **deliberately narrow — it fires only on `ACTION == "Skip"`**. The comment
explains why:

> *"a 62 scored Monitor is the tiebreaker rounding down, and a 62 scored Engage
> is Patch 46 promoting a content-maximal post. Both are correct."*

That reasoning is sound **inside the tiebreaker zones** and was generalised to
every non-`Skip` disagreement. Ten of the eleven rows above are `Monitor`, so the
guard never looks at them. Row 734 is a `Skip` at 53 and would be caught today —
it predates the guard, which shipped 2026-08-05 (`d647249`).

**Suggested change, small and in the same spirit as the existing invariant:**
extend the guard to fire when the assigned `ACTION` sits *below* the plain tier
**and** the total is outside 43–44 and 62–63. That is a mechanical test with no
model judgment in it, so it does not fork the rubric into a fifth surface — the
same defence the current guard already makes for itself. It leaves Patch 46
promotion and in-zone rounding untouched.

**Do not fold this in with anything else,** and mutation-verify it: break it
deliberately and confirm a named test fails.

---

## 2. The other 32 flagged rows — 21 are the rubric working correctly

A band-mismatch scan alone reports 43 disagreements between `Total_Score` and
`ACTION`. **That number is misleading and should not be quoted.** Adjudicated
against `ICP_Unverified` and the factor columns:

| Class | Rows | Verdict |
|---|---|---|
| Patch 30 downgrade (64/71/80 → `Usually Engage`, `ICP_Unverified = Yes`) | 19 | **Correct** |
| Patch 46 content-maximal promotion (62 → `Engage`, F2=20/F3=10/F4=20) | 2 | **Correct** |
| Eligible score assigned `Monitor`/`Skip` | 11 | **Violation** — §1 |
| Monitor-band score (24–34) assigned `Skip` | 10 | Violation, **no operational cost** |
| 43 assigned `Usually Engage` (row 951) | 1 | In-zone tiebreaker discretion |

Rows 818 and 819 are Patch 46 firing exactly as designed. Row 375 is a **perfect
80** correctly downgraded to `Usually Engage` by Patch 30.

The 10 Monitor-band-scored-`Skip` rows (324, 449, 649, 731, 749, 794, 797, 1039,
1098, 1278) are real rule violations but cost nothing: `Monitor` and `Skip` are
the same outcome (§3). Worth fixing only as a side effect of §1's guard.

**The lesson for the next reviewer:** a band scan without `ICP_Unverified` and
the factor columns produces a 43-row alarm of which 21 rows are the system
working. This review nearly reported that number.

---

## 3. What the rubric spends its text on vs. what decides anything

Already established in `docs/scoring_mechanism_map.md` §2; restated because the
whole-tab numbers sharpen it.

`generation.py:109` selects on `ACTION in ("Engage", "Usually Engage")` and
nothing else. Therefore:

- **`Engage` and `Usually Engage` are one outcome.** All 24 `Engage` rows and all
  224 `Usually Engage` rows are treated identically. Patch 30's downgrade, Patch
  46's promotion and the whole 62–63 tiebreaker adjudicate a line between two
  identical results.
- **`Monitor` is functionally `Skip`.** 380 rows — 28.9% of the tab — sit in a
  band that costs model reasoning on every post and changes no behaviour.
- **The only boundary that does anything is 45**, and it is governed by a
  tiebreaker that rounds 43–44 **down**. That is the highest-leverage rule in the
  document and it is biased toward suppressing supply, at a time when supply is
  the binding constraint.
- **A total of exactly 44 falls in no band.** The table jumps 43 → 45. Six rows
  are affected (193, 503, 565, 692, 1069, 1236); all six were assigned `Monitor`,
  which is what the tiebreaker implies, so the hole has not yet caused harm.

### Measured distribution

ACTION: `Skip` 687 · `Monitor` 380 · `Usually Engage` 224 · `Engage` 24.

**588 rows (44.7%) score exactly 0.** Boundary neighbourhoods:

| Score | n | ACTION breakdown |
|---|---|---|
| 43 | 16 | Monitor 15, Usually Engage 1 |
| 44 | 6 | Monitor 6 |
| 45 | 22 | Usually Engage 20, **Monitor 2** |
| 46 | 4 | Usually Engage 4 |
| 62 | 18 | Usually Engage 16, Engage 2 |
| 63 | 3 | Usually Engage 3 |
| 64 | 18 | Usually Engage 16, Engage 2 |
| 65 | 5 | Engage 5 |

The 64 row reads like a broken floor and is not: 16 of the 18 are Patch 30
downgrades.

---

## 4. The tab cannot answer the question being asked of it

`SCORED_POSTS_COLUMNS` (`src/core.py:177`) had 24 columns (A-X) at the time
of this review, with exactly one reason field, `F4_Reason`. The rubric
instructs the model to record reasoning in `F1_Reason` 23 times, `F3_Reason`
8, `F5_Reason` 5, `F2_Reason` 1. At the time, all four were produced on every
call and dropped at write.

It was worse where **code overrides the model**: the Patch 41 arithmetic
correction (`src/scoring.py:172`), the invalid-`Skip` correction (`:198`) and
the Patch 30 downgrade (`:206`) all appended their audit trail to
`F1_Reason` — a field thrown away one function later. **The three moments the
orchestrator silently rewrote a score left no trace in the tab.**

Consequence for §1: whether those eleven rows were the model's error or an
orchestrator artifact was **not recoverable from the sheet**. This review had
to infer every F1 tier from a bare integer.

Unchanged since `docs/scoring_review_957-966.md` §C flagged it on 2026-08-02.

**Fixed 2026-08-06:** `SCORED_POSTS_COLUMNS` grew from 24 columns (A-X) to 26
(A-Z), with `F1_Reason` and `F2_Reason` appended at the end of the schema —
never inserted mid-schema (that broke the probe tab at P67) — and
`scoring.py`'s `assemble_row` now copies both into the row dict. The Patch
41/invalid-Skip/band-mismatch/Patch 30 override notes above now reach the
tab. `F3_Reason` and `F5_Reason` remain unstored.

---

## 5. Thirty of eighty points are still scored on an excerpt

`src/apify_client.py:389` — `scoring = full if len(full) <= 400 else full[:400] + "[...]"`.
Still live. F3 (substance) and F4 (problem signal) are decided on the first 400
characters. LinkedIn's shape is hook → problem → pitch; 400 characters reliably
captures the first two and reliably misses the third, so a post that ends in a
competitor's product link is currently undetectable by the scorer.

Unchanged since 2026-08-02. It moves every score, so it is a rescore with its own
before/after run, not a patch, and it should not ride along with §1.

**Fixed since that review:** `AUTHOR_LOCATION` **is** now sent to the model
(`src/scoring.py:107`, the 15-key contract, Patch 52). Caveat that matters for
any audit: **every row currently in this tab was scored before that landed**, so
the tab is not evidence about the new rule's behaviour.

---

## 6. A stale rule on a surface Derek reads — new

The sheet's **Scoring Rubric Cheat Sheet** tab is headed *"Patches 1–54 · Last
updated 2026-08-05"*. Under Factor 4 it still says:

> *"District job postings for literacy/reading roles also score 6"*

and repeats it in the F4 notes (*"filling a literacy/coaching vacancy = concrete
role gap → F4 = 6"*). **Patch 51 auto-skips hiring posts before factor scoring
ever runs**, and the rubric marks that exact line SUPERSEDED. The tab's own last
row admits it has no parity check and can go stale silently. It has.

This is the QID 116 mechanism — a rule outliving its removal on one surface while
another still states it — on a human-facing copy. It is not one of the four
parity-checked surfaces, so nothing will catch the next one either.

**Suggested change:** strike both sentences. Do it through `rubric-patcher`.

### A founder instruction that appears unimplemented — Derek's call, not ours

The same tab carries a *"Derek Feedback (7/5/26)"* column. Against the
private-school keyword auto-skip it reads: **"We should not skip private
schools."** That auto-skip is still in force in the live rubric, narrowed only by
the Patch 23 public-identifier exception and the Patch 47 educator-facing-PD
exception.

Either the note was overtaken by those two patches and should be struck from the
tab, or a founder decision has not landed. **Surfaced, not settled** — this is a
question about who HU talks to.

---

## 7. Newest scrape, measured exactly — and why it is not a scoring bug

Rows 1284–1316, `Scrape_Date = 2026-08-04`, 33 rows. 17 auto-skipped at 0. **Two
reached the eligible tiers.**

| | Row | Author | F1 | Total | ACTION |
|---|---|---|---|---|---|
| eligible | 1308 | Emory Roethel — Partner @ Education Elements | 4 | 47 | Usually Engage |
| eligible | 1312 | Mike Sauers — Account Executive, Classroom Mosaic | 4 | 47 | Usually Engage |
| not | 1313 | Kara Halsey-Mitchell — **Assistant Superintendent of Curriculum & Instruction** | **20** | 43 | Monitor |

Both engaged rows are `F1 = 4`, `ICP_Unverified = Yes`, and both work for
organisations that sell PD or tooling to schools. This reproduces the
2026-08-02 finding on current data.

**But row 1313's score is defensible, and that matters more than the coincidence.**
Her post is a celebratory PD-kickoff recap — *"What an incredible kickoff to our
first-ever Talent Teaching Talent Summer Institute!"* — with no tension and no
named challenge. F2=6 / F3=3 / F4=6 is the rubric working correctly. **A perfect
author tier cannot rescue a celebration post, by design.** This is evidence for
the open founder question, not a defect.

Two other things visible in this window:

- **The geography auto-skips are well-evidenced.** They cite KCSIE 2026, VTLM 2.0,
  "Class 10", PLC Sydney — and they agree with the country codes in column G
  (GB/AU/IN/BR/CM) that the scorer was never sent. On this batch, inference and
  the withheld field agree. That is one batch, not the audit; see §8.
- **The scrape is returning the wrong population.** This window includes a Year 12
  student, an MBA student, an Accenture inside-sales analyst, a football coach and
  a science tutor. The rubric correctly rejects all of them. No scoring change
  fixes a top-of-funnel problem — it just pays to reject it 17 times out of 33.

---

## 8. Still owed

Mechanical, and none of it guessed at here:

1. **The retroactive geography audit** — the highest-value item left. Join
   `Auto_Skip_Reason` against column G to find rows skipped as "Non-US" whose
   country code says `US`, and non-US authors that reached the eligible tiers.
   Both prior reviews said this was possible; neither did it, and it is now
   auditable backwards across every row.
2. `Total == ΣF1..F5` and legal factor values across all 1,315 rows (verified on
   43 rows only, all clean).
3. Duplicate `Post_URL` / activity IDs — dedup is meant to prevent these and
   nothing has ever checked.
4. `Engage_Before` vs `Post_Date + 21 days`.
5. Auto-skip consistency (`Auto_Skip_Triggered = Yes` ⇒ all factors 0), and the
   `Auto_Skip_Reason` distribution.
6. F1 distribution within the engaged set across all rows — §7's pattern needs
   measuring, not extrapolating from 33 rows.
7. Empty `Post_Text`, and any surviving `[Post about …]` gist artifacts.

### Method note — read this before retrying

**There is no credentialed local path to the sheet in this environment**, so
every column must pass through model context twice (once from the API, once
written to disk). That is ~8–10k tokens per column; a 15-column census needs
~150k and **will not fit in one agent**. Two attempts died this way.

What worked: fetch in ≤100-row slices, assert each slice length against the API's
own `columnCount`, then diff the column against an independent derivation and
re-read only the disagreeing cells. Long runs of repeated values caused silent
off-by-N transcription drift twice, and both times the length assertion or the
diff caught it.

**Run it one column group per session**, leaving each column's JSON on disk.
`I.json` and `J.json` (Total_Score, ACTION) are already verified and reusable.

---

## The one-line answer to the brief

**Is it scoring correctly?** Largely yes — the factor arithmetic held on every row
checked, Patch 30 and Patch 46 are firing exactly as written, and the model's
judgment is sound where it can be read (§7).

**Is it qualifying eligible posts correctly?** **No — 11 of 258 rows that earned an
eligible score never became comment candidates, four of them the scarce
high-ICP authors** (§1), and nothing in the tab records why.

**What is the rubric missing?** Not another tier rule. It is missing (a) a
mechanical floor under the one threshold that matters, (b) any stored record of
its own reasoning, and (c) the full text of the posts it is judging.

---

## Backfill of the §1 rows — written 2026-08-06

**Measured and written 2026-08-06** (read back after the write; timestamp this
claim or do not carry it forward — this tab changes under you).

All eleven §1 rows had `ACTION` corrected to `Usually Engage`. **Only column J
was edited on each row.** `Total_Score`, `Engage_Before`, `ICP_Unverified`,
`Actioned` and `Comment_Status` were left untouched and re-read afterwards; all
eleven were `Actioned = FALSE` and `Comment_Status = Not_Queued` both before and
after, so all three `read_eligible` gates (`src/generation.py:103`) now pass.

| Row | Total | Before | After | `Engage_Before` | Window at write |
|---|---|---|---|---|---|
| 1267 | 51 | Monitor | Usually Engage | 2026-08-24 | in-window |
| 1250 | 47 | Monitor | Usually Engage | 2026-08-23 | in-window |
| 1063 | 45 | Monitor | Usually Engage | 2026-08-20 | in-window |
| 696 | 49 | Monitor | Usually Engage | 2026-08-11 | in-window |
| 368 | 50 | Monitor | Usually Engage | 2026-08-11 | in-window |
| 577 | 50 | Monitor | Usually Engage | 2026-08-08 | in-window (2 days left) |
| 702 | 57 | Monitor | Usually Engage | 2026-08-04 | **expired** |
| 730 | 47 | Monitor | Usually Engage | 2026-08-02 | **expired** |
| 703 | 49 | Monitor | Usually Engage | 2026-07-31 | **expired** |
| 734 | 53 | **Skip** | Usually Engage | 2026-07-23 | **expired** |
| 290 | 45 | Monitor | Usually Engage | 2026-07-21 | **expired** |

**Six of eleven are the real recovery.** The five expired rows were backfilled
anyway so the tab is internally consistent and the record is honest, but
`staleness_filter` (`src/generation.py:120`) drops them as backlog+expired and
they will produce no comment. **`Engage_Before` was deliberately not extended on
any row** — commenting on a month-old post is a different decision and it is
Derek's. FM-1 is unaffected: the tripwire judges the expired ratio on
freshly-scraped rows only, and these are backlog.

Note the two highest-value rows by F1 are split across the divide: row 1250
(`F1 = 20`, district leader) is in-window and recoverable; row 702 (`F1 = 14`)
expired two days before the backfill.

**Row 290 carries a second, unrelated defect.** Its `Post_Date` reads
`2026-07-17` but its `Engage_Before` is `2026-07-21` — four days, not the 21 the
Patch 50 rule produces. Every other row of the eleven satisfies
`Engage_Before == Post_Date + 21` exactly. Either the stored `Post_Date` is not
the real post date or the anchor predates Patch 50. It changes nothing here (the
row is expired on either reading) and was **not** corrected. Flagged, not fixed.

Logged to `Run_Log` row 40, `Cycle_Status = TRIAGE`. Written via API, so the
Apps Script `onEdit` trigger did not fire and no Engagement Log row was appended
— correct, since nothing was posted. `breaker_tripped` was empty before and
after; no latch was involved.
