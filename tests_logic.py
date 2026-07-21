"""Offline logic tests: pure functions only (no network, no sheets).
Run: python3 tests_logic.py"""
import socket
import ssl
import sys
from datetime import date, datetime, timedelta, timezone
sys.path.insert(0, ".")
import httplib2
from google.auth.exceptions import TransportError
from googleapiclient.errors import HttpError
from src.core import normalize_url, extract_activity_id, iso_week_key
from src.mechanical_checks import check_comment, check_run_lengths
from src.scoring import apply_weekly_cap, apply_competitor_suppression, _verify_scores, compute_times, dedup
from src.generation import staleness_filter
from src import sheets
from src.core import CS_NOT_QUEUED

fails = []
def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond: fails.append(name)

# URL normalization: the one matching rule
check("norm strips query", normalize_url("https://X.com/posts/A?utm=1") == "https://x.com/posts/a")
check("norm strips trailing slash", normalize_url("https://x.com/posts/a/") == "https://x.com/posts/a")
check("norm idempotent", normalize_url(normalize_url("https://X.com/p/Q?a=b")) == normalize_url("https://X.com/p/Q?a=b"))

# Activity id extraction against all 5 REAL queue URLs
real_urls = [
 ("https://www.linkedin.com/posts/allan-feltes_scienceofreading-nycreads-readingrope-activity-7483587371322671104-K-2V","7483587371322671104"),
 ("https://www.linkedin.com/posts/douglas-loomis-875ab768_for-years-education-has-often-swung-between-activity-7483266660880130048-s662","7483266660880130048"),
 ("https://www.linkedin.com/posts/leahmermelsteinconsulting_literacyinstruction-curriculumdevelopment-activity-7483830822282813440-LlvP","7483830822282813440"),
 ("https://www.linkedin.com/posts/diana-p-865666151_prepped-posted-deepatrissi592-stan-activity-7483562272435544064-eBK2","7483562272435544064"),
 ("https://www.linkedin.com/posts/christie-m-schutz-vincelli-ed-d-668aa03b_the-middlesex-county-curriculum-council-is-activity-7483284144400035840-faoO","7483284144400035840"),
]
for url, want in real_urls:
    check(f"activity id {want[-4:]}", extract_activity_id(url) == want, str(extract_activity_id(url)))
check("ugcPost urn extract", extract_activity_id("urn:li:ugcPost:7483585768859303936") == "7483585768859303936")
check("feed update url", extract_activity_id("https://www.linkedin.com/feed/update/urn:li:activity:7464624741077901312/") == "7464624741077901312")

# Week key: Mon-Sun
check("week key monday", iso_week_key(date(2026,7,13)) == "2026-07-13")   # a Monday
check("week key sunday same wk", iso_week_key(date(2026,7,19)) == "2026-07-13")
check("week key next monday", iso_week_key(date(2026,7,20)) == "2026-07-20")

# Weekly cap: same author two posts same week -> lower score suppressed; tie -> earlier date kept
def row(author, d, score, action="Usually Engage"):
    return {"Author_Name": author, "Post_Date": d, "Total_Score": score, "ACTION": action,
            "Post_URL": f"https://x/{author}/{d}/{score}", "Comment_Status": CS_NOT_QUEUED,
            "Suppression_Reason": "", "Author_Headline": ""}
rows = [row("A","2026-07-14",60), row("A","2026-07-16",55), row("B","2026-07-14",50),
        row("A","2026-07-21",58), row("C","2026-07-15",47), row("C","2026-07-15",47)]
rows[5]["Post_Date"] = "2026-07-13"  # C tie on score, earlier date should be kept
n = apply_weekly_cap(rows)
check("cap suppresses 2", n == 2, str(n))
check("cap keeps A high", rows[0]["Comment_Status"] == CS_NOT_QUEUED)
check("cap suppresses A low", rows[1]["Comment_Status"] == "Suppressed_Author_Cap")
check("cap next week untouched", rows[3]["Comment_Status"] == CS_NOT_QUEUED)
check("cap tie keeps earlier", rows[5]["Comment_Status"] == CS_NOT_QUEUED and rows[4]["Comment_Status"] == "Suppressed_Author_Cap")
check("cap reason names keeper", rows[1]["Suppression_Reason"].endswith("lower score."))

