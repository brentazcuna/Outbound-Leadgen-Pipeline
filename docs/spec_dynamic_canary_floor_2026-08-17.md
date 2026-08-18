# Spec — dynamic (self-calibrating) post floor for `poster_canary.py`

Issue: #232 (poster canary below floor). Date: 2026-08-17.

## Problem

`poster_canary.py` alerts when trailing-24h posts fall under a **static**
`MIN_POSTS = 5`. That floor was sized to the 15-25/day rate observed
2026-08-04..06, during the one-time drain of the approved backlog. Since
2026-08-11 the backlog is gone and throughput has settled to the
supply-bound steady state the architecture review predicted (~11/day
eligible; delivered 7-10/day). Measured by `discrepancy-census` on
2026-08-17 (14:09 UTC):

    08-07 25 | 08-08 28 | 08-09 25 | 08-10 25   <- backlog drain
    08-11 10 | 08-12  9 | 08-13  7 | 08-14  8 | 08-15 9 | 08-16 5 | 08-17 4*

At ~8/day, and because posts cluster in the 08:00-10:00 ET morning, a
trailing-24h read taken mid-morning captures only the current day's partial
morning cluster (the prior day's cluster has just fallen out of the window).
On 2026-08-17 that was 4, under the floor of 5, and the canary opened #232 on
a fully healthy pipeline: no breaker, both accounts posting (incl. Derek at
09:01), 0 census discrepancies. The code comment at `poster_canary.py:62-65`
predicted exactly this staleness.

## Goal

Replace the static post floor with a floor that **tracks recent actual
throughput**, so it never goes stale as supply changes, while preserving the
canary's real job: catching a *stoppage*, not policing a slow day.

Out of scope: the dispatcher-liveness half (floor 20) — a different signal
(Worker death), not stale. The gradual supply decline itself (a
generation/P59 concern for rubric-patcher).

## Design

Dynamic post floor, computed each run from the same queue read the canary
already does:

    floor = max(ABS_MIN, round(FRACTION * median(recent_complete_days)))

- `recent_complete_days` = posted counts bucketed by **ET day**, for the most
  recent `POST_LOOKBACK_DAYS` (7) ET days strictly before today (today is
  partial and excluded).
- `median`, not mean: robust to the 08-08 overshoot (28) and the backlog
  spike (25s) that still sit in a 7-day window.
- `FRACTION = 0.25`: a quarter of a typical day. Chosen so a mid-morning
  trailing-24h partial (which can be as low as ~half a day, or ~a quarter if
  the canary fires right at window open) clears comfortably, while a true
  stoppage (→ 0/1) still falls under it. Mirrors the module's existing
  "floor well below expected, not a target" posture.
- `ABS_MIN = 1`: the floor is never 0, so the check is never inert; a genuine
  stoppage (0 posts) always alerts.
- Fallback: if fewer than `POST_MIN_BASELINE_DAYS` (3) complete days of data
  exist (cold start / brand-new deploy), use static `POST_FLOOR_FALLBACK`
  (3). The live pipeline has months of history; this only guards tests and
  first-deploy.
- Escape hatch: if `CANARY_MIN_POSTS` is set in the env, it overrides to a
  static floor. Preserves "a threshold change never needs a code edit" and
  gives an operator a manual pin if ever needed.

All knobs overrideable from the workflow env.

### Worked example (2026-08-17)

median(08-10..08-16 = 25,10,9,7,8,9,5) = 9 → round(0.25*9) = 2. Today's
trailing-24h = 4 >= 2: **no alert.** A day that truly dropped to 0-1 against
the same baseline: **alerts.**

## Stated proxy (per CLAUDE.md "state a proxy as a proxy")

A floor derived from recent throughput **lowers itself if throughput declines
gradually**, so this canary will NOT fire on a slow multi-week supply erosion
— by design. It approximates "did posting essentially stop", not "is supply
as high as we'd like". A gradual decline is a supply/generation signal
(eligible ~11/day; the known-unfixed P59 family-allowance ratchet) and
belongs to rubric-patcher, not to an absence-canary.

## Rejected alternatives

1. **Just lower the static floor (5 → 3).** Buys a few weeks, then goes stale
   again the same way — the whole defect is a hardcoded number that doesn't
   track supply. Rejected: does not satisfy "never does this again."
2. **Switch the post signal to per-ET-day instead of trailing-24h.** Kills
   the window artifact but breaks the docstring's load-bearing property: the
   canary fires from two schedulers (Cloudflare daily + GitHub hourly), and a
   trailing window gives the same answer whenever it runs. A per-day count
   depends on when in the day it fires. Rejected: trades one artifact for
   another and contradicts a documented invariant. The dynamic low floor
   neutralizes the artifact without touching the window.
3. **Widen the post window to 48h.** Removes clustering sensitivity but slows
   stoppage detection to ~40h — too slow for an hourly canary whose job is to
   notice today. Rejected.

## Tests (mutation-verified, `tests_logic.py` canary block)

- `_daily_posts` buckets Posted rows by ET day; ignores non-Posted and
  ragged rows (same guarantees as `_posts_since`).
- `_dynamic_post_floor`: median math; `round`; `ABS_MIN` clamp; fallback when
  < 3 days; `CANARY_MIN_POSTS` env override wins.
- Replace the now-obsolete `MIN_POSTS < 11` invariant with: the dynamic floor
  is always < its own baseline median (a normal day cannot trip it) and
  always >= ABS_MIN (never inert).
- `main()` end-to-end: the 2026-08-17 scenario (baseline ~9, trailing 4) does
  NOT alert; a stoppage (0) against the same baseline DOES.

## Also in this change set (from the triage)

- Close #232 with a one-line "supply-bound steady state, not an incident;
  fixed by dynamic floor" note.
- Append a `Cycle_Status = TRIAGE` row to Run_Log recording the
  investigation and that no pipeline state was edited.
