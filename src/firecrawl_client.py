"""Firecrawl (Alexandria) scrape backend -- a drop-in for apify_client's lane seam.

STATUS: EVALUATION BACKEND. Production still scrapes through Apify; this module
is reached only when SCRAPE_BACKEND=firecrawl (see src/scrape_backend.py) or
from compare_scrape_backends.py. Nothing here changes what a default cycle does.

WHAT IT REPLACES. apify_client.scrape_lane_for(label, queries, overrides) is the
one seam main.py's lane loop calls. This module exposes the SAME function with
the SAME signature and returns the SAME ScrapeResult/ScrapeRun types, so every
downstream consumer -- map_record, is_own_profile_post, check_author_population,
the B7 ceiling, the per-query missing/retry reporting -- runs unchanged. LANES,
BASE_INPUT and map_record stay owned by apify_client: a lane is defined once.

HOW. Firecrawl's /v2/scrape takes an `alexandria` body -- up to 10 catalogued
provider calls per HTTP request -- instead of a URL:
  * keyword lanes -> harvestapi `linkedin/search-posts`, one call per query
  * profile lanes -> harvestapi `linkedin/profile-posts`, one call per author URL
Both are the same vendor (HarvestAPI) as the Apify actor, so the post object
shape (id, content, linkedinUrl, author, postedAt, engagement, ...) matches what
map_record already reads.

FOUR DIFFERENCES THIS MODULE ABSORBS, so map_record does not have to:

1. NO QUERY ECHO. The Apify actor stamps every item with `query.search` (or
   `query.targetUrl` on the author axis); scrape_lane's empty-return detection
   and map_record's QUERY field both read it. Here each call answers exactly one
   query, so attribution is BY CONSTRUCTION and this module writes the echo
   itself: item["query"] = {"search": q} / {"targetUrl": url}. That is strictly
   stronger than Apify's -- scrape_lane's docstring names the actor's echo as
   an unverified B7 precondition; here it cannot drift.

2. NO maxPosts. search-posts returns a fixed page (FIRECRAWL_PAGE_SIZE, 50).
   Each call's elements are TRUNCATED to the lane's maxPosts, so a query
   contributes at most maxPosts records per call -- the exact per-query bound
   theoretical_max_records() derives B7 from. Combined with retry-only-the-
   missing (below) the merged count can never exceed that bound. A lane asking
   for more than one page raises rather than silently under-scraping.

3. THIN AUTHOR. The search-posts author object carries name, linkedinUrl, type,
   publicIdentifier and the headline under `info` -- but NOT experience,
   location or followerCount, which Apify's profileScraperMode "main" adds for
   ~$0.002/profile. Without them author_profile.build() yields GAP_NO_COMPANY +
   GAP_NO_COUNTRY on every row (geo is default-CLOSED, so every post would
   GEO_DROP) and check_author_population trips on three of five floors. So
   each UNIQUE person author is enriched once per process via EnrichLayer
   `people/profile` (10 credits on a hit, 0 on a miss) and the result is
   folded into the Apify "main" shape (experience[].companyName/endDate.text,
   location.countryCode, followerCount). Fields the post already carried are
   never overwritten. ENRICHLAYER FIELD NAMES (country, follower_count,
   experiences[].company/ends_at) are its Proxycurl-compatible schema as the
   catalogue describes it, NOT yet confirmed against a live response -- the
   comparison run is what verifies them; check_author_population is the
   production tripwire if they are wrong.

4. THE DATE WINDOW IS NOT ENFORCED UPSTREAM. Measured 2026-11-24
   (scrape_compare_20261124T085746Z.json): profile-posts with postedLimit
   "24h" returned two watchlist posts 3 and 4 days old, which the Apify actor
   correctly excluded -- in production they would have queued as fresh and
   been commented on days late. So every item is re-checked HERE against the
   lane's postedLimit (post_time vs the batch's return time) BEFORE the
   maxPosts cap, on both lane types (search-posts honoured it in that run;
   the check costs nothing and does not depend on that holding). A post with
   no readable date is DROPPED -- exceptions default closed: commenting on a
   stale post is the costly error, and a lane whose posts all read undated
   shows up as empty queries, which the retry/missing reporting already
   surfaces.

RETRY. Same policy as scrape_lane, same reasons (read its docstring): a query
whose call came back empty OR errored is retried EXACTLY ONCE, never looped.

COST. ScrapeRun.usage_total_usd = credits * FIRECRAWL_USD_PER_CREDIT. Credits
are the response's own reported figure when it carries one, else the catalogue
price (CREDITS_PER_POSTS_CALL per posts call, CREDITS_PER_ENRICH_HIT per
returned profile). FIRECRAWL_USD_PER_CREDIT is a PROXY: the effective rate of
whatever plan the account is on, not a vendor-reported dollar figure the way
Apify's usageTotalUsd is. Set it from the actual plan (env var of the same
name) before treating Run_Log's apify_cost column as a Firecrawl bill.

SECRETS. FIRECRAWL_API_KEY only. No Apify token is read on this path.
"""
from __future__ import annotations

