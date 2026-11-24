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

# Threshold table lower bounds (rubrics/HuddleUp_Claude_Scoring_Prompt_v7_patched59.md).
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


# ===========================================================================
# V2 MULTI-TOPIC RUBRIC (3 factors / 100) -- qualification gates [ticket #294]
# ===========================================================================
# A SECOND, PARALLEL ladder, NOT a replacement for the V1 one above. The V1
# constants are on the literacy /80 scale (F1/20+F2/20+F3/10+F4/20+F5/10, with
# Total thresholds 64/45/24). These V2 constants are on the multi-topic /100
# scale (F1/45 + F2/35 + F3/20). Ported from the finalized "V2 multi-topic
# Scoring Rubric Cheat Sheet" tab (sheetId 1519081656); the rubric FILE (#295)
# is the runtime authority those numbers must agree with.
#
# THE SCALE TRAP IS THE WHOLE POINT: do NOT reach for 45 / 64 / 24 here. Those
# are V1 /80 numbers and mean nothing on this scale. `V2_ICP_F1_MIN` happens to
# collide with no V1 constant on purpose, and a test discriminates the scales so
# a copied V1 threshold fails loudly.

# Per-factor maxima on the /100 Core scale. Named so the scale is greppable and
# a test can assert the sum is 100 (not 80).
V2_F1_MAX = 45
V2_F2_MAX = 35
V2_F3_MAX = 20
V2_CORE_MAX = V2_F1_MAX + V2_F2_MAX + V2_F3_MAX  # 100

# ICP PATH gate (rubric Stage 1 · QUALIFY): F1 >= 30 AND F2 >= 22 AND F3 >= 10.
V2_ICP_F1_MIN = 30
V2_ICP_F2_MIN = 22
V2_ICP_F3_MIN = 10

# EXCEPTIONAL POST PATH gate: F2 == 35 AND F3 >= 16, REGARDLESS OF F1. The F2
# term is an exact equality on the F2 maximum (35), not a `>=` -- the rubric
# reserves this path for posts that max out use-case relevance. F1 is
# deliberately absent from this gate; `passes_exceptional_path` takes only
# (f2, f3) to make that structural, and a test pins that F1 cannot move it.
V2_EXCEPTIONAL_F2 = 35
V2_EXCEPTIONAL_F3_MIN = 16

# WATCHLIST PATH gate [V2 Patch 1] -- applies ONLY to Person-Watchlist-sourced
# rows (Discovery_Source == "Profile Watchlist"). A watchlist author is a
# pre-vetted named target, so list inclusion IS the ICP evidence the ICP path's
# F2 >= 22 term otherwise stands in for; this gate drops F2 and keeps F1 (a real
# buyer floor) and F3 (a genuine comment opening, so a relationship touch is not
# a forced reply). Measured trigger (V2 Precision Review, Scrape 08-27..08-31):
# 5 of 6 Profile-Watchlist near-misses were sitting Heads of School (F1=45,
# F3=16) qualified out only by F2=14 < 22. The F3 >= 16 floor is the safeguard
# that keeps thin/forced-opening watchlist posts out. STATED PROXY: watchlist
# inclusion approximates "verified buyer worth a relationship"; it knowingly
# misses a post that is genuinely off-topic, which is why F3 (a real opening)
# is still required rather than admitting on F1 alone.
V2_WATCHLIST_F1_MIN = 30
V2_WATCHLIST_F3_MIN = 16
# The Discovery_Source value that ARMS the watchlist path. Must equal
# apify_client.DISCOVERY_PROFILE_WATCHLIST; action_tier is deliberately pure
# (no src/ imports), so the two strings are pinned equal by a test in
# tests_logic.py instead of importing across the boundary.
V2_WATCHLIST_DISCOVERY_SOURCE = "Profile Watchlist"
# T5: the CLUSTER arm's sourcing tag. A distinct analytics string (measured
# apart from the incumbent watchlist) but functionally the SAME watchlist source
# -- it arms the identical F2-relaxed rescue path. Must equal
# apify_client.DISCOVERY_WATCHLIST_CLUSTER; pinned by a tests_logic.py parity
# check, same as V2_WATCHLIST_DISCOVERY_SOURCE (action_tier stays import-free).
V2_WATCHLIST_CLUSTER_DISCOVERY_SOURCE = "Watchlist Cluster"
# The set of Discovery_Source values that count as a watchlist source, for the
# ONE predicate (is_watchlist_source) that both the scoring rescue and the
# generation ordering priority consult. A blank never joins (both members are
# non-empty), so a blank Discovery_Source never matches.
V2_WATCHLIST_DISCOVERY_SOURCES = frozenset({
    V2_WATCHLIST_DISCOVERY_SOURCE,
    V2_WATCHLIST_CLUSTER_DISCOVERY_SOURCE,
})

