"""Live evidence-gathering harness for the merge gate (#324 §6 mechanism).

`gate.evaluate` is a pure decision over a `GateEvidence`. This module is the I/O
layer that PRODUCES that evidence for a real candidate change (a base..head pair
in git), then hands it to the gate. The split is deliberate: the trust-critical
decision stays pure and mutation-verified in `gate.py`; the messy, side-effecting
measurement lives here where it can be exercised against a throwaway repo.

THE SHARED-WORKING-TREE RULE. Other sessions share this checkout. This module
therefore NEVER runs `git checkout` in the main tree. Every rev it must execute
(the parent commit, for red-green) is materialised in a private `git worktree`
that is always removed in a `finally`. Reads of other revs go through
`git show <rev>:<path>`, which touches nothing.

HONESTY ABOUT WHAT IS MECHANICAL. Some §5 learned-RED conditions are computable
from the diff (a lowered floor, a grown `KNOWN_SURFACE_PROBLEMS`, an edited
`raw.get` default). Two are NOT — "a new check with no mutation-kill" and "a
claim with no discriminating test" are judgements no parser can make. Those stay
INPUTS with a `None` default, so an ungathered signal reaches the gate as
unverified and blocks (fail-closed), rather than being silently assumed innocent.

I/O primitives take an injectable `run` so the pure assembly is testable without
a real git; the worktree/red-green path is proven end-to-end against a temp repo.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass

from .allowlist import Verdict, classify_change
from .gate import ChangeClass, GateEvidence, Tier


# --- I/O primitives -------------------------------------------------------

@dataclass
class Run:
    rc: int
    out: str


def _run(cmd: list[str], cwd: str | None = None) -> Run:
    """Run a command, capturing combined output. No shell, so args are literal."""
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    return Run(rc=proc.returncode, out=(proc.stdout or "") + (proc.stderr or ""))


def repo_root(run=_run) -> str:
    r = run(["git", "rev-parse", "--show-toplevel"])
    if r.rc != 0:
        raise RuntimeError(f"not a git repo: {r.out.strip()}")
    return r.out.strip()


def changed_paths(base: str, head: str, cwd: str | None = None, run=_run) -> list[str]:
    """Paths the change touches, via the three-dot (merge-base) diff — the same
    frame the gate's path authority reasons about."""
    r = run(["git", "diff", "--name-only", f"{base}...{head}"], cwd=cwd)
    if r.rc != 0:
        raise RuntimeError(f"git diff failed: {r.out.strip()}")
    return [line for line in r.out.splitlines() if line.strip()]


def _show(rev: str, path: str, cwd: str | None = None, run=_run) -> str | None:
    """`git show rev:path`, or None if the path does not exist at that rev
    (a new file at head has no base version)."""
    r = run(["git", "show", f"{rev}:{path}"], cwd=cwd)
    return None if r.rc != 0 else r.out


# --- lane classification (a documented proxy) -----------------------------

_DOCS_SUFFIXES = (".md", ".rst", ".txt")


def classify_lane(paths) -> ChangeClass:
    """CODE unless EVERY changed path is documentation (a `.md`/`.rst`/`.txt`
    file or something under `docs/`). PROXY: it approximates §6's docs/comments
    lane by file type, and knowingly MISSES a comment-only edit to a `.py` file —
    that is classed CODE, so it needs a red-green (which it cannot have) or human
    routing. The miss is in the safe direction (a real code path is never mistaken
    for docs), which is the point of stating the proxy rather than hiding it."""
    paths = list(paths)
    if not paths:
        return ChangeClass.CODE  # an empty change is not "docs"; let the gate block it
    for p in paths:
        norm = p.replace("\\", "/")
        if not (norm.startswith("docs/") or norm.endswith(_DOCS_SUFFIXES)):
            return ChangeClass.CODE
    return ChangeClass.DOCS


# --- §5 learned-RED signals computable from the diff ----------------------

_FLOOR_RE = re.compile(r'\(\s*"([A-Za-z0-9_]+\.py)"\s*,\s*(\d+)\s*\)')


def parse_floors(run_suites_text: str) -> dict[str, int]:
    """Extract the `("suite.py", floor)` pairs from a `run_suites.py` source."""
    return {m.group(1): int(m.group(2)) for m in _FLOOR_RE.finditer(run_suites_text)}


def floor_lowered(base_text: str | None, head_text: str | None) -> bool | None:
    """True iff any suite floor DECREASED base→head (`run_suites` floors are
    minimums; lowering one is how a suite is made green by removing coverage).
    None if either source is unparseable — unknown blocks, never passes."""
    if base_text is None or head_text is None:
        return None
    base, head = parse_floors(base_text), parse_floors(head_text)
    if not base or not head:
        return None
    return any(suite in head and head[suite] < floor for suite, floor in base.items())


