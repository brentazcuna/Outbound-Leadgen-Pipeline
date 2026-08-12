# Comment pipeline — status update

**For Derek · 2026-08-08 · all figures measured 13:40 UTC today**

---

## BLUF

**79 comments have posted to date, and yesterday was the first day the pipeline
hit its own daily ceiling — 24 comments, up from 15. An external scheduler we
shipped Thursday removed the bottleneck. Two things now need your attention: the
pipeline's alerts have started firing and nobody is watching them, and every one
of those 79 comments still posted as Brent rather than as you.**

---

## Where it stands

| | |
|---|---|
| Comments posted, lifetime | **79** |
| 4 / 5 / 6 / 7 Aug | 19 / 15 / 9 / **24** |
| 8 Aug so far (in progress) | ~12 |
| Failures on the posting path | 1 in ~80 posts |
| Approved and waiting in the queue | 83 as of 6 Aug |

---

## Top wins

**1. Throughput roughly doubled, and the ceiling is now ours, not GitHub's.**
Until Thursday, volume was limited by GitHub silently declining to run us — we
asked it to wake the poster 68 times a day and it ran about 7. We now trigger it
externally instead. Yesterday delivered **24 comments against a limit of 25**,
the first time our own configured cap has been the thing that stopped us. Every
attempt after 3:48am reported the cap as reached.

**2. Failures are visible now, and the mechanism is proven.** For about three
weeks, if something broke, the alert went to an email server that was never
configured — the run reported success and nobody heard anything. Alerts now open
a GitHub issue. That path has now been proven twice in production, which is the
good news and also the flag below.

---

## What's next

**Volume will fall back once the backlog runs out.** Yesterday's 24 was possible
because we had a queue of approved comments to drain. New comments are approved
at roughly 13–15/day, so once the backlog is spent, expect throughput to settle
near that — not 24.

**Today's generation cycle failed and is fixed but unverified.** Detail in the
sourcing and scoring update.

**Quality read on what is already public.** Roughly half the 79 shipped under an
older version of the comment rubric than the one running now. That is not a
defect report — it is a gap we should close by reading the actual posted text.

---

## Flags and asks

**1. The alerts are firing and nobody is reading them.** Two issues opened —
one yesterday for a failed post attempt, one this morning for the failed
generation cycle. **Both were still unread when we found them.** The delivery
mechanism works; the watching does not. Someone has to be subscribed to that
repository or the alerts are as invisible as the emails were. **Who should that
be?**

**2. Everything is still posting as Brent, not as you.** This is deliberate and
was confirmed — we have been running into Brent's testing account on purpose. But
79 comments have now gone out, and none of them has done anything for your
presence. Switching is a single setting. It has become a sharper decision this
week, because the volume limit now actually binds: 25/day into a test account is
a throughput choice, 25/day into your real account is an exposure choice, and the
two have to be decided together. **When do you want to switch, and at what daily
volume?**

**3. One post failed out of about 80.** LinkedIn rejected it because the target
post had been deleted or restricted. Nothing to act on — noted so the number is
not a surprise.