import os
import re
import time
import uuid
from datetime import datetime, timedelta, timezone

import requests

from . import apify_client
from .apify_client import (BASE_INPUT, ScrapeResult, ScrapeRun, _dig,
                           is_profile_lane, lane_id_of)

FIRECRAWL_BASE = "https://api.firecrawl.dev/v2"
HARVEST = "harvestapi"
SEARCH_POSTS = "linkedin/search-posts"
PROFILE_POSTS = "linkedin/profile-posts"
ENRICH_PROVIDER = "enrichlayer"
ENRICH_PROFILE = "people/profile"

# Firecrawl's own cap on calls per `alexandria` array. A vendor limit, kept
# separate from apify_client.SCRAPE_BATCH_SIZE (a concurrency choice) even
# though both are 10 today -- same rule as PROFILE_AUTHOR_URLS_MAX.
ALEXANDRIA_CALLS_MAX = 10

# search-posts / profile-posts page size, from the HarvestAPI contract.
FIRECRAWL_PAGE_SIZE = 50

# Catalogue prices (credits). Used only when a response does not report its own.
CREDITS_PER_POSTS_CALL = 4      # charged per call, empty page included
CREDITS_PER_ENRICH_HIT = 10     # EnrichLayer: a miss is free

# PROXY rate, see module docstring. 0.00083 = $83 / 100k credits (Standard plan
# list price as of 2026-11); override with the account's real effective rate.
DEFAULT_USD_PER_CREDIT = 0.00083

# search-posts sends these to LinkedIn (server-side filter); any other actor
# value goes through scrapePostedLimit (Firecrawl-side post-filter).
_LINKEDIN_POSTED_LIMITS = frozenset({"24h", "week", "month"})

# Client-side window for every actor postedLimit value except "any" (see
# difference 4). Calendar units are rounded UP (a month <= 31 days): the job is
# to drop posts days past the window, not to second-guess LinkedIn at the edge.
# Keyed to apify_client.ACTOR_POSTED_LIMITS -- tests_firecrawl_client pins the
# parity, and window_of() raises on any value outside it.
_WINDOWS = {
    "1h": timedelta(hours=1), "24h": timedelta(hours=24),
    "week": timedelta(days=7), "month": timedelta(days=31),
    "3months": timedelta(days=93), "6months": timedelta(days=186),
    "year": timedelta(days=366),
}

# A LinkedIn activity/share/ugcPost id carries its creation time in ms in the
# bits above 22 (snowflake-style). PROXY: used only when the item has no
# postedAt; checked against real post dates 2026-11-24 (ids 7529..7530.. decode
# to the 20-24 Nov posts they belong to). It knowingly misses URLs that carry
# no such id -- those posts read undated and are dropped.
_ACTIVITY_ID_RE = re.compile(r"(?:activity|share|ugcPost)[:-](\d{18,20})")

