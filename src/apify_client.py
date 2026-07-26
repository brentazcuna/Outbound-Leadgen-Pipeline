"""Apify REST client for harvestapi/linkedin-post-search.

DESIGN NOTE, TOON: the chat-era pipeline received "toon" formatted output
because it read datasets through the Apify MCP tool. This orchestrator calls
Apify's REST API directly, which returns JSON (`?format=json&clean=true`),
so no TOON tokenizer exists here. This claim is part of the item-4
parallel-run diff: if a diff ever shows the REST path missing data the MCP
path had, revisit this module first.

Load-bearing quirks kept from the live pipeline:
- Never trust reported item counts. Fetch offset batches until a short page,
  and count what actually arrived.
- `content` can be null (image-only, some reposts, link-only shares).
  Null content is an auto-skip downstream, never the string "null".
- author.experience.companyName (AUTHOR_CURRENT_COMPANY) is structurally
  absent. Treat missing as blank, apply ICP_Unverified fallback downstream.
- SCRAPE_TIME = the run's finishedAt, never wall clock.
"""
from __future__ import annotations

import os
import time

import requests

APIFY_BASE = "https://api.apify.com/v2"
ACTOR_ID = "harvestapi~linkedin-post-search"
FETCH_PAGE_SIZE = 50

# Retry policy, split by failure class (same contract as sheets.py):
# - fetch GETs are idempotent -> bounded exponential backoff.
# - the actor-start POST is NOT idempotent -> retried only on 429/5xx/
#   connection-class failures, fewer attempts. Accepted risk, deliberate:
#   an ambiguous failure (request landed, response lost) can orphan a
#   duplicate actor run. That costs cents and nothing else -- we only ever
#   read the dataset of the run whose id WE hold, so a stray run can never
#   inject data into the cycle.
# - the status poll gets NO per-call backoff: its 20s cadence IS the
#   backoff. It tolerates POLL_FAULT_TOLERANCE consecutive failed ticks
#   (~100s of continuous API unavailability) instead; one success resets
#   the counter. Before this, ONE transient blip among the ~90 polls of a
#   long run crashed the whole cycle while the actor itself was fine.
MAX_RETRIES = 4            # idempotent GETs: ~1+2+4+8 = 15s worst case
START_RETRIES = 2          # non-idempotent actor start
BASE_DELAY_S = 1.0
MAX_DELAY_S = 8.0
POLL_FAULT_TOLERANCE = 5
_RETRYABLE_STATUS = (429, 500, 502, 503, 504)
_TRANSPORT_ERRORS = (requests.ConnectionError, requests.Timeout)

# Same lifecycle as sheets._retry_stats: module-level, reset by main.py at
# cycle start, surfaced in Run_Log notes as "apify retries: N".
_retry_stats = {"retries": 0, "backoff_s": 0.0, "by_status": {}}


def reset_retry_stats() -> None:
    _retry_stats.update(retries=0, backoff_s=0.0, by_status={})


def snapshot_retry_stats() -> dict:
    return dict(_retry_stats, by_status=dict(_retry_stats["by_status"]))


def _count_retry(key: str, wait: float) -> None:
    _retry_stats["retries"] += 1
    _retry_stats["backoff_s"] += wait
    _retry_stats["by_status"][key] = _retry_stats["by_status"].get(key, 0) + 1


def _classify(resp_or_exc) -> str:
    return (str(resp_or_exc.status_code) if hasattr(resp_or_exc, "status_code")
            else type(resp_or_exc).__name__)


