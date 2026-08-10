# Comment-generation defect register

**Opened:** 2026-07-30 · **Last updated:** 2026-08-10 · **Rubric:** v1.23 · **Verifier:** verifier_v8 (advisory)

Every entry carries an **ID**, a **classification**, a **triggering case** (or an
explicit *none found*), and a **fix**. Entries are tiered by whether the fix can
be **verified before it is proposed** — the constraint this register was built
under. Nothing is written up as *proposed* until its evidence exists.

## S1 — author weekly cap scoped to a single scoring run [2026-08-08]

**Classification:** scoring-stage mechanics defect (not a comment/verifier defect).

**Finding.** The author weekly cap (one eligible row per author per Mon–Sun
week of Post_Date) only ever grouped rows scored within the SAME run — it
never read anything already written to Scored Posts. Two posts by the same
author in the same calendar week, scraped on different days and therefore
scored in different runs, could both survive as eligible and both get
commented on, because neither run ever saw the other's row. Triggering case:
Krista Leh, Ed.D. — Queue_IDs 331 (Post_Date 2026-07-27) and 332 (Post_Date
2026-07-29), same Mon-anchored week (2026-07-27), both eligible, both posted
ET 2026-08-07.

**Fix.** `apply_weekly_cap` (`src/scoring.py`) now runs a second pass after
its existing within-batch resolution: any survivor whose (Author_Name,
calendar week) matches an already-written prior row is suppressed too,
score-blind — the prior row may already be public and cannot be un-posted, so
the newcomer always loses regardless of score. Full mechanics, the two
proxies it declares (exact-name author matching; an eligible prior row
consumes its week even if that row's comment never actually posted), and the
non-retroactivity statement all live in `apply_weekly_cap`'s own docstring —
this entry points at it rather than duplicating it.

**Not retroactive.** Existing same-week duplicates already in the sheet —
including the five other pending Krista Leh queue rows — are untouched by
this fix. Cleaning those up is a manual queue-state decision for a human, out
of scope for this patch.

---

## S2 — author weekly cap keyed by exact display name [2026-08-09]

**Classification:** scoring-stage mechanics defect (not a comment/verifier defect).

**Finding.** S1/P78's cross-run author key was exact string equality on
`Author_Name`. The same person can post under two different display names —
the live queue held both "Cheree C. R." and "Cheree R.", both
`linkedin.com/in/chereeraymsed` — and the cap never saw them as the same
author, so both weeks' worth of eligible rows could survive and both get
commented on.

**Fix.** `_author_key` (`src/scoring.py`) replaces the raw-`Author_Name` key
used by both `apply_weekly_cap` and `_load_prior_author_weeks`. It parses the
LinkedIn handle out of `Author_LI_URL` (the `/in/<handle>` segment,
normalized) and uses that as the primary identity, prefixed `li:`; when no
handle is parseable it falls back to `name:<Author_Name>`, preserving P78's
old behavior for that case. Full mechanics, what this fixes in both
directions (the Cheree collision, and the reverse case of two different
people sharing a display name no longer false-positive colliding), and what
it still misses (a changed vanity URL; a person with a handle on one row and
none on another) all live in `_author_key`'s own docstring — this entry
points at it rather than duplicating it.

**Not retroactive.** Existing same-week duplicate rows already in the sheet
are untouched by this fix, same as S1.

---

## S3 — the ICP headline proxy read Texas ISDs as regional agencies [2026-08-10]

**Classification:** measurement-instrument defect (not a comment or scoring
defect). Nothing it produced ever reached a live comment — but it is the
instrument used to decide *where to scrape next*, so a wrong reading spends
Apify budget on the wrong population.

**Finding.** `TIER_14` in `calibrate_icp_proxy.py` matched `\bISD\b` to
identify the F1=14 "regional service agency" tier. The acronym is ambiguous
and the ambiguity is geographic: in Michigan and Ohio it expands to
**Intermediate** School District (genuinely F1=14), in Texas to **Independent**
School District — an ordinary local district, F1=20 for its leadership and
F1=0 for its teachers. A word boundary cannot separate them, and the file's
existing acronym-care comment (about `IU`/`ESC`/`ESD` boundaries) shows the
discipline being applied one level too shallow.

**Measured 2026-08-10** against all 1,620 `Scored Posts` headlines. Of 15 raw
`TIER_14` matches:

| Rows | What they actually are |
|---|---|
| 7 | Texas **independent** districts — Amarillo, Alamo Heights, Austin, Fort Bend (x2), Fort Worth, Houston ISD |
| 4 | Genuine regional agencies — Tuscarora Intermediate Unit 11, First District RESA (x2), Region 4 ESC |
| 4 | One independent Wilson Dyslexia Therapist whose headline merely *names* Bucks County Intermediate Unit |

~47% contamination on the tier. `scrape_probe.py` imports `tier_of` and keys
`RATES` off these tier names, so an arm heavy in Texas districts would have
been ranked as though it had found regional agencies — the same class of error
as the code-69 industry mistake the probe was built to detect.

**Fix.** Bare `\bISD\b` no longer establishes the tier. It counts only
alongside an explicit `intermediate` in the same headline; ambiguous headlines
take the safe branch and fall through to the role-based tiers, where a Texas
superintendent still lands on `TIER_20` (checked first) and a Texas
instructional coach on `TIER_4_7`. Exceptions default closed, per project
instructions.

**Stated as a proxy, with its boundary.** The module docstring now carries a
`WHAT THE F1~14 TIER KNOWINGLY MISSES` section naming both losses: a genuine
intermediate district that never spells the word out (`Char-Em ISD`, `Kent
ISD`) is no longer claimed, and a headline that merely *mentions* an agency
still matches — the therapist rows above, which the proxy cannot distinguish
from employment because it reads affiliation off a substring. Both misses push
toward *not* claiming the tier, the only direction that cannot inflate an
arm's rank. The two named districts are pinned as `ISD PROXY BOUNDARY` tests,
not left in prose: a boundary asserted only in prose is not tested until
something discriminates it.

**`NO_SIGNAL_TIERS` — F1~14 stays flagged, and the remeasurement settled it.**
Its n had grown 2 → 13 as the sheet grew, within sight of the 15 threshold. But
the count was contaminated, not informative. Under the fixed regex the tier
**measures n=8** — still under 15 — and 4 of those 8 are the therapist rows, so
the honest count of genuine regional agencies is **4**, exactly as predicted
before the run. A rising denominator is not rising signal: un-flagging on the
raw 13 would have promoted a bucket that was 5/13 Texas districts to a decision
input. Revisit only when the *corrected* n reaches 15.

**Remeasured, and the fix is confirmed live.** Run `31404184535`
(`calibrate-icp-proxy.yml`, free — no billable key in that job's env) against
all 1,620 rows under the fixed regex, paired against run `31401515482` on
`master` earlier the same day: same sheet, same hour, **only the regex
differs**, which makes it a controlled before/after rather than a re-derivation.

| Tier | old regex | fixed | Δ |
|---|---|---|---|
| **F1~14 regional agency** | 4/13 = 30.8% | **4/8 = 50.0%** | −5 rows, **0 eligible lost** |
| unmatched | 80/782 | 80/786 | +4 rows, 0 eligible gained |
| consultant/PD | 154/591 | 154/592 | +1 row, 0 eligible gained |
| every other tier | — | byte-identical | — |

All five displaced rows were **ineligible**. That is the finding: the Texas
districts were noise diluting the tier, not conversions being reassigned. The
residual n=8 is exactly the composition predicted before the run — 4 genuine
agencies plus the 4 therapist rows — so `NO_SIGNAL` stands on a measurement now
rather than on an estimate.

**Correction to this entry's first draft: five rows moved, not seven.** The
seven Texas districts are seven *raw regex matches*; only five were *assigned*
to F1~14, because `tier_of` checks `TIER_20` first and two of them carry
leadership titles that claim them earlier. Both numbers are correct and they
count different things — 15 raw matches, 13 tier assignments. Conflating a
match count with an assignment count is an error this repo has published
before (the "187 − 26 = 156" arithmetic in `scrape_probe.classify`'s
docstring), which is why it is written down rather than quietly fixed.

**`RATES` remeasured, whole-table.** The old table was 488 rows from
2026-07-27; it is now the 1,620-row measurement. **Two changes are mixed in it
and only one is S3** — the row count grew 488 → 1,620 between measurements, and
that, not the regex, moved almost every number (F1~20 US 0.704 → 0.529,
unmatched US 0.337 → 0.183). Do not read the new table as the effect of this
fix; the fix's effect is the controlled pair above. Consequence recorded at the
table: predicted-eligible figures are now on a different rate table than every
arm on `CACHED_ARMS`, so a new prediction is **not** comparable to A/B/D/F/G/H's
recorded numbers — their *counts* still are, being counted facts rather than
derived ones.

**Verification.** +28 tests in `tests_logic.py` (floor 1209 → 1237); `tier_of`
had never been executed by any suite. Mutation-verified with four mutants,
each diffed against a pre-mutation **backup** rather than against HEAD.
Re-adding bare `\bISD\b` kills 10 named tests. That mutant reported a false
SURVIVED on its first run — the mutated regex was unbalanced, `re.compile`
raised at import, and the suite died before printing any `FAIL`. The diff is
what caught it, which is the whole reason the project instructions require one.

---

## V2 — the run-level flag rate is not a quality signal [2026-08-02]

**Classification:** measurement defect, not a comment defect.

**Finding.** Across three live batches the verifier flagged 88%, 100% and 94% of
comments for run-level wording reuse, tripping B1 every time. Two patches were
raised against the generator on that evidence (P73 value-proposition repeat,
P74 thesis vocabulary). **Brent then read the 17 comments of run `30763154847`
— the 94% batch — and judged them fine.**

**What that means.** The flag rate measures similarity BETWEEN SIBLINGS. Nobody
had asked the only question that matters: would a reader of one comment, under
one post, notice anything? The answer is no. Each comment is read alone, by one
author, on one post. Sibling similarity is invisible to every actual reader.

**Consequence for B1.** P71 re-aimed the breaker from kill rate to flag rate and
kept `verifier_kill_rate_breaker = 0.40` unchanged — "same threshold... only the
signal changed." A threshold calibrated for "fraction of comments bad enough to
destroy" does not transfer to "fraction sharing phrasing." Measured baseline is
~90%, so the breaker fires on every batch this system can produce. That is the
identical defect P71 named in the old B1, inverted: one could never fire, this
one can never stay silent.

**Standing instruction.** A B1 trip is not by itself evidence of a generation
problem. Before raising any patch against the generator on a B1 trip, check
whether a human has read the batch. If the comments read fine, the finding is
about the threshold.

**RESOLVED 2026-08-02 [Brent's decision]: B1 is demoted to a reported metric with no latch.** `verifier.run()` still computes the flag rate, still writes the per-comment detail to Run_Log, and prints a louder note when the rate is above `verifier_kill_rate_breaker` — which is retained as a *reporting line*, not a trigger, and deliberately not deleted from Config (an orphaned key falls back to the code default silently, which is how `verifier_version` sat at v5 through the v6 bump).

**Say the consequence plainly: there is now no automated signal meaning "the comments have gone bad."** None was ever validated against a human judgment, and the one time a human judged, the signal was wrong. Batch quality is a retrospective human read. That is the posture Derek asked for at P71 — *"manual review is a way to improve the rules"* — not a gap left by accident. B4 (regeneration exhaustion) and B2 (consecutive post failures) still latch; they measure mechanics, not meaning.

**Not a reason to revert P73/P74.** Both do what they claim and both increase
variety, which is defensible on its own terms. They are simply not fixes for a
defect that was never demonstrated.

---

## The organizing principle

> **The model enforces the rules. The verifier double-checks that it got it right.**

That is the test this register applies, and applying it reorders most of what
follows.

> **[P71, 2026-08-02] That principle was FOLLOWED THROUGH, and it changed the
> answer.** Applying it honestly showed the verifier was not double-checking
> seven of its eight rules — it was the *second* enforcement of rules the
> generator already had, and being kill-only it destroyed comments rather than
> surfacing rule defects. Those seven were cut. **The verifier can no longer
> reject anything.** Read **V1 at the foot of this file before acting on the
> central-finding table below**, which describes the pre-P71 pipeline and is
> kept as the record of how the change was reasoned to, not as current state. A rule the verifier tests but the generator was never clearly told is
not being double-checked — the verifier is the *first* place it is stated, which
makes it the primary enforcement by default. That inversion is the defect, not
the rules themselves.

---

## The central finding — generator/verifier parity

*[SUPERSEDED at P71 — the verifier now applies ONE test. Retained because the
parity analysis below is what justified removing the other seven; the counts and
line numbers are as of 2026-07-30.]*

The verifier applies **eight tests** (`prompts/verifier_system.md:20-84`). The
generation prompt's salient hard-rules block (`generation_system.md:3-25`) is
where a rule reliably lands; everything else reaches the model only through the
97,606-char rubric embed, of which **~42% is provenance** rather than
instruction.

| # | Verifier test | In the generator's hard-rules block? |
|---|---|---|
| 1 | Pitch guard (P51) | **Yes** — `:6` |
| 2 | P52 Hormozi five-part | **Yes** — `:8` |
| 3 | Teacher-uniformity (P40/P49) | **No** |
| 4 | Say-it-out-loud anchors (P35.4) | **No** |
| 5 | Milestone (P30/P53) | **Partial** — `:7` names the P42/P48 register scan, but not the warm open, the arguable forward line, or the banned filler closers |
| 6 | Opener structure (P39/P47) | **No** |
| 7 | Run-level reads (P55) | **Not applicable — see below** |
| 8 | Closers, eight families | **Yes** — `:9-23`, extensively |

The rubric diagnoses the mechanism against itself at `:25`: a rule that "stayed
buried in the ~400-line rubric embed, where **instruction dilution** loses it."

**The asymmetry is the tell.** The rules that *were* promoted into the salient
block — closers, frame reuse, sentence mechanics — are exactly the ones with
recent production failures. The promotion mechanism works. It has only ever been
applied **reactively, one incident at a time**, never systematically against the
verifier's own test set.

### Correction to the first draft of this finding: test 7 does not belong to the generator

An earlier framing counted test 7 among the rules to promote. That is wrong, and
the reason is structural rather than editorial.

Test 7 is a **run-level** test: *"you see the whole batch … reject only
near-identical wording across comments."* The generator physically cannot apply
it. `generation_system.md:5` (the P46 whitelist) gives it **one post at a time**
and nothing else; it never sees its siblings. Promoting the rule into its prompt
would produce an instruction it has no information to satisfy.

Test 7's correct enforcement locus is **code + verifier**:
`check_closer_novelty` (enforcing, scaffold census) and `check_semantic_novelty`
(report-only, frame check) run across the batch, and the verifier judges what
they cannot.

So the accurate shape of the gap is **three tests absent (3, 4, 6), one partial
(5), one correctly verifier-side (7)** — not "four and a half missing." The
target state is *nothing is verifier-only that the generator could have owned*,
which is narrower and more defensible than *nothing is verifier-only*.

### Three contradictions that make parity worse

| ID | Contradiction |
|---|---|
| **B3** | The generator is told **both things about closers**. `generation_system.md:20` — "Many comments should end with NO question at all." `rubric:166` (P55 starter pattern) — "close with a question." `rubric:485` — "Every closer is a genuine Alex question." The verifier judges by the P59 side (`verifier_system.md:54`). The generator is set up to fail. |
| **B8** | **Generator and verifier work from different rule sets.** `rubric:457` (P50) states the verification pass receives "the finished comments, **the Step 4 checklists**, and the P35.4 anchors." `src/verifier.py:41-48` sends `verifier_system.md` and numbered comments only — the Step 4 checklist (`rubric:459-492`) is **never transmitted**. Under "model enforces, verifier double-checks," they must be checking the same list. |
| **B1** | **The verifier contradicts itself.** `verifier_system.md:78` uses a frame as a **PASS anchor** that `:84`, six lines later, calls a template to **Reject on repetition grounds**. |

---

## Tier 1 — Generator/verifier parity

**Classification:** rule-surface defect, Class 3 (can change output).
**Status: PROPOSED, NOT VERIFIED.** No Tier 1 item may ship on this basis alone.

**Fix:** promote tests 3, 4 and 6 — and the missing half of 5 — into the
generation prompt's hard-rules block, and resolve B3 so the generator is told
one thing about closers.

**How it becomes verifiable.** `test_stem_ablation.py` calls `_send()` directly,
writes only to the `Stem_Ablation` tab, and never touches the queue,
`Scored Posts`, or `generation_enabled`. It is the harness that validated P61. A
generation-prompt change can be A/B'd against the same 20 posts for **~$1.40**
with no production impact and nothing un-paused.

Measured on metrics already built: `check_comment` pass rate, `visibility_frame`
tiers, `cross_comment_sentence_sim`, closer-family spread.

**Prediction, stated before running:** promoting the three tests raises
first-pass mechanical pass rate and does **not** reduce family spread. If spread
collapses, the promotion is over-constraining and gets reverted.

> **Not runnable in the current environment.** No `ANTHROPIC_API_KEY` is present.
> This must run through the existing `stem-ablation.yml` Actions workflow, which
> holds the secret — a real spend requiring explicit sign-off.

### B1 — the verifier's self-contradicting anchor

- **Classification:** verifier-prompt defect. Treat as a rubric change.
- **Triggering case:** six near-identical family-3 closers shipped in one batch,
  2026-07-26 — *"That feels less like a TRAINING problem and more like an
  IMPLEMENTATION one"* / *"That reads less like a COACHING problem and more like
  a VISIBILITY one"* (`rubric:28`, `:291`). That frame is `verifier_system.md:78`'s
  PASS anchor and `calibrate_verifier.py:375` (row 14) expects Approve on it.
- **Secondary evidence:** `rubric-patcher/SKILL.md` records row 14 flipping
  **9 Approve / 1 Reject** in a K=10 stability sweep, attributed to sampling
  noise. A prompt that holds one frame up as both PASS anchor and Reject
  template is a better explanation than noise, and it is testable for cents.
- **Fix:** resolve the anchor so the frame is not simultaneously exemplary and
  banned. Ship together with the `:11` correction below as **one v5 → v6 bump,
  one recalibration** — two bumps would mean two billed calibration runs and two
  baselines.
- **Sequencing:** do it while Stage 4 is paused, when a bad verifier cannot
  reach production.
- **Status:** PROPOSED, NOT VERIFIED. Needs `calibrate_verifier.py --stability 10`
  before and after against the 18/18 baseline (run `30181185754`).

### C2b — "already checked before you" is false for eight terms

- **Classification:** verifier-prompt defect (false claim about code).
- **Triggering case:** none found as a shipped comment — but the claim is
  verifiable as false by inspection, which is a different evidentiary standard
  than a speculative rule. `verifier_system.md:11` tells the verifier that
  "listed banned vocabulary" was "enforced in code … do not re-litigate those."
  `BANNED_VOCAB` holds **11 words**; the rubric table (`:404-419`) has ~20
  entries. Not enforced anywhere: `automaticity`, `fidelity`, `diagnostic`,
  `variable`, `construct`, `assumptions`, `edge case`, `framework`.
- **Why it matters:** the instruction actively discourages the only surface that
  *does* judge them.
- **Fix:** correct the claim to name what code actually enforces. Bundle into the
  v5 → v6 bump.

---

## Tier 2 — Code narrowness · **VERIFIED, SHIPPED**

Each fixed red-first: the test was written and shown failing before the regex
moved. Reverting either regex fails its own test. These are the *deterministic
floor* under the generator, not a replacement for it.

### C7a — `\bmodel\b` fired on "role model" · **FIXED** (commit `11e5e90`)

- **Classification:** code false positive.
- **Triggering case:** *none found in production.* Found by reading
  `mechanical_checks.py:108` against Hard Rule 3. Recorded as inspection-sourced,
  not incident-sourced.
- **Red:** `FAIL role model praise is not the banned word 'model' [banned word "model" (use "approach")]`
- **Green:** `PASS role model praise is not the banned word 'model'`
- **Fix:** exclude the `role model` / `role-model` and `model classroom` /
  `model school` compounds. Strictly **fewer** fires; no new construction banned.
- **Verified:** "That model of instruction…" and "An MTSS model…" still fail.

### C7b — repair prompt grants a mirror exception the rubric does not · **FIXED**

- **Classification:** prompt-vs-rubric drift. **NOT a code defect** — this
  corrects the original diagnosis.
- **Detail:** "model" is **absent** from the rubric's banned-vocabulary table
  (`:404-419`). It lives in Hard Rule 3 (`:600`, "Never use 'model' — use
  'approach' if needed") and the Step 4 checklist (`:548`). The mirror exception
  is a footnote scoped to *that table*, so "model" sits outside it **by
  structural position** — and the code having no mirror escape for it is
  therefore *correct*.
  `repair_system.md:10` disagreed: *"Banned vocabulary unless it mirrors the
  post's own wording: … and 'model' (use 'approach')"* — the trailing `and`
  pulled "model" inside the exception clause, extending it to a term the rubric
  never granted it to.
- **Re-measured 2026-08-01.** Structural claim verified mechanically against
  `rubrics/comment_rubric_v1_17.md`: the banned-vocab table has **14 rows** and
  `"model" as a table row: False`. C7b was right.
- **Triggering case:** probe run `30705011872`. A comment on Katelyn Leitner's
  post about the 5E **model** mirrored the author's own term and was killed by
  the ban. This is what the exception *would* have permitted — it is a real
  cost, not a hypothetical one, and it is why the question below goes to Derek
  rather than being settled in code.
- **Fix, applied:**
  1. `prompts/repair_system.md:10` split into two bullets — the mirror-exception
     list no longer contains "model", which now has its own unconditional line
     citing Hard Rule 3 and stating explicitly that the exception does not reach
     it.
  2. `src/mechanical_checks.py` — the mirror escape briefly added to
     `_model_banned()` on 2026-08-01 (commit `26d9765`, "C7 defect 1") is
     **reverted**. `_model_banned()` now takes no `mirrored` argument at all, so
     the absence of an escape is structural rather than an omission a future
     edit can quietly restore. The *verb* escape (`MODEL_VERB_PRECEDER_RE`,
     "C7 defect 2") **stands** — Hard Rule 3 bans a noun, and firing on "a coach
     can model an intervention" is over-application of the rule, not the rule.
  3. `tests_logic.py` — the C7 defect-1 GREEN assertion is **inverted**:
     mirrored "model" is now asserted to still FAIL. A contrast pin was added
     showing the mirror escape still works for "mechanism", a word that *is* in
     the table, so the assertion is about Hard Rule 3's scope and not a broken
     mirror mechanism. Mutation-verified: reinstating the escape fails three
     tests.
- **Process note.** The original C7 diagnosis overrode C7b's documented,
  correct position without re-checking it. The register was the artifact that
  caught it. Read the register entry before contradicting one.
- **ANSWERED YES, 2026-08-01 — shipped as rubric P70 (v1.17 → v1.18).** The open
  question was *should Hard Rule 3 carry a mirror exception?* The account owner
  said yes, so the change went into the rubric first and the code followed, in
  that order. Hard Rule 3 now carries the exception in the rubric's own words,
  and `_model_banned()` takes `mirrored` again — this time licensed by rubric
  text rather than by an assumption in a module comment.
- **The objection was not waved through; it was built into the design.** The
  argument against was that "model" is the researcher-register word the
  generator reaches for anyway, so it is the one whose false mirror declaration
  is both most tempting and least detectable. P70's answer: **the mirror
  exception is now evidence-bound for every term.** A declaration is honored
  only where the post demonstrably uses the word — checked in code against
  `Post_Text`, which `src/generation.py` has in scope and now passes. That
  closes a hole that pre-dates this entry: until P70 *every* mirror
  declaration, for every banned word, was taken purely on trust.
- **The triggering case was never verified, and P70 is built so it does not
  need to be.** Run `30705011872` logged neither the declarations nor the post
  text, and the post is behind LinkedIn's login wall, so whether Katelyn
  Leitner's post actually contains "model" **cannot be established from the
  record**. Under P70 that comment is honored if and only if it really does —
  decided at run time from the post, not assumed now. The audit gap is closed
  separately: `probe_generation.py` gained `Mirrored_Terms_Declared`,
  `Mirror_Terms_Evidenced` and `Mirror_Terms_Unevidenced`, so the next
  investigation of this class has the fact this one lacked.
- **Second process note, from the mutation pass.** The proxy boundary the
  rubric asserts — a post saying *efficient* must not license *efficacy* —
  was written into the patch entry before anything tested it, and a
  stem-matching mutant survived the entire suite. Asserting a boundary in
  prose is not testing it.

### C8 — `WE_OUR_PITCH_RE` missed "our work" · **FIXED** (commit `11e5e90`)

- **Classification:** prompt-vs-code drift; code behind its own repair prompt.
- **Triggering case:** `repair_system.md:10` states the guard as *"we help, our
  work, we partner, …"* — naming **our work**, which the regex never matched.
  Prompt and gate disagreed about the constraint set. (The 2026-07-28 ablation's
  two pitch-guard breaches are evidence the regex *fires*, not that it missed
  this; the gap is structural.)
- **Red:** `FAIL pitch guard: 'our work' (the repair-prompt-named construction) fails`
- **Green:** `PASS pitch guard: 'our work' (the repair-prompt-named construction) fails`
- **Fix and the trap in it:** adding `work` to the shared alternation would make
  bare **"we work"** match, and inclusive first-person-plural about the
  profession is legitimate — *"We work in a system that rewards visible effort
  over durable change"* is not vendor framing. The alternation is therefore
  **split**: the `we`-branch verb list is untouched and `work` is added to the
  `our`-branch alone. A test pins the inclusive case as **passing** so a future
  widening cannot quietly take it.
- **Rejected:** adding `our approach` — the rubric tells the generator to use
  "approach" as the replacement for "model", so banning the possessive form
  invites the two rules to fight.
- **Transcript note:** the phrasing *"our work with districts"* does **not**
  demonstrate this bug. It already failed, because `our` followed by the existing
  `work with` alternative matches coincidentally. The red test uses *"Our work in
  this space…"*, which isolates the real gap. Recorded because an earlier spec
  proposed the wrong sentence and a less careful pass would have reported a false
  red.

### C9 — sycophant opener: **NOT a free offline fix.** Deliberately not shipped.

- **Classification:** rubric-vs-implementation scope, not drift.
- **Detail:** the rubric says "any variant" (`:515`) and "any sycophantic phrase"
  (`:466`). But `SYCOPHANT_OPENER_RE` and `repair_system.md:11` **agree with each
  other** on exactly five openers. Widening the regex alone would put code ahead
  of the repair prompt and manufacture the very drift C8 exists to fix.
- **Triggering case:** none found — no sycophantic opener is on record slipping
  past it.
- **Fix:** a four-surface decision (rubric + code + repair prompt + verifier), not
  a regex edit. **Deferred.** `"Excellent post."` currently passes.

### C2a — `framework`: half a table cell is enforced

- **Classification:** code/rubric parity gap, **plus a blind spot in the checker**.
- **Detail:** the rubric cell is `paradigm, framework (filler)`. **`paradigm` is in
  `BANNED_VOCAB`; `framework` is not.** The code took half a cell.
  Worse, `surface_preflight._extract_banned_words` excludes any
  parenthetical-qualified cell **wholesale**, so the preflight *structurally
  cannot* detect a split like this. This is not an oversight in the frozen
  baseline — it is a gap in the checker's design.
- **Triggering case:** none found.
- **Fix:** two candidates, both deferred pending a decision — (a) add `framework`
  so the cell is enforced consistently, or (b) teach the preflight to flag
  *partially* enforced cells. (b) is the more valuable, since it makes the whole
  class visible rather than this one instance. **Not shipped.**

### A4/B5 · A5/B6 · A9/B9 — surface residue

- **A4/B5:** `rubric:499` instructs the run summary to print "the rubric version
  used (**currently v1.6.2**)" against a v1.9 header. *Triggering case:* found
  live in a shipped surface (commit `71de56c`); the Project Dashboard was
  separately observed at v1.7/verifier_v4. **Live instruction, not annotation.**
- **A5/B6:** `rubric:78` describes Engage_Before as `SCRAPE_TIME + 48h`;
  `field_map.md:99` says `POST_DATE + 21 calendar days` (v1.2, 2026-07-19).
  *Triggering case:* none found — no comment defect traces to it. Rationale text
  that misdescribes the field its own check operates on.
- **A9/B9:** closer-family share stated as `~40%` (`rubric:352`) and `~35–40%`
  (`rubric:470`). Frozen in `KNOWN_SURFACE_PROBLEMS`.
- **Fix:** all three are rubric edits routed through `rubric-patcher`. **Not
  shipped here** — this register deliberately touched no rubric or prompt file.

---

## Tier 3 — Do not build

| ID | Rule | Enforced where |
|---|---|---|
| D9 | P35.3 nominalization-subject test (`rubric:432`) | nowhere |
| D10 | One-comma rule (`rubric:428`) | nowhere |
| D11 | P38 texture caps — fragments ≤30%, reader address ≤25%, binary framing ≤20% | nowhere |
| D12 | P47 run-level 60% rhythm (`rubric:378`) | nowhere |
| D13 | No-hook-in-1-of-5 (`rubric:161`) | nowhere |
| C11/C12 | The run-level halves of the above | nowhere |

**No triggering case exists for any of them**, after searching the patch log,
`docs/`, git history and every QID reference. These are real prose/code
asymmetries, verified by reading — but no observed failure attaches to any.

`rubric-patcher` Step 1 is explicit: a rule without a triggering case is
speculative, and *speculative rules are how the v1.5 territory ban happened* — it
took a full version reversal (P51) to undo. `rubric:551` already concedes the
texture caps "are proposals."

**Recommendation: do not add enforcement.** The correct fix is to stop the rubric
describing them as enforced — a documentation defect *with* evidence, rather than
a behavioural defect *without*. Mark `[unenforced]` and leave as guidance.

One qualifier, for honesty: D12's underlying rule is **not** speculative. The
2026-07-13 batch measured ~84% subject-first openers against a 60% cap
(`rubric:21`), which is why P47 and P54 were written. What is speculative is that
the *missing code check* has caused a shipped defect since. The rule stays; the
enforcement does not get built on this evidence.

---

## Enforcement-locus annotation

**Status: designed, not applied.** Requires rubric edits via `rubric-patcher`.

Mark every rule site with exactly one of:

| Marker | Meaning |
|---|---|
| `[code]` | A real check in `src/mechanical_checks.py` fails the comment |
| `[generator]` | Stated in the generation prompt's hard-rules block |
| `[verifier-doublecheck]` | The verifier judges it |
| `[unenforced]` | Stated nowhere that acts on it |

Under the organizing principle, the target state is that **no rule is
`[verifier-doublecheck]` without a matching `[generator]`** — unless it is
structurally run-level like test 7, which the generator cannot see. Any other
verifier-only rule is a parity gap by definition, which makes the annotation a
**standing detector for Tier 1 regressions** rather than documentation.

It is also the claims-to-checks registry `surface_preflight` explicitly cannot
build today, so it closes **B10/C1** — `generation_system.md:21` tells the model
the scene imperative and the leading binary "are rejected in code" when **no such
check exists** (`WORTH_GERUND_CLOSER_RE` is the only closer-construction gate).
The verifier does cover them (`verifier_system.md:64-65`), so the claim is false,
not the coverage.

**Report-only checks must be marked as such, not as `[code]`:**
`check_semantic_novelty` (`SEMANTIC_CHECK_ENFORCING = False`),
`check_run_lengths` (P36), and the post-batch `check_closer_families` audit all
produce notes and block nothing.

---

## Deferred, with reasons

| Item | Why not now |
|---|---|
| Patch-log relocation out of the rubric | Class 3; needs its own A/B (`comment_construction_guide.md:79-81`) |
| D15 — ICP Playbooks unreachable | `P46_WHITELIST` carries no KB field and `generation_system.md:5` says "nothing else"; needs a design decision, not a patch |
| F4 — do families 2/4/8 ever get used | Needs a live batch under v1.9 |
| D8/D16 — the run summary P54 depends on | Mostly unproduced; P54's gate is unchecked by construction |
| The verifier's single-call backlog | `verifier.py:52-54` sends every pending comment in one call at `max_tokens=4000` and hard-requires an exact-length array. **Not a risk today** — the queue tail (Queue_IDs 169-199) is fully decided and nothing is pending. Becomes one if the pause runs long with generation on. |

---

## Evidence-quality note

Two batches carry most of this register's weight: **2026-07-13** (B4/C3/C6/D12/D16)
and **2026-07-26** (A10/A11/B1/B11/C5). If either is later found to have been
mischaracterised, a large fraction loses its footing.

This repo has already corrected two such claims in flight — `62e7832` (the
verifier *did* catch QID 148) and `fc00ccc` ("my own C6 commit replaced a true
statement with a false one"). Treat a triggering case cited from a patch-log
entry as a claim with a source, not as a measurement.

---

## V1 — the verifier duplicated seven of the eight rules it enforced · **RESOLVED at P71**

- **Classification:** enforcement-locus defect. Not a bug in any single surface —
  a rule stated correctly in two places, enforced twice, with the second
  enforcement destroying output.
- **Detail, measured 2026-08-02.** `prompts/verifier_system.md` (v6) carried
  eight tests. Seven were already stated in `prompts/generation_system.md`:
  pitch guard `:11`, P52 Hormozi `:14`, teacher uniformity `:53`, P35.4
  say-it-out-loud `:54`, milestone `:13`, opener structure `:55`, closer
  families `:34-50`. P62 had *promoted three of them into the generator* for
  exactly this reason and never removed the verifier's copy. Because the
  verifier was kill-only, a generator lapse on any of the seven was resolved by
  destroying the comment rather than by fixing the rule where it lives.
- **The eighth is not a duplicate, and that asymmetry is structural.** Run-level
  wording reuse cannot be moved into the generator: the P46 whitelist
  (`generation_system.md:5`) gives it one post per call, so it never sees two
  comments at once. P62 examined this and rejected promotion on that ground.
- **Triggering case.** Derek's founding complaint — the comments "look the same
  and feel the same, as if we're just repeating things like a robot" — has a
  measured form: the P60 six-frame batch of 2026-07-26, where *"That feels less
  like a TRAINING problem and more like an IMPLEMENTATION one"* recurred with the
  nouns swapped. Four different opening bigrams carried it, so
  `check_closer_novelty` could not see it, and `check_semantic_novelty` is
  report-only (`generation.py:332`). That defect has exactly one enforcement
  point in the whole pipeline, and it is the test P71 keeps.
- **Resolution (P71, rubric v1.18 → v1.19).** Verifier narrowed to that one
  test and made advisory: `Reviewer_Decision` is written `Approve`
  unconditionally from a named constant, never dereferenced from the model's
  response. B1 re-aimed from kill rate (structurally `0.0` forever, therefore
  unfireable) to flag rate, same threshold and latch — no comment is ever
  rejected, but a systemically templated batch still does not post.
  `Human_Review_Notes` appended as queue column AA, written by nothing in
  `src/`. `check_closer_family_names` inverted for the verifier surface: it now
  asserts the family list is ABSENT, because a reintroduced copy would be a
  fourth statement nothing compares — the QID 116 mechanism.
- **The cost, recorded because it is real and was accepted, not avoided.** Those
  seven meaning-level tests now have ONE enforcement locus: the generator's own
  compliance. Nothing downstream re-checks them. P50's founding finding is why
  that matters — v1.4 showed a generator judging its own drafts passing 7 of 7
  comments the human rejected. The mitigation is the human retrospective in
  column AA, not another automated pass. If comment quality degrades after
  un-pausing, **this is the first thing to look at**, and the register entry
  exists so that link is available without re-deriving it.
- **Posture change, owner's decision.** With auto-approve and generation on, no
  human sees a comment before it is public on Derek's personal account. Review
  is retrospective by design. Recommendation on record: re-enable at
  `daily_post_cap = 1-2` for the first week.
- **Calibration retired, not rebuilt.** `calibrate_verifier.py` refuses to run
  (exit 2, before any billed call). Acceptable *only* because this pass can no
  longer kill anything. **If Stage 4 is ever returned to kill-only, rebuild it
  first, not after.**
