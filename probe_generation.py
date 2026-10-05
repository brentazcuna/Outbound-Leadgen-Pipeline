"""Generation probe: what does the CURRENT working tree produce after
P62-P65, and which rule shaped each comment?

WHY THIS EXISTS. Derek and the owner want to see the model's output after
four back-to-back prompt/rubric patches (P62: four verifier tests promoted;
P63: Derek's family purposes synced; P64: family-8 obstacle framing; P65:
hidden-system principle + register rule + sentence cap/floor removal). Today
nothing correlates a generated comment with the rules that produced it, so
"what is heavily affecting generation" can only be guessed at by reading.
This probe makes that a data question: every row carries the exact commit,
rubric version, and a hand-maintained list of which rule surfaces were live,
next to the comment those surfaces produced.

SINGLE ARM, NO A/B. Unlike test_stem_ablation.py this is not a comparison --
it is a look at ONE arm, the working tree, as it is right now. Model both
closely on test_stem_ablation.py's proven patterns (this file borrows its
_send()-direct-call plumbing, its confirm gate, its read-only eligible_funnel
pull, and its single-dedicated-tab write discipline), but do not mistake this
for that harness: there is no baseline arm here, no blinding, and no
preference column, because there is nothing here to compare.

STATISTICAL HONESTY, stated harder than usual because the default N is so
small. PROBE_N defaults to 3. Three comments is a look, not a measurement --
no percentage computed from three draws means anything, and the console
output below says so explicitly rather than letting a table of numbers imply
otherwise.

COST. Live, billed, Anthropic. ONE arm x N posts = N generation calls, plus
[#361] up to N advisory judge calls (one per comment produced; a post that
draws an empty/failed comment is never judged) = up to 2N billed calls. There
is still no baseline arm to double the GENERATION side -- the second N is the
judge, not a second generator. The rubric is cached after the first call.
Nothing runs until PROBE_CONFIRM=yes -- a dry run prints the plan (with the
true call count) and exits.

WHAT THE #361 JUDGE COLUMNS ARE, AND ARE NOT. Judge_Score (1-5) and
Judge_Rationale come from src.quality_judge.judge_comment -- a post-aware,
ADVISORY, report-only scorer that reads the finished comment AND its post
against the SAME embedded rubric the generator got (rubric_for_probe below),
and is the one signal the post-blind verifier cannot produce. They are NOT
ground truth and never gate anything: the judge is calibrated AGAINST the
human Hits_The_Mark column (the JUDGE-vs-HUMAN AGREEMENT report at the end of
a run), it does not replace it. A judge call that returns nothing usable
leaves both cells BLANK -- never a 0, which would read as "scored poorly"
when the judge in fact said nothing (same posture resolve_closer_family takes
toward an undeclared family). The judge lives ONLY here, offline in the probe;
it is deliberately not in generation.run()/_generate_one -- putting it in the
hot path would reverse P55/P71, a new decision, not a wiring change.

SHEET ACCESS. Reads candidates read-only through the real eligible_funnel(),
exactly like test_stem_ablation.py. WRITES to one dedicated tab,
`Generation_Probe`, and nowhere else -- never to Scored Posts,
Comment_Review_Queue, Run_Log or Config, never write_queue(), never Derek's
Data Dashboard. Nothing under src/ reads Generation_Probe, so these rows
carry no Comment_Status, no queue id, and no Run_Log semantics -- the
orchestrator's state machine cannot see them. Never touches Apify. The tab
is expected to already exist with the header below (see sheets.verify_header
-- this script does not create tabs, the same posture test_stem_ablation.py
takes toward Stem_Ablation).

WHAT THE P65 COLUMNS ARE, AND ARE NOT. Meeting_Vocab_IMPORTED, Register_Opens_
Declarative and Register_Tentative_Markers are all structural PROXIES for
meaning-level rules (P65's hidden-system principle and its register rule).
Each function below says explicitly, in its own docstring, what it
approximates and what it cannot see. A proxy that looks authoritative is
worse than an absent one, so none of these is dressed up as ground truth --
Hidden_System_Named and Hits_The_Mark are left BLANK for a human precisely
because "what did this comment actually find" and "is it good" are judgment
calls this script does not attempt, the same posture test_stem_ablation.py
takes toward quality.

WHAT THE P67 COLUMNS ARE, AND ARE NOT. Value_Prop_Declared and Value_Prop_Name
come straight from the model's own JSON declaration (resolve_value_prop,
modeled on resolve_closer_family) -- those are as authoritative as
Closer_Family_Declared already was. ICP_Inferred and VP2_Branch are NOT: they
are structural PROXIES over Author_Headline and the finished comment's own
wording (rubric 2f's real selector and #2 rule are both meaning-level calls
the model makes, not this script), stated as such in infer_icp's and
vp2_branch's own docstrings. THE PURCHASE CHECK itself -- whether the value
proposition the model declared genuinely has purchase on the post -- is not
measured by any column here; it is exactly the kind of judgment call
Hidden_System_Named and Hits_The_Mark already defer to a human, so no new
column pretends to automate it.

Run:  PROBE_N=3 PROBE_CONFIRM=yes python probe_generation.py
"""
from __future__ import annotations

import collections
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

sys.path.insert(0, ".")
from src import sheets
from src.claude_api import _FENCE_RE, _send
from src.core import RUBRIC_VERSION
from src.generation import (GEN_SYSTEM_PATH, P46_WHITELIST, RUBRIC_PATH,
                            build_generation_user, _rubric_for_model,
                            eligible_funnel)
from src.mechanical_checks import _post_uses, _sentences, check_comment
from src.quality_judge import (JUDGE_SCORE_MAX, JUDGE_SCORE_MIN, UNDECLARED,
                               judge_comment)

MODEL = os.environ.get("PROBE_MODEL", "claude-opus-4-8")
MAX_TOKENS = 2000
N_DEFAULT = 3

# [2026-08-01] Post_Text column: Generation_Probe logged Post_URL and
# Author_Name but never the post body, so nobody reviewing the tab could
# judge whether a comment actually fits its post -- the entire question the
# tab exists to answer. Post_Text is already in the P46 whitelist the
# generator receives (src/generation.py:P46_WHITELIST), so this is a read of
# data already in hand, not a new input-contract change.
#
# Cap chosen well under the sheet's own ceiling: src/scoring.py's
# POST_TEXT_SHEET_CAP = 5000 is the cap applied when the FULL post text is
# written to Scored Posts. 2000 is chosen here, not 5000, because this cell
# sits next to Generated_Comment (20-150 words) in a tab meant for a human
# to scan quickly -- a near-5000-char cell would dwarf the comment it is
# supposed to contextualize. 2000 chars covers the vast majority of a
# LinkedIn post body in full; anything longer is truncated with an ellipsis
# so the reviewer knows it was cut, not that the post was actually short.
POST_TEXT_PROBE_CAP = 2000


def truncate_post_text(text: str, limit: int = POST_TEXT_PROBE_CAP) -> str:
    """PURE. Truncates to `limit` chars, appending an ellipsis ONLY when
    truncation actually happened -- a post exactly at or under the limit is
    left untouched, so the presence of "..." is itself a signal to the
    reviewer that the cell is not the full post."""
    text = text or ""
    if len(text) <= limit:
        return text
    return text[:limit] + "..."

