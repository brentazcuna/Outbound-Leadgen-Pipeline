---
description: The daily reply pass — draft newly-captured author replies, verify + rewrite the overnight drafts, stamp Brent/Adam ready, show Derek's for approval, and stale-skip old ones. Plan-usage, never sends.
---

# /process-replies — the daily reply pass (one trigger)

Detection auto-captures author replies; the billed `generate_replies.yml`
(dispatched by the Cloudflare Worker on the detection tick, 0/8/16 UTC) drafts
some of them overnight; the senders auto-post only what is `ready`. This
plan-usage pass is the **manual step between**: run it **each morning** and it
handles every blank-status reply in one go. It drafts the new captures, re-checks
the overnight drafts with the `/reply-prep` checks (rewriting any that fail),
stamps Brent's and Adam's ready, holds Derek's for his approval, and stale-skips
the old ones. **Never sends.**

`/reply-prep` remains for one-off cleanups (a batch outside this window, a
re-check after a rules change); for daily use, this command replaces it.

> **Free-tier accounts send no note (Patch 4, 2026-09-25).** Brent and Adam's invites go out bare plus a profile visit; only premium (Derek) sends the note. Keep drafting and stamping as below on every account; see `docs/connection_note_templates.md` "Which accounts actually SEND the note".

## Non-negotiables