# Competitor suppression incl. alias (Ingrid Haynes -> NLI)
crows = [row("Ingrid Haynes","2026-07-14",70), row("Jane Doe","2026-07-14",60)]
crows[0]["Author_Headline"] = "Founder"; 
m = apply_competitor_suppression(crows, ["national literacy institute","ingrid haynes","amplify"])
check("competitor via alias", m == 1 and crows[0]["Comment_Status"] == "Suppressed_Competitor")
check("non-competitor untouched", crows[1]["Comment_Status"] == CS_NOT_QUEUED)

# Patch 41 + Patch 30 enforcement
obj = {"F1_Score":20,"F2_Score":20,"F3_Score":10,"F4_Score":14,"F5_Score":10,"Total_Score":70,"ACTION":"Engage","ICP_Unverified":"No","F1_Reason":""}
_verify_scores(obj); check("P41 sum ok untouched", obj["Total_Score"] == 74 and "corrected" in obj["F1_Reason"])
obj2 = {"F1_Score":4,"F2_Score":20,"F3_Score":10,"F4_Score":20,"F5_Score":10,"Total_Score":64,"ACTION":"Engage","ICP_Unverified":"Yes","F1_Reason":""}
_verify_scores(obj2); check("P30 downgrade", obj2["ACTION"] == "Usually Engage" and "downgraded" in obj2["F1_Reason"])

# Patch 50: compute_times() -- Engage_Before anchors on POST_DATE + 21 days,
# null POST_DATE (missing or malformed) must produce a null Engage_Before,
# never a SCRAPE_TIME-based fallback date.
scrape_dt = datetime(2026, 7, 3, 12, 0, tzinfo=timezone.utc)
h, eb = compute_times({"POST_DATE": "2026-07-01"}, scrape_dt)
check("compute_times valid date -> age_hours", h == 60, str(h))
check("compute_times valid date -> engage_before", eb == "2026-07-22", str(eb))

h, eb = compute_times({"POST_DATE": ""}, scrape_dt)
check("compute_times missing date -> null age_hours", h is None, str(h))
check("compute_times missing date -> null engage_before", eb is None, str(eb))

h, eb = compute_times({}, scrape_dt)
check("compute_times absent POST_DATE key -> null age_hours", h is None, str(h))
check("compute_times absent POST_DATE key -> null engage_before", eb is None, str(eb))

h, eb = compute_times({"POST_DATE": "not-a-date"}, scrape_dt)
check("compute_times malformed date -> null age_hours", h is None, str(h))
check("compute_times malformed date -> null engage_before", eb is None, str(eb))

# Boundary: scrape exactly 504 hours (21 days) after POST_DATE
boundary_scrape = datetime(2026, 7, 22, 0, 0, tzinfo=timezone.utc)
h, eb = compute_times({"POST_DATE": "2026-07-01"}, boundary_scrape)
check("compute_times 504h boundary age_hours", h == 504, str(h))
check("compute_times 504h boundary engage_before", eb == "2026-07-22", str(eb))

# FM-1 staleness_filter: null Engage_Before (from a missing-POST_DATE row)
# must be treated as not-yet-eligible, never as always-eligible.
def scored_row(engage_before, url):
    return {"Post_Text": "x", "Author_Name": "A", "Author_Headline": "", "Post_Date": "2026-07-01",
            "Post_URL": url, "Total_Score": "50", "ACTION": "Engage", "Engage_Before": engage_before}
future1 = (date.today() + timedelta(days=5)).isoformat()
future2 = (date.today() + timedelta(days=12)).isoformat()
srows = [scored_row(future1, "u1"), scored_row(future2, "u4"),
         scored_row("2020-01-01", "u2"), scored_row("", "u3")]
inside, expired = staleness_filter(srows)  # 2/4 expired: at the 50% guard, not over it
check("staleness_filter keeps future engage_before", {r["Post_URL"] for r in inside} == {"u1", "u4"}, str(inside))
check("staleness_filter counts past+null as expired", expired == 2, str(expired))

