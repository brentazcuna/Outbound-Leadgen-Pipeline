"""Anthropic API wrapper. Three callers only: scoring, generation, verifier.
Model claude-opus-5-5 at MEDIUM effort on every call (Brent, 2026-11-26).
Opus 5.5 always thinks -- it cannot be turned off, effort is the only
control -- so every call gets THINKING_HEADROOM_TOKENS added to the caller's
max_tokens: thinking counts against that cap, and without headroom it eats
the reply (run-stage3-5 run 45700736793 died exactly that way on the CLI).
PIPELINE_CLAUDE_MODEL / PIPELINE_CLAUDE_EFFORT env vars override both defaults
(prefixed: Claude Code exports its own CLAUDE_EFFORT, which would leak in).

TWO BACKENDS, one seam. Every Claude call in the pipeline goes through _send().
CLAUDE_BACKEND selects where it lands:
  - unset / "api": the Anthropic SDK, billed per token to ANTHROPIC_API_KEY.
  - "plan": the `claude -p` CLI, authenticated by CLAUDE_CODE_OAUTH_TOKEN, so
    the call draws on the Claude subscription's usage instead of the API bill.
Any other value raises: a typo must not silently fall back to the billed path.
Under "plan" the token counts still feed the cache accumulator, so Run_Log's
dollar figures become API-EQUIVALENT cost, not money spent; format_cache_note
says so whenever any call went through the plan."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from types import SimpleNamespace

import anthropic

DEFAULT_MODEL = os.environ.get("PIPELINE_CLAUDE_MODEL", "claude-opus-5-5")
# Applied in _send when a caller passes no effort, on BOTH backends (CLI
# --effort / API output_config.effort). "medium" is also Opus 5.5's own API
# default; sending it explicitly keeps the CLI from using its own setting.
DEFAULT_EFFORT = os.environ.get("PIPELINE_CLAUDE_EFFORT", "medium")
# Added to every caller's max_tokens so thinking cannot crowd out the reply.
# Bounded by the SDK's non-streaming guard (~21,333 max_tokens raises
# ValueError): the largest caller (scoring, 12000) + 8000 = 20000 stays under.
THINKING_HEADROOM_TOKENS = 8000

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
                "plan_calls": 0, "prefixes": {}}


def reset_cache_stats() -> None:
    _cache_stats.update(calls=0, read=0, write=0, uncached=0, out=0, plan_calls=0,
                        prefixes={})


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
    plan_calls = stats.get("plan_calls", 0)
    if plan_calls:
        # The priced figures downstream (pricing.price_snapshot) are computed
        # from these same token counts. For plan calls that is what the API
        # WOULD have charged, not a charge -- say so where the number is read.
        note += (f"; {plan_calls} of {calls} via plan "
                 "(API-equivalent cost, not billed)")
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


def _backend() -> str:
    """CLAUDE_BACKEND -> "api" | "plan". Unknown values raise rather than
    default: a misspelt "plan" falling back to the API would bill silently,
    which is the exact failure this switch exists to prevent."""
    raw = (os.environ.get("CLAUDE_BACKEND") or "").strip().lower()
    if raw in ("", "api"):
        return "api"
    if raw == "plan":
        return "plan"
    raise ValueError(f"CLAUDE_BACKEND must be 'api' or 'plan', got {raw!r}")


# Long enough for a thinking generation batch; a hung CLI must still end
# the cycle rather than eat the whole job timeout.
PLAN_TIMEOUT_SECS = 900


def _plan_cmd(claude_path: str, system_path: str, model: str | None,
              effort: str | None) -> list[str]:
    """PURE: the `claude -p` argv for one completion.

    --tools "" : no tools at all; this is a completion, not an agent.
    --strict-mcp-config with no --mcp-config: no MCP servers either.
    --no-session-persistence: nothing written to ~/.claude per call.
    No thinking switch: Opus 5.5 cannot disable thinking (the old
    alwaysThinkingEnabled=false setting is gone); _send adds
    THINKING_HEADROOM_TOKENS to the output cap instead.
    NOT --bare: bare mode accepts only ANTHROPIC_API_KEY, i.e. it would bill
    the API -- the opposite of why this backend exists.
    The user message is NOT in argv; it goes over stdin (size, and argv is
    visible in process listings)."""
    cmd = [claude_path, "-p", "--output-format", "json",
           "--system-prompt-file", system_path,
           "--model", model or DEFAULT_MODEL,
           "--tools", "",
           "--no-session-persistence",
           "--strict-mcp-config"]
    if effort is not None:
        cmd += ["--effort", effort]
    return cmd


def _plan_env(environ, max_tokens: int) -> dict:
    """PURE: the child's environment. ANTHROPIC_API_KEY is REMOVED -- the CLI
    prefers an API key over the OAuth token when both are present, and
    daily_cycle sets it for the api backend, so leaving it would quietly bill
    the API while the run claimed plan usage."""
    env = {k: v for k, v in environ.items() if k != "ANTHROPIC_API_KEY"}
    env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = str(max_tokens)
    return env


def _parse_plan_output(stdout: str, returncode: int, stderr: str = "") -> dict:
    """PURE: the CLI's --output-format json result object, or a raise that
    carries enough of the output to diagnose from Run_Log (a plan usage-limit
    hit lands here as is_error with the limit message in `result`)."""
    text = (stdout or "").strip()
    data = None
    for candidate in (text, text.splitlines()[-1] if text else ""):
        try:
            data = json.loads(candidate)
            break
        except json.JSONDecodeError:
            continue
    if not isinstance(data, dict):
        raise RuntimeError(
            f"claude -p returned no JSON result (exit {returncode}). "
            f"stdout: {text[:300]!r} stderr: {(stderr or '')[:300]!r}")
    if returncode != 0 or data.get("is_error"):
        raise RuntimeError(
            f"claude -p failed (exit {returncode}, subtype "
            f"{data.get('subtype')!r}): {str(data.get('result'))[:300]!r} "
            f"stderr: {(stderr or '')[:300]!r}")
    if not isinstance(data.get("result"), str):
        raise RuntimeError(f"claude -p result is not text: {str(data)[:300]!r}")
    return data


def _send_via_plan(system: str, user: str, max_tokens: int,
                   model: str | None = None, effort: str | None = None):
    """Same contract as the SDK path: returns an object with .content (text
    blocks) and .usage, and records usage in the cache accumulator."""
    claude_path = shutil.which("claude")  # resolves claude.cmd on Windows
    if not claude_path:
        raise RuntimeError("CLAUDE_BACKEND=plan but the `claude` CLI is not on PATH")
    # Empty cwd: the CLI loads CLAUDE.md / project settings from its cwd, and
    # the repo's CLAUDE.md must never leak into a pipeline prompt.
    with tempfile.TemporaryDirectory(prefix="claude_plan_") as tmp:
        system_path = os.path.join(tmp, "system.md")
        with open(system_path, "w", encoding="utf-8") as f:
            f.write(system)
        proc = subprocess.run(
            _plan_cmd(claude_path, system_path, model, effort),
            input=user, capture_output=True, text=True, encoding="utf-8",
            cwd=tmp, env=_plan_env(os.environ, max_tokens),
            timeout=PLAN_TIMEOUT_SECS)
    data = _parse_plan_output(proc.stdout, proc.returncode, proc.stderr)
    u = data.get("usage") or {}
    usage = SimpleNamespace(
        cache_read_input_tokens=u.get("cache_read_input_tokens", 0),
        cache_creation_input_tokens=u.get("cache_creation_input_tokens", 0),
        input_tokens=u.get("input_tokens", 0),
        output_tokens=u.get("output_tokens", 0))
    _note_usage(system, usage)
    _cache_stats["plan_calls"] += 1
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=data["result"])], usage=usage)


def _send(system: str, user: str, max_tokens: int, model: str | None = None, effort: str | None = None):
    """Raw API call, exposed separately from complete() so callers that
    need the response object (e.g. usage.cache_read_input_tokens) can reach
    it without changing complete()'s return type. effort=None means
    DEFAULT_EFFORT ("medium"); max_tokens is the caller's REPLY budget and
    THINKING_HEADROOM_TOKENS is added on top before either backend sees it.

    CLAUDE_BACKEND=plan routes the same call through `claude -p` (see
    _send_via_plan); the return shape is identical either way."""
    effort = effort or DEFAULT_EFFORT
    max_tokens = max_tokens + THINKING_HEADROOM_TOKENS
    if _backend() == "plan":
        return _send_via_plan(system, user, max_tokens, model, effort)
    # Never send thinking / temperature / top_p: each is a 400 on Opus 5.5.
    kwargs = dict(
        model=model or DEFAULT_MODEL,
        max_tokens=max_tokens,
        system=_system_blocks(system),
        messages=[{"role": "user", "content": user}],
        output_config={"effort": effort},
    )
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
