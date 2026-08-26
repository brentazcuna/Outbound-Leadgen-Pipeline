"""Merge gate — the autonomous loop's deterministic merge authority (#324 §5/§6/§6b).

The governing principle (§2): *we do not trust the agent; we design the blast
radius so a wrong merge is cheap, and green is guilty until proven innocent.*
This module is where "guilty until proven innocent" is made mechanical. It takes
structured evidence about a candidate change and decides whether a merge is
authorised — deterministically, with every block named, and fail-closed.

Two asymmetries from §6b are load-bearing and are the whole reason this is not
just `pytest && merge`:

  * DETERMINISTIC ONLY AUTHORISES. The deterministic gate (path authority §3 +
    red-green §6 + `run_suites` floors + `surface_preflight` parity + pytest) is
    the ONLY thing that can turn merge on. An LLM "APPROVE" is self-certification
    with an extra step (§6b) and can never authorise on its own.
  * THE REVIEWER CAN ONLY SUBTRACT. The advisory `/code-review` layer may VETO
    (block auto-merge, route to the digest) but a clean review removes no
    deterministic blocker. A reviewer false-positive is safe (a human looks); a
    reviewer false-negative is dangerous (bad work merges) — so the reviewer is
    never allowed to bless. This mirrors the pipeline's Stage-4 verifier, which
    is ADVISORY by deliberate choice (P71): it flags, it cannot kill.

FAIL-CLOSED. Any evidence left unknown (`None`) blocks — absence of proof is
never proof (the same discipline as `exceptions default closed`). Every scar in
CLAUDE.md that this stack exists to catch is a GREEN suite with a wrong outcome
(PR #54 inert edit, P70 surviving mutant, QID 116 surface drift), so a green
pytest is the FLOOR of the decision, never the verdict.

PURE. No I/O, no network, no git, no sheet. The live evidence-gathering (running
pytest, checking out the parent commit to prove red-green) is a separate brick;
keeping the decision pure is what makes the trust-critical part testable and
mutation-verifiable. Safe to import anywhere.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .allowlist import Verdict


class ChangeClass(Enum):
    """§6 anti-inert lane. CODE demands a proven red-green; DOCS cannot have one
    (red-green is impossible for a pure-docs change) and takes the ack path."""

    CODE = "code"
    DOCS = "docs"


class Tier(Enum):
    """Autonomy bootstrap (§9). Hands-off is earned, not declared."""

    ATTENDED = "attended"      # loop stops at every merge; a human merges
    SEMI = "semi"              # auto-merge green-CI code; park everything else
    HANDS_OFF = "hands_off"    # auto-merge overnight once the tripwire is trusted


@dataclass(frozen=True)
class GateEvidence:
    """Everything the deterministic gate needs, as data. Booleans are tri-state:
    True = proven good, False = proven bad, None = UNVERIFIED (blocks, fail-closed).

    The learned-RED flags (§5) are the inverse polarity on purpose: each is a
    real scar, and True means "this RED condition fired" — so their safe default
    is False, but leaving them None still blocks (we did not check ⇒ unproven)."""

    # §3 bounded authority — the path-allowlist Verdict from brick 01.
    allowlist: Verdict | None = None

    # §5 deterministic green — the merge authority's positive requirements.
    pytest_green: bool | None = None
    run_suites_passed: bool | None = None
    surface_parity_ok: bool | None = None

    # §6 anti-inert.
    change_class: ChangeClass | None = None
    red_green_proven: bool | None = None       # required for CODE; N/A for DOCS
    no_behavior_change_ack: bool | None = None  # required for DOCS

    # §5 learned-RED conditions — each True BLOCKS even with pytest all-green.
    floor_lowered: bool | None = None                 # run_suites floor lowered
    known_surface_problem_added: bool | None = None   # KNOWN_SURFACE_PROBLEMS +row
    sheet_key_default_edited: bool | None = None       # raw.get() default for a
    #                                                    sheet-defined key (PR #54)
    new_check_without_mutation_kill: bool | None = None  # P70
    claim_without_discriminating_test: bool | None = None  # inert-patch class

    # §6b advisory layer — VETO only. True blocks; False blesses nothing; None
    # blocks (the review must actually have run).
    reviewer_veto: bool | None = None

    # §9 autonomy tier.
    tier: Tier | None = None


@dataclass
class GateDecision:
    gate_green: bool                       # deterministic authority satisfied
    vetoed: bool                           # advisory veto fired
    auto_merge_authorized: bool            # final, tier-aware
    blockers: list[tuple[str, str]] = field(default_factory=list)


# --- learned-RED table (§5). Each pair is (evidence field, block reason). A
# field that is True fired the RED condition; None is unverified. This is data,
# not logic, so a new scar becomes one row, never a new branch. ---
_LEARNED_RED = (
    ("floor_lowered", "RED: suite made green by lowering a run_suites floor"),
    ("known_surface_problem_added",
     "RED: suite made green by adding a KNOWN_SURFACE_PROBLEMS entry"),
    ("sheet_key_default_edited",
     "RED: raw.get() default edited for a sheet-defined key (PR #54 inert class)"),
    ("new_check_without_mutation_kill",
     "RED: new check with no mutation-kill (P70 surviving-mutant class)"),
    ("claim_without_discriminating_test",
     "RED: PR/issue claim with no test discriminating it"),
)

# Positive deterministic-green requirements (§5): each must be True.
_MUST_BE_TRUE = (
    ("pytest_green", "pytest not green"),
    ("run_suites_passed", "run_suites floors not met"),
    ("surface_parity_ok", "surface parity broken (check_surfaces / glossary)"),
)


def evaluate(evidence: GateEvidence) -> GateDecision:
    """Decide whether a candidate change may merge. Deterministic and fail-closed:
    the change is gate-green only when every authority passes and no learned-RED
    fired; the advisory veto can then block auto-merge but never authorise it."""
    blockers: list[tuple[str, str]] = []

    # §3 — path authority. Unverified (None) blocks; a non-allowed verdict blocks
    # and carries each offending path forward so the operator sees what escalated.
    if evidence.allowlist is None:
        blockers.append(("unverified:allowlist", "path authority not checked"))
    elif not evidence.allowlist.allowed:
        for path, reason in evidence.allowlist.blocked:
            blockers.append((f"path:{path}", reason))

    # §5 — positive deterministic-green requirements. None = unverified = block.
    for fieldname, why in _MUST_BE_TRUE:
        value = getattr(evidence, fieldname)
        if value is None:
            blockers.append((f"unverified:{fieldname}", f"{fieldname} not checked"))
        elif value is False:
            blockers.append((fieldname, why))

    # §6 — anti-inert, class-tiered. The class itself must be known.
    if evidence.change_class is None:
        blockers.append(("unverified:change_class", "change class not classified"))
    elif evidence.change_class is ChangeClass.CODE:
        # Mandatory red-green: no demonstrated red-green ⇒ presumed inert.
        if evidence.red_green_proven is None:
            blockers.append(("unverified:red_green_proven",
                             "red-green not verified ⇒ presumed inert"))
        elif evidence.red_green_proven is False:
            blockers.append(("inert",
                             "no proven red-green (fail-on-parent, pass-on-change)"))
    else:  # DOCS — red-green impossible; needs the no-behaviour-change ack.
        if evidence.no_behavior_change_ack is None:
            blockers.append(("unverified:no_behavior_change_ack",
                             "docs change lacks a no-behaviour-change ack"))
        elif evidence.no_behavior_change_ack is False:
            blockers.append(("docs_behaviour_change",
                             "docs-class change is not acknowledged behaviour-free"))

    # §5 — learned-RED conditions. True fired; None is unverified. Either blocks.
    for fieldname, why in _LEARNED_RED:
        value = getattr(evidence, fieldname)
        if value is None:
            blockers.append((f"unverified:{fieldname}", f"{fieldname} not checked"))
        elif value is True:
            blockers.append((fieldname, why))

    # The deterministic authority: green iff nothing above blocked. Computed
    # BEFORE the veto so the two layers stay separable (§6b) — the veto must be
    # unable to add authority, only remove it.
    gate_green = not blockers

    # §6b — advisory veto. It can only subtract. A missing review (None) blocks
    # (the review must run); an explicit veto blocks; a clean review adds nothing.
    # Fail-closed: "no reviewer veto" means the review RAN and was clean, not
    # merely that no veto was recorded — an unrun review is unknown, not innocent.
    if evidence.reviewer_veto is None:
        blockers.append(("unverified:reviewer_veto", "advisory review has not run"))
        vetoed = False
        review_clean = False
    elif evidence.reviewer_veto is True:
        blockers.append(("reviewer_veto",
                         "code-review VETO (high-severity finding) ⇒ route to digest"))
        vetoed = True
        review_clean = False
    else:
        vetoed = False
        review_clean = True

    # §9 — tier policy. An unset tier is unverified: it blocks auto-merge AND is
    # surfaced (fail-closed like every other unknown), but it does not flip
    # gate_green — the change may be correct; only the autonomy decision is
    # unknown. A known ATTENDED tier is deliberate (a human merges), not unknown,
    # so it carries no blocker.
    if evidence.tier is None:
        blockers.append(("unverified:tier", "autonomy tier not set"))

    # Auto-merge requires the deterministic gate green AND a clean review that
    # actually ran AND a tier that permits it.
    auto_merge_authorized = gate_green and review_clean and _tier_allows(evidence)

    return GateDecision(
        gate_green=gate_green,
        vetoed=vetoed,
        auto_merge_authorized=auto_merge_authorized,
        blockers=blockers,
    )


def _tier_allows(evidence: GateEvidence) -> bool:
    """§9 tier gate for auto-merge. ATTENDED and an unknown tier never auto-merge.

    A DOCS change never auto-merges in ANY tier — it always routes to a human /
    the digest ack. This resolves a spec-internal conflict toward safety: §6 bars
    DOCS only from HANDS_OFF, but §9's SEMI is "auto-merge green-CI *code*, park
    everything else", and a docs change (no red-green, "everything else") is the
    parked case. Under §2 ("green is guilty… exceptions default closed") the
    stricter reading wins. Relaxing this later is a one-line, deliberate edit."""
    if evidence.tier in (None, Tier.ATTENDED):
        return False
    if evidence.change_class is ChangeClass.DOCS:
        return False
    return True
