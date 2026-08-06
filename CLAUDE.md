# Working on this pipeline

This file carries only what a session **cannot** derive by reading the code.
Everything here exists because getting it wrong has cost a real regression.

The comment rules themselves are NOT here and must never be copied here — see
"Do not add a fifth surface" below.

## Live state — check before assuming

**Read these from the sheet's Config tab, not from the code.** The code defaults
are deliberately the OPPOSITE direction (fail-open: a missing Config row must
not silently disable a stage), so inferring live state from `src/config.py`
gets it backwards. `sheet-maintenance.yml` with `mode=report` writes nothing and
is the cheap way to check — but **it prints only the five BLOCKED keys**
(`pipeline_enabled`, `generation_enabled`, `daily_post_cap`, `weekend_post_cap`,
`verifier_enabled`). It cannot show you pacing, `breaker_tripped`, or
`unipile_account_id`. **Reading the Config tab directly is the only way to see
the whole thing**, and on 2026-08-04 that mattered: the pacing keys were
silently overriding the code defaults a PR was busy changing (see below).

**THE PIPELINE IS LIVE. It was paused when the 2026-08-02 handoff was written and
it is not paused now.** Anything you read in `docs/handoff_2026-08-02.md`,
`docs/go_live_readiness.md`, or an older session summary describing a paused
pipeline is describing a state that ended. Measure before you repeat it.

Measured 2026-08-03, run `30826244975`:

| Key | Live | Note |
|---|---|---|
| `pipeline_enabled` | `TRUE` | |
| `generation_enabled` | **`TRUE`** | **was FALSE on 08-02. Stage 3 is generating.** |
| `daily_post_cap` | **`25`** | was 0. **DELIBERATE — Brent, 2026-08-03**, asked and confirmed. It reads high against the handoff's `3` and P71's `1-2`, and it is fine because of the row below: 25/day into a testing account is a throughput choice, not an exposure one. **The two cells are a pair. If `unipile_account_id` ever moves to Derek's account, this number stops being safe and has to be re-decided in the same breath.** |
| `weekend_post_cap` | **`25`** | was 0, then 3; **raised to 25 on 2026-08-04 (Brent, asked and confirmed)** so weekends match weekdays |
| `verifier_enabled` | **absent** | falls back to the code default, `TRUE` |
| `verifier_version` | `verifier_v8` | hand-edited 2026-08-03; agrees with the code default as of P75 |
| `breaker_tripped` | **empty — NOT tripped** | measured 2026-08-04 by reading the Config tab directly. Was recorded "unknown" because `mode=report` does not print it; that was a tooling limit, not a real unknown. `dump_rows` still cannot read Config |

Pacing, **changed 2026-08-04 (Brent), read directly off the Config tab:**

| Key | Was | Now |
|---|---|---|
| `posting_window_start` | `08:30` | **`08:00`** |
| `posting_window_end` | `17:30` | **`23:59`** (via `20:00`) |
| `min_spacing_minutes` | `50` | **`20`** |
| `max_spacing_minutes` | `140` | **`40`** |

**`posting_window_end` is `23:59`, re-read off the Config tab 2026-08-06.** This
table said `20:00` and that was one hop stale — the cell went `17:30` → `20:00` →
`23:59`, all on 2026-08-04, paired with PR #70. **The window is 959 minutes, not
720**, and the `daily_post_cap` bullet below is re-derived from 959. `23:59` and
NOT `00:00`, deliberately: `_inside_window` builds `end` from today's date and
tests `start <= now <= end` with no midnight wrap, so an end of `00:00` sorts
*before* `posting_window_start` and the window is empty at every instant of every
day — the poster would exit every wake out-of-window, silently, green, with no
alert. Do not "tidy" it.

**EIGHT comments have posted, not two.** Read straight off `Comment_Review_Queue`
column U/V on 2026-08-04:

