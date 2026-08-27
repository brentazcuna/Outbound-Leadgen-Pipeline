"""Post-aware, ADVISORY, report-only comment judge (#360, seam 4a of #356).

WHAT THIS IS. The one thing nothing else in the pipeline does: score a
FINISHED comment against ITS post and the rubric it was written to. The
verifier is post-blind BY DESIGN (P50/P71 -- its API call sees only
prompts/verifier_system.md and the comments, never the post, never the
score), so "is this comment good FOR THIS POST?" has never had an automated
signal -- only a human read of ~3 Generation_Probe rows. This module is that
signal, and nothing more than a signal.

ADVISORY AND REPORT-ONLY, FOREVER. This never feeds accept/drop/gate/breaker.
It is calibrated AGAINST the existing human columns (Hits_The_Mark), it does
not replace them: the module's verdict is a machine opinion logged next to the
human's, so their agreement can be measured (#361), not a source of truth that
retires the human read. Same posture the whole harness takes toward quality
(probe_generation.py leaves Hits_The_Mark BLANK for a person). If anyone ever
wants this in the posting ladder, that is a NEW decision that reverses P55/P71,
not a config flip -- the module has no gate to turn on.

NOT A FIFTH SURFACE. This module states NO comment rules of its own. It reads
the rubric_text PASSED IN by the caller (the same embedded rubric the
generator received, via generation._rubric_for_model) and asks the model to
apply THAT. The four model-facing surfaces
(rubrics/comment_rubric_v1_XX.md, prompts/generation_system.md,
prompts/repair_system.md, prompts/verifier_system.md) that
surface_preflight.check_surfaces() holds in parity are unchanged and this file
is deliberately NOT added to that set: a surface is something that STATES a
rule that must stay in lock-step with the others, and a judge that receives
the rubric as call-time DATA states nothing to keep in parity. The judge's
own framing (JUDGE_FRAMING below) carries the TASK -- "score fit against the
rubric below" -- and no comment rule, and no worked positive example comment
(P61: a positive example in a model-facing surface becomes a template; a task
framing that showed a good comment would teach the judge what a high score
looks like by example, which is the same failure).

UNIT-TESTABLE, NEVER BILLS IN THE SUITE. The model call is INJECTED as `send`.
`judge_comment(..., send=fake)` runs the whole build/parse path with a fake
response and never touches the network -- the tests do exactly this. The
default `send` (used only by the confirm-gated probe wiring, #361) is a thin
wrapper over claude_api.complete; importing this module bills nothing and
calling judge_comment bills only if the real default send actually fires.

DEGRADES, NEVER RAISES ON A BAD RESPONSE. A malformed, empty, or missing
(None) model response resolves to a BLANK/undeclared verdict -- exactly the
posture probe_generation.resolve_closer_family takes toward a malformed
`closer_move`: a bad field is DATA ABOUT the model's output, not a reason to
crash the offline run. A blank verdict is honestly distinguishable from a real
one (`declared` is False, `score` is None), so a parse failure can never be
silently logged as a low score.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from .claude_api import _FENCE_RE, _extract_json, complete
from .generation import P46_WHITELIST

# Default model + token ceiling for the DEFAULT send only. Tests inject their
# own `send` and never reach these. max_tokens is small on purpose: the judge
# returns a bounded int and a short rationale, not a comment.
JUDGE_MODEL = "claude-opus-4-8"
JUDGE_MAX_TOKENS = 600

# The bounded score domain. 1 (this comment does not fit the post) .. 5 (it
# fits the post squarely, per the rubric). Anything the model returns outside
# this closed range -- a 0, a 7, a float, a string, a missing key -- is
# UNDECLARED, not clamped: silently clamping a 7 to 5 would invent a verdict
# the model did not give, the same reason resolve_closer_family treats an
# out-of-range family as undeclared rather than snapping it to the nearest
# legal one.
JUDGE_SCORE_MIN = 1
JUDGE_SCORE_MAX = 5

# The post fields the judge is allowed to see. A SUBSET of the generator's own
# P46 whitelist (the judge needs what the post IS and who wrote it, not the
# score or the ACTION tier, which are pipeline bookkeeping the fit question
# does not turn on). Sourced from P46_WHITELIST so it cannot list a field the
# generator was never given -- the judge must never grade a comment on context
# the writer did not have.
_JUDGE_POST_FIELDS = [
    f for f in ("Post_Text", "Author_Name", "Author_Headline", "Post_URL")
    if f in P46_WHITELIST
]

# The judge's TASK framing. States what to do and the output contract; states
# NO comment rule (those all arrive in rubric_text) and shows NO example
# comment (P61). "{{RUBRIC}}" is substituted with the passed-in rubric_text by
# build_judge_system, and the substitution is asserted there.
JUDGE_FRAMING = (
    "You are an ADVISORY quality judge for LinkedIn comments. You are shown a "
    "post and ONE finished comment written for it. Judge how well the comment "
    "fits THAT post, applying ONLY the rubric reproduced below -- do not import "
    "any standard of your own.\n\n"
    f"Return a bounded score on an integer scale from {JUDGE_SCORE_MIN} to "
    f"{JUDGE_SCORE_MAX}, where {JUDGE_SCORE_MIN} means the comment does not fit "
    f"the post and {JUDGE_SCORE_MAX} means it fits squarely per the rubric, "
    "plus one short sentence of rationale.\n\n"
    "Return ONLY JSON: {\"score\": <integer "
    f"{JUDGE_SCORE_MIN}-{JUDGE_SCORE_MAX}>, "
    "\"rationale\": \"<one short sentence>\"}\n\n"
    "=== RUBRIC (the ONLY standard to apply) ===\n"
    "{{RUBRIC}}\n"
    "=== END RUBRIC ===\n"
)

# The user-message contract. The post payload followed by the comment. Kept
# separate from JUDGE_FRAMING (which is the cacheable system prompt carrying
# the rubric) so the rubric is the stable cache prefix and only the per-comment
# payload varies -- the same split claude_api._system_blocks relies on for all
# three production callers.
JUDGE_USER_CONTRACT = (
    "Score how well the COMMENT below fits its POST, per the rubric. "
    "Return ONLY the JSON described."
)


@dataclass(frozen=True)
class JudgeVerdict:
    """One judge result. `declared` is the honest gate: a blank verdict
    (malformed/empty/missing response) has declared=False and score=None, and
    is never mistaken for a real low score. `rationale` is "" when undeclared.
    `raw` keeps the model's original reply text for the probe log so a human
    reconciling a surprising verdict can read what the model actually said."""

    score: int | None
    rationale: str
    declared: bool
    raw: str = ""


UNDECLARED = JudgeVerdict(score=None, rationale="", declared=False, raw="")


def build_judge_system(rubric_text: str) -> str:
    """The judge's system prompt: the task framing with the PASSED-IN rubric
    substituted in. Asserts the substitution actually happened, the same
    discipline probe_generation.build_system uses -- a renamed or missing
    "{{RUBRIC}}" placeholder must fail LOUD here, never ship a judge scoring
    against no rubric at all. Refuses an empty rubric_text for the same reason:
    a judge with no standard is not advisory, it is noise."""
    if not (rubric_text or "").strip():
        raise ValueError(
            "build_judge_system: empty rubric_text -- refusing to build a "
            "judge prompt with no standard to apply."
        )
    substituted = JUDGE_FRAMING.replace("{{RUBRIC}}", rubric_text)
    if "{{RUBRIC}}" in substituted or len(substituted) <= len(JUDGE_FRAMING):
        raise ValueError(
            "build_judge_system: '{{RUBRIC}}' substitution did not happen -- "
            "refusing to send a judge prompt with no rubric in it."
        )
    return substituted


def build_judge_user(post_row: dict, comment: str) -> str:
    """The judge's user message: the whitelisted post fields, then the finished
    comment. Post-aware BY CONSTRUCTION -- this is the whole point of the module
    and the one thing the post-blind verifier cannot do. Reads post_row over
    _JUDGE_POST_FIELDS with .get (a missing field renders blank rather than
    raising: a judge run is an offline measurement over whatever rows exist, not
    a production path that should abort on one thin row)."""
    payload = "\n".join(f"{k}: {post_row.get(k, '')}" for k in _JUDGE_POST_FIELDS)
    return (
        JUDGE_USER_CONTRACT
        + "\n\n=== POST ===\n"
        + payload
        + "\n\n=== COMMENT ===\n"
        + (comment or "")
    )


def _coerce_score(value: object) -> int | None:
    """PURE. Returns `value` as an int only if it is an integer already IN the
    closed [JUDGE_SCORE_MIN, JUDGE_SCORE_MAX] range; otherwise None. bool is an
    int subclass and is rejected (True == 1 must not read as a score). A float
    -- even 4.0 -- is rejected rather than truncated: the contract asks the
    model for an integer, and honoring a float would be honoring an off-contract
    reply. Same posture as resolve_closer_family: out-of-domain is undeclared,
    not coerced to the nearest legal value."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and JUDGE_SCORE_MIN <= value <= JUDGE_SCORE_MAX:
        return value
    return None


