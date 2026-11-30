"""Stage 3: comment generation.

- Eligibility: ACTION in (Engage, Usually Engage), Actioned = FALSE,
  Comment_Status blank/Not_Queued. Suppressed_*, Queued, Approved, Rejected,
  Posted rows never re-enter.
- P46 input hygiene enforced physically: the payload contains ONLY the
  whitelisted fields. F4_Reason and Comment_Suggestion cannot leak.
- FM-1 staleness stays as a tripwire: same-day cycles should never trip it;
  if one does, something upstream broke, so halt rather than skip quietly.
- Mechanical checks run in code BEFORE any comment reaches the verifier.
  Attempt ladder [P56]: generate -> mechanical REPAIR (minimal edit of the
  failing draft) -> full regen, bounded at cfg.regen_max_cycles total retries.
  Drafts that still fail are dropped (rows stay Not_Queued for tomorrow);
  >50% dropped flags B4 in run()'s summary (b4_tripped), AFTER the survivors
  are queued. B4 is REPORT-ONLY [#433]: run() no longer raises on it, so a
  diversity/supply-exhausted batch still hands its clean survivors to Stage
  4/5 -- main.daily alerts and records the breaker but does not abort.
"""
from __future__ import annotations

import json
import re

from datetime import date, timedelta
from pathlib import Path

import anthropic

from . import action_tier
from . import config as config_mod
from . import run_log
from . import sheets
from .claude_api import complete_json
from .config import Config
from .core import (
    BANNED_DASH_RE, CS_EXPIRED, CS_NOT_QUEUED, CS_QUEUED, QUEUE, QUEUE_COLUMNS, QUEUE_TAB,
    RUBRIC_VERSION, SCORED, SCORED_POSTS_COLUMNS, extract_activity_id,
    normalize_url, now_et, parse_date, rows_to_dicts,
)
from .mechanical_checks import (RUN_SHAPE_LABELS, run_shapes,
                                saturated_run_shapes, recent_run_shape_counts,
                                COMMENT_SOFT_MAX_WORDS, check_closer_families,
                                check_closer_novelty, check_comment,
                                check_family_budget, check_opener_novelty,
                                check_run_lengths,
                                check_semantic_novelty, check_thesis_budget,
                                check_value_prop_budget, check_vp_anchor,
                                check_vp_why_not,
                                closer_signature, family_allowance,
                                family_share_report, opener_signature,
                                over_soft_length,
                                rule5_flags, saturated_closers,
                                saturated_openers, slop_flags, verdict_opener,
                                check_p120, P120_CONNECTION_PHRASES, CheckResult,
                                uses_thesis_vocabulary)

RUBRIC_PATH = Path(__file__).parent.parent / "rubrics" / "comment_rubric_v1_48.md"
GEN_SYSTEM_PATH = Path(__file__).parent.parent / "prompts" / "generation_system.md"
REPAIR_SYSTEM_PATH = Path(__file__).parent.parent / "prompts" / "repair_system.md"

# ---- P120: the code-requested "visible implementation" closer -------------
# RATES ARE SET IN CODE (Derek 2026-09-26), never by the model: the generator
# DECLARES whether a post is in the P120 pool (`p120_pool`), and a rotation over
# pool posts requests the move on ~1 in 4 and, of those, adds a connection
# phrase on ~1 in 2, cycling the approved phrases in order. The counters live in
# the Config runtime key `p120_rotation` (read and written by run()), so the
# rates hold across cycles, not just within one batch. The rule is a formula on
# the running counts rather than a modulo.
# A REQUEST SPENDS THE SLOT [2026-11-26]: `used` counts SPENT slots (requested,
# in pool, comment produced), not landings. Before this, a miss left `used`
# behind and the next pool post was asked again, so a model that kept missing
# was asked on EVERY pool post (live 2026-11-25: requested 4 of 4, landed 0).
# A miss is now reported (run summary `missed`), never retried. A DROPPED
# comment spends nothing: no comment was produced, so the slot is still owed.
# BOUNDED BACKLOG [2026-11-26]: the debt is capped at ONE owed slot
# (`_p120_pool_ceiling`). Unbounded, a cell at pool 651 / used 9 (P120 rarely
# landing, or the pool counted while P120 was off) owed ~150 slots, so EVERY
# pool post was requested and the P74 exemption let the same visible-
# implementation template through on 4 of 4 and 6 of 6 posts (runs of
# 2026-11-25, all flagged as wording reuse). A spent slot is followed by
# d/n - 1 skipped pool posts. STATED AS A
# PROXY: pool membership is the generator's judgment and is
# not verifiable; the run summary reports the declared counts.
P120_ROTATION_KEY = "p120_rotation"
P120_POOL_SHARE = (1, 4)        # request on 1 of every 4 pool posts
P120_CONNECTION_SHARE = (1, 2)  # of those, add a connection phrase on 1 of 2


