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
import time

from googleapiclient.errors import HttpError

from src import sheets
from src.core import SPREADSHEET_ID

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{20,100}$")
WRITE_CELLS_PER_CALL = 500
# Sheets allows 60 read requests per minute per user, shared by source and
# dest (and by the live pipeline's service account). Runs 45650768738 and
# 45651193726 exhausted the 429 retries; pace reads instead.
READ_INTERVAL_S = 1.1
_last_read = [0.0]


def read_wait(last: float, now: float, interval: float) -> float:
    """Seconds to sleep so reads stay at least `interval` apart."""
    return max(0.0, last + interval - now)


def _read_pause() -> None:
    time.sleep(read_wait(_last_read[0], time.monotonic(), READ_INTERVAL_S))
    _last_read[0] = time.monotonic()
# Cell-copy fallback (used when copyTo returns a 5xx: Scored Posts, ~1.28M
# cells, 500s every time). These CellData fields are exactly what the user
# typed plus how it looks; effective/formatted values are derived by Sheets.
COPYABLE_CELL_FIELDS = "userEnteredValue,userEnteredFormat,dataValidation,note,textFormatRuns"
CELL_COPY_ROWS = 500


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


def stale_formula_cells(src_formulas: list[list], src_vals: list[list],
                        dst_vals: list[list]) -> list[tuple[int, int, str]]:
    """Formula cells whose formula text already matches but whose dest value
    differs from the source's.

    Why: a tab copied before a tab it references caches "Unresolved sheet
    name" and does NOT recalculate when that tab arrives, so formula_fixes
    (text compare) sees nothing. Under IFERROR the stale error shows as 0 or
    a default, not as an error, so an error-only test misses it (Dashboard v2,
    verify run 45651193726). Re-entering the identical formula forces the
    recalc (measured 2026-11-26 on 'Live Stats'!W4) and is harmless where the
    difference is real live drift. Plain values are never written.

    A differing NON-formula cell may be spill output (ARRAYFORMULA / MAP) of
    an anchor whose own value already matches: 'Dashboard v2'!M13:T13 anchor
    rows 13..2362, so N24 read 0 against the source's 14 while N13 matched
    (verify run 45653139537). Which anchor feeds a cell is not knowable from
    the grid, so any such difference re-enters EVERY formula on the tab
    (re-entering N13 alone fixed N24, measured 2026-11-26)."""
    formulas = [(r, c, f) for r, row in enumerate(src_formulas)
                for c, f in enumerate(row) if isinstance(f, str) and f.startswith("=")]
    is_formula = {(r, c) for r, c, _ in formulas}
    rows = max(len(src_vals), len(dst_vals))
    for r in range(rows):
        cols = max(len(src_vals[r]) if r < len(src_vals) else 0,
                   len(dst_vals[r]) if r < len(dst_vals) else 0)
        for c in range(cols):
            if (r, c) not in is_formula and _cell(dst_vals, r, c) != _cell(src_vals, r, c):
                return formulas
    return [(r, c, f) for r, c, f in formulas
            if _cell(dst_vals, r, c) != _cell(src_vals, r, c)]


def has_formula(grid: list[list]) -> bool:
    return any(isinstance(v, str) and v.startswith("=") for row in grid for v in row)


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


def staging_title(title: str) -> str:
    """The title a cell-copy builds under; renamed to `title` only when done,
    so a half-built tab never looks finished to a rerun."""
    return f"{title} (cloning)"


def stale_tabs(dst_titles: list[str], to_copy: list[str], src_titles: list[str]) -> list[str]:
    """Leftovers of an interrupted copy of a tab about to be copied: a
    "Copy of X" whose rename never ran, or an unfinished "X (cloning)".
    Never names a title the source itself has."""
    src, have = set(src_titles), set(dst_titles)
    return [s for t in to_copy for s in (copied_title(t), staging_title(t))
            if s in have and s not in src]


def row_chunks(n_rows: int, size: int) -> list[tuple[int, int]]:
    """[start, end) row ranges covering 0..n_rows exactly once."""
    return [(s, min(s + size, n_rows)) for s in range(0, n_rows, size)]


