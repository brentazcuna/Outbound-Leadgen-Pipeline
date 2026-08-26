"""Path-allowlist checker — the loop's bounded-authority gate (issue #324 §3).

The autonomous dev loop's authority is drawn at *reversible vs. irreversible*,
and it is enforced HERE, mechanically, not by the agent's judgement. Given the
paths a candidate change touches, `classify_change` returns an allow verdict
only when EVERY path is permitted; otherwise it names each blocked path and the
rule that blocked it, so the harness can stop-and-escalate.

Two invariants make this safe to trust (§: "exceptions default closed"):
  * DEFAULT-DENY — a path matched by no allow rule is blocked, never allowed.
  * DENY WINS — a deny rule always beats an allow rule, so a broad allow like
    `src/` cannot accidentally re-admit a forbidden file under it.

PURE. No I/O, no network, no sheet. Safe to import anywhere.
"""
from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Policy:
    """A path policy. A pattern ending in `/` is a directory prefix; any other
    pattern is matched with fnmatch. `deny` is consulted before `allow`."""

    allow: tuple[str, ...]
    deny: tuple[str, ...]


# The initial policy for THIS repo. Tunable — it is data, not logic. The allow
# lane is code/tests/docs plus the loop's own package; the deny lane is every
# middle/outward surface §3 names (rubric, prompts, the mechanical-check files,
# the suite runner, CI workflows, the dispatcher Worker). Deny is checked first.
DEFAULT_POLICY = Policy(
    allow=(
        "src/",
        "docs/",
        "dev_loop/",
        "tests_logic.py",
        "tests_main_integration.py",
        "tests_run_stage3_5.py",
        "test_*.py",
        "*.md",
    ),
    deny=(
        "rubrics/",
        "prompts/",
        "src/surface_preflight.py",
        "src/mechanical_checks.py",
        "run_suites.py",
        ".github/",
        "dispatcher/",
    ),
)


@dataclass
class Verdict:
    allowed: bool
    blocked: list[tuple[str, str]] = field(default_factory=list)


def _normalise(path: str) -> str:
    path = path.replace("\\", "/")
    if path.startswith("./"):  # strip a leading "./" PREFIX only -- never
        path = path[2:]        # lstrip(), which would eat a real leading dot
    return path                # (".github/" -> "github/" breaks the deny rule)


def _matches(path: str, pattern: str) -> bool:
    if pattern.endswith("/"):
        return path == pattern[:-1] or path.startswith(pattern)
    return fnmatch.fnmatch(path, pattern)


def _reason_blocked(path: str, policy: Policy) -> str | None:
    """Return the reason `path` is blocked, or None if it is allowed."""
    for pattern in policy.deny:
        if _matches(path, pattern):
            return f"deny:{pattern}"
    for pattern in policy.allow:
        if _matches(path, pattern):
            return None
    return "default-deny: matched no allow rule"


def classify_change(paths, policy: Policy = DEFAULT_POLICY) -> Verdict:
    """Classify a set of changed paths against `policy`. The change is allowed
    only if every path is allowed; each blocked path is reported with its
    reason. Deny beats allow; unmatched paths are denied."""
    blocked: list[tuple[str, str]] = []
    for raw in paths:
        reason = _reason_blocked(_normalise(raw), policy)
        if reason is not None:
            blocked.append((raw, reason))
    return Verdict(allowed=not blocked, blocked=blocked)
