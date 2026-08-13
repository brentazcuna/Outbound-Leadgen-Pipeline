"""Per-keyword eligibility for 26 CANDIDATE keywords that have never been
scraped in production -- scored with production's REAL scorer, outside
production, so no candidate post can reach the live queue and get commented
on.

WHY THIS EXISTS. keyword_yield.py answers "which of the LIVE 22 keywords earn
their place" by joining returned posts to already-scored rows in Scored
Posts. That join is worthless for a brand-new keyword: nothing has ever
scraped it, so `in_sheet` is ~0 and `qualified_rate` reads `n/a (n=0)`
(keyword_yield.py's own fmt_rate, correctly refusing to invent a rate off no
data). The only way to get a REAL eligible rate for a new keyword is to
actually score its posts. This script does exactly that, and nothing else --
see docs/keyword_effectiveness_2026-08-09.md (the study this extends) and
docs/keyword_candidates_research_2026-08-11.md (where the 26 strings and the
two-arm design come from).

NEVER WRITES TO THE SHEET. Every sheet access in this file is a read
(sheets.get_values only, via keyword_yield.build_lookup() and this file's own
live_set_us_share()) -- there is no update_values, append_rows,
batch_update_values, ensure_tab or ensure_columns call anywhere below, and
tests_logic.py statically scans this file's source to enforce that, the same
discipline it already applies to rescore_sample.py.

TWO INDEPENDENT SPEND GATES, because two vendors get billed:
  KEYWORD_CANDIDATES_CONFIRM_SCRAPE=yes  before any Apify run (one run PER
                                          keyword, so attribution is by
                                          construction -- exactly the 08-09
                                          study's discipline, not the single
                                          multi-query call production makes).
  KEYWORD_CANDIDATES_CONFIRM_SCORE=yes   before any Anthropic call.
Neither gate defaults to spending. Scrape-gate-yes / score-gate-no is a
valid, useful, RECOMMENDED-FIRST mode: it reports volume, US share and
overlap for $0 of Anthropic spend.

SCORING USES PRODUCTION'S SCORER UNMODIFIED: build_system_prompt() then
score_batch() in batches of 12, imported and called exactly as
src/scoring.py defines them, never forked. See rescore_sample.py's module
docstring for the full argument (a fork silently stops tracking production
the day score_batch's internals change; a call cannot).

SCORING NONDETERMINISM IS HANDLED EXPLICITLY, NOT IGNORED. Scoring on this
pipeline is known unstable: 4 of 12 rows flip ACTION on identical input,
because the "Usually Engage" floor of 45 sits exactly where the variance is
(docs/architecture_review_measurements.md). A single pass therefore gives a
noisy per-keyword eligible rate, and a 2-point gap between two keywords is
indistinguishable from noise. --control N (default 12) re-scores a random
sample of N already-scored candidate posts a SECOND time after the main
pass and reports the ACTION flip rate directly above the per-keyword table,
so nobody reads a small gap as signal.

Run (dry run, scrape gate + score gate both off -- prints the arithmetic,
calls nothing billed):
    python measure_keyword_candidates.py
Run (scrape-only, RECOMMENDED FIRST -- $0 of Anthropic spend, real Apify spend):
    KEYWORD_CANDIDATES_CONFIRM_SCRAPE=yes python measure_keyword_candidates.py
Run (full, scores every unique returned post plus a control re-score):
    KEYWORD_CANDIDATES_CONFIRM_SCRAPE=yes KEYWORD_CANDIDATES_CONFIRM_SCORE=yes \\
        python measure_keyword_candidates.py --control 12

ARBITRARY BOOLEAN QUERIES, NOT JUST THE TWO BUILT-IN ARMS.
  KEYWORD_CANDIDATES_QUERIES  Overrides CANDIDATES_ARMS entirely with an
                              arbitrary set of queries -- this is how a
                              Boolean query (e.g. "#scienceofreading AND
                              district", verified live to support AND/OR)
                              gets measured at all, since it is not a member
                              of ARM_S or ARM_P. Unset (default) = the
                              built-in arms, unchanged. Format: one
                              `query|ARM` entry per line (or comma-separated
                              when no newline is present -- same
                              NEWLINE-PRIMARY / COMMA-FALLBACK rule as
                              keyword_yield.resolve_queries(), so a
                              comma-bearing query has the multi-line form as
                              an escape hatch). Only the FIRST '|' splits, so
                              a query containing '|' still parses. The arm
                              tag is REQUIRED per entry -- a missing '|'
                              raises rather than silently defaulting to an
                              arm, because the per-arm aggregate table
                              depends on it. Deduped on the (query, arm)
                              pair, order preserved, same reasoning as
                              keyword_yield's dedupe: a repeated entry is
                              billed twice and corrupts sole_source. Example:

                                  Fundations|B
                                  Fundations AND district|A

                              See _parse_custom_queries() for the full
                              parsing contract.
"""
from __future__ import annotations

