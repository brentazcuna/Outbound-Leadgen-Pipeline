# HuddleUp Pipeline

An unattended LinkedIn engagement pipeline for HuddleUp. Every day it finds
relevant posts, scores them for fit, drafts a comment in the account owner's
voice, checks it, and posts it under a daily cap. It then watches for author
replies and accepted connections and drafts the follow-ups.

| | |
|---|---|
| **Runs on** | GitHub Actions, scheduled by a Cloudflare Worker ([`dispatcher/`](dispatcher/)) |
| **System of record** | A Google Sheet, with selected tabs on Cloudflare D1 ([`src/d1_store.py`](src/d1_store.py)) |
| **Models** | Anthropic Claude (generation, verification, scoring, inbound drafting) |
| **Scraping** | Apify by default, Firecrawl as an alternative ([`src/scrape_backend.py`](src/scrape_backend.py)) |
| **Posting** | Unipile ([`src/unipile.py`](src/unipile.py), [`src/unipile_v2.py`](src/unipile_v2.py)) |

> **This README is orientation, not live state.** Whether the pipeline is
> paused, what the cap is and which account posts all live on the sheet's
> **Config** tab and change without a code change. To read them, run
> `sheet-maintenance.yml` with `mode=report` (prints the whole Config tab,
> writes nothing). Current work is tracked in the pinned
> [Control panel issue](https://github.com/brentazcuna/huddleup-pipeline/issues/319),
> and [`CLAUDE.md`](CLAUDE.md) holds the guardrails the code cannot tell you.

## Contents

- [How it works](#how-it-works)
- [A day in the pipeline](#a-day-in-the-pipeline)
- [Entrypoints](#entrypoints)
- [Repository layout](#repository-layout)
- [The four model-facing surfaces](#the-four-model-facing-surfaces)
- [Setup](#setup)
- [Tests](#tests)
- [Further reading](#further-reading)

## How it works

**The sheet is the hand-off.** Every stage reads its input from sheet state and
writes its output back, so any stage can crash and the next run recovers from
the sheet alone. Tabs listed in the `D1_TABS` repository variable are read and
written through D1 instead, behind the same interface in
[`src/sheets.py`](src/sheets.py).

**Config lives on the sheet, not in code.** Code defaults are deliberately
fail-open (a missing Config row must not silently disable a stage), so the
defaults in `src/config.py` do not tell you what is running. The sheet always
wins.

| Stage | Module | What it does |
|---|---|---|
| 0-1 Scrape | `scrape_backend.py` → `apify_client.py` / `firecrawl_client.py` | Pulls candidate posts; `SCRAPE_BACKEND` picks the backend and an unknown value fails closed |
| 2 Score | `scoring.py`, `action_tier.py` | Scores ICP fit, applies the weekly author cap and the eligibility gate, writes Scored Posts |
| 3 Generate | `generation.py` | Drafts the comment and runs the regeneration loop |
| Repair | `mechanical_checks.py`, `repair_205.py` | Code-enforced comment checks and the mechanical repair pass |
| 4 Verify | `verifier.py` | Advisory review: flags wording reuse, never removes a comment |
| 5 Queue sync | `queue_sync.py` | Moves decisions between Scored Posts and the Comment Review Queue |
| 6 Post | `poster.py`, `pacing.py`, `ledger.py` | Posts through Unipile under pacing, caps and breakers; appends the Engagement Log |
| 7 Log | `run_log.py` | Writes a Run_Log row and raises alerts |

`daily` runs queue sync **twice** on purpose: once before generation, so
yesterday's decisions gate today's eligibility, and once after verification, so
today's decisions land in the same cycle.

**Alerts open a GitHub issue** through the run's own `GITHUB_TOKEN`; no mail
secret is involved. Watch this repository to receive them.

## A day in the pipeline

The Cloudflare Worker in [`dispatcher/`](dispatcher/) is the scheduler. It fires
each workflow through `workflow_dispatch`, because GitHub drops or delays a
large share of `schedule:` runs. Its cron table in
[`dispatcher/wrangler.toml`](dispatcher/wrangler.toml) is the source of truth;
in outline:

| When | Workflow | Runs |
|---|---|---|
| Early morning ET | `daily_cycle.yml` | `daily`: scrape, score, generate, verify, sync, log |
| Hourly | `poster.yml` | `post`: one posting wake, inside the Config posting window |
| About every 8 hours | `detect_replies.yml` | `detect`: author replies and accepted connections |
| Twice a day | `account-monitor.yml` | `monitor`: account restriction check |
| Daily, plus its own cron | `poster-canary.yml` | Alerts if the Worker stops dispatching |

`poster-canary.yml` keeps its own GitHub cron on purpose: it is the
dead-man's switch for the Worker and cannot rely on the Worker to run it.

Replies are handled each morning with the `/process-replies` Claude Code
command, which drafts new captures, re-checks recent drafts and marks the
approved ones `ready`. The auto-reply and auto-connect senders only send rows
marked `ready`, each from that row's own account.

## Entrypoints

All entrypoints are `python -m src.main <command>`.

| Group | Commands | Notes |
|---|---|---|
| Core | `daily`, `post` | The daily cycle and one posting wake |
| Inbound | `detect`, `generate-replies`, `monitor` | Read-only or draft-only; never post |
| Senders | `auto-reply`, `auto-connect` | Dry runs; the `-live` variants send `ready` rows |
| Campaign lane | `campaign-connect`, `campaign-detect`, `campaign-followup` | A standalone three-touch campaign, separate from the main pipeline; each has a `-live` variant |

## Repository layout

```
src/                    the pipeline
  main.py               every entrypoint
  core.py               constants, URL normalization, state machine, schemas
  config.py             Config-tab loader and the breaker latch
  sheets.py, d1_store.py  storage: Google Sheets, with D1 for D1_TABS
  claude_api.py         Anthropic wrapper with per-cycle token and cost accounting
  ledger.py             cap counting
  pacing.py             posting window and rate limits
  action_tier.py        is_eligible(): the comment-supply gate
  pricing.py            every dollar-cost figure in one place
  campaign_*.py         the standalone campaign lane
  surface_preflight.py  parity checks across the model-facing surfaces
prompts/                system prompts: generation, repair, verifier, inbound, stance critique
rubrics/                scoring rubrics, comment rubrics, field map
docs/                   specs, guides, measurements, ADRs (indexed in docs/README.md)
dispatcher/             Cloudflare Worker that schedules the workflows
d1-view/                Cloudflare Worker page for browsing the D1 tables
dev_loop/               autonomous dev-loop components (built, deliberately off)
eval_ideals/            labeled ideal comments (Derek/Brent) for offline evaluation
.github/workflows/      57 workflows: the pipeline, plus maintenance, measurement and probes
.claude/                project skills (rubric-patcher, breaker-triage) and commands
scripts/                install-hooks.sh (pre-commit surface-drift gate)

CLAUDE.md               guardrails a session cannot derive from the code; read first
CONTEXT.md              domain glossary; each term binds to the code that enforces it
run_suites.py           runs every offline test suite against its floor
tests_logic.py          the main offline suite
```

Most root-level `*.py` scripts are run by a workflow or a test by name, so they
stay at the root.

## The four model-facing surfaces

Four files reach the model and must agree. `src/surface_preflight.py` checks
parity across them mechanically, so rules are stated there and nowhere else;
an unchecked copy elsewhere is how the pipeline drifts.

| Surface | Reaches the model as |
|---|---|
| `rubrics/comment_rubric_v1_XX.md` (the version `src/generation.py` names) | embedded verbatim into the generation prompt |
| `prompts/generation_system.md` | the generator's system prompt |
| `prompts/repair_system.md` | the mechanical-repair pass |
| `prompts/verifier_system.md` | the verifier's system prompt |

Every edit to a rubric, prompt or mechanical check goes through the
`rubric-patcher` skill in `.claude/skills/`.

## Setup

The pipeline runs unattended in GitHub Actions. Actions secrets it uses:

| Secret | For |
|---|---|
| `GOOGLE_SERVICE_ACCOUNT_JSON` | The sheet; the service account needs Editor access |
| `D1_ACCOUNT_ID`, `D1_API_TOKEN`, `D1_DATABASE_ID` | Tabs stored on D1 |
| `ANTHROPIC_API_KEY` | Model calls |
| `APIFY_TOKEN`, `FIRECRAWL_API_KEY` | Scraping |
| `UNIPILE_API_KEY`, `UNIPILE_DSN`, `UNIPILE_V2_API_KEY` | Posting, detection and account checks (v2 for `acc_` accounts) |
| `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` | Deploying the `dispatcher/` and `d1-view/` Workers |
| `CLAUDE_CODE_OAUTH_TOKEN` | Workflows that run Claude Code |

Local development:

```bash
pip install -r requirements.txt
```

## Tests

```bash
python run_suites.py
```

The suites run offline against recorded sheet data. Before adding a check, read
the Verification section of [`CLAUDE.md`](CLAUDE.md). In short:

- **Green alone proves nothing.** Break each new check on purpose and confirm a
  named test fails.
- The floors in `run_suites.py` are minimums. Raise them when you add tests.
- `KNOWN_SURFACE_PROBLEMS` is a frozen baseline. Never add to it to make a
  build pass.
- `test_stem_ablation.py`, `probe_generation.py` and the other `probe_*`
  scripts make **live, billed API calls**. Do not run them casually.

## Further reading

| Read | When |
|---|---|
| [`CLAUDE.md`](CLAUDE.md) | Before changing pipeline behavior |
| [`CONTEXT.md`](CONTEXT.md) | To learn the domain vocabulary |
| [`docs/README.md`](docs/README.md) | To find a spec, measurement or decision |
| [`docs/comment_construction_guide.md`](docs/comment_construction_guide.md) | Before touching any model-facing surface |
| [`docs/comment_defect_register.md`](docs/comment_defect_register.md) | Before contradicting a recorded finding |
