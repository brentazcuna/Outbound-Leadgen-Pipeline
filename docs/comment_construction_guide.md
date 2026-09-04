# Comment Construction Guide 0.1

**Last updated:** 2026-07-29

## Purpose

This is the counterpart to the HuddleUp **Construction Guide**, which governs how projects are authored. This one governs the surfaces that decide how a LinkedIn comment gets written.

It deliberately does **not** cover how to change a rule. That is `.claude/skills/rubric-patcher/SKILL.md`, which is already the pipeline's equivalent of the Construction Guide's change-management sections — gap classification, blast radius, four-surface sync, verifier calibration, and a mandatory deployment line. Nothing here supersedes it. Construction Guide §21 forbids creating contradictory guidance, so where the two overlap, the skill wins and this document points at it.

What this covers is the part the skill assumes and never states: **what the surfaces are, who reads them, which one is canonical, and what is mechanically verified.**

---

## 1. The surface map

Six things shape a generated comment. They are not equally visible, and two of them surprise people.

| Surface | Read by | Reaches the model? |
|---|---|---|
| `rubrics/comment_rubric_v1_20.md` | `src/generation.py:38`, injected at `:268` | **Yes — the whole file, verbatim** |
| `prompts/generation_system.md` | `src/generation.py:39`, used at `:267` | **Yes** — the host prompt; carries the `{{RUBRIC}}` placeholder |
| `prompts/repair_system.md` | `src/generation.py:40`, used at `:411` | **Yes**, on the repair attempt only — deliberately **no rubric embed** |
| `prompts/verifier_system.md` | `src/verifier.py:42` | **Yes** — the verifier pass |
| `src/mechanical_checks.py` | `src/generation.py:458-462` | No — the only **hard gate**; code, not prose |
| Config tab (Google Sheet) | `src/config.py` | No — runtime knobs, human-editable with no PR, review, or history |

Two facts worth stating plainly because neither is obvious from reading the files:

- **`rubrics/field_map.md` is read by no code at all.** It is cited only in Python comments. Its rules were hand-transcribed into `src/scoring.py` and `src/apify_client.py`. It is documentation that looks like configuration, which is the most dangerous kind.
- **The repair pass runs on a different prompt.** A comment that fails a mechanical check is edited under `repair_system.md`, which restates the constraint set in its own words. If that restatement drifts from `mechanical_checks.py`, repair fixes one rule by breaking another, and nothing detects it.

---

## 2. Canonical source

**The rubric file's own header is the version of record.** `comment_rubric_v1_20.md`'s header already says so; this document makes it a rule rather than an aside.

Everything else is a replica and must be synced to it:

- `RUBRIC_VERSION` in `src/core.py:84`
- the version encoded in the filename
- the Comment Rubric Cheat Sheet tab and Project Dashboard in the sheet (FM-10)
- the docstring pin at the top of `src/mechanical_checks.py`

On conflict, the header wins and the replica is wrong. The first three are now checked mechanically (§4). The sheet is not, and remains the weakest link — the Project Dashboard has been observed showing v1.7 / verifier_v4 against an actual v1.9 / verifier_v5.

**Google Sheets are not a source of truth in this pipeline**, which is the reverse of the Construction Guide's arrangement and worth internalizing. The sheet holds *state* (queue rows, scores, Config knobs), the repo holds *rules*. A rule that exists only in a sheet cell has no review, no history, and no test.

---

## 3. Audience separation

This is the rule the current rubric breaks, and it is the direct analogue of Construction Guide §18 and §30, which forbid configuration metadata reaching participants and require leader notes to stay visually distinct from participant copy.

**A model-facing file carries instructions the model must follow. Nothing else.**

Of `comment_rubric_v1_20.md`'s ~137,500 characters, roughly **42% is not an instruction**:

| Content | Size |
|---|---|
| `## PATCH LOG` | 31,763 chars |
| Four `WHY vX EXISTS` sections | 6,920 chars |
| `NEEDS DEREK'S CALL`, `ACCEPTANCE BAR`, `OPEN ITEM` | 4,328 chars |
| Inline archaeology — struck rules, bracketed patch attributions, the "why the examples are gone" essay | scattered |

All of it is sent to the model on every generation call. This is not a cost argument; the cache makes it cheap. It is a **dilution** argument, and the rubric makes the argument against itself at line 25, describing a rule that "stayed buried in the ~400-line rubric embed, where instruction dilution loses it."

**Target state:** provenance moves to a sibling document (`docs/comment_rubric_patch_log.md`), and the rubric carries rules plus a pointer.

### Resolving the counter-principle

The rubric currently argues the opposite, and the argument is a good one. Hard Rules 7 and 10 are struck rather than deleted, and `:521` explains why: *"this exact rule shape — a rule outliving its removal in one surface while another still enforced it — is what produced the QID 116 refusal."* Keeping the corpse visible was the available defence against silent drift.

It is no longer the only one. **A struck rule may move to the archive once a mechanical check enforces the parity it was guarding.** The visibility was a proxy for verification; where verification now exists, the proxy is redundant. Where it does not, the struck rule stays.

That ordering matters: build the check first, then remove the scar tissue. Not the reverse.

### Blast radius

Relocating the patch log is **Class 3** under `rubric-patcher` Step 3 — it can change output. 43 of the 53 patch sections are cited from the rules body, four of them instructing the model to write a patch number into a field Derek reads (`"Hiring post — excluded from engagement (Patch 51)"`). It needs an A/B on the `test_stem_ablation.py` harness before it ships, not a bulk delete.

---

## 4. Preflight

`src/surface_preflight.py` is the mechanical layer. It runs in CI via `tests_logic.py`, costs nothing, and is **not** on the runtime path — a surface inconsistency fails the build, it does not halt a live cycle.

### What it guarantees

1. `{{RUBRIC}}` exists in the host prompt and the substitution actually happened. *Without this, renaming the placeholder ships a prompt containing no rubric, and the cycle completes normally.*
2. `RUBRIC_VERSION`, the rubric header, and the filename agree.
3. The `verifier_version` default matches the identity declared in `verifier_system.md`.
4. Every rubric-banned term that is checkable as a plain, unqualified substring is present in `BANNED_VOCAB`. Mirror-marked (`automaticity*`) and sense-qualified (`diagnostic (noun/metaphor)`) cells are excluded by design — `mechanical_checks.py:52` says the code list is deliberately non-exhaustive for exactly those.
5. The `### Calibration Reference` heading exists in the scoring prompt. *`src/scoring.py:47` finds it by string search; if absent, calibration anchors ship silently into the live prompt.*
6. Numeric thresholds stated in rubric prose match the constants that enforce them.

### What it does not guarantee

- **That a rule claimed to be enforced actually is.** Two surfaces state that a scaffold and the leading binary are *"rejected in code"*. No such check exists. Detecting this needs a registry mapping claims to checks; until then it is a review responsibility.
- **That the rubric does not contradict itself.** The run-level checklist still requires "every closer is a genuine Alex question," reversed by P59 three sections later. That is rule content, and it belongs in a patch, not a linter.
- **That code matches prose in meaning.** P54 says a failing batch "must not be written to the sheet"; `src/generation.py:334-337` declines to gate and says so. Both are deliberate; only a human can decide which is right.
- **Anything about the sheet.** Cheat Sheet and Dashboard drift is invisible to CI.

### The baseline is debt

`KNOWN_SURFACE_PROBLEMS` in `tests_logic.py` freezes the problems that exist today. The assertion is **equality, not subset** — a new problem fails the build, and a problem that has been fixed but left in the list also fails. The set cannot rot, and it is meant to shrink.

Two entries as of 2026-07-29:

- `banned-vocab parity: rubric bans 'edge case' but BANNED_VOCAB does not` — genuine drift. The term is unqualified and not mirror-marked; nothing prevented it from being added.
- `threshold parity: closer-family share stated inconsistently in rubric ('~40%' vs '~35-40%')` — prose against prose, so it needs a patch rather than a code change.

Do not add to this set to make a build green. Adding an entry is asserting the defect is acceptable.

---

## 5. Capturing what a patch teaches

Construction Guide §14 classifies decisions `[PROJECT]` / `[GUIDE]` / `[BOTH]` so reusable knowledge does not stay trapped in one customer's project. The same failure mode exists here: a lesson learned while writing a patch gets buried in that patch's entry and the next session re-derives it.

Classify every lesson from a patch as:

- **`[PATCH]`** — applies only to this rule. Stays in the patch entry.
- **`[SKILL]`** — a reusable technique or trap. Goes to `rubric-patcher/SKILL.md`.
- **`[BOTH]`** — record in the patch, promote the general form to the skill.

A worked example, from the 2026-07-29 frame-metric work. P61 removed eight worked example stems and reported copying at 4-of-20 → 0. The measurement was real but narrow: `stem_reuse()` compares the **closing sentence only**, and by **string similarity**, so it was blind to a mid-comment paraphrase of the same rhetorical move. A wordlist-free check found the frame in 14 of 20 comments in the WITH arm against 1 of 20 without.

- `[PATCH]`: P61 works — ship it.
- `[SKILL]`: **a metric scoped to one sentence and one comparison method cannot see a monoculture that moves.** Pair any wordlist check with a wordlist-free one, and state which part of the text each looks at.

That second line is worth more than the first and would have been lost in a patch entry.

---

## 6. Known gaps

Recorded so they are not rediscovered as surprises.

- **No codified approval.** Nothing in code distinguishes an approved rubric from an unapproved one. Approval is conversational and retrospective — Derek's decisions live in prose inside the patch log. A `rubrics/APPROVALS.md` checked by preflight would close this; deferred by decision on 2026-07-29.
- **`calibrate-verifier.yml` is `workflow_dispatch`-only**, so editing `verifier_system.md` never triggers the calibration the skill requires.
- **Config tab values have no review path.** `regen_max_cycles`, `verifier_kill_rate_breaker`, and `generation_enabled` change generation behavior and are editable by anyone with the sheet.
- **Rules stated in prose but enforced nowhere:** the Hormozi five-part test, teacher-uniformity, the P35.4 anchors, opener structure, the predictability test, texture caps. These rely on the verifier's judgment. That is a legitimate design choice — but it should be a choice, not an assumption, and the rubric should not describe them as enforced.
- **No internal-contradiction check.** `check_surfaces()` verifies the four surfaces AGREE WITH EACH OTHER (parity); nothing verifies a single surface is internally consistent — that one rule does not contradict another. This is how P110's gap survived: `generation_system.md:14` applied the P52 Hormozi test ("add unstated tension, make them reconsider") to *every* draft while the win-handling rules (:33/:49) forbade exactly that on a celebration, and no check could see the collision. **The discipline that closes it (apply on every patch): any rule carrying a universal quantifier — "every comment," "always," "before returning," "each draft" — must state its register/other exceptions inline.** An unscoped universal is the tell. A mechanical aid — a lint that greps the model-facing surfaces for universal-quantifier phrases and lists them for a human to eyeball against the register table — can surface every candidate but cannot judge contradiction (that is semantic, the same limit the antithesis / two-branch rules hit); tracked as a separate small ticket (#407), not a preflight leg yet.

---

## 7. Change management

See `.claude/skills/rubric-patcher/SKILL.md`. Every edit to a surface in §1 goes through it: classify the gap, name the triggering case, design against the house patterns, establish blast radius, write the numbered patch, sync all four surfaces, and end with a deployment status line.

Add one step: **run `python -c "from src.surface_preflight import check_surfaces; print(check_surfaces())"` before claiming a patch is deployed.** If the change added a problem, the deployment line is not yet true.
