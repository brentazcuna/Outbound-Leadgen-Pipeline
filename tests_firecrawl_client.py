"""Offline tests for src/firecrawl_client.py and src/scrape_backend.py.

No network, no keys, no spend: requests.post is replaced by a fake that answers
from a router function, and time.sleep is a no-op. FIRECRAWL_API_KEY is set to
a dummy for the duration.

Run: python tests_firecrawl_client.py
"""
import os
import sys
import types
from datetime import datetime, timedelta, timezone

sys.path.insert(0, ".")
os.environ["FIRECRAWL_API_KEY"] = "test-dummy-not-a-key"
os.environ.pop("SCRAPE_BACKEND", None)
os.environ.pop("FIRECRAWL_USD_PER_CREDIT", None)

from src import apify_client as ap          # noqa: E402
from src import author_profile               # noqa: E402
from src import firecrawl_client as fc       # noqa: E402
from src import scrape_backend as sb         # noqa: E402

# Fixed clock: fixture posts are dated 2026-11-24T10:00Z, so the 24h window
# must not depend on the day the suite runs.
NOW = datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc)
fc._now = lambda: NOW

fails = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name
          + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        fails.append(name)


# --- fake transport ---------------------------------------------------------

class _Resp:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class Fake:
    """Records every POST; answers each call in the `alexandria` array via
    `router(call) -> per-call result dict`. `statuses` is consumed one per POST
    first (e.g. [503] makes the first POST a 503)."""

    def __init__(self, router, statuses=(), credits=None):
        self.router = router
        self.statuses = list(statuses)
        self.credits = credits
        self.posts = []

    def post(self, url, json=None, headers=None, timeout=None):
        self.posts.append({"url": url, "body": json, "headers": dict(headers or {})})
        if self.statuses:
            return _Resp(self.statuses.pop(0), {})
        results = [self.router(c) for c in json["alexandria"]]
        payload = {"success": True, "data": {"alexandria": results}}
        if self.credits is not None:
            payload["creditsUsed"] = self.credits
        return _Resp(200, payload)

    def calls(self):
        return [c for p in self.posts if p["body"] for c in p["body"]["alexandria"]]


class _NoSleep:
    @staticmethod
    def sleep(_s):
        pass


def install(fake):
    fc.requests = types.SimpleNamespace(post=fake.post)
    fc.time = _NoSleep
    fc.reset_enrich_cache()


def post(i, author=None, slug="p", date="2026-11-24T10:00:00Z"):
    return {"id": f"{slug}{i}", "content": f"text {i}",
            "linkedinUrl": f"https://www.linkedin.com/posts/{slug}-activity-70000000000{i:05d}",
            "postedAt": {"date": date} if date is not None else {},
            "engagement": {"likes": 3, "comments": 1},
            "author": author if author is not None else {
                "name": f"Author {i}", "linkedinUrl": f"https://www.linkedin.com/in/a{i}",
                "publicIdentifier": f"a{i}", "info": "Literacy Coach", "type": "profile"}}


def ok(elements):
    return {"provider": "harvestapi", "data": {"elements": elements}}


def search_router(per_query):
    """per_query: search string -> list of elements, or "ERR" for a call error.
    Enrichment calls answer a miss ({} data) unless routed elsewhere."""
    def r(call):
        if call["capability"] == fc.ENRICH_PROFILE:
            return {"provider": "enrichlayer", "data": {}}
        v = per_query.get(call["options"].get("search") or call["options"].get("profile"), [])
        if v == "ERR":
            return {"provider": "harvestapi", "error": {"code": "UPSTREAM_ERROR"}}
        return ok(v)
    return r


# --- input mapping --------------------------------------------------------------

o = fc.search_options("dyslexia", {"authorsIndustryId": ["67", "69"], "maxPosts": 10})
check("search_options: industry LIST becomes a comma-separated STRING",
      o.get("authorsIndustryId") == "67,69", o)
check("search_options: 24h goes to LinkedIn-side postedLimit, sortBy carried",
      o.get("postedLimit") == "24h" and o.get("sortBy") == "date"
      and "scrapePostedLimit" not in o, o)
