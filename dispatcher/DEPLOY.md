# Deploying the dispatcher (dashboard path)

**Why this file exists.** `wrangler` will not install on Brent's machine — every
download over ~20 MiB fails TLS decryption (a middlebox, not npm; see
`docs`/memory). So `wrangler deploy` is not runnable locally, and the Worker
can drift behind the repo silently.

**It drifted.** Measured 2026-08-15 (`workers_get_worker_code` via the Cloudflare
MCP + `gh run list`): the live `huddleup-poster-dispatcher` Worker is the
**original two-schedule version, deployed 2026-08-07** — it routes only
`20 5…→canary` and everything-else`→poster`. The detection route (`0 */8`,
shipped to this directory 2026-08-14) and the account-safety monitor route
(`13 */12`, wayfinder #185) were both added to `worker.js` + `wrangler.toml`
but **never deployed**. Proof: `detect_replies.yml` runs are 100% `event=schedule`
(GitHub cron), **zero `workflow_dispatch`** — the dispatcher is not driving
detection at all; detection has been surviving on its GitHub-cron backstop
alone, at the ~10% reliability the dispatcher exists to avoid.

This runbook redeploys the **current** `dispatcher/` so detection *and* the
monitor reach the live Worker. Do it **after the branch carrying them is on
`master`** (so `master:dispatcher/` is the complete four-schedule version), then
deploy from `master`.

The deployed `worker.js` must be the four-schedule version whose routing is:

```js
const workflow = event.cron.startsWith("20 5 ")  ? env.CANARY_WORKFLOW
               : event.cron.startsWith("0 */8 ") ? env.DETECT_WORKFLOW
               : event.cron.startsWith("13 ")    ? env.MONITOR_WORKFLOW
               :                                    env.POSTER_WORKFLOW;
```

> ⚠️ **Code and triggers/vars must move together.** Adding the `13 */12` cron in
> the dashboard *without* deploying this `worker.js` sends that cron to the
> deployed `else` branch → it dispatches the **poster**, not the monitor. Same
> for `0 */8`. Do all three steps below in one pass.

## Option A — Cloudflare dashboard (no CLI)

Workers & Pages → **huddleup-poster-dispatcher**.

1. **Code.** *Edit code* (Quick edit) → replace the whole script with
   `dispatcher/src/worker.js` from `master` → **Deploy**.
2. **Variables** (Settings → *Variables and Secrets*). Add two plaintext vars if
   absent — match `dispatcher/wrangler.toml` `[vars]`:
   - `DETECT_WORKFLOW = detect_replies.yml`
   - `MONITOR_WORKFLOW = account-monitor.yml`

   `GH_REPO`, `GH_REF`, `POSTER_WORKFLOW`, `CANARY_WORKFLOW` already exist from
   the 2026-08-07 deploy; the `GH_TOKEN` **secret** is already set — **do not
   touch it.**
3. **Cron triggers** (Settings → *Triggers* → *Cron Triggers*). Add two if
   absent — match `wrangler.toml` `[triggers].crons`:
   - `0 */8 * * *`   (detection)
   - `13 */12 * * *` (account-safety monitor)

   `*/30 12-23,0-4 * * *` (poster) and `20 5 * * *` (canary) already exist.
4. **Save.**

## Verify (from the repo, read-only)

- `gh run list --workflow=detect_replies.yml --json event` starts showing
  `workflow_dispatch` runs near `00/08/16h` UTC (was 100% `schedule`).
- `gh run list --workflow=account-monitor.yml --json event` shows
  `workflow_dispatch` near `01/13h` UTC.
- Health probe: `curl https://huddleup-poster-dispatcher.<subdomain>.workers.dev/`
  returns `"token_configured": true`.
- A wrong workflow filename surfaces itself: the Worker opens a deduped GitHub
  issue on a permanent dispatch failure (401/403/404/422).

## Option B — durable, recommended (one decision needed)

Add a `deploy-dispatcher.yml` Action using `cloudflare/wrangler-action` with a
`CLOUDFLARE_API_TOKEN` repo secret, so `dispatcher/` deploys from CI whenever it
changes — no local `wrangler`, no dashboard drift, and the "wrote the code,
never deployed it" gap cannot recur. Deferred because it needs a Cloudflare API
token minted and stored as a repo secret (Brent's call).
