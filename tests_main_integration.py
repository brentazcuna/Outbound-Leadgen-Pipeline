"""Integration test for main.daily()'s retry-observability wiring.

Unlike tests_logic.py (pure functions), this drives the REAL main.daily()
control flow with every external stage mocked, so the finally-block wiring is
actually executed rather than only inspected:
  - reset_retry_stats() is called at cycle start (stale stats don't leak in),
  - Sheets retry pressure accumulated DURING the cycle (via the real
    sheets._execute) is read back in the finally,
  - the retry-pressure Notes line is appended only when retries occurred,
  - the near-miss run_log.alert fires only when a single write nearly
    exhausted its budget.
No network, no sheets, no credits: the only "Sheets calls" are mock requests
driven through the real sheets._execute.
Run: python3 tests_main_integration.py
"""
import os
import sys
import types
sys.path.insert(0, ".")
import httplib2
from googleapiclient.errors import HttpError
from src import main, sheets

fails = []
def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond: fails.append(name)


class _FakeCfg:
    pipeline_enabled = True
    breaker_tripped = ""
    verifier_version = "verifier_v1"
    # Mirrors the real Config default. Every pre-existing scenario relies on
    # Stage 3 running, so a wrong default here would silently gut them.
    generation_enabled = True
    # [#433] main.daily() paces generation with limit=cfg.daily_post_cap. A
    # DISTINCTIVE value (not the production 25) so the gate-ON assertion proves
    # the limit is wired FROM the cap, not a hardcoded constant that happens to
    # match.
    daily_post_cap = 17
    # Same reasoning, Stage 4: every pre-existing scenario relies on the
    # verifier having run (no skip note, counts populated), so this must
    # default True or every scenario before Scenario K would silently change
    # meaning the day this gate was added.
    verifier_enabled = True


def _httperr(code):
    return HttpError(httplib2.Response({"status": code}), b'{"error":{}}')

class _FakeReq:
    def __init__(self, seq): self.seq = list(seq); self.calls = 0
    def execute(self):
        self.calls += 1; item = self.seq.pop(0)
        if isinstance(item, BaseException): raise item
        return item

def _drive_retries(per_call_retry_counts):
    """Accumulate real sheets retry stats exactly as a stage's writes would:
    each element N = one _execute call that 429s N times then succeeds."""
    for n in per_call_retry_counts:
        sheets._execute(_FakeReq([_httperr(429)] * n + [{"ok": 1}]), idempotent=True)


_DEFAULT_LANES = [("A: test lane", ["q"], {"authorsIndustryId": ["67"]},
                   "2026-07-20T12:00:00Z", 0)]


