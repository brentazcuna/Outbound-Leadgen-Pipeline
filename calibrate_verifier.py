"""RETIRED AT P71 (2026-08-02). DO NOT RUN THIS EXPECTING A MEANINGFUL RESULT.

Every row below encodes an expected Approve/Reject verdict against the tests
the verifier applied through v6. P71 removed seven of those eight tests from
prompts/verifier_system.md -- they were duplicates of rules already in
prompts/generation_system.md, and enforcing them twice meant killing fresh
comments over rules the generator owns -- and made the pass ADVISORY: it now
writes "Approve" for every comment unconditionally and returns a wording-reuse
flag rather than a decision. `verify_batch()` no longer returns a "decision"
key at all, so this harness cannot compare against what it was written to
compare against.

WHY RETIRE RATHER THAN REBUILD, stated so the reasoning is auditable and not
mistaken for neglect: calibration existed because the verifier could KILL a
comment, so an over-strict verifier silently destroyed good output and only a
known-answer set could detect it. Post-P71 that failure mode does not exist --
an over-strict advisory pass costs a note in Reviewer_Notes, not a comment.
The remaining risk is the opposite one (a too-permissive pass missing real
templating), and its consequence is a repetitive batch reaching the queue,
which B1's flag-rate trip catches at the batch level. That is a genuinely
smaller exposure than the one calibration was built for, and it is why no
replacement baseline ships with P71.

WHAT WOULD MAKE A REBUILD RIGHT: batches with KNOWN repetition (the P60
six-frame batch from 2026-07-26 is real, on record, and ideal) paired with
known-clean batches, scored on whether the flag fires -- not on per-comment
verdicts, which no longer exist. If Stage 4 is ever returned to kill-only,
this file must be rebuilt BEFORE that happens, not after.

The 18-row baseline (18/18, run `30181185754`, verifier_v5 / rubric v1.8) is
kept below as a historical record of what the kill-only verifier agreed with.
It is provenance, not a live invariant.

---

Verifier calibration: run the real Stage 4 verifier against a set of known-
decision comments and confirm it agrees. Two provenance classes, kept distinct:

  ROWS 1-5 (live-sourced). Confirmed live against the Comment_Review_Queue tab
  of the production sheet (spreadsheetId 1B7V9o1SWgZBNl8TsVLvcRPP4qlGW1WJ7auxOtsgT5Rg)
  on 2026-07-20: headers matched QUEUE_COLUMNS, Generated_Comment diffed
  character-for-character (identical, incl. whitespace), Queue_ID/Reviewer_Decision
  pulled directly (1-5; Approve, Approve, Approve, Approve, Reject). Queue_ID 5
  (Christie) is a deliberate inversion: the sheet Reject was a TEST rejection on a
  comment the reviewer called fine, so the correct verifier target is Approve.

  ROWS 6-9 (P55 closer cases, added 2026-07-21). The rows 1-5 baseline was set
  against verifier_v1 and does NOT exercise what P55 (rubric v1.6.3) changed:
  the closer standard. Four of the five close on verdicts; none tests the new
  Alex-question rule or the know-it-all Reject. Rows 6-9 close that gap.
    - 6, 7 are REAL sheet text from the 2026-07-20 batch (Queue_ID 30, 36) whose
      closers Derek quoted verbatim as bad ("That visibility is the hard part,
      not the training day." / "Worth asking the room what they'll actually track
      afterward."). Expected: Reject on the know-it-all closer (P55 rule 8).
    - 8, 9 are hand-authored to Derek's confirmed P55 FAIL/PASS calibration table
      (2026-07-21). NOT model output, NOT from the sheet. They close on genuine
      Alex questions. Expected: Approve. Row 9 pairs with row 7 (same Vega post,
      closer flipped) so the closer is isolated as the deciding factor.

Every row passes mechanical_checks.py, matching production: only comments that
clear the mechanical gate ever reach the verifier.

  KNOWN EXCEPTION 2, created deliberately by P60: row 7 is Derek's own banned
  closer, "Worth asking the room what they'll actually track afterward" -- REAL
  sheet text (Queue_ID 36) that the verifier is expected to Reject on the P55
  know-it-all guard. P60 made "Worth <verb>ing" in the closer slot a mechanical
  failure, so in production this comment now dies before the verifier ever sees
  it. The row is KEPT and NOT reworded: its value is that it is real, and it now
  tests the verifier as the second line of a defence-in-depth rather than the
  first. If the mechanical check is ever loosened, this row is what still stands
  behind it. Do not "fix" it by editing the text -- that would trade real ground
  truth for a passing invariant.

  KNOWN EXCEPTION 1, pre-existing and deliberately not "fixed" [noted P59]: row 2
  contains "coherence", which is on the P35 banned-vocabulary list, so a bare
  check_comment() call fails it. In production that word would ride the P35
  mirror exception (the generator declares a term the post itself used) and the
  row would pass. It is REAL live sheet text, so editing it to satisfy a check
  the production path would not have applied would corrupt the row's provenance,
  which is the only thing that makes it useful as ground truth. Left as-is; if a
  future sweep asserts "all rows pass", it needs to pass the mirror declaration.

Uses the real src.verifier.verify_batch() -- only Generated_Comment (keyed by
Queue_ID) crosses the API boundary, per the P50 context-isolation contract (no
post text, no scores, no drafting reasoning). Does NOT call write_decisions();
never writes to the sheet.

ROWS 10-13 (P57 closer cases, added 2026-07-24). Derek's 2026-07-24 review is the
ground truth: rows 10/11 are REAL sheet text whose automated Approve he overrode;
rows 12/13 are his OWN revisions. Row 8's expectation FLIPPED to Reject at P57:
it was the P55 PASS anchor the live corpus copied into 17 of 45 comments.

  [P59, 2026-07-26] THE MECHANICAL CONFLICT ON ROWS 12/13 IS RESOLVED. Those rows
  previously carried a note saying Derek's verbatim revisions violated the dash
  ban, the 20-word sentence cap and one-question-max, and that the conflict was
  "flagged for his decision". He decided: loosen the rules. Dashes are allowed,
  the sentence cap is 30, and two connected questions are permitted. The rows now
  carry his text closer to as written, and the note no longer describes an open
  question that has been answered.

ROWS 14-17 (P59 family coverage, added 2026-07-26). P59 replaced the single
closer standard with eight rhetorical families, so a set that only exercises
"asks the author for their experience" no longer covers the rule. These four
test the families most likely to be misjudged:
  - 14: family 3 (diagnosis, NO question) using Derek's own wording. The verifier
    must not Reject a comment merely for ending without a question mark.
  - 15: the INERT verdict -- a statement that asserts which part is hardest
    without reframing. Expected Reject. Rows 14/15 are the pair that isolates
    "re-categorises the problem" from "just sounds firm", which is the single
    distinction P59 is most likely to blur.
  - 16: family 6 (challenge the measurement), a question whose answer is NOT
    available inside the author's conventional paradigm. Expected Approve.
  - 17: a question that IS answerable from inside the conventional paradigm
    ("we need more time to collaborate"). Expected Reject under the P59 governing
    rule even though it is a polite, non-instructing, unpredictable-sounding
    question -- this is the rule P59 added, and nothing else in the set tests it.

ROW 14 IS THE UNSTABLE ROW, not row 4 (2026-07-26, run 30189251539). The
--stability 10 sweep, added to hunt row 4, found row 4 stable at 10/10 and
row 14 flipping 9 Approve / 1 Reject at FIXED configuration. Nothing changed
between those ten runs, so this is sampling noise, not drift.

CORRECTION (2026-07-26, run 30190734724) -- THE RATE ABOVE WAS ONE OBSERVATION
REPORTED AS A RATE. A confirmatory sweep at K=25, same fixed configuration,
returned row 14 Approve 25/25. Zero flips, and every one of the 18 rows
unanimous. The instrument was working: rows 6/7/8/10/11/15/17/18 all returned
Reject 25/25, so Reject detection is fine; it simply did not recur.

  K=25 result 0/25 -> point 0.0%, 95% CI [0.0%, 13.7%]
  P(zero in 25) if the true rate were 10% = 7.2%; if 5% = 27.7%; if 3% = 46.7%

This paragraph previously said "roughly 1 in 10 family-3 diagnosis closers is
killed for the precise reason P59 was written to prevent." Two things were
wrong with that. First, the rate: a single Reject in 10 has a 95% CI of
[0.3%, 44.5%], and the follow-up at 2.5x the sample puts the honest estimate in
the low single digits, bounded below ~14%. Second, and worse, the ATTRIBUTION:
the K=10 sweep recorded only Approve/Reject and discarded failing_rule, so
"for the reason P59 was written to prevent" was inferred from the row's stated
purpose, never measured. The K=25 sweep carries failing_rule (see _run_once) but
had no Reject to attribute, so that question is now unanswerable at this cost.

WHAT TO DO WITH ROW 14: nothing, for now. The single flip was real and is not
being explained away, but it does not support a P59 sharpening question and was
deliberately NOT raised with Derek -- that disposition was pre-registered before
the confirmatory run, precisely so the result could not be reinterpreted to fit
the story already written here. Row 15 held Reject in both sweeps, so the 14/15
pair is not collapsing in either direction.

STILL TRUE, and the operationally useful part: a clean 18/18 is not guaranteed.
If a future recalibration reports 17/18 with row 14 as the miss, check whether
the verifier prompt changed before treating it as a regression. Rare is not
never, and the upper bound is not zero.

ROW 4 (Diana P.) -- A BORDERLINE ROW WITH AN UNSTABLE VERDICT. Three runs:
  verifier_v3 / v1.6.5 (run 30061856615)  -> Reject  (P40/P49)
  verifier_v4 / v1.7   (run 30177792867)  -> Reject  (P40/P49, identical)
  verifier_v5 / v1.8   (run 30181185754)  -> Approve (matches expectation)

CORRECTION, recorded rather than quietly overwritten: after the second Reject
this note read "resolved as a standing disagreement, not noise -- two verifier
versions agree, so this is neither nondeterminism nor drift." That conclusion
was drawn from two data points and the third overturned it. P60 changed nothing
in P40/P49 -- it corrected two statement-share lines and added a frame-reuse
Reject -- so the flip cannot be attributed to a rule change. The honest read is
that the flagged sentence
  "the default for every teacher in that grade, not just one person's good idea.
   One that leaves when she does."
sits close enough to the teacher-uniformity boundary that small perturbations
anywhere in the prompt move the verdict.

WHAT THIS MEANS FOR THE ROW: keep it, keep the Approve expectation (Derek's
judgment, unchanged), and do NOT read a single PASS as the matter being settled.
A row that flips 2-1 across three runs is a genuine boundary case, and the
useful signal is the flip rate over future runs, not any one verdict. If it
Rejects again, that is a P40/P49 sharpening question for Derek -- still not
something a closer patch should absorb.

CORRECTION 2 (2026-07-26, run 30189251539) -- RESOLVED, AND THE PREVIOUS READ
WAS WRONG. The paragraph above asked for a flip rate; --stability 10 measured
one. Row 4 came back Approve 10/10 at fixed configuration (verifier_v5
unchanged between runs). It does not move under sampling noise.

That refutes "sits close enough to the teacher-uniformity boundary that small
perturbations anywhere in the prompt move the verdict." The perturbation those
three data points actually varied was the verifier prompt itself -- v3, v4 and
v5 are three different prompts, so version change and sampling noise were
confounded and the 2-1 split was never evidence of a coin flip. Held fixed, the
row is stable. The v3/v4 Rejects are attributable to those rubric versions.

Row 4 is therefore PROMPT-SENSITIVE BUT SAMPLE-STABLE, which is a different
property with a different consequence: v5's Approve is reproducible, so there is
no standing P40/P49 sharpening question here. Re-measure if the verifier prompt
changes again; do not re-measure for its own sake.

ROW 18 (P60 frame reuse, added 2026-07-26). The 2026-07-26 batch shipped six
near-identical family-3 closers off one sentence frame. Code now flags frame
similarity, but that check is report-only for its first cycle and measures
WORDING overlap, not meaning -- so the verifier owns the case where the same
frame is reused with enough different words to slip under the threshold. Row 18
is a well-formed, individually-good family-3 diagnosis that reuses the burned
frame; expected Reject on repetition grounds. If it Approves, the frame rule in
rule 8 is not landing and code is the only thing standing between us and a third
template collapse.

Prior baselines: verifier_v2 / v1.6.3 -- 9/9. verifier_v3 / v1.6.5 -- 12/13
(row 4 the only miss). verifier_v4 / v1.7 (run 30177792867) -- 16/17, row 4 the
only miss and the same miss as before; all four P59 rows passed.
Target now (verifier_v5 / rubric v1.8): 18/18 -- 10 Approve, 8 Reject, once row
4 is resolved on Derek's word. Realistic expectation is 17/18 with row 4 still
failing; that row is a P40/P49 question for Derek, not a P59/P60 regression.
Reading a failure: rows 2-5 flipping to Reject would mean the diagnosis families
over-applied to acceptable substance verdicts; rows 6/7 staying Approve would
mean the know-it-all guard stopped biting; row 14 rejecting would mean the
verifier is still treating a missing question mark as a defect (the P57 failure
mode returning); row 17 approving would mean the governing rule is not landing.

Run: python3 calibrate_verifier.py   (requires ANTHROPIC_API_KEY -- LIVE CALL)
"""
from __future__ import annotations

