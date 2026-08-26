"""Offline test for the loop's merge gate (dev_loop/gate.py).

Runnable with no deps: `python -m dev_loop.test_gate`. Prints one PASS line per
check and exits non-zero if any fail, so it serves as this ticket's own
deterministic gate (§5/§6 of issue #324) without pytest installed.

Every branch of `evaluate` is mutation-covered: a fully-green baseline is proven
to authorise, then each field is flipped in isolation and proven to block. That
is the discrimination the gate's own §5 row ("a new check with no mutation-kill")
demands of itself.
"""
from __future__ import annotations

import dataclasses
import sys

from dev_loop.allowlist import Verdict
from dev_loop.gate import ChangeClass, GateEvidence, Tier, evaluate

_failures = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global _failures
    if condition:
        print(f"PASS  {name}")
    else:
        _failures += 1
        print(f"FAIL  {name}" + (f" -- {detail}" if detail else ""))


def _green_code() -> GateEvidence:
    """A fully-passing CODE change in the SEMI tier: gate green, no veto,
    auto-merge authorised. The baseline every mutation is measured against."""
    return GateEvidence(
        allowlist=Verdict(allowed=True, blocked=[]),
        pytest_green=True,
        run_suites_passed=True,
        surface_parity_ok=True,
        change_class=ChangeClass.CODE,
        red_green_proven=True,
        floor_lowered=False,
        known_surface_problem_added=False,
        sheet_key_default_edited=False,
        new_check_without_mutation_kill=False,
        claim_without_discriminating_test=False,
        reviewer_veto=False,
        tier=Tier.SEMI,
    )


def _with(**kw) -> GateEvidence:
    return dataclasses.replace(_green_code(), **kw)


def _blocked_by(evidence: GateEvidence, code: str) -> bool:
    return any(c == code for c, _ in evaluate(evidence).blockers)


# --- baseline authorises (proves the gate can ever say yes) ---
_d = evaluate(_green_code())
check("fully-green CODE change is gate-green", _d.gate_green, str(_d.blockers))
check("fully-green CODE change auto-merges", _d.auto_merge_authorized, str(_d.blockers))
check("fully-green CODE change is not vetoed", not _d.vetoed)
check("fully-green CODE change has no blockers", _d.blockers == [], str(_d.blockers))

# --- §3 path authority ---
_bad_path = Verdict(allowed=False, blocked=[("rubrics/x.md", "deny:rubrics/")])
_d = evaluate(_with(allowlist=_bad_path))
check("non-allowed path blocks the gate", not _d.gate_green)
check("blocked path is carried into blockers",
      any(c == "path:rubrics/x.md" for c, _ in _d.blockers), str(_d.blockers))
check("unverified allowlist blocks (fail-closed)",
      _blocked_by(_with(allowlist=None), "unverified:allowlist"))

# --- §5 positive deterministic-green requirements: False AND None each block ---
for field in ("pytest_green", "run_suites_passed", "surface_parity_ok"):
    check(f"{field}=False blocks", _blocked_by(_with(**{field: False}), field))
    check(f"{field}=None blocks (fail-closed)",
          _blocked_by(_with(**{field: None}), f"unverified:{field}"))

# --- §6 anti-inert, CODE lane: red-green mandatory ---
check("CODE with red_green_proven=False is inert-blocked",
      _blocked_by(_with(red_green_proven=False), "inert"))
check("CODE with red_green_proven=None is presumed-inert blocked (fail-closed)",
      _blocked_by(_with(red_green_proven=None), "unverified:red_green_proven"))
check("unclassified change blocks",
      _blocked_by(_with(change_class=None), "unverified:change_class"))

# --- §6 anti-inert, DOCS lane: no red-green, needs a no-behaviour-change ack ---
def _green_docs(**kw) -> GateEvidence:
    base = dataclasses.replace(
        _green_code(),
        change_class=ChangeClass.DOCS,
        red_green_proven=None,      # impossible for docs; must not be demanded
        no_behavior_change_ack=True,
    )
    return dataclasses.replace(base, **kw)


