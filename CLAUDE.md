# Working on this pipeline

This file carries only what a session **cannot** derive by reading the code.
Everything here exists because getting it wrong has cost a real regression.

The comment rules themselves are NOT here and must never be copied here — see
"Do not add a fifth surface" below.

**Closed-incident forensic detail lives in
`docs/claude_md_forensics_archive_2026-08-26.md`, not here** — the posted-count
saga, the 08-08 cap overshoot investigation, old-cron reliability tables, the
SMTP history. This file keeps the durable guardrail each of them produced; read
the archive only when an investigation needs the blow-by-blow. **Current effort
and working state live in pinned GitHub issue #319 ("Control panel") and
memory**, not in this file.

## Live state — check before assuming

**Read live state from the sheet, not from the code** — code defaults are
deliberately fail-open (the OPPOSITE direction — a missing Config row must not
silently disable a stage), so inferring from `src/config.py` gets it backwards.

**Session-start ground truth for pipeline work — run these, don't trust this
file for live values:**
- **`sheet-maintenance.yml mode=report`** (or `SHEET_MAINT_MODE=report python
  sheet_maintenance.py`) writes nothing and **prints the WHOLE Config tab** —
  every BLOCKED key PLUS pacing, `breaker_tripped`, `unipile_account_id`, and
  every other key (`report_config` dumps all unmanaged keys `[read-only here]`).
  This is the one-shot live-state check. (It was fixed after the 2026-08-04 gap
  where a hidden pacing cell let a PR ship inert defaults — the report that
  "only showed five keys" no longer exists; do not reintroduce that claim.)
- **`account-health.yml`** resolves `unipile_account_id` to the actual identity
  (whose account posts) — a measurement, not an inference.
- **`discrepancy-census.yml`** gives the posted-today / per-ET-day counts.
- The latest Run_Log row (or newest `daily_cycle` run) gives last-cycle status.
  If the `D1_TABS` repo variable lists `Run_Log`, that row is in Cloudflare D1,
  not the (frozen) Sheets tab: `d1-tab.yml mode=tail`. See
  `docs/d1_migration_plan.md` ("Run_Log cutover").

That sequence is the whole picture in ~three read-only dispatches; reading the
Config tab cell-by-cell is a fallback, not the primary path.

**`pipeline_enabled` has toggled unmeasured multiple times while this file
asserted a fixed value** (paused → live → paused → live across August; read
`FALSE` on 2026-08-24). A `FALSE` master switch makes every cycle a no-op —
`daily_cycle` exits early with a red "failure" that is really the pause
(`pipeline_enabled FALSE: nothing runs`). **NEVER trust a cached value — re-read
the Config tab every session.** As of the 2026-08-25/26 handoffs the pipeline is
**PAUSED**; confirm before assuming. See memory `pipeline-paused-2026-08-24`.

### Config-key guardrails (re-read the tab for live values)

- **The five BLOCKED keys move only by deliberate hand edit** —
  `sheet_maintenance.py` refuses them in both modes. Do NOT flip
  `generation_enabled` / `verifier_enabled` or raise `daily_post_cap` without
  being asked.
- **`daily_post_cap` and `unipile_account_id` are A PAIR.** The cap (live **45**
  as of 2026-09-11 — re-read the tab, it has been 25 and 45 at different times)
  is safe only because posting lands on **Brent's TESTING account**. If the
  account ever moves to Derek, the cap stops being safe and must be re-decided in
  the same breath. NOTE the cap sits far above eligible supply (~11–30/day), so a
  full daily batch cannot be made diverse and B4 fires routinely — see the B4
  entry below; the cap-vs-supply size is Derek's open voice call (#433, noted in
  issue #319), not a bug to patch by loosening rules. `unipile_account_id` is the single highest-consequence cell in the
  sheet. Staying on the testing account is Brent's decision (2026-08-03), asked
  and confirmed — NOT an unfinished migration; do not "finish" it. Measure the
  identity via `account-health.yml`, do not infer it; Derek's account ID is not
  in this file and should not be written into it.
- **`regen_max_cycles` is sheet-defined (the sheet wins).** Attempt ladder =
  `max_cycles + 1`. Raising the regeneration budget is a CELL edit — changing the
  `raw.get()` default alone is completely inert and every test still passes.
