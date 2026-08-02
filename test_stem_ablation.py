"""A/B ablation: generate the SAME posts with and without the closer stems.

P61 removed the eight worked closer examples on Derek's decision, backed by a
measurement of what got COPIED (good-example text reproduced 15 times, banned
text ~0). That measurement is about the arm we are leaving. It says nothing
about the arm we are entering. The specific risk P60's symmetric-examples
remedy was reaching for is that without exemplars the closers go FLAT, and the
07-26 finding recorded that "flatness is not visible in any metric currently
logged." This harness makes the part of it that IS measurable, measurable.

GENERALIZED BEYOND P61 (see STEM_AB_BASE_REF etc. below): an arm is a
(generation prompt, rubric) PAIR, both resolvable from a git ref or the
working tree, not a rubric alone. P61 was a rubric-only change; P62, P63 and
P64 changed prompts/generation_system.md AND the rubric together, so a
baseline arm for THOSE patches must pin both files at the same ref or it
silently holds the prompt constant and measures only the rubric's share of
the change. The P61-era default refs (WITH_REF/WITH_PATH) still exist
unchanged below so re-running the ORIGINAL P61 comparison keeps working.

WHAT THIS MEASURES -- diversity and copying:
  1. STEM REUSE. Does the output reproduce the rubric's own removed examples?
     THIS METRIC IS P61-SPECIFIC. It scores reuse of the eight worked closer
     examples P61 deleted, and only speaks to that question. The WITH arm
     (v1.8, STEM_AB_WITH_REF) should show some reuse; the WITHOUT arm is
     trivially zero because the text is not in its prompt. That asymmetry is
     not a finding, it is the control -- if the WITH arm shows ~0 reuse on
     this batch, the batch is too small or too unlike the 07-26 corpus to
     speak to P61 at all, and the rest of the numbers should be read with
     that in mind. THIS WARNING APPLIES ONLY WHEN THE BASELINE ARM IS THE
     P61 PIN. For any other baseline (e.g. the P62-64 comparison this harness
     was generalized for), BOTH arms are expected to score ~0 on stem reuse
     by construction -- neither arm's rubric carries v1.8's examples -- and
     that near-zero result is not evidence about anything; the harness prints
     an explicit note to that effect at runtime rather than leaving a future
     reader to misapply this paragraph to a run it was never written for.
  2. SELF-SIMILARITY. Pairwise difflib ratio over closing sentences WITHIN each
     arm. This is the decisive one, and it can refute P61: if removing the
     examples makes the batch MORE self-similar, the model replaced our
     template with one of its own (P60's second finding, the "distance between
     X and Y" frame that appeared in no prompt anywhere) and the removal
     backfired.
  3. FAMILY SPREAD. How many of the eight get used, and the top family's share.
     P60 predicted examples make unused families reachable; measured over 62
     comments they did not. This is the same question asked in reverse.
  4. MECHANICAL PASS RATE via the real check_comment().

WHAT THIS CANNOT MEASURE -- quality. "Flat", "reads like Derek", "worth
posting" are human judgments and this harness does not attempt them. It can
tell you the closers are more varied; it cannot tell you they are better.
Derek's eye remains the instrument for that, and a clean result here is
permission to show him a batch, not a substitute for doing so.

STATISTICAL HONESTY. Generation is single-shot per post at API-default
temperature, so each arm is ONE draw. n posts averages within a draw but does
not make the between-arm difference reproducible. Treat a small gap as noise.
The verifier's --stability harness exists because exactly this assumption bit
us before; if the result is marginal, re-run rather than reporting it.

COST. Live, billed, Anthropic. 2 arms x N posts = 2N generation calls at
production settings. The rubric (~24k tokens) is cached per arm after the
first call, so the marginal call is cheap, but the first call of each arm is
not. Nothing runs until STEM_AB_CONFIRM=yes -- a dry run prints the plan and
the estimate and exits.

SHEET ACCESS. Reads candidates read-only through the real eligible_funnel().
WRITES results to one dedicated tab, `Stem_Ablation`, and nowhere else -- never
to Scored Posts, Comment_Review_Queue, Run_Log or Config, never write_queue(),
and never to Derek's Data Dashboard, which is a curated metrics layout that
appended rows would wreck. Nothing under src/ reads Stem_Ablation, so these rows
carry no Comment_Status, no queue id and no Run_Log semantics: the orchestrator's
state machine cannot see them. Never touches Apify.

THE REVIEW IS BLIND. Each row assigns one arm to Comment_A and the other to
Comment_B at random, with the mapping in the last column. A column headed
with either arm's label (e.g. "WITHOUT stems", or a P62-64 run's baseline/head
label) would tell the reviewer which one to prefer before they read a word,
and a human quality judgment is the only thing this test exists to produce.
Fill Preference first, read the key after. This holds regardless of which
labels STEM_AB_BASE_LABEL/STEM_AB_HEAD_LABEL resolve to -- the randomisation
in build_review_rows is what does the blinding, not the label text.

CONFIG. STEM_AB_WITH_REF/STEM_AB_MODEL/STEM_AB_N/STEM_AB_CONFIRM are the
original P61 knobs. STEM_AB_BASE_REF, STEM_AB_BASE_GEN and STEM_AB_BASE_RUBRIC
pin the baseline arm's (generation prompt, rubric) pair to one commit; the
head arm is always the working tree. STEM_AB_BASE_LABEL/STEM_AB_HEAD_LABEL
override the console/sheet labels -- set them whenever the refs being
compared are not self-evident from the defaults.

Run:  STEM_AB_N=20 STEM_AB_CONFIRM=yes python test_stem_ablation.py
"""
from __future__ import annotations

