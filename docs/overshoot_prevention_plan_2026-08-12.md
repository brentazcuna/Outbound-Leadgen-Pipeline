# Plan — the cap must not be lowerable by an external writer

**Written 2026-08-12.** Prerequisite for
`docs/multi_account_priority_plan_2026-08-12.md` stage 7d. Nothing built.

**This document is item 1 of 2 in the build order.** See that plan's "Build
order" section, which is the single place both plans are sequenced: stages 1–2
below land first — count evidence instead of status, take the max, alert on
disagreement — because they are free at runtime and are the prerequisite for
anything that concentrates posting on one identity. The priority waterfall
(stages 7a–7f) follows, sheet widening first, with 7e shipping alone.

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

## What makes this fixable: the poster already writes three records

Verified at `src/poster.py:670-680`. One successful post produces:

| # | Record | Mutability |
|---|---|---|
| 1 | queue `Posted_Status = "Posted"` | **mutable** — this is what the cap counts, and what was overwritten |
| 2 | queue `Posted_At` + `Posted_Comment_ID` | mutable, but **evidence of an event**, not a status. A comment id is only ever written when Unipile returned one. |
| 3 | `Engagement Log` row, `Initial_Engagement_Date` = today, `Posted_By` = display name | **append-only.** No code path in this repo updates or deletes an Engagement Log row. |

Three records of one event, and the cap consults the single most fragile one.

## The principle

**A post that happened cannot un-happen. The count must be monotonic within a
day, and no single source may be able to lower it.**

Concretely: the cap gate takes the **maximum** across independent counts, never
one count and never the minimum. Undercounting is what causes overshoot, so any
corrupted source can only be outvoted, never obeyed.

This is the reconciliation rule CLAUDE.md already reached the hard way after
08-08 — *"neither artifact is authoritative alone"* — turned from a note a human
must remember into behaviour the code performs every wake.

## The four sources

| Src | Count | Cost | Survives |
|---|---|---|---|
| A | `Posted_Status == Posted` and `Posted_At` today | **free** — `rows` is already in memory | nothing; today's behaviour |
| B | `Posted_Comment_ID` non-blank and `Posted_At` today | **free** — same rows | a `Posted_Status` overwrite |
| C | Engagement Log rows dated today, matched to the account | one extra read per wake | any queue mutation whatsoever |
| D | monotonic high-water mark in Config, keyed `posted_high_water:{account_id}:{YYYY-MM-DD}`, upserted after each post | one small write per post | any sheet-side mutation of queue or log |

```
effective_posted_today = max(A, B, C, D)
```

**A and B are free** — both derive from rows the poster has already fetched, no
extra API call. B alone would have caught 08-08 **if** the overwriter left
`Posted_Comment_ID` intact.

### ANSWERED 2026-08-12 — source B is sufficient, and it is free

**All three rows kept their evidence. The writer overwrites `Posted_Status`
and nothing else.** Measured by widening `dump_rows.py`'s queue view (PR #119)
and dispatching runs `31574871346` and `31574938308`:

| QID | `Posted_Status` now | `Posted_At` | `Posted_Comment_ID` | `Posted_By_Account` |
|---|---|---|---|---|
| 279 | `Skipped: superseded (P78 … QID 289)` | `2026-08-08T19:23:58-04:00` | `7491997666189635584` | `rQIliTed…` |
| 310 | `Skipped: superseded (P78 … QIDs 314, 285)` | `2026-08-08T19:59:20-04:00` | `7492006564111777792` | `rQIliTed…` |
| 322 | `Skipped: superseded (P78 … QID 257)` | `2026-08-08T17:31:24-04:00` | `7491969339105935360` | `rQIliTed…` |

**Counting B would have held the count at 28 and blocked at 25 — zero
overshoot, no extra API call.** Sources C and D therefore drop from required to
optional defence-in-depth: they still cover a *future* writer that clears the
evidence columns too, which this one does not.

### A FOURTH row, which changes what the writer is

**QID 313 carries the same stamp and was never posted** — no `Posted_At`, no
`Posted_Comment_ID`:

> `Skipped: superseded (P78 author weekly cap; week of 2026-07-27 already engaged by QIDs 331, 332, 321)`

So the writer is **not** targeting posted rows. It is sweeping the queue for
author-weekly-cap duplicates and **not checking whether a row has already gone
out**. On an unposted row that is harmless and arguably correct; on a posted
row it erases the record of something already public.

All four cite **P78 author weekly cap, week of 2026-07-27**, and name the
specific QIDs that already engaged. That is a retroactive dedup sweep, not a
random trigger — and it matches the 2026-08-04 sighting's shape
(`Skipped: superseded (P60 frame reset)`, 26 rows,
`docs/handoff_2026-08-04.md:55`), where the patch name tracked whatever was
current at the time. Real P78 lives in `src/scoring.py`, runs at scoring time
before writing, against Scored Posts, and never touches queue `Posted_Status`.

**Most likely an ad-hoc remediation run or an Apps Script trigger.** Sheets
version history on any ONE of these four rows names the editing account in one
look — and there are now four candidate rows, not three.

## Honest limits of each source

Stated because a source trusted past its limit is how the count gets wrong in
the other direction.

- **B fails if the writer clears the evidence columns too.** Unknown today —
  see the check above.
