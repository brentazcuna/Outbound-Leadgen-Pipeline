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
import sys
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
                         ver_enabled=True, undecided=0):
    """Run main.daily() with all stages mocked. `inject` (or None) is called
    inside a mocked stage to simulate Sheets retry pressure. `b1=True` makes the
    mocked verifier trip B1 (a breaker that latches without crashing).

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
    main.config_mod.load = lambda: _Cfg()
    main.queue_sync.run = lambda: {"unresolved": [], "consistency_flags": [],
                                   "scored_updated": 0, "undecided": undecided}

    # Lanes are data now: patch LANES, not TIER1/TIER2. b7_ceiling() derives from
    # whatever we put here, so a 1-query lane at maxPosts 20 gives a ceiling of
    # int(20 * 1.35) = 27 -- small enough to cross deliberately in a test.
    main.apify_client.LANES = [(lb, q, ov) for lb, q, ov, _, _ in lanes]
    items_by_ds, ds_lane_idx, seen_overrides = {}, {}, []
    # main.py now runs each lane through the REAL apify_client.scrape_lane
    # (P82), which can call run_scrape up to TWICE per lane: once, and then
    # once more IF the fake items below don't carry a `query.search` that
    # matches every one of the lane's queries (production's per-query empty-
    # return detection). `_lane_ptr` tracks which lane in `lanes` the NEXT
    # fresh (non-retry) call belongs to; `_retry_expected` is set the moment
    # a lane's first call comes back with zero items (every query in that
    # lane genuinely reads as missing) and is what routes the very next call
    # back to the SAME lane's slot instead of walking off the end of `lanes`.
    _lane_ptr = [0]
    _retry_expected = [False]

    def fake_run_scrape(queries, overrides=None, timeout_s=1800):
        seen_overrides.append(overrides)
        if _retry_expected[0]:
            _retry_expected[0] = False
            idx = _lane_ptr[0]
            _lane_ptr[0] += 1
            ds = f"ds-{idx}-retry"
            # This fake never "recovers" a retry -- scenarios that care about
            # recovery live in tests_logic.py's offline scrape_lane fixtures,
            # which drive the real function directly instead of through this
            # whole-cycle harness.
            items_by_ds[ds] = 0
            ds_lane_idx[ds] = idx
            return {"finishedAt": lanes[idx][3], "defaultDatasetId": ds}
        # Keyed on the lane pointer, which advances once per LANE (not once
        # per run_scrape call): two lanes sharing a query list would silently
        # both resolve to the first lane's dataset and timestamp, and a
        # scenario built that way would pass while testing nothing.
        idx = _lane_ptr[0]
        ds = f"ds-{idx}"
        n = lanes[idx][4]
        items_by_ds[ds] = n
        ds_lane_idx[ds] = idx
        if n == 0:
            # Every item this lane will ever produce is 0, so the fake
            # fetch_items below cannot attribute anything to any of this
            # lane's queries -- scrape_lane will see them all as missing and
            # retry exactly once, matching production's own policy.
            _retry_expected[0] = True
        else:
            _lane_ptr[0] += 1
        return {"finishedAt": lanes[idx][3], "defaultDatasetId": ds}

    def fake_fetch_items(ds):
        n = items_by_ds.get(ds, 0)
        idx = ds_lane_idx.get(ds, 0)
        # Tag every item with the lane's OWN first query as query.search, the
        # same field production's scrape_lane reads via _dig -- so a lane
        # that actually returned rows is never mistaken for one whose query
        # came back empty. Scenarios here only ever configure single-query
        # lanes, so "first query" is unambiguous.
        q = lanes[idx][1][0] if lanes[idx][1] else "q"
        return [{"n": k, "query": {"search": q}} for k in range(n)]

    main.apify_client.run_scrape = fake_run_scrape
    main.apify_client.fetch_items = fake_fetch_items
    # main.py now calls map_record(i, query_fallback) with a lane-derived
    # fallback string (P80) -- accept the extra arg without using it, since
    # no scenario here asserts on the fallback value itself.
    main.apify_client.map_record = lambda i, query_fallback="": i

    # trip_breaker writes to the Config tab via sheets. It was previously
    # unmocked and safe only because B7 never fired at 0 records; the moment a
    # scenario trips B7 it must not reach the network.
    tripped = []
    main.config_mod.trip_breaker = lambda bid, detail: tripped.append((bid, detail))

    spy = {"called": False}

    def fake_scoring_run(records, scrape_time, cfg):
        spy.update(called=True, records=len(records), scrape_time=scrape_time)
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

    def fake_generation_run(cfg):
        gen_calls.append(cfg)
        return {"generated": 7, "dropped": [], "gist_flagged": 0,
                "inflight_skipped": [], "mirror_exceptions": [],
                "expired_marked": 3}

    main.generation.run = fake_generation_run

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
check("I gate ON: the real generated count reaches Run_Log",
      appended.get("counts", {}).get("generated") == 7, str(appended.get("counts")))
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

print()
print(f"{'ALL PASS' if not fails else 'FAILURES: ' + str(fails)}")
sys.exit(1 if fails else 0)