# Results land in a DEDICATED tab, never in a pipeline tab and never in
# Derek's Data Dashboard. Nothing in src/ reads Generation_Probe, so the
# orchestrator's state machine cannot see these rows: no Comment_Status, no
# queue ids, no Run_Log semantics. Same posture as test_stem_ablation.py's
# Stem_Ablation tab, and for the same reason.
RESULTS_TAB = "Generation_Probe"
RESULTS_HEADER = [
    "Probe_ID", "Run_At", "Rubric_Version", "Commit_SHA", "Post_URL",
    "Author_Name", "Post_Text", "Generated_Comment", "Closer_Family_Declared",
    "Closer_Family_Name",
    # --- P67 additions: the value proposition alongside the closer family it
    # was declared with, plus the ICP-selector and VP2 branch audit columns.
    "Value_Prop_Declared", "Value_Prop_Name", "ICP_Inferred",
    "Is_Perspective_Comment", "VP2_Branch",
    "Mech_Result", "Words", "Sentences",
    "Longest_Sentence_Words", "Shortest_Sentence_Words",
    "Post_Has_Meeting_Language", "Comment_Has_Meeting_Language",
    "Meeting_Vocab_IMPORTED", "Register_Opens_Declarative",
    "Register_Tentative_Markers",
    # --- P70: the mirror exception, made auditable. APPENDED, never inserted
    # (see build_probe_row's docstring for what a mid-schema insert cost).
    # These exist because the C7/C7b investigation could not answer "did the
    # generator declare 'model' as a mirror, and did the post actually use the
    # word?" from run 30705011872 -- the probe recorded neither, so a rule
    # decision had to be made without the one fact that would have settled it.
    "Mirrored_Terms_Declared", "Mirror_Terms_Evidenced", "Mirror_Terms_Unevidenced",
    "Active_Rule_Labels",
    "Hidden_System_Named", "Hits_The_Mark", "Reviewer_Notes",
    # --- [#361] The advisory judge's verdict, APPENDED (never inserted -- the
    # P68 lesson; a mid-schema insert silently shifts every later label one
    # column left, and this tab is a provenance tab). These sit LOGICALLY next
    # to the comment/post/mechanical result (project_row places them by name),
    # even though physically they land at the end -- ensure_columns appends any
    # missing column to the live tab's end regardless, so wherever a human
    # wants them adjacent is a formatting call, not this script's. Blank when
    # the judge returned nothing usable (see _verdict_cells).
    "Judge_Score", "Judge_Rationale",
]
# Row-width assertion lives at the append call site (expected_width=len(...)),
# never hardcoded as a second literal -- an off-by-one between a hand counted
# header and a hand-counted row is exactly the class of bug that silently
# shifts every label one column left and makes a provenance tab lie.


# --- Closer family map -------------------------------------------------------
# ONE place, as required: this dict is a POSITIONAL reference into the
# numbered list in prompts/generation_system.md's CLOSERS block ("1. Expose
# the constraint..." through "8. Paint the alternative..."). It does not
# derive from that file (the file's prose is not machine-parseable without
# being fragile to reformatting), so if that numbered list's order or count
# ever changes, this map must be hand-updated to match -- there is no code
# link between them. Family 0 is not one of the eight; it is the P59
# deliberate-no-closer move and is handled separately below.
CLOSER_FAMILY_NAMES = {
    1: "Expose the constraint, then ask beyond it",
    2: "Name the default behavior and challenge it",
    3: "Land a sharper diagnosis (no question)",
    4: "Question the format assumption",  # P66: was "Challenge the meeting dependency"
    5: "Separate what is said from what is shown",  # P66: was "Surface the evidence gap"
    6: "Move from activity to outcome",  # P66: was "Challenge the measurement"
    7: "Put two stated beliefs side by side",  # P66: was "Expose the implementation contradiction"
    8: "Paint the alternative, then ask what's missing",
}


def resolve_closer_family(fam: object) -> tuple[object, str]:
    """PURE. `fam` is the raw `closer_move` value from the model's JSON: an
    int 1-8 (one of the eight families), 0 (P59's deliberate no-closer move,
    legal and not a family), or anything else (missing key, non-int, out of
    range -- all treated as undeclared, not as an error, since a malformed
    field is data about the model's output, not a reason to crash the probe).

    Returns (Closer_Family_Declared value, Closer_Family_Name value)."""
    if isinstance(fam, bool):  # bool is an int subclass; not a legal family
        return "undeclared", "undeclared"
    if isinstance(fam, int) and 1 <= fam <= 8:
        return fam, CLOSER_FAMILY_NAMES[fam]
    if fam == 0:
        return 0, "no closer (deliberate, P59)"
    return "undeclared", "undeclared"


# --- Value-proposition map ----------------------------------------------------
# ONE place, same discipline as CLOSER_FAMILY_NAMES above: a POSITIONAL
# reference into the numbered VALUE PROPOSITIONS list in
# prompts/generation_system.md ("1. Visible Implementation..." through
# "12. Cross-Organization Learning"). Not derived from that file, for the same
# reason CLOSER_FAMILY_NAMES is not (its prose is not machine-parseable
# without being fragile to reformatting) -- if that numbered list's order or
# count ever changes, THIS map must be hand-updated to match; there is no code
# link between them. Value_prop 0 is not one of the twelve; it is the P67
# deliberate-perspective-comment move (THE PURCHASE CHECK found no value
# proposition with purchase on the post) and is handled separately below.
VALUE_PROP_NAMES = {
    1: "Visible Implementation (the Missing Middle)",
    2: "Fewer Meetings and/or Better Meetings",
    3: "Organizational Learning",
    4: "More Voices, Better Decisions",
    5: "Learning Through Examples",
    6: "Feedback at the Right Time",
    7: "Momentum Fades Without Visible Progress",
    8: "Reduce Friction",
    9: "Systems, Not Motivation",
    10: "Leaders Need Signals, Not Perceptions",
    11: "The Capacity Reframe",
    12: "Cross-Organization Learning",
}


def resolve_value_prop(vp: object) -> tuple[object, str]:
    """PURE. `vp` is the raw `value_prop` value from the model's JSON: an
    int 1-12 (one of the twelve value propositions), 0 (P67's deliberate
    perspective-comment move, legal and not a numbered value proposition), or
    anything else (missing key, non-int, out of range -- all undeclared, same
    posture as resolve_closer_family: a malformed field is data about the
    model's output, not a reason to crash the probe).

    Returns (Value_Prop_Declared value, Value_Prop_Name value)."""
    if isinstance(vp, bool):  # bool is an int subclass; not a legal value
        return "undeclared", "undeclared"
    if isinstance(vp, int) and 1 <= vp <= 12:
        return vp, VALUE_PROP_NAMES[vp]
    if vp == 0:
        return 0, "perspective comment (deliberate, P67)"
    return "undeclared", "undeclared"


# --- ICP inference from Author_Headline, a PROXY -----------------------------
# STRUCTURAL PROXY, stated once, in full, same house rule as the P65 register
# proxies below: rubric 2f's real selector asks the MODEL to infer the ICP
# from Author_Headline + the post and reason about what that persona already
# thinks its problem is -- that is a judgment call this script cannot make.
# What this function CAN do is a keyword match against the same ICP entry-
# point table 2f gives the model, which stands in for the inference, not the
# inference itself. A headline this list misses (an unusual title, an unlisted
# acronym) reads as "No clear ICP" here even when a human or the model would
# place it -- that is the false negative this proxy accepts, the same posture
# has_meeting_language already accepts below. This column is provenance for a
# human review, not ground truth.
ICP_KEYWORDS = [
    ("RESA/ISD/ESA", ["resa", "isd", "esa", "intermediate school district",
                      "education service", "regional education"]),
    ("Consultant", ["consultant", "consulting", "independent coach",
                    "founder", "advisor"]),
    ("Superintendent", ["superintendent"]),
    ("Director of Professional Learning", ["director of professional learning",
                                           "director, professional learning",
                                           "director of pd", "director of learning"]),
]


def infer_icp(author_headline: str) -> str:
    """PURE. See the module comment above for exactly what this approximates
    and where it can be wrong. Case-insensitive substring match, first match
    in ICP_KEYWORDS order wins. Empty/missing headline, or no keyword hit,
    returns 'No clear ICP' -- matching rubric 2f's own instruction for that
    case: select on the post's own subject, do NOT fall back to VP1."""
    norm = (author_headline or "").lower()
    for label, keywords in ICP_KEYWORDS:
        if any(kw in norm for kw in keywords):
            return label
    return "No clear ICP"