def retarget(obj, sheet_id: int):
    """Deep copy with every GridRange's sheetId pointed at `sheet_id`
    (in these structures `sheetId` appears only inside GridRanges)."""
    if isinstance(obj, dict):
        return {k: (sheet_id if k == "sheetId" else retarget(v, sheet_id)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [retarget(v, sheet_id) for v in obj]
    return obj


def copyable_rows(resp: dict) -> list[dict]:
    """RowData from a spreadsheets.get, cut down to COPYABLE_CELL_FIELDS."""
    keep = set(COPYABLE_CELL_FIELDS.split(","))
    sheets_ = resp.get("sheets") or [{}]
    data = sheets_[0].get("data") or [{}]
    return [{"values": [{k: v for k, v in cell.items() if k in keep}
                        for cell in row.get("values", [])]}
            for row in data[0].get("rowData", [])]


def sheet_level_requests(src_sheet: dict, sheet_id: int) -> list[dict]:
    """batchUpdate requests recreating a source sheet's conditional formats,
    merges, banding, basic filter and column widths on `sheet_id`.

    Knowingly NOT recreated (copyTo would have kept them): charts, row
    heights, row/column groups, filter views, developer metadata. `verify`
    compares values, so it cannot see these; the cell copy prints the chart
    count so a loss is visible."""
    reqs = []
    for i, rule in enumerate(src_sheet.get("conditionalFormats", [])):
        reqs.append({"addConditionalFormatRule": {"rule": retarget(rule, sheet_id), "index": i}})
    for m in src_sheet.get("merges", []):
        reqs.append({"mergeCells": {"range": retarget(m, sheet_id), "mergeType": "MERGE_ALL"}})
    for b in src_sheet.get("bandedRanges", []):
        b = {k: v for k, v in b.items() if k != "bandedRangeId"}
        reqs.append({"addBanding": {"bandedRange": retarget(b, sheet_id)}})
    if "basicFilter" in src_sheet:
        reqs.append({"setBasicFilter": {"filter": retarget(src_sheet["basicFilter"], sheet_id)}})
    for d in src_sheet.get("data", []):
        start = d.get("startColumn", 0)
        for c, cm in enumerate(d.get("columnMetadata", [])):
            props = {k: cm[k] for k in ("pixelSize", "hiddenByUser") if k in cm}
            if props:
                reqs.append({"updateDimensionProperties": {
                    "range": {"sheetId": sheet_id, "dimension": "COLUMNS",
                              "startIndex": start + c, "endIndex": start + c + 1},
                    "properties": props, "fields": ",".join(props)}})
    return reqs


FILE_PROPS = ("timeZone", "locale")


def file_props_fix(src: dict, dst: dict) -> dict | None:
    """updateSpreadsheetProperties request making the dest file's time zone and
    locale match the source's, or None when they already match.

    Why: a new file takes its owner's account defaults (the dest was created
    as Asia/Shanghai, measured 2026-11-26), and TODAY()/NOW() in Dashboard v2
    and Live Stats evaluate in the FILE's time zone, so "today's" counts would
    roll over at the wrong hour. Tab copies never carry file-level settings."""
    diff = {k: src[k] for k in FILE_PROPS if k in src and src.get(k) != dst.get(k)}
    if not diff:
        return None
    return {"updateSpreadsheetProperties": {"properties": diff, "fields": ",".join(diff)}}


# ---- API layer (everything below touches Google) ----

def _svc():
    return sheets._service()


def _meta(sid: str) -> dict:
    resp = sheets._execute(_svc().spreadsheets().get(
        spreadsheetId=sid,
        fields="sheets.properties,namedRanges.name,sheets.protectedRanges.protectedRangeId"),
        idempotent=True)
    return resp


def _file_props(sid: str) -> dict:
    _read_pause()
    return sheets._execute(_svc().spreadsheets().get(
        spreadsheetId=sid, fields="properties(timeZone,locale)"),
        idempotent=True).get("properties", {})


def _props(meta: dict) -> list[dict]:
    return sorted((s["properties"] for s in meta.get("sheets", [])),
                  key=lambda p: p.get("index", 0))


def _grid(sid: str, tab: str, render: str) -> list[list]:
    _read_pause()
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
    print("  bound Apps Script (NOT copied, and by decision not recreated in the new file)")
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
    fix = file_props_fix(_file_props(SPREADSHEET_ID), _file_props(dest))
    if fix:
        _batch_update(dest, [fix])
        print(f"file settings: set {fix['updateSpreadsheetProperties']['properties']}")
    dst_before = _props(_meta(dest))
    to_copy, to_delete = plan_copy(src_titles, [p["title"] for p in dst_before], only, replace)
    by_title = {p["title"]: p for p in src}
    dst_ids = {p["title"]: p["sheetId"] for p in dst_before}

    for t in to_delete:
        _batch_update(dest, [{"deleteSheet": {"sheetId": dst_ids[t]}}])
        print(f"deleted dest tab {t!r} (replace)")

    _drop_tabs(dest, stale_tabs([p["title"] for p in _props(_meta(dest))], to_copy, src_titles))

    for t in to_copy:
        _copy_tab(dest, by_title[t])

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
        sf = _grid(SPREADSHEET_ID, t, "FORMULA")
        fixes = formula_fixes(sf, _grid(dest, t, "FORMULA"))
        if fixes:
            _write_fixes(dest, t, fixes)
            print(f"formula pass {t!r}: rewrote {len(fixes)} cells")
            total += len(fixes)
        # Values cached before a referenced tab existed (text already equal).
        if has_formula(sf):
            stale = stale_formula_cells(sf, _grid(SPREADSHEET_ID, t, "FORMATTED_VALUE"),
                                        _grid(dest, t, "FORMATTED_VALUE"))
            if stale:
                _write_fixes(dest, t, stale)
                print(f"formula pass {t!r}: re-entered {len(stale)} formulas (value or spill differed)")
                total += len(stale)
    print(f"COPY DONE: {len(to_copy)} tabs copied, {total} formula cells rewritten. Run verify next.")
    return 0


def _drop_tabs(dest: str, titles: list[str]) -> None:
    if not titles:
        return
    ids = {p["title"]: p["sheetId"] for p in _props(_meta(dest))}
    for t in titles:
        if t in ids:
            _batch_update(dest, [{"deleteSheet": {"sheetId": ids[t]}}])
            print(f"removed leftover dest tab {t!r} from an interrupted copy")


def _copy_to(dest: str, p: dict) -> None:
    t = p["title"]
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


def _cell_copy(dest: str, p: dict) -> None:
    """Rebuild one tab from its CellData in row chunks. Types survive exactly
    (userEnteredValue carries number / string / bool / formula as stored), so
    long numeric IDs and leading-zero strings are never re-parsed."""
    t = p["title"]
    g = dict(p.get("gridProperties", {}))
    nrows, ncols = g.get("rowCount", 1000), g.get("columnCount", 26)
    last = col_letters(ncols - 1)
    meta = sheets._execute(_svc().spreadsheets().get(
        spreadsheetId=SPREADSHEET_ID, ranges=[f"{q(t)}!A1:{last}1"],
        fields="sheets(properties.sheetId,conditionalFormats,merges,bandedRanges,basicFilter,"
               "charts.chartId,data(startColumn,columnMetadata(pixelSize,hiddenByUser)))"),
        idempotent=True)
    src_sheet = next(s for s in meta.get("sheets", [])
                     if s.get("properties", {}).get("sheetId") == p["sheetId"])
    props = {"title": staging_title(t), "gridProperties": g}
    if "tabColorStyle" in p:
        props["tabColorStyle"] = p["tabColorStyle"]
    new_id = _batch_update(dest, [{"addSheet": {"properties": props}}])[
        "replies"][0]["addSheet"]["properties"]["sheetId"]
    written = 0
    for s, e in row_chunks(nrows, CELL_COPY_ROWS):
        _read_pause()
        rows = copyable_rows(sheets._execute(_svc().spreadsheets().get(
            spreadsheetId=SPREADSHEET_ID, ranges=[f"{q(t)}!A{s + 1}:{last}{e}"],
            fields=f"sheets.data.rowData.values({COPYABLE_CELL_FIELDS})"), idempotent=True))
        if not any(r["values"] for r in rows):
            continue
        # Same cells, same content every time: safe to retry on a 5xx.
        sheets._execute(_dest_write(dest).batchUpdate(spreadsheetId=dest, body={"requests": [
            {"updateCells": {"rows": rows, "fields": COPYABLE_CELL_FIELDS,
                             "start": {"sheetId": new_id, "rowIndex": s, "columnIndex": 0}}}]}),
            idempotent=True)
        written += len(rows)
    reqs = sheet_level_requests(src_sheet, new_id)
    if reqs:
        _batch_update(dest, reqs)
    _batch_update(dest, [{"updateSheetProperties": {
        "properties": {"sheetId": new_id, "title": t, "hidden": bool(p.get("hidden"))},
        "fields": "title,hidden"}}])
    print(f"cell-copied {t!r}: {written} rows, {len(reqs)} sheet-level requests; "
          f"charts NOT copied: {len(src_sheet.get('charts', []))}")


def _copy_tab(dest: str, p: dict) -> str:
    """copyTo, falling back to a cell copy on a server error. Returns the
    method used. A 4xx is a real refusal (permissions, bad id) and is raised."""
    try:
        _copy_to(dest, p)
        return "copyTo"
    except HttpError as exc:
        status = sheets._status(exc) or 0
        if status < 500:
            raise
        print(f"copyTo {p['title']!r} failed with HTTP {status}; falling back to a cell copy")
    # A failed copyTo may still have left a "Copy of X" behind.
    _drop_tabs(dest, [copied_title(p["title"])])
    _cell_copy(dest, p)
    return "cells"


def _require_dest(dest: str) -> str:
    err = validate_dest(dest)
    if err:
        raise SystemExit(f"REFUSED write: {err}")
    return dest


def do_verify(dest: str, only: list[str] | None) -> int:
    src_titles = [p["title"] for p in _props(_meta(SPREADSHEET_ID))]
    dst_titles = set(p["title"] for p in _props(_meta(dest)))
    bad = 0
    sp, dp = _file_props(SPREADSHEET_ID), _file_props(dest)
    if file_props_fix(sp, dp):
        print(f"FILE DIFF: src={sp} dest={dp}")
        bad += 1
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
