"""Clone the pipeline spreadsheet into a NEW spreadsheet, tab by tab.

Run via .github/workflows/sheet-clone.yml, which carries the one secret
(GOOGLE_SERVICE_ACCOUNT_JSON). Brent asked on 2026-11-25 for a fresh file to
replace the whole pipeline spreadsheet; this is the copy half. Pointing the
pipeline at the new file (src/core.py SPREADSHEET_ID) is a separate PR.

The SOURCE is always src/core.py SPREADSHEET_ID and is only ever READ. Every
write goes through _dest_write(), which refuses the source ID, so no mode can
change the live file.

Modes:

  whoami  READ-ONLY. Print the service account's email (the address the new
          file must be shared with as Editor). The email is not a credential;
          nothing else from the key is printed.
  report  READ-ONLY. Source and destination tab lists side by side, and what
          the copy would not carry (named ranges, protected ranges,
          IMPORTRANGE formulas, the bound Apps Script).
  copy    WRITE (destination only). For every source tab the destination lacks
          (or every listed tab with --replace): sheets.copyTo, which carries
          values, formulas, formatting, validation, conditional formats and
          charts; then rename "Copy of X" back to X and match hidden/colour.
          Then put the tabs in source order, drop the destination's untouched
          default "Sheet1", and run the FORMULA PASS: copyTo cannot resolve a
          cross-tab reference to a tab that is not in the destination yet, so
          every source formula whose destination text differs is rewritten.
          Needs --confirm COPY.
  verify  READ-ONLY. Compare every tab's displayed values, source vs
          destination. Exit 1 if any cell that is NOT a formula differs.
          Formula cells can differ legitimately (NOW(), IMPORTRANGE awaiting
          "Allow access"), so they are counted and listed, not failed.

The source keeps being written by the live pipeline while this runs, so a
verify after a copy can show rows appended since. Re-copy those tabs with
--replace at cutover.

Exit codes: 0 ok, 1 mismatch / refused, 2 not configured.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

from src import sheets
from src.core import SPREADSHEET_ID

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{20,100}$")
WRITE_CELLS_PER_CALL = 500


def q(tab: str) -> str:
    return "'" + tab.replace("'", "''") + "'"


def col_letters(col: int) -> str:
    """0-based column index -> A1 letters (0 -> A, 25 -> Z, 26 -> AA)."""
    out = ""
    col += 1
    while col:
        col, rem = divmod(col - 1, 26)
        out = chr(65 + rem) + out
    return out


def a1(tab: str, row: int, col: int) -> str:
    """0-based row/col -> a single-cell A1 range on `tab`."""
    return f"{q(tab)}!{col_letters(col)}{row + 1}"


def validate_dest(dest: str, source: str = SPREADSHEET_ID) -> str | None:
    """Why `dest` is unusable as a clone target, or None if it is usable."""
    dest = (dest or "").strip()
    if not dest:
        return "no destination spreadsheet ID given"
    if not _ID_RE.match(dest):
        return f"{dest!r} does not look like a spreadsheet ID (paste the ID, not the URL)"
    if dest == source:
        return "destination is the SOURCE spreadsheet; refusing to copy a file into itself"
    return None


def plan_copy(src_titles: list[str], dst_titles: list[str],
              only: list[str] | None, replace: bool) -> tuple[list[str], list[str]]:
    """Return (to_copy, to_delete_first) in source order.

    Without replace, a tab the destination already has is skipped (a rerun
    resumes). With replace, listed tabs that exist are deleted then recopied;
    replace without an explicit tab list is refused by the caller."""
    wanted = [t for t in src_titles if only is None or t in only]
    have = set(dst_titles)
    if replace:
        return wanted, [t for t in wanted if t in have]
    return [t for t in wanted if t not in have], []


def _cell(grid: list[list], r: int, c: int) -> str:
    if r < len(grid) and c < len(grid[r]):
        v = grid[r][c]
        return "" if v is None else str(v)
    return ""


def formula_fixes(src: list[list], dst: list[list]) -> list[tuple[int, int, str]]:
    """Cells where the source holds a formula and the destination's text differs.

    Both grids are values rendered as FORMULA. Only source formulas are
    rewritten: a plain value that differs is a data difference, which `verify`
    reports and the formula pass must not paper over."""
    fixes = []
    for r, row in enumerate(src):
        for c, v in enumerate(row):
            if isinstance(v, str) and v.startswith("=") and _cell(dst, r, c) != v:
                fixes.append((r, c, v))
    return fixes


def grid_diff(src_vals: list[list], dst_vals: list[list],
              src_formulas: list[list]) -> tuple[list, list]:
    """Compare displayed values. Returns (data_diffs, formula_diffs), each a
    list of (row, col, src, dst). A cell counts as a formula cell when the
    SOURCE holds a formula there."""
    data, formula = [], []
    rows = max(len(src_vals), len(dst_vals))
    for r in range(rows):
        cols = max(len(src_vals[r]) if r < len(src_vals) else 0,
                   len(dst_vals[r]) if r < len(dst_vals) else 0)
        for c in range(cols):
            s, d = _cell(src_vals, r, c), _cell(dst_vals, r, c)
            if s != d:
                f = _cell(src_formulas, r, c)
                (formula if f.startswith("=") else data).append((r, c, s, d))
    return data, formula


def copied_title(title: str) -> str:
    """The title copyTo gives a copied sheet (the API's own naming)."""
    return f"Copy of {title}"


# ---- API layer (everything below touches Google) ----

def _svc():
    return sheets._service()


def _meta(sid: str) -> dict:
    resp = sheets._execute(_svc().spreadsheets().get(
        spreadsheetId=sid,
        fields="sheets.properties,namedRanges.name,sheets.protectedRanges.protectedRangeId"),
        idempotent=True)
    return resp


def _props(meta: dict) -> list[dict]:
    return sorted((s["properties"] for s in meta.get("sheets", [])),
                  key=lambda p: p.get("index", 0))


def _grid(sid: str, tab: str, render: str) -> list[list]:
    resp = sheets._execute(_svc().spreadsheets().values().get(
        spreadsheetId=sid, range=q(tab), valueRenderOption=render), idempotent=True)
    return resp.get("values", [])


def _dest_write(dest: str):
    """The only door to a write. Re-checks the destination every time."""
    err = validate_dest(dest)
    if err:
        raise SystemExit(f"REFUSED write: {err}")
    return _svc().spreadsheets()


def _batch_update(dest: str, requests: list[dict]) -> dict:
    return sheets._execute(_dest_write(dest).batchUpdate(
        spreadsheetId=dest, body={"requests": requests}), idempotent=False)


def do_whoami() -> int:
    info = json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"])
    print(f"service account: {info.get('client_email', '(no client_email in key)')}")
    print("Share the new spreadsheet with this address as Editor.")
    return 0


def do_report(dest: str | None) -> int:
    sm = _meta(SPREADSHEET_ID)
    src = _props(sm)
    print(f"SOURCE {SPREADSHEET_ID}: {len(src)} tabs")
    named = [n["name"] for n in sm.get("namedRanges", [])]
    prot = sum(len(s.get("protectedRanges", [])) for s in sm.get("sheets", []))
    print(f"  named ranges (NOT copied by copyTo): {len(named)} {named[:20]}")
    print(f"  protected ranges (NOT copied): {prot}")
    print("  bound Apps Script (NOT copied): recreate the Engagement Log onEdit by hand")
    dst_titles = []
    if dest:
        dst_titles = [p["title"] for p in _props(_meta(dest))]
        print(f"DEST {dest}: {len(dst_titles)} tabs")
    for p in src:
        g = p.get("gridProperties", {})
        mark = "present" if p["title"] in dst_titles else "missing"
        print(f"  {p['index']:>2} {p['title']!r:45} {g.get('rowCount')}x{g.get('columnCount')}"
              f"{' hidden' if p.get('hidden') else ''}  dest:{mark if dest else '-'}")
    extra = [t for t in dst_titles if t not in {p['title'] for p in src}]
    if extra:
        print(f"  dest-only tabs: {extra}")
    return 0


def _write_fixes(dest: str, tab: str, fixes: list) -> None:
    for i in range(0, len(fixes), WRITE_CELLS_PER_CALL):
        chunk = fixes[i:i + WRITE_CELLS_PER_CALL]
        data = [{"range": a1(tab, r, c), "values": [[v]]} for r, c, v in chunk]
        sheets._execute(_dest_write(dest).values().batchUpdate(
            spreadsheetId=dest,
            body={"valueInputOption": "USER_ENTERED", "data": data}), idempotent=True)


def do_copy(dest: str, only: list[str] | None, replace: bool) -> int:
    src = _props(_meta(SPREADSHEET_ID))
    src_titles = [p["title"] for p in src]
    if only:
        unknown = [t for t in only if t not in src_titles]
        if unknown:
            print(f"REFUSED: not source tabs: {unknown}")
            return 1
    dst_before = _props(_meta(dest))
    to_copy, to_delete = plan_copy(src_titles, [p["title"] for p in dst_before], only, replace)
    by_title = {p["title"]: p for p in src}
    dst_ids = {p["title"]: p["sheetId"] for p in dst_before}

    for t in to_delete:
        _batch_update(dest, [{"deleteSheet": {"sheetId": dst_ids[t]}}])
        print(f"deleted dest tab {t!r} (replace)")

    for t in to_copy:
        p = by_title[t]
        new = sheets._execute(_svc().spreadsheets().sheets().copyTo(
            spreadsheetId=SPREADSHEET_ID, sheetId=p["sheetId"],
            body={"destinationSpreadsheetId": _require_dest(dest)}), idempotent=False)
        props = {"sheetId": new["sheetId"], "title": t, "hidden": bool(p.get("hidden"))}
        fields = "title,hidden"
        if "tabColorStyle" in p:
            props["tabColorStyle"] = p["tabColorStyle"]
            fields += ",tabColorStyle"
        _batch_update(dest, [{"updateSheetProperties": {"properties": props, "fields": fields}}])
        print(f"copied {t!r} (was {new.get('title')!r})")

    # Source order, then drop an untouched default tab the source does not have.
    after = _props(_meta(dest))
    ids = {p["title"]: p["sheetId"] for p in after}
    order = [{"updateSheetProperties": {"properties": {"sheetId": ids[t], "index": i},
                                        "fields": "index"}}
             for i, t in enumerate(src_titles) if t in ids]
    if order:
        _batch_update(dest, order)
    for p in after:
        if p["title"] not in by_title and p["title"] in ("Sheet1", "Sheet 1") \
                and not _grid(dest, p["title"], "FORMULA"):
            _batch_update(dest, [{"deleteSheet": {"sheetId": p["sheetId"]}}])
            print(f"removed empty default tab {p['title']!r}")

    # FORMULA PASS over every copied tab: cross-tab references resolve only
    # once all tabs exist, and a --replace delete can #REF other tabs' formulas.
    total = 0
    for t in src_titles:
        if t not in ids:
            continue
        fixes = formula_fixes(_grid(SPREADSHEET_ID, t, "FORMULA"), _grid(dest, t, "FORMULA"))
        if fixes:
            _write_fixes(dest, t, fixes)
            print(f"formula pass {t!r}: rewrote {len(fixes)} cells")
            total += len(fixes)
    print(f"COPY DONE: {len(to_copy)} tabs copied, {total} formula cells rewritten. Run verify next.")
    return 0


def _require_dest(dest: str) -> str:
    err = validate_dest(dest)
    if err:
        raise SystemExit(f"REFUSED write: {err}")
    return dest


def do_verify(dest: str, only: list[str] | None) -> int:
    src_titles = [p["title"] for p in _props(_meta(SPREADSHEET_ID))]
    dst_titles = set(p["title"] for p in _props(_meta(dest)))
    bad = 0
    for t in src_titles:
        if only and t not in only:
            continue
        if t not in dst_titles:
            print(f"MISSING {t!r}")
            bad += 1
            continue
        sv = _grid(SPREADSHEET_ID, t, "FORMATTED_VALUE")
        dv = _grid(dest, t, "FORMATTED_VALUE")
        sf = _grid(SPREADSHEET_ID, t, "FORMULA")
        data, formula = grid_diff(sv, dv, sf)
        status = "OK" if not data else "DATA DIFF"
        print(f"{status:9} {t!r}: {len(sv)} rows, {len(data)} data diffs, "
              f"{len(formula)} formula-cell diffs")
        for r, c, s, d in (data[:3] + formula[:2]):
            print(f"           {col_letters(c)}{r + 1}: src={s[:60]!r} dest={d[:60]!r}")
        if data:
            bad += 1
    print(f"VERIFY {'PASS' if not bad else 'FAIL'}: {bad} tab(s) with data differences or missing")
    return 0 if not bad else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("mode", choices=["whoami", "report", "copy", "verify"])
    ap.add_argument("--dest", default=os.environ.get("CLONE_DEST_ID", ""))
    ap.add_argument("--tabs", default=os.environ.get("CLONE_TABS", ""),
                    help="comma-separated tab names; blank = all")
    ap.add_argument("--replace", action="store_true",
                    default=os.environ.get("CLONE_REPLACE", "").lower() == "true")
    ap.add_argument("--confirm", default=os.environ.get("CLONE_CONFIRM", ""))
    a = ap.parse_args(argv)
    if not os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON"):
        print("GOOGLE_SERVICE_ACCOUNT_JSON not set")
        return 2
    only = [t.strip() for t in a.tabs.split(",") if t.strip()] or None
    if a.mode == "whoami":
        return do_whoami()
    dest = a.dest.strip()
    if a.mode == "report":
        if dest and (err := validate_dest(dest)):
            print(f"REFUSED: {err}")
            return 1
        return do_report(dest or None)
    if err := validate_dest(dest):
        print(f"REFUSED: {err}")
        return 1
    if a.mode == "verify":
        return do_verify(dest, only)
    if a.confirm != "COPY":
        print("REFUSED: copy needs --confirm COPY")
        return 1
    if a.replace and not only:
        print("REFUSED: --replace needs an explicit --tabs list (it deletes and recopies them)")
        return 1
    return do_copy(dest, only, a.replace)


if __name__ == "__main__":
    sys.exit(main())