def _p120_pool_ceiling(used: int) -> int:
    """PURE. The largest `pool` count that owes at most ONE P120 slot: at
    this value the next pool post is requested, and any higher value would only
    stack more owed requests behind it (= 4*used + 3 at a 1/4 share)."""
    n, d = P120_POOL_SHARE
    return -(-(used + 1) * d // n) - 1


def load_p120_rotation(raw: dict | None) -> dict:
    """PURE. The rotation counters from the Config runtime cell, or zeros when
    absent/unparseable (a lost counter costs rate accuracy for one cycle, never
    a crash)."""
    base = {"pool": 0, "used": 0, "conn": 0, "phrase": 0}
    try:
        data = json.loads((raw or {}).get(P120_ROTATION_KEY, "") or "{}")
    except (TypeError, ValueError):
        return base
    if not isinstance(data, dict):
        return base
    for k in base:
        try:
            base[k] = max(int(data.get(k, 0)), 0)
        except (TypeError, ValueError):
            pass
    base["pool"] = min(base["pool"], _p120_pool_ceiling(base["used"]))
    return base


def next_p120_request(rot: dict) -> tuple[bool, str | None]:
    """PURE. Whether the NEXT pool post should get the P120 closer, and which
    connection phrase (or None). Evaluated before each generation; it only
    advances when a post is actually declared in the pool, so a due slot waits
    for the next pool post."""
    n, d = P120_POOL_SHARE
    if (rot["used"] + 1) * d > (rot["pool"] + 1) * n:
        return False, None
    cn, cd = P120_CONNECTION_SHARE
    with_conn = (rot["conn"] + 1) * cd <= (rot["used"] + 1) * cn
    phrase = P120_CONNECTION_PHRASES[rot["phrase"] % len(P120_CONNECTION_PHRASES)] if with_conn else None
    return True, phrase


def advance_p120_rotation(rot: dict, in_pool: bool, applied: bool, conn_applied: bool) -> None:
    """Fold one generated comment into the counters, in place. `applied` means
    the slot was SPENT (requested, in pool, comment produced), landed or not."""
    if not in_pool:
        return
    rot["pool"] += 1
    if applied:
        rot["used"] += 1
        if conn_applied:
            rot["conn"] += 1
            rot["phrase"] = (rot["phrase"] + 1) % len(P120_CONNECTION_PHRASES)
    rot["pool"] = min(rot["pool"], _p120_pool_ceiling(rot["used"]))


# ---- P128: code-assigned opening move, rotated across runs ----------------
# ROOT CAUSE [2026-11-27, measured]: each comment is sampled INDEPENDENTLY --
# the generator never sees its siblings' choices except through the style
# memory, and there is no temperature knob on this model. On the last 600
# approved comments a repeated construction inside any 7-comment window
# happened 69.4% of the time against 67.9% with the order SHUFFLED: the
# repeats are what independent draws from a skewed distribution produce, not
# copying. That is why every ban (P122-P127) moved the sameness into a new
# construction instead of removing it: a ban reshapes the distribution, it
# does not coordinate the draws. The fix is coordination: code assigns each
# comment ONE opening move, rotating through the modes OPEN AT THE AUTHOR'S
# ACTUAL POINT already lists, so consecutive comments open differently by
# construction rather than by chance. The cursor lives in the Config runtime
# key `opening_move_rotation` (P120 discipline): live runs yield 1-2 comments,
# so a per-run rotation would restart at the same move every run.
# STATES NO NEW RULE: the seven modes are generation_system.md's own list; the
# clause picks one and points there. Code-only, like P122 -- no surface edit.
# NUDGE, NEVER A GATE: nothing checks the move landed, nothing regenerates, so
# it cannot feed B4. A DROPPED comment spends nothing (the move is still owed).
# STATED AS A PROXY: the move governs only how sentence 1 opens; it
# approximates "consecutive comments are built differently" and knowingly does
# not touch the middle or the closer (the P122 shapes and closer census still
# cover those), and cannot see whether the model actually took the move.
# P61-safe: each description is abstract -- no quoted positive text.
# [P133, 2026-11-28, measured] The P132 held run (QIDs 2787-2791) opened two
# of five comments with a literal "I'd agree" (2788 qualification, 2789
# reaction). Cause: the qualification move said "accepts the author's point"
# and this clause restated REGISTER's "take the author's point as true" right
# beside the first-sentence instruction, so the model voiced the stance as an
# agreement sentence. Both descriptions now say what to build, and the clause
# names REGISTER without restating it and says the stance never shows as an
# agreement sentence (quoted text there is negative only, P61-safe). The
# mechanical_checks run shape "agree_open" reports any recurrence.
OPENING_MOVE_ROTATION_KEY = "opening_move_rotation"
# Ordered so that neighbours differ in kind (statement / question / link /
# first-person doubt / short / caveat / reaction).
OPENING_MOVES: tuple[tuple[str, str], ...] = (
    ("detail", "concrete-detail response: the first sentence takes up one concrete "
               "detail the post gives (a number, a named step, a schedule, a role, a "
               "tool) and says something about how it works or what it would take, "
               "without judging it"),
    ("question", "genuine question: the first sentence IS a question with its own "
                 "grammatical subject (not a subject-dropped 'Curious whether...'), "
                 "about how one specific part of the post works in practice"),
    ("connection", "connection: the first sentence links one specific idea in the post "
                   "to a different setting it touches (another role, another point in "
                   "the school year, another group of staff or students)"),
    ("uncertainty", "uncertainty: the first sentence says, in the first person, what "
                    "you are honestly unsure about in one specific part of the post"),
    ("acknowledgment", "brief acknowledgment: a short first sentence (about 12 words or "
                       "fewer) that plainly acknowledges what the author did or shared; "
                       "the substance starts in sentence two"),
    ("qualification", "respectful qualification: the first sentence names one condition "
                      "or setting where the author's point may play out differently, "
                      "building on the point tentatively, never as a correction and "
                      "never by first announcing that you agree"),
    ("reaction", "direct reaction: the first sentence gives your own plain reaction to "
                 "one specific claim or result, not an 'I like that ...' praise "
                 "sentence, not an 'I agree ...' sentence, and not an assessment of "
                 "a fragment of the post"),
)
OPENING_MOVE_CLAUSE = (
    "\n\nOPENING MOVE FOR THIS COMMENT [P128, code-assigned so consecutive comments "
    "open differently]: {desc}. This is one of the opening modes listed in OPEN AT "
    "THE AUTHOR'S ACTUAL POINT; every other rule still applies (NO VERDICT OPENER, "
    "the opener-structure rules, and REGISTER's stance). REGISTER's stance shows in "
    "what you build on the author's point, never in a sentence that announces "
    "agreement ('I agree', 'I'd agree'). The move is for the first sentence only. If this "
    "is a Personal/Milestone post, the milestone SHORT MODE rule wins: open with the "
    "congratulation and ignore this assignment.")


def load_opening_move_rotation(raw: dict | None) -> dict:
    """PURE. The rotation cursor from the Config runtime cell, or 0 when
    absent/unparseable (a lost cursor costs one cycle's ordering, never a
    crash). Always within range of OPENING_MOVES."""
    base = {"next": 0}
    try:
        data = json.loads((raw or {}).get(OPENING_MOVE_ROTATION_KEY, "") or "{}")
    except (TypeError, ValueError):
        return base
    if not isinstance(data, dict):
        return base
    try:
        base["next"] = max(int(data.get("next", 0)), 0) % len(OPENING_MOVES)
    except (TypeError, ValueError):
        pass
    return base


def next_opening_move(rot: dict) -> tuple[str, str]:
    """PURE. The (label, description) the NEXT generated comment is assigned."""
    return OPENING_MOVES[rot["next"] % len(OPENING_MOVES)]


def advance_opening_move_rotation(rot: dict, produced: bool) -> None:
    """Move the cursor on, in place, only when a comment was produced: a drop
    spends nothing, so the next row gets the same move."""
    if produced:
        rot["next"] = (rot["next"] + 1) % len(OPENING_MOVES)


# ---- P129: code-assigned contribution + ending, rotated across runs -------
# Same root cause and same fix as P128, applied past sentence 1. Measured on
# the P128 live run (2026-11-27, QIDs 2762-2770): openings now rotate, but the
# middles still converge -- an insider guess about what the author or their
# people already see, the same visibility thesis, and every non-milestone
# comment ending on a question. Independent draws again: nothing tells comment
# N what comment N-1 contributed or how it ended. So code assigns each comment
# ONE contribution mode and ONE ending form, rotating.
# STATES NO NEW RULE: the contributions are modes generation_system.md's
# Hormozi part (2) already lists; the two endings are CONVERSATIONAL PURPOSE
# AND VARIETY's "some should ask a question; some should make one observation
# and stop" and A CLOSER IS OPTIONAL. The clause picks and points; code-only.
# ONE CURSOR, two axes: contribution = n % 3, ending = n % 2 (coprime), so the
# cursor runs mod 6 and every pairing appears once per cycle. 3 is coprime
# with P128's 7, so the contribution does not lockstep with the opening move.
# [P132: was 5 contributions mod 10; see the P132 note below.]
# Excluded from the list on purpose: "ask a genuine question" (that is the
# ending axis), "celebrate a real accomplishment" (milestones are SHORT MODE),
# "acknowledge a concrete detail" (P128's opening "detail" move already owns it),
# and [P132] "express uncertainty" / "respectfully qualify" (the P128 opening
# owns those too).
# PRECEDENCE, stated in the clause: SHORT MODE wins outright; a requested P120
# closer wins the ending (it requires a question). The cursor still advances:
# the slot was spent, exactly as a P120 request spends its slot.
# NUDGE, NEVER A GATE (no check, no regen, no B4 exposure); a DROP spends
# nothing. STATED AS A PROXY: it approximates "consecutive comments contribute
# and end differently"; it knowingly does not touch the visibility-thesis share
# (the P74 gate and the VP budget own that) or the "without another meeting"
# wording (mandated by the P120 clause, a Derek call), and cannot see whether
# the model took the assignment.
# P61-safe: abstract descriptions; the only quoted text is negative.
#
# [P132, 2026-11-28, measured] The P131 held run (run 45996521496, 8 comments,
# QIDs 2779-2786) showed the sameness had moved INTO the two rotations' overlap.
# uncertainty and qualification sat in BOTH lists (P128 opening and P129
# contribution), so each kind landed on ~1/7 + 1/5 = 34% of comments, and one
# comment drew uncertainty in both slots (2779). The doubt kinds realize as one
# literal hedge (2779, 2784, 2786: a first-person "unsure / don't know where")
# and the caveat kind as a two-setting contrast picked up again with "that
# second" (2781, 2784, 2786). Same exclusion P129 already made for "detail":
# the P128 opening owns uncertainty and qualification, so they leave this list.
# Three contributions remain: 3 is coprime with the 2 endings (cursor runs mod
# 6) and with P128's 7. connection is still in both lists, so next_middle_move
# takes the comment's opening label and, on a match, gives the NEXT contribution
# instead (pure; the cursor is untouched). PROXY: that skip can hand two
# neighbouring comments the same contribution (~1/7 x 1/3 of slots); their
# openings differ by construction, so this was preferred to a same-kind double.
MIDDLE_MOVE_ROTATION_KEY = "middle_move_rotation"
CONTRIBUTION_MOVES: tuple[tuple[str, str], ...] = (
    ("observation", "one observation of your own about how a specific part of the "
                    "post plays out in practice, grounded in what the post itself "
                    "says, not a hunch or guess about what the author or their "
                    "people already know, see or do"),
    ("connection", "one connection between an idea in the post and a related idea, "
                   "setting or group it touches, saying what the link adds"),
    ("reconsider", "what the post made you reconsider: say plainly which one "
                   "specific point the post changed for you and why it matters in "
                   "the author's setting, without a 'made me think' or 'reminded me' "
                   "bridge. Do not narrate a view you used to hold, or a category you "
                   "had filed the topic under, and then say the post moves, relocates "
                   "or replaces it; make the point itself"),
)
# [P134, 2026-11-28, measured] The P133 held run (QIDs 2792-2797): both comments
# assigned "reconsider" (2792, 2795) told a former belief and then said the post
# relocated it ("I used to hear X as Y ... move it into the room", "I'd mostly
# filed AI under ... moves it to the team table"); 2789 in the P132 run had the
# same frame. Cause: the old wording asked how a point "shifted your thinking",
# which invites a before/after narrative, and every reconsider slot drew the
# same one. The mode is still the Hormozi part (2) "what the post caused you to
# reconsider"; the wording now asks for the point as it stands and carries a
# negative steer off the before-then-moved frame. The run shape
# "belief_relocation" (mechanical_checks) is the report that it did not take.
# [P138, 2026-11-29, measured] The P137 held run (QIDs 2820-2827): all three
# comments assigned "reconsider" (2822, 2825, 2827) echoed the P134 wording
# "now weigh differently ... as it stands now" as "I weigh that trade
# differently now" / "I put more weight on X now". The weigh / now words are
# gone; MIDDLE_MOVE_CLAUSE now says the descriptions are not wording (the P136
# after-focus fix, applied to this axis); run shape "stance_pivot" reports it.
ENDING_FORMS: tuple[tuple[str, str], ...] = (
    ("question", "end on one genuine question tied to the author's own words or "
                 "goal, never a gap they did not raise"),
    ("statement", "end on the contribution itself with NO question: stop once the "
                  "point lands"),
)
# [P142, 2026-11-29, measured] The P141 held run (QIDs 2850-2856): family 0
# (ends without a closer) reached 3 of 7 against an allowance of 2, and all
# three family-0 comments (2850, 2852, 2854) had been
# assigned the statement ending above; 3 of the 4 statement-ending comments
# declared family 0. "NO question: stop once the point lands" together with A
# CLOSER IS OPTIONAL reads as family 0, and the statement ending comes up on
# about half the comments (more since P136), above the 40% family allowance, so
# the slot and the P59 FULL-families clause pulled in opposite directions. When
# family 0 is in that clause's full list, the statement ending is given this
# text instead: still no question, but the last sentence does one listed
# family's job. The CLOSERS guidance on which family to prefer (3 SPARINGLY)
# still applies; it is pointed at, not restated.
# PROXY: "family 0 is full" is check_family_budget at the clause allowance, the
# same set the FULL-families clause names; it knowingly misses a run that
# would only overrun after a later drop shrinks the batch past P140's one drop
# of slack. P61-safe: no closing wording, only which kinds are off the table.
STATEMENT_ENDING_FAMILY0_FULL = (
    "end on the contribution itself with NO question, and let the last sentence "
    "do the job of one closing family from CLOSERS that is not listed as full "
    "above (the CLOSERS guidance on which family to prefer still applies): family "
    "0, ending without a closer, is full this run, so stopping once the point "
    "lands with no closing move is not available for this comment")
# ---- P133: code-assigned "after focus", a third axis on the P129 cursor ----
# [2026-11-28, measured] The P132 held run (QIDs 2787-2791): three of five
# comments made the same move past the post, that the work keeps going once
# the event, cycle or person is gone (2788 "after its compliance officer
# retires", 2789 "after any single co-planning cycle ends", 2790 "once the
# convening is behind them"). Cause: every surface defines the angle as "the
# after" the author's point leads to (rubric 2a, the governing principle, seven
# of eight closer families), and nothing per comment varies WHICH after, so
# independent draws land on the modal one, persistence. The thesis itself is
# wanted (P51) and the surfaces are Derek's voice, so they are untouched; code
# assigns each comment ONE kind of after, rotating.
# STATES NO NEW RULE: it picks which after the existing angle points at, and
# only IF the comment points past the post at all.
# ONE CURSOR, three axes: contribution n % 3, ending n % 2, focus n % 5. All
# pairwise coprime, so the cursor runs mod 30 and every triple appears once
# per cycle; 5 is also coprime with P128's 7. Stored cursors 0-5 stay valid.
# The non-durability foci carry an explicit negative steer off the persistence
# frame, because naming a different after alone left the modal one available.
# Wording avoids the P74 thesis vocabulary on purpose (that budget is a HARD
# gate). NUDGE, NEVER A GATE; a drop spends nothing (it shares the P129 cursor).
# PROXY: approximates "consecutive comments do not all make the same after
# move"; it cannot see whether the model took the focus, and the run shape
# "persistence_after_end" (mechanical_checks) is the report that it did not.
# P61-safe: abstract descriptions; the only quoted text is negative.
# [P134, 2026-11-28, measured] The P133 held run (QIDs 2792-2797): both comments
# assigned "near" (2792, 2797; the cursor puts them five apart) said "in the
# first weeks". Cause: the near description itself was time phrasing ("the first
# ordinary days ... before anything has had time to settle"). Reworded to a
# routine moment with no time words; a test pins that first / days / weeks /
# settle stay out of it.
# [P135, 2026-11-28, measured] The P134 held run (QIDs 2798-2804): three of seven
# comments named their audience by its absence, close to the spread description's
# own words (2798 "people who weren't there", 2801 "teachers who weren't part of
# it", 2803 "who never got on a call with you"). Cause: the description itself
# was that relative clause ("the people who were not part of it"), and a
# description gets reused as text. Reworded to how word travels and the form it
# arrives in, with no absence clause; spread also carries a negative steer off
# naming people by their absence. A test pins that "not part of" / "were not" /
# "weren't" stay out of the description. The run shape "absent_audience"
# (mechanical_checks) is the report that it did not take.
# [P136, 2026-11-29, measured] The P135 held run (QIDs 2805-2811): the same
# mechanism on other foci. 2805 (cost) said "time and effort", 2810 (cost) said
# "carries" and "carrying", 2808 (spread) said "travel". Rewording one
# description at a time (P134, P135) only moves the echo to the next one, so the
# clause now says, for every focus, that the description names a kind of after
# and is not wording to reuse. NEGATIVE, no quoted text (P61), no P74 thesis
# words. REPORT: focus_echo() below counts description words that reach the
# comment (Run_Log "P136 FOCUS ECHO"); never a gate.
# [P146, 2026-11-29, measured] The P145 held run (QIDs 2876-2883): both spread
# comments (2878, 2883) still built the same frame, a version that travels and
# the shape it is in by the time it reaches people, with a loss along the way.
# The P136 "do not reuse the words" clause did not stop it because the FRAME was
# the description: travel plus arrival form. Reworded to who picks it up and
# what they do with it, with no travel or arrival wording; the spread steer also
# rules out contrasting the passed-along version with what drops out on the way.
# A test pins that travels / by the time it reaches / form it is in stay out.
# [P151, 2026-11-30, measured] The P150 held run (QIDs 2904-2911) echoed its own
# focus twice: 2905 (cost) said "carry" and 2907 (near) said "ordinary". The
# carry family was in 32 of the 176 held-run comments, fed by the cost wording
# "the people who carry it" on top of the rubric's own carries-forward line.
# Near's "ordinary moment in the regular routine" put ordinary / regular /
# routine in the same comments. Same move as P134 / P146: reword the two
# descriptions, retire the old stems with the old words, and pin that the old
# words stay out of every description. The rubric is a surface and is not
# touched here.
AFTER_FOCI: tuple[tuple[str, str], ...] = (
    ("near", "a single moment inside the work of the people who do it, rather "
             "than a span of time counted from when it starts"),
    ("spread", "who picks it up next and what they do with it in their own work"),
    ("students", "what it changes for the students or the people the work is for"),
    ("cost", "what it demands of the people doing it, in time or effort"),
    ("durability", "whether it holds once the event, cycle or person behind it "
                   "is gone"),
)
AFTER_FOCUS_CLAUSE = (
    "\n\nAFTER FOCUS FOR THIS COMMENT [P133, code-assigned so consecutive comments "
    "do not all point at the same thing past the post]: IF this comment points past "
    "the post toward what follows from the author's point, point at {desc}. That "
    "description names a kind of after, not wording for the comment: put it in the "
    "post's own terms and do not reuse the description's words.{steer} "
    "This picks which after, it adds no requirement to point past the post at all, "
    "and every other rule still applies. If this is a Personal/Milestone post, the "
    "milestone SHORT MODE rule wins: ignore this assignment.")
AFTER_FOCUS_STEER = (
    " Do not make the point that the work lasts or keeps going once the event, "
    "cycle or person is gone; other comments are assigned that.")
# [P135] Spread only: the absence clause was the spread description's own
# phrasing, so this slot is steered off it. NEGATIVE, no quoted text (P61).
AFTER_FOCUS_SPREAD_STEER = (
    " Name the people it reaches by who they are or what they do, never by the "
    "fact that they were absent, left out or never joined. Do not contrast the "
    "version that gets passed along with what drops out of it on the way.")
# [P136] Description words that, found in a comment, show it echoed its
# assigned focus. Each entry is (stem as it appears in the description, regex).
# PROXY, REPORT-ONLY: approximates "the comment copied the focus wording". It
# knowingly misses synonyms and paraphrase ("hours" for time, "passes on" for
# travels), and misfires when the post itself uses the word (a post about a
# routine, a post that says "effort"). A test pins that every stem is in its
# description, so this list cannot drift from AFTER_FOCI unseen.
AFTER_FOCUS_ECHO: dict[str, tuple[tuple[str, str], ...]] = {
    # [P151] Near and cost stems follow the reworded descriptions.
    "near": (("single moment", r"\bsingle moments?\b"), ("span", r"\bspans?\b")),
    # [P146] Stems follow the reworded description.
    "spread": (("picks it up", r"\bpick(?:s|ed|ing)? (?:it|them|that) up\b"),
               ("what they do with it", r"\bwhat (?:they|she|he) (?:do|does|did) with it\b"),
               ("their own work", r"\btheir own work\b")),
    "students": (("the people the work is for", r"\bthe people the work is for\b"),
                 ("changes for the students", r"\bchanges? for (?:the )?students\b")),
    "cost": (("demands of", r"\bdemand(?:s|ed|ing)? of\b"), ("effort", r"\befforts?\b")),
    "durability": (("holds once", r"\bholds? (?:up )?once\b"),
                   ("is gone", r"\b(?:is|are|was) gone\b"),
                   ("behind it", r"\bbehind it\b")),
}


def focus_echo(text: str, label: str | None) -> list[str]:
    """PURE. [P136] The AFTER_FOCUS_ECHO stems of focus `label` found in `text`,
    in list order; empty for no text, no label or an unknown label."""
    if not text or not label:
        return []
    return [stem for stem, rx in AFTER_FOCUS_ECHO.get(label, ())
            if re.search(rx, text, re.I)]


MIDDLE_MOVE_CYCLE = len(CONTRIBUTION_MOVES) * len(ENDING_FORMS) * len(AFTER_FOCI)
MIDDLE_MOVE_CLAUSE = (
    "\n\nCONTRIBUTION AND ENDING FOR THIS COMMENT [P129, code-assigned so "
    "consecutive comments are built differently]: the contribution is {contrib}; "
    "the ending: {ending}. Those descriptions name a kind of move, not wording for "
    "the comment: put the move in the post's own terms and do not reuse their "
    "words. The contribution is one of the modes listed in part (2) "
    "of the Hormozi test, and the ending follows CONVERSATIONAL PURPOSE AND VARIETY "
    "and A CLOSER IS OPTIONAL; every other rule still applies. If a P120 closer is "
    "requested below and this post is in the P120 pool, the P120 closer wins for "
    "the ending. If this is a Personal/Milestone post, the milestone SHORT MODE "
    "rule wins: ignore this assignment.")


def load_middle_move_rotation(raw: dict | None) -> dict:
    """PURE. The P129 cursor from the Config runtime cell, or 0 when
    absent/unparseable. Always within range of MIDDLE_MOVE_CYCLE."""
    base = {"next": 0}
    try:
        data = json.loads((raw or {}).get(MIDDLE_MOVE_ROTATION_KEY, "") or "{}")
    except (TypeError, ValueError):
        return base
    if not isinstance(data, dict):
        return base
    try:
        base["next"] = max(int(data.get("next", 0)), 0) % MIDDLE_MOVE_CYCLE
    except (TypeError, ValueError):
        pass
    return base


def next_middle_move(rot: dict, opening_label: str | None = None
                     ) -> tuple[tuple[str, str], tuple[str, str]]:
    """PURE. The (contribution, ending) the NEXT generated comment is assigned.
    [P132] When the comment's P128 opening move has the same label as the
    contribution, the next contribution is given instead, so one comment never
    gets the same kind twice. The cursor is not touched.
    [P136, measured: held run QID 2805 opened on a question and closed on one]
    A question opening is given the statement ending instead of a question
    ending, the same skip for the ending slot. A requested P120 closer still
    wins the ending (MIDDLE_MOVE_CLAUSE says so)."""
    n = rot["next"]
    k = n % len(CONTRIBUTION_MOVES)
    if opening_label is not None and CONTRIBUTION_MOVES[k][0] == opening_label:
        k = (k + 1) % len(CONTRIBUTION_MOVES)
    ending = ENDING_FORMS[n % len(ENDING_FORMS)]
    if opening_label == "question" and ending[0] == "question":
        ending = next(e for e in ENDING_FORMS if e[0] == "statement")
    return (CONTRIBUTION_MOVES[k], ending)


def next_after_focus(rot: dict) -> tuple[str, str]:
    """PURE. [P133] The (label, description) after focus the NEXT generated
    comment is assigned, from the shared P129 cursor. The cursor is not touched."""
    return AFTER_FOCI[rot["next"] % len(AFTER_FOCI)]


# [P137, 2026-11-29] 4 of 8 comments in the P136 held run (2812, 2813, 2814,
# 2819, foci near / spread / students) invented one member of a group in a
# made-up moment and guessed what they might do. It followed the foci, not one
# opening or middle move, so the steer goes on EVERY focus (the P134-P136
# lesson: one focus at a time only moves the habit). Negative, no quotes (P61),
# no thesis words. Report half: run shape role_vignette (mechanical_checks).
AFTER_FOCUS_SCENE_STEER = (
    " Do not build the point on one imagined member of a group placed in a "
    "made-up moment and guess what that person might or could do; stay with the "
    "people and details the post itself gives.")

# [P149] The dash-repair fix text. It used to offer parentheses as a dash
# replacement; it now asks for a period or comma and says not to make a
# parenthetical (negative, no quotes).
DASH_REPAIR_FIX = ("replace the em dash or en dash with a period or comma, and do "
                   "not turn the aside into a parenthetical (rule 5 -- no em/en "
                   "dashes)")

# [P149, 2026-11-29] 4 of 7 comments in the P148 held run (2897, 2898, 2900,
# 2903) set an example or aside inside parentheses mid-sentence, a device at
# 1 of 213 in approved production. Like P137 it is not tied to one focus, so
# the steer goes on EVERY focus. Negative, no quotes (P61), no thesis words.
# Report half: run shape paren_aside (mechanical_checks).
AFTER_FOCUS_PAREN_STEER = (
    " Do not set an example or aside inside parentheses in the middle of a "
    "sentence; if the detail matters, give it a sentence of its own.")


# [P156, 2026-11-30, measured] 5 of 8 comments in the P155 held run
# 46376911616 (2943, 2945, 2946, 2947, 2948; foci spread, cost, durability,
# near, spread) made the same move: what one group learns or builds gets passed
# on to another group or carried into another setting. The verifier flagged it.
# That move IS the spread focus, so spread keeps it; the other four foci are
# steered off it, the way AFTER_FOCUS_STEER steers off durability's point.
# Negative, no quotes (P61), names no setting (P68), no thesis words.
# Report half: run shape carry_into (mechanical_checks).
AFTER_FOCUS_TRANSFER_STEER = (
    " Do not make the point that what one group learns or builds gets handed on "
    "to another group or carried into another setting; another comment is "
    "assigned that.")

# [P157, 2026-11-30, measured] 4 of 6 comments in the P156 held run
# 46382356668 (2951, 2952, 2953, 2956; four different foci) set the people
# doing the work against a written record of it and said they know first. The
# verifier flagged it. It is not tied to one focus, so like P137 and P149 the
# steer goes on EVERY focus. Negative, no quotes (P61), names no record type
# (P68: no document, plan or survey words to import), no thesis words.
# Report half: run shape before_the_record (mechanical_checks).
AFTER_FOCUS_RECORD_STEER = (
    " Do not make the point that the people doing the work know something "
    "before, or better than, any written record or measure of it.")


def after_focus_clause(focus: tuple[str, str] | None) -> str:
    """PURE. [P133] The prompt clause for one focus; empty when none assigned.
    Every focus except durability carries the negative steer off persistence.
    [P156] Every focus except spread carries the negative steer off handing the
    work on to another group or setting (that move is spread's own point).
    [P157] Every focus carries the negative steer off the people doing the work
    knowing before, or better than, a written record of it."""
    if not focus:
        return ""
    steer = "" if focus[0] == "durability" else AFTER_FOCUS_STEER
    if focus[0] == "spread":
        steer += AFTER_FOCUS_SPREAD_STEER
    else:
        steer += AFTER_FOCUS_TRANSFER_STEER
    steer += AFTER_FOCUS_RECORD_STEER
    steer += AFTER_FOCUS_SCENE_STEER + AFTER_FOCUS_PAREN_STEER
    return AFTER_FOCUS_CLAUSE.format(desc=focus[1], steer=steer)


def advance_middle_move_rotation(rot: dict, produced: bool) -> None:
    """Move the cursor on, in place, only when a comment was produced."""
    if produced:
        rot["next"] = (rot["next"] + 1) % MIDDLE_MOVE_CYCLE


P120_REQUEST_CLAUSE = (
    "\n\nP120 REQUESTED for this comment [code-selected; see the P120 rule]. "
    "First decide whether THIS post is in the P120 pool and declare it as p120_pool. "
    "If it is NOT in the pool, ignore this request, write your normal closer, and "
    "declare p120_pool false. If it IS: close with (1) a statement of your own "
    "interest in how the work stays visible between sessions or connected across "
    "buildings without another meeting -- naming BOTH groups when the post features "
    "more than one -- then (2) one genuine curiosity question.{conn} Word it freshly "
    "for this post; do not name HuddleUp and do not pitch.")
P120_CONN_CLAUSE = (" Then (3) end with this exact sentence, verbatim: \"{phrase}\"")
P120_NO_CONN_CLAUSE = (" Do NOT add any connection or follow-up sentence.")
# [P152, 2026-11-30, measured] The P151 held run's 2914 wrote "I'm interested in
# how ..." for the statement of interest and then ended on the code-chosen
# "I'd be interested in finding out how you're approaching it." -- the same word
# twice in the last three sentences, which the verifier named. The clause asks
# for a statement of "interest", so the word is primed; two of the four approved
# phrases use "interested". When the chosen phrase does, this steer follows it.
# Negative and quote-free (P61). Proxy: it keys on the word "interested" in the
# phrase only; the "love" phrases can collide the same way, unmeasured, so no
# steer for them.
P120_INTERESTED_STEER = (" That sentence already uses the word interested, so the first "
                         "part of this closer must not use the words interested or "
                         "interest; say it another way.")


def p120_conn_clause(phrase: str | None) -> str:
    """PURE [P152]: the connection part of the P120 request for this comment."""
    if not phrase:
        return P120_NO_CONN_CLAUSE
    out = P120_CONN_CLAUSE.format(phrase=phrase)
    if "interested" in phrase.lower():
        out += P120_INTERESTED_STEER
    return out
P120_FIX = ("fix the P120 closer: {fails}. Keep the rest of the comment unchanged")


# [P119] The named fix the ladder hands the repair pass (and, if repair cannot
# clear it, the next full regen as feedback) when verdict_opener() fires on a
# hard-clean draft. Mirrors the rule in rubric §3f(2) and repair_system.md's
# permitted verdict-opener repair; it names the FIRST SENTENCE ONLY so the
# minimal edit cannot wander into the closer or the argument.
VERDICT_OPENER_FIX = (
    "rewrite ONLY the first sentence: it opens with a verdict about a fragment of "
    "the post (shape: {shape}) -- e.g. '[X] is the part/one/line...', '[X] is what "
    "makes...', '[X] is a sharp/clean way to...', '...stays with me', with a 'The...' "
    "or 'You...' subject alike. Open instead by responding directly to one concrete "
    "detail of THIS post (a reaction, a question, a connection, or an "
    "acknowledgment) without judging which part of the post matters; leave every "
    "other sentence unchanged")
# [#319] Stance-critique pass -- enforcement prompt for P104/#366 (no projected
# problem/goal; no reflexive gap-probing closer). Like repair_system.md it
# OPERATIONALIZES rules canonical in generation_system.md (spelling out the
# detection cues -- the projection shapes, the P108 direction test, the P115
# whose-knowledge test) rather than merely citing them, so -- as for
# repair_system.md -- prose-content parity is NOT mechanically enforced and must
# be kept faithful to the canonical wording by hand.
# surface_preflight.check_stance_critique_surface pins ANCHOR parity only
# (P104/#366, P108, P115 present on both sides + the canonical-home citation),
# which catches a renamed/removed rule, not a reworded cue. Consumed only by
# _stance_pass, gated by cfg.stance_critique_enabled (default OFF).
STANCE_CRITIQUE_SYSTEM_PATH = Path(__file__).parent.parent / "prompts" / "stance_critique_system.md"

P46_WHITELIST = [
    "Post_Text", "Author_Name", "Author_Headline", "Post_Date", "Post_URL",
    "Total_Score", "ACTION", "Engage_Before",
    # [B/T1 #397] Qualification_Type is the V2 qualification path DERIVED in code
    # (action_tier.v2_tier), so it is safe to show the generator -- unlike the
    # factor scores or F4_Reason, it is not a lever the model can talk itself
    # past. Exposed here so T2 (#398) can key a gen-only warmer-tone clause on
    # "Priority Watchlist" (a near-miss rescued row). INERT until then: no
    # surface references the field yet, so the model sees one extra labelled line
    # it has no instruction about. Blank on every V1 row (the column exists in
    # SCORED_POSTS_COLUMNS for all rows), so _payload's row[k] never KeyErrors.
    "Qualification_Type",
]

# [P72] The rubric embed carried its own changelog to the model. MEASURED at
# v1.19: 202,958 chars, of which 111,309 (55%) were patch-log rows -- why rules
# changed, what was rejected, what was measured. Provenance for humans, read by
# the generator on every call as ~28k tokens of the ~55.6k it received.
#
# This is the mechanism P62 already diagnosed at ~42% and named as how the
# sentence cap "stayed buried in the ~400-line rubric embed, where instruction
# dilution loses it." P62's fix -- promoting rules into the salient hard-rules
# block -- worked, which is the evidence that salience changes behaviour.
#
# MARKERS, NOT A REGEX. Stripping by `^\| v1\.` would make the file's table
# formatting a contract, and a regex applied to a whole file matches the first
# occurrence anywhere rather than the one you meant -- a bug this repo hit
# twice on 2026-08-01 alone. The rubric declares its own boundary instead.
RUBRIC_SKIP_START = "<!-- MODEL-SKIP-START"
RUBRIC_SKIP_END = "<!-- MODEL-SKIP-END -->"

# The stripped text must still contain these. They are the sections the four-
# surface parity checks read and the ones a comment cannot be written without;
# if a marker is ever placed so that one of them falls inside the skipped
# region, that is a catastrophic silent failure -- the generator would run on a
# rubric missing its hard rules with every test green.
RUBRIC_REQUIRED_AFTER_STRIP = (
    "HARD RULES", "STEP 4", "STEP 3 — WRITE THE COMMENT", "Plain register",
)


def _rubric_for_model(text: str) -> tuple[str, str]:
    """PURE. Returns (text_to_embed, note). Drops one MODEL-SKIP region.

    FAILS OPEN, and that direction is the whole safety design: any malformed
    marker state -- absent, unbalanced, reversed, or a strip that would remove
    a required section -- returns the ORIGINAL text untouched, with a note
    saying why. Sending the model too much is wasteful. Sending it a rubric
    silently missing its hard rules because someone deleted an HTML comment is
    the failure that ships bad comments while every check stays green. There is
    no configuration that makes this strip harder; there is only the marked
    region or the whole file."""
    i, j = text.find(RUBRIC_SKIP_START), text.find(RUBRIC_SKIP_END)
    if i == -1 or j == -1:
        return text, "embed: markers absent, sending whole rubric"
    if j < i:
        return text, "embed: markers REVERSED, sending whole rubric"
    if text.count(RUBRIC_SKIP_START) > 1 or text.count(RUBRIC_SKIP_END) > 1:
        return text, "embed: markers duplicated, sending whole rubric"
    stripped = text[:i] + text[j + len(RUBRIC_SKIP_END):]
    missing = [s for s in RUBRIC_REQUIRED_AFTER_STRIP if s not in stripped]
    if missing:
        return text, f"embed: strip would remove {missing}, sending whole rubric"
    saved = len(text) - len(stripped)
    return stripped, (f"embed: provenance stripped, {saved:,} of {len(text):,} chars "
                      f"({100 * saved // len(text)}%) not sent")


def order_eligible(rows: list[dict]) -> list[dict]:
    """PURE. The generation eligible-pool ordering: WATCHLIST-FIRST, then
    Total_Score descending. A row whose Discovery_Source is a watchlist source
    (action_tier.is_watchlist_source -- Profile Watchlist OR Watchlist Cluster)
    sorts ahead of EVERY keyword-lane row, so under a binding generation `limit`
    the watchlist rows are taken first (T5).

    This is the DELIBERATE, Derek-approved override of the pipeline's "sourcing,
    never priority" principle (see action_tier). The principle stays literally
    true where it is stated -- qualification carries no sort consequence; the
    priority lives ONLY here, in generation's ordering, a different locus. There
    is NO cap: watchlist eligible supply is naturally tiny (~1-2/day), so
    watchlist-first self-limits, and on a rare spike letting the watchlist take a
    bigger share is the intended prioritization -- displaced keyword rows stay
    Not_Queued and recover next run within the Engage_Before window. Spec:
    docs/spec_t5_watchlist_priority.md.

    Total_Score is NOT touched -- the secondary key is the exact raw-descending
    sort read_eligible always used, applied WITHIN each group (its MIXED-SCALE
    #292/#296 note still holds there)."""
    return sorted(rows, key=lambda r: (
        0 if action_tier.is_watchlist_source(r.get("Discovery_Source", "")) else 1,
        -int(float(r.get("Total_Score") or 0)),
    ))


def read_eligible() -> list[dict]:
    values = sheets.get_values(SCORED.all())
    rows = rows_to_dicts(values, SCORED_POSTS_COLUMNS)
    eligible = [
        dict(r, _sheet_row=i + 2)
        for i, r in enumerate(rows)
        if action_tier.is_eligible(r["ACTION"])
        and str(r["Actioned"]).strip().upper() != "TRUE"
        and r["Comment_Status"].strip() in ("", CS_NOT_QUEUED)
    ]
    # MIXED-SCALE SORT BIAS, DEFERRED [#292/#296]. Total_Score carries V1 Core on
    # a /80 scale and V2 Core on a /100 scale (the reused field -- see
    # scoring.assemble_row). This sort is raw-descending, so once V2-armed rows
    # enter this pool they systematically outrank V1 /80 rows regardless of true
    # relative quality: a mediocre V2 60/100 sorts above a strong V1 55/80. This
    # is a KNOWN deferred issue for cross-arm posting order, NOT an accident --
    # phase 2 owns it, and the cheap fix when it matters is to normalize
    # (Total_Score / max_for_version) before comparing. It is harmless during the
    # trial while the two arms are read/measured by Scoring_Rubric_Version rather
    # than raced against each other for a single posting slot.
    # WATCHLIST-FIRST ORDERING (T5) -- see order_eligible. The raw Total_Score
    # descending sort read_eligible always used is now the SECONDARY key, applied
    # within each of the two groups; the primary key puts watchlist rows first.
    return order_eligible(eligible)


FM1_MIN_FRESH = 4  # below this many fresh rows, the ratio is noise, not signal


def staleness_filter(rows: list[dict]) -> tuple[list[dict], int]:
    """Skip rows past (or missing) Engage_Before; judge the FM-1 tripwire on
    THIS CYCLE'S FRESHLY-SCRAPED rows only. [RECALIBRATED 2026-07-22]

    The original check measured expired/total over ALL eligible rows. But
    read_eligible() returns the accumulated Not_Queued backlog, which ages
    naturally -- and when generation fails for a few cycles, backlog aging
    alone pushed the ratio past 50% and halted every subsequent cycle (the
    2026-07-19..21 doom loop: generation fails -> rows stay Not_Queued ->
    they age out -> FM-1 -> generation fails again). Backlog aging is not an
    upstream timing break; conflating them is what kept the pipeline down.

    Partition by Scrape_Date (fresh = scraped within 1 day, tolerance for
    cron/timezone edges; unparseable Scrape_Date = backlog, never an alarm):
      fresh   + in-window -> workable
      fresh   + expired   -> counts toward FM-1 (today's scrape produced
                             already-expired rows: the real timing signal)
      backlog + in-window -> workable (legitimately still commentable)
      backlog + expired   -> dropped quietly (dead backlog, not an alarm)

    FM-1 fires when fresh-expired / fresh-total > 0.5 with at least
    FM1_MIN_FRESH fresh rows. The one sub-case this no longer detects --
    "the scrape did not run at all" -- cannot reach this code in a daily
    cycle: Stage 1 raising already fails the run before generation starts.

    Null/blank Engage_Before still counts as expired/unknown (Patch 50:
    missing POST_DATE means eligibility cannot be confirmed -- treated as
    not-yet-eligible, never always-eligible).

    Returns (workable, dropped_rows) -- the dropped ROWS, not a count, so
    run() can mark them CS_EXPIRED (#2B) and they leave the eligible pool
    instead of being re-read and re-dropped every cycle forever."""
    today = date.today()
    fresh_cutoff = today - timedelta(days=1)
    inside: list[dict] = []
    dropped: list[dict] = []
    fresh_total = fresh_expired = 0
    for r in rows:
        scraped = parse_date(r.get("Scrape_Date", ""))
        is_fresh = scraped is not None and scraped >= fresh_cutoff
        eb = parse_date(r["Engage_Before"])
        is_expired = eb is None or eb < today
        if is_fresh:
            fresh_total += 1
            if is_expired:
                fresh_expired += 1
        if is_expired:
            dropped.append(r)
        else:
            inside.append(r)
    if fresh_total >= FM1_MIN_FRESH and fresh_expired / fresh_total > 0.5:
        raise RuntimeError(
            f"FM-1 batch-staleness halt: {fresh_expired} of {fresh_total} freshly "
            "scraped candidates past Engage_Before or missing POST_DATE in a "
            "same-day cycle. Upstream timing is broken."
        )
    return inside, dropped


def _inflight_keys(queue_rows: list[dict]) -> set[str]:
    """PURE: resolver keys of posts that already have an UNDECIDED queue row --
    a comment is in flight for them. Keyed on BOTH normalized URL and activity
    id (same defense-in-depth as scoring.dedup and queue_sync), so a reshaped
    URL on either tab still matches. Decided rows are deliberately excluded:
    see filter_inflight."""
    keys: set[str] = set()
    for r in queue_rows:
        if str(r.get("Reviewer_Decision", "")).strip():
            continue  # decided -> must not block (preserves the manual-reset path)
        url = r.get("Post_URL", "")
        if not url:
            continue
        keys.add(normalize_url(url))
        aid = extract_activity_id(url)
        if aid is not None:
            keys.add(f"aid:{aid}")
    return keys


def read_inflight_keys() -> set[str]:
    """One queue read -> the in-flight key set used by the regen guard."""
    values = sheets.get_values(QUEUE.all())
    return _inflight_keys(rows_to_dicts(values, QUEUE_COLUMNS))


CLOSER_CENSUS_RECENT_COMMENTS = 100

# [P147, 2026-11-29, measured] The Posted_Status a run_stage3_5.py --hold run
# stamps on every queue row it writes (P131). ONE definition: parse_hold builds
# the stamp from it and _recent_approved excludes by it, so the two cannot
# drift apart.
TEST_HOLD_PREFIX = "Skipped: test hold"

# [P148, 2026-11-29, measured] The stamp earlier wording-test sessions wrote by
# hand BEFORE --hold existed: "Skipped: superseded (P122 regen test <date>)",
# "... (P131 held retest <date>)". Measured over queue rows 2200-2885 these are
# the ONLY two test forms (P122-P129 "regen test", P131 "held retest", 67 rows);
# every other "Skipped: superseded (...)" is a real reset and stays counted.
LEGACY_TEST_STAMP_RE = re.compile(
    r"^Skipped: superseded \(P\d+ (?:regen test|held retest)\b")


def _is_test_draft(r: dict) -> bool:
    """PURE [P147/P148]: True when a queue row is a wording-test draft that never
    reached LinkedIn: a --hold stamp (TEST_HOLD_PREFIX) or a legacy hand-written
    test stamp (LEGACY_TEST_STAMP_RE). A row with ANY posting evidence
    (Posted_At or Posted_Comment_ID non-blank) is never a test draft, whatever
    its status says: a public comment always counts toward the census, the same
    union rule the cap ledger uses (status and evidence, never status alone)."""
    if (str(r.get("Posted_At", "") or "").strip()
            or str(r.get("Posted_Comment_ID", "") or "").strip()):
        return False
    status = str(r.get("Posted_Status", "") or "").strip()
    return status.startswith(TEST_HOLD_PREFIX) or bool(LEGACY_TEST_STAMP_RE.match(status))


def _recent_approved(queue_rows: list[dict],
                     recent_n: int = CLOSER_CENSUS_RECENT_COMMENTS) -> list[dict]:
    """PURE [P76]: the shared row-selection for the closer-scaffold census. Keeps
    rows with Reviewer_Decision == "Approve", in original sheet order, then
    returns the LAST `recent_n` of them -- the most recently appended approved
    rows. Both _closer_counts and _closer_texts call this one selector so they
    are structurally, not conventionally, looking at the same corpus.

    THE WINDOW IS A COUNT, NOT A DAY SPAN, because the ratchet this guard
    defends against is driven by comment COUNT, not elapsed time. P59's
    30-day window was a real bound at P57 calibration volume (~2-3
    comments/day) but silently became unbounded as throughput rose to
    ~21/day: the repo's entire history never crossed 30 days, so the cutoff
    (2026-07-09 as of the 2026-08-08 halt) predated the repo's own first
    commit (2026-07-19) and had never once pruned a row. A day-bound
    rescales with throughput; a count-bound directly caps the corpus size the
    ratchet can ever see, independent of arrival rate. That's the mechanism
    behind the 2026-08-08 B4 halt (Actions run 31253262662): 15 of 20 comments
    dropped, all 15 carrying a P57 scaffold-reuse failure.

    STATED AS A PROXY: sheet append order stands in for recency. It knowingly
    misses a row inserted rather than appended, or a backfilled row -- either
    would sort by position, not by its true Date_Added, and could be treated
    as more or less recent than it actually is.

    Rejected comments are deliberately not counted here -- they were already
    judged bad, and counting them would penalise a novel closer that happens
    to share a scaffold with something we threw away.

    [P147, 2026-11-29, measured] TEST-HOLD rows are excluded too. A held row
    (Posted_Status starting TEST_HOLD_PREFIX, written by a run_stage3_5.py
    --hold wording run) never reaches LinkedIn, and it is a draft for a post
    the next held run regenerates. By the P146 held run all 100 rows of this
    window (queue rows 2791-2890) were held drafts on the same eight test posts,
    so P57, P60, the opener census and the style memory were scoring each run
    against its own earlier drafts of the SAME posts: 2 of 8 dropped on a P57
    scaffold "used 2x in recent comments" that no reader ever saw. Production
    writes no held rows, so this changes nothing there; it makes a held run
    see the corpus a production run would.
    STATED AS A PROXY: the prefix stands in for "test draft". It knowingly
    misses a test row stamped some other way (a hand-written "Skipped:
    superseded" over a test draft stays counted) and would wrongly drop a
    production row someone hand-stamped with this exact prefix.

    [P148, 2026-11-29, measured] ...and the LEGACY test stamps too
    (LEGACY_TEST_STAMP_RE). After P147 the P147 held run still dropped a draft
    on a P57 scaffold "used 2x": both uses were pre-hold test drafts of the same
    post, stamped "Skipped: superseded (P12x regen test <date>)". 62 of the 100
    window rows carried those stamps. A row with posting evidence is never
    excluded (see _is_test_draft).
    STATED AS A PROXY: the regex stands in for "a session's own test draft". It
    knowingly misses a test draft stamped in any other wording, and it trusts
    that no real reset was ever written as "P<n> regen test" / "P<n> held
    retest"; a real reset in other words ("manual reset", "P78 sweep") stays
    counted."""
    approved = [r for r in queue_rows
                if str(r.get("Reviewer_Decision", "")).strip() == "Approve"
                and not _is_test_draft(r)]
    return approved[-recent_n:]


def _closer_counts(queue_rows: list[dict],
                   recent_n: int = CLOSER_CENSUS_RECENT_COMMENTS) -> dict[str, int]:
    """PURE [P57, count-windowed at P76]: how often each closer scaffold appears
    among the most recent `recent_n` APPROVED comments (see _recent_approved
    for why this is a count, not a day span, and what the recency proxy
    misses)."""
    counts: dict[str, int] = {}
    for r in _recent_approved(queue_rows, recent_n):
        for sig in closer_signature(r.get("Generated_Comment", "")):
            counts[sig] = counts.get(sig, 0) + 1
    return counts


def _closer_texts(queue_rows: list[dict],
                  recent_n: int = CLOSER_CENSUS_RECENT_COMMENTS) -> list[tuple[str, str]]:
    """PURE [P60, count-windowed at P76]: (Queue_ID, comment) for the same
    corpus _closer_counts uses -- both call _recent_approved so the scaffold
    census and the template check structurally agree about what 'recent'
    means, rather than each re-deriving its own notion of the window (see
    _recent_approved for the count-vs-days rationale and the recency-proxy
    caveat)."""
    out: list[tuple[str, str]] = []
    for r in _recent_approved(queue_rows, recent_n):
        text = r.get("Generated_Comment", "")
        if text:
            out.append((f"QID {r.get('Queue_ID','?')}", text))
    return out


def _opener_counts(queue_rows: list[dict],
                   recent_n: int = CLOSER_CENSUS_RECENT_COMMENTS) -> dict[str, int]:
    """PURE [B, #319]: how often each OPENER bigram (opener_signature, the first
    sentence) appears among the most recent `recent_n` APPROVED comments -- the
    opener-axis mirror of _closer_counts. Same window and same _recent_approved
    corpus as the closer census on purpose: the opener census is derived from the
    SAME one queue read (read_prior_closers), never a second read."""
    counts: dict[str, int] = {}
    for r in _recent_approved(queue_rows, recent_n):
        for sig in opener_signature(r.get("Generated_Comment", "")):
            counts[sig] = counts.get(sig, 0) + 1
    return counts


def read_prior_closers() -> tuple[dict[str, int], list[tuple[str, str]]]:
    """ONE queue read -> closer census and recent accepted comment corpus.

    The two-value public contract is preserved for existing callers and tests.
    Opener counts are derived from the returned corpus in run(), so all three
    views still come from the same queue read.
    """
    values = sheets.get_values(QUEUE.all())
    rows = rows_to_dicts(values, QUEUE_COLUMNS)
    return _closer_counts(rows), _closer_texts(rows)


def filter_inflight(rows: list[dict], inflight: set[str]) -> tuple[list[dict], list[str]]:
    """PURE regen guard. Drops a Scored Posts row when an UNDECIDED queue row
    already exists for the same post.

    Why: write_queue appends the queue rows, THEN writes Comment_Status=Queued
    back. If the append lands and the write-back does not, the source row still
    reads eligible and the next cycle regenerates it -> duplicate queue rows ->
    a real risk of commenting twice on one post, the cardinal automation
    failure. This guard closes that window.

    Keyed on UNDECIDED rows ONLY, deliberately: a decided row must not block, so
    the documented manual-reset path (clear Comment_Status to regenerate a
    Rejected row -- breaker-triage runbook) keeps working. A stuck undecided row
    only blocks temporarily: the verifier picks it up (read_pending selects
    blank-decision rows) and it resolves."""
    kept, skipped = [], []
    for r in rows:
        url = r["Post_URL"]
        aid = extract_activity_id(url)
        if normalize_url(url) in inflight or (aid is not None and f"aid:{aid}" in inflight):
            skipped.append(url)
        else:
            kept.append(r)
    return kept, skipped


def gist_flag(row: dict) -> bool:
    """POST_TEXT TRUST: pre-v1.3 gist rows must never be commented on."""
    t = row["Post_Text"] or ""
    return len(t) <= 400 and ("[Post about" in t or len(t) < 100)


def escalation_reason(row: dict) -> str:
    """Audit metadata only under full automation (these post anyway).
    (Competitor suppression was removed entirely 2026-07-22, field_map v1.4 —
    competitor-authored rows now flow through here like any other.)"""
    if row["ICP_Unverified"] == "Yes" and row["ACTION"] == "Engage":
        return "Unverified ICP at Engage"
    if row["ICP_Unverified"] == "Yes":
        return "Inferred ICP, no company data"
    return ""


def _payload(row: dict) -> dict:
    return {k: row[k] for k in P46_WHITELIST}


# [#358] The ONE generation user-payload contract. _generate_one AND every
# offline harness (probe_generation.py, test_stem_ablation.py) build the first-
# attempt user message through build_generation_user below, so a harness can
# never again measure a prompt production does not send. Both harnesses HAD
# already drifted from this exact string before it was centralised here: the
# probe wrote "the comment" where production wrote "this comment", and
# test_stem_ablation dropped the "value_prop" field entirely -- a silently empty
# measurement, the worst kind, because it still gets reported. The key is
# `closer_move`, not an invented `closer_family`: generation_system.md names
# `closer_move` and that is what the model emits; 0 is a legal value (a comment
# that deliberately ends without a closer / a deliberate perspective comment,
# P59/P67) and is counted, never dropped.
GENERATION_USER_CONTRACT = (
    "Write ONE comment for this post per the rubric. Return JSON: "
    '{"comment": "...", "mirrored_terms": ["<any technical/banned-list '
    "word you used ONLY because the post itself uses it (P35 mirror "
    'exception); empty list if none>"], "closer_move": <the closing '
    "family 1-8 from the CLOSERS rule that you actually used, or 0 if "
    'this comment deliberately ends without a closer>, "value_prop": '
    "<the value proposition 1-12 from the VALUE PROPOSITIONS rule that "
    "you actually argued, or 0 if this comment is a deliberate "
    'perspective comment with no assigned value proposition>, '
    '"vp_anchor": "<THE PURCHASE CHECK [#371]: when value_prop is 1-12, '
    "quote the specific line or claim from THIS post, VERBATIM, that the "
    "value proposition hooks onto -- at least four words, copied from the "
    "post's own text. If you cannot point to one, the proposition has no "
    "purchase here: return value_prop 0 (a perspective comment). When "
    "value_prop is 0, vp_anchor is NOT blank -- state, in your own words, "
    "what this post raises INSTEAD of a problem (a win, an announcement, a "
    'reflection), so "no problem present" is a spoken judgment>, '
    '"vp_why_not": "<CONTRASTIVE CHECK [#377]: when value_prop is 1-12, name '
    "the next-most-plausible value proposition(s) and say why they do NOT hook "
    "onto THIS post. If you cannot rule the alternatives out -- if they hook as "
    "well as your choice -- the post forces no value proposition: return "
    'value_prop 0. When value_prop is 0, vp_why_not is an empty string>, '
    '"p120_pool": <true if THIS post is in the P120 pool per the P120 rule '
    "(clearly about a training event, conference, PLC day or professional-learning "
    "initiative; cross-team or cross-department collaboration; implementing a "
    "framework or initiative; cohort-based leadership development; or team-based "
    "school improvement or accreditation work) -- false for personal milestones, "
    "advocacy/policy, general leadership philosophy, student-outcome posts, 1:1 or "
    'hard-conversation posts. Declare it on every comment>}'
)


def build_generation_user(row: dict) -> str:
    """PURE [#358]. The first-attempt generation user message: the ONE contract
    (GENERATION_USER_CONTRACT) followed by the P46-whitelisted payload. Imported
    by _generate_one and by every offline harness so the contract cannot drift
    between what production sends and what a harness measures. Uses _payload
    (row[k] over P46_WHITELIST), so a missing whitelist field fails LOUD here
    rather than silently sending a blank -- the same posture _generate_one
    already had. _generate_one appends its regen-feedback suffix to this base on
    retries; the harnesses use the first-attempt form as-is."""
    return (
        GENERATION_USER_CONTRACT
        + "\n\n"
        + "\n".join(f"{k}: {v}" for k, v in _payload(row).items())
    )


STYLE_MEMORY_RECENT_COMMENTS = 8


def build_recent_style_memory(comments: list[str],
                              limit: int = STYLE_MEMORY_RECENT_COMMENTS) -> str:
    """PURE [P117/issue #186]. Give generation a bounded cross-run view of
    recent accepted wording so the prompt's no-fingerprint rule has evidence.

    This is NEGATIVE memory, not a bank of positive examples: the canonical
    rule lives in generation_system.md and the dynamic block only supplies the
    recent texts it must avoid copying. A count-bound window scales with posting
    throughput and cannot grow the prompt indefinitely. Blank comments are
    ignored; the newest `limit` survive.
    """
    recent = [str(c).strip() for c in comments if str(c).strip()][-limit:]
    if not recent:
        return ""
    rendered = "\n".join(f"RECENT {i + 1}: {comment}"
                         for i, comment in enumerate(recent))
    return (
        "\n\nRECENT COMMENT STYLE MEMORY [P117]\n"
        "Apply generation_system.md's CONVERSATIONAL PURPOSE AND VARIETY rule. "
        "These comments are NEGATIVE memory only: do not copy their wording, "
        "opening, ending, question form, or overall rhetorical sequence.\n"
        + rendered
    )


def value_prop_report(value_props: list[int | None]) -> str:
    """PURE [P67]: the REPORTED (never enforced) value-proposition distribution
    line for Run_Log, modeled on family_share_report's posture -- see rubric 2f
    ("Reported, never gated") and _parse_value_prop's docstring for why
    undeclared (None) must stay a separate bucket from the deliberate
    perspective comment (0) rather than being folded into it."""
    if not value_props:
        return "no comments"
    hist: dict[int, int] = {}
    perspective = 0
    undeclared = 0
    for vp in value_props:
        if vp is None:
            undeclared += 1
        elif vp == 0:
            perspective += 1
        else:
            hist[vp] = hist.get(vp, 0) + 1
    hist_str = ", ".join(f"VP{k}:{v}" for k, v in sorted(hist.items()))
    return (f"value_prop spread ({len(value_props)} comments): "
            f"{hist_str or 'none'} | perspective(0): {perspective} | "
            f"undeclared: {undeclared}")


def generate_comments(rows: list[dict], cfg: Config,
                      prior_closers: dict[str, int] | None = None,
                      prior_texts: list[tuple[str, str]] | None = None,
                      prior_openers: dict[str, int] | None = None,
                      p120_rotation: dict | None = None,
                      opening_rotation: dict | None = None,
                      middle_rotation: dict | None = None
                      ) -> tuple[list[dict], list[str], list[str], str, str, str]:
    """Returns (queue_entries, dropped_reasons, mirror_log, p36_note,
    family_note, vp_note). Bounded regen on mechanical failures; the verifier
    (Stage 4) does the meaning-level pass afterward."""
    rubric_text, embed_note = _rubric_for_model(
        RUBRIC_PATH.read_text(encoding="utf-8"))
    print(f"  [P72] {embed_note}")
    system = GEN_SYSTEM_PATH.read_text(encoding="utf-8").replace(
        "{{RUBRIC}}", rubric_text
    )
    entries: list[dict] = []
    dropped: list[str] = []
    mirror_log: list[str] = []
    # P57: cross-run closer census, updated in-batch so later comments also
    # avoid scaffolds used earlier in THIS run.
    closer_counts = dict(prior_closers or {})
    # [B, #319] The OPENER census, same cross-run + in-batch discipline as the
    # closer census beside it: updated per accepted comment so later comments in
    # this run also dodge an opening bigram this run already leaned on.
    opener_counts = dict(prior_openers or {})
    # [B, #319] REPORT-ONLY opener-novelty flags, folded into family_note below
    # exactly like template_flags -- surfaced for Derek's live review, never a
    # gate (not in _generate_one's hard_ok), so it can never regenerate a comment.
    opener_flags: list[str] = []
    # P59 closer-FAMILY budget, allowance corrected at P60. It is recomputed
    # every row against the PROJECTED final batch size (accepted so far plus
    # rows still to come) rather than the planned row count. With the planned
    # count the ceiling stopped binding as soon as drops arrived: the
    # 2026-07-26 cycle planned 53, took an allowance of 21, dropped 17, and
    # family 3 reached 17 of a realized 34 -- 50%, while nominally under a 40%
    # ceiling computed for a batch that never existed. Projecting makes the
    # allowance tighten as drops accumulate, which is when it needs to.
    family_counts: dict[int, int] = {}
    recent_families: list[int] = []
    # [P73] The argument's own recency tail, kept beside the closer's. Appended
    # only for DECLARED value props, exactly as recent_families is -- an
    # undeclared argument cannot be budgeted and must not shift the window.
    recent_value_props: list[int] = []
    # [P74] Whether each accepted comment reached for the visibility vocabulary.
    # Booleans, not text: the gate only needs the shape of the tail.
    recent_thesis: list[bool] = []
    template_flags: list[str] = []
    corpus = list(prior_texts or [])
    # [P77] Retroactive family-block diagnostic, accumulated across the whole
    # batch. REPORT-ONLY: see _generate_one's retroactive_block_count comment.
    retroactive_family_blocks = 0
    p120_batch = {"pool": 0, "requested": 0, "used": 0, "conn": 0, "missed": []}
    # [P122] Per-RUN construction counts, REPORT-ONLY (the Run_Log RUN SHAPES
    # segment). [P125] The NUDGE no longer reads this: live runs yield 1-2
    # comments, so a per-run count never reached the allowance. Each row's
    # nudge is recomputed from the newest STYLE_MEMORY_RECENT_COMMENTS texts of
    # `corpus` (prior accepted comments + this run's), the window the P117
    # style memory already shows the generator.
    run_shape_counts: dict[str, int] = {}
    # [P125] Comments that used a shape the clause had named for them.
    run_shape_ignored = 0
    # [P128] The opening move each ACCEPTED comment was assigned, report-only.
    opening_moves_used: list[str] = []
    # [P129] The contribution/ending each ACCEPTED comment was assigned.
    middle_moves_used: list[str] = []
    after_foci_used: list[str] = []
    # [P136] "label:stem+stem" for each accepted comment that echoed its focus.
    focus_echoes: list[str] = []
    for i, row in enumerate(rows):
        allowance = family_allowance(len(entries) + (len(rows) - i))
        generation_kwargs = {
            "stance_critique": cfg.stance_critique_enabled,
            "recent_style_comments": [text for _, text in corpus],
        }
        # [P140, 2026-11-29, measured] The FULL-families clause is told one
        # drop of slack: it lists a family once it reaches the allowance of a
        # batch one row smaller than projected. The P139 held run projected 8
        # (allowance 3), dropped 2, realized 6 (allowance 2), and family 0 went
        # UNPREVENTED at 3x: the clause never named it because 2 < 3 when
        # those comments were written. The hard check below (P101, advisory)
        # keeps the real `allowance`, so nothing new is dropped or regenerated;
        # only the up-front nudge tightens.
        # PROXY, stated as a proxy: one drop of slack approximates "the batch
        # this run will actually realize". It knowingly misses two or more
        # drops (the realized allowance can still fall below what the clause
        # used) and over-nudges when nothing drops (a family is named full one
        # comment early). Seam convention as below: only threaded when the
        # active callable accepts it.
        nudge_allowance = family_allowance(len(entries) + (len(rows) - i) - 1)
        if "nudge_allowance" in _generate_one.__code__.co_varnames:
            generation_kwargs["nudge_allowance"] = nudge_allowance
        # Existing offline harnesses monkeypatch _generate_one with the older
        # signature. Thread opener history when the active callable supports it,
        # while preserving that test/extension seam.
        if "opener_counts" in _generate_one.__code__.co_varnames:
            generation_kwargs["opener_counts"] = opener_counts
        nudge_counts = recent_run_shape_counts([text for _, text in corpus],
                                               STYLE_MEMORY_RECENT_COMMENTS)
        if "run_shape_counts" in _generate_one.__code__.co_varnames:
            generation_kwargs["run_shape_counts"] = nudge_counts
        # [P119] Same seam convention for the verdict-opener route: thread the
        # kill switch and a per-comment stats dict only when the active callable
        # accepts them, so older monkeypatched harnesses keep their signature.
        vstats: dict = {}
        if "verdict_repair" in _generate_one.__code__.co_varnames:
            # getattr: the real Config always defines this (default TRUE); only an
            # offline fake cfg can lack it, and it keeps its pre-P119 behaviour.
            generation_kwargs["verdict_repair"] = getattr(cfg, "verdict_opener_repair_enabled", False)
            generation_kwargs["verdict_stats"] = vstats
        # [P120] Code-set rotation: ask for the move only when a slot is due.
        # p120_rotation is None when the kill switch is off (run() decides), so no
        # request is ever made; the ban on unrequested connection language still
        # applies inside _generate_one either way.
        p120_req = next_p120_request(p120_rotation) if p120_rotation is not None else (False, None)
        p120_stats: dict = {}
        if "p120_request" in _generate_one.__code__.co_varnames:
            generation_kwargs["p120_request"] = p120_req
            generation_kwargs["p120_stats"] = p120_stats
        # [P128] Code-assigned opening move. opening_rotation is None when the
        # kill switch is off (run() decides): no move is assigned at all.
        opening_move = (next_opening_move(opening_rotation)
                        if opening_rotation is not None else None)
        if opening_move is not None and "opening_move" in _generate_one.__code__.co_varnames:
            generation_kwargs["opening_move"] = opening_move
        # [P129] Code-assigned contribution + ending, same seam convention.
        # [P132] The opening's label is passed so the two slots never match.
        middle_move = (next_middle_move(middle_rotation,
                                        opening_move[0] if opening_move else None)
                       if middle_rotation is not None else None)
        if middle_move is not None and "middle_move" in _generate_one.__code__.co_varnames:
            generation_kwargs["middle_move"] = middle_move
        # [P133] The after focus rides the same cursor (third axis).
        after_focus = (next_after_focus(middle_rotation)
                       if middle_rotation is not None else None)
        if after_focus is not None and "after_focus" in _generate_one.__code__.co_varnames:
            generation_kwargs["after_focus"] = after_focus
        comment, fail_note, mirrored, closer_move, value_prop, retro_blocks, over_soft = _generate_one(
            system, row, cfg.regen_max_cycles, closer_counts,
            family_counts, allowance, recent_families, recent_value_props,
            recent_thesis, **generation_kwargs)
        retroactive_family_blocks += retro_blocks
        if opening_rotation is not None:
            # A drop spends nothing: the next row is assigned the same move.
            advance_opening_move_rotation(opening_rotation, comment is not None)
            if comment is not None and opening_move is not None:
                opening_moves_used.append(opening_move[0])
        if middle_rotation is not None:
            advance_middle_move_rotation(middle_rotation, comment is not None)
            if comment is not None and middle_move is not None:
                middle_moves_used.append(f"{middle_move[0][0]}/{middle_move[1][0]}")
            if comment is not None and after_focus is not None:
                after_foci_used.append(after_focus[0])
                _echo = focus_echo(comment, after_focus[0])
                if _echo:
                    focus_echoes.append(f"{after_focus[0]}:{'+'.join(_echo)}")
        if p120_rotation is not None:
            _in_pool = p120_stats.get("pool") is True
            _applied = bool(p120_req[0] and _in_pool and comment
                            and check_p120(comment, True, p120_req[1]).ok)
            # A request SPENDS the slot whether or not the phrase landed (see
            # the P120 block at the top of this module); a drop spends nothing.
            _spent = bool(p120_req[0] and _in_pool and comment)
            advance_p120_rotation(p120_rotation, _in_pool, _spent, _spent and p120_req[1] is not None)
            p120_batch["pool"] += int(_in_pool)
            p120_batch["requested"] += int(bool(p120_req[0]) and _in_pool)
            p120_batch["used"] += int(_applied)
            p120_batch["conn"] += int(_applied and p120_req[1] is not None)
            if p120_req[0] and _in_pool and comment and not _applied:
                p120_batch["missed"].append(row["Author_Name"])
        if comment is None:
            note = f"{row['Author_Name']}: {fail_note}"
            dropped.append(note)
            # stdout on purpose: the Actions log keeps the per-drop evidence
            # even if the cycle later crashes before Run_Log notes are written
            # (pre-P56, a B4 crash destroyed every drop reason).
            print(f"dropped after regen: {note}")
            continue
        if mirrored:
            mirror_log.append(f"{row['Author_Name']}: {', '.join(mirrored)}")
        for sig in closer_signature(comment):
            closer_counts[sig] = closer_counts.get(sig, 0) + 1
        # [B, #319] REPORT-ONLY opener novelty: measure against the census as it
        # stands (prior + earlier in-batch), THEN fold this comment's opener into
        # the running census -- mirror of the closer_counts update just above and
        # of the template check below. A hit is flagged, never regenerated.
        onov = check_opener_novelty(comment, opener_counts)
        if not onov.ok:
            opener_flags.append(f"{row['Author_Name']}: {onov.failures[0]}")
        for sig in opener_signature(comment):
            opener_counts[sig] = opener_counts.get(sig, 0) + 1
        _named = set(saturated_run_shapes(nudge_counts))
        for shape in run_shapes(comment):
            run_shape_counts[shape] = run_shape_counts.get(shape, 0) + 1
            run_shape_ignored += int(shape in _named)
        if closer_move is not None:
            family_counts[closer_move] = family_counts.get(closer_move, 0) + 1
            recent_families.append(closer_move)
        if value_prop is not None:
            recent_value_props.append(value_prop)
        # Unconditional: every comment is text, so every comment is measurable.
        recent_thesis.append(uses_thesis_vocabulary(comment))
        # P60 template check. REPORT-ONLY on its first live cycle: the 0.60
        # threshold is calibrated on one 34-comment batch on a single topic, and
        # a false positive here costs a regeneration, which is how B4 comes
        # back. Measured first, enforced once its hit rate is known.
        me = f"{row['Author_Name']}"
        sem = check_semantic_novelty(comment, corpus)
        if not sem.ok:
            template_flags.append(f"{me}: {sem.failures[0]}")
        corpus.append((me, comment))
        entries.append({"row": row, "comment": comment, "mirrored": mirrored,
                        "closer_move": closer_move, "value_prop": value_prop,
                        "over_soft_at_accept": over_soft,
                        "verdict_routed": bool(vstats.get("seen"))})

    # The B4 >50% tripwire moved to run() [P56]: it now fires AFTER write_queue
    # so the paid survivors are queued instead of discarded with the failures.
    #
    # P36 clustering is a REPORTED signal, never an enforcement gate [decided
    # 2026-07-22]: regenerating on shape grounds is the policing P55 reversed,
    # and the live evidence is marginal (the 2026-07-22 batch's spread was 21
    # words -- one past the flag line). The note reaches Run_Log so Derek's
    # trial review sees clustering the cycle it happens; the verifier still
    # judges every member on meaning.
    run_check = check_run_lengths([e["comment"] for e in entries])
    p36_note = "" if run_check.ok else "; ".join(run_check.failures)

    # [#223, from #220] Soft-cap (COMMENT_SOFT_MAX_WORDS) run summary,
    # REPORT-ONLY -- never gates, exactly like the P36 clustering note it rides
    # in. Folded into p36_note so generate_comments' return arity and every
    # caller stay unchanged, and no fifth surface is introduced. Appended only
    # when the soft cap engaged for at least one comment (same optional-segment
    # convention as family_note's UNPREVENTED/TEMPLATE/RULE5 blocks): on a run
    # where nothing was ever over-soft the lever is inert and p36_note keeps its
    # prior "" / clustering-only behaviour. over_soft_at_accept marks a comment
    # that was hard-clean but past the soft cap at accept time; of those, one
    # still over the cap in its FINAL (queued) text was NOT shortened by repair,
    # the rest were.
    soft_routed = [e for e in entries if e["over_soft_at_accept"]]
    if soft_routed:
        still_over = sum(1 for e in soft_routed
                         if over_soft_length(e["comment"]) is not None)
        shortened = len(soft_routed) - still_over
        words = [len(e["comment"].split()) for e in entries]
        mean_words = round(sum(words) / len(words), 1)
        seg = (f"soft cap {COMMENT_SOFT_MAX_WORDS}w: {len(soft_routed)} over-soft "
               f"at accept ({shortened} shortened by repair, {still_over} queued "
               f"still over); mean {mean_words}w")
        p36_note = f"{p36_note} | {seg}" if p36_note else seg

    # P59 post-batch audit. In-ladder budgeting (check_family_budget) should
    # already have prevented concentration, so a failure here means the
    # preventive path did not hold -- surfaced as a note, deliberately NOT a
    # gate: at this point the comments are paid for and the survivors are still
    # individually valid, and failing the write is the B4 mechanism this patch
    # exists to stop feeding.
    moves = [(f"QID-pending/{e['row']['Author_Name']}", e["closer_move"]) for e in entries]
    family_check = check_closer_families(moves)
    family_note = family_share_report(moves, [e["comment"] for e in entries])
    if not family_check.ok:
        family_note += " | UNPREVENTED: " + "; ".join(family_check.failures)
    if template_flags:
        family_note += (f" | P60 TEMPLATE FLAGS (report-only) {len(template_flags)}: "
                        + "; ".join(template_flags[:6]))
    # [B, #319] Opener-novelty flags, REPORT-ONLY -- same optional-segment
    # convention and posture as the TEMPLATE/RULE5/SLOP blocks: appended only
    # when at least one accepted comment reused an opening bigram already at the
    # cap, never gates a comment. This is the hit-rate signal that decides whether
    # check_opener_novelty is promoted from report-only to a hard gate.
    if opener_flags:
        family_note += (f" | OPENER NOVELTY FLAGS (report-only) {len(opener_flags)}: "
                        + "; ".join(opener_flags[:6]))
    # [P77] Retroactive family-block diagnostic, REPORT-ONLY -- never gates.
    # Same optional-segment convention as UNPREVENTED/TEMPLATE FLAGS above:
    # appended only when it has something to say. Counts attempts where
    # check_family_budget blocked a family whose committed count had already
    # gone STRICTLY PAST its allowance at that moment (the P59 ratchet's
    # retroactive case, as distinct from a comment legitimately landing right
    # on the ceiling) -- visibility only, per the v1.25 patch-log entry's
    # rejected alternative 3.
    if retroactive_family_blocks:
        family_note += f" | P77 retroactive family block: {retroactive_family_blocks}"

    # [#217, Arm B+ rule 5] Rule-5 surface tells (em/en dashes, named AI-tells,
    # antithesis construction), REPORT-ONLY -- never gates, exactly as the
    # inbound surface's no-dash flag never gates. Rule 5 is enforced at
    # generation time by the prompt; this surfaces any compliance miss on the
    # accepted batch so Derek's post-land live review (#217 gate) has the signal
    # rather than reading every comment by hand. Same optional-segment
    # convention as the blocks above: appended only when it has something to say.
    rule5_hits = [
        (e["row"]["Author_Name"], flags)
        for e in entries
        if (flags := rule5_flags(e["comment"]))
    ]
    if rule5_hits:
        family_note += (
            f" | RULE5 FLAGS (report-only) {len(rule5_hits)}: "
            + "; ".join(f"{name} [{', '.join(flags)}]" for name, flags in rule5_hits[:6])
        )

    # [stop-slop] Intensifier-adverb tells (slop_flags), REPORT-ONLY -- same
    # optional-segment convention and same posture as the RULE5 block above:
    # appended only when at least one accepted comment carries an intensifier
    # adverb, never gates a comment, and the prompt's plain-register note is the
    # place these are actually reduced. Surfaced so Derek's live review sees the
    # adverb rate per batch rather than reading every comment by hand, and so a
    # drift up (or the prompt guidance NOT taking) is visible in Run_Log.
    slop_hits = [
        (e["row"]["Author_Name"], flags)
        for e in entries
        if (flags := slop_flags(e["comment"]))
    ]
    if slop_hits:
        family_note += (
            f" | SLOP FLAGS (report-only) {len(slop_hits)}: "
            + "; ".join(f"{name} [{', '.join(flags)}]" for name, flags in slop_hits[:6])
        )

    # [P119] Verdict-opener route telemetry, REPORT-ONLY, same optional-segment
    # convention: routed = a draft of this comment carried the shape at some
    # attempt (so it went through repair/regen); fixed = routed and the QUEUED
    # text no longer carries it; still = the queued text carries it (repair could
    # not clear it, or the kill switch is OFF and this is detection only).
    routed = [e for e in entries if e.get("verdict_routed")]
    still = [(e["row"]["Author_Name"], shape) for e in entries
             if (shape := verdict_opener(e["comment"]))]
    if routed or still:
        fixed = sum(1 for e in routed if not verdict_opener(e["comment"]))
        family_note += (
            f" | VERDICT OPENER{'' if getattr(cfg, 'verdict_opener_repair_enabled', False) else ' (repair OFF, report-only)'}: "
            f"{len(routed)} routed, {fixed} fixed, {len(still)} queued with the shape"
            + (": " + "; ".join(f"{n} [{sh}]" for n, sh in still[:6]) if still else "")
        )

    # [P120] Rotation telemetry, REPORT-ONLY: this batch's declared pool, the
    # requests that met a pool post, what actually landed, and the long-run
    # counters (the rates code holds to), so actual-vs-target is visible.
    if p120_rotation is not None and (p120_batch["pool"] or p120_batch["missed"]):
        family_note += (
            f" | P120: pool {p120_batch['pool']}, requested {p120_batch['requested']}, "
            f"used {p120_batch['used']}, connection {p120_batch['conn']}"
            + (f", missed {len(p120_batch['missed'])} ({'; '.join(p120_batch['missed'][:4])})"
               if p120_batch["missed"] else "")
            + f" | long-run pool {p120_rotation['pool']} used {p120_rotation['used']} "
              f"conn {p120_rotation['conn']} (targets 1/4, 1/2)"
        )

    # [P122] Construction counts, REPORT-ONLY, same optional-segment
    # convention: appended only when a named shape was queued. [P125] "used
    # after nudge" = shape uses the clause had already named for that comment
    # (it replaced P122's per-run "past allowance", which a seeded window made
    # wrong: a shape named from prior comments and used once read as 0).
    if run_shape_counts:
        family_note += (
            " | RUN SHAPES (nudged, never gated): "
            + ", ".join(f"{k} {run_shape_counts[k]}" for k in RUN_SHAPE_LABELS
                        if run_shape_counts.get(k))
            + f"; used after nudge {run_shape_ignored}"
        )

    # [P128] Assigned opening moves, REPORT-ONLY, same optional-segment
    # convention: which move each accepted comment was given, and where the
    # long-run cursor stands for the next run.
    if opening_rotation is not None and opening_moves_used:
        family_note += (
            " | P128 OPENING MOVES (assigned, never gated): "
            + ", ".join(opening_moves_used)
            + f"; long-run next {OPENING_MOVES[opening_rotation['next']][0]}"
        )

    # [P129] Assigned contribution/ending pairs, REPORT-ONLY, same convention.
    if middle_rotation is not None and middle_moves_used:
        _mn = next_middle_move(middle_rotation)
        family_note += (
            " | P129 MIDDLE MOVES (assigned, never gated): "
            + ", ".join(middle_moves_used)
            + f"; long-run next {_mn[0][0]}/{_mn[1][0]}"
        )
    # [P133] Assigned after foci, REPORT-ONLY, same convention.
    if middle_rotation is not None and after_foci_used:
        family_note += (
            " | P133 AFTER FOCI (assigned, never gated): "
            + ", ".join(after_foci_used)
            + f"; long-run next {next_after_focus(middle_rotation)[0]}"
        )
        # [P136] Focus wording that reached the comment, REPORT-ONLY.
        family_note += (
            f" | P136 FOCUS ECHO (report-only): {len(focus_echoes)}/"
            f"{len(after_foci_used)}"
            + (f" ({', '.join(focus_echoes)})" if focus_echoes else "")
        )

    # P67: value-proposition spread, REPORTED ONLY -- never a gate. Rubric 2f
    # states the reasoning: a share is a batch property, not a per-comment
    # fault, and gating one is arithmetically unsatisfiable at small batch
    # sizes (the exact P59 family-share reasoning, restated for VPs).
    vp_note = value_prop_report([e["value_prop"] for e in entries])

    return entries, dropped, mirror_log, p36_note, family_note, vp_note


def _parse_closer_move(result: dict) -> int | None:
    """PURE [P59]: the declared closer family as 0-8, or None when the generator
    did not declare one.

    UNDECLARED IS NOT FAMILY 0. Family 0 means "this comment deliberately ends
    without a closer" -- a real editorial choice that gets budgeted like any
    other. None means "we do not know what move this was", and an unknown move
    cannot be budgeted, only counted.

    Conflating the two is a live outage: a malformed declaration must not cost
    a comment that is otherwise fine, and if the generator ever stops emitting
    the field, EVERY comment in the batch would land in one family, exhaust its
    allowance after two, and regenerate until the whole run drops through B4 --
    a total posting outage caused by a missing JSON key. Undeclared comments are
    therefore exempt from the budget and surface as "undeclared" in the run
    summary, which is the visible signal that something upstream broke."""
    raw = result.get("closer_move", None)
    if raw is None or isinstance(raw, bool):
        return None
    try:
        move = int(float(raw))
    except (TypeError, ValueError):
        return None
    return move if 0 <= move <= 8 else None


def _parse_p120_pool(result: dict) -> bool | None:
    """PURE [P120]: the declared pool membership, or None when undeclared or not
    a recognisable boolean (an undeclared post never consumes a P120 slot)."""
    raw = result.get("p120_pool", None)
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str) and raw.strip().lower() in ("true", "false"):
        return raw.strip().lower() == "true"
    return None


