# ADR 0001 — Eligibility stays in `action_tier`; no eligibility module

- **Status:** accepted
- **Date:** 2026-08-13
- **Deciders:** Brent, walked through the `/grilling` decision tree
- **Supersedes:** nothing. First ADR in this repo.

## Context

Candidate 2 of the 2026-08-13 architecture review read:

> **Eligibility is stated five times in four modules and the statements
> disagree** (`Total_Score >= 45` is read by nothing downstream;
> `is_eligible(ACTION)` is the real gate). *Strong.*

An architecture review scoped to it recommended **giving eligibility its own
module**. That recommendation was wrong, and this ADR exists so the next
review does not make it again — because the surface evidence points that way
very convincingly.

**What the surface looks like.** Several statements of one word: **six**
readers of `action_tier.is_eligible` / `ELIGIBLE_ACTIONS` — `generation.py`,
`scoring.py` (twice), both keyword harnesses, and `calibrate_icp_proxy.py` —
and one prose block asserting the opposite in the imperative — `apify_client.py`, *"ELIGIBLE IS
`Total_Score >= 45`, COLUMN I. Not the ACTION label."* That block was the
documented method for a keyword study that was running at the time, and
nothing implemented it.

That reads like scattered ownership. It is not.

## Decision

**1. `action_tier.is_eligible(ACTION)` is the canonical definition of
eligibility.** It is what every gate already computes and what actually
decides supply. No call site changes.

**2. No eligibility module is created.** `action_tier` already owns the
question. A module wrapping `is_eligible` would be a pass-through: deleting it
moves complexity nowhere, so it fails the deletion test. The defect was never
scattered code — it was one prose surface asserting a rival definition with
nothing comparing the two.

**3. `Total_Score >= 45` is recorded as MEASURED EQUIVALENT, not rejected.**
It is `USUALLY_ENGAGE_MIN`, the threshold deciding which *tier* a Total plainly
earns; it is consumed inside `plain_tier` and read by no gate.

## Evidence

**THIS SECTION OWNS THIS MEASUREMENT [P97].** Several other surfaces restate
it. `surface_preflight.check_measurement_claims` holds every one of them to the
denominator stated below and requires each to cite this file, so **re-measuring
means editing here and letting the check find the copies** — run it, and it
names them. *No list of those files appears here on purpose:* a hand-maintained
list is the unchecked prose this patch exists to stop, and it would go stale the
first time someone added a copy.

Restating the number elsewhere is allowed and sometimes right — `scoring.py`
does it at the guard it describes, where a reader needs it in front of them.
Restating it with **no pointer back here** is what the check refuses.

**On CLAUDE.md's *"this file is not a place to restate a rule; link to where it
lives"*** — the precedent the candidate asked to be weighed first. That rule
governs **rules** on the four **model-facing** surfaces, where a restatement is
a second enforcement locus that can drift into contradicting the first. None of
these surfaces is model-facing, and a measurement is not a rule: restating it
enforces nothing, it can only misinform. So the precedent does not forbid these
copies — but its *reasoning* is exactly why they need an owner, and this check
is that rule's mechanism here rather than an exception to it.

Only the denominator is bound; the disagreement count is phrased too many ways
to parse, so if that changes, change it here and grep.

Measured 2026-08-13, Scored Posts columns I/J, **346 post-guard rows**
(2026-08-06 → 08-12 — the band-mismatch guard shipped 08-06):

| | |
|---|---|
| Eligible by `Total_Score >= 45` | 72 |
| Eligible by `is_eligible(ACTION)` | 73 |
| Agree | 72 |
| Disagree — `Total>=45`, ACTION-ineligible | **0** |
| Disagree — ACTION-eligible, `Total<45` | **1** — `(43, "Usually Engage")` |

**One row in 346** — 0.29% of rows, 1.4% of the eligible pool, against
`apify_client`'s own stated error bar of "~1 eligible post."

Two things follow. The band-mismatch guard **fully closed** the eleven-row
defect that motivated it (`scored_posts_review_2026-08-05.md`): zero rows now
disagree in that direction. And the single survivor sits inside
`TIEBREAKER_ZONES`, which that guard deliberately does not touch.

