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
   30 0-23                                                             │
   (24 dispatches/day, 24h wrap window anchored 04:30 ET)              ▼
                                                                  poster wake
GitHub cron (kept as a backstop, ~10% creation) ──────────────────────┘

poster-canary.yml ──counts dispatched runs + posted comments──▶ GitHub issue
```

The GitHub cron in `poster.yml` **stays**. If the Worker dies, throughput
degrades to today's ~10% rather than to zero, and the canary tells you.

Cost: **$0**. 32 invocations/day is ~960/month against a free-plan limit of
100,000/day, one subrequest each against a limit of 50.

---

## Two ways in

**Route A, the dashboard.** No CLI, no npm, everything in the browser. Use
this one unless you have a reason not to — the Worker is a single file with
no build step, so the CLI buys nothing here.

**Route B, `wrangler`.** Steps 1B/3B/4B below. Needed only if you want
`wrangler tail` for live logs or `wrangler dev` for local testing.

> **`wrangler` would not install on Brent's machine, 2026-08-07.** Every
> download over ~20 MiB dies mid-stream — `curl` moved exactly 20,972,544
> bytes of the ~100 MB `workerd` binary and then failed to decrypt. Node
> (`ERR_SSL_CIPHER_OPERATION_FAILED`), Python
> (`DECRYPTION_FAILED_OR_BAD_RECORD_MAC`) and curl/schannel
> (`SEC_E_DECRYPT_FAILURE`) all fail identically on the same URL, which makes
> it a TLS-inspecting middlebox (antivirus or a proxy with a scan-size cap),
> not an npm problem. Single-socket, extended retries and an unsandboxed shell
> all made no difference. **If you hit this, take Route A** — it downloads
> nothing.

## Step 1A — Create the Worker in the dashboard

Free plan. Cron Triggers are included on it; nothing here needs a paid tier.

1. **Workers & Pages → Create → Start with Hello World! → Deploy.**
   Name it `huddleup-poster-dispatcher`.
2. **Edit code**, delete the placeholder, paste all of
   [`src/worker.js`](src/worker.js), **Deploy**.
3. **Settings → Variables and Secrets**, add these four as **plain text**
   (they are configuration, not secrets — they are in `wrangler.toml` in a
   public-readable repo already):

   | Name | Value |
   |---|---|
   | `GH_REPO` | `brentazcuna/huddleup-pipeline` |
   | `GH_REF` | `master` |
   | `POSTER_WORKFLOW` | `poster.yml` |
   | `CANARY_WORKFLOW` | `poster-canary.yml` |

4. **Settings → Triggers → Cron Triggers → Add**, twice:

   | Cron | What it fires |
   |---|---|
   | `30 0-23 * * *` | the poster, 24×/day (24h wrap window, 04:30 ET anchor) |
   | `20 5 * * *` | the canary, once/day |

   **Both, and exactly these strings.** `worker.js` routes by matching
   `20 5 ` against `event.cron`; a retuned cron with an unchanged prefix means
   the canary silently never fires. `tests_logic.py` checks that pairing
   against `wrangler.toml`, so **if you change a cron here, change it there
   too** or the repo's record of what is deployed goes stale.

Then skip to **Step 2**, and use **Step 3A** for the token.

## Step 1B — Cloudflare account, via the CLI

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
| Permissions → Issues | **Read and write** |
| Permissions → Metadata | **Read-only** (mandatory, auto-selected) |
| Expiration | your call — see the warning below |

Nothing else. Do not grant Contents, Workflows, or org-level access.

> **`Issues: Read and write` is not optional, and this README told you the
> opposite until 2026-08-07.** The Worker alerts by opening a GitHub issue;
> creating one requires that scope. With `Actions: write` alone the Worker
> dispatches perfectly and every alert it raises 403s into a log nobody reads
> — configured-looking, green, and silent, which is the exact failure this
> project already lived through for three weeks with SMTP.
>
> **If your token already exists without it:** edit the token in GitHub and
> add the permission. No rotation needed, and nothing to redeploy — the
> Worker reads the same secret.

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
>
> **The Worker cannot alert you about this, and it is important to know why.**
> Its alert is sent with the same token whose failure it is reporting, so on
> 401 the alert POST 401s too. That is structural, not a bug. **The alarm that
> actually fires on expiry is `poster-canary.yml`**, which runs on GitHub's
> own per-run token and is independent of this PAT — it is why the canary
> counts dispatched runs and not only posted comments. Set a calendar
> reminder as well, and see *Removing the expiry cliff* below, which deletes
> the problem rather than watching for it.

## Step 3A — Store the token, dashboard (you do this, not me)

**Settings → Variables and Secrets → Add**, name `GH_TOKEN`, and set the type
to **Secret**, not Text. Paste the value, save, and **Deploy**.

Secret is the whole point: a Text variable is readable back out of the
dashboard by anyone with account access, a Secret is not. If you pick the
wrong type there is no fixing it in place — rotate the token.

## Step 3B — Store the token, CLI

```bash
cd dispatcher
wrangler secret put GH_TOKEN
```

Paste at the prompt. It is encrypted at rest by Cloudflare, is never written
to `wrangler.toml`, and cannot be read back out — only overwritten.

## Step 4B — Deploy from the CLI

Route A already deployed in step 1A. This is the CLI equivalent:

```bash
cd dispatcher
wrangler deploy
```

## Step 5 — Verify it actually works

Do all four. A dispatcher that looks deployed and silently does nothing is
the exact failure this whole design is built around.

**5a. Is it configured?**

```bash
curl https://huddleup-poster-dispatcher.<your-subdomain>.workers.dev/
```

Expect `"token_configured": true`. This endpoint deliberately reveals nothing
about the token itself.

**5b. Does a dispatch actually reach GitHub?**

*Route A:* there is no "fire this cron now" button in the dashboard. Wait for
the next `:00` or `:30` inside the window, then open **Workers & Pages →
huddleup-poster-dispatcher → Logs** (enable Real-time logs first). You want
`[dispatch poster.yml] ok (204)`. **204 is success, not 200** — if you see any
other status, the table under *When it breaks* names it.

*Route B:* force a tick without waiting:

```bash
wrangler dev --test-scheduled
```

then in another terminal:

```bash
curl "http://localhost:8787/__scheduled?cron=30+0-23+*+*+*"
```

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

Live logs — **Workers & Pages → huddleup-poster-dispatcher → Logs**, or:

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
| Same, HTTP 404 | workflow file renamed, or repo path wrong | fix `GH_REPO` / `POSTER_WORKFLOW` -- dashboard Variables, or `wrangler.toml` |
| Same, HTTP 422 | `GH_REF` names a branch that does not exist | fix `GH_REF` |
| Issue: `poster canary below floor`, dispatches low | Worker not firing | step 5a, then the Logs tab (or `wrangler tail`) |
| Issue: `poster canary below floor`, posts low but dispatches fine | downstream of the schedule | check `Config!breaker_tripped` and the latest poster run log |
| Silence, and posting is thin | **the Worker is deployed but its cron was never registered** -- the commonest Route A mistake, since code and triggers are saved separately | Settings -> Triggers, confirm BOTH crons are listed; or `wrangler deployments list` |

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