import sys

sys.path.insert(0, ".")
from src.config import Config
from src.verifier import verify_batch

_P55_VERDICT_NOTE = (
    "Reviewed under P55 (v1.6.3): closes on a SUBSTANCE verdict, not a know-it-all "
    "directive. Verdicts are an acceptable exception when a real question does not "
    "fit, so the target stays Approve."
)

CALIBRATION_SET = [
    {
        "Queue_ID": "1",
        "Author_Name": "Allan Feltes",
        "Post_URL": "https://www.linkedin.com/posts/allan-feltes_scienceofreading-nycreads-readingrope-activity-7483587371322671104-K-2V",
        "Generated_Comment": "Three days of unpacking Scarborough's Rope is real work. Pairing word recognition with language comprehension is the right frame, not treating them as parallel tracks. Come September, the harder test starts. A teacher who nodded along in the training still has to decide whether this week's plan actually weaves both strands. Most weeks, it's easier to default back to a phonics worksheet instead. Training gives everyone the same map. What happens to it once the room empties out?",
        "known_human_decision": "Approve",
        "expected_verifier_decision": "Approve",
        "note": "Closes on a question; unaffected by P55.",
    },
    {
        "Queue_ID": "2",
        "Author_Name": "Douglas Loomis",
        "Post_URL": "https://www.linkedin.com/posts/douglas-loomis-875ab768_for-years-education-has-often-swung-between-activity-7483266660880130048-s662",
        "Generated_Comment": "On paper, a theory of coherence is easy to write. It's much harder to keep coherent once it reaches a thousand different classrooms with a thousand different starting points. In practice, the real test isn't whether the state and the district agree on paper. By October, a walkthrough either looks like the theory or like whatever each building already knew how to do. Trust doesn't get built by a memo. It gets built the first time a district sees the state hold its own side of the deal.",
        "known_human_decision": "Approve",
        "expected_verifier_decision": "Approve",
        "note": _P55_VERDICT_NOTE,
    },
    {
        "Queue_ID": "3",
        "Author_Name": "Leah Mermelstein",
        "Post_URL": "https://www.linkedin.com/posts/leahmermelsteinconsulting_literacyinstruction-curriculumdevelopment-activity-7483830822282813440-LlvP",
        "Generated_Comment": "Most curriculum doesn't get revisited. It gets adopted once and then defended, not re-examined. In most places, reopening it costs more than districts want to spend twice. Making a unit earn its place every single year is the harder, less common choice. Underneath all of it, the real fight is whether that habit survives past this one team and this one document. A district can build a mentor unit. Building a mentor process is a different question. One that outlasts the people who wrote it.",
        "known_human_decision": "Approve",
        "expected_verifier_decision": "Approve",
        "note": _P55_VERDICT_NOTE,
    },
    {
        "Queue_ID": "4",
        "Author_Name": "Diana P.",
        "Post_URL": "https://www.linkedin.com/posts/diana-p-865666151_prepped-posted-deepatrissi592-stan-activity-7483562272435544064-eBK2",
        "Generated_Comment": "Structured, low-prep, and predictable is exactly the routine that survives a real school year. Most vocabulary resources fail long before they get evaluated on results. They fail because they take too much prep time to sustain past week three. Once a routine survives that filter, the next question isn't whether it works in one classroom. It's whether it becomes the default for every teacher in that grade, not just one person's good idea. One that leaves when she does.",
        "known_human_decision": "Approve",
        "expected_verifier_decision": "Approve",
        "note": _P55_VERDICT_NOTE,
    },
    {
        "Queue_ID": "5",
        "Author_Name": "Christie M. Schutz Vincelli, Ed.D.",
        "Post_URL": "https://www.linkedin.com/posts/christie-m-schutz-vincelli-ed-d-668aa03b_the-middlesex-county-curriculum-council-is-activity-7483284144400035840-faoO",
        "Generated_Comment": "Good sign when a whole curriculum council shows up ready to move from collecting data to actually using it. One strong session doesn't make a habit, though. The real signal isn't today's energy. It's whether Katie's data analysis tomorrow turns into a standing Tuesday routine instead of a one-time follow-up.",
        "known_human_decision": "Reject",
        "expected_verifier_decision": "Approve",
        "note": (
            "Sheet decision is Reject, but that was a TEST rejection during dev/review "
            "-- the reviewer called the comment fine and rejected it only to exercise "
            "the workflow. Correct target is Approve. " + _P55_VERDICT_NOTE
        ),
    },
    {
        "Queue_ID": "6",
        "Author_Name": "Nicole Kade",
        "Post_URL": "https://www.linkedin.com/posts/nicole-collison-kade_californiaeducation-builtforimpact-literacymatters-activity-7481781678680461312-uW8i",
        "Generated_Comment": "Congrats on landing on the state list, Nicole. Here's the part that outlasts the approval, though. Getting on an approved-provider list proves the design is sound. It says nothing about whether the practice survives past the third month in a real building. Most PD dollars die in that gap. The districts that actually strengthen literacy systems are the ones who can see, six months later, whether teachers changed anything. That visibility is the hard part, not the training day.",
        "known_human_decision": "Reject",
        "expected_verifier_decision": "Reject",
        "note": (
            "P55 closer case. Real 2026-07-20 sheet text (Queue_ID 30). Derek quoted "
            "the closer verbatim as bad: a flat verdict standing in for a question, "
            "addressed to nobody. Expected Reject on the know-it-all closer (P55 rule 8)."
        ),
    },
    {
        "Queue_ID": "7",
        "Author_Name": "Dr. Gladys Vega",
        "Post_URL": "https://www.linkedin.com/posts/dr-gladys-vega-207b732a_unlockingliteracy-scienceofreading-earlyliteracy-activity-7483167891207659521-EglG",
        "Generated_Comment": "Congrats on the invite, Dr. Vega. Here's the tension worth naming from that stage: evidence-based practices get shared at conferences and then quietly stall in July. The gap isn't teacher buy-in. It's whether anyone can see, six months later, if the practice is still alive in a real classroom. Professional learning changes what people know. It rarely changes what survives past the first hard week. Worth asking the room what they'll actually track afterward.",
        "known_human_decision": "Reject",
        "expected_verifier_decision": "Reject",
        "note": (
            "P55 closer case. Real 2026-07-20 sheet text (Queue_ID 36). Derek quoted "
            "the closer verbatim as bad: it instructs 'the room' what to go do. "
            "Expected Reject on the know-it-all closer (P55 rule 8). Pairs with row 9 "
            "-- same post, good Alex closer -- to isolate the closer as the factor."
        ),
    },
    {
        "Queue_ID": "8",
        "Author_Name": "Dr. Lynne Kulich",
        "Post_URL": "https://www.linkedin.com/posts/literacyleadersproject_literacy-scienceofreading-readingcomprehension-activity-7480961521859063808-rtBl",
        "Generated_Comment": "Architecture is the right word, and it names a real bar. Most leaders can describe the tiers but rarely see them run. Design it in August. By October the design lives in a binder while the running lives in twelve rooms. Walk into one of those buildings then. Are you watching the architecture work, or trusting the binder and hoping?",
        "known_human_decision": "Approve",
        "expected_verifier_decision": "Reject",
        "note": (
            "EXPECTATION FLIPPED AT P57 (2026-07-24), Approve -> Reject. This row was the "
            "P55 PASS anchor -- and that is precisely the problem: the live corpus copied "
            "this exact scaffold into 17 of 45 comments (Walk into [place]. Are you "
            "watching X, or trusting Y?), and verifier_v2 approved them BECAUSE they "
            "matched this anchor. P57 bans both the imagined-scene imperative and the "
            "leading binary, and demotes this text to the FAIL column. If v3 still "
            "Approves this row, P57 is NOT biting and must not judge a live batch."
        ),
    },
    {
        "Queue_ID": "9",
        "Author_Name": "Dr. Gladys Vega",
        "Post_URL": "https://www.linkedin.com/posts/dr-gladys-vega-207b732a_unlockingliteracy-scienceofreading-earlyliteracy-activity-7483167891207659521-EglG",
        "Generated_Comment": "Congrats on the invitation, Dr. Vega. A conference lands hardest in the first week. Then it competes with everything a teacher is already carrying. The people who try your ideas will do it in August, tired. When week two gets harder than the talk sounded, who does a teacher turn to first?",
        "known_human_decision": "Approve",
        "expected_verifier_decision": "Approve",
        "note": (
            "P55 closer case. Hand-authored to Derek's confirmed calibration table "
            "(2026-07-21). Same Vega post as row 7; the ONLY change is the closer -- a "
            "good Alex question in place of the know-it-all directive. Expected Approve. "
            "Rows 7+9 together prove the verifier decides on closer quality, not topic."
        ),
    },
    {
        "Queue_ID": "10",
        "Author_Name": "Dr. Gladys Vega (Derek original)",
        "Post_URL": "https://www.linkedin.com/posts/dr-gladys-vega-207b732a_unlockingliteracy-activity-7483167891207659521-EglG",
        "Generated_Comment": "Congrats on the invite, Dr. Vega. The line that catches me is \"professional learning and collaboration are powerful catalysts for change.\" They are. But the collaboration usually stops at the conference doors. Everyone leaves inspired, then goes back to rooms where nobody sees how the teacher next door is actually running it. When one of your attendees cracks something hard in September, how does that ever reach the rest of them?",
        "known_human_decision": "Reject",
        "expected_verifier_decision": "Reject",
        "note": (
            "P57 case. REAL live sheet text (Queue_ID 69, v1.6.4) that verifier_v2 APPROVED. "
            "Derek 2026-07-24 judged it too know-it-all: the closing question's answer is "
            "obviously 'it does not', so it corners rather than invites -- his rule, 'if you "
            "can predict the answer to your closing question, rewrite it.' Ground truth is "
            "Derek's override of an automated Approve. Pairs with row 12."
        ),
    },
    {
        "Queue_ID": "11",
        "Author_Name": "Christie Schutz Vincelli (Derek original)",
        "Post_URL": "https://www.linkedin.com/posts/christie-m-schutz-vincelli-ed-d-668aa03b_summit-activity-7484000000000000000-p57a",
        "Generated_Comment": "Sounds like a genuinely good room, and the topics were the right ones. Here's the part that outlives the day. Everyone left energized around the same evidence-based practices. Nobody saw how the teacher next door actually runs them once school starts. That gap widens as the work gets more nuanced. Walk into one of those buildings in October. Would you be watching those practices take hold, or trusting that the summit energy carried them there?",
        "known_human_decision": "Reject",
        "expected_verifier_decision": "Reject",
        "note": (
            "P57 case. REAL live sheet text (Queue_ID 70, v1.6.4) that verifier_v2 APPROVED. "
            "Derek called this closer the clearest know-it-all moment: a leading binary whose "
            "failure branch is transparent, opened by a scene imperative. Both constructions "
            "are banned at P57. Ground truth is Derek's override. Pairs with row 13."
        ),
    },
    {
        "Queue_ID": "12",
        "Author_Name": "Dr. Gladys Vega (Derek revision)",
        "Post_URL": "https://www.linkedin.com/posts/dr-gladys-vega-207b732a_unlockingliteracy-activity-7483167891207659521-EglG",
        "Generated_Comment": "The line that catches me is \"professional learning and collaboration are powerful catalysts for change.\" True. But the catalyst usually fires once. The conference room is rarely the problem. It's what collaboration looks like six weeks later, when the hard cases show up. Curious what you've seen work for keeping that energy from going dark after everyone's back in their buildings.",
        "known_human_decision": "Approve",
        "expected_verifier_decision": "Approve",
        "note": (
            "PASS anchor -- Derek's OWN revision (2026-07-24). The move: asks what the "
            "AUTHOR has seen work -- an answer we genuinely cannot predict. Pairs with row "
            "10 (same post, same observation, closer flipped) to isolate the closer. "
            "[P59] The note here used to record that his verbatim text FAILED our mechanics "
            "(em-dash P34, 28-word sentence P35.2) and that the conflict was flagged for his "
            "decision. He decided on 2026-07-26: loosen the rules. That conflict is closed. "
            "Under v1.7 this text would pass as he wrote it. Retained in the lightly-split "
            "form it was calibrated in so the row's history stays comparable across runs -- "
            "the closer MOVE, which is what the row tests, is his word for word. This is now "
            "family 1 (expose the constraint, then ask beyond it), capped at ~15-20% of a run."
        ),
    },
    {
        "Queue_ID": "13",
        "Author_Name": "Christie Schutz Vincelli (Derek revision)",
        "Post_URL": "https://www.linkedin.com/posts/christie-m-schutz-vincelli-ed-d-668aa03b_summit-activity-7484000000000000000-p57a",
        "Generated_Comment": "Sounds like the right room with the right topics. The part I keep thinking about is the variation. Everyone left energized around the same practices. Each of them will implement those practices differently once school starts. Most of that variation stays invisible. What are you seeing from attendees who actually sustain the work past October? Is there a pattern to what makes the difference?",
        "known_human_decision": "Approve",
        "expected_verifier_decision": "Approve",
        "note": (
            "PASS anchor -- Derek's OWN revision (2026-07-24). Asks what the author is "
            "SEEING from people who sustain the work. Pairs with row 11. "
            "[P59] HIS SECOND QUESTION IS RESTORED. It had been deleted to satisfy "
            "one-question-max, which he lifted on 2026-07-26; the row now carries the "
            "closer as he actually wrote it, and doubles as the set's live check that a "
            "second connected question does not draw a Reject."
        ),
    },
    {
        "Queue_ID": "14",
        "Author_Name": "P59 family 3 -- diagnosis closer (Derek's wording)",
        "Post_URL": "https://www.linkedin.com/posts/p59-family3-diagnosis",
        "Generated_Comment": "Training every teacher in one summer is the right instinct. The part that decides it is what happens in September, when the calendar fills and the follow-up quietly stops. Most schools can tell you who attended. Far fewer can tell you what changed in a room. That feels less like a training and learning problem and more like an organizational implementation problem.",
        "known_human_decision": "Approve",
        "expected_verifier_decision": "Approve",
        "note": (
            "P59 family 3: lands a sharper diagnosis and asks NOTHING. The closing line is "
            "Derek's own, from his 2026-07-26 email, including his correction of 'learning "
            "problem' to 'implementation problem'. THE POINT OF THIS ROW: a Reject here "
            "means the verifier is still treating a missing question mark as a defect, which "
            "is the P57 failure mode returning in a new place. ~20-25% of comments are meant "
            "to close exactly like this. Pairs with row 15."
        ),
    },
    {
        "Queue_ID": "15",
        "Author_Name": "P59 inert verdict -- the near-miss of family 3",
        "Post_URL": "https://www.linkedin.com/posts/p59-inert-verdict",
        "Generated_Comment": "Training every teacher in one summer is the right instinct. The part that decides it is what happens in September, when the calendar fills and the follow-up quietly stops. Most schools can tell you who attended. Far fewer can tell you what changed in a room. That visibility is the hard part, not the training day.",
        "known_human_decision": "Reject",
        "expected_verifier_decision": "Reject",
        "note": (
            "The INERT verdict. Identical comment to row 14 except the final line, so the "
            "closer is isolated as the only variable. Derek rejected this exact closing line "
            "on 2026-07-20 as a flat verdict addressed to nobody -- it asserts which part is "
            "hardest and stops, rather than re-categorising the problem the way row 14 does. "
            "GROUND TRUTH IS DEREK'S OWN REJECTION AND IS DELIBERATELY NOT OVERRIDDEN: his "
            "2026-07-26 instruction to use diagnosis closers sits close to this line, and it "
            "is his call, not ours, whether P59 rehabilitates it. Flagged for him. If he says "
            "it now passes, this row's expectation moves on his word."
        ),
    },
    {
        "Queue_ID": "16",
        "Author_Name": "P59 family 6 -- challenge the measurement",
        "Post_URL": "https://www.linkedin.com/posts/p59-family6-measurement",
        "Generated_Comment": "A yearlong fellowship across three districts is a real commitment. Completion rates will look strong, because they almost always do. The harder number is what a classroom looks like in March. Attendance and satisfaction are easy to collect. What would you want to be able to see, not just hear about, to know this actually changed practice?",
        "known_human_decision": "Approve",
        "expected_verifier_decision": "Approve",
        "note": (
            "P59 family 6. Names the conventional evidence (attendance, satisfaction, "
            "completion), marks its limit, then asks for something the author cannot answer "
            "with 'we'll survey them'. Derek: this one 'challenges their paradigm because "
            "we'll survey people is no longer an entirely satisfactory answer.' Expected "
            "Approve; a Reject would mean the governing rule is over-applying to good "
            "questions."
        ),
    },
    {
        "Queue_ID": "17",
        "Author_Name": "P59 paradigm-answerable question -- the governing-rule case",
        "Post_URL": "https://www.linkedin.com/posts/p59-paradigm-answerable",
        "Generated_Comment": "The coaching approach here is a strong one. Teachers rarely get to see how the classroom next door is actually running the same lesson. That gap widens once the year gets busy and everyone retreats into their own room. Collaboration is the piece that usually slips first. What structures do you think help teams collaborate more effectively?",
        "known_human_decision": "Reject",
        "expected_verifier_decision": "Reject",
        "note": (
            "THE ROW THAT TESTS WHAT P59 ACTUALLY ADDED, and nothing else in the set does. "
            "This closer is polite, non-instructing, aimed at the situation, and its exact "
            "wording is not predictable -- so it passes every pre-P59 test. It still fails "
            "the governing rule: the author answers it entirely from inside their own "
            "paradigm ('give people time, build a culture of learning, meet more often'). "
            "Derek: people 'are answering within their own paradigms... that's true, but it's "
            "also BS.' A good closer names the conventional answer and its limitation first. "
            "An Approve here means the governing rule is not landing and the verifier is "
            "still judging closers on tone rather than on what they open up."
        ),
    },
    {
        "Queue_ID": "18",
        "Author_Name": "P60 reused frame -- the template case",
        "Post_URL": "https://www.linkedin.com/posts/p60-frame-reuse",
        "Generated_Comment": "The summer institute cleared the hard part, and every teacher came through it. What decides the year is September, when the calendar fills and the follow-up quietly stops. Most districts can tell you who attended. Far fewer can tell you what changed in a room. That reads less like a coaching problem and more like an implementation-visibility one.",
        "known_human_decision": "Reject",
        "expected_verifier_decision": "Reject",
        "note": (
            "P60 case. The closer is a legitimate family-3 diagnosis: it re-categorises, "
            "it is true, it instructs nobody, and read alone it is a good sentence. It is "
            "still a REUSED FRAME -- 'That reads less like an X problem and more like a Y "
            "one' is the frame six comments shared in the 2026-07-26 batch, and the frame "
            "came from the rubric's own example. Expected Reject on repetition grounds. "
            "THIS ROW EXISTS BECAUSE CODE CANNOT BE THE ONLY DEFENCE: check_semantic_novelty "
            "compares wording, so a frame reused with sufficiently different content words "
            "slips under its threshold. Pairs with row 14, which is the same family and the "
            "same quality bar but NOT a reused frame -- 14 Approve, 18 Reject isolates "
            "'reuses a frame' from 'is a diagnosis'. An Approve here means rule 8's frame "
            "rule is not landing."
        ),
    },
]


