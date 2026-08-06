"""Stage 4 of the multi-account posting plan: pacing extracted into a pure,
table-testable module. [2026-08-06]

Everything here used to live inline in src/poster.py, keyed implicitly to
"the one account this pipeline has ever posted as." This module generalizes
the SHAPE of that logic (every counter and the final decision take an
explicit account_id / fallback_account_id) without actually changing what the
pipeline does today -- see the three deliberate scope cuts below, which this
stage does NOT attempt, on purpose:

1. NO new sheet reads. Caps still come from Config via cfg.daily_post_cap /
   cfg.weekend_post_cap, exactly as before. Reading an Accounts roster for
   PER-ACCOUNT caps is Stage 5, not this stage.
2. The poster still posts as exactly one account. Iterating multiple accounts
   is future work; this stage only keys the pacing gates by account id, in
   preparation for that.
3. breaker_tripped stays global and untouched by this module -- it is not
   read, written, or reasoned about here.

Pure. NO I/O of any kind -- no sheets, no env, no clock. Every value the
functions below need (rows, now, caps, timestamps) is passed in by the
caller (src/poster.py). That is what makes the pacing policy table-testable
for the FIRST time: before this module existed, exercising the daily-cap /
spacing / rolling-hour / per-wake interaction meant driving the entire
poster.run() wake harness (mocked sheets, mocked clock, mocked Unipile
client) even for a question that is really just "given these four numbers,
which check fires first."
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .core import ET, PS_FAILED_PREFIX, PS_POSTED, PS_POSTING

# NOTE [2026-08-04]: this constant's name used to claim a guarantee it did
# not provide -- the loop posts back-to-back with no sleep between posts in
# the same wake, so nothing here prevents two posts seconds apart. It is also
# inert as a floor: spacing_minutes defaults to (20, 40), so
# max(randint(20,40), 20) can never bind (randint already returns >= 20).
# The real intra-wake rate limit is MAX_POSTS_PER_HOUR below, enforced by
# counting actual Posted_At timestamps, not by this floor. Kept only as the
# minimum gap the scheduler DRAWS between one post and the next-eligible slot
# (i.e. a lower bound on the random draw, not a guarantee about elapsed wall
# time between actual posts).
MIN_GAP_HARD_FLOOR_MIN = 20

# Rolling-hour rate bound [2026-08-04]: MAX_POSTS_PER_WAKE alone is NOT a rate
# limit. poster.yml's cron fires every 15 minutes (see run()'s per-post check
# below), and next_post_not_before's catch-up anchor (below) means each wake
# can be "behind schedule" independently of the last. Concretely: an `npnb`
# that is stale but from TODAY is anchored unclamped (clamp only fires when
# npnb < window_start), and each wake advances npnb by only one gap-width
# (~30 min) per post while the wall clock advances a full 15 min per wake --
# so the schedule "catches up" at roughly 8x realtime and consecutive wakes
# each post a full MAX_POSTS_PER_WAKE back-to-back. Simulated: 18 comments
# inside 61 minutes, in four back-to-back bursts, with the old
# MAX_POSTS_PER_WAKE=4 and no rolling-hour bound. MAX_POSTS_PER_HOUR counts
# actual Posted_At timestamps within the trailing 60 minutes -- from the
# wake-start snapshot AND any posts this wake has already made -- so the cap
# holds regardless of how many wakes fire in that hour or how they interact
# with the catch-up anchor.
MAX_POSTS_PER_HOUR = 3

# Catch-up throughput [2026-08-03]: up to this many posts in a single wake,
# so a run of dropped GitHub Actions wakes can be recovered instead of
# permanently forfeiting slots. See the loop in run() and the anchor-clamp
# comment below for how this interacts with the daily cap and the schedule.
# Reduced 4 -> 2 [2026-08-04]: MAX_POSTS_PER_WAKE alone used to be the only
# per-wake bound, which is how a single wake could burst 4 posts in seconds.
# It no longer needs to carry that job (MAX_POSTS_PER_HOUR does), but a
# single wake still should not be ABLE to emit a 4-in-seconds burst on its
# own, so it stays a real (lower) ceiling rather than being removed.
#
# Raised 2 -> 3 [2026-08-06], and THIS MAKES THE CONSTANT INERT ON PURPOSE.
# Read that before changing it again:
#   - WHY. Measured 2026-08-06: actual output was ~15 posts/day against a
#     daily_post_cap of 25 that was never reached. GitHub delivers only ~8
#     in-window wakes/day (~22% of a 68-slot cron), and 7 of 8 wakes on
#     2026-08-05 stopped on "per-wake ceiling 2 reached". So THIS constant --
#     not the cap, not spacing, not supply -- was the binding constraint, and
#     8 x 3 = 24 is what reaches the cap.
#   - WHAT IT NOW DOES: NOTHING, BY ITSELF. decide() checks the per-wake
#     ceiling FIRST and the rolling-hour cap LAST, but when the trailing hour
#     starts empty both stop the wake on the same 3rd post. Any value >=
#     MAX_POSTS_PER_HOUR behaves identically, so raising this to 4 or 10 buys
#     exactly zero extra posts. **The real rate limit is now
#     MAX_POSTS_PER_HOUR alone.** If you want more throughput, that is the
#     constant to argue about -- and daily_post_cap on the Config tab is a
#     BLOCKED key requiring a deliberate human decision.
#   - WHAT IT COSTS: a single wake CAN now emit 3 posts back-to-back within
#     seconds; there is no sleep between posts inside a wake. Keeping a real
#     ceiling at 2 was specifically to prevent that shape, so this is a
#     deliberate reversal, not an oversight: 3-in-seconds was judged
#     acceptable where 4 was not. The account posting today is Brent's
#     TESTING account (see CLAUDE.md); if unipile_account_id ever moves to a
#     real one, re-decide this in the same breath as daily_post_cap.
MAX_POSTS_PER_WAKE = 3


def attributed_to(row: dict, account_id: str, fallback_account_id: str) -> bool:
    """The attribution proxy -- the heart of this stage. [2026-08-06]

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


