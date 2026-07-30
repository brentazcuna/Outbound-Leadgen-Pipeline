# HuddleUp LinkedIn Comment Rubric
**Version:** v1.10
**Last synced:** 2026-07-30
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
| v1.7 | 2026-07-26 | **P59: closer-move families + style loosening.** **Gap identified:** two consecutive B4 halts (2026-07-24, 11 of 20 dropped; 2026-07-25, 8 of 14 dropped), with `P57 closer scaffold reuse: "what have..."` as the single largest drop reason in both (7x each cycle). Root cause is P57 itself: its property 6 mandated that every closer "asks for the author's EXPERTISE," the generator complied on essentially 100% of comments, and the corpus collapsed onto *"what have you seen actually work / stick / hold?"*. The cross-run novelty check then correctly refused the third reuse of any opening, so the pipeline was rejecting its own mandated behaviour. **A single mandated move will always collapse; P57 fixed a template by installing a different template.** Triggering case: Derek's email of 2026-07-26, in which he reviewed the problem with his own AI and returned a rebuilt list of eight closing families, plus explicit decisions on the two questions put to him. **Resolution:** (a) 3e REBUILT — the closer is now a **selection among eight rhetorical families** chosen by fit, never rotated, with Derek's weighting (bias to 3/5/6/7; 1 and 8 when a real question advances; 2 and 4 when the post touches meetings, time, accountability, collaboration, visibility); (b) NEW **governing rule**, deciding for all families — never end with a question the author can answer entirely inside the conventional paradigm of their own post; name the conventional answer and its limitation first, then diagnose or ask past it. This sharpens rather than replaces P57's predictability test; (c) the closer is **OPTIONAL** — do not append a question when the preceding paragraph already lands; (d) **statement closers become a 20–25% target, reversing v1.6.5's "EXCEPTION, not the target"** (Derek: otherwise "Derek always appears to be interviewing people"); (e) the P57 expertise-ask survives as the tail of family 1, capped at ~15–20%, no longer universal; (f) **style loosening on Derek's explicit instruction** — P34's total dash ban LIFTED (3h, Hard Rule 10), P35.2 sentence cap raised 20 → 30 words (3i Check 2), one-question-max raised to two-when-connected (Hard Rule 5); the 8-word floor, exclamation ban, sycophancy ban, pitch guard, banned vocabulary and 20–150 word envelope are all UNCHANGED; (g) the P55 know-it-all guard gets its **boundary stated** — a diagnosis about the *system* is legal, an instruction to the *person* is not — without which the guard would reject families 2/3/5/7, which are statement closers by design; (h) enforcement moves to the **family level**: the generator declares its family, the declaration persists to `Comment_Review_Queue.Closer_Move`, and code caps concentration (no family >35–40% of a run, none 3x consecutive). Derek's own framing is the reason: "What have you seen work?" and "What approaches have you found successful?" are different strings but the same rhetorical move, and it is the move that must be capped. **Rejected alternatives:** (1) *Adding only 2–3 moves*, as originally proposed to Derek — he deliberately went to eight, on the reasoning that a small set produces "conceptual variety rather than synonym-swapping"; three moves would have delayed the same collapse, not prevented it. (2) *Hard-gating the 20–25% / 15–20% shares as blocking run-level checks* — rejected on two grounds: a share is a property of the batch, not a fault in any one comment, so the repair ladder has nothing to target and the only remedy is failing the batch (the B4 mechanism); and the bands are arithmetically unsatisfiable at real batch sizes (at n=6 the reachable statement shares are 16.7% and 33.3%; at n=7, 14.3% and 28.6%), so a hard band would fail those batches on counting alone. They are REPORTED per cycle instead, per the P36 precedent. (3) *Keeping the string-level scaffold check as the primary defence* — it is the wrong layer (it cannot see that two differently-worded closers are the same move) and it carried a latent defect: its census ran over **all** approved history with no time window, so every opening that reached two uses was banned permanently and the legal space shrank every day. Demoted to a backstop over a rolling window. (4) *Keeping the tight mechanics and merely borrowing Derek's move* — offered to him as an option; he chose to loosen, reasoning that "artificially prohibiting those things may actually make the automation more detectable." **Note on P56's rejected alternative, stated plainly:** P56 rejected "loosening the 20-word cap" as "a rubric change wearing a triage costume." That rejection was correct *for its reason* — loosening a rule to make a breaker stop firing is triage, not design. P59 raises the same cap on a different basis: the account owner's decision about his own voice, made with the tradeoff in front of him, after the cap was shown to be unable to express his own approved revisions. The cap remains a cap, at 30, and compression-precedence (3g) still governs. If the drop rate merely moves to 30 words, that is evidence of a generation-prompt problem, not a licence to raise it again. **Verified blast radius:** class 3. Verifier prompt rebuilt → identity `verifier_v3` → `verifier_v4`, calibration re-run REQUIRED before it judges a live batch. No rescore needed — the scoring rubric is untouched and no post's score or ACTION changes. All approved-unposted comments regenerate (the existing pool is ~100% the collapsed move and would publish the same monoculture); posting stays paused at `daily_post_cap` 0 through the transition; the three already-posted comments (L-0006/7/8) stand. **Location:** 3e (rebuilt in full), 3h (dash), 3i Check 2 (sentence cap), Step 4 checklist (question count, dash line replaced by family checks, sentence cap), Hard Rules 5 and 10 (struck-and-visible); prompts/generation_system.md; prompts/verifier_system.md rule 8; prompts/repair_system.md; src/mechanical_checks.py; src/generation.py; src/core.py (RUBRIC_VERSION, QUEUE_COLUMNS); calibrate_verifier.py. **Deployed:** code and documents landed 2026-07-26; NOT live-verified — un-pause gated on verifier_v4 calibration, a clean regeneration without B4, and manual inspection of family spread. |

