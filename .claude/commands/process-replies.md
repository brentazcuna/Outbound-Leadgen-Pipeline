---
description: One-pass processing of newly-captured author replies — draft (V2 reply + contextual connection + Strategy_Note), verify, and stamp ready so the schedulers send them. Plan-usage, never sends.
---

# /process-replies — draft + ready-stamp new author replies (one trigger)

Detection auto-captures author replies; the senders auto-post what's `ready`. This
plan-usage pass is the **manual step between** — it drafts the newly-captured
replies and stamps them ready, folding `/draft-inbound` + `/reply-prep` +
`/connect-prep` into ONE run. Run it on a cadence (e.g. daily) to keep the
scheduled senders fed. **Never sends.**

> **Free-tier accounts send no note (Patch 4, 2026-09-25).** Brent and Adam's invites go out bare plus a profile visit; only premium (Derek) sends the note. Keep drafting and stamping as below on every account; see `docs/connection_note_templates.md` "Which accounts actually SEND the note".

## Non-negotiables

- **Never sends.** Writes only `Strategy_Note`, `Reply_Draft`, `Reply_Status`,
  `Connection_Draft`, `Connection_Status` — by live header (#201/#205).
- **Idempotent / incremental:** only rows with a captured reply and NO draft yet.
  Never re-draft or re-stamp a row already drafted/ready/sent.
- **Testing account** caveat applies.

## Step 1 — Find the work

Engagement Log (`1B7V9o1SWgZBNl8TsVLvcRPP4qlGW1WJ7auxOtsgT5Rg`): rows where
`Author_Reply_ID` is non-blank (detection captured a reply) AND `Reply_Draft` is
blank (not yet drafted). These are the new captures the sweep hasn't reached.

## Step 2 — Load governors + context

- Reply: `docs/linkedin_comment_reply_v2_rules.md` (**V2**).
- Connection note: **approved contextual rules**
  (`docs/connection_note_templates.md`), NOT V2. Name one brief topic grounded
  in the reply and its exchange.
- Live Drive **GTM KB** (folder 12 first) if the Drive MCP is available.
- Per row, join **Scored Posts** (`Post_URL` → `Post_Text`, `Author_Headline`)
  and the queue (`Post_URL` → `Generated_Comment` = our posted comment).

## Step 3 — Draft (per row)

1. **Reply_Draft** — **V2.1** (know-it-all-tone fix): respond to the CONTENT of
   their reply, never grade their insight (rule 1). Default is Class A — respond +
   at most one additive/curious layer; the HuddleUp problem, experiment, one-pager,
   and discovery question are earned by real B/C overlap, not forced on every reply
   (rules 9/13). No affirm-then-correct. **Length ~= their comment, never >~1.5x**
   (rule 10). One link allowed only when earned.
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
   or HuddleUp mention. Dedup per person (one per provider).
3. **Strategy_Note** — the four-part reviewer note (ICP+problem / signal /
   escalation / voice cautions).
4. **Mechanical:** no markdown. **Reply_Draft:** no em/en dash; voice per
   `Posted_By` (Derek HoS ≤20-30%; Brent/non-Derek org-observer, never first-person
   school leadership). **Connection_Draft:** greeting takes a comma, with NO
   em/en dash (`Hi {first_name}, …`). Keep it short and factual.

## Step 4 — Verify + stamp ready

Run V2's Final Quality Check on the reply (rewrite if #9 fails). Then stamp:
- `Reply_Status = "ready"` once the reply passes.
- `Connection_Status = "ready"` once the connection note passes (only the drafted,
  deduped ones).
Write everything in one batched update (drafts + statuses), by live header.

## Step 5 — Report

Counts: replies drafted+stamped, connection notes drafted+stamped, skipped
(already drafted / no context / didn't qualify for a connection note — Derek row
with a non-substantive reply). Note: the scheduled
`auto-reply-live.yml` (and `auto-connect-live.yml`) will pick these up on their
next spaced wakes.
