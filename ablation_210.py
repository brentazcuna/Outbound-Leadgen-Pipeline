"""Issue #210 stance-reframe ablation -- 3 arms, fixed posts, blind-gradable.

WHY THIS EXISTS. The #210 spec argues (does not yet measure) that the comment
monoculture is a STANCE defect manufactured by the VP/closer scaffold, not a
missing-KB problem. This harness turns that into a measurement:

  Arm A -- current production prompt (prompts/generation_system.md)   [known-bad baseline]
  Arm B -- surgical stance reframe (prompts/generation_system_armB.md) [the proposed fix]
  Arm C -- Arm A prompt + full KB text appended                        [isolates the KB hypothesis]

Same fixed posts for every arm (ablation_210_fixture.json), so the ONLY thing
varying is the system prompt. Faithful to production: reuses the real _send()
plumbing, the real _rubric_for_model() stripper, and the real P46 payload shape
from src.generation, exactly as probe_generation.py does -- so Arm A is the
prompt production actually ships, not a strawman.

FALSIFIABLE PREDICTIONS (graded blind against the four calibration rules):
  * "one root bug"  => Arm B improves ALL FOUR rules together. If it fixes
    rule 2 (know-it-all) but not rule 4 (projects a problem), the single-root
    theory is wrong.
  * KB-funeral       => Arm C ~= Arm A (KB changes little) while Arm B >> both.

COST. Live, billed, Anthropic. posts x 3 arms generation calls (Arm C's prompt
is larger by the KB). Rubric/prompt cached after first call per arm. NOTHING is
called until ABLATE_CONFIRM=yes -- a dry run assembles every prompt and payload,
prints the plan and the prompt sizes, and exits having billed nothing. The dry
run is the verification that everything but the API call is correct.

NO SHEET, NO PRODUCTION STATE. Reads only the local fixture. Writes only local
JSON to the scratchpad. Never touches Scored Posts, the queue, Run_Log, Config,
Apify, or Derek's account. These outputs carry no queue semantics.

Run (dry):     python ablation_210.py
Run (billed):  ABLATE_CONFIRM=yes ABLATE_KB_FILE=path/to/kb.txt python ablation_210.py
"""
from __future__ import annotations

import json
import os
import random
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, ".")
from src.claude_api import _FENCE_RE, _send
from src.generation import P46_WHITELIST, RUBRIC_PATH, _rubric_for_model

MODEL = os.environ.get("ABLATE_MODEL", "claude-opus-4-8")
MAX_TOKENS = 2000
FIXTURE = Path("ablation_210_fixture.json")
ARM_A_PATH = Path("prompts/generation_system.md")
ARM_B_PATH = Path("prompts/generation_system_armB.md")
KB_FILE = os.environ.get("ABLATE_KB_FILE", "")  # Arm C only; see build_systems()
OUT_DIR = Path(os.environ.get(
    "ABLATE_OUT_DIR",
    r"C:\Users\agent\AppData\Local\Temp\claude\C--Users-agent-Claude-Code-Folder"
    r"\04804f50-6f5c-4c51-8845-c61d9032d9b1\scratchpad"))


def _embed_rubric(template: str) -> str:
    """Substitute the rubric into a prompt template the SAME way production and
    probe_generation.py do (the P72 stripper, not a second raw read), and assert
    the substitution actually happened so a renamed placeholder fails loud."""
    rubric_text, _ = _rubric_for_model(RUBRIC_PATH.read_text(encoding="utf-8"))
    out = template.replace("{{RUBRIC}}", rubric_text)
    if "{{RUBRIC}}" in out or len(out) <= len(template):
        raise ValueError("rubric substitution did not happen -- refusing to send.")
    return out


def build_systems() -> dict[str, str]:
    """The three arms' system prompts. Arm C appends the KB text to Arm A. If no
    KB file is provided, Arm C is SKIPPED (not silently run as a duplicate of A),
    because an Arm C without the KB is not the hypothesis it exists to test."""
    a = _embed_rubric(ARM_A_PATH.read_text(encoding="utf-8"))
    b = _embed_rubric(ARM_B_PATH.read_text(encoding="utf-8"))
    systems = {"A_current": a, "B_reframe": b}
    if KB_FILE and Path(KB_FILE).is_file():
        kb = Path(KB_FILE).read_text(encoding="utf-8")
        systems["C_current_plus_KB"] = (
            a + "\n\n---\n\nHUDDLEUP KNOWLEDGE BASE (full text, for reference):\n\n" + kb)
    return systems


