"""Per-keyword yield: which of the 22 scrape queries are earning their place?

WHAT THIS ANSWERS. Production folds all 22 keywords (TIER1_QUERIES (6) +
TIER2_QUERIES (5) + MANDATE_QUERIES (11), src/apify_client.py) into ONE Apify
actor run per cycle at a global maxPosts of 20, so a returned post's
attribution to a specific keyword depends on the actor's own `query.search`
field, which nothing here has ever confirmed is populated (map_record reads
it via `_dig(item, "query", "search", ...)`, src/apify_client.py:411). This
script scrapes each keyword SEPARATELY -- one Apify run per keyword -- so
attribution is by construction, not by trusting that field. It then joins
each keyword's returned posts to already-scored outcomes in the Scored Posts
tab to report, per keyword: how much supply exists, how much of it the live
20-post cap discards, how many of the returned posts are unique to that
keyword (sole_source) versus already surfaced by another keyword, what
fraction of the posts that made it into the sheet turned out eligible, and a
proxy prediction for the posts that never reached the sheet.

COST -- THIS SCRIPT MAKES BILLED APIFY CALLS.
Pass 1 alone: len(ALL_QUERIES) * KEYWORD_YIELD_MAX_POSTS * $0.004/post, e.g.
22 * 50 * 0.004 = $4.40 at the defaults. Pass 2 (deep re-scrape of saturating
keywords only) adds len(saturating) * KEYWORD_YIELD_DEEP_MAX_POSTS * $0.004
on top, gated SEPARATELY -- see KEYWORD_YIELD_DEEP below. The free pre-check
(step 1) costs nothing beyond a GET against an already-billed dataset.

WRITES NOTHING. This script writes to NO sheet tab -- it only ever calls
sheets.get_values() to read Scored Posts for the join. See the HARD
CONSTRAINT at the bottom of this docstring.

HOW TO RUN. Dispatch the `keyword-yield.yml` workflow (workflow_dispatch
only). Its inputs map to these env vars:

  KEYWORD_YIELD_CONFIRM        "yes" to actually spend on pass 1. Anything
                                else prints the cost estimate and stops
                                (after the free pre-check still runs).
  KEYWORD_YIELD_DEEP            "yes" to run pass 2 against saturating
                                keywords. Anything else prints the saturating
                                keyword list and the pass-2 cost, then stops
                                -- but pass 1's full report still prints.
  KEYWORD_YIELD_MAX_POSTS       Pass-1 per-keyword maxPosts. Default 50.
  KEYWORD_YIELD_DEEP_MAX_POSTS  Pass-2 per-keyword maxPosts. Default 250.
  KEYWORD_YIELD_POSTED_LIMIT    Apify postedLimit for both passes. Default
                                "week" -- the actor's documented values are
                                any/1h/24h/week/month/3months/6months/year
                                (src/apify_client.py:163-165).
  KEYWORD_YIELD_QUERIES         The keyword list to sweep. Unset (default) =
                                the LIVE production list, i.e. this script's
                                original behaviour. Set = an arbitrary list,
                                newline- OR comma-separated, which is how
                                CANDIDATE keywords get tested at all -- a
                                string that is not yet in src/apify_client.py
                                cannot otherwise be measured. See
                                resolve_queries() for the separator rule and
                                why the list is deduped.

                                READ THIS BEFORE BELIEVING THE OUTPUT of a
                                custom sweep: qualified_rate is a JOIN against
                                already-scored rows, so a never-shipped keyword
                                scores "n/a (n=0)" by construction. A custom
                                sweep measures VOLUME, SOLE_SOURCE and author
                                mix. It does not measure eligibility, and no
                                amount of running it will start to.

HARD CONSTRAINT: this file never imports or calls any sheets-tab-mutating
function -- not even as an unused import. Only sheets.get_values is used.
This file must be provably read-only against the sheet.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, ".")
from src import action_tier, apify_client, sheets, spend_gate
from src.core import SCORED, extract_activity_id, normalize_url, rows_to_dicts
from scrape_probe import COST_PER_POST_USD, RATES, tier_of

# Already-paid-for production dataset, same id rescore_sample.py defaults to
# (RESCORE_DATASET_ID). Reading it costs nothing beyond a dataset GET -- it
# was billed when the run that produced it happened, not by this script.
FREE_PRECHECK_DATASET_ID = "ZCnLAn19TGz0qr1Gc"

# COST_PER_POST_USD MOVED to scrape_probe.py [P89] and is imported above, not
# redeclared here. It was defined at this line and scrape_probe -- which now
# also needs it, for its own spend gate -- could not import it, because the
# dependency already runs the other way (this module imports scrape_probe).
# The constant belongs in the lower module. measure_keyword_candidates reads it
# as `ky.COST_PER_POST_USD` and keeps working unchanged, because importing a
# name re-exports it. One home, three readers.

# The actor's documented postedLimit values mapped to the number of DAYS each
# spans. missed_qualified_per_day divides by this, NOT by a hardcoded 7 -- the
# window is a configurable env var, so a hardcoded divisor silently understates
# by 7x the moment someone runs this at postedLimit="24h" to mirror production.
# "any" has no defined span, so per-day normalization is refused rather than
# guessed: None propagates to an explicit "n/a" in the report.
POSTED_LIMIT_DAYS: dict[str, float | None] = {
    "any": None,
    "1h": 1 / 24,
    "24h": 1.0,
    "week": 7.0,
    "month": 30.0,
    "3months": 90.0,
    "6months": 180.0,
    "year": 365.0,
}
VALID_POSTED_LIMITS = frozenset(POSTED_LIMIT_DAYS)


def _env_positive_int(name: str, default: str) -> int | None:
    """Returns the parsed int, or None if invalid (caller prints and exits)."""
    raw = os.environ.get(name, default)
    try:
        val = int(raw)
    except ValueError:
        print(f"{name}={raw!r} is not an integer.")
        return None
    if val <= 0:
        print(f"{name}={raw!r} must be a positive integer.")
        return None
    return val


def resolve_queries() -> tuple[list[str], str] | tuple[None, str]:
    """The keyword list to sweep, plus a label naming where it came from.

    Defaults to the LIVE production list so an unset env var reproduces this
    script's original behaviour exactly. KEYWORD_YIELD_QUERIES overrides it with
    an arbitrary list, which is what lets this harness test CANDIDATE keywords --
    strings that are not in src/apify_client.py and, by definition, never have
    been. Without the override the script can only ever re-measure what is
    already shipped, which is the one question it does not need to ask.

    NEWLINE-PRIMARY, COMMA-FALLBACK, and the order matters. Splitting on commas
    unconditionally would silently cut any query containing one; splitting on
    newlines only would break the single-line form that is natural to type into
    a workflow_dispatch input box. So: if the value contains a newline it is
    treated as newline-separated and commas are left alone as literal
    characters, otherwise it is treated as comma-separated. A caller with a
    comma inside a query therefore has an escape hatch -- use the multi-line
    form -- rather than a silent corruption with none.

    DEDUPED, and not merely for tidiness. A repeated keyword is billed twice,
    and worse, it corrupts sole_source: the second copy re-finds every post the
    first copy found, so no post of that keyword can ever be counted unique and
    the keyword scores 0 sole_source no matter how distinctive it really is.
    That reads as "pure redundancy, cut it" -- the exact verdict the 08-09 study
    passed on `classroom phonics instruction` -- from a typo. Order is preserved
    so the report's row order matches what the caller typed.
    """
    raw = os.environ.get("KEYWORD_YIELD_QUERIES", "").strip()
    if not raw:
        return (
            apify_client.TIER1_QUERIES
            + apify_client.TIER2_QUERIES
            + apify_client.MANDATE_QUERIES,
            "LIVE production list (src/apify_client.py)",
        )

    parts = raw.split("\n") if "\n" in raw else raw.split(",")
    seen: set[str] = set()
    queries: list[str] = []
    for part in parts:
        kw = part.strip()
        if kw and kw not in seen:
            seen.add(kw)
            queries.append(kw)

    if not queries:
        print("KEYWORD_YIELD_QUERIES was set but parsed to zero usable queries.")
        return None, ""

    dropped = len(
        [p for p in parts if p.strip()]
    ) - len(queries)
    label = f"CUSTOM list from KEYWORD_YIELD_QUERIES ({len(queries)} queries"
    label += f", {dropped} duplicate(s) dropped)" if dropped else ")"
    return queries, label


def free_precheck() -> None:
    """Step 1 -- ALWAYS runs, before any spend check or spend. $0: a GET
    against a dataset already billed when it was scraped. Settles whether
    map_record's QUERY mapping (`_dig(item, "query", "search", ...)`,
    src/apify_client.py:411) is real or silently blank in production.
    Wrapped so a failure here can never kill the rest of the script."""
    print("=" * 78)
    print("STEP 1 -- FREE PRE-CHECK: is item['query']['search'] populated in "
          "production data?")
    print(f"  Reading already-paid-for dataset {FREE_PRECHECK_DATASET_ID} "
          f"(no spend, dataset GET only)")
    print("=" * 78)
    try:
        items = apify_client.fetch_items(FREE_PRECHECK_DATASET_ID)
    except Exception as exc:  # noqa: BLE001 -- must never kill the rest of the run
        print(f"  PRE-CHECK FAILED ({type(exc).__name__}: {exc}) -- continuing "
              f"without it")
        return

    populated, blank_or_missing = 0, 0
    for item in items:
        q = item.get("query")
        if isinstance(q, dict) and q.get("search"):
            populated += 1
        else:
            blank_or_missing += 1
    total = len(items)
    print("\n" + "=" * 78)
    print(f"=== PRE-CHECK RESULT: item['query']['search'] populated on "
          f"{populated}/{total} rows, BLANK/MISSING on {blank_or_missing}/{total} ===")
    print("=" * 78)
    if total and blank_or_missing / total > 0.5:
        print("  MAJORITY BLANK -- map_record's QUERY field cannot be trusted for "
              "attribution in production data. This is exactly why pass 1 below "
              "scrapes each keyword in its own run instead of relying on this field.")
    elif total:
        print("  Populated on most rows, but this script still attributes by "
              "construction (one query per run) rather than trusting this field.")
    print()


def _returned_join_key(post_url: str) -> str | None:
    return extract_activity_id(post_url) or normalize_url(post_url)


def run_pass(keyword: str, max_posts: int, posted_limit: str,
             auth: "spend_gate.SpendAuthorization",
             raw: bool = False) -> tuple[list[dict], Exception | None,
                                         apify_client.ScrapeResult | None]:
    """One keyword, one apify_client.scrape_lane() call. Returns (mapped
    records, error-or-None, ScrapeResult-or-None).

    `auth` IS THE GATE, AND IT IS A PARAMETER ON PURPOSE. This body is shared
    with measure_keyword_candidates, which spends from a different
    confirmation; the rule that keeps them apart is "gates at the call site,
    never in the shared body", and before this it was enforced by scanning
    this function's own source for four literal tokens. That check is still
    there and still right, but it is a property of TEXT: it tells you
    afterwards that nobody wrote an environment read here -- and it caught
    this very docstring naming one of its own tokens, which is a fair
    demonstration that it works. Requiring an authorization
    object makes the billed call unreachable without one a caller had to
    obtain by name, which is the same invariant enforced at the call instead
    of after it. spend_gate.check() below raises on None, on a hand-built
    authorization, and on one minted for a different gate.

    THE SHARED BODY. This is now the ONE run_pass, used by both
    keyword_yield.py and measure_keyword_candidates.py. The two used to be
    separate, near-identical functions -- measure_keyword_candidates'
    docstring said it "mirrors keyword_yield.run_pass exactly ... with one
    addition", and that addition was its own run-metadata dict. ScrapeResult
    now carries that metadata (usage, dataset/run ids, retry counts) for
    free, so the two functions were not merely similar, they were identical
    modulo a field this dataclass already reports. Collapsing them removes a
    place the two could quietly drift apart.

    GOES THROUGH scrape_lane, NOT THE RAW ACTOR CALL, AND THAT IS A BEHAVIOUR
    CHANGE FOR BOTH HARNESSES. Before this refactor both scripts called the
    un-retried path directly (what is now apify_client._run_scrape), so a
    pass here used to mean exactly one actor call per keyword with no
    recovery from the actor's intermittent per-query zero-row bug (see
    scrape_lane's docstring). scrape_lane retries a zero-row query once by
    default, so passes made by THIS function are now RETRIED. Concretely:
    every previously-recorded per-keyword zero these two scripts ever
    produced was taken on the un-retried path, and none of those numbers are
    comparable to what this function returns now -- including
    docs/step1_serial_baseline_2026-08-12.md's 30.0% zero rate, which is a
    raw-path figure and stays one.

    raw=True asks the OTHER question -- "how unreliable is the actor" --
    by skipping the retry (see scrape_lane's `raw` argument). It is the
    wrong default for "is this keyword alive": the trigger case is
    "elementary reading teacher", which read zero in two separate paid raw
    studies and then scored 71 (Engage) in production hours later. Default
    False so a caller has to opt into the reading that produced that miss.

    Batching (SCRAPE_BATCH_SIZE, apify_client.py) is a no-op here -- this
    always passes scrape_lane a list of exactly one query, so there is only
    ever one first-pass batch.

    Never raises -- a failed keyword must not cost the others. Reads NO
    environment: every spend-relevant input (max_posts, posted_limit) arrives
    as a parameter, and neither the confirm nor the deep-pass gate name may
    ever appear in this function's source -- see tests_logic.py's
    "SPEND GATES ARE PER-SCRIPT" block. A gate read inside this now-shared
    body would let one script's confirmation authorise the other script's
    spend, silently -- nothing would fail, the wrong script would simply
    run."""
    # BEFORE the try, and before anything billable. A refusal here is a
    # programming error -- somebody reached shared billed code without a
    # gate -- so it must NOT be swallowed by the except below, which exists
    # to isolate one keyword's actor failure from the other twenty.
    spend_gate.check(auth)
    try:
        result = apify_client.scrape_lane(
            [keyword], overrides={"maxPosts": max_posts, "postedLimit": posted_limit},
            raw=raw,
        )
    except Exception as exc:  # noqa: BLE001 -- isolate one keyword's failure
        return [], exc, None
    records = [apify_client.map_record(item, query_fallback=keyword)
               for item in result.items]
    return records, None, result


def build_lookup() -> dict[str, dict]:
    """Read Scored Posts (read-only) and key it exactly as production dedups:
    extract_activity_id(url) or normalize_url(url)."""
    values = sheets.get_values(SCORED.all())
    rows = rows_to_dicts(values, list(SCORED.columns))
    lookup: dict[str, dict] = {}
    for row in rows:
        url = row.get("Post_URL", "")
        key = _returned_join_key(url)
        if not key:
            continue
        lookup[key] = {
            "ACTION": row.get("ACTION", ""),
            "Total_Score": row.get("Total_Score", ""),
            "Auto_Skip_Reason": row.get("Auto_Skip_Reason", ""),
        }
    return lookup


def fmt_rate(eligible: int, in_sheet: int) -> tuple[float | None, str]:
    """qualified_rate as (numeric-or-None, display string). ALWAYS printed as
    'rate (n=N)' so a thin sample is never hidden -- applies everywhere this
    is shown, including inside missed_qualified_per_day's derivation."""
    if in_sheet <= 0:
        return None, f"n/a (n=0)"
    rate = eligible / in_sheet
    return rate, f"{rate:.2f} (n={in_sheet})"


def predict_eligible(records: list[dict]) -> float:
    """Proxy prediction for records NOT in the sheet, using scrape_probe's
    OWN tier_of/RATES (imported, not copied). Labelled a PROXY -- not a
    measurement -- everywhere it is printed."""
    total = 0.0
    for r in records:
        us_rate, non_us_rate = RATES.get(
            tier_of(r.get("AUTHOR_HEADLINE", "")), RATES["unmatched"]
        )
        is_us = (r.get("AUTHOR_LOCATION") or "").strip().upper() == "US"
        total += us_rate if is_us else non_us_rate
    return total


def compute_keyword_metrics(
    keyword: str,
    records: list[dict],
    saturated_pass1: bool,
    pass2_ran: bool,
    pass2_records: list[dict] | None,
    max_posts: int,
    deep_max_posts: int,
    live_cap: int,
    lookup: dict[str, dict],
    all_returned_keys: dict[str, set],
    window_days: float | None,
) -> dict:
    """One keyword's full metrics row. `records` is pass-1's returned set
    unless pass 2 ran for this keyword, in which case the caller passes
    pass-2's records as `records` too (pass 2's data supersedes pass 1's for
    a saturating keyword; non-saturating keywords never reach this branch)."""
    active_records = pass2_records if (pass2_ran and pass2_records is not None) else records
    returned_n = len(active_records)

    # available: true 7-day-window supply, with lower-bound labeling per spec.
    if not saturated_pass1:
        available_numeric = returned_n
        available_label = str(returned_n)
    elif pass2_ran:
        p2n = len(pass2_records or [])
        if p2n >= deep_max_posts:
            available_numeric = p2n
            available_label = f">={deep_max_posts}"
        else:
            available_numeric = p2n
            available_label = str(p2n)
    else:
        available_numeric = returned_n  # best known number; a lower bound (documented)
        available_label = f">={max_posts}"

    seen_live = min(available_numeric, live_cap)
    neglected = max(0, available_numeric - live_cap)

    own_keys = all_returned_keys[keyword]
    sole_source = sum(
        1 for k in own_keys
        if sum(1 for other, keys in all_returned_keys.items() if k in keys) == 1
    )

    in_sheet_records = []
    not_in_sheet_records = []
    for r in active_records:
        key = _returned_join_key(r.get("POST_URL", ""))
        hit = lookup.get(key) if key else None
        if hit is not None:
            in_sheet_records.append((r, hit))
        else:
            not_in_sheet_records.append(r)

    in_sheet = len(in_sheet_records)
    eligible = sum(1 for _, hit in in_sheet_records if action_tier.is_eligible(hit["ACTION"]))
    rate_numeric, rate_display = fmt_rate(eligible, in_sheet)

    # Normalized off the ACTUAL probe window so the figure is comparable to the
    # live 24h production window. window_days comes from POSTED_LIMIT_DAYS, not
    # a literal -- see the note there. None ("any") means no defined span, so
    # the per-day figure is not computable and is reported as such rather than
    # silently divided by something invented.
    if rate_numeric is None or window_days is None:
        missed_qualified_per_day = None
    else:
        missed_qualified_per_day = neglected * rate_numeric / window_days

    skip_reasons: dict[str, int] = {}
    for _, hit in in_sheet_records:
        reason = (hit.get("Auto_Skip_Reason") or "").strip()
        if reason:
            skip_reasons[reason] = skip_reasons.get(reason, 0) + 1
    top_skip_reason = max(skip_reasons, key=skip_reasons.get) if skip_reasons else "(none)"

    pred_eligible = predict_eligible(not_in_sheet_records)

    return {
        "keyword": keyword,
        "available_label": available_label,
        "available_numeric": available_numeric,
        "returned_n": returned_n,
        "seen_live": seen_live,
        "neglected": neglected,
        "sole_source": sole_source,
        "in_sheet": in_sheet,
        "eligible": eligible,
        "qualified_rate_numeric": rate_numeric,
        "qualified_rate_display": rate_display,
        "missed_qualified_per_day": missed_qualified_per_day,
        "top_skip_reason": top_skip_reason,
        "pred_eligible": pred_eligible,
        "pred_eligible_n": len(not_in_sheet_records),
    }


def print_pass1_report(metrics: list[dict], all_returned_keys: dict[str, set],
                       posted_limit: str, deep_ran_for: set) -> None:
    print("\n" + "=" * 100)
    print("RANKING 1 -- by qualified_rate (in_sheet eligible / in_sheet), descending")
    print("=" * 100)
    print(f"{'keyword':44} {'qualified_rate':>18} {'available':>10} {'neglected':>10} "
          f"{'sole_source':>12} {'top_skip_reason':>28}")
    ranked = sorted(
        metrics, key=lambda m: (m["qualified_rate_numeric"] is not None, m["qualified_rate_numeric"] or -1),
        reverse=True,
    )
    for m in ranked:
        print(f"{m['keyword'][:44]:44} {m['qualified_rate_display']:>18} "
              f"{m['available_label']:>10} {m['neglected']:>10} {m['sole_source']:>12} "
              f"{m['top_skip_reason'][:28]:>28}")

    print("\n" + "=" * 100)
    print("RANKING 2 -- by missed_qualified_per_day, descending")
    print("=" * 100)
    print(f"{'keyword':44} {'missed_qualified/day':>22} {'neglected':>10} "
          f"{'qualified_rate':>18} {'pred_eligible':>16}")
    # None sorts last and prints as n/a -- it means the rate or the window was
    # not computable, which is not the same as "zero missed posts" and must not
    # be rendered as 0.00 at the bottom of the ranking.
    ranked2 = sorted(
        metrics,
        key=lambda m: (m["missed_qualified_per_day"] is not None,
                       m["missed_qualified_per_day"] or -1.0),
        reverse=True,
    )
    for m in ranked2:
        pred_str = f"{m['pred_eligible']:.1f} (n={m['pred_eligible_n']})"
        mq = m["missed_qualified_per_day"]
        mq_str = "n/a" if mq is None else f"{mq:.2f}"
        print(f"{m['keyword'][:44]:44} {mq_str:>22} "
              f"{m['neglected']:>10} {m['qualified_rate_display']:>18} {pred_str:>16}")

    all_keys = set()
    sum_returned = 0
    for kw, keys in all_returned_keys.items():
        sum_returned += len(keys)
        all_keys |= keys
    print("\n" + "=" * 100)
    print("CROSS-KEYWORD OVERLAP SUMMARY")
    print("=" * 100)
    print(f"  sum of per-keyword returned/distinct counts : {sum_returned}")
    print(f"  distinct posts across all keywords (union)  : {len(all_keys)}")
    if sum_returned:
        print(f"  overlap fraction (1 - distinct/sum)          : "
              f"{(1 - len(all_keys) / sum_returned):.1%}")

    print("\n" + "-" * 100)
    print("CAVEATS -- read before quoting a number:")
    print("-" * 100)
    print(
        "  1. qualified_rate is measured ONLY on the in_sheet subset, which is biased "
        "toward posts the live pipeline already chose to surface (the top-20 recency "
        "slice). For a saturating keyword, the neglected tail beyond what was fetched "
        "is unobserved, so extrapolating this rate to that tail is an assumption -- "
        "where in_sheet is thin (see the printed n), pred_eligible is the cross-check, "
        "and it is a PROXY, not a measurement."
    )
    print(
        "  2. The cross-keyword overlap above matters for interpreting 'neglected': "
        "total distinct posts across all 22 keywords vs. the sum of per-keyword "
        "returns -- neglected posts that ANOTHER keyword already surfaces are not "
        "really lost supply. sole_source (printed per keyword above) is what "
        "separates 'safe to cut' from 'not' -- a keyword with high neglected but low "
        "sole_source is redundant with other keywords, not a unique source."
    )
    window_days = POSTED_LIMIT_DAYS[posted_limit]
    print(
        f"  3. missed_qualified/day is normalized off the ACTUAL probe window "
        f"(postedLimit={posted_limit!r} = "
        + ("no defined span, so the per-day column reads n/a"
           if window_days is None else f"{window_days:g} days")
        + "). It is NOT a live production number: production runs a 24h window, so "
        "these figures describe relative headroom between keywords, not absolute "
        "posts/day the pipeline would gain."
    )
    if deep_ran_for:
        print(
            "  4. ASYMMETRIC SAMPLING -- sole_source is biased by pass 2. Deep-scraped "
            f"keywords ({len(deep_ran_for)} of them) had their long tail observed while "
            "every other keyword was still capped at the pass-1 depth, so a post in a "
            "deep keyword's tail is counted sole_source purely because no shallow "
            "keyword was allowed to reach far enough to also return it. Deep keywords' "
            "sole_source is therefore an OVER-estimate relative to shallow ones. Compare "
            "sole_source only within the same depth."
        )


def main() -> int:
    max_posts = _env_positive_int("KEYWORD_YIELD_MAX_POSTS", "50")
    if max_posts is None:
        return 2
    deep_max_posts = _env_positive_int("KEYWORD_YIELD_DEEP_MAX_POSTS", "250")
    if deep_max_posts is None:
        return 2
    posted_limit = os.environ.get("KEYWORD_YIELD_POSTED_LIMIT", "week").strip()
    if posted_limit not in VALID_POSTED_LIMITS:
        print(f"KEYWORD_YIELD_POSTED_LIMIT={posted_limit!r} is not valid. "
              f"Valid: {sorted(VALID_POSTED_LIMITS)}")
        return 2
    # Both gates read through the registry (src/spend_gate.py), at the CALL
    # SITE, exactly where they were read before. What changed is that a
    # confirmed pass now yields an AUTHORIZATION that run_pass demands as a
    # parameter -- run_pass is shared with measure_keyword_candidates as of
    # P90, and without a token in the signature the two scripts' budgets are
    # separated only by the fact that nobody has yet written os.environ into
    # the shared body. `require` returns None when unset; the refusal text
    # and exit code below are unchanged, because the seven harnesses disagree
    # about what an unconfirmed run should do and this is not the change that
    # settles that.
    pass1_auth = spend_gate.require("KEYWORD_YIELD_CONFIRM")
    deep_auth = spend_gate.require("KEYWORD_YIELD_DEEP")

    # Step 1: free pre-check, always, before any spend check or spend.
    free_precheck()

    all_queries, queries_label = resolve_queries()
    if all_queries is None:
        return 2
    custom_queries = queries_label.startswith("CUSTOM")
    est_pass1_cost = len(all_queries) * max_posts * COST_PER_POST_USD

    # Step 2: spend gate. The query SOURCE is printed on both the gate and the
    # pass-1 header, not just once: a custom sweep and a live sweep otherwise
    # produce byte-identical-looking output, and the whole failure mode this
    # script exists downstream of is a number being read against the wrong
    # configuration.
    if confirm.strip() != "yes":
        print("\n" + "=" * 78)
        print(f"SPEND GATE -- KEYWORD_YIELD_CONFIRM is not 'yes'.")
        print(f"  Queries: {queries_label}")
        print(f"  Pass 1 would cost: {len(all_queries)} keywords x {max_posts} maxPosts x "
              f"${COST_PER_POST_USD}/post = ${est_pass1_cost:.2f}")
        print("  Set KEYWORD_YIELD_CONFIRM=yes to actually spend and run pass 1.")
        print("=" * 78)
        return 2

    print("\n" + "=" * 78)
    print(f"PASS 1 -- {len(all_queries)} keywords, maxPosts={max_posts}, "
          f"postedLimit={posted_limit!r}. Estimated cost ${est_pass1_cost:.2f}.")
    print(f"  Queries: {queries_label}")
    if custom_queries:
        print("  NOTE: qualified_rate joins returned posts to ALREADY-SCORED rows in")
        print("  Scored Posts. A keyword production has never run has nothing to join")
        print("  to, so expect 'n/a (n=0)' for most rows below. That is the metric")
        print("  correctly refusing to invent a rate, NOT a failure -- read volume,")
        print("  sole_source and the author mix instead. A real eligible rate for an")
        print("  unshipped keyword requires SCORING its posts, which this script does")
        print("  not do.")
    print("=" * 78)

    pass1_records: dict[str, list[dict]] = {}
    errors: dict[str, str] = {}
    for keyword in all_queries:
        print(f"\n--- keyword {keyword!r} ---")
        records, err, _ = run_pass(keyword, max_posts, posted_limit, pass1_auth)
        if err is not None:
            print(f"  FAILED ({type(err).__name__}: {err})")
            errors[keyword] = f"{type(err).__name__}: {err}"
            pass1_records[keyword] = []
            continue
        print(f"  returned {len(records)} records")
        pass1_records[keyword] = records

    if errors:
        print("\n" + "=" * 78)
        print(f"PASS 1 FAILURES ({len(errors)} of {len(all_queries)} keywords):")
        for kw, msg in errors.items():
            print(f"  {kw!r}: {msg}")
        print("=" * 78)

    live_cap = apify_client.BASE_INPUT["maxPosts"]

    saturated = {
        kw: (len(recs) >= max_posts and kw not in errors)
        for kw, recs in pass1_records.items()
    }
    saturating_keywords = [kw for kw, sat in saturated.items() if sat]

    # Step 4: pass 2, gated separately.
    pass2_records: dict[str, list[dict]] = {}
    pass2_ran = deep_auth is not None
    if not pass2_ran:
        est_pass2_cost = len(saturating_keywords) * deep_max_posts * COST_PER_POST_USD
        print("\n" + "=" * 78)
        print("PASS 2 -- NOT RUN (KEYWORD_YIELD_DEEP != 'yes').")
        print(f"  {len(saturating_keywords)} keyword(s) saturated pass 1 "
              f"(returned >= {max_posts}): {saturating_keywords}")
        print(f"  Pass 2 would cost: {len(saturating_keywords)} keywords x {deep_max_posts} "
              f"maxPosts x ${COST_PER_POST_USD}/post = ${est_pass2_cost:.2f}")
        print("  Set KEYWORD_YIELD_DEEP=yes to run it. Stopping here -- the report "
              "below uses pass-1 data only, with 'available' shown as a lower bound "
              "for any saturating keyword.")
        print("=" * 78)
    else:
        print("\n" + "=" * 78)
        print(f"PASS 2 -- re-scraping {len(saturating_keywords)} saturating keyword(s) "
              f"at maxPosts={deep_max_posts}: {saturating_keywords}")
        print("=" * 78)
        for keyword in saturating_keywords:
            print(f"\n--- deep re-scrape {keyword!r} ---")
            records, err, _ = run_pass(keyword, deep_max_posts, posted_limit,
                                       deep_auth)
            if err is not None:
                print(f"  FAILED ({type(err).__name__}: {err}) -- keeping pass-1 data "
                      f"for this keyword, still treated as a lower bound")
                errors[f"{keyword} (pass 2)"] = f"{type(err).__name__}: {err}"
                continue
            print(f"  returned {len(records)} records")
            pass2_records[keyword] = records

    # Step 5: join to outcomes.
    print("\nReading Scored Posts for the join (read-only)...")
    lookup = build_lookup()
    print(f"  {len(lookup)} scored rows keyed for the join")

    all_returned_keys: dict[str, set] = {}
    for kw, recs in pass1_records.items():
        active = pass2_records.get(kw, recs)
        all_returned_keys[kw] = {
            k for r in active if (k := _returned_join_key(r.get("POST_URL", "")))
        }

    metrics = []
    for keyword in all_queries:
        records = pass1_records.get(keyword, [])
        p2_ran_for_kw = keyword in pass2_records
        m = compute_keyword_metrics(
            keyword=keyword,
            records=records,
            saturated_pass1=saturated.get(keyword, False),
            pass2_ran=p2_ran_for_kw,
            pass2_records=pass2_records.get(keyword),
            max_posts=max_posts,
            deep_max_posts=deep_max_posts,
            live_cap=live_cap,
            lookup=lookup,
            all_returned_keys=all_returned_keys,
            window_days=POSTED_LIMIT_DAYS[posted_limit],
        )
        metrics.append(m)

    print_pass1_report(metrics, all_returned_keys, posted_limit,
                       deep_ran_for=set(pass2_records))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
