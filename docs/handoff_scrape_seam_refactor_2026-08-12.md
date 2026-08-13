# Handoff — the scrape-seam refactor. **BUILT 2026-08-13.**

**BUILT 2026-08-13 on Brent's word, branch `scrape-seam-refactor`.** Decisions
1–8 are implemented; this section records what actually landed and the two
things that came out differently from the plan. **Candidate 2 — the
`src/spend_gate.py` registry — is NOT built.** It was settled as part of this
work and is the next step, not a loose end nobody noticed.

Everything below this section is the plan as written on 2026-08-12, kept
unedited because its reasoning is what the new code comments point back at.

## What landed

| Decision | Where |
|---|---|
| 1 retried by default, raw available | `scrape_lane(..., raw=False)` |
| 2 one seam | `run_scrape` → `_run_scrape`; no alias, no compatibility shim |
| 3 frozen `ScrapeResult` | plus `ScrapeRun`, one per actor call |
| 4 raw = un-retried only | batch size stays a module constant |
| 5 collapse the two `run_pass` | shared body in `keyword_yield`; `measure_keyword_candidates.run_pass = ky.run_pass`, pinned by an IDENTITY check |
| 6 names | `ScrapeResult` / Empty Return; the `CONTEXT.md` binding is flipped |
| 7 internal seam + transport fake | `tests_logic` keeps its fixtures; `tests_main_integration`'s `_lane_ptr` / `_retry_expected` are gone |
| 8 merge then verify | **NOT DONE — the open step. Protocol is at the bottom of this file.** |

Suites: **1412 / 78 / 25**, floors recounted from `grep -c '^PASS'`.
Seven mutations run, all killed by a named check.

**Two things the plan did not predict:**

- **`ScrapeResult` gained a ninth field, `retried`, which decision 3 did not
  list.** Decision 1 forces it: once a raw path exists, `still_missing == ()`
  is ambiguous — "nothing stayed empty" under a retry, "no retry was
  attempted" under raw — and a caller reading one without the other takes a
  raw result for a clean one. That is the exact confusion this refactor
  exists to remove, so the flag is not decoration.
- **One mutation SURVIVED on the first pass and bought a real test.**
  Defaulting `usage_total_usd` to `0.0` at the *first-pass* capture site
  passed the entire suite: there are TWO capture sites (the first-pass loop
  and the retry loop) and the coverage only reached the retry one. Recorded
  because it is exactly the failure `run_suites.py`'s own rules warn about —
  a green suite proving less than it looks like it proves.

**Risk 1 is now pinned by a test, not by care.** The Run_Log Notes string is
asserted byte-for-byte in `tests_main_integration.py` scenario L, and the
mutation that reverts one `list(...)` to a tuple interpolation is killed by
it. `ScrapeResult`'s sequence fields are tuples, and `('q',)` is not `['q']` —
that one-character difference would have rewritten the live instrument
mid-measurement with every other test green.

**Risk 3 is untouched: every spend gate still sits at its call site.** The P89
gate test and the `$0 by construction` recompute test both had their
rebindings MOVED from `run_scrape` to `scrape_lane`. Left alone they would
have gone on passing while watching a function the code under test no longer
calls — a gate test that cannot fail, which reads as coverage and is worse
than none.

**A consequence to carry, written into `scrape_probe.py` at the call site:**
arms now batch and retry, where arms A/B/D/F/G/H were each one un-retried
call. Re-running an arm is not directly comparable to its recorded figure.
The same caveat applies to both keyword harnesses and to
`docs/step1_serial_baseline_2026-08-12.md`'s 30.0% zero rate, which stays a
raw-path number.

---

Eight decisions were settled with Brent in a grilling pass. They are **not open
for re-litigation** — if you disagree, say so and get his call, do not quietly
choose differently. Everything below the decisions is the reasoning that
produced them, recorded so you don't have to re-derive it.

**Prerequisite: PR #123 should merge first.** Its spend-gate assertions are the
safety net for decision 5, and `CONTEXT.md`'s new vocabulary is what the code
comments will refer to.

---

## Why this refactor exists

Production enters the scrape stage at `scrape_lane()` (`src/main.py:61`), which
owns two behaviours that exist because the actor is unreliable: **retry-once per
Empty Return** (P82) and **batching to ≤10** (P85).