import math
import os
import random
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, ".")
from src import action_tier, apify_client, sheets, spend_gate
from src.core import SCORED, rows_to_dicts
from src.scoring import build_system_prompt, score_batch

# Imported, never modified -- reuses its per-keyword loop shape, its
# build_lookup() sheet join, its POSTED_LIMIT_DAYS window normalization, its
# spend-gate print pattern, and its _returned_join_key attribution key.
# keyword_yield.py itself makes no sheet-write call, so importing it adds no
# risk to the guarantee this file is scanned for.
import keyword_yield as ky

# --- the 26 candidates, arm-tagged (docs/keyword_candidates_research_2026-08-11.md) ---
# Arm S -- state mandate / state-agency vocabulary. Structural US-anchoring:
# a non-US author has no reason to type a named US statute.
ARM_S = [
    ("Virginia Literacy Act", "S"),
    ("division literacy plan", "S"),
    ("Wisconsin Act 20", "S"),
    ("Right to Read Act", "S"),
    ("Massachusetts early literacy", "S"),
    ("Ohio science of reading", "S"),
    ("Georgia Early Literacy Act", "S"),
    ("Tennessee Literacy Success Act", "S"),
    ("foundational literacy skills plan", "S"),
    ("Texas Reading Academies", "S"),
    ("IMRA", "S"),
    ("IREAD-3", "S"),
    ("third grade reading retention", "S"),
    ("individual reading plan", "S"),
    ("three-cueing", "S"),
]
# Arm P -- named US curricula, screeners and PD programmes. Structural
# US-anchoring: distribution is by US-district adoption list.
ARM_P = [
    ("LETRS training", "P"),
    ("UFLI Foundations", "P"),
    ("Amplify CKLA", "P"),
    ("Heggerty", "P"),
    ("95 Percent Group", "P"),
    ("Really Great Reading", "P"),
    ("Acadience Reading", "P"),
    ("Fundations", "P"),
    ("universal screener literacy", "P"),
    ("#UFLI", "P"),
    ("#LETRS", "P"),
]
ARMS: dict[str, list[tuple[str, str]]] = {"S": ARM_S, "P": ARM_P}

# The live 15 production keywords (src/apify_client.py), used ONLY to derive
# the comparison-baseline US share below -- never scraped by this script.
LIVE_QUERIES = frozenset(
    apify_client.TIER1_QUERIES + apify_client.TIER2_QUERIES + apify_client.MANDATE_QUERIES
)

# --- config from env ----------------------------------------------------------
MAX_POSTS = int(os.environ.get("KEYWORD_CANDIDATES_MAX_POSTS", "50"))
POSTED_LIMIT = os.environ.get("KEYWORD_CANDIDATES_POSTED_LIMIT", "week").strip()
CONFIRM_SCRAPE = os.environ.get("KEYWORD_CANDIDATES_CONFIRM_SCRAPE", "no")
CONFIRM_SCORE = os.environ.get("KEYWORD_CANDIDATES_CONFIRM_SCORE", "no")

# Patch 18 batch limit -- this IS API scoring, exactly the case the patch was
# written for (see src/scoring.py's own module docstring).
BATCH_SIZE = 12

CONTROL_N_DEFAULT = 12
# Reproducibility: the same set of scored posts always draws the same
# control sample under this seed.
CANDIDATES_SEED = 20260811


def resolve_candidates() -> tuple[list[tuple[str, str]], list[str], str]:
    """Query source, in priority order: KEYWORD_CANDIDATES_QUERIES (arbitrary
    Boolean queries, for testing strings not in either arm) overrides
    CANDIDATES_ARMS (the built-in S/P arm lists). Returns (candidate list,
    resolved arm names for the aggregate table, a label naming the source --
    printed at the gate AND in the report header, same reasoning as
    keyword_yield.resolve_queries(): a custom run and a default run otherwise
    produce identical-looking output, and this project's recurring failure is
    a number read against the wrong configuration).

    Raises ValueError on an unknown arm name or a malformed
    KEYWORD_CANDIDATES_QUERIES entry -- the caller turns that into a clean
    exit rather than a traceback, same posture as keyword_yield.main()'s
    posted_limit validation."""
    custom = os.environ.get("KEYWORD_CANDIDATES_QUERIES", "").strip()
    if custom:
        return _parse_custom_queries(custom)

    raw = os.environ.get("CANDIDATES_ARMS", "S,P")
    wanted = [a.strip().upper() for a in raw.split(",") if a.strip()] or ["S", "P"]
    invalid = [a for a in wanted if a not in ARMS]
    if invalid:
        raise ValueError(f"CANDIDATES_ARMS has unknown arm(s) {invalid}; valid: {sorted(ARMS)}")
    out: list[tuple[str, str]] = []
    for arm in wanted:
        out.extend(ARMS[arm])
    return out, wanted, "LIVE arms (ARM_S / ARM_P, this file)"