# --- VP2 fewer/better branch, a PROXY -----------------------------------------
# rubric 2f's #2 decision rule is meaning-level (does the post signal meeting
# load as a burden, or treat meetings as an invested-in collaboration
# structure) -- this is a STRUCTURAL PROXY over the finished comment's own
# wording, not a read of the post or the model's reasoning. It exists so the
# rule is AUDITABLE (does the corpus actually split fewer/better the way 2f
# describes), not so this column can stand in for a human read.
FEWER_SIGNALS = ["fewer meeting", "less time in meeting", "cut the meeting",
                 "one less meeting", "meet less", "reduce the number of meeting"]
BETTER_SIGNALS = ["better meeting", "make meetings count", "meetings that",
                  "what meetings", "how meetings"]


def vp2_branch(value_prop_declared: object, comment: str) -> str:
    """PURE. 'n-a' for every declared value except 2 (rubric 2f's fewer/better
    rule only applies to VP2). For VP2, a substring match against a short
    signal list on each side. Rubric 2f's own instruction is 'default to
    better when unclear' -- so a comment that hits neither signal list is
    reported as 'better', matching the rubric's stated default rather than
    inventing a third bucket; the only silent failure mode this proxy has is
    misreading a genuine 'fewer' comment as the default, which fails toward
    the rubric's own fallback, not away from it."""
    if value_prop_declared != 2:
        return "n-a"
    norm = (comment or "").lower()
    if any(sig in norm for sig in FEWER_SIGNALS):
        return "fewer"
    if any(sig in norm for sig in BETTER_SIGNALS):
        return "better"
    return "better"  # default per rubric 2f ("Default to better when unclear")


# --- P65 test 1: meeting-vocabulary import -----------------------------------
# ONE shared word list, used for BOTH the post-side and comment-side columns,
# so the two checks cannot drift apart and silently stop being comparable.
MEETING_VOCAB = [
    "meeting", "plc", "staff meeting", "check-in", "huddle", "sync",
    "agenda", "stand-up", "faculty meeting", "collaboration time",
]
_DASH_RE = re.compile(r"[-‐-―−]")


def _meeting_norm(text: str) -> str:
    """Lowercase and fold dash glyphs to spaces, so 'check-in'/'check in' and
    'stand-up'/'stand up' are the same string on both sides of the match."""
    return _DASH_RE.sub(" ", text.lower())


_MEETING_VOCAB_NORM = [_meeting_norm(t) for t in MEETING_VOCAB]


def has_meeting_language(text: str) -> bool:
    """PURE. Substring test against the shared MEETING_VOCAB list, normalized
    for dash/space variants. This is a wordlist proxy, not a topic classifier:
    it will not catch a post that is ABOUT meetings without ever using one of
    these words, and it will fire on a stray "sync" that means something else
    entirely. It exists to feed Meeting_Vocab_IMPORTED, which is the P65 test
    that actually matters -- this function alone is not a finding."""
    norm = _meeting_norm(text or "")
    return any(term in norm for term in _MEETING_VOCAB_NORM)


def meeting_vocab_imported(post_has: bool, comment_has: bool) -> bool:
    """PURE. The direct test of P65's prediction: a comment IMPORTS meeting
    vocabulary only when the comment uses it and the post itself does not.
    post=Yes, comment=Yes is NOT import -- the post is about meetings, so the
    comment using meeting words is unremarkable and must read as No here."""
    return comment_has and not post_has


# --- P65 test 2: register opener (declarative vs. crediting), a PROXY -------
# THIS IS A STRUCTURAL PROXY, stated once, in full, because the repo's house
# rule is that a heuristic must say what it approximates. P65's actual rule
# is meaning-level: "open by crediting the author's point, then think
# alongside it -- never open by declaring what their post means." Whether a
# sentence CREDITS or DECLARES is a judgment call the verifier makes; this
# function cannot make it. What it CAN check, structurally, is P65's own
# stated shape of the failure: a first sentence with no first-person voice
# (the "I wonder/I'm curious" register P65 requires throughout) and no
# second-person reference to the author (the crediting move itself, "you"/
# "your point"). A first sentence lacking BOTH is flagged True -- read it as
# "structurally consistent with the declarative failure mode," not as "this
# comment fails P65." A sentence that credits using neither pronoun family
# (e.g. naming the author directly, "Sarah's point about...") will be a false
# positive here; a sentence that USES "you" or "I" while still declaring or
# correcting will be a false negative. Both are why Hidden_System_Named and
# Hits_The_Mark stay a human column.
_FIRST_PERSON_RE = re.compile(r"\b(i|i'm|i've|i'll|i'd|my|me)\b", re.IGNORECASE)
_AUTHOR_REF_RE = re.compile(r"\b(you|your|you're|you've|you'll|you'd)\b", re.IGNORECASE)


def opens_declarative(text: str) -> bool:
    """PURE. See the module comment above this function for exactly what this
    approximates and where it can be wrong. Empty/sentence-less text returns
    False (nothing to flag as declarative)."""
    sents = _sentences(text or "")
    if not sents:
        return False
    first = sents[0]
    return not _FIRST_PERSON_RE.search(first) and not _AUTHOR_REF_RE.search(first)


# --- P65 test 3: tentative-marker register ----------------------------------
# The first-person-wondering phrases P65's register rule actually asks for.
# Order here is the order reported in Register_Tentative_Markers, not
# meaningful otherwise.
TENTATIVE_MARKERS = [
    "i wonder", "i'm curious", "made me", "i keep", "makes me wonder",
    "i'm increasingly", "starting to wonder",
]


def tentative_marker_count(text: str) -> tuple[int, list[str]]:
    """PURE. Returns (total occurrence count, matched phrases in
    TENTATIVE_MARKERS order, each listed once regardless of how many times it
    recurred). Substring count, not word-boundary count -- these are all
    multi-word phrases where a substring match is already precise enough that
    a boundary regex would add complexity without changing the result on any
    real comment."""
    norm = (text or "").lower()
    matched = [m for m in TENTATIVE_MARKERS if m in norm]
    total = sum(norm.count(m) for m in TENTATIVE_MARKERS)
    return total, matched


