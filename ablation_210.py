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
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, ".")
from src import mechanical_checks
from src.claude_api import _FENCE_RE, _send
from src.generation import (P46_WHITELIST, RUBRIC_PATH, _generate_one,
                            _rubric_for_model)
from src.mechanical_checks import COMMENT_SOFT_MAX_WORDS, rule5_flags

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


# --- #224, from #220: LENGTH-lever landing gate ------------------------------
# Derek's ideal band, top-anchored at the soft cap. The gate's headline metric
# is "did the mean move INTO this band"; the band edges also drive the per-arm
# in-band share.
IDEAL_LO, IDEAL_HI = 85, 95
# The production regeneration budget (Config regen_max_cycles = 2), so the ladder
# here runs the SAME generate -> repair -> regenerate attempt count production
# runs. Overridable only for a cheaper smoke test, never for the real gate.
LADDER_MAX_CYCLES = int(os.environ.get("ABLATE_REGEN_CYCLES", "2"))
# A cap so high over_soft_length can never fire -- the lever-OFF control arm.
LEVER_OFF_CAP = 10 ** 9


def _length_metrics(words: list[int], dropped: int, shortened: int) -> dict:
    """PURE: per-arm summary from the accepted word counts. Reported, not gated
    -- the landing DECISION (#224) is a human read of these numbers against the
    band, the stance grade, and the B4 drop threshold."""
    n_gen = len(words)
    total = n_gen + dropped
    return {
        "n_generated": n_gen,
        "n_dropped": dropped,
        "drop_rate": round(dropped / total, 3) if total else 0.0,
        "mean_words": round(statistics.mean(words), 1) if words else None,
        "median_words": round(statistics.median(words), 1) if words else None,
        "pct_in_band": round(sum(1 for w in words if IDEAL_LO <= w <= IDEAL_HI)
                             / n_gen, 3) if n_gen else None,
        "n_over_band": sum(1 for w in words if w > IDEAL_HI),
        "shortened_by_repair": shortened,
    }