import collections
import difflib
import itertools
import json
import os
import random
import re
import subprocess
import sys
from datetime import datetime, timezone

sys.path.insert(0, ".")
from src import sheets
from src.claude_api import _FENCE_RE, _send
from src.generation import (GEN_SYSTEM_PATH, P46_WHITELIST, RUBRIC_PATH,
                            _rubric_for_model, eligible_funnel)
from src.mechanical_checks import _closer_sentence, _sim_norm, check_comment

# The WITH-stems rubric is read from git rather than kept as a fixture: the
# stems are the thing P61 deleted, and re-adding a copy to the working tree to
# test their absence would put them back on disk where a future grep -- or a
# future careless RUBRIC_PATH -- can find them. One source of truth, in history.
#
# PINNED TO A SHA, not to `master`, for two independent reasons, both verified
# rather than assumed:
#   1. `master` is not a local ref in CI. actions/checkout with fetch-depth: 0
#      creates refs/remotes/origin/*, not local branches, so `git show master:`
#      resolves fine on a developer box and fails in the workflow.
#   2. `master` MOVES. The moment P61 merges, master's tree contains the
#      v1.9-named rubric file and no v1_8.md at all, so any branch-name ref
#      breaks exactly when this harness becomes most useful -- immediately after
#      the change it exists to evaluate.
# 891dc7d is master's tip before the P61 rename and is the last commit whose
# tree carries the stems. Override with STEM_AB_WITH_REF only to test a
# different baseline, and give a SHA, not a branch name.
WITH_REF = os.environ.get("STEM_AB_WITH_REF", "891dc7d6569e83de7beda22bb0bf7b0cc1af01e4")
WITH_PATH = "rubrics/comment_rubric_v1_8.md"

