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


def run_daily_capturing(inject, *, b1=False):
    """Run main.daily() with all stages mocked. `inject` (or None) is called
    inside a mocked stage to simulate Sheets retry pressure. `b1=True` makes the
    mocked verifier trip B1 (a breaker that latches without crashing).
    Returns (append_kwargs, alert_calls, exit_code) where exit_code is None on a
    normal return or the SystemExit code when a breaker forced a non-zero exit."""
    appended, alerts = {}, []
    order = []  # records the sequence of append vs exit, to prove log-before-exit
    sheets.time.sleep = lambda s: None  # no real waits

    main.config_mod.load = lambda: _FakeCfg()
    main.queue_sync.run = lambda: {"unresolved": [], "consistency_flags": [], "scored_updated": 0}
    main.apify_client.TIER1_QUERIES = ["q"]
    main.apify_client.TIER2_QUERIES = ["q"]
    main.apify_client.run_scrape = lambda queries: {"finishedAt": "2026-07-20T12:00:00Z", "defaultDatasetId": "d"}
    main.apify_client.fetch_items = lambda ds: []
    main.apify_client.map_record = lambda i: i
    main.scoring.run = lambda records, scrape_time, cfg: {}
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
    try:
        main.daily()
    except SystemExit as e:
        exit_code = e.code
        order.append("exit")
    appended["_order"] = order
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

print()
print(f"{'ALL PASS' if not fails else 'FAILURES: ' + str(fails)}")
sys.exit(1 if fails else 0)