def run_daily_capturing(inject, *, b1=False, lanes=None, gen_enabled=True,
                         ver_enabled=True, undecided=0, pipeline_on=True,
                         breaker="", gen_summary=None,
                         inject_scoring=None, inject_generation=None,
                         raw_items=None, icp_run=None):
    """Run main.daily() with all stages mocked. `inject` (or None) is called
    inside a mocked stage to simulate Sheets retry pressure. `b1=True` makes the
    mocked verifier trip B1 (a breaker that latches without crashing).

    `pipeline_on=False` / `breaker="..."` drive the two preflight() gates, which
    run BEFORE the try/finally: either raises SystemExit and NO Run_Log is
    written, so a preflight scenario reads `appended` for the ABSENCE of
    cycle_status, not for its value.

    `inject_scoring` / `inject_generation` (#280) mirror `inject` (which runs
    inside the verifier fake) but run inside the scoring / generation fakes
    instead -- so a test can seed a DISTINCT claude_api token usage per
    stage and prove main.daily()'s three snapshot boundaries are actually
    tight around each stage's own call, not smeared across stages.

    `gen_summary` (a dict) overrides what the mocked generation.run() returns,
    merged over the default contract. It is how the Stage-3 observability notes
    -- dropped / gist_flagged / inflight_skipped / mirror_exceptions /
    family_note / p36_note -- are driven non-empty so main.py's per-field note
    wiring is actually exercised rather than only its two always-present keys.

    `lanes` is a list of (label, queries, overrides, finishedAt, n_items) and
    replaces apify_client.LANES for the run, so the lane loop, the per-lane
    overrides, the scrape_time max and the derived B7 ceiling are all exercised
    against a real (small) configuration rather than a hardcoded threshold.

    Returns (append_kwargs, alert_calls, exit_code) where exit_code is None on a
    normal return or the SystemExit code when a breaker forced a non-zero exit.
    Extra observations ride on append_kwargs under underscore keys, the same
    convention as _order: _spy (what scoring.run received), _tripped
    (config_mod.trip_breaker calls) and _overrides (what each lane passed)."""
    lanes = _DEFAULT_LANES if lanes is None else lanes
    appended, alerts = {}, []
    order = []  # records the sequence of append vs exit, to prove log-before-exit
    sheets.time.sleep = lambda s: None  # no real waits

    class _Cfg(_FakeCfg):
        generation_enabled = gen_enabled
        verifier_enabled = ver_enabled
        pipeline_enabled = pipeline_on
        breaker_tripped = breaker
    main.config_mod.load = lambda: _Cfg()
    main.queue_sync.run = lambda: {"unresolved": [], "consistency_flags": [],
                                   "scored_updated": 0, "undecided": undecided}
    # Auto ICP non-replier lane: off unless a test supplies its own run().
    main.icp_autoconnect.run = icp_run or (lambda cfg: {"disabled": True})

    # Lanes are data now: patch LANES, not TIER1/TIER2. b7_ceiling() derives from
    # whatever we put here, so a 1-query lane at maxPosts 20 gives a ceiling of
    # int(20 * 1.35) = 27 -- small enough to cross deliberately in a test.
    main.apify_client.LANES = [(lb, q, ov) for lb, q, ov, _, _ in lanes]
    # --- THE SCRAPE FAKE LIVES AT THE TRANSPORT, NOT AT THE SEAM -----------
    # This harness used to substitute apify_client.run_scrape/fetch_items and
    # SIMULATE scrape_lane's control flow to decide what each call should
    # return -- it carried a `_lane_ptr` and a `_retry_expected` flag that
    # encoded "a lane whose first call is empty will be retried next". That is
    # a copy of the function under test, living in the test, and it behaved
    # exactly as a copy does: when P85 added batching, this fake HAD TO BE
    # UPDATED to keep the whole-cycle test passing. A fake that must change
    # when the real function changes is pinning nothing; it drifts along with
    # it.
    #
    # So it now fakes the HTTP transport instead -- `requests`, one level
    # below anything apify_client does -- and answers each call from the URL
    # it was given. Batching, retry, the finished_at max and the per-query
    # empty-return detection are all the REAL code, running for real, and a
    # future change to any of them needs no edit here. tests_logic.py keeps
    # its internal-seam fixtures for apify_client's own unit tests; that is
    # what an internal seam is for, and this is what a whole-cycle test is
    # for.
    # What each lane's overrides looked like ON THE WIRE. The old fake
    # recorded the `overrides` ARGUMENT handed to run_scrape, which proved the
    # argument was passed and nothing about whether it survived the merge into
    # BASE_INPUT. Reading it back off the actual payload proves both.
    seen_overrides = []

    # A lane is identified by its FIRST query, because that is what the
    # payload carries and there is no lane label on the wire. Two lanes
    # sharing a query list would therefore be genuinely ambiguous -- the old
    # fake resolved that silently to the first lane and any scenario built
    # that way passed while testing nothing, so refuse it out loud instead.
    _first_queries = [q[0] if q else "" for _lb, q, *_r in lanes]
    assert len(set(_first_queries)) == len(_first_queries), (
        "scenario lanes must have distinct first queries -- the transport fake "
        f"routes on them; got {_first_queries}")

    def _lane_of(queries):
        for i, first in enumerate(_first_queries):
            if first in queries:
                return i
        return 0

    class _Resp:
        def __init__(self, payload, status=200):
            self.status_code, self._payload = status, payload
        def json(self):
            return self._payload
        def raise_for_status(self):
            pass

    _runs = {}   # run id -> (lane index, dataset id)

    def _fake_request(method, url, **kw):
        if method == "POST" and "/runs" in url:
            payload = kw.get("json") or {}
            idx = _lane_of(payload.get("searchQueries") or [])
            seen_overrides.append({k: payload.get(k) for k in (lanes[idx][2] or {})})
            rid = f"run-{len(_runs)}"
            _runs[rid] = (idx, f"ds-{len(_runs)}")
            return _Resp({"data": {"id": rid, "status": "READY"}}, 201)
        if method == "GET" and "/datasets/" in url:
            ds = url.split("/datasets/")[1].split("/")[0]
            idx = next((i for i, d in _runs.values() if d == ds), 0)
            # Only the FIRST run for a lane returns rows. A retry returns
            # nothing, so a lane configured with 0 items reads as an empty
            # return on both attempts -- scenarios that care about RECOVERY
            # live in tests_logic.py's offline fixtures, driving the real
            # function directly rather than through a whole cycle.
            first_ds_for_lane = next(d for i, d in _runs.values() if i == idx)
            n = lanes[idx][4] if ds == first_ds_for_lane else 0
            if kw.get("params", {}).get("offset"):
                return _Resp([])
            # Tag every item with the lane's OWN first query as query.search,
            # the field production's scrape_lane reads via _dig -- so a lane
            # that actually returned rows is never mistaken for one whose
            # query came back empty.
            q = lanes[idx][1][0] if lanes[idx][1] else "q"
            batch = [{"n": k, "query": {"search": q}} for k in range(n)]
            # #354: a scenario may inject RAW items for a lane (keyed by lane
            # index) to exercise main.py's profile-lane attribution filter through
            # a whole cycle. They carry query.search too so scrape_lane's
            # empty-return detection still sees the lane's query answered.
            if raw_items:
                batch.extend(raw_items.get(idx, []))
            return _Resp(batch)
        raise AssertionError(f"unexpected Apify request: {method} {url}")

    def _fake_get(url, **kw):
        rid = url.rstrip("/").split("/")[-1]
        idx, ds = _runs[rid]
        return _Resp({"data": {"id": rid, "status": "SUCCEEDED",
                               "finishedAt": lanes[idx][3],
                               "defaultDatasetId": ds}})

    class _NoSleep:
        @staticmethod
        def time():
            return 0.0
        @staticmethod
        def sleep(_s):
            return None

    main.apify_client.requests = types.SimpleNamespace(
        request=_fake_request, get=_fake_get)
    main.apify_client.time = _NoSleep
    os.environ.setdefault("APIFY_TOKEN", "test-token")
    # main.py now calls map_record(i, query_fallback, lane_id) with a
    # lane-derived fallback string (P80) and the lane id (#296) -- accept both
    # extra args without using them, since no scenario here asserts on the
    # fallback value or the lane routing.
    main.apify_client.map_record = lambda i, query_fallback="", lane_id="": i

    # trip_breaker writes to the Config tab via sheets. It was previously
    # unmocked and safe only because B7 never fired at 0 records; the moment a
    # scenario trips B7 it must not reach the network.
    tripped = []
    main.config_mod.trip_breaker = lambda bid, detail: tripped.append((bid, detail))

    spy = {"called": False}

    def fake_scoring_run(records, scrape_time, cfg):
        spy.update(called=True, records=len(records), scrape_time=scrape_time)
        if inject_scoring:
            inject_scoring()
        return {}

    main.scoring.run = fake_scoring_run
    # Must mirror generation.run()'s real return contract -- including
    # inflight_skipped and expired_marked (#2B), which main.py surfaces in
    # Run_Log notes.
    # Counted, not just stubbed: the gate's contract is that Stage 3 is not
    # ENTERED, which a return-value assertion alone cannot distinguish from a
    # stage that ran and produced nothing. `generated` is deliberately non-zero
    # so a gated cycle's 0 cannot be mistaken for the mock's own default.
    gen_calls = []

    def fake_generation_run(cfg, limit=None):
        # [#433] main.daily() now paces generation with limit=cfg.daily_post_cap;
        # the fake must accept the kwarg or the real call site raises TypeError.
        gen_calls.append((cfg, limit))
        if inject_generation:
            inject_generation()
        summary = {"generated": 7, "dropped": [], "gist_flagged": 0,
                   "inflight_skipped": [], "mirror_exceptions": [],
                   "expired_marked": 3,
                   # [#433] real run() always returns these; default clean so the
                   # B4 branch stays dormant unless a scenario opts in via gen_summary.
                   "b4_tripped": False, "b4_detail": ""}
        if gen_summary:
            summary.update(gen_summary)
        return summary

    main.generation.run = fake_generation_run
    # [B, #319] main.daily() now paces the batch with generation.recommended_limit(
    # cfg) (reads recent survivor counts from Run_Log) instead of cfg.daily_post_cap
    # directly. Stub it to a DISTINCTIVE value (13, != daily_post_cap 17, != the
    # mock's generated 7) so the wiring assertion proves main.daily pipes
    # recommended_limit's RESULT into generation.run, not the cap or a hardcode.
    # The real pacing math (limit_from_survivors) is unit-tested in tests_logic.py.
    main.generation.recommended_limit = lambda cfg: 13

    # Counted for the same reason as generation: main.daily() writes Run_Log from
    # a `finally`, so a bug that abandons the cycle after Stage 3 still produces
    # a complete, OK-looking Run_Log row. Only "did Stage 4 actually run?"
    # distinguishes a pause from a silent truncation.
    # Note the asymmetry with fake_generation_run above: THAT fake is called
    # unconditionally and always does work, because main.py's gate for Stage 3
    # is a call-site `if cfg.generation_enabled:` around generation.run(). Stage
    # 4's gate is different -- it lives INSIDE the real verifier.run(), not at
    # main.py's call site (main.py calls verifier.run(cfg) unconditionally; see
    # src/verifier.py's run()). So under THIS harness, which replaces
    # main.verifier.run wholesale, ver_calls is 1 whether the gate is on or off
    # -- that is correct, not a bug to "fix" by having this fake re-implement
    # the gate. A prior attempt made the fake check cfg.verifier_enabled itself
    # and skip appending to ver_calls when off; that made the "verifier was not
    # called" assertion pass even after the real gate was deleted from
    # src/verifier.py, because the fake never depended on the real function at
    # all. The real gate is proven ONLY in tests_logic.py, against the real
    # src.verifier.run(). This harness proves main.py's wiring only -- it
    # cannot prove anything about code (verifier.run's body) that it replaces.
    #
    # What this fake CAN honestly mirror is verifier.run()'s OBSERVABLE return
    # contract: when the gate is off, the real function returns the fixed
    # empty-queue-shaped dict before doing any work. So this fake returns that
    # same fixed dict when ver_enabled is False, and separately records "did
    # real work" in ver_work_calls (as opposed to ver_calls, "was invoked at
    # all") so a test can tell the two apart.
    ver_calls = []
    ver_work_calls = []

    def fake_verifier_run(cfg):
        ver_calls.append(cfg)
        if not cfg.verifier_enabled:
            return {"pending": 0, "approved": 0, "rejected": 0, "kill_rate": 0.0,
                     "b1_tripped": False}
        ver_work_calls.append(cfg)
        if inject:
            inject()
        return {"approved": 0, "rejected": 1 if b1 else 0, "kill_rate": 1.0 if b1 else 0.0,
                "b1_tripped": b1, "reject_detail": ["Queue_ID 9 (X): test"] if b1 else []}
    main.verifier.run = fake_verifier_run

    main.run_log.alert = lambda subject, body: alerts.append((subject, body))
    def fake_append(**kwargs):
        appended.update(kwargs); order.append("append")
    main.run_log.append = fake_append

    # Pre-pollute stats so the clean-run assertion also proves reset-at-start works.
    sheets._retry_stats.update(retries=99, backoff_s=99.0, by_status={"429": 99}, max_single_call=99)

    exit_code = None
    crash = None
    try:
        main.daily()
    except SystemExit as e:
        exit_code = e.code
        order.append("exit")
    except BaseException as e:  # noqa: BLE001
        # A stage raising IS a real production path (Cycle_Status FAILED), but in
        # these scenarios it means the control flow under test never completed.
        # Recording it instead of letting it propagate is what makes a regression
        # report a clean FAIL: an uncaught raise here kills the interpreter and
        # every scenario after it, which reads as "no failures" to a grep.
        crash = f"{type(e).__name__}: {e}"
    appended["_order"] = order
    appended["_crash"] = crash
    appended["_gen_calls"] = len(gen_calls)
    # [#433] the limit main.daily() paced generation with (last call), or None.
    appended["_gen_limit"] = gen_calls[-1][1] if gen_calls else None
    appended["_ver_calls"] = len(ver_calls)
    appended["_ver_work_calls"] = len(ver_work_calls)
    appended["_spy"] = spy
    appended["_tripped"] = tripped
    appended["_overrides"] = seen_overrides
    return appended, alerts, exit_code


