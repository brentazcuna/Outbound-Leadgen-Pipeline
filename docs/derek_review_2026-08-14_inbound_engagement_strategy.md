# For Derek — the inbound-engagement strategy, six calls to confirm

**Drafted 2026-08-14 (ET). Nothing is built on any of this yet, and by design
nothing in this subsystem ever sends without a human approving it first.**

We are building the **inbound half** of the LinkedIn pipeline: for a comment we
posted, notice when the author replies, then draft — for a human to approve — a
strategic reply, and where it's warranted a connection request and a
hyper-personalized DM. All of it lands on the Engagement Log for review.

The one thing our research could **not** find anywhere — in the GTM KB or the
repo — is **how a comment thread is supposed to become a DM**. No trigger, no
timing, no content rule. So Brent made the calls below to unblock the build,
**with the explicit understanding that they're yours to confirm or overrule** —
this is your voice and your funnel. Each is grounded in your own KB (14.1/14.2
Engagement, 12.2 Voice), cited so you can see where it comes from.

Read it as six decisions. For each: what we decided, why, what it rules out, and
a plain **your call**.

---

## 1. The target of a reply is a conversation, not a fast DM

**Decided:** when an author replies, the **strategic reply in the thread is the
main event, every time.** A connection request is a *bridge* we draft only
sometimes; the DM comes *after* a connection is accepted — never as the
immediate next move.

**Why:** two reasons. Your KB says it outright — "the comment is the beginning
of that chain, not the end" (14.5) — the goal is a meaningful conversation, not
a rush to the meeting. And LinkedIn won't let us DM most repliers anyway: nearly
all are 3rd-degree, and a DM requires a 1st-degree connection first.

**Rules out:** treating every reply as a cue to slide into DMs.

**Your call:** is the in-thread conversation the right primary goal for v1, or do
you want to push harder toward DMs?

## 2. We only draft a connection request when the reply is *substantive*

**Decided:** a bare "Thanks!" or an emoji does **not** trigger a drafted
connection request. A reply that actually engages — asks something back, adds a
point, shows real interest — does. When it's ambiguous, we don't draft one (but
a human can always add one by hand).

**Why:** the connection request is the highest-risk action in the whole system
for the account, and it's the moment the funnel commits to pursuing a person. We
want every drafted invite to mean "this person genuinely engaged" — not to train
the reviewer to rubber-stamp noise. This is also the closest thing to your KB's
**Relationship Value** idea (14.2) — is a relationship with this person worth
having.

**Rules out:** auto-proposing an invite off any reply at all.

**Your call:** is "substantive reply" the right bar to reach for a connection, or
too cautious / not cautious enough?

## 3. What the first DM is *for*

**Decided:** the opening DM's default job is to **deepen the conversation** —
pick up what *they* said, connect it to a related pattern or tension, and ask one
genuine open question. In your voice: a practitioner still asking good questions,
Head-of-School experience surfacing maybe a quarter of the time, not every note.
**No pitch, no mention of HuddleUp, no meeting ask.** "Related topics" means
things adjacent to what *they* raised — drawn from their post, their reply, and
their role — never from HuddleUp's feature list.

Two additions are allowed **only when the author clearly signals it**: a soft
nudge toward talking further (if they sound ready), or sharing a specific
resource (if they name a need it answers). Otherwise the DM just deepens.

**Why:** it's the only shape that survives all your voice rules at once —
"don't win the meeting, build the next one," never sound like a vendor, position
you as a thoughtful practitioner rather than someone with the answers (12.2).

**Rules out:** a first DM that pitches, asks for a call, or drops a resource
unprompted.

**Your call:** this is the most *you*-specific decision here. Does that opening
DM sound right — and is "only add a next-step or a resource when they clearly
need it" the right instinct, or would you always (or never) include one?

## 4. For inbound strategy, your KB wins over the production scoring rubric

**Decided:** where your GTM KB and the live scoring rubric disagree, the **KB
governs the reply/DM strategy** — specifically the funnel goal
(conversations → relationships → meetings) and your voice. We are **not**
changing the scoring rubric that picks which posts to comment on.

**Why:** there's a long-standing open question in our notes — the KB frames the
goal as *relationships*, production scoring reframed it as *brand presence*. For
inbound, they don't actually conflict: scoring decides *which posts to engage*
(outbound), the inbound loop is the *relationship* stage your KB describes and
scoring never modeled. So each governs a different half.

**Rules out:** letting a "build brand presence" framing shape how we talk to
someone who already replied.

**Your call:** agree the relationship funnel — not brand presence — is what
should drive how we engage a reply?

## 5. A reply is a *response*, not a second comment

**Decided:** the drafted reply reuses everything already proven about a good
comment (your Observation → Tension → Question shape, the four-question quality
test, the voice rules), plus **one new rule: build on what the author actually
said back — don't just restate our original comment.**

**Why:** the only thing genuinely new about replying (vs. commenting) is that it
has to *respond*. Everything else about comment quality you've already defined,
and it's working — no reason to reinvent it.

**Rules out:** a "reply" that ignores their response and posts a fresh take.

**Your call:** anything about responding-to-a-reply that needs its own rule
beyond "actually respond"?

## 6. Every draft comes with a short "how to engage" note

**Decided:** each row carries a brief, human-facing note for whoever approves:
(a) which ICP the author looks like and the problem to enter through, (b) what
their reply revealed, (c) whether we suggest reply-only or reply + connection,
and (d) any voice cautions. It's guidance for the reviewer — it is **not** fed
back into the writing model.

**Why:** it's requirement 3 ("know the strategy") made concrete, and it applies
your existing ICP/voice frameworks to this one person rather than inventing
anything.

**Your call:** is that the right set of things to hand the reviewer, or is
something missing / excess?

---

## Deliberately left for you, not decided

- **Pushback in a thread.** If an author *disagrees* with our reframe, handling
  that well needs your `08 Objections & Reframes` material, which we haven't
  wired in. v1 assumes a cooperative exchange; objection-handling is v2.
- **Who sends.** Whether you personally send, or a coordinator does, for which
  ICP — we've left that to the approval step, not baked it into the strategy.
- **Multi-turn threads.** v1 handles the author's *first* reply and stops; a
  real back-and-forth is v2.

## What happens with your answers

Confirmations lock the strategy the build sits on. Anything you change, we change
before it's written into a prompt — cheaper now than after code assumes it.
Nothing about this subsystem sends a message on its own at any point; approval is
always a person.

---

**This doc is decision #1 of the two I'm bringing you:**
1. **Confirm the inbound strategy** — the six calls above (the ones most needing
   your judgment: the first DM's purpose in #3, and the consultant/vendor vs.
   district-leader-prospect question raised throughout).
2. **When do we move from the test account to your real account?** — a separate,
   one-switch decision; the cap-safety, warm-up, and draft-only work is what makes
   that switch safe whenever you want it.
