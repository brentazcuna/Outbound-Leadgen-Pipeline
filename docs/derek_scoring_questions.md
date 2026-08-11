# Questions for Derek — what should scoring actually optimise for

**For:** 2026-08-03 meeting · **Backing analysis:** `scoring_review_957-966.md`,
`scoring_mechanism_map.md`, `gtm_kb_vs_scoring_rubric.md`

Every question below has a **recommended answer already filled in**. Derek's job is
to correct us, not to generate a spec from scratch. A "yes, yes, no, yes" gets us
what we need in fifteen minutes.

Ordered by leverage. If the meeting runs short, Q1–Q3 are the ones that matter.

## Status — read before treating anything here as open

This file is titled as a list of OPEN questions, so anything in it reads as
available to revisit. **Check this table first.** A decided question keeps its
original text below for the record; that text is history, not an invitation.

| Q | Status |
|---|---|
| Q1–Q5, Q7 | open as written |
| **Q6 — non-US** | **DECIDED 2026-08-11: (a) hard skip, US districts only.** Confirmed by Brent. Implemented (Patch 8 + Patch 52) and audit-verified. Do not reopen as a supply lever. |

---

## First — five things we are NOT asking, because he already wrote them down

These are settled in the GTM KB. Read them out for a 60-second confirm-or-correct,
then move on. Do not reopen them.

| | The KB says | Where |
|---|---|---|
| 1 | HU is a learning platform + project management system, **not a PD company** | `00 Foundations 00.1` |
| 2 | The goal is meaningful conversations → relationships → meetings. **Not visibility, views, or brand presence** | `14.1`, `14.2` Success Metric |
| 3 | **Look for signals, not job titles** | `14.3` core principle |
| 4 | Literacy Consultants are **ICP 02.2** — a named ICP, not a competitor | `02 ICP Playbooks` |
| 5 | When criteria conflict or you are in doubt, **skip and log the edge case** | `Post_Quality_Screening_Criteria.md` §8 |

The scoring prompt currently contradicts 1, 2 and 3 outright. Those are corrections,
not decisions — we will just make them unless he objects.

---

## Q1. Two posts. Would you comment on each — yes or no?

**This is the highest-value question in the set.** Two words from Derek settle a
structural argument worth 50 of the rubric's 80 points, and no amount of analysis on
our side can settle it.

**Post A — Chelsea Malacara, Milwaukee Public Schools.** Board just passed a
sustainability policy. Her post is about getting implementation support written into
district policy: *"provide educators with the support to implement environmental
literacy and sustainability curriculum into all grade levels."* Real district
insider, real policy influence, wrong topic.
→ **Scored 21. Skip.**

**Post B — Malia Hollowell, consultant.** *"You can't out-tool a broken system…
When Tier 1 is shaky… when walkthroughs show inconsistency."* Perfectly on-topic,
names HU's exact thesis. Ends with an ad for her own competing product and a link.
→ **Scored 64. Usually Engage.**

| His answer | What it means | What we change |
|---|---|---|
| A yes, B yes | Both matter; the rubric is under-scoring people | F1 gains weight or a floor; signals count toward ICP |
| **A yes, B no** *(our guess)* | **The person outranks the post** | F1 floor for verified district roles; competitor-promo skip |
| A no, B yes | Topic is king, rubric is right | **Stop tuning scoring** — the problem is sourcing, ship scrape lane B |
| A no, B no | Neither is what we want | We are looking at the wrong population entirely |

