# Multi-account priority build — SHIPPED 2026-08-14

The build planned in `docs/multi_account_priority_plan_2026-08-12.md` (its
Stage 7, plus build-order items 1–2) is complete and on `master` at `4e18438`.
Suites **1704 / 78 / 25**, all floors met.

**This changed NOTHING about live posting behaviour.** Every stage was verified
inert at N=1 with blank cells — a single account with blank per-account cells
resolves to exactly the pre-build numbers. The build makes multi-account
posting *possible*; it does not turn it on. See "Not done" below.

## What shipped

| Stage | PR | What it does | Live effect on merge |
|---|---|---|---|
| Item 1 — Posting Ledger | (prior session) | cap counts a UNION of `Posted_Status` and posting evidence | closed the ET 08-08 overshoot |
| Item 2 — cap-resolution seam | #147 | `limits.resolve_limits(account, cfg, now) → EffectiveLimits` | none (parity) |
| 7a — live sheet widen | — (hand edit) | Accounts 7→11 cols; Config +3 rows | none |
| 7b — parse 4 columns | #148 | `Priority`, `Hourly_Cap`, `Max_Per_Wake`, `Ramp_Start_Date` | none |
| 7c — per-account pacing | #149 | `pacing.decide` reads per-account hourly/per-wake via the seam | none at N=1 |
| 7d — priority waterfall | #150 | `pick_account` rule 2: least-recently-posted → lowest-Priority-wins | none at N=1 |
| 7e — two-tier ordering | #151 | `_select_fresh_target`: urgent-first, then `Total` desc | **real** — ships alone; fresh-eyes reviewed |
| 7f — warm-up ramp | #152 | new account climbs 0→full over `default_ramp_days` | none (all blank `Ramp_Start_Date`) |

## Live sheet state after 7a (Run_Log row 54, TRIAGE 2026-08-14)

- **Accounts** tab is 11 columns: `…Notes, Priority, Hourly_Cap, Max_Per_Wake,
  Ramp_Start_Date`. The one account row (Brent testing acct) has H–K blank =
  intended defaults (fills last / inherit / inherit / no ramp).
- **Config** has three new keys: `default_hourly_cap=3`, `default_max_per_wake=3`,
  `default_ramp_days=14`. All three are **BLOCKED** (`FORBIDDEN_CONFIG_KEYS`),
  pinned by test.
- `urgency_days` is **not** on the sheet — it runs on its code default (7) unless
  an operator adds the row. It is deliberately **not** BLOCKED (it orders, it
  does not gate volume).

## What multi-account now buys (once enabled)

- Comments **concentrate** on the highest-priority account (lowest `Priority`),
  falling through to the next only as each caps out. Attribution for one
  identity + standby capacity — **not spread** (the 7d reversal).
- Per-account daily/weekend/hourly/per-wake caps, inheriting Config defaults
  when the cell is blank.
- A newly-enabled identity **ramps** 0→full over 14 days (min allowance 1 on
  day 0), instead of bursting to 25/day.
- Best-scoring rows post first, **except** anything within `urgency_days` (7) of
  expiry, which keeps absolute precedence — the expiry guarantee is intact.

## NOT done — enabling Derek is a separate, explicit decision

The build is inert until BOTH of these happen, and the plan is emphatic they
happen **in the same breath**, never as a side effect of the code:

1. **Add Derek's Accounts row** — `Account_ID`, `Display_Name`, `Enabled=TRUE`,
   and a considered `Priority` (1), `Daily_Cap`, and `Ramp_Start_Date` (today,
   so he ramps from day 0).
2. **Move `unipile_account_id`** off `rQIliTedRbOpg93c7373TA` (Brent's testing
   account) to Derek's real account id. CLAUDE.md names this the single
   highest-consequence cell in the sheet.

Both are live-state hand edits → go through the `breaker-triage` skill. With
two accounts enabled, per-account caps are **additive** (2×25 = 50/day) against
~15/day supply, so caps do not bind — supply still does. Multi-account raises
no volume; it changes *who* posts and *how attributed*.

## Two judgment calls made during the build

- **`urgency_days = 7`** (7e). A **proxy** for "this row will expire before the
  backlog drains." It does NOT model arrival rate or per-account caps — a fixed
  threshold standing in for a dynamic one. Chosen against a ~5.6-day backlog
  drain and deadlines running to 08-27. If drain slows or the deadline
  distribution tightens, 7 can become too narrow; a future session should
  **re-measure drain vs the deadline distribution**, not argue with the number.
  Tunable via a Config row without a deploy.
- **Malformed `Ramp_Start_Date` = no ramp (full cap)** (7f, Brent asked and
  confirmed 2026-08-14). `_parse_date` collapses blank and malformed to `None`,
  and this build treats both as "no ramp." **The tradeoff, stated not hidden: a
  typo in the ramp date fails OPEN to full-speed posting, not to the safe
  minimum.** Rejected alternative: reopen `_parse_date` to default a malformed
  cell closed. If the ramp ever matters for real exposure, revisit this.

## Where the reasoning lives

Per-stage rationale is in each PR (#147–#152) and the commit messages. The
plan doc (`docs/multi_account_priority_plan_2026-08-12.md`) is the spec; it is
now fully implemented — its "Build order" items 1–3 are all shipped.