def _request_with_retry(method: str, url: str, *, max_retries: int, **kw):
    """Bounded-backoff HTTP for the non-poll calls. Retries transport errors
    and _RETRYABLE_STATUS; a non-retryable status raises immediately via
    raise_for_status. Returns the successful Response."""
    for attempt in range(max_retries + 1):
        try:
            resp = requests.request(method, url, **kw)
        except _TRANSPORT_ERRORS as exc:
            if attempt == max_retries:
                raise
            wait = min(BASE_DELAY_S * 2 ** attempt, MAX_DELAY_S)
            _count_retry(_classify(exc), wait)
            print(f"Apify {type(exc).__name__} on {method} "
                  f"(attempt {attempt + 1}/{max_retries}); backing off {wait:.1f}s.")
            time.sleep(wait)
            continue
        if resp.status_code in _RETRYABLE_STATUS and attempt < max_retries:
            wait = min(BASE_DELAY_S * 2 ** attempt, MAX_DELAY_S)
            _count_retry(_classify(resp), wait)
            print(f"Apify API {resp.status_code} on {method} "
                  f"(attempt {attempt + 1}/{max_retries}); backing off {wait:.1f}s.")
            time.sleep(wait)
            continue
        resp.raise_for_status()
        return resp
    raise RuntimeError("unreachable")  # loop always returns or raises

TIER1_QUERIES = [
    "#scienceofreading", "MTSS literacy", "literacy implementation",
    "literacy coaching", "phonics instruction", "#structuredliteracy",
]
TIER2_QUERIES = [
    "classroom phonics instruction", "district literacy team",
    "elementary reading teacher", "Title I reading intervention",
    "literacy coach interventionist",
]

BASE_INPUT = {
    "authorsIndustryId": ["69"],
    # Set 2026-07-19 per Derek: 3-week universal window for scraping and
    # response eligibility, may tighten to 2 weeks later as this becomes a
    # recurring automation. The actor's postedLimit only accepts fixed
    # buckets (any/1h/24h/week/month/3months/6months/year) — no 21-day
    # option exists. "month" intentionally overshoots the 21-day target;
    # safer to overshoot scrape volume than undershoot and miss eligible
    # posts.
    "postedLimit": "month",
    "sortBy": "date",
    "maxPosts": 20,
    "profileScraperMode": "main",
    "scrapeComments": False,
    # NEVER add authorKeywords (0 results with these filters, tested 2026-06).
    # authorsCompanyPublicIdentifiers does not exist on this actor.
}


def _token() -> str:
    return os.environ["APIFY_TOKEN"]


_TERMINAL = ("SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT")


def run_scrape(queries: list[str], timeout_s: int = 1800,
               overrides: dict | None = None) -> dict:
    """Start an actor run and poll to completion. Returns the run object
    (contains defaultDatasetId and finishedAt). Retry policy per the module
    header: bounded retry on start, fault-tolerant ticks on the poll.

    overrides is for measurement harnesses only (scrape_probe.py) and MUST
    stay None on every production path -- main.py passes queries and nothing
    else, so production behaviour is unchanged by construction. A key mapped
    to None is DELETED from the payload rather than sent as null, which is how
    the probe drops authorsIndustryId to see the unfiltered author population.

    BASE_INPUT is module-level and shared. dict() copies it shallowly, and the
    loop below only ever rebinds keys -- it never mutates a nested value in
    place -- so an override cannot leak into the next call. tests_logic.py
    asserts this; a regression here would silently change live scraping."""
    payload = dict(BASE_INPUT)
    payload["searchQueries"] = queries
    for key, value in (overrides or {}).items():
        if value is None:
            payload.pop(key, None)
        else:
            payload[key] = value
    resp = _request_with_retry(
        "POST", f"{APIFY_BASE}/acts/{ACTOR_ID}/runs",
        max_retries=START_RETRIES,
        params={"token": _token()},
        json=payload,
        timeout=60,
    )
    run = resp.json()["data"]
    run_id = run["id"]

    deadline = time.time() + timeout_s
    consecutive_failures = 0
    while time.time() < deadline:
        try:
            r = requests.get(
                f"{APIFY_BASE}/actor-runs/{run_id}", params={"token": _token()}, timeout=60
            )
            if r.status_code in _RETRYABLE_STATUS:
                raise requests.HTTPError(f"{r.status_code} on poll", response=r)
            r.raise_for_status()
        except (_TRANSPORT_ERRORS + (requests.HTTPError,)) as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if isinstance(exc, requests.HTTPError) and status not in _RETRYABLE_STATUS:
                raise  # a real 4xx (bad token, deleted run) will not heal
            consecutive_failures += 1
            _count_retry(_classify(getattr(exc, "response", None) or exc), 0.0)
            if consecutive_failures > POLL_FAULT_TOLERANCE:
                raise RuntimeError(
                    f"Apify poll for run {run_id}: {consecutive_failures} consecutive "
                    f"failures (last: {exc}); giving up."
                ) from exc
            print(f"Apify poll blip {consecutive_failures}/{POLL_FAULT_TOLERANCE} "
                  f"({exc}); next tick retries.")
            time.sleep(20)
            continue
        consecutive_failures = 0
        run = r.json()["data"]
        if run["status"] in _TERMINAL:
            break
        time.sleep(20)
    if run["status"] not in _TERMINAL:
        # Deadline hit while the actor is still running: without an abort the
        # orphan keeps burning Apify credit invisibly. Best-effort only -- the
        # abort failing must not mask the timeout error itself.
        try:
            requests.post(f"{APIFY_BASE}/actor-runs/{run_id}/abort",
                          params={"token": _token()}, timeout=30)
        except requests.RequestException:
            pass
        raise RuntimeError(
            f"Apify run {run_id} still {run['status']} after {timeout_s}s; abort requested"
        )
    if run["status"] != "SUCCEEDED":
        raise RuntimeError(f"Apify run {run_id} ended {run['status']}")
    return run


