"""Shared constants and pure helpers. No I/O in this module.

A1 ADDRESSING lives here. Every range addressed BY COLUMN NAME -- on Scored
Posts, the Comment_Review_Queue and the Engagement Log -- is built by `Schema`
from that tab's column list: SCORED, QUEUE and ENGAGEMENT below. Callers name a
COLUMN, never a letter: `SCORED.cell("Comment_Status", row)`, not
`f"'{SCORED_POSTS_TAB}'!W{row}"`. Column position stops being a fact each call
site re-derives by counting, which is what it was until 2026-08-03 and how a
column inserted mid-schema would have silently corrupted writes at ~34 sites.

Ranges that are NOT keyed to a named column stay hand-built and are frozen, with
a reason each, in KNOWN_A1_LITERALS (tests_logic.py): the Config key/value tab,
header-row reads and `!A1` header writes, sheets.py's generic helpers where the
tab is a parameter, tabs the pipeline owns outright (Pipeline Health, the probe
results and smoke tabs), and Run_Log, which has no column list in this repo yet.
That test asserts the set by EQUALITY, so this list cannot quietly grow.

Two things keep that honest, and neither is care:
  - tests_logic.py pins each list's FULL order literally, so a reorder or an
    insertion fails a named test rather than moving every derived range with it;
  - sheets.verify_header compares these lists against the live sheet's header
    before any stage writes by position -- the constant here is only true
    because that check says so at runtime.
Config and Run_Log deliberately have no Schema; see the note by the instances.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

# The em dash / en dash glyphs, banned as an AI "reads as hand-typed" tell on
# both model-output surfaces that carry the rule: the comment pipeline's rule 5
# (`mechanical_checks.rule5_flags`, #217) and the inbound reply/DM surface
# (`inbound_generation._has_banned_dash`, #166). Defined ONCE here so the two
# report-only checks cannot drift apart. Deliberately NARROWER than
# `mechanical_checks.count_dash_separators`' P59 glyph range: this is em/en
# only -- the plain hyphen (Derek's clause separator) is untouched and never
# gated.
BANNED_DASH_RE = re.compile("[–—]")


def col_letter(n: int) -> str:
    """PURE: 1-indexed column number -> A1 letters. 26 -> Z, 27 -> AA.

    Replaces `chr(ord("A") + n - 1)`, which this file shipped with and which is
    correct only to 26. QUEUE_COLUMNS is 27 wide -- Human_Review_Notes landed at
    AA with P71 -- so that arithmetic produced chr(91) = "[" and every queue
    dump died with `Unable to parse range: 'Comment_Review_Queue'!A215:[234`.
    Scored Posts is 24 wide, so the bug was invisible on the only tab anyone
    had dumped, and shipped.

    Base-26 with no zero digit: 1..26 maps to A..Z with no symbol for "zero",
    which is why this is divmod(n - 1, 26) rather than divmod(n, 26)."""
    if n < 1:
        raise ValueError(f"column number must be 1 or more, got {n}")
    out = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(ord("A") + rem) + out
    return out


class SchemaDriftError(RuntimeError):
    """Raised by sheets.verify_engagement_schema_fresh (issue #205,
    2026-08-15) when the Engagement Log's LIVE header no longer matches the
    Schema snapshot a stage's run() built at the top of its own wake --
    meaning a write already planned from that Schema's resolved column
    letters would land in the wrong physical column if it proceeded.

    A DEDICATED subclass, not a plain RuntimeError, so a per-row fail-soft
    handler (detection.run's `except Exception` around one Unipile call) can
    special-case it and re-raise rather than swallow it as an ordinary row
    failure -- a schema that has drifted once is not safe to keep resolving
    MORE writes from in the same wake, so this must abort the whole run, not
    just skip one row."""


@dataclass(frozen=True)
class Schema:
    """Builds A1 ranges for one sheet tab from its column-name list, so a
    range is always derived from the same order-of-truth as the tab's headers
    instead of a letter typed by hand at each call site.

    Every range-returning method returns a COMPLETE, QUOTED A1 string of the
    form 'TabName'!RANGE. The single quotes around the tab name are ALWAYS
    present, even when the tab name has no space -- this matches every
    existing f"'{TAB}'!..." call site, and byte-identical output against those
    call sites is the whole point. A tab name containing an apostrophe (none
    does today) is escaped `'` -> `''` so the quoted form stays valid A1 --
    this is latent, but the promise above is absolute, not "usually valid".

    `col`/`cols`/`all` end with a bare column letter and no row number
    (e.g. C2:C, A2:AA) -- that means "to the bottom of the sheet". `cell`,
    `span` and `rect` take explicit row bounds. `col_range` and `rect` are
    bounded on both ends. `letter` is the one method returning a bare column
    identifier rather than a range: `letter(name)` -> "W", for the rare caller
    that needs the letter itself and not a range built from it.

    `columns` is a tuple, not the module-level list: a Schema cannot be used
    to mutate the list it was built from (frozen dataclasses do not stop you
    reaching into a mutable field), and a tuple is hashable so the dataclass's
    own `frozen=True` equality/hash contract is honest instead of raising on
    first use.

    No column name is ever resolved by guessing or by clamping an
    out-of-range row: an unknown column, a backwards span/cols, a
    non-int/bool row or lo/hi, a row/lo below 2 (row 1 is the header), or
    hi < lo in col_range/rect all raise ValueError naming the tab and the
    offending column."""
    tab: str
    columns: tuple[str, ...]

    def _index(self, name: str) -> int:
        try:
            return self.columns.index(name) + 1
        except ValueError:
            raise ValueError(f"{self.tab!r} has no column {name!r}") from None

    def _check_int(self, value: int, label: str) -> None:
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(
                f"{self.tab!r}: {label} must be an int, got {type(value).__name__} {value!r}")

    def _check_row(self, row: int, label: str = "row") -> None:
        self._check_int(row, label)
        if row < 2:
            raise ValueError(
                f"{self.tab!r}: {label} must be 2 or more (row 1 is the header), got {row}")

    def _qtab(self) -> str:
        """Tab name, quote-escaped for A1 -- the one place that escaping
        happens, so every range-returning method below goes through it."""
        return self.tab.replace("'", "''")

    def cell(self, name: str, row: int) -> str:
        self._check_row(row)
        letter = col_letter(self._index(name))
        return f"'{self._qtab()}'!{letter}{row}"

    def span(self, a: str, b: str, row: int) -> str:
        self._check_row(row)
        ia, ib = self._index(a), self._index(b)
        if ib < ia:
            raise ValueError(
                f"{self.tab!r}: span {a!r}..{b!r} is backwards -- {b!r} comes before {a!r}")
        return f"'{self._qtab()}'!{col_letter(ia)}{row}:{col_letter(ib)}{row}"

    def col(self, name: str) -> str:
        letter = col_letter(self._index(name))
        return f"'{self._qtab()}'!{letter}2:{letter}"

    def cols(self, a: str, b: str) -> str:
        ia, ib = self._index(a), self._index(b)
        if ib < ia:
            raise ValueError(
                f"{self.tab!r}: cols {a!r}..{b!r} is backwards -- {b!r} comes before {a!r}")
        return f"'{self._qtab()}'!{col_letter(ia)}2:{col_letter(ib)}"

    def col_range(self, name: str, lo: int, hi: int) -> str:
        self._check_row(lo, label="lo")
        self._check_int(hi, "hi")
        if hi < lo:
            raise ValueError(f"{self.tab!r}: col_range hi ({hi}) is before lo ({lo})")
        letter = col_letter(self._index(name))
        return f"'{self._qtab()}'!{letter}{lo}:{letter}{hi}"

    def all(self) -> str:
        return f"'{self._qtab()}'!A2:{col_letter(len(self.columns))}"

    def letter(self, name: str) -> str:
        """Bare column letter, e.g. "W" -- not a range. For a caller that needs
        the letter itself rather than a range built from it. NOTE: nothing in
        production calls this today; the hand-counted constant it was added for
        was deleted once its range could come from cell(). Kept as the one
        primitive returning a column identifier; delete it if that stays true."""
        return col_letter(self._index(name))

    def rect(self, lo: int, hi: int) -> str:
        """All columns, rows lo..hi inclusive: 'Tab'!A{lo}:{last}{hi}. Like
        col_range but spanning every column instead of one."""
        self._check_row(lo, label="lo")
        self._check_int(hi, "hi")
        if hi < lo:
            raise ValueError(f"{self.tab!r}: rect hi ({hi}) is before lo ({lo})")
        return f"'{self._qtab()}'!A{lo}:{col_letter(len(self.columns))}{hi}"


# Cut over 2026-11-26 to a fresh full copy (sheet_clone.py, verify 0 diffs).
# The previous file 1B7V9o1SWgZBNl8TsVLvcRPP4qlGW1WJ7auxOtsgT5Rg is kept as
# a read-only archive; rollback = revert this line.
SPREADSHEET_ID = "1mnnuv6OJTZ8aEuKQ7FzZQgjJFiwDUBR5T1D__gL_1SM"

SCORED_POSTS_TAB = "Scored Posts"
QUEUE_TAB = "Comment_Review_Queue"
ENGAGEMENT_LOG_TAB = "Engagement Log"
CONFIG_TAB = "Config"
RUN_LOG_TAB = "Run_Log"
ACCOUNTS_TAB = "Accounts"

# Run_Log's SIX trailing cost columns, added by #278 (2026-08-21) as a
# deliberate PREFACTOR: width goes 26 -> 32 now, every cell written blank,
# so the value tickets that follow (#279-281) never have to re-touch the
# width or the column order -- only the write-time value at an already-
# settled index. This is NOT a Schema (see the note above: Run_Log still
# has no column-name list and this deliberately does not "fix" that gap --
# no live tab has this header yet, and nothing here calls verify_header
# against it). It exists purely so run_log.append's trailing six literals
# and RUN_LOG_WIDTH share one order-of-truth instead of two lists that can
# drift apart the way the four model-facing surfaces already warn about.
RUN_LOG_COST_COLUMNS = (
    # Biller-first reading order (column-UX revision, 2026-08-22): Apify
    # leads, then the three Anthropic stages, then the two rollups with
    # cost_total LAST. Everything positional -- RUN_LOG_WIDTH, run_log's
    # _COST_TOTAL_IDX, its _COST_ROWS_RANGE end, and the append() write -- is
    # DERIVED from this tuple, so reordering here is the single edit and no
    # cost_total read can fall short of the new tail column.
    "cost_apify", "cost_scoring", "cost_generation",
    "cost_verifier", "cost_per_post", "cost_total",
)

# Scored Posts: 27 columns, A-AA, exact order (verified live 2026-07-18;
# F1_Reason and F2_Reason APPENDED as columns Y/Z on 2026-08-06; Query
# APPENDED as column AA at P80, 2026-08-09).
SCORED_POSTS_COLUMNS = [
    "Scrape_Date", "Post_Date", "Post_URL", "Author_Name", "Author_Headline",
    "Author_LI_URL", "Author_Location", "Post_Text", "Total_Score", "ACTION",
    "Engage_Before", "ICP_Unverified", "F1_Score", "F2_Score", "F3_Score",
    "F4_Score", "F5_Score", "F4_Reason", "Comment_Suggestion",
    "Auto_Skip_Triggered", "Auto_Skip_Reason", "Actioned", "Comment_Status",
    "Suppression_Reason", "F1_Reason", "F2_Reason", "Query",
    # V2 dual-output schema [#293], APPENDED (never inserted) for the same
    # append-never-insert reason F1_Reason/F2_Reason/Query were: every A1 range
    # for this tab is DERIVED from list order via Schema, so anything but the
    # end silently shifts Comment_Status/Suppression_Reason out from under every
    # reader. See the block comment below.
    "Scoring_Rubric_Version", "Conversation_Lane", "Lane_Priority",
    "Qualification_Type",
    # Discovery_Source (AF) APPENDED at #347 (Ch3 Person Watchlist pilot),
    # obeying the same append-never-insert rule as every column above. It names
    # the SOURCING axis -- how the row's post was discovered -- which no existing
    # column carries: Scoring_Rubric_Version names the SCORER (both the keyword V2
    # lane and the profile lane score on V2, so it cannot separate them), and
    # Conversation_Lane is the keyword-TOPIC taxonomy (empty for a profile
    # scrape). Values: "Topic Discovery" for every keyword lane (the default
    # assemble_row writes), "Profile Watchlist" for the #348 PW lane. This is the
    # isolation key the #291 net-new measurement slices on.
    "Discovery_Source",
    # ICP_Watchlist (AG) APPENDED 2026-09-22, same append-never-insert rule.
    # IDENTITY, not lane -- see apify_client.is_icp_watchlist_author's
    # docstring. Discovery_Source names how a row was SCRAPED (the PW lane
    # targets these authors directly); this names WHO the author IS,
    # independent of lane, so a PW-watchlist author's post that arrives via a
    # keyword lane (or that dedup() collapses in favor of a keyword-lane
    # copy) is still findable. Values: "Yes" when the row's author matched
    # the PW watchlist at scrape time (src.apify_client.PW_AUTHOR_URLS,
    # PW-only per Derek 2026-09-22 -- PWC is intentionally excluded, its
    # yield is measured separately), "No" otherwise -- never blank, same
    # default-write convention as ICP_Unverified/Auto_Skip_Triggered. Lets
    # Scored Posts be filtered for ICP authors whose post scored too low to
    # reach Engage/Usually Engage, which Total_Score/ACTION alone cannot
    # answer once a row has been auto-skipped or Total_Score-capped.
    "ICP_Watchlist",
]
# F1_Reason (Y) and F2_Reason (Z) APPENDED 2026-08-06, obeying the same
# append-never-insert rule as QUEUE_COLUMNS below: every A1 range for this
# tab is DERIVED from this list's order via Schema, so inserting anywhere
# but the end silently moves Comment_Status (index 22) and Suppression_Reason
# (index 23) out from under every reader -- that is the exact P67 probe-tab
# failure repeated on this tab instead of the queue's. Any future Scored
# Posts column still goes on the end, for the same reason.
#
# They exist because src/scoring.py's _verify_scores already WRITES an audit
# string into obj["F1_Reason"] when it corrects a row. FIVE rules write one,
# in this order: Patch 41 arithmetic, invalid-Skip, the band-mismatch guard,
# Patch 46 content-maximal promotion (which writes to F4_Reason, not F1 --
# Patch 46 names that field), Patch 30 ICP downgrade. This comment said FOUR
# and omitted Patch 46 until 2026-08-13, while _verify_scores' own docstring
# said THREE; neither count was derived from the code, so both drifted, in
# different directions. -- but until this append,
# assemble_row never copied that key into the row dict, so write_rows
# silently discarded it and every one of those corrections was invisible in
# the sheet. F1_Reason and F2_Reason exist to let that audit trail actually
# reach the tab; they do not add a new check, they surface one that already
# ran and was being thrown away.
#
# Query (AA) APPENDED at P80, 2026-08-09, obeying the same rule -- it goes on
# the end for the same reason F1_Reason/F2_Reason did. It exists for the same
# "computed but discarded" reason those two did: src/apify_client.py's
# map_record() already computes a QUERY key
# (`_dig(item, "query", "search", default=query_fallback)`) for every record,
# but until this append there was no column for it and assemble_row() never
# copied it into the row dict, so write_rows silently discarded it on every
# single row, always. Query surfaces a value that was already being computed
# and thrown away; it does not add a new computation.
#
# The cell can hold MORE THAN ONE query string, semicolon-joined: Layer 1
# (cross-query, in-batch) dedup in scoring.dedup() collapses a post matched by
# several keyword queries down to one surviving row, and as of P80 it
# accumulates every collapsed record's QUERY value onto that survivor instead
# of discarding the losers' values along with the rest of their record. The
# joined string is sorted and deduplicated so the same underlying set of
# queries always produces the same cell text.
#
# V2 DUAL-OUTPUT FIELDS (AB-AE) APPENDED at #293, obeying that same
# append-never-insert rule. They exist so a V2 multi-topic arm and the V1
# literacy arm can score concurrently and each row self-describes which rubric
# produced it (the go-live gate for the V2 yield trial, spec #292):
#   Scoring_Rubric_Version (AB) -- the SCORING rubric that produced this row
#     (SCORING_RUBRIC_VERSION for V1, SCORING_RUBRIC_VERSION_V2 for V2). This is
#     a DIFFERENT axis from the queue's comment-rubric Rubric_Version -- one
#     names the scorer, the other the comment writer; they are never overloaded.
#   Conversation_Lane (AC), Lane_Priority (AD) -- V2 conversation-lane taxonomy
#     and its selection-priority tier. Blank on the V1 path. Declared now (cheap)
#     so no later migration is needed; populated only once a V2 lane carries
#     that metadata (a go-live wiring, #298), NA/blank until then.
#   Qualification_Type (AE) -- the V2 qualification path DERIVED in code from the
#     factor gates (action_tier.v2_tier), never the model's own label (Patch-46
#     lesson). Blank on the V1 path, which has no qualification concept.
# LIVE-SHEET COUPLING: appending here changes the header scoring.write_rows
# expects. The Scored Posts tab's header row must carry these four names (in
# this order, on the end) before this code scores in production, or
# sheets.verify_header aborts the write. Trailing header cells are safe to add
# ahead of the merge: old readers read only their own prefix.

# Comment_Review_Queue: 30 columns, A-AD, header at ROW 1 (normalized
# 2026-07-18; Date_Added appended 2026-07-22 per Derek — the date the queue row
# was CREATED, which is NOT always the Scrape_Date: backlog/reset rows generate
# days later. Closer_Move appended at P59, Human_Review_Notes at P71,
# Assigned_Account and Posted_By_Account appended 2026-08-05,
# Scoring_Rubric_Version appended at #293).
# Every reader's range must be A2:AD — generation.py (x2), verifier.py,
# poster.py and queue_sync.py all read it, and a range narrower than the schema
# silently truncates the last columns to "" via rows_to_dicts' padding.
# LIVE-SHEET COUPLING: the queue tab's header row must carry Scoring_Rubric_Version
# on the end before generation writes in production, or verify_header aborts.
QUEUE_COLUMNS = [
    "Queue_ID", "Post_URL", "Author_Name", "Author_Headline",
    "Generated_Comment", "F1", "F2", "F3", "F4", "F5", "Total", "ACTION",
    "Rubric_Version", "Auto_Check_Status", "Auto_Check_Detail",
    "Escalation_Reason", "Reviewer_Decision", "Reviewer_Notes", "Reviewed_By",
    "Reviewed_At", "Posted_Status", "Posted_At", "Sync_Status",
    "Posted_Comment_ID", "Date_Added", "Closer_Move", "Human_Review_Notes",
    "Assigned_Account", "Posted_By_Account",
    # Scoring_Rubric_Version (AD) APPENDED at #293 -- the SCORING arm stamp
    # carried from the Scored Posts row when generation creates the queue row,
    # so the V2-vs-V1 trial can be sliced by arm at the live queue from day one
    # (no phase-2 re-migration). DISTINCT from Rubric_Version (M) above, which
    # holds the COMMENT rubric version (RUBRIC_VERSION, e.g. v1.30) -- the two
    # are never overloaded: M names the comment writer, this names the scorer.
    # Appended, never inserted, for the same reason every column above is.
    "Scoring_Rubric_Version",
    # Discovery_Source (AE) APPENDED at #347 (PW pilot) -- the SOURCING axis
    # carried from the source Scored Posts row when generation creates the queue
    # row (same carry pattern as Scoring_Rubric_Version above), so the live queue
    # can be sliced by sourcing (keyword vs profile watchlist) from day one.
    # Appended, never inserted.
    "Discovery_Source",
]
# Closer_Move APPENDED as column Z at v1.7 [P59]: the closer family 1-8 the
# generator declared (0 = deliberate no-closer). Appended, never inserted --
# every A1 range is now DERIVED from this list's order via Schema (below), so
# shifting an earlier column silently moves every derived range with it --
# including poster.py's Posted_Status/Posted_At and Posted_Comment_ID writes,
# which were hardcoded letters until 2026-08-03 and now come from here. Any
# future queue column still goes on the end, for the same reason; what enforces
# it is the full-order assertion in tests_logic.py, not care.
#
# Human_Review_Notes APPENDED as column AA at P71, obeying that same rule. It
# exists because P71 made the verifier advisory: Reviewer_Notes (R) now carries
# the MACHINE's wording-reuse flag, and the human's retrospective review -- the
# whole point of P71, reading posted comments to work out which generator rule
# to change -- needed a column no automated stage writes. NOTHING in src/ ever
# writes AA; verifier._plan_decisions is scoped to Q:T deliberately, so a
# machine pass cannot clobber a human note.
#
# Assigned_Account (AB) and Posted_By_Account (AC) APPENDED 2026-08-05, obeying
# that same rule. Before them the pipeline's entire posted history was
# account-ANONYMOUS: the only code that knew which Unipile account a comment
# would post from formatted a sentence and printed it to a workflow log
# (check_account_health.py's identity block), and Posted_Comment_ID holds
# Unipile's opaque comment handle, not an account. Eight comments had posted
# and not one of them was attributable from this sheet.
#
# TWO COLUMNS, NOT ONE, ON PURPOSE.
#   Assigned_Account  = INTENT. Optional. Set by a human, or by a later
#                       assignment pass. BLANK MEANS "no preference -- the
#                       poster picks", which is the state every row is in
#                       today; nothing in src/ writes it yet.
#   Posted_By_Account = FACT. Written by poster.run() ONLY on a successful
#                       post, from the account id it actually used. The
#                       failure path deliberately leaves it blank -- attribution
#                       is a fact about a post that HAPPENED.
# Collapsing these into one column would hide the case worth seeing: a row
# where the two DISAGREE is a comment that posted from an account it was not
# meant to. With one column that drift is unobservable by construction.
#
# Both hold the Unipile ACCOUNT ID, not a display name. The id is the stable
# join key (a display name is free text and can be edited); Display_Name lives
# on the Accounts tab, keyed by that id.

# Engagement Log: 15 columns (14 verified live 2026-07-18; Posted_By appended
# 2026-08-05). Lead_ID format L-#### .
#
# Posted_By (O) carries the DISPLAY NAME, not the account id -- the deliberate
# opposite of the queue's two columns above. This tab is the human-facing one:
# it is what gets read when someone asks "who talked to this lead", and a raw
# Unipile id answers that question in a form no human can use. The queue keeps
# the id because it is what code joins on. Appended, never inserted, for the
# same reason as every list above: _append_engagement_log writes this tab BY
# POSITION.
#
# Positions 16-32 (17 cols) are the INBOUND-LOOP columns, appended for the
# reply/DM subsystem (wayfinder #164/#165, 2026-08-14). APPENDED, NOT
# INSERTED -- same rule as the frozen 15 above; _append_engagement_log
# writes this tab BY POSITION. Only Posted_By_Account and
# Author_Provider_ID are written at post time; the rest fill during later
# detection/generation stages.
#
# JUDGMENT CALL: the spec for this block named its connection-sent column
# "Connection_Sent_Date", which COLLIDES with the frozen column 9 of the
# SAME name -- a duplicate _index() resolves by silently taking the first
# match, so the new inbound-loop writer would read/write the OLD manual/SOC
# cell instead of its own. Renamed to "Connection_Request_Sent_Date" here to
# keep the invariant real (see the "no duplicate names" check below) while
# preserving position, order and total column count exactly as specified.
#
# Discovery_Source [2026-09-22] -- APPENDED, NOT INSERTED, same rule as
# above. Carries the source Scored Posts row's scrape-lane value
# ("Topic Discovery" / "Profile Watchlist" / "Watchlist Cluster", see
# action_tier.V2_WATCHLIST_DISCOVERY_SOURCES) forward one more hop, the same
# way generation._plan_queue_rows already carries it Scored Posts -> Queue
# (#347). _append_engagement_log reads it off queue_row, which already has
# it, so this is a pure carry -- no new vocabulary. It is NOT the same axis
# as "which drafting command touched this row" (/icp-worklist vs
# /draft-inbound); that's a distinct, not-yet-built field and "ICP-worklist"
# is deliberately not a value here, because no scrape lane produces it --
# /icp-worklist never creates a Scored Posts row (see .claude/commands/
# icp-worklist.md), so it could never legitimately set this cell.
#
# DEPLOY ORDER, hard dependency (same shape as the P80/AA1 Query column):
# this name must exist in the LIVE Engagement Log header BEFORE this code
# ships. _append_engagement_log resolves every name via
# eng_schema.columns.index(name); a name absent from the live header raises
# there, but load_engagement_schema() (poster.run, called before any row is
# read) fails first and loud because this name is also added to
# ENGAGEMENT_LOG_REQUIRED_COLUMNS below -- an early, clean abort ("aborts
# having written nothing") instead of a mid-write crash after a comment has
# already posted to LinkedIn. Add the sheet column, confirm the header
# read-back, THEN deploy this.
ENGAGEMENT_LOG_COLUMNS = [
    "Lead_ID", "Author_Name", "Author_LI_URL", "Post_URL",
    "Initial_Engagement_Date", "Comment_Draft", "Comment_Final",
    "Derek_Feedback", "Connection_Sent_Date", "Connected_Date", "Reply_Date",
    "Current_Status", "SOC_Handoff_Date", "Notes", "Posted_By",
    "Posted_By_Account", "Author_Provider_ID", "Author_Reply_ID",
    "Author_Reply_Text", "Author_Reply_Date", "Author_Network_Distance",
    "Strategy_Note", "Reply_Draft", "Reply_Status", "Reply_Sent_Date",
    "Connection_Draft", "Connection_Status", "Connection_Request_Sent_Date",
    "Connection_Accepted_Date", "DM_Draft", "DM_Status", "DM_Sent_Date",
    "Discovery_Source",
]

# ENGAGEMENT_LOG_REQUIRED_COLUMNS -- issue #201 (2026-08-15, ACTIVE INCIDENT).
# Derek hand-added 5 tracking columns to the LIVE Engagement Log and renamed
# one, between 12:30-12:55 UTC. The tab is no longer read/written by fixed
# POSITION (see sheets.load_engagement_schema): a stage now reads the live
# header at the start of its run and builds a Schema from it, and
# sheets.load_engagement_schema() checks only that every name in THIS list is
# PRESENT somewhere in that live header -- position, order and extra/renamed
# columns not in this list are no longer checked for this one tab. QUEUE and
# SCORED are UNCHANGED: sheets.verify_header/verify_schemas still requires an
# exact, position-prefix match for both, via the existing ENGAGEMENT_LOG_
# COLUMNS-shaped path (QUEUE_COLUMNS/SCORED_POSTS_COLUMNS below).
#
# NOT simply ENGAGEMENT_LOG_COLUMNS -- excludes "Comment_Draft" deliberately.
# Audited 2026-08-15 (grepped every call site in src/ that touches the
# Engagement Log): "Comment_Draft" is NEVER read or written by that name
# anywhere in this codebase. poster._append_engagement_log writes
# Comment_Final, not Comment_Draft; nothing else in src/ names it either. It
# exists in ENGAGEMENT_LOG_COLUMNS purely as descriptive metadata for a
# column no code depends on -- Derek/the human process own it by hand.
# The live sheet that triggered this incident renamed it to
# "Comment_Draft (from model)". If "Comment_Draft" stayed REQUIRED under its
# exact old name, THIS FIX WOULD NOT UNBLOCK POSTING: the very rename that
# caused the incident would permanently fail the presence check, which
# defeats the entire point of a durable fix that survives a human renaming or
# inserting columns. Every OTHER name in ENGAGEMENT_LOG_COLUMNS IS required
# here: each one is resolved BY NAME at runtime (Schema.cell/span/col/all
# plus dict lookups on rows_to_dicts' output) by poster.py, detection.py or
# inbound_generation.py, so an absence of any of THOSE would silently corrupt
# a read or a write -- exactly what this presence check exists to catch.
# This is a judgment call, not a discovered fact: it does not guess a mapping
# for the renamed column (nothing writes to it under either name, so there is
# no mapping to guess), it simply stops requiring a name nothing in this
# codebase needs.
ENGAGEMENT_LOG_REQUIRED_COLUMNS = [c for c in ENGAGEMENT_LOG_COLUMNS if c != "Comment_Draft"]

# Accounts: the roster of posting accounts for multi-account support
# [2026-08-05, Stage 1 scaffolding only -- nothing reads or writes this tab
# yet]. Header at ROW 1, append-not-insert -- the SAME rule as every other
# tab in this file: a future column goes on the end so every A1 range stays
# DERIVED from this list's order via Schema, not hand-counted at the call
# site. Account_ID is the join key a future poster/generation change would
# use to pick which credential set posts a given comment; Public_Identifier
# is the LinkedIn handle Unipile resolves against, kept distinct from
# Display_Name because the two are allowed to disagree (a display name is
# free text, a public identifier is the URL slug). Enabled, Daily_Cap,
# Weekend_Cap, Priority, Hourly_Cap, Max_Per_Wake and Ramp_Start_Date are
# read and interpreted by src/posting_account.py, not here -- this list only
# fixes the column order and names. The last four (added stage 7b,
# 2026-08-14, widening 7->11 columns) are PARSED but not yet CONSUMED by
# anything -- that wiring is stages 7c/7d/7f.
ACCOUNTS_COLUMNS = [
    "Account_ID", "Display_Name", "Public_Identifier", "Enabled",
    "Daily_Cap", "Weekend_Cap", "Notes",
    "Priority", "Hourly_Cap", "Max_Per_Wake", "Ramp_Start_Date",
    # Connect_Daily_Cap (col L, added 2026-09-12): per-account CONNECTION-invite
    # cap read by auto_connect, separate from Daily_Cap (which is the POSTING cap
    # read by the poster). Blank -> fall back to the connector's global default
    # (DAILY_INVITE_CAP / AUTOSEND_CAP). Appended at the END so existing positional
    # reads (the poster's) do not shift; nothing verify_header's this tab.
    "Connect_Daily_Cap",
    # Reply_Daily_Cap (col M, added 2026-09-13): per-account REPLY cap read by
    # auto_reply, separate again from Daily_Cap (posting) and Connect_Daily_Cap
    # (invites) so all three lanes pace independently. Blank -> fall back to the
    # reply lane's global default (REPLY_DAILY_CAP). Appended at the END, same
    # fail-open-to-default rationale as Connect_Daily_Cap above.
    "Reply_Daily_Cap",
]

SCORED     = Schema(SCORED_POSTS_TAB, tuple(SCORED_POSTS_COLUMNS))
QUEUE      = Schema(QUEUE_TAB, tuple(QUEUE_COLUMNS))
ENGAGEMENT = Schema(ENGAGEMENT_LOG_TAB, tuple(ENGAGEMENT_LOG_COLUMNS))
ACCOUNTS   = Schema(ACCOUNTS_TAB, tuple(ACCOUNTS_COLUMNS))
# Config and Run_Log deliberately get NO Schema: Config is a key/value tab,
# not a columnar one, and Run_Log has no column-name list anywhere in this
# repo yet. Don't "fix" this by adding one to fill the gap.
#
# columns is built with tuple(...) here, not passed the list directly: the
# module-level *_COLUMNS lists stay lists (other code indexes and iterates
# them, and changing that is out of scope for this commit), but a Schema
# holds its own copy as an immutable tuple so SCORED.columns.insert(...) is
# not a way to mutate SCORED_POSTS_COLUMNS out from under every other reader.

# Comment_Status state machine (Scored Posts). Each value set by exactly one step.
CS_NOT_QUEUED = "Not_Queued"          # scoring default (blank equivalent)
CS_SUPPRESSED_AUTHOR = "Suppressed_Author_Cap"   # scoring, weekly cap
CS_SUPPRESSED_COMPETITOR = "Suppressed_Competitor"  # RETIRED 2026-07-22 (Derek's
                                      # decision, field_map v1.4): no longer
                                      # written by any code path. Historical
                                      # Scored Posts rows retain the value, so
                                      # the constant stays for the state-machine
                                      # record; read_eligible never admits it.
CS_SUPPRESSED_DENYLIST = "Suppressed_Do_Not_Comment"  # scoring, Do_Not_Comment
                                      # denylist (src/denylist.py): the author is
                                      # on the never-auto-engage list. Like the
                                      # author cap, this is comment-eligibility
                                      # suppression, not rescoring; read_eligible
                                      # never admits it, so the row never reaches
                                      # generation.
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
PS_SKIPPED_AUTHOR_WINDOW = "Skipped: author window"  # every account blocked past Engage_Before [2026-09-26]
                                      # [2026-07-22]: an APPROVED queue row
                                      # whose post passed Engage_Before before
                                      # it ever posted. Terminal for candidacy
                                      # (non-blank U), deliberately NOT a
                                      # "Failed:" value so it never counts
                                      # toward B2's consecutive-failure streak.


def is_benign_post_not_found(status: str) -> bool:
    """True iff a `Failed:` Posted_Status is the benign, external Unipile 422
    signature -- the post's author deleted / privatised / restricted it, so
    THAT post is permanently gone but the poster and the account are healthy
    (this is the "Post 422 failures are external and permanent" case CLAUDE.md
    documents; #373 extends it to the B2 counter, which used to be reason-blind
    and counted these identically to auth/DSN/5xx health failures).

    PROXY, stated as a proxy [#373]: this matches the 422 + invalid_post /
    "post cannot be found" signature and KNOWINGLY cannot tell an isolated
    deleted post apart from a systemic activity-ID EXTRACTION regression --
    both carry the identical "...or has a misspelled ID." detail, so one row
    at a time they are indistinguishable. That ambiguity is resolved at a
    different altitude, NOT here:
      * ledger.AccountLedger.failure_streak() excuses this signature from the
        CONSECUTIVE B2 count, so two isolated deleted posts ~18h apart in a
        supply-starved queue no longer halt the whole pipeline (the 2026-08-27
        false trip);
      * a SEPARATE rate guard (B8, ledger.benign_422_rate) trips when this
        SAME signature exceeds N of the last M attempts -- catching the flood
        an extraction regression would produce, which the consecutive streak
        deliberately no longer catches.
    Default-closed: only the exact signature is excused; every other `Failed:`
    text counts as a poster-health failure.
    """
    s = (status or "").lower()
    if "422" not in s:
        return False
    return "invalid_post" in s or "post cannot be found" in s

RUBRIC_VERSION = "v1.48"
SCORING_RUBRIC_VERSION = "v7_patched59"
# The V2 multi-topic scoring rubric is a SEPARATE line from the literacy
# v7_patched* rubric (3 factors / 100, not 5 / 80). It versions independently
# as v2_patchedN -- the same token appears in this pin, the rubric filename, and
# the rubric header, guarded by surface_preflight.check_scoring_version_pins_v2.
# Stamped onto V2-armed rows via Scoring_Rubric_Version so a V2-vs-V1 yield
# trial can be sliced by arm. Nothing scores on it until the V2 lane routing
# lands (#296/#297); this pin + the rubric FILE are the #295 go-live gate.
SCORING_RUBRIC_VERSION_V2 = "v2_patched1"

# ---- scoring-rubric rule invariants -------------------------------------
# NEITHER of these constants is read on the runtime path, and that is not an
# oversight: both rules below are decided by the SCORING MODEL reading the
# rubric, so code cannot enforce them. What code CAN do is refuse to build
# when the rubric text stops saying what the rule is declared to say here.
# src/surface_preflight.py compares both against the rubric's live Auto-Skip
# Rules section; tests_logic.py fails the suite on any disagreement. Treat
# these as the canonical statement of each rule and the rubric as the copy
# that must track them -- if you change one, the build tells you about the
# other.

# [Patch 56, 2026-08-12] Geography auto-skip: the countries whose authors are
# NEVER skipped on the geography clause. Brent's decision, asked and
# confirmed: a full pass, US/CA/GB/AU on identical footing.
# The UK is `GB` -- ISO 3166-1 alpha-2 has no `UK`, and a rule written
# against `UK` matches zero rows. `CA` is Canada and can never be California:
# AUTHOR_LOCATION is Apify's author.location.parsed.countryCode with no
# fallback (src/author_profile.py:172-177, read 2026-08-06).
IN_SCOPE_COUNTRY_CODES = frozenset({"US", "CA", "GB", "AU"})

# [Patch 57, 2026-08-12] The private-school auto-skip was REMOVED ENTIRELY,
# settling Derek's 7/5/26 note ("We should not skip private schools"). This
# is the deleted keyword list, frozen as an ABSENCE baseline: no word here
# may reappear in the rubric's live Auto-Skip Rules section. It is retained
# rather than deleted for two reasons -- it is what rescore_sample.py's
# `private_school_keyword` stratum selects on (the rows the deleted rule
# WOULD have skipped, the exact population a Patch 57 rescore must examine),
# and an absence check needs to know what it is asserting the absence of.
# DO NOT "update" it to track the rubric. There is no rubric list to track;
# freezing it is the whole point.
REMOVED_PRIVATE_SCHOOL_KEYWORDS = (
    "academy", "christian", "montessori", "grace", "trinity", "covenant",
    "catholic", "lutheran", "baptist", "episcopal", "faith", "heritage",
    "providence", "calvary", "emmanuel", "sacred", "st.", "saint", "blessed",
    "immaculate", "notre dame", "waldorf", "reggio",
)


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
