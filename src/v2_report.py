"""V2 arm yield-funnel rollup (#310). PURE -- no I/O, no sheet, no network.

Scored Posts is the spine; the queue is joined back onto it by normalized
Post_URL (the queue carries no Query column, so per-query attribution only
exists on the Scored side). See ticket #310 for the full rationale.

Rendering for the two report surfaces (#311) lives at the bottom of this file;
it is pure too -- census_v2.py does all the I/O.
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


def _lane_order() -> dict[str, int]:
    """lane name -> its index in the taxonomy. The taxonomy is ordered P1s, then
    P2s, then P3s, then Inactive, so a LOWER index is a HIGHER priority. Used
    both to pick a multi-source row's primary lane (highest priority wins) and to
    order the rendered report -- the same order Derek ratified the lanes in."""
    return {name: i for i, (name, _p, _t) in enumerate(apify_client.V2_CONVERSATION_LANES)}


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

    term_to_lane = _query_to_lane()
    lane_order = _lane_order()

    by_lane: dict = {}
    by_query: dict = {}
    unmapped: dict = {}

    for row in scored_rows:
        if row.get("Scoring_Rubric_Version") != core.SCORING_RUBRIC_VERSION_V2:
            continue

        day = row.get("Scrape_Date", "")
        queries = _split_queries(row.get("Query", ""))
        multi = len(queries) > 1

        # Primary lane for a multi-source row (its terms map to DIFFERENT lanes):
        # the HIGHEST-PRIORITY matched lane -- P1 before P2 before P3 -- NOT the
        # first query in cell order. The Query cell is stored ALPHABETICALLY
        # sorted (core.py), so a cell-order pick would attribute by alphabet, and
        # could credit a P2 confound lane (depressed-by-overlap) over a P1 lane
        # by accident. Priority-first is Brent's call (#311 review). Ties are
        # impossible -- every lane has a unique taxonomy index. For a sole-source
        # row this reduces to that one query's lane, unchanged.
        matched = [lane for q in queries
                   if (lane := term_to_lane.get(q)) is not None]
        primary_lane = min(matched, key=lane_order.__getitem__) if matched else None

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
                sole_lane = term_to_lane.get(sole_query)
                if sole_lane is not None:
                    _bump(by_query, (day, sole_lane, sole_query), eligible=eligible,
                          queued=queued, posted=posted, multi=False)

    return V2Rollup(
        by_lane=_freeze(by_lane),
        by_query=_freeze(by_query),
        unmapped=_freeze(unmapped),
        confound_lanes=CONFOUND_LANES,
    )


# --- Rendering (#311) --------------------------------------------------------
# The rollup above is the pure funnel; the two functions below render it for the
# two report surfaces #311 lands it on: a Derek-facing rollup tab (to_sheet_rows)
# and the Actions log (to_text). Both are PURE -- census_v2.py does the I/O.
#
# The day dimension is deliberately named "Scrape_Day", not "ET-day". It is the
# Scrape_Date cell, which is date-only and NOT verified to be an ET calendar day
# (the #310 review flagged this): every row of one cohort shares a single date
# anchor, so there is no ET/UTC mixing to reconcile, but calling it an ET day
# would overclaim. See CLAUDE.md's ET/UTC-boundary warning.

SHEET_COLUMNS = [
    "Scrape_Day", "Level", "Lane", "Lane_Priority", "Query",
    "Confounded", "Scored", "Eligible", "Queued", "Posted", "Multi_Source",
]

_DISCLAIMER = (
    "OBSERVATION-ONLY: this report attributes V2-arm yield to conversation-lanes "
    "and queries. It does not cut, drop, reweight, or steer query selection."
)
_CONFOUND_NOTE = (
    "Confounded lanes are flagged depressed-by-overlap: they read low because the "
    "live V1 literacy lane wins shared code-67 URLs through the one-way dedup "
    "valve. This is a measurement artifact, not zero yield -- surfaced, not "
    "corrected (correcting would be steering)."
)


def _lane_priority() -> dict[str, str]:
    return {name: p for name, p, _t in apify_client.V2_CONVERSATION_LANES}


def _funnel_cells(f: Funnel) -> list:
    return [f.scored, f.eligible, f.queued, f.posted, f.multi_source]


def _pad(cells: list) -> list:
    """Pad/verify a row to exactly SHEET_COLUMNS width -- append-by-position
    safety, the same discipline sheets.append_rows enforces."""
    if len(cells) > len(SHEET_COLUMNS):
        raise ValueError(f"row wider than SHEET_COLUMNS: {cells}")
    return cells + [""] * (len(SHEET_COLUMNS) - len(cells))


def to_sheet_rows(rollup: V2Rollup, generated_at: str) -> list[list]:
    """Flat, filterable table for the Derek-facing rollup tab -- DATA rows only,
    header excluded (census_v2.py owns the header via sheets.ensure_tab). Each
    row is exactly len(SHEET_COLUMNS) wide. Newest scrape-day first; within a day
    lanes render in taxonomy order and each lane row precedes its own sole-source
    query rows; the unmapped bucket sorts last. Count cells are ints so they sum
    in the sheet."""
    order = _lane_order()
    priority = _lane_priority()
    unmapped_idx = len(order) + 1  # sorts after every real lane
    confound = rollup.confound_lanes

    staged = []  # (day, lane_idx, level_rank, -scored, query, cells)

    for (day, lane), f in rollup.by_lane.items():
        flag = "TRUE" if lane in confound else ""
        cells = [day, "lane", lane, priority.get(lane, ""), "", flag] + _funnel_cells(f)
        staged.append((day, order.get(lane, unmapped_idx), 0, -(f.scored), "", _pad(cells)))

    for (day, lane, query), f in rollup.by_query.items():
        flag = "TRUE" if lane in confound else ""
        cells = [day, "query", lane, priority.get(lane, ""), query, flag] + _funnel_cells(f)
        staged.append((day, order.get(lane, unmapped_idx), 1, -(f.scored), query, _pad(cells)))

    for day, f in rollup.unmapped.items():
        cells = [day, "unmapped", "(unmapped)", "", "", ""] + _funnel_cells(f)
        staged.append((day, unmapped_idx, 2, -(f.scored), "", _pad(cells)))

    # Stable two-key sort: within-day ordering first, then day DESC (newest top).
    staged.sort(key=lambda t: (t[1], t[2], t[3], t[4]))
    staged.sort(key=lambda t: t[0], reverse=True)

    rows = [t[5] for t in staged]

    # Footer band: a blank separator, then the disclaimer, the confound note and
    # the generated-at stamp. Emitted even for an empty rollup, so a Derek who
    # opens the tab on a quiet day sees "observation-only", not a blank sheet he
    # might read as a broken report.
    rows.append(_pad([]))
    rows.append(_pad([_DISCLAIMER]))
    rows.append(_pad([_CONFOUND_NOTE]))
    rows.append(_pad([f"Generated at: {generated_at}"]))
    return rows


def to_text(rollup: V2Rollup, generated_at: str) -> str:
    """The same rollup as a plain-text report for the Actions log. Mirrors the
    banner-and-sections shape of census_discrepancies.py."""
    order = _lane_order()
    priority = _lane_priority()
    lines = []
    bar = "=" * 78
    lines.append(bar)
    lines.append("V2 OBSERVATION CENSUS -- yield funnel per scrape-day / lane / query")
    lines.append(f"Generated at: {generated_at}")
    lines.append(_DISCLAIMER)
    lines.append(bar)
    lines.append("Day dimension is Scrape_Day (the Scrape_Date cell), a scrape-day; "
                 "it is not a verified calendar ET day.")
    lines.append(_CONFOUND_NOTE)

    def _row(day, level, lane, query, f):
        flag = " [depressed-by-overlap]" if lane in rollup.confound_lanes else ""
        who = lane if level != "query" else f"    {query}"
        return (f"  {day}  {priority.get(lane, ''):<9} {who}{flag}\n"
                f"      scored={f.scored} eligible={f.eligible} "
                f"queued={f.queued} posted={f.posted} "
                f"multi_source={f.multi_source}")

    lines.append(f"\n{'-' * 78}\nPER LANE\n{'-' * 78}")
    lane_keys = sorted(rollup.by_lane, key=lambda k: (k[0], order.get(k[1], 1 << 30)))
    lane_keys.sort(key=lambda k: k[0], reverse=True)
    if not lane_keys:
        lines.append("  (no V2-armed rows)")
    for (day, lane) in lane_keys:
        lines.append(_row(day, "lane", lane, "", rollup.by_lane[(day, lane)]))

    lines.append(f"\n{'-' * 78}\nPER SOLE-SOURCE QUERY\n{'-' * 78}")
    q_keys = sorted(rollup.by_query, key=lambda k: (k[0], order.get(k[1], 1 << 30), k[2]))
    q_keys.sort(key=lambda k: k[0], reverse=True)
    if not q_keys:
        lines.append("  (no sole-source query rows)")
    for (day, lane, query) in q_keys:
        lines.append(_row(day, "query", lane, query, rollup.by_query[(day, lane, query)]))

    if rollup.unmapped:
        lines.append(f"\n{'-' * 78}\nUNMAPPED (query maps to no active lane)\n{'-' * 78}")
        for day in sorted(rollup.unmapped, reverse=True):
            lines.append(_row(day, "unmapped", "(unmapped)", "", rollup.unmapped[day]))

    return "\n".join(lines)
