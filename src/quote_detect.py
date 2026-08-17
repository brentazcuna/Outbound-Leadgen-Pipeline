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
`docs/quote_detector_spec_2026-08-17.md`.
"""
from __future__ import annotations

import re
from typing import Iterator

# The rubric's OWN definition of a quote (rubric 3h RULE 5): "an unmistakable
# four-plus-word lift of the post's wording." Four is the rubric's number, not
# an invented threshold.
MIN_RUN_WORDS = 4

# A quotation-marked span this long, when it also appears in the post, is a
# quote even below MIN_RUN_WORDS: the quotation marks are the "presented AS a
# quotation" half of the rubric's definition.
MIN_QUOTED_WORDS = 2

# A matched run must carry at least this many tokens that are NOT stopwords.
# This is the ONE precision guard, and it is a PROXY (CLAUDE.md "state a proxy
# as a proxy"): an all-function-word run ("the fact that the") happens to be
# four words long but is not a lift worth flagging. The stoplist below is small
# and knowingly non-exhaustive; it improves precision and makes no claim about
# English. It is why the threshold alone does not over-fire on connective runs.
MIN_CONTENT_WORDS = 2

# Deliberately short. Anything not here counts as a content word. Growing this
# list trades false positives for false negatives on the margin; because the
# census never gates, err toward flagging -- keep it minimal.
STOPWORDS = frozenset(
    "a an and are as at be been but by for from had has have he her his i if in into is "
    "it its me my no not of on or our so that the their them then there these they this "
    "to was we were what when which who will with you your".split()
)

_WORD_RE = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> list[str]:
    """Normalize to a list of word tokens: lowercase, punctuation dropped,
    whitespace collapsed. The join key for every comparison below."""
    return _WORD_RE.findall((text or "").lower())


def _content_ok(run: list[str]) -> bool:
    """A run flags only if it carries >= MIN_CONTENT_WORDS non-stopword tokens."""
    return sum(1 for w in run if w not in STOPWORDS) >= MIN_CONTENT_WORDS


def _is_sublist(sub: list[str], seq: list[str]) -> bool:
    """True if `sub` appears as a CONTIGUOUS run inside `seq`."""
    if not sub or len(sub) > len(seq):
        return False
    first = sub[0]
    for p in range(len(seq) - len(sub) + 1):
        if seq[p] == first and seq[p:p + len(sub)] == sub:
            return True
    return False


def _runs(ctoks: list[str], ptoks: list[str]) -> Iterator[tuple[int, int]]:
    """Yield (start, length) of NON-OVERLAPPING maximal comment runs, each a
    contiguous verbatim sublist of the post of length >= MIN_RUN_WORDS.

    For each comment position it takes the longest match against ANY post
    occurrence of that token, so a run is a genuine contiguous lift, not a
    stitch of separate 4-grams landing at different post locations.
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


def _quoted_inners(comment: str) -> list[str]:
    """The inner text of every DOUBLE-quoted span in the comment (straight and
    typographic). Single quotes are deliberately NOT treated as quotation marks:
    the straight apostrophe is a contraction ("don't"), and mistaking it for a
    quote delimiter would manufacture spurious spans. A single-quoted lift is
    still caught by the >=4-word verbatim path."""
    t = (comment or "").replace("“", '"').replace("”", '"')
    return re.findall(r'"([^"]+)"', t)


def quote_spans(comment: str, post: str) -> list[str]:
    """Every verbatim lift of `post` found in `comment`, as normalized strings.

    Two ways to qualify, per the rubric definition:
      1. a contiguous verbatim run of >= MIN_RUN_WORDS words (with the
         content-word guard), OR
      2. a DOUBLE-quoted span of >= MIN_QUOTED_WORDS words that also appears
         verbatim in the post.

    Empty list means no lift -- i.e. paraphrase, the rule-5 default. This never
    gates anything; it is read by the offline census only.
    """
    ctoks = _tokens(comment)
    ptoks = _tokens(post)
    spans: list[str] = []
    seen: set[str] = set()

    for start, length in _runs(ctoks, ptoks):
        run = ctoks[start:start + length]
        if _content_ok(run):
            s = " ".join(run)
            if s not in seen:
                seen.add(s)
                spans.append(s)

    for inner in _quoted_inners(comment):
        qt = _tokens(inner)
        if len(qt) >= MIN_QUOTED_WORDS and _content_ok(qt) and _is_sublist(qt, ptoks):
            s = " ".join(qt)
            if s not in seen:
                seen.add(s)
                spans.append(s)

    return spans
