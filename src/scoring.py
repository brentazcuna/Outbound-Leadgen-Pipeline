"""Stage 2: score scraped posts and write Scored Posts rows.

Code-enforced invariants (never left to the model):
- Patch 18 batch limit (12/call) applies: this is API scoring, exactly the
  case the patch was written for. The field_map override covered in-context
  scoring only.
- Post_Age_Hours / Engage_Before / Scraped_At computed here from the run's
  finishedAt and injected into the prompt.
- Patch 41 Total_Score arithmetic re-verified here; discrepancies corrected
  and logged.
- Patch 30 ICP_Unverified Engage downgrade re-verified here as insurance.
- AUTHOR WEEKLY CAP applied here, before writing. (Competitor suppression
  REMOVED 2026-07-22 per Derek — competitor authors now score and flow
  normally; historical rows keep the Suppressed_Competitor value.)
- POST_TEXT_FULL is the only Post_Text source. If a write batch is about to
  send mostly <=400-char or bracket-summary text, it aborts (gist guard).
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import anthropic

from . import action_tier, apify_client, denylist as denylist_mod, sheets
from .claude_api import complete_json
from .config import Config
from .core import (
    CS_NOT_QUEUED, CS_SUPPRESSED_AUTHOR, SCORED,
    SCORED_POSTS_COLUMNS, SCORED_POSTS_TAB, SCORING_RUBRIC_VERSION,
    SCORING_RUBRIC_VERSION_V2, extract_activity_id, iso_week_key,
    normalize_url, parse_date, rows_to_dicts,
)

# TOMBSTONE (#385): the v7 literacy rubric is RETIRED as an active scorer -- no
# lane routes to RUBRIC_V1 since Lane A was repointed to V2. This path and the
# RUBRIC_V1 entries in the registries below are kept ONLY for the fail-safe
# (apify_client.DEFAULT_RUBRIC_ID -> v1) and surface_preflight parity. Marking
# the rubric FILE itself + deleting these is a separate follow-up (via rubric-patcher).
RUBRIC_PATH = Path(__file__).parent.parent / "rubrics" / "HuddleUp_Claude_Scoring_Prompt_v7_patched59.md"
# The V2 multi-topic scoring rubric FILE (#295). Same directory / naming as V1;
# surface_preflight.SCORING_PROMPT_PATH_V2 is the parity-checked twin of this
# path, and check_scoring_version_pins_v2 guards its version pin against drift.
RUBRIC_PATH_V2 = Path(__file__).parent.parent / "rubrics" / "HuddleUp_Claude_Scoring_Prompt_V2_multitopic_v2_patched1.md"

# RUBRIC ROUTING REGISTRIES (#296), keyed by the rubric id apify_client resolves
# a lane to (rubric_id_for_lane). One id -> one FILE and one version STAMP. Kept
# as data here, beside the paths, so run()'s grouping is a dict lookup and adding
# an arm is an entry, not a branch. apify_client.DEFAULT_RUBRIC_ID (v1) is the
# fail-safe every unmapped lane resolves to, so RUBRIC_PATHS must define it.
RUBRIC_PATHS = {
    apify_client.RUBRIC_V1: RUBRIC_PATH,
    apify_client.RUBRIC_V2: RUBRIC_PATH_V2,
}
# The Scoring_Rubric_Version cell each arm stamps onto its rows. V1's pin is the
# comment-rubric-adjacent SCORING_RUBRIC_VERSION; V2's is SCORING_RUBRIC_VERSION_V2.
RUBRIC_STAMPS = {
    apify_client.RUBRIC_V1: SCORING_RUBRIC_VERSION,
    apify_client.RUBRIC_V2: SCORING_RUBRIC_VERSION_V2,
}


def rubric_id_for_record(record: dict) -> str:
    """The scoring-rubric id a scorable record routes to, resolved PURELY from
    its lane (record["LANE"], stamped by map_record). Any unstamped/unmapped
    lane falls to the fail-safe V1 rubric via apify_client.rubric_id_for_lane --
    a record can never route to V2 by accident."""
    return apify_client.rubric_id_for_lane(record.get("LANE", ""))
POST_TEXT_SHEET_CAP = 5000
F4_REASON_CAP = 2000
# Marker written in place of the model prose this orchestrator cut to keep an
# override audit trail inside F4_REASON_CAP. It exists so a truncated cell is
# distinguishable from a model that simply stopped writing -- see
# _fit_with_audit.
PROSE_ELIDED = " [... prose truncated by orchestrator to preserve the audit trail]"
BRACKET_SUMMARY_RE = re.compile(r"\[Post about", re.IGNORECASE)


def build_system_prompt(rubric_path: Path = RUBRIC_PATH) -> str:
    """Rubric file with the Calibration Reference stripped (Patch 29:
    anchors are validation-only, never in the live scoring prompt).

    Parameterized by rubric path (#296) so run() can build a distinct system
    prompt per arm. Defaults to the V1 file, so the single existing caller and
    every test that called it bare are unchanged. The Calibration-Reference
    strip below is a no-op on any rubric that has no such section (the V2 file),
    so one code path serves both arms."""
    # RAW-RUBRIC-OK: this is the SCORING rubric, a different file from the
    # comment rubric P72's MODEL-SKIP stripper governs, and it does its own
    # Patch-29 strip of the Calibration Reference two lines below.
    text = rubric_path.read_text(encoding="utf-8")
    start = text.find("### Calibration Reference")
    if start >= 0:
        end = text.find("---", start)
        text = text[:start] + (text[end:] if end >= 0 else "")
    return text


def _merge_queries(existing: str, new: str) -> str:
    """Combine two QUERY cell values into one stable, deduplicated,
    semicolon-joined string.

    Splits both on ";", strips whitespace, drops blank parts (so a missing
    or empty QUERY never contributes a stray separator), unions what is left,
    and SORTS before rejoining -- sorted so the same underlying set of
    queries always produces the same string, regardless of which record
    happened to arrive first. If every contributing value is blank, returns
    "". Pure; never raises on None (treated the same as "")."""
    parts = set()
    for value in (existing, new):
        for part in (value or "").split(";"):
            part = part.strip()
            if part:
                parts.add(part)
    return ";".join(sorted(parts))


def dedup(
    records: list[dict], existing_urls: set[str], existing_activity_ids: set[str] = frozenset()
) -> tuple[list[dict], int, int]:
    """Layer 1 (cross-query) then Layer 2 (cross-sheet), by normalized URL OR
    activity id. Defense-in-depth, no confirmed live incident: normalize_url()
    only does string-level cleanup (strip query, lowercase, strip trailing
    slash) and never canonicalizes different URL shapes that can reference
    the same post (e.g. /posts/...-activity-NNNN.../ vs
    /feed/update/urn:li:activity:NNNN/). extract_activity_id() resolves both
    shapes to the same id, so matching on it too closes that gap. A record
    with an unparseable URL (activity id None) is never matched by id --
    only real, non-null ids are compared, so unparseable URLs never
    collapse into each other.

    Layer 1 does not just count a collapsed duplicate and drop it: since P80
    it accumulates the loser's QUERY value onto the SURVIVING record's QUERY
    field via _merge_queries(), in place, so a post matched by several
    keyword queries keeps all of them (sorted, semicolon-joined) instead of
    only the first query that happened to find it. The dedup KEY and which
    record survives (first-in-list-order) are unchanged -- only the
    survivor's QUERY value is enriched. Layer 2 (cross-sheet, against
    existing_urls/existing_activity_ids) is NOT touched: it only has URL/
    activity-id sets from the sheet, never the sheet row's actual QUERY
    cell, so there is nothing on that side to accumulate onto."""
    seen_urls: set[str] = set()
    seen_activity_ids: set[str] = set()
    survivors_by_url: dict[str, dict] = {}
    survivors_by_activity: dict[str, dict] = {}
    unique: list[dict] = []
    xquery = 0
    for r in records:
        url_key = normalize_url(r["POST_URL"])
        activity_key = extract_activity_id(r["POST_URL"])
        is_dupe = url_key in seen_urls or (activity_key is not None and activity_key in seen_activity_ids)
        if is_dupe:
            xquery += 1
            survivor = survivors_by_url.get(url_key)
            if survivor is None and activity_key is not None:
                survivor = survivors_by_activity.get(activity_key)
            if survivor is not None:
                survivor["QUERY"] = _merge_queries(survivor.get("QUERY", ""), r.get("QUERY", ""))
            continue
        seen_urls.add(url_key)
        survivors_by_url[url_key] = r
        if activity_key is not None:
            seen_activity_ids.add(activity_key)
            survivors_by_activity[activity_key] = r
        unique.append(r)
    fresh = []
    for r in unique:
        url_key = normalize_url(r["POST_URL"])
        activity_key = extract_activity_id(r["POST_URL"])
        if url_key in existing_urls:
            continue
        if activity_key is not None and activity_key in existing_activity_ids:
            continue
        fresh.append(r)
    return fresh, xquery, len(unique) - len(fresh)


AUTHOR_LI_HANDLE_RE = re.compile(r"/in/([^/?#]+)")


def _author_key(row: dict) -> str:
    """Shared author-identity key for the AUTHOR WEEKLY CAP (used by both
    _load_prior_author_weeks and apply_weekly_cap so the two halves of the
    cap can never key differently — see apply_weekly_cap's docstring, PROXY
    1). P79.

    Primary: the LinkedIn handle parsed out of row.get("Author_LI_URL", "")
    via AUTHOR_LI_HANDLE_RE (the `/in/<handle>` segment). The handle is
    stable across display-name edits, which is the whole point — P78's
    Author_Name equality was defeated by "Cheree C. R." vs "Cheree R.", both
    the same person (linkedin.com/in/chereeraymsed). Normalized by
    stripping surrounding whitespace and lowercasing, then prefixed
    `li:` so this key space can never collide with the fallback below (a
    handle string and a display-name string can be byte-identical and must
    still not match one another). Trailing slash / query / fragment are
    already excluded by the regex character class; stripped again
    defensively in case a caller hands in something the regex wouldn't
    have matched cleanly.

    Fallback: if Author_LI_URL is missing, blank, or has no parseable
    `/in/` segment, key on `name:<Author_Name>` instead — whitespace
    stripped, but NOT lowercased. P78 compared Author_Name with exact
    (case-sensitive) string equality; the fallback keeps that behavior
    unchanged rather than quietly loosening it, since lowercasing display
    names was never asked for and could introduce its own false
    collisions (e.g. two distinct people whose names differ only in
    casing — unlikely, but not this patch's call to make).

    Known misses, both accepted (see apply_weekly_cap's docstring for the
    full proxy statement):
    - A changed LinkedIn vanity URL still defeats this, same shape as a
      changed display name, just rarer.
    - A person who has a handle on one row and none on another (or two
      unparseable URLs of different shapes) still evades the cap via the
      name fallback — no worse than P78's old behavior for that case."""
    li_url = (row.get("Author_LI_URL") or "").strip()
    m = AUTHOR_LI_HANDLE_RE.search(li_url)
    if m:
        handle = m.group(1).strip().rstrip("/").lower()
        return f"li:{handle}"
    return f"name:{row['Author_Name'].strip()}"


def _load_prior_author_weeks() -> dict[tuple[str, str], str]:
    """Cross-run index for the AUTHOR WEEKLY CAP (see apply_weekly_cap's
    docstring for the full rule). Reads already-written Scored Posts rows —
    Post_Date, Author_Name, ACTION, Comment_Status, Post_URL, Author_LI_URL
    only — via a single sheets.batch_get_values() call (6
    unbounded-to-bottom column ranges, not a whole-sheet read), and returns a
    mapping from (_author_key(row), iso_week_key(Post_Date)) to the Post_URL
    of a prior qualifying row for that key. P79: the key is now
    _author_key(row) (LinkedIn-handle-first, Author_Name fallback), not raw
    Author_Name — see _author_key's docstring.

    A row qualifies when it is eligible (action_tier.is_eligible(ACTION)) AND
    was not itself suppressed by this same cap (Comment_Status !=
    CS_SUPPRESSED_AUTHOR) — a row the cap already suppressed must not consume
    the author's week, or the cap would reinforce itself indefinitely. Rows
    with an unparseable Post_Date are skipped, same as apply_weekly_cap does
    for the current batch.

    RAGGED-COLUMN HAZARD: each SCORED.col(name) range is read independently,
    and Sheets truncates trailing blank rows from each range independently —
    so the 6 returned column lists can come back different lengths even
    though they're the same tab (the same hazard poster_canary.py's tests
    cover for a different tab). Every column list is padded to the max length
    among the 6 with "" before being zipped index-wise; zipping unequal-length
    lists directly would silently truncate to the shortest and misalign rows,
    not just under-count them.

    An empty result (first run ever, or genuinely nothing eligible written
    yet) is legitimate and is NOT an error — unlike read_existing_urls' B6
    check, there is no sanity floor here.

    DOES I/O. CAN raise (network/API errors) — the caller (run()) is
    responsible for catching it and failing open."""
    cols = ("Post_Date", "Author_Name", "ACTION", "Comment_Status", "Post_URL", "Author_LI_URL")
    ranges = [SCORED.col(c) for c in cols]
    columns = sheets.batch_get_values(ranges)
    flat = [[(r[0] if r else "") for r in col] for col in columns]
    height = max((len(c) for c in flat), default=0)
    padded = [c + [""] * (height - len(c)) for c in flat]
    index: dict[tuple[str, str], str] = {}
    for i in range(height):
        row = dict(zip(cols, (padded[j][i] for j in range(len(cols)))))
        if not action_tier.is_eligible(row["ACTION"]):
            continue
        if row["Comment_Status"] == CS_SUPPRESSED_AUTHOR:
            continue
        d = parse_date(row["Post_Date"])
        if d is None:
            continue
        key = (_author_key(row), iso_week_key(d))
        index.setdefault(key, row["Post_URL"])
    return index


def read_existing_urls() -> tuple[set[str], set[str]]:
    values = sheets.get_values(SCORED.col("Post_URL"))
    urls = {normalize_url(row[0]) for row in values if row and row[0]}
    if not urls:
        # B6: a sheet with ~200 rows returning zero URLs means the dedup read broke.
        raise RuntimeError("B6 dedup sanity: 0 existing Post_URLs read from Scored Posts")
    activity_ids = {extract_activity_id(row[0]) for row in values if row and row[0]}
    activity_ids.discard(None)
    return urls, activity_ids


def _post_block(i: int, r: dict, scrape_time_iso: str) -> str:
    fields = {
        "POST_NUMBER": i,
        "SCRAPE_TIME": scrape_time_iso,
        "AUTHOR_NAME": r["AUTHOR_NAME"],
        "AUTHOR_HEADLINE": r["AUTHOR_HEADLINE"],
        "AUTHOR_CURRENT_COMPANY": r["AUTHOR_CURRENT_COMPANY"],
        "AUTHOR_FOLLOWERS": r["AUTHOR_FOLLOWERS"],
        "AUTHOR_LINKEDIN_URL": r["AUTHOR_LINKEDIN_URL"],
        "AUTHOR_LOCATION": r["AUTHOR_LOCATION"],
        "AUTHOR_CONCURRENT_COMPANIES": r["AUTHOR_CONCURRENT_COMPANIES"],
        "AUTHOR_DATA_GAPS": r["AUTHOR_DATA_GAPS"],
        "ORG_ACCOUNT": "Yes" if r["ORG_ACCOUNT"] else "No",
        "POST_TEXT": r["POST_TEXT_SCORING"],  # 400-char string, scoring ONLY
        "POST_DATE": r["POST_DATE"],
        "POST_COMMENTS_COUNT": r["POST_COMMENTS_COUNT"],
        "POST_LIKES_COUNT": r["POST_LIKES_COUNT"],
    }
    return "\n".join(f"{k}: {json.dumps(v) if isinstance(v, str) else v}" for k, v in fields.items())


def score_batch(batch: list[dict], scrape_time: datetime, system_prompt: str,
                rubric_id: str = apify_client.RUBRIC_V1) -> list[dict]:
    """Score one batch with ONE system prompt. `rubric_id` names the arm the
    prompt is for (#296): the batch is homogeneous by construction -- run()
    groups records by rubric id ABOVE this loop, so one prompt scores a coherent
    set -- and every object is verified against that arm's rules. Defaults to V1
    so bare callers are unchanged."""
    scrape_iso = scrape_time.strftime("%Y-%m-%d %H:%M UTC")
    user = "Score the following posts. Return ONLY the JSON array.\n\n" + "\n\n---\n\n".join(
        _post_block(i + 1, r, scrape_iso) for i, r in enumerate(batch)
    )
    result = complete_json(system_prompt, user, max_tokens=12000)
    if not isinstance(result, list) or len(result) != len(batch):
        raise RuntimeError(
            f"Scoring returned {len(result) if isinstance(result, list) else type(result)} "
            f"objects for a batch of {len(batch)}"
        )
    # Pair each model object with its source record so the V2 geo gate reads the
    # AUTHORITATIVE AUTHOR_LOCATION from the record, never the model's JSON (Fix
    # A / #322; the provenance rule at assemble_row). The length check above
    # guarantees batch and result align by index.
    for rec, obj in zip(batch, result):
        _verify_scores(obj, rubric_id, rec.get("AUTHOR_LOCATION", ""),
                       rec.get("DISCOVERY_SOURCE", ""))
    return result


def _fit_with_audit(prose: str, trail: str, cap: int = F4_REASON_CAP) -> str:
    """Compose a model-authored reason with this orchestrator's override audit
    trail so that the TRAIL always survives the write boundary.

    THE DEFECT THIS EXISTS FOR, measured 2026-08-13 by the P92 composed
    write-path test (tests_logic.py, master 560b87f). _verify_scores APPENDED
    its trail to the end of F1_Reason/F4_Reason; assemble_row TRUNCATES those
    same fields at F4_REASON_CAP. So a model writing prose at the cap produced
    a row whose ACTION had been silently corrected with no record that it was
    -- the correction is at the tail, and the tail is what got cut. Neither
    half was wrong alone, which is why nothing saw it for as long as it existed.

    WHICH HALF IS SACRIFICED, and why this one. The trail is bounded (five
    rules, ~100 chars each) and machine-generated -- it is the only record that
    an override happened, and it is unrecoverable once cut. The prose is
    unbounded, model-authored, and already summarises reasoning available
    elsewhere. So the trail is reserved whole and the prose is cut, but ONLY by
    as much as is needed and ONLY when the field actually overflows: a row
    under the cap is byte-identical to what it was before this function
    existed. Chosen over prepending the trail (which sacrifices prose
    unconditionally) and over a fixed prose budget (an arbitrary number that
    cuts rows that never needed cutting).

    Do NOT "fix" an overflow by widening F4_REASON_CAP: it is a write-boundary
    constant shared with F4_Reason, so raising it changes two columns.

    LAST RESORT, stated rather than hidden: a trail alone longer than the cap
    is itself truncated -- five notes cannot reach 2000 chars, so this branch
    is unreachable in practice and exists so the function has no undefined
    case."""
    if not trail:
        return prose
    if len(trail) >= cap:
        return trail[:cap]
    if len(prose) + len(trail) <= cap:
        return prose + trail
    budget = cap - len(trail) - len(PROSE_ELIDED)
    if budget <= 0:
        return trail[:cap]
    return prose[:budget] + PROSE_ELIDED + trail


def _verify_scores_v2(obj: dict, author_location: str = "",
                      discovery_source: str = "") -> None:
    """The V2 multi-topic arm's post-scoring correction (#296), the counterpart
    to the V1 five-guard path below. Three things, all in code, never trusting
    the model's own label (the Patch-46 lesson generalized to the whole V2
    qualification decision):

    0. GEOGRAPHY [Fix A / #322]. The V2 rubric's Topic-Discovery US/CA discovery
       rule, ENFORCED IN CODE because the model's compliance leaks (handoff
       2026-08-25). `author_location` is the AUTHORITATIVE AUTHOR_LOCATION from
       the Apify record -- never the model's JSON (the provenance rule at
       assemble_row); the caller threads it in. A present code outside {US, CA}
       forces a geo auto-skip and returns; a blank code proceeds and is counted
       as a flag at the run level (run() below). V2-only by construction: this
       function is the V2 arm, so the V1 lane never reaches this gate.

    1. ARITHMETIC. Core = F1 + F2 + F3, written into the reused `Total_Score`
       field (the V2 rubric outputs `Core_Score`; the pipeline carries it in
       Total_Score so every existing sort/count/reader keeps WORKING -- see the
       rubric's field notes). A model Core_Score is advisory and discarded.
       Carrying a /100 Core in a field V1 fills on a /80 scale introduces a
       known, DEFERRED cross-arm sort bias (a raw Total_Score sort ranks V2
       above V1); it is documented and owned by phase 2 at the one sort site
       that matters -- see generation.read_eligible. Not a defect here.

    2. DERIVE Qualification_Type AND ACTION from the factor gates
       (action_tier.v2_tier), overwriting whatever the model produced. A
       mislabelled gate can neither admit nor drop a row. `discovery_source`
       (the authoritative record DISCOVERY_SOURCE) is threaded in only to arm
       the watchlist path [V2 Patch 1]: a Profile-Watchlist row otherwise
       unqualified is rescued to `Priority Watchlist` when F1 >= 30 AND F3 >= 16.
       On any non-watchlist source (the default) the outcome is unchanged.

    KNOWN LIMITATION [V2 Patch 1, geo interaction]: the geography gate above
    runs FIRST and drops any present non-US/CA code regardless of source, so a
    watchlist path can currently only rescue US/CA-coded (or blank-coded)
    Profile-Watchlist rows. The V2 rubric states Profile-Watchlist geography is
    unrestricted; making the CODE geo gate source-aware is a separate follow-up
    (the measured Patch-1 triggering cases are all US/CA, so nothing is lost
    here today) and is deliberately out of this patch's blast radius.

    AUTO-SKIP is honored, exception default CLOSED: if the model fired an
    auto-skip (Auto_Skip_Reason set), the row is Skip with a blank
    Qualification_Type REGARDLESS of the derived gates -- an auto-skip zeroes
    the factors per the rubric, so the gates already fail, but forcing it here
    means a contradictory model output (auto-skip flagged yet nonzero factors)
    can never qualify. The V1 /80 guards (Patch 41/30/46, invalid-Skip,
    band-mismatch) are NOT applied -- they are shaped for the /80 scale and
    would corrupt a /100 row."""
    f1 = int(obj.get("F1_Score", 0) or 0)
    f2 = int(obj.get("F2_Score", 0) or 0)
    f3 = int(obj.get("F3_Score", 0) or 0)
    obj["Total_Score"] = f1 + f2 + f3

    # Geography gate FIRST: an out-of-scope author is dropped regardless of
    # score, and a geo drop is authoritative (structural discovery rule), so it
    # takes precedence over -- and never trusts -- the model's own auto-skip or
    # gate output. A blank code (GEO_UNKNOWN) falls through to the normal path.
    if action_tier.v2_geo_verdict(author_location) == action_tier.GEO_DROP:
        obj["Qualification_Type"] = action_tier.V2_QUAL_NONE
        obj["ACTION"] = "Skip"
        obj["Auto_Skip_Triggered"] = "Yes"
        obj["Auto_Skip_Reason"] = action_tier.V2_GEO_DROP_REASON
        return

    if (obj.get("Auto_Skip_Reason") or "").strip():
        obj["Qualification_Type"] = action_tier.V2_QUAL_NONE
        obj["ACTION"] = "Skip"
        return

    qual, action = action_tier.v2_tier(f1, f2, f3, discovery_source)
    obj["Qualification_Type"] = qual
    obj["ACTION"] = action


def _verify_scores(obj: dict, rubric_id: str = apify_client.RUBRIC_V1,
                   author_location: str = "", discovery_source: str = "") -> None:
    """Post-scoring correction, branched by arm (#296). V2 rows go to
    _verify_scores_v2 (geography gate + arithmetic Core + derived
    qualification); everything below is the V1 literacy /80 path, unchanged.
    `rubric_id` defaults to V1 so every existing bare caller and unit test keeps
    the V1 behavior verbatim. `author_location` is the authoritative record
    AUTHOR_LOCATION (Fix A / #322); it is used ONLY by the V2 geo gate and is
    ignored on the V1 path, so V1 callers may keep omitting it. `discovery_source`
    is the authoritative record DISCOVERY_SOURCE; it arms the V2 watchlist path
    [V2 Patch 1] and is likewise ignored on the V1 path, so V1 callers may keep
    omitting it too.

    V1 -- FIVE correction rules, enforced in code and applied in this order:
    (1) Patch 41 arithmetic, (2) the invalid-Skip invariant, (3) the
    band-mismatch guard, (4) Patch 46 content-maximal promotion, (5) Patch 30
    ICP downgrade.

    THE COUNT IS PART OF THE CONTRACT. Until 2026-08-13 this docstring said
    three and src/core.py said four; the code said five, and the rule both
    prose surfaces forgot was Patch 46. Two statements of one fact, neither
    derived, both stale in different directions. If you add a rule here,
    both counts move with it.

    ORDER IS LOAD-BEARING between (4) and (5) -- see rule 4's own comment --
    and tests_logic.py pins it, because a reordering changes the outcome for
    the content-maximal composition while passing every other test.

    Each rule appends to `notes`, keyed by the field it belongs in, rather
    than writing straight into obj: the composition at the bottom is what
    keeps the trail inside the write-boundary cap. See _fit_with_audit."""
    if rubric_id == apify_client.RUBRIC_V2:
        _verify_scores_v2(obj, author_location, discovery_source)
        return
    notes: dict[str, list[str]] = {"F1_Reason": [], "F4_Reason": []}

    factors = sum(int(obj.get(f"F{i}_Score", 0) or 0) for i in range(1, 6))
    if int(obj.get("Total_Score", 0) or 0) != factors:
        obj["Total_Score"] = factors
        notes["F1_Reason"].append(" [Total corrected by orchestrator per Patch 41]")

    # INVALID SKIP. `Skip` is reachable two ways: an auto-skip rule fires (and
    # then Auto_Skip_Reason names it and all factors are zeroed), or the Total
    # lands in the 0-23 band. A Skip with a scoring Total of 24+ and no
    # Auto_Skip_Reason is neither, and NO rule in the rubric permits it.
    #
    # Measured, not hypothetical: run 30953764373 (60 rows, this contract)
    # returned SEVEN of them -- Totals of 62, 53, 46, 41, 34, 28, 27 -- against
    # ZERO on the production baseline for the same posts. All seven cited a
    # concurrent employer, i.e. the model read Patch 54's "flag the conflict"
    # as "kill the post". The rubric text was fixed too, but prose is what
    # failed here, so the invariant lives in code where it also covers the
    # next patch that makes the same mistake.
    #
    # Narrow ON PURPOSE: it fires only on Skip, never on any other
    # ACTION/Total disagreement, because legitimate disagreements exist and
    # are not distinguishable from here -- a 62 scored Monitor is the
    # tiebreaker rounding down, and a 62 scored Engage is Patch 46 promoting a
    # content-maximal post. Both are correct. Neither is a Skip.
    total = int(obj.get("Total_Score", 0) or 0)
    if (obj.get("ACTION") == "Skip"
            and total >= action_tier.MIN_NON_SKIP_TOTAL
            and not (obj.get("Auto_Skip_Reason") or "").strip()):
        corrected = action_tier.plain_tier(total)
        obj["ACTION"] = corrected
        notes["F1_Reason"].append(
            f" [Invalid Skip corrected by orchestrator: Total {total} with no"
            f" Auto_Skip_Reason cannot be Skip; set to {corrected}]"
        )

    # BAND MISMATCH. A non-Skip ACTION that ranks BELOW the tier its Total
    # plainly earns -- Monitor on a 50, Skip on a 53. Measured, not
    # hypothetical: a whole-tab review of Scored Posts on 2026-08-05 found
    # ELEVEN rows with Total >= 45 -- the threshold deciding which TIER a Total
    # plainly earns -- labelled Monitor or Skip instead of Usually Engage: rows
    # 290, 368,
    # 577, 696, 702, 703, 730, 734, 1063, 1250, 1267. Worst is row 734, a 53
    # assigned Skip. Ten of the eleven are Monitor, so the invalid-Skip guard
    # above never looked at them -- it only ever checks Skip. All eleven have
    # Total == sum(F1..F5), so arithmetic was fine; the label just did not
    # follow the factors.
    #
    # THIS SENTENCE USED TO READ "the only threshold that decides anything",
    # and read as a claim about ELIGIBILITY it is false -- 45 decides a tier;
    # `action_tier.is_eligible(ACTION)` decides supply, and no gate reads 45.
    # src/apify_client.py cited this exact line to justify an incompatible
    # definition of "eligible" that no harness implemented (P96). Corrected
    # here rather than only downstream, because this was the seed.
    #
    # THE GUARD WORKED, RE-MEASURED 2026-08-13. The measurement is OWNED by
    # docs/adr/0001-eligibility-stays-in-action-tier.md -- restated here because
    # a reader at this guard needs the number in front of them, and held in
    # agreement with the owner by check_measurement_claims [P97].
    # Across 346 post-guard rows
    # (2026-08-06 -> 08-12) ZERO were Total >= 45 while ACTION-ineligible. The
    # eleven-row defect above is closed. One row disagreed the other way -- a
    # 43 labelled Usually Engage, inside the zone this guard deliberately
    # skips. NOT ADJUDICATED: that row is equally consistent with a Patch 34
    # round-up and with a model error this guard never catches, since it only
    # corrects UPWARD. Telling them apart needs ICP_Unverified and the factor
    # columns -- the two-column rule in docs/scored_posts_review_2026-08-05.md
    # section 8. The eligibility COUNT is complete on two columns; the
    # explanation is not.
    #
    # PROXY, STATED: this fires on a mechanical disagreement between ACTION
    # and Total and knowingly cannot tell a model scoring error from an
    # orchestrator artifact upstream of it -- that distinction would need the
    # override trace. As of 2026-08-06 assemble_row copies F1_Reason into the
    # row (it previously did not, so write_rows dropped this note on the
    # floor), so the correction is now visible in the sheet; its provenance
    # is still not recoverable beyond the audit string itself.
    #
    # Narrow ON PURPOSE, same shape as the invalid-Skip guard: never promotes
    # (Patch 46's content-maximal promotion to Engage is untouched), skips the
    # 43-44/62-63 tiebreaker zones (Patch 34 rounding is legitimate model
    # judgment, not a mismatch), and honors the same Auto_Skip_Reason escape
    # hatch. Unknown ACTION labels are left alone rather than guessed at.
    action = obj.get("ACTION")
    if (action != "Skip"
            and action in action_tier.RANK
            and action_tier.RANK[action] < action_tier.RANK[action_tier.plain_tier(total)]
            and total not in action_tier.TIEBREAKER_ZONES
            and not (obj.get("Auto_Skip_Reason") or "").strip()):
        corrected = action_tier.plain_tier(total)
        obj["ACTION"] = corrected
        notes["F1_Reason"].append(
            f" [Band mismatch corrected by orchestrator: Total {total} ranks"
            f" above {action}; set to {corrected}]"
        )

    # PATCH 46 CONTENT-MAXIMAL PROMOTION, enforced in code.
    #
    # MEASURED, not hypothetical: stability sweep 31438246567 (2026-08-11,
    # K=10 at fixed configuration) returned one row with F1=4 F2=20 F3=10
    # F4=20 F5=8, Total 62, ICP_Unverified=No on ALL TEN runs -- every input
    # to this decision byte-identical -- and split Engage:7 / Usually
    # Engage:3. Patch 46 is unambiguous on that composition (62-63 zone,
    # F2=20 AND F3=10 AND F4=20 -> round UP to Engage), so three runs in ten
    # simply failed to apply a rule that contains no judgment at all.
    #
    # WHY THIS HALF OF THE TIEBREAKER AND NOT THE REST. Patch 16's rounding
    # carries "unless one factor score is clearly wrong" -- that needs a
    # reader and stays with the model, which is why the band-mismatch guard
    # above still skips TIEBREAKER_ZONES wholesale. Patch 46's exception is a
    # conjunction of three equalities over values already in the output
    # object. action_tier.plain_tier's docstring groups the two together as
    # "model judgment"; that is correct about Patch 16 and incorrect about
    # Patch 46, and this guard is the correction. plain_tier itself is
    # untouched and stays a pure threshold function.
    #
    # ORDER IS LOAD-BEARING. Patch 46: "apply this promotion first, then
    # apply the Patch 30 ICP_Unverified downgrade." Hence this block sits
    # ABOVE the ICP check -- a content-maximal 62 with ICP_Unverified=Yes is
    # promoted here and then correctly downgraded to Usually Engage below,
    # with both notes in the trail. Reordering these two silently changes the
    # outcome for that composition.
    #
    # Note goes to F4_Reason, not F1_Reason, because Patch 46 names that
    # field specifically -- the one place this file's audit strings follow
    # the rubric's own choice rather than the local convention.
    # SCOPED TO "Usually Engage" ON PURPOSE, and this is the narrow reading.
    # Patch 46 says "round UP to Engage INSTEAD OF DOWN" -- it modifies the
    # outcome of the Patch 16 round-down, and that outcome is Usually Engage.
    # It is not addressed to any other label. A content-maximal 62 marked
    # Monitor is a DIFFERENT defect (a band mismatch inside a zone the guard
    # above deliberately skips), and tests_logic.py pins it as
    # deliberately-untouched. Promoting it here would silently fold a
    # two-tier correction into a rule written for a one-tier one -- so it
    # stays out, and that gap stays open and visible rather than absorbed.
    promo_action = obj.get("ACTION")
    if (total in action_tier.CONTENT_MAXIMAL_ZONE
            and promo_action == "Usually Engage"
            and all(int(obj.get(f"{name}_Score", 0) or 0) == value
                    for name, value in action_tier.CONTENT_MAXIMAL_FACTORS.items())
            and not (obj.get("Auto_Skip_Reason") or "").strip()):
        obj["ACTION"] = "Engage"
        notes["F4_Reason"].append(
            f" [Content-maximal — rounded up per Patch 46 by orchestrator:"
            f" Total {total}, F2/F3/F4 at maximum; was {promo_action}]"
        )

    if obj.get("ICP_Unverified") == "Yes" and obj.get("ACTION") == "Engage":
        obj["ACTION"] = "Usually Engage"
        notes["F1_Reason"].append(" ICP_Unverified — downgraded from Engage")

    # THE COMPOSITION. Written once, at the end, so the trail is fitted
    # against the write-boundary cap as a whole rather than per-rule -- two
    # rules firing on one row (a content-maximal 62 that is then ICP-
    # downgraded) must not each get a separate budget. A row with no
    # corrections is left byte-identical, including a missing key.
    for field, field_notes in notes.items():
        if field_notes:
            obj[field] = _fit_with_audit(obj.get(field) or "", "".join(field_notes))


def compute_times(record: dict, scrape_time: datetime) -> tuple[int | None, str | None]:
    """Set 2026-07-19 per Derek: 3-week universal window for scraping and
    response eligibility, may tighten to 2 weeks later as this becomes a
    recurring automation. Engage_Before anchors on POST_DATE (Patch 50),
    not SCRAPE_TIME, to stay aligned with the 504-hour age auto-skip.
    Null POST_DATE -> null Engage_Before (never a SCRAPE_TIME-based
    fallback date) per the rubric and field_map docs."""
    post_date = parse_date(record.get("POST_DATE", ""))
    if post_date is None:
        return None, None
    engage_before = (post_date + timedelta(days=21)).isoformat()
    post_dt = datetime.combine(post_date, datetime.min.time(), tzinfo=timezone.utc)
    hours = round((scrape_time - post_dt).total_seconds() / 3600)
    return hours, engage_before


# AUTHOR WEEKLY CAP: how many eligible rows one author may keep per Mon-Sun
# week of Post_Date. Named here so the ladder is greppable instead of a bare
# literal buried in the slicing below.
AUTHOR_ELIGIBLE_POSTS_PER_WEEK = 1


def apply_weekly_cap(
    rows: list[dict], prior_author_weeks: dict[tuple[str, str], str] | None = None
) -> int:
    """AUTHOR WEEKLY CAP: one eligible row per author per Mon-Sun week of
    Post_Date (AUTHOR_ELIGIBLE_POSTS_PER_WEEK), suppressing the rest via
    Comment_Status = Suppressed_Author_Cap. Scores untouched: this is
    comment-eligibility suppression, not rescoring.

    TWO PASSES, IN THIS ORDER, and the order is load-bearing:

    1. WITHIN-BATCH, among `rows` itself — unchanged since this function's
       original version. Group eligible rows by (_author_key(row),
       iso_week_key(Post_Date)); within a group, keep the top
       AUTHOR_ELIGIBLE_POSTS_PER_WEEK by Total_Score (ties: earlier
       Post_Date), suppress the rest with a reason ending "lower score."

    2. CROSS-RUN, against `prior_author_weeks` — a second pass over whatever
       survived step 1. `prior_author_weeks` is a
       {(_author_key(row), iso_week_key): prior_Post_URL} index built from
       rows ALREADY WRITTEN to Scored Posts in an earlier scoring run (see
       _load_prior_author_weeks). Any survivor whose (author key, week) is
       already in that index is suppressed too — REGARDLESS OF ITS OWN
       SCORE — with a reason distinguishable from step 1's: it names the
       prior row's Post_URL and says "earlier scoring run."

    WHY THE CROSS-RUN SUPPRESSION IS SCORE-BLIND, AND MUST STAY THAT WAY: the
    prior row was written in an earlier run and may already have a comment
    generated, queued, or even posted by the time this run executes — it
    cannot be un-posted. A score comparison could "win" against a row whose
    comment is already public, which is not a real option, so the newcomer
    always loses. This is the ONLY safe direction; step 1's within-batch
    score comparison is fine because nothing in that batch has been written
    or acted on yet.

    THIS RULE HAS TWO STATED PROXIES, both deliberate and both incomplete:

    - PROXY 1 — author identity is _author_key(row) (see its docstring):
      primarily the LinkedIn handle parsed from Author_LI_URL, falling back
      to exact string equality on Author_Name when no handle is parseable.
      P79 (this patch) replaced the old Author_Name-only key. What it FIXES:
      the live queue held both "Cheree C. R." and "Cheree R.", the same
      person (linkedin.com/in/chereeraymsed) — those two rows now collide,
      where under P78 they did not. It also fixes the OTHER direction: two
      genuinely different people who happen to share a display name
      previously collided as false positives under P78 (a legitimate post
      wrongly suppressed); keying on the handle separates them. What it
      still MISSES: (a) a changed LinkedIn vanity URL defeats the primary
      key too, same shape as a changed display name, just rarer; (b) a row
      with no parseable Author_LI_URL falls back to `name:<Author_Name>`, so
      a person who has a handle on one row and none on another still evades
      the cap — no worse than P78's old behavior for that case, not newly
      fixed. No fuzzy matching is implemented; both misses are documented
      gaps, not oversights.

    - PROXY 2 — an eligible prior row consumes its week even if its comment
      was later rejected, expired, or never posted. `prior_author_weeks` is
      built purely from Scored Posts (ACTION + Comment_Status), which has no
      visibility into what happened to the row downstream in the queue. This
      is the conservative direction (risk of under-engaging an author whose
      earlier post never actually got a comment out), not the loose one
      (double-engaging within a week); the looser rule would need queue-side
      state that scoring doesn't have. Confirmed live: on 2026-08-08 QID 251
      (Jeanne Schopf) was hand-kept during triage because its only same-week
      sibling, QID 312, failed to post with a Unipile 422 and its comment
      never reached the author.

    Returns the TOTAL suppressed across both passes. `prior_author_weeks`
    defaults to {} so existing single-argument callers (and every existing
    test) are unaffected."""
    prior_author_weeks = prior_author_weeks or {}
    groups: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        if not action_tier.is_eligible(row["ACTION"]):
            continue
        d = parse_date(row["Post_Date"])
        if d is None:
            continue
        groups.setdefault((_author_key(row), iso_week_key(d)), []).append(row)
    suppressed = 0
    for members in groups.values():
        if len(members) < 2:
            continue
        members.sort(key=lambda r: (-int(r["Total_Score"]), parse_date(r["Post_Date"])))
        keeper = members[0]
        for loser in members[AUTHOR_ELIGIBLE_POSTS_PER_WEEK:]:
            loser["Comment_Status"] = CS_SUPPRESSED_AUTHOR
            loser["Suppression_Reason"] = (
                f"Same-author, same calendar week as {keeper['Post_URL']}, lower score."
            )
            suppressed += 1

    # PASS 2 -- CROSS-RUN. Runs over the SURVIVORS of pass 1, so a row pass 1
    # already suppressed is never re-labeled (its "lower score." reason is the
    # accurate one -- it lost to a sibling in this very batch, not to history).
    # Iterating `groups` rather than only the len>=2 groups is deliberate: the
    # common cross-run case is a SINGLE new row for an author who already has a
    # written row, which forms a group of one and pass 1 skips entirely.
    for (author, week), members in groups.items():
        prior_url = prior_author_weeks.get((author, week))
        if prior_url is None:
            continue
        for row in members:
            if row["Comment_Status"] == CS_SUPPRESSED_AUTHOR:
                continue
            row["Comment_Status"] = CS_SUPPRESSED_AUTHOR
            row["Suppression_Reason"] = (
                f"Same-author, same calendar week as {prior_url}, "
                f"scored in an earlier run."
            )
            suppressed += 1
    return suppressed


# The model keys assemble_row actually reads out of `scored`. Held as a
# constant so unmapped_model_keys below can subtract it -- and kept HONEST by
# a source-text parity test in tests_logic.py that regexes assemble_row for
# `scored.get("...")` and compares both directions. Without that test this
# would just be a fourth statement of the same mapping, free to drift, which
# is the defect this module keeps re-learning.
MODEL_KEYS_CONSUMED = frozenset({
    "Author_Name", "Total_Score", "ACTION", "Engage_Before", "ICP_Unverified",
    "F1_Score", "F2_Score", "F3_Score", "F4_Score", "F5_Score",
    "F1_Reason", "F2_Reason", "F4_Reason",
    "Auto_Skip_Triggered", "Auto_Skip_Reason",
    # Qualification_Type [#296] -- assemble_row reads it (scored.get). On a V2
    # row it is what _verify_scores_v2 DERIVED (the model's own is overwritten);
    # on a V1 row the key is absent and assemble_row's default "" is written.
    # Arm-independent: these registries account for what assemble_row consumes,
    # not for which arm produced it.
    "Qualification_Type",
    # Primary_Conversation_Lane [#382] -- assemble_row reads it (scored.get) into
    # the Conversation_Lane column on V2 rows; absent on V1, where the rubric_id
    # gate leaves the lane blank. One of the few fields that comes FROM the model.
    "Primary_Conversation_Lane",
})

# Model keys we KNOWINGLY throw away, with the reason for each. Being on this
# list is a decision, not an oversight -- that is the point of naming it.
#
#   Post_Number     batch position, orchestrator-generated; meaningless once
#                   the row is written.
#   Org_Account     decided BEFORE the prompt by the Patch 28 logo-vs-headshot
#                   heuristic; the model only echoes back what it was told.
#   Scraped_At      the orchestrator computes Scrape_Date itself from the
#                   Apify run's finishedAt, never from the model.
#   Post_Age_Hours  computed by compute_times(); not a Scored Posts column.
#
#   F3_Reason, F5_Reason
#                   NOT "safe to drop" -- genuinely lost model reasoning. They
#                   are discarded only because no column exists for them.
#                   docs/scoring_mechanism_map.md counts how often the rubric
#                   instructs the model to write them (F3 8 times, F5 5). If
#                   they are ever wanted they go on the END of
#                   SCORED_POSTS_COLUMNS -- append, never insert, which is what
#                   broke the probe tab at P67 -- exactly as F1_Reason and
#                   F2_Reason did on 2026-08-06.
# V2 multi-topic model output keys [#296] this orchestrator KNOWINGLY discards.
# The V2 rubric's Output Schema declares more fields than the pipeline writes;
# each below is dropped for a stated reason so a genuinely NOVEL V2 key (real
# schema drift) still surfaces in the unmapped report:
#   Core_Score           recomputed by _verify_scores_v2 into Total_Score (the
#                        reused carry field); the model's own value is advisory.
#   Primary_Conversation_Lane
#                        NO LONGER DROPPED (#382): CONSUMED by assemble_row into
#                        the Conversation_Lane column. It is one of the few fields
#                        that legitimately comes FROM the model. Removed from this
#                        set so the row's lane classification is a real mapping,
#                        not a silent discard, and so a schema change to it would
#                        surface. Descriptive only -- never changes score/quals.
#   Secondary_Lane, Lane_Reason
#                        conversation-lane CLASSIFICATION detail with no column;
#                        descriptive only, never changes score/qualification.
#   Lane_Priority        the MODEL's own priority output -- deliberately NOT
#                        trusted: the Lane_Priority column is looked up from the
#                        ratified taxonomy (apify_client.lane_priority_for) for the
#                        classified lane, so the model's value is discarded on
#                        purpose (#382).
#   Primary_HU_Signal, Comment_Angle
#                        advisory generation hints; no column consumes them yet.
#   Missing_Timing_Data  a model self-report; the orchestrator computes timing.
MODEL_KEYS_INTENTIONALLY_DROPPED_V2 = frozenset({
    "Core_Score", "Secondary_Lane", "Lane_Priority",
    "Lane_Reason", "Primary_HU_Signal", "Comment_Angle", "Missing_Timing_Data",
})
MODEL_KEYS_INTENTIONALLY_DROPPED = frozenset({
    "Post_Number", "Org_Account", "Scraped_At", "Post_Age_Hours",
    "F3_Reason", "F5_Reason",
}) | MODEL_KEYS_INTENTIONALLY_DROPPED_V2


def unmapped_model_keys(scored: dict) -> list[str]:
    """Model keys that nothing consumes and nobody declared droppable.

    A key surfacing here means one of two things, both worth seeing: the
    rubric's output schema grew and the orchestrator did not follow, or the
    model invented a field. Neither is worth halting a paid scoring run for,
    so this only ever REPORTS -- see run(), where the result reaches Run_Log
    notes and the Actions log and nothing else.

    Exists because the failure it catches is silent by construction:
    assemble_row is a hand-written dict and SCORED_POSTS_COLUMNS is a separate
    statement of the same schema, so a key the model produces and the row
    omits vanishes with no error at all. That is how F1_Reason -- carrying
    every orchestrator override notice -- was discarded for this pipeline's
    entire life, until a column was appended for it on 2026-08-06.

    Pure. Never raises: a non-dict argument yields []."""
    if not isinstance(scored, dict):
        return []
    return sorted(set(scored) - MODEL_KEYS_CONSUMED - MODEL_KEYS_INTENTIONALLY_DROPPED)


def assemble_row(record: dict, scored: dict, scrape_time: datetime,
                 rubric_id: str = apify_client.RUBRIC_V1) -> dict:
    """Merge Apify record + model output into a Scored Posts row dict.
    Field provenance: URL/headline/LI URL/location/Post_Text come from the
    Apify record, never from the model's JSON. `rubric_id` (#296) names the arm
    that produced this row and defaults to V1 so bare callers are unchanged.

    Deliberately a hand-written dict and NOT derived from
    SCORED_POSTS_COLUMNS: the provenance rule above is why. Deriving the
    mapping would lose the record-vs-model distinction, which is load-bearing.
    The cost of writing it by hand is that a model key can be dropped
    silently -- see unmapped_model_keys, which names that cost rather than
    removing it."""
    age_hours, engage_before = compute_times(record, scrape_time)
    full_text = record["POST_TEXT_FULL"] or ""
    # Conversation lane (#382): on V2 rows the lane is one of the few fields that
    # legitimately comes FROM the model -- the V2 rubric classifies a
    # Primary_Conversation_Lane on every row and it was previously DROPPED. The
    # Conversation_Lane /
    # Lane_Priority sheet columns used to ride from record lane metadata, which is
    # blank because one keyword scrape lane spans every topic. Persist the model's
    # classification instead; look Lane_Priority up from the ratified taxonomy
    # (never trust the model's own Lane_Priority output). Descriptive only -- this
    # touches no score/qualification/ACTION. V1 rows have no lane taxonomy, so they
    # stay blank exactly as before (rubric_id gate + V1 rubric never emits the key).
    v2_lane = ""
    v2_lane_priority = ""
    if rubric_id == apify_client.RUBRIC_V2:
        v2_lane = (scored.get("Primary_Conversation_Lane") or "").strip()
        v2_lane_priority = apify_client.lane_priority_for(v2_lane) if v2_lane else ""
    return {
        "Scrape_Date": scrape_time.date().isoformat(),
        "Post_Date": record["POST_DATE"],
        "Post_URL": record["POST_URL"],
        "Author_Name": record["AUTHOR_NAME"] or scored.get("Author_Name", "Unknown"),
        "Author_Headline": record["AUTHOR_HEADLINE"],
        "Author_LI_URL": record["AUTHOR_LINKEDIN_URL"],
        "Author_Location": record["AUTHOR_LOCATION"],
        "Post_Text": full_text[:POST_TEXT_SHEET_CAP],
        "Total_Score": scored.get("Total_Score", 0),
        "ACTION": scored.get("ACTION", "Skip"),
        # Write-boundary only: Sheets cells need "", not Python None.
        # engage_before is None when POST_DATE was missing (Patch 50) —
        # do not fake a date here, leave the cell blank.
        "Engage_Before": scored.get("Engage_Before") or engage_before or "",
        "ICP_Unverified": scored.get("ICP_Unverified", "No"),
        "F1_Score": scored.get("F1_Score", 0),
        "F2_Score": scored.get("F2_Score", 0),
        "F3_Score": scored.get("F3_Score", 0),
        "F4_Score": scored.get("F4_Score", 0),
        "F5_Score": scored.get("F5_Score", 0),
        "F4_Reason": (scored.get("F4_Reason") or "")[:F4_REASON_CAP],
        "Comment_Suggestion": "",   # always blank: comments live in the queue
        "Auto_Skip_Triggered": scored.get("Auto_Skip_Triggered", "No"),
        "Auto_Skip_Reason": scored.get("Auto_Skip_Reason") or "",
        "Actioned": "FALSE",
        "Comment_Status": CS_NOT_QUEUED,
        "Suppression_Reason": "",
        # _verify_scores writes its override audit trail into obj["F1_Reason"]
        # (Patch 41 arithmetic, invalid-Skip, band-mismatch, Patch 30; Patch
        # 46's note goes to F4_Reason above) -- copy it through so write_rows
        # no longer drops it on the floor.
        # F2_Reason is reserved for a future factor-2-specific note; nothing
        # writes it yet, so it is always "". Both reuse F4_REASON_CAP: same
        # write-boundary cap, no need for a separate constant per column.
        # These truncations are now a BACKSTOP for uncorrected rows only:
        # _fit_with_audit has already fitted any corrected field under the same
        # cap, so this slice is a no-op on exactly the rows that carry a trail.
        "F1_Reason": (scored.get("F1_Reason") or "")[:F4_REASON_CAP],
        "F2_Reason": (scored.get("F2_Reason") or "")[:F4_REASON_CAP],
        # QUERY comes from the Apify record (map_record already computed it,
        # possibly enriched by dedup()'s Layer-1 accumulation), not from the
        # model's JSON -- direct indexing, not .get(), matching Post_URL/
        # Author_Location above: map_record() always sets this key.
        "Query": record["QUERY"],
        # V2 dual-output fields [#293/#296]. The arm stamp is ALWAYS written,
        # keyed by rubric_id (V1 rows carry the V1 pin, V2 rows the V2 pin), so
        # every row self-describes its scorer. Conversation_Lane/Lane_Priority
        # carry the model's per-post classification on V2 rows (#382, computed
        # above); blank on V1, which has no lane taxonomy. Qualification_Type is
        # what _verify_scores_v2 DERIVED (blank on V1, which never sets it).
        "Scoring_Rubric_Version": RUBRIC_STAMPS[rubric_id],
        "Conversation_Lane": v2_lane,
        "Lane_Priority": v2_lane_priority,
        "Qualification_Type": scored.get("Qualification_Type", ""),
        # Discovery_Source [#347] -- the SOURCING axis. Rides from the record's
        # own DISCOVERY_SOURCE when a lane supplies it (the #348 PW lane sets
        # "Profile Watchlist"); every keyword lane leaves it unset, so this
        # defaults to "Topic Discovery" -- the same record.get-with-default
        # pattern as Conversation_Lane above, never blank, so the #291 slice has
        # no NULL ambiguity.
        "Discovery_Source": record.get(
            "DISCOVERY_SOURCE", apify_client.DISCOVERY_TOPIC_DISCOVERY),
        # ICP_Watchlist [2026-09-22] -- identity, not lane (see
        # apify_client.is_icp_watchlist_author). map_record stamps the key
        # only on a True match (same conditional-stamp pattern as
        # DISCOVERY_SOURCE above), so this default supplies "No" for every
        # other row -- never blank, matching ICP_Unverified/
        # Auto_Skip_Triggered's own default-write convention two lines up.
        "ICP_Watchlist": record.get("ICP_WATCHLIST", "No"),
    }


def null_content_row(record: dict, scrape_time: datetime) -> dict:
    """field_map v1.1 null-content guard: audit-trail Skip, empty Post_Text.
    The arm stamp still rides along (#296): a null-content record from a V2 lane
    is stamped V2, resolved from its own lane exactly as a scorable one would be,
    so the arm slice stays complete even for rows that never reached the model."""
    row = assemble_row(record, {
        "Total_Score": 0, "ACTION": "Skip", "Auto_Skip_Triggered": "Yes",
        "Auto_Skip_Reason": "Null post content — no text to score or comment on",
        "ICP_Unverified": "No",
    }, scrape_time, rubric_id_for_record(record))
    row["Post_Text"] = ""
    return row


def gist_guard(rows: list[dict]) -> None:
    """Abort if the batch about to be written looks like scoring strings."""
    texts = [r["Post_Text"] for r in rows if r["Post_Text"]]
    if not texts:
        return
    short = sum(1 for t in texts if len(t) <= 400)
    bracketed = sum(1 for t in texts if BRACKET_SUMMARY_RE.search(t))
    if bracketed or (len(texts) >= 5 and short == len(texts)):
        raise RuntimeError(
            "Gist guard: Post_Text batch looks like the 400-char scoring string "
            f"({short}/{len(texts)} short, {bracketed} bracket-summaries). "
            "Re-map to POST_TEXT_FULL before writing."
        )


def write_rows(rows: list[dict]) -> int:
    sheets.verify_header(SCORED_POSTS_TAB, SCORED_POSTS_COLUMNS)
    gist_guard(rows)
    before = sheets.row_count(SCORED_POSTS_TAB)
    data = [[row[c] for c in SCORED_POSTS_COLUMNS] for row in rows]
    written = sheets.append_rows(SCORED_POSTS_TAB, data, expected_width=len(SCORED_POSTS_COLUMNS))
    after = sheets.row_count(SCORED_POSTS_TAB)
    if after != before + written:
        raise RuntimeError(f"Row-count verify failed: expected {before + written}, found {after}")
    if written == 0:
        # GUARD: written == 0 means max(2, after - written + 1) == after + 1,
        # so the spot check below would ask for H{after+1}:H{after} -- lo > hi.
        # Sheets previously normalized that reversed range silently and
        # returned data anyway; SCORED.col_range raises ValueError on lo > hi
        # instead. The check exists to verify rows just appended, so with none
        # appended there is nothing to verify -- skip it rather than route a
        # deliberately invalid range through Schema.
        return written
    # Post-write Post_Text spot check (>=3 non-skip rows where available).
    sample = sheets.get_values(SCORED.col_range("Post_Text", max(2, after - written + 1), after))
    flat = [r[0] for r in sample if r and r[0]]
    if flat and all(len(t) <= 400 for t in flat[:10]) and len(flat) >= 3:
        raise RuntimeError("Post-write Post_Text check FAILED: sampled cells all <=400 chars")
    return written


def cap_scorable(scorable: list[dict], raw: str | None) -> list[dict]:
    """Manual test-run cap (SCORE_MAX_POSTS, daily_cycle `max_posts` input).
    Blank/unset = no cap (every scheduled cycle). A positive integer keeps the
    first N fresh scorable records; the rest are simply not written, so
    cross-run dedup lets the next scrape re-fetch and score them (the same
    deferral a failed batch gets). Anything else raises rather than silently
    running uncapped."""
    raw = (raw or "").strip()
    if not raw:
        return scorable
    n = int(raw)
    if n <= 0:
        raise ValueError(f"SCORE_MAX_POSTS must be a positive integer, got {raw!r}")
    return scorable[:n]


def run(records: list[dict], scrape_time: datetime, cfg: Config) -> dict:
    """Full Stage 2. Returns run-summary counts plus the written rows."""
    existing_urls, existing_activity_ids = read_existing_urls()
    fresh, xquery_dupes, xrun_dupes = dedup(records, existing_urls, existing_activity_ids)
    null_rows = [null_content_row(r, scrape_time) for r in fresh if not r["POST_TEXT_FULL"]]
    scorable = cap_scorable([r for r in fresh if r["POST_TEXT_FULL"]],
                            os.environ.get("SCORE_MAX_POSTS"))

    # RUBRIC ROUTING (#296): group scorable records by their lane's scoring
    # rubric BEFORE the batch loop, so one arm's V2 records and another's V1
    # records score through the same loop with DIFFERENT system prompts, and no
    # batch ever mixes rubrics. Grouping is above the loop; the existing
    # scoring_batch_size slicing runs WITHIN each group, unchanged. A record's
    # rubric id is resolved purely from record["LANE"] (fail-safe V1); every
    # record with no LANE -- which is every record in the pre-#296 world and in
    # every test that omits it -- falls into the V1 group, so with one arm this
    # is byte-identical to the old single-prompt loop. dict preserves first-seen
    # order, so a V1-first record stream still writes V1 rows first.
    groups: dict[str, list[dict]] = {}
    # PRE-SCORE GEOGRAPHY DROP [2026-10-05, Derek-approved]. _verify_scores_v2
    # runs the V2 geo gate FIRST and it overrides any score, so a V2 record whose
    # authoritative Apify AUTHOR_LOCATION is a present non-US/CA code is a Skip
    # whatever the model says. Run_Log 2026-09-22..10-05: 69-81% of each cycle's
    # scored rows ended this way, ~$5.60/cycle of scoring spend buying a verdict
    # code had already decided. Such records now skip the API call and are
    # written through the SAME _verify_scores gate and the SAME assemble_row with
    # zeroed factors, BEFORE apply_weekly_cap / the denylist, exactly where their
    # model-scored rows used to join `rows`. So ACTION, Auto_Skip_Reason, the
    # status columns, cross-run dedup (read_existing_urls), the weekly author cap,
    # the Run_Log counts (scored / Skip / geo dropped) and Dashboard v2 (which
    # reads ACTION and the status columns, never a factor score) are unchanged.
    # What is lost: F1-F3 / Total_Score (written 0) and the model's reasons on
    # those rows. GEO_UNKNOWN (blank code) still scores -- default closed, same
    # as the gate. V2-only: the V1 lane has no code geo gate.
    geo_prescore_rows: list[dict] = []
    for rec in scorable:
        rid = rubric_id_for_record(rec)
        if (rid == apify_client.RUBRIC_V2
                and action_tier.v2_geo_verdict(rec.get("AUTHOR_LOCATION", "")) == action_tier.GEO_DROP):
            obj = {"F1_Score": 0, "F2_Score": 0, "F3_Score": 0, "Auto_Skip_Reason": None}
            _verify_scores(obj, rid, rec.get("AUTHOR_LOCATION", ""), rec.get("DISCOVERY_SOURCE", ""))
            geo_prescore_rows.append(assemble_row(rec, obj, scrape_time, rid))
            continue
        groups.setdefault(rid, []).append(rec)
    # One system prompt per arm, built once (not per batch): a group of many
    # batches pays the file read + strip a single time. Built here, before the
    # loop, so a rubric-file read error surfaces before any paid model call.
    prompts = {rid: build_system_prompt(RUBRIC_PATHS[rid]) for rid in groups}

    rows: list[dict] = list(geo_prescore_rows)
    size = cfg.scoring_batch_size
    # Per-batch isolation [2026-07-22]: one bad batch must not abort its
    # siblings' paid work. A failed batch's records are simply NOT written --
    # cross-sheet dedup only checks written rows, so tomorrow's scrape re-fetches
    # and re-scores them for free (deferral without deferral state). The SDK
    # already retried each call twice, so anything caught here failed hard.
    # Isolation and the FM-2 tripwire count across ALL arms' batches (below): a
    # V2 batch failing must not abort a sibling V1 batch's paid work, and vice
    # versa -- the same property the isolation block always had, now spanning
    # arms as well as batches.
    failed: list[str] = []
    deferred = 0
    total_batches = 0
    # Model keys nothing consumes and nobody declared droppable. Collected
    # across every batch, REPORTED and never acted on -- see
    # unmapped_model_keys. A junk key from the model must not kill a paid run.
    unmapped: set[str] = set()
    for rubric_id, recs in groups.items():
        system_prompt = prompts[rubric_id]
        for start in range(0, len(recs), size):
            batch = recs[start : start + size]
            total_batches += 1
            try:
                scored = score_batch(batch, scrape_time, system_prompt, rubric_id)
            except (anthropic.APIError, ValueError, RuntimeError) as exc:
                failed.append(f"{type(exc).__name__}: {str(exc)[:120]}")
                deferred += len(batch)
                print(f"scoring {rubric_id} batch {start // size} FAILED, {len(batch)} "
                      f"records deferred to tomorrow's scrape: {exc}")
                continue
            for s in scored:
                unmapped.update(unmapped_model_keys(s))
            rows.extend(assemble_row(rec, s, scrape_time, rubric_id)
                        for rec, s in zip(batch, scored))

    prior_author_weeks: dict[tuple[str, str], str] = {}
    prior_index_note = ""
    try:
        prior_author_weeks = _load_prior_author_weeks()
    except Exception as exc:
        prior_index_note = (
            f"cross-run author cap index unreadable, within-batch cap only: "
            f"{type(exc).__name__}: {str(exc)[:120]}"
        )
        print(f"scoring: {prior_index_note}")
    author_suppressed = apply_weekly_cap(rows, prior_author_weeks)

    # DO-NOT-COMMENT denylist (OUTBOUND). Suppress any row whose author is on the
    # Do_Not_Comment tab, unconditionally -- regardless of score or weekly-cap
    # outcome. Runs AFTER apply_weekly_cap on purpose: the cap only ever compares
    # an author against themselves, so overwriting a denied author's status here
    # never changes another author's keeper. read_eligible admits only blank/
    # Not_Queued, so a Suppressed_Do_Not_Comment row never reaches generation.
    # Fail-open: an unreadable tab yields an EMPTY denylist (deny nobody) with a
    # WARN, never a halt -- see denylist.load(). Counted only for rows that were
    # still comment-eligible (blank/Not_Queued), i.e. the ones this pass actually
    # kept out of generation, so the telemetry is not inflated by rows the weekly
    # cap already suppressed.
    denylist_suppressed = denylist_mod.apply(rows, denylist_mod.load())
    if denylist_suppressed:
        print(f"scoring: Do_Not_Comment denylist suppressed {denylist_suppressed} "
              f"row(s) from generation.")

    all_rows = rows + null_rows
    written = write_rows(all_rows) if all_rows else 0

    # FM-2 majority tripwire, AFTER the write (survivors-first, the same
    # crash-safety ordering as B4 and the Expired marking): a minority of
    # failed batches is transient weather and continues with a Run_Log note;
    # a majority is a systemic signal (credit exhaustion, outage) and must
    # fail LOUDLY -- never a quiet OK with most of the scrape unscored.
    if failed and len(failed) / total_batches > 0.5:
        counts: dict[str, int] = {}
        for f in failed:
            label = f.split(":", 1)[0]
            counts[label] = counts.get(label, 0) + 1
        hist = ", ".join(f"{k} x{n}" for k, n in sorted(counts.items(), key=lambda kv: -kv[1]))
        raise RuntimeError(
            f"FM-2: scoring batch exhaustion -- {len(failed)} of {total_batches} batches "
            f"failed ({deferred} records deferred; {written} surviving rows written); "
            f"error split: {hist}"
        )

    if unmapped:
        print(f"scoring: {len(unmapped)} unmapped model key(s) dropped at the "
              f"write boundary: {', '.join(sorted(unmapped))}")

    actions = {"Engage": 0, "Usually Engage": 0, "Monitor": 0, "Skip": 0}
    for r in rows:
        actions[r["ACTION"]] = actions.get(r["ACTION"], 0) + 1
    # Patch 58 telemetry: F4 tier distribution over the same scored population,
    # surfaced as a Run_Log note so the F4 re-anchor's live shift is watchable
    # per cycle (the one-week watch the patch lands with). Not a new logger and
    # not a gate -- report-only, keyed off the existing per-cycle summary. Any
    # off-ladder F4 value is counted under its own key rather than dropped, so a
    # numeric F4 the model ever emits off the 20/14/6/0 ladder shows up under
    # its own key instead of being dropped. assemble_row always writes
    # F4_Score (defaulting a missing/blank score to 0), so the `.get` default
    # here is a belt-and-braces fallback, not the missing-key handler -- a row
    # with no score counts as tier 0, same as the write boundary treats it.
    f4_dist: dict[int, int] = {20: 0, 14: 0, 6: 0, 0: 0}
    for r in rows:
        tier = r.get("F4_Score", 0)
        f4_dist[tier] = f4_dist.get(tier, 0) + 1
    f4_line = " ".join(f"{tier}:{f4_dist[tier]}"
                       for tier in sorted(f4_dist, reverse=True))
    # Fix A / #322 geography telemetry, report-only (like f4_dist): the count of
    # V2 rows the code geo gate DROPPED (non-US/CA), plus the count of V2 rows
    # with an unverifiable (blank) country code that were NOT auto-skipped and so
    # reached the qualification gates -- the "geography unverified" flag. Both
    # scan the already-written rows. geo_blank excludes EVERY auto-skip (geo or
    # otherwise), so a blank-location row removed for some other reason is not
    # miscounted as geography-unverified inventory (a row that never survives
    # carries no geography risk). No schema change and no new logger; daily()
    # surfaces the line in Run_Log notes.
    v2_pin = RUBRIC_STAMPS[apify_client.RUBRIC_V2]
    geo_dropped = sum(
        1 for r in rows
        if r.get("Auto_Skip_Reason") == action_tier.V2_GEO_DROP_REASON
    )
    geo_blank = sum(
        1 for r in rows
        if r.get("Scoring_Rubric_Version") == v2_pin
        and not (r.get("Author_Location") or "").strip()
        and r.get("Auto_Skip_Triggered") != "Yes"
    )
    return {
        "scraped": len(records),
        "xquery_dupes": xquery_dupes,
        "xrun_dupes": xrun_dupes,
        "null_content": len(null_rows),
        "scored": len(rows),
        "actions": actions,
        # Patch 58: F4 tier distribution string ("20:a 14:b 6:c 0:d"), empty
        # only when nothing was scored. daily() surfaces it in Run_Log notes.
        "f4_dist": f4_line if rows else "",
        # Fix A / #322: V2 geography telemetry. Empty string when the geo gate
        # neither dropped nor flagged anything, so daily() only notes it when
        # there is something to note (same shape as f4_dist / the fail notes).
        "geo_scope": (
            f"V2 geo: {geo_dropped} dropped (non-US/CA; "
            f"{len(geo_prescore_rows)} before scoring, no API call), "
            f"{geo_blank} blank/unverified"
        ) if (geo_dropped or geo_blank) else "",
        "author_suppressed": author_suppressed,
        # Competitor suppression REMOVED 2026-07-22 (Derek's decision, field_map
        # v1.4). Key kept as literal 0 so Run_Log column N stays populated and
        # its schema mapping in run_log.append never shifts.
        "competitor_suppressed": 0,
        "written": written,
        "rows": all_rows,
        # Empty string when clean; daily() surfaces it in Run_Log notes.
        "score_batches_failed": (
            f"{len(failed)} of {total_batches} batches ({deferred} records deferred): "
            + "; ".join(failed)
        ) if failed else "",
        # Same shape and the same destination: empty string when clean, and
        # daily() surfaces it in Run_Log notes. A REPORT, never a halt -- the
        # rows above are already written and unaffected. Non-empty means the
        # model emitted a field neither assemble_row nor
        # MODEL_KEYS_INTENTIONALLY_DROPPED accounts for, i.e. the output
        # schema moved and nothing downstream noticed. That silence is the
        # defect; this string is the whole fix.
        "unmapped_model_keys": (
            "model emitted keys nothing consumes and nothing declared "
            f"droppable: {', '.join(sorted(unmapped))}"
        ) if unmapped else "",
        # Same shape and destination as the two notes above: empty string
        # when the cross-run author-cap index read cleanly, populated when it
        # didn't. A fail-open boundary -- see the try/except above -- never a
        # halt, since the within-batch cap still ran regardless.
        "prior_author_cap_note": prior_index_note,
    }
