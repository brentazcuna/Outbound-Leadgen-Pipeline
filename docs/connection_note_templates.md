# Connection-note templates (static, Derek-approved 2026-09-10; greeting punctuation per Brent 2026-09-12)

Static connection notes for the auto-connect lane. **Fully static:** the only
fill is `{first_name}`. The wording is **Derek's own** (supplied 2026-09-10).
Note 3 is his text trimmed only to fit Brent's free-account cap (see Caps). We
are never cold at the connect step -- we were already exchanging comments -- so
the notes lead with that.

**No sign-off.** Derek's `— Brent` / `— Derek` at the end of each message was
just his label to tell Brent which version was which (2026-09-10); it is NOT
part of the note and is not included. With the sign-off gone, the prospect note
is the SAME text whether Brent or Derek sends it (the sign-off was the only
difference), so there is one prospect note (1/2) plus the Brent->Derek's-network
note (3).

## Which note to use — static template for ALL (Derek 2026-09-11)

**Use the matching static template below for every connection request** — whether
or not the person replied to our comment. Fill `{first_name}` only and route by
`Posted_By` (see Routing).

Derek decided (2026-09-11, via Brent) that he wants his static wording used across
the board, so the earlier **two-tier rule is RETIRED**: do NOT personalize the
connection note from the exchange or from their post, even on a strong reply. The
KB-14.5 personalized bridge is no longer a connection-note path.

(The *reply* is still personalized per V2/V2.1 — this rule governs only the
connection-request message.)

## When to draft — qualification is ACCOUNT-CONDITIONAL (Derek 2026-09-16)

The above decides *which* template. This decides *whether* a connection note is
drafted at all in the **repliers lane** (a row where the author replied to our
comment, `Author_Reply_ID` non-blank). It is keyed on `Posted_By`:

- **`Posted_By` = Brent Azcuna OR Adam Spencer → draft on ANY reply.** Whenever
  the author replied to our comment, draft the connection note. No substance
  test — the fact of a reply is sufficient basis.
- **`Posted_By` = Derek Luebbe → draft ONLY on a SUBSTANTIVE reply** (a real
  engagement with the idea, not a one-line pleasantry, an emoji, or a bare
  "thanks"; judge by content, not length). **Defaults closed:** blank when the
  reply is not substantive or the call is unclear.

Scope: this governs the **repliers lane only**. The proactive non-replier lane
(`/icp-worklist`) is unchanged (it qualifies on ICP fit). Routing, wording,
dedup-per-person, caps, and the comma greeting are all unchanged. The send-time
stamp gate (`/connect-prep`) applies the SAME account-conditional basis, so a
Brent/Adam row with any reply is stampable and a Derek row still needs a
substantive reply (or an ICP basis).

*Why:* "substantive reply" is a proxy for "the author is genuinely engaged and
worth a connection." Derek (owner) is lowering that bar to "any reply" for the
outreach accounts (Brent = testing, Adam = real free-tier) to widen the funnel
there, while holding his own real identity to the higher engagement bar.
⚠️ Volume note: Adam is a real account, so drafting on every reply raises his
invite volume; the per-account `Connect_Daily_Cap` (Adam = 5) and the sender's
2–4h spacing still bound actual sends.

## Caps (LinkedIn-enforced, T1-verified)

- Brent = **free** account -> note must be **<200 chars**.
- Derek = **Premium** -> **<300 chars**.
- The prospect note (1/2) is ~158 as written. Note 3 as Derek first wrote it was
  **214** -> over the 200 cap -> a live 422 (the T1 failure mode), so it is
  trimmed to ~185 with headroom for long first names. Beyond that `/connect-prep`
  trims under cap, never mid-sentence. (Counts are ~1 char lower than the
  original em-dash wording; see the change log.)

## No em dash in the greeting (Brent 2026-09-12)

The greeting is `Hi {first_name}, ...` — a plain comma, **no em dash**. This
reverses the earlier deliberate exception (Derek's 2026-09-10 wording kept one
greeting em dash); **Brent has authority on this and called it on 2026-09-12**.
This realigns the notes with our standard `no-ai-tells` habit
(`core.BANNED_DASH_RE`) — AI overuses em dashes, so they read as a tell.

`/connect-prep` and the drafters (`/draft-inbound`, `/icp-worklist`,
`/process-replies`) must **NOT** re-introduce the em dash; a comma follows the
first name. (The auto-connect send path applies no dash guard, so whatever the
template says here is what goes out — the punctuation lives here, not in code.)

## Mechanical (all three)

No markdown (LinkedIn renders literally), no pitch, no link, **HuddleUp never
named**. No em dash — the greeting takes a comma (above). Wording is Derek's
(greeting punctuation per Brent 2026-09-12); do not otherwise "improve" it.

## The templates ({first_name} is the only fill)

### 1 / 2. Prospect note -- Brent OR Derek sending  (free <200 / Premium <300)  [verbatim, same text either sender]

> Hi {first_name}, we were exchanging comments, and I thought I'd reach out here and connect since it seems like we're trying to solve some of the same problems.

### 3. Brent -> a connection of Derek's  (free, <200)  [trimmed to fit cap]

> Hi {first_name}, I saw your exchange with Derek Luebbe in the comments and thought I'd connect. I work with Derek, and it seems like we're all thinking about some of the same challenges.

_Derek's original note 3 (214 chars with the em-dash greeting, over cap) for
reference:_ "Hi {first_name} — I saw the exchange you were having with Derek
Luebbe in the comments and thought I'd reach out and connect. I work with Derek.
It seems like we're all thinking about some of the same challenges."