But every substitution point in the repo sits one level *lower*. Tests rebind
`_ap.run_scrape` / `_ap.fetch_items`; all three measurement harnesses call
`run_scrape` directly — `keyword_yield.py:223`, `measure_keyword_candidates.py:287`,
`scrape_probe.py:618`. So `scrape_lane` is a **layer**, and the seam is beneath it.

**The consequence is measured, not theoretical.** Every "measured dead" keyword
verdict this project holds was taken on a path with **no retry**. The serial
harness reads a 30.0% zero rate; production the same day retried down to 7-of-18
still empty. `SCRAPE_BATCH_SIZE`'s own comment compares those two numbers as if
only *grouping* differed — retry differs too, so the instrument and production
vary on two axes at once, and the hypothesis built on it failed.

The trigger case: `elementary reading teacher` read zero in two paid studies and
scored **71 (Engage)** in production hours later.

---

## The eight decisions

| # | Decision | The reasoning that survives |
|---|---|---|
| **1** | **Retried by default, raw available.** | Retried answers "what is this string worth in production"; raw answers "how unreliable is the actor". Both are wanted. Raw-only is what corrupted the dead-keyword corpus. |
| **2** | **One seam.** `run_scrape` → `_run_scrape` (private); raw is an explicit argument on `scrape_lane`. | The defect was never that a raw path existed — it was that raw was the **default and easiest** thing to reach. Three harnesses took it without deciding to. A visible argument converts an invisible omission into a recorded, greppable decision. Accept that this is a convention, not enforcement: `scrape_probe.py` already imports `_token`. |
| **3** | **Frozen `Scrape Result` dataclass** replaces the 3-tuple, carrying per-run metadata including `usageTotalUsd`. | Matches the repo's own idiom — `AuthorProfile`, `PostingAccount`, both frozen, both "facts and named absences only". Rejected extending the `diagnostics` dict: it is already an untyped 5-key bag read by string key, and per-run *billing* facts next to per-query *outcome* facts is one bag holding two concerns. |
| **4** | **Raw = un-retried only.** Batch size stays a module constant. | No live caller needs retry-off-but-batched or the reverse. The two keyword harnesses pass a list of ONE, so batching is already a no-op for them. **Accepted cost: the concurrency ablation (18 vs 24) stays blocked until someone adds a parameter.** Fine — P85's own result weakened that experiment's premise. |
| **5** | **Collapse** `keyword_yield.run_pass` and `measure_keyword_candidates.run_pass`. `scrape_probe` keeps its loop. | They differ by exactly one thing: the `meta` dict of run id / dataset id / `usageTotalUsd`. Decision 3 moves that into the result, after which they are *identical*, not merely similar. `scrape_probe` is a genuine second adapter — per-arm overrides with `None`-deletion, budget gate, arm-E raw-item industry discovery, tier proxy instead of scoring. |
| **6** | **Names: `Scrape Result`, `Empty Return`.** | Already in `CONTEXT.md` (PR #123). `Empty Return` is the repo's own phrase from `scrape_lane`'s docstring, not a coinage. Rejected "Lane Result" — harnesses aren't lanes, and naming the shared concept after one of its two callers is how this mismatch started. |
| **7** | **Internal seam** (`_run_scrape`) for the module's unit tests; **transport-level fake** for the whole-cycle test. | The design vocabulary explicitly sanctions internal seams private to a module's implementation. `tests_logic`'s substitution is fine and stays. `tests_main_integration`'s fake is not: it **simulates `scrape_lane`'s control flow** (`_lane_ptr`, `_retry_expected`) and **had to be updated when P85 landed** — the tell that it drifts with the function instead of pinning it. |
| **8** | **Merge then verify immediately** with a dispatched cycle. | Never let the 06:00 ET scheduled run be the first execution. `postedLimit: "24h"` does not self-heal: a broken cycle is supply permanently gone. This is what we did for P85 and it confirmed the change live in four minutes. |

---

## File-by-file

| File | Change |
|---|---|
| `src/apify_client.py` | `_run_scrape` private; `scrape_lane` gains the raw argument, returns `ScrapeResult`; per-run metadata captured across **all** batches and retries (there are N runs per call, not one). |
| `src/main.py` | Unpack `ScrapeResult` instead of the 3-tuple (`main.py:61`). |
| `keyword_yield.py` / `measure_keyword_candidates.py` | One shared `run_pass` at the seam. The `meta` dict disappears — the result carries it. |
| `scrape_probe.py` | Calls the seam; keeps arms, budget gate, arm-E raw-item discovery. |
| `tests_logic.py` | Unpacking updated; internal-seam substitution kept; new coverage for raw and for the result shape. |
| `tests_main_integration.py` | Fake moves to the transport. `_lane_ptr` / `_retry_expected` go away. |
| `run_suites.py` | Floor raised. |

---

## Three risks to carry in

**1. The Run_Log Notes string is the live instrument. Do not lose it.**
`main.py` builds `"N queries returned 0 on the first call [...] recovered [...]
still empty after retry: [...]"` from the diagnostics this refactor moves.
**That string is currently the primary read for both P85's and P86's results** —
it is how the batching hypothesis was falsified and how the P86 three-cycle
candidate read will be taken. Pin its shape with a test; do not trust it to
survive.

**2. Behaviour must be provably unchanged for production.**
Same queries, same retry-once, same batch size — otherwise the P86 three-cycle
read is confounded. **Mutation-verify this, don't assert it.**

**3. Spend gates stay at the call site.**
Pinned by PR #123 with five checks, mutation-verified by moving a gate inside
`run_pass`. Keep them passing; do not "simplify" a gate into the shared body.

---

## Facts established — do not re-derive

- **`scrape_lane`'s B7 invariant has an unverified precondition.** `missing` is
  computed by exact string match against the actor's echoed `query.search`. If
  that field is ever absent or normalised, **every query reads as missing** →
  full retry every cycle, doubled spend, silent — and unattributed items arrive
  from both calls, breaking the very bound the docstring says cannot break.
  **Every test fixture pre-tags `query.search`, so the suite structurally cannot
  see this.** Worth a test while you are in here.
- `b7_ceiling()` is a pass-through — `int(theoretical_max_records() * B7_HEADROOM)`
  — and `main.py:136-137` already writes that expression out longhand in its
  alert string. `theoretical_max_records()` does earn its keep (per-lane override
  precedence).
- `_dig` is shallow: six call sites, all in-file, all depth-2, and the code has
  already learned to route the seven author fields *around* it through
  `author_profile.build()`.
- `_batched([])` fires a **real, billed** actor call with `searchQueries: []`.
  Documented as pre-P85 parity, never as a cost decision.
- `apify_client.py` is **65% comment/docstring**; lines 114–533 are 420 lines of
  which 356 are comment, wrapping 24 lines of literal query strings.
- Vendor pay-per-event schedule, confirmed: post $0.002 + main profile $0.002 =
  **$0.004/post**; **0-result query $0.001, billed per query even inside a
  batched call**; actor start $0.00005. A zero-result single-keyword run is
  exactly **$0.00105**.
- **Run_Log's Notes column already records the Empty Return diagnostics in plain
  text.** Billing reconstruction agreed with it exactly (8/1/7) — that is how the
  method got validated — but it was never needed. Check what is already recorded
  before deriving.

---

## Verification protocol (decision 8)

1. Merge.
2. **Immediately** `gh workflow run daily-cycle --ref master`.
3. Confirm the run is `OK` **and** that Run_Log's Notes column still carries the
   Empty Return diagnostics in the same shape.
4. Confirm the Apify run list shows the expected call pattern — for a 31-query
   lane at `SCRAPE_BATCH_SIZE = 10`, four first-pass runs plus retry runs.
5. Only then walk away.

---

## Where the architecture review lives

This was candidate #1 of six, from `/improve-codebase-architecture` scoped to
scrape → scoring. The report was written to the OS temp directory and is **not
in the repo** — it will not survive. The other five candidates, briefly, so they
are not lost:

2. **Eligibility is stated five times in four modules and the statements
   disagree** (`Total_Score >= 45` is read by nothing downstream;
   `is_eligible(ACTION)` is the real gate). *Strong — flagged as the cheapest
   high-value alternative to this one.*
   - **MEASURED 2026-08-13, NOT DECIDED — Brent's call, deliberately not
     settled mid-flight while the P86 three-cycle read is running.** Full
     write-up: `docs/candidate_2_eligibility_contradiction_2026-08-13.md`.
     **No code changed.**
   - **The parenthetical is right; the headline is wrong.** `Total_Score >= 45`
     is read by nothing downstream — confirmed, the only `45` in production
     code is `USUALLY_ENGAGE_MIN` inside `plain_tier`. But **the code does NOT
     disagree with itself**: all five call sites (`generation.py:110`,
     `scoring.py:228`, `scoring.py:581`, `keyword_yield.py:404`,
     `measure_keyword_candidates.py:393`) compute `is_eligible(ACTION)`.
     `action_tier.py` already consolidated that ladder. **There is no
     scattered-copies defect left to fix.** (Line numbers dropped: review found
     `scoring.py:581` had already moved to 600 inside this same patch.)
   - **What IS wrong: one prose surface contradicts every call site, in the
     imperative.** `apify_client.py:431` — *"ELIGIBLE IS `Total_Score >= 45`,
     COLUMN I. Not the ACTION label."* Nothing implements it, and **it is the
     stated method for the P86 read that is mid-flight**, so the plan and the
     tools disagree about what the study measures. Its cited evidence
     (`scoring.py:324`) is a **stale line number** — the sentence is at 388 —
     and its auto-skip argument does not survive checking, since
     `is_eligible(ACTION)` already excludes auto-skips as `Skip`.
   - **The two definitions answer different questions**, which is why this is a
     decision and not a bug: `is_eligible(ACTION)` = "did this become a
     comment"; `Total >= 45` = "should it have". They disagree in both
     directions, and the band-mismatch guard cannot close the gap because it
     skips `TIEBREAKER_ZONES` by design.
   - **RESOLVED SAME DAY as P96 — the number DOES exist now, and taking it is
     what unblocked the decision.** Measured 2026-08-13 off Scored Posts I/J,
     346 post-guard rows (08-06 → 08-12): **1 disagreement**, a 43 labelled
     `Usually Engage`. **Zero** in the other direction — the band-mismatch
     guard fully closed the 11-row defect that motivated it. Decision and
     evidence: `docs/adr/0001-eligibility-stays-in-action-tier.md`.
   - **`is_eligible(ACTION)` is canonical; NO module was built.** The
     architecture review recommended one and that was wrong: `action_tier`
     already owns the question, so a wrapper fails the deletion test. What
     shipped is a claims fix — `CONTEXT.md` gains a P88-bound **Eligibility**
     term, `apify_client`'s block becomes a sentinel-delimited citation guarded
     by `check_eligibility_guidance`, and `scoring.py`'s seed sentence is
     corrected.
   - **Consequence for candidate 5's neighbour, candidate C ("one seam for
     per-keyword yield"): NOT WARRANTED.** Its case was that the winning
     definition would have to change in two harnesses. Both already compute it.
3. **`_verify_scores`: five correction rules behind a `-> None`.** Docstring says
   three, `core.py` says four. Order load-bearing but invisible in the outcome.
   Audit trail appended into a model-authored field that gets truncated at 2000
   chars — the correction is at the end, so it is what gets cut. *Strong.*
   - **BUILT 2026-08-13 as P93.** Both halves shipped. The truncation fix is
     `scoring._fit_with_audit`: the trail is reserved whole and the model's
     prose is cut, but only on overflow and only by as much as the overflow
     requires, with a `PROSE_ELIDED` marker so a cut cell is distinguishable
     from a model that simply stopped writing. An under-cap row comes through
     byte-identical. Chosen over prepending the trail (sacrifices prose
     unconditionally) and over a fixed prose budget (an arbitrary number that
     cuts rows that never needed cutting). Each rule now appends to a local
     `notes` dict and the fields are composed once at the end, so two rules
     firing on one row share one budget instead of each getting their own.
   - **The count was exactly as described: docstring three, `core.py` four,
     code five, and `Patch 46 content-maximal promotion` is the rule both
     prose surfaces forgot.** Both corrected, and both now also record that
     Patch 46's note goes to `F4_Reason`, not `F1_Reason`.
   - **ONE CLAIM IN THIS ENTRY WAS WRONG, and the correction is the more
     useful finding.** *"Order load-bearing but invisible in the outcome"* —
     restated in `docs/handoff_candidate_3_verify_scores_2026-08-13.md` as
     *"Nothing mechanically checks that ordering. A reordering would pass the
     entire suite."* **It does not.** `tests_logic.py`'s `P46 then P30:
     promoted row with ICP_Unverified lands on Usually Engage` kills the
     reorder. Verified by actually moving the Patch 30 block above the Patch
     46 block **on pristine `origin/master`**, not on the patched tree — so
     the guard predates this patch and no test was added for it. A claim that
     a check is missing is a claim about code and is as mutable as any other:
     mutate before writing the test it asks for.
   - **WHAT WAS ACTUALLY MISSING, found by mutation and not by reading:**
     raising `F4_REASON_CAP` 2000 → 50000 **survived the entire suite**, because
     every assertion about the cap was written `<= the constant` and moved with
     it. That is the wrong fix for this very defect wearing a plausible face —
     and the cap is shared by `F1_Reason`, `F2_Reason` and `F4_Reason`, so
     widening it is a three-column change. Now pinned to its value.
4. **The scored-row write path is never composed in any test.** `run()` is tested
   over seven stubs and **`score_batch` is executed by no test at all** —
   `scoring.complete_json` is never rebound anywhere in the suite. *Strong.*
   - **BUILT 2026-08-13 as P92.** Claim verified before building: the run()
     isolation block stubs **five of the seven** things `run()` calls, and
     `scoring.complete_json` was rebound nowhere. The composed test fakes only
     the two real edges — `complete_json` and `sheets` — and runs `_post_block`,
     the shape guard, `_verify_scores`, `unmapped_model_keys`, `assemble_row`,
     `apply_weekly_cap`, `gist_guard` and `write_rows` for real.
   - **IT CONFIRMED CANDIDATE 3'S TRUNCATION DEFECT ON THE FIRST RUN, and that
     is the argument for composition in one line.** Candidate 3 predicted it
     from reading; nothing could demonstrate it, because each half is correct
     alone. `_verify_scores` appends its audit trail to the END of `F1_Reason`
     and `assemble_row` truncates that field at `F4_REASON_CAP`, so a model
     that writes a long `F1_Reason` produces a row whose ACTION was silently
     corrected with **no record that it was**. Pinned as current behaviour, not
     blessed — fixing it (prepend the trail, or cap the model's prose rather
     than the whole field) is a separate deliberate change, and it belongs with
     candidate 3.
5. Scrape config: 356 comment lines around 24 lines of query strings. *Worth
   exploring.*
   - **BUILT 2026-08-13 as P94 — but the premise above is the WRONG
     DIAGNOSIS, and that is the finding.** The ratio measured essentially as
     claimed (**339 comment lines to 49 code lines**, ~7:1). Those comments
     are not the defect: they carry per-keyword yields that cost real money to
     measure, rejected alternatives, and superseded reasoning kept **on
     purpose** — `apify_client.py` retains a wrong paragraph because *"its
     ERROR is the most expensive one in this file's history."* Thinning that
     region would destroy exactly what CLAUDE.md protects. **Comment volume was
     the metric, not the problem.**
   - **The real defect: the region states DERIVED counts in prose, and nothing
     checked them. FOUR had already drifted.**

     | Claim | Said | Actually | Where |
     |---|---|---|---|
     | `theoretical_max_records` docstring | 22 queries × 20 = **440** | **620** | `apify_client.py` |
     | same block, ×2 more | "a lane of 22 queries" | 31 | same |
     | scrape guide, "Live set" | **18 queries** | **31** since P86 | `scrape_stage_guide.md` |
     | scrape guide, state table | `daily-cycle` **DISABLED** | **active** | same |

   - **THE TRIGGERING CASE IS THE SHARPEST THIS REPO HAS PRODUCED.** That
     block's entire argument is that B7's ceiling must be **derived** because
     *"a literal just moves the trap: 22 queries x 20 maxPosts is 440, so the
     old literal 400 would trip on the first run."* The code obeys it
     completely. **The docstring explaining it then wrote the literal, and the
     literal went stale** — the lesson and its violation four lines apart,
     unnoticed for a week. The guide's one mattered more operationally: it is
     the file CLAUDE.md and the memory index both name as read-first before any
     scrape work, and it understated the live query set by 42%.
   - **FIXED by `surface_preflight.check_query_count_claims`**, the 14th
     preflight check, built on P88's device rather than a new one: a claim
     carries a machine-readable marker naming the derived quantity it states
     (`# count: live_queries = 31`, `<!-- count: live_queries=31 -->` — one
     regex, both syntaxes), and the check recomputes it by **calling** the code.
     Exceptions default closed: an unknown quantity is a problem, and a surface
     carrying **no** markers is a problem, so deleting them cannot silence it.
   - **Stated blind spot:** it proves the MARKER tracks the code, not that the
     marker matches the English beside it, and it cannot see an unmarked number
     in new prose. It raises the floor on claims someone chose to mark; it does
     not make the surface exhaustively honest.
   - Mutation-verified, five mutants, each killed by a named `FAIL`: comparison
     disabled, empty-surface guard removed, unknown-quantity skipped, and
     **reverting each of the two real historical drifts** (guide → 18,
     `theoretical_max_records` → 440), both of which the check names exactly.