- **These are CODE constants, NOT Config keys** (editing them is real, not
  inert): `CLOSER_CENSUS_RECENT_COMMENTS`, `CLOSER_MAX_REUSE`,
  `CLOSER_FAMILY_MAX_SHARE`, `MAX_POSTS_PER_WAKE`. The error is asymmetric —
  assuming a key is code when the sheet defines it ships an inert patch with a
  green suite and a title claiming a change (PR #54); assuming it is
  sheet-defined when it is not sends you editing a cell that does not exist.
  Check before patching any tunable.

**Changing a `raw.get()` default in `src/config.py` is a NO-OP for any key the
sheet defines** — the sheet always wins, and no test can see the sheet. Before
merging anything that edits a default, read the Config tab and check whether that
key exists there; if it does, the code change is documentation and the sheet
edit is the real change. (This is how PR #54 nearly shipped inert while its title
claimed ~25/day.)

**Pacing (re-read the tab for live values).** `posting_window_end` is `23:59`,
NOT `00:00`, **deliberately** — `_inside_window` builds `end` from today's date
and tests `start <= now <= end` with no midnight wrap, so `00:00` sorts *before*
`posting_window_start` and the window is empty every instant of every day (the
poster exits every wake out-of-window, silent, green, no alert). Do not "tidy"
it. **A pacing-cell change silently rewrites what every cap means — re-derive
from the Config tab, never edit a derived throughput number in place** (this has
been wrong in both directions from carried-forward derivations).

### Durable mechanism guardrails

- **Posted count is a one-dispatch measurement — RUN it, don't re-derive it**
  (re-derivation has been wrong four times, always too low):
  ```
  gh workflow run discrepancy-census.yml --ref master
  ```
  `census_discrepancies.py` counts through `ledger.counts_as_posted` (a row
  counts if EITHER status or evidence says posted) and buckets by ET day;
  read-only by construction (carries only `GOOGLE_SERVICE_ACCOUNT_JSON`).
  **Timestamp any queue claim with when it was measured, or don't write it
  down** — the queue is long, posted rows aren't at the end, it changes under
  you while you read.
- **Cap counting (`src/ledger.py`): every count is the UNION of `Posted_Status`
  and posting evidence (`Posted_Comment_ID`)**, so no single source can LOWER a
  count. **Do NOT reintroduce `max()`** — max equals union only when one set
  contains the other; a day with both an evidence-only and a status-only row
  undercounts and the cap fails to bind. **The pacing code is correct — DO NOT
  patch it**; the 08-08 overshoot was an overwritten count fed to a working
  gate, not a pacing bug.
- **The supersede/reset path is OURS, not external.** Hand-writing `Skipped:
  superseded (...)` over `Posted_Status` is the documented manual-reset path (run
  by prior triage sessions, mostly logged in Run_Log `TRIAGE` rows — but not
  always; a missing entry is not proof no edit happened). A `Failed:` attempt
  consumes NO cap slot. If status and evidence ever disagree, the poster opens a
  GitHub issue naming the rows — **repair the rows, do not widen the filter**;
  evidence-without-status is never benign. See memory
  `supersede-writer-identified-as-p78-sweep`.
- **Prefer the sheet to run summaries for a posted count, with one caveat:** the
  sheet is authoritative for what the *cap counts*, but when the two artifacts
  disagree (as on ET 08-08) reconcile them — neither is authoritative alone.
- **Post 422 failures are external and permanent** (author deleted / privated /
  restricted the post); the row is correctly never retried, and a success after
  one keeps B2's consecutive-failure count at 0.
- **B4 (regeneration exhaustion, >50% of a batch dropped) is a NON-LATCHING
  ALERT, not a halt** (#433, PR #444, 2026-09-11). It NEVER latched
  `breaker_tripped`; before the fix it `raise`d inside `generation.run()`, which
  aborted the cycle BEFORE Stage 4/5 ran, so the clean survivors never became
  postable and posting halted with the red cycle (ET 2026-09-09..10: 49 survivors
  stranded, posting to zero; recovered via `recover-verify-sync.yml` / PR #443).
  Now `generation.run()` returns `b4_tripped`/`b4_detail`, `main.daily` alerts +
  notes and lets verify/sync/post proceed, cycle stays green — same "alert, don't
  halt" disposition as the scrape-volume floor. Do NOT re-add the raise or append
  B4 to `breakers` (that trips the end-of-cycle SystemExit and reads as a latch).
  A >50% drop is diversity/supply exhaustion, not danger: the survivors are
  clean. B4 will now fire routinely at cap 45 ≫ supply — expected, not an
  incident. See memory `b4-nonfatal-posting-halt-2026-09-11`.

### Throughput, wakes, dispatcher

- **Supply is the binding constraint — not pacing, caps, or wakes.** Eligible
  supply ~11/day (`docs/architecture_review_measurements.md`) against ~25
  capacity; raising throughput machinery moves nothing until supply moves. See
  memory `supply-is-the-binding-constraint`.
- **Scheduled `poster.yml` cron fires at only ~10%** (GitHub drops aggressively
  at high cron density; the offset-minute cron `7,22,37,52 12-23,0-4` is a
  deliberate mitigation — do not "fix" the rate). **Always filter `gh run list
  --event=schedule` (or `--event=workflow_dispatch`) when measuring** — mixing
  them measures your own manual triggers.
- **An external Cloudflare Worker (`dispatcher/`) drives `poster.yml` via
  `workflow_dispatch` ~every 30 min**, not subject to the drop policy; the cron
  is the backstop (throughput falls to ~10%, not zero, if the Worker dies).
  `poster-canary.yml` watches for a dead dispatcher (its empty-page → unknown
  fix, PR #211, prevents a phantom-0 false alarm; an "exactly 0" against a
  healthy post count is an API artifact, not a stoppage). `wrangler` won't
  install here (>20 MiB TLS failure — memory `large-downloads-fail-tls-20mib`);
  use the dashboard route.

### Alerting, stages, drift

- **Alerting opens a GitHub ISSUE** — `run_log.alert()` POSTs to
  `/repos/{GITHUB_REPOSITORY}/issues` via the per-run `GITHUB_TOKEN` (both
  workflows grant `issues: write`). No secret needed — **watch the repo to get
  the mail** (proven in production, issues #86/#87; both sat unread because
  nobody was watching). `alert()` must never raise — the blanket `except` is
  load-bearing (callers alert from inside `except:` blocks; a raise would replace
  the failure being reported). Recurrences comment on the existing open issue,
  not a new one. The `pull_request` filter in `_open_alert_issue` is load-bearing
  (else a matching PR swallows every later alert). Any SMTP / `ALERT_EMAIL_TO`
  reference is stale — that path was replaced.
- **Stage 4 is ADVISORY (P71)** — it writes `Approve` unconditionally and returns
  a wording-reuse flag; it cannot kill a comment. `verifier_enabled` absent =
  NOT paused (falls back to code default `TRUE`). B1 trips on the FLAG rate, not
  the kill rate (kill rate is structurally `0.0` forever). The seven meaning-level
  rules Stage 4 used to re-check now have exactly one enforcement locus (the
  generator's own compliance — defect register V1); if comment quality degrades,
  look there first.
- **Config ↔ code drift silently.** `check_verifier_identity` compares the code
  default to the prompt and cannot see the sheet, so `verifier_version` drifts on
  every bump and is hand-fixed. The check is not a safety net for this.
- **The account owner is Derek Luebbe.** Decisions about his own voice are his —
  when a rule is a taste call rather than a defect, surface it, don't settle it.

## Do not add a fifth surface

Four surfaces are model-facing and must agree:

| Surface | Reaches the model as |
|---|---|
| `rubrics/comment_rubric_v1_XX.md` | embedded **verbatim** into the generation prompt (`{{RUBRIC}}`, `src/generation.py:291`) |
| `prompts/generation_system.md` | the generator's system prompt |
| `prompts/repair_system.md` | the mechanical-repair pass |
| `prompts/verifier_system.md` | the verifier's system prompt |

`src/surface_preflight.check_surfaces()` mechanically checks parity across
them. Anything stating a rule **outside** those four has no parity
check and will drift silently — that is the QID 116 mechanism (a rule
outliving its removal in one surface while another still enforced it) and the
reason for the v1.2 and v1.4 project-instruction fixes. This file is not a
place to restate a rule; link to where it lives.

**The check count used to be written here and it said `(7 checks)`. It ran
nine, and had for a long time.** The number is now deliberately absent rather
than corrected: a count is a fact about code restated in prose, which is the
exact thing this section warns about, and it went stale here the same way.
Read `check_surfaces()` if you need it.

**`CONTEXT.md` is checked too as of P88, and it is NOT a fifth surface.** It
states no rules — it names concepts and points at where each is enforced,
which is what keeps it outside the four. But it does state *facts about code*,
and until P88 nothing read it: PR #123 put a `Scrape Result` entry in it
describing a frozen dataclass that does not exist — a claim that was not stale
but **never true**. Every term there now carries a `<!-- binds: verb:target -->`
comment that `check_domain_glossary` resolves by importing or calling the thing
it names, and a term with no binding is itself a problem. **Adding a term to
`CONTEXT.md` now costs one binding line**; that is the whole price of keeping
the glossary honest.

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
