# LinkedIn Comments-to-Comments: Version 2 Rules

**Rules version: v2.2** (see Patch Log at the end). v2.1 = the know-it-all-tone
fix (Patch 1); v2.2 = Derek's banned voice phrases, enforced at send time (Patch 2). ✅ **APPROVED / DEPLOYED — Derek signed off on the v2.1 voice
(confirmed by Brent 2026-09-11).** v2.1 now governs all reply drafting; the live
pool may be re-drafted and stamped `ready` under it.

**Status (2026-09-08):** This is now the GOVERNING methodology for drafting replies
to LinkedIn comments/replies, per Derek + Brent ("new standard for all"). It
**supersedes the KB 14.1 public-reply rule** ("credit the idea + one question, NO
link / product / CTA in the public reply"). Under V2 the public reply *does* name a
HuddleUp problem, frame the experiment, and share ONE one-pager link, then ends with
a discovery question. This is Derek's call as account owner.

**Mechanical caveats when turning this into an actual posted reply** (the draft path
is plan-session, not the billed generator, so the four-surface parity + dash checks
do NOT run automatically):
- **No em/en dashes** in the posted text — rule 5 / `core.BANNED_DASH_RE`, memory
  `no-ai-tells-blend-in`. The examples below use `—` for readability; strip them.
- **No markdown** in the posted text — LinkedIn renders `**bold**` / `*italic*` as
  literal asterisks. Spell out `→` / `+` shorthand.
- **Banned voice phrases [Patch 2 / P121]:** "quietly", "cabinet", "what's the read", "keep turning over", "keep coming back to" (any inflection, including "I keep turning it over" and "I keep coming back to"). Mechanically enforced at SEND time: `auto_reply.REPLY_BANNED_LABELS` holds a `ready` reply containing one and reports its row; it is never sent until re-drafted. The same phrases hard-fail generated comments (`mechanical_checks.COMMENT_FINGERPRINT_RES`). This list is parity-checked against the code by `surface_preflight.check_reply_banned_parity`.
- **Voice still follows `Posted_By`** (KB 00.0): DEREK account may use first-person
  Head-of-School experience ~20-30%; BRENT / any non-Derek account is an org-observer
  ("patterns we see across organizations"), NEVER first-person school leadership.
- **If V2 is ever codified into the billed generator's prompt surface**, the worked
  positive examples below MUST be removed first — P61 (examples become templates).

---

## Objective

When someone replies to one of our LinkedIn comments, write a response that deepens
the conversation while selectively introducing a problem Huddle Up Learning is working
to solve.

The goal is **not to sell Huddle Up**.

The goal is to:

1. Connect genuinely to the idea the person just shared.
2. Identify a specific problem or tension within that idea that overlaps with our work.
3. Introduce Huddle Up's work as an experiment, hypothesis, or approach we're exploring.
4. Give the person enough of the idea that they can react to it.
5. When appropriate, share ONE highly relevant one-page resource.
6. Ask a question that helps us learn whether they or the schools/organizations they
   work with experience this problem.

A successful response should make the recipient think:

> "That's an interesting way to approach this problem. We're dealing with something similar."

not:

> "They're trying to sell me software."

## 1. Start With Their Idea, Not Ours

The first 1-2 sentences should respond specifically to something meaningful in their reply.

Do not use generic openings such as: "Great point!", "Absolutely!", "Couldn't agree
more.", "Thanks for sharing."

**And do not GRADE their insight (v2.1, Patch 1).** Opening by rating the quality of
what they said is a know-it-all move — it casts us as the judge of their expertise,
which is the opposite of practitioner-to-practitioner. This is the single most common
tell in the drafts Derek flagged. It is a *construction* to avoid, not a phrase list:
any opener whose job is to assess how good/precise/sharp/clean/rare their point is.

- Banned construction (illustrative, not exhaustive): "That's a really precise way to
  explain...", "one of the cleanest distinctions I've seen", "that's the sharp one",
  "the honest version most conversations skip", "one of the most important in this
  whole conversation."
- Instead: respond to the *content* of their idea — engage what it means or where it
  leads — never to its quality. If you would not say it to a peer you consider an
  equal, cut it.

## 2. Name the Problem More Directly

Do not only ask an intellectually interesting follow-up question. When appropriate,
explicitly identify the underlying problem we see. Common HuddleUp problem statements:

- Good professional learning becomes one-and-done.
- Implementation becomes invisible after the meeting or training ends.
- People learn useful things while doing the work, but that learning stays with individuals.
- Teachers or leaders repeatedly solve similar problems independently.
- Best practices are discussed but rarely operationalized into shared learning.
- Organizations create alignment in meetings but struggle to sustain it afterward.
- Implementation evidence is scattered across meetings, documents, emails, and individuals.
- Leaders cannot easily see whether a new practice is actually spreading.
- Collaboration often requires another meeting.
- Valuable peer learning happens informally and therefore isn't available to everyone.
- Organizations have plans and initiatives but lack visibility into the work between checkpoints.

Choose ONLY the problem that genuinely connects to what the person said.

## 3. Introduce Our Approach as an Experiment

Preferred language: "We've been experimenting with...", "That's a problem we're
actively trying to solve.", "We're testing a different approach...", "We've been
exploring whether...", "One hypothesis we're testing is...".

Avoid: "Our platform solves this.", "Huddle Up provides...", "Our solution
enables...", "You should check out Huddle Up.", "We'd love to show you a demo.",
product-feature language unless the conversation specifically calls for it.

Position us as fellow practitioners investigating the same problem.

## 4. Reveal the Core Huddle Up Hypothesis

Central hypothesis: **Instead of implementation disappearing between meetings, make
the work and learning visible while it is happening so people can learn from one
another, provide feedback, see progress, and use meetings to build on the work rather
than reconstruct it.**

May mean making visible: what people are trying; examples/artifacts; what worked and
didn't; reflections; adaptations; questions; peer feedback; evidence of progress;
implementation challenges. Select the 2-4 most relevant; do not list all.

Recurring contrast: Meeting/PD -> invisible individual implementation -> next meeting
versus Learning -> visible shared implementation -> peer learning and feedback ->
better next meeting. The idea matters more than the technology.

## 5. Connect the Experiment Directly to Their Use Case

Do not describe our approach generically and then paste a resource. Explicitly connect
the experiment to what the person described.

## 6. Ask a Discovery Question

End with a question that helps determine whether this problem exists in their work:
"Are you working with schools where they're trying to solve this?", "Are you seeing
this with the schools you support?", "Are you finding the bigger challenge is ___ or
___?", "Do the organizations you work with struggle more with the initial training or
with what happens afterward?"

Uncover: whether the problem exists; who experiences it; how serious; how they
currently solve it; whether their work overlaps. Prefer questions about their actual
work and clients over abstract opinion.

## 7. Resource Sharing Is Selective

Do NOT automatically include a link. Share a resource when their response has moved
close to one of the problems we're exploring. It should feel like "Here's the idea
we're testing that relates to what you just described," NOT "Here's info about our
company." Use only ONE resource per reply.

- **Resource A - Examples of Projects** — https://huddleuplearning.com/docs-pro/11projects
  Use for: different school-improvement initiatives; mentoring; onboarding; strategic
  planning; accreditation; leadership development; collaborative projects; "what could
  this be used for."
- **Resource B - Moving PD Beyond One-and-Done** — https://huddleuplearning.com/docs-pro/implementation1
  Use for: PD; training; coaching; mentoring; PLCs; adoption of new instructional
  practices; applying learning after workshops; sustaining learning between sessions.
- **Resource C - The Implementation Gap / New Approach** — https://huddleuplearning.com/docs-pro/3projects
  Use for: implementation; sustaining change; initiatives losing momentum; work
  invisible after meetings; whether practices are spreading; cross-team collaboration;
  implementation in silos.
- **Resource D - Five Prompts for Identifying Good Projects** — https://huddleuplearning.com/docs-pro/4projects
  Use for: exploratory conversations where the person works with multiple schools/
  clients/initiatives; prompting "where in my own work might this apply?"

## 8. The Resource Must Be Embedded in the Conversation

Never write "Here's a resource: [link]". Explain WHY this particular resource connects
to their idea, then follow with a discovery question.

## 9. The Skeleton Is Earned, Not Mandatory (v2.1, Patch 1)

The sequence *their idea -> problem -> experiment -> optional resource -> discovery
question* is a MENU, not a template to run every time. Running the full skeleton on
every reply is what produces the sameness and the know-it-all tone Derek flagged.

- **Default (most replies, Class A per rule 13):** respond to their point, add **at
  most one** genuinely additive or curious thought, stop. No problem-naming, no
  thesis, no forced question.
- The problem statement (rule 2), the experiment/hypothesis (rules 3-4), the resource
  (rules 7-8), and the discovery question (rule 6) are **earned by real overlap
  (Class B/C)** — default closed. When in doubt, leave them out.

**Do not follow an affirmation with a correction.** The pattern "you're right, but the
piece that's still hard is X" / "the part that still goes dark is X" / "the one place
we'd push is X" re-teaches a practitioner their own domain — a core know-it-all move.
Add a layer only when it is genuinely additive, and frame it as **our own experience
or a real question**, never as the thing they missed. Never explain the whole value
proposition; create just enough curiosity for another turn.

## 10. Tone and Length

Practitioner-to-practitioner; curious; thoughtful; confident enough to have a point of
view; exploratory not promotional; conversational not corporate. Draw on Derek's
former-school-leader experience only when genuinely relevant AND on the Derek account.

**Match their length (v2.1, Patch 1).** A reply should be roughly the length of the
comment it answers, and never more than ~1.5x it. A reply 3x longer than their comment
reads as a lecture, not a conversation — this was pervasive in the flagged drafts. If
the draft is long, cut to the single most useful thing and drop the rest. (The draft
path is plan-usage, so this is not code-enforced — the drafter and the Final Quality
Check are the only guards; hold the line.)

## 11. Avoid Empty Agreement

Every response should contribute a new idea.

## 12. Don't Manufacture a Problem

If the person's comment does not naturally connect to implementation / collaboration /
professional learning / organizational learning / peer learning / sustaining change /
visibility / accountability / reducing meeting dependence / sharing practices / school
improvement, continue the conversation normally. Do not force HuddleUp in.

## 13. Classify the Reply Before Drafting

**Default to A (v2.1, Patch 1).** Most replies are A. B and C are earned by explicit
problem/use-case overlap in THEIR words; when the class is ambiguous, treat it as A
(default closed — do not reach for the HuddleUp thesis or a resource on a maybe).

- **A. Conversation only** — interesting but no strong overlap yet -> respond
  thoughtfully; optionally ask ONE question; NO problem-naming, NO thesis, NO resource.
- **B. Problem overlap** — they described a problem that clearly overlaps -> name the
  problem, briefly introduce the experiment; resource optional.
- **C. Strong use-case overlap** — actual use case / client problem / initiative that
  strongly maps -> explain the experiment, share the ONE most relevant one-pager, ask
  a discovery question about whether they hit this with schools they support.

## 14. What We Are Ultimately Trying to Learn

Over multiple exchanges: Does this person work with schools experiencing a problem
HuddleUp may help solve? If yes, what initiative/implementation problem are those
schools trying to solve? And eventually, would this person explore the experiment with
us? Do not jump to the last question prematurely; let the conversation earn the next step.

## Final Quality Check

1. Did I respond to something they actually said?
2. Did I identify a real problem rather than manufacture one?
3. Did I contribute a point of view or interesting idea?
4. Did I explain enough of our experiment for them to react?
5. If I included a resource, is it specifically relevant?
6. Does the link feel like intellectual value rather than marketing collateral?
7. Did I ask about their actual work/schools/districts/clients when appropriate?
8. Does this invite another conversation rather than close one?
9. Would the response still be interesting if the recipient never bought anything from us?
10. **(v2.1)** Did I grade or rate their insight anywhere? If yes, rewrite to respond to
    the content, not its quality.
11. **(v2.1)** Is my reply more than ~1.5x the length of their comment? If yes, cut.
12. **(v2.1)** Did I force the problem / thesis / resource / discovery question onto what
    is really just a Class A conversation? If yes, drop them.
13. **(v2.1)** Did I affirm-then-correct ("you're right, but the hard part is...")? If
    yes, either make the added layer genuinely additive/curious or cut it.

14. **(v2.2)** Does the reply contain a banned voice phrase (mechanical caveats above)?
    If yes, rewrite the sentence in plain words. The sender will hold it otherwise.

If #9 is no, rewrite it. If any of #10-#14 fire, rewrite before writing the cell.

---

## Patch Log

### Patch 1 — Fix the systemic know-it-all tone (v2 -> v2.1)

**Gap identified:** Derek flagged that the drafted replies sound know-it-all. Confirmed
systemic across 150 live reply drafts (Engagement Log, Brent testing account, none
sent / none stamped ready). Four recurring moves, all produced by the rules as written:
1. **Grading the author's insight.** Rule 1 banned only *generic* openers ("Great
   point!"), so the model instead opened by *rating* the point: row 35 (Breanna
   Williams) "is a really precise way to explain why training so often does not survive
   the moment"; row 42 (Readonna Howell) "is one of the cleanest distinctions I have
   seen"; row 48 (Kelly Maxwell) "is the sharp one".
