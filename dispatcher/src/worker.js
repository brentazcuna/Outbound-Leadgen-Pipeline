/**
 * External scheduler for the HuddleUp poster.
 *
 * Fires `POST /repos/{repo}/actions/workflows/{file}/dispatches` on Cloudflare
 * cron. See wrangler.toml for why (GitHub creates ~10% of our scheduled runs;
 * dispatched runs bypass that policy entirely).
 *
 * DESIGN CONSTRAINTS, all of them learned the hard way on this project:
 *
 *   1. A DEAD DISPATCHER MUST NOT BE SILENT. The pipeline already spent ~3
 *      weeks live with alerting misconfigured, every alert going to an Actions
 *      log nobody reads while the run exited green. So a PERMANENT failure
 *      opens a GitHub issue, deduped by title exactly the way
 *      src/run_log.alert does.
 *
 *      THIS PATH CANNOT REPORT A 401, AND 401 IS THE EXPIRY CASE. The alert
 *      is sent with the SAME token whose failure it is reporting, so when the
 *      PAT expires the alert POST authenticates with the dead credential and
 *      401s too. Nothing inside this Worker can fix that -- it is structural,
 *      not a bug to be tidied. What actually covers token expiry is
 *      poster-canary.yml, which runs on GitHub's own per-run GITHUB_TOKEN and
 *      is independent of this PAT; that is why it counts dispatched runs
 *      rather than only posted comments. Treat the issue-on-failure below as
 *      covering 403/404/422 -- misconfiguration -- and treat the canary as
 *      the expiry alarm.
 *
 *      The token needs `Issues: Read and write` for any of this to work at
 *      all. `Actions: write` alone lets it dispatch and NOT alert, which
 *      looks fine right up until the moment it matters. See
 *      dispatcher/README.md step 2.
 *
 *   2. TRANSIENT FAILURES MUST NOT ALERT. GitHub returned HTTP 500 twice
 *      during one session on 2026-08-06; both retries succeeded. One missed
 *      dispatch of 32 is worth nothing. Alerting on it would train you to
 *      ignore the issue that matters. Only 401/403/404/422 -- the ones that
 *      stay broken until a human acts -- open an issue.
 *
 *   3. THIS WORKER IS NOT THE ONLY WATCHER. It cannot detect its own death.
 *      poster-canary.yml counts dispatched runs from the GitHub side and is
 *      what catches "the Worker stopped being invoked at all".
 */

const GH_API = "https://api.github.com";

// GitHub REJECTS API requests with no User-Agent. Workers do not set one for
// you. This is the single most common way a Worker->GitHub integration fails,
// and it fails as a 403 that reads like a permissions problem.
const UA = "huddleup-poster-dispatcher";

// Same prefix src/run_log.py uses, so dispatcher alerts and pipeline alerts
// land in one place and read as one stream.
const ALERT_TITLE_PREFIX = "[HuddleUp pipeline]";

// Status codes that will still be broken on the next cron tick. Everything
// else (5xx, network errors, rate limits) is logged and left alone.
const PERMANENT = new Set([401, 403, 404, 422]);

function ghHeaders(token) {
  return {
    Authorization: `Bearer ${token}`,
    Accept: "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": UA,
    "Content-Type": "application/json",
  };
}

/**
 * Number of an OPEN issue with this exact title, or null.
 *
 * `/issues` returns PULL REQUESTS too. Without the `pull_request` filter a PR
 * whose title happened to match would swallow every later alert as a comment
 * on itself -- the alert would look delivered while being invisible. Same bug
 * src/run_log.py:_open_alert_issue guards against; same guard here.
 */
async function findOpenIssue(env, token, title) {
  const resp = await fetch(
    `${GH_API}/repos/${env.GH_REPO}/issues?state=open&per_page=100`,
    { headers: ghHeaders(token) },
  );
  if (!resp.ok) return null;
  const items = await resp.json();
  for (const item of items) {
    if (item.pull_request) continue;
    if (item.title === title) return item.number;
  }
  return null;
}

