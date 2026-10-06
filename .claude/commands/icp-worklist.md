---
description: Proactive ICP pass — for authors we commented on who HAVEN'T replied, drafts a short post-context connection note + ICP rank into the Engagement Log, feeding the auto-connect queue. Writes drafts, never sends.
---

# /icp-worklist — proactive ICP connect candidates

Derek wants us reaching the ICP authors we've commented on even when they never
replied. This is the **proactive** sibling of `/draft-inbound`:

- `/draft-inbound` = **reactive** — authors who *replied* → reply + connection + DM.
- `/icp-worklist` = **proactive** — authors who *haven't* replied → a connection
  note + ICP rank, so they enter the connect funnel too.

Both are plan-usage **drafters** that write to the Engagement Log; the **pipeline
auto-sends** what they draft (per-account `Connect_Daily_Cap`, best-ICP first — see
`docs/send_detection_poll_spec_2026-09-09.md`). This command does **not** ask
anyone to click, and does **not** send.

> **Free-tier accounts send no note (Patch 4, 2026-09-25).** Brent and Adam's invites go out bare plus a profile visit; only premium (Derek) sends the note. Keep drafting and stamping as below on every account; see `docs/connection_note_templates.md` "Which accounts actually SEND the note".

> **Automated lane (2026-09-30).** `main.daily` now drafts and stamps rank-1/2 non-repliers on Derek's and Adam's accounts after `auto_connect_nonreplier_days` (see `docs/connection_note_templates.md`, "Automated non-replier lane"). Rows it stamped carry an "Auto ICP lane" tag in `Strategy_Note`; skip them. This command still covers Brent's account, rank 3+ fits, and anything the lane skipped.

## Non-negotiables

- **DRAFTS ONLY. Never sends.** Writes exactly `Connection_Draft` + the ICP-rank
  cell, by live header name (#201/#205). **Never** any `*_Status`, `*_Sent_Date`,
  `*_Accepted_Date`, `Reply_Draft`, or posting cell.
- **Idempotent** — only fill a blank `Connection_Draft`; never overwrite.
- **Dedup by `Author_Provider_ID` (HARD).** One connection candidate per PERSON,
  even when they have many rows (repeat authors are common). Pick the row with
  the strongest/most-recent context; leave the duplicates' `Connection_Draft`
  blank so the auto-connector never double-invites one person.
- **No cap here.** The per-account daily cap (Accounts tab `Connect_Daily_Cap`) + spacing live in the auto-connector,
  which ranks ALL candidates (this command's + `/draft-inbound`'s) and sends the
  best 5. This command just drafts + ranks; it never rations.
- **Sending account:** each reply and invite sends from the row's own account
  (`Posted_By_Account`), so voice and caps follow `Posted_By`.

## Step 1 — Scope (bounded, non-repliers only)

Engagement Log rows with a non-blank `Lead_ID` where:
- `Author_Reply_ID` is **blank** (no reply — reply rows belong to `/draft-inbound`),
- `Connection_Request_Sent_Date` is **blank** (not already invited),
- `Connection_Draft` is **blank** (not already drafted),
- commented on within the recency window (default last 14 days, or as invoked).

## Step 2 — Read

Spreadsheet `1B7V9o1SWgZBNl8TsVLvcRPP4qlGW1WJ7auxOtsgT5Rg` (google-sheets MCP):
- **Engagement Log** — `Author_Name`, `Author_LI_URL`, `Post_URL`, `Posted_By`,
  `Posted_By_Account`, `Author_Provider_ID`, plus the gate cells above.
- **Scored Posts** — join on `Post_URL` for `Author_Headline` + `Post_Text`.
- Drive **GTM KB** (ICP: 14.3 signals, 02 playbooks; voice: 00.0) if the Drive
  MCP is available (folder IDs in `/draft-inbound`); else note it and use
  headline + post.

## Step 3 — Assess ICP + rank

Per author (deduped): verdict **STRONG / POSSIBLE / NO** with a one-line why, and
an **ICP rank score** the auto-connector can sort on. School / district / org
leaders and their advisers are core; vendors pitching their own product are NO.

## Step 4 — Draft the connection note (STRONG or POSSIBLE only)

Governor: **the approved contextual rules**
(`docs/connection_note_templates.md`, same as `/draft-inbound`'s connection
note, **NOT V2**). Ground the note in one brief, factual topic from `Post_Text`:
`Hi {first_name}, I appreciated your post about {brief_topic}. I'd like to
connect and learn more about your work.` The shorter ending, `I'd like to
connect.`, is also allowed. If the topic cannot be grounded reliably, leave the
draft blank for human review. Reliable Brent-in-Derek's-network rows use the
warm-via-Derek shape instead; never infer that signal from network distance.
Greeting takes a comma, with NO em/en dash; no markdown.
**Under the account's invite-note cap** (free <200 chars, Premium <300; prefer
<200 for every account — LinkedIn-enforced, T1-verified 2026-09-09; <200 is
mandatory on the free accounts, Brent and Adam), NO pitch, question, sign-off, link, or
HuddleUp mention. NO-ICP rows: no draft.

> **Light complimentary replies (Derek's "reply to a few") are DEFERRED, not
> automated.** Auto-replying to someone who never engaged = commenting twice on
> their thread (fingerprint/spam risk). Keep it a later human-optional touch, out
> of this automated path.

Follow is **paired with the connect at send time** (auto), not a separate action
here.

## Step 5 — Write back

Blank cells only, by resolved header: `Connection_Draft` + the ICP-rank cell,
deduped per person. Re-verify the live header before writing (#205). Nothing else.

## Step 6 — Report

- Candidates drafted (per account), ICP-rank distribution.
- **Dedup collisions collapsed** — how many repeat-author rows were left blank so
  one person gets one candidate.
- Skipped + why (NO-ICP / already invited / already drafted / has a reply → in
  `/draft-inbound`'s lane). KB availability.
- Note that these now sit in the shared auto-connect queue; the pipeline sends
  the top picks per account per ET day (`Connect_Daily_Cap`). Nothing to click.

## Open Derek item (surface, don't resolve)

The light complimentary reply (Derek's step 2) is parked — confirm whether he
wants it at all under automation, or only the connect+follow path.