MAX_RETRIES = 3
BASE_DELAY_S = 2.0
MAX_DELAY_S = 16.0
_RETRYABLE_STATUS = (429, 500, 502, 503, 504)
_TRANSPORT_ERRORS = (requests.ConnectionError, requests.Timeout)

TERMS_REQUIRED = "THIRD_PARTY_DATA_TERMS_REQUIRED"

# Per-process author enrichment cache: profile URL -> enrichment dict ({} for a
# miss). One cycle is one process, so this is "once per author per cycle".
_enrich_cache: dict[str, dict] = {}


def reset_enrich_cache() -> None:
    _enrich_cache.clear()


def _api_key() -> str:
    return os.environ["FIRECRAWL_API_KEY"]


def usd_per_credit() -> float:
    raw = os.environ.get("FIRECRAWL_USD_PER_CREDIT", "").strip()
    try:
        return float(raw) if raw else DEFAULT_USD_PER_CREDIT
    except ValueError:
        return DEFAULT_USD_PER_CREDIT


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- transport --------------------------------------------------------------

def _alexandria(calls: list[dict], timeout_s: int = 600) -> tuple[list[dict], str, float | None]:
    """POST one batch of <= ALEXANDRIA_CALLS_MAX provider calls. Returns
    (per-call results in call order, request id, credits the response reported
    or None).

    The request id is generated once and REUSED on every retry: Firecrawl binds
    it to the payload as an idempotency key, so a retried 5xx cannot bill the
    same batch twice. Retries are counted into apify_client's retry stats so the
    existing Run_Log "scrape retries" note covers this backend too.

    A per-call THIRD_PARTY_DATA_TERMS_REQUIRED raises: no call on this account
    can succeed until a human accepts the provider terms, and treating it as an
    empty return would make every query look dead."""
    if not calls:
        return [], "", None
    if len(calls) > ALEXANDRIA_CALLS_MAX:
        raise ValueError(f"{len(calls)} calls > ALEXANDRIA_CALLS_MAX {ALEXANDRIA_CALLS_MAX}")
    request_id = f"hu-{uuid.uuid4().hex}"
    body = {"alexandria": calls}
    headers = {"Authorization": f"Bearer {_api_key()}",
               "Content-Type": "application/json",
               "x-request-id": request_id}
    resp = None
    for attempt in range(MAX_RETRIES + 1):
        try:
            resp = requests.post(f"{FIRECRAWL_BASE}/scrape", json=body,
                                 headers=headers, timeout=timeout_s)
        except _TRANSPORT_ERRORS as exc:
            if attempt == MAX_RETRIES:
                raise
            wait = min(BASE_DELAY_S * 2 ** attempt, MAX_DELAY_S)
            apify_client._count_retry(f"firecrawl:{type(exc).__name__}", wait)
            print(f"Firecrawl {type(exc).__name__} (attempt {attempt + 1}/"
                  f"{MAX_RETRIES}); backing off {wait:.1f}s.")
            time.sleep(wait)
            continue
        if resp.status_code in _RETRYABLE_STATUS and attempt < MAX_RETRIES:
            wait = min(BASE_DELAY_S * 2 ** attempt, MAX_DELAY_S)
            apify_client._count_retry(f"firecrawl:{resp.status_code}", wait)
            print(f"Firecrawl API {resp.status_code} (attempt {attempt + 1}/"
                  f"{MAX_RETRIES}); backing off {wait:.1f}s.")
            time.sleep(wait)
            continue
        resp.raise_for_status()
        break
    payload = resp.json() if resp is not None else {}
    data = payload.get("data") if isinstance(payload, dict) else None
    results = (data or {}).get("alexandria") if isinstance(data, dict) else None
    if isinstance(results, dict):          # single-call shape
        results = [results]
    if not isinstance(results, list):
        results = []
    for r in results:
        err = r.get("error") if isinstance(r, dict) else None
        code = err.get("code") if isinstance(err, dict) else None
        if code == TERMS_REQUIRED:
            url = _dig(err, "requiresAction", "url", default="(no url given)")
            raise RuntimeError(
                f"Firecrawl provider terms not accepted ({r.get('provider', '?')}); "
                f"accept them in the Firecrawl dashboard: {url}")
    credits = _reported_credits(payload)
    return results, request_id, credits