/**
 * Best-effort GitHub issue. MUST NOT THROW -- it is called from the failure
 * path, and an exception escaping here would replace the failure being
 * reported with an alerting failure, losing the original. Every branch logs,
 * so `wrangler tail` stays a complete record even when the API call fails.
 *
 * Deduped by title: a bad token fails on all 32 dispatches a day, and 32
 * identical issues would bury the one that matters. A recurrence becomes a
 * comment on the open issue instead.
 */
async function alert(env, token, subject, body) {
  const title = `${ALERT_TITLE_PREFIX} ${subject}`;
  console.log(`[ALERT] ${title}\n${body}`);
  try {
    const existing = await findOpenIssue(env, token, title);
    const url = existing
      ? `${GH_API}/repos/${env.GH_REPO}/issues/${existing}/comments`
      : `${GH_API}/repos/${env.GH_REPO}/issues`;
    const payload = existing ? { body } : { title, body };
    const resp = await fetch(url, {
      method: "POST",
      headers: ghHeaders(token),
      body: JSON.stringify(payload),
    });
    if (!resp.ok) {
      console.log(`[ALERT FAILED: HTTP ${resp.status}] ${await resp.text()}`);
    }
  } catch (err) {
    console.log(`[ALERT FAILED: ${err}]`);
  }
}

/**
 * Dispatch one workflow. Returns true on success.
 *
 * A successful dispatch is HTTP 204 WITH NO BODY -- not 200. Treating "not an
 * error status" as success is fine here, but do not expect JSON back.
 */
async function dispatch(env, token, workflow) {
  let resp;
  try {
    resp = await fetch(
      `${GH_API}/repos/${env.GH_REPO}/actions/workflows/${workflow}/dispatches`,
      {
        method: "POST",
        headers: ghHeaders(token),
        body: JSON.stringify({ ref: env.GH_REF }),
      },
    );
  } catch (err) {
    // Network-level failure. Transient by assumption -- see constraint 2.
    console.log(`[dispatch ${workflow}] network error, not alerting: ${err}`);
    return false;
  }

  if (resp.status === 204) {
    console.log(`[dispatch ${workflow}] ok (204)`);
    return true;
  }

  const detail = await resp.text();
  if (!PERMANENT.has(resp.status)) {
    console.log(
      `[dispatch ${workflow}] transient HTTP ${resp.status}, not alerting: ${detail}`,
    );
    return false;
  }

  // Permanent. The subject line is deliberately stable across recurrences so
  // the dedupe in alert() collapses them onto one issue.
  //
  // On 401 this call is EXPECTED to fail -- see constraint 1 in the header.
  // It is still made, because alert() logs every branch and a
  // "[ALERT FAILED: HTTP 401]" line in the Worker log is itself the diagnosis
  // for anyone who looks. The alarm that actually reaches a human in that
  // case is poster-canary.yml.
  await alert(
    env,
    token,
    `dispatcher cannot trigger ${workflow}`,
    [
      `The Cloudflare Worker got HTTP ${resp.status} dispatching \`${workflow}\`` +
        ` on ref \`${env.GH_REF}\`. This will not fix itself.`,
      "",
      "Most likely, in order:",
      "  - the fine-grained PAT expired (they cap at 366 days) -> 401",
      "  - the PAT lost `Actions: read and write` on this repo -> 403",
      "  - the workflow file or the ref was renamed -> 404 / 422",
      "",
      "Until this is fixed the poster falls back to GitHub's own cron, which",
      "creates ~10% of its scheduled runs. Posting continues, at roughly a",
      "third of the intended rate.",
      "",
      "Fix: mint a new token and `wrangler secret put GH_TOKEN`. See",
      "dispatcher/README.md.",
      "",
      "```",
      detail.slice(0, 1000),
      "```",
    ].join("\n"),
  );
  return false;
}

