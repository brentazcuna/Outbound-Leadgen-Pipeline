---
name: breaker-triage
description: Triage and resolve HuddleUp pipeline halts, breaker trips, and posting anomalies. Use this skill whenever an alert email from the pipeline is pasted or mentioned, whenever a breaker ID comes up (B1 through B7, stale sentinel, latch), whenever the user says the pipeline halted, posting stopped, "nothing posted today," a post failed, a comment didn't land, or a queue/sheet row is in a weird state. Also use it for ANY manual hand-edit to pipeline state — resolving a stuck row, resetting a Rejected post for regeneration, fixing Comment_Status, Posted_Status, Sync_Status, or Actioned by hand — because manual edits interact with the Apps Script trigger and the state machine in ways that double-post or double-append if done naively. Do NOT use for changing rules or rubrics (that is rubric-patcher) or for normal pipeline runs.
---

# Breaker Triage

The zero-human pipeline's design bet is that humans only appear for
exceptions. This skill is the exception path. Its job is to get from "an
alert arrived" to "latch cleared, state truthful, resolution logged" without
creating a second incident — and the second incident is the real risk here,
because the two most tempting quick fixes (blanking a `posting` sentinel,
hand-flipping `Actioned`) each have a known way of double-posting to a real
LinkedIn account or double-appending to the Engagement Log.

## The two-switch model (know this before touching anything)

- **`pipeline_enabled`** (Config tab): the master switch. FALSE = nothing
  runs at all, by choice. This is not a breaker; don't "fix" it.
- **`breaker_tripped`** (Config tab): the latch. Any breaker writes a
  description here; while non-empty, the daily cycle refuses preflight and
  the poster refuses every wake. **Clearing this cell is the resume action**
  — which is exactly why it is the LAST step of triage, never the first.
  Clearing it before the underlying state is resolved re-arms a pipeline
  that will immediately act on bad state.

A daily cycle that trips a breaker mid-run usually still finishes its
truth-keeping stages (scoring writes, verifier decisions, sync), so the
sheet state after a trip is normally accurate. The latch stops *forward
action* (posting, next cycle), not bookkeeping.

## First five minutes, in order

1. Read the `breaker_tripped` cell (Config tab). It names the breaker, a
   timestamp, and the detail string the code wrote.
