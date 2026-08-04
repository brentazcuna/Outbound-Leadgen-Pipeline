"""Stage 7: Run_Log append + alerting. Silence means green: an alert fires
only on breaker trips, post failures, unresolved syncs, preflight failures.

Alerting opens a GitHub Issue rather than sending SMTP [2026-08-04]. The SMTP
path was never configured in the ~3 weeks this pipeline ran live, so every
alert it ever raised went to an Actions log nobody reads while the run exited
0 with a green check. Issues need no credential (`GITHUB_TOKEN` is already in
every workflow), GitHub emails watchers on creation, and a missed alert stays
visible as an open issue instead of scrolling away. It also removes a real
hazard: SMTP auth failures raised from inside `except:` blocks, so a
misconfigured mail server would have replaced the failure being reported with
an SMTPAuthenticationError."""
from __future__ import annotations

import os

import requests

from . import sheets
from .core import RUN_LOG_TAB, RUBRIC_VERSION, SCORING_RUBRIC_VERSION

RUN_LOG_WIDTH = 26

ALERT_TITLE_PREFIX = "[HuddleUp pipeline]"
ALERT_TIMEOUT = 30


def append(run_date: str, cycle_status: str, lanes: str, counts: dict,
           breakers: str, verifier_version: str, offenders: str, notes: str) -> None:
    actions = counts.get("actions", {})
    row = [
        run_date, cycle_status, lanes,
        counts.get("scraped", ""), counts.get("xquery_dupes", ""),
        counts.get("xrun_dupes", ""), counts.get("null_content", ""),
        counts.get("scored", ""),
        actions.get("Engage", ""), actions.get("Usually Engage", ""),
        actions.get("Monitor", ""), actions.get("Skip", ""),
        counts.get("author_suppressed", ""), counts.get("competitor_suppressed", ""),
        counts.get("generated", ""),
        counts.get("verifier_approved", ""), counts.get("verifier_rejected", ""),
        f"{counts.get('kill_rate', 0):.0%}" if counts.get("kill_rate") is not None else "",
        counts.get("synced", ""), counts.get("posted", ""),
        counts.get("post_failures", ""),
        breakers, f"{SCORING_RUBRIC_VERSION} / {RUBRIC_VERSION}",
        verifier_version, offenders, notes,
    ]
    sheets.append_rows(RUN_LOG_TAB, [row], expected_width=RUN_LOG_WIDTH)


def _gh_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _run_url() -> str:
    """Link back to the Actions run, or "" when not running under Actions."""
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if not repo or not run_id:
        return ""
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    return f"{server}/{repo}/actions/runs/{run_id}"


def _open_alert_issue(token: str, repo: str, title: str) -> int | None:
    """Number of an OPEN issue with this exact title, or None.

    Dedupes deliberately: a latched breaker alerts on every wake, and 25 wakes
    a day would otherwise open 25 identical issues and bury the one that
    matters. A recurrence becomes a comment on the existing issue instead.

    `/issues` returns PULL REQUESTS as well as issues -- anything carrying a
    "pull_request" key is a PR. Without that filter a PR whose title happened
    to match would swallow every subsequent alert as a comment on itself, and
    the alert would look delivered while being invisible.
    """
    resp = requests.get(
        f"https://api.github.com/repos/{repo}/issues",
        headers=_gh_headers(token),
        params={"state": "open", "per_page": 100},
        timeout=ALERT_TIMEOUT,
    )
    resp.raise_for_status()
    for item in resp.json():
        if "pull_request" in item:
            continue
        if item.get("title") == title:
            return item.get("number")
    return None


def alert(subject: str, body: str) -> None:
    """Best-effort GitHub Issue. Unconfigured env = log-only, NEVER a crash.

    This function must not raise, and the blanket except below is the point,
    not an oversight. Callers alert from inside `except:` blocks
    (`main.daily`'s failure handler, the poster's abort path) -- an exception
    escaping here would replace the failure being reported with an alerting
    failure, losing the original. Every branch prints, so the Actions log
    remains a complete record even when the API call fails.
    """
    title = f"{ALERT_TITLE_PREFIX} {subject}"
    printed = f"{title}\n{body}"
    token = os.environ.get("GITHUB_TOKEN")
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not token or not repo:
        print(f"[ALERT unconfigured] {printed}")
        return
    url = _run_url()
    full = f"{body}\n\nRun: {url}" if url else body
    try:
        existing = _open_alert_issue(token, repo, title)
        if existing is not None:
            requests.post(
                f"https://api.github.com/repos/{repo}/issues/{existing}/comments",
                headers=_gh_headers(token), json={"body": full},
                timeout=ALERT_TIMEOUT,
            ).raise_for_status()
            print(f"[ALERT recurred -> issue #{existing}] {printed}")
            return
        resp = requests.post(
            f"https://api.github.com/repos/{repo}/issues",
            headers=_gh_headers(token),
            json={"title": title, "body": full}, timeout=ALERT_TIMEOUT,
        )
        resp.raise_for_status()
        print(f"[ALERT -> issue #{resp.json().get('number')}] {printed}")
    except Exception as exc:  # noqa: BLE001 - must never mask the reported failure
        print(f"[ALERT FAILED: {type(exc).__name__}: {exc}] {printed}")