# dedup(): activity-id matching closes a URL-shape gap normalize_url() alone can't catch
# (defense-in-depth, no confirmed live incident).
dup_a = {"POST_URL": "https://www.linkedin.com/posts/jane-doe_test-activity-7500000000000000001-abcd"}
dup_b = {"POST_URL": "https://www.linkedin.com/feed/update/urn:li:activity:7500000000000000001/"}
uniq, xq, xrun = dedup([dup_a, dup_b], set(), set())
check("dedup catches same activity id, different URL shape", len(uniq) == 1 and xq == 1, f"len={len(uniq)} xq={xq}")

diff_a = {"POST_URL": "https://www.linkedin.com/posts/jane-doe_test-activity-7500000000000000001-abcd"}
diff_b = {"POST_URL": "https://www.linkedin.com/posts/john-roe_test-activity-7500000000000000002-wxyz"}
uniq2, xq2, _ = dedup([diff_a, diff_b], set(), set())
check("dedup keeps genuinely different activity ids", len(uniq2) == 2 and xq2 == 0, f"len={len(uniq2)} xq={xq2}")

none_a = {"POST_URL": "https://www.linkedin.com/company/some-company/posts/"}
none_b = {"POST_URL": "https://www.linkedin.com/company/other-company/posts/"}
uniq3, xq3, _ = dedup([none_a, none_b], set(), set())
check("dedup does not falsely match two unparseable (no-activity-id) URLs", len(uniq3) == 2 and xq3 == 0, f"len={len(uniq3)} xq={xq3}")

# Mechanical checks against the 5 REAL approved/rejected queue comments
real_comments = [
 "Three days of unpacking Scarborough's Rope is real work. Pairing word recognition with language comprehension is the right frame, not treating them as parallel tracks. Come September, the harder test starts. A teacher who nodded along in the training still has to decide whether this week's plan actually weaves both strands. Most weeks, it's easier to default back to a phonics worksheet instead. Training gives everyone the same map. What happens to it once the room empties out?",
 "On paper, a theory of coherence is easy to write. It's much harder to keep coherent once it reaches a thousand different classrooms with a thousand different starting points. In practice, the real test isn't whether the state and the district agree on paper. By October, a walkthrough either looks like the theory or like whatever each building already knew how to do. Trust doesn't get built by a memo. It gets built the first time a district sees the state hold its own side of the deal.",
 "Most curriculum doesn't get revisited. It gets adopted once and then defended, not re-examined. In most places, reopening it costs more than districts want to spend twice. Making a unit earn its place every single year is the harder, less common choice. Underneath all of it, the real fight is whether that habit survives past this one team and this one document. A district can build a mentor unit. Building a mentor process is a different question. One that outlasts the people who wrote it.",
 "Structured, low-prep, and predictable is exactly the routine that survives a real school year. Most vocabulary resources fail long before they get evaluated on results. They fail because they take too much prep time to sustain past week three. Once a routine survives that filter, the next question isn't whether it works in one classroom. It's whether it becomes the default for every teacher in that grade, not just one person's good idea. One that leaves when she does.",
 "Good sign when a whole curriculum council shows up ready to move from collecting data to actually using it. One strong session doesn't make a habit, though. The real signal isn't today's energy. It's whether Katie's data analysis tomorrow turns into a standing Tuesday routine instead of a one-time follow-up.",
]
mirrors = {2: {"coherence"}}  # Loomis mirrors the post's own term (P35 exception, declared)
for i, c in enumerate(real_comments, 1):
    r = check_comment(c, mirrors.get(i, set()))
    check(f"real comment {i} passes mechanical", r.ok, "; ".join(r.failures))
check("undeclared mirror still fails", not check_comment(real_comments[1]).ok)

bad = "Great post! We help districts leverage our coherence framework - it's a game changer!!"
r = check_comment(bad)
check("bad comment fails", not r.ok and len(r.failures) >= 4, "; ".join(r.failures))
check("hyphen bound ok", check_comment("The drop-off in K-3 phonics data after week three is the real tell. Districts see it every year. Most never ask why the routine died in month two, they just buy another program and restart the clock." ).ok)

lens = check_run_lengths(["w "*60, "w "*63, "w "*66, "w "*70, "w "*65])
check("length clustering caught", not lens.ok)
check("varied lengths pass", check_run_lengths(["w "*30, "w "*60, "w "*90, "w "*120]).ok)

