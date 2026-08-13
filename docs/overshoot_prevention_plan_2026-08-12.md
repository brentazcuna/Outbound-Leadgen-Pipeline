# Plan — the Posting Ledger, and why the cap stops being lowerable

**Written 2026-08-12. Revised the same day** after an architecture review of the
posting subsystem: the fix below was originally written as "change the predicate
at every counting site." **That phrasing was the finding.** A change described as
*at every site* is a change asking for a module. This revision lands it as one.

Prerequisite for `docs/multi_account_priority_plan_2026-08-12.md` stage 7d.

**STAGES 1-4 SHIPPED 2026-08-13**, branch `ledger-stage-1`, commits `79ce271`
(module at parity), `2e0d164` (43 checks), `d530a3b` (the repoint), `cac286d`
(`eligible()` gains the evidence clause), `a38cbf4` (the alarm). Suites
1595/78/25. **STAGE 5 IS DELIBERATELY NOT BUILT** -- see its row in the
staging table: sources C and D defend against a FUTURE writer that clears the
evidence columns, which the observed one does not, and this plan says not to
build them on speculation. Nothing about them is blocked; behind the Ledger's
interface they are internal detail, addable without touching a caller.

Two things worth carrying forward from building it:

- **A mutation pass over stage 2 left seven survivors, and six were
  PRE-EXISTING gaps the refactor merely exposed.** Nothing drove the candidate
  filter (the cross-wake double-post guard) or B2's wiring through
  `poster.run` at all, and three more branches are inert at N=1 by
  construction. Repointing a call site is a good moment to discover the site
  was never really tested.
- **The seventh survivor was the trap this plan's own text warns about** --
  re-adding `+ posts_this_wake` to a count `record()` already folds it into.
  It survived because the warning had been written into `decide()`'s
  docstring, in capitals, and a docstring is not a test.

**This document is item 1 of 2 in the build order.** See that plan's "Build
order" section, which is the single place both plans are sequenced.

---

## The defect, stated precisely

`pacing.posted_today` (`src/pacing.py:135-147`) counts queue rows where
`Posted_Status.strip() == PS_POSTED` and `Posted_At` starts with today.

That is a query over **mutable state**. `Posted_Status` is a spreadsheet cell.
Anything that can write the sheet can lower the count, and lowering the count
raises the cap's effective ceiling. On ET 2026-08-08 that is exactly what
happened: three already-`Posted` rows (QIDs 279, 310, 322) were overwritten to
`Skipped: superseded (...)`, the count fell by three, and 28 comments posted
against a cap of 25.

**The pacing code is correct and must not be patched.** `_queue_rows()` reads
the whole tab, `posts_this_wake` covers within-wake, one account, no race. A
working gate was fed a corrupted input. **The fix belongs in how the input is
derived, not in the gate.**

Chasing the writer is still worth doing, but it is not the fix. A gate that any
future writer — an Apps Script trigger, a hand edit, a prior session's ad-hoc
remediation — can silently relax is wrong independently of who relaxed it this
time.

---

## Why this is a module and not a patch

**Five places independently answer "what has this Posting Account done", and
each re-derives it from raw rows:**

| Site | Reads | What it decides |
|---|---|---|
| `pacing.posted_today` | `Posted_Status` | the daily cap |
| `pacing.posted_in_last_hour` | `Posted_Status` | the rolling-hour bound |
| `pacing.consecutive_failures` | `Posted_Status` | B2, the breaker |
| `assignment.last_post_at` | `Posted_At` | which account posts next |
| `poster.run`'s candidate filter | `Posted_Status` blank | **whether a row may post at all** |

Four of the five apply the `attributed_to` proxy separately. All five encode
their own notion of what a completed post looks like. **Applying "count
evidence, not status" to five sites by hand leaves four precedents and no rule**,
and the next counter added makes six.

### The deletion test

Delete a Posting Ledger and attribution logic scatters back to five call sites,
each free to drift on what counts as a post. **It concentrates complexity.
Worth building.**

### The interface, deliberately short

