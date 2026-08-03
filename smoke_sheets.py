"""Live smoke test for the Sheets client (src/sheets.py).

Validates the client against the REAL spreadsheet in the deployed environment --
something no offline test can do, since every offline test mocks the request.
Proves, against live Google:
  1. service-account auth + the read refactor (build req -> _execute) work,
  2. the live sheet still matches the code's positional 24-col schema (drift
     guard -- the exact risk the gist-guard / header-verify disciplines exist
     for),
  3. the WRITE verb + the idempotent _execute path work (round-trip on an
     isolated scratch tab -- the incident surface; a 429 crashed a WRITE),
  3b. BATCHED writes commit N ranges in one request and echo them back per
     range -- the shape queue_sync's crash-safety gate depends on,
  4. the retry-observability plumbing runs in the deployed env.

NEVER calls Anthropic: the workflow step does not place ANTHROPIC_API_KEY in the
env, so a billed call is impossible by construction. Reads are free; the only
write targets a dedicated _smoke scratch tab holding no pipeline data, and is an
idempotent overwrite (no append growth, no delete). The write check auto-skips
(NOT a failure) until that tab exists, so this is fully runnable today.

Exit 0 = all checks passed (skips are not failures). Exit 1 = a real live problem.
Run (needs GOOGLE_SERVICE_ACCOUNT_JSON): python smoke_sheets.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone

sys.path.insert(0, ".")
from googleapiclient.errors import HttpError

from src import sheets
from src.core import (
    CONFIG_TAB, QUEUE, QUEUE_COLUMNS, QUEUE_TAB, SCORED, SCORED_POSTS_COLUMNS,
    SCORED_POSTS_TAB, extract_activity_id, normalize_url,
)

SMOKE_TAB = "_smoke"  # dedicated scratch tab; holds no pipeline data. Create once.

fails: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(("PASS  " if cond else "FAIL  ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        fails.append(name)


def skip(name: str, why: str) -> None:
    print(f"SKIP  {name}  [{why}]")


def _tab_exists(tab: str) -> bool:
    """A read on a missing tab returns HttpError 400 (unparseable range); an
    existing-but-empty tab returns []. Any other error propagates."""
    try:
        sheets.get_values(f"'{tab}'!A1")
        return True
    except HttpError as exc:
        if sheets._status(exc) == 400:
            return False
        raise


def main() -> int:
    sheets.reset_retry_stats()

    # 1. Read happy-path: auth + the read refactor against live Google.
    try:
        vals = sheets.get_values(f"'{CONFIG_TAB}'!A1:B1")
        check("live read: Config!A1:B1 returns data", bool(vals) and bool(vals[0]), str(vals))
    except Exception as exc:  # noqa: BLE001 - any failure here is a real live problem
        check("live read: Config!A1:B1 returns data", False, f"{type(exc).__name__}: {exc}")

    # 2. Schema-drift guard: the live headers still match the code's positional
    #    24-col schema the pipeline writes by index. verify_header raises on drift.
    for tab, cols in ((SCORED_POSTS_TAB, SCORED_POSTS_COLUMNS), (QUEUE_TAB, QUEUE_COLUMNS)):
        try:
            sheets.verify_header(tab, cols)
            check(f"live schema: '{tab}' header matches code ({len(cols)} cols)", True)
        except Exception as exc:  # noqa: BLE001
            check(f"live schema: '{tab}' header matches code ({len(cols)} cols)", False,
                  f"{type(exc).__name__}: {exc}")

    # 3. Write round-trip on the isolated scratch tab -- the WRITE verb + the
    #    idempotent _execute path against live Google. Auto-skips (not a failure)
    #    if the _smoke tab has not been created yet.
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cell = f"'{SMOKE_TAB}'!A1"
    if _tab_exists(SMOKE_TAB):
        try:
            sheets.update_values(cell, [[stamp]])
            back = sheets.get_values(cell)
            got = back[0][0] if back and back[0] else None
            check("live write round-trip: update -> read-back equal",
                  got == stamp, f"wrote {stamp!r}, read {got!r}")
        except Exception as exc:  # noqa: BLE001
            check("live write round-trip: update -> read-back equal", False,
                  f"{type(exc).__name__}: {exc}")
    else:
        skip("live write round-trip: update -> read-back equal",
             f"scratch tab '{SMOKE_TAB}' does not exist -- create it to enable the write-path check")

    # 4. BATCHED write + per-range echo, on the scratch tab. This proves live the
    #    exact mechanism the batching work rests on: N ranges committed in ONE
    #    request, and the echo shape responses[].updatedData.values that
    #    queue_sync's crash-safety gate reads to decide which rows earned
    #    Sync_Status=Synced. That shape was verified against the discovery doc
    #    offline; this is the live proof. Scratch cells only, no pipeline state.
    if _tab_exists(SMOKE_TAB):
        try:
            batch = [
                {"range": f"'{SMOKE_TAB}'!B{i}", "values": [[f"{stamp}-{i}"]]}
                for i in (1, 2, 3)
            ]
            resp = sheets.batch_update_values(batch, echo=True)
            check("live batch write: one request commits all N ranges",
                  resp.get("totalUpdatedCells") == 3, str(resp.get("totalUpdatedCells")))
            echoed = [
                ((r.get("updatedData") or {}).get("values") or [[None]])[0][0]
                for r in (resp.get("responses") or [])
            ]
            check("live batch echo: responses[].updatedData.values matches what was written "
                  "(the shape the crash-safety gate gates on)",
                  echoed == [f"{stamp}-{i}" for i in (1, 2, 3)], str(echoed))
            got = sheets.batch_get_values([b["range"] for b in batch])
            check("live batch read: values return aligned by range",
                  [v[0][0] if v and v[0] else None for v in got] == [f"{stamp}-{i}" for i in (1, 2, 3)],
                  str(got))
        except Exception as exc:  # noqa: BLE001
            check("live batch write/echo/read round-trip", False, f"{type(exc).__name__}: {exc}")
    else:
        skip("live batch write/echo/read round-trip",
             f"scratch tab '{SMOKE_TAB}' does not exist")

    # 5. Cross-tab URL integrity: every queue row must resolve to a Scored Posts
    #    row by normalized URL OR activity id. A row resolving by NEITHER is the
    #    URL-divergence pathology that strands a sync as unresolved -- catching it
    #    here on demand is cheaper than discovering it mid-cycle from an alert.
    try:
        scored = sheets.get_values(SCORED.col("Post_URL"))
        keys = set()
        for r in scored:
            if r and r[0]:
                keys.add(normalize_url(r[0]))
                aid = extract_activity_id(r[0])
                if aid is not None:
                    keys.add(f"aid:{aid}")
        qurls = sheets.get_values(QUEUE.col("Post_URL"))
        orphans = []
        for i, r in enumerate(qurls):
            if not (r and r[0]):
                continue
            aid = extract_activity_id(r[0])
            if normalize_url(r[0]) not in keys and not (aid is not None and f"aid:{aid}" in keys):
                orphans.append(f"queue row {i + 2}: {r[0]}")
        check("cross-tab integrity: every queue row resolves to a Scored Posts row",
              not orphans, f"{len(orphans)} unresolvable -> {orphans[:3]}")
    except Exception as exc:  # noqa: BLE001
        check("cross-tab integrity check ran", False, f"{type(exc).__name__}: {exc}")

    # 6. Observability plumbing runs in the deployed env.
    st = sheets.snapshot_retry_stats()
    check("observability: snapshot has the expected keys",
          set(st) == {"retries", "backoff_s", "by_status", "max_single_call"}, str(st))
    print(f"INFO  sheets retries during smoke: {st['retries']} "
          f"({st['backoff_s']:.1f}s backoff; {st['by_status']}) "
          f"-- nonzero just means the wrapper engaged and recovered; still a pass.")

    print()
    print("ALL PASS" if not fails else f"FAILURES: {fails}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