def _parse_value_prop(result: dict) -> int | None:
    """PURE [P67]: the declared value proposition as 0-12, or None when the
    generator did not declare one. Modeled EXACTLY on _parse_closer_move --
    same discipline, same reasoning, reproduced rather than approximated.

    UNDECLARED IS NOT VALUE_PROP 0. Value_prop 0 means "this comment is a
    deliberate perspective comment -- the generator ran THE PURCHASE CHECK,
    found no value proposition with real purchase on this post, and chose to
    challenge a common assumption instead of forcing a fit." That is a real
    editorial choice and gets counted like any other. None means "we do not
    know what this comment argued", and an unknown argument cannot be
    budgeted or histogrammed, only counted as undeclared.

    Conflating the two is the same live-outage shape _parse_closer_move's
    docstring describes: if the generator ever stops emitting the field, every
    comment in a batch would silently read as "deliberate perspective
    comment" instead of "unknown", masking an upstream break as a wave of
    editorial choices nobody made. Undeclared comments are therefore exempt
    from any budgeting and surface as "undeclared" in the run summary, which
    is the visible signal that something upstream broke."""
    raw = result.get("value_prop", None)
    if raw is None or isinstance(raw, bool):
        return None
    try:
        vp = int(float(raw))
    except (TypeError, ValueError):
        return None
    return vp if 0 <= vp <= 12 else None


