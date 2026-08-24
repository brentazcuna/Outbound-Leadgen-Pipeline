# Working on this pipeline

This file carries only what a session **cannot** derive by reading the code.
Everything here exists because getting it wrong has cost a real regression.

The comment rules themselves are NOT here and must never be copied here — see
"Do not add a fifth surface" below.

## Live state — check before assuming

**Read these from the sheet's Config tab, not from the code.** The code defaults
are deliberately the OPPOSITE direction (fail-open: a missing Config row must
not silently disable a stage), so inferring live state from `src/config.py`
gets it backwards. `sheet-maintenance.yml` with `mode=report` writes nothing and
is the cheap way to check — but **it prints only the five BLOCKED keys**
(`pipeline_enabled`, `generation_enabled`, `daily_post_cap`, `weekend_post_cap`,
`verifier_enabled`). It cannot show you pacing, `breaker_tripped`, or
`unipile_account_id`. **Reading the Config tab directly is the only way to see
the whole thing**, and on 2026-08-04 that mattered: the pacing keys were
silently overriding the code defaults a PR was busy changing (see below).

**THE PIPELINE IS LIVE. It was paused when the 2026-08-02 handoff was written and
it is not paused now.** Anything you read in `docs/handoff_2026-08-02.md`,
`docs/go_live_readiness.md`, or an older session summary describing a paused
pipeline is describing a state that ended. Measure before you repeat it.