def _reported_credits(payload: object) -> float | None:
    """The response's own credit figure, if it carries one anywhere we know to
    look. None means "not reported" -- the caller then falls back to the
    catalogue price. Never raises."""
    if not isinstance(payload, dict):
        return None
    for path in (("creditsUsed",), ("data", "creditsUsed"),
                 ("data", "metadata", "creditsUsed"), ("metadata", "creditsUsed")):
        v = _dig(payload, *path)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v)
    return None


def _elements(result: object) -> list[dict] | None:
    """The post list from one per-call result. None means the call FAILED (an
    error, or a shape we do not recognise) -- distinct from [] (a real empty
    page). Both are retried; only the log line differs."""
    if not isinstance(result, dict) or result.get("error"):
        return None
    data = result.get("data")
    if isinstance(data, dict):
        els = data.get("elements")
        if isinstance(els, list):
            return [e for e in els if isinstance(e, dict)]
        if data.get("error"):
            return None
    recs = result.get("records")
    if isinstance(recs, list):
        return [e for e in recs if isinstance(e, dict)]
    if isinstance(data, list):
        return [e for e in data if isinstance(e, dict)]
    return None


# --- input mapping ------------------------------------------------------------

def effective_input(overrides: dict | None) -> dict:
    """BASE_INPUT with the lane's overrides applied -- same rule as
    apify_client._run_scrape: a key mapped to None is DELETED. Fresh dict."""
    payload = dict(BASE_INPUT)
    for key, value in (overrides or {}).items():
        if value is None:
            payload.pop(key, None)
        else:
            payload[key] = value
    return payload


def lane_max_posts(overrides: dict | None) -> int:
    """The per-query record bound B7 is derived from -- read exactly the way
    theoretical_max_records() reads it."""
    return int((overrides or {}).get("maxPosts", BASE_INPUT["maxPosts"]))


def _posted_limit_options(posted_limit: object, *, server_side_ok: bool) -> dict:
    if not posted_limit or posted_limit == "any":
        return {}
    if server_side_ok and posted_limit in _LINKEDIN_POSTED_LIMITS:
        return {"postedLimit": posted_limit}
    return {"scrapePostedLimit": posted_limit}


def search_options(query: str, overrides: dict | None) -> dict:
    """search-posts options for one keyword query. authorsIndustryId is a
    COMMA-SEPARATED STRING on this API, not the actor's list."""
    inp = effective_input(overrides)
    opts: dict = {"search": query}
    industries = inp.get("authorsIndustryId")
    if industries:
        opts["authorsIndustryId"] = (",".join(str(i) for i in industries)
                                     if isinstance(industries, (list, tuple))
                                     else str(industries))
    opts.update(_posted_limit_options(inp.get("postedLimit"), server_side_ok=True))
    if inp.get("sortBy"):
        opts["sortBy"] = inp["sortBy"]
    return opts


def profile_options(author_url: str, overrides: dict | None) -> dict:
    """profile-posts options for one watchlist author. Its postedLimit is a
    Firecrawl-side filter either way, so the actor value maps straight across
    (scrapePostedLimit for the values postedLimit does not accept)."""
    inp = effective_input(overrides)
    opts: dict = {"profile": author_url}
    opts.update(_posted_limit_options(inp.get("postedLimit"), server_side_ok=True))
    return opts


def window_of(overrides: dict | None) -> timedelta | None:
    """The lane's effective postedLimit as a duration; None for "any"/unset.
    An unknown value RAISES rather than scraping with no window."""
    limit = effective_input(overrides).get("postedLimit")
    if not limit or limit == "any":
        return None
    if limit not in _WINDOWS:
        raise ValueError(f"postedLimit {limit!r} has no client-side window; "
                         f"expected one of {sorted(_WINDOWS)} or 'any'")
    return _WINDOWS[limit]


