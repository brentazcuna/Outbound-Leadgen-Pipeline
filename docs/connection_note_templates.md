# Contextual connection-note rules (Derek-approved 2026-09-22)

Connection notes are short, factual continuations of a real post, comment, or
reply. Personalize each note with **one brief topic drawn from the row's actual
context**. Do not summarize the entire exchange, invent common ground, or turn
the note into a pitch.

## Approved message shapes

### Replier lane

Use one of these shapes when the author replied to our comment:

> Hi {first_name}, I enjoyed our exchange about {brief_topic}. I'd like to connect.

> Hi {first_name}, I appreciated our exchange about {brief_topic}. I'd like to connect and learn more about your work.

When the reply describes how a practice developed, this concise variation is
also allowed:

> Hi {first_name}, I enjoyed hearing how {brief_detail}. I'd like to connect and learn more about your work.

### Proactive non-replier ICP lane

Use the source post as the grounding context:

> Hi {first_name}, I appreciated your post about {brief_topic}. I'd like to connect and learn more about your work.

The shorter ending, `I'd like to connect.`, is also allowed.

### Warm via Derek

Use only when the row carries a reliable Derek-network signal:

> Hi {first_name}, I appreciated your exchange with Derek about {brief_topic}. I work with Derek and would like to connect.

## Context rules

- `{brief_topic}` should normally be **3-8 words** and name one factual idea
  present in the source context.
- Replier lane: ground it in the author's reply and the exchange it continues.
- Non-replier lane: ground it in the author's source post.
- Warm-via-Derek lane: ground it in the documented exchange with Derek.
- Use `enjoyed` or `appreciated` naturally. Do not cycle synonyms to manufacture
  variety.
- Do not claim that we share challenges, goals, or problems unless the source
  context explicitly supports that claim.
- **Defaults closed:** if the topic cannot be grounded reliably, leave
  `Connection_Draft` blank for human review rather than guessing.

The reply itself remains personalized per V2/V2.1. These rules govern only the
connection-request message.

## When to draft — qualification is ACCOUNT-CONDITIONAL (Derek 2026-09-16)

The above decides *how* to draft. This decides *whether* a connection note is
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
(`/icp-worklist`) still qualifies on ICP fit. Routing, dedup-per-person, caps,
and the comma greeting are unchanged. The send-time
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

## Which accounts actually SEND the note — tier-conditional (Derek 2026-09-25)

**Only premium accounts send the note.** The auto-connector
(`src/auto_connect.invite_message`) sends the plan-verified `Connection_Draft`
on a **premium** account (Derek) and sends **no note at all** on a **free**
account (Brent, Adam), even when a draft exists, then visits the author's
profile (`get_user notify=True`). Tier is `auto_connect.is_premium_account`;
an unknown account counts as free, so it sends a bare invite, never an
unreviewed note.

**Drafters still draft for every account.** The draft stays the record of the
grounded topic and of the qualification decision, and the plan path depends on
it: `/connect-prep` selects rows with a non-blank `Connection_Draft`, and
`/icp-worklist` uses a blank draft as its "not yet handled" marker. Stopping
drafts on free rows would strand them un-stamped. So: draft and stamp exactly
as below on every account; know that on free accounts the text is not sent.
(Dropping free-tier drafting would need `/connect-prep` and `/icp-worklist` to
select on qualification instead of on the draft; not done.)

## Automated non-replier lane — code drafts AND stamps (Derek 2026-09-30)

`src/icp_autoconnect.py` runs at the end of every `main.daily` cycle and is the
ONE place a connection note is stamped `ready` without a plan pass. It covers a
deliberately narrow population:

- `Posted_By_Account` is Derek's or Adam's account id. **Brent's account is
  excluded** (by id, in `ELIGIBLE_ACCOUNT_IDS`).
- Our comment is `auto_connect_nonreplier_days`+ ET days old (Config, default 4,
  `0` = off), the author has NOT replied, and the row has no connection draft,
  status, or send date.
- The person has no connection draft, status, send date, or captured reply on
  ANY row, and is not on the Do_Not_Comment denylist. One row per person.
