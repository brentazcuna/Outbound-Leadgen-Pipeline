# The GTM Knowledge Base vs the scoring rubric

**Read:** 2026-08-02 · **Source:** Drive → `GTM Knowledge Base`
(`1zBcmqfe07s8YQymEosjbRDCii_5204JA`) · **Compared against:**
`rubrics/HuddleUp_Claude_Scoring_Prompt_v7_patched54.md`

Third in the series. `scoring_review_957-966.md` is what the model did;
`scoring_mechanism_map.md` is how the stage works; this is **what it was supposed
to be doing**, from the source documents.

## What is in the KB

15 numbered sections. Read in full for this note:

| Doc | Modified | Why it matters here |
|---|---|---|
| `00 Foundations` | 2026-06-15 | what Huddle Up actually is |
| `02 ICP Playbooks` | 2026-06-15 | the four ICPs, by name |
| `14.1 Organic Engagement Philosophy` | 2026-06-15 | the goal of commenting |
| `14.2 Engagement Scoring Framework` | 2026-06-15 | **a complete scoring model, 0–50** |
| `14.3 ICP Signal Library` | 2026-06-15 | how to recognise an ICP |
| `Post_Quality_Screening_Criteria.md` v1.2 | 2026-06-22 | skip rules + canonical tiebreaker |

`09 Competitive & Positioning` **is an empty folder.** There is no competitor
definition anywhere in the KB. That is not an oversight to route around — it is
the answer to a question I asked in the review, and I asked it wrong.

---

## Four divergences, each checkable against a quoted line

### 1. The prompt has HU's category wrong

`00 Foundations 00.1`:

> *"Huddle Up combines elements of a **learning platform and a project management
> system** into a new model focused on implementation, collaboration, and
> organizational learning."*

Scoring prompt, line 12:

> *"Huddle Up Learning (HU), **a professional development company** in the K–12
> public school literacy space."*

A platform that makes implementation visible is not a PD company. This is the
single sentence F4's whole test hangs off — *"a comment connecting **HU's work** to
the post's challenge"* — so the model has been reasoning about the wrong product
on every call.

`00.4 Extension vs Replacement` names the systems HU strengthens rather than
competes with: *"Coaches, **Consultants**, PLCs, Professional Learning, Leadership
Teams, Strategic Planning Processes, Learning Management Systems."*

### 2. Consultants are ICP #2 of 4 — I called them competitors, and that was wrong

**Correction to `scoring_review_957-966.md`.** That document's central framing —
*"every post this batch chose to engage was written by a competitor"* — is wrong on
the facts. `02 ICP Playbooks` has four ICPs:

| KB | ICP | Rubric F1 |
|---|---|---|
| 02.1 | RESA / ISD / ESA Leaders | 14 |
| **02.2** | **Literacy Consultants** | **4 or 7** |
| 02.3 | Superintendents | 20 |
| 02.4 | Directors of Professional Learning | 20 |

`02.2` even lists *"Differentiation from competitors"* as one of the consultant's
**own** problems that HU helps with. HU is not their rival; HU is what they buy to
keep implementation alive between visits. Their desired next step is written down:
*"Design an implementation extension for an existing client initiative."*

So Lavert, Schopf, Scali and Hollowell are not a leak. **They are a named ICP,
scored at the bottom of the rubric's ladder.** The verdicts in the review still
stand — the pitch-invisibility defect on 959/966 is real either way — but the
strategic reading was backwards, and it changes what to fix.

**And the rubric merges two tiers the KB deliberately separates.** `14.2` Factor 1:

| KB 14.2 | Examples |
|---|---|
| **10 — Ideal ICP** | Superintendent, Literacy Director, Director of Professional Learning, RESA/ESA Leader, **Literacy Consultant**, School Improvement Leader |
| 5 — Adjacent | Principal, Instructional Coach, Department Leader |
| **0 — Little strategic alignment** | **Vendor**, Student, Unrelated industry |

The KB puts Literacy Consultant at the **top** and Vendor at **zero**. The
production rubric puts *"small-scope consultant, ed-tech vendor/seller, university
researcher…"* in **one F1 = 4 bucket**. It collapsed the KB's highest tier and its
zero tier into the same number.

