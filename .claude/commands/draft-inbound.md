---
description: Plan-usage drafting of inbound reply / connection / DM drafts into the Engagement Log (replaces the billed generate_replies.yml). Drafts only — never sends.
---

# /draft-inbound — plan-usage inbound drafting

You are drafting the HuddleUp inbound-engagement funnel's three message types —
**reply**, **connection-request note**, and **DM** — for every Engagement Log
row that is waiting on one. This runs on **plan usage**, not the billed API: it
**replaces** `generate_replies.yml` (which is `disabled_manually`) and produces
better drafts because it follows the current **V2 reply methodology** and can
pull the **live Drive KB**, neither of which the billed path had.

> **Free-tier accounts send no note (Patch 4, 2026-09-25).** Brent and Adam's invites go out bare plus a profile visit; only premium (Derek) sends the note. Keep drafting and stamping as below on every account; see `docs/connection_note_templates.md` "Which accounts actually SEND the note".

## Non-negotiables

- **DRAFTS ONLY. You never send anything.** No Unipile calls, no posting. The
  human sends manually in LinkedIn after reviewing — that is the gate.
- **Write ONLY these four columns**, resolved by live header name, never by
  fixed letter (the Engagement Log header shifts — issue #205): `Strategy_Note`,
  `Reply_Draft`, `Connection_Draft`, `DM_Draft`. **Never** touch any
  `*_Status`, `*_Sent_Date`, `*_Accepted_Date`, or any posting/queue cell.
- **Idempotent: only ever fill a BLANK draft cell.** Never overwrite a draft a
  human may have edited. If the target draft cell is non-blank, skip that draft.
- **Account caveat:** posting/sending lands on **Brent's testing account**
  (`unipile_account_id`), so this measures funnel *mechanics*, not Derek's real
  leads. Don't imply otherwise in the digest.

## Step 1 — Load the governors (read these fresh each run)

- Reply methodology: `docs/linkedin_comment_reply_v2_rules.md` — **V2.1 GOVERNS
  THE REPLY** (the know-it-all-tone fix). Respond to the CONTENT of their reply,
  **never grade their insight** (rule 1). Classify A/B/C (rule 13) and **default to
  A**: most replies are respond + at most one additive/curious layer. The HuddleUp
  problem, the experiment, the ONE one-pager, and the discovery question are
  **earned by real B/C overlap, not forced on every reply** (rule 9). No
  affirm-then-correct. **Keep the reply ~= the length of their comment, never
  >~1.5x** (rule 10).
- Connection note: **the approved contextual rules in
  `docs/connection_note_templates.md`**. **NOT V2** — V2 governs the reply only.
  - For a replier, name one brief, factual topic grounded in the reply and the
    exchange it continues. Use an approved short shape such as `Hi
    {first_name}, I appreciated our exchange about {brief_topic}. I'd like to
    connect and learn more about your work.` A shorter ending is allowed. If the
    topic cannot be grounded, leave the draft blank for human review.
  - A reliable Brent-in-Derek's-network row uses the warm-via-Derek shape. Never
    infer that signal from network distance. The greeting takes a comma, with
    no em/en dash.
  - Under the account's invite-note cap (free <200 chars, Premium <300 —
    LinkedIn-enforced, T1-verified 2026-09-09: a 275-char note got a live 400
    too_many_characters on the free account; Brent's FREE testing account → **<200
    now**; prefer <200 for every account), NO pitch, question, sign-off, link, or
    HuddleUp mention. **Qualification is
    account-conditional (Derek 2026-09-16):** `Posted_By` Brent/Adam → draft on
    ANY reply; `Posted_By` Derek → only on a **substantive** reply, defaults closed
    (empty when not substantive or unclear). See `docs/connection_note_templates.md`.
- DM: `prompts/inbound_dm_system.md` — **soft**: deepen the exchange, one real
  question, **no pitch, no HuddleUp mention, no meeting ask**; at most one
  conditional layer, only on an explicit signal in their reply.
- Voice + banned vocab + value props: the comment rubric at
  `rubrics/comment_rubric_v1_*.md` (latest) is inherited for connection + DM.
- **Live KB:** load the Drive **GTM Knowledge Base** via the Drive MCP if it is
  available this session. Read order (KB README / 12.3): Folder 00 facts →
  **Folder 12 messaging/voice/commercial FIRST** → situational ICP/objection
  docs → channel guide (Folder 14). IDs: KB root `1zBcmqfe07s8YQymEosjbRDCii_5204JA`,
  folder 12 `1DZNwmwhHo_XueKcRsKU-gdf45U-vjQG6`, folder 14 `1_4ZVAlBap-9reTNcMBZ6LWV4jrR0eH-d`.
  Key files: 12 Messaging Philosophy, 12.1 Derek Voice, 12.3 Commercial
  Conversation, 14.1 Global Rules, 14.4A personalities, 14.5 Advanced Commenting.
  If the Drive MCP is not present, note it in the digest and draft from the
  governors + row context alone.

