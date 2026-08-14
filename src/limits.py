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

Deliberately NOT done here (later stage, per
docs/multi_account_priority_plan_2026-08-12.md):
- No ramp logic -- that is 7f.

Import direction: this module imports FROM `config` and `posting_account`
only -- the `pacing` import was dropped at stage 7c (this module no longer
reads pacing's constants; it reads `cfg` instead). `pacing` must never
import this module."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .config import Config
from .posting_account import PostingAccount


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
    fresh at call time (not hardcoded), same reason as `daily_cap`."""
    if now.weekday() >= 5:
        daily_cap = account.weekend_cap if account.weekend_cap is not None else cfg.weekend_post_cap
    else:
        daily_cap = account.daily_cap if account.daily_cap is not None else cfg.daily_post_cap
    hourly_cap = account.hourly_cap if account.hourly_cap is not None else cfg.default_hourly_cap
    max_per_wake = account.max_per_wake if account.max_per_wake is not None else cfg.default_max_per_wake
    return EffectiveLimits(
        daily_cap=daily_cap,
        hourly_cap=hourly_cap,
        max_per_wake=max_per_wake,
    )