def _parse_vp_anchor(result: dict) -> str:
    """PURE [#371]: the declared vp_anchor -- the verbatim post span the chosen
    value proposition hooks onto (THE PURCHASE CHECK) -- as a stripped string,
    or "" when the field is absent or not a string. Unlike _parse_value_prop
    there is no None/0 distinction to preserve: the anchor is only ever consumed
    by check_vp_anchor, which is a no-op for value_prop 0/None, so a missing
    anchor is simply the empty string. An empty anchor on a value_prop of 1-12
    is the very thing check_vp_anchor fails."""
    raw = result.get("vp_anchor", "")
    return raw.strip() if isinstance(raw, str) else ""


def _parse_vp_why_not(result: dict) -> str:
    """PURE [#377]: the declared vp_why_not -- the contrast, why the next-most-
    plausible value proposition(s) do not hook onto this post -- as a stripped
    string, or "" when absent or not a string. Same shape as _parse_vp_anchor:
    it is only ever consumed by check_vp_why_not, a no-op for value_prop 0/None,
    so a missing field is simply the empty string, which is exactly what
    check_vp_why_not fails for a declared value_prop of 1-12."""
    raw = result.get("vp_why_not", "")
    return raw.strip() if isinstance(raw, str) else ""


def _stance_pass(comment: str, row: dict, closer_move: int | None,
                 stance_system: str,
                 avoid: list[str] | None = None) -> tuple[str, int | None, bool]:
    """[#319] Enforcement step for P104/#366. Given a draft comment and its post,
    ask the model whether the closer PROJECTS a problem/goal the author never
    raised, or is a reflexive gap-probing question; if so, rewrite ONLY the closing
    move (anchored to the author's own words, or a plain statement close). Returns
    (comment, closer_move, rewritten) -- the rewrite plus its possibly-changed
    closing family and rewritten=True, or the inputs unchanged with False.

    FAIL-OPEN, and this is load-bearing: any transport/parse failure, a non-dict
    result, or a missing rewrite returns the ORIGINAL draft and move untouched,
    rewritten=False. So the pass being ON can never DROP or degrade a comment
    relative to it being OFF -- it can only rewrite a closer or leave the draft
    alone. (Contrast the generate/repair call at the ladder's core, where an API
    failure drops the post; here the draft in hand is already valid, so the safe
    direction is to keep it.)

    `avoid` is the saturated-closer opening list (from saturated_closers, the SAME
    A1 avoid-list the generator gets): the rewrite is told not to open its new
    closer with a stem already at the P57 reuse cap. Without it a rewrite could
    swap a projected closer for one that fails check_closer_novelty -- turning the
    pass into a CAUSE of P57 drops instead of a preventer (2026-09-15 review
    concern). It is a mechanical DIVERSITY guard on the opening words only; it does
    not touch the stance logic. P61-safe: a NEGATIVE (avoid) list, not an example.

    closer_move CAN change (a rewrite may switch the closing family), so it is
    re-declared from the stance result. The value proposition and its anchor are
    NOT re-declared here (the stance model is not asked to reason about the 12
    VPs); instead the CALLER treats value_prop as unknown after a rewrite -- see
    the `rewritten` handling in _generate_one and its provenance note."""
    post_text = row.get("Post_Text") or ""
    avoid_clause = (
        "\n\nWhen you rewrite the closer, do NOT open your closing sentence with "
        "any of these -- they are over-used in recent comments and a closer that "
        "opens with one is regenerated by a later gate [P57]: "
        + ", ".join(f'"{s}..."' for s in avoid)
        + ". Open your close a different way."
    ) if avoid else ""
    user = (
        "POST:\n" + post_text + "\n\nDRAFT COMMENT:\n" + comment + avoid_clause
        + "\n\nApply the stance-critique checks. Return the JSON object."
    )
    try:
        result = complete_json(stance_system, user, max_tokens=1500)
    except (anthropic.APIError, ValueError):
        return comment, closer_move, False   # fail-open: never worse than pass-off
    if not isinstance(result, dict):
        return comment, closer_move, False
    new_comment = (result.get("comment") or "").strip()
    if result.get("action") == "rewritten" and new_comment:
        new_move = _parse_closer_move(result)
        print(f"  [#319] stance pass rewrote closer: {row.get('Author_Name', '?')}")
        return new_comment, (new_move if new_move is not None else closer_move), True
    return comment, closer_move, False