check("search_options: maxPosts is NOT sent (truncated locally instead)",
      "maxPosts" not in o and o.get("search") == "dyslexia", o)
o = fc.search_options("q", {"authorsIndustryId": None})
check("search_options: an override of None DELETES the industry filter",
      "authorsIndustryId" not in o, o)
o = fc.search_options("q", {"postedLimit": "3months"})
check("search_options: a non-LinkedIn window falls to Firecrawl-side scrapePostedLimit",
      o.get("scrapePostedLimit") == "3months" and "postedLimit" not in o, o)
o = fc.search_options("q", {"postedLimit": "any"})
check("search_options: 'any' sends no date filter at all",
      "postedLimit" not in o and "scrapePostedLimit" not in o, o)
check("search_options: BASE_INPUT is not mutated by overrides",
      ap.BASE_INPUT["authorsIndustryId"] == ["67"] and ap.BASE_INPUT["postedLimit"] == "24h",
      ap.BASE_INPUT)
o = fc.profile_options("https://www.linkedin.com/in/x", {"postedLimit": "24h", "maxPosts": 3})
check("profile_options: author URL under `profile`, window carried",
      o == {"profile": "https://www.linkedin.com/in/x", "postedLimit": "24h"}, o)

# Every LIVE lane must be scrapeable on this backend without raising.
_live_ok = True
for _label, _qs, _ov in ap.LANES:
    try:
        fc._check_page_bound(fc.lane_max_posts(_ov))
        _opts = (fc.profile_options(_qs[0], _ov)
                 if ap.is_profile_lane(ap.lane_id_of(_label))
                 else fc.search_options(_qs[0], _ov))
        if not isinstance(_opts, dict):
            _live_ok = False
    except Exception as exc:  # noqa: BLE001
        _live_ok = False
        print("   live lane", _label, exc)
check("every live LANES entry maps to valid Firecrawl options within one page", _live_ok)

try:
    fc._check_page_bound(fc.FIRECRAWL_PAGE_SIZE + 1)
    _raised = False
except ValueError:
    _raised = True
check("a lane asking for more than one page RAISES (no silent under-scrape)", _raised)


# --- keyword lane -----------------------------------------------------------------

big = [post(i) for i in range(50)]
fake = Fake(search_router({"q1": big, "q2": [post(100)], "q3": [], "q4": "ERR"}))
install(fake)
res = fc.scrape_lane(["q1", "q2", "q3", "q4"], overrides={"maxPosts": 3}, enrich=False)
check("keyword: each query TRUNCATED to the lane's maxPosts (50 returned -> 3 kept)",
      res.first_call_counts.get("q1") == 3, res.first_call_counts)
check("keyword: every item carries its own query echo under query.search",
      all(ap._dig(i, "query", "search") in ("q1", "q2") for i in res.items)
      and sum(1 for i in res.items if i["query"]["search"] == "q2") == 1)
check("keyword: an empty page AND a call error both count as missing",
      res.missing == ("q3", "q4"), res.missing)
check("keyword: retry re-asks ONLY the missing queries, exactly once",
      [c["options"]["search"] for c in fake.calls()] == ["q1", "q2", "q3", "q4", "q3", "q4"],
      [c["options"]["search"] for c in fake.calls()])
check("keyword: still_missing + retried report the retry honestly",
      res.retried is True and res.still_missing == ("q3", "q4"), (res.retried, res.still_missing))
check("keyword (B7): merged items never exceed len(queries) * maxPosts",
      len(res.items) <= 4 * 3, len(res.items))
check("keyword: map_record reads the echoed QUERY, not the lane fallback",
      ap.map_record(res.items[0], query_fallback="LANE")["QUERY"] == "q1")
check("keyword: finished_at is a timezone-aware datetime",
      isinstance(res.finished_at, datetime) and res.finished_at.tzinfo is not None)
check("keyword: one ScrapeRun per HTTP batch (first pass + retry = 2)",
      len(res.runs) == 2 and len(fake.posts) == 2, (len(res.runs), len(fake.posts)))

