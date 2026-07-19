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


def run_scrape(queries: list[str], timeout_s: int = 1800) -> dict:
    """Start an actor run and poll to completion. Returns the run object
    (contains defaultDatasetId and finishedAt)."""
    payload = dict(BASE_INPUT)
    payload["searchQueries"] = queries
    resp = requests.post(
        f"{APIFY_BASE}/acts/{ACTOR_ID}/runs",
        params={"token": _token()},
        json=payload,
        timeout=60,
    )
    resp.raise_for_status()
    run = resp.json()["data"]
    run_id = run["id"]

    deadline = time.time() + timeout_s
    while time.time() < deadline:
        r = requests.get(
            f"{APIFY_BASE}/actor-runs/{run_id}", params={"token": _token()}, timeout=60
        )
        r.raise_for_status()
        run = r.json()["data"]
        if run["status"] in ("SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"):
            break
        time.sleep(20)
    if run["status"] != "SUCCEEDED":
        raise RuntimeError(f"Apify run {run_id} ended {run['status']}")
    return run


def fetch_items(dataset_id: str) -> list[dict]:
    """Offset-paginated fetch. Stops on a short page; sums actual items."""
    items: list[dict] = []
    offset = 0
    while True:
        r = requests.get(
            f"{APIFY_BASE}/datasets/{dataset_id}/items",
            params={
                "token": _token(),
                "format": "json",
                "clean": "true",
                "offset": offset,
                "limit": FETCH_PAGE_SIZE,
            },
            timeout=120,
        )
        r.raise_for_status()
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
