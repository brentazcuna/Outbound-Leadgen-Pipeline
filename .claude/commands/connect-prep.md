---
description: T3 plan-prep — verify, trim to <cap, and stamp a batch of connection notes Connection_Status="ready" so the auto-connector can send them. Writes drafts+status, never sends.
---

# /connect-prep — make connection notes send-ready

The auto-connector (`auto-connect.yml`) sends **only** notes stamped
`Connection_Status="ready"`. This plan-usage pass is the ONLY thing that stamps
ready — it verifies each note is an **approved contextual connection note**
(see `docs/connection_note_templates.md`), trims it under the account cap, and
stamps it. **Old billed drafts are never stamped**, so they can never be
auto-sent.
`/draft-inbound` and `/icp-worklist` just *write* connection drafts (unstamped);
this command *gates* them.

> **Free-tier accounts send no note (Patch 4, 2026-09-25).** Brent and Adam's invites go out bare plus a profile visit; only premium (Derek) sends the note. Keep drafting and stamping as below on every account; see `docs/connection_note_templates.md` "Which accounts actually SEND the note".

> **Automated lane (2026-09-30).** Rows stamped by `src/icp_autoconnect.py` ("Auto ICP lane" tag in `Strategy_Note`) were verified in code and are already `ready`; do not re-draft or re-stamp them. See `docs/connection_note_templates.md`, "Automated non-replier lane".

## Non-negotiables

- **Never sends. Never stamps a note you did not verify THIS run.** Writes only
  `Connection_Draft` (trimmed) + `Connection_Status`, by live header (#201/#205).
- **Incremental:** prep the top **batch** about to be sent (default ~10 per
  account), not all 78. Idempotent: skip rows already `ready`, already invited
  (`Connection_Request_Sent_Date` set), or with no qualifying basis. **Basis is
  account-conditional (Derek 2026-09-16, see `docs/connection_note_templates.md`):**
  Brent/Adam rows qualify on ANY reply; Derek rows need a SUBSTANTIVE reply; either
  account also qualifies on an ICP (non-replier) basis.
- **Sending account:** each reply and invite sends from the row's own account
  (`Posted_By_Account`), so voice and caps follow `Posted_By`.

## Step 1 — Candidates

Engagement Log (`1B7V9o1SWgZBNl8TsVLvcRPP4qlGW1WJ7auxOtsgT5Rg`, tab `Engagement
Log`) rows where: `Connection_Draft` non-blank; `Connection_Request_Sent_Date`
blank; `Connection_Status` not already `ready`. **Dedup by `Author_Provider_ID`
— prep ONE row per person** (leave the duplicates unstamped so the connector
never double-invites). Prefer the strongest/most-recent row per person.

## Step 2 — Per candidate: verify → trim → (rank) → stamp

1. **Verify it's an APPROVED contextual connection note**
   (`docs/connection_note_templates.md`), not an old billed draft. It must use
   the correct lane (replier / proactive ICP / reliable warm-via-Derek), name
   one brief factual topic grounded in that lane's source context, and use an
   approved short ending. The greeting is `Hi {first_name}, …` with a comma and
   **no em/en dash**. NO pitch, question, sign-off, link, or HuddleUp mention.
   Do not claim shared problems or goals unless the source explicitly supports
   that claim. If the topic cannot be verified, leave the note unstamped for
   human review. If the wording is stale or ungrounded, re-draft it from the
   source context before stamping.
2. **Trim under the account cap:** free tier **<200 chars**, Premium (Derek)
   **<300** (LinkedIn-enforced, T1-verified). Prefer <200 for every account;
   <200 is mandatory on the free accounts (Brent, Adam). Shorten the
   topic or use the shorter approved ending; never truncate mid-sentence.
3. **ICP rank (optional for now):** if an `ICP_Rank` convention is in place, write
   it (lower = stronger). Deferred until the rank-storage decision is made — the
   connector falls back to input order without it.
4. **Stamp `Connection_Status = "ready"`** (exact, lowercase) once 1–2 hold.

Write the trimmed `Connection_Draft` and the `ready` status in one batched update.

## Step 3 — Report

Per account: how many stamped ready, how many re-drafted (were old/off), how many
dedup-collapsed, how many skipped (already ready / invited / no basis). Then note:
the connector's next dry-run should now show these in "would send."

## After

Run `auto-connect.yml` (DRY-RUN) to see the connector pick from what you stamped —
it sends nothing, just logs the top picks per account (Accounts tab `Connect_Daily_Cap`) it would invite.
