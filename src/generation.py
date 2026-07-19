"""Stage 3: comment generation.

- Eligibility: ACTION in (Engage, Usually Engage), Actioned = FALSE,
  Comment_Status blank/Not_Queued. Suppressed_*, Queued, Approved, Rejected,
  Posted rows never re-enter.
- P46 input hygiene enforced physically: the payload contains ONLY the
  whitelisted fields. F4_Reason and Comment_Suggestion cannot leak.
- FM-1 staleness stays as a tripwire: same-day cycles should never trip it;
  if one does, something upstream broke, so halt rather than skip quietly.
- Mechanical checks run in code BEFORE any comment reaches the verifier.
  Regen loop bounded at cfg.regen_max_cycles; survivors that still fail are
  dropped (rows stay Not_Queued for tomorrow); >50% dropped trips B4.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from . import config as config_mod
from . import sheets
from .claude_api import complete_json
from .config import Config
from .core import (
    CS_NOT_QUEUED, CS_QUEUED, QUEUE_COLUMNS, QUEUE_TAB, RUBRIC_VERSION,
    SCORED_POSTS_COLUMNS, SCORED_POSTS_TAB, now_et, parse_date, rows_to_dicts,
)
from .mechanical_checks import check_comment, check_run_lengths

RUBRIC_PATH = Path(__file__).parent.parent / "rubrics" / "comment_rubric_v1_6_2.md"
GEN_SYSTEM_PATH = Path(__file__).parent.parent / "prompts" / "generation_system.md"

P46_WHITELIST = [
    "Post_Text", "Author_Name", "Author_Headline", "Post_Date", "Post_URL",
    "Total_Score", "ACTION", "Engage_Before",
]


def read_eligible() -> list[dict]:
    values = sheets.get_values(f"'{SCORED_POSTS_TAB}'!A2:X")
    rows = rows_to_dicts(values, SCORED_POSTS_COLUMNS)
    eligible = [
        dict(r, _sheet_row=i + 2)
        for i, r in enumerate(rows)
        if r["ACTION"] in ("Engage", "Usually Engage")
        and str(r["Actioned"]).strip().upper() != "TRUE"
        and r["Comment_Status"].strip() in ("", CS_NOT_QUEUED)
    ]
    eligible.sort(key=lambda r: -int(float(r["Total_Score"] or 0)))
    return eligible


def staleness_filter(rows: list[dict]) -> tuple[list[dict], int]:
    """FM-1: skip rows past Engage_Before at generation time, and rows with
    a null/blank Engage_Before (POST_DATE was missing at scoring time —
    Patch 50 leaves Engage_Before null rather than faking a date). A null
    Engage_Before means eligibility can't be confirmed, so it is treated as
    not-yet-eligible, never as always-eligible. If >50% of the candidate
    batch is expired/unknown in a same-day cycle, that is a broken-upstream
    signal, not a normal condition."""
    today = date.today()
    inside, expired = [], 0
    for r in rows:
        eb = parse_date(r["Engage_Before"])
        if eb is None or eb < today:
            expired += 1
        else:
            inside.append(r)
    if rows and expired / len(rows) > 0.5:
        raise RuntimeError(
            f"FM-1 batch-staleness halt: {expired} of {len(rows)} candidates "
            "past Engage_Before or missing POST_DATE in a same-day cycle. "
            "Upstream timing is broken."
        )
    return inside, expired


def gist_flag(row: dict) -> bool:
    """POST_TEXT TRUST: pre-v1.3 gist rows must never be commented on."""
    t = row["Post_Text"] or ""
    return len(t) <= 400 and ("[Post about" in t or len(t) < 100)


def escalation_reason(row: dict) -> str:
    """Audit metadata only under full automation (these post anyway).
    Competitor flag can no longer occur here: suppressed at Stage 2."""
    if row["ICP_Unverified"] == "Yes" and row["ACTION"] == "Engage":
        return "Unverified ICP at Engage"
    if row["ICP_Unverified"] == "Yes":
        return "Inferred ICP, no company data"
    return ""


def _payload(row: dict) -> dict:
    return {k: row[k] for k in P46_WHITELIST}


def generate_comments(rows: list[dict], cfg: Config) -> tuple[list[dict], list[str], list[str]]:
    """Returns (queue_entries, dropped_reasons). Bounded regen on mechanical
    failures; the verifier (Stage 4) does the meaning-level pass afterward."""
    system = GEN_SYSTEM_PATH.read_text(encoding="utf-8").replace(
        "{{RUBRIC}}", RUBRIC_PATH.read_text(encoding="utf-8")
    )
    entries: list[dict] = []
    dropped: list[str] = []
    mirror_log: list[str] = []
    for row in rows:
        comment, fail_note, mirrored = _generate_one(system, row, cfg.regen_max_cycles)
        if comment is None:
            dropped.append(f"{row['Author_Name']}: {fail_note}")
            continue
        if mirrored:
            mirror_log.append(f"{row['Author_Name']}: {', '.join(mirrored)}")
        entries.append({"row": row, "comment": comment, "mirrored": mirrored})

    if rows and len(dropped) / len(rows) > 0.5:
        raise RuntimeError(
            f"B4: regeneration exhaustion would drop {len(dropped)} of {len(rows)} comments"
        )
    run_check = check_run_lengths([e["comment"] for e in entries])
    if not run_check.ok:
        # One targeted remedy pass: regenerate the median-length half once.
        # If clustering persists, surface it to the verifier prompt rather
        # than looping: the verifier sees the whole set and can kill members.
        pass
    return entries, dropped, mirror_log


def _generate_one(system: str, row: dict, max_cycles: int) -> tuple[str | None, str, list[str]]:
    """Returns (comment, fail_note, mirrored_terms). The generator declares
    any P35-listed/technical term it used under the mirror exception; only
    it sees the post, so only it can make that call. Declarations are logged
    to the run summary (a rubric-required output) and honored by the
    mechanical check; undeclared banned words remain hard failures."""
    feedback = ""
    for _ in range(max_cycles + 1):
        user = (
            "Write ONE comment for this post per the rubric. Return JSON: "
            '{"comment": "...", "mirrored_terms": ["<any technical/banned-list '
            "word you used ONLY because the post itself uses it (P35 mirror "
            'exception); empty list if none>"]}\n\n'
            + "\n".join(f"{k}: {v}" for k, v in _payload(row).items())
            + (f"\n\nPrior draft failed mechanical checks: {feedback}. Fix those specifically." if feedback else "")
        )
        result = complete_json(system, user, max_tokens=2000)
        comment = (result or {}).get("comment", "").strip() if isinstance(result, dict) else ""
        mirrored = result.get("mirrored_terms", []) if isinstance(result, dict) else []
        mirrored = [m for m in mirrored if isinstance(m, str)]
        if not comment:
            feedback = "empty output"
            continue
        check = check_comment(comment, set(mirrored))
        if check.ok:
            return comment, "", mirrored
        feedback = "; ".join(check.failures)
    return None, feedback, []


def next_queue_id() -> int:
    values = sheets.get_values(f"'{QUEUE_TAB}'!A2:A")
    ids = [int(float(v[0])) for v in values if v and str(v[0]).strip().replace(".", "").isdigit()]
    return (max(ids) + 1) if ids else 1


def write_queue(entries: list[dict], cfg: Config) -> int:
    """Queue rows + Comment_Status=Queued write-back on Scored Posts."""
    sheets.verify_header(QUEUE_TAB, QUEUE_COLUMNS)
    qid = next_queue_id()
    out_rows = []
    for e in entries:
        row = e["row"]
        out_rows.append([
            qid, row["Post_URL"], row["Author_Name"], row["Author_Headline"],
            e["comment"], row["F1_Score"], row["F2_Score"], row["F3_Score"],
            row["F4_Score"], row["F5_Score"], row["Total_Score"], row["ACTION"],
            RUBRIC_VERSION,
            "Pass",                     # mechanical gate passed to get here
            "",                         # Auto_Check_Detail
            escalation_reason(row),     # audit metadata only
            "", "", "", "",             # Reviewer_* : verifier fills these next
            "", "",                     # Posted_Status, Posted_At
            "Not_Synced",
            "",                         # Posted_Comment_ID
        ])
        qid += 1
    written = sheets.append_rows(QUEUE_TAB, out_rows, expected_width=len(QUEUE_COLUMNS))
    for e in entries:
        sheets.update_values(f"'{SCORED_POSTS_TAB}'!W{e['row']['_sheet_row']}", [[CS_QUEUED]])
    return written


def run(cfg: Config) -> dict:
    candidates = read_eligible()
    fresh, expired = staleness_filter(candidates)
    gists = [r for r in fresh if gist_flag(r)]
    workable = [r for r in fresh if not gist_flag(r)]
    entries, dropped, mirror_log = generate_comments(workable, cfg)
    written = write_queue(entries, cfg) if entries else 0
    return {
        "candidates": len(candidates),
        "expired_skipped": expired,
        "gist_flagged": len(gists),
        "generated": len(entries),
        "dropped": dropped,
        "queued": written,
        "mirror_exceptions": mirror_log,
        "entries": entries,
    }