def posted_today(
    rows: list[dict], now: datetime, account_id: str, fallback_account_id: str
) -> int:
    """Ported from poster._posted_today [2026-08-06], filtered to the rows
    attributed to `account_id` (see attributed_to) before counting."""
    today = now.date().isoformat()
    return sum(
        1
        for r in rows
        if attributed_to(r, account_id, fallback_account_id)
        and r["Posted_Status"].strip() == PS_POSTED
        and r["Posted_At"].startswith(today)
    )


def posted_in_last_hour(
    rows: list[dict],
    now: datetime,
    extra_stamps: list[datetime],
    account_id: str,
    fallback_account_id: str,
) -> int:
    """MAX_POSTS_PER_HOUR bound: count posts whose Posted_At falls within the
    trailing 60 minutes of `now`, filtered to `account_id`'s rows (see
    attributed_to). `rows` is the wake-start snapshot (posts from before this
    wake started); `extra_stamps` are the fresh per-post timestamps this wake
    has already made (rows is not refetched mid-wake, so those would
    otherwise be invisible to this count). Robust to a stray unparsable
    Posted_At (skipped, not counted, not raised).

    Ported from poster._posted_in_last_hour [2026-08-06]. `extra_stamps` is
    not itself filtered by account -- it always names posts made by the
    caller's own `account_id` in the current wake, by construction (this
    stage still posts as exactly one account per wake), so no attribution
    check is needed on that half."""
    cutoff = now - timedelta(minutes=60)
    count = 0
    for r in rows:
        if not attributed_to(r, account_id, fallback_account_id):
            continue
        if r["Posted_Status"].strip() != PS_POSTED or not r["Posted_At"]:
            continue
        try:
            ts = datetime.fromisoformat(r["Posted_At"])
        except ValueError:
            continue
        if ts.tzinfo is None:
            # Every real Posted_At written by run() is tz-aware ET (`now`
            # comes from now_et()). A naive value here is either legacy sheet
            # data or a test fixture -- treat it as ET rather than raising or
            # silently miscomparing offset-aware vs offset-naive datetimes.
            ts = ts.replace(tzinfo=ET)
        if ts >= cutoff:
            count += 1
    count += sum(1 for ts in extra_stamps if ts >= cutoff)
    return count