# --- Scenario A: clean run, no retries. Also proves reset-at-start clears the
#     pre-polluted stats (retries=99) so nothing leaks into a clean cycle. ---
appended, alerts, exit_code = run_daily_capturing(inject=None)
check("A clean run: status OK", appended.get("cycle_status") == "OK", str(appended.get("cycle_status")))
check("A clean run: reset cleared pre-polluted stats (no retry note)",
      "sheets retries" not in appended.get("notes", ""), appended.get("notes", ""))
check("A clean run: no near-miss alert", not any("near-miss" in s for s, _ in alerts), str(alerts))
check("A clean run: exits 0 (no breaker)", exit_code is None, str(exit_code))
check("A clean run: #2B expiry marks surfaced in Run_Log notes",
      "expired marked terminal: 3" in appended.get("notes", ""), appended.get("notes", ""))

# --- Scenario B: retry pressure, below near-miss. Two calls each needing one
#     retry -> retries=2, max_single_call=1. Note appended, NO alert. ---
appended, alerts, exit_code = run_daily_capturing(inject=lambda: _drive_retries([1, 1]))
check("B pressure: retry note appended with count",
      "sheets retries: 2" in appended.get("notes", ""), appended.get("notes", ""))
check("B pressure: by_status shown in note",
      "'429': 2" in appended.get("notes", ""), appended.get("notes", ""))
check("B pressure: NOT a near-miss -> no alert",
      not any("near-miss" in s for s, _ in alerts), str(alerts))
check("B pressure: retries alone do NOT exit non-zero (no breaker)", exit_code is None, str(exit_code))

# --- Scenario C: near-miss. One call needing MAX_RETRIES-1 retries -> the
#     single-call budget nearly exhausted. Note appended AND alert fired. ---
appended, alerts, exit_code = run_daily_capturing(inject=lambda: _drive_retries([sheets.MAX_RETRIES - 1]))
check("C near-miss: retry note appended",
      "sheets retries" in appended.get("notes", ""), appended.get("notes", ""))
near = [ (s, b) for s, b in alerts if "near-miss" in s ]
check("C near-miss: alert fired exactly once", len(near) == 1, str(alerts))
check("C near-miss: alert body reports the ratio",
      near and f"{sheets.MAX_RETRIES - 1}/{sheets.MAX_RETRIES}" in near[0][1],
      str(near))
check("C near-miss: cycle still logged OK (alert is non-latching)",
      appended.get("cycle_status") == "OK", str(appended.get("cycle_status")))
check("C near-miss: near-miss alert alone does NOT exit non-zero", exit_code is None, str(exit_code))

# --- Scenario D (#1 Part A): a breaker latches WITHOUT crashing (B1). The cycle
#     must (1) still write the Run_Log with Cycle_Status OK -- it did its job --
#     then (2) exit NON-ZERO so GitHub surfaces it. Log strictly BEFORE exit. ---
appended, alerts, exit_code = run_daily_capturing(inject=None, b1=True)
check("D breaker: Run_Log still written, Cycle_Status OK (bookkeeping done)",
      appended.get("cycle_status") == "OK", str(appended.get("cycle_status")))
check("D breaker: Breakers column records B1",
      "B1" in (appended.get("breakers") or ""), str(appended.get("breakers")))
check("D breaker: process exits NON-ZERO (GitHub failure notification fires)",
      exit_code not in (None, 0), str(exit_code))
check("D breaker: Run_Log was written BEFORE the non-zero exit (truth logged first)",
      appended.get("_order") == ["append", "exit"], str(appended.get("_order")))
check("D breaker: the B1 alert also fired", any(s == "B1 tripped" for s, _ in alerts), str(alerts))
# main.py appends the verifier's reject_detail to Run_Log notes (src/main.py:283)
# so the row names WHICH comment was killed, not merely that one was. Nothing
# else asserted this wiring; a mutation that dropped the append left every other
# D check green.
check("D breaker: the reject detail is recorded in Run_Log notes",
      "Queue_ID 9 (X): test" in appended.get("notes", ""), appended.get("notes", ""))

# --- Lane A scenarios (2026-07-27). The lane loop, the derived B7 ceiling, the
#     Run_Log lanes derivation and the scrape_time max, driven through the real
#     main.daily(). A 1-query lane at maxPosts 20 derives a ceiling of
#     int(20 * 1.35) = 27, so 40 items trip it and 20 do not. ---
_CEIL_1Q = int(1 * main.apify_client.BASE_INPUT["maxPosts"] * main.apify_client.B7_HEADROOM)