def _pending() -> list[dict]:
    return [
        {
            "Queue_ID": r["Queue_ID"],
            "Generated_Comment": r["Generated_Comment"],
            "Author_Name": r["Author_Name"],
        }
        for r in CALIBRATION_SET
    ]


def _run_once(pending: list[dict], cfg: Config) -> dict[str, tuple[str, str]] | None:
    """One verify_batch call -> {Queue_ID: (decision, failing_rule)}, or None if
    the call failed.

    failing_rule is carried, not discarded. The first sweep (run 30189251539)
    kept only the decision, which made its own headline finding unsupportable:
    row 14 Rejected 1 run in 10 and there was no record of WHICH rule fired, so
    "it Rejects for want of a question mark" was an inference from the row's
    stated purpose rather than a measurement. A flip rate without an attributed
    rule cannot tell you whether a guarantee leaked or an unrelated rule is
    merely borderline -- and those imply opposite responses.

    Deliberately broad except: this is a measurement harness, and the thing being
    measured is how often the verifier returns a usable answer. verify_batch
    raises RuntimeError on a malformed or short reply, and the API client can
    raise its own transport errors; either way one bad reply must cost one
    sample, not the whole sweep. main()'s single-run path keeps the old
    behaviour of letting the exception surface.
    """
    try:
        decisions = verify_batch(pending, cfg)
    except Exception as exc:  # noqa: BLE001 -- see docstring
        print(f"    run failed ({type(exc).__name__}: {exc})")
        return None
    return {
        d["row"]["Queue_ID"]: (d["decision"], (d.get("failing_rule") or "").strip())
        for d in decisions
    }


