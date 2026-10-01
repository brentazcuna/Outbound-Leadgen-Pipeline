"""Auto ICP non-replier connect lane (Derek 2026-09-30).

WHAT IT DOES. Once per daily cycle, for authors we commented on from Derek's or
Adam's account who have NOT replied after `auto_connect_nonreplier_days` (Config,
default 4, 0 = off), and whose headline marks them as a rank-1/rank-2 ICP fit,
it drafts the standard non-replier connection note AND stamps it
Connection_Status="ready", so auto-connect-live sends it with no plan pass in
between. It never sends anything itself and never touches a send date or any
posting cell -- sending stays behind auto_connect's own gates (autosend_connect,
ALLOWED_LIVE_ACCOUNTS, the Accounts tab Connect_Daily_Cap).

THIS DELIBERATELY NARROWS A SAFEGUARD. auto_connect's rule is "send only
plan-verified notes": a billed draft is never trusted. This lane is Derek's
explicit exception for one narrow population, and it is built so the model
cannot write the note:
  * the ICP decision is CODE, not a model call: the scoring stage's F1 tier
    (already paid for) AND a headline keyword rule (icp_rank below);
  * the note is a FIXED template assembled in code
    (docs/connection_note_templates.md, proactive non-replier lane); the model
    supplies only the 3-8 word {brief_topic};
  * the topic is checked mechanically (validate_topic) before anything is
    written, and a failed check SKIPS the row -- no retry, no rewrite.
Brent's account is excluded STRUCTURALLY (ELIGIBLE_ACCOUNT_IDS), not by a flag.

FAIL-SOFT PER ROW. One row's model call raising or a topic failing its checks is
counted and skipped; it never costs the other rows. A top-level failure (schema
drift, a Sheets outage) propagates to main.daily, which alerts and carries on
with the cycle -- this lane must never fail the posting pipeline.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from . import denylist as denylist_mod
from . import run_log
from . import sheets
from .auto_connect import FREE_NOTE_CAP, READY_STATUS
from .claude_api import complete_json
from .core import BANNED_DASH_RE, ET, SCORED, normalize_url, rows_to_dicts

TOPIC_SYSTEM_PATH = Path(__file__).parent.parent / "prompts" / "icp_connect_topic_system.md"

# Derek (premium: the note is sent) and Adam (free: invite goes out bare). Brent
# (rQIliTedRbOpg93c7373TA) is deliberately absent -- Derek 2026-09-30. Keyed on
# the account id, never the Posted_By display name.
ELIGIBLE_ACCOUNT_IDS = frozenset({
    "eKQKCexvSMGP3V5ss9GbQQ",  # Derek Luebbe
    "jdyHpu_eTqeQbQWoQoaUaA",  # Adam Spencer
})

# The only ranks this lane may stamp. icp_rank() can return nothing else today;
# in_lane_scope() re-checks it at write time so a future rank rule cannot widen
# the lane silently.
LANE_RANKS = frozenset({1, 2})

NOTE_ENDING = " I'd like to connect and learn more about your work."
NOTE_ENDING_SHORT = " I'd like to connect."  # approved shorter ending, used only to fit the cap
STRATEGY_TAG = "Auto ICP lane {date}: non-replier {days}d, rank {rank} ({reason}); note drafted and stamped ready by code."

# ---------------------------------------------------------------------------
# ICP fit: scoring-stage F1 gate + headline keyword rule.
#
# PROXY, STATED: the keyword rule approximates "holds a senior leadership role
# AT a school or district" -- the population Derek named (superintendents,
# principals, heads of school, directors of curriculum / teaching and learning,
# district program leads). It knowingly MISSES leaders whose headline doesn't
# name the role (a bare "Educator | Leader"), and anyone whose headline also
# carries a vendor/consulting term (dual-role leaders default closed). It is
# paired with the scoring rubric's F1 tier, which is where vendors are already
# held down, so a keyword match on a vendor headline still fails the F1 gate.
# ---------------------------------------------------------------------------
TOP_F1_BY_RUBRIC = {"v2": frozenset({45, 30}), "v7": frozenset({20})}

_RANK1_RE = re.compile(
    r"\b(?:superintendent|head of (?:the )?school|headmaster|headmistress|"
    r"executive head\s?teacher|head\s?teacher)\b", re.I)
# A qualifier in front of a rank-1 title demotes it to rank 2 (an assistant or
# area superintendent, a deputy / "depute" headteacher).
_RANK1_DEMOTE_RE = re.compile(
    r"\b(?:assistant|asst\.?|associate|deputy|depute|area|regional|community)\s+$", re.I)
_RANK2_RE = re.compile(
    r"\b(?:principal(?!\s+(?:consultant|partner|engineer|product|designer|investigator|"
    r"specialist|educational|scientist|analyst|architect|advisor|adviser|(?:school\s+)?counsel(?:or|lor|ing|ling)|"
    r"coach|trainer|facilitator|at\s+\S+\s+(?:consult|partner)))|"
    r"chief academic officer|"
    r"director of (?:curriculum|instruction|teaching (?:and|&) learning|literacy|academics|"
    r"professional (?:learning|development)|school improvement)|"
    r"curriculum director)\b", re.I)
# "Executive Director" counts only with a district marker in the headline.
_EXEC_DIR_RE = re.compile(r"\bexecutive director\b", re.I)
_DISTRICT_MARKER_RE = re.compile(
    r"\b(?:school district|public schools|c\.?i\.?s\.?d|i\.?s\.?d|u\.?s\.?d|c\.?s\.?d|"
    r"county schools|city schools|district)\b", re.I)
# Vendor / seller / consulting terms ANYWHERE in the headline exclude it.
_VENDOR_RE = re.compile(
    r"\b(?:founder|co-?founder|consultant|consulting|account executive|sales|"
    r"partnerships?|vice president|vp|svp|ceo)\b", re.I)
# A tense/status qualifier directly before the matched role excludes it
# ("Former Principal", "Aspiring Superintendent") -- only when attached to the
# role, so "Superintendent ... / Former Principal" still qualifies on the
# current title.
_STALE_QUALIFIER_RE = re.compile(r"\b(?:former|retired|aspiring|future|past|ex-?)\s*(?:\w+\s+)?$", re.I)


def _attached_stale(headline: str, start: int) -> bool:
    return bool(_STALE_QUALIFIER_RE.search(headline[max(0, start - 24):start]))


def icp_rank(headline: str) -> int | None:
    """PURE. 1, 2, or None (not an ICP fit for this lane) from the headline.
    Defaults CLOSED: anything the rule does not positively recognise is None."""
    h = " ".join((headline or "").split())
    if not h or _VENDOR_RE.search(h):
        return None
    best = None
    for m in _RANK1_RE.finditer(h):
        if _attached_stale(h, m.start()):
            continue
        rank = 2 if _RANK1_DEMOTE_RE.search(h[max(0, m.start() - 16):m.start()]) else 1
        best = rank if best is None else min(best, rank)
    if best == 1:
        return 1
    for m in _RANK2_RE.finditer(h):
        if not _attached_stale(h, m.start()):
            return 2
    for m in _EXEC_DIR_RE.finditer(h):
        if not _attached_stale(h, m.start()) and _DISTRICT_MARKER_RE.search(h):
            return 2
    return best


def f1_top_tier(scored: dict) -> bool:
    """PURE. True iff the scoring stage put this author in its top ICP tiers for
    the rubric version that scored them, AND verified the role. An unknown
    rubric version or unparseable F1 is False (closed)."""
    if str(scored.get("ICP_Unverified", "")).strip().lower() != "no":
        return False
    # A BLANK version predates the column: those rows were scored on the v7
    # scale, the only rubric in use then. Any other unrecognised version is
    # closed.
    version = str(scored.get("Scoring_Rubric_Version", "")).strip().lower() or "v7"
    tiers = next((t for prefix, t in TOP_F1_BY_RUBRIC.items() if version.startswith(prefix)), None)
    if tiers is None:
        return False
    try:
        return int(float(str(scored.get("F1_Score", "")).strip())) in tiers
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# Row selection.
# ---------------------------------------------------------------------------
def _s(row: dict, key: str) -> str:
    return str(row.get(key, "") or "").strip()


def engagement_date(row: dict) -> date | None:
    try:
        return date.fromisoformat(_s(row, "Initial_Engagement_Date")[:10])
    except ValueError:
        return None


def is_trigger_row(row: dict, today: date, days: int) -> bool:
    """PURE. The row-level trigger: an eligible account, a real row with a
    provider id, commented on `days`+ ET days ago, no reply, and no connection
    activity of any kind on the row."""
    if days <= 0:
        return False
    if _s(row, "Posted_By_Account") not in ELIGIBLE_ACCOUNT_IDS:
        return False
    if not _s(row, "Lead_ID") or not _s(row, "Author_Provider_ID"):
        return False
    when = engagement_date(row)
    if when is None or (today - when).days < days:
        return False
    for key in ("Author_Reply_ID", "Connection_Draft", "Connection_Request_Sent_Date", "Connection_Status"):
        if _s(row, key):
            return False
    return True


def touched_providers(rows: list[dict]) -> set[str]:
    """PURE. People we must not auto-invite: a connection draft, a sent date or
    ANY Connection_Status (ready, already invited, already connected, skipped,
    ...) on any row -- or a captured reply on any row, which puts them in the
    replier lane that /process-replies owns."""
    out = set()
    for row in rows:
        pid = _s(row, "Author_Provider_ID")
        if pid and any(_s(row, k) for k in ("Connection_Draft", "Connection_Request_Sent_Date",
                                            "Connection_Status", "Author_Reply_ID")):
            out.add(pid)
    return out


def scored_top_fit(scored_index: dict[str, dict], row: dict) -> tuple[int | None, str]:
    """PURE. (rank, reason) for the row's author via its Scored Posts join, or
    (None, skip_reason)."""
    scored = scored_index.get(normalize_url(_s(row, "Post_URL")))
    if not scored:
        return None, "no_scored_join"
    if not f1_top_tier(scored):
        return None, "f1_below_top_tier"
    rank = icp_rank(scored.get("Author_Headline", ""))
    if rank is None:
        return None, "headline_not_icp"
    return rank, f"F1={scored.get('F1_Score', '')}"


def select_candidates(rows: list[dict], scored_index: dict[str, dict], today: date, days: int,
                      denied=None) -> tuple[list[dict], Counter]:
    """PURE. One candidate per person, each a copy of its row carrying
    `_rank` and `_reason`. `rows` must carry `_sheet_row`. Among several
    trigger rows for one person, the most recent comment wins (later sheet row
    on a tie). Returns (candidates, skip_counts)."""
    skips: Counter = Counter()
    touched = touched_providers(rows)
    best: dict[str, dict] = {}
    for row in rows:
        if not is_trigger_row(row, today, days):
            continue
        pid = _s(row, "Author_Provider_ID")
        if pid in touched:
            skips["person_already_touched"] += 1
            continue
        if denied is not None and denied.row_denied(row):
            skips["denylisted"] += 1
            continue
        rank, reason = scored_top_fit(scored_index, row)
        if rank is None:
            skips[reason] += 1
            continue
        cand = dict(row, _rank=rank, _reason=reason)
        prev = best.get(pid)
        if prev is None or (engagement_date(cand), cand["_sheet_row"]) > (engagement_date(prev), prev["_sheet_row"]):
            if prev is not None:
                skips["duplicate_person_row"] += 1
            best[pid] = cand
        else:
            skips["duplicate_person_row"] += 1
    ordered = sorted(best.values(), key=lambda c: (c["_rank"], c["_sheet_row"]))
    return ordered, skips


# ---------------------------------------------------------------------------
# Note assembly + mechanical checks.
# ---------------------------------------------------------------------------
_HONORIFICS = {"dr", "mr", "mrs", "ms", "mx", "prof", "rev", "sr", "sister", "brother", "fr"}
_NAME_RE = re.compile(r"^[^\W\d_](?:[^\W\d_]|['\-])*$")


def first_name(author_name: str) -> str | None:
    """PURE. The greeting name, or None when it can't be taken reliably
    (defaults closed -- a wrong name is worse than no invite). Skips honorifics
    and bare initials ("J. Thomas Woelper" -> "Thomas")."""
    for token in (author_name or "").replace(",", " ").split():
        bare = token.strip(".")
        if bare.lower() in _HONORIFICS:
            continue
        if len(bare) == 1:
            continue  # an initial
        return bare if _NAME_RE.match(bare) else None
    return None


_TOPIC_STOPWORDS = {
    "about", "your", "their", "that", "this", "with", "from", "into", "what", "when", "where",
    "which", "while", "they", "them", "have", "more", "most", "over", "work", "post", "being",
    "every", "through", "across", "between", "around", "school", "schools", "students",
}
_WORD_RE = re.compile(r"[a-z0-9']+")
_TOPIC_FORBIDDEN_RE = re.compile(r"https?:|www\.|huddle|[*_#`\[\]<>{}|?!;:\"]", re.I)


def _content_words(text: str) -> list[str]:
    return [w for w in _WORD_RE.findall((text or "").lower()) if len(w) >= 4 and w not in _TOPIC_STOPWORDS]


def clean_topic(raw: str) -> str:
    """PURE. Whitespace-collapse, strip one trailing period, and lower-case the
    first letter unless the first word is an acronym (it follows "about")."""
    topic = " ".join(str(raw or "").split()).rstrip(".").strip()
    if topic and topic[0].isupper() and not (len(topic) > 1 and topic.split()[0].isupper()):
        topic = topic[0].lower() + topic[1:]
    return topic


def validate_topic(topic: str, post_text: str) -> str | None:
    """PURE. None if the topic may go into a note, else the failure reason.
    GROUNDING IS A PROXY: at least one content word of the topic (4+ letters,
    not a stopword) must appear in the post, allowing a shared 5-letter stem.
    That catches an invented topic; it does not prove the topic is a fair
    summary."""
    words = topic.split()
    if not 3 <= len(words) <= 8:
        return "topic_word_count"
    if BANNED_DASH_RE.search(topic):
        return "topic_dash"
    if _TOPIC_FORBIDDEN_RE.search(topic):
        return "topic_forbidden_char_or_term"
    post_words = set(_content_words(post_text))
    post_stems = {w[:5] for w in post_words}
    if not any(w in post_words or w[:5] in post_stems for w in _content_words(topic)):
        return "topic_not_grounded"
    return None


def build_note(first: str, topic: str) -> str | None:
    """PURE. The approved proactive non-replier note, under FREE_NOTE_CAP (the
    <200 target for every account). Falls back to the approved shorter ending
    only if the long one doesn't fit; None if neither does."""
    for ending in (NOTE_ENDING, NOTE_ENDING_SHORT):
        note = f"Hi {first}, I appreciated your post about {topic}.{ending}"
        if len(note) < FREE_NOTE_CAP and not BANNED_DASH_RE.search(note):
            return note
    return None