# --- Scenario E: B7 trips. The load-bearing assertion is that Stage 2 STILL RAN:
#     breaker_runbook.md's B7 triage reads this run's Scored Posts rows to decide
#     whether it was a busy day or a garbage flood, so an "efficiency" refactor
#     that halted here would silently break the documented resolve path. ---
_lane_over = [("A: code 67, literacy + mandate", ["q"], {"authorsIndustryId": ["67"]},
               "2026-07-20T12:00:00Z", _CEIL_1Q + 13)]
appended, alerts, exit_code = run_daily_capturing(inject=None, lanes=_lane_over)
check("E B7: SCORING STILL RAN after the trip (runbook triage needs the rows)",
      appended["_spy"]["called"] is True, str(appended["_spy"]))
check("E B7: scoring received every scraped record, not a truncated set",
      appended["_spy"]["records"] == _CEIL_1Q + 13, str(appended["_spy"]))
check("E B7: the cycle completed without raising (a halt here is the failure mode)",
      appended["_crash"] is None, str(appended["_crash"]))
check("E B7: the latch was written via trip_breaker",
      [b for b, _ in appended["_tripped"]] == ["B7"], str(appended["_tripped"]))
# Indexed defensively: if the trip did not happen, this must report a FAIL, not
# die on an IndexError and take every later scenario with it.
_detail = appended["_tripped"][0][1] if appended["_tripped"] else ""
check("E B7: the trip detail names the derived ceiling arithmetic",
      f"ceiling {_CEIL_1Q}" in _detail and "theoretical max" in _detail,
      _detail or "no trip was recorded")
check("E B7: Breakers column records B7", "B7" in (appended.get("breakers") or ""),
      str(appended.get("breakers")))
check("E B7: Cycle_Status still OK (bookkeeping completed)",
      appended.get("cycle_status") == "OK", str(appended.get("cycle_status")))
check("E B7: an alert fired (it was silent before 2026-07-27)",
      any(s == "B7 tripped" for s, _ in alerts), str([s for s, _ in alerts]))
check("E B7: exits NON-ZERO so GitHub surfaces it", exit_code not in (None, 0), str(exit_code))
check("E B7: Run_Log written BEFORE the non-zero exit",
      appended.get("_order") == ["append", "exit"], str(appended.get("_order")))

# --- Scenario F: one record under the ceiling -> no trip at all. Without this,
#     scenario E would pass against a breaker that fires on everything. ---
_lane_under = [("A: code 67, literacy + mandate", ["q"], {"authorsIndustryId": ["67"]},
                "2026-07-20T12:00:00Z", _CEIL_1Q)]
appended, alerts, exit_code = run_daily_capturing(inject=None, lanes=_lane_under)
check("F under ceiling: no breaker tripped", appended["_tripped"] == [], str(appended["_tripped"]))
check("F under ceiling: no B7 alert", not any(s == "B7 tripped" for s, _ in alerts), str(alerts))
check("F under ceiling: exits 0", exit_code is None, str(exit_code))
check("F under ceiling: lane overrides reached run_scrape",
      appended["_overrides"] == [{"authorsIndustryId": ["67"]}], str(appended["_overrides"]))

# --- Scenario G: the Run_Log lanes string is DERIVED. It was the literal
#     "Tier 1 + Tier 2" until 2026-07-27 and would have kept saying so forever. ---
_two = [("A: code 67, literacy + mandate", ["q"], {"authorsIndustryId": ["67"]},
         "2026-07-20T12:00:00Z", 1),
        ("B: code 69, RESA/ISD", ["q2"], {"authorsIndustryId": ["69"]},
         "2026-07-20T13:00:00Z", 1)]
appended, alerts, exit_code = run_daily_capturing(inject=None, lanes=_two)
check("G lanes: both lane labels appear in Run_Log",
      "A: code 67" in appended.get("lanes", "") and "B: code 69" in appended.get("lanes", ""),
      str(appended.get("lanes")))
check("G lanes: the stale literal is gone",
      "Tier 1 + Tier 2" not in appended.get("lanes", ""), str(appended.get("lanes")))
check("G lanes: each lane passed its OWN overrides",
      appended["_overrides"] == [{"authorsIndustryId": ["67"]}, {"authorsIndustryId": ["69"]}],
      str(appended["_overrides"]))
check("G lanes: records from both lanes were merged",
      appended["_spy"]["records"] == 2, str(appended["_spy"]))
# Same run, one lane: the string must CHANGE with the lane list, which is what
# distinguishes a derivation from a literal that happens to look right.
appended1, _, _ = run_daily_capturing(inject=None, lanes=_lane_under)
check("G lanes: the string changes when the lane list changes",
      appended1.get("lanes") != appended.get("lanes"),
      f"{appended1.get('lanes')!r} vs {appended.get('lanes')!r}")

# --- Scenario G2 (#354 Defect 2): main.py filters off-target profile items
#     (org-page + reshare) out of a real cycle BEFORE scoring, and surfaces the
#     drop count in Run_Log notes. Without this the filter wiring in main.py's
#     lane loop is uncovered -- deleting the list comprehension would pass every
#     other scenario. n=0 generated; three RAW items injected on one lane: one
#     own post (kept), one org-page post (null pubid, dropped), one reshare
#     (different pubid, dropped). ---
_tgt = "https://www.linkedin.com/in/jane-doe"
_pw_own = {"query": {"search": "q", "targetUrl": _tgt},
           "author": {"publicIdentifier": "jane-doe", "type": "profile"}}
_pw_org = {"query": {"search": "q", "targetUrl": _tgt},
           "author": {"publicIdentifier": None, "type": "company"}}
_pw_reshare = {"query": {"search": "q", "targetUrl": _tgt},
               "author": {"publicIdentifier": "someone-else", "type": "profile"}}
_pw_lane = [("A: profile watchlist", ["q"], {}, "2026-07-20T12:00:00Z", 0)]
appended, alerts, exit_code = run_daily_capturing(
    inject=None, lanes=_pw_lane,
    raw_items={0: [_pw_own, _pw_org, _pw_reshare]})
check("G2 #354: only the target's OWN post reaches scoring (org + reshare dropped)",
      appended["_spy"]["records"] == 1, str(appended["_spy"]))
check("G2 #354: the off-target drop count is surfaced in Run_Log notes",
      "dropped 2 off-target items" in appended.get("notes", "")
      and "org-page/reshare" in appended.get("notes", ""),
      appended.get("notes", ""))
# Control: a lane of purely keyword items (no query.targetUrl) drops nothing and
# emits no off-target note -- the filter is a no-op off the profile lanes.
appended_kw, _, _ = run_daily_capturing(inject=None, lanes=_lane_under)
check("G2 #354: keyword lane drops nothing and emits no off-target note",
      "off-target" not in appended_kw.get("notes", "")
      and appended_kw["_spy"]["records"] == _CEIL_1Q,
      appended_kw.get("notes", ""))

# --- Scenario H: scrape_time is the MAX across lanes, not the last one seen.
#     The later lane is deliberately FIRST, so the old overwrite-per-iteration
#     code would end up holding the EARLIER timestamp. scrape_time anchors
#     Engage_Before, so getting it wrong ages every row in the cycle. ---
_desc = [("A: later lane first", ["q"], {}, "2026-07-20T18:00:00Z", 1),
         ("B: earlier lane second", ["q2"], {}, "2026-07-20T06:00:00Z", 1)]