# --- Active rule labels: HAND-MAINTAINED, dated -----------------------------
# This dict is NOT derived from git history or the rubric changelog -- it is
# a hand-maintained snapshot of which rule surfaces are live in the working
# tree AS OF THE DATE BELOW. A stale entry here is worse than none: it would
# attribute a comment to a rule that was no longer in force. Whoever bumps
# RUBRIC_VERSION or edits prompts/generation_system.md's hard-rules block
# owns updating this dict in the same patch -- bump ACTIVE_RULE_LABELS_RUBRIC_
# VERSION and ACTIVE_RULE_LABELS_ASOF and the list itself, together. The stamp
# is now pinned: surface_preflight.check_active_rule_labels() (#359) fails the
# suite when RUBRIC_VERSION advances past ACTIVE_RULE_LABELS_RUBRIC_VERSION
# below, so the exact staleness this dict once suffered (it sat at v1.20 through
# eleven rubric bumps, contradicting the live Rubric_Version every probe row
# also stamps) can no longer ship green. The pin verifies the ATTESTATION is
# current with RUBRIC_VERSION; it cannot verify the list CONTENTS match the
# changelog -- that stays the human refresh this comment describes.
#
# Last hand-verified: 2026-09-03, against rubric v1.36 / RUBRIC_VERSION and
# prompts/generation_system.md as they stand at this commit. Live rule
# surfaces span P62-P70 (below) plus the P73-P105 additions: the value-
# proposition and house-thesis recency budgets, the count-windowed closer
# census, repair's closer-type skip, rule 5 (no dashes / AI-tells /
# antithesis), paraphrase-over-quoting, the VP1 de-seed, the P59 closer-
# family ratchet going advisory, the thematic-monoculture rule, the P104
# three-moves sharpening (closer-anchoring / no-know-it-all / no-projected-
# problem), and the P105 perspective-comment-as-default flip. See
# rubrics/comment_rubric_v1_33.md's changelog rows for the full text each
# phrase below compresses.
ACTIVE_RULE_LABELS_ASOF = "2026-10-05"
# [#359] The rubric version this snapshot was last verified against. Pinned to
# src.core.RUBRIC_VERSION by surface_preflight.check_active_rule_labels(): a
# rubric bump that does not refresh this stamp (and the labels + ASOF above)
# fails the suite. MUST move in lockstep with the list above.
ACTIVE_RULE_LABELS_RUBRIC_VERSION = "v1.48"
ACTIVE_RULE_LABELS = [
    ("P62", "four verifier tests promoted"),
    ("P63", "Derek's family purposes"),
    ("P64", "family-8 obstacle framing"),
    ("P65", "hidden-system principle"),
    ("P65", "register rule"),
    ("P65", "sentence cap+floor REMOVED"),
    ("P66", "families 4/5/6/7 renamed (move, not subject)"),
    ("P66", "verifier v5 -> v6, un-recalibrated"),
    ("P67", "twelve value propositions + ICP selector (choose WHAT before HOW)"),
    ("P67", "THE PURCHASE CHECK (value_prop 0 = perspective comment)"),
    ("P68", "meeting-vocabulary illustration removed from governing principle + families 2/4"),
    ("P69", "twelve value propositions enriched (situation/dynamic/cost, VP1 no longer the thick one)"),
    ("P70", "Hard Rule 3 'model' gains the mirror exception (owner's decision)"),
    ("P70", "mirror exception EVIDENCE-BOUND for every term -- post must use the word"),
    ("P73", "value-proposition recency budget (argument capped, gated)"),
    ("P74", "house-thesis vocabulary budget (one layer beneath the VP label)"),
    ("P75", "verifier sees only its chunk, never claims the whole batch"),
    ("P76", "closer-scaffold census windowed by COUNT, not days"),
    ("P77", "repair skipped on closer-type failures; 0 != undeclared on inherited fields"),
    ("P98", "rule 5: no em/en dashes, named AI-tells, antithesis (Arm B+ stance reframe)"),
    ("P99", "prefer paraphrase over verbatim quoting; mirror-exception seam made explicit"),
    ("P100", "de-seed VP1; 'which-took-vs-which-quietly-reverted' banned as a frame"),
    ("P101", "P59 closer-FAMILY ratchet is ADVISORY -- guide, don't drop (#247)"),
    ("P102", "eliminate THEMATIC closer monoculture -- reach through THIS post's door (#250)"),
    ("P103", "surface-parity: both KNOWN_SURFACE_PROBLEMS gaps closed (no new rule)"),
    ("P104", "three moves both reviewers reject sharpened: closer-anchoring (NEW), no-know-it-all (extend not correct), no-projected-problem (follow the energy) (#366)"),
    ("P105", "perspective comment (value_prop 0) is the DEFAULT, not the fall-back exception -- reach for a VP only when THIS post forces it (#368)"),
    ("P106", "THE PURCHASE CHECK is MECHANICAL and TWO-SIDED: a declared value_prop (1-12) must name a verbatim post span (vp_anchor), verified like the P70 mirror; value_prop 0 (NO PROBLEM PRESENT) must carry a non-empty own-words declaration, never a blank anchor; ungrounded -> regen -> value_prop 0 (#371)"),
    ("P107", "CONTRASTIVE forcing made SPOKEN: a declared value_prop (1-12) must name why the next-most-plausible VPs do NOT hook onto this post (vp_why_not), verified present (non-empty); blank -> regen -> value_prop 0. Softer than vp_anchor (a judgment, not a checkable fact); relevance stays with the #360 judge (#377)"),
    ("P108", "rule 5 bans two more AI-tell phrases: 'I keep chewing on' and 'the question I'd sit with' (prose, stems not literals) (Derek 2026-09-03)"),
    ("P108", "THE THREE MOVES sharpening: an ANCHORED closer can still probe for a gap -- direction test (deepen the author's move, not test whether they accounted for something); anchoring necessary not sufficient (Derek 2026-09-03)"),
    ("P109", "PERSON-FIRST OPENER (sharpens Rule 19 / §3f(2); amended P113): first sentence's subject is the author (you/your -- NOT by first name, P113) or their point, with a specific reaction -- not an analytic verdict on a post fragment; bans the 'The [X] is the part I keep coming back to' opener monoculture as a CONSTRUCTION; you-first only (name-first retired P113 -- the auto-@mention #402 already names the author, so a name opener doubles it); describable, not code-enforced; Derek-gated draft 2026-09-06"),
    ("P110", "P52 Hormozi test REGISTER-SCOPED + milestone SHORT MODE: full five-part test applies to Standard/analytical posts only; a Personal/Milestone (win/announcement) post is EXEMPT from the test -- a short genuine congratulations is a complete comment; do NOT manufacture a problem, tension, or an argument on a win (collided with the no-projected-problem/follow-the-energy rules; bloated Marrero congrats into a lecture). Milestone SHORT MODE = a short genuine congratulations (~45 words or fewer), specific touch welcome but NOT required, no closing question, no stacked mechanism paragraph, no need to argue. P30->P53 content-free guard DROPPED for this register per Brent 2026-09-04 (bare congrats compliant); Derek live-batch read is the gate. Verifier scope DEFERRED (spend-gated). Derek-gated draft 2026-09-04 (#210)"),
    ("P114", "P52 Hormozi test STANCE-RECALIBRATED to affirm-then-extend (finishes P98/P104 for §2e): item 1 start from the author's own strongest point as true (not a rival 'real problem' they missed); item 2 add exactly one genuine layer as an EXTENSION, never a correction / insufficiency verdict / gap-probe (P104.2/P108); item 3 help them think further, close on their own words/goal (P104.1); item 5 open forward, on a win with no problem build on the celebration and default value_prop 0, never import a decline (P104.3); closing line reversed -- affirming the author is REQUIRED not a failure, the failure is adding nothing on top. Test stays five-part; P110 register scope (Standard-only) untouched; subordinate to Hard Rule 19. Removed the gen:14-vs-gen:15 contradiction. Verifier carries a pointer only (no bump). Derek-gated draft 2026-09-07, grounded in Engagement Log L-0195-0202 (#366 evidence)"),
    ("P115", "profession-inclusive 'we/our' is WANTED (only COMPANY-we banned) -- puts the commenter INSIDE the shared problem, the biggest anti-know-it-all lever the Derek/Brent ideals use and the pipeline drops; + closer WHOSE-KNOWLEDGE cut extending P108 (prefer a question drawing on the author's own experience/vision over one asking them to satisfy a criterion the comment introduced). Removes the know-it-all register the ideals lack (Engagement Log L-0195-0202); describable/generator-owned, no code gate; Brent-authorized 2026-09-09"),
    ("P116", "CONCRETE-LAYER test: extend the P60/P106 found-not-fitted noun-swap test from the value proposition and the closing sentence to the AFFIRM-THEN-EXTEND added layer itself ('the part I'd add'). The residual know-it-all in the v1.41/v1.42 corpus was NOT the scaffolding (the ideals use 'the part I'd add' and 'a lot of schools skate past' verbatim) but the layer stating a UNIVERSAL law of leaders/schools/orgs as settled fact ('the read tends to come from those deepest in the role') -- the Derek/Brent rejects call it 'eager to show all we know' / 'steps that seem certain' / 'let me tell you about it'. Fix: the added layer must name something specific to THIS post; if it reads equally well noun-swapped under another author's post it is an abstract generalization -> rewrite concrete-and-tentative or cut. Keep the scaffolding; affirm the author's own answer as true out loud ('more time would help, no question'). Negative illustrations only (P61); describable/generator-owned, no code gate. Grounded in Engagement Log L-0197/L-0199/L-0202 (draft/ideal deltas + Brent's K/M feedback); Brent-authorized 2026-09-13, Derek-gated"),
    ("P117", "ISSUE #186 comment variety: remove positive phrase seeds and the mandatory you/your opener; choose one post-fitting conversational purpose; compare against the last eight accepted comments as negative-only style memory; hard-reject the nine measured fingerprints while broader structure stays generator-owned."),
    ("P118", "fingerprint backstop made to reject what P117 claimed: 'worth sitting with' / 'worth staying with' now hard-fail in ANY sentence position (were closer-start only via P55; queue row 1022 posted mid-sentence), plus 'stands out' in any form (stand/stands/stood/standing out) as the migrated reflective-verdict synonym (Derek 2026-09-25; 8 of 89 posted v1.44 comments). Prose count 'nine' removed; surface_preflight.check_fingerprint_parity pins the code list to rubric rule 5 + generation + repair prompts."),
    ("P119", "VERDICT OPENER detected in code and repaired, never dropped: mechanical_checks.verdict_opener (six first-sentence shapes, 'The...' and 'You...' subjects alike, stated proxy) routes a hard-clean draft through the C1 never-drop fallback -- repair rewrites ONLY the first sentence, later attempts regenerate with the named fix, exhaustion queues it. Kill switch Config verdict_opener_repair_enabled (default TRUE). §3f(2)/generation/repair prompts tightened with real v1.44 negatives; P109's stale 'B4-halt' rationale retired. Shape measured at 72% of v1.44 first sentences (vs ~20% v1.41-v1.43)."),
    ("P120", "code-requested VISIBLE-IMPLEMENTATION closer: generator declares p120_pool on every comment; code rotates over pool posts (1 in 4 get P120, 1 in 2 of those get one of four approved connection sentences, cycled; counters in Config p120_rotation); check_p120 via never-drop repair (question present, exact requested phrase, no unrequested connection language on any comment); 'I'd love to connect'/'hope we can connect' hard fingerprints; P74 thesis-budget exemption (still recorded); named exceptions to Hard Rule 2 and P102; kill switch p120_enabled default TRUE. No example closings in any surface (P61)."),
    ("P121", "four more hard fingerprints, comments AND replies (Derek 2026-10-05): 'quietly', 'cabinet' (cabinet/cabinets), 'what's the read', 'keep turning over' (keep turning it over); 'I keep coming back to' already covered by P117. auto_reply refuses to send a ready reply containing any of the five (REPLY_BANNED_LABELS)."),
]


