"""Sheet maintenance: schema and version-pin upkeep on the live spreadsheet.

WHY THIS EXISTS. Every patch that changes QUEUE_COLUMNS or a version pin leaves
a matching edit on the live sheet that no code path performs, and those have
been carried as manual handoff items ("add the AA header", "sync the Cheat
Sheet to v1.19"). Handoff items get forgotten, and a queue whose header is one
column short of QUEUE_COLUMNS is exactly the silent-corruption class this repo
has paid for before. This script makes those edits a reviewable, re-runnable
artifact instead of a note in a chat.

PLAN/APPLY. Default mode is `report`: it reads, prints exactly what it would
change, and writes NOTHING. `apply` performs only the writes report listed.
Run report first, read it, then apply -- the same posture the probe takes
toward its confirm gate.

WHAT IT WILL NEVER DO, enforced in code rather than by intention (see
FORBIDDEN_CONFIG_KEYS): it will not touch generation_enabled,
verifier_enabled, daily_post_cap, weekend_post_cap or pipeline_enabled. Those
decide whether comments post to a real person's LinkedIn account, they are the
account owner's call, and they must not be one dispatch click away from
flipping. A run that is asked to change one aborts.

SCOPE. Writes at most: the Comment_Review_Queue header row (append-only, via
sheets.ensure_columns) and the verifier_version Config key. Everything else it
reports for a human to act on, because guessing a cell address on a tab this
script cannot see is how you overwrite something that mattered.

Run:  SHEET_MAINT_MODE=report python sheet_maintenance.py
"""
from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, ".")
from src import config as config_mod
from src import sheets
from src.core import (CONFIG_TAB, QUEUE_COLUMNS, QUEUE_TAB, RUBRIC_VERSION,
                      SPREADSHEET_ID)

# Hard block. Not a convention -- a list this script checks before every write.
# These five decide whether the pipeline generates and posts; changing them is
# an owner decision made deliberately in the sheet, never a side effect of a
# maintenance run that was dispatched to fix a header.
FORBIDDEN_CONFIG_KEYS = frozenset({
    "pipeline_enabled", "generation_enabled", "verifier_enabled",
    "daily_post_cap", "weekend_post_cap",
    # [stage 7c, 2026-08-14] default_hourly_cap / default_max_per_wake /
    # default_ramp_days: the per-account defaults a blank Accounts
    # Hourly_Cap / Max_Per_Wake / Ramp_Start_Date cell inherits (see
    # src/config.py, docs/multi_account_priority_plan_2026-08-12.md). Same
    # reason as the caps above -- they decide how fast a real LinkedIn
    # identity is allowed to post / ramp up, so they must not be one
    # dispatch click away from flipping.
    "default_hourly_cap", "default_max_per_wake", "default_ramp_days",
})

# Config keys this script is allowed to write, and the value each should hold.
# Derived from the repo, never hardcoded twice: verifier_version's target comes
# from the same default the preflight already checks against the prompt's
# identity line, so this cannot drift from what shipped.
def _managed_config_targets() -> dict[str, str]:
    return {"verifier_version": config_mod.Config(raw={}).verifier_version}


def _fail(msg: str) -> None:
    print(f"\nABORT: {msg}", file=sys.stderr)
    sys.exit(1)


def report_queue_schema() -> tuple[list[str], list[str]]:
    """Returns (actual_header, missing). Read-only."""
    actual = sheets.get_values(f"'{QUEUE_TAB}'!1:1")
    actual = [c.strip() for c in (actual[0] if actual else [])]
    missing = [c for c in QUEUE_COLUMNS if c not in actual]
    print(f"\n[queue schema] '{QUEUE_TAB}'")
    print(f"  code expects {len(QUEUE_COLUMNS)} columns; sheet header has {len(actual)}")
    if missing:
        print(f"  MISSING (would be APPENDED at the end, never inserted): {missing}")
    else:
        print("  no missing columns -- nothing to do")
    extra = [c for c in actual if c and c not in QUEUE_COLUMNS]
    if extra:
        # Not a defect. Humans add columns; ensure_columns tolerates them and
        # leaves them where they are. Reported so the run is not silent about
        # what it saw.
        print(f"  human-added columns present, left untouched: {extra}")
    return actual, missing


def _version_ordinal(value: str | None) -> int | None:
    """PURE. `verifier_v7` -> 7. None for anything that is not that shape, so a
    hand-edited or unrecognised value is treated as unknown rather than as 0 --
    0 would compare as older than everything and license a downgrade over it."""
    m = re.fullmatch(r"verifier_v(\d+)", (value or "").strip())
    return int(m.group(1)) if m else None