def _build_user_message(row: dict, scored: dict) -> str:
    return (
        f"AUTHOR_HEADLINE: {scored.get('Author_Headline', '')}\n"
        f"POST_TEXT:\n{scored.get('Post_Text', '')}\n"
    )


def _parse_topic(result) -> str:
    if isinstance(result, dict):
        return str(result.get("topic", "") or "")
    return ""


# ---------------------------------------------------------------------------
# I/O.
# ---------------------------------------------------------------------------
_SCORED_COLS = ("Post_URL", "Post_Text", "Author_Headline", "F1_Score", "ICP_Unverified", "Scoring_Rubric_Version")


def _scored_index() -> dict[str, dict]:
    """One parallel-column read of Scored Posts, indexed by normalize_url. On a
    duplicate URL the first row with non-blank Post_Text wins (same tie-break as
    inbound_generation._scored_context_index)."""
    cols = sheets.batch_get_values([SCORED.col(c) for c in _SCORED_COLS])
    cols = (cols + [[]] * len(_SCORED_COLS))[:len(_SCORED_COLS)]
    index: dict[str, dict] = {}
    for i, url_cell in enumerate(cols[0]):
        url = url_cell[0] if url_cell else ""
        if not url or url == "Post_URL":
            continue
        rec = {}
        for name, col in zip(_SCORED_COLS, cols):
            rec[name] = col[i][0] if i < len(col) and col[i] else ""
        key = normalize_url(url)
        existing = index.get(key)
        if existing is None or (not existing["Post_Text"].strip() and rec["Post_Text"].strip()):
            index[key] = rec
    return index


