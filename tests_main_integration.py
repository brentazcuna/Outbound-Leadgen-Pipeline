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


def run_daily_capturing(inject, *, b1=False, lanes=None):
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

    main.config_mod.load = lambda: _FakeCfg()
    main.queue_sync.run = lambda: {"unresolved": [], "consistency_flags": [], "scored_updated": 0}

    # Lanes are data now: patch LANES, not TIER1/TIER2. b7_ceiling() derives from
    # whatever we put here, so a 1-query lane at maxPosts 20 gives a ceiling of
    # int(20 * 1.35) = 27 -- small enough to cross deliberately in a test.
    main.apify_client.LANES = [(lb, q, ov) for lb, q, ov, _, _ in lanes]
    items_by_ds, seen_overrides = {}, []

    def fake_run_scrape(queries, overrides=None, timeout_s=1800):
        # Keyed on CALL ORDER, which is lane order, rather than on matching the
        # query list: two lanes sharing a query list would silently both resolve
        # to the first lane's dataset and timestamp, and a scenario built that way
        # would pass while testing nothing.
        idx = len(seen_overrides)
        seen_overrides.append(overrides)
        ds = f"ds-{idx}"
        items_by_ds[ds] = lanes[idx][4]
        return {"finishedAt": lanes[idx][3], "defaultDatasetId": ds}

    main.apify_client.run_scrape = fake_run_scrape
    main.apify_client.fetch_items = lambda ds: [{"n": k} for k in range(items_by_ds.get(ds, 0))]
    main.apify_client.map_record = lambda i: i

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
    main.generation.run = lambda cfg: {"generated": 0, "dropped": [], "gist_flagged": 0,
                                       "inflight_skipped": [], "mirror_exceptions": [],
                                       "expired_marked": 3}

    def fake_verifier_run(cfg):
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

print()
print(f"{'ALL PASS' if not fails else 'FAILURES: ' + str(fails)}")
sys.exit(1 if fails else 0)
