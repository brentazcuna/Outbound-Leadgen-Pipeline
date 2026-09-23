"""Stage 5 of the multi-account posting plan: WHICH available account posts
this row. [2026-08-06, rule 2 REPLACED at stage 7d, 2026-08-14; rule 2 given a
ROUND-ROBIN TIER at stage 7g, 2026-09-23]

Pure. NO I/O of any kind -- no sheets, no env, no clock, and deliberately no
imports of `.sheets`, `.config`, or `.unipile`: every value this module needs
(the row, the candidate accounts, and now each candidate's last-post
timestamp) is handed in by the caller (src/poster.py), the same discipline
src/pacing.py established for Stage 4. That is what makes `pick_account`'s
policy table-testable without driving the whole poster.run() wake harness.

ONE POLICY, NOT A FRAMEWORK. `pick_account` is a single function implementing
one assignment rule: an explicit pin wins if available, otherwise lowest
`Priority` wins outright UNLESS more than one available account shares that
lowest `Priority`, in which case the tied accounts round-robin by
least-recently-posted. There is no `AssignmentPolicy` base class and no
registry -- one concrete policy is a hypothetical seam, not a real one.

RULE 2 HISTORY: least-recently-posted (spread) until stage 7d [2026-08-14],
then a strict priority waterfall (concentrate) with no round-robin tier at
all. Stage 7g [2026-09-23] combines both: the waterfall still governs WHICH
priority tier fills, but a tier with more than one account in it round-robins
internally instead of always picking the same tie-break winner. This is a
TWO-LAYER rule, not a reversion to spread-only or a return to
concentrate-only:

  - The lowest-priority account (Derek, `Priority=1` by sheet convention --
    this module has no hardcoded notion of "Derek", it only ever reads the
    `Priority` field) is a TIER OF ONE and so is still returned outright,
    unconditionally, exactly as the stage 7d waterfall did. Nothing changes
    for that account's behavior or its own cap.
  - Once that account is no longer in `accounts` (pacing dropped it -- most
    commonly because it hit its own `daily_cap`), the new minimum `Priority`
    among what remains is whatever the rest of the roster shares. If two or
    more accounts are tied there (the common case: every rotation account
    left with a BLANK `Priority` cell, which already sorts to the same
    `float("inf")` tier under the existing `None`-safe sort key -- no sheet
    edit required to form this tier), they ROUND-ROBIN by least-recently-
    posted rather than always resolving to the same alphabetically-first
    `account_id`.
  - Extensibility is a direct consequence of reusing `Priority` for tiering:
    enabling a NEW account with its `Priority` cell left blank (the
    documented default for "no override") automatically joins the existing
    round-robin tier next wake -- no code change, and no change to this
    module's decision table.

`last_post_at` is back, but scoped: it ONLY breaks ties within a tied
priority tier. It plays no part in which tier wins -- Priority still decides
that outright, exactly as stage 7d established. A caller that passes no
`last_post_at` (or omits an account's id from it) gets `None` for that
account, which sorts as "never posted" -- oldest, so it round-robins first --
and among an all-`None` tier, resolves the same deterministic
`account_id`-ascending order stage 7d already had. This is why every
stage-7d test still passes unchanged: the default behavior of the new
optional parameter reproduces the old behavior exactly.

Falling through tiers requires no separate "waiting queue": the caller
already filters `accounts` to Enabled AND not pacing-blocked before
`pick_account` ever sees them, so once the top-priority account hits its cap
it simply leaves that list next wake and the next tier (possibly several
tied accounts) becomes the new minimum automatically.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .posting_account import PostingAccount


@dataclass(frozen=True)
class Unavailable:
    """The decision is: no account can take this row right now, and here is
    why. Carries a `reason` string in the same spirit as `pacing.Blocked` --
    one human-readable sentence, not a code the caller has to translate."""
    reason: str


def pick_account(
    row: dict,
    accounts: list[PostingAccount],
    last_post_at: dict[str, datetime | None] | None = None,
) -> PostingAccount | Unavailable:
    """Decide WHICH of `accounts` (already filtered by the caller to Enabled
    AND not pacing-blocked -- this function does not re-check either) posts
    `row`. [2026-08-06; rule 2 replaced 2026-08-14 stage 7d; round-robin tier
    added 2026-09-23 stage 7g]

    `last_post_at` maps `account_id` -> that account's most recent post time
    (e.g. from `ledger.AccountLedger.last_post_at()`), or is omitted/partial;
    a missing entry means "never posted" for that account. It is used ONLY to
    order accounts tied at the lowest `Priority` -- see rule 2b below.

    Rules, in this order:

    1. PINNED ROW WAITS, NEVER REASSIGNED. If row["Assigned_Account"] is
       non-blank, it names a human's stated INTENT about which account should
       post this specific comment. If that account is in `accounts`, it wins
       outright -- no priority comparison, a pin is absolute. If that account
       is NOT in `accounts` (disabled, pacing-blocked, or simply absent from
       the roster for any reason), this function returns Unavailable rather
       than silently handing the row to a different account. Overriding a
       human's stated intent about WHO posts a comment is worse than
       delaying it by one wake: the row simply stays candidate next wake and
       posts once its assigned account is available again. A pin that is
       never honored is a bug to notice, not a preference to work around.

    2a. OTHERWISE, LOWEST PRIORITY WINS OUTRIGHT WHEN IT IS ALONE -- A
        WATERFALL, NOT A SPREAD, for the top tier. Every PostingAccount
        carries a `priority` (int, lower fills first, or None). A BLANK
        `priority` (None) SORTS LAST, always, below every account with a
        real integer: `_sort_key` maps None to `float("inf")` rather than
        comparing it against an integer directly. This matters because it is
        a safety property, not a convenience -- enabling a new account
        without ever touching its Priority cell must never let it
        accidentally outrank a deliberately-prioritized account (e.g. Derek
        at priority 1). When exactly one account holds the lowest `Priority`
        among `accounts`, it is returned unconditionally, the same as stage
        7d: this is what lets one identity (e.g. Derek) absorb all volume up
        to its own cap before anyone else is considered.

    2b. WHEN MORE THAN ONE ACCOUNT TIES AT THE LOWEST PRIORITY, THAT TIER
        ROUND-ROBINS BY LEAST-RECENTLY-POSTED instead of always resolving to
        the same account. This is the common shape once the sole top-tier
        account (Derek) is no longer in `accounts` for the wake: every other
        enabled account typically shares a blank `Priority` cell (the
        documented "no override" default), so they land in one tied tier and
        alternate here rather than one of them silently absorbing all
        remaining volume. Within the tied tier: the account with the OLDEST
        `last_post_at` goes next (an account with no entry in `last_post_at`
        -- i.e. it has never posted, or the caller has no history for it --
        is treated as infinitely old and goes first). Ties within the tier
        (equal or absent `last_post_at` on both sides) break on `account_id`
        for total determinism, the same discipline
        `poster._select_fresh_target` uses for its Queue_ID tiebreak (see
        that function's docstring). A caller that never passes
        `last_post_at` gets exactly stage 7d's old tie-break order back,
        since every account then reads as "never posted".

        At N=1 this rule is INERT: a single account is trivially the lowest
        priority in a list of one, whatever its Priority cell holds
        (including blank), so shipping this changes nothing until a second
        account is enabled.

    `accounts` empty -> Unavailable("no account is available to post"): there
    is nothing to assign to, independent of any pin.
    """
    if not accounts:
        return Unavailable("no account is available to post")

    assigned_id = (row.get("Assigned_Account") or "").strip()
    if assigned_id:
        for account in accounts:
            if account.account_id == assigned_id:
                return account
        return Unavailable(
            f"row pinned to account {assigned_id}, which is not available "
            "this wake"
        )

    def _priority_key(account: PostingAccount) -> float:
        return account.priority if account.priority is not None else float("inf")

    min_priority = min(_priority_key(account) for account in accounts)
    tier = [account for account in accounts if _priority_key(account) == min_priority]
    if len(tier) == 1:
        return tier[0]

    lpa = last_post_at or {}

    def _round_robin_key(account: PostingAccount):
        # (has_posted, stamp, account_id): the leading bool separates
        # never-posted accounts from posted ones, so `stamp` is only ever
        # compared against another real datetime, never against None --
        # Python's tuple comparison short-circuits on the first differing
        # element, so the mismatched shapes below are never compared past it.
        stamp = lpa.get(account.account_id)
        if stamp is None:
            return (False, account.account_id)
        return (True, stamp, account.account_id)

    return sorted(tier, key=_round_robin_key)[0]
