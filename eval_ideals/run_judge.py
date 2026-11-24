"""Offline eval: can the #360 quality_judge score Derek/Brent's hand-written
IDEALS above the PIPELINE drafts for the same posts?

This is the measurement keystone. If the judge cannot even put the ideals above
the drafts on this labeled set, it is not yet a usable quality signal -- and
without a usable signal we cannot tell whether A1/B/closer_anchor (or any future
generation change) actually improved comments vs just moved drop rates. So this
validates the instrument before we trust it.

DRY-RUN BY DEFAULT -- builds every judge prompt, calls NOTHING, bills $0. Pass
`--live` to make the real billed judge calls (2 per pair: ideal + pipeline);
do NOT pass it without approving the spend. Uses the SAME rubric embed the
generator/judge see (generation._rubric_for_model) so the judge grades against
production's standard, and the SAME quality_judge module production would use.
"""
from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

from src import generation
from src.quality_judge import build_judge_system, build_judge_user, judge_comment

DATA = Path(__file__).parent / "dataset.json"


def _rubric_embed() -> str:
    text = generation.RUBRIC_PATH.read_text(encoding="utf-8")
    embed, _note = generation._rubric_for_model(text)
    return embed


def _post_row(pair: dict) -> dict:
    return {
        "Post_Text": pair["post_text"],
        "Author_Name": pair["author_name"],
        "Author_Headline": pair.get("author_headline", ""),
        "Post_URL": "",
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--live", action="store_true",
                    help="make REAL billed judge calls (spend!). Omit for a dry run.")
    args = ap.parse_args()

    data = json.loads(DATA.read_text(encoding="utf-8"))
    pairs = data["pairs"]
    rubric = _rubric_embed()
    sys_prompt = build_judge_system(rubric)
    print(f"{len(pairs)} labeled pairs | judge system prompt {len(sys_prompt):,} chars "
          f"(rubric is the cached prefix, shared across every call)")

    if not args.live:
        for p in pairs:
            row = _post_row(p)
            for label, comment in (("ideal   ", p["ideal_comment"]),
                                   ("pipeline", p["pipeline_comment"])):
                u = build_judge_user(row, comment)
                print(f"  [{p['id']}] {label}  user {len(u):,} chars")
        n = len(pairs) * 2
        print(f"\nDRY-RUN: built {n} judge prompts, billed $0. "
              f"Re-run with --live to score them (~{n} billed calls).")
        return

    results = []
    for p in pairs:
        row = _post_row(p)
        v_ideal = judge_comment(row, p["ideal_comment"], rubric)
        v_pipe = judge_comment(row, p["pipeline_comment"], rubric)
        results.append((p["id"], v_ideal, v_pipe))
        print(f"[{p['id']}] ideal={v_ideal.score} pipeline={v_pipe.score}  |  "
              f"ideal: {v_ideal.rationale}  ||  pipeline: {v_pipe.rationale}")

    scored = [(i, a, b) for (i, a, b) in results if a.declared and b.declared]
    if not scored:
        print("\nNo pairs scored (every verdict undeclared) -- the judge returned "
              "malformed replies. Instrument is unusable as-is.")
        return
    deltas = [a.score - b.score for _, a, b in scored]
    wins = sum(1 for d in deltas if d > 0)
    ties = sum(1 for d in deltas if d == 0)
    print(f"\nDISCRIMINATION over {len(scored)}/{len(pairs)} scored pairs: "
          f"ideal>pipeline {wins}, tie {ties}, ideal<pipeline {len(scored) - wins - ties}; "
          f"mean(ideal-pipeline) {statistics.mean(deltas):+.2f}")
    print("Read: a judge that cannot put the ideals ABOVE the drafts here is not "
          "yet a usable quality signal, and that finding gates everything downstream.")


if __name__ == "__main__":
    main()