6. `dedup` returns three ints and six facts you must already know — mutates
   caller dicts in place, positional survivorship. *Speculative: one production
   caller, so the seam is hypothetical.*
   - **CLOSED 2026-08-13 WITHOUT A PATCH [P95]. The "speculative" rating was
     right, and this entry is the one that should not have been acted on.**
     Verified clause by clause first:

     | Claim | Verdict |
     |---|---|
     | "returns three ints" | **FALSE** — `tuple[list[dict], int, int]`: a list and two ints |
     | mutates caller dicts in place | **TRUE**, and stated in the docstring (P80 `QUERY` accumulation) |
     | positional survivorship | **TRUE**, and stated in the docstring (first-in-list-order) |
     | one production caller | **TRUE** — `scoring.run` at `src/scoring.py:799`, the only one |

     Both "surprising" behaviours are documented, there is no incident, and no
     second caller pulls the contract in a different direction. **Reshaping a
     return contract for a single caller on no evidence is the speculative-rule
     pattern that cost a full version reversal at v1.5** — recorded in
     `rubric-patcher`'s own failure example. Do not reopen without a triggering
     case.
   - **BUT VERIFYING IT FOUND A REAL ADJACENT GAP, and that is what shipped.**
     `pull_recent_runs.classify_duplicates` **reimplements `dedup`'s seen-set
     keying** to split duplicates into URL-caught vs activity-id-caught. Its
     docstring promises the totals "agree with the real function" and the
     script asserts exactly that — **behind a network call**, so nothing
     offline checked it. A change to `dedup`'s keying would have drifted the
     mirror silently until someone ran a paid harness. Now bound at suite time
     by a differential over a randomized URL population.
   - **THE INSTRUCTIVE PART IS A SURVIVOR.** The first fixture built ids of
     `"999"`, but `ACTIVITY_ID_RE` requires **15-25 digits** — so
     `extract_activity_id` returned `None` for every URL and the agreement held
     while never once exercising id-matching. A coverage assertion on a
     separate hand-built fixture did **not** catch it; only asserting that the
     RANDOMIZED population reaches both branches did. **An agreement test over
     a population that reaches one branch agrees about nothing** — and the
     vacuity is invisible from the passing result.
   - Mutation-verified, four mutants, each killed by a named `FAIL`: dedup
     drops id-matching, the mirror drops id-matching, the mirror miscounts, and
     the ids-too-short vacuity mutant that **survived until the population
     coverage check existed**.