| v1.8 | 2026-07-26 | **P60: symmetric examples + frame-level novelty + the superseded-target correction.** **Gap identified:** the first P59 regeneration (Actions run 30178490373) was mechanically the best cycle on record — no B4 after two consecutive B4 cycles, kill rate 6% vs 23-29%, five families in use, family 1 down from ~100% to 14.7% — and still failed inspection on three counts. (1) **The anchor-becomes-template failure recurred for the SECOND time.** Family 3 collapsed onto one sentence frame ("That feels less like a TRAINING problem and more like an IMPLEMENTATION one" / "That reads less like a COACHING problem and more like a VISIBILITY one"), six near-identical instances, and that frame was **this rubric's own family-3 worked example**. Neither guard could see it: the family cap cannot, because all six ARE family 3; the scaffold census cannot, because "That feels...", "That reads...", "That's less..." and "Less a..." are four opening bigrams for one template. (2) **A SECOND template appeared that we did not supply** — "The distance between X and Y is where Z quietly turns back into W" / "The space between X and Y is where Z quietly turns back into W" — which occurs in no rubric, prompt or example anywhere. The model invented it. That case is unreachable by deleting our examples and is the specific reason a detection layer exists. (3) **Family coverage was badly skewed:** family 3 took 50% while families 2, 4 and 8 were used ZERO times and family 7 got one, against Derek's "weight heavily". **ROOT CAUSE of (1) and (3), one mechanism:** v1.7 gave worked examples to family 3 **alone**. Examples drive over-use, and their absence drives non-use. The asymmetry produced both failures simultaneously. **SEPARATE ROOT CAUSE, found while grilling the fix:** the statement-closer target of 20-25% and the expertise-ask target of 15-20% **both came from the SUPERSEDED first draft of Derek's 2026-07-26 email.** His rebuilt final list — the one he marked good/final — drops both numbers and instead calls family 3 "one of your most frequently used moves" and family 7 "another category I'd weight heavily", i.e. it asks for a statement-heavy corpus. P59 took the *families* from the final list and the *percentages* from the draft it replaced, propagating them to **eight sites across four surfaces**, including a live instruction in the generation prompt's hard-rules block. The 62%-statement batch was then reported as failing a target Derek never set. **Resolution:** (a) **symmetric examples** — all eight families now carry Derek's own examples from the final list (2-4 each), removing the structural asymmetry; (b) **the sentence-FRAME rule**, stated as a property of the output rather than a caution about copying, because a warning cannot reach a template the model generates fresh — two closers are the same template when their frame matches even if every content word differs, with both real 2026-07-26 pairs named; (c) **frame-similarity check in code** (`check_semantic_novelty`, difflib over the closing sentence against the same rolling 30-day corpus the scaffold census uses) — **report-only for one cycle**; (d) **family allowance corrected** to compute against the PROJECTED FINAL batch size, recomputed per row — v1.7 used the planned row count, so after 17 drops family 3 hit 50% of a realized 34 while nominally under a 40% ceiling; (e) **both superseded targets deleted** from all eight sites, shares now reported with no target and **unused families** added as the metric that actually carries signal; (f) **"Worth \<verb\>ing" banned as a closer construction** in code — the generator produced "Worth thinking about what makes implementation visible…" on 2026-07-26 (QID 148), the same move as Derek's banned "Worth asking the room…". **The verifier correctly Rejected it**; the code check is defence in depth on COST grounds (it fails instantly, frees a regeneration attempt, and spends no verifier call on something a regex settles), not a coverage gap. An earlier draft of this entry claimed the verifier approved it — that was a misread of the queue and is corrected here; (g) positive examples de-duplicated to a single source of truth, negative examples left repeated freely (a banned construction cannot become a template). **Rejected alternatives:** (1) *Deletion only, no detection layer* — the model-invented template proves deletion cannot reach every case; this was tested empirically against the real batch before the check was built. (2) *A targeted regex for the contrastive frame* — caught 6/6 of the known instances but is a phrase list wearing a construction costume, and would have missed the invented template entirely; P34/P39/P40/P41 all exist to replace exactly that shape of rule. (3) *A function-word frame signature* — caught only 2/6 on the real data; too brittle once content words vary in length. (4) *Enforcing the similarity check immediately* — its 0.60 threshold is calibrated on ONE 34-comment batch on a single topic, and every false positive costs a regeneration, which is the road back to B4. (5) *Reweighting away from statement closers to hit 20-25%* — rejected once the targets were traced to the superseded draft; it would have overridden Derek's explicit final instruction on the strength of a number he had already replaced. **Verified blast radius:** class 3. Verifier prompt edited (two superseded lines corrected, frame-reuse Reject added) → identity `verifier_v4` → `verifier_v5`, calibration re-run REQUIRED before it judges a live batch. No rescore — scoring untouched. The 34 comments generated under v1.7 must be regenerated: they carry both templates. Posting stays paused at `daily_post_cap` 0. **Location:** 3e (family list rebuilt with symmetric examples, anchor warning extended with the frame rule, know-it-all boundary de-duplicated, enforcement section); Step 4 checklist; NEEDS DEREK'S CALL items 5-6; prompts/generation_system.md; prompts/verifier_system.md (rules 8 and the pre-checked list); src/mechanical_checks.py; src/generation.py; src/core.py; src/config.py; calibrate_verifier.py. **Deployed:** code and documents landed 2026-07-26; NOT live-verified — un-pause gated on verifier_v5 calibration, a clean regeneration, and inspection of family spread AND frame flags. |

