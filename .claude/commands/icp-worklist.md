---
description: Proactive every-other-day ICP pass across both accounts' posted comments — builds a follow / connect / light-reply worklist for Derek to execute by hand. Read-only, never sends, never writes.
---

# /icp-worklist — proactive ICP outreach worklist

Derek's every-other-day routine: go through the authors we've posted automated
comments to (both accounts) and, for the ICPs, **follow**, **connect**, and send
a few **short complimentary replies**. This command does the hunting and the ICP
judgment so his ~90 minutes is spent executing clicks, not scanning.

This is the **proactive** sibling of `/draft-inbound`. `/draft-inbound` fires
when an author *replies* to us (→ forward V2 reply). This fires on authors
*regardless of reply* (→ follow / connect / light nudge). Do not double-handle:
a row that already has a captured reply belongs to `/draft-inbound`.

## Non-negotiables

- **READ-ONLY. This command sends nothing and writes nothing** — no Unipile
  calls, no sheet writes. It produces a worklist; **Derek executes every action
  by hand** in LinkedIn. That is the gate and the ToS-safe arrangement.
- **Account caveat:** the accounts here include **Brent's testing account**
  (`unipile_account_id`). Mass-connecting from it carries real ban risk — keep
  connect volume conservative (see the rate guardrail below).

## Step 1 — Scope the run (keep it bounded)

Default window: authors we commented on in the **last 14 days** (or the window
Brent names when invoking). Do NOT re-scan the whole 489-row history every run —
this is a recurring pass, not a backfill.

## Step 2 — Read the data

Spreadsheet `1B7V9o1SWgZBNl8TsVLvcRPP4qlGW1WJ7auxOtsgT5Rg` (google-sheets MCP).
- **Engagement Log** tab — per Lead row: `Author_Name`, `Author_LI_URL`
  (one-click profile), `Post_URL`, `Posted_By` (display name of the commenting
  account), `Posted_By_Account`, `Author_Provider_ID`, `Author_Reply_ID`,
  `Connection_Request_Sent_Date`, `Connection_Accepted_Date`. Resolve columns by
  live header name, not letter (#201/#205).
- **Scored Posts** tab — join on `Post_URL` for `Author_Headline` + `Post_Text`
  (the ICP signal + what they posted).
- Load the Drive **GTM Knowledge Base** ICP references if the Drive MCP is
  available: **14.3 ICP signals**, **02 ICP Playbooks**, **00.0 voice** (folder
  IDs in `/draft-inbound`). If absent, assess from headline + post + note it.

## Step 3 — Assess ICP per author

From `Author_Headline` + `Post_Text` against KB 14.3 / 02: verdict
**STRONG / POSSIBLE / NO**, with a one-line why (who they are, which ICP
territory). School / district / org leaders and the people who advise them are
the core; pure vendors pitching their own product are usually NO.

## Step 4 — Recommend one action per author

Decide, defaults-closed:

- **FOLLOW + CONNECT (paired)** — one action on the best ICPs, from the
  commenting account (`Posted_By`), only when `Connection_Request_Sent_Date` is
  blank (not already invited). Since we only connect with the best ICPs, the
  follow rides along with the connect on the same person (Brent, 2026-09-09) —
  not a separate broad tier. **Cap: the top 5 by ICP fit per account per ET day**
  — rank the candidates and surface only the best 5 for each account; the rest
  wait for the next ET day. Settles "connect with almost all" → **follow+connect
  the 5/day/account best ICP first**, under LinkedIn's invite ceiling and safe on
  the testing account.
- **LIGHT REPLY** — a *few* only (cap ~5 per run), where a short complimentary
  or carry-forward line genuinely adds warmth. Draft the one-liner in the
  **light register** (compliment / build one step), **not** the V2 problem-and-
  link register — this author has not engaged yet. ⚠️ Register is a Derek flag.
- **SKIP** — NO-ICP; already invited/connected; or `Author_Reply_ID` present
  (→ note "replied — V2 reply queued via /draft-inbound", so Derek handles it
  in the richer flow, not here).

**Rate guardrail:** **FOLLOW+CONNECT is capped at the top 5 by ICP per account
per ET day.** ICPs above the 5 are **deferred to the next ET day** (they keep
their place in the ranked queue), not actioned this run. Say in the digest how
many were deferred per account.

**Dedup:** one action per *person*, even across multiple posts or both accounts.
If both accounts commented on the same author, pick ONE commenting account
(default: the one with the stronger/most-recent context) and say which.

## Step 5 — Mechanical caveats (on any drafted reply line)

No em/en dashes, no markdown (spell out `→` / `+`), and voice per `Posted_By`:
Derek account may go first-person Head-of-School ~20-30%; Brent / any non-Derek
account is an org-observer, never first-person school leadership.

## Step 6 — Output the worklist (Derek's execution surface)

Group by action (FOLLOW+CONNECT, LIGHT REPLY), each as a table:

| Author | ICP (why) | From account | Profile | Draft line (reply only) |

Then:
- Counts per action; how many SKIPPED and why (already-invited / replied / non-ICP).
- Whether the 5/account/day cap bit, and how many ICPs were deferred to the next ET day.
- KB availability.
- **Decisions:**
  1. **Connect volume — DECIDED (Brent, 2026-09-09):** top 5 by ICP per account
     per ET day. Report how many deferred. (FYI to Derek, not a blocker.)
  2. **Reply register — OPEN (Derek):** LIGHT touch here (not V2 forward).
     Confirm the split (light when they haven't engaged, V2 once they reply), or
     change it?

## Known gap (surface once, don't re-solve each run)

There is **no follow-tracking column** in the Engagement Log, so a followed
author will resurface next run. Options for later: add a lightweight
`Proactive_Status` marker (Engagement Log is a hand-managed tab — treat any
column add with #201 care), or keep this read-only and rely on the recency
window. `Connection_Request_Sent_Date` DOES gate CONNECT, so invites don't
re-surface once that cell is logged.