| Queue_ID | Posted_At (ET) |
|---|---|
| 53, 54, 56 | 2026-07-23 11:29, 14:09, 15:52 — launch day (exact IDs read 2026-08-04; previously recorded as "~52, ~53, ~55") |
| 175 | 2026-08-02 17:14 |
| 176, 178, 179, 180 | 2026-08-03 10:09, 12:43, 14:30, 16:11 |

**This corrects a claim that has now been wrong twice, in opposite directions.**
`docs/handoff_2026-08-04.md` and an earlier version of this file said 175 and 176
were "the only comments this pipeline has ever posted." Both misses came from the
same habit — **treating a point-in-time read as a permanent fact**:

- `dump-rows` run `30828130038` ran at **15:34 UTC on 08-03**, before 178/179/180
  went out. Its output was correct at that instant and stale within the hour.
- The three 2026-07-23 rows sit ~120 rows above 175 and were simply never in the
  window anyone looked at.

**Timestamp any queue claim with when it was measured, or do not write it down.**
The queue is long, posted rows are not at the end of it, and it changes under you
while you read.

QIDs 239-298 still show 42 `Approve` with blank `Posted_Status` and 18
`Void_Diagnostic`; 149-208 hold 26 rows `Skipped: superseded (P60 frame reset)`.
All three re-verified 2026-08-04 against all 307 rows. **But 239-298 is a
WINDOW, not the backlog: whole-queue there are 83 `Approve` + blank
`Posted_Status`** (07-25: 20, 07-26: 12, 08-02: 17, 08-03: 34), 205 `Approve`,
46 `Reject`, 41 `Void_Diagnostic`, 15 `Superseded`.

**`Reviewed_By` is NOT uniformly `verifier_v7` — 32 of those 83 carry
`verifier_v5` at rubric `v1.8`** (07-25/26 rows, QIDs 181-215), against 51 at
`verifier_v7` (v1.21/v1.22). Current is v1.23/verifier_v8. **Those 32 predate
the P59, P60 and P61 resets and escaped the sweeps by falling outside the QID
windows they covered** — they are marked `Approve` and the poster will treat
them as postable. Whether they should still ship is a live question for the
architecture review, not a settled one. An earlier version of this line said
everything before 08-03 was `verifier_v7`; that was never measured.

**The whole measured funnel is in `docs/architecture_review_measurements.md`.
Read it before proposing any throughput change.** Its headline: eligible supply
is **~11/day against a posting capacity of ~25**, so supply — not pacing, not
caps, not wake reliability — is the binding constraint as of 2026-08-04.

- **`daily_post_cap` BINDS, and as of 2026-08-06 it binds WITH headroom.**
  Re-derived 2026-08-06 against the measured `23:59` window; the previous
  derivation used `20:00` and is superseded. The window is 08:00-23:59 ET
  (**959 min**) and spacing is a uniform 20-40 min draw, mean 30
  (`MIN_GAP_HARD_FLOOR_MIN = 20` under it), so spacing alone allows **~32
  posts/day expected**. Against a cap of `25` that is ~28% headroom, so **the
  cap does the trimming and 25 is reliably reachable** — which is exactly the
  condition the previous version of this bullet said was missing. Nothing else
  binds first: the cron `7,22,37,52 12-23,0-4` schedules 68 wakes/day, and at
  the measured ~37% fire rate that is ~25 wakes × `MAX_POSTS_PER_WAKE = 2` = 50,
  while `MAX_POSTS_PER_HOUR = 3` over 16 window-hours allows 48. Throughput ≈
  `min(32, 50, 48)` = **~32**.
  - **This bullet has now been wrong twice, in both directions**, and both times
    for the same reason — a pacing cell moved and the derived sentence was
    carried forward. It said "a cap of 25 cannot bind" (true at 540 min /
    50-140), then "~25/day expected, the cap sits *on* the mean, half of all days
    land under 25" (true at 720 min, but the cell was already `23:59`).
    **A pacing change silently rewrites what every cap in this table means —
    re-derive from the Config tab, never edit the number in place.**
  - **None of this is the live constraint.** Eligible supply is ~11/day
    (`docs/architecture_review_measurements.md`), so the pipeline is
    supply-bound at roughly a third of even the cap. Raising throughput
    machinery moves nothing until supply moves.