**Why we need it:** raising the scoring text cut from 400 chars to full post (so the
model can even *see* Hollowell's ad) costs a full rescore. Only worth paying if
"ends in an ad" changes the answer.

---

## Q2. Consultants: equal to superintendents, below them, or conditional?

`14.2` scores **Literacy Consultant = 10, the same as Superintendent.** The
production rubric scores them **4 — the same as an ed-tech vendor**, which the KB
scores **0**. In rows 957–966, all four engagement targets were consultants and not
one district leader appeared.

Being a named ICP is not the same as being an equal priority, so this is a real
question even though the KB has a number.

| Option | Consequence |
|---|---|
| **(a) Equal** | Consultants engage freely. Expect most comments to keep going to them |
| **(b) Real but lower** *(recommended)* | A superintendent post always outranks a consultant post **when both are available** — and consultants still get engaged when they are all the scrape returns |
| (c) Conditional | Engage only on a `14.3` consultant signal: workshop follow-through, coaching scale, impact measurement |

**Unblocks:** scrape lane C, which has been parked in the code since July —
`apify_client.py:172-175`, *"needs the F1=4 rubric question settled."*

**Sharper version if he hesitates:** *"If we could only post two comments a day,
would you want both going to consultants?"*

---

## Q3. When the KB and the rubric disagree, which one wins?

The KB is dated 15–22 June. The rubric was last updated 22 July, across 51 patches.
Some of the divergence looks like genuine learning — the recency tiers are far more
operational than the KB's binary 3-week gate. Some looks like drift.

**Nothing in the repo records a decision to diverge.** No patch cites a KB document
it is overriding, and the code still treats the KB as a source of truth.

| Option | Consequence |
|---|---|
| **(a) KB is the spec** *(recommended for the four named divergences)* | We reconcile the rubric toward it and log each change |
| (b) Rubric learned past it | Someone has to update the KB, or it keeps being quoted at us |
| (c) Case by case | Fine — but then we need a rule for who decides, or we are back here in a month |

Whatever he picks, the ask is the same: **one line in the KB or the rubric saying
which is canonical**, so the next person does not have to ask.

---

## Q4. What counts as a win? Pick one thing to log per comment.

**Right now there is no feedback signal at all.** The pipeline records
`Posted_Status` and stops. Nothing captures whether anyone replied, connected, or
responded. That means **no scoring change we make can be validated** — we would be
tuning blind, and every question above would come back unanswered in three months.

The KB names the chain: *Meaningful Conversations → Relationships → Meetings →
Opportunities.* We need the first observable link.

| Option | Cost |
|---|---|
| **(a) Did the author reply to our comment?** *(recommended)* | Cheap, observable, first link in the KB's own chain |
| (b) Connection accepted / followed back | Needs a separate check, slower signal |
| (c) Inbound DM or meeting booked | The real outcome — but too rare to tune on at this volume |
| (d) Nothing yet | Acceptable answer — but then say out loud that scoring changes are unverifiable for now |

---

## Q5. Are we literacy-only, or the mandate areas too?

**The scrape and the rubric currently disagree with each other, and we are paying
for it.** The scraper runs 11 mandate queries — *chronic absenteeism district, AI
policy schools, career pathways students, school improvement plan* — and the rubric
then scores a post on any of those, with no literacy tie, at **F2 = 6**: *"relevant
themes but no explicit literacy or implementation angle."* Those posts can almost
never reach the engagement threshold.

We scrape for them, bill for scoring them, and discard them.

| Option | What we do |
|---|---|
| **(a) Literacy is the wedge, keep it narrow** *(recommended for now)* | **Drop the mandate queries** — stop paying to scrape what we discard |
| (b) The mandate areas are in scope | Raise F2 for them, and expect a very different population |
| (c) Keep scraping, revisit later | Then say so explicitly — it is a deliberate cost, not an oversight |

---

## Q6. Non-US: hard skip, soft penalty, or drop the rule? — **DECIDED**

> ## ✅ DECIDED — option (a), HARD SKIP, US districts only.
>
> **Confirmed by Brent, 2026-08-11**, asked and answered directly. This is not a
> pending question and the options below are not live. **Do not reopen it as a
> supply lever.**
>
> **Already implemented and verified.** Patch 8 states the rule; Patch 52 wired
> `AUTHOR_LOCATION` in so it decides on the country code rather than model
> inference. `docs/geography_audit_bounded_2026-08-06.md` measured it across 200
> rows straddling Patch 52: **0 false positives in 53 non-US auto-skips**, near-
> zero eligible-tier leakage, and the state-code collision hypothesis (`CO` as
> Colorado vs Colombia) killed by reading `src/author_profile.py:172-177` —
> `AUTHOR_LOCATION` is Apify's `location.parsed.countryCode` and nothing else, so
> a US author cannot arrive coded non-US.
>
> **Why this marker exists.** On 2026-08-11 a session hunting for lane A supply
> read this section, saw an unanswered question with three live options in a file
> whose whole purpose is "things Derek has not answered yet", and concluded the
> hard skip was an unratified production invention worth revisiting. It is not.
> The rule discards roughly half of all sourced posts, which makes it a permanent
> magnet for anyone looking for supply — so it is worth the space to say plainly
> that the trade is known, intended, and settled.
>
> **What remains true and is NOT an argument to reopen:** the rule still appears
> in no KB document, and the audit is a 200-row sample, not a census. Neither
> changes the decision.

The original question, kept for the record:

The non-US auto-skip (Patch 8) **appears in no KB document.** It has no source. It
fired on 2 of 10 reviewed rows, and the best-written post in the batch — Julie
Scali, almost certainly Australian — sailed past it at 64 because the model was
never given the author's country.

| Option | |
|---|---|
| **(a) Hard skip, US districts only** *(recommended)* | Matches the sourcing method's 50-state mandate map. We wire the country code in and the rule finally works |
| (b) Soft — score but cap below Engage | Keeps reach value without pipeline noise |
| (c) Drop it | A good post is a good post |

Either way we are supplying `AUTHOR_LOCATION` to the model, which the pipeline
already scrapes and stores but has never sent.

---

## Q7. Should "would a relationship with this person be valuable" come back?

`14.2` Factor 4 — **Relationship Value**: influence, expertise, network, strategic
fit. Worth 10 of the KB's 50 points. **Production deleted it**, and it is the only
factor in either model that asks whether the *person* is worth knowing rather than
whether the *post* is worth answering. Its absence is why an MPS insider scores the
same as an ed-tech vendor.

**Recommendation: not as a separate factor** — it duplicates F1 and it is the hardest
thing to judge from a scrape. Fold the intent into F1 instead, as "does this
person's audience contain our ICP." Worth 60 seconds to check he agrees.

---

## Parking lot — ours to derive once he answers, do not spend meeting time on

- Exact factor weights and threshold bands
- The ≥2,000 follower gate on F1 = 7 (a production invention, no KB basis)
- Whether `Monitor` becomes a "like" action or is collapsed into `Skip`
- The 400-char scoring cut (a cost/rescore decision that follows from Q1)
- Storing `F1_Reason` / `F2_Reason` so the next review is measurement, not inference

---

## Suggested running order — 15 minutes

1. **60 sec** — read the five KB confirmations, get a nod
2. **5 min** — Q1, the two posts. Let him talk; this is where the real answer lives
3. **3 min** — Q2, consultants
4. **2 min** — Q3, which document is canonical
5. **3 min** — Q4, what we log as a win
6. **2 min** — Q5–Q7 if time; otherwise send them as a written yes/no

**If he only answers one question, make it Q1.**
