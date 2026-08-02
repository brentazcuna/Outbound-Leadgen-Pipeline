# Breaker Runbook

Per-signal procedures. Every section: what it means, what to check, the
resolution, the trap, and what a repeat trip means. Latch = the
`breaker_tripped` cell on Config; clearing it is always the LAST step.

## Contents
- [B1 — Verifier wording-reuse FLAG rate](#b1)
- [B2 — Consecutive Unipile post failures](#b2)
- [B3 — Post unverified (counter did not increment)](#b3)
- [Stale `posting` sentinel](#sentinel)
- [B4 — Regeneration exhaustion](#b4)
- [B5 — Unipile account health](#b5)
- [B6 — Dedup sanity (0 existing URLs)](#b6)
- [B7 — Volume anomaly](#b7)
- [FM-1 — Batch staleness halt](#fm1)
- [FM-2 — Scoring batch exhaustion](#fm2)
- [Unresolved queue syncs (alert, no latch)](#unresolved)
- [Single Failed post (alert, no latch)](#failedpost)
- [Daily cycle FAILED (crash paths)](#crash)

---

<a name="b1"></a>
## B1 — Verifier wording-reuse FLAG rate above threshold

**[REWRITTEN 2026-08-02 for P71. The previous text described the kill-rate B1
and is wrong in every branch: it told you to read "rejects" and to judge
whether the verifier was over-strict. Stage 4 cannot reject. Nothing is ever
terminal-Rejected by it, and `kill_rate` is structurally 0.0 forever.]**

**Means:** In one batch, more than `verifier_kill_rate_breaker` (default 40%)
of comments were FLAGGED for run-level wording reuse. The key is
`verifier_kill_rate_breaker` for continuity, but the signal is the flag rate;
the old kill-rate signal could never fire again, and a dead breaker that still
reads as protection is worse than none.

**No comment was rejected.** Every row is `Reviewer_Decision = Approve` and
syncs to `Comment_Status = Approved`, flagged or not. The latch blocks Stage 6
for the cycle; it does not remove any comment. That asymmetry is deliberate:
P71 stopped killing individual comments, but a systemically templated BATCH
still must not post.

**Check:** Run_Log Notes (and the `reject_detail` key, which keeps its old name)
carries a per-comment note naming what repeats and which Queue_IDs share it.
Read the flagged comments side by side against those notes. The question is not
"would Derek reject this one" — each may be fine alone. It is **"do these read
as the same comment wearing different clothes."**

**Resolve — and note that BOTH branches are generator-side now.** There is no
"verifier was over-strict" branch, because the verifier is not deciding
anything:
- *Flags are fair (the batch is templated):* this is a generation problem.
  Identify the layer. If the repeated thing is a closing MOVE, `check_closer_novelty`
  / P57 / P59 already police that and something has slipped past them. If the
  repeated thing is the ARGUMENT — the same point made about different posts —
  no closer rule can catch it and the fix is at the rubric's value-proposition
  layer. **rubric-patcher handoff either way.** Do not patch rules from inside
  a triage session.
- *Flags are noise (the verifier is seeing repetition that is not there):* the
  verifier prompt needs work, which is also rubric-patcher (`verifier_system.md`
  is one of the four model-facing surfaces).

**Trap:** Clearing the latch and re-running with the generator unchanged. The
next batch is drawn from the same rubric and the same closer census, so it
templates the same way and re-trips. Measured 2026-08-02: two consecutive Stage
A runs flagged 15 of 17 (88%) and then 13 of 13 (100%), on different posts and
on two different rubric versions.

**A second trap, specific to diagnostics runs:** the closer-novelty census
(`_closer_counts`) counts `Reviewer_Decision == "Approve"` rows over a rolling
30 days, and P71 auto-approves everything. So every batch you generate raises
the P57/P59 drop rate of the NEXT one, whether or not it posted. On 2026-08-02
drops went 3 -> 7 between two runs an hour apart, partly for this reason. Read
drop-rate changes across back-to-back runs as contaminated unless the earlier
batch's `Reviewer_Decision` was cleared first.

**Repeat trip:** Two B1s on different batches = a generation problem, not a
batch-quality accident, and not verifier calibration. Stop clearing the latch
and go to rubric-patcher. Clearing a third time is rolling the same dice.

---

<a name="b2"></a>
## B2 — Two consecutive Unipile post failures

**Means:** The two most recent attempted rows both ended `Failed: ...`.
Almost always environmental: Unipile auth, DSN, LinkedIn session, or
account restriction — not comment content.

**Check:** The two rows' `Failed:` reason strings (they carry the HTTP
status/body excerpt). Then the Unipile dashboard: account status,
credentials, whether LinkedIn forced a re-login. Then, seriously: any
LinkedIn warning email or restriction banner on Brent's account.

**Resolve:** Fix the environmental cause (reconnect the account in Unipile,
correct DSN/key secrets). Leave the rows as `Failed` — they are
tried-and-failed history; the comments can be re-queued another day only by
a deliberate decision. Clear the latch.

**Trap:** If there's ANY sign of LinkedIn-side restriction, do not resume.
Set `pipeline_enabled = FALSE` and take it to Derek — resuming into a
restricted account converts a warning into a ban.

**Repeat trip:** Same-day repeat after an auth fix means the fix didn't
hold; check whether the secret was updated in GitHub Actions (the runtime
reads secrets, not your local env).

---

<a name="b3"></a>
## B3 — 201 returned but comment_counter did not increment

**Means:** Unipile said `CommentSent`, the re-fetch said the post's comment
count didn't move. Row is `Failed: unverified (counter did not increment)`.
Truth unknown: the counter re-fetch can race a slow LinkedIn update, or the
comment genuinely didn't land.

**Check:** Open the Post_URL in a browser, logged in, and look for the
comment (text = the row's `Generated_Comment`, author = Brent).

**Resolve:**
- *Comment IS live:* the post succeeded; the verification raced. Set the
  row `Posted_Status = Posted`, `Posted_At` = actual time, and complete the
  posted-state chain: `Actioned = TRUE` on the matched Scored Posts row and
  ONE Engagement Log append — via exactly one writer path (see the trigger
  interaction in SKILL.md). Clear the latch.
- *Comment is NOT there:* leave `Failed`. Clear the latch; the poster moves
  on to the next approved row.

**Trap:** Completing the posted-state chain twice (UI flip fires the
trigger AND a manual append) → duplicate Engagement Log lead.

**Repeat trip:** Counter verification failing regularly with comments
actually landing = the race is systematic; a code change (delay before
re-fetch) is warranted — log it as a handoff, don't hand-resolve forever.

---

<a name="sentinel"></a>
## Stale `posting` sentinel

**Means:** A wake crashed between the sentinel write and the outcome write.
The Unipile call may or may not have fired. The latch was set by the NEXT
wake that found the sentinel; nothing else posts until resolved.

**Check:** The Post_URL on LinkedIn, logged in. That is the only source of
truth. Also skim the poster wake's Actions log for where it died (before or
after the POST line), as supporting evidence only.

**Resolve:** Same two branches as B3: comment live → resolve as Posted and
complete the chain via one writer path; comment absent → set
`Posted_Status = Failed: crashed mid-post`. Then clear the latch.

**Trap:** Blanking the sentinel to "let it retry." If the comment landed,
the retry posts it twice on Brent's account. There is no safe blind retry;
the LinkedIn check is mandatory.

**Repeat trip:** Sentinels should be rare (a crash in a ~10-second window).
Two in a week = look at the Actions logs for a systematic failure (timeout,
quota) at that step.

---

<a name="b4"></a>
## B4 — Regeneration exhaustion (>50% of batch dropped)

**Means [amended P56]:** After the attempt ladder (generate -> mechanical
repair -> full regen), more than half the batch still failed *mechanical*
checks. The SURVIVORS were queued before the halt (the raise fires in run()
after write_queue) — only the failed rows stay `Not_Queued` and retry
tomorrow, where the regen guard keeps the queued survivors from re-billing.
This is almost never about the posts — it's a conflict between what
generation produces and what `mechanical_checks.py` demands.

**Check:** The B4 message itself now carries the failure-rule histogram
(`rule split: P35.2 sentence over 20 words x13, ...`) and lands in Run_Log
Notes via the crash path; per-drop `Author: failing checks` lines are also
printed to the Actions log. Look for one rule dominating. (Pre-P56 a B4
crash destroyed this evidence; the 2026-07-22 trip could not be diagnosed
from the sheet.)

**Resolve:** A dominant rule = a generation-prompt vs code-check mismatch →
rubric-patcher handoff (the fix is a rule/prompt change, possibly a mirror-
exception the generator failed to declare). Mixed rules with no pattern =
possibly a bad model day; clearing the latch and letting tomorrow's cycle
retry once is acceptable — once.

**Trap:** Loosening a mechanical check in code to make the error go away.
That's a rubric change wearing a triage costume; it goes through
rubric-patcher with a patch number or not at all.

**Repeat trip:** Second consecutive B4 = stop retrying, the conflict is
real; patch before the next cycle.

**Standing watch rule [2026-07-22, P35.2]:** if TWO consecutive daily
cycles each show a mechanical drop rate ≥20% with P35.2 (sentence cap)
dominating the histogram, execute **P57 — rubric-embed slimming** via
rubric-patcher: strip the version-history table from what `{{RUBRIC}}`
feeds the generator (measured 2026-07-22: 11,412 of 54,196 chars = 21% of
every generation call is changelog, not rules). If drops trend under 20%,
the watch retires with no patch. Do not patch earlier — P56 needs
steady-state data first.

---

<a name="b5"></a>
## B5 — Unipile account not OK at preflight

**Means:** The whole daily cycle refused to start (nothing scraped or
scored) because the posting account isn't healthy. Halting before scoring
is deliberate: no point queueing comments that can't post.

**Check / Resolve:** Unipile dashboard → reconnect/re-auth the LinkedIn
account; confirm `unipile_account_id` in Config still matches. Clear the
latch; the cycle runs tomorrow (or trigger `daily-cycle` manually via
workflow_dispatch if same-day catch-up matters).

**Trap:** Same as B2 — if the account is unhealthy because LinkedIn
restricted it, that's a `pipeline_enabled = FALSE` + Derek conversation,
not a reconnect.

---

<a name="b6"></a>
## B6 — Dedup sanity: 0 existing Post_URLs read

**Means:** The cross-run dedup read returned nothing from a sheet that has
~200 rows. If scoring had proceeded, every previously scored post would
re-score as new — mass duplicates. The cycle halted before scoring.

**Check:** Can the service account still read the sheet at all (was
sharing revoked, key rotated)? Is the tab still named exactly
`Scored Posts`? Is column C still `Post_URL` (did a manual column edit
shift the schema)?

**Resolve:** Restore access / naming / schema. Verify the header row
against the 24-column layout before clearing the latch — if columns
shifted, every positional read is wrong, not just this one.

**Trap:** "Fixing" it by letting the run proceed. Duplicate rows poison the
weekly cap, the queue, and every downstream count.

---

<a name="b7"></a>
## B7 — Volume anomaly (scrape above ceiling)

**Means:** The scrape returned more records than the ceiling. Scoring and
queueing continued (state stays truthful) but posting is latched: a flood
usually means a query or actor behavior changed, and the queue may be full
of off-profile posts. **An alert email fires on the trip** (added
2026-07-27; before that a Run_Log column and a non-zero exit were the only
signals).

**The ceiling is derived, not a fixed number** (changed 2026-07-27, when
the code-67 lane took the query count from 11 to 22 and 22 x 20 = 440 would
have tripped the old literal 400). It is `1.35 x` the theoretical maximum —
every query in every lane saturating *that lane's* `maxPosts`, since a lane
can override it — computed by `apify_client.b7_ceiling()`. At 22 queries on
the default cap of 20 that is **440 max, 594 ceiling**,
and it moves on its own whenever a lane or query is added. The alert body
prints the arithmetic, so read the ceiling off the alert rather than
assuming a value. Consequence for triage: crossing it can no longer mean
"someone added queries" — only the actor returning more than we asked for.

**Check:** Run_Log counts by lane; the Scored Posts rows from the run
(skim ACTION and Auto_Skip_Reason distribution). Did the actor change its
`postedLimit` semantics? Did a query start matching something viral?

*Per-lane attribution is currently degraded:* the code-67 change replaced
two lanes with one, so Run_Log's lanes column no longer splits the counts.
Until the probe's per-query novelty instrumentation moves into Run_Log
notes, use the Scored Posts rows' `Query` column to find which query
flooded.

**Resolve:** If the batch scored normally (skip rates in the usual band),
it was a legitimate busy day: clear the latch. If a query flooded garbage,
the queued comments from it need review before posting — reject them by
hand-setting `Reviewer_Decision` overrides only via a deliberate decision,
or hold the latch and take the query fix to scrape_config via
rubric-patcher.

---

<a name="fm1"></a>
## FM-1 — Batch staleness halt

**Means [recalibrated 2026-07-22]:** Over half of THIS CYCLE'S FRESHLY
SCRAPED candidates (Scrape_Date within 1 day; minimum 4 fresh rows) were past
`Engage_Before`. Structurally impossible unless upstream timing broke: the
scrape ran late, returned only old posts, or Engage_Before computation
regressed. The cycle FAILED at Stage 3; alert sent.
Aged BACKLOG rows (older Scrape_Date, past their window) no longer count
toward this ratio -- they are dropped quietly as dead. Before the
recalibration, backlog aging alone tripped FM-1 on every cycle once
generation had failed a few times (the 2026-07-19..21 doom loop).

**Expiry is terminal (#2B):** every row the staleness filter drops is
marked `Comment_Status = Expired` (with a Suppression_Reason audit note)
before generation runs, so dead rows leave the eligible pool instead of
being re-read every cycle. Run_Log notes show `expired marked terminal: N`.
On an FM-1 halt nothing is marked -- a halted cycle's view is untrusted.
Reviving an Expired row by hand means clearing `Comment_Status` AND
correcting `Engage_Before`; clearing the status alone just re-expires it
next cycle (and "save an expired post" is against the rule below anyway).

**Check:** Did Stage 1/2 run today (Run_Log, Actions log)? What are the
`Engage_Before` values on the candidates vs today's date?

**Resolve:** Fix the schedule/timing cause; re-trigger the daily workflow.
Do not comment on expired posts to "save" them — expired is expired, the
rule predates automation and stands.

---

<a name="fm2"></a>
## FM-2 — Scoring batch exhaustion (>50% of scoring batches failed)

**Means [added 2026-07-22, per-batch isolation]:** Scoring batches fail
independently now — a failed batch's records are simply not written and
tomorrow's scrape re-fetches them for free (cross-sheet dedup only checks
written rows). A MINORITY of failed batches is transient weather: the cycle
continues and Run_Log notes carry `scoring batches failed: X of Y (...)`.
FM-2 fires only when a MAJORITY failed — the surviving rows were written
FIRST (same survivors-first ordering as B4), then the cycle FAILED loudly.
This is almost always systemic: credit exhaustion (the live 2026-07-19
case), an Anthropic outage, or a broken scoring prompt.

**Check:** The FM-2 message carries an error histogram
(`error split: APIStatusError x3, ...`). One class dominating tells you
which: `APIStatusError`/`APIConnectionError` = provider side or credits;
`ValueError` = responses not parsing (prompt or model change);
`RuntimeError` = batch-count mismatches (schema drift in the reply).

**Resolve:** Transient/provider → nothing to do; tomorrow retries the
deferred records automatically. Credits → top up, then optionally
workflow_dispatch the cycle. Parse/count errors repeating → the scoring
prompt or model changed; that is rubric-patcher territory.

**Trap:** Do not loosen the 50% threshold to make red runs green — a
majority-failed scoring pass means most of the day's scrape went unscored,
and hiding that is how a quiet outage eats a week.

---

<a name="unresolved"></a>
## Unresolved queue syncs (alert only, no latch)

**Means:** A decided queue row's normalized Post_URL matched no Scored
Posts row. The row stays `Not_Synced` and retries every cycle; the alert
repeats until fixed.

**Check:** The two URL strings side by side after normalization (strip
after `?`, lowercase, strip trailing slash). Usual causes: a hand-edited
URL on either tab, or a deleted Scored Posts row.

**Resolve:** Correct the divergent URL (note which tab was wrong in the
TRIAGE line). Next cycle's sync picks it up automatically — no manual
status write needed, and preferring the automatic path keeps Sync_Status
semantics intact.

---

<a name="failedpost"></a>
## Single Failed post (alert only, no latch)

One `Failed:` row alone doesn't latch (B2 needs two consecutive). Read the
reason; if environmental, expect B2 soon and fix the cause now. If
row-specific (post deleted by author, activity id unextractable), leave it
Failed — that comment's moment is gone — and confirm the next wake posted
normally.

---

<a name="crash"></a>
## Daily cycle FAILED (crash paths)

A `Cycle_Status = FAILED` Run_Log row with an exception in Notes. The two
named abort guards:

- **Gist guard** ("Post_Text batch looks like the scoring string"): the
  write was about to commit 400-char scoring strings as Post_Text — the
  exact historical bug. Nothing was written. The fix is in code mapping,
  never in relaxing the guard.
- **Header mismatch** ("never write blindly by position"): a tab's columns
  changed. Restore the schema or update `core.py`'s column lists + version
  everything through rubric-patcher's sync step; then re-run.

Anything else: read the traceback in the Actions log, resolve, re-trigger
via workflow_dispatch. Stage handoffs are sheet state, so a re-run after a
mid-cycle crash is safe by design — completed writes are idempotent to
re-runs (dedup skips scored posts, sync skips Synced rows, the poster
skips non-blank Posted_Status).
