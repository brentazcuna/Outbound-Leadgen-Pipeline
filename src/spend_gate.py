"""The registry of spend gates, and the authorization that carries one.

WHAT A SPEND GATE IS. Seven harnesses in this repo can spend real money --
Apify credit or Anthropic tokens. Each refuses to spend unless its own
environment variable is set to "yes". The rule that makes that safe is
"gates live AT THE CALL SITE, never inside shared code", and until now it was
enforced by scanning `inspect.getsource(run_pass)` for four literal tokens
(`os.environ`, `getenv`, `CONFIRM`, `_DEEP`) plus a disjointness check over
gate names. That is a convention pinned by grepping, and P90 made the hazard
concrete: keyword_yield and measure_keyword_candidates now SHARE one
`run_pass` body, so a gate read inside it would let one script's confirmation
authorise the other script's spend. Nothing would fail. The wrong script
would simply run.

WHAT THIS MODULE DOES ABOUT IT. It moves the gate FURTHER OUT, not in.
`require()` reads the environment at the call site and returns an opaque
`SpendAuthorization`; the shared body takes that authorization AS A PARAMETER
and refuses without one. The invariant stops being "nobody wrote os.environ
in the shared body" -- a property of text that a future edit can quietly
break -- and becomes "the billed call is unreachable without a token the
caller had to obtain". A grep-based check tells you afterwards; a parameter
tells you at the call.

THIS IS NOT A SECURITY BOUNDARY, and pretending otherwise would be the same
kind of overclaim this repo keeps paying for. Python will let a determined
caller build an authorization out of the private mint below, exactly as
`scrape_probe.py` already imports `apify_client._token`. What it buys is that
spending without a gate requires writing something that says, in the diff,
that it is bypassing the gate. An omission becomes a statement.

NOTHING UNDER src/ IMPORTS THIS, AND THAT IS EXPECTED -- DO NOT "FIX" IT.
Production does not spend through these harnesses; `src/main.py` scrapes
because scraping is its job, and gating the daily cycle on a confirmation
variable would halt the pipeline every morning. So this is a module in `src/`
with no `src/` caller, the same shape as `src/surface_preflight.py`, which is
CI-only and whose docstring makes its own no-runtime-import rule explicit.
The assertion worth having here is the INVERSE of surface_preflight's:
tests_logic asserts that the runtime path does NOT import this module. Adding
a `src/` caller to make the location look justified would break that on
purpose and gate production on an environment variable by accident.

WHY IT LIVES IN src/ AT ALL. Asked and confirmed with Brent, 2026-08-13; see
`docs/handoff_scrape_seam_refactor_2026-08-12.md`. A repo-root module was the
rejected alternative (every consumer is a root harness, and it would match the
existing keyword_yield -> scrape_probe import chain). Recorded so it is not
re-proposed.

WHAT THIS MODULE DELIBERATELY DOES NOT OWN. `COST_PER_POST_USD` lives in
`src/pricing.py` as of #277 (P89 first gave it its one home in
`scrape_probe.py`; #277 generalized that fix to every dollar-cost figure in
the repo and moved it one hop further, alongside the Anthropic per-token
rates). It is a VENDOR PRICE, not a gate. Moving it here as a drive-by would
give it a second home.
"""
from __future__ import annotations

import os
from dataclasses import dataclass


# The mint. An authorization is only genuine if it was stamped with this
# object, which is module-private and never exported -- so `SpendAuthorization(
# gate="KEYWORD_YIELD_CONFIRM")` written by hand raises instead of silently
# authorising a billed run. See the module docstring on why this is a
# convention with teeth rather than a boundary.
_MINT = object()


class SpendGateError(RuntimeError):
    """Raised when an authorization is forged, or when a billed body is
    reached without one. Never raised by a legitimate refusal -- a caller
    that simply has not set its gate gets `None` back from require() and
    prints its own message, because the seven harnesses disagree about what
    an unconfirmed run should do (see UNSET_BEHAVIOUR below) and this module
    is not the place to settle that."""


@dataclass(frozen=True)
class SpendAuthorization:
    """Proof that a named gate was set at the call site, before any billed
    work was reached. Carries the gate's name so a body that received one can
    say WHICH confirmation authorised it -- an authorization is not a boolean,
    and "authorised by something" is exactly the ambiguity that makes a shared
    body dangerous.

    `detail` is free text the call site can attach (the cost estimate it
    printed, the arm list, the keyword count). It is for the record, never
    for a decision: nothing in this module or downstream branches on it."""
    gate: str
    detail: str = ""
    _mint: object = None

    def __post_init__(self) -> None:
        if self._mint is not _MINT:
            raise SpendGateError(
                f"SpendAuthorization for {self.gate!r} was constructed directly. "
                "Authorizations come from spend_gate.require() and nowhere else "
                "-- a hand-built one is a spend with no gate behind it."
            )


# --- THE REGISTRY ----------------------------------------------------------
# Every gate name in the repo, with the script that owns it and what it buys.
# This is a DECLARATION, and tests_logic.py compares it BOTH WAYS against the
# names derived from each script's own source: a gate here that no script
# mentions is stale, and a gate in a script that is missing here is
# unregistered. Neither direction can be satisfied by the other, which is the
# whole point -- P89's disjointness check was correct but compared two
# hardcoded literal sets, so a rename left them trivially disjoint and the
# check passed while describing names that no longer existed.
#
# Disjointness itself is now derived from this dict rather than restated: no
# two scripts may share a gate name, or one script's confirmation would
# authorise another's spend.
@dataclass(frozen=True)
class GateSpec:
    """One gate: which script owns it, what spending it authorises, and what
    happens when it is unset. The last field exists because the seven
    harnesses genuinely DISAGREE -- the scrape-side pair refuse with exit 2
    and spend nothing, while the four Anthropic-side scripts return 0 after
    printing a dry-run report. That disagreement is recorded here rather than
    normalised: making them uniform is a real decision with real blast
    radius, and it is not this module's to take."""
    script: str
    buys: str
    unset_behaviour: str