```
Ledger.from_rows(rows, fallback_account_id)   # ingest the wake-start snapshot once
  .for_account(account_id)
      .posted_today(now)      -> int
      .posted_since(cutoff)   -> int
      .last_post_at()         -> datetime | None
      .failure_streak()       -> int
  .eligible(row)              -> bool         # the candidate predicate
  .record(account_id, stamp)  -> None         # a post made THIS wake
  .discrepancies()            -> list[Anomaly]
```

Pure over injected rows — no sheets, no env, no clock — the same discipline that
made `src/pacing.py` table-testable. `attributed_to`, the evidence-vs-status
decision, and the within-wake merge all live behind this interface and nowhere
else.

**`record()` is the part that removes real bookkeeping.** Today the wake loop
maintains `posted_stamps_by_account` and rebuilds `last_posts` fresh on every
iteration, by hand, with a comment explaining why it must not be hoisted. That
becomes one call.

---

## What the Ledger counts: evidence, not status

**A post that happened cannot un-happen.** The count must be monotonic within a
day, and no single source may be able to lower it — so a row counts if **ANY**
source says it posted. Undercounting is what causes overshoot, so a corrupted
source can be outvoted, never obeyed.

**THIS IS A UNION, NOT A MAXIMUM OF TWO COUNTS, and the distinction shipped as
a live defect.** This section said "the maximum" and the first implementation
took one. `max(|A|,|B|)` equals `|A ∪ B|` only when one set contains the
other; a day holding BOTH an evidence-only row and a status-only row comes up
short by `min(|A\B|, |B\A|)`. Measured on a 25-post day with 3 swept rows and
1 status-only row: `|A|=22`, `|B|=24`, `max=24`, truth 25 — the cap does not
bind and a 26th comment posts. Caught by a cold review of the branch, after
the module's own test had pinned the wrong answer. **The word "max" is the
error; do not reintroduce it.**

This is the reconciliation rule CLAUDE.md already reached the hard way after
08-08 — *"neither artifact is authoritative alone"* — turned from a note a human
must remember into behaviour one module performs every wake.

The poster already writes three records of every post
(`src/poster.py:670-680`), and the cap consults the most fragile one:

| Src | Count | Cost | Survives |
|---|---|---|---|
| A | `Posted_Status == Posted` and `Posted_At` today | **free** — rows already in memory | nothing; today's behaviour |
| B | `Posted_Comment_ID` non-blank and `Posted_At` today | **free** — same rows | a `Posted_Status` overwrite |
| C | Engagement Log rows dated today, matched to the account | one extra read per wake | any queue mutation whatsoever |
| D | monotonic high-water mark in Config, keyed `posted_high_water:{account_id}:{YYYY-MM-DD}` | one small write per post | any sheet-side mutation |

### MEASURED 2026-08-12 — source B is sufficient, and it is free

**All three rows kept their evidence. The writer overwrites `Posted_Status` and
nothing else.** Measured by widening `dump_rows.py`'s queue view (PR #119) and
dispatching runs `31574871346` and `31574938308`:

| QID | `Posted_Status` now | `Posted_At` | `Posted_Comment_ID` | `Posted_By_Account` |
|---|---|---|---|---|
| 279 | `Skipped: superseded (P78 … QID 289)` | `2026-08-08T19:23:58-04:00` | `7491997666189635584` | `rQIliTed…` |
| 310 | `Skipped: superseded (P78 … QIDs 314, 285)` | `2026-08-08T19:59:20-04:00` | `7492006564111777792` | `rQIliTed…` |
| 322 | `Skipped: superseded (P78 … QID 257)` | `2026-08-08T17:31:24-04:00` | `7491969339105935360` | `rQIliTed…` |

**Counting B would have held the count at 28 and blocked at 25 — zero
overshoot, no extra API call.** Sources C and D therefore drop from required to
optional defence-in-depth: they cover a *future* writer that clears the evidence
columns too, which this one does not. **Do not build them on speculation** —
but note that behind the Ledger's interface they are internal detail, addable
later without touching a single caller. That optionality is itself a reason to
build the module first.

