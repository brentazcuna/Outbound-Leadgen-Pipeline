# HuddleUp Orchestrator

A zero-human-in-the-loop pipeline that finds relevant LinkedIn posts, scores
them for fit, drafts a comment in the account owner's voice, verifies it, and
posts it — on a schedule, unattended. It scrapes leads, decides which are worth
engaging, writes the comment, and lands it, then watches for replies and drafts
follow-ups.

**A Google Sheet is the system of record.** Every stage hands off through sheet
state, so any stage can crash and the next cycle recovers from the sheet alone.
All tuning lives on the sheet's **Config** tab — never in code. Code defaults
are deliberately fail-open, so live values must be read from the sheet, not
inferred from `src/config.py`.

> **This README is orientation, not live state.** What is enabled, what the cap
> is, and whether the pipeline is paused change on the sheet without touching
> code. For current values run `sheet-maintenance.yml mode=report` (prints the
> whole Config tab, writes nothing). For working state and current efforts see
> pinned issue [#319 "Control panel"](https://github.com/brentazcuna/huddleup-pipeline/issues/319).
> `CLAUDE.md` carries the guardrails a session can't derive from the code.

## How a day runs

Two entrypoints, driven by GitHub Actions:

- **`python -m src.main daily`** — the once-a-day cycle. Scrape → score →
  generate (+ mechanical repair) → verify → queue-sync → log. Produces the
  queue of approved comments. (`daily_cycle.yml`, ~06:00 ET.)
- **`python -m src.main post`** — a posting *wake*. Runs frequently inside the
  posting window, posts at most a few comments per wake under a per-hour and
  per-ET-day cap, and is stateless per wake (pacing + breaker state live on the
  sheet). (`poster.yml`, driven ~every 30 min by an external Cloudflare Worker;
  the cron is a backstop.)

Three more entrypoints serve the inbound / safety lanes, all read-only or
draft-only — they never post autonomously:

- **`detect`** — watches posted comments for author replies and sent
  connection requests for acceptance.
- **`generate-replies`** — drafts replies / DMs for captured inbound. Drafts
  only; never calls Unipile.

**Daily reply routine.** `detect` captures author replies and
`generate-replies` drafts some of them overnight (both on the Worker's
detection tick, 0/8/16 UTC). Each morning, run the `/process-replies` Claude
Code command: it drafts new captures, re-checks the overnight drafts from the
last 14 days, stamps Brent's and Adam's `ready`, holds Derek's for his approval,
and marks replies older than 14 days `skip (stale)`. The auto-reply and
auto-connect senders post only `ready` rows, each from the row's own account.
`/reply-prep` is kept for one-off cleanups.
- **`monitor`** — checks each enabled posting account against Unipile's
  account-status endpoint and alerts if one is restricted.

## Pipeline stages

| Stage | Module | What it does |
|------|--------|--------------|
| 0–1 Scrape | `src/apify_client.py` | Apify REST scrape (`format=json`), per-query retry, per-run cost capture |
| 2 Score | `src/scoring.py` | Score for ICP fit, weekly cap, competitor suppression; writes Scored Posts |
| 3 Generate | `src/generation.py` | Draft the comment, regen loop, queue write |
| — Repair | `src/mechanical_checks.py`, `src/repair_205.py` | Code-enforced comment rules + mechanical repair pass |
| 4 Verify | `src/verifier.py` | Advisory verifier (P71) — returns a wording-reuse flag, cannot kill a comment |
| 5 Queue sync | `src/queue_sync.py` | Routes decisions between Scored Posts and the Comment Review Queue |
| 6 Post | `src/poster.py` | Unipile posting, pacing, breakers, Engagement Log append |
| 7 Log | `src/run_log.py` | Run_Log row + alerting (opens a GitHub issue) |

`daily` runs queue-sync **twice** on purpose — once before generation (so
yesterday's decisions gate today's eligibility) and once after the verifier (so
today's decisions land the same cycle).

## Layout

```
src/                  the pipeline (see stage table above)
  core.py             constants, URL normalization, state machine, schemas
  config.py           Config-tab loader, runtime keys, breaker latch
  claude_api.py       Anthropic wrapper + per-cycle token/cost accounting
  ledger.py           cap counting — a UNION of Posted_Status and posting evidence
  pacing.py           posting window + rate limits
  action_tier.py      is_eligible(): the whole comment-supply gate
  author_profile.py   AuthorProfile — facts about the lead, no ICP judgment
  posting_account.py  PostingAccount — the identity we post AS
  pricing.py          the one home for every dollar-cost figure
  ...                 quality_judge, thesis_detect, quote_detect, spend_gate, etc.

prompts/              generation, repair, verifier, and inbound system prompts
rubrics/              scoring rubric (v7_patched59), comment rubric (v1.39), field_map
docs/                 specs, handoffs, measurement records, ADRs
dev_loop/             autonomous dev-loop bricks (built, deliberately OFF)
dispatcher/           Cloudflare Worker that drives poster.yml
.github/workflows/    daily_cycle, poster, and ~30 measurement/probe workflows
scripts/              install-hooks.sh (pre-commit surface-drift gate)

CLAUDE.md             guardrails a session can't derive from code — read first
CONTEXT.md            domain glossary; each term binds to the code that enforces it
tests_logic.py        the offline suite (thousands of checks, real sheet data)
```

## The four model-facing surfaces

Four surfaces reach the model and **must agree**; `src/surface_preflight.py`
checks parity across them mechanically. Do not state a rule anywhere else — an
unchecked fifth copy is how the pipeline drifts.

| Surface | Reaches the model as |
|---|---|
| `rubrics/comment_rubric_v1_48.md` | embedded verbatim into the generation prompt |
| `prompts/generation_system.md` | the generator's system prompt |
| `prompts/repair_system.md` | the mechanical-repair pass |
| `prompts/verifier_system.md` | the verifier's system prompt |

**Every edit to a rubric, prompt, or mechanical check goes through the
`rubric-patcher` skill** — always, not just for big changes.

## Setup

Runs unattended in GitHub Actions. Required Actions secrets:

- `GOOGLE_SERVICE_ACCOUNT_JSON` — full service-account JSON key; the account
  must be shared as Editor on the spreadsheet.
- `ANTHROPIC_API_KEY`, `APIFY_TOKEN`
- `UNIPILE_API_KEY`, `UNIPILE_DSN` (e.g. `https://apiXX.unipile.com:XXXX`)

Alerting needs no secret — `run_log.alert()` opens a GitHub issue via the
per-run `GITHUB_TOKEN` (any prior SMTP / `ALERT_EMAIL_*` setup is retired).
**Watch the repo to receive the alert mail.**

Local dev:

```bash
pip install -r requirements.txt
```

## Running the tests

```bash
python run_suites.py
```

The suite runs offline against real sheet fixtures. Notes for anyone adding
checks (the full rules are in `CLAUDE.md`):

- **Green alone proves nothing** — mutation-verify every new check: break it
  deliberately and confirm a *named* test fails.
- `run_suites.py` floors are minimums; raise them when adding tests.
- `KNOWN_SURFACE_PROBLEMS` is a frozen baseline, not a TODO list — never add to
  it to make a build pass.
- `test_stem_ablation.py`, `probe_generation.py`, and the `probe_*` scripts make
  **live billed API calls** — never run them casually.

## Where to read next

- **`CLAUDE.md`** — the guardrails: Config-key blast radius, why the posting
  window ends at 23:59, why cap counting is a union, why supply (not pacing) is
  the binding constraint. Read before touching pipeline behavior.
- **`CONTEXT.md`** — the domain glossary; every term points at the code that
  enforces it.
- **`docs/comment_construction_guide.md`** — the full surface map and the
  canonical-source rule. Read before touching any of the four surfaces.
- **`docs/comment_defect_register.md`** — the record of comment-quality
  findings; read before contradicting one.