def _generate_one(system: str, row: dict, max_cycles: int,
                  closer_counts: dict[str, int] | None = None,
                  family_counts: dict[int, int] | None = None,
                  allowance: int = 10 ** 6,
                  recent_families: list[int] | None = None,
                  recent_value_props: list[int] | None = None,
                  recent_thesis: list[bool] | None = None,
                  stance_critique: bool = False,
                  recent_style_comments: list[str] | None = None,
                  opener_counts: dict[str, int] | None = None,
                  verdict_repair: bool = False,
                  verdict_stats: dict | None = None,
                  p120_request: tuple[bool, str | None] | None = None,
                  p120_stats: dict | None = None,
                  run_shape_counts: dict[str, int] | None = None,
                  opening_move: tuple[str, str] | None = None,
                  middle_move: tuple[tuple[str, str], tuple[str, str]] | None = None,
                  after_focus: tuple[str, str] | None = None,
                  nudge_allowance: int | None = None
                  ) -> tuple[str | None, str, list[str], int | None, int | None, int, bool]:
    """Returns (comment, fail_note, mirrored_terms, closer_move, value_prop,
    retroactive_block_count, over_soft_at_accept) [#223: the 7th element].
    over_soft_at_accept is True when this comment passed every HARD check while
    over the SOFT length cap at some attempt (i.e. the soft_fallback path was
    taken). REPORT-ONLY, exactly like retroactive_block_count: it lets
    generate_comments summarise the soft cap's effect in p36_note and never
    affects accept, drop, or B4.
    The generator declares any P35-listed/technical term it used under the
    mirror exception; only it sees the post, so only it can make that call.
    Declarations are logged to the run summary (a rubric-required output) and
    honored by the mechanical check; undeclared banned words remain hard
    failures.

    It also declares its CLOSER FAMILY [P59, 1-8 per rubric 3e; 0 = deliberate
    no-closer]. Same reasoning as the mirror declaration: only the generator
    knows which rhetorical move it chose, and a classifier bolted on afterwards
    would just be guessing at it. The declaration is what makes semantic
    repetition capping possible at all -- Derek's point being that three
    differently-worded expertise-asks are one move, and it is the move that has
    to be capped, not the wording.

    It also declares its VALUE PROPOSITION [P67, 1-12 per rubric 2f; 0 =
    deliberate perspective comment]. Same reasoning again: only the generator
    has read the post, so only it can say what it chose to argue and why.
    Unlike closer_move, value_prop is NOT currently subject to any in-ladder
    budget or novelty check -- rubric 2f is explicit that VP spread is
    reported, not gated (P36/P59 precedent), so there is nothing here for it
    to be checked against. It rides through the ladder purely for provenance:
    the run summary and probe_generation.py are its only readers.

    Attempt ladder [P56]: generate -> REPAIR -> full regen, same total call
    budget as before (max_cycles + 1). Mechanical failures are deterministic
    and named, so the first retry is a minimal EDIT of the failing draft
    against a small static repair prompt (no rubric embed) -- an easier task
    than regenerating, and it preserves the content that already passed.
    Repair runs at most once, and only when a draft exists (an empty output
    has nothing to edit): if a minimal edit could not clear deterministic
    checks, the draft itself is the problem, so the fallback is a fresh
    generation with the failure feedback (the pre-P56 behavior).

    [P77] Repair is ALSO skipped -- even with a draft in hand -- when the
    failure that needs fixing is a closer-type one (check_closer_novelty or
    check_family_budget). See the comment directly above the `repairing =`
    assignment below for why.

    [P146] ONE exception to "at most once": when the LAST budgeted attempt was
    a fresh generation that came back hard-clean but still needs a never-drop
    fix (over the soft cap, a dash, a verdict opener, a P120 miss), the ladder
    grants exactly one extra attempt and spends it on a repair of that draft.
    Before P146 a full regen's output could never be repaired (repair ran only
    on attempt 1), so a long regen was queued long: the soft cap was a
    suggestion at the very attempt most likely to need it. Bounded: at most one
    extra call per comment, never granted after a repair, never for a hard
    failure (those still drop on the original budget)."""
    feedback = ""
    draft = ""                       # last failing draft (repair input)
    draft_mirrored: list[str] = []
    draft_move: int | None = None
    draft_vp: int | None = None
    draft_vp_anchor: str = ""       # [#371] the draft's declared purchase anchor
    draft_vp_why_not: str = ""      # [#377] the draft's declared contrast
    # [P77] True when the PREVIOUS attempt's draft failed because it needs a
    # different closer/family, not a merely-different wording of the one it
    # already has. Set from the previous attempt's novelty/budget results
    # (see the end of the loop body), not from string-matching feedback text.
    draft_needs_new_closer: bool = False
    retroactive_block_count = 0
    # [#221, from #220] A hard-clean draft that is over the SOFT length cap.
    # Held so the ladder can keep trying to shorten it without ever treating
    # it as a hard failure or a drop candidate -- see the `hard_ok` branch
    # below and the terminal fallback after the loop.
    soft_fallback: tuple[str, list[str], int | None, int | None] | None = None
    # [C1, #319] over_soft_at_accept must report the SOFT CAP alone. soft_fallback
    # is now also set for a banned-dash draft (C1 routes it through the same
    # never-drop repair path), so `soft_fallback is not None` would over-count the
    # soft-cap telemetry with dash-only comments. This flag is set ONLY when the
    # soft cap actually engaged, and is what the 7th return value carries.
    over_soft_seen: bool = False
    # [P120] Pool membership is taken from the FIRST attempt that declares it and
    # kept, so a repair or regen cannot flip whether the move applies mid-ladder.
    p120_pool_decl: bool | None = None
    p120_wanted = bool(p120_request and p120_request[0])
    p120_phrase = p120_request[1] if p120_wanted else None
    p120_clause = (P120_REQUEST_CLAUSE.format(conn=p120_conn_clause(p120_phrase))
                   if p120_wanted else "")
    # [P146] The budget is max_cycles + 1 attempts, plus at most ONE extra
    # repair attempt (see the docstring); `limit` grows by one when granted.
    limit = max_cycles + 1
    extra_repair_granted = False
    soft_repair_due = False
    attempt = -1
    while True:
        attempt += 1
        if attempt >= limit:
            break
        # [P77] D1: repair is contradiction-bound on a closer-type failure.
        # prompts/repair_system.md tells the repair pass to preserve the
        # draft's closer/wording wherever a failure does not force a change,
        # and explicitly: "NEVER change the closing move... carry over the
        # original closer_move number unchanged." check_closer_novelty (P57
        # scaffold reuse) and check_family_budget (P59 closer family) are the
        # two checks that fail PRECISELY BECAUSE the closer/move must change --
        # repair is structurally incapable of satisfying them, so sending a
        # closer-type failure through repair just burns attempt 1 of 3 on a
        # task the repair prompt forbids, leaving one real retry (attempt 2,
        # full regen) instead of two. Triggering case: Actions run
        # `31253262662` on 2026-08-08 -- a B4 halt where all 15 of 15 drops
        # carried a P57 closer-novelty failure and 6 of those 15 also carried
        # a P59 family-budget failure.
        #
        # Repair remains the right FIRST move for every failure it was
        # actually built for -- word count, dashes, banned vocabulary, opener
        # structure -- which are genuinely minimal edits that never touch the
        # closer, so this gate only removes the one case repair could not
        # have honestly satisfied anyway.
        repairing = ((attempt == 1 or soft_repair_due) and bool(draft)
                     and not draft_needs_new_closer)
        soft_repair_due = False
        if repairing:
            call_system = REPAIR_SYSTEM_PATH.read_text(encoding="utf-8")
            user = (
                f"Your draft LinkedIn comment failed these mechanical checks: {feedback}.\n\n"
                f"Draft:\n{draft}\n\n"
                "Edit the draft MINIMALLY to fix exactly those failures. Preserve the "
                "wording, angle, and closer everywhere a failure does not force a change. "
                'Return JSON: {"comment": "...", "mirrored_terms": [...], "closer_move": N, '
                '"value_prop": N, "vp_anchor": "...", "vp_why_not": "..."} '
                f"-- carry over your original mirror declarations {draft_mirrored} for any "
                f"term still present, and carry over closer_move {draft_move}, value_prop "
                f"{draft_vp}, vp_anchor {draft_vp_anchor!r}, and vp_why_not "
                f"{draft_vp_why_not!r} unchanged (a minimal edit does not change which "
                f"value proposition the comment argues, the post span it hooks onto, or "
                f"why the alternatives do not)."
            )
        else:
            call_system = system
            # [A1, #319] Hand the generator the closer openings that are ALREADY
            # saturated in the census, so it avoids a guaranteed P57 drop on
            # attempt 0 instead of discovering each dead stem via a paid regen
            # (the ratchet's spend+drop cost). Production-only, exactly like the
            # regen-feedback suffix: appended here in _generate_one, NOT in the
            # shared build_generation_user contract, so the offline harnesses
            # (#358) still measure the prompt unchanged. The gate
            # (check_closer_novelty) is untouched -- this only lets generation
            # dodge it up front; a stem that slips through still fails exactly as
            # before. Capped so a pathological census cannot bloat the prompt;
            # saturated_closers sorts worst-first, so the cap keeps the most
            # over-used openings. P61-safe: a NEGATIVE (avoid) list, not an
            # example to copy.
            avoid = saturated_closers(closer_counts or {})[:15]
            avoid_clause = (
                "\n\nAVOID opening your closing sentence with any of these -- they "
                "are over-used in recent comments, so a closer that opens with one "
                "is regenerated [P57]: "
                + ", ".join(f'"{s}..."' for s in avoid)
                + ". Open your close a different way."
            ) if avoid else ""
            # [B, #319] Report-only opener telemetry also supplies a negative
            # avoid-list. It prevents a known saturated opener without turning
            # the heuristic into a regeneration/drop gate.
            opener_avoid = saturated_openers(opener_counts or {})[:15]
            opener_avoid_clause = (
                "\n\nAVOID opening the COMMENT with any of these over-used "
                "recent opening bigrams [B, #319]: "
                + ", ".join(f'"{stem}..."' for stem in opener_avoid)
                + ". Choose a post-fitting opening mode instead."
            ) if opener_avoid else ""
            # [P59, 2026-11-26] Tell the generator up front which closer
            # families THIS run can no longer take (at the allowance, or a
            # third in a row). P59 is advisory since P101/#247, so a full
            # family used to surface only as an UNPREVENTED line after the
            # fact (family 8 at 5x against 4 on 2026-11-25). The set is derived
            # from check_family_budget itself, so the clause and the gate
            # cannot disagree (since P140 the clause may be stricter by one
            # drop of slack, never looser). No extra call, no drop: P101 is
            # untouched.
            # ALSO sent when P120 is requested [2026-11-26]: omitting it there
            # let family 1 reach 4x against 2 (live 2026-11-25), because a
            # requested post that is not in the pool writes its normal closer
            # with no family guidance. The P120 closer itself is carved out
            # in the wording, so the two clauses do not contradict.
            # P61-safe: a negative list of family numbers.
            # [P140] The clause uses the tighter of the real allowance and the
            # one-drop-slack nudge_allowance (see the row loop in
            # generate_comments); the hard check further down keeps `allowance`.
            clause_allowance = (min(allowance, nudge_allowance)
                                if nudge_allowance is not None else allowance)
            full_families = [
                f for f in range(0, 9)
                if not check_family_budget(f, family_counts or {}, clause_allowance,
                                           recent_families or []).ok]
            family_clause = (
                "\n\nCLOSER FAMILIES ALREADY FULL this run [P59]: "
                + ", ".join(f"family {f}" for f in full_families)
                + (". Unless you write the P120 closer requested below, do not "
                   "close with any of them" if p120_wanted else
                   ". Do not close with any of them")
                + "; pick the best-fitting other family."
            ) if full_families else ""
            # [P122, 2026-11-26] Name the constructions the recent comments
            # already used (run_shapes, a stated proxy). [P125] The counts are
            # the newest-8 window of the style memory above, not this run alone.
            # The rule itself is generation_system.md's CONVERSATIONAL PURPOSE
            # AND VARIETY; this clause supplies the evidence and points there,
            # it states no new rule. Nudge only: no gate, no regen, so it cannot
            # feed B4. P61-safe: a negative description of a shape, not text.
            used_shapes = saturated_run_shapes(run_shape_counts or {})
            # [P133] The durability after focus is the one slot that asks for
            # the lasts-after-it-ends point, so it is not nudged away there.
            if after_focus and after_focus[0] == "durability":
                used_shapes = [s for s in used_shapes if s != "persistence_after_end"]
            run_shape_clause = (
                "\n\nCONSTRUCTIONS ALREADY USED in the recent comments [P122]: "
                + "; ".join(RUN_SHAPE_LABELS[s] for s in used_shapes)
                + ". Per CONVERSATIONAL PURPOSE AND VARIETY, do not use them in this "
                  "comment; build it a different way."
            ) if used_shapes else ""
            # [P128] The code-assigned opening move (see the P128 block at the
            # top of this module). Nudge only, never checked, never regenerated.
            opening_move_clause = (OPENING_MOVE_CLAUSE.format(desc=opening_move[1])
                                   if opening_move else "")
            # [P129] The code-assigned contribution + ending (P129 block above).
            # Placed BEFORE p120_clause, which its precedence line points at.
            # [P142] A statement ending while family 0 is full gets the
            # amended ending (STATEMENT_ENDING_FAMILY0_FULL above).
            ending_desc = middle_move[1][1] if middle_move else ""
            if middle_move and middle_move[1][0] == "statement" and 0 in full_families:
                ending_desc = STATEMENT_ENDING_FAMILY0_FULL
            middle_move_clause = (MIDDLE_MOVE_CLAUSE.format(contrib=middle_move[0][1],
                                                            ending=ending_desc)
                                  if middle_move else "")
            # [P133] The code-assigned after focus (P133 block above).
            after_clause = after_focus_clause(after_focus)
            # [#358] The first-attempt message is the shared contract; dynamic
            # negative memory, avoid clauses, and regen feedback are production-only.
            user = (
                build_generation_user(row)
                + build_recent_style_memory(recent_style_comments or [])
                + avoid_clause
                + opener_avoid_clause
                + family_clause
                + run_shape_clause
                + opening_move_clause
                + middle_move_clause
                + after_clause
                + p120_clause
                + (
                    f"\n\nPrior draft failed mechanical checks: {feedback}. Fix those specifically."
                    if feedback else ""
                )
            )
        try:
            result = complete_json(call_system, user, max_tokens=2000)
        except (anthropic.APIError, ValueError) as exc:
            # Transport/parse failure that survived the SDK's own retries
            # [per-batch isolation, 2026-07-22]: drop THIS post immediately --
            # a hard error will repeat, so burning the repair/regen budget on
            # it is waste -- and let the batch continue. If the API is down
            # for most of the batch, >50% dropped trips B4 after survivors
            # are queued: the systemic case stays loud with no new machinery.
            return (None, f"API failure: {type(exc).__name__}: {str(exc)[:120]}",
                    [], None, None, retroactive_block_count, over_soft_seen)
        comment = (result or {}).get("comment", "").strip() if isinstance(result, dict) else ""
        # [C1/#319] Normalize em/en dashes deterministically before checks.
        # This closes the measured dash leak without spending an extra model call
        # or changing the regeneration/drop budget. The later dash gate remains a
        # defensive fallback if another dash-like path is introduced.
        if BANNED_DASH_RE.search(comment):
            comment = BANNED_DASH_RE.sub("-", comment)
        mirrored = result.get("mirrored_terms", []) if isinstance(result, dict) else []
        mirrored = [m for m in mirrored if isinstance(m, str)]
        closer_move = _parse_closer_move(result if isinstance(result, dict) else {})
        value_prop = _parse_value_prop(result if isinstance(result, dict) else {})
        if p120_pool_decl is None:
            p120_pool_decl = _parse_p120_pool(result if isinstance(result, dict) else {})
            if p120_pool_decl is not None and p120_stats is not None:
                p120_stats["pool"] = p120_pool_decl
        vp_anchor = _parse_vp_anchor(result if isinstance(result, dict) else {})
        vp_why_not = _parse_vp_why_not(result if isinstance(result, dict) else {})
        # [P77] D2: 0 is a real declaration, not "undeclared". Family 0 means
        # a deliberate no-closer comment and value_prop 0 means a deliberate
        # perspective comment -- both documented in _parse_closer_move's and
        # _parse_value_prop's own docstrings ("UNDECLARED IS NOT FAMILY 0...
        # a live outage"). `not closer_move`/`not value_prop` is True for a
        # legitimately-redeclared 0 as well as for a genuinely missing field,
        # because 0 is falsy in Python -- so a repair call that correctly
        # re-declared 0 had that declaration silently overwritten by the
        # draft's (possibly non-zero) move/prop. Only an ACTUAL absence
        # (None) should fall back to the draft's value.
        if repairing and closer_move is None:
            closer_move = draft_move   # repair must not change the move
        if repairing and value_prop is None:
            value_prop = draft_vp      # repair must not change the argument
        if repairing and not vp_anchor:
            # [#371] A minimal edit rarely re-quotes; inherit the draft's
            # purchase anchor. Repair never runs on an anchor FAILURE (that
            # sets draft_needs_new_closer below, forcing a full regen), so the
            # inherited anchor was already grounded -- carrying it keeps the
            # value proposition and its post span aligned across the edit.
            vp_anchor = draft_vp_anchor
        if repairing and not vp_why_not:
            # [#377] Same as vp_anchor: a minimal edit rarely re-derives the
            # contrast, so inherit the draft's. Repair never runs on a why-not
            # FAILURE (it joins draft_needs_new_closer below, forcing a full
            # regen), so the inherited contrast was already spoken.
            vp_why_not = draft_vp_why_not
        if repairing and not mirrored:
            # A minimal edit rarely re-declares; inherit the draft's mirror
            # list (extra declarations are harmless -- the check only uses
            # them to skip banned words actually present in the text).
            mirrored = list(draft_mirrored)
        if not comment:
            feedback = "empty output"
            draft = ""               # nothing to repair
            continue
        # [#319] Stance-critique pass: enforce P104/#366 on EVERY fresh generation
        # (attempt 0 AND full regens), before any gate. `not repairing` is the
        # condition: repair (attempt 1, a minimal edit) never changes the closer,
        # so its output was already stance-checked as the pre-repair draft and
        # needn't be re-checked; but a FULL REGEN produces a brand-new draft whose
        # closer can re-project, so it gets its own pass -- this closes the
        # attempt-0-only gap the 2026-09-15 review flagged (a regen could otherwise
        # re-introduce the exact projection the pass exists to stop). Running before
        # the gates means a projected/reflexive closer is fixed BEFORE it becomes a
        # P57/anchor failure that burns the regen budget (the "dodge the drop up
        # front" logic, one level up at the whole-closer stance). Cost: one extra
        # call per fresh generation (so a row that regens twice pays two); bounded
        # by the same max_cycles budget. A rewrite still flows through every gate
        # below, so a bad rewrite fails exactly as a bad draft would. Fail-open in
        # _stance_pass, so this is never worse than OFF.
        if stance_critique and not repairing:
            comment, closer_move, _rewritten = _stance_pass(
                comment, row, closer_move,
                STANCE_CRITIQUE_SYSTEM_PATH.read_text(encoding="utf-8"),
                avoid=saturated_closers(closer_counts or {})[:15])
            if _rewritten:
                # PROVENANCE [#319, review 2026-09-15]: a closer rewrite may drop
                # the language that carried the declared value proposition, so the
                # draft's value_prop / vp_anchor / vp_why_not can no longer be
                # trusted to describe the SHIPPED comment. Rather than persist a
                # possibly-stale label (and feed it into recent_value_props
                # diversity budgeting), mark the argument UNKNOWN -- exactly the
                # _parse_value_prop philosophy that "an unknown argument cannot be
                # budgeted." value_prop None makes check_vp_anchor/check_vp_why_not
                # no-ops (they gate only 1-12) and keeps the comment out of the VP
                # budget tail; the body grounding the original draft passed is kept
                # by the prompt ("keep the opening and concrete specifics"), so no
                # grounded VP is being smuggled through -- we simply stop asserting
                # one we can no longer verify. closer_move IS re-declared (above).
                value_prop, vp_anchor, vp_why_not = None, "", ""
        # [P70] post_text is REQUIRED here: a mirror declaration is honored
        # only where the post demonstrably uses the term. Dropping this
        # argument returns the whole mirror mechanism to trust-me and nothing
        # else would fail, so tests_logic.py asserts this call site by source.
        check = check_comment(comment, set(mirrored), post_text=row.get("Post_Text") or "")
        novelty = check_closer_novelty(comment, closer_counts or {})
        budget = check_family_budget(closer_move, family_counts or {}, allowance,
                                     recent_families or [])
        # [P77] Retroactive-block diagnostic, REPORT-ONLY: never gates,
        # never affects budget.ok/the accept condition/drops. Counts the case
        # where check_family_budget just failed a comment whose family was
        # ALREADY past its allowance before this attempt even started -- i.e.
        # the ceiling was exceeded retroactively by previously-accepted
        # comments in this batch, as distinct from the legitimate at-ceiling
        # case (counts == allowance, which check_family_budget also fails,
        # correctly, on THIS comment reaching the ceiling itself). Mirrors
        # check_family_budget's own `counts.get(move, 0) >= allowance` test,
        # against the exact same family_counts/allowance this attempt used,
        # but strictly-greater to isolate the retroactive-only case.
        if not budget.ok and closer_move is not None and \
                (family_counts or {}).get(closer_move, 0) > allowance:
            retroactive_block_count += 1
        # [P73] The ARGUMENT's recency gate, beside the closing move's. Both are
        # inside the ladder for check_family_budget's stated reason: a run-level
        # audit could only reject finished comments, and rejecting enough of
        # them to fix a concentrated batch pushes the drop rate into B4.
        vp_budget = check_value_prop_budget(value_prop, recent_value_props or [])
        # [#371] THE PURCHASE CHECK, mechanical: a declared value proposition
        # (1-12) must name a verbatim span of the post it hooks onto, or it is
        # regenerated -- told to quote a real line or declare value_prop 0.
        # Inside the ladder for the same reason vp_budget is (a post-batch audit
        # could only reject finished comments). value_prop 0/None are no-ops
        # (check_vp_anchor). post_text is REQUIRED here exactly as it is for the
        # mirror check; tests_logic.py asserts this call site by source.
        anchor = check_vp_anchor(value_prop, vp_anchor, post_text=row.get("Post_Text") or "")
        # [#377] CONTRASTIVE forcing, spoken: a declared value proposition (1-12)
        # must name why the next-most-plausible VPs do NOT hook onto this post,
        # or it is regenerated. Same ladder placement, disposition, and post_text
        # requirement as check_vp_anchor; value_prop 0/None are no-ops. The
        # teeth are STRUCTURAL (the contrast must be produced) -- whether it is
        # honest is not checkable here and is not this gate's call. tests_logic.py
        # asserts this call site by source.
        whynot = check_vp_why_not(value_prop, vp_why_not, post_text=row.get("Post_Text") or "")
        # [P74] The house thesis as vocabulary -- one layer beneath the value
        # proposition, because P73 moved the LABEL (VP1 100% -> 59%) and the
        # verifier's wording-reuse flag rate did not move with it (94%).
        # [P120] A code-requested P120 closer MUST use the visibility vocabulary,
        # so it is exempt from the P74 thesis budget (Derek 2026-09-26). It is
        # still RECORDED in the thesis history by generate_comments, so it cannot
        # flood the comments after it.
        p120_effective = p120_wanted and p120_pool_decl is True
        thesis = (CheckResult(ok=True, failures=[]) if p120_effective
                  else check_thesis_budget(comment, recent_thesis or []))
        # [P101, #247] P59 closer-FAMILY concentration is ADVISORY: budget.ok is
        # deliberately NOT in hard_ok, so a draft whose only fault is a repeated
        # closer family is accepted (queued) rather than force-regenerated to
        # escape the family and, on exhaustion, dropped. Same move P71 made to the
        # verifier -- guide, don't gate. `budget` is still COMPUTED above and stays
        # live in two places on purpose:
        #   - it rides into `feedback` and `draft_needs_new_closer` below, so a
        #     draft that ALSO fails a real hard check still carries the "use a
        #     different closing move" nudge into its (already-happening) regen --
        #     the "guiding" half of the ask -- and P77's rule that a family nudge
        #     only ever reaches a full regen, never a contradictory repair, holds
        #     unchanged;
        #   - it feeds the report-only telemetry (retroactive_block_count above,
        #     the UNPREVENTED line in generate_comments).
        # A family repeat can no longer, by itself, make _generate_one return None,
        # so it can no longer feed the B4 >50% drop tripwire in run(). The spend
        # cap is unchanged: the ladder is still bounded by max_cycles (regen_max_
        # cycles + 1), and a clean-but-repeated-family draft now passes on attempt
        # 1 instead of being regenerated to escape the family, so this is same-or-
        # cheaper, never a new loop. SCOPE [#247]: only the P59 closer FAMILY
        # loses its gate. novelty (P57 scaffold), vp_budget (P73 argument) and
        # thesis (P74) stay hard -- they are distinct rails with their own patches
        # and their own justifications, and #247 is about the closer-family
        # ratchet alone.
        # [#371] anchor.ok is HARD (unlike the P101 closer-family advisory): an
        # ungrounded value proposition is exactly the rationalized fit the
        # purchase check exists to stop, so it forces a regen and, on exhaustion,
        # a drop -- the same disposition as vp_budget/novelty/thesis. The
        # feedback names value_prop 0 as the honest alternative, so the regen
        # converges on a genuine perspective comment far more often than a drop.
        # [#377] whynot.ok is HARD, same rail as anchor.ok: an unspoken contrast
        # is the manufactured-problem tell the vp_anchor probe left uncured.
        hard_ok = (check.ok and novelty.ok and vp_budget.ok and thesis.ok
                   and anchor.ok and whynot.ok)
        soft = over_soft_length(comment)
        # [C1, #319] The em/en-dash rule-5 flag now GATES via the repair pass.
        # It was report-only (rule5_flags), so dashes leaked to the live account
        # (11.3% of the 2026-09-19 census). A dash is a trivially repairable
        # cosmetic AI-tell (repair_system.md permits replacing it with a period,
        # comma, or parentheses; [P149] the fix text below asks for a period or
        # comma only, since parenthetical asides became a run habit), so it
        # routes a hard-clean draft through the SAME
        # never-drop fallback path the soft cap uses -- NOT into hard_ok, NOT into
        # the drop set. A dash that repair cannot strip is QUEUED with the dash,
        # never dropped, so this adds no new B4 exposure at cap 45 >> supply.
        has_dash = bool(BANNED_DASH_RE.search(comment))
        # [P119] Verdict opener: a hard-clean draft whose FIRST sentence is a
        # verdict about the post takes the SAME never-drop fallback path as the
        # soft cap and the dash -- NOT hard_ok, NOT the drop set -- so it costs a
        # repair call, never supply. Off (report-only downstream) when the
        # verdict_opener_repair_enabled kill switch is FALSE.
        verdict_shape = verdict_opener(comment) if verdict_repair else None
        if verdict_shape and verdict_stats is not None:
            verdict_stats["seen"] = True
        # [P120] Connection language only where code put it, and the requested
        # closer's structure -- routed through the SAME never-drop repair path.
        p120c = check_p120(comment, p120_effective, p120_phrase if p120_effective else None)
        if hard_ok and soft is None and not has_dash and not verdict_shape and p120c.ok:
            # short enough, hard-clean, AND dash-free -- accept fast path. [#223]
            # over_soft_seen is True here iff an earlier attempt was over the SOFT
            # cap (the dash-only fallback does NOT set it -- [C1, #319]), which is
            # exactly the over_soft_at_accept signal (a comment shortened by repair).
            return (comment, "", mirrored, closer_move, value_prop,
                    retroactive_block_count, over_soft_seen)
        if hard_ok:
            # [#221, from #220 | C1, #319] Every HARD check passed but the draft
            # is over the SOFT cap and/or carries a banned dash. Do NOT accept yet
            # and do NOT drop: record this hard-clean draft as a queueable
            # fallback and route it through the ladder to fix it minimally. A
            # named target drives the repair pass (#222); draft_needs_new_closer
            # is False here (novelty/budget passed), so attempt 1 repairs.
            soft_fallback = (comment, mirrored, closer_move, value_prop)
            fixes = []
            if soft is not None:
                over_soft_seen = True   # [C1] soft-cap telemetry: soft ONLY, not dash
                fixes.append(f"shorten to at most {COMMENT_SOFT_MAX_WORDS} words (currently {soft})")
            if has_dash:
                fixes.append(DASH_REPAIR_FIX)
            if verdict_shape:
                fixes.append(VERDICT_OPENER_FIX.format(shape=verdict_shape))
            if not p120c.ok:
                fixes.append(P120_FIX.format(fails="; ".join(p120c.failures)))
            feedback = "; ".join(fixes)
            draft, draft_mirrored, draft_move, draft_vp = comment, mirrored, closer_move, value_prop
            draft_vp_anchor = vp_anchor
            draft_vp_why_not = vp_why_not
            draft_needs_new_closer = False
            # [P146] The last budgeted attempt was a FRESH generation that came
            # back hard-clean but unfixed: grant one extra attempt and make it a
            # repair. Not after a repair (that minimal edit already had its go),
            # and only once per comment. The `not extra_repair_granted` guard and
            # the `soft_repair_due = False` reset above are DEFENSIVE: today the
            # extra attempt is always a repair (draft is this hard-clean comment
            # and draft_needs_new_closer is False), so `not repairing` alone
            # already bounds the ladder and mutation testing cannot tell either
            # one apart (equivalent mutants). They stay so that a future change
            # which lets the extra attempt be a fresh call cannot loop forever.
            if attempt == limit - 1 and not repairing and not extra_repair_granted:
                extra_repair_granted = True
                limit += 1
                soft_repair_due = True
            continue
        feedback = "; ".join(check.failures + novelty.failures + budget.failures
                             + vp_budget.failures + thesis.failures + anchor.failures
                             + whynot.failures)
        draft, draft_mirrored, draft_move, draft_vp = comment, mirrored, closer_move, value_prop
        draft_vp_anchor = vp_anchor
        draft_vp_why_not = vp_why_not
        # [P77] D1 continued: this attempt's closer-type failures decide
        # whether attempt+1 is allowed to repair. novelty/budget are the two
        # checks whose failure means the closer/move itself must change, so
        # a failure from either one disqualifies repair for the next attempt.
        # [#371] An anchor failure joins them: repair is a minimal edit that
        # preserves the argument, so it structurally cannot re-ground an
        # ungrounded value proposition (the honest fix is a real quote or a
        # switch to value_prop 0, both of which change the argument) -- sending
        # it through repair would burn an attempt on a task repair forbids.
        # [#377] A why-not failure joins them for the same reason as anchor:
        # repair preserves the argument, so it cannot supply a contrast the
        # draft never reasoned (the honest fix is to produce the why-not or
        # switch to value_prop 0) -- route it to a full regen, not repair.
        draft_needs_new_closer = (bool(novelty.failures) or bool(budget.failures)
                                  or bool(anchor.failures) or bool(whynot.failures))
    # [#221, from #220] Ladder exhausted. A hard-clean-but-over-soft fallback
    # is QUEUED, never dropped -- so a stubborn length overage costs no
    # supply and never enters the B4 >50% set. Only a genuine hard failure
    # (no fallback) drops.
    if soft_fallback is not None:
        c, m, mv, vp = soft_fallback
        return c, "", m, mv, vp, retroactive_block_count, over_soft_seen
    return None, feedback, [], None, None, retroactive_block_count, False