### A FOURTH row, which changes what the writer is

**QID 313 carries the same stamp and was never posted** — no `Posted_At`, no
`Posted_Comment_ID`:

> `Skipped: superseded (P78 author weekly cap; week of 2026-07-27 already engaged by QIDs 331, 332, 321)`

So the writer is **not** targeting posted rows. It is sweeping the queue for
author-weekly-cap duplicates and **not checking whether a row has already gone
out**. On an unposted row that is harmless and arguably correct; on a posted row
it erases the record of something already public.

All four cite **P78 author weekly cap, week of 2026-07-27**, naming the specific
QIDs that already engaged. That is a retroactive dedup sweep, not a random
trigger — and it matches the 2026-08-04 sighting's shape
(`Skipped: superseded (P60 frame reset)`, 26 rows,
`docs/handoff_2026-08-04.md:55`), where the patch name tracked whatever was
current. Real P78 lives in `src/scoring.py`, runs at scoring time before
writing, against Scored Posts, and never touches queue `Posted_Status`.

**Most likely an ad-hoc remediation run or an Apps Script trigger.** Sheets
version history on any ONE of these four rows names the editing account in one
look — and there are now four candidate rows, not three.

---

## `eligible()` closes a hazard the counting fix does not

The candidate filter in `poster.run` admits a row when `Posted_Status` is
**blank**. The observed writer stamps text rather than clearing it, so every
overwritten row correctly stayed out of candidacy and **nothing was
double-posted.** That is luck, not design.

**A writer that BLANKED `Posted_Status` on an already-posted row would make it a
candidate again**, and the poster would comment a second time under the same
LinkedIn post as the same identity. Same corrupted-input class, worse outcome
than an overshoot, and no current check would catch it: `excluded_urls` is
within-wake only, and cross-wake protection *is* `Posted_Status`.

The Ledger closes it for free, because `eligible()` is derived from the same
evidence the counters use: **a row carrying a `Posted_Comment_ID` is not a
candidate, whatever its status cell says.** Getting this for nothing is a direct
consequence of putting the predicate in one place instead of five.

---

## Detection is the more valuable half

Counting the union prevents the overshoot. **Disagreement between the sources
is the alarm** — and a much better alarm than exists today, because it fires within
minutes rather than three days.

`Ledger.discrepancies()` returns the rows where the sources disagree; the poster
alerts on a non-empty result:

- `run_log.alert()` — already opens a GitHub issue, already proven in
  production, needs no secret.
- The alert names **the specific queue_ids that disagree**, and their current
  `Posted_Status` text.

**That is what makes the writer findable.** The 08-08 incident went unread for
three days; the 08-04 sighting was never chased at all and its note says
*"origin unknown; not in any doc."* **Two sightings, both lost.** A same-day
alert naming the rows turns the question into a fresh, one-look answer.

**POSTSCRIPT, 2026-08-13: the 08-08 writer was identified, and not by this
alarm.** It was a prior triage session of this assistant, which had logged
itself in the Run_Log's `TRIAGE` rows all along, naming every row it edited.
Nobody read them for five days. **The alarm is still worth having** — it makes
the next occurrence loud on the day rather than requiring anyone to think of
reading a log — but note what the delay actually cost: not a missing record, a
record nobody opened.

**Log the discrepancy even when it does not change the decision.** A wake where
B exceeds A by one, with the cap nowhere near binding, is still evidence about
the writer's cadence — exactly the kind of signal this project has repeatedly
discovered late because nothing recorded it at the time.

---

## Fail direction, which is deliberately NOT the roster's

`poster._resolve_accounts` fails **OPEN** — a broken roster means "behave as
yesterday," because a spreadsheet typo must not halt a live pipeline.

**The Ledger fails CLOSED, and the asymmetry is the point.** An unknown roster
is an absence; an unknown post count is an unbounded exposure. If every source
is unreadable, the poster does not post.

