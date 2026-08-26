#!/usr/bin/env python3
"""Fast surface-drift gate, meant for the pre-commit hook.

Runs ONLY the mechanical surface-parity checks (`check_surfaces()`), which
compare the four model-facing surfaces (rubric, generation/repair/verifier
prompts) plus CONTEXT.md against each other and against what the code actually
does. These are the drift the project fights (QID 116, the v1.2/v1.4 fixes);
catching a mismatch here means catching it BEFORE the commit instead of on the
CI push.

This is deliberately NOT the full offline suite -- `run_suites.py` still runs
every suite with its coverage floors on every push (.github/workflows/tests.yml)
and remains the authoritative gate. This script trades that breadth for speed
(~0.4s vs ~11s) so the hook stays cheap enough that nobody reaches for
--no-verify. It spends nothing and touches no network: check_surfaces() is
CI-only by construction (no secrets, no sheet, no API).

Exit 0 = clean; exit 1 = at least one surface problem, listed on stderr.
"""
import sys

from src.surface_preflight import check_surfaces


def main() -> int:
    problems = check_surfaces()
    if not problems:
        print("preflight: surface parity clean (check_surfaces, 0 problems)")
        return 0
    print(
        f"preflight: {len(problems)} surface problem(s) -- commit blocked:",
        file=sys.stderr,
    )
    for p in problems:
        print(f"  - {p}", file=sys.stderr)
    print(
        "\nFix the surface(s) via the rubric-patcher skill, or run "
        "`git commit --no-verify` to bypass (not recommended).",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