def active_rule_labels_string() -> str:
    """PURE. Semicolon-joined `"<id> <description>"` list, in the hand-
    maintained order above."""
    return "; ".join(f"{pid} {desc}" for pid, desc in ACTIVE_RULE_LABELS)


# --- Sentence/word statistics -----------------------------------------------
def sentence_stats(text: str) -> dict:
    """PURE. Words = whitespace split of the whole comment (same definition
    check_comment's P36 length rule uses). Sentences/longest/shortest use
    mechanical_checks._sentences, the SAME splitter check_comment's own rules
    are built on, so this probe's counts cannot silently disagree with the
    mechanical check it sits next to."""
    words = (text or "").split()
    sents = _sentences(text or "")
    sent_word_counts = [len(s.split()) for s in sents]
    return {
        "words": len(words),
        "sentences": len(sents),
        "longest": max(sent_word_counts, default=0),
        "shortest": min(sent_word_counts, default=0),
    }


def mech_result_string(text: str, mirrored_terms=None,
                       post_text: str | None = None) -> tuple[bool, str]:
    """Runs the real check_comment() and returns (ok, result_string).
    result_string is "PASS" or "FAIL: <rule>; <rule>...", NEVER a bare
    boolean -- test_stem_ablation.py shipped exactly this defect (kept
    res.ok, discarded res.failures), and the whole point of this column is
    attributing a mechanical failure to the rule that caused it, not just
    recording that one fired. mirrored_terms AND post_text are both passed
    through because production (src/generation.py) passes both -- without
    mirrored_terms a legitimately author-mirrored technical word (P35
    exception) would misattribute a FAIL to a rule the comment did not break;
    without post_text [P70] the probe would honor declarations this pipeline
    no longer honors, and report a PASS production would have failed."""
    res = check_comment(text, mirrored_terms=mirrored_terms, post_text=post_text)
    if res.ok:
        return True, "PASS"
    return False, "FAIL: " + "; ".join(res.failures)


def rubric_for_probe() -> tuple[str, str]:
    """The SAME stripped rubric production embeds (via _rubric_for_model),
    plus its embed note. ONE function so build_system (the generator's system
    prompt) and the [#361] judge score against the IDENTICAL rubric text -- a
    judge reading a second, differently-stripped copy would grade comments
    against a standard the generator never saw, which is the exact provenance
    lie P72 exists to prevent. The RUBRIC_PATH.read_text here is an argument to
    _rubric_for_model, so it satisfies the P72 repo-wide raw-read scan."""
    return _rubric_for_model(RUBRIC_PATH.read_text(encoding="utf-8"))


def build_system() -> str:
    """Working-tree prompt + rubric, single arm, current commit. No baseline
    arm exists in this script -- see the module docstring for why. The
    substitution is asserted, same discipline test_stem_ablation.py's
    build_system() uses, so a renamed '{{RUBRIC}}' placeholder fails loudly
    here instead of silently shipping a comment with no rubric at all."""
    template = GEN_SYSTEM_PATH.read_text(encoding="utf-8")
    # [P72] The SAME stripper production uses, not a second read of the file.
    # A probe that embedded the full rubric while production stripped it would
    # be measuring a prompt nothing ships -- and the whole point of this script
    # is that its rows are traceable to the surfaces that produced them.
    rubric_text, embed_note = rubric_for_probe()
    print(f"  [P72] {embed_note}")
    substituted = template.replace("{{RUBRIC}}", rubric_text)
    if "{{RUBRIC}}" in substituted or len(substituted) <= len(template):
        raise ValueError(
            "build_system: '{{RUBRIC}}' substitution did not happen -- "
            "refusing to send a system prompt with no rubric in it."
        )
    return substituted


# [#358] build_user REMOVED -- the probe now builds the user message through
# src.generation.build_generation_user, the single contract production sends.
# The probe's old local copy had drifted ("the comment" for production's "this
# comment"); centralising it is what makes that drift impossible.


def parse(text: str) -> dict:
    text = _FENCE_RE.sub("", text.strip()).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise
        return json.loads(m.group(0))


def _resolve_sha() -> str:
    r = subprocess.run(["git", "rev-parse", "--short", "HEAD"],
                       capture_output=True, text=True, encoding="utf-8")
    return r.stdout.strip() if r.returncode == 0 else "unknown"


def _verdict_cells(verdict) -> tuple[object, str]:
    """PURE. Returns (Judge_Score, Judge_Rationale) cells for a JudgeVerdict,
    or two blanks for None / an UNDECLARED verdict. A blank is the honest cell
    for a judge that returned nothing usable -- NEVER a 0 or a low number,
    which a reviewer would read as 'the judge scored this poorly' when the
    judge in fact said nothing (JudgeVerdict.declared is the honest gate, the
    same posture resolve_closer_family takes toward an undeclared family)."""
    if verdict is None or not verdict.declared:
        return "", ""
    return verdict.score, verdict.rationale


