"""Anthropic API wrapper. Three callers only: scoring, generation, verifier.
High reasoning effort on all three (this pipeline has produced subtle errors
under lighter reasoning: a wrong scoring patch, a batch that passed every
individual check while failing as a set)."""
from __future__ import annotations

import hashlib
import json
import os
import re

import anthropic

DEFAULT_MODEL = os.environ.get("CLAUDE_MODEL", "claude-opus-4-8")

# Prompt-cache accounting. Same lifecycle as the sheets/apify retry stats: a
# module-level accumulator, reset by main.py at cycle start, snapshotted into
# Run_Log notes at cycle end.
#
# WHY THIS EXISTS. The cache economics are asymmetric: a read costs 0.1x base
# input, but a WRITE costs 1.25x -- MORE than not caching at all. So a silent
# invalidator does not merely fail to save money, it costs more than having no
# cache, and the two cases are indistinguishable from the outside. _send() has
# been returning these fields since the breakpoint was added and nothing had
# ever read them, so which case we were in was simply unknown.
_cache_stats = {"calls": 0, "read": 0, "write": 0, "uncached": 0, "out": 0,
                "prefixes": {}}


def reset_cache_stats() -> None:
    _cache_stats.update(calls=0, read=0, write=0, uncached=0, out=0, prefixes={})


def snapshot_cache_stats() -> dict:
    # "prefixes" is copied out rather than aliased, for the same reason
    # sheets.snapshot_retry_stats() copies by_status: the caller formats it
    # while later calls may still be mutating ours.
    return dict(_cache_stats,
                prefixes={k: dict(v) for k, v in _cache_stats["prefixes"].items()})


def cache_stats_delta(before: dict, after: dict) -> dict:
    """PURE: subtract two snapshot_cache_stats() dicts, class by class (#280).

    Lets a caller attribute Anthropic spend to a SPAN of calls (one pipeline
    stage) rather than the whole cycle, without adding any instrumentation
    inside this module -- the accumulator stays a single process-global
    counter, reset once per cycle by main.daily(). A caller snapshots before a
    stage, runs it, snapshots after, and passes both here; the result feeds
    straight into pricing.price_snapshot(), which reads exactly this shape
    ("read"/"write"/"uncached"/"out").

    Only the four PRICED classes are subtracted. "calls" and "prefixes" are
    dropped, not subtracted -- "prefixes" is keyed by content hash and a
    per-key subtraction would go negative for any prefix seen before the
    span and not during it (e.g. a repeated system prompt whose count didn't
    move this stage), which is meaningless. Nothing downstream needs a
    per-stage prefix breakdown; the cycle-level note (format_cache_note)
    already covers that from the un-diffed snapshot."""
    return {
        "read": after.get("read", 0) - before.get("read", 0),
        "write": after.get("write", 0) - before.get("write", 0),
        "uncached": after.get("uncached", 0) - before.get("uncached", 0),
        "out": after.get("out", 0) - before.get("out", 0),
    }


def _usage_field(usage, name: str) -> int:
    """Absent or None on some response paths. Crashing a cycle to collect a
    diagnostic would be strictly worse than the missing diagnostic."""
    return getattr(usage, name, 0) or 0


def _note_usage(system: str, usage) -> None:
    read = _usage_field(usage, "cache_read_input_tokens")
    _cache_stats["calls"] += 1
    _cache_stats["read"] += read
    _cache_stats["write"] += _usage_field(usage, "cache_creation_input_tokens")
    # NB: the API's input_tokens is the UNCACHED remainder, not the whole
    # prompt -- total prompt = input_tokens + cache_creation + cache_read.
    _cache_stats["uncached"] += _usage_field(usage, "input_tokens")
    _cache_stats["out"] += _usage_field(usage, "output_tokens")
    # Keyed by content hash, not by caller: _send() cannot tell whether it is
    # serving scoring, generation, the P54 repair prompt or the verifier, and
    # those are four DISTINCT cache prefixes. The per-prefix read count is what
    # names WHICH prompt is cold when the aggregate hit rate looks bad.
    key = hashlib.sha256(system.encode("utf-8")).hexdigest()[:6]
    entry = _cache_stats["prefixes"].setdefault(
        key, {"chars": len(system), "calls": 0, "read": 0})
    entry["calls"] += 1
    entry["read"] += read