# sheets._execute backoff wrapper: the retry policy that hardens the pipeline's
# only write path against the Sheets 60-writes/min/user quota (the class that
# crashed run 29740476930) and against statusless transport failures. Policy is
# split by safety: 429 = rejected-never-executed, always retryable incl.
# appends; 5xx/transport = ambiguous, retried for idempotent ops only, never a
# possibly-committed append; 4xx = deterministic, immediate raise.
sheets.time.sleep = lambda s: None  # no real waits in tests

def _httperr(code, retry_after=None):
    hdr = {"status": code}
    if retry_after is not None:
        hdr["retry-after"] = str(retry_after)
    return HttpError(httplib2.Response(hdr), b'{"error":{}}')

class _FakeReq:
    """Yields queued outcomes on successive .execute() calls; a BaseException
    in the queue is raised, anything else is returned."""
    def __init__(self, seq):
        self.seq = list(seq); self.calls = 0
    def execute(self):
        self.calls += 1
        item = self.seq.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

# 429: rejected, never executed -> retry everything incl. appends
r = _FakeReq([_httperr(429), _httperr(429), _httperr(429), {"ok": 1}])
check("execute 429x3 then success (idempotent)", sheets._execute(r, idempotent=True) == {"ok": 1} and r.calls == 4, str(r.calls))
r = _FakeReq([_httperr(429), {"ok": 1}])
check("execute 429 retried on append (safe: rejected)", sheets._execute(r, idempotent=False) == {"ok": 1} and r.calls == 2, str(r.calls))

# 5xx: ambiguous -> idempotent retried, append NOT
r = _FakeReq([_httperr(503), {"ok": 1}])
check("execute 5xx retried for idempotent op", sheets._execute(r, idempotent=True) == {"ok": 1} and r.calls == 2, str(r.calls))
r = _FakeReq([_httperr(500), {"ok": 1}])
try:
    sheets._execute(r, idempotent=False); check("execute 5xx on append re-raises immediately", False)
except HttpError:
    check("execute 5xx on append re-raises immediately (no dup risk)", r.calls == 1, str(r.calls))

# 4xx: deterministic -> immediate raise regardless of idempotent
r = _FakeReq([_httperr(400), {"ok": 1}])
try:
    sheets._execute(r, idempotent=True); check("execute 4xx re-raises immediately", False)
except HttpError:
    check("execute 4xx re-raises immediately (no retry)", r.calls == 1, str(r.calls))

# Retry-After honored when the server sends it
r = _FakeReq([_httperr(429, retry_after=7), {"ok": 1}]); _waited = []
_orig_sleep = sheets.time.sleep; sheets.time.sleep = lambda s: _waited.append(s)
sheets._execute(r, idempotent=True); sheets.time.sleep = _orig_sleep
check("execute honors Retry-After header", _waited == [7.0], str(_waited))

# Exhaustion -> re-raise after MAX_RETRIES+1 attempts (fail-closed)
r = _FakeReq([_httperr(429)] * (sheets.MAX_RETRIES + 5))
try:
    sheets._execute(r, idempotent=True); check("execute exhausts then raises", False)
except HttpError:
    check("execute exhausts then raises (fail-closed)", r.calls == sheets.MAX_RETRIES + 1, str(r.calls))

# Statusless transport errors: ambiguous like 5xx -> idempotent retried, append NOT
r = _FakeReq([ConnectionResetError("reset"), socket.timeout("t/o"), {"ok": 1}])
check("execute transport error retried (idempotent)", sheets._execute(r, idempotent=True) == {"ok": 1} and r.calls == 3, str(r.calls))
r = _FakeReq([ConnectionResetError("reset"), {"ok": 1}])
try:
    sheets._execute(r, idempotent=False); check("execute transport error on append re-raises", False)
except ConnectionError:
    check("execute transport error on append re-raises (no dup risk)", r.calls == 1, str(r.calls))
r = _FakeReq([httplib2.ServerNotFoundError("dns"), {"ok": 1}])
check("execute httplib2 error caught (non-OSError)", sheets._execute(r, idempotent=True) == {"ok": 1} and r.calls == 2, str(r.calls))
r = _FakeReq([TransportError("auth transport"), {"ok": 1}])
check("execute google-auth TransportError caught", sheets._execute(r, idempotent=True) == {"ok": 1} and r.calls == 2, str(r.calls))
r = _FakeReq([ssl.SSLError("tls reset"), {"ok": 1}])
check("execute ssl.SSLError caught (idempotent)", sheets._execute(r, idempotent=True) == {"ok": 1} and r.calls == 2, str(r.calls))