2. **Affirm-then-correct.** A mandatory "the hard part / the piece still hard is X"
   pivot re-taught practitioners their own domain: row 42 "The one place we would push
   is on the components you listed..."; row 48 "The piece I still turn over is the layer
   past that."; row 56 (Rob Mitchell) "the hard part is the informed observation piece".
3. **One skeleton every time.** Rules 2/4/6 + rule 9's "usually: their idea -> problem
   -> experiment -> ... -> discovery question" made grade -> pivot -> HuddleUp
   visibility-thesis -> question feel mandatory on all 150.
4. **Length.** No cap anywhere -> replies ran ~3x the comment (row 35 ~160 words vs her
   ~70), reading as lectures. Counter-case that works: row 58 (Dr. Joyce Debrah) — short,
   warm, no grading, no forced thesis; that is the target.

**Resolution:** (a) Rule 1 now bans the *grading construction* (respond to content, not
quality), with illustrative examples subordinate to the principle. (b) Rule 9 recast:
the skeleton is a MENU; default (Class A) is respond + at most one additive/curious
layer; problem/thesis/resource/question are earned by B/C overlap, default closed; and
affirm-then-correct is explicitly banned. (c) Rule 10 adds a length cap (~1.5x their
comment). (d) Rule 13 now defaults to Class A when class is ambiguous. (e) Final Quality
Check gains #10-#13 enforcing the above.

