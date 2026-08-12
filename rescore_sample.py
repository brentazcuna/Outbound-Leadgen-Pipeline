"""Rescore a stratified sample of posts with AUTHOR_CURRENT_COMPANY populated,
against the FREE baseline production already wrote with it blank.

LIVE, BILLED ANTHROPIC CALLS when RESCORE_CONFIRM=yes (score_batch -> the real
scoring model, batches of 12). NEVER WRITES TO THE SHEET -- every sheet access
in this file is a read (sheets.get_values only); there is no update_values,
append_rows, batch_update_values, ensure_tab or ensure_columns call anywhere
below, and tests_logic.py statically scans this file's source to enforce that.
Reading an EXISTING Apify dataset (fetch_items) is FREE -- it is a GET against
already-collected data, not an actor run, and this script never calls
run_scrape.

WHY THIS EXISTS. Measured 2026-08-04: AUTHOR_CURRENT_COMPANY is blank on 100%
of production rows in Scored Posts (author.experience.companyName was read as
if `experience` were a dict; it is a LIST -- see src/apify_client.py's
docstring and CLAUDE.md). src/author_profile.py (PR2, unwired) fixes the read
and recovers a primary company on 99.0% of the same 383-row dataset. Before
wiring that fix into production scoring (PR3), this script answers the one
question that decides whether the wiring PR ships: does populating the field
actually move ACTION / Total_Score / ICP_Unverified, and by how much? Every
post sampled here was ALREADY scored by production with the field blank, and
that score is sitting for free in the Scored Posts tab -- so this is a paired
before/after on real posts, not a synthetic test.

SINGLE-VARIABLE DISCIPLINE -- UPDATED ON THIS BRANCH. Before Patches 52/53/54,
normal mode sent EXACTLY the 12 keys production's _post_block emitted then, and
AUTHOR_LOCATION/AUTHOR_CONCURRENT_COMPANIES/AUTHOR_DATA_GAPS were deliberately
withheld because sending them would have required a rubric contract that did
not exist yet. That contract now exists: Patches 52/53/54 shipped the 15-key
scoring contract (src/scoring.py:_post_block, the rubric's Input format block,
field_map.md) as production's OWN prompt, not an experimental add-on. Normal
mode's single-variable discipline is therefore now about the FULL 15-key
contract with the new Patch 52-54 rubric text, replacing the OLD 12-key
contract with the OLD rubric -- that IS the experiment this script measures.
Baseline rows already sitting in the sheet were scored under the old 12-key
contract; a normal-mode run of this script rescopes those same posts under the
new 15-key contract and diffs the two, exactly the same before/after shape this
script always used for the AUTHOR_CURRENT_COMPANY fix, just with the input
contract that changed grown from one field to three. The fixed record is built
by taking src.apify_client.map_record(item) (production's own field mapping,
now 17 keys) and overwriting ONLY the author-profile keys that map_record
ALREADY emits, so the record's key set can never grow; an explicit assertion
below re-checks that on every record rather than trusting the construction to
stay correct as this file is edited later.

STRATIFIED, NOT RANDOM. A uniform random sample of ~60 rows would likely draw
almost entirely from the common case and say little about the edge cases the
fix is supposed to help most (no experience at all, non-US authors, concurrent
roles, district/private-school name collisions). The strata below oversample
those cases on purpose -- which means stratified counts are NOT population
rates, and the report says so every time it prints one.

STABILITY MODE (--stability K). What it measures: does the scoring model
return the same ACTION for the same post given identical input? This exists
because the gate run that motivated this whole script found it by accident,
not by design -- src/scoring.py does not dedup the raw Apify dataset, so 4
URLs got scored 2-3 times each inside that one job, and 2 of those 4 groups
came back with different ACTION (['Usually Engage','Monitor','Monitor'] and
['Monitor','Skip'], one of them an eligible-vs-not flip). See
docs/architecture_review_measurements.md, item 4 in the "two new items"
section. That is a real observation and it is exactly what MOTIVATED this
mode -- and for that precise reason it must NEVER be pooled with this sweep's
own K results: it is the sample that made someone look, and folding it into
the denominator biases the rate upward. Report it separately, if at all.

DESIGN, mirroring calibrate_verifier.stability()'s house pattern deliberately
-- same fixed-batch reasoning, same "REPORTED AS A RATE" statistical
discipline, same report-everything-not-just-flips posture:

  Fixed batch, fixed composition, fixed order. ONE batch of BATCH_SIZE (12)
  PRODUCTION records (plain map_record(item) output -- production is what
  generated the rates being sized here, not the author_profile-fixed
  records) is scored K times, unchanged between runs. calibrate_verifier's
  stability() docstring makes the exact argument for why this must be a
  single held-fixed batch rather than K independently-sampled ones: batch
  composition and position are part of the prompt sent to the model, so
  sampling row-by-row would measure a configuration production never runs.
  The same reasoning applies here, verbatim.

  The 12 are chosen by a seeded random draw (random.Random(SAMPLE_SEED))
  from every candidate that has a production baseline to diff against --
  UNBIASED, deliberately not weighted toward near-threshold rows, which
  would inflate the flip rate and misrepresent it as a property of the
  scoring model rather than of the sample.

PRE-DECLARED INTERPRETATION, stated before any run so the result cannot be
bent afterward to fit a story (this is calibrate_verifier's row-14 lesson --
its docstring records a single observed flip being reported as a rate before
a confirmatory sweep corrected it):

  - >=1 row flips ELIGIBLE (ACTION in {"Engage","Usually Engage"} changes
    truth value across runs) -> per-row ACTION is materially nondeterministic
    and the gate's -1 delta is CONFIRMED noise, not a fluke reading. Every
    single-pass funnel rate in docs/architecture_review_measurements.md needs
    an error bar it does not currently carry.
  - Rows flip ACTION but ELIGIBLE never flips -> the noise is real but stays
    inside Monitor/Skip and never moves supply. Funnel eligible-rates are
    sturdier than the raw ACTION-flip count makes them look.
  - Zero flips at K=10 -> the gate's 2-of-4 duplicate-group flips were NOT
    pure sampling noise -- something else produced them. The likeliest
    alternative is a batch-composition/position effect (those duplicates sat
    at different positions in different batches in the gate run; this sweep
    deliberately holds position fixed and would not reproduce that effect
    even if it exists). That would be a different, more interesting finding
    needing its own experiment -- it does NOT mean "scoring is deterministic
    after all."

Run (dry run, default -- prints the plan, calls nothing billed):
    python rescore_sample.py
Run (confirmed, spends money):
    RESCORE_CONFIRM=yes python rescore_sample.py
Run (stability sweep, dry run -- prints the plan and cost, calls nothing billed):
    python rescore_sample.py --stability 10
Run (stability sweep, confirmed, spends money):
    RESCORE_CONFIRM=yes python rescore_sample.py --stability 10
Run (EXTENDED contract, dry run -- prints which contract is in force, calls
nothing billed):
    python rescore_sample.py --extended
Run (EXTENDED contract, confirmed, spends money):
    RESCORE_CONFIRM=yes python rescore_sample.py --extended

EXTENDED MODE -- RETIRED AS OF PATCHES 52/53/54, KEPT IN CODE BUT REFUSES TO
RUN. This mode used to send production's 12 keys PLUS AUTHOR_LOCATION,
AUTHOR_CONCURRENT_COMPANIES and AUTHOR_DATA_GAPS, the three fields
src/author_profile.AuthorProfile.as_rubric_fields() exposed but production's
prompt had never yet sent -- so those three could be measured in isolation
before they shipped. They have now shipped: production's own _post_block emits
all three as part of the 15-key contract, so extended_only_keys() (defined as
as_rubric_fields() keys minus production_emitted_keys()) computes to the EMPTY
SET on this branch. Running extended mode today would silently send the exact
same prompt as normal mode, twice, at real billed cost, with no experiment
behind it. Rather than deleting --extended/RESCORE_EXTENDED (which would look
like the option never existed to a reader of the run history) or letting it
silently no-op (which would look like a working experiment that measured
nothing), main() calls extended_refusal() right after resolving the flag and
refuses to run with a nonzero exit before any fetch or spend happens -- same
posture as the MAX_RESCORE_N guard just above it. The functions themselves
(extended_only_keys(), extended_post_block(), _extended_block_active()) are
left in place and still mechanically correct; they just now compute over an
empty key set. If a future patch ever adds a NEW rubric-input field that
production hasn't wired into _post_block yet, extended_only_keys() will
automatically become non-empty again and extended_refusal() will let the mode
run against whatever that new field is -- this machinery is retired for the
three fields named above, not deleted as a mechanism.
"""
from __future__ import annotations

