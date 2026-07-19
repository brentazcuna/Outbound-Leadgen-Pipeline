# Patch anatomy: annotated examples from the pipeline's own history

Three house-standard patches and one instructive failure. Read these when
drafting a patch entry; match the standard, avoid the failure shape.

---

## Example 1 — Patch 46 (scoring rubric): the gold standard

Why it's the standard: every element of the house format is present and
load-bearing.

- **Triggering case named:** De'Shawn Washington's post at 67/`Engage`, plus
  Derek's exact calibration signal ("a little high... nothing I'd complain
  about yet" = fix the number, keep the tier).
- **Root cause is an interaction, and it says so:** Patches 43 and 45 were
  each individually correct; only their stack dropped the post into the
  round-down zone. The entry doesn't blame either patch — it names the
  composition problem (a 62 built from maxed content factors has no
  ambiguous variance, which is the only thing the round-down was for).
- **Rejected alternatives recorded:** lowering the Engage threshold (moves a
  global boundary), an F5 news-moment carve-out (reintroduces soft judgment).
  Two sentences each; enough to stop relitigation forever.
- **Blast radius verified, not asserted:** 87-post rescore; fires on 4, tier
  changes on 2; the Barbara Davidson promotion identified as the one true
  side effect and explicitly flagged with a revert condition ("if the
  Davidson post does not deserve Engage, this patch should be reverted");
  the two Patch-30-masked promotions documented so a future Patch 30 review
  isn't surprised.
- **Order of operations stated** (46 promotion first, then 30 downgrade),
  because two rules touching the same mapping without a stated order is a
  future bug.

## Example 2 — Patch 47 (scoring rubric): exception design against a proxy

The keyword "Academy" auto-skipped a teacher-training nonprofit. The patch
works because it names what the keyword list is a proxy FOR (author works at
a private K-12 school serving students) and designs the exception as an
evidence test against that proxy, not as a list extension:

- The obvious list fix ("add Nonprofit/501(c)(3) to the exception
  identifiers") is rejected in writing, with the reason: most genuine private
  schools are also nonprofits, so it un-skips the rule's core target.
- The exception **defaults closed**: ambiguous or absent evidence = the skip
  stands. It never infers a function the text doesn't state.
- Scope is **per post, not per author** — same author's enrollment ad still
  skips — because the auto-skip table was already per-post and the exception
  inherits that.
- Blast radius: 1 of 87 posts changes; every other keyword-bearing author is
  individually verified unchanged, including ones independently caught by
  the geography rule. The patch "only narrows the auto-skip, never extends
  it" — that sentence is the class-2 blast-radius claim, stated and checked.

## Example 3 — v1.6.2 (comment rubric) + v1.6 (project instructions):
## consolidating a rule checked in two places

The per-author cap was checked at comment-generation time (max 2/run) AND at
queue-write time (max 2 in-queue-or-posted), and a real batch exposed daylight
between the two counts. The fix pattern:

- **One rule, one place, checked earlier:** moved to scoring time as a
  per-calendar-week cap, decided before a row is ever eligible.
- **Both old checks deleted, with tombstones:** the rubric's Check 2 and Hard
  Rule 9 are struck through with pointers, and the escalation rule is removed
  with an instruction that seeing the condition again means the upstream
  check broke — the tombstone converts a silent regression into a named one.
- **Companion patches shipped together** across both documents, each patch
  log naming the other. A cross-document rule change without paired entries
  is half a patch.

## The failure — v1.5's territory ban (P41), reversed by v1.6 (P51)

What it teaches: a rule with no triggering case, sourced from caution rather
than evidence, banned the exact conceptual territory Derek wanted ("the
implementation-gap / visibility / sustainability territory is NOT banned —
it is the HU-aligned territory Derek wants"). Cost: a full rejected batch
("worse than v1.4"), a version reversal, and a WHY-v1.6-EXISTS section.

The tells, visible in advance:

1. No specific comment had been flagged for crossing the line P41 drew. The
   rule answered a hypothetical ("could a sales page use this headline"), not
   an observed failure.
2. It contradicted revealed preference already in evidence: Derek's own
   approved outputs used "implementation visible" nearly verbatim. When a
   draft rule bans something present in approved output, the rule is wrong
   until proven otherwise.
3. It conflicted structurally with an adjacent document: scoring F4 selects
   FOR the territory P41 excluded (8 of 14 posts in the verified batch). A
   Step 0 classification pass across documents would have surfaced the
   collision before shipping.

The surviving constraint (the pitch guard's three lines) is what the rule
should have been from the start: narrow, testable against the actual failure
mode (sounding like a company selling), and compatible with the approved
output. When in doubt between a broad topical ban and a narrow voice/behavior
test, the history says: narrow test.
