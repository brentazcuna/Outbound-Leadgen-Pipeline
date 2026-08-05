# Plan — multi-account posting: identity, attribution, per-account pacing

**Written 2026-08-05.** Follows `docs/multi_account_review_2026-08-05.md` (the
fresh-eyes review) and the architecture review that selected candidates 01 + 02.

**Decisions taken by Brent, 2026-08-05, asked and confirmed:**

| Question | Decision |
|---|---|
| Where per-account settings live | **A new `Accounts` tab.** Not name-mangled Config keys. |
| Voice per account | **One shared voice for now.** Generation stays account-blind. |
| Concurrency | **One wake iterating accounts.** No workflow matrix. |

---

## What this is for, stated honestly

Supply is the binding constraint: ~11 eligible rows/day against ~25/day of
posting capacity (`docs/architecture_review_measurements.md`, measured
2026-08-04/05). A second account raises capacity to ~50/day against the same ~11.

**Multi-account buys attribution and spread — being able to say who said what,
and not concentrating a fixed volume on one identity. It does not buy volume.**
Volume moves only if each account also gets its own scrape lane, which is work in
`src/apify_client.py` and is not in this plan.

Building it anyway is correct: F1 of the review shows the attribution gap
**already exists at one account**, and the eight comments posted to date cannot be
attributed from the sheet at all.

---

## Architectural framing

The posting identity is a **string threaded through four call sites** with no
module behind it. `cfg.unipile_account_id` (`src/config.py:141`) hands a bare id
to `poster.run()` (`src/poster.py:453`), which closes over it for
`resolve_social_id` (`:524, :536`) and `post_comment` (`:526`). The only code
that knows *whose* account it is formats a sentence and prints it
(`check_account_health.py:124-135, :264`).

Apply the deletion test to the proposed `posting_account` module: deleting it
would scatter account resolution, health, and display-name lookup back across the
poster, the health check, and the sheet writers — it **concentrates** complexity.
Worth building.

Two things it must not become:

- **Not a fifth model-facing surface.** Nothing in this plan states a comment or
  scoring rule. `surface_preflight`'s nine checks are untouched — the only symbol
  it imports from the poster's neighbourhood is `scoring._post_block`.
- **Not confused with `Author Profile`.** That module describes the **lead** being
  commented on. `Posting Account` describes **us**. Both use the word "author";
  only one is us. `CONTEXT.md` gets the term precisely to hold that line.

---

## Stage 1 — the `Accounts` tab and the Posting Account module

**New tab, `Accounts`.** Header at row 1, appended-only like every other tab.

| Col | Name | Meaning |
|---|---|---|
| A | `Account_ID` | the Unipile account id. The join key. Never edited. |
| B | `Display_Name` | human-readable; what Derek reads. Sourced from Unipile, kept by hand. |
| C | `Public_Identifier` | LinkedIn `publicIdentifier`, for eyeballing against the profile. |
| D | `Enabled` | `TRUE`/`FALSE`. A disabled account is never assigned and never posts. |
| E | `Daily_Cap` | per-account cap. Blank falls back to Config's `daily_post_cap`. |
| F | `Weekend_Cap` | same, for weekends. Blank falls back to `weekend_post_cap`. |
| G | `Notes` | free text, human-only. Nothing in `src/` writes it. |

**New module, `src/posting_account.py`.** Interface, deliberately short:

```
PostingAccount            frozen dataclass: account_id, display_name,
                          public_identifier, enabled, daily_cap, weekend_cap
load_roster()          -> list[PostingAccount]        # from the Accounts tab
resolve(roster, id)    -> PostingAccount | None
enabled_accounts(r)    -> list[PostingAccount]
```

Rules the implementation holds:

- **Facts and named absences only, no verdicts.** Same doctrine as
  `AuthorProfile`. A blank `Daily_Cap` is a named absence that falls back; it is
  never guessed at.
- **`Enabled` defaults CLOSED** — a row with a blank `Enabled` is **not** enabled.
  This is the opposite direction from `generation_enabled` and deliberately so:
  a missing generation flag should not silently stop the pipeline, but a
  half-filled account row absolutely must not silently start posting as a real
  person. Exceptions default closed.