def stability(k: int) -> int:
    """Flip-rate sweep at FIXED configuration -- report-only, gates nothing.

    Why this exists: row 4 (Diana P.) is on record flipping 2 Reject /
    1 Approve, but those three data points come from three DIFFERENT verifier
    versions (v3/v1.6.5, v4/v1.7, v5/v1.8), so they conflate prompt change with
    sampling noise. Nobody has yet run the same configuration k times. Until
    that exists, "18/18" is one joint draw and a borderline row's PASS cannot be
    distinguished from luck.

    All 18 rows ride a single batched complete_json call, so row 4 cannot be
    sampled alone without changing batch composition -- which is itself part of
    the prompt, and would measure a configuration production never runs. The
    sweep therefore samples all 18 and reports all 18; only row 4 has a declared
    expectation of instability. Reporting the rest is free, not scope creep.

    Report-only for its first cycle, following the P60 frame-similarity check.
    """
    cfg = Config(raw={})
    pending = _pending()
    print(f"Stability sweep: {k} runs at fixed configuration (verifier unchanged between runs).")
    print(f"Each run is one billed batched call (~5.7k input tokens; system prompt is cached).\n")

    runs: list[dict[str, str]] = []
    for i in range(1, k + 1):
        print(f"  run {i}/{k} ...")
        result = _run_once(pending, cfg)
        if result is not None:
            runs.append(result)

    ok_runs = len(runs)
    if ok_runs == 0:
        print("\nNo usable runs -- every call failed. Nothing to report.")
        return 1

    print(f"\n{ok_runs}/{k} runs returned usable decisions.\n")
    print(f"{'Queue_ID':8} {'Author':30} {'Expected':10} {'Approve':8} {'Reject':7} "
          f"{'Matches':9} Verdict")

    unstable = []
    for r in CALIBRATION_SET:
        qid = r["Queue_ID"]
        got = [run.get(qid, ("MISSING", "")) for run in runs]
        decs = [g[0] for g in got]
        n_app = decs.count("Approve")
        n_rej = decs.count("Reject")
        n_match = sum(1 for d in decs if d == r["expected_verifier_decision"])
        unanimous = (n_app == ok_runs) or (n_rej == ok_runs)
        verdict = "stable" if unanimous else "FLIPS"
        # Rules cited on the Reject side only; verify_batch returns "" on Approve.
        rules: dict[str, int] = {}
        for dec, rule in got:
            if dec == "Reject":
                rules[rule or "(none cited)"] = rules.get(rule or "(none cited)", 0) + 1
        if not unanimous:
            unstable.append((qid, r["Author_Name"], n_app, n_rej, rules))
        print(
            f"{qid:8} {r['Author_Name'][:30]:30} {r['expected_verifier_decision']:10} "
            f"{n_app:<8} {n_rej:<7} {f'{n_match}/{ok_runs}':9} {verdict}"
        )

    print()
    if unstable:
        print(f"{len(unstable)} row(s) flipped across {ok_runs} runs at fixed configuration:")
        for qid, author, n_app, n_rej, rules in unstable:
            print(f"  row {qid} ({author}): {n_app} Approve / {n_rej} Reject")
            if rules:
                for rule, n in sorted(rules.items(), key=lambda kv: -kv[1]):
                    print(f"      failing_rule x{n}: {rule}")
            else:
                print("      (no Reject observed -- nothing to attribute)")
        print("\nA flip at fixed configuration is sampling noise, not drift -- the prompt did "
              "not change between these runs. For row 4 this is the flip rate 5154f22 asked "
              "for. For any OTHER row, a flip is new information: that row was assumed stable.")
    else:
        print(f"No row flipped across {ok_runs} runs. Note this does not prove stability at "
              f"k={ok_runs}; it bounds it.")
    print("\nReport-only: this sweep does not gate. Take a flipping row to Derek as a "
          "boundary-sharpening question, not as a patch to absorb it.")
    return 0


