---
description: T3 plan-prep — verify, trim to <cap, and stamp a batch of connection notes Connection_Status="ready" so the auto-connector can send them. Writes drafts+status, never sends.
---

# /connect-prep — make connection notes send-ready

The auto-connector (`auto-connect.yml`) sends **only** notes stamped
`Connection_Status="ready"`. This plan-usage pass is the ONLY thing that stamps
ready — it verifies each note is an **approved connection note** (the approved
static template — static for ALL connection requests per Derek 2026-09-11, see
`docs/connection_note_templates.md`), trims it under the account cap, and stamps
it. **Old billed drafts are never stamped**, so they can never be auto-sent.
`/draft-inbound` and `/icp-worklist` just *write* connection drafts (unstamped);
this command *gates* them.

## Non-negotiables

- **Never sends. Never stamps a note you did not verify THIS run.** Writes only
  `Connection_Draft` (trimmed) + `Connection_Status`, by live header (#201/#205).
- **Incremental:** prep the top **batch** about to be sent (default ~10 per
  account), not all 78. Idempotent: skip rows already `ready`, already invited
  (`Connection_Request_Sent_Date` set), or with no qualifying basis. **Basis is
  account-conditional (Derek 2026-09-16, see `docs/connection_note_templates.md`):**
  Brent/Adam rows qualify on ANY reply; Derek rows need a SUBSTANTIVE reply; either
  account also qualifies on an ICP (non-replier) basis.
- **Testing account** caveat applies.

## Step 1 — Candidates

Engagement Log (`1B7V9o1SWgZBNl8TsVLvcRPP4qlGW1WJ7auxOtsgT5Rg`, tab `Engagement
Log`) rows where: `Connection_Draft` non-blank; `Connection_Request_Sent_Date`
blank; `Connection_Status` not already `ready`. **Dedup by `Author_Provider_ID`
— prep ONE row per person** (leave the duplicates unstamped so the connector
never double-invites). Prefer the strongest/most-recent row per person.

## Step 2 — Per candidate: verify → trim → (rank) → stamp

1. **Verify it's an APPROVED connection note** (`docs/connection_note_templates.md`),
   not an old billed draft. **One accepted shape (Derek 2026-09-11): the approved
   STATIC template — replier or not.** It must match one of the templates in the
   doc with only `{first_name}` filled, routed correctly by `Posted_By`
   (Brent-in-Derek's-network → template 3; else the prospect note 1/2). **KEEP its
   greeting comma** (`Hi {first_name}, …`) — **no em dash** (Brent 2026-09-12);
   if a draft still has the old em-dash greeting, fix it to the comma. NO pitch,
   NO link, HuddleUp never named. If it fails (old billed
   draft, a personalized/off-template note, or wrong routing), **re-draft it to the
   correct static template** before stamping. (The former KB-14.5 personalized
   replier bridge is RETIRED.)
2. **Trim under the account cap:** free tier **<200 chars**, Premium (Derek)
   **<300** (LinkedIn-enforced, T1-verified). Posting is on Brent's FREE account,
   so <200 for those. Preserve the anchor; never truncate mid-sentence. (Template 3
   is pre-trimmed to fit; a longer `{first_name}` should still hold, but re-check.)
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
it sends nothing, just logs the top-5/account/ET-day it would invite.
