# CLAUDE.md forensics archive — closed incidents

**Purpose.** This is the on-demand archive for CLOSED-incident forensic detail
that used to live in `CLAUDE.md`'s "Live state" section and taxed every turn.
Moved out 2026-08-26 for token efficiency (see memory
`github-is-the-resume-tracker`). CLAUDE.md keeps the durable guardrail each of
these produced; the blow-by-blow lives here and is read only when an
investigation needs the history.

**Nothing here is live state.** Every dated measurement below is a snapshot at
the time it was taken. For live values, re-read the sheet Config tab. For
current work, open pinned GitHub issue #319.

---

## Posted-count saga (43 → 180) and the point-in-time-read error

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
| **2026-08-06** | **9** | said "1 by 14:46 UTC" until 2026-08-13 |
| **2026-08-07** | **25** | 203-364, interleaved — first day the cap bound, and it bound exactly |
| **2026-08-08** | **28** | OVER the cap of 25 — see the overshoot section below |
| 2026-08-09 | 25 | 323-384, interleaved — cap bound |
| 2026-08-10 | 25 | 339-390, interleaved — cap bound |
| 2026-08-11 | 10 | census count only; per-row IDs not enumerated |
| 2026-08-12 | 9 | census count only |
| 2026-08-13 | 7 | by 18:40 UTC — a partial day, do not read it as a total |

The table sums to exactly 180. The census reports rows whose `Posted_At` is
missing or non-ISO separately; on this read there were none.

**THIS NUMBER WAS WRONG FOUR TIMES AND ALWAYS TOO LOW: two, then eight, then
43, now 180.** Every wrong version was produced the same way — a count taken
once and written down as a standing fact. The 43 was a 2026-08-06 figure that
stayed in the file for a week while 137 more comments posted.

**The 08-06 row is the mechanism in miniature.** It read `1 by 14:46 UTC`. The
real figure is **9**. A point-in-time read was recorded as a day's count, in a
table of day counts, in the same file that warns against exactly that — and it
sat wrong for a week. The hedge "by 14:46 UTC" was present and correct and
still did not save it, because a qualified number in a column of unqualified
ones gets read as the column. Do not put a partial day in a total table without
marking it partial in the count cell itself.

**The 08-07 row said 24 until 2026-08-08 20:45 UTC**, tallied from poster run
summaries. Recounting off `Posted_At` — the column the cap's own counter reads
— gives 25. Prefer the sheet to the run summaries for any posted count — with
the 08-08 qualification below.

- **QUALIFIED 2026-08-11.** That rule is right about what the CAP counts and
  wrong as a general claim about truth. On ET 08-08 the sheet said 25 and the
  run summaries said 28; the run summaries were right about what is public,
  because three already-`Posted` rows were overwritten. Neither artifact is
  authoritative alone — when they disagree, reconcile them rather than picking
  the sheet by rule.

**The earlier "wrong three times" note (two → eight → 43):** the "eight" was
CORRECT when measured on 08-04 and was overtaken within hours — 35 of the 43
landed in the 48 hours after that line was written. The two earlier misses had
the same shape — a `dump-rows` run at 15:34 UTC on 08-03 that predated
178/179/180, and three 2026-07-23 rows sitting ~120 rows above 175 where nobody
looked.

### Post failures (three, external/permanent)

**THREE posts have failed, not two.** All three are `Unipile 422 / Post cannot
be found`. Read directly off `Posted_Status` for QIDs 258-390 on 2026-08-11
02:10 UTC:

| QID | Date | Issue |
|---|---|---|
| 327 | 2026-08-07 | #86 — an earlier note said QID 328; it is 327 (328 reads `Posted`) |
| 312 | 2026-08-08 | #92 |
| 341 | 2026-08-09 | #98 — sat open and unread for two days |

Bound honestly: three failures among QIDs 258-390 (a floor, not a census — QID
320 and everything below 258 were not re-read). The failure summary in the run
log carries no `queue_id` — only `'failures': 1` and the error — so a failed
row is found by reading `Posted_Status`, not from the alert. ~2% of attempts.
Not aging-out (posts were 2 and 7 days old; a 422 on a specific post ID is
external and permanent — author deleted/privated/restricted). Successes
followed all three, so B2's consecutive-failure count is 0.

