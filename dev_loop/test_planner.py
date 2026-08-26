"""Offline test for the planner (dev_loop/planner.py).

Runnable with no deps: `python -m dev_loop.test_planner`. Prints one PASS line per
check and exits non-zero if any fail. No model call, no plan usage — the planner
is a deterministic parser.
"""
from __future__ import annotations

import os
import sys
import tempfile

from dev_loop.orchestrator import Ticket
from dev_loop.planner import (
    make_planner, parse_plan, ticket_file_loader,
)
from dev_loop.worker import WorkPlan

_failures = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global _failures
    if condition:
        print(f"PASS  {name}")
    else:
        _failures += 1
        print(f"FAIL  {name}" + (f" -- {detail}" if detail else ""))


_FULL = """# 09 — Reject unverified evidence

Some prose here that happens to mention the word verify in a sentence, which
must NOT be picked up as the directive.

goal: make the gate reject unverified evidence
verify: python -m dev_loop.test_gate
"""

# --- happy parse ---
_p = parse_plan(_FULL)
check("parses a WorkPlan when goal + verify are present", isinstance(_p, WorkPlan))
check("goal comes from the goal: directive",
      _p.scoped_goal == "make the gate reject unverified evidence")
check("verify command is split into argv",
      _p.verify_cmd == ["python", "-m", "dev_loop.test_gate"])
check("a prose sentence mentioning 'verify' is not mistaken for the directive",
      _p.verify_cmd == ["python", "-m", "dev_loop.test_gate"])

# --- goal falls back to the H1 title (prefix stripped) ---
_p = parse_plan("# 09 — Reject unverified evidence\nverify: pytest tests/x.py\n")
check("goal falls back to the H1 title with the NN- prefix stripped",
      _p.scoped_goal == "Reject unverified evidence")
check("title-fallback still parses the verify command",
      _p.verify_cmd == ["pytest", "tests/x.py"])

# --- the §7 park gate: no verify -> None ---
check("no verify command -> None (park for human criteria)",
      parse_plan("# 09 — A ticket\ngoal: do a thing\n") is None)
check("an empty verify value -> None",
      parse_plan("# t\nverify:   \n") is None)
check("a verify of only whitespace/quotes that splits to nothing -> None",
      parse_plan("# t\nverify: ''\n") is None)
check("a ticket with a verify but no goal AND no title -> None",
      parse_plan("verify: python -m x\n") is None)

# --- backtick-wrapped value is unwrapped ---
_p = parse_plan("# t\nverify: `python -m dev_loop.test_worker`\n")
check("a backtick-wrapped verify command is unwrapped",
      _p.verify_cmd == ["python", "-m", "dev_loop.test_worker"])

# --- shlex handles quoted args ---
_p = parse_plan('# t\nverify: python -c "import x; x.run()"\n')
check("quoted verify args survive shlex splitting",
      _p.verify_cmd == ["python", "-c", "import x; x.run()"])

# --- list-marker prefix allowed, bold rejected ---
check("a '- verify:' list line is accepted",
      parse_plan("# t\n- verify: python -m x\n").verify_cmd == ["python", "-m", "x"])
check("a markdown-bold '**verify:**' is NOT accepted as the directive",
      parse_plan("# t\n**verify:** python -m x\n") is None)

# --- make_planner adapts to the (Ticket)->WorkPlan|None shape ---
_planner = make_planner(load_text=lambda t: _FULL if t.id == "09" else None)
check("planner returns a WorkPlan for a known ticket",
      isinstance(_planner(Ticket("09", ready=True)), WorkPlan))
check("planner returns None when the loader finds no text (fail-closed park)",
      _planner(Ticket("99", ready=True)) is None)

# --- ticket_file_loader reads <id>*.md, None when missing ---
_dir = tempfile.mkdtemp(prefix="devloop-tickets-")
with open(os.path.join(_dir, "12-thing.md"), "w", encoding="utf-8") as _fh:
    _fh.write("# 12 — Thing\nverify: python -m dev_loop.test_digest\n")
_load = ticket_file_loader(_dir)
check("file loader reads the ticket file by id-prefix",
      "verify:" in _load(Ticket("12", ready=True)))
check("file loader returns None for a ticket with no file",
      _load(Ticket("77", ready=True)) is None)
check("planner over the file loader yields the file's verify command",
      make_planner(_load)(Ticket("12", ready=True)).verify_cmd
      == ["python", "-m", "dev_loop.test_digest"])

print(f"\n{'FAILED' if _failures else 'OK'}: {_failures} failure(s)")
sys.exit(1 if _failures else 0)
