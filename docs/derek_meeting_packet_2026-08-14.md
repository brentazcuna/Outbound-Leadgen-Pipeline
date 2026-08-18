# HuddleUp pipeline — update and decisions for Derek

**Week of Mon Aug 10 to Fri Aug 14 (ET).** This is a status update plus two
decisions I need from you. Nothing in here has changed how we post; everything
outbound is still on the **test account**, on purpose.

## At a glance

The outbound engine got more reliable and better-supplied this week, and I proved
it is landing: **about 23% of our comments get a reply from the author.** Those
replies used to just sit there. So I planned and tested the **inbound half** that
turns a reply into a real conversation, connection, and DM, in your voice, with
nothing sent without your approval.

| Metric | Now | Note |
|---|---|---|
| Comments posted (lifetime) | **180** | we had been under-counting this at 43; fixed |
| Author-reply rate | **~23%** | 13 of 56 recent comments; first time measured |
| Eligible posts freed per day | **~+11** | from widening who we can engage |
| Daily posting cap | **cannot be silently overshot** | account-safety fix |

The week in five lines:

1. **Supply** — more of the right posts to engage (opened US, Canada, UK, Australia).
2. **Trust and safety** — counts are now real (180, not 43); the account cannot over-post.
3. **Scoring quality** — better judgment on which posts are worth a comment.
4. **Multi-account** — ready to run more accounts (or yours), with safe warm-up. Built, idle.
5. **Inbound loop** — turn replies into relationships. Planned and tested, not built yet.

**Shipped and live:** items 1 to 4. **Planned and tested, not built yet:** item 5.

**Why it matters (the goal):** this is your funnel. Comment, then conversation,
then relationship, then meeting. The engine gets the conversation started; the
inbound loop is the step that actually moves someone down it. A 23% reply rate
means there is a real stream of warm openings we are dropping today.

---

## The week in detail

### 1. More of the right posts to comment on (supply)
The pipeline was often starved for good posts to engage. This week I widened and
stabilized that supply: tuned the LinkedIn search terms against real production
results (kept what worked, cut what did not), widened geography to US / Canada /
UK / Australia and removed an over-aggressive private-school filter (about +11
eligible posts a day), and made the scraper retry empty searches and alarm when
supply drops instead of quietly starving.
**Business value:** more at-bats with the right education leaders means more
chances to start a relationship. Supply had been the number-one bottleneck.

### 2. Trustworthy numbers and a protected account (integrity and safety)
I rebuilt how we count what posted so it counts the actual evidence of a post,
not just a status cell. That corrected the lifetime count from 43 to the real
**180**, and closed a hole where the daily cap had been exceeded (28 posts on one
day against a cap of 25). I also tracked down and documented the cause.
**Business value:** we can trust our own reporting, and the account is protected
from over-posting, which is the single biggest way an automated LinkedIn account
gets restricted. That matters even more the day we move to your real account.

### 3. Better judgment on which posts are worth it (scoring quality)
Worked through a full review of the scoring logic, the part that decides which
posts clear the bar to comment on, tightening correctness, removing a
contradiction about what "eligible" means, and making the rules self-checking so
they cannot silently drift.
**Business value:** fewer wasted comments on off-target posts, and a system that
stays correct as we keep tuning it.

### 4. Ready to run more than one account (scale)
Built the capability to run multiple LinkedIn accounts, each with its own daily
cap, sensible ordering, and a gradual warm-up ramp for any new account (so a
fresh account is not slammed on day one).
**Business value:** the path to scaling reach beyond one account when you are
ready, including moving to your account. Built and idle today; it changes nothing
until we switch it on.

### 5. Turning replies into relationships (the inbound loop, the big one)
The outbound half gets someone to reply; until now those replies just sat there.
I planned the full inbound subsystem: it notices when the author replies, drafts
a strategic response, and where warranted an optional connection request and a
personalized DM, all built from your own playbook and voice, with nothing sent
without your approval. Then I tested the strategy on 4 real replies from real
education leaders to prove it produces good drafts before we build it.
**Business value:** this is the funnel you designed. A 23% reply rate means a real
stream of warm openings; this captures them, safely, in your voice.

---

## Inbound strategy, for your sign-off

The comment-to-DM path was not written down anywhere, so I made the calls below
from your own GTM playbook and voice, for you to confirm or change. Six calls:

1. **Target of a reply** — a real conversation in the thread, not a rushed DM. The
   reply is drafted every time; a connection request is the bridge; a DM only
   after a connection is accepted.
2. **When we draft a connection request** — only when the reply is substantive
   (adds something, asks back), not a bare "thanks." Highest-risk action, so we
   gate it. When unsure, we do not; you can always escalate by hand.
3. **What the first DM is for** — deepen the conversation. Extend their point,
   ask one genuine question, in your voice. No pitch, no HuddleUp, no meeting ask.
   Add a soft next step or a resource only if they clearly signal they want it.
4. **Which playbook wins** — for the inbound reply/DM strategy, your GTM knowledge
   base governs (the relationship funnel and your voice). We are not touching the
   scoring rubric that picks which posts to comment on.
5. **A reply is a response** — reuse everything proven about a good comment, plus
   one rule: build on what they actually said, do not restate our original comment.
6. **Every draft carries a short "how to engage" note** for whoever approves: the
   person's likely fit, what their reply revealed, and whether we suggest a
   connection.

**Deliberately left for you:** handling pushback in a thread (needs your
objections material), who ultimately sends, and multi-message back-and-forth.
These are version 2.

---

## Evidence: 4 reply drafts on real replies

Found by a read-only scan of recent posted comments (13 of 56 had an author
reply, the 23% figure). Each draft applies the strategy above and is stripped of
the tells that make writing look automated. Nothing was sent.

**1. Keisha Averett** (equity in education leader). Her reply agreed and added
that implementation means practices "consistently used, monitored, and supported
long after the PD ends."
*Our drafted reply:* "'Monitored' is the word I keep snagging on. It's usually
the first thing to quietly disappear once the PD wraps. Whatever's meant to track
whether a practice held tends to land on the same people already carrying the
teaching, so it reverts right alongside the practice. The times it seems to
actually last are when the noticing gets folded into something people already do,
instead of added on as its own task. Curious what that's looked like where you've
seen it hold. Who ends up being the one who notices a practice slipping before
it's fully gone?"

**2. Lynn Cartwright-Punnett** (programs director, math-access nonprofit). Her
reply: they have reflection logs, "here's hoping they get filled out :)".
*Our drafted reply:* "The 'here's hoping' is the whole thing, isn't it? A
reflection log tends to get filled in exactly when the person filling it is the
one who'll read it back and use it, and it quietly dies when it feels like it's
for someone else's records. The ones I've seen actually stick were tiny and a
little selfish, just a note the same instructor wanted come next fall, not a form
for the file. Curious whether yours are closer to that, or still carrying some of
the reporting weight?"

**3. Britt Tillman** (instructional-coaching founder). Her reply framed continuous
improvement "like a lean start-up" as a mindset schools should have.
*Our drafted reply:* "The lean startup parallel is a sharp one, and I'd push on
the part that makes it work over there. A startup runs the loop because something
external forces it to, whether that's runway or a customer who walks. In a
district that same loop has to survive without that pressure, which is usually
where the mindset meets its limit. What do you see standing in for 'the customer
who leaves' when it's a school? The thing that makes a team actually close the
loop instead of admiring it?"

**4. The Erica Battle** (K-12 consultant to superintendents and districts). Her
reply described her method: she leaves teachers a plan of action and evidence to
collect for the next visit.
*Our drafted reply:* "That next visit loop is doing more than continuity, I
think. Naming what evidence to bring back probably shapes what a teacher notices
day to day, maybe more than the feedback itself did. The plan quietly says 'this
is what's worth watching for,' and they start seeing their own room through it.
Have you found that the choice of what evidence to collect matters as much as the
feedback? Almost like the collecting is the intervention, not just the proof of
it."

**One thing the test surfaced:** several repliers are themselves consultants or
coaching founders, not the district leaders we ultimately want. Good for
networking, but it should change how hard we pursue them, which is part of
decision 1 below.

---

## The two decisions I need from you

1. **Confirm the inbound strategy** (the six calls above). The two that most need
   your judgment: what the first DM is for (my read: deepen, never pitch), and how
   to treat replies from fellow consultants and vendors versus real district-leader
   prospects.
2. **When do we move from the test account to your real account?** One switch. The
   cap-safety, warm-up, and draft-only work is what makes that switch safe whenever
   you want it.

## What's next
Your sign-off on the strategy, then we build the inbound loop in stages, first the
tracking, then the drafting, the same staged way the rest of this shipped.