---

## Backlog / expiry snapshots (2026-08-06, long since drained)

**The backlog was 83 `Approve` + blank `Posted_Status` — a COMPLETELY DIFFERENT
83 from the 08-04 one.** Measured 2026-08-06 against all 353 queue rows. The
08-04 backlog (QIDs 181-215 + 239-298) was drained or swept; the 08-06 one was
QIDs 257-353, all `Synced`. The number did not move and every row in it did —
do not diff the count and conclude nothing happened.

**Two facts were solid without a join:** the queue held 83 `Approve` + `Synced`
+ blank rows; every one had `Engage_Before >= today`, guaranteed by machinery —
`_select_fresh_target` marks any past-due approved row `Skipped: expired before
posting` (and writes `Comment_Status = Expired` back to Scored Posts) at the
next candidate-evaluating wake, and wakes fire many times a day.

**Deadline distribution was only PARTLY verified.** Earliest observed
2026-08-13 (Scored Posts row 738). At ~15/day the 83 drain in 5.6 days, and
`_select_fresh_target` sorts most-urgent-first, so nothing was close to
expiring.
- RESIDUAL: the per-row join from the 83 queue rows to their `Engage_Before`
  was never actually done. The proxy used (Scored Posts `Comment_Status =
  'Approved'` with `Actioned = FALSE`) is not verified equal to the live backlog
  — `Comment_Status` is not written back when a queue row is superseded.
- An earlier "earliest deadline 2026-08-17, 11 days out, ~2x margin" was WRONG:
  it checked only rows 880-1457 and asserted "23 + 60 = 83 exactly" where the 60
  was inferred by subtraction from the answer it was meant to prove. A count
  derived from the total cannot corroborate the total.
- The 12 recent `Skipped: expired before posting` rows were legacy (queued
  07-25/26 while `daily_post_cap` was 0, aged out during the pause), not a
  throughput problem. `Engage_Before = Post_Date + 21` (`src/scoring.py`).
- Expiry can only come from insufficient total throughput, never bad ordering
  (`_select_fresh_target` sorts most-urgent-first).

### verifier_v5 question (CLOSED, not by anyone deciding it)

An earlier note said 32 rows at `v1.8`/`verifier_v5` (QIDs 181-215) were
`Approve` and whether they should ship was "a live question." 26 of them shipped
08-04/08-05. Confirmed 2026-08-06: QIDs 175-215 all read `v1.8`/`verifier_v5`;
column U shows 26 `Posted`, 10 `Skipped: expired`, 5 blank.
- The lesson: flagging a row as an open question changes nothing about what the
  poster does — it reads `Reviewer_Decision == "Approve"` and posts. An open
  question parked on a live `Approve` row resolves itself in whichever direction
  the machinery already points. A note in a file is not a hold; to hold, the row
  must leave `Approve` or the pipeline must be paused.

---

## Funnel / equilibrium snapshots (Aug 04–10)

**Arch-review headline (2026-08-04):** eligible supply ~11/day against posting
capacity ~25, so supply is the binding constraint. Full funnel:
`docs/architecture_review_measurements.md`.

**2026-08-06 rough equilibrium ~15/day.** New `Approve`+`Synced` rows arrived at
15, 15, 16 on 08-04/05/06 against 19, 15, 1-so-far posted. Not in conflict with
"~11/day eligible" — different stages; generation was draining its own backlog,
which can outrun fresh eligible supply while it lasts. Do not treat 15/day as
steady-state supply.

**2026-08-07 equilibrium broke: drain > supply.** Dispatcher lifted posting to
24/day against ~15/day arrivals; the backlog made 24 achievable and was consumed
~9/day. First time posting-bound rather than supply-bound; ends when the backlog
does.