def _parse_custom_queries(raw: str) -> tuple[list[tuple[str, str]], list[str], str]:
    """Parses KEYWORD_CANDIDATES_QUERIES into (candidate list, resolved arm
    names, label). Format: one `query|ARM` entry per line (or comma-separated
    when no newline is present, same NEWLINE-PRIMARY / COMMA-FALLBACK rule as
    keyword_yield.resolve_queries() -- a Boolean query commonly contains
    commas would be silently mangled by an unconditional comma split, so
    newlines win whenever present and the multi-line form is the escape
    hatch for a query that itself contains a comma).

    Splits each entry on the FIRST '|' only -- a Boolean query can contain
    '|' inside a quoted phrase or (less commonly) as a literal character, so
    a plain str.split('|') would corrupt it; split('|', 1) never does.
    The arm tag is REQUIRED per entry (no silent default) because the
    per-arm aggregation in aggregate_by_arm() depends on it; an entry with no
    '|' raises ValueError naming the offending entry.

    DEDUPED on the (query, arm) pair, order preserved -- same reasoning as
    keyword_yield.resolve_queries(): a duplicated (query, arm) is billed
    twice AND corrupts sole_source, since the second copy re-finds every post
    the first copy found so nothing can ever be counted unique to it."""
    parts = raw.split("\n") if "\n" in raw else raw.split(",")
    seen: set[tuple[str, str]] = set()
    out: list[tuple[str, str]] = []
    for part in parts:
        entry = part.strip()
        if not entry:
            continue
        if "|" not in entry:
            raise ValueError(
                f"KEYWORD_CANDIDATES_QUERIES entry {entry!r} has no '|ARM' suffix -- "
                "every entry must be 'query|ARM' (e.g. 'Fundations AND district|A'). "
                "Not defaulting to an arm; fix the entry."
            )
        query, arm = entry.split("|", 1)
        query = query.strip()
        arm = arm.strip().upper()
        if not query:
            raise ValueError(f"KEYWORD_CANDIDATES_QUERIES entry {entry!r} has an empty query.")
        if not arm:
            raise ValueError(f"KEYWORD_CANDIDATES_QUERIES entry {entry!r} has an empty arm tag.")
        key = (query, arm)
        if key not in seen:
            seen.add(key)
            out.append(key)

    if not out:
        raise ValueError("KEYWORD_CANDIDATES_QUERIES was set but parsed to zero usable entries.")

    arms_used = sorted({arm for _, arm in out})
    dropped = len([p for p in parts if p.strip()]) - len(out)
    label = f"CUSTOM queries from KEYWORD_CANDIDATES_QUERIES ({len(out)} entries"
    label += f", {dropped} duplicate(s) dropped)" if dropped else ")"
    return out, arms_used, label


def _resolve_control_n() -> int:
    """--control N (CLI) takes priority over KEYWORD_CANDIDATES_CONTROL_N
    (the workflow's plumbing), same precedence rule rescore_sample.py's
    _resolve_stability_k() uses: an explicit CLI flag should never be
    silently overridden by an env var. Local CLI use is mostly moot -- there
    is no APIFY_TOKEN on this machine -- but the flag is real and tested."""
    if "--control" in sys.argv:
        i = sys.argv.index("--control")
        if i + 1 < len(sys.argv):
            try:
                return int(sys.argv[i + 1])
            except ValueError:
                print(f"--control needs an integer, got {sys.argv[i + 1]!r}; using default.")
                return CONTROL_N_DEFAULT
        return CONTROL_N_DEFAULT
    env = os.environ.get("KEYWORD_CANDIDATES_CONTROL_N", "").strip()
    if env:
        try:
            return int(env)
        except ValueError:
            print(f"KEYWORD_CANDIDATES_CONTROL_N={env!r} is not an integer; using default.")
            return CONTROL_N_DEFAULT
    return CONTROL_N_DEFAULT