# Qualification_Type labels -- the tab's exact analytics strings (they are
# written verbatim into the Scored Posts / queue Qualification_Type column and
# read by Derek, so they match the design tab, not the ticket's shorthand).
V2_QUAL_DOUBLE = "Double Priority"
V2_QUAL_ICP = "Priority ICP"
V2_QUAL_EXCEPTIONAL = "Priority Exceptional Post"
# [V2 Patch 1] The watchlist-rescue label. A Profile-Watchlist row that passes
# NO factor gate but clears the watchlist path (F1 >= 30 AND F3 >= 16) carries
# this instead of a blank/Skip. Written verbatim into Qualification_Type.
V2_QUAL_WATCHLIST = "Priority Watchlist"
# The unqualified sentinel. Empty string == "no qualification"; a V2 row that
# does not pass either gate carries a blank Qualification_Type and a Skip ACTION.
V2_QUAL_NONE = ""

# Qualified -> eligible ACTION. BOTH mapped actions are eligible (is_eligible
# True), so this split carries NO supply consequence and NO sort consequence
# (the shared Total_Score, not ACTION, keys the queue sort). It exists only to
# reuse the existing ACTION vocabulary as the single supply gate: it mirrors the
# tab's own ranking -- "Double Priority is highest-value inventory", ranked
# above the single-path qualifications -- onto the two eligible labels, and so
# exercises both. If a future decision wants all-qualified -> "Engage", this is
# the one dict to change; nothing about supply depends on it.
V2_ACTION_BY_QUAL = {
    V2_QUAL_DOUBLE: "Engage",
    V2_QUAL_ICP: "Usually Engage",
    V2_QUAL_EXCEPTIONAL: "Usually Engage",
    V2_QUAL_WATCHLIST: "Usually Engage",
    V2_QUAL_NONE: "Skip",
}


def passes_icp_path(f1: int, f2: int, f3: int) -> bool:
    """ICP Path gate: F1 >= 30 AND F2 >= 22 AND F3 >= 10. Pure; no lane
    priority, no Core sum -- three independent factor floors."""
    return (
        f1 >= V2_ICP_F1_MIN
        and f2 >= V2_ICP_F2_MIN
        and f3 >= V2_ICP_F3_MIN
    )


def passes_exceptional_path(f2: int, f3: int) -> bool:
    """Exceptional Post Path gate: F2 == 35 AND F3 >= 16, regardless of F1.
    F1 is not a parameter, on purpose -- this path rescues a maximal-use-case
    post from a lower-ICP author, so an F1 term would defeat its reason to
    exist."""
    return f2 == V2_EXCEPTIONAL_F2 and f3 >= V2_EXCEPTIONAL_F3_MIN


def passes_watchlist_path(f1: int, f3: int) -> bool:
    """Watchlist Path gate: F1 >= 30 AND F3 >= 16. Pure; F2 is DELIBERATELY
    absent -- a watchlist author's ICP fit is settled by list inclusion, not by
    this post's use-case wording, so an F2 term would defeat the path's reason to
    exist (the same structural move `passes_exceptional_path` makes with F1).
    This function does NOT decide sourcing; the caller (`v2_tier`) applies it
    ONLY to Profile-Watchlist rows, never to Topic-Discovery inventory."""
    return f1 >= V2_WATCHLIST_F1_MIN and f3 >= V2_WATCHLIST_F3_MIN


def is_watchlist_source(discovery_source: str) -> bool:
    """True when a row's Discovery_Source arms the watchlist path. Trimmed
    membership in V2_WATCHLIST_DISCOVERY_SOURCES (Profile Watchlist OR, T5,
    Watchlist Cluster); anything else (blank, Topic Discovery, an unknown value)
    is False -- exception default CLOSED, so only a positively identified
    watchlist row ever relaxes the F2 gate or takes generation priority."""
    return (discovery_source or "").strip() in V2_WATCHLIST_DISCOVERY_SOURCES


