"""Run the d1-view Worker's offline tests (node --test) under run_suites.py.

The page in d1-view/ is JavaScript, so its tests are node:test files. This
wrapper puts them under the same floor discipline as every Python suite: one
`PASS <name>` / `FAIL <name>` line per test, exit 1 on any failure, so
run_suites.py can count them and refuse a run that quietly stopped testing.

FAILS, NEVER SKIPS, when node is missing or too old. A skip here would print no
PASS lines and the floor would catch it anyway, but a named FAIL says why.
node:sqlite (the D1 stand-in in test/helpers.mjs) needs Node 22.13+; CI pins 24
(.github/workflows/tests.yml).

Offline by construction: the tests use an in-memory SQLite shim for D1 and a
locally generated RSA key for Access tokens. No network, no secrets, no spend.

Run:  python tests_d1_view.py
"""
from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TEST_GLOB = os.path.join(HERE, "d1-view", "test", "*.test.mjs")
MIN_NODE = (22, 13)

# Top-level TAP results only. Subtests are indented; node --test emits none
# here, but an indented line must never be counted as a top-level test.
TAP_RE = re.compile(r"^(not ok|ok) \d+ - (.+?)(?:\s+#\s*(SKIP|TODO).*)?$")


def node_version(node: str) -> tuple[int, int] | None:
    try:
        out = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.match(r"v(\d+)\.(\d+)", out.strip())
    return (int(m.group(1)), int(m.group(2))) if m else None


def main() -> int:
    node = shutil.which("node")
    if not node:
        print("FAIL node is not on PATH -- the d1-view tests cannot run (CI installs Node 24)")
        return 1
    ver = node_version(node)
    if ver is None or ver < MIN_NODE:
        print(f"FAIL node {ver} is older than {MIN_NODE[0]}.{MIN_NODE[1]}; test/helpers.mjs needs node:sqlite")
        return 1
    files = sorted(glob.glob(TEST_GLOB))
    if not files:
        print(f"FAIL no test files match {TEST_GLOB}")
        return 1

    proc = subprocess.run(
        [node, "--test", "--test-reporter=tap", *files],
        capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=HERE, timeout=600,
    )
    passed = failed = 0
    for line in proc.stdout.splitlines():
        m = TAP_RE.match(line)
        if not m:
            continue
        verdict, name, directive = m.groups()
        if directive:  # a skipped or TODO test verified nothing
            print(f"FAIL {name} (marked {directive}; d1-view tests may not be skipped)")
            failed += 1
        elif verdict == "ok":
            print(f"PASS {name}")
            passed += 1
        else:
            print(f"FAIL {name}")
            failed += 1

    if proc.returncode != 0 or failed:
        print(f"\nnode --test exit {proc.returncode}; {failed} failing. Output follows.\n")
        print(proc.stdout[-8000:])
        print(proc.stderr[-4000:])
        if not failed:
            print("FAIL node --test exited non-zero with no failing test named")
        return 1
    print(f"\n{passed} d1-view tests pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