- **No network in this module.** Reconciling the roster against
  `GET /api/v1/accounts` belongs to the health check (Stage 5), which already has
  the Unipile credentials and is read-only by construction.

**Migration, fail-safe:** `cfg.unipile_account_id` **stays** and becomes the
account used when the roster is empty or a row carries no assignment. Nothing
about today's behaviour changes until the `Accounts` tab has rows. The pipeline
is live; a change that alters posting behaviour on merge is not acceptable.

### Tests

`tests_logic.py`, a new block: roster parsing from raw values, blank `Enabled`
→ not enabled, blank caps → `None` (not `0`), unknown id → `None`, duplicate
`Account_ID` → raises, a row with a blank `Account_ID` is skipped not crashed.
All pure over injected values — **no sheet reads in any test.**

---

## Stage 2 — the columns that record it

**Queue: 27 → 29 columns (A–AA → A–AC).** Appended, never inserted.

- **AB `Assigned_Account`** — *intent*. Optional. Set by a human, or by the
  assignment module when it runs ahead of time. Blank means "no preference; the
  poster picks."
- **AC `Posted_By_Account`** — *fact*. Written by the poster at the moment of a
  successful post, from the `PostingAccount` it actually used.

Two columns rather than one, on purpose: **a row where they disagree is exactly
the bug worth being able to see.** One column collapses intent and fact and
makes that class of drift invisible.

**Engagement Log: 14 → 15 columns (A–N → A–O).** Append **O `Posted_By`**,
holding the *display name*, because that tab is the human-facing one.

### Sequencing is load-bearing and one-directional

`sheets.verify_header` compares `actual_row[:len(expected)]` (`src/sheets.py:193-216`):

1. **Widen the LIVE headers first, by hand.** A 29-wide sheet against 27-wide
   code passes — the slice takes the first 27. Safe.
2. **Then land the code.** A 27-wide sheet against 29-wide code **fails**, and
   `verify_schemas` halts **scoring, generation, queue_sync and poster**.

Doing these in the wrong order takes the live pipeline down. The `Accounts` tab
must exist before Stage 1's code lands too, for the same reason.

### Code changes

- `src/core.py:192` — append the two names; update the `# 27 columns, A-AA`
  comment and add an append-not-insert note in the register of the `Closer_Move`
  and `Human_Review_Notes` notes already there. Same for
  `ENGAGEMENT_LOG_COLUMNS` at `:218`. Add `ACCOUNTS_TAB` and `ACCOUNTS_COLUMNS`
  + an `ACCOUNTS` Schema.
- `src/generation.py:_plan_queue_rows` — two more `""` entries at the end of the
  positional row literal. `write_queue` passes
  `expected_width=len(QUEUE_COLUMNS)`, so a mismatch raises at append rather than
  shifting a column silently.
- `src/poster.py` — write `Posted_By_Account` in the same batch as the
  `Posted_Status`/`Posted_At` write at `:548`; add `Posted_By` to the row dict in
  `_append_engagement_log` (`:355-380`).

### Tests to update (`tests_logic.py`)

| Line | Assertion | New value |
|---|---|---|
| `:3550` | `_cl(len(_QC)) == "AA"` | `"AC"` |
| `:4776` | `len(_QC) == 27` | `29` |
| `:4798-4806` | `QUEUE_COLUMNS` full literal order | + the two names |
| `:4807-4813` | `ENGAGEMENT_LOG_COLUMNS` full literal order | + `Posted_By` |
| `:2060` | `_QC[-1] == "Human_Review_Notes" and len(_QC) == 27` | split: pin `_QC.index("Human_Review_Notes") == 26`, `_QC[-1] == "Posted_By_Account"`, `len(_QC) == 29` |

**Leave `:2053, :2055, :2058` alone** — they pin `Posted_Status` at 20,
`Posted_Comment_ID` at 23, `Closer_Move` at 25. An append is exactly what keeps
them there, and they are the regression detector for an accidental insert.

`:860-878` needs no change: it derives width from `len(_QCOLS)` and pins
`_QCOLS[24] == "Date_Added"`, both still true.

