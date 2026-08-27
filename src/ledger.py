"""The Posting Ledger: one module answering "what has this account done".
[2026-08-13]

Stage 1 of docs/overshoot_prevention_plan_2026-08-12.md, which is item 1 of
the build order in docs/multi_account_priority_plan_2026-08-12.md.

WHY THIS EXISTS. On ET 2026-08-08, 28 comments posted against a
daily_post_cap of 25. The pacing code was correct -- it was fed a corrupted
input. The daily counter USED TO read only rows whose Posted_Status cell said
"Posted"; three already-posted rows (Queue_IDs 279, 310, 322) were
overwritten by an external writer to "Skipped: superseded (...)", the count
fell by three, and the cap's effective ceiling rose by three. A gate that any
future writer can silently relax is wrong independently of who relaxed it,
so the fix belongs in how the input is DERIVED, not in the gate.
**Do not patch src/pacing.py's decision logic; it is not the defect.**

WHY A MODULE AND NOT A PATCH. Five places USED TO independently answer "what
has this account done", each re-deriving it from raw rows: pacing.posted_today
(the daily cap), pacing.posted_in_last_hour (the rolling-hour bound),
pacing.consecutive_failures (B2), assignment.last_post_at (which account
posts next), and poster.run's candidate filter (whether a row may post at
all). All five are gone as of stage 2 -- they are named here because the
SHAPE is the argument, and because a future session finding one of those
names in an old doc should know where it went. Four of the five applied the
attribution proxy separately, and all five encoded their own notion of what a
completed post looks like. Applying "count
evidence, not status" to five sites by hand leaves four precedents and no
rule, and the next counter added makes six. Delete this module and that
scattering returns -- which is the whole case for it.

WHAT IT COUNTS: EVIDENCE, NOT STATUS. A post that happened cannot un-happen,
so a row counts if ANY source says it did -- see counts_as_posted, which is a
UNION and deliberately not a max of two counts (a max undercounts whenever a
day holds both an evidence-only and a status-only row, and that undercount is
an overshoot). Undercounting is what causes overshoot, so a corrupted source
can be outvoted but never obeyed. Two sources are implemented, both free (they
read rows the poster has already fetched):

  A. Posted_Status == PS_POSTED          -- today's behaviour; survives nothing
  B. Posted_Comment_ID non-blank         -- survives a Posted_Status overwrite

Measured 2026-08-12: all three overwritten rows kept Posted_At,
Posted_Comment_ID and Posted_By_Account, so source B alone would have held
the count at 28 and blocked at 25. Sources C (Engagement Log) and D (a
monotonic Config high-water mark) are named in the plan as optional
defence-in-depth against a FUTURE writer that clears the evidence columns
too. **Do not build them on speculation.** Behind this interface they are
internal detail, addable without touching a single caller.

FAIL DIRECTION: CLOSED, deliberately not the roster's. poster._resolve_accounts
fails OPEN because an unknown roster is an absence and a spreadsheet typo must
not halt a live pipeline. An unknown post count is an unbounded exposure, so
the opposite rule applies here. In practice this costs nothing and has no live
branch: A and B both derive from `rows`, and poster._queue_rows() must already
have succeeded for the poster to reach a pacing gate at all. It is stated as a
direction for whoever adds source C or D, where a read CAN fail.

PURE. No sheets, no env, no clock -- every value is passed in by the caller,
the same discipline that made src/pacing.py and src/assignment.py
table-testable. `now` and `cutoff` are parameters, not calls.

STAGES 1-4 ARE LIVE. Stage 1 landed this module at parity with the five
counters (that comparison lives permanently at commit 79ce271, which still had
both sides); stage 2 repointed the call sites and deleted them; stage 3 gave
eligible() the evidence clause; stage 4 wired discrepancies to run_log.alert.
Stage 5 (sources C and D) is deliberately unbuilt -- see above.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .core import (
    ET, PS_FAILED_PREFIX, PS_POSTED, PS_POSTING, is_benign_post_not_found,
)

# B8 rate guard [#373]: a FLOOD of benign-422 "post cannot be found" rows means
# the activity-ID extraction is probably broken (every post resolving to a bad
# ID), which is systemic even though each individual 422 is externally benign
# and each is excused from the CONSECUTIVE B2 streak. Proxy: N of the last M
# attempts. CODE constants, not Config keys -- editing them is real, not inert
# (changing a raw.get() default the sheet defines would be a no-op; these are
# not sheet-defined). In the supply-starved pipeline (~5-11 attempts/day) two
# isolated deleted posts come nowhere near TRIP, while a real extraction
# regression makes nearly every attempt a 422 and crosses it within a day.
BENIGN_422_RATE_WINDOW = 8   # M: most-recent attempts to look back over
BENIGN_422_RATE_TRIP = 5     # N: benign-422s within that window that trip B8


def attributed_to(row: dict, account_id: str, fallback_account_id: str) -> bool:
    """The attribution proxy.

    MOVED HERE FROM src/pacing.py [2026-08-13], unchanged. It briefly
    lived there as a re-export so the two stages could land separately; stage
    2 removed that along with the five counters, and a test now asserts
    `pacing` exposes no such name. THIS IS THE ONLY DEFINITION -- moved rather
    than copied on purpose, because a second definition of attribution living
    beside the first is exactly the drift this module exists to end.

    A queue row counts toward `account_id` when its Posted_By_Account equals
    it, OR when Posted_By_Account is blank AND account_id ==
    fallback_account_id.

    STATED AS A PROXY, because that is what it is: it approximates
    "everything before the attribution columns existed was posted by the one
    account the pipeline had." It knowingly CANNOT distinguish the
    2026-07-23 rows (Queue_IDs 53/54/56), which predate any measurement of
    which account was live -- they simply have no Posted_By_Account value to
    read, the same as every other pre-attribution row, and this proxy folds
    them into the fallback account's history along with everything else that
    is blank.

    If the fallback account is ever repointed (e.g. Config's
    unipile_account_id moves from the testing account to Derek's real one),
    every historical blank-Posted_By_Account row silently RE-ATTRIBUTES to
    the new fallback account the next time this function runs -- there is no
    migration step, no snapshot, nothing pins the old rows to the old
    account. So this proxy is only sound while there is exactly one
    long-lived account, which is true now (see CLAUDE.md's live-state
    section: staying on the testing account is a confirmed decision, not an
    unfinished migration). It stops being sound the moment a second
    long-lived account exists, at which point the blank rows become
    genuinely ambiguous rather than merely unlabeled.
    """
    posted_by = (row.get("Posted_By_Account") or "").strip()
    if posted_by:
        return posted_by == account_id
    return account_id == fallback_account_id


# --- The two sources, as predicates over one row -------------------------
#
# Kept as named one-liners rather than inlined, so that "what counts as a
# completed post" is answerable by reading two functions instead of five call
# sites. Any third source (C, D) joins them here.


def says_posted(row: dict) -> bool:
    """SOURCE A: the status cell claims the post went out. This is the ONLY
    thing today's counters read, and it is the cell the 2026-08-08 writer
    overwrote."""
    return (row.get("Posted_Status") or "").strip() == PS_POSTED


def has_evidence(row: dict) -> bool:
    """SOURCE B: the row carries a Unipile comment id, which the poster writes
    only after a comment has actually landed (src/poster.py's success path).
    Nothing but a successful post produces this value -- the failure path
    writes Posted_Status and Posted_At and never a comment id -- so a non-blank
    Posted_Comment_ID is evidence of a real, public comment regardless of what
    the status cell says today."""
    return bool((row.get("Posted_Comment_ID") or "").strip())


def counts_as_posted(row: dict) -> bool:
    """THE counting predicate: a post happened if ANY source says it did.

    THIS IS A UNION, NOT A MAX OF TWO COUNTS, and the difference is a live
    overshoot -- it was the first version of this module and a cold review
    caught it [2026-08-13]. Any sentence claiming this module "takes the
    maximum" is stale wherever it appears; that word IS the error.

    The old code took `max(len(A), len(B))`. That equals |A union B| only when
    one set contains the other. A day holding BOTH an evidence-only row (the
    observed P78 sweep shape) AND a status-only row (a legacy row, a 201 that
    returned no comment id, or a human hand-setting Posted during remediation)
    is short by min(|A minus B|, |B minus A|). Measured on a 25-post day with 3 swept
    rows and 1 status-only row: |A|=22, |B|=24, max=24, truth=25 -- the cap
    does not bind and a 26th comment posts. That is precisely the failure this
    module exists to prevent, one layer down.

    The rule the module claims -- "no single source can LOWER a count" -- is
    what a union implements. A max only approximates it.

    FAIL DIRECTION, restated because the union is the one that matches it: a
    union can OVER-count if a human hand-writes Posted on a row that never
    posted, which costs one post. A max UNDER-counts, which permits an extra
    one. This module fails CLOSED, so it takes the union.
    """
    return says_posted(row) or has_evidence(row)


def _stamp_text(row: dict) -> str:
    """Posted_At as written. Deliberately NOT stripped and NOT parsed: the
    daily count matches on an ISO date PREFIX, exactly as the counter this
    replaced did, so parity never depended on this module's parser agreeing
    with a string comparison."""
    return row.get("Posted_At") or ""


def _parse_stamp(row: dict) -> datetime | None:
    """Posted_At as an ET-aware datetime, or None when absent or unparsable.

    Tolerates a stray malformed value by skipping it rather than raising --
    the same tolerance pacing.posted_in_last_hour and assignment.last_post_at
    already apply to the same column, for the same reason: one bad cell must
    not take down the count for every other row. A naive timestamp is treated
    as ET, matching every other aware-datetime convention in this codebase.
    """
    raw = _stamp_text(row)
    if not raw:
        return None
    try:
        ts = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if ts.tzinfo is None:
        return ts.replace(tzinfo=ET)
    return ts


@dataclass(frozen=True)
class Anomaly:
    """One row where the sources disagree -- see Ledger.discrepancies().

    Carries the raw cells rather than a rendered sentence so the caller
    decides the wording. STAGE 4 turns a non-empty list into a
    run_log.alert() naming these Queue_IDs and their Posted_Status text.
    """
    queue_id: str
    account_id: str
    kind: str
    posted_status: str
    posted_at: str
    posted_comment_id: str


# Anomaly.kind values. EVIDENCE_WITHOUT_STATUS is the 2026-08-08 shape: a
# real, public comment whose status cell no longer says so.
EVIDENCE_WITHOUT_STATUS = "evidence without status"
STATUS_WITHOUT_EVIDENCE = "status without evidence"


@dataclass(frozen=True)
class AccountLedger:
    """One account's view of the ledger, returned by Ledger.for_account().

    Frozen and cheap: it holds a reference to the Ledger, not a copy of its
    rows, so posts recorded after this view was taken are visible through it.
    """
    _ledger: "Ledger"
    account_id: str

    def _rows(self) -> list[dict]:
        return [
            r for r in self._ledger.rows
            if attributed_to(r, self.account_id, self._ledger.fallback_account_id)
        ]

    def _stamps_this_wake(self) -> list[datetime]:
        return self._ledger.recorded_stamps(self.account_id)

    def posted_today(self, now: datetime) -> int:
        """Posts attributed to this account whose Posted_At falls on `now`'s
        date, plus any recorded this wake.

        Replaces pacing.posted_today AND the `+ posts_this_wake` the caller
        adds to it -- record() folds the wake's own posts in here, so stage 2
        must DROP that addition when it repoints the call site or the wake's
        posts are counted twice. Rows recorded this wake cannot double-count
        against the snapshot: `rows` is taken at wake start, when those rows
        were still blank.
        """
        today = now.date().isoformat()
        counted = sum(
            1 for r in self._rows()
            if counts_as_posted(r) and _stamp_text(r).startswith(today)
        )
        fresh = sum(1 for ts in self._stamps_this_wake() if ts.date().isoformat() == today)
        return counted + fresh

    def posted_since(self, cutoff: datetime) -> int:
        """Posts attributed to this account at or after `cutoff`, plus any
        recorded this wake.

        Replaces pacing.posted_in_last_hour, whose `extra_stamps` argument
        record() subsumes. The rolling-hour caller passes
        `now - timedelta(minutes=60)`; keeping the parameter a cutoff rather
        than a window width means this same counter answers any trailing
        question a later stage asks (a ramp, a weekly bound) without growing
        a second signature.
        """
        counted = sum(
            1 for r in self._rows()
            if counts_as_posted(r)
            and (ts := _parse_stamp(r)) is not None and ts >= cutoff
        )
        fresh = sum(1 for ts in self._stamps_this_wake() if ts >= cutoff)
        return counted + fresh

    def last_post_at(self) -> datetime | None:
        """The most recent post time attributed to this account, or None when
        it has never posted. Replaces assignment.last_post_at, whose
        `extra_stamps` argument record() subsumes.

        The union of both sources IS the max here -- a row counted by either
        source contributes its timestamp -- so this obeys the same
        never-lowered rule as the counters without a separate max().
        """
        latest: datetime | None = None
        for row in self._rows():
            if not counts_as_posted(row):
                continue
            ts = _parse_stamp(row)
            if ts is None:
                continue
            if latest is None or ts > latest:
                latest = ts
        for ts in self._stamps_this_wake():
            if latest is None or ts > latest:
                latest = ts
        return latest

    def posts_this_wake(self) -> int:
        """How many posts THIS wake are attributed to this account.

        The per-wake ceiling's input. Replaces the `posts_this_wake` argument
        pacing.decide() used to take from poster.run()'s hand-maintained
        posts_this_wake_by_account dict -- which was the same information as
        posted_stamps_by_account, counted separately, incremented at a
        different line, and easy to get out of step. record() moves both at
        once because there is now only one.
        """
        return len(self._stamps_this_wake())

    def failure_streak(self) -> int:
        """B2: the trailing run of Failed: rows, most-recent-first. Ported
        from pacing.consecutive_failures.

        SOURCE A ONLY, and that is not an oversight: a failure leaves no
        evidence to count. Source B answers "did this post go out"; nothing
        in the sheet independently corroborates that one did NOT. So this
        counter keeps reading the status cell, and the same external writer
        could still lower it -- but lowering a FAILURE streak fails safe (it
        delays a halt, it does not permit an extra post), which is the
        opposite direction from the counters above and is why it does not
        need the max() treatment.

        [2026-08-04, kept from the original] The failure path in poster.run()
        used to write only Posted_Status, never Posted_At -- so every Failed:
        row's sort key was "", which sorts BEFORE every real timestamp.
        reversed() therefore started at the most recent SUCCESS, never matched
        the Failed: prefix, and broke immediately: this returned 0 whenever any
        successful post existed anywhere in the sheet, i.e. always, on a live
        queue. B2 could never trip. The failure path now writes a real
        Posted_At. Queue_ID is kept as a fallback tiebreaker (not `or ""`) so
        rows that still have a blank Posted_At -- legacy rows written before
        that fix -- sort by insertion order relative to each other instead of
        all colliding on "".

        [#373] The counter is no longer reason-blind. A benign, external 422
        ("post cannot be found" -- author deleted/privatised the post; see
        core.is_benign_post_not_found) is NOT a poster-health failure, so it is
        skipped TRANSPARENTLY rather than counted: it neither increments the
        streak nor breaks it, so two genuine health failures on either side of
        one still accumulate (a real problem separated by external noise still
        halts), while two isolated benign 422s ~18h apart no longer do -- the
        exact 2026-08-27 false trip. Skipping these can only LOWER the streak
        versus the old count-everything behaviour, which is the fail-safe
        direction (delays a halt, never permits an extra post), the same
        direction this method already relied on above. The flood an extraction
        regression would produce is caught separately by benign_422_rate (B8),
        which is why excusing the isolated case here does not blind us to it.
        """
        streak = 0
        for r in reversed(self._attempted_sorted()):
            status = r.get("Posted_Status") or ""
            is_failed = (
                status.startswith(PS_FAILED_PREFIX.strip(": "))
                or status.startswith("Failed")
            )
            if not is_failed:
                break
            if is_benign_post_not_found(status):
                continue  # external row-death, not poster health -- transparent
            streak += 1
        return streak

    def benign_422_rate(self) -> int:
        """B8 [#373]: how many of the last BENIGN_422_RATE_WINDOW attempts are
        the benign 422 "post cannot be found" signature.

        A companion to failure_streak, not a subset of it: failure_streak
        deliberately EXCUSES this signature from the consecutive count so two
        isolated deleted posts never halt the pipeline. That excusal would also
        hide a systemic activity-ID EXTRACTION regression -- which floods the
        identical 422 (see core.is_benign_post_not_found) -- so this guard
        counts the signature directly over a sliding window. The poster trips
        B8 when the count reaches BENIGN_422_RATE_TRIP.

        Rate, not streak, on purpose: an extraction regression makes nearly
        every attempt a 422 but real successes/other failures may interleave,
        so a consecutive run is the wrong shape. N-of-last-M catches "most
        recent attempts are 422" without needing them adjacent.
        """
        recent = self._attempted_sorted()[-BENIGN_422_RATE_WINDOW:]
        return sum(
            1 for r in recent
            if is_benign_post_not_found(r.get("Posted_Status") or "")
        )

    def _attempted_sorted(self) -> list[dict]:
        """Attempted rows (non-blank Posted_Status, excluding the PS_POSTING
        sentinel) sorted oldest-first, so [-1] is the most recent attempt.
        Shared by failure_streak (reads it reversed) and benign_422_rate
        (reads the tail) so both agree on what "the last N attempts" means."""
        attempted = [
            r for r in self._rows()
            if (r.get("Posted_Status") or "").strip()
            and (r.get("Posted_Status") or "").strip() != PS_POSTING
        ]
        attempted.sort(
            key=lambda r: ((_stamp_text(r)).strip(), int(float(r["Queue_ID"])))
        )
        return attempted


class Ledger:
    """The wake's record of what every account has done, ingested once.

    Built from poster._queue_rows()'s wake-start snapshot and then kept
    current by record() as the wake posts -- replacing the
    posted_stamps_by_account / posts_this_wake_by_account bookkeeping the
    wake loop maintains by hand today, and the last_posts dict it rebuilds
    fresh on every iteration with a comment explaining why it must not be
    hoisted.
    """

    def __init__(self, rows: list[dict], fallback_account_id: str):
        self.rows = list(rows)
        self.fallback_account_id = fallback_account_id
        self._recorded: dict[str, list[datetime]] = {}

    @classmethod
    def from_rows(cls, rows: list[dict], fallback_account_id: str) -> "Ledger":
        """Ingest the wake-start snapshot. A classmethod rather than bare
        __init__ so a later source (C reads the Engagement Log, D a Config
        high-water mark) can be ingested by a sibling constructor without
        changing how callers build the common case."""
        return cls(rows, fallback_account_id)

    def for_account(self, account_id: str) -> AccountLedger:
        return AccountLedger(self, account_id)

    def record(self, account_id: str, stamp: datetime) -> None:
        """A post made by `account_id` THIS wake, at `stamp`.

        Every counter above reads these, so one call keeps the daily count,
        the rolling hour and last_post_at consistent -- the thing that is
        three separate pieces of hand bookkeeping in poster.run() today.
        """
        self._recorded.setdefault(account_id, []).append(stamp)

    def recorded_stamps(self, account_id: str) -> list[datetime]:
        return list(self._recorded.get(account_id, []))

    def posts_this_wake_total(self) -> int:
        """Every account's posts this wake, summed.

        poster.run() enforces a GLOBAL per-wake ceiling with this, IN ADDITION
        to the per-account one -- otherwise N accounts could together burst N x
        MAX_POSTS_PER_WAKE in a single wake. At N=1 the two numbers are
        identical every wake, which is exactly why confusing them would slip
        past every single-account test.
        """
        return sum(len(v) for v in self._recorded.values())

    def eligible(self, row: dict) -> bool:
        """May this row still be posted, as far as posting history is
        concerned?

        SCOPE: posting history ONLY. Review state (Reviewer_Decision ==
        Approve, Sync_Status == Synced) and the within-wake exclusions stay
        with the caller in poster.run() -- they are not facts about what an
        account has done, and folding them in here would make this module
        the arbiter of things it cannot see.

        TWO CLAUSES SINCE STAGE 3 [2026-08-13], and the second is the point.
        Cross-wake double-post protection IS the Posted_Status cell: a writer
        that BLANKED it on an already-posted row would make that row a
        candidate again, and the poster would comment a second time under the
        same LinkedIn post as the same identity. `excluded_urls` is
        within-wake only and would not catch it. The observed 2026-08-08
        writer stamps text rather than clearing it, so nothing was
        double-posted -- that is luck, not design.

        A row carrying a Posted_Comment_ID is not a candidate, whatever its
        status cell says. This costs nothing and needed no new read, because
        it is derived from the same evidence the counters use -- a direct
        consequence of putting the predicate in ONE place instead of five.

        WHAT THIS CHANGES FOR MANUAL REMEDIATION, stated because it is the one
        way a human can trip over it: clearing Posted_Status by hand no longer
        re-queues a row that already posted. That is the intended behaviour --
        the comment is public and posting again would duplicate it -- but a
        row genuinely needing a retry must have its Posted_Comment_ID cleared
        too, and that edit goes through the `breaker-triage` skill. A row that
        never posted has no comment id, so ordinary remediation is unaffected.
        """
        if has_evidence(row):
            return False
        return not (row.get("Posted_Status") or "").strip()

    def discrepancies(self) -> list[Anomaly]:
        """Rows where the sources disagree -- the alarm, and the more
        valuable half of this module.

        Counting the union PREVENTS the overshoot; this is what makes the
        writer findable. The 2026-08-08 incident needed a human on Sheets version
        history and went unread for three days; the 2026-08-04 sighting was
        never chased at all and its note reads "origin unknown; not in any
        doc." Two sightings, both lost. A same-day alert naming the rows turns
        version history from archaeology into a one-look answer.

        UNSCOPED -- every row in the snapshot, whatever its date. The live
        alert wants discrepancies_on(now) instead; see that method for why.

        A ROW WITH NO PARSEABLE Posted_At IS STILL REPORTED [fixed
        2026-08-13 after a second cold review]. It used to be skipped, on the
        reasoning that an anomaly with no time on it tells the reader nothing
        about where to look in version history. That was wrong, and it hid the
        worse case: a row carrying a Posted_Comment_ID whose stamp was cleared
        is invisible to posted_today as well -- the day match is a prefix test
        on Posted_At, which a blank fails -- so it counted toward NO cap and
        raised NO alarm, silent in both directions at once. It is now reported
        with an empty posted_at, which is itself the signal: a comment id with
        no timestamp is not a state the poster can produce.

        Log the disagreement even when it does not change the
        decision -- a wake where evidence exceeds status by one, with the cap
        nowhere near binding, is still evidence about the writer's cadence.
        """
        out: list[Anomaly] = []
        for row in self.rows:
            status = says_posted(row)
            evidence = has_evidence(row)
            if status == evidence:
                continue
            posted_by = (row.get("Posted_By_Account") or "").strip()
            out.append(
                Anomaly(
                    queue_id=str(row.get("Queue_ID", "")),
                    account_id=posted_by or self.fallback_account_id,
                    kind=EVIDENCE_WITHOUT_STATUS if evidence else STATUS_WITHOUT_EVIDENCE,
                    posted_status=(row.get("Posted_Status") or ""),
                    posted_at=_stamp_text(row),
                    posted_comment_id=(row.get("Posted_Comment_ID") or ""),
                )
            )
        return out

    def discrepancies_on(self, day: datetime) -> list[Anomaly]:
        """discrepancies(), filtered to what is worth waking someone for.
        What the live alert should call.

        SCOPED BY KIND, NOT BY DATE [2026-08-13, after a cold review]. The
        first version filtered on Posted_At starting with today, and that was
        wrong in a way that defeated the alarm's purpose: a row posted on the
        5th and swept on the 9th carries Posted_At = the 5th, so it is
        filtered out on the 9th -- and on the 5th the corruption had not
        happened yet. It alerts on NO day, ever. Not hypothetical for the
        writer we have: P78 supersedes by author-WEEK, and a fourth swept row
        (QID 313) had never been posted at all, so it sweeps candidates
        generally. The 2026-08-08 rows happening to be same-day was a property
        of that incident, not of the writer.

        The two kinds deserve opposite treatment, which is what the date scope
        was clumsily approximating:

        - EVIDENCE_WITHOUT_STATUS is NEVER benign. Only a successful post
          writes a Posted_Comment_ID, so this always means a real, public
          comment whose status cell no longer says so. Reported regardless of
          date.
        - STATUS_WITHOUT_EVIDENCE is the legacy shape: rows posted before the
          Posted_Comment_ID column existed read this way forever, and alerting
          on them every wake is how an alarm becomes noise, gets filtered, and
          loses the next real sighting. Scoped to today, where it can only
          mean something that happened today.

        CONSEQUENCE, STATED BECAUSE IT IS AN OPERATIONAL COST: the three known
        unrepaired rows from 2026-08-08 (QIDs 279, 310, 322) are
        EVIDENCE_WITHOUT_STATUS, so this reports them every wake until they
        are repaired. Deliberate -- the sheet under-records what is public and
        that should not be forgettable -- and repairing them (a hand edit via
        the breaker-triage skill) is the way to silence it, not a lookback
        window. run_log.alert comments on ONE open issue rather than opening
        new ones, so the cost is comments on a single issue -- but only
        while that issue stays OPEN. run_log._open_alert_issue searches open
        issues, so closing a noisy one makes the next wake open a fresh issue
        with the same title. Repairing the rows is the way to stop it; closing
        the issue is not.

        A STAMP-LESS row reaches this filter now (see discrepancies). An
        EVIDENCE_WITHOUT_STATUS row passes on kind, which is what closes the
        silent-in-both-directions case above. A STATUS_WITHOUT_EVIDENCE row
        with no stamp does NOT pass -- a blank cannot match today's date
        prefix -- and that is the right answer: an untimed row reading Posted
        with no evidence is the legacy shape, not a live event.
        """
        today = day.date().isoformat()
        return [
            a for a in self.discrepancies()
            if a.kind == EVIDENCE_WITHOUT_STATUS or a.posted_at.startswith(today)
        ]
