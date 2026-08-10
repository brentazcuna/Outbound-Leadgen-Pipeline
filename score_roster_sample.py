"""Score a small hand-picked sample of regional education service agency
employee posts to answer two questions about the scoring rubric's F1/F2 tier
behavior. Sibling to rescore_sample.py; mirrors its house style closely.

WHAT IT ANSWERS.

  Q1. Does the scoring model recognize a regional service agency as the
      F1=14 tier when the employer NAME carries no agency-type token? "Oakland
      Schools" is a Michigan ISD (Intermediate School District) with no token
      in its name; "Region 4 ESC" and "Capital Region BOCES" carry an obvious
      token ("ESC", "BOCES"). If F1 only fires on the token, a real ISD/ESA
      employee with a plain-sounding employer name would be scored as a lower
      tier than the rubric intends.

  Q2. Where is the "literacy cliff"? F2 and F4 are 40 of the rubric's 80
      points and are literacy-gated. These agency posts span MTSS, math,
      school health, school safety and AI strategy -- topics a regional
      service agency legitimately posts about -- none of them literacy. How
      far from literacy can a post drift and still clear the Total_Score >= 45
      eligibility floor?

WHAT IT COSTS. Dry run (default): ZERO Anthropic calls, a char-count
heuristic estimate only (see estimate_cost(), copied from rescore_sample.py --
same CHARS_PER_TOKEN_ESTIMATE, same reasoning: the dry run cannot use the free
count_tokens() endpoint because that endpoint itself is an Anthropic call).
Confirmed run (ROSTER_CONFIRM=yes): real billed Anthropic calls through
score_batch(), standard tier pricing as of this repo -- $5/M input tokens,
$25/M output, $6.25/M cache write, $0.50/M cache read (same figures
rescore_sample.py cites; verify against
https://platform.claude.com/docs/en/about-claude/pricing before trusting this
for an actual go/no-go spend decision). Capped at ROSTER_MAX records
(default 40, refuses outright above 60) -- at BATCH_SIZE=12 that is at most 5
batches.

WHAT IT CAN AND CANNOT TOUCH. Reads two EXISTING, already-collected Apify
datasets via fetch_items() -- a free GET against already-collected data, never
an actor run; this file never imports or calls run_scrape. Maps records with
src.apify_client.map_record(item), production's own field mapping -- not
reimplemented here. Scores with src.scoring.build_system_prompt() and
score_batch(), production's own scoring call -- not reimplemented here. NEVER
WRITES TO ANY SHEET: this file contains no import of the sheets module (under
any spelling -- bare, package-relative, or dotted-attribute) anywhere in its
source, and does not call update_values, append_rows, batch_update_values,
ensure_tab or ensure_columns. tests_logic.py statically scans this file's
source to enforce all of that, the same discipline it already applies to
rescore_sample.py. (This paragraph deliberately avoids spelling out the
literal import forms it forbids -- writing them here verbatim would make this
very docstring trip that same scan.)

WHY. Regional education service agencies (ISDs, ESCs, BOCES, county offices
of education, and similarly-named intermediate units) are a specific ICP edge
case: the rubric's ICP language and F1 tier structure may or may not be
scoring them correctly, especially when the employer name gives the model no
lexical hint. This script MEASURES that -- it does not decide whether a
rubric patch is needed. It is cheap (small n, capped spend), isolated (no
sheet writes, no scrape spend), and free to plan (the dry run costs nothing)
-- exactly the kind of measurement that should happen before any rubric-patcher
session touches F1 or F2 language for this ICP.

Run (dry run, default -- prints the plan, calls nothing billed):
    python score_roster_sample.py
Run (confirmed, spends money):
    ROSTER_CONFIRM=yes python score_roster_sample.py
Run (FREE population sizing -- scores nothing, calls no model, returns before
the spend gate; ignores ROSTER_MAX because that guard is about cost):
    ROSTER_STATS=yes python score_roster_sample.py
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, ".")
from src.apify_client import fetch_items, map_record
from src.core import normalize_url
from src.scoring import build_system_prompt, score_batch

# --- config from env ---------------------------------------------------------
# Default two datasets: 25-item roster-only mixed-topic set, and a 9-item
# roster x "literacy" topic set. Both already-collected -- reading either is a
# FREE GET (fetch_items), never an actor run.
DEFAULT_ROSTER_DATASETS = ["pqiWy7leLpZb3PLjW", "nVRIgLYlOEWdCidvV"]
ROSTER_DATASETS = (
    [d.strip() for d in os.environ["ROSTER_DATASETS"].split(",") if d.strip()]
    if os.environ.get("ROSTER_DATASETS", "").strip()
    else DEFAULT_ROSTER_DATASETS
)
ROSTER_CONFIRM = os.environ.get("ROSTER_CONFIRM", "no")
# ROSTER_STATS=yes: report concurrent-employer statistics and exit WITHOUT
# scoring anything. Free -- fetch_items() is a GET against an already-collected
# dataset and nothing below calls the model. Exists to size the population a
# Patch 56 (concurrent-employer conflict resolution) would touch, on
# production-representative data rather than on a roster sample enriched for
# agency staff. Checked BEFORE the ROSTER_CONFIRM gate, so it can never spend.
ROSTER_STATS = os.environ.get("ROSTER_STATS", "no")
ROSTER_MAX = int(os.environ.get("ROSTER_MAX", "40"))
ROSTER_REPORT_PATH = os.environ.get("ROSTER_REPORT_PATH", "roster_report.md")

# Cost guard: refuse outright above 60. At BATCH_SIZE=12 that is 5 batches,
# the same shape rescore_sample.py's MAX_RESCORE_N guard uses for its own cost
# ceiling.
MAX_ROSTER_MAX = 60

# src/config.py's Config.scoring_batch_size property documents the Patch 18
# default as 12 (`int(float(self.raw.get("scoring_batch_size", "12")))`).
# HARDCODED HERE rather than imported: this script must never import the
# sheets module (hard constraint, see module docstring), and src/config.py's
# own module pulls that same module in at its own top on a package-relative
# line -- so importing src.config would transitively drag it in too, which
# this file is forbidden from doing (deliberately not spelling out that
# import line verbatim here -- same reasoning as the module docstring). This
# constant is therefore the CODE default only; this script has no way to see
# a live Config-tab override, which is fine because it never touches the
# sheet at all (it only reads two free Apify
# datasets and calls the scoring model directly).
BATCH_SIZE = 12

# --- pricing (standard tier, per million tokens; verify against
# https://platform.claude.com/docs/en/about-claude/pricing before trusting
# this for an actual go/no-go spend decision -- copied from rescore_sample.py,
# confirmed current as of this repo)
INPUT_PER_M = 5.00
OUTPUT_PER_M = 25.00
CACHE_WRITE_PER_M = 6.25
CACHE_READ_PER_M = 0.50

# Rough, UNMEASURED heuristic (~4 chars/token for English prose), used ONLY
# for the dry-run estimate, which must make ZERO Anthropic calls -- so it
# cannot use the free count_tokens() endpoint. Errs toward overestimating.
# Copied from rescore_sample.py's own CHARS_PER_TOKEN_ESTIMATE.
CHARS_PER_TOKEN_ESTIMATE = 4.0

# Output tokens per scored post, UNMEASURED, same figure rescore_sample.py
# uses (20-field output schema with several free-text *_Reason strings).
# Deliberately generous so the dry-run estimate errs high rather than low.
OUTPUT_TOKENS_PER_POST_ESTIMATE = 220

ELIGIBILITY_FLOOR = 45  # Total_Score >= this clears the eligibility floor.


def _parse_int(value) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def estimate_cost(n_sampled: int, system_prompt: str, sample_user_len: int) -> dict:
    """Char-count heuristic ONLY -- copied from rescore_sample.py's
    estimate_cost(). The dry run must make ZERO Anthropic calls, so this
    cannot use the free count_tokens() endpoint."""
    n_batches = -(-n_sampled // BATCH_SIZE)  # ceil
    system_tokens = len(system_prompt) / CHARS_PER_TOKEN_ESTIMATE
    avg_batch_user_tokens = (sample_user_len * min(BATCH_SIZE, n_sampled)) / CHARS_PER_TOKEN_ESTIMATE
    # System prompt is cached: batch 1 pays a cache WRITE, every later batch
    # in the same run pays a cache READ instead of full input price.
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


def _short(s: str, n: int = 60) -> str:
    s = s or ""
    return s if len(s) <= n else s[: n - 3] + "..."


def build_plan() -> dict | None:
    """Fetch every dataset in ROSTER_DATASETS, map with map_record(), dedup by
    normalized POST_URL (first occurrence wins), drop null-content rows, cap
    at ROSTER_MAX. Shared by the dry run and the confirmed run so the plan
    reported is identical to the plan actually scored. Returns None (after
    printing why) when there is nothing to do."""
    per_dataset_counts: dict[str, int] = {}
    all_items: list[dict] = []
    for dataset_id in ROSTER_DATASETS:
        print(f"Fetching items from Apify dataset '{dataset_id}' "
              f"(FREE read of an existing dataset -- no actor run)...")
        items = fetch_items(dataset_id)
        print(f"  {len(items)} items")
        per_dataset_counts[dataset_id] = len(items)
        all_items.extend(items)

    if not all_items:
        print("No items in any dataset. Nothing to do.")
        return None

    mapped = [map_record(item) for item in all_items]

    # Null-content guard: map_record() sets POST_TEXT_SCORING to None when
    # item["content"] is not a string. Tracked SEPARATELY from the dedup
    # count below -- these two drop reasons must never be conflated.
    null_content_dropped = 0
    non_null: list[dict] = []
    for record in mapped:
        if record.get("POST_TEXT_SCORING") is None:
            null_content_dropped += 1
        else:
            non_null.append(record)
    print(f"Dropped {null_content_dropped} record(s) for null POST_TEXT_SCORING "
          f"(map_record()'s null-content guard).")

    # Dedup by normalized POST_URL, keeping the FIRST occurrence in fetch
    # order (datasets fetched in ROSTER_DATASETS order, items within a
    # dataset in fetch_items() order).
    seen_urls: set[str] = set()
    deduped: list[dict] = []
    dedup_dropped = 0
    for record in non_null:
        url_key = normalize_url(record.get("POST_URL", ""))
        if url_key in seen_urls:
            dedup_dropped += 1
            continue
        seen_urls.add(url_key)
        deduped.append(record)
    print(f"Dropped {dedup_dropped} duplicate(s) by normalized POST_URL "
          f"(kept first occurrence in fetch order).")

    print(f"{len(deduped)} candidate record(s) after null-content and dedup drops "
          f"(of {len(mapped)} mapped, {len(all_items)} raw items).")

    if not deduped:
        print("No candidates remain after filtering. Nothing to do.")
        return None

    capped = len(deduped) > ROSTER_MAX
    sampled = deduped[:ROSTER_MAX]
    if capped:
        print(f"Candidate count ({len(deduped)}) exceeds ROSTER_MAX ({ROSTER_MAX}); "
              f"taking the first {ROSTER_MAX} in stable (fetch/dedup) order.")

    return {
        "per_dataset_counts": per_dataset_counts,
        "raw_item_count": len(all_items),
        "mapped_count": len(mapped),
        "null_content_dropped": null_content_dropped,
        "dedup_dropped": dedup_dropped,
        "candidate_count": len(deduped),
        "capped": capped,
        "sampled": sampled,
        # Full deduped list, uncapped. ROSTER_STATS reads THIS: the
        # ROSTER_MAX guard is a COST guard, and the stats pass spends
        # nothing, so truncating it there would throw away free evidence
        # for no reason.
        "candidates": deduped,
    }


# Institutional-employer detector. STATED AS A PROXY: it stands in for "this
# organisation is a US public K-12 district or regional service agency", i.e.
# an F1 20/14 entity. It knowingly misses agencies whose NAME carries no type
# token -- "Oakland Schools" is a Michigan ISD and does not match -- which is
# the same gap docs/lane_b_resa_isd_plan_2026-08-10.md records at 6c for the
# rubric's own token list and at 13b for a hand-written version of this very
# regex. So every count it produces is a FLOOR, never a total, and the report
# says so. It is a sizing instrument for one decision; it must never tier a row.
_INSTITUTIONAL = re.compile(
    r"(\bISD\b|\bRESA\b|\bESD\b|\bBOCES\b|\bESC\b|\bIU\s*\d+\b|\bUSD\b|\bCSD\b"
    r"|intermediate unit|intermediate school district|school district"
    r"|public schools|county office of education|educational service"
    r"|education service|area education agency|\bESU\b)",
    re.I,
)


def employer_stats_report(plan: dict) -> str:
    """FREE. Sizes the population a concurrent-employer rule would touch.
    Scores nothing and calls no model."""
    rows = plan.get("candidates") or plan["sampled"]
    multi = [r for r in rows
             if "more than one current position" in (r.get("AUTHOR_DATA_GAPS") or "")]
    outranked = [r for r in multi
                 if (r.get("AUTHOR_CONCURRENT_COMPANIES") or "")
                 and _INSTITUTIONAL.search(r.get("AUTHOR_CONCURRENT_COMPANIES") or "")
                 and not _INSTITUTIONAL.search(r.get("AUTHOR_CURRENT_COMPANY") or "")]
    n = len(rows)
    lines = [
        "# Concurrent-employer population sizing",
        "",
        "FREE — no post was scored and no model was called. `ROSTER_STATS=yes` "
        "returns before the spend gate.",
        "",
        f"- rows examined: **{n}**",
        f"- rows whose author lists MORE THAN ONE current position: "
        f"**{len(multi)}** ({100*len(multi)/n:.1f}%)" if n else "- no rows",
        f"- of those, rows where a CONCURRENT employer looks institutional and "
        f"the PRIMARY does not: **{len(outranked)}** "
        f"({100*len(outranked)/n:.1f}% of all rows)" if n else "",
        "",
        "**Read the second number as a FLOOR.** The detector is a name-token "
        "proxy and misses agencies whose name carries no token (\"Oakland "
        "Schools\" is a Michigan ISD and does not match). The true rate is "
        "higher by an unmeasured amount.",
        "",
        "## The outranked rows",
        "",
        "| Author | Primary (scored today) | Concurrent (institutional) |",
        "|---|---|---|",
    ]
    for r in outranked:
        lines.append(f"| {r.get('AUTHOR_NAME','')} | {r.get('AUTHOR_CURRENT_COMPANY','')} "
                     f"| {r.get('AUTHOR_CONCURRENT_COMPANIES','')} |")
    return "\n".join(lines)


def dry_run_report(plan: dict) -> str:
    lines: list[str] = []
    lines.append("DRY RUN. Nothing billed, nothing scored -- this script never writes to "
                 "any sheet in ANY mode.")
    lines.append("")
    lines.append("## Sample plan")
    lines.append("")
    for dataset_id, count in plan["per_dataset_counts"].items():
        lines.append(f"- dataset `{dataset_id}`: {count} items")
    lines.append(f"- total raw items: {plan['raw_item_count']}")
    lines.append(f"- mapped: {plan['mapped_count']}")
    lines.append(f"- dropped for null POST_TEXT_SCORING: {plan['null_content_dropped']}")
    lines.append(f"- dropped as duplicates (normalized POST_URL): {plan['dedup_dropped']}")
    lines.append(f"- candidates after filtering: {plan['candidate_count']}")
    lines.append(f"- ROSTER_MAX: {ROSTER_MAX}"
                 + (f" (candidates exceed this; sampling the first {ROSTER_MAX} "
                    f"in stable order)" if plan["capped"] else " (all candidates fit under the cap)"))
    lines.append(f"- sample size to be scored if confirmed: {len(plan['sampled'])}")
    lines.append("")

    system_prompt = build_system_prompt()
    sample = plan["sampled"][:1]
    sample_user_len = len(str(sample[0])) if sample else 400
    cost = estimate_cost(len(plan["sampled"]), system_prompt, sample_user_len)
    lines.append("estimated cost (HEURISTIC, char-count based -- see estimate_cost()'s "
                 "docstring; ZERO Anthropic calls made to produce this number):")
    lines.append(f"  batches: {cost['n_batches']} (batch size {BATCH_SIZE})")
    lines.append(f"  cache write: ${cost['cache_write_usd']:.4f}   "
                 f"cache read: ${cost['cache_read_usd']:.4f}")
    lines.append(f"  uncached input: ${cost['uncached_input_usd']:.4f}   "
                 f"output: ${cost['output_usd']:.4f}")
    lines.append(f"  TOTAL ESTIMATE: ${cost['total_usd']:.4f}")
    lines.append("")
    lines.append("Set ROSTER_CONFIRM=yes to actually spend and score this sample.")
    return "\n".join(lines)


def run_confirmed(plan: dict) -> str:
    scrape_time = datetime.now(timezone.utc)
    print(f"Scrape time for Post_Age_Hours/Engage_Before: {scrape_time.isoformat()} "
          f"(wall-clock UTC -- no dataset-metadata lookup, roster data isn't being "
          f"diffed against a dated baseline)")

    system_prompt = build_system_prompt()
    sampled = plan["sampled"]
    print(f"Scoring {len(sampled)} posts in batches of {BATCH_SIZE} "
          f"({-(-len(sampled) // BATCH_SIZE)} batches)...")

    results: list[dict | None] = [None] * len(sampled)
    batch_failures: list[str] = []
    for start in range(0, len(sampled), BATCH_SIZE):
        batch = sampled[start:start + BATCH_SIZE]
        try:
            batch_results = score_batch(batch, scrape_time, system_prompt)
        except Exception as exc:  # noqa: BLE001 -- one bad batch must not lose the others
            msg = (f"batch {start // BATCH_SIZE + 1} "
                  f"(posts {start + 1}-{start + len(batch)}): "
                  f"{type(exc).__name__}: {exc}")
            print(f"  BATCH FAILED: {msg}")
            batch_failures.append(msg)
            continue
        for i, res in enumerate(batch_results):
            results[start + i] = res
        print(f"  batch {start // BATCH_SIZE + 1}: {len(batch_results)} scored")

    # Persist the RAW scores BEFORE building the report. Everything above
    # this line has already been paid for; build_full_report() is unbilled
    # formatting that can still raise. Without this dump a formatting bug
    # would destroy billed data.
    raw_path = Path(ROSTER_REPORT_PATH).with_suffix(".raw.json")
    try:
        raw_path.write_text(json.dumps({
            "datasets": ROSTER_DATASETS,
            "scrape_time": scrape_time.isoformat(),
            "batch_failures": batch_failures,
            "rows": [
                {"post_url": rec.get("POST_URL"),
                 "author": rec.get("AUTHOR_NAME"),
                 "company": rec.get("AUTHOR_CURRENT_COMPANY"),
                 "record": rec,
                 "score": res}
                for rec, res in zip(sampled, results)
            ],
        }, indent=2, default=str), encoding="utf-8")
        print(f"Raw scores written to {raw_path}")
    except Exception as exc:  # noqa: BLE001 -- never let the dump itself lose the run
        print(f"  WARNING: could not write raw dump ({type(exc).__name__}: {exc}); "
              f"the report below is the only copy.")

    return build_full_report(plan, results, batch_failures)


def build_full_report(plan: dict, results: list[dict | None], batch_failures: list[str]) -> str:
    sampled = plan["sampled"]
    lines: list[str] = []
    lines.append("# Roster sample report")
    lines.append("")
    lines.append(f"datasets: {', '.join(f'`{d}`' for d in ROSTER_DATASETS)}  "
                 f"n_sampled={len(sampled)}  ROSTER_MAX={ROSTER_MAX}")
    lines.append("")
    lines.append(f"- raw items: {plan['raw_item_count']}  mapped: {plan['mapped_count']}  "
                 f"dropped (null POST_TEXT_SCORING): {plan['null_content_dropped']}  "
                 f"dropped (duplicate normalized POST_URL): {plan['dedup_dropped']}  "
                 f"candidates: {plan['candidate_count']}"
                 + ("  (CAPPED at ROSTER_MAX, first-N-in-stable-order)" if plan["capped"] else ""))
    lines.append("")

    if batch_failures:
        lines.append("## Batch failures")
        lines.append("")
        for msg in batch_failures:
            lines.append(f"- {msg}")
        lines.append("")

    lines.append("## Per-row results")
    lines.append("")
    lines.append("| Author | Headline | Employer | F1 | F2 | F3 | F4 | F5 | Total | ACTION | ICP_Unverified |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")

    action_counts: Counter = Counter()
    f1_counts: Counter = Counter()
    f1_by_employer: dict[str, set] = defaultdict(set)
    eligible_n = 0
    scored_n = 0
    reason_blocks: list[str] = []

    for rec, res in zip(sampled, results):
        author = rec.get("AUTHOR_NAME", "")
        headline = _short(rec.get("AUTHOR_HEADLINE", ""), 40)
        employer = rec.get("AUTHOR_CURRENT_COMPANY", "")

        if res is None:
            lines.append(f"| {author} | {headline} | {employer} | - | - | - | - | - | - | FAILED | - |")
            continue

        scored_n += 1
        f1 = _parse_int(res.get("F1_Score"))
        f2 = _parse_int(res.get("F2_Score"))
        f3 = _parse_int(res.get("F3_Score"))
        f4 = _parse_int(res.get("F4_Score"))
        f5 = _parse_int(res.get("F5_Score"))
        total = _parse_int(res.get("Total_Score"))
        action = res.get("ACTION", "")
        icp = res.get("ICP_Unverified", "")

        lines.append(f"| {author} | {headline} | {employer} | {f1} | {f2} | {f3} | {f4} | {f5} "
                     f"| {total} | {action} | {icp} |")

        action_counts[action] += 1
        if f1 is not None:
            f1_counts[f1] += 1
            f1_by_employer[employer or "(blank)"].add(f1)
        if total is not None and total >= ELIGIBILITY_FLOOR:
            eligible_n += 1

        f1_reason = res.get("F1_Reason", "")
        f2_reason = res.get("F2_Reason", "")
        reason_blocks.append(
            f"- **{author}** ({employer}) -- F1={f1}, F2={f2}, Total={total}, ACTION={action}\n"
            f"    - F1_Reason: {f1_reason!r}\n"
            f"    - F2_Reason: {f2_reason!r}"
        )

    lines.append("")
    lines.append("## F1_Reason / F2_Reason, quoted verbatim per scored row")
    lines.append("")
    lines.extend(reason_blocks)
    lines.append("")

    lines.append("## Summary")
    lines.append("")
    lines.append(f"(n_sampled={len(sampled)}, n_scored={scored_n}, "
                 f"{len(batch_failures)} batch(es) failed)")
    lines.append("")

    lines.append("### ACTION distribution")
    lines.append("")
    for action, count in sorted(action_counts.items(), key=lambda kv: -kv[1]):
        lines.append(f"- {action}: {count}")
    lines.append("")

    lines.append("### Eligibility floor (Total_Score >= 45)")
    lines.append("")
    if scored_n:
        pct = 100.0 * eligible_n / scored_n
        lines.append(f"- {eligible_n} of {scored_n} scored rows clear the floor ({pct:.1f}%)")
    else:
        lines.append("- no rows scored successfully")
    lines.append("")

    lines.append("### F1 value distribution (Q1's raw material)")
    lines.append("")
    for f1_val, count in sorted(f1_counts.items(), key=lambda kv: -kv[0] if kv[0] is not None else 0):
        lines.append(f"- F1={f1_val}: {count}")
    lines.append("")

    lines.append("### F1 by employer (does a no-token agency name like \"Oakland Schools\" get "
                 "the same F1 as a token-carrying name like \"Region 4 ESC\"?)")
    lines.append("")
    for employer, f1_vals in sorted(f1_by_employer.items()):
        lines.append(f"- {employer}: F1 = {sorted(f1_vals)}")
    lines.append("")

    lines.append("## Caveats")
    lines.append("")
    lines.append("**This sample is NOT random and is NOT a population estimate.** It is drawn "
                 "from two small, hand-picked Apify datasets (~34 items before dedup/filtering) "
                 "chosen specifically to surface regional education service agency employees -- "
                 "not a representative slice of production's incoming post stream. Do not treat "
                 "the ACTION distribution, the eligibility-floor percentage, or the F1 "
                 "distribution above as generalizing to any wider population; they describe only "
                 "the rows actually scored in this run. The per-employer F1 breakdown and the "
                 "quoted F1_Reason/F2_Reason text are the evidence that answers Q1/Q2 -- this "
                 "script measures, it does not decide whether a rubric patch is warranted.")
    return "\n".join(lines)


def main() -> int:
    if ROSTER_MAX > MAX_ROSTER_MAX:
        print(f"ROSTER_MAX={ROSTER_MAX} exceeds the cost guard of {MAX_ROSTER_MAX}. "
              f"Raise MAX_ROSTER_MAX deliberately if you really mean to score this many.")
        return 1

    print("SCORE ROSTER SAMPLE -- score a hand-picked sample of regional education "
          "service agency posts to measure the F1 no-token-employer question and the "
          "F2/F4 literacy cliff.")
    print(f"  datasets={ROSTER_DATASETS}  ROSTER_MAX={ROSTER_MAX}  confirm={ROSTER_CONFIRM!r}")
    print(f"  report -> {ROSTER_REPORT_PATH}")
    print()

    plan = build_plan()
    if plan is None:
        return 2

    if ROSTER_STATS.strip() == "yes":
        report = employer_stats_report(plan)
    elif ROSTER_CONFIRM.strip() != "yes":
        report = dry_run_report(plan)
    else:
        report = run_confirmed(plan)

    print()
    print(report)
    Path(ROSTER_REPORT_PATH).write_text(report, encoding="utf-8")
    print(f"\nReport written to {ROSTER_REPORT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