- **Rank 1 or 2 ICP fit, decided in code (no model):** the scoring stage's top
  F1 tier for the rubric that scored the post (V2: 45 or 30; v7: 20; a blank
  version is a pre-column v7 row) with `ICP_Unverified = No`, AND a headline
  keyword match. Rank 1: superintendent, head of school, headmaster/mistress,
  (executive) headteacher. Rank 2: an assistant/deputy/area/community version
  of those, principal, chief academic officer, directors of curriculum /
  instruction / teaching and learning / literacy / academics / professional
  learning / school improvement, or an executive director with a district
  marker. Any vendor or consulting term in the headline, or a
  former/retired/aspiring qualifier attached to the title, excludes it. This is
  a PROXY for "senior leader employed by a school or district" and knowingly
  misses leaders whose headline doesn't name the role.

The note is the **proactive non-replier shape above, assembled by code**; a
model call supplies only `{brief_topic}` (3–8 words) and code rejects the row
unless the topic passes the mechanical rules here (no dash, question, link,
HuddleUp, markdown) and shares at least one content word with the post (a
grounding proxy, not a proof). A row that fails any check is skipped, never
rewritten. The account-conditional reply rules above do not apply: this lane
only ever sees non-repliers. On Adam's (free) account the invite still goes out
without the note.

The plan passes (`/icp-worklist`, `/connect-prep`) must not re-draft or re-stamp
rows this lane stamped; their `Strategy_Note` carries an "Auto ICP lane" tag.

## Caps (LinkedIn-enforced, T1-verified)

- Brent = **free** account -> note must be **<200 chars**.
- Derek = **Premium** -> **<300 chars**.
- Prefer **<200 chars for every account** so the same draft remains safe if
  routing changes. Derek's Premium account permits <300, but that is headroom,
  not a target.
- If a grounded draft exceeds its account cap, shorten the topic or use the
  shorter approved ending. Never truncate mid-sentence.

## No em dash in the greeting (Brent 2026-09-12)

The greeting is `Hi {first_name}, ...` — a plain comma, **no em dash**. This
reverses the earlier deliberate exception (Derek's 2026-09-10 wording kept one
greeting em dash); **Brent has authority on this and called it on 2026-09-12**.
This realigns the notes with our standard `no-ai-tells` habit
(`core.BANNED_DASH_RE`) — AI overuses em dashes, so they read as a tell.

`/connect-prep` and the drafters (`/draft-inbound`, `/icp-worklist`,
`/process-replies`) must **NOT** introduce an em or en dash; a comma follows the
first name. (The auto-connect send path applies no dash guard, so whatever the
draft says here is what goes out.)

## Mechanical (all shapes)

No markdown (LinkedIn renders literally), no pitch, no link, **HuddleUp never
named**. No question, sign-off, or meeting ask. No em/en dash. The greeting is
`Hi {first_name}, ...`. Keep the note to two short sentences when practical.

## Routing (which shape for a row)

- `Posted_By` is Brent AND the row carries a reliable **Derek's-network** signal
  (a warm-via-Derek row) -> use **Warm via Derek**.
- An author replied to our comment -> use **Replier lane**.
- An ICP-qualified author has not replied -> use **Proactive non-replier ICP
  lane**.

**Fallback:** network distance in the sheet is relative to the SENDING account,
not Derek's, so "in Derek's network" is not knowable from distance alone. Never
guess membership to use the warm-via-Derek shape.

## Wiring note

`{first_name}`, `{brief_topic}`, and `{brief_detail}` describe drafting inputs;
they are not literal tokens to send. The plan-usage drafter writes the completed
note to `Connection_Draft`, and `/connect-prep` verifies it before stamping it
ready.

## Change log

### Patch 5 — automated rank-1/2 non-replier lane stamps without a plan pass (2026-09-30)

