# Step 1 — serial-arm baseline reconstruction

**Measured 2026-08-12 ~11:00 ET (15:00 UTC). Cost: $0.00.** No Apify run started,
no dataset fetched, nothing written to the sheet. Sources are GitHub Actions logs
for the 08-09 and 08-11 keyword studies, plus Apify run-list metadata as an
independent check.

**REVISED 2026-08-12 ~11:40 ET (15:40 UTC), same session.** The first version of
this doc was overtaken within the hour by the 08-12 production cycle. The
correction is recorded in place rather than summarised away — see §3a. The
headline number moved **26.3% → 30.0%**.

**Headline: the serial-arm zero rate, conditional on the keyword being
demonstrably alive, is 30.0% (12 of 40 draws). Two independent designs agree.**

---

## 0. Two method notes, both reusable

**The cost signature was not needed here.** Last session established that a
zero-result run costs exactly `usageTotalUsd == $0.00105`. That is correct and I
re-confirmed it. **But for these studies it was redundant:**
`measure_keyword_candidates.py` and `keyword_yield.py` already print, per
keyword, in the Actions log:

```
--- [R2] 'instructional coaching implementation' ---
  returned 0 records  usd=0.00105
```

**The keyword→count join is already in the logs, free, with no Apify call at
all.** Use the log route for any study inside the 90-day Actions retention
window. The cost signature is the fallback for runs whose logs have aged out,
and for production cycles, which do not print per-query counts.

**Eligibility is `Total_Score >= 45`, not the `ACTION` label.**
`src/scoring.py:324` — *"ELEVEN rows with Total >= 45 — the only threshold that
decides anything — labelled Monitor or Skip instead of Usually Engage."* `ACTION`
is derived from the score and the two have a documented history of disagreeing
(the Patch 30 band-mismatch guard exists for it). **Read column I, not column J.**
Auto-skips write `Total_Score = 0` rather than overriding the label, so `>= 45`
excludes them for free.

---

## 1. Design A — paired replicate, 7 minutes apart

`keyword_yield.py`, same 15-keyword list, runs `31460673069` (05:08 UTC) and
`31461038868` (05:15 UTC), 2026-08-11.

| Keyword | 05:08 | 05:15 | Verdict |
|---|---|---|---|
| `#scienceofreading` | 43 | 43 | alive, stable |
| `MTSS literacy` | **0** | 6 | **proven draw loss** |
| `literacy implementation` | 26 | 26 | alive, stable |
| `phonics instruction` | **0** | 20 | **proven draw loss** |
| `#structuredliteracy` | **0** | 18 | **proven draw loss** |
| `classroom phonics instruction` | **0** | 8 | **proven draw loss** |
| `district literacy team` | **0** | 12 | **proven draw loss** |
| `elementary reading teacher` | **0** | **0** | **alive — proven externally, see §3a** |
| `chronic absenteeism district` | 5 | 5 | alive, stable |
| `school improvement plan` | 31 | **0** | **proven draw loss** (other direction) |
| `AI policy schools` | 50 | 50 | alive, stable |
| `MTSS implementation` | 5 | 5 | alive, stable |
| `dyslexia screening` | **0** | 1 | **proven draw loss** |
| `sustaining implementation schools` | 0 | 0 | unresolved |
| `teacher coaching cycles` | 7 | 7 | alive, stable |

**7 of 15 keywords proved to be draw losses inside a 7-minute window** on the
paired evidence alone; `elementary reading teacher` makes 8 once §3a is folded
in. The two runs' whole-list zero counts were 8/15 and 3/15 — same list, minutes
apart.

14 keywords proven alive. Zeros among them: 7 at 05:08, 2 at 05:15 →
**9 of 28 = 32.1%.**

**The direction is not one-way.** `school improvement plan` returned 31 on the
earlier run and 0 on the later one. This is not "the actor was warming up."

## 2. Design B — triplicate within a single run

`measure_keyword_candidates.py` arms R1/R2/R3 are the same keyword run three
times. Runs `31469998351` (07:41) and `31472464856` (08:16), 2026-08-11.

| Keyword | R1 | R2 | R3 |
|---|---|---|---|
| `career pathways students` | 50 | 50 | **0** |
| `professional development follow through` | 10 | 10 | 10 |
| `instructional coaching implementation` | 6 | **0** | 6 |
| `district professional learning` | **0** | 50 | 50 |
| `literacy coach interventionist` | 0 | 0 | 0 |
| `Title I reading intervention` | 0 | 0 | 0 |

4 keywords proven alive × 3 draws = 12; 3 zeros → **25.0%.**

**Combined across both designs: 12 of 40 = 30.0%.** Two different instruments,
different days, different keyword sets, bracketing the ~25% first sampled last
session.

---

## 3. What this resurrects

**Proven alive despite having read zero on at least one occasion** — every one of
these would have been recorded "measured dead" from a single-observation study:

`MTSS literacy` · `phonics instruction` · `#structuredliteracy` ·
`classroom phonics instruction` · `district literacy team` ·
`school improvement plan` · `dyslexia screening` · `elementary reading teacher` ·
`career pathways students` · `instructional coaching implementation` ·
`district professional learning` · `professional development follow through` ·
`Fundations` · `Fundations AND district` · `Really Great Reading` · `Heggerty` ·
`Right to Read Act` · `Ohio science of reading` · `Texas Reading Academies`

