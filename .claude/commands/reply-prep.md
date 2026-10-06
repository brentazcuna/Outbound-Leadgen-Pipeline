---
description: T2 plan-prep — verify V2 reply drafts and stamp Reply_Status="ready" so the auto-reply sender posts them. Writes status (and re-draft if needed), never sends.
---

# /reply-prep — make reply drafts send-ready

The auto-reply sender (`auto-reply-live.yml`) posts **only** replies stamped
`Reply_Status="ready"`. This plan-usage pass is the ONLY thing that stamps ready:
it verifies each `Reply_Draft` is a current **V2** reply, then stamps it. Old
billed reply drafts are never stamped -> never auto-posted. (Same safeguard as
`/connect-prep` does for connection notes.)

> **For daily use, run `/process-replies` instead.** It runs these same checks
> on the overnight drafts (last 14 days), drafts new captures, stale-skips
> replies older than 14 days, and holds Derek's drafts for his approval. Keep
> this command for one-off cleanups: a batch outside that window, or a re-check
> after a rules change.

## Non-negotiables

- **Never sends.** Writes only `Reply_Status` (and `Reply_Draft`, if a draft
  needs fixing), by live header (#201/#205).
- **Never stamp a draft you did not verify THIS run.** Incremental: prep the top
  batch about to be posted (default ~10/account), not all ~102. Idempotent: skip
  rows already `ready`, already sent (`Reply_Sent_Date` set), or with no captured
  author reply (`Author_Reply_ID` blank).
- **Sending account:** each reply and invite sends from the row's own account
  (`Posted_By_Account`), so voice and caps follow `Posted_By`.

## Step 1 — Candidates

Engagement Log (`1B7V9o1SWgZBNl8TsVLvcRPP4qlGW1WJ7auxOtsgT5Rg`): rows where
`Reply_Draft` non-blank, `Reply_Sent_Date` blank, `Reply_Status` not `ready`, and
`Author_Reply_ID` non-blank (there is an author reply to reply to). No per-person
dedup -- a reply is per THREAD, so one author on two posts is two replies.

## Step 2 — Per candidate: verify -> (re-draft) -> stamp

Governor: **`docs/linkedin_comment_reply_v2_rules.md`** (**V2.1** — the
know-it-all-tone fix). Verify the draft is a current V2.1 reply:
- Responds to the **content** of their reply, and does **NOT grade their insight**
  (no "that's a precise/sharp/clean way to put it") — rule 1. This is the #1 thing
  to catch; a grading opener is an automatic re-draft.
- **Earned, not forced (rule 9/13):** most replies are Class A — respond + at most
  one additive/curious layer. The HuddleUp problem, the experiment, the one-pager
  link, and the discovery question are earned by real B/C overlap, not on every
  reply. No affirm-then-correct ("the hard part is...").
- **Length (rule 10):** roughly the size of their comment, never >~1.5x. A reply 3x
  their comment is a re-draft.
- A link is allowed (at most ONE, only when earned).
Mechanical: **no em/en dash, no markdown** (LinkedIn renders literally); voice per
`Posted_By` (Derek HoS <=20-30%; Brent org-observer, never first-person school
leadership). If the draft is old/off (pre-v2.1 tone, grading, over-long, forced
skeleton), **re-draft it per V2.1** before stamping. Then stamp
`Reply_Status = "ready"` (exact, lowercase).

## Step 3 — Report

Per account: how many stamped ready, how many re-drafted, how many skipped
(already ready / sent / no captured reply). Then note: the sender's next dry-run
(`auto-reply.yml`) should show these in "would send".

## After

Run `auto-reply.yml` (DRY-RUN) to see what the sender would post. Live send is
`auto-reply-live.yml`, gated by the `autosend_reply` Config flag (default off).