def _today_et() -> date:
    return datetime.now(ET).date()


def in_lane_scope(entry: dict) -> bool:
    """PURE. The lane's whole scope, re-checked at write time: Derek's or Adam's
    account (by id -- Brent's rows are never drafted or stamped) AND rank 1 or 2.
    Selection already enforces both; this is the last gate before the sheet, so
    a regression upstream drops the row instead of stamping it."""
    return (_s(entry, "Posted_By_Account") in ELIGIBLE_ACCOUNT_IDS
            and entry.get("_rank") in LANE_RANKS)


def plan_writes(entries: list[dict], eng_schema) -> list[dict]:
    """PURE. Exactly four cells per stamped row, by live header name, nothing
    else: Connection_Draft, ICP_Rank, Connection_Status, Strategy_Note (the
    audit tag, appended to any existing note). An entry outside the lane's
    scope (in_lane_scope) gets no cells at all."""
    data = []
    for e in entries:
        if not in_lane_scope(e):
            continue
        r = e["_sheet_row"]
        data += [
            {"range": eng_schema.cell("Connection_Draft", r), "values": [[e["_note"]]]},
            {"range": eng_schema.cell("ICP_Rank", r), "values": [[str(e["_rank"])]]},
            {"range": eng_schema.cell("Connection_Status", r), "values": [[READY_STATUS]]},
            {"range": eng_schema.cell("Strategy_Note", r), "values": [[e["_strategy_note"]]]},
        ]
    return data


