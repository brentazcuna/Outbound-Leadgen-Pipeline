"""Do-Not-Comment denylist -- authors excluded from ALL automatic engagement.

A single sheet tab ("Do_Not_Comment") lists people we must never auto-engage,
OUTBOUND or INBOUND. Enforced in three places, all consulting row_denied():

  - scoring.run (OUTBOUND): a denied author's Scored Posts rows are suppressed
    with Comment_Status = Suppressed_Do_Not_Comment, so they never reach
    generation (read_eligible admits only blank/Not_Queued).
  - auto_reply.select and auto_connect.select (INBOUND): a denied author's rows
    are dropped from the send candidates, so no auto-reply, no connection
    invite, and (because the DM lane only fires after an accepted invite) no
    downstream DM is ever sent.

MATCHING keys on EITHER of two identities, so a single handle entry is enough
for both directions:
  - handle: the /in/<handle> vanity id, lowercased -- what a human copies from a
    profile URL; present on Scored Posts and Engagement Log rows as
    Author_LI_URL. Normalized to match scoring._author_key's handle parse.
  - provider_id: the Unipile Author_Provider_ID (present on Engagement Log
    rows), the fallback identity for a row whose Author_LI_URL is blank.

PROXY / KNOWN LIMITATION, stated so it is not a surprise: OUTBOUND matching is
effectively HANDLE-ONLY. Scored Posts rows carry no Author_Provider_ID column
(core.SCORED_POSTS_COLUMNS), so row_denied's provider branch always misses on an
outbound row -- a person denylisted by provider_id ALONE would still get outbound
comments. INBOUND rows (Engagement Log) carry both, so both keys work there.
Practical rule for whoever maintains the tab: always include the HANDLE for an
author you want excluded outbound; provider_id is the inbound-only fallback.

FAIL-OPEN, LOUDLY. If the tab is missing or unreadable, load() returns an EMPTY
denylist and prints a WARN -- the pipeline must never halt because this list
could not be read. Empty means "deny nobody" (we might engage someone we meant
to exclude), never "deny everybody" (which would suppress the entire pipeline).
This is the same fail-open-to-safe-default direction every other optional gate
in this codebase takes; the WARN is the signal to go fix the tab.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .core import CS_NOT_QUEUED, CS_SUPPRESSED_DENYLIST

TAB = "Do_Not_Comment"
# Column order the tab is created with (see sheets.ensure_tab callers / the
# activation step). from_values reads by POSITION against this order: col 0 =
# Handle, col 1 = Provider_ID. The remaining columns are human-facing only.
HEADER = ["Handle", "Provider_ID", "Name", "Reason", "Date_Added"]

_HANDLE_RE = re.compile(r"/in/([^/?#]+)")


def normalize_handle(value: str) -> str:
    """The bare, lowercased /in/<handle> from a full LinkedIn profile URL OR a
    bare handle. '' if nothing is parseable. The /in/<handle> parse mirrors
    scoring._author_key (its AUTHOR_LI_HANDLE_RE), so a row with a parseable
    handle keys on the same identity the weekly cap does -- a parity a test in
    tests_logic.py pins. (scoring._author_key's no-handle fallback is `name:...`;
    this returns the bare last path segment instead, but that difference never
    matters here -- the result is only ever tested for membership in a handle
    set built the same way.)"""
    v = (value or "").strip().lower().rstrip("/")
    if not v:
        return ""
    m = _HANDLE_RE.search(v)
    if m:
        return m.group(1)
    # A bare handle (no /in/ segment) -- take the last path segment defensively,
    # so a pasted "malia-hollowell" and a pasted full profile URL both fold to
    # the same key.
    return v.rsplit("/", 1)[-1]


@dataclass(frozen=True)
class Denylist:
    handles: frozenset = field(default_factory=frozenset)
    providers: frozenset = field(default_factory=frozenset)

    def __bool__(self) -> bool:
        """Truthy iff the list actually excludes anyone. An EMPTY denylist is
        falsy, so callers can cheaply skip the whole pass (`if denylist:`)."""
        return bool(self.handles or self.providers)

    def row_denied(self, row: dict) -> bool:
        """True iff `row`'s author is on the denylist, by handle (parsed from
        Author_LI_URL) OR by Author_Provider_ID. A blank identity NEVER matches:
        from_values drops blank handles/providers, so an empty set membership
        test on a blank row identity is always False (a blank must not collide
        with a blank)."""
        handle = normalize_handle(str(row.get("Author_LI_URL", "")))
        if handle and handle in self.handles:
            return True
        pid = str(row.get("Author_Provider_ID", "")).strip()
        if pid and pid in self.providers:
            return True
        return False


EMPTY = Denylist()

_SUPPRESSION_REASON = "Author on Do_Not_Comment denylist."


def apply(rows: list[dict], denylist: "Denylist") -> int:
    """PURE. OUTBOUND suppression pass over scored `rows` (mutates in place):
    mark every row whose author is denied with Comment_Status =
    Suppressed_Do_Not_Comment and a Suppression_Reason. Unconditional -- a
    denied author is suppressed regardless of score or any earlier weekly-cap
    outcome.

    Returns the count of rows that were still comment-eligible (blank or
    Not_Queued) at the moment they were suppressed -- i.e. the ones this pass
    actually kept out of generation, NOT rows the weekly cap had already
    removed. A falsy (EMPTY) denylist is a no-op returning 0, so the caller can
    call unconditionally.

    Mirrors scoring.apply_weekly_cap: comment-eligibility suppression, not
    rescoring; scores are untouched. read_eligible admits only blank/Not_Queued,
    so a row marked here never reaches generation."""
    if not denylist:
        return 0
    suppressed = 0
    for r in rows:
        if denylist.row_denied(r):
            if r.get("Comment_Status", "") in ("", CS_NOT_QUEUED):
                suppressed += 1
            r["Comment_Status"] = CS_SUPPRESSED_DENYLIST
            r["Suppression_Reason"] = _SUPPRESSION_REASON
    return suppressed


def from_values(values: list[list]) -> Denylist:
    """PURE. Build a Denylist from raw sheet rows INCLUDING the header row
    (values[0] is skipped). Column order follows HEADER: col 0 = Handle, col 1 =
    Provider_ID. Blanks are dropped so they can never match a blank row
    identity; a row with neither a handle nor a provider contributes nothing.
    Handles are normalized; provider ids are stripped verbatim."""
    handles: set[str] = set()
    providers: set[str] = set()
    for r in (values[1:] if values else []):
        handle = normalize_handle(r[0]) if len(r) > 0 else ""
        pid = str(r[1]).strip() if len(r) > 1 else ""
        if handle:
            handles.add(handle)
        if pid:
            providers.add(pid)
    return Denylist(frozenset(handles), frozenset(providers))


def load() -> Denylist:
    """Read the Do_Not_Comment tab into a Denylist. FAIL-OPEN: any error (tab
    absent, read failure) returns EMPTY and prints a WARN. Never raises -- a
    denylist read must never halt scoring or a sender. sheets is imported
    lazily so the pure helpers above (and their tests) need no I/O."""
    try:
        from . import sheets
        values = sheets.get_values(f"{TAB}!A:E")
        return from_values(values)
    except Exception as exc:  # noqa: BLE001 -- denylist read must never halt the pipeline
        print(f"WARN: Do_Not_Comment denylist unreadable ({type(exc).__name__}: "
              f"{str(exc)[:120]}); proceeding with an EMPTY denylist (deny nobody).")
        return EMPTY