7. **A measurement is restated in seven files and nothing compares the copies.**
   **BUILT — P97. Like every other candidate here, its premise was wrong in
   ways that changed the patch.** Raised by the Standards axis of the
   fresh-eyes review on PR #137, not by the original architecture review.
   - **Eight files, not seven.** The list below omitted `src/apify_client.py`
     — *the very file P96 patched.*
   - **`72` and `73` occur once each**, in the owner's own table. They have no
     drift surface at all; only the denominator and the disagreement count are
     multiplied. The candidate overstated the numeric scope.
   - **Its proposed fix was rejected.** "Make six cite the ADR instead of
     restating it" would strip the number from `src/scoring.py`, where it sits
     at the guard it describes and a reader needs it in front of them. What
     shipped instead: **restatement is allowed; UNCITED restatement is not.**
   - **The real defect was narrower and sharper than stated.** Every doc and
     test copy already cited `docs/adr/0001`. The only two that did not were
     the two **production source** files. The check found exactly those two and
     nothing else — predicted from the manual count before it was run.
   - **`check_measurement_claims` SCANS rather than naming a fixed surface
     tuple**, unlike P94: here "copies proliferate" *is* the failure mode, so a
     hand-maintained list needs the same manual step that already failed. The
     anchor is the phrase `post-guard`, never the number — `tests_logic.py`
     carries four unrelated `346`s (a lane A fresh count).
   - **Enumerating the covered files, rather than trusting a green result, is
     what found the normalization gaps** — a check reporting CLEAN tells you
     nothing about what it never looked at.
     **CORRECTED IN REVIEW, and the correction is the lesson:** the first
     telling said the check "reported CLEAN while never seeing the candidate-2
     doc." That was inflated. At `origin/master` that file did not carry the
     anchor phrase at all — *this patch* reworded it to bring it under the
     check, wrapped it across a `>` blockquote line while doing so, and then
     reported the resulting gap as a discovery. **A gap you created is not a
     find.** The shape *class* is genuinely pre-existing exposure; the
     provenance was not.
   - **Review then found four more furniture shapes**, none self-inflicted:
     bullets, table pipes, emphasis around the digits, and the hyphen itself
     landing on the wrap — in docs that are bullet- and table-heavy, and where
     the ADR's own Evidence section is a table. Also: the citation half was
     **file-wide**, so a copy pasted anywhere into an already-citing file
     passed clean; an unguarded `read_text` let one undecodable file take down
     *every* check; and the docstring restated the number it polices, making
     the check a copy of its own subject. All fixed; 12 mutants, all killed.
   - Only the **denominator** is bound; the disagreement count is phrased too
     many ways to parse. Stated as a proxy, per the house rule.
   - **The precedent the note asked to weigh first was answered on the record**
     (it was skipped in the first draft): CLAUDE.md's *"not a place to restate
     a rule; link to where it lives"* governs **rules** on **model-facing**
     surfaces. None of these is model-facing and a measurement is not a rule —
     so it does not forbid the copies, but its reasoning is why they need an
     owner. See `docs/adr/0001`.
   - *The original note follows unchanged — its counter-argument is what kept
     this from becoming reflexive machinery.*
   - **The finding, in the reviewer's words:** P96 fixes *"one prose surface
     asserted a rival definition and nothing compared the two"* by creating a
     citation-checked region — then writes the *findings* out longhand in
     several uncompared places. **This is the same drift mechanism the patch
     names, one level up.**
   - **Verified 2026-08-13 by counting.** The string `346` appears in **seven**
     files: `CONTEXT.md`, `docs/adr/0001`, `docs/candidate_2_…md`,
     `src/scoring.py`, `tests_logic.py`, `run_suites.py`, and this file. The
     numbers 346 / 1 / 72 / 73 **have no owner and no parity check** — exactly
     the condition that produced candidates 2, 3 and 5.
   - **The obvious tool already exists: P94's `count:` marker device**
     (`surface_preflight.check_query_count_claims`). It resolves a marked
     number against a value the code derives. The work would be finding the
     right owner for a *measurement* — unlike a query count, nothing in the
     code can recompute it, so the owner is probably a single constant or a
     small data file the ADR and the comments both cite.
   - **The counter-argument, stated so it is not lost.** A measurement is a
     historical fact, not a live property: it does not drift the way a query
     count does, because nothing changes it. The real risk is not that the
     copies diverge from the code — it is that they diverge from **each other**
     when someone re-measures and updates four of seven. **Weigh that before
     building machinery**; the honest cheap fix may be to make six of the seven
     cite the ADR instead of restating it, with no new check at all.
   - **Precedent to check first:** CLAUDE.md's *"this file is not a place to
     restate a rule; link to where it lives"* already governs this. If that
     rule is sufficient, this is a documentation edit, not a patch.

