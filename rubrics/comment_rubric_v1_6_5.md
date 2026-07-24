# HuddleUp LinkedIn Comment Rubric
**Version:** v1.6.5
**Last synced:** 2026-07-21
**Author account:** Derek Luebbe's personal LinkedIn
**Used by:** Aico

---

## PATCH LOG

| Patch | Date | Description |
|---|---|---|
| v1.0 | 2026-06-29 | Initial version |
| v1.1 | 2026-06-29 | P18: Comment window expiry warning. P20: Pitch-language quality check flags. P21: 2-post per-author per-run cap. |
| v1.2 | 2026-07-01 | P22: Run-level template dedup. P23: Em-dash cap. P24: Expanded hook bank. P25: Variable closer types. P26: Length distribution. P27: No exclamation points. P28: Human-texture pass. |
| v1.3 | 2026-07-04 | P29: Hormozi voice — shorter, mechanism-focused. P30: Tone-matching for personal/milestone posts. P31: Write for the audience, not just the author. P32: Ban "same way" phrasing. P33: Ban hedge-opener AI tics. |
| v1.4 | 2026-07-08 | P34: Total ban on dash-separated clause interruptions, all glyphs. Replaces the P23 cap. |
| v1.5 | 2026-07-11 | P35: Plain-register rule — banned researcher vocabulary with substitutes, sentence mechanics caps, say-it-out-loud test. Operationalizes what P29 only named. P36: **REPLACES 3g entirely** — score-based length bands removed; natural length principle with hard floor/ceiling only, plus compression-precedence rule (brevity beats full mechanism-naming). P37: Closer distribution revised 40/30/30 → 20/45/35 (verdict-lean, per voice derivation); punch closer defined as 4–8 words, single clause. P38: Texture devices formalized — emphasis fragments, reader-directed address, binary framing — each with a per-run cap. P39: **REWRITES P33** as a structural rule (subject within first three words), not a banned-phrase list. P40: **REWRITES P32** as an implication-level rule (teacher-reading test), not a string scan. P41: **REWRITES the pitch-language filter** as a conceptual-territory exclusion; GTM-KB grounding explicitly ruled out. P42: Register classification gets a mechanical first-sentence trigger, replacing the holistic judgment call. |
| v1.5.1 | 2026-07-12 | Premortem patches, applied before first live run. P43: banned-vocabulary list declared non-exhaustive and subordinate to the principle; say-it-out-loud test becomes an anchored comparison; new offender words logged for patching, never worked around. P44: mirror-don't-amplify protocol for territory posts, plus run-level territory counter (premortem default — Derek to confirm after batch 1). P45: DEFERRED (watch item — punch-closer shape variety; revisit after Derek's final-lines read of batch 2). P46: generation-context whitelist — F4_Reason, Comment_Suggestion, and all HU-angle fields excluded from comment-generation input. P47: P39 re-aimed — bans subject-dropped openers, stacked fronted phrases, and fronted phrases over five words; a single short fronted phrase is legal; run-level rhythm check added. P48: P42 markers now require positive affect about the author's own news, negation/problem escape added, announcement verbs disambiguated, every trigger logged. P49: the P40 teacher-reading test gets its boundary stated as the test (systems yes, people no, wrong-assumption generalizations yes) with anchored examples. P50: mandatory two-pass generate-then-verify; the verification pass sees only finished comments, the checklists, and the anchors. Also: batch-staleness halt in Step 0 (FM-1), rubric-version line in the run summary (FM-10), and a v1.5.1 acceptance bar (FM-12). |
| v1.6 | 2026-07-12 | **Two overcorrections reversed on Derek's direct review — v1.5 output regressed below the v1.4 baseline.** P51: **REVERSES P41/Decision 4 entirely.** The implementation-gap / visibility / sustainability territory is NOT banned — it is the HU-aligned territory Derek wants. Derek's own approved Claude outputs use "implementation visible" verbatim. The only remaining constraint is the pitch guard: never name HuddleUp, never pitch a product/service, never use first-person "we/our" company framing. GTM-KB grounding is RE-ENABLED — the ICP Playbooks' persona-problem framing is used to select angles, as originally tested. P52: **operational Hormozi-voice definition** (from Derek's ChatGPT testing) added as a five-part mechanical test alongside the P35 vocabulary/complexity heuristic. P53: **REWRITES P30's milestone instruction** — the forward-looking line must be a genuine, arguable claim, not a well-wish or statement of interest; adds a banned filler-closer list ("will give it a listen," "enjoy the work ahead," "hope it goes well," "excited to see," and kin). Everything else held exactly: dash ban, per-author cap, register detection, hedge-opener ban, "same way" implication ban, ~6-word punch closer. |
| v1.6.1 | 2026-07-15 | P54: **Step 4 run-level checks and the Step 5 run summary made a hard blocking gate, not advisory documentation.** Root cause: the 2026-07-13 live batch (16 comments) passed every per-comment check individually but failed multiple run-level checks — P22 shape reuse (3x), P45 closer fingerprinting, P36 length clustering, P47 rhythm (~84% subject-first vs. the 60% cap) — and no run summary was ever produced to catch it, so the batch shipped uncaught. P54 does not add new rules; it makes the existing P50 two-pass structure and Step 4 run-level checklist non-skippable: if any run-level check fails, the batch must not be written to the sheet, only the offending comments get regenerated, and the full run-level check re-runs before any write. |
| v1.6.2 | 2026-07-17 | **Removed the P21 per-author cap (old Step 0 Check 2, old Hard Rule 9).** Author frequency is no longer a comment-generation-time concern. It is now enforced upstream, at scoring time, in `project_instructions` (v1.6): max 1 eligible post per author per calendar week, decided before a row ever becomes eligible for comment generation, with the loser of any same-week collision written to Scored Posts as `Comment_Status = Suppressed_Author_Cap`. A row reaching this rubric with `Comment_Status = Not_Queued` has therefore already cleared the weekly author check. This rubric performs no author-cap logic of any kind as of v1.6.2. Reasoning for the move: the old rule was checked twice, inconsistently — once per-run here (max 2/run) and once again at queue-write time in project_instructions (max 2 in-queue-or-posted) — and a real batch (2026-07-17) showed a gap between those two counts for the same author. One rule, one place, checked earlier, closes it. |
| v1.6.3 | 2026-07-21 | **P55: closer quality over shape policing.** Two changes, both from Derek's direct review of the 2026-07-20 batch. (1) **P22 RECALIBRATED — the shape-reuse reading is reversed.** A recurring construction across a run is fine ("I don't actually mind the repetitive pattern... that's OK"); the violation is near-identical WORDING. The batch that triggered this had 12 comments rejected for "run-level shape reuse" that Derek judged acceptable — each was independently worded and grounded in its own post. Target state is 1 dominant construction now, 2-3 in rotation later. (2) **Know-it-all guard on closers.** The real defect in that batch was closers that instruct the reader/"the room" what to track or ask ("Worth asking the room what they'll actually track afterward", "That visibility is the hard part, not the training day") — lecturing, not curious, and a P52(e) failure. Closers must land a verdict about the substance or ask a genuine, post-specific question. Also adds the **systemic problem bank** (5 archetypes + "visible implementation" resolution vocabulary) so variety comes from the problem pivoted into rather than from banning the shape. **Rejected alternative:** the personal-stakes closer variant (put the author on the spot about their own situation, per Hormozi's "What are you most afraid of happening if you buy?") was simulated and liked, but held back — "challenging, which isn't always great for a public LinkedIn post." Kept as a watch item. Also **lifts 3d's per-device 1-use-per-run cap**, which was the same shape-policing written a second time (the one-rule-in-two-places failure v1.6.2 had to unpick for the author cap). **Closer rule finalized 2026-07-21 (Derek confirmed the calibration set):** P37's ~20/45/35 closer-distribution target is REMOVED. The closer is a genuine Alex Hormozi question — thought-provoking, challenging, realistic — defined by four properties (names the gap, anchors in a concrete moment, reframes, invites a real answer) and anchored to a FAIL/PASS calibration table in 3e. Derek: the Alex-question issue is "more problematic than the repeatable pattern issue." Aim the challenge at the situation, not the person (public-safe). The personal-stakes variant stays deferred as too pointed for public. Punch/verdict closers become the exception, not a quota. **Trial gate:** run P55 for one week or ~100 posts, then review before widening to 2-3 constructions or promoting the personal-stakes variant. |
| v1.6.5 | 2026-07-24 | **P57: closer predictability + template collapse.** **Gap identified:** Derek, 2026-07-24: "I'm still not in love with the comments... getting the comment and tone right is priority #1." He revised two v1.6.4 comments (QID 69 Vega, QID 70 Schutz Vincelli — both verifier_v2 APPROVED) and derived the rule: **"if you can predict the answer to your closing question, rewrite it."** A corpus audit of all 45 v1.6.4 comments found the problem was larger than the two he saw: **three closer templates had eaten the corpus** — "Walk into [place] in [month]. Are you watching X, or trusting Y?" (17 instances, 11 approved, 1 already POSTED), "When one teacher cracks something, how does that ever reach the rest?" (6), and "what would tell you X, and not just Y?" (4+). Derek's own P55 test — "would it be OBVIOUS they are scripted?" — answered YES. **ROOT CAUSE (the important part): the three templates ARE the three PASS anchors this rubric and the verifier prompt taught as the gold standard.** The generator reproduced the anchors nearly verbatim; the verifier approved them precisely because they matched its own PASS examples. Anchor examples become templates unless explicitly guarded. Contributing: 3e property 2 listed "October" as an example moment, and "October" duly appears in roughly half the corpus's closers. **Resolution:** (a) NEW deciding property 5 — the predictable-answer test, Derek's rule, mandatory before finalizing; (b) NEW property 6 — the closer asks for the author's EXPERTISE, not for their confession, with the "account for a deficiency" vs "share what you've seen" distinction stated explicitly so the verifier does not reject Derek's own preferred phrasing; (c) anchor table REBUILT — old PASS anchors declared BURNED and demoted to the FAIL column, Derek's two revisions installed as the new PASS anchors, with a standing warning that anchors illustrate the test and are never to be reproduced; (d) two constructions banned structurally: the leading binary and the imagined-scene imperative as scaffolding; (e) property 2 rewritten to forbid stock moments. **Enforcement moved to code where it belongs:** rules can be copied, so a mechanical cross-run closer-signature check (mechanical_checks.check_closer_novelty) now fails any comment whose closer opening scaffold already appears twice among existing approved/posted comments — the durable defense that survives future anchor-copying. **Rejected alternative:** patching only the predictability test as Derek proposed — rejected because it would have left the anchors (the actual cause) in place to be copied again. **Verified blast radius:** class 3. Verifier bumped v2 → v3 (calibration re-run required; Derek's 4 examples join the calibration set as ground truth — his 2 originals expected Reject, his 2 revisions expected Approve). All 32 approved-unposted comments regenerated; posting paused (daily_post_cap 0) during the fix; the 3 already-posted comments stand. **Location:** 3e (properties 2/4/5/6, anchor table, banned constructions); prompts/verifier_system.md rule 8; prompts/generation_system.md hard rules; src/mechanical_checks.py; src/generation.py. |
| v1.6.4 | 2026-07-22 | **P56: sentence-cap promotion + mechanical repair pass.** **Gap identified:** daily cycle 2026-07-22 (Actions run 29917393559) FAILED with B4 — 15 of 24 comments still failing mechanical checks after the regen budget; the 2026-07-21 cycle's 8 named drops were ALL "P35.2 sentence over 20 words". The generation pass's hard-rules block promoted only the 8-word FLOOR (the prior fix, which worked); the 20-word CAP stayed buried in the ~400-line rubric embed, where instruction dilution loses it. Compounding mechanism flaws: the regen loop answered a deterministic, named failure ("sentence 3 is 24 words") by regenerating the entire comment from scratch (new dice-roll on the same failure); B4 raised before write_queue, discarding the paid survivors (9 on 07-22) and re-billing them the next cycle; and the B4 crash destroyed the per-drop reasons the runbook's own Check step depends on. **Resolution:** (1) the P35.2 sentence-mechanics pair (cap + floor) promoted into generation_system.md's hard operating rules — the exact fix pattern that worked for the floor; rule text unchanged, it was already binding. (2) NEW mechanical-repair pass [orchestrator]: on a mechanical failure with a draft in hand, the first retry is a minimal EDIT of that draft against a small static repair prompt (prompts/repair_system.md, no rubric embed, full constraint set listed so fixing one rule cannot blindly break another); full regeneration remains the fallback; same total call budget (regen_max_cycles unchanged); check_comment re-runs on every attempt — repair output earns nothing on trust. (3) B4 moved to run() AFTER write_queue: survivors are queued (verifier_v2 still gates meaning), the regen guard then blocks their re-billing, and the cycle still fails loudly. (4) The B4 message now carries a failure-rule histogram ("P35.2 sentence over 20 words x13, ..."), and each drop prints to stdout, so the evidence survives the crash. **Rejected alternatives:** raising regen_max_cycles (more spend at the same per-attempt success rate — treats the symptom); loosening the 20-word cap (a rubric change wearing a triage costume, per the B4 runbook trap); trimming the rubric embed (real dilution problem, larger risk surface — deferred with the P55 trial). **Verified blast radius:** class 1, codifies existing practice — P35.2 was already binding in code and rubric body; no scores, tiers, or verifier verdicts change; verifier prompt untouched (no calibration re-run required); no rescore needed. **Location:** prompts/generation_system.md (hard rules), prompts/repair_system.md (new), src/generation.py (_generate_one ladder, B4 relocation + histogram), 3f Check 2 note below; rubric rule text itself unchanged. |

---

## WHY v1.5 EXISTS

Derek rejected 7 of 7 live v1.4 comments on tone: "so technical it reads like a researcher or a scientist... a know-it-all." A pipeline-verified 14-post batch then confirmed the failure survives 100% mechanical compliance with every existing v1.4 rule — the register problem is a missing mechanism, not weak enforcement. P29 said "sound like Hormozi" but never defined it at the word and sentence level, which is the same failure shape P34 fixed for dashes: an instruction without a test. v1.5 adds the tests (P35), removes the two structural conflicts the batch exposed (length bands vs. mechanism-naming → P36; ambiguous register classification → P42), and upgrades three phrase-list rules to construction- or meaning-level rules (P39, P40, P41), the proven fix pattern from P34.

**3g is REPLACED, not tweaked (P36).** Post substance should drive length, not post score. A high-scoring post can deserve 30 words; the old bands forced padding and forced the two densest posts in the verified batch to the top of the long band (114 and 122 words). Length is now decided the way the target voice decides it: say what lands the point, then stop.

**Carried forward unchanged:** the P34 dash ban (whitespace test), Post_URL collision check, tone-matching register system and its treatment rules, hook bank and caps, language-pattern bank and caps, no exclamation points, one-question max, all pitch hard rules. (Per-author cap removed at v1.6.2 — see patch log.)

**Known deviation, still accepted (from v1.4):** the dash ban constrains output more tightly than Derek's own approved writing. Revisit with Derek only if this batch reads flat.

---

## WHY v1.5.1 EXISTS

A premortem was run on v1.5 before its first live run (2026-07-12, full document: premortem_comment_rubric_v1_5.md). It surfaced two contradictions between v1.5 and its own demonstration batch (the P42 marker ambiguity and the P36 length clustering), one structural conflict with scoring rubric v7 (F4 selects for the exact territory P41 excludes — 8 of 14 posts in the verified batch), one context-contamination path (Comment_Suggestion fields carrying HU pitch language into generation input), and the repeat of the v1.4 lesson (three new meaning-level rules all self-judged by the generating model). v1.5.1 applies the blocking and first-run patches. Watch items (P45 closer-shape variety, length-clustering remedy calibration, the milestone length floor) are deferred pending live evidence.

---

## WHY v1.6 EXISTS

Derek reviewed the v1.5 batch against the v1.4 baseline and rejected it as a regression, verbatim: the comments looked worse than v1.4, not HU-aligned, and not in Hormozi fashion. Two v1.5 design choices caused it, and both are reversed here on direct evidence, not preference.

**The territory ban (P41/Decision 4) was wrong, not just broad.** Derek ran his own three-way comparison (his Claude, his ChatGPT, Brent's Claude reading the Drive KB) and treats those outputs as the standard. They use the exact language P41 banned — "implementation visible" appears nearly verbatim in his preferred Barbara Davidson and Lynne Kulich comments, which is the internal concept name "Visible Implementation" in paraphrase. That is revealed preference from approved output, and it overrides the earlier answer to the pitch-language question. The implementation-gap territory is not a landmine to avoid; it is the sharp, HU-aligned ground Derek is trying to stand on. P51 reverses the ban and re-enables GTM-KB grounding. The only real constraint was always the pitch guard, and that stays.

**Milestone comments went content-free.** P30 under v1.5 produced warm openers followed by filler closers — "Will give it a listen," "Enjoy the 26-27 work ahead," "Hope both rooms are packed." Pleasant, but they say nothing, and "Congrats, that's a great table to be at" does the same social work as the banned "Great post!" Hormozi states something worth thinking about even when warm. P53 requires the forward line to be an arguable claim and bans the filler pattern by example.

---

## STEP 0 — PRE-RUN CHECKS [P18] — unchanged except Check 2 removed at v1.6.2

**Check 1 — Comment window, re-verified at generation time [amended per FM-1].** Skip and log any post past its Engage_Before date, checked against the time the batch actually runs, not the time it was scored. **Batch-staleness halt:** if more than 50% of the batch is past its window, stop — do not generate a comparison-style batch as if it were live. Report the staleness count and request a fresh scrape. The run summary must print: "posts inside window at generation time: N of M." Rationale: Engage_Before is SCRAPE_TIME + 48h on the scoring side; the only pipeline-verified batch to date arrived with all 14 posts expired. A rubric that only ever emits unpostable comments has failed regardless of quality.

**Check 2 — removed at v1.6.2.** Per-author frequency is no longer checked here. It is enforced upstream at scoring time (project_instructions v1.6, before rows ever reach Scored Posts as eligible). Any row this rubric sees has already cleared that check. Do not re-check author frequency in this step.

**Check 3 — Post_URL collision.** One comment per unique URL; flag dedup failures upstream.

**Check 4 — Input hygiene [P46, rationale updated at v1.6].** Comment generation receives ONLY these fields per post: Post_Text, Author_Name, Author_Headline, Post_Date, Post_URL, Total_Score, ACTION, Engage_Before. **F4_Reason, Comment_Suggestion, and any field containing a ready-made HU pitch are excluded from the generation context.** The reason is no longer "banned territory" — as of v1.6 the implementation-gap territory is wanted (P51). The reason is that these fields contain finished first-person pitch sentences ("HU's coaching systems build exactly this...") that violate the pitch guard if they leak into output. The angle should be derived fresh from the post plus the ICP Playbooks' problem framing (P51), not copied from a pre-written pitch. If any excluded field is present in the input, note it in the run summary and disregard its content. Stated here so it survives pipeline rewires.

---

## STEP 1 — SORT AND FILTER — unchanged

Sort by Total_Score descending. Auto-skip Monitor/Skip and no-angle milestone posts. (The competitor-flag step was REMOVED 2026-07-22 with competitor suppression itself -- see field_map v1.4. Those literacy-PD authors are target audience, not rivals; comment on them normally.)

---

## STEP 2 — READ THE POST AND IDENTIFY THE ANGLE

### 2a. Content type — unchanged
Use the existing post-type table to find the angle. **The angle comes from the underlying problem the post is really about** — which per P52 may not be what the post explicitly says it is about. See 2d.

### 2b. Register [P30, trigger rewritten under P42; forward-line requirement tightened under P53]

Classification is now a mechanical two-pass check, not a whole-post judgment call:

**Pass 1 — first-sentence scan (decides immediately if it hits).** Read only the post's first sentence (up to the first period or line break). If it contains any milestone-signal marker, classify **Personal/Milestone. Stop. The body cannot override this**, no matter how systemic or analytical the rest of the post is.

Milestone-signal markers (first sentence only) [amended per P48]:
- First-person emotion phrases: *thrilled, excited, proud, grateful, honored, humbled, thankful, happy to share, happy to announce, delighted, can't wait, pleased to share*
- Announcement constructions: *I'm joining..., I'll be presenting..., I'll be speaking..., we're celebrating...*
- Occasion markers: *milestone, anniversary, historic day, officially, today marks*

**P48 firing conditions — all three apply:**
1. **Positive affect about the author's own news.** The marker must express celebration of something the author is announcing. A marker that is negated, ironic, or attached to a stated problem in the same sentence does NOT fire. Mechanical form: if a negation word (*not, no, wrong, can't, isn't, don't*) or a problem statement appears between the marker and the end of the sentence, Pass 1 does not fire. "I'm excited about all the wrong things in this NAEP data" → Standard. "Proud is not the word I'd use for these results" → Standard.
2. **Bare announcement verbs do not fire alone.** *I built / I launched / I published / I created* trigger Pass 1 ONLY when paired with a celebration marker from the list above or with *my first / our new* in the same sentence. Alone, they describe work product, not a milestone — "I built a free AI literacy planning coach for K-2 teachers this month" is Standard. (This resolves the ambiguity the v1.5 demo batch exposed: Row 22 was classified Standard while the v1.5 marker list read as if it should fire.)
3. **Every Pass 1 trigger is logged.** The output block for a Milestone-classified post names the matched marker (e.g., "P42 Pass 1: 'thrilled to share'"). Misfires must be auditable.

**Pass 2 — body classification (only if Pass 1 is clean).** Use the existing table. Ambiguity still defaults to Personal/Milestone.

| Register | Approach (unchanged from v1.4) |
|---|---|
| **Standard / analytical** | Go straight to the point. No preamble. |
| **Personal / milestone** | Acknowledge the moment in one short line first, brief and warm. Then ONE forward-looking observation that is a **genuine, arguable claim** — something the reader could agree or disagree with — never a well-wish, a statement of interest, or a plan to consume the content. Never lead with edge on someone's proudest moment. See P53. |

Why the rewrite: a verified-batch post opening "I'm thrilled to share I'll be presenting..." was classified Standard because its body argued a systemic thesis — even though the written tiebreaker said default to Milestone. The trigger now fires on the sentence a human would actually react to first.

### 2c. Audience lens [P31] — unchanged
Peer/consultant authors with standing → write for the readers scrolling past, not just the author. Everyday posts → direct reply framing is fine.

### 2d. The pitch guard [P51 — REVERSES P41/Decision 4]

**The implementation-gap territory is not banned. It is the target.** The gap between training/PD/policy and what actually happens in a classroom, whether practice truly changed, whether a new practice survives past month three — this is the sharp, HU-aligned ground Derek wants comments to stand on. Naming the mechanism of *why good curriculum, training, or policy doesn't survive contact with a real classroom* is exactly right, including language very close to "implementation visible." Derek's own approved outputs prove it: his preferred Barbara Davidson comment says a district "can't tell you six months later whether teachers are actually using it," and that what's missing is "a system for making implementation visible after the materials arrive." That is the standard, not the violation.

**The only constraint is the pitch guard. Three lines, never crossed:**
1. Never name HuddleUp / Huddle Up Learning / Derek's company.
2. Never pitch a product, service, or meeting.
3. Never use first-person "we/our" framing that sounds like a company describing its own offering ("we help districts make implementation visible" → banned; "what's missing is a system for making implementation visible" → fine).

The test is no longer "could a sales page use this headline." It is: **does this sentence sound like HuddleUp selling, or like a sharp peer naming the real problem?** The peer voice, on exactly the same topic, is the whole point.

**Use the GTM Knowledge Base to pick angles [P51 re-enables what P41 disabled].** Ground the comment's angle in the ICP Playbooks' persona-specific problem framing — the way it was originally tested before Decision 4 wrongly ruled it out. If the author is a superintendent, the playbook's superintendent problem set is the sharpest available lens; likewise consultant, coach, principal. This produced the sharper comments in the first place; that was a feature.

### 2e. Hormozi-voice operational test [P52 — from Derek's ChatGPT testing]

A comment is in Hormozi voice when all five hold. This runs alongside the P35 vocabulary/complexity heuristic, not instead of it:

1. **Find the real problem.** Identify the underlying business/practice problem the post is actually about — which may not be what the post explicitly claims to be about.
2. **Add unstated tension.** Introduce a useful tension the author has not named.
3. **Make them think.** The comment makes the author reconsider something, rather than agreeing with them.
4. **Don't pitch.** (The 2d pitch guard.)
5. **Leave them wanting to continue.** The comment opens the conversation rather than closing it.

If a draft agrees, restates, or compliments without doing 1–3, it fails the Hormozi test even if every word passes the plain-register vocabulary list.

---

## STEP 3 — WRITE THE COMMENT

### 3a. Voice target [P29, now operationalized by P35]

Hormozi-style means, concretely: distilled wisdom compressed into single undeniable statements; professional but deeply informal (a text from a mentor, not a memo); no wasted words; clean logic over hedged nuance; confident claims stated as settled truths; plain everyday vocabulary even when the idea is complex. 3a is the description; **the tests are P35 (3i, vocabulary/complexity) and the P52 five-part structure (2e).** A comment must pass both.

### 3b. Hook bank [P24] — unchanged
Same bank, 2x-per-run cap, no-hook-in-1-of-5. Milestone exception unchanged: brief genuine acknowledgment, nothing evaluative.

### 3c. Reframe [P22 — RECALIBRATED at v1.6.3 by P55]
One specific idea, extended into the systemic layer. Register-dependent framing: Standard → as sharp as the post supports; Milestone → one forward-looking observation that is a **genuine, arguable claim, not a well-wish** [P53], and not a critique.

**The starter pattern [P55], in Derek's words:** *"name something good"* → *"pivot to a problem (list a few)"* → *"close with a question."* The problem is drawn from the bank below; the close is a genuine Alex question (3e). Start with this one pattern; 2–3 patterns may follow once it is working.

**A recurring construction across a run is FINE — expected, even. The violation is repeated WORDING.** [P55 recalibrates P22; the old reading treated a shared *shape* as the defect and produced 12 rejects in the 2026-07-20 batch that Derek overturned on review.] What is banned is near-identical phrasing across comments: the same phrases, sentence templates, or transitions reused. Derek's test, verbatim:

> "If someone looked at these comments next to each other, would it be OBVIOUS they are scripted (same words over and over)? Answer = no. The pattern is probably visible to the observant eye, but each comment is still personal and relevant to that post. So, I'm fine with the 'pattern' … or even better, have 2 or 3 patterns. But we can start with one."

So: one dominant construction is the current target state. Each comment must still be independently worded and grounded in its own post's specifics.

**Systemic problem bank [P55].** Variety comes from the PROBLEM you pivot into, not from avoiding the shape. Choose the one that fits the specific post — do not default to #1:

1. **Momentum stalls** — training lands, but nobody can see whether it held once the weeks pass.
2. **Top-down, no peer learning** — everyone gets the same input at the same time; nobody sees how the peer next to them is actually running it, and that gap widens as the work gets more nuanced.
3. **Perceptions over evidence** — the meetings meant to track progress drift into impressions ("how's it going") instead of actual practice-sharing, which quietly erodes shared accountability.
4. **No systems approach** — coaches, leaders, and teachers have no shared way to see implementation unfold, so the only lever anyone pulls is another meeting. Doesn't scale.
5. **Collaboration bottlenecked on meetings** — teachers need peer collaboration to grow and build shared accountability, but it only happens if it is gated behind a scheduled meeting.

Resolution vocabulary: name **"(more) visible implementation"** as the approach worth considering, framed as a systems fix — freeing up time, fostering collaboration, sustaining momentum, either making meetings count for more or reducing how much weight meetings have to carry. This is the territory P51 already licenses; the bank just makes the entry points concrete instead of leaving "extend to the systemic layer" abstract.

**P53 — the milestone forward-line rule.** Warm acknowledgment does not license a content-free comment. After the one-line acknowledgment, the comment must land a specific, arguable point — the kind of thing a reader could push back on. The v1.4 De'Shawn comment is the standard: a warm open, then a real claim ("teacher prep programs and district PD will need to move at the same pace as the mandate, not catch up to it a few years later").

**Banned filler-closer pattern** (the same way P33 lists banned hedge-openers — these say nothing and end the comment on a pleasantry):
- "Will give it a listen." / "Can't wait to listen." / "Adding this to my list."
- "Enjoy the [year/work/journey] ahead." / "Best of luck with it."
- "Hope it goes well." / "Hope both rooms are packed." / "Hope it's a great turnout."
- "Excited to see where this goes." / "Looking forward to seeing more."
- Any closer whose entire content is a well-wish, a plan to consume the content, or a statement of the commenter's own interest.

A milestone comment may still *end* warmly, but the warmth rides on top of a claim — it is not the only thing in the final line. If the last sentence could be deleted with zero loss of substance, it is filler; rewrite it into a claim or cut it and let the claim be the closer.

### 3d. Language pattern bank [cap RECONCILED with P55 at v1.6.3]
Contrast pair, reversal, compounding-symptom, specific callout, depth question, data-vs-action.

**The old "1-use-per-run cap each" is LIFTED.** It was the same shape-policing P55 reverses in 3c, written a second time — exactly the one-rule-in-two-places failure that v1.6.2 had to unpick for the author cap. A device may recur across a run; what may not recur is the **wording** (3c). Reuse the same device only when the post genuinely calls for it, and word each instance freshly from its own post's specifics. The hook cap [P24, 2x per run] is unaffected and still stands.

**P40 boundary, stated as the test [P49].** The teacher-reading test needs a floor, or a cautious judge sands off every generalization — and verdict closers ARE generalizations, so P40 read maximally would flatten the voice. The boundary:

- **Always legal:** uniformity claims about systems, schedules, sequences, structures, and incentives. "The master schedule treats every minute alike." "Districts either decide this in June or rediscover it in October."
- **Always illegal:** any claim that teachers, students, or classrooms are uniform or interchangeable, in any wording. "What works in one room works in the next." "Every classroom runs the same playbook."
- **Legal:** generalizations about beliefs, assumptions, or habits, when the comment's point is that the assumption is wrong. "Everyone assumes planning time goes to writing lessons" passes — the sentence exists to correct the assumption, and no teacher reads it as flattening her classroom.
- **Illegal:** the same generalization when it flattens practice rather than an assumption. "Teachers plan the same lessons everywhere" fails.

The imagined-teacher read is still the final check, but it operates on top of this boundary, not instead of it.

### 3e. Closer [P25; P37 REMOVED and REPLACED at v1.6.3 by P55]

**P37 (the ~20/45/35 distribution target) is REMOVED.** It was derived from a voice theory that questions read as engagement-bait, and it capped questions at 20%. Derek's actual instruction is the opposite: the pattern **closes with a question**, and getting that question right is, in his words, "more problematic than the repeatable pattern issue." A distribution quota that fights the pattern's own closer is gone. (When 2–3 patterns exist, a per-pattern closer rule may return; for the one starter pattern, the closer is a question.)

**THE CLOSER IS A GENUINE ALEX HORMOZI QUESTION** — thought-provoking, challenging, realistic. Not a rhetorical challenge with a "?" bolted on, not a verdict, not an instruction. One question max per comment (mechanical rule stands).

**What makes it a good Alex question — the four properties, all required:**

1. **Names the gap** between what the author is proud of and what actually decides whether the thing works — the uncomfortable distance they have not confronted.
2. **Anchors in a concrete, realistic future moment** they will recognize, never an abstract "how do you track that?". **[P57 WARNING] Do NOT reach for a stock moment.** The v1.6.4 corpus collapsed onto "October" because this rule once listed it as an example: derive the moment from THIS post (their semester, their cohort, their launch date, their specific milestone). If the moment could be swapped into any other comment unchanged, it is scaffolding, not an anchor.
3. **Reframes** — the real question turns out harder or different than the one they were asking.
4. **Is genuinely answerable and invites a reckoning** — they could actually answer it, and answering forces them to face the gap. It opens the thread; it does not close it.
5. **[P57 — THE DECIDING TEST, Derek 2026-07-24] Its answer must be genuinely unpredictable.** Before finalizing, ask: *"Can I predict how this author would answer?"* If yes, the closer is rhetorical — a gotcha wearing a question mark — and must be rewritten. Derek's rule, verbatim: **"if you can predict the answer to your closing question, rewrite it."**
6. **[P57] It asks for the author's expertise, not for their confession.** The comment supplies the observation; the question asks what THEY have seen, tried, or learned. A closer that asks them to account for a deficiency we just named ("how do you plan to close that gap?") corners them and earns silence. A closer that treats them as a practitioner with knowledge worth having ("what have you seen actually hold past the first month?") earns a reply — which is the entire point of commenting.

**Anchored comparison [REBUILT at v1.6.5 by P57 — the previous PASS anchors were copied into templates and are now BURNED].**

> ⚠️ **These illustrate the TEST. They are not phrasings to reproduce.** The v1.6.4 corpus proved that anchor examples become templates: the old PASS anchor *"Walk into one of those buildings in October. Are you watching the architecture work, or trusting the binder and hoping?"* was reproduced in **17 of 45 comments**, and the verifier approved 11 of them because they matched the anchor. Any closer that reuses an anchor's scaffolding is a Reject on those grounds alone.

| FAIL — predictable / cornering | PASS — genuinely open (Derek's own revisions, 2026-07-24) |
|---|---|
| "When one of your attendees cracks something hard in September, how does that ever reach the rest of them?" — the answer is obviously "it doesn't." A gotcha. | "Curious what you've seen work for keeping that energy from going dark after everyone's back in their buildings." |
| "Walk into one of those buildings in October. Would you be watching those practices take hold, or trusting that the summit energy carried them there?" — a leading binary where one branch is transparently the failure state. | "What are you seeing from attendees who actually sustain the work past October? Is there a pattern to what makes the difference?" |
| "Worth asking the room what they'll actually track afterward." — instructs (P55 know-it-all guard). | — |
| "That visibility is the hard part, not the training day." — a verdict, not a question. | — |

**Reading the table.** The FAIL column either **tells** the author something, or asks a question whose answer we already know. The PASS column asks something **we genuinely cannot predict** — the author's own experience is the only source of the answer.

**The subtle distinction P57 must not blur.** "Curious how you plan to close that gap" is still a FAIL; "Curious what you've seen work" is a PASS. Same opening word, opposite move: the first demands they account for a deficiency we just named; the second treats them as someone whose experience we want. Judge the move, never the opening word.

**Two banned closer constructions [P57], stated structurally so they outlive any phrase list:**
- **The leading binary.** A question offering two branches where one is transparently the failure ("Are you watching X, or trusting Y?"). It reads as a trap: there is only one acceptable answer and both parties know it.
- **The imagined-scene imperative as scaffolding.** Opening the closer by directing the reader to visit or picture a scene ("Walk into…", "Picture…", "Imagine…"). It instructs (P55 guard) and it was the single most-copied scaffold in the v1.6.4 corpus.

**Public-safe calibration.** Aim the challenge at the SITUATION, not at the person's competence. The more confronting "personal-stakes" form ("if a district asked you right now, would you have a real answer?") is a genuine Alex question but too pointed for a public post — Derek: "challenging, which isn't always great for a public LinkedIn post." Keep the Hormozi edge (a real, slightly uncomfortable reckoning); aim it at what the system does, not at whether the author is doing their job.

**Know-it-all guard [P55] — still a hard Reject.** A closer must never instruct the reader, the author, or "the room" what they should go track, ask, or measure. That lectures instead of opening the conversation and fails P52(e) even when every word is plain. This guard is what keeps the questions genuine rather than rhetorical.

**Punch / statement closers are the EXCEPTION, not the target.** When a post genuinely calls for a verdict rather than a question — a strong close that lands a claim about the substance ("Buildings decide the frequency.") — that is allowed. It is no longer a distribution quota to hit; it is a fallback when a real question does not fit. A milestone warm sign-off is still fine on a milestone post [P30/P53]. There is no per-run closer-type ratio anymore.

### 3f. Opener structure [P39, REWRITES P33 — Decision 2]

The hedge ban is structural, not a phrase list — and it targets the hedge construction, not natural fronted phrases [amended per P47; the v1.5 three-word version outlawed ordinary spoken constructions like "For district leaders, timing is everything" and pushed every sentence into subject-first monotony].

Banned regardless of wording:
- **Subject-dropped openers** — the actual hedge pattern: "Curious whether...", "Wondering if...", "Would love to hear...", any full-sentence opener whose grammatical subject has been deleted.
- **Stacked fronted phrases** — more than one phrase before the subject: "To be fair, in most cases, teachers..."
- **Long fronted phrases** — any single fronted phrase over five words: "Having watched districts try to do this for years, the pattern..."

Fine:
- One short fronted phrase (five words or fewer) plus comma: "For district leaders, timing is everything." "By October, the schedule is locked."
- A single-word adverb: "Honestly, timing is everything."
- A gerund phrase that IS the subject: "Deciding priorities early changes the year."
- Imperatives ("Cut that time...") and interrogatives (questions lead with the question word).

**Exempt:** deliberate punch-closer fragments — final line only, governed by 3e — and milestone acknowledgment lines, first line of a Milestone comment only. Position constraints matter: a mid-comment fragment is not an "acknowledgment," and a hedge can't hide as a "fragment" anywhere but the closer slot.

**Test:** does the sentence have a subject? If not, it's banned unless it sits in an exempt slot. If yes, count the fronted material: one phrase of five words or fewer is legal, anything more is a rewrite.

**Run-level rhythm check [P47]:** no more than 60% of the sentences in a run may open directly with their subject. Three mechanical rules (this one, the 20-word cap, the ≤8-word sentence) all push toward staccato; this check is the counterweight that keeps P28's "imperfect rhythm" alive.

### 3g. Length [P36, REPLACES the P26/P29 band system — Decision 1]

There are no length bands and no score-based targets. **Natural length:** state the insight in as few sentences as it actually takes; the moment a sentence repeats the point or fails to sharpen it, stop. Never pad to reach a length. Never cut a real point to hit one.

Hard guardrails only: **never under 20 words, never over 150** (existing hard ceiling).

**Compression precedence [resolves the confirmed 3a-vs-mechanism conflict]:** when brevity and full mechanism-naming pull against each other, **compression wins.** Name the sharpest single cause in plain words and drop the secondary ones. Never lengthen a comment to complete the explanation. A half-explained point in 60 words beats a fully-explained one in 120 — landing the sharpest piece of an argument, rather than completing it, is precisely the voice's signature. This is why the verified batch's two densest posts ran to 114 and 122 words: v1.4 gave both instructions equal weight. v1.5 does not.

Run-level: word counts should vary naturally with post substance. Clustering within a ±10-word band across a run is a template smell.

### 3h. Punctuation and texture [P34, P27, P28] — unchanged

Zero dash-separated clause interruptions, any glyph. Whitespace test stands: a hyphen with a space on either side is a separator and banned; bound on both sides is spelling and fine (drop-off, K-3, 26-27). No exclamation points. Contractions fine. Imperfect rhythm good.

### 3i. Plain register [P35 — NEW, the operationalized voice test]

Four checks, all mechanical or example-anchored:

**Check 1 — banned vocabulary, with substitutes.** These words mark researcher register and never appear, in any comment:

| Banned | Use instead |
|---|---|
| mechanism | what actually causes it / the lever / the how |
| automaticity* | reading without having to think about it |
| cohere, coherence | fit together, line up |
| byproduct | what you get from, a side effect of |
| diagnostic (noun/metaphor) | a tell, a test |
| efficacy | whether it works |
| fidelity* | as designed, the way it was written |
| paradigm, framework (filler) | name the actual thing |
| leverage (verb), utilize | use |
| modality | format |
| pedagogy, pedagogical | teaching |
| variable, construct (abstract nouns) | factor, thing, idea |
| edge case | exception, afterthought |
| assumptions (as abstract subject) | what it was built on |

*Mirror exception: any technical term **the post itself uses** is fair game (MTSS, Tier 1, decodables, phonemic awareness, automaticity if the author says it). The ban targets imported researcher vocabulary, not the author's own working terms. Mirroring licenses the term, not the sentence structure around it — a jargon-dense post does not license a jargon-dense comment.

**[P43] This list is explicitly non-exhaustive and subordinate.** Passing the list proves nothing; the binding rule is the principle: if the word wouldn't survive being said out loud between conference sessions, substitute it. The list exists because register is generative and lists are not — the same reason P23's glyph count lost to P34's construction ban. Unlisted offenders (the "orthographic mapping" / "instructional coherence" / "operationalize" family) are still violations. Every new offender caught in verification is logged in the run summary for the next patch — logged, never worked around.

**Check 2 — sentence mechanics.**
- No sentence over **20 words** (hard rule).
- Every comment contains at least one sentence of **8 words or fewer**.
- No sentence with more than one comma (simple three-item lists exempt).

*[P56] Both sentence-mechanics rules are promoted verbatim into the generation pass's hard operating rules (prompts/generation_system.md) — the 07-21/07-22 drops proved the cap does not survive the rubric embed alone. Enforcement is unchanged (code, `mechanical_checks.py`); a bounded mechanical-repair pass (minimal edit of the failing draft, prompts/repair_system.md) now runs before any full regeneration.*

**Check 3 — nominalization-subject test.** If a sentence's grammatical subject is an abstract noun ending in -tion, -sion, -ity, -ment, -ness, or -ance, rewrite with a concrete actor as subject: kids, teachers, districts, the data, the law, the schedule. One exception per comment when the abstraction is the post's own topic word.

**Check 4 — say-it-out-loud test, run as an anchored comparison [amended per P43].** Open judgment ("does this sound human?") is how v1.4 passed Row 73 while producing it. The test is therefore comparative, not open: for each comment, ask **"is each sentence closer to the FAIL anchors below or the PASS anchors?"** A sentence closer to a FAIL anchor gets rewritten, whatever the word list said. The underlying question remains: would Derek say this sentence, out loud, to a colleague in a hallway between conference sessions?

Anchors from the confirmed evidence:

- FAIL (Row 73, real v1.4 output): "The gap you're describing shows up because most SoR research was built and tested on assumptions about a single language variety, so AAE speakers get treated as an edge case instead of a starting point."
- PASS (same idea): "Most reading research was normed on one way of speaking. So kids who speak AAE get treated like exceptions when they should be a starting point."
- FAIL (Kulich batch, real v1.4 output): "Rasinski's line is the kind of thing that sounds like a quote and works like a diagnostic... a byproduct of enough well-supported repeated reading."
- PASS (same idea): "Sight words stop being a list to memorize. They become what happens when kids meet a word enough times in text they can actually read."

### 3j. Texture devices [P38 — NEW]

All three are documented parts of the target voice and are adopted — as texture with ceilings, not as formula:

**Emphasis fragments** ("Not a mystery. A trade we chose."): max one fragment sequence per comment, in **no more than 30% of comments per run**. Punch-closer fragments and milestone congrats lines do not count toward this cap.

**Reader-directed address** ("You can't intervention your way to that volume."): "you" aimed at the scrolling reader, in **no more than 25% of comments per run**. Never on a milestone post in a lecturing tone, and never a "you" that could read as accusing the author of the flattened practice (P40 interaction). Ordinary author-address in a reply ("Congrats to you and Katie") is not this device and is uncapped.

**Binary / either-or framing** ("Districts either decide this in June or rediscover it in October."): about systems, sequences, and choices **only** — never about teachers, students, or classrooms (direct P40 collision), never on milestone posts, in **no more than 20% of comments per run**.

---

## STEP 4 — QUALITY CHECK

**Two-pass structure is mandatory [P50].** Generation and verification are separate passes. The verification pass receives ONLY: the finished comments, the Step 4 checklists, and the P35.4 FAIL/PASS anchors — not the posts, not the drafting reasoning, not the angle notes. Rationale: P35.4, P40/P49, and P41 are meaning-level tests, and v1.4's history shows the generator judging its own drafts mid-stream passes everything mechanical and misses everything tonal (7 of 7 rejected comments were "compliant"). Verification outputs per-comment pass/fail with the failing rule named; failures go back for rewrite, and any new register-offender vocabulary is logged per P43.

### Per-comment checks
- [ ] 20–150 words [P36]
- [ ] Does not mention HuddleUp, Derek's company, or what Derek sells
- [ ] Pitch guard held: no HuddleUp name, no product/service/meeting pitch, no first-person "we/our" company framing [P51]
- [ ] Implementation-gap / visibility / sustainability territory used freely where it fits; angle grounded in ICP Playbook persona-problem framing [P51]
- [ ] Passes the P52 Hormozi five-part test: real problem found, unstated tension added, makes the author think, no pitch, opens the conversation [P52]
- [ ] Does not use "model" (use "approach" if needed)
- [ ] Does not open with "Great post!" or any sycophantic phrase
- [ ] No more than one question
- [ ] No exclamation points
- [ ] Zero dash-separated clause interruptions, any glyph [P34]
- [ ] Teacher-reading test applied on top of the P49 boundary: systems-uniformity legal, people-uniformity illegal, wrong-assumption generalizations legal [P40 + P49]
- [ ] No subject-dropped openers; at most one fronted phrase before the subject, five words max (exempt: punch fragments in the closer slot, imperatives, questions, milestone acknowledgment first lines) [P39 amended by P47]
- [ ] Milestone forward-line is a genuine arguable claim, not a well-wish; no banned filler closer [P53]
- [ ] No banned-register vocabulary; mirror exception applied only to the post's own terms [P35.1]
- [ ] No sentence over 20 words; at least one sentence of 8 words or fewer; comma rule respected [P35.2]
- [ ] No abstract-nominalization subjects beyond the single topic-word exception [P35.3]
- [ ] Say-it-out-loud test passed [P35.4]
- [ ] Register set by the Pass 1 first-sentence scan before anything else, P48 firing conditions applied, matched marker logged [P42 + P48]
- [ ] Milestone posts: warm acknowledgment first, then one arguable forward claim, zero critique, zero filler closer [P30 + P53]
- [ ] Peer/consultant authors: reads as written for the audience [P31]
- [ ] Names the specific "how" in plain words — compressed, not completed [P29 + P36 precedence]

### Run-level checks
- No hook >2x. **A shared language-pattern SHAPE is allowed** [P55]; what fails is near-identical *phrasing* across comments (same words, sentence templates, transitions). Read them side by side: would it be obvious they are scripted?
- Every closer is a genuine Alex question (or, by exception, a substance verdict) [P55]; no know-it-all directives. No closer-type distribution quota anymore [P37 removed].
- Emphasis fragments ≤30%, reader address ≤25%, binary framing ≤20% of comments [P38]
- Word counts vary with substance; no ±10-word clustering [P36]
- No more than 60% of sentences in the run open directly with their subject [P47]
- Batch staleness reported: posts inside window at generation time, N of M; halt fired if >50% expired [FM-1]
- Pitch guard clean across the run: zero HuddleUp mentions, zero pitches, zero "we/our" company framing [P51]
- Every comment audited against the P52 five-part Hormozi test [P52]
- New register-offender vocabulary logged for the next patch [P43]

**Blocking gate [P54 — makes the above list enforceable, not advisory].** The run-level checks above are a pass/fail gate, not a report. If any run-level check fails (a shape or hook exceeds its cap, word-count clustering falls outside range, rhythm exceeds 60% subject-first, or the pitch guard fails anywhere in the run), **the batch must not be written to the sheet.** Identify which specific comments are driving the failure, regenerate only those, and re-run the full run-level check list against the corrected batch before writing anything. This closes the gap exposed by the 2026-07-13 batch: 16 comments passed every per-comment check individually while failing multiple run-level checks (P22 shape reuse 3x, P45 closer fingerprinting, P36 length clustering, P47 rhythm at ~84%), and no run summary was ever produced to catch it before the batch shipped.

---

## STEP 5 — OUTPUT FORMAT
See v1.2 for block format and end-of-batch run-level summary. The run summary must include: **the rubric version used (currently v1.6.2)** [FM-10 — the sheet's Comment Rubric Cheat Sheet tab and Project Dashboard must be synced to this version before the first live run; if any pipeline step reads a stale cheat sheet, this patch never takes effect], closer-type counts, texture-device counts, P35 mirror exceptions invoked, the FM-1 staleness count, the P52 Hormozi-test audit result per comment, the P47 rhythm percentage, all P42/P48 trigger logs, and any P43 new-offender words.

**This run summary is a required output, not optional documentation [P54].** Producing it is how the Step 4 run-level gate gets checked. A batch is not complete, and must not be written to the sheet, until this summary exists and confirms every run-level check in Step 4 passed.

---

## OPEN ITEM — NOT PART OF THIS RUBRIC — unchanged
@-tagging plus auto connect/follow remains a pipeline feasibility question. Do not build into comment generation until the posting tool's capabilities are confirmed.

---

## HARD RULES — NEVER VIOLATE

1. Never mention HuddleUp, Huddle Up Learning, or Derek's company by name
2. Never pitch a service, product, or meeting
3. Never use "model" — use "approach" if needed
4. Never open with "Great post!" or any variant
5. Never ask more than one question per comment
6. Never write more than 150 words [and never fewer than 20 — P36]
7. ~~Never comment on a competitor-authored post without flagging for Derek first~~ — **REMOVED 2026-07-22** with competitor suppression (field_map v1.4). Left visible, struck, because this rule outlived its deletion in code and made the generator emit a refusal instead of a comment on 2026-07-24 (QID 116).
8. Never comment after the Engage_Before date [P18]
9. ~~Never generate more than 2 comments for the same author in a single run [P21]~~ — **removed at v1.6.2.** Author frequency is enforced upstream at scoring time, not here. See project_instructions v1.6.
10. Never use a dash-separated clause interruption, any glyph [P34]
11. Never use exclamation points [P27]
12. Never reuse near-identical WORDING across a run — the same phrases, sentence templates, or transitions. A recurring *construction*, freshly worded each time and grounded in its own post, is ALLOWED and is the current target state [P22 as recalibrated by P55 at v1.6.3; the old shape-reuse reading is reversed]
13. Never let a hook repeat more than twice per run [P24]
14. Never open a sharp/critical reframe on a Personal/Milestone-register post [P30 + P42]
15. Never imply, in any wording, that teachers, students, or classrooms are uniform or interchangeable — meaning-level, judged by how a teacher would read it [P40, supersedes the P32 phrase ban]
16. Never open a declarative sentence with a subject-dropped construction, stacked fronted phrases, or a single fronted phrase over five words (exempt: punch fragments in the closer slot, imperatives, questions, milestone acknowledgment first lines) [P39 as amended by P47, supersedes the P33 phrase ban]
17. Never let a single sentence exceed 20 words [P35]
18. Never cross the pitch guard: no first-person "we/our" framing that sounds like HuddleUp describing its own offering. The implementation-gap / visibility / sustainability territory itself is ALLOWED and wanted — the ban is on sounding like a company selling, not on the topic [P51, REVERSES the P41 territory ban]. (Rules 1 and 2 already cover naming HU and pitching; this rule closes the "we help districts..." construction specifically.)

---

## ACCEPTANCE BAR FOR v1.6 [FM-12]

"Derek says it failed" is the same unoperationalized test this rubric keeps patching out of comments. The bar, fixed before the first live run:

- Derek approves **at least 11 of the 14** baseline-comparison comments without a register objection, AND
- **zero** comments cross the pitch guard (HU name, pitch, or "we/our" company framing), AND
- **all 4** Personal/Milestone comments land a genuine arguable claim, not a well-wish [P53].

At or above bar → ship; subsequent complaints become numbered patches, not version failures. Below bar → patch and re-run the **same 14 posts** (held constant as the benchmark set) before any live batch.

**Pre-first-live-run ops checklist:** sync the Comment Rubric Cheat Sheet tab and Project Dashboard to v1.6 [FM-10]; confirm the pipeline's generation input matches the P46 whitelist; confirm the FM-1 staleness halt is wired; confirm the P50 two-pass structure is how the project actually calls the rubric; confirm the ICP Playbooks are reachable by the generation pass [P51].

---

## NEEDS DEREK'S CALL — updated at v1.6
1. ~~Closer distribution 20/45/35~~ — RESOLVED at v1.6.3: P37 removed, closer is a genuine Alex question (P55). Derek's stated preference is now the rule, not the derived voice theory.
2. Banned-vocabulary list contents (3i Check 1) — veto or add. List is now explicitly non-exhaustive [P43].
3. The 20-word sentence cap and the P47 five-word fronted-phrase limit are calibrated first guesses — validate against how this batch reads.
4. Texture caps (30/25/20) are proposals.
6. Standing check from v1.4: does the dash ban make output read flat? If not, the deviation stays accepted.
7. **Deferred watch items** [not patched, by design]: P45 punch-closer shape variety (trigger: Derek reads only the final lines of batch 2's comments in sequence — if they rhyme, P45 lands and the punch share drops toward 30%); the P36 clustering remedy (re-derive from substance, never pad — formalize if clustering appears in a live, non-prefiltered batch); the 20-word floor exemption for Milestone comments (patch on the first forced-padding sighting).