- **`weekend_post_cap` is `25` as of 2026-08-04 — 25/day is now an EVERY-day
  number, not a weekday one.** It was `3` for most of 2026-08-04 and this file
  said so; Brent raised it the same afternoon, asked and confirmed.
  `src/poster.py:68` still swaps the cap on `weekday() >= 5`, it just swaps to
  the same number now — so **the key no longer encodes any weekend/weekday
  difference.** If weekends should ever differ again, this is the cell, and the
  swap logic is already there waiting for it. Both caps are BLOCKED keys:
  `sheet_maintenance.py` refuses them in either mode, so either one moving is
  always a deliberate hand edit, never drift.
- **Poster wakes fire at roughly 27-45% of the cron. That is NOT the binding
  constraint — spacing was.** Counted 2026-08-04 over ten days of
  `gh run list --workflow=poster.yml`, against the old `*/30 12-22` cron
  (22 scheduled/day):

  | Date | Wakes fired | Rate |
  |---|---|---|
  | 07-25, 07-26 | 10, 10 | 45% |
  | 07-27, 07-28 | 6, 7 | 27-32% |
  | 07-29, 07-30, 07-31 | 8, 7, 7 | 32-36% |
  | 08-01, 08-02 | 10, 10 | 45% |
  | 08-03 | 6 | 27% |

  **Mean ~37%, and it has never once been near 5%.** An earlier version of this
  bullet said "1 wake fired on 08-03 (~5%)" and called wake reliability the
  binding constraint. Both were wrong. The `1` was a count taken **mid-afternoon
  on 08-03** — true for the hours elapsed, then written down as a full day. Same
  point-in-time-read error as the posted-count above, made the same day.
  - **What this changes:** at ~37% we sit **above** the ~25-30% knee where the
    day starves, so throughput was governed by the old 50-140 spacing in a
    540-min window (~6/day expected), not by dropped wakes. 08-03 delivered 4
    posts against ~6 expected — wake drops cost ~2/day, they did not cause the
    2-comments-ever picture. **That picture was itself a measurement artifact.**
  - Throughput ≈ `min(25 from spacing, wakes_fired × MAX_POSTS_PER_WAKE,
    12h × MAX_POSTS_PER_HOUR)`. With `MAX_POSTS_PER_WAKE = 2` and
    `MAX_POSTS_PER_HOUR = 3`, ~37% reliability on the new 56-slot cron gives
    ~21 wakes → ample capacity for 25. Still never infer posting volume from the
    cron; count actual runs.
  - The cron is `7,22,37,52 12-23,0-1` as of 2026-08-04 (was `*/30 12-22`, then
    briefly `*/15`). **The offset minutes are deliberate:** `*/15` put all four
    hourly wakes on `:00/:15/:30/:45`, the most contended minutes on GitHub's
    scheduler, which is when runs get dropped. Mitigation, not a fix. **It was
    justified by the bogus 5% figure — it is probably still a small win, but it
    was not the emergency it was sold as.**
  - **An external `workflow_dispatch` scheduler is NOT needed and should not be
    built on current evidence.** Manually-dispatched runs do dodge the drop
    policy, so keep it as a contingency if measured reliability ever falls below
    ~25% — but at ~37% it would be solving a problem that is not there.

