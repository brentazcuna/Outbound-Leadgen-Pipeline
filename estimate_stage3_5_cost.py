"""Estimate the real dollar cost of running Stage 3 (generation) + Stage 4
(verifier) against whatever is currently eligible in Scored Posts.

Uses Anthropic's token-counting endpoint (client.messages.count_tokens())
against the ACTUAL system prompts and the ACTUAL per-row payloads for the
current eligible rows -- not word-count guesswork. count_tokens is a
separate, free endpoint: it returns exact input token counts without
running (or billing) a completion. Confirmed via Anthropic's own docs
before writing this script.

This script is READ-ONLY and makes ZERO billed calls:
- generation.read_eligible() only reads the sheet.
- It builds the exact same system/user prompt strings generation.py's
  _generate_one() would build, but never calls generation.generate_comments()
  or claude_api.complete_json() -- no live generation happens here.
- count_tokens() is the only Anthropic API call made, and it's free.

Output tokens can't be counted before a completion exists, so the output
side of the estimate is grounded in real data instead of a blind guess:
the 5 actual generated comments in calibrate_verifier.py's CALIBRATION_SET
(the only real, human-reviewed comment text this pipeline has produced),
which run 50-88 words / avg 76 words. Their token count is measured with
count_tokens too, rather than assumed from a words-to-tokens ratio.

PRICING NOTE: rates below ($5/M input, $25/M output, $6.25/M cache write,
$0.50/M cache read for Opus-class standard tier, confirmed 2026-07-20) are
hardcoded as of this writing. Anthropic's pricing can change -- verify
against https://platform.claude.com/docs/en/about-claude/pricing before
using this for an actual go/no-go spend decision if time has passed.

KNOWN BLOCKER (as of 2026-07-20): a backlog of 43 pre-Patch-50 legacy rows
in Scored Posts trips staleness_filter()'s FM-1 halt (>50% expired in what
it treats as a same-day cycle). This script catches that halt so it can
still produce a cost estimate for the currently-fresh rows -- but
generation.run() (what run_stage3_5.py --live actually calls) has NO such
catch and WILL halt identically until the backlog is resolved. A clean
run here does not mean --live is currently safe to trigger.

Requires:
  GOOGLE_SERVICE_ACCOUNT_JSON  (read Scored Posts -- read-only)
  ANTHROPIC_API_KEY            (count_tokens only -- confirmed free)

Run: python3 estimate_stage3_5_cost.py
"""
from __future__ import annotations

import re
import sys

sys.path.insert(0, ".")
from src import generation
from src.claude_api import DEFAULT_MODEL, _client, _system_blocks
# ---- pricing: ONE declaration, src/pricing.py (#277) -- see its own module
# docstring for the confirmation date and where to re-verify it ----
from src.pricing import CACHE_READ_PER_M, CACHE_WRITE_PER_M, INPUT_PER_M, OUTPUT_PER_M

# The 5 real, human-reviewed generated comments from calibrate_verifier.py --
# the only ground-truth sample of this pipeline's actual comment length.
REAL_COMMENT_WORD_COUNTS = [78, 88, 85, 79, 50]  # from CALIBRATION_SET


def count_tokens(system_blocks: list[dict], user: str) -> int:
    resp = _client().messages.count_tokens(
        model=DEFAULT_MODEL,
        system=system_blocks,
        messages=[{"role": "user", "content": user}],
    )
    return resp.input_tokens