# run_pass is bound, not copied. The two bodies were near-identical -- this
# module's own docstring used to say it "mirrors keyword_yield.run_pass
# exactly ... with one addition", and that addition (the raw run metadata:
# id, dataset, usageTotalUsd) is now a field on apify_client.ScrapeResult,
# which keyword_yield.run_pass already returns. There is nothing left for a
# second copy to add, so this is deliberately the SAME OBJECT as
# ky.run_pass, not a reimplementation that could drift from it -- see
# ky.run_pass's docstring (keyword_yield.py) for what it does, the
# scrape_lane behaviour change (passes are now retried by default) and why
# it reads no environment. `authorsIndustryId: ["67"]` is still not
# overridden here -- BASE_INPUT already carries it, so the population stays
# identical to production's without restating it in either script.
run_pass = ky.run_pass


def dedup_records(keyword_records: dict[str, list[dict]]) -> tuple[dict[str, dict], dict[str, set[str]]]:
    """All records across every keyword, deduped by join key -- ONE Anthropic
    call per unique post, not one per (keyword, post) pair. Returns
    (join_key -> record for the unique set, {keyword: set(join keys it
    returned}) so overlap/sole-source can still be computed per keyword."""
    unique_by_key: dict[str, dict] = {}
    all_keys: dict[str, set[str]] = {}
    for kw, recs in keyword_records.items():
        keys: set[str] = set()
        for r in recs:
            key = ky._returned_join_key(r.get("POST_URL", ""))
            if not key:
                continue
            keys.add(key)
            unique_by_key.setdefault(key, r)
        all_keys[kw] = keys
    return unique_by_key, all_keys


def sole_source_count(keyword: str, all_keys: dict[str, set[str]]) -> int:
    """How many of `keyword`'s own returned posts NO other candidate keyword
    (in this run) also returned. Same definition keyword_yield.py uses for
    its live-22 sole_source column."""
    own = all_keys[keyword]
    return sum(
        1 for k in own
        if sum(1 for other, keys in all_keys.items() if k in keys) == 1
    )


def live_set_us_share() -> tuple[float | None, int]:
    """Best-effort US share of Scored Posts rows attributable to the LIVE 15
    keywords via the Query column (P80, appended 2026-08-09). Returns
    (share-or-None, n rows the share is over). None means it could not be
    derived -- e.g. every Query cell is blank because the row predates P80,
    or the sheet read failed -- and the caller must print 'unavailable'
    rather than invent a number. A read-only GET against Scored Posts; never
    writes anything."""
    try:
        values = sheets.get_values(SCORED.all())
    except Exception as exc:  # noqa: BLE001 -- a baseline lookup must never crash the run
        print(f"  (could not read live-set baseline: {type(exc).__name__}: {exc})")
        return None, 0
    rows = rows_to_dicts(values, list(SCORED.columns))
    n = 0
    us = 0
    for row in rows:
        query_cell = (row.get("Query") or "").strip()
        if not query_cell:
            continue
        queries = {q.strip() for q in query_cell.split(";") if q.strip()}
        if not queries & LIVE_QUERIES:
            continue
        n += 1
        if (row.get("Author_Location") or "").strip().upper() == "US":
            us += 1
    if n == 0:
        return None, 0
    return us / n, n


def compute_keyword_report(
    keyword: str, arm: str, records: list[dict], all_keys: dict[str, set[str]],
    lookup: dict[str, dict], posted_limit: str, scored: dict[str, dict | None] | None,
) -> dict:
    """One keyword's row. `scored` is None in scrape-only mode; when present
    it is join_key -> score_batch() result-or-None (None = batch failure)."""
    returned_n = len(records)
    us_n = sum(1 for r in records if (r.get("AUTHOR_LOCATION") or "").strip().upper() == "US")
    us_share = us_n / returned_n if returned_n else None
    window_days = ky.POSTED_LIMIT_DAYS.get(posted_limit)
    per_day = (returned_n / window_days) if window_days else None

    novel_n = sum(
        1 for r in records
        if (ky._returned_join_key(r.get("POST_URL", "")) or "") not in lookup
    )

    result = {
        "keyword": keyword,
        "arm": arm,
        "returned_n": returned_n,
        "per_day": per_day,
        "us_n": us_n,
        "us_share": us_share,
        "sole_source": sole_source_count(keyword, all_keys),
        "novel_n": novel_n,
    }

    if scored is not None:
        eligible = 0
        scored_n = 0
        skip_reasons: Counter = Counter()
        for r in records:
            key = ky._returned_join_key(r.get("POST_URL", ""))
            res = scored.get(key) if key else None
            if res is None:
                continue
            scored_n += 1
            if action_tier.is_eligible(res.get("ACTION", "")):
                eligible += 1
            reason = (res.get("Auto_Skip_Reason") or "").strip()
            if reason:
                skip_reasons[reason] += 1
        result["scored_n"] = scored_n
        result["eligible"] = eligible
        result["eligible_rate"] = (eligible / scored_n) if scored_n else None
        result["skip_reasons"] = skip_reasons
    return result


