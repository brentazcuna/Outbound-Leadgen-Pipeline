# Inbound auto-send funnel — spec (2026-09-09)

**Status:** SPEC, not built. Effort, gated. Author: plan session with Brent.
**(Filename is legacy — this started as a "send-detection poll" spec; the design
pivoted to full auto-send, below, which supersedes the poll entirely.)**

## Decision (Brent, 2026-09-09)

Automate the inbound funnel **send/log/advance**. The pipeline auto-sends the
reply, the connection request (+ follow), and the DM; it **logs at send time**
(no detection needed). Runs on **Brent's testing account** (`unipile_account_id`
unchanged).

**Autonomy is qualified — the drafting stays a human-run plan session.**
Drafting (`/draft-inbound`, and the reconciled `/icp-worklist`) is plan-usage
and **cannot run in a cloud cron** (no MCP there; billed was rejected for
quality). So the real loop is: **Brent runs the draft pass on a cadence → the
pipeline auto-sends what's drafted.** The human is out of the *per-message
send/log* loop, not the drafting loop, and **monitors after-the-fact** (the
digest) + handles meetings. Do not describe this as fully hands-off.

**Why the poll is gone:** the send-detection poll existed to detect Derek's
*hand* sends. With every send automated, there is nothing to detect on the
outbound side — we are the sender, so we log directly. The "does `invite/sent`
see hand-invites?" make-or-break is moot.

## The funnel, automated

| Stage | Fires when | Action (Unipile) | Cap / pacing | Logs |
|---|---|---|---|---|
| **Auto-reply** | reply captured + V2 `Reply_Draft` ready + passes gate | `post_comment` under the author's reply (parent comment_id) | spaced across ET window | `Reply_Sent_Date`, `Reply_Status` |
| **Auto-connect + follow** | substantive reply + `Connection_Draft` ready + in top-5 ICP + passes gate | `POST /users/invite` (+ follow, paired) | **hard 5/account/ET-day**, spaced | `Connection_Request_Sent_Date`, `Connection_Status` |
| **Accept** (existing) | `run_acceptance_watch` sees `is_relationship` | `GET /users/{id}` | — (built) | `Connection_Accepted_Date` |
| **Auto-DM** | accepted + `DM_Draft` ready + passes gate | `POST /chats` (new 1st-degree chat) | spaced; naturally throttled by accept rate | `DM_Sent_Date`, `DM_Status` |

Acceptance → DM chain already exists (`run_acceptance_watch` → `run_dm`); it was
inert only for lack of `Connection_Request_Sent_Date`, which auto-connect now
writes. Feeding AF lights the rest up.

## Verification gate (before ANY auto-send)

V2/DM drafts bypass the pipeline's normal parity + dash checks (V2 doc says so),
and there is no human backstop, so each send passes a gate first:

- **Mechanical HARD gate (non-negotiable, blocks the send):** no em/en dash
  (`core.BANNED_DASH_RE`), no markdown, connection note ≤ 300 chars, no
  link/pitch in the note, reply/DM well-formed. A draft failing this is **not
  sent** — flagged for human, never auto-repaired-and-sent blind.
- **Per-artifact governor (each stage checks against ITS own rules — not one
  shared ruleset):**
  - Reply → **V2 rules** (forward: names a problem, one one-pager, discovery Q).
  - Connection note → **KB 14.5 bridge** — **under the account's invite-note cap
    (free tier <200, Premium <300; LinkedIn-enforced, T1-verified 2026-09-09 —
    275 chars got a live 400 too_many_characters on the free account)**, NO pitch,
    NO link, HuddleUp never named, references the exchange. **NOT V2** (a
    connection request must not pitch or link). Applying V2 here is a defect.
    ⚠️ The existing 68 connection drafts were written to ≤300 on Brent's FREE
    account → they need a re-trim pass to <200 before auto-connect can send them.
  - DM → `inbound_dm_system.md` (soft: no pitch, no HuddleUp mention, no meeting
    ask; at most one conditional layer).
- **Qualitative adherence:** default = trust the plan-usage draft's own
  Final-Quality-Check (it drafted per the governor above and self-checked). An
  **independent verifier pass** (fresh-context governor-compliance check, plan
  usage) is a later add if drafts ever drift — deferred, not day-one (Brent,
  2026-09-09; he can pull it forward).

## ICP ranking must be machine-readable