## Routing (which template for a row)

- `Posted_By` is Brent AND the row carries a reliable **Derek's-network** signal
  (a warm-via-Derek row) -> template **3**.
- Otherwise (Brent or Derek sending to their own prospect) -> the **prospect
  note (1/2)** -- same text either way.

**Fallback:** network distance in the sheet is relative to the SENDING account,
not Derek's, so "in Derek's network" is not knowable from distance alone. Absent
an explicit Derek's-network signal on the row, **default to the prospect note
(1/2)** -- never guess membership to reach for template 3.

## Wiring note

`{first_name}` is the only fill key -- align it to whatever `/connect-prep` /
`/draft-inbound` actually substitute (the fill key, not the display) at wiring
time.

## Change log

### Patch 1 — greeting em dash -> comma (2026-09-12)

**Gap identified:** The approved greeting was `Hi {first_name} — ...` (em dash),
a deliberate exception to our `no-ai-tells` no-dash habit, kept because Derek
wrote it that way (2026-09-10). Brent flagged the em dash reads as an AI tell and
wants it gone. Triggering case: the 105 connection drafts redrafted into the
Engagement Log on 2026-09-12 shipped with the em-dash greeting; Brent asked to
drop it on sight.
**Resolution:** Canonical greeting is now `Hi {first_name}, ...` — plain comma,
no em dash — for all templates (prospect note 1/2 and note 3). The "em dashes
allowed" exception is removed; `/connect-prep` and the drafters must not
re-introduce it. Brent has authority on this, overriding the 2026-09-10 Derek
em-dash decision.
**Verified blast radius:** Class 1 (codifies going-forward practice). No scores,
tiers, or verifier verdicts change; does not affect what posts. The 105 live
drafts were already switched to the comma form in the same session. Char counts
drop ~1 (prospect note 159 -> ~158).
**Location:** header line; Caps (char counts); the greeting-punctuation section
(was "Em dashes are ALLOWED here"); Mechanical; templates 1/2 and 3; note-3
reference line.
**Cross-surface sync:** `/connect-prep`, `/icp-worklist`, `/draft-inbound`,
`/process-replies` command files updated to match (they instructed KEEPing the
em dash). Template text is not vendored into code — the send path reads drafts
from the sheet, so no code change. Not a comment/scoring/verifier surface: no
`check_surfaces()` run, no rescore, no verifier recalibration applicable.
**Deployed:** live-verified 2026-09-12 — the 105 Engagement Log drafts read
`Hi {name}, ...` (spot-checked); doc + four command files updated.

### Patch 2 — connection-note qualification is account-conditional (2026-09-16)

**Gap identified:** Derek (owner) directed a policy change, not a defect fix.
Before this, the repliers lane drafted a connection note **only when the reply
was substantive**, for every account (`/process-replies` step 3.2,
`/draft-inbound` step 3, `/connect-prep` step). Derek wants the outreach
accounts to connect more aggressively: on Brent's and Adam's comments, ANY
author reply should trigger a connection request; only his own account should
keep the substantive-reply bar.
**Resolution:** Qualification in the **repliers lane** is now keyed on
`Posted_By`. **Brent Azcuna / Adam Spencer** → draft the connection note
whenever the author replied (`Author_Reply_ID` non-blank), no substance test.
**Derek Luebbe** → unchanged: draft only on a SUBSTANTIVE reply, defaults
closed. The `/connect-prep` ready-stamp gate applies the same split. Template
wording, routing, dedup-per-person, caps, and greeting are unchanged. The
`/icp-worklist` non-replier/ICP lane is untouched, and the disabled billed
generator (`prompts/inbound_reply_system.md`) still returns an empty
`connection_draft` (Patch of 2026-09-16), so this rule lives only in the
plan-usage lanes.
**Rejected alternatives:** (a) lower the bar to "any reply" for ALL accounts —
rejected, Derek explicitly wants his own real identity held to the higher bar;
(b) enforce the split in code (`auto_connect`) — rejected, the qualification
judgment is made by the drafters/`connect-prep` at draft/stamp time and
`auto_connect` correctly gates only on `Connection_Status="ready"`, so no code
change is warranted (one rule, one place: the stamp).
**Verified blast radius:** Class 1 (codifies an owner-set practice going
forward). No rescore, no verifier calibration — does not touch scoring, the
comment rubric, or what posts. It DOES increase connection-note drafting/
sending volume for Brent and Adam going forward; Adam is a real account, so
watch invite volume (bounded by `Connect_Daily_Cap` Adam=5 + 2–4h spacing).
Takes effect on the next `/process-replies` / `/draft-inbound` + `/connect-prep`
run (the billed auto-drafter is disabled).
**Location:** new "When to draft — qualification is ACCOUNT-CONDITIONAL"
section above; `/process-replies` step 3.2 + Step 4 stamp note; `/draft-inbound`
step 1 (connection governor) + step 3 (connection-draft gate); `/connect-prep`
non-negotiables (basis skip) + step 2 (stamp basis).
**Cross-surface sync:** not a comment/scoring/verifier surface — no
`check_surfaces()` dependency, no `src/mechanical_checks.py` or code change, no
version bump. Rule lives in this doc (canonical) + the three plan-usage command
files that reference it; all updated this patch.
**Deployed:** documentation + command files updated 2026-09-16; committed. No
live send performed in this session. Effective on the next manual drafter +
connect-prep run.