_d = evaluate(_green_docs())
check("acked DOCS change is gate-green without red-green", _d.gate_green, str(_d.blockers))
check("DOCS does NOT require red_green_proven",
      not any(c.startswith("unverified:red_green") or c == "inert"
              for c, _ in _d.blockers), str(_d.blockers))
check("DOCS without ack is blocked",
      _blocked_by(_green_docs(no_behavior_change_ack=False), "docs_behaviour_change"))
check("DOCS with ack=None is blocked (fail-closed)",
      _blocked_by(_green_docs(no_behavior_change_ack=None),
                  "unverified:no_behavior_change_ack"))

# --- §5 learned-RED conditions: each True blocks even with pytest green ---
for field in ("floor_lowered", "known_surface_problem_added", "sheet_key_default_edited",
              "new_check_without_mutation_kill", "claim_without_discriminating_test"):
    _d = evaluate(_with(**{field: True}))
    check(f"learned-RED {field}=True blocks a green suite",
          not _d.gate_green and _blocked_by(_with(**{field: True}), field))
    check(f"learned-RED {field}=None blocks (fail-closed)",
          _blocked_by(_with(**{field: None}), f"unverified:{field}"))

# --- §6b advisory veto: subtracts only, never blesses ---
_d = evaluate(_with(reviewer_veto=True))
check("reviewer_veto=True sets vetoed and blocks auto-merge",
      _d.vetoed and not _d.auto_merge_authorized)
check("reviewer_veto=True is a distinct blocker code",
      _blocked_by(_with(reviewer_veto=True), "reviewer_veto"))
check("a veto does NOT flip gate_green (layers stay separable)",
      evaluate(_with(reviewer_veto=True)).gate_green is True)
check("reviewer_veto=None blocks auto-merge (review must run)",
      not evaluate(_with(reviewer_veto=None)).auto_merge_authorized
      and _blocked_by(_with(reviewer_veto=None), "unverified:reviewer_veto"))
# The asymmetry: a clean review cannot rescue a deterministic failure.
check("clean review cannot bless a red gate",
      not evaluate(_with(pytest_green=False, reviewer_veto=False)).auto_merge_authorized)

# --- §9 tier policy ---
check("ATTENDED never auto-merges even when green",
      evaluate(_with(tier=Tier.ATTENDED)).gate_green
      and not evaluate(_with(tier=Tier.ATTENDED)).auto_merge_authorized)
check("ATTENDED is a known tier, so it carries NO unverified:tier blocker",
      not _blocked_by(_with(tier=Tier.ATTENDED), "unverified:tier"))
check("unknown tier never auto-merges", not evaluate(_with(tier=None)).auto_merge_authorized)
check("unknown tier is surfaced as a blocker (fail-closed)",
      _blocked_by(_with(tier=None), "unverified:tier"))
check("unknown tier does NOT flip gate_green (change may still be correct)",
      evaluate(_with(tier=None)).gate_green is True)
check("HANDS_OFF auto-merges a green CODE change",
      evaluate(_with(tier=Tier.HANDS_OFF)).auto_merge_authorized)
# DOCS never auto-merges in ANY tier — the §6/§9 conflict resolved toward safety.
check("DOCS never auto-merges under HANDS_OFF (routes to digest)",
      evaluate(_green_docs(tier=Tier.HANDS_OFF)).gate_green
      and not evaluate(_green_docs(tier=Tier.HANDS_OFF)).auto_merge_authorized)
check("DOCS never auto-merges under SEMI either (parked, §9 'everything else')",
      evaluate(_green_docs(tier=Tier.SEMI)).gate_green
      and not evaluate(_green_docs(tier=Tier.SEMI)).auto_merge_authorized)

print(f"\n{'FAILED' if _failures else 'OK'}: {_failures} failure(s)")
sys.exit(1 if _failures else 0)