appended, alerts, exit_code = run_daily_capturing(inject=None, lanes=_desc)
check("H scrape_time: takes the MAX across lanes, not the last",
      appended["_spy"]["scrape_time"].isoformat() == "2026-07-20T18:00:00+00:00",
      str(appended["_spy"]["scrape_time"]))
check("H scrape_time: is timezone-aware (Engage_Before arithmetic depends on it)",
      appended["_spy"]["scrape_time"].tzinfo is not None,
      str(appended["_spy"]["scrape_time"]))

# --- Scenario I: the generation_enabled gate. An operator pause on Stage 3
#     ONLY -- the cycle must still scrape, still score, still log, and still
#     exit 0. The failure this guards against is a gate that quietly takes the
#     rest of the cycle down with it, which would cost the day's sourcing data
#     as well as the comments, i.e. exactly what setting pipeline_enabled FALSE
#     would have done and the reason this key exists separately. ---
appended, alerts, exit_code = run_daily_capturing(inject=None, gen_enabled=False)
check("I gate OFF: generation.run is never CALLED (not merely zero-returning)",
      appended["_gen_calls"] == 0, f"gen_calls={appended['_gen_calls']}")
check("I gate OFF: the cycle did not crash",
      appended["_crash"] is None, str(appended["_crash"]))
check("I gate OFF: the cycle still exits normally (a pause is not a breaker)",
      exit_code is None, f"exit_code={exit_code}")
check("I gate OFF: Cycle_Status stays OK",
      appended.get("cycle_status") == "OK", str(appended.get("cycle_status")))
# main.py serializes an empty breaker list to the literal "none", so `not
# breakers` would pass on a truthy string and prove nothing.
check("I gate OFF: no breaker latched",
      appended.get("breakers") == "none", str(appended.get("breakers")))
check("I gate OFF: no alert was sent (an operator pause is not news)",
      alerts == [], str(alerts))
check("I gate OFF: SCORING still ran -- the day's sourcing data is preserved",
      appended["_spy"]["called"] is True, str(appended["_spy"]))
# Added after a mutation test: a gate that `return`ed early survived every other
# assertion here, because Run_Log is written from a `finally` and so a truncated
# cycle still logs OK with scoring done. Stage 4 running is what distinguishes an
# operator pause from a silent abandonment of the rest of the cycle.
check("I gate OFF: Stage 4 (verifier) still ran -- the cycle was not truncated",
      appended["_ver_calls"] == 1, f"ver_calls={appended['_ver_calls']}")
check("I gate OFF: Run_Log still records generated, as 0",
      appended.get("counts", {}).get("generated") == 0,
      str(appended.get("counts")))
# Regen_Dropped (#319): a gated cycle reports 0, not blank/absent -- nothing was
# generated, so nothing could be dropped, and 0 is the honest reported value.
check("I gate OFF: Run_Log records dropped as 0 (#319)",
      appended.get("counts", {}).get("dropped") == 0,
      str(appended.get("counts")))
check("I gate OFF: the skip is stated in notes, not silent",
      "Stage 3 SKIPPED" in appended.get("notes", ""), appended.get("notes", ""))
# The Stage-3-only notes must vanish with the stage. Leaving "expired marked
# terminal: 3" in a gated cycle's Run_Log would assert bookkeeping that never
# happened -- the sweep lives inside generation.run.
check("I gate OFF: Stage-3 notes are absent (no bookkeeping is claimed)",
      "expired marked terminal" not in appended.get("notes", ""),
      appended.get("notes", ""))

# The ON case, to prove the gate is what moved and not something ambient.
appended, alerts, exit_code = run_daily_capturing(inject=None, gen_enabled=True)
check("I gate ON: generation.run IS called",
      appended["_gen_calls"] == 1, f"gen_calls={appended['_gen_calls']}")
# [B, #319] Generation is paced with generation.recommended_limit(cfg), NOT the
# raw daily cap. recommended_limit is stubbed to 13 (see the harness), distinct
# from daily_post_cap 17 and the mock's generated 7, so this fails for a mutant
# that drops the limit (None), hardcodes a number, or reverts to passing the cap
# directly. The pacing math itself is unit-tested in tests_logic.py.
check("I gate ON: generation.run is paced with generation.recommended_limit(cfg) (#319)",
      appended["_gen_limit"] == 13, f"gen_limit={appended['_gen_limit']}")
check("I gate ON: the real generated count reaches Run_Log",
      appended.get("counts", {}).get("generated") == 7, str(appended.get("counts")))
# Regen_Dropped (#319): main.daily pipes len(gen_summary["dropped"]) into counts.
# The mock returns dropped=[] (empty), so this cycle reports 0 -- proves the wire
# exists and computes the LENGTH, not that it forwards the list.
check("I gate ON: len(gen_summary['dropped']) reaches Run_Log as counts['dropped'] (#319)",
      appended.get("counts", {}).get("dropped") == 0, str(appended.get("counts")))
check("I gate ON: no skip note is written",
      "Stage 3 SKIPPED" not in appended.get("notes", ""), appended.get("notes", ""))

# --- Scenario J: prompt-cache accounting reaches Run_Log. A cache WRITE costs
#     1.25x base input against a read's 0.1x, so "cache present but never read"
#     is more expensive than no cache at all. The whole point of the note is
#     that this is visible rather than inferred -- which means the wiring in
#     main.daily(), not just the formatter, has to be proven.
from src import claude_api as _ca  # noqa: E402

# Every stage is mocked here, so _send() never fires and the accumulator stays
# at zero. That is the honest silent case: no API call, nothing to report.
appended, alerts, exit_code = run_daily_capturing(inject=None)
check("J cache: no note when the cycle made no API calls",
      "cache:" not in appended.get("notes", ""), appended.get("notes", ""))

# inject() runs inside Stage 4, i.e. after daily()'s reset_cache_stats() and
# before the note is assembled -- so seeding here proves the reset does not
# also wipe real in-cycle usage.
def _seed_cache():
    class _U:
        cache_read_input_tokens, cache_creation_input_tokens = 1_700_000, 29_100
        input_tokens, output_tokens = 4_200, 31_000
    _ca._note_usage("SEEDED-SYSTEM-PROMPT", _U())

appended, alerts, exit_code = run_daily_capturing(inject=_seed_cache)
_n = appended.get("notes", "")
check("J cache: the note reaches Run_Log when calls were made", "cache: 1 calls" in _n, _n)
check("J cache: the hit rate is reported", "98% hit" in _n, _n)
check("J cache: token figures are carried", "1.70M read" in _n and "29.1K write" in _n, _n)
check("J cache: the note survives alongside the other notes",
      "expired marked terminal: 3" in _n, _n)
check("J cache: a seeded cycle still exits 0", exit_code is None, str(exit_code))
_ca.reset_cache_stats()

# --- Scenario K: the verifier_enabled gate. An operator pause on Stage 4
#     ONLY -- the cycle must still scrape, still score, still generate, still
#     sync, still log, and still exit 0. The failure this guards against is a
#     gate that quietly takes the rest of the cycle down with it, which would
#     cost the day's queue sync as well as the verifier decisions, i.e.
#     exactly what setting pipeline_enabled FALSE would have done and the
#     reason this key exists separately. ---
appended, alerts, exit_code = run_daily_capturing(inject=None, ver_enabled=False)
check("K gate OFF: the cycle did not crash",
      appended["_crash"] is None, str(appended["_crash"]))
