"""Census the opener of the last N POSTED comments in Comment_Review_Queue:
the first-sentence opening-bigram distribution (the opener-monoculture axis),
the "most X skip/skate past" flattery-opener rate, and the em/en-dash leak
rate. $0, READ-ONLY, no Anthropic calls. [C2, 2026-09-19]

WHY THIS EXISTS. The closer axis has had a measurement tool for a year
(measure_frames.py, and saturated_closers feeds the generator up front). The
OPENER axis has not, and the 2026-09-01 batch measurement that motivated the
P109/P113 opener rule -- "~10 of 25 opened on 'The [X] is the part I keep
coming back to'" -- was done by hand, once. This is the repeatable, live
version: it reports the opener-stem distribution the same way the closer census
reports closers, plus the two specific leaks Derek asked to see -- the "most X
skip past" flattery opener that the rule-5 patch bans, and em/en dashes that
rule 5 bans but that (as of 2026-09-19) only FLAG and do not gate.

It is deliberately a REPORTING census, not a gate: it feeds Derek's live read
of the account's voice, and its opener-stem tokenizer is the SAME one
src.mechanical_checks.closer_signature uses (imported, not re-implemented) so
the numbers here and any future opener-novelty check cannot drift.

COST: $0 by construction. The only external call is src.sheets.get_values()
against Comment_Review_Queue -- one Sheets read. It imports no write function,
never imports src.claude_api / src.generation, and the workflow that runs it
(.github/workflows/census-openers.yml) places only GOOGLE_SERVICE_ACCOUNT_JSON
in the env -- no ANTHROPIC_API_KEY, no APIFY_TOKEN -- so it cannot spend a cent.

WHAT THIS CANNOT TELL YOU. The opening bigram is a STRUCTURAL fingerprint, not
a quality judgment: two comments sharing a bigram may be a real monoculture or
may be two unrelated sentences that happen to start the same two words. The
"most X skip" regex is a PROXY for the flattery construction (see
FLATTERY_OPENER_RE) -- it catches the literal shape, not every rhetorical
cousin. Read the printed evidence sentences, not just the counts.

WHY IT COUNTS THROUGH THE LEDGER. "Posted" is decided by
ledger.counts_as_posted (the union of status and evidence), never a private
predicate here -- the divergence between two sites answering "did it post" is
the whole reason src/ledger.py exists (see census_discrepancies.py).

Do NOT run locally without GOOGLE_SERVICE_ACCOUNT_JSON -- it fails on the
Sheets read. Use workflow_dispatch on census-openers.yml.

Run:  python census_openers.py            (in CI; GOOGLE_SERVICE_ACCOUNT_JSON only)
      python census_openers.py --last 150 (default 150)
"""
from __future__ import annotations

import argparse
import io
import re
import sys
from collections import Counter

# Windows console is cp1252 by default and the corpus carries smart quotes and
# em dashes cp1252 cannot encode. errors="replace" is this repo's convention for
# tolerating that rather than crashing mid-report (measure_frames.py, run_suites.py).
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

sys.path.insert(0, ".")
from src import ledger, sheets
from src.core import QUEUE, QUEUE_COLUMNS, rows_to_dicts
from src.core import BANNED_DASH_RE
from src.mechanical_checks import _sentences, closer_signature

# The flattery opener the P109/P113 rule-5 patch bans: "most <who> skip/skate
# past <the thing you nailed>", which flatters the author as the exception. A
# PROXY for the CONSTRUCTION, not a phrase list -- anchored on the "most ...
# <glide-verb> <past/over/by>" shape rather than any content words, and kept
# deliberately wide on the verb (the generator slid "chewing on" to "coming
# back to" once, so a single verb would be dodged). Reported, never gated here.
_GLIDE_VERB = (r"skip|skips|skipped|skate|skates|skated|gloss|glosses|glossed|"
               r"breeze|breezes|breezed|skim|skims|skimmed|slide|slides|slid|"
               r"sail|sails|sailed|glide|glides|glided|rush|rushes|rushed|"
               r"blow|blows|blew|race|races|raced|jump|jumps|jumped|move|moves|moved")
FLATTERY_OPENER_RE = re.compile(
    r"\bmost\b[^.?!]{0,40}?\b(?:" + _GLIDE_VERB + r")\b\s+(?:past|over|by|right\s+past)\b",
    re.IGNORECASE,
)


def _cell(row: dict, name: str) -> str:
    v = row.get(name)
    return str(v).strip() if v is not None else ""


def _opening_bigram(sentence: str) -> str:
    """The opening two words of a sentence, tokenized EXACTLY as
    closer_signature._opening does (letters and apostrophes, lowercased) so the
    opener stems reported here line up one-for-one with the closer stems that
    census reports and with any future opener-novelty gate."""
    words = re.findall(r"[a-z']+", sentence.lower())
    return " ".join(words[:2])


