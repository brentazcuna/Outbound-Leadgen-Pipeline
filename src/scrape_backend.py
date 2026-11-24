"""Which vendor scrapes the lanes: Apify (default) or Firecrawl (evaluation).

SCRAPE_BACKEND env var, read at CALL time:
  unset / "" / "apify"  -> apify_client.scrape_lane_for   (production, unchanged)
  "firecrawl"           -> firecrawl_client.scrape_lane_for
  anything else         -> ValueError

FAIL-CLOSED ON A TYPO, deliberately the opposite of Config's fail-open
booleans: a misspelt backend silently falling back to Apify would make a
Firecrawl evaluation run quietly measure Apify, and the comparison would read
"identical" for the wrong reason. Unset is the only spelling of "default".

The function is looked up on the module at call time (not bound at import), so
tests that monkeypatch apify_client.scrape_lane_for or apify_client.requests keep
working through this seam exactly as they did when main.py called it directly.
"""
from __future__ import annotations

import os

from . import apify_client

BACKENDS = ("apify", "firecrawl")


def backend_name() -> str:
    name = os.environ.get("SCRAPE_BACKEND", "").strip().lower() or "apify"
    if name not in BACKENDS:
        raise ValueError(f"SCRAPE_BACKEND={name!r}; expected one of {BACKENDS}")
    return name


def scrape_lane_for(label, queries, overrides=None, timeout_s: int = 1800):
    if backend_name() == "firecrawl":
        from . import firecrawl_client  # lazy: the apify path never imports it
        return firecrawl_client.scrape_lane_for(label, queries, overrides=overrides,
                                                timeout_s=timeout_s)
    return apify_client.scrape_lane_for(label, queries, overrides=overrides,
                                        timeout_s=timeout_s)