check("K gate OFF: the cycle still exits normally (a pause is not a breaker)",
      exit_code is None, f"exit_code={exit_code}")
check("K gate OFF: Cycle_Status stays OK",
      appended.get("cycle_status") == "OK", str(appended.get("cycle_status")))
# main.py serializes an empty breaker list to the literal "none", so `not
# breakers` would pass on a truthy string and prove nothing.
check("K gate OFF: no breaker latched",
      appended.get("breakers") == "none", str(appended.get("breakers")))
check("K gate OFF: no alert was sent (an operator pause is not news)",
      alerts == [], str(alerts))
# Guards against the empty-queue-shaped return dict drifting -- these keys must
# exist with no KeyError even though the verifier did no work this cycle.
check("K gate OFF: counts still carry verifier_approved/rejected/kill_rate, no KeyError",
      appended.get("counts", {}).get("verifier_approved") == 0
      and appended.get("counts", {}).get("verifier_rejected") == 0
      and appended.get("counts", {}).get("kill_rate") == 0.0,
      str(appended.get("counts")))
check("K gate OFF: the skip is stated in notes, not silent",
      "Stage 4 SKIPPED" in appended.get("notes", ""), appended.get("notes", ""))
# Added after a mutation test on the Stage 3 gate: a gate that `return`ed
# early survived every other assertion here, because Run_Log is written from
# a `finally` and so a truncated cycle still logs OK with sync done. Stage 5
# running is what distinguishes an operator pause from a silent abandonment
# of the rest of the cycle.
check("K gate OFF: Stage 5 (sync) still ran -- the cycle was not truncated",
      "synced" in appended.get("counts", {}), str(appended.get("counts")))
check("K gate OFF: Stage 3 (generation) still ran -- the pause is Stage-4-only",
      appended["_gen_calls"] == 1, f"gen_calls={appended['_gen_calls']}")
check("K gate OFF: the verifier fake did NO real work",
      appended["_ver_work_calls"] == 0, f"ver_work_calls={appended['_ver_work_calls']}")

# The ON case, to prove the gate is what moved and not something ambient.
appended, alerts, exit_code = run_daily_capturing(inject=None, ver_enabled=True)
check("K gate ON: no skip note is written",
      "Stage 4 SKIPPED" not in appended.get("notes", ""), appended.get("notes", ""))
check("K gate ON: the verifier fake DID real work",
      appended["_ver_work_calls"] == 1, f"ver_work_calls={appended['_ver_work_calls']}")

# --- Scenario K (undecided note): queue_sync's undecided count is reported in
#     notes only when non-zero -- 0 is the common healthy case and would
#     otherwise clutter every clean Run_Log row. ---
appended, alerts, exit_code = run_daily_capturing(inject=None, undecided=5)
check("K undecided: non-zero undecided count is reported in notes",
      "queue undecided: 5" in appended.get("notes", ""), appended.get("notes", ""))
appended, alerts, exit_code = run_daily_capturing(inject=None, undecided=0)
check("K undecided: zero undecided is NOT reported (reported only when non-zero)",
      "queue undecided" not in appended.get("notes", ""), appended.get("notes", ""))

# --- Scenario L: THE EMPTY-RETURN NOTE IS A LIVE INSTRUMENT. PIN ITS SHAPE. --
#     main.py builds this string out of what scrape_lane reports, and it is
#     the PRIMARY READ for two open measurements: it is how P85's batching
#     hypothesis was falsified (first-pass zeros 8-of-18 unbatched vs 11-of-18
#     batched, same 7 still empty) and how P86's three-cycle candidate-keyword
#     read is being taken. Nothing else in this repo records per-query
#     outcomes for a production cycle -- the alternative is reconstructing
#     them from an Apify bill days later, which has been done once and is not
#     a thing to rely on.
#
#     So the shape is pinned here, not just the fact that a note appears.
#     The scrape-seam refactor moved every one of these values from a
#     diagnostics dict onto a frozen ScrapeResult whose sequence fields are
#     TUPLES -- and a tuple interpolates as ('q',) where the list it replaced
#     interpolated as ['q']. That one-character difference would have silently
#     rewritten the instrument mid-measurement, with every other test still
#     green. This is the check that would have caught it.
_lane_empty = [("A: code 67, literacy + mandate", ["q"], {"authorsIndustryId": ["67"]},
                "2026-07-20T12:00:00Z", 0)]
appended, alerts, exit_code = run_daily_capturing(inject=None, lanes=_lane_empty)
_notes = appended.get("notes", "")
check("L empty-return note: the exact string main.py has always written, "
      "rendered from the REAL scrape_lane through the REAL transport",
      "apify lane 'A': 1 query returned 0 on the first call ['q'], retried once"
      "; still empty after retry: ['q']" in _notes, _notes)
check("L empty-return note: query lists render as LISTS, not tuples -- "
      "ScrapeResult carries them as tuples and ('q',) is not ['q']",
      "('q',)" not in _notes, _notes)
check("L empty-return note: singular 'query' for one, not 'queries'",
      "1 query returned" in _notes and "1 queries" not in _notes, _notes)

# A lane that returns rows writes NO note at all -- silence is the common case
# and a note on every clean cycle would bury the one that matters.
appended, alerts, exit_code = run_daily_capturing(inject=None, lanes=_lane_under)
check("L empty-return note: a lane that returned rows writes no note "
      "(silent when nothing was missing -- the common case)",
      "returned 0 on the first call" not in appended.get("notes", ""),
      appended.get("notes", ""))

# --- Scenario M: preflight, the FIRST gate in daily() and until now the only
#     branch of it with zero whole-cycle coverage. preflight() runs BEFORE the
#     try/finally, so both of its exits raise SystemExit and NO Run_Log is
#     written -- a latched breaker or a disabled pipeline must not even leave a
#     row claiming a cycle ran. The load-bearing assertion in each is the
#     ABSENCE of cycle_status, which a gate moved inside the try (where the
#     finally would still log) would flip. ---
appended, alerts, exit_code = run_daily_capturing(inject=None, pipeline_on=False)
check("M pipeline off: exits (SystemExit) rather than running the cycle",
      exit_code not in (None, 0), str(exit_code))
check("M pipeline off: NO Run_Log row written (preflight is before the finally)",
      "cycle_status" not in appended, str(appended.get("cycle_status")))
check("M pipeline off: it is not an error, so no alert is sent",
      alerts == [], str(alerts))

appended, alerts, exit_code = run_daily_capturing(inject=None, breaker="B5 hand-latched")
check("M breaker latch: exits (SystemExit) rather than running the cycle",
      exit_code not in (None, 0), str(exit_code))
check("M breaker latch: NO Run_Log row written (preflight is before the finally)",
      "cycle_status" not in appended, str(appended.get("cycle_status")))
check("M breaker latch: the latch is alerted (unlike a plain pipeline pause)",
      any(s == "Cycle blocked by breaker latch" for s, _ in alerts), str(alerts))
