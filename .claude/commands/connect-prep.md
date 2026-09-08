---
description: T3 plan-prep — verify, trim to <cap, and stamp a batch of connection notes Connection_Status="ready" so the auto-connector can send them. Writes drafts+status, never sends.
---

# /connect-prep — make connection notes send-ready

The auto-connector (`auto-connect.yml`) sends **only** notes stamped
`Connection_Status="ready"`. This plan-usage pass is the ONLY thing that stamps
ready — it verifies each note is a current KB-14.5 bridge, trims it under the
account cap, and stamps it. **Old billed drafts are never stamped**, so they can
never be auto-sent. `/draft-inbound` and `/icp-worklist` just *write* connection
drafts (unstamped); this command *gates* them.

## Non-negotiables

- **Never sends. Never stamps a note you did not verify THIS run.** Writes only
  `Connection_Draft` (trimmed) + `Connection_Status`, by live header (#201/#205).
- **Incremental:** prep the top **batch** about to be sent (default ~10 per
  account), not all 78. Idempotent: skip rows already `ready`, already invited
  (`Connection_Request_Sent_Date` set), or with no substantive-reply / ICP basis.
- **Testing account** caveat applies.

## Step 1 — Candidates

Engagement Log (`1B7V9o1SWgZBNl8TsVLvcRPP4qlGW1WJ7auxOtsgT5Rg`, tab `Engagement
Log`) rows where: `Connection_Draft` non-blank; `Connection_Request_Sent_Date`
blank; `Connection_Status` not already `ready`. **Dedup by `Author_Provider_ID`
— prep ONE row per person** (leave the duplicates unstamped so the connector
never double-invites). Prefer the strongest/most-recent row per person.

## Step 2 — Per candidate: verify → trim → (rank) → stamp

1. **Verify it's a CURRENT KB-14.5 bridge**, not an old billed draft: references
   the specific exchange, **NO pitch, NO link, HuddleUp never named**, voice per
   `Posted_By`, no em/en dash, no markdown. If it fails (old/off), **re-draft it**
   per KB 14.5 (anchor on the reply/our comment) before stamping.
2. **Trim under the account cap:** free tier **<200 chars**, Premium (Derek)
   **<300** (LinkedIn-enforced, T1-verified). Posting is on Brent's FREE account,
   so <200 for those. Preserve the anchor; never truncate mid-sentence.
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