---

## What changed underneath this plan after it was written (2026-08-13)

**The eight decisions are unaffected and still not open for re-litigation.**
Nothing below reopens one. This section exists because three things moved in the
files this refactor touches, and a plan that does not know about them will
re-derive them or trip over them.

### P88 — `check_domain_glossary` (PR #124)

`CONTEXT.md`'s vocabulary — which decision 6 relies on and which this plan's
prerequisite note points at — is now **mechanically checked**. Every term
carries a `<!-- binds: verb:target -->` comment resolved by importing or calling
what it names, and **a term with no binding is itself a problem**.

**This changes one concrete step of the build.** `Scrape Result` currently binds
`dataclass:!src.apify_client.ScrapeResult` — an inverted assertion that the name
does **not** resolve, which is what let the concept be named honestly while
undecided. **The day decision 3 lands, that check FAILS**, deliberately: the
build must flip the binding to `dataclass:src.apify_client.ScrapeResult` and
rewrite the entry's "DESIGNED, NOT BUILT" paragraph in the same commit. That is
the ratchet working, not a regression. Do not "fix" it by deleting the binding.

### P89 — `scrape_probe` spend gate (PR #126)

Three things relevant to **decision 5** and **risk 3**:

1. **`scrape_probe.py` now HAS a spend gate** (`SCRAPE_PROBE_CONFIRM`). It had
   none: `budget_ok()` refuses only at the billing cap and fails open, and
   `PROBE_MODE` defaults to `"live"`, so a bare run spent. This makes it a
   **third adapter** at the gate seam, not a second.
