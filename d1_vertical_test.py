"""Live vertical test for the D1 grid store (docs/d1_migration_plan.md, phase 1).

What it proves, end to end through the REAL call path (src/sheets.py routing ->
src/d1_store.py -> Cloudflare D1 REST API):

  A. Scenario parity. One synthetic tab is driven through every routed function
     (ensure_tab, ensure_columns, append_rows across the 34-row batch boundary,
     row_count, get/update/clear, batch get/update with echo, USER_ENTERED,
     anchor growth, bounded overflow, unknown tab). The same scenario runs on a
     local in-memory SQLite store, and every step's result must be IDENTICAL on
     live D1. Latency and D1 rows read/written are printed per step.

  B. Sheets parity (read-only on Sheets; skipped without GOOGLE_SERVICE_ACCOUNT_JSON).
     A real tab (default Run_Log) is read from Sheets, copied into D1 under a
     throwaway name, and the same ranges are read from both: cell-for-cell equal.
     Nothing is written to the spreadsheet.

Every tab it creates in D1 is dropped in a `finally`. Exit 0 = all equal,
1 = any mismatch, 2 = not configured.

Needs (your own terminal; the script never prints them):
  D1_ACCOUNT_ID, D1_DATABASE_ID, CLOUDFLARE_API_TOKEN (Account -> D1 -> Edit)
Optional:
  GOOGLE_SERVICE_ACCOUNT_JSON  for part B
  --parity-tab NAME            tab for part B (default Run_Log)
  --no-parity                  skip part B
  --dry-run                    run part A against a second local SQLite instead
                               of D1 (checks the script itself; no network)
"""
from __future__ import annotations

import argparse
import os
import sys
import time

from src import d1_store, sheets


def q(tab: str) -> str:
    return "'" + tab.replace("'", "''") + "'"


def _call(fn):
    d1_store.reset_stats()
    t0 = time.perf_counter()
    try:
        out = fn()
    except Exception as exc:  # noqa: BLE001 -- the error IS the result to compare
        out = f"RAISED {type(exc).__name__}: {exc}"
    ms = (time.perf_counter() - t0) * 1000
    return out, ms, dict(d1_store.stats)


def scenario(tab: str, missing: str) -> list[tuple[str, object, float, dict]]:
    T = q(tab)
    rows = [[f"Q{i:03d}", "Pending", "nöte ✓ \"quoted\", comma",
             float(i) if i % 2 else i + 0.5, i % 3 == 0] for i in range(1, 41)]
    steps = [
        ("ensure_tab creates", lambda: sheets.ensure_tab(tab, ["Queue_ID", "Status", "Note"])),
        ("ensure_tab verifies", lambda: sheets.ensure_tab(tab, ["Queue_ID", "Status", "Note"])),
        ("ensure_columns adds", lambda: sheets.ensure_columns(tab, ["Status", "Score", "Flag"])),
        ("append 40 rows (2 batches)", lambda: sheets.append_rows(tab, rows, 5)),
        ("row_count", lambda: sheets.row_count(tab)),
        ("read A1:E", lambda: sheets.get_values(f"{T}!A1:E")),
        ("update RAW B5", lambda: sheets.update_values(f"{T}!B5", [["Posted"]])),
        ("update USER_ENTERED C6:D6",
         lambda: sheets.update_values(f"{T}!C6:D6", [["'0042", "=SUM(1,2)"]], raw=False)),
        ("update anchor grows F2", lambda: sheets.update_values(f"{T}!F2", [["x", "y"], ["z"]])),
        ("update bounded overflow raises",
         lambda: sheets.update_values(f"{T}!A2:A2", [["a", "b"]])),
        ("batch_update echo", lambda: sheets.batch_update_values(
            [{"range": f"{T}!B7:C7", "values": [[None, ""]]},
             {"range": f"{T}!E8", "values": [[True]]}], echo=True)),
        ("batch_get 4 ranges", lambda: sheets.batch_get_values(
            [f"{T}!1:1", f"{T}!A:A", f"{T}!B10:D12", f"{T}!Z1:Z5"])),
        ("clear A10:G12", lambda: sheets.clear_values(f"{T}!A10:G12")),
        ("read interior gap A8:C14", lambda: sheets.get_values(f"{T}!A8:C14")),
        ("append after gap", lambda: sheets.append_rows(tab, [["Q999", "Late", "", "", ""]], 5)),
        ("unknown tab raises", lambda: sheets.get_values(f"{q(missing)}!A1")),
        ("final whole tab", lambda: sheets.get_values(T)),
    ]
    out = []
    for name, fn in steps:
        res, ms, st = _call(fn)
        out.append((name, res, ms, st))
    return out


def run_scenario(executor, tab: str, missing: str):
    d1_store.set_executor(executor)
    try:
        return scenario(tab, missing)
    finally:
        try:
            d1_store.drop_tab(tab)
            d1_store.drop_tab(missing)
        except Exception as exc:  # noqa: BLE001
            print(f"  WARNING: cleanup of {tab!r} failed: {type(exc).__name__}: {exc}")


def _short(v, n=90):
    s = repr(v)
    return s if len(s) <= n else s[:n] + "..."