def fetch_items(dataset_id: str) -> list[dict]:
    """Offset-paginated fetch. Stops on a short page; sums actual items."""
    items: list[dict] = []
    offset = 0
    while True:
        r = _request_with_retry(
            "GET", f"{APIFY_BASE}/datasets/{dataset_id}/items",
            max_retries=MAX_RETRIES,
            params={
                "token": _token(),
                "format": "json",
                "clean": "true",
                "offset": offset,
                "limit": FETCH_PAGE_SIZE,
            },
            timeout=120,
        )
        page = r.json()
        items.extend(page)
        if len(page) < FETCH_PAGE_SIZE:
            return items
        offset += FETCH_PAGE_SIZE


def _dig(d: dict, *path, default=None):
    cur = d
    for key in path:
        if not isinstance(cur, dict) or key not in cur or cur[key] is None:
            return default
        cur = cur[key]
    return cur


def map_record(item: dict, query_fallback: str = "") -> dict:
    """Apify record -> rubric fields per field_map.md. POST_TEXT_FULL and
    POST_TEXT_SCORING are created here as two distinct values and must never
    be collapsed (the gist-in-sheet bug this pipeline already paid for once)."""
    content = item.get("content")  # may be None: null-content guard downstream
    full = content if isinstance(content, str) else None
    scoring = None
    if full is not None:
        scoring = full if len(full) <= 400 else full[:400] + "[...]"
    return {
        "AUTHOR_NAME": _dig(item, "author", "name", default=""),
        "AUTHOR_HEADLINE": _dig(item, "author", "headline", default=""),
        "AUTHOR_FOLLOWERS": _dig(item, "author", "followerCount"),
        "AUTHOR_LINKEDIN_URL": _dig(item, "author", "linkedinUrl", default=""),
        "ORG_ACCOUNT": str(_dig(item, "author", "type", default="")).lower() == "company",
        "AUTHOR_LOCATION": _dig(item, "author", "location", "parsed", "countryCode", default=""),
        "AUTHOR_CURRENT_COMPANY": _dig(item, "author", "experience", "companyName", default="") or "",
        "POST_TEXT_FULL": full,          # raw content -> the sheet (5000 cap at write)
        "POST_TEXT_SCORING": scoring,    # 400-char cut -> scoring ONLY, never the sheet
        "POST_DATE": _dig(item, "postedAt", "date", default=""),
        "POST_LIKES_COUNT": _dig(item, "engagement", "likes"),
        "POST_COMMENTS_COUNT": _dig(item, "engagement", "comments"),
        "POST_URL": item.get("linkedinUrl", ""),
        "QUERY": _dig(item, "query", "search", default=query_fallback),
        "TYPE": item.get("type", ""),
    }
