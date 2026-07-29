"""Measure the visibility-frame construction and cross-comment copying across
the Stem_Ablation A/B corpus. $0, READ-ONLY, no Anthropic calls.

WHY THIS EXISTS. visibility_frame() and cross_comment_sentence_sim() (both in
src/mechanical_checks.py) are REPORT-ONLY metrics -- nothing in the
enforcement path calls them, by design (see their docstrings). The only way
they earn a place in the pipeline is if someone actually reads what they say
about a real corpus. test_stem_ablation.py already wrote 20 blind A/B rows to
the 'Stem_Ablation' tab, with and without the eight worked closer examples
P61 removed. This script reads those 20 rows back, un-blinds them using the
KEY column, and reports the frame tier and cross-comment similarity for each
arm -- the same question test_stem_ablation.py's STEM reuse / SELF-sim
numbers ask, but for the specific daily-vs-periodic-visibility construction
that survived stem removal in BOTH arms (see visibility_frame's docstring for
the worked example).

COST: $0 by construction. The ONLY external call this script makes is
src.sheets.get_values() against the 'Stem_Ablation' tab -- one Sheets API
read. It never imports src.claude_api, src.generation, or anything that
talks to Anthropic, and it never writes to any sheet, tab, or file. The
workflow that runs this (.github/workflows/measure-frames.yml) places only
GOOGLE_SERVICE_ACCOUNT_JSON in the env -- no ANTHROPIC_API_KEY, no
APIFY_TOKEN -- so even a bug in this script cannot spend a cent.

WHAT THIS CANNOT TELL YOU. visibility_frame is a wordlist PROXY for one
rhetorical construction; a tier-0 comment can still be flat in some other way
the regexes don't name, and a tier-2 comment can still be a well-written,
non-templated sentence that happens to match the pattern once. Read the
evidence sentences printed below, not just the tier counts.

Do NOT run this locally without GOOGLE_SERVICE_ACCOUNT_JSON set -- it will
fail on the Sheets read. Use workflow_dispatch on measure-frames.yml.

Run:  python measure_frames.py     (in CI; GOOGLE_SERVICE_ACCOUNT_JSON only)
"""
from __future__ import annotations

import io
import sys

# Windows console is cp1252 by default, and the corpus can carry characters
# (smart quotes, em dashes) that cp1252 cannot encode. errors="replace" is
# this repo's existing convention for tolerating that rather than crashing
# mid-report (see run_suites.py's subprocess decoding for the same choice).
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

sys.path.insert(0, ".")
from src import sheets
from src.mechanical_checks import cross_comment_sentence_sim, visibility_frame

RESULTS_TAB = "Stem_Ablation"

# Zero-based column indices in RESULTS_HEADER (test_stem_ablation.py), verified
# against the live sheet rather than assumed -- see the header check in main().
# This script does not import test_stem_ablation.py: that module also imports
# src.claude_api and src.generation to make live billed calls, and importing it
# here for one constant would be the wrong coupling for a script whose entire
# point is that it cannot spend.
IDX_POST = 1
IDX_COMMENT_A = 5
IDX_COMMENT_B = 6
IDX_KEY = 15

KEY_WITH = "WITH stems (v1.8)"
KEY_WITHOUT = "WITHOUT stems (v1.9)"

NO_DRAFT = "(no draft)"


def _cell(row: list, i: int) -> str:
    return str(row[i]).strip() if i < len(row) and row[i] is not None else ""


def validate_header(header: list) -> None:
    """Abort-before-read discipline, same reasoning as sheets.verify_header:
    never trust a positional index against a tab whose columns might have
    shifted since the verified facts above were recorded. Prints exactly what
    was found at each index so a mismatch is diagnosable from the log alone,
    not guessed at."""
    problems = []
    a = _cell(header, IDX_COMMENT_A)
    b = _cell(header, IDX_COMMENT_B)
    k = _cell(header, IDX_KEY)
    if a != "Comment_A":
        problems.append(f"index {IDX_COMMENT_A}: expected 'Comment_A', found {a!r}")
    if b != "Comment_B":
        problems.append(f"index {IDX_COMMENT_B}: expected 'Comment_B', found {b!r}")
    if not k.startswith("KEY_Arm_A"):
        problems.append(f"index {IDX_KEY}: expected a cell starting with 'KEY_Arm_A', found {k!r}")
    if problems:
        print("HEADER MISMATCH on 'Stem_Ablation' row 1 -- refusing to read by position.")
        for p in problems:
            print(f"  {p}")
        print(f"  full header row found: {header}")
        sys.exit(1)


