# Working on this pipeline

This file carries only what a session **cannot** derive by reading the code.
Everything here exists because getting it wrong has cost a real regression.

The comment rules themselves are NOT here and must never be copied here — see
"Do not add a fifth surface" below.

## Live state — check before assuming

**Read these from the sheet's Config tab, not from the code.** The code defaults
are deliberately the OPPOSITE direction (fail-open: a missing Config row must
not silently disable a stage), so inferring live state from `src/config.py`
gets it backwards. `sheet-maintenance.yml` with `mode=report` prints them and
writes nothing — that is the cheap way to check.

Measured 2026-08-02, run `30735963170`:

| Key | Live | Note |
|---|---|---|
| `pipeline_enabled` | `TRUE` | |
| `generation_enabled` | `FALSE` | nothing is generated |
| `daily_post_cap` | `0` | nothing is posted |
| `verifier_enabled` | **absent** | falls back to the code default, `TRUE` |
| `verifier_version` | `verifier_v7` | **code default is now `verifier_v8` (P75) — see below** |
| `breaker_tripped` | empty | no latch |

- **`verifier_enabled` being absent means Stage 4 is NOT paused.** An operator
  pause was built for it in July and never switched on; anything claiming
  "Stage 4 is paused" is repeating an intention, not a measurement. Since P71
  the stage cannot reject anything anyway (see below), so `TRUE` is probably
  right — but it is true by omission, which is not the same as by decision.
- Do not flip `generation_enabled` or `verifier_enabled`, or raise
  `daily_post_cap`, without being asked. `sheet_maintenance.py` refuses to
  touch any of them in either mode, for that reason.
- **The Config tab is authoritative at runtime and nothing keeps it in step
  with the code by itself.** `verifier_version` sat at `verifier_v5` through
  the v6 bump because `check_verifier_identity` compares the code default to
  the prompt and cannot see the sheet. **It is out of step again as of P75**
  (sheet `verifier_v7`, code `verifier_v8`), and this one is not deferred by
  the pause: Stage 4 is gated only by `verifier_enabled`, which is absent and
  therefore TRUE, so any pending row gets stamped with a version that did not
  judge it. Hand-edit the cell to `verifier_v8`.
- **Stage 4 is ADVISORY as of P71.** It writes `Approve` for every comment
  unconditionally and returns a wording-reuse flag; it cannot kill a comment.
  Seven of its eight tests were duplicates of rules in
  `prompts/generation_system.md` and were cut. **The cost is recorded as V1 in
  the defect register:** those seven meaning-level rules now have exactly one
  enforcement locus, the generator's own compliance, and nothing downstream
  re-checks them. If comment quality degrades, look there first.
- **B1 now trips on the FLAG rate, not the kill rate** — the kill rate is
  structurally `0.0` forever, so a breaker keyed to it could never fire.
- The account owner is **Derek Luebbe**. Decisions about his own voice are his,
  not ours — when a rule is a taste call rather than a defect, surface it,
  don't settle it. **Check `unipile_account_id` before claiming where a comment
  would land:** as of 2026-08-02 it points at Brent Azcuna's testing account,
  not Derek's. That changes the risk of any posting change and is a cell edit
  away from changing back.

## Do not add a fifth surface

Four surfaces are model-facing and must agree:

| Surface | Reaches the model as |
|---|---|
| `rubrics/comment_rubric_v1_XX.md` | embedded **verbatim** into the generation prompt (`{{RUBRIC}}`, `src/generation.py:291`) |
| `prompts/generation_system.md` | the generator's system prompt |
| `prompts/repair_system.md` | the mechanical-repair pass |
| `prompts/verifier_system.md` | the verifier's system prompt |

`src/surface_preflight.check_surfaces()` mechanically checks parity across
them (7 checks). Anything stating a rule **outside** those four has no parity
check and will drift silently — that is the QID 116 mechanism (a rule
outliving its removal in one surface while another still enforced it) and the
reason for the v1.2 and v1.4 project-instruction fixes. This file is not a
place to restate a rule; link to where it lives.

**Not every rule lives on all four.** `prompts/verifier_system.md` deliberately
no longer states the eight closer families — P71 removed that test from it — so
`check_closer_family_names` compares the other two surfaces and **inverts** for
the verifier: it asserts the list is ABSENT there. Putting it back would be a
fourth copy that nothing compares, which is the same drift mechanism wearing a
helpful face. The check will tell you; read what it says before "fixing" it.

## Editing rules

- **Every rubric, prompt, or mechanical-check edit goes through the
  `rubric-patcher` skill.** Not "when it's a big change" — always. An
  undisciplined edit to these files is how this pipeline drifts.
- **Read `docs/comment_defect_register.md` before contradicting a documented
  finding.** It is the record, and it has been right against a later,
  more confident diagnosis (see C7b).
- Prose in a rubric is not enforcement. If a rule is not in code or in a
  model-facing surface, say so explicitly rather than implying it is enforced.

## Verification

- **`KNOWN_SURFACE_PROBLEMS` (`tests_logic.py`) is a frozen equality baseline,
  not a TODO list.** Adding an entry asserts the defect is acceptable. Never
  add one to make a build green.
- **Green alone proves nothing.** Mutation-verify every new check: break it
  deliberately and confirm a named test fails. Verify by **diffing the file**,
  not by trusting a success counter — a mutation that renames a symbol raises
  instead of changing behaviour and reports a false SURVIVED, and a regex
  applied to a whole file hits the first match anywhere, not the one you meant.
- A boundary asserted in rubric prose is not tested until a test discriminates
  it. P70 shipped a stem-matching mutant that survived the entire suite because
  the boundary existed only in prose.
- `run_suites.py` floors are minimums. Raise them when adding tests; lowering
  one is a deliberate, explained edit.

## Writing rules for the model

- **P61 — never put a worked positive example in a model-facing surface.**
  Measured: example text was reproduced **15 times across 62 comments**, against
  ~0 for banned text. Examples become templates. Negative examples are safe (a
  banned construction cannot become a template — copying it fails).
- The same applies to illustrations inside a prohibition: P68 found that every
  place telling the model not to import meeting vocabulary named meetings to
  make the point, and that was the import.
- **Exceptions default closed.** An exception fires only on explicit evidence
  and takes the safe branch when ambiguous.
- **State a proxy as a proxy.** A heuristic gets a written note saying what it
  approximates and what it knowingly misses, so future exceptions have a
  principle to appeal to rather than a pattern to argue with.

## Cost

`test_stem_ablation.py` and `probe_generation.py` make **live billed API
calls**. Never run either to "check something quickly" — confirm first.

## Where to read next

`docs/comment_construction_guide.md` — the full surface map, the
canonical-source rule, and what the preflight does **not** cover. Read it
before touching any of the four surfaces. Referenced deliberately rather than
`@`-imported: an import would load its ~2.9k tokens into every session, and it
is only needed when actually editing a surface.

