# Session handoff — 2026-08-12, keyword expansion planning

**Written 2026-08-12 ~10:00 ET (14:00 UTC), at an account rotation.**
**Nothing was executed this session.** No config edited, no billed API call, no
merge, no workflow enabled. Everything below is planning and free measurement.

**Read first:** [`keyword_expansion_plan_2026-08-12.md`](keyword_expansion_plan_2026-08-12.md) — v2, the deliverable.
Then [`scrape_stage_guide.md`](scrape_stage_guide.md) as always.

---

## 1. THE URGENT THING — the pipeline is dry and is waiting on a human

**Measured 2026-08-12 09:57 ET (13:57 UTC)**, directly off
`Comment_Review_Queue`, all 400 rows, columns Q and U:

> **`Approve` + blank `Posted_Status` = 0.**
> Rows 258–401 (QIDs 257–400) are every one `Approve` and every one `Posted`.
> The only blanks are older `Reject` rows and the `Void_Diagnostic` block
> (rows 250–257).

The 83-row backlog measured 2026-08-06 has **fully drained**. Six days of
posting at ~25/day against arrivals that stopped on 08-11 consumed it.

| | |
|---|---|
| `daily-cycle` | **`disabled_manually`** — verified `gh workflow list --all`, 2026-08-12 |
| Last successful scrape | **Tue 08-11 06:55 ET (10:55 UTC)**, run `31484319955` |
| Poster | **still running** — Worker dispatching ~32 wakes/day, cap 25, nothing to select |
| Earliest known deadline | Scored Posts row 738, **2026-08-13** |

**Two actions were planned, agreed, and deliberately NOT taken because Brent
said he would say when to execute:**

1. `gh workflow enable daily-cycle` — **side-effectful: restarts a live
   pipeline that posts publicly**
2. One `postedLimitDate` run backdated to **Tue 08-11 06:55 ET (10:55 UTC)** to
   close the gap — **billed, ~$0.30–0.60**

**`24h` does not self-heal** (`src/apify_client.py:363`). Every hour the cycle
stays off is supply permanently lost.

**When it restarts, expect the scrape volume floor to fire** (issue #115
shape) — contaminated by the 08-05 `month`→`24h` change, will fire on normal
cycles until ~8 more roll through. **Do not widen
`SCRAPE_VOLUME_TRIP_FRACTION`.**

---

## 2. NEW MEASUREMENT — the Apify zero-run cost signature

**Measured 2026-08-12.** Reusable, free, and it changes how past studies read.

> **A zero-result single-keyword run costs exactly `usageTotalUsd == $0.00105`**
> ($0.001 zero-result charge + $0.00005 actor start). Productive runs read
> $0.00405 (1 post), $0.02005 (5), $0.20005 (50).

**No dataset fetch is needed, so retention never bites.** Run metadata goes back
to 2026-07-19; 236 runs total.

**First result — sampled 20 runs from the 08-11 study: ~25% zero rate at
concurrency 1.**

**Why that matters:** every prior candidate study ran one keyword per actor
call — `measure_keyword_candidates.run_pass()` calls `run_scrape([keyword])`, a
list of one, in a sequential loop (line 667). **So the entire "measured dead"
keyword corpus was collected at a ~25% zero rate, and a single zero is weak
evidence of death.** `LETRS training`, `#LETRS`, `#UFLI`, `Heggerty`,
`Acadience Reading`, `universal screener literacy` each read zero exactly once.
Arm S's *"15 strings, 1 post"* is partly draw loss.

**The honest limit:** $0.00105 proves *the run returned nothing*, not *why*. A
dead string and a lost draw are identical. **The free separator:** a keyword run
on two occasions, one $0.00105 and one not, is a *proven* draw loss.

Also saved to memory as `apify-zero-run-cost-signature`.

---

## 3. Other facts established this session, so they are not re-derived

- **"Concurrency" is not a client setting.** It is the **length of
  `searchQueries` in a single actor call** — `run_scrape()` sets
  `payload["searchQueries"] = queries` (`src/apify_client.py:477`) and
  production hands it all 18 at once. The actor parallelises internally.
- **`measure_keyword_candidates.py` cannot run a multi-query arm.** `run_pass()`
  takes one keyword. It is structurally the serial arm; it needs to accept a
  list before any concurrency ablation can run. The harness is otherwise right:
  honours `KEYWORD_CANDIDATES_QUERIES`, never writes to the sheet, two
  independent spend gates, statically enforced by `tests_logic.py`.
