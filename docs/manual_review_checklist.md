# Manual review checklist — while Stage 4 is paused

**Use this when `verifier_enabled = FALSE`.** With the automated verifier off,
you are the double-check. This is the list of what it was testing, ordered so
you spend your attention where nothing else is looking.

**Last synced:** 2026-07-30 · against `prompts/verifier_system.md` (verifier_v5)
and `src/mechanical_checks.py`.

---

## Before you start: how to record a decision

Write into **column Q (`Reviewer_Decision`)** of `Comment_Review_Queue`, one of
exactly two strings:

| Write | Not |
|---|---|
| `Approve` | `Approved`, `approve`, `APPROVE`, `Y`, `yes`, `✓` |
| `Reject` | `Rejected`, `reject`, `N`, `no`, `✗` |

**This is the one thing in this document that can cause silent, permanent data
loss, so it is first.** The comparison is case-sensitive after trimming
whitespace. A near-miss like `Approved` puts the row into the worst state
available:

- `verifier.read_pending()` and `generation._inflight_keys()` see a *non-blank*
  cell and treat the row as **decided** — so the verifier will never revisit it,
  even after you un-pause, and the regeneration guard stops protecting it;
- `queue_sync.py:139` and `poster.py:295` compare against the literal
  `"Approve"` / `"Reject"` and **refuse** it — so it never syncs and never posts.

The row is stranded permanently with no alert anywhere. Nothing scans for this.
A data-validation dropdown on column Q is the mitigation; until it exists, type
carefully.

`Reviewed_By` (column S) and `Reviewed_At` (column T) have **no consumers** —
grep confirms only the writer and the schema reference them. Filling them costs
nothing and preserves the audit trail the calibration process assumes; leaving
them blank changes no behaviour. `Reviewed_At` blank is collected into
`summary["missing_reviewed_at"]`, which `main.py` never reads, so it goes
nowhere either way.

### Why writing a decision matters beyond this row

`src/generation.py:172` and `:191` build the closer corpus **only** from rows
where `Reviewer_Decision == "Approve"`, over a rolling 30-day window. That
corpus is what the P57 scaffold census and the P59 family budget compare each
new comment against — and those two are *enforcing* checks, not reports.

So an unreviewed queue does not merely delay posting. It starves the two live
anti-monoculture guards, and they fail open. Material within about two weeks of
a full pause, fully unguarded at 30 days. **Reviewing and not recording is the
same as not reviewing**, as far as the pipeline is concerned.

---

## Part 1 — Already enforced in code. Skip these.

Every comment that reached the queue has already passed `check_comment`
(`src/mechanical_checks.py`), plus the closer-scaffold census and the
closer-family budget, inside the generation repair ladder. A comment failing any
of these was repaired or dropped before it ever became a queue row.

Do not re-check:

- Word count 20–150 · no exclamation points · at most two question marks
- No sentence over 30 words · at least one sentence of 8 words or fewer
- No literal "HuddleUp" mention
- `Worth <verb>ing…` as the closing sentence
- Closer-scaffold reuse against the last 30 days of approved comments
- Closer-family concentration (no family over ~40% of the batch; the in-ladder
  budget prevents it, and a post-batch audit reports any that slipped)

### …but four of these are narrower in code than in the rules

The code list is deliberately non-exhaustive (P43). These four are worth a
glance because the rule is broader than the check, so "it passed" means less
than it looks:

| Rule as written | What code actually catches |
|---|---|
| Sycophantic opener — "any variant" (Hard Rule 4) | Exactly five openers: `great`, `awesome`, `amazing`, `fantastic`, `love this`. **"Excellent post." passes.** |
| Banned vocabulary — ~20 table entries | 11 words. Not enforced: `automaticity`, `fidelity`, `diagnostic`, `variable`, `construct`, `assumptions`, `edge case`, `framework`. |
| No we/our company framing — "we help, our work, we partner, …" | `we`/`our` followed by one of six verbs. **"our work with districts" passes.** |
| Never use "model" | Bare `\bmodel\b`, with no mirror exception and no compound handling — so it *over*-fires on "role model" while the vocabulary table's mirror rule does not reach it. |

Note the verifier prompt's own line 11 tells the verifier these were "enforced in
code … do not re-litigate those." For the eight vocabulary terms above that is
**not true**, which is why they appear here rather than in Part 1's skip list.

