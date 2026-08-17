"""Detect verbatim lifts of a source post inside a generated comment.

POST-AWARE, and deliberately kept OUT of `src/mechanical_checks.py`. That module
is where the POST-BLIND `rule5_flags` lives. Rule 5 "prefer paraphrase over
verbatim quoting" (P99) was kept out of `rule5_flags` and the verifier for one
structural reason: both are post-blind (P50) -- they never receive the source
post, so they cannot tell a paraphrase from a quotation OF THE POST. This module
is the complement: it is the piece that DOES see the post, used only by the
offline, read-only quote census (`quote_census.py`). Keeping the two in separate
modules makes that P50/P99 seam structural rather than conventional -- nothing
here can reach the generation path without crossing a module boundary whose
docstring says why it must not.

Pure functions only: no I/O, no model call, nothing written. See
`docs/quote_detector_spec_2026-08-17.md` (precision pass v1.1, #239).

PRECISION PASS (#239). The first live census (run 32050479786) showed the raw
4-word threshold over-fires: a 3-word domain term ("science of reading") crosses
four words the moment an article rides along ("the science of reading"), and
contraction artifacts ("doesn t") inflate a run's length. The true distinctive-
lift rate is ~10-15% (near Derek's ~10%); the raw rate was ~40%. Three fixes,
all here, none a denylist:
  1. TRIM boundary stopwords, then require the TRIMMED run >= MIN_RUN_WORDS.
     "the science of reading" -> "science of reading" (3) -> drops; a genuine
     "move from insights to implementation" (5, no boundary stops) survives.
  2. STRIP intra-word apostrophes before tokenizing, so "doesn't" is one token
     and cannot pad a run to the threshold as "doesn" + "t".
  3. ONE definition of a qualifying quote (`_qualifies`): trimmed run >= 4 words.
     A DOUBLE-quoted >=4-word lift is, by construction, itself a >=4-word
     verbatim run, so the verbatim-run path already catches it -- there is no
     separate quoted path to maintain. This drops the v1 "quoted >=2-word span
     flags" behavior deliberately (a short quoted mirror term no longer flags),
     and removes the run/quoted duplication the #236 review flagged.

Precision over recall, by design: this feeds an ALERT-RATE metric, so losing a
few borderline true positives to make the number mean something is the right
trade. Stated as the proxy it is (CLAUDE.md "state a proxy as a proxy").
"""
from __future__ import annotations

import re
from typing import Iterator

# The rubric's OWN definition of a quote (rubric 3h RULE 5): "an unmistakable
# four-plus-word lift of the post's wording" -- measured AFTER boundary
# stopwords are trimmed off. Four is the rubric's number, not an invented one.
MIN_RUN_WORDS = 4

# Deliberately short. Anything not here counts as a content word. This list does
# double duty: it is what a run is TRIMMED by at its boundaries (fix 1), which
# subsumes the v1 "content-word guard" -- a run trimmed to non-stopword ends and
# still >= 4 words necessarily carries >= 2 distinct content words, so no
# separate content check is needed. Growing this list trades false positives for
# false negatives on the margin; because the census never gates, keep it minimal.
STOPWORDS = frozenset(
    "a an and are as at be been but by for from had has have he her his i if in into is "
    "it its me my no not of on or our so that the their them then there these they this "
    "to was we were what when which who will with you your".split()
)

# Straight and typographic apostrophes, stripped BEFORE tokenizing so a
# contraction collapses to a single token ("doesn't" -> "doesnt"). Without this
# the tokenizer split it into "doesn" + "t", inflating run length and printing a
# bare " t " in the reported span (fix 2).
_APOSTROPHE_RE = re.compile(r"['’‘]")
_WORD_RE = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> list[str]:
    """Normalize to a list of word tokens: lowercase, intra-word apostrophes
    stripped, punctuation dropped, whitespace collapsed. The join key for every
    comparison below."""
    return _WORD_RE.findall(_APOSTROPHE_RE.sub("", (text or "").lower()))


def _qualifies(run: list[str]) -> list[str] | None:
    """The single definition of a qualifying quote. Trim leading/trailing
    stopwords, then accept only if the TRIMMED run is still >= MIN_RUN_WORDS
    words. Returns the trimmed run (what the census reports), or None.

    Trimming is what turns the raw threshold into a precision instrument: it
    strips the articles and connectives that let a short shared term reach four
    words, while leaving a genuine multi-word lift intact.
    """
    lo, hi = 0, len(run)
    while lo < hi and run[lo] in STOPWORDS:
        lo += 1
    while hi > lo and run[hi - 1] in STOPWORDS:
        hi -= 1
    trimmed = run[lo:hi]
    return trimmed if len(trimmed) >= MIN_RUN_WORDS else None


def _runs(ctoks: list[str], ptoks: list[str]) -> Iterator[tuple[int, int]]:
    """Yield (start, length) of NON-OVERLAPPING maximal comment runs, each a
    contiguous verbatim sublist of the post of length >= MIN_RUN_WORDS.

    For each comment position it takes the longest match against ANY post
    occurrence of that token, so a run is a genuine contiguous lift, not a
    stitch of separate 4-grams landing at different post locations. Boundary
    trimming happens later in `_qualifies`; the raw run is found maximal first.
    """
    pindex: dict[str, list[int]] = {}
    for i, t in enumerate(ptoks):
        pindex.setdefault(t, []).append(i)
    i, n, m = 0, len(ctoks), len(ptoks)
    while i < n:
        best = 0
        for p in pindex.get(ctoks[i], ()):
            length = 0
            while i + length < n and p + length < m and ctoks[i + length] == ptoks[p + length]:
                length += 1
            if length > best:
                best = length
        if best >= MIN_RUN_WORDS:
            yield i, best
            i += best
        else:
            i += 1


def quote_spans(comment: str, post: str) -> list[str]:
    """Every verbatim lift of `post` found in `comment`, as normalized strings.

    A lift is a contiguous verbatim run shared with the post that, once its
    boundary stopwords are trimmed, is still >= MIN_RUN_WORDS words (see
    `_qualifies`). A quotation-marked lift needs no special path: a >=4-word
    quoted span is itself a >=4-word verbatim run and is caught here, while a
    short quoted mirror term ("small groups") falls below the threshold and is
    deliberately not flagged.

    Empty list means no lift -- i.e. paraphrase, the rule-5 default. This never
    gates anything; it is read by the offline census only.
    """
    ctoks = _tokens(comment)
    ptoks = _tokens(post)
    spans: list[str] = []
    seen: set[str] = set()

    for start, length in _runs(ctoks, ptoks):
        trimmed = _qualifies(ctoks[start:start + length])
        if trimmed is not None:
            s = " ".join(trimmed)
            if s not in seen:
                seen.add(s)
                spans.append(s)

    return spans
