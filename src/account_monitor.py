"""Account-safety monitor (wayfinder #185): a recurring, READ-ONLY sweep over
every ENABLED account on the Accounts roster, checking each against the live
Unipile account-status endpoint and alerting once when any is restricted.

READS ONLY. NEVER POSTS, NEVER WRITES THE SHEET, NO BREAKER, NO LATCH. This is
deliberately NOT check_account_health.py's job repeated on a cron: that
script is a manual, single-account PREFLIGHT (walks the poster's own read
path against one real queue URL, meant to be run by a human before a
migration). This module is the opposite shape -- unattended, roster-wide,
running forever in the background -- and it borrows check_account_health's
Unipile-fetch pattern (UnipileClient(account_id).get_account(), the 401/404/
non-200 handling) rather than importing it, because that script's control
flow is built around printing a PASS/FAIL/SKIP report for one operator run,
not around returning a summary dict for N accounts where one bad account must
never abort the other N-1.

WHY CONNECTING IS NOT AN ALARM, THE ONE DELIBERATE DIVERGENCE FROM
check_account_health.assess(): that script is a PREFLIGHT -- CONNECTING there
means "not ready to post as of this instant", which is a real fail for a
gate that is about to hand this account a live URL. This module runs
unattended, hours apart, watching an already-live account: CONNECTING is
Unipile's transient re-auth/reconnect state, and an account can legitimately
sit there for a handful of minutes during a normal token refresh. Alerting on
every such blip would open (or comment on) an issue for a condition that
self-resolves before a human could act on it -- exactly the "an alert that
fires on nothing wrong becomes noise" trap CLAUDE.md warns about elsewhere in
this pipeline (see run_log.alert's docstring on breaker recurrences). Anything
that is NOT self-resolving -- STOPPED, ERROR, CREDENTIALS, PERMISSIONS, or an
unrecognized status this pipeline has never seen -- alarms.

The interpretation of one account payload is a PURE function,
evaluate_account(), unit-testable with no network -- see tests_logic.py.
run() does all the I/O, printing and alerting; it never interprets an
account dict itself."""
from __future__ import annotations

from . import posting_account, run_log, unipile

# Unipile's AccountSourceServiceStatus enum is
# OK | STOPPED | ERROR | CREDENTIALS | PERMISSIONS | CONNECTING (see
# check_account_health.py's own comment on the same enum). OK is healthy;
# CONNECTING is "not yet, but not broken" -- see the module docstring above
# for why this monitor treats it as benign where check_account_health's
# preflight does not. Everything else -- STOPPED, ERROR, CREDENTIALS,
# PERMISSIONS, and any status this enum grows later that this pipeline has
# not seen -- is alarm-worthy by exclusion, not by an explicit bad-list, so a
# new/unknown status fails closed (alarms) rather than silently passing
# through.
BENIGN_SOURCE_STATUSES = {"OK", "CONNECTING"}

# Stable across every recurrence -- see the module docstring's alert() note:
# no count, no account id, no timestamp in the subject line, so
# run_log.alert's title-based dedupe collapses every future firing onto the
# SAME open issue instead of opening a new one per wake.
ALERT_SUBJECT = "Account health: a posting account is restricted"


def evaluate_account(account: dict) -> tuple[bool, str]:
    """PURE -- no network, no I/O, NEVER raises on any input. Interprets one
    Unipile /accounts/{id} response body into (alarm, detail).

    Modelled on check_account_health.assess()'s defensive style: a malformed
    or partial payload is exactly the kind of surprise this check exists to
    SURFACE, not to crash on, so a non-dict `account`, a missing/empty/
    non-list `sources`, and non-dict entries within `sources` all report as
    an alarm rather than propagating an exception that would abort the whole
    sweep (see run()'s per-account try/except, which this function's
    never-raises contract makes largely unnecessary but does not replace --
    belt and suspenders on a check that runs unattended).

    Collects ALL offending sources, not just the first -- same as assess()'s
    "sources" check: stopping at sources[0] would hide a second bad source
    behind a first bad one, and the detail string is what a human reads to
    triage, so it needs the whole picture."""
    if not isinstance(account, dict):
        return True, f"payload is not a JSON object: {type(account).__name__} {account!r:.120}"

    sources = account.get("sources")
    if not sources:
        return True, "sources[] is missing or empty -- no source to verify"
    if not isinstance(sources, list):
        return True, f"sources is not a list: {type(sources).__name__}"

    bad: list[str] = []
    for source in sources:
        if not isinstance(source, dict):
            bad.append(f"unreadable entry {source!r:.60}")
            continue
        sid = source.get("id", "?")
        status = source.get("status")
        if status not in BENIGN_SOURCE_STATUSES:
            bad.append(f"source {sid}: status={status!r}")

    if bad:
        return True, "; ".join(bad)
    return False, ""


