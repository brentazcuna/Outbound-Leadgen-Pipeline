"""CI-only integrity checks over the files that define how comments are
generated and scored.

This module is a test/CI gate, never a runtime dependency. Every other
patch in this pipeline's history has fixed a symptom (a bad score, a
mangled comment, a silent no-op) that traced back to one of these surfaces
drifting out of sync with the code that assumes it: the rubric text, the
placeholder it gets substituted into, the version strings stamped on both,
the verifier's declared identity vs its configured default, the banned-
vocabulary table vs the code list that enforces it, the scoring prompt's
calibration-anchor heading, and the numeric thresholds restated in prose.
None of these kinds of drift raise an exception when they happen -- each
one just quietly changes what ships. This file exists to catch the drift
itself, in CI, before a cycle runs on it.

Each check is a pure function, argument-free in production (it reads the
real repo files via `Path(__file__).parent.parent / ...`), and returns
`list[str]` of stable, human-readable problem strings -- no timestamps, no
absolute paths, no dict/set-ordering dependence. Empty list = clean.
`check_surfaces()` runs all six and concatenates the results.

Nothing under src/ may import this module on the runtime path. Verify with
`grep -rn "surface_preflight" src/` -- it must return only this file.
"""
from __future__ import annotations

import re
from pathlib import Path

from .config import Config
from .core import RUBRIC_VERSION, SCORING_RUBRIC_VERSION
from .generation import GEN_SYSTEM_PATH, RUBRIC_PATH
from .mechanical_checks import (
    BANNED_VOCAB, CLOSER_FAMILY_MAX_SHARE, MAX_QUESTIONS, MAX_SENTENCE_WORDS,
)

VERIFIER_PROMPT_PATH = Path(__file__).parent.parent / "prompts" / "verifier_system.md"
SCORING_PROMPT_PATH = (
    Path(__file__).parent.parent / "rubrics"
    / "HuddleUp_Claude_Scoring_Prompt_v7_patched51.md"
)


def check_rubric_substitution(gen_system_text: str | None = None,
                               rubric_text: str | None = None) -> list[str]:
    """The `{{RUBRIC}}` placeholder in generation_system.md is substituted by
    hand in src/generation.py (`gen_system_text.replace("{{RUBRIC}}",
    rubric_text)`), with nothing verifying the substitution actually did
    anything. If the placeholder is ever renamed, retyped, or duplicated in
    the prompt file -- a one-character slip in a hand-edited markdown file --
    `.replace()` silently no-ops: the system prompt ships with the literal
    string `{{RUBRIC}}` and no rubric at all, or (if the token is duplicated)
    only one of the two copies gets filled. Either way the generation cycle
    completes normally, writes a queue, and shows no symptom until Derek
    notices the comments have gone unmoored from the rubric. This check
    simulates the exact substitution src/generation.py performs and asserts
    it actually changed something."""
    problems: list[str] = []
    if gen_system_text is None:
        gen_system_text = GEN_SYSTEM_PATH.read_text(encoding="utf-8")
    if rubric_text is None:
        rubric_text = RUBRIC_PATH.read_text(encoding="utf-8")

    occurrences = gen_system_text.count("{{RUBRIC}}")
    if occurrences != 1:
        problems.append(
            f"rubric substitution: expected exactly one '{{{{RUBRIC}}}}' "
            f"placeholder in generation_system.md, found {occurrences}"
        )
        return problems

    substituted = gen_system_text.replace("{{RUBRIC}}", rubric_text)
    if "{{RUBRIC}}" in substituted:
        problems.append(
            "rubric substitution: '{{RUBRIC}}' still present after substitution"
        )
    if len(substituted) <= len(gen_system_text):
        problems.append(
            "rubric substitution: substituted system prompt is not longer "
            "than the unsubstituted template -- the rubric did not get inserted"
        )
    return problems