# REGRESSION against the real incident: the exact HttpError 429 that crashed
# run 29740476930 on the 'Scored Posts'!W96 write-back (an idempotent update in
# queue_sync). Reconstructed from that run's Actions log -- real status + real
# quota-exceeded body -- to prove the code now retries the actual production
# error shape instead of crashing on it. _status must read 429 off the real
# response object, and the idempotent write must recover.
_incident_body = (
    b'{"error": {"code": 429, "message": "Quota exceeded for quota metric '
    b"'Write requests' and limit 'Write requests per minute per user' of service "
    b"'sheets.googleapis.com' for consumer 'project_number:890351993178'.\", "
    b'"status": "RESOURCE_EXHAUSTED", "details": [{"@type": '
    b'"type.googleapis.com/google.rpc.ErrorInfo", "reason": "RATE_LIMIT_EXCEEDED", '
    b'"domain": "googleapis.com"}]}}'
)
_incident_err = HttpError(httplib2.Response({"status": 429}), _incident_body)
check("real incident 429: _status reads 429 off the actual error object",
      sheets._status(_incident_err) == 429, str(sheets._status(_incident_err)))
r = _FakeReq([_incident_err, _incident_err, {"ok": 1}])
check("real incident 429 (W96 idempotent write-back) now retries -> recovers",
      sheets._execute(r, idempotent=True) == {"ok": 1} and r.calls == 3, str(r.calls))

# Retry-After clamp: an absurd server value is bounded to one quota window,
# never honored verbatim (would otherwise hang the run past its job timeout).
r = _FakeReq([_httperr(429, retry_after=120), {"ok": 1}]); _waited = []
_orig_sleep = sheets.time.sleep; sheets.time.sleep = lambda s: _waited.append(s)
sheets._execute(r, idempotent=True); sheets.time.sleep = _orig_sleep
check("execute clamps absurd Retry-After to MAX_RETRY_AFTER_S", _waited == [sheets.MAX_RETRY_AFTER_S], str(_waited))

# Retry observability: reset -> two 429 -> success accounts retries/backoff/status.
sheets.reset_retry_stats()
sheets._execute(_FakeReq([_httperr(429), _httperr(429), {"ok": 1}]), idempotent=True)
st = sheets.snapshot_retry_stats()
check("stats count retries", st["retries"] == 2, str(st["retries"]))
check("stats by_status keys on HTTP status", st["by_status"] == {"429": 2}, str(st["by_status"]))
check("stats accumulate backoff_s", st["backoff_s"] > 0, str(st["backoff_s"]))
sheets.reset_retry_stats()
sheets._execute(_FakeReq([ConnectionResetError("x"), {"ok": 1}]), idempotent=True)
check("stats key transport errors by exception name",
      sheets.snapshot_retry_stats()["by_status"] == {"ConnectionResetError": 1},
      str(sheets.snapshot_retry_stats()["by_status"]))

# Near-miss detector: max_single_call tracks the worst single call, so a call
# that came within one retry of exhausting is visible even if total volume is low.
sheets.reset_retry_stats()
sheets._execute(_FakeReq([_httperr(429)] * (sheets.MAX_RETRIES - 1) + [{"ok": 1}]), idempotent=True)
check("near-miss max_single_call tracks worst call",
      sheets.snapshot_retry_stats()["max_single_call"] == sheets.MAX_RETRIES - 1,
      str(sheets.snapshot_retry_stats()["max_single_call"]))

# snapshot is a defensive copy: mutating it must not corrupt live stats.
sheets.reset_retry_stats(); _snap = sheets.snapshot_retry_stats(); _snap["by_status"]["999"] = 1
check("snapshot_retry_stats returns a defensive copy", sheets.snapshot_retry_stats()["by_status"] == {})

print()
print(f"{'ALL PASS' if not fails else 'FAILURES: ' + str(fails)}")
sys.exit(1 if fails else 0)
