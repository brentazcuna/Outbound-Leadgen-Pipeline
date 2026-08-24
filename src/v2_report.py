"""V2 arm yield-funnel rollup (#310). PURE -- no I/O, no sheet, no network.

Scored Posts is the spine; the queue is joined back onto it by normalized
Post_URL (the queue carries no Query column, so per-query attribution only
exists on the Scored side). See src/v2_report.py's design in ticket #310 for
the full rationale.
"""

from dataclasses import dataclass

from src import apify_client, core, action_tier, ledger


# Static a-priori confound flag (R1/#302): these shared-topic P2 lanes read
# artificially low because the live V1 literacy lane wins shared code-67 URLs
# via the one-way dedup valve. Surface, do not correct. Names are verbatim from
# apify_client.V2_CONVERSATION_LANES.
CONFOUND_LANES = frozenset({
    "Literacy / Science of Reading",
    "School Improvement / Change",
    "Curriculum / Initiative Implementation",
})


@dataclass(frozen=True)
class Funnel:
    scored: int = 0
    eligible: int = 0
    queued: int = 0
    posted: int = 0
    multi_source: int = 0   # rows in this bucket whose Query cell was multi-source


@dataclass(frozen=True)
class V2Rollup:
    by_lane: dict            # {(scrape_day, lane): Funnel}
    by_query: dict           # {(scrape_day, lane, query): Funnel}  -- SOLE-SOURCE rows only
    unmapped: dict           # {scrape_day: Funnel} -- rows whose primary query maps to no active lane
    confound_lanes: frozenset  # == CONFOUND_LANES


_QUERY_TO_LANE_CACHE: dict[str, str] | None = None


def _query_to_lane() -> dict[str, str]:
    """term -> lane name, first ACTIVE lane containing the term wins (matches
    the query-pool dedup order in apify_client._v2_query_pool). Cached."""
    global _QUERY_TO_LANE_CACHE
    if _QUERY_TO_LANE_CACHE is None:
        mapping: dict[str, str] = {}
        for name, priority, terms in apify_client.V2_CONVERSATION_LANES:
            if priority == apify_client.LANE_PRIORITY_INACTIVE:
                continue
            for term in terms:
                mapping.setdefault(term, name)
        _QUERY_TO_LANE_CACHE = mapping
    return _QUERY_TO_LANE_CACHE


def _split_queries(cell: str) -> list[str]:
    """Semicolon-joined Query cell -> list of non-blank, stripped parts."""
    return [p.strip() for p in (cell or "").split(";") if p.strip()]


def _blank_counts() -> dict:
    return {"scored": 0, "eligible": 0, "queued": 0, "posted": 0, "multi_source": 0}


def _bump(acc: dict, key, *, eligible: bool, queued: bool, posted: bool, multi: bool) -> None:
    bucket = acc.setdefault(key, _blank_counts())
    bucket["scored"] += 1
    if eligible:
        bucket["eligible"] += 1
    if queued:
        bucket["queued"] += 1
    if posted:
        bucket["posted"] += 1
    if multi:
        bucket["multi_source"] += 1


def _freeze(acc: dict) -> dict:
    return {k: Funnel(**v) for k, v in acc.items()}


def v2_rollup(scored_rows, queue_rows) -> V2Rollup:
    queue_by_url: dict[str, list[dict]] = {}
    for q in queue_rows:
        url = core.normalize_url(q.get("Post_URL", ""))
        if not url:
            continue
        queue_by_url.setdefault(url, []).append(q)

    lane_to_terms = _query_to_lane()

    by_lane: dict = {}
    by_query: dict = {}
    unmapped: dict = {}

    for row in scored_rows:
        if row.get("Scoring_Rubric_Version") != core.SCORING_RUBRIC_VERSION_V2:
            continue

        day = row.get("Scrape_Date", "")
        queries = _split_queries(row.get("Query", ""))
        multi = len(queries) > 1

        primary_lane = None
        for q in queries:
            lane = lane_to_terms.get(q)
            if lane is not None:
                primary_lane = lane
                break

        eligible = action_tier.is_eligible(row.get("ACTION", ""))
        url = core.normalize_url(row.get("Post_URL", ""))
        qrows = queue_by_url.get(url, [])
        queued = bool(qrows)
        posted = any(ledger.counts_as_posted(q) for q in qrows)

        if primary_lane is None:
            _bump(unmapped, day, eligible=eligible, queued=queued, posted=posted, multi=multi)
        else:
            _bump(by_lane, (day, primary_lane), eligible=eligible, queued=queued,
                  posted=posted, multi=multi)
            if not multi:
                sole_query = queries[0]
                sole_lane = lane_to_terms.get(sole_query)
                if sole_lane is not None:
                    _bump(by_query, (day, sole_lane, sole_query), eligible=eligible,
                          queued=queued, posted=posted, multi=False)

    return V2Rollup(
        by_lane=_freeze(by_lane),
        by_query=_freeze(by_query),
        unmapped=_freeze(unmapped),
        confound_lanes=CONFOUND_LANES,
    )
