"""Offline test for the §8 digest (dev_loop/digest.py).

Runnable with no deps: `python -m dev_loop.test_digest`. Prints one PASS line per
check and exits non-zero if any fail. Also proves the digest reads what the real
`adapters.Journal` writes (format parity — no drift between writer and reader).
"""
from __future__ import annotations

import datetime as _dt
import os
import sys
import tempfile

from dev_loop.digest import (
    build_digest, parse_journal, read_journal, render, summarize,
)

_failures = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global _failures
    if condition:
        print(f"PASS  {name}")
    else:
        _failures += 1
        print(f"FAIL  {name}" + (f" -- {detail}" if detail else ""))


_TS = "2026-08-26T12:00:00"
_JOURNAL = "\n".join([
    f"{_TS}\tLIVE\tmerge\t01-a\trc=0: gh pr merge dev-loop/01-a",
    f"{_TS}\tDRY-RUN\tmerge\t02-b\twould run: gh pr merge dev-loop/02-b",
    f"{_TS}\tLIVE\tescalate\t03-c\treviewer_veto: code-review VETO",
    f"{_TS}\tLIVE\tevidence\t04-d\tno worker wired ⇒ fail-closed",
    f"{_TS}\tLIVE\thalt\t03-c\tsurface parity break",
    "malformed line with no tabs",          # must be skipped, not crash
    "",                                       # blank skipped
])


# --- parsing ---
_entries = parse_journal(_JOURNAL)
check("parse skips malformed and blank lines", len(_entries) == 5, str(len(_entries)))
check("parse reads the tab fields",
      _entries[0].mode == "LIVE" and _entries[0].kind == "merge"
      and _entries[0].ticket_id == "01-a")
check("parse reads the timestamp",
      _entries[0].ts == _dt.datetime(2026, 8, 26, 12, 0, 0))
check("an unparseable timestamp becomes None, not a crash",
      parse_journal("not-a-date\tLIVE\tmerge\tX\td")[0].ts is None)

# --- summarize buckets ---
_d = summarize(_entries)
check("halts bucketed", len(_d.halts) == 1 and _d.halts[0].detail == "surface parity break")
check("escalations bucketed", len(_d.escalations) == 1)
check("live vs dry-run merges split",
      len(_d.live_merges) == 1 and len(_d.dry_run_merges) == 1)
check("evidence fail-closed bucketed", len(_d.fail_closed) == 1)
check("needs_attention True when halted/escalated", _d.needs_attention)
check("not quiet when there are events", not _d.quiet)

# --- since-window filter ---
_older = f"2026-08-20T09:00:00\tLIVE\tmerge\t00-old\trc=0"
_d2 = summarize(parse_journal(_older + "\n" + _JOURNAL),
                since=_dt.datetime(2026, 8, 26, 0, 0, 0))
check("since-window drops older entries", all(e.ticket_id != "00-old"
      for e in _d2.live_merges), "old entry leaked")
check("since-window keeps in-window entries", len(_d2.live_merges) == 1)
check("an entry with no timestamp is KEPT despite a since-window (fail toward showing)",
      len(summarize(parse_journal("x\tLIVE\thalt\tZ\tno ts"),
                    since=_dt.datetime(2030, 1, 1)).halts) == 1)

# --- render: action-first, halt prominent ---
_text = render(_d)
check("render leads with the HALT", "[HALTED]" in _text)
check("render places HALT before merges",
      _text.index("[HALTED]") < _text.index("[merged]"))
check("render names the escalation reason", "reviewer_veto" in _text)
check("render distinguishes dry-run intents from real merges",
      "[dry-run] merge intents" in _text and "would run" in _text)

_quiet = render(summarize(parse_journal("")))
check("an empty journal renders a quiet digest", "quiet: nothing to report" in _quiet)

# --- I/O: read_journal + build_digest, and missing-file safety ---
check("read_journal returns '' for a missing file",
      read_journal(os.path.join(tempfile.gettempdir(), "nope-devloop-xyz.log")) == "")

_fd, _path = tempfile.mkstemp(prefix="devloop-digest-", suffix=".log")
os.close(_fd)
with open(_path, "w", encoding="utf-8") as _fh:
    _fh.write(_JOURNAL)
check("build_digest reads a file end-to-end and surfaces the halt",
      "[HALTED]" in build_digest(_path))

# --- FORMAT PARITY: the digest parses exactly what adapters.Journal writes ---
from dev_loop.adapters import Journal
_fd2, _jpath = tempfile.mkstemp(prefix="devloop-parity-", suffix=".log")
os.close(_fd2)
_j = Journal(_jpath, clock=lambda: _dt.datetime(2026, 8, 26, 12, 0, 0))
_j.record("merge", "07-x", "would run: gh pr merge dev-loop/07-x", live=False)
_j.record("halt", "07-x", "CI regression", live=True)
_parsed = parse_journal(read_journal(_jpath))
check("digest parses real Journal output without drift (writer-reader parity)",
      len(_parsed) == 2 and _parsed[0].kind == "merge"
      and _parsed[1].kind == "halt" and _parsed[0].mode == "DRY-RUN")

print(f"\n{'FAILED' if _failures else 'OK'}: {_failures} failure(s)")
sys.exit(1 if _failures else 0)