check("M breaker latch: the alert body carries the latch reason",
      any(b == "B5 hand-latched" for _, b in alerts), str(alerts))

# --- Scenario N: the Stage-3 observability notes. main.py renders SIX optional
#     generation.run() fields into Run_Log notes, each behind its own `if`
#     (src/main.py:238-259). Every pre-existing scenario left all six empty, so
#     the default fake returned []/0 for them and not one of the six branches
#     was ever executed -- a mutation deleting any single append survived the
#     whole suite. Driven all-non-empty here, each distinct substring pins one
#     branch, so removing any one fails exactly one check. ---
_gs = {"dropped": ["QID 5"], "gist_flagged": 2, "inflight_skipped": ["QID 6"],
       "mirror_exceptions": ["P35: QID 7"], "family_note": "closer-hist 3/1/1",
       "p36_note": "len cluster 2"}
appended, alerts, exit_code = run_daily_capturing(inject=None, gen_summary=_gs)
_n = appended.get("notes", "")
check("N stage-3 notes: dropped-after-regen rendered",
      "dropped after regen: ['QID 5']" in _n, _n)
# Regen_Dropped (#319): the SAME gen_summary["dropped"] (one row) reaches
# counts["dropped"] as its LENGTH (1), not the list -- the note keeps the row
# detail, the column keeps the count. A mutant forwarding the list fails here.
check("N Regen_Dropped: counts['dropped'] is len(dropped)==1, not the list (#319)",
      appended.get("counts", {}).get("dropped") == 1, str(appended.get("counts")))
check("N stage-3 notes: gist-flagged count rendered",
      "gist-flagged rows skipped: 2" in _n, _n)
check("N stage-3 notes: regen-guard skip rendered (a lost write-back, not noise)",
      "regen guard skipped: ['QID 6']" in _n, _n)
check("N stage-3 notes: P35 mirror exceptions rendered",
      "P35 mirror exceptions: ['P35: QID 7']" in _n, _n)
check("N stage-3 notes: P59 closer histogram rendered",
      "P59 closers: closer-hist 3/1/1" in _n, _n)
check("N stage-3 notes: P36 length clustering rendered",
      "P36 length clustering: len cluster 2" in _n, _n)
check("N stage-3 notes: the cycle still exits 0 (these are observability, not faults)",
      exit_code is None, str(exit_code))

# --- Scenario N2 (#433): B4 regeneration exhaustion is now a NON-LATCHING ALERT.
#     A >50% drop used to raise from generation.run() and abort the cycle before
#     Stage 4/5, stranding the clean survivors unverified and halting posting with
#     it (ET 2026-09-09..10). Now main.daily reads b4_tripped, alerts + notes, and
#     lets the verifier/sync run. Load-bearing: the cycle does NOT crash, Stage 4
#     STILL RAN (so survivors reach verify/sync and become postable), the alert
#     fired, and B4 is NOT in the Breakers column -- appending it there would trip
#     the end-of-cycle SystemExit and read as a latch that halts the poster, the
#     exact outcome #433 removes. A mutant that re-raises in generation.run() fails
#     the no-crash + Stage-4 checks; one that appends B4 to breakers fails the last
#     two (breakers-clean + exit-0). ---
_b4gs = {"b4_tripped": True,
         "b4_detail": "B4: regeneration exhaustion dropped 13 of 25 comments "
                      "after queueing 12 survivors; rule split: P57 x9"}
appended, alerts, exit_code = run_daily_capturing(inject=None, gen_summary=_b4gs)
check("N2 B4: cycle did NOT crash (generation.run no longer raises on >50% drop)",
      appended.get("_crash") is None, str(appended.get("_crash")))
check("N2 B4: Stage 4 STILL RAN (survivors reach verify/sync, not stranded)",
      appended.get("_ver_calls") == 1, str(appended.get("_ver_calls")))
check("N2 B4: the B4 alert fired",
      any(s == "B4 regeneration exhaustion" for s, _ in alerts), str(alerts))
check("N2 B4: the histogram detail is recorded in Run_Log notes",
      "dropped 13 of 25" in appended.get("notes", ""), appended.get("notes", ""))
check("N2 B4: B4 is NOT in the Breakers column (non-latching -- must not halt the poster)",
      "B4" not in (appended.get("breakers") or ""), str(appended.get("breakers")))
check("N2 B4: cycle exits 0 (alert, not a halt)",
      exit_code is None, str(exit_code))

# --- Scenario O: the apify-retries note. The sheets-retry note is exercised to
#     death (scenarios B/C); its apify twin (src/main.py:323-330) had no
#     coverage at all. Drive the apify accumulator the same way _drive_retries
#     drives the sheets one -- through the module's own _count_retry, after
#     daily()'s reset -- and assert the finally renders it. The paired negative
#     (no sheets-retry note here) proves this is the apify branch, not sheets
#     bleeding through. ---
def _drive_apify_retries():
    main.apify_client._count_retry("429", 0.5)
    main.apify_client._count_retry("429", 0.5)

appended, alerts, exit_code = run_daily_capturing(inject=_drive_apify_retries)
_n = appended.get("notes", "")
check("O apify retries: the note is rendered with its count and by_status",
      "apify retries: 2" in _n and "'429': 2" in _n, _n)
check("O apify retries: the SHEETS note is silent (this is the apify branch)",
      "sheets retries" not in _n, _n)
check("O apify retries: retries alone do not exit non-zero (no breaker)",
      exit_code is None, str(exit_code))
main.apify_client.reset_retry_stats()

# --- Scenario P (#280): Anthropic per-stage costs. main.daily() snapshots
#     claude_api's accumulator TIGHTLY around each of the three model-calling
#     stages (scoring, generation, verifier) and prices the delta. Proving
#     this needs a DISTINCT token profile seeded inside each stage's own
#     fake -- if the snapshot boundaries were not tight (e.g. one snapshot
#     taken too early/late, or a stage's tokens leaking into the next
#     stage's delta), the wrong stage's cost would move and this scenario
#     would catch it; a single shared profile across all three stages could
#     not distinguish "attributed correctly" from "attributed to the wrong
#     stage but the total came out the same by coincidence".
from src import pricing as _pricing_mi  # noqa: E402


def _mk_usage(read, write, uncached, out):
    class _U:
        cache_read_input_tokens = read
        cache_creation_input_tokens = write
        input_tokens = uncached
        output_tokens = out
    return _U()


_P_SCORING = {"read": 100_000, "write": 0, "uncached": 1_000, "out": 2_000}
_P_GEN = {"read": 200_000, "write": 1_000, "uncached": 500, "out": 1_000}
_P_VERIFIER = {"read": 50_000, "write": 0, "uncached": 250, "out": 500}


def _p_inject_scoring():
    _ca._note_usage("P280-SCORING-SYS", _mk_usage(**_P_SCORING))


def _p_inject_generation():
    _ca._note_usage("P280-GENERATION-SYS", _mk_usage(**_P_GEN))


def _p_inject_verifier():
    _ca._note_usage("P280-VERIFIER-SYS", _mk_usage(**_P_VERIFIER))


_expect_scoring = _pricing_mi.price_snapshot(_P_SCORING)
_expect_generation = _pricing_mi.price_snapshot(_P_GEN)
_expect_verifier = _pricing_mi.price_snapshot(_P_VERIFIER)