2. Read the newest Run_Log row: counts, breakers column, Notes (reject
   details, dropped reasons, unresolved syncs all land there). **If the
   `D1_TABS` repo variable lists `Run_Log`** (`gh variable get D1_TABS`), the
   live Run_Log is in Cloudflare D1 and the Sheets tab is a frozen snapshot:
   read it with `d1-tab.yml mode=tail` (docs/d1_migration_plan.md, "Run_Log
   cutover").
3. Read the specific state the breaker points at (queue rows for posting
   breakers, Scored Posts for sync/scoring ones).
4. Open `references/breaker_runbook.md` at that breaker's section and follow
   it. The runbook has per-breaker: what it means, what to check, the
   resolution, and the trap to avoid.
5. Resolve state → clear the latch → log the resolution by appending a
   Run_Log row with `Cycle_Status = TRIAGE` and what was done in Notes.
   An unlogged manual fix is invisible to the next session and to Derek.
   Append it with `d1-tab.yml mode=append`, never by typing into the Sheets
   tab: the workflow writes wherever Run_Log is routed, and a row typed into
   a frozen Sheets tab is invisible to every reader and fails `mode=check`.

## The dangerous case, stated up front: the `posting` sentinel

A queue row with `Posted_Status = "posting"` means a poster wake crashed
between writing the sentinel and resolving it. The comment may or may not
have reached LinkedIn — **the sheet cannot tell you which.** Never blank the
sentinel to "unstick" it: if the comment landed, the retry double-posts on
Brent's account; if it didn't, marking it Posted orphans a comment that
never existed. The only safe input is looking at the actual LinkedIn post.
The runbook's sentinel section has the full procedure, including the write
order for each outcome.

## The trigger interaction (why hand-edits differ from code edits)

The Engagement Log has two disjoint writer paths by design: the orchestrator
appends directly (API writes do not fire the simple `onEdit` trigger), and
the Apps Script trigger appends when a *human flips `Actioned` in the Sheets
UI*. During manual triage you are the human path. So:

- If you hand-set `Actioned = TRUE` in the UI, the trigger appends the
  Engagement Log row for you. **Do not also append one by hand** — that's
  the double-append.
- If you make the same edit via API/MCP tooling, the trigger does NOT fire,
  and you must append the row yourself (Lead_ID continues the `L-####`
  sequence; posted text goes in `Comment_Final`).

Decide which path you're on before editing, and use only that path's
completion steps. (If the deployed trigger turns out to be the installable
kind, both paths fire it — that check is a Phase B prerequisite; until it's
confirmed, prefer UI edits for `Actioned` and let the trigger do the append.)

## Manual state edits: the rails

- Verify the tab layout before positional edits. Both main tabs have their
  real header at **row 1** (the queue's old row-3 header is gone). Scored Posts
  is 26 columns **A-Z** (grew from 24/A-X when F1_Reason/F2_Reason were
  appended 2026-08-06); the queue is **29 columns A-AC** ending
  `Posted_By_Account`; the Engagement Log is **15 columns A-O** ending
  `Posted_By`. [CORRECTED TWICE. 2026-08-02: this said the queue was 24 columns
  A-X ending `Posted_Comment_ID`, which stopped being true when `Date_Added`,
  `Closer_Move` and `Human_Review_Notes` were appended. 2026-08-05: it said 27
  columns A-AA ending `Human_Review_Notes`, which stopped being true when
  `Assigned_Account` and `Posted_By_Account` were appended. **This sentence has
  now been wrong twice for the same reason, so stop reading it as a fact:**
  `src.core.QUEUE_COLUMNS` and `ENGAGEMENT_LOG_COLUMNS` are the source of truth
  -- read them rather than this line, which only ever describes the last time
  someone remembered to update it. A positional edit against a stale map writes
  to the wrong column silently. Note also that column letters past Z are two
  characters, a bug this repo has already shipped once.]
- Change one field at a time and read it back. The pipeline's own writes
  all read back; manual fixes don't get to skip that.
- **RE-READ THE BEFORE-VALUE AT THE MOMENT YOU WRITE, NOT FROM THE SNAPSHOT
  YOU PLANNED FROM. A read-back that confirms your own write is not a
  read-back.** Reading a range, deciding on a batch of edits, then writing
  them proves only that the write landed — it cannot tell you the cell still
  held what it held when you looked. **This has already cost a real
  incident.** The 2026-08-08 author-cap sweep (Run_Log, two `TRIAGE` rows that
  day) edited eleven queue rows and logged that they were *"all blank BEFORE,
  all read back after"*. Three of them — QIDs 279, 310, 322 — had **posted in
  the interval**, carrying `Posted_At` of 17:31/19:23/19:59 ET and real
  `Posted_Comment_ID`s. The sweep stamped `Skipped: superseded` over live
  posted rows, the daily cap counted `Posted_Status` only, and **28 comments
  posted against a cap of 25**. It took five days to find, and this file's own
  read-back rule was followed as written.
  - The pipeline is LIVE and posts on its own schedule — roughly 48 poster
    wakes a day. **Any queue row can change under you mid-session**, and the
    busiest hours are exactly when you are most likely to be triaging.
  - Cheap and sufficient: immediately before each write, re-read that row's
    `Posted_Status`, `Posted_At` and `Posted_Comment_ID`. **If `Posted_At` or
    `Posted_Comment_ID` is non-blank, the comment is PUBLIC — do not overwrite
    `Posted_Status`, whatever your plan said.** Only a successful post writes a
    comment id.
  - If a batch is large enough that re-reading per row feels expensive, that
    is the signal the batch is too large to be doing by hand at all.
- **The Ledger now catches this class after the fact, but it is not a
  substitute for the check above.** `src/ledger.py` counts a row as posted if
  EITHER its status or its posting evidence says so, so an overwritten status
  can no longer lower the cap's count, and the poster opens a GitHub issue
  naming any row where the two disagree. That bounds the damage and makes the
  next occurrence visible the same day — it does not stop you erasing the
  sheet's record of a public comment. A whole-queue census is one dispatch:
  `gh workflow run discrepancy-census.yml --ref master`.
- Respect field ownership: `Reviewer_*` belongs to the verifier,
  `Posted_*` to the poster, `Comment_Status` to scoring/generation/sync.
  Triage may override any of them, but note every cross-owner edit in the
  TRIAGE log line, because the owning stage's assumptions no longer hold
  for that row.
- **Resetting a Rejected post is deliberately manual.** Set its Scored Posts
  `Comment_Status` back to blank or `Not_Queued` and it becomes eligible for
  regeneration next cycle. Do this only when something material changed (the
  rubric was patched, the verifier was recalibrated) — the terminal status
  exists to prevent regenerate-reject loops on unchanged grounds.

## Escalation boundaries (when triage is the wrong tool)

- The breaker is *correct* and the rule/verifier is what's wrong (B1 with
  fair flags, B4 from a rule conflict) → resolve state here, then hand off to
  **rubric-patcher** for the rule change. Don't patch rules from inside a
  triage session. [B1 no longer has "defensible rejects" -- since P71 Stage 4
  cannot reject anything; it flags, and the latch blocks Stage 6 for the cycle.
  See the rewritten B1 runbook section.]
- LinkedIn has warned or restricted Brent's account → stop, set
  `pipeline_enabled = FALSE` (master switch, not just the latch), and take
  it to Derek. No triage step outranks account safety.
- The same breaker trips on consecutive cycles after a "successful" triage →
  the resolution treated a symptom; reopen with the runbook's
  repeat-trip guidance instead of clearing the latch a second time.

## Output of a triage session

Report, in order: the breaker and its detail string; what the state actually
was (rows read, with row numbers); the resolution taken (every cell edited,
before → after); the latch action; the TRIAGE Run_Log line as written; and
any handoff item (rubric-patcher, Derek decision, Phase-B prerequisite)
left open by name.

**The "before" you report must be the value you re-read at write time, not
the one you planned from** — see the rails above. The 2026-08-08 sweep logged
`before = blank` for eleven cells from a stale snapshot; three of those cells
said `Posted`. **A wrong before-value in a TRIAGE line is worse than no
line**, because it is the artifact the next session trusts: this one read as
a clean, careful, fully-verified sweep for five days while three public
comments sat unrecorded. If you did not re-read a cell at write time, write
that instead of a value.

**And read the existing TRIAGE rows before concluding a mystery edit came
from outside.** They are the record of every hand edit and they are the
cheapest place to look. When the origin of some sheet state is unknown, a
repo-wide code search answering "nothing in this repo writes that" does NOT
mean an external writer — an agent following this skill writes without
committing code, and that is what happened on 2026-08-08. Check this tab
first; Sheets version history is the more expensive second answer, not the
first.