def check_version_pins(pin: str | None = None,
                        header_text: str | None = None,
                        filename: str | None = None) -> list[str]:
    """Three independent places declare the comment rubric's version: the
    RUBRIC_VERSION constant in src/core.py (stamped onto audit records), the
    `**Version:**` line inside the rubric's own text, and the version baked
    into the rubric's filename. Nothing compares these today. The
    mechanical_checks.py docstring pin drifted to v1.7 for a full patch cycle
    before someone caught it by hand and corrected it -- exactly the kind of
    drift that survives silently because each site is edited independently
    and none of them fails a build when they disagree."""
    problems: list[str] = []
    if pin is None:
        pin = RUBRIC_VERSION
    if header_text is None:
        header_text = RUBRIC_PATH.read_text(encoding="utf-8")
    if filename is None:
        filename = RUBRIC_PATH.name

    header_match = re.search(r"\*\*Version:\*\*\s*(v[\d.]+)", header_text)
    header_version = header_match.group(1) if header_match else None

    name_match = re.search(r"v(\d+)_(\d+)", filename)
    filename_version = f"v{name_match.group(1)}.{name_match.group(2)}" if name_match else None

    if header_version is None:
        problems.append("version pins: could not locate a **Version:** line in the rubric header")
    if filename_version is None:
        problems.append("version pins: could not parse a version out of the rubric filename")

    if header_version is not None and header_version != pin:
        problems.append(
            f"version pins: RUBRIC_VERSION ({pin}) disagrees with rubric "
            f"header ({header_version})"
        )
    if filename_version is not None and filename_version != pin:
        problems.append(
            f"version pins: RUBRIC_VERSION ({pin}) disagrees with rubric "
            f"filename ({filename_version})"
        )
    if (header_version is not None and filename_version is not None
            and header_version != filename_version):
        problems.append(
            f"version pins: rubric header ({header_version}) disagrees with "
            f"rubric filename ({filename_version})"
        )
    return problems


def check_verifier_identity(config_default: str | None = None,
                             verifier_prompt_text: str | None = None) -> list[str]:
    """Config.verifier_version's fallback default is meant to track whatever
    identity prompts/verifier_system.md actually declares itself as on line
    1 -- it is only a fallback (the Config tab is authoritative at runtime),
    but a stale fallback still stamps Reviewed_By with a version that never
    judged the comment, which corrupts the audit trail the calibration
    process depends on. This exact drift happened before: the default sat at
    verifier_v1 through the v2 and v3 prompt bumps before being corrected by
    hand at v1.7. Config's dataclass constructs cleanly with an empty raw
    dict, so reading the real default needs no source-regex -- just
    `Config(raw={}).verifier_version`."""
    problems: list[str] = []
    if config_default is None:
        # Config(raw={}) exercises the dataclass's default factory directly,
        # so this reads the real fallback without parsing config.py's source.
        config_default = Config(raw={}).verifier_version
    if verifier_prompt_text is None:
        verifier_prompt_text = VERIFIER_PROMPT_PATH.read_text(encoding="utf-8")

    match = re.search(r"You are (verifier_v\d+):", verifier_prompt_text)
    if match is None:
        problems.append(
            "verifier identity: could not locate 'You are verifier_vN:' on "
            "line 1 of verifier_system.md"
        )
        return problems

    declared = match.group(1)
    if declared != config_default:
        problems.append(
            f"verifier identity: Config.verifier_version default "
            f"({config_default}) disagrees with verifier_system.md's "
            f"declared identity ({declared})"
        )
    return problems


_BANNED_TABLE_HEADER = "| Banned | Use instead |"


def _extract_banned_words(rubric_text: str) -> set[str]:
    """Pull every distinct single-word banned term out of the rubric's
    banned-vocabulary table's left column that is enforceable as a plain,
    unqualified `\\bword\\b` substring ban -- the only kind BANNED_VOCAB's
    check (mechanical_checks.py) can even express.

    A table cell can carry two kinds of qualifier that make its terms NOT
    enforceable that way, and per mechanical_checks.py:52-53 / P43,
    BANNED_VOCAB is deliberately non-exhaustive and subordinate to the
    verifier's judgment for exactly these cases:
      - a trailing `*` (mirror-exception licensed -- "any technical term
        the post itself uses is fair game", rubric footnote), e.g.
        "automaticity*", "fidelity*";
      - a parenthetical usage note (banned only in that specific sense,
        not as a blind substring), e.g. "diagnostic (noun/metaphor)",
        "paradigm, framework (filler)".

    The qualifier is scoped to the WHOLE cell, not to the single term it
    happens to sit next to: a cell like "variable, construct (abstract
    nouns)" bans the pair only as abstract nouns, not "variable" as an
    unconditional substring, even though the parenthetical is typeset
    after "construct". Terms in a qualified cell are excluded from the
    comparison set entirely -- not cleaned of the qualifier and thrown in
    anyway, which is what silently produced false "missing from
    BANNED_VOCAB" reports for words the rubric never meant to hard-ban.

    Multi-word phrases ARE included. An earlier version skipped them on the
    grounds that they "cannot be checked with the same `\\bword\\b` regex" --
    that reason was false: mechanical_checks.py:117 interpolates each entry
    into `rf"\\b{w}\\b"`, and `\\bedge case\\b` matches exactly as well as
    `\\bmechanism\\b`. Skipping them hid a real gap ("edge case" is
    unqualified, not mirror-marked, and absent from BANNED_VOCAB) behind a
    justification its own evidence contradicted. Every BANNED_VOCAB entry
    happens to be one word today; nothing requires that."""
    header_idx = rubric_text.find(_BANNED_TABLE_HEADER)
    if header_idx < 0:
        return set()

    lines = rubric_text[header_idx:].splitlines()
    words: set[str] = set()
    for line in lines[1:]:
        stripped = line.strip()
        if not stripped.startswith("|"):
            break  # table ended
        if set(stripped.replace("|", "").strip()) <= {"-", " ", ":"}:
            continue  # header separator row (e.g. |---|---|)
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if not cells:
            continue
        left_cell = cells[0]
        # Cell-level qualifier check: if ANY term in this cell carries a
        # mirror-exception marker or a parenthetical usage note, none of
        # the cell's terms are enforceable as a blind substring ban --
        # exclude the whole cell rather than deciding per-term.
        if "*" in left_cell or "(" in left_cell:
            continue
        for term in left_cell.split(","):
            term = term.strip().lower()
            if not term:
                continue
            words.add(term)
    return words


