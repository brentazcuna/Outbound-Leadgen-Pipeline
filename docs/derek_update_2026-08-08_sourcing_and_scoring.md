# Sourcing and scoring — status update

**For Derek · 2026-08-08 · figures from the last five daily cycles, read today**

Companion to today's posting update. That one covers what happens to a comment
once it exists. This one covers the two stages that decide whether there is
anything worth commenting on: **finding posts** and **judging them**.

---

## BLUF

**We changed what we search for on 5 August and it made sourcing cheaper and
better at once — cost down about 78%, while the number of genuinely new posts we
find went up. Usable supply is running ~13/day, up from ~11. One real scoring
defect was found and fixed. Today's cycle did fail on a later stage, which is
diagnosed and patched but not yet proven.**

---

# Stage 1 — Sourcing

### The change

We were asking LinkedIn for *"posts from the last month"* every day, which meant
re-downloading the same month each morning and discarding everything we had
already seen. On 5 August we narrowed it to *"posts from the last 24 hours."*

### What it did

| | Before (4 Aug) | After (5–8 Aug) |
|---|---|---|
| Posts pulled | 384 | 97 / 70 / 90 / 65 |
| Thrown away as already-seen | 325 (85%) | ~15% |
| **Genuinely new posts found** | **59** | **78 / 63 / 73 / 53** |
| Cost that day | $1.54 | ~$0.35 |

**We pull a quarter as much and find more.** Cost per genuinely new post fell
from about 2.6 cents to about half a cent — roughly $46/month down to $10.

### It also settled a worry that looked serious

Through late July the number of new posts we found fell every day: 72, 70, 71,
79, 63, 50, 38. Read one way, the pool was drying up. Read the other way, it was
an artifact of re-scraping the same month.

**It was the artifact.** On the new window we find 53–78 new posts a day,
steadily.

---

# Stage 2 — Scoring

### Where it stands

| | 4 Aug | 5 Aug | 6 Aug | 7 Aug | 8 Aug |
|---|---|---|---|---|---|
| Posts scored | 59 | 78 | 63 | 73 | 53 |
| Worth engaging | 7 | 14 | 16 | 15 | **6** |

**Usable supply is ~13/day, against ~11/day a week ago.** The rate improved too,
from about 17.5% of posts to about 21% — the expected knock-on of the sourcing
change, since posts we now see are hours old rather than weeks old, and recency
is part of the score.

**Today's 6 is the number to watch, not to panic about.** Today is a Saturday and
K-12 educators post less at weekends, so a weekend dip is the expected shape. It
is one data point and we will know next week whether it is seasonality or a
trend.

### The one real defect, found and fixed

On 6 August we found **11 posts that scored 45 or higher — which should mean
engage — but had been labelled "monitor" or "skip."** The internal check that
catches this was only inspecting posts labelled "skip," so ten of them were never
looked at.

All 11 were corrected by hand. Six were still inside their engagement window and
went back into the usable pool; five had already aged out. Re-opening a
month-old post for comment is your call, so we left those closed. **The guard
that catches this class of error has shipped.**

### One honest limitation worth knowing

**Scoring is not deterministic.** We ran the same 12 posts through scoring ten
times at identical settings: **4 of the 12 changed their verdict** between runs.
The scores sit close to the engage/don't-engage line and normal model variation
tips them across it.

Practically: on a 60-post sample, a swing of ±4 is noise. We have stopped quoting
small before-and-after differences as improvements — including our own. We
shipped a fix in early August projected to add 1–5 eligible posts a day;
**measured, it added nothing we could detect.** We shipped it for correctness
anyway, but the honest answer is "no measurable gain."

---

## Flag — today's cycle failed

**This morning's run stopped before queueing comments.** Scraping and scoring
both completed normally — the 65 and 53 and 6 above are today's real figures.
The stage after them, which writes the comments, dropped 15 of 20 for repeating
sentence patterns already used in recent comments, and halted rather than queue
the remaining 5.

**That halt is the safety check doing its job**, not a silent failure — it exists
precisely so repetitive comments do not reach your audience. The cause was a
faulty repetition check that had been comparing against the entire history of
every comment ever written instead of the recent window it was meant to use, so
it got stricter every day until it strangled the batch. **The fix shipped at
midday today and has not yet run a live cycle.** We will read tomorrow's drop
count before calling it fixed.

---

## Ask

**Two of your four ICPs have never been searched.**

Your ICP playbook names four audiences. We source against the LinkedIn industry
code covering Superintendents and Directors of Professional Learning. We have
**never scraped** the code covering RESA / ISD / ESA leaders, or the one covering
literacy consultants.

You decided on 27 July to hold this until we had live data from the current lane.
**We now have that data** — the lane runs at 53–78 new posts and ~13 usable posts
a day, with cost per post down about 80%. Adding lanes is the only measured lever
we have left on supply, and a new lane now costs a fraction of what it would have
a week ago.

**Do you want us to open one or both, and which first?**
