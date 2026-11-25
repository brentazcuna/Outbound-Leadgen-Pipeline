"""Single reviewed home for this pipeline's dollar-cost figures (#277).

WHY THIS EXISTS. Anthropic per-token pricing for the model this pipeline
runs was declared THREE times before this module existed --
estimate_stage3_5_cost.py, score_roster_sample.py and rescore_sample.py each
carried their own copy of INPUT_PER_M / OUTPUT_PER_M / CACHE_WRITE_PER_M /
CACHE_READ_PER_M, all agreeing today only because someone remembered to keep
them in sync by hand. COST_PER_POST_USD had the same problem in miniature
before P89 (see the note on that constant below) and was fixed the same
way: one declaration, everyone else imports. This module generalizes that
fix to all four per-token rates and gives them a pure pricing function so a
caller with a token-usage snapshot never has to re-derive the arithmetic
either.

PURE. No I/O, no sheet reads, no network. Safe to import from anywhere in
this repo, including scripts that are deliberately forbidden from importing
the sheets module (e.g. score_roster_sample.py) -- importing this module
cannot drag sheets in behind it.

Opus 4.8 figures confirmed 2026-08-20 under ticket #271 against
https://platform.claude.com/docs/en/about-claude/pricing (that ticket carries
the full research write-up). Moved to claude-opus-5-5 on 2026-11-26 when the
pipeline switched models ($4 / $20 per MTok, cache read $0.20 = 0.05x,
5-minute cache write 1.25x = $5.00). Verify there again before trusting these figures
for an actual go/no-go spend decision if much time has passed. Anthropic's
pricing can change; this file does not watch for that.
"""
from __future__ import annotations

MODEL = "claude-opus-5-5"

# Standard tier, per million tokens.
INPUT_PER_M = 4.00
OUTPUT_PER_M = 20.00
# A 5-minute ephemeral cache WRITE costs MORE than uncached input (1.25x) --
# see src/claude_api.py's own note on this asymmetry. A cache READ costs far
# less (0.05x on Opus 5.5). Collapsing the three input classes into one rate would misprice
# anything that ever touches the cache, which is why price_snapshot() below
# sums each class at its own rate rather than lumping them.
CACHE_WRITE_PER_M = 5.00
CACHE_READ_PER_M = 0.20

# Vendor (Apify) pay-per-event schedule, confirmed 2026-08-12: post $0.002 +
# main profile $0.002. THE ONLY DECLARATION as of P89 -- scrape_probe.py and
# keyword_yield.py both import it rather than redeclaring; keyword_yield's
# import chain runs keyword_yield -> scrape_probe -> here.
COST_PER_POST_USD = 0.004


def price_snapshot(stats: dict) -> float:
    """Price a src.claude_api token-usage snapshot (or delta between two
    snapshots) in USD. Accepts the shape snapshot_cache_stats() returns --
    keys "read", "write", "uncached", "out" (cache-read, cache-write,
    uncached-input and output token counts respectively; "calls" and
    "prefixes" are ignored if present). Missing keys default to 0, so a
    caller can pass a delta dict that only names the classes that moved.

    Sums EACH of the four token classes at its OWN per-M rate -- never lumps
    the three input classes (read/write/uncached) into one "input" rate.
    That would be wrong in both directions at once: a cache write costs 1.25x
    uncached input, a cache read costs 0.1x, and a snapshot that mixes all
    three under a single average rate would misprice any call that touches
    the cache at all, which in this pipeline is every call after the first
    in a batch."""
    read = stats.get("read", 0)
    write = stats.get("write", 0)
    uncached = stats.get("uncached", 0)
    out = stats.get("out", 0)
    return (
        read * CACHE_READ_PER_M
        + write * CACHE_WRITE_PER_M
        + uncached * INPUT_PER_M
        + out * OUTPUT_PER_M
    ) / 1_000_000