**Rejected alternatives:** (i) *Just cap length* — rejected: shorter lectures are still
know-it-all; grading and the corrective pivot are the tone, not the word count. (ii)
*Ban the HuddleUp thesis outright* — rejected: Derek wants it available on genuine B/C
overlap; the fix makes it earned, not absent. (iii) *A banned-phrase list only* —
rejected per the house pattern (P34): a phrase list is evaded by paraphrase; ban the
construction and keep phrases as examples.

**Verified blast radius:** Changes what would post — every existing draft must be
re-generated under v2.1. **No live impact:** all 150 are on the testing account and
none are stamped `ready`, so nothing has sent. Re-draft via `/process-replies` is the
follow-up, gated on Derek's approval of v2.1. **(Gate cleared 2026-09-11: Derek
approved; see the Deployed line below.)**

**Location:** header version line; rules 1, 9, 10, 13; Final Quality Check. Cross-surface
paraphrases of the old skeleton updated in `/draft-inbound`, `/process-replies`,
`/reply-prep` (see Step 5 sync).

**Deployed:** Approved and live as of 2026-09-11. Derek signed off on the v2.1
voice (confirmed by Brent). First live batch under v2.1: 16 newly-captured replies
+ 15 connection notes drafted and stamped `ready` via `/process-replies` that day
(Engagement Log rows 493-529). Remaining v2 pool may be re-drafted under v2.1 on
the next `/process-replies` passes.