import contextlib
import json
import os
import random
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import requests

sys.path.insert(0, ".")
from src import author_profile, sheets
from src.apify_client import APIFY_BASE, fetch_items, map_record
from src.core import (REMOVED_PRIVATE_SCHOOL_KEYWORDS, SCORED,
                      normalize_url, rows_to_dicts)
from src.scoring import _post_block, build_system_prompt, score_batch

# --- config from env ---------------------------------------------------------
RESCORE_DATASET_ID = os.environ.get("RESCORE_DATASET_ID", "ZCnLAn19TGz0qr1Gc")
RESCORE_N = int(os.environ.get("RESCORE_N", "60"))
RESCORE_CONFIRM = os.environ.get("RESCORE_CONFIRM", "no")
RESCORE_REPORT_PATH = os.environ.get("RESCORE_REPORT_PATH", "rescore_report.md")

# --- stability mode (--stability K / RESCORE_STABILITY_K) -------------------
STABILITY_DEFAULT_K = 10

# Cost guard: refuse K > 25 outright. Each run is one full billed batch; the
# gate run that motivated this mode (see module docstring's STABILITY MODE
# section) measured ~$0.15/batch, so K=10 ~= $1.50 and K=25 ~= $3.75. There is
# no legitimate reason to sweep further than that in one invocation -- rerun
# the script if more samples are truly needed, rather than raising this.
MAX_STABILITY_K = 25
STABILITY_COST_PER_BATCH_USD = 0.15  # measured, not estimated -- see above

# Patch 18 batch limit -- this IS API scoring, exactly the case the patch was
# written for (see src/scoring.py's own module docstring).
BATCH_SIZE = 12

# Cost guard: RESCORE_N above this must be a deliberate, explicit choice, not
# an env-var typo that quietly triples a billed run.
MAX_RESCORE_N = 120

SAMPLE_SEED = 20260804  # reproducibility: the same dataset + baseline always
                         # produces the same random_remainder draw.

# --- pricing (standard tier, per million tokens; verify against
# https://platform.claude.com/docs/en/about-claude/pricing before trusting
# this for an actual go/no-go spend decision -- same caveat
# estimate_stage3_5_cost.py states for the same numbers, confirmed 2026-07-20)
INPUT_PER_M = 5.00
OUTPUT_PER_M = 25.00
CACHE_WRITE_PER_M = 6.25
CACHE_READ_PER_M = 0.50

# Rough, UNMEASURED heuristic (~4 chars/token for English prose) used ONLY for
# the dry-run estimate, which must make ZERO Anthropic calls -- so it cannot
# use the free count_tokens() endpoint the way estimate_stage3_5_cost.py does.
# Errs toward overestimating: a real BPE tokenizer usually packs slightly more
# than 4 chars/token for this kind of text, so this heuristic reports a cost
# at or above what a live run would actually spend, not below it.
CHARS_PER_TOKEN_ESTIMATE = 4.0

# Output tokens per scored post, UNMEASURED, derived from the output schema's
# shape (rubrics/HuddleUp_Claude_Scoring_Prompt_v7_patched57.md's Output
# Schema block): 20 fields, several free-text *_Reason strings. Deliberately
# generous so the dry-run estimate errs high rather than low.
OUTPUT_TOKENS_PER_POST_ESTIMATE = 220

# SAMPLING AID ONLY -- and, as of Patch 57 (2026-08-12), a HISTORICAL list
# rather than a mirror of any live rule. The rubric's "Private school --
# keyword match" auto-skip was REMOVED ENTIRELY at Patch 57, settling Derek's
# 7/5/26 note ("We should not skip private schools"). Nothing in the rubric
# matches on these words any more.
#
# The list is deliberately KEPT, unchanged, because it is the instrument for
# measuring what Patch 57 released: the `private_school_keyword` stratum below
# now selects "rows the deleted rule WOULD have skipped", which is exactly the
# population a Patch 57 blast-radius rescore has to look at. Do not update it
# to track the rubric -- there is no longer a rubric list to track, and
# freezing it is what keeps the stratum comparable across the change.
#
# It was originally copied verbatim from the rubric's own published list so
# this script could
# choose WHICH rows to look at (the private_school_keyword stratum below). It
# is NEVER used to score anything -- scoring happens entirely inside the real
# score_batch() / build_system_prompt() call, which reads the rubric itself.
# src/author_profile.py deliberately contains no keyword list of any kind (see
# that module's own docstring: a district/private-school keyword list living
# there would be a design regression, since author_profile reports facts and
# named absences only and leaves every ICP judgment to the scoring model).
# Single source of truth is src/core.REMOVED_PRIVATE_SCHOOL_KEYWORDS. It used
# to be duplicated here verbatim; two frozen copies of a list that must agree
# is its own drift risk, and src/surface_preflight.py now asserts the rubric
# contains NONE of these words, so the list needs one home. Aliased rather
# than renamed so the stratum code below reads unchanged.
PRIVATE_SCHOOL_KEYWORDS_SAMPLING_AID = list(REMOVED_PRIVATE_SCHOOL_KEYWORDS)

DISTRICT_SIGNAL_KEYWORDS = [
    "school district", "public schools", "isd", "usd", "unified",
    "intermediate unit", "board of education",
]

# Per-stratum share of the sample. None = take every available row. Everything
# else is a FRACTION OF n so the shape holds as n changes. Whatever is left
# over goes to random_remainder, which is the unbiased control -- without it
# every sampled row is one this script deliberately found interesting, and the
# diff has nothing to be compared to.
#
# REWEIGHTED 2026-08-05 for Patches 52/53/54, and the reweight is the point.
# The original shape was built for a different question -- does populating
# AUTHOR_CURRENT_COMPANY move scores -- and it oversampled
# private_school_keyword because an auto-skip was the only near-irreversible
# outcome in play. That question is answered: gate run 30907366409 measured the
# private-school auto-skip firing 11 times and costing ZERO eligible supply,
# because it kills rows already sitting at Monitor/Skip. Continuing to spend 26
# of 60 rows there would be paying to re-measure a settled result.
#
# The live risk is now elsewhere. Patch 52 hands the model an exact ISO country
# code on a population that is 31% non-US, where the failure mode is the
# geography auto-skip firing far more often than it used to; that shows up in
# `non_us` and nowhere else. Patch 54 adds the concurrent-employer conflict
# rule, which can only fire on `concurrent_roles`. Those two strata carry the
# only judgment these patches add, and at the old weights they got 8 and 6 rows
# out of 60. So they get the budget:
#
#   no_experience           4  (all -- the parser-gap population, and tiny)
#   private_school_keyword  8  (a regression check, no longer the experiment)
#   non_us                 20  (Patch 52)
#   concurrent_roles       16  (Patch 54)
#   district_signal         6
#   random_remainder        6  (unbiased control, never zero)
#
# private_school_keyword stops being None for the same reason: taking all 26
# was a floor that made sense when it was the question, and is now just a tax
# on the strata that are.
STRATUM_QUOTAS: dict[str, float | None] = {
    "no_experience": None,
    "private_school_keyword": 0.13,
    "district_signal": 0.10,
    "non_us": 0.33,
    "concurrent_roles": 0.27,
}


def production_emitted_keys() -> list[str]:
    """The exact field NAMES _post_block puts into the prompt today, derived
    by CALLING it (same discipline as
    src/surface_preflight.py:check_scoring_input_contract), never by parsing
    its source. This is the single-variable contract this whole script exists
    to hold fixed."""
    from collections import defaultdict
    block = _post_block(1, defaultdict(str), "2026-01-01 00:00 UTC")
    return [line.split(":", 1)[0] for line in block.splitlines() if line]


