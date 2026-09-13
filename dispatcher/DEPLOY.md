# Deploying the dispatcher (dashboard path)

**Why this file exists.** `wrangler` will not install on Brent's machine — every
download over ~20 MiB fails TLS decryption (a middlebox, not npm; see
`docs`/memory). So `wrangler deploy` is not runnable locally, and the Worker
can drift behind the repo silently. It has now drifted **twice**.

**Drift #1 (2026-08-15).** The live Worker was the **original two-schedule
version, deployed 2026-08-07** — routing only `20 5…→canary`, everything
else→poster. The detection (`0 */8`) and account-monitor (`13 */12`) routes were
in the repo but **never deployed**: `detect_replies.yml` runs were 100%
`event=schedule`, zero `workflow_dispatch`.

**Drift #2 (2026-09-05).** The opposite failure — the deployed Worker had *lost*
cron triggers. After the daily-cycle schedule was added (`5 8`, 2026-09-04),
only **poster + canary** were registered in Cloudflare's Cron Triggers tab;
**detect, monitor, AND daily were all missing** (detect/monitor dispatches had
stopped after ~08-30). The `worker.js` code and the `[vars]` were correct — only
the trigger list was truncated, most likely by a partial dashboard edit. Brent
re-added the three missing triggers by hand. **Lesson: verify the Cron Triggers
tab has all five, not just that the code and vars look right.**

This runbook redeploys the **current** `dispatcher/` so all five schedules reach
the live Worker. Do it **after the branch carrying them is on `master`** (so
`master:dispatcher/` is the complete five-schedule version), then deploy from
`master`.

The deployed `worker.js` must be the **five-schedule** version whose routing is:

```js
const workflow = event.cron.startsWith("20 5 ")  ? env.CANARY_WORKFLOW
               : event.cron.startsWith("0 */8 ") ? env.DETECT_WORKFLOW
               : event.cron.startsWith("13 ")    ? env.MONITOR_WORKFLOW
               : event.cron.startsWith("5 8 ")  ? env.DAILY_WORKFLOW
               :                                    env.POSTER_WORKFLOW;
```

> ⚠️ **Code and triggers/vars must move together.** Adding a cron in the
> dashboard *without* deploying this `worker.js` sends that cron to the deployed
> `else` branch → it dispatches the **poster**, not the intended workflow. Do all
> three steps below in one pass.

> ⚠️ **Five triggers is the Workers *Paid*-plan ceiling** (Free caps at 3). This
> Worker is at exactly 5. A **6th** schedule cannot be added here — it needs a
> second Worker. The account is Paid (4 triggers demonstrably ran 08-14→08-30).

## Option A — Cloudflare dashboard (no CLI)

Workers & Pages → **huddleup-poster-dispatcher**.

1. **Code.** *Edit code* (Quick edit) → replace the whole script with
   `dispatcher/src/worker.js` from `master` → **Deploy**.
2. **Variables** (Settings → *Variables and Secrets*). All five plaintext vars
   must be present — match `dispatcher/wrangler.toml` `[vars]`:
   - `GH_REPO = brentazcuna/huddleup-pipeline`
   - `GH_REF = master`
   - `POSTER_WORKFLOW = poster.yml`
   - `CANARY_WORKFLOW = poster-canary.yml`
   - `DETECT_WORKFLOW = detect_replies.yml`
   - `MONITOR_WORKFLOW = account-monitor.yml`
   - `DAILY_WORKFLOW = daily_cycle.yml`

   The `GH_TOKEN` **secret** is already set — **do not touch it.**
3. **Cron triggers** (Settings → *Triggers* → *Cron Triggers*). All **five** must
   be present — match `wrangler.toml` `[triggers].crons` exactly:
   - `30 0-23 * * *`      (poster — hourly, all 24h, for the 24h wrap-around
     posting window anchored at 04:30 ET; set 2026-09-13, minute :30 keeps the
     tick off every other cron and lands the 04:30-ET anchor in both EDT/EST)
   - `20 5 * * *`         (canary)
   - `0 */8 * * *`        (detection)
   - `13 */12 * * *`      (account-safety monitor)
   - `5 8 * * *`         (daily-cycle)
4. **Save.** Then re-open the Cron Triggers tab and **count the rows — there must
   be five.** (Drift #2 was three missing triggers that "saved" without error.)

## Verify (from the repo, read-only)

- `gh run list --workflow=detect_replies.yml --event=workflow_dispatch` shows
  runs near `00/08/16h` UTC (was 100% `schedule`).
- `gh run list --workflow=account-monitor.yml --event=workflow_dispatch` shows
  runs near `01/13h` UTC.
- `gh run list --workflow=daily_cycle.yml --event=workflow_dispatch` shows a run
  near `10:05` UTC daily (was late `schedule`-only, firing 4–11h behind the
  06:00-ET slot).
- Health probe: `curl https://huddleup-poster-dispatcher.brentazcuna.workers.dev/`
  returns `"token_configured": true`.
- A wrong workflow filename surfaces itself: the Worker opens a deduped GitHub
  issue on a permanent dispatch failure (401/403/404/422).

Note: daily-cycle is now double-safe. `daily_cycle.yml` carries a `concurrency`
lock (group `daily-cycle`) AND `main.daily()`'s same-UTC-day guard, so even if
both the Worker dispatch and the kept GitHub backstop fire, only one cycle
scrapes. (Before PR #412 an *overlapping* pair could both scrape — the guard is
checked at cycle start but its Run_Log row is written at cycle end.)

## Option B — durable, recommended (one decision needed)

Add a `deploy-dispatcher.yml` Action using `cloudflare/wrangler-action` with a
`CLOUDFLARE_API_TOKEN` repo secret, so `dispatcher/` deploys from CI whenever it
changes — no local `wrangler`, no dashboard drift, and neither "wrote the code,
never deployed it" (drift #1) nor "a hand-edit dropped triggers" (drift #2) can
recur. Deferred because it needs a Cloudflare API token minted and stored as a
repo secret (Brent's call).