export default {
  async scheduled(event, env, ctx) {
    const token = env.GH_TOKEN;
    if (!token) {
      // Cannot alert -- alerting needs the same token. Logs only, which is
      // exactly why README.md makes verifying the first dispatch a step.
      console.log("[fatal] GH_TOKEN secret is not set; nothing dispatched.");
      return;
    }
    // event.cron is the literal cron string from wrangler.toml, which is how
    // one Worker now serves FIVE schedules. Matching on a leading prefix
    // rather than the whole string keeps this from breaking if any one
    // cadence is retuned elsewhere in its own field (e.g. the poster's UTC
    // hour span). Poster is the else branch, so its exact string never gates
    // routing; the four MATCHED prefixes -- canary `20 5`, detection `0 */8`,
    // account-monitor `13 */12`, daily-cycle `5 8` -- are distinct from each
    // other and from the poster cron (`30 0-23`: hourly all 24h for the 24h
    // wrap-around posting window, 2026-09-13; minute :30 keeps it off every
    // matched tick), so this dispatch cannot be ambiguous between them. Daily's
    // `5 8` (08:05) is deliberately off detection's `0 */8` (08:00) by the :05
    // minute, so the two 08:00-ish ticks route unambiguously.
    //
    // DETECTION (Inbound Stage 4, `0 */8`) and the ACCOUNT-SAFETY MONITOR
    // (wayfinder #185, `13 */12`) are both read-only wrt posting. Their GitHub
    // `schedule:` crons were STRIPPED (Cloudflare-only, 2026-09-13), so a dropped
    // dispatch just skips that read-only stage this tick -- harmless, and there
    // is no GitHub backstop behind them anymore. Neither gets special handling
    // beyond routing to its own workflow file.
    //
    // DAILY-CYCLE (`5 8`) is NOT read-only: it scrapes, scores and generates the
    // day's supply and it SPENDS. Its GitHub cron was stripped too, so this is
    // the ONLY driver -- a dropped dispatch means NO supply that day (no ~10%
    // backstop). The only DOUBLE-fire left is a manual `force` dispatch; the
    // same-UTC-day guard in main.daily() no-ops any second cycle before any Apify
    // call (force deliberately bypasses it). See there.
    const workflow = event.cron.startsWith("20 5 ")
      ? env.CANARY_WORKFLOW
      : event.cron.startsWith("0 */8 ")
      ? env.DETECT_WORKFLOW
      : event.cron.startsWith("13 ")
      ? env.MONITOR_WORKFLOW
      : event.cron.startsWith("5 8 ")
      ? env.DAILY_WORKFLOW
      : env.POSTER_WORKFLOW;
    ctx.waitUntil(dispatch(env, token, workflow));

    // CONNECTOR PIGGYBACK (auto-connect-live). NO 6th cron: this Worker is at
    // Cloudflare's 5-cron-trigger ceiling (wrangler.toml [triggers].crons), so
    // the connector RIDES the poster's in-window fire (`30 0-23`, the else
    // branch above) rather than getting its own schedule. It dispatches a
    // SEPARATE waitUntil, so a connector failure never affects the poster
    // dispatch and vice-versa, and it reuses dispatch()'s 401/403/404/422
    // alerting keyed on the workflow name.
    //
    // GATED TO EVEN UTC HOURS -> ~9 landing wakes/day (half the poster's 16),
    // enough that the connector's OWN governors (autosend_connect flag, 2-4h
    // next_connect_not_before spacing, <=1/account/wake, DAILY_INVITE_CAP)
    // become the real rate limit, while bounding the extra GitHub Actions
    // minutes: every dispatch bills a ~1-min minimum EVEN for a spacing-blocked
    // no-op wake, and on this PRIVATE repo an Actions-minute overage silently
    // halts ALL workflows with no alert (memory actions-minutes-overage-silent-
    // halt). Do NOT mirror the poster's full 16x/day here.
    //
    // FAIL-CLOSED on a bad clock: an absent/garbage event.scheduledTime makes
    // getUTCHours() NaN, Number.isInteger(NaN) is false, so we DO NOT dispatch
    // -- the safer direction (fewer invites, never a surprise burst). Guarded
    // on CONNECT_WORKFLOW being set, so a deploy that has not added that var is
    // a clean no-op, never a 404 alert.
    if (workflow === env.POSTER_WORKFLOW && env.CONNECT_WORKFLOW) {
      const hour = new Date(event.scheduledTime).getUTCHours();
      if (Number.isInteger(hour) && hour % 2 === 0) {
        ctx.waitUntil(dispatch(env, token, env.CONNECT_WORKFLOW));
      }
    }

    // FAN-OUT [2026-09-13]. Cloudflare is now the SOLE scheduler: the GitHub
    // `schedule:` crons on all of these were stripped (unreliable -- daily fired
    // up to ~5h late). Each rides an existing tick as a SEPARATE waitUntil (a
    // failure never touches the poster) and is var-gated (a deploy missing the
    // var is a clean no-op, never a 404 alert). Cadence guards derive from
    // event.scheduledTime; a garbage clock -> getUTCHours() NaN -> every guard
    // false -> skip, the same fail-closed direction as the connector above.
    // NOTE this adds DISPATCHES per tick, not cron TRIGGERS -- still 5 triggers,
    // so the per-Worker cron ceiling never binds. Tick map: dispatcher/README.md.
    //
    // generate_replies rides the DETECTION tick (0/8/16 UTC = its old `30 */8`).
    if (workflow === env.DETECT_WORKFLOW && env.GENREPLIES_WORKFLOW) {
      ctx.waitUntil(dispatch(env, token, env.GENREPLIES_WORKFLOW));
    }
    // The rest ride poster ticks on their mapped UTC hour / weekday.
    if (workflow === env.POSTER_WORKFLOW) {
      const now = new Date(event.scheduledTime);
      const h = now.getUTCHours();
      const day = now.getUTCDay(); // 0=Sun..1=Mon; NaN -> all comparisons false
      if (env.REPLY_WORKFLOW && h >= 13 && h <= 22) {
        ctx.waitUntil(dispatch(env, token, env.REPLY_WORKFLOW)); // was 9,39 13-22
      }
      if (env.CONNQUEUE_WORKFLOW && h === 12) {
        ctx.waitUntil(dispatch(env, token, env.CONNQUEUE_WORKFLOW)); // was 17 12
      }
      if (env.V2CENSUS_WORKFLOW && h === 12) {
        ctx.waitUntil(dispatch(env, token, env.V2CENSUS_WORKFLOW)); // was 0 11, now after daily
      }
      if (env.REFRESHHEALTH_WORKFLOW && h === 15) {
        ctx.waitUntil(dispatch(env, token, env.REFRESHHEALTH_WORKFLOW)); // was 30 15
      }
      if (env.QUOTECENSUS_WORKFLOW && h === 13 && day === 1) {
        ctx.waitUntil(dispatch(env, token, env.QUOTECENSUS_WORKFLOW)); // was 0 13 Mon
      }
      if (env.THESISCENSUS_WORKFLOW && h === 13 && day === 1) {
        ctx.waitUntil(dispatch(env, token, env.THESISCENSUS_WORKFLOW)); // was 0 13 Mon
      }
      // Accreditation campaign (Derek's account): detect, then connect, then
      // follow-up, one per day each. No-op in code until campaign_accred_live.
      if (env.CAMPAIGN_DETECT_WORKFLOW && h === 13) {
        ctx.waitUntil(dispatch(env, token, env.CAMPAIGN_DETECT_WORKFLOW));
      }
      if (env.CAMPAIGN_CONNECT_WORKFLOW && h === 14) {
        ctx.waitUntil(dispatch(env, token, env.CAMPAIGN_CONNECT_WORKFLOW));
      }
      if (env.CAMPAIGN_FOLLOWUP_WORKFLOW && h === 15) {
        ctx.waitUntil(dispatch(env, token, env.CAMPAIGN_FOLLOWUP_WORKFLOW));
      }
    }
  },

  /**
   * Manual health check: `curl https://<worker>.workers.dev/`.
   * Deliberately does NOT dispatch and deliberately reveals nothing about the
   * token -- it is a "is this Worker deployed and configured" probe, reachable
   * by anyone who knows the URL.
   */
  async fetch(request, env) {
    return new Response(
      JSON.stringify({
        worker: "huddleup-poster-dispatcher",
        repo: env.GH_REPO,
        ref: env.GH_REF,
        token_configured: Boolean(env.GH_TOKEN),
        connect_piggyback_configured: Boolean(env.CONNECT_WORKFLOW),
      }),
      { headers: { "Content-Type": "application/json" } },
    );
  },
};