def aggregate_by_arm(rows: list[dict]) -> dict[str, dict]:
    """Arm-level rollup -- THE actual hypothesis under test. Per-string
    numbers are anecdotes; per-arm numbers are what the research doc's
    decision rules act on."""
    out: dict[str, dict] = {}
    for arm in sorted({r["arm"] for r in rows}):
        arm_rows = [r for r in rows if r["arm"] == arm]
        total_returned = sum(r["returned_n"] for r in arm_rows)
        total_us = sum(r["us_n"] for r in arm_rows)
        agg = {
            "arm": arm,
            "n_keywords": len(arm_rows),
            "total_returned": total_returned,
            "us_share": (total_us / total_returned) if total_returned else None,
        }
        if arm_rows and all("eligible" in r for r in arm_rows):
            total_scored = sum(r.get("scored_n", 0) for r in arm_rows)
            total_eligible = sum(r.get("eligible", 0) for r in arm_rows)
            agg["scored_n"] = total_scored
            agg["eligible"] = total_eligible
            agg["eligible_rate"] = (total_eligible / total_scored) if total_scored else None
        out[arm] = agg
    return out


def run_control(
    unique_by_key: dict[str, dict], scores1: dict[str, dict | None], n: int,
    system_prompt: str, scrape_time: datetime,
) -> dict:
    """Re-score a random sample of up to `n` posts that ALREADY got a score
    in the main pass, a second time, and report how many flip ACTION. Same
    house pattern as rescore_sample.py's stability mode, reduced to one
    extra pass instead of a K-run sweep -- this script's job is a per-keyword
    comparison, not sizing the noise distribution itself; K=1 is enough to
    print an honest warning label on the table, not to characterise the
    model."""
    scored_keys = [k for k, v in scores1.items() if v is not None]
    rng = random.Random(CANDIDATES_SEED)
    sample_keys = rng.sample(scored_keys, min(n, len(scored_keys)))
    sample_records = [unique_by_key[k] for k in sample_keys]

    results2: dict[str, dict | None] = {}
    for start in range(0, len(sample_records), BATCH_SIZE):
        batch = sample_records[start:start + BATCH_SIZE]
        batch_keys = sample_keys[start:start + BATCH_SIZE]
        try:
            batch_results = score_batch(batch, scrape_time, system_prompt)
        except Exception as exc:  # noqa: BLE001 -- one bad batch must cost one sample, not the sweep
            print(f"  control batch failed ({type(exc).__name__}: {exc})")
            for k in batch_keys:
                results2[k] = None
            continue
        for k, res in zip(batch_keys, batch_results):
            results2[k] = res

    flips = 0
    scored_n = 0
    flip_rows: list[tuple[str, str, str]] = []
    for k in sample_keys:
        r2 = results2.get(k)
        if r2 is None:
            continue
        scored_n += 1
        a1 = scores1[k].get("ACTION", "")
        a2 = r2.get("ACTION", "")
        if a1 != a2:
            flips += 1
            flip_rows.append((k, a1, a2))

    return {
        "requested": n,
        "sampled": len(sample_keys),
        "scored_n": scored_n,
        "flips": flips,
        "flip_rate": (flips / scored_n) if scored_n else None,
        "flip_rows": flip_rows,
    }


