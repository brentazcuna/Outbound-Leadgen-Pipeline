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
   details, dropped reasons, unresolved syncs all land there).
3. Read the specific state the breaker points at (queue rows for posting
   breakers, Scored Posts for sync/scoring ones).
4. Open `references/breaker_runbook.md` at that breaker's section and follow
   it. The runbook has per-breaker: what it means, what to check, the
   resolution, and the trap to avoid.
5. Resolve state → clear the latch → log the resolution by appending a
   Run_Log row with `Cycle_Status = TRIAGE` and what was done in Notes.
   An unlogged manual fix is invisible to the next session and to Derek.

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