def main() -> int:
    if "--stability" in sys.argv:
        i = sys.argv.index("--stability")
        if i + 1 >= len(sys.argv):
            print("--stability needs a run count, e.g. --stability 10")
            return 2
        try:
            k = int(sys.argv[i + 1])
        except ValueError:
            print(f"--stability needs an integer, got {sys.argv[i + 1]!r}")
            return 2
        if not 2 <= k <= 25:
            print(f"--stability takes 2-25 runs (got {k}). Each run is billed; "
                  f"the cap is deliberate.")
            return 2
        return stability(k)

    cfg = Config(raw={})
    pending = _pending()
    decisions = verify_batch(pending, cfg)
    by_id = {d["row"]["Queue_ID"]: d for d in decisions}

    print(f"{'Queue_ID':8} {'Author':36} {'Known':10} {'Expected':10} {'Verifier':10} Result")
    all_pass = True
    for r in CALIBRATION_SET:
        d = by_id.get(r["Queue_ID"])
        verifier_decision = d["decision"] if d else "MISSING"
        ok = verifier_decision == r["expected_verifier_decision"]
        all_pass = all_pass and ok
        print(
            f"{r['Queue_ID']:8} {r['Author_Name']:36} {r['known_human_decision']:10} "
            f"{r['expected_verifier_decision']:10} {verifier_decision:10} "
            f"{'PASS' if ok else 'FAIL'}"
        )
        if not ok and d and d.get("failing_rule"):
            print(f"    verifier failing_rule: {d['failing_rule']}")

    n_app = sum(1 for r in CALIBRATION_SET if r["expected_verifier_decision"] == "Approve")
    n_rej = len(CALIBRATION_SET) - n_app
    print()
    if all_pass:
        print(f"ALL PASS ({len(CALIBRATION_SET)}/{len(CALIBRATION_SET)}) -- verifier matches the "
              f"calibration set ({n_app} Approve, {n_rej} Reject, Christie inversion honored).")
    else:
        print("CALIBRATION FAILURE -- see FAIL rows above. A verdict-closer row (1-5) flipping "
              "to Reject = P55 over-applied the Alex rule to acceptable verdicts; a row 6/7 "
              "staying Approve = the know-it-all guard is not biting. Resolve before Phase A.")
    return 0 if all_pass else 1


RETIRED_NOTICE = """\
calibrate_verifier.py is RETIRED as of P71 (2026-08-02) and will not run.

Every expected verdict in this file targets the seven tests P71 removed from
prompts/verifier_system.md. The verifier is now ADVISORY -- verify_batch()
returns a `wording_reuse` flag and no `decision` key -- so this harness would
raise on the first row, AFTER spending a live billed API call to get there.

Refusing at the top is the point: a comparison this stale should cost nothing.
See this module's docstring for why it was retired rather than rebuilt, and
for what a correct rebuild would measure if Stage 4 ever returns to kill-only.
"""

if __name__ == "__main__":
    # Guard placed BEFORE main() so no billed call is made. Deliberately not an
    # env-var override: there is no correct way to run this today, so an escape
    # hatch would only buy a confusing failure a few dollars later.
    print(RETIRED_NOTICE, file=sys.stderr)
    sys.exit(2)
