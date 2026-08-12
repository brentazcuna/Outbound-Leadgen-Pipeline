# Keyword expansion plan — lane A, `harvestapi/linkedin-post-search`

**v2, revised 2026-08-12 after a full grilling pass. NOT executed. No config
edited, no billed call made, nothing merged.**

**Goal (Brent's, 2026-08-12):** get more *qualified* posts out of
`harvestapi/linkedin-post-search` by adding more keywords.

All times ET, UTC in parentheses. Every number is a **pointer to a measurement
with its own date** — re-read the source before quoting it.

**What changed from v1, and why.** Six findings overturned parts of v1. Each is
recorded where the error was made rather than summarised away:

- **The backlog is ZERO. The pipeline is dry.** v1 assumed it was draining. It
  has drained. This reorders the whole document — see §0.
- **v1's Step 2 was costed at $0.00 and is not free.** Patch 56 is not live, so
  its effect cannot be read off existing rows. See §3, Step 4.
- **The serial-arm zero rate is ~25%, not ~0.** Measured free from run
  metadata. This partially invalidates the "measured dead" keyword corpus. §2b.
- **v1 gated the candidate sweep behind three cycles it does not need.** The
  three-cycle rule governs *shipping*, not *measuring*. §3.
- **v1 treated "add keywords" as purely additive.** It may be subtractive. §3,
  Step 2.
- **Patch 56/57 are one merge from live, not "documentation-only."** §4.

---

## 0. THE PIPELINE IS DRY. This precedes everything.

**Measured 2026-08-12 09:57 ET (13:57 UTC)**, directly off
`Comment_Review_Queue`, all 400 rows, columns Q (`Reviewer_Decision`) and U
(`Posted_Status`):

| | |
|---|---|
| `Approve` + blank `Posted_Status` | **0** |
| Rows 258–401 (QIDs 257–400) | **every one `Approve`, every one `Posted`** |
| Remaining blanks | older `Reject` rows + the `Void_Diagnostic` block, rows 250–257 |
| Last successful scrape | **Tue 08-11 06:55 ET (10:55 UTC)**, run `31484319955` |
| `daily-cycle` | **`disabled_manually`** — verified via `gh workflow list --all`, 2026-08-12 |
| Poster | **still running**, Worker dispatching ~32 wakes/day, cap 25 |

**The 83-row backlog measured 2026-08-06 is gone.** Six days of posting at ~25/day
against arrivals that stopped entirely on 08-11 consumed it. The poster is awake,
dispatching, and has nothing to select from.

**Consequences:**

1. **Nothing else in this plan can be measured.** The ablation, the sweep and
   the rescores all characterise a system that has to be running.
2. **`24h` does not self-heal** (`src/apify_client.py:363`). Every hour the
   cycle stays off is supply permanently lost, on top of the gap already open
   since 08-11 06:55 ET.
3. **The case for the keyword work is now stronger than v1 argued.** Supply is
   not merely the binding constraint — with the backlog at zero it is the
   *only* constraint, and ~11 eligible/day is the ceiling on everything
   downstream.

### Step 0 — SPLIT OUT. Do this first, unblocked by every gate below.

| | Action | Cost | Side-effectful? |
|---|---|---|---|
| 0a | `gh workflow enable daily-cycle` | $0 | **Yes — restarts a live pipeline that posts publicly** |
| 0b | One `postedLimitDate` run backdated to **Tue 08-11 06:55 ET (10:55 UTC)** | ~$0.30–0.60 | **Yes — billed Apify** |
| 0c | Re-read the backlog after the first cycle lands | $0 | No |

**Both 0a and 0b await Brent's explicit go.** Neither is a decision this plan
makes.

**Expect the scrape volume floor to fire** (issue #115 shape). It is
contaminated by the 08-05 `month`→`24h` change and **will fire on normal cycles
until ~8 more roll through**. Do not widen `SCRAPE_VOLUME_TRIP_FRACTION`.

**Expiry note:** the earliest known deadline is Scored Posts row 738 at
**2026-08-13 — tomorrow**. With the backlog empty there is nothing to expire,
but new supply lands into a queue with no competition, so it should go out fast.

---

## 1. Reframing — "more keywords" is the third-best lever, and one lever died

| Lever | Cost | Status |
|---|---|---|
| **A. Recover the 6 dead live queries** | **$0.00** | 6 of 18 live queries returned nothing *after retry* on 08-11. **Downgraded** — see §2b; until concurrency is settled, `still_missing` measures the draw, not the query |
| **B. Exploit Patch 56's geography widening** | **NOT free** (v1 said $0.00) | Patch 56 is not live; sizing it requires a rescore. Folded into Step 4 |
| **C. Add new keyword strings** | ~$0.08/cycle each ≈ $2.40/month | The stated goal. **May be subtractive** — Step 2 settles it |

**Stated plainly:** the repo's measured verdict on lever C is discouraging.
`research_linkedin_post_sourcing_2026-08-11.md` §4.10 — *"query-string precision
has been tried in both directions and has produced at best a few eligible
posts/week."* The 08-11 sweep returned **3 eligible from 26 strings**.

This plan proceeds anyway because Brent asked, because §2a identifies a category
no sweep has touched, and because §2b now shows a chunk of that discouraging
verdict may itself be measurement artifact.

---

## 2. Where the remaining upside is

### 2a. Rank 1 — LETRS internals, restructured into a lead and a tail

The only category no prior sweep touched. **Six strings, not four** — the two
prior "dead" results ride along as retests (see §2b).

| Tier | String | Rationale | Auto-skip exposure |
|---|---|---|---|
| **LEAD** | **`Bridge to Practice`** | LETRS's own name for the between-sessions **classroom-application task**. Un-typeable by non-US-educators. Names implementation by definition | **Lowest** |
| **LEAD** | **`LETRS cohort`** | District-scale rollout structure, not a personal achievement. NC ran three statewide cohorts | **Low** |
| RETEST | `LETRS training` | **Reframed from "dead" to "one zero at ~25% serial."** §2b | — |
| RETEST | `#LETRS` | Same | — |
| TAIL | `LETRS Volume 2` | Progress marker — the milestone genre | **Highest.** "Starting Volume 2!" is a `Personal announcement` |
| TAIL | `LETRS facilitator` | Role string | Job postings auto-skip under Patch 51 |

**The auto-skip risk is real but conditional, and the exact wording is what makes
it conditional.** `rubrics/HuddleUp_Claude_Scoring_Prompt_v7_patched57.md:70-71`:

> `Personal announcement` — *"Birthday, award, milestone, conference attendance
> **with no implementation angle**"*

**"With no implementation angle" is load-bearing.** *"Just finished Unit 4! 🎉"*
auto-skips; the same post plus *"here's what I'm changing in small groups"* does
not. That is exactly why the lead strings are the bet: they name implementation
in the string itself.

**PRE-COMMITMENT: for the two TAIL strings, read the post text, not the counts.**
Both can return good volume and convert nothing — the `career pathways students`
trap (90% US, 100% sole-source, **0 eligible**). An aggregate would hide it.

### 2b. The "measured dead" corpus is partly artifact — measured free, 2026-08-12

**A zero-result single-keyword run has an exact cost signature:
`usageTotalUsd == $0.00105`** ($0.001 zero-result charge + $0.00005 actor start).
Productive runs read $0.00405 (1 post), $0.02005 (5), $0.20005 (50). **No dataset
needed, so retention never bites.**

Sampled from Apify run history, 2026-08-12 (236 runs total, oldest 2026-07-19 —
retention is not a constraint):

| Window | Zero-cost runs | Sampled |
|---|---|---|
| 08-11 05:19–06:48 | 2 | 10 |
| 08-11 06:49–07:04 | 3 | 10 |
| **Combined** | **5** | **20 — ~25%** |

**The serial arm is NOT clean.** Every prior candidate study ran one keyword per
actor call — `measure_keyword_candidates.run_pass()` calls
`run_scrape([keyword])`, a list of one, in a sequential loop (line 667). So the
whole measured-dead corpus was collected at ~25% zero rate.

**Consequence: a single zero is weak evidence of death.** `LETRS training`,
`#LETRS`, `#UFLI`, `Heggerty`, `Acadience Reading`, `universal screener literacy`
each read zero exactly once. Arm S's *"15 strings, 1 post"* is partly draw loss.

**The honest limit:** $0.00105 means *the run returned nothing*, not *why*. It
cannot separate a dead string from a lost draw. **The clean separator is still
free:** find keywords run on two occasions where one reads $0.00105 and the other
does not. Those are *proven* draw losses and give an unambiguous floor.

### 2c. Rank 2 — statutory *register*, not statute names

Arm S measured statute **names** at 1 post / 0 eligible. Dead. Never tested is
the register those statutes created:

- **`science of teaching reading`** — Texas's exact TEA term, distinct as a
  string from "science of reading". Largest trained K-3 corps in the country.
- **`science-based early literacy instruction`** — Wisconsin Act 20's exact
  statutory phrase.
- **`personal reading plan`** — Act 20's exact artefact, written for every
  at-risk K-3 student with 10-week parent updates. Distinct from the
  already-measured `individual reading plan` (arm S, 0 posts).

Single strings, no Boolean operators, US-anchoring structural rather than
probabilistic — the one property §4.10 says has ever worked.

### 2d. Rank 3 — implementation-stage language

`implementation fidelity`, `year two of implementation`, `curriculum rollout`,
`sustaining professional learning`. The last is Learning Forward's own standard
wording and is **the re-phrasing test for the dead live string**
`sustaining implementation schools`.

### 2e. Rank 4 — arms F and R, proposed 2026-08-11, never run

19 strings. Not duplicated here. If a sweep is funded, **run them alongside, not
instead of.** Arm R warning: role strings match job postings (Patch 51).

### 2f. Excluded

- **Bare product names that are ordinary words** — `Fundations` bare: 0 of 50
  eligible, three runs. Same shape: `Just Words`, `Boost Reading`,
  `Being a Reader`.
- **`Orton-Gillingham` bare** — hits `Non-US author` and private-school skip
  simultaneously.
- **Bare bill numbers** — repeat across 50 states.
- **Stacked Boolean.** LinkedIn caps operator count on logged-out search; failure
  is **silent truncation**, indistinguishable from the zero-return bug. **One
  operator maximum.**
- **`AND district` bolted onto candidates** — measured 1 for 6.
- **`contentType` as a job-post filter.** `[PRIMARY — vendor, Apify issue
  tracker]` HarvestAPI stated six months ago that the filter mirrors LinkedIn's
  own search page, which has **no exclusion option**; *"I'm going to look into
  it"* was never resolved. §4.14's read stands and this closes it — **job-post
  filtering must happen downstream or in `map_record`, permanently.**

### 2g. NOT covered anywhere — UK/CA/AU vocabulary

Patch 56 widens in-scope `AUTHOR_LOCATION` to `US`, `CA`, `GB`, `AU`. **Every
keyword document in this repo is US-only by construction.** The 08-12 research
doc's §10 actively rejects `synthetic phonics` and `phonics screening check`
*because they are England's vocabulary* — correct that morning, not correct that
afternoon.

**Not free upside.** Patch 9 (`rubric:148`): *"Content must be oriented toward US
public K–12 practice… **international school contexts**… score ADJACENT (14)
even when topic keywords match."* A GB author writing about UK schools clears
Patch 56's geography gate and is then **capped at F2 = 14**. Patch 56 admits
them; Patch 9 holds them down. **Size that ceiling before funding vocabulary
research** — Step 4 does it.

---

## 3. The sequence

**Step 0 is split out above and is not gated by any of this.**

### Step 1 — Free serial-baseline reconstruction. $0.00.

Extend §2b's sample to the full run history. For every single-keyword run in the
08-09 and 08-11 studies, read `usageTotalUsd` from the Apify run-list API and
count the $0.00105 signature. **No datasets, no billed call, retention-proof.**

Then join run inputs to keywords and find **keywords measured on two occasions
with one zero and one non-zero** — the proven-draw-loss floor.

**Output:** the serial-arm zero rate, and a list of "measured dead" strings that
are actually unproven. **This is the ablation's control arm, obtained free.**

### Step 2 — Concurrency ablation, retargeted to 18 vs 24. ~$2.00–2.50, billed.

**Why this is ahead of the sweep.** `[UNVERIFIED — Apify issue tracker,
harvestapi/linkedin-post-search, read 2026-08-12, vendor has not responded]` A
third-party user reproduced the zero-return bug and isolated a mechanism this
repo does not have: **a different query zeroes on each run, never the same one
twice, and the failure rate scales with concurrency** (~50% at 6 concurrent,
~33% at 3). Their zeroed queries logged `Total posts for this query: 0` while
returning hundreds minutes later — our signature exactly.

Two consequences, both load-bearing:

1. **If the casualty is random per run, `still_missing` across three cycles
   measures the draw, not the query.** v1's Step 1 would have produced an
   uninterpretable result and called it evidence.
2. **Adding keywords may be SUBTRACTIVE.** v1 costed new strings at ~$0.08/cycle
   and assumed they were purely additive on the strength of a 15.3%
   cross-keyword overlap figure — **which says nothing about concurrency.** If
   18 → 24 raises the zero rate on all 24, six new strings could cost more
   supply than they deliver. **The stated goal may not be achievable by the
   stated method, and ~$2.50 settles it.**

**Mechanism, established 2026-08-12:** "concurrency" is not a client setting. It
is **the length of `searchQueries` in a single actor call** —
`run_scrape()` sets `payload["searchQueries"] = queries`
(`src/apify_client.py:477`) and production hands it all 18 at once. The actor
parallelises internally.

**Arms retargeted from 6/3/1 to the region we actually operate in.** Production
runs at 18; the proposal is 24. A 1→6 gradient measures a region we will never
use.

| | |
|---|---|
| **Probe set** | 6 fixed queries with previously-measured stable counts — `#scienceofreading` (~43), `AI policy schools` (~50), `district professional learning` (92.0% US), `Fundations AND district` (37/75.7%/9), plus 2 of the six dead-after-retry queries |
| **Arms** | **carrier batch of 18** and **carrier batch of 24** (probe set padded with live queries), plus the **serial arm free from Step 1** |
| **Occasions** | **≥2 per arm, separated in time.** Non-negotiable — design rule 1; a within-run replicate cannot measure a per-run draw |
| **Window** | `24h`, matching production |
| **Read** | per-query `Total posts` from the **actor log**, not just the dataset — the field the third-party test used to prove the mislabelling |

**Gate:** the marginal cost per added string. Does 18 → 24 raise the zero rate on
the strings already there, on both occasions?

**Cost:** padding queries are billed, so expect the top of the range,
**~$2.00–2.50**.

**Instrument change required.** `measure_keyword_candidates.run_pass()` takes
**one keyword** and calls `run_scrape([keyword])` — it is structurally the serial
arm and **cannot produce the 18- or 24-batch arms.** It needs to accept a list.
Small change; must be made before this step can run. The workflow harness is
otherwise right (honours `KEYWORD_CANDIDATES_QUERIES`, never writes to the
sheet, two independent spend gates).

### Step 3 — Dead-query read. $0.00, 3 cycles, runs in parallel.

Read `missing` / `retry_counts` / `still_missing` from Run_Log
(`src/main.py:96-106`). **Record each cycle's dataset id — nothing in the repo
does, and a retried cycle has TWO datasets.**

**Unchanged in method, changed in what it can conclude.** Until Step 2 reports, a
query in `still_missing` across three cycles is **not a cut candidate — it is a
query that lost three draws.** Read the diagnostics anyway (free, and they
accumulate while Step 2 runs), but **no cut or reword is authorised on them
alone.**

One thing it can still settle immediately: if `Fundations AND district` appears
disproportionately in `missing`, that is **H5, the Boolean truncation cap**, and
it moves up — it is the only live multi-operator query.

### Step 4 — Candidate sweep, dual-rubric. ~$0.30–0.60 Apify + ~$1.20 Anthropic.

**Gated on Step 2** — if adding strings is subtractive, this step's premise is
gone.

**Not** gated on Step 3. v1 conflated two things: the three-cycle rule governs
**shipping** a string, not **measuring** one. The candidate harness runs its own
Apify calls against production's real scorer with production untouched by
construction, and carries **CONTROL queries inside the same run** — a better
baseline than a cross-instrument comparison to a different window.

Arms, ~17 strings:

| Arm | Strings |
|---|---|
| **L — LETRS** | LEAD: `Bridge to Practice`, `LETRS cohort` · RETEST: `LETRS training`, `#LETRS` · TAIL: `LETRS Volume 2`, `LETRS facilitator` |
| **T — statutory register** | `science of teaching reading`, `science-based early literacy instruction`, `personal reading plan` |
| **I — implementation stage** | `implementation fidelity`, `year two of implementation`, `curriculum rollout`, `sustaining professional learning` |
| **CONTROL** | `#scienceofreading` (~43), `AI policy schools` (~50) — **mandatory** |

**Score every returned post under BOTH rubrics — `patched55` and `patched57`.**
This collapses two owed pieces of work into one:

- The posts are paid for by the sweep regardless; scoring them twice roughly
  doubles only the Anthropic side (~+$0.60).
- It measures **Patch 56's effect on new supply**, on fresh rows rather than a
  stale corpus.
- **The same-rubric re-score doubles as the CONTROL arm** the ~16.7% flip rate
  demands — it falls out of the same pass.

**The catch, stated:** this sizes Patch 56 on *candidate-keyword* supply, not on
production's live 18. It measures direction, not exact blast radius. **The owed
Patch 56 rescore on the production corpus still has to happen** — it just stops
blocking this work.

**Design rules, each a mistake already paid for:**

1. **Repetition across runs separated in time.** Within-run replicates are
   correlated and detect nothing.
2. **Every arm carries the CONTROL.** Without it an actor zero-return and a real
   negative are indistinguishable.
3. **The scoring flip rate (~16.7%) is the error bar.** Smaller differences are
   not findings.
4. **Read the artifact, not the aggregate.** Quote `F1_Reason`/`F4_Reason` and
   post text — mandatory for the TAIL strings (§2a).
5. **Normalize window before subtracting.** Run at `24h`, matching production.
6. **Timestamp every measurement.**

**Gate to ship:** eligible posts, on **≥2 occasions separated in time**, with the
CONTROL firing on both. **Not** volume, **not** US share, **not** sole-source —
`career pathways students` had 90% US and 100% sole-source and 0 eligible.

### Step 5 — Ship. Through `rubric-patcher`, always.

Query list and `BASE_INPUT` are scrape config. **Not a drive-by edit.**

- **B7's ceiling is derived** from query count × `maxPosts` and self-adjusts —
  confirm it reads the `maxPosts` key.
- **Cost:** ~$0.08/cycle per string ≈ $2.40/month each.
- Update the P8x comment block in `src/apify_client.py` with the measurement,
  the rejected alternatives and the dates, matching P83/P84's form.

---

## 4. Patch 56/57 are ONE MERGE from live — not "documentation-only"

**Verified 2026-08-12:**

| | master (live) | branch `patches-56-57-…` |
|---|---|---|
| `src/scoring.py:36` | loads `..._patched55.md` | loads `..._patched57.md` |
| Patch 56 in that file | **absent** | present |

`scoring.py:36` is a **code path change.** Production runs US-only geography and
the private-school auto-skip *right now*, and **the moment this branch merges
both patches go live** — with neither owed rescore having run. The planning
index's *"documentation-only and NOT deployed"* understates this.

**Hold the merge until Step 4 has run**, so nothing moves under the instrument
mid-measurement. Step 4's dual-rubric design is what makes that hold cheap.

---

## 5. What this plan deliberately does NOT do

- **No keyword addition until the concurrency question is settled.** Adding
  strings is assumed additive on a 15.3% overlap measurement that does not speak
  to concurrency.
- **No query-list edit before Step 4's gate.** The three-cycle rule exists
  because P81 violated it and was wrong twice.
- **No cut of a dead query on `still_missing` alone** until Step 2 reports.
- **No `maxPosts` increase.** Measured not to bind, twice. ~3× headroom.
- **No new lane, no new actor.** Every alternative is CLOSED with measured
  reasons. Phase B is CLOSED — the population does not post.
- **No schedule or DST change.** Last in sequence; the index-lag question is
  unsettled.
- **No rubric change.** If candidates land at 43–44 that is an F1/F2 weighting
  question and **Derek's positioning call**.
- **No hashtag volume claims.** Unobtainable; feed login-walled, re-verified
  2026-08-12.

---

## 6. Cost

| Step | Apify | Anthropic |
|---|---|---|
| **0 — re-enable + catch-up (SPLIT OUT, urgent)** | **$0.30–0.60** | — |
| 1 — free serial baseline | $0.00 | — |
| 2 — concurrency ablation (18 vs 24) | $2.00–2.50 | — |
| 3 — dead-query read | $0.00 | — |
| 4 — dual-rubric sweep | $0.30–0.60 | ~$1.20 |
| 5 — ship 4–6 strings | +$0.08/cycle each ≈ $10–14/mo | — |

**Total to decide: ~$4.50 one-off.** Up from v1's $2.50, because the ablation is
new and the Patch 56 sizing turned out not to be free.

**Expected return, bounded honestly.** Prior sweeps returned 3 eligible from 26
strings. A realistic outcome is **2–5 shippable strings worth a few eligible
posts/week**. **This narrows the supply gap; it does not close it.**

**Two things could change that, and both are new in v2.** If Step 1 shows the
serial zero rate is high, a meaningful slice of the "measured dead" corpus is
alive and re-testable for almost nothing. If Step 2 shows batch size is
subtractive, the correct move may be **fewer queries per call**, not more
strings — which would be a supply gain from the opposite direction to the one
this plan was commissioned to explore.
