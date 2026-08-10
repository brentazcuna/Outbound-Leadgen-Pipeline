"""One home for the ACTION tier ladder. [2026-08-06]

Before this module existed, the ladder was stated FOUR times and compared
ZERO times: the rubric's threshold table (prose), `_plain_tier` in
scoring.py, a bare `("Engage", "Usually Engage")` tuple in generation.py's
`read_eligible`, and that same tuple again in scoring.py's
`apply_weekly_cap`. That is the QID 116 drift mechanism (a rule restated
outside the four model-facing surfaces, with nothing to keep the copies in
sync) living inside code instead of prose. This module removes copies; it
does not add a surface -- nothing here is sent to a model, and
`check_surfaces()` in src/surface_preflight.py is unaffected by it.

Pure. NO I/O of any kind, and NO imports from other src/ modules -- no
sheets, no env, no clock, no network. Every value a caller needs is either a
constant here or a function of the `total` / `action` it is given.

WHAT THIS MODULE DELIBERATELY DOES NOT OWN
Two pieces of the ladder stay out of `plain_tier`, on purpose:

1. The Patch 34 tiebreaker rounding (the 43-44 / 62-63 zones round down
   "unless a factor score is clearly wrong").
2. The Patch 46 content-maximal promotion to Engage.

`plain_tier` answers a narrower question only: what tier does this Total
plainly belong to, with no tiebreaker and no promotion applied. (This is the
same reasoning `_plain_tier`'s docstring carried in scoring.py before the
move; it is not new.)

**CORRECTED 2026-08-11 — these two are NOT the same kind of thing, and this
docstring used to say they were.** It read: "Both are model judgment about a
specific post, not a table lookup." That is true of (1), whose "unless a
factor score is clearly wrong" clause needs a reader. It is FALSE of (2):
Patch 46 is a conjunction of three equalities over values already present in
the scoring output. **Measured** by stability sweep 31438246567 — a row
returned F1=4 F2=20 F3=10 F4=20 F5=8 / Total 62 / ICP_Unverified=No on all
ten runs at fixed configuration and still split Engage:7 / Usually Engage:3.
Calling a mechanical rule "judgment" is what left it with the model long
enough to be got wrong 30% of the time.

So (2) is now ENFORCED IN CODE — in `scoring._verify_scores`, beside Patch 41
and Patch 30, not here. This module carries only its CONSTANTS
(`CONTENT_MAXIMAL_ZONE`, `CONTENT_MAXIMAL_FACTORS`); `plain_tier` still
implements neither piece, so its contract is unchanged. That is not a fifth
surface: code enforcing a rubric rule is established practice here (Patches
18, 29, 30, 41, 50 all do it), and `check_surfaces()` is untouched.

A STATED PROXY
`is_eligible` is the whole comment-supply gate -- the only place "does this
row make a comment" gets decided. Four ACTION labels exist (Skip, Monitor,
Usually Engage, Engage) but they collapse to two outcomes: eligible or not.
Monitor generates no comment, exactly like Skip -- so the four-label ladder
encodes a distinction (Skip vs Monitor) that has zero downstream consequence
today. That distinction may matter for review or reporting; it does not
matter for supply.

THE 43/44 NOTE
The 43-44 half of TIEBREAKER_ZONES is INERT for the band-mismatch guard in
scoring.py, by construction: at Total 43 or 44, `plain_tier` returns
"Monitor", and the guard only fires when the given ACTION ranks BELOW
`plain_tier(total)` -- a Monitor label is never below "Monitor", so the rank
comparison short-circuits before the zone check is even read. The 62-63 half
does real work (it is what keeps a legitimately-rounded 62/63 Usually Engage
from being "corrected" to Engage). This was established by mutation testing
on 2026-08-06: two tests asserting 43/44 zone behaviour were written and then
removed the same day because both passed with the zone check deleted for
those two values -- they discriminated nothing. Do not let someone "restore
coverage" there without first finding a mutation it actually catches.
"""
from __future__ import annotations

# Threshold table lower bounds (rubrics/HuddleUp_Claude_Scoring_Prompt_v7_patched55.md).
ENGAGE_MIN = 64
USUALLY_ENGAGE_MIN = 45
# Lowest Total the threshold table maps to Monitor rather than Skip.
MIN_NON_SKIP_TOTAL = 24

# The only Totals Patch 34 permits rounding within (43-44, 62-63). Named here
# so the boundary is greppable instead of living as two bare literals inside
# a band-mismatch guard. See "THE 43/44 NOTE" above for why the 43-44 half is
# inert at the one call site that reads this today.
TIEBREAKER_ZONES = frozenset({43, 44, 62, 63})

# PATCH 46's content-maximal exception, as data. Scoped to the 62-63 zone ONLY
# (the rubric says so explicitly: "This exception does NOT apply in the 43-44
# zone"), and defined by an exact conjunction over three factor scores.
#
# This is the half of the tiebreaker that is NOT model judgment. Patch 16's
# rounding carries "unless one factor score is clearly wrong", which needs a
# reader; Patch 46 is three equalities over values already in the output
# object. `plain_tier` deliberately implements neither -- see its docstring --
# and that stays true: these constants exist for the guard in
# scoring._verify_scores, which is where rule enforcement lives (Patch 41,
# Patch 30, the invalid-Skip and band-mismatch invariants are all there).
CONTENT_MAXIMAL_ZONE = frozenset({62, 63})
CONTENT_MAXIMAL_FACTORS = {"F2": 20, "F3": 10, "F4": 20}

# Ordinal rank of each ACTION, low to high. Public: callers doing rank
# comparisons (e.g. the band-mismatch guard) need membership tests
# (`action in RANK`) as well as ordering, so this cannot be private.
RANK = {"Skip": 0, "Monitor": 1, "Usually Engage": 2, "Engage": 3}

# THE comment-supply gate. See "A STATED PROXY" above.
ELIGIBLE_ACTIONS = frozenset({"Engage", "Usually Engage"})


def plain_tier(total: int) -> str:
    """The threshold table's mapping, with NO tiebreaker and NO Patch 46
    promotion applied. Those two are deliberately absent, for two DIFFERENT
    reasons (see the module docstring's 2026-08-11 correction): the 43-44 /
    62-63 rounding is model judgment — it rounds down "unless a factor score
    is clearly wrong" — while Patch 46's content-maximal promotion is purely
    mechanical and is enforced in `scoring._verify_scores`, which is where
    rule enforcement lives. Neither belongs in a threshold lookup. This
    function exists
    only to answer a much narrower question -- what tier does this Total
    plainly belong to -- and serves two callers in scoring.py: the
    invalid-Skip guard and the band-mismatch guard."""
    if total >= ENGAGE_MIN:
        return "Engage"
    if total >= USUALLY_ENGAGE_MIN:
        return "Usually Engage"
    if total >= MIN_NON_SKIP_TOTAL:
        return "Monitor"
    return "Skip"


def is_eligible(action: str) -> bool:
    """True iff `action` makes a comment. THE comment-supply gate -- see
    "A STATED PROXY" above."""
    return action in ELIGIBLE_ACTIONS