**Generation delivered 5 on 2026-08-08 (B4 halt, run `31253262662`, issue
#87):** 15 of 20 dropped. Root cause the P57 closer census, fixed by P76 (master
`cc081b9`, rubric v1.24) — the 30-day window's cutoff predated the repo's first
commit, so the scaffold check ran as an unbounded ratchet. P76 live-verified:

| Cycle | Run | Drops |
|---|---|---|
| 08-08 (the halt) | `31253262662` | 15 of 20 |
| 08-09 | `31308904552` | 4 of 18 — 2× P57 scaffold, 1× P74 visibility, 1× both |
| 08-10 | `31382556676` | 1 — P59 family allowance |

Verify a SHA from `git log -1 --format=%H`, NOT the log's `Commit:` line (that's
GitHub's runner-image commit). The 08-09 `[B1-report]` flagged 78% wording reuse
(below the ~90% baseline — informational).

**The P59 family-allowance ratchet is a KNOWN, UNFIXED defect.** During the halt
the allowance fell 4 → 3 → 2 as drops shrank the projected batch size,
retroactively putting an already-legal family over its ceiling —
`src/generation.py`'s per-row `family_allowance(len(entries) + (len(rows) - i))`.
Contributed 6 of 15 drops, never alone, so deliberately left out of P76 to keep
that patch attributable. With P57 fixed it is unmasked (the sole 08-10 drop) and
is the next candidate if drop counts climb.

---

## The 08-08 cap overshoot (28 vs cap 25) — full investigation

**daily_post_cap BINDS as of 2026-08-07** (the dispatcher going live, not any
cell, was the change). 25 posted ET 08-07, cap bound exactly. From 03:48 UTC on,
every remaining wake reported `daily cap 25 reached`. Below the cap the shaping
limiters were spacing (~9 wakes) and rolling hourly cap 3 (2 wakes);
`MAX_POSTS_PER_WAKE` bound only once.

**THE CAP CAN BE EXCEEDED, AND WAS — 28 POSTED ET 08-08.** Measured 2026-08-11
02:10 UTC by enumerating all 154 poster runs and bucketing by ET, cross-refing
every queue_id. Three rows that had posted — QIDs 279, 310, 322 — were
overwritten to `Skipped: superseded (P78 author weekly cap; ... already engaged
by QID ...)`. The cap's counter read `Posted_Status.strip() == PS_POSTED` and
nothing else, so those three stopped counting. 28 − 3 = 25. The cap bound three
wakes late.

| ET day | Posted | Rows not reading `Posted` | Cap |
|---|---|---|---|
| 08-08 | 28 | 3 | overshot by 3 |
| 08-09 | 25 | 0 | bound correctly |
| 08-10 | 25 | 0 | bound correctly |

**Closed 2026-08-13 (`src/ledger.py`):** every count is now the UNION of
`Posted_Status` and evidence (`Posted_Comment_ID`), so no single source can
LOWER a count. The first implementation used `max(|A|,|B|)`, which equals the
union only when one set contains the other — a day holding both an evidence-only
and a status-only row undercounted and the cap failed to bind. Caught by a cold
review. The word "MAXIMUM" is the error; do not reintroduce it. Reproduced in
miniature (two-row fixture), not replayed. What is closed is the UNDERCOUNT, not
the writer.

**The pacing code is correct — DO NOT patch it.** `_queue_rows()` reads the
whole tab, `posts_this_wake` covers within-wake, one account, no duplicate
queue_ids, no race. A working gate was fed an overwritten count.

### The writer: identified 2026-08-13 — a prior session of this assistant

Two `Cycle_Status = TRIAGE` rows dated 2026-08-08 in the Run_Log tab record a
manual author-cap backlog sweep and name the rows individually: *"QID 279 (row
280, wk 07-27, by 289); QID 310 (row 311, wk 07-27, by 314+285); QID 322 (row
323, wk 07-27, by 257)"*, with QID 313 (row 314) in the preceding row. The
engaging QIDs match the `Posted_Status` text on the live rows exactly. Method
recorded: *"Edits made via API/MCP (onEdit does not fire on that path)."*