**Gap identified:** Owner-directed change. Derek asked that ICP rank-1/2
authors we commented on from his or Adam's account, who have not replied after
4 days, get a connection note drafted and stamped ready automatically each
daily cycle. Triggering case: the 2026-09-29/30 manual passes left rank-1
superintendents unreached for weeks (e.g. Engagement Log rows 540 Tony
Watlington, 413 Brian Graham, 539 Krish Mohip, commented 2026-09-04..10)
because only a manual `/icp-worklist` run could reach them.
**Resolution:** New section "Automated non-replier lane" above; code in
`src/icp_autoconnect.py`, wired as the last, fail-soft step of `main.daily`;
Config `auto_connect_nonreplier_days` (default 4, 0 disables, malformed = off).
**Rejected alternatives:** (a) a model call to judge ICP fit: rejected by Derek
in favour of the scoring F1 tier plus a headline keyword rule, which is free
and deterministic; (b) let the model write the whole note: rejected, the note
is a fixed template and the model supplies only the topic, checked in code;
(c) run in the `generate-replies` wake so a paused pipeline doesn't stop it:
Derek chose the daily cycle, so this lane pauses with `pipeline_enabled`;
(d) include Brent: excluded by Derek.
**Verified blast radius:** Class 3 for outreach, none for scoring/comments.
It narrows `auto_connect`'s "send only plan-verified notes" safeguard for
exactly this population. Read-only preview against the live sheet on
2026-09-30: the first cycle after merge would stamp 19 people (8 rank 1,
11 rank 2; 17 Derek, 2 Adam), all commented 20–47 days earlier; each was
checked by hand and two rule fixes came out of that preview (a "Principal
School Counselor" brand false positive excluded; blank-version v7 rows
admitted). Sending is still bounded by `autosend_connect`, the account
allowlist, and each account's `Connect_Daily_Cap`.
**Location:** new section "Automated non-replier lane"; this entry. Code:
`src/icp_autoconnect.py`, `src/config.py`, `src/main.py`,
`prompts/icp_connect_topic_system.md`; tests `test_icp_autoconnect.py`,
`tests_main_integration.py`; docstring in `src/auto_connect.py`; commands
`/icp-worklist`, `/connect-prep`.
**Deployment status:** Documentation and code on branch
`feat/auto-icp-nonreplier-connect` — NOT deployed.

### Patch 4 — free-tier accounts send no note; profile visit after the invite (2026-09-25)

**Gap identified:** Owner-directed change, not a defect fix. Derek asked that
free-tier accounts (Brent, Adam) send connection requests with no personalized
note and visit the profile after sending, while premium (Derek) keeps sending
its note. Context: a free LinkedIn seat may drop invite notes or cap them
monthly, and nothing in the pipeline can see whether a note attached
(`src/unipile.py send_invite` docstring; the T1 "does the note attach?" check
has no recorded result).
**Resolution:** Tier decides the note at SEND time, in one place
(`auto_connect.invite_message`): premium sends the draft, free sends none, even
if a draft exists, and a free-tier send is followed by a notified profile
visit. `is_send_ready` still requires the `ready` stamp on every tier; the
draft/length guard now binds on premium only. The drafting and stamping rules
in this doc are unchanged, for the reason in the "Which accounts actually SEND
the note" section.
**Rejected alternatives:** (a) stop drafting on free rows: rejected for now,
because `/connect-prep` and `/icp-worklist` key on the draft cell, so free rows
would never be stamped; (b) drop the `ready` gate for free rows since there is
no note to verify: rejected, because the stamp is also the qualification and
dedup approval, not only a note check.
**Verified blast radius:** Changes what reaches LinkedIn on Brent and Adam:
their invites go out bare from the first live wake after merge. No scoring,
comment rubric, or verifier surface is touched. Existing free-row drafts stay
in the sheet unused.
**Location:** new section "Which accounts actually SEND the note"; this entry.
Code: `src/auto_connect.py` (is_premium_account, invite_message,
is_send_ready, _execute_sends), `src/unipile.py` (get_user notify).
**Cross-surface sync:** the four plan-usage command files gain a one-line
pointer to this section (drafting behaviour unchanged). Not a model-facing
surface: no `check_surfaces()` dependency, no rescore, no verifier
recalibration.
**Deployed:** Documentation + code in the PR — NOT deployed until merged; takes
effect on the first auto-connect wake after merge.

### Patch 3 — short contextual notes replace static wording (2026-09-22)

**Decision:** Replace the one-size-fits-all connection text with a short,
source-grounded note. Replier notes name one topic from the exchange; proactive
ICP notes name one topic from the post; reliable warm-via-Derek notes name one
topic from that exchange. If no topic can be grounded, leave the draft blank.
**Preserved:** account-conditional qualification, ICP qualification, sender
routing, dedup-per-person, daily caps, ready-status gating, send spacing, and
automation schedules are unchanged.
**Mechanical:** no pitch, link, question, sign-off, HuddleUp mention, or em/en
dash. Prefer <200 chars for every sender; LinkedIn's existing account-specific
caps remain binding.
**Cross-surface sync:** `/connect-prep`, `/icp-worklist`, `/draft-inbound`, and
`/process-replies` now draft or validate contextual notes. The disabled billed
pass still returns an empty `connection_draft` and cannot overwrite this path.
**Existing drafts:** this patch governs new drafts only. It does not rewrite or
stamp any existing sheet row.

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