def build_probe_row(probe_id: int, run_at: str, commit_sha: str, post_row: dict,
                    comment: str, fam_raw: object, vp_raw: object = "undeclared",
                    mirrored_terms=None, verdict=None) -> dict:
    """Assembles ONE Generation_Probe row as a dict KEYED BY COLUMN NAME
    (RESULTS_HEADER's names), not by position. [P68] The row used to be a
    positional list built to RESULTS_HEADER's own order and wired straight
    into sheets.ensure_tab's exact-header contract; that broke the moment a
    human added a `Revised comment` column to the live tab (legitimate --
    Derek and the owner use it) because RESULTS_HEADER stopped being what the
    tab's actual header said, and it had already broken once before that,
    silently, when P67 INSERTED five columns mid-schema instead of appending.
    A dict has no position to get wrong. main() projects this dict onto
    whatever sheets.ensure_columns() reports as the tab's ACTUAL header --
    any column this function does not populate (a human column, or one of
    the three human-judgement columns below) comes back blank in that
    projection rather than shifting a later value into the wrong column.
    vp_raw defaults to "undeclared" rather than None so an existing caller
    that has not been updated to pass it still produces a valid, honestly-
    labeled row instead of silently mis-resolving via resolve_value_prop.
    [#361] verdict is an optional JudgeVerdict (the advisory judge's result,
    a billed call main makes before calling this); it defaults to None so a
    caller that does not judge still produces a valid row with two blank Judge
    cells rather than a fabricated score."""
    fam_declared, fam_name = resolve_closer_family(fam_raw)
    vp_declared, vp_name = resolve_value_prop(vp_raw)
    icp = infer_icp(post_row.get("Author_Headline", ""))
    is_perspective = "Yes" if vp_declared == 0 else "No"
    vp2 = vp2_branch(vp_declared, comment)
    post_text = post_row.get("Post_Text", "") or ""
    mech_ok, mech_str = mech_result_string(comment, mirrored_terms, post_text)
    # [P70] Split the declarations by whether the post backs them up. This is
    # the audit the C7 investigation needed and did not have: an unevidenced
    # declaration is the generator claiming a mirror the post does not
    # support, and it now shows up as its own column rather than as an
    # unexplained mechanical FAIL.
    declared = sorted({str(t).strip() for t in (mirrored_terms or set()) if str(t).strip()})
    evidenced = [t for t in declared if _post_uses(t, post_text)]
    unevidenced = [t for t in declared if t not in evidenced]
    stats = sentence_stats(comment)
    post_meet = has_meeting_language(post_text)
    comment_meet = has_meeting_language(comment)
    imported = meeting_vocab_imported(post_meet, comment_meet)
    declarative = opens_declarative(comment)
    tmarks, tphrases = tentative_marker_count(comment)
    # [#361] The advisory judge's verdict is passed in as DATA (the billed call
    # lives in main, not here) so this row builder stays pure and unit-testable
    # with a canned JudgeVerdict. None / undeclared -> blank cells.
    judge_score, judge_rationale = _verdict_cells(verdict)
    return {
        "Probe_ID": probe_id,
        "Run_At": run_at,
        "Rubric_Version": RUBRIC_VERSION,
        "Commit_SHA": commit_sha,
        "Post_URL": post_row.get("Post_URL", ""),
        "Author_Name": post_row.get("Author_Name", ""),
        "Post_Text": truncate_post_text(post_text),
        "Generated_Comment": comment,
        "Closer_Family_Declared": fam_declared,
        "Closer_Family_Name": fam_name,
        "Value_Prop_Declared": vp_declared,
        "Value_Prop_Name": vp_name,
        "ICP_Inferred": icp,
        "Is_Perspective_Comment": is_perspective,
        "VP2_Branch": vp2,
        "Mech_Result": mech_str,
        "Words": stats["words"],
        "Sentences": stats["sentences"],
        "Longest_Sentence_Words": stats["longest"],
        "Shortest_Sentence_Words": stats["shortest"],
        "Post_Has_Meeting_Language": "Yes" if post_meet else "No",
        "Comment_Has_Meeting_Language": "Yes" if comment_meet else "No",
        "Meeting_Vocab_IMPORTED": "Yes" if imported else "No",
        "Register_Opens_Declarative": "Yes" if declarative else "No",
        "Register_Tentative_Markers": f"{tmarks} ({', '.join(tphrases)})" if tphrases else "0",
        "Mirrored_Terms_Declared": ", ".join(declared) if declared else "none",
        "Mirror_Terms_Evidenced": ", ".join(evidenced) if evidenced else "none",
        "Mirror_Terms_Unevidenced": ", ".join(unevidenced) if unevidenced else "none",
        "Active_Rule_Labels": active_rule_labels_string(),
        # Human-judgement columns: deliberately blank, same posture as
        # test_stem_ablation.py's quality columns. If the live tab ever
        # renames one of these, the dict key below simply stops matching
        # anything in the actual header and that cell is left blank by
        # project_row -- it does not shift any other value.
        "Hidden_System_Named": "",
        "Hits_The_Mark": "",
        "Reviewer_Notes": "",
        # [#361] Advisory judge, blank when undeclared (see _verdict_cells).
        "Judge_Score": judge_score,
        "Judge_Rationale": judge_rationale,
    }


def project_row(row: dict, header: list[str]) -> list:
    """[P68] Projects a by-name probe row onto the tab's ACTUAL header, in
    that header's own order -- never RESULTS_HEADER's order, which may no
    longer match what the live tab says (a human column, a future schema
    change RESULTS_HEADER has not caught up to yet). Any header column this
    probe does not populate -- `Revised comment`, the three human-judgement
    columns above if the human renamed them, or any other column a person
    adds later -- comes back blank rather than pulling in a neighboring
    value. This is what removes the positional coupling that produced the
    'Header mismatch on Generation_Probe' failure on run `30693210475`."""
    return [row.get(col, "") for col in header]


# --- [#361] Judge-vs-human agreement -----------------------------------------
# STATED PROXIES, in full, because the repo rule is that a heuristic says what
# it approximates. The judge returns a 1-5 fit score; the human Hits_The_Mark
# column is a free-text quality call with no enforced vocabulary. To compare
# them at all, BOTH are collapsed to one boolean -- "good" vs "not good" -- and
# the collapse is a proxy on each side:
#   * JUDGE_AGREE_GOOD_MIN: a judge score of 4 or 5 (of 5) reads as "good"; 1-3
#     as "not good". A boundary, not a truth -- moving it moves the agreement
#     number, which is why it is a named constant and printed in the report.
#   * _human_good: only a small affirmative/negative token set maps; a blank,
#     a shrug, or freeform prose is UNMAPPABLE (None) and the row is dropped
#     from the comparison rather than guessed at -- an unmappable label is not
#     a disagreement.
# The whole report is ADVISORY calibration: the machine verdict checked AGAINST
# the human, never a replacement for it. A proxy that looked authoritative here
# would be worse than none, so the report states N, its threshold, and refuses
# to call a rate on a small N (JUDGE_AGREE_MIN_N).
JUDGE_AGREE_GOOD_MIN = 4      # judge score >= this = "good" (of JUDGE_SCORE_MAX)
JUDGE_AGREE_MIN_N = 10        # fewer comparable rows than this is a LOOK, not a rate
_HUMAN_GOOD_TOKENS = {"yes", "y", "true", "1", "hit", "hits", "hits the mark", "good"}
_HUMAN_BAD_TOKENS = {"no", "n", "false", "0", "miss", "misses", "bad"}


def _human_good(value: object) -> object:
    """PURE. Map a human Hits_The_Mark cell to True/False, or None when the
    cell is blank or carries anything outside the recognised token sets. None
    means 'not comparable', never 'disagree' -- see the module-level proxy
    note above."""
    s = str(value or "").strip().lower()
    if s in _HUMAN_GOOD_TOKENS:
        return True
    if s in _HUMAN_BAD_TOKENS:
        return False
    return None


def _judge_good(score: object) -> object:
    """PURE. Map a Judge_Score cell (read back from the sheet as a string, or
    blank) to the same boolean domain via JUDGE_AGREE_GOOD_MIN, or None when it
    is not a declared integer score in [JUDGE_SCORE_MIN, JUDGE_SCORE_MAX]. A
    blank cell (the judge said nothing) is None, not a low score."""
    try:
        v = int(str(score).strip())
    except (TypeError, ValueError):
        return None
    if JUDGE_SCORE_MIN <= v <= JUDGE_SCORE_MAX:
        return v >= JUDGE_AGREE_GOOD_MIN
    return None