**THE COUNT IS SOLID; THE ATTRIBUTION OF THAT ONE ROW IS NOT, and the
distinction matters.** Eligibility-by-Total is a function of `Total_Score`
alone and eligibility-by-ACTION of `ACTION` alone, so **two columns are
complete for the count** — no third column can move either set. But *why* that
row disagrees was not established: a 43 labelled `Usually Engage` is equally
consistent with a Patch 34 round-up and with a model error the guard never
catches, because the guard only ever corrects **upward**. Distinguishing them
needs `ICP_Unverified` and the factor columns — see the standing rule *"never
adjudicate a band mismatch on two columns"*
(`docs/scored_posts_review_2026-08-05.md` §8), which a two-column scan once
violated to the tune of 21 false violations. **The decision rests on the
count, which is measured, not on the explanation, which is not.**

**Both definitions were nearly right. That is why neither being canonical went
unnoticed for so long** — no measurement ever diverged enough to force the
question.

## Consequences

- `CONTEXT.md` gains an **Eligibility** term, bound via P88's `member:` and
  `callable:` verbs to `action_tier.ELIGIBLE_ACTIONS` and `is_eligible`. The
  domain glossary is the canonical home; P88 already forces every term to carry
  a binding that resolves by importing the code.
- `apify_client.py`'s guidance becomes a **sentinel-delimited citation** and
  stops carrying an independent claim.
- `surface_preflight.check_eligibility_guidance` (P96) holds that region to
  citing the gate and asserting no numeric threshold. Scoped to the region, not
  the file or repo — `scoring.py` legitimately records "ELEVEN rows with
  Total >= 45" as history, and a repo-wide check would fire on true statements.
- `scoring.py`'s "the only threshold that decides anything" is corrected. Read
  as a claim about eligibility it was false, and it is the sentence
  `apify_client` cited to justify the rival definition.
- **Candidate C of the same review ("one seam for per-keyword yield") loses its
  motivation.** Its case was that the winning definition would have to change in
  two harnesses; both already compute the canonical one, so nothing changes.

## Rejected alternatives

1. **Create an eligibility module.** The review's own top recommendation.
   Rejected on the deletion test: it wraps one frozenset membership test and
   concentrates nothing.
2. **Two named concepts — "supply-eligible" vs "scored-eligible".** Genuinely
   tempting, because the two *do* answer different questions ("did this become
   a comment" vs "should it have"). Rejected on the measurement: a second name
   needs distinct signal, and 1 row in 346 is not distinct signal.
3. **Make `Total_Score >= 45` canonical** and change the five call sites.
   Rejected: it would change what production gates on, in favour of a
   definition currently read by nothing, to gain nothing measurable.
4. **A repo-wide check** forbidding numeric eligibility thresholds in prose.
   Rejected: it fires on `scoring.py`'s legitimate historical record, and the
   only ways to go green would be editing true statements or adding a
   `KNOWN_SURFACE_PROBLEMS` entry, which CLAUDE.md forbids.

## If you are reopening this

**No line numbers are cited anywhere in this ADR, deliberately.** The first
draft cited `scoring.py:581`; this patch's own diff pushed that call site to
600, so within one commit the ADR reproduced the exact defect it indicts
`apify_client` for (*"it cited `src/scoring.py:324` for a sentence that lives
at 388"*). Caught in review. A line number in prose is a claim with no owner —
name the file and the symbol.

**The reader count was also wrong at first**, and in the direction this ADR
warns about: it said five, and `calibrate_icp_proxy.py` is a sixth. Nothing
derives that number, so treat it as approximate — the load-bearing fact is that
every reader computes the SAME thing, not how many there are.

Reopen only on **new measurement**, not on re-reading the code — the code will
look scattered again, because several surfaces still mention eligibility. The number
that matters is the disagreement rate between `is_eligible(ACTION)` and
`Total_Score >= 45`. Recompute it (Scored Posts columns I/J, free, read-only)
before arguing from structure. If it is still ~1 in 346, nothing here has
changed.