- **The repo search was CORRECT and USELESS.** `already engaged by` and
  `Skipped: superseded` return zero hits across `.py`/`.gs`/`.js`/workflows;
  there is no `PS_SKIPPED_SUPERSEDED` constant, and P78's real cap in
  `src/scoring.py` runs at scoring time and never touches queue `Posted_Status`.
  All true, and it pointed away from the answer — the string was typed by an
  agent following the `breaker-triage` skill. When a repo-wide search comes back
  empty, ask who writes WITHOUT committing code, not "therefore external".
- **The sweep's own verification missed it.** Its log said the eleven cells were
  "all blank BEFORE, all read back after". False for these three: they carry
  `Posted_At` of 17:31, 19:23, 19:59 ET 08-08 with real `Posted_Comment_ID`s.
  The sweep most likely acted on a snapshot read before those wakes posted. A
  read-back that confirms your own write is not a read-back — check the
  before-value at the moment of writing.
- **Run_Log TRIAGE rows are where to look — but NOT complete.** The P60 sweep
  below reset 34 rows with no entry at all. A missing TRIAGE row is not evidence
  an edit did not happen; fall back to the queue's own columns (`Reviewed_At`,
  `Date_Added` date a block; `Posted_At`, `Posted_Comment_ID` say whether it
  cost anything).

### The "2026-08-04 sighting" — resolved 2026-08-14 (date/count/framing all wrong)

It is **34 rows, QIDs 141-174** (sheet rows 142-175), written on or just after
2026-07-26. 08-04 is only when somebody looked. `docs/handoff_2026-08-04.md:55`
says 26 and is left uncorrected as the dated record; 34 is the number to use.
- Identified beyond doubt: all 34 carry `Reviewed_At = 2026-07-25T23:04:49` and
  `Date_Added = 2026-07-25`, one contiguous block ending before QID 175 (posted
  08-02). Run_Log row 24 (2026-07-26, TRIAGE) is the inspection-gate entry on
  that batch; row 25 ships P60.
- The superseded reading ("no TRIAGE row on 2026-08-04; rows 28-36 all OK") was
  true and irrelevant — rows 28-36 span 07-28 → 08-04, AFTER the write. A
  point-in-time observation hardened into the date of the event — this file's
  single most repeated error.
- **FIVE of these sweeps exist, not two sightings.** Hand-writing `Skipped:
  superseded (...)` over `Posted_Status` is the project's documented
  manual-reset path (Run_Log row 14 names it). Four of five are logged:

  | Sweep | Run_Log entry |
  |---|---|
  | v1.6.4 refresh | row 14 (07-22) |
  | P57 closer reset — 31 rows | row 17 (07-24) |
  | P59 closer-family reset — QID 98-140, 39 rows | row 22 (07-26) |
  | P60 frame reset — QID 141-174, 34 rows | NONE |
  | P78 author weekly cap — 11 cells | rows 44-45 (08-08) |

- **Nothing public was overwritten by the P60 one.** `Posted_At` and
  `Posted_Comment_ID` empty across all 34 rows (read 2026-08-14), every row
  `Synced` — it hit only never-posted candidates. The one unlogged sweep is the
  only harmless one; the damaging one (08-08) logged itself in detail.
- **Sheets version history was never needed and is NOT readable from here**
  (checked 2026-08-14: neither Sheets nor Drive connector exposes a revisions
  endpoint; Drive returns `modifiedTime` only). Every answer came from the
  Run_Log and the queue's own columns.

### Resolution and the standing guardrail

- Do NOT write a guard against "the supersede writer" — there is nothing in the
  repo to guard, and the writer was one of our own triage sessions. The Ledger
  counts evidence the writer leaves alone, which bounded the damage without
  needing to know who it was.
- **What changed: the next occurrence announces itself.** The poster opens a
  GitHub issue naming the Queue_IDs whose status and evidence disagree and the
  text written over them. It runs before the cap gate and the sentinel latch,
  but NOT before the breaker latch (a latched breaker silences it until a human
  clears the latch).
