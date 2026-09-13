"""The roster of accounts THIS PIPELINE POSTS FROM -- parsing and lookup only.

Stage 1 scaffolding [2026-08-05]: additive only. Nothing in the pipeline
reads this module yet; no runtime behavior changes because of it. It exists
so a later stage can wire multi-account posting on top of a schema and a
pure parser that are already tested, instead of building both under
deadline pressure at the same time as the wiring.

DO NOT CONFUSE THIS WITH src/author_profile.py. AuthorProfile describes the
LEAD -- the person whose post we are considering commenting on. PostingAccount
describes US -- the account a generated comment would post FROM. Both
modules use the word "author" somewhere in their vocabulary (LinkedIn's own
API calls the post's author "author"), but they are opposite ends of the
same comment: one is who we are commenting AT, the other is who we are
commenting AS. Mixing them up is exactly the kind of two-surfaces-drift this
repo's CLAUDE.md warns about elsewhere; there is no third module reconciling
them, so getting the fields into the wrong dataclass would go uncaught by
anything mechanical.

NO NETWORK ANYWHERE IN THIS MODULE except `load_roster`'s one call to
sheets.get_values. Reconciling this roster against Unipile's LIVE account
list (does Account_ID's Public_Identifier actually match what Unipile has
on file, is the credential still connected) is explicitly NOT this module's
job -- that belongs with check_account_health.py, which already holds the
Unipile credentials and the live-lookup pattern. This module only ever
trusts what the sheet says about itself.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .core import ACCOUNTS, ACCOUNTS_COLUMNS
from . import sheets


@dataclass(frozen=True)
class PostingAccount:
    """One row of the Accounts tab, typed. `daily_cap` / `weekend_cap` are
    `None` when the sheet cell is blank, meaning "no override, fall back to
    the Config value" -- see `parse_roster` for why that is never collapsed
    to 0.

    The four fields below are stage 7b [2026-08-14]: parsed here, but not
    yet consumed anywhere in the pipeline (that wiring is stages 7c/7d/7f --
    see docs/multi_account_priority_plan_2026-08-12.md). Each defaults to
    `None` so the many existing positional `PostingAccount(...)` call sites
    keep compiling unchanged, and `None` is also each field's correct
    "no override" meaning:
      - priority: `None` == "fills last" (lowest Priority is filled first)
      - hourly_cap: `None` == inherit `default_hourly_cap`
      - max_per_wake: `None` == inherit `default_max_per_wake`
      - ramp_start_date: `None` == "no ramp" -- the account posts at its
        full cap immediately
    """
    account_id: str
    display_name: str
    public_identifier: str
    enabled: bool
    daily_cap: int | None
    weekend_cap: int | None
    priority: int | None = None
    hourly_cap: int | None = None
    max_per_wake: int | None = None
    ramp_start_date: date | None = None
    # Per-account CONNECTION-invite cap (Accounts tab col L, 2026-09-12), consumed
    # by auto_connect -- NOT the poster. `None` == blank cell == "no override,
    # fall back to the connector's global default (DAILY_INVITE_CAP)". Never
    # collapsed to 0 (see _parse_cap): 0 would be a real "no invites" setting.
    connect_daily_cap: int | None = None
    # Per-account REPLY cap (Accounts tab col M, 2026-09-13), consumed by
    # auto_reply -- NOT the poster, NOT the connector. `None` == blank cell ==
    # "no override, fall back to the reply lane's global default
    # (REPLY_DAILY_CAP)". Never collapsed to 0 (see _parse_cap): 0 would be a
    # real "no replies today" setting.
    reply_daily_cap: int | None = None


def _parse_enabled(raw: str) -> bool:
    """`Enabled` defaults CLOSED: a blank or missing cell means NOT enabled,
    and only the exact string "TRUE" (case-insensitive, whitespace-stripped)
    turns it on -- "yes", "1", "y" and an empty cell all read as False.

    This is the OPPOSITE direction from config.py's generation_enabled /
    verifier_enabled, and deliberately so. Those default OPEN (absence =
    enabled) because a missing Config row must not silently stop a pipeline
    that is otherwise healthy -- a gap there fails loud in the wrong
    direction if defaulted closed (see config.py's generation_enabled
    docstring). An account row is the mirror image: a half-filled row here
    (someone pasted an Account_ID and a Display_Name and has not gotten to
    the rest yet) must NOT silently start posting comments as a real person
    just because nothing said "no". "Exceptions default closed" (CLAUDE.md) --
    the exception here is "this account may post", and it only fires on
    explicit evidence."""
    return raw.strip().upper() == "TRUE"


def _parse_cap(raw: str) -> int | None:
    """Blank/missing -> None ("no override -- fall back to the Config cap").
    NEVER collapsed to 0: 0 is a real, different setting ("this account may
    post nothing today"), and treating an unset cell the same as a
    deliberate 0 would silently zero out every account whose operator
    simply hasn't filled in a per-account cap yet.

    Tolerates the same numeric-formatted-string shape src/config.py already
    tolerates from this sheet (e.g. Google Sheets handing back "25.0" for a
    cell typed as 25) via the same int(float(...)) call
    (src/config.py:78, daily_post_cap). Anything that call can't parse --
    garbage text, or a ValueError/TypeError out of int(float(...)) -- also
    becomes None rather than raising: a malformed cap cell should fall back
    to the Config default, not take down roster parsing for every other
    account row."""
    raw = raw.strip()
    if not raw:
        return None
    try:
        return int(float(raw))
    except (ValueError, TypeError):
        return None


def _parse_date(raw: str) -> date | None:
    """Blank/missing -> None ("no ramp -- the account posts at its full cap
    immediately", see PostingAccount.ramp_start_date). Same fallback
    rationale as `_parse_cap`: a malformed cell should not take down roster
    parsing for every other account row, so anything that is not a clean
    ISO `YYYY-MM-DD` string -- garbage text, or a ValueError out of
    date.fromisoformat -- also becomes None rather than raising.

    DEFERRED DECISION for stage 7f (which will actually CONSUME this
    field): falling back to None here means a malformed/absent
    Ramp_Start_Date is indistinguishable from a deliberate "no ramp", and
    "no ramp" is the FULL-CAP branch -- the permissive one. CLAUDE.md's
    "exceptions default closed" principle would argue a ramp exception
    should default to the SAFE (ramped/restricted) branch on ambiguous
    input, not the permissive one. This function does not make that call;
    it only parses the cell. 7f must decide how to treat a malformed cell
    distinctly from a genuinely blank one, if that distinction turns out to
    matter."""
    raw = raw.strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def parse_roster(values: list[list[str]]) -> list[PostingAccount]:
    """PURE: raw Accounts-tab rows (as sheets.get_values returns them, i.e.
    below the header, ragged-width) -> a list of PostingAccount. Every
    interpretation rule for this tab lives here; load_roster is I/O only and
    has no logic of its own to drift out of step with this function.

    Row handling:
      - a row shorter than ACCOUNTS_COLUMNS is padded with "" the same way
        core.rows_to_dicts pads every other tab's ragged rows, so a
        trailing-column omission (common in Sheets) never raises IndexError;
      - a blank/whitespace-only Account_ID SKIPS the row silently -- trailing
        blank rows are a normal shape for this sheet, not an error;
      - a DUPLICATE Account_ID (exact match after stripping whitespace,
        case-sensitive) across two rows raises RuntimeError. Two rows
        claiming the same account id is unresolvable ambiguity about where a
        comment would post from, and this pipeline's doctrine is never to
        post on an unverifiable premise -- silently picking one of the two
        (first-wins or last-wins) would hide a sheet-editing mistake instead
        of surfacing it.
    """
    accounts: list[PostingAccount] = []
    seen_ids: set[str] = set()
    width = len(ACCOUNTS_COLUMNS)
    for row in values:
        padded = list(row) + [""] * (width - len(row))
        record = dict(zip(ACCOUNTS_COLUMNS, padded))

        account_id = record["Account_ID"].strip()
        if not account_id:
            continue
        if account_id in seen_ids:
            raise RuntimeError(
                f"Accounts tab has a duplicate Account_ID {account_id!r} -- "
                "two rows claiming one posting account is unresolvable "
                "ambiguity about where a comment would post from, and this "
                "pipeline never posts on an unverifiable premise."
            )
        seen_ids.add(account_id)

        accounts.append(PostingAccount(
            account_id=account_id,
            display_name=record["Display_Name"].strip(),
            public_identifier=record["Public_Identifier"].strip(),
            enabled=_parse_enabled(record["Enabled"]),
            daily_cap=_parse_cap(record["Daily_Cap"]),
            weekend_cap=_parse_cap(record["Weekend_Cap"]),
            priority=_parse_cap(record["Priority"]),
            hourly_cap=_parse_cap(record["Hourly_Cap"]),
            max_per_wake=_parse_cap(record["Max_Per_Wake"]),
            ramp_start_date=_parse_date(record["Ramp_Start_Date"]),
            connect_daily_cap=_parse_cap(record["Connect_Daily_Cap"]),
            reply_daily_cap=_parse_cap(record["Reply_Daily_Cap"]),
        ))
    return accounts


def load_roster() -> list[PostingAccount]:
    """The only I/O in this module -- kept to two lines on purpose, so there
    is no logic here that parse_roster's tests don't already cover."""
    values = sheets.get_values(ACCOUNTS.all())
    return parse_roster(values)


def resolve(roster: list[PostingAccount], account_id: str) -> PostingAccount | None:
    """Look up one account by id. None on a miss -- the caller decides what
    "unknown account" means for its own purposes; this function does not
    guess."""
    for account in roster:
        if account.account_id == account_id:
            return account
    return None


def enabled_accounts(roster: list[PostingAccount]) -> list[PostingAccount]:
    """The subset of the roster this pipeline is allowed to post as right
    now, in roster order."""
    return [account for account in roster if account.enabled]
