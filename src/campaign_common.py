"""Shared core of the "Accred Higher Ed Institution" LinkedIn campaign.

A STANDALONE three-touch campaign on Derek's account only, separate from the
main pipeline (Derek 2026-10-01). Three daily jobs share this module:

  campaign_connect.py   Touch 1 -- connection request with a note
  campaign_detect.py    acceptance watch + DM reply detection
  campaign_followup.py  Touch 2 (3 days after connected) and Touch 3 (7 days
                        after Touch 2), each only while the contact has not
                        replied

State lives on its own tab, Campaign_Accreditation, one row per contact. The
campaign never writes the Engagement Log; it READS it once, for Derek's pipeline
invite count (the combined daily cap) and for people the pipeline already
invited (never double-invite a person).

LIVE SENDS ARE DOUBLE-GATED, both fail-closed: the Config key
`campaign_accred_live` must be TRUE, AND the job must be invoked in live mode.
With the key absent every job logs what it would send and writes nothing.

The message text below is Derek's own copy, used verbatim. It is NOT governed
by docs/connection_note_templates.md or the V2 reply rules -- those cover the
main pipeline's lanes; this campaign is Derek's separately approved sequence.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from .core import ET, Schema

TAB = "Campaign_Accreditation"

# The 13 columns Derek specified, then two the campaign needs to address a
# person and their conversation without re-resolving them every run. Appended
# at the END so the specified columns keep their positions.
COLUMNS = [
    "contact_id", "first_name", "last_name", "linkedin_url", "job_title", "company",
    "touch_status", "invited_at", "connected_at", "touch2_sent_at", "touch3_sent_at",
    "last_reply_at", "notes",
    "provider_id", "chat_id",
]
SCHEMA = Schema(TAB, tuple(COLUMNS))

DEREK_ACCOUNT_ID = "eKQKCexvSMGP3V5ss9GbQQ"

# touch_status values. A contact moves forward only; REPLIED and every
# "Skipped:" / expired status are terminal.
NOT_STARTED = "Not Started"
INVITED = "Invited"
CONNECTED = "Connected"
TOUCH2_SENT = "Touch 2 Sent"
TOUCH3_SENT = "Touch 3 Sent"
REPLIED = "Replied"
INVITE_EXPIRED = "Invite expired"
SKIP_ALREADY_CONNECTED = "Skipped: already connected"
SKIP_INVITE_PENDING = "Skipped: invite already pending"
SKIP_PIPELINE_INVITED = "Skipped: invited by pipeline"
SKIP_ALREADY_INVITED = "Skipped: already invited"
SKIP_DENYLIST = "Skipped: denylist"
SKIP_NOTE_TOO_LONG = "Skipped: note over cap"

CAMPAIGN_DAILY_CAP = 10       # campaign invites per ET day
COMBINED_DAILY_CAP = 18       # campaign + Derek's pipeline invites per ET day
NOTE_CAP = 300                # LinkedIn Premium note limit (T1-verified); must be < this
ACCEPT_HORIZON_DAYS = 28      # same window as detection.ACCEPT_HORIZON_DAYS
TOUCH2_AFTER = timedelta(days=3)
TOUCH3_AFTER = timedelta(days=7)

TOUCH1 = ("Hi {first_name}, I noticed your accreditation work. Having led accreditation processes "
          "myself, I'm exploring a model to make institution-wide accreditation more visible and "
          "collaborative across teams—with fewer meetings and less coordination. Would like to connect.")
TOUCH2 = ("Hi {first_name}, thanks for connecting. I'm curious — in your accreditation work, what's "
          "the hardest part to keep visible across the teams involved? I'm exploring whether a more "
          "collaborative, less meeting-heavy approach could help with that.\n\n- Derek")
TOUCH3 = ("Hi {first_name}, last note from me. Accreditation and strategic planning are two of the most "
          "powerful culture-building processes an organization has — but they often get reduced to "
          "checklists and email updates. A few schools are already using a new approach to keep the work "
          "more visible and collaborative across teams, averaging 25% fewer meetings and more shared "
          "momentum.\n\nThe premise is pretty simple: better collaboration, fewer meetings, visible "
          "progress. If you'd be curious to see a one-pager on how it works, I'd love your reaction: "
          "huddleuplearning.com/docs-pro/18projects\n\nBest, Derek")


# ---------------------------------------------------------------------------
# Pure helpers.
# ---------------------------------------------------------------------------
def s(row: dict, key: str) -> str:
    return str(row.get(key, "") or "").strip()


def status_of(row: dict) -> str:
    """The row's touch_status, compared case-insensitively against the
    constants above by callers via `is_status`."""
    return s(row, "touch_status")


def is_status(row: dict, status: str) -> bool:
    return status_of(row).lower() == status.lower()


def render(template: str, row: dict) -> str | None:
    """PURE. The message for this contact, or None when first_name is blank
    (defaults closed: no greeting is better than a wrong or empty one)."""
    first = s(row, "first_name")
    if not first:
        return None
    return template.format(first_name=first)


def parse_ts(value: str) -> datetime | None:
    """PURE. A tz-aware datetime from an ISO 8601 stamp ('Z' allowed), a naive
    stamp taken as ET, a bare date taken as ET midnight; None if unparseable."""
    v = (value or "").strip()
    if not v:
        return None
    try:
        dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=ET)


def et_date(value: str) -> date | None:
    dt = parse_ts(value)
    return dt.astimezone(ET).date() if dt else None


def stamp(now: datetime) -> str:
    return now.astimezone(ET).isoformat(timespec="seconds")


def public_identifier(linkedin_url: str) -> str:
    """PURE. The /in/<slug> from a profile URL (or a bare slug), '' if none."""
    v = (linkedin_url or "").strip().rstrip("/")
    if not v:
        return ""
    if "/in/" in v:
        v = v.split("/in/", 1)[1]
    return v.split("/")[0].split("?")[0].strip()


class MessageShapeError(RuntimeError):
    """A message lacked the field that says who sent it. Raised rather than
    guessed: treating an unreadable message as 'not a reply' could send a
    follow-up to someone who already answered."""


def latest_inbound(messages: list[dict], since: datetime | None) -> datetime | None:
    """PURE. The newest message timestamp the CONTACT sent (is_sender falsy)
    strictly after `since`, or None. Raises MessageShapeError when a message
    has no `is_sender` field or an inbound message's timestamp is unreadable.
    Our own messages' timestamps are never read."""
    best = None
    for m in messages:
        if "is_sender" not in m:
            raise MessageShapeError(f"message without is_sender: keys={sorted(m)}")
        if m.get("is_sender") not in (0, False, "0", "false", "False"):
            continue
        ts = parse_ts(str(m.get("timestamp", "")))
        if ts is None:
            raise MessageShapeError(f"inbound message with unreadable timestamp {m.get('timestamp')!r}")
        if since is not None and ts <= since:
            continue
        if best is None or ts > best:
            best = ts
    return best