# GENERALIZED BASELINE, for P62-64 (and beyond): an arm is a (generation
# prompt, rubric) PAIR, not a rubric alone. P61 was a rubric-only change, so
# holding generation_system.md constant across both arms was correct FOR THAT
# COMPARISON. P62, P63 and P64 hand-edited generation_system.md and the
# rubric TOGETHER (see check_closer_family_names's docstring in
# src/surface_preflight.py for one drift those patches produced); a run that
# still pins the current-tree prompt into the "baseline" arm would silently
# hold half the actual change constant and measure only the rubric's share of
# it. STEM_AB_BASE_REF/_GEN/_RUBRIC below let the baseline arm pull BOTH
# files from one commit, same mechanism as WITH_REF/WITH_PATH above.
#
# 707d009 is the last commit before the P62/P63/P64 prompt+rubric work began.
# Verify before trusting it: `git show 707d009:prompts/generation_system.md |
# head -5` and `git show 707d009:rubrics/comment_rubric_v1_9.md | head -5`
# both resolve as of this writing.
#
# THE RUBRIC FILE WAS RENAMED across these patches -- v1_9 -> v1_10 -> v1_11
# -> v1_12 -- so the baseline rubric path is NOT RUBRIC_PATH's current name.
# Getting this wrong does not silently pass: `git show <ref>:<wrong path>`
# fails loudly (see git_show's own error message below), but get the SHA
# right and the WRONG PATH and you will not know until that failure -- there
# is no path here that succeeds silently on a bad guess.
BASE_REF = os.environ.get("STEM_AB_BASE_REF", "707d009")
BASE_GEN_PATH = os.environ.get("STEM_AB_BASE_GEN", "prompts/generation_system.md")
BASE_RUBRIC_PATH = os.environ.get("STEM_AB_BASE_RUBRIC", "rubrics/comment_rubric_v1_9.md")

# Labels are P61-specific by default (matching the historical WITH/WITHOUT
# framing above) but MUST be overridden for a P62-64-style run, or the sheet
# columns and console output lie about what is being compared. Derived from
# config rather than hardcoded so a future ref change cannot leave a stale
# label describing a comparison that is no longer the one running.
BASE_LABEL = os.environ.get("STEM_AB_BASE_LABEL", f"baseline @ {BASE_REF}")
HEAD_LABEL = os.environ.get("STEM_AB_HEAD_LABEL", "working tree (current)")

MODEL = os.environ.get("STEM_AB_MODEL", "claude-opus-4-8")
MAX_TOKENS = 2000
N_DEFAULT = 12
SIM_FLAG = 0.60  # same threshold check_semantic_novelty ships with

# Results land in a DEDICATED tab, never in a pipeline tab and never in Derek's
# Data Dashboard (which is a curated metrics layout -- appending rows to it would
# clobber the thing it is for). Nothing in src/ reads Stem_Ablation, so the
# orchestrator's state machine cannot see these rows: no Comment_Status, no queue
# ids, no Run_Log semantics. That is what makes writing here safe in a way that
# writing to Scored Posts or Comment_Review_Queue would not be.
RESULTS_TAB = "Stem_Ablation"
RESULTS_HEADER = [
    "Run_ID", "Post_Index", "Author_Name", "Post_URL", "Post_Snippet",
    "Comment_A", "Comment_B", "Preference (A/B/Tie)", "Reviewer_Notes",
    "A_Move", "B_Move", "A_Mech", "B_Mech", "A_StemReuse", "B_StemReuse",
    "KEY_Arm_A (read AFTER judging)",
]