| v1.9 | 2026-07-27 | **P61: remove the worked closer examples; keep the eight moves.** **Gap identified:** Derek's decision (2026-07-26 email, question 2: "may we remove the worked examples, keeping only the move descriptions?" — answered yes). The evidence behind it is a measurement across the 62 comments generated under v1.8: text presented as a **good example** was reproduced **15 times**, while text presented as **banned** was reproduced **~0 times** — "Walk into…/Picture…/Imagine…" ran 17 instances in the 45 comments before its ban and **zero** in the 62 after. Three consecutive collapses trace to this one asymmetry: P57 onto this rubric's PASS anchors (3 templates, 27 of 45 comments), P59 onto the family-3 worked example (6 near-identical closers), P60 onto the family-7 and family-6 examples. **Each fix relocated the collapse rather than stopping it, because each one supplied fresh text to copy.** **The specific thing P60 got wrong:** it diagnosed the defect as *asymmetry* (only family 3 had examples) and predicted that giving all eight families examples would both stop the over-use and make the unused families reachable. Measured, it did neither — families 2, 4 and 8 were used **zero** times with examples, exactly as they had been without them. That was the entire argument for keeping positive examples, and it is disconfirmed. **Resolution:** the eight worked example blocks are deleted from 3e (3,530 chars). The eight move descriptions, the selection table, Derek's weighting and his characterisations of the moves all stay — those describe the move, they are not phrasings to draw from. Negative examples stay and stay repeated freely: a banned construction cannot become a template, because copying it fails. **Rejected alternatives:** (1) *Keeping one example per family as a "minimal" anchor* — that is v1.7's configuration, which produced the family-3 collapse; the count was never the variable. (2) *Moving the examples into the generation prompt instead* — same text, same copying, one surface further from review. (3) *Also stripping the pitch-guard's "Fine (thesis-sharing)" specimen in 3e's pitch-guard section* — out of scope; it sits against a **Banned** counterpart as a contrast pair rather than a model answer, and Derek's decision named the eight families. Logged as a watch item instead. (4) *Also stripping the positive anchors from prompts/verifier_system.md* — deliberately NOT done; see blast radius. **Verified blast radius:** class 1 for scoring and class 1 for the verifier; generation-side only. No rescore: the scoring rubric is untouched and no post's score or ACTION changes. **No verifier version bump and NO calibration re-run:** `prompts/verifier_system.md` does not load this rubric — the comment rubric is read in exactly one place, `src/generation.py`'s `RUBRIC_PATH` — so the verifier prompt is byte-identical and the 18/18 baseline (run `30181185754`, verifier_v5) remains valid unchanged. The verifier keeps its own positive anchors on purpose: it judges and cannot copy anything into a live comment, and removing them would bump verifier_v5 → v6 and force a billed recalibration for no measured defect. **What is NOT closed:** P60's second finding stands — the "distance between X and Y" template appeared in no rubric, prompt or example anywhere, so deletion cannot reach a model-invented template; `check_semantic_novelty` remains the detection layer for that case, still report-only. **Location:** 3e (family list, the ⚠️ intro, "Why the examples are gone", the anchor warning, the know-it-all Legal/Illegal boundary, the P60 de-duplication note, the inert-verdict test); header version; `prompts/generation_system.md` (the "rubric's example stems" line, which referred to text that no longer exists); `src/core.py` RUBRIC_VERSION; `src/generation.py` RUBRIC_PATH; `src/mechanical_checks.py` (docstring version pin, which had drifted to v1.7); file renamed to the v1.9-suffixed filename (later renamed again at P62). **Deployed:** documents and code landed 2026-07-27 with generation GATED OFF (`generation_enabled=FALSE`, PR #37) and posting paused (`daily_post_cap` 0) — so nothing has been generated under v1.9 and this is **NOT live-verified**. Un-pause gated on: one regenerated batch inspected for family spread, and a check that removing the examples did not flatten the closers (the risk P60's symmetric-examples remedy was reaching for). |

| v1.10 | 2026-07-30 | **P62: the generation prompt must be true and complete — every enforcement claim, and the four tests only the verifier held.** **Gap identified:** with the verifier moving to an operator pause (`verifier_enabled`, default TRUE), the generator becomes the sole enforcement locus for every meaning-level rule. Audited against that, the generation prompt failed in three distinct ways at once. **(1) It asserted enforcement that does not exist.** `generation_system.md:21` told the model the imagined-scene imperative and the leading binary "are rejected in code." No such check existed. The only adjacent coverage was `check_closer_novelty`, which is a **reuse cap, not a ban** — `closer_signature()` takes the opening bigram of the final and penultimate sentences and `CLOSER_MAX_REUSE = 2` permits two uses before failing — and its census is built from `Reviewer_Decision == "Approve"` rows on a rolling 30-day window (`generation.py:172`, `:191`), so with the verifier paused and no hand-written decisions it has nothing to count and the scaffold passes without limit. The claim degraded from partially true to entirely false exactly when the verifier stopped. Triggering case: this scaffold ate **17 of 45 comments** in the v1.6.4 corpus ("Walk into [place] in [month]. Are you watching X, or trusting Y?"), 11 approved, 1 posted (rubric:24, :66). **(2) It gave the model two opposite instructions about closers, in one context window.** `generation_system.md:20` — "Many comments should end with NO question at all." `rubric:166` (the P55 starter pattern) — "close with a question." `rubric:485` (Step 4 checklist) — "Every closer is a genuine Alex question." P59 reversed the last two and `verifier_system.md:54` judges by the P59 side, so the generator was set up to fail a test it had been told to fail. **(3) It omitted three of the eight tests the verifier applies** — teacher-uniformity (P40/P49), the P35.4 say-it-out-loud anchors, and opener structure (P39/P47) — plus the content half of the milestone rule (P30/P53): `:7` named the P42/P48 register scan but not the warm open, the arguable forward line, or the banned filler closers. Those rules reached the model only through the rubric embed, ~42% of which is provenance — the exact dilution mechanism P56 already diagnosed and fixed once, in this same block, for the sentence cap: it "stayed buried in the ~400-line rubric embed, where instruction dilution loses it." **The asymmetry is the finding.** Every rule previously promoted into the hard-rules block is one with a recent production failure. The promotion mechanism works; it had only ever been applied reactively, one incident at a time, never against the verifier's own test set. **Resolution:** (a) **NEW code check** `IMAGINED_SCENE_CLOSER_RE` — the scene imperative is now genuinely and unconditionally rejected in code, over the same two-sentence closer window `closer_signature()` uses, because the real corpus form put the imperative in the *penultimate* slot; the claim at `:21` becomes true rather than being deleted; (b) **the leading binary claim is corrected, not backfilled** — it is a meaning judgment ("one branch is transparently the failure state"), a regex for it would be a phrase list wearing a construction costume, and `:21` now states plainly that no code check exists for it and the generator is the only thing enforcing it; (c) **`rubric:166` and `rubric:485` reconciled to P59** — the closer is optional, statement closers are an intended move, and neither site may still read as requiring a question; (d) **tests 3, 4 and 6 plus the milestone content half promoted** into the hard-rules block, terse, each actionable without the rubric, with the rubric retaining the anchors and worked boundaries; (e) **`rubric:457` (P50) corrected** — it claimed the verification pass receives "the finished comments, the Step 4 checklists, and the P35.4 anchors"; `src/verifier.py:41-48` sends `verifier_system.md` and numbered comments only, and the Step 4 checklist has never been transmitted; (f) **`generation_system.md:1` made state-independent** — it promised "a separate verification pass will judge the finished comments," which is false whenever `verifier_enabled` is FALSE and is the stated reason for "do not self-certify"; it now says nothing downstream is assumed to catch a skipped rule, which is true in both states. **Rejected alternatives:** (1) *Delete the "rejected in code" claim outright rather than build the check* — rejected for the scene imperative because the construction is fixed and unambiguous, the triggering case is 17 of 45, and a deterministic check costs nothing and frees a regeneration attempt instead of a verifier round-trip (the P60 `Worth <gerund>` precedent); accepted for the leading binary, where the same reasoning fails. (2) *Also promote verifier test 7 (run-level wording)* — rejected as structurally impossible: `generation_system.md:5`'s P46 whitelist gives the generator one post at a time, so the instruction could not be satisfied. Test 7's correct locus is code + verifier, and stating that boundary is what keeps "nothing verifier-only" from becoming a rule that cannot be met. (3) *Build code checks for tests 3, 4 and 6 instead of promoting them* — rejected: "would a teacher reading this feel her classroom was flattened?" and "is this sentence closer to the FAIL anchor?" are meaning-level by construction, and P34/P39/P40/P41 all exist to replace exactly the phrase-list approximation a regex would force. (4) *Expand the hard-rules block freely* — rejected; the block's value is salience and this patch grows it by four rules, so each promoted rule is written to the shortest form that is actionable without the rubric, mirroring how `:24` states sentence mechanics. **Verified blast radius:** class 3 — the generation prompt changes what comments get written. **No rescore needed** (scoring untouched; no post's score or ACTION changes). **No verifier version bump and no recalibration required**, which is worth stating because touching the Step 4 checklist normally forces one: `verifier_system.md:54` already carries the P59-correct rule, so reconciling `rubric:485` to it *increases* four-surface consistency without changing the verifier's own text. `verifier_system.md` is untouched by this patch; its two known defects (the `:78`/`:84` anchor contradiction and the false `:11` "already checked in code" claim) are recorded in `docs/comment_defect_register.md` and ship together as one v5 → v6 bump with one recalibration. **The prompt change itself is NOT yet A/B verified** — `test_stem_ablation.py` is the harness (it calls `_send()` directly, writes only to the `Stem_Ablation` tab, never touches the queue or `generation_enabled`, and validated P61) and the run costs ~$1.40 against 20 posts. Prediction stated before running: promoting the three tests raises first-pass mechanical pass rate and does not reduce closer-family spread; if spread collapses, the promotion is over-constraining and gets reverted. **Location:** patch log (this entry, header v1.9 → v1.10); 3c starter pattern (:166); Step 4 checklist (:485); P50 two-pass statement (:457); `prompts/generation_system.md` (:1 self-certification framing, :21 split enforcement claim, four promoted rules in the hard-rules block); `src/mechanical_checks.py` (`IMAGINED_SCENE_CLOSER_RE` + `check_comment`); `src/core.py` (`RUBRIC_VERSION`); rubric filename. **Deployed:** code and documents landed 2026-07-30; **NOT live-verified** — nothing has been generated under v1.10, `generation_enabled` remains FALSE, and the A/B above is the gate. |

---

## WHY v1.5 EXISTS

Derek rejected 7 of 7 live v1.4 comments on tone: "so technical it reads like a researcher or a scientist... a know-it-all." A pipeline-verified 14-post batch then confirmed the failure survives 100% mechanical compliance with every existing v1.4 rule — the register problem is a missing mechanism, not weak enforcement. P29 said "sound like Hormozi" but never defined it at the word and sentence level, which is the same failure shape P34 fixed for dashes: an instruction without a test. v1.5 adds the tests (P35), removes the two structural conflicts the batch exposed (length bands vs. mechanism-naming → P36; ambiguous register classification → P42), and upgrades three phrase-list rules to construction- or meaning-level rules (P39, P40, P41), the proven fix pattern from P34.

**3g is REPLACED, not tweaked (P36).** Post substance should drive length, not post score. A high-scoring post can deserve 30 words; the old bands forced padding and forced the two densest posts in the verified batch to the top of the long band (114 and 122 words). Length is now decided the way the target voice decides it: say what lands the point, then stop.

**Carried forward unchanged** *(as of v1.5 — this is a historical record of that version, not current rule text; two items below were later changed and are marked)*: ~~the P34 dash ban (whitespace test)~~ *[LIFTED at v1.7, P59]*, Post_URL collision check, tone-matching register system and its treatment rules, hook bank and caps, language-pattern bank and caps, no exclamation points, ~~one-question max~~ *[now two-when-connected, v1.7, P59]*, all pitch hard rules. (Per-author cap removed at v1.6.2 — see patch log.)

**Known deviation — RESOLVED at v1.7 [P59].** This entry read: "the dash ban constrains output more tightly than Derek's own approved writing. Revisit with Derek only if this batch reads flat." It was revisited on 2026-07-26 and Derek lifted the ban. The observation was correct for three versions before anything was done about it — kept visible as the record of a watch item that sat open too long.

---

## WHY v1.5.1 EXISTS

A premortem was run on v1.5 before its first live run (2026-07-12, full document: premortem_comment_rubric_v1_5.md). It surfaced two contradictions between v1.5 and its own demonstration batch (the P42 marker ambiguity and the P36 length clustering), one structural conflict with scoring rubric v7 (F4 selects for the exact territory P41 excludes — 8 of 14 posts in the verified batch), one context-contamination path (Comment_Suggestion fields carrying HU pitch language into generation input), and the repeat of the v1.4 lesson (three new meaning-level rules all self-judged by the generating model). v1.5.1 applies the blocking and first-run patches. Watch items (P45 closer-shape variety, length-clustering remedy calibration, the milestone length floor) are deferred pending live evidence.

---

## WHY v1.6 EXISTS

Derek reviewed the v1.5 batch against the v1.4 baseline and rejected it as a regression, verbatim: the comments looked worse than v1.4, not HU-aligned, and not in Hormozi fashion. Two v1.5 design choices caused it, and both are reversed here on direct evidence, not preference.

**The territory ban (P41/Decision 4) was wrong, not just broad.** Derek ran his own three-way comparison (his Claude, his ChatGPT, Brent's Claude reading the Drive KB) and treats those outputs as the standard. They use the exact language P41 banned — "implementation visible" appears nearly verbatim in his preferred Barbara Davidson and Lynne Kulich comments, which is the internal concept name "Visible Implementation" in paraphrase. That is revealed preference from approved output, and it overrides the earlier answer to the pitch-language question. The implementation-gap territory is not a landmine to avoid; it is the sharp, HU-aligned ground Derek is trying to stand on. P51 reverses the ban and re-enables GTM-KB grounding. The only real constraint was always the pitch guard, and that stays.

**Milestone comments went content-free.** P30 under v1.5 produced warm openers followed by filler closers — "Will give it a listen," "Enjoy the 26-27 work ahead," "Hope both rooms are packed." Pleasant, but they say nothing, and "Congrats, that's a great table to be at" does the same social work as the banned "Great post!" Hormozi states something worth thinking about even when warm. P53 requires the forward line to be an arguable claim and bans the filler pattern by example.

---

## WHY v1.7 EXISTS

**One mandated move is one template.** This is the lesson the rubric has now paid for twice, and it is the reason v1.7 is a version bump rather than another point patch.

v1.6.4's corpus collapsed onto "Walk into [place] in [month]. Are you watching X, or trusting Y?" — 17 of 45 comments. P57 correctly identified the cause (the rubric's own PASS anchors were being copied) and correctly moved enforcement into code. But its remedy was a *new single rule*: property 6, "the closer asks for the author's EXPERTISE, not their confession." The generator obeyed. Within two cycles the corpus had collapsed again, this time onto *"what have you seen actually work?"* — and the novelty check P57 had just installed began rejecting the very behaviour P57 mandated. Two B4 halts followed, on 07-24 and 07-25.

The structural error was not the choice of move. It was believing that a closer could be specified as *one* correct move at all. Any single instruction, applied to every post, produces a template — the specificity of the instruction only changes how long the collapse takes. v1.7 therefore specifies a **space of moves and a rule for choosing among them**, and puts the mechanical guard at the level where the repetition actually lives: the rhetorical move, not the words.

**Style rules bent to the account owner, not the reverse.** The second thing v1.7 corrects is a slower failure. P34, P35.2 and the one-question rule had accumulated to the point where the pipeline could not reproduce Derek's own approved writing — his two revisions of 2026-07-24 violated three rules between them, and the calibration set had to render them into conformant prose to use them at all. A style guide that cannot express the voice it is modelling has stopped describing the target and started replacing it. Derek's instruction was direct: loosen them, because "artificially prohibiting those things may actually make the automation more detectable." The loosening is bounded and enumerated in P59 — everything he did not name stays exactly as it was.

**What did not change.** The pitch guard (2d/P51), the register system, the teacher-uniformity boundary, the say-it-out-loud test, the banned-vocabulary principle, the hook cap, and the P54 blocking gate on run-level checks are all untouched. v1.7 is a closer rebuild plus a bounded style correction, not a rewrite.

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

**The starter pattern [P55], in Derek's words:** *"name something good"* → *"pivot to a problem (list a few)"* → ~~*"close with a question."*~~ **[P62 — superseded by P59: the closer is optional and a statement close (family 3, no question) is Derek's own "most frequently used move," not a deviation from this pattern. Read "close with a question" as Derek's original P55 phrasing, historical, not a live instruction.]** The problem is drawn from the bank below; the close is selected per 3e's eight families, not automatically a question. Start with this one pattern; 2–3 patterns may follow once it is working.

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

### 3e. Closer [P25; P37 removed at v1.6.3 by P55; P57's single-move mandate SUPERSEDED; REBUILT at v1.7 by P59]

**What P59 changes and why.** P57 replaced one template with one *rule* — "the closer asks for the author's EXPERTISE" — and the generator obeyed it on essentially every comment. The corpus collapsed onto *"what have you seen actually work?"*: the same monoculture in new clothes, and the string-level novelty check then blocked most of every batch. **A single mandated move will always collapse.** The closer is therefore no longer one move with properties; it is a **selection among eight rhetorical families**, chosen by what the specific post needs.

---

#### THE GOVERNING RULE [P59, Derek 2026-07-26] — deciding, applies to all eight families

> **Do not end with an open-ended question the author can answer entirely within the conventional paradigm described in their post.** When appropriate, first name the conventional answer or current practice and identify its limitation. Then either offer a sharper diagnosis or ask a question that requires consideration of a different operating model.

This supersedes nothing in P57's predictability test — it sharpens it. P57 asked "can I predict the answer?". P59 asks the harder version: *even if I cannot predict the exact words, can they answer it comfortably from inside the thinking they already have?* Derek's reasoning, in his words: people "are answering within their own paradigms" — they will say *"we need to provide time, let people share practices, build a culture of learning"*, which is true and also insufficient, because they are imagining better prompts and more meetings.

**A closer is OPTIONAL [P59].** If the preceding paragraph already lands the point, stop. Do not append a question because the structure expects one.

---

#### The eight closer families

Select the ONE family that most naturally advances *this author's* argument. **Do not rotate.** Do not pick by what has not been used lately — pick by fit, and let the run-level ceilings (below) catch concentration.

| # | Family | What it does | Reach for it when |
|---|---|---|---|
| 1 | **Expose the constraint, then ask beyond it** | Names the conventional solution and why it breaks down, *then* asks | The obvious answer ("more time", "more PD") is the one the author would give |
| 2 | **Name the default behavior and challenge it** | Surfaces what organizations actually do when the problem appears | The post touches accountability, check-ins, or "we need to meet about this" |
| 3 | **Land a sharper diagnosis** | Ends on a reframe. **No question at all** | The post has already asked the question; what it needs is a better name for the problem |
| 4 | **Challenge the meeting dependency** | Questions whether this really requires everyone synchronous | The post assumes collaboration means scheduled time together |
| 5 | **Surface the evidence gap** | Separates *discussing* implementation from *seeing evidence* of it | The post reports perceptions, surveys, or "how's it going" as evidence |
| 6 | **Challenge the measurement** | Asks what evidence months later would show practice actually changed | The post celebrates completion, attendance, or adoption |
| 7 | **Expose the implementation contradiction** | Puts two things the organization believes side by side and shows the inconsistency | The post wants continuous practice but describes periodic structures |
| 8 | **Paint the alternative, then ask what's missing** | Shares enough of the thesis to make the question interesting, then asks what blocks it | The author is sophisticated enough to engage a real proposal |

**Weighting [Derek's, 2026-07-26].** Bias toward **3, 5, 6, 7** — these expose or diagnose the problem rather than asking the author to supply it. Use **1** and **8** when a genuine question would advance the conversation. Use **2** and **4** selectively, when the post naturally touches meetings, time, accountability, collaboration, or visibility. Derek on family 3: *"one of your most frequently used moves."* On family 7: *"another category I'd weight heavily."*

**Statement closers are a TARGET, not an exception [P59 — reverses the v1.6.5 line].** Families 2, 3, 5 and 7 land as statements, and Derek asks for the two heaviest-weighted of them to be used most. **A statement-heavy corpus is the intended shape.** A milestone warm sign-off remains fine on a milestone post [P30/P53].

> **[P60] NO PERCENTAGE TARGETS — and why the ones that were here are gone.** v1.7 carried two: statement closers at 20–25% and the expertise-ask at 15–20%. **Both came from the SUPERSEDED first draft of Derek's 2026-07-26 email.** His rebuilt final list — the one he marked as the good/final version — drops both numbers and replaces them with "most frequently used" and "weight heavily". P59 took the *families* from the final list and the *percentages* from the draft it replaced, then propagated them into eight places across four surfaces, including a live instruction in the generation prompt. The first batch was then reported as failing a target that had never been asked for. Shares are now **reported without targets**; the number that carries signal is **which families went unused**.

#### The eight families [P61 — move descriptions only; worked examples REMOVED]

> ⚠️ These are the MOVE. There are deliberately **no example sentences here**, and that absence is the rule, not an omission — see "Why the examples are gone" below and the anchor warning after it. If you need to understand what a move sounds like, reason from the description and the post in front of you. Do not go looking for a specimen to pattern-match.

**1 — Expose the constraint, then ask beyond it.** Name the conventional solution and why it breaks down, *then* ask.

**2 — Name the default behavior and challenge it.** Surface what organizations actually do when the problem appears. *Derek: "a strong statement closer. No question necessary."*

**3 — Land a sharper diagnosis.** End on a conclusion that reframes the problem. No question.

**4 — Challenge the meeting dependency.** Question that this requires synchronous time at all.

**5 — Surface the evidence gap.** Contrast what people *say* about implementation with evidence of what they actually tried.

**6 — Challenge the measurement.** Force the conversation from activity toward observable implementation.

**7 — Expose the implementation contradiction.** Put two things the organization believes side by side and reveal the inconsistency.

**8 — Paint the alternative, then ask what's missing.** Give enough specificity that the reader has to think past the existing paradigm. Deliberately more leading than a typical LinkedIn question — Derek: *"You're not pretending you don't have a thesis."*

**Why the examples are gone [P61 — REPLACES P60's symmetric-examples remedy].** P60's reasoning was sound and its prediction was wrong. It observed that v1.7 gave worked examples to family 3 **only**, that family 3 then took 50% of the batch while example-less families 2, 4 and 8 went unused, and concluded the defect was the *asymmetry* — so it gave all eight families examples. Measured across the next 62 comments, the symmetric version did not fix either half:

- Families 2, 4 and 8 were used **zero** times **with** examples, exactly as they had been **without** them. Examples do not make an unused family reachable, which was the whole argument for keeping them.
- Text presented as a **good example** was reproduced 15 times.
- Text presented as **banned** was reproduced ~0 times: "Walk into…/Picture…/Imagine…" appeared 17 times in 45 comments before the ban and **zero** times in the 62 after it.

That asymmetry — copied when praised, never copied when prohibited — is the actual mechanism, and it had by then produced three collapses in a row (P57 onto the rubric's PASS anchors, P59 onto the family-3 example, P60 onto the family-7 and family-6 examples). Each fix relocated the collapse instead of stopping it, because each one supplied fresh text to copy. **A positive example in a generation prompt is not an illustration; it is a template with extra steps.**

So the examples are removed and the descriptions stay. Negative examples remain, and remain repeated freely throughout this document — a banned construction cannot become a template, because copying it fails.

**What this does not fix, stated plainly:** P60's second finding stands untouched. The "distance between X and Y" template appeared in **no rubric, prompt or example anywhere** — the model invented it. Deleting our text cannot reach that case, which is precisely why `check_semantic_novelty` exists as a detection layer. Removing the examples closes the copying route, not the generating-a-template route.

---

#### ⚠️ ANCHOR WARNING — read before reusing ANY closer phrasing, from any source

> **[P61] This document no longer contains closer stems to reuse — and the warning still stands, because the source material does.** Derek's source email, the calibration set, the verifier's own PASS anchors and every previously shipped comment all contain closer phrasings. This warning is not boilerplate: it is the entire lesson of P57, where three PASS anchors were copied into 27 of 45 comments and the verifier approved them *because* they matched its own examples. Anchor examples become templates unless explicitly guarded, and P61 removes the guard's easiest target without removing the need for the guard.
>
> **A closer that reuses ANY prior closer's scaffolding is a Reject on repetition grounds**, however well it reads in isolation — whether the source was this rubric, a past batch, or nothing at all. The family is what you select; the wording must be built fresh from this post's specifics.

Derek's own framing of why this matters, which is also the test: *"What have you seen work?" / "What approaches have you found successful?" / "Which strategies seem to stick?"* look different to a string comparison but **are the same rhetorical move**. Whereas *"What have you seen work?"* and *"Maybe we're measuring attendance when we should be measuring behavior"* "sound like two different people having two different thoughts." **That** is the variety being asked for.

**[P60] THE SENTENCE-FRAME RULE — the warning above was not enough on its own, twice.** P57 warned about anchors and the corpus copied them anyway. P59 repeated the warning and family 3 still collapsed onto one of its two example sentences, six times in a single batch. So state the test mechanically rather than as a caution:

> **Two closers are the same template when their FRAME matches, even if every content word differs.**
> - *"That feels less like a **training** problem and more like an **implementation** one"* and *"That reads less like a **coaching** problem and more like a **visibility** one"* are **one** template.
> - *"The **distance** between X and Y is where Z quietly turns back into W"* and *"The **space** between X and Y is where Z quietly turns back into W"* are **one** template.

Both pairs shipped on 2026-07-26. The first was copied from this rubric. **The second appears in no rubric, prompt, or example anywhere — the model invented it.** That is why the frame rule is stated as a property of the output rather than as an instruction to avoid copying: a template can be generated fresh, and a warning about anchors cannot reach that case.

**The self-test, before finalizing any closer:** *would this sentence still read naturally with another post's nouns dropped into it?* If yes, you have written a frame, not a comment. Rewrite it.

Enforcement now runs at three levels: the **family** cap (code), the **scaffold** census (code, opening bigrams), and the **frame** check (code, similarity against recent closers — reporting first, then enforcing). None of the three replaces this section's judgment; they catch what slips past it.

---

#### Carried forward from P57 — still binding

**The predictability test.** Before finalizing any closer that asks something: *can I predict how this author would answer?* If yes, it is rhetorical — a gotcha wearing a question mark — and must be rewritten. Derek's rule, verbatim: **"if you can predict the answer to your closing question, rewrite it."**

**No stock moments.** Derive any concrete moment from THIS post (their semester, their cohort, their launch date). The v1.6.4 corpus collapsed onto "October" because an earlier version of this rule listed it as an example. If the moment could be swapped into another comment unchanged, it is scaffolding, not an anchor.

**Two banned constructions, stated structurally so they outlive any phrase list:**
- **The leading binary** — two branches where one is transparently the failure ("Are you watching X, or trusting Y?"). It reads as a trap; both parties know there is only one acceptable answer.
- **The imagined-scene imperative as scaffolding** — opening with "Walk into…", "Picture…", "Imagine…". It instructs, and it was the single most-copied scaffold in the v1.6.4 corpus.

**Public-safe calibration.** Aim the challenge at the SITUATION, never at the person's competence. The "personal-stakes" form ("if a district asked you right now, would you have a real answer?") stays deferred — Derek: "challenging, which isn't always great for a public LinkedIn post."

---

#### The know-it-all guard [P55], with its boundary stated [P59 — R13]

The guard still stands: **a closer must never instruct the reader, the author, or "the room" what they should go track, ask, or measure.** "Worth asking the room what they'll actually track afterward" is still a hard Reject.

**But P59 requires the boundary to be explicit, or the guard will reject the new families it was never aimed at.** Families 2, 3, 5 and 7 deliberately land *diagnostic statements*. That is not lecturing. The line:

- **Legal — a claim about the SYSTEM.** It describes a condition the reader can agree with or dispute; nobody is assigned homework. Families 2, 3, 5 and 7 land as claims of exactly this kind by design *[P61: this previously pointed at the worked examples above, which no longer exist — the test is the property, not a specimen]*.
- **Illegal — an instruction to the PERSON:** "Worth asking your team what they'll track." "Worth thinking about what makes implementation visible." "You should be measuring behavior, not attendance." The sentence tells the author what to go do. *[P60: the "Worth \<verb\>ing" opening is now also a hard code failure in the closer slot. The generator produced one on 2026-07-26 (QID 148) and **the verifier correctly Rejected it** — the code check is defence in depth on cost grounds, catching it before a verifier call rather than after, not a gap being closed.]*

Test: **does the sentence diagnose a condition, or issue a task?** Diagnosis passes. Tasks fail. A statement closer does not fail P52(e) ("leave them wanting to continue") merely by being a statement — a sharp diagnosis invites reply precisely because the reader wants to agree, qualify, or push back.

*[P61 — supersedes P60's de-duplication rule.]* P60 moved every positive example to a single source of truth so there was one place to change it. P61 removes that place entirely: there are now **no positive closer examples in this document at all**, so there is nothing to restate here or anywhere else. The de-duplication rule is void because its subject is gone. Negative examples are still repeated freely — a banned construction cannot become a template, because copying it fails.

**A third case, and the one most easily got wrong: the inert verdict.** Derek rejected *"That visibility is the hard part, not the training day"* on 2026-07-20 — not because it instructs (it does not), but because it just asserts which part is hardest and stops. **A family-3 diagnosis must RE-CATEGORISE the problem** — hand the reader a different *name* for what they are looking at, not a firmer restatement of the point the comment already made. Re-categorise is the test — and since P61 it is the *only* thing standing here, with no example to fall back on: if the sentence does not hand the reader a different name for the problem, it fails, however sharp it sounds.

> **Open with Derek [P59].** His 2026-07-20 rejection of that line predates his 2026-07-24 instruction to use diagnosis closers, and the two sit close together. The rejection is preserved as ground truth in the calibration set and NOT overridden here — if he now reads that closer as an acceptable family-3 diagnosis, the calibration row moves on his word, not ours.

---

#### Pitch guard interaction [P59 — families 5 and 8]

Families 5 and 8 walk deliberately close to HuddleUp's own territory — making practice visible between meetings, evidence over perceptions. **That is licensed by P51 and the pitch guard (2d) is unchanged and still absolute:** never name HuddleUp, never pitch a product or service, never use first-person "we/our" company framing.

The distinction, worked:
- **Fine (thesis-sharing):** "I'm increasingly interested in how teams share practices and feedback between meetings, so meeting time can go to decisions that actually need discussion. What gets in the way of working that way today?"
- **Banned (product description):** the same sentence with "we built", "our platform", "we help districts", or the HuddleUp name in it.

Family 8 is *intentionally* more leading than a typical LinkedIn question. Derek: "You're not pretending you don't have a thesis." Having a thesis is allowed; selling is not.

---

#### Mechanical enforcement [P59 — see `src/mechanical_checks.py`]

Rules can be copied; the durable defense is code. Enforcement runs at **three** levels, because the 2026-07-26 batch proved that catching one does not catch the next:

- The generator **declares** the family (1–8) it used; the declaration persists to `Comment_Review_Queue.Closer_Move` and is logged in the run summary.
- **Enforced — family concentration:** no single family exceeds ~40% of a run, none appears three times consecutively. *[P60: the allowance is computed against the PROJECTED FINAL batch size, recomputed each row. v1.7 used the planned row count, so after 17 drops family 3 reached 50% of a realized batch while nominally under a 40% ceiling calculated for a batch that never existed.]*
- **Enforced — scaffold census:** the opening-bigram check, over a rolling 30-day window, as a backstop.
- **Reported first, then enforced — frame similarity [P60]:** each closing sentence is compared against recent approved closers; a near-match is flagged. This is the layer that catches a template the model *invented* rather than copied, which neither of the other two can see. It ships **report-only for one cycle** because its threshold is calibrated on a single batch and a false positive costs a regeneration.
- **Reported, never gated:** family histogram, **unused families**, statement share, expertise-ask share, thesis-word frequency, dash count. Shares are batch properties with no per-comment repair target — gating on them fails whole batches on arithmetic (at n=6 the only reachable statement shares are 17% and 33%), which is how B4 happens. *[P60: these are now reported with NO target attached; the two targets v1.7 carried came from a superseded draft. **Unused families** is the number that carries the signal — on 2026-07-26 it would have flagged f2/f4/f8 at zero while every other metric looked acceptable.]*

One question max is **relaxed to two** (see Hard Rule 5) — two questions are permitted when genuinely connected, as in Derek's own revision.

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

**P34's total dash ban is LIFTED at v1.7 [P59, Derek's decision 2026-07-26].** A dash used as a clause separator is now allowed, in moderation. Derek writes with them, and the ban meant the pipeline could not reproduce his own approved text; his reasoning for loosening: "Artificially prohibiting those things may actually make the automation more detectable." Bound-on-both-sides usage was always fine and remains so (drop-off, K-3, 26-27).

*History, so this is not relitigated: P34 replaced the P23 glyph cap with a whitespace test, and that construction-level design was correct — it was the total prohibition, not the test, that was wrong. The whitespace test survives as the mechanical way to identify a separator; it now feeds reporting rather than a hard fail.*

No exclamation points. Contractions fine. Imperfect rhythm good. Sentence fragments for emphasis are explicitly welcome [P59].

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
- No sentence over **30 words** (hard rule). *[RAISED from 20 at v1.7 by P59. Derek authorised "occasional longer sentences"; 20 words was the single largest mechanical drop cause across the 07-21 → 07-25 cycles and could not express his own revisions. It stays a cap, not a licence: 30 is the ceiling, not the target, and the compression-precedence rule in 3g still says the sharpest version wins.]*
- Every comment contains at least one sentence of **8 words or fewer**. *[KEPT at v1.7. Derek did not ask for this to move, and it is what protects the punchy register and the emphasis fragments he explicitly wants. Do not read the cap increase as licence to write long throughout.]*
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

**Two-pass structure is mandatory [P50].** Generation and verification are separate passes. **[P62 correction: the verification pass receives only `verifier_system.md` plus the numbered finished comments (`src/verifier.py:41-48`) — not the posts, not the drafting reasoning, not the angle notes, and NOT the Step 4 checklist as a transmitted artifact.** The Step 4 checklist and the P35.4 FAIL/PASS anchors reach the verifier only because they are INLINED into `verifier_system.md`'s own text, not because they are passed from this rubric at run time.] Rationale: P35.4, P40/P49, and P41 are meaning-level tests, and v1.4's history shows the generator judging its own drafts mid-stream passes everything mechanical and misses everything tonal (7 of 7 rejected comments were "compliant"). Verification outputs per-comment pass/fail with the failing rule named; failures go back for rewrite, and any new register-offender vocabulary is logged per P43.

### Per-comment checks
- [ ] 20–150 words [P36]
- [ ] Does not mention HuddleUp, Derek's company, or what Derek sells
- [ ] Pitch guard held: no HuddleUp name, no product/service/meeting pitch, no first-person "we/our" company framing [P51]
- [ ] Implementation-gap / visibility / sustainability territory used freely where it fits; angle grounded in ICP Playbook persona-problem framing [P51]
- [ ] Passes the P52 Hormozi five-part test: real problem found, unstated tension added, makes the author think, no pitch, opens the conversation [P52]
- [ ] Does not use "model" (use "approach" if needed)
- [ ] Does not open with "Great post!" or any sycophantic phrase
- [ ] No more than **two** questions, and the second only when genuinely connected to the first [P59; was one]
- [ ] No exclamation points
- [ ] Closer family (1–8) selected by fit and declared; governing rule applied — the question is not answerable inside the author's conventional paradigm [P59]
- [ ] Run-level: no closer family over ~35–40% of the batch, none three times consecutively [P59]
- [ ] Teacher-reading test applied on top of the P49 boundary: systems-uniformity legal, people-uniformity illegal, wrong-assumption generalizations legal [P40 + P49]
- [ ] No subject-dropped openers; at most one fronted phrase before the subject, five words max (exempt: punch fragments in the closer slot, imperatives, questions, milestone acknowledgment first lines) [P39 amended by P47]
- [ ] Milestone forward-line is a genuine arguable claim, not a well-wish; no banned filler closer [P53]
- [ ] No banned-register vocabulary; mirror exception applied only to the post's own terms [P35.1]
- [ ] No sentence over 30 words; at least one sentence of 8 words or fewer; comma rule respected [P35.2 as amended by P59]
- [ ] No abstract-nominalization subjects beyond the single topic-word exception [P35.3]
- [ ] Say-it-out-loud test passed [P35.4]
- [ ] Register set by the Pass 1 first-sentence scan before anything else, P48 firing conditions applied, matched marker logged [P42 + P48]
- [ ] Milestone posts: warm acknowledgment first, then one arguable forward claim, zero critique, zero filler closer [P30 + P53]
- [ ] Peer/consultant authors: reads as written for the audience [P31]
- [ ] Names the specific "how" in plain words — compressed, not completed [P29 + P36 precedence]

### Run-level checks
- No hook >2x. **A shared language-pattern SHAPE is allowed** [P55]; what fails is near-identical *phrasing* across comments (same words, sentence templates, transitions). Read them side by side: would it be obvious they are scripted?
- The closer is optional [P59, supersedes P55]: a closer that asks nothing is CORRECT, not a defect. Statement closers are an intended move, judged on whether the diagnosis reframes the problem — never rejected merely for lacking a question mark. When a question IS used, it must pass the governing rule (not answerable inside the author's conventional paradigm) and the predictability test. No know-it-all directives. No closer-type distribution quota [P37 removed].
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
5. ~~Never ask more than one question per comment~~ — **AMENDED at v1.7 [P59].** Up to **two** questions are allowed when they are genuinely connected (a question and its follow-on, as in Derek's own revision: "What are you seeing from attendees who actually sustain the work past October? Is there a pattern to what makes the difference?"). Three or more remains a hard fail. Two unrelated questions are still a fail — the test is connection, not count alone.
6. Never write more than 150 words [and never fewer than 20 — P36]
7. ~~Never comment on a competitor-authored post without flagging for Derek first~~ — **REMOVED 2026-07-22** with competitor suppression (field_map v1.4). Left visible, struck, because this rule outlived its deletion in code and made the generator emit a refusal instead of a comment on 2026-07-24 (QID 116).
8. Never comment after the Engage_Before date [P18]
9. ~~Never generate more than 2 comments for the same author in a single run [P21]~~ — **removed at v1.6.2.** Author frequency is enforced upstream at scoring time, not here. See project_instructions v1.6.
10. ~~Never use a dash-separated clause interruption, any glyph [P34]~~ — **LIFTED at v1.7 [P59],** on Derek's explicit decision. Dashes as clause separators are allowed in moderation. Left visible and struck rather than deleted, because this exact rule shape (a rule outliving its removal in one surface while another still enforced it) is what produced the QID 116 refusal on 2026-07-24. See 3h.
11. Never use exclamation points [P27]
12. Never reuse near-identical WORDING across a run — the same phrases, sentence templates, or transitions. A recurring *construction*, freshly worded each time and grounded in its own post, is ALLOWED and is the current target state [P22 as recalibrated by P55 at v1.6.3; the old shape-reuse reading is reversed]
13. Never let a hook repeat more than twice per run [P24]
14. Never open a sharp/critical reframe on a Personal/Milestone-register post [P30 + P42]
15. Never imply, in any wording, that teachers, students, or classrooms are uniform or interchangeable — meaning-level, judged by how a teacher would read it [P40, supersedes the P32 phrase ban]
16. Never open a declarative sentence with a subject-dropped construction, stacked fronted phrases, or a single fronted phrase over five words (exempt: punch fragments in the closer slot, imperatives, questions, milestone acknowledgment first lines) [P39 as amended by P47, supersedes the P33 phrase ban]
17. Never let a single sentence exceed **30 words** [P35.2 as amended by P59 at v1.7; was 20]. *This rule stated the sentence cap a second time, independently of 3i Check 2 — exactly the one-rule-in-two-places pattern v1.6.2 had to unpick for the author cap. Both places are now updated together; if the cap ever moves again, it moves in both.*
18. Never cross the pitch guard: no first-person "we/our" framing that sounds like HuddleUp describing its own offering. The implementation-gap / visibility / sustainability territory itself is ALLOWED and wanted — the ban is on sounding like a company selling, not on the topic [P51, REVERSES the P41 territory ban]. (Rules 1 and 2 already cover naming HU and pitching; this rule closes the "we help districts..." construction specifically.)

---

## ACCEPTANCE BAR FOR v1.6 [FM-12]

"Derek says it failed" is the same unoperationalized test this rubric keeps patching out of comments. The bar, fixed before the first live run:

- Derek approves **at least 11 of the 14** baseline-comparison comments without a register objection, AND
- **zero** comments cross the pitch guard (HU name, pitch, or "we/our" company framing), AND
- **all 4** Personal/Milestone comments land a genuine arguable claim, not a well-wish [P53].

At or above bar → ship; subsequent complaints become numbered patches, not version failures. Below bar → patch and re-run the **same 14 posts** (held constant as the benchmark set) before any live batch.

**Per-version ops checklist** *(was "pre-first-live-run … to v1.6"; generalised at v1.7 — it was written as a one-off but is actually run every version, and naming a fixed version made it read as satisfied when it was not)*: sync the Comment Rubric Cheat Sheet tab and Project Dashboard to **the current version in this file's header** [FM-10]; confirm the pipeline's generation input matches the P46 whitelist; confirm the FM-1 staleness halt is wired; confirm the P50 two-pass structure is how the project actually calls the rubric; confirm the ICP Playbooks are reachable by the generation pass [P51].

---

## NEEDS DEREK'S CALL — updated at v1.6
1. ~~Closer distribution 20/45/35~~ — RESOLVED at v1.6.3 (P37 removed), then REBUILT at v1.7: the closer is a selection among **eight families** (P59), not a single move. Derek supplied the families himself on 2026-07-26.
2. Banned-vocabulary list contents (3i Check 1) — veto or add. List is now explicitly non-exhaustive [P43].
3. ~~The 20-word sentence cap and the P47 five-word fronted-phrase limit are calibrated first guesses~~ — the sentence cap is RESOLVED at v1.7: Derek raised it to 30 (P59). The **P47 five-word fronted-phrase limit remains an open first guess** and is still unvalidated.
4. Texture caps (30/25/20) are proposals.
5. ~~**[P59]** Do the reported closer-family shares settle near Derek's targets (statement 20–25%, expertise-ask 15–20%)?~~ — **VOID at v1.8 [P60].** Both figures came from the superseded first draft of Derek's 2026-07-26 email; his final list gives no percentages. Replaced by: **do all eight families get used?** On 2026-07-26 three went unused entirely and a fourth got one comment against "weight heavily". **[P61 — this question now has half an answer, and it is not the expected one.]** P60 predicted that giving every family examples would make the unused ones reachable; measured over the following 62 comments, families 2, 4 and 8 were used **zero** times **with** examples, exactly as they had been without. Examples were never what made a family reachable, so their removal at P61 should not change family coverage either. **If families stay unused under v1.9, that confirms a generation-prompt problem to fix at the source** — still not a reason to convert reported shares into blocking checks. If coverage instead *improves* without examples, that is new information and worth telling Derek.
6. **[P60, new]** Does the frame-similarity check earn enforcement? It ships report-only. Review its flags after one cycle: if it fires only on real templates, enforce it; if it fires on genuinely distinct closers, the 0.60 threshold was tuned to one batch and needs re-deriving before it gates anything.
6. ~~Standing check from v1.4: does the dash ban make output read flat?~~ — RESOLVED at v1.7: ban lifted (P59). Superseded question: does the *loosened* style now read as Derek's own voice? Assess on the first regenerated batch.
7. **Deferred watch items** [not patched, by design]: P45 punch-closer shape variety (trigger: Derek reads only the final lines of batch 2's comments in sequence — if they rhyme, P45 lands and the punch share drops toward 30%); the P36 clustering remedy (re-derive from substance, never pad — formalize if clustering appears in a live, non-prefiltered batch); the 20-word floor exemption for Milestone comments (patch on the first forced-padding sighting).