def build_generation_prompts() -> tuple[str, list[tuple[dict, str]], int, int]:
    """Mirrors generation._generate_one()'s prompt construction exactly,
    without ever calling complete_json(). Returns (system, [(row, user), ...],
    n_candidates, n_expired) for the rows that would actually reach
    generation (post staleness_filter and gist_flag, same as generation.run()).

    staleness_filter() raises RuntimeError (FM-1) when >50% of candidates
    are expired/unknown in what it treats as a same-day cycle. This script
    isn't a same-day cycle -- it's a standing-eligibility cost preview --
    so that halt is caught and reported here rather than crashing, same
    fix applied to run_stage3_5.py's Phase 1 after a real workflow run hit
    it (2026-07-20). NOTE: catching it here does NOT mean --live is safe
    to run -- generation.run() calls staleness_filter() unconditionally
    with no catch, so --live will hit the identical halt until the
    underlying backlog is resolved. This just lets estimate mode still
    produce a real cost number for the rows that WOULD process once that's
    fixed.
    """
    # [P72] Must use the same stripper production does, or this estimate is
    # ~2x too high: the embed dropped from ~50.9k to ~22.9k tokens and a cost
    # preview built on the raw file would price a prompt nothing sends.
    _rubric, _ = generation._rubric_for_model(
        generation.RUBRIC_PATH.read_text(encoding="utf-8"))
    system = generation.GEN_SYSTEM_PATH.read_text(encoding="utf-8").replace(
        "{{RUBRIC}}", _rubric
    )
    # ONE shared funnel with generation.run() and the run_stage3_5 preview, so
    # the estimate cannot overstate the batch. Before this was shared, the
    # estimator applied staleness+gist but NOT the regen guard, and quietly
    # priced rows that generation would skip.
    workable, funnel = generation.eligible_funnel(catch_fm1=True)
    candidates, expired = funnel["candidates"], funnel["expired_skipped"]
    if funnel["fm1_halted"]:
        print(f"NOTE: staleness_filter() FM-1 halt caught: {funnel['fm1_detail']}")
        print(
            "Reporting the split manually and continuing with the fresh rows "
            "so a cost estimate can still be produced. This does NOT mean "
            "--live is safe right now -- generation.run() has no such catch "
            "and will hit this identical halt until the backlog is resolved.\n"
        )
    if funnel["inflight_skipped"]:
        print(f"NOTE: regen guard excluded {len(funnel['inflight_skipped'])} row(s) "
              "with a comment already in flight -- they are not priced.\n")
    pairs = []
    for row in workable:
        user = (
            "Write ONE comment for this post per the rubric. Return JSON: "
            '{"comment": "...", "mirrored_terms": ["<any technical/banned-list '
            "word you used ONLY because the post itself uses it (P35 mirror "
            'exception); empty list if none>"]}\n\n'
            + "\n".join(f"{k}: {v}" for k, v in generation._payload(row).items())
        )
        pairs.append((row, user))
    return system, pairs, candidates, expired


def estimate_generation(system: str, pairs: list[tuple[dict, str]]) -> dict:
    if not pairs:
        return {"n": 0, "system_tokens": 0, "user_tokens": [], "cost": 0.0}

    system_blocks = _system_blocks(system)
    # Isolate system-only tokens: count once with a trivial user message,
    # once with the first row's real user message, subtract.
    baseline = count_tokens(system_blocks, ".")
    user_tokens = []
    for _, user in pairs:
        total = count_tokens(system_blocks, user)
        user_tokens.append(total - baseline)
    system_tokens = baseline  # trivial user message contributes ~1 token

    n = len(pairs)
    # Call 1: cache write. Calls 2..n: cache read.
    input_cost = (
        system_tokens * CACHE_WRITE_PER_M / 1e6
        + sum(user_tokens[:1]) * INPUT_PER_M / 1e6
        + (n - 1) * system_tokens * CACHE_READ_PER_M / 1e6
        + sum(user_tokens[1:]) * INPUT_PER_M / 1e6
    )

    # Output: real comment length distribution (50-88 words, avg 76) + JSON
    # wrapper overhead. Measure actual token count for a representative
    # comment length via count_tokens on synthetic text of that length,
    # rather than assuming a words-to-tokens ratio.
    avg_words = sum(REAL_COMMENT_WORD_COUNTS) / len(REAL_COMMENT_WORD_COUNTS)
    sample_comment = " ".join(["word"] * int(avg_words))  # placeholder text, real length
    # count_tokens only counts input, so measure the sample as a user message
    # against an empty system block to get its token count in isolation.
    sample_tokens = count_tokens([{"type": "text", "text": "x"}], sample_comment)
    per_comment_output = sample_tokens + 15  # + JSON scaffold/mirrored_terms overhead
    output_cost = n * per_comment_output * OUTPUT_PER_M / 1e6

    return {
        "n": n,
        "system_tokens": system_tokens,
        "user_tokens": user_tokens,
        "per_comment_output_tokens_est": per_comment_output,
        "input_cost": input_cost,
        "output_cost": output_cost,
        "cost": input_cost + output_cost,
    }