2. **The gate-name disjointness assertion is now DERIVED**, extracted from each
   script's own source across all seven billed harnesses, plus an assertion that
   every one of them declares at least one gate. It used to compare two
   hardcoded literal sets — which could not see a rename and could not see a
   third script joining. **Risk 3's safety net is materially stronger than when
   this plan was written**, and the shared-body hazard it guards is unchanged.
3. **`COST_PER_POST_USD` moved to `scrape_probe.py`** (`keyword_yield` imports
   it; `measure_keyword_candidates` reads it through `keyword_yield`). Relevant
   to **decision 3**, which puts `usageTotalUsd` in the result: the per-post rate
   and the per-run billing fact now have one home each, and neither should get a
   second one while wiring the result up.

### Candidate 2 of the SECOND architecture review: make the spend gate a seam

Recorded in `docs/architecture_review_2026-08-13_claims_surface.md`. It belongs
**with this refactor**, not before it, and it does **not** contradict risk 3 —
read it carefully before assuming it does.

Risk 3 says *"spend gates stay at the call site; do not simplify a gate into the
shared body."* Candidate 2 moves the gate **further out**, not in: a `SpendGate`
module whose `require()` returns an opaque authorization that the shared
`run_pass` takes **as a parameter**. The shared body then cannot reach a billed
call without a caller-supplied token, which is risk 3's invariant enforced
structurally rather than by scanning `inspect.getsource(run_pass)` for four
literal tokens.