def part_a(live, label: str, stamp: str) -> bool:
    tab, missing = f"VT {stamp}", f"VT {stamp} missing"
    os.environ["D1_TABS"] = f"{tab},{missing}"
    ref = run_scenario(d1_store.SqliteExecutor(":memory:"), tab, missing)
    got = run_scenario(live, tab, missing)
    print(f"\nA. Scenario parity: local SQLite vs {label}  (tab {tab!r})")
    print(f"  {'step':<32} {'match':<6} {'live ms':>8} {'req':>4} {'read':>6} {'wrote':>6}")
    ok = True
    for (name, want, _lms, _ls), (_n, have, ms, st) in zip(ref, got):
        same = want == have
        ok &= same
        print(f"  {name:<32} {'OK' if same else 'DIFF':<6} {ms:8.0f} {st['requests']:>4} "
              f"{st['rows_read']:>6} {st['rows_written']:>6}")
        if not same:
            if isinstance(want, list) and isinstance(have, list):
                i = next((k for k, (x, y) in enumerate(zip(want, have)) if x != y),
                         min(len(want), len(have)))
                print(f"      first difference at row offset {i} "
                      f"(lengths local={len(want)} live={len(have)})")
                want, have = want[i:i + 1], have[i:i + 1]
            print(f"      local: {_short(want, 200)}\n      live:  {_short(have, 200)}")
    tot = sum(s[2] for s in got)
    print(f"  total live time {tot:.0f} ms over {len(got)} steps; "
          f"rows read {sum(s[3]['rows_read'] for s in got)}, "
          f"written {sum(s[3]['rows_written'] for s in got)}")
    return ok


def part_b(live, src_tab: str, stamp: str) -> bool:
    copy = f"VT {stamp} parity {src_tab}"
    print(f"\nB. Sheets parity: {src_tab!r} (Sheets, read-only) vs copy in D1 ({copy!r})")
    os.environ["D1_TABS"] = ""
    t0 = time.perf_counter()
    snap = sheets.get_values(q(src_tab))
    sheets_ms = (time.perf_counter() - t0) * 1000
    n = len(snap)
    width = max((len(r) for r in snap), default=0)
    print(f"  Sheets whole-tab read: {n} rows x {width} cols in {sheets_ms:.0f} ms")
    d1_store.set_executor(live)
    ok = True
    try:
        d1_store.reset_stats()
        t0 = time.perf_counter()
        d1_store.copy_rows_in(copy, snap)
        print(f"  copied into D1 in {(time.perf_counter() - t0) * 1000:.0f} ms "
              f"({d1_store.stats['requests']} requests, {d1_store.stats['rows_written']} rows written)")
        lo = max(2, n - 49)
        ranges = ["", "!1:1", "!A:A", "!A2:C20", f"!A{lo}:Z{n}", "!B:B"]
        for rng in ranges:
            os.environ["D1_TABS"] = ""
            t0 = time.perf_counter()
            want = sheets.get_values(q(src_tab) + rng)
            s_ms = (time.perf_counter() - t0) * 1000
            os.environ["D1_TABS"] = copy
            have, d_ms, st = _call(lambda: sheets.get_values(q(copy) + rng))
            same = want == have
            ok &= same
            print(f"  {(rng or '(whole tab)'):<16} {'OK' if same else 'DIFF':<5} "
                  f"sheets {s_ms:6.0f} ms   d1 {d_ms:6.0f} ms, {st['rows_read']} rows read")
            if not same:
                first = next((i for i, (a, b) in enumerate(zip(want, have)) if a != b),
                             min(len(want), len(have)))
                print(f"      lengths sheets={len(want)} d1={len(have)}; first diff at row offset {first}")
        if not ok:
            os.environ["D1_TABS"] = ""
            now = len(sheets.get_values(q(src_tab)))
            if now != n:
                print(f"  NOTE: {src_tab} changed during the test ({n} -> {now} rows); "
                      "a writer was active. Re-run while the pipeline is paused.")
    finally:
        try:
            d1_store.drop_tab(copy)
        except Exception as exc:  # noqa: BLE001
            print(f"  WARNING: cleanup of {copy!r} failed: {type(exc).__name__}: {exc}")
        os.environ["D1_TABS"] = ""
    return ok


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--parity-tab", default="Run_Log")
    ap.add_argument("--no-parity", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    stamp = time.strftime("%Y%m%dT%H%M%S")

    if a.dry_run:
        live, label = d1_store.SqliteExecutor(":memory:"), "second local SQLite (dry run)"
    else:
        need = ["D1_ACCOUNT_ID", "D1_DATABASE_ID", "CLOUDFLARE_API_TOKEN"]
        missing = [k for k in need if not os.environ.get(k, "").strip()]
        if missing:
            print(f"Not configured: set {', '.join(missing)} (see the docstring). "
                  "Refusing to run against local SQLite and call it live.")
            return 2
        live = d1_store.D1HttpExecutor(os.environ["D1_ACCOUNT_ID"].strip(),
                                       os.environ["D1_DATABASE_ID"].strip(),
                                       os.environ["CLOUDFLARE_API_TOKEN"].strip())
        label = "live D1"

    ok = part_a(live, label, stamp)
    if a.dry_run or a.no_parity:
        print("\nB. Sheets parity: skipped (" + ("dry run" if a.dry_run else "--no-parity") + ")")
    elif not os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip():
        print("\nB. Sheets parity: skipped (GOOGLE_SERVICE_ACCOUNT_JSON not set)")
    else:
        ok &= part_b(live, a.parity_tab, stamp)

    print("\nRESULT:", "PASS -- D1 matched on every step" if ok else "FAIL -- see DIFF lines above")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
