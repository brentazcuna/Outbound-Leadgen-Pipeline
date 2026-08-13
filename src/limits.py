"""Stage 7a' of the multi-account priority plan (build-order item 2): the
cap-RESOLUTION seam. [2026-08-14]

Today "how many posts / how fast may THIS account go" is answered by reading
four scattered sites: `config.Config.daily_post_cap` /
`weekend_post_cap` (the Config-wide defaults), `posting_account._parse_cap`
(blank cell -> None, "fall back to Config"), `poster._todays_cap` (the
weekend swap and the override-wins-else-fallback resolution), and
`pacing.MAX_POSTS_PER_HOUR` / `pacing.MAX_POSTS_PER_WAKE` (module constants
the Accounts tab cannot reach at all). This module collapses the RESOLUTION
of those four sites into one seam -- it does not move where any of the four
inputs live, only where the answer is computed.

AT PARITY, on purpose: this stage changes no behaviour anywhere.
`resolve_limits` reproduces `poster._todays_cap`'s exact weekend/override/
fallback logic for `daily_cap`, and reads `hourly_cap` / `max_per_wake`
straight off the `pacing` module's constants -- not hardcoded, so a later
change to those constants is still picked up here without editing this file.

Deliberately NOT done here (later stages, per
docs/multi_account_priority_plan_2026-08-12.md):
- `pacing.decide()` still takes a bare `cap` int and reads
  `MAX_POSTS_PER_HOUR` / `MAX_POSTS_PER_WAKE` directly -- wiring it to
  consume `EffectiveLimits` is stage 7c.
- No new sheet columns (Priority / Hourly_Cap / Max_Per_Wake /
  Ramp_Start_Date) -- that is 7b.
- No ramp logic -- that is 7f.

Import direction: this module imports FROM `pacing`, `config` and
`posting_account`. `pacing` must never import this module -- read the two
constants off the `pacing` module object at call time (`pacing.
MAX_POSTS_PER_HOUR`, not a bare imported name) so there is no risk of a
cycle if a later stage gives `pacing` a reason to reach back here."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from . import pacing
from .config import Config
from .posting_account import PostingAccount


@dataclass(frozen=True)
class EffectiveLimits:
    """The three numbers that together answer "how many posts / how fast may
    this account go", resolved for one account at one instant. Nothing here
    is consumed yet outside tests -- see this module's docstring for what
    still reads the four old sites directly."""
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

    `hourly_cap` / `max_per_wake`: today these are pipeline-wide constants,
    not per-account -- read off `pacing.MAX_POSTS_PER_HOUR` /
    `pacing.MAX_POSTS_PER_WAKE` at call time so a later change to either
    constant is picked up here without editing this function."""
    if now.weekday() >= 5:
        daily_cap = account.weekend_cap if account.weekend_cap is not None else cfg.weekend_post_cap
    else:
        daily_cap = account.daily_cap if account.daily_cap is not None else cfg.daily_post_cap
    return EffectiveLimits(
        daily_cap=daily_cap,
        hourly_cap=pacing.MAX_POSTS_PER_HOUR,
        max_per_wake=pacing.MAX_POSTS_PER_WAKE,
    )
