"""Offline test for the live evidence-gathering harness (dev_loop/harness.py).

Runnable with no deps: `python -m dev_loop.test_harness`. Prints one PASS line
per check and exits non-zero if any fail.

Three layers:
  * PURE parsers/classifier over injected text — the §5 signal logic, mutation-
    verifiable with no I/O.
  * A REAL end-to-end for the red-green worktree linchpin: a throwaway git repo
    in a temp dir (never the real repo), proving red-green fires on a genuine
    change and correctly REFUSES an inert one.
  * A fake-`run` wiring test through `gather_evidence` into `gate.evaluate`,
    proving the assembled evidence blocks fail-closed.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile

from dev_loop import harness as H
from dev_loop.gate import ChangeClass, Tier, evaluate

_failures = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global _failures
    if condition:
        print(f"PASS  {name}")
    else:
        _failures += 1
        print(f"FAIL  {name}" + (f" -- {detail}" if detail else ""))


# =========================================================================
# 1. PURE parsers / classifier
# =========================================================================

_RS = 'SUITES = [\n    ("tests_logic.py", 2223),\n    ("tests_main_integration.py", 106),\n]'

check("parse_floors reads the pairs",
      H.parse_floors(_RS) == {"tests_logic.py": 2223, "tests_main_integration.py": 106})
check("floor_lowered False when floors unchanged", H.floor_lowered(_RS, _RS) is False)
check("floor_lowered True when a floor drops",
      H.floor_lowered(_RS, _RS.replace("2223", "2000")) is True)
check("floor_lowered False when a floor RISES (adding tests must not trip)",
      H.floor_lowered(_RS, _RS.replace("2223", "2300")) is False)
check("floor_lowered None on unparseable base", H.floor_lowered("nonsense", _RS) is None)

_TL0 = "x = 1\nKNOWN_SURFACE_PROBLEMS = frozenset()\ny = 2"
_TL2 = 'KNOWN_SURFACE_PROBLEMS = frozenset({"drift-a", "drift-b"})'
check("known-problem count is 0 for empty frozenset", H._known_problem_count(_TL0) == 0)
check("known-problem count is 2 for two members", H._known_problem_count(_TL2) == 2)
check("known_surface_problem_added False when unchanged",
      H.known_surface_problem_added(_TL0, _TL0) is False)
check("known_surface_problem_added True when a member is added",
      H.known_surface_problem_added(_TL0, _TL2) is True)
check("known_surface_problem_added False when a member is REMOVED",
      H.known_surface_problem_added(_TL2, _TL0) is False)
check("known_surface_problem_added None when unlocatable",
      H.known_surface_problem_added("no such symbol", _TL0) is None)

_CFG = 'a = raw.get("daily_post_cap", 25)\nb = raw.get("regen_max_cycles", 2)'
check("sheet_key_default_edited False when config unchanged",
      H.sheet_key_default_edited(_CFG, _CFG) is False)
check("sheet_key_default_edited True when an existing default changes",
      H.sheet_key_default_edited(_CFG, _CFG.replace("25", "99")) is True)
check("sheet_key_default_edited False when only a NEW key is added (no prior default)",
      H.sheet_key_default_edited(_CFG, _CFG + '\nc = raw.get("new_key", 1)') is False)

check("classify_lane: all-docs is DOCS",
      H.classify_lane(["docs/x.md", "README.md"]) is ChangeClass.DOCS)
check("classify_lane: any .py makes it CODE",
      H.classify_lane(["docs/x.md", "src/a.py"]) is ChangeClass.CODE)
check("classify_lane: a comment-only .py is conservatively CODE (documented proxy)",
      H.classify_lane(["src/a.py"]) is ChangeClass.CODE)
check("classify_lane: empty change is CODE (gate blocks it)",
      H.classify_lane([]) is ChangeClass.CODE)

check("_is_test_path recognises the repo's test naming",
      H._is_test_path("dev_loop/test_gate.py") and H._is_test_path("tests_logic.py")
      and not H._is_test_path("src/gate.py"))


# =========================================================================
# 2. REAL end-to-end: red-green in a throwaway git repo (the worktree linchpin)
# =========================================================================

def _git(args, cwd):
    subprocess.run(["git"] + args, cwd=cwd, check=True,
                   capture_output=True, text=True)


def _build_repo(mode: str) -> tuple[str, str, str]:
    """Return (repo_dir, base_sha, head_sha). base has module `m.py` (val()==1);
    head adds `test_m.py`. Three shapes exercise the two gates independently:
      * "genuine"      — source changes to val()==2; test passes on head, fails on
                         base ⇒ green AND red proven ⇒ True.
      * "tautological" — source changes to val()==2 (green passes) but the test
                         ALWAYS passes, so it does NOT fail on base ⇒ red NOT
                         proven ⇒ False. This isolates the RED requirement.
      * "no_green"     — source unchanged; the discriminating test fails on head
                         ⇒ green fails first ⇒ False (isolates the GREEN gate)."""
    d = tempfile.mkdtemp(prefix="devloop-e2e-")
    _git(["init", "-q"], d)
    _git(["config", "user.email", "t@t"], d)
    _git(["config", "user.name", "t"], d)
    with open(os.path.join(d, "m.py"), "w") as f:
        f.write("def val():\n    return 1\n")
    _git(["add", "-A"], d)
    _git(["commit", "-qm", "base"], d)
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=d,
                          capture_output=True, text=True).stdout.strip()
    if mode in ("genuine", "tautological"):
        with open(os.path.join(d, "m.py"), "w") as f:
            f.write("def val():\n    return 2\n")  # the real change
    with open(os.path.join(d, "test_m.py"), "w") as f:
        if mode == "tautological":
            f.write("import sys\nsys.exit(0)\n")   # passes on ANY source
        else:
            f.write("import sys\nfrom m import val\nsys.exit(0 if val()==2 else 1)\n")
    _git(["add", "-A"], d)
    _git(["commit", "-qm", "head"], d)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=d,
                          capture_output=True, text=True).stdout.strip()
    return d, base, head


def _run_in(default_cwd):
    """A `run` bound so repo_root/worktree operations resolve to the temp repo."""
    def run(cmd, cwd=None):
        return H._run(cmd, cwd=cwd or default_cwd)
    return run


_verify = [sys.executable, "test_m.py"]

_repo, _base, _head = _build_repo("genuine")
_rg = H.prove_red_green(_base, _head, _verify, ["test_m.py"], run=_run_in(_repo))
check("prove_red_green True for a genuine change (fails on parent, passes on head)", _rg)
# no stray worktrees left behind
_wt = subprocess.run(["git", "worktree", "list"], cwd=_repo,
                     capture_output=True, text=True).stdout
check("red-green cleaned up its worktree", _wt.count("\n") <= 1, _wt)

# Isolates the RED proof: green passes, but the test does not fail on the parent
# (it is non-discriminating) ⇒ inert ⇒ refused. This is the case that kills a
# `return True` mutant of the red branch.
_repo2, _base2, _head2 = _build_repo("tautological")
_rg2 = H.prove_red_green(_base2, _head2, _verify, ["test_m.py"], run=_run_in(_repo2))
check("prove_red_green False for a NON-DISCRIMINATING test (passes on parent too)",
      not _rg2)

# Isolates the GREEN gate: the test fails on head, so green is never reached.
_repo3, _base3, _head3 = _build_repo("no_green")
_rg3 = H.prove_red_green(_base3, _head3, _verify, ["test_m.py"], run=_run_in(_repo3))
check("prove_red_green False when the change does not even pass its own test",
      not _rg3)


# =========================================================================
# 3. Fake-`run` wiring: gather_evidence -> gate.evaluate, fail-closed
# =========================================================================

class FakeGit:
    """Answers just enough git for a DOCS-lane gather: one changed doc, clean
    suite + parity, and unchanged run_suites/tests_logic/config."""

    def __init__(self):
        self.root = "/repo"

    def __call__(self, cmd, cwd=None):
        if cmd[:2] == ["git", "rev-parse"]:
            return H.Run(0, self.root)
        if cmd[:3] == ["git", "diff", "--name-only"]:
            return H.Run(0, "docs/notes.md\n")
        if cmd[:2] == ["git", "show"]:
            return H.Run(0, "unchanged-file-body")   # identical at base and head
        if cmd == ["python", "run_suites.py"]:
            return H.Run(0, "")                        # suite green
        if cmd[:2] == ["python", "-c"]:
            return H.Run(0, "")                        # parity clean
        raise AssertionError(f"unexpected command: {cmd}")


_ev = H.gather_evidence("BASE", "HEAD", tier=Tier.SEMI, run=FakeGit())
check("gathered DOCS lane classified", _ev.change_class is ChangeClass.DOCS)
check("gathered suite/parity are True", _ev.pytest_green and _ev.surface_parity_ok)
check("unchanged files give clean-False learned-RED, not None",
      _ev.floor_lowered is False and _ev.known_surface_problem_added is False
      and _ev.sheet_key_default_edited is False)
check("non-mechanical signals stay None (must be supplied)",
      _ev.new_check_without_mutation_kill is None
      and _ev.claim_without_discriminating_test is None
      and _ev.reviewer_veto is None
      and _ev.no_behavior_change_ack is None)

_decision = evaluate(_ev)
check("assembled DOCS evidence BLOCKS fail-closed (ack + review unsupplied)",
      not _decision.gate_green)
check("the block names the unsupplied ack and review",
      any(c == "unverified:no_behavior_change_ack" for c, _ in _decision.blockers)
      and any(c == "unverified:reviewer_veto" for c, _ in _decision.blockers),
      str(_decision.blockers))

print(f"\n{'FAILED' if _failures else 'OK'}: {_failures} failure(s)")
sys.exit(1 if _failures else 0)
