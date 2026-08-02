"""Shared constants and pure helpers. No I/O in this module."""
from __future__ import annotations

import re
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

SPREADSHEET_ID = "1B7V9o1SWgZBNl8TsVLvcRPP4qlGW1WJ7auxOtsgT5Rg"

SCORED_POSTS_TAB = "Scored Posts"
QUEUE_TAB = "Comment_Review_Queue"
ENGAGEMENT_LOG_TAB = "Engagement Log"
CONFIG_TAB = "Config"
RUN_LOG_TAB = "Run_Log"

# Scored Posts: 24 columns, A-X, exact order (verified live 2026-07-18).
SCORED_POSTS_COLUMNS = [
    "Scrape_Date", "Post_Date", "Post_URL", "Author_Name", "Author_Headline",
    "Author_LI_URL", "Author_Location", "Post_Text", "Total_Score", "ACTION",
    "Engage_Before", "ICP_Unverified", "F1_Score", "F2_Score", "F3_Score",
    "F4_Score", "F5_Score", "F4_Reason", "Comment_Suggestion",
    "Auto_Skip_Triggered", "Auto_Skip_Reason", "Actioned", "Comment_Status",
    "Suppression_Reason",
]

# Comment_Review_Queue: 27 columns, A-AA, header at ROW 1 (normalized
# 2026-07-18; Date_Added appended 2026-07-22 per Derek — the date the queue row
# was CREATED, which is NOT always the Scrape_Date: backlog/reset rows generate
# days later. Closer_Move appended at P59, Human_Review_Notes at P71).
# Every reader's range must be A2:AA — generation.py (x2), verifier.py,
# poster.py and queue_sync.py all read it, and a range narrower than the schema
# silently truncates the last columns to "" via rows_to_dicts' padding.
QUEUE_COLUMNS = [
    "Queue_ID", "Post_URL", "Author_Name", "Author_Headline",
    "Generated_Comment", "F1", "F2", "F3", "F4", "F5", "Total", "ACTION",
    "Rubric_Version", "Auto_Check_Status", "Auto_Check_Detail",
    "Escalation_Reason", "Reviewer_Decision", "Reviewer_Notes", "Reviewed_By",
    "Reviewed_At", "Posted_Status", "Posted_At", "Sync_Status",
    "Posted_Comment_ID", "Date_Added", "Closer_Move", "Human_Review_Notes",
]
# Closer_Move APPENDED as column Z at v1.7 [P59]: the closer family 1-8 the
# generator declared (0 = deliberate no-closer). Appended, never inserted --
# poster.py writes Posted_Status/Posted_At at U:V and Posted_Comment_ID at X by
# hardcoded letter, so shifting any earlier column silently corrupts those
# writes. Any future queue column goes on the end for the same reason.
#
# Human_Review_Notes APPENDED as column AA at P71, obeying that same rule. It
# exists because P71 made the verifier advisory: Reviewer_Notes (R) now carries
# the MACHINE's wording-reuse flag, and the human's retrospective review -- the
# whole point of P71, reading posted comments to work out which generator rule
# to change -- needed a column no automated stage writes. NOTHING in src/ ever
# writes AA; verifier._plan_decisions is scoped to Q:T deliberately, so a
# machine pass cannot clobber a human note.

# Engagement Log: 14 columns (verified live 2026-07-18). Lead_ID format L-#### .
ENGAGEMENT_LOG_COLUMNS = [
    "Lead_ID", "Author_Name", "Author_LI_URL", "Post_URL",
    "Initial_Engagement_Date", "Comment_Draft", "Comment_Final",
    "Derek_Feedback", "Connection_Sent_Date", "Connected_Date", "Reply_Date",
    "Current_Status", "SOC_Handoff_Date", "Notes",
]

# Comment_Status state machine (Scored Posts). Each value set by exactly one step.
CS_NOT_QUEUED = "Not_Queued"          # scoring default (blank equivalent)
CS_SUPPRESSED_AUTHOR = "Suppressed_Author_Cap"   # scoring, weekly cap
CS_SUPPRESSED_COMPETITOR = "Suppressed_Competitor"  # RETIRED 2026-07-22 (Derek's
                                      # decision, field_map v1.4): no longer
                                      # written by any code path. Historical
                                      # Scored Posts rows retain the value, so
                                      # the constant stays for the state-machine
                                      # record; read_eligible never admits it.
CS_QUEUED = "Queued"                  # comment generation
CS_APPROVED = "Approved"              # queue sync, on Approve
CS_REJECTED = "Rejected"              # queue sync, on Reject. TERMINAL by design.
CS_EXPIRED = "Expired"                # generation, past Engage_Before. TERMINAL:
                                      # the row leaves the eligible pool for good
                                      # (read_eligible only admits blank/Not_Queued).
                                      # Manual revive = clear Comment_Status, but
                                      # that is only meaningful if Engage_Before
                                      # is also corrected -- expired is expired.

# Posted_Status on the queue. Blank = never attempted.
PS_POSTING = "posting"                # sentinel written BEFORE the Unipile call
PS_POSTED = "Posted"
PS_FAILED_PREFIX = "Failed: "
PS_SKIPPED_EXPIRED = "Skipped: expired before posting"  # Phase B guard
                                      # [2026-07-22]: an APPROVED queue row
                                      # whose post passed Engage_Before before
                                      # it ever posted. Terminal for candidacy
                                      # (non-blank U), deliberately NOT a
                                      # "Failed:" value so it never counts
                                      # toward B2's consecutive-failure streak.

RUBRIC_VERSION = "v1.19"
SCORING_RUBRIC_VERSION = "v7_patched51"

def normalize_url(url: str) -> str:
    """THE matching rule, used everywhere two rows must agree on a post.
    Strip everything after '?', lowercase, strip trailing slash.
    Reuse this. Never re-derive it."""
    if not url:
        return ""
    return url.split("?", 1)[0].strip().lower().rstrip("/")


ACTIVITY_ID_RE = re.compile(r"(?:activity|ugcPost)[-:%3A]*?(\d{15,25})", re.IGNORECASE)


def extract_activity_id(post_url: str) -> str | None:
    """Numeric LinkedIn activity id from a post URL, used only to RESOLVE the
    post via Unipile. Never used to build a social_id: that is always read
    fresh off the resolve response (formats urn:li:ugcPost:... and
    urn:li:activity:... both observed live)."""
    m = ACTIVITY_ID_RE.search(post_url or "")
    return m.group(1) if m else None


def iso_week_key(d: date) -> str:
    """Calendar-week key, Monday-Sunday, for the AUTHOR WEEKLY CAP."""
    monday = d - timedelta(days=d.weekday())
    return monday.isoformat()


def parse_date(value: str) -> date | None:
    if not value:
        return None
    value = value.strip()
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%m/%d/%Y"):
        try:
            return datetime.strptime(value[: len(datetime.now().strftime(fmt))], fmt).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def now_et() -> datetime:
    return datetime.now(tz=ET)


def rows_to_dicts(values: list[list], columns: list[str]) -> list[dict]:
    out = []
    for row in values:
        padded = list(row) + [""] * (len(columns) - len(row))
        out.append(dict(zip(columns, padded)))
    return out