def reconcile_cost(run_results: list[tuple[str, apify_client.ScrapeResult]],
                   gate_estimate: float) -> list[str]:
    """Real Apify spend, read off usage_total_usd on each ACTOR RUN's own
    result object, against the arithmetic printed at the gate -- the 08-09
    study never did this and its '$4.40' figure was never checked against a
    bill. Fix that here.

    UNIT OF MEASUREMENT CHANGED: per-keyword -> per-actor-run. Before the
    scrape_lane collapse, run_pass made exactly one actor call per keyword,
    so a per-keyword dict could only ever record one run's usage. run_pass
    now goes through scrape_lane, which retries a keyword that came back
    empty -- a retried keyword genuinely costs TWO actor runs, and a
    per-keyword count could never represent that; it would either drop the
    retry's spend or overwrite the first call's. Counting every
    apify_client.ScrapeRun across every ScrapeResult is more accurate, not a
    regression: if this reports more runs than there are keywords, that is
    retries being counted correctly, not a bug -- see scrape_lane's
    docstring in src/apify_client.py for why a keyword can cost two runs."""
    lines = ["## Cost reconciliation (Apify)", "",
             f"gate estimate (before any run): ${gate_estimate:.2f}"]
    all_runs: list[tuple[str, apify_client.ScrapeRun]] = [
        (kw, run) for kw, result in run_results for run in result.runs
    ]
    measured = [(kw, run) for kw, run in all_runs if run.usage_total_usd is not None]
    if measured:
        total = sum(run.usage_total_usd for _kw, run in measured)
        lines.append(f"actual total (usage_total_usd, {len(measured)}/{len(all_runs)} "
                     f"runs reported it): ${total:.4f}")
        if len(measured) < len(all_runs):
            missing = [kw for kw, run in all_runs if run.usage_total_usd is None]
            lines.append(f"  usage_total_usd missing on runs for: {missing}")
    else:
        lines.append("actual total: unavailable -- usage_total_usd absent on every run object")
    lines.append("")
    return lines


def _fmt_pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.1%}"


def build_report(
    candidates: list[tuple[str, str]], arms_used: list[str], keyword_reports: list[dict],
    arm_agg: dict[str, dict], live_us_share: float | None, live_us_n: int,
    control: dict | None,
    run_results: list[tuple[str, apify_client.ScrapeResult]], gate_estimate: float,
    scored: bool, posted_limit: str, queries_label: str,
) -> str:
    lines: list[str] = []
    lines.append("# Keyword candidates -- measured")
    lines.append("")
    lines.append(f"source={queries_label}")
    lines.append(f"arms={arms_used}  n_keywords={len(candidates)}  "
                 f"max_posts={MAX_POSTS}  posted_limit={posted_limit!r}  "
                 f"scored={'yes' if scored else 'NO -- scrape-only mode'}")
    lines.append("")

    if control is not None:
        lines.append("## Control: scoring flip rate (READ THIS FIRST)")
        lines.append("")
        if control["scored_n"] == 0:
            lines.append("Control re-score produced 0 usable rows -- cannot bound the noise. "
                         "Treat every eligible-rate number below as unverified.")
        else:
            lines.append(
                f"**{control['flips']} of {control['scored_n']} already-scored posts "
                f"({control['flip_rate']:.1%}) changed ACTION when re-scored a second time "
                f"at identical input** (sample size requested={control['requested']}, "
                f"sampled={control['sampled']})."
            )
            if control["flip_rate"] and control["flip_rate"] >= 0.15:
                lines.append(
                    "**FLIP RATE IS HIGH.** Small differences between keywords below are "
                    "noise, not signal -- do not rank keywords on a few points of eligible "
                    "rate without a much larger sample."
                )
            for k, a1, a2 in control["flip_rows"]:
                lines.append(f"  - flip: {a1} -> {a2}")
        lines.append("")
        lines.append("**Every per-keyword and per-arm eligible-rate number below carries "
                     "this flip rate as its error bar.**")
        lines.append("")
    elif scored:
        lines.append("## Control: NOT RUN")
        lines.append("")
        lines.append("No control re-score was requested or possible. Per-keyword eligible "
                     "rates below have NO measured noise bound -- read them as provisional.")
        lines.append("")

    lines.append("## Arm aggregate (the actual hypothesis under test)")
    lines.append("")
    lines.append(f"Live set US share (baseline, {'unavailable' if live_us_share is None else f'n={live_us_n}'}): "
                 f"{_fmt_pct(live_us_share)}")
    lines.append("")
    header = "| Arm | Keywords | Returned | US share |"
    sep = "|---|---|---|---|"
    if scored:
        header += " Scored | Eligible | Eligible rate |"
        sep += "---|---|---|"
    lines.append(header)
    lines.append(sep)
    for arm in arms_used:
        agg = arm_agg.get(arm, {})
        row = (f"| {arm} | {agg.get('n_keywords', 0)} | {agg.get('total_returned', 0)} | "
              f"{_fmt_pct(agg.get('us_share'))} |")
        if scored:
            row += (f" {agg.get('scored_n', 'n/a')} | {agg.get('eligible', 'n/a')} | "
                   f"{_fmt_pct(agg.get('eligible_rate'))} |")
        lines.append(row)
    lines.append("")

    lines.append("## Per-keyword")
    lines.append("")
    header = "| Keyword | Arm | Returned | /day (window-normalized) | US share | Sole-source | Novel |"
    sep = "|---|---|---|---|---|---|---|"
    if scored:
        header += " Scored | Eligible | Eligible rate | Top skip reason |"
        sep += "---|---|---|---|"
    lines.append(header)
    lines.append(sep)
    for r in keyword_reports:
        per_day = "n/a" if r["per_day"] is None else f"{r['per_day']:.2f}"
        row = (f"| {r['keyword']} | {r['arm']} | {r['returned_n']} | {per_day} | "
              f"{_fmt_pct(r['us_share'])} | {r['sole_source']} | {r['novel_n']} |")
        if scored:
            top_reason = (max(r["skip_reasons"], key=r["skip_reasons"].get)
                         if r.get("skip_reasons") else "(none)")
            row += (f" {r.get('scored_n', 0)} | {r.get('eligible', 0)} | "
                   f"{_fmt_pct(r.get('eligible_rate'))} | {top_reason} |")
        lines.append(row)
    lines.append("")

    lines.extend(reconcile_cost(run_results, gate_estimate))

    lines.append("## Caveats")
    lines.append("")
    lines.append("- `/day` is `returned / POSTED_LIMIT_DAYS[posted_limit]` -- NEVER compare "
                 "the raw weekly `Returned` column against a daily cap without dividing first "
                 "(this project has made that error twice; see the 08-09 study's CORRECTION).")
    lines.append("- `Eligible rate` in scrape-only mode is absent by design -- these posts have "
                 "never been scored, so there is nothing to compute it from.")
    lines.append("- `Novel` counts posts NOT already joinable to a Scored Posts row -- it is "
                 "novelty against the existing corpus, not a quality signal.")
    lines.append("- Live-set US share is derived from the `Query` column (P80, appended "
                 "2026-08-09); rows scored before that column existed are excluded, so its `n` "
                 "can be small relative to the full sheet.")
    if control is not None and control["scored_n"]:
        lines.append(f"- Scoring is known nondeterministic; this run's own control measured a "
                     f"{control['flip_rate']:.1%} ACTION flip rate on {control['scored_n']} rows.")
    return "\n".join(lines)