- **Patch 56/57 are ONE MERGE from live — not "documentation-only."**
  `src/scoring.py:36` loads `..._patched55.md` on **master** and
  `..._patched57.md` on this branch. It is a **code path change**; the merge
  deploys both patches instantly, with **neither owed rescore run.** The
  planning index's "documentation-only and NOT deployed" understates this.
- **Patch 9 caps the Patch 56 opening.** `rubric:148` — *"Content must be
  oriented toward US public K–12 practice… international school contexts…
  score ADJACENT (14) even when topic keywords match."* A GB author writing
  about UK schools clears Patch 56's geography gate and is **capped at F2 = 14**.
- **The `Personal announcement` auto-skip is conditional.** `rubric:70-71` —
  *"milestone, conference attendance **with no implementation angle**."* That
  qualifier is why the LETRS arm splits into lead and tail.
- **`contentType` can never exclude job posts.** `[PRIMARY — vendor, Apify issue
  tracker]` HarvestAPI stated six months ago that the filter mirrors LinkedIn's
  own search page, which has no exclusion option; *"I'm going to look into it"*
  was never resolved. **Job-post filtering must happen downstream or in
  `map_record`, permanently.** This closes §4.14.

---

## 4. Corrections I made to my own work mid-session — carried forward

Recorded because they are the reason v2 differs from v1, per this project's
standing practice.

1. **v1 costed Patch 56 sizing at $0.00. It is not free.** Patch 56 is not live,
   so its effect cannot be read off already-scored rows. A free read counts
   CA/GB/AU rows; it cannot say how they would score under a rubric that has
   never run. Sizing needs a rescore.
2. **v1 gated the candidate sweep behind three cycles it does not need.** The
   §3a three-cycle rule governs **shipping** a string, not **measuring** one.
   The candidate harness is independent of the daily cycle and carries its own
   CONTROLs.
3. **v1 treated added keywords as purely additive**, citing the 15.3%
   cross-keyword overlap figure. That figure says nothing about concurrency.
   Adding strings **may be subtractive**.
4. **v1 assumed the backlog was draining.** It had already drained.
5. **v1 excluded `LETRS training` / `#LETRS` as "measured dead."** Not
   defensible at a ~25% serial zero rate.
6. **v1's proposed ablation arms (6/3/1) measured a region we never operate
   in.** Production runs 18; the proposal is 24.

---

## 5. Where the plan stands — decisions already made with Brent

All confirmed during a grilling pass. **Do not re-litigate these.**

| Decision | Outcome |
|---|---|
| Step 0 (re-enable + catch-up) | **Split out, immediate, unblocked** — awaiting Brent's go |
| Free serial baseline | **Inserted as Step 1**, ahead of the billed ablation |
| Concurrency ablation | **Kept, arms retargeted to 18 vs 24** (was 6/3/1) |
| LETRS arm | **Restructured lead/tail, six strings** — leads `Bridge to Practice` + `LETRS cohort`; retests `LETRS training` + `#LETRS`; tail `LETRS Volume 2` + `LETRS facilitator` with **mandatory post-text reading** |
| Patch 56 vs sweep confound | **Option C — score the same posts under BOTH `patched55` and `patched57`.** Doubles as the CONTROL arm |
| Merge timing | **Hold the Patch 56/57 merge until the sweep has run** |

**Cost to decide: ~$4.50 one-off.** Expected return, bounded honestly: **2–5
shippable strings worth a few eligible posts/week.** Prior sweeps returned 3
eligible from 26 strings. **This narrows the supply gap; it does not close it.**

---

## 6. Immediate next actions for whoever picks this up

1. **Ask Brent to green-light Step 0.** It is the only urgent item and the
   pipeline is producing nothing until it happens.
2. Then Step 1 — the free serial-baseline reconstruction (§2). Costs nothing and
   may resurrect a slice of the dead-keyword corpus.
3. Everything else is gated. See the plan's §3.

**Standing constraints that still apply:** all scrape-config edits route through
`rubric-patcher`; work in ET; run a CONTROL on any rescore (scoring flips ACTION
on 4 of 12 rows at identical input); `probe_generation.py` and
`test_stem_ablation.py` make live billed calls — never run them casually.