def rows_to_records(data_rows: list[list], header: list[str]) -> list[dict]:
    """PURE. Turn raw get_values() DATA rows (header already split off) into
    dicts keyed by `header`. Sheets returns ragged rows -- trailing blank cells
    are omitted -- so a short row reads a missing trailing cell as "" rather
    than raising IndexError, the same ragged-row hazard poster_canary.py
    documents."""
    return [
        {h: (row[i] if i < len(row) else "") for i, h in enumerate(header)}
        for row in data_rows
    ]


def judge_human_agreement(records: list[dict]) -> dict:
    """PURE. Over rows keyed by header name, count how often the judge's
    'good/not good' collapse matches the human's on rows where BOTH are
    mappable. Returns {comparable, agree, rate}. rate is None when comparable
    is 0 -- never a divide-by-zero, never a rate asserted over nothing. This is
    the calibration the judge exists to earn; it gates nothing."""
    comparable = 0
    agree = 0
    for r in records:
        jg = _judge_good(r.get("Judge_Score"))
        hg = _human_good(r.get("Hits_The_Mark"))
        if jg is None or hg is None:
            continue
        comparable += 1
        if jg == hg:
            agree += 1
    rate = (agree / comparable) if comparable else None
    return {"comparable": comparable, "agree": agree, "rate": rate}


def format_agreement(summary: dict) -> str:
    """PURE. The printed JUDGE-vs-HUMAN block for a summary dict. Small-N
    honest: 0 comparable rows says so and asks for human labels; a comparable
    count below JUDGE_AGREE_MIN_N is reported as a LOOK with no rate; only at or
    above the floor is an agreement rate stated. The judge never rescues a
    small N -- the same posture the probe's own N-banner takes."""
    n = summary["comparable"]
    if n == 0:
        return ("  no comparable rows yet -- a row is comparable only when it "
                "carries BOTH a declared Judge_Score and a mapped Hits_The_Mark "
                "(this run's fresh rows have a score but no human label yet). "
                "Fill in Hits_The_Mark on judged rows and re-run.")
    body = (f"  judge agrees with human on {summary['agree']}/{n} comparable "
            f"rows ('good' vs 'not good'; judge score >= {JUDGE_AGREE_GOOD_MIN} "
            f"= good).")
    if n < JUDGE_AGREE_MIN_N:
        return (body + f"\n  N={n} is BELOW {JUDGE_AGREE_MIN_N} -- a LOOK, not a "
                f"calibrated rate. The judge does not rescue a small N.")
    return body + f"\n  agreement rate = {summary['rate']:.0%} over N={n} comparable rows."