def chat_index(chats: list[dict]) -> dict[str, str]:
    """PURE. attendee_provider_id -> chat id, for 1:1 chats. The first (newest)
    chat wins for a person."""
    out: dict[str, str] = {}
    for c in chats:
        pid = str(c.get("attendee_provider_id", "") or "").strip()
        cid = str(c.get("id", "") or "").strip()
        if pid and cid and pid not in out:
            out[pid] = cid
    return out


# ---------------------------------------------------------------------------
# Sheet I/O.
# ---------------------------------------------------------------------------
class Tab:
    """The campaign tab read once: rows as dicts (each carrying `_sheet_row`).
    Every range comes from SCHEMA, never a hand-typed A1 literal, and the
    header is re-verified before every write (the #205 discipline)."""

    def __init__(self, header: list[str], rows: list[dict]):
        self.header = header
        self.rows = rows

    def cell(self, name: str, sheet_row: int) -> str:
        return SCHEMA.cell(name, sheet_row)


def load_tab() -> Tab:
    """Read the tab. A header that does not start with COLUMNS, in order,
    raises before anything is read or sent."""
    from . import sheets
    from .core import rows_to_dicts
    sheets.verify_header(TAB, SCHEMA.columns)
    rows = rows_to_dicts(sheets.get_values(SCHEMA.all()), list(SCHEMA.columns))
    for i, r in enumerate(rows):
        r["_sheet_row"] = i + 2
    return Tab(list(SCHEMA.columns), rows)


def write_cells(tab: Tab, sheet_row: int, values: dict[str, str]) -> None:
    """Write `values` (column name -> text) on one row, after re-verifying
    the live header against SCHEMA."""
    from . import sheets
    sheets.verify_header(TAB, SCHEMA.columns)
    sheets.batch_update_values([{"range": tab.cell(k, sheet_row), "values": [[v]]} for k, v in values.items()])


def ensure_campaign_tab() -> list[str]:
    """Create the tab with COLUMNS if absent; an existing tab only gains
    missing columns at the end, nothing moved or removed. Returns the live
    header, read back after any write."""
    from . import sheets
    return sheets.ensure_columns(TAB, COLUMNS)


def client():
    from .unipile import UnipileClient
    return UnipileClient(DEREK_ACCOUNT_ID)