# Retry recovers a flaky query; recovered items come from the retry only.
_flaky = {"n": 0}


def _flaky_router(call):
    q = call["options"]["search"]
    if q == "flaky":
        _flaky["n"] += 1
        return ok([] if _flaky["n"] == 1 else [post(7)])
    return ok([post(1)])


fake = Fake(_flaky_router)
install(fake)
res = fc.scrape_lane(["steady", "flaky"], overrides={"maxPosts": 5}, enrich=False)
check("keyword: a flaky query recovers on the single retry",
      res.missing == ("flaky",) and res.retry_counts == {"flaky": 1}
      and res.still_missing == () and len(res.items) == 2,
      (res.missing, res.retry_counts, len(res.items)))

fake = Fake(search_router({"a": []}))
install(fake)
res = fc.scrape_lane(["a"], overrides={"maxPosts": 5}, raw=True, enrich=False)
check("keyword raw=True: no retry call made, retried False, missing reported",
      len(fake.posts) == 1 and res.retried is False and res.missing == ("a",))

qs = [f"q{i}" for i in range(23)]
fake = Fake(search_router({q: [post(1)] for q in qs}))
install(fake)
res = fc.scrape_lane(qs, overrides={"maxPosts": 1}, enrich=False)
check("keyword: 23 queries -> 3 HTTP requests of <= ALEXANDRIA_CALLS_MAX calls",
      [len(p["body"]["alexandria"]) for p in fake.posts] == [10, 10, 3],
      [len(p["body"]["alexandria"]) for p in fake.posts])

# Cost: catalogue estimate vs reported credits.
fake = Fake(search_router({"a": [post(1)], "b": [post(2)]}))
install(fake)
res = fc.scrape_lane(["a", "b"], overrides={"maxPosts": 1}, enrich=False)
check("cost: unreported credits fall back to 4 per posts call x proxy rate",
      abs(ap.total_usage_usd(res.runs) - 2 * 4 * fc.DEFAULT_USD_PER_CREDIT) < 1e-12,
      ap.total_usage_usd(res.runs))
fake = Fake(search_router({"a": [post(1)]}), credits=9)
install(fake)
res = fc.scrape_lane(["a"], overrides={"maxPosts": 1}, enrich=False)
check("cost: a reported creditsUsed wins over the estimate",
      abs(ap.total_usage_usd(res.runs) - 9 * fc.DEFAULT_USD_PER_CREDIT) < 1e-12)
os.environ["FIRECRAWL_USD_PER_CREDIT"] = "0.001"
check("cost: FIRECRAWL_USD_PER_CREDIT overrides the proxy rate", fc.usd_per_credit() == 0.001)
os.environ["FIRECRAWL_USD_PER_CREDIT"] = "garbage"
check("cost: an unparsable rate falls back to the default, never raises",
      fc.usd_per_credit() == fc.DEFAULT_USD_PER_CREDIT)
os.environ.pop("FIRECRAWL_USD_PER_CREDIT", None)


# --- transport ---------------------------------------------------------------------

fake = Fake(search_router({"a": [post(1)]}), statuses=[503])
install(fake)
_before = ap.snapshot_retry_stats()["retries"]
res = fc.scrape_lane(["a"], overrides={"maxPosts": 1}, enrich=False)
check("transport: a 503 is retried and the lane still succeeds",
      len(fake.posts) == 2 and res.first_call_counts == {"a": 1})
check("transport: the retry REUSES the same x-request-id (idempotency key)",
      fake.posts[0]["headers"].get("x-request-id")
      == fake.posts[1]["headers"].get("x-request-id") != None)  # noqa: E711
check("transport: the retry is counted in the shared scrape retry stats",
      ap.snapshot_retry_stats()["retries"] == _before + 1)
check("transport: bearer auth header, /v2/scrape endpoint, alexandria body only",
      fake.posts[-1]["headers"]["Authorization"].startswith("Bearer ")
      and fake.posts[-1]["url"].endswith("/v2/scrape")
      and set(fake.posts[-1]["body"]) == {"alexandria"})