def _is_downgrade(key: str, have: str | None, want: str,
                  correct_from: str | None = None) -> bool:
    """NEVER WRITE A VERSION OLDER THAN THE SHEET ALREADY HAS.

    This script derives its targets from the code it ships alongside, which is
    what stops them drifting from what actually shipped -- but it means running
    it from an OLD branch would derive an OLD target and silently regress the
    live sheet. A stale verifier_version stamps Reviewed_By with a version that
    never judged the comment, corrupting the audit trail, and it would do so
    without any error. That hazard is real: this script was first run from a
    branch cut off master, where the derived target was two versions behind
    live.

    Enforced here rather than by remembering which branch to dispatch from.
    An UNPARSEABLE live value also blocks. It is not a downgrade we can prove,
    but it is a value some human typed deliberately, and silently overwriting a
    hand edit is the same class of harm as a version regression -- a change
    nobody asked for, with no error. Blocking reports it instead, which is the
    outcome a human can act on.

    THE ONE DELIBERATE EXCEPTION: `correct_from`. [2026-11-25] The sheet held
    `verifier_v10` while the prompt and the code default were both
    `verifier_v9`, and no v10 prompt has ever existed on any branch, so every
    v9 review was stamped v10. The fix is a downgrade by definition, this guard
    rightly refuses it, and the sheet is not reachable by hand from here. So a
    run may correct the live value only when the dispatcher NAMES it exactly:
    `correct_from` must equal the live value character for character. A
    guessed, stale or blank `correct_from` changes nothing. The value written is
    still the code-derived target, never anything typed at dispatch, so this
    can only bring the sheet back to what the code ships.
    """
    if key != "verifier_version":
        return False
    if (correct_from and correct_from.strip() and have is not None
            and have.strip() == correct_from.strip()):
        return False
    a, b = _version_ordinal(have), _version_ordinal(want)
    if have is not None and have.strip() and a is None:
        return True          # hand-edited / unrecognised -> never clobber it
    return a is not None and b is not None and b < a


def report_config(cfg_raw: dict[str, str],
                  correct_from: str | None = None) -> dict[str, str]:
    """Prints the live operator state and returns the managed-key diff.
    `correct_from` is passed to _is_downgrade; see its docstring."""
    print(f"\n[config] '{CONFIG_TAB}' -- live values (READ ONLY for the blocked keys)")
    for k in sorted(FORBIDDEN_CONFIG_KEYS):
        print(f"  {k:22} = {cfg_raw.get(k, '(unset -> code default applies)')!r}   [BLOCKED]")

    diff: dict[str, str] = {}
    print("  --")
    for key, want in _managed_config_targets().items():
        have = cfg_raw.get(key)
        blocked = _is_downgrade(key, have, want, correct_from)
        if have == want:
            state = "matches"
        elif blocked:
            state = (f"BLOCKED -- {want!r} is OLDER than the sheet's {have!r}. "
                     "This branch's code is behind live; dispatch from the "
                     "branch that ships the newer version. If the sheet's "
                     "value is itself wrong, re-dispatch with "
                     f"correct_version_from={have!r}.")
        elif _is_downgrade(key, have, want):
            state = (f"WOULD CORRECT -> {want!r} (the sheet's {have!r} was "
                     "named in correct_version_from)")
        else:
            state = f"WOULD SET -> {want!r}"
        print(f"  {key:22} = {have!r}   {state}")
        if have != want and not blocked:
            diff[key] = want

    # [2026-08-12] The FULL tab, every remaining key, read-only.
    #
    # WHY THIS EXISTS: until now this report printed the five blocked keys and
    # the one managed key and nothing else, so pacing (posting_window_*,
    # min/max_spacing_minutes), breaker_tripped, unipile_account_id and
    # regen_max_cycles were invisible to every workflow in this repo --
    # dump-rows cannot read Config either. The documented consequence was that
    # "read the Config tab directly" meant opening the spreadsheet by hand, and
    # on 2026-08-04 that gap is what let a PR ship new pacing DEFAULTS while the
    # sheet defined all four of those keys at the old values: inert change,
    # green suite, a title claiming ~25/day. The sheet is authoritative at
    # runtime; a maintenance report that cannot show it is not a report.
    #
    # Printed, never written. These keys are outside both the blocked set and
    # the managed set, which means this script has no opinion about them at
    # all -- it cannot write them in either mode, and listing them here does
    # not change that. The values are operator state (windows, spacings, an
    # account id already printed in full by account-health.yml), not secrets;
    # GOOGLE_SERVICE_ACCOUNT_JSON and ANTHROPIC_API_KEY live in env, never in
    # this tab. If a future key ever does hold a credential, it must not be
    # stored here in the first place.
    accounted = FORBIDDEN_CONFIG_KEYS | set(_managed_config_targets())
    rest = sorted(set(cfg_raw) - accounted)
    print("  --")
    print(f"  [{len(cfg_raw)} keys live on the tab; {len(rest)} not covered above]")
    for k in rest:
        print(f"  {k:22} = {cfg_raw[k]!r}   [read-only here]")
    return diff


