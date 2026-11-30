"""Code-checkable comment rules (comment_rubric v1.20). The verifier's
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
- Sentence cap raised 20 -> 30 words (REMOVED ENTIRELY at P65; see below).
  The 8-word floor was UNCHANGED at P59 (also REMOVED at P65).
- Question limit raised 1 -> 2. Three or more still fails. Whether a second
  question genuinely follows from the first is a judgment call, so the count
  is enforced here and the connectedness is left to the verifier.
- Repetition enforcement moved to the closer FAMILY (check_closer_families).
  The string-level signature check could not see that two differently-worded
  closers were the same rhetorical move, which is exactly how the v1.6.5
  corpus collapsed onto "what have you seen work" while passing every
  string check that existed.

What P65 changed here, and why [2026-07-30, Derek's decision, same basis as
P59 -- the account owner's call about his own voice, reviewed with real
output in front of him]:
- The P35.2 sentence-word CAP (30 words) is REMOVED, not raised. The
  MAX_SENTENCE_WORDS constant is gone; check_comment no longer fails a
  long sentence at all. `check_threshold_parity` in surface_preflight.py
  now reports the resulting rubric-vs-code gap as an INTERIM problem
  (KNOWN_SURFACE_PROBLEMS in tests_logic.py) until a later stage edits the
  rubric prose that still states the old cap.
- The P35.2 8-word rhythm FLOOR (at least one sentence <= 8 words) is
  REMOVED outright. check_comment no longer requires a short sentence
  anywhere in the comment.
- "paradigm" is REMOVED from BANNED_VOCAB. Unlike the two removals above,
  this one is a genuine code-vs-rubric disagreement, not a preference: the
  rubric's banned-vocab table lists the cell as "paradigm, framework
  (filler)" -- sense-qualified, banned only as filler -- and
  surface_preflight._extract_banned_words already excludes parenthetical-
  qualified cells from parity checking for exactly this reason (P43: this
  list is deliberately non-exhaustive so sense-qualified terms are left to
  the verifier's judgment). "paradigm" should never have been a blind
  substring ban here. "framework" was checked and was never in this list
  either -- correctly, by the same reasoning.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from .core import BANNED_DASH_RE

DASH_INTERRUPTION_RE = re.compile(r"\s[-\u2010-\u2015\u2212]\s|\s[-\u2010-\u2015\u2212]\w|\w[-\u2010-\u2015\u2212]\s")
# Whitespace test: a dash glyph with a space on EITHER side is a separator.
# Bound on both sides (drop-off, K-3, 26-27) is spelling and fine.
# [P59] Retained as a MEASUREMENT, not a ban -- see count_dash_separators().

MAX_QUESTIONS = 2         # [P59] raised from 1. Whether the second question
                          # genuinely follows from the first is the verifier's call.
# MAX_SENTENCE_WORDS removed at P65 (Derek's decision): the P35.2 sentence-word
# cap is no longer enforced in code at all. See the module docstring's "What
# P65 changed" note and surface_preflight.check_threshold_parity, which now
# reports the resulting rubric-prose-vs-code gap until a later stage edits
# the rubric.

BANNED_VOCAB = [
    "mechanism", "cohere", "coherence", "byproduct", "efficacy",
    "leverage", "utilize", "modality", "pedagogy", "pedagogical",
    "edge case",
]  # non-exhaustive by design (P43). The mirror exception is the GENERATOR's
   # call to declare and, as of P70, the code's to verify against the post --
   # see _mirror_honored(). Judgment stays upstream; the checkable half is
   # checked.
   # "paradigm" removed at P65: the rubric's own banned-vocab table lists it
   # as "paradigm, framework (filler)" -- sense-qualified, filler-only -- so
   # it was never a legal blind substring ban per _extract_banned_words'
   # own exclusion rule (P43). "framework" was checked and was never on
   # this list either, for the identical reason.
   # "edge case" added at P103: the rubric's 3i Check 1 table has listed it
   # as an UNqualified hard ban (no mirror `*`, no sense parenthetical) and
   # the P35.4 FAIL anchor is built on it, but this enforced list had fallen
   # behind -- surface_preflight.check_banned_vocab_parity flagged the gap.
   # The two-word phrase is enforced by the same `\b{w}\b` search as any
   # one-word entry; nothing here requires single words.

HU_NAME_RE = re.compile(r"huddle\s*up|huddleup", re.IGNORECASE)
# [C8] prompts/repair_system.md line 10 names "our work" explicitly as
# we/our company framing; the shared verb list did not, so "our work" (not
# immediately followed by "with") slipped through. Split into two branches:
#   - "we" keeps the existing verb list unchanged.
#   - "our" gets its own possessive-noun branch for "our work" ONLY. This is
#     deliberately NOT folded into the "we" verb list -- "we work" alone is
#     ordinary inclusive first-person-plural about the profession ("we work
#     in a system that rewards visible effort..."), not vendor framing, and
#     must keep passing. Do not add "our approach": the rubric tells the
#     generator to use "approach" as the model->approach replacement, so
#     banning it here would fight that rule. No other nouns are added
#     without the same repair-prompt citation "our work" has.
WE_OUR_PITCH_RE = re.compile(
    r"\bwe\s+(help|work with|partner|offer|provide|build)\b"
    r"|\bour\s+(help|work with|partner|offer|provide|build|work)\b",
    re.IGNORECASE)
SYCOPHANT_OPENER_RE = re.compile(r"^\s*(great|awesome|amazing|fantastic|love this)\b", re.IGNORECASE)

# [P60] The know-it-all guard, as a construction rather than a phrase list.
# Derek's banned example is "Worth asking the room what they'll actually track
# afterward." On 2026-07-26 the generator produced "Worth thinking about what
# makes implementation visible in the weeks a coach isn't standing in the
# doorway" (QID 148) -- different verb, identical move: it hands the reader a
# task.
#
# THE VERIFIER CAUGHT IT. QID 148 was Rejected with "Closer instructs the
# reader (know-it-all guard, P59)". This check does NOT fill a verifier hole,
# and an earlier version of this comment claimed it did -- that was wrong.
# It earns its place on cost, not coverage: "Worth <gerund>" in the closer slot
# is unambiguous, so failing it here is free and instant, it frees a
# regeneration attempt instead of burning one on a verifier round-trip, and it
# spends no verifier judgment on something a regex settles. That is the P34
# pattern (a construction test beat a glyph count) applied to a rule the
# verifier already enforces correctly -- defence in depth, deliberately.
WORTH_GERUND_CLOSER_RE = re.compile(r"^\s*worth\s+\w+ing\b", re.IGNORECASE)

# [P62] The imagined-scene imperative as closer scaffold, per
# rubrics/comment_rubric_v1_20.md (Carried forward from P57 section): "Walk into...", "Picture...",
# "Imagine..." opening a sentence, instructing the reader. It was the single
# most-copied scaffold in the v1.6.4 corpus -- it ate 17 of 45 comments
# ("Walk into [place] in [month]. Are you watching X, or trusting Y?"), 11
# approved, 1 posted (rubric:24, rubric:66).
#
# prompts/generation_system.md:21 currently tells the generator this scaffold
# is "rejected in code" -- it was not. The only adjacent coverage is
# check_closer_novelty, and that is a REUSE CAP (CLOSER_MAX_REUSE = 2), not a
# ban, built from a census of Reviewer_Decision == "Approve" rows on a
# 30-day window (generation.py:172, :191) -- so while the verifier is paused
# that census has nothing to count and the scaffold passes without limit.
# This check closes that gap directly, the same way WORTH_GERUND_CLOSER_RE
# closes the know-it-all gap: a construction test on the closer slot, cheap
# and unambiguous, so it costs nothing and frees a regeneration attempt
# instead of a verifier round-trip.
#
# Three verbs only, per the rubric's own citation -- "walk into", "picture",
# "imagine". Matched as a sentence-OPENING imperative only ("^" anchor on the
# sentence), so "I can picture the room" and "The picture that data paints"
# both keep passing; only the bare instruction at the top of the sentence is
# the banned move.
IMAGINED_SCENE_CLOSER_RE = re.compile(
    r"^\s*(walk\s+into|picture|imagine)\b", re.IGNORECASE)

# [2026-08-01, probe run 30705011872] Two defects in the "model" ban, both
# measured live (mechanical pass rate 6/6 -> 4/6, both failures legitimate
# uses), catalogued as C7 in docs/comment_defect_register.md:
#
# (1) Mirror exception. HISTORY, because this flipped twice and the reasoning
#     matters more than the outcome. First diagnosis: "model" was wrongly
#     excluded from the shared `mirrored_terms` loop -- WRONG, and withdrawn.
#     MEASURED in rubrics/comment_rubric_v1_20.md: "model" is NOT one of the
#     14 rows of the banned-vocabulary table, it is Hard Rule 3, and the
#     mirror footnote is scoped to that table, so by structural position it
#     never reached Hard Rule 3. Code with no escape MATCHED the rubric, and
#     C7b in docs/comment_defect_register.md had said so first.
#     RESOLVED at P70: the account owner granted Hard Rule 3 an explicit
#     mirror exception, so the rubric now says what the code briefly assumed.
#     The escape below is licensed by that rubric text, not by this module.
#     It is NOT the old unverified escape: see _mirror_honored() -- a
#     declaration is now evidence-bound for EVERY mirrored term, not just
#     "model".
#
# (2) No verb/noun distinction. The rubric bans "model" as a NOUN meaning
#     framework/paradigm ("use 'approach' if needed") -- Hard Rule 3. "A
#     coach can model an intervention" is the VERB, meaning demonstrate, a
#     different word entirely, never named by the rule.
#
# MODEL_VERB_PRECEDER_RE is a PROXY for "model is being used as a verb," not
# a parser -- it is stated as a proxy per this repo's own rule (see the
# private-school keyword-list precedent cited in rubric-patcher). What it
# actually checks: "model" preceded by a modal/auxiliary or infinitive "to"
# (can/could/will/would/should/must/may/might/to/help(s|ed)/let), which is
# the shape every real verb use takes ("A coach CAN MODEL...", "this HELPS
# MODEL...", "we WILL MODEL..."). KNOWN MISS, stated plainly: a bare-subject
# verb use with no preceding modal -- "Coaches model this daily." -- will
# still fire and fail, because nothing distinguishes it structurally from
# the banned noun ("That model is the wrong lens"). That is a false positive
# this proxy accepts, not a case it claims to catch; it is not addressed
# here.
BANNED_MODEL_RE = re.compile(
    r"(?<!\brole[\s-])\bmodel\b(?!\s+(?:classroom|school)\b)", re.IGNORECASE)
MODEL_VERB_PRECEDER_RE = re.compile(
    r"\b(?:can|could|will|would|should|must|may|might|to|helps?|helped|let)"
    r"\s+$", re.IGNORECASE)
# Python's re module requires FIXED-WIDTH lookbehind, and the modal
# alternation above is variable-width ("to" vs "helped"), so the verb escape
# cannot be a lookbehind on the main pattern the way role/model-classroom
# are. Checked instead as a forward search anchored to end-of-string ($)
# against the text slice immediately BEFORE each "model" match -- see
# _model_banned() below.


# [P70] The mirror exception becomes EVIDENCE-BOUND, for every term.
#
# Until now a mirror declaration was taken entirely on trust: the generator
# said "I used this word only because the post uses it" and the check believed
# it. That was tolerable while the exception covered the banned-vocab table
# only. It stops being tolerable the moment Hard Rule 3 joins it, because
# "model" is the researcher-register word the generator reaches for ANYWAY --
# an unverified declaration would convert a hard rule into a permission slip
# the generator issues to itself. So the declaration is now checked against
# the post.
#
# MIRROR_EVIDENCE_SUFFIXES is a PROXY for "the author uses this word",
# stated as a proxy per this repo's rule. What it actually checks: the term
# appears in the post as a whole word, optionally with one of four common
# inflections. It deliberately does NOT stem further. A looser prefix match
# ("effic") would let a post saying "efficient" license a comment saying
# "efficacy", and a post saying "pedagogical" license "pedagogy" -- different
# words, and licensing them is the exact import the ban exists to stop.
# KNOWN MISS, stated plainly: irregular inflections (a post saying "modelling"
# with two l's, or an author's plural the four suffixes do not cover) will not
# license the term, and the comment fails. That is the closed side of the
# default, and it is where this proxy is meant to err.
MIRROR_EVIDENCE_SUFFIXES = r"(?:s|es|ing|ed)?"


def _post_uses(term: str, post_text: str) -> bool:
    """PROXY -- see MIRROR_EVIDENCE_SUFFIXES above for what it approximates
    and what it knowingly misses."""
    term = term.strip()
    if not term:
        return False
    return bool(re.search(rf"\b{re.escape(term)}{MIRROR_EVIDENCE_SUFFIXES}\b",
                          post_text, re.IGNORECASE))


def _mirror_honored(term: str, mirrored: set[str], post_text: str | None) -> bool:
    """Is a declared mirror exception granted for `term`?

    post_text=None means "no post was supplied to check against". The
    declaration is then taken on trust, which is the pre-P70 behavior and is
    what the offline test corpus and any caller without a row relies on.
    PRODUCTION MUST PASS THE POST -- src/generation.py has `row` in scope at
    the call site and passes row["Post_Text"]; tests_logic.py asserts that
    call site still does, because dropping the argument would silently return
    the whole mirror mechanism to trust-me without failing anything else."""
    if term not in mirrored:
        return False
    if post_text is None:
        return True
    return _post_uses(term, post_text)


def _model_banned(text: str, mirrored: set[str], post_text: str | None) -> bool:
    """True if "model" fires the ban. Two escapes, both narrow:
    the P70 evidence-bound mirror exception (defect 1), and the verb sense
    (defect 2) -- see MODEL_VERB_PRECEDER_RE above for the documented miss."""
    if _mirror_honored("model", mirrored, post_text):
        return False
    for m in BANNED_MODEL_RE.finditer(text):
        if MODEL_VERB_PRECEDER_RE.search(text[:m.start()]):
            continue
        return True
    return False


@dataclass
class CheckResult:
    ok: bool
    failures: list[str] = field(default_factory=list)


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.?!])\s+", text.strip())
    return [p for p in parts if p]


def check_comment(text: str, mirrored_terms: set[str] | None = None,
                  post_text: str | None = None) -> CheckResult:
    """mirrored_terms: banned/technical words the GENERATOR declared as
    mirroring the post's own vocabulary (P35 mirror exception). Only the
    generator judges whether the word is the author's own working term, so
    only it can make that call; declarations are logged to the run summary per
    the rubric's own requirement. Undeclared banned words remain hard failures.

    post_text: the post the comment answers. [P70] A declaration is honored
    only if the post demonstrably uses the term -- the claim is checkable even
    though the judgment is not, so it is checked. Omitting it takes
    declarations on trust (pre-P70 behavior); see _mirror_honored()."""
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
    for label, pat in COMMENT_FINGERPRINT_RES:
        if pat.search(text):
            fails.append(f"P117 comment fingerprint: {label}")
    # [C7a] Hard Rule 3 / Step 4 targets researcher-register "model" ("the
    # model of instruction", "an MTSS model"), not ordinary praise. Excluded
    # compounds, each a plain-English use of "model" that is not the register
    # this rule polices -- kept short and specific, not invented broadly:
    #   role model / role-model -- praise for a PERSON, the false positive on
    #                              record (leading word, so a fixed-width
    #                              lookbehind; hyphen and space both covered)
    #   model classroom / model school -- praise for a place/practice, same
    #                              register as "role model" (trailing word,
    #                              so a lookahead)
    # [P70] Mirror escape now applies here too, on the same evidence-bound
    # terms as BANNED_VOCAB below -- Hard Rule 3 carries an explicit mirror
    # exception as of rubric v1.18. Verb escape (defect 2 above):
    # MODEL_VERB_PRECEDER_RE is a PROXY, documented at its definition, for
    # "the verb, not the noun."
    if _model_banned(text, mirrored, post_text):
        fails.append('banned word "model" (use "approach")')
    if HU_NAME_RE.search(text):
        fails.append("HARD RULE 1: names HuddleUp")
    if WE_OUR_PITCH_RE.search(text):
        fails.append("P51 pitch guard: we/our company framing")
    for w in BANNED_VOCAB:
        if _mirror_honored(w, mirrored, post_text):
            continue  # declared mirror exception, evidenced in the post [P70]
        if re.search(rf"\b{w}\b", text, re.IGNORECASE):
            fails.append(f"P35 banned vocabulary: {w}")
    sents = _sentences(text)
    if sents and WORTH_GERUND_CLOSER_RE.match(sents[-1]):
        fails.append('P55 know-it-all closer: "Worth <verb>ing..." hands the reader a task')
    # [P62] Scoped to the closer SLOT, not the whole comment -- "Imagine" mid-
    # comment is not the banned scaffold. Checked over the FINAL sentence and
    # the PENULTIMATE sentence, the same two-sentence window closer_signature()
    # uses, because the real 17/45 corpus form put the imperative in the
    # penultimate slot ("Walk into X in [month]. Are you watching..."), not
    # the final one. A final-sentence-only check would miss the construction
    # this rule exists to catch.
    if sents and (IMAGINED_SCENE_CLOSER_RE.match(sents[-1])
                  or (len(sents) >= 2 and IMAGINED_SCENE_CLOSER_RE.match(sents[-2]))):
        fails.append('P62 imagined-scene closer: "Walk into.../Picture.../Imagine..." '
                      'instructs the reader (STILL BANNED in any closer)')
    # [P65] The P35.2 sentence-word CAP and 8-word FLOOR are both REMOVED
    # (Derek's decision, same basis as P59): no check on sentence length
    # remains here at all. See the module docstring's "What P65 changed" note.
    return CheckResult(ok=not fails, failures=fails)


# [#221, from #220] Non-fatal SOFT length cap, pinned from the live POSTED
# `Generated_Comment` distribution measured 2026-08-17: mean ~102 / median 101
# words. 95 is the top of Derek's ~85-95 ideal band; the hard 150-word ceiling
# above is a practical no-op against that distribution (max observed length
# 144). Deliberately NOT part of `check_comment`/`CheckResult` -- it must never
# fail a draft, drop it, or count toward B4. See `over_soft_length` below.
COMMENT_SOFT_MAX_WORDS = 95


def over_soft_length(text: str) -> int | None:
    """Word count when the draft exceeds the SOFT cap, else None. [#220]
    Non-fatal: unlike check_comment's hard 20-150 bound this never appears
    in CheckResult.failures and never contributes to a drop or B4. Same
    word-splitting as check_comment (text.split())."""
    n = len(text.split())
    return n if n > COMMENT_SOFT_MAX_WORDS else None


def count_dash_separators(text: str) -> int:
    """PURE [P59]: how many dashes are used as clause separators. The P34
    whitespace test survives as a MEASUREMENT -- a dash with space on either
    side is a separator; bound on both sides (drop-off, K-3, 26-27) is
    spelling. Reported per run so that "allowed in moderation" stays
    observable; deliberately not a failure, since Derek set no numeric cap
    and inventing one here would re-create the rule he just removed."""
    bound_stripped = re.sub(r"(?<=\w)[-‐-―](?=\w)", "", text)
    return len(re.findall(r"[-‐-―−]", bound_stripped))


# [#217, Arm B+ rule 5] Em dash / en dash ONLY -- the plain hyphen is
# untouched, deliberately. The glyph set lives in `core.BANNED_DASH_RE`, shared
# with the inbound surface's own `_has_banned_dash` so the two report-only
# checks cannot drift. This is NOT count_dash_separators' wider P59 glyph range
# (which includes the hyphen used as a clause separator and never gates): rule 5
# re-bans the specific AI-tell glyphs, not Derek's own hyphen usage.

# [P117 / issue #186] Measured cross-post comment fingerprints. This is a
# NARROW deterministic backstop for the exact constructions repeated in Derek's
# 91-comment audit; the governing rule remains construction-level in the rubric.
# It knowingly misses synonym migration and broader rhetorical sameness, which
# recent-style memory handles at generation time. Exact phrases are hard because
# every occurrence in the triggering corpus was the defect, not legitimate
# domain vocabulary. Keep this list synchronized with the generation and repair
# surfaces.
COMMENT_FINGERPRINT_RES: list[tuple[str, re.Pattern]] = [
    ("put your finger on", re.compile(r"\b(?:you(?:'|’)ve?\s+)?put your finger on\b", re.IGNORECASE)),
    ("the part I'd add", re.compile(r"\bthe part i(?:'|’)d add\b", re.IGNORECASE)),
    ("what I'd add", re.compile(r"\bwhat i(?:'|’)d add\b", re.IGNORECASE)),
    ("you're naming the part", re.compile(r"\byou(?:'|’)re naming the part\b", re.IGNORECASE)),
    ("you've named the part", re.compile(r"\byou(?:'|’)ve named the part\b", re.IGNORECASE)),
    ("what lands for me", re.compile(r"\bwhat lands for me\b", re.IGNORECASE)),
    ("keep coming back to", re.compile(r"\bkeep coming back to\b", re.IGNORECASE)),
    # [P118] The two "worth" phrases were stated as hard-banned at P117 but were
    # only caught by P55's closer check (final sentence STARTING "Worth ...ing"),
    # so mid-sentence uses posted (queue row 1022, 2026-09-20).
    ("worth sitting with", re.compile(r"\bworth sitting with\b", re.IGNORECASE)),
    ("worth staying with", re.compile(r"\bworth staying with\b", re.IGNORECASE)),
    # [P118, Derek 2026-09-25] "stands out" as a verdict about the post/author:
    # 42 posted comments, 8 of 89 at v1.44, every one the verdict usage. A PROXY
    # for "a verdict about what matters": it also rejects a non-verdict use ("a
    # student who stands out") -- accepted; the exception defaults closed and a
    # false positive is regenerated, never posted.
    ("stands out", re.compile(r"\b(?:stands?|stood|standing)\s+out\b", re.IGNORECASE)),
    # [P120, Derek 2026-09-26] Account-wide hard bans: the literal "connect"
    # asks the P120 connection language must never collapse into (too literal,
    # too repetitive). Only the approved P120_CONNECTION_PHRASES may invite
    # further contact, and only when code requested one.
    ("I'd love to connect", re.compile(r"\bi(?:'|\u2019)d love to connect\b", re.IGNORECASE)),
    ("hope we can connect", re.compile(r"\bhope we can connect\b", re.IGNORECASE)),
    # [P121, Derek 2026-10-05] Voice bans from his edits on the Oct 1-4 reply
    # drafts, account-wide for comments AND replies (auto_reply.REPLY_BANNED_LABELS
    # names the subset its send-time guard applies). Measured in posted comments:
    # "quietly" 165 lifetime / 17 of 208 at v1.47, "keep turning over" 26 / 5,
    # "what's the read" 6, "cabinet" 4 / 1. "I keep coming back to" is already
    # covered by the P117 "keep coming back to" entry above.
    # PROXY: "cabinet" bans the WORD, also a legitimate K-12 noun (a district's
    # leadership cabinet) with no mirror exception -- Derek's explicit call; a
    # comment on a post about a cabinet must say it another way. Defaults closed.
    ("quietly", re.compile(r"\bquietly\b", re.IGNORECASE)),
    ("cabinet", re.compile(r"\bcabinets?\b", re.IGNORECASE)),
    ("what's the read", re.compile(r"\bwhat(?:'|’)?s the read\b|\bwhat is the read\b", re.IGNORECASE)),
    ("keep turning over", re.compile(
        r"\b(?:keep|keeps|kept|keeping)\s+turning(?:\s+(?:it|that|this|them))?\s+over\b", re.IGNORECASE)),
]


# [P120] The "visible implementation" closer's CONNECTION LANGUAGE: the closed,
# Derek-approved set (2026-09-26). This tuple is the SOURCE OF TRUTH; rubric
# §3e, generation_system.md and repair_system.md must list exactly these, which
# surface_preflight.check_p120_phrase_parity enforces. Code -- not the model --
# picks which phrase a comment uses (generation's P120 rotation), so none repeats
# back to back. A named, explicit exception to Hard Rule 2 ("never pitch a
# meeting"): allowed ONLY when code requested it for that comment.
P120_CONNECTION_PHRASES: tuple[str, ...] = (
    "I'd love to swap ideas on that if you're open to it.",
    "I'd be interested in finding out how you're approaching it.",
    "I'd love to find out how you're trying to solve that.",
    "I'd be interested in learning more about how you're thinking about it, if you're open to it.",
)


def _p120_norm(text: str) -> str:
    """Lowercase, curly->straight apostrophes, collapse whitespace, drop a
    trailing period -- so a phrase matches however the model punctuates the end."""
    t = re.sub(r"\s+", " ", (text or "").replace("\u2019", "'").lower()).strip()
    return t[:-1] if t.endswith(".") else t


def p120_phrases_present(text: str) -> list[str]:
    """PURE [P120]. The approved connection phrases that appear in `text`."""
    norm = _p120_norm(text)
    return [p for p in P120_CONNECTION_PHRASES if _p120_norm(p) in norm]


def check_p120(text: str, requested: bool, phrase: str | None = None) -> CheckResult:
    """PURE [P120]. The mechanical half of the P120 closer, used by the
    never-drop repair route in generation._generate_one.

    - requested (code asked for P120 AND the generator declared the post in the
      pool): the closing must carry a genuine question -- a '?' in the last three
      sentences (the structure is statement -> question -> optional connection);
      and when `phrase` is given, that EXACT approved phrase must appear.
    - on EVERY comment: no approved connection phrase may appear except the one
      code requested -- connection language lives only where code put it.

    PROXY, stated: "a '?' in the closing" stands in for "a genuine curiosity
    question"; whether it is genuine (not rhetorical, not gap-probing where the
    post named no gap) is the generator's call under §3e, not this check's."""
    fails: list[str] = []
    present = p120_phrases_present(text)
    wanted = phrase if requested else None
    for p in present:
        if p != wanted:
            fails.append(f'P120 connection phrase not requested for this comment: "{p}"')
    if requested:
        tail = " ".join(_sentences(text)[-3:])
        if "?" not in tail:
            fails.append("P120 closer missing its curiosity question")
        if phrase and phrase not in present:
            fails.append(f'P120 requested connection phrase missing: "{phrase}"')
    return CheckResult(ok=not fails, failures=fails)


# [#217, Arm B+ rule 5] Named AI-tells. A PROXY, and written down as one:
# these are the concrete, regex-expressible members of the prompt's rule-5
# list. What it knowingly MISSES (not mechanically detectable here, left to the
# generator's own compliance and Derek's live read): the rule-of-three cadence,
# over-balanced hedging. What it catches is the phrase-level tells plus a
# heavy-semicolon heuristic. Non-exhaustive and subordinate to the prompt rule,
# per the P43 pattern -- this surfaces the obvious ones for review, it does not
# define the rule.
_AI_TELL_RES: list[tuple[str, re.Pattern]] = [
    ("genuinely", re.compile(r"\bgenuinely\b", re.IGNORECASE)),
    ("what strikes me", re.compile(r"\bwhat strikes me\b", re.IGNORECASE)),
    ("what lands hardest", re.compile(r"\bwhat lands hardest\b", re.IGNORECASE)),
    ("the thing that jumps out", re.compile(r"\bthe thing that jumps out\b", re.IGNORECASE)),
    ("the interesting thing about", re.compile(r"\bthe interesting thing about\b", re.IGNORECASE)),
]

# [#217, Arm B+ rule 5] The antithesis construction: negation-then-correction
# (name an obvious reading only to overturn it). A PROXY for the CONSTRUCTION,
# not a phrase list -- these patterns approximate the not-X-but-Y pivot the
# prompt bans at the construction level. Report-only, so a false positive costs
# a note; the patterns are deliberately anchored on the pivot's own connective
# tissue (the negated verb rejoined by "it's"/"they're", "not so much ... as",
# "less like ... more like", "not ..., but") rather than on any content words.
_ANTITHESIS_RES: list[re.Pattern] = [
    re.compile(r"\b(isn't|aren't|is not|are not|wasn't|weren't|it's not|they're not)\b"
               r"[^.?!]*?,\s*(it'?s|they'?re|it is|they are)\b", re.IGNORECASE),
    re.compile(r"\bnot so much\b[^.?!]*\bas\b", re.IGNORECASE),
    re.compile(r"\bless like\b[^.?!]*\bmore like\b", re.IGNORECASE),
    re.compile(r"\bnot\b[^.?!]*,\s*but\b", re.IGNORECASE),
]


def rule5_flags(text: str) -> list[str]:
    """PURE [#217, Arm B+ rule 5]. REPORT-ONLY detect-and-flag for the three
    rule-5 surface tells -- em/en dashes, named AI-tells, and the antithesis
    construction -- returning a list of stable, human-readable flag labels for
    whatever it finds (empty list = clean).

    This never gates and never raises a mechanical failure, mirroring the
    inbound reply/DM surface's own no-dash flag (src/inbound_generation, which
    appends offending rows to a run-summary list rather than dropping them) and
    the P59 count_dash_separators posture. Rule 5 is enforced at generation
    time by the prompt; this is the visibility layer Derek reviews the live
    output against, per the #217 gate (review post-land, not a pre-land block).
    Making it a gate would risk B4-halting the pipeline on a compliance miss
    the generator should have caught, which is the opposite of what a
    review-time signal is for."""
    flags: list[str] = []
    if BANNED_DASH_RE.search(text) or re.search(r"\s-\s", text):
        # C1 normalizes em/en glyphs to a spaced ASCII separator before queueing.
        # Preserve the existing telemetry label so live before/after counts and
        # historical tests remain comparable.
        flags.append("em/en dash")
    for label, pat in _AI_TELL_RES:
        if pat.search(text):
            flags.append(f"tell: {label}")
    if text.count(";") >= 2:
        flags.append("heavy semicolons")
    if any(pat.search(text) for pat in _ANTITHESIS_RES):
        flags.append("antithesis")
    return flags


# [stop-slop] Intensifier-adverb tells, REPORT-ONLY -- same posture as
# rule5_flags (flag-and-report, never a gate, never raises). Stolen from the
# stop-slop skill's "-ly / intensifier" list, but SCOPED BY MEASUREMENT, not
# copied wholesale. A 2026-09-14 census of 888 live Generated_Comment cells ran
# the whole stop-slop catalogue against our real output: the essay-style tells
# it leads with -- throat-clearing openers ("here's the thing", "the truth
# is"), emphasis crutches ("let that sink in"), filler ("at its core"),
# false-agency ("the data tells us"), dramatic fragmentation -- occurred ~0
# times, because our comments are 85-95-word replies, not essays. Encoding a
# rule for a pattern that never fires is the speculative-rule mistake
# (rubric-patcher Step 1), so those are deliberately NOT here. What the census
# DID find pervasive is the intensifier adverb: "actually" 589, "just" 215,
# "really" 49, "honestly" 3, "simply" 2. That -- and only that -- is what this
# flag reports.
#
# A PROXY, stated as one: an intensifier/hedge adverb is usually an emphasis
# crutch that adds nothing ("this actually matters" == "this matters"). It
# KNOWINGLY MISSES legitimate uses ("just one teacher", "the actual score",
# "really struggling"), which is the whole reason it is REPORT-ONLY and MUST
# NOT become a gate: at ~66% of comments using "actually" a hard fail would
# drop most of the batch, and mid-B4-ratchet a new drop reason is the exact
# thing to avoid (the P60 lesson: "a false positive here costs a regeneration,
# which is how B4 comes back"). Reduction happens at GENERATION time via the
# prompt's plain-register note (prevention); this is the visibility layer that
# measures whether that guidance is working. Non-exhaustive and subordinate to
# the prompt (P43). "genuinely" is deliberately absent -- rule5_flags already
# owns it as a named tell, and one tell has one home.
INTENSIFIER_ADVERBS = ("actually", "just", "really", "honestly", "simply",
                       "literally", "truly")
_INTENSIFIER_RE = re.compile(
    r"\b(?:" + "|".join(INTENSIFIER_ADVERBS) + r")\b", re.IGNORECASE)


def slop_flags(text: str) -> list[str]:
    """PURE [stop-slop], REPORT-ONLY: intensifier-adverb tells in `text`.
    Returns ["adverb: <word>", ...] once per DISTINCT adverb found, in order of
    first appearance (empty list = clean). Never gates, never raises -- the same
    posture as rule5_flags. See INTENSIFIER_ADVERBS above for what this is a
    proxy for, why it is scoped to adverbs alone, and why it must stay
    report-only."""
    found: list[str] = []
    seen: set[str] = set()
    for m in _INTENSIFIER_RE.finditer(text or ""):
        w = m.group(0).lower()
        if w not in seen:
            seen.add(w)
            found.append(f"adverb: {w}")
    return found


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
#     read_prior_closers); this module stays pure.
CLOSER_MAX_REUSE = 2   # [P59] DELIBERATELY UNCHANGED. Raising it was considered
                       # and rejected: the B4 pressure came from the unbounded
                       # census and the single mandated move, and both are fixed
                       # directly (rolling window + family cap). Loosening this
                       # too would weaken P57's guard AND make it impossible to
                       # attribute any improvement to the right change. If the
                       # scaffold check is still a top drop reason after a clean
                       # cycle, revisit it then, with evidence.


def _strip_p120_tail(sents: list[str]) -> list[str]:
    """PURE: drop trailing sentences that are EXACTLY an approved P120 connection
    phrase. Shared by every closer-reuse check (P57 closer_signature, P60
    _closer_sentence): the phrase is code-supplied fixed text, so measuring it
    as the model's closer makes every landed P120 look like template reuse of
    the previous one. Its variety is owned by the P120 rotation."""
    approved = {_p120_norm(p) for p in P120_CONNECTION_PHRASES}
    out = list(sents)
    while out and _p120_norm(out[-1]) in approved:
        out = out[:-1]
    return out


def closer_signature(text: str) -> tuple[str, ...]:
    """PURE: structural fingerprint of a comment's closer -- the opening bigram
    of its final sentence, plus that of the penultimate sentence (the scaffold
    slot: 'walk into ...' / 'picture ...' lived there). Content words are
    ignored; only the opening scaffold matters, which is what repeats."""
    sents = _sentences(text)
    # [P57 x P120, 2026-11-26] An approved P120 connection phrase is CODE-SUPPLIED
    # fixed text, not a scaffold the model chose, so it is not fingerprinted:
    # trailing sentences that ARE an approved phrase are dropped before taking
    # the two-sentence window. Without this, code mandated a phrase whose first
    # two words P57 then counted as a reused scaffold: two of the four phrases
    # open "I'd love", so after two landed P120s every later "I'd love" request
    # was a GUARANTEED drop (live run 2026-11-25: Kirra Guard, Jeanne Schopf,
    # both "i'd love..." after regen). Phrase variety is owned by the P120
    # rotation (code picks, never back to back), so P57 loses nothing it was
    # guarding. Only an EXACT approved phrase is skipped; any other "I'd love..."
    # close is still fingerprinted and still capped.
    sents = _strip_p120_tail(sents)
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


def saturated_closers(prior_counts: dict[str, int],
                      max_reuse: int = CLOSER_MAX_REUSE) -> list[str]:
    """PURE [A1, #319]: the closer opening-bigrams that have ALREADY hit the
    reuse cap in the current census -- exactly the set check_closer_novelty
    would reject. Any comment whose closer opens with one of these is a
    guaranteed P57 drop.

    This is the prevention counterpart to the gate, and it exists to break the
    P57 ratchet's spend+drop cost, not to change what the gate does. Today the
    generator writes every first attempt BLIND to the census: it learns a stem
    is dead only from the regen feedback AFTER a failed, paid attempt, and with
    a small stem vocabulary it rediscovers the same handful of dead openings day
    after day (the 2026-09 survivor slide 30->11, ~90% of drops P57). Handing
    the generator this list up front lets it dodge the dead openings on attempt
    0 instead of burning a regeneration on each -- the gate still enforces,
    unchanged, so a stem that slips through is caught exactly as before.

    Sorted by descending count then bigram: deterministic for the prompt, and a
    caller that caps the list shows the WORST offenders first. Returns the bare
    bigrams ('what have', 'curious what'); the generation surface is where they
    are wrapped into the avoid-instruction (build_generation_user's caller)."""
    return [sig for sig, n in sorted(prior_counts.items(),
                                     key=lambda kv: (-kv[1], kv[0]))
            if n >= max_reuse]


# --- Opener novelty [B, #319] -----------------------------------------------
# The closer axis has had a novelty census + gate since P57; the OPENER (first
# sentence) had none -- and the 2026-09-19 census (docs/opener_census_2026-09-19.md)
# found the opening bigram "you put" at 28% of the last 150 posted comments, the
# #210 monoculture relocated one clause up, where nothing enforced novelty.
# check_opener_novelty / saturated_openers mirror check_closer_novelty /
# saturated_closers EXACTLY, pointed at the first sentence, and reuse the same
# opening-bigram tokenizer so opener and closer stems are directly comparable.
OPENER_MAX_REUSE = 10  # PROXY, and stated as one: this approximates ">~10% of
                       # the recent 100-comment census is one opening bigram."
                       # DELIBERATELY looser than CLOSER_MAX_REUSE (2): a closer
                       # scaffold repeating is always a tell, but the you-first
                       # opener FORM is WANTED (Hard Rule 19 / §3f) and
                       # legitimately spreads across many opening bigrams ("you
                       # put", "you named", "you drew"...), so a low cap would
                       # flag the whole wanted form. Only an EXTREME outlier
                       # bigram is a monoculture -- "you put" ran 28% of a
                       # 100-window while a healthy you-first spread tops near
                       # 10%. What it knowingly MISSES: two openers that share a
                       # FORM but not the first two words read as distinct here,
                       # exactly as the closer bigram misses a reworded scaffold.
                       # Calibrate from the report-only hit rate before this
                       # becomes a gate.


# [P119] VERDICT-OPENER detector -- rubric §3f(2)'s banned construction made
# checkable: the first sentence delivers a verdict about a fragment of the post
# ("[X] is the part/one/line...", "[X] is what makes...", "[X] is a sharp way
# to...", "...stays with me"). It feeds a NEVER-DROP repair route in
# generation._generate_one (the C1 dash pattern), never hard_ok and never a drop.
#
# STATED AS A PROXY. It approximates "the first sentence assesses which part of
# the post matters" with six surface shapes found in the v1.44 corpus, checked
# only in the FIRST sentence and only in its first 28 words. It catches the
# you-subject form ("You naming X is the part I'd build on") on purpose -- same
# verdict, different subject. It KNOWINGLY MISSES: "is where this connects...",
# "is one I don't see..." (excluded: the same shape opens legitimate
# personal-experience lines, "is one I've watched break down"), and any verdict
# without a copula. It EXCLUDES a match inside a subordinate clause (after a
# break, "because/that/since/..."), which is a claim about an idea, not the post.
# Measured 2026-09-25 against a hand-labelled v1.44 corpus (89 posted first
# sentences: 67 verdict / 16 not / 6 borderline): recall 64/67, 0/16 false
# positives; 51 of 281 v1.41-v1.43 first sentences flagged, ~49 clear verdicts.
_VO_COP = r"\b(?:is|are|was|were|'s)\s+"
_VO_ASSESS_NOUN = (r"(?:part|parts|piece|line|one|bit|detail|thing|word|number|item|point|move|"
                   r"question|distinction|premise|idea|reframe|pivot|shift|heart|choice|signal|"
                   r"cost|game|ballgame|kind of thing|framing|cut|lens)")
VERDICT_OPENER_SHAPES: list[tuple[str, re.Pattern]] = [
    ("is the [assessment]", re.compile(
        _VO_COP + r"the\s+(?:\w+[\s-]+){0,2}?" + _VO_ASSESS_NOUN + r"\b", re.IGNORECASE)),
    ("is what [verb]s", re.compile(
        _VO_COP + r"what\s+(?:makes?|reframes?|gives?|keeps?|turns?|changes?|matters|lands|shifts?)\b",
        re.IGNORECASE)),
    ("graded move", re.compile(
        _VO_COP + r"(?:a|an|the)\s+(?:\w+\s+)?(?:sharp|sharper|clean|cleaner|clever|smart|rare|useful|"
        r"right|honest|elegant|nice)\s+(?:way|cut|move|call|reframe|forcing function|name|lens|framing|"
        r"one|part|sign)\b", re.IGNORECASE)),
    ("reflective tag", re.compile(
        r"\b(?:stays? with me|stops? me|i keep turning over|i(?:'|\u2019)d (?:want to )?sit (?:with|on|in on)|"
        r"(?:what|the one|the part|the line) i(?:'|\u2019)d point|reframes this for me|"
        r"worth (?:holding onto|naming)|i want to sit with)\b", re.IGNORECASE)),
    ("does a lot of work", re.compile(
        r"\bdoes\s+(?:a lot of|real|the heavy|most of the)\s+(?:work|lifting)\b", re.IGNORECASE)),
    ("is the whole game", re.compile(
        _VO_COP + r"the\s+(?:whole|real)\s+(?:game|ballgame|heart|story)\b", re.IGNORECASE)),
]
_VO_GRADE_VERB = re.compile(r"\b(?:rings true|cuts through|is spot on)\b", re.IGNORECASE)
_VO_SUBORD = re.compile(
    r"^\s*(?:because|since|that|so|if|when|while|although|though|which means)\b", re.IGNORECASE)
VERDICT_OPENER_HEAD_WORDS = 28


def _vo_in_subordinate(head: str, start: int) -> bool:
    """True if the match sits in a clause that opens with a subordinator AFTER a
    break (, ; :). A sentence-initial "That/This" is a DETERMINER ("That 25/75
    split is the honest reframe"), never a subordinator, so it never excludes."""
    cut = max(head.rfind(c, 0, start) for c in ",;:")
    return cut >= 0 and bool(_VO_SUBORD.match(head[cut + 1:start]))


def verdict_opener(text: str) -> str | None:
    """PURE [P119]: the shape label when the comment's FIRST sentence is a
    verdict about a fragment of the post, else None. See the block comment
    above for what this is a proxy for and what it knowingly misses."""
    sents = _sentences(text or "")
    if not sents:
        return None
    head = " ".join(sents[0].split()[:VERDICT_OPENER_HEAD_WORDS])
    for label, pat in VERDICT_OPENER_SHAPES:
        for m in pat.finditer(head):
            if not _vo_in_subordinate(head, m.start()):
                return label
    if _VO_GRADE_VERB.search(head) and re.match(r"^\s*(?:the|that|this)\b", head, re.IGNORECASE):
        return "graded verb"
    return None


def opener_signature(text: str) -> tuple[str, ...]:
    """PURE [B, #319]: structural fingerprint of a comment's OPENER -- the
    opening bigram of its FIRST sentence. Mirror of closer_signature (which
    fingerprints the LAST/penultimate sentences); the tokenizer is identical
    (letters and apostrophes, lowercased, first two words) so opener and closer
    stems line up and a future opener gate matches the census that measured it.
    Returns () for empty text or a text with no word characters."""
    sents = _sentences(text)
    if not sents:
        return ()
    words = re.findall(r"[a-z']+", sents[0].lower())
    stem = " ".join(words[:2])
    return (stem,) if stem else ()


def check_opener_novelty(text: str, prior_counts: dict[str, int],
                         max_reuse: int = OPENER_MAX_REUSE) -> CheckResult:
    """Fail when this comment's opener bigram has already been used max_reuse
    times across the recent approved/posted census plus the current batch --
    exact mirror of check_closer_novelty, pointed at the first sentence.

    REPORT-ONLY on its first live cycle [B, #319]: it is deliberately NOT in
    generation._generate_one's hard_ok, so a hit is surfaced (generate_comments'
    OPENER NOVELTY block) and fed to the prompt as an avoid-list, never
    regenerated. The closer version's false positives cost a regen, which is how
    B4 comes back at cap 45 >> supply -- so the hit rate is measured before this
    is promoted to a gate."""
    for sig in opener_signature(text):
        used = prior_counts.get(sig, 0)
        if used >= max_reuse:
            return CheckResult(
                ok=False,
                failures=[f"opener bigram reuse: \"{sig}...\" already used "
                          f"{used} times in recent comments"],
            )
    return CheckResult(ok=True)


def saturated_openers(prior_counts: dict[str, int],
                      max_reuse: int = OPENER_MAX_REUSE) -> list[str]:
    """PURE [B, #319]: the opener bigrams that have ALREADY hit the reuse cap in
    the current census -- exactly the set check_opener_novelty would reject.
    Mirror of saturated_closers: fed to the generation prompt up front as a
    P61-safe avoid-list (a NEGATIVE list, never an example to copy) so the
    generator dodges the monoculture opening on attempt 0 instead of the
    pipeline learning it only after the fact. Sorted worst-first (descending
    count, then bigram) so a caller that caps the list keeps the most over-used
    openers."""
    return [sig for sig, n in sorted(prior_counts.items(),
                                     key=lambda kv: (-kv[1], kv[0]))
            if n >= max_reuse]



# --- P122: within-run CONSTRUCTION reuse (nudge + report, never a gate) ------
# Live 2026-11-26, 12 comments in one run: the verifier's B1-report named two
# constructions repeated across the batch that no existing check can see. A
# closing "Which [X] ... most / toughest / first ...?" question (4 of 12) and an
# "X made me think of Y" bridge (3 of 12, plus one "made me wonder"). P57
# fingerprints a closer's opening BIGRAM ("which item" and "which differences"
# are different stems) and P60 compares closing-sentence characters (different
# nouns pass), so the shape itself went unmeasured. These detectors name the
# shape so the prompt can tell the generator the run already used it.
# PROXY, stated as a proxy: it approximates "this run already leaned on this
# rhetorical construction". It knowingly misses a superlative question that does
# not open with "Which" ("What's been the toughest part ...?"), a superlative
# carried by a word not in the list, and any bridge phrased without these verbs;
# it also fires on a "Which ... first?" that is a plain sequencing question. It
# NEVER gates or regenerates (a false positive would cost a regen, which is how
# B4 comes back); it only adds a negative clause and a Run_Log count.
#
# [P123, 2026-11-26] With P122 live the run's sameness moved to the OPENING
# (live run 45761284752, 8 comments): 6 of 8 opened by stating what is usual
# elsewhere and setting the post against it ("Most X I hear about ..., so Y is
# rare", "X usually gets framed as ..., so ..."), and 3 of 8 closed on a
# "Once / After [condition], what ...?" question. The verifier named both in its
# notes; nothing measured them. Two more shapes, same disposition (nudge +
# report, never a gate). PROXY, stated as a proxy:
#  - norm_contrast_open approximates "the opening leans on a generalization
#    about the field to frame the post". It looks only at the first two
#    sentences. [P124, 2026-11-26] Widened: with P123 live (run 45832396281,
#    10 comments) the move reappeared in 7 of 10 WITHOUT the ", so" join P123
#    required ("X usually enters ... after", "A lot of pilots get judged ...",
#    "In many districts I've seen, ...", "The usual move when ... is ..."), so
#    the nudge never fired. It now fires on any of: a hearsay marker ("I hear
#    about / I've heard from"); a frequency word (usually / typically / often /
#    rarely / generally / tend to); "the usual / the typical"; a sentence that
#    OPENS on a quantifier over a bare plural (most / many / plenty of / a lot
#    of, optionally after "in", e.g. "Most districts", not "Most of this"); or
#    a quantifier anywhere before "I've seen" (not "the most ... I've seen").
#    A sentence ending in "?" is skipped: in a two-sentence comment sentence 2
#    is the closer, and "Which step do teams most often skip?" states no norm.
#    It knowingly misses a mid-sentence quantifier ("since most teams skip ...",
#    ambiguous with superlatives) and any generalization past sentence 2 (live
#    2731 put it in sentence 4). It fires on a first-person habit ("I usually
#    start with ...") and on "Most important, ..." that are not field norms.
#    [P153, 2026-11-30] Also fires on a sentence that OPENS on a first-person
#    credential setting up the norm: in / across / from, then the / my / our /
#    every, up to three more words, then "I" (or "I've" / "I have") and an experience
#    verb (know, knew, sat, seen, visited, worked, been, coached, led, taught,
#    supported). The P152 held run (46308502079) put it in 2 of 8 ("In the
#    rooms I know," / "In the PLCs I've sat in,"), the verifier named the
#    shared frame, and no shape counted it, so the nudge could not name it.
#    Same two-sentence window. It knowingly misses the frame past sentence 2
#    (live 2775 put it in sentence 4), behind a leading word ("And in the
#    rooms I know"), with four or more words before "I", "in my experience",
#    "where I've worked" and "at the schools I know". It misfires on a literal
#    location ("In the office I've worked in, the printer ...") and on "In the post
#    I know you mention ...". All pinned.
#  - condition_lead_close approximates "the closing question is staged behind a
#    time condition". It fires on a final question opening with once / after /
#    when whose main clause starts after a comma with a wh-word. It misses the
#    same move with the condition at the end ("What changed once ...?").
#
# [P125, 2026-11-27] Two more shapes, same disposition, plus a change to the
# WINDOW the nudge reads (generation.py, not here). Live runs now yield 1-2
# comments, so a per-run count never reached the allowance and the clause never
# fired; generation now seeds the nudge from the same newest-8 window the P117
# style memory shows. Across QIDs 2667-2739 the celebration posts shared one
# template no shape named: open on "Congrats on / Congratulations / What a X",
# then grade a detail ("is a nice touch", "is a good gift", "feels right").
# PROXY, stated as a proxy:
#  - celebration_open approximates "the comment opens with a stock
#    congratulation before naming anything specific". It tests sentence 1 only,
#    skips a question, and excludes the "What a lot of ..." pseudo-cleft. It
#    knowingly misses "So great to see ...", "Love seeing ...", and a
#    congratulation moved to sentence 2.
#  - detail_verdict approximates "a sentence grades a detail of the post
#    instead of engaging with it". It fires on a linking verb plus an
#    evaluative adjective plus a stock noun ("is a smart move", "feels like the
#    right ground", "is a real accomplishment"), on "feels / sounds / seems
#    right" (not "right now"), and on "makes sense". It knowingly misses
#    verdicts outside those lists ("says a lot about", "is no accident", "is
#    rare") and fires on a first-person "that makes sense to me" that is
#    agreement rather than grading.
#
# [P126, 2026-11-27] With P125 live (run 45908680950, 8 comments, QIDs
# 2740-2747) celebration_open and detail_verdict fell to 0 and the sameness
# moved again. The verifier named three constructions no shape measured: an
# opening sentence whose subject is an -ing phrase restating the post, then a
# verdict on it (4 of 8: "Knowing ... asks for", "Going from ... took courage",
# "Bringing ... changes", "Pairing ... got me thinking"); a sentence guessing
# what the author or their people already know (3 of 8: "I'd guess",
# "probably knew", "you probably see"); and a closing question asking what the
# author would want others to keep doing (3 of 8). Same disposition: nudge +
# report, never a gate. PROXY, stated as a proxy:
#  - gerund_subject_open approximates "sentence 1's subject is an -ing phrase".
#    It fires when sentence 1's first word ends in -ing and is not in
#    _RUN_SHAPE_NOT_GERUND (during, nothing, morning, bring, ...). A first
#    comma followed by a subject pronoun marks a participial lead-in ("Reading
#    your post, I ..."), which is a different construction and is excluded; a
#    question is skipped. It knowingly misses a gerund subject after sentence 1
#    or behind a leading word ("Simply knowing ..."), and fires on an -ing noun
#    modifier ("Reading scores rose ...", "Funding cuts ...").
#  - insider_guess approximates "a sentence presumes what the author or their
#    people already know or see". It fires on "I'd / I would guess" and on
#    "probably" before a know / see / hear / feel / notice verb, anywhere in the
#    comment. It knowingly misses "I imagine", "I suspect", "you likely see",
#    and fires on a non-human subject ("the schedule probably saw fewer ...").
#    [P130, 2026-11-27] Also fires on "my (best / own) hunch / guess is / was /
#    would be" (3 live misses in the P128 run, QIDs 2764-2766, that P126 never
#    counted). Still misses "I had a hunch", "my sense is", "I'd bet", and fires
#    on an idiom ("my guess is as good as yours").
#  - keep_wish_close approximates "the closing question asks what the author
#    wants others to keep doing or keep in mind". It fires on a final question
#    with want / hope / hoping / wish before "keep". It knowingly misses the same
#    ask without "keep" ("What should they hold onto?") and fires on a plain
#    choice question ("Which policies do you want to keep or cut?").
#
# [P127, 2026-11-27] With P126 live (7 comments, QIDs 2748-2754) the gerund
# opener fell 4 -> 1, insider_guess 3 -> 0 and keep_wish_close 3 -> 0, and the
# sameness moved again, into two constructions no shape measured: an opening
# "I like that ..." sentence praising a choice against what it replaced (2 of
# 7: "... not only teachers'", "... instead of a list of five") and a closing
# "Has someone ... yet?" question (2 of 7). Same disposition: nudge + report,
# never a gate. PROXY, stated as a proxy:
#  - like_that_open approximates "sentence 1 opens by praising something in the
#    post". It fires when sentence 1 (not a question) STARTS with I + optional
#    really / also / especially + like / liked / love / loved / appreciate /
#    appreciated + that / how. The contrast ("not only", "instead of") is NOT
#    required: the opener is the repeated part. It knowingly misses the same
#    praise behind a lead-in ("Honestly, I like that ..."), in another frame
#    ("I like the way ...", "I'm glad ...", "What I like is ..."), or after
#    sentence 1, and fires on an opener that is empathy rather than praise
#    ("I love how hard this must have been to write").
#  - has_yet_close approximates "the closing question asks whether someone has
#    done the thing yet". It fires on a final question that STARTS with has /
#    have / had (after an optional and / so) and contains the word "yet". It
#    knowingly misses the same ask in another frame ("Did anyone try it yet?",
#    "Which teams have started yet?") and fires on "yet" used as a conjunction
#    ("Has the plan changed, yet kept its core?").
#    [P152, 2026-11-30, measured] The P151 held run (QIDs 2912-2918) closed two
#    of seven on the same progress ask in its "so far" frame: 2914 "What has
#    co-planning looked like so far ...?" and 2915 "How have the supervisors ...
#    been using those ... so far?". The verifier named both as one repeated
#    closer. The shape now also fires on a final question containing "so far"
#    anywhere. It knowingly misses "to date", "until now" and "up to now", and
#    fires on "in so far as" and on degree "so far from" / "so far away".
#
# [P132, 2026-11-28] With P128/P129 live (P131 held run 45996521496, 8
# comments, QIDs 2779-2786) two constructions repeated that no shape measured:
# a first-person hedge naming what the writer is unsure of (3 of 8: 2779, 2784,
# 2786) and a "that second ..." callback to the latter of two things just
# named (3 of 8: 2781, 2784, 2786). The structural cause (uncertainty and
# qualification assigned in both P128 and P129 slots) is fixed in
# src/generation.py; these two shapes are the nudge + report half. Never a
# gate. PROXY, stated as a proxy:
#  - unsure_hedge approximates "a sentence hedges by naming what I am unsure
#    of". It fires anywhere on I'm / I am (+ still / honestly) + not sure / not
#    certain / unsure / uncertain, and on I don't / do not (+ really) know +
#    where / how / whether / what / which / when / if / why, and (P141) on I
#    can't / cannot / can not (+ quite / really) tell + the same wh-words
#    (2849: "I can't tell how much weight ..."). It knowingly misses "it's not
#    clear to me", "I wonder", "I don't have a clear picture" (2784's second
#    hedge) and a bare "I can't tell." with no wh-word, and fires on a
#    disagreement softener ("I'm not sure I agree").
#  - that_second_callback approximates "a later sentence points back to the
#    second of two things with 'that second' instead of naming it". It fires
#    on "that second" anywhere except "at that second" (time). It knowingly
#    misses "the latter", "the second one", "those teams" (2783's callback),
#    and fires on a plain ordinal ("that second visit in May").
# The "probably differs in A vs B" contrast (2781, 2783) got NO shape on
# purpose: banning a tentative word moves the sameness (the P122-P127
# lesson). Taking qualification out of the P129 middle removes the second slot
# that produced it.
RUN_SHAPE_SUPERLATIVES = frozenset({
    "most", "least", "first", "hardest", "toughest", "biggest", "best", "worst",
    "earliest", "often", "trickiest", "easiest", "fastest", "largest",
})
_RUN_SHAPE_BRIDGE_RE = re.compile(
    r"\b(?:made me (?:think|wonder|realize|remember)"
    r"|got me (?:thinking|wondering)"
    r"|reminded me (?:of|that|how))\b")
_RUN_SHAPE_HEARSAY_RE = re.compile(r"\bi(?:['\u2019]ve| have)? hear(?:d)? (?:about|from)\b")
_RUN_SHAPE_FREQ_RE = re.compile(
    r"\b(?:usually|typically|often|rarely|generally|tends? to|the usual|the typical)\b")
_RUN_SHAPE_QUANT = r"(?:most|many|plenty of|a lot of)"
_RUN_SHAPE_NOT_BARE = (r"(?:of|the|this|that|these|those|it|what|your|our|my|his|"
                       r"her|their|us|you|them|which)")
_RUN_SHAPE_QUANT_OPEN_RE = re.compile(
    r"^(?:in\s+)?" + _RUN_SHAPE_QUANT + r"\s+(?!" + _RUN_SHAPE_NOT_BARE + r"\b)[a-z]")
_RUN_SHAPE_SEEN_RE = re.compile(
    r"(?<!the )\b" + _RUN_SHAPE_QUANT + r"\b[^.?!]*\bi(?:['\u2019]ve| have) seen\b")
_RUN_SHAPE_CREDENTIAL_RE = re.compile(  # [P153] "In the rooms I know," opener
    r"^(?:in|across|from)\s+(?:the|my|our|every)\s+(?:[a-z0-9'\u2019-]+\s+){0,3}"
    r"i(?:['\u2019]ve|\s+have)?\s+"
    r"(?:know|knew|sat|seen|visited|worked|been|coached|led|taught|supported)\b")
_RUN_SHAPE_CONDITION_LEADS = ("once", "after", "when")
_RUN_SHAPE_CONDITION_MAIN_RE = re.compile(r",\s+(?:what|how|which|who|where|why)\b")
_RUN_SHAPE_CELEBRATION_RE = re.compile(
    r"^(?:(?:huge|big|many|hearty|warm)\s+)?(?:congrats|congratulations)\b"
    r"|^what an?\s+(?!lot\b)[a-z]")
_RUN_SHAPE_VERDICT_ADJ = (r"(?:nice|good|great|fine|smart|lovely|thoughtful|real|right|"
                          r"perfect|wonderful|natural|generous|kind|strong|clever|neat)")
_RUN_SHAPE_VERDICT_NOUN = (r"(?:touch|gift|place|loop|move|call|choice|way|step|fit|"
                           r"accomplishment|ground|kind of|detail|idea)")
_RUN_SHAPE_VERDICT_RE = re.compile(
    r"\b(?:is|are|was|feels?|sounds?|seems?)(?:\s+like)?\s+(?:a|an|the|such a)?\s?"
    r"(?:really\s+|very\s+)?" + _RUN_SHAPE_VERDICT_ADJ + r"\s+" + _RUN_SHAPE_VERDICT_NOUN + r"\b"
    r"|\b(?:feels?|sounds?|seems?)\s+(?:just\s+)?right\b(?!\s+now\b)"
    r"|\bmakes\s+(?:a\s+lot\s+of\s+|good\s+|real\s+)?sense\b")
_RUN_SHAPE_NOT_GERUND = frozenset({
    "during", "nothing", "something", "anything", "everything", "morning",
    "evening", "ceiling", "wedding", "pudding", "viking", "thanksgiving",
    "spring", "string", "swing", "sting", "sling", "fling", "cling", "bring",
    "thing", "king", "ring", "sing", "wing", "ping", "ding", "zing", "sterling",
    "darling", "offspring", "inkling",
})
_RUN_SHAPE_PARTICIPIAL_RE = re.compile(
    r"^[^,]*,\s+(?:i|i['’](?:d|m|ve|ll)|we|we['’](?:re|ve|d)|you|"
    r"you['’](?:re|ve|d)|they|they['’](?:re|ve|d)|it|it['’]s|she|he|"
    r"there|there['’]s)\b")
_RUN_SHAPE_INSIDER_RE = re.compile(
    r"\bi(?:['’]d| would) guess\b"
    r"|\bmy\s+(?:best\s+|own\s+)?(?:hunch|guess)\s+(?:is|was|would\s+be)\b"
    r"|\bprobably\s+(?:already\s+)?(?:see|sees|saw|seen|know|knows|knew|known|hear|hears|"
    r"heard|feel|feels|felt|notice|notices|noticed)\b")
_RUN_SHAPE_KEEP_WISH_RE = re.compile(
    r"\b(?:want|wants|wanted|hope|hopes|hoping|wish|wishes)\b[^?]*\bkeep(?:s|ing)?\b")
_RUN_SHAPE_LIKE_THAT_RE = re.compile(
    r"^i\s+(?:really\s+|also\s+|especially\s+)?"
    r"(?:like|liked|love|loved|appreciate|appreciated)\s+(?:that|how)\b")
_RUN_SHAPE_HAS_YET_RE = re.compile(r"^(?:(?:and|so),?\s+)?(?:has|have|had)\b[^?]*\byet\b")
_RUN_SHAPE_SO_FAR_RE = re.compile(r"\bso far\b")  # [P152] the same ask, "so far" frame
_RUN_SHAPE_UNSURE_RE = re.compile(
    r"\bi(?:['’]m| am)\s+(?:still\s+|honestly\s+)?"
    r"(?:not\s+sure|not\s+certain|unsure|uncertain)\b"
    r"|\bi\s+(?:don['’]t|do\s+not)\s+(?:really\s+)?know\s+"
    r"(?:where|how|whether|what|which|when|if|why)\b"
    r"|\bi\s+(?:can['’]t|cannot|can\s+not)\s+(?:quite\s+|really\s+)?tell\s+"
    r"(?:where|how|whether|what|which|when|if|why)\b")
_RUN_SHAPE_THAT_SECOND_RE = re.compile(r"(?<!\bat )\bthat\s+second\b")
# [P133, 2026-11-28] The P132 held run (QIDs 2787-2791) repeated two more
# constructions: an agreement sentence as the opener (2788, 2789: "I'd agree")
# and the persistence-after-ending point (2788, 2789, 2790: the work keeps
# going after an officer retires / a cycle ends / a convening is behind them).
# The structural causes are fixed in src/generation.py (the P128 move wording
# and the P133 after-focus axis); these two shapes are the nudge + report half.
# Never a gate. PROXY, stated as a proxy:
#  - agree_open approximates "the first sentence announces agreement". It fires
#    on sentence 1 (not a question) containing I agree / I'd agree / I would
#    agree / I couldn't agree / I'd have to agree (+ one intensifier), or
#    opening with Agree / Agreed. It knowingly misses "you're right", "spot
#    on", "absolutely", "so true", and an agreement in sentence 2 or later; it
#    fires on a conditional "I'd agree only if" and on "I'm not sure I agree".
#    The word boundary keeps "disagree" out.
#  - persistence_after_end approximates "the comment says the work lasts once
#    something ends". It fires on after / once + up to five words + an ending
#    verb (end(s), ended, is/are over, retire(s), retired, moves/moved on,
#    is/are gone, is/are behind them, wraps/wrapped up, winds/wound down), and
#    on outlast / outlive anywhere. It knowingly misses "after Orlando", "still
#    going next year", leaves / left / finished (dropped: too often a noun or
#    adjective), and an ending verb more than five words after the lead; it
#    fires on a literal schedule ("after school ends") and on the noun "ends"
#    ("once both ends meet"). generation.py exempts it from the nudge for a
#    comment assigned the durability after focus, the one slot that asks for
#    that point.
_RUN_SHAPE_AGREE_RE = re.compile(
    r"\bi(?:['’]d|\s+would|\s+could(?:n['’]t|\s+not))?"
    r"(?:\s+(?:have\s+to|definitely|completely|fully|totally|really|strongly|"
    r"mostly|largely))?\s+agree\b"
    r"|^(?:totally\s+|completely\s+|fully\s+)?agreed?\b")
_RUN_SHAPE_PERSIST_RE = re.compile(
    r"\b(?:after|once)\s+(?:[a-z'’-]+\s+){0,5}?"
    r"(?:ends|end|ended|(?:is|are)\s+over|retires|retire|retired"
    r"|moves\s+on|moved\s+on|(?:is|are)\s+gone"
    r"|(?:is|are)\s+behind\s+(?:them|us|you|her|him|it)"
    r"|wraps\s+up|wrapped\s+up|winds\s+down|wound\s+down)\b"
    r"|\boutlast(?:s|ed|ing)?\b|\boutliv(?:e|es|ed|ing)\b")
# [P134, 2026-11-28] The P133 held run (QIDs 2792-2797) repeated the former-
# belief-then-relocation frame (2792 "I used to hear ... as ...", 2795 "I'd
# mostly filed AI under ..."; 2789 in the P132 run, "I'd pictured co-planning
# mostly as ..."). The structural cause is fixed in src/generation.py (the P129
# "reconsider" wording); this shape is the nudge + report half. Never a gate.
# PROXY, stated as a proxy: belief_relocation approximates "the comment
# narrates a view the writer used to hold". It fires anywhere in the body on
# "I used to" + a belief verb (think, hear, picture, treat, file, assume, view,
# believe, imagine, frame, figure), on "I'd / I had" + one optional adverb +
# a past-perfect belief verb (filed, pictured, thought, treated, imagined,
# assumed, framed, viewed, figured), and on "I always / I once" + thought,
# assumed, pictured, figured, imagined, treated. It knowingly misses "I used to
# see" and "I'd seen / heard / read" (dropped: usually a plain observation or
# conditional), "my old view was", "before this post I ...", and the
# relocation half on its own; it does NOT fire on "I've always thought" (a
# view still held). It fires on a literal "I used to treat patients" and on a
# plan "I'd thought about applying" (misfires, pinned).
_RUN_SHAPE_BELIEF_RE = re.compile(
    r"\bi\s+used\s+to\s+(?:think|hear|picture|treat|file|assume|view|believe|"
    r"imagine|frame|figure)\b"
    r"|\bi(?:['’]d|\s+had)\s+(?:(?:mostly|always|largely|usually|long|once|"
    r"just)\s+)?(?:filed|pictured|thought|treated|imagined|assumed|framed|"
    r"viewed|figured)\b"
    r"|\bi\s+(?:always|once)\s+(?:thought|assumed|pictured|figured|imagined|"
    r"treated)\b")
# [P135, 2026-11-28] The P134 held run (QIDs 2798-2804) named the audience by
# its absence three times (2798 "people who weren't there", 2801 "teachers who
# weren't part of it", 2803 "who never got on a call with you"), close to the
# old spread after-focus description. The structural cause is fixed in
# src/generation.py (the spread wording + steer); this shape is the nudge +
# report half. Never a gate.
# PROXY, stated as a proxy: absent_audience approximates "the comment names
# people by the fact that they were absent". It fires anywhere in the body on
# "who" + a negated be (weren't / wasn't / aren't / isn't / were not / was not
# / are not / is not) or "never" + an absence word (there, part of, in the
# room, on the / that / a call, got on, joined, attended, sat in, made it). It
# knowingly misses "people who missed it", "anyone outside that room", "those
# absent" and an absence with no "who"; it fires on "a student who isn't there
# yet" (not ready, not absent) and "who never went" is not covered (dropped:
# too often a life fact). Both pinned.
_RUN_SHAPE_ABSENT_RE = re.compile(
    r"\bwho\s+(?:(?:weren|wasn|aren|isn)['’]t|(?:were|was|are|is)\s+not|never)"
    r"\s+(?:there|part\s+of|in\s+the\s+room|on\s+(?:the|that|a)\s+call|got\s+on"
    r"|joined|attended|sat\s+in|made\s+it)\b")
# [P137, 2026-11-29] The P136 held run (QIDs 2812-2819) built the point on one
# imagined member of a group in a made-up moment in 4 of 8 comments (2812, 2813,
# 2814, 2819): the declarative successor of the banned "Picture / Imagine / Walk
# into" opener (IMAGINED_SCENE_CLOSER_RE). Steered in src/generation.py
# (AFTER_FOCUS_SCENE_STEER); this shape is the nudge + report half. Never a gate.
# PROXY, stated as a proxy: role_vignette approximates "a sentence that invents
# one person of a kind and guesses what they might do". It fires on a
# non-question sentence that STARTS with "A"/"An", then 1-12 plain words (no
# punctuation), then a hedge (might / could / may / would / can often|usually /
# will often|usually / is|are often / a bare probably or likely, which also
# covers "will probably" and "is likely"). Quantifier starts (a lot / few /
# bit / little / couple / number / handful) are excluded. It knowingly misses a vignette with no hedge ("A
# committee spends ...", "A supervisor who builds one carries it"), a bare
# "will", a bare "can", and one that starts with "The" or "And a"; it fires on a
# non-person subject ("A shared calendar could help"). All pinned.
_RUN_SHAPE_VIGNETTE_RE = re.compile(
    r"^an?\s+(?!(?:lot|few|bit|little|couple|number|handful)\b)"
    r"(?:[a-z'’-]+\s+){1,12}?"
    r"(?:might|could|may|would|can\s+(?:often|usually)"
    r"|will\s+(?:often|usually)"
    r"|(?:is|are)\s+often|probably|likely)\b")
# [P138, 2026-11-29, measured] The P137 held run (QIDs 2820-2827): all three
# comments assigned the "reconsider" contribution (2822, 2825, 2827) announced a
# stance change instead of making the point ("I weigh that trade differently
# now", "I put more weight on X now"), echoing the P134 reconsider wording; and
# 4 of 4 question endings (2821, 2823, 2825, 2827) asked what the author hopes
# or wants. Steered in src/generation.py (CONTRIBUTION_MOVES reconsider,
# MIDDLE_MOVE_CLAUSE no-reuse sentence); these two shapes are the nudge + report
# half. Never a gate.
# PROXY, stated as a proxy: stance_pivot approximates "announcing that you now
# weigh a point differently". It fires on "I weigh" / "I'd weigh" / "I now weigh"
# followed in the same sentence by differently / more / heavily / now, or on
# put / give / place + "more weight" (any subject). It knowingly misses "I'm
# weighing", "counts for more" and "the post changed X for me"; it fires on a
# third-person "puts more weight on" and on "That puts more weight for me on"
# (P136 run 2813). It does not fire on "I'd weigh X by whether ..." (P135 run
# 2806, no comparison). All pinned.
_RUN_SHAPE_STANCE_RE = re.compile(
    r"\bi(?:['’]d)?\s+(?:now\s+|also\s+)?weigh\b[^.?!]*?\b(?:differently|more|heavily|now)\b"
    r"|\b(?:put|puts|putting|give|gives|giving|place|places|placing)\s+"
    r"(?:a\s+lot\s+|much\s+|far\s+)?more\s+weight\b")
# PROXY, stated as a proxy: hope_close approximates "a closing question about
# what the author hopes or wants". It fires when the model's own last sentence
# (P120 tail stripped) is a question containing "you hope / hoping / want /
# wanting / wish / wishing" (also "you'd", "you're", and most / really / still
# between). It overlaps keep_wish_close (a want/hope + keep closer fires both);
# it fires on a genuine "Do you want teams to ...?"; it misses "What's your hope
# for ...?" and "What are you after ...?". All pinned.
_RUN_SHAPE_HOPE_RE = re.compile(
    r"\byou(?:['’](?:d|re))?\s+(?:most\s+|really\s+|still\s+)?"
    r"(?:hope|hoping|want|wanting|wish|wishing)\b")
# [P139, 2026-11-29, measured] The P138 held run (QIDs 2828-2835) moved the
# repetition onto three phrasings that P138 did not name: effort put into
# hours ("That asks for real hours from principals", 2830; "Those are real
# hours from teachers", 2835; already "costs in hours" / "costs hours" in the
# P137 run, 2820, 2825), something reaching people "as" a reduced form (2828
# "it tends to reach people outside the room as ...", 2833 "tends to arrive as
# a few slides", P137 run 2823), and a "tends to" hedge (2828, 2829, 2833).
# Stage 4 flagged 2828/2833 as sharing a reach-and-degrade frame. Nudge +
# report only, never a gate.
# PROXY, stated as a proxy: cost_hours approximates "pricing the work in
# hours". It fires on "real hours" anywhere, or on cost / costs / costing
# followed within 20 characters (same sentence) by "hours". It knowingly
# misses "time and effort on top of the lesson plan" (P133 run 2771) and a
# cost with no hours ("what building that vision costs"); it does not fire on
# "spend specialist hours" or "saved a few PLC hours" (2822, 2824); it
# misfires on a price comparison ("The license costs less than the hours it
# saves"). Whole words only: "accost ... hours" and a compound like "costs
# extra manhours" do not fire (a knowing miss). All pinned.
_RUN_SHAPE_COST_HOURS_RE = re.compile(
    r"\breal\s+hours\b|\bcost(?:s|ing)?\b[^.?!]{0,20}?\bhours\b")
# PROXY, stated as a proxy: reach_as approximates "saying something reaches
# people as a reduced version of itself". It fires on reach / reaches /
# reached / reaching or arrive / arrives / arrived / arriving followed within
# 40 characters (same sentence) by "as". It knowingly misses an "as" before
# the verb ("surfaces as a workaround before it reaches a report", 2795),
# other verbs ("the team meets it as", "what shape it's in when it gets
# there") and an "as" further than 40 characters on; it does not fire on a
# bare "reaches a report." or "older kids arrive carrying"; it misfires on
# "arrive as early as 7", "reaches teachers as well as principals" and "as
# soon as". Whole words only: "reachable as long as", "reaches new ideas"
# and "reaches principals, who ask" do not fire. All pinned.
_RUN_SHAPE_REACH_AS_RE = re.compile(
    r"\b(?:reach(?:es|ed|ing)?|arriv(?:e|es|ed|ing))\b[^.?!]{0,40}?\bas\b")
# PROXY, stated as a proxy: tends_to approximates "a generalization about how
# things usually go". It fires on tend / tends / tended + "to" anywhere. It
# knowingly misses "usually", "often" and "is likely to"; it misfires on the
# caring sense ("tend to a kid who is upset"); it does not fire on "attends
# to" or "pretends to", and it knowingly misses "tends toward" (whole word
# "to" only). It overlaps norm_contrast_open when the hedge sits in
# a non-question first or second sentence (both fire). All pinned.
_RUN_SHAPE_TENDS_RE = re.compile(r"\b(?:tends?|tended)\s+to\b")
# [P140, 2026-11-29, measured] The P139 held run (QIDs 2836-2841) moved the
# repetition onto a consequence pivot: a later sentence that opens with "That"
# plus a verb and points back at the sentence before ("That puts readiness
# inside checks people already run", 2837; "That makes the unit plan a team
# walks out with a big part of how the lens spreads", 2838; "That could move
# the time a PLC spends sorting numbers over to the students", 2839), already
# seen earlier ("That asks for real hours", 2830; "That puts more weight",
# 2813; "That makes your whose-job question harder", 2797). Nudge + report
# only, never a gate.
# PROXY, stated as a proxy: that_pivot approximates "a sentence whose subject
# is the previous sentence, pointed at with 'That'". It fires when a sentence
# after the first opens with "That" (optionally after "And" / "So") followed
# by one listed verb or modal. It knowingly misses other pointers ("This puts",
# "Which means", "It makes"), copulas ("That is", "That was", "That's"), verbs
# not in the list ("That matters", "That sounds"), and a pivot in the first
# sentence; it does not fire on a determiner before a noun ("That plan works");
# it misfires on a determiner before a listed word used as a noun ("That can
# of worms stays shut"). Whole words only: "That makeshift plan" and "That
# cannot" do not fire. All pinned.
_RUN_SHAPE_THAT_PIVOT_RE = re.compile(
    r"^(?:(?:and|so)\s+)?that\s+(?:puts|makes|asks|could|would|can|might|may|"
    r"means|gives|turns|moves|leaves|lets|shifts|changes|keeps|opens|takes|"
    r"will|should)\b")
# [P141, 2026-11-29, measured] The P140 held run (QIDs 2842-2849) and the
# census back to 2740 repeat a successor frame: the work is handed, passed or
# inherited forward to a next person, team or cycle ("every cycle hands the
# next one its material", 2846; "hands the next district's innovation team",
# 2848; "each cycle hands its results to the next one", 2796; "inherits that
# map", 2806; "inherit whatever kindergarten built", 2748; "the spring
# handoff", 2771 and 2836; "pass along first to colleagues who come after
# them", 2831). It is the cousin of persistence_after_end (the work outlives
# its origin) and is not exempted for the durability slot: that slot asks
# whether the work holds, not for a relay to a successor. Nudge + report only,
# never a gate.
# PROXY, stated as a proxy: successor_handoff approximates "the work is passed
# forward to whoever comes next". It fires on (a) hands / handed / handing, a
# bare "hand" directly before it / them / that / this / those / these / over /
# on / down / forward / the next, or pass / passes / passed / passing (+ it /
# them / that / this) + on / along / down / forward, followed within 40
# characters (same sentence) by "the next" + a successor noun (one, person,
# people, group, cohort, team, teacher(s), principal(s), leader(s), provost,
# director, cycle, class, year, school, district, generation, grade; 's
# allowed), "next year's", "who come(s) after" or "whoever comes next"; (b)
# inherit / inherits / inherited / inheriting anywhere; (c) handoff / hand-off
# / hand off(s) / handed off / handing off; (d) "next year's" + one word +
# starts / begins / picks up / inherits. It knowingly misses a successor named
# before the verb ("the next teacher gets handed the notes"), "gives the next
# meeting", "what the next group of teachers will want" (2801), "she hands off
# the binder" (dropped: "hands off" is usually the adjective), a lateral
# pickup ("a grade team across town picks up the thinking", 2838), the P120
# connection sentence (stripped before this runs) and "the next" + a noun
# outside the list ("pass on the next lesson" does not fire), a successor
# more than 40 characters after the verb or in the next sentence, and a bare
# "hand" before an unlisted word ("a hand to the next group"); it misfires on
# an inheritance that is not a relay ("she inherited a budget deficit") and a
# service handoff ("a warm handoff to the counselor"). Whole words only:
# "hands-off approach", "inheritance" and "hand-me-down" do not fire. All
# pinned.
_RUN_SHAPE_SUCCESSOR_TARGET = (
    r"(?:the\s+next\s+(?:one|ones|person|people|group|cohort|team|teachers?|"
    r"principals?|leaders?|provost|director|cycle|class|year|school|district|"
    r"generation|grade)(?:['’]s)?|next\s+year['’]s|who\s+comes?\s+after"
    r"|whoever\s+comes\s+next)\b")
_RUN_SHAPE_SUCCESSOR_RE = re.compile(
    r"\b(?:hands|handed|handing|hand(?=\s+(?:it|them|that|this|those|these|over|"
    r"on|down|forward|the\s+next)\b)|pass(?:es|ed|ing)?\s+(?:(?:it|them|that|"
    r"this)\s+)?(?:on|along|down|forward))\b[^.?!]{0,40}?\b"
    + _RUN_SHAPE_SUCCESSOR_TARGET
    + r"|\binherit(?:s|ed|ing)?\b"
    r"|\b(?:hand[-\s]?offs?|handed\s+off|handing\s+off)\b"
    r"|\bnext\s+year['’]s\s+[a-z'’-]+\s+(?:starts?|begins?|picks?\s+up|"
    r"inherits?)\b")
# [P143, 2026-11-29, measured] The P142 held run (QIDs 2857-2864) closed two
# comments on the same frame: a problem stays hidden from, or unnoticed by,
# the people who should catch it ("keeps the weak spot hidden from the people
# writing the self-study", 2858; "wait longest for someone to notice them",
# 2864). The census back to 2700 has it mid-comment on 2708 ("harder to
# notice"), 2717 ("get good at hiding it"), 2741 ("can still hide the program
# review") and 2841 ("can go unnoticed by the adults"): 6 of 165, 3 of the
# last 24. It was a synonym route around the P74 thesis budget; P146 widened
# THESIS_VOCAB_RE to the hide and notice families, so most forms below are now
# ALSO in the hard P74 window. This run shape stays as the per-batch nudge and
# report (P74 only blocks a third in a row). Nudge + report only, never a gate.
# [P146] The label no longer quotes the hide / notice forms: they are thesis
# words now, and labels carry none.
# PROXY, stated as a proxy: unnoticed_problem approximates "the problem goes
# unnoticed by the people responsible". It fires on a STATEMENT sentence (a
# sentence ending in "?" is skipped) that has (a) go / goes / went / gone /
# going / stay(s/ed/ing) / remain(s/ed) / sit(s) / sat + up to two words +
# unnoticed / unseen / overlooked / unremarked / hidden; (b) keep(s) / kept /
# keeping followed within 40 characters (same sentence) by hidden / unseen /
# "out of sight"; (c) hide / hides / hiding; (d) "hidden from"; (e) "hard(er)
# to notice"; (f) "for someone / anyone / somebody to notice"; (g) "before
# anyone / someone / anybody notices"; (h) "nobody / no one notices"; (i)
# unnoticed anywhere. It keys on the problem going unnoticed, NOT on someone
# noticing: "the teacher who notices" (2707), "the adjunct who notices"
# (2723), "the people who notice a weak spot" (2772) and "get noticed first by
# people" (2788) do not fire. It knowingly misses "slips through", "under the
# radar", "nobody hears about it", "out of view", "stays quiet", "no one
# catches it", a bare "hidden" ("the hidden cost"), a keep whose window holds a
# period ("keeps the 2.5 GPA students hidden") and the same frame asked as a
# question; it misfires on a literal hiding ("kids hide their phones") and a
# kept secret ("keeps the surprise hidden"). Whole words only: "hideous",
# "hideout" and "noticeable" do not fire. All pinned.
_RUN_SHAPE_UNNOTICED_RE = re.compile(
    r"\b(?:go|goes|went|gone|going|stay|stays|stayed|staying|remain|remains|"
    r"remained|sit|sits|sat)\s+(?:[a-z'’]+\s+){0,2}?(?:unnoticed|unseen|"
    r"overlooked|unremarked|hidden)\b"
    r"|\b(?:keeps?|kept|keeping)\b[^.?!]{0,40}?\b(?:hidden|unseen|out\s+of\s+"
    r"sight)\b"
    r"|\bhid(?:e|es|ing)\b"
    r"|\bhidden\s+from\b"
    r"|\b(?:harder|hard)\s+to\s+notice\b"
    r"|\bfor\s+(?:someone|anyone|somebody)\s+to\s+notice\b"
    r"|\bbefore\s+(?:anyone|someone|anybody)\s+notices\b"
    r"|\b(?:nobody|no\s+one)\s+notices\b"
    r"|\bunnoticed\b")
# [P144, 2026-11-29, measured] The P143 held run closed 2865 and 2870 on the
# same frame as 2800, 2805, 2820, 2835, 2850 and 2860: the work lands on
# someone's own or already-full time (8 of 171 since 2700, 5 of the last 21).
# cost_hours caught only 2835 ("real hours").
# PROXY, stated as a proxy: own_time_burden approximates "the cost is put on
# someone's own or already-full time". It fires on a STATEMENT sentence (a
# sentence ending in "?" is skipped) that has (a) "on" + one or two words +
# "own" + an optional word + "time" ("on the teacher's own time", "on her own
# planning time"); (b) time / effort / hours / work followed within 40
# characters (same sentence) by "on top of"; (c) "already" + spoken for / full
# / stretched / packed / stacked / booked; (d) come(s) / coming "out of" + one
# or two words + week / day / time / evening(s) / weekend(s) / prep /
# planning; (e) "without giving" + up to three words + time / hours / minutes;
# (f) unpaid; (g) "off the clock". It knowingly misses "people with full
# plates" (2720), "stretched thin" without "already", "their own time" without
# "on", "carved out of the week", a time word more than 40 characters or a
# period (a decimal) before "on top of", and the frame asked as a question;
# it misfires on a literal
# full room ("the room was already full"), a stacked schedule that is not a
# cost, and "on top of" after "work" in an unrelated sense ("the work on top
# of the shelf"). "without adding another meeting" (P120) does not fire, by
# design. All pinned.
_RUN_SHAPE_OWN_TIME_RE = re.compile(
    r"\bon\s+(?:[a-z'’]+\s+){1,2}?own\s+(?:[a-z]+\s+)?time\b"
    r"|\b(?:time|effort|hours|work)\b[^.?!]{0,40}?\bon\s+top\s+of\b"
    r"|\balready\s+(?:spoken\s+for|full|stretched|packed|stacked|booked)\b"
    r"|\bcom(?:e|es|ing)\s+out\s+of\s+(?:[a-z'’]+\s+){1,2}?(?:week|day|time|"
    r"evenings?|weekends?|prep|planning)\b"
    r"|\bwithout\s+giving\s+(?:[a-z'’]+\s+){0,3}?(?:time|hours|minutes)\b"
    r"|\bunpaid\b"
    r"|\boff\s+the\s+clock\b")
# [P145, 2026-11-29, measured] The P144 held run (2871-2875) restated the
# author's question as the comment's subject again in 2875 ("your question
# about ..."), the frame 2714, 2770, 2797, 2819, 2835, 2840, 2841, 2849, 2854,
# 2856 and 2870 already used (12 of 176 since 2700, 7 of the last 36). No
# earlier run shape caught it.
# PROXY, stated as a proxy: question_callback approximates "the sentence
# hinges on pointing back at the author's question instead of making its own
# point". It fires on a STATEMENT sentence (a sentence ending in "?" is
# skipped) that has "your" + up to three words + "question" or "questions"
# ("your question about ...", "your whose-job question", "your opening
# question"). It knowingly misses "You asked whether ..." (2719), "the
# question you asked", "that question" with no "your", four or more words
# between "your" and "question", and the frame asked as a question; it
# misfires on questions that are not the author's own ("your students'
# questions"). Whole words only: "your questioning" and "your questionnaire"
# do not fire. "your point about" does not fire, by design. All pinned.
_RUN_SHAPE_QUESTION_CALLBACK_RE = re.compile(
    r"\byour\s+(?:[a-z'’-]+\s+){0,3}?questions?\b")
# [P149, 2026-11-29, measured] The P148 held run (2897-2903) set an example or
# aside inside parentheses mid-sentence in 4 of 7 comments (2897 "(swapping a
# book or ...)", 2898, 2900, 2903), up from 1 of 213 approved production
# comments and 3% of earlier held runs. The dash rule and the dash-repair fix
# text both offered parentheses as the dash replacement. Steer half:
# AFTER_FOCUS_PAREN_STEER (generation.py) and a dash-repair fix text that no
# longer offers parentheses. A run-shape nudge only, never a gate.
# PROXY, stated as a proxy: paren_aside approximates "an example or aside
# tucked inside parentheses instead of given its own sentence". It fires on a
# parenthesis pair holding three or more whitespace-separated words, anywhere
# in the comment (sentence position is not tested, so an aside at a sentence
# end fires too). It knowingly misses one- and two-word parentheticals ("(K-3)",
# "(grades 3-5)"), nested parentheses and an unclosed "(", and it misfires on
# a three-word date or title in parentheses ("(Dec 12, 2026)"). All pinned.
_RUN_SHAPE_PAREN_RE = re.compile(r"\((?:[^()\s]+\s+){2,}[^()\s]+\s*\)")
# [P154, 2026-11-30, measured] The P153 held run (46310740420, QIDs 2927-2934)
# named a moment or step as the place the real thing happens in 3 of 8
# comments (2927 "it's where a lot of a kindergarten day gets spent", 2931
# "That return trip seems like where Pivot pays off", 2932 "That moment is
# where every student being known turns into ..."), up from 3 of 176 (2%) in
# the earlier held-run corpus (2713, 2759, 2846). No shape counted it, so the
# nudge could not name it. A run-shape nudge only, never a gate.
# PROXY, stated as a proxy: where_payoff approximates "the sentence locates the
# payoff instead of stating it". It fires on a non-question sentence holding
# is / was / 's / seem(s|ed) like / feel(s) like / look(s) like / become(s) /
# became, at most one adverb (exactly, usually, often, probably, really, also,
# likely, just, still), then the whole word "where", not followed by "to". It
# knowingly misses "where" behind two or more words ("is the place where",
# "is right where"), "is when", and the frame inside a question. It misfires
# on a literal location ("The library is where kids go after lunch"). All
# pinned.
# [P155, 2026-11-30, measured] The P154 held run (46372410208, QIDs 2935-2942)
# still opened 2935 with "Kindergarten might be where a tidy story about what
# works fits worst": a modal + "be where" the P154 verbs did not list. The same
# post's earlier regenerations opened the same way (2722, 2755), and the P151
# run's 2914 had "Those rooms could be where your point ... matters most", so
# the frame is not one post's quirk. where_payoff now also fires on might / could / may /
# would / will / must / can + "be", then the same optional adverb and "where".
# It knowingly misses an adverb between the modal and "be" ("might also be
# where") and "won't be where". All pinned.
_RUN_SHAPE_WHERE_PAYOFF_RE = re.compile(
    r"\b(?:is|was|['\u2019]s|seems?\s+like|seemed\s+like|feels?\s+like|looks?\s+like"
    r"|becomes?|became|(?:might|could|may|would|will|must|can)\s+be)\s+"
    r"(?:(?:exactly|usually|often|probably|really|also|likely|just|still)\s+)?"
    r"where\b(?!\s+to\b)")
# [P155, 2026-11-30, measured] The same run opened 3 of 8 comments with a
# hedged claim propped up by ", since" (2935 "Kindergarten might be where ...,
# since ...", 2939 "Middle school departments ... could get a lot from your
# opening question, since ...", 2942 "A student with an IEP might get less ...,
# since ..."), against 2 of 206 earlier held-run comments (2755, and the P151
# run's 2914 "A high school algebra or chemistry team might take to this lens
# differently, since ..."). The verifier flagged the repeat. No shape counted
# the opener, so the nudge could not name it. A run-shape nudge only, never a
# gate.
# PROXY, stated as a proxy: hedged_since_open approximates "the opening hedges
# a claim and then justifies it with since". It fires when the first sentence
# is not a question and holds might / could / may / would, then no comma, then
# ", since". The span does not exclude "." because _sentences already cut at
# every sentence end, so a "." left inside the first sentence is a decimal or
# an abbreviation ("2.5", "U.S."), not a boundary. It knowingly misses an
# unhedged ", since" opener (the corpus has 11 of 176, a plain construction
# left alone), the contraction "I'd", "can", a comma between the modal and
# ", since", and the same frame in a later sentence. It misfires on a temporal "since" after a
# modal ("could stay put, since 2019"). All pinned.
_RUN_SHAPE_HEDGED_SINCE_RE = re.compile(
    r"\b(?:might|could|may|would)\b[^,]*,\s+since\b")
# [P156, 2026-11-30, measured] The P155 held run (46376911616) made one move in
# 5 of 8 comments: what one group learns or builds gets carried into the next
# setting (2943 "pass along what they've learned ... to the first-grade team",
# 2945 "what one building learns reaches the next", 2946 "carry your
# committee's work into the weekly meetings", 2947 "carried their sorted
# responses into the lesson itself", 2948 "bring that knowledge into the data
# meetings"). The verifier flagged the repeat. No shape counted it, so the nudge
# could not name it. A run-shape nudge only, never a gate.
# PROXY, stated as a proxy: carry_into approximates "the comment makes the point
# that the work or learning is handed on to another group or setting". It fires,
# anywhere in the text and questions included (two of the five live cases are
# closing questions), on: carry + up to 60 characters + "into"; bring / brought
# + up to 60 characters + "into", unless a people noun follows the verb (that is
# inclusion, "bringing principals into co-planning", not transfer); pass
# (optionally it / that / them / this) along; reach + "the next". "into account /
# consideration / focus / question / play / being / view" never count. It
# knowingly misses take / took ("take your session home" counts only through
# its later "bring"), "hand off" / "hands it to" (successor_handoff covers the
# successor case), "spread to", "make its way into", and a span over 60
# characters. It misfires on a carry/bring + "into" that is not a transfer of
# work ("carry the conversation into overtime") and on a people noun the list
# does not hold. All pinned.
_RUN_SHAPE_CARRY_INTO_RE = re.compile(
    r"(?:\bcarr(?:y|ies|ied|ying)\b"
    r"|\b(?:bring(?:s|ing)?|brought)\b(?!\s+(?:(?:the|those|these|more|other|our|your|their)\s+)?"
    r"(?:people|principals|teachers|leaders|staff|students|families|parents|kids"
    r"|colleagues|everyone|someone|others|him|her|us)\b))"
    r"[^.?!]{0,60}?\binto\b"
    r"(?!\s+(?:account|consideration|focus|question|play|being|view)\b)"
    r"|\bpass(?:es|ed|ing)?\s+(?:(?:it|that|them|this)\s+)?along\b"
    r"|\breach(?:es|ed|ing)?\s+the\s+next\b")
# [P157, 2026-11-30, measured] The P156 held run (46382356668) set the people
# doing the work against a record of it in 4 of 6 comments: 2951 "no program
# can hand her that judgment", 2952 "well before any document reflects it",
# 2953 "long before it shows up in a strategic plan", 2956 "A national survey
# shows ... The homework on a teacher's desk shows ...". The verifier flagged
# the repeat. Earlier held runs made it 9 times in 222 (2723, 2741, 2756, 2793,
# 2813, 2829, 2923, 2944, 2948). No shape counted it, so the nudge could not
# name it. A run-shape nudge only, never a gate.
# PROXY, stated as a proxy: before_the_record approximates "the comment makes
# the point that the people doing the work know something before, or better
# than, a written record or measure of it". Record nouns: document(ation),
# report, plan, self-study, survey, data, dashboard, score, numbers,
# accreditor, spreadsheet, program, policy, audit, curriculum, script. It
# fires, case-insensitive and questions included, on: (A) long / well / years /
# months / weeks + "before" + up to 40 characters with no sentence end + a
# record noun; (B) "before" + the / any / a / an + up to two words + a record
# noun + does / do / did / shows / showed / reflects / catches / picks / flags
# / reads / says / knows / finds / notices / sees; (C) "no" + up to one word +
# a record noun + can / could / will; (D) a record noun + "shows" and, in the
# next sentence within 100 characters, another "shows"; (E) "before" + it /
# anything / they / that + reaches / shows up in / appears in / lands in /
# makes it into + the / any / a / an + up to two words + a record noun. It
# knowingly misses a record word outside the list ("binder", "rubric", "the
# official system"), "ahead of", "first, then the report", and an A span over
# 40 characters. It misfires on a plain time order with a lead word ("weeks
# before the report was due"), on "no plan can" that is not about the people
# doing the work, and on a two-"shows" contrast that is not a record versus
# practice. All pinned.
_P157_REC = (r"(?:documents?|documentation|reports?|plans?|self-stud(?:y|ies)|surveys?"
             r"|data|dashboards?|scores?|numbers|accreditors?|spreadsheets?|programs?"
             r"|polic(?:y|ies)|audits?|curriculum|scripts?)")
_RUN_SHAPE_BEFORE_RECORD_RE = re.compile(
    r"\b(?:long|well|years|months|weeks)\s+before\b[^.?!]{0,40}?\b" + _P157_REC + r"\b"
    r"|\bbefore\s+(?:the|any|a|an)\s+(?:[\w-]+\s+){0,2}?" + _P157_REC
    + r"\s+(?:does|do|did|shows?|showed|reflects?|catch(?:es)?|picks?|flags?|reads?"
    r"|says?|knows?|finds?|notices?|sees?)\b"
    r"|\bno\s+(?:[\w-]+\s+)?" + _P157_REC + r"\s+(?:can|could|will)\b"
    r"|\b" + _P157_REC + r"\s+shows?\b[^.?!]{0,100}[.?!]\s+[^.?!]{0,100}\bshows?\b"
    r"|\bbefore\s+(?:it|anything|they|that)\s+(?:reach(?:es)?|shows?\s+up\s+in"
    r"|appears?\s+in|lands?\s+in|makes?\s+it\s+into)\s+(?:the|any|a|an)\s+"
    r"(?:[\w-]+\s+){0,2}?" + _P157_REC + r"\b", re.I)
# Allowance per run: the first use is free, every later comment is nudged.
RUN_SHAPE_ALLOWANCE = 1
# Ordered: the order the clause and the Run_Log segment list them in. The text is
# a NEGATIVE description of the construction (P61: a banned shape cannot become
# a template), never a sentence to reuse.
RUN_SHAPE_LABELS = {
    "which_superlative_close": ('a closing question that opens with "Which" and asks '
                                'for a ranking or superlative (most, toughest, first, '
                                'and the like)'),
    "made_me_bridge": ('a "made me think / made me wonder / reminded me of" bridge '
                       'from the post to your point'),
    "norm_contrast_open": ('an opening that states what is usual elsewhere ("most X '
                           'I hear about", "X usually ...", "in many X I\'ve seen", '
                           '"the usual move ...", "in the X I know", "in the X I\'ve '
                           'sat in") before turning to the post'),
    "condition_lead_close": ('a closing question staged behind a time condition '
                             '("Once ..., what ...?", "After ..., how ...?")'),
    "celebration_open": ('an opening that leads with "Congrats on", "Congratulations" '
                         'or "What a ..." before naming anything specific'),
    "detail_verdict": ('a sentence that grades a detail of the post ("is a nice '
                       'touch", "is a good gift", "feels right", "makes sense") '
                       'instead of engaging with it'),
    "gerund_subject_open": ('an opening sentence whose subject is an -ing phrase '
                            'restating the post ("Knowing ... asks for", "Bringing '
                            '... changes", "Pairing ... got me") before a verdict on it'),
    "insider_guess": ('a sentence guessing what the author or their people already '
                      'know or see ("I\'d guess ...", "my hunch is ...", "you probably '
                      'see ...", "they probably knew ...")'),
    "keep_wish_close": ('a closing question asking what the author would want or '
                        'hope others to keep doing or keep in mind'),
    "like_that_open": ('an opening "I like that ..." / "I love how ..." sentence '
                       'praising a choice in the post, often against what it replaced '
                       '("not only ...", "instead of ...")'),
    "has_yet_close": ('a closing question asking whether someone "has ... yet" '
                      'done the thing the post describes, or how it has gone '
                      '"so far"'),
    "unsure_hedge": ('a first-person hedge naming what you are unsure of ("I\'m '
                     'unsure where ...", "I don\'t know how ...", "Where I\'m unsure '
                     'is ...")'),
    "that_second_callback": ('a "that second ..." callback pointing back to the latter '
                             'of two things named earlier instead of naming it again'),
    "agree_open": ('an opening sentence that announces agreement ("I agree", "I\'d '
                   'agree", "Agreed") before saying anything of your own'),
    "persistence_after_end": ('the point that the work lasts or keeps going once '
                              'something ends ("after ... retires", "after ... '
                              'ends", "once ... is behind them", "outlasts")'),
    "belief_relocation": ('narrating a view you used to hold ("I used to think ...", '
                          '"I\'d pictured ...", "I\'d filed X under ...") and then '
                          'saying the post moves or relocates it'),
    "absent_audience": ('naming people by their absence ("people who weren\'t '
                        'there", "who weren\'t part of it", "who never got on a '
                        'call") instead of by who they are'),
    "role_vignette": ('a sentence that invents one member of a group in a made-up '
                      'moment and guesses what that person might or could do ("A '
                      '[role] in [setting] might ...") instead of staying with the '
                      'people the post names'),
    "stance_pivot": ('announcing that you now weigh a point differently ("I weigh '
                     'X differently now", "I put more weight on X now") instead of '
                     'just making the point'),
    "hope_close": ('a closing question asking what the author hopes or wants '
                   '("What do you hope ...?", "What would you want ...?", "Who do '
                   'you hope ...?")'),
    "cost_hours": ('putting the effort into hours ("real hours from ...", "costs '
                   '... in hours") instead of saying what the work is'),
    "reach_as": ('saying something reaches or arrives somewhere "as" a reduced '
                 'version of itself ("reaches X as ...", "tends to arrive as '
                 '...")'),
    "tends_to": ('a "tends to" / "tend to" hedge about how things usually go'),
    "that_pivot": ('a later sentence that opens with "That" plus a verb ("That '
                   'puts ...", "That makes ...", "That could ...") and uses the '
                   'sentence before as its subject instead of naming the thing'),
    "successor_handoff": ('framing the work as handed, passed or inherited forward to '
                          'whoever comes next ("hands the next ... its ...", "inherits '
                          '...", "the spring handoff", "who come after them") instead '
                          'of saying what it does for the people the post names'),
    "unnoticed_problem": ('saying a problem slips past the people responsible, stays '
                          'out of their sight, or sits waiting for someone to catch '
                          'it, instead of saying who would act on it'),
    "own_time_burden": ('saying the work lands on someone\'s own or already-full time '
                        '("on the teacher\'s own time", "on top of the ...", "already '
                        'spoken for", "comes out of a week", "without giving ... any '
                        'hours") instead of saying what the work does'),
    "question_callback": ('pointing back at the author\'s question ("your question '
                          'about ...", "your ... question", "on your question of '
                          '...") and hanging the sentence on it instead of making '
                          'your point directly'),
    "paren_aside": ('setting an example or aside inside parentheses in the middle '
                    'of a sentence instead of giving that detail a sentence of its '
                    'own'),
    "where_payoff": ('naming a moment or step as the place the real thing happens '
                     '("that X is where ...", "it\'s where ...", "seems like where '
                     '...") instead of saying what actually happens there'),
    "hedged_since_open": ('an opening sentence that hedges a claim with might, could, '
                          'may or would and then props it up with ", since ..." '
                          'instead of opening on something the post says'),
    "carry_into": ('making the point that what one group learns or builds gets '
                   'carried, passed along or brought into another group or '
                   'setting, instead of staying with what the post itself says'),
    "before_the_record": ('making the point that the people doing the work know '
                          'something before, or better than, a written record or '
                          'measure of it, instead of staying with what the post '
                          'itself says'),
}


def run_shapes(text: str) -> tuple[str, ...]:
    """PURE [P122]: the named constructions this comment uses, in
    RUN_SHAPE_LABELS order. A trailing approved P120 phrase is skipped first
    (code-supplied text, see _strip_p120_tail), so the closer tested is the
    model's own."""
    sents = _strip_p120_tail(_sentences(text))
    out: list[str] = []
    if sents:
        last = sents[-1].strip()
        words = re.findall(r"[a-z']+", last.lower())
        if words[:1] in (["and"], ["so"]):
            words = words[1:]
        if (last.endswith("?") and words[:1] == ["which"]
                and any(w in RUN_SHAPE_SUPERLATIVES for w in words[1:])):
            out.append("which_superlative_close")
    body = " ".join(sents).lower()
    if _RUN_SHAPE_BRIDGE_RE.search(body):
        out.append("made_me_bridge")
    for sent in sents[:2]:
        low = sent.strip().lower()
        if low.endswith("?"):
            continue  # a question states no norm (a 2-sentence comment's closer)
        if (_RUN_SHAPE_HEARSAY_RE.search(low)
                or _RUN_SHAPE_FREQ_RE.search(low)
                or _RUN_SHAPE_QUANT_OPEN_RE.search(low)
                or _RUN_SHAPE_SEEN_RE.search(low)
                or _RUN_SHAPE_CREDENTIAL_RE.search(low)):
            out.append("norm_contrast_open")
            break
    if sents:
        last = sents[-1].strip()
        lead = re.findall(r"[a-z']+", last.lower())[:1]
        if (last.endswith("?") and lead and lead[0] in _RUN_SHAPE_CONDITION_LEADS
                and _RUN_SHAPE_CONDITION_MAIN_RE.search(last.lower())):
            out.append("condition_lead_close")
    if sents:
        first = sents[0].strip().lower()
        if not first.endswith("?") and _RUN_SHAPE_CELEBRATION_RE.search(first):
            out.append("celebration_open")
    if _RUN_SHAPE_VERDICT_RE.search(body):
        out.append("detail_verdict")
    if sents:
        first = sents[0].strip().lower()
        lead = re.findall(r"[a-z]+", first)[:1]
        if (not first.endswith("?") and re.match(r"[a-z]+ing\b", first)
                and lead and lead[0] not in _RUN_SHAPE_NOT_GERUND
                and not _RUN_SHAPE_PARTICIPIAL_RE.search(first)):
            out.append("gerund_subject_open")
    if _RUN_SHAPE_INSIDER_RE.search(body):
        out.append("insider_guess")
    if sents:
        last = sents[-1].strip()
        if last.endswith("?") and _RUN_SHAPE_KEEP_WISH_RE.search(last.lower()):
            out.append("keep_wish_close")
    if sents:
        opener = sents[0].strip().lower()
        if not opener.endswith("?") and _RUN_SHAPE_LIKE_THAT_RE.match(opener):
            out.append("like_that_open")
        closer = sents[-1].strip().lower()
        if closer.endswith("?") and (_RUN_SHAPE_HAS_YET_RE.match(closer)
                                     or _RUN_SHAPE_SO_FAR_RE.search(closer)):
            out.append("has_yet_close")
    if _RUN_SHAPE_UNSURE_RE.search(body):
        out.append("unsure_hedge")
    if _RUN_SHAPE_THAT_SECOND_RE.search(body):
        out.append("that_second_callback")
    if sents:
        first = sents[0].strip().lower()
        if not first.endswith("?") and _RUN_SHAPE_AGREE_RE.search(first):
            out.append("agree_open")
    if _RUN_SHAPE_PERSIST_RE.search(body):
        out.append("persistence_after_end")
    if _RUN_SHAPE_BELIEF_RE.search(body):
        out.append("belief_relocation")
    if _RUN_SHAPE_ABSENT_RE.search(body):
        out.append("absent_audience")
    for sent in sents:
        low = sent.strip().lower()
        if not low.endswith("?") and _RUN_SHAPE_VIGNETTE_RE.search(low):
            out.append("role_vignette")
            break
    if _RUN_SHAPE_STANCE_RE.search(body):
        out.append("stance_pivot")
    if sents:
        last = sents[-1].strip().lower()
        if last.endswith("?") and _RUN_SHAPE_HOPE_RE.search(last):
            out.append("hope_close")
    if _RUN_SHAPE_COST_HOURS_RE.search(body):
        out.append("cost_hours")
    if _RUN_SHAPE_REACH_AS_RE.search(body):
        out.append("reach_as")
    if _RUN_SHAPE_TENDS_RE.search(body):
        out.append("tends_to")
    for sent in sents[1:]:
        if _RUN_SHAPE_THAT_PIVOT_RE.search(sent.strip().lower()):
            out.append("that_pivot")
            break
    if _RUN_SHAPE_SUCCESSOR_RE.search(body):
        out.append("successor_handoff")
    for sent in sents:
        low = sent.strip().lower()
        if not low.endswith("?") and _RUN_SHAPE_UNNOTICED_RE.search(low):
            out.append("unnoticed_problem")
            break
    for sent in sents:
        low = sent.strip().lower()
        if not low.endswith("?") and _RUN_SHAPE_OWN_TIME_RE.search(low):
            out.append("own_time_burden")
            break
    for sent in sents:
        low = sent.strip().lower()
        if not low.endswith("?") and _RUN_SHAPE_QUESTION_CALLBACK_RE.search(low):
            out.append("question_callback")
            break
    if _RUN_SHAPE_PAREN_RE.search(body):
        out.append("paren_aside")
    for sent in sents:
        low = sent.strip().lower()
        if not low.endswith("?") and _RUN_SHAPE_WHERE_PAYOFF_RE.search(low):
            out.append("where_payoff")
            break
    if sents:
        first = sents[0].strip().lower()
        if not first.endswith("?") and _RUN_SHAPE_HEDGED_SINCE_RE.search(first):
            out.append("hedged_since_open")
    if _RUN_SHAPE_CARRY_INTO_RE.search(body):
        out.append("carry_into")
    if _RUN_SHAPE_BEFORE_RECORD_RE.search(body):
        out.append("before_the_record")
    return tuple(out)


def recent_run_shape_counts(texts: list[str], limit: int) -> dict[str, int]:
    """PURE [P125]: run_shapes counts over the newest `limit` non-blank texts,
    the same blank filter and newest-last slice build_recent_style_memory uses,
    so the clause names exactly the shapes the style memory shows. STATED AS A
    PROXY: list order stands in for recency (the corpus is the sheet's append
    order plus this run's accepted comments); a backfilled row sorts by
    position, not by when it was written."""
    counts: dict[str, int] = {}
    for t in [str(t).strip() for t in texts if str(t).strip()][-limit:]:
        for shape in run_shapes(t):
            counts[shape] = counts.get(shape, 0) + 1
    return counts


def saturated_run_shapes(counts: dict[str, int],
                         allowance: int = RUN_SHAPE_ALLOWANCE) -> list[str]:
    """PURE [P122]: the constructions this run has already used `allowance`
    times, in RUN_SHAPE_LABELS order. Unknown keys are ignored so the clause can
    only ever name a shape it has a label for."""
    return [k for k in RUN_SHAPE_LABELS if counts.get(k, 0) >= allowance]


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

# [P73] The same number, for the ARGUMENT rather than the closing move. Held
# equal to the closer window on purpose: there is no evidence that repeating a
# claim is more or less tolerable than repeating a move, so inventing a second
# constant would be asserting a difference nobody has measured.
VALUE_PROP_MAX_CONSECUTIVE = 3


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
    """PURE [P59, semantics corrected P60]: how many times one family may be
    used in a batch this size.

    `batch_size` must be the PROJECTED FINAL size of the batch, not the number
    of rows fed in. P59 passed the planned row count and the ceiling silently
    stopped binding: the 2026-07-26 cycle planned 53 rows, took an allowance of
    21, then dropped 17 — so family 3 reached 17 of a REALIZED 34 (50%) while
    still sitting under a ceiling calculated for a batch that never existed.
    Callers recompute this as accepted + remaining, so the allowance tightens as
    drops accumulate. See generate_comments."""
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


def check_value_prop_budget(vp: int | None, recent: list[int]) -> CheckResult:
    """PURE [P73]: may THIS comment argue THIS value proposition, given what the
    last few comments argued? Called inside the generation ladder, alongside
    check_family_budget, so a repeated ARGUMENT is regenerated into a different
    one on the existing regen budget.

    WHY THIS EXISTS WHEN 2f ALREADY HAS THE RULE. P67 wrote the rule in prose --
    "#1 is the mechanism, not a default... It must stop being the fallback when
    nothing else is obvious" -- and made the spread reported, never gated.
    Measured 2026-08-02 (Stage A runs 30759533542 and 30760556532): 8 of 8
    comments read against their source posts argued VP1's claim, on eight
    genuinely different subjects, while Closer_Move spanned four families
    (1,4,1,5,5,3,3,1). Family diversity reported healthy and the argument was
    identical. Prose alone did not hold it.

    WHY A RECENCY GATE AND NOT A SHARE GATE. 2f rejected share-gating and was
    RIGHT to: a share is a property of the batch, no per-comment choice can land
    a 6-comment batch on a target percentage, and a ceiling that cannot be
    satisfied becomes a B4 outage. But 2f then treated "cannot gate a share" as
    "cannot gate anything", and those are different claims. A REPEAT is a
    property of the sequence, it is satisfiable per comment -- pick a different
    argument -- and it is exactly what check_family_budget's `recent` tail
    already does for closers. This borrows that half and deliberately leaves the
    allowance half behind.

    Same exemption discipline as check_family_budget, for the same reason:
    `vp is None` (undeclared) is EXEMPT, because an unknown argument cannot be
    budgeted and treating undeclared as a value would turn one missing JSON key
    into a whole-batch regeneration loop. vp 0 -- the deliberate perspective
    comment -- IS budgeted, on the identical logic that family 0 is: three
    comments in a row that decline to argue anything is also a pattern."""
    if vp is None:
        return CheckResult(ok=True)
    tail = recent[-(VALUE_PROP_MAX_CONSECUTIVE - 1):]
    if len(tail) == VALUE_PROP_MAX_CONSECUTIVE - 1 and all(v == vp for v in tail):
        label = ("a perspective comment (value_prop 0)" if vp == 0
                 else f"value proposition {vp}")
        return CheckResult(ok=False, failures=[
            f"P73 {label} used in the last {VALUE_PROP_MAX_CONSECUTIVE - 1} "
            "comments -- argue something else. Re-run 2f's selector from the "
            "ICP entry point and THE PURCHASE CHECK; if no other value "
            "proposition has purchase on this post, a perspective comment "
            "(value_prop 0) is the correct answer, not a third repeat."
        ])
    return CheckResult(ok=True)


# [#371] THE PURCHASE CHECK, made mechanical. Rubric 2f states in prose:
# "Reaching for a value proposition requires purchase you can point to. Name the
# specific line or claim in THIS post it hooks onto. If you cannot point to one
# ... the comment stays a perspective comment (0)." Prose is not enforcement --
# the recurring drift lesson -- and the monoculture (#250/P102) is a SELECTION
# BIAS, not a menu problem: the generator reads each post well enough to JUSTIFY
# a visibility value proposition and keeps justifying the same ones, because a
# broad thesis can always be made to look like it has purchase. #368 asked the
# model to default to value_prop 0 and the live N=17 audit (run 33124162231)
# confirmed the soft flip did not take on ambiguous/celebration posts.
#
# The proven cure shape in this pipeline is MECHANICAL GROUNDING against the
# post text: mirrored_terms/P70 converts a CLAIM about the post ("this word is
# the author's own") into a VERIFIABLE FACT (the post demonstrably uses it).
# vp_anchor applies the same shape one level up: a declared value proposition
# must name a verbatim span of the post it hooks onto, and failure to ground is
# what routes to value_prop 0 -- not a request the model can decline.
#
# HONEST CEILING, stated because the mechanism does not certify what it cannot
# see: a span existing in the post proves PRESENCE, not RELEVANCE. The model can
# anchor to a real line and still rationalize a fit. This raises the floor; it
# does not guarantee genuine purchase. The measurement of whether the argument
# is FITTED (generic) vs FOUND is the swap/genericness signal (#360 quality
# judge), deliberately kept elsewhere -- this check only enforces the checkable
# half, exactly as _mirror_honored does.
VP_ANCHOR_MIN_WORDS = 4  # a "specific line or claim", not a stray word. PROXY,
                         # stated as one: it approximates "a substantive claim
                         # from the post" and knowingly misses a genuinely
                         # short claim (fails it closed -> value_prop 0, the
                         # safe direction) and knowingly over-admits a 4-word
                         # verbatim run that is not the real hook (presence, not
                         # relevance -- the ceiling above). Deliberately equal to
                         # quote_detect.MIN_RUN_WORDS: both mark the boundary
                         # between a stray word-run and a real span, and a second
                         # unmeasured constant would assert a difference nobody
                         # has measured.


def _normalize_span(s: str) -> str:
    """Lowercase, collapse internal whitespace, and strip surrounding quotation
    marks -- so a declared anchor the model wrapped in quotes or re-spaced still
    matches the post's own words. Punctuation INSIDE the span is preserved: the
    anchor is meant to be a verbatim lift, and loosening it further would trade
    the floor this raises for false grounding."""
    s = re.sub(r"\s+", " ", (s or "").strip())
    return s.strip("\"'“”‘’").strip().lower()


def vp_anchor_grounded(anchor: str, post_text: str) -> bool:
    """[#371] Is `anchor` a substantive verbatim span of the post? True iff it
    carries at least VP_ANCHOR_MIN_WORDS words AND appears as a normalized
    substring of the post. Same family as _post_uses (mirrored_terms/P70): the
    JUDGMENT (does this VP genuinely fit) stays upstream with the model; the
    CHECKABLE half (is the named span really in the post) is checked here."""
    a = _normalize_span(anchor)
    if len(a.split()) < VP_ANCHOR_MIN_WORDS:
        return False
    return a in _normalize_span(post_text)


def check_vp_anchor(value_prop: int | None, vp_anchor: str | None,
                    post_text: str | None) -> CheckResult:
    """[#371] THE PURCHASE CHECK, made mechanical -- and, per the #371 follow-up,
    a two-sided one. `vp_anchor` no longer means only "quote a line"; it now has
    a checkable shape for BOTH answers the purchase check can reach:

      * value_prop 1-12 (a value proposition IS argued): `vp_anchor` must name a
        VERBATIM span of the post it hooks onto (>= VP_ANCHOR_MIN_WORDS words,
        normalized substring), verified exactly as the P70 mirror check verifies
        a mirrored term.

      * value_prop 0 (a deliberate PERSPECTIVE comment -- NO PROBLEM PRESENT):
        `vp_anchor` must be a NON-EMPTY, affirmative statement, in the model's
        own words, of what the post raises INSTEAD of a problem (a win, an
        announcement, a reflection). This is the crux of the follow-up. Before
        it, "no problem present" had no representation -- value_prop 0 required
        an EMPTY anchor, i.e. silence -- so the only content-producing output
        was "quote a line", and the model reached value_prop 1-12 and anchored
        to a celebratory line rather than leave the field blank (the manufactured
        -problem miss the live N=17 audit found: rows 547/544/555). Requiring 0
        to SPEAK its judgment makes "no problem present" a first-class, equally
        low-friction choice competing with -- and, on a genuine win, easier and
        truer than -- rationalizing a value proposition onto a celebration.

    HONEST CEILING, unchanged and stated so the mechanism is not oversold: this
    checks that 0's declaration is PRESENT and spoken, not that the post truly
    raises no problem -- relevance is not mechanically checkable (a span proves
    presence, not relevance; likewise a "no problem" sentence proves the model
    committed a judgment, not that the judgment is right). The relevance/
    genericness measurement stays with the #360 advisory judge, deliberately
    elsewhere; this check enforces only the checkable half of each side.

    Two escapes still take the anchor on trust, both load-bearing:
      * None -- undeclared value_prop. Same live-outage exemption every declared
        -field check makes (see _parse_value_prop): an unknown argument cannot be
        grounded, and treating a missing JSON key as an anchor failure would turn
        one dropped field into a whole-batch regeneration loop.
      * post_text=None -- no post was supplied to check against; the anchor is
        taken on trust (the offline-harness posture, mirroring _mirror_honored).
        The value_prop-0 non-empty requirement is post-INDEPENDENT, but it is
        gated behind this same trust posture so the two branches stay uniform and
        an offline harness that does not populate anchors never spuriously fails.
    PRODUCTION MUST PASS THE POST -- src/generation.py has the row in scope at
    the only call site, and tests_logic.py asserts that call site by source."""
    if value_prop is None:
        return CheckResult(ok=True)
    if post_text is None:
        return CheckResult(ok=True)
    if value_prop == 0:
        # NO PROBLEM PRESENT must be SPOKEN, not silence. A non-empty anchor is
        # the whole requirement here -- relevance is the honest ceiling above.
        if (vp_anchor or "").strip():
            return CheckResult(ok=True)
        return CheckResult(ok=False, failures=[
            "#371 vp_anchor: value_prop 0 is a deliberate perspective comment "
            "(NO PROBLEM PRESENT), but its vp_anchor is blank. State, in your own "
            "words, what THIS post raises instead of a problem -- a win, an "
            "announcement, a reflection -- so declaring 0 is a spoken judgment, "
            "not a blank field. Do not leave vp_anchor empty; and do not reach "
            "for a value proposition (1-12) merely to have a line to quote."
        ])
    if vp_anchor_grounded(vp_anchor or "", post_text):
        return CheckResult(ok=True)
    return CheckResult(ok=False, failures=[
        f"#371 vp_anchor: value proposition {value_prop} names no verbatim span "
        f"of THIS post it hooks onto (THE PURCHASE CHECK). Quote a specific line "
        f"or claim -- at least {VP_ANCHOR_MIN_WORDS} words, verbatim from the "
        f"post -- as vp_anchor, or return value_prop 0 (a deliberate perspective "
        f"comment, stating what the post raises instead) because the post raises "
        f"no problem this proposition hooks onto."
    ])


def check_vp_why_not(value_prop: int | None, vp_why_not: str | None,
                     post_text: str | None) -> CheckResult:
    """[#377] CONTRASTIVE forcing, made a SPOKEN requirement. vp_anchor (#371)
    proved a span requirement raises the floor but does NOT cure the dominant
    live miss -- the manufactured-problem-on-a-win: on a pure celebration the
    generator finds a real celebratory span, grounds a value proposition against
    it, and STILL argues a problem the post never raised (probe run 33141382888,
    Jennifer Lempp: grounded VP1, still projected a November fade). That is
    honest-ceiling #1 of #371 -- a quote proves PRESENCE, not RELEVANCE.

    The lever this check enforces: rationalizing why ONE value proposition hooks
    is easy; rationalizing why the next-most-plausible ones do NOT hook is where
    a fitted argument collapses -- on a post that raises no problem, there is
    nothing for the alternatives to fail to hook onto, so an honest attempt at
    the contrast surfaces that NONE hooks and the honest answer is value_prop 0.
    So a declared value proposition (1-12) must SPEAK `vp_why_not`: name the
    next-most-plausible value proposition(s) and why they do not hook onto THIS
    post. Same shape as the two-sided vp_anchor (#371) and the closer-move
    declaration -- the JUDGMENT stays with the generator (only it has seen the
    post); the check makes the judgment be produced, not left implicit.

    HONEST CEILING, stated because this is softer than vp_anchor and must not be
    oversold: "the alternatives don't hook" is a JUDGMENT, not a checkable fact
    -- the code cannot verify the contrast is honest the way it verifies a span
    is a real substring. This check enforces only that the contrast is PRESENT
    (non-empty), exactly as the value_prop-0 branch of check_vp_anchor enforces
    that "no problem present" is spoken. Whether the why-not is genuine (vs a
    token "VP2/VP4 don't fit" written to satisfy the field) is the relevance/
    genericness measurement, which stays with the #360 advisory judge and the
    #371 probe -- deliberately elsewhere. The teeth are STRUCTURAL: forcing the
    model to attempt the contrast at decision time is the behavioural nudge, the
    same one that flipped a celebration to value_prop 0 in the vp_anchor run.

    Exemptions mirror check_vp_anchor exactly, so the two gates stay uniform:
      * value_prop 0 -- a perspective comment already declares, via its vp_anchor
        no-problem statement (#371 follow-up), WHY no value proposition hooks;
        a separate why-not would be redundant. Exempt.
      * None -- undeclared; the live-outage exemption every declared-field check
        makes (see _parse_value_prop).
      * post_text=None -- offline-harness trust posture (the requirement is
        post-independent but gated behind the same trust as vp_anchor so an
        offline harness that does not populate the field never spuriously fails).
    PRODUCTION MUST PASS THE POST -- src/generation.py has the row in scope at
    the only call site, and tests_logic.py asserts that call site by source."""
    if value_prop is None or value_prop == 0:
        return CheckResult(ok=True)
    if post_text is None:
        return CheckResult(ok=True)
    if (vp_why_not or "").strip():
        return CheckResult(ok=True)
    return CheckResult(ok=False, failures=[
        f"#377 vp_why_not: value proposition {value_prop} is declared but the "
        f"contrast is unspoken. Name the next-most-plausible value proposition(s) "
        f"and say why they do NOT hook onto THIS post, in vp_why_not. If you "
        f"cannot rule the alternatives out -- if they hook as well as your choice "
        f"-- that is the tell that the post forces no value proposition: return "
        f"value_prop 0 (a perspective comment). Do not leave vp_why_not blank."
    ])


# [P74] The house thesis, as vocabulary. ONE definition, used by both the
# run-report and the gate below, so the number a human reads and the number the
# ladder enforces can never drift apart.
#
# STATED AS A PROXY, because it is a weak one. This approximates "the comment
# argues that the thing is unobservable" -- HU's actual thesis -- and it does so
# by looking for five stems. It KNOWINGLY MISSES every synonym: "nobody can
# tell", "surfaces", "shows up", "who knows whether", "goes quiet", "reads as".
# The 2026-08-02 evidence is that the argument survives a change of value-
# proposition LABEL (P73 moved VP1 from 100% to 59% and the wording-reuse flag
# rate stayed at 94%), so it will certainly survive a change of vocabulary. Do
# not read a falling thesis-word share as a falling repetition rate; read it as
# the tell becoming more expensive. The measurement that matters is the
# verifier's run-level flag rate, which is meaning-level and cannot be fooled
# this way.
# [P146, 2026-11-29, measured] WIDENED to the hide and notice families, whole
# words: hide / hides / hidden / hiding, unnoticed, unseen, notice / notices /
# noticed / noticing. The P143 census found the same argument routed through
# them ("keeps the weak spot hidden from", "can go unnoticed by", "harder to
# notice", "for someone to notice"); the corpus back to 2700 (184 comments) has
# the hide family on 4 and the notice family on 13, and simulating the window
# on it adds 6 third-in-a-row blocks (53 -> 64 of 184 use the vocabulary), an
# affordable regeneration cost. Still a proxy: it now ALSO fires on a neutral
# "I noticed" and a literal "kids hide their phones", and it still misses
# "surfaces", "shows up", "slips through", "nobody can tell". Whole words keep
# "noticeable", "hideous" and "hideout" out. Own-time words ("on her own time")
# are a different argument and stay with the own_time_burden run shape.
THESIS_VOCAB_RE = re.compile(
    r"visib|invisibl|\bsee\b|seeing|watch"
    r"|\bhid(?:e|es|den|ing)\b|\bunnoticed\b|\bunseen\b"
    r"|\bnotic(?:e|es|ed|ing)\b", re.I)

# Deliberately EQUAL to the closer and value-prop windows. A third distinct
# number would assert a difference nobody has measured, and the arithmetic is
# worth stating plainly: blocking the THIRD consecutive use caps the achievable
# share at 2/3, so against a measured 76% this is expected to land near 65%,
# not near zero. That is intentional -- a window of 2 would cap it at 50% but
# would force a regeneration on roughly half the batch, and P60's own note
# records why that is dangerous: "a false positive here costs a regeneration,
# which is how B4 comes back." Start at 3, measure the drop cost, tighten to 2
# only if drops stay affordable.
THESIS_MAX_CONSECUTIVE = 3


def uses_thesis_vocabulary(text: str) -> bool:
    """PURE [P74]: does this comment reach for the visibility vocabulary?
    See THESIS_VOCAB_RE for what this is a proxy for and what it misses."""
    return bool(THESIS_VOCAB_RE.search(text or ""))


def check_thesis_budget(text: str, recent: list[bool]) -> CheckResult:
    """PURE [P74]: may THIS comment use the visibility vocabulary, given the
    last few? Called in the generation ladder beside check_family_budget and
    check_value_prop_budget, for the reason check_family_budget's docstring
    already gives: preventing concentration costs a regeneration, auditing it
    afterwards costs a whole batch.

    MEASURED TRIGGER: run 30763154847, a clean census and P73 live -- thesis
    words in 13 of 17 comments (76%), and the verifier flagged 16 of 17 for
    run-level wording reuse across FIVE different declared value propositions.
    The label varied; the claim did not.

    Unlike the closer and value-prop gates there is no "undeclared" case to
    exempt: every comment is text, so every comment is measurable. The gate is
    therefore unconditional, which also means it can never be dodged by
    omitting a JSON field."""
    tail = recent[-(THESIS_MAX_CONSECUTIVE - 1):]
    if (uses_thesis_vocabulary(text)
            and len(tail) == THESIS_MAX_CONSECUTIVE - 1 and all(tail)):
        return CheckResult(ok=False, failures=[
            f"P74 the last {THESIS_MAX_CONSECUTIVE - 1} comments already argued "
            "from visibility ('visible', 'see', 'watch', 'hidden', 'notice'). "
            "Make THIS comment's "
            "point without that vocabulary -- and without simply swapping in a "
            "synonym for it, which is the same argument wearing a different "
            "word. If the only thing you have to say about this post is that "
            "the work is hard to see, that is the signal to pick a different "
            "value proposition or write a perspective comment."
        ])
    return CheckResult(ok=True)


# --- P60: semantic (template) novelty, one layer beneath the family cap ------
# The 2026-07-26 batch broke the surface monoculture -- five families in use,
# family 1 down to 14.7% -- and then collapsed AGAIN one level down: family 3
# produced six near-identical sentences off a single frame ("That feels less
# like a training problem and more like an implementation-visibility one").
# Nothing caught it. The family cap could not, because all six ARE family 3;
# closer_signature could not, because "That feels...", "That reads...",
# "That's less..." and "Less a..." are four different opening bigrams for one
# template.
#
# Measured against that real batch, with the six known instances as ground
# truth: a function-word frame signature caught 2/6; a targeted contrastive
# regex caught 6/6 but only ever catches the one shape it names (a phrase list
# wearing a construction costume, which is what P34/P39/P40/P41 exist to
# replace); difflib at 0.60 caught 6/6 AND surfaced a second template nobody
# had noticed -- "The distance between X and Y is where Z quietly turns back
# into W" / "The space between ... quietly turns back into ..." -- which
# appears NOWHERE in our prompts. The model invented that one. That is the
# case deletion cannot reach, and the reason this check exists.
SEMANTIC_SIM_THRESHOLD = 0.60
SEMANTIC_CHECK_ENFORCING = False   # [P60] REPORT-ONLY for its first live cycle.
                                   # 0.60 is calibrated on one 34-comment batch
                                   # on a single topic; every false positive
                                   # costs a regeneration, which is the road
                                   # back to B4. Flip to True once its hit rate
                                   # is known on a batch it was not tuned
                                   # against -- this constant is the whole
                                   # switch, deliberately, so enforcing it is
                                   # one reviewable line.


def _closer_sentence(text: str) -> str:
    # [P60 x P120, 2026-11-26] Skip a trailing approved P120 phrase, same as
    # closer_signature: on the 2026-11-26 live run Kirra Guard's closer was
    # flagged "1.00 similar to QID 2693" because both ended on the same
    # code-supplied phrase. Report-only today, but enforcing P60 would have made
    # every repeat of a phrase a guaranteed regeneration.
    sents = _strip_p120_tail(_sentences(text))
    return sents[-1] if sents else ""


def _sim_norm(s: str) -> str:
    return " ".join(re.findall(r"[a-z']+", s.lower()))


def check_semantic_novelty(text: str, prior_closers: list[tuple[str, str]],
                           threshold: float = SEMANTIC_SIM_THRESHOLD) -> CheckResult:
    """Fail when this comment's CLOSING SENTENCE is too similar to a recent one.

    `prior_closers` is [(identifier, comment_text), ...] from the same rolling
    window the scaffold census uses. Similarity is difflib's ratio over the
    normalised closing sentence -- stdlib, deterministic, free, no embedding
    model and no API call. It measures wording overlap, which is what a reused
    template actually is; it is NOT semantic understanding, and it will not
    catch two closers that make the same move in genuinely different words.
    That residue is the verifier's job, not this module's."""
    mine = _sim_norm(_closer_sentence(text))
    if not mine:
        return CheckResult(ok=True)
    for ident, prior in prior_closers:
        other = _sim_norm(_closer_sentence(prior))
        if not other:
            continue
        ratio = difflib.SequenceMatcher(None, mine, other).ratio()
        if ratio >= threshold:
            return CheckResult(
                ok=False,
                failures=[f"P60 closer template reuse: {ratio:.2f} similar to {ident}"],
            )
    return CheckResult(ok=True)


VISIBILITY_BELIEF_RE = re.compile(
    r"\b(we|districts?|schools?|leaders?|most \w+|teams?|partnerships?)\s+"
    r"(say|want|expect|believe|celebrate|treat|are told)\b", re.IGNORECASE)
VISIBILITY_CONTRAST_RE = re.compile(r"\b(yet|but|then|while|and still)\b", re.IGNORECASE)
VISIBILITY_PERIODIC_RE = re.compile(
    r"\b(periodic\w*|occasional\w*|monthly|quarterly|a (few|handful of) times|"
    r"next (meeting|observation)|weeks later|after the fact|meeting\w*|"
    r"walkthrough\w*|report\w*|check.?ins?|launch date|test score cycle|"
    # `cycles?` was missing from the first draft of this list and cost two of
    # six live calibration sentences ("years-long cycles", "hard-code a cycle
    # that ends before the data is trustworthy"). Kept as the standing example
    # of why this list is a PROXY and not the rule: the construction is
    # "periodic thing", and any enumeration of periodic things is incomplete
    # by construction. cross_comment_sentence_sim() is the wordlist-free
    # counterpart precisely because this failure mode is unfixable in kind.
    r"cycles?|spring meeting|a year|times a year)\b", re.IGNORECASE)
VISIBILITY_DAILY_RE = re.compile(
    r"\b(every day|daily|day after day|continuous\w*|constantly|each day)\b",
    re.IGNORECASE)


def visibility_frame(text: str) -> tuple[int, str]:
    """PROXY, REPORTED ONLY -- never called from the enforcement path.

    P61 removed the eight worked closer examples from the rubric. Reading the
    Stem_Ablation A/B corpus (stem_reuse in test_stem_ablation.py measures
    only the CLOSING sentence against the deleted stem strings, so it cannot
    see either a mid-comment recurrence or a paraphrase of the stem's
    rhetorical MOVE) shows a construction that survives stem removal in BOTH
    arms: assert a shared belief, hit a contrast marker, land on a
    periodic/occasional-visibility complaint -- e.g. "We say implementation
    happens every day, yet the structures that let us understand it happen a
    handful of times a year."

    This function is a PROXY for "the comment's rhetorical pivot is the
    daily-practice-vs-periodic-visibility contrast." The regexes approximate
    that construction; they do not understand it. The two-tier split exists
    so explicit template reuse (tier 2: all three components inside one
    sentence) is not conflated with a looser paraphrase spread across the
    whole comment (tier 1: a daily/continuous term and a periodicity term
    somewhere in the text, with a contrast marker anywhere). Tier 0 is
    neither. Reported for Stem_Ablation review only -- nothing here gates a
    comment or feeds check_comment."""
    sents = _sentences(text)
    for s in sents:
        if (VISIBILITY_BELIEF_RE.search(s) and VISIBILITY_CONTRAST_RE.search(s)
                and VISIBILITY_PERIODIC_RE.search(s)):
            return (2, s)
    if (VISIBILITY_DAILY_RE.search(text) and VISIBILITY_PERIODIC_RE.search(text)
            and VISIBILITY_CONTRAST_RE.search(text)):
        for s in sents:
            if VISIBILITY_DAILY_RE.search(s):
                return (1, s)
        return (1, "")
    return (0, "")


def cross_comment_sentence_sim(comments: list[str], threshold: float = 0.60) -> dict:
    """PURE, REPORTED ONLY -- the monoculture measure that does NOT depend on
    any wordlist, unlike visibility_frame above. Complements it: a wordlist
    proxy can only ever find constructions someone already named, so this
    checks for wording overlap directly, the same way check_semantic_novelty
    does for closing sentences alone, but here over EVERY sentence pair
    across EVERY comment pair, so it catches a recurring frame anywhere in
    the comment, not just the tail.

    Short sentences (fewer than 5 words after _sim_norm) are skipped: two
    unrelated comments both containing "This is key." would otherwise score
    a spuriously high ratio on a sentence too short to carry a frame."""
    n = len(comments)
    sentence_lists = []
    for c in comments:
        norm = []
        for s in _sentences(c):
            ns = _sim_norm(s)
            if len(ns.split()) >= 5:
                norm.append((s, ns))
        sentence_lists.append(norm)

    pairs = 0
    flagged = 0
    best = 0.0
    top: list[tuple[float, str, str]] = []
    for i in range(n):
        for j in range(i + 1, n):
            pairs += 1
            pair_max = 0.0
            pair_a = pair_b = ""
            for orig_a, na in sentence_lists[i]:
                for orig_b, nb in sentence_lists[j]:
                    ratio = difflib.SequenceMatcher(None, na, nb).ratio()
                    if ratio > pair_max:
                        pair_max, pair_a, pair_b = ratio, orig_a, orig_b
            if pair_max >= threshold:
                flagged += 1
            if pair_max > best:
                best = pair_max
            if pair_a or pair_b:
                top.append((pair_max, pair_a, pair_b))

    top.sort(key=lambda t: t[0], reverse=True)
    return {"pairs": pairs, "flagged": flagged, "max": best, "top": top[:5]}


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
    unused = [f for f in range(1, 9) if f not in hist]
    statements = sum(1 for t in texts if not ends_with_question(t))
    dashes = sum(count_dash_separators(t) for t in texts)
    expertise = hist.get(1, 0)
    thesis = sum(1 for t in texts if uses_thesis_vocabulary(t))
    out = (
        f"closer families [{histogram}]; "
        # [P60] UNUSED families is the actionable number. On 2026-07-26 the
        # statement share looked alarming and was fine; f7 at 1/34 against
        # "weight heavily" and f2/f4/f8 at zero were the real misses, and
        # nothing reported them.
        f"UNUSED families {unused or 'none'}; "
        # [P60] Shares are reported with NO target. Both numbers P59 carried
        # (statement 20-25%, expertise-ask 15-20%) came from the SUPERSEDED
        # first list in Derek's 2026-07-26 email; his rebuilt final list drops
        # both and asks for family 3 as "one of your most frequently used
        # moves" and family 7 "weighted heavily" -- i.e. a statement-heavy
        # corpus. Reporting a number against a dead target is worse than
        # reporting it against none.
        f"statement closers {statements}/{len(texts)} ({statements / len(texts):.0%}); "
        f"expertise-ask proxy f1 {expertise}/{len(moves)} ({expertise / len(moves):.0%}); "
        f"thesis words (visible/see/hide/notice) {thesis}/{len(texts)} ({thesis / len(texts):.0%}); "
        f"dash separators {dashes} (all reported, none gated)"
    )
    if undeclared:
        # Not cosmetic: undeclared comments are exempt from the family budget,
        # so a rising count here means the diversity guard is quietly going
        # blind. Surfaced in the same note rather than a separate channel.
        out += f"; UNDECLARED closer_move on {undeclared}/{len(moves)}"
    return out