def post_time(item: object) -> datetime | None:
    """When the post was published (UTC), or None if unreadable. Order:
    postedAt.timestamp (ms), postedAt.date (ISO), then the activity-id proxy."""
    if not isinstance(item, dict):
        return None
    pa = item.get("postedAt")
    if isinstance(pa, dict):
        ts = pa.get("timestamp")
        if isinstance(ts, (int, float)) and not isinstance(ts, bool) and ts > 0:
            return datetime.fromtimestamp(ts / 1000, timezone.utc)
        d = pa.get("date")
        if isinstance(d, str) and d.strip():
            try:
                dt = datetime.fromisoformat(d.strip().replace("Z", "+00:00"))
            except ValueError:
                dt = None
            if dt is not None:
                return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    m = _ACTIVITY_ID_RE.search(str(item.get("linkedinUrl") or ""))
    if m:
        return datetime.fromtimestamp((int(m.group(1)) >> 22) / 1000, timezone.utc)
    return None


def _check_page_bound(max_posts: int) -> None:
    if max_posts > FIRECRAWL_PAGE_SIZE:
        raise ValueError(
            f"lane maxPosts {max_posts} > one Firecrawl page ({FIRECRAWL_PAGE_SIZE}); "
            "pagination is not implemented -- refusing to under-scrape silently")


# --- author normalisation + enrichment -----------------------------------------

def normalize_author(author: object) -> object:
    """Fold the search-posts author into the field names author_profile.build
    reads. Today: headline lives under `info`. Returns a NEW dict; never mutates
    the input; passes non-dicts through untouched (build() handles them)."""
    if not isinstance(author, dict):
        return author
    out = dict(author)
    if not out.get("headline") and isinstance(out.get("info"), str):
        out["headline"] = out["info"]
    return out


def _needs_enrichment(author: object) -> bool:
    if not isinstance(author, dict):
        return False
    if str(author.get("type", "")).lower() == "company":
        return False
    if not isinstance(author.get("linkedinUrl"), str) or not author["linkedinUrl"]:
        return False
    has_company = isinstance(author.get("experience"), list) and bool(author["experience"])
    has_country = bool(_dig(author, "location", "countryCode"))
    has_followers = isinstance(author.get("followerCount"), int)
    return not (has_company and has_country and has_followers)


def _date_present(value: object) -> bool:
    """EnrichLayer marks a current role with ends_at null."""
    return value is None or value == {} or value == ""


def enrichment_to_author_fields(profile: object) -> dict:
    """PURE: EnrichLayer people/profile record -> the Apify "main" author fields
    author_profile.build reads. Current roles (ends_at null) come FIRST, in the
    provider's order, then past roles -- build() takes experience[0] as the
    primary company and counts later "Present" entries as concurrent roles.
    Returns {} for anything unusable. Never raises."""
    if not isinstance(profile, dict):
        return {}
    out: dict = {}
    headline = profile.get("headline") or profile.get("occupation")
    if isinstance(headline, str) and headline.strip():
        out["headline"] = headline
    current, past = [], []
    for e in profile.get("experiences") or []:
        if not isinstance(e, dict):
            continue
        name = e.get("company")
        if not isinstance(name, str) or not name.strip():
            continue
        if _date_present(e.get("ends_at")):
            current.append({"companyName": name, "endDate": {"text": "Present"}})
        else:
            past.append({"companyName": name, "endDate": {"text": "ended"}})
    if current or past:
        out["experience"] = current + past
    country = profile.get("country")
    if isinstance(country, str) and len(country.strip()) == 2:
        out["location"] = {"countryCode": country.strip().upper()}
    followers = profile.get("follower_count")
    if isinstance(followers, int) and not isinstance(followers, bool):
        out["followerCount"] = followers
    return out


