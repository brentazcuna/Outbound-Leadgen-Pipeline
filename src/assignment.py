"""Stage 5 of the multi-account posting plan: WHICH available account posts
this row. [2026-08-06]

Pure. NO I/O of any kind -- no sheets, no env, no clock, and deliberately no
imports of `.sheets`, `.config`, or `.unipile`: every value this module needs
(the row, the candidate accounts, each account's last-post time) is handed in
by the caller (src/poster.py), the same discipline src/pacing.py established
for Stage 4. That is what makes `pick_account`'s policy table-testable
without driving the whole poster.run() wake harness.

ONE POLICY, NOT A FRAMEWORK. `pick_account` is a single function implementing
one assignment rule: an explicit pin wins if available, otherwise
least-recently-posted wins. There is no `AssignmentPolicy` base class and no
registry -- one concrete policy is a hypothetical seam, not a real one. When a
second real policy exists (e.g. round-robin by weight, or a per-lead
preference), it can ask for that seam then; building it now against a single
implementation would be designing against a guess.

`last_post_at` MOVED OUT [2026-08-13], to ledger.AccountLedger.last_post_at.
It was one of five places that independently answered "what has this account
done" from raw rows, and answering that question is the Posting Ledger's job,
not this module's. What is left here is the only thing that was ever really
about ASSIGNMENT: given some available accounts and when each last posted,
which one takes this row. `pick_account` still receives `last_posts` as data,
so it stays pure and its policy stays table-testable -- the caller just
sources that dict from the Ledger now.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .core import ET
from .posting_account import PostingAccount


@dataclass(frozen=True)
class Unavailable:
    """The decision is: no account can take this row right now, and here is
    why. Carries a `reason` string in the same spirit as `pacing.Blocked` --
    one human-readable sentence, not a code the caller has to translate."""
    reason: str


# A very old, tz-aware sentinel for "this account has never posted," used only
# as a sort key placeholder -- never compared against a real Posted_At as a
# claim about history. ET-aware because every timestamp reaching this module
# is ET (the caller now sources them from ledger.AccountLedger.last_post_at,
# which coerces naive values to ET for exactly this reason), and comparing an
# aware datetime against a naive one raises TypeError; using datetime.min
# itself (naive) as the sentinel would do exactly that the first time it met
# a real timestamp in the same sort.
_NEVER_POSTED_SENTINEL = datetime.min.replace(tzinfo=ET)


def pick_account(
    row: dict,
    accounts: list[PostingAccount],
    *,
    last_posts: dict[str, datetime | None],
) -> PostingAccount | Unavailable:
    """Decide WHICH of `accounts` (already filtered by the caller to Enabled
    AND not pacing-blocked -- this function does not re-check either) posts
    `row`. [2026-08-06]

    Two rules, in this order:

    1. PINNED ROW WAITS, NEVER REASSIGNED. If row["Assigned_Account"] is
       non-blank, it names a human's stated INTENT about which account should
       post this specific comment. If that account is in `accounts`, it wins
       outright -- no least-recently-posted comparison, a pin is absolute.
       If that account is NOT in `accounts` (disabled, pacing-blocked, or
       simply absent from the roster for any reason), this function returns
       Unavailable rather than silently handing the row to a different
       account. Overriding a human's stated intent about WHO posts a comment
       is worse than delaying it by one wake: the row simply stays candidate
       next wake and posts once its assigned account is available again. A
       pin that is never honored is a bug to notice, not a preference to work
       around.

    2. OTHERWISE, LEAST-RECENTLY-POSTED WINS. An account that has never
       posted (last_posts.get(id) is None) sorts before every account with a
       real timestamp; among accounts that have posted, the oldest
       Posted_At goes first; ties (including two Nones) break on account_id
       for total determinism -- the same discipline
       `poster._select_fresh_target` uses for its Queue_ID tiebreak (see that
       function's docstring). This spreads posting volume across the roster
       instead of favoring whichever account sorts first for some incidental
       reason.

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

    def _sort_key(account: PostingAccount) -> tuple[bool, datetime, str]:
        ts = last_posts.get(account.account_id)
        has_posted = ts is not None
        # `has_posted=False` sorts before `True` (Python orders False < True),
        # so a never-posted account always sorts first regardless of what the
        # placeholder timestamp is -- the sentinel only has to be a legal,
        # comparable datetime, never a meaningful one.
        return (has_posted, ts if has_posted else _NEVER_POSTED_SENTINEL, account.account_id)

    return sorted(accounts, key=_sort_key)[0]
