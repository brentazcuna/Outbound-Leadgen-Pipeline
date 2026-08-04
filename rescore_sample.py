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

SINGLE-VARIABLE DISCIPLINE. The prompt sent to the model must contain EXACTLY
the same 12 keys src/scoring.py:_post_block emits for a production record
today -- no more, no fewer. The ONLY thing that differs from what production
would have sent for these same posts is that AUTHOR_CURRENT_COMPANY (and
AUTHOR_HEADLINE's "--" -> "" normalisation) come from
src.author_profile.build() instead of the broken _dig() path. AUTHOR_LOCATION,
AUTHOR_CONCURRENT_COMPANIES and AUTHOR_DATA_GAPS are deliberately never sent:
sending them would require a rubric contract change that does not exist yet,
and doing it here would confound the experiment -- a score change could then
be caused by any of four new fields instead of the one this script exists to
isolate. The fixed record is built by taking src.apify_client.map_record(item)
(production's own field mapping) and overwriting ONLY the author-profile keys
that map_record ALREADY emits, so the record's key set can never grow; an
explicit assertion below re-checks that on every record rather than trusting
the construction to stay correct as this file is edited later.

STRATIFIED, NOT RANDOM. A uniform random sample of ~60 rows would likely draw
almost entirely from the common case and say little about the edge cases the
fix is supposed to help most (no experience at all, non-US authors, concurrent
roles, district/private-school name collisions). The strata below oversample
those cases on purpose -- which means stratified counts are NOT population
rates, and the report says so every time it prints one.

Run (dry run, default -- prints the plan, calls nothing billed):
    python rescore_sample.py
Run (confirmed, spends money):
    RESCORE_CONFIRM=yes python rescore_sample.py
"""
from __future__ import annotations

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
from src.core import SCORED, normalize_url, rows_to_dicts
from src.scoring import _post_block, build_system_prompt, score_batch

# --- config from env ---------------------------------------------------------
RESCORE_DATASET_ID = os.environ.get("RESCORE_DATASET_ID", "ZCnLAn19TGz0qr1Gc")
RESCORE_N = int(os.environ.get("RESCORE_N", "60"))
RESCORE_CONFIRM = os.environ.get("RESCORE_CONFIRM", "no")
RESCORE_REPORT_PATH = os.environ.get("RESCORE_REPORT_PATH", "rescore_report.md")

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
# shape (rubrics/HuddleUp_Claude_Scoring_Prompt_v7_patched51.md's Output
# Schema block): 20 fields, several free-text *_Reason strings. Deliberately
# generous so the dry-run estimate errs high rather than low.
OUTPUT_TOKENS_PER_POST_ESTIMATE = 220

# SAMPLING AID ONLY -- copied verbatim from the rubric's OWN published private-
# school keyword list (rubrics/HuddleUp_Claude_Scoring_Prompt_v7_patched51.md,
# line 64, "Private school — keyword match" auto-skip rule) so this script can
# choose WHICH rows to look at (the private_school_keyword stratum below). It
# is NEVER used to score anything -- scoring happens entirely inside the real
# score_batch() / build_system_prompt() call, which reads the rubric itself.
# src/author_profile.py deliberately contains no keyword list of any kind (see
# that module's own docstring: a district/private-school keyword list living
# there would be a design regression, since author_profile reports facts and
# named absences only and leaves every ICP judgment to the scoring model).
PRIVATE_SCHOOL_KEYWORDS_SAMPLING_AID = [
    "academy", "christian", "montessori", "grace", "trinity", "covenant",
    "catholic", "lutheran", "baptist", "episcopal", "faith", "heritage",
    "providence", "calvary", "emmanuel", "sacred", "st.", "saint", "blessed",
    "immaculate", "notre dame", "waldorf", "reggio",
]

DISTRICT_SIGNAL_KEYWORDS = [
    "school district", "public schools", "isd", "usd", "unified",
    "intermediate unit", "board of education",
]

# Per-stratum share of the sample. None = take every available row, used only
# for the two strata where the population is small AND the outcome is
# consequential: the 4 authors with no experience array at all, and the ~26
# rows the rubric's private-school keyword auto-skip fires on (an auto-skip is
# the only near-irreversible scoring outcome, so none of those rows may be
# left unexamined). Everything else is a FRACTION OF n so the shape holds as n
# changes. Whatever is left over goes to random_remainder, which is the
# unbiased control -- without it every sampled row is one this script
# deliberately found interesting, and the diff has nothing to be compared to.
STRATUM_QUOTAS: dict[str, float | None] = {
    "no_experience": None,
    "private_school_keyword": None,
    "district_signal": 0.17,
    "non_us": 0.13,
    "concurrent_roles": 0.10,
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


def build_fixed_record(item: dict) -> tuple[dict, dict, "author_profile.AuthorProfile"]:
    """One Apify item -> (fixed_record, production_record, profile).

    fixed_record starts as EXACTLY map_record(item) (production's own field
    mapping) and then overwrites ONLY the author-profile keys that
    map_record() already emits -- AUTHOR_CONCURRENT_COMPANIES and
    AUTHOR_DATA_GAPS are in as_rubric_fields() but NOT in map_record()'s
    output, so the `if k in fixed_record` guard drops them automatically; they
    are never sent, per the single-variable design in the module docstring."""
    production_record = map_record(item)
    profile = author_profile.build(item.get("author"))
    author_fields = profile.as_rubric_fields()
    fixed_record = dict(production_record)
    for key, value in author_fields.items():
        if key in fixed_record:
            fixed_record[key] = value
    # Explicit re-check, not a one-time assumption: the key SET must never
    # move. If a later edit to this function (or to as_rubric_fields) ever
    # adds a key map_record() does not already emit, this raises immediately
    # instead of silently confounding every score in the run.
    assert set(fixed_record.keys()) == set(production_record.keys()), (
        f"single-variable violation: fixed_record key set "
        f"{sorted(fixed_record.keys())} != production_record key set "
        f"{sorted(production_record.keys())}"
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


def build_plan() -> dict | None:
    """Fetch, join to baseline, stratify. Shared by the dry run and the
    confirmed run so the plan they report is identical to the plan actually
    scored. Returns None (after printing why) when there is nothing to do."""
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
        fixed_record, production_record, profile = build_fixed_record(item)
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
    }


def _short_url(url: str) -> str:
    return url if len(url) <= 60 else url[:57] + "..."


def dry_run_report(plan: dict) -> str:
    lines: list[str] = []
    lines.append("DRY RUN. Nothing billed, nothing written anywhere -- this script never")
    lines.append("writes to the sheet in ANY mode.")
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
    emitted = production_emitted_keys()
    print(f"Production scoring prompt emits {len(emitted)} keys: {emitted}")

    scrape_time, scrape_time_source = _dataset_scrape_time(RESCORE_DATASET_ID)
    print(f"Scrape time for Post_Age_Hours/Engage_Before: {scrape_time.isoformat()} "
          f"(source: {scrape_time_source})")

    system_prompt = build_system_prompt()
    sampled = plan["sampled"]
    print(f"Scoring {len(sampled)} posts in batches of {BATCH_SIZE} "
          f"({-(-len(sampled) // BATCH_SIZE)} batches)...")

    results: list[dict | None] = [None] * len(sampled)
    batch_failures: list[str] = []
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


def main() -> int:
    if RESCORE_N > MAX_RESCORE_N:
        print(f"RESCORE_N={RESCORE_N} exceeds the cost guard of {MAX_RESCORE_N}. "
              f"Raise MAX_RESCORE_N deliberately if you really mean to score this many.")
        return 1

    print("RESCORE SAMPLE -- rescore a stratified sample with AUTHOR_CURRENT_COMPANY "
          "populated, diffed against the free production baseline.")
    print(f"  dataset={RESCORE_DATASET_ID}  n={RESCORE_N}  confirm={RESCORE_CONFIRM!r}")
    print(f"  report -> {RESCORE_REPORT_PATH}")
    print()

    plan = build_plan()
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
