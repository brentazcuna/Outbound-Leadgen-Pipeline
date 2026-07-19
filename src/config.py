"""Config tab access. Read fresh every run, never cached across cycles.

Two kinds of keys live here:
- Operator keys (human-edited): caps, window, spacing, breaker threshold,
  account id, competitor list, pipeline_enabled.
- Runtime keys (orchestrator-managed, humans normally leave alone):
  next_post_not_before, breaker_tripped. These are upserted by code.

The breaker latch: any breaker writes breaker_tripped with a description.
Stage 0 preflight refuses to run while it is non-empty. A human clears the
cell (after investigating) to resume. This implements the design's
"halt requires human attention to resume" without parsing Run_Log."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from . import sheets
from .core import CONFIG_TAB, COMPETITOR_ALIASES


@dataclass
class Config:
    raw: dict[str, str] = field(default_factory=dict)

    # ---- typed operator accessors ----
    @property
    def pipeline_enabled(self) -> bool:
        return self.raw.get("pipeline_enabled", "FALSE").strip().upper() == "TRUE"

    @property
    def daily_post_cap(self) -> int:
        return int(float(self.raw.get("daily_post_cap", "0")))

    @property
    def weekend_post_cap(self) -> int:
        return int(float(self.raw.get("weekend_post_cap", "0")))

    @property
    def posting_window(self) -> tuple[str, str]:
        return (
            self.raw.get("posting_window_start", "08:30"),
            self.raw.get("posting_window_end", "17:30"),
        )

    @property
    def spacing_minutes(self) -> tuple[int, int]:
        return (
            int(float(self.raw.get("min_spacing_minutes", "50"))),
            int(float(self.raw.get("max_spacing_minutes", "140"))),
        )

    @property
    def verifier_kill_rate_breaker(self) -> float:
        return float(self.raw.get("verifier_kill_rate_breaker", "0.40"))

    @property
    def regen_max_cycles(self) -> int:
        return int(float(self.raw.get("regen_max_cycles", "2")))

    @property
    def scoring_batch_size(self) -> int:
        return int(float(self.raw.get("scoring_batch_size", "12")))

    @property
    def unipile_account_id(self) -> str:
        v = self.raw.get("unipile_account_id", "").strip()
        if not v:
            raise RuntimeError("unipile_account_id missing from Config tab")
        return v

    @property
    def verifier_version(self) -> str:
        return self.raw.get("verifier_version", "verifier_v1")

    @property
    def competitor_terms(self) -> list[str]:
        """Lowercased match terms: the Config list plus known aliases."""
        names = [
            t.strip().lower()
            for t in self.raw.get("competitor_list", "").split(",")
            if t.strip()
        ]
        terms = list(names)
        for name in names:
            terms.extend(COMPETITOR_ALIASES.get(name, []))
        return terms

    # ---- runtime keys ----
    @property
    def breaker_tripped(self) -> str:
        return self.raw.get("breaker_tripped", "").strip()

    @property
    def next_post_not_before(self) -> datetime | None:
        v = self.raw.get("next_post_not_before", "").strip()
        if not v:
            return None
        try:
            return datetime.fromisoformat(v)
        except ValueError:
            return None


def load() -> Config:
    values = sheets.get_values(f"'{CONFIG_TAB}'!A2:B")
    raw = {row[0].strip(): (row[1] if len(row) > 1 else "") for row in values if row}
    return Config(raw=raw)


def set_value(key: str, value: str, note: str = "") -> None:
    """Upsert a Config key. Runtime keys get created on first use."""
    values = sheets.get_values(f"'{CONFIG_TAB}'!A:A")
    for idx, row in enumerate(values, start=1):
        if row and row[0].strip() == key:
            sheets.update_values(f"'{CONFIG_TAB}'!B{idx}", [[value]])
            return
    row = [[key, value, note or "Runtime key, orchestrator-managed."]]
    sheets.append_rows(CONFIG_TAB, row, expected_width=3)


def trip_breaker(breaker_id: str, detail: str) -> None:
    stamp = datetime.now().isoformat(timespec="seconds")
    set_value(
        "breaker_tripped",
        f"{breaker_id} @ {stamp}: {detail}",
        note="BREAKER LATCH. Non-empty = pipeline halted. Investigate, then clear this cell to resume.",
    )
