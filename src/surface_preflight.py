"""CI-only integrity checks over the files that define how comments are
generated and scored.

This module is a test/CI gate, never a runtime dependency. Every other
patch in this pipeline's history has fixed a symptom (a bad score, a
mangled comment, a silent no-op) that traced back to one of these surfaces
drifting out of sync with the code that assumes it: the rubric text, the
placeholder it gets substituted into, the version strings stamped on both,
the verifier's declared identity vs its configured default, the banned-
vocabulary table vs the code list that enforces it, the scoring prompt's
calibration-anchor heading, the numeric thresholds restated in prose, and
the eight closer-family NAMES restated in prose in three places (the code
only ever knows them as integers 1-8).
None of these kinds of drift raise an exception when they happen -- each
one just quietly changes what ships. This file exists to catch the drift
itself, in CI, before a cycle runs on it.

Each check is a pure function, argument-free in production (it reads the
real repo files via `Path(__file__).parent.parent / ...`), and returns
`list[str]` of stable, human-readable problem strings -- no timestamps, no
absolute paths, no dict/set-ordering dependence. Empty list = clean.
`check_surfaces()` runs all seven and concatenates the results.

Nothing under src/ may import this module on the runtime path. Verify with
`grep -rn "surface_preflight" src/` -- it must return only this file.
"""
from __future__ import annotations

import re
from pathlib import Path