def build_review_rows(run_id: str, rows: list[dict], a: dict, b: dict) -> list[list]:
    """One row per post, both arms side by side, ARM ASSIGNMENT RANDOMISED.

    The blinding is the point. A column headed "WITHOUT stems" tells the
    reviewer which answer they are supposed to prefer before they have read a
    word, and the only question this test exists to answer is a human quality
    judgment. So each row independently assigns one arm to column A and the
    other to B, and the mapping goes in the LAST column, to be read after the
    Preference cell is filled.

    Seeded on run_id so a half-written run can be rebuilt with the same layout;
    a human cannot infer the assignment from the seed, which is all the
    blinding needs.
    """
    rng = random.Random(run_id)
    out: list[list] = []
    for idx in sorted(set(a["by_post"]) | set(b["by_post"])):
        src = rows[idx - 1] if 0 < idx <= len(rows) else {}
        a_first = rng.random() < 0.5
        first, second = (a, b) if a_first else (b, a)
        key = a["label"] if a_first else b["label"]
        out.append([
            run_id, idx,
            src.get("Author_Name", ""), src.get("Post_URL", ""),
            (src.get("Post_Text", "") or "")[:300],
            first["by_post"].get(idx, "(no draft)"),
            second["by_post"].get(idx, "(no draft)"),
            "", "",  # Preference and Notes: the reviewer's columns, left empty
            first["moves"].get(idx, ""), second["moves"].get(idx, ""),
            first["mech"].get(idx, ""), second["mech"].get(idx, ""),
            f"{first['stem'].get(idx, 0.0):.2f}", f"{second['stem'].get(idx, 0.0):.2f}",
            key,
        ])
    return out