fake = Fake(lambda c: {"provider": "harvestapi", "error": {
    "code": fc.TERMS_REQUIRED, "requiresAction": {"url": "https://firecrawl.dev/terms-x"}}})
install(fake)
try:
    fc.scrape_lane(["a"], overrides={"maxPosts": 1}, enrich=False)
    _msg = ""
except RuntimeError as exc:
    _msg = str(exc)
check("transport: provider-terms-required RAISES with the dashboard URL "
      "(never read as an empty query)", "terms-x" in _msg, _msg)


# --- profile lane -------------------------------------------------------------------

own = {"name": "Watched", "linkedinUrl": "https://www.linkedin.com/in/watched",
       "publicIdentifier": "watched", "type": "profile", "info": "Superintendent"}
other = {"name": "Reshared", "linkedinUrl": "https://www.linkedin.com/in/someone",
         "publicIdentifier": "someone", "type": "profile"}
url_w = "https://www.linkedin.com/in/watched/"
fake = Fake(search_router({url_w: [post(1, own), post(2, other), post(3, own),
                                   post(4, own), post(5, own)]}))
install(fake)
res = fc.scrape_profiles([url_w], overrides={"postedLimit": "24h", "maxPosts": 3},
                         enrich=False)
check("profile: profile-posts capability with the author URL",
      fake.calls()[0]["capability"] == fc.PROFILE_POSTS
      and fake.calls()[0]["options"]["profile"] == url_w)
check("profile: truncated to maxPosts and stamped with query.targetUrl",
      len(res.items) == 3 and all(i["query"]["targetUrl"] == url_w for i in res.items))
check("profile: is_own_profile_post works on the stamped echo (reshare dropped)",
      [ap.is_own_profile_post(i) for i in res.items] == [True, False, True])
check("profile: per-query retry fields are ABSENCES, retried False",
      res.missing == () and res.first_call_counts == {} and res.retried is False
      and res.requested == (url_w,))


# --- date window (the 2026-11-24 comparison finding) ------------------------------

check("window: default lane (24h) -> 24 hours", fc.window_of({}) == timedelta(hours=24))
check("window: 'any' and a deleted postedLimit -> no window",
      fc.window_of({"postedLimit": "any"}) is None and fc.window_of({"postedLimit": None}) is None)
try:
    fc.window_of({"postedLimit": "48h"})
    _raised = False
except ValueError:
    _raised = True
check("window: a value with no client-side window RAISES (never scrapes unwindowed)", _raised)
check("window: one window per actor postedLimit value except 'any' (parity)",
      set(fc._WINDOWS) == set(ap.ACTOR_POSTED_LIMITS) - {"any"},
      sorted(set(fc._WINDOWS) ^ (set(ap.ACTOR_POSTED_LIMITS) - {"any"})))

check("post_time: postedAt.timestamp (ms) wins over the date string",
      fc.post_time({"postedAt": {"timestamp": 1763978400000, "date": "1999-01-01"}})
      == datetime(2025, 11, 24, 10, 0, tzinfo=timezone.utc))
check("post_time: ISO postedAt.date with Z",
      fc.post_time({"postedAt": {"date": "2026-11-23T11:23:00Z"}})
      == datetime(2026, 11, 23, 11, 23, tzinfo=timezone.utc))
check("post_time: a naive date is read as UTC",
      fc.post_time({"postedAt": {"date": "2026-11-23T11:23:00"}})
      == datetime(2026, 11, 23, 11, 23, tzinfo=timezone.utc))
_t = fc.post_time({"linkedinUrl": "https://www.linkedin.com/posts/x-activity-7529499103060410368-ab"})
check("post_time: activity-id proxy decodes the measured stale post to 2026-11-20 11:01Z",
      _t is not None and _t.replace(second=0, microsecond=0)
      == datetime(2026, 11, 20, 11, 1, tzinfo=timezone.utc), _t)
check("post_time: unreadable -> None (bad date, no id, non-dict)",
      fc.post_time({"postedAt": {"date": "yesterday"}}) is None
      and fc.post_time({"linkedinUrl": "https://x/y"}) is None and fc.post_time(None) is None)