_STRING_RE = re.compile(r'"[^"]*"|\'[^\']*\'')


def _known_problem_count(tests_logic_text: str) -> int | None:
    """Count string literals inside the `KNOWN_SURFACE_PROBLEMS = frozenset(...)`
    assignment. A rough proxy for "how many defects are declared acceptable"; the
    only comparison we make on it is base-vs-head growth, for which counting the
    quoted members is enough. None if the assignment cannot be located."""
    idx = tests_logic_text.find("KNOWN_SURFACE_PROBLEMS")
    if idx == -1:
        return None
    eq = tests_logic_text.find("=", idx)
    open_paren = tests_logic_text.find("(", eq)
    if eq == -1 or open_paren == -1:
        return None
    depth, i = 0, open_paren
    while i < len(tests_logic_text):  # walk to the balanced close of frozenset(
        c = tests_logic_text[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                break
        i += 1
    if depth != 0:
        return None
    return len(_STRING_RE.findall(tests_logic_text[open_paren:i + 1]))


def known_surface_problem_added(base_text: str | None, head_text: str | None) -> bool | None:
    """True iff head declares MORE KNOWN_SURFACE_PROBLEMS members than base
    (adding one asserts a defect is acceptable — forbidden as a way to go green).
    None if either source is unparseable."""
    if base_text is None or head_text is None:
        return None
    base_n, head_n = _known_problem_count(base_text), _known_problem_count(head_text)
    if base_n is None or head_n is None:
        return None
    return head_n > base_n


_RAW_GET_RE = re.compile(r'raw\.get\(\s*(["\'][^"\']+["\'])\s*,\s*([^)]*)\)')


def _raw_get_defaults(config_text: str) -> dict[str, str]:
    """Map config key -> the default text in its `raw.get("key", default)` call."""
    return {m.group(1): m.group(2).strip() for m in _RAW_GET_RE.finditer(config_text)}


def sheet_key_default_edited(base_text: str | None, head_text: str | None) -> bool | None:
    """True iff any config key present at BOTH revs had its `raw.get` default
    changed. PROXY, and deliberately broad: we cannot see the sheet from here, and
    CLAUDE.md's scar (PR #54) is that a `raw.get` default is INERT for any
    sheet-defined key. We cannot prove a key is NOT sheet-defined, so ANY edited
    default is treated as the suspicious case and routed to a human. Adding a
    brand-new key is not flagged (no prior default to have been inert). None if a
    source is missing — but a config.py absent from BOTH revs is not an edit, so
    the caller passes None only when it genuinely could not read the file."""
    if base_text is None or head_text is None:
        return None
    base, head = _raw_get_defaults(base_text), _raw_get_defaults(head_text)
    return any(key in head and head[key] != default for key, default in base.items())


# --- suite + parity runners (execute a checkout) --------------------------

def offline_suite_passes(cwd: str, run=_run) -> bool:
    """`python run_suites.py` in `cwd` — True iff it exits 0 (all suites pass,
    all floors met). This is BOTH the pytest-green and run_suites-floors signal;
    the runner enforces exit code and count together by construction."""
    return run(["python", "run_suites.py"], cwd=cwd).rc == 0


_PARITY_SNIPPET = (
    "import sys; from src.surface_preflight import check_surfaces; "
    "sys.exit(1 if check_surfaces() else 0)"
)


def surface_parity_ok(cwd: str, run=_run) -> bool:
    """True iff `check_surfaces()` reports no problems in `cwd`. Runs in a
    subprocess so the checkout under test supplies its own surface files."""
    return run(["python", "-c", _PARITY_SNIPPET], cwd=cwd).rc == 0


# --- red-green in a private worktree (§6, the trust linchpin) --------------

@contextmanager
def _worktree(rev: str, run=_run):
    """Materialise `rev` in a throwaway detached worktree; always remove it.
    NEVER a checkout of the shared tree."""
    root = repo_root(run=run)
    path = tempfile.mkdtemp(prefix="devloop-wt-")
    add = run(["git", "worktree", "add", "--detach", path, rev], cwd=root)
    if add.rc != 0:
        shutil.rmtree(path, ignore_errors=True)
        raise RuntimeError(f"worktree add failed: {add.out.strip()}")
    try:
        yield path
    finally:
        run(["git", "worktree", "remove", "--force", path], cwd=root)
        shutil.rmtree(path, ignore_errors=True)


def prove_red_green(base: str, head: str, verify_cmd: list[str],
                    test_paths, run=_run) -> bool:
    """§6: prove the change does something. A separate, git-reconciled check —
    zero trust in the worker's word:

      RED  — the change's own test(s), laid over the BASE source, must FAIL.
             (Bringing only the tests back to the parent is what proves the test
             discriminates the change, not merely that new code has new tests.)
      GREEN— the same command on the HEAD source must PASS.

    Returns True only when red is proven AND green is proven."""
    head_root = repo_root(run=run)
    # GREEN: the change as-merged passes its own verification.
    if run(verify_cmd, cwd=head_root).rc != 0:
        return False
    # RED: the same tests, over the parent's source, must fail.
    with _worktree(base, run=run) as base_tree:
        for rel in test_paths:
            content = _show(head, rel, cwd=head_root, run=run)
            if content is None:
                continue
            dest = os.path.join(base_tree, rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "w", encoding="utf-8") as fh:
                fh.write(content)
        red = run(verify_cmd, cwd=base_tree)
    return red.rc != 0


# --- assembly -------------------------------------------------------------

def _is_test_path(path: str) -> bool:
    name = path.replace("\\", "/").rsplit("/", 1)[-1]
    return name.startswith("test_") or name.endswith("_test.py") or name.startswith("tests_")


def gather_evidence(
    base: str,
    head: str,
    *,
    tier: Tier,
    verify_cmd: list[str] | None = None,
    reviewer_veto: bool | None = None,
    new_check_without_mutation_kill: bool | None = None,
    claim_without_discriminating_test: bool | None = None,
    cwd: str | None = None,
    run=_run,
) -> GateEvidence:
    """Measure a base..head change into a `GateEvidence`. Mechanically-derivable
    signals are computed here; the two non-mechanical §5 conditions and the
    advisory `reviewer_veto` are inputs that default to None (⇒ the gate blocks
    fail-closed until they are supplied by the verifier/review step).

    INVARIANT: the suite and parity runners execute the checkout at `cwd`
    (default: repo root), which must BE the `head` revision — the normal loop
    case, where the worker just built `head` as the live branch. Cross-revision
    reads (floors, known-problems, config defaults) go through `git show` and are
    correct for any base..head pair regardless of the checkout."""
    root = cwd or repo_root(run=run)
    paths = changed_paths(base, head, cwd=root, run=run)
    lane = classify_lane(paths)

    allowlist: Verdict = classify_change(paths)

    suite_ok = offline_suite_passes(root, run=run) if allowlist.allowed else False
    parity_ok = surface_parity_ok(root, run=run) if allowlist.allowed else False

    # red-green only for the CODE lane and only when a verify command is given;
    # DOCS takes the ack path and has no red-green to prove.
    red_green: bool | None = None
    no_behavior_change_ack: bool | None = None
    if lane is ChangeClass.CODE:
        if verify_cmd is not None:
            test_paths = [p for p in paths if _is_test_path(p)]
            red_green = prove_red_green(base, head, verify_cmd, test_paths, run=run)
        # no verify_cmd ⇒ red_green stays None ⇒ presumed inert (fail-closed).
    else:
        # A DOCS change: the ack is a human/verifier assertion, not a measurement.
        # Left None here so the gate demands it explicitly.
        no_behavior_change_ack = None

    rs_base = _show(base, "run_suites.py", cwd=root, run=run)
    rs_head = _show(head, "run_suites.py", cwd=root, run=run)
    tl_base = _show(base, "tests_logic.py", cwd=root, run=run)
    tl_head = _show(head, "tests_logic.py", cwd=root, run=run)
    cfg_base = _show(base, "src/config.py", cwd=root, run=run)
    cfg_head = _show(head, "src/config.py", cwd=root, run=run)

    # An unchanged file is not an edit: if config.py is byte-identical across the
    # revs (or absent from both), the "edited default" signal is a clean False,
    # not unknown. Same for the parsed run_suites / tests_logic signals below.
    def _unchanged(a, b):
        return a == b

    return GateEvidence(
        allowlist=allowlist,
        pytest_green=suite_ok,
        run_suites_passed=suite_ok,
        surface_parity_ok=parity_ok,
        change_class=lane,
        red_green_proven=red_green,
        no_behavior_change_ack=no_behavior_change_ack,
        floor_lowered=False if _unchanged(rs_base, rs_head) else floor_lowered(rs_base, rs_head),
        known_surface_problem_added=(
            False if _unchanged(tl_base, tl_head)
            else known_surface_problem_added(tl_base, tl_head)
        ),
        sheet_key_default_edited=(
            False if _unchanged(cfg_base, cfg_head)
            else sheet_key_default_edited(cfg_base, cfg_head)
        ),
        new_check_without_mutation_kill=new_check_without_mutation_kill,
        claim_without_discriminating_test=claim_without_discriminating_test,
        reviewer_veto=reviewer_veto,
        tier=tier,
    )
