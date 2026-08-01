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

COST. Live, billed, Anthropic. ONE arm x N posts = N generation calls (not
2N -- there is no baseline arm to double it). The rubric is cached after the
first call. Nothing runs until PROBE_CONFIRM=yes -- a dry run prints the plan
and exits.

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
from src.generation import GEN_SYSTEM_PATH, P46_WHITELIST, RUBRIC_PATH, eligible_funnel
from src.mechanical_checks import _sentences, check_comment

MODEL = os.environ.get("PROBE_MODEL", "claude-opus-4-8")
MAX_TOKENS = 2000
N_DEFAULT = 3

# Results land in a DEDICATED tab, never in a pipeline tab and never in
# Derek's Data Dashboard. Nothing in src/ reads Generation_Probe, so the
# orchestrator's state machine cannot see these rows: no Comment_Status, no
# queue ids, no Run_Log semantics. Same posture as test_stem_ablation.py's
# Stem_Ablation tab, and for the same reason.
RESULTS_TAB = "Generation_Probe"
RESULTS_HEADER = [
    "Probe_ID", "Run_At", "Rubric_Version", "Commit_SHA", "Post_URL",
    "Author_Name", "Generated_Comment", "Closer_Family_Declared",
    "Closer_Family_Name", "Mech_Result", "Words", "Sentences",
    "Longest_Sentence_Words", "Shortest_Sentence_Words",
    "Post_Has_Meeting_Language", "Comment_Has_Meeting_Language",
    "Meeting_Vocab_IMPORTED", "Register_Opens_Declarative",
    "Register_Tentative_Markers", "Active_Rule_Labels",
    "Hidden_System_Named", "Hits_The_Mark", "Reviewer_Notes",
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
# owns updating this dict in the same patch -- it is not wired to check_
# surfaces() or any other automated pin on purpose, because those pins catch
# DRIFT BETWEEN SURFACES, not staleness of this description of what is live.
#
# Last hand-verified: 2026-07-31, against rubric v1.14 / RUBRIC_VERSION and
# prompts/generation_system.md as they stand at this commit (P65 stage 2 of
# 3, P66 stage 3 of 3; see rubrics/comment_rubric_v1_14.md's changelog row
# for the full text each phrase below compresses).
ACTIVE_RULE_LABELS_ASOF = "2026-07-31"
ACTIVE_RULE_LABELS = [
    ("P62", "four verifier tests promoted"),
    ("P63", "Derek's family purposes"),
    ("P64", "family-8 obstacle framing"),
    ("P65", "hidden-system principle"),
    ("P65", "register rule"),
    ("P65", "sentence cap+floor REMOVED"),
    ("P66", "families 4/5/6/7 renamed (move, not subject)"),
    ("P66", "verifier v5 -> v6, un-recalibrated"),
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


def mech_result_string(text: str, mirrored_terms=None) -> tuple[bool, str]:
    """Runs the real check_comment() and returns (ok, result_string).
    result_string is "PASS" or "FAIL: <rule>; <rule>...", NEVER a bare
    boolean -- test_stem_ablation.py shipped exactly this defect (kept
    res.ok, discarded res.failures), and the whole point of this column is
    attributing a mechanical failure to the rule that caused it, not just
    recording that one fired. mirrored_terms is passed through to
    check_comment because production (src/generation.py) does the same --
    without it, a legitimately author-mirrored technical word (P35 exception)
    would misattribute a FAIL to a rule the comment did not actually break."""
    res = check_comment(text, mirrored_terms=mirrored_terms)
    if res.ok:
        return True, "PASS"
    return False, "FAIL: " + "; ".join(res.failures)


def build_system() -> str:
    """Working-tree prompt + rubric, single arm, current commit. No baseline
    arm exists in this script -- see the module docstring for why. The
    substitution is asserted, same discipline test_stem_ablation.py's
    build_system() uses, so a renamed '{{RUBRIC}}' placeholder fails loudly
    here instead of silently shipping a comment with no rubric at all."""
    template = GEN_SYSTEM_PATH.read_text(encoding="utf-8")
    rubric_text = RUBRIC_PATH.read_text(encoding="utf-8")
    substituted = template.replace("{{RUBRIC}}", rubric_text)
    if "{{RUBRIC}}" in substituted or len(substituted) <= len(template):
        raise ValueError(
            "build_system: '{{RUBRIC}}' substitution did not happen -- "
            "refusing to send a system prompt with no rubric in it."
        )
    return substituted


def build_user(row: dict) -> str:
    """Production's contract VERBATIM (P46 whitelist only). Same payload
    shape as test_stem_ablation.py's build_user -- `closer_move`, not an
    invented key, is what the model actually emits."""
    payload = {k: row.get(k, "") for k in P46_WHITELIST}
    return (
        "Write ONE comment for this post per the rubric. Return JSON: "
        '{"comment": "...", "mirrored_terms": ["<any technical/banned-list '
        "word you used ONLY because the post itself uses it (P35 mirror "
        'exception); empty list if none>"], "closer_move": <the closing '
        "family 1-8 from the CLOSERS rule that you actually used, or 0 if "
        'the comment deliberately ends without a closer>}\n\n'
        + "\n".join(f"{k}: {v}" for k, v in payload.items())
    )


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


def build_probe_row(probe_id: int, run_at: str, commit_sha: str, post_row: dict,
                    comment: str, fam_raw: object, mirrored_terms=None) -> list:
    """Assembles ONE Generation_Probe row, in RESULTS_HEADER order. Kept as
    its own function (rather than inlined in main's loop) so the row-width
    assertion in main() has one call site to check against len(RESULTS_HEADER)."""
    fam_declared, fam_name = resolve_closer_family(fam_raw)
    mech_ok, mech_str = mech_result_string(comment, mirrored_terms)
    stats = sentence_stats(comment)
    post_text = post_row.get("Post_Text", "") or ""
    post_meet = has_meeting_language(post_text)
    comment_meet = has_meeting_language(comment)
    imported = meeting_vocab_imported(post_meet, comment_meet)
    declarative = opens_declarative(comment)
    tmarks, tphrases = tentative_marker_count(comment)
    return [
        probe_id, run_at, RUBRIC_VERSION, commit_sha,
        post_row.get("Post_URL", ""), post_row.get("Author_Name", ""),
        comment, fam_declared, fam_name, mech_str,
        stats["words"], stats["sentences"], stats["longest"], stats["shortest"],
        "Yes" if post_meet else "No", "Yes" if comment_meet else "No",
        "Yes" if imported else "No",
        "Yes" if declarative else "No",
        f"{tmarks} ({', '.join(tphrases)})" if tphrases else "0",
        active_rule_labels_string(),
        "", "", "",  # Hidden_System_Named, Hits_The_Mark, Reviewer_Notes: human
    ]


def main() -> int:
    n = int(os.environ.get("PROBE_N", N_DEFAULT))
    commit_sha = _resolve_sha()

    print("GENERATION PROBE -- single arm, working tree, live billed calls.")
    print(f"  Reads candidates read-only; writes ONLY to the '{RESULTS_TAB}' tab.")
    print(f"  rubric={RUBRIC_PATH.name} ({RUBRIC_VERSION})  prompt={GEN_SYSTEM_PATH.name}")
    print(f"  commit={commit_sha}  model={MODEL}  posts={n}  -> {n} generation calls")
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
    run_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    probe_rows: list[list] = []
    mech_pass = 0
    mech_fail_rules: collections.Counter = collections.Counter()
    imported_count = 0
    declarative_count = 0
    fam_counts: collections.Counter = collections.Counter()

    print("\n" + "=" * 78)
    print("THE COMMENTS -- full text, with computed labels, one per post.")
    print("=" * 78)
    for i, row in enumerate(rows, 1):
        try:
            resp = _send(system=system, user=build_user(row), model=MODEL,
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
        mirrored = set(obj.get("mirrored_terms") or [])
        probe_id = i
        prow = build_probe_row(probe_id, run_at, commit_sha, row, comment,
                               fam_raw, mirrored)
        probe_rows.append(prow)

        fam_declared, fam_name = prow[7], prow[8]
        mech_str = prow[9]
        post_meet, comment_meet, imported = prow[14], prow[15], prow[16]
        declarative = prow[17]
        tentative = prow[18]

        fam_counts[fam_declared] += 1
        if mech_str == "PASS":
            mech_pass += 1
        else:
            for rule in mech_str[len("FAIL: "):].split("; "):
                mech_fail_rules[rule] += 1
        if imported == "Yes":
            imported_count += 1
        if declarative == "Yes":
            declarative_count += 1

        print(f"\n--- post {i} ({row.get('Author_Name', '')} -- "
              f"{row.get('Post_URL', '')}) ---")
        print(f"  {comment}")
        print(f"  closer_family: {fam_declared} ({fam_name})")
        print(f"  mech: {mech_str}")
        print(f"  words={prow[10]} sentences={prow[11]} "
              f"longest={prow[12]} shortest={prow[13]}")
        print(f"  post_meeting_language={post_meet}  "
              f"comment_meeting_language={comment_meet}  "
              f"meeting_vocab_IMPORTED={imported}")
        print(f"  register_opens_declarative={declarative}  "
              f"tentative_markers={tentative}")

    print("\n" + "=" * 78)
    print("SUMMARY")
    print("=" * 78)
    print(f"  comments produced: {len(probe_rows)} of {len(rows)} attempted")
    print(f"  family spread: {dict(sorted(fam_counts.items(), key=str))}")
    print(f"  mechanical: {mech_pass} PASS / {len(probe_rows) - mech_pass} FAIL")
    if mech_fail_rules:
        print("    fail attribution:")
        for rule, cnt in mech_fail_rules.most_common():
            print(f"      {cnt}x  {rule}")
    print(f"  meeting vocab IMPORTED (comment has it, post does not): "
          f"{imported_count} of {len(probe_rows)}")
    print(f"  register opens declaratively (proxy, see opens_declarative "
          f"docstring): {declarative_count} of {len(probe_rows)}")

    print("\n" + "-" * 78)
    print(f"N={len(probe_rows)} comment{'s' if len(probe_rows) != 1 else ''} is a "
          f"LOOK, not a measurement. No rate, percentage or trend claim is")
    print("supportable from this batch size -- this is not the Stem_Ablation A/B, ")
    print("there is no baseline arm, and nothing above should be read as a rate.")
    print("-" * 78)

    try:
        # Self-provisioning: the probe owns this tab outright, so it creates it
        # rather than making a human transcribe 23 column names by hand -- every
        # writer here appends BY POSITION, so one mistyped header shifts every
        # label a column left and yields a provenance table that looks right and
        # lies. Idempotent; verifies the header when the tab already exists.
        if sheets.ensure_tab(RESULTS_TAB, RESULTS_HEADER):
            print(f"  created tab '{RESULTS_TAB}' with a {len(RESULTS_HEADER)}-column header")
        written = sheets.append_rows(RESULTS_TAB, probe_rows, expected_width=len(RESULTS_HEADER))
        print(f"\nLogged {written} rows to '{RESULTS_TAB}'.")
        print("  Hidden_System_Named, Hits_The_Mark and Reviewer_Notes are BLANK "
              "for the reviewer to fill in.")
    except Exception as exc:  # noqa: BLE001 -- billed work must survive a sheet failure
        print(f"\nSHEET LOG FAILED ({type(exc).__name__}: {exc}).")
        print("  The results are NOT lost -- the full text is printed above.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