def merge_author(author: dict, enrichment: dict) -> dict:
    """Fill ONLY what the post's own author lacks. The scraped post is the more
    current source; enrichment is a cached profile and must never overwrite it."""
    out = dict(author)
    for key, value in enrichment.items():
        current = out.get(key)
        missing = (current is None or current == "" or current == [] or current == {}
                   or (key == "location" and not _dig(out, "location", "countryCode")))
        if missing:
            out[key] = value
    return out


def enrich_items(items: list[dict]) -> tuple[list[dict], list[ScrapeRun]]:
    """Normalise every item's author and enrich each unique person author once
    per process. Returns (new items, ScrapeRuns for the enrichment calls)."""
    normalized = []
    for it in items:
        it = dict(it)
        it["author"] = normalize_author(it.get("author"))
        normalized.append(it)
    todo: list[str] = []
    for it in normalized:
        a = it.get("author")
        if _needs_enrichment(a):
            url = a["linkedinUrl"]
            if url not in _enrich_cache and url not in todo:
                todo.append(url)
    runs: list[ScrapeRun] = []
    rate = usd_per_credit()
    for i in range(0, len(todo), ALEXANDRIA_CALLS_MAX):
        chunk = todo[i:i + ALEXANDRIA_CALLS_MAX]
        calls = [{"provider": ENRICH_PROVIDER, "capability": ENRICH_PROFILE,
                  "options": {"profile_url": u}} for u in chunk]
        results, rid, reported = _alexandria(calls)
        hits = 0
        for u, r in zip(chunk, results + [None] * (len(chunk) - len(results))):
            data = r.get("data") if isinstance(r, dict) and not r.get("error") else None
            if isinstance(data, list):
                data = data[0] if data else None
            fields = enrichment_to_author_fields(data)
            if fields:
                hits += 1
            _enrich_cache[u] = fields
        credits = reported if reported is not None else hits * CREDITS_PER_ENRICH_HIT
        runs.append(ScrapeRun(run_id=rid, dataset_id=None,
                              usage_total_usd=credits * rate))
    out = []
    for it in normalized:
        a = it.get("author")
        if isinstance(a, dict) and _enrich_cache.get(a.get("linkedinUrl") or ""):
            it["author"] = merge_author(a, _enrich_cache[a["linkedinUrl"]])
        out.append(it)
    return out, runs


# --- the lane seam ------------------------------------------------------------

def _posts_pass(keys: list[str], calls: list[dict], echo_field: str,
                max_posts: int, timeout_s: int, window: timedelta | None):
    """One pass over `keys` (queries or author URLs), ALEXANDRIA_CALLS_MAX per
    HTTP request. Returns (items, counts per key, runs, finished_at). Every item
    is stamped with its own key under query.<echo_field>; posts outside
    `window` (or undated) are dropped FIRST, then each key is capped at
    max_posts records."""
    items: list[dict] = []
    counts: dict[str, int] = {}
    runs: list[ScrapeRun] = []
    finished_at = None
    rate = usd_per_credit()
    for start in range(0, len(keys), ALEXANDRIA_CALLS_MAX):
        k_chunk = keys[start:start + ALEXANDRIA_CALLS_MAX]
        c_chunk = calls[start:start + ALEXANDRIA_CALLS_MAX]
        results, rid, reported = _alexandria(c_chunk, timeout_s=timeout_s)
        fa = _now()
        finished_at = fa if finished_at is None else max(finished_at, fa)
        credits = reported if reported is not None else len(c_chunk) * CREDITS_PER_POSTS_CALL
        runs.append(ScrapeRun(run_id=rid, dataset_id=None,
                              usage_total_usd=credits * rate))
        for idx, key in enumerate(k_chunk):
            r = results[idx] if idx < len(results) else None
            els = _elements(r)
            if els is None:
                print(f"Firecrawl call failed for {key!r}: "
                      f"{(r or {}).get('error') if isinstance(r, dict) else 'no result'}")
                continue
            kept = 0
            stale = 0
            for e in els:
                if kept >= max_posts:
                    break
                if window is not None:
                    t = post_time(e)
                    if t is None or t < fa - window:
                        stale += 1
                        continue
                e = dict(e)
                e["query"] = {echo_field: key}
                items.append(e)
                kept += 1
            if stale:
                print(f"Firecrawl: dropped {stale} post(s) for {key!r} outside the "
                      f"{window} window or undated")
            if kept:
                counts[key] = kept
    return items, counts, runs, finished_at


