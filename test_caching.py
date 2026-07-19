"""Standalone check for Anthropic prompt caching on the explicit system
breakpoint added in src/claude_api.py. NOT part of the pipeline -- not
imported by tests_logic.py, not wired into any workflow.

Calls the real src.claude_api._send() twice in a row with the real scoring
rubric (src.scoring.build_system_prompt()) as the system prompt and a
short, cheap user message. Expected:
  - Call 1: usage.cache_creation_input_tokens > 0 (cache written)
  - Call 2: usage.cache_read_input_tokens > 0, close to the rubric's token
    count (cache hit)

LIVE CALL: requires ANTHROPIC_API_KEY, makes 2 real API requests. Two short
completions off a cached ~19k-token system prompt -- should cost well under
$0.10 total.

Run: python3 test_caching.py
"""
from __future__ import annotations

import sys

sys.path.insert(0, ".")
from src.claude_api import _send
from src.scoring import build_system_prompt

USER_MESSAGE = "Reply with exactly one word: OK"


def run_once(label: str, system: str) -> None:
    resp = _send(system, USER_MESSAGE, max_tokens=10)
    usage = resp.usage
    print(f"{label}:")
    print(f"  input_tokens               = {usage.input_tokens}")
    print(f"  cache_creation_input_tokens = {getattr(usage, 'cache_creation_input_tokens', None)}")
    print(f"  cache_read_input_tokens     = {getattr(usage, 'cache_read_input_tokens', None)}")
    print(f"  output_tokens               = {usage.output_tokens}")
    print()


def main() -> int:
    system = build_system_prompt()
    print(f"System prompt (scoring rubric): {len(system.split())} words\n")

    run_once("Call 1 (expect cache_creation_input_tokens > 0)", system)
    run_once("Call 2 (expect cache_read_input_tokens > 0, close to rubric size)", system)
    return 0


if __name__ == "__main__":
    sys.exit(main())