**New tests:** `Assigned_Account` and `Posted_By_Account` are the last two
columns in that order; a successful post writes `Posted_By_Account`; a **failed**
post does **not** (attribution is a fact about a post that happened).

Raise the `tests_logic.py` floor in `run_suites.py` by the number of checks
actually added, and append a dated changelog line above it in the existing style.
Do not touch `KNOWN_SURFACE_PROBLEMS`.

### No backfill of history

The eight already-posted rows get **blank** `Posted_By_Account`. Three of them
(2026-07-23, QIDs 53/54/56) predate any measurement of which account was live;
inventing a value would be exactly the point-in-time-read-written-as-permanent-fact
error CLAUDE.md records twice. Blank is the honest record.

---

## Stage 3 — post as any account (architecture candidate 04)

**New module, `src/unipile.py`.** `_unipile_base()` and `_headers()`
(`src/poster.py:101-114`) read `os.environ` directly and take no account; they
read as formatting helpers and are actually the credential seam.

```
UnipileClient(account: PostingAccount)
  .resolve_post(post_url)      -> (social_id, comment_count)
  .post_comment(social_id, text) -> comment_id
  .list_comments(social_id)    -> list[dict]     # for Stage 6
```

**Measured 2026-08-05, from the Unipile OpenAPI spec:** `GET /api/v1/accounts`
lists every connected account under the same single `X-API-KEY`. **No new secret,
no new DSN, no credential change** — only `account_id` varies, and it is already
a parameter at `:314` and `:332`. Record this in the module docstring; it is the
fact that makes this change small, and it will otherwise be re-derived.

Two adapters justify the seam: the HTTP one in production, an in-memory one in
tests. That second one matters — **the Unipile calls currently have zero test
coverage** (`tests_main_integration.py` has no Unipile assertions at all).

`check_account_health.py` moves onto the same client. `assess()`
(`check_account_health.py:69`) is already one-account-dict → verdicts and
generalizes unchanged; only its caller is singular.

---

## Stage 4 — per-account pacing (architecture candidate 03)

**New module, `src/pacing.py`.** Today six gates sit inline in `poster.run()`
over global counters (`src/poster.py:87, 98, 131, 141, 149, 177, 431-480, 579`).

```
next_for(account, snapshot, now) -> Slot(gap) | Blocked(reason)
```

Pure over an injected snapshot — **no sheet reads inside**, so the whole pacing
policy becomes table-testable for the first time.

What changes semantically:

- `_posted_today`, `_posted_in_last_hour`, `_consecutive_failures` filter on
  `Posted_By_Account`. **Rows with a blank value (all history) count toward the
  fallback account only** — the one named by `cfg.unipile_account_id`. State this
  as a proxy in the code: it approximates "the pre-roster era was all one
  account", and it knowingly cannot distinguish the 2026-07-23 rows.
- `next_post_not_before` becomes `next_post_not_before:{account_id}`, upserted per
  account by the existing `config.set_value`. The bare key stays as the fallback
  account's, so an in-flight schedule is not lost on deploy.
- Caps come from the `Accounts` tab row, falling back to Config.
- `MAX_POSTS_PER_HOUR` and `MAX_POSTS_PER_WAKE` become per-account bounds.
  `MAX_POSTS_PER_WAKE` keeps a **global** ceiling as well, so one wake still
  cannot burst across N accounts.

**`breaker_tripped` stays global and unchanged in this stage.** Scoping it per
account (candidate 07) is blocked on a decision that is Brent's, and the safe
default is the existing whole-pipeline halt.

---

## Stage 5 — assignment (architecture candidate 05)

**New module, `src/assignment.py`. A pure function, not a policy hierarchy.**

```
assign(candidates, accounts, ledger_state) -> list[(row, PostingAccount)]
```

- Honours `Assigned_Account` when a row carries one; picks otherwise.
- Default policy: **least-recently-posted**, ties broken on `Account_ID` so the
  order is total and deterministic — the same discipline `_select_fresh_target`
  uses for its Queue_ID tiebreak.