from .config import Config
from .core import RUBRIC_VERSION, SCORING_RUBRIC_VERSION
from .generation import GEN_SYSTEM_PATH, RUBRIC_PATH, _rubric_for_model
from .mechanical_checks import (
    BANNED_VOCAB, CLOSER_FAMILY_MAX_SHARE, MAX_QUESTIONS,
)
# MAX_SENTENCE_WORDS removed at P65 (Derek's decision): check_comment no
# longer enforces a sentence-word cap at all. check_threshold_parity below
# no longer imports or asserts on it -- see that function's docstring for
# how it now reports the resulting interim rubric-vs-code gap instead.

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
        rubric_text = RUBRIC_PATH.read_text(encoding="utf-8")  # RAW-RUBRIC-OK: parity is a property of the FILE; check_rubric_embed_integrity is the one that inspects the embed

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
        header_text = RUBRIC_PATH.read_text(encoding="utf-8")  # RAW-RUBRIC-OK: parity is a property of the FILE; check_rubric_embed_integrity is the one that inspects the embed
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
        rubric_text = RUBRIC_PATH.read_text(encoding="utf-8")  # RAW-RUBRIC-OK: parity is a property of the FILE; check_rubric_embed_integrity is the one that inspects the embed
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
    skipped.

    [P65] MAX_SENTENCE_WORDS no longer exists -- the sentence-word cap was
    removed from check_comment entirely (Derek's decision), not just moved.
    There is nothing left to compare a rubric number against, so this no
    longer takes a max_sentence_words argument. But this is stage 1 of a
    two-stage patch: the rubric prose that states the old cap is owned by a
    LATER stage and has deliberately NOT been touched here, so it still says
    "sentence over **30 words**" while the code enforces no cap at all. That
    is a real, temporary drift this check must not silently swallow -- so
    instead of comparing against a constant, it reports the rubric still
    stating a cap as its own interim problem, unconditionally. This resolves
    itself (the problem stops firing) the moment stage 2 removes that prose;
    until then it is expected to appear, and is recorded as such in
    tests_logic.py's KNOWN_SURFACE_PROBLEMS."""
    problems: list[str] = []
    if rubric_text is None:
        rubric_text = RUBRIC_PATH.read_text(encoding="utf-8")  # RAW-RUBRIC-OK: parity is a property of the FILE; check_rubric_embed_integrity is the one that inspects the embed
    if max_questions is None:
        max_questions = MAX_QUESTIONS
    if closer_family_max_share is None:
        closer_family_max_share = CLOSER_FAMILY_MAX_SHARE

    # --- sentence word cap [P65 INTERIM] ---
    # MAX_SENTENCE_WORDS is gone from mechanical_checks.py -- code enforces no
    # sentence-word cap at all. If the rubric's prose still states one, that
    # is a real prose-vs-code gap (not drift to auto-resolve, and not
    # something this stage may fix -- the rubric belongs to a later stage),
    # so it is reported plainly rather than compared against a constant that
    # no longer exists.
    m = re.search(r"sentence over \*\*(\d+) words\*\*", rubric_text)
    if m is not None:
        problems.append(
            f"threshold parity [P65 INTERIM]: rubric still states a "
            f"sentence-word cap ('sentence over **{m.group(1)} words**') but "
            f"the code enforces none -- MAX_SENTENCE_WORDS was removed "
            f"(Derek's decision); resolved when a later stage updates the "
            f"rubric prose"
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


_CLOSER_FAMILY_NUMBERS = tuple(range(1, 9))

# generation_system.md's CLOSERS list (P59): each of the eight lines reads
# "N. <name> -- <purpose clause>", indented under the CLOSERS bullet. The
# " -- " is what separates the name Derek reads as the family's identity
# from the purpose clause that only paraphrases it -- requiring it in the
# match (rather than just "^\s*([1-8])\.") is what keeps this from also
# matching some unrelated future numbered list in the same file.
_GEN_CLOSER_LINE_RE = re.compile(
    r"^\s*([1-8])\.\s+(.+?)\s(?:--|—)\s.+$", re.MULTILINE
)

# verifier_system.md's closer-families paragraph (P59 3e/8): all eight
# names live on ONE line, "1. <name>. 2. <name>. ... 8. <name>.", which is
# also why a plain per-line "^\s*([1-8])\." scan (as used for
# generation_system.md) cannot be reused here -- the SAME file also numbers
# its eight "tests you own" 1-8, one per line, earlier in the prompt, and a
# line-oriented scan would collide with that unrelated list. Anchoring on
# all eight markers appearing in sequence on a single unbroken line (`.`
# does not cross `\n`) is what makes this pattern select the closer-family
# sentence and nothing else.
_VERIFIER_CLOSER_LINE_RE = re.compile(
    r"1\.\s+(.+?)\s+2\.\s+(.+?)\s+3\.\s+(.+?)\s+4\.\s+(.+?)\s+"
    r"5\.\s+(.+?)\s+6\.\s+(.+?)\s+7\.\s+(.+?)\s+8\.\s+(.+?)(?:\n|$)"
)

_RUBRIC_TABLE_HEADER = "| # | Family |"


def _extract_generation_closer_families(gen_system_text: str) -> dict[int, str]:
    """Returns {family number: raw name text (unnormalized)} for however
    many of the eight the CLOSERS list in generation_system.md actually
    yields -- deliberately not asserting ==8 here, since a short/garbled
    result must be reported by the caller, not silently absorbed."""
    families: dict[int, str] = {}
    for m in _GEN_CLOSER_LINE_RE.finditer(gen_system_text):
        num = int(m.group(1))
        if num in _CLOSER_FAMILY_NUMBERS and num not in families:
            families[num] = m.group(2)
    return families


def _extract_rubric_closer_families(rubric_text: str) -> dict[int, str]:
    """Same contract as `_extract_generation_closer_families`, read out of
    the 3e table's `| N | **name** | ... |` rows. Located by the header
    row's literal text, exactly like `_extract_banned_words` locates the
    banned-vocabulary table -- never by line number, which moves every
    version bump."""
    header_idx = rubric_text.find(_RUBRIC_TABLE_HEADER)
    if header_idx < 0:
        return {}

    families: dict[int, str] = {}
    for line in rubric_text[header_idx:].splitlines()[1:]:
        stripped = line.strip()
        if not stripped.startswith("|"):
            break  # table ended
        if set(stripped.replace("|", "").strip()) <= {"-", " ", ":"}:
            continue  # header separator row (e.g. |---|---|---|---|)
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if len(cells) < 2:
            continue
        num_match = re.fullmatch(r"[1-8]", cells[0])
        if num_match is None:
            continue  # not a family row (e.g. a row whose left cell isn't a bare 1-8)
        num = int(cells[0])
        name_match = re.search(r"\*\*(.+?)\*\*", cells[1])
        families[num] = name_match.group(1) if name_match else cells[1]
    return families


def _extract_verifier_closer_families(verifier_prompt_text: str) -> dict[int, str]:
    """Same contract again, read out of the single run-on sentence in
    verifier_system.md's 3e/8 section."""
    match = _VERIFIER_CLOSER_LINE_RE.search(verifier_prompt_text)
    if match is None:
        return {}
    return {i: match.group(i) for i in _CLOSER_FAMILY_NUMBERS}


def _normalize_closer_family_name(raw_name: str) -> str:
    """Reduce a raw, surface-specific family-name capture to the form
    that's actually comparable across all three surfaces:
      - strip markdown `**` bold markers (the rubric table and the
        verifier's family 3 both wrap the name in them);
      - keep only the text BEFORE the first ` -- ` or ` — ` -- this is
        what strips generation's trailing purpose clause ("-- name the
        conventional solution...") and the verifier's family-3 "— no
        question at all" annotation, without touching any of the other
        seven names, none of which contain either separator (checked by
        hand against all three surfaces when this function was written;
        if a future family name legitimately needs an em-dash or double
        hyphen inside it, this split silently truncates it -- that is a
        known sharp edge, not an oversight);
      - collapse internal whitespace, lowercase, and drop a trailing
        period.
    Deliberately NOT normalized: contractions. "what is missing" and
    "what's missing" are left exactly as different as they are typed --
    collapsing that difference away would make this check pass on the
    exact drift it exists to catch (P62/P63, family 8)."""
    name = raw_name.replace("**", "")
    cut_candidates = [i for i in (name.find(" -- "), name.find(" — ")) if i != -1]
    if cut_candidates:
        name = name[: min(cut_candidates)]
    name = re.sub(r"\s+", " ", name).strip()
    name = name.rstrip(".").strip()
    return name.lower()


def check_closer_family_names(gen_system_text: str | None = None,
                               rubric_text: str | None = None,
                               verifier_prompt_text: str | None = None) -> list[str]:
    """The eight closer families (P59) are enforced in code by integer
    only -- check_closer_families, family_allowance and
    _parse_closer_move (mechanical_checks.py) all key on 1-8 and know
    nothing about what any of those numbers mean. The number-to-name
    mapping exists ONLY as hand-typed prose, independently duplicated in
    three places: the CLOSERS list in generation_system.md (what the
    generator is told to choose from), the 3e table in the comment
    rubric (what Derek reads), and the one-line restatement in
    verifier_system.md (what the verifier judges against). Nothing before
    this check compared those three copies to each other -- surface_preflight
    checked version pins, banned-vocab parity, and numeric thresholds, but
    never whether the eight families READ THE SAME across the surfaces
    that state them. Two consecutive patches (P62, P63) hand-edited all
    three; a slip in any one of them would have shipped green. One did:
    generation_system.md's family 8 reads "ask what is missing" where the
    rubric and the verifier both read "ask what's missing" -- three
    surfaces stating the same rule, one of them silently disagreeing on
    its wording, with no exception raised anywhere.

    Two distinct failure modes are reported, both load-bearing:
      - a surface that does not yield exactly eight parseable families --
        a missing or unparseable entry is exactly as bad as a renamed
        one, since either way the surface no longer says what the other
        two say. Per check_threshold_parity's precedent, a regex miss is
        reported rather than silently skipped: a false negative here (a
        surface silently excluded from comparison) is worse than a false
        positive.
      - a family number whose normalized name disagrees between two or
        more surfaces that did yield it.
    """
    problems: list[str] = []
    if gen_system_text is None:
        gen_system_text = GEN_SYSTEM_PATH.read_text(encoding="utf-8")
    if rubric_text is None:
        rubric_text = RUBRIC_PATH.read_text(encoding="utf-8")  # RAW-RUBRIC-OK: parity is a property of the FILE; check_rubric_embed_integrity is the one that inspects the embed
    if verifier_prompt_text is None:
        verifier_prompt_text = VERIFIER_PROMPT_PATH.read_text(encoding="utf-8")

    # Fixed iteration order (not a set, not a dict comprehension over
    # something ordering-dependent) so problem strings never shuffle
    # between runs.
    # [P71] TWO surfaces, not three. The verifier no longer judges closers --
    # that test moved to the generator, which already had it -- so
    # verifier_system.md deliberately carries no family list and is no longer a
    # party to this parity check. The check below INVERTS for that surface:
    # instead of comparing its copy, it asserts there is no copy. A
    # reintroduced list would be a fourth statement of the rule that nothing
    # compares, which is the QID 116 drift mechanism exactly.
    raw_by_surface = [
        ("generation_system.md CLOSERS list",
         _extract_generation_closer_families(gen_system_text)),
        ("comment rubric 3e table",
         _extract_rubric_closer_families(rubric_text)),
    ]

    reintroduced = _extract_verifier_closer_families(verifier_prompt_text)
    if reintroduced:
        problems.append(
            f"closer-family names: verifier_system.md states "
            f"{len(reintroduced)} closer families again. P71 removed the "
            "closer test from that surface; a family list there is an "
            "uncompared fourth copy of a rule the verifier no longer "
            "enforces. Remove it, or make it a party to this check again "
            "deliberately."
        )

    for surface_name, families in raw_by_surface:
        found = sorted(families)
        if found != list(_CLOSER_FAMILY_NUMBERS):
            missing = sorted(set(_CLOSER_FAMILY_NUMBERS) - set(families))
            problems.append(
                f"closer-family names: {surface_name} yielded "
                f"{len(families)}/8 parseable closer families "
                f"(missing {missing}) -- a missing or unparseable family "
                "entry is as bad as a silently renamed one"
            )

    normalized_by_surface = [
        (surface_name, {n: _normalize_closer_family_name(raw) for n, raw in families.items()})
        for surface_name, families in raw_by_surface
    ]

    for n in _CLOSER_FAMILY_NUMBERS:
        readings = [
            (surface_name, families[n])
            for surface_name, families in normalized_by_surface
            if n in families
        ]
        distinct_names = {name for _, name in readings}
        if len(distinct_names) > 1:
            quoted = "; ".join(f"{surface_name} reads '{name}'" for surface_name, name in readings)
            problems.append(
                f"closer-family names: family {n} disagrees across surfaces -- {quoted}"
            )

    return problems



def check_rubric_embed_integrity(rubric_text: str | None = None) -> list[str]:
    """[P72] The rubric is embedded verbatim into the generation prompt, minus
    one MODEL-SKIP region that carries the patch log. This checks the thing
    that region can silently break.

    THE FAILURE THIS EXISTS FOR: a marker placed so that a RULE falls inside
    the skipped span. The file still reads correctly to a human, every other
    parity check still passes (they read the file, not the embed), and the
    generator quietly runs on a rubric missing that rule. Nothing else in this
    module would notice, because nothing else looks at what is actually sent.

    So this checks the EMBED, not the file:
      - the strip actually happened (a silent fail-open is a real finding --
        _rubric_for_model returns the whole file on any malformed marker, which
        is the safe direction but must not pass unremarked as if it worked);
      - the four checks that read rubric prose still pass against the STRIPPED
        text. If banned-vocab parity, threshold parity or closer-family names
        hold on what the model will actually see, every rule those checks know
        about survived the strip. That is a floor, not a proof: a rule no
        parity check covers could still be inside the markers, which is why
        the marker comment in the rubric says so in words too.
    """
    problems: list[str] = []
    if rubric_text is None:
        rubric_text = RUBRIC_PATH.read_text(encoding="utf-8")  # RAW-RUBRIC-OK: parity is a property of the FILE; check_rubric_embed_integrity is the one that inspects the embed

    embed, note = _rubric_for_model(rubric_text)
    if embed == rubric_text:
        problems.append(
            f"rubric embed: nothing was stripped -- {note}. The generator is "
            "receiving the patch log. This is the deliberate fail-open path, "
            "so it is a marker problem in the rubric, not a code problem."
        )
        return problems   # parity below would just re-test the unstripped file

    # Report only what the STRIP breaks -- the difference between running a
    # parity check on the embed and on the file. A problem that exists in the
    # file already is the file-level check's to report; repeating it here would
    # double every known problem and push them into KNOWN_SURFACE_PROBLEMS,
    # which is a frozen equality baseline. Caught by running it: the first
    # version of this check duplicated both long-standing entries.
    for fn, label in ((check_banned_vocab_parity, "banned-vocab parity"),
                      (check_threshold_parity, "threshold parity"),
                      (check_closer_family_names, "closer-family names")):
        on_file = set(fn(rubric_text=rubric_text))
        for p in fn(rubric_text=embed):
            if p not in on_file:
                problems.append(
                    f"rubric embed: {label} passes on the rubric FILE but fails "
                    f"on the text actually sent to the model -- the MODEL-SKIP "
                    f"region is swallowing a rule. {p}"
                )
    return problems

def check_surfaces() -> list[str]:
    """Run all eight surface-integrity checks against the real repo files
    and concatenate their findings. CI-only: never called from the runtime
    pipeline path. check_rubric_embed_integrity is the only one that inspects
    what is actually SENT rather than what is on disk [P72]."""
    problems: list[str] = []
    problems += check_rubric_substitution()
    problems += check_version_pins()
    problems += check_verifier_identity()
    problems += check_banned_vocab_parity()
    problems += check_scoring_calibration_heading()
    problems += check_threshold_parity()
    problems += check_closer_family_names()
    problems += check_rubric_embed_integrity()
    return problems