- **Alerting opens a GitHub ISSUE as of 2026-08-04. It is no longer silent, and
  it needs no secret.** `run_log.alert()` posts to
  `/repos/{GITHUB_REPOSITORY}/issues` using the per-run `GITHUB_TOKEN`; both
  workflows grant `issues: write`. **Watch the repo and you get the mail.**
  - **The history matters, because it was the largest gap in this project.**
    For ~3 weeks live, all six `ALERT_*` SMTP secrets were unset — five never
    existed at all. Every alert went to an Actions log nobody reads while the
    run exited 0 with a green check: a B2 latch, a stale posting sentinel, a
    poster abort, all invisible. SMTP was never going to be configured, so it
    was replaced rather than filled in.
  - **`alert()` must never raise, and the blanket `except` is load-bearing.**
    Callers alert from inside `except:` blocks (`main.daily`'s handler,
    `main.py:291`'s abort path). The old SMTP path could raise
    `SMTPAuthenticationError` from there and **replace the failure being
    reported** — so a misconfigured mail server would have been worse than no
    mail server. Every branch prints, so the Actions log stays complete.
  - **Recurrences comment on the existing open issue, they do not open a new
    one.** A latched breaker alerts on every wake; at 25 wakes/day that is 25
    identical issues burying the one that matters.
  - **`/issues` returns pull requests too.** The `pull_request` filter in
    `_open_alert_issue` is not defensive noise: without it a PR whose title
    matched would swallow every later alert as a comment on itself, and the
    alert would look delivered while being invisible. Mutation-verified.
  - **`ALERT_EMAIL_TO` was set on 2026-08-04 and then deleted** when the design
    changed to Issues. If you see it referenced anywhere, that doc is stale.
  - **What has NOT changed:** #54 fixed B2, which until then **could never trip
    on a live queue** (`_consecutive_failures` sorted by `Posted_At` while the
    failure path wrote only `Posted_Status`, so every `Failed:` row sorted to
    the front on the `""` key and the function returned 0 whenever any post had
    ever succeeded). B2 is newly live — it now has somewhere to fire.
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
  the prompt and cannot see the sheet. It went out of step again at P75 and was
  hand-edited to `verifier_v8` on 2026-08-03; sheet and code now agree. The
  identity check still cannot see the sheet, so this will drift again on the
  next bump — the check is not a safety net for this.
- **Changing a `raw.get()` default in `src/config.py` is a NO-OP for any key the
  sheet defines.** The sheet wins, always. PR #54 shipped new pacing defaults
  (`08:00`/`20:00`/`20`/`40`) while the Config tab defined all four of those keys
  at the old values — merged alone it would have been **completely inert while
  its title claimed ~25/day**, and the tests would all have passed, because no
  test can see the sheet. Caught 2026-08-04 only by reading the Config tab
  directly. **Before merging anything that edits a default: read the sheet and
  check whether that key exists there.** If it does, the code change is
  documentation and the sheet edit is the actual change.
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
  would land:** **re-measured 2026-08-06 (`account-health.yml`, run
  `31058615121`, ALL PASS), it resolves to Brent Azcuna's testing account, not
  Derek's** — `comments would post as: Brent Azcuna (@Brent Azcuna)
  [publicIdentifier: brentazcuna]`. Agrees with run `30826389396` of 2026-08-03.
  That is a measurement, not an inference: dispatch that workflow rather than
  reasoning about the cell.
  **Staying on the testing account is Brent's decision of 2026-08-03**, asked
  and confirmed, not an unfinished migration. Do not "finish" it. It is one edit
  away from becoming Derek's real account, and with `daily_post_cap = 25` and 42
  comments already approved, that edit is the single highest-consequence cell in
  the sheet.
  - **`rQIliTedRbOpg93c7373TA` is the CURRENT value and it is BRENT'S testing
    account.** Until 2026-08-06 this bullet named that same ID as the migration
    *target* — "the handoff's unpause list moves it to `rQIliTedRbOpg93c7373TA`
    and that step is deliberately not taken" — which read as though the live cell
    held something else and Derek's account was one paste away. It is the
    opposite: the cell already holds that ID, the Config note beside it says
    "Brent Azcuna's LinkedIn (testing account, confirmed 2026-07-18)", and run
    `31058615121` confirms the identity it resolves to. **Derek's account ID does
    not appear anywhere in this file, and should not be written into it** — the
    migration is a decision, not a lookup.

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