# The measured case: profile-posts returned 3- and 4-day-old posts in a 24h lane.
fresh1 = post(1, own, date="2026-11-23T13:23:00Z")
fresh2 = post(2, own, date="2026-11-23T13:38:00Z")
stale1 = post(3, own, date="2026-11-20T11:01:00Z")
stale2 = post(4, own, date="2026-11-21T11:00:00Z")
fake = Fake(search_router({url_w: [fresh1, stale1, fresh2, stale2]}))
install(fake)
res = fc.scrape_profiles([url_w], overrides={"postedLimit": "24h", "maxPosts": 3}, enrich=False)
check("window (measured 2026-11-24): profile lane keeps only the 2 in-window posts",
      [i["id"] for i in res.items] == ["p1", "p2"], [i["id"] for i in res.items])

fake = Fake(search_router({url_w: [stale1, stale2, post(5, own), post(6, own), post(7, own)]}))
install(fake)
res = fc.scrape_profiles([url_w], overrides={"postedLimit": "24h", "maxPosts": 2}, enrich=False)
check("window: stale posts are dropped BEFORE the maxPosts cap (2 fresh kept, not 0)",
      [i["id"] for i in res.items] == ["p5", "p6"], [i["id"] for i in res.items])

fake = Fake(search_router({url_w: [post(8, own, date=None), post(9, own)]}))
install(fake)
res = fc.scrape_profiles([url_w], overrides={"postedLimit": "24h", "maxPosts": 3}, enrich=False)
check("window: an undated post is DROPPED (default closed)",
      [i["id"] for i in res.items] == ["p9"], [i["id"] for i in res.items])

fake = Fake(search_router({"old": [post(1, date="2026-11-01T00:00:00Z")], "new": [post(2)]}))
install(fake)
res = fc.scrape_lane(["old", "new"], overrides={"maxPosts": 5}, enrich=False)
check("window: keyword lane too -- a query with only stale posts reads MISSING and is retried",
      res.missing == ("old",) and res.still_missing == ("old",)
      and [i["id"] for i in res.items] == ["p2"], (res.missing, [i["id"] for i in res.items]))

fake = Fake(search_router({url_w: [stale1, fresh1]}))
install(fake)
res = fc.scrape_profiles([url_w], overrides={"postedLimit": "any", "maxPosts": 5}, enrich=False)
check("window: postedLimit 'any' keeps old posts (no client-side filter)", len(res.items) == 2)


# --- dispatch + backend switch ------------------------------------------------------

_seen = []
_o = (fc.scrape_profiles, fc.scrape_lane)
fc.scrape_profiles = lambda q, overrides=None, timeout_s=1800: _seen.append(("profile", q)) or "P"
fc.scrape_lane = lambda q, overrides=None, timeout_s=1800: _seen.append(("keyword", q)) or "K"
try:
    _r1 = fc.scrape_lane_for("PW: profile watchlist ed-leaders", ["u1"])
    _r2 = fc.scrape_lane_for("A: code 67, literacy + mandate", ["q1"])
finally:
    fc.scrape_profiles, fc.scrape_lane = _o
check("dispatch: uses apify_client.is_profile_lane -- PW -> profile, A -> keyword",
      _seen == [("profile", ["u1"]), ("keyword", ["q1"])] and (_r1, _r2) == ("P", "K"), _seen)

_orig_ap, _orig_fc = ap.scrape_lane_for, fc.scrape_lane_for
ap.scrape_lane_for = lambda l, q, overrides=None, timeout_s=1800: "APIFY"
fc.scrape_lane_for = lambda l, q, overrides=None, timeout_s=1800: "FIRECRAWL"
try:
    os.environ.pop("SCRAPE_BACKEND", None)
    check("backend: unset -> Apify (production unchanged)", sb.scrape_lane_for("A: x", []) == "APIFY")
    os.environ["SCRAPE_BACKEND"] = " Firecrawl "
    check("backend: 'firecrawl' (case/space-insensitive) -> Firecrawl",
          sb.scrape_lane_for("A: x", []) == "FIRECRAWL")
    os.environ["SCRAPE_BACKEND"] = "firecrawI"
    try:
        sb.scrape_lane_for("A: x", [])
        _typo = False
    except ValueError:
        _typo = True
    check("backend: a typo FAILS CLOSED (never silently measures Apify)", _typo)