For auto-connect to pick the "best 5," ranking cannot stay a per-run human
judgment. **`/draft-inbound` writes an ICP score/rank** (new column, #201 care)
when it drafts; the auto-connector sorts by it and takes the top 5 per account
per ET day. **Judgment stays plan-usage; execution is mechanical.**

## Guardrails (this is now autonomous outbound — these are load-bearing)

- **Config kill-switch `inbound_autosend_enabled` (default FALSE).** Instant
  pause of ALL auto-send, same discipline as `generation_enabled`. Consider
  per-stage flags (`autosend_reply` / `autosend_connect` / `autosend_dm`) so
  stages can be enabled one at a time during the pilot.
- **Hard 5/account/ET-day invite cap**, counted from
  `Connection_Request_Sent_Date`, refuses the 6th. Best-ICP first.
- **Spacing, not bursts** — space sends across the ET window (5 invites in one
  minute reads as a bot; spread over hours does not). Reuse the poster's pacing
  discipline.
- **Testing account only.** Moving `unipile_account_id` to Derek re-opens every
  safety question (CLAUDE.md) — do not.
- **Breaker.** Extend the B2 failure-streak logic: if invites/DMs start failing
  (rate-limit, restriction), HALT auto-send rather than hammer a flagged account.
- **Monitoring is now the safety net** (human is out of the loop): a **daily
  digest of everything auto-sent** + alerts on gate-fails and breaker trips.
  Without it, a bad auto-send is discovered late, from the account itself.

## Still detection — but INBOUND (measures the goal)

- `run_acceptance_watch` → `Connection_Accepted_Date` (built).
- **`DM_Reply_Date`** — did the author reply to our DM? (`message_received` /
  poll `/messages`). New.
- **`Meeting_Booked_Date`** — the actual goal. Human/outcome; coordinate with
  Derek's reformatted-log `Meeting Booked?` / `Current Stage`. New column.

## Send capability to build

- Reply: extend `post_comment` with a parent comment_id (mostly there).
- Invite (+follow): `POST /users/invite`, follow endpoint — **NEW**, shapes
  unverified. Probe before wiring (read the OpenAPI once the Unipile MCP tools
  are re-enabled, or via `src/unipile.py`).
- DM: `POST /chats` — **NEW**, shape unverified. Probe.

## Vertical pilot — open the tap one notch at a time (Brent: stay safe)

1. **Single invite (Justin, cap=1).** Auto/test-send ONE invite via
   `POST /users/invite` to confirm it works + the accept → DM chain runs. NOT
   5/day yet. This is the make-or-break for `POST /users/invite`.
2. **Auto-reply on**, fresh replies only, spaced, kill-switch armed. Watch a few.
3. **Auto-connect to 5/day**, ICP-ranked, spaced. Watch.
4. **Auto-DM on accept**, spaced. Watch.

Each notch behind the kill-switch, monitored, testing account. Prove the slice
before opening the next.

## Make-or-break

Does **`POST /users/invite` (and the follow endpoint)** work on the account?
Everything rests on it. Confirm first (Unipile MCP tools are disabled this
session; use a probe workflow via `src/unipile.py`, or re-enable the tools).

## Design refinements (critique pass, 2026-09-09)

Folded in from a gap review — all cheap, none gold-plating:

- **Person-level dedup (HARD, highest-value).** Reply is per-thread (fine to
  reply on each). **Connect and DM are per-PERSON** — one author has many rows
  (e.g. Malia ×7). Auto-connect/DM MUST dedup by `Author_Provider_ID` before
  sending, or it fires N invites at one person (LinkedIn allows one pending
  invite; the rest fail, burn cap, look botty). The manual process leaned on
  human "one per person"; automation has to enforce it.
- **Stage delay (don't collapse the meeting-chain).** KB 14.5 is comment →
  engage → connection → DM. Auto-reply and auto-connect must NOT fire on the
  same wake. Connect fires a **deliberate delay after the reply** (hours/a day);
  DM fires a **small delay after acceptance**, not the instant they accept
  (instant reads as a bot).
- **Backlog freshness cutoff.** ~100 drafted replies + 68 connection notes exist
  now; some replies are 4-5 weeks stale. Auto-reply has no cap (only spacing), so
  flipping it on would burst the whole backlog including cold ones. Auto-reply
  gates on a **freshness horizon** (only replies newer than X days); the existing
  **backlog gets a ONE-TIME human release/abandon decision**, it does not
  auto-fire.
- **Failed-gate destination.** A draft that fails the verification gate is not
  sent — but there is no human pre-reviewing, so it must land somewhere:
  write `*_Status = "gate-failed: <reason>"` and surface it in the daily digest.
  Never auto-repair-and-send blind.
- **REUSE existing pipeline infra — do not rebuild.** Spacing → the poster's
  `posting_window`/pacing. The 5/day cap → `ledger`'s cap-count discipline
  (union of status+evidence — do NOT reintroduce a new counter). Breaker →
  extend **B2 failure-streak**. Kill-switch → a Config flag like
  `generation_enabled`. Alerting → `run_log.alert` (GitHub issue). Building fresh
  pacing/cap/breaker code is the over-engineering to avoid.
- **Cap mechanics.** 5/account/ET-day counts actual sends (rows with an
  `Connection_Request_Sent_Date` bearing today's ET date), resets at ET midnight,
  best-ICP first. One ranked queue, now fed by BOTH auto-sources (reactive
  `/draft-inbound` repliers + proactive `/icp-worklist` non-repliers).
- **Follow tracking.** No follow column exists; do NOT add one just for this —
  accept re-follows (LinkedIn no-ops them). Follow rides paired with the connect.

## Open items

- Verification depth (default self-check; independent verifier later).
- DM cap/spacing values (invites are 5/day; DM likely just spaced).
- ICP-rank column + `DM_Reply_Date` + `Meeting_Booked_Date` schema adds (#201).
- Per-stage vs single kill-switch.
- Breaker scope for auto-send failures.

## Tickets (vertical, one notch at a time)

- **T1 — single Justin invite (make-or-break, cap=1). ✅ PASSED 2026-09-09.**
  Ran via `send-invite-probe.yml` on master. `POST /api/v1/users/invite` returned
  `{object: UserInvitationSent, invitation_id: 7503192671059017729}`; AF454 +
  AE454 logged, arming the acceptance watch for Justin. Findings: (a) endpoint +
  request shape `{provider_id, account_id, message}` are CORRECT; (b) free-account
  note cap is <200 (a 275-char note 400'd, a 186-char one sent); (c) one person
  spans multiple rows (Justin L-0453 + L-0514) → resolve by Lead_ID, dedup is a
  T3 job (PR #419). Remaining live confirm: Justin's acceptance → next `detect`
  wake writes AG454. Original build notes: Proves `POST /users/invite` works on the testing account and the
  accept chain fires, on ONE lead. Deliberately NOT the general connector.
  Built: `UnipileClient.send_invite` (`src/unipile.py`), `probe_send_invite.py`,
  `send-invite-probe.yml` (manual dispatch), + `send_invite` unit tests
  (mutation-verified). To run: dispatch `send-invite-probe.yml` (defaults target
  Justin). Reminder: the invite endpoint/body is spec-only — a live 4xx means the
  spec shape is wrong; the probe log raises the raw Unipile text to show what.
  - *Finding that shrinks it:* the acceptance watch is ALREADY scheduled —
    `main.detect()` calls `detection.run_acceptance_watch()` and
    `detect_replies.yml` runs it ~3x/day. So writing `Connection_Request_Sent_Date`
    is all it takes to start the accept-watch on Justin; no new accept wiring.
  - *Deliverables:* (a) `UnipileClient.send_invite(provider_id, message=None)` in
    `src/unipile.py` — `POST /api/v1/users/invite`, JSON `{account_id,
    provider_id, message}`, same status/body-shape error handling as
    `post_comment`. (b) a one-shot probe (`probe_send_invite.py` +
    manual-dispatch `send-invite-probe.yml`, mirroring the existing shape probes;
    UNIPILE + GOOGLE creds) that sends EXACTLY ONE invite to Justin with his
    existing note, then writes `Connection_Request_Sent_Date` (AF454) +
    `Connection_Status` (AE454). Hardcoded + idempotent: refuses if AF454 already
    set; sends to no one but Justin.
  - *Justin params (confirmed):* L-0453 / row 454 · account
    `rQIliTedRbOpg93c7373TA` (testing) · provider
    `ACoAAA3VeJoBwP0EdUFOtt0D0lEvQ4-ABGv_bXw` · note = the KB 14.5 draft already
    in AD454.
  - *Verify, in order:* (1) `send_invite` returns 200/201; (2) `get_user(Justin)`
    now shows `invitation: {type: SENT}` (reuse existing `get_user`); (3) does the
    note attach? (LinkedIn restricts free-tier notes — sub-check, not a blocker);
    (4) on acceptance, the next `detect` wake writes `Connection_Accepted_Date`
    (AG454) — chain proven.
  - *NOT in T1:* general connector / 5-day cap / ranking / dedup (T3), follow
    (T3 or best-effort), auto-reply (T2), auto-DM (T4), DM drafting (plan
    session). No new drafting — Justin's note exists.
  - *Outcomes:* ✅ invite + `invitation: SENT` → design viable, proceed. ❌ fails
    (endpoint missing / 4xx / restriction) → fall back to hand-send + detection
    poll. Learn it on one invite, not after building the connector.
  - *Gate:* T1 SENDS a real connection request ("explicit permission" category).
    Brent green-lit the Justin invite (hand-send framing); this is the SAME action
    via API — reconfirm the green-light covers the API path before running.
- **T2** Auto-reply: `post_comment` reply + mechanical gate + spacing +
  `autosend_reply` flag + `Reply_Sent_Date` logging. Fresh replies only.
- **T3** Auto-connect (+follow). SCOPED 2026-09-09. Sends the top-5-by-ICP
  invites/account/ET-day from send-ready candidates. Unblocked by T1.
  - *Architectural constraint (drives the shape):* the connector is a WORKFLOW
    (mechanical `send_invite`), so it CANNOT rewrite an over-cap note — no model
    there. Trimming and ICP-ranking are PLAN-session jobs (the drafting commands).
    So T3 splits:
    - **Plan-prep** (`/draft-inbound` + `/icp-worklist`, already plan-usage):
      write an ICP rank + ensure the note is `< account cap` (the just-in-time
      trim Brent folded in — trims the backlog incrementally, only notes about to
      matter; going-forward drafts are already capped).
    - **Workflow** (`auto-connect.yml` → `src/auto_connect.py`): read send-ready
      candidates, dedup, cap, space, `send_invite` (+follow), log AF+AE.
  - *Send-ready candidate* (all gates by header): **`Connection_Status ==
    "ready"`** (the plan-set verification flag — see below) AND `Connection_Draft`
    present AND `len < account cap` (Brent <200 / Derek <300);
    `Connection_Request_Sent_Date` blank; ICP rank present; **provider not already
    invited** (dedup).
  - *The "ready" flag solves the OLD-DRAFT problem (Brent, 2026-09-09).* The V2
    connection pass only overwrote B/C rows; **non-B/C rows still hold OLD
    billed-generator `Connection_Draft` notes**, and content can't reliably tell
    an old bridge from a V2 bridge (both are link-free — a link/pitch/"huddle"
    scan on 2026-09-09 found ZERO hits, so detection-by-content is out). So the
    workflow NEVER trusts a bare non-blank `Connection_Draft`. It sends ONLY notes
    a plan pass has freshly VERIFIED (current KB-14.5, references the exchange,
    <cap, ranked) and stamped `Connection_Status="ready"`. Old drafts are never
    stamped ready → can never be auto-sent. This makes old-vs-new moot without
    needing to detect it. The plan pass verifies/trims/ranks only the top batch
    it is about to make ready (incremental, not all 78).
  - *Dedup (HARD):* group by `Author_Provider_ID`; if ANY row for that provider
    has `Connection_Request_Sent_Date` set, skip ALL its rows. One invite/person
    (Justin ×2 is the live case).
  - *Cap:* ≤5 sends/account/ET-day, counted from today's `Connection_Request_Sent_Date`
    stamps (reuse ledger's count discipline), best-ICP-rank first.
  - *Over-cap note handling (the folded-in trim):* the workflow does NOT rewrite;
    it SKIPS an over-cap note and marks `Connection_Status="needs-trim <cap>"`.
    The next plan-prep pass trims those to `<cap`, making them send-ready. So the
    trim is enforced by the gate here and executed by the plan session.
  - *Spacing:* reuse the poster's `posting_window`/pacing so the ≤5 are spread,
    not bursted.
  - *Follow:* endpoint UNVERIFIED — its own make-or-break probe first (mirror T1);
    pair it if it works, else connect-only and defer follow.
  - *Guards:* `autosend_connect` Config flag (default FALSE); testing account;
    extend B2 failure-streak to halt on invite failures.
  - *ICP-rank source — DECISION NEEDED:* new `ICP_Rank` column (#201 care on the
    hand-managed tab) vs reuse an existing free cell vs a simple proxy (verdict +
    recency). Pick before build.
  - *Vertical first slice:* run the connector at **cap=1** first (like T1) to
    prove the orchestration — dedup, cap-count, spacing, logging — on real data,
    THEN open to 5.
- **T4** Auto-DM: `POST /chats` + gate + spacing + `autosend_dm` flag.
- **T5** Inbound outcome detection: `DM_Reply_Date` + `Meeting_Booked_Date`
  columns + DM-reply detection. Measures the goal.
- **T6** Monitoring: daily auto-send digest + gate/breaker alerts.
