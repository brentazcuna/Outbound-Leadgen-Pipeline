"""Planner — a ticket's approved criteria into a WorkPlan (#324 §4, §7).

The §4 planner seat, and the §7 acceptance-criteria entry gate made mechanical.
It reads a ticket and produces the `WorkPlan(scoped_goal, verify_cmd)` the build
seam hands to the worker — but it is a PARSER, not a guesser. Two rules from §7
are load-bearing:

  * IT NEVER INVENTS CRITERIA. A ticket must carry an explicit, machine-checkable
    `verify` command (the output contract of `to-tickets`, human-approved before
    the loop touches it). No `verify` ⇒ `None` ⇒ the build seam is inert ⇒ the
    ticket is PARKED for a human, never worked on a criterion the loop made up.
  * IT IS DETERMINISTIC. No model call, no plan usage — the same ticket text
    always yields the same plan. This is the anti-`continual-learning` stance of
    §4b: compile approved criteria into an executable command, never prose-guess.

Ticket contract (plain lines, not markdown bold, value may be `backtick`-wrapped):

    verify: python -m dev_loop.test_gate      # REQUIRED; the red-green command
    goal:   make the gate reject unverified   # OPTIONAL; falls back to the H1

PURE parsing; the only I/O is an injected loader that maps a Ticket to its text.
"""
from __future__ import annotations

import re
import shlex

from .orchestrator import Ticket
from .worker import WorkPlan


def _directive(text: str, name: str) -> str | None:
    """The value of a `name: value` line (case-insensitive), or None. Requires a
    plain line — a leading list marker is allowed, markdown bold is not, so a
    prose sentence mentioning the word cannot be mistaken for the directive.
    Backticks around the value are stripped."""
    pat = re.compile(rf"^[ \t]*[-*]?[ \t]*{re.escape(name)}[ \t]*:[ \t]*(.+?)[ \t]*$",
                     re.IGNORECASE | re.MULTILINE)
    m = pat.search(text)
    if not m:
        return None
    value = m.group(1).strip()
    if value.startswith("`") and value.endswith("`") and len(value) >= 2:
        value = value[1:-1].strip()
    return value or None


def _title(text: str) -> str | None:
    """The H1 heading with any leading `NN — ` ticket-number prefix removed."""
    m = re.search(r"^#[ \t]+(.+?)[ \t]*$", text, re.MULTILINE)
    if not m:
        return None
    title = m.group(1).strip()
    title = re.sub(r"^\d+[ \t]*[—–-][ \t]*", "", title)  # drop "07 — " style prefix
    return title.strip() or None


def parse_plan(text: str) -> WorkPlan | None:
    """Parse a ticket's text into a WorkPlan, or None if it has no machine-checkable
    `verify` command (⇒ park for human criteria — the §7 gate). The goal is the
    `goal:` directive, else the ticket's H1 title; a ticket with neither a verify
    command nor any goal is not actionable."""
    verify = _directive(text, "verify")
    if not verify:
        return None
    verify_cmd = shlex.split(verify)
    if not verify_cmd or not verify_cmd[0]:  # need a real executable token
        return None
    goal = _directive(text, "goal") or _title(text)
    if not goal:
        return None
    return WorkPlan(scoped_goal=goal, verify_cmd=verify_cmd)


def make_planner(load_text):
    """Adapt `parse_plan` into the `(Ticket) -> WorkPlan | None` callable that
    `GitWorker(plan=…)` expects. `load_text(ticket)` returns the ticket's text (or
    None if it cannot be found — which yields no plan, fail-closed)."""
    def plan(ticket: Ticket) -> WorkPlan | None:
        text = load_text(ticket)
        return parse_plan(text) if text else None
    return plan


def ticket_file_loader(tickets_dir: str):
    """A `load_text` that reads `<tickets_dir>/<id>*.md` for a ticket id. Returns
    None if no file matches, so a missing ticket parks rather than proceeds."""
    import glob
    import os

    def load_text(ticket: Ticket) -> str | None:
        matches = sorted(glob.glob(os.path.join(tickets_dir, f"{ticket.id}*.md")))
        if not matches:
            return None
        with open(matches[0], encoding="utf-8") as fh:
            return fh.read()
    return load_text