def parse_judge(text: object) -> JudgeVerdict:
    """PURE. Turns a raw model reply into a JudgeVerdict, degrading to
    UNDECLARED on ANYTHING malformed -- None, "", non-JSON, JSON that is not an
    object, a missing/out-of-range score. Never raises. Reuses claude_api's
    fence-strip and _extract_json so the judge parses replies exactly the way
    the three production callers do (prose-wrapped JSON, code fences), rather
    than reimplementing a weaker parser that would disagree with production on
    the same text."""
    if not isinstance(text, str) or not text.strip():
        return UNDECLARED
    stripped = _FENCE_RE.sub("", text.strip()).strip()
    try:
        obj = json.loads(stripped)
    except json.JSONDecodeError:
        try:
            obj = _extract_json(stripped)
        except ValueError:
            return UNDECLARED
    if not isinstance(obj, dict):
        return UNDECLARED
    score = _coerce_score(obj.get("score"))
    if score is None:
        return UNDECLARED
    rationale = obj.get("rationale")
    rationale = rationale.strip() if isinstance(rationale, str) else ""
    return JudgeVerdict(score=score, rationale=rationale, declared=True, raw=text)


def _default_send(system: str, user: str) -> str:
    """The real, billed send. Used ONLY by the confirm-gated probe wiring
    (#361); tests inject their own `send` and never reach this. Thin wrapper
    over claude_api.complete so the judge shares the pipeline's one API path
    (cache accounting, retries) rather than opening a second one."""
    return complete(system, user, max_tokens=JUDGE_MAX_TOKENS, model=JUDGE_MODEL)


def judge_comment(post_row: dict, comment: str, rubric_text: str,
                  send=_default_send) -> JudgeVerdict:
    """Score one finished `comment` against its `post_row` and `rubric_text`.

    `send` is an injected callable (system, user) -> reply text; it defaults to
    the real billed call and is replaced with a fake in every test, so this
    function is fully exercisable with no network. Returns a JudgeVerdict:
    declared with a bounded score + short rationale on a well-formed reply,
    UNDECLARED (never raising) on a malformed/empty/missing one.

    Advisory and report-only -- the returned verdict is a signal to log next to
    the human's, never a gate. See the module docstring."""
    system = build_judge_system(rubric_text)
    user = build_judge_user(post_row, comment)
    reply = send(system, user)
    return parse_judge(reply)