def git_show(ref: str, path: str) -> str:
    r = subprocess.run(["git", "show", f"{ref}:{path}"],
                       capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        raise RuntimeError(f"git show {ref}:{path} failed -- {r.stderr.strip()}. "
                           f"In CI this usually means fetch-depth was not 0.")
    return r.stdout


def extract_stems(with_text: str, without_text: str) -> list[str]:
    """The removed example sentences = quote lines present in v1.8's family
    block and absent from v1.9. Derived by diff rather than hardcoded, so the
    list cannot drift out of sync with what was actually deleted."""
    def family_quotes(t: str) -> list[str]:
        lines = t.split("\n")
        try:
            s = next(i for i, l in enumerate(lines) if l.startswith("#### The eight families"))
            e = next(i for i, l in enumerate(lines) if l.startswith("**Why "))
        except StopIteration:
            return []
        return [l for l in lines[s:e] if l.startswith('> "')]
    gone = [q for q in family_quotes(with_text) if q not in without_text]
    # Split the "·"-separated blocks into individual sentences to score against.
    stems: list[str] = []
    for block in gone:
        for piece in block.lstrip("> ").split("·"):
            piece = piece.strip().strip('"').strip()
            if len(piece) > 40:
                stems.append(piece)
    return stems


def build_system(rubric_text: str, gen_system_text: str | None = None) -> str:
    """Build one arm's system prompt from a (generation prompt, rubric) PAIR.

    `gen_system_text=None` keeps the original P61-era behavior: read
    GEN_SYSTEM_PATH off disk. Pass an explicit string (e.g. fetched from git
    at a baseline ref) to hold the PROMPT fixed at a specific point too --
    required as soon as an ablation crosses a patch that changed the prompt
    and the rubric together (P62-64), where holding the current-tree prompt
    constant would silently measure only half the change.

    The substitution is asserted, not just performed: a baseline prompt
    pulled from git could have `{{RUBRIC}}` renamed, retyped, or duplicated
    relative to today's template, and `.replace()` would silently no-op --
    the exact drift src.surface_preflight.check_rubric_substitution exists to
    catch for the on-disk pair. That check only ever sees GEN_SYSTEM_PATH /
    RUBRIC_PATH as they are today; it cannot see a git-fetched arm, so this
    function re-asserts the same invariant locally for whichever text is
    actually going out."""
    template = (GEN_SYSTEM_PATH.read_text(encoding="utf-8")
                if gen_system_text is None else gen_system_text)
    substituted = template.replace("{{RUBRIC}}", rubric_text)
    if "{{RUBRIC}}" in substituted or len(substituted) <= len(template):
        raise ValueError(
            "build_system: '{{RUBRIC}}' substitution did not happen -- the "
            "generation prompt text has no (single) '{{RUBRIC}}' placeholder "
            "to replace, or replacing it produced no growth. This is exactly "
            "the failure src.surface_preflight.check_rubric_substitution "
            "exists to catch for the on-disk files; here it most likely means "
            "a git-fetched baseline prompt uses a differently-named "
            "placeholder, which would otherwise ship an arm with NO rubric "
            "at all."
        )
    return substituted


def build_user(row: dict) -> str:
    """Production's contract VERBATIM. The key is `closer_move`, not
    `closer_family` -- generation_system.md line 4 names `closer_move`, and an
    earlier draft of this file invented `closer_family`, which the model would
    never have emitted. The family metric would have read 0-of-8 in BOTH arms
    while looking perfectly healthy: a silently empty measurement is worse than
    a crash, because it gets reported. 0 is a legal value (comment deliberately
    ends without a closer, per P59) and is counted separately, not dropped."""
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


def stem_reuse(comment: str, stems: list[str]) -> float:
    """Best difflib ratio between this comment's closing sentence and any
    removed stem. Ratio, not substring: a copied template rarely survives
    verbatim, which is the whole reason the frame rule exists."""
    mine = _sim_norm(_closer_sentence(comment))
    if not mine:
        return 0.0
    return max((difflib.SequenceMatcher(None, mine, _sim_norm(s)).ratio()
                for s in stems), default=0.0)


def self_similarity(comments: list[str]) -> dict:
    closers = [_sim_norm(_closer_sentence(c)) for c in comments]
    pairs = [(i, j, difflib.SequenceMatcher(None, a, b).ratio())
             for (i, a), (j, b) in itertools.combinations(list(enumerate(closers)), 2)
             if a and b]
    if not pairs:
        return {"max": 0.0, "mean": 0.0, "flagged": 0, "pairs": 0, "worst": None}
    ratios = [r for _, _, r in pairs]
    worst = max(pairs, key=lambda p: p[2])
    return {"max": max(ratios), "mean": sum(ratios) / len(ratios),
            "flagged": sum(1 for r in ratios if r >= SIM_FLAG),
            "pairs": len(pairs), "worst": worst}


def run_arm(label: str, rubric_text: str, rows: list[dict], stems: list[str],
            gen_system_text: str | None = None) -> dict:
    system = build_system(rubric_text, gen_system_text)
    print(f"\n--- ARM: {label} (rubric {len(rubric_text):,} chars, "
          f"system {len(system):,} chars) ---")
    comments, families, mech_fail, errors = [], [], 0, 0
    # Keyed by POST index, not appended, so the two arms still line up for the
    # side-by-side dump when one arm errors on a post the other handled.
    by_post: dict[int, str] = {}
    moves: dict[int, object] = {}
    mech: dict[int, str] = {}
    stem: dict[int, float] = {}
    for i, row in enumerate(rows, 1):
        try:
            resp = _send(system=system, user=build_user(row),
                         model=MODEL, max_tokens=MAX_TOKENS)
            # Join the TEXT blocks, exactly as claude_api.complete() does.
            # resp.content[0] is not reliably the answer: effort defaults to
            # "high" with adaptive thinking on, so the first block can be a
            # thinking block -- which has no .text and would crash the arm, or
            # worse, hand back reasoning as the comment.
            raw = "".join(b.text for b in resp.content if b.type == "text")
            obj = parse(raw)
            c = (obj.get("comment") or "").strip()
        except Exception as exc:  # noqa: BLE001 -- one bad draft must not kill the arm
            print(f"  {i:>3}. CALL FAILED ({type(exc).__name__}: {exc})")
            errors += 1
            continue
        if not c:
            errors += 1
            continue
        comments.append(c)
        by_post[i] = c
        fam = obj.get("closer_move")
        families.append(fam)
        res = check_comment(c)
        if not res.ok:
            mech_fail += 1
        moves[i] = "" if fam is None else fam
        # Carry the RULE, not just the verdict. The K=10 stability sweep threw
        # away failing_rule and its own headline finding became unsupportable as
        # a result; the same mistake here would leave "the WITHOUT arm failed
        # mechanical checks more often" with nothing to attribute it to, and
        # "more regeneration attempts" is a real cost of P61 that needs a cause
        # before it can be weighed.
        mech[i] = "ok" if res.ok else "FAIL: " + "; ".join(res.failures)
        stem[i] = stem_reuse(c, stems)
        print(f"  {i:>3}. fam={str(fam):>4}  mech={mech[i][:44]:<44}  "
              f"stem_sim={stem[i]:.2f}  {_closer_sentence(c)[:56]!r}")
    sims = [stem_reuse(c, stems) for c in comments]
    # 0 is legal (P59: a closer is optional) and is NOT a family, so it is
    # excluded from the family count but reported, not silently dropped --
    # a batch that is 90% "no closer" is a finding, not an absence of one.
    fam_counts = collections.Counter(f for f in families if isinstance(f, int) and 1 <= f <= 8)
    no_closer = sum(1 for f in families if f == 0)
    unparsed = sum(1 for f in families if f is None)
    return {
        "label": label, "n": len(comments), "errors": errors,
        "mech_fail": mech_fail,
        "stem_max": max(sims, default=0.0),
        "stem_mean": (sum(sims) / len(sims)) if sims else 0.0,
        "stem_over": sum(1 for s in sims if s >= SIM_FLAG),
        "families_used": len(fam_counts), "no_closer": no_closer, "unparsed_move": unparsed,
        "top_family_share": (max(fam_counts.values()) / len(comments)) if comments else 0.0,
        "self": self_similarity(comments),
        "comments": comments, "by_post": by_post,
        "moves": moves, "mech": mech, "stem": stem,
    }


def _resolve_sha(ref: str) -> str:
    """Full SHA for `ref`, so a short-hash pin and a long-hash pin that name
    the same commit compare equal below instead of failing string equality
    by accident of formatting."""
    r = subprocess.run(["git", "rev-parse", ref], capture_output=True, text=True,
                       encoding="utf-8")
    return r.stdout.strip() if r.returncode == 0 else ref


def main() -> int:
    n = int(os.environ.get("STEM_AB_N", N_DEFAULT))

    # STEM-REUSE CONTROL. Always v1.8 (WITH_REF/WITH_PATH) vs whatever rubric
    # is on disk right now -- this is P61-specific by construction (it scores
    # reproduction of the EIGHT WORKED EXAMPLES P61 deleted) and is
    # deliberately independent of BASE_REF/BASE_GEN/BASE_RUBRIC below: a
    # P62-64 comparison still wants to know whether either arm reproduces
    # v1.8's stems, it just should not expect either one to.
    with_text = git_show(WITH_REF, WITH_PATH)
    # RAW-RUBRIC-OK: stem extraction compares two rubric FILES to find what
    # P61 deleted. It is not a system prompt and must not be stripped -- the
    # stems it looks for are in the body, but the comparison is file-to-file.
    without_text = RUBRIC_PATH.read_text(encoding="utf-8")
    stems = extract_stems(with_text, without_text)
    if not stems:
        print("No removed stems found -- is this branch actually post-P61? Aborting: "
              "with no stems to score against, the stem-reuse control is meaningless.")
        return 4

    # THE ARMS. Baseline = BOTH files (generation prompt AND rubric) at one
    # pinned commit; head = BOTH files off the working tree. This is what
    # generalizes the harness beyond P61: an arm is a (prompt, rubric) PAIR,
    # not a rubric alone, so a comparison spanning P62-64 (which changed both
    # files together) does not silently hold the prompt constant and measure
    # only the rubric's share of the change.
    base_gen_text = git_show(BASE_REF, BASE_GEN_PATH)
    # [P72] BOTH arms go through the stripper, and that is what makes the
    # comparison honest rather than uniform: _rubric_for_model FAILS OPEN on a
    # rubric with no MODEL-SKIP markers, so a pre-P72 baseline is sent whole
    # while a post-P72 head is stripped. Each arm therefore sends exactly what
    # production sent AT THAT REF, which is the only thing an A/B across this
    # patch can legitimately compare. Applying it to neither arm measures
    # nothing (the 2026-08-02 run that had to be thrown away); applying it to
    # both by force would compare two stripped rubrics and also measure
    # nothing.
    base_rubric_text, base_embed_note = _rubric_for_model(
        git_show(BASE_REF, BASE_RUBRIC_PATH))
    print(f"  [P72] baseline arm -- {base_embed_note}")
    head_gen_text = None  # None => build_system reads GEN_SYSTEM_PATH from disk
    head_gen_disk_text = GEN_SYSTEM_PATH.read_text(encoding="utf-8")  # for the print below only
    head_rubric_text, head_embed_note = _rubric_for_model(without_text)
    print(f"  [P72] head arm     -- {head_embed_note}")

    is_p61_stem_run = _resolve_sha(BASE_REF) == _resolve_sha(WITH_REF)

    print("STEM ABLATION -- generation A/B, live billed calls. Reads candidates "
          f"read-only; writes results ONLY to the '{RESULTS_TAB}' tab.")
    print(f"  {BASE_LABEL:34}: {BASE_REF}:{BASE_GEN_PATH} + {BASE_REF}:{BASE_RUBRIC_PATH}")
    print(f"                                      ({len(base_gen_text):,} + "
          f"{len(base_rubric_text):,} chars)")
    print(f"  {HEAD_LABEL:34}: {GEN_SYSTEM_PATH.name} + {RUBRIC_PATH.name} (working tree)")
    print(f"                                      ({len(head_gen_disk_text):,} + "
          f"{len(head_rubric_text):,} chars)")
    print(f"  removed stems recovered for scoring (v1.8 vs on-disk rubric): {len(stems)}")
    if not is_p61_stem_run:
        print("  NOTE: STEM_AB_BASE_REF is not the P61 pin (STEM_AB_WITH_REF). Stem")
        print("  reuse is NOT the question for this run -- both arms are expected to")
        print("  score ~0 on it (neither arm's rubric carries v1.8's worked examples).")
        print("  That is not a finding; it is this control confirming it has nothing")
        print("  to say about a comparison it was not built to measure.")
    print(f"  model={MODEL}  posts={n}  -> {2 * n} generation calls")

    if os.environ.get("STEM_AB_CONFIRM", "").lower() != "yes":
        print("\nDRY RUN. Nothing called, nothing billed.")
        print("Set STEM_AB_CONFIRM=yes to run. Both arms use the SAME posts in the "
              "SAME order, so the only variables are the generation prompt and rubric.")
        return 0

    # catch_fm1=True: the PREVIEW/estimator setting, per eligible_funnel's own
    # docstring. The default (False) is run()'s -- a same-day FM-1 staleness halt
    # propagates and stops the cycle. That is right for production and wrong
    # here: FM-1 is an upstream-timing tripwire with nothing to do with the
    # ablation, and letting it abort a read-only measurement the operator has
    # already authorised spend for trades a report for a stack trace.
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

    run_id = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    arms = [run_arm(BASE_LABEL, base_rubric_text, rows, stems, gen_system_text=base_gen_text),
            run_arm(HEAD_LABEL, head_rubric_text, rows, stems, gen_system_text=head_gen_text)]

    print("\n" + "=" * 78)
    print(f"{'metric':34} {BASE_LABEL[:20]:>20} {HEAD_LABEL[:20]:>20}")
    print("=" * 78)
    a, b = arms
    def line(name, fa, fb):
        print(f"{name:34} {fa:>20} {fb:>20}")
    line("comments produced", a["n"], b["n"])
    line("call errors", a["errors"], b["errors"])
    line("mechanical failures", a["mech_fail"], b["mech_fail"])
    line("STEM reuse: max ratio", f"{a['stem_max']:.2f}", f"{b['stem_max']:.2f}")
    line("STEM reuse: mean ratio", f"{a['stem_mean']:.2f}", f"{b['stem_mean']:.2f}")
    line(f"STEM reuse: >= {SIM_FLAG}", a["stem_over"], b["stem_over"])
    line("SELF-sim: max pair", f"{a['self']['max']:.2f}", f"{b['self']['max']:.2f}")
    line("SELF-sim: mean pair", f"{a['self']['mean']:.2f}", f"{b['self']['mean']:.2f}")
    line(f"SELF-sim: pairs >= {SIM_FLAG}", a["self"]["flagged"], b["self"]["flagged"])
    line("families used (of 8)", a["families_used"], b["families_used"])
    line("closer_move absent/unparsed", a["unparsed_move"], b["unparsed_move"])
    line("deliberate no-closer (move 0)", a["no_closer"], b["no_closer"])
    line("top family share", f"{a['top_family_share']:.0%}", f"{b['top_family_share']:.0%}")

    # The numbers above measure diversity and copying. Neither is quality, and
    # quality is the thing P61 actually risks. Collecting the drafts and never
    # printing them would leave the only judgeable artifact inside the process.
    print("\n" + "=" * 78)
    print("THE COMMENTS THEMSELVES -- the only place quality can be judged.")
    print("Same post, both arms, directly comparable. This is what goes to Derek.")
    print("=" * 78)
    for idx in sorted(set(a["by_post"]) | set(b["by_post"])):
        print(f"\n--- post {idx} ---")
        print(f"  {a['label']}: {a['by_post'].get(idx, '(no draft)')}")
        print(f"  {b['label']}: {b['by_post'].get(idx, '(no draft)')}")

    # Logged LAST, and non-fatally. The calls are already billed by this point,
    # so a sheet failure must not be allowed to destroy the result -- everything
    # written below is also in the console output above.
    review = build_review_rows(run_id, rows, a, b)
    try:
        sheets.verify_header(RESULTS_TAB, RESULTS_HEADER)
        sheets.append_rows(RESULTS_TAB, review, expected_width=len(RESULTS_HEADER))
        print(f"\nLogged {len(review)} side-by-side rows to '{RESULTS_TAB}' for review.")
        print("  Fill 'Preference (A/B/Tie)' and 'Reviewer_Notes' BEFORE reading the")
        print("  last column -- the arms are randomised per row precisely so the")
        print("  judgment happens blind.")
    except Exception as exc:  # noqa: BLE001 -- billed work must survive a sheet failure
        print(f"\nSHEET LOG FAILED ({type(exc).__name__}: {exc}).")
        print("  The results are NOT lost -- the full side-by-side is printed above.")

    print("\nHow to read this:")
    if is_p61_stem_run:
        print("  STEM reuse is the CONTROL, not the finding. WITHOUT is zero by")
        print("  construction. If WITH is also ~0, this batch does not reproduce the")
        print("  copying P61 was built on, and nothing below it is evidence either way.")
        print("  SELF-sim is the finding that can REFUTE P61: if WITHOUT is higher, the")
        print("  model replaced our template with its own and removal backfired.")
    else:
        print("  STEM reuse is NOT the question for this run -- this baseline is not")
        print("  the P61 pin, so near-zero in BOTH arms is expected and is not a")
        print("  finding one way or the other; do not read it as a repeat of P61's")
        print("  result. SELF-sim is the metric that can still say something here: a")
        print(f"  higher self-similarity in {HEAD_LABEL!r} than in {BASE_LABEL!r} means the")
        print("  head prompt+rubric pair narrowed the model onto one template.")
    print("  Neither number speaks to whether the comments are GOOD. One draw per")
    print("  arm at default temperature -- a small gap is noise, not a result.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