# [2026-08-02] Version-scan precision. The first live run (Actions run
# 30735485062) reported 17 cells and only 3 were real: Data Dashboard!B17
# ("v1.8"), Project Dashboard!B22 ("Governed by comment_rubric_v1_7.md") and
# !B25 ("Live on comment_rubric_v1_7.md"). The other 14 were the Cheat Sheet's
# CHANGELOG -- rows like "v1.4 · P34 total ban on dash-separated..." and a
# column of bare versions v1.0-v1.3 / v1.4 / v1.5 / v1.5.1 / v1.6. A changelog
# is SUPPOSED to contain old version numbers. Telling a reader to "EDIT BY
# HAND" a historical record is not merely noise: 14 false positives against 3
# real ones trains them to skip the section, which costs the 3.
#
# THE PROXY, STATED. What this approximates: "this cell DECLARES the current
# version" as opposed to "this cell RECORDS an old one". What it actually
# checks, in order:
#   1. a declaring phrase near the version ("governed by", "live on",
#      "currently", "version:") -> declaration;
#   2. otherwise a BARE version cell (nothing but a version once separators are
#      stripped) -> declaration, UNLESS its column holds several such cells, in
#      which case the column is a changelog's version column and none of it is
#      a declaration. This second clause is why "v1.4" in Cheat Sheet A97 is
#      skipped while the identical-looking "v1.8" in Data Dashboard B17 is
#      flagged -- shape alone cannot separate them, only context can.
#   3. a version mentioned inside prose with no declaring phrase is NOT
#      flagged.
# KNOWN MISSES, both deliberate: a declaration phrased in words this list does
# not carry ("the rubric we run is v1.7") is missed, and a changelog column of
# only one or two rows still reads as a declaration. Both fail toward SILENCE
# on a hand-maintained tab this script must never write to, which is the safe
# direction -- the cost is a human edit not prompted for, not a cell wrongly
# overwritten.
# The leading (?<![A-Za-z0-9]) rather than \b is load-bearing: "_" IS a word
# character, so \b never matches between the "_" and the "v" of
# `comment_rubric_v1_7.md`, and a \b version of this pattern silently failed to
# see the two Project Dashboard cells that are the clearest real declarations
# on the whole sheet. Caught by testing against the live run's actual strings.
VERSION_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9])v(\d+)[._](\d+)(?:[._](\d+))?(?![0-9])", re.IGNORECASE)
# Deliberately NOT a bare "version": the Project Dashboard carries "version
# strings re-synced 2026-07-22", which is prose about versions, not a claim
# about which one is live. "version:" with the colon is a declaration; the word
# alone is not.
DECLARING_PHRASE_RE = re.compile(
    r"\b(governed by|live on|currently|current version|now on|in use|"
    r"running on|version\s*:)", re.IGNORECASE)
VERSION_LIST_COLUMN_MIN = 3   # >= this many bare-version cells in one column
                              # reads as a changelog's version column


def _versions_in(cell: str) -> list[str]:
    """PURE. Normalized version tokens in a cell: `v1_7` and `v1.7` both ->
    `v1.7`, so a filename reference compares equal to a prose one."""
    return [f"v{m.group(1)}.{m.group(2)}" + (f".{m.group(3)}" if m.group(3) else "")
            for m in VERSION_TOKEN_RE.finditer(cell or "")]


def _is_bare_version_cell(cell: str) -> bool:
    """PURE. True when the cell is nothing but version token(s) and separators
    -- "v1.4", "v1.0-v1.3", "v1.5.1". Prose containing a version is not bare."""
    stripped = VERSION_TOKEN_RE.sub("", cell or "")
    return bool(_versions_in(cell)) and not re.search(r"[A-Za-z0-9]", stripped)


