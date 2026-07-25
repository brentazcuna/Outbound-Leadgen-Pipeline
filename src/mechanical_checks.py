"""Code-checkable comment rules (comment_rubric v1.7). The verifier's
capacity is spent on judgment calls only; anything mechanical fails HERE and
goes back to Stage 3's regeneration budget without an API call.

Split of responsibility, stated honestly:
- CODE (this module): word count, exclamation ban, sentence caps, banned
  vocabulary (list check only), question count, "Great post"/sycophancy
  opener, "model" ban, HU-name ban, we/our company framing patterns,
  run-level length clustering, run-level closer-FAMILY concentration [P59],
  and cross-run closer-scaffold novelty as a backstop [P57, rescoped P59].
- VERIFIER (meaning-level, cannot be regexed): pitch guard in substance,
  P52 five-part Hormozi test, P40/P49 teacher-uniformity boundary, P35.4
  anchored say-it-out-loud, P53 milestone forward-line arguability, register
  classification, hook/language-pattern shape reuse, and whether the declared
  closer family is the one the comment actually performs.

What P59 changed here, and why [2026-07-26, Derek's decision]:
- The dash-interruption ban (P34) is NO LONGER A FAILURE. It is counted and
  reported instead. Derek writes with dashes; the ban meant the pipeline could
  not reproduce his own approved text. No numeric cap is imposed because he
  did not set one -- the count is reported so a runaway is visible.
- Sentence cap raised 20 -> 30 words. The 8-word floor is UNCHANGED.
- Question limit raised 1 -> 2. Three or more still fails. Whether a second
  question genuinely follows from the first is a judgment call, so the count
  is enforced here and the connectedness is left to the verifier.
- Repetition enforcement moved to the closer FAMILY (check_closer_families).
  The string-level signature check could not see that two differently-worded
  closers were the same rhetorical move, which is exactly how the v1.6.5
  corpus collapsed onto "what have you seen work" while passing every
  string check that existed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

DASH_INTERRUPTION_RE = re.compile(r"\s[-\u2010-\u2015\u2212]\s|\s[-\u2010-\u2015\u2212]\w|\w[-\u2010-\u2015\u2212]\s")
# Whitespace test: a dash glyph with a space on EITHER side is a separator.
# Bound on both sides (drop-off, K-3, 26-27) is spelling and fine.
# [P59] Retained as a MEASUREMENT, not a ban -- see count_dash_separators().

MAX_SENTENCE_WORDS = 30   # [P59] raised from 20 on Derek's decision; a ceiling,
                          # not a target. If drops merely migrate to 30, that is
                          # a generation-prompt problem, not a reason to raise it.
MAX_QUESTIONS = 2         # [P59] raised from 1. Whether the second question
                          # genuinely follows from the first is the verifier's call.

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
    # [P59] The P34 dash ban is LIFTED -- dashes are Derek's own style. Counted
    # for reporting by count_dash_separators(), never failed here.
    if text.count("?") > MAX_QUESTIONS:
        fails.append(f"more than {MAX_QUESTIONS} questions")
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
    if any(len(s.split()) > MAX_SENTENCE_WORDS for s in sents):
        fails.append(f"P35.2 sentence over {MAX_SENTENCE_WORDS} words")
    if sents and not any(len(s.split()) <= 8 for s in sents):
        fails.append("P35.2 no sentence of 8 words or fewer")
    return CheckResult(ok=not fails, failures=fails)


def count_dash_separators(text: str) -> int:
    """PURE [P59]: how many dashes are used as clause separators. The P34
    whitespace test survives as a MEASUREMENT -- a dash with space on either
    side is a separator; bound on both sides (drop-off, K-3, 26-27) is
    spelling. Reported per run so that "allowed in moderation" stays
    observable; deliberately not a failure, since Derek set no numeric cap
    and inventing one here would re-create the rule he just removed."""
    bound_stripped = re.sub(r"(?<=\w)[-‐-―](?=\w)", "", text)
    return len(re.findall(r"[-‐-―−]", bound_stripped))


def ends_with_question(text: str) -> bool:
    """PURE [P59]: does this comment's final sentence ask anything? Used for
    the reported statement-closer share. Measured from the TEXT rather than
    from the declared family, so the metric cannot drift with the taxonomy."""
    sents = _sentences(text)
    return bool(sents) and "?" in sents[-1]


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


# --- P57: cross-run closer novelty, DEMOTED TO BACKSTOP at P59 --------------
# Rules can be copied; a mechanical diversity check cannot. The v1.6.4 corpus
# collapsed onto the rubric's own PASS anchors -- 17 of 45 comments reused one
# closer scaffold and the verifier approved 11 of them BECAUSE they matched its
# anchor. This check is construction-level (opening bigrams of the closing
# sentences), so it catches any scaffold that starts repeating.
#
# [P59] Why it is no longer the primary defense, and why it got looser:
#  1. WRONG LAYER. It compares strings. "What have you seen work?" and "What
#     approaches have you found successful?" are the same rhetorical move and it
#     cannot tell -- which is precisely how v1.6.5 collapsed while passing this
#     check. check_closer_families() is now the primary guard.
#  2. IT WAS A MONOTONIC RATCHET. The census ran over ALL approved history with
#     no time window, so every opening bigram that reached the cap was banned
#     PERMANENTLY and the legal space shrank every day the corpus grew. That is
#     why B4 drops rose between 2026-07-24 and 07-25 with no rule change in
#     between. The window is applied by the caller (see generation.py
#     read_prior_closer_counts); this module stays pure.
CLOSER_MAX_REUSE = 2   # [P59] DELIBERATELY UNCHANGED. Raising it was considered
                       # and rejected: the B4 pressure came from the unbounded
                       # census and the single mandated move, and both are fixed
                       # directly (rolling window + family cap). Loosening this
                       # too would weaken P57's guard AND make it impossible to
                       # attribute any improvement to the right change. If the
                       # scaffold check is still a top drop reason after a clean
                       # cycle, revisit it then, with evidence.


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


# --- P59: closer-family concentration (the primary repetition guard) --------
# Derek, 2026-07-26: "What have you seen work?" / "What approaches have you
# found successful?" / "Which strategies seem to stick?" look different to a
# string comparison but are THE SAME RHETORICAL MOVE. Whereas "What have you
# seen work?" and "Maybe we're measuring attendance when we should be measuring
# behavior" "sound like two different people having two different thoughts."
# That is the variety being enforced here: the move, not the phrasing.
#
# DESIGN CONSTRAINT, load-bearing: every failure below must name the SPECIFIC
# comments at fault. A run-level check whose failure cannot be attributed to a
# comment has no repair target, so the only remedy is failing the whole batch --
# which is the B4 mechanism. Ceilings attribute; floors do not. That is why the
# statement-share and expertise-share TARGETS are reported (family_share_report)
# and never enforced here.
CLOSER_FAMILY_MAX_SHARE = 0.40   # no family may exceed this fraction of a run
CLOSER_FAMILY_MIN_ALLOWANCE = 2  # ...but always allow at least 2, so small
                                 # batches are not failed by rounding alone
CLOSER_FAMILY_MAX_CONSECUTIVE = 3


def check_closer_families(moves: list[tuple[str, int]]) -> CheckResult:
    """Run-level [P59]. `moves` is [(comment_id, family), ...] in batch order,
    family 1-8 per rubric 3e, or 0 for a deliberate no-closer comment.

    Fails on two conditions, each naming the offending comment(s):
      - a family exceeds its allowance for this run (the OVERFLOW comments are
        named -- the ones past the allowance, not the whole family);
      - a family appears CLOSER_FAMILY_MAX_CONSECUTIVE times in a row.

    Returns ok=True for runs too small to judge (<4), matching the existing
    check_run_lengths threshold."""
    if len(moves) < 4:
        return CheckResult(ok=True)
    fails: list[str] = []

    allowance = family_allowance(len(moves))
    seen: dict[int, int] = {}
    overflow: dict[int, list[str]] = {}
    for cid, fam in moves:
        if fam is None:      # undeclared: counted nowhere, blamed for nothing
            continue
        seen[fam] = seen.get(fam, 0) + 1
        if seen[fam] > allowance:
            overflow.setdefault(fam, []).append(cid)
    for fam, ids in sorted(overflow.items()):
        fails.append(
            f"P59 closer-family concentration: family {fam} used {seen[fam]}x in a "
            f"run of {len(moves)} (allowance {allowance}); regenerate {', '.join(ids)}"
        )

    run_start = 0
    for i in range(1, len(moves) + 1):
        same = (i < len(moves) and moves[i][1] is not None
                and moves[i][1] == moves[run_start][1])
        if not same:
            length = i - run_start
            if length >= CLOSER_FAMILY_MAX_CONSECUTIVE and moves[run_start][1] is not None:
                ids = [cid for cid, _ in moves[run_start:i]]
                fails.append(
                    f"P59 consecutive closer family: family {moves[run_start][1]} "
                    f"used {length}x in a row; regenerate "
                    f"{', '.join(ids[CLOSER_FAMILY_MAX_CONSECUTIVE - 1:])}"
                )
            run_start = i
    return CheckResult(ok=not fails, failures=fails)


def family_allowance(batch_size: int) -> int:
    """PURE [P59]: how many times one family may be used in a batch this size."""
    return max(CLOSER_FAMILY_MIN_ALLOWANCE,
               int(batch_size * CLOSER_FAMILY_MAX_SHARE))


def check_family_budget(move: int | None, counts: dict[int, int], allowance: int,
                        recent: list[int]) -> CheckResult:
    """PURE [P59]: may THIS comment use THIS family, given what the batch has
    already used? Called inside the generation ladder, before the comment is
    accepted, so an over-used family is regenerated into a different move using
    the existing regen budget.

    Preventing concentration here rather than auditing it afterwards is the
    whole design. A post-batch family check could only reject finished comments,
    and rejecting enough of them to fix a concentrated batch would push the drop
    rate past the B4 tripwire -- turning the diversity guard into an outage. The
    generator is told which move is exhausted and simply picks another.

    Family 0 (a deliberate no-closer comment) is budgeted like any other: three
    comments in a row that end without a closer is also a pattern. `move=None`
    (the generator did not declare) is EXEMPT -- an unknown move cannot be
    budgeted, and treating undeclared as a family would turn one missing JSON
    key into a whole-batch regeneration loop and a B4 outage."""
    if move is None:
        return CheckResult(ok=True)
    fails: list[str] = []
    if counts.get(move, 0) >= allowance:
        fails.append(
            f"P59 closer family {move} already used {counts[move]}x this run "
            f"(allowance {allowance}) -- use a different closing move"
        )
    tail = recent[-(CLOSER_FAMILY_MAX_CONSECUTIVE - 1):]
    if len(tail) == CLOSER_FAMILY_MAX_CONSECUTIVE - 1 and all(m == move for m in tail):
        fails.append(
            f"P59 closer family {move} used in the last "
            f"{CLOSER_FAMILY_MAX_CONSECUTIVE - 1} comments -- vary the closing move"
        )
    return CheckResult(ok=not fails, failures=fails)


def family_share_report(moves: list[tuple[str, int]], texts: list[str]) -> str:
    """PURE [P59]: the REPORTED (never enforced) distribution line for Run_Log.

    Derek's targets are ~20-25% of comments ending with no question and ~15-20%
    using the expertise-ask. These are batch properties, not per-comment faults,
    and the bands are unsatisfiable at real batch sizes -- at n=6 the only
    reachable statement shares are 17% and 33%, at n=7 they are 14% and 29% --
    so gating on them would fail those batches on counting alone. Logged every
    cycle and reviewed instead, per the P36 clustering precedent.

    Statement share is measured from the TEXT (does the last sentence ask
    anything), not from the declared family, so it stays honest if the taxonomy
    shifts. The expertise-ask share is a PROXY: family 1 is the family whose
    tail carries "what have you seen work", so its share stands in for it."""
    if not moves:
        return "no comments"
    hist: dict[int, int] = {}
    undeclared = 0
    for _, fam in moves:
        if fam is None:
            undeclared += 1
            continue
        hist[fam] = hist.get(fam, 0) + 1
    histogram = ", ".join(f"f{fam}x{n}" for fam, n in sorted(hist.items())) or "none declared"
    statements = sum(1 for t in texts if not ends_with_question(t))
    dashes = sum(count_dash_separators(t) for t in texts)
    expertise = hist.get(1, 0)
    out = (
        f"closer families [{histogram}]; "
        f"statement closers {statements}/{len(texts)} "
        f"({statements / len(texts):.0%}, target 20-25%); "
        f"expertise-ask proxy f1 {expertise}/{len(moves)} "
        f"({expertise / len(moves):.0%}, target 15-20%); "
        f"dash separators {dashes} (reported, no cap)"
    )
    if undeclared:
        # Not cosmetic: undeclared comments are exempt from the family budget,
        # so a rising count here means the diversity guard is quietly going
        # blind. Surfaced in the same note rather than a separate channel.
        out += f"; UNDECLARED closer_move on {undeclared}/{len(moves)}"
    return out
