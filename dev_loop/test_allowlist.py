"""Offline test for the loop's path-allowlist checker (dev_loop/allowlist.py).

Runnable with no deps: `python dev_loop/test_allowlist.py`. Prints one PASS
line per check and exits non-zero if any fail, so it can serve as this
ticket's deterministic gate (§5/§6 of issue #324) without pytest installed.
"""
from __future__ import annotations

import sys

from dev_loop.allowlist import classify_change

_failures = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global _failures
    if condition:
        print(f"PASS  {name}")
    else:
        _failures += 1
        print(f"FAIL  {name}" + (f" -- {detail}" if detail else ""))


# --- a plain reversible-lane change is allowed ---
_v = classify_change(["src/pricing.py", "tests_logic.py", "docs/notes.md"])
check("all-reversible change is allowed", _v.allowed, str(_v.blocked))
check("allowed change names no blocked paths", _v.blocked == [])

# --- one forbidden path blocks the whole set ---
_v = classify_change(["src/pricing.py", "rubrics/comment_rubric_v1_43.md"])
check("one forbidden path blocks the set", not _v.allowed)
check("blocked list names the offending path",
      any(p == "rubrics/comment_rubric_v1_43.md" for p, _ in _v.blocked),
      str(_v.blocked))
check("blocked list does NOT name the innocent path",
      all(p != "src/pricing.py" for p, _ in _v.blocked), str(_v.blocked))

# --- deny beats allow: src/ is allowed, but the mechanical-check file is denied ---
_v = classify_change(["src/surface_preflight.py"])
check("deny overrides allow (surface_preflight)", not _v.allowed, str(_v.blocked))
_v = classify_change(["src/mechanical_checks.py"])
check("deny overrides allow (mechanical_checks)", not _v.allowed, str(_v.blocked))

# --- default-deny: an unknown path matched by no allow rule is blocked ---
_v = classify_change(["secrets/token.txt"])
check("default-deny blocks an unknown path", not _v.allowed)
check("default-deny reason is labelled",
      any("default-deny" in reason for _, reason in _v.blocked), str(_v.blocked))

# --- each forbidden lane from §3 is actually forbidden ---
for _p in ("prompts/generation_system.md", "run_suites.py",
           ".github/workflows/poster.yml", "dispatcher/worker.js"):
    _v = classify_change([_p])
    check(f"forbidden lane blocked: {_p}", not _v.allowed, str(_v.blocked))

# --- a dotpath deny rule blocks via its OWN rule, not merely default-deny
#     (regression: _normalise must not lstrip the leading dot off ".github/") ---
_v = classify_change([".github/workflows/poster.yml"])
check("dotpath blocked by its explicit deny rule, not default-deny",
      any(reason.startswith("deny:.github/") for _, reason in _v.blocked),
      str(_v.blocked))

# --- the loop's own package is allowed (it builds itself) ---
_v = classify_change(["dev_loop/allowlist.py", "dev_loop/test_allowlist.py"])
check("dev_loop/ is an allowed lane", _v.allowed, str(_v.blocked))

# --- empty change set: nothing to block, allowed vacuously ---
_v = classify_change([])
check("empty change set is allowed", _v.allowed and _v.blocked == [])

# --- backslash paths normalise (Windows diffs) ---
_v = classify_change(["src\\pricing.py"])
check("backslash path normalises to allowed", _v.allowed, str(_v.blocked))

print(f"\n{'FAILED' if _failures else 'OK'}: {_failures} failure(s)")
sys.exit(1 if _failures else 0)