- **C matches on `Posted_By`, which is a DISPLAY NAME, not an account id**
  (`_append_engagement_log`'s docstring is explicit). Two accounts sharing a
  display name, or a name edited on the Accounts tab, make the per-account
  split ambiguous. The **total** is still sound; only the per-account split is
  soft. C should therefore be used as a per-account count only when display
  names are known distinct, and as a whole-pipeline sanity bound always.
- **C's date column is `Initial_Engagement_Date`, a date with no time**, so it
  cannot distinguish ET from UTC boundaries the way `Posted_At` can. It is
  written from `now.date()` in ET, so it agrees with the cap's ET day — but it
  degrades to date granularity, which is fine for a daily cap and useless for
  the rolling-hour bound.
- **C includes 5 pre-automation manual rows** (CLAUDE.md). Irrelevant when
  filtering to today, relevant to any lifetime total derived from it.
- **D undercounts if a run dies between the post and the upsert.** A and B
  cover that gap, which is the point of taking a max rather than picking one.
- **D writes to Config, which is itself a sheet** and so not beyond an external
  writer's reach. It is however not a cell any plausible "supersede" writer
  would target, and its keys are date-scoped so a stale one expires by itself
  rather than needing cleanup.

## Detection is the more valuable half

Taking the max prevents the overshoot. **Disagreement between the sources is
the alarm** — and it is a much better alarm than what exists today, because it
fires within minutes rather than three days.

When `max(A,B,C,D) != min(A,B,C,D)` for an account:

- `run_log.alert()` — already opens a GitHub issue, already proven in
  production, needs no secret.
- The alert names **the specific queue_ids that disagree**, and their current
  `Posted_Status` text.

**That is what makes the writer findable.** The 08-08 incident needed a human
on Sheets version history and went unread for three days; the 08-04 sighting
(`Skipped: superseded (P60 frame reset)`, 26 rows, `docs/handoff_2026-08-04.md:55`)
was never chased at all and the note says *"origin unknown; not in any doc."*
**Two sightings, both lost.** A same-day alert naming the rows makes version
history a fresh, one-look answer instead of an archaeology problem.

**Log the discrepancy even when it does not change the decision.** A wake where
B exceeds A by one, but the cap was nowhere near binding, is still evidence
about the writer's cadence — and it is exactly the kind of signal this project
has repeatedly discovered late because nothing recorded it at the time.

## Fail direction, which is deliberately NOT the roster's

`poster._resolve_accounts` fails **OPEN** — a broken roster means "behave as
yesterday," because a spreadsheet typo must not halt a live pipeline.

**The count fails CLOSED, and the asymmetry is the point.** An unknown roster
is an absence; an unknown post count is an unbounded exposure. If every source
is unreadable, the poster does not post.

In practice this costs nothing: A and B derive from `rows`, and `_queue_rows()`
must already have succeeded for the poster to reach the gate at all. So "all
sources unreadable" and "the poster is running" barely intersect. The rule
matters as a stated direction, not as a live branch.

## What this does not fix

- **It does not identify the writer.** It bounds the damage and makes the next
  occurrence visible the same day. Finding it still needs a human on Sheets
  version history — but now with fresh timestamps and named rows.
- **It does not repair the three overwritten rows.** Three comments are live on
  LinkedIn with no `Posted` row; the sheet under-records what is public. Any
  repair is a hand edit and goes through the `breaker-triage` skill.
- **It does not make the rolling-hour bound tamper-proof.** `posted_in_last_hour`
  reads the same `Posted_Status` and has the same weakness. Source B extends to
  it directly (`Posted_At` + `Posted_Comment_ID` both survive); C does not, for
  the date-granularity reason above. Worth doing in the same change since the
  predicate is shared.

## Staging

| Stage | Change | Live effect |
|---|---|---|
| ~~0~~ | ~~Answer the `Posted_Comment_ID` question~~ | **DONE 2026-08-12 — B survives. See above.** |
| 1 | Source B + `max(A,B)` in `pacing.posted_today` and `posted_in_last_hour` | **real, and correct**: the count can only rise. On clean data A == B and nothing changes. |
| 2 | Discrepancy detection + `run_log.alert()` naming the rows | none to posting; new issues on disagreement |
| 3 | Source D, the monotonic high-water mark | none on clean data — **now optional** |
| 4 | Source C, the Engagement Log cross-check, once per wake | one extra read per wake — **now optional** |

**Stages 1 and 2 are the whole fix for the observed failure.** Both are free at
runtime — A and B derive from rows the poster has already fetched — and
together they would have bounded 08-08 to zero overshoot while naming the four
rows the same day.

**They should land before stage 7d of the priority plan**, because a waterfall
on a real identity turns an undercount from a 3-comment overshoot on a test
account into silent concentration on Derek.

Stages 3 and 4 are defence against a *different* writer — one that clears the
evidence columns as well. Nothing observed does that. Build them if a second
writer ever appears, not on speculation.

## Verification

`python run_suites.py`; raise floors by the checks added.

Mutation-verify by diffing the file, not by trusting a counter:

- A row with `Posted_Status` overwritten to `Skipped: superseded (...)` but
  `Posted_Comment_ID` intact **must still count**. Invert that and a named test
  must fail. This is the 08-08 case, as a fixture.
- `max()` must be a max: make one source return a lower number and confirm the
  effective count does not fall.
- The discrepancy alert must fire on disagreement **and stay silent when
  A == B == C == D**, or it becomes noise that gets filtered and the next
  sighting is lost like the previous two.
- Table-test at N=1 with clean data that every count agrees with today's
  behaviour exactly — the same discipline stage 4 of the 08-05 plan used.