def _fmt_tokens(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def format_cache_note(stats: dict) -> str:
    """PURE: the Run_Log note for one cycle's prompt-cache behavior. No API
    call, so it is directly testable (same contract as _extract_json below).

    Returns "" when no call was made. That is the honest reading -- a cycle
    that called nothing has nothing to report -- and it also keeps the offline
    suites, which monkeypatch complete_json so _send() never fires, from
    growing a note that asserts on zeros."""
    calls = stats.get("calls", 0)
    if not calls:
        return ""
    read, write = stats.get("read", 0), stats.get("write", 0)
    uncached, out = stats.get("uncached", 0), stats.get("out", 0)
    # Denominator is every input token billed, NOT read+write. A prompt that
    # never reaches the cache at all lands in `uncached`, and excluding it
    # would report a healthy hit rate for a cache nothing is using.
    billed_in = read + write + uncached
    hit = f"{read / billed_in:.0%}" if billed_in else "n/a"
    note = (f"cache: {calls} calls, {hit} hit ({_fmt_tokens(read)} read / "
            f"{_fmt_tokens(write)} write / {_fmt_tokens(uncached)} uncached in, "
            f"{_fmt_tokens(out)} out)")
    cold = sorted(f"{p['chars']}ch x{p['calls']}"
                  for p in stats.get("prefixes", {}).values() if not p["read"])
    if cold:
        note += "; cold prefix " + ", ".join(cold) + " never read"
    return note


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


# ---------------------------------------------------------------------------
# Plan-usage backend (PROBE BRANCH ONLY, not merged). CLAUDE_BACKEND=plan routes
# every call through the `claude -p` CLI, which bills the logged-in Claude Code
# plan instead of ANTHROPIC_API_KEY. Unset / "api" = the billed API (default).
# Anything else raises: a typo must not silently fall back to the billed API.
#
# Deliberate choices:
#   * ANTHROPIC_API_KEY is REMOVED from the child env -- with it present the CLI
#     would bill the API, which defeats the point. --bare is NOT used for the
#     same reason (it only accepts ANTHROPIC_API_KEY).
#   * --system-prompt-file REPLACES Claude Code's own system prompt, so the
#     model sees the same rubric text the API path sends; --tools "" gives it
#     no tools; cwd is an empty temp dir so no project CLAUDE.md is loaded.
#   * max_tokens and effort are NOT forwarded (the CLI has no equivalent flag
#     wired here). Known gap, stated rather than implied.
# ---------------------------------------------------------------------------
def _plan_backend() -> bool:
    v = os.environ.get("CLAUDE_BACKEND", "").strip().lower()
    if v in ("", "api"):
        return False
    if v == "plan":
        return True
    raise ValueError(f"CLAUDE_BACKEND={v!r}: expected 'api' or 'plan'")


class _PlanBlock:
    type = "text"

    def __init__(self, text: str):
        self.text = text


class _PlanResp:
    def __init__(self, text: str, usage: dict, raw: dict):
        self.content = [_PlanBlock(text)]
        self.usage = type("PlanUsage", (), dict(usage or {}))()
        self.raw = raw


def _send_via_plan(system: str, user: str, model: str | None):
    import subprocess
    import tempfile
    workdir = tempfile.mkdtemp(prefix="plan_call_")
    sp = os.path.join(workdir, "system_prompt.md")
    with open(sp, "w", encoding="utf-8") as f:
        f.write(system)
    import shutil
    cmd = [shutil.which("claude") or "claude", "-p", "--output-format", "json",
           "--system-prompt-file", sp, "--model", model or DEFAULT_MODEL,
           "--tools", "", "--no-session-persistence"]
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    p = subprocess.run(cmd, input=user, capture_output=True, text=True,
                       timeout=900, env=env, cwd=workdir)
    try:
        data = json.loads(p.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"claude -p exit {p.returncode}, non-JSON stdout "
                           f"{p.stdout[:300]!r} stderr {p.stderr[:500]!r}")
    if p.returncode != 0 or data.get("is_error"):
        raise RuntimeError(f"claude -p failed (exit {p.returncode}): "
                           f"{str(data.get('result'))[:500]!r} stderr {p.stderr[:300]!r}")
    resp = _PlanResp(data.get("result") or "", data.get("usage") or {}, data)
    _note_usage(system, resp.usage)
    return resp


def _send(system: str, user: str, max_tokens: int, model: str | None = None, effort: str | None = None):
    """Raw API call, exposed separately from complete() so callers that
    need the response object (e.g. usage.cache_read_input_tokens) can reach
    it without changing complete()'s return type. effort=None omits
    output_config entirely, leaving the API's own default (currently
    "high") in place -- existing callers never pass it."""
    if _plan_backend():
        return _send_via_plan(system, user, model)
    kwargs = dict(
        model=model or DEFAULT_MODEL,
        max_tokens=max_tokens,
        system=_system_blocks(system),
        messages=[{"role": "user", "content": user}],
    )
    if effort is not None:
        kwargs["output_config"] = {"effort": effort}
    resp = _client().messages.create(**kwargs)
    _note_usage(system, resp.usage)
    return resp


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
