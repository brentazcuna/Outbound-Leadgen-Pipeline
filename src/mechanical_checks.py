"""Code-checkable comment rules (comment_rubric v1.6.2). The verifier's
capacity is spent on judgment calls only; anything mechanical fails HERE and
goes back to Stage 3's regeneration budget without an API call.

Split of responsibility, stated honestly:
- CODE (this module): word count, exclamation ban, dash-interruption
  whitespace test, sentence caps, banned vocabulary (list check only), one
  question max, "Great post"/sycophancy opener, "model" ban, HU-name ban,
  we/our company framing patterns, run-level length clustering, and
  cross-run closer-scaffold novelty [P57].
- VERIFIER (meaning-level, cannot be regexed): pitch guard in substance,
  P52 five-part Hormozi test, P40/P49 teacher-uniformity boundary, P35.4
  anchored say-it-out-loud, P53 milestone forward-line arguability, register
  classification, hook/language-pattern shape reuse, closer distribution.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

DASH_INTERRUPTION_RE = re.compile(r"\s[-\u2010-\u2015\u2212]\s|\s[-\u2010-\u2015\u2212]\w|\w[-\u2010-\u2015\u2212]\s")
# Whitespace test: a dash glyph with a space on EITHER side is a separator.
# Bound on both sides (drop-off, K-3, 26-27) is spelling and fine.

BANNED_VOCAB = [
    "mechanism", "cohere", "coherence", "byproduct", "efficacy", "paradigm",
    "leverage", "utilize", "modality", "pedagogy", "pedagogical",
]  # non-exhaustive by design (P43); mirror exception is verifier's call, so
   # the code check only hard-fails words that are never author-mirrorable.

HU_NAME_RE = re.compile(r"huddle\s*up|huddleup", re.IGNORECASE)
WE_OUR_PITCH_RE = re.compile(r"\b(we|our)\s+(help|work with|partner|offer|provide|build)\b", re.IGNORECASE)
SYCOPHANT_OPENER_RE = re.compile(r"^\s*(great|awesome|amazing|fantastic|love this)\b", re.IGNORECASE)


@dataclass
class CheckResult:
    ok: bool
    failures: list[str] = field(default_factory=list)


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.?!])\s+", text.strip())
    return [p for p in parts if p]


def check_comment(text: str, mirrored_terms: set[str] | None = None) -> CheckResult:
    """mirrored_terms: banned/technical words the GENERATOR declared as
    mirroring the post's own vocabulary (P35 mirror exception). Only the
    generator sees the post, so only it can make that call; declarations are
    logged to the run summary per the rubric's own requirement. Undeclared
    banned words remain hard failures."""
    mirrored = {t.strip().lower() for t in (mirrored_terms or set())}
    fails: list[str] = []
    words = text.split()
    if not (20 <= len(words) <= 150):
        fails.append(f"P36 length: {len(words)} words (20-150 required)")
    if "!" in text:
        fails.append("P27 exclamation point")
    if DASH_INTERRUPTION_RE.search(text):
        # re-test with bound-both-sides exemption
        stripped = re.sub(r"(?<=\w)[-\u2010-\u2015](?=\w)", "", text)
        if re.search(r"[-\u2010-\u2015\u2212]", stripped):
            fails.append("P34 dash-separated clause interruption")
    if text.count("?") > 1:
        fails.append("one question max")
    if SYCOPHANT_OPENER_RE.match(text):
        fails.append("sycophantic opener")
    if re.search(r"\bmodel\b", text, re.IGNORECASE):
        fails.append('banned word "model" (use "approach")')
    if HU_NAME_RE.search(text):
        fails.append("HARD RULE 1: names HuddleUp")
    if WE_OUR_PITCH_RE.search(text):
        fails.append("P51 pitch guard: we/our company framing")
    for w in BANNED_VOCAB:
        if w in mirrored:
            continue  # declared mirror exception; logged upstream, not a fail
        if re.search(rf"\b{w}\b", text, re.IGNORECASE):
            fails.append(f"P35 banned vocabulary: {w}")
    sents = _sentences(text)
    if any(len(s.split()) > 20 for s in sents):
        fails.append("P35.2 sentence over 20 words")
    if sents and not any(len(s.split()) <= 8 for s in sents):
        fails.append("P35.2 no sentence of 8 words or fewer")
    return CheckResult(ok=not fails, failures=fails)


def check_run_lengths(texts: list[str]) -> CheckResult:
    """P36 run-level: word counts must vary; clustering inside a +/-10-word
    band across the run is a template smell."""
    if len(texts) < 4:
        return CheckResult(ok=True)
    counts = sorted(len(t.split()) for t in texts)
    if counts[-1] - counts[0] <= 20:
        return CheckResult(
            ok=False,
            failures=[f"P36 clustering: all {len(counts)} comments within "
                      f"{counts[-1] - counts[0]} words ({counts[0]}-{counts[-1]})"],
        )
    return CheckResult(ok=True)


# --- P57: cross-run closer novelty ------------------------------------------
# Rules can be copied; a mechanical diversity check cannot. The v1.6.4 corpus
# collapsed onto the rubric's own PASS anchors -- 17 of 45 comments reused one
# closer scaffold and the verifier approved 11 of them BECAUSE they matched its
# anchor. This check is the durable defense: it is construction-level (opening
# bigrams of the closing sentences), so it catches any scaffold that starts
# repeating, including ones nobody has written yet.
CLOSER_MAX_REUSE = 2   # a construction may appear twice; the third is a template


def closer_signature(text: str) -> tuple[str, ...]:
    """PURE: structural fingerprint of a comment's closer -- the opening bigram
    of its final sentence, plus that of the penultimate sentence (the scaffold
    slot: 'walk into ...' / 'picture ...' lived there). Content words are
    ignored; only the opening scaffold matters, which is what repeats."""
    sents = _sentences(text)
    if not sents:
        return ()
    def _opening(sentence: str) -> str:
        words = re.findall(r"[a-z']+", sentence.lower())
        return " ".join(words[:2])
    sigs = [_opening(sents[-1])]
    if len(sents) >= 2:
        sigs.append(_opening(sents[-2]))
    return tuple(sig for sig in sigs if sig)


def check_closer_novelty(text: str, prior_counts: dict[str, int],
                         max_reuse: int = CLOSER_MAX_REUSE) -> CheckResult:
    """Fail when this comment's closer scaffold has already been used
    max_reuse times across EXISTING approved/posted comments plus the current
    batch. Cross-run by design: the 2026-07-24 audit found each cycle judged
    only its own batch, so a scaffold could recur indefinitely across days."""
    for sig in closer_signature(text):
        used = prior_counts.get(sig, 0)
        if used >= max_reuse:
            return CheckResult(
                ok=False,
                failures=[f"P57 closer scaffold reuse: \"{sig}...\" already used "
                          f"{used} times in recent comments"],
            )
    return CheckResult(ok=True)