- **Never sends.** Writes only `Strategy_Note`, `Reply_Draft`, `Reply_Status`,
  `Connection_Draft`, `Connection_Status` — by live header (#201/#205).
- **Never stamps a draft you did not verify THIS run.** An overnight draft is
  unverified until it passes Step 4.
- **Derek's replies wait for Derek.** Show them; stamp only after he approves.
- **Idempotent:** never touch a row already `ready`, sent (`Reply_Sent_Date`
  set), or carrying any other `Reply_Status` (skip, already replied, …). Work
  only on rows with a captured reply (`Author_Reply_ID` non-blank) and a BLANK
  `Reply_Status`.
- **Row identity:** write back to the same sheet row you read, re-checking
  `Lead_ID` + `Author_Reply_ID` and that `Reply_Status` is still blank
  immediately before the write. Re-read the live header and abort if it
  drifted.
- Each reply and invite sends from **the row's own account**
  (`Posted_By_Account`), so voice and caps follow `Posted_By`.

## Step 1 — Find and sort the work

Engagement Log (`1B7V9o1SWgZBNl8TsVLvcRPP4qlGW1WJ7auxOtsgT5Rg`): every row with
`Author_Reply_ID` non-blank, `Reply_Status` blank, `Reply_Sent_Date` blank.

**Age** = today (ET) minus `Author_Reply_Date`. The cell is usually the friendly
form (`Monday, 5 October 2026, 8:00 PM ET`), occasionally raw ISO; parse both
(`latest_reply_drafts.py` has the parser). A date you cannot parse is listed in
the report, never acted on.

Sort each row into exactly one bucket:

| Bucket | Rule | Action |
|---|---|---|
| **Stale** | age > 14 days | `Reply_Status = "skip (stale)"` (Step 5). No drafting, no verifying. |
| **New** | age <= 14, `Reply_Draft` blank | Draft (Step 3), then verify (Step 4). |
| **Overnight** | age <= 7, `Reply_Draft` filled | Verify (Step 4), rewriting if it fails. |
| **Overnight, 8–14 days** | 8 <= age <= 14, `Reply_Draft` filled | List with dates; do not stamp. Derek decides. |

A captured reply with empty `Author_Reply_Text` has nothing to respond to:
leave it blank and list it (it is usually a scrape gap).

## Step 2 — Load governors + context

- Reply: `docs/linkedin_comment_reply_v2_rules.md` (**V2.2**: v2.1 tone fix +
  the banned voice phrases).
- Connection note: **approved contextual rules**
  (`docs/connection_note_templates.md`), NOT V2. Name one brief topic grounded
  in the reply and its exchange.
- Live Drive **GTM KB** (folder 12 first) if the Drive MCP is available.
- Per row, join **Scored Posts** (`Post_URL` → `Post_Text`, `Author_Headline`)
  and the queue (`Post_URL` → `Generated_Comment` = our posted comment; fall
  back to the row's `Comment_Final`).

## Step 3 — Draft the New bucket (per row)

1. **Reply_Draft** — **V2.1** (know-it-all-tone fix): respond to the CONTENT of
   their reply, never grade their insight (rule 1). Default is Class A — respond +
   at most one additive/curious layer; the HuddleUp problem, experiment, one-pager,
   and discovery question are earned by real B/C overlap, not forced on every reply
   (rules 9/13). No affirm-then-correct. **Length ~= their comment, never >~1.5x**
   (rule 10). One link allowed only when earned. A bare "thank you" gets a short
   warm close-out with no question.
2. **Connection_Draft** — the approved contextual note
   (`docs/connection_note_templates.md`). **Qualification is account-conditional
   (Derek 2026-09-16):** if `Posted_By` is **Brent Azcuna or Adam Spencer**, draft
   on ANY reply (a reply was captured on this row); if `Posted_By` is **Derek
   Luebbe**, draft ONLY when the reply is **substantive** (defaults closed). Name
   one brief, factual topic from the reply/exchange and use an approved short
   shape. A reliable Brent-in-Derek's-network row uses the warm-via-Derek shape;
   never infer that signal from network distance. If the topic cannot be
   grounded, leave the draft blank for human review. Under the account cap (free
   <200 / Premium <300; prefer <200 for all), NO pitch, question, sign-off, link,
   or HuddleUp mention. Dedup per person (one per provider): skip anyone already
   drafted, ready, or invited on any row.
3. **Strategy_Note** — the four-part reviewer note (ICP+problem / signal /
   escalation / voice cautions).

## Step 4 — Verify (New + Overnight buckets) — the `/reply-prep` checks

Every reply about to be stamped, whether drafted in Step 3 or overnight, must
pass all of these. If an overnight draft fails any, **rewrite it per V2.1**
before it can be stamped:

- Responds to the **content** of their reply; does **not grade their insight**
  ("that's a precise / sharp / honest way to put it"). A grading opener is an
  automatic rewrite.
- **Earned, not forced:** Class A by default; no problem / thesis / resource /
  discovery question unless their words show real B/C overlap. No
  affirm-then-correct ("the hard part is…", "the real test is…").
- **Length:** roughly their comment's length, never more than ~1.5x (close-outs
  to a bare "thanks" excepted).
- **Mechanical:** no em/en dash, no markdown, at most one link, and none of the
  V2.2 banned voice phrases (`auto_reply.reply_banned_phrases` is the same check
  the sender applies: a `ready` row that trips it is held, never sent).
- **Voice per `Posted_By`:** Derek may use Head-of-School experience (~20-30%);
  Brent / Adam are org-observers, never first-person school leadership. Never
  invent personal facts or post details that are not in the source.
- V2's **Final Quality Check** (rewrite if #9 or any of #10-#14 fire).
- Reply aimed at someone else: if the captured reply opens by tagging a
  different person, it may not be addressed to us. Flag it; do not stamp it
  without a human call.

Connection notes drafted in Step 3 get the connection-note checks
(`/connect-prep` Step 2: approved shape, grounded topic, comma greeting, under
cap).

## Step 5 — Write, then show Derek's

1. **One batched write, now:**
   - Brent / Adam rows that passed Step 4: the (possibly rewritten)
     `Reply_Draft` + `Reply_Status = "ready"`, plus any new `Strategy_Note`, and
     any new `Connection_Draft` + `Connection_Status = "ready"`.
   - Stale rows: `Reply_Status = "skip (stale)"`.
   - Derek rows: write nothing yet.
2. **Show Derek's drafts** in full, one per line:
   `Lead · Author · reply date: <draft>`. Include any Derek connection note
   drafted this run in the same list. Note which were rewritten from the
   overnight draft and why (grading, length, banned phrase, …).
3. **Wait for his answer.** On approval, write the approved `Reply_Draft` +
   `Reply_Status = "ready"` (and any approved connection note + `ready`) in one
   batch. Apply his edits verbatim; anything he rejects stays unstamped (or gets
   the status he names).

## Step 6 — Report

End with these counts (per account where it helps):

- **New drafts** written this run.
- **Overnight drafts stamped** ready (and how many were rewritten first).
- **Stale skipped** (`skip (stale)`).
- **Waiting on Derek** — his drafts awaiting approval, plus the 8–14-day
  overnight list (with dates), plus anything flagged (empty reply text,
  unparseable date, reply aimed at someone else).

Then note: `auto-reply-live.yml` (and `auto-connect-live.yml`) pick up the
`ready` rows on their next spaced wakes; an `auto-reply.yml` dry run shows what
would send.
