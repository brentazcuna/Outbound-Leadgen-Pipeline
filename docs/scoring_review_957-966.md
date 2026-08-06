# Scoring review — Scored Posts rows 957–966

**Reviewed:** 2026-08-02 · **Scoring rubric:** `HuddleUp_Claude_Scoring_Prompt_v7_patched54.md`
· **Reviewer:** Brent's session · **For:** Derek, 2026-08-03

Derek's brief: *"go through 10 names/posts and ask yourself if the model is acting
the way we want it to act… and if not, what would you suggest changing? (or what
questions would you want to ask me, as the founder, to consider changing it)."*

## Scope — read this before reacting

These ten rows are **scoring** decisions, not comment decisions. Different model,
different rubric (`v7_patched54`), different stage. **None of the 2026-08-02 work
(P70 mirror exception, P71 advisory verifier, P72 patch-log strip) touches any of
it.** Every finding below is upstream of the comment rubric and wants its own
patch line, not a fold-in.

Nothing here changes live config. `generation_enabled` is still `FALSE` and
`daily_post_cap` is still `0`.

---

## The verdicts

| | Row | Author | Score | ACTION | Verdict |
|---|---|---|---|---|---|
| ✅ | 962 | Dr. Talia R. Cotton | 23 | Skip | Right, right reason |
| ✅ | 963 | Charity Ameh | 0 | Skip (Patch 8) | Right, right reason |
| ✅ | 965 | Maude Bernier | 0 | Skip (Patch 51) | Right, right reason |
| ⚠️ | 957 | Adrian Von Wrede-Jervis | 0 | Skip (Patch 8) | Right answer, rule not actually satisfied |
| ⚠️ | 958 | Tara Johnson | 0 | Skip | Right answer, invented rule |
| ⚠️ | 960 | Jeanne Schopf | 58 | Usually Engage | Right answer, substance scored on someone else's writing |
| ❌ | 959 | Dr. Gwendolyn Lavert | 64 | Usually Engage | Scored on the half of an ad that isn't the ad |
| ❌ | 964 | Julie Scali | 64 | Usually Engage | Geography rule was unevaluable |
| ❌ | 966 | Malia Hollowell | 64 | Usually Engage | Scored on the half of an ad that isn't the ad |
| ❓ | 961 | Chelsea Malacara | 21 | Skip | Rubric applied correctly; the business call is Derek's |

3 clean · 3 right-for-the-wrong-reason · 3 wrong · 1 founder question.

**The ⚠️ column is the one that matters more than the ❌ column.** A wrong answer
gets noticed. An answer that is right because the model reached past the rule
will flip the next time the wind changes, and nothing will flag it.

---

## What is actually going on

Three mechanisms explain nine of the ten rows. Two are code defects. One is a
deliberate, documented trade-off whose cost is now measurable.

### A. The scorer reads the first 400 characters of the post

`src/apify_client.py:354` — `scoring = full if len(full) <= 400 else full[:400] + "[...]"`
`src/scoring.py:117` — `"POST_TEXT": r["POST_TEXT_SCORING"]`

