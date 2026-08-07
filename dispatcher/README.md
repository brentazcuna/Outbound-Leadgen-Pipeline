# External poster dispatcher — setup

A Cloudflare Worker that triggers `poster.yml` on a schedule from outside
GitHub, because GitHub creates only ~10% of our scheduled runs.

Everything here is code you can read. **The one thing this repo does not and
must not contain is the GitHub token** — you mint it and paste it into
Cloudflare yourself in step 3. I will not handle it.

---

## What you are setting up

```
Cloudflare cron  ──POST /actions/workflows/poster.yml/dispatches──▶  GitHub
   */30 12-23,0-4                                                      │
   (32 in-window dispatches/day)                                       ▼
                                                                  poster wake
GitHub cron (kept as a backstop, ~10% creation) ──────────────────────┘

poster-canary.yml ──counts dispatched runs + posted comments──▶ GitHub issue
```

The GitHub cron in `poster.yml` **stays**. If the Worker dies, throughput
degrades to today's ~10% rather than to zero, and the canary tells you.

Cost: **$0**. 32 invocations/day is ~960/month against a free-plan limit of
100,000/day, one subrequest each against a limit of 50.

---

## Step 1 — Cloudflare account

Free plan. Cron Triggers are included on it; nothing here needs a paid tier.

Install the CLI:

```bash
npm install -g wrangler
```

Then authenticate — this opens a browser and you approve it in your own
Cloudflare session:

```bash
wrangler login
```

## Step 2 — Mint the GitHub token

In GitHub: **Settings → Developer settings → Personal access tokens →
Fine-grained tokens → Generate new token.**

| Field | Value |
|---|---|
| Repository access | **Only select repositories** → `brentazcuna/huddleup-pipeline` |
| Permissions → Actions | **Read and write** |
| Permissions → Metadata | **Read-only** (mandatory, auto-selected) |
| Expiration | your call — see the warning below |

Nothing else. Do not grant Contents, Workflows, or org-level access.

> **Two things to know before you click generate.**
>
> **This token can trigger any workflow in the repo, including the billed
> ones** (`stem-ablation.yml`, `rescore-sample.yml`,
> `test-generation-comparison.yml`). GitHub has no per-workflow scoping —
> `Actions: write` is all-or-nothing. Repo-scoping it is the tightest
> available control.
>
> **Fine-grained PATs cap at 366 days and expire silently.** When it does,
> the Worker gets 401 on every tick and posting quietly falls back to ~10%.
> The Worker opens a GitHub issue on 401 precisely because of this — but set
> a calendar reminder anyway, and see *Removing the expiry cliff* below.

## Step 3 — Store the token (you do this, not me)

```bash
cd dispatcher
wrangler secret put GH_TOKEN
```

Paste at the prompt. It is encrypted at rest by Cloudflare, is never written
to `wrangler.toml`, and cannot be read back out — only overwritten.

## Step 4 — Deploy

```bash
cd dispatcher
wrangler deploy
```

## Step 5 — Verify it actually works

Do all three. A dispatcher that looks deployed and silently does nothing is
the exact failure this whole design is built around.

**5a. Is it configured?**

```bash
curl https://huddleup-poster-dispatcher.<your-subdomain>.workers.dev/
```

Expect `"token_configured": true`. This endpoint deliberately reveals nothing
about the token itself.

**5b. Does a dispatch actually reach GitHub?** Force one tick without waiting
for the cron:

```bash
wrangler dev --test-scheduled
```

then in another terminal:

```bash
curl "http://localhost:8787/__scheduled?cron=*/30+12-23,0-4+*+*+*"
```

You should see `[dispatch poster.yml] ok (204)`. **204 is success, not 200.**

**5c. Did GitHub create the run?**

```bash
gh run list --workflow=poster.yml --limit 5
```

The newest entry should say `workflow_dispatch`.

**5d. Confirm the canary path.** Run it once by hand so you have seen it work
before you need it:

```bash
gh workflow run poster-canary.yml --ref master
```

## Step 6 — Watch the repo

The Worker and the pipeline both alert by opening a GitHub issue. Set the
repo to **Watch → All Activity** (or at least Issues), or nothing reaches
your inbox. Alerting has never actually fired in production here — the repo
has zero issues, open or closed — so treat the path as unproven until one
lands.

---

## Watching it day to day

Live logs:

```bash
wrangler tail
```

Confirm dispatches are landing:

```bash
gh run list --workflow=poster.yml --limit 40
```

## When it breaks

| Symptom | Cause | Fix |
|---|---|---|
| Issue: `dispatcher cannot trigger poster.yml`, HTTP 401 | token expired or revoked | mint a new one (step 2), `wrangler secret put GH_TOKEN` |
| Same, HTTP 403 | token lost `Actions: write`, **or the User-Agent header is missing** | check permissions; GitHub rejects UA-less requests as 403, which reads like a permissions error |
| Same, HTTP 404 | workflow file renamed, or repo path wrong | fix `GH_REPO` / `POSTER_WORKFLOW` in `wrangler.toml` |
| Same, HTTP 422 | `GH_REF` names a branch that does not exist | fix `GH_REF` |
| Issue: `poster canary below floor`, dispatches low | Worker not firing | step 5a, then `wrangler tail` |
| Issue: `poster canary below floor`, posts low but dispatches fine | downstream of the schedule | check `Config!breaker_tripped` and the latest poster run log |
| Silence, and posting is thin | **the Worker is deployed but its cron was never registered** | `wrangler deployments list`, redeploy |

Transient failures (5xx, network) are logged and **not** alerted. GitHub
returned HTTP 500 twice in one session on 2026-08-06 and both retries
succeeded; one missed dispatch of 32 is worth nothing, and alerting on it
would train you to ignore the issue that matters.

## Removing the expiry cliff

If the annual token rotation is a landmine you would rather not carry, swap
the PAT for a **GitHub App** installed on the one repo with
`Actions: read and write`. The Worker then exchanges a signed JWT for a
short-lived installation token on each tick — no expiry, no rotation. It is
roughly 30 extra lines in `worker.js` plus generating a private key. Worth
doing if this is meant to be infrastructure you stop thinking about; not
worth doing to get it running today.

## What this does not fix

**Run creation, not run execution.** Two poster runs died on 2026-08-06 at
exactly 15 minutes having recorded zero steps — created fine, then never
given a runner, then killed by `timeout-minutes`. A dispatcher pushes
*creation* to ~100%; a dispatched run can still starve for a runner the same
way. `poster.yml`'s `timeout-minutes` was raised 15 → 30 in the same change
for that reason, and it matters more with a dispatcher, not less: ~32
runs/day go into the same runner pool.
