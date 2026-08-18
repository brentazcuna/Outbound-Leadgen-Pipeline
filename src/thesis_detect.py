"""Detect a FITTED thesis-import in a generated comment's closer.

POST-AWARE, and deliberately kept OUT of `src/mechanical_checks.py` -- the same
P50/P99 seam as `src/quote_detect.py`. The generation and verifier surfaces are
post-blind: they never receive the source post, so they cannot tell an on-thesis
closer that GREW from this post (found) from one bolted on regardless of the post
(fitted). This module is the complement: it sees the post, and is used only by
the offline, read-only thesis census (`thesis_census.py`).

WHAT IT MEASURES (issue #250). The closer-diversity work (#243 de-seed, #248
advisory gate) fixed the SURFACE monoculture -- the `Closer_Move` family counter
now spreads across families. It did not fix the THEMATIC monoculture: the
generator still steers most closers back to HuddleUp's core thesis (peer
visibility / "does the good practice spread across classrooms or quietly fade in
isolation?"), and because that sameness is spread across several families it
passes the per-family gate while reading as one voice.

The retargeted rule (#252) does NOT forbid the thesis as a destination -- Derek's
own ideal comments reach it. It forbids reaching it GENERICALLY: the closer must
grow from a specific line in THIS post, in the post's own terms. So the cheap
lexical proxy for the defect is: a thesis-cluster term in the closer that the
SOURCE POST does not itself use. Present in the post -> found (the mirror
exception). Absent from the post -> fitted import, flagged.

PROXY, STATED AS ONE (CLAUDE.md). This is lexical, and knowingly:
  * MISSES a thesis-import that paraphrases AROUND the cluster vocabulary
    (says the visible-implementation idea without any listed word). Recall is
    sacrificed for a number that means something -- precision over recall, the
    same trade `quote_detect` made.
  * can FALSE-POSITIVE when the post uses a cluster word for an unrelated reason,
    or when an on-thesis closer is genuinely earned but worded with a term the
    post happened not to use. Each pattern's `post_re` is the found-not-fitted
    guard that keeps this rare, not zero.
  * reads only the CLOSER (the comment's last sentence). A thematic import
    buried mid-comment is out of scope by design -- the target is the closer.

Pure functions only: no I/O, no model call, nothing written. NEVER GATES.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Straight and typographic apostrophes stripped before matching, so "district's"
# and "classroom's" match on their stem. Mirrors src/quote_detect._APOSTROPHE_RE.
_APOSTROPHE_RE = re.compile(r"['’‘]")
_SENTENCE_SPLIT_RE = re.compile(r"[.!?]+")


def _norm(text: str) -> str:
    """Lowercase, strip intra-word apostrophes, collapse whitespace. The string
    every pattern below is matched against."""
    return re.sub(r"\s+", " ", _APOSTROPHE_RE.sub("", (text or "").lower())).strip()


def closer_of(comment: str) -> str:
    """The comment's CLOSER: its last non-empty sentence. The thematic
    monoculture lives in the closing move, so the detector reads only here (see
    the module docstring's precision note). A trailing question is the common
    case; a final punch fragment is still its own sentence and is returned."""
    parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(_norm(comment)) if p.strip()]
    return parts[-1] if parts else ""


@dataclass(frozen=True)
class ThesisPattern:
    """One thesis-cluster signal. `closer_re` finds it in the closer; `post_re`
    is the found-not-fitted guard -- if the POST also matches it, the closer's
    use is FOUND (the post owns the concept) and not flagged. `post_re` defaults
    to `closer_re`; give it a broader stem when the post would own the concept
    with a related word (post says "classrooms", closer says "cross-classroom")."""
    label: str
    closer_re: re.Pattern
    post_re: re.Pattern


def _p(label: str, closer: str, post: str | None = None) -> ThesisPattern:
    cre = re.compile(closer)
    return ThesisPattern(label, cre, re.compile(post) if post else cre)


# The thesis cluster: HuddleUp's visible-implementation / peer-visibility /
# does-it-spread-or-fade territory, as it recurs in generated closers. Curated
# and NON-EXHAUSTIVE -- growing it trades false negatives for false positives on
# the margin, and because the census never gates, err toward the distinctive.
# Each entry's `post_re` licenses the term when the post itself raises it.
THESIS_PATTERNS: tuple[ThesisPattern, ...] = (
    _p("spread", r"\bspread(s|ing)?\b"),
    _p("scale-across", r"\b(scale|carry|travel|ripple)s?\s+across\b"),
    _p("cross-classroom",
       r"\b(cross[- ]?classroom|across\b[^.?!]{0,30}\bclassrooms?|other classrooms|"
       r"each classroom|classroom to classroom)\b",
       r"\bclassrooms?\b"),
    _p("reinvent-alone", r"\breinvent"),
    _p("in-isolation", r"\b(in isolation|in their own rooms?|on their own island|"
                       r"behind closed doors)\b"),
    _p("quietly-fade",
       r"\b(quietly|slid back|slips? back|fade[sd]?|faded|went back to)\b"),
    _p("took-vs-reverted",
       r"\b(which|what|whether)\b[^.?!]{0,50}\b(took|held|stuck|survived|reverted|"
       r"holds?|stick|stuck around)\b"),
    _p("stay-visible",
       r"\b(stay|stays?|remain|remains?|kept?|keep) (it )?visible\b|\bvisibilit(y|ies)\b|"
       r"\bmade? visible\b|\bsee(ing)? (it|them|each other|one another)\b",
       r"\bvisib|\bseeing\b"),
    _p("collective-vs-individual",
       r"\b(collective|shared knowledge|whole (district|team|school)s?|"
       r"district'?s? knowledge|organization'?s? knowledge)\b",
       r"\b(collective|whole district|district'?s knowledge)\b"),
    _p("does-it-transfer",
       r"\b(does|will) (it|this|that|the (learning|practice|work))\b[^.?!]{0,40}"
       r"\b(transfer|carry forward|stick|last|hold|spread)\b"),
)


def thesis_import_spans(comment: str, post: str) -> list[str]:
    """Every FITTED thesis-import found in the comment's CLOSER, as
    "label: 'matched text'" strings, deduped in pattern order.

    A pattern fires when its `closer_re` matches the closer AND its `post_re`
    does NOT match the source post -- the concept is imported, not drawn from the
    post. A pattern whose concept the post itself raises is FOUND and omitted
    (the mirror exception). Empty list means the closer is not a fitted import by
    this proxy -- either it avoids the cluster, or every cluster term it uses is
    owned by the post. This never gates anything; the offline census reads it.
    """
    closer = closer_of(comment)
    if not closer:
        return []
    npost = _norm(post)
    spans: list[str] = []
    seen: set[str] = set()
    for pat in THESIS_PATTERNS:
        m = pat.closer_re.search(closer)
        if not m:
            continue
        if pat.post_re.search(npost):
            continue  # found, not fitted: the post owns the concept
        s = f"{pat.label}: {m.group(0).strip()!r}"
        if s not in seen:
            seen.add(s)
            spans.append(s)
    return spans