---

## Part 2 — Nothing catches these. You own them.

These are the verifier's eight tests. Code checks none of them; they are
meaning-level judgments, which is why they were given to a model rather than a
regex. With Stage 4 off, they are yours.

Work in order. The first three kill the most comments.

### 1. Pitch guard — substance, not strings *(P51)*
Does any sentence sound like **a company selling** rather than a sharp peer
naming a real problem?

- Fails: "We help districts make implementation visible."
- Passes: "What's missing is a system for making implementation visible."

The implementation-gap / visibility / sustainability *topic* is wanted. The
violation is the selling voice, any first-person company framing, or any nudge
toward a product, service, or meeting. Families 5 and 8 approach this territory
deliberately and that is licensed — having a thesis is allowed, selling is not.

**Reject if:** it names HuddleUp, pitches anything, or uses "we/our" as a
company. Remember the code regex only catches six verb constructions, so the
rest of this is entirely on you.

### 2. The five-part Hormozi test *(P52)*
Approve **only if all five hold:**

- [ ] (a) finds a real underlying problem
- [ ] (b) adds a tension the author likely had not named
- [ ] (c) would make the author *reconsider* something, not just feel agreed with
- [ ] (d) does not pitch
- [ ] (e) opens the conversation rather than closing it

A comment that agrees, restates, or compliments without (a)–(c) is a **Reject
even if every word is plain**. This is the test that catches the pleasant,
well-formed, empty comment — the most common failure mode and the one mechanical
checks are structurally blind to.

### 3. Closers — the governing test *(P59, decisive)*
**Can the author answer this entirely from inside the conventional paradigm
their own post already describes?** If yes → **Reject**.

Derek's reasoning: authors will answer *"give people time, let them share
practices, build a culture of learning"* — true, and insufficient, because they
are imagining better prompts and more meetings.

Related, still binding: **if you can predict how the author would answer, it is a
gotcha wearing a question mark** → Reject.

**A closer that asks nothing is CORRECT, not a defect.** Statement closers are
common by design. Do not reject a comment for ending without a question, and do
not reject it under 2(e) merely for being a statement. Judge whether the
diagnosis is sharp and true, not whether it has a question mark.

**Reject a closer that:**
- can be answered from inside the author's existing paradigm, or whose answer you
  can predict;
- is a leading binary where one branch is transparently the failure state
  ("Are you watching X, or trusting Y?");
- opens by directing the reader to picture a scene ("Walk into…", "Picture…",
  "Imagine…");
- instructs the reader, the author, or "the room" what to go track, ask, or
  measure;
- is a generic question that could sit under any other post unchanged.

**The know-it-all line:** does the sentence **diagnose a condition, or issue a
task?** Diagnosis passes; tasks fail.
- Legal (system): "Most of our collaboration disappears the moment the meeting ends."
- Reject (person): "Worth asking the room what they'll actually track afterward."

**The inert-verdict line, which is the subtle one.** A family-3 diagnosis must
**re-categorise** the problem — hand the reader a different name for what they
are looking at. A statement that merely asserts which part is hardest, without
offering a new frame, is inert. Derek rejected *"That visibility is the hard
part, not the training day"* himself on 2026-07-20 for exactly this. Both are
statements; only one is doing work.

### 4. Say-it-out-loud, anchored *(P35.4)*
For each sentence: is it closer to the FAIL anchors or the PASS anchors?

- **FAIL:** "…so AAE speakers get treated as an edge case instead of a starting point."
- **PASS:** "So kids who speak AAE get treated like exceptions when they should be a starting point."
- **FAIL:** "…sounds like a quote and works like a diagnostic… a byproduct of enough well-supported repeated reading."
- **PASS:** "Sight words stop being a list to memorize. They become what happens when kids meet a word enough times in text they can actually read."

Closer to a FAIL anchor anywhere → **Reject**, whatever the word list said.

Underlying question: would Derek say this sentence **out loud, to a colleague, in
a hallway between conference sessions?** Researcher register is a Reject —
including unlisted offenders in the "orthographic mapping" / "instructional
coherence" / "operationalize" family.

**Exception:** a technical term is fine when the comment is plainly mirroring the
author's own working vocabulary. Mirroring licenses the *term*, not a jargon-dense
sentence around it.