def consecutive_failures(rows: list[dict], account_id: str, fallback_account_id: str) -> int:
    """B2: count the trailing run of Failed: rows, most-recent-first, filtered
    to `account_id`'s rows (see attributed_to) before walking the streak.

    Ported from poster._consecutive_failures [2026-08-06].

    [2026-08-04] The failure path in run() used to write only Posted_Status,
    never Posted_At -- so every Failed: row's sort key was "", which sorts
    BEFORE every real timestamp. reversed() therefore started at the most
    recent SUCCESS (which has a real Posted_At), never matched the Failed:
    prefix, and broke immediately: this returned 0 whenever any successful
    post existed anywhere in the sheet, i.e. always, on a live queue. B2 could
    never trip. The failure path now writes a real Posted_At (see run()), so
    the primary sort key is chronological again. Queue_ID is kept as a
    fallback tiebreaker (not `or ""`) so rows that still have a blank
    Posted_At -- legacy rows written before this fix -- sort by insertion
    order relative to each other instead of all colliding on "".
    """
    account_rows = [r for r in rows if attributed_to(r, account_id, fallback_account_id)]
    attempted = [
        r for r in account_rows
        if r["Posted_Status"].strip() and r["Posted_Status"].strip() != PS_POSTING
    ]
    attempted.sort(key=lambda r: ((r["Posted_At"] or "").strip(), int(float(r["Queue_ID"]))))
    streak = 0
    for r in reversed(attempted):
        if r["Posted_Status"].startswith(PS_FAILED_PREFIX.strip(": ")) or r["Posted_Status"].startswith("Failed"):
            streak += 1
        else:
            break
    return streak


def npnb_key(account_id: str, fallback_account_id: str) -> str:
    """The Config key that stores an account's next_post_not_before.

    The fallback account deliberately keeps the BARE key
    ("next_post_not_before") so there is no migration and no stale
    duplicate: config.next_post_not_before keeps meaning exactly what it
    means today, and the live Config cell -- which currently holds a real
    in-flight schedule -- is not orphaned by this refactor. Any OTHER
    account gets a suffixed key ("next_post_not_before:{account_id}") so a
    future second account's schedule does not collide with the fallback
    account's."""
    if account_id == fallback_account_id:
        return "next_post_not_before"
    return f"next_post_not_before:{account_id}"


@dataclass(frozen=True)
class Allowed:
    """The decision is: post. Carries nothing -- there is nothing more to say
    than "go"."""


@dataclass(frozen=True)
class Blocked:
    """The decision is: do not post this account this wake, and here is
    which single gate stopped it (see decide()'s docstring for why only the
    first blocking gate is reported)."""
    reason: str


def decide(
    *,
    rows: list[dict],
    account_id: str,
    fallback_account_id: str,
    cap: int,
    now: datetime,
    npnb: datetime | None,
    posts_this_wake: int,
    posted_stamps: list[datetime],
) -> Allowed | Blocked:
    """The single pacing decision for one candidate post, replacing the four
    inline `if ...: break` checks that used to open poster.run()'s while
    loop. [2026-08-06]

    Checks in EXACTLY this order, returning the FIRST that blocks -- this
    order matches poster.run()'s former inline loop order exactly and must
    not be reordered:
    1. per-wake ceiling (MAX_POSTS_PER_WAKE)
    2. daily cap (posted_today + posts_this_wake >= cap)
    3. spacing (npnb > now)
    4. rolling hourly cap (MAX_POSTS_PER_HOUR) -- re-evaluated fresh before
       EVERY post, not just once at wake start, because it changes as this
       wake posts (posted_stamps grows each time this wake succeeds).
    """
    if posts_this_wake >= MAX_POSTS_PER_WAKE:
        return Blocked(f"per-wake ceiling {MAX_POSTS_PER_WAKE} reached")
    if posted_today(rows, now, account_id, fallback_account_id) + posts_this_wake >= cap:
        return Blocked(f"daily cap {cap} reached")
    if npnb is not None and npnb > now:
        return Blocked(f"spacing: next post not before {npnb.isoformat()}")
    if posted_in_last_hour(rows, now, posted_stamps, account_id, fallback_account_id) >= MAX_POSTS_PER_HOUR:
        return Blocked(f"rolling hourly cap {MAX_POSTS_PER_HOUR} reached")
    return Allowed()