That is the whole of the `apify_client.py:172-175` blocker — *"lane C (code 105,
for the ICP 02.2 consultants)… needs the F1=4 rubric question settled."* The KB
settles it.

### 3. The rubric forbids exactly what the KB prescribes

`14.3 ICP Signal Library`, core principle, first lines of the document:

> **"Look For Signals / Not Job Titles.** Job titles tell us who someone is.
> Signals tell us what they care about. **Signals are usually more useful than
> titles.**"

Scoring rubric, first of the six rules that apply throughout:

> *"Use `AUTHOR_HEADLINE` and `AUTHOR_CURRENT_COMPANY` to determine ICP fit.
> **Do not infer role from post text.**"*

The rubric hard-codes titles as the only ICP evidence and bans the post text. That
is the mechanism behind row 961: Chelsea Malacara's post says *"this district,"
"my team," "Milwaukee Board of School Directors," "Milwaukee Public Schools
District policy"* — four signals — and her headline is an Octavia Butler quote. She
scored **F1 = 4**, the vendor tier, because the rubric was not allowed to read any
of it.

`14.3` also supplies the signal vocabulary the rubric never got: Workshop
Follow-Through, Coaching Challenges, Impact Measurement, Scale, Limited Capacity,
Cross-District Learning, Learning Transfer — plus six **Universal Signals**
(Capacity, Implementation, Coaching, Learning, Culture, Evidence) that *"regardless
of ICP… should almost always attract attention."*

### 4. Production's stated goal is the one the KB names and rejects

`14.1 Organic Engagement Philosophy`:

> *"Do Not Comment To Be Seen. Comment To Add Value… **The goal is not visibility.
> The goal is contribution.**"*

`14.2` Success Metric:

> *"The purpose of engagement is not: **Views. Likes. Impressions.** The purpose
> is: Meaningful Conversations → Relationships → Meetings → Opportunities."*

Scoring prompt, line 12:

> *"…worth engaging with **to build HU's brand presence** in the Science of Reading
> and MTSS implementation community."*

Brand presence is a visibility objective. Both KB engagement docs rule it out in
as many words. **The answer to "does the model understand the goal" is now sharper:
it understands the goal it was given, and the goal it was given is the one the KB
explicitly says is not the goal.**

---

## The two scoring frameworks, side by side

| | KB 14.2 (0–50) | Production v7 (0–80) |
|---|---|---|
| ICP Fit | **10** — Consultant 10, Vendor 0 | **20** — Consultant 4, Vendor 4 |
| Problem Signal | 10 | folded into F4 (20) |
| Huddle Up Alignment | 10 | folded into F4 (20) |
| **Relationship Value** — *influence, expertise, network, strategic fit* | **10** | **absent** |
| Conversation Potential | 10 | ≈ F3 Substance (10) |
| Topic Relevance | absent | **F2 (20)** |
| Recency | absent | **F5 (10)** |

Two factors were invented in production (Topic Relevance + Recency = **30 of 80
points**) and one was deleted: **Relationship Value**, the only factor in either
model that asks whether this *person* is worth knowing rather than whether this
*post* is worth answering. That deletion is why the rubric cannot tell a
Milwaukee Public Schools insider from an ed-tech vendor.

**The action bands also lost an action.** KB 14.2: 40–50 High Priority · 30–39
Usually engage · 20–29 *"Situational — engage if relationship already exists"* ·
below 20 *"**Usually like and move on.**"* Its worked Example 2 ends *"Like.
Possibly congratulate. Move on."* Production's equivalent band is `Monitor`, which
`generation.py` never reads. **The low band was supposed to be a like, and the like
was never built** — which is the source of the "Monitor is decorative" finding in
the mechanism map.

---

## `Post_Quality_Screening_Criteria.md` — the rules that did survive, and two that didn't

Most of this document made it into the rubric intact: the 3-week window (§2 →
`Engage_Before`/Patch 50), hiring posts (§5 → Patch 51), personal announcements,
motivational platitudes, political content, stale posts. Good lineage.