def v2_qualification_type(f1: int, f2: int, f3: int) -> str:
    """The Qualification_Type derived PURELY from the three factor gates --
    never from a model-supplied label (the Patch 46 lesson: a mechanical
    conjunction the model gets wrong ~30% of the time belongs in code). One of
    V2_QUAL_DOUBLE / V2_QUAL_ICP / V2_QUAL_EXCEPTIONAL / V2_QUAL_NONE."""
    icp = passes_icp_path(f1, f2, f3)
    exceptional = passes_exceptional_path(f2, f3)
    if icp and exceptional:
        return V2_QUAL_DOUBLE
    if icp:
        return V2_QUAL_ICP
    if exceptional:
        return V2_QUAL_EXCEPTIONAL
    return V2_QUAL_NONE


# V2 TOPIC-DISCOVERY GEOGRAPHY [Fix A / #322] -- deterministic enforcement of
# the V2 rubric's US/CA discovery rule, because leaving it to the model leaks
# (session handoff 2026-08-25; the Patch-46 lesson generalized: a rule the model
# gets wrong belongs in code). DELIBERATELY NARROWER than V1's in-scope set
# (core.IN_SCOPE_COUNTRY_CODES == {US, CA, GB, AU}, WIDENED by Patch 56 with a
# measured 0/53 false-positive audit). The V2 multi-topic rubric admits ONLY US
# and Canada inventory (its geography Auto-Skip row). The two lanes' geography
# scopes are SUPPOSED to differ -- do NOT unify them onto the V1 four.
V2_GEO_ALLOWED = frozenset({"US", "CA"})

# The auto-skip reason a geo-dropped V2 row carries. Written verbatim into
# Auto_Skip_Reason (flows to the sheet), and scoring.run() counts rows by an
# exact match on this string, so it is one constant, referenced not retyped.
V2_GEO_DROP_REASON = "Non-US/CA author — outside V2 Topic Discovery geography"

# Three-way verdict from v2_geo_verdict. UNKNOWN is a blank/absent country code:
# it proceeds (is NOT dropped) and is flagged at the run level -- exception
# default CLOSED means a DROP needs positive out-of-scope evidence, so absence
# of evidence can never silently disqualify.
GEO_ALLOW = "allow"
GEO_DROP = "drop"
GEO_UNKNOWN = "unknown"


def v2_geo_verdict(location: str) -> str:
    """Pure geography decision for a V2 row from its ISO alpha-2
    AUTHOR_LOCATION. One of GEO_ALLOW / GEO_DROP / GEO_UNKNOWN.

    STATED PROXY: a profile country code approximates where the author actually
    works. It knowingly misses in both directions -- an in-scope author whose
    profile lists a foreign location, and an absent code -- which is why a blank
    code returns GEO_UNKNOWN (proceed + flag) rather than a drop. Exception
    default CLOSED: only a present code outside {US, CA} drops the row."""
    code = (location or "").strip().upper()
    if not code:
        return GEO_UNKNOWN
    return GEO_ALLOW if code in V2_GEO_ALLOWED else GEO_DROP


def v2_tier(f1: int, f2: int, f3: int,
            discovery_source: str = "") -> tuple[str, str]:
    """The whole V2 qualification decision as a pair: (Qualification_Type,
    ACTION). Both are derived in code from the factor gates; the caller
    (`scoring._verify_scores_v2`) writes them over whatever the model produced.
    ACTION is routed so `is_eligible` stays the single supply gate -- a qualified
    row maps to an eligible ACTION, an unqualified row to Skip.

    `discovery_source` is a SOURCING axis (which feed found the post), NOT lane
    priority. It arms exactly one thing: the watchlist rescue [V2 Patch 1]. A
    Profile-Watchlist row that clears none of the factor gates but passes the
    watchlist path (F1 >= 30 AND F3 >= 16) is rescued to `Priority Watchlist`
    rather than Skip -- mirroring how the Exceptional path rescues a low-F1 row.
    The rescue fires ONLY when the row is otherwise unqualified, so a watchlist
    row that already earns Double / ICP / Exceptional keeps that stronger label.
    Default "" (and any non-watchlist source) leaves every existing outcome
    byte-for-byte unchanged.

    Lane priority is deliberately NOT a parameter: it is a selection-order input
    only, adds ZERO points to Core, and must not reach this decision. A test
    pins the signature to (f1, f2, f3, discovery_source) -- sourcing, never
    priority -- so a priority term still cannot be smuggled in."""
    qual = v2_qualification_type(f1, f2, f3)
    if (qual == V2_QUAL_NONE
            and is_watchlist_source(discovery_source)
            and passes_watchlist_path(f1, f3)):
        qual = V2_QUAL_WATCHLIST
    return qual, V2_ACTION_BY_QUAL[qual]
