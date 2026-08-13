# Plan — priority-ordered multi-account posting, and where settings live

**Written 2026-08-12.** Extends `docs/multi_account_plan_2026-08-05.md`, whose
Stages 1-5 are shipped (PRs #74-#77, master `3c5b074`). This plan is Stage 7:
it does not add a new subsystem, it **reverses one policy decision** inside the
one Stage 5 shipped and reorganises where settings live.

Nothing here is built. No code has been written against it.

---

## Decisions taken by Brent, 2026-08-12, asked and confirmed

| Question | Decision |
|---|---|
| Which account fills first when supply is short | **Derek's, by explicit priority.** Waterfall, not spread. |
| Which rows go to Derek | **The highest-scoring ones**, subject to the ordering rule below. |
| What lower-priority accounts do while Derek fills | **Wait.** They begin only as higher-priority accounts become unavailable. |
| Pipeline-wide daily cap | **Rejected.** Per-account caps only. |
| Candidate ordering | **Urgent-first, then score.** Deadline-pressured rows keep absolute precedence; everything else sorts by `Total` descending. |
| Per-account hourly cap | **Yes, and inherited automatically by any new account.** |
| Warm-up ramp column | **Add it now**, in this widening. |

---

## Build order

**Revised 2026-08-12** after an architecture review of the posting subsystem.
Still unbuilt and waiting on a go-ahead, in the order they should land:

1. ~~**The Posting Ledger**~~ (`docs/overshoot_prevention_plan_2026-08-12.md`)
   — **SHIPPED 2026-08-13, stages 1-4** (branch `ledger-stage-1`, `79ce271` →
   `a38cbf4`). `src/ledger.py` answers "what has this account done" for all
   five former call sites; a row counts if EITHER its status or its posting
   evidence says it posted — a UNION — so no single source can lower a count.
   **NOT a max of two counts**: that was the first implementation and a cold
   review caught it as a live overshoot, because `max(|A|,|B|)` equals the
   union only when one set contains the other. The prerequisite for 7d is met.
2. **Cap resolution as a seam** — `(PostingAccount, Config, now) →
   EffectiveLimits`. **Before 7b, not after** (see below).
3. **Priority waterfall, stages 7a–7f** (this document) — sheet widening first,
   then the code, with **7e shipping alone** since it is the only stage that
   changes behaviour at one account.

**Why 1 first.** The dependency is not stylistic: every waterfall step gates on
`posted_today`, and until that count cannot be lowered by a stray writer, a
waterfall on a real identity converts an undercount from a 3-comment overshoot
on a test account into silent concentration on Derek.

**Why 1 is a module and not a patch.** The fix was originally written here as
"change the predicate at every counting site." That phrasing was the finding —
five places independently answer what a completed post is, and editing all five
by hand leaves four precedents and no rule. It lands as one module instead.

**Why 2 goes before 7b.** Answering "how many posts may this account make
today" already requires four files: `config` parses the default,
`posting_account._parse_cap` decides blank-means-fallback,
`poster._todays_cap` applies the weekend swap, and `pacing` holds the hourly and
per-wake ceilings as module constants the Accounts tab cannot reach at all.
**7b adds three more inputs to that same scattered resolution** —
`Hourly_Cap`, `Max_Per_Wake`, and a ramp derived from `Ramp_Start_Date` ×
`default_ramp_days`. Landing the seam first means those three arrive into a
structure rather than onto a pile, and it makes provenance answerable: *which
of these seven inputs produced 25?* is currently unanswerable without reading
four files, and getting it wrong is the documented PR #54 failure.

Nothing here is blocked on the remaining human task — naming the supersede
writer via Sheets version history on QID 279, 310, 322 or 313. That identifies
the writer; item 1 bounds the damage regardless of who it turns out to be,
which is why it does not wait.

---

## The reversal, stated plainly

`src/assignment.py:122-130` currently picks **least-recently-posted**, ties on
`account_id`, and its docstring gives the reason: *"This spreads posting volume
across the roster instead of favoring whichever account sorts first for some
incidental reason."*

Requirements 1 and 3 ask for the opposite. The new rule concentrates volume on
the highest-priority account until that account is unavailable, and only then
falls through. **That docstring must be rewritten, not merely added to** — a
stale rationale sitting next to inverted behaviour is how this pipeline drifts,
and it is the same shape as the QID 116 mechanism recorded in CLAUDE.md.

**What this changes about the point of multi-account.** The 2026-08-05 plan
justified the arc as buying *attribution and spread*. Supply is ~15/day
arriving; Derek at priority 1 with a cap of 25 absorbs essentially all of it.
So accounts 2..N will receive close to nothing until supply roughly doubles.
**Multi-account now buys attribution for Derek plus standby capacity. It no
longer buys spread.** That is the intent of the decision, not a defect of it —
recorded here so it is not re-derived as a bug later.

---

## Settings: two tiers, and the rule that assigns a setting to one

**A setting lives in Config if it has no per-account meaning, or if it is the
default a blank account cell inherits. It lives on the Accounts tab if two
identities could legitimately want different values.**

### Config — pipeline-wide

No per-account meaning; unchanged by this plan.

`pipeline_enabled`, `generation_enabled`, `verifier_enabled`,
`verifier_version`, `verifier_kill_rate_breaker`, `breaker_tripped`,
`scoring_batch_size`, `regen_max_cycles`, `competitor_list`,
`queue_legend_archived`.

`unipile_account_id` stays, with its meaning **narrowed to fallback only** —
the account used when the roster is empty or unreadable
(`poster._resolve_accounts`), and the account that blank `Posted_By_Account`
history attributes to (`pacing.attributed_to`). It stops being "the account
that posts."

### Config — defaults inherited by a blank account cell

| Key | Today | Becomes |
|---|---|---|
| `daily_post_cap` | `25` | default daily cap for an account with a blank `Daily_Cap` |
| `weekend_post_cap` | `25` | default weekend cap for a blank `Weekend_Cap` |
| `default_hourly_cap` | — **new**, `3` | today's `MAX_POSTS_PER_HOUR` constant, moved to the sheet |
| `default_max_per_wake` | — **new**, `3` | today's `MAX_POSTS_PER_WAKE` constant |
| `default_ramp_days` | — **new**, e.g. `14` | how long a ramping account takes to reach its full cap |

**`daily_post_cap` and `weekend_post_cap` keep their names deliberately.** They
are BLOCKED keys holding live values on a running pipeline; renaming means
editing the sheet and the code in lockstep for a purely cosmetic gain, and
`sheet_maintenance.py` refuses to write them in either mode, so the sheet edit
would be a hand edit. The redefinition is documentation, not a migration.

**The two new `default_*` keys must be BLOCKED too**, added to
`FORBIDDEN_CONFIG_KEYS`, for the same reason the caps are: they decide how much
a real LinkedIn identity posts.

`posting_window_start`/`end` and `min`/`max_spacing_minutes` stay master-only
for now. They are plausibly per-account eventually (different people post at
different hours); that is not this plan, and the column set below leaves room.

### Accounts tab — 7 → 11 columns

Appended, never inserted, per `ACCOUNTS_COLUMNS`' own note in `src/core.py:300`.

| Col | Name | Blank means |
|---|---|---|
| A-G | `Account_ID`, `Display_Name`, `Public_Identifier`, `Enabled`, `Daily_Cap`, `Weekend_Cap`, `Notes` | unchanged |
| **H** | `Priority` | **fills last.** Integer, lower = filled first. |
| **I** | `Hourly_Cap` | inherit `default_hourly_cap` |
| **J** | `Max_Per_Wake` | inherit `default_max_per_wake` |
| **K** | `Ramp_Start_Date` | **no ramp** — the account posts at its full cap immediately |

**Decide the whole set now, widen once.** A header widening is one-directional
and live-first (below); doing it twice for columns we already know we want is
avoidable risk on a running pipeline.

### Requirement 5 needs no new code path

`posting_account._parse_cap` already turns a blank cell into `None` meaning
"no override, fall back," and `poster._todays_cap` already performs that
fallback. Extending the same mechanism to `Hourly_Cap`, `Max_Per_Wake` and
`Priority` means **a new row with only `Account_ID`, `Display_Name` and
`Enabled` filled inherits every master default by construction.** There is no
"create account" routine that could fall out of sync, because there is no
create routine at all — a human adds a row.

`Enabled` still defaults **CLOSED** and that does not change. A half-filled row
must not start posting as a real person just because nothing said no.

---

## Assignment: the waterfall

`pick_account`'s **rule 1 is untouched** — a pinned `Assigned_Account` is
absolute, and a row pinned to an unavailable account **waits** rather than
being handed to someone else. That property is load-bearing and this plan does
not weaken it.

**Rule 2 is replaced.** Least-recently-posted becomes: among available
accounts, lowest `Priority` wins; ties break on `Account_ID` for total
determinism, the same discipline the old rule used.

```
sort key: (priority, account_id)     # was: (has_posted, last_post_at, account_id)
```

**Requirement 3 needs no waiting queue — the mechanism already exists.** The
caller filters `accounts` to those that are enabled *and* not pacing-blocked
before `pick_account` ever sees them (`assignment.py:103-105`). When Derek
reaches his daily cap, `pacing.decide()` blocks him, he leaves that list, and
account 2 becomes the highest-priority *available* account automatically.
"Wait until each account's cap is filled, then begin posting" **is** the
waterfall falling through. The change is one sort key, not a new subsystem.

`Priority` blank sorting last matters: it means enabling an account without
thinking about priority never accidentally outranks Derek.

---

## Candidate ordering: urgent-first, then score

`poster._select_fresh_target` today sorts by `Engage_Before`, most-urgent-first.
CLAUDE.md is explicit that this is what guarantees nothing expires: *"every post
is spent on the nearest deadline."* Ordering purely by `Total` would trade that
guarantee away, against a live backlog of 83 rows at ~5.6 days of drain.

**Two-tier sort, decided 2026-08-12:**

1. Rows within `urgency_days` of `Engage_Before` — sorted most-urgent-first,
   exactly as today. These keep absolute precedence.
2. Everything else — sorted by `Total` **descending**, ties on `Queue_ID`.

`urgency_days` becomes a Config key with a code default. `Total` is already on
the queue as column K (`QUEUE_COLUMNS` index 10), so no new join and no new
sheet read is needed to sort by it.

**This satisfies requirement 2 through the waterfall, not through assignment.**
Derek is priority 1, so he takes rows off the front of this order; the front of
the order is the best-scoring row that is not time-pressured. Score never needs
to appear in `pick_account` at all — keeping that function about *accounts* and
the target selector about *rows* is what keeps both testable.

**State the tier boundary as a proxy.** `urgency_days` approximates "this row
will expire before the backlog drains." It knowingly does not model arrival
rate or per-account caps; it is a fixed threshold standing in for a dynamic
one. A future session that wants to move it should re-measure drain rate
against the deadline distribution, not argue with the number.

---

## Warm-up ramp

```
effective_cap = min(configured_cap, ramp_allowance(days_elapsed))
```

- `Ramp_Start_Date` blank → **no ramp**, `effective_cap = configured_cap`.
  Live behaviour for every existing account is therefore unchanged by shipping
  this.
- Date in the past → linear climb to the full cap over `default_ramp_days`.
- **Date in the future → day 0, the minimum allowance, not the full cap.**
  Exceptions default closed: an account whose ramp has not begun is not an
  account cleared to post at full rate.
- The ramp only ever *lowers* the cap. It can never raise an account above its
  configured `Daily_Cap`, so it is a safety bound, not a throughput mechanism.

**This exists for Derek specifically.** A real identity going from zero to 25
comments/day on its first day is the exposure; the testing account never had
that problem because nobody was watching it.

---

## Sequencing — live sheet first, then code

Non-negotiable and already cost this project once. `sheets.verify_header`
compares `actual_row[:len(expected)]`:

1. **Widen the live `Accounts` header to 11 columns by hand**, and add the
   three new Config rows. An 11-wide sheet against 7-wide code passes.
2. **Then land the code.** A 7-wide sheet against 11-wide code **fails**, and
   `verify_schemas` halts scoring, generation, queue_sync and poster.

Wrong order takes the live pipeline down. Any hand edit to live state goes
through the `breaker-triage` skill.

**Must not share a widening with any other plan.** If two plans append columns
in one edit, a failure in either is unattributable.

---

## Suggested staging

Each stage is independently mergeable and inert until the sheet says otherwise.

| Stage | Change | Live effect on merge |
|---|---|---|
| 7a | Sheet: widen `Accounts` to 11, add 3 Config rows | none — code ignores unknown columns |
| **7a′** | **`resolve_limits()` seam — build order item 2, before 7b** | **none — at parity it returns today's numbers** |
| 7b | `posting_account.py`: parse `Priority`, `Hourly_Cap`, `Max_Per_Wake`, `Ramp_Start_Date`; `core.py` column list | none — nothing reads them yet |
| 7c | `pacing.py`: hourly cap and per-wake ceiling read per-account instead of module constants | none at N=1 with blank cells (resolves to today's 3/3) |
| 7d | `assignment.py`: priority waterfall replaces least-recently-posted | none at N=1 — one account is trivially highest priority |
| 7e | `poster._select_fresh_target`: two-tier ordering | **real** — changes which row posts next. Ship alone. |
| 7f | Ramp | none until a `Ramp_Start_Date` is set |

**7e is the only stage with a behaviour change at one account.** It should land
by itself so any effect is attributable — the same discipline that kept P76
measurable.

---

## Risks and what this plan does not fix

- **The supersede writer is underneath all of this.** On ET 08-08 three
  already-`Posted` rows were overwritten to `Skipped: superseded`, `posted_today`
  undercounted, and the cap overshot by 3. Every waterfall step gates on that
  same count. **Under a waterfall the failure mode is worse:** an undercount on
  Derek's rows means Derek keeps absorbing candidates past his cap and accounts
  2..N never start — silent over-posting on a real identity instead of a
  3-comment overshoot on a test account.
  - **Measured 2026-08-12 and the news is good: the writer touches only
    `Posted_Status`.** All three rows kept `Posted_At`, `Posted_Comment_ID` and
    `Posted_By_Account`. So the fix is free — count evidence, not status — and
    it is item 1 of the build order above. **A FOURTH row exists, QID 313, which
    was never posted**, so the writer sweeps candidates generally rather than
    targeting posted rows.
  - **IDENTIFIED 2026-08-13, and it was NOT external: a prior triage session
    of this assistant.** Two `Cycle_Status = TRIAGE` rows dated 2026-08-08 in
    the **Run_Log tab** record a manual author-cap backlog sweep and name the
    rows individually — QID 279 (row 280, by 289), 310 (row 311, by 314+285),
    322 (row 323, by 257), with 313 (row 314) in the preceding row. The
    engaging QIDs match the live `Posted_Status` text exactly, and the log
    records the method: *"Edits made via API/MCP (onEdit does not fire on that
    path)."* Sheets version history was never needed.
  - **The lesson for 7d, which is the reason this bullet still matters:** the
    repo-wide search proving no code writes that string was CORRECT and
    pointed away from the answer. An agent following the `breaker-triage`
    skill writes without committing code. **When a repo search comes back
    empty, ask who writes WITHOUT committing code** — and check the Run_Log
    TRIAGE rows first, which is where this was recorded the whole time.
  - The three rows were repaired 2026-08-13 and a whole-queue census
    (`census_discrepancies.py`, runs `31728790387` / `31730660959`) reads 0
    disagreements across 418 rows.
- **Derek's account is not enabled today, and enabling it is a separate
  decision.** `unipile_account_id` reads `rQIliTedRbOpg93c7373TA` — Brent's
  testing account — verified on the Config tab 2026-08-12 06:47 UTC. CLAUDE.md
  records staying there as a confirmed decision of 2026-08-03 and names that
  cell the highest-consequence one in the sheet. **This plan presumes that
  decision is being reversed. It must be taken explicitly, in the same breath
  as Derek's `Daily_Cap`, `Hourly_Cap` and `Ramp_Start_Date`** — never as a
  side effect of shipping the waterfall.
- **`attributed_to`'s proxy stops being sound the moment Derek is enabled.**
  Blank `Posted_By_Account` history attributes to the fallback account. With
  two long-lived accounts the blanks become genuinely ambiguous rather than
  merely unlabeled. That is a known, documented limit
  (`src/pacing.py:101-132`), not a new one, but this plan is what triggers it.
- **This raises no volume.** Supply is the binding constraint. Per-account caps
  summing to 50/day against ~15/day of arrivals means caps do not bind at all;
  supply does. Volume needs per-account scrape lanes in `src/apify_client.py`.

## Out of scope

- Per-account voice — one shared voice, decided 2026-08-05, and it is Derek's
  call not ours.
- Per-account posting windows and spacing — the column set leaves room; this
  plan does not add them.
- Scoping `breaker_tripped` per account — still blocked on a decision; the safe
  default remains a whole-pipeline halt.
- Per-account scrape lanes.

## Verification

`python run_suites.py` — all three suites offline, nothing billed. Raise the
floors by the number of checks actually added.

Mutation-verify, diffing the file rather than trusting a counter:

- **7d** — set two accounts to the same `Priority` and confirm a named test
  pins the `Account_ID` tiebreak. Then invert the priority sort and confirm a
  named test fails.
- **7d** — the discriminating case matters, per the Stage 5 trap: the offline
  suite reaches `_resolve_accounts`' fail-open branch because `load_roster()`
  raises without Google creds. A waterfall test needs a roster whose
  highest-priority account is **not** the fallback, or a `pick_account` that
  ignores `Priority` passes everything.
- **7e** — a row inside `urgency_days` with a low `Total` must beat a row
  outside it with a high `Total`. Without that discriminator the two-tier sort
  is untested prose.
- **Stage 5's invariant must still hold**: one post is never commented on by
  two accounts. The waterfall changes who posts, not that rule.

**Do not run `test_stem_ablation.py`, `probe_generation.py`, or
`rescore_sample.py`** — all three make live billed API calls.