def _stale_cells(rows: list[list], current: str) -> list[tuple[str, str]]:
    """PURE -- the whole judgment, separated from the sheet read so it is
    testable against real fixtures. Returns [(A1 address, cell)] for cells that
    look like they DECLARE a version other than `current`."""
    bare_per_column: dict[int, int] = {}
    for row in rows:
        for c, cell in enumerate(row):
            if isinstance(cell, str) and _is_bare_version_cell(cell):
                bare_per_column[c] = bare_per_column.get(c, 0) + 1

    out: list[tuple[str, str]] = []
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            if not isinstance(cell, str):
                continue
            found = _versions_in(cell)
            if not found or current in found:
                continue
            declaring = bool(DECLARING_PHRASE_RE.search(cell))
            bare = (_is_bare_version_cell(cell)
                    and bare_per_column.get(c, 0) < VERSION_LIST_COLUMN_MIN)
            if declaring or bare:
                out.append((f"{chr(65 + c)}{r + 1}", cell))
    return out


def report_version_strings() -> None:
    """Read-only scan for stale rubric-version DECLARATIONS on human-facing
    tabs. See _stale_cells and the proxy note above for what "declaration"
    means and what it knowingly misses.

    Deliberately does NOT write. The cheat-sheet and dashboard layouts are
    hand-maintained by Derek and this script cannot see them; picking a cell
    address blind is how you overwrite a cell that mattered. It reports the
    address and the current value so a human edits the right one.
    """
    print(f"\n[version pins] scanning human-facing tabs for strings != {RUBRIC_VERSION}")
    meta = sheets._service().spreadsheets().get(spreadsheetId=SPREADSHEET_ID).execute()
    titles = [s["properties"]["title"] for s in meta.get("sheets", [])]
    targets = [t for t in titles
               if any(w in t.lower() for w in ("cheat", "dashboard", "rubric"))]
    if not targets:
        print(f"  no cheat-sheet/dashboard tab found. Tabs present: {titles}")
        return
    for tab in targets:
        try:
            rows = sheets.get_values(f"'{tab}'!A1:Z200")
        except Exception as exc:  # noqa: BLE001 -- one unreadable tab must not kill the run
            print(f"  {tab}: could not read ({type(exc).__name__})")
            continue
        hits = _stale_cells(rows, RUBRIC_VERSION)
        if hits:
            print(f"  {tab}: {len(hits)} cell(s) DECLARING a version that is not "
                  f"{RUBRIC_VERSION} -- EDIT BY HAND:")
            for addr, val in hits[:20]:
                print(f"      {addr}  {val[:90]!r}")
        else:
            print(f"  {tab}: clean (nothing stale found)")


def main() -> int:
    mode = os.environ.get("SHEET_MAINT_MODE", "report").strip().lower()
    if mode not in ("report", "apply"):
        _fail(f"SHEET_MAINT_MODE must be 'report' or 'apply', got {mode!r}")

    print("=" * 74)
    print(f"SHEET MAINTENANCE -- mode={mode.upper()}"
          + ("  (READ ONLY, nothing will be written)" if mode == "report" else "  (WRITES ENABLED)"))
    print(f"  rubric={RUBRIC_VERSION}  queue schema={len(QUEUE_COLUMNS)} columns")
    print("  BLOCKED from every mode: " + ", ".join(sorted(FORBIDDEN_CONFIG_KEYS)))
    print("=" * 74)

    # Belt and braces: if a future edit ever adds one of the blocked keys to the
    # managed set, fail before touching the sheet rather than after.
    overlap = FORBIDDEN_CONFIG_KEYS & set(_managed_config_targets())
    if overlap:
        _fail(f"managed targets include blocked keys {sorted(overlap)} -- refusing to run")

    _, missing = report_queue_schema()
    cfg_raw = config_mod.load().raw
    correct_from = os.environ.get("SHEET_MAINT_CORRECT_VERSION_FROM", "").strip() or None
    if correct_from:
        print(f"\n  correct_version_from={correct_from!r}: a verifier_version "
              "downgrade is allowed only if the sheet holds exactly this value")
    cfg_diff = report_config(cfg_raw, correct_from)
    report_version_strings()

    print("\n" + "-" * 74)
    if mode == "report":
        planned = len(missing) + len(cfg_diff)
        print(f"REPORT ONLY. {planned} change(s) would be made. Nothing was written.")
        print("Re-dispatch with mode=apply to perform exactly the changes above.")
        return 0

    if not missing and not cfg_diff:
        print("APPLY: nothing to do -- the sheet already matches the code.")
        return 0

    if missing:
        header = sheets.ensure_columns(QUEUE_TAB, QUEUE_COLUMNS)
        print(f"APPLIED: queue header now {len(header)} columns; appended {missing}")
    for key, want in cfg_diff.items():
        config_mod.set_value(key, want)
        print(f"APPLIED: config {key} -> {want!r}")

    print("\nRe-run in report mode to confirm the sheet now matches the code.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
