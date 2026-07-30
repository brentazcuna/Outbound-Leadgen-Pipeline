---
name: rubric-patcher
description: Run the HuddleUp pipeline's patch workflow whenever a rubric, scoring rule, comment rule, verifier prompt, or pipeline document needs to change. Use this skill any time Derek flags a wrong score or a bad comment ("this scored too high," "the verifier should have killed this," "why did X get Skipped"), reports an auto-skip false positive or negative, asks to "patch the rubric," proposes a new rule or exception, or asks why a post/comment was handled the way it was and the answer reveals a rule gap. Also use it for any edit to the scoring rubric, comment rubric, scrape config, field map, project instructions, verifier prompt, or the orchestrator's mechanical checks, even when the user doesn't say "patch" — an undisciplined edit to any of these is how this pipeline drifts. Do NOT use for running the pipeline, generating comments, or syncing the queue.
---

# Rubric Patcher

The HuddleUp pipeline has shipped 100+ numbered patches across four documents.
The ones that worked share a shape; the ones that caused regressions (the v1.5
territory ban, the drifted version references that needed v1.2 and v1.4 of the
project instructions to fix, the v1.6 spec that claimed a schema migration it
never shipped) each skipped a step of that shape. This skill is the shape.

Under full automation the stakes are higher than they were: there is no human
reviewer downstream to catch a bad rule. A patch that would have cost Derek an
eye-roll in review now posts to a real LinkedIn account. Work the steps in
order; do not skip ahead to writing rule text.

## Step 0 — Classify the gap before designing anything

Wrong classification produces a correct-looking fix in the wrong document.
Precedents: the "too few educators" problem was a sourcing gap (fixed in
scrape_config as Tier 2), not a scoring gap; the gist-in-sheet bug was a
write-step bug (fixed in project instructions/field_map), not a scrape limit;
Derek's "reads like a researcher" rejection was a missing register mechanism
(comment rubric P35), not weak enforcement of existing rules.

| Gap type | Symptom | Home document |
|---|---|---|
| Sourcing | Right rules, wrong posts arriving | scrape_config.md |
| Scoring | Wrong score/ACTION on a post that should have arrived | Scoring rubric (v7 line) |
| Comment voice/register/structure | Bad comment on a correctly scored post | Comment rubric (v1.x line) |
| Verifier judgment | Comment that should have been killed was approved, or vice versa | prompts/verifier_system.md (treat as a rubric change: it inlines the Step 4 checklist and P35.4 anchors) |
| Pipeline mechanics | Right decisions, wrong writes/state/timing | Project instructions + orchestrator code |
| Field semantics | A data field means something different than assumed | field_map.md |

A gap can span two homes (Patch 49 was scoring + a scrape-lane trigger). Name
every home up front; each gets its own patch entry.

## Step 1 — Root-cause with the triggering case named

Every good patch in the history cites the specific post, row, author, or
comment that exposed it (De'Shawn Washington for 43/46, Tammy Spencer for 47,
Row 132/Sara Fischer for 48). If there is no concrete triggering case, stop
and ask whether this is a real observed gap or a speculative one — speculative
rules are how the v1.5 territory ban happened, and it took a full version
reversal (P51) to undo. Premortem-sourced patches are allowed, but must be
labeled as premortem defaults for Derek to confirm against live evidence.

State explicitly what the current rules produce for the triggering case and
why. Quote the rule text that fired (or failed to fire). If the current
behavior turns out to be correct on a careful read, say so — "no patch needed,
here's the rule that covers it" is a valid outcome.

## Step 2 — Design the fix using the house patterns

These are earned lessons, not preferences:

- **Construction- and meaning-level rules beat phrase lists.** P34 (dash ban
  as a whitespace test, replacing a glyph count) is the proven fix pattern; it
  was reapplied in P39, P40, P41, P47. If the draft rule is a list of banned
  strings, ask what construction or meaning the list is approximating and ban
  that instead, keeping the list as illustrative examples (P43 pattern:
  non-exhaustive and subordinate to the principle).
- **One rule, one place, checked as early as possible.** The author cap was
  checked twice, inconsistently, until v1.6 moved it to scoring time and
  v1.6.2 deleted the duplicate. If the new rule could live at scrape,
  scoring, generation, or verification: put it at the earliest stage that has
  the information, and nowhere else.
- **Proxy rules need their proxy stated.** The private-school keyword list is
  a proxy for "serves students at a private school"; Patch 47 could only be
  designed because the proxy was named. When writing a heuristic, write down
  what it is a proxy for, so future exceptions have a principle to appeal to.
- **Exceptions default closed.** Patch 47's exception fires only on explicit
  evidence and defaults to skip when ambiguous. New exceptions should state
  their default the same way.
- **Record rejected alternatives** when the fix wasn't obvious (46 and 47
  both do this). One or two sentences each; this is what prevents the next
  session from relitigating.
- **Don't move global boundaries to fix one case.** Patch 46 explicitly
  rejected lowering the Engage threshold; it scoped a promotion rule to the
  exact composition that justified it. Prefer narrow, composition-aware rules
  over threshold shifts.