- **The three rows are repaired (2026-08-13):** `Posted_Status` on sheet rows
  280/311/323 restored to `Posted` by hand, audit line in `Human_Review_Notes`.
  Verified by census run `31730660959`: 0 disagreeing rows. Standing rule if it
  ever fires again: **repair the rows, do not widen the filter.**
  Evidence-without-status is never benign; if the alarm is ever quiet while such
  a row exists, the alarm is broken.
- P78 prevented nothing here — all three had already posted, so the author
  genuinely was over-engaged; superseding removed the evidence, not the
  exposure. Consequence: the sheet under-recorded what is public until the
  repair. Bounded on Brent's testing account; NOT bounded if `unipile_account_id`
  moves to Derek.

### The "24 posted, failed attempt consumed a slot" double error

An earlier bullet said "24 posted, and the gap to 25 is almost certainly the
failed attempt consuming a slot." Both halves wrong and they cancelled: the 24
was a run-summary tally one short; the slot-consumption mechanism does not exist
(a `Failed:` row matches neither source — status not `Posted`, no
`Posted_Comment_ID` written). When a number and a mechanism disagree, re-count
first; do not reach for a mechanism that closes the gap.

**A FAILED ATTEMPT DOES NOT CONSUME A CAP SLOT** (read from the code 2026-08-08,
still true after the 2026-08-13 counting change).

### Superseded throughput derivations (kept because their failures are instructive)

- Until 2026-08-07 a bullet said the cap "DOES NOT BIND" and throughput ≈
  `in-window wakes × 2`. Correctly measured 2026-08-06 (19 posts 08-04, 15
  08-05, cap never reached) and overtaken next day by a change to a *different*
  subsystem. A throughput claim is a property of the whole
  wake-supply-pacing stack; any one moving invalidates it. Re-count, don't
  re-reason.
- A derivation read: window 08:00-23:59 ET (959 min), 20-40 spacing allows
  ~32/day; cron `7,22,37,52 12-23,0-4` = 68 wakes/day, at ~37% ~25 wakes × 2 =
  50; hourly cap 3 over 16h = 48; so ~min(32,50,48)=~32. The wake term was
  carried over from the OLD 22-slot cron and was ~60% too high. `min()` is only
  as good as its worst input.
- **Never derive throughput when you can count it** — `gh run list
  --workflow=poster.yml` plus the `'posted': N` log line gives the real number
  and disagreed with three successive derivations.
- This bullet was wrong in both directions ("a cap of 25 cannot bind" at 540
  min/50-140; "~25/day expected, cap on the mean" at 720 min while the cell was
  already 23:59). A pacing change silently rewrites what every cap means.

---

## Wake reliability — old-cron measurements (superseded by the ~10% live figure)

Old measurement, retained because it is what the ~37% figure refers to. Counted
2026-08-04 over ten days against `*/30 12-22` (22 scheduled/day):

| Date | Wakes fired | Rate |
|---|---|---|
| 07-25, 07-26 | 10, 10 | 45% |
| 07-27, 07-28 | 6, 7 | 27-32% |
| 07-29, 07-30, 07-31 | 8, 7, 7 | 32-36% |
| 08-01, 08-02 | 10, 10 | 45% |
| 08-03 | 6 | 27% |

Mean ~37% ON THAT CRON — never near 5%. An earlier "1 wake fired 08-03 (~5%)"
was a mid-afternoon count written as a full day (same point-in-time error).
- At ~37% we sat above the ~25-30% knee where the day starves, so throughput
  was governed by the old 50-140 spacing in a 540-min window (~6/day expected),
  not by dropped wakes. 08-03 delivered 4 against ~6 expected — wake drops cost
  ~2/day, they did not cause the 2-comments-ever picture (itself an artifact).
- Throughput ≈ `min(spacing, in-window wakes × MAX_POSTS_PER_WAKE, window-hours
  × MAX_POSTS_PER_HOUR)`. Middle term binds: 2026-08-06 ~8 in-window wakes × 2
  = ~16, delivered 15.
