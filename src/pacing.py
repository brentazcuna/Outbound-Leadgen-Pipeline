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

# No .core imports remain: every constant this module used (ET,
# PS_POSTED, PS_POSTING, PS_FAILED_PREFIX) belonged to the counters that
# moved to src/ledger.py at stage 2. What is left here is pacing policy,
# which reads no sheet values at all.

# STAGE 2 [2026-08-13]: posted_today, posted_in_last_hour,
# consecutive_failures and attributed_to are GONE from this module. They live
# on src/ledger.py's AccountLedger now, as posted_today / posted_since /
# failure_streak, and decide() below takes one of those instead of raw rows.
#
# DELETED RATHER THAN LEFT AS WRAPPERS, on purpose. A wrapper would keep a
# second way to answer "what has this account done" reachable by name, which
# is the exact condition that let five sites drift apart and made the
# 2026-08-08 cap overshoot possible. There is one counter per question now.
#
# What stays here is what is genuinely about PACING and not about history:
# the three ceilings below, npnb_key, and decide()'s ordering of the gates.
from .ledger import AccountLedger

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
    ledger: AccountLedger,
    cap: int,
    hourly_cap: int,
    max_per_wake: int,
    now: datetime,
    npnb: datetime | None,
) -> Allowed | Blocked:
    """The single pacing decision for one candidate post, replacing the four
    inline `if ...: break` checks that used to open poster.run()'s while
    loop. [2026-08-06; takes an AccountLedger since 2026-08-13]

    `hourly_cap` / `max_per_wake` [stage 7c, 2026-08-14]: passed in by the
    caller, which resolves them per-account via `limits.resolve_limits` (an
    Accounts-tab override, else the Config `default_hourly_cap` /
    `default_max_per_wake`). NO DEFAULTS HERE ON PURPOSE -- every caller must
    say explicitly what it means, rather than silently inheriting the module
    constants below by omission. Those module constants remain the CANONICAL
    CODE DEFAULT (pinned equal to `Config.default_hourly_cap` /
    `default_max_per_wake` by a parity test) and are still read directly by
    the global cross-account bound in poster.run -- see that call site's
    comment for why that one stays a bare module constant.

    Checks in EXACTLY this order, returning the FIRST that blocks -- this
    order matches poster.run()'s former inline loop order exactly and must
    not be reordered:
    1. per-wake ceiling (`max_per_wake`)
    2. daily cap
    3. spacing (npnb > now)
    4. rolling hourly cap (`hourly_cap`) -- re-evaluated fresh before
       EVERY post, not just once at wake start, because it changes as this
       wake posts (the Ledger's recorded stamps grow each time this wake
       succeeds).

    NO `+ posts_this_wake` ON THE DAILY CAP ANY MORE, AND THAT IS THE EASY
    MISTAKE HERE. This function used to read
    `posted_today(rows, ...) + posts_this_wake >= cap`, because the wake-start
    snapshot could not see the wake's own posts. Ledger.record() folds them in,
    so ledger.posted_today(now) ALREADY includes them; adding posts_this_wake
    back would count every post of this wake twice and bind the cap early.

    WHAT THIS BUYS, beyond tidiness: the counts behind gates 2 and 4 are now
    derived from EVIDENCE (a Posted_Comment_ID), not from the Posted_Status
    cell alone. On ET 2026-08-08 an external writer overwrote that cell on
    three already-posted rows, the count fell by three, and 28 comments posted
    against a cap of 25. The gate below was correct then and is unchanged now
    -- see src/ledger.py for why the fix belongs in the input.
    """
    if ledger.posts_this_wake() >= max_per_wake:
        return Blocked(f"per-wake ceiling {max_per_wake} reached")
    if ledger.posted_today(now) >= cap:
        return Blocked(f"daily cap {cap} reached")
    if npnb is not None and npnb > now:
        return Blocked(f"spacing: next post not before {npnb.isoformat()}")
    if ledger.posted_since(now - timedelta(minutes=60)) >= hourly_cap:
        return Blocked(f"rolling hourly cap {hourly_cap} reached")
    return Allowed()