def main() -> int:
    n = int(os.environ.get("PROBE_N", N_DEFAULT))
    commit_sha = _resolve_sha()

    print("GENERATION PROBE -- single arm, working tree, live billed calls.")
    print(f"  Reads candidates read-only; writes ONLY to the '{RESULTS_TAB}' tab.")
    print(f"  rubric={RUBRIC_PATH.name} ({RUBRIC_VERSION})  prompt={GEN_SYSTEM_PATH.name}")
    print(f"  commit={commit_sha}  model={MODEL}  posts={n}")
    print(f"  -> {n} generation calls + up to {n} advisory judge calls [#361] "
          f"= up to {2 * n} billed calls (a post with no comment is not judged)")
    print(f"  Active rule labels for this run: {active_rule_labels_string()}")
    print(f"  (hand-maintained as of {ACTIVE_RULE_LABELS_ASOF} -- see ACTIVE_RULE_LABELS "
          f"docstring before trusting this on a later commit)")

    if os.environ.get("PROBE_CONFIRM", "").lower() != "yes":
        print("\nDRY RUN. Nothing called, nothing billed.")
        print("Set PROBE_CONFIRM=yes to run.")
        return 0

    # catch_fm1=True: same reasoning as test_stem_ablation.py -- this is a
    # read-only measurement the operator already authorised spend for, so a
    # same-day FM-1 staleness flag should be reported and stepped over, not
    # allowed to abort the probe.
    workable, funnel = eligible_funnel(catch_fm1=True)
    if funnel.get("fm1_halted"):
        print(f"  NOTE: FM-1 staleness flagged ({funnel.get('fm1_detail', '')}). "
              f"Continuing on fresh rows -- this is a read-only measurement.")
    rows = workable[:n]
    if not rows:
        print(f"\nNo eligible candidates to generate against (funnel: {funnel}). "
              f"Nothing billed.")
        return 4
    print(f"\nPulled {len(rows)} candidate rows read-only (funnel candidates="
          f"{funnel.get('candidates')}).")

    system = build_system()
    # [#361] The SAME embedded rubric the generator got, for the advisory judge
    # -- so the judge scores a comment against the exact standard it was written
    # to, never a second copy.
    rubric_text, _ = rubric_for_probe()
    run_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    probe_rows: list[dict] = []
    judge_declared_count = 0
    judge_scores: collections.Counter = collections.Counter()
    mech_pass = 0
    mech_fail_rules: collections.Counter = collections.Counter()
    imported_count = 0
    declarative_count = 0
    unevidenced_count = 0   # [P70] comments claiming a mirror the post does not support
    mirror_declared_count = 0
    fam_counts: collections.Counter = collections.Counter()
    vp_counts: collections.Counter = collections.Counter()
    perspective_count = 0

    print("\n" + "=" * 78)
    print("THE COMMENTS -- full text, with computed labels, one per post.")
    print("=" * 78)
    for i, row in enumerate(rows, 1):
        try:
            resp = _send(system=system, user=build_generation_user(row), model=MODEL,
                        max_tokens=MAX_TOKENS)
            raw = "".join(b.text for b in resp.content if b.type == "text")
            obj = parse(raw)
            comment = (obj.get("comment") or "").strip()
        except Exception as exc:  # noqa: BLE001 -- one bad draft must not kill the probe
            print(f"\n--- post {i}: CALL FAILED ({type(exc).__name__}: {exc}) ---")
            continue
        if not comment:
            print(f"\n--- post {i}: empty comment, skipped ---")
            continue

        fam_raw = obj.get("closer_move")
        vp_raw = obj.get("value_prop")
        mirrored = set(obj.get("mirrored_terms") or [])
        probe_id = i
        # [#361] Advisory judge -- one billed call, AFTER the comment exists.
        # judge_comment already degrades to UNDECLARED on a malformed reply;
        # this try also catches a send-layer failure (e.g. a network error in
        # the default billed send) so one bad judge call blanks its two cells
        # and never aborts the billed run. Same posture as the generation call
        # above: a single bad draft is data, not a reason to lose the batch.
        try:
            verdict = judge_comment(row, comment, rubric_text)
        except Exception as exc:  # noqa: BLE001 -- one bad judge call must not kill the probe
            print(f"    [#361] judge call FAILED ({type(exc).__name__}: {exc}) "
                  f"-- Judge cells left blank")
            verdict = UNDECLARED
        prow = build_probe_row(probe_id, run_at, commit_sha, row, comment,
                               fam_raw, vp_raw, mirrored, verdict=verdict)
        probe_rows.append(prow)

        fam_declared, fam_name = prow["Closer_Family_Declared"], prow["Closer_Family_Name"]
        vp_declared, vp_name = prow["Value_Prop_Declared"], prow["Value_Prop_Name"]
        icp, is_perspective, vp2 = prow["ICP_Inferred"], prow["Is_Perspective_Comment"], prow["VP2_Branch"]
        mech_str = prow["Mech_Result"]
        post_meet = prow["Post_Has_Meeting_Language"]
        comment_meet = prow["Comment_Has_Meeting_Language"]
        imported = prow["Meeting_Vocab_IMPORTED"]
        declarative = prow["Register_Opens_Declarative"]
        tentative = prow["Register_Tentative_Markers"]

        fam_counts[fam_declared] += 1
        vp_counts[vp_declared] += 1
        if is_perspective == "Yes":
            perspective_count += 1
        if mech_str == "PASS":
            mech_pass += 1
        else:
            for rule in mech_str[len("FAIL: "):].split("; "):
                mech_fail_rules[rule] += 1
        if imported == "Yes":
            imported_count += 1
        if declarative == "Yes":
            declarative_count += 1
        if prow["Mirrored_Terms_Declared"] != "none":
            mirror_declared_count += 1
        if prow["Mirror_Terms_Unevidenced"] != "none":
            unevidenced_count += 1
        judge_score = prow["Judge_Score"]
        if judge_score != "":
            judge_declared_count += 1
            judge_scores[judge_score] += 1

        print(f"\n--- post {i} ({row.get('Author_Name', '')} -- "
              f"{row.get('Post_URL', '')}) ---")
        post_preview = (row.get("Post_Text", "") or "")[:200]
        print(f"  POST: {post_preview}"
              f"{'...' if len(row.get('Post_Text', '') or '') > 200 else ''}")
        print(f"  {comment}")
        print(f"  closer_family: {fam_declared} ({fam_name})")
        print(f"  value_prop: {vp_declared} ({vp_name})  icp_inferred={icp}  "
              f"is_perspective={is_perspective}  vp2_branch={vp2}")
        print(f"  mech: {mech_str}")
        print(f"  words={prow['Words']} sentences={prow['Sentences']} "
              f"longest={prow['Longest_Sentence_Words']} shortest={prow['Shortest_Sentence_Words']}")
        print(f"  post_meeting_language={post_meet}  "
              f"comment_meeting_language={comment_meet}  "
              f"meeting_vocab_IMPORTED={imported}")
        print(f"  register_opens_declarative={declarative}  "
              f"tentative_markers={tentative}")
        # [2026-08-02] These three went to the SHEET at P70 and not to this
        # block, so run 30740311851 could not answer the one prediction they
        # were built to test -- the columns were right and unreadable at the
        # point anyone actually looks. Printed here for the same reason
        # Mech_Result is a string and not a bool: a signal you have to go
        # somewhere else to read is a signal that does not get read.
        print(f"  mirrors declared={prow['Mirrored_Terms_Declared']}  "
              f"EVIDENCED={prow['Mirror_Terms_Evidenced']}  "
              f"UNEVIDENCED={prow['Mirror_Terms_Unevidenced']}")
        # [#361] Advisory judge verdict, printed next to the comment for the
        # same reason Mech_Result is -- a signal you have to open the sheet to
        # read is a signal that does not get read.
        _js = prow["Judge_Score"]
        print(f"  [#361] judge_score={_js if _js != '' else 'UNDECLARED'}"
              + (f"  rationale={prow['Judge_Rationale']}" if prow["Judge_Rationale"] else ""))

    print("\n" + "=" * 78)
    print("SUMMARY")
    print("=" * 78)
    print(f"  comments produced: {len(probe_rows)} of {len(rows)} attempted")
    print(f"  family spread: {dict(sorted(fam_counts.items(), key=str))}")
    print(f"  value_prop spread [P67, reported not gated -- rubric 2f]: "
          f"{dict(sorted(vp_counts.items(), key=str))}")
    print(f"  perspective comments (value_prop 0): {perspective_count} of {len(probe_rows)}")
    print(f"  mechanical: {mech_pass} PASS / {len(probe_rows) - mech_pass} FAIL")
    if mech_fail_rules:
        print("    fail attribution:")
        for rule, cnt in mech_fail_rules.most_common():
            print(f"      {cnt}x  {rule}")
    print(f"  meeting vocab IMPORTED (comment has it, post does not): "
          f"{imported_count} of {len(probe_rows)}")
    print(f"  register opens declaratively (proxy, see opens_declarative "
          f"docstring): {declarative_count} of {len(probe_rows)}")
    # [P70] The mirror exception is evidence-bound. A declaration the post does
    # not support is not a check defect -- the check caught it -- it is the
    # GENERATOR claiming a mirror it cannot back, which is a generation-prompt
    # problem and is what this line exists to surface.
    print(f"  mirror exceptions declared [P70]: {mirror_declared_count} of "
          f"{len(probe_rows)} comments; UNEVIDENCED (post does not use the "
          f"word): {unevidenced_count}")
    # [#361] The judge's own spread this run. NOT an agreement figure -- the
    # calibration against the human comes below, off the read-back tab.
    print(f"  [#361] advisory judge verdicts declared: {judge_declared_count} "
          f"of {len(probe_rows)}; score spread: "
          f"{dict(sorted(judge_scores.items(), key=str))}")

    print("\n" + "-" * 78)
    print(f"N={len(probe_rows)} comment{'s' if len(probe_rows) != 1 else ''} is a "
          f"LOOK, not a measurement. No rate, percentage or trend claim is")
    print("supportable from this batch size -- this is not the Stem_Ablation A/B, ")
    print("there is no baseline arm, and nothing above should be read as a rate.")
    print("-" * 78)

    try:
        # [P68] Self-provisioning, but no longer against a fixed target header.
        # sheets.ensure_columns appends any of RESULTS_HEADER's columns that
        # are missing from the tab's ACTUAL header, at the end, in order --
        # it never compares the actual header to RESULTS_HEADER wholesale the
        # way ensure_tab did, so a human-added column (Derek/the owner's
        # `Revised comment`) is simply never touched, wherever it sits, and a
        # future schema change that appends new columns here needs no manual
        # tab-widening step. Creates the tab with RESULTS_HEADER if it does
        # not exist yet. Every row is then PROJECTED onto this actual header
        # by name (project_row) -- this is what removes the positional
        # coupling that produced the 'Header mismatch on Generation_Probe'
        # failure on run `30693210475`: a probe row no longer assumes its own
        # column order matches the tab's, so it cannot silently shift data
        # under a human's column, or abort against one.
        actual_header = sheets.ensure_columns(RESULTS_TAB, RESULTS_HEADER)
        extra = [c for c in actual_header if c not in RESULTS_HEADER]
        print(f"  '{RESULTS_TAB}' header: {len(actual_header)} columns "
              f"({len(RESULTS_HEADER)} from RESULTS_HEADER"
              + (f", plus {extra} not written by this probe)" if extra else ")"))
        projected_rows = [project_row(prow, actual_header) for prow in probe_rows]
        written = sheets.append_rows(RESULTS_TAB, projected_rows, expected_width=len(actual_header))
        print(f"\nLogged {written} rows to '{RESULTS_TAB}'.")
        print("  Hidden_System_Named, Hits_The_Mark, Reviewer_Notes, and any "
              "other column this probe does not populate are BLANK for the "
              "reviewer to fill in.")
    except Exception as exc:  # noqa: BLE001 -- billed work must survive a sheet failure
        print(f"\nSHEET LOG FAILED ({type(exc).__name__}: {exc}).")
        print("  The results are NOT lost -- the full text is printed above.")

    # [#361] Judge-vs-human agreement, read back from the whole tab. This run's
    # fresh rows carry a Judge_Score but a BLANK Hits_The_Mark (a human fills
    # that in later), so they are NOT yet comparable -- the comparable rows are
    # PRIOR runs a human has since annotated. On the first run after this lands
    # there are zero, and format_agreement says so honestly rather than
    # inventing a rate. This is the calibration the judge exists to earn: the
    # machine verdict checked AGAINST the human, never replacing it. In its own
    # try -- a read-back failure must not undo the billed rows just written.
    print("\n" + "-" * 78)
    print("JUDGE-vs-HUMAN AGREEMENT (advisory calibration, #361)")
    try:
        raw = sheets.get_values(RESULTS_TAB)
        if raw:
            records = rows_to_records(raw[1:], raw[0])
            print(format_agreement(judge_human_agreement(records)))
        else:
            print("  (tab empty -- nothing to calibrate.)")
    except Exception as exc:  # noqa: BLE001 -- report is advisory; never abort on it
        print(f"  agreement read FAILED ({type(exc).__name__}: {exc}) -- "
              f"skipped, no effect on the rows logged above.")
    print("-" * 78)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
