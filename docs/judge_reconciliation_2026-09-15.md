# Judge reconciliation: operator verdict vs quality_judge, adjudicated (#319)

The `quality_judge` re-score (branch `fix/judge-undeclared-effort`, 0 undeclared,
4/4 scored) put Derek/Brent's ideals **no higher** than the pipeline drafts
(mean delta 0.00, one inversion). Rather than ship that back to Derek as an open
question, this reconciles the judge's verdict against the operators' OWN verdicts
(Engagement Log cols K/M) pair by pair, and I adjudicate each — the ground truth
is in hand, so a 4-pair reconciliation does not need the model.

## Per-pair

### Dawn (L-0195) — judge: ideal 2, draft 2 (tie)
- **Operator:** the closer "should explicitly tie back to the author's goal/words, not a standard HU implementation question." Ideal closes on HER concept (teacher efficacy).
- **Judge:** dinged the draft for the took-vs-reverted frame + verdict-opener (correct); dinged the ideal for the P113 name-vocative and for "pivoting to a generic PD/implementation-gap thesis the post never raised — its point was teacher CONTENT KNOWLEDGE, not post-training transfer."
- **My read:** the judge has a **real point the operator missed** — Dawn's post argues *invest in teacher knowledge*, and BOTH comments (ideal included) pivot to the house implementation/efficacy thesis. The ideal is anchored to her word ("efficacy") but arguably still steers to our destination (P102). The vocative ding is a **post-hoc false positive** (rule postdates the ideal). Net: a genuine tie is defensible; the ideal is not clearly better here.

### Stephanie (L-0196) — judge: ideal 3, draft 3 (tie)
- **Operator:** rejected the draft as "know-it-all — I know the problem, here let me tell you about it. Not respecting the author, not building on her idea, not curious." Ideal = affirm + build + curious.
- **Judge:** dinged the draft for the verdict-opener + "sitting with" tell; dinged the ideal for the vocative + "lightly imports the visibility/peer-sharing house thesis."
- **My read:** the operator's objection (the draft's know-it-all *stance*) is **stronger than the judge scored it** — the draft's whole middle ("the usual fix is X… nobody notices…") is the lecture the operator flagged, which should outweigh the ideal's vocative nit. The judge scored the *tells* but under-weighted the *stance*. **Ideal should be > draft; the judge tied it.**

### Bjorn (L-0198) — judge: ideal 4, draft 2 (ideal > draft) ✓
- **Operator:** rejected the draft for "correcting him ('I'd push on the frame') — the know-it-all move." Ideal keeps his "more time" true, adds a layer, closes on his phrase.
- **Judge:** "explicitly corrects the author (I'd push on the frame)… the exact know-it-all move Hard Rule 19 forbids" — **verbatim agreement with the operator.**
- **My read:** full agreement. When the defect is a clean, namable stance violation, the judge nails it.

### Kristen (L-0199) — judge: ideal 2, draft 4 (draft > ideal) ✗ INVERSION
- **Operator:** rejected the draft — "telling her what's wrong, eager to show all we know; the consultant doesn't even want to be in every building — that's not her goal." Ideal builds off the library and asks what she's HEARING (echoing how she opened).
- **Judge:** praised the draft — "solidly executed affirm-then-extend, genuine VP1-style layer, no pitch" — noting only that the closer "leans toward diagnosing a gap… consultant framing slightly imported." Dinged the ideal for the vocative + "a gap-probing question that imports collective-learning as something the author missed."
- **My read:** **the judge is wrong and the operator is right.** The draft *projects a goal she explicitly disclaimed* ("can't be in every building") — a P104 projected-problem violation the operator correctly treats as fatal, and which the judge waved off as "slightly imported" while awarding 4. And the judge **misread** the ideal's "are you hearing much about that" — an author-deferential question (asks her experience, echoes her own framing) — as "gap-probing." This is the decisive miss.

## Diagnosis (the systematic gap)

Agreement with the operator's ordering: **1 clean hit (Bjorn), 2 ties that should lean ideal (Stephanie, arguably Dawn), 1 inversion (Kristen).** The misses are not random:

1. **The judge under-weights P104 — projecting a problem/goal the author disclaimed** — the single defect the operators treat as fatal. It scored Kristen's disclaimed-goal draft a 4. This is the pipeline's #1 quality defect and the judge is least sensitive to exactly it.
2. **The judge conflates an author-deferential closing question with a gap-probing one.** "What are you hearing?" (defers to her) scored like "here's the gap you missed." It reads the *shape* (a question about a gap-adjacent topic), not the *direction* (P108/P115: whose knowledge the answer draws on).
3. **The judge over-weights letter/formatting rules that postdate or mis-fire on the ideals** — the P113 name-vocative (added Sept 3, after these Aug ideals) dinged 3 of 4 ideals; "efficacy" was flagged as banned register when it is Dawn's own domain term (a mirror use). These are false or unfair dings that depress the ideals specifically.
4. **Where the defect is a clean, namable stance violation (Bjorn's "push on the frame"), the judge is excellent.** Its *rationales* are consistently sharp; its *scoring weights* are wrong.

## What this implies

- **The judge's rationale stream is usable now** as a report-only diagnostic (it names real defects accurately). Its **1–5 score is not** a usable quality metric until it (a) weights P104 stance defects above formatting nits and (b) distinguishes deferential from gap-probing closers.
- **The confounds are separable and mostly objective.** Dings #3 (post-hoc/false) can be removed by scoring against the period rubric and by treating domain terms as mirror uses; that alone lifts the ideals on Dawn/Stephanie/Kristen. The residual — #1/#2 — is the real calibration target.
- **For the generation work:** the operators' consistent value across all four is one thing — *affirm the author's own point and do not project a problem/goal they didn't raise.* That is P104, and it is the lever, upstream of the closer. `closer_anchor` would not have caught Kristen's draft (it anchors to her real "on-demand" point and still projects the disclaimed goal) — confirming closer_anchor is insufficient alone and P104 stance enforcement is the priority.

## Next (billed steps gated on approval)

1. **Period-rubric re-score** — score both sides against the rubric in force mid-Aug (reconstructable from git) + treat "efficacy" as a mirror term, to remove the objective confounds and isolate the real #1/#2 gap. One billed run.
2. **If #1/#2 persist**, the judge needs a calibration pass focused on P104 sensitivity and the deferential-vs-gap-probing distinction — but that edits the judge's behaviour and should be measured against a larger labeled set than n=4.