**Two did not:**

- **§3 "What counts as a real post."** *"Only count original posts authored by the
  person"* — reposts and shares with no added commentary are a **skip**, and where
  commentary exists, *"evaluate the original commentary… not the reposted
  content."* Production has no such auto-skip, only a note under F3. Row 960 is the
  case: an article share whose author commentary is two sentences at char 1,040,
  scored F3 = 7 on the article's abstract. The KB rule and the 400-char cut fail in
  the same direction, together.
- **§1 "Spiral outward."** *"Check who else commented on that post — commenters are
  often posting their own related content… they become the next round of
  candidates."* Not implemented. The pipeline does topic search (§1 steps 1–2) and
  stops.

**And one rule in production has no KB basis at all: Patch 8, the non-US
auto-skip.** It appears in no KB document I read. It fired on 2 of the 10 reviewed
rows. US focus is *implied* by the sourcing method's 50-state mandate map, but the
hard skip is a rubric invention with no source.

### Correction to my own recommendation

I proposed that a blank country code should **fail open** — score normally with
`ICP_Unverified = Yes`. `Post_Quality_Screening_Criteria.md` §8 is the canonical
tiebreaker and it says the opposite:

> *"When in doubt and none of the above clearly applies: **default to skip, not
> comment**… This section, not individual judgment calls, is the canonical
> tiebreaker."*

**The KB should win.** And once `AUTHOR_LOCATION` is actually supplied to the model
(knob 2), a blank country becomes rare, so default-to-skip costs little. Revised
recommendation: supply the field, default to skip when it is genuinely absent, and
log it as an edge case per §8 rather than resolving it silently.

---

## What the KB settles, and what it does not

**Settled:**

- **Are consultants a target?** Yes — ICP 02.2, top tier of KB 14.2's ICP factor.
  My review's Q1 had a written answer the whole time. Lane C is unblocked.
- **The goal statement.** Meaningful conversations → relationships → meetings, not
  brand presence.
- **Titles vs signals.** Signals win. The rubric's rule is backwards.
- **Ambiguity default.** Skip, and log it.

**Not settled — still founder questions:**

- **Sales-pitch posts.** Neither `14.3`'s Lower-Value list (awards, announcements,
  celebrations, inspiration, quotes) nor §5's skip criteria mention a post that
  ends in an ad. Rows 959 and 966 remain open.
- **Non-US.** Nothing in the KB. Patch 8 needs a source or a decision.
- **The ≥2,000 follower gate** on F1 = 7. A production invention, no KB basis.

**Newly raised by the KB:**

- **Should Relationship Value come back?** It is 10 of the KB's 50 points and 0 of
  production's 80.
- **Should Recency be worth 10 points?** The KB has no recency factor. Its recency
  rule is a binary 3-week gate, which production already implements separately as
  `Engage_Before`. **F5 may be double-counting a rule that is already a hard gate.**
- **Is literacy-only right?** The KB's own workflow library covers Leadership
  Development, Coaching, PLC, Curriculum Adoption, Accreditation, Product Rollout,
  Sales, Executive Strategy and Healthcare Implementation. The scoring rubric is
  100% SoR/MTSS/literacy. Deliberate narrowing, or scope that never got revisited?

---

## The caveat that matters

**The KB is older than the rubric.** KB docs: 2026-06-15 to 06-22. Rubric
v7_patched51: last updated 2026-07-22, five weeks later, across 51 patches.

So every divergence above has two readings: the rubric drifted from the KB, or the
rubric **learned past** the KB and the KB is stale. I cannot tell which from the
documents, and I am not going to guess — several of these divergences look like
real learning (the F5 recency tiers are far more operational than the KB's binary
gate; the F1 exception notes encode cases the KB never anticipated).

What is certain is that **nothing in this repo records a decision to diverge.** No
patch entry cites a KB document it is overriding. The KB is cited in the code as a
source of truth as recently as the lane work (`apify_client.py:114-123`), which
means both artifacts are live and neither defers to the other.

That is the thing to settle first, and it is one sentence from Derek: **which
document wins when they disagree?** Every other change on the list gets easier once
that has an answer.