def extended_only_keys() -> list[str]:
    """The keys the extended contract adds on top of production's 12, DERIVED
    rather than hardcoded: whatever src/author_profile.AuthorProfile exposes via
    as_rubric_fields() that _post_block does not already emit. Deriving it means
    this harness cannot drift from the module it is testing -- if a GAP_* field
    is renamed or a new author field appears, this list follows automatically
    instead of silently measuring the wrong contract."""
    rubric_keys = set(author_profile.build(None).as_rubric_fields().keys())
    prod_keys = set(production_emitted_keys())
    return sorted(rubric_keys - prod_keys)


def extended_post_block(i: int, r: dict, scrape_time_iso: str) -> str:
    """Production `_post_block(i, r, scrape_time_iso)` output, VERBATIM, with
    one further line per key from `extended_only_keys()` appended in EXACTLY
    the format `_post_block` uses for its own lines (`f"{k}: {json.dumps(v)
    if isinstance(v, str) else v}"`). Reusing production's block for the base
    keys is the point -- they must be incapable of drifting, because they ARE
    production's own output, not a reimplementation of it. `r` must already
    carry the extended keys (build_fixed_record(..., extended=True) puts them
    there).

    "the first 12 keys" is what this said until 2026-08-12 and it is stale:
    Patch 52 took _post_block's emitted set to 15 (2026-08-05). Deliberately
    not restated as "15" -- the count is what went stale, and
    extended_only_keys() already DERIVES the difference
    (as_rubric_fields() - production_emitted_keys()), so nothing here needs to
    know a number. Note the consequence of that derivation: as production
    absorbed the author fields, extended_only_keys() shrank on its own and the
    extended contract is now at or near empty. That is the derivation working,
    not a bug -- but a caller should check what it returns before assuming
    `extended=True` still measures anything."""
    base = _post_block(i, r, scrape_time_iso)
    extra_lines = [
        f"{k}: {json.dumps(r[k]) if isinstance(r[k], str) else r[k]}"
        for k in extended_only_keys()
    ]
    return base + "\n" + "\n".join(extra_lines)


@contextlib.contextmanager
def _extended_block_active():
    """Temporarily rebind src.scoring._post_block to extended_post_block for
    the duration of an extended-mode score_batch() call, restoring the
    original in a `finally` -- including when the body raises.

    WHY A REBIND RATHER THAN REIMPLEMENTING score_batch() HERE: score_batch()
    is not just "join some post blocks" -- it also enforces the Patch 18
    batch-size guard, sets max_tokens, and calls _verify_scores() on every
    result (Patch 41's arithmetic correction, Patch 30's ICP downgrade).
    Reimplementing score_batch() in this file to swap in a different
    user-message builder would have to reproduce every one of those, and the
    day score_batch() changes and this copy does not, the run would silently
    stop measuring production's scoring path and start measuring a stale
    fork of it instead. Rebinding the one seam score_batch() uses to build
    post blocks keeps EVERYTHING else -- batching, max_tokens, verification --
    identical to production by construction, which is the entire point of
    this experiment."""
    import src.scoring as scoring_module
    original = scoring_module._post_block
    scoring_module._post_block = extended_post_block
    try:
        yield
    finally:
        scoring_module._post_block = original


def build_fixed_record(item: dict, extended: bool = False) -> tuple[dict, dict, "author_profile.AuthorProfile"]:
    """One Apify item -> (fixed_record, production_record, profile).

    fixed_record starts as EXACTLY map_record(item) (production's own field
    mapping) and then overwrites ONLY the author-profile keys that
    map_record() already emits, via the `if k in fixed_record` guard.

    *** STALE CLAIM CORRECTED 2026-08-12. *** This used to read
    "AUTHOR_CONCURRENT_COMPANIES and AUTHOR_DATA_GAPS are in
    as_rubric_fields() but NOT in map_record()'s output, so the guard drops
    them automatically; they are never sent." Patch 52 ended that on
    2026-08-05: map_record now SEEDS both keys in its initial record dict
    (src/apify_client.py:884-885) precisely so the guard would stop dropping
    them. So the guard no longer excludes them -- they pass through, and
    _post_block emits them.

    The single-variable design is NOT broken by this, because it never rested
    on the guard: extended_only_keys() is derived, so anything production
    absorbed simply left the extended set. But the guard is now doing far less
    than this docstring claimed, and a reader planning a single-variable run
    should confirm what extended_only_keys() actually returns rather than
    trusting the prose.

    extended=True (default False) additionally KEEPS every key in
    extended_only_keys() -- AUTHOR_LOCATION (already in map_record()'s output,
    just never previously sent) plus AUTHOR_CONCURRENT_COMPANIES and
    AUTHOR_DATA_GAPS (not in map_record()'s output at all) -- so extended mode
    can send them. False leaves this function byte-identical to before
    extended mode existed."""
    production_record = map_record(item)
    profile = author_profile.build(item.get("author"))
    author_fields = profile.as_rubric_fields()
    fixed_record = dict(production_record)
    extra_keys = set(extended_only_keys()) if extended else set()
    for key, value in author_fields.items():
        if key in fixed_record or key in extra_keys:
            fixed_record[key] = value
    # Explicit re-check, not a one-time assumption: the key SET must never
    # move except by the extra_keys this function itself declares. If a later
    # edit to this function (or to as_rubric_fields) ever adds a key neither
    # map_record() nor extended_only_keys() accounts for, this raises
    # immediately instead of silently confounding every score in the run.
    expected_keys = set(production_record.keys()) | extra_keys
    assert set(fixed_record.keys()) == expected_keys, (
        f"key-set violation (extended={extended}): fixed_record key set "
        f"{sorted(fixed_record.keys())} != expected key set "
        f"{sorted(expected_keys)}"
    )
    return fixed_record, production_record, profile


