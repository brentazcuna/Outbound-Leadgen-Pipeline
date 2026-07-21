"""Anthropic API wrapper. Three callers only: scoring, generation, verifier.
High reasoning effort on all three (this pipeline has produced subtle errors
under lighter reasoning: a wrong scoring patch, a batch that passed every
individual check while failing as a set)."""
from __future__ import annotations

import json
import os
import re

import anthropic

DEFAULT_MODEL = os.environ.get("CLAUDE_MODEL", "claude-opus-4-8")


def _client() -> anthropic.Anthropic:
    # max_retries pinned explicitly (== the current SDK default) so the billed
    # retry budget is auditable and can't drift with an SDK default change. A
    # failed request bills nothing, so this caps attempts, not cost; there is no
    # unbounded billed loop anywhere (regen is capped by regen_max_cycles).
    return anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"], max_retries=2)


def _system_blocks(system: str) -> list[dict]:
    """Explicit cache breakpoint on the system content, not automatic
    top-level cache_control. All three callers (scoring, generation,
    verifier) send a fixed system prompt (the rubric) with a varying user
    message -- automatic caching would place the breakpoint on the user
    message and never hit."""
    return [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]


def _send(system: str, user: str, max_tokens: int, model: str | None = None, effort: str | None = None):
    """Raw API call, exposed separately from complete() so callers that
    need the response object (e.g. usage.cache_read_input_tokens) can reach
    it without changing complete()'s return type. effort=None omits
    output_config entirely, leaving the API's own default (currently
    "high") in place -- existing callers never pass it."""
    kwargs = dict(
        model=model or DEFAULT_MODEL,
        max_tokens=max_tokens,
        system=_system_blocks(system),
        messages=[{"role": "user", "content": user}],
    )
    if effort is not None:
        kwargs["output_config"] = {"effort": effort}
    return _client().messages.create(**kwargs)


def complete(
    system: str, user: str, max_tokens: int = 8000, model: str | None = None, effort: str | None = None
) -> str:
    resp = _send(system, user, max_tokens, model, effort)
    return "".join(b.text for b in resp.content if b.type == "text")


_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def _extract_json(text: str) -> list | dict:
    """Pull the first PARSEABLE top-level JSON value out of a reply that may
    wrap it in prose. Pure function: no API call, so it is directly testable.

    Fixes two bugs that killed daily_cycle run 29827738067 at Stage 4 with
    'JSONDecodeError: Expecting value: line 1 column 2 (char 1)'. The traceback
    pointed at the json.loads(slice) line, not the fallback's bare raise, which
    proves the brackets balanced and the extracted slice simply was not JSON --
    i.e. the wrong span was extracted, not a truncated reply:

      1. The old scanner locked onto the FIRST '[' or '{' anywhere in the text.
         A reply opening with prose such as "Here are the decisions [see
         below]:" made it extract "[see below]" -- balanced, and not JSON.
         Now EVERY candidate opener is tried in order and the first span that
         actually parses wins.
      2. Depth counting ignored string literals, so a bracket inside a JSON
         string value (a comment quoting "[sic]", a failing_rule mentioning a
         brace) miscounted depth and cut the span in the wrong place. The
         scanner is now string- and escape-aware.

    On total failure it raises with an excerpt of the raw reply, because the
    old code discarded the text and left the Run_Log with no way to diagnose."""
    for start, opener in [(i, c) for i, c in enumerate(text) if c in "[{"]:
        closer = "]" if opener == "[" else "}"
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            c = text[i]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
                continue
            if c == '"':
                in_str = True
            elif c == opener:
                depth += 1
            elif c == closer:
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start : i + 1])
                    except json.JSONDecodeError:
                        break  # balanced but not JSON -> try the next opener
    raise ValueError(
        "No parseable JSON in model reply. Raw reply (first 500 chars): "
        + repr(text[:500])
    )


def complete_json(
    system: str, user: str, max_tokens: int = 8000, model: str | None = None, effort: str | None = None
) -> list | dict:
    """Completion that must be JSON. Strips code fences, then falls back to
    extracting the first parseable top-level JSON value if the model wrapped it
    in prose (see _extract_json)."""
    text = complete(system, user, max_tokens=max_tokens, model=model, effort=effort).strip()
    text = _FENCE_RE.sub("", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return _extract_json(text)
