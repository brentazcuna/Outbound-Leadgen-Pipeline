"""Digest — the morning summary you actually read (#324 §8).

`CLAUDE.md` records issues #86/#87 sitting unread because nobody watched: a loop
that escalates into the void repeats that exact failure. The operator journal
(`attention.log`, written by the live adapters) is the single source of truth for
what the loop did overnight; this module turns it into an ACTION-FIRST summary —
what stopped the loop and what needs a human come first, the routine merges after.

Journal line format (tab-separated, written by `adapters.Journal.record`):

    <iso-timestamp>\t<LIVE|DRY-RUN>\t<kind>\t<ticket-id>\t<detail>

Recognised kinds: `merge`, `escalate`, `evidence`, `halt`. Halts are journalled
by whoever drives the cycle (`journal.record("halt", ticket, reason, live=…)`)
when `run_cycle` flips `LoopState.halted`, so the digest stays 100% journal-
sourced and needs nothing but the log to render.

Parsing and rendering are PURE; only `read_journal` touches the filesystem.
"""
from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Entry:
    ts: _dt.datetime | None      # None if the timestamp could not be parsed
    mode: str                    # "LIVE" or "DRY-RUN"
    kind: str                    # merge | escalate | evidence | halt | …
    ticket_id: str
    detail: str


def parse_journal(text: str) -> list[Entry]:
    """Parse journal lines into Entries. Malformed lines (too few fields) are
    skipped rather than raising — a corrupt line must never suppress the digest,
    which is the one thing a human relies on to know what happened."""
    entries: list[Entry] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t", 4)
        if len(parts) < 5:
            continue
        raw_ts, mode, kind, ticket_id, detail = parts
        try:
            ts = _dt.datetime.fromisoformat(raw_ts)
        except ValueError:
            ts = None
        entries.append(Entry(ts, mode, kind, ticket_id, detail))
    return entries


@dataclass
class Digest:
    since: _dt.datetime | None
    halts: list[Entry] = field(default_factory=list)
    escalations: list[Entry] = field(default_factory=list)
    live_merges: list[Entry] = field(default_factory=list)
    dry_run_merges: list[Entry] = field(default_factory=list)
    fail_closed: list[Entry] = field(default_factory=list)

    @property
    def needs_attention(self) -> bool:
        """The loop stopped, or something is waiting on a human."""
        return bool(self.halts or self.escalations)

    @property
    def quiet(self) -> bool:
        return not (self.halts or self.escalations or self.live_merges
                    or self.dry_run_merges or self.fail_closed)


def summarize(entries, since: _dt.datetime | None = None) -> Digest:
    """Bucket entries into the Digest. `since` filters by timestamp; an entry with
    an UNPARSEABLE timestamp is always KEPT (dropping it could hide a real event —
    fail toward showing too much, never too little)."""
    d = Digest(since=since)
    for e in entries:
        if since is not None and e.ts is not None and e.ts < since:
            continue
        if e.kind == "halt":
            d.halts.append(e)
        elif e.kind == "escalate":
            d.escalations.append(e)
        elif e.kind == "merge":
            (d.live_merges if e.mode == "LIVE" else d.dry_run_merges).append(e)
        elif e.kind == "evidence":
            d.fail_closed.append(e)
    return d


def render(digest: Digest) -> str:
    """A plain-text summary, action items first. Deterministic — same journal,
    same text — so it is safe to diff or to post to a fixed channel. ASCII-only
    markers on purpose: an operator prints this to a Windows console (cp1252), and
    an emoji marker would crash the very read the digest exists for. Journal
    `detail` text is passed through verbatim."""
    window = (f"since {digest.since.isoformat(timespec='seconds')}"
              if digest.since else "all time")
    lines = [f"Dev-loop digest -- {window}"]

    if digest.quiet:
        lines.append("  quiet: nothing to report.")
        return "\n".join(lines)

    def _section(header: str, entries) -> None:
        lines.append("")
        lines.append(header)
        for e in entries:
            lines.append(f"    {e.ticket_id}: {e.detail}")

    if digest.halts:
        _section("[HALTED] the loop stopped and is waiting for you:", digest.halts)
    if digest.escalations:
        _section(f"[!] escalations needing review ({len(digest.escalations)}):",
                 digest.escalations)
    if digest.live_merges:
        _section(f"[merged] ({len(digest.live_merges)}):", digest.live_merges)
    if digest.dry_run_merges:
        _section(f"[dry-run] merge intents ({len(digest.dry_run_merges)}) "
                 f"-- would have merged, did not:", digest.dry_run_merges)
    if digest.fail_closed:
        _section(f"[fail-closed] evidence ({len(digest.fail_closed)}) "
                 f"-- nothing to merge:", digest.fail_closed)

    return "\n".join(lines)


def read_journal(path: str) -> str:
    """Read the journal file, or '' if it does not exist yet (an empty digest is
    the correct rendering of a loop that has done nothing)."""
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except FileNotFoundError:
        return ""


def build_digest(path: str, since: _dt.datetime | None = None) -> str:
    """Convenience: read → parse → summarize → render."""
    return render(summarize(parse_journal(read_journal(path)), since=since))