def check_banned_vocab_parity(rubric_text: str | None = None,
                               banned_vocab: list[str] | None = None) -> list[str]:
    """The rubric's banned-vocabulary table (3i Check 1) is the source of
    truth Derek edits; BANNED_VOCAB in src/mechanical_checks.py is the
    subset the code actually enforces as a hard mechanical fail (P43: the
    list is deliberately non-exhaustive, mirror exceptions are the
    verifier's call). Nothing today confirms the code list hasn't simply
    fallen behind the rubric table -- a word Derek added to the table stays
    silently unenforced until a comment ships with it and someone notices by
    reading, which is exactly the failure mode the mechanical checks exist
    to avoid needing.

    Only rubric terms that are enforceable as a plain, unqualified
    substring ban are compared against BANNED_VOCAB -- see
    `_extract_banned_words` for how mirror-marked (`*`) and
    parenthetical-qualified cells are excluded rather than cleaned and
    compared. Per mechanical_checks.py:52-53 and P43, BANNED_VOCAB is
    deliberately non-exhaustive for exactly those senses-specific and
    mirror-licensed terms, so their absence from BANNED_VOCAB is by design,
    not drift, and must not be flagged here."""
    problems: list[str] = []
    if rubric_text is None:
        rubric_text = RUBRIC_PATH.read_text(encoding="utf-8")
    if banned_vocab is None:
        banned_vocab = BANNED_VOCAB

    rubric_words = _extract_banned_words(rubric_text)
    normalized_vocab = {w.strip().lower() for w in banned_vocab}

    missing = sorted(w for w in rubric_words if w not in normalized_vocab)
    for word in missing:
        problems.append(
            f"banned-vocab parity: rubric bans '{word}' but BANNED_VOCAB does not"
        )
    return problems


def check_scoring_calibration_heading(scoring_prompt_text: str | None = None) -> list[str]:
    """src/scoring.py's build_system_prompt (Patch 29) locates
    "### Calibration Reference" by plain string search and elides everything
    up to the next `---`, on the premise that calibration anchors are
    validation-only and must never reach the live scoring prompt. The lookup
    is `text.find(...)`, and the guard is `if start >= 0`: if the heading is
    ever removed, retyped, or re-leveled (### -> ##), `find` returns -1, the
    guard silently no-ops, and the full calibration section -- meant only for
    offline validation -- ships straight into the prompt Claude scores posts
    against. No exception, no log line, just a scoring prompt quietly
    carrying answer-key material it was never supposed to see live."""
    problems: list[str] = []
    if scoring_prompt_text is None:
        scoring_prompt_text = SCORING_PROMPT_PATH.read_text(encoding="utf-8")

    start = scoring_prompt_text.find("### Calibration Reference")
    if start < 0:
        problems.append(
            "scoring calibration heading: '### Calibration Reference' not "
            "found in the scoring prompt"
        )
        return problems

    if scoring_prompt_text.find("---", start) < 0:
        problems.append(
            "scoring calibration heading: no '---' found after "
            "'### Calibration Reference' -- build_system_prompt's elision "
            "would run to end of file"
        )
    return problems


_QUESTION_WORD_TO_INT = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4}


