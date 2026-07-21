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


def run_daily_capturing(inject):
    """Run main.daily() with all stages mocked. `inject` (or None) is called
    inside a mocked stage to simulate Sheets retry pressure during the cycle.
    Returns (append_kwargs, alert_calls)."""
    appended, alerts = {}, []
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
    # inflight_skipped, which main.py now surfaces in Run_Log notes.
    main.generation.run = lambda cfg: {"generated": 0, "dropped": [], "gist_flagged": 0,
                                       "inflight_skipped": [], "mirror_exceptions": []}

    def fake_verifier_run(cfg):
        if inject:
            inject()
        return {"approved": 0, "rejected": 0, "kill_rate": 0.0, "b1_tripped": False, "reject_detail": []}
    main.verifier.run = fake_verifier_run

    main.run_log.alert = lambda subject, body: alerts.append((subject, body))
    def fake_append(**kwargs): appended.update(kwargs)
    main.run_log.append = fake_append

    # Pre-pollute stats so the clean-run assertion also proves reset-at-start works.
    sheets._retry_stats.update(retries=99, backoff_s=99.0, by_status={"429": 99}, max_single_call=99)

    main.daily()
    return appended, alerts


# --- Scenario A: clean run, no retries. Also proves reset-at-start clears the
#     pre-polluted stats (retries=99) so nothing leaks into a clean cycle. ---
appended, alerts = run_daily_capturing(inject=None)
check("A clean run: status OK", appended.get("cycle_status") == "OK", str(appended.get("cycle_status")))
check("A clean run: reset cleared pre-polluted stats (no retry note)",
      "sheets retries" not in appended.get("notes", ""), appended.get("notes", ""))
check("A clean run: no near-miss alert", not any("near-miss" in s for s, _ in alerts), str(alerts))

# --- Scenario B: retry pressure, below near-miss. Two calls each needing one
#     retry -> retries=2, max_single_call=1. Note appended, NO alert. ---
appended, alerts = run_daily_capturing(inject=lambda: _drive_retries([1, 1]))
check("B pressure: retry note appended with count",
      "sheets retries: 2" in appended.get("notes", ""), appended.get("notes", ""))
check("B pressure: by_status shown in note",
      "'429': 2" in appended.get("notes", ""), appended.get("notes", ""))
check("B pressure: NOT a near-miss -> no alert",
      not any("near-miss" in s for s, _ in alerts), str(alerts))

# --- Scenario C: near-miss. One call needing MAX_RETRIES-1 retries -> the
#     single-call budget nearly exhausted. Note appended AND alert fired. ---
appended, alerts = run_daily_capturing(inject=lambda: _drive_retries([sheets.MAX_RETRIES - 1]))
check("C near-miss: retry note appended",
      "sheets retries" in appended.get("notes", ""), appended.get("notes", ""))
near = [ (s, b) for s, b in alerts if "near-miss" in s ]
check("C near-miss: alert fired exactly once", len(near) == 1, str(alerts))
check("C near-miss: alert body reports the ratio",
      near and f"{sheets.MAX_RETRIES - 1}/{sheets.MAX_RETRIES}" in near[0][1],
      str(near))
check("C near-miss: cycle still logged OK (alert is non-latching)",
      appended.get("cycle_status") == "OK", str(appended.get("cycle_status")))

print()
print(f"{'ALL PASS' if not fails else 'FAILURES: ' + str(fails)}")
sys.exit(1 if fails else 0)