**Two adapters were a hypothetical seam; P89 made it three, so the seam is
real.** Seven if the Anthropic-side harnesses are included, which is a separate
question this plan should not settle.

**SETTLED 2026-08-13 — Brent, asked and confirmed: the registry lives in
`src/`.** Treat it like the eight decisions above — not open for
re-litigation. Build it as `src/spend_gate.py`.

*Rejected alternative:* a repo-root module, on the grounds that every consumer
is a root harness and it would match the existing `keyword_yield →
scrape_probe` import chain. Recorded so it is not re-proposed.

**Two consequences to carry into the build. Neither reopens the decision.**

- **Nothing under `src/` will import it, and that is expected.** Production
  does not spend through these harnesses, so `src/spend_gate.py` is a module in
  `src/` with no `src/` caller — the same shape as `src/surface_preflight.py`,
  which is CI-only and whose docstring makes its no-runtime-import rule
  explicit. **Do not add a `src/` caller to justify the location, and do not
  "fix" the absence of one.** If an assertion is wanted here it is the inverse
  of surface_preflight's: assert the runtime path does NOT import it.
- **Do not move `COST_PER_POST_USD` into the registry as a drive-by.**
  `scrape_probe` owns it as of P89 and sits at the bottom of the root-script
  chain. It is a vendor price, not a gate; it just got one home, and the
  pricing question belongs to candidate 6 of the second architecture review
  (`docs/architecture_review_2026-08-13_claims_surface.md`).

### Prerequisites, restated

The original note — *"PR #123 should merge first"* — is satisfied; #123 merged
2026-08-12. **Three further PRs now touch files this refactor edits** and were
open as of 2026-08-13: **#124** (P88, `tests_logic` + `run_suites`), **#126**
(P89, `scrape_probe` + `keyword_yield` + `tests_logic` + `run_suites`), and
**#90** (P77, `run_suites` + `tests_logic`). All three move the `tests_logic`
floor on the same line. **Rebase onto master after they land and RECOUNT the
floor from `grep -c '^PASS'` — do not add the deltas.** That rule already cost
this repo one wrong number, and P77's rebase on 2026-08-13 is the worked example.