def main() -> int:
    try:
        candidates, arms_used, queries_label = resolve_candidates()
    except ValueError as exc:
        print(str(exc))
        return 2
    if POSTED_LIMIT not in ky.VALID_POSTED_LIMITS:
        print(f"KEYWORD_CANDIDATES_POSTED_LIMIT={POSTED_LIMIT!r} is not valid. "
              f"Valid: {sorted(ky.VALID_POSTED_LIMITS)}")
        return 2
    if MAX_POSTS <= 0:
        print(f"KEYWORD_CANDIDATES_MAX_POSTS={MAX_POSTS} must be a positive integer.")
        return 2

    print("=" * 78)
    print(f"KEYWORD CANDIDATES -- source: {queries_label}")
    print(f"  arms {arms_used}, {len(candidates)} keywords, "
          f"max_posts={MAX_POSTS}, posted_limit={POSTED_LIMIT!r}")
    print("=" * 78)
    for kw, arm in candidates:
        print(f"  [{arm}] {kw!r}")

    scrape_est = len(candidates) * MAX_POSTS * ky.COST_PER_POST_USD
    print("\n" + "=" * 78)
    print(f"SCRAPE GATE -- source: {queries_label}")
    print(f"  {len(candidates)} keywords x {MAX_POSTS} maxPosts x "
          f"${ky.COST_PER_POST_USD}/post = ${scrape_est:.2f}")
    print("=" * 78)
    # Registry read at the CALL SITE (src/spend_gate.py). The refusal text and
    # exit code are unchanged; what a confirmed run now gets is an
    # AUTHORIZATION to hand to the shared run_pass, which since P90 is
    # literally keyword_yield's function object. Two scripts, two budgets,
    # one body -- the token is what keeps this script's confirmation from
    # authorising keyword_yield's spend and vice versa.
    scrape_auth = spend_gate.require("KEYWORD_CANDIDATES_CONFIRM_SCRAPE")
    if scrape_auth is None:
        print("KEYWORD_CANDIDATES_CONFIRM_SCRAPE is not 'yes'. Nothing scraped, nothing spent.")
        print("Set KEYWORD_CANDIDATES_CONFIRM_SCRAPE=yes to run pass 1 (recommended first run: "
              "leave the score gate off to see volume/US-share/overlap for $0 of Anthropic spend).")
        return 2

    keyword_records: dict[str, list[dict]] = {}
    run_results: list[tuple[str, apify_client.ScrapeResult]] = []
    errors: dict[str, str] = {}
    for kw, arm in candidates:
        print(f"\n--- [{arm}] {kw!r} ---")
        records, err, result = run_pass(kw, MAX_POSTS, POSTED_LIMIT, scrape_auth)
        if err is not None:
            print(f"  FAILED ({type(err).__name__}: {err})")
            errors[kw] = f"{type(err).__name__}: {err}"
            keyword_records[kw] = []
            continue
        # usage_total_usd lives per-ScrapeRun now, not per-keyword -- a
        # retried keyword has two runs, each with its own usage. Sum across
        # every run this keyword's pass made and print only if at least one
        # run reported it, preserving the old "print only if present"
        # behaviour rather than printing a misleading $0.00 when the field
        # is simply absent from every run object.
        usd_values = [run.usage_total_usd for run in result.runs
                      if run.usage_total_usd is not None]
        print(f"  returned {len(records)} records"
              + (f"  usd={sum(usd_values)}" if usd_values else ""))
        keyword_records[kw] = records
        run_results.append((kw, result))
    if errors:
        print(f"\n{len(errors)} of {len(candidates)} keyword(s) failed: {errors}")

    unique_by_key, all_keys = dedup_records(keyword_records)
    print(f"\n{sum(len(v) for v in keyword_records.values())} total returns, "
          f"{len(unique_by_key)} unique posts across {len(candidates)} keywords.")

    print("\nReading Scored Posts for novelty + live-set baseline (read-only)...")
    lookup = ky.build_lookup()
    live_us_share, live_us_n = live_set_us_share()
    print(f"  {len(lookup)} scored rows keyed for the novelty join")
    print(f"  live-set US share: {_fmt_pct(live_us_share)} "
          f"({'n/a' if live_us_share is None else f'n={live_us_n}'})")

    scored_mode = False
    scores1: dict[str, dict | None] = {}
    control_result: dict | None = None
    scrape_time = datetime.now(timezone.utc)

    n_batches_est = math.ceil(len(unique_by_key) / BATCH_SIZE) if unique_by_key else 0
    print("\n" + "=" * 78)
    print(f"SCORE GATE -- {len(unique_by_key)} unique post(s), estimated {n_batches_est} "
          f"batch(es) of {BATCH_SIZE}. The TRUE cost depends on the scoring prompt's size "
          f"and cache hits -- this batch count is not a dollar figure.")
    print("=" * 78)

    if CONFIRM_SCORE.strip() == "yes" and unique_by_key:
        scored_mode = True
        system_prompt = build_system_prompt()
        unique_keys = list(unique_by_key.keys())
        unique_records = [unique_by_key[k] for k in unique_keys]
        print(f"Scoring {len(unique_records)} unique posts in {n_batches_est} batch(es)...")
        for start in range(0, len(unique_records), BATCH_SIZE):
            batch = unique_records[start:start + BATCH_SIZE]
            batch_keys = unique_keys[start:start + BATCH_SIZE]
            try:
                batch_results = score_batch(batch, scrape_time, system_prompt)
            except Exception as exc:  # noqa: BLE001 -- one bad batch must not kill the sweep
                print(f"  BATCH FAILED ({type(exc).__name__}: {exc})")
                for k in batch_keys:
                    scores1[k] = None
                continue
            for k, res in zip(batch_keys, batch_results):
                scores1[k] = res
            print(f"  batch {start // BATCH_SIZE + 1}: {len(batch_results)} scored")

        control_n = _resolve_control_n()
        print(f"\nControl re-score: N={control_n} ...")
        control_result = run_control(unique_by_key, scores1, control_n, system_prompt, scrape_time)
    else:
        print("KEYWORD_CANDIDATES_CONFIRM_SCORE is not 'yes' (or there is nothing to score). "
              "Reporting scrape-only metrics -- no Anthropic spend.")

    keyword_reports = [
        compute_keyword_report(
            kw, arm, keyword_records.get(kw, []), all_keys, lookup, POSTED_LIMIT,
            scores1 if scored_mode else None,
        )
        for kw, arm in candidates
    ]
    arm_agg = aggregate_by_arm(keyword_reports)

    report = build_report(
        candidates, arms_used, keyword_reports, arm_agg, live_us_share, live_us_n,
        control_result, run_results, scrape_est, scored_mode, POSTED_LIMIT, queries_label,
    )
    print()
    print(report)

    out_dir = Path("docs")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"keyword_candidates_measured_{datetime.now(timezone.utc):%Y-%m-%d}.md"
    out_path.write_text(report, encoding="utf-8")
    print(f"\nReport written to {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