def _failure_histogram(dropped: list[str]) -> str:
    """PURE [P56]: 'Author: rule1; rule2' drop notes -> 'rule1 x2, rule2 x1',
    most frequent first. This string rides in the B4 exception message, so the
    runbook's B4 Check step (find the dominant rule) works from Run_Log notes
    alone -- pre-P56 the crash destroyed every per-drop reason."""
    counts: dict[str, int] = {}
    for note in dropped:
        _, _, rules = note.partition(": ")
        for rule in filter(None, (r.strip() for r in rules.split(";"))):
            counts[rule] = counts.get(rule, 0) + 1
    return ", ".join(f"{r} x{n}" for r, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def next_queue_id() -> int:
    values = sheets.get_values(QUEUE.col("Queue_ID"))
    ids = [int(float(v[0])) for v in values if v and str(v[0]).strip().replace(".", "").isdigit()]
    return (max(ids) + 1) if ids else 1


def _plan_queue_rows(entries: list[dict], start_qid: int, date_added: str,
                     hold_note: str = "") -> list[list]:
    """PURE: build the queue rows for append, exactly len(QUEUE_COLUMNS) wide.
    No I/O (start_qid and date_added are injected), so the column layout and
    Queue_ID sequencing are unit-testable. Date_Added = the day the row is
    CREATED (per Derek, 2026-07-22) — not the Scrape_Date, because
    backlog/reset rows generate days after their post was scraped.
    Closer_Move [P59] = the closer family the generator declared, column Z.
    Human_Review_Notes [P71] = column AA, always blank here: it is the human's
    retrospective column and no automated stage ever writes it.
    Assigned_Account [2026-08-05] = column AB, always blank here: generation is
    account-BLIND on purpose (one shared voice, Brent's decision 2026-08-05), so
    it has no basis on which to pick an account and does not guess. Blank means
    "no preference -- the poster picks."
    Posted_By_Account [2026-08-05] = column AC, always blank here: it is written
    by the poster on a successful post and by nothing else.
    Scoring_Rubric_Version [#293] = column AD, the SCORING arm stamp carried from
    the source Scored Posts row (row["Scoring_Rubric_Version"]) so the live queue
    can be sliced by arm without a phase-2 re-migration. The literal
    row below must stay in step with QUEUE_COLUMNS — write_queue passes
    expected_width=len(QUEUE_COLUMNS) to append_rows, so a mismatch raises at
    append time rather than shifting a column silently.
    hold_note [P131] = Posted_Status at creation, blank by default. A non-blank
    "Skipped: ..." value makes the row born ineligible for posting
    (ledger.eligible requires a blank Posted_Status), so a live test run's rows
    can never reach LinkedIn, with no window between append and a later mark.
    See check_hold_note for what it may contain."""
    check_hold_note(hold_note)
    out_rows = []
    qid = start_qid
    for e in entries:
        row = e["row"]
        out_rows.append([
            qid, row["Post_URL"], row["Author_Name"], row["Author_Headline"],
            e["comment"], row["F1_Score"], row["F2_Score"], row["F3_Score"],
            row["F4_Score"], row["F5_Score"], row["Total_Score"], row["ACTION"],
            RUBRIC_VERSION,
            "Pass",                     # mechanical gate passed to get here
            "",                         # Auto_Check_Detail
            escalation_reason(row),     # audit metadata only
            "", "", "", "",             # Reviewer_* : verifier fills these next
            hold_note, "",              # Posted_Status [P131 hold], Posted_At
            "Not_Synced",
            "",                         # Posted_Comment_ID
            date_added,
            "" if e.get("closer_move") is None else e["closer_move"],  # Closer_Move [P59]
            "",                         # Human_Review_Notes [P71] — human-only
            "",                         # Assigned_Account [2026-08-05] — poster picks
            "",                         # Posted_By_Account [2026-08-05] — poster writes
            # Scoring_Rubric_Version [#293] — the SCORING arm stamp, carried from
            # the Scored Posts row so the queue can be sliced by arm from day one.
            # DISTINCT from RUBRIC_VERSION (col M above), which is the COMMENT
            # rubric. Blank if the source row predates the stamp (legacy rows).
            row.get("Scoring_Rubric_Version", ""),
            # Discovery_Source [#347] — the SOURCING axis, carried from the Scored
            # Posts row so the queue slices by keyword-vs-profile from day one.
            # Blank if the source row predates the column (legacy rows).
            row.get("Discovery_Source", ""),
        ])
        qid += 1
    return out_rows


HOLD_PREFIX = "Skipped: "


def check_hold_note(hold_note: str) -> None:
    """PURE guard [P131]: a hold note must be blank (no hold) or a "Skipped: "
    value. Skipped is the one Posted_Status family that is terminal for
    candidacy (ledger.eligible), never counts as posted (counts_as_posted is
    Posted only) and never feeds B2 (only "Failed: " does). Anything else
    is refused: "Posted" would consume cap slots for comments that never
    landed, "posting" is the crash sentinel, "Failed: " feeds B2."""
    if hold_note and not (hold_note.startswith(HOLD_PREFIX) and hold_note[len(HOLD_PREFIX):].strip()):
        raise ValueError(f"hold_note must start with {HOLD_PREFIX!r} and name a reason, got {hold_note!r}")


def _plan_status_writes(entries: list[dict]) -> list[dict]:
    """PURE: batchUpdate payload marking each source row Comment_Status=Queued."""
    return [
        {"range": SCORED.cell("Comment_Status", e["row"]["_sheet_row"]), "values": [[CS_QUEUED]]}
        for e in entries
    ]


def _plan_expiry_writes(rows: list[dict]) -> list[dict]:
    """PURE: batchUpdate payload marking staleness-dropped rows terminal (#2B).
    W:X per row = Comment_Status + Suppression_Reason together -- the same
    status+reason pairing scoring uses for Suppressed_* rows. Safe to pair
    unconditionally: expired rows were eligible (blank/Not_Queued), so X is
    empty -- suppression and expiry are mutually exclusive by the state machine."""
    reason = f"Past Engage_Before at generation {date.today().isoformat()}"
    return [
        {"range": SCORED.span("Comment_Status", "Suppression_Reason", r["_sheet_row"]),
         "values": [[CS_EXPIRED, reason]]}
        for r in rows
    ]


def mark_expired(rows: list[dict]) -> int:
    """CS_EXPIRED write (#2B): dead rows leave the eligible pool instead of
    being re-read and re-dropped by every future cycle. Called by run() ONLY
    -- the funnel stays read-only so previews/estimates never write. Runs
    BEFORE generation, deliberately: if generation crashes, the marks are
    already down and the backlog still shrinks -- the anti-doom-loop property
    of the FM-1 recalibration compounds instead of requiring a clean cycle.
    (On an FM-1 halt nothing is marked: the raise precedes this call, and a
    halted cycle's view of the sheet is untrusted by definition.)"""
    if not rows:
        return 0
    sheets.batch_update_values(_plan_expiry_writes(rows))
    return len(rows)


def write_queue(entries: list[dict], cfg: Config, hold_note: str = "") -> int:
    """Queue rows + Comment_Status=Queued write-back on Scored Posts.

    The write-backs are now ONE batchUpdate (was one update call per entry:
    N -> 1 write request). Order is unchanged and deliberate: append the queue
    rows first, then mark the source rows Queued.

    KNOWN WINDOW (pre-existing, narrowed but NOT closed by batching): if the
    append succeeds and the write-back does not, those source rows still read
    as eligible and next cycle regenerates them -> duplicate queue rows.
    Batching shrinks this from a partial per-row state to one atomic call, but
    the real fix is a regen guard (skip a row that already has a queue entry for
    its Post_URL, regardless of Comment_Status) -- tracked as a separate change,
    deliberately not bundled here."""
    sheets.verify_header(QUEUE_TAB, QUEUE_COLUMNS)
    out_rows = _plan_queue_rows(entries, next_queue_id(), now_et().date().isoformat(), hold_note)
    written = sheets.append_rows(QUEUE_TAB, out_rows, expected_width=len(QUEUE_COLUMNS))
    sheets.batch_update_values(_plan_status_writes(entries))
    return written


def eligible_funnel(*, catch_fm1: bool = False) -> tuple[list[dict], dict]:
    """THE eligibility funnel, defined ONCE:
    read_eligible -> staleness_filter -> gist_flag -> filter_inflight.

    Three callers share it -- run(), the run_stage3_5 preview, and the cost
    estimator -- so adding a filter is one edit and a preview can no longer
    drift from what run() actually processes. That drift has bitten this
    pipeline three times (staleness once, the regen guard twice), each time as
    a preview/estimate overstating the batch.

    catch_fm1=False (run): a same-day FM-1 halt MUST propagate and stop the
    cycle -- it is the upstream-timing tripwire.
    catch_fm1=True (previews/estimates): report it via breakdown["fm1_halted"]
    and continue on the fresh rows, so a read-only run always produces a report.

    Prints NOTHING. Callers own their messaging because it differs by context:
    the estimator's FM-1 note carries a "--live is not safe" warning the
    preview's does not, and flattening them here would lose that warning.

    Returns (workable, breakdown) with every count a caller reports."""
    candidates = read_eligible()
    fm1_halted, fm1_detail = False, ""
    try:
        fresh, expired_rows = staleness_filter(candidates)
    except RuntimeError as exc:
        if not catch_fm1:
            raise
        fm1_halted, fm1_detail = True, str(exc)
        today = date.today()
        fresh, expired_rows = [], []
        for r in candidates:
            eb = parse_date(r["Engage_Before"])
            if eb is None or eb < today:
                expired_rows.append(r)
            else:
                fresh.append(r)

    gist_flagged = sum(1 for r in fresh if gist_flag(r))
    workable = [r for r in fresh if not gist_flag(r)]
    # Regen guard: never regenerate a post that already has an undecided queue
    # row (closes the write_queue append/write-back window -> no duplicates).
    workable, inflight_skipped = filter_inflight(workable, read_inflight_keys())
    return workable, {
        "candidates": len(candidates),
        "expired_skipped": len(expired_rows),
        # Rows, not just a count: run() terminal-marks these (#2B). The funnel
        # itself stays read-only so previews/estimates inherit the data without
        # inheriting the write.
        "expired_rows": expired_rows,
        "gist_flagged": gist_flagged,
        "inflight_skipped": inflight_skipped,
        "fm1_halted": fm1_halted,
        "fm1_detail": fm1_detail,
    }


# [B, #319] Generation pacing. margin and floor are JUDGMENT MARGINS, not
# measurements -- same status as run_log.SCRAPE_VOLUME_TRIP_FRACTION and
# apify_client.B7_HEADROOM. The mechanism they serve: survivors are
# closer-DIVERSITY-bound (feeding 39 rows vs 15 both yield ~11 survivors -- the
# P57 ceiling caps them regardless of batch size), so any row fed past that
# ceiling cannot survive; it is generated, fails P57, and is DROPPED, paying its
# full regen budget for nothing (and its Scored Posts row stays Not_Queued, so
# next cycle re-reads and re-pays it). Feeding only slightly more than recently
# survived converts those doomed-but-paid rows into never-attempted held_back
# rows: same rows carry forward, $0 spent this cycle. This does NOT change how
# many post (survivors are diversity-bound below the limit) -- only the waste.
#
# margin 1.3: feed 30% more than the recent median survivor count, so the
# score-sorted top rows have headroom and a mild upswing (or A1 raising the
# survival rate) is not throttled. floor 20: a spiral guard -- the limit must
# stay above the observed survivor ceiling (~11-20) so survivors are never
# LIMIT-bound (which would feed the median down into a throttle spiral), and it
# is also >= realistic posting throughput so the poster is never starved.
# Re-tune both once post-A1 survival rates have accumulated in Run_Log; they are
# starting guesses, not calibrated.
GEN_LIMIT_MARGIN = 1.3
GEN_LIMIT_FLOOR = 20


def _median(xs: list[int]) -> float:
    """PURE: median of a non-empty list; 0.0 for an empty one."""
    s = sorted(xs)
    n = len(s)
    if n == 0:
        return 0.0
    mid = n // 2
    return float(s[mid]) if n % 2 else (s[mid - 1] + s[mid]) / 2


def limit_from_survivors(recent: list[int], cap: int,
                         margin: float = GEN_LIMIT_MARGIN,
                         floor: int = GEN_LIMIT_FLOOR,
                         min_history: int = run_log.GEN_LIMIT_MIN_HISTORY) -> int:
    """PURE [B, #319]: how many top-scored rows to feed generation this cycle,
    given `recent` survivor counts (oldest-first) and the daily post `cap`.

    COLD START: fewer than min_history usable cycles -> return `cap` unchanged.
    A thin Run_Log and a genuinely low survivor rate are indistinguishable, so
    fail OPEN to the pre-B behaviour (feed the full cap) rather than throttle a
    pipeline we cannot yet measure -- the same fail-open default the scrape
    volume floor takes below its own MIN_HISTORY.

    Otherwise: round(margin * median(recent)), clamped to [floor, cap]. Always
    <= cap (never generates more than one ET day can post) and always >= floor
    (the spiral guard). See the module constants above for why margin and floor
    are what they are."""
    if len([x for x in recent]) < min_history:
        return cap
    target = round(margin * _median(recent))
    return max(floor, min(cap, target)) if floor <= cap else cap


def recommended_limit(cfg: Config) -> int:
    """[B, #319] The paced generation limit for THIS cycle: read recent survivor
    counts from Run_Log and size the batch to them (limit_from_survivors). Reads
    only; fail-open on a Sheets error -- a pacing metric must never abort the
    cycle, so any transport failure falls back to the full daily cap (pre-B
    behaviour), exactly the cold-start default.

    [Option 2, #319] When cfg.pacing_enabled is False (an operator set the Config
    cell to FALSE), pacing is OFF: feed the full daily_post_cap every cycle and
    do not even read the survivor history. This drains the standing candidate
    pool faster at the cost of the higher regen-drop spend the pacing was there
    to save -- a deliberate operator choice. Checked BEFORE the reader so pacing
    OFF is a true no-op with no Sheets read to fail on."""
    if not cfg.pacing_enabled:
        return cfg.daily_post_cap
    try:
        recent = run_log.recent_generated_counts()
    except Exception:  # noqa: BLE001 -- pacing is best-effort; never lose the cycle
        return cfg.daily_post_cap
    return limit_from_survivors(recent, cfg.daily_post_cap)


def run(cfg: Config, limit: int | None = None, hold_note: str = "") -> dict:
    # Both tabs this stage writes by derived position. QUEUE is appended to
    # (write_queue re-checks it there, immediately before the append). SCORED is
    # OVERWRITTEN by position in two places -- mark_expired's W:X spans and
    # write_queue's Comment_Status marks -- and had no check on any path: on the
    # daily cycle queue_sync.run happens to verify SCORED first, but
    # run_stage3_5.py --live calls generation.run() BEFORE either verifier.run
    # or queue_sync.run, so those writes went out unverified there.
    # [P131] Refuse a bad hold note before ANY write or paid call, not at append
    # time after generation has been spent.
    check_hold_note(hold_note)
    sheets.verify_schemas(SCORED, QUEUE)
    # catch_fm1=False: a same-day staleness halt must stop the cycle, not be
    # reported and stepped over.
    workable, funnel = eligible_funnel()
    # #2B: terminal-mark the dead rows BEFORE generation (see mark_expired).
    # Deliberately BEFORE the limit: expiry is about a row being dead, which has
    # nothing to do with how many rows this particular run chooses to generate.
    # A limited run must still bury every corpse it walks past, or the same dead
    # rows are re-read and re-dropped on every subsequent run forever.
    expired_marked = mark_expired(funnel["expired_rows"])
    # [2026-08-02] OPTIONAL CEILING on how many rows one invocation generates.
    # None (the default, and what main.py's daily cycle passes) means no ceiling
    # and behaviour is byte-for-byte what it was before this parameter existed.
    #
    # Why it exists: the operator pause ran from July with pipeline_enabled TRUE,
    # so Scored Posts accumulated a backlog that reached 107 eligible rows. Two
    # things break at that size, and neither is a generation problem:
    #   1. verify_batch() sends EVERY pending comment in ONE call at
    #      max_tokens=4000 and hard-requires an exact-length array back
    #      (verifier.py). 107 objects does not reliably fit, and a truncated
    #      response raises rather than degrading -- AFTER generation has been
    #      paid for. This is the "single-call backlog" entry in
    #      docs/comment_defect_register.md, whose own text predicted exactly
    #      this trigger: "becomes one if the pause runs long with generation on."
    #   2. A first look at comments under a new rubric wants ~20 to read, not
    #      107 to skim.
    # The ceiling is the cheap half of the fix and touches nothing else. The real
    # fix is chunking verify_batch, which must land before any UNBOUNDED run --
    # a limit is a bound on this invocation, not a repair of the defect.
    #
    # read_eligible() sorts by Total_Score descending and every filter since has
    # preserved order, so a limit takes the highest-scoring N -- the rows that
    # would have posted first anyway. That is the right slice for "what does this
    # pipeline actually put out", and the wrong slice for sampling the score
    # range; say which one you wanted before reading the output.
    held_back = 0
    if limit is not None and limit < len(workable):
        held_back = len(workable) - limit
        workable = workable[:limit]
    prior_counts, prior_texts = read_prior_closers()
    prior_openers: dict[str, int] = {}
    for _, recent_comment in prior_texts:
        for sig in opener_signature(recent_comment):
            prior_openers[sig] = prior_openers.get(sig, 0) + 1
    generate_args = [workable, cfg, prior_counts, prior_texts]
    if "prior_openers" in generate_comments.__code__.co_varnames:
        generate_args.append(prior_openers)
    # [P120] Rotation state: loaded from the Config runtime key when the kill
    # switch is ON (getattr: an offline fake cfg lacks it and stays off), saved
    # back after the batch. A save failure is logged, never raised -- losing the
    # counter costs rate accuracy for one cycle, not the cycle.
    p120_rot = (load_p120_rotation(getattr(cfg, "raw", {}) or {})
                if getattr(cfg, "p120_enabled", False) else None)
    p120_before = dict(p120_rot) if p120_rot is not None else None
    generate_kwargs = {}
    if p120_rot is not None and "p120_rotation" in generate_comments.__code__.co_varnames:
        generate_kwargs["p120_rotation"] = p120_rot
    # [P128] Opening-move cursor, same load/save discipline as P120 above.
    open_rot = (load_opening_move_rotation(getattr(cfg, "raw", {}) or {})
                if getattr(cfg, "opening_move_rotation_enabled", False) else None)
    open_before = dict(open_rot) if open_rot is not None else None
    if open_rot is not None and "opening_rotation" in generate_comments.__code__.co_varnames:
        generate_kwargs["opening_rotation"] = open_rot
    # [P129] Contribution/ending cursor, same load/save discipline.
    mid_rot = (load_middle_move_rotation(getattr(cfg, "raw", {}) or {})
               if getattr(cfg, "middle_move_rotation_enabled", False) else None)
    mid_before = dict(mid_rot) if mid_rot is not None else None
    if mid_rot is not None and "middle_rotation" in generate_comments.__code__.co_varnames:
        generate_kwargs["middle_rotation"] = mid_rot
    entries, dropped, mirror_log, p36_note, family_note, vp_note = generate_comments(
        *generate_args, **generate_kwargs)
    if p120_rot is not None and p120_rot != p120_before:
        try:
            config_mod.set_value(P120_ROTATION_KEY, json.dumps(p120_rot, sort_keys=True),
                                 note="P120 rotation counters (orchestrator-managed; do not hand-edit).")
        except Exception as exc:  # noqa: BLE001 - counter loss must not fail the cycle
            family_note += f" | P120 rotation save failed ({type(exc).__name__}: {exc})"
    if open_rot is not None and open_rot != open_before:
        try:
            config_mod.set_value(OPENING_MOVE_ROTATION_KEY, json.dumps(open_rot, sort_keys=True),
                                 note="P128 opening-move rotation (orchestrator-managed; do not hand-edit).")
        except Exception as exc:  # noqa: BLE001 - cursor loss must not fail the cycle
            family_note += f" | P128 rotation save failed ({type(exc).__name__}: {exc})"
    if mid_rot is not None and mid_rot != mid_before:
        try:
            config_mod.set_value(MIDDLE_MOVE_ROTATION_KEY, json.dumps(mid_rot, sort_keys=True),
                                 note="P129 middle-move rotation (orchestrator-managed; do not hand-edit).")
        except Exception as exc:  # noqa: BLE001 - cursor loss must not fail the cycle
            family_note += f" | P129 rotation save failed ({type(exc).__name__}: {exc})"
    written = write_queue(entries, cfg, hold_note) if entries else 0
    # B4 AFTER the queue write, deliberately [P56]: the survivors passed the
    # same deterministic checks the failures flunked, so discarding them
    # protected nothing and re-billed them the next cycle (the 2026-07-22 run
    # burned 9 paid survivors this way). Queue what passed, THEN report.
    #
    # [#433, 2026-09-11] B4 is REPORT-ONLY: it used to `raise RuntimeError` here.
    # That aborted the cycle before Stage 4 (verifier) and Stage 5 (sync) ran in
    # main.daily, so the clean survivors this line just queued never became
    # postable and posting halted WITH the failed cycle (ET 2026-09-09..10: three
    # cycles running daily_post_cap=45 against ~11-30 distinct posts dropped >50%
    # on P57 scaffold/#371 vp_anchor rejections, stranding 49 verified-never
    # survivors). A >50% drop is a diversity/supply-exhaustion signal -- lossy,
    # not dangerous: nothing bad posts, the survivors are clean. So it now takes
    # the SAME disposition the scrape-volume floor and B7 already use for
    # lossy-not-dangerous conditions: run() returns b4_tripped/b4_detail,
    # main.daily alerts and records "B4" in Run_Log, and the cycle proceeds --
    # the survivors verify, sync and post. The spend cap is unchanged (the ladder
    # is still bounded by max_cycles); only the blast radius shrinks from "whole
    # cycle + posting outage" to "one alert". The histogram is preserved verbatim
    # in b4_detail so nothing is lost from the Run_Log note.
    b4_tripped = bool(workable) and len(dropped) / len(workable) > 0.5
    b4_detail = (
        f"B4: regeneration exhaustion dropped {len(dropped)} of {len(workable)} "
        f"comments after queueing {written} survivors; rule split: "
        f"{_failure_histogram(dropped)}"
    ) if b4_tripped else ""
    return {
        "candidates": funnel["candidates"],
        "expired_skipped": funnel["expired_skipped"],
        "expired_marked": expired_marked,
        "gist_flagged": funnel["gist_flagged"],
        "inflight_skipped": funnel["inflight_skipped"],
        # Rows that were workable and were NOT attempted because of the ceiling.
        # 0 whenever limit is None. Reported so a short run cannot be mistaken
        # for a thin backlog -- those rows stay eligible for the next run.
        "held_back": held_back,
        "generated": len(entries),
        "dropped": dropped,
        "queued": written,
        # [#433] B4 regeneration-exhaustion signal, report-only. b4_tripped is
        # True when >50% of the batch dropped; b4_detail carries the same
        # "dropped N of M ... rule split: <histogram>" string the old raise
        # used, or "" when clean. main.daily reads these to alert + record the
        # breaker without aborting the cycle.
        "b4_tripped": b4_tripped,
        "b4_detail": b4_detail,
        "mirror_exceptions": mirror_log,
        "p36_note": p36_note,
        "family_note": family_note,
        "vp_note": vp_note,
        "entries": entries,
    }
