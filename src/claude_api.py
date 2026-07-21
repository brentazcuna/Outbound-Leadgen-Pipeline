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


def complete_json(
    system: str, user: str, max_tokens: int = 8000, model: str | None = None, effort: str | None = None
) -> list | dict:
    """Completion that must be JSON. Strips code fences, extracts the first
    top-level JSON array/object if the model wrapped it in prose."""
    text = complete(system, user, max_tokens=max_tokens, model=model, effort=effort).strip()
    text = _FENCE_RE.sub("", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = min(
            (i for i in (text.find("["), text.find("{")) if i >= 0), default=-1
        )
        if start < 0:
            raise
        depth = 0
        opener = text[start]
        closer = "]" if opener == "[" else "}"
        for i in range(start, len(text)):
            if text[i] == opener:
                depth += 1
            elif text[i] == closer:
                depth -= 1
                if depth == 0:
                    return json.loads(text[start : i + 1])
        raise
