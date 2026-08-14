"""Stage 7a' of the multi-account priority plan (build-order item 2): the
cap-RESOLUTION seam. [2026-08-14, `hourly_cap`/`max_per_wake` rewired at
stage 7c]

Today "how many posts / how fast may THIS account go" is answered by reading
four scattered sites: `config.Config.daily_post_cap` /
`weekend_post_cap` (the Config-wide defaults), `posting_account._parse_cap`
(blank cell -> None, "fall back to Config"), `poster._todays_cap` (the
weekend swap and the override-wins-else-fallback resolution), and
`pacing.MAX_POSTS_PER_HOUR` / `pacing.MAX_POSTS_PER_WAKE` (module constants
the Accounts tab cannot reach at all). This module collapses the RESOLUTION
of those four sites into one seam -- it does not move where any of the four
inputs live, only where the answer is computed.

STAGE 7c CHANGED WHAT `hourly_cap` / `max_per_wake` READ. They used to be
`pacing.MAX_POSTS_PER_HOUR` / `pacing.MAX_POSTS_PER_WAKE` straight off the
module, with no per-account meaning. Now they follow the SAME shape as
`daily_cap` always has: the Accounts-tab override
(`account.hourly_cap` / `account.max_per_wake`) wins when set, else the
Config default (`cfg.default_hourly_cap` / `cfg.default_max_per_wake`).
AT PARITY when both are blank/absent: the Config defaults are `3`/`3`,
pinned equal to `pacing.MAX_POSTS_PER_HOUR`/`MAX_POSTS_PER_WAKE` by a test,
so a single blank account resolves to exactly today's numbers.

STAGE 7f [2026-08-14] ADDED THE RAMP. `daily_cap` is now further bounded by
`_ramp_allowance`, applied via an outer `min()` against the cap already
computed above -- see `resolve_limits`'s docstring for the exact formula and
`_ramp_allowance`'s docstring for the decision behind the None case.
`hourly_cap` / `max_per_wake` are NOT ramped; the ramp is a daily-volume
bound only.

Import direction: this module imports FROM `config` and `posting_account`
only -- the `pacing` import was dropped at stage 7c (this module no longer
reads pacing's constants; it reads `cfg` instead). `pacing` must never
import this module."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from .config import Config
from .posting_account import PostingAccount


def _ramp_allowance(ramp_start_date: date | None, today: date,
                     configured_cap: int, default_ramp_days: int) -> int:
    """How many posts a ramping account may make today, on its own -- the
    caller (`resolve_limits`) still wraps this in `min(daily_cap, ...)`, so
    this function only ever needs to get the ramp's own number right.

    `ramp_start_date is None` covers BOTH a blank `Ramp_Start_Date` cell and
    a malformed one -- `posting_account._parse_date` collapses both to
    `None` -- per an explicit operator decision (Brent, 2026-08-14): a
    malformed date is treated the SAME as blank, i.e. NO ramp, full cap.
    The tradeoff, stated rather than hidden: a typo in the cell silently
    DISABLES the ramp rather than blocking the account, so a mistyped date
    fails open to full-speed posting, not to the safe minimum. That is the
    documented decision, not an oversight -- do not "fix" it by trying to
    distinguish malformed from blank; there is nothing in `_parse_date`'s
    return value left to distinguish them with.

    A start date at or after today (`days_elapsed <= 0`, which also covers a
    FUTURE start date) means the ramp has not meaningfully begun.
    Exceptions default closed: that resolves to the MINIMUM allowance (1),
    never the full cap, clamped to `configured_cap` so an account configured
    to post nothing (cap 0) stays at 0 rather than being raised to 1.

    Once `default_ramp_days` have elapsed the ramp is complete and the full
    cap applies. In between, the allowance climbs LINEARLY from 1 to
    `configured_cap` over `default_ramp_days` days; `int()` floors rather
    than rounds, so the allowance is always at or below the exact linear
    point -- conservative, never generous."""
    if ramp_start_date is None:
        return configured_cap
    days_elapsed = (today - ramp_start_date).days
    if days_elapsed <= 0:
        return min(1, configured_cap)
    if days_elapsed >= default_ramp_days:
        return configured_cap
    return int(1 + (configured_cap - 1) * days_elapsed / default_ramp_days)


@dataclass(frozen=True)
class EffectiveLimits:
    """The three numbers that together answer "how many posts / how fast may
    this account go", resolved for one account at one instant. As of stage
    7c, `poster.run`'s per-candidate `pacing.decide()` call consumes all
    three; see this module's docstring for the resolution each field uses."""
    daily_cap: int
    hourly_cap: int
    max_per_wake: int


def resolve_limits(account: PostingAccount, cfg: Config, now: datetime) -> EffectiveLimits:
    """Resolve today's effective limits for `account`.

    `daily_cap`: reproduces `poster._todays_cap` EXACTLY -- on a weekend
    (`now.weekday() >= 5`), `account.weekend_cap` wins when set, else
    `cfg.weekend_post_cap`; on a weekday, `account.daily_cap` wins when set,
    else `cfg.daily_post_cap`. See `posting_account._parse_cap`'s docstring
    for why a blank cell is None, never 0.

    `hourly_cap` / `max_per_wake` [stage 7c]: the SAME override-wins-else-
    fallback shape as `daily_cap`, just with no weekend swap --
    `account.hourly_cap` wins when set, else `cfg.default_hourly_cap`; same
    for `account.max_per_wake` / `cfg.default_max_per_wake`. Reads `cfg`
    fresh at call time (not hardcoded), same reason as `daily_cap`. NOT
    ramped -- the ramp (below) is a daily-volume bound only.

    Ramp [stage 7f]: AFTER the weekend-swap/override/fallback `daily_cap`
    above is computed, it is further bounded by
    `min(daily_cap, _ramp_allowance(account.ramp_start_date, now.date(),
    daily_cap, cfg.default_ramp_days))`. The outer `min` is deliberate
    belt-and-suspenders -- the plan's formula is `effective =
    min(configured_cap, ramp_allowance(...))`, guaranteeing the ramp can
    only ever LOWER the cap, never raise an account above its configured
    value, as a safety bound even if `_ramp_allowance` had a bug. A blank
    (or malformed -- see `_ramp_allowance`) `Ramp_Start_Date` returns
    `configured_cap` unchanged, so every existing account (all of which have
    a blank cell) is INERT under this stage."""
    if now.weekday() >= 5:
        daily_cap = account.weekend_cap if account.weekend_cap is not None else cfg.weekend_post_cap
    else:
        daily_cap = account.daily_cap if account.daily_cap is not None else cfg.daily_post_cap
    daily_cap = min(daily_cap, _ramp_allowance(
        account.ramp_start_date, now.date(), daily_cap, cfg.default_ramp_days))
    hourly_cap = account.hourly_cap if account.hourly_cap is not None else cfg.default_hourly_cap
    max_per_wake = account.max_per_wake if account.max_per_wake is not None else cfg.default_max_per_wake
    return EffectiveLimits(
        daily_cap=daily_cap,
        hourly_cap=hourly_cap,
        max_per_wake=max_per_wake,
    )
