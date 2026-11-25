"""Option C vertical probe (branch cloud-plan-probe, NOT for merge).

Run inside a Claude Code cloud routine session to answer three questions:
  1. Is the `claude` CLI present and authenticated on plan usage there?
  2. Does a real pipeline stage (Stage 2 scoring, score_batch) complete
     through the CLAUDE_BACKEND=plan shim in src/claude_api.py?
  3. Which external APIs the pipeline needs are reachable from the sandbox?

Synthetic data only. No sheet reads or writes, no secrets read, no posting.
Records env var NAMES only (never values). Writes cloud_plan_probe_report.json.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

REPORT: dict = {"started_utc": datetime.now(timezone.utc).isoformat()}


def _short_exc(e: BaseException) -> str:
    return f"{type(e).__name__}: {str(e)[:400]}"


def facts() -> None:
    claude_path = shutil.which("claude")
    ver = None
    if claude_path:
        try:
            ver = subprocess.run(["claude", "--version"], capture_output=True,
                                 text=True, timeout=60).stdout.strip()
        except Exception as e:  # noqa: BLE001
            ver = _short_exc(e)
    REPORT["facts"] = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "claude_path": claude_path,
        "claude_version": ver,
        "ANTHROPIC_API_KEY_present": bool(os.environ.get("ANTHROPIC_API_KEY")),
        "claude_or_anthropic_env_names": sorted(
            k for k in os.environ if k.upper().startswith(("CLAUDE", "ANTHROPIC"))),
    }


REACH = {
    "google_sheets": "https://sheets.googleapis.com/$discovery/rest?version=v4",
    "google_oauth": "https://oauth2.googleapis.com/",
    "firecrawl": "https://api.firecrawl.dev/",
    "cloudflare": "https://api.cloudflare.com/client/v4/",
    "unipile": "https://api.unipile.com/",
    "github": "https://api.github.com/",
    "anthropic": "https://api.anthropic.com/",
    "apify": "https://api.apify.com/v2/",
}


def reach() -> None:
    import requests
    out = {}
    for name, url in REACH.items():
        t = time.time()
        try:
            r = requests.get(url, timeout=10)
            out[name] = {"status": r.status_code, "secs": round(time.time() - t, 2)}
        except Exception as e:  # noqa: BLE001
            out[name] = {"error": _short_exc(e), "secs": round(time.time() - t, 2)}
    REPORT["reach"] = out


def smoke() -> None:
    os.environ["CLAUDE_BACKEND"] = "plan"
    from src import claude_api
    t = time.time()
    try:
        text = claude_api.complete("Reply with exactly: OK", "ping")
        REPORT["smoke"] = {"ok": True, "reply": text[:80], "secs": round(time.time() - t, 1)}
    except Exception as e:  # noqa: BLE001
        REPORT["smoke"] = {"ok": False, "error": _short_exc(e),
                           "secs": round(time.time() - t, 1)}


def _synthetic_record() -> dict:
    text = ("Our district spent this fall rebuilding how grade-level teams use "
            "common assessment data. The shift that mattered most was giving "
            "teacher leaders protected time each week to run the conversation "
            "themselves instead of waiting on the central office. Curious how "
            "other superintendents are structuring that time.")
    return {
        "AUTHOR_NAME": "Synthetic Author", "AUTHOR_HEADLINE": "Superintendent",
        "AUTHOR_FOLLOWERS": 900, "AUTHOR_LINKEDIN_URL": "https://li/synthetic",
        "AUTHOR_CURRENT_COMPANY": "Example Unified School District",
        "AUTHOR_CONCURRENT_COMPANIES": "", "AUTHOR_DATA_GAPS": "none",
        "AUTHOR_LOCATION": "US", "ORG_ACCOUNT": False,
        "POST_TEXT_FULL": text, "POST_TEXT_SCORING": text[:400],
        "POST_DATE": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "POST_LIKES_COUNT": 12, "POST_COMMENTS_COUNT": 3,
        "POST_URL": "https://www.linkedin.com/posts/x_synthetic-activity-7001-AAAA",
        "QUERY": "probe", "TYPE": "post",
    }


def stage() -> None:
    os.environ["CLAUDE_BACKEND"] = "plan"
    t = time.time()
    try:
        from src import claude_api, scoring
        sp = scoring.build_system_prompt()
        res = scoring.score_batch([_synthetic_record()], datetime.now(timezone.utc), sp)
        first = res[0] if res else {}
        REPORT["stage_scoring"] = {
            "ok": True, "secs": round(time.time() - t, 1), "n_results": len(res),
            "system_prompt_chars": len(sp),
            "result_keys": sorted(first.keys())[:60],
            "result_excerpt": {k: first.get(k) for k in list(first)[:12]},
            "cache_stats": getattr(claude_api, "CACHE_STATS", None)
                or getattr(claude_api, "_CACHE_STATS", None),
        }
    except Exception as e:  # noqa: BLE001
        REPORT["stage_scoring"] = {"ok": False, "secs": round(time.time() - t, 1),
                                   "error": _short_exc(e),
                                   "trace_tail": traceback.format_exc()[-1500:]}


def main() -> None:
    for step in (facts, reach, smoke, stage):
        try:
            step()
        except Exception as e:  # noqa: BLE001
            REPORT[f"{step.__name__}_crash"] = _short_exc(e)
    REPORT["finished_utc"] = datetime.now(timezone.utc).isoformat()
    s = json.dumps(REPORT, indent=2, default=str)
    with open("cloud_plan_probe_report.json", "w", encoding="utf-8") as f:
        f.write(s)
    print(s)


if __name__ == "__main__":
    main()