In practice this costs nothing: A and B derive from `rows`, and `_queue_rows()`
must already have succeeded for the poster to reach the gate at all. The rule
matters as a stated direction, not as a live branch.

---

## What this does not fix

- ~~**It does not identify the writer.**~~ **RESOLVED 2026-08-13 by reading
  the Run_Log, not by this module.** A prior triage session of this assistant
  wrote those cells and logged itself; see the postscript above. The module's
  contribution stands as designed — it bounds the damage without needing to
  know who it was, which turned out to matter for a second reason: a guard
  written against "an external writer" would have been aimed at the wrong
  thing entirely.
- ~~**It does not repair the three overwritten rows.**~~ **REPAIRED
  2026-08-13** by hand via `breaker-triage`, with an audit line in
  `Human_Review_Notes`; census runs `31728790387` / `31730660959` read 0
  disagreements across 418 queue rows, so the sheet no longer under-records
  what is public.
- **STILL OPEN: the 2026-08-04 sighting.** 26 rows reading `Skipped:
  superseded (P60 frame reset)` have **no `TRIAGE` row** (Run_Log rows 28-36
  are all `OK`). If that was also a session, the 08-08 sweep logging itself
  was the exception rather than the rule — which means the Run_Log is not a
  complete record of hand edits.
- **It does not unify the WRITE side.** The Ledger defines what "posted" means
  when *reading*; the eight statements that commit a post
  (`src/poster.py:643-681`) still define it independently when *writing*, in
  another file, with no mechanical check that the two agree. **The 08-08
  incident is exactly that disagreement** — the writer's notion of "posted" was
  three cells, the reader's was one. Closing it is the architecture review's
  candidate 02, and it is this plan's natural sequel rather than part of it.

---

## Staging

| Stage | Change | Live effect |
|---|---|---|
| ~~0~~ | ~~Answer the `Posted_Comment_ID` question~~ | **DONE 2026-08-12 — B survives.** |
| 1 | `src/ledger.py`: the module, sources A + B, `max()`, ported counters | none — at parity, A == B and every answer is today's |
| 2 | Repoint the five call sites at it; delete the duplicated `attributed_to` uses | none — pure refactor, behaviour identical on clean data |
| 3 | `eligible()` gains the evidence predicate | **real, and correct**: a row with posting evidence can no longer re-enter candidacy |
| 4 | `discrepancies()` + `run_log.alert()` naming the rows | none to posting; new issues on disagreement |
| 5 | Sources C and D | **optional** — do not build without a second writer |

**Stage 1 lands the module at exact parity before anything depends on it**, so
any later behaviour change is attributable to the stage that made it — the same
discipline that kept P76 measurable.

**Stages 1-4 are the whole fix for the observed failure**, and free at runtime:
A and B derive from rows the poster has already fetched.

---

## Verification

`python run_suites.py` — all three suites offline, nothing billed. Raise floors
by the checks added.

**The interface is the test surface.** Build a Ledger from fixture rows and
assert every counter at once, rather than driving a wake per assertion.

Mutation-verify by diffing the file, not by trusting a counter:

- **The 08-08 case, as a fixture.** A row with `Posted_Status` overwritten to
  `Skipped: superseded (...)` but `Posted_Comment_ID` intact **must still count**
  toward the daily total, the rolling hour, and `last_post_at`, and must **not**
  be `eligible()`. Invert any one and a named test must fail.
- **`max()` must be a max.** Make one source return a lower number and confirm
  the effective count does not fall.
- **Parity at stage 1.** Table-test that on clean data every Ledger answer equals
  what `pacing`/`assignment` return today. Without this the refactor is
  unattributable.
- **The blanked-status hazard.** A row with `Posted_Status` cleared but
  `Posted_Comment_ID` present must not be `eligible()`. This case does not exist
  in production and is exactly why it needs a test.
- **The alert must fire on disagreement AND stay silent when the sources agree**,
  or it becomes noise that gets filtered and the next sighting is lost like the
  previous two.

**Do not run `test_stem_ablation.py`, `probe_generation.py`, or
`rescore_sample.py`** — all three make live billed API calls.