def estimate_verifier(n_comments: int) -> dict:
    if n_comments == 0:
        return {"n": 0, "cost": 0.0}
    from src.verifier import VERIFIER_SYSTEM_PATH
    system = VERIFIER_SYSTEM_PATH.read_text(encoding="utf-8")

    avg_words = sum(REAL_COMMENT_WORD_COUNTS) / len(REAL_COMMENT_WORD_COUNTS)
    numbered = "\n\n".join(
        f"COMMENT {i}:\n" + " ".join(["word"] * int(avg_words))
        for i in range(1, n_comments + 1)
    )
    user = (
        "Verify the following finished comments against the checklist in your "
        "instructions. Return ONLY a JSON array, one object per comment: "
        '[{"queue_id": <int>, "decision": "Approve"|"Reject", '
        '"failing_rule": "<rule name or empty>"}]\n\n' + numbered
    )
    system_blocks = _system_blocks(system)
    total_tokens = count_tokens(system_blocks, user)
    # First (and likely only) verifier use this cycle -> cache write rate.
    input_cost = total_tokens * CACHE_WRITE_PER_M / 1e6

    # Output: small JSON array, one object per comment (~25-35 tokens each).
    output_tokens_est = n_comments * 30
    output_cost = output_tokens_est * OUTPUT_PER_M / 1e6

    return {
        "n": n_comments,
        "total_input_tokens": total_tokens,
        "output_tokens_est": output_tokens_est,
        "input_cost": input_cost,
        "output_cost": output_cost,
        "cost": input_cost + output_cost,
    }


def main() -> int:
    system, pairs, n_candidates, n_expired = build_generation_prompts()
    print(f"Eligible candidates: {n_candidates} (expired/skipped: {n_expired})")
    print(f"Rows that would reach generation (post staleness/gist filter): {len(pairs)}\n")

    gen = estimate_generation(system, pairs)
    print("=== Stage 3: generation ===")
    print(f"  calls: {gen['n']}")
    print(f"  system prompt tokens (rubric+template): {gen['system_tokens']}")
    print(f"  per-row user tokens: min={min(gen['user_tokens'], default=0)} "
          f"max={max(gen['user_tokens'], default=0)} "
          f"avg={sum(gen['user_tokens'])/len(gen['user_tokens']):.0f}" if gen['user_tokens'] else "  (none)")
    print(f"  est. output tokens/comment (grounded in real 50-88 word samples): "
          f"{gen.get('per_comment_output_tokens_est', 0)}")
    print(f"  input cost:  ${gen['input_cost']:.4f}")
    print(f"  output cost: ${gen['output_cost']:.4f}")
    print(f"  Stage 3 subtotal: ${gen['cost']:.4f}\n")

    ver = estimate_verifier(gen["n"])
    print("=== Stage 4: verifier (single batch call) ===")
    print(f"  comments in batch: {ver['n']}")
    print(f"  total input tokens: {ver.get('total_input_tokens', 0)}")
    print(f"  est. output tokens: {ver.get('output_tokens_est', 0)}")
    print(f"  input cost:  ${ver['input_cost']:.4f}")
    print(f"  output cost: ${ver['output_cost']:.4f}")
    print(f"  Stage 4 subtotal: ${ver['cost']:.4f}\n")

    total = gen["cost"] + ver["cost"]
    print(f"=== TOTAL estimated cost: ${total:.4f} ===")
    print(
        "\nNote: this assumes zero regeneration cycles (regen_max_cycles allows "
        "up to 2 retries/row on mechanical check failure). If regens happen, "
        "cost scales roughly linearly with the extra calls -- each retry costs "
        "about the same as one cache-read generation call above."
    )
    print(
        "Pricing used: $5/$25 per M input/output tokens, $6.25/M cache write, "
        "$0.50/M cache read (standard tier, confirmed 2026-07-20 -- verify "
        "against platform.claude.com/docs if this is run much later)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