def run(cfg, today: date | None = None) -> dict:
    """Select, draft, check, stamp. See the module docstring."""
    days = cfg.auto_connect_nonreplier_days
    summary = {"days": days, "candidates": 0, "stamped": 0, "by_rank": Counter(), "by_account": Counter(),
               "skips": Counter(), "errors": [], "stamped_rows": []}
    if days <= 0:
        summary["disabled"] = True
        return summary
    today = today or _today_et()

    eng_schema = sheets.load_engagement_schema()
    columns = list(eng_schema.columns)
    rows = [dict(r, _sheet_row=i + 2) for i, r in enumerate(rows_to_dicts(sheets.get_values(eng_schema.all()), columns))]
    scored_index = _scored_index()
    candidates, skips = select_candidates(rows, scored_index, today, days, denied=denylist_mod.load())
    summary["skips"].update(skips)
    summary["candidates"] = len(candidates)
    if not candidates:
        return summary

    system = TOPIC_SYSTEM_PATH.read_text(encoding="utf-8")
    entries = []
    for cand in candidates:
        first = first_name(_s(cand, "Author_Name"))
        if not first:
            summary["skips"]["no_reliable_first_name"] += 1
            continue
        scored = scored_index[normalize_url(_s(cand, "Post_URL"))]
        try:
            topic = clean_topic(_parse_topic(complete_json(system, _build_user_message(cand, scored), max_tokens=200)))
        except Exception as exc:  # noqa: BLE001 - fail-soft per row
            summary["errors"].append((cand["_sheet_row"], f"{type(exc).__name__}: {exc}"))
            continue
        failure = validate_topic(topic, scored.get("Post_Text", ""))
        note = None if failure else build_note(first, topic)
        if failure or not note:
            summary["skips"][failure or "note_over_cap"] += 1
            continue
        tag = STRATEGY_TAG.format(date=today.isoformat(), days=(today - engagement_date(cand)).days,
                                  rank=cand["_rank"], reason=cand["_reason"])
        existing = _s(cand, "Strategy_Note")
        entries.append(dict(cand, _note=note, _strategy_note=f"{existing} {tag}".strip()))

    if entries:
        # Re-read right before writing: a plan pass may have drafted or stamped
        # one of these rows while the model calls ran. Anything no longer blank
        # is dropped, never overwritten.
        fresh = {i + 2: r for i, r in enumerate(rows_to_dicts(sheets.get_values(eng_schema.all()), columns))}
        still_blank = []
        for e in entries:
            now = fresh.get(e["_sheet_row"], {})
            if _s(now, "Author_Provider_ID") == _s(e, "Author_Provider_ID") and not any(
                    _s(now, k) for k in ("Connection_Draft", "Connection_Status", "Connection_Request_Sent_Date", "Author_Reply_ID")):
                still_blank.append(e)
            else:
                summary["skips"]["changed_before_write"] += 1
        entries = still_blank
    out_of_scope = [e for e in entries if not in_lane_scope(e)]
    if out_of_scope:
        # Selection should make this unreachable; if it ever fires, drop the
        # rows and say so rather than stamp outside Derek + Adam, rank 1-2.
        summary["skips"]["out_of_scope_at_write"] += len(out_of_scope)
        run_log.alert(
            "ICP auto-connect: out-of-scope rows blocked at write",
            "\n".join(f"Engagement Log row {e['_sheet_row']}: account={_s(e, 'Posted_By_Account')} rank={e.get('_rank')}"
                      for e in out_of_scope),
        )
        entries = [e for e in entries if in_lane_scope(e)]
    if entries:
        sheets.verify_engagement_schema_fresh(eng_schema)
        sheets.batch_update_values(plan_writes(entries, eng_schema))
    for e in entries:
        summary["stamped"] += 1
        summary["by_rank"][e["_rank"]] += 1
        summary["by_account"][_s(e, "Posted_By")] += 1
        summary["stamped_rows"].append(e["_sheet_row"])

    if summary["errors"]:
        run_log.alert(
            f"ICP auto-connect: {len(summary['errors'])} row error(s)",
            "\n".join(f"Engagement Log row {r}: {err}" for r, err in summary["errors"]),
        )
    return summary


def summary_note(summary: dict, cost_usd: float = 0.0) -> str:
    """PURE. One Run_Log notes segment. Empty when the lane is off or did nothing."""
    if summary.get("disabled"):
        return ""
    if not summary.get("stamped") and not summary.get("errors"):
        return ""
    ranks = ", ".join(f"r{k} x{v}" for k, v in sorted(summary["by_rank"].items()))
    accts = ", ".join(f"{k.split()[0] if k else '?'} x{v}" for k, v in sorted(summary["by_account"].items()))
    part = f"icp auto-connect: {summary['stamped']} stamped ready ({ranks}; {accts}) rows {summary['stamped_rows']}"
    if summary.get("errors"):
        part += f"; {len(summary['errors'])} error(s)"
    if cost_usd:
        part += f"; ${cost_usd:.3f}"
    return part