### 5. Teacher-uniformity boundary *(P40 + P49)*
- **Always legal** — uniformity claims about systems, schedules, sequences,
  structures, incentives: *"The master schedule treats every minute alike."*
- **Always illegal** — any claim that teachers, students or classrooms are
  uniform or interchangeable, in any wording: *"What works in one room works in
  the next."*
- **Legal:** generalizations about beliefs or assumptions when the comment's
  point is that the assumption is wrong.
- **Illegal:** the same generalization when it flattens practice.

Final check: **would a teacher reading this feel her classroom was flattened?**

### 6. Opener structure *(P39/P47)*
**Reject:** subject-dropped openers as a first full sentence ("Curious whether…",
"Wondering if…", "Would love to hear…"), stacked fronted phrases, or a single
fronted phrase over five words.

**Fine:** one short fronted phrase, a single-word adverb, an imperative, a
question, a gerund-subject.

Punch fragments are fine **in the final-line closer slot only**. A warm
acknowledgment fragment is fine **as the first line of a milestone comment only**.

### 7. Milestone comments *(P30 + P53)*
If the comment responds to an announcement or a proud moment:

- [ ] opens warm — one short line
- [ ] never leads with edge
- [ ] its forward-looking line is a genuine, **arguable** claim someone could
      push back on

**Filler closers are a Reject:** "Will give it a listen," "Enjoy the year ahead,"
"Hope it goes well," "Excited to see where this goes," or any closer whose entire
content is a well-wish, a plan to consume the content, or your own interest.

### 8. Run-level reads — read the batch side by side
Do this **once per batch, after the per-comment passes.**

A shared underlying **construction** is NOT a defect. Several comments may open
by naming something good, pivot to a systemic problem, and close on a question —
that is the intended house pattern. Do not reject for it.

**Reject only near-identical WORDING:** the same phrases, sentence templates or
transitions repeated across comments. The test: read them side by side — *would
it be obvious they are scripted, the same words over and over?* If no, approve
them even when the shared shape is visible to an observant eye.

Also: a comment that could be **swapped onto another post unchanged** is a
Reject. Hooks cap at 2× per run.

#### 8a. The reused frame — the one nothing else can catch
**Read this batch-level pass carefully; it is the highest-value thing on this
list.** A diagnosis can reframe correctly, be true, be specific — and still be
the same *sentence frame* as another comment with the nouns swapped:

> "That feels less like a **training** problem and more like an **implementation** one"
> "That reads less like a **coaching** problem and more like a **visibility** one"

Those are one template. **Six shipped in a single batch on 2026-07-26.**

When a closer reads as a fill-in-the-blank frame rather than a sentence written
for *this* post, Reject it on repetition grounds even though it is individually
good.

Why this one is yours specifically: `check_semantic_novelty` exists in code for
exactly this defect, but `SEMANTIC_CHECK_ENFORCING = False` — it is **report-only**
on purpose while its 0.60 threshold is calibrated. It flags into Run_Log notes as
`P60 TEMPLATE FLAGS (report-only)` and blocks nothing. Read those flags; they are
a hint, not a verdict, and they miss paraphrases.

---

## A known contradiction in the source you are replacing

`prompts/verifier_system.md:78` uses this as a **PASS anchor**:

> "That feels less like a training/learning problem and more like an
> organizational implementation problem."

`:84`, six lines later, names that **same frame** a template to Reject on
repetition grounds. Both statements are in the prompt that decided every comment
in the current queue.

For your purposes the resolution is: **the frame was fine the first time and is
a Reject every time after.** Judge it as an instance, not as a specimen — one
such diagnosis in a batch is the intended move; the second one is the template.

This contradiction is recorded in `docs/comment_defect_register.md` and is
scheduled for repair in the verifier prompt.

---

## Exit criterion

Un-pausing is safe when the verifier's eight tests above are trusted again — not
when the queue is merely empty. The concrete gates:

1. The `verifier_system.md:78`/`:84` anchor contradiction is resolved and the
   prompt recalibrated against the 18-row baseline.
2. Generator/verifier parity closed — four of these eight tests currently appear
   nowhere in the generation prompt's salient hard-rules block, which is why the
   verifier has been the *first* place they are stated rather than the second.
3. A walk of this checklist against already-decided rows reproduces their
   recorded verdicts.

Until then, Stage 4 stays off and the decision in column Q is yours.