**CORRECTION 2026-08-24: THE PIPELINE WAS RE-PAUSED, THEN UNPAUSED AGAIN — this
line above toggled twice while asserting a fixed value.** The whole Config tab
was re-read directly 2026-08-24 ~12:20 UTC and `pipeline_enabled` was **`FALSE`**:
the master switch off, every cycle a no-op (`daily_cycle` exits early with a red
"failure" that is really the pause — `pipeline_enabled FALSE: nothing runs`). It
had been flipped off between 08-23 10:27 UTC (that day's cycle scraped fine) and
08-24 10:40 UTC, and the Config NOTES rewritten to a "Phase A / Phase B / Phase
C" deployment framing (e.g. `daily_post_cap`'s note now reads "Phase A shadow
value. Ratified Phase B initial = 4"). **Brent asked to resume: `pipeline_enabled`
set back to `TRUE` 2026-08-24 ~12:23 UTC (via the sheet, read-back confirmed).**
So the table below reads TRUE again — but the lesson is the point: this flag has
now toggled unmeasured while this file asserted it. **Re-read the Config tab; do
not trust this line.**

**The V2 multi-topic lane is now ACTIVE (#312, 2026-08-24, maxPosts 3).**
`V2_LANE` is uncommented in `src/apify_client.py`'s `LANES`, so a live scrape
runs lane A (31 queries × 20) + V2 (86 × 3) = `theoretical_max_records` **878**
(B7 ceiling 1185), and V2 rows score on the V2 rubric (stamp `v2`). Revert is one
line: re-comment `V2_LANE`. The "V2 Yield Rollup" tab (dispatch `v2-census.yml`)
reports the per-lane / per-query funnel. Activated BEFORE the Aug 26 Apify reset
by Brent's explicit call, accepting that a cap exhaustion can starve the live V1
lane until the reset. Spec #308 (#309/#310/#311/#312) is all merged.

Measured 2026-08-03, run `30826244975`. **Every key in this table re-read
directly off the Config tab 2026-08-06 and unchanged**, including
`breaker_tripped` (still empty) and `unipile_account_id`. **The WHOLE tab was
then re-read 2026-08-08 13:40 UTC — all 18 rows, still unchanged**, and that
read is what added the `regen_max_cycles` row below:

| Key | Live | Note |
|---|---|---|
| `pipeline_enabled` | `TRUE` | **but it read `FALSE` (paused) on 2026-08-24 before Brent had it set back to `TRUE` that day — see the CORRECTION above. It has toggled twice; re-read the tab, do not trust this cell.** |
| `generation_enabled` | **`TRUE`** | **was FALSE on 08-02. Stage 3 is generating.** |
| `daily_post_cap` | **`25`** | was 0. **DELIBERATE — Brent, 2026-08-03**, asked and confirmed. It reads high against the handoff's `3` and P71's `1-2`, and it is fine because of the row below: 25/day into a testing account is a throughput choice, not an exposure one. **The two cells are a pair. If `unipile_account_id` ever moves to Derek's account, this number stops being safe and has to be re-decided in the same breath.** |
| `weekend_post_cap` | **`25`** | was 0, then 3; **raised to 25 on 2026-08-04 (Brent, asked and confirmed)** so weekends match weekdays |
| `verifier_enabled` | **absent** | falls back to the code default, `TRUE` |
| `verifier_version` | `verifier_v8` | hand-edited 2026-08-03; agrees with the code default as of P75 |
| `breaker_tripped` | **empty — NOT tripped** | measured 2026-08-04 by reading the Config tab directly. Was recorded "unknown" because `mode=report` does not print it; that was a tooling limit, not a real unknown. `dump_rows` still cannot read Config. **It CAN now read the posting columns — `Posted_At`, `Posted_Comment_ID` and `Posted_By_Account` were added to its queue view on 2026-08-12 (PR #119).** This line said the opposite ("fixed column set; verified 2026-08-11"), and it was overtaken the next day: a `Posted_At` census IS runnable from this repo now. **Still empty 2026-08-08 13:40 UTC — the 08-08 B4 halt did NOT latch it** |
| `regen_max_cycles` | **`2`** | **THE SHEET DEFINES IT, so the sheet wins.** Read 2026-08-08 13:40 UTC; agrees with `src/config.py`'s default, so the Stage 3 attempt ladder is exactly `max_cycles + 1` = **3**: generate → repair → regenerate. **Raising the regeneration budget is a CELL EDIT, not a code edit** — changing the `raw.get()` default alone is completely inert and every test still passes. Sheet note: "After 2 failed cycles, offenders are dropped (stay Not_Queued); >50% dropped trips B4" |

**Verified ABSENT from the Config tab, 2026-08-08 13:40 UTC — these are CODE
constants and editing them is real, not inert:** `CLOSER_CENSUS_RECENT_COMMENTS`
(P76), `CLOSER_MAX_REUSE`, `CLOSER_FAMILY_MAX_SHARE`, `MAX_POSTS_PER_WAKE`.
**Check this before writing a patch against any tunable.** The direction of the
error is asymmetric: assuming a key is code when the sheet defines it ships an
inert patch with a green suite and a title that claims a change (PR #54), and
assuming it is sheet-defined when it is not sends you editing a cell that does
not exist. The tab is 18 rows; read it.

Pacing, **changed 2026-08-04 (Brent), read directly off the Config tab:**

| Key | Was | Now |
|---|---|---|
| `posting_window_start` | `08:30` | **`08:00`** |
| `posting_window_end` | `17:30` | **`23:59`** (via `20:00`) |
| `min_spacing_minutes` | `50` | **`20`** |
| `max_spacing_minutes` | `140` | **`40`** |

**`posting_window_end` is `23:59`, re-read off the Config tab 2026-08-06.** This
table said `20:00` and that was one hop stale — the cell went `17:30` → `20:00` →
`23:59`, all on 2026-08-04, paired with PR #70. **The window is 959 minutes, not
720**, and the `daily_post_cap` bullet below is re-derived from 959. `23:59` and
NOT `00:00`, deliberately: `_inside_window` builds `end` from today's date and
tests `start <= now <= end` with no midnight wrap, so an end of `00:00` sorts
*before* `posting_window_start` and the window is empty at every instant of every
day — the poster would exit every wake out-of-window, silently, green, with no
alert. Do not "tidy" it.

**ONE HUNDRED AND EIGHTY comments have posted, not 43.** Counted by
whole-queue census — `discrepancy-census.yml`, run `31730660959`, **2026-08-13
18:40 UTC**. A confirming run 37 minutes earlier (`31728790387`, 18:03 UTC)
returned the same 180, either side of the QID 279/310/322 repair below, which
is the correct invariant: repairing a *status* cell must not move a count that
already reads the *evidence*.

| Date (ET) | Posted | Queue_IDs |
|---|---|---|
| 2026-07-23 | 3 | 53, 54, 56 — launch day |
| 2026-08-02 | 1 | 175 |
| 2026-08-03 | 4 | 176, 178, 179, 180 |
| **2026-08-04** | **19** | mostly 182-215, plus 267, 280, 286 |
| **2026-08-05** | **15** | 205-299, interleaved |
| **2026-08-06** | **9** | **said "1 by 14:46 UTC" until 2026-08-13 — see below** |
| **2026-08-07** | **25** | 203-364, interleaved — **first day the cap bound, and it bound exactly** |
| **2026-08-08** | **28** | **OVER the cap of 25 — see the overshoot bullet below** |
| 2026-08-09 | 25 | 323-384, interleaved — cap bound |
| 2026-08-10 | 25 | 339-390, interleaved — cap bound |
| 2026-08-11 | 10 | census count only; per-row IDs not enumerated |
| 2026-08-12 | 9 | census count only |
| 2026-08-13 | 7 | by 18:40 UTC — **a partial day, do not read it as a total** |

**The table sums to exactly 180 — it IS the total, with no undated residual.**
The census reports rows whose `Posted_At` is missing or non-ISO separately; on
this read there were none.

**THIS NUMBER HAS NOW BEEN WRONG FOUR TIMES AND ALWAYS TOO LOW: two, then
eight, then 43, now 180.** Every wrong version was produced the same way — a
count taken once and written down as a standing fact. The 43 was a 2026-08-06
figure that stayed in this file for a week while 137 more comments posted.

**The 08-06 row is the mechanism in miniature, and it is worth more than the
total.** It read `1 by 14:46 UTC`. The real figure is **9**. A point-in-time
read was recorded as a day's count, in a table of day counts, in the same file
that warns against exactly that — and it sat wrong for a week. The hedge "by
14:46 UTC" was *present and correct* and still did not save it, because a
qualified number in a column of unqualified ones gets read as the column.
**Do not put a partial day in this table without marking it partial in the
Posted cell itself** — which is why the 08-13 row above says so twice.

**THE LIFETIME TOTAL IS NOW A ONE-DISPATCH MEASUREMENT. RUN IT, DO NOT
RE-DERIVE IT:**

```
gh workflow run discrepancy-census.yml --ref master
```

`census_discrepancies.py` reads the whole queue, counts through
`ledger.counts_as_posted` (so a row counts if EITHER its status or its
posting evidence says it posted) and buckets by ET day. Read-only: the
workflow carries `GOOGLE_SERVICE_ACCOUNT_JSON` and nothing else, so no billed
call and no post are possible by construction. **Adding the daily rows is not
a substitute** — that is how 43 survived, and the arithmetic agreeing is a
check on a recount, never a replacement for one.

**The 08-07 row said 24 until 2026-08-08 20:45 UTC**, tallied from poster run
summaries. Recounting off `Posted_At` — the column the cap's own counter reads
— gives 25. **Prefer the sheet to the run summaries for any posted count:** the
sheet is what the cap counts, so a sheet count and the cap message corroborate
each other, while a run-summary tally is a separate artifact that can silently
disagree.
- **QUALIFIED 2026-08-11, and the qualification is important.** That rule is
  right about what the CAP counts and wrong as a general claim about truth. On
  ET 08-08 the sheet said 25 and the run summaries said 28; **the run summaries
  were right about what is public**, because three already-`Posted` rows were
  overwritten (see the overshoot bullet under `daily_post_cap`). **Neither
  artifact is authoritative alone — when they disagree, reconcile them rather
  than picking the sheet by rule.**

**THREE posts have failed, not two, and one of the two QIDs was wrong.** All
three are `Unipile 422 / Post cannot be found`. Read directly off
`Posted_Status` for QIDs 258-390 on **2026-08-11 02:10 UTC**:

| QID | Date | Issue |
|---|---|---|
| **327** | 2026-08-07 | #86 — **this line said QID 328. It is 327; QID 328 reads `Posted`.** |
| 312 | 2026-08-08 | #92 |
| **341** | **2026-08-09** | **#98 — NEW, and it sat open and unread for two days** |

**Bound honestly: three failures among QIDs 258-390.** QID 320 and everything
below 258 were not re-read, so "three ever" is a floor, not a census. The
failure summary in the run log carries **no `queue_id`** — only `'failures': 1`
and the error — so a failed row is found by reading `Posted_Status` in the
queue, not from the alert.

~2% of attempts. **Not an aging-out problem:** the posts were 2 days and 7
days old at the attempt, so queue latency is not the mechanism. A 422 on a
specific post ID is external and permanent — the author deleted, privated, or
restricted replies — and the row is correctly never retried. Successes
followed all three, so B2's consecutive-failure count is 0.

**This claim has now been wrong three times and always in the same direction —
always too low, always because a count was taken once and then written down as a
standing fact.** It said two, then eight, now 43. The "eight" was CORRECT when
measured on 08-04 and was overtaken within hours: **35 of the 43 landed in the 48
hours after that line was written.** The two earlier misses had the same shape —
a `dump-rows` run at 15:34 UTC on 08-03 that predated 178/179/180, and three
2026-07-23 rows sitting ~120 rows above 175 where nobody looked.

**Timestamp any queue claim with when it was measured, or do not write it down.**
The queue is long, posted rows are not at the end of it, and it changes under you
while you read. **If you are about to write a total, write the clock time beside
it** — every version of this line that omitted one was wrong inside a day.

**The backlog is still 83 `Approve` + blank `Posted_Status` — and it is a
COMPLETELY DIFFERENT 83.** Measured 2026-08-06 against all 353 queue rows. The
08-04 backlog (QIDs 181-215 + 239-298, queued 07-25 → 08-03) has been drained or
swept; today's is QIDs 257-353, added 08-02 → 08-06, all `Synced`. **The number
did not move and every row in it did.** Do not diff the count and conclude
nothing happened.

**The `verifier_v5` question is CLOSED, and not by anyone deciding it.** An
earlier version of this line said 32 rows at rubric `v1.8` / `verifier_v5` (QIDs
181-215) were marked `Approve`, that the poster would treat them as postable, and
that "whether they should still ship is a live question for the architecture
review, not a settled one." **26 of them shipped on 2026-08-04 and 08-05.**
Confirmed 2026-08-06: every row in QIDs 175-215 reads `v1.8` / `verifier_v5`, and
column U shows 26 `Posted`, 10 `Skipped: expired before posting`, 5 blank.
Current is `v1.24` / `verifier_v8` (rubric bumped at P76, 2026-08-08).
- **The lesson is the mechanism, not the versions.** Flagging a row as an open
  question changes nothing about what the poster does — it reads
  `Reviewer_Decision == "Approve"` and posts. **An open question parked on a
  live `Approve` row resolves itself, in whichever direction the machinery is
  already pointed.** If a decision is genuinely pending, the row has to leave
  `Approve`, or the pipeline has to be paused; a note in this file is not a hold.
- What remains is a quality question about 26 comments already public, not a
  gating one. Judge it from the posted text, not the version string.

**Expiry pressure on the current backlog: none visible, but the margin is ~7
days, not the ~11 first written here.** Measured 2026-08-06.

**Two facts are solid, and neither needs a join:**
- The queue holds **83** `Approve` + `Synced` + blank `Posted_Status` rows,
  counted directly on the queue side.
- **Every one of them has `Engage_Before >= today`, guaranteed by the
  machinery** — `_select_fresh_target` marks any past-due approved row
  `Skipped: expired before posting` (and writes `Comment_Status = Expired` back
  to Scored Posts) at the next wake that evaluates candidates, and wakes fire
  many times a day. A past-due row cannot sit in this backlog.

**The deadline distribution is only PARTLY verified. Earliest observed is
2026-08-13** (Scored Posts row 738, `Approve`, `Actioned = FALSE`), with others
at 08-14, 08-14, 08-16 and three at 08-17, then the bulk running 08-18 → 08-27.
At ~15/day the 83 drain in **5.6 days**, and `_select_fresh_target` sorts
most-urgent-first, so the tightest rows go out first — the 08-13 row posts within
a day, not on day 5. **The conclusion holds: nothing is close to expiring.**
- **RESIDUAL, stated because the first version of this section did not state
  it:** the per-row join from the 83 queue rows to their `Engage_Before` was
  never actually done. What was done is a proxy — reading Scored Posts for
  `Comment_Status = 'Approved'` with `Actioned = FALSE` — and **that proxy is
  not verified equal to the live backlog.** `Comment_Status` is not written back
  when a queue row is superseded, so it can read `Approved` for a row that left
  candidacy long ago. Rows below 700 were never examined at all.
- **This section said "earliest deadline 2026-08-17, 11 days out, ~2x margin"
  and that was wrong.** It came from checking only rows 880-1457 and asserting
  "23 + 60 = 83 exactly, so this is the whole set" — where the 23 was counted and
  the **60 was inferred by subtraction from the answer it was meant to prove.**
  Approved rows exist below 880; row 738 carries a deadline four days earlier
  than the claimed minimum. **A count you derived from the total cannot
  corroborate the total.** The decision did not change, which is exactly why the
  error would have survived.
- **The 12 recent `Skipped: expired before posting` rows are NOT evidence of a
  throughput problem.** They are legacy: queued 07-25/26 while `daily_post_cap`
  was `0`, on posts already ~2 weeks old, and they aged out during the pause.
  That backlog is flushed and the current one is structurally different — fresh
  posts, close to a full 21-day runway (`Engage_Before = Post_Date + 21`,
  `src/scoring.py`). **Do not cite the sweep count as a live cost without
  re-reading the deadlines**; it was cited that way on 2026-08-06 and was wrong.
- Expiry cannot come from bad ordering, only from insufficient total throughput:
  `_select_fresh_target` sorts most-urgent-first, so every post is spent on the
  nearest deadline.

**The whole measured funnel is in `docs/architecture_review_measurements.md`.
Read it before proposing any throughput change.** Its headline: eligible supply
is **~11/day against a posting capacity of ~25**, so supply — not pacing, not
caps, not wake reliability — is the binding constraint as of 2026-08-04.

**Measured 2026-08-06, the funnel now runs at ROUGH EQUILIBRIUM near 15/day.**
New `Approve` + `Synced` queue rows arrived at **15, 15, 16** on 08-04, 08-05,
08-06 (`Date_Added`, QIDs 257-353) against **19, 15, 1-so-far** posted. Queue
latency is therefore ~5.5 days (83 waiting ÷ ~15/day) and the backlog is roughly
static.
- **That 15-16/day is NOT in conflict with "~11/day eligible" — they are
  different stages** and both were measured. Generation was draining its own
  backlog of already-eligible rows over these days, so approved-comment arrivals
  can outrun fresh eligible supply for as long as that lasts. **Do not treat
  15/day as the steady-state supply number**; when the generation backlog is
  gone this should fall back toward the scoring-side rate. Re-measure
  `Date_Added` before relying on it.

**EQUILIBRIUM BROKE ON 2026-08-07: DRAIN NOW EXCEEDS SUPPLY.** The dispatcher
lifted posting to **24/day** against arrivals still around **15/day**. The
backlog is what made 24 achievable, and it is being consumed at ~9/day. This
is the first time the pipeline has been posting-bound rather than supply-bound,
and it is not a steady state — **it ends when the backlog does**, after which
throughput falls to whatever generation delivers.
- **And generation delivered 5 on 2026-08-08, not 15.** The daily cycle
  B4-halted (run `31253262662`, issue #87): 15 of 20 comments dropped, 5
  queued. Root cause was the P57 closer census, fixed by **P76** (master
  `cc081b9`, rubric v1.24) — the 30-day window had never once pruned a row
  because its cutoff predated the repo's first commit, so the scaffold check
  ran as an unbounded ratchet over the whole corpus. **P76 IS NOW
  LIVE-VERIFIED AND IT WORKED.** Measured 2026-08-11 02:10 UTC across the two
  cycles since: drops fell **15 of 20 (75%) → 4 of 18 (22%) → 1**.

  | Cycle | Run | Drops |
  |---|---|---|
  | 08-08 (the halt) | `31253262662` | 15 of 20 |
  | 08-09 | `31308904552` | 4 of 18 — 2× P57 scaffold, 1× P74 visibility, 1× both |
  | 08-10 | `31382556676` | **1** — P59 family allowance |

  P76 confirmed present in the code that actually ran (08-10 checked out
  `dd42883`; `cc081b9` is an ancestor). **Verify the SHA this way, not from the
  log's `Commit:` line — that line is GitHub's runner-image commit, not this
  repo's.** The real SHA is the `git log -1 --format=%H` line below it.
  The 08-09 `[B1-report]` flagged 78% wording reuse, *below* the ~90% baseline —
  informational, not a regression.
- **The P59 family-allowance ratchet is a KNOWN, UNFIXED defect.** During the
  same halt the allowance fell `4 → 3 → 2` as drops shrank the projected batch
  size, retroactively putting an already-legal family over its ceiling —
  `src/generation.py`'s per-row `family_allowance(len(entries) + (len(rows) -
  i))`. It contributed 6 of the 15 drops and never alone, so it was
  deliberately left out of P76 to keep that patch's effect attributable
  (recorded as rejected alternative 3 in the v1.24 entry). **IT HAS SURFACED,
  EXACTLY AS PREDICTED, AND IT IS NOW THE ONLY THING DROPPING ROWS.** The sole
  drop in the 08-10 cycle (`31382556676`) reads `P59 closer family 3 already
  used 2x this run (allowance 2) -- use a different closing move`. Measured
  2026-08-11 02:10 UTC. With P57 fixed, this defect is no longer masked and is
  the next candidate if drop counts climb.

- **`daily_post_cap` BINDS AS OF 2026-08-07. It did not before, and the thing
  that changed was the dispatcher going live, not any cap or pacing cell.**
  **25 posted on ET 08-07 — the cap bound exactly, with nothing left to
  explain.** Counted 2026-08-08 20:45 UTC off `Posted_At` in the queue, which
  is the same column the cap itself counts. From **03:48 UTC** onward every
  remaining wake reported `daily cap 25 reached`. Below the cap the shaping
  limiters were spacing (~9 wakes) and `rolling hourly cap 3` (2 wakes);
  `MAX_POSTS_PER_WAKE` bound only once, one wake posting 2.
  - **THE CAP CAN BE EXCEEDED, AND WAS — 28 POSTED ON ET 08-08 AGAINST A CAP
    OF 25.** Measured 2026-08-11 02:10 UTC by enumerating all 154 poster runs
    since ET 08-08 programmatically and bucketing by ET, then cross-referencing
    every queue_id against the sheet. **Three rows that had posted — QIDs 279,
    310, 322 — were overwritten to `Skipped: superseded (P78 author weekly cap;
    week of ... already engaged by QID ...)`.** The cap's counter read
    `Posted_Status.strip() == PS_POSTED` and nothing else, so those three
    stopped counting. 28 − 3 = 25 exactly, no residual. The cap bound three
    wakes late: real 25th post at 00:30:54Z, first `daily cap 25 reached` at
    02:30:54Z.
    - **THIS MECHANISM IS CLOSED AS OF 2026-08-13 — see `src/ledger.py`.**
      Every count is now the UNION of `Posted_Status` and the posting
      EVIDENCE (`Posted_Comment_ID`, which only a successful post ever
      writes): a row counts if EITHER says it posted, so no single source can
      LOWER a count. **It said "MAXIMUM" until 2026-08-13 and the first
      implementation took one** — `max(|A|,|B|)` equals the union only when
      one set contains the other, so a day holding both an evidence-only and a
      status-only row undercounted and the cap failed to bind. Caught by a
      cold review. **The word is the error; do not reintroduce it.** **Reproduced
      in miniature, not replayed:** the test fixture is two rows, and no cap of
      25 is exercised. Nothing re-runs the 08-08 day; the mechanism is
      demonstrated, the day is not. **What is closed is the UNDERCOUNT, not the
      writer** — read the bullets below before concluding anything else was
      fixed.

    | ET day | Posted | Rows not reading `Posted` | Cap |
    |---|---|---|---|
    | **08-08** | **28** | **3** | **overshot by 3** |
    | 08-09 | 25 | 0 | bound correctly |
    | 08-10 | 25 | 0 | bound correctly |

    - **THE PACING CODE IS CORRECT. DO NOT PATCH IT.** `_queue_rows()` reads the
      whole tab, `posts_this_wake` covers within-wake, one account, no duplicate
      queue_ids, no race. A working gate was fed an overwritten count.
    - **THE WRITER IS IDENTIFIED, 2026-08-13: IT WAS A PRIOR SESSION OF THIS
      ASSISTANT, AND IT LOGGED ITSELF.** Two `Cycle_Status = TRIAGE` rows dated
      2026-08-08 in the **Run_Log tab** record a manual author-cap backlog
      sweep and name the rows individually: *"QID 279 (row 280, wk 07-27, by
      289); QID 310 (row 311, wk 07-27, by 314+285); QID 322 (row 323, wk
      07-27, by 257)"*, with QID 313 (row 314) in the preceding row. The
      engaging QIDs in that log match the `Posted_Status` text on the live
      rows exactly. It even records the method: *"Edits made via API/MCP
      (onEdit does not fire on that path)."*
      - **The repo search was CORRECT and USELESS.** `already engaged by` and
        `Skipped: superseded` really do return zero hits across `.py`, `.gs`,
        `.js` and workflows; there is no `PS_SKIPPED_SUPERSEDED` constant, and
        P78's real cap in `src/scoring.py` really does run at scoring time and
        never touch queue `Posted_Status`. **All true, and it pointed away
        from the answer**: the string was typed by an agent following the
        `breaker-triage` skill, so no amount of grepping the repo could find
        it. **When a repo-wide search comes back empty, the next question is
        who writes WITHOUT committing code** — a session, a human in the UI, a
        script run once — not "therefore it is external".
      - **AND THE SWEEP'S OWN VERIFICATION MISSED IT.** That log says the
        eleven cells were *"all blank BEFORE, all read back after"*. For these
        three that is false: they carry `Posted_At` of 17:31, 19:23 and 19:59
        ET on 2026-08-08 with real `Posted_Comment_ID`s, so they read `Posted`,
        not blank. The sweep suppressed rows it believed were pending
        candidates and overwrote three that had already gone out — most likely
        acting on a snapshot read before those wakes posted. **A read-back that
        confirms your own write is not a read-back.** Check the before-value at
        the moment of writing, not from an earlier fetch.
      - **WHERE TO LOOK NEXT TIME: the Run_Log TRIAGE rows — but they are NOT
        complete.** For this sweep they were written correctly and in detail,
        and for five days nobody read them while this file said the answer
        needed Sheets version history. **Read them first.**
        - **They are not "the record of every hand edit" — this bullet claimed
          that on 2026-08-13 and the P60 sweep below disproves it:** 34 rows
          reset with no entry at all. Four of five sweeps logged is good odds,
          not a guarantee, so **a missing TRIAGE row is not evidence that an
          edit did not happen.** Fall back to the queue's own columns —
          `Reviewed_At` and `Date_Added` date a block, `Posted_At` and
          `Posted_Comment_ID` say whether it cost anything.
    - **THE "2026-08-04 SIGHTING" IS RESOLVED, 2026-08-14 — and its date, its
      count and its framing were ALL wrong.** It is **34 rows, QIDs 141-174**
      (sheet rows 142-175), and they were written **on or just after
      2026-07-26**. 08-04 is only when somebody looked.
      `docs/handoff_2026-08-04.md:55` says 26 and is left uncorrected as the
      dated record it is; **34 is the number to use.**
      - **The batch is identified beyond reasonable doubt.** All 34 carry
        `Reviewed_At = 2026-07-25T23:04:49` and `Date_Added = 2026-07-25`, one
        contiguous block ending immediately before QID 175 (which posted
        08-02). Run_Log **row 24** (2026-07-26, `TRIAGE`) is an inspection-gate
        entry on exactly that batch: *"Three findings from reading all 34
        comments … The 34 comments stay queued and approved but MUST NOT post
        as-is."* Row 25 then ships P60. Count, date and stated intent agree.
      - **This file searched the wrong window and said so confidently.** The
        superseded reading: *"there is NO `TRIAGE` row on 2026-08-04 (Run_Log
        rows 28-36 are all `OK`)"*. Both halves true, and irrelevant — rows
        28-36 span 07-28 → 08-04, days AFTER the write. **A point-in-time
        observation was hardened into the date of the event**, which is this
        file's single most repeated error, committed here against its own
        standing warning about exactly that.
      - **THE STRING WAS NEVER ANOMALOUS — there are FIVE of these sweeps, not
        two sightings.** Hand-writing `Skipped: superseded (...)` over
        `Posted_Status` is the project's **documented manual-reset path**;
        Run_Log row 14 calls it that in those words. Four of five are logged:

        | Sweep | Run_Log entry |
        |---|---|
        | v1.6.4 refresh | row 14 (07-22) |
        | P57 closer reset — 31 rows | row 17 (07-24) |
        | P59 closer-family reset — QID 98-140, 39 rows | row 22 (07-26) |
        | **P60 frame reset — QID 141-174, 34 rows** | **NONE** |
        | P78 author weekly cap — 11 cells | rows 44-45 (08-08) |

        So the 08-08 sweep logging itself was the **rule, not the exception** —
        the opposite of what this bullet used to guess.
      - **NOTHING PUBLIC WAS OVERWRITTEN BY THIS ONE.** `Posted_At` and
        `Posted_Comment_ID` read directly across all 34 rows on 2026-08-14:
        both entirely empty, every row `Synced`. It hit only never-posted
        candidates — unlike 08-08, which hit three that had already gone out.
        **The one unlogged sweep is the only harmless one**, and the damaging
        one logged itself in detail. Do not read the gap as a cover-up; read
        it as evidence the logging discipline is real but not total.
      - **Sheets version history was never needed, and it is NOT readable from
        here.** Checked 2026-08-14: neither the Sheets connector nor the Drive
        connector exposes a revisions endpoint — Drive returns `modifiedTime`
        only, with no revision list and no `lastModifyingUser`. Every answer
        above came from the Run_Log and the queue's own columns.
    - **Do NOT write a guard against "the supersede writer" — there is nothing
      in the repo to guard.** That fix was proposed before the search was run
      and is withdrawn. **Identify the writer first** (Apps Script trigger vs. a
      hand edit or a prior session's ad-hoc remediation); the fix differs
      completely between those. **NEEDS A HUMAN:** Sheets **version history** on
      `Comment_Review_Queue` for QIDs 279, 310, 322 names the editing account
      and timestamp in one look.
      - **RESOLVED 2026-08-13 — see the identification bullet above.** The
        Ledger still does not guard against the writer and was never built to:
        it counts evidence the writer leaves alone, which bounded the damage
        without needing to know who it was. That turned out to be the right
        call for a second reason — **the writer was one of our own triage
        sessions, so a guard against "an external writer" would have been
        aimed at the wrong thing entirely.** QID 313 (never posted) is
        explained by the same log: the sweep targeted *candidates*, and three
        of them had already posted.
      - **What DID change: the next occurrence announces itself.** The poster
        opens a GitHub issue naming the Queue_IDs whose status and evidence
        disagree, and the text written over them. It runs before the cap gate
        and the sentinel latch — which is what 08-08's wakes were exiting at —
        but **NOT before the breaker latch**, so a latched breaker silences it
        until a human clears the latch. **Two sightings have been lost to
        nobody looking; the third will not be.** Watch the repo.
      - **THE THREE ROWS ARE REPAIRED, 2026-08-13.** `Posted_Status` on
        sheet rows 280/311/323 (QIDs 279/310/322) restored to `Posted` by
        hand, with an audit line in `Human_Review_Notes` naming the overwrite
        and pointing at version history. **Verified by census run
        `31730660959`: 0 disagreeing rows, both kinds zero** — so the alarm
        ships silent and its first fire will be a real event.
        The standing rule if it ever fires again: **repair the rows, do not
        widen the filter.** Evidence-without-status is never benign, so it is
        reported every wake by design rather than aged out. If the alarm is
        ever quiet while such a row exists, the alarm is broken.
    - **P78 prevented nothing here.** All three rows had already posted, so the
      author genuinely *was* over-engaged; superseding afterwards removed the
      evidence, not the exposure.
    - **Consequence that outlives the incident: the sheet UNDER-RECORDS what is
      public.** Three comments are live on LinkedIn with no `Posted` row. This
      qualifies the "prefer the sheet to the run summaries" rule above — the
      sheet is authoritative for what the *cap counts*, but on 08-08 the run
      summaries were the truer record of what actually shipped. **Neither
      artifact is authoritative alone. Reconcile them.**
      - **CLOSED 2026-08-13.** The reconciliation is performed by the code
        every wake, and the three rows were repaired by hand the same day, so
        **the sheet no longer under-records what is public** — census
        `31730660959` reads 0 disagreements across all 418 queue rows. The
        rule this incident produced still stands: when two artifacts disagree
        about what posted, reconcile them; do not pick one by policy.
    - Bounded on Brent's testing account. **Not bounded if `unipile_account_id`
      moves to Derek** — same pairing already flagged as the highest-consequence
      cell in the sheet.
  - **A FAILED ATTEMPT DOES NOT CONSUME A CAP SLOT.** Read from the code
    2026-08-08, not inferred, and **still true after the 2026-08-13 counting
    change**: a `Failed:` row matches neither source — the status is not
    `Posted`, and the failure path writes no `Posted_Comment_ID`, so there is
    no evidence to count either. Re-verified by reading both predicates.
  - **This bullet said "24 posted, and the gap to 25 is almost certainly the
    failed attempt consuming a slot." BOTH HALVES WERE WRONG and they
    cancelled.** The 24 came from tallying poster run summaries and was one
    short; the slot-consumption mechanism does not exist. Two errors produced
    a coherent-looking story, and the entry even flagged itself as "arithmetic,
    not a verified read" — **that hedge did not help, because the arithmetic
    was reconciling a gap it had invented.** When a number and a mechanism
    disagree, re-count first; do not reach for a mechanism that closes the gap.
    The corrected reading needs no mechanism at all.
  - **The superseded reading, kept because the direction of the error matters.**
    Until 2026-08-07 this bullet said the cap "DOES NOT BIND" and that
    throughput ≈ `in-window wakes × 2`. **That was correctly measured on
    2026-08-06** — 19 posts on 08-04 ET, 15 on 08-05, cap never reached, 7 of 8
    in-window wakes stopping on `per-wake ceiling 2 reached` — and it was
    overtaken the next day by a change to a *different* subsystem. **A
    throughput claim is a property of the whole wake-supply-pacing stack; any
    one of them moving invalidates it.** Re-count, do not re-reason.
  - **The superseded derivation, kept because its failure is instructive.** It
    read: window 08:00-23:59 ET (959 min), uniform 20-40 min spacing (mean 30,
    `MIN_GAP_HARD_FLOOR_MIN = 20` under it) allows ~32/day; cron
    `7,22,37,52 12-23,0-4` schedules 68 wakes/day, at ~37% that is ~25 wakes ×
    `MAX_POSTS_PER_WAKE = 2` = 50; `MAX_POSTS_PER_HOUR = 3` over 16 window-hours
    allows 48; so throughput ≈ `min(32, 50, 48)` = ~32. **The spacing and hourly
    terms were fine. The wake term was carried over from the OLD 22-slot cron
    and was ~60% too high** — see the wake-reliability bullet below. `min()` is
    only as good as its worst input, and this one silently picked the wrong
    binding constraint.
  - **Never derive throughput when you can count it.** `gh run list
    --workflow=poster.yml` plus the `'posted': N` line in each run's log gives
    the real number in one pass, and it disagreed with three successive
    derivations in this file.
  - **This bullet has now been wrong twice, in both directions**, and both times
    for the same reason — a pacing cell moved and the derived sentence was
    carried forward. It said "a cap of 25 cannot bind" (true at 540 min /
    50-140), then "~25/day expected, the cap sits *on* the mean, half of all days
    land under 25" (true at 720 min, but the cell was already `23:59`).
    **A pacing change silently rewrites what every cap in this table means —
    re-derive from the Config tab, never edit the number in place.**
  - **None of this is the live constraint.** Eligible supply is ~11/day
    (`docs/architecture_review_measurements.md`), so the pipeline is
    supply-bound at roughly a third of even the cap. Raising throughput
    machinery moves nothing until supply moves.
- **`weekend_post_cap` is `25` as of 2026-08-04 — 25/day is now an EVERY-day
  number, not a weekday one.** It was `3` for most of 2026-08-04 and this file
  said so; Brent raised it the same afternoon, asked and confirmed.
  `src/poster.py:68` still swaps the cap on `weekday() >= 5`, it just swaps to
  the same number now — so **the key no longer encodes any weekend/weekday
  difference.** If weekends should ever differ again, this is the cell, and the
  swap logic is already there waiting for it. Both caps are BLOCKED keys:
  `sheet_maintenance.py` refuses them in either mode, so either one moving is
  always a deliberate hand edit, never drift.
- **Poster wakes fire at ~10% of the cron. That measurement still holds; the
  "binding constraint" half of it STOPPED BEING TRUE on 2026-08-07**, when the
  dispatcher started supplying ~32 `workflow_dispatch` wakes/day that the drop
  policy does not touch. The scheduled cron is now the backstop, and its ~10%
  is the floor throughput falls to if the Worker dies — not the live limit.
  Everything below is still the correct way to MEASURE the rate; only its
  consequence changed. Original wording, kept for the reasoning:
  **~10% of the cron, and this IS the binding constraint.** **The ~22% this bullet said until 2026-08-07 was wrong: it
  counted `workflow_dispatch` runs as scheduled ones**, and this session
  dispatched a lot of them by hand. `gh run list` does not separate the two
  unless you ask it to — **always filter `--event=schedule` when measuring
  reliability, or you are measuring your own manual triggers.**
  Scheduled-only creation against the 68-slot cron: **08-04 fired 7, 08-05
  fired 9, 08-06 fired 6 — ~10%.** **The rate FELL when the cron got denser,
  while the absolute number of wakes ROSE** (vs ~8/day mean on the old 22-slot
  cron) — GitHub drops more aggressively at higher scheduled frequency.
  - **An external dispatcher now exists: `dispatcher/` (Cloudflare Worker +
    Cron Triggers), built 2026-08-07.** It drives `poster.yml` through
    `workflow_dispatch` every 30 min across the window (~32/day), which is not
    subject to the drop policy. **`poster.yml` keeps its own cron as a
    backstop** — if the Worker dies, throughput falls back to ~10% rather than
    to zero.
    **IT IS LIVE. Measured 2026-08-08 11:01 UTC** — `gh run list
    --workflow=poster.yml --json event` shows a clean 30-minute
    `workflow_dispatch` cadence across the whole ET 08-07 window, **32 dispatched
    runs**, alongside the cron runs firing independently. **This bullet said
    "inert until someone completes `dispatcher/README.md` steps 1-6" and that
    is now false** — someone completed them. The sentence that followed it,
    "nothing in the repo can tell you whether that happened", was the real
    defect: it is wrong, and it is why the state went unnoticed. **Filtering
    `gh run list` by `--event=workflow_dispatch` tells you in one call**, and
    the effect is not subtle — throughput went 15/day → 24/day and put the
    pipeline on its `daily_post_cap` for the first time.
    **`wrangler` does not install on Brent's machine** — every download over
    ~20 MiB fails TLS decryption in Node, Python AND curl alike, which is a
    middlebox, not npm. Route A in that README is the dashboard path and
    needs no CLI.
    `poster-canary.yml` can: it counts dispatched runs in the trailing 24h and
    opens an issue below the floor.
    - **It cried wolf twice (2026-08-15/16, issue #208) and the fix is on
      master (`0b17748`, PR #211).** Both firings reported *exactly 0*
      dispatched runs while the dispatcher was healthy at 34-35/day throughout
      — the runs on either side read 35. Cause: the GitHub Actions runs API is
      eventually consistent and can return a **200 with an empty
      `workflow_runs` array** while `total_count` still reports the real
      backlog. `raise_for_status()` passes it through and it counted as 0,
      tripping the floor. **`_dispatched_runs_since` now reports an empty page
      as unknown (`None`), not 0** — an empty page is never a real state for a
      workflow that fires `workflow_dispatch` every 30 min (runs retained ~90
      days), so even a dead dispatcher returns a full page of historical runs,
      all outside the window, which is a *true* 0 that still alerts. **A green
      canary run does NOT prove this path** — the next live run (13:57 UTC,
      `0b17748`) got a normal non-empty response; the blip branch is transient
      and is covered only by the mutation-verified test, not by any live run.
    - **The lesson, not the versions: an "exactly 0" reading against a healthy
      backdrop is an API artifact, not a stoppage.** A real outage decays a
      count and eventually drags the *post* count down too; here posts stayed
      at 9-10. When the two halves disagree, suspect the read before the
      dispatcher.
  - **Mind the day boundary when combining these numbers.** Wake counts here are
    per UTC day (what `gh run list` gives you); posting counts and the cap are
    per **ET** day, and the window straddles midnight UTC. An earlier version of
    this line paired "15 wakes" (UTC 08-05) with "~8 in-window" (ET 08-05) as
    though they described the same day. They do not: ET 08-05 had 8 in-window
    wakes and all 8 posted; UTC 08-05 had 13. Both halves matter: cutting cron density would raise the percentage
  and lower the throughput, so **do not "fix" the rate.**
  - **This supersedes the ~37% figure below for all capacity arithmetic.** That
    number was measured honestly against the OLD `*/30 12-22` cron and stayed
    true of it; it was then reused in a derivation about the NEW cron, which is a
    different denominator and a different drop regime. **A reliability
    percentage is a property of a specific schedule, not of the repo.**
  - The old measurement, retained because it is what the ~37% refers to.
    Counted 2026-08-04 over ten days against `*/30 12-22` (22 scheduled/day):

  | Date | Wakes fired | Rate |
  |---|---|---|
  | 07-25, 07-26 | 10, 10 | 45% |
  | 07-27, 07-28 | 6, 7 | 27-32% |
  | 07-29, 07-30, 07-31 | 8, 7, 7 | 32-36% |
  | 08-01, 08-02 | 10, 10 | 45% |
  | 08-03 | 6 | 27% |

  **Mean ~37% ON THAT CRON — and never once near 5%.** (Everything from here to
  the end of this bullet describes the old 22-slot schedule. The live number is
  ~10%; see the top of this bullet.) An earlier version said "1 wake fired on
  08-03 (~5%)" and called wake reliability the
  binding constraint. Both were wrong. The `1` was a count taken **mid-afternoon
  on 08-03** — true for the hours elapsed, then written down as a full day. Same
  point-in-time-read error as the posted-count above, made the same day.
  - **What this changes:** at ~37% we sit **above** the ~25-30% knee where the
    day starves, so throughput was governed by the old 50-140 spacing in a
    540-min window (~6/day expected), not by dropped wakes. 08-03 delivered 4
    posts against ~6 expected — wake drops cost ~2/day, they did not cause the
    2-comments-ever picture. **That picture was itself a measurement artifact.**
  - Throughput ≈ `min(spacing, in-window wakes × MAX_POSTS_PER_WAKE,
    window-hours × MAX_POSTS_PER_HOUR)`. **The middle term is the one that
    binds, measured 2026-08-06: ~8 in-window wakes × 2 = ~16, delivered 15.**
    An earlier version of this line put "~37% reliability on the new 56-slot
    cron gives ~21 wakes → ample capacity for 25" — **wrong twice over**: the
    cron has 68 slots not 56, and the 37% belonged to the old schedule. Still
    never infer posting volume from the cron; count actual runs.
  - The cron is `7,22,37,52 12-23,0-4` as of 2026-08-04 (was `*/30 12-22`, then
    briefly `*/15`). **The offset minutes are deliberate:** `*/15` put all four
    hourly wakes on `:00/:15/:30/:45`, the most contended minutes on GitHub's
    scheduler, which is when runs get dropped. Mitigation, not a fix. **It was
    justified by the bogus 5% figure — it is probably still a small win, but it
    was not the emergency it was sold as.**
  - **The external-scheduler trigger this file set was CROSSED and then ACTED
    ON — the scheduler is built (`dispatcher/`, 2026-08-07).** The rule was:
    build an external `workflow_dispatch` scheduler if measured reliability
    ever falls below ~25%. It read ~22% on 2026-08-06 and the call at that
    moment was "not yet", because the threshold was **a proxy for harm and the
    harm was not occurring** — at ~15/day the backlog clears in 5.6 days
    against an earliest deadline 11 days out. **Two things then changed that
    answer, and neither was the number itself.** The 22% turned out to be ~10%
    once dispatched runs were excluded, so the proxy had been under its
    threshold by more than twice the margin measured. And the user asked for
    the backlog to be caught up. **State a proxy as a proxy — when it fires,
    re-check the thing it stood for rather than acting on the number**; here
    the re-check is what found the measurement error, not the decision.
  - **The cheaper lever, if throughput is ever actually wanted, is
    `MAX_POSTS_PER_WAKE` (`src/pacing.py`), not more wakes.** **STALE AS OF
    2026-08-07: it is no longer the term that binds — `daily_post_cap` is, and
    raising this constant would now move nothing.** The rest of the bullet
    describes the pre-dispatcher regime. Raising 2 → 3 would have lifted
    ~15/day to ~22/day with
    `MAX_POSTS_PER_HOUR = 3` still backstopping burstiness, which is the job
    that constant was given when the per-wake ceiling was cut 4 → 2. **It is a
    CODE constant, not a Config key** — verified absent from the Config tab
    2026-08-06, so unlike a pacing default the edit is real and not inert.
    Considered and deliberately NOT taken on 2026-08-06: no deadline pressure
    justifies trading a 3-in-seconds burst pattern on a live account for
    latency. Revisit if supply rises or the expiry margin shrinks.

- **Alerting opens a GitHub ISSUE as of 2026-08-04. It is no longer silent, and
  it needs no secret.** `run_log.alert()` posts to
  `/repos/{GITHUB_REPOSITORY}/issues` using the per-run `GITHUB_TOKEN`; both
  workflows grant `issues: write`. **Watch the repo and you get the mail.**
  - **IT HAS NOW FIRED IN PRODUCTION, TWICE, AND THE LIVE PATH IS PROVEN.**
    Measured 2026-08-08 11:01 UTC: **issue #86** (2026-08-07 14:31 UTC, a poster
    `Post attempt failed` — Unipile 422 on a deleted or restricted post) and
    **issue #87** (2026-08-08 10:50 UTC, `Daily cycle FAILED`, the P76 B4 halt).
    Both carry the run summary and a link to the run, both opened as real issues
    rather than PRs, and **both were still open and unread when found** — which
    is the part to act on. Watching the repo is the delivery mechanism and
    nobody was watching.
    - **This bullet said "never fired in production… unproven end to end",
      correctly, on 2026-08-06.** It was overtaken within 36 hours. The
      reasoning attached to it was sound and is worth keeping: a quiet repo
      means "nothing has failed yet", never "alerting works". That inference is
      no longer needed — the path is now demonstrated — but the shape of the
      error is the same one this file keeps making: **a negative observation
      written down as a standing property.**
  - **The history matters, because it was the largest gap in this project.**
    For ~3 weeks live, all six `ALERT_*` SMTP secrets were unset — five never
    existed at all. Every alert went to an Actions log nobody reads while the
    run exited 0 with a green check: a B2 latch, a stale posting sentinel, a
    poster abort, all invisible. SMTP was never going to be configured, so it
    was replaced rather than filled in.
  - **`alert()` must never raise, and the blanket `except` is load-bearing.**
    Callers alert from inside `except:` blocks (`main.daily`'s handler,
    `main.py:291`'s abort path). The old SMTP path could raise
    `SMTPAuthenticationError` from there and **replace the failure being
    reported** — so a misconfigured mail server would have been worse than no
    mail server. Every branch prints, so the Actions log stays complete.
  - **Recurrences comment on the existing open issue, they do not open a new
    one.** A latched breaker alerts on every wake; at 25 wakes/day that is 25
    identical issues burying the one that matters.
  - **`/issues` returns pull requests too.** The `pull_request` filter in
    `_open_alert_issue` is not defensive noise: without it a PR whose title
    matched would swallow every later alert as a comment on itself, and the
    alert would look delivered while being invisible. Mutation-verified.
  - **`ALERT_EMAIL_TO` was set on 2026-08-04 and then deleted** when the design
    changed to Issues. If you see it referenced anywhere, that doc is stale.
  - **What has NOT changed:** #54 fixed B2, which until then **could never trip
    on a live queue** (the failure-streak counter — `_consecutive_failures`
    then, `ledger.AccountLedger.failure_streak` since 2026-08-13 — sorted by
    `Posted_At` while the
    failure path wrote only `Posted_Status`, so every `Failed:` row sorted to
    the front on the `""` key and the function returned 0 whenever any post had
    ever succeeded). B2 is newly live — it now has somewhere to fire.
- **`verifier_enabled` being absent means Stage 4 is NOT paused.** An operator
  pause was built for it in July and never switched on; anything claiming
  "Stage 4 is paused" is repeating an intention, not a measurement. Since P71
  the stage cannot reject anything anyway (see below), so `TRUE` is probably
  right — but it is true by omission, which is not the same as by decision.
- Do not flip `generation_enabled` or `verifier_enabled`, or raise
  `daily_post_cap`, without being asked. `sheet_maintenance.py` refuses to
  touch any of them in either mode, for that reason.
- **The Config tab is authoritative at runtime and nothing keeps it in step
  with the code by itself.** `verifier_version` sat at `verifier_v5` through
  the v6 bump because `check_verifier_identity` compares the code default to
  the prompt and cannot see the sheet. It went out of step again at P75 and was
  hand-edited to `verifier_v8` on 2026-08-03; sheet and code now agree. The
  identity check still cannot see the sheet, so this will drift again on the
  next bump — the check is not a safety net for this.
- **Changing a `raw.get()` default in `src/config.py` is a NO-OP for any key the
  sheet defines.** The sheet wins, always. PR #54 shipped new pacing defaults
  (`08:00`/`20:00`/`20`/`40`) while the Config tab defined all four of those keys
  at the old values — merged alone it would have been **completely inert while
  its title claimed ~25/day**, and the tests would all have passed, because no
  test can see the sheet. Caught 2026-08-04 only by reading the Config tab
  directly. **Before merging anything that edits a default: read the sheet and
  check whether that key exists there.** If it does, the code change is
  documentation and the sheet edit is the actual change.
- **Stage 4 is ADVISORY as of P71.** It writes `Approve` for every comment
  unconditionally and returns a wording-reuse flag; it cannot kill a comment.
  Seven of its eight tests were duplicates of rules in
  `prompts/generation_system.md` and were cut. **The cost is recorded as V1 in
  the defect register:** those seven meaning-level rules now have exactly one
  enforcement locus, the generator's own compliance, and nothing downstream
  re-checks them. If comment quality degrades, look there first.
- **B1 now trips on the FLAG rate, not the kill rate** — the kill rate is
  structurally `0.0` forever, so a breaker keyed to it could never fire.
- The account owner is **Derek Luebbe**. Decisions about his own voice are his,
  not ours — when a rule is a taste call rather than a defect, surface it,
  don't settle it. **Check `unipile_account_id` before claiming where a comment
  would land:** **re-measured 2026-08-06 (`account-health.yml`, run
  `31058615121`, ALL PASS), it resolves to Brent Azcuna's testing account, not
  Derek's** — `comments would post as: Brent Azcuna (@Brent Azcuna)
  [publicIdentifier: brentazcuna]`. Agrees with run `30826389396` of 2026-08-03.
  That is a measurement, not an inference: dispatch that workflow rather than
  reasoning about the cell.
  **Staying on the testing account is Brent's decision of 2026-08-03**, asked
  and confirmed, not an unfinished migration. Do not "finish" it. It is one edit
  away from becoming Derek's real account, and with `daily_post_cap = 25` and 42
  comments already approved, that edit is the single highest-consequence cell in
  the sheet.
  - **`rQIliTedRbOpg93c7373TA` is the CURRENT value and it is BRENT'S testing
    account.** Until 2026-08-06 this bullet named that same ID as the migration
    *target* — "the handoff's unpause list moves it to `rQIliTedRbOpg93c7373TA`
    and that step is deliberately not taken" — which read as though the live cell
    held something else and Derek's account was one paste away. It is the
    opposite: the cell already holds that ID, the Config note beside it says
    "Brent Azcuna's LinkedIn (testing account, confirmed 2026-07-18)", and run
    `31058615121` confirms the identity it resolves to. **Derek's account ID does
    not appear anywhere in this file, and should not be written into it** — the
    migration is a decision, not a lookup.

## Do not add a fifth surface

Four surfaces are model-facing and must agree:

| Surface | Reaches the model as |
|---|---|
| `rubrics/comment_rubric_v1_XX.md` | embedded **verbatim** into the generation prompt (`{{RUBRIC}}`, `src/generation.py:291`) |
| `prompts/generation_system.md` | the generator's system prompt |
| `prompts/repair_system.md` | the mechanical-repair pass |
| `prompts/verifier_system.md` | the verifier's system prompt |

`src/surface_preflight.check_surfaces()` mechanically checks parity across
them. Anything stating a rule **outside** those four has no parity
check and will drift silently — that is the QID 116 mechanism (a rule
outliving its removal in one surface while another still enforced it) and the
reason for the v1.2 and v1.4 project-instruction fixes. This file is not a
place to restate a rule; link to where it lives.

**The check count used to be written here and it said `(7 checks)`. It ran
nine, and had for a long time.** The number is now deliberately absent rather
than corrected: a count is a fact about code restated in prose, which is the
exact thing this section warns about, and it went stale here the same way.
Read `check_surfaces()` if you need it.

**`CONTEXT.md` is checked too as of P88, and it is NOT a fifth surface.** It
states no rules — it names concepts and points at where each is enforced,
which is what keeps it outside the four. But it does state *facts about code*,
and until P88 nothing read it: PR #123 put a `Scrape Result` entry in it
describing a frozen dataclass that does not exist — a claim that was not stale
but **never true**. Every term there now carries a `<!-- binds: verb:target -->`
comment that `check_domain_glossary` resolves by importing or calling the thing
it names, and a term with no binding is itself a problem. **Adding a term to
`CONTEXT.md` now costs one binding line**; that is the whole price of keeping
the glossary honest.

**Not every rule lives on all four.** `prompts/verifier_system.md` deliberately
no longer states the eight closer families — P71 removed that test from it — so
`check_closer_family_names` compares the other two surfaces and **inverts** for
the verifier: it asserts the list is ABSENT there. Putting it back would be a
fourth copy that nothing compares, which is the same drift mechanism wearing a
helpful face. The check will tell you; read what it says before "fixing" it.

## Editing rules

- **Every rubric, prompt, or mechanical-check edit goes through the
  `rubric-patcher` skill.** Not "when it's a big change" — always. An
  undisciplined edit to these files is how this pipeline drifts.
- **Read `docs/comment_defect_register.md` before contradicting a documented
  finding.** It is the record, and it has been right against a later,
  more confident diagnosis (see C7b).
- Prose in a rubric is not enforcement. If a rule is not in code or in a
  model-facing surface, say so explicitly rather than implying it is enforced.

## Verification

- **`KNOWN_SURFACE_PROBLEMS` (`tests_logic.py`) is a frozen equality baseline,
  not a TODO list.** Adding an entry asserts the defect is acceptable. Never
  add one to make a build green.
- **Green alone proves nothing.** Mutation-verify every new check: break it
  deliberately and confirm a named test fails. Verify by **diffing the file**,
  not by trusting a success counter — a mutation that renames a symbol raises
  instead of changing behaviour and reports a false SURVIVED, and a regex
  applied to a whole file hits the first match anywhere, not the one you meant.
- A boundary asserted in rubric prose is not tested until a test discriminates
  it. P70 shipped a stem-matching mutant that survived the entire suite because
  the boundary existed only in prose.
- `run_suites.py` floors are minimums. Raise them when adding tests; lowering
  one is a deliberate, explained edit.

## Writing rules for the model

- **P61 — never put a worked positive example in a model-facing surface.**
  Measured: example text was reproduced **15 times across 62 comments**, against
  ~0 for banned text. Examples become templates. Negative examples are safe (a
  banned construction cannot become a template — copying it fails).
- The same applies to illustrations inside a prohibition: P68 found that every
  place telling the model not to import meeting vocabulary named meetings to
  make the point, and that was the import.
- **Exceptions default closed.** An exception fires only on explicit evidence
  and takes the safe branch when ambiguous.
- **State a proxy as a proxy.** A heuristic gets a written note saying what it
  approximates and what it knowingly misses, so future exceptions have a
  principle to appeal to rather than a pattern to argue with.

## Cost

`test_stem_ablation.py` and `probe_generation.py` make **live billed API
calls**. Never run either to "check something quickly" — confirm first.

## Where to read next

`docs/comment_construction_guide.md` — the full surface map, the
canonical-source rule, and what the preflight does **not** cover. Read it
before touching any of the four surfaces. Referenced deliberately rather than
`@`-imported: an import would load its ~2.9k tokens into every session, and it
is only needed when actually editing a surface.

