# Send-detection poll — spec (2026-09-09)

**Status:** SPEC, not built. Author: plan session with Brent. Effort, gated
(spec → tickets → implement → review).

## Why

The `/draft-inbound` run on 2026-09-09 proved the funnel is 100% stalled at the
**send/log** step: across all 489 leads, `Reply_Sent_Date` (AC),
`Connection_Request_Sent_Date` (AF), and `Connection_Accepted_Date` (AG) are
**entirely empty**. ~100 reply drafts and ~68 connection-note drafts sit ready
and unsent; no DM can ever draft because no connection is logged as accepted.

Derek sends by hand in LinkedIn. Nothing logs what he sent, so nothing advances.
This poll **reads the account's actual state via Unipile and back-fills the
sent/accepted dates**, turning hand-sent actions into logged funnel state — with
no new manual logging and no automated sending.

## The unlock (why this is cheap)

**`detection.run_acceptance_watch()` already exists and works** — it polls
`GET /users/{provider_id}` → `is_relationship` → writes `Connection_Accepted_Date`,
which already triggers `inbound_generation.run_dm()` to draft the DM. It is
**inert only because its gate is a non-blank `Connection_Request_Sent_Date`**,
and that column is empty everywhere.

**So the single highest-value detection is logging `Connection_Request_Sent_Date`
(AF).** The moment AF is populated, the already-built AG→DM chain runs on its
own. This poll's Phase 1 is therefore small and unblocks a lot.

## What the poll detects (three sub-tasks, priority order)

The match key throughout is **`Author_Provider_ID`** (Engagement Log col U),
already captured at post time. Query **as the owning account**
(`Posted_By_Account`, col J) — an invite/DM is only visible to the account that
sent it.

| # | Detect | Log to | Endpoint (route) | Gates anything downstream? |
|---|---|---|---|---|
| **B** | connection request sent to the author | `Connection_Request_Sent_Date` (AF), `Connection_Status` (AE) | `GET /users/invite/sent` (batch per account) — fallback `GET /users/{id}` → `invitation.type==SENT` | ✅ **YES — unblocks the existing acceptance watch → AG → DM draft.** The linchpin. |
| **C** | DM sent to the author (now 1st-degree) | `DM_Sent_Date` (AJ), `DM_Status` (AI) | `GET /chats` per account → match attendee provider_id → latest outbound message in that chat | metric only |
| **A** | our reply posted under our comment | `Reply_Sent_Date` (AC), `Reply_Status` (AB) | reuse `resolve_post` + `list_comment_replies`; find a reply authored by **our** account under our comment | metric only |

**Priority: B ≫ C ≈ A.** B gates the whole DM branch; C and A are tracking
metrics that gate nothing. Ship B first.

## Explicitly NOT the poll's job

- **`Connection_Accepted_Date` (AG)** — already owned by
  `detection.run_acceptance_watch()`. The poll only feeds it its trigger (AF).
  Do not duplicate.