def scrape_lane(queries: list[str], overrides: dict | None = None,
                timeout_s: int = 1800, raw: bool = False,
                enrich: bool = True) -> ScrapeResult:
    """Keyword lane via search-posts. Same contract as apify_client.scrape_lane
    -- including retry-the-missing-exactly-once and the `raw` switch -- read its
    docstring for the reasons. finished_at is the wall-clock UTC time each batch
    RETURNED (the API has no finishedAt), maxed across batches and the retry."""
    queries = list(queries)
    max_posts = lane_max_posts(overrides)
    _check_page_bound(max_posts)
    window = window_of(overrides)
    calls = [{"provider": HARVEST, "capability": SEARCH_POSTS,
              "options": search_options(q, overrides)} for q in queries]
    items, first_counts, runs, finished_at = _posts_pass(
        queries, calls, "search", max_posts, timeout_s, window)
    missing = [q for q in queries if q not in first_counts]
    retry_counts: dict[str, int] = {}
    still_missing: list[str] = []
    retried = False
    if missing and not raw:
        retried = True
        r_calls = [{"provider": HARVEST, "capability": SEARCH_POSTS,
                    "options": search_options(q, overrides)} for q in missing]
        r_items, retry_counts, r_runs, r_fa = _posts_pass(
            missing, r_calls, "search", max_posts, timeout_s, window)
        items.extend(r_items)
        runs.extend(r_runs)
        if r_fa is not None:
            finished_at = r_fa if finished_at is None else max(finished_at, r_fa)
        still_missing = [q for q in missing if q not in retry_counts]
    if enrich:
        items, e_runs = enrich_items(items)
        runs.extend(e_runs)
    return ScrapeResult(
        items=tuple(items), finished_at=finished_at, requested=tuple(queries),
        first_call_counts=first_counts, missing=tuple(missing),
        retry_counts=retry_counts, still_missing=tuple(still_missing),
        runs=tuple(runs), retried=retried)


def scrape_profiles(author_urls: list[str], overrides: dict | None = None,
                    timeout_s: int = 1800, enrich: bool = True) -> ScrapeResult:
    """Profile lane via profile-posts. Adapted exactly like
    apify_client.scrape_lane_for adapts its profile path: per-query
    missing/retry fields are ABSENCES (empty), retried=False. Items carry
    query.targetUrl so is_own_profile_post keeps working."""
    urls = list(author_urls)
    max_posts = lane_max_posts(overrides)
    _check_page_bound(max_posts)
    window = window_of(overrides)
    calls = [{"provider": HARVEST, "capability": PROFILE_POSTS,
              "options": profile_options(u, overrides)} for u in urls]
    items, _counts, runs, finished_at = _posts_pass(
        urls, calls, "targetUrl", max_posts, timeout_s, window)
    if enrich:
        items, e_runs = enrich_items(items)
        runs.extend(e_runs)
    return ScrapeResult(
        items=tuple(items), finished_at=finished_at, requested=tuple(urls),
        first_call_counts={}, missing=(), retry_counts={}, still_missing=(),
        runs=tuple(runs), retried=False)


def scrape_lane_for(label: str, queries: list[str], overrides: dict | None = None,
                    timeout_s: int = 1800) -> ScrapeResult:
    """Drop-in for apify_client.scrape_lane_for: dispatch by lane id using the
    SAME is_profile_lane predicate, so both backends route every lane alike."""
    if is_profile_lane(lane_id_of(label)):
        return scrape_profiles(list(queries), overrides=overrides, timeout_s=timeout_s)
    return scrape_lane(list(queries), overrides=overrides, timeout_s=timeout_s)