## Step 3 — Blast radius

Decide which of three classes the patch is, and say so in the patch entry:

1. **Codifies existing practice** (48, 49): no scores change. Write "no
   rescore needed" with the reason.
2. **Narrows only** (47 narrowed an auto-skip): rescore just the population
   the narrowing touches, and verify nothing was newly excluded.
3. **Can change prior scores or tiers** (43, 45, 46): rescore the affected
   population before shipping. The 87-post rescore for 46/47 is the
   precedent; it caught the Barbara Davidson promotion and the two
   Patch-30-masked promotions that would otherwise have been surprises later.
   Report per-row tier changes, name any true side effects, and flag for
   Derek any side-effect row that would justify reverting.

Under automation, add a fourth check: **does the patch change what posts?**
A comment-rubric or verifier patch can flip past Approve/Reject outcomes.
If the re-run verdicts on the calibration set (see Verifier calibration
below) change, that is blast radius and gets reported the same way.

## Step 4 — Write the patch

Number it (next integer in that document's own sequence — each document has
its own). The entry follows the house format:

```
### Patch N — <one-line title>

**Gap identified:** <triggering case, current behavior, why wrong>
**Resolution:** <the rule, stated fully enough to apply without this entry>
**Rejected alternatives:** <when non-obvious>
**Verified blast radius:** <class 1/2/3 result, per Step 3>
**Location:** <every section of the document body that changed>
```

Then change the document BODY everywhere the rule lives, not just the log.
The v1.2 and v1.4 project-instruction fixes both exist because a patch log
claimed a change the body text didn't reflect. After editing, grep the whole
document for the old rule text and stale version strings.

## Step 5 — Cross-surface sync (the step automation added)

A rubric now lives in four places. A patch that updates fewer than four forks
the pipeline silently:

| Surface | What to update |
|---|---|
| Project knowledge files | The patched .md itself (new version in header + patch log) |
| Orchestrator repo | `rubrics/<file>.md` (vendored copy) — and see the code-boundary check below |
| Spreadsheet | Comment Rubric Cheat Sheet tab + Project Dashboard version lines (FM-10) |
| Version pins | project_instructions' TASK ROUTING references; `RUBRIC_VERSION` / `SCORING_RUBRIC_VERSION` in `src/core.py` |

**Code-boundary check, every comment-rubric or verifier patch:** some rules
are enforced in code, not prompt. If the patch touches word counts, the dash
ban, banned vocabulary, sentence caps, question/exclamation limits, opener
regexes, or run-level length clustering → `src/mechanical_checks.py` must
change or the orchestrator ignores the patch. If it touches the Step 4
checklist, the P35.4 anchors, or any meaning-level test → 
`prompts/verifier_system.md` must change (the checklist is inlined there, not
loaded from the rubric), and that makes it a verifier version bump.

**Run the surface preflight before claiming deployment.**

```
python -c "from src.surface_preflight import check_surfaces; print(check_surfaces())"
```

It mechanically checks what this step asks you to sync by hand: version pins
agreeing across `src/core.py`, the rubric header and the filename; the
`{{RUBRIC}}` substitution actually happening; `verifier_version` matching the
identity in `prompts/verifier_system.md`; banned-vocabulary parity; and
numeric thresholds in prose matching the constants that enforce them. The
output should match `KNOWN_SURFACE_PROBLEMS` in `tests_logic.py` — a new entry
means this patch forked a surface. It does NOT check the spreadsheet, and it
cannot tell you whether a rule the rubric claims is "rejected in code" really
is; both remain yours. See `docs/comment_construction_guide.md` for the full
surface map, the canonical-source rule, and what the preflight does not cover.

**Deployment status line, always.** End the patch entry with either
"Deployed: live-verified <date>, <what was checked>" or "Documentation only —
NOT deployed". The v1.6/v1.6.1 incident (a specified schema migration that
never ran, discovered only by live-verifying) is why this line is mandatory
and why "deployed" claims require a read-back, not an assumption.

## Verifier calibration (required for any verifier prompt change)

The verifier is the human reviewer's replacement; changing its prompt is
changing the reviewer. After any edit to `prompts/verifier_system.md`:

1. Bump `verifier_version` in the repo default and the Config tab (audit rows
   must trace to the verifier version that decided them).