- **`DM_Reply_Date` / `Meeting_Booked_Date`** — the actual outcome signals, and
  **neither column exists yet**. Adding them is a separate schema change (treat
  the Engagement Log with #201/#205 care — it is hand-managed). The goal ("do
  they end up in a meeting") cannot be measured until these exist. Track as a
  follow-on, not part of this poll.

## MAKE-OR-BREAK verification (do this FIRST, read-only probe)

Everything above assumes Unipile reflects **hand-taken** actions. Two of the
three are safe assumptions; one is not:

1. **⚠️ Does `GET /users/invite/sent` return invitations Derek sent through the
   LinkedIn UI — or only invites sent via Unipile's own `POST /users/invite`?**
   If it only sees API-sent invites, Phase 1 cannot detect hand-sends and the
   approach fails (we would need Derek to invite via API — which we are avoiding
   — or keep logging AF by hand). **This is the gating question; probe it before
   building anything.**
2. `GET /chats` / `GET /messages` — the mailbox reflects all messages regardless
   of how sent, so C is low-risk; still confirm the outbound-message shape and
   how to tell "we sent it."
3. Shapes of `invite/sent`, `chats`, `messages` are **spec-only, never observed**
   (capability map §3). Confirm live before designing on any field.

**Probe design** (mirror `probe_reply_shape.py` / `probe_connection_shape.py`):
a read-only script + workflow, `UNIPILE_*` creds only, against Brent's testing
account, no writes, no sends. It answers Q1 by: send one invite by hand from the
account, then read `invite/sent` and confirm it appears. Authorize with Brent
first (it is a hand-action on the real account, then a GET).

> The Unipile **MCP** is disabled in this session's connector settings, but the
> probe does not use it — it uses the pipeline's own `src/unipile.py` with
> `UNIPILE_API_KEY`, exactly like the existing probes.

## Design discipline (mirror `detection.py`)

- **READ + NARROW WRITE only.** Never posts, never sends, never halts posting,
  never touches the frozen legacy columns or any queue posting cell. No latch,
  no breaker. Its only writes are the specific date/status cells above.
- **Fail-soft per row.** One row's bad Unipile call is caught, recorded,
  loop continues; one alert naming the count; top-level schema/Sheets failure
  propagates (same contract as `detection.run`).
- **Idempotent.** Only ever write a blank target cell; a row already dated is
  skipped and never re-checked.
- **Resolve columns by live header name**, never fixed letter (#201/#205);
  re-verify the header immediately before writing.
- **Per-account client** keyed on `Posted_By_Account`, like `detection.run`.
- **Horizon gate.** Reuse `is_expired`: stop polling a row some bounded time
  after the relevant draft/prior-stage date, so the poll's per-run work stays
  bounded and old rows fall off.
- **No model call, no scrape.** `UNIPILE_*` + `GOOGLE_SERVICE_ACCOUNT_JSON` +
  `GITHUB_TOKEN` (alert) only — deliberately no `ANTHROPIC_API_KEY`/`APIFY`,
  same as `detect_replies.yml`.

## Efficiency: batch, don't per-row

- **B** and **C** are **one call per account** (`invite/sent`, `chats`), then a
  local match against every waiting row by `Author_Provider_ID` — not one call
  per row. Two accounts ⇒ ~2 calls each per wake.
- **A** is unavoidably per-post (`resolve_post` + `list_comment_replies`), the
  same cost profile as `detection.run`. Because A gates nothing, run it last and
  only within a tight horizon.

## Code shape

New module `src/send_detection.py` (sibling to `detection.py`), pure helpers +
I/O orchestrators:
- `sent_invite_index(invites) -> {provider_id: date}` (pure) + `run_invite_watch(cfg)`
- `sent_dm_index(chats) -> {provider_id: date}` (pure) + `run_dm_sent_watch(cfg)`
- `our_reply_in_thread(replies, our_account_id) -> date|None` (pure) + `run_reply_sent_watch(cfg)`
- new `UnipileClient` methods as the probe confirms: `list_sent_invites()`,
  `list_chats()` / `list_messages(chat_id)`.

Wiring: add a `send-watch` command to `src/main.py`. Run it in the **existing
`detect_replies.yml` wake** (append a step) so acceptance-watch, reply-capture,
and send-detection all ride one dispatch and one schedule — or a sibling
workflow if we want independent failure isolation (decide at ticket time; the
shared-wake option is cheaper and these are all read-only).

## Columns + gates (all by header name)

| Sub-task | Skip when | Needs | Writes |
|---|---|---|---|
| B invite-sent | Lead_ID blank · Posted_By_Account blank · Author_Provider_ID blank · **AF already set** · past horizon | AF blank, provider_id | AF (date), AE ("Request sent") |
| C dm-sent | …· **AJ already set** · Connection_Accepted_Date blank (no 1st-degree chat expected before accept) | AJ blank, provider_id, AG set | AJ (date), AI ("DM sent") |
| A reply-sent | …· **AC already set** · no queue join (our comment id) · past horizon | AC blank, our comment id | AC (date), AB ("Reply sent") |

## Testing approach: VERTICAL slice, not horizontal (Brent, 2026-09-09)

Do **not** build B broadly, then C, then A across all rows. Build a **thin
walking skeleton of every stage and drive ONE real lead all the way through** —
reply sent → connection sent → accepted → DM sent → reply/meeting — proving the
entire chain (all three detections + the already-built acceptance→DM chain + the
outcome columns) works end-to-end on a single person before scaling to 489.

The vertical test also **absorbs the make-or-break probe**: step 2 below is
exactly the `invite/sent`-sees-hand-sends question, answered in situ.

**The one-lead vertical run:**
1. Pick **one best-ICP lead** (see pacing below) that already has a ready
   `Reply_Draft`.
2. Derek hand-sends the reply → poll's **A** detects → logs `Reply_Sent_Date`.
3. Derek hand-sends the connection request → poll's **B** detects → logs
   `Connection_Request_Sent_Date`. **← this is the make-or-break check: does the
   hand-sent invite show up in `invite/sent`?**
4. Author accepts → the **existing** `run_acceptance_watch` logs
   `Connection_Accepted_Date` (no new code) → `run_dm` drafts `DM_Draft`.
5. Derek hand-sends the DM → poll's **C** detects → logs `DM_Sent_Date`.
6. Author replies / books → Phase-3 `DM_Reply_Date` / `Meeting_Booked_Date`.

Each step is the thinnest code that logs that one transition. When the single
slice is green end-to-end, THEN harden and scale each detection (batch matching,
horizons, fail-soft breadth). Scaling a stage before the slice proves out is the
linear trap we're avoiding.

**Sequencing note:** the skeleton still needs B before C is reachable (no
accepted connection → no DM), so within the vertical slice the stages are built
in funnel order — but the goal each step is "advance THIS lead," not "finish
this detection for everyone."

## Connection-request pacing (Brent, 2026-09-09)

Sends are Derek's hand-actions, so this is a **worklist/queue rule**, not a poll
rule (the poll only reads). Governs which pending connection requests surface:

- **Cap: 5 connection requests per account per ET day.** Under LinkedIn's invite
  ceiling with wide margin, and safe on the testing account. Counts per ET day
  (this pipeline's day boundary — see `work-in-et`), per `Posted_By_Account`.
- **Prioritize best ICP for each account.** Rank the pending connect candidates
  by ICP fit (the plan-usage STRONG/POSSIBLE assessment, same as `/icp-worklist`)
  and surface the **top 5 per account**; the rest wait for the next ET day.
- **One ranked connect queue, two sources.** Both the proactive ICP pass
  (`/icp-worklist`) and the reply-substantive connection drafts (`/draft-inbound`)
  produce connect candidates; they feed the SAME per-account top-5 queue so the
  cap is global per account, not per surface.
- This supersedes `/icp-worklist`'s earlier "~15/account" placeholder cap and
  settles the "connect with almost all" question: **5/day/account, best ICP first.**

## Phasing (after the vertical slice is green)

- **Scale B** — batch `invite/sent` matching across all waiting rows, horizon,
  fail-soft breadth.
- **Scale C + A** — same hardening for dm-sent and reply-sent.
- **Outcome columns** — `DM_Reply_Date` + `Meeting_Booked_Date` (schema add,
  #201 care) + `DM_Reply` detection off `/messages`. What finally measures the
  goal; coordinate with Derek's reformatted-log `Meeting Booked?` / `Current Stage`.

## Cost / cadence / account

- Rides the `detect_replies.yml` cadence (~3×/day cron + dispatcher). No model
  cost. ~2 batch calls/account for B+C per wake, plus A's per-post cost within
  horizon.
- **Account caveat unchanged:** this reads **Brent's testing account**; the
  funnel it logs is mechanics, not Derek's real leads (capability map §6).

## Open questions for ticket time

1. Probe Q1 result — does `invite/sent` see hand-sent invites? (gates all)
2. Shared `detect_replies.yml` wake vs sibling workflow.
3. `Connection_Status` / `Reply_Status` / `DM_Status` vocabulary — free text or a
   small fixed set? (they are human-facing; nothing branches on them.)
4. Horizon lengths per sub-task (reuse HORIZON_DAYS=14 / ACCEPT_HORIZON_DAYS=28,
   or new values).
5. Phase-3 column names/positions — coordinate with Derek's own reformatted log
   (`Meeting Booked?` + `Current Stage` already exist there per memory).

## Tickets (outline) — vertical slice first

- **T1 — the vertical slice (one lead, all stages, thin).** Pick one best-ICP
  lead with a ready `Reply_Draft`. Build the thinnest `list_sent_invites()` +
  `list_chats()` + our-reply-in-thread + their `*_index`/`run_*` just enough to
  log THIS lead's Reply_Sent → Connection_Request_Sent → (existing accept→DM) →
  DM_Sent. Wire a `send-watch` command into `main.py`. **Answers the make-or-break
  invite/sent question in step 3.** Authorize the hand-sent test invite with
  Brent. Success = the one lead advances the full chain, dates logged, DM drafted.
- **T2 — connect queue + pacing.** The per-account top-5-by-ICP ranked connect
  queue (5/ET-day/account), fed by both `/icp-worklist` and `/draft-inbound`;
  update `/icp-worklist`'s cap from ~15 to 5. Read-only surface for Derek.
- **T3 — scale B** to all rows (batch match, horizon, fail-soft breadth) + ride
  `detect_replies.yml`.
- **T4 — scale C + A** to all rows.
- **T5 — outcome columns** `DM_Reply_Date` + `Meeting_Booked_Date` (#201 care) +
  `DM_Reply` detection off `/messages` (separate effort; measures the goal).