def first_sentence(text: str) -> str:
    sents = _sentences(text)
    return sents[0] if sents else ""


def load_posted(last: int) -> tuple[list[dict], str, str]:
    """Read the queue, keep rows that count as posted, sort by Date_Added
    DESCENDING (blanks last), and return the most-recent `last` of them plus the
    Date_Added span actually covered. Date_Added is the row-creation day per
    Derek (src/core.py) -- the axis the C2 ask names, distinct from Posted_At."""
    raw = rows_to_dicts(sheets.get_values(QUEUE.all()), QUEUE_COLUMNS)
    posted = [r for r in raw
              if str(r.get("Queue_ID", "")).strip() and ledger.counts_as_posted(r)]
    # Blank Date_Added sorts last under DESC: an empty string is "less than" any
    # real ISO date, and reverse=True puts the greatest first, so "" lands at the
    # tail rather than masquerading as the newest row.
    posted.sort(key=lambda r: _cell(r, "Date_Added"), reverse=True)
    window = posted[:last]
    days = [_cell(r, "Date_Added") for r in window if _cell(r, "Date_Added")]
    span = (min(days), max(days)) if days else ("(none)", "(none)")
    return window, span[0], span[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--last", type=int, default=150,
                    help="how many most-recent posted comments to census")
    args = ap.parse_args()

    print("OPENER CENSUS -- $0, READ-ONLY, NO ANTHROPIC API CALLS.")
    print("Reads Comment_Review_Queue via one Sheets call and nothing else.")
    print("Writes to no tab, sheet, or file. It CANNOT SPEND.\n")

    sheets.verify_schemas(QUEUE)
    window, span_lo, span_hi = load_posted(args.last)
    n = len(window)
    if n == 0:
        print("No posted comments found. Nothing to census.")
        return 4

    print(f"Censused {n} most-recent POSTED comments (asked for {args.last}).")
    print(f"Date_Added span: {span_lo} .. {span_hi}")
    print("'Posted' = ledger.counts_as_posted (union of status + evidence).\n")

    opener_stems: Counter = Counter()
    flattery: list[tuple[str, str]] = []      # (queue_id, first sentence)
    dash_leaks: list[tuple[str, str]] = []    # (queue_id, comment)
    empty = 0
    for r in window:
        text = _cell(r, "Generated_Comment")
        qid = str(r.get("Queue_ID", "")).strip()
        if not text:
            empty += 1
            continue
        first = first_sentence(text)
        stem = _opening_bigram(first)
        if stem:
            opener_stems[stem] += 1
        # Flattery: primarily an OPENER move, so match the first sentence.
        if FLATTERY_OPENER_RE.search(first):
            flattery.append((qid, first))
        if BANNED_DASH_RE.search(text):
            dash_leaks.append((qid, text))

    counted = n - empty
    print("=" * 74)
    print(f"OPENER-STEM DISTRIBUTION  (first two words of the first sentence)")
    print(f"{counted} comments with text; {empty} blank")
    print("=" * 74)
    top = opener_stems.most_common(25)
    for stem, c in top:
        pct = 100.0 * c / counted if counted else 0.0
        bar = "#" * c
        print(f"  {c:>3}  {pct:5.1f}%  {stem:<24} {bar}")
    distinct = len(opener_stems)
    top_share = (100.0 * top[0][1] / counted) if (top and counted) else 0.0
    print(f"\n  distinct opener stems: {distinct} across {counted} comments "
          f"({distinct / counted:.2f} distinct/comment)")
    print(f"  single most-common stem share: {top_share:.1f}%")

    print("\n" + "=" * 74)
    print(f"\"most X skip/skate past\" FLATTERY OPENER  (first sentence)")
    print("=" * 74)
    rate = 100.0 * len(flattery) / counted if counted else 0.0
    print(f"  {len(flattery)} / {counted}  ({rate:.1f}%)")
    for qid, sent in flattery[:20]:
        print(f"    [{qid}] {sent[:120]}")

    print("\n" + "=" * 74)
    print("EM/EN-DASH LEAK  (rule 5 bans these; today they only FLAG, not gate)")
    print("=" * 74)
    drate = 100.0 * len(dash_leaks) / counted if counted else 0.0
    print(f"  {len(dash_leaks)} / {counted}  ({drate:.1f}%)")
    for qid, text in dash_leaks[:20]:
        m = BANNED_DASH_RE.search(text)
        s = max(0, m.start() - 40)
        print(f"    [{qid}] ...{text[s:m.end() + 40]}...")

    print("\nHow to read this: the opener stem is a STRUCTURAL fingerprint, not a")
    print("quality score (closer_signature's tokenizer, applied to the FIRST")
    print("sentence). A high single-stem share is the opener-monoculture signal")
    print("the closer census already reports for closers. The flattery regex and")
    print("the dash search are PROXIES -- read the evidence lines above.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