This is deliberate and documented (`rubrics/field_map.md:39` — *"exists only to
protect scoring-context budget"*). It is **not** the gist bug that document was
written to prevent; that one is fixed and the sheet correctly holds full text.
What has never been measured is what the 400-char cut costs the scoring itself.

**F3 (substance, /10) and F4 (problem signal, /20) — 30 of 80 points — are
decided on an excerpt.** LinkedIn's standard shape is hook → problem → pitch.
400 characters reliably captures the hook and the problem, and reliably misses
the pitch. Measured on these ten rows:

| Row | Total post | What sits past char 400 | Char |
|---|---|---|---|
| 966 Hollowell | 917 | "Our Quick Start for Administrators training…" + `lnkd.in` link | 600 / 827 |
| 959 Lavert | 1,055 | "…how the Retention Brain AI Framework fixes it" | 1,001 |
| 960 Schopf | 1,261 | her own commentary — everything before it is a summary of someone else's article | 1,040 |
| 964 Scali | 865+ | the first non-US spelling ("recognise") | 712 |

So rows 959 and 966 scored **F4 = 20, "HU angle is immediate"** on posts whose
second half is an advertisement. The model did not overlook the pitch. **It could
not see it.** Row 960 scored **F3 = 7 for substance** on an article abstract the
author did not write — her two sentences of actual commentary are at char 1,040.

**Suggested change:** raise the scoring cut to the full post (or ≥1,500 chars)
and re-measure. Caveat stated plainly: this moves scores on essentially every
row, so it is a rescore, not a patch — it needs a cost estimate and its own
before/after run, and it should not ride along with anything else.

### B. The scorer is asked to judge geography without being given the country

- `src/apify_client.py:361` scrapes `author.location.parsed.countryCode` → `AUTHOR_LOCATION`
- `rubrics/field_map.md:25` documents it as a **rubric input field**
- `src/scoring.py:209` writes it to the sheet, column G
- `src/scoring.py:107-122` (`_post_block`) **does not send it to the model**, and
  the rubric's own Input format list (Part 1) does not mention it

Patch 8 — *"Author/org is based outside the US AND the post shows no engagement
with US K–12 districts"* — was the most-used auto-skip in this batch, firing on 2
of 10. It is currently decided on spelling and topic vibes.

The consequence is visible inside a single batch. Row 957 (Adrian Von
Wrede-Jervis) was skipped as a "Non-US author" on an IB-curriculum topic and a
headline reading only "Passionate about education" — no location evidence at all.
Row 964 (Julie Scali, "Founder of Literacy Impact") uses non-US spelling and the
term-based school calendar, names no US district, state mandate, or US
initiative — and scored **64, the joint-highest in the batch**. The same rule,
two opposite evidence bars, one batch.

Whether Julie Scali is in fact non-US is a question this pipeline **stores the
answer to and never asks**. Her country code is sitting in column G of the sheet.

**Suggested change** (cheap, testable, no rescore of content factors):
1. Add `AUTHOR_LOCATION` to `_post_block`.
2. Rewrite Patch 8 to key on the country code rather than on inference.
3. **State the default explicitly, and make it fail-open**: blank or missing
   country code → do **not** auto-skip; score normally and set
   `ICP_Unverified = Yes` so the doubt travels forward instead of silently
   deciding. The rubric currently states no default for ambiguous geography,
   which is why the model invented two different ones.

Because the column is already populated, this can be audited backwards across
every row already scored.

### C. The pipeline discards 37 of the 38 reasoning fields the rubric asks for

**Fixed 2026-08-06 for F1/F2** — see the update at the end of this section.
At the time of this review, `src/core.py:19-26` — `SCORED_POSTS_COLUMNS`
contained `F4_Reason` and **no other reason field**. `F1_Reason`,
`F2_Reason`, `F3_Reason` and `F5_Reason` were produced by the model on every
call and dropped at write.

Counted in the scoring rubric:

| Field | Times the rubric instructs the model to record reasoning there | Stored? |
|---|---|---|
| `F1_Reason` | 23 | ✗ |
| `F3_Reason` | 8 | ✗ |
| `F5_Reason` | 5 | ✗ |
| `F2_Reason` | 1 | ✗ |
| `F4_Reason` | 1 | ✓ |

Every patch exception — 21, 28, 30, 35, 36, 39, 42, 43, 44, 47, 48, 49 — ends
"note it in `F1_Reason`." None of those notes has ever been readable by anyone.

It is worse in the two places where **code overrides the model**:
`src/scoring.py:146` appends the Patch 41 arithmetic correction to `F1_Reason`,
and `:149` appends the Patch 30 ICP downgrade note to `F1_Reason`. Both audit
trails are written into a field that is thrown away one function later.

The practical effect on Derek's exact question: for F1 and F2 — where the whole
ICP decision lives — *"is the model acting the way we want"* is currently
**unanswerable**. This review had to infer every F1 tier from the number alone.

**Suggested change:** add `F1_Reason` and `F2_Reason` to `SCORED_POSTS_COLUMNS`.
Not all five — F3 and F5 are close to mechanical. **Appended at the end of the
schema, never inserted mid-schema** (that is what silently broke the probe tab at
P67).

**Update, 2026-08-06:** done. `SCORED_POSTS_COLUMNS` grew from 24 columns
(A-X) to 26 (A-Z) with `F1_Reason`/`F2_Reason` appended at the end, and
`scoring.py`'s `assemble_row` now copies both into the row dict, so the
Patch 41/30 and band-mismatch override notices described above reach the
sheet instead of being dropped. `F3_Reason` and `F5_Reason` remain unstored.

---

## The finding Derek should actually see

**Every post this batch chose to engage was written by a competitor.**

| Row | Author | F1 | What they sell |
|---|---|---|---|
| 959 | Dr. Gwendolyn Lavert | 4 | the Retention Brain AI Framework |
| 960 | Jeanne Schopf | 7 | Pathways Towards Literacy — K-12 PD, coaching, MTSS |
| 964 | Julie Scali | 4 | Literacy Impact — literacy improvement consulting |
| 966 | Malia Hollowell | 4 | Quick Start for Administrators — PD & curriculum |

All four sell professional development on literacy implementation to schools.
That is HU's product. **F1 = 20 (district leader) and F1 = 14 (ISD/RESA) did not
occur once in ten rows.**

Meanwhile the one person in the batch who demonstrably works inside a US public
district — **Chelsea Malacara, Milwaukee Public Schools**, writing about getting
curriculum-implementation support into board policy — scored **F1 = 4, the same
tier as an ed-tech vendor**, because F1 is assigned from the headline and her
headline is an Octavia Butler quote. Total 21, Skip.

This is not a bug in any single rule. It is what the rubric optimises for. F2
(topic) + F4 (problem signal) are 40 of 80 points, and the people who write the
most on-topic, best-framed literacy-problem posts on LinkedIn are the people who
sell literacy solutions for a living. F1 is worth 20 and, for the population the
scrape actually returns, caps at 4.

It also explains the number that first looked like a coincidence. **Three of ten
rows scored exactly 64** — `4 + 20 + 10 + 20 + 10`. That is not the scorer
discriminating between them; it is the scorer maxing every content factor and
being held down only by the author tier. 64 is the `Engage` floor, and Patch 30
then downgrades to `Usually Engage` because ICP is unverified. **The pipeline's
modal output is "a vendor's post, content-perfect, author unverified."**

---

## Does the model understand the goal?

Yes — precisely. **The goal it was given is not the goal Derek has been describing.**

The entire objective statement is one sentence, line 12 of the scoring prompt:

> *"…identify which ones are worth engaging with **to build HU's brand presence in
> the Science of Reading and MTSS implementation community.**"*

Under that objective, every one of the four engagement choices is **right**.
Consultants, vendors and authors *are* the SoR/MTSS implementation community —
they are the people generating the conversation. Commenting there is exactly what
"build brand presence in the community" means. The model is not drifting. It is
hitting the target it was handed.

### The evidence that it is genuinely reasoning, not keyword-matching

Row 962 is the cleanest test we have. Talia Cotton's post says, verbatim, *"My work
connects **literacy**, instructional design, AI in education, professional
learning…"* — the keyword is right there. **A keyword matcher scores that F2 = 20.
The model scored it 6**, correctly judging that a bio listing literacy among
credentials is not a post about literacy.

Two more:

- Row 960 distinguished CLEAR from IMPLIED on a real judgment — *"A real gap is
  present (WIDA not addressing foundational reading skills for ELs) but not the
  central focus."* That is the Patch 13 one-sentence-of-setup test applied as
  designed, not a phrase lookup.
- Row 961 reasoned about what a comment would *feel like*: *"a HU comment would only
  be generic praise on an unrelated topic."*

**The two ⚠️ rows are evidence FOR understanding, not against it.** On 957 and 958
the model reached the right business answer — both posts are useless to HU — and
had to stretch a rule to express it (asserting "non-US author" with no location
field; inventing a "personal reflection" category). That is goal-understanding
running ahead of the rules that encode it. The rules are lagging the model's
judgment, not the other way round.

### What the prompt never tells it

Four things a human doing this job would need, and none of them are stated anywhere
in 757 lines:

1. **What HU sells.** "A professional development company in the K–12 public school
   literacy space" is the whole description. `F4`'s test — *"a comment connecting
   **HU's work** to the post's challenge"* — asks the model to reason about a
   product it has never been told the shape of.
2. **Who the buyer is.** The F1 tier table *implies* it (districts score 20) but
   never says "these are the people we want to sell to." F1 reads as a prestige
   ladder, not a buyer ladder.
3. **What a good comment achieves.** Reply from the author? Visibility to their
   audience? Inbound DMs? Nothing says. So "worth engaging with" is underdetermined,
   and the model resolves it toward the one thing it *was* told: brand presence.
4. **Whether competitors count as the community.** Never addressed — and it is the
   pivotal case.

### The structural consequence

**F1 and F4 encode two different goals and nothing reconciles them.**

| | Asks | Points |
|---|---|---|
| F1 | *is this a good **person***? — a buyer ladder | 20 |
| F2 + F3 + F4 | *is this a good **conversation***? — a commentability ladder | 50 |

50 of 80 points measure whether Derek can say something useful. 20 measure whether
it is worth saying to *this person*. The brand-presence goal justifies that split.
A pipeline goal would invert it.

The rubric already knows the two axes are different — Patch 43 defends F1 against
topic contamination in as many words: *"an author with real academic standing whose
current business is exam prep… is still a vendor **for ICP purposes**. Do not let a
post's topic relevance (Factor 2)… pull this tier higher."* So it prevents a vendor
being **misclassified**. It never prevents a vendor being **engaged** — a vendor
with a perfect post still reaches 64. That is coherent only under the brand-presence
goal, and it is where the ten rows landed.

### What this means for fixing it

The fix is not another patch. **It is writing the goal down.** A short PURPOSE
section at the top of the scoring prompt stating what HU sells, who the buyer is,
what a successful comment achieves, and explicitly how to treat competitors — after
which the F1/F2/F4 weights *follow* from it instead of being argued one tier at a
time, which is what patches 9–14, 25, 33, 40, 43, 44 and 51 have all been doing.

*Note on P61:* the comment-side rule against worked positive examples is deliberately
not applied here. It was measured on generation, where the model reproduces text it
was shown; a scorer emits numbers, so examples cannot become templates the same way.
The scoring prompt already carries positive examples (Patch 14) and they are working.

---

## Questions for Derek

**1. Are competitors a target, or an accident?** They are currently the majority
of what we engage. Two coherent readings, and they want opposite rubric changes,
so this one gates the others:
- *Deliberate* — this is where the SoR conversation happens, and commenting there
  puts Derek in front of **their** audience of district people, which is cheaper
  reach than finding district people directly. If so, stop treating F1 = 4 as a
  penalty and say so in the rubric.
- *Accidental* — we want buyers, and we are spending Derek's voice boosting
  rivals' lead-gen posts. Row 966 ends with a link to a competing product; a
  thoughtful comment from Derek measurably increases that post's reach.

**2. What is the least on-topic post you would still comment on, for the right
person?** If we want F1 = 20 authors, the rubric has to be able to engage them on
posts that are not perfectly on-topic. Chelsea Malacara's post scored 21/Skip.
Would you comment on it? If **yes**, F1 needs more weight or a floor rule ("a
verified district leader never scores below Monitor"). If **no**, the rubric is
right and the real problem is upstream — the scrape is not finding district
leaders, and no scoring change fixes that.

**3. Should a post that ends in a sales pitch be engageable at all?** Patch 51
auto-skips hiring posts, reasoning that "a comment is either noise to them or
looks like HU chasing their budget." The identical logic applies to a
competitor's ad and we never generalised it. (Note we cannot even detect one
today — see A.)

**4. Non-US: hard exclusion or soft?** Patch 8 reads as a hard skip. Row 964 is
the single best-argued piece of writing in the ten and says almost exactly what
HU says. If she is Australian, do we want that skipped, or is a non-US,
high-content post worth engaging for reach even at zero pipeline value?

**5. (small) Row 960 scored F1 = 7**, which per the consultant gate requires
≥2,000 followers *and* "posts drive real discussion" — all four criteria. Worth
spot-checking that the follower count was actually present in the input, or is
7-vs-4 not worth the check?

---

## Suggested sequencing

1. **B and C first.** Cheap, no rescore, and they make the next review readable
   instead of inferential. Do these regardless of how Q1 lands.
2. **A next**, as its own change with a cost estimate and a before/after run,
   because it moves every score.
3. **Nothing touching F1 weights until Q1 is answered.** Every plausible F1
   change is the opposite change depending on the answer.

## Explicitly not proposed here

- No change to `comment_rubric_v1_20.md` or to the generation, repair, or
  verifier prompts. This is all upstream of them.
- No rescore of existing rows.
- No config change. `generation_enabled = FALSE`, `daily_post_cap = 0`, unchanged.