def run_length_ablation(posts: list[dict], confirmed: bool) -> int:
    """#224 landing gate: run the REAL production ladder (_generate_one, so the
    #221 soft-cap routing and the #222 repair-shorten pass actually fire) over
    the fixed fixture, lever OFF vs lever ON, and report the mean word count per
    arm. Same prompt (production generation_system.md == the landed Arm B+) for
    both arms; the ONLY thing that varies is COMMENT_SOFT_MAX_WORDS, so any
    change in the length distribution is the lever's doing and nothing else.

    Unlike the stance arms above this does NOT bare-`_send`: it drives the whole
    attempt ladder, which is the only way to measure "the repair pass can cut
    ~15 words without wrecking the comment" -- the load-bearing risk #224 exists
    to prove. Blind comments are still emitted so stance (rules 2/3/4) and the
    rule-5 dash/tell behaviour can be graded on the SAME output that produced
    the length numbers."""
    system = _embed_rubric(ARM_A_PATH.read_text(encoding="utf-8"))
    arms = {"Bplus_lever_off": LEVER_OFF_CAP, "Bplus_soft95": COMMENT_SOFT_MAX_WORDS}

    print("ISSUE #224 LENGTH-LEVER LANDING GATE (mean word count)")
    print(f"  posts={len(posts)}  arms={list(arms)}  ideal band={IDEAL_LO}-{IDEAL_HI}w")
    print(f"  ladder=_generate_one (generate -> repair -> regen), "
          f"max_cycles={LADDER_MAX_CYCLES}, production model via complete_json")
    print(f"  soft cap per arm: " + ", ".join(f"{a}={c}w" for a, c in arms.items()))
    lo = len(posts) * len(arms)
    hi = len(posts) * len(arms) * (LADDER_MAX_CYCLES + 1)
    print(f"  billed generation calls if confirmed: {lo} min .. {hi} max "
          f"(1 per post per arm, up to {LADDER_MAX_CYCLES + 1} when a draft is "
          f"repaired/regenerated; the lever-off arm should rarely exceed 1)")
    print(f"  system prompt (production B+): {len(system):,} chars")

    if not confirmed:
        print("\nDRY RUN -- nothing called, nothing billed. Prompt assembled and "
              "verified.\n  Set ABLATE_CONFIRM=yes to run the billed calls "
              "(requires ANTHROPIC_API_KEY).")
        return 0

    run_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    records, blind, key = [], [], []
    summary = {}
    rid = 0
    orig_cap = mechanical_checks.COMMENT_SOFT_MAX_WORDS
    try:
        for arm, cap in arms.items():
            # Patch the module global over_soft_length reads. generation imported
            # the FUNCTION, not the value, so this toggles the live gate.
            mechanical_checks.COMMENT_SOFT_MAX_WORDS = cap
            words, dropped, shortened = [], 0, 0
            for p in posts:
                try:
                    comment, fail_note, _m, _mv, _vp, _rb, over_soft = _generate_one(
                        system, p, LADDER_MAX_CYCLES)
                except Exception as exc:  # noqa: BLE001 -- one bad draft must not kill the run
                    print(f"  [{arm} row {p['row']}] CALL FAILED "
                          f"({type(exc).__name__}: {exc})")
                    continue
                if comment is None:
                    dropped += 1
                    print(f"  [{arm} row {p['row']} {p['Author_Name']}] DROPPED: {fail_note}")
                    continue
                wc = len(comment.split())
                words.append(wc)
                # over_soft_at_accept AND now in-band == shortened by the repair pass.
                if over_soft and wc <= IDEAL_HI:
                    shortened += 1
                rid += 1
                bid = f"L{rid:03d}"
                records.append({"blind_id": bid, "arm": arm, "row": p["row"],
                                "author": p["Author_Name"], "comment": comment,
                                "word_count": wc, "over_soft_at_accept": over_soft,
                                "rule5_flags": rule5_flags(comment)})
                blind.append({"blind_id": bid, "author": p["Author_Name"],
                              "post_excerpt": p["Post_Text"][:300], "comment": comment,
                              "ideal_comment": p.get("ideal_comment", "")})
                key.append({"blind_id": bid, "row": p["row"], "arm": arm})
                print(f"  [{arm} row {p['row']} {p['Author_Name']}] {wc}w "
                      f"{'(shortened)' if over_soft and wc <= IDEAL_HI else ''}-> "
                      f"{comment[:80]}...")
            summary[arm] = _length_metrics(words, dropped, shortened)
    finally:
        mechanical_checks.COMMENT_SOFT_MAX_WORDS = orig_cap

    random.shuffle(blind)
    stamp = run_at.replace(":", "").replace("-", "")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / f"ablation224_length_{stamp}.json").write_text(
        json.dumps({"run_at": run_at, "ideal_band": [IDEAL_LO, IDEAL_HI],
                    "max_cycles": LADDER_MAX_CYCLES, "summary": summary,
                    "records": records}, indent=2), encoding="utf-8")
    (OUT_DIR / f"ablation224_blind_{stamp}.json").write_text(
        json.dumps(blind, indent=2), encoding="utf-8")
    (OUT_DIR / f"ablation224_key_{stamp}.json").write_text(
        json.dumps(key, indent=2), encoding="utf-8")

    print("\n  PER-ARM SUMMARY (mean word count is the headline):")
    for arm, m in summary.items():
        print(f"    {arm:>16}: mean={m['mean_words']}w median={m['median_words']}w "
              f"in-band[{IDEAL_LO}-{IDEAL_HI}]={m['pct_in_band']} "
              f"over-band={m['n_over_band']} shortened={m['shortened_by_repair']} "
              f"dropped={m['n_dropped']} drop_rate={m['drop_rate']}")
    print(f"\n  Wrote length/blind/key to {OUT_DIR} (stamp {stamp}). Grade the BLIND "
          "file for stance (rules 2/3/4) + rule-5 tells, join by blind_id, then "
          "record the #220 landing decision: land only if the soft95 mean is in "
          f"{IDEAL_LO}-{IDEAL_HI}, stance/rule-5 do not regress vs lever-off, and "
          "drop_rate stays under the B4 0.5 threshold.")
    return 0


def main() -> int:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    posts = fixture["posts"]
    confirmed = os.environ.get("ABLATE_CONFIRM", "").lower() == "yes"

    if os.environ.get("ABLATE_MODE", "stance").lower() == "length":
        return run_length_ablation(posts, confirmed)

    systems = build_systems()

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
