"""Stage 7: Run_Log append + alerting. Silence means green: the email fires
only on breaker trips, post failures, unresolved syncs, preflight failures."""
from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage

from . import sheets
from .core import RUN_LOG_TAB, RUBRIC_VERSION, SCORING_RUBRIC_VERSION

RUN_LOG_WIDTH = 26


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


def alert(subject: str, body: str) -> None:
    """Best-effort SMTP alert. Unconfigured env = log-only, never a crash."""
    host = os.environ.get("ALERT_SMTP_HOST")
    to = os.environ.get("ALERT_EMAIL_TO")
    if not host or not to:
        print(f"[ALERT unconfigured] {subject}\n{body}")
        return
    msg = EmailMessage()
    msg["Subject"] = f"[HuddleUp pipeline] {subject}"
    msg["From"] = os.environ.get("ALERT_EMAIL_FROM", "pipeline@huddleup")
    msg["To"] = to
    msg.set_content(body)
    with smtplib.SMTP(host, int(os.environ.get("ALERT_SMTP_PORT", "587"))) as s:
        s.starttls()
        user = os.environ.get("ALERT_SMTP_USER")
        if user:
            s.login(user, os.environ["ALERT_SMTP_PASS"])
        s.send_message(msg)