finally:
    os.environ.pop("SCRAPE_BACKEND", None)
    ap.scrape_lane_for, fc.scrape_lane_for = _orig_ap, _orig_fc

_main_src = open("src/main.py", encoding="utf-8").read()
check("main.py scrapes lanes through scrape_backend, not apify_client directly",
      "scrape_backend.scrape_lane_for(label, queries, overrides=overrides)" in _main_src
      and "apify_client.scrape_lane_for(" not in _main_src)


# --- author normalisation + enrichment -----------------------------------------------

a = fc.normalize_author({"name": "X", "info": "Reading Specialist"})
check("normalize: search-posts `info` becomes `headline`", a.get("headline") == "Reading Specialist")
a = fc.normalize_author({"headline": "Real", "info": "Other"})
check("normalize: an existing headline is never overwritten", a["headline"] == "Real")
check("normalize: non-dicts pass through untouched (build() owns that case)",
      fc.normalize_author(None) is None and fc.normalize_author([1]) == [1])
_src = {"info": "h"}
fc.normalize_author(_src)
check("normalize: never mutates its input", _src == {"info": "h"})

el = {"full_name": "Jane", "headline": "Director of Literacy", "country": "us",
      "follower_count": 812,
      "experiences": [
          {"company": "Old District", "ends_at": {"year": 2020}},
          {"company": "Springfield USD", "ends_at": None},
          {"company": "Reading Nonprofit", "ends_at": None},
          {"company": "", "ends_at": None}]}
f = fc.enrichment_to_author_fields(el)
check("enrich map: CURRENT roles first (ends_at null), past roles after",
      [e["companyName"] for e in f["experience"]]
      == ["Springfield USD", "Reading Nonprofit", "Old District"], f.get("experience"))
check("enrich map: current roles marked endDate.text 'Present', past ones not",
      [e["endDate"]["text"] for e in f["experience"]] == ["Present", "Present", "ended"])
check("enrich map: country code upper-cased into location.countryCode, followers int",
      f["location"] == {"countryCode": "US"} and f["followerCount"] == 812)
check("enrich map: a non-2-letter country is NOT guessed into a code",
      "location" not in fc.enrichment_to_author_fields({"country": "United States"}))
check("enrich map: unusable input -> {} (never raises)",
      fc.enrichment_to_author_fields(None) == {} and fc.enrichment_to_author_fields([]) == {}
      and fc.enrichment_to_author_fields({"experiences": "junk"}) == {})
m = fc.merge_author({"headline": "From post", "followerCount": 5}, f)
check("merge: the post's own fields win; enrichment only fills gaps",
      m["headline"] == "From post" and m["followerCount"] == 5
      and m["location"] == {"countryCode": "US"} and m["experience"])

prof = build = author_profile.build(fc.merge_author(fc.normalize_author(
    {"name": "Jane", "linkedinUrl": "https://www.linkedin.com/in/jane", "info": "Dir"}), f))
check("enrich -> author_profile.build: company, country, followers, concurrent role, no "
      "GAP_NO_COMPANY / GAP_NO_COUNTRY",
      prof.primary_company == "Springfield USD" and prof.country_code == "US"
      and prof.followers == 812 and prof.concurrent_companies == ("Reading Nonprofit",)
      and author_profile.GAP_NO_COMPANY not in prof.data_gaps
      and author_profile.GAP_NO_COUNTRY not in prof.data_gaps, prof)

# enrich_items end-to-end: one call per UNIQUE person author, company pages skipped.
jane = {"name": "Jane", "linkedinUrl": "https://www.linkedin.com/in/jane", "info": "Dir",
        "type": "profile"}
org = {"name": "District", "linkedinUrl": "https://www.linkedin.com/company/d",
       "type": "company"}