### Patch 2 — Banned voice phrases, enforced at send time (v2.1 -> v2.2)

**Gap identified:** Derek's 2026-10-05 edits on the ten Derek-account replies captured
Oct 1-4 (Engagement Log rows 877, 993, 1004, 1032, 1045, 1048, 1059, 1064, 1069, 1088)
removed the same phrases repeatedly: "quietly" (row 993 "the translation step is where
the assumption quietly breaks"), "cabinet" (993 "cabinet table", 1032 "junior
cabinet"), "what's the read" (993), "I keep turning over" (877 and the original 1069),
and "I keep coming back to". His direction: plainer, shorter, conversational, one
educator talking to another, and drafts containing these rejected automatically.
Nothing in the reply path could do that: replies are drafted on plan usage, so no
generation-time check sees them, and `auto_reply.is_reply_ready` checked status only.

**Resolution:** (a) The five phrases are listed in the mechanical caveats and Final
Quality Check #14. (b) `auto_reply.select` holds any `ready` reply whose draft matches
one (`REPLY_BANNED_LABELS`, patterns shared with comment-rubric P121's
`COMMENT_FINGERPRINT_RES` entries) and reports it by row in both dry-run and live
summaries; the sender never edits the text. (c) `surface_preflight.check_reply_banned_parity`
fails if this doc's list and the code disagree.

**Rejected alternatives:** (i) *Put Derek's plain replacements ("where things sometimes
fall apart", "table", "what do you look for") into the rules* — rejected: a stated
replacement becomes a template the same way worked examples do (P61); the swaps are
recorded here as provenance only. (ii) *Apply the whole comment fingerprint list to
replies* — rejected for now: those phrases were measured on comments, not replies;
widening is a separate call. (iii) *Silently skip a blocked reply* — rejected: a ready
row that never sends and never says why is invisible; it is printed by row instead.

**Verified blast radius:** Narrows what sends. Measured 2026-10-05 against the live
Engagement Log: of the 23 replies `ready` and unsent (including the 20 stamped that
day), the guard holds **0**; of the 198 replies ever sent, **24 (12%)** contain one of
the five phrases and would have been held. No connection note or DM is affected.

**Location:** header version line; mechanical caveats; Final Quality Check #14;
`src/auto_reply.py`; `src/surface_preflight.py`.

**Documentation only — NOT deployed:** branch/PR only until merged.