def check_threshold_parity(rubric_text: str | None = None,
                            max_sentence_words: int | None = None,
                            max_questions: int | None = None,
                            closer_family_max_share: float | None = None) -> list[str]:
    """Several numeric thresholds are enforced twice: once as a code
    constant, once as prose in the rubric a human reads. P59 alone moved the
    sentence cap (20 -> 30) and the question cap (1 -> 2) by hand in both
    places; a patch that updates the constant but not the prose (or vice
    versa) leaves the rubric lying to whoever reads it about what the code
    actually does. The closer-family share is worse: the rubric states it in
    two places (3d's run-level rule and the 3f Check 2 checklist) with
    different wording -- "~40%" vs "~35-40%" -- which are not numerically
    contradictory but are not the same claim either, and neither has ever
    been machine-checked against CLOSER_FAMILY_MAX_SHARE. A silent regex-miss
    here is worse than a false positive, so every threshold that cannot be
    located in the prose is itself reported as a problem rather than
    skipped."""
    problems: list[str] = []
    if rubric_text is None:
        rubric_text = RUBRIC_PATH.read_text(encoding="utf-8")
    if max_sentence_words is None:
        max_sentence_words = MAX_SENTENCE_WORDS
    if max_questions is None:
        max_questions = MAX_QUESTIONS
    if closer_family_max_share is None:
        closer_family_max_share = CLOSER_FAMILY_MAX_SHARE

    # --- sentence word cap ---
    m = re.search(r"sentence over \*\*(\d+) words\*\*", rubric_text)
    if m is None:
        problems.append("threshold parity: could not locate sentence-word-cap in the rubric")
    else:
        rubric_cap = int(m.group(1))
        if rubric_cap != max_sentence_words:
            problems.append(
                f"threshold parity: rubric sentence-word-cap ({rubric_cap}) "
                f"disagrees with MAX_SENTENCE_WORDS ({max_sentence_words})"
            )

    # --- connected-question cap ---
    m = re.search(r"Up to \*\*(\w+)\*\* questions", rubric_text)
    if m is None:
        problems.append("threshold parity: could not locate question-cap in the rubric")
    else:
        word = m.group(1).lower()
        rubric_questions = _QUESTION_WORD_TO_INT.get(word)
        if rubric_questions is None:
            problems.append(
                f"threshold parity: could not map rubric question-cap word "
                f"'{word}' to a number"
            )
        elif rubric_questions != max_questions:
            problems.append(
                f"threshold parity: rubric question-cap ({rubric_questions}) "
                f"disagrees with MAX_QUESTIONS ({max_questions})"
            )

    # --- closer-family max share, stated twice in the rubric ---
    share_pct = int(round(closer_family_max_share * 100))
    m_single = re.search(r"family exceeds ~(\d+)%", rubric_text)
    m_range = re.search(r"family over ~(\d+)[–\-](\d+)%", rubric_text)

    if m_single is None:
        problems.append(
            "threshold parity: could not locate closer-family share "
            "('family exceeds ~N%') in the rubric"
        )
    if m_range is None:
        problems.append(
            "threshold parity: could not locate closer-family share range "
            "('family over ~N-N%') in the rubric"
        )

    if m_single is not None and m_range is not None:
        single_val = m_single.group(1)
        range_low, range_high = m_range.group(1), m_range.group(2)
        if not (single_val == range_low == range_high):
            problems.append(
                f"threshold parity: closer-family share stated inconsistently "
                f"in rubric ('~{single_val}%' vs '~{range_low}-{range_high}%')"
            )
        # CLOSER_FAMILY_MAX_SHARE is a ceiling, not a target value, so a
        # rubric number only disagrees with it when the rubric describes a
        # LOOSER cap -- i.e. a number that exceeds the ceiling. A
        # single-value statement or the UPPER bound of a soft prose range
        # exceeding the constant means the rubric is telling Derek a
        # bigger share is fine than the code actually enforces, which is a
        # real problem. The range's LOWER bound is not compared: "~35-40%"
        # is a soft prose description of the same ceiling, and reading its
        # lower bound as if it must equal the max is a false positive --
        # a range that ends at the ceiling is not in conflict with it.
        if int(single_val) > share_pct:
            problems.append(
                f"threshold parity: rubric closer-family share (~{single_val}%) "
                f"exceeds CLOSER_FAMILY_MAX_SHARE ({share_pct}%) ceiling"
            )
        if int(range_high) > share_pct:
            problems.append(
                f"threshold parity: rubric closer-family share range upper "
                f"bound (~{range_high}%) exceeds CLOSER_FAMILY_MAX_SHARE "
                f"({share_pct}%) ceiling"
            )

    return problems


def check_surfaces() -> list[str]:
    """Run all six surface-integrity checks against the real repo files and
    concatenate their findings. CI-only: never called from the runtime
    pipeline path."""
    problems: list[str] = []
    problems += check_rubric_substitution()
    problems += check_version_pins()
    problems += check_verifier_identity()
    problems += check_banned_vocab_parity()
    problems += check_scoring_calibration_heading()
    problems += check_threshold_parity()
    return problems