def _enrich_router(call):
    if call["capability"] == fc.ENRICH_PROFILE:
        return {"provider": "enrichlayer", "data": el}
    return ok([post(1, jane), post(2, jane), post(3, org)])


fake = Fake(_enrich_router)
install(fake)
res = fc.scrape_lane(["q"], overrides={"maxPosts": 5})
_enrich_calls = [c for c in fake.calls() if c["capability"] == fc.ENRICH_PROFILE]
check("enrich_items: ONE enrichment call for an author on two posts; org page skipped",
      [c["options"]["profile_url"] for c in _enrich_calls] == ["https://www.linkedin.com/in/jane"],
      _enrich_calls)
_recs = [ap.map_record(i, lane_id="A") for i in res.items]
check("enrich_items: mapped records carry company/location/followers/headline",
      _recs[0]["AUTHOR_CURRENT_COMPANY"] == "Springfield USD"
      and _recs[0]["AUTHOR_LOCATION"] == "US" and _recs[0]["AUTHOR_FOLLOWERS"] == 812
      and _recs[0]["AUTHOR_HEADLINE"] == "Dir", _recs[0])
check("enrich_items: enrichment cost = 10 credits per HIT, in its own ScrapeRun",
      len(res.runs) == 2 and abs(res.runs[1].usage_total_usd
                                 - 10 * fc.DEFAULT_USD_PER_CREDIT) < 1e-12, res.runs)
fake2 = Fake(_enrich_router)
fc.requests = types.SimpleNamespace(post=fake2.post)   # cache NOT reset
fc.scrape_lane(["q"], overrides={"maxPosts": 5})
check("enrich_items: the per-process cache prevents re-enriching the same author",
      not [c for c in fake2.calls() if c["capability"] == fc.ENRICH_PROFILE])

# Enrichment miss: free, and the record honestly reports the gap.
fake = Fake(search_router({"q": [post(1)]}))
install(fake)
res = fc.scrape_lane(["q"], overrides={"maxPosts": 5})
_r = ap.map_record(res.items[0], lane_id="A")
check("enrich miss: costs 0 credits and leaves GAP_NO_COMPANY / GAP_NO_COUNTRY visible",
      res.runs[-1].usage_total_usd == 0
      and author_profile.GAP_NO_COMPANY in _r["AUTHOR_DATA_GAPS"]
      and author_profile.GAP_NO_COUNTRY in _r["AUTHOR_DATA_GAPS"], _r["AUTHOR_DATA_GAPS"])


# --- comparison script (pure parts) --------------------------------------------------

import compare_scrape_backends as cmp  # noqa: E402

check("compare: post_key uses the activity id, so URL variants match",
      cmp.post_key({"POST_URL": "https://www.linkedin.com/posts/x-activity-7123456789012345678-ab?utm=1"})
      == cmp.post_key({"POST_URL": "https://www.linkedin.com/feed/update/urn:li:activity:7123456789012345678/"}))
_a = [{"POST_URL": "https://l/x-activity-7000000000001", "AUTHOR_CURRENT_COMPANY": "S", "AUTHOR_LOCATION": "US"},
      {"POST_URL": "https://l/x-activity-7000000000002"}]
_f = [{"POST_URL": "https://l/y-activity-7000000000001", "AUTHOR_CURRENT_COMPANY": "T", "AUTHOR_LOCATION": "US"},
      {"POST_URL": "https://l/y-activity-7000000000003"}]
_c = cmp.compare_records(_a, _f)
check("compare: overlap, one-sided posts and per-field agreement",
      _c["both"] == 1 and _c["apify_only"] == ["7000000000002"]
      and _c["firecrawl_only"] == ["7000000000003"]
      and _c["field_agreement"]["AUTHOR_LOCATION"] == {"equal": 1, "of": 1}
      and _c["field_agreement"]["AUTHOR_CURRENT_COMPANY"] == {"equal": 0, "of": 1}, _c)
check("compare: refuses to run (exit 2) without --yes-spend", cmp.main([]) == 2)


print(f"\n{len(fails)} FAIL")
sys.exit(1 if fails else 0)