appended, alerts, exit_code = run_daily_capturing(
    inject=_p_inject_verifier, inject_scoring=_p_inject_scoring,
    inject_generation=_p_inject_generation)
check("P per-stage costs: scoring_cost attributes ONLY the scoring-stage "
      "tokens, priced through the real pricing.price_snapshot",
      abs(appended.get("scoring_cost", -1) - _expect_scoring) < 1e-9,
      appended.get("scoring_cost"))
check("P per-stage costs: generation_cost attributes ONLY the "
      "generation-stage tokens (repair shares this call site, no separate "
      "boundary to snapshot)",
      abs(appended.get("generation_cost", -1) - _expect_generation) < 1e-9,
      appended.get("generation_cost"))
check("P per-stage costs: verifier_cost attributes ONLY the verifier-stage "
      "tokens",
      abs(appended.get("verifier_cost", -1) - _expect_verifier) < 1e-9,
      appended.get("verifier_cost"))
check("P per-stage costs: no cross-stage bleed -- each cost differs from "
      "the OTHER two stages' expected figures, so a mutation that swapped "
      "two deltas would fail this, not pass it by coincidence",
      len({round(appended.get("scoring_cost", 0), 6),
           round(appended.get("generation_cost", 0), 6),
           round(appended.get("verifier_cost", 0), 6)}) == 3,
      (appended.get("scoring_cost"), appended.get("generation_cost"),
       appended.get("verifier_cost")))
check("P per-stage costs: apify_cost is 0.0 in this harness (the fake Apify "
      "transport reports no vendor usage) -- proves cost_total below is not "
      "silently absorbing an apify figure into a stage cost",
      appended.get("apify_cost") == 0.0, appended.get("apify_cost"))
_ca.reset_cache_stats()

# --- Scenario Q: the generation_enabled gate leaves cost_generation at 0.0,
#     not None/blank -- a stage that made no calls this cycle genuinely cost
#     $0 (see run_log.append's docstring), and the OTHER two stages' costs
#     are undisturbed by the gate. ---
appended, alerts, exit_code = run_daily_capturing(
    inject=_p_inject_verifier, inject_scoring=_p_inject_scoring,
    gen_enabled=False)
check("Q gen gate OFF: generation_cost is 0.0 (stage never ran, real $0 -- "
      "not None, not left for run_log.append to guess at)",
      appended.get("generation_cost") == 0.0, appended.get("generation_cost"))
check("Q gen gate OFF: scoring_cost and verifier_cost are unaffected by the "
      "gate -- still attribute their own tokens normally",
      abs(appended.get("scoring_cost", -1) - _expect_scoring) < 1e-9
      and abs(appended.get("verifier_cost", -1) - _expect_verifier) < 1e-9,
      (appended.get("scoring_cost"), appended.get("verifier_cost")))
_ca.reset_cache_stats()

# --- Scenario R (#282): the cost_per_post PARTIAL marker survives the notes
#     cap. main.daily() no longer appends the marker to the notes list (where a
#     verbose cycle's diagnostics overflow 2000 chars and truncate it away); it
#     PINS the marker via run_log.compose_notes. This drives a partial-window
#     result together with a >2000-char diagnostic note and proves the marker
#     lands in the WRITTEN row. ---
_r_o_rate = main.run_log.cost_per_post_rate
_r_o_recent = main.run_log.recent_cost_totals
_r_o_gv = main.sheets.get_values
try:
    # Force the partial branch: a rate is present, days_with_cost=1 (< window).
    main.run_log.cost_per_post_rate = lambda *a, **k: (0.05, 1)
    main.run_log.recent_cost_totals = lambda *a, **k: []
    main.sheets.get_values = lambda *a, **k: []  # queue read succeeds, empty
    # A single mirror-exceptions note far larger than the cap, so the marker
    # would be truncated away under the old " | ".join(notes)[:2000].
    _r_gs = {"mirror_exceptions": ["x" * 100 for _ in range(40)]}
    appended, alerts, exit_code = run_daily_capturing(inject=None, gen_summary=_r_gs)
finally:
    main.run_log.cost_per_post_rate = _r_o_rate
    main.run_log.recent_cost_totals = _r_o_recent
    main.sheets.get_values = _r_o_gv
_r_notes = appended.get("notes", "")
check("R #282: the diagnostics alone overflow the cap in this cycle (so the "
      "old trailing-append marker WOULD have been truncated)",
      len("P35 mirror exceptions: " + str(_r_gs["mirror_exceptions"])) > main.run_log.NOTES_CAP)
check("R #282: the cost_per_post partial marker SURVIVES to the written notes "
      "cell, pinned past the overflowing diagnostics",
      _r_notes.endswith("cost_per_post partial (1-day window)")
      and len(_r_notes) <= main.run_log.NOTES_CAP, (len(_r_notes), _r_notes[-70:]))
check("R #282: the diagnostic notes are still present (truncated), not "
      "replaced by the marker",
      "P35 mirror exceptions:" in _r_notes
      and not _r_notes.startswith("cost_per_post partial"), _r_notes[:40])

# --- Auto ICP non-replier connect lane inside daily() (Derek 2026-09-30) -----
# The lane must be fail-soft: a top-level raise alerts and notes, and the cycle
# still logs OK and exits normally. And a lane that stamped rows reports them.
def _icp_raises(cfg):
    raise RuntimeError("sheets outage in icp lane")


_ia, _ialerts, _iexit = run_daily_capturing(inject=None, icp_run=_icp_raises)
check("ICP lane: a top-level raise does NOT fail the cycle (status OK)",
      _ia.get("cycle_status") == "OK", str(_ia.get("cycle_status")))
check("ICP lane: a top-level raise does NOT make daily() exit non-zero", _iexit is None, str(_iexit))
check("ICP lane: a top-level raise alerts with its own subject",
      any(s == "ICP auto-connect lane FAILED" for s, _ in _ialerts), str(_ialerts))
check("ICP lane: a top-level raise is written to the Run_Log notes",
      "icp auto-connect FAILED: RuntimeError" in _ia.get("notes", ""), _ia.get("notes", ""))

_ib, _ibalerts, _ = run_daily_capturing(inject=None, icp_run=lambda cfg: {
    "days": 4, "stamped": 2, "by_rank": main.icp_autoconnect.Counter({1: 1, 2: 1}),
    "by_account": main.icp_autoconnect.Counter({"Derek Luebbe": 2}), "errors": [], "stamped_rows": [540, 413]})
check("ICP lane: stamped rows are reported in the Run_Log notes",
      "icp auto-connect: 2 stamped ready (r1 x1, r2 x1; Derek x2) rows [540, 413]" in _ib.get("notes", ""),
      _ib.get("notes", ""))
check("ICP lane: a clean stamping run raises no ICP alert",
      not any("ICP" in s for s, _ in _ibalerts), str(_ibalerts))
_ic, _, _ = run_daily_capturing(inject=None)
check("ICP lane: a disabled/idle lane adds nothing to the notes",
      "icp auto-connect" not in _ic.get("notes", ""), _ic.get("notes", ""))

print()
print(f"{'ALL PASS' if not fails else 'FAILURES: ' + str(fails)}")
sys.exit(1 if fails else 0)