### 3a. CORRECTION — `elementary reading teacher` is alive, and it converted

**The first version of this doc filed it under "weak evidence of death — two
observations, both zero."** That was written at ~11:00 ET. The 08-12 production
cycle (`31607801791`, scraped 14:38 UTC) returned a post on that exact string
which scored **71 — the highest band, `Engage`** (Scored Posts row 1668, `Query`
column AA sole-source).

**Two paid study observations said dead. One free production cycle said 71.**

This is the single best illustration of what this whole document is about, and it
arrived an hour after the document claimed otherwise. It also argues directly for
measuring candidate strings **in lane A against production** rather than in a
separate sweep: the sweep had two shots at this string and got it wrong both
times.

Folding it in is what moved the headline from 26.3% to 30.0% — its two serial
zeros are now known draw losses and join the numerator.

### 3b. CORRECTION — arm S is not what the plan records

`keyword_expansion_plan_2026-08-12.md` §2c states: *"Arm S measured statute
names at 1 post / 0 eligible. Dead."*

**Arm S ran twice, and the "1 post" was the weaker of two draws.**

| Run | Time (UTC) | Arm S total |
|---|---|---|
| `31456646188` | 03:51 | **15 posts** |
| `31459474416` | 04:45 | **1 post** |

The 03:51 run returned `Right to Read Act` 11, `Ohio science of reading` 2,
`Texas Reading Academies` 1, `foundational literacy skills plan` 1. The 04:45
run returned 1 post total across the same 15 strings.

**The recorded figure was one occasion of two, and it was the low one.** This
does not make arm S good — 15 posts across 15 statute strings is still thin, and
volume is not eligibility. But the categorical verdict "dead" rests on a number
that a coin-flip's worth of actor variance produced.

---

## 4. What stays dead, and what is genuinely unresolved

At p = 0.30 per draw, the chance a live keyword reads zero N times running:

| Observations, all zero | P(alive anyway) | Read |
|---|---|---|
| 1 | **30%** | unproven — retest |
| 2 | **9%** | weak evidence of death — retest is cheap |
| 5 | 0.24% | dead |
| 6 | 0.07% | dead |

**Genuinely dead** (survives the test): `literacy coach interventionist` (6
zeros), `Title I reading intervention` (5 zeros).

**Unproven — one observation only, 30% chance each is simply a lost draw:**
`#LETRS` · `#UFLI` · `universal screener literacy`

**Weak evidence of death — two observations:** `LETRS training` ·
`Acadience Reading` · `sustaining implementation schools` · and the ten arm-S
statute names that read zero on both occasions (`Virginia Literacy Act`,
`division literacy plan`, `Wisconsin Act 20`, `Massachusetts early literacy`,
`Georgia Early Literacy Act`, `Tennessee Literacy Success Act`, `IMRA`,
`IREAD-3`, `third grade reading retention`, `individual reading plan`,
`three-cueing`).

**Treat "weak evidence of death" as weak.** `elementary reading teacher` sat in
this exact bucket for one hour before scoring 71.

### 4a. Consequence for the LETRS arm (plan §2a)

The plan carries `LETRS training` and `#LETRS` as RETEST strings on the reasoning
that one zero at ~25% is weak evidence. **That reasoning is now measured rather
than assumed, and it splits the two:**

- **`#LETRS` — one observation.** 30% chance it is alive. Retest is clearly right.
- **`LETRS training` — two observations, both zero.** 9%. Worth the retest at
  these prices, but do not expect it back. A third zero puts it at 2.7% and it
  should be closed.

---

## 5. What this does and does not license

**Does:** it supplies the control arm the concurrency question needs, free. Any
concurrency effect must be measured **against a serial baseline of 30.0%**, not
against zero. An 18- or 24-batch arm showing a ~30% zero rate shows *no
concurrency penalty at all*.

**Suggestive datapoint, not a measurement:** the 08-11 production cycle reported
6 of 18 live queries missing after retry — 33%, at concurrency 18, against 30.0%
serial. Close enough that a large concurrency penalty looks unlikely. One cycle,
one number; it does not replace the ablation, it just lowers its priority.

**Does not:** it says nothing about eligibility. Every number in §1 and §2 is
posts returned. `career pathways students` returns 50 posts and converts 0.

**Honest limit, unchanged:** this is a floor, not a census. A keyword tested once
and never repeated stays unresolved forever by this method. The 30.0% is
conditional on *demonstrably alive* keywords, which is the only defensible
denominator — computing a zero rate over all strings would fold genuine deaths
into the actor's failure rate and inflate it.

---

## 6. Sources

Actions logs: `31456646188` `31459474416` `31466349204` `31467316451`
`31468079996` `31468795909` `31469998351` `31472464856` (candidates);
`31296918242` `31460673069` `31461038868` (yield); `31607801791` (08-12
production cycle, §3a).
Apify run-list metadata, offsets 0–67, read 2026-08-12 ~14:35 UTC.
Scored Posts rows 1668–1707, columns I / J / AA, read 2026-08-12 ~15:30 UTC.