def unblind(rows: list[list]) -> tuple[list[tuple[str, str]], list[tuple[str, str]], int]:
    """Split the sheet's blind A/B columns into (post_index, comment) lists
    for the WITH and WITHOUT arms, using the KEY column that names which arm
    sat in column A for that row. Returns (with_arm, without_arm, n_skipped).

    Skipping and un-blinding happen PER COMMENT CELL, not per row: a row can
    legitimately carry a real comment in one column and '(no draft)' in the
    other (see test_stem_ablation.py's run_arm -- a call can fail for one arm
    on a post the other arm handled), so treating the row as an all-or-nothing
    unit would silently drop a usable comment alongside a missing one."""
    with_arm: list[tuple[str, str]] = []
    without_arm: list[tuple[str, str]] = []
    skipped = 0
    for i, row in enumerate(rows):
        sheet_row = i + 2  # +1 for 0-index, +1 because row 1 is the header
        key = _cell(row, IDX_KEY)
        if key not in (KEY_WITH, KEY_WITHOUT):
            print(f"BAD KEY VALUE on sheet row {sheet_row}: {key!r} "
                  f"(expected {KEY_WITH!r} or {KEY_WITHOUT!r}). Aborting -- "
                  f"un-blinding cannot proceed on an unrecognised key.")
            sys.exit(1)
        post_idx = _cell(row, IDX_POST)
        comment_a = _cell(row, IDX_COMMENT_A)
        comment_b = _cell(row, IDX_COMMENT_B)
        arm_a, arm_b = (KEY_WITH, KEY_WITHOUT) if key == KEY_WITH else (KEY_WITHOUT, KEY_WITH)

        def _route(comment: str, arm: str) -> None:
            nonlocal skipped
            if not comment or comment == NO_DRAFT:
                skipped += 1
                return
            target = with_arm if arm == KEY_WITH else without_arm
            target.append((post_idx, comment))

        _route(comment_a, arm_a)
        _route(comment_b, arm_b)
    return with_arm, without_arm, skipped


def _report_block(label: str, items: list[tuple[str, str]]) -> dict:
    """Per-comment tiers, tier counts, and cross-comment sentence similarity
    for one arm (or the pooled set). Returns the summary numbers so main()
    can build the final side-by-side table without re-deriving them."""
    print(f"\n--- {label} ({len(items)} comments) ---")
    tiers: dict[int, int] = {0: 0, 1: 0, 2: 0}
    for post_idx, comment in items:
        tier, evidence = visibility_frame(comment)
        tiers[tier] += 1
        print(f"  {post_idx}, tier {tier}, {evidence[:80]}")
    n = len(items)
    print(f"  counts: tier2 {tiers[2]}/{n}   tier1 {tiers[1]}/{n}   tier0 {tiers[0]}/{n}")

    sim = cross_comment_sentence_sim([c for _, c in items])
    print(f"  cross-comment sentence sim: pairs={sim['pairs']} "
          f"flagged={sim['flagged']} max={sim['max']:.2f}")
    if sim["top"]:
        print("  top pairs:")
        for ratio, sent_a, sent_b in sim["top"]:
            print(f"    {ratio:.2f}  {sent_a[:100]!r}  <->  {sent_b[:100]!r}")
    else:
        print("  top pairs: none")

    return {"n": n, "tier2": tiers[2], "tier1": tiers[1], "tier0": tiers[0],
            "flagged": sim["flagged"], "max": sim["max"]}


def main() -> int:
    print("MEASURE FRAMES -- $0, READ-ONLY, NO ANTHROPIC API CALLS.")
    print("This script reads the 'Stem_Ablation' tab via one Sheets API call and")
    print("nothing else. It cannot start a generation call, cannot start a scrape,")
    print("and writes to no tab, sheet, or file. It CANNOT SPEND.")

    values = sheets.get_values(f"'{RESULTS_TAB}'!A1:P200")
    if not values:
        print(f"\n'{RESULTS_TAB}' is empty. Nothing to measure.")
        return 4
    validate_header(values[0])
    data_rows = values[1:]

    with_arm, without_arm, skipped = unblind(data_rows)
    print(f"\nRead {len(data_rows)} data row(s). Un-blinded into "
          f"{len(with_arm)} WITH-arm and {len(without_arm)} WITHOUT-arm comments "
          f"({skipped} comment cell(s) skipped: empty or '{NO_DRAFT}').")

    with_stats = _report_block(KEY_WITH, with_arm)
    without_stats = _report_block(KEY_WITHOUT, without_arm)
    _report_block("POOLED (both arms)", with_arm + without_arm)

    print("\n" + "=" * 72)
    print(f"{'metric':28} {'WITH stems':>18} {'WITHOUT stems':>18}")
    print("=" * 72)
    def line(name, key, fmt="{}"):
        print(f"{name:28} {fmt.format(with_stats[key]):>18} {fmt.format(without_stats[key]):>18}")
    line("tier 2 (explicit frame)", "tier2")
    line("tier 1 (spread frame)", "tier1")
    line("tier 0 (no frame)", "tier0")
    line("flagged similar pairs", "flagged")
    line("max sentence similarity", "max", "{:.2f}")

    print("\nHow to read this: visibility_frame is a wordlist PROXY (see its")
    print("docstring in src/mechanical_checks.py) for one specific rhetorical")
    print("construction, not a quality judgment. A high tier count in one arm")
    print("says that arm leans on this construction more, not that it reads worse.")
    print("cross_comment_sentence_sim is wordlist-free and catches copying this")
    print("construction's tiers cannot: read its top pairs above before concluding")
    print("either arm is 'more original'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