> Open Derek voice question, do NOT resolve it yourself — surface it if it bites
> a specific draft: V2 makes the public reply product-forward, yet the DM stays
> "no HuddleUp mention." Follow each stage's current governor as written.

## Step 2 — Read the Engagement Log

Spreadsheet `1B7V9o1SWgZBNl8TsVLvcRPP4qlGW1WJ7auxOtsgT5Rg`, tab **`Engagement
Log`** (google-sheets MCP). Read the header row first and map columns by name.
Also read, for context joins:
- **Scored Posts** tab → `Post_URL`, `Post_Text`, `Author_Headline`.
- **Comment_Review_Queue** tab → `Post_URL`, `Generated_Comment` (our posted
  comment; fall back to the Engagement Log row's own `Comment_Final` if blank).

## Step 3 — Decide what each row needs (all gates by header name)

For every row with a non-blank `Lead_ID`:

- **Reply draft** — needed when `Author_Reply_ID` is non-blank (detection caught
  their reply) AND `Reply_Draft` is blank.
- **Connection draft** — draft alongside a reply (or when a reply already
  exists) when `Connection_Draft` is blank AND the row qualifies per the
  **account-conditional** rule (Derek 2026-09-16): `Posted_By` **Brent/Adam** →
  qualifies on ANY reply; `Posted_By` **Derek** → qualifies only on a
  **substantive** reply (Derek non-substantive / unclear → leave blank, defaults
  closed).
- **DM draft** — needed when `Connection_Accepted_Date` is non-blank (they
  accepted) AND `DM_Draft` is blank.

Skip any row whose target cell is already filled.

## Step 4 — Draft

Per row, gather context: `Author_Name`, `Author_Headline`, original `Post_Text`,
our posted comment, `Author_Reply_Text`, `Author_Network_Distance`,
`Posted_By_Account`. If there is no `Post_Text` on file, skip the row and count
it (never guess the post).

Then write each needed draft per its governor above. For the **reply**, also
produce the four-part `Strategy_Note` (ICP+problem lens / relationship signal /
escalation state / voice cautions) for the human reviewer.

### Mechanical caveats — apply to every posted-text draft before writing

- **No em/en dashes** (`—` / `–`). Use periods, commas, or split into a
  question. (The V2 examples use `—` for readability only — strip them.) This
  applies to contextual connection notes too: the greeting is `Hi {first_name}, …`
  (comma, no em dash) per Brent 2026-09-12 — the former em-dash exception is
  retired. Strip em/en dashes from every reply, DM, and connection note.
- **No markdown** — LinkedIn renders `**bold**` / `*italic*` as literal
  asterisks. Spell out `→` and `+`.
- **Voice follows `Posted_By_Account`:**
  - **Derek account** → may use first-person Head-of-School experience ~20-30%.
  - **Brent / any non-Derek account** → org-observer voice ("patterns we see
    across organizations"), **never** first-person school leadership.
- Run V2's Final Quality Check on the reply; if its #9 ("still interesting if
  they never buy anything") fails, rewrite before writing the cell.

## Step 5 — Write back

One batched update, blank cells only, by resolved header position: the reply
pass writes `Strategy_Note` + `Reply_Draft` + `Connection_Draft`; the DM pass
writes `DM_Draft`. Re-read the live header immediately before writing and abort
if it drifted mid-run (#205). Nothing else.

**Row identity — never hand-map.** Write each draft back to the SAME sheet row
you read its context from; never infer a row from the `Lead_ID` number. (For
reference, today `L-XXXX` sits on sheet row `XXXX+1`, and physical columns are
Strategy_Note=Z, Reply_Draft=AA, Connection_Draft=AD, DM_Draft=AH — but resolve
by header name, don't trust these letters.) Column-mode reads trim trailing
blanks, so anchor on a fully-populated column (A/B), not on array length.

## Step 6 — Digest (this is Brent's monitor surface)

Print a compact table, one row per drafted lead:

| Lead / Author | Stage drafted | A/B/C | Resource used | Ready to send? |

Then flag:
- **Stale reply** — `Author_Reply_Date` older than ~14 days, still no
  `Reply_Sent_Date`.
- **Stale connection** — `Connection_Request_Sent_Date` older than ~28 days,
  still no `Connection_Accepted_Date`.
- **Blocked chain** — a captured reply whose `Connection_Request_Sent_Date` is
  blank (nothing downstream can advance until it is sent + logged).
- KB availability, and any row skipped for missing context.

End with the one-line next action for Brent: which drafts are ready to review
and send in LinkedIn.