def _dataset_scrape_time(dataset_id: str) -> tuple[datetime, str]:
    """Best-effort: the dataset's own last-modified time, read via a single
    free metadata GET (not fetch_items, not an actor run -- this is the
    dataset OBJECT, `.../v2/datasets/{id}`, distinct from `.../items`).
    Falls back to wall-clock UTC on ANY failure (missing token, network
    error, unexpected shape) -- a scrape-time guess must never be able to
    abort a read-only measurement script. Returns (time, how it was
    derived) so the report can say which one was actually used."""
    try:
        token = os.environ["APIFY_TOKEN"]
        resp = requests.get(
            f"{APIFY_BASE}/datasets/{dataset_id}",
            params={"token": token}, timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()["data"]
        raw = data.get("modifiedAt") or data.get("createdAt")
        if not raw:
            raise ValueError("dataset metadata has no modifiedAt/createdAt")
        return (datetime.fromisoformat(raw.replace("Z", "+00:00")),
                f"dataset {dataset_id} modifiedAt/createdAt")
    except Exception as exc:  # noqa: BLE001 -- a scrape-time guess must never crash a read-only script
        print(f"  (could not derive scrape time from the dataset: "
              f"{type(exc).__name__}: {exc}; using wall-clock UTC)")
        return datetime.now(timezone.utc), "wall-clock UTC (dataset time unavailable)"


def _matches_private_school(company: str) -> bool:
    norm = (company or "").lower()
    return any(kw in norm for kw in PRIVATE_SCHOOL_KEYWORDS_SAMPLING_AID)


def _matches_district_signal(company: str) -> bool:
    norm = (company or "").lower()
    return any(kw in norm for kw in DISTRICT_SIGNAL_KEYWORDS)


def stratify(candidates: list[dict], n: int, seed: int = SAMPLE_SEED) -> tuple[list[dict], dict, dict]:
    """Stratified sample of up to `n` candidates. Each candidate belongs to
    the FIRST stratum (in priority order) it matches; `random_remainder` fills
    whatever budget is left from everything unclaimed, seeded for
    reproducibility. Returns
    (sampled_candidates, {stratum_name: realised_count}, {stratum_name: available_count}).

    Priority strata are taken from the FRONT of the bucket in dataset order --
    only random_remainder uses randomness, exactly as the module docstring
    promises. Per-stratum quotas come from STRATUM_QUOTAS: None means take
    every available row (capped by whatever budget remains); a fraction means
    `max(1, round(quota * n))`, also capped by the remaining budget. If a
    priority stratum has more matches than its cap, the excess is simply not
    sampled (report says so via the realised-vs-available counts the caller
    can compare). Every sampled candidate is tagged in place with
    `c["stratum"] = <name>` (or `"random_remainder"`)."""
    order = [
        ("no_experience", lambda c: author_profile.GAP_NO_COMPANY in c["profile"].data_gaps),
        ("private_school_keyword", lambda c: _matches_private_school(c["profile"].primary_company)),
        ("district_signal", lambda c: _matches_district_signal(c["profile"].primary_company)),
        ("non_us", lambda c: c["profile"].country_code not in ("US", "")),
        ("concurrent_roles", lambda c: bool(c["profile"].concurrent_companies)),
    ]
    claimed_ids: set[int] = set()
    sampled: list[dict] = []
    realised: dict[str, int] = {}
    available: dict[str, int] = {}
    for name, pred in order:
        bucket = [c for c in candidates if id(c) not in claimed_ids and pred(c)]
        available[name] = len(bucket)
        remaining_budget = n - len(sampled)
        if remaining_budget <= 0:
            realised[name] = 0
            continue
        quota = STRATUM_QUOTAS[name]
        cap = len(bucket) if quota is None else max(1, round(quota * n))
        cap = min(cap, remaining_budget)
        take = bucket[:cap]
        for c in take:
            claimed_ids.add(id(c))
            c["stratum"] = name
        sampled.extend(take)
        realised[name] = len(take)

    remaining_budget = n - len(sampled)
    leftover = [c for c in candidates if id(c) not in claimed_ids]
    available["random_remainder"] = len(leftover)
    rng = random.Random(seed)
    remainder = rng.sample(leftover, min(remaining_budget, len(leftover)))
    for c in remainder:
        claimed_ids.add(id(c))
        c["stratum"] = "random_remainder"
    sampled.extend(remainder)
    realised["random_remainder"] = len(remainder)
    return sampled, realised, available


def estimate_cost(n_sampled: int, system_prompt: str, sample_user_len: int) -> dict:
    """Char-count heuristic ONLY -- the dry run must make ZERO Anthropic
    calls, so this cannot use the free count_tokens() endpoint the way
    estimate_stage3_5_cost.py does. See CHARS_PER_TOKEN_ESTIMATE and
    OUTPUT_TOKENS_PER_POST_ESTIMATE for what each number approximates and why
    it is deliberately conservative (high)."""
    n_batches = -(-n_sampled // BATCH_SIZE)  # ceil
    system_tokens = len(system_prompt) / CHARS_PER_TOKEN_ESTIMATE
    # sample_user_len is chars for ONE post_block; scale by posts-per-batch.
    avg_batch_user_tokens = (sample_user_len * min(BATCH_SIZE, n_sampled)) / CHARS_PER_TOKEN_ESTIMATE
    # System prompt is cached (see src/claude_api.py's cache breakpoint on the
    # system block): batch 1 pays a cache WRITE, every later batch in the same
    # run pays a cache READ instead of full input price.
    cache_write_cost = (system_tokens / 1_000_000) * CACHE_WRITE_PER_M if n_batches >= 1 else 0.0
    cache_read_cost = (system_tokens / 1_000_000) * CACHE_READ_PER_M * max(n_batches - 1, 0)
    uncached_input_cost = (avg_batch_user_tokens * n_batches / 1_000_000) * INPUT_PER_M
    output_cost = (n_sampled * OUTPUT_TOKENS_PER_POST_ESTIMATE / 1_000_000) * OUTPUT_PER_M
    total = cache_write_cost + cache_read_cost + uncached_input_cost + output_cost
    return {
        "n_batches": n_batches,
        "cache_write_usd": cache_write_cost,
        "cache_read_usd": cache_read_cost,
        "uncached_input_usd": uncached_input_cost,
        "output_usd": output_cost,
        "total_usd": total,
    }


def _contract_line(extended: bool) -> str:
    """One printable line stating which prompt contract is in force, for the
    dry run, the confirmed run and the report header alike -- a reviewer
    deciding whether to spend must be able to see which experiment they are
    approving without reading source."""
    prod_n = len(production_emitted_keys())
    if extended:
        extra = extended_only_keys()
        return (f"CONTRACT: EXTENDED -- {prod_n + len(extra)} keys "
                f"(production {prod_n} + {', '.join(extra)})")
    return f"CONTRACT: PRODUCTION -- {prod_n} keys (single-variable)"


def build_plan(extended: bool = False) -> dict | None:
    """Fetch, join to baseline, stratify. Shared by the dry run and the
    confirmed run so the plan they report is identical to the plan actually
    scored. `extended` is threaded straight into build_fixed_record() and
    carried on the returned plan so downstream reporting can see which
    contract produced it. Returns None (after printing why) when there is
    nothing to do."""
    print(f"Fetching items from Apify dataset '{RESCORE_DATASET_ID}' "
          f"(FREE read of an existing dataset -- no actor run)...")
    items = fetch_items(RESCORE_DATASET_ID)
    print(f"  {len(items)} items")
    if not items:
        print("  No items in this dataset. Nothing to do.")
        return None

    print(f"Reading baseline from '{SCORED.tab}' (READ-ONLY)...")
    baseline_values = sheets.get_values(SCORED.all())
    baseline_rows = rows_to_dicts(baseline_values, list(SCORED.columns))
    baseline_by_url = {
        normalize_url(row["Post_URL"]): row for row in baseline_rows if row.get("Post_URL")
    }
    print(f"  {len(baseline_by_url)} baseline rows keyed by normalized Post_URL")

    candidates: list[dict] = []
    no_baseline = 0
    for item in items:
        fixed_record, production_record, profile = build_fixed_record(item, extended=extended)
        url_key = normalize_url(fixed_record.get("POST_URL", ""))
        baseline = baseline_by_url.get(url_key)
        if baseline is None:
            no_baseline += 1
            continue
        candidates.append({
            "fixed_record": fixed_record,
            "production_record": production_record,
            "profile": profile,
            "url_key": url_key,
            "baseline": baseline,
        })
    print(f"  {len(candidates)} of {len(items)} items have a production baseline "
          f"row ({no_baseline} skipped -- no baseline to diff against)")
    if not candidates:
        print("  No candidates have a baseline. Nothing to do.")
        return None

    sampled, realised, available = stratify(candidates, RESCORE_N)
    return {
        "items": items,
        "candidates": candidates,
        "sampled": sampled,
        "realised": realised,
        "available": available,
        "extended": extended,
    }


def _short_url(url: str) -> str:
    return url if len(url) <= 60 else url[:57] + "..."


def dry_run_report(plan: dict) -> str:
    lines: list[str] = []
    lines.append("DRY RUN. Nothing billed, nothing written anywhere -- this script never")
    lines.append("writes to the sheet in ANY mode.")
    lines.append("")
    lines.append(_contract_line(plan.get("extended", False)))
    lines.append("")
    lines.append(f"total items in dataset: {len(plan['items'])}")
    lines.append(f"items with a production baseline: {len(plan['candidates'])}")
    lines.append(f"sample plan (n={len(plan['sampled'])} of requested {RESCORE_N}):")
    for name, count in plan["realised"].items():
        lines.append(f"  {name}: {count} of {plan['available'].get(name, 0)}")
    lines.append("")

    system_prompt = build_system_prompt()
    sample = plan["sampled"][:1]
    sample_user_len = len(str(sample[0]["fixed_record"])) if sample else 400
    cost = estimate_cost(len(plan["sampled"]), system_prompt, sample_user_len)
    lines.append(f"estimated cost (HEURISTIC, char-count based -- see "
                 f"estimate_cost()'s docstring; ZERO Anthropic calls made to "
                 f"produce this number):")
    lines.append(f"  batches: {cost['n_batches']} (batch size {BATCH_SIZE})")
    lines.append(f"  cache write: ${cost['cache_write_usd']:.4f}   "
                 f"cache read: ${cost['cache_read_usd']:.4f}")
    lines.append(f"  uncached input: ${cost['uncached_input_usd']:.4f}   "
                 f"output: ${cost['output_usd']:.4f}")
    lines.append(f"  TOTAL ESTIMATE: ${cost['total_usd']:.4f}")
    lines.append("")

    recovered = [c for c in plan["sampled"]
                 if c["fixed_record"].get("AUTHOR_CURRENT_COMPANY", "")]
    no_company = [c for c in plan["sampled"]
                  if not c["fixed_record"].get("AUTHOR_CURRENT_COMPANY", "")]
    lines.append("sample of up to 3 rows where a company WAS recovered "
                 "(production-blank company vs recovered company):")
    for c in recovered[:3]:
        before = c["production_record"].get("AUTHOR_CURRENT_COMPANY", "")
        after = c["fixed_record"].get("AUTHOR_CURRENT_COMPANY", "")
        lines.append(f"  [{c.get('stratum')}] {_short_url(c['fixed_record'].get('POST_URL', ''))}")
        lines.append(f"    company: {before!r} -> {after!r}")
    lines.append(f"{len(no_company)} of {len(plan['sampled'])} sampled rows recover no company "
                 f"(no experience array on the profile) -- expected, not a failure.")
    lines.append("")
    lines.append("Set RESCORE_CONFIRM=yes to actually spend and score this sample.")
    return "\n".join(lines)


def run_confirmed(plan: dict) -> str:
    extended = plan.get("extended", False)
    emitted = production_emitted_keys()
    print(f"Production scoring prompt emits {len(emitted)} keys: {emitted}")
    print(_contract_line(extended))

    scrape_time, scrape_time_source = _dataset_scrape_time(RESCORE_DATASET_ID)
    print(f"Scrape time for Post_Age_Hours/Engage_Before: {scrape_time.isoformat()} "
          f"(source: {scrape_time_source})")

    system_prompt = build_system_prompt()
    sampled = plan["sampled"]
    print(f"Scoring {len(sampled)} posts in batches of {BATCH_SIZE} "
          f"({-(-len(sampled) // BATCH_SIZE)} batches)...")

    results: list[dict | None] = [None] * len(sampled)
    batch_failures: list[str] = []
    # extended mode rebinds src.scoring._post_block for the ENTIRE scoring
    # loop below (all batches, one rebind) and restores it afterward even if
    # a batch raises -- see _extended_block_active()'s docstring for why a
    # rebind rather than a reimplementation of score_batch().
    block_ctx = _extended_block_active() if extended else contextlib.nullcontext()
    with block_ctx:
        for start in range(0, len(sampled), BATCH_SIZE):
            batch = sampled[start:start + BATCH_SIZE]
            records = [c["fixed_record"] for c in batch]
            try:
                batch_results = score_batch(records, scrape_time, system_prompt)
            except Exception as exc:  # noqa: BLE001 -- one bad batch must not kill the whole rescore
                msg = (f"batch {start // BATCH_SIZE + 1} "
                      f"(posts {start + 1}-{start + len(batch)}): "
                      f"{type(exc).__name__}: {exc}")
                print(f"  BATCH FAILED: {msg}")
                batch_failures.append(msg)
                continue
            for i, res in enumerate(batch_results):
                results[start + i] = res
            print(f"  batch {start // BATCH_SIZE + 1}: {len(batch_results)} scored")

    # Persist the RAW scores before building the report. Everything above this
    # line has already been paid for; build_full_report() is unbilled
    # formatting that can still raise (a missing baseline key, a None row).
    # Without this dump a formatting bug would destroy billed data and leave
    # only "batch N: 12 scored" in the log. Written next to the report so the
    # workflow's upload-artifact step collects it either way.
    raw_path = Path(RESCORE_REPORT_PATH).with_suffix(".raw.json")
    try:
        raw_path.write_text(json.dumps({
            "contract": _contract_line(extended),
            "extended": extended,
            "scrape_time_source": scrape_time_source,
            "batch_failures": batch_failures,
            "rows": [
                {"post_url": c["baseline"].get("Post_URL"),
                 "author": c["fixed_record"].get("AUTHOR_NAME"),
                 "recovered_company": c["fixed_record"].get("AUTHOR_CURRENT_COMPANY"),
                 "stratum": c.get("stratum"),
                 "production_baseline": c["baseline"],
                 "new_score": res}
                for c, res in zip(sampled, results)
            ],
        }, indent=2, default=str), encoding="utf-8")
        print(f"Raw scores written to {raw_path}")
    except Exception as exc:  # noqa: BLE001 -- never let the dump itself lose the run
        print(f"  WARNING: could not write raw dump ({type(exc).__name__}: {exc}); "
              f"the report below is the only copy.")

    return build_full_report(plan, results, batch_failures, scrape_time_source)





def _parse_int(value) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def build_full_report(plan: dict, results: list[dict | None],
                      batch_failures: list[str], scrape_time_source: str) -> str:
    sampled = plan["sampled"]
    lines: list[str] = []
    lines.append(f"# Rescore sample report")
    lines.append("")
    lines.append(f"dataset: `{RESCORE_DATASET_ID}`  n_requested={RESCORE_N}  "
                 f"n_sampled={len(sampled)}  scrape_time_source={scrape_time_source}")
    lines.append("")
    lines.append(_contract_line(plan.get("extended", False)))
    lines.append("")
    lines.append("## Sample plan")
    lines.append("")
    lines.append("**Stratified counts are NOT population estimates without reweighting.** "
                 "The priority strata below are deliberately OVERSAMPLED relative to their "
                 "true frequency in the dataset -- do not read, e.g., "
                 "\"12 of 60 non_us\" as \"20% of production posts are non-US.\"")
    lines.append("")
    for name, count in plan["realised"].items():
        lines.append(f"- {name}: {count} of {plan['available'].get(name, 0)}")
    lines.append("")

    if batch_failures:
        lines.append("## Batch failures")
        lines.append("")
        for msg in batch_failures:
            lines.append(f"- {msg}")
        lines.append("")

    lines.append("## Per-row results")
    lines.append("")
    lines.append("| Post_URL | Author | Company (before -> after) | ACTION (before -> after) "
                 "| F1 (before -> after) | ICP_Unverified (before -> after) |")
    lines.append("|---|---|---|---|---|---|")

    transition = Counter()
    changed = 0
    unchanged = 0
    newly_auto_skipped = 0
    engage_moves = 0
    f1_deltas: list[int] = []
    scored_n = 0

    for c, res in zip(sampled, results):
        baseline = c["baseline"]
        b_action = baseline.get("ACTION", "")
        b_f1 = _parse_int(baseline.get("F1_Score", ""))
        b_icp = baseline.get("ICP_Unverified", "")
        b_skip = baseline.get("Auto_Skip_Triggered", "")
        before_company = c["production_record"].get("AUTHOR_CURRENT_COMPANY", "")
        after_company = c["fixed_record"].get("AUTHOR_CURRENT_COMPANY", "")
        author = c["fixed_record"].get("AUTHOR_NAME", "")
        url = _short_url(c["fixed_record"].get("POST_URL", ""))

        if res is None:
            lines.append(f"| {url} | {author} | {before_company!r} -> {after_company!r} "
                         f"| {b_action} -> FAILED | {b_f1} -> - | {b_icp} -> - |")
            continue

        scored_n += 1
        n_action = res.get("ACTION", "")
        n_f1 = _parse_int(res.get("F1_Score", ""))
        n_icp = res.get("ICP_Unverified", "")
        n_skip = res.get("Auto_Skip_Triggered", "")

        lines.append(f"| {url} | {author} | {before_company!r} -> {after_company!r} "
                     f"| {b_action} -> {n_action} | {b_f1} -> {n_f1} | {b_icp} -> {n_icp} |")

        transition[(b_action, n_action)] += 1
        if b_action == n_action:
            unchanged += 1
        else:
            changed += 1
        if b_skip != "Yes" and n_skip == "Yes":
            newly_auto_skipped += 1
        if {b_action, n_action} == {"Engage", "Usually Engage"}:
            engage_moves += 1
        if b_f1 is not None and n_f1 is not None:
            f1_deltas.append(n_f1 - b_f1)

    lines.append("")
    lines.append("## Aggregate")
    lines.append("")
    lines.append(f"(sample size n={scored_n} scored of {len(sampled)} sampled, "
                 f"{len(batch_failures)} batch(es) failed -- see stratum weighting above "
                 f"before reading any figure below as a population rate)")
    lines.append("")
    lines.append("### ACTION transition matrix (before -> after)")
    lines.append("")
    lines.append("| Before | After | Count |")
    lines.append("|---|---|---|")
    for (b, a), cnt in sorted(transition.items(), key=lambda kv: -kv[1]):
        lines.append(f"| {b} | {a} | {cnt} |")
    lines.append("")
    lines.append(f"- changed: {changed}   unchanged: {unchanged}")
    lines.append(f"- newly auto-skipped (was not Auto_Skip_Triggered, now is): {newly_auto_skipped}")
    lines.append(f"- Engage <-> Usually Engage moves: {engage_moves}")
    if f1_deltas:
        mean_delta = sum(f1_deltas) / len(f1_deltas)
        lines.append(f"- mean F1 delta (n={len(f1_deltas)} rows with parseable "
                     f"baseline+new F1): {mean_delta:+.2f}")
    else:
        lines.append("- mean F1 delta: n/a (no row had a parseable baseline AND new F1)")
    lines.append("")

    eligible_before = sum(1 for c in sampled
                          if c["baseline"].get("ACTION") in ("Engage", "Usually Engage"))
    eligible_after = sum(1 for c, res in zip(sampled, results)
                         if res is not None and res.get("ACTION") in ("Engage", "Usually Engage"))
    lines.append("## Headline")
    lines.append("")
    if scored_n == 0:
        lines.append("No rows scored successfully -- every batch failed. Cannot say whether "
                     "the fix moves eligible supply.")
    else:
        delta_supply = eligible_after - eligible_before
        direction = "increased" if delta_supply > 0 else ("decreased" if delta_supply < 0 else "did not change")
        lines.append(f"On this {scored_n}-row STRATIFIED (not representative) sample, populating "
                     f"AUTHOR_CURRENT_COMPANY {direction} eligible ACTION (Engage/Usually Engage) "
                     f"from {eligible_before} to {eligible_after} rows ({delta_supply:+d}). "
                     f"This is oversampled toward the cases the fix should help most, so it is a "
                     f"ceiling on the effect, not a production-wide estimate -- re-weight by true "
                     f"stratum frequency before using this number for a supply projection.")
    return "\n".join(lines)


# --- stability mode -----------------------------------------------------------
# See the module docstring's STABILITY MODE section for the full design
# rationale and the pre-declared interpretation. This block mirrors
# calibrate_verifier.py's stability()/`_run_once` house pattern deliberately.

def stability_cost_guard(k: int) -> str | None:
    """Pure, offline decision: None if k is an allowed run count, else the
    refusal message to print. Never itself prints or exits -- callers decide
    what to do with the message, which is what makes this testable without a
    subprocess."""
    if k < 1:
        return f"--stability needs a positive run count, got {k}."
    if k > MAX_STABILITY_K:
        return (
            f"--stability {k} exceeds the cost guard of {MAX_STABILITY_K}. Each run is one "
            f"billed batch (~${STABILITY_COST_PER_BATCH_USD:.2f}/batch measured -- see the "
            f"module docstring's STABILITY MODE section); K=10 ~= "
            f"${STABILITY_COST_PER_BATCH_USD * 10:.2f}, K=25 ~= "
            f"${STABILITY_COST_PER_BATCH_USD * 25:.2f}. Raise MAX_STABILITY_K deliberately if "
            f"you really mean to spend this much in one run."
        )
    return None


def select_stability_batch(candidates: list[dict], seed: int = SAMPLE_SEED,
                            n: int = BATCH_SIZE) -> list[dict]:
    """Unbiased seeded draw of `n` candidates (each already carrying a
    production baseline -- see build_plan()/build_stability_plan()) that
    stays FIXED across every run in the sweep: called once, the resulting
    list and its order are reused for all K score_batch calls. Deliberately
    plain random.Random(seed).sample() over the WHOLE candidate pool -- no
    near-threshold weighting, no stratification. Weighting toward rows likely
    to flip would inflate the measured flip rate and misrepresent sampling
    choice as a property of the scoring model."""
    rng = random.Random(seed)
    return rng.sample(candidates, min(n, len(candidates)))


def build_stability_plan() -> dict | None:
    """Fetch, join to baseline, draw the fixed batch. Separated from
    build_plan() (which stratifies for the before/after mode) because
    stability mode wants an unbiased draw, not a stratified one -- see the
    module docstring. Returns None (after printing why) when there is
    nothing to score."""
    print(f"Fetching items from Apify dataset '{RESCORE_DATASET_ID}' "
          f"(FREE read of an existing dataset -- no actor run)...")
    items = fetch_items(RESCORE_DATASET_ID)
    print(f"  {len(items)} items")
    if not items:
        print("  No items in this dataset. Nothing to do.")
        return None

    print(f"Reading baseline from '{SCORED.tab}' (READ-ONLY)...")
    baseline_values = sheets.get_values(SCORED.all())
    baseline_rows = rows_to_dicts(baseline_values, list(SCORED.columns))
    baseline_by_url = {
        normalize_url(row["Post_URL"]): row for row in baseline_rows if row.get("Post_URL")
    }
    print(f"  {len(baseline_by_url)} baseline rows keyed by normalized Post_URL")

    candidates: list[dict] = []
    for item in items:
        # PRODUCTION records: plain map_record(item), NOT the author_profile-
        # fixed record build_fixed_record() builds for the before/after mode.
        # Production is what generated the rates being sized here.
        production_record = map_record(item)
        url_key = normalize_url(production_record.get("POST_URL", ""))
        baseline = baseline_by_url.get(url_key)
        if baseline is None:
            continue
        candidates.append({
            "fixed_record": production_record,
            "url_key": url_key,
            "baseline": baseline,
        })
    print(f"  {len(candidates)} of {len(items)} items have a production baseline "
          f"row to draw the stability batch from")
    if not candidates:
        print("  No candidates have a baseline. Nothing to do.")
        return None

    batch = select_stability_batch(candidates)
    scrape_time, scrape_time_source = _dataset_scrape_time(RESCORE_DATASET_ID)
    system_prompt = build_system_prompt()
    return {
        "batch": batch,
        "system_prompt": system_prompt,
        "scrape_time": scrape_time,
        "scrape_time_source": scrape_time_source,
    }


def _run_stability_batch_once(batch: list[dict], scrape_time, system_prompt: str) -> list[dict] | None:
    """One score_batch call over the FIXED batch, in fixed order -> list of
    result dicts (same order as `batch`), or None on failure. Deliberately
    broad except, same reasoning as calibrate_verifier._run_once: this is a
    measurement harness, and one bad reply must cost one sample, not the
    whole sweep."""
    records = [c["fixed_record"] for c in batch]
    try:
        return score_batch(records, scrape_time, system_prompt)
    except Exception as exc:  # noqa: BLE001 -- see docstring
        print(f"    run failed ({type(exc).__name__}: {exc})")
        return None


def summarise_stability(runs: list[list[dict] | None], records: list[dict]) -> dict:
    """Pure aggregation -- no network, no API, drives the report AND the
    tests directly. `runs` is length k_requested; entries are either a
    list[dict] of len(records) score_batch results in FIXED order (one
    failed run must not misalign the rest) or None for a failed run (dropped
    from every rate, not counted as a sample). `records` is per-row metadata
    (post_url, author) for the report, same order as every non-None run.

    ELIGIBLE is defined identically to build_full_report(): ACTION in
    ("Engage", "Usually Engage")."""
    ok_runs = [r for r in runs if r is not None]
    k_ok = len(ok_runs)
    n = len(records)

    rows = []
    for idx in range(n):
        actions = [run[idx].get("ACTION", "") for run in ok_runs]
        counts = Counter(actions)
        stable = len(counts) <= 1
        eligible_flags = [a in ("Engage", "Usually Engage") for a in actions]
        eligible_flip = len(set(eligible_flags)) > 1

        totals = [t for t in (_parse_int(run[idx].get("Total_Score")) for run in ok_runs) if t is not None]
        f1s = [t for t in (_parse_int(run[idx].get("F1_Score")) for run in ok_runs) if t is not None]

        # F1_Reason is carried ONLY for flipping rows, and only distinct
        # strings -- calibrate_verifier's docstring records that discarding
        # failing_rule made an earlier flip-rate measurement nearly useless
        # to act on; this is the same mistake avoided in the other direction.
        reasons = (sorted({(run[idx].get("F1_Reason") or "").strip() for run in ok_runs})
                   if not stable else [])

        rows.append({
            "index": idx,
            "post_url": records[idx].get("post_url", ""),
            "author": records[idx].get("author", ""),
            "actions": dict(counts),
            "stable": stable,
            "eligible_flip": eligible_flip,
            "min_total_score": min(totals) if totals else None,
            "max_total_score": max(totals) if totals else None,
            "min_f1_score": min(f1s) if f1s else None,
            "max_f1_score": max(f1s) if f1s else None,
            "f1_reasons_on_flip": reasons,
        })

    eligible_counts = [
        sum(1 for idx in range(n) if run[idx].get("ACTION", "") in ("Engage", "Usually Engage"))
        for run in ok_runs
    ]
    action_flip_rows = sum(1 for r in rows if not r["stable"])
    eligible_flip_rows = sum(1 for r in rows if r["eligible_flip"])

    return {
        "k_requested": len(runs),
        "k_ok": k_ok,
        "n_rows": n,
        "rows": rows,
        "eligible_counts": eligible_counts,
        "eligible_min": min(eligible_counts) if eligible_counts else None,
        "eligible_max": max(eligible_counts) if eligible_counts else None,
        "eligible_mean": (sum(eligible_counts) / len(eligible_counts)) if eligible_counts else None,
        "action_flip_rows": action_flip_rows,
        "eligible_flip_rows": eligible_flip_rows,
    }


def render_stability_report(summary: dict) -> str:
    """summary -> the markdown report. Pure formatting over summarise_stability's
    output; no network, no API. Statistical honesty section mirrors
    calibrate_verifier's "REPORTED AS A RATE" discipline: a zero-flip result
    is reported as a BOUND (rule of three), never as proof of stability."""
    k_ok = summary["k_ok"]
    lines: list[str] = []
    lines.append("# Rescore stability sweep")
    lines.append("")
    lines.append(f"k_requested={summary['k_requested']}  k_ok={k_ok}  n_rows={summary['n_rows']}")
    lines.append("")
    if k_ok == 0:
        lines.append("No usable runs -- every call failed. Nothing to report.")
        return "\n".join(lines)

    lines.append("## Per-row results")
    lines.append("")
    lines.append("| # | Post_URL | Author | ACTION counts | Verdict | ELIGIBLE flip | "
                 "Total_Score (min-max) | F1_Score (min-max) |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for r in summary["rows"]:
        actions_str = ", ".join(f"{a}:{n}" for a, n in sorted(r["actions"].items(), key=lambda kv: -kv[1]))
        total_range = (f"{r['min_total_score']}-{r['max_total_score']}"
                       if r["min_total_score"] is not None else "-")
        f1_range = (f"{r['min_f1_score']}-{r['max_f1_score']}"
                    if r["min_f1_score"] is not None else "-")
        lines.append(
            f"| {r['index'] + 1} | {_short_url(r['post_url'])} | {r['author']} | {actions_str} | "
            f"{'stable' if r['stable'] else 'FLIPS'} | {'YES' if r['eligible_flip'] else 'no'} | "
            f"{total_range} | {f1_range} |"
        )
    lines.append("")

    flipping = [r for r in summary["rows"] if not r["stable"]]
    if flipping:
        lines.append("### F1_Reason on flipping rows")
        lines.append("")
        for r in flipping:
            lines.append(f"- row {r['index'] + 1} ({r['author']}):")
            for reason in r["f1_reasons_on_flip"]:
                lines.append(f"    - {reason!r}")
        lines.append("")

    lines.append("## Batch-level")
    lines.append("")
    lines.append(f"- eligible count per run (k={k_ok}): {summary['eligible_counts']}")
    lines.append(f"- eligible min / max / mean: {summary['eligible_min']} / "
                 f"{summary['eligible_max']} / {summary['eligible_mean']:.2f}")
    lines.append(f"- rows that flipped ACTION: {summary['action_flip_rows']}/{summary['n_rows']}")
    lines.append(f"- rows that flipped ELIGIBLE: {summary['eligible_flip_rows']}/{summary['n_rows']}")
    lines.append("")

    lines.append("## Statistical honesty")
    lines.append("")
    if summary["action_flip_rows"] == 0:
        # Rule of three: with zero events in k trials, the 95% CI upper bound
        # on the true per-trial rate is approximately 3/k.
        bound = min(3.0 / k_ok, 1.0) * 100
        lines.append(f"Zero rows flipped ACTION across k={k_ok} runs. This does NOT prove "
                     f"stability -- it BOUNDS it. Rule of three: 95% CI upper bound on the "
                     f"true per-row flip rate is approximately 3/k = {bound:.1f}%.")
    else:
        lines.append(f"{summary['action_flip_rows']} row(s) flipped ACTION across k={k_ok} runs. "
                     f"Per-row rates below are reported as a fraction of k, not extrapolated:")
        for r in flipping:
            n_distinct_max = max(r["actions"].values())
            flip_count = k_ok - n_distinct_max
            lines.append(f"  - row {r['index'] + 1} ({r['author']}): flipped in at least "
                         f"{flip_count}/{k_ok} runs (majority value held {n_distinct_max}/{k_ok})")
    lines.append("")

    if summary["eligible_flip_rows"] == 0:
        bound = min(3.0 / k_ok, 1.0) * 100
        lines.append(f"Zero rows flipped ELIGIBLE across k={k_ok} runs. Same caveat: this "
                     f"bounds the ELIGIBLE flip rate at approximately {bound:.1f}% (rule of "
                     f"three), it does not prove it is zero.")
    lines.append("")

    lines.append("## Pre-declared interpretation")
    lines.append("")
    if summary["eligible_flip_rows"] > 0:
        lines.append(">= 1 row flipped ELIGIBLE: per-row ACTION is materially nondeterministic, "
                     "and the gate's -1 delta (docs/architecture_review_measurements.md) is "
                     "CONFIRMED noise. Every single-pass funnel rate in that document needs an "
                     "error bar it does not currently carry.")
    elif summary["action_flip_rows"] > 0:
        lines.append("Rows flipped ACTION but ELIGIBLE never flipped: the noise is real but "
                     "stays inside Monitor/Skip and does not move supply. Funnel eligible-rates "
                     "are sturdier than the raw ACTION-flip count makes them look.")
    else:
        lines.append("Zero flips at this k: the gate's 2-of-4 duplicate-group flips were NOT "
                     "pure sampling noise. The likeliest alternative is a batch-composition/"
                     "position effect -- this sweep deliberately holds batch composition and "
                     "position fixed, which the gate run did not. That is a different, more "
                     "interesting finding and needs its own experiment; it does not mean "
                     "scoring is deterministic after all.")
    lines.append("")
    lines.append("Reminder: the gate's 2-of-4 duplicate-group observation that MOTIVATED this "
                 "sweep is not pooled into any rate above -- it is the sample that made someone "
                 "look, and pooling it would bias the rate upward.")
    return "\n".join(lines)


def stability_mode(k: int) -> int:
    """Entry point for --stability K / RESCORE_STABILITY_K. Runs INSTEAD of
    the normal before/after flow. Same spend gate as the rest of the script:
    nothing billed unless RESCORE_CONFIRM == "yes". Same read-only posture:
    build_stability_plan() only ever reads (fetch_items, sheets.get_values),
    never writes."""
    guard = stability_cost_guard(k)
    if guard:
        print(guard)
        return 1

    print(f"STABILITY SWEEP -- one fixed batch of {BATCH_SIZE} production records, "
          f"scored {k} times at fixed configuration (same batch, same order, every run).")
    print(f"  dataset={RESCORE_DATASET_ID}  k={k}  confirm={RESCORE_CONFIRM!r}")
    print(f"  report -> {RESCORE_REPORT_PATH}")
    print()

    plan = build_stability_plan()
    if plan is None:
        return 2
    batch = plan["batch"]
    records = [
        {"post_url": c["baseline"].get("Post_URL", ""), "author": c["fixed_record"].get("AUTHOR_NAME", "")}
        for c in batch
    ]

    print(f"\nFixed batch selected ({len(batch)} records, seed={SAMPLE_SEED}):")
    for rec in records:
        print(f"  {_short_url(rec['post_url'])} -- {rec['author']}")

    sample_user_len = len(str(batch[0]["fixed_record"])) if batch else 400
    per_run_cost = estimate_cost(len(batch), plan["system_prompt"], sample_user_len)
    total_estimate = per_run_cost["total_usd"] * k
    measured_estimate = STABILITY_COST_PER_BATCH_USD * k
    print(f"\nEstimated cost (HEURISTIC, char-count based, ZERO Anthropic calls made to "
          f"produce this number): ${per_run_cost['total_usd']:.4f}/run x {k} runs ~= "
          f"${total_estimate:.4f}")
    print(f"Cross-check against the measured figure cited in the module docstring "
          f"(~${STABILITY_COST_PER_BATCH_USD:.2f}/batch): ~${measured_estimate:.2f}")

    if RESCORE_CONFIRM.strip() != "yes":
        print("\nSet RESCORE_CONFIRM=yes to actually spend and run this sweep.")
        return 0

    runs: list[list[dict] | None] = []
    for i in range(1, k + 1):
        print(f"  run {i}/{k} ...")
        runs.append(_run_stability_batch_once(batch, plan["scrape_time"], plan["system_prompt"]))

    # Persist raw per-run results BEFORE building the report -- everything
    # above this line is already paid for; report formatting is unbilled and
    # can still raise (a missing key, a None row), same reasoning as
    # run_confirmed()'s raw dump.
    raw_path = Path(RESCORE_REPORT_PATH).with_suffix(".stability.json")
    try:
        raw_path.write_text(json.dumps({
            "k_requested": k,
            "scrape_time_source": plan["scrape_time_source"],
            "records": records,
            "runs": runs,
        }, indent=2, default=str), encoding="utf-8")
        print(f"Raw per-run results written to {raw_path}")
    except Exception as exc:  # noqa: BLE001 -- never let the dump itself lose the run
        print(f"  WARNING: could not write raw dump ({type(exc).__name__}: {exc}); "
              f"the report below is the only copy.")

    summary = summarise_stability(runs, records)
    report = render_stability_report(summary)
    print()
    print(report)

    report_path = Path(RESCORE_REPORT_PATH)
    stability_report_path = report_path.with_name(report_path.stem + ".stability" + report_path.suffix)
    stability_report_path.write_text(report, encoding="utf-8")
    print(f"\nStability report written to {stability_report_path}")
    return 0


def _resolve_stability_k() -> tuple[bool, int]:
    """(requested, k). requested=False means run the normal before/after
    flow. --stability in sys.argv takes priority over RESCORE_STABILITY_K
    (the workflow's plumbing) -- an explicit CLI flag should never be
    silently overridden by an env var. `--stability` with no trailing
    integer defaults to STABILITY_DEFAULT_K (10), the same default main()
    would apply if RESCORE_STABILITY_K were merely present-but-empty."""
    if "--stability" in sys.argv:
        i = sys.argv.index("--stability")
        if i + 1 < len(sys.argv) and not sys.argv[i + 1].startswith("--"):
            try:
                return True, int(sys.argv[i + 1])
            except ValueError:
                print(f"--stability needs an integer, got {sys.argv[i + 1]!r}")
                return True, -1  # forces the guard to refuse (k < 1) rather than crash
        return True, STABILITY_DEFAULT_K

    env_k = os.environ.get("RESCORE_STABILITY_K", "").strip()
    if env_k:
        try:
            return True, int(env_k)
        except ValueError:
            print(f"RESCORE_STABILITY_K needs an integer, got {env_k!r}")
            return True, -1

    return False, 0


def extended_refusal(extended: bool, extra_keys: list[str]) -> str | None:
    """Pure, offline decision: None if the run may proceed, else the refusal
    message to print. Same house pattern as stability_cost_guard() just above
    -- never itself prints or exits, so callers decide what to do with the
    message and this stays testable without a subprocess. `extra_keys` is
    passed in rather than read via a call to extended_only_keys() inside this
    function, same reasoning stability_cost_guard() takes `k` as a parameter
    instead of reading module globals: it keeps this function trivially
    testable with a synthetic key list, independent of whatever the real repo's
    contract currently is.

    extended=False always returns None -- this function only ever refuses
    extended-mode requests, never the normal path. extended=True with a
    non-empty extra_keys also returns None: that is the shape a future rubric
    patch would produce if it adds a new rubric-input field before wiring it
    into production's _post_block, and extended mode should be allowed to run
    in exactly that case. extended=True with an EMPTY extra_keys is the
    current, real state of this branch as of Patches 52/53/54 -- refuse."""
    if not extended:
        return None
    if extra_keys:
        return None
    return (
        "--extended / RESCORE_EXTENDED requested, but there is nothing left to "
        "isolate: Patches 52/53/54 shipped AUTHOR_LOCATION, "
        "AUTHOR_CONCURRENT_COMPANIES and AUTHOR_DATA_GAPS into production's own "
        "15-key scoring contract (src/scoring.py:_post_block), so "
        "extended_only_keys() is now empty. Running extended mode today would "
        "silently send the exact same prompt as normal mode, twice, at real "
        "billed cost, measuring nothing. Refusing rather than running degenerate "
        "-- use normal mode, which now IS the 15-key-contract experiment."
    )


def _resolve_extended() -> bool:
    """Whether the EXTENDED 15-key contract is in force. `--extended` in
    sys.argv takes priority over RESCORE_EXTENDED (the workflow's plumbing),
    same precedence rule as _resolve_stability_k(): an explicit CLI flag
    should never be silently overridden by an env var. Default is False --
    unset env, no flag -> production's 12 keys, unchanged from before this
    mode existed."""
    if "--extended" in sys.argv:
        return True
    return os.environ.get("RESCORE_EXTENDED", "").strip().lower() == "yes"


def main() -> int:
    # Stability mode is dispatched FIRST and returns directly: it is a
    # different experiment, not a variant of the before/after flow, and it is
    # bounded by BATCH_SIZE and K rather than by RESCORE_N -- so the RESCORE_N
    # guard below is not the relevant cost guard for it (stability_cost_guard
    # is, and stability_mode applies it before anything is fetched or spent).
    stability_requested, stability_k = _resolve_stability_k()
    if stability_requested:
        return stability_mode(stability_k)

    if RESCORE_N > MAX_RESCORE_N:
        print(f"RESCORE_N={RESCORE_N} exceeds the cost guard of {MAX_RESCORE_N}. "
              f"Raise MAX_RESCORE_N deliberately if you really mean to score this many.")
        return 1

    extended = _resolve_extended()
    refusal = extended_refusal(extended, extended_only_keys())
    if refusal:
        print(refusal)
        return 1

    print("RESCORE SAMPLE -- rescore a stratified sample with AUTHOR_CURRENT_COMPANY "
          "populated, diffed against the free production baseline.")
    print(f"  dataset={RESCORE_DATASET_ID}  n={RESCORE_N}  confirm={RESCORE_CONFIRM!r}  "
          f"extended={extended}")
    print(f"  report -> {RESCORE_REPORT_PATH}")
    print(_contract_line(extended))
    print()

    plan = build_plan(extended=extended)
    if plan is None:
        return 2

    if RESCORE_CONFIRM.strip() != "yes":
        report = dry_run_report(plan)
    else:
        report = run_confirmed(plan)

    print()
    print(report)
    Path(RESCORE_REPORT_PATH).write_text(report, encoding="utf-8")
    print(f"\nReport written to {RESCORE_REPORT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