GATES: dict[str, GateSpec] = {
    # --- Apify spend -------------------------------------------------------
    "KEYWORD_YIELD_CONFIRM": GateSpec(
        "keyword_yield.py", "pass 1: one Apify run per keyword",
        "returns 2, spends nothing"),
    "KEYWORD_YIELD_DEEP": GateSpec(
        "keyword_yield.py",
        "pass 2: a deeper re-scrape of the keywords that saturated pass 1",
        "returns 2, spends nothing"),
    "KEYWORD_CANDIDATES_CONFIRM_SCRAPE": GateSpec(
        "measure_keyword_candidates.py", "one Apify run per candidate keyword",
        "returns 2, spends nothing"),
    "SCRAPE_PROBE_CONFIRM": GateSpec(
        "scrape_probe.py", "one Apify run per selected arm",
        "returns 2, spends nothing"),
    # --- Anthropic spend ---------------------------------------------------
    "KEYWORD_CANDIDATES_CONFIRM_SCORE": GateSpec(
        "measure_keyword_candidates.py", "scoring the unique posts pass 1 found",
        "skips scoring, still reports volume/overlap for $0"),
    "RESCORE_CONFIRM": GateSpec(
        "rescore_sample.py", "re-scoring an existing sample",
        "returns 0 after a dry-run report"),
    "ROSTER_CONFIRM": GateSpec(
        "score_roster_sample.py", "scoring the roster sample",
        "returns 0 after a dry-run report"),
    "PROBE_CONFIRM": GateSpec(
        "probe_generation.py", "live generation probes",
        "returns 0 after a dry-run report"),
    "STEM_AB_CONFIRM": GateSpec(
        "test_stem_ablation.py", "both arms of the stem ablation",
        "returns 0 after a dry-run report"),
}

# The scripts the registry claims to cover. Kept as a tuple rather than
# derived from GATES.values() so that a script losing its LAST gate is a
# failure (an unregistered spender is the P89 defect) instead of quietly
# dropping out of the comparison.
BILLED_SCRIPTS: tuple[str, ...] = (
    "keyword_yield.py", "measure_keyword_candidates.py", "scrape_probe.py",
    "rescore_sample.py", "score_roster_sample.py", "probe_generation.py",
    "test_stem_ablation.py",
)

# What counts as set. Exactly "yes", case-insensitively, after stripping --
# every gate in the repo already read it this way, and "1"/"y"/"true" are
# deliberately NOT accepted. A gate is a deliberate act; widening what counts
# as consent is how a stray value becomes a spend.
_AFFIRMATIVE = "yes"


def gate_names_for(script: str) -> set[str]:
    """Every gate this registry says `script` owns."""
    return {name for name, spec in GATES.items() if spec.script == script}


def is_set(gate: str) -> bool:
    """Whether `gate` reads as an affirmative confirmation right now. Public
    because a call site sometimes needs the boolean before it has decided
    what to print -- but a True here authorises NOTHING on its own. Only the
    authorization from require() does, and that distinction is the reason a
    billed body takes an object rather than a flag."""
    if gate not in GATES:
        raise SpendGateError(
            f"{gate!r} is not a registered spend gate. Add it to "
            "src/spend_gate.py's GATES -- an unregistered gate is invisible to "
            "the disjointness and parity checks that keep one script's "
            "confirmation from authorising another's spend."
        )
    return os.environ.get(gate, "").strip().lower() == _AFFIRMATIVE


def require(gate: str, detail: str = "") -> SpendAuthorization | None:
    """Read `gate` at the CALL SITE and return an authorization, or None.

    RETURNS None RATHER THAN RAISING, deliberately. The seven harnesses do
    not agree on what an unconfirmed run should do -- the scrape-side ones
    exit 2 having printed a cost estimate, the Anthropic-side ones print a
    dry-run report and exit 0 -- and each of those behaviours is load-bearing
    for how that script is used. Raising here would flatten all seven into
    one, which is a decision about four scripts this module has no business
    taking on the way past. So: None means "not confirmed, do your own
    refusal"; an authorization means "confirmed, and here is the proof you
    can hand to a billed body"."""
    if not is_set(gate):
        return None
    return SpendAuthorization(gate=gate, detail=detail, _mint=_MINT)


def check(auth: object, *, gate: str | None = None) -> SpendAuthorization:
    """Called by a BILLED SHARED BODY on the authorization it was handed.
    Raises unless `auth` is a genuine authorization -- and, when `gate` is
    given, unless it is for that specific gate.

    This is the structural half of the invariant. `run_pass` is shared by two
    scripts that spend from different budgets; without this, reaching it with
    `None` (or with a truthy stand-in someone passed to silence a signature
    change) spends money on an unconfirmed run and nothing anywhere fails.
    With it, an ungated billed call cannot be written by accident -- only on
    purpose, in a diff that says so."""
    if not isinstance(auth, SpendAuthorization):
        raise SpendGateError(
            "billed work was reached without a SpendAuthorization "
            f"(got {type(auth).__name__}). Obtain one at the call site with "
            "spend_gate.require(<GATE>) and pass it in -- the gate belongs "
            "where the operator is, not inside shared code."
        )
    if gate is not None and auth.gate != gate:
        raise SpendGateError(
            f"authorization is for {auth.gate!r} but this work is gated on "
            f"{gate!r}. One script's confirmation must never authorise "
            "another's spend."
        )
    return auth
