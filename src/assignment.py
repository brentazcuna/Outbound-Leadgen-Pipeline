"""Stage 5 of the multi-account posting plan: WHICH available account posts
this row. [2026-08-06, rule 2 REPLACED at stage 7d, 2026-08-14]

Pure. NO I/O of any kind -- no sheets, no env, no clock, and deliberately no
imports of `.sheets`, `.config`, or `.unipile`: every value this module needs
(the row, the candidate accounts) is handed in by the caller (src/poster.py),
the same discipline src/pacing.py established for Stage 4. That is what makes
`pick_account`'s policy table-testable without driving the whole poster.run()
wake harness.

ONE POLICY, NOT A FRAMEWORK. `pick_account` is a single function implementing
one assignment rule: an explicit pin wins if available, otherwise lowest
`Priority` wins (a PRIORITY WATERFALL, not a spread). There is no
`AssignmentPolicy` base class and no registry -- one concrete policy is a
hypothetical seam, not a real one. When a second real policy exists (e.g.
round-robin by weight, or a per-lead preference), it can ask for that seam
then; building it now against a single implementation would be designing
against a guess.

RULE 2 WAS LEAST-RECENTLY-POSTED UNTIL STAGE 7D [2026-08-14]; IT IS NOW A
PRIORITY WATERFALL, AND THE DIRECTION IS DELIBERATELY REVERSED, NOT REFINED.
The old rule spread volume across the roster on purpose ("favoring whichever
account sorts first for some incidental reason" was exactly what it avoided).
The new rule does the opposite on purpose: it CONCENTRATES volume on the
single highest-priority available account until that account becomes
unavailable (disabled, or pacing-blocked by its own cap), and only then falls
through to the next-lowest-Priority account -- see
docs/multi_account_priority_plan_2026-08-12.md, "The reversal, stated
plainly". This buys attribution for one real identity (Derek, priority 1)
plus standby capacity in the rest of the roster; it no longer buys spread.
`last_post_at` (now `ledger.AccountLedger.last_post_at`) plays no part in
assignment any more -- the waterfall does not need it because it never picks
between two accounts based on history, only on the declared `Priority`
field.

Falling through requires no separate "waiting queue": the caller already
filters `accounts` to Enabled AND not pacing-blocked before `pick_account`
ever sees them, so once the top-priority account hits its cap it simply
leaves that list next wake and the next-lowest-Priority account becomes the
new minimum automatically.
"""
from __future__ import annotations

from dataclasses import dataclass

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
) -> PostingAccount | Unavailable:
    """Decide WHICH of `accounts` (already filtered by the caller to Enabled
    AND not pacing-blocked -- this function does not re-check either) posts
    `row`. [2026-08-06; rule 2 replaced 2026-08-14, stage 7d]

    Two rules, in this order:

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

    2. OTHERWISE, LOWEST PRIORITY WINS -- A WATERFALL, NOT A SPREAD. Every
       PostingAccount carries a `priority` (int, lower fills first, or None).
       A BLANK `priority` (None) SORTS LAST, always, below every account with
       a real integer: `_sort_key` maps None to `float("inf")` rather than
       comparing it against an integer directly. This matters because it is
       a safety property, not a convenience -- enabling a new account without
       ever touching its Priority cell must never let it accidentally
       outrank a deliberately-prioritized account (e.g. Derek at priority 1).
       Ties -- equal integer priority, or two blank ones -- break on
       `account_id` for total determinism, the same discipline
       `poster._select_fresh_target` uses for its Queue_ID tiebreak (see that
       function's docstring).

       At N=1 this rule is INERT: a single account is trivially the lowest
       priority in a list of one, whatever its Priority cell holds (including
       blank), so shipping this changes nothing until a second account is
       enabled.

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

    def _sort_key(account: PostingAccount) -> tuple[float, str]:
        priority = account.priority if account.priority is not None else float("inf")
        return (priority, account.account_id)

    return sorted(accounts, key=_sort_key)[0]