def run() -> dict:
    """I/O orchestrator. Reads the enabled roster, fetches each account's
    live Unipile status, and fires AT MOST ONE alert naming every alarming
    account -- never one alert per account, for the same reason
    detection.run() batches its per-row errors into one alert: N alarming
    accounts firing N alerts (or N comments on one issue) buries the signal.

    FAIL-SOFT PER ACCOUNT: one account's fetch or evaluation raising must
    never cost the sweep the other accounts. Only a top-level failure --
    the roster read itself (a real Sheets outage, schema drift) -- propagates,
    exactly like detection.run()'s own header check: main.monitor() is where
    that gets alerted and re-raised.

    An empty enabled roster (pipeline paused, no accounts configured yet) is
    a NORMAL state, not a problem -- printed and returned quietly, no alert.
    A quiet run either way (nothing enabled, or everything enabled and
    healthy) means the same thing to an operator: nothing to do."""
    roster = posting_account.load_roster()
    enabled = posting_account.enabled_accounts(roster)

    summary = {
        "checked": 0,
        "alarmed": 0,
        "connecting": [],  # informational only -- never alerted on, see module docstring
        "alarms": [],
        "errors": [],
    }

    if not enabled:
        print("[account monitor] no enabled accounts on the roster -- nothing to check")
        return summary

    for account in enabled:
        summary["checked"] += 1
        try:
            resp = unipile.UnipileClient(account.account_id).get_account()
            # Mirrors check_account_health.main()'s status handling: 401 is
            # ambiguous (bad key, expired credentials, OR a disconnected
            # account -- only the body's `type` separates them, so the body
            # is included here as it is for every other non-200), 404 means
            # no such account id, anything else non-200 is reported as-is.
            if resp.status == 401:
                summary["alarms"].append({
                    "account_id": account.account_id,
                    "display_name": account.display_name,
                    "detail": f"401 -- key rejected, credentials expired, or "
                              f"account disconnected: {resp.text[:300]}",
                })
                continue
            if resp.status == 404:
                summary["alarms"].append({
                    "account_id": account.account_id,
                    "display_name": account.display_name,
                    "detail": f"404 -- no such account id: {resp.text[:300]}",
                })
                continue
            if resp.status != 200:
                summary["alarms"].append({
                    "account_id": account.account_id,
                    "display_name": account.display_name,
                    "detail": f"HTTP {resp.status}: {resp.text[:300]}",
                })
                continue

            alarm, detail = evaluate_account(resp.body)
            if alarm:
                summary["alarms"].append({
                    "account_id": account.account_id,
                    "display_name": account.display_name,
                    "detail": detail,
                })
            elif isinstance(resp.body, dict) and any(
                isinstance(s, dict) and s.get("status") == "CONNECTING"
                for s in (resp.body.get("sources") or [])
                if isinstance(resp.body.get("sources"), list)
            ):
                # Benign, but worth a line in the printed summary -- see the
                # module docstring for why CONNECTING alone never alerts.
                summary["connecting"].append(account.account_id)
        except Exception as exc:  # noqa: BLE001 - fail-soft per account, must never abort the sweep
            summary["errors"].append({
                "account_id": account.account_id,
                "display_name": account.display_name,
                "detail": f"{type(exc).__name__}: {exc}",
            })
            summary["alarms"].append({
                "account_id": account.account_id,
                "display_name": account.display_name,
                "detail": f"fetch failed: {type(exc).__name__}: {exc}",
            })

    summary["alarmed"] = len(summary["alarms"])
    print(summary)

    if summary["alarms"]:
        lines = [
            f"- {a['display_name']} ({a['account_id']}): {a['detail']}"
            for a in summary["alarms"]
        ]
        run_log.alert(ALERT_SUBJECT, "\n".join(lines))

    return summary