2. Re-run the new verifier against the calibration set: `calibrate_verifier.py`
   (repo root), a standalone script — separate from `write_decisions()`, never
   writes to the sheet — that calls the real `src.verifier.verify_batch()`
   against 18 rows with known decisions (Queue_IDs 1-18): rows 1-5 live-sourced
   from the sheet, 6-9 (P55 closers), 10-13 (P57 closers), 14-17 (P59 families),
   18 (P60 frame reuse). The set grows with each rubric line it has to cover;
   read the file's own docstring for per-row provenance and for the two
   deliberate known exceptions (row 2's P35 mirror, row 7's P60 mechanical
   death) before treating any row as a clean invariant. Expected
   outcomes match the human record with one deliberate inversion — Christie
   Schutz Vincelli's Reject was a TEST rejection on a comment the reviewer
   called fine, so the correct verifier verdict there is Approve. A verifier
   that rejects it is over-strict, not accurate.
   - **How to run it:** requires `ANTHROPIC_API_KEY` (one live, billed call —
     single batched request; at 18 rows ~5.7k input tokens — the verifier
     system prompt alone is ~3.6k, and `_system_blocks()` marks it
     `cache_control: ephemeral`, so repeat runs read it from cache. Still
     single-digit cents).
     Two supported paths: (a) a session-scoped local env var
     (`$env:ANTHROPIC_API_KEY = "..."` / `export ANTHROPIC_API_KEY=...`,
     never `setx` — no persistent local credential), or (b) the
     `workflow_dispatch`-only GitHub Actions workflow at
     `.github/workflows/calibrate-verifier.yml`, which reads the key from
     GitHub's secrets vault and never exposes it locally. Prefer (b) when
     avoiding a new local credential-exposure surface matters more than
     iteration speed. Trigger once (`gh workflow run calibrate-verifier.yml`)
     and confirm run-count via `gh run list` before assuming success —
     don't re-trigger on a failure without investigating first, since a
     failed run may still have incurred cost.
   - **Current baseline (2026-07-26, run `30181185754`, verifier_v5 / rubric
     v1.8):** 18/18 PASS, Christie inversion honored (Reject in the sheet →
     Approve from the verifier, as expected). This is the baseline every future
     recalibration is compared against. It supersedes the 5/5 result of
     2026-07-19 (run `29698423550`), which predates rows 6-18 and three
     verifier versions.
   - **18/18 is one joint sample, not 18 independent trials.** All rows are
     decided in a single batched `complete_json` call at API-default
     temperature, so the headline number is a single draw. `calibrate_verifier.py
     --stability K` re-runs the batch K times at fixed configuration and reports
     per-row flip rates; a flip there is sampling noise, because the prompt did
     not change between runs.
   - **Row 14 flipped once, then held.** The K=10 sweep (run `30189251539`)
     found row 14 — P59 family 3, the diagnosis closer in Derek's own wording —
     at 9 Approve / 1 Reject. A confirmatory K=25 sweep (run `30190734724`)
     returned **25/25 Approve**, all 18 rows unanimous. Best estimate is
     therefore **0/25, 95% CI [0%, 13.7%]** — low single digits, not the "~10%"
     an earlier version of this section claimed from that single observation.
     Report the confirmatory run alone; the K=10 result is how the row was
     found, and pooling the sample that made you look biases the rate upward.
     **Rare is not never:** a recalibration returning 17/18 with row 14 as the
     miss is more likely this than a regression, so check whether the verifier
     prompt actually changed before opening a hunt.
   - **Two lessons from that episode, worth more than the row itself.** First,
     a flip rate is close to useless without the rule that fired: the K=10 sweep
     discarded `failing_rule`, so the claim "row 14 dies for want of a question
     mark" was inferred from the row's purpose and never measured. The harness
     now carries `failing_rule`. Second, decide what each outcome will mean
     *before* the confirmatory run. Row 14's disposition — zero Rejects maps to
     "record it, raise nothing with Derek" — was fixed in advance precisely so
     the result could not be bent back toward the conclusion already written.
   - **Row 4 (Diana P.) is settled — do not re-litigate it.** It Rejected under
     v3 (run `30061856615`) and v4 (run `30177792867`) and Approves under v5,
     which for a while read as a borderline row flipping 2-1. Held at fixed
     configuration it returned Approve **10/10 and then 25/25** across both
     sweeps — 35 consecutive Approves. The variable across those three
     historical runs was the verifier prompt itself, not chance. Row 4 is
     prompt-sensitive but sample-stable, so v5's Approve is reproducible and
     there is no standing P40/P49 question. Re-measure if the verifier prompt
     changes; not otherwise.
3. Any changed verdict vs. the previous verifier version is blast radius:
   report it per Step 3 before the new version decides a live batch.
4. The calibration set grows: when Derek ever overrides an automated verdict
   by hand, that row joins the set with his verdict as ground truth.
5. If the result comes back clean (matches the baseline / no unexpected
   verdicts), that's sufficient — do not add ensemble checks, extra
   calibration examples, or defensive rubric expansion speculatively. Added
   complexity to a verifier that's already calibrated correctly just adds bug
   surface. Only harden the specific gap a real disagreement reveals.

## Worked examples

Read `references/patch_examples.md` when drafting a patch entry — it contains
three annotated house-standard examples (46: the gold-standard entry with
rejected alternatives and a full blast-radius report; 47: exception design
against a proxy rule; v1.6.2: consolidating a rule checked in two places) and
one annotated failure (the v1.5 → v1.6 territory-ban reversal) showing what a
speculative rule without a triggering case costs.

## Output

Deliver, in order: the classification (Step 0), the root cause with the
triggering case (Step 1), the patch entry in house format (Step 4), the
blast-radius result (Step 3), and the four-surface sync checklist with each
surface marked done / pending / not-applicable-and-why (Step 5). If any
surface is pending on the user (e.g., the sheet tabs, a repo push), list it
as a named handoff item rather than marking the patch complete.