- Cron `7,22,37,52 12-23,0-4` since 2026-08-04 (was `*/30 12-22`, briefly
  `*/15`). Offset minutes are deliberate — `*/15` put all four hourly wakes on
  the most contended `:00/:15/:30/:45`. Mitigation, not a fix; justified by the
  bogus 5% figure.

**The external-scheduler trigger was crossed and acted on.** Rule: build an
external `workflow_dispatch` scheduler if reliability falls below ~25%. Read
~22% on 2026-08-06, called "not yet" (the threshold was a proxy for harm and the
harm wasn't occurring). The 22% turned out to be ~10% once dispatched runs were
excluded, so it had been under threshold by more than twice the measured margin;
and the user asked for the backlog to be caught up. State a proxy as a proxy —
when it fires, re-check the thing it stood for.

**MAX_POSTS_PER_WAKE was the cheaper lever pre-dispatcher** (`src/pacing.py`), a
CODE constant not a Config key. STALE as of 2026-08-07: `daily_post_cap` binds
now, raising it moves nothing. Considered and NOT taken 2026-08-06 (no deadline
pressure justified a 3-in-seconds burst on a live account).

### Dispatcher went live (2026-08-08 measurement)

`dispatcher/` (Cloudflare Worker + Cron Triggers, built 2026-08-07) drives
`poster.yml` via `workflow_dispatch` every 30 min (~32/day), not subject to the
drop policy; `poster.yml` cron is the backstop (~10% floor if the Worker dies).
Measured live 2026-08-08 11:01 UTC — 32 dispatched runs across the ET 08-07
window. An earlier "inert until someone completes README steps 1-6; nothing in
the repo can tell you whether that happened" was the real defect — filtering
`gh run list --event=workflow_dispatch` tells you in one call. Effect not subtle:
15/day → 24/day, first time on the cap.

### poster-canary false alarm (issue #208, fixed PR #211 `0b17748`)

Cried wolf twice 2026-08-15/16 — reported *exactly 0* dispatched runs while the
dispatcher was healthy at 34-35/day. Cause: the GitHub Actions runs API is
eventually consistent and can return a 200 with an empty `workflow_runs` array
while `total_count` still reports the real backlog; `raise_for_status()` passed
it through as 0. `_dispatched_runs_since` now reports an empty page as unknown
(`None`), not 0 — an empty page is never a real state for a workflow firing
every 30 min (runs retained ~90 days), so a dead dispatcher returns a full page
of historical runs (a true 0 that still alerts). A green canary run does NOT
prove this path (the blip branch is transient, covered only by the
mutation-verified test). Lesson: an "exactly 0" reading against a healthy
backdrop is an API artifact, not a stoppage — a real outage decays a count and
drags the post count down too.

---

## Alerting — SMTP history (replaced by GitHub Issues)

For ~3 weeks live, all six `ALERT_*` SMTP secrets were unset — five never
existed. Every alert went to an Actions log nobody reads while the run exited 0
with a green check: a B2 latch, a stale posting sentinel, a poster abort, all
invisible. SMTP was never going to be configured, so it was replaced with the
GitHub-issue path rather than filled in. `ALERT_EMAIL_TO` was set 2026-08-04 and
deleted when the design changed; any doc referencing it is stale.

The issue path fired in production twice and is proven: issue #86 (2026-08-07
14:31 UTC, poster `Post attempt failed`, Unipile 422) and issue #87 (2026-08-08
10:50 UTC, `Daily cycle FAILED`, the P76 B4 halt). Both were open and unread when
found — watching the repo is the delivery mechanism and nobody was watching. An
earlier "never fired in production… unproven end to end" (correct 2026-08-06)
was overtaken within 36 hours: a quiet repo means "nothing has failed yet",
never "alerting works".

**B2 context (#54):** B2 could never trip on a live queue until #54 — the
failure-streak counter (`_consecutive_failures`, now
`ledger.AccountLedger.failure_streak` since 2026-08-13) sorted by `Posted_At`
while the failure path wrote only `Posted_Status`, so every `Failed:` row sorted
to the front on the `""` key and the function returned 0 whenever any post had
ever succeeded. B2 is newly live.