def build_user(post: dict) -> str:
    """Production's contract verbatim -- P46 whitelist keys only, same JSON
    request shape probe_generation.build_user sends."""
    payload = {k: post.get(k, "") for k in P46_WHITELIST}
    return (
        "Write ONE comment for this post per the rubric. Return JSON: "
        '{"comment": "...", "mirrored_terms": [...], "closer_move": <1-8 or 0>, '
        '"value_prop": <1-12 or 0>}\n\n'
        + "\n".join(f"{k}: {v}" for k, v in payload.items()))


def parse(text: str) -> dict:
    text = _FENCE_RE.sub("", text.strip()).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise
        return json.loads(m.group(0))


def main() -> int:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    posts = fixture["posts"]
    systems = build_systems()
    confirmed = os.environ.get("ABLATE_CONFIRM", "").lower() == "yes"

    print("ISSUE #210 STANCE-REFRAME ABLATION")
    print(f"  posts={len(posts)}  arms={list(systems)}  model={MODEL}")
    print(f"  calls if confirmed = {len(posts) * len(systems)} "
          f"({len(posts)} posts x {len(systems)} arms)")
    if "C_current_plus_KB" not in systems:
        print("  NOTE: Arm C SKIPPED -- set ABLATE_KB_FILE=<kb.txt> to include the "
              "KB-hypothesis arm.")
    print("  arm prompt sizes (chars):")
    for name, sys_prompt in systems.items():
        print(f"    {name:>18}: {len(sys_prompt):>7,}")
    for p in posts:
        print(f"    payload row {p['row']} ({p['Author_Name']}): "
              f"{len(build_user(p)):,} chars, headline="
              f"{'set' if p.get('Author_Headline') else 'BLANK'}")

    if not confirmed:
        print("\nDRY RUN -- nothing called, nothing billed. Everything above is "
              "assembled and verified.\n  Set ABLATE_CONFIRM=yes to run the billed "
              "calls (requires ANTHROPIC_API_KEY in the environment).")
        return 0

    run_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    results = []            # full labeled records
    blind = []              # {id, comment} only -- for a blind grader
    key = []                # {id, row, arm} -- the answer key, kept separate
    rid = 0
    for arm, sys_prompt in systems.items():
        for p in posts:
            try:
                resp = _send(system=sys_prompt, user=build_user(p),
                             model=MODEL, max_tokens=MAX_TOKENS)
                raw = "".join(b.text for b in resp.content if b.type == "text")
                comment = (parse(raw).get("comment") or "").strip()
            except Exception as exc:  # noqa: BLE001 -- one bad draft must not kill the run
                print(f"  [{arm} row {p['row']}] CALL FAILED "
                      f"({type(exc).__name__}: {exc})")
                continue
            rid += 1
            bid = f"C{rid:03d}"
            results.append({"blind_id": bid, "arm": arm, "row": p["row"],
                            "author": p["Author_Name"], "comment": comment,
                            "ideal_ref": p.get("ideal_comment_ref", ""),
                            "grader": p.get("grader", "")})
            blind.append({"blind_id": bid, "author": p["Author_Name"],
                          "post_excerpt": p["Post_Text"][:300], "comment": comment,
                          "ideal_comment": p.get("ideal_comment", "")})
            key.append({"blind_id": bid, "row": p["row"], "arm": arm})
            print(f"  [{arm} row {p['row']} {p['Author_Name']}] -> {comment[:90]}...")

    random.shuffle(blind)  # grader sees comments in random order, no arm labels
    stamp = run_at.replace(":", "").replace("-", "")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / f"ablation210_results_{stamp}.json").write_text(
        json.dumps({"run_at": run_at, "model": MODEL, "records": results},
                   indent=2), encoding="utf-8")
    (OUT_DIR / f"ablation210_blind_{stamp}.json").write_text(
        json.dumps(blind, indent=2), encoding="utf-8")
    (OUT_DIR / f"ablation210_key_{stamp}.json").write_text(
        json.dumps(key, indent=2), encoding="utf-8")
    print(f"\nWrote results/blind/key to {OUT_DIR} (stamp {stamp}).")
    print("  Grade the BLIND file against the 4 rules, THEN join to the key by "
          "blind_id. Do not let the grader see the key.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