- Skips accounts the pacing ledger has blocked, and accounts not `Enabled`.
- **Invariant with a test: one post is never commented on by two accounts.**
  Two identities from one organisation under one post is visible to any reader
  and is the pattern platforms classify as coordinated inauthentic behaviour.
  This must be an asserted invariant, not an emergent property of there only ever
  having been one candidate.

**One adapter is a hypothetical seam; two is a real one.** There is one policy
today, so this ships as a function. No `AssignmentPolicy` base class, no
registry. When a second real policy exists it can ask for the seam.

`poster.run()` becomes: for each enabled account, ask the ledger, ask assignment,
post. One wake, iterating — per the decision above, which also keeps
`_next_lead_id` (`src/poster.py:343`, read-max-write) safe without change.

---

## Stage 6 — verification and health, later

Both independent of the arc above; neither blocks it.

- **Candidate 06** — replace the B3 `comment_counter` proxy (`src/poster.py:524,
  536-546`) with a check that our own returned `comment_id` appears in
  `GET /posts/{id}/comments`. **The response shape is spec-only and has never
  been executed live** (`docs/unipile_capability_map.md` says the spec and the
  provider have disagreed in this project before). Confirm against one real post
  first.
- **`account-health.yml`** — check every roster account rather than one, and put
  it on a schedule. Today a disconnected account is discovered at post time as a
  B2 trip.
- **`run_log.alert()`** — carry the account in the issue title. Recurrences
  currently collapse onto one open issue, so two accounts failing for different
  reasons would share a thread.

---

## Explicitly out of scope

- **Per-account voice.** `prompts/generation_system.md:1` hardcodes one named
  person's voice as a string literal. Decided above: one shared voice for now.
  Changing it makes each voice a model-facing surface needing parity checks, and
  it is Derek's call, not ours.
- **Per-account scrape lanes.** The only thing that would raise volume, and it
  lives in `src/apify_client.py`.
- **Scoping the breaker per account** (candidate 07) — blocked on a decision.
- **Moving `unipile_account_id` to Derek's real account.** Untouched. CLAUDE.md
  records staying on Brent's testing account as a deliberate decision of
  2026-08-03, and names that cell the highest-consequence one in the sheet.
- **The eligibility-gap plan** (`.claude/plans/cheeky-snacking-bumblebee.md`).
  Separate work, separate change. Note both plans append to `SCORED_POSTS_COLUMNS`
  / `QUEUE_COLUMNS` respectively — **they must not be landed in the same header
  widening**, or a failure in either is unattributable.

---

## Delegation and verification

Coding stages go to a lower-power subagent; this session plans and reviews.
**Verify with `git status` and by reading the diff, not the agent's report** — and
specifically do not trust a reported mutation-test SURVIVED without diffing the
mutated file.

Run in this order, stopping at the first failure:

```bash
python run_suites.py
```

All three suites offline by construction — no API key, no Apify token, no Google
credentials, nothing billed. `tests_logic.py` at or above its raised floor,
`tests_main_integration.py` ≥ 74, `tests_run_stage3_5.py` ≥ 25. A
`COVERAGE DROPPED` line means a floor was raised without the tests being added.

Per stage:

- **Stage 1** — roster tests are pure; confirm no test reads a sheet.
- **Stage 2** — mutation-verify the append discipline: move `Assigned_Account`
  earlier in the list and confirm a **named** test fails. Diff the file to
  confirm the mutation landed; a rename raises instead of changing behaviour and
  reports a false SURVIVED.
- **Stage 3** — the in-memory adapter must let a full post cycle run with no
  network. That is the coverage that does not exist today.
- **Stage 4** — table-test the ledger against the measured numbers already in
  `src/poster.py`'s comments, so the new module reproduces the old behaviour at
  N=1 exactly.
- **Live** — after the header widening, confirm `verify_header` passes for all
  four stages before anything else runs.

**Do not run `test_stem_ablation.py`, `probe_generation.py`, or
`rescore_sample.py`** at any point — all three make live billed API calls.

**Any hand edit to live pipeline state — widening a header, creating the
`Accounts` tab, editing Config — goes through the `breaker-triage` skill.**
