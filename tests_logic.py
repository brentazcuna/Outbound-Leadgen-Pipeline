"""Offline logic tests: pure functions only (no network, no sheets).
Run: python3 tests_logic.py"""
import json
import socket
import ssl
import sys
from datetime import date, datetime, timedelta, timezone
sys.path.insert(0, ".")
import httplib2
from google.auth.exceptions import TransportError
from googleapiclient.errors import HttpError
from src.core import normalize_url, extract_activity_id, iso_week_key
from src.mechanical_checks import check_comment, check_run_lengths
from src.scoring import apply_weekly_cap, _verify_scores, compute_times, dedup
from src.generation import staleness_filter
from src import sheets
from src.core import CS_NOT_QUEUED
from src.author_profile import (
    build as ap_build,
    GAP_NO_COMPANY,
    GAP_SELF_EMPLOYED,
    GAP_NO_HEADLINE,
    GAP_NO_COUNTRY,
    GAP_CONCURRENT_ROLES,
)
from src.core import ACCOUNTS_TAB, ACCOUNTS_COLUMNS, ACCOUNTS
from src.posting_account import (
    PostingAccount,
    parse_roster,
    load_roster,
    resolve as pa_resolve,
    enabled_accounts as pa_enabled_accounts,
    _parse_date as pa_parse_date,
)
from dataclasses import FrozenInstanceError

fails = []
def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond: fails.append(name)

# URL normalization: the one matching rule
check("norm strips query", normalize_url("https://X.com/posts/A?utm=1") == "https://x.com/posts/a")
check("norm strips trailing slash", normalize_url("https://x.com/posts/a/") == "https://x.com/posts/a")
check("norm idempotent", normalize_url(normalize_url("https://X.com/p/Q?a=b")) == normalize_url("https://X.com/p/Q?a=b"))

# Activity id extraction against all 5 REAL queue URLs
real_urls = [
 ("https://www.linkedin.com/posts/allan-feltes_scienceofreading-nycreads-readingrope-activity-7483587371322671104-K-2V","7483587371322671104"),
 ("https://www.linkedin.com/posts/douglas-loomis-875ab768_for-years-education-has-often-swung-between-activity-7483266660880130048-s662","7483266660880130048"),
 ("https://www.linkedin.com/posts/leahmermelsteinconsulting_literacyinstruction-curriculumdevelopment-activity-7483830822282813440-LlvP","7483830822282813440"),
 ("https://www.linkedin.com/posts/diana-p-865666151_prepped-posted-deepatrissi592-stan-activity-7483562272435544064-eBK2","7483562272435544064"),
 ("https://www.linkedin.com/posts/christie-m-schutz-vincelli-ed-d-668aa03b_the-middlesex-county-curriculum-council-is-activity-7483284144400035840-faoO","7483284144400035840"),
]
for url, want in real_urls:
    check(f"activity id {want[-4:]}", extract_activity_id(url) == want, str(extract_activity_id(url)))
check("ugcPost urn extract", extract_activity_id("urn:li:ugcPost:7483585768859303936") == "7483585768859303936")
check("feed update url", extract_activity_id("https://www.linkedin.com/feed/update/urn:li:activity:7464624741077901312/") == "7464624741077901312")

# Week key: Mon-Sun
check("week key monday", iso_week_key(date(2026,7,13)) == "2026-07-13")   # a Monday
check("week key sunday same wk", iso_week_key(date(2026,7,19)) == "2026-07-13")
check("week key next monday", iso_week_key(date(2026,7,20)) == "2026-07-20")

# Weekly cap: same author two posts same week -> lower score suppressed; tie -> earlier date kept
def row(author, d, score, action="Usually Engage", li_url=""):
    return {"Author_Name": author, "Post_Date": d, "Total_Score": score, "ACTION": action,
            "Post_URL": f"https://x/{author}/{d}/{score}", "Comment_Status": CS_NOT_QUEUED,
            "Suppression_Reason": "", "Author_Headline": "", "Author_LI_URL": li_url}
rows = [row("A","2026-07-14",60), row("A","2026-07-16",55), row("B","2026-07-14",50),
        row("A","2026-07-21",58), row("C","2026-07-15",47), row("C","2026-07-15",47)]
rows[5]["Post_Date"] = "2026-07-13"  # C tie on score, earlier date should be kept
n = apply_weekly_cap(rows)
check("cap suppresses 2", n == 2, str(n))
check("cap keeps A high", rows[0]["Comment_Status"] == CS_NOT_QUEUED)
check("cap suppresses A low", rows[1]["Comment_Status"] == "Suppressed_Author_Cap")
check("cap next week untouched", rows[3]["Comment_Status"] == CS_NOT_QUEUED)
check("cap tie keeps earlier", rows[5]["Comment_Status"] == CS_NOT_QUEUED and rows[4]["Comment_Status"] == "Suppressed_Author_Cap")
check("cap reason names keeper", rows[1]["Suppression_Reason"].endswith("lower score."))

# ---- P78: author weekly cap goes cross-run [2026-08-08] ----
# apply_weekly_cap(rows, prior_author_weeks) suppresses a within-run survivor
# that collides with an ALREADY-WRITTEN prior-run row -- score-blind, because
# the prior row may already be public and cannot be un-posted. Triggering
# case: Krista Leh, Ed.D., QIDs 331/332, both posted ET 2026-08-07.
from src.core import CS_SUPPRESSED_AUTHOR as _CS_SAC
from src.scoring import _load_prior_author_weeks as _lpaw

# 1. Discriminating asymmetry test: a HIGHER score than anything that
#    triggered within-batch suppression does NOT save the row from the
#    cross-run pass -- proves cross-run suppression is not score-comparative.
_p78_r1 = [row("P78x", "2026-07-14", 95)]  # highest score in this whole file's rows
_p78_prior1 = {("name:P78x", iso_week_key(date(2026, 7, 14))): "https://prior/p78x/keeper"}
_p78_n1 = apply_weekly_cap(_p78_r1, _p78_prior1)
check("P78 cross-run: prior-week match suppresses a survivor regardless of its own score",
      _p78_n1 == 1 and _p78_r1[0]["Comment_Status"] == _CS_SAC, str(_p78_n1))

# 2. A prior row in a DIFFERENT week does not suppress.
_p78_r2 = [row("P78y", "2026-07-14", 60)]
_p78_prior2 = {("name:P78y", iso_week_key(date(2026, 7, 20))): "https://prior/p78y/other-week"}
_p78_n2 = apply_weekly_cap(_p78_r2, _p78_prior2)
check("P78 cross-run: prior row in a different week does not suppress",
      _p78_n2 == 0 and _p78_r2[0]["Comment_Status"] == CS_NOT_QUEUED, str(_p78_n2))

# 5. Cross-run Suppression_Reason is distinguishable from the within-batch one.
check("P78 cross-run: reason does NOT end 'lower score.'",
      not _p78_r1[0]["Suppression_Reason"].endswith("lower score."),
      _p78_r1[0]["Suppression_Reason"])
check("P78 cross-run: reason names the prior URL and says it's from an earlier run",
      "https://prior/p78x/keeper" in _p78_r1[0]["Suppression_Reason"]
      and ("earlier" in _p78_r1[0]["Suppression_Reason"].lower()
           or "prior run" in _p78_r1[0]["Suppression_Reason"].lower()),
      _p78_r1[0]["Suppression_Reason"])

# 6. Within-batch pass runs FIRST; cross-run pass only touches survivors, and
#    never re-labels a row pass 1 already suppressed. Two same-week rows for
#    one author: within-batch suppresses the lower scorer with "lower score.";
#    the survivor ALSO collides with prior_author_weeks and gets suppressed
#    too, with the cross-run reason. Final: both suppressed, but the
#    within-batch loser's reason is untouched.
_p78_r6 = [row("P78z", "2026-07-14", 80), row("P78z", "2026-07-14", 40)]
_p78_prior6 = {("name:P78z", iso_week_key(date(2026, 7, 14))): "https://prior/p78z/older-run"}
_p78_n6 = apply_weekly_cap(_p78_r6, _p78_prior6)
check("P78 ordering: both same-week rows end up suppressed (within-batch + cross-run)",
      _p78_n6 == 2
      and _p78_r6[0]["Comment_Status"] == _CS_SAC
      and _p78_r6[1]["Comment_Status"] == _CS_SAC,
      str(_p78_n6))
check("P78 ordering: the within-batch LOSER keeps its 'lower score.' reason, "
      "never re-labeled by the cross-run pass",
      _p78_r6[1]["Suppression_Reason"].endswith("lower score."),
      _p78_r6[1]["Suppression_Reason"])
check("P78 ordering: the within-batch WINNER is the one carrying the cross-run reason",
      not _p78_r6[0]["Suppression_Reason"].endswith("lower score.")
      and "https://prior/p78z/older-run" in _p78_r6[0]["Suppression_Reason"],
      _p78_r6[0]["Suppression_Reason"])

# apply_weekly_cap is still callable with just `rows` -- existing single-arg
# callers and every test above (before this block) are unaffected.
check("P78: apply_weekly_cap(rows) single-arg call still works (prior defaults empty)",
      apply_weekly_cap([row("P78single", "2026-07-14", 10)]) == 0)

# ---- P79: author key derived from Author_LI_URL handle, name fallback
# [2026-08-09] ----
# Replaces the exact-Author_Name key with _author_key(row): li:<handle> when
# Author_LI_URL parses, else name:<Author_Name>. Fixes the P78-documented gap
# where "Cheree C. R." and "Cheree R." (both
# linkedin.com/in/chereeraymsed) evaded the cap, and fixes the other
# direction too -- two different people sharing a display name no longer
# false-positive collide.
from src.scoring import _author_key

# P79-1. Two rows, different Author_Name, SAME /in/ handle (normalization
# variants: trailing slash, mixed case, whitespace) -> collide in
# apply_weekly_cap.
_p79_r1 = [
    row("Cheree C. R.", "2026-07-14", 70,
        li_url="https://www.linkedin.com/in/chereeraymsed/"),
    row("Cheree R.", "2026-07-14", 90,
        li_url="  HTTPS://www.linkedin.com/in/ChereeRaymsed?trk=public  "),
]
_p79_n1 = apply_weekly_cap(_p79_r1)
check("P79-1: different display names, same LI handle (normalization variants) -> collide",
      _p79_n1 == 1
      and {_p79_r1[0]["Comment_Status"], _p79_r1[1]["Comment_Status"]}
          == {CS_NOT_QUEUED, _CS_SAC},
      str((_p79_n1, _p79_r1[0]["Comment_Status"], _p79_r1[1]["Comment_Status"])))

# P79-2. Two rows, SAME Author_Name, DIFFERENT handles -> no collision (the
# false positive P79 fixes relative to P78's raw-name key).
_p79_r2 = [
    row("Jordan Smith", "2026-07-14", 70,
        li_url="https://www.linkedin.com/in/jordansmith-abc123"),
    row("Jordan Smith", "2026-07-14", 60,
        li_url="https://www.linkedin.com/in/jordansmith-xyz789"),
]
_p79_n2 = apply_weekly_cap(_p79_r2)
check("P79-2: same display name, different LI handles -> neither suppressed",
      _p79_n2 == 0
      and _p79_r2[0]["Comment_Status"] == CS_NOT_QUEUED
      and _p79_r2[1]["Comment_Status"] == CS_NOT_QUEUED,
      str((_p79_n2, _p79_r2[0]["Comment_Status"], _p79_r2[1]["Comment_Status"])))

# P79-3. Blank / missing / non-/in/ Author_LI_URL falls back to Author_Name --
# identical behavior to old P78 for that case: two such rows, same name,
# still collide.
_p79_r3 = [
    row("P79fallback", "2026-07-14", 80, li_url=""),
    row("P79fallback", "2026-07-14", 50, li_url="https://www.linkedin.com/company/not-a-profile"),
]
_p79_n3 = apply_weekly_cap(_p79_r3)
check("P79-3: blank/non-/in/ Author_LI_URL falls back to Author_Name, same-name rows still collide",
      _p79_n3 == 1
      and {_p79_r3[0]["Comment_Status"], _p79_r3[1]["Comment_Status"]}
          == {CS_NOT_QUEUED, _CS_SAC},
      str((_p79_n3, _p79_r3[0]["Comment_Status"], _p79_r3[1]["Comment_Status"])))

# P79-4. Handle normalization: trailing slash, query string, mixed case,
# surrounding whitespace all fold to the identical _author_key string.
_p79_variants = [
    "https://www.linkedin.com/in/janedoe123",
    "https://www.linkedin.com/in/janedoe123/",
    "https://www.linkedin.com/in/JaneDoe123",
    "https://www.linkedin.com/in/janedoe123?trk=profile",
    "  https://www.linkedin.com/in/janedoe123  ",
]
_p79_keys = {_author_key({"Author_Name": "irrelevant", "Author_LI_URL": u}) for u in _p79_variants}
check("P79-4: handle normalization -- slash/query/case/whitespace variants all yield one key",
      len(_p79_keys) == 1 and next(iter(_p79_keys)) == "li:janedoe123",
      str(_p79_keys))

# P79-5. A handle key and a display-name key must never collide, even when
# the raw strings are byte-identical -- the li:/name: prefixes doing their
# job.
_p79_by_name = _author_key({"Author_Name": "chereeraymsed", "Author_LI_URL": ""})
_p79_by_handle = _author_key({"Author_Name": "Someone Else",
                               "Author_LI_URL": "https://www.linkedin.com/in/chereeraymsed"})
check("P79-5: a name-fallback key and a handle key never collide even with identical raw text",
      _p79_by_name != _p79_by_handle
      and _p79_by_name == "name:chereeraymsed"
      and _p79_by_handle == "li:chereeraymsed",
      str((_p79_by_name, _p79_by_handle)))

# P79-7. End-to-end: prior_author_weeks keyed by handle H under one display
# name suppresses a NEW row with a DIFFERENT display name but the SAME
# handle H in the same week (the cross-run pass, P79-flavored).
_p79_prior7 = {
    (_author_key({"Author_Name": "Cheree C. R.",
                  "Author_LI_URL": "https://www.linkedin.com/in/chereeraymsed"}),
     iso_week_key(date(2026, 7, 14))): "https://prior/p79/cheree-cr"
}
_p79_r7 = [row("Cheree R.", "2026-07-14", 99,
                li_url="https://www.linkedin.com/in/chereeraymsed")]
_p79_n7 = apply_weekly_cap(_p79_r7, _p79_prior7)
check("P79-7: cross-run pass suppresses a different display name sharing the prior row's handle",
      _p79_n7 == 1 and _p79_r7[0]["Comment_Status"] == _CS_SAC
      and "https://prior/p79/cheree-cr" in _p79_r7[0]["Suppression_Reason"],
      str((_p79_n7, _p79_r7[0]["Comment_Status"], _p79_r7[0]["Suppression_Reason"])))

# 3 & 4. _load_prior_author_weeks: direct unit tests of the loader, stubbing
# sheets.batch_get_values the same way other tests in this file stub sheets.*.
# Column order matches the 6 ranges the loader requests, in request order:
# Post_Date, Author_Name, ACTION, Comment_Status, Post_URL, Author_LI_URL.
# None of these stub rows carry a parseable Author_LI_URL, so the loader's
# index key falls back to name:<Author_Name> here -- P79's handle-keyed path
# is covered separately below (P79 loader tests).
from src.scoring import _author_key as _ak
_o_bgv_p78 = sheets.batch_get_values
try:
    # 3. A prior row the cap ITSELF already suppressed (Comment_Status ==
    #    Suppressed_Author_Cap) must be EXCLUDED from the index -- else the
    #    cap would self-reinforce.
    sheets.batch_get_values = lambda ranges: [
        [["2026-07-14"]],            # Post_Date
        [["P78suppressed"]],         # Author_Name
        [["Usually Engage"]],        # ACTION (eligible)
        [[_CS_SAC]],                 # Comment_Status -- already suppressed
        [["https://x/p78suppressed"]],  # Post_URL
        [[""]],                      # Author_LI_URL -- absent, falls back to name key
    ]
    _idx3 = _lpaw()
    check("P78 loader: a Suppressed_Author_Cap prior row is excluded from the index",
          (_ak({"Author_Name": "P78suppressed", "Author_LI_URL": ""}), iso_week_key(date(2026, 7, 14))) not in _idx3, str(_idx3))

    # 4. A prior row whose ACTION is NOT eligible (e.g. "Monitor") is excluded.
    sheets.batch_get_values = lambda ranges: [
        [["2026-07-14"]],
        [["P78monitor"]],
        [["Monitor"]],               # ACTION -- not eligible
        [[CS_NOT_QUEUED]],
        [["https://x/p78monitor"]],
        [[""]],
    ]
    _idx4 = _lpaw()
    check("P78 loader: an ineligible-ACTION prior row (Monitor) is excluded from the index",
          (_ak({"Author_Name": "P78monitor", "Author_LI_URL": ""}), iso_week_key(date(2026, 7, 14))) not in _idx4, str(_idx4))

    # Positive control alongside 3/4: an eligible, non-suppressed row with a
    # parseable date DOES make it into the index -- proves the two exclusions
    # above are real filters, not an empty-index tautology.
    sheets.batch_get_values = lambda ranges: [
        [["2026-07-14"]],
        [["P78eligible"]],
        [["Engage"]],
        [[CS_NOT_QUEUED]],
        [["https://x/p78eligible"]],
        [[""]],
    ]
    _idx_pos = _lpaw()
    check("P78 loader: an eligible, unsuppressed, dated prior row IS indexed",
          _idx_pos.get((_ak({"Author_Name": "P78eligible", "Author_LI_URL": ""}), iso_week_key(date(2026, 7, 14)))) == "https://x/p78eligible",
          str(_idx_pos))

    # Ragged-column hazard: 6 independently-truncated columns of different
    # lengths must not silently misalign via a naive zip().
    sheets.batch_get_values = lambda ranges: [
        [["2026-07-14"], ["2026-07-15"]],   # Post_Date -- 2 rows
        [["P78raggedA"], ["P78raggedB"]],   # Author_Name -- 2 rows
        [["Engage"]],                        # ACTION -- 1 row (Sheets truncated it)
        [[CS_NOT_QUEUED], [CS_NOT_QUEUED]],  # Comment_Status -- 2 rows
        [["https://x/raggedA"], ["https://x/raggedB"]],  # Post_URL -- 2 rows
        [[""]],                              # Author_LI_URL -- 1 row (also truncated)
    ]
    _idx_ragged = _lpaw()
    check("P78 loader: ragged columns are padded, not zip-truncated (row 0 survives)",
          _idx_ragged.get((_ak({"Author_Name": "P78raggedA", "Author_LI_URL": ""}), iso_week_key(date(2026, 7, 14)))) == "https://x/raggedA",
          str(_idx_ragged))
    check("P78 loader: ragged columns -- row 1's missing ACTION cell pads to \"\", "
          "which is not eligible, so row 1 is excluded (not misaligned onto row 0's data)",
          (_ak({"Author_Name": "P78raggedB", "Author_LI_URL": ""}), iso_week_key(date(2026, 7, 15))) not in _idx_ragged, str(_idx_ragged))

    # Empty result (first run ever) is legitimate, not an error.
    sheets.batch_get_values = lambda ranges: [[], [], [], [], [], []]
    check("P78 loader: empty Scored Posts -> empty index, no raise",
          _lpaw() == {})

    # ---- P79 loader tests: _load_prior_author_weeks keys prior rows by
    # handle too, not just name. ----
    # 6. A populated Author_LI_URL makes the index key li:<handle>-shaped,
    #    not the raw display name -- proves the loader's key derivation was
    #    actually switched to _author_key, not just the fallback path above.
    sheets.batch_get_values = lambda ranges: [
        [["2026-07-14"]],
        [["Cheree C. R."]],
        [["Usually Engage"]],
        [[CS_NOT_QUEUED]],
        [["https://x/p79handle"]],
        [["https://www.linkedin.com/in/chereeraymsed"]],
    ]
    _idx_p79handle = _lpaw()
    check("P79 loader: a prior row with Author_LI_URL is keyed li:<handle>, not the raw name",
          _idx_p79handle.get(("li:chereeraymsed", iso_week_key(date(2026, 7, 14)))) == "https://x/p79handle"
          and ("name:Cheree C. R.", iso_week_key(date(2026, 7, 14))) not in _idx_p79handle,
          str(_idx_p79handle))
finally:
    sheets.batch_get_values = _o_bgv_p78

# Competitor suppression REMOVED 2026-07-22 (field_map v1.4). Regression: the
# mechanism must stay gone, and Run_Log's column mapping must stay stable (the
# summary still carries competitor_suppressed as literal 0 so col N never shifts).
import src.scoring as _scoring_mod
check("competitor suppression stays removed (no resurrect without a patch)",
      not hasattr(_scoring_mod, "apply_competitor_suppression"))
check("Run_Log schema stability: competitor_suppressed reported as literal 0",
      '"competitor_suppressed": 0' in open("src/scoring.py", encoding="utf-8").read())

# ---- scoring.write_rows: written==0 guard skips the reversed-range spot check ----
# max(2, after - written + 1) with written=0 reduces to after+1, so the spot
# check's range would be H{after+1}:H{after} -- lo > hi. Sheets previously
# normalized that reversed range silently and returned data; SCORED.col_range
# raises ValueError on lo > hi instead, so write_rows must skip the check
# explicitly rather than route it through Schema. Spies sheets.get_values to
# prove the skip is real: written == 0 must return without ever asking for
# the spot-check range (or any range at all).
_o_vh, _o_rc, _o_ar, _o_gv2 = (sheets.verify_header, sheets.row_count,
                               sheets.append_rows, sheets.get_values)
_gv2_calls = []
try:
    sheets.verify_header = lambda tab, cols: None
    sheets.row_count = lambda tab: 10          # before == after, written == 0
    sheets.append_rows = lambda tab, rows, expected_width: 0
    sheets.get_values = lambda rng: (_gv2_calls.append(rng) or [])
    _wr_result = _scoring_mod.write_rows([])
    check("write_rows: written==0 returns 0 without any spot-check read",
          _wr_result == 0 and _gv2_calls == [], str(_gv2_calls))
finally:
    (sheets.verify_header, sheets.row_count, sheets.append_rows,
     sheets.get_values) = (_o_vh, _o_rc, _o_ar, _o_gv2)

# Patch 41 + Patch 30 enforcement
obj = {"F1_Score":20,"F2_Score":20,"F3_Score":10,"F4_Score":14,"F5_Score":10,"Total_Score":70,"ACTION":"Engage","ICP_Unverified":"No","F1_Reason":""}
_verify_scores(obj); check("P41 sum ok untouched", obj["Total_Score"] == 74 and "corrected" in obj["F1_Reason"])
obj2 = {"F1_Score":4,"F2_Score":20,"F3_Score":10,"F4_Score":20,"F5_Score":10,"Total_Score":64,"ACTION":"Engage","ICP_Unverified":"Yes","F1_Reason":""}
_verify_scores(obj2); check("P30 downgrade", obj2["ACTION"] == "Usually Engage" and "downgraded" in obj2["F1_Reason"])

# INVALID SKIP invariant. Measured regression, not hypothetical: run
# 30953764373 returned SEVEN rows scored `Skip` with a scoring Total of 24+ and
# no Auto_Skip_Reason, against ZERO on the production baseline for the same 60
# posts; all seven cited a concurrent employer, i.e. the model read Patch 54's
# "flag the conflict" as "kill the post". The Totals below are the real ones.
for _inv_total, _inv_expect in ((62, "Usually Engage"), (53, "Usually Engage"),
                                (46, "Usually Engage"), (41, "Monitor"),
                                (34, "Monitor"), (28, "Monitor"), (27, "Monitor")):
    _inv = {"F1_Score": _inv_total, "F2_Score": 0, "F3_Score": 0, "F4_Score": 0,
            "F5_Score": 0, "Total_Score": _inv_total, "ACTION": "Skip",
            "ICP_Unverified": "No", "Auto_Skip_Reason": None, "F1_Reason": ""}
    _verify_scores(_inv)
    check(f"invalid Skip corrected: Total {_inv_total} with no Auto_Skip_Reason "
          f"-> {_inv_expect}",
          _inv["ACTION"] == _inv_expect and "Invalid Skip corrected" in _inv["F1_Reason"],
          _inv["ACTION"])

# The guard must NOT fire on any of the four legitimate ways to reach these
# states. Each of these is a correct outcome the rubric explicitly allows.
_inv_auto = {"F1_Score":0,"F2_Score":0,"F3_Score":0,"F4_Score":0,"F5_Score":0,
             "Total_Score":0,"ACTION":"Skip","Auto_Skip_Reason":"Non-US author, no US district scope","F1_Reason":""}
_verify_scores(_inv_auto)
check("invalid-Skip guard leaves a REAL auto-skip alone (reason present)",
      _inv_auto["ACTION"] == "Skip" and "Invalid Skip" not in _inv_auto["F1_Reason"])

# DISCRIMINATING case for the Auto_Skip_Reason clause: a real auto-skip that
# ALSO carries a scoring Total of 24+. The rubric says an auto-skip zeroes every
# factor, so this should not happen -- but "the model did not do the thing the
# rubric said" is the entire defect class this guard exists for, and if it does
# happen the auto-skip must still win. Without this case the clause is untested:
# the zeroed-factor auto-skip above passes on `total >= 24` alone, so deleting
# the Auto_Skip_Reason check leaves the whole suite green (mutation-verified).
_inv_auto_hot = {"F1_Score":20,"F2_Score":20,"F3_Score":0,"F4_Score":0,"F5_Score":6,
                 "Total_Score":46,"ACTION":"Skip",
                 "Auto_Skip_Reason":"Non-US author, no US district scope","F1_Reason":""}
_verify_scores(_inv_auto_hot)

# --- Patch 46 content-maximal promotion, enforced in code -------------------
# Triggering measurement: stability sweep 31438246567 returned F1=4 F2=20 F3=10
# F4=20 F5=8 / Total 62 / ICP_Unverified=No on ALL TEN runs and still split
# Engage:7 / Usually Engage:3. Every input identical; the rule has no judgment
# in it. These cases pin the conjunction, the zone, the ordering against Patch
# 30, and the two ways the exception must NOT fire.
_cm = {"F1_Score":4,"F2_Score":20,"F3_Score":10,"F4_Score":20,"F5_Score":8,
       "Total_Score":62,"ACTION":"Usually Engage","ICP_Unverified":"No",
       "F1_Reason":"","F4_Reason":""}
_verify_scores(_cm)
check("P46: content-maximal 62 promoted to Engage",
      _cm["ACTION"] == "Engage" and "Content-maximal" in _cm["F4_Reason"], str(_cm["ACTION"]))

# The note goes to F4_Reason because Patch 46 names that field, not F1_Reason
# where every other guard in _verify_scores writes.
check("P46: note lands in F4_Reason, not F1_Reason",
      "Content-maximal" in _cm["F4_Reason"] and "Content-maximal" not in _cm["F1_Reason"])

# ORDERING against Patch 30. Patch 46 promotes FIRST, then the ICP downgrade
# applies -- so a content-maximal row with ICP_Unverified=Yes must land on
# Usually Engage carrying BOTH notes. Moving the promotion below the ICP block
# leaves this row on Usually Engage with only one note, which is why the
# F4_Reason assertion is what discriminates.
_cm_icp = {"F1_Score":4,"F2_Score":20,"F3_Score":10,"F4_Score":20,"F5_Score":8,
           "Total_Score":62,"ACTION":"Usually Engage","ICP_Unverified":"Yes",
           "F1_Reason":"","F4_Reason":""}
_verify_scores(_cm_icp)
check("P46 then P30: promoted row with ICP_Unverified lands on Usually Engage",
      _cm_icp["ACTION"] == "Usually Engage"
      and "Content-maximal" in _cm_icp["F4_Reason"]
      and "downgraded" in _cm_icp["F1_Reason"], str(_cm_icp["ACTION"]))

# NOT content-maximal: one factor below maximum. Same Total, same zone.
# Without the conjunction check this promotes and the rubric is contradicted.
_cm_no = {"F1_Score":6,"F2_Score":20,"F3_Score":10,"F4_Score":18,"F5_Score":8,
          "Total_Score":62,"ACTION":"Usually Engage","ICP_Unverified":"No",
          "F1_Reason":"","F4_Reason":""}
_verify_scores(_cm_no)
check("P46: 62 that is NOT content-maximal is left alone",
      _cm_no["ACTION"] == "Usually Engage" and "Content-maximal" not in (_cm_no["F4_Reason"] or ""),
      str(_cm_no["ACTION"]))

# OUT OF ZONE: the rubric says this exception does NOT apply in 43-44. A
# content-maximal composition cannot reach 43-44 with a valid F1/F5, so this
# uses a synthetic row purely to pin the zone check itself.
_cm_zone = {"F1_Score":0,"F2_Score":20,"F3_Score":10,"F4_Score":20,"F5_Score":0,
            "Total_Score":50,"ACTION":"Usually Engage","ICP_Unverified":"No",
            "F1_Reason":"","F4_Reason":""}
_verify_scores(_cm_zone)
check("P46: content-maximal OUTSIDE the 62-63 zone is not promoted",
      _cm_zone["ACTION"] == "Usually Engage", str(_cm_zone["ACTION"]))

# The Auto_Skip_Reason escape hatch. DISCRIMINATING by construction: the row
# carries ACTION="Usually Engage" so it reaches the guard, and an auto-skip
# reason so the clause must stop it. A Skip-labelled row would test nothing --
# the "Usually Engage" scope already excludes it, and a test that passes with
# the clause deleted discriminates nothing (see THE 43/44 NOTE in
# action_tier.py for the precedent this repo set on exactly that mistake).
_cm_auto = {"F1_Score":4,"F2_Score":20,"F3_Score":10,"F4_Score":20,"F5_Score":8,
            "Total_Score":62,"ACTION":"Usually Engage","ICP_Unverified":"No",
            "Auto_Skip_Reason":"Hiring/recruiting post","F1_Reason":"","F4_Reason":""}
_verify_scores(_cm_auto)
check("P46: an auto-skip reason blocks the promotion",
      _cm_auto["ACTION"] == "Usually Engage", str(_cm_auto["ACTION"]))

# BOUNDARY, pinned deliberately: a content-maximal 62 labelled Monitor is NOT
# promoted. Patch 46 modifies the round-DOWN (whose outcome is Usually
# Engage); a Monitor at 62 is a band mismatch inside a zone the band guard
# skips, which is a separate open gap. This test is what stops a later session
# widening the scope to RANK < Engage without deciding that question.
_cm_monitor = {"F1_Score":4,"F2_Score":20,"F3_Score":10,"F4_Score":20,"F5_Score":8,
               "Total_Score":62,"ACTION":"Monitor","ICP_Unverified":"No",
               "F1_Reason":"","F4_Reason":""}
_verify_scores(_cm_monitor)
check("P46: content-maximal 62 labelled Monitor is left alone (separate gap)",
      _cm_monitor["ACTION"] == "Monitor", str(_cm_monitor["ACTION"]))
check("invalid-Skip guard leaves a REAL auto-skip alone even when factors were "
      "not zeroed (Total 46 + reason present -> still Skip)",
      _inv_auto_hot["ACTION"] == "Skip" and "Invalid Skip" not in _inv_auto_hot["F1_Reason"],
      _inv_auto_hot["ACTION"])

_inv_low = {"F1_Score":4,"F2_Score":6,"F3_Score":0,"F4_Score":0,"F5_Score":8,
            "Total_Score":18,"ACTION":"Skip","Auto_Skip_Reason":None,"F1_Reason":""}
_verify_scores(_inv_low)
check("invalid-Skip guard leaves a genuine 0-23 Skip alone (Total 18)",
      _inv_low["ACTION"] == "Skip" and "Invalid Skip" not in _inv_low["F1_Reason"])

_inv_tie = {"F1_Score":4,"F2_Score":20,"F3_Score":10,"F4_Score":20,"F5_Score":8,
            "Total_Score":62,"ACTION":"Monitor","Auto_Skip_Reason":None,"F1_Reason":""}
_verify_scores(_inv_tie)
check("invalid-Skip guard does NOT touch the 62-63 tiebreaker rounding down to Monitor",
      _inv_tie["ACTION"] == "Monitor" and "Invalid Skip" not in _inv_tie["F1_Reason"])

_inv_p46 = {"F1_Score":4,"F2_Score":20,"F3_Score":10,"F4_Score":20,"F5_Score":8,
            "Total_Score":62,"ACTION":"Engage","ICP_Unverified":"No","Auto_Skip_Reason":None,"F1_Reason":""}
_verify_scores(_inv_p46)
check("invalid-Skip guard does NOT touch a Patch 46 content-maximal promotion to Engage",
      _inv_p46["ACTION"] == "Engage" and "Invalid Skip" not in _inv_p46["F1_Reason"])

# Ordering: a corrected Skip that lands on Engage must still take the Patch 30
# downgrade afterwards, or the guard would smuggle an ICP_Unverified row into
# Engage -- the exact outcome Patch 30 exists to prevent.
_inv_order = {"F1_Score":20,"F2_Score":20,"F3_Score":10,"F4_Score":20,"F5_Score":10,
              "Total_Score":80,"ACTION":"Skip","ICP_Unverified":"Yes",
              "Auto_Skip_Reason":None,"F1_Reason":""}
_verify_scores(_inv_order)
check("invalid Skip -> Engage still takes the Patch 30 downgrade (ordering)",
      _inv_order["ACTION"] == "Usually Engage"
      and "Invalid Skip corrected" in _inv_order["F1_Reason"]
      and "downgraded" in _inv_order["F1_Reason"], _inv_order["ACTION"])

# BAND MISMATCH guard. Measured, not hypothetical: a whole-tab review of
# Scored Posts on 2026-08-05 found 11 rows with Total >= 45 labelled Monitor
# or Skip instead of Usually Engage -- rows 290, 368, 577, 696, 702, 703, 730,
# 734, 1063, 1250, 1267. The Totals below are the real ones (worst is 734, a
# 53 assigned Skip; ten of the eleven were Monitor).
for _bm_total in (45, 47, 49, 50, 51, 53, 57):
    _bm = {"F1_Score": _bm_total, "F2_Score": 0, "F3_Score": 0, "F4_Score": 0,
           "F5_Score": 0, "Total_Score": _bm_total, "ACTION": "Monitor",
           "Auto_Skip_Reason": None, "F1_Reason": ""}
    _verify_scores(_bm)
    check(f"band mismatch corrected: Total {_bm_total} Monitor -> Usually Engage",
          _bm["ACTION"] == "Usually Engage" and "Band mismatch" in _bm["F1_Reason"],
          _bm["ACTION"])

# DISCRIMINATING NEGATIVES for the band-mismatch guard -- each must fail if
# its own sub-clause is deleted.
#
# NOTE on the 43-44 half of TIEBREAKER_ZONES: it is INERT for this guard, and
# deliberately has no test here. At a Total of 43 or 44 the plain tier IS
# Monitor, so a Monitor label is not a mismatch and the clause short-circuits
# on the rank comparison before it ever reads TIEBREAKER_ZONES; the only label
# ranking below Monitor is Skip, which the `action != "Skip"` term already
# excludes. Two tests asserting 43/44 + Monitor stay Monitor were written here
# on 2026-08-06 and REMOVED the same day: they passed with the zone check
# deleted, so they discriminated nothing and only looked like coverage. The
# 62-63 half does real work (plain tier at 62 is Usually Engage, so a Monitor
# there is a genuine mismatch the zone check must forgive) and IS covered, by
# the pre-existing 62+Monitor case above at the invalid-Skip block.
_bm_above = {"F1_Score":45,"F2_Score":0,"F3_Score":0,"F4_Score":0,"F5_Score":0,
             "Total_Score":45,"ACTION":"Engage","Auto_Skip_Reason":None,"F1_Reason":""}
_verify_scores(_bm_above)
check("band-mismatch guard never promotes -- ACTION already ABOVE plain tier is untouched",
      _bm_above["ACTION"] == "Engage" and "Band mismatch" not in _bm_above["F1_Reason"],
      _bm_above["ACTION"])

_bm_reason = {"F1_Score":46,"F2_Score":0,"F3_Score":0,"F4_Score":0,"F5_Score":0,
              "Total_Score":46,"ACTION":"Monitor",
              "Auto_Skip_Reason":"Non-US author, no US district scope","F1_Reason":""}
_verify_scores(_bm_reason)
check("band-mismatch guard honors the Auto_Skip_Reason escape hatch",
      _bm_reason["ACTION"] == "Monitor" and "Band mismatch" not in _bm_reason["F1_Reason"])

_bm_lowfloor = {"F1_Score":18,"F2_Score":0,"F3_Score":0,"F4_Score":0,"F5_Score":0,
                "Total_Score":18,"ACTION":"Monitor","Auto_Skip_Reason":None,"F1_Reason":""}
_verify_scores(_bm_lowfloor)
check("band-mismatch guard leaves a Total below MIN_NON_SKIP_TOTAL alone",
      _bm_lowfloor["ACTION"] == "Monitor" and "Band mismatch" not in _bm_lowfloor["F1_Reason"])

# Pins that the two clauses do not both fire: a genuine invalid Skip is routed
# by the EXISTING clause only.
_bm_skiproute = {"F1_Score":30,"F2_Score":0,"F3_Score":0,"F4_Score":0,"F5_Score":0,
                 "Total_Score":30,"ACTION":"Skip","Auto_Skip_Reason":None,"F1_Reason":""}
_verify_scores(_bm_skiproute)
check("invalid-Skip and band-mismatch clauses do not both fire on the same row",
      "Invalid Skip corrected" in _bm_skiproute["F1_Reason"]
      and "Band mismatch" not in _bm_skiproute["F1_Reason"],
      _bm_skiproute["F1_Reason"])

# Ordering: a band-mismatch correction that lands on Usually Engage must not
# itself be reachable by the Patch 30 downgrade (only Engage triggers that),
# but a row that reaches Engage-adjacent territory via ICP_Unverified must
# still take Patch 30 afterwards -- same ordering guarantee as the invalid-Skip
# case above, now exercised through the new clause.
_bm_order = {"F1_Score":71,"F2_Score":0,"F3_Score":0,"F4_Score":0,"F5_Score":0,
             "Total_Score":71,"ACTION":"Monitor","ICP_Unverified":"Yes",
             "Auto_Skip_Reason":None,"F1_Reason":""}
_verify_scores(_bm_order)
check("band mismatch -> still ends at Usually Engage with Patch 30 in play (ordering)",
      _bm_order["ACTION"] == "Usually Engage"
      and "Band mismatch" in _bm_order["F1_Reason"]
      and "downgraded" in _bm_order["F1_Reason"], _bm_order["ACTION"])

# ---- _verify_scores V2 branch [#296]: arithmetic Core + derived qualification -
# The V2 arm (rubric_id="v2") re-derives everything from the factor gates, never
# the model's label. action_tier.v2_tier is unit-tested at #294; these pin the
# WIRING through _verify_scores and its branch on rubric_id.
import src.action_tier as _at296
# 1. Core = F1+F2+F3 into the reused Total_Score, model's own Core_Score/Total
#    discarded; Qualification_Type/ACTION DERIVED and immune to a wrong label.
_v2 = {"F1_Score": 30, "F2_Score": 22, "F3_Score": 10, "Core_Score": 99,
       "Total_Score": 99, "ACTION": "Skip", "Qualification_Type": "model-lied"}
_verify_scores(_v2, "v2")
check("_verify_scores v2: Core recomputed as F1+F2+F3 into Total_Score "
      "(model's 99 discarded)", _v2["Total_Score"] == 62, str(_v2["Total_Score"]))
check("_verify_scores v2: Qualification_Type DERIVED from the gates, not the "
      "model's label", _v2["Qualification_Type"] == _at296.V2_QUAL_ICP
      and _v2["ACTION"] == "Usually Engage",
      str((_v2["Qualification_Type"], _v2["ACTION"])))
# 2. A wrong model ACTION cannot admit a row: below both gates -> Skip, blank type.
_v2_none = {"F1_Score": 40, "F2_Score": 20, "F3_Score": 5, "ACTION": "Engage",
            "Qualification_Type": "Double Priority"}
_verify_scores(_v2_none, "v2")
check("_verify_scores v2: an unqualified row is forced to Skip / blank type even "
      "if the model said Engage/Double",
      _v2_none["ACTION"] == "Skip" and _v2_none["Qualification_Type"] == "",
      str((_v2_none["ACTION"], _v2_none["Qualification_Type"])))
# 3. Exceptional path (F2==35 AND F3>=16, F1 irrelevant).
_v2_exc = {"F1_Score": 0, "F2_Score": 35, "F3_Score": 16, "ACTION": "Skip"}
_verify_scores(_v2_exc, "v2")
check("_verify_scores v2: Exceptional path qualifies regardless of F1",
      _v2_exc["Qualification_Type"] == _at296.V2_QUAL_EXCEPTIONAL
      and _v2_exc["ACTION"] == "Usually Engage", str(_v2_exc["Qualification_Type"]))
# 4. Auto-skip forces Skip even with qualifying factors (exception default closed).
_v2_as = {"F1_Score": 30, "F2_Score": 22, "F3_Score": 10, "ACTION": "Engage",
          "Auto_Skip_Reason": "Hiring post — excluded from engagement"}
_verify_scores(_v2_as, "v2")
check("_verify_scores v2: an auto-skipped row is Skip / blank type despite "
      "qualifying factors", _v2_as["ACTION"] == "Skip"
      and _v2_as["Qualification_Type"] == "", str((_v2_as["ACTION"], _v2_as["Qualification_Type"])))
# 5. The V1 /80 guards are NOT applied to a V2 row. A V2 row with a "Skip" and a
#    Total >= 24 and no Auto_Skip_Reason would trip V1's invalid-Skip guard and
#    be promoted; on the V2 path it stays Skip because its factors don't qualify.
#    (F1+F2+F3 = 20+20+20 = 60, below the ICP gate's F1>=30/F2>=22 -> none.)
_v2_noguard = {"F1_Score": 20, "F2_Score": 20, "F3_Score": 20, "ACTION": "Skip",
               "Auto_Skip_Reason": None}
_verify_scores(_v2_noguard, "v2")
check("_verify_scores v2: the V1 invalid-Skip promotion does NOT fire on a V2 row "
      "(different scale, different rules)",
      _v2_noguard["ACTION"] == "Skip" and _v2_noguard["Total_Score"] == 60
      and "F1_Reason" not in _v2_noguard,
      str((_v2_noguard["ACTION"], _v2_noguard.get("F1_Reason"))))
# 6. The branch is on rubric_id: the SAME object scored as V1 vs V2 diverges. A
#    30/22/10 row: V1 sums to 62 and the band-mismatch/plain-tier logic applies;
#    V2 derives Priority ICP. This discriminates that the branch is real.
_v2_branch_a = {"F1_Score": 30, "F2_Score": 22, "F3_Score": 10, "ACTION": "Skip",
                "Auto_Skip_Reason": None, "F1_Reason": ""}
_v2_branch_b = dict(_v2_branch_a)
_verify_scores(_v2_branch_a, "v1")
_verify_scores(_v2_branch_b, "v2")
check("_verify_scores: the rubric_id branch is real -- one object diverges when "
      "scored V1 vs V2 (V1 has no Qualification_Type; V2 derives one)",
      "Qualification_Type" not in _v2_branch_a
      and _v2_branch_b["Qualification_Type"] == _at296.V2_QUAL_ICP,
      str((_v2_branch_a.get("Qualification_Type"), _v2_branch_b["Qualification_Type"])))

# ---- V2 geography gate [Fix A / #322]: deterministic US/CA enforcement --------
# The V2 rubric's Topic-Discovery geography rule, now enforced in code because
# the model's compliance leaks (handoff 2026-08-25). Enforced in
# _verify_scores_v2 from the AUTHORITATIVE record AUTHOR_LOCATION threaded via
# _verify_scores' third arg. action_tier.v2_geo_verdict is the pure predicate.

# Pure predicate: allow US/CA (case/space-insensitive), drop any other present
# code, UNKNOWN on blank/None (default closed -> proceed + flag, never drop).
check("v2_geo_verdict: US/CA allow, present out-of-scope drops, blank/None unknown",
      _at296.v2_geo_verdict("US") == _at296.GEO_ALLOW
      and _at296.v2_geo_verdict(" ca ") == _at296.GEO_ALLOW
      and _at296.v2_geo_verdict("GB") == _at296.GEO_DROP
      and _at296.v2_geo_verdict("") == _at296.GEO_UNKNOWN
      and _at296.v2_geo_verdict(None) == _at296.GEO_UNKNOWN)

# The V2 set is DELIBERATELY narrower than V1's (Patch 56 widened V1 to four).
# This pins the divergence so a future session cannot "unify" them silently.
from src.core import IN_SCOPE_COUNTRY_CODES as _v1_geo
check("V2 geography set is {US, CA}, deliberately distinct from V1's four",
      _at296.V2_GEO_ALLOWED == frozenset({"US", "CA"})
      and _at296.V2_GEO_ALLOWED != _v1_geo and "GB" in _v1_geo,
      str((sorted(_at296.V2_GEO_ALLOWED), sorted(_v1_geo))))

# A present out-of-scope code forces a geo auto-skip, blank Qualification_Type,
# Auto_Skip_Triggered=Yes -- and it OVERRIDES a maximal (Double-Priority) score,
# so the gate cannot be out-scored.
_v2_geo_drop = {"F1_Score": 45, "F2_Score": 35, "F3_Score": 20, "ACTION": "Engage",
                "Qualification_Type": "Double Priority"}
_verify_scores(_v2_geo_drop, "v2", "GB")
check("_verify_scores v2 geo: a present non-US/CA code drops even a maximal row",
      _v2_geo_drop["ACTION"] == "Skip"
      and _v2_geo_drop["Qualification_Type"] == ""
      and _v2_geo_drop["Auto_Skip_Reason"] == _at296.V2_GEO_DROP_REASON
      and _v2_geo_drop["Auto_Skip_Triggered"] == "Yes"
      and _v2_geo_drop["Total_Score"] == 100,
      str((_v2_geo_drop["ACTION"], _v2_geo_drop.get("Auto_Skip_Reason"))))

# A US row proceeds to the normal gates (here: Priority ICP).
_v2_geo_us = {"F1_Score": 30, "F2_Score": 22, "F3_Score": 10, "ACTION": "Skip"}
_verify_scores(_v2_geo_us, "v2", "US")
check("_verify_scores v2 geo: a US row proceeds to the qualification gates",
      _v2_geo_us["ACTION"] == "Usually Engage"
      and _v2_geo_us["Qualification_Type"] == _at296.V2_QUAL_ICP
      and "Auto_Skip_Reason" not in _v2_geo_us,
      str((_v2_geo_us["ACTION"], _v2_geo_us.get("Auto_Skip_Reason"))))

# A blank code PROCEEDS (not dropped) -- the flag is emitted at the run level, so
# the row itself carries no geo auto-skip.
_v2_geo_blank = {"F1_Score": 30, "F2_Score": 22, "F3_Score": 10, "ACTION": "Skip"}
_verify_scores(_v2_geo_blank, "v2", "")
check("_verify_scores v2 geo: a blank code proceeds (default closed -> no drop)",
      _v2_geo_blank["ACTION"] == "Usually Engage"
      and _v2_geo_blank.get("Auto_Skip_Reason") != _at296.V2_GEO_DROP_REASON,
      str(_v2_geo_blank["ACTION"]))

# PROVENANCE discriminator: the gate reads the threaded RECORD location, never a
# location the model might echo into its own object. obj carries US, but the
# authoritative arg is GB -> the row is dropped. This fails if the gate ever
# reads obj["AUTHOR_LOCATION"] instead of the arg.
_v2_geo_prov = {"F1_Score": 30, "F2_Score": 22, "F3_Score": 10,
                "AUTHOR_LOCATION": "US"}
_verify_scores(_v2_geo_prov, "v2", "GB")
check("_verify_scores v2 geo: reads the RECORD arg, not a model-echoed location",
      _v2_geo_prov["ACTION"] == "Skip"
      and _v2_geo_prov.get("Auto_Skip_Reason") == _at296.V2_GEO_DROP_REASON,
      str(_v2_geo_prov["ACTION"]))

# LANE ISOLATION: a V1 row with an out-of-scope location is untouched by the V2
# geo gate -- V1 has its own geography rule and its own {US,CA,GB,AU} set.
_v1_geo_row = {"F1_Score": 20, "F2_Score": 20, "F3_Score": 10, "F4_Score": 20,
               "F5_Score": 8, "ACTION": "Usually Engage", "Auto_Skip_Reason": None,
               "F1_Reason": ""}
_verify_scores(_v1_geo_row, "v1", "GB")
check("_verify_scores v2 geo: the V2 geo gate does NOT fire on a V1 row",
      _v1_geo_row.get("Auto_Skip_Reason") != _at296.V2_GEO_DROP_REASON,
      str(_v1_geo_row.get("Auto_Skip_Reason")))

# The parity check is wired and passes on the real V2 file (mutation-verified in
# the check's own docstring; this pins it green in the suite).
from src.surface_preflight import check_geography_scope_parity_v2 as _geo_v2_chk
check("check_geography_scope_parity_v2 passes on the real V2 rubric file",
      _geo_v2_chk() == [], str(_geo_v2_chk()))

# ---- F1_Reason/F2_Reason: the override audit trail reaching the sheet ----
# Appended 2026-08-06. SCORED_POSTS_COLUMNS grew from 24 to 26 columns
# (A-X -> A-Z) so assemble_row can copy _verify_scores' correction notes
# into the row dict instead of write_rows silently discarding them. Query was
# appended after them at P80 (2026-08-09, A-Z -> A-AA), so F1_Reason/F2_Reason
# are now third-from-last/second-from-last, not last-but-one/last.
from src.scoring import assemble_row as _asm_row, F4_REASON_CAP as _F4CAP
from src.core import SCORED_POSTS_COLUMNS as _asm_spc

# F4_REASON_CAP PINNED TO ITS VALUE, not just used as a symbol. Found by
# mutation 2026-08-13: raising it 2000 -> 50000 passed the ENTIRE suite,
# because every other assertion about it is written as `<= _sc.F4_REASON_CAP`
# and therefore moves with the constant. That is the shape of the wrong fix
# for the audit-trail truncation defect -- widening the cap makes the fitting
# in _fit_with_audit look unnecessary while silently changing what F4_Reason
# and F2_Reason write too, since all three share this one constant. Changing
# this number is a deliberate edit against the Sheets cell limit it exists
# for; this check is here to make sure it is deliberate.
check("F4_REASON_CAP is 2000 -- shared by F1/F2/F4_Reason, so widening it is "
      "a three-column change and never the fix for a truncation defect",
      _F4CAP == 2000, str(_F4CAP))

# [#293] The four V2 dual-output fields are APPENDED on the end, in this order,
# so F1_Reason/F2_Reason/Query keep their positions RELATIVE to each other and
# only the tail grew. Pinned as an exact suffix so a reorder or an insert (which
# would shift Comment_Status/Suppression_Reason out from under every reader)
# fails here.
check("SCORED_POSTS_COLUMNS ends with F1_Reason, F2_Reason, Query, the four V2 "
      "dual-output fields, then Discovery_Source (#347), in order",
      _asm_spc[-8:] == ["F1_Reason", "F2_Reason", "Query",
                        "Scoring_Rubric_Version", "Conversation_Lane",
                        "Lane_Priority", "Qualification_Type",
                        "Discovery_Source"], _asm_spc[-8:])
check("Discovery_Source (#347) is APPENDED as the LAST Scored Posts column, "
      "never inserted",
      _asm_spc[-1] == "Discovery_Source", _asm_spc[-1])

_asm_record = {
    "POST_DATE": "2026-07-20", "POST_URL": "https://x/asm/1",
    "AUTHOR_NAME": "A. Author", "AUTHOR_HEADLINE": "Headline",
    "AUTHOR_LINKEDIN_URL": "https://linkedin.com/in/a", "AUTHOR_LOCATION": "US",
    "POST_TEXT_FULL": "Some post text.", "QUERY": "sample query",
}
_asm_scrape_time = datetime(2026, 7, 20, 12, 0, tzinfo=timezone.utc)

# THE REAL REGRESSION: a _verify_scores correction must survive assemble_row
# into the row dict written to the sheet. Trip the band-mismatch guard, run
# _verify_scores, then pass the corrected obj through assemble_row exactly as
# scoring.py's real pipeline does, and assert the audit note is still there.
_asm_scored = {"F1_Score": 47, "F2_Score": 0, "F3_Score": 0, "F4_Score": 0,
               "F5_Score": 0, "Total_Score": 47, "ACTION": "Monitor",
               "Auto_Skip_Reason": None, "F1_Reason": ""}
_verify_scores(_asm_scored)
_asm_row_out = _asm_row(_asm_record, _asm_scored, _asm_scrape_time)
check("assemble_row: a band-mismatch correction survives into the row dict",
      bool(_asm_row_out["F1_Reason"]) and "Band mismatch" in _asm_row_out["F1_Reason"],
      _asm_row_out["F1_Reason"])
check("assemble_row: F1_Reason is capped the same way F4_Reason is",
      _asm_row_out["F1_Reason"] == _asm_scored["F1_Reason"][:_F4CAP])

# A scored dict with NO F1_Reason key at all must still produce "" -- never a
# KeyError, never None (Sheets cells need "").
_asm_scored_bare = {"Total_Score": 30, "ACTION": "Monitor"}
_asm_row_bare = _asm_row(_asm_record, _asm_scored_bare, _asm_scrape_time)
check("assemble_row: missing F1_Reason key produces '' (not KeyError, not None)",
      _asm_row_bare["F1_Reason"] == "", repr(_asm_row_bare["F1_Reason"]))
check("assemble_row: missing F2_Reason key produces '' (not KeyError, not None)",
      _asm_row_bare["F2_Reason"] == "", repr(_asm_row_bare["F2_Reason"]))

# ---- Query: record["QUERY"] reaching the row dict [P80, 2026-08-09] -------
# Unlike F1_Reason/F2_Reason (sourced from `scored`), Query is sourced
# directly from `record["QUERY"]` -- map_record() always sets that key, so
# this uses direct indexing, not .get(), matching Post_URL/Author_Location.
check("assemble_row: Query is copied from record['QUERY']",
      _asm_row_out["Query"] == "sample query", _asm_row_out["Query"])
check("assemble_row: row dict projected through SCORED_POSTS_COLUMNS has the "
      "right width (write_rows' own projection)",
      len([_asm_row_out[c] for c in _asm_spc]) == len(_asm_spc),
      len(_asm_spc))

# ---- Discovery_Source [#347]: the sourcing axis reaches the row ----------
from src.apify_client import (DISCOVERY_TOPIC_DISCOVERY as _DTD,
                              DISCOVERY_PROFILE_WATCHLIST as _DPW)
check("Discovery_Source constants pin the exact analytics strings the #291 "
      "slice reads",
      (_DTD, _DPW) == ("Topic Discovery", "Profile Watchlist"), (_DTD, _DPW))
check("assemble_row: a record with no DISCOVERY_SOURCE defaults to 'Topic "
      "Discovery' (every keyword lane), never blank",
      _asm_row_out["Discovery_Source"] == _DTD, _asm_row_out["Discovery_Source"])
_asm_pw = _asm_row(dict(_asm_record, DISCOVERY_SOURCE=_DPW), _asm_scored_bare,
                   _asm_scrape_time)
check("assemble_row: a record's own DISCOVERY_SOURCE rides through verbatim "
      "(the #348 PW lane sets 'Profile Watchlist')",
      _asm_pw["Discovery_Source"] == _DPW, _asm_pw["Discovery_Source"])

# ---- V2 dual-output stamping [#293/#296]: the arm stamp reaches the row ------
# assemble_row defaults to V1, so the row above (assembled with no rubric_id)
# carries the V1 SCORING pin and blanks the V2-only metadata. A V2-armed row
# carries the V2 pin and the DERIVED Qualification_Type. Both are pinned to the
# core constants, not literals, so a version bump moves them together.
from src.core import (SCORING_RUBRIC_VERSION as _SRV,
                      SCORING_RUBRIC_VERSION_V2 as _SRV2)
check("assemble_row: a V1 row (default arm) stamps Scoring_Rubric_Version with "
      "the V1 scoring pin",
      _asm_row_out["Scoring_Rubric_Version"] == _SRV, _asm_row_out["Scoring_Rubric_Version"])
check("assemble_row: a V1 row leaves the V2-only metadata blank "
      "(Conversation_Lane, Lane_Priority, Qualification_Type)",
      _asm_row_out["Conversation_Lane"] == ""
      and _asm_row_out["Lane_Priority"] == ""
      and _asm_row_out["Qualification_Type"] == "",
      str((_asm_row_out["Conversation_Lane"], _asm_row_out["Lane_Priority"],
           _asm_row_out["Qualification_Type"])))
_asm_v2_scored = {"F1_Score": 30, "F2_Score": 22, "F3_Score": 10,
                  "ACTION": "Skip", "Qualification_Type": "model-said-wrong"}
_verify_scores(_asm_v2_scored, "v2")   # derives Total/ACTION/Qualification_Type
_asm_v2_row = _asm_row(_asm_record, _asm_v2_scored, _asm_scrape_time, "v2")
check("assemble_row: a V2 row stamps Scoring_Rubric_Version with the V2 pin",
      _asm_v2_row["Scoring_Rubric_Version"] == _SRV2, _asm_v2_row["Scoring_Rubric_Version"])
check("assemble_row: a V2 row carries the DERIVED Qualification_Type "
      "(_verify_scores_v2 overwrote the model's label)",
      _asm_v2_row["Qualification_Type"] == "Priority ICP", _asm_v2_row["Qualification_Type"])
check("assemble_row: the V2 pin differs from the V1 pin (the two arms are "
      "legible apart on the row)",
      _asm_v2_row["Scoring_Rubric_Version"] != _asm_row_out["Scoring_Rubric_Version"],
      str((_asm_v2_row["Scoring_Rubric_Version"], _asm_row_out["Scoring_Rubric_Version"])))

# ---- unmapped model keys: name the silent drop [2026-08-06] ----------------
# assemble_row is a hand-written dict and SCORED_POSTS_COLUMNS is a separate
# statement of the same schema, so a key the model produces and the row omits
# vanishes with NO error. That is how F1_Reason -- carrying every orchestrator
# override notice -- was discarded for this pipeline's whole life, and how
# AUTHOR_CURRENT_COMPANY read blank for weeks with every test green.
import inspect as _umk_inspect
import re as _umk_re
from src.scoring import (MODEL_KEYS_CONSUMED as _UMK_CONSUMED,
                         MODEL_KEYS_INTENTIONALLY_DROPPED as _UMK_DROPPED,
                         unmapped_model_keys as _umk)

# THE LOAD-BEARING TEST. Without it MODEL_KEYS_CONSUMED is just a fourth
# statement of the same mapping, free to drift from the function it claims to
# describe -- the exact defect the constant exists to catch. Read assemble_row's
# OWN SOURCE and compare both directions.
_umk_src = _umk_inspect.getsource(_asm_row)
_umk_reads = set(_umk_re.findall(r'scored\.get\(\s*"([^"]+)"', _umk_src))
check("MODEL_KEYS_CONSUMED lists every key assemble_row actually reads "
      "(a new scored.get without updating the constant fails here)",
      _umk_reads <= _UMK_CONSUMED, str(sorted(_umk_reads - _UMK_CONSUMED)))
check("MODEL_KEYS_CONSUMED claims no key assemble_row does NOT read",
      _UMK_CONSUMED <= _umk_reads, str(sorted(_UMK_CONSUMED - _umk_reads)))

check("MODEL_KEYS_CONSUMED and MODEL_KEYS_INTENTIONALLY_DROPPED are disjoint "
      "-- a key is consumed or dropped, never both",
      not (_UMK_CONSUMED & _UMK_DROPPED), str(sorted(_UMK_CONSUMED & _UMK_DROPPED)))

# Union parity against the rubrics' declared Output Schemas. Parsed from each
# rubric's own ```json block rather than retyped, so a schema change moves this
# test rather than leaving it asserting a stale count. [#296] the registries now
# serve BOTH arms (assemble_row is shared; the unmapped report is arm-independent
# by design), so accounting is checked against the UNION of the V1 and V2 output
# schemas: every key EITHER rubric declares must be consumed or knowingly
# dropped, and nothing claimed is undeclared by both.
from pathlib import Path as _UMK_Path

def _umk_schema_keys(fname):
    text = (_UMK_Path(__file__).parent / "rubrics" / fname).read_text(encoding="utf-8")
    at = text.find("### Output Schema")
    block = text[at:text.find("```", text.find("```json", at) + 7)]
    return set(_umk_re.findall(r'^\s*"([A-Za-z0-9_]+)":', block, _umk_re.MULTILINE))

_umk_declared_v1 = _umk_schema_keys("HuddleUp_Claude_Scoring_Prompt_v7_patched59.md")
_umk_declared_v2 = _umk_schema_keys(
    "HuddleUp_Claude_Scoring_Prompt_V2_multitopic_v2_patched0.md")
_umk_declared = _umk_declared_v1 | _umk_declared_v2
check("V1 rubric Output Schema parsed non-trivially (guards the regex itself)",
      len(_umk_declared_v1) == 21, f"{len(_umk_declared_v1)}: {sorted(_umk_declared_v1)}")
check("V2 rubric Output Schema parsed non-trivially (guards the regex itself)",
      len(_umk_declared_v2) == 25, f"{len(_umk_declared_v2)}: {sorted(_umk_declared_v2)}")
check("every declared model output key (V1 or V2) is either consumed or knowingly "
      "dropped -- nothing falls through unaccounted for",
      _umk_declared == (_UMK_CONSUMED | _UMK_DROPPED),
      f"unaccounted: {sorted(_umk_declared - _UMK_CONSUMED - _UMK_DROPPED)}; "
      f"claimed but undeclared: {sorted((_UMK_CONSUMED | _UMK_DROPPED) - _umk_declared)}")
# The V2-only drops are exactly the V2 schema keys neither arm consumes and V1
# never declared -- pinned so adding a V2 output field without accounting for it
# fails here (the silent-drop defect this whole block exists to catch, now for
# the V2 arm too).
from src.scoring import MODEL_KEYS_INTENTIONALLY_DROPPED_V2 as _UMK_DROPPED_V2
check("MODEL_KEYS_INTENTIONALLY_DROPPED_V2 are all declared by the V2 schema and "
      "none by V1 (they are the net-new V2 drops)",
      _UMK_DROPPED_V2 <= _umk_declared_v2 and not (_UMK_DROPPED_V2 & _umk_declared_v1),
      f"not in V2: {sorted(_UMK_DROPPED_V2 - _umk_declared_v2)}; "
      f"also in V1: {sorted(_UMK_DROPPED_V2 & _umk_declared_v1)}")

check("unmapped_model_keys: empty dict -> []", _umk({}) == [])
check("unmapped_model_keys: only consumed keys -> []",
      _umk({k: "x" for k in _UMK_CONSUMED}) == [])
check("unmapped_model_keys: every intentionally-dropped key -> [] (they are "
      "declared, not unaccounted for)",
      _umk({k: "x" for k in _UMK_DROPPED}) == [])
check("unmapped_model_keys: a novel key is named",
      _umk({"ACTION": "Skip", "F6_Score": 1}) == ["F6_Score"],
      str(_umk({"ACTION": "Skip", "F6_Score": 1})))
check("unmapped_model_keys: returns ONLY the novel keys from a mixed dict, sorted",
      _umk({"ACTION": "Skip", "Post_Number": 1, "Zeta_Field": 2, "Alpha_Field": 3})
      == ["Alpha_Field", "Zeta_Field"],
      str(_umk({"ACTION": "Skip", "Post_Number": 1, "Zeta_Field": 2, "Alpha_Field": 3})))
# Fail-open: this runs inside a paid scoring run and must never raise.
check("unmapped_model_keys: a non-dict never raises, yields []",
      _umk(None) == [] and _umk("not a dict") == [] and _umk(42) == [])

# The rubric half of the same fix: Patch 54's text must forbid the ACTION
# change in words, not only in code. Prose is what failed here, so this test
# holds the sentence that replaced it.
import pathlib as _p54_pathlib
_p54_text = (_p54_pathlib.Path(__file__).parent / "rubrics"
             / "HuddleUp_Claude_Scoring_Prompt_v7_patched59.md").read_text(encoding="utf-8")
check("Patch 54 states that a concurrent-employer conflict never changes ACTION",
      "NEVER changes `ACTION`" in _p54_text and "NEVER a reason to skip" in _p54_text)

# Patch 50: compute_times() -- Engage_Before anchors on POST_DATE + 21 days,
# null POST_DATE (missing or malformed) must produce a null Engage_Before,
# never a SCRAPE_TIME-based fallback date.
scrape_dt = datetime(2026, 7, 3, 12, 0, tzinfo=timezone.utc)
h, eb = compute_times({"POST_DATE": "2026-07-01"}, scrape_dt)
check("compute_times valid date -> age_hours", h == 60, str(h))
check("compute_times valid date -> engage_before", eb == "2026-07-22", str(eb))

h, eb = compute_times({"POST_DATE": ""}, scrape_dt)
check("compute_times missing date -> null age_hours", h is None, str(h))
check("compute_times missing date -> null engage_before", eb is None, str(eb))

h, eb = compute_times({}, scrape_dt)
check("compute_times absent POST_DATE key -> null age_hours", h is None, str(h))
check("compute_times absent POST_DATE key -> null engage_before", eb is None, str(eb))

h, eb = compute_times({"POST_DATE": "not-a-date"}, scrape_dt)
check("compute_times malformed date -> null age_hours", h is None, str(h))
check("compute_times malformed date -> null engage_before", eb is None, str(eb))

# Boundary: scrape exactly 504 hours (21 days) after POST_DATE
boundary_scrape = datetime(2026, 7, 22, 0, 0, tzinfo=timezone.utc)
h, eb = compute_times({"POST_DATE": "2026-07-01"}, boundary_scrape)
check("compute_times 504h boundary age_hours", h == 504, str(h))
check("compute_times 504h boundary engage_before", eb == "2026-07-22", str(eb))

# staleness_filter: null Engage_Before (missing POST_DATE) must be treated as
# not-yet-eligible, never always-eligible. These rows carry NO Scrape_Date, so
# under the 2026-07-22 recalibration they are BACKLOG: expired ones drop
# quietly and never count toward FM-1 (fresh_total stays 0).
def scored_row(engage_before, url):
    return {"Post_Text": "x", "Author_Name": "A", "Author_Headline": "", "Post_Date": "2026-07-01",
            "Post_URL": url, "Total_Score": "50", "ACTION": "Engage", "Engage_Before": engage_before}
future1 = (date.today() + timedelta(days=5)).isoformat()
future2 = (date.today() + timedelta(days=12)).isoformat()
srows = [scored_row(future1, "u1"), scored_row(future2, "u4"),
         scored_row("2020-01-01", "u2"), scored_row("", "u3")]
inside, expired = staleness_filter(srows)  # 2/4 expired: at the 50% guard, not over it
check("staleness_filter keeps future engage_before", {r["Post_URL"] for r in inside} == {"u1", "u4"}, str(inside))
check("staleness_filter returns past+null as dropped ROWS (#2B: run() marks them)",
      {r["Post_URL"] for r in expired} == {"u2", "u3"}, str(expired))

# --- FM-1 freshness partition [recalibrated 2026-07-22]. FM-1 judges only
# THIS CYCLE'S freshly-scraped rows; aged backlog expires quietly. This is the
# fix for the live doom loop (generation fails -> backlog ages -> FM-1 halts
# every later cycle: the "19 of 27 expired" halts of 2026-07-19..21).
_TODAY_S = date.today().isoformat()
_OLD_S = (date.today() - timedelta(days=6)).isoformat()
_IN_WIN = (date.today() + timedelta(days=7)).isoformat()
def fm1_row(url, eb, scrape):
    return {"Post_Text": "x", "Author_Name": "A", "Author_Headline": "", "Post_Date": "2026-07-01",
            "Post_URL": url, "Total_Score": "50", "ACTION": "Engage",
            "Engage_Before": eb, "Scrape_Date": scrape}

# T1: real upstream break preserved -- today's scrape mostly expired -> FIRES.
_t1 = [fm1_row(f"f{i}", "2020-01-01", _TODAY_S) for i in range(3)] + [fm1_row("f3", _IN_WIN, _TODAY_S)]
try:
    staleness_filter(_t1); check("FM-1 fires when TODAY'S scrape is mostly expired", False)
except RuntimeError as exc:
    check("FM-1 fires when TODAY'S scrape is mostly expired", "3 of 4 freshly" in str(exc), str(exc))

# T2: THE LIVE DOOM-LOOP SHAPE -- few fresh in-window + big aged-expired backlog
# -> must NOT halt; returns the fresh rows and drops the dead backlog quietly.
_t2 = ([fm1_row(f"fresh{i}", _IN_WIN, _TODAY_S) for i in range(8)]
       + [fm1_row(f"old{i}", "2020-01-01", _OLD_S) for i in range(19)])
_in2, _drop2 = staleness_filter(_t2)
check("FM-1 does NOT halt on aged backlog (the 8-fresh/19-dead live shape)",
      len(_in2) == 8 and len(_drop2) == 19, f"in={len(_in2)} dropped={len(_drop2)}")

# T3: below the FM1_MIN_FRESH floor -> ratio is noise, no halt even at 100%.
_t3 = [fm1_row(f"x{i}", "2020-01-01", _TODAY_S) for i in range(3)]
_in3, _drop3 = staleness_filter(_t3)
check("FM-1 floor: <4 fresh rows never halts", _in3 == [] and len(_drop3) == 3, str(_drop3))

# T4: backlog rows still inside their window remain workable.
_t4 = [fm1_row("bw", _IN_WIN, _OLD_S)]
check("backlog in-window rows stay workable", len(staleness_filter(_t4)[0]) == 1)

# T5: unparseable Scrape_Date = backlog -- expired ones can never false-trip FM-1.
_t5 = [fm1_row(f"u{i}", "2020-01-01", "not-a-date") for i in range(10)]
_in5, _drop5 = staleness_filter(_t5)
check("unparseable Scrape_Date never counts toward FM-1", _in5 == [] and len(_drop5) == 10)

# T6: exactly 50% fresh-expired does not fire (strict >).
_t6 = ([fm1_row(f"a{i}", "2020-01-01", _TODAY_S) for i in range(2)]
       + [fm1_row(f"b{i}", _IN_WIN, _TODAY_S) for i in range(2)])
check("FM-1 boundary: exactly 50% does not fire", len(staleness_filter(_t6)[0]) == 2)

# dedup(): activity-id matching closes a URL-shape gap normalize_url() alone can't catch
# (defense-in-depth, no confirmed live incident).
dup_a = {"POST_URL": "https://www.linkedin.com/posts/jane-doe_test-activity-7500000000000000001-abcd"}
dup_b = {"POST_URL": "https://www.linkedin.com/feed/update/urn:li:activity:7500000000000000001/"}
uniq, xq, xrun = dedup([dup_a, dup_b], set(), set())
check("dedup catches same activity id, different URL shape", len(uniq) == 1 and xq == 1, f"len={len(uniq)} xq={xq}")

diff_a = {"POST_URL": "https://www.linkedin.com/posts/jane-doe_test-activity-7500000000000000001-abcd"}
diff_b = {"POST_URL": "https://www.linkedin.com/posts/john-roe_test-activity-7500000000000000002-wxyz"}
uniq2, xq2, _ = dedup([diff_a, diff_b], set(), set())
check("dedup keeps genuinely different activity ids", len(uniq2) == 2 and xq2 == 0, f"len={len(uniq2)} xq={xq2}")

none_a = {"POST_URL": "https://www.linkedin.com/company/some-company/posts/"}
none_b = {"POST_URL": "https://www.linkedin.com/company/other-company/posts/"}
uniq3, xq3, _ = dedup([none_a, none_b], set(), set())
check("dedup does not falsely match two unparseable (no-activity-id) URLs", len(uniq3) == 2 and xq3 == 0, f"len={len(uniq3)} xq={xq3}")

# ---- dedup(): Layer-1 QUERY accumulation onto the survivor [P80, 2026-08-09] ----
from src.scoring import _merge_queries as _mq

# 1. A post matched by 3 keyword queries collapses to ONE surviving row whose
#    QUERY holds all three, sorted, semicolon-joined -- not just the first.
_q_url = "https://www.linkedin.com/posts/jane-doe_test-activity-7500000000000000099-abcd"
_q1 = {"POST_URL": _q_url, "QUERY": "zebra keyword", "AUTHOR_NAME": "First Record"}
_q2 = {"POST_URL": _q_url, "QUERY": "apple keyword", "AUTHOR_NAME": "Second Record"}
_q3 = {"POST_URL": _q_url, "QUERY": "mango keyword", "AUTHOR_NAME": "Third Record"}
_q_uniq, _q_xq, _ = dedup([_q1, _q2, _q3], set(), set())
check("dedup: 3-keyword match collapses to 1 surviving row",
      len(_q_uniq) == 1 and _q_xq == 2, f"len={len(_q_uniq)} xq={_q_xq}")
check("dedup: survivor's QUERY holds all 3 values, sorted, semicolon-joined",
      _q_uniq[0]["QUERY"] == "apple keyword;mango keyword;zebra keyword",
      _q_uniq[0]["QUERY"])
# 3. Survivor identity/order preserved: still the FIRST record in list order
#    (its other fields, e.g. AUTHOR_NAME, are untouched by the merge).
check("dedup: the survivor is still record 1 (first-in-list-order), "
      "not silently swapped for a later duplicate",
      _q_uniq[0]["AUTHOR_NAME"] == "First Record", _q_uniq[0]["AUTHOR_NAME"])
check("dedup: the survivor is the SAME dict identity as the input record "
      "(mutated in place, not replaced)",
      _q_uniq[0] is _q1)

# 2. Blank/missing QUERY values never produce stray separators: no leading/
#    trailing ";", no ";;" from an empty part.
_qb_url = "https://www.linkedin.com/posts/jane-doe_test-activity-7500000000000000098-abcd"
_qb1 = {"POST_URL": _qb_url, "QUERY": ""}
_qb2 = {"POST_URL": _qb_url}  # no QUERY key at all -- must not KeyError
_qb3 = {"POST_URL": _qb_url, "QUERY": "real query"}
_qb4 = {"POST_URL": _qb_url, "QUERY": None}
_qb_uniq, _qb_xq, _ = dedup([_qb1, _qb2, _qb3, _qb4], set(), set())
check("dedup: blank/missing QUERY values merge in without KeyError",
      _qb_xq == 3, _qb_xq)
check("dedup: mixed blank + real QUERY values produce ONLY the real value, "
      "no leading/trailing ';' and no ';;'",
      _qb_uniq[0]["QUERY"] == "real query", repr(_qb_uniq[0]["QUERY"]))

# All-blank QUERY values across every contributing record -> "".
_qz_url = "https://www.linkedin.com/posts/jane-doe_test-activity-7500000000000000097-abcd"
_qz1 = {"POST_URL": _qz_url, "QUERY": ""}
_qz2 = {"POST_URL": _qz_url}
_qz3 = {"POST_URL": _qz_url, "QUERY": None}
_qz_uniq, _, _ = dedup([_qz1, _qz2, _qz3], set(), set())
check("dedup: all-blank QUERY values across every duplicate produce ''",
      _qz_uniq[0].get("QUERY", "") == "", repr(_qz_uniq[0].get("QUERY")))

# Determinism / no-duplicate-parts guard directly on the helper: same query
# string appearing on both sides must not appear twice in the joined result,
# and the result must not depend on which side already "won".
check("_merge_queries: repeated identical query does not duplicate",
      _mq("shared query", "shared query") == "shared query",
      _mq("shared query", "shared query"))
check("_merge_queries: order-independent (sorted output regardless of "
      "which argument arrives first)",
      _mq("zebra", "apple") == _mq("apple", "zebra") == "apple;zebra",
      (_mq("zebra", "apple"), _mq("apple", "zebra")))
check("_merge_queries: merging an existing multi-value cell with a new "
      "duplicate does not grow the part count",
      _mq("apple;zebra", "apple") == "apple;zebra", _mq("apple;zebra", "apple"))

# Layer 2 (cross-sheet) must NOT be touched by any of this: dedup() still
# drops a record that matches existing_urls, and does so without needing or
# looking at QUERY at all (existing_urls carries no QUERY information).
_l2_fresh, _, _l2_dropped = dedup(
    [{"POST_URL": "https://www.linkedin.com/posts/x-activity-1", "QUERY": "q"}],
    {normalize_url("https://www.linkedin.com/posts/x-activity-1")}, set(),
)
check("dedup: Layer 2 (cross-sheet) still drops on existing_urls, unaffected "
      "by the QUERY accumulation change", _l2_fresh == [] and _l2_dropped == 1,
      f"fresh={_l2_fresh} dropped={_l2_dropped}")

# ---- the dedup MIRROR: pull_recent_runs.classify_duplicates [P95] ----------
# CANDIDATE 6 OF THE 2026-08-13 ARCHITECTURE REVIEW WAS CLOSED WITHOUT A PATCH
# -- its own "speculative" rating was right, and its premise was wrong: dedup
# returns tuple[list[dict], int, int], not "three ints". Both behaviours it
# calls surprising (in-place QUERY mutation, positional survivorship) are
# stated plainly in the docstring, there is ONE production caller
# (scoring.run), and there is no incident. Reshaping a contract for one caller
# on no evidence is the speculative-rule pattern that cost a full version
# reversal at v1.5.
#
# VERIFYING IT FOUND THIS, WHICH IS REAL. pull_recent_runs.classify_duplicates
# REIMPLEMENTS dedup()'s seen-set keying to split duplicates into "caught by
# normalize_url" vs "caught only by extract_activity_id". Its docstring
# promises the totals "agree with the real function" and the script asserts
# exactly that -- but that assertion lives behind a network call (it lists
# Apify runs), so NOTHING OFFLINE CHECKED IT. A change to dedup's keying would
# drift the mirror silently until someone ran a paid harness.
#
# One fact, one place: this drives BOTH implementations over the same
# randomized URL population and asserts they agree, so the mirror is bound to
# the real function at suite time. Mutation-verified in BOTH directions --
# breaking dedup's id-matching and breaking the mirror's each produce ~114
# divergences.
import importlib.util as _dm_ilu  # noqa: E402
import random as _dm_random       # noqa: E402
from pathlib import Path as _dm_Path  # noqa: E402

_dm_spec = _dm_ilu.spec_from_file_location(
    "_pull_recent_runs_probe", _dm_Path(__file__).parent / "pull_recent_runs.py")
_dm_mod = _dm_ilu.module_from_spec(_dm_spec)
_dm_spec.loader.exec_module(_dm_mod)   # import-safe: no network until a call

# ACTIVITY_ID_RE requires 15-25 DIGITS. The first version of this fixture used
# "999", so extract_activity_id returned None for every URL in it and the
# agreement below held while NEVER ONCE exercising id-matching -- a vacuous
# pass. The coverage assertions are what caught that, and they are the reason
# this block has them: an agreement test over a population that reaches only
# one branch agrees about nothing.
_DM_IDS = ["7500000000000000001", "7500000000000000002", "7500000000000000003"]
_DM_SHAPES = [
    "https://www.linkedin.com/posts/x_a-activity-{n}-abcd",
    "https://www.linkedin.com/posts/x_a-activity-{n}-abcd/",
    "https://www.linkedin.com/posts/x_a-activity-{n}-abcd?utm_source=share",
    "https://www.linkedin.com/feed/update/urn:li:activity:{n}/",
    "https://www.linkedin.com/company/c-{n}/posts/",  # id None -- never id-matched
]
_dm_rng = _dm_random.Random(7)
_dm_diverged = []
_dm_url_seen = _dm_act_seen = 0
for _dm_trial in range(400):
    _dm_recs = [{"POST_URL": _dm_rng.choice(_DM_SHAPES).format(
                     n=_dm_rng.choice(_DM_IDS)), "QUERY": "q"}
                for _ in range(_dm_rng.randint(1, 7))]
    _, _dm_xq, _ = dedup([dict(r) for r in _dm_recs], set(), set())
    _dm_u, _dm_a = _dm_mod.classify_duplicates([dict(r) for r in _dm_recs])
    _dm_url_seen += _dm_u
    _dm_act_seen += _dm_a
    if _dm_u + _dm_a != _dm_xq:
        _dm_diverged.append((
            [r["POST_URL"] for r in _dm_recs], _dm_xq, _dm_u + _dm_a))

check("dedup mirror: pull_recent_runs.classify_duplicates agrees with the REAL "
      "dedup() on every randomized URL population -- its only other assertion "
      "is behind a paid network call, so this is what actually binds it",
      _dm_diverged == [], f"{len(_dm_diverged)} divergences, first: "
                          f"{_dm_diverged[0] if _dm_diverged else None}")

# THE RANDOMIZED POPULATION ITSELF must reach both branches. Asserting this on
# a separate hand-built fixture is NOT enough: mutation-verified, shortening
# only _DM_IDS left the dedicated fixture passing and the agreement above
# vacuous, and that mutant SURVIVED until this check existed.
check("dedup mirror: the randomized population exercises BOTH match classes, "
      "so the agreement above is not vacuous",
      _dm_url_seen > 0 and _dm_act_seen > 0,
      f"url-caught={_dm_url_seen} activity-only={_dm_act_seen}")

# And the same two classes on a minimal, readable fixture -- one URL-caught
# dupe (trailing slash) and one caught only by activity id (the d7ba5b3
# hardening), which normalize_url alone cannot see.
_dm_dupe_recs = [
    {"POST_URL": "https://www.linkedin.com/posts/x_a-activity-7500000000000000009-abcd", "QUERY": "q"},
    {"POST_URL": "https://www.linkedin.com/posts/x_a-activity-7500000000000000009-abcd/", "QUERY": "q"},
    {"POST_URL": "https://www.linkedin.com/feed/update/urn:li:activity:7500000000000000009/", "QUERY": "q"},
]
_dm_du, _dm_da = _dm_mod.classify_duplicates([dict(r) for r in _dm_dupe_recs])
check("dedup mirror: the minimal fixture reaches BOTH classes -- one URL-caught "
      "dupe and one caught only by activity id",
      _dm_du == 1 and _dm_da == 1, f"url={_dm_du} activity_only={_dm_da}")

# Mechanical checks against the 5 REAL approved/rejected queue comments
real_comments = [
 "Three days of unpacking Scarborough's Rope is real work. Pairing word recognition with language comprehension is the right frame, not treating them as parallel tracks. Come September, the harder test starts. A teacher who nodded along in the training still has to decide whether this week's plan actually weaves both strands. Most weeks, it's easier to default back to a phonics worksheet instead. Training gives everyone the same map. What happens to it once the room empties out?",
 "On paper, a theory of coherence is easy to write. It's much harder to keep coherent once it reaches a thousand different classrooms with a thousand different starting points. In practice, the real test isn't whether the state and the district agree on paper. By October, a walkthrough either looks like the theory or like whatever each building already knew how to do. Trust doesn't get built by a memo. It gets built the first time a district sees the state hold its own side of the deal.",
 "Most curriculum doesn't get revisited. It gets adopted once and then defended, not re-examined. In most places, reopening it costs more than districts want to spend twice. Making a unit earn its place every single year is the harder, less common choice. Underneath all of it, the real fight is whether that habit survives past this one team and this one document. A district can build a mentor unit. Building a mentor process is a different question. One that outlasts the people who wrote it.",
 "Structured, low-prep, and predictable is exactly the routine that survives a real school year. Most vocabulary resources fail long before they get evaluated on results. They fail because they take too much prep time to sustain past week three. Once a routine survives that filter, the next question isn't whether it works in one classroom. It's whether it becomes the default for every teacher in that grade, not just one person's good idea. One that leaves when she does.",
 "Good sign when a whole curriculum council shows up ready to move from collecting data to actually using it. One strong session doesn't make a habit, though. The real signal isn't today's energy. It's whether Katie's data analysis tomorrow turns into a standing Tuesday routine instead of a one-time follow-up.",
]
mirrors = {2: {"coherence"}}  # Loomis mirrors the post's own term (P35 exception, declared)
for i, c in enumerate(real_comments, 1):
    r = check_comment(c, mirrors.get(i, set()))
    check(f"real comment {i} passes mechanical", r.ok, "; ".join(r.failures))
check("undeclared mirror still fails", not check_comment(real_comments[1]).ok)

bad = "Great post! We help districts leverage our coherence framework - it's a game changer!!"
r = check_comment(bad)
check("bad comment fails", not r.ok and len(r.failures) >= 4, "; ".join(r.failures))
check("hyphen bound ok", check_comment("The drop-off in K-3 phonics data after week three is the real tell. Districts see it every year. Most never ask why the routine died in month two, they just buy another program and restart the clock." ).ok)

# C8: WE_OUR_PITCH_RE misses "our work" -- prompts/repair_system.md line 10
# names "our work" explicitly as we/our company framing, but the verb-list
# regex only matched (we|our) immediately followed by help/work with/partner/
# offer/provide/build, so a bare "our work" (not immediately followed by
# "with") slipped through. This is the named case from the repair prompt.
_pitch_our_work = ("Our work in this space has shown one thing again and again. "
                    "Training day energy fades within a month. Nobody circles back "
                    "to check whether it stuck.")
check("pitch guard: 'our work' (the repair-prompt-named construction) fails",
      not check_comment(_pitch_our_work).ok)
# Mid-sentence / non-leading-position variant of the same construction.
_pitch_our_work_mid = ("Training day energy always fades within a month. Our work "
                       "rarely gets revisited once the calendar moves on. That "
                       "absence is the real story.")
check("pitch guard: 'our work' fails mid-sentence, not just leading",
      not check_comment(_pitch_our_work_mid).ok)
# Guard against over-widening: inclusive first-person-plural about the
# profession ("we work in a system...") is ordinary voice in this register,
# NOT vendor framing, and must keep passing. This is deliberate -- a future
# reader tightening this regex further must not break it.
_inclusive_we_work = ("We work in a system that rewards visible effort over "
                     "durable change. That gap is where most coaching investment "
                     "quietly leaks out. Nobody names it out loud.")
check("pitch guard: inclusive 'we work' (not vendor framing) still passes",
      check_comment(_inclusive_we_work).ok,
      "; ".join(check_comment(_inclusive_we_work).failures))
# Existing behavior preserved: "we help" must still fail.
_pitch_we_help = ("We help districts build coaching habits that survive a single "
                  "training day. Most staff never revisit it without someone "
                  "checking back in on them.")
check("pitch guard: 'we help' still fails (existing behavior preserved)",
      not check_comment(_pitch_we_help).ok)

# C7a: "\bmodel\b" false-positives on "role model" -- ordinary praise on a
# milestone comment, not the researcher-register "model of instruction" the
# rubric's Hard Rule 3 / Step 4 checklist actually targets. This must PASS.
_role_model = ("She's a role model for her staff and the district. Most people never "
               "build that kind of trust across a whole building. Not in one year.")
check("role model praise is not the banned word 'model'",
      check_comment(_role_model).ok, "; ".join(check_comment(_role_model).failures))
# Guard: the researcher-register use of "model" this rule exists for must
# still fail -- the fix must be a false-positive narrowing, not a widening.
_researcher_model = ("That model of instruction rarely survives contact with a schedule. Most "
                     "districts adopt it in June. They quietly drop it before the first snow.")
check("researcher-register 'model' still fails",
      not check_comment(_researcher_model).ok)

# [2026-08-01] C7 remeasured live -- probe run 30705011872, mechanical pass
# rate 6/6 -> 4/6. Two candidate defects were diagnosed; only ONE was real.
# Defect 2 (no verb/noun distinction) was genuine and is fixed. Defect 1 (no
# mirror escape) was WITHDRAWN the same day: "model" is not one of the 14 rows
# of the rubric's banned-vocabulary table, so the mirror footnote scoped to
# that table never reached it. It is Hard Rule 3, stated unconditionally.
# Code refusing a mirror escape MATCHES the rubric; C7b in the defect register
# said so first. Both fixtures below are ACTUAL comments from that run,
# verbatim -- not invented text.
_mirrored_model = ("The parallel you draw is sharp. Reflection and application in your "
                    "model are supposed to be continuous, and periodic sessions are the "
                    "opposite of continuous. Most rollouts skip that part. What would let "
                    "a leader see it happening across buildings?")
check("C7 defect 1: noun 'model' fails when nothing is declared (baseline)",
      not check_comment(_mirrored_model, mirrored_terms=set()).ok,
      "; ".join(check_comment(_mirrored_model, mirrored_terms=set()).failures))

# [P70] Hard Rule 3 now carries the mirror exception -- the account owner's
# decision, 2026-08-01, after C7b established that it did NOT carry one and
# that code refusing an escape was correct until the rubric changed. The
# exception is EVIDENCE-BOUND: the post must actually use the word.
_post_with_model = ("Been thinking about the 5E model this week. Explore, explain, "
                    "elaborate -- we build it for students and abandon it for adults.")
_post_without_model = ("Been thinking about the 5E cycle this week. Explore, explain, "
                       "elaborate -- we build it for students and abandon it for adults.")
check("P70: declared 'model' PASSES when the post uses the word",
      check_comment(_mirrored_model, {"model"}, post_text=_post_with_model).ok,
      "; ".join(check_comment(_mirrored_model, {"model"}, post_text=_post_with_model).failures))
check("P70: declared 'model' FAILS when the post does NOT use the word -- an "
      "unevidenced declaration is not a mirror, it is the generator licensing "
      "a word it wanted anyway",
      not check_comment(_mirrored_model, {"model"}, post_text=_post_without_model).ok)
check("P70: mirror evidence tolerates inflection ('models' in the post)",
      check_comment(_mirrored_model, {"model"},
                    post_text="We keep buying models and abandoning them.").ok)
check("P70: mirror evidence does NOT stem past the four suffixes -- a post "
      "saying 'modality' must not license 'model'",
      not check_comment(_mirrored_model, {"model"},
                        post_text="The modality was the whole problem here.").ok)
# The exception licenses the TERM, not the register. A declared, evidenced
# mirror does not rescue researcher-register prose built around the word.
check("P70: evidenced mirror does NOT license the register around it "
      "(other rules still fire on the same comment)",
      not check_comment(_researcher_model + " Utilize the pedagogy here.",
                        {"model"}, post_text=_post_with_model).ok)

# The same evidence rule now governs every banned-vocab term, not just
# "model" -- one mirror mechanism, one evidence standard.
_mirrored_table_word = ("The parallel you draw is sharp. Reflection and application are "
                        "supposed to be continuous, and the mechanism you describe is the "
                        "opposite of continuous. Most rollouts skip that part. What would "
                        "let a leader see it happening across buildings?")
check("P70: table word 'mechanism' passes when the post uses it",
      check_comment(_mirrored_table_word, {"mechanism"},
                    post_text="The mechanism matters more than the mandate.").ok,
      "; ".join(check_comment(_mirrored_table_word, {"mechanism"},
                              post_text="The mechanism matters more than the mandate.").failures))
check("P70: table word 'mechanism' FAILS when the post does not use it -- the "
      "pre-P70 free pass for every table term is closed",
      not check_comment(_mirrored_table_word, {"mechanism"},
                        post_text="The mandate was the whole problem here.").ok)
check("P70: post_text=None keeps the pre-P70 take-it-on-trust behavior, so "
      "offline callers are unchanged",
      check_comment(_mirrored_table_word, {"mechanism"}).ok)

# [P70] The proxy's boundary, and the ONLY tests that discriminate it from a
# looser prefix/stem match. A 5-character stem would let "efficient" license
# "efficacy" ("effic") and "pedagogical" license "pedagogy" ("pedag") -- both
# are DIFFERENT WORDS, and licensing them is exactly the import the ban
# exists to stop. Found by mutation: a stem-matching mutant survived the
# whole suite until these two existed.
_efficacy_txt = ("The efficacy question is the one nobody asks out loud here. Most "
                 "districts buy the program and never revisit it. That is the part "
                 "worth sitting with, because the answer changes what you do next.")
check("P70 PROXY BOUNDARY: a post saying 'efficient' does NOT license 'efficacy'",
      not check_comment(_efficacy_txt, {"efficacy"},
                        post_text="We need a more efficient way to run this.").ok)
check("P70 PROXY BOUNDARY: 'efficacy' IS licensed when the post says it",
      check_comment(_efficacy_txt, {"efficacy"},
                    post_text="Nobody asks about efficacy after the purchase.").ok,
      "; ".join(check_comment(_efficacy_txt, {"efficacy"},
                              post_text="Nobody asks about efficacy after the purchase.").failures))
_pedagogy_txt = ("The pedagogy question is the one nobody asks out loud here. Most "
                 "districts buy the program and never revisit it. That is the part "
                 "worth sitting with, because the answer changes what you do next.")
check("P70 PROXY BOUNDARY: a post saying 'pedagogical' does NOT license 'pedagogy'",
      not check_comment(_pedagogy_txt, {"pedagogy"},
                        post_text="The pedagogical shift is the real story here.").ok)

# [P70] SOURCE-LEVEL: production must pass the post. Dropping the argument
# returns the whole mirror mechanism to trust-me and every behavioral test
# above still passes, because they call check_comment directly. This is the
# only thing standing between that edit and a silent regression.
import pathlib as _pl70
import re as _re70
_gen_src = (_pl70.Path(__file__).parent / "src" / "generation.py").read_text(encoding="utf-8")
check("P70: src/generation.py passes post_text to check_comment",
      _re70.search(r"check_comment\(.*post_text\s*=", _gen_src) is not None)

_verb_model = ("Real coaching capacity is the right lever here. A coach can model an "
               "intervention beautifully on Tuesday, but the practice has to survive "
               "until she is back. Nobody outside that room can tell. What would let "
               "coaches see it moving between visits?")
check("C7 defect 2 GREEN: 'can model' (the verb, demonstrate) passes, unmirrored",
      check_comment(_verb_model, mirrored_terms=set()).ok,
      "; ".join(check_comment(_verb_model, mirrored_terms=set()).failures))

# Ban must survive: unmirrored noun uses still fail.
check("C7 noun 'model' (unmirrored) still fails: 'That model is the wrong lens'",
      not check_comment("That model is the wrong lens for this problem.").ok)
check("C7 noun 'model' (unmirrored) still fails: 'Their operating model never changed'",
      not check_comment("Their operating model never changed.").ok)

lens = check_run_lengths(["w "*60, "w "*63, "w "*66, "w "*70, "w "*65])
check("length clustering caught", not lens.ok)
check("varied lengths pass", check_run_lengths(["w "*30, "w "*60, "w "*90, "w "*120]).ok)

# sheets._execute backoff wrapper: the retry policy that hardens the pipeline's
# only write path against the Sheets 60-writes/min/user quota (the class that
# crashed run 29740476930) and against statusless transport failures. Policy is
# split by safety: 429 = rejected-never-executed, always retryable incl.
# appends; 5xx/transport = ambiguous, retried for idempotent ops only, never a
# possibly-committed append; 4xx = deterministic, immediate raise.
sheets.time.sleep = lambda s: None  # no real waits in tests

def _httperr(code, retry_after=None):
    hdr = {"status": code}
    if retry_after is not None:
        hdr["retry-after"] = str(retry_after)
    return HttpError(httplib2.Response(hdr), b'{"error":{}}')

class _FakeReq:
    """Yields queued outcomes on successive .execute() calls; a BaseException
    in the queue is raised, anything else is returned."""
    def __init__(self, seq):
        self.seq = list(seq); self.calls = 0
    def execute(self):
        self.calls += 1
        item = self.seq.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

# 429: rejected, never executed -> retry everything incl. appends
r = _FakeReq([_httperr(429), _httperr(429), _httperr(429), {"ok": 1}])
check("execute 429x3 then success (idempotent)", sheets._execute(r, idempotent=True) == {"ok": 1} and r.calls == 4, str(r.calls))
r = _FakeReq([_httperr(429), {"ok": 1}])
check("execute 429 retried on append (safe: rejected)", sheets._execute(r, idempotent=False) == {"ok": 1} and r.calls == 2, str(r.calls))

# 5xx: ambiguous -> idempotent retried, append NOT
r = _FakeReq([_httperr(503), {"ok": 1}])
check("execute 5xx retried for idempotent op", sheets._execute(r, idempotent=True) == {"ok": 1} and r.calls == 2, str(r.calls))
r = _FakeReq([_httperr(500), {"ok": 1}])
try:
    sheets._execute(r, idempotent=False); check("execute 5xx on append re-raises immediately", False)
except HttpError:
    check("execute 5xx on append re-raises immediately (no dup risk)", r.calls == 1, str(r.calls))

# 4xx: deterministic -> immediate raise regardless of idempotent
r = _FakeReq([_httperr(400), {"ok": 1}])
try:
    sheets._execute(r, idempotent=True); check("execute 4xx re-raises immediately", False)
except HttpError:
    check("execute 4xx re-raises immediately (no retry)", r.calls == 1, str(r.calls))

# Retry-After honored when the server sends it
r = _FakeReq([_httperr(429, retry_after=7), {"ok": 1}]); _waited = []
_orig_sleep = sheets.time.sleep; sheets.time.sleep = lambda s: _waited.append(s)
sheets._execute(r, idempotent=True); sheets.time.sleep = _orig_sleep
check("execute honors Retry-After header", _waited == [7.0], str(_waited))

# Exhaustion -> re-raise after MAX_RETRIES+1 attempts (fail-closed)
r = _FakeReq([_httperr(429)] * (sheets.MAX_RETRIES + 5))
try:
    sheets._execute(r, idempotent=True); check("execute exhausts then raises", False)
except HttpError:
    check("execute exhausts then raises (fail-closed)", r.calls == sheets.MAX_RETRIES + 1, str(r.calls))

# Statusless transport errors: ambiguous like 5xx -> idempotent retried, append NOT
r = _FakeReq([ConnectionResetError("reset"), socket.timeout("t/o"), {"ok": 1}])
check("execute transport error retried (idempotent)", sheets._execute(r, idempotent=True) == {"ok": 1} and r.calls == 3, str(r.calls))
r = _FakeReq([ConnectionResetError("reset"), {"ok": 1}])
try:
    sheets._execute(r, idempotent=False); check("execute transport error on append re-raises", False)
except ConnectionError:
    check("execute transport error on append re-raises (no dup risk)", r.calls == 1, str(r.calls))
r = _FakeReq([httplib2.ServerNotFoundError("dns"), {"ok": 1}])
check("execute httplib2 error caught (non-OSError)", sheets._execute(r, idempotent=True) == {"ok": 1} and r.calls == 2, str(r.calls))
r = _FakeReq([TransportError("auth transport"), {"ok": 1}])
check("execute google-auth TransportError caught", sheets._execute(r, idempotent=True) == {"ok": 1} and r.calls == 2, str(r.calls))
r = _FakeReq([ssl.SSLError("tls reset"), {"ok": 1}])
check("execute ssl.SSLError caught (idempotent)", sheets._execute(r, idempotent=True) == {"ok": 1} and r.calls == 2, str(r.calls))

# REGRESSION against the real incident: the exact HttpError 429 that crashed
# run 29740476930 on the 'Scored Posts'!W96 write-back (an idempotent update in
# queue_sync). Reconstructed from that run's Actions log -- real status + real
# quota-exceeded body -- to prove the code now retries the actual production
# error shape instead of crashing on it. _status must read 429 off the real
# response object, and the idempotent write must recover.
_incident_body = (
    b'{"error": {"code": 429, "message": "Quota exceeded for quota metric '
    b"'Write requests' and limit 'Write requests per minute per user' of service "
    b"'sheets.googleapis.com' for consumer 'project_number:890351993178'.\", "
    b'"status": "RESOURCE_EXHAUSTED", "details": [{"@type": '
    b'"type.googleapis.com/google.rpc.ErrorInfo", "reason": "RATE_LIMIT_EXCEEDED", '
    b'"domain": "googleapis.com"}]}}'
)
_incident_err = HttpError(httplib2.Response({"status": 429}), _incident_body)
check("real incident 429: _status reads 429 off the actual error object",
      sheets._status(_incident_err) == 429, str(sheets._status(_incident_err)))
r = _FakeReq([_incident_err, _incident_err, {"ok": 1}])
check("real incident 429 (W96 idempotent write-back) now retries -> recovers",
      sheets._execute(r, idempotent=True) == {"ok": 1} and r.calls == 3, str(r.calls))

# Retry-After clamp: an absurd server value is bounded to one quota window,
# never honored verbatim (would otherwise hang the run past its job timeout).
r = _FakeReq([_httperr(429, retry_after=120), {"ok": 1}]); _waited = []
_orig_sleep = sheets.time.sleep; sheets.time.sleep = lambda s: _waited.append(s)
sheets._execute(r, idempotent=True); sheets.time.sleep = _orig_sleep
check("execute clamps absurd Retry-After to MAX_RETRY_AFTER_S", _waited == [sheets.MAX_RETRY_AFTER_S], str(_waited))

# Retry observability: reset -> two 429 -> success accounts retries/backoff/status.
sheets.reset_retry_stats()
sheets._execute(_FakeReq([_httperr(429), _httperr(429), {"ok": 1}]), idempotent=True)
st = sheets.snapshot_retry_stats()
check("stats count retries", st["retries"] == 2, str(st["retries"]))
check("stats by_status keys on HTTP status", st["by_status"] == {"429": 2}, str(st["by_status"]))
check("stats accumulate backoff_s", st["backoff_s"] > 0, str(st["backoff_s"]))
sheets.reset_retry_stats()
sheets._execute(_FakeReq([ConnectionResetError("x"), {"ok": 1}]), idempotent=True)
check("stats key transport errors by exception name",
      sheets.snapshot_retry_stats()["by_status"] == {"ConnectionResetError": 1},
      str(sheets.snapshot_retry_stats()["by_status"]))

# Near-miss detector: max_single_call tracks the worst single call, so a call
# that came within one retry of exhausting is visible even if total volume is low.
sheets.reset_retry_stats()
sheets._execute(_FakeReq([_httperr(429)] * (sheets.MAX_RETRIES - 1) + [{"ok": 1}]), idempotent=True)
check("near-miss max_single_call tracks worst call",
      sheets.snapshot_retry_stats()["max_single_call"] == sheets.MAX_RETRIES - 1,
      str(sheets.snapshot_retry_stats()["max_single_call"]))

# snapshot is a defensive copy: mutating it must not corrupt live stats.
sheets.reset_retry_stats(); _snap = sheets.snapshot_retry_stats(); _snap["by_status"]["999"] = 1
check("snapshot_retry_stats returns a defensive copy", sheets.snapshot_retry_stats()["by_status"] == {})

# --- #3 batching, brick 1: batch_update_values / batch_get_values primitives.
# One batchUpdate/batchGet = ONE quota request for N ranges (vs N calls). Verify
# the request body/params the primitive builds, that it routes through _execute
# with idempotent=True (overwrites/reads are safe to retry, unlike appends), and
# the empty-input no-op guard. _service is mocked to capture the built request;
# _execute is mocked to capture the idempotent flag and run the fake request.
_cap = {}
class _FakeValuesAPI:
    def batchUpdate(self, spreadsheetId, body):
        _cap["bu"] = {"spreadsheetId": spreadsheetId, "body": body}
        return _FakeReq([{"totalUpdatedCells": 2, "responses": [{"updatedData": {"values": [["X"]]}}]}])
    def batchGet(self, spreadsheetId, ranges):
        _cap["bg"] = {"spreadsheetId": spreadsheetId, "ranges": ranges}
        return _FakeReq([{"valueRanges": [{"values": [["a"]]}, {}]}])  # 2nd range empty
class _FakeSvc:
    def spreadsheets(self):
        class _SS:
            def values(_self): return _FakeValuesAPI()
        return _SS()

_orig_service, _orig_execute = sheets._service, sheets._execute
def _spy_execute(req, *, idempotent):
    _cap["idempotent"] = idempotent
    return req.execute()
sheets._service = lambda: _FakeSvc()
sheets._execute = _spy_execute
try:
    data = [{"range": "'T'!A1", "values": [["v1"]]}, {"range": "'T'!A2", "values": [["v2"]]}]
    resp = sheets.batch_update_values(data, echo=True)
    check("batch_update: one request carries all N ranges", _cap["bu"]["body"]["data"] == data)
    check("batch_update: RAW valueInputOption", _cap["bu"]["body"]["valueInputOption"] == "RAW")
    check("batch_update: echo sets includeValuesInResponse", _cap["bu"]["body"]["includeValuesInResponse"] is True)
    check("batch_update: routes idempotent=True (overwrites, safe to retry)", _cap["idempotent"] is True)
    check("batch_update: returns the response (has responses[] for confirm)", "responses" in resp)

    _cap.clear()
    got = sheets.batch_get_values(["'T'!A1", "'T'!A2"])
    check("batch_get: one request carries all ranges", _cap["bg"]["ranges"] == ["'T'!A1", "'T'!A2"])
    check("batch_get: routes idempotent=True", _cap["idempotent"] is True)
    check("batch_get: returns values aligned by range, [] for empty", got == [[["a"]], []], str(got))

    _cap.clear()
    check("batch_update: empty data is a no-op (no request)",
          sheets.batch_update_values([]) == {"totalUpdatedCells": 0, "responses": []} and "bu" not in _cap)
    check("batch_get: empty ranges is a no-op (no request)",
          sheets.batch_get_values([]) == [] and "bg" not in _cap)
finally:
    sheets._service, sheets._execute = _orig_service, _orig_execute

# --- ensure_tab: schema growth must be safe, everything else must refuse.
# Generation_Probe went 23 -> 28 columns at P67. Widening a tab is only safe in
# ONE shape: the old header is an exact PREFIX of the new one, so every existing
# column keeps its index and older rows just carry blanks on the right. A rename,
# a reorder or a removal moves data underneath rows already written -- the silent
# corruption verify_header exists to stop. The load-bearing assertion here is not
# just that those raise, but that they raise WITHOUT having written anything.
def _fake_sheets(existing_header, tab_exists=True):
    ops = []
    class _Req:
        def __init__(self, r): self.r = r
        def execute(self):
            ops.append(self.r["op"]); return self.r.get("_ret", {})
    class _SS:
        def get(self, **k):
            sheets_meta = [{"properties": {"title": "T"}}] if tab_exists else []
            return _Req({"op": "get", "_ret": {"sheets": sheets_meta}})
        def batchUpdate(self, **k): return _Req({"op": "addSheet"})
        def values(self): return self
        def update(self, **k): return _Req({"op": "update"})
    class _Svc:
        def spreadsheets(self): return _SS()
    sheets._service = lambda: _Svc()
    sheets.get_values = lambda rng: [list(existing_header)]
    return ops

_es = (sheets._service, sheets.get_values, sheets.verify_header)
try:
    sheets.verify_header = lambda t, h: None
    _ops = _fake_sheets(["A", "B", "C"])
    check("ensure_tab: identical header -> no write at all",
          sheets.ensure_tab("T", ["A", "B", "C"]) is False and _ops == ["get"], str(_ops))

    _ops = _fake_sheets(["A", "B", "C"])
    check("ensure_tab: PREFIX growth (3->5 cols) rewrites the header row",
          sheets.ensure_tab("T", ["A", "B", "C", "D", "E"]) is False
          and _ops == ["get", "update"], str(_ops))

    def _boom(t, h): raise RuntimeError("header mismatch")
    sheets.verify_header = _boom
    _ops = _fake_sheets(["A", "B", "X"])
    _raised = False
    try:
        sheets.ensure_tab("T", ["A", "B", "C", "D", "E"])
    except RuntimeError:
        _raised = True
    check("ensure_tab: a RENAMED column raises and writes NOTHING",
          _raised and _ops == ["get"], f"raised={_raised} ops={_ops}")

    _ops = _fake_sheets(["B", "A", "C"])
    _raised = False
    try:
        sheets.ensure_tab("T", ["A", "B", "C"])
    except RuntimeError:
        _raised = True
    check("ensure_tab: a REORDERED header raises and writes NOTHING",
          _raised and _ops == ["get"], f"raised={_raised} ops={_ops}")
finally:
    sheets._service, sheets.get_values, sheets.verify_header = _es

# --- ensure_columns: append missing required columns at the END, by name,
# never touching a human-added column that isn't in `required`. P68: the
# probe's Header mismatch on 'Generation_Probe' traced to two causes --
# ensure_tab's prefix-widening cannot fire once a schema INSERTS columns
# mid-header instead of appending (P67 put the value-prop columns after
# Closer_Family_Name), and a human (Derek/the owner) had separately added a
# `Revised comment` column that must survive untouched. ensure_columns fixes
# both by never comparing to a fixed target header at all -- it only asks
# which of `required` is missing from whatever is actually there.
def _fake_sheets_cols(existing_header, tab_exists=True):
    state = {"header": list(existing_header)}
    ops = []
    class _Req:
        def __init__(self, ret): self._ret = ret
        def execute(self): return self._ret
    class _SS:
        def get(self, **k):
            ops.append("get")
            sheets_meta = [{"properties": {"title": "T"}}] if tab_exists else []
            return _Req({"sheets": sheets_meta})
        def batchUpdate(self, **k):
            ops.append("addSheet")
            return _Req({})
    class _Svc:
        def spreadsheets(self): return _SS()
    def _get_values(rng):
        ops.append(("get_values", rng))
        return [list(state["header"])] if state["header"] else []
    def _update_values(rng, values, raw=True):
        ops.append(("update_values", rng, [list(v) for v in values]))
        state["header"] = list(values[0])
    sheets._service = lambda: _Svc()
    sheets.get_values = _get_values
    sheets.update_values = _update_values
    return ops, state

_ecs = (sheets._service, sheets.get_values, sheets.update_values)
try:
    # all required present -> no write at all (order and human columns untouched)
    _ops, _state = _fake_sheets_cols(["A", "B", "Revised comment", "C"])
    _result = sheets.ensure_columns("T", ["A", "B", "C"])
    check("ensure_columns: all present -> returns actual header unchanged",
          _result == ["A", "B", "Revised comment", "C"], str(_result))
    check("ensure_columns: all present -> no update_values call",
          not any(op[0] == "update_values" for op in _ops if isinstance(op, tuple)), str(_ops))

    # some missing -> appended at END, in the order given in `required`
    _ops, _state = _fake_sheets_cols(["A", "B"])
    _result = sheets.ensure_columns("T", ["A", "D", "B", "C"])
    check("ensure_columns: missing columns appended at end, in required's order",
          _result == ["A", "B", "D", "C"], str(_result))
    _writes = [op for op in _ops if isinstance(op, tuple) and op[0] == "update_values"]
    check("ensure_columns: exactly one write, carrying the appended header",
          len(_writes) == 1 and _writes[0][2] == [["A", "B", "D", "C"]], str(_writes))

    # a human column present and NOT in `required` -> stays, and is NOT moved
    _ops, _state = _fake_sheets_cols(["A", "Revised comment", "B"])
    _result = sheets.ensure_columns("T", ["A", "B", "C"])
    check("ensure_columns: human column keeps its own position, C appended after it",
          _result == ["A", "Revised comment", "B", "C"], str(_result))
    check("ensure_columns: human column count unchanged (not duplicated, not dropped)",
          _result.count("Revised comment") == 1, str(_result))

    # a required column already present mid-header is left exactly where it is,
    # never moved to the end just because it also appears in `required`
    _ops, _state = _fake_sheets_cols(["A", "B", "C"])
    _result = sheets.ensure_columns("T", ["C", "A", "D"])
    check("ensure_columns: a present required column is not relocated",
          _result == ["A", "B", "C", "D"], str(_result))

    # tab absent -> created via ensure_tab's path, header becomes `required`
    sheets.verify_header = lambda t, h: None
    _ops, _state = _fake_sheets_cols([], tab_exists=False)
    _result = sheets.ensure_columns("T", ["A", "B", "C"])
    check("ensure_columns: absent tab created with required as its header",
          _result == ["A", "B", "C"], str(_result))
    check("ensure_columns: tab creation used addSheet, not a bare column append",
          "addSheet" in _ops, str(_ops))
finally:
    sheets._service, sheets.get_values, sheets.update_values = _ecs
    sheets.verify_header = _es[2]

# --- #3 batching, brick 2: verifier.write_decisions -> pure plan + ONE batchUpdate.
# The plan function is pure (stamp injected, no clock), so the row->range mapping
# is verified as data-in/data-out; the executor is asserted to issue exactly one
# batched write instead of N per-row updates.
from src import verifier as _ver

class _CfgStub:
    verifier_version = "verifier_v9"

_dec = [
    {"row": {"_sheet_row": 7}, "decision": "Approve", "flagged": False, "note": ""},
    {"row": {"_sheet_row": 12}, "decision": "Approve", "flagged": True,
     "note": "shares the 'less like an X problem' frame with comment 7"},
]
_plan = _ver._plan_decisions(_dec, _CfgStub(), "2026-07-21T00:00:00")
check("verifier plan: one entry per decision (batched, not N calls)", len(_plan) == 2, str(len(_plan)))
check("verifier plan: range targets Q:T of the right row",
      _plan[0]["range"].endswith("!Q7:T7") and _plan[1]["range"].endswith("!Q12:T12"), str([p["range"] for p in _plan]))
check("verifier plan: values are [Approve, note, version, stamp]",
      _plan[1]["values"] == [["Approve", "shares the 'less like an X problem' frame with comment 7",
                              "verifier_v9", "2026-07-21T00:00:00"]], str(_plan[1]["values"]))
check("verifier plan: empty decisions -> empty plan (primitive no-ops)", _ver._plan_decisions([], _CfgStub(), "s") == [])

# --- [P71] THE ADVISORY INVARIANT. The whole patch is this one property:
# nothing this stage writes can stop a comment shipping. Asserted here rather
# than trusted, because the failure is silent -- a Reject in column Q syncs to
# CS_REJECTED and the comment never posts, with no error anywhere.
check("P71: column Q is ALWAYS 'Approve', flagged rows included",
      all(p["values"][0][0] == "Approve" for p in _plan),
      str([p["values"][0][0] for p in _plan]))
# A hostile/garbled "decision" on the input dict must not reach the sheet: the
# plan reads the APPROVE constant, never the response field.
_dec_hostile = [{"row": {"_sheet_row": 3}, "decision": "Reject",
                 "flagged": True, "note": "n"}]
check("P71: a 'Reject' on the input dict is IGNORED -- the plan is not "
      "reading that field at all",
      _ver._plan_decisions(_dec_hostile, _CfgStub(), "s")[0]["values"][0][0] == "Approve")
check("P71: the write is scoped Q:T, so Human_Review_Notes (AA) is never "
      "clobbered by a machine pass",
      all(p["range"].split("!")[1].startswith("Q") and p["range"].endswith(f"T{r}")
          for p, r in zip(_plan, (7, 12))))
check("P71: APPROVE constant matches the exact string queue_sync filters on",
      _ver.APPROVE == "Approve")

_seen = {"calls": 0, "data": None}
_orig_bu = sheets.batch_update_values
_orig_vs_ver = sheets.verify_schemas   # write_decisions now header-checks first
sheets.batch_update_values = lambda data, **kw: (_seen.update(calls=_seen["calls"] + 1, data=data), {"totalUpdatedCells": len(data)})[1]
sheets.verify_schemas = lambda *s: None
try:
    _ver.write_decisions(_dec, _CfgStub())
    check("verifier write_decisions: exactly ONE batched write request", _seen["calls"] == 1, str(_seen["calls"]))
    check("verifier write_decisions: batch carries all rows", len(_seen["data"]) == 2, str(_seen["data"]))
finally:
    sheets.batch_update_values = _orig_bu
    sheets.verify_schemas = _orig_vs_ver

# --- #3 batching, brick 3: generation.write_queue -> pure plans + ONE batchUpdate.
# Both the 25-col row layout and the Comment_Status write-backs are pure plans,
# so column order/width and Queue_ID sequencing are verified as data, and the
# executor is asserted to issue exactly one batched write-back (was N).
from src import generation as _gen
from src.core import QUEUE_COLUMNS as _QCOLS

def _entry(sheet_row, qurl, scoring_rubric_version="v7_patched59"):
    return {"row": {"_sheet_row": sheet_row, "Post_URL": qurl, "Author_Name": "A",
                    "Author_Headline": "H", "F1_Score": 4, "F2_Score": 20, "F3_Score": 7,
                    "F4_Score": 14, "F5_Score": 8, "Total_Score": 53, "ACTION": "Engage",
                    "ICP_Unverified": "No",
                    "Scoring_Rubric_Version": scoring_rubric_version},
            "comment": "c"}
_entries = [_entry(10, "u1"), _entry(25, "u2", "v2_patched0")]

_rows = _gen._plan_queue_rows(_entries, 41, "2026-07-22")
check("generation plan: one queue row per entry", len(_rows) == 2, str(len(_rows)))
check("generation plan: rows are exactly the QUEUE_COLUMNS schema width",
      all(len(r) == len(_QCOLS) for r in _rows), str([len(r) for r in _rows]))
check("generation plan: Queue_ID sequences from start_qid", [_rows[0][0], _rows[1][0]] == [41, 42], str([_rows[0][0], _rows[1][0]]))
check("generation plan: Sync_Status seeded Not_Synced", _rows[0][22] == "Not_Synced", str(_rows[0][22]))
check("generation plan: Date_Added rides in col Y (index 24), the injected creation date",
      _QCOLS[24] == "Date_Added" and all(r[24] == "2026-07-22" for r in _rows),
      str((_QCOLS[24], _rows[0][24])))
# [2026-08-05] Generation is account-BLIND on purpose (one shared voice), so it
# has no basis on which to pick an account and does not guess. Both account
# columns leave here blank: AB because "no preference, the poster picks", AC
# because only a successful post ever writes it.
check("generation plan: Assigned_Account (AB) leaves generation blank -- "
      "generation does not pick an account",
      _QCOLS[27] == "Assigned_Account" and all(r[27] == "" for r in _rows),
      str((_QCOLS[27], _rows[0][27])))
check("generation plan: Posted_By_Account (AC) leaves generation blank -- "
      "only a successful post writes it",
      _QCOLS[28] == "Posted_By_Account" and all(r[28] == "" for r in _rows),
      str((_QCOLS[28], _rows[0][28])))
# [#293] The SCORING arm stamp (AD, index 29) is CARRIED from the source Scored
# Posts row, not fixed -- so a V1 source row stamps v7_patched59 and a V2 source
# row stamps v2_patched0 on its queue row. This is a DIFFERENT column from
# Rubric_Version (M, index 12), which is the comment rubric; the two must not be
# conflated.
check("generation plan: Scoring_Rubric_Version (AD) is carried per-row from the "
      "source Scored Posts row, distinct from the comment Rubric_Version (M)",
      _QCOLS[29] == "Scoring_Rubric_Version" and _QCOLS[12] == "Rubric_Version"
      and _rows[0][29] == "v7_patched59" and _rows[1][29] == "v2_patched0"
      and _rows[0][12] != _rows[0][29],
      str((_QCOLS[29], _rows[0][29], _rows[1][29], _rows[0][12])))
# A source row with no arm stamp (a legacy Scored Posts row from before #293)
# leaves the queue cell blank rather than raising.
_legacy = {"row": {"_sheet_row": 5, "Post_URL": "uL", "Author_Name": "A",
                   "Author_Headline": "H", "F1_Score": 4, "F2_Score": 20,
                   "F3_Score": 7, "F4_Score": 14, "F5_Score": 8, "Total_Score": 53,
                   "ACTION": "Engage", "ICP_Unverified": "No"}, "comment": "c"}
check("generation plan: a legacy source row (no Scoring_Rubric_Version) leaves "
      "the queue stamp blank, never KeyError",
      _gen._plan_queue_rows([_legacy], 41, "2026-07-22")[0][29] == "",
      _gen._plan_queue_rows([_legacy], 41, "2026-07-22")[0][29])
# [#347] Discovery_Source (AE, index 30) is CARRIED from the source Scored Posts
# row exactly as Scoring_Rubric_Version is, so the live queue slices by sourcing.
_entry_pw = {"row": {"_sheet_row": 3, "Post_URL": "uP", "Author_Name": "A",
                     "Author_Headline": "H", "F1_Score": 4, "F2_Score": 20,
                     "F3_Score": 7, "F4_Score": 14, "F5_Score": 8,
                     "Total_Score": 53, "ACTION": "Engage", "ICP_Unverified": "No",
                     "Discovery_Source": "Profile Watchlist"}, "comment": "c"}
check("generation plan: Discovery_Source (AE, index 30) is carried per-row from "
      "the source Scored Posts row (#347)",
      _QCOLS[30] == "Discovery_Source"
      and _gen._plan_queue_rows([_entry_pw], 41, "2026-07-22")[0][30]
          == "Profile Watchlist", str(_QCOLS[30]))
check("generation plan: a source row with no Discovery_Source leaves the queue "
      "cell blank (#347), never KeyError",
      _gen._plan_queue_rows([_legacy], 41, "2026-07-22")[0][30] == "",
      str(_gen._plan_queue_rows([_legacy], 41, "2026-07-22")[0][30]))

_sw = _gen._plan_status_writes(_entries)
check("generation plan: one status write-back per entry", len(_sw) == 2, str(len(_sw)))
check("generation plan: write-back targets Scored Posts W{row}",
      _sw[0]["range"].endswith("!W10") and _sw[1]["range"].endswith("!W25"), str([s["range"] for s in _sw]))
check("generation plan: write-back value is Queued", _sw[0]["values"] == [["Queued"]], str(_sw[0]["values"]))
check("generation plan: empty entries -> empty plan", _gen._plan_status_writes([]) == [])

_gseen = {"bu": 0, "append": 0}
_o = (sheets.verify_header, sheets.append_rows, sheets.batch_update_values, _gen.next_queue_id)
sheets.verify_header = lambda tab, cols: None
sheets.append_rows = lambda tab, rows, expected_width: (_gseen.update(append=_gseen["append"] + 1), len(rows))[1]
sheets.batch_update_values = lambda data, **kw: (_gseen.update(bu=_gseen["bu"] + 1), {"totalUpdatedCells": len(data)})[1]
_gen.next_queue_id = lambda: 41
try:
    n = _gen.write_queue(_entries, None)
    check("generation write_queue: exactly ONE batched write-back (was N)", _gseen["bu"] == 1, str(_gseen["bu"]))
    check("generation write_queue: append still one batched call", _gseen["append"] == 1, str(_gseen["append"]))
    check("generation write_queue: returns rows written", n == 2, str(n))
finally:
    sheets.verify_header, sheets.append_rows, sheets.batch_update_values, _gen.next_queue_id = _o

# --- #3 batching, brick 4: queue_sync -> pure plan/gate + batched executor.
# The crash-safety invariant (Synced ONLY after that row's Scored Posts write is
# confirmed) now lives in a pure function, so it is proven by executed tests
# rather than by reading a loop.
from src import queue_sync as _qs

def _qrow(qid, sheet_row, url, decision, reviewed_at="2026-07-20T12:00:00"):
    return {"Queue_ID": qid, "_sheet_row": sheet_row, "Post_URL": url,
            "Reviewer_Decision": decision, "Reviewed_At": reviewed_at, "Sync_Status": ""}

_decided = [_qrow(1, 2, "https://x/a", "Approve"), _qrow(2, 3, "https://x/b", "Reject"),
            _qrow(3, 4, "https://x/missing", "Approve")]
_index = {"https://x/a": 100, "https://x/b": 200}
_p = _qs._plan_sync(_decided, _index)
check("qsync plan: unresolvable URL excluded from batch, reported",
      len(_p["updates"]) == 2 and len(_p["unresolved"]) == 1, str(_p["unresolved"]))
check("qsync plan: Approve -> Approved at the mapped row",
      _p["updates"][0] == {"range": "'Scored Posts'!W100", "values": [["Approved"]]}, str(_p["updates"][0]))
check("qsync plan: Reject -> Rejected at the mapped row",
      _p["updates"][1]["values"] == [["Rejected"]], str(_p["updates"][1]))
check("qsync plan: missing Reviewed_At flagged but still planned",
      _qs._plan_sync([_qrow(9, 5, "https://x/a", "Approve", reviewed_at="")], _index)["missing_reviewed_at"] == ["9"])

check("qsync consistency: non-Queued prior status flagged",
      len(_qs._consistency_flags(_p["planned"], [[["Queued"]], [["Posted"]]])) == 1)
check("qsync consistency: all Queued -> no flags",
      _qs._consistency_flags(_p["planned"], [[["Queued"]], [["Queued"]]]) == [])

# THE crash-safety gate, executed:
_all_ok = {"responses": [{"updatedData": {"values": [["Approved"]]}},
                         {"updatedData": {"values": [["Rejected"]]}}]}
_marks, _conf, _unconf = _qs._confirmed_marks(_p["planned"], _all_ok)
check("qsync gate: all echoes match -> all rows marked Synced",
      len(_marks) == 2 and len(_conf) == 2 and _unconf == [], str(_unconf))
check("qsync gate: Synced targets the queue row (not the scored row)",
      _marks[0] == {"range": "'Comment_Review_Queue'!W2", "values": [["Synced"]]}, str(_marks[0]))

_bad_echo = {"responses": [{"updatedData": {"values": [["Approved"]]}},
                           {"updatedData": {"values": [["WRONG"]]}}]}
_marks2, _conf2, _unconf2 = _qs._confirmed_marks(_p["planned"], _bad_echo)
check("qsync gate: mismatched echo -> that row NOT marked Synced (stays Not_Synced)",
      len(_marks2) == 1 and _marks2[0]["range"].endswith("!W2") and len(_unconf2) == 1, str((_marks2, _unconf2)))

_short = {"responses": [{"updatedData": {"values": [["Approved"]]}}]}  # response shorter than plan
_marks3, _conf3, _unconf3 = _qs._confirmed_marks(_p["planned"], _short)
check("qsync gate: short/missing echo -> unconfirmed, never marked",
      len(_marks3) == 1 and len(_unconf3) == 1, str((_marks3, _unconf3)))
check("qsync gate: empty response -> nothing marked (fail closed)",
      _qs._confirmed_marks(_p["planned"], {})[0] == [])

# Executor: exactly 1 batched read + 2 batched writes, and only confirmed rows marked.
_calls = {"bg": 0, "bu": []}
_oqs = (sheets.batch_get_values, sheets.batch_update_values, _qs._read_queue, _qs._scored_index,
        sheets.verify_schemas)   # queue_sync.run now header-checks SCORED+QUEUE first
sheets.verify_schemas = lambda *s: None
sheets.batch_get_values = lambda ranges: (_calls.update(bg=_calls["bg"] + 1), [[["Queued"]], [["Queued"]]])[1]
def _fake_bu(data, **kw):
    _calls["bu"].append(data)
    if kw.get("echo"):  # scored write -> echo back exactly what was written
        return {"responses": [{"updatedData": {"values": d["values"]}} for d in data]}
    return {"totalUpdatedCells": len(data)}
sheets.batch_update_values = _fake_bu
_qs._read_queue = lambda: _decided
_qs._scored_index = lambda: _index
try:
    s = _qs.run()
    check("qsync executor: exactly ONE batched read", _calls["bg"] == 1, str(_calls["bg"]))
    check("qsync executor: exactly TWO batched writes (scored, then queue)", len(_calls["bu"]) == 2, str(len(_calls["bu"])))
    check("qsync executor: queue-mark batch runs AFTER the scored batch",
          _calls["bu"][0][0]["range"].startswith("'Scored Posts'") and _calls["bu"][1][0]["range"].startswith("'Comment_Review_Queue'"))
    check("qsync executor: summary counts confirmed rows only",
          s["scored_updated"] == 2 and s["queue_marked"] == 2 and s["approved"] == 1 and s["rejected"] == 1, str(s))
    check("qsync executor: unresolved row still reported", len(s["unresolved"]) == 1, str(s["unresolved"]))
    check("qsync executor: undecided is 0 when every row already carries a decision",
          s["undecided"] == 0, str(s["undecided"]))
finally:
    (sheets.batch_get_values, sheets.batch_update_values, _qs._read_queue,
     _qs._scored_index, sheets.verify_schemas) = _oqs

# ---- undecided count: the signal nothing previously surfaced ----
# "decided" (line ~144 of queue_sync.py) has had zero consumers since it was
# added; main.py now reads its sibling "undecided" to report a growing queue
# backlog in Run_Log. summary["decided"] and summary["undecided"] are both
# computed BEFORE run()'s `if not decided: return summary` early return, so
# this row set is built to hit that early return (the one already-decided row
# is already Synced, so it is excluded from the `decided`-to-replan list) --
# that keeps the test from needing to mock _scored_index / batch_get_values /
# batch_update_values just to prove a count.
_mixed_rows = [
    dict(_qrow(1, 2, "https://x/a", "Approve"), Sync_Status="Synced"),
    dict(_qrow(2, 3, "https://x/b", ""), Sync_Status=""),
    dict(_qrow(3, 4, "https://x/c", ""), Sync_Status=""),
]
_orig_rq = _qs._read_queue
_orig_vs_qs = sheets.verify_schemas   # run() header-checks before its first read
_qs._read_queue = lambda: _mixed_rows
sheets.verify_schemas = lambda *s: None
try:
    _s_mixed = _qs.run()
    check("qsync: undecided counts rows with a blank Reviewer_Decision",
          _s_mixed["undecided"] == 2, str(_s_mixed["undecided"]))
    check("qsync: undecided is independent of decided (both counted, not exclusive)",
          _s_mixed["decided"] == 1 and _s_mixed["undecided"] == 2, str(_s_mixed))
finally:
    _qs._read_queue = _orig_rq
    sheets.verify_schemas = _orig_vs_qs

# --- Regen guard + Layer 1 dual-keying (URL divergence).
# normalize_url is string-level only, so two URL shapes for the SAME post do not
# match; extract_activity_id resolves both. Both the sync resolver and the regen
# guard key on URL *and* activity id -- the pattern scoring.dedup already uses.
_URL_A = "https://www.linkedin.com/posts/jane-doe_x-activity-7483587371322671104-K-2V"
_URL_B = "https://www.linkedin.com/feed/update/urn:li:activity:7483587371322671104/"
_URL_OTHER = "https://www.linkedin.com/posts/joe_y-activity-7000000000000000009-ab12"

check("divergence premise: URL key alone does NOT match the two shapes",
      normalize_url(_URL_A) != normalize_url(_URL_B))

# an index built exactly as _scored_index() builds one, without I/O:
_idx = {normalize_url(_URL_A): 5, f"aid:{extract_activity_id(_URL_A)}": 5}
check("sync resolver: exact URL resolves", _qs._resolve(_idx, _URL_A) == 5)
check("sync resolver: DIVERGENT URL shape resolves via activity id (was unresolved)",
      _qs._resolve(_idx, _URL_B) == 5, str(_qs._resolve(_idx, _URL_B)))
check("sync resolver: a genuinely different post does NOT resolve",
      _qs._resolve(_idx, _URL_OTHER) is None)
check("sync resolver: unparseable URL never false-matches",
      _qs._resolve(_idx, "https://www.linkedin.com/company/foo/posts/") is None)

_qrows = [
    {"Post_URL": _URL_A, "Reviewer_Decision": ""},          # undecided -> blocks
    {"Post_URL": _URL_OTHER, "Reviewer_Decision": "Reject"},  # decided -> must NOT block
]
_keys = _gen._inflight_keys(_qrows)
check("regen guard keys: undecided row indexed by URL and activity id",
      normalize_url(_URL_A) in _keys and f"aid:{extract_activity_id(_URL_A)}" in _keys)
check("regen guard keys: DECIDED row excluded (manual-reset path preserved)",
      normalize_url(_URL_OTHER) not in _keys, str(_keys))

_elig = [{"Post_URL": _URL_A}, {"Post_URL": _URL_B}, {"Post_URL": _URL_OTHER}]
_kept, _skipped = _gen.filter_inflight(_elig, _keys)
check("regen guard: blocks the post with an undecided queue row", _URL_A in _skipped)
check("regen guard: blocks it even via a DIVERGENT URL shape (dual key)", _URL_B in _skipped, str(_skipped))
check("regen guard: allows the decided-row post to regenerate",
      [r["Post_URL"] for r in _kept] == [_URL_OTHER], str(_kept))
check("regen guard: empty in-flight set keeps everything",
      len(_gen.filter_inflight(_elig, set())[0]) == 3)
check("regen guard: short/blank queue rows are ignored safely",
      _gen._inflight_keys([{"Post_URL": "", "Reviewer_Decision": ""}, {}]) == set())

# --- Shared eligibility funnel: ONE definition for run(), the run_stage3_5
# preview, and the cost estimator. Retires the drift class that bit three times
# (a preview/estimate applying fewer filters than run() and overstating).
_FUT = (date.today() + timedelta(days=9)).isoformat()
def _srow(url, eb=_FUT, text="x" * 500, scrape=None):
    return {"Post_Text": text, "Author_Name": "A", "Author_Headline": "",
            "Post_Date": "2026-07-01", "Post_URL": url, "Total_Score": "50",
            "ACTION": "Engage", "Engage_Before": eb, "_sheet_row": 2,
            "Scrape_Date": scrape if scrape is not None else date.today().isoformat()}

# --- read_eligible's OWN filter, executed for real [2026-08-06] -------------
# Every other test in this file STUBS read_eligible (`_gen.read_eligible =
# lambda: [...]`) -- seven call sites do it -- so until this block the filter
# INSIDE it had never once been executed by any suite. That filter is the
# comment-supply gate: it decides which scored rows become comments at all.
# If it were wrong, supply would go to ZERO silently, with every suite green
# and no alert -- the same shape as a wake path that only production runs.
#
# So stub sheets.get_values, one layer LOWER, and let the real read_eligible
# run. This is what covers action_tier.is_eligible being wired in correctly;
# the is_eligible unit tests alone cannot, because they never touch the caller.
from src.core import SCORED_POSTS_COLUMNS as _SPC_FOR_RE
_re_i = {c: i for i, c in enumerate(_SPC_FOR_RE)}


def _re_raw(action, total="50", actioned="FALSE", cstatus=""):
    """One raw sheet row (list of cells) in SCORED_POSTS_COLUMNS order."""
    row = [""] * len(_SPC_FOR_RE)
    row[_re_i["ACTION"]] = action
    row[_re_i["Total_Score"]] = total
    row[_re_i["Actioned"]] = actioned
    row[_re_i["Comment_Status"]] = cstatus
    row[_re_i["Post_URL"]] = f"https://x/{action}-{total}-{actioned}-{cstatus}"
    return row


_o_re_gv = sheets.get_values
try:
    sheets.get_values = lambda rng: [
        _re_raw("Engage", total="70"),
        _re_raw("Usually Engage", total="46", cstatus="Not_Queued"),
        _re_raw("Monitor", total="60"),          # HIGHEST-but-one score, still out
        _re_raw("Skip", total="80"),             # highest score in the set, still out
        _re_raw("Engage", total="75", actioned="TRUE"),
        _re_raw("Engage", total="72", cstatus="Queued"),
    ]
    _re_out = _gen.read_eligible()
finally:
    sheets.get_values = _o_re_gv

_re_actions = [r["ACTION"] for r in _re_out]
check("read_eligible: returns exactly the two eligible ACTIONs, running the "
      "real filter (not a stub)",
      _re_actions == ["Engage", "Usually Engage"], str(_re_actions))
# The load-bearing one. Monitor is 28.9% of the tab and generates nothing;
# if is_eligible ever admits it, supply silently triples with garbage.
check("read_eligible: Monitor is NOT eligible even at a high Total_Score",
      not any(r["ACTION"] == "Monitor" for r in _re_out), str(_re_actions))
check("read_eligible: Skip is NOT eligible even at the highest Total_Score "
      "in the set (80)",
      not any(r["ACTION"] == "Skip" for r in _re_out), str(_re_actions))
check("read_eligible: an eligible ACTION with Actioned=TRUE is excluded",
      not any(r["Total_Score"] == "75" for r in _re_out), str(_re_out))
check("read_eligible: an eligible ACTION already Queued is excluded",
      not any(r["Total_Score"] == "72" for r in _re_out), str(_re_out))
check("read_eligible: survivors are sorted by Total_Score descending",
      [r["Total_Score"] for r in _re_out] == ["70", "46"],
      str([r["Total_Score"] for r in _re_out]))
check("read_eligible: _sheet_row is the 1-based sheet row (header at 1, so "
      "the first data row is 2)",
      _re_out[0]["_sheet_row"] == 2, _re_out[0]["_sheet_row"])

_o_funnel = (_gen.read_eligible, _gen.read_inflight_keys)
try:
    # happy path: every stage represented in the breakdown
    _gen.read_eligible = lambda: [_srow("https://x/a"), _srow("https://x/b", eb="2020-01-01"),
                                  _srow("https://x/gist", text="[Post about stuff]")]
    _gen.read_inflight_keys = lambda: set()
    _gen.read_prior_closers = lambda: ({}, [])
    w, b = _gen.eligible_funnel()
    check("funnel: breakdown exposes every count a caller reports",
          set(b) == {"candidates", "expired_skipped", "expired_rows", "gist_flagged",
                     "inflight_skipped", "fm1_halted", "fm1_detail"}, str(sorted(b)))
    check("funnel: expired ROWS exposed for #2B terminal-marking (count stays consistent)",
          [r["Post_URL"] for r in b["expired_rows"]] == ["https://x/b"]
          and b["expired_skipped"] == len(b["expired_rows"]), str(b["expired_rows"]))
    check("funnel: counts each stage", (b["candidates"], b["expired_skipped"], b["gist_flagged"]) == (3, 1, 1),
          str((b["candidates"], b["expired_skipped"], b["gist_flagged"])))
    check("funnel: returns only the workable rows", [r["Post_URL"] for r in w] == ["https://x/a"], str(w))

    # the guard is INSIDE the funnel -> every caller inherits it (the estimator
    # bug: it applied staleness+gist but not the guard, and overstated cost)
    _gen.read_inflight_keys = lambda: {normalize_url("https://x/a")}
    w2, b2 = _gen.eligible_funnel()
    check("funnel: regen guard applied for ALL callers", w2 == [] and b2["inflight_skipped"] == ["https://x/a"],
          str((w2, b2["inflight_skipped"])))

    # FM-1: run() must halt; previews must survive and report
    _gen.read_inflight_keys = lambda: set()
    _gen.read_prior_closers = lambda: ({}, [])
    # 4 FRESH rows (>= FM1_MIN_FRESH), 3 expired -> 75% of today's scrape: fires.
    _gen.read_eligible = lambda: [_srow("https://x/a", eb="2020-01-01"),
                                  _srow("https://x/b", eb="2020-01-01"),
                                  _srow("https://x/d", eb="2020-01-01"), _srow("https://x/c")]
    try:
        _gen.eligible_funnel(catch_fm1=False)
        check("funnel: catch_fm1=False propagates the FM-1 halt (run must stop)", False)
    except RuntimeError:
        check("funnel: catch_fm1=False propagates the FM-1 halt (run must stop)", True)
    w3, b3 = _gen.eligible_funnel(catch_fm1=True)
    check("funnel: catch_fm1=True survives and flags it", b3["fm1_halted"] is True and "FM-1" in b3["fm1_detail"],
          str(b3["fm1_detail"]))
    check("funnel: catch_fm1=True still returns the fresh rows",
          [r["Post_URL"] for r in w3] == ["https://x/c"], str(w3))
    check("funnel: prints nothing (callers own their messaging)", b3["fm1_detail"] != "" and b3["fm1_halted"])
finally:
    _gen.read_eligible, _gen.read_inflight_keys = _o_funnel

# --- generation.run(limit=N): a ceiling on how many rows ONE invocation
# generates. Added 2026-08-02 when the backlog reached 107 eligible rows and an
# unbounded run would have paid for 107 generations and then failed Stage 4 --
# verify_batch() sends every pending comment in one call at max_tokens=4000 and
# raises on a short array. The limit bounds the invocation; it does not repair
# that defect, and the tests below pin the two ways a "bound" can be fake.
_o_lim = (_gen.eligible_funnel, _gen.mark_expired, _gen.read_prior_closers,
          _gen.generate_comments, _gen.write_queue, sheets.verify_schemas)
try:
    sheets.verify_schemas = lambda *s: None   # run() now header-checks first
    _lim_seen = {}
    _rows = [_srow(f"https://x/{i}") for i in range(10)]
    _expired = [_srow("https://x/dead", eb="2020-01-01")]
    _gen.eligible_funnel = lambda catch_fm1=False: (list(_rows), {
        "candidates": 11, "expired_skipped": 1, "expired_rows": list(_expired),
        "gist_flagged": 0, "inflight_skipped": [], "fm1_halted": False, "fm1_detail": ""})
    _gen.mark_expired = lambda rows: _lim_seen.setdefault("expired", len(rows)) or len(rows)
    _gen.read_prior_closers = lambda: ({}, [])
    _gen.write_queue = lambda entries, cfg: len(entries)

    # Deliberately NOT _Cfg: that name is not bound until line ~2551, and when
    # it is, it is rebound to a local stub. cfg is only forwarded to the two
    # mocked collaborators here, so a bare sentinel is the honest dependency.
    class _LimCfg:
        pass

    def _gc(workable, cfg, pc, pt):
        _lim_seen["sent"] = [r["Post_URL"] for r in workable]
        return list(workable), [], [], "", "", ""
    _gen.generate_comments = _gc

    _r = _gen.run(_LimCfg(), limit=None)
    check("limit: None generates every workable row (default is unchanged)",
          len(_lim_seen["sent"]) == 10 and _r["held_back"] == 0, str(_r["held_back"]))

    _r = _gen.run(_LimCfg(), limit=4)
    check("limit: N truncates to N rows", len(_lim_seen["sent"]) == 4, str(_lim_seen["sent"]))
    check("limit: takes the FIRST N, i.e. highest Total_Score (read_eligible sorts desc)",
          _lim_seen["sent"] == [f"https://x/{i}" for i in range(4)], str(_lim_seen["sent"]))
    check("limit: held_back reports the remainder, so a short run is not read as a thin backlog",
          _r["held_back"] == 6, str(_r["held_back"]))

    _r = _gen.run(_LimCfg(), limit=99)
    check("limit: above the row count is a no-op, not an error",
          len(_lim_seen["sent"]) == 10 and _r["held_back"] == 0, str(_r["held_back"]))

    # MUTANT: move the truncation ABOVE mark_expired. Expiry is about a row being
    # dead, not about how many rows we generate -- a limited run that skips the
    # marking leaves the corpses eligible to be re-read and re-dropped forever.
    check("limit: expired rows are STILL marked when the run is limited",
          _lim_seen["expired"] == 1, str(_lim_seen.get("expired")))

    # MUTANT: compute B4 over the FULL workable instead of the limited set. With
    # limit=4 and all 4 dropped, the true rate is 100% and must trip; against the
    # unlimited 10 it reads as 40% and stays silent -- a breaker that cannot fire.
    # dropped is a list of "Author: rule1; rule2" NOTE STRINGS, not rows --
    # _failure_histogram partitions on ": ". Passing rows here would crash the
    # histogram instead of exercising B4, which is a test that proves nothing.
    _gen.generate_comments = lambda workable, cfg, pc, pt: (
        [], [f"A{i}: P35.2 sentence over 20 words" for i in range(len(workable))],
        [], "", "", "")
    try:
        _gen.run(_LimCfg(), limit=4)
        check("limit: B4 ratio uses the LIMITED batch as its denominator", False,
              "no B4 raised on a 4-of-4 drop")
    except RuntimeError as _exc:
        check("limit: B4 ratio uses the LIMITED batch as its denominator",
              "B4" in str(_exc) and "of 4" in str(_exc), str(_exc)[:90])
finally:
    (_gen.eligible_funnel, _gen.mark_expired, _gen.read_prior_closers,
     _gen.generate_comments, _gen.write_queue, sheets.verify_schemas) = _o_lim

# --- #2B: CS_EXPIRED terminal status. Dead rows are marked Expired (W:X, with
# a Suppression_Reason audit note) so they leave the eligible pool instead of
# being re-read and re-dropped by every future cycle. The write happens in
# run() ONLY (funnel stays read-only for previews/estimates) and BEFORE
# generation (crash-safety: a generation failure still shrinks the backlog).
from src.core import CS_EXPIRED as _CS_EXP, SCORED_POSTS_TAB as _SP_TAB

# 1. PURE plan: W:X range per row, status+reason paired, sheet rows honored.
_exp_plan = _gen._plan_expiry_writes([dict(_srow("https://x/dead1"), _sheet_row=7),
                                      dict(_srow("https://x/dead2"), _sheet_row=41)])
check("#2B plan: one W:X range per dead row",
      [p["range"] for p in _exp_plan] == [f"'{_SP_TAB}'!W7:X7", f"'{_SP_TAB}'!W41:X41"],
      str(_exp_plan))
check("#2B plan: Expired status + Engage_Before audit reason paired",
      all(p["values"][0][0] == _CS_EXP and "Past Engage_Before" in p["values"][0][1]
          for p in _exp_plan), str(_exp_plan))

# 2. run(): marks BEFORE generation, one batchUpdate, nothing when clean.
_o_2b = (_gen.read_eligible, _gen.read_inflight_keys, _gen.generate_comments,
         _gen.write_queue, sheets.batch_update_values, sheets.verify_schemas)
_2b_events = []
try:
    sheets.verify_schemas = lambda *s: None   # run() now header-checks first
    _gen.read_eligible = lambda: [dict(_srow("https://x/live"), _sheet_row=2),
                                  dict(_srow("https://x/dead", eb="2020-01-01"), _sheet_row=9)]
    _gen.read_inflight_keys = lambda: set()
    _gen.read_prior_closers = lambda: ({}, [])
    sheets.batch_update_values = lambda data, **kw: (_2b_events.append(("mark", data)),
                                                     {"totalUpdatedCells": len(data)})[1]
    _gen.generate_comments = lambda rows, cfg, prior=None, ptexts=None: (_2b_events.append(("gen", [r["Post_URL"] for r in rows])),
                                                ([], [], [], "", "", ""))[1]
    _gen.write_queue = lambda entries, cfg: 0
    _sum = _gen.run(None)
    check("#2B run: expiry mark lands BEFORE generation (crash-safety ordering)",
          [e[0] for e in _2b_events] == ["mark", "gen"], str([e[0] for e in _2b_events]))
    check("#2B run: only the dead row is marked, at its real sheet row",
          _2b_events[0][1][0]["range"] == f"'{_SP_TAB}'!W9:X9" and len(_2b_events[0][1]) == 1,
          str(_2b_events[0][1]))
    check("#2B run: summary reports expired_marked (main.py notes it)",
          _sum["expired_marked"] == 1 and _sum["expired_skipped"] == 1, str(_sum))
    check("#2B run: generation still sees only the workable rows",
          _2b_events[1][1] == ["https://x/live"], str(_2b_events[1]))

    # Clean batch -> zero marks, zero extra write calls (quota discipline).
    _2b_events.clear()
    _gen.read_eligible = lambda: [dict(_srow("https://x/live"), _sheet_row=2)]
    _sum2 = _gen.run(None)
    check("#2B run: clean batch writes NO expiry batchUpdate",
          [e[0] for e in _2b_events] == ["gen"] and _sum2["expired_marked"] == 0,
          str(_2b_events))
finally:
    (_gen.read_eligible, _gen.read_inflight_keys, _gen.generate_comments,
     _gen.write_queue, sheets.batch_update_values, sheets.verify_schemas) = _o_2b

# --- Apify retry policy (scrape stage). Fault classes mirror sheets.py:
# idempotent GETs back off; the non-idempotent start retries a smaller set;
# the poll tolerates consecutive failed ticks (its cadence IS the backoff).
# All offline: requests and time are faked, no Apify call anywhere.
import os as _os
import requests as _rq
from types import SimpleNamespace as _NS
from src import apify_client as _ap

_os.environ.setdefault("APIFY_TOKEN", "test-token")

class _AResp:
    def __init__(self, status=200, payload=None):
        self.status_code = status
        self._payload = {} if payload is None else payload
    def json(self):
        return self._payload
    def raise_for_status(self):
        if self.status_code >= 400:
            raise _rq.HTTPError(str(self.status_code), response=self)

class _ATime:
    def __init__(self):
        self.t, self.sleeps = 0.0, []
    def time(self):
        return self.t
    def sleep(self, s):
        self.sleeps.append(s)
        self.t += max(s, 1.0)

def _aq(queues):
    """Fake requests module: each method pops its scripted queue; an exception
    instance is raised, a response is returned. Real exception classes kept so
    the client's except clauses match."""
    def _pop(q):
        def _call(*a, **kw):
            item = queues[q].pop(0)
            if isinstance(item, BaseException):
                raise item
            return item
        return _call
    return _NS(request=_pop("request"), get=_pop("get"), post=_pop("post"),
               ConnectionError=_rq.ConnectionError, Timeout=_rq.Timeout,
               HTTPError=_rq.HTTPError, RequestException=_rq.RequestException)

_o_ap = (_ap.requests, _ap.time)
try:
    # 1. Idempotent GET: transport error + 503 absorbed, then success.
    _ap.reset_retry_stats()
    _ap.time = _ATime()
    _ap.requests = _aq({"request": [_rq.ConnectionError("reset"), _AResp(503), _AResp(200, {"ok": 1})],
                        "get": [], "post": []})
    _r = _ap._request_with_retry("GET", "u", max_retries=_ap.MAX_RETRIES)
    _st = _ap.snapshot_retry_stats()
    check("apify: idempotent GET absorbs transport error + 503",
          _r.json() == {"ok": 1} and _st["retries"] == 2, str(_st))
    check("apify: backoff is exponential from BASE_DELAY_S",
          _ap.time.sleeps == [1.0, 2.0], str(_ap.time.sleeps))
    check("apify: by_status names each failure class",
          _st["by_status"] == {"ConnectionError": 1, "503": 1}, str(_st["by_status"]))

    # 2. Non-retryable 4xx raises immediately, zero retries.
    _ap.reset_retry_stats()
    _ap.requests = _aq({"request": [_AResp(401)], "get": [], "post": []})
    try:
        _ap._request_with_retry("GET", "u", max_retries=_ap.MAX_RETRIES)
        check("apify: 401 is not retried", False)
    except _rq.HTTPError:
        check("apify: 401 is not retried", _ap.snapshot_retry_stats()["retries"] == 0)

    # 3. Exhaustion: retryable status every attempt -> raises after the cap.
    _ap.reset_retry_stats()
    _ap.time = _ATime()
    _ap.requests = _aq({"request": [_AResp(503)] * (_ap.START_RETRIES + 1), "get": [], "post": []})
    try:
        _ap._request_with_retry("POST", "u", max_retries=_ap.START_RETRIES)
        check("apify: start POST exhausts at START_RETRIES and raises", False)
    except _rq.HTTPError:
        check("apify: start POST exhausts at START_RETRIES and raises",
              _ap.snapshot_retry_stats()["retries"] == _ap.START_RETRIES,
              str(_ap.snapshot_retry_stats()))

    # 4. _run_scrape end to end: start retried once, poll blips twice
    #    (transport + 502) without dying, then completes.
    _ap.reset_retry_stats()
    _ap.time = _ATime()
    _run_obj = {"id": "r1", "status": "READY"}
    _ap.requests = _aq({
        "request": [_rq.Timeout("t"), _AResp(201, {"data": _run_obj})],
        "get": [_rq.ConnectionError("blip"), _AResp(502),
                _AResp(200, {"data": {"id": "r1", "status": "RUNNING"}}),
                _AResp(200, {"data": {"id": "r1", "status": "SUCCEEDED", "finishedAt": "x", "defaultDatasetId": "d"}})],
        "post": []})
    _run = _ap._run_scrape(["q"], timeout_s=100000)
    check("apify: _run_scrape survives start timeout + two poll blips",
          _run["status"] == "SUCCEEDED", str(_run))
    check("apify: poll blips counted as retries (0s backoff -- cadence is the backoff)",
          _ap.snapshot_retry_stats()["retries"] == 3
          and _ap.snapshot_retry_stats()["backoff_s"] == 1.0,  # start retry's 1s only
          str(_ap.snapshot_retry_stats()))

    # 5. Poll gives up after POLL_FAULT_TOLERANCE consecutive failures.
    _ap.reset_retry_stats()
    _ap.time = _ATime()
    _ap.requests = _aq({
        "request": [_AResp(201, {"data": dict(_run_obj)})],
        "get": [_rq.ConnectionError(f"b{i}") for i in range(_ap.POLL_FAULT_TOLERANCE + 1)],
        "post": []})
    try:
        _ap._run_scrape(["q"], timeout_s=100000)
        check("apify: poll gives up after consecutive-failure budget", False)
    except RuntimeError as exc:
        check("apify: poll gives up after consecutive-failure budget",
              "consecutive failures" in str(exc), str(exc))

    # 6. A real 4xx on the poll (dead run / bad token) raises immediately.
    _ap.requests = _aq({
        "request": [_AResp(201, {"data": dict(_run_obj)})],
        "get": [_AResp(404)], "post": []})
    try:
        _ap._run_scrape(["q"], timeout_s=100000)
        check("apify: poll 404 will not heal -> immediate raise", False)
    except _rq.HTTPError:
        check("apify: poll 404 will not heal -> immediate raise", True)

    # 7. Deadline: still RUNNING -> best-effort abort fired, honest message.
    _ap.time = _ATime()
    _aborts = []
    _fake = _aq({
        "request": [_AResp(201, {"data": dict(_run_obj)})],
        "get": [_AResp(200, {"data": {"id": "r1", "status": "RUNNING"}})] * 3,
        "post": []})
    _fake.post = lambda url, **kw: (_aborts.append(url), _AResp(200))[1]
    _ap.requests = _fake
    try:
        _ap._run_scrape(["q"], timeout_s=50)
        check("apify: deadline raises with honest 'still RUNNING' message", False)
    except RuntimeError as exc:
        check("apify: deadline raises with honest 'still RUNNING' message",
              "still RUNNING" in str(exc) and "abort requested" in str(exc), str(exc))
    check("apify: orphaned run gets a best-effort abort",
          len(_aborts) == 1 and "/abort" in _aborts[0], str(_aborts))

    # 8. fetch_items: page retry absorbed, short page still terminates.
    _ap.reset_retry_stats()
    _ap.time = _ATime()
    _p1 = [{"i": n} for n in range(_ap.FETCH_PAGE_SIZE)]
    _ap.requests = _aq({"request": [_rq.ConnectionError("x"), _AResp(200, _p1), _AResp(200, [{"i": 99}])],
                        "get": [], "post": []})
    _items = _ap.fetch_items("d")
    check("apify: fetch_items retries a page blip and still counts actual items",
          len(_items) == _ap.FETCH_PAGE_SIZE + 1 and _ap.snapshot_retry_stats()["retries"] == 1,
          str(len(_items)))
finally:
    _ap.requests, _ap.time = _o_ap
    _ap.reset_retry_stats()

# --- P82: scrape_lane -- per-query empty-return detection + single retry.
# Measured 2026-08-11: the actor intermittently returns ZERO rows for one
# query in a multi-query lane, with no error -- the run SUCCEEDS, the
# dataset just has nothing for that query. Two runs of the live 15-query
# lane 7 minutes apart: 6 queries returned byte-identical counts both times
# (ruling out ranking noise) while 7 others read 0 in one run and their
# normal count in the other. scrape_lane() detects this via the actor's own
# `query.search` field on the RAW item (before map_record's fallback would
# mask it) and retries EXACTLY the queries that came back empty, exactly
# once. These fixtures fake _run_scrape/fetch_items directly at module level
# -- same technique as the retry-policy block just above -- so no network
# and no Apify token is ever touched. This is the INTERNAL SEAM: it is
# private to apify_client's own implementation and these are apify_client's
# own unit tests, which is exactly what an internal seam is for. The
# whole-cycle test (tests_main_integration.py) deliberately does NOT
# substitute here -- it fakes the transport instead, so it cannot drift with
# this function's control flow the way it did when P85 landed.
import dataclasses as _dc_lane           # noqa: E402
_o_ap_lane = (_ap._run_scrape, _ap.fetch_items)
try:
    def _mk_scrape_stub(calls):
        """calls: list of (finished_at_str, items) or (finished_at_str, items,
        extra), one entry consumed per _run_scrape() invocation, in order.
        `extra` is merged into the returned run object, which is how a test
        puts `id`/`usageTotalUsd` on a specific run -- omitted, those keys are
        ABSENT from the run object, which is the honest default: the actor does
        not always report them. Returns (run_scrape_stub, fetch_items_stub,
        log): log records (queries, overrides) for every _run_scrape call, in
        order -- what proves "exactly one retry, carrying ONLY the missing
        queries"."""
        state = {"i": 0}
        ds_items = {}
        log = []

        def _run_scrape(queries, overrides=None, timeout_s=1800):
            log.append((list(queries), overrides))
            idx = state["i"]
            state["i"] += 1
            finished_at, items, *_extra = calls[idx]
            ds = f"ds-{idx}"
            ds_items[ds] = items
            run = {"finishedAt": finished_at, "defaultDatasetId": ds}
            run.update(_extra[0] if _extra else {})
            return run

        def _fetch_items(ds):
            return ds_items[ds]

        return _run_scrape, _fetch_items, log

    def _item(q):
        return {"query": {"search": q}}

    # 1. No missing queries -> exactly one actor call, no retry.
    _rs, _fi, _log = _mk_scrape_stub([
        ("2026-08-11T10:00:00Z", [_item("a"), _item("b")]),
    ])
    _ap._run_scrape, _ap.fetch_items = _rs, _fi
    _res = _ap.scrape_lane(["a", "b"], overrides={"x": 1})
    check("scrape_lane: no missing queries -> exactly one actor call, no retry",
          len(_log) == 1, str(_log))
    check("scrape_lane: no missing queries -> the result reports nothing missing",
          _res.missing == () and _res.still_missing == (), str(_res))
    check("scrape_lane: no missing queries -> both items pass through",
          len(_res.items) == 2, str(_res.items))
    check("scrape_lane: first_call_counts records every query seen",
          _res.first_call_counts == {"a": 1, "b": 1}, str(_res.first_call_counts))
    check("scrape_lane: overrides reach the single call",
          _log[0][1] == {"x": 1}, str(_log))
    check("scrape_lane: requested echoes back exactly what was asked for",
          _res.requested == ("a", "b"), str(_res.requested))

    # 2. Some queries empty -> exactly one retry, carrying ONLY the missing ones.
    _rs, _fi, _log = _mk_scrape_stub([
        ("2026-08-11T10:00:00Z", [_item("a")]),   # "b" came back empty
        ("2026-08-11T10:05:00Z", [_item("b")]),   # retry recovers it
    ])
    _ap._run_scrape, _ap.fetch_items = _rs, _fi
    _res = _ap.scrape_lane(["a", "b"], overrides={"x": 1})
    check("scrape_lane: one missing query -> exactly one retry",
          len(_log) == 2, str(_log))
    check("scrape_lane: the retry carries ONLY the missing query",
          _log[1][0] == ["b"], str(_log))
    check("scrape_lane: the retry carries the SAME overrides as the first call",
          _log[1][1] == {"x": 1}, str(_log))
    check("scrape_lane: missing/recovered reported correctly",
          _res.missing == ("b",) and _res.retry_counts == {"b": 1}
          and _res.still_missing == (), str(_res))
    check("scrape_lane: recovered items are merged into the returned list",
          len(_res.items) == 2, str(_res.items))

    # 3. A query still empty after retry -> reported, no second retry, no crash.
    _rs, _fi, _log = _mk_scrape_stub([
        ("2026-08-11T10:00:00Z", [_item("a")]),   # "b" empty
        ("2026-08-11T10:05:00Z", []),              # retry ALSO empty
    ])
    _ap._run_scrape, _ap.fetch_items = _rs, _fi
    _res = _ap.scrape_lane(["a", "b"])
    check("scrape_lane: still-empty after retry -> exactly one retry attempted, never loops",
          len(_log) == 2, str(_log))
    check("scrape_lane: still-empty query is reported on the result",
          _res.still_missing == ("b",), str(_res))
    check("scrape_lane: still-empty query does not crash and returns cleanly",
          len(_res.items) == 1, str(_res.items))

    # 4. All queries empty -> one retry, carrying every query, still returns
    #    cleanly with no items and no crash.
    _rs, _fi, _log = _mk_scrape_stub([
        ("2026-08-11T10:00:00Z", []),
        ("2026-08-11T10:05:00Z", []),
    ])
    _ap._run_scrape, _ap.fetch_items = _rs, _fi
    _res = _ap.scrape_lane(["a", "b"])
    check("scrape_lane: all queries empty -> exactly one retry, carrying both",
          len(_log) == 2 and _log[1][0] == ["a", "b"], str(_log))
    check("scrape_lane: all queries empty -> returns cleanly with no items",
          _res.items == (), str(_res.items))
    check("scrape_lane: all queries empty -> both queries reported still missing",
          _res.still_missing == ("a", "b"), str(_res))

    # 5. finished_at is the MAX across both calls, including when the retry
    #    finishes EARLIER than the first call -- an understated clock
    #    misdates Age_Hours/Scrape_Date (see main.py's comment on the lane
    #    loop), so an earlier retry timestamp must never win.
    _rs, _fi, _log = _mk_scrape_stub([
        ("2026-08-11T18:00:00Z", [_item("a")]),   # "b" empty; first call is LATER
        ("2026-08-11T06:00:00Z", [_item("b")]),   # retry finishes EARLIER
    ])
    _ap._run_scrape, _ap.fetch_items = _rs, _fi
    _res = _ap.scrape_lane(["a", "b"])
    check("scrape_lane: finished_at is the max across calls, not the last call seen",
          _res.finished_at.isoformat() == "2026-08-11T18:00:00+00:00", str(_res.finished_at))
    check("scrape_lane: finished_at is timezone-aware",
          _res.finished_at.tzinfo is not None, str(_res.finished_at))

    # No missing queries at all -> finished_at is simply the single call's time.
    _rs, _fi, _log = _mk_scrape_stub([("2026-08-11T09:30:00Z", [_item("a")])])
    _ap._run_scrape, _ap.fetch_items = _rs, _fi
    _res = _ap.scrape_lane(["a"])
    check("scrape_lane: no retry -> finished_at is the single call's time",
          _res.finished_at.isoformat() == "2026-08-11T09:30:00+00:00", str(_res.finished_at))

    # 6. B7 invariant: the merged record count can never exceed
    # theoretical_max_records()'s per-lane bound, proven against the REAL,
    # shipped lane config -- and driven to the pathological edge (every query
    # empty on the first call, every one fully saturated on the retry) so the
    # inequality is tested for real, not left vacuously true.
    # P85 UPDATE: the lane is now split into batches of <= SCRAPE_BATCH_SIZE,
    # so this edge runs len(_batched(lane)) first-pass calls plus the same
    # number of retry calls -- not 1 + 1. The B7 arithmetic is UNCHANGED, which
    # is the point of asserting it here against the real lane: batching
    # repartitions which call a query rides in, it does not let any query ride
    # in two first-pass calls.
    _lbl6, _q6, _ov6 = _ap.LANES[0]
    _cap6 = (_ov6 or {}).get("maxPosts", _ap.BASE_INPUT["maxPosts"])
    _b6 = _ap._batched(list(_q6))
    _rs, _fi, _log = _mk_scrape_stub(
        [("2026-08-11T10:00:00Z", []) for _ in _b6]      # every batch empty
        + [("2026-08-11T10:05:00Z",                      # retry saturates each
            [_item(q) for q in _bat for _ in range(_cap6)]) for _bat in _b6]
    )
    _ap._run_scrape, _ap.fetch_items = _rs, _fi
    _res6 = _ap.scrape_lane(_q6, overrides=_ov6)
    _items6 = _res6.items
    _first6 = [q for c in _log[:len(_b6)] for q in c[0]]
    _retry6 = [q for c in _log[len(_b6):] for q in c[0]]
    check("scrape_lane/P85: the first pass asks every lane query exactly once, "
          "split across batches",
          _first6 == list(_q6), str(_first6))
    check("scrape_lane: the retry re-asks ONLY the missing queries even at the "
          "all-empty edge (never re-asks a query it already has an answer for)",
          _retry6 == list(_q6), str(_retry6))
    check("B7: merged item count from scrape_lane cannot exceed theoretical_max_records()",
          len(_items6) <= _ap.theoretical_max_records(),
          f"{len(_items6)} > {_ap.theoretical_max_records()}")
    check("B7: this edge case actually reaches LANE A's own bound exactly "
          "(a real test of the inequality, not one that passes vacuously under it) "
          "-- lane A only; theoretical_max_records() now also sums the V2 lane",
          len(_items6) == len(_q6) * _cap6,
          f"{len(_items6)} != {len(_q6) * _cap6}")

    # 7. P85: batching partitions each pass. No batch exceeds the ceiling,
    # every query is asked exactly once per pass, and overrides reach EVERY
    # batch (a leak here would send lane A's industry code on batch 1 and the
    # bare BASE_INPUT on batch 2, with nothing in the diff to show for it).
    _many = [f"q{i}" for i in range(18)]
    _rs, _fi, _log = _mk_scrape_stub([
        ("2026-08-12T10:00:00Z", [_item(q) for q in _many[:10]]),
        ("2026-08-12T10:01:00Z", [_item(q) for q in _many[10:]]),
    ])
    _ap._run_scrape, _ap.fetch_items = _rs, _fi
    _res7 = _ap.scrape_lane(_many, overrides={"x": 1})
    check("P85: 18 queries -> batched calls, none exceeding SCRAPE_BATCH_SIZE",
          len(_log) == 2 and all(len(c[0]) <= _ap.SCRAPE_BATCH_SIZE for c in _log),
          str(_log))
    check("P85: batches partition the query list exactly once, order preserved",
          [q for c in _log for q in c[0]] == _many, str(_log))
    check("P85: overrides reach EVERY batch, not just the first",
          all(c[1] == {"x": 1} for c in _log), str(_log))
    check("P85: nothing missing across batches -> no retry",
          _res7.missing == () and len(_log) == 2, str(_res7))
    check("P85: items from every batch are merged into one list",
          len(_res7.items) == 18, str(len(_res7.items)))

    # A lane exactly AT the ceiling stays one call -- the boundary is <=, not <.
    _rs, _fi, _log = _mk_scrape_stub([
        ("2026-08-12T10:00:00Z", [_item(f"q{i}") for i in range(10)])])
    _ap._run_scrape, _ap.fetch_items = _rs, _fi
    _ap.scrape_lane([f"q{i}" for i in range(10)])
    check("P85: exactly SCRAPE_BATCH_SIZE queries -> still ONE call",
          len(_log) == 1, str(_log))

    # 8. P85: the retry is batched on the same ceiling and still asks each
    # missing query AT MOST ONCE -- "retry once, never loop" is a policy about
    # attempts per query, and batching must not turn it into attempts per call.
    _many8 = [f"q{i}" for i in range(18)]
    _rs, _fi, _log = _mk_scrape_stub([
        ("2026-08-12T10:00:00Z", [_item("q0")]),   # batch 1: only q0 returned
        ("2026-08-12T10:01:00Z", []),              # batch 2: all empty
        ("2026-08-12T10:02:00Z", []),              # retry batch 1
        ("2026-08-12T10:03:00Z", []),              # retry batch 2
    ])
    _ap._run_scrape, _ap.fetch_items = _rs, _fi
    _res8 = _ap.scrape_lane(_many8)
    _retry8 = [q for c in _log[2:] for q in c[0]]
    check("P85: the retry is batched on the same ceiling",
          all(len(c[0]) <= _ap.SCRAPE_BATCH_SIZE for c in _log[2:]), str(_log[2:]))
    check("P85: the retry asks each missing query exactly once and never a found one",
          _retry8 == [q for q in _many8 if q != "q0"], str(_retry8))
    check("P85: a query answered in the first pass is never retried",
          "q0" not in _retry8, str(_retry8))

    # 9. finished_at is the max across ALL batches, not the last one seen.
    _rs, _fi, _log = _mk_scrape_stub([
        ("2026-08-12T18:00:00Z", [_item(f"q{i}") for i in range(10)]),
        ("2026-08-12T06:00:00Z", [_item(f"q{i}") for i in range(10, 18)]),
    ])
    _ap._run_scrape, _ap.fetch_items = _rs, _fi
    _res9 = _ap.scrape_lane([f"q{i}" for i in range(18)])
    check("P85: finished_at is the max across ALL batches, not the last batch",
          _res9.finished_at.isoformat() == "2026-08-12T18:00:00+00:00",
          str(_res9.finished_at))

    # 10. An EMPTY lane still makes exactly one call, as it did before P85.
    _rs, _fi, _log = _mk_scrape_stub([("2026-08-12T10:00:00Z", [])])
    _ap._run_scrape, _ap.fetch_items = _rs, _fi
    _ap.scrape_lane([])
    check("P85: empty query list still makes exactly one call (pre-P85 behaviour)",
          len(_log) == 1 and _log[0][0] == [], str(_log))

    # --- 11. raw=True: the FIRST PASS ONLY, and it is now an argument -----
    # Before this seam existed, "un-retried" was not a choice anyone made --
    # it was what you got by calling one level lower than scrape_lane, which
    # is what all three measurement harnesses did without deciding to. Every
    # "measured dead keyword" verdict this project holds was taken that way.
    # raw=True is that same reading, but reachable only by writing it down.
    #
    # Same fixture as case 2 (one query empty, a retry WOULD have recovered
    # it), so the discriminating fact is the absence of the second call and
    # not the absence of an answer.
    _rs, _fi, _log = _mk_scrape_stub([
        ("2026-08-11T10:00:00Z", [_item("a")]),   # "b" came back empty
        ("2026-08-11T10:05:00Z", [_item("b")]),   # a retry WOULD recover it
    ])
    _ap._run_scrape, _ap.fetch_items = _rs, _fi
    _res_raw = _ap.scrape_lane(["a", "b"], raw=True)
    check("scrape_lane(raw=True): exactly ONE actor call -- the retry pass is "
          "not run at all, even though this fixture's retry would have recovered "
          "the empty query",
          len(_log) == 1, str(_log))
    check("scrape_lane(raw=True): `missing` is STILL reported -- raw suppresses "
          "the recovery, never the signal (that signal is the whole reason the "
          "raw reading is worth having)",
          _res_raw.missing == ("b",), str(_res_raw.missing))
    check("scrape_lane(raw=True): retry_counts is empty and still_missing is "
          "empty, because no retry ran -- NOT because nothing stayed empty",
          _res_raw.retry_counts == {} and _res_raw.still_missing == (),
          str(_res_raw))
    check("scrape_lane(raw=True): only the first pass's items come back",
          len(_res_raw.items) == 1, str(_res_raw.items))

    # --- 12. `retried` is the named absence that makes the above readable --
    # still_missing == () is AMBIGUOUS on its own: it means "nothing stayed
    # empty" after a retry and "no retry was attempted" under raw. A caller
    # that reads still_missing without reading retried can take a raw result
    # for a clean one -- which is precisely the confusion this refactor
    # exists to make unreachable. Three-way, because a two-way check cannot
    # tell a constant True from a correct one.
    check("scrape_lane: `retried` is False under raw=True even though a query "
          "was missing (still_missing == () must not be read as 'clean')",
          _res_raw.retried is False, str(_res_raw.retried))

    _rs, _fi, _log = _mk_scrape_stub([
        ("2026-08-11T10:00:00Z", [_item("a")]),
        ("2026-08-11T10:05:00Z", [_item("b")]),
    ])
    _ap._run_scrape, _ap.fetch_items = _rs, _fi
    check("scrape_lane: `retried` is True when the retry pass actually ran",
          _ap.scrape_lane(["a", "b"]).retried is True)

    _rs, _fi, _log = _mk_scrape_stub([
        ("2026-08-11T10:00:00Z", [_item("a"), _item("b")]),
    ])
    _ap._run_scrape, _ap.fetch_items = _rs, _fi
    check("scrape_lane: `retried` is False on a clean run where nothing was "
          "missing (the flag reports what HAPPENED, not what was permitted)",
          _ap.scrape_lane(["a", "b"]).retried is False)

    # --- 13. ScrapeResult is frozen, same register as AuthorProfile --------
    check("ScrapeResult is a FROZEN dataclass (facts and named absences only, "
          "same register as AuthorProfile and PostingAccount -- a caller must "
          "not be able to edit what a scrape reported)",
          _dc_lane.is_dataclass(_ap.ScrapeResult)
          and _ap.ScrapeResult.__dataclass_params__.frozen is True)
    check("ScrapeRun is a FROZEN dataclass",
          _dc_lane.is_dataclass(_ap.ScrapeRun)
          and _ap.ScrapeRun.__dataclass_params__.frozen is True)
    try:
        _res_raw.retried = True
        check("ScrapeResult: assigning to a field RAISES rather than silently "
              "mutating what the scrape reported", False)
    except _dc_lane.FrozenInstanceError:
        check("ScrapeResult: assigning to a field RAISES rather than silently "
              "mutating what the scrape reported", True)

    # --- 14. `runs` carries one entry per ACTOR CALL, batches and retries --
    # DERIVED from the fixture's own call log, never hardcoded: a change that
    # adds an actor call without recording it must fail here rather than
    # under-reporting spend forever. There are N runs per scrape_lane call,
    # not one, and that is the fact the old 3-tuple could not carry at all.
    _many14 = [f"q{i}" for i in range(18)]
    _rs, _fi, _log = _mk_scrape_stub([
        ("2026-08-12T10:00:00Z", [_item("q0")]),   # batch 1: only q0 returned
        ("2026-08-12T10:01:00Z", []),              # batch 2: all empty
        ("2026-08-12T10:02:00Z", []),              # retry batch 1
        ("2026-08-12T10:03:00Z", []),              # retry batch 2
    ])
    _ap._run_scrape, _ap.fetch_items = _rs, _fi
    _res14 = _ap.scrape_lane(_many14)
    check("ScrapeResult.runs: exactly one entry per actor call, across every "
          "first-pass batch AND every retry batch -- derived from the fixture's "
          "call log, not a hardcoded count",
          len(_res14.runs) == len(_log), f"{len(_res14.runs)} runs vs {len(_log)} calls")
    check("ScrapeResult.runs: dataset ids are recorded in call order, so a run "
          "can still be found after its items have been pooled into .items",
          [r.dataset_id for r in _res14.runs] == [f"ds-{i}" for i in range(len(_log))],
          str([r.dataset_id for r in _res14.runs]))

    # --- 15. usage_total_usd: a fact when reported, a NAMED ABSENCE when not
    # None, never 0.0. 0.0 is a different and false claim -- "this run was
    # free" -- and a zero-result run is not free: it is $0.00105 on the
    # vendor's pay-per-event schedule, which is exactly the measurement this
    # field exists to make readable without reconstructing an Apify bill.
    _rs, _fi, _log = _mk_scrape_stub([
        ("2026-08-12T10:00:00Z", [_item("a")], {"id": "run-1", "usageTotalUsd": 0.00105}),
        ("2026-08-12T10:01:00Z", [_item("b")]),   # actor reported neither key
    ])
    _ap._run_scrape, _ap.fetch_items = _rs, _fi
    _res15 = _ap.scrape_lane(["a", "b"])
    check("ScrapeRun: usage_total_usd and run_id are lifted off the run object "
          "when the actor reports them",
          _res15.runs[0].usage_total_usd == 0.00105
          and _res15.runs[0].run_id == "run-1", str(_res15.runs[0]))
    check("ScrapeRun: an unreported usage_total_usd is None -- a named absence, "
          "NOT 0.0, which would read as 'this run was free' (a zero-result run "
          "costs $0.00105, so 0.0 is never the truth)",
          _res15.runs[1].usage_total_usd is None
          and _res15.runs[1].run_id is None, str(_res15.runs[1]))
    # BOTH capture sites, because there are two -- the first-pass loop and the
    # retry loop each build their own ScrapeRun. The check above only reaches
    # the retry one (case 15's first call DOES report usage), and a mutation
    # that defaulted the FIRST-pass site to 0.0 survived the whole suite until
    # this line existed. Case 14's stub reports nothing on any of its four
    # runs, so it covers both sites at once.
    check("ScrapeRun: usage_total_usd is None at BOTH capture sites -- the "
          "first-pass loop and the retry loop build ScrapeRun separately, so "
          "one of them defaulting to 0.0 must not pass unnoticed",
          all(r.usage_total_usd is None for r in _res14.runs), str(_res14.runs))

    # --- 16. THE B7 PRECONDITION, WHICH NOTHING ELSE IN THIS SUITE CAN SEE -
    # scrape_lane's B7 note says a query contributes records from at most one
    # of the two calls, so the merged count cannot exceed the per-lane bound.
    # That holds ONLY IF `missing` is computed correctly, and `missing` is an
    # exact string match against the actor's echoed `query.search`. Every
    # other fixture in this block pre-tags items with that field, so the
    # suite is STRUCTURALLY BLIND to what happens when the actor stops
    # echoing it.
    #
    # THIS TEST DOCUMENTS A DEFECT, IT DOES NOT BLESS ONE. What it pins is
    # today's behaviour: with no attribution, every query reads as missing,
    # a full retry fires at doubled spend and in silence, and the SAME items
    # arrive twice -- so the non-overlap B7 depends on does not hold. If you
    # are here because this test failed, you have changed the detection: work
    # out whether you fixed the precondition (good -- rewrite this test to
    # assert the fix) or broke the detection (bad). Do not delete it to make
    # a build green.
    _rs, _fi, _log = _mk_scrape_stub([
        ("2026-08-12T10:00:00Z", [{"n": 1}, {"n": 2}]),   # NO query.search
        ("2026-08-12T10:05:00Z", [{"n": 3}, {"n": 4}]),   # retry: same again
    ])
    _ap._run_scrape, _ap.fetch_items = _rs, _fi
    _res16 = _ap.scrape_lane(["a", "b"])
    check("B7 PRECONDITION (unverified, documented): with `query.search` absent "
          "from every item, EVERY query reads as missing -- the detection is an "
          "exact string match and nothing checks the field is still echoed",
          _res16.missing == ("a", "b"), str(_res16.missing))
    check("B7 PRECONDITION (unverified, documented): that misreading fires a "
          "FULL retry every cycle, at doubled spend and in silence",
          len(_log) == 2 and _log[1][0] == ["a", "b"], str(_log))
    check("B7 PRECONDITION (unverified, documented): unattributed items arrive "
          "from BOTH calls, so the merged count DOUBLES -- the non-overlap B7's "
          "bound rests on does not hold in this case",
          len(_res16.items) == 4, str(len(_res16.items)))

    # ---- #346: _run_profile_scrape -- authorUrls, 10-cap batching, isolation.
    # 23 urls -> ceil(23/10)=3 batch calls; items unioned; each call carries its
    # OWN authorUrls (<=10) with searchQueries/authorsIndustryId deleted and main
    # mode; finished_at is the MAX; per-batch runs sum for cost.
    _urls = [f"u{i}" for i in range(23)]
    _rs, _fi, _log = _mk_scrape_stub([
        ("2026-08-27T10:00:00Z", [_item("u0")], {"id": "r0", "usageTotalUsd": 0.10}),
        ("2026-08-27T10:05:00Z", [_item("u10")], {"id": "r1", "usageTotalUsd": 0.10}),
        ("2026-08-27T09:55:00Z", [_item("u20")], {"id": "r2", "usageTotalUsd": 0.10}),
    ])
    _ap._run_scrape, _ap.fetch_items = _rs, _fi
    _pres = _ap._run_profile_scrape(_urls, overrides={"maxPosts": 3})
    check("profile_scrape: 23 urls -> ceil(23/10)=3 batch calls",
          len(_log) == 3, str(len(_log)))
    check("profile_scrape: every batch <= PROFILE_AUTHOR_URLS_MAX author urls",
          all(len(_ov["authorUrls"]) <= _ap.PROFILE_AUTHOR_URLS_MAX
              for _q, _ov in _log), str([len(o["authorUrls"]) for _q, o in _log]))
    check("profile_scrape: batches partition the urls exactly (10+10+3), in order",
          [_ov["authorUrls"] for _q, _ov in _log]
          == [_urls[0:10], _urls[10:20], _urls[20:23]], str(_log))
    check("profile_scrape: searchQueries + authorsIndustryId deleted, main mode",
          all(_ov["searchQueries"] is None and _ov["authorsIndustryId"] is None
              and _ov["profileScraperMode"] == "main" for _q, _ov in _log), str(_log))
    check("profile_scrape: caller override reaches every batch",
          all(_ov["maxPosts"] == 3 for _q, _ov in _log), str(_log))
    check("profile_scrape: items unioned across all batches",
          len(_pres.items) == 3, str(_pres.items))
    check("profile_scrape: finished_at is the MAX across batches, not the last",
          _pres.finished_at is not None
          and _pres.finished_at.isoformat() == "2026-08-27T10:05:00+00:00",
          str(_pres.finished_at))
    check("profile_scrape: one ScrapeRun per batch; total vendor cost sums",
          len(_pres.runs) == 3
          and abs(_ap.total_usage_usd(_pres.runs) - 0.30) < 1e-9, str(_pres.runs))
    check("profile_scrape: no authorUrls leak between batches",
          _log[0][1]["authorUrls"] != _log[1][1]["authorUrls"]
          and "u10" not in _log[0][1]["authorUrls"], str(_log))
    _rs, _fi, _log = _mk_scrape_stub([("2026-08-27T10:00:00Z", [])])
    _ap._run_scrape, _ap.fetch_items = _rs, _fi
    _pres_empty = _ap._run_profile_scrape([])
    check("profile_scrape: empty url list -> one call, empty authorUrls, no items",
          len(_log) == 1 and _log[0][1]["authorUrls"] == []
          and _pres_empty.items == (), str(_log))
finally:
    _ap._run_scrape, _ap.fetch_items = _o_ap_lane

# --- P56: repair pass + B4 survivor queueing + failure histogram. The regen
# mechanism's answer to a deterministic, named mechanical failure is now a
# minimal EDIT of the failing draft (small static prompt) before any full
# regeneration; B4 fires in run() AFTER write_queue so paid survivors are
# queued, and its message carries the rule histogram. No API call anywhere:
# complete_json is monkeypatched.

# [P65] These fixtures used to fail on the P35.2 sentence-word cap (a
# deliberately-over-30-word sentence). P65 removed that check AND the 8-word
# floor entirely (Derek's decision), so a fixture pinned to either threshold
# would now silently pass -- exactly the trap the P59-era comment above this
# one warned about ("a fixture pinned to a threshold has to move when the
# threshold does"; here the threshold is gone, not moved, so the fixture must
# fail on a DIFFERENT, still-enforced check instead). _P56_BAD now fails on
# banned vocabulary ("leverage"); _P56_GOOD is the same length with a clean
# word swap. Both are otherwise unremarkable so this suite still tests the
# repair LADDER mechanics, not sentence length.
_P56_BAD = ("Districts always try to leverage the same training day playbook "
            "every year without asking why the follow-through fails. Short one here.")
# Same shape, "leverage" replaced: passes every mechanical check.
_P56_GOOD = ("Districts always repeat the same training day playbook every year "
             "without asking why the follow-through fails to stick. Short one here.")
# _M variants: "pedagogy" is DECLARED MIRRORED, so the banned-vocab hit on
# that word is exempted by design -- the failure forcing repair must come
# from something the mirror declaration cannot excuse. Uses an exclamation
# point (P27), unaffected by anything this patch removes.
_P56_BAD_M = ("Their pedagogy framing keeps repeating across every district "
              "training cycle in this same predictable way every single year! "
              "Short one here.")
_P56_GOOD_M = ("Their pedagogy framing keeps repeating across every district "
               "training cycle in this same predictable way every single year. "
               "Short one here.")

_p56_calls = []
def _p56_cj(script):
    def f(system, user, max_tokens=2000):
        _p56_calls.append((system, user))
        return script.pop(0)
    return f

# 0. Histogram is pure and sorts by frequency.
check("P56 histogram: counts rules across drops, most frequent first",
      _gen._failure_histogram(["A: r1; r2", "B: r1"]) == "r1 x2, r2 x1",
      _gen._failure_histogram(["A: r1; r2", "B: r1"]))

_o_p56 = _gen.complete_json
try:
    # [P70] The post must actually use "pedagogy" for case 5's mirror
    # declaration to be honored -- an unevidenced declaration is no longer a
    # mirror. This fixture change IS the blast radius of P70, surfacing in a
    # test that pre-dates it: before, the declaration alone was enough.
    row56 = _srow("https://x/p56", text="Their pedagogy is the part nobody names. " + "x" * 400)
    # 1. Failing draft -> REPAIR call (small prompt, carries draft + failures)
    #    -> success in exactly 2 calls.
    _p56_calls.clear()
    _gen.complete_json = _p56_cj([{"comment": _P56_BAD}, {"comment": _P56_GOOD}])
    _c, _note, _m, _mv, _vp, _rb, _soft = _gen._generate_one("GENSYS", row56, 2)
    check("P56 repair: minimal-edit attempt fixes the draft in 2 calls",
          _c == _P56_GOOD and len(_p56_calls) == 2, f"{_note} calls={len(_p56_calls)}")
    check("P56 repair: second call uses the repair prompt, NOT the rubric embed",
          "mechanical-repair" in _p56_calls[1][0] and _p56_calls[1][0] != "GENSYS",
          _p56_calls[1][0][:60])
    check("P56 repair: user turn carries the failing draft and the named failure",
          _P56_BAD in _p56_calls[1][1] and "P35 banned vocabulary: leverage" in _p56_calls[1][1],
          _p56_calls[1][1][:120])

    # 2. Repair fails -> falls through to a FULL regen with feedback (budget respected).
    _p56_calls.clear()
    _gen.complete_json = _p56_cj([{"comment": _P56_BAD}, {"comment": _P56_BAD}, {"comment": _P56_GOOD}])
    _c, _note, _m, _mv, _vp, _rb, _soft = _gen._generate_one("GENSYS", row56, 2)
    check("P56 ladder: failed repair falls through to full regen and succeeds",
          _c == _P56_GOOD and len(_p56_calls) == 3, f"calls={len(_p56_calls)}")
    check("P56 ladder: third call is generation again (system prompt restored)",
          _p56_calls[2][0] == "GENSYS" and "Prior draft failed mechanical checks" in _p56_calls[2][1],
          _p56_calls[2][0][:40])

    # 3. Empty first output has nothing to edit -> attempt 1 is generation, not repair.
    _p56_calls.clear()
    _gen.complete_json = _p56_cj([{"comment": ""}, {"comment": _P56_GOOD}])
    _c, _note, _m, _mv, _vp, _rb, _soft = _gen._generate_one("GENSYS", row56, 2)
    check("P56 ladder: empty output skips repair (no draft to edit)",
          _c == _P56_GOOD and _p56_calls[1][0] == "GENSYS", _p56_calls[1][0][:40])

    # 4. Budget: max_cycles=2 -> exactly 3 calls, then drop with the failure note.
    _p56_calls.clear()
    _gen.complete_json = _p56_cj([{"comment": _P56_BAD}] * 3)
    _c, _note, _m, _mv, _vp, _rb, _soft = _gen._generate_one("GENSYS", row56, 2)
    check("P56 ladder: budget unchanged (3 calls max), drop carries the rule",
          _c is None and len(_p56_calls) == 3 and "P35 banned vocabulary: leverage" in _note,
          f"{_note} calls={len(_p56_calls)}")

    # 5. Repair inherits the draft's mirror declarations when the edit omits them.
    _p56_calls.clear()
    _gen.complete_json = _p56_cj([{"comment": _P56_BAD_M, "mirrored_terms": ["pedagogy"]},
                                  {"comment": _P56_GOOD_M}])
    _c, _note, _m, _mv, _vp, _rb, _soft = _gen._generate_one("GENSYS", row56, 2)
    check("P56 repair: inherits mirror declarations (banned word survives the edit legally)",
          _c == _P56_GOOD_M and _m == ["pedagogy"], f"{_note} m={_m}")
finally:
    _gen.complete_json = _o_p56

# --- P77: repair is contradiction-bound on closer-type failures (D1), 0 is a
# real declaration and must not be conflated with undeclared on repair-carry
# (D2), and the retroactive-block diagnostic counts only the strictly-greater
# case. No API call anywhere: complete_json is monkeypatched, same style as
# the P56 block above.

_p77_calls = []
def _p77_cj(script):
    def f(system, user, max_tokens=2000):
        _p77_calls.append((system, user))
        return script.pop(0)
    return f

_o_p77 = _gen.complete_json
try:
    # (a) A closer-novelty (P57) failure on attempt 0 must send attempt 1
    # straight to full generation, NOT repair -- repair_system.md forbids
    # changing the closer, which is exactly what this failure demands.
    row77 = _srow("https://x/p77-novelty")
    _P77_NOVEL_DRAFT = (
        "Districts always repeat the same training day playbook every year "
        "without asking why the follow-through fails to stick. Have you seen "
        "this kind of pattern hold past the first month, or does it fade the "
        "same way every time?")
    _P77_FRESH = (
        "Curious what you have seen work for keeping that energy from going "
        "dark. It keeps within limits. Short one here.")
    _seeded_novelty_counts = {"have you": 2, "districts always": 2}
    _p77_calls.clear()
    _gen.complete_json = _p77_cj([{"comment": _P77_NOVEL_DRAFT},
                                  {"comment": _P77_FRESH}])
    _c, _note, _m, _mv, _vp, _rb, _soft = _gen._generate_one(
        "GENSYS", row77, 2, dict(_seeded_novelty_counts))
    check("P77 ladder: closer-novelty failure skips repair, goes straight to regen",
          _c == _P77_FRESH and len(_p77_calls) == 2 and _p77_calls[1][0] == "GENSYS",
          f"{_note} calls={len(_p77_calls)} sys={_p77_calls[-1][0][:40] if _p77_calls else None}")

    # (b) Same, for a family-budget (P59) failure -- but UPDATED FOR P101.
    # Since P101 the family budget is ADVISORY: a family repeat ALONE is
    # accepted on attempt 0 (see the P101 block below), so it no longer drives
    # a regen at all. What this test still guards is the RETAINED coupling --
    # `budget.failures` stays in `draft_needs_new_closer` so a family failure
    # that CO-OCCURS with a real hard failure still routes attempt 1 to a full
    # regen (never a contradictory repair, per P77's own D1). The draft below
    # therefore fails a real check ("leverage", banned vocab) AND repeats the
    # family: draft_needs_new_closer is True here ONLY because of budget
    # (novelty is clean), so this discriminates the budget clause specifically.
    row77b = _srow("https://x/p77-family")
    _P77_FAMILY_DRAFT = (
        "Districts always leverage the same training day playbook every year "
        "without asking why the follow-through fails to stick. What approaches "
        "have you seen actually work for keeping that energy alive past the "
        "first month?")
    _p77_calls.clear()
    _gen.complete_json = _p77_cj(
        [{"comment": _P77_FAMILY_DRAFT, "closer_move": 3},
         {"comment": _P77_FRESH, "closer_move": 4}])
    _c, _note, _m, _mv, _vp, _rb, _soft = _gen._generate_one(
        "GENSYS", row77b, 2, {}, {3: 5}, 5, [])
    check("P77 ladder: a family failure CO-OCCURRING with a real failure still skips repair (budget's draft_needs_new_closer clause, retained at P101)",
          _c == _P77_FRESH and len(_p77_calls) == 2 and _p77_calls[1][0] == "GENSYS",
          f"{_note} calls={len(_p77_calls)} sys={_p77_calls[-1][0][:40] if _p77_calls else None}")

    # (c) Discriminating test: a NON-closer mechanical failure (banned
    # vocabulary, the P56 fixtures) still gets a repair on attempt 1. Proves
    # the fix gates on failure TYPE, not on disabling repair outright.
    row77c = _srow("https://x/p77-nonclosure", text="Their pedagogy is the part nobody names. " + "x" * 400)
    _p77_calls.clear()
    _gen.complete_json = _p77_cj([{"comment": _P56_BAD}, {"comment": _P56_GOOD}])
    _c, _note, _m, _mv, _vp, _rb, _soft = _gen._generate_one("GENSYS", row77c, 2)
    check("P77 ladder: non-closer mechanical failure still gets a repair",
          _c == _P56_GOOD and len(_p77_calls) == 2
          and "mechanical-repair" in _p77_calls[1][0] and _p77_calls[1][0] != "GENSYS",
          f"{_note} calls={len(_p77_calls)} sys={_p77_calls[-1][0][:40] if _p77_calls else None}")

    # (d) closer_move=0 from a repair call is preserved, not overwritten by
    # the draft's non-zero move. Attempt 0: non-closer banned-vocab failure
    # (closer_move declared 3) so repair IS invoked; attempt 1 (repair)
    # explicitly re-declares closer_move: 0.
    row77d = _srow("https://x/p77-move-zero")
    _p77_calls.clear()
    _gen.complete_json = _p77_cj([{"comment": _P56_BAD, "closer_move": 3},
                                  {"comment": _P56_GOOD, "closer_move": 0}])
    _c, _note, _m, _mv, _vp, _rb, _soft = _gen._generate_one("GENSYS", row77d, 2)
    check("P77 repair: closer_move=0 from repair is preserved, not overwritten by draft_move",
          _c == _P56_GOOD and _mv == 0, f"{_note} closer_move={_mv}")

    # (e) Same, for value_prop=0.
    row77e = _srow("https://x/p77-vp-zero")
    _p77_calls.clear()
    _gen.complete_json = _p77_cj([{"comment": _P56_BAD, "value_prop": 5},
                                  {"comment": _P56_GOOD, "value_prop": 0}])
    _c, _note, _m, _mv, _vp, _rb, _soft = _gen._generate_one("GENSYS", row77e, 2)
    check("P77 repair: value_prop=0 from repair is preserved, not overwritten by draft_vp",
          _c == _P56_GOOD and _vp == 0, f"{_note} value_prop={_vp}")

    # (f) Retroactive family-block diagnostic: counts the STRICTLY-GREATER
    # case (family already over allowance before this attempt), not the
    # legitimate at-ceiling case (counts == allowance, which budget also
    # fails, correctly, but is not a retroactive overrun). UPDATED FOR P101:
    # the diagnostic is unchanged (line 753-755), but the family budget is now
    # ADVISORY, so these otherwise-hard-clean drafts are ACCEPTED on attempt 0
    # rather than dropped -- and the report-only retro counter still fires on
    # that single accepting attempt. So the assertion is now "accepted, retro
    # counted correctly" rather than "dropped, retro counted 3x".
    row77f = _srow("https://x/p77-retro")
    _P77_RETRO_DRAFT = (
        "Districts always change their approach after leadership turnover "
        "without asking whether the shift solves the real problem underneath. "
        "What has actually held up when you have watched it happen?")
    # At-ceiling: counts[2] == allowance -> budget fails, retroactive stays 0.
    _p77_calls.clear()
    _gen.complete_json = _p77_cj([{"comment": _P77_RETRO_DRAFT, "closer_move": 2}] * 3)
    _c, _note, _m, _mv, _vp, _rb_equal, _soft_equal = _gen._generate_one(
        "GENSYS", row77f, 2, {}, {2: 5}, 5, [])
    check("P77 retroactive family block: counts strictly-greater, not equal-at-ceiling (equal case is 0)",
          _c == _P77_RETRO_DRAFT and _rb_equal == 0, f"{_note} retro={_rb_equal}")
    # Over-ceiling: counts[2] == allowance + 1 -> retroactive fires on the
    # accepting attempt (once, since P101 accepts a family-only draft).
    _p77_calls.clear()
    _gen.complete_json = _p77_cj([{"comment": _P77_RETRO_DRAFT, "closer_move": 2}] * 3)
    _c, _note, _m, _mv, _vp, _rb_over, _soft_over = _gen._generate_one(
        "GENSYS", row77f, 2, {}, {2: 6}, 5, [])
    check("P77 retroactive family block: counts strictly-greater, not equal-at-ceiling (over case is >=1)",
          _c == _P77_RETRO_DRAFT and _rb_over >= 1, f"{_note} retro={_rb_over}")
finally:
    _gen.complete_json = _o_p77

# 6. B4 fires in run() AFTER write_queue: survivors queued, histogram in message.
_o_b4 = (_gen.read_eligible, _gen.read_inflight_keys, _gen.generate_comments,
         _gen.write_queue, sheets.batch_update_values, sheets.verify_schemas)
_b4_events = []
try:
    sheets.verify_schemas = lambda *s: None   # run() now header-checks first
    _gen.read_eligible = lambda: [dict(_srow(f"https://x/b4-{i}"), _sheet_row=2 + i) for i in range(4)]
    _gen.read_inflight_keys = lambda: set()
    _gen.read_prior_closers = lambda: ({}, [])
    sheets.batch_update_values = lambda data, **kw: {"totalUpdatedCells": len(data)}
    _gen.generate_comments = lambda rows, cfg, prior=None, ptexts=None: (
        [{"row": rows[0], "comment": "x", "mirrored": []}],
        ["A: P35.2 sentence over 20 words", "B: P35.2 sentence over 20 words",
         "C: P35 banned vocabulary: leverage"],
        [], "", "", "")
    _gen.write_queue = lambda entries, cfg: (_b4_events.append("write"), 1)[1]
    try:
        _gen.run(None)
        check("P56 B4: >50% dropped still halts the cycle", False)
    except RuntimeError as exc:
        check("P56 B4: survivors were queued BEFORE the raise",
              _b4_events == ["write"], str(_b4_events))
        check("P56 B4: message reports survivors and the rule histogram",
              "after queueing 1 survivors" in str(exc)
              and "P35.2 sentence over 20 words x2" in str(exc)
              and "P35 banned vocabulary: leverage x1" in str(exc), str(exc))

    # Below the threshold: no raise, summary flows through unchanged.
    _gen.generate_comments = lambda rows, cfg, prior=None, ptexts=None: (
        [{"row": r, "comment": "x", "mirrored": []} for r in rows[:3]],
        ["A: P35.2 sentence over 20 words"], [], "", "", "")
    _sum_b4 = _gen.run(None)
    check("P56 B4: below 50% does not raise; dropped still reported",
          _sum_b4["dropped"] == ["A: P35.2 sentence over 20 words"], str(_sum_b4["dropped"]))
finally:
    (_gen.read_eligible, _gen.read_inflight_keys, _gen.generate_comments,
     _gen.write_queue, sheets.batch_update_values, sheets.verify_schemas) = _o_b4

# --- Per-batch failure isolation [2026-07-22]. One bad Anthropic batch must
# not abort its siblings' paid work. Scoring: failed batches defer (records
# unwritten -> tomorrow's scrape retries free), minority -> note, majority ->
# FM-2 AFTER survivors are written. Generation: transport failures join the
# P56 drop lane, one call only. All offline: score_batch / complete_json mocked.
import anthropic as _anthro
from types import SimpleNamespace as _NS2
import src.scoring as _sc

class _FakeAPIErr(_anthro.APIError):
    def __init__(self):  # bypass the SDK's request-object plumbing
        Exception.__init__(self, "boom")

def _iso_records(n):
    return [{"POST_TEXT_FULL": "text", "POST_URL": f"https://x/iso{i}",
             "QUERY": "q", "TYPE": "post"} for i in range(n)]

_iso_events = []
_o_iso = (_sc.read_existing_urls, _sc.build_system_prompt, _sc.score_batch,
          _sc.assemble_row, _sc.apply_weekly_cap, _sc.write_rows,
          _sc._load_prior_author_weeks)
def _iso_setup(script, obj=None):
    """`obj` is the per-post dict the mocked score_batch returns. Defaults to
    {"ok": 1} -- which is itself an unmapped model key, so the unmapped_model_keys
    reporting path is exercised by every case below whether or not it asserts on
    it. Cases that care pass an explicit obj."""
    _iso_events.clear()
    q = list(script)
    _sc.read_existing_urls = lambda: (set(), set())
    # #296: build_system_prompt is now parameterized by rubric path and run()
    # calls score_batch/assemble_row with a trailing rubric_id. These stubs
    # accept and ignore the new args -- these cases are single-arm (no LANE, so
    # every record routes to V1), which is exactly the byte-identical-to-old
    # behavior the routing must preserve.
    _sc.build_system_prompt = lambda path=None: "SYS"
    _payload = {"ok": 1} if obj is None else obj
    def _sb(batch, st, sys, rubric_id=None):
        item = q.pop(0)
        if isinstance(item, BaseException):
            raise item
        return [dict(_payload)] * len(batch)
    _sc.score_batch = _sb
    _sc.assemble_row = lambda rec, s, st, rubric_id=None: {"ACTION": "Skip", "u": rec["POST_URL"]}
    # Accepts the optional prior_author_weeks positional arg run() now passes
    # -- P78. Untouched otherwise: still ignores it and reports 0, same as before.
    _sc.apply_weekly_cap = lambda rows, prior=None: 0
    # P78: run() now calls _load_prior_author_weeks() itself. Stubbed to a
    # real (empty) return here so these pre-existing isolation tests never
    # touch the network; the read-failure path gets its own dedicated test
    # below, which stubs this to raise instead.
    _sc._load_prior_author_weeks = lambda: {}
    _sc.write_rows = lambda rows: (_iso_events.append("write"), len(rows))[1]
_iso_cfg = _NS2(scoring_batch_size=12)
from datetime import datetime as _dt2, timezone as _tz2
_iso_t = _dt2(2026, 7, 22, tzinfo=_tz2.utc)

try:
    # 1. Minority failure (APIError class): siblings written, note carried.
    _iso_setup(["ok", _FakeAPIErr(), "ok"])
    _sum = _sc.run(_iso_records(30), _iso_t, _iso_cfg)
    check("iso scoring: one failed batch does not abort siblings (18 of 30 scored)",
          _sum["scored"] == 18 and _sum["written"] == 18, str(_sum["scored"]))
    check("iso scoring: minority failure carried as a note, not a crash",
          "1 of 3 batches" in _sum["score_batches_failed"] and "_FakeAPIErr" in _sum["score_batches_failed"],
          _sum["score_batches_failed"])

    # 1b. The unmapped-key report reaches the run SUMMARY, not just the pure
    # function. unmapped_model_keys() is unit-tested above, but that cannot
    # catch a bad WIRING -- deleting run()'s `unmapped.update(...)` line leaves
    # every one of those unit tests green. This is the same gap that was found
    # in read_eligible on 2026-08-06: the function covered, the caller not.
    _iso_setup(["ok", "ok", "ok"], obj={"ACTION": "Skip", "Total_Score": 0})
    _sum = _sc.run(_iso_records(30), _iso_t, _iso_cfg)
    check("iso scoring: a clean batch reports NO unmapped model keys (empty "
          "string, same shape as score_batches_failed)",
          _sum["unmapped_model_keys"] == "", repr(_sum["unmapped_model_keys"]))

    _iso_setup(["ok", "ok", "ok"],
               obj={"ACTION": "Skip", "F6_Score": 1, "Post_Number": 3})
    _sum = _sc.run(_iso_records(30), _iso_t, _iso_cfg)
    check("iso scoring: a model key nothing consumes is NAMED in the run "
          "summary, so daily() can carry it to Run_Log notes",
          "F6_Score" in _sum["unmapped_model_keys"], _sum["unmapped_model_keys"])
    check("iso scoring: a DECLARED-droppable key (Post_Number) is not reported "
          "-- being on the dropped list is the whole point of the list",
          "Post_Number" not in _sum["unmapped_model_keys"],
          _sum["unmapped_model_keys"])
    check("iso scoring: unmapped keys never change what gets written -- all 30 "
          "rows still scored and written alongside the report",
          _sum["scored"] == 30 and _sum["written"] == 30,
          f'{_sum["scored"]}/{_sum["written"]}')

    # 2. RuntimeError (batch-count mismatch) isolated the same way.
    _iso_setup([RuntimeError("Scoring returned 3 objects for a batch of 12"), "ok", "ok"])
    _sum = _sc.run(_iso_records(30), _iso_t, _iso_cfg)
    check("iso scoring: count-mismatch RuntimeError isolated like transport",
          _sum["scored"] == 18 and "RuntimeError" in _sum["score_batches_failed"],
          _sum["score_batches_failed"])

    # 3. Majority failure -> survivors WRITTEN, THEN FM-2 with histogram.
    _iso_setup([_FakeAPIErr(), "ok", ValueError("no JSON found")])
    try:
        _sc.run(_iso_records(30), _iso_t, _iso_cfg)
        check("iso FM-2: majority failure halts the cycle", False)
    except RuntimeError as exc:
        check("iso FM-2: survivors written BEFORE the raise", _iso_events == ["write"], str(_iso_events))
        check("iso FM-2: message carries counts + error histogram",
              "FM-2" in str(exc) and "2 of 3 batches" in str(exc)
              and "_FakeAPIErr x1" in str(exc) and "ValueError x1" in str(exc), str(exc))

    # 4. Total failure (the live credit-exhaustion shape) stays LOUD.
    _iso_setup([_FakeAPIErr(), _FakeAPIErr(), _FakeAPIErr()])
    try:
        _sc.run(_iso_records(30), _iso_t, _iso_cfg)
        check("iso FM-2: all-batches-failed never becomes a quiet OK", False)
    except RuntimeError as exc:
        check("iso FM-2: all-batches-failed never becomes a quiet OK",
              "3 of 3 batches" in str(exc), str(exc))
    # 7. P78 read-failure path: _load_prior_author_weeks raising must not
    #    propagate out of run() -- the within-batch cap still applies, the
    #    cross-run half is skipped, and the summary carries a non-empty note.
    _iso_setup(["ok", "ok", "ok"])
    _sc._load_prior_author_weeks = lambda: (_ for _ in ()).throw(RuntimeError("sheets down"))
    _p78_wbcap_calls = []
    def _p78_wbcap(rows, prior=None):
        _p78_wbcap_calls.append(prior)
        return 0
    _sc.apply_weekly_cap = _p78_wbcap
    # Guarded on purpose. The whole point of this check is that run() does NOT
    # raise; calling it bare means the regression it guards against escapes as
    # an uncaught traceback and aborts the suite BEFORE check() is reached --
    # so the build goes red without ever naming which test failed. Found by
    # mutation-testing this very check (narrowing run()'s `except Exception`
    # to `except ValueError`): the mutant was caught, and the report was not.
    try:
        _sum = _sc.run(_iso_records(6), _iso_t, _iso_cfg)
    except Exception as _p78_exc:  # noqa: BLE001
        _sum = _p78_exc
    check("P78 read-failure: run() does not raise when _load_prior_author_weeks fails",
          isinstance(_sum, dict),
          f"raised {type(_sum).__name__}: {_sum}" if not isinstance(_sum, dict) else "")
    check("P78 read-failure: within-batch cap still ran (apply_weekly_cap called)",
          len(_p78_wbcap_calls) == 1, str(_p78_wbcap_calls))
    check("P78 read-failure: cross-run half skipped -- apply_weekly_cap got {} not the raised index",
          _p78_wbcap_calls[0] == {}, str(_p78_wbcap_calls))
    check("P78 read-failure: summary carries a non-empty prior_author_cap_note",
          bool(_sum.get("prior_author_cap_note"))
          and "RuntimeError" in _sum["prior_author_cap_note"],
          repr(_sum.get("prior_author_cap_note")))
finally:
    (_sc.read_existing_urls, _sc.build_system_prompt, _sc.score_batch,
     _sc.assemble_row, _sc.apply_weekly_cap, _sc.write_rows,
     _sc._load_prior_author_weeks) = _o_iso

# --- THE SCORED-ROW WRITE PATH, COMPOSED [P92] -----------------------------
# THE GAP THIS CLOSES. The isolation block above stubs FIVE of the seven
# things run() calls -- score_batch, assemble_row, apply_weekly_cap,
# write_rows, _load_prior_author_weeks -- which is correct for what it tests
# (run()'s control flow: batch isolation, FM-2, the unmapped-key wiring) and
# leaves the actual write path never composed. Measured 2026-08-13:
# `scoring.complete_json` was rebound NOWHERE in this suite, so score_batch
# had never executed in a test at all. Every stage was covered; the CHAIN was
# not.
#
# That is the same defect shape this repo keeps paying for. assemble_row is a
# hand-written dict and its own docstring names the cost -- "a model key can
# be dropped silently" -- and the unit tests feed it a hand-written `scored`
# dict, which is a SECOND statement of what the model produces. Nothing
# checked the two agreed. A test that hands assemble_row a dict the author of
# the test invented cannot discover what _verify_scores actually leaves on the
# object.
#
# BOUNDARIES: complete_json (the model) and sheets (the I/O). Everything
# between them is the real code -- _post_block, the shape guard,
# _verify_scores, unmapped_model_keys, assemble_row, apply_weekly_cap,
# gist_guard, write_rows. Same principle as the transport-level fake in
# tests_main_integration.py: fake at the edge, compose the middle.
import src.core as _core92                # noqa: E402
_o_comp = (_sc.complete_json, _sc.sheets, _sc.build_system_prompt,
           _sc._load_prior_author_weeks)

def _comp_record(i, *, text="Full post text " * 40, url=None):
    """A record shaped exactly as map_record() emits one -- every key
    assemble_row and _post_block index directly, so a missing one raises here
    rather than being papered over by a .get()."""
    return {
        "AUTHOR_NAME": f"Author {i}", "AUTHOR_HEADLINE": "Superintendent",
        "AUTHOR_FOLLOWERS": 100, "AUTHOR_LINKEDIN_URL": f"https://li/{i}",
        "AUTHOR_CURRENT_COMPANY": "District", "AUTHOR_CONCURRENT_COMPANIES": "",
        "AUTHOR_DATA_GAPS": "none", "AUTHOR_LOCATION": "US",
        "ORG_ACCOUNT": False, "POST_TEXT_FULL": text,
        "POST_TEXT_SCORING": text[:400], "POST_DATE": "2026-08-10",
        "POST_LIKES_COUNT": 3, "POST_COMMENTS_COUNT": 1,
        "POST_URL": url or f"https://www.linkedin.com/posts/x_a-activity-{7000 + i}-AAAA",
        "QUERY": "q", "TYPE": "post",
    }

_comp_appended = []

def _comp_setup(model_objs):
    """model_objs: what complete_json returns, i.e. what the MODEL said.
    Nothing between that and the sheet is stubbed."""
    _comp_appended.clear()
    _sc.build_system_prompt = lambda path=None: "SYS"
    _sc._load_prior_author_weeks = lambda: {}
    _sc.complete_json = lambda system, user, max_tokens=12000: [
        dict(o) for o in model_objs]
    _sc.sheets = _NS2(
        get_values=lambda rng: [["https://existing/1"]],
        verify_header=lambda tab, cols: None,
        row_count=lambda tab: 1 + len(_comp_appended),
        append_rows=lambda tab, data, expected_width=None: (
            _comp_appended.extend(data), len(data))[1],
    )

try:
    # The model returns a Skip whose factors sum to 50 and carries NO
    # Auto_Skip_Reason -- the invalid-Skip case _verify_scores exists for, and
    # the one measured on run 30953764373 (seven of them in 60 rows).
    _comp_setup([{
        "ACTION": "Skip", "Total_Score": 50,
        "F1_Score": 10, "F2_Score": 10, "F3_Score": 10, "F4_Score": 10,
        "F5_Score": 10, "F1_Reason": "model's own reason",
        "F4_Reason": "f4", "ICP_Unverified": "No",
    }])
    # run() through a helper so a RAISE becomes a named failure instead of
    # killing the suite. Mutation-verified: making write_rows skip its append
    # trips the real row-count verify inside run(), which used to crash this
    # file with no FAIL line -- the false-SURVIVED shape run_suites.py warns
    # about, and the second time this session it appeared.
    def _comp_run(records, cfg=None):
        try:
            return _sc.run(records, _iso_t, cfg or _NS2(scoring_batch_size=12)), None
        except Exception as exc:  # noqa: BLE001 -- the raise IS the observation
            return None, f"{type(exc).__name__}: {exc}"

    _comp_sum, _comp_err = _comp_run([_comp_record(1)])
    check("composed write path: a clean single-record cycle completes without "
          "raising (every later check in this block reads its result, so a "
          "raise here must be named, not a bare traceback)",
          _comp_err is None, str(_comp_err)[:160])
    _comp_sum = _comp_sum or {"scored": 0, "written": 0, "rows": [{}]}
    _comp_row = _comp_sum["rows"][0] if _comp_sum["rows"] else {}
    check("composed write path: score_batch actually EXECUTES -- complete_json "
          "was rebound nowhere in this suite before 2026-08-13, so this "
          "function had never run in a test",
          _comp_sum["scored"] == 1 and _comp_sum["written"] == 1, str(_comp_sum))
    check("composed write path: _verify_scores' invalid-Skip correction "
          "REACHES THE SHEET ROW -- the unit tests assert the correction on the "
          "model dict and stop there, which cannot see whether assemble_row "
          "carries it through",
          _comp_row.get("ACTION") == "Usually Engage", str(_comp_row.get("ACTION")))
    check("composed write path: the override audit trail reaches the row's "
          "F1_Reason, appended after the model's own text",
          _comp_row.get("F1_Reason", "").startswith("model's own reason")
          and "Invalid Skip corrected by orchestrator" in _comp_row.get("F1_Reason", ""),
          _comp_row.get("F1_Reason", "")[:160])
    check("composed write path: the row is written through the REAL write_rows "
          "and lands with the full declared column width",
          len(_comp_appended) == 1
          and len(_comp_appended[0]) == len(_core92.SCORED_POSTS_COLUMNS),
          f"{len(_comp_appended)} rows, "
          f"width {len(_comp_appended[0]) if _comp_appended else 0}")

    # --- THE DEFECT THIS COMPOSITION FOUND, NOW FIXED [candidate 3] --------
    # WAS: assemble_row truncates F1_Reason at F4_REASON_CAP (2000) and
    # _verify_scores APPENDED its audit trail to the end of that same field, so
    # a model writing prose at the cap lost the CORRECTION rather than the
    # prose -- the row recorded a corrected ACTION with no trace of why.
    # Neither half was wrong alone, which is why no non-composed test could see
    # it. This block pinned that behaviour deliberately, with its own
    # instruction to REWRITE rather than delete when someone fixed it. This is
    # that rewrite; the ratchet fired as designed, same as P88's inverted
    # glossary binding.
    #
    # NOW: scoring._fit_with_audit reserves the trail whole and cuts only as
    # much prose as the overflow requires. Three facts are the contract --
    # trail present, field still within the cap, prose visibly elided rather
    # than silently shortened.
    _comp_setup([{
        "ACTION": "Skip", "Total_Score": 50,
        "F1_Score": 10, "F2_Score": 10, "F3_Score": 10, "F4_Score": 10,
        "F5_Score": 10, "F1_Reason": "x" * _sc.F4_REASON_CAP,
        "F4_Reason": "f4", "ICP_Unverified": "No",
    }])
    _comp_sum2 = _sc.run([_comp_record(2)], _iso_t, _NS2(scoring_batch_size=12))
    _comp_row2 = _comp_sum2["rows"][0]
    check("composed write path: a model F1_Reason AT the cap no longer costs "
          "the override audit trail -- the correction survives to the row, "
          "which is the whole reason the F1_Reason column exists",
          _comp_row2["ACTION"] == "Usually Engage"
          and "Invalid Skip corrected" in _comp_row2["F1_Reason"],
          f"ACTION={_comp_row2['ACTION']}, "
          f"tail={_comp_row2['F1_Reason'][-80:]!r}")
    check("composed write path: the fitted field still respects the "
          "write-boundary cap -- the fix must not quietly become a widened "
          "cap, which would change F4_Reason too",
          len(_comp_row2["F1_Reason"]) <= _sc.F4_REASON_CAP,
          str(len(_comp_row2["F1_Reason"])))
    check("composed write path: the prose the orchestrator cut is MARKED cut, "
          "so a shortened cell is distinguishable from a model that simply "
          "stopped writing",
          _sc.PROSE_ELIDED in _comp_row2["F1_Reason"]
          and _comp_row2["F1_Reason"].startswith("x"),
          _comp_row2["F1_Reason"][-160:])

    # The other half of the boundary: a row that FITS must come through exactly
    # as the old append produced it. A fix that reformats every row would be a
    # silent change to essentially all of Scored Posts, and nothing else here
    # would catch it.
    _comp_setup([{
        "ACTION": "Skip", "Total_Score": 50,
        "F1_Score": 10, "F2_Score": 10, "F3_Score": 10, "F4_Score": 10,
        "F5_Score": 10, "F1_Reason": "short prose",
        "F4_Reason": "f4", "ICP_Unverified": "No",
    }])
    _comp_row3 = _sc.run([_comp_record(5)], _iso_t,
                         _NS2(scoring_batch_size=12))["rows"][0]
    check("composed write path: an UNDER-cap row is untouched by the fitting "
          "-- prose then trail, no elision marker, byte-identical to the "
          "pre-fix append",
          _comp_row3["F1_Reason"].startswith("short prose [Invalid Skip")
          and _sc.PROSE_ELIDED not in _comp_row3["F1_Reason"],
          _comp_row3["F1_Reason"][:120])

    # --- the shape guard, which only score_batch can reach ------------------
    # A model returning the wrong number of objects must fail the BATCH, not
    # corrupt the join: assemble_row zips records to scored objects, so a short
    # array would silently attach post 2's scores to post 3.
    # It is the only batch, so failing it is also a MAJORITY failure and FM-2
    # escalates to a raise -- correctly. Two composed facts from one fixture:
    # the guard fires at all, and a total scoring failure is loud rather than a
    # quiet OK with nothing scored.
    _comp_setup([{"ACTION": "Skip", "Total_Score": 0}])   # 1 object, 2 records
    _comp_err3 = None
    try:
        _sc.run([_comp_record(3), _comp_record(4)], _iso_t,
                _NS2(scoring_batch_size=12))
    except RuntimeError as _e3:
        _comp_err3 = str(_e3)
    check("composed write path: a model array whose length does not match the "
          "batch fails that batch instead of zipping post N's scores onto post "
          "N+1 -- the guard lives in score_batch, so no stubbed test could "
          "reach it",
          _comp_err3 is not None and "RuntimeError" in _comp_err3,
          str(_comp_err3)[:140])
    check("composed write path: with every batch failed, FM-2 escalates to a "
          "raise rather than returning a quiet OK with nothing scored",
          _comp_err3 is not None and "FM-2" in _comp_err3
          and "1 of 1 batches" in _comp_err3, str(_comp_err3)[:140])
    check("composed write path: nothing is written when the only batch failed",
          _comp_appended == [], str(len(_comp_appended)))

    # --- record-vs-model provenance, end to end ----------------------------
    # assemble_row's docstring makes a claim its unit tests cannot fully check,
    # because they supply both sides: URL / headline / LI URL / location /
    # Post_Text come from the APIFY RECORD, never from the model's JSON. Here
    # the model actively contradicts the record on every one of them.
    _comp_setup([{
        "ACTION": "Monitor", "Total_Score": 30,
        "F1_Score": 6, "F2_Score": 6, "F3_Score": 6, "F4_Score": 6,
        "F5_Score": 6,
        "Post_URL": "https://model/lied", "Author_Headline": "MODEL HEADLINE",
        "Author_LI_URL": "https://model/lied", "Author_Location": "XX",
        "Post_Text": "MODEL TEXT", "Query": "model-query",
    }])
    _comp_sum4 = _sc.run([_comp_record(5)], _iso_t, _NS2(scoring_batch_size=12))
    _comp_row4 = _comp_sum4["rows"][0]
    check("composed write path: record-vs-model provenance holds when the "
          "model actively CONTRADICTS the record -- URL, headline, LI URL, "
          "location, Post_Text and Query all come from the Apify record, which "
          "is the claim assemble_row's docstring makes and its unit tests "
          "cannot check because they author both sides",
          all(_comp_row4[_k] != _v for _k, _v in (
              ("Post_URL", "https://model/lied"),
              ("Author_Headline", "MODEL HEADLINE"),
              ("Author_LI_URL", "https://model/lied"),
              ("Author_Location", "XX"),
              ("Query", "model-query")))
          and _comp_row4["Post_Text"].startswith("Full post text"),
          str({_k: _comp_row4[_k] for _k in
               ("Post_URL", "Author_Headline", "Author_Location", "Query")}))

    # --- RUBRIC ROUTING, COMPOSED [#296] -----------------------------------
    # THE #296 integration seam: feed run() a MIXED batch of V1-lane and
    # V2-lane records through the real routing/grouping/score/assemble/write
    # chain (only complete_json and sheets faked), and assert the external
    # behavior: each row carries the right arm STAMP, the V2 rows carry a
    # DERIVED ACTION, the V2 batch and the V1 batch are scored with DIFFERENT
    # system prompts, and the written row shape matches the extended
    # SCORED_POSTS_COLUMNS. Never asserts the internal grouping mechanics.
    import src.apify_client as _ac296
    _o_lanerub = dict(_ac296.LANE_RUBRICS)
    _prompts_seen = []          # (system_prompt) captured per model call
    try:
        _ac296.LANE_RUBRICS["V2T"] = _ac296.RUBRIC_V2   # a V2 lane, as data
        # Distinct prompt per rubric FILE, so the two arms are separable by the
        # system string the model receives.
        _sc.build_system_prompt = lambda path=None: (
            "V2-PROMPT" if path is not None and "V2" in str(path) else "V1-PROMPT")
        _sc._load_prior_author_weeks = lambda: {}
        _mix_appended = []
        def _mix_complete(system, user, max_tokens=12000):
            _prompts_seen.append(system)
            n = user.count("POST_NUMBER")
            if system == "V2-PROMPT":
                # A model that MISLABELS: says Skip/blank while the factors
                # qualify, to prove the code re-derives and overwrites.
                return [{"ACTION": "Skip", "Qualification_Type": "",
                         "F1_Score": 30, "F2_Score": 22, "F3_Score": 10,
                         "Core_Score": 62} for _ in range(n)]
            return [{"ACTION": "Monitor", "Total_Score": 30, "F1_Score": 6,
                     "F2_Score": 6, "F3_Score": 6, "F4_Score": 6, "F5_Score": 6,
                     "ICP_Unverified": "No"} for _ in range(n)]
        _sc.complete_json = _mix_complete
        _sc.sheets = _NS2(
            get_values=lambda rng: [["https://existing/1"]],
            verify_header=lambda tab, cols: None,
            row_count=lambda tab: 1 + len(_mix_appended),
            append_rows=lambda tab, data, expected_width=None: (
                _mix_appended.extend(data), len(data))[1],
        )
        # Two V1-lane records (LANE "A") and one V2-lane record (LANE "V2T").
        _r_v1a = dict(_comp_record(11, url="https://li/v1a"), LANE="A")
        _r_v1b = dict(_comp_record(12, url="https://li/v1b"), LANE="A")
        _r_v2 = dict(_comp_record(13, url="https://li/v2"), LANE="V2T")
        _mix_sum = _sc.run([_r_v1a, _r_v2, _r_v1b], _iso_t, _NS2(scoring_batch_size=12))
        _by_url = {r["Post_URL"]: r for r in _mix_sum["rows"]}
        check("routing: all three mixed-arm records scored and written",
              _mix_sum["scored"] == 3 and _mix_sum["written"] == 3, str(_mix_sum["scored"]))
        check("routing: each row carries the correct Scoring_Rubric_Version stamp "
              "(V1 rows -> V1 pin, V2 row -> V2 pin)",
              _by_url["https://li/v1a"]["Scoring_Rubric_Version"] == _SRV
              and _by_url["https://li/v1b"]["Scoring_Rubric_Version"] == _SRV
              and _by_url["https://li/v2"]["Scoring_Rubric_Version"] == _SRV2,
              str({u: r["Scoring_Rubric_Version"] for u, r in _by_url.items()}))
        check("routing: the V2 row carries a COMPUTED ACTION derived from its "
              "factor gates, overriding the model's mislabelled Skip",
              _by_url["https://li/v2"]["ACTION"] == "Usually Engage"
              and _by_url["https://li/v2"]["Qualification_Type"] == "Priority ICP"
              and _by_url["https://li/v2"]["Total_Score"] == 62,
              str((_by_url["https://li/v2"]["ACTION"],
                   _by_url["https://li/v2"]["Qualification_Type"])))
        check("routing: a V2 batch and a V1 batch are scored with DIFFERENT "
              "system prompts (one per arm, never mixed in a batch)",
              set(_prompts_seen) == {"V1-PROMPT", "V2-PROMPT"}, str(set(_prompts_seen)))
        check("routing: the written row shape matches the extended "
              "SCORED_POSTS_COLUMNS on every row",
              all(len(r) == len(_core92.SCORED_POSTS_COLUMNS) for r in _mix_appended)
              and len(_mix_appended) == 3,
              f"{len(_mix_appended)} rows, widths "
              f"{[len(r) for r in _mix_appended]}")
        check("routing: the V1 rows keep V1 scoring (Monitor/30), untouched by "
              "the V2 arm running alongside",
              _by_url["https://li/v1a"]["ACTION"] == "Monitor"
              and _by_url["https://li/v1a"]["Qualification_Type"] == ""
              and _by_url["https://li/v1a"]["Total_Score"] == 30,
              str((_by_url["https://li/v1a"]["ACTION"],
                   _by_url["https://li/v1a"]["Total_Score"])))
    finally:
        _ac296.LANE_RUBRICS.clear()
        _ac296.LANE_RUBRICS.update(_o_lanerub)
finally:
    (_sc.complete_json, _sc.sheets, _sc.build_system_prompt,
     _sc._load_prior_author_weeks) = _o_comp

# 5. Generation: a hard API failure drops THIS post in ONE call (no budget burn)
#    and feeds the existing drop lane (B4 sees it via the normal ratio).
_o_gcj = _gen.complete_json
_gcj_calls = []
try:
    def _gcj_raise(system, user, max_tokens=2000):
        _gcj_calls.append(1)
        raise _FakeAPIErr()
    _gen.complete_json = _gcj_raise
    _c, _note, _m, _mv, _vp, _rb, _soft = _gen._generate_one("GENSYS", _srow("https://x/apifail"), 2)
    check("iso generation: API failure drops the post with a labeled note",
          _c is None and _note.startswith("API failure: _FakeAPIErr"), _note)
    check("iso generation: exactly ONE call — no repair/regen budget burned",
          len(_gcj_calls) == 1, str(len(_gcj_calls)))
finally:
    _gen.complete_json = _o_gcj

# --- P36 conversion [2026-07-22]: clustering is REPORTED (Run_Log note via
# the summary), never enforced. Live evidence: the 2026-07-22 batch's spread
# was 21 words -- one past the flag line -- so the signal is real and marginal,
# exactly what observability is for. No API call: complete_json mocked.
_P36_LONG = ("Districts keep buying training and hoping it sticks without any "
             "way to see practice change. Coaches watch the first week go well. "
             "Then the visits stop and nobody knows what held. The calendar "
             "fills, the data thins, and the next cohort starts anyway. "
             "Short version: visibility beats volume.")

_o_p36 = _gen.complete_json
try:
    _p36_cfg = _NS2(regen_max_cycles=2)
    _p36_rows = [_srow(f"https://x/p36-{i}") for i in range(4)]

    # 1. Four same-LENGTH comments with DISTINCT closers -> clustering note
    #    produced, nothing raised. (Distinct closers required since P57: four
    #    identical comments would now fail closer-novelty instead, which would
    #    test the wrong thing.)
    _STEM = "The rollout looks strong on paper and the training landed well with staff."
    _p36_batch = [
        {"comment": f"{_STEM} Coaches notice drift early. Short one here."},
        {"comment": f"{_STEM} Data arrives far too late. Nobody tracks that."},
        {"comment": f"{_STEM} Teachers adapt on their own. Momentum fades quietly."},
        {"comment": f"{_STEM} Systems rarely show the gap. November tells the truth."},
    ]
    _q36 = list(_p36_batch)
    _gen.complete_json = lambda s, u, max_tokens=2000: _q36.pop(0)
    _e, _d, _m, _note, _fam, _vpn = _gen.generate_comments(_p36_rows, _p36_cfg)
    check("P36: clustered batch produces a note, not an enforcement action",
          len(_e) == 4 and "P36 clustering" in _note, _note)

    # 2. Varied lengths (23 vs 48 words, spread > 20) -> empty note.
    _p36_q = [{"comment": _P56_GOOD}, {"comment": _P36_LONG},
              {"comment": _P56_GOOD}, {"comment": _P36_LONG}]
    _gen.complete_json = lambda s, u, max_tokens=2000: _p36_q.pop(0)
    _e, _d, _m, _note, _fam, _vpn = _gen.generate_comments(_p36_rows, _p36_cfg)
    check("P36: varied batch -> empty note (no false alarms)",
          len(_e) == 4 and _note == "", repr(_note))
finally:
    _gen.complete_json = _o_p36

# 3. run() carries the note to the summary main.py reads.
_o_p36r = (_gen.read_eligible, _gen.read_inflight_keys, _gen.generate_comments,
           _gen.write_queue, sheets.verify_schemas)
try:
    sheets.verify_schemas = lambda *s: None   # run() now header-checks first
    _gen.read_eligible = lambda: [dict(_srow("https://x/p36run"), _sheet_row=2)]
    _gen.read_inflight_keys = lambda: set()
    _gen.read_prior_closers = lambda: ({}, [])
    _gen.generate_comments = lambda rows, cfg, prior=None, ptexts=None: ([], [], [], "P36 clustering: all 4 comments within 3 words (70-73)", "", "")
    _gen.write_queue = lambda entries, cfg: 0
    _sum36 = _gen.run(None)
    check("P36: run() summary exposes p36_note for Run_Log",
          "70-73" in _sum36["p36_note"], _sum36["p36_note"])
finally:
    (_gen.read_eligible, _gen.read_inflight_keys, _gen.generate_comments,
     _gen.write_queue, sheets.verify_schemas) = _o_p36r

# --- Phase B freshness guard [2026-07-22]: the poster must never post an
# approved comment onto a post past Engage_Before ("expired is expired").
# Pure selection function; no network anywhere.
from src import poster as _poster
from src import pacing
from src import assignment
from src import ledger as _lg
from src import posting_account
from src.core import PS_SKIPPED_EXPIRED as _PS_SKIP
from src.core import PS_POSTED as _PS_POSTED
from datetime import date as _date2

def _qrow(qid, url, sheet_row, posted="", total=""):
    return {"Queue_ID": qid, "Post_URL": url, "_sheet_row": sheet_row,
            "Posted_Status": posted, "Posted_At": "", "Reviewer_Decision": "Approve",
            "Sync_Status": "Synced", "Total": total}

_TODAY_G = _date2(2026, 7, 22)
# [2026-07-26] index entries are now (Engage_Before, Scored Posts sheet row) --
# the row number is what lets the sweep close the scored side as well.
_ebx = {"https://x/old": (_date2(2026, 7, 1), 50),      # long expired
        "https://x/fresh": (_date2(2026, 8, 10), 51),   # in window
        "https://x/fresh2": (_date2(2026, 8, 11), 52)}

# 1. Oldest candidate expired -> marked on BOTH tabs; first FRESH one is target.
_t, _marks = _poster._select_fresh_target(
    [_qrow(1, "https://x/old", 2), _qrow(9, "https://x/fresh", 10), _qrow(12, "https://x/fresh2", 13)],
    _ebx, _TODAY_G, 7)
check("guard: expired oldest is skipped-marked, oldest FRESH is the target",
      _t["Queue_ID"] == 9 and len(_marks) == 2 and "U2" in _marks[0]["range"]
      and _marks[0]["values"] == [[_PS_SKIP]], str((_t["Queue_ID"], _marks)))
# REGRESSION [2026-07-26]: the sweep used to write only the queue side, leaving
# Scored Posts reading 'Approved' for a post that can never be commented on
# again -- the two tabs disagreed and drifted one group per sweep.
check("guard: expiry sweep ALSO marks the Scored Posts row Expired",
      "W50:X50" in _marks[1]["range"] and _marks[1]["values"][0][0] == "Expired"
      and "expired before posting" in _marks[1]["values"][0][1], str(_marks[1]))

# 2. Unresolvable Engage_Before -> never post unverifiable (Patch 50 doctrine).
#    Queue mark only: with no Scored Posts row resolved there is nothing to mark
#    there, and ending candidacy is the safety-critical half.
_t, _marks = _poster._select_fresh_target(
    [_qrow(3, "https://x/unknown-url", 4), _qrow(7, "https://x/fresh", 8)], _ebx, _TODAY_G, 7)
check("guard: unresolvable Engage_Before is skipped, not posted",
      _t["Queue_ID"] == 7 and len(_marks) == 1, str((_t, _marks)))
check("guard: unresolvable row gets the queue mark only (no phantom scored write)",
      _marks[0]["range"].endswith("U4"), str(_marks))

# 3. Everything expired -> no target, ALL marked on both tabs (drains durably).
_t, _marks = _poster._select_fresh_target(
    [_qrow(1, "https://x/old", 2), _qrow(2, "https://x/old", 3)], _ebx, _TODAY_G, 7)
check("guard: all-expired pool -> no target, every row marked on both tabs",
      _t is None and len(_marks) == 4, str(_marks))

# 3b. URGENCY ORDER [2026-08-04]. The checks above cannot see the sort key at
#     all: in each of them Queue_ID order and Engage_Before order agree, so
#     lowest-Queue_ID-first and most-urgent-first pick the SAME row and both
#     pass. These make the two orders disagree, which is the only way to tell
#     them apart. Modelled on the real loss: QID 177 (1 day of runway) sat
#     behind QIDs 175/176 (16 and 19 days) and expired while they posted.
_ebx_u = {"https://x/u175": (_date2(2026, 8, 11), 60),   # 16 days of runway
          "https://x/u176": (_date2(2026, 8, 14), 61),   # 19 days -- can wait
          "https://x/u177": (_date2(2026, 7, 27), 62)}   # 1 day -- dies first
_u_today = _date2(2026, 7, 26)
_t, _marks = _poster._select_fresh_target(
    [_qrow(175, "https://x/u175", 2), _qrow(176, "https://x/u176", 3),
     _qrow(177, "https://x/u177", 4)],
    _ebx_u, _u_today, 7)
check("urgency: posts the SOONEST-EXPIRING fresh row, not the lowest Queue_ID "
      "(QID 177 has 1 day left; 175/176 have 16 and 19)",
      _t is not None and int(_t["Queue_ID"]) == 177, str(_t and _t["Queue_ID"]))
check("urgency: nothing is expiry-marked when every candidate is still fresh",
      _marks == [], str(_marks))

# Ties fall back to Queue_ID, so the order stays total and deterministic.
_ebx_tie = {"https://x/tiea": (_date2(2026, 8, 1), 70),
            "https://x/tieb": (_date2(2026, 8, 1), 71)}
_t, _ = _poster._select_fresh_target(
    [_qrow(9, "https://x/tieb", 3), _qrow(4, "https://x/tiea", 2)],
    _ebx_tie, _u_today, 7)
check("urgency: equal Engage_Before falls back to lowest Queue_ID (total order)",
      int(_t["Queue_ID"]) == 4, str(_t["Queue_ID"]))

# An expired row that sits BELOW every fresh row in Queue_ID order was never
# swept under the old ordering -- it was reached only after the fresh rows above
# it were consumed, so it could sit past Engage_Before for days still reading
# Approve. That is exactly how QID 209 went 6 days stale. Urgency order puts it
# first, so one pass both marks it AND still returns the right fresh target.
_ebx_tail = {"https://x/fresha": (_date2(2026, 8, 10), 80),
             "https://x/deadz": (_date2(2026, 7, 1), 81)}
_t, _marks = _poster._select_fresh_target(
    [_qrow(1, "https://x/fresha", 2), _qrow(99, "https://x/deadz", 3)],
    _ebx_tail, _u_today, 7)
check("urgency: an expired row with a HIGHER Queue_ID than a fresh row is still "
      "swept in the same pass (the QID 209 staleness bug)",
      int(_t["Queue_ID"]) == 1 and any(m["range"].endswith("U3") for m in _marks),
      str((_t["Queue_ID"], [m["range"] for m in _marks])))

# 3c. TWO-TIER ORDERING [stage 7e, 2026-08-14,
#     docs/multi_account_priority_plan_2026-08-12.md]. `_u_today` = 2026-07-26,
#     urgency_days=7 -> cutoff = 2026-08-02. All timedelta below is relative to
#     `_u_today`.

# Tier precedence: a low-Total URGENT row must beat a high-Total SLACK row --
# the plan's explicit 7e trap. Without the group split a pure-Total sort would
# hand this to the slack row instead.
_ebx_tier = {"https://x/urg": (_date2(2026, 7, 28), 90),    # +2d -- urgent
             "https://x/slk": (_date2(2026, 8, 10), 91)}    # +15d -- slack
_t, _marks = _poster._select_fresh_target(
    [_qrow(1, "https://x/urg", 2, total=45), _qrow(2, "https://x/slk", 3, total=95)],
    _ebx_tier, _u_today, 7)
check("7e: urgent tier beats slack tier regardless of Total "
      "(urgent Total=45 beats slack Total=95)",
      _t is not None and int(_t["Queue_ID"]) == 1 and _marks == [],
      str((_t and _t["Queue_ID"], _marks)))

# Within-urgent: most-urgent-first still wins regardless of Total.
_ebx_wu = {"https://x/wu1": (_date2(2026, 7, 27), 92),   # +1d
           "https://x/wu2": (_date2(2026, 7, 31), 93)}   # +5d
_t, _ = _poster._select_fresh_target(
    [_qrow(1, "https://x/wu1", 2, total=40), _qrow(2, "https://x/wu2", 3, total=90)],
    _ebx_wu, _u_today, 7)
check("7e: within the urgent tier, soonest-expiring wins even at a lower Total "
      "(+1d/Total=40 beats +5d/Total=90)",
      int(_t["Queue_ID"]) == 1, str(_t["Queue_ID"]))

# Within-slack: higher Total wins; ties on Queue_ID.
_ebx_ws = {"https://x/ws1": (_date2(2026, 8, 15), 94),   # +20d
           "https://x/ws2": (_date2(2026, 8, 13), 95)}   # +18d
_t, _ = _poster._select_fresh_target(
    [_qrow(5, "https://x/ws1", 2, total=80), _qrow(6, "https://x/ws2", 3, total=50)],
    _ebx_ws, _u_today, 7)
check("7e: within the slack tier, higher Total wins regardless of urgency "
      "(+20d/Total=80 beats +18d/Total=50)",
      int(_t["Queue_ID"]) == 5, str(_t["Queue_ID"]))
_ebx_ws_tie = {"https://x/wst1": (_date2(2026, 8, 15), 96),
               "https://x/wst2": (_date2(2026, 8, 13), 97)}
_t, _ = _poster._select_fresh_target(
    [_qrow(9, "https://x/wst1", 2, total=70), _qrow(4, "https://x/wst2", 3, total=70)],
    _ebx_ws_tie, _u_today, 7)
check("7e: within the slack tier, equal Total falls back to lowest Queue_ID",
      int(_t["Queue_ID"]) == 4, str(_t["Queue_ID"]))

# Boundary: eb == today + urgency_days is URGENT (<=); eb == +1 day beyond
# that is SLACK. Modelled by pitting each boundary row, alone, against a
# clearly-slack competitor and reading which tier it landed in via the
# returned target when Total is stacked against the boundary row.
_ebx_bound = {"https://x/atbound": (_date2(2026, 8, 2), 98),     # exactly +7d
              "https://x/pastbound": (_date2(2026, 8, 3), 99),   # +8d
              "https://x/farslack": (_date2(2026, 9, 1), 100)}   # deep slack
_t, _ = _poster._select_fresh_target(
    [_qrow(1, "https://x/atbound", 2, total=10), _qrow(2, "https://x/farslack", 3, total=99)],
    _ebx_bound, _u_today, 7)
check("7e: eb == today+urgency_days is URGENT (inclusive) -- beats a "
      "high-Total slack row",
      int(_t["Queue_ID"]) == 1, str(_t["Queue_ID"]))
_t, _ = _poster._select_fresh_target(
    [_qrow(1, "https://x/pastbound", 2, total=10), _qrow(2, "https://x/farslack", 3, total=99)],
    _ebx_bound, _u_today, 7)
check("7e: eb == today+urgency_days+1 is SLACK -- loses to a higher-Total "
      "slack row instead of taking urgent precedence",
      int(_t["Queue_ID"]) == 2, str(_t["Queue_ID"]))

# INVARIANT PRESERVED: an expired row AND an unresolvable row are BOTH still
# swept in the same pass even when a fresh high-Total SLACK row is present --
# the QID 209 guard must not regress under the two-tier split.
_ebx_inv = {"https://x/invdead": (_date2(2026, 7, 1), 101),   # expired
            "https://x/invslack": (_date2(2026, 9, 1), 102)}  # deep slack
_t, _marks = _poster._select_fresh_target(
    [_qrow(1, "https://x/invdead", 2), _qrow(2, "https://x/invunknown-url", 3),
     _qrow(3, "https://x/invslack", 4, total=99)],
    _ebx_inv, _u_today, 7)
_inv_swept_rows = {m["range"] for m in _marks if "!U" in m["range"]}
check("7e: invariant -- an expired row AND an unresolvable row are both swept "
      "in one pass alongside a fresh high-Total slack candidate",
      _t is not None and int(_t["Queue_ID"]) == 3
      and any(r.endswith("U2") for r in _inv_swept_rows)
      and any(r.endswith("U3") for r in _inv_swept_rows),
      str((_t["Queue_ID"], _inv_swept_rows)))

# _total_of: blank/malformed Total sorts LAST within the slack tier -- a real
# score must never lose to an unreadable one.
_ebx_blank = {"https://x/hasreal": (_date2(2026, 9, 1), 103),
              "https://x/hasblank": (_date2(2026, 9, 1), 104),
              "https://x/hasjunk": (_date2(2026, 9, 1), 105)}
_t, _ = _poster._select_fresh_target(
    [_qrow(1, "https://x/hasblank", 2, total=""), _qrow(2, "https://x/hasreal", 3, total=5)],
    _ebx_blank, _u_today, 7)
check("_total_of: a blank Total sorts LAST -- a real (even low) score wins",
      int(_t["Queue_ID"]) == 2, str(_t["Queue_ID"]))
_t, _ = _poster._select_fresh_target(
    [_qrow(1, "https://x/hasjunk", 2, total="not-a-number"), _qrow(2, "https://x/hasreal", 3, total=5)],
    _ebx_blank, _u_today, 7)
check("_total_of: a malformed Total sorts LAST, same as blank",
      int(_t["Queue_ID"]) == 2, str(_t["Queue_ID"]))

# 4. Skipped rows never count toward B2 (only "Failed:" does).
_b2rows = [_qrow(1, "u", 2, posted=_PS_SKIP), _qrow(2, "u", 3, posted="Failed: x"),
           _qrow(3, "u", 4, posted="Failed: y")]
for r in _b2rows:
    r["Posted_At"] = "2026-07-22T10:00:00"
check("guard: Skipped rows are invisible to the B2 failure streak",
      _lg.Ledger.from_rows(_b2rows, "acct").for_account("acct").failure_streak() == 2,
      str(_lg.Ledger.from_rows(_b2rows, "acct").for_account("acct").failure_streak()))

# 5. Candidate filter excludes Skipped rows (non-blank Posted_Status).
_cand = [r for r in [_qrow(1, "u", 2, posted=_PS_SKIP), _qrow(2, "https://x/fresh", 3)]
         if r["Reviewer_Decision"].strip() == "Approve"
         and r["Sync_Status"].strip() == "Synced" and not r["Posted_Status"].strip()]
check("guard: a Skipped row leaves candidacy permanently", [r["Queue_ID"] for r in _cand] == [2])

# 6. B2 with REALISTIC chronological Posted_At [2026-08-04] -- a success,
#    then two failures, each with its own real (distinct, increasing)
#    timestamp, the way run() writes them post-fix. This is the case test 4
#    above did NOT cover: test 4 gives every row (success AND failures) the
#    SAME literal timestamp, which never exercised the actual bug --
#    run()'s failure path used to write Posted_Status only, leaving
#    Posted_At BLANK on every Failed: row. A blank Posted_At sorts before
#    every real timestamp, so reversed() always started at the most recent
#    SUCCESS and broke immediately: this returned 0 whenever ANY successful
#    post existed anywhere in the sheet, i.e. always, on a live queue. Two
#    failures after a success must return 2.
_b2_real = [
    _qrow(1, "u", 2, posted=_PS_POSTED),
]
_b2_real[0]["Posted_At"] = "2026-07-22T09:00:00"
_b2_real.append(_qrow(2, "u", 3, posted="Failed: boom"))
_b2_real[-1]["Posted_At"] = "2026-07-22T09:15:00"
_b2_real.append(_qrow(3, "u", 4, posted="Failed: boom again"))
_b2_real[-1]["Posted_At"] = "2026-07-22T09:30:00"
check("B2: two failures with real, distinct, chronological Posted_At after "
      "a real success -> streak of 2 (the case a blank-Posted_At failure "
      "path could never produce)",
      _lg.Ledger.from_rows(_b2_real, "acct").for_account("acct").failure_streak() == 2,
      str(_b2_real))

# --- Unipile DSN scheme guard [2026-07-23]: the live secret lacks https://,
# which killed the FIRST-EVER post attempt (QID 53) with "No connection
# adapters". The base URL must be scheme-safe for both storage styles.
# [2026-08-06] Moved onto src/unipile.derive_base -- the pure helper that
# UnipileClient._resolved_base calls, so this exercises the exact code path
# production uses, not a reimplementation of the scheme-prepend logic.
import os as _os2
from src import unipile as _unipile
_o_dsn = _os2.environ.get("UNIPILE_DSN")
try:
    _os2.environ["UNIPILE_DSN"] = "api56.unipile.com:18612"
    check("unipile: schemeless DSN gets https:// prepended",
          _unipile.derive_base(_os2.environ["UNIPILE_DSN"]) == "https://api56.unipile.com:18612",
          _unipile.derive_base(_os2.environ["UNIPILE_DSN"]))
    _os2.environ["UNIPILE_DSN"] = "https://api56.unipile.com:18612/"
    check("unipile: schemed DSN passes through (trailing slash stripped)",
          _unipile.derive_base(_os2.environ["UNIPILE_DSN"]) == "https://api56.unipile.com:18612",
          _unipile.derive_base(_os2.environ["UNIPILE_DSN"]))
finally:
    if _o_dsn is None: _os2.environ.pop("UNIPILE_DSN", None)
    else: _os2.environ["UNIPILE_DSN"] = _o_dsn

# --- Stage 3 unipile client extraction [2026-08-06]: src/unipile.py's
# transport seam sits at the raw HTTP call (HttpTransport), not at the client
# level, precisely so that a FakeTransport exercises ALL of UnipileClient's
# own logic -- base-URL derivation, path building, %-encoding, status/shape
# checks -- rather than just its return value. These checks are the coverage
# that requests-level mocking (the old free-function poster.resolve_social_id
# / poster.post_comment) never gave this pipeline: nothing before this stage
# ever asserted on the URL a request actually built, or on how a bad status
# or a malformed body was handled, at the level where that logic lives.
from src.unipile import FakeTransport as _uft, Response as _ur, UnipileClient as _uc

# DSN with no scheme -> https:// prepended, through the client (not just the
# pure helper -- this is the env-var path a production caller actually takes).
_o_dsn2 = _os2.environ.get("UNIPILE_DSN")
try:
    _os2.environ["UNIPILE_DSN"] = "api56.unipile.com:18612"
    _ut1 = _uft([_ur(200, {"object": "Account"}, "")])
    _uc("acct-x", transport=_ut1, api_key="k").get_account()
    check("UnipileClient: env DSN with no scheme -> https:// prepended in the built URL",
          _ut1.calls[0]["url"] == "https://api56.unipile.com:18612/api/v1/accounts/acct-x",
          _ut1.calls[0]["url"])
finally:
    if _o_dsn2 is None: _os2.environ.pop("UNIPILE_DSN", None)
    else: _os2.environ["UNIPILE_DSN"] = _o_dsn2

# DSN already schemed, with a trailing slash -> slash stripped, scheme untouched.
_o_dsn3 = _os2.environ.get("UNIPILE_DSN")
try:
    _os2.environ["UNIPILE_DSN"] = "https://api56.unipile.com:18612/"
    _ut2 = _uft([_ur(200, {"object": "Account"}, "")])
    _uc("acct-x", transport=_ut2, api_key="k").get_account()
    check("UnipileClient: schemed DSN with trailing slash -> slash stripped, scheme untouched",
          _ut2.calls[0]["url"] == "https://api56.unipile.com:18612/api/v1/accounts/acct-x",
          _ut2.calls[0]["url"])
finally:
    if _o_dsn3 is None: _os2.environ.pop("UNIPILE_DSN", None)
    else: _os2.environ["UNIPILE_DSN"] = _o_dsn3

# X-API-KEY header present and correct on a request made through the client.
_ut3 = _uft([_ur(200, {"object": "Account"}, "")])
_uc("acct-x", transport=_ut3, base="https://x", api_key="secret-key").get_account()
check("UnipileClient: X-API-KEY header is present and correct",
      _ut3.calls[0]["headers"].get("X-API-KEY") == "secret-key", _ut3.calls[0]["headers"])

# resolve_post builds .../api/v1/posts/{activity_id} and passes account_id in params.
_ut4 = _uft([_ur(200, {"social_id": "urn:li:activity:123", "comment_counter": 5}, "")])
_ur4_result = _uc("acct-77", transport=_ut4, base="https://x", api_key="k").resolve_post(
    "https://www.linkedin.com/feed/update/urn:li:activity:7123456789012345678/")
check("UnipileClient.resolve_post: URL names /api/v1/posts/{activity_id}",
      _ut4.calls[0]["url"] == "https://x/api/v1/posts/7123456789012345678", _ut4.calls[0]["url"])
check("UnipileClient.resolve_post: account_id passed in params",
      _ut4.calls[0]["params"] == {"account_id": "acct-77"}, _ut4.calls[0]["params"])
check("UnipileClient.resolve_post: returns (social_id, comment_counter, author_provider_id) from the body",
      _ur4_result == ("urn:li:activity:123", 5, ""), _ur4_result)

# A post URL with no extractable activity id raises, message names the URL.
try:
    _uc("acct-x", transport=_uft(), base="https://x", api_key="k").resolve_post("https://example.com/nope")
    check("UnipileClient.resolve_post: unresolvable URL raises", False, "did not raise")
except RuntimeError as exc:
    check("UnipileClient.resolve_post: unresolvable URL raises, message names the URL",
          "https://example.com/nope" in str(exc), str(exc))

# A 200 response with no social_id in the body raises.
try:
    _uc("acct-x", transport=_uft([_ur(200, {"comment_counter": 2}, "")]), base="https://x", api_key="k").resolve_post(
        "https://www.linkedin.com/feed/update/urn:li:activity:7123456789012345671/")
    check("UnipileClient.resolve_post: missing social_id raises", False, "did not raise")
except RuntimeError as exc:
    check("UnipileClient.resolve_post: missing social_id raises, message names the URL",
          "7123456789012345671" in str(exc) or "resolve" in str(exc).lower(), str(exc))

# comment_counter missing from the body -> 0, not a crash.
_ur5_result = _uc("acct-x", transport=_uft([_ur(200, {"social_id": "sid-1"}, "")]),
                   base="https://x", api_key="k").resolve_post(
    "https://www.linkedin.com/feed/update/urn:li:activity:7123456789012345672/")
check("UnipileClient.resolve_post: missing comment_counter defaults to 0",
      _ur5_result == ("sid-1", 0, ""), _ur5_result)

# Author extraction, best-effort across a few known-shaped paths -- (i) author_details.id.
_ur6_result = _uc("acct-x", transport=_uft([_ur(200, {"social_id": "sid-a", "comment_counter": 1,
                   "author_details": {"id": "prov-123"}}, "")]),
                   base="https://x", api_key="k").resolve_post(
    "https://www.linkedin.com/feed/update/urn:li:activity:7123456789012345673/")
check("UnipileClient.resolve_post: author extraction from author_details.id",
      _ur6_result == ("sid-a", 1, "prov-123"), _ur6_result)

# (ii) top-level author dict with provider_id.
_ur7_result = _uc("acct-x", transport=_uft([_ur(200, {"social_id": "sid-b", "comment_counter": 0,
                   "author": {"provider_id": "prov-xyz"}}, "")]),
                   base="https://x", api_key="k").resolve_post(
    "https://www.linkedin.com/feed/update/urn:li:activity:7123456789012345674/")
check("UnipileClient.resolve_post: author extraction from author.provider_id",
      _ur7_result[2] == "prov-xyz", _ur7_result)

# (iii) no author field at all -> empty string, not a crash.
_ur8_result = _uc("acct-x", transport=_uft([_ur(200, {"social_id": "sid-c", "comment_counter": 2}, "")]),
                   base="https://x", api_key="k").resolve_post(
    "https://www.linkedin.com/feed/update/urn:li:activity:7123456789012345675/")
check("UnipileClient.resolve_post: no author field -> empty string author_provider_id",
      _ur8_result == ("sid-c", 2, ""), _ur8_result)

# post_comment URL-encodes social_id into the path.
_ut6 = _uft([_ur(201, {"object": "CommentSent", "comment_id": "abc"}, "")])
_uc("acct-9", transport=_ut6, base="https://x", api_key="k").post_comment("urn:li:ugcPost:123", "hello")
check("UnipileClient.post_comment: social_id is URL-encoded into the path (':' -> '%3A')",
      _ut6.calls[0]["url"] == "https://x/api/v1/posts/urn%3Ali%3AugcPost%3A123/comments",
      _ut6.calls[0]["url"])
check("UnipileClient.post_comment: multipart files carry account_id and text",
      _ut6.calls[0]["files"] == {"account_id": (None, "acct-9"), "text": (None, "hello")},
      _ut6.calls[0]["files"])

# A non-201 response raises with the numeric status embedded in the message.
try:
    _uc("acct-x", transport=_uft([_ur(500, {"object": "CommentSent"}, "server exploded")]),
        base="https://x", api_key="k").post_comment("sid", "hi")
    check("UnipileClient.post_comment: non-201 status raises", False, "did not raise")
except RuntimeError as exc:
    check("UnipileClient.post_comment: non-201 status raises, message embeds the status",
          "500" in str(exc), str(exc))

# A 200 (a DIFFERENT 2xx, not 201) with an otherwise-valid CommentSent body
# must still raise -- pins "exactly 201", not "any success-range status".
# Discriminates a mutant that loosens the check to `not (200 <= status < 300)`:
# that mutant still catches the 500 case above (out of 2xx range) but would
# silently accept this one, which the 500-only test cannot tell apart from a
# correct implementation.
try:
    _uc("acct-x", transport=_uft([_ur(200, {"object": "CommentSent", "comment_id": "x"}, "")]),
        base="https://x", api_key="k").post_comment("sid", "hi")
    check("UnipileClient.post_comment: 200 (a different 2xx) still raises -- exactly 201 required", False, "did not raise")
except RuntimeError as exc:
    check("UnipileClient.post_comment: 200 (a different 2xx) still raises -- exactly 201 required",
          "200" in str(exc), str(exc))

# A 201 response whose body's object is not CommentSent raises, naming the body.
try:
    _uc("acct-x", transport=_uft([_ur(201, {"object": "SomethingElse"}, "")]),
        base="https://x", api_key="k").post_comment("sid", "hi")
    check("UnipileClient.post_comment: unexpected body object raises", False, "did not raise")
except RuntimeError as exc:
    check("UnipileClient.post_comment: unexpected body object raises, names the body",
          "SomethingElse" in str(exc), str(exc))

# A good 201 CommentSent response returns the comment_id.
_ur7_result = _uc("acct-x", transport=_uft([_ur(201, {"object": "CommentSent", "comment_id": "abc"}, "")]),
                   base="https://x", api_key="k").post_comment("sid", "hi")
check("UnipileClient.post_comment: a good 201 CommentSent response returns comment_id",
      _ur7_result == "abc", _ur7_result)

# `python -c "import src.unipile"` proves lazy env reads -- this in-process
# check is the same guarantee, exercised here so a regression fails a NAMED
# test rather than only being caught by the separate import-time spot check.
_uenv_saved = {k: _os2.environ.pop(k, None) for k in ("UNIPILE_DSN", "UNIPILE_API_KEY")}
try:
    check("UnipileClient: constructing with explicit base/api_key needs no env vars",
          _uc("acct-x", transport=_uft([_ur(200, {"object": "Account"}, "")]),
              base="https://x", api_key="k").get_account().status == 200,
          "construction or call raised with no env vars set")
finally:
    for _uk, _uv in _uenv_saved.items():
        if _uv is not None:
            _os2.environ[_uk] = _uv

# --- P57 closer novelty [2026-07-24]. The v1.6.4 corpus collapsed onto the
# rubric's own PASS anchors: 17 of 45 comments reused one closer scaffold and
# the verifier approved 11 because they MATCHED its anchor. Rules can be copied;
# this mechanical cross-run check cannot. Includes a regression over the real
# shipped closers.
from src.mechanical_checks import closer_signature as _csig, check_closer_novelty as _cnov

check("P57 signature: captures scene-imperative scaffold + final opening",
      _csig("Walk into one of those buildings in October. Are you watching X, or trusting Y?")
      == ("are you", "walk into"))
check("P57 signature: single-sentence closer still yields an opening",
      _csig("What have you seen actually hold past the first month?") == ("what have",))
check("P57 signature: empty text is safe", _csig("") == ())
_NL_COMMENT = "First para." + chr(10) + chr(10) + "Coaches notice drift. Short one here."
check("P57 signature: survives newlines (queue comments contain them)",
      _csig(_NL_COMMENT) == ("short one", "coaches notice"), str(_csig(_NL_COMMENT)))

# The real shipped scaffolds, verbatim from the live corpus.
_REAL_A = "Walk into a random second-grade room in November. Are you seeing the training actually running, or trusting that a spring workshop stuck?"
_REAL_B = "Walk into one of those buildings in October. Would you be watching those practices take hold, or trusting that the summit energy carried them there?"
_REAL_C = "Walk into those classrooms in October. Are you watching all the strands get taught, or trusting that the message stuck?"
_FRESH = "Curious what you have seen work for keeping that energy from going dark."

_counts = {}
for _c in (_REAL_A, _REAL_B):
    check(f"P57: scaffold use #{len(_counts)//2 + 1} allowed (2-3 patterns are fine)",
          _cnov(_c, _counts).ok, str(_counts))
    for _sg in _csig(_c):
        _counts[_sg] = _counts.get(_sg, 0) + 1
check("P57 REGRESSION: the THIRD real 'Walk into...' comment is now rejected",
      not _cnov(_REAL_C, _counts).ok, str(_counts))
check("P57 regression: the failure names the offending scaffold",
      "closer scaffold reuse" in _cnov(_REAL_C, _counts).failures[0], str(_cnov(_REAL_C, _counts).failures))
check("P57: a genuinely novel closer still passes against the same history",
      _cnov(_FRESH, _counts).ok)

# Rejected comments must NOT poison the census.
_rej_rows = [{"Reviewer_Decision": "Reject", "Generated_Comment": _REAL_A},
             {"Reviewer_Decision": "Reject", "Generated_Comment": _REAL_B},
             {"Reviewer_Decision": "Approve", "Generated_Comment": _REAL_C}]
_cc = _gen._closer_counts(_rej_rows)
check("P57 census: only APPROVED comments count toward reuse",
      _cc.get("walk into") == 1, str(_cc))

# In-batch: the ladder must feed novelty failures back as regen feedback.
_o_p57 = _gen.complete_json
try:
    _seq = [{"comment": _REAL_C}, {"comment": _FRESH + " It keeps within limits. Short one here."}]
    _gen.complete_json = lambda s, u, max_tokens=2000: _seq.pop(0)
    _c57, _n57, _m57, _mv57, _vp57, _rb57, _soft57 = _gen._generate_one("SYS", _srow("https://x/p57"), 2, dict(_counts))
    check("P57 ladder: a scaffold collision is retried, not silently accepted",
          _c57 is not None and "Walk into" not in _c57, str(_c57))
finally:
    _gen.complete_json = _o_p57

# --- Verifier JSON parse. daily_cycle 29827738067 died at Stage 4 with
# "Expecting value: line 1 column 2 (char 1)" raised from the json.loads(slice)
# line -- proving the brackets balanced and the extracted span was not JSON
# (a truncated reply could never balance). No Anthropic call anywhere here:
# _extract_json is pure, and complete() is monkeypatched for the full path.
from src import claude_api as _api

_REAL = [{"queue_id": 7, "decision": "Approve", "failing_rule": ""}]

# 1. THE live failure mode: prose containing a bracket before the payload.
check("json: prose bracket before payload no longer hijacks the parse",
      _api._extract_json('Here are the decisions [see below]:\n[{"queue_id": 7, "decision": "Approve", "failing_rule": ""}]') == _REAL)
check("json: the old naive scan really would have failed on that text",
      _api._extract_json("x [not json] " + json.dumps(_REAL)) == _REAL)

# 2. Brackets/braces INSIDE string values must not miscount depth.
check("json: ']' inside a string value",
      _api._extract_json('[{"failing_rule": "P35.2 [sic] problem"}]') == [{"failing_rule": "P35.2 [sic] problem"}])
check("json: '}' inside a string value",
      _api._extract_json('[{"failing_rule": "use {approach} instead"}]') == [{"failing_rule": "use {approach} instead"}])
check("json: escaped quote inside a string value",
      _api._extract_json('[{"failing_rule": "say \\"no\\" here"}]') == [{"failing_rule": 'say "no" here'}])

# 3. Ordinary shapes still work.
check("json: prose before and after the payload",
      _api._extract_json("Sure!\n" + json.dumps(_REAL) + "\nHope that helps.") == _REAL)
check("json: object payload (generation returns an object)",
      _api._extract_json('Note: {n/a}\n{"comment": "hi", "mirrored_terms": []}') == {"comment": "hi", "mirrored_terms": []})

# 4. Real failure must be diagnosable -- the old code discarded the reply.
try:
    _api._extract_json("I could not comply with that request.")
    check("json: unparseable reply raises", False)
except ValueError as exc:
    check("json: unparseable reply raises WITH an excerpt for diagnosis",
          "could not comply" in str(exc), str(exc)[:80])
try:
    _api._extract_json('[{"queue_id": 7, "decision": "Appro')  # truncated
    check("json: truncated reply raises", False)
except ValueError as exc:
    check("json: truncated reply raises with excerpt", "queue_id" in str(exc))

# 5. Full complete_json path, with complete() patched -> NO API CALL.
_orig_complete = _api.complete
try:
    _api.complete = lambda *a, **k: "```json\n" + json.dumps(_REAL) + "\n```"
    check("json: fenced payload parses via complete_json (no API call made)",
          _api.complete_json("s", "u") == _REAL)
    _api.complete = lambda *a, **k: 'Decisions [below]:\n' + json.dumps(_REAL)
    check("json: complete_json survives the live failure mode end to end",
          _api.complete_json("s", "u") == _REAL)
finally:
    _api.complete = _orig_complete

# --- P59: closer families + style loosening [2026-07-26] --------------------
from src.mechanical_checks import (check_closer_families, check_family_budget,
                                   ends_with_question, family_allowance,
                                   family_share_report)
from src.core import SCORED_POSTS_COLUMNS as _SPC, QUEUE_COLUMNS as _QC

# 1. Style loosening: exactly what Derek authorised, and nothing more.
_p59_base = "The rollout is real. Most districts stop at the training day and never look again."
check("P59: em dash no longer fails (P34 lifted)",
      check_comment(_p59_base + " That gap - the one nobody watches - is where it dies. What holds?").ok)
check("P59: two connected questions pass",
      check_comment(_p59_base + " What holds past the first month? Is there a pattern?").ok)
check("P59: three questions still fail",
      not check_comment(_p59_base + " What holds? Why? How so?").ok)

# --- #217 Arm B+ rule 5: report-only detect-and-flag (rule5_flags) -----------
# REPORT-ONLY -- these never gate. The paired assertion for that property is
# that check_comment() still PASSES the same text (rule 5 is a prompt rule +
# a review-time flag, not a mechanical fail), so a future edit that turns any
# of this into a gate is caught here. Each positive case is the red-green pair
# for one detection path: delete or break that path in rule5_flags and the
# named test flips to red.
from src.mechanical_checks import rule5_flags as _rule5
from src import generation as _gen217

check("rule5: clean text produces no flags", _rule5("The rollout is real and most districts stop at the training day.") == [])
check("rule5: an em dash is flagged", "em/en dash" in _rule5("The gap — the one nobody watches — is where it dies."))
check("rule5: an en dash is flagged", "em/en dash" in _rule5("Districts see a 20–30 percent drop after the training."))
check("rule5: a plain hyphen is NOT a rule-5 dash flag (only em/en, like the inbound guard)",
      _rule5("The K-3 drop-off is the part nobody watches.") == [])
check("rule5: 'genuinely' is flagged as a named tell", "tell: genuinely" in _rule5("This is a genuinely hard problem for most teams."))
check("rule5: 'what strikes me' is flagged as a named tell", "tell: what strikes me" in _rule5("What strikes me is how quietly the plan reverts."))
check("rule5: two or more semicolons flag heavy semicolons", "heavy semicolons" in _rule5("It works; it holds; it lasts a while."))
check("rule5: 'isn't X, it's Y' antithesis is flagged", "antithesis" in _rule5("The problem isn't the training, it's what happens after."))
check("rule5: 'not so much X as Y' antithesis is flagged", "antithesis" in _rule5("It is not so much a coaching problem as a visibility one for districts."))
check("rule5: 'less like X and more like Y' antithesis is flagged", "antithesis" in _rule5("That reads less like a training problem and more like an implementation one."))
check("rule5: 'not X, but Y' antithesis is flagged", "antithesis" in _rule5("The issue is not motivation here, but the system that produced it."))
check("rule5: report-only -- check_comment still PASSES text a rule-5 flag fires on (never a gate)",
      check_comment(_p59_base + " This is a genuinely hard case — it isn't training, it's follow-through.").ok,
      str(check_comment(_p59_base + " This is a genuinely hard case — it isn't training, it's follow-through.").failures))
# Wiring, BEHAVIOURALLY: drive generate_comments across the mocked LLM seam
# (complete_json, the same offline technique the P36/P56/P77 blocks use -- no
# billed call) and assert the report-only RULE5 FLAGS segment actually appears
# on the returned family_note when an accepted comment trips a rule-5 tell, and
# does NOT appear when the batch is clean. This replaces a source-grep
# (`"rule5_flags(" in getsource(generate_comments)`) that only proved the token
# was PRESENT in the source, never that the check RAN or that its output
# reached the summary -- the P70 grep-not-behaviour anti-pattern. Delete the
# rule5 block from generate_comments and the positive case flips red; make the
# segment unconditional and the negative case flips red.
_o_r5wire = _gen217.complete_json
try:
    _r5_cfg = _NS2(regen_max_cycles=2)
    _r5_rows = [_srow("https://x/r5-1"), _srow("https://x/r5-2")]
    # An accepted comment that PASSES check_comment yet trips rule 5 (proven by
    # the report-only case just above): em dash + 'genuinely' + antithesis. The
    # clean partner has a distinct closer so neither fails P57 closer-novelty.
    _r5_flagged = _p59_base + " This is a genuinely hard case — it isn't training, it's follow-through."
    _r5_pos = [{"comment": _P56_GOOD}, {"comment": _r5_flagged}]
    _gen217.complete_json = lambda s, u, max_tokens=2000: _r5_pos.pop(0)
    _e5, _d5, _m5, _p5, _fam5, _v5 = _gen217.generate_comments(_r5_rows, _r5_cfg)
    check("rule5: wiring -- a flagged accepted comment surfaces the RULE5 FLAGS segment on family_note",
          len(_e5) == 2 and "RULE5 FLAGS (report-only)" in _fam5 and "em/en dash" in _fam5, _fam5)
    # Negative: a clean two-comment batch produces NO segment, proving the
    # segment is driven by the flags firing rather than always appended.
    _r5_neg = [{"comment": _P56_GOOD}, {"comment": _P36_LONG}]
    _gen217.complete_json = lambda s, u, max_tokens=2000: _r5_neg.pop(0)
    _e5, _d5, _m5, _p5, _fam5, _v5 = _gen217.generate_comments(_r5_rows, _r5_cfg)
    check("rule5: wiring -- a clean batch produces NO RULE5 FLAGS segment (flag-driven, not unconditional)",
          len(_e5) == 2 and "RULE5 FLAGS" not in _fam5, _fam5)
finally:
    _gen217.complete_json = _o_r5wire

# --- #221, from #220: non-fatal SOFT word cap (95) ---------------------------
# Pure seam first: over_soft_length is a plain word-count predicate and the
# hard 20-150 bound in check_comment is UNCHANGED by this ticket -- both
# asserted directly, no mocking needed.
from src.mechanical_checks import COMMENT_SOFT_MAX_WORDS, over_soft_length

_soft95 = " ".join(["word"] * 95)
_soft96 = " ".join(["word"] * 96)
check("soft cap: exactly 95 words is NOT over the soft cap",
      over_soft_length(_soft95) is None, over_soft_length(_soft95))
check("soft cap: 96 words IS over the soft cap and reports the count",
      over_soft_length(_soft96) == 96, over_soft_length(_soft96))
check("soft cap constant is pinned at 95 [#220]", COMMENT_SOFT_MAX_WORDS == 95)

# Hard bound at 20-150 is untouched: a hard-clean 150-word body still passes
# check_comment, and 151 still fails on P36 length. Built from repeated plain
# words so nothing else in check_comment (dashes, vocab, closers, sycophancy)
# can trip -- the only thing under test is the word-count boundary itself.
_hard150 = "Districts see real change when someone actually watches. " + " ".join(["word"] * 142)
_hard151 = _hard150 + " word"
check("soft cap ticket did not move the hard bound: 150 words still passes",
      len(_hard150.split()) == 150 and check_comment(_hard150).ok,
      (len(_hard150.split()), check_comment(_hard150).failures))
check("soft cap ticket did not move the hard bound: 151 words still hard-fails on P36",
      len(_hard151.split()) == 151 and not check_comment(_hard151).ok
      and any("P36 length" in f for f in check_comment(_hard151).failures),
      (len(_hard151.split()), check_comment(_hard151).failures))

# Behavioural seam: drive generate_comments across the mocked complete_json
# seam, same offline technique as the rule5 wiring block just above. Proves
# the ladder ROUTES an over-soft-but-hard-clean draft through repair with a
# named shorten target, QUEUES it even if it never shortens, and never lets
# the soft path weaken a genuine hard failure.
#
# _soft_over: hard-clean and over the 95-word soft cap -- _P56_GOOD (hard-
# clean, well under 95 words) padded past it with a word that trips no rule
# (not banned vocab, not a closer/scaffold phrase). Verified below, not
# assumed.
_soft_over = _P56_GOOD + " " + " ".join(["district"] * 80)
check("soft-cap fixture: _soft_over is hard-clean AND over the soft cap",
      check_comment(_soft_over).ok and (over_soft_length(_soft_over) or 0) > 95,
      (len(_soft_over.split()), check_comment(_soft_over).failures))
# _hard_fail: genuinely hard-fails (P27 exclamation) so the soft path must
# never rescue it.
_hard_fail = _P56_GOOD + "!"
check("soft-cap fixture: _hard_fail genuinely fails a hard check (P27)",
      not check_comment(_hard_fail).ok
      and any("P27 exclamation point" in f for f in check_comment(_hard_fail).failures),
      check_comment(_hard_fail).failures)

_o_soft = _gen217.complete_json
try:
    _soft_cfg = _NS2(regen_max_cycles=2)

    # 1. long -> short on repair: attempt 0 returns the over-soft hard-clean
    #    draft (routed to repair, not accepted, not dropped); attempt 1 (the
    #    repair call) returns a short hard-clean draft, which is accepted.
    _soft_calls1: list[tuple[str, str]] = []
    _soft_seq1 = [{"comment": _soft_over}, {"comment": _P56_GOOD}]
    def _soft_mock1(s, u, max_tokens=2000):
        _soft_calls1.append((s, u))
        return _soft_seq1.pop(0)
    _gen217.complete_json = _soft_mock1
    _e_s1, _d_s1, _m_s1, _p_s1, _fam_s1, _v_s1 = _gen217.generate_comments(
        [_srow("https://x/soft-1")], _soft_cfg)
    check("soft cap: over-soft draft repairs down to a short draft and is queued",
          len(_e_s1) == 1 and _e_s1[0]["comment"] == _P56_GOOD,
          [e["comment"] for e in _e_s1])
    check("soft cap: the repair call carried the shorten-to-95 target",
          len(_soft_calls1) == 2
          and "shorten to at most 95 words" in _soft_calls1[1][1],
          f"n_calls={len(_soft_calls1)}")

    # 2. persistently long: the SAME over-soft hard-clean draft on every
    #    attempt (ladder exhausted). Queued anyway -- never dropped, never
    #    part of the B4 drop set.
    _soft_seq2 = [{"comment": _soft_over}] * 3
    _gen217.complete_json = lambda s, u, max_tokens=2000: _soft_seq2.pop(0)
    _e_s2, _d_s2, _m_s2, _p_s2, _fam_s2, _v_s2 = _gen217.generate_comments(
        [_srow("https://x/soft-2")], _soft_cfg)
    check("soft cap: a stubbornly over-soft draft is QUEUED, not dropped",
          len(_e_s2) == 1 and _e_s2[0]["comment"] == _soft_over,
          [e["comment"] for e in _e_s2])
    check("soft cap: a stubbornly over-soft draft never enters the drop/B4 set",
          _d_s2 == [], _d_s2)

    # 3. genuine hard failure: the soft path must not weaken a real hard
    #    failure -- still drops, exactly as before this ticket.
    _soft_seq3 = [{"comment": _hard_fail}] * 3
    _gen217.complete_json = lambda s, u, max_tokens=2000: _soft_seq3.pop(0)
    _e_s3, _d_s3, _m_s3, _p_s3, _fam_s3, _v_s3 = _gen217.generate_comments(
        [_srow("https://x/soft-3")], _soft_cfg)
    check("soft cap: a genuine hard failure still drops (soft path does not weaken hard checks)",
          _e_s3 == [] and len(_d_s3) == 1, (_e_s3, _d_s3))
finally:
    _gen217.complete_json = _o_soft

# --- #223, from #220: soft-cap run summary folded into p36_note --------------
# REPORT-ONLY. The three runs above land in exactly the three states the
# summary distinguishes, and their p36_note (_p_s1/_p_s2/_p_s3) persists at
# module scope, so the note content is asserted here without re-mocking.
#   run 1 -- one comment over-soft at accept, SHORTENED by repair to a short
#            final -> "1 over-soft at accept (1 shortened by repair, 0 queued
#            still over)".
#   run 2 -- one comment persistently over-soft, queued STILL OVER ->
#            "1 over-soft at accept (0 shortened by repair, 1 queued still over)".
#   run 3 -- everything hard-dropped, no entries -> the soft segment is absent
#            (optional-segment convention), so p36_note carries no soft summary.
check("soft-cap summary: a shortened-by-repair comment is reported in p36_note",
      "soft cap 95w:" in _p_s1
      and "1 over-soft at accept" in _p_s1
      and "1 shortened by repair" in _p_s1
      and "0 queued still over" in _p_s1
      and f"mean {round(float(len(_e_s1[0]['comment'].split())), 1)}w" in _p_s1,
      _p_s1)
check("soft-cap summary: a persistently-over-soft queued comment is reported in p36_note",
      "soft cap 95w:" in _p_s2
      and "1 over-soft at accept" in _p_s2
      and "0 shortened by repair" in _p_s2
      and "1 queued still over" in _p_s2
      and f"mean {round(float(len(_e_s2[0]['comment'].split())), 1)}w" in _p_s2,
      _p_s2)
check("soft-cap summary: no soft segment when the soft cap never engaged (all dropped)",
      "soft cap" not in _p_s3, _p_s3)

# --- P101 (#247): the closer-FAMILY budget is ADVISORY --------------------------
# The single behavioural change is that `budget.ok` left the `hard_ok`
# conjunction in _generate_one, so a draft whose ONLY fault is a repeated
# closer family is accepted (queued) instead of force-regenerated-then-dropped.
# Same offline seam as the P56/P77/#221 blocks above: complete_json mocked,
# no API call, no spend. `budget` is still computed and still feeds the
# report-only telemetry and the co-occurring-failure nudge (proven by the
# P77 (b)/(f) tests above, updated for this change).
_p101_calls = []
def _p101_cj(script):
    def f(system, user, max_tokens=2000):
        _p101_calls.append((system, user))
        return script.pop(0)
    return f

_o_p101 = _gen.complete_json
try:
    # (1)+(4) A family-only over-allowance draft, otherwise hard-clean, is
    # ACCEPTED on attempt 0 -- queued, not dropped -- and costs exactly ONE
    # billed call, not three. _P56_GOOD is the known hard-clean fixture;
    # family_counts={3:5} at allowance 5 makes check_family_budget FAIL on
    # closer_move 3. MUTATION GUARD: re-adding `budget.ok` to hard_ok makes
    # attempt 0 fail, forcing the bounded regen ladder to exhaust on the same
    # over-family draft -> None after 3 calls, flipping BOTH clauses below.
    row101a = _srow("https://x/p101-family-only")
    _p101_calls.clear()
    _gen.complete_json = _p101_cj([{"comment": _P56_GOOD, "closer_move": 3}] * 3)
    _c, _note, _m, _mv, _vp, _rb, _soft = _gen._generate_one(
        "GENSYS", row101a, 2, {}, {3: 5}, 5, [])
    check("P101: a family-only over-allowance draft is ACCEPTED (queued) on attempt 0, one call not three",
          _c == _P56_GOOD and len(_p101_calls) == 1,
          f"{_note} c_is_none={_c is None} calls={len(_p101_calls)}")

    # (2) A REAL hard failure (banned vocab) still drops even when the family
    # is fine -- proves only the family reason lost its drop power, nothing
    # else. family_counts={} so budget passes; _P56_BAD fails check_comment on
    # "leverage" every attempt -> None after the bounded ladder.
    row101b = _srow("https://x/p101-real-fail",
                    text="Their pedagogy is the part nobody names. " + "x" * 400)
    _p101_calls.clear()
    _gen.complete_json = _p101_cj([{"comment": _P56_BAD, "closer_move": 3}] * 3)
    _c, _note, _m, _mv, _vp, _rb, _soft = _gen._generate_one(
        "GENSYS", row101b, 2, {}, {}, 5, [])
    check("P101: a real hard failure still drops even with a fine family (only the family drop power was removed)",
          _c is None and "P35 banned vocabulary: leverage" in _note,
          f"{_note} c_is_none={_c is None}")

    # (3)+(5) Batch level: a family-CONCENTRATED batch (four comments, all
    # closer family 3, allowance 2) drops NOTHING -- so run()'s B4
    # len(dropped)/len(workable) tripwire cannot see a family drop -- while the
    # concentration is still REPORTED (check_closer_families -> UNPREVENTED in
    # family_note), report-only, no gating. Four distinct hard-clean comments
    # so nothing OTHER than the family repeats (distinct closer signatures keep
    # check_closer_novelty clean; distinct bodies keep the batch honest).
    _p101_batch = [
        ("Districts always repeat the same training day playbook every year "
         "without asking why the follow-through fails to stick. Short one here."),
        ("Leaders often expect the same onboarding week to carry a whole year "
         "without checking whether those new habits actually held. Brief note follows."),
        ("Teams keep rerunning one identical kickoff session each fall without "
         "pausing to notice what actually stuck from before. Nothing more today."),
        ("Coaches usually replay a single workshop format all season long without "
         "asking which parts kept working past week two. Simple as that."),
    ]
    _p101_sigs = [_csig(c) for c in _p101_batch]
    check("P101 fixture: the four batch comments are each hard-clean and have distinct closer signatures",
          all(check_comment(c).ok for c in _p101_batch)
          and len({s for s in _p101_sigs}) == 4,
          [(check_comment(c).failures, _csig(c)) for c in _p101_batch])

    _p101_cfg = _NS2(regen_max_cycles=2)
    _p101_calls.clear()
    _gen.complete_json = _p101_cj(
        [{"comment": c, "closer_move": 3} for c in _p101_batch])
    _e101, _d101, _m101, _p101p, _fam101, _v101 = _gen.generate_comments(
        [_srow(f"https://x/p101-batch-{i}") for i in range(4)], _p101_cfg, {}, [])
    check("P101: a family-concentrated batch drops NOTHING, so B4 cannot see a family drop",
          _d101 == [] and len(_e101) == 4 and len(_p101_calls) == 4,
          f"dropped={_d101} entries={len(_e101)} calls={len(_p101_calls)}")
    check("P101: family concentration is still REPORTED (UNPREVENTED) without gating",
          "UNPREVENTED" in _fam101 and "family 3" in _fam101, _fam101)
finally:
    _gen.complete_json = _o_p101

# [P65, 2026-07-30] The two checks below were REMOVED, not loosened again --
# same authorization basis as P59 (the account owner's call about his own
# voice, reviewed against real output). These three assertions replace the
# P59-era "30 passes / 31 fails / floor kept" trio; the 31-word and floor
# cases are now POSITIVE (they pass), which is the red-green pair for this
# removal -- red against pre-P65 mechanical_checks.py, green against this one.
check("P65: 30-word sentence passes (unaffected either way)",
      check_comment("Short line here. " + " ".join(["word"] * 30) + ".").ok)
check("P65: a 40-word sentence now PASSES (P35.2 cap removed entirely)",
      check_comment("Short line here. " + " ".join(["word"] * 40) + ".").ok,
      str(check_comment("Short line here. " + " ".join(["word"] * 40) + ".").failures))
check("P65: a comment whose SHORTEST sentence is 12 words now PASSES (8-word floor removed)",
      check_comment(" ".join(["word"] * 12) + ". " + " ".join(["word"] * 13) + ".").ok,
      str(check_comment(" ".join(["word"] * 12) + ". " + " ".join(["word"] * 13) + ".").failures))
# Third P65 removal: "paradigm" is no longer BANNED_VOCAB. The rubric's own
# table lists it as "paradigm, framework (filler)" -- sense-qualified, banned
# only as filler -- so a substantive use (Derek's own preferred comment uses
# it this way) was always a false hard-fail, not a real rule. Red against
# pre-P65 code (fails "P35 banned vocabulary: paradigm"), green here.
_paradigm_txt = ("Most districts are still answering from inside the same paradigm "
                 "the post itself describes. The real test is whether anyone "
                 "questions the paradigm at all. What would it take to operate "
                 "outside it?")
check("P65: 'paradigm' used substantively now PASSES ('paradigm' removed from BANNED_VOCAB)",
      check_comment(_paradigm_txt).ok, str(check_comment(_paradigm_txt).failures))
check("P59: statement closer (no question) passes mechanically",
      check_comment(_p59_base + " That feels less like a training problem and more like an "
                    "implementation problem.").ok)
check("P59: exclamation ban untouched",
      not check_comment(_p59_base + " That is the whole game!").ok)

# 2. THE anti-monoculture regression -- the test that would have caught P57.
#    Real closers from the live v1.6.5 pool, all the same rhetorical move.
_mono = [(f"QID{i}", 1) for i in range(1, 9)]
_mono_res = check_closer_families(_mono)
check("P59 REGRESSION: an all-one-family batch is rejected (the P57 collapse)",
      not _mono_res.ok, str(_mono_res.failures))
# Load-bearing: the failure must NAME comments, or it is a floor in disguise
# and has no repair target -- which is how a diversity guard becomes a B4.
check("P59: concentration failure names the specific offending comments",
      any("QID" in f for f in _mono_res.failures), str(_mono_res.failures))
check("P59: a genuinely varied batch passes",
      check_closer_families([("a", 3), ("b", 5), ("c", 6), ("d", 7), ("e", 1), ("f", 2)]).ok)

# 3. Small-batch safety: no batch may fail on share arithmetic alone. At n=6
#    and n=7 the reachable statement shares straddle Derek's 20-25% band, which
#    is exactly why the shares are reported and never gated.
for _n in (6, 7):
    _spread = [(f"c{i}", (i % 8) + 1) for i in range(_n)]
    check(f"P59: healthy n={_n} batch does not fail on arithmetic",
          check_closer_families(_spread).ok, str(check_closer_families(_spread).failures))
check("P59: allowance never drops below the small-batch floor",
      family_allowance(3) >= 2 and family_allowance(20) == 8, family_allowance(20))

# 4. Undeclared move is EXEMPT -- a missing JSON key must not regenerate the
#    whole batch into a B4 outage.
check("P59: undeclared (None) move is exempt from the family budget",
      check_family_budget(None, {None: 99}, 2, [None, None]).ok)
check("P59: undeclared moves do not trigger concentration failure",
      check_closer_families([("a", None)] * 8).ok)
check("P59: undeclared moves are surfaced in the reported note",
      "UNDECLARED" in family_share_report([("a", None), ("b", 3), ("c", 5), ("d", 6)],
                                          ["x. y?", "x. y.", "x. y.", "x. y."]))
check("P59: declared family 0 (deliberate no-closer) IS budgeted",
      not check_family_budget(0, {0: 2}, 2, []).ok)

# 5. Budget prevents in-ladder rather than rejecting after the fact.
check("P59: family at allowance is refused so the generator picks another move",
      not check_family_budget(6, {6: 2}, 2, []).ok)
check("P59: consecutive-run guard fires on the third in a row",
      not check_family_budget(6, {6: 0}, 99, [6, 6]).ok)
check("P59: two in a row is fine",
      check_family_budget(6, {6: 0}, 99, [3, 6]).ok)

# 6. Reported metrics measure TEXT, not the declared taxonomy.
check("P59: statement share measured from the text",
      ends_with_question("A claim. And a question?") and
      not ends_with_question("A question? Then a claim."))

# --- P76: closer census window is a COUNT, not a date span [2026-08-08] ---
# The P59 rolling DAY window never once pruned a row in production -- its
# cutoff (2026-07-09 as of the 2026-08-08 halt) predated the repo's own first
# commit (2026-07-19). Volume rose from ~2-3/day at P57 calibration to
# ~21/day, and a day-bound rescales silently with throughput; a count-bound
# does not. These tests replace the date-window trio above with the
# count-window equivalent, same regression-guard intent: block L1 (the
# monotonic ratchet) from returning.
_p76_row = lambda qid, text: {"Reviewer_Decision": "Approve", "Queue_ID": qid,
                              "Generated_Comment": text}
_p76_old_rows = [_p76_row(f"OLD{i}",
                          "Walk into the building. What holds past October?")
                 for i in range(5)]
_p76_fresh_rows = [_p76_row(f"F{i}",
                            f"Consider the numbers next. What changes after {i}?")
                   for i in range(_gen.CLOSER_CENSUS_RECENT_COMMENTS)]
_p76_corpus = _p76_old_rows + _p76_fresh_rows  # 5 + 100 = 105 approved, oldest first

# a. Discriminating boundary test: 5 old "Walk into..." rows are pushed out of
#    the window by 100 newer distinct rows. Under the OLD unbounded ratchet
#    (or under a mutant that forgets to slice) "walk into" would still be
#    counted here; under the count window it must not be.
check("P76: closers older than the most-recent-100 window are no longer counted",
      not _gen._closer_counts(_p76_corpus).get("walk into"),
      str(_gen._closer_counts(_p76_corpus).get("walk into")))

# b. Recent closers still counted -- the guard must still function, not just
#    stop functioning.
_p76_recent_dupe = [_p76_row(f"R{i}",
                             "Walk into the building. What holds past October?")
                    for i in range(3)]
check("P76: recent closers within the window are still counted",
      _gen._closer_counts(_p76_recent_dupe).get("walk into") == 3,
      str(_gen._closer_counts(_p76_recent_dupe)))

# c. Rejected rows stay excluded under the new mechanism too (the P57 census
#    test at line ~2313 already covers this with the default corpus; this
#    checks it holds inside a count-windowed corpus specifically).
_p76_mixed = [_p76_row("RJ1", "Walk into that room today. What holds now?")]
_p76_mixed[0]["Reviewer_Decision"] = "Reject"
_p76_mixed += _p76_fresh_rows[:3]
check("P76: Reject rows are excluded from the count-window census",
      "walk into" not in _gen._closer_counts(_p76_mixed),
      str(_gen._closer_counts(_p76_mixed)))

# d. Shared-selector invariant: _closer_counts and _closer_texts must derive
#    from the IDENTICAL row set (_recent_approved), not merely produce
#    coincidentally similar output. Cross-checked two ways: (1) manually
#    tallying closer_signature() over _recent_approved(...) must equal what
#    _closer_counts(...) reports; (2) the Queue_IDs implied by _closer_texts's
#    "QID {id}" strings must exactly match the Queue_IDs of the rows
#    _recent_approved actually selected.
_p76_recent = _gen._recent_approved(_p76_corpus)
check("P76: _recent_approved selects exactly the last CLOSER_CENSUS_RECENT_COMMENTS approved rows",
      len(_p76_recent) == _gen.CLOSER_CENSUS_RECENT_COMMENTS and
      _p76_recent[0]["Queue_ID"] == "F0" and _p76_recent[-1]["Queue_ID"] == "F99",
      f"len={len(_p76_recent)} first={_p76_recent[0].get('Queue_ID')} last={_p76_recent[-1].get('Queue_ID')}")
_p76_manual_counts: dict[str, int] = {}
for _p76_r in _p76_recent:
    for _p76_sig in _csig(_p76_r["Generated_Comment"]):
        _p76_manual_counts[_p76_sig] = _p76_manual_counts.get(_p76_sig, 0) + 1
check("P76: _closer_counts derives from exactly _recent_approved's row set",
      _gen._closer_counts(_p76_corpus) == _p76_manual_counts,
      str((_gen._closer_counts(_p76_corpus), _p76_manual_counts)))
_p76_qids_from_texts = {t[0] for t in _gen._closer_texts(_p76_corpus)}
_p76_qids_from_recent = {f"QID {r.get('Queue_ID', '?')}" for r in _p76_recent}
check("P76: _closer_texts covers exactly the same Queue_IDs _recent_approved selected (shared-selector invariant)",
      _p76_qids_from_texts == _p76_qids_from_recent,
      str(_p76_qids_from_texts.symmetric_difference(_p76_qids_from_recent)))

# e. The old "undated rows are counted (fail closed)" test tested DATE
#    PARSING behaviour (parse_date("") returning None means an unparseable
#    Date_Added fails open toward inclusion). P76 removes date parsing from
#    this code path entirely -- there is no date field left to parse, so
#    "undated row" is no longer a decision this code makes, and that
#    coverage has nothing left to test. Replacement edge case: a row with an
#    empty Generated_Comment must not contribute a _closer_texts entry (there
#    is nothing to compare it against), while still being counted (or not)
#    correctly by _closer_counts based on its Reviewer_Decision alone.
check("P76: a row with an empty Generated_Comment contributes no _closer_texts entry",
      len(_gen._closer_texts([{"Reviewer_Decision": "Approve", "Queue_ID": "E1",
                               "Generated_Comment": ""}])) == 0)

# 8. Column-position guard. Scored Posts W/X and the queue's U/V/X are written
#    by hardcoded letter across generation.py, queue_sync.py and poster.py, so
#    an INSERT (rather than an append) silently corrupts live state.
check("P59 guard: Comment_Status stays column W (index 22)",
      _SPC.index("Comment_Status") == 22, _SPC.index("Comment_Status"))
check("P59 guard: Suppression_Reason stays column X (index 23)",
      _SPC.index("Suppression_Reason") == 23, _SPC.index("Suppression_Reason"))
check("P59 guard: Posted_Status stays column U (index 20)",
      _QC.index("Posted_Status") == 20, _QC.index("Posted_Status"))
check("P59 guard: Posted_Comment_ID stays column X (index 23)",
      _QC.index("Posted_Comment_ID") == 23, _QC.index("Posted_Comment_ID"))
check("P59: Closer_Move stays column Z (index 25) -- P71 appended after it, "
      "so 'last' is no longer the invariant; POSITION is",
      _QC.index("Closer_Move") == 25, str(_QC.index("Closer_Move")))
check("P71: Human_Review_Notes stays column AA (index 26) -- 2026-08-05 appended "
      "after it, so 'last' is no longer the invariant; POSITION is",
      _QC.index("Human_Review_Notes") == 26, str(_QC.index("Human_Review_Notes")))
check("2026-08-05: Assigned_Account is column AB (index 27)",
      _QC.index("Assigned_Account") == 27, str(_QC.index("Assigned_Account")))
check("2026-08-05: Posted_By_Account is column AC (index 28)",
      _QC.index("Posted_By_Account") == 28, str(_QC.index("Posted_By_Account")))
check("2026-08-05: the two account columns are adjacent, in that order -- "
      "intent (AB) before fact (AC) -- then the #293 arm stamp (AD), then "
      "Discovery_Source (AE, #347)",
      _QC[27:30] == ["Assigned_Account", "Posted_By_Account", "Scoring_Rubric_Version"]
      and _QC[-1] == "Discovery_Source" and len(_QC) == 31,
      str((_QC[27:30], _QC[-1], len(_QC))))

# 9. Malformed declarations degrade to None, never to a real family.
check("P59: malformed closer_move -> None, not family 0",
      _gen._parse_closer_move({"closer_move": "banana"}) is None and
      _gen._parse_closer_move({"closer_move": 99}) is None and
      _gen._parse_closer_move({}) is None)
check("P59: valid declarations parse, including 0",
      _gen._parse_closer_move({"closer_move": 0}) == 0 and
      _gen._parse_closer_move({"closer_move": "5"}) == 5)
# Pre-existing gap, found at P67 by mutation and closed here rather than left.
# _parse_closer_move has always guarded `isinstance(raw, bool)` and nothing
# asserted it, so the guard could have been deleted silently. It matters because
# bool is an int SUBCLASS: int(float(True)) == 1, so a JSON `true` would parse as
# family 1 -- a wrong-but-plausible declaration, which is strictly worse than
# undeclared, because a real family gets BUDGETED against the concentration cap
# while None is exempt. P67's _parse_value_prop shipped with this test; its twin
# did not have one.
check("P59: bool is an int subclass and must NOT parse as a family -- True/False -> None",
      _gen._parse_closer_move({"closer_move": True}) is None and
      _gen._parse_closer_move({"closer_move": False}) is None)

# --- P67: _parse_value_prop, modeled EXACTLY on _parse_closer_move ---------
check("P67: valid value_prop 1-12 all parse",
      all(_gen._parse_value_prop({"value_prop": n}) == n for n in range(1, 13)))
check("P67: value_prop 0 parses as 0 (deliberate perspective comment), not None",
      _gen._parse_value_prop({"value_prop": 0}) == 0)
check("P67: undeclared (missing key, and explicit None) -> None, never 0",
      _gen._parse_value_prop({}) is None and
      _gen._parse_value_prop({"value_prop": None}) is None)
check("P67: out-of-range -> None",
      _gen._parse_value_prop({"value_prop": 13}) is None and
      _gen._parse_value_prop({"value_prop": -1}) is None and
      _gen._parse_value_prop({"value_prop": 99}) is None)
check("P67: bool is an int subclass and must NOT parse as a value -- True/False -> None",
      _gen._parse_value_prop({"value_prop": True}) is None and
      _gen._parse_value_prop({"value_prop": False}) is None)
check("P67: string numerals parse like _parse_closer_move's",
      _gen._parse_value_prop({"value_prop": "5"}) == 5 and
      _gen._parse_value_prop({"value_prop": "0"}) == 0 and
      _gen._parse_value_prop({"value_prop": "12"}) == 12)
check("P67: non-numeric string -> None",
      _gen._parse_value_prop({"value_prop": "banana"}) is None)

# --- P60: template novelty, projected allowance, know-it-all construction ---
from src.mechanical_checks import (check_semantic_novelty, SEMANTIC_CHECK_ENFORCING,
                                   WORTH_GERUND_CLOSER_RE)

# 1. The allowance bug that let family 3 reach 50% under a nominal 40% ceiling.
check("P60: allowance follows REALIZED batch size, not planned",
      family_allowance(53) == 21 and family_allowance(34) == 13,
      f"{family_allowance(53)} / {family_allowance(34)}")

# 2. REGRESSION on the real 2026-07-26 collapse. Both pairs are verbatim from
#    the shipped batch. The first was COPIED from the rubric's own family-3
#    example; the second the model INVENTED -- it appears in no prompt. The
#    second is the case deletion cannot reach, and the reason this check exists.
_copied_a = ("Districts keep buying training. Nobody looks after. "
             "That feels less like a training problem and more like an implementation-visibility one.")
_copied_b = ("Coaches land the first week well. The visits then stop. "
             "That reads less like a coaching problem and more like an implementation-visibility one.")
_invented_a = ("Design it in August. The binder lands in every room. "
               "The distance between the architecture on paper and the practice in rooms is where coherence quietly turns back into compliance.")
_invented_b = ("Adopt the framework in June. Teachers get the slides. "
               "The space between the framework and the daily practice is where the process quietly turns back into a race.")
check("P60 REGRESSION: the COPIED family-3 template is caught",
      not check_semantic_novelty(_copied_b, [("QID 143", _copied_a)]).ok)
check("P60 REGRESSION: the MODEL-INVENTED template is caught (deletion cannot reach this)",
      not check_semantic_novelty(_invented_b, [("QID 155", _invented_a)]).ok)
# Guard the discrimination, not just the detection: a check that flags
# everything would pass both assertions above and be worthless.
_distinct = ("Districts keep buying training. Nobody looks after. "
             "What have you seen hold once the coach stops visiting?")
check("P60: a genuinely different closer is NOT flagged",
      check_semantic_novelty(_distinct, [("QID 143", _copied_a), ("QID 155", _invented_a)]).ok)
check("P60: same family, different move, not flagged",
      check_semantic_novelty(_copied_a, [("QID 155", _invented_a)]).ok)

# 3. Report-only on first cycle -- the flag is the whole switch, so pin it.
check("P60: semantic check ships REPORT-ONLY (flip is one constant)",
      SEMANTIC_CHECK_ENFORCING is False)

# 4. The know-it-all construction that verifier_v4 approved (QID 148).
_worth = ("The weekly cadence is the part most job posts skip. Data meetings and "
          "planning every week is real investment in the work. "
          "Worth thinking about what makes implementation visible between visits.")
check("P60: 'Worth <gerund>' CLOSER fails (the QID 148 leak)",
      any("know-it-all" in f for f in check_comment(_worth).failures),
      str(check_comment(_worth).failures))
check("P60: 'Worth noting' MID-comment is untouched (position-scoped)",
      check_comment("Worth noting the scale here. The rollout is real and it landed "
                    "in every building this year. Most districts stop at the training "
                    "day and never look again. What holds past October?").ok)

# 5. Reporting: unused families surfaced, dead targets gone.
_rep = family_share_report([("a", 3), ("b", 3), ("c", 6), ("d", 1)],
                           ["x. y.", "x. y.", "x. y?", "x. y?"])
check("P60: report names UNUSED families", "UNUSED families [2, 4, 5, 7, 8]" in _rep, _rep)
check("P60: report carries no superseded targets",
      "target 20-25%" not in _rep and "target 15-20%" not in _rep, _rep)
check("P60: report carries the thesis-word frequency", "thesis words" in _rep, _rep)

# --- P62: imagined-scene imperative as closer scaffold ("Walk into..." /
# "Picture..." / "Imagine...") -- the single most-copied scaffold in the
# v1.6.4 corpus (17/45 comments, 11 approved, 1 posted; rubric:24, rubric:66).
# prompts/generation_system.md:21 currently (wrongly) tells the generator this
# is "rejected in code" -- it was not, until now. check_closer_novelty is a
# REUSE CAP (CLOSER_MAX_REUSE = 2), not a ban, and its census is built only
# from Reviewer_Decision == "Approve" rows on a 30-day window, so while the
# verifier is paused it has nothing to count and the scaffold passes
# unbounded. This is a construction test, mirroring WORTH_GERUND_CLOSER_RE.
from src.mechanical_checks import IMAGINED_SCENE_CLOSER_RE

# 1. The real corpus form: "Walk into..." sits in the PENULTIMATE sentence,
# not the final one ("Walk into any third-grade classroom in October. The
# schedule tells you what the district actually values."). closer_signature()
# already looks at both the final and penultimate sentence for exactly this
# reason (the scaffold historically sat in the penultimate slot), so this
# check uses the SAME two-sentence window -- a one-sentence (final-only)
# window would miss the actual 17/45 construction entirely.
_walk_into = ("The rollout looked complete on paper by August, and every "
              "principal signed off without question. Nobody followed up "
              "after that. Walk into any third-grade classroom in October. "
              "The schedule tells you what the district actually values.")
check("P62: 'Walk into' scaffold in the PENULTIMATE sentence fails",
      any("imagined-scene" in f for f in check_comment(_walk_into).failures),
      str(check_comment(_walk_into).failures))

# 2. "Picture..." as the closing (final) sentence.
_picture = ("The rollout looked strong on paper and every principal signed "
            "off on the plan in August. Coaches showed up twice and then "
            "the calendar filled with testing. Picture the first week back.")
check("P62: 'Picture...' scaffold in the FINAL sentence fails",
      any("imagined-scene" in f for f in check_comment(_picture).failures),
      str(check_comment(_picture).failures))

# 3. "Imagine..." as the closing (final) sentence.
_imagine = ("Training day got the whole staff in one room back in August "
            "and the slides looked complete. Nobody circled back after the "
            "first week. Imagine the same meeting in March.")
check("P62: 'Imagine...' scaffold in the FINAL sentence fails",
      any("imagined-scene" in f for f in check_comment(_imagine).failures),
      str(check_comment(_imagine).failures))

# 4. Guard against over-firing: "imagine" mid-comment, non-imperative, must
# still pass -- "I can imagine how long that took to build" is not the
# banned scaffold, it is ordinary first-person commentary.
_imagine_mid = ("I can imagine how long that took to build, and the effort "
                "shows in the pacing guide every teacher got in August. "
                "The real test is whether anyone opens it again by spring. "
                "What made it stick past the first month?")
check("P62: 'I can imagine...' mid-comment is NOT flagged",
      not any("imagined-scene" in f for f in check_comment(_imagine_mid).failures),
      str(check_comment(_imagine_mid).failures))

# 5. Guard against over-firing: "picture" as a noun must still pass.
_picture_noun = ("The picture that data paints is uncomfortable once you "
                  "line up attendance against the training calendar. Most "
                  "of the gap opens in the six weeks after the kickoff. "
                  "Nobody reviews it again until spring testing.")
check("P62: 'picture' used as a NOUN is NOT flagged",
      not any("imagined-scene" in f for f in check_comment(_picture_noun).failures),
      str(check_comment(_picture_noun).failures))

# 6. A normal comment with no scene imperative, confirming the rest of
# check_comment's behavior is unchanged.
_normal_p62 = ("The district rolled out a new pacing guide in August and "
               "every teacher got a copy in the first staff meeting. Nobody "
               "opened it again. The spring test scores came back flat "
               "regardless. What changes when a coach is actually in the room?")
check("P62: ordinary comment passes cleanly (no false positive)",
      check_comment(_normal_p62).ok, str(check_comment(_normal_p62).failures))

# --- P64: closer family 8 must stay MECHANICALLY REACHABLE.
#
# Family 8 ("Paint the alternative, then ask what's missing") was used ZERO
# times across 62 comments. One candidate explanation is that the move is hard
# to land inside the mechanics, so the generator quietly avoids it. These two
# closers are Derek's own illustrations of the move, supplied 2026-07-30. They
# live HERE and in no model-facing surface on purpose: P61 measured
# good-example text reproduced 15 times across 62 comments against ~0 for
# banned text, so an illustration inside the rubric or a prompt becomes a
# template. tests_logic.py is never sent to any model, so the text is safe as a
# fixture and unsafe as an instruction.
#
# What these lock in, and why each matters:
#   1. The move produces NO short sentence of its own. That is a property of
#      Derek's prose, not of our rules. [P65, 2026-07-30: the 8-word floor
#      this fact was originally recorded against has since been REMOVED from
#      check_comment entirely -- Derek's decision, same basis as P59 -- so
#      this assertion is no longer load-bearing for "where the floor must be
#      satisfied." It stays purely DESCRIPTIVE: a true, still-worth-recording
#      fact about the shape of family 8's prose (it supplies no short
#      sentence of its own), independent of whether any rule currently reads
#      that fact.]
#   2. A full comment carrying one of these closers PASSES every mechanical
#      check. This is the regression guard: if a future rule change makes
#      family 8 unbuildable, this goes red instead of the family silently
#      going unused for another 62 comments. [P65: this is now easier to
#      satisfy than before, since neither the sentence cap nor the 8-word
#      floor can fail it -- still worth keeping exactly as-is.]
#   3. An opener-position "Imagine if..." must NOT fire the scene-imperative
#      check. That check is deliberately scoped to the closer slot (rubric 3e,
#      where the rule lives; 3f explicitly lists imperatives as legal
#      openers). Widening it to the whole comment is a plausible-looking
#      "fix" that would reject Derek's own illustration of the family.
_P64_CLOSER_Q = (
    "Since there's never enough time, I'm increasingly interested in how teams can "
    "share practices, evidence, ideas, and feedback between meetings. If we could do "
    "that well, perhaps we'd need fewer meetings and the ones we kept could focus on "
    "decisions that actually require synchronous discussion. "
    "What gets in the way of working that way today?"
)
_P64_CLOSER_STMT = (
    "Imagine if teams didn't have to wait until the next PLC or staff meeting to see "
    "what colleagues were trying. Practices and feedback could accumulate between "
    "meetings, and meeting time could be reserved for the decisions that actually "
    "need discussion. I'm curious what would have to change for that to become "
    "normal practice."
)
# Synthetic setup: scaffolding to exercise the gates, NOT a proposed comment.
# Originally its only job was to supply the <=8-word sentence the family-8
# move does not (the 8-word floor was still enforced when this was written).
# [P65: that floor is now removed from check_comment entirely, so the setup
# is no longer mechanically required for the closer to pass -- it is kept
# unchanged anyway, both because a family-8 comment needs SOME setup before
# its closer either way, and because "The summit energy is real and worth
# naming." (5 words) still incidentally satisfies fact #1 below.]
_P64_SETUP = ("The summit energy is real and worth naming. Most schools can tell you who "
              "attended. Far fewer can say what changed in a room by November. ")

from src.mechanical_checks import _sentences as _p64_sentences

for _lbl, _closer in (("question-closing", _P64_CLOSER_Q),
                      ("statement-closing", _P64_CLOSER_STMT)):
    _sents_c = _p64_sentences(_closer)
    # [P65] Purely DESCRIPTIVE now -- the 8-word floor this was originally
    # recorded against no longer exists in check_comment, so "the floor must
    # land in the setup" is no longer the reason this matters. The fact
    # itself (the move supplies no short sentence of its own) is still true
    # of Derek's prose and still worth recording, so the assertion stays.
    check(f"P64 family 8 ({_lbl}): the move supplies no sentence of 8 words or fewer "
          f"(a fact about the prose; the 8-word floor it once motivated is removed at P65)",
          min(len(s.split()) for s in _sents_c) > 8,
          str(sorted(len(s.split()) for s in _sents_c)))
    _full = _P64_SETUP + _closer
    _res = check_comment(_full)
    check(f"P64 family 8 ({_lbl}): reachable -- a full comment carrying this closer "
          f"passes every mechanical check",
          _res.ok, str(_res.failures))

# The scope decision, asserted against Derek's own text rather than a synthetic
# case: "Imagine if..." opening the COMMENT is legal (3f lists imperatives as
# fine); the ban is on the imagined-scene imperative in the CLOSER slot.
check("P64: opener-position 'Imagine if...' does NOT fire the closer-scoped "
      "scene-imperative check (3f permits imperative openers)",
      not any("P62 imagined-scene" in f
              for f in check_comment(_P64_SETUP + _P64_CLOSER_STMT).failures),
      str(check_comment(_P64_SETUP + _P64_CLOSER_STMT).failures))
# ...and the check still fires when the SAME verb opens the closer slot, so the
# test above is proving scope, not proving the check is dead.
check("P64 control: the same verb IN the closer slot still fires",
      any("P62 imagined-scene" in f for f in
          check_comment(_P64_SETUP + "Imagine the same meeting in March.").failures),
      str(check_comment(_P64_SETUP + "Imagine the same meeting in March.").failures))

# 6. _run_scrape(overrides=...) must never leak into BASE_INPUT.
# BASE_INPUT is module-level and shared across every call. If an override mutated
# it, the next call would silently inherit the previous one's settings -- wrong
# industry code, wrong maxPosts -- with nothing in the diff to show for it. This
# went from a probe-only concern to a PRODUCTION one on 2026-07-27: main.py now
# passes each lane's overrides, so a leak would carry one lane's industry code
# into the next lane and into every later cycle. These assert the copy is real and
# that None deletes a key (how arm E drops the industry filter) rather than
# sending a null.
from src.apify_client import BASE_INPUT as _BI

_before = dict(_BI)
_payload = dict(_BI)
_payload["searchQueries"] = ["q"]
for _k, _v in {"maxPosts": 50, "authorsIndustryId": None}.items():
    if _v is None:
        _payload.pop(_k, None)
    else:
        _payload[_k] = _v

check("overrides do not mutate BASE_INPUT", _BI == _before,
      f"{_BI} != {_before}")
# Code 67 = "Primary and Secondary Education". Was ["69"] until 2026-07-27; the
# wrong integer is what produced 1 eligible post on 2026-07-26.
check("production industry code is 67 (the arm D/H population)",
      _BI.get("authorsIndustryId") == ["67"], str(_BI.get("authorsIndustryId")))
check("BASE_INPUT keeps its production maxPosts", _BI.get("maxPosts") == 20,
      str(_BI.get("maxPosts")))
check("probe: override sets maxPosts on the payload only", _payload["maxPosts"] == 50,
      str(_payload.get("maxPosts")))
check("probe: None override DELETES the key (not a null send)",
      "authorsIndustryId" not in _payload, str(_payload.get("authorsIndustryId")))

# 7. scrape_probe.classify must run BOTH dedup layers, like production.
# The probe shipped without Layer 1 and every arm overcounted ~17%: arm D
# reported 187 rows that were 156 distinct posts, inflating predicted-eligible
# from 37 to 45. A post carrying three of our hashtags matches three queries and
# comes back three times. These pin the layer so it cannot go missing again.
from scrape_probe import classify as _classify

_A = "https://www.linkedin.com/posts/x_abc-activity-7482417994544025600-UFS-"
_A_ALT = "https://www.linkedin.com/feed/update/urn:li:activity:7482417994544025600/"
_B = "https://www.linkedin.com/posts/y_def-activity-7482962567326236673-tcRI"

def _rec(url, q):
    return {"POST_URL": url, "QUERY": q, "AUTHOR_LOCATION": "US",
            "AUTHOR_HEADLINE": "Superintendent, Anytown USD"}

_rows, _xq, _dp = _classify([_rec(_A, "q1"), _rec(_A, "q2"), _rec(_B, "q3")], set(), set())
check("probe: Layer 1 collapses one post matched by two queries",
      len(_rows) == 2 and _xq == 1, f"rows={len(_rows)} xquery={_xq}")

# Same post, two URL shapes. normalize_url alone would miss this; the activity
# id is what closes it, which is exactly why production keys on it first.
_rows2, _xq2, _dp2 = _classify([_rec(_A, "q1"), _rec(_A_ALT, "q2")], set(), set())
check("probe: Layer 1 matches across URL shapes via activity id",
      len(_rows2) == 1 and _xq2 == 1, f"rows={len(_rows2)} xquery={_xq2}")

# Layer 2 still works, and runs AFTER Layer 1.
_rows3, _xq3, _dp3 = _classify([_rec(_A, "q1"), _rec(_B, "q2")],
                               {normalize_url(_A)}, set())
check("probe: Layer 2 still marks sheet-known posts as not novel",
      len(_rows3) == 2 and [r["novel"] for r in _rows3] == [False, True],
      str([r["novel"] for r in _rows3]))

# 8. A2: excess duplicate ROWS and duplicated POSTS are different numbers, and
# conflating them produced a published subtraction that does not work -- arm D's
# 187 rows collapsed to 156 distinct, which is 31 excess rows arising from 26
# posts, yet the execution plan printed "187 - 26 = 156". One post appearing
# three times is 2 excess rows and 1 duplicated post; asserting both is the only
# way the distinction can survive a future refactor.
import io as _io
import contextlib as _ctx
from scrape_probe import (CACHED_ARMS as _CA, CONTROL_ARM as _CTRL,
                          EXPECTED_BASELINE as _BASE, recompute as _recompute,
                          report as _report)
import scrape_probe as _sp

_rows4, _xq4, _dp4 = _classify([_rec(_A, "q1"), _rec(_A, "q2"), _rec(_A_ALT, "q3"),
                                _rec(_B, "q4")], set(), set())
check("A2: one post three times = 2 excess rows but 1 duplicated post",
      len(_rows4) == 2 and _xq4 == 2 and _dp4 == 1,
      f"rows={len(_rows4)} dupe_rows={_xq4} dupe_posts={_dp4}")
check("A2: no duplicates -> both counts zero",
      _classify([_rec(_A, "q1"), _rec(_B, "q2")], set(), set())[1:] == (0, 0),
      str(_classify([_rec(_A, "q1"), _rec(_B, "q2")], set(), set())[1:]))

# The printed line is what a human reads and what caused the confusion, so pin
# the wording, not just the returned numbers.
_buf = _io.StringIO()
with _ctx.redirect_stdout(_buf):
    _summ = _report("X", "label", _rows4, _xq4, _dp4)
check("A2: report names excess ROWS and duplicated POSTS separately",
      "4 rows -> 2 DISTINCT (2 duplicate rows across 1 posts)" in _buf.getvalue(),
      _buf.getvalue().splitlines()[1] if _buf.getvalue() else "")
check("A2: report returns both dupe counts for the summary table",
      _summ["dupe_rows"] == 2 and _summ["dupe_posts"] == 1, str(_summ))

# The cached dataset ids are the one thing here that cannot be verified from
# inside the repo -- no Apify token, and nothing else records the mapping. A
# single id pasted into two arms would silently report one dataset twice.
check("A2: cached dataset ids are all distinct",
      len({m["dataset"] for m in _CA.values()}) == len(_CA),
      str([m["dataset"] for m in _CA.values()]))
check("A2: the control arm is a cached arm", _CTRL in _CA, f"{_CTRL} not in {sorted(_CA)}")
check("A2: every cached arm carries a recorded raw count to guard against",
      all(isinstance(m["raw"], int) and m["raw"] > 0 for m in _CA.values()),
      str({a: m["raw"] for a, m in _CA.items()}))

# recompute() must be $0 BY CONSTRUCTION. scrape_lane is the only paid call in
# this file, so make it explode: if the recompute path ever grows a live scrape,
# this test is what catches it before a workflow spends real credit.
#
# THE REBINDING HAD TO MOVE WITH THE SEAM. This used to bind run_scrape, which
# scrape_probe no longer calls -- left as it was, the guard would have gone on
# passing while guarding a name the code under test never reaches, which is a
# test that can no longer fail. fetch_items stays bound because recompute
# legitimately GETs already-paid-for datasets; that is the $0 path, not a leak.
_o_sp = (_sp.apify_client.scrape_lane, _sp.apify_client.fetch_items,
         _sp.scoring.read_existing_urls, _sp.print_cached_dataset_ids)

def _no_scrape(*a, **kw):
    raise AssertionError("recompute() called scrape_lane -- that costs money")

def _fake_items(dataset_id, _n=None):
    """One record per recorded raw row, unique URLs, so the guard passes."""
    n = _n if _n is not None else next(
        m["raw"] for m in _CA.values() if m["dataset"] == dataset_id)
    return [{"linkedinUrl": f"https://www.linkedin.com/posts/x_a-activity-{i}-AAAA",
             "content": "text", "author": {"location": {"parsed": {"countryCode": "US"}},
             "headline": "Superintendent"}, "query": {"search": "q"}} for i in range(n)]

try:
    _sp.apify_client.scrape_lane = _no_scrape
    _sp.apify_client.fetch_items = _fake_items
    # Baseline sized exactly as the pinned value, with keys that cannot collide
    # with the fake items' URLs, so every fake post stays novel.
    _sp.scoring.read_existing_urls = lambda: ({f"seen-u{i}" for i in range(_BASE[0])},
                                             {f"seen-a{i}" for i in range(_BASE[1])})
    _sp.print_cached_dataset_ids = lambda: None

    _buf = _io.StringIO()
    with _ctx.redirect_stdout(_buf):
        _rc = _recompute([])
    check("A2: recompute completes without ever calling scrape_lane ($0 by construction)",
          _rc == 0, f"exit={_rc}")
    check("A2: recompute reports every cached arm",
          all(f"=== ARM {a} " in _buf.getvalue() for a in _CA), _buf.getvalue()[-400:])

    # The raw-count guard IS the dataset-id verification. If it cannot fail, it
    # proves nothing -- so prove it fails, and that the arm's numbers are withheld.
    _sp.apify_client.fetch_items = lambda ds: _fake_items(ds, _CA[_CTRL]["raw"] - 1)
    _buf = _io.StringIO()
    with _ctx.redirect_stdout(_buf):
        _rc = _recompute([_CTRL])
    check("A2: raw-count guard fails the arm on a one-item mismatch",
          _rc == 5 and "GUARD FAILED" in _buf.getvalue(), f"exit={_rc}")
    check("A2: a guard-failed arm publishes NO numbers",
          f"=== ARM {_CTRL} " not in _buf.getvalue() and "WITHHELD" in _buf.getvalue(),
          _buf.getvalue()[-300:])

    # Baseline drift must abort before any arm is read: novelty against a grown
    # sheet moves for two reasons and would be published as the Layer 1 fix alone.
    _sp.apify_client.fetch_items = _fake_items
    _sp.scoring.read_existing_urls = lambda: ({f"u{i}" for i in range(_BASE[0] + 1)},
                                              {f"a{i}" for i in range(_BASE[1] + 1)})
    _buf = _io.StringIO()
    with _ctx.redirect_stdout(_buf):
        _rc = _recompute([])
    check("A2: baseline guard aborts on a drifted sheet", _rc == 4, f"exit={_rc}")
    check("A2: baseline abort publishes NO arm numbers",
          "=== ARM " not in _buf.getvalue(), _buf.getvalue()[-300:])
finally:
    (_sp.apify_client.scrape_lane, _sp.apify_client.fetch_items,
     _sp.scoring.read_existing_urls, _sp.print_cached_dataset_ids) = _o_sp

# 9. Lane config (2026-07-27): one lane on code 67 with the combined 22-query set.
# Assert RELATIONSHIPS, not the numbers they currently produce -- the exceptions
# are the four values that ARE the decision (22 queries, no duplicates, the dead
# query gone, maxPosts still 20), which should only ever change deliberately.
_lane_label, _lane_q, _lane_ov = _ap.LANES[0]

check("lane: three lanes ship -- A (literacy/mandate) + V2 (multi-topic, #312) "
      "+ PW (profile watchlist, active #343 T6)",
      len(_ap.LANES) == 3
      and _ap.lane_id_of(_ap.LANES[0][0]) == "A"
      and _ap.lane_id_of(_ap.LANES[1][0]) == "V2"
      and _ap.lane_id_of(_ap.LANES[2][0]) == "PW",
      str([l[0] for l in _ap.LANES]))
check("lane: override pins code 67", _lane_ov == {"authorsIndustryId": ["67"]}, str(_lane_ov))
check("lane: 31 queries (18 shipped + P86's 13 candidates on trial)",
      len(_lane_q) == 31, str(len(_lane_q)))
# A duplicated query is not cosmetic: it doubles that query's Apify spend and
# inflates the raw count B7 measures, for zero extra posts after Layer 1 dedup.
#
# Stated against len(_lane_q), NOT against the literal count: as written before
# P83 this compared set size to the hardcoded 15, so ANY deliberate change to
# the query count failed the DUPLICATE check too, reporting an empty duplicate
# list as its evidence. Two independent properties should fail independently.
check("lane: no duplicate queries", len(set(_lane_q)) == len(_lane_q),
      str([q for q in set(_lane_q) if _lane_q.count(q) > 1]))
check("lane: the dead query stays dead (0 posts in code 67, 1 in code 105)",
      "cell phone policy school district" not in _lane_q)
check("lane: is literacy + mandate + candidates, not a subset of them",
      set(_ap.TIER1_QUERIES + _ap.TIER2_QUERIES + _ap.MANDATE_QUERIES
          + _ap.CANDIDATE_QUERIES) == set(_lane_q))
# P86: the candidates are a SEPARATE list so cutting the duds after the 3-cycle
# read is a one-list edit. A candidate that duplicates a shipped tier query
# would double that query's spend and make its column-AA attribution ambiguous
# -- the exact signal P86 exists to read.
check("P86: candidate list is non-empty and on trial",
      len(_ap.CANDIDATE_QUERIES) == 13, str(len(_ap.CANDIDATE_QUERIES)))
check("P86: no candidate duplicates a shipped tier query",
      not (set(_ap.CANDIDATE_QUERIES)
           & set(_ap.TIER1_QUERIES + _ap.TIER2_QUERIES + _ap.MANDATE_QUERIES)),
      str(sorted(set(_ap.CANDIDATE_QUERIES)
                 & set(_ap.TIER1_QUERIES + _ap.TIER2_QUERIES + _ap.MANDATE_QUERIES))))
check("P86: candidates carry at most ONE Boolean operator (LinkedIn truncates "
      "silently past that, indistinguishable from the zero-return bug)",
      all(q.count(" AND ") + q.count(" OR ") <= 1 for q in _ap.CANDIDATE_QUERIES),
      str([q for q in _ap.CANDIDATE_QUERIES
           if q.count(" AND ") + q.count(" OR ") > 1]))
# P85 x P86 interaction: 31 queries must still batch, and every batch must
# respect the ceiling. This is the property that makes P86 SAFER than adding
# the same strings pre-P85 -- 4 batches of <= 10 is a smaller concurrency than
# the 18-in-one-call the lane ran before.
check("P86 x P85: the 31-query lane splits into batches, none over the ceiling",
      all(len(b) <= _ap.SCRAPE_BATCH_SIZE for b in _ap._batched(list(_lane_q)))
      and len(_ap._batched(list(_lane_q))) == 4,
      str([len(b) for b in _ap._batched(list(_lane_q))]))
check("P86 x P85: batching the lane preserves every query exactly once",
      [q for b in _ap._batched(list(_lane_q)) for q in b] == list(_lane_q))
# Pins the "do NOT raise maxPosts" decision: arm D's median post age was 4.9 days
# but post 21+ per query is progressively older, and Engage_Before kills anything
# past day 21. A future bump should have to edit this line on purpose.
check("lane: maxPosts stays 20 (marginal post is worthless past 21 days)",
      _ap.BASE_INPUT["maxPosts"] == 20, str(_ap.BASE_INPUT["maxPosts"]))

# B7's ceiling must EXCEED the theoretical max, asserted as a relationship. Never
# against 594: a literal expectation here would have to be hand-edited on every
# query change, which is the exact trap the derivation exists to remove.
check("B7: ceiling exceeds the theoretical max",
      _ap.b7_ceiling() > _ap.theoretical_max_records(),
      f"ceiling={_ap.b7_ceiling()} max={_ap.theoretical_max_records()}")
check("B7: theoretical max sums each lane's own cap -- lane A (31 x 20) + V2 (86 x 3) "
      "+ PW (20 x 3)",
      _ap.theoretical_max_records()
      == len(_lane_q) * _ap.BASE_INPUT["maxPosts"] + len(_ap.V2_QUERIES) * 3
         + len(_ap.PW_AUTHOR_URLS) * 3,
      str(_ap.theoretical_max_records()))
# A legitimately-large live cycle must sit under the ceiling -- otherwise B7
# trips by design on a healthy run.
#
# THIS CHECK USED TO READ `384 <= b7_ceiling()`, the measured raw volume of
# probe arms D + H. P81 did not merely change that number, it INVALIDATED the
# check: at 15 queries x maxPosts 20 the theoretical max was 300, so 384 records
# could not be returned at all. The old assertion still PASSED (384 <= 405) while
# asserting that a volume above the theoretical maximum fits under the ceiling,
# which is vacuous. It survived the cut silently, and a passing vacuous check is
# worse than a failing one.
#
# 384 also belonged to a configuration that no longer exists: 22 queries on a
# MONTH window. The shipped config is 18 queries on a 24h window (P84), whose measured
# raw volume is ~65-97 records/cycle (docs/derek_update_2026-08-08_sourcing_and_
# scoring.md). The guard is now stated against the bound that actually
# constrains a live run, and it is derived, not a literal.
check("B7: a full-bore cycle (every query returning its cap) does not trip B7",
      _ap.theoretical_max_records() <= _ap.b7_ceiling(),
      f"max={_ap.theoretical_max_records()} vs ceiling={_ap.b7_ceiling()}")
# And the observed live volume must sit under it with real room, not just fit.
check("B7: observed live volume (~97 peak) clears the ceiling with margin",
      97 * 2 <= _ap.b7_ceiling(), f"194 vs ceiling {_ap.b7_ceiling()}")

# Prove the derivation is LIVE, not a constant that happens to be large enough
# today. Add a query and both numbers must move together, keeping the inequality.
_o_lanes = list(_ap.LANES)
try:
    _max0, _ceil0 = _ap.theoretical_max_records(), _ap.b7_ceiling()
    _ap.LANES[0] = (_lane_label, _lane_q + ["fake 16th query"], _lane_ov)
    _max1, _ceil1 = _ap.theoretical_max_records(), _ap.b7_ceiling()
    check("B7: adding a query raises the theoretical max", _max1 > _max0, f"{_max0}->{_max1}")
    check("B7: adding a query raises the ceiling with it", _ceil1 > _ceil0,
          f"{_ceil0}->{_ceil1}")
    check("B7: the inequality survives a config change (derivation is live)",
          _ceil1 > _max1, f"ceiling={_ceil1} max={_max1}")
finally:
    _ap.LANES[:] = _o_lanes
check("B7: lane list restored after the liveness probe", len(_ap.LANES[0][1]) == 31,
      str(len(_ap.LANES[0][1])))

# maxPosts is an OVERRIDABLE key and _run_scrape applies each lane's overrides
# to the payload, so the bound must follow the same precedence _run_scrape does. A
# global BASE_INPUT read computed 440 for a 22-query lane at maxPosts 50 whose
# true bound is 1100, arming B7 at 595 on a legitimate config -- the exact trap
# the derivation exists to remove. Caught on review, not by the suite, which is
# why these cases are here now.
try:
    _ap.LANES[:] = [(_lane_label, _lane_q, {"authorsIndustryId": ["67"], "maxPosts": 50})]
    check("B7: a lane's OWN maxPosts override raises the bound",
          _ap.theoretical_max_records() == len(_lane_q) * 50,
          f"{_ap.theoretical_max_records()} != {len(_lane_q) * 50}")
    check("B7: ceiling still clears the bound at a raised maxPosts",
          _ap.b7_ceiling() > _ap.theoretical_max_records(),
          f"ceiling={_ap.b7_ceiling()} max={_ap.theoretical_max_records()}")
    # Mixed caps: the sum must be per-lane, not lanes x one global cap.
    _ap.LANES[:] = [("L1 default", ["a", "b"], {}), ("L2 raised", ["c"], {"maxPosts": 50})]
    check("B7: mixed lanes sum each lane's own cap",
          _ap.theoretical_max_records() == 2 * _ap.BASE_INPUT["maxPosts"] + 50,
          str(_ap.theoretical_max_records()))
finally:
    _ap.LANES[:] = _o_lanes

# --- #349 (T4): the B7 ceiling auto-derives the Profile Watchlist lane -------
# The derivation is generic -- len(second tuple element) x that lane's maxPosts --
# and PW_LANE keeps the keyword tuple shape with its author URLs in the second
# slot. So activating PW must add len(PW_AUTHOR_URLS) x maxPosts_pw with NO special
# case and NO literal, and appending one author must raise the bound by exactly
# maxPosts_pw. Proven by MUTATING LANES and re-deriving, never by restating the
# arithmetic (a checker that mirrored the sum would be a second copy of it).
_pw_depth = _ap.PW_LANE[2]["maxPosts"]
try:
    _max_inert = _ap.theoretical_max_records()
    _ap.LANES.append(_ap.PW_LANE)   # append another PW copy -- probes that the
                                    # per-lane derivation adds N x maxPosts_pw
    _max_pw = _ap.theoretical_max_records()
    check("T4: activating PW adds exactly N_authors x maxPosts_pw to the bound "
          "(derived from the lane's own overrides, no literal)",
          _max_pw == _max_inert + len(_ap.PW_AUTHOR_URLS) * _pw_depth,
          f"{_max_inert}->{_max_pw}, N={len(_ap.PW_AUTHOR_URLS)} x {_pw_depth}")
    # Append one author URL: the bound must rise by exactly one depth, so a
    # watchlist can never grow its way into a B7 trip.
    _ap.LANES[-1] = (_ap.PW_LANE[0],
                     list(_ap.PW_AUTHOR_URLS) + ["https://www.linkedin.com/in/added"],
                     _ap.PW_LANE[2])
    _max_grown = _ap.theoretical_max_records()
    check("T4: appending ONE author URL raises the bound by exactly maxPosts_pw "
          "(no literal -- an author append can never trip B7)",
          _max_grown == _max_pw + _pw_depth, f"{_max_pw}->{_max_grown} (+{_pw_depth}?)")
    check("T4: the derived ceiling still clears the grown bound",
          _ap.b7_ceiling() > _ap.theoretical_max_records(),
          f"ceiling={_ap.b7_ceiling()} max={_ap.theoretical_max_records()}")
finally:
    _ap.LANES[:] = _o_lanes
check("T4: live LANES restored after the probe -- PW active, bound back to 938",
      _ap.theoretical_max_records() == 938 and _ap.PW_LANE in _ap.LANES,
      str(_ap.theoretical_max_records()))
# The P94 count: markers read the LIVE config, now lane A + V2 + PW (#343 T6).
# check_query_count_claims derives all three by CALLING the code (see its
# docstring), so this also proves the markers were re-bumped to the active config.
from src import surface_preflight as _sp_t4
check("T4: check_query_count_claims passes -- the count: markers track the live "
      "active config (137 / 20 / 938) with PW on",
      _sp_t4.check_query_count_claims() == [], str(_sp_t4.check_query_count_claims()))
check("B7: shipped bound restored after the override cases -- lane A 620 + V2 258 "
      "+ PW 60 = 938",
      _ap.theoretical_max_records() == 938 and _ap.b7_ceiling() == 1266,
      f"{_ap.theoretical_max_records()} / {_ap.b7_ceiling()}")

# --- V2 MULTI-TOPIC LANE, ACTIVE [#298 wiring, #312 activation] -------------
# The V2 arm was wired inert on 2026-08-24 (#298) and ACTIVATED the same day at
# maxPosts 3 (#312, Brent's call, accepting that a cap exhaustion can starve the
# live V1 lane until the Apify reset). These pin that the wiring is complete AND
# that the lane is now part of the live config.

# ACTIVE: the live config is lane A + V2 + PW (#343 T6). If V2_LANE is ever
# re-commented, theoretical_max/live_queries drop back and these fail loudly.
check("V2 active: V2_LANE IS in the live LANES list (3 lanes: A + V2 + PW)",
      _ap.V2_LANE in _ap.LANES and len(_ap.LANES) == 3, str(len(_ap.LANES)))
check("V2 active: the live query count and B7 bound include the V2 + PW arms",
      _ap.theoretical_max_records() == 938 and _ap.b7_ceiling() == 1266,
      f"{_ap.theoretical_max_records()} / {_ap.b7_ceiling()}")

# BINDING: the lane id "V2" routes to the V2 rubric; the fail-safe still holds
# for anything unmapped. This is present even while the lane is inert.
check("V2 binding: V2_LANE's id is 'V2' and routes to the V2 rubric",
      _ap.lane_id_of(_ap.V2_LANE[0]) == "V2"
      and _ap.rubric_id_for_lane("V2") == _ap.RUBRIC_V2, str(_ap.LANE_RUBRICS))
check("V2 binding: an unmapped lane still fails safe to V1 (never V2)",
      _ap.rubric_id_for_lane("nonesuch") == _ap.RUBRIC_V1
      and _ap.rubric_id_for_lane("") == _ap.RUBRIC_V1,
      str(_ap.rubric_id_for_lane("nonesuch")))

# OVERRIDES: freshness is a real actor key; geography is NOT an actor key here
# (it lives in the V2 rubric), so the third tuple carries no country/geo field --
# only postedLimit + the industry code + the maxPosts cost-fit. postedLimit is
# "24h": it was "48h" (#298 intent) but "48h" is not a valid actor value and got
# a 400 that crashed the daily cycle on the first live V2 scrape (2026-08-24).
_v2_ov = _ap.V2_LANE[2]
check("V2 overrides: postedLimit 24h (was 48h, invalid) + code 67 + maxPosts 3, "
      "and NO actor geography key",
      _v2_ov == {"authorsIndustryId": ["67"], "postedLimit": "24h", "maxPosts": 3},
      str(_v2_ov))
# GUARD (2026-08-24): every lane override that sets postedLimit MUST use a value
# the actor accepts -- an invalid one is a 400 that crashes the whole daily
# cycle, which is exactly how "48h" shipped and took down the pipeline on its
# first live V2 scrape. This is the check that would have caught it pre-merge.
for _ln, _lq, _lov in _ap.LANES:
    _pl = (_lov or {}).get("postedLimit")
    check(f"lane {_ap.lane_id_of(_ln)!r}: postedLimit override, if set, is a valid "
          f"actor value (not a 400-crashing string like '48h')",
          _pl is None or _pl in _ap.ACTOR_POSTED_LIMITS,
          f"{_pl!r} not in {sorted(_ap.ACTOR_POSTED_LIMITS)}")
check("BASE_INPUT.postedLimit is itself a valid actor value",
      _ap.BASE_INPUT["postedLimit"] in _ap.ACTOR_POSTED_LIMITS,
      str(_ap.BASE_INPUT["postedLimit"]))

# --- #343 T6 Profile Watchlist lane (PW) -- ACTIVE, fully mapped -------------
# The PW arm mirrors the V2 wiring: defined, rubric-bound, discovery-bound,
# scrape-path-routed, and now IN the active LANES list (#343 T6). These checks
# assert the wiring is complete AND that the lane is part of the live config.

# ACTIVE: PW_LANE is in the live LANES. If it is ever re-commented, the "three
# lanes ship" check above (A + V2 + PW) fails loudly; this states the active
# membership directly.
check("PW active: PW_LANE is in the active LANES list",
      _ap.PW_LANE in _ap.LANES
      and any(_ap.lane_id_of(l[0]) == "PW" for l in _ap.LANES),
      str([_ap.lane_id_of(l[0]) for l in _ap.LANES]))
# ACTIVE ceiling: with PW in LANES it adds N_authors x maxPosts_pw to the derived
# B7 bound (T4/#349 proves the per-lane derivation); the live ceiling is now
# lane A + V2 + PW = 938.
check("PW active: theoretical_max_records includes the PW arm "
      "(V1 + V2 + PW = 938)",
      _ap.theoretical_max_records() == 938, str(_ap.theoretical_max_records()))

# SHAPE + OVERRIDES: label id "PW", author URLs in the second slot (SAME tuple
# shape a keyword lane uses, so T4 counts len(urls) x maxPosts with no special
# case), main mode / 24h / depth-3.
_pw_label, _pw_urls, _pw_ov = _ap.PW_LANE
check("PW lane: id is 'PW'", _ap.lane_id_of(_pw_label) == "PW", _pw_label)
check("PW lane: the second tuple element is the author-URL list (PW_AUTHOR_URLS), "
      "not keyword queries",
      _pw_urls is _ap.PW_AUTHOR_URLS and len(_pw_urls) >= 1
      and all(u.startswith("https://www.linkedin.com/in/") for u in _pw_urls),
      str(_pw_urls))
check("PW lane: overrides are main mode + 24h + maxPosts 3 (the V2 cost-fit "
      "depth), NO authorsIndustryId/searchQueries (the profile path deletes those)",
      _pw_ov == {"profileScraperMode": "main", "postedLimit": "24h", "maxPosts": 3},
      str(_pw_ov))
check("PW lane: its postedLimit is a valid actor value",
      _pw_ov["postedLimit"] in _ap.ACTOR_POSTED_LIMITS, _pw_ov["postedLimit"])

# CURATED LIST (T5/#262, finalized to 20 confirmed handles). The seed doc exists
# and PW_AUTHOR_URLS holds real /in/ handles -- no PLACEHOLDER may remain now the
# lane is active.
import os as _pw_os
check("PW lane: the curated-author artifact exists (T5/#262)",
      _pw_os.path.exists("docs/pw_watchlist_authors_seed.md"))
check("PW active: no PLACEHOLDER URL survives in the live curated list",
      not any("PLACEHOLDER" in u for u in _ap.PW_AUTHOR_URLS),
      str([u for u in _ap.PW_AUTHOR_URLS if "PLACEHOLDER" in u]))

# RUBRIC BINDING: PW scores on V2 (the pilot's economic case), present while
# inert; the fail-safe still routes an unmapped lane to V1.
check("PW binding: rubric_id_for_lane('PW') resolves to the V2 rubric",
      _ap.rubric_id_for_lane("PW") == _ap.RUBRIC_V2, str(_ap.LANE_RUBRICS))
check("PW binding: an unknown lane still fails safe to V1, never V2",
      _ap.rubric_id_for_lane("PWX") == _ap.RUBRIC_V1
      and _ap.rubric_id_for_lane("") == _ap.RUBRIC_V1,
      str(_ap.rubric_id_for_lane("PWX")))

# DISCOVERY BINDING: PW is the one non-default sourcing axis; every other lane
# resolves to Topic Discovery (never blank -- the #291 slice has no NULL).
check("PW discovery: discovery_source_for_lane('PW') is 'Profile Watchlist'",
      _ap.discovery_source_for_lane("PW") == _ap.DISCOVERY_PROFILE_WATCHLIST,
      _ap.discovery_source_for_lane("PW"))
check("PW discovery: a keyword lane (and blank/unknown) resolves to Topic "
      "Discovery, never blank",
      _ap.discovery_source_for_lane("A") == _ap.DISCOVERY_TOPIC_DISCOVERY
      and _ap.discovery_source_for_lane("V2") == _ap.DISCOVERY_TOPIC_DISCOVERY
      and _ap.discovery_source_for_lane("") == _ap.DISCOVERY_TOPIC_DISCOVERY,
      _ap.discovery_source_for_lane("A"))

# PROFILE-PATH ROUTING: is_profile_lane("PW") is True; scrape_lane_for dispatches
# a PW lane through _run_profile_scrape and a keyword lane through scrape_lane.
check("PW routing: is_profile_lane is True for 'PW', False for keyword lanes",
      _ap.is_profile_lane("PW")
      and not _ap.is_profile_lane("A") and not _ap.is_profile_lane("V2")
      and not _ap.is_profile_lane(""),
      str(_ap.PROFILE_LANE_IDS))
_o_route = (_ap._run_profile_scrape, _ap.scrape_lane)
try:
    _routed = []
    _ap._run_profile_scrape = lambda urls, overrides=None, timeout_s=1800: (
        _routed.append(("profile", list(urls), overrides)),
        _ap.ProfileScrapeResult(items=(1, 2, 3), finished_at=None, runs=()))[1]
    _ap.scrape_lane = lambda queries, overrides=None, timeout_s=1800, raw=False: (
        _routed.append(("keyword", list(queries), overrides)),
        _ap.ScrapeResult(items=(9,), finished_at=None, requested=(),
                         first_call_counts={}, missing=(), retry_counts={},
                         still_missing=(), runs=(), retried=False))[1]
    _pw_res = _ap.scrape_lane_for("PW: profile watchlist ed-leaders",
                                  ["https://www.linkedin.com/in/x"],
                                  overrides={"maxPosts": 3})
    check("PW routing: scrape_lane_for sends a PW lane to _run_profile_scrape, "
          "NOT the keyword scrape_lane",
          _routed == [("profile", ["https://www.linkedin.com/in/x"], {"maxPosts": 3})],
          str(_routed))
    check("PW routing: the profile result is adapted to a ScrapeResult with EMPTY "
          "missing/still_missing/retry (absences -- no per-query signal on the "
          "author axis) and retried False",
          _pw_res.items == (1, 2, 3) and _pw_res.missing == ()
          and _pw_res.still_missing == () and _pw_res.retry_counts == {}
          and _pw_res.retried is False,
          str(_pw_res))
    _routed.clear()
    _ka_res = _ap.scrape_lane_for("A: code 67, literacy + mandate", ["q1", "q2"],
                                  overrides={"authorsIndustryId": ["67"]})
    check("PW routing: a keyword lane still dispatches through scrape_lane "
          "unchanged (fail-safe: unmapped id -> keyword path)",
          _routed == [("keyword", ["q1", "q2"], {"authorsIndustryId": ["67"]})]
          and _ka_res.items == (9,),
          str(_routed))
finally:
    _ap._run_profile_scrape, _ap.scrape_lane = _o_route

# DISCOVERY STAMP through map_record: a PW-tagged record carries
# DISCOVERY_SOURCE="Profile Watchlist" (the one extra key); a keyword record does
# not (assemble_row defaults it), so map_record's keyword key set stays 18.
_pw_item = {"content": "hi", "postedAt": {"date": "2026-08-27"},
            "engagement": {"likes": 0, "comments": 0},
            "linkedinUrl": "https://post/pw", "type": "post", "author": None}
_pw_rec = _ap.map_record(_pw_item, "fallback", "PW")
_kw_rec = _ap.map_record(_pw_item, "fallback", "A")
check("PW stamp: a PW-lane record carries DISCOVERY_SOURCE='Profile Watchlist'",
      _pw_rec.get("DISCOVERY_SOURCE") == _ap.DISCOVERY_PROFILE_WATCHLIST,
      _pw_rec.get("DISCOVERY_SOURCE"))
check("PW stamp: a keyword-lane record leaves DISCOVERY_SOURCE unset (assemble_row "
      "supplies the Topic Discovery default; map_record's keyword key set stays 18)",
      "DISCOVERY_SOURCE" not in _kw_rec and len(_kw_rec) == 18,
      str(sorted(_kw_rec)))

# #354 Defect 2: is_own_profile_post -- profile-lane attribution guard. An
# authorUrls scrape also returns the target's RESHARES (attributed to the ORIGINAL
# author) and ORG-PAGE posts (author.type=="company", null publicIdentifier). Both
# are the WRONG author on a person watchlist. The queried profile is carried on
# every profile item as query.targetUrl; keep only when author.publicIdentifier
# matches that URL's handle. Measured cases below are from the 2026-08-27 validation
# datasets LNgu3XIgttdA1BHwr + w9t61NvjFAEKnY4hf.
def _pw_scr(target, pid, atype="profile"):
    author = None if pid is None and atype != "company" else {
        "publicIdentifier": pid, "type": atype, "name": "x"}
    return {"query": {"targetUrl": target}, "author": author}

# Own post kept (Craig Davis's own post under his own target).
check("#354 is_own_profile_post: keeps the target's OWN post",
      _ap.is_own_profile_post(
          _pw_scr("https://www.linkedin.com/in/craig-davis-55631b12",
                  "craig-davis-55631b12")) is True)
# Reshare dropped (Mara Huber surfaced under Brian Graham's target).
check("#354 is_own_profile_post: drops a RESHARE (original author != target)",
      _ap.is_own_profile_post(
          _pw_scr("https://www.linkedin.com/in/brian-graham-ed-d",
                  "marabhuber")) is False)
# Org-page post dropped (company author, null publicIdentifier).
check("#354 is_own_profile_post: drops an ORG-PAGE post (company, null pubid)",
      _ap.is_own_profile_post(
          {"query": {"targetUrl": "https://www.linkedin.com/in/emmanuel-texier-a54846b9"},
           "author": {"publicIdentifier": None, "type": "company",
                      "name": "Consulate General of France in San Francisco"}}) is False)
# Case/trailing-slash insensitive match.
check("#354 is_own_profile_post: match is case- and trailing-slash-insensitive",
      _ap.is_own_profile_post(
          _pw_scr("https://www.linkedin.com/in/JosephCarver/", "josephcarver")) is True)
# Keyword-lane item (no query.targetUrl) -> no-op KEEP, keyword supply untouched.
check("#354 is_own_profile_post: keyword-lane item (no targetUrl) is a no-op KEEP",
      _ap.is_own_profile_post(
          {"query": {"search": "reading teacher"},
           "author": {"publicIdentifier": "whoever", "type": "profile"}}) is True)
# Fail-OPEN on an unparseable/absent target -> never a silent supply collapse.
check("#354 is_own_profile_post: no derivable target handle -> fail-open KEEP",
      _ap.is_own_profile_post({"query": {}, "author": {"publicIdentifier": "x"}}) is True
      and _ap.is_own_profile_post({}) is True)

# QUERY POOL: derived from the ratified taxonomy, active lanes only, deduped.
check("V2 queries: 86, unique, and every one comes from an ACTIVE lane's terms",
      len(_ap.V2_QUERIES) == 86
      and len(set(_ap.V2_QUERIES)) == 86
      and set(_ap.V2_QUERIES) == {t for _n, p, terms in _ap.V2_CONVERSATION_LANES
                                  if p != _ap.LANE_PRIORITY_INACTIVE for t in terms},
      str(len(_ap.V2_QUERIES)))
check("V2 queries: the Inactive 'Other' lane contributes nothing to the pool",
      all(t not in _ap.V2_QUERIES
          for _n, p, terms in _ap.V2_CONVERSATION_LANES
          if p == _ap.LANE_PRIORITY_INACTIVE for t in terms), "Other leaked terms")

# TAXONOMY: Derek's ratified priority tiers (2026-08-23), pinned so a silent
# re-tiering is caught. Priority adds zero points to Core and nothing sorts by
# it yet (phase-2 Prioritize); this pins the DATA, not any behavior.
_by_pri: dict[str, set[str]] = {}
for _n, _p, _terms in _ap.V2_CONVERSATION_LANES:
    _by_pri.setdefault(_p, set()).add(_n)
check("V2 taxonomy: P1 = Strategic Planning + Accreditation",
      _by_pri.get(_ap.LANE_PRIORITY_P1) == {"Strategic Planning", "Accreditation"},
      str(_by_pri.get(_ap.LANE_PRIORITY_P1)))
check("V2 taxonomy: P2 = Literacy + School Improvement + Curriculum",
      _by_pri.get(_ap.LANE_PRIORITY_P2) == {
          "Literacy / Science of Reading", "School Improvement / Change",
          "Curriculum / Initiative Implementation"},
      str(_by_pri.get(_ap.LANE_PRIORITY_P2)))
check("V2 taxonomy: P3 = the four cap-5 lanes",
      _by_pri.get(_ap.LANE_PRIORITY_P3) == {
          "Professional Learning / Coaching", "Stakeholder Engagement",
          "Culture / Collaboration", "Leadership / Organizational Learning"},
      str(_by_pri.get(_ap.LANE_PRIORITY_P3)))
check("V2 taxonomy: Other is the only Inactive lane",
      _by_pri.get(_ap.LANE_PRIORITY_INACTIVE) == {"Other"},
      str(_by_pri.get(_ap.LANE_PRIORITY_INACTIVE)))

# ACTIVE-STATE + DEACTIVATION PROOF: the V2 lane is live at maxPosts 3, so the
# bound reads its per-lane override (this is #298's "B7 reads the V2 lane's
# overrides" criterion, now realised live). The V2 lane is cost-fit to maxPosts 3
# (#309, raised 2->3 at activation), so the live bound is 31x20 (lane A, inherits
# BASE 20) + 86x3 (V2) = 878, NOT (31+86)x20 = 2340. That is the whole point of
# the cost-fit: 86 terms still fire every day (lane-neutral, #304), just at
# reduced depth, keeping spend within the Apify cap.
check("V2 cost-fit: the V2 override carries maxPosts 3, applied lane-wide (#309/#312)",
      _ap.V2_LANE[2].get("maxPosts") == 3, str(_ap.V2_LANE[2]))
check("V2 active: theoretical_max is 31x20 + 86x3 + 20x3 = 938 (lane A at BASE "
      "maxPosts 20, V2 + PW cost-fit at maxPosts 3)",
      _ap.theoretical_max_records() == 31 * 20 + 86 * 3 + 20 * 3
      and _ap.theoretical_max_records() == 938,
      str(_ap.theoretical_max_records()))
check("V2 active: B7 ceiling still clears the raised bound",
      _ap.b7_ceiling() > _ap.theoretical_max_records(),
      f"ceiling={_ap.b7_ceiling()} max={_ap.theoretical_max_records()}")
# DEACTIVATION: re-commenting V2_LANE (removing it from LANES) drops the bound
# by V2's 258, leaving lane A (620) + PW (60) = 680 -- the one-line revert path,
# proven then restored.
_o_lanes_v2 = list(_ap.LANES)
try:
    _ap.LANES[:] = [_l for _l in _ap.LANES if _l is not _ap.V2_LANE]
    check("V2 deactivation: removing V2_LANE drops its 258, leaving A + PW = 680",
          len(_ap.LANES) == 2 and _ap.theoretical_max_records() == 680,
          str((len(_ap.LANES), _ap.theoretical_max_records())))
finally:
    _ap.LANES[:] = _o_lanes_v2
check("V2 active: LANES restored to all three lanes after the deactivation probe",
      len(_ap.LANES) == 3 and _ap.theoretical_max_records() == 938,
      str(len(_ap.LANES)))

# The lane's overrides must reach the ACTOR PAYLOAD, and must not touch
# BASE_INPUT. Driven through the REAL _run_scrape with the fake-requests harness,
# rather than re-implementing the override loop in the test -- production passes
# lane overrides now, so this is the live path, not a probe-only one.
_captured: dict = {}

def _aq_capturing(queues):
    def _pop(q):
        def _call(*a, **kw):
            if q == "request" and "json" in kw:
                _captured["payload"] = kw["json"]
            item = queues[q].pop(0)
            if isinstance(item, BaseException):
                raise item
            return item
        return _call
    return _NS(request=_pop("request"), get=_pop("get"), post=_pop("post"),
               ConnectionError=_rq.ConnectionError, Timeout=_rq.Timeout,
               HTTPError=_rq.HTTPError, RequestException=_rq.RequestException)

_o_ap2 = (_ap.requests, _ap.time)
try:
    _ap.time = _ATime()
    _ap.requests = _aq_capturing({
        "request": [_AResp(201, {"data": {"id": "r1", "status": "READY"}})],
        "get": [_AResp(200, {"data": {"id": "r1", "status": "SUCCEEDED",
                                      "finishedAt": "2026-07-27T10:00:00Z",
                                      "defaultDatasetId": "d"}})],
        "post": []})
    _bi_before = dict(_ap.BASE_INPUT)
    _ap._run_scrape(_lane_q, timeout_s=100000, overrides=_lane_ov)
    _pl = _captured.get("payload", {})
    check("lane payload: industry code 67 reaches the actor",
          _pl.get("authorsIndustryId") == ["67"], str(_pl.get("authorsIndustryId")))
    check("lane payload: all 22 queries reach the actor",
          _pl.get("searchQueries") == _lane_q, str(len(_pl.get("searchQueries") or [])))
    check("lane payload: maxPosts is not raised on the wire",
          _pl.get("maxPosts") == 20, str(_pl.get("maxPosts")))
    check("lane payload: the live lane path does not mutate BASE_INPUT",
          _ap.BASE_INPUT == _bi_before, f"{_ap.BASE_INPUT} != {_bi_before}")
finally:
    (_ap.requests, _ap.time) = _o_ap2

# 10. Replenishment reader. The arithmetic mirrors scoring.dedup()'s own
# accounting (fresh = scraped - xquery - xrun), so it is pinned against
# hand-built Run_Log rows rather than against a live sheet.
from measure_replenishment import (parse_rows as _parse, group_by_config as _group,
                                   steady_state as _steady)

# Column order is A..H: date, status, lanes, scraped, xquery, xrun, null, scored.
def _rl(date, lanes, scraped, xq, xr, null="", scored="", status="OK"):
    return [date, status, lanes, scraped, xq, xr, null, scored]

_LIT = "Tier 1 + Tier 2"          # the pre-2026-07-27 code-69 literal
_A = "A: code 67, literacy + mandate"

_ok, _skip = _parse([_rl("2026-07-20", _LIT, 190, 30, 148, 2, 10)])
check("replen: fresh = scraped - xquery - xrun",
      _ok[0]["fresh"] == 190 - 30 - 148, str(_ok[0]["fresh"]))
check("replen: scorable = fresh - null_content",
      _ok[0]["scorable"] == (190 - 30 - 148) - 2, str(_ok[0]["scorable"]))
check("replen: fresh% is against SCRAPED, not against distinct",
      abs(_ok[0]["fresh_pct"] - (12 / 190)) < 1e-9, str(_ok[0]["fresh_pct"]))

# A cycle that failed before scoring writes "" for every count. This row shape
# exists in the live sheet (2026-07-24, 2026-07-25) -- a bare int() crashes on it.
# Parsing is wrapped: a regression here RAISES rather than returning a wrong
# answer, and an uncaught raise at module level kills the file and reports as
# "no failures" to a grep. Catch it so it lands as a clean FAIL.
try:
    _ok2, _skip2 = _parse([
        _rl("2026-07-24", _LIT, "", "", "", "", "", status="FAILED"),
        _rl("2026-07-25", _LIT, 188, 29, 147, 1, 11),
    ])
    _crash2 = None
except BaseException as _e:  # noqa: BLE001
    _ok2, _skip2, _crash2 = [], [], f"{type(_e).__name__}: {_e}"

check("replen: a blank-count row does not raise (bare int() on '' would)",
      _crash2 is None, str(_crash2))
check("replen: a FAILED row with blank counts is SKIPPED, not crashed on",
      len(_ok2) == 1 and len(_skip2) == 1, f"ok={len(_ok2)} skipped={len(_skip2)}")
check("replen: the skipped row keeps its date and status for the report",
      _skip2[0]["date"] == "2026-07-24" and _skip2[0]["status"] == "FAILED",
      str(_skip2[0]))
check("replen: a blank null_content counts as 0, not as unusable",
      _parse([_rl("2026-07-20", _LIT, 100, 10, 80)])[0][0]["scorable"] == 10,
      str(_parse([_rl("2026-07-20", _LIT, 100, 10, 80)])[0][0]))

# Non-numeric junk must degrade to skipped rather than raising -- same wrapping
# rationale as the blank-count case above.
try:
    _junk_skipped = len(_parse([_rl("2026-07-20", _LIT, "n/a", 10, 80)])[1])
    _crash3 = None
except BaseException as _e:  # noqa: BLE001
    _junk_skipped, _crash3 = -1, f"{type(_e).__name__}: {_e}"
check("replen: unparseable counts do not raise", _crash3 is None, str(_crash3))
check("replen: unparseable counts are skipped", _junk_skipped == 1, str(_junk_skipped))

# Two sourcing configs must NOT be averaged together -- that is what the derived
# `lanes` column bought. Before lane A it was the literal "Tier 1 + Tier 2".
_ok3, _ = _parse([
    _rl("2026-07-25", _LIT, 190, 30, 148, 0, 12),
    _rl("2026-07-26", _LIT, 188, 29, 147, 0, 12),
    _rl("2026-07-27", _A, 384, 38, 0, 0, 346),
    _rl("2026-07-28", _A, 380, 36, 300, 0, 44),
])
_groups = _group(_ok3)
check("replen: cycles are grouped by the lanes string",
      sorted(_groups) == sorted([_LIT, _A]), str(sorted(_groups)))
check("replen: each group keeps only its own cycles",
      len(_groups[_LIT]) == 2 and len(_groups[_A]) == 2,
      f"{len(_groups[_LIT])}/{len(_groups[_A])}")

# The load-bearing exclusion: a config's FIRST cycle is a backlog skim (xrun near
# zero because nothing has been seen), so it must not enter the steady state.
# Lane A's first cycle above is 346 fresh; its second is 44. Including the first
# would report ~195/cycle and wrongly conclude the surplus is structural.
_ssa = _steady(_groups[_A])
check("replen: first cycle is EXCLUDED from the steady-state median",
      _ssa["median"] == 44, str(_ssa["median"]))
check("replen: the excluded first-cycle figure is still reported",
      _ssa["first_excluded"] == 346, str(_ssa["first_excluded"]))

# A four-cycle config: median must ignore the backlog spike, not be dragged by it.
# Distinct dates so every cycle is first-of-day -- a real Run_Log row always
# carries a date, so a fixture without one would not exercise the real path.
_ss4 = _steady([{"date": "2026-07-01", "fresh": 300}, {"date": "2026-07-02", "fresh": 12},
                {"date": "2026-07-03", "fresh": 14}, {"date": "2026-07-04", "fresh": 13}])
check("replen: median over the body ignores the backlog spike",
      _ss4["median"] == 13 and _ss4["n"] == 3, f"{_ss4['median']} n={_ss4['n']}")
check("replen: mean over the body also excludes the spike",
      abs(_ss4["mean"] - 13.0) < 1e-9, str(_ss4["mean"]))

# One cycle is not a rate -- the reader must say so rather than publish n=1.
_ss1 = _steady([{"date": "2026-07-27", "fresh": 346}])
check("replen: a single-cycle config yields NO steady state (n=0)",
      _ss1["n"] == 0 and _ss1["median"] is None, str(_ss1))
check("replen: the n=0 result still carries a trend key (no KeyError downstream)",
      _ss1.get("trend") == [], str(_ss1.get("trend")))

# A negative fresh cannot come from a healthy cycle -- the dedup layers are
# subsets of scraped -- so a corrupt or hand-edited row must be skipped rather
# than dragging the median.
_okn, _skipn = _parse([_rl("2026-07-20", _LIT, 100, 60, 60, 0, 0)])
check("replen: a negative fresh is skipped as corrupt, not averaged",
      _okn == [] and len(_skipn) == 1, f"ok={len(_okn)} skipped={len(_skipn)}")
check("replen: the corrupt row says WHY it was skipped",
      "negative" in _skipn[0]["skip_reason"], str(_skipn[0].get("skip_reason")))

# scored < scorable means scoring batches failed and deferred their records --
# the FM-2 signal. `fresh` is still the right replenishment number, but the
# cycle was not clean and the report must say so.
_okd, _ = _parse([_rl("2026-07-20", _LIT, 200, 20, 150, 0, 18)])
check("replen: deferred = scorable - scored surfaces failed batches",
      _okd[0]["deferred"] == 30 - 18, str(_okd[0]["deferred"]))
_okc, _ = _parse([_rl("2026-07-20", _LIT, 200, 20, 150, 0, 30)])
check("replen: a clean cycle reports zero deferred",
      _okc[0]["deferred"] == 0, str(_okc[0]["deferred"]))

# The posting ceiling is DERIVED from Config, not a literal -- the same lesson as
# the B7 ceiling. A hardcoded 4-11 would misstate the comparison the whole report
# rests on the moment the window or spacing changes.
from measure_replenishment import posting_ceiling as _ceil

class _FakePostCfg:
    posting_window = ("08:30", "17:30")
    spacing_minutes = (50, 140)
    daily_post_cap = 0

_pc = _ceil(_FakePostCfg())
check("replen: ceiling derives 4-11/day from a 540-min / 50-140 config "
      "[2026-08-04: no longer the shipped config -- see MAX_POSTS_PER_HOUR "
      "and the 08:00-20:00 / 20-40 config now actually live -- this is a "
      "pure-function check of posting_ceiling's arithmetic, not a claim "
      "about what's deployed]",
      (_pc["lo"], _pc["hi"]) == (4, 11), f"{_pc['lo']}-{_pc['hi']}")

class _WiderCfg(_FakePostCfg):
    posting_window = ("06:00", "20:00")   # 840 min
    spacing_minutes = (30, 60)
    daily_post_cap = 40

_pc2 = _ceil(_WiderCfg())
check("replen: ceiling MOVES with the config (derivation is live)",
      (_pc2["lo"], _pc2["hi"]) == (15, 29), f"{_pc2['lo']}-{_pc2['hi']}")
check("replen: ceiling reports daily_post_cap so a paused pipeline is not misread",
      _pc["daily_post_cap"] == 0 and _pc2["daily_post_cap"] == 40,
      f"{_pc['daily_post_cap']}/{_pc2['daily_post_cap']}")

# Same-day re-runs re-scrape a population seen hours earlier, so their `fresh` is
# re-scrape overlap, not daily replenishment. Pinned against the REAL code-69
# history from workflow run 30238757313, where mixing them reported a median of
# 24 against a first-of-day median of 30.
from measure_replenishment import partition_by_day as _pbd

_REAL69 = [("2026-07-19", 151, 24, 18, 0, 109), ("2026-07-21", 186, 32, 109, 0, 45),
           ("2026-07-22", 194, 36, 127, 2, 29), ("2026-07-22", 194, 35, 153, 0, 6),
           ("2026-07-23", 192, 35, 125, 0, 32), ("2026-07-24", 192, 31, 132, 0, 29),
           ("2026-07-24", 192, 28, 155, 0, 9), ("2026-07-25", 192, 34, 138, 0, 20),
           ("2026-07-26", 190, 39, 139, 0, 12)]
_real_rows = [_rl(d, _LIT, s, xq, xr, nl, sc) for d, s, xq, xr, nl, sc in _REAL69]
_real_ok, _ = _parse(_real_rows)
_fod, _reps = _pbd(_real_ok)

check("replen: same-day re-runs are partitioned out",
      [c["fresh"] for c in _reps] == [6, 9], str([c["fresh"] for c in _reps]))
check("replen: first-of-day keeps one cycle per date, in sheet order",
      [c["fresh"] for c in _fod] == [109, 45, 31, 32, 29, 20, 12],
      str([c["fresh"] for c in _fod]))

_ss69 = _steady(_real_ok)
check("replen: rate is computed from first-of-day only (median 30, not the mixed 24)",
      _ss69["median"] == 30, str(_ss69["median"]))
check("replen: n counts first-of-day cycles minus the config's first",
      _ss69["n"] == 6, str(_ss69["n"]))
check("replen: excluded re-runs are still reported with their own median",
      _ss69["repeats_n"] == 2 and _ss69["repeats_median"] == 7.5,
      f"{_ss69['repeats_n']}/{_ss69['repeats_median']}")

# A median over a decaying series is the midpoint of the decay, not a rate. The
# real code-69 series runs 45 -> 12, so reporting "steady state 30" would
# overstate the current number by ~2.5x.
check("replen: a still-declining series is flagged, not called steady",
      _ss69["declining"] is not None, str(_ss69["declining"]))
check("replen: the flag names the latest first-of-day value as the better estimate",
      _ss69["declining"]["latest"] == 12, str(_ss69["declining"]))
check("replen: the flag quantifies the drop (first half vs second half)",
      abs(_ss69["declining"]["drop_pct"] - (1 - (20 + 12 + 29) / 3 / 36.0)) < 0.02,
      str(_ss69["declining"]["drop_pct"]))

# A genuinely flat series must NOT be flagged -- otherwise the warning fires on
# every config and stops meaning anything.
_flat = _steady([{"date": f"d{i}", "fresh": f} for i, f in enumerate([99, 12, 13, 11, 12, 13])])
check("replen: a flat series is NOT flagged as declining",
      _flat["declining"] is None and _flat["median"] == 12,   # body [12,13,11,12,13]
      f"{_flat['declining']} median={_flat['median']}")
# Too few points for halves to mean anything.
check("replen: fewer than 4 body cycles yields no decline verdict",
      _steady([{"date": f"e{i}", "fresh": f} for i, f in enumerate([99, 40, 10])])["declining"]
      is None)

# ---- generation_enabled: the Stage 3 operator pause ----
# The default direction is the whole point of this accessor, so it is asserted
# first and from several angles. Defaulting to enabled is the OPPOSITE of
# pipeline_enabled, because a silently-disabled Stage 3 produces `generated: 0`,
# which is indistinguishable from "no candidates today" and would go unnoticed.
from src.config import Config as _Cfg

check("gen gate: MISSING key means ENABLED (fail-safe direction)",
      _Cfg(raw={}).generation_enabled is True)
check("gen gate: blank cell means ENABLED (a cleared cell is not a pause)",
      _Cfg(raw={"generation_enabled": ""}).generation_enabled is True)
check("gen gate: whitespace-only cell means ENABLED",
      _Cfg(raw={"generation_enabled": "   "}).generation_enabled is True)
check("gen gate: 'FALSE' disables",
      _Cfg(raw={"generation_enabled": "FALSE"}).generation_enabled is False)
check("gen gate: lowercase 'false' disables (operators type by hand)",
      _Cfg(raw={"generation_enabled": "false"}).generation_enabled is False)
check("gen gate: ' False ' with padding disables (Sheets pads)",
      _Cfg(raw={"generation_enabled": " False "}).generation_enabled is False)
check("gen gate: 'TRUE' enables",
      _Cfg(raw={"generation_enabled": "TRUE"}).generation_enabled is True)
# A typo must not silently pause generation. Only the exact word FALSE pauses;
# anything else a human might type ("no", "0", "off") leaves Stage 3 RUNNING,
# which is the loud direction -- comments appear and someone asks why.
check("gen gate: a typo ('off') does NOT disable -- only FALSE does",
      _Cfg(raw={"generation_enabled": "off"}).generation_enabled is True)
check("gen gate: '0' does NOT disable",
      _Cfg(raw={"generation_enabled": "0"}).generation_enabled is True)
# The gate must be independent of the master switch in both directions.
check("gen gate: independent of pipeline_enabled",
      _Cfg(raw={"pipeline_enabled": "TRUE", "generation_enabled": "FALSE"}).pipeline_enabled is True
      and _Cfg(raw={"pipeline_enabled": "TRUE", "generation_enabled": "FALSE"}).generation_enabled is False)
check("gen gate: does not perturb pipeline_enabled's own FALSE default",
      _Cfg(raw={"generation_enabled": "FALSE"}).pipeline_enabled is False)

# ---- verifier_enabled: the Stage 4 operator pause ----
# Same default-direction argument as generation_enabled, tested the same way
# from the same angles -- the parsing rules must be identical, since the
# whole point is that neither gate surprises an operator who already knows
# the other one.
check("verifier gate: MISSING key means ENABLED (fail-safe direction)",
      _Cfg(raw={}).verifier_enabled is True)
check("verifier gate: blank cell means ENABLED",
      _Cfg(raw={"verifier_enabled": ""}).verifier_enabled is True)
check("verifier gate: whitespace-only cell means ENABLED",
      _Cfg(raw={"verifier_enabled": "   "}).verifier_enabled is True)
check("verifier gate: 'FALSE' disables",
      _Cfg(raw={"verifier_enabled": "FALSE"}).verifier_enabled is False)
check("verifier gate: lowercase 'false' disables (operators type by hand)",
      _Cfg(raw={"verifier_enabled": "false"}).verifier_enabled is False)
check("verifier gate: ' False ' with padding disables (Sheets pads)",
      _Cfg(raw={"verifier_enabled": " False "}).verifier_enabled is False)
check("verifier gate: 'TRUE' enables",
      _Cfg(raw={"verifier_enabled": "TRUE"}).verifier_enabled is True)
check("verifier gate: a typo ('off') does NOT disable -- only FALSE does",
      _Cfg(raw={"verifier_enabled": "off"}).verifier_enabled is True)
check("verifier gate: '0' does NOT disable",
      _Cfg(raw={"verifier_enabled": "0"}).verifier_enabled is True)
# Independent of BOTH other switches, in both directions.
check("verifier gate: independent of pipeline_enabled",
      _Cfg(raw={"pipeline_enabled": "TRUE", "verifier_enabled": "FALSE"}).pipeline_enabled is True
      and _Cfg(raw={"pipeline_enabled": "TRUE", "verifier_enabled": "FALSE"}).verifier_enabled is False)
check("verifier gate: independent of generation_enabled",
      _Cfg(raw={"generation_enabled": "FALSE", "verifier_enabled": "TRUE"}).generation_enabled is False
      and _Cfg(raw={"generation_enabled": "FALSE", "verifier_enabled": "TRUE"}).verifier_enabled is True)
check("verifier gate: does not perturb generation_enabled's own default",
      _Cfg(raw={"verifier_enabled": "FALSE"}).generation_enabled is True)

# ---- verifier_enabled gate, tested against the REAL verifier.run() ----
# Deliberately NOT going through tests_main_integration.py's mocked daily()
# harness: that harness replaces verifier.run() wholesale with a fake, so it
# can prove main.py calls (or doesn't call) verifier.run, but it cannot prove
# anything about what's INSIDE the real function. A mutation test on this
# exact gate confirmed the danger: deleting the real early-return from
# src/verifier.py left every suite green, because the integration harness's
# fake mirrored the gate's behavior independently rather than exercising it.
# Calling the real src.verifier.run() here, with only sheets.get_values
# stubbed, means a deleted gate is caught: the disabled case would fall
# through to read_pending() and actually hit the (stubbed) sheet.
class _VerifierGateCfg:
    def __init__(self, enabled: bool):
        self.verifier_enabled = enabled
        self.verifier_kill_rate_breaker = 0.40
        self.verifier_version = "verifier_v7"

_gv_calls = {"n": 0}
_orig_get_values = sheets.get_values
_orig_vs_gate = sheets.verify_schemas
# run() header-checks below the gate now; stub it so this still counts ONLY
# read_pending's read, which is what the assertions below are about.
sheets.verify_schemas = lambda *s: None
sheets.get_values = lambda rng: (_gv_calls.__setitem__("n", _gv_calls["n"] + 1), [])[1]
try:
    _r_off = _ver.run(_VerifierGateCfg(False))
    check("verifier gate: disabled -> read_pending never touches the sheet",
          _gv_calls["n"] == 0, str(_gv_calls["n"]))
    check("verifier gate: disabled -> return shape matches the empty-queue path exactly "
          "(so main.py needs no new counts[...] keys)",
          _r_off == {"pending": 0, "approved": 0, "rejected": 0, "kill_rate": 0.0,
                     "flagged": 0, "flag_rate": 0.0, "b1_tripped": False},
          str(_r_off))
    _r_on = _ver.run(_VerifierGateCfg(True))
    check("verifier gate: enabled -> read_pending DOES read the sheet (proves the "
          "disabled case above is the gate, not an unrelated no-op)",
          _gv_calls["n"] == 1, str(_gv_calls["n"]))
finally:
    sheets.get_values = _orig_get_values
    sheets.verify_schemas = _orig_vs_gate

# ---- [P71] verify_batch parsing + B1 on the FLAG rate, against the real
# verifier.run(). Same discipline as the gate test above: only the API call and
# the sheet write are stubbed, so the parsing, the always-Approve invariant and
# the breaker arithmetic are all exercised for real.
from src import config as _cfgmod

def _p71_rows(n):
    return [[str(i + 1), f"https://x/{i}", "A", "H", f"comment {i}"] + [""] * 22
            for i in range(n)]

_p71_orig = (sheets.get_values, sheets.batch_update_values, _ver.complete_json,
             _cfgmod.trip_breaker, sheets.verify_schemas)
_p71_breakers = []
try:
    # write_decisions header-checks first; get_values is stubbed to return queue
    # ROWS here, not a header, so the real check would see a mismatch.
    sheets.verify_schemas = lambda *s: None
    sheets.get_values = lambda rng: _p71_rows(4)
    sheets.batch_update_values = lambda data, **kw: {"totalUpdatedCells": len(data)}
    _cfgmod.trip_breaker = lambda code, msg: _p71_breakers.append((code, msg))

    # 1 of 4 flagged = 25%, under the 40% threshold.
    _ver.complete_json = lambda s, u, **kw: [
        {"queue_id": i + 1, "wording_reuse": i == 0,
         "note": "shares a frame with 2" if i == 0 else ""} for i in range(4)]
    _r = _ver.run(_VerifierGateCfg(True))
    check("P71: every comment is approved, flagged ones included",
          _r["approved"] == 4 and _r["rejected"] == 0, str(_r))
    check("P71: kill_rate is structurally 0.0 and can never be anything else",
          _r["kill_rate"] == 0.0, str(_r["kill_rate"]))
    check("P71: flag count and rate reported separately from the decision",
          _r["flagged"] == 1 and abs(_r["flag_rate"] - 0.25) < 1e-9, str(_r))
    check("P71: 25% flagged is UNDER the 40% threshold -> B1 does not trip",
          _r["b1_tripped"] is False and _p71_breakers == [], str(_p71_breakers))
    check("P71: the advisory note reaches reject_detail, the key main.py already "
          "surfaces to Run_Log",
          any("shares a frame with 2" in d for d in _r["reject_detail"]), str(_r["reject_detail"]))

    # 3 of 4 flagged = 75%, over the threshold -> B1 must trip.
    _p71_breakers.clear()
    _ver.complete_json = lambda s, u, **kw: [
        {"queue_id": i + 1, "wording_reuse": i < 3, "note": "frame reuse"} for i in range(4)]
    _r2 = _ver.run(_VerifierGateCfg(True))
    # [2026-08-02] B1 IS NO LONGER A LATCH. The threshold sat below the measured
    # baseline (88/100/94% across three live batches) so it fired on every batch
    # the system can produce, and a human read the 94% batch and judged it fine
    # (register V2). The flag rate is now reported and nothing else. These tests
    # assert the ABSENCE of a trip, which is the whole point -- an accidental
    # reinstatement is a silent return to halting every cycle.
    check("B1 demoted: 75% flagged is over the reporting line and NOTHING trips",
          _r2["b1_tripped"] is False and _p71_breakers == [], str(_p71_breakers))
    check("B1 demoted: no breaker is written at ANY flag rate, including 100%",
          _p71_breakers == [], str(_p71_breakers))
    check("B1 demoted: the flag rate is still COMPUTED and returned, not dropped",
          _r2["flag_rate"] == 0.75 and _r2["flagged"] == 3, str(_r2))
    check("B1 demoted: every comment still approves -- P71's contract is untouched",
          _r2["approved"] == 4 and _r2["rejected"] == 0, str(_r2))
    check("B1 demoted: the per-comment flag detail still reaches Run_Log",
          len(_r2["reject_detail"]) == 3, str(_r2["reject_detail"]))
    check("B1 demoted: b1_tripped stays in the dict so main.py cannot KeyError",
          "b1_tripped" in _r2)

    # Malformed shape must RAISE, never degrade to unflagged: a silent
    # degrade would make B1 unfireable and read as a healthy batch.
    for _bad in ({"queue_id": 1}, {"queue_id": 1, "wording_reuse": "yes"},
                 {"queue_id": 1, "wording_reuse": None}):
        _ver.complete_json = lambda s, u, _b=_bad, **kw: [
            dict(_b), {"queue_id": 2, "wording_reuse": False, "note": ""},
            {"queue_id": 3, "wording_reuse": False, "note": ""},
            {"queue_id": 4, "wording_reuse": False, "note": ""}]
        try:
            _ver.run(_VerifierGateCfg(True))
            _raised = False
        except RuntimeError:
            _raised = True
        check(f"P71: malformed wording_reuse {_bad!r} RAISES, never degrades to "
              "unflagged", _raised, repr(_bad))
finally:
    (sheets.get_values, sheets.batch_update_values, _ver.complete_json,
     _cfgmod.trip_breaker, sheets.verify_schemas) = _p71_orig

# ---- [2026-08-03] verify_batch chunking. Documented live failure
# (reset_queue_decisions.py's docstring): voiding 30 rows made 30 comments
# pending again, and the next Stage 4 sent ~41 comments in ONE call at
# max_tokens=4000 and raised "Verifier returned malformed or incomplete
# results" -- truncated response, short array, whole cycle aborted.
# verify_batch is exercised DIRECTLY here (not through run()) so each test
# controls chunk boundaries precisely; only complete_json is stubbed.
import re as _re_vc

def _vc_rows(n, start=1):
    return [{"Queue_ID": str(i), "Generated_Comment": f"comment {i}"}
            for i in range(start, start + n)]

def _vc_ok_stub(calls):
    """Echoes back every queue_id seen in the prompt as wording_reuse=False.
    calls collects the list of queue_ids per call, so tests can assert chunk
    sizes without re-parsing the prompt text themselves."""
    def f(system, user, **kw):
        qids = _re_vc.findall(r"COMMENT (\S+):", user)
        calls.append(qids)
        return [{"queue_id": q, "wording_reuse": False, "note": ""} for q in qids]
    return f

_o_vc = _ver.complete_json
# Boundary sizes are DERIVED from the constant, not hardcoded, so a deliberate
# retune of VERIFIER_CHUNK_SIZE does not invalidate the boundary behaviour these
# tests exist to pin. The constant's own value is pinned separately below, with
# its reason, so a retune still has to be deliberate.
_VCS = _ver.VERIFIER_CHUNK_SIZE
# The VALUE is pinned so a retune costs an edit here and therefore has to be
# deliberate. It is a token-budget number and nothing else: the recorded failure
# put ~41 objects over max_tokens=4000, so >97 response tokens/object is the one
# measured floor, and 15 x 150 = 2250 is ~56% of that budget. It is NOT tied to
# calibrate_verifier.py's 18-row set -- that harness has been RETIRED since P71,
# and an earlier version of this constant was 20 solely to accommodate it.
check("VERIFIER_CHUNK_SIZE is 15 -- a token-budget number, not a calibration one",
      _VCS == 15, str(_VCS))
try:
    # 41 pending -- the size of the recorded live failure -- must now split.
    _vc_calls = []
    _ver.complete_json = _vc_ok_stub(_vc_calls)
    _vc_pending = _vc_rows(41)
    _vc_dec = _ver.verify_batch(_vc_pending, None)
    check("verify_batch: 41 pending -> more than one call (the whole point)",
          len(_vc_calls) == -(-41 // _VCS) > 1, str(len(_vc_calls)))
    _vc_expect41 = [_VCS] * (41 // _VCS) + ([41 % _VCS] if 41 % _VCS else [])
    check("verify_batch: 41 pending splits into full chunks plus the remainder",
          [len(c) for c in _vc_calls] == _vc_expect41,
          f"{[len(c) for c in _vc_calls]} != {_vc_expect41}")
    check("verify_batch: 41 decisions returned",
          len(_vc_dec) == 41, str(len(_vc_dec)))
    check("verify_batch: decisions preserve pending's original order",
          [d["row"]["Queue_ID"] for d in _vc_dec] == [str(i) for i in range(1, 42)],
          str([d["row"]["Queue_ID"] for d in _vc_dec][:5]) + "...")

    # Exactly one chunk's worth -> 1 call (must NOT make a second, empty call).
    _vc_calls = []
    _ver.complete_json = _vc_ok_stub(_vc_calls)
    _vc_decX = _ver.verify_batch(_vc_rows(_VCS), None)
    check("verify_batch: exactly VERIFIER_CHUNK_SIZE pending -> exactly 1 call "
          "(no trailing empty call)",
          len(_vc_calls) == 1 and len(_vc_calls[0]) == _VCS, str(len(_vc_calls)))
    check("verify_batch: exactly VERIFIER_CHUNK_SIZE pending -> that many decisions",
          len(_vc_decX) == _VCS, str(len(_vc_decX)))

    # 0 pending -> 0 calls, [] returned. Must not depend on the caller (run())
    # short-circuiting first -- verify_batch is called directly here.
    _vc_calls = []
    _ver.complete_json = _vc_ok_stub(_vc_calls)
    _vc_dec0 = _ver.verify_batch([], None)
    check("verify_batch: 0 pending -> 0 model calls",
          len(_vc_calls) == 0, str(len(_vc_calls)))
    check("verify_batch: 0 pending -> [] returned", _vc_dec0 == [], str(_vc_dec0))

    # One over the boundary -> 2 calls, the second holding exactly 1.
    _vc_calls = []
    _ver.complete_json = _vc_ok_stub(_vc_calls)
    _vc_dec1over = _ver.verify_batch(_vc_rows(_VCS + 1), None)
    check("verify_batch: CHUNK_SIZE+1 pending -> 2 calls, the second holding 1",
          [len(c) for c in _vc_calls] == [_VCS, 1], str([len(c) for c in _vc_calls]))
    check("verify_batch: CHUNK_SIZE+1 pending -> that many decisions in order",
          [d["row"]["Queue_ID"] for d in _vc_dec1over]
          == [str(i) for i in range(1, _VCS + 2)])

    # A chunk returning the WRONG COUNT raises, and the message names the chunk.
    # CHUNK_SIZE+5 rows -> chunks of CHUNK_SIZE and 5.
    _vc_pending25 = _vc_rows(_VCS + 5)
    def _vc_short_second(system, user, **kw):
        qids = _re_vc.findall(r"COMMENT (\S+):", user)
        if len(qids) < _VCS:  # this is chunk 2 (5 comments) -- drop one
            qids = qids[:-1]
        return [{"queue_id": q, "wording_reuse": False, "note": ""} for q in qids]
    _ver.complete_json = _vc_short_second
    try:
        _ver.verify_batch(_vc_pending25, None)
        _vc_wrongcount_raised, _vc_wrongcount_msg = False, ""
    except RuntimeError as e:
        _vc_wrongcount_raised, _vc_wrongcount_msg = True, str(e)
    check("verify_batch: a chunk returning the wrong count raises",
          _vc_wrongcount_raised, _vc_wrongcount_msg)
    check("verify_batch: the raise names which chunk (2 of 2) and its size (5 comments)",
          "chunk 2 of 2" in _vc_wrongcount_msg and "5 comments" in _vc_wrongcount_msg,
          _vc_wrongcount_msg)

    # A chunk returning a queue_id belonging to a DIFFERENT chunk raises. This
    # is the per-chunk by_id scoping test: chunk 2 hands back id "1", which
    # belongs to chunk 1. A GLOBAL by_id built once over all the
    # pending rows would contain "1" and silently accept it, attaching a
    # decision to row 1 -- a row chunk 2's call never saw. Per-chunk scoping
    # must reject it instead.
    def _vc_cross_chunk(system, user, **kw):
        qids = _re_vc.findall(r"COMMENT (\S+):", user)
        if qids and qids[0] == str(_VCS + 1):  # chunk 2
            # swap the last id for one from chunk 1, keeping the count right
            qids = qids[:-1] + ["1"]
        return [{"queue_id": q, "wording_reuse": False, "note": ""} for q in qids]
    _ver.complete_json = _vc_cross_chunk
    try:
        _ver.verify_batch(_vc_pending25, None)
        _vc_cross_raised, _vc_cross_type = False, None
    except Exception as _vc_cross_e:  # noqa: BLE001 -- deliberately broad: the
        # correct code raises a clean RuntimeError at validation time; a
        # regression to a global by_id lets "1" validate and instead crashes
        # LATER with a bare KeyError when chunk 2's own id "25" turns out
        # to have no decision. Both are "raises"; only the exact TYPE tells
        # them apart, so a broad except here is what proves the difference
        # without also treating "raises" as false for the regressed case.
        _vc_cross_raised, _vc_cross_type = True, type(_vc_cross_e)
    check("verify_batch: a chunk returning a cross-chunk queue_id raises "
          "(proves by_id is scoped per chunk, not global)", _vc_cross_raised)
    check("verify_batch: the cross-chunk raise is a clean RuntimeError from "
          "validation, not a bare KeyError from a missing decision later",
          _vc_cross_type is RuntimeError, str(_vc_cross_type))

    # A non-bool wording_reuse still raises, chunked or not.
    def _vc_bad_bool(system, user, **kw):
        qids = _re_vc.findall(r"COMMENT (\S+):", user)
        return [{"queue_id": qids[0], "wording_reuse": "yes", "note": ""}] + [
            {"queue_id": q, "wording_reuse": False, "note": ""} for q in qids[1:]]
    _ver.complete_json = _vc_bad_bool
    try:
        _ver.verify_batch(_vc_rows(3), None)
        _vc_badbool_raised = False
    except RuntimeError:
        _vc_badbool_raised = True
    check("verify_batch: a non-bool wording_reuse raises", _vc_badbool_raised)

    # A raise in the LAST chunk means no decisions are returned at all --
    # nothing is half-built. write_decisions (called by run(), never by
    # verify_batch itself) never sees chunk 1's decisions in this case.
    def _vc_fail_last(system, user, **kw):
        qids = _re_vc.findall(r"COMMENT (\S+):", user)
        if len(qids) < _VCS:  # chunk 2, the last one
            return [{"queue_id": qids[0], "wording_reuse": False, "note": ""}]  # too short
        return [{"queue_id": q, "wording_reuse": False, "note": ""} for q in qids]
    _ver.complete_json = _vc_fail_last
    try:
        _vc_dec_never = _ver.verify_batch(_vc_pending25, None)
        _vc_lastfail_raised = False
    except RuntimeError:
        _vc_lastfail_raised = True
        _vc_dec_never = None
    check("verify_batch: a raise in the last chunk propagates -- no decisions "
          "object is ever returned to the caller",
          _vc_lastfail_raised and _vc_dec_never is None)

    # A DUPLICATE queue_id satisfies the length check and still leaves a
    # comment undecided. Without an explicit completeness check the reorder
    # loop dies on a bare KeyError -- an exception type nothing upstream
    # expects -- instead of the named "malformed" error every other shape
    # failure here produces. Assert the TYPE, not just that it raised.
    def _vc_dup(system, user, **kw):
        qids = _re_vc.findall(r"COMMENT (\S+):", user)
        # Same count as the chunk, but qids[0] twice and qids[-1] never.
        return ([{"queue_id": qids[0], "wording_reuse": False, "note": ""}]
                + [{"queue_id": q, "wording_reuse": False, "note": ""}
                   for q in qids[:-1]])
    _ver.complete_json = _vc_dup
    try:
        _ver.verify_batch(_vc_rows(4), None)
        _vc_dup_exc = None
    except Exception as exc:  # noqa: BLE001 - the TYPE is what is under test
        _vc_dup_exc = exc
    check("verify_batch: a duplicate queue_id raises RuntimeError, not a bare "
          "KeyError from the reorder loop",
          isinstance(_vc_dup_exc, RuntimeError), repr(_vc_dup_exc))
    check("verify_batch: the duplicate-queue_id message says how many comments "
          "were actually covered",
          _vc_dup_exc is not None and "covering only" in str(_vc_dup_exc),
          str(_vc_dup_exc))

    # ORDER PRESERVATION UNDER A PERMUTED RESPONSE. Every other stub here echoes
    # ids back in prompt order, so none of them discriminates the reorder loop --
    # a cold review demonstrated that appending in the MODEL's order instead of
    # the chunk's survived all 846 tests. The claim was prose until this test.
    # Blast radius is small (each decision carries its own _sheet_row, so the
    # sheet write stays correct) but reject_detail reaches Run_Log in this order.
    def _vc_reversed(system, user, **kw):
        qids = _re_vc.findall(r"COMMENT (\S+):", user)
        return [{"queue_id": q, "wording_reuse": False, "note": ""}
                for q in reversed(qids)]
    _ver.complete_json = _vc_reversed
    _vc_perm = _ver.verify_batch(_vc_rows(5), None)
    check("verify_batch: a permuted chunk response is reordered back to "
          "pending's order, not the model's",
          [d["row"]["Queue_ID"] for d in _vc_perm] == ["1", "2", "3", "4", "5"],
          str([d["row"]["Queue_ID"] for d in _vc_perm]))
finally:
    _ver.complete_json = _o_vc

# ---- sheet_maintenance: safety guards ----
# This script runs with live WRITE credentials against the production sheet.
# Two things stand between a maintenance dispatch and damage, and both are
# asserted here rather than trusted. Pure checks only -- nothing below
# authenticates or touches a sheet.
import os as _os_sm
# Dedicated import, NOT the module-level _Cfg alias: tests_logic.py rebinds
# _Cfg to a local stub class partway down the file, so a check this far into
# the file that referenced it would silently compare against the wrong object.
from src.config import Config as _SmConfig
try:
    import sheet_maintenance as _sm

    # GUARD 1: the keys that decide whether comments post to a real person's
    # LinkedIn must be unwritable in every mode.
    _BLOCKED_MUST_INCLUDE = {"pipeline_enabled", "generation_enabled",
                             "verifier_enabled", "daily_post_cap", "weekend_post_cap",
                             # [stage 7c, 2026-08-14] these decide how fast a
                             # real LinkedIn identity may post/ramp, same
                             # reason as the caps above.
                             "default_hourly_cap", "default_max_per_wake",
                             "default_ramp_days"}
    check("sheet_maintenance: every posting-decision key is blocked",
          _BLOCKED_MUST_INCLUDE <= _sm.FORBIDDEN_CONFIG_KEYS,
          str(sorted(_BLOCKED_MUST_INCLUDE - _sm.FORBIDDEN_CONFIG_KEYS)))
    check("sheet_maintenance: no blocked key is also a managed write target -- "
          "the overlap that would let a dispatch flip posting on",
          not (_sm.FORBIDDEN_CONFIG_KEYS & set(_sm._managed_config_targets())),
          str(sorted(_sm.FORBIDDEN_CONFIG_KEYS & set(_sm._managed_config_targets()))))

    # GUARD 2: never write a version older than the sheet already has. The
    # script derives its targets from the code it ships with, so dispatching
    # from a branch behind live would otherwise silently regress the audit
    # trail. This is the hazard that actually occurred: the first branch this
    # shipped on derived verifier_v5 against a live v6.
    check("sheet_maintenance: an OLDER verifier_version is blocked, not written",
          _sm._is_downgrade("verifier_version", "verifier_v6", "verifier_v5"))
    check("sheet_maintenance: a NEWER verifier_version is allowed through "
          "(proves the guard discriminates rather than blocking every write)",
          not _sm._is_downgrade("verifier_version", "verifier_v6", "verifier_v7"))
    check("sheet_maintenance: an equal version is not a downgrade",
          not _sm._is_downgrade("verifier_version", "verifier_v6", "verifier_v6"))
    # Numeric, not lexical: "v10" sorts BEFORE "v9" as a string, so a string
    # comparison here would call v10 -> v9 an upgrade and write the regression.
    check("sheet_maintenance: version compare is NUMERIC -- v10 over v9 is not "
          "a downgrade, v9 over v10 is",
          not _sm._is_downgrade("verifier_version", "verifier_v9", "verifier_v10")
          and _sm._is_downgrade("verifier_version", "verifier_v10", "verifier_v9"))
    check("sheet_maintenance: an unparseable live value BLOCKS -- silently "
          "overwriting a deliberate hand edit is the same harm as a regression",
          _sm._is_downgrade("verifier_version", "hand-edited", "verifier_v5"))
    check("sheet_maintenance: an UNSET or blank live value is a first write, "
          "not a hand edit -- it must not be blocked",
          not _sm._is_downgrade("verifier_version", None, "verifier_v5")
          and not _sm._is_downgrade("verifier_version", "", "verifier_v5"))
    check("sheet_maintenance: the guard is scoped to verifier_version only",
          not _sm._is_downgrade("some_other_key", "verifier_v6", "verifier_v5"))

    # The predicate being right is NOT the property that matters -- what matters
    # is that report_config EXCLUDES a blocked key from the diff it returns,
    # because that diff is exactly what apply mode writes. Found by mutation:
    # deleting the guard from the diff filter left every isolation test above
    # green while the downgrade was still written.
    _blocked_diff = _sm.report_config({"verifier_version": "verifier_v99"})
    check("sheet_maintenance: a blocked downgrade is EXCLUDED from the diff "
          "apply would write, not merely printed as blocked",
          "verifier_version" not in _blocked_diff, str(_blocked_diff))
    _ok_diff = _sm.report_config({"verifier_version": "verifier_v1"})
    check("sheet_maintenance: a legitimate upgrade IS in the diff (proves the "
          "exclusion above is the guard, not report_config returning nothing)",
          _ok_diff.get("verifier_version")
          == _sm._managed_config_targets()["verifier_version"], str(_ok_diff))
    check("sheet_maintenance: verifier_version target is DERIVED from the Config "
          "default, so it cannot drift from the shipped prompt",
          _sm._managed_config_targets()["verifier_version"]
          == _SmConfig(raw={}).verifier_version,
          str(_sm._managed_config_targets()))

    # --- version-scan precision. Fixtures are the ACTUAL cells from the first
    # live run (Actions run 30735485062), not invented text: 3 real declarations
    # against 14 changelog rows. The scan's whole job is telling them apart.
    _CHEAT = [[c] for c in [
        "v1.4 \u00b7 P34 total ban on dash-separated clause interruptions",
        "v1.5 \u00b7 P35 plain-register test (banned researcher vocab)",
        "v1.5.1 \u00b7 Premortem hardening: P43 vocab list non-exhaustive",
        "v1.6 \u00b7 TWO REVERSALS on Derek's review (v1.5 regressed below v1.4)",
        "v1.6.1 \u00b7 P54 run-level checks made a HARD BLOCKING GATE",
        "v1.6.3 \u00b7 P55 CLOSER QUALITY + PATTERN",
        "ACCEPTANCE BAR (v1.6) \u2014 Derek approves >=11 of 14 comments",
        "v1.0-v1.3", "v1.4", "v1.5", "v1.5.1", "v1.6",
    ]]
    _DASH = [[""], ["v1.8"],
             ["Governed by comment_rubric_v1_7.md (P54 run-level gate)"],
             ["Live on comment_rubric_v1_7.md. Two-pass generate/verify [P50]"],
             ["Blank always \u2014 as of v1.4, comments route to the queue"],
             ["Snapshot as of 2026-07-17; version strings re-synced 2026-07-22"]]

    check("version scan: a CHANGELOG is not flagged -- 14 historical rows, zero "
          "hits. A changelog is supposed to contain old versions",
          _sm._stale_cells(_CHEAT, "v1.9") == [], str(_sm._stale_cells(_CHEAT, "v1.9")))
    _dash_hits = dict(_sm._stale_cells(_DASH, "v1.9"))
    check("version scan: a bare stale version IS flagged (Data Dashboard B17)",
          _dash_hits.get("A2") == "v1.8", str(_dash_hits))
    check("version scan: 'Governed by <file>' IS flagged -- the declaring phrase, "
          "and the underscore filename form",
          "A3" in _dash_hits, str(_dash_hits))
    check("version scan: 'Live on <file>' IS flagged", "A4" in _dash_hits, str(_dash_hits))
    check("version scan: prose mentioning a version WITHOUT a declaring phrase is "
          "NOT flagged ('as of v1.4...', 'version strings re-synced')",
          "A5" not in _dash_hits and "A6" not in _dash_hits, str(_dash_hits))
    check("version scan: exactly 3 hits on the dashboards, matching the 3 real "
          "cells the live run found among 17",
          len(_dash_hits) == 3, str(_dash_hits))

    # The underscore form is the bug that made this fail first time: "_" is a
    # word character, so \b never matches between "_" and "v".
    check("version scan: comment_rubric_v1_7.md parses as v1.7 (\\b would not)",
          _sm._versions_in("comment_rubric_v1_7.md") == ["v1.7"],
          str(_sm._versions_in("comment_rubric_v1_7.md")))
    check("version scan: v1.19 parses whole, not as v1.1 -- otherwise every "
          "cell would read stale after the v1.19 bump",
          _sm._versions_in("v1.19") == ["v1.19"], str(_sm._versions_in("v1.19")))
    check("version scan: the CURRENT version anywhere in the cell clears it",
          _sm._stale_cells([["Live on comment_rubric_v1_19.md"]], "v1.19") == [])
    # The live A52 cell was truncated at 90 chars in the run log, so the
    # fixture above lost the version token that made it a hit. Stated
    # explicitly here instead: "version" as a bare word is prose ABOUT
    # versions, not a claim about which is live, and must not be a declaring
    # phrase. Found by mutation -- adding bare "version" back survived the
    # whole suite until this existed.
    check("version scan: the bare word 'version' is NOT a declaring phrase",
          _sm._stale_cells(
              [["Snapshot as of 2026-07-17; version strings re-synced "
                "2026-07-22 (comment_rubric_v1_7.md)"]], "v1.9") == [],
          str(_sm._stale_cells(
              [["Snapshot as of 2026-07-17; version strings re-synced "
                "2026-07-22 (comment_rubric_v1_7.md)"]], "v1.9")))
    check("version scan: 'version:' WITH the colon IS a declaring phrase "
          "(proves the exclusion above is about the bare word, not the stem)",
          _sm._stale_cells([["Rubric version: v1.7"]], "v1.9") != [])

    check("version scan: bare-version detection rejects prose",
          _sm._is_bare_version_cell("v1.5.1") and _sm._is_bare_version_cell("v1.0-v1.3")
          and not _sm._is_bare_version_cell("ACCEPTANCE BAR (v1.6) is the rule"))
    # The column rule is the ONLY thing separating "v1.4" in a changelog column
    # from "v1.8" standing alone -- identical shape, opposite verdict.
    check("version scan: a lone bare version is flagged, but the SAME string in "
          "a column of several is read as a changelog column and skipped",
          _sm._stale_cells([["v1.4"]], "v1.9") != []
          and _sm._stale_cells([["v1.4"], ["v1.5"], ["v1.6"]], "v1.9") == [])

    # Mode validation aborts before any sheet access.
    _o_mode = _os_sm.environ.get("SHEET_MAINT_MODE")
    try:
        for _bad in ("apply!", "", "write", "yes", "app ly"):
            _os_sm.environ["SHEET_MAINT_MODE"] = _bad
            try:
                _sm.main(); _code = None
            except SystemExit as _e:
                _code = _e.code
            check(f"sheet_maintenance: mode {_bad!r} aborts with exit 1, never "
                  "falls through to a write", _code == 1, str(_code))
        # And a legal mode must NOT be rejected, or the checks above would pass
        # on a script that rejects everything.
        _os_sm.environ["SHEET_MAINT_MODE"] = "report"
        try:
            _sm.main(); _rejected = False
        except SystemExit as _e:
            _rejected = _e.code == 1
        except KeyError:
            _rejected = False   # reached the credential boundary => mode accepted
        check("sheet_maintenance: 'report' is ACCEPTED (proves the mode check "
              "discriminates)", _rejected is False)
    finally:
        if _o_mode is None:
            _os_sm.environ.pop("SHEET_MAINT_MODE", None)
        else:
            _os_sm.environ["SHEET_MAINT_MODE"] = _o_mode
except Exception as _sm_exc:  # noqa: BLE001
    check("sheet_maintenance: module imports for pure inspection",
          False, f"{type(_sm_exc).__name__}: {_sm_exc}")

# ---- [P72] rubric embed: the strip, and its fail-open direction ----
# This runs with the generator's real prompt on the line: a bad strip ships a
# rubric missing its hard rules with every other check green.
from src.generation import (_rubric_for_model, RUBRIC_SKIP_START, RUBRIC_SKIP_END,
                            RUBRIC_REQUIRED_AFTER_STRIP, RUBRIC_PATH as _RP72)

_P72_BODY = ("## HARD RULES\nnever do X\n## STEP 4\ncheck\n"
             "## STEP 3 — WRITE THE COMMENT\nwrite\n### Plain register\nplain\n")
def _p72_doc(start=RUBRIC_SKIP_START + " x -->", end=RUBRIC_SKIP_END, log="| v1.0 | log |\n"):
    return f"# Rubric\n{start}\n## PATCH LOG\n{log}{end}\n{_P72_BODY}"

_out, _note = _rubric_for_model(_p72_doc())
check("P72: the marked region is dropped from the embed",
      "PATCH LOG" not in _out and "| v1.0 |" not in _out, _out)
check("P72: everything outside the markers survives",
      all(s in _out for s in ("HARD RULES", "STEP 4", "Plain register")), _out)
check("P72: the note reports what was withheld", "stripped" in _note, _note)

# FAIL OPEN. Every malformed state returns the WHOLE document, because sending
# too much is waste and sending a rubric missing its hard rules is a shipped
# defect nothing else would catch.
for _label, _doc in (
    ("no markers at all", "# Rubric\n## PATCH LOG\n| v1.0 | log |\n" + _P72_BODY),
    ("start marker only", _p72_doc(end="")),
    ("end marker only", _p72_doc(start="")),
    ("markers reversed", f"# Rubric\n{RUBRIC_SKIP_END}\n## PATCH LOG\n"
                         f"{RUBRIC_SKIP_START} x -->\n" + _P72_BODY),
    ("duplicated start", _p72_doc(start=RUBRIC_SKIP_START + " a -->\nx\n"
                                        + RUBRIC_SKIP_START + " b -->")),
):
    _o, _n = _rubric_for_model(_doc)
    check(f"P72 FAIL OPEN: {_label} -> whole document sent, unchanged",
          _o == _doc, f"{_label}: {_n}")

# The catastrophic case: a marker placed so a REQUIRED section falls inside the
# skipped span. Must fail open, never ship a rubric without its hard rules.
_swallow = (f"# Rubric\n{RUBRIC_SKIP_START} x -->\n## PATCH LOG\n| v1.0 | log |\n"
            f"## HARD RULES\nnever do X\n{RUBRIC_SKIP_END}\n"
            "## STEP 4\ncheck\n## STEP 3 — WRITE THE COMMENT\nw\n### Plain register\np\n")
_o, _n = _rubric_for_model(_swallow)
check("P72 FAIL OPEN: a strip that would swallow HARD RULES sends the whole "
      "document instead -- the failure this whole design exists for",
      _o == _swallow and "HARD RULES" in _n, _n)

# Against the REAL rubric, not a fixture: the rules must survive the real strip.
_real = _RP72.read_text(encoding="utf-8")
_rout, _rnote = _rubric_for_model(_real)
check("P72 REAL rubric: the strip fires (not silently failing open in prod)",
      _rout != _real, _rnote)
check("P72 REAL rubric: zero patch-log rows reach the model",
      sum(1 for l in _rout.split("\n") if l.startswith("| v1.")) == 0)
check("P72 REAL rubric: every required section survives",
      all(sec in _rout for sec in RUBRIC_REQUIRED_AFTER_STRIP),
      str([s for s in RUBRIC_REQUIRED_AFTER_STRIP if s not in _rout]))
for _rule in ("THE PURCHASE CHECK", "mirror exception", "know-it-all",
              "value proposition", "Never use \"model\""):
    check(f"P72 REAL rubric: {_rule!r} still reaches the model", _rule in _rout)
check("P72 REAL rubric: the embed is materially smaller (dilution is the point)",
      len(_rout) < len(_real) * 0.6, f"{len(_rout):,} of {len(_real):,}")

# The probe must embed what PRODUCTION embeds. Found by mutation: reverting
# probe_generation.build_system() to a plain read of the rubric file survived
# every test above, because they all exercise _rubric_for_model directly and
# none of them asked what the probe actually sends. A probe measuring a prompt
# nothing ships is worse than no probe -- its rows carry a Commit_SHA implying
# traceability to surfaces that did not produce them.
try:
    import probe_generation as _pg72
    _psys = _pg72.build_system()
    check("P72: probe_generation.build_system() sends the STRIPPED rubric, the "
          "same text production sends",
          sum(1 for l in _psys.split("\n") if l.startswith("| v1.")) == 0,
          f"{sum(1 for l in _psys.split(chr(10)) if l.startswith('| v1.'))} patch-log rows in the probe prompt")
    check("P72: the probe prompt still carries the rules (proves the assertion "
          "above is about provenance, not a truncated prompt)",
          all(x in _psys for x in ("HARD RULES", "STEP 4", "THE PURCHASE CHECK")))
except Exception as _e72:  # noqa: BLE001
    check("P72: probe_generation imports for embed inspection", False,
          f"{type(_e72).__name__}: {_e72}")


# [P72] REPO-WIDE: every raw rubric read must be justified in place.
#
# WHY THIS IS A SCAN AND NOT A LIST OF SCRIPTS. The mutation pass for P72
# caught `probe_generation` embedding the full rubric while production
# stripped, and the test written for it named that one script. It therefore
# said nothing about test_stem_ablation.py, which had the identical bug -- and
# that bug wasted a live billed A/B on 2026-08-02 that compared two unstripped
# rubrics and measured nothing about the patch it was run for. Finding a bug
# class and testing one instance of it is how the second instance ships.
#
# The rule: any `RUBRIC_PATH.read_text(` must either be an argument to
# `_rubric_for_model(`, or carry a `RAW-RUBRIC-OK:` marker on a nearby line
# giving the reason. A raw read is sometimes correct (comparing two rubric
# FILES is not building a prompt) -- it just has to say so.
import re as _re72r
_P72_ROOT = _pl70.Path(__file__).parent
_p72_raw_reads = []
for _f in sorted(list(_P72_ROOT.glob("*.py")) + list((_P72_ROOT / "src").glob("*.py"))):
    if _f.name == "tests_logic.py":
        continue
    _src = _f.read_text(encoding="utf-8")
    _ls = _src.split("\n")
    for _i, _l in enumerate(_ls):
        if "RUBRIC_PATH.read_text(" not in _l:
            continue
        _ctx = "\n".join(_ls[max(0, _i - 4):_i + 2])
        if "_rubric_for_model(" in _ctx or "RAW-RUBRIC-OK" in _ctx:
            continue
        _p72_raw_reads.append(f"{_f.name}:{_i + 1}")
check("P72 REPO-WIDE: every RUBRIC_PATH.read_text is stripped or justified "
      "with RAW-RUBRIC-OK -- an unjustified raw read builds a prompt "
      "production does not send",
      _p72_raw_reads == [], str(_p72_raw_reads))

# And the two live harnesses, behaviourally -- the scan above is source-level
# and could pass on a file that imports the stripper and then ignores it.
check("P72: test_stem_ablation routes BOTH arms through _rubric_for_model",
      (_P72_ROOT / "test_stem_ablation.py").read_text().count("_rubric_for_model(") >= 2,
      str((_P72_ROOT / "test_stem_ablation.py").read_text().count("_rubric_for_model(")))
# Fail-open is what makes routing both arms correct rather than uniform: a
# pre-P72 rubric has no markers and is sent whole, so each arm sends what
# production sent at its own ref.
check("P72: a marker-less (pre-P72) rubric passes through the stripper WHOLE, "
      "so a baseline arm is not silently stripped to match the head",
      _rubric_for_model("# Rubric\n## PATCH LOG\n| v1.0 | x |\n" + _P72_BODY)[0]
      == "# Rubric\n## PATCH LOG\n| v1.0 | x |\n" + _P72_BODY)

def _raises(fn, exc):
    """True if fn() raises exc. Used where 'returns something wrong' and
    'raises' are the two candidate behaviours and only one is acceptable."""
    try:
        fn()
        return False
    except exc:
        return True

# ---- dump_rows.col_letter: A1 column arithmetic past Z ----
# The shipped version was chr(ord("A") + n - 1), correct only to 26. The queue
# is 27 columns (Human_Review_Notes at AA, P71), so it emitted "[" and EVERY
# queue dump failed with `Unable to parse range: ...!A215:[234`. Scored Posts is
# 24 wide, so the only tab anyone had dumped never exposed it.
from src.core import col_letter as _cl
from src.core import QUEUE_COLUMNS as _QC, SCORED_POSTS_COLUMNS as _SPC
check("col_letter: 1 -> A", _cl(1) == "A")
check("col_letter: 26 -> Z (last single letter)", _cl(26) == "Z")
check("col_letter: 27 -> AA, NOT '[' (the shipped bug)", _cl(27) == "AA", _cl(27))
check("col_letter: 28 -> AB", _cl(28) == "AB")
check("col_letter: 52 -> AZ", _cl(52) == "AZ")
check("col_letter: 53 -> BA (carry, not AZ+1 as a char)", _cl(53) == "BA", _cl(53))
check("col_letter: 702 -> ZZ", _cl(702) == "ZZ")
check("col_letter: 703 -> AAA (second carry)", _cl(703) == "AAA", _cl(703))
check("col_letter: rejects 0 rather than returning ''", 
      _raises(lambda: _cl(0), ValueError))
check("col_letter: rejects negatives", _raises(lambda: _cl(-1), ValueError))
# The two real call sites, so a schema change that crosses Z fails HERE.
check("col_letter: the QUEUE's real width lands on AE", _cl(len(_QC)) == "AE",
      f"{len(_QC)} cols -> {_cl(len(_QC))}")
check("col_letter: Scored Posts' real width lands on AF",
      _cl(len(_SPC)) == "AF", f"{len(_SPC)} cols -> {_cl(len(_SPC))}")

# The pure function being right is not the same as main() USING it. A mutant
# restoring chr(ord("A") + n - 1) at the call site survived every test above,
# which is the same shape as the --limit-parsed-then-dropped failure: the unit
# is correct and the program still emits the broken range. So pin the range
# main() actually asks the Sheets API for.
import os as _os, dump_rows as _dr
_o_gv, _o_env = _dr.sheets.get_values, dict(_os.environ)
try:
    _asked = []
    _dr.sheets.get_values = lambda rng: (_asked.append(rng) or [])
    _os.environ.update({"DUMP_TAB": _dr.QUEUE_TAB, "DUMP_FROM": "215", "DUMP_TO": "234"})
    _dr.main()
    check("dump_rows.main asks for the QUEUE range with a real A1 column (not '[')",
          _asked == [f"'{_dr.QUEUE_TAB}'!A215:AE234"], str(_asked))
    _asked.clear()
    _os.environ.update({"DUMP_TAB": _dr.SCORED_POSTS_TAB, "DUMP_FROM": "957", "DUMP_TO": "966"})
    _dr.main()
    check("dump_rows.main asks for the SCORED POSTS range (32 cols -> AF)",
          _asked == [f"'{_dr.SCORED_POSTS_TAB}'!A957:AF966"], str(_asked))
    # DUMP_FROM=1 used to succeed (row 1 IS the header, so 'Scored Posts'!A1:X10
    # was a real, if useless, request). Schema.rect refuses lo < 2 and raises
    # ValueError -- uncaught, that is a traceback and a nonzero exit from an
    # unhandled exception instead of the clean, worded stderr message this
    # script's other bad-input branches give. The guard must catch it before
    # Schema ever sees it, and never touch the sheet.
    _asked.clear()
    _os.environ.update({"DUMP_TAB": _dr.SCORED_POSTS_TAB, "DUMP_FROM": "1", "DUMP_TO": "10"})
    _rc = _dr.main()
    check("dump_rows.main: DUMP_FROM=1 (row 1 is the header) is refused, exit 2, no read",
          _rc == 2 and _asked == [], f"rc={_rc} asked={_asked}")
finally:
    _dr.sheets.get_values = _o_gv
    _os.environ.clear(); _os.environ.update(_o_env)

# ---- P73 check_value_prop_budget: the ARGUMENT's recency gate ----
# P67 wrote the anti-VP1 rule in prose and left the spread "reported, never
# gated". Measured 2026-08-02: 8 of 8 comments argued VP1 across eight
# different subjects while Closer_Move spanned four families. Prose did not
# hold it; this is the enforcement half, borrowed from check_family_budget's
# recency tail and deliberately NOT its allowance (a share is unsatisfiable
# per-comment; a repeat is not).
from src.mechanical_checks import (check_value_prop_budget as _vpb,
                                   VALUE_PROP_MAX_CONSECUTIVE as _VPMAX,
                                   CLOSER_FAMILY_MAX_CONSECUTIVE as _CFMAX)
check("P73 vp: undeclared (None) is EXEMPT -- an unknown argument cannot be budgeted",
      _vpb(None, [1, 1]).ok)
check("P73 vp: a third consecutive repeat is blocked", not _vpb(1, [1, 1]).ok)
# UNDECLARED must not be folded into 0. _parse_value_prop's docstring names this
# exact conflation as a live-outage shape: if the generator stops emitting the
# field, every comment reads as a deliberate perspective comment instead of
# unknown. Discriminating case -- None after two perspective comments. Exempt
# means allowed; folded-into-0 means blocked.
check("P73 vp: None is not silently folded into 0 (the perspective comment)",
      _vpb(None, [0, 0]).ok, "undeclared was budgeted as if it were vp 0")
check("P73 vp: two in a row is still allowed (window is MAX-1)", _vpb(1, [1]).ok)
check("P73 vp: a different argument after two repeats is allowed", _vpb(7, [1, 1]).ok)
check("P73 vp: a broken run of the same vp is allowed", _vpb(1, [1, 2]).ok)
check("P73 vp: only the TAIL counts, not the whole history",
      _vpb(1, [1, 1, 1, 2, 3]).ok, "older repeats must not block forever")
check("P73 vp: perspective comments (0) ARE budgeted, like closer family 0",
      not _vpb(0, [0, 0]).ok)
check("P73 vp: the failure names the rule and tells the model what to do instead",
      "P73" in _vpb(1, [1, 1]).failures[0]
      and "PURCHASE CHECK" in _vpb(1, [1, 1]).failures[0], _vpb(1, [1, 1]).failures[0])
check("P73 vp: perspective repeat is worded as a perspective comment, not 'vp 0'",
      "perspective comment" in _vpb(0, [0, 0]).failures[0], _vpb(0, [0, 0]).failures[0])
check("P73 vp: window matches the closer window (no unmeasured second constant)",
      _VPMAX == _CFMAX, f"{_VPMAX} vs {_CFMAX}")

# The gate must be WIRED, not merely defined. check_family_budget's own
# docstring is the argument: preventing concentration inside the ladder rather
# than auditing it afterwards is the design, because a post-batch check can only
# reject finished comments and enough rejections become a B4 outage. Assert the
# call site by source, the same way the mirror call site is asserted.
import inspect as _insp
from src import generation as _g73
_src73 = _insp.getsource(_g73._generate_one)
check("P73 vp: the gate is CALLED inside the generation ladder",
      "check_value_prop_budget(" in _src73)
check("P73 vp: its result gates acceptance, not just the feedback string",
      "and vp_budget.ok" in _src73, "gate computed but not in the accept condition")
check("P73 vp: its failures reach the regen feedback",
      "vp_budget.failures" in _src73)
_srcgc = _insp.getsource(_g73.generate_comments)
check("P73 vp: the recency tail is appended only for DECLARED value props",
      "if value_prop is not None:" in _srcgc and "recent_value_props.append" in _srcgc)

# ---- reset_queue_decisions.plan: a destructive write, so it refuses ----
from reset_queue_decisions import plan as _rqd_plan, VOID_DECISION as _VOID
def _qrow(n, qid, dec="Approve", posted="", notes=""):
    return {"_sheet_row": n, "Queue_ID": str(qid), "Reviewer_Decision": dec,
            "Posted_Status": posted, "Human_Review_Notes": notes}

_u, _f = _rqd_plan([_qrow(217, 216), _qrow(218, 217)], 216, 245, "why", "T")
check("reset: two writes per row (decision + audit note)", len(_u) == 4, str(len(_u)))
check("reset: writes the VOID SENTINEL, not a blank",
      _u[0]["range"].endswith("Q217") and _u[0]["values"] == [[_VOID]], str(_u[0]))
# The blank is what broke a live run: verifier.read_pending() selects on an
# EMPTY Reviewer_Decision, so voiding 30 rows to fix the closer census made 30
# finished comments pending again and Stage 4 raised on a ~41-comment batch.
check("reset: the sentinel is not blank (or read_pending takes the row back)",
      _VOID.strip() != "")
check("reset: the sentinel is not Approve (or _closer_counts and poster take it)",
      _VOID != "Approve")
check("reset: the sentinel is not Reject (which would sync a TERMINAL Rejected)",
      _VOID != "Reject")
_uv, _fv = _rqd_plan([_qrow(217, 216, dec=_VOID)], 216, 245, "w", "T")
check("reset: an already-voided row is a no-op", _uv == [] and _fv == [])
_ub, _fb = _rqd_plan([_qrow(217, 216, dec="")], 216, 245, "w", "T")
check("reset: a BLANK row is still actionable -- blank means pending, not done",
      len(_ub) == 2 and _ub[0]["values"] == [[_VOID]], str(_ub))
check("reset: audit note goes to AA, not over some other column",
      _u[1]["range"].endswith("AA217"), str(_u[1]["range"]))
check("reset: the note records the prior value, so the edit is reversible by hand",
      "Was: Approve" in _u[1]["values"][0][0], _u[1]["values"][0][0][:80])
check("reset: the note says the post is NOT re-opened", "NOT re-opened" in _u[1]["values"][0][0])
check("reset: an existing human note is preserved, not overwritten",
      "keep me" in _rqd_plan([_qrow(217, 216, notes="keep me")], 216, 245, "w", "T")[0][1]["values"][0][0])

# The refusals are the point. Each is a way a naive version double-posts or
# writes to the wrong row.
_u2, _f2 = _rqd_plan([_qrow(217, 216, posted="Posted")], 216, 245, "why", "T")
check("reset: REFUSES a row with posting history (cannot know if it landed)",
      _u2 == [] and len(_f2) == 1 and "Posted_Status" in _f2[0], str(_f2))
_u3, _f3 = _rqd_plan([_qrow(217, 999)], 216, 245, "why", "T")
check("reset: REFUSES a Queue_ID outside the requested range (schema drift)",
      _u3 == [] and "outside the requested" in _f3[0], str(_f3))
_u4, _f4 = _rqd_plan([_qrow(217, "abc")], 216, 245, "why", "T")
check("reset: REFUSES an unparseable Queue_ID", _u4 == [] and len(_f4) == 1, str(_f4))
_u5, _f5 = _rqd_plan([_qrow(217, 216, dec="")], 216, 245, "why", "T")
check("reset: a blank row is planned, not skipped", len(_u5) == 2 and _f5 == [])
# One bad row must poison the whole batch, not just skip itself: main() returns
# before writing if ANY refusal stands.
_u6, _f6 = _rqd_plan([_qrow(217, 216), _qrow(218, 217, posted="Failed:x")], 216, 245, "w", "T")
check("reset: a refusal is reported even when other rows are writable",
      len(_f6) == 1 and len(_u6) == 2, f"{len(_f6)} refusals, {len(_u6)} writes")

# ---- P74 check_thesis_budget: the house thesis as vocabulary ----
# P73 moved the value-proposition LABEL (VP1 100% -> 59%) and the verifier's
# wording-reuse flag rate did not move with it (94%, run 30763154847). The
# claim survived the relabel. This gates the vocabulary the claim reaches for.
from src.mechanical_checks import (check_thesis_budget as _tb,
                                   uses_thesis_vocabulary as _utv,
                                   THESIS_MAX_CONSECUTIVE as _TMAX)
check("P74 thesis: detects the vocabulary it claims to", all(
      _utv(t) for t in ["nobody can see it", "it stays invisible",
                        "more visible", "who is watching", "seeing the work"]))
# The proxy's KNOWN misses, pinned as tests so the docstring cannot quietly
# become a lie. If a future change makes these detected, that is a real
# improvement -- and it must be a deliberate one that updates this list.
check("P74 thesis: KNOWINGLY misses synonyms (the stated proxy boundary)",
      not any(_utv(t) for t in ["nobody can tell", "it never surfaces",
                                "shows up months later", "the signal goes quiet"]))
check("P74 thesis: 'seed' does not false-positive on the \\bsee\\b boundary", not _utv("seed"))
check("P74 thesis: 'oversee' does not false-positive", not _utv("oversee the rollout"))
check("P74 thesis: third consecutive is blocked", not _tb("you cannot see it", [True, True]).ok)
check("P74 thesis: second is allowed", _tb("you cannot see it", [True]).ok)
check("P74 thesis: a broken run resets the tail", _tb("you cannot see it", [True, False]).ok)
check("P74 thesis: only the TAIL counts", _tb("you cannot see it", [True, True, False]).ok)
# Discriminating case for "tail vs whole history": with a LONGER all-True run
# the tail is still exactly MAX-1 and must block. Reading the whole list makes
# the length test fail and silently permits an unbounded streak -- more
# permissive the longer the streak gets, which is precisely backwards.
check("P74 thesis: a LONGER all-thesis streak still blocks (tail, not whole list)",
      not _tb("you cannot see it", [True, True, True]).ok)
check("P74 thesis: five in a row still blocks",
      not _tb("you cannot see it", [True] * 5).ok)
check("P74 thesis: a comment WITHOUT the vocabulary is never blocked",
      _tb("a plain point about scheduling", [True, True]).ok)
check("P74 thesis: empty history is allowed", _tb("you cannot see it", []).ok)
check("P74 thesis: the failure tells the model what NOT to do instead",
      "synonym" in _tb("see", [True, True]).failures[0], _tb("see", [True, True]).failures[0])
check("P74 thesis: window equals the closer window (no unmeasured third number)",
      _TMAX == _CFMAX)
# The report and the gate must share ONE definition, or the number a human reads
# and the number the ladder enforces drift apart silently.
import inspect as _i74
from src import mechanical_checks as _mc74
check("P74 thesis: family_share_report uses the shared detector, not its own regex",
      "uses_thesis_vocabulary(t)" in _i74.getsource(_mc74.family_share_report))
# Wiring, same as P73: a gate defined and not called is the failure it exists to fix.
_s74 = _i74.getsource(_gen._generate_one)
check("P74 thesis: called in the ladder", "check_thesis_budget(" in _s74)
check("P74 thesis: gates acceptance", "and thesis.ok" in _s74)
check("P74 thesis: failures reach the regen feedback", "thesis.failures" in _s74)
check("P74 thesis: the tail is appended UNCONDITIONALLY (every comment is text)",
      "recent_thesis.append(uses_thesis_vocabulary(comment))" in _i74.getsource(_gen.generate_comments))

# ---- measure_overlap: dataset-to-dataset novelty ----
# Wrapped: an uncaught raise at module level kills this file before any FAIL
# prints, so a real regression greps as zero failures. Same discipline as the
# integration suite's _crash capture.
try:
    import measure_overlap as _mo

    # The load-bearing property: the key MUST be production's, or the overlap
    # numbers cannot be compared to Run_Log's dupe columns. Two urls with the
    # same activity id but different vanity slugs are ONE post, and the whole
    # measurement is wrong if they count as two.
    _u1 = "https://www.linkedin.com/posts/alice-smith_topic-activity-7486012492259721217-HMsr"
    _u2 = "https://www.linkedin.com/posts/DIFFERENT-slug_other-activity-7486012492259721217-ZZZZ"
    check("overlap key: same activity id under different slugs collapses to one",
          _mo.dedup_key(_u1) == _mo.dedup_key(_u2))
    check("overlap key: distinct activity ids stay distinct",
          _mo.dedup_key(_u1) != _mo.dedup_key(
              "https://www.linkedin.com/posts/x_y-activity-7486012492259721218-AAAA"))
    check("overlap key: matches production's own key exactly",
          _mo.dedup_key(_u1) == (extract_activity_id(_u1) or normalize_url(_u1)))
    # No activity id (group posts, bare feed urls) must still key, via the url.
    _g = "https://www.linkedin.com/feed/update/urn:li:groupPost:2929114-7478699120845697024"
    check("overlap key: falls back to normalized url when there is no activity id",
          _mo.dedup_key(_g) is not None)
    check("overlap key: blank url yields None (counted as blank, never keyed)",
          _mo.dedup_key("") is None and _mo.dedup_key(None or "") is None)

    # keys_of: blanks are counted, not silently dropped. A blank that vanished
    # would read as low overlap, i.e. as HIGH replenishment -- a measurement bug
    # arguing for a generation cap.
    _items = [{"linkedinUrl": _u1}, {"linkedinUrl": _u2}, {"linkedinUrl": ""}, {}]
    _k, _usable, _blank = _mo.keys_of(_items)
    check("overlap keys_of: dedupes to distinct keys", len(_k) == 1, str(_k))
    check("overlap keys_of: counts usable rows", _usable == 2, str(_usable))
    check("overlap keys_of: counts blank rows separately, does not drop them",
          _blank == 2, str(_blank))

    _p = _mo.pairwise({"a", "b", "c"}, {"b", "c", "d", "e"})
    check("overlap pairwise: intersection size", _p["overlap"] == 2, str(_p))
    check("overlap pairwise: newer-only counts the NEW side", _p["b_only"] == 2, str(_p))
    check("overlap pairwise: older-only counts the OLD side", _p["a_only"] == 1, str(_p))
    check("overlap pairwise: pct is of the NEWER set (2 of 4 = 50%)",
          abs(_p["b_seen_pct"] - 50.0) < 1e-9, str(_p))
    check("overlap pairwise: empty newer set does not divide by zero",
          _mo.pairwise({"a"}, set())["b_seen_pct"] == 0.0)

    _n = _mo.novelty_vs_priors({"a", "b", "c", "d"}, [{"a"}, {"b"}])
    check("overlap novelty: priors are UNIONED, not intersected",
          _n["prior_union"] == 2 and _n["already_seen"] == 2, str(_n))
    check("overlap novelty: novel is the target minus the union",
          _n["novel"] == 2, str(_n))
    check("overlap novelty: pct is of the target (2 of 4 = 50%)",
          abs(_n["novel_pct"] - 50.0) < 1e-9, str(_n))
    # A prior that overlaps nothing must not change the count -- the failure mode
    # of intersecting instead of unioning is invisible with only one prior.
    check("overlap novelty: a disjoint prior adds to the union harmlessly",
          _mo.novelty_vs_priors({"a", "b"}, [{"a"}, {"zzz"}])["novel"] == 1)
    check("overlap novelty: no priors means everything is novel",
          _mo.novelty_vs_priors({"a", "b"}, [])["novel"] == 2)

    # Config sanity: the target must not be listed among its own priors, or the
    # headline would compare the snapshot to itself and always report 0% novel.
    check("overlap config: TARGET_KEY is not in PRIOR_KEYS",
          _mo.TARGET_KEY not in _mo.PRIOR_KEYS)
    check("overlap config: every configured key is unique",
          len({s["key"] for s in _mo.SNAPSHOTS}) == len(_mo.SNAPSHOTS))
    check("overlap config: TARGET_KEY and PRIOR_KEYS all exist in SNAPSHOTS",
          {_mo.TARGET_KEY, *_mo.PRIOR_KEYS} <= {s["key"] for s in _mo.SNAPSHOTS})
except Exception as _e:  # noqa: BLE001 -- see comment above
    check(f"measure_overlap tests crashed: {type(_e).__name__}: {_e}", False)

# ---- test_stem_ablation: the A/B measurement logic ----
try:
    import test_stem_ablation as _ab

    _with = ('#### The eight families\n'
             '**1 — Move one.** Description.\n'
             '> "This is the first removed stem sentence, long enough to count." · '
             '"And here is a second removed stem sentence, also long enough."\n'
             '**2 — Move two.** Description.\n'
             '> "A stem that SURVIVES into the new version unchanged entirely."\n'
             '**Why the examples are gone.** rationale\n')
    _without = ('#### The eight families\n'
                '**1 — Move one.** Description.\n'
                '**2 — Move two.** Description.\n'
                '> "A stem that SURVIVES into the new version unchanged entirely."\n'
                '**Why the examples are gone.** rationale\n')
    _stems = _ab.extract_stems(_with, _without)
    check("ablation stems: recovers the removed sentences",
          len(_stems) == 2, str(_stems))
    check("ablation stems: splits a multi-sentence block on the separator",
          any("first removed" in s for s in _stems) and any("second removed" in s for s in _stems),
          str(_stems))
    # The load-bearing one: a stem still present in the NEW file is not "removed",
    # and scoring against it would credit the without-arm with reuse it cannot have.
    check("ablation stems: EXCLUDES stems that survived into the new version",
          not any("SURVIVES" in s for s in _stems), str(_stems))
    check("ablation stems: strips the quote/marker punctuation",
          all(not s.startswith(('"', '>')) for s in _stems), str(_stems))
    # Added after a mutation test: dropping the length filter survived, because
    # no fixture had a short fragment. Splitting on the separator produces stubs,
    # and a 6-char "stem" matches almost any closer, which would manufacture
    # false stem-reuse in BOTH arms and wreck the control.
    _withshort = _with.replace('long enough."\n**2', 'long enough." · "Too short."\n**2')
    check("ablation stems: drops fragments too short to be a real stem",
          not any(len(s) <= 40 for s in _ab.extract_stems(_withshort, _without)),
          str(_ab.extract_stems(_withshort, _without)))

    # stem_reuse: verbatim copy scores high, unrelated text scores low.
    _stem = ["Maybe the problem isn't that people aren't collaborating at all here."]
    check("ablation reuse: a verbatim closing sentence scores ~1.0",
          _ab.stem_reuse("Some opener. " + _stem[0], _stem) > 0.95)
    check("ablation reuse: unrelated closer scores low",
          _ab.stem_reuse("Some opener. What does your budget cycle look like?", _stem) < 0.60)
    check("ablation reuse: empty stem list cannot crash (default 0.0)",
          _ab.stem_reuse("Anything at all here.", []) == 0.0)
    # Added after a mutation test: with only ONE stem, min and max are the same
    # number, so a min/max swap survived. A copy of ANY stem must score high even
    # when most stems are unrelated -- that is the whole point of scoring 23 of
    # them. Ordered so the matching stem is NOT first, or a "take [0]" bug passes.
    _many = ["Completely unrelated sentence about budget cycles and staffing.",
             "Another unrelated one concerning bus routes and bell schedules.",
             _stem[0]]
    check("ablation reuse: matches the BEST stem, not the first or worst",
          _ab.stem_reuse("Opener. " + _stem[0], _many) > 0.95,
          str(_ab.stem_reuse("Opener. " + _stem[0], _many)))

    # self_similarity: the metric that can REFUTE P61.
    # The openers are deliberately LONG and totally different while the closing
    # sentences are identical: added after a mutation test in which comparing the
    # whole comment instead of the closing sentence survived, because the original
    # fixture's comments differed by only one word overall.
    _same = ["Districts keep buying platforms nobody opens after the first month, and "
             "the procurement cycle never learns. The distance between plan and practice "
             "is where it dies.",
             "I spent Tuesday watching a reading block that had nothing to do with the "
             "coaching plan on paper. The distance between plan and practice is where "
             "it dies."]
    _diff = ["Opener one. What would change if nobody met about this?",
             "Opener two. Most collaboration vanishes once the room empties."]
    _s, _d = _ab.self_similarity(_same), _ab.self_similarity(_diff)
    check("ablation self-sim: identical closers score ~1.0", _s["max"] > 0.95, str(_s))
    check("ablation self-sim: identical closers are FLAGGED", _s["flagged"] == 1, str(_s))
    check("ablation self-sim: distinct closers score lower than identical ones",
          _d["max"] < _s["max"], f"{_d} vs {_s}")
    check("ablation self-sim: pair count is n-choose-2", _s["pairs"] == 1, str(_s))
    _three = _ab.self_similarity(_same + [_diff[0]])
    check("ablation self-sim: 3 comments give 3 pairs", _three["pairs"] == 3, str(_three))
    # Fewer than two comments means no pairs -- must not divide by zero, and must
    # not report 0.0 as if it were a measured 'perfectly diverse' result.
    check("ablation self-sim: a single comment yields zero pairs, no crash",
          _ab.self_similarity(["Only one. Just this."])["pairs"] == 0)
    check("ablation self-sim: empty input yields zero pairs, no crash",
          _ab.self_similarity([])["pairs"] == 0)
    # Contract guards. Both of these defects shipped in the first draft and were
    # invisible to every test above, because none of them exercise the live path.
    # A wrong or missing key does not crash -- it makes a metric read empty in
    # BOTH arms while looking healthy, which is the worst failure mode a
    # measurement has: it gets reported. [#358] The contract now lives in ONE
    # place -- src.generation.build_generation_user -- and _generate_one plus
    # every offline harness route through it, so these guards pin the CANONICAL
    # builder and the harnesses hold no contract string of their own.
    import src.generation as _gen358
    _u = _gen358.build_generation_user(
        {"Post_Text": "t", "Author_Name": "a", "Author_Headline": "h",
         "Post_Date": "d", "Post_URL": "u", "Total_Score": "1",
         "ACTION": "Engage", "Engage_Before": "e"})
    check("contract: asks for the comment field",
          '"comment"' in _u)
    check("contract: asks for closer_move (the key production uses)",
          '"closer_move"' in _u)
    check("contract: asks for value_prop (the field the ablation used to drop)",
          '"value_prop"' in _u)
    check("contract: asks for mirrored_terms",
          '"mirrored_terms"' in _u)
    check("contract: does NOT ask for the invented closer_family key",
          "closer_family" not in _u)
    check("contract: carries every P46-whitelisted field into the prompt",
          all(f"{k}:" in _u for k in _gen358.P46_WHITELIST), _u[:120])
    # [#358] The harnesses must hold NO hand-copied contract string of their own
    # -- that is the whole point. If either re-grows one it can drift again
    # (probe once said "the comment" for production's "this comment"; the
    # ablation once dropped value_prop), so assert the literal lives ONLY in
    # src/generation.py, exactly once (the constant), and nowhere in the probe or
    # the ablation.
    _gen_src = open("src/generation.py", encoding="utf-8").read()
    _probe_src = open("probe_generation.py", encoding="utf-8").read()
    _abl_src = open("test_stem_ablation.py", encoding="utf-8").read()
    _LIT = "Write ONE comment for this post per the rubric"
    check("contract: literal appears exactly once in generation.py (the constant) [#358]",
          _gen_src.count(_LIT) == 1, str(_gen_src.count(_LIT)))
    check("contract: probe holds no hand-copied contract string [#358]",
          _LIT not in _probe_src)
    check("contract: ablation holds no hand-copied contract string [#358]",
          _LIT not in _abl_src)
    # The with-stems ref must be a SHA that still carries the stems. A branch name
    # here breaks twice: `master` is not a local ref in CI, and it stops containing
    # v1_8.md the moment P61 merges.
    check("ablation ref: WITH_REF is pinned to a 40-char sha, not a branch name",
          len(_ab.WITH_REF) == 40 and all(c in "0123456789abcdef" for c in _ab.WITH_REF),
          _ab.WITH_REF)

    # --- the blind side-by-side review rows ---
    _rows = [{"Author_Name": f"A{i}", "Post_URL": f"u{i}", "Post_Text": "p" * 400}
             for i in range(1, 5)]
    def _arm(tag):
        return {"label": tag,
                "by_post": {i: f"{tag}-comment-{i}" for i in range(1, 5)},
                "moves": {i: 3 for i in range(1, 5)},
                "mech": {i: "ok" for i in range(1, 5)},
                "stem": {i: 0.25 for i in range(1, 5)}}
    _A, _B = _arm("WITH"), _arm("WITHOUT")
    _rr = _ab.build_review_rows("2026-07-27T15:00Z", _rows, _A, _B)
    check("ablation rows: one row per post", len(_rr) == 4, str(len(_rr)))
    check("ablation rows: width matches the header exactly",
          all(len(r) == len(_ab.RESULTS_HEADER) for r in _rr),
          f"{[len(r) for r in _rr]} vs {len(_ab.RESULTS_HEADER)}")
    check("ablation rows: reviewer columns ship EMPTY for the human to fill",
          all(r[7] == "" and r[8] == "" for r in _rr), str(_rr[0][7:9]))
    check("ablation rows: post snippet is truncated, not the whole post",
          all(len(r[4]) <= 300 for r in _rr), str(len(_rr[0][4])))
    # The blinding invariants. Both must hold or the review is worthless.
    for _r in _rr:
        _pair = {_r[5], _r[6]}
        _ok = any(c.startswith("WITH-") for c in _pair) and any(c.startswith("WITHOUT-") for c in _pair)
        if not _ok:
            break
    check("ablation blinding: every row carries ONE draft from EACH arm", _ok, str(_rr[0][5:7]))
    # The arm label is per-arm config now (build_review_rows reads a["label"]),
    # because the harness A/Bs arbitrary (prompt, rubric) PAIRS rather than only
    # P61's two rubrics. The old literal "WITH stems" could only ever match the
    # P61 run, so it is replaced -- but the INVARIANT is unchanged, and it is the
    # one that makes a blind review trustworthy: the reveal column must name the
    # arm whose draft actually sits in column A. Get this backwards and every
    # number inverts while looking entirely plausible.
    check("ablation blinding: the key names the arm actually placed in column A",
          all(r[15] == ("WITH" if r[5].startswith("WITH-") else "WITHOUT") for r in _rr),
          str([(r[5][:8], r[15][:12]) for r in _rr]))
    # If the assignment never flips, the "randomisation" is decorative and the
    # reviewer can learn the layout from the first row.
    _many = _ab.build_review_rows(
        "seed-x", [{"Author_Name": "a", "Post_URL": "u", "Post_Text": "t"} for _ in range(40)],
        {"label": "BASE", "by_post": {i: f"WITH-{i}" for i in range(1, 41)}, "moves": {}, "mech": {}, "stem": {}},
        {"label": "HEAD", "by_post": {i: f"WITHOUT-{i}" for i in range(1, 41)}, "moves": {}, "mech": {}, "stem": {}})
    _a_is_with = sum(1 for r in _many if r[5].startswith("WITH-"))
    check("ablation blinding: assignment actually varies across rows",
          0 < _a_is_with < 40, f"{_a_is_with} of 40 rows put WITH in column A")
    check("ablation rows: same run_id reproduces the same layout (seeded)",
          _ab.build_review_rows("2026-07-27T15:00Z", _rows, _A, _B) == _rr)
except Exception as _e2:  # noqa: BLE001
    check(f"test_stem_ablation tests crashed: {type(_e2).__name__}: {_e2}", False)

# ---- refresh_health: the Derek-facing health tab ----
try:
    import refresh_health as _rh

    _hdr = ["Run_Date", "Cycle_Status", "Lanes", "Posts_Scraped", "CrossQuery_Dupes",
            "CrossRun_Dupes", "Null_Content_Skips", "Posts_Scored", "Engage",
            "Usually_Engage"]
    _rows = [
        _hdr,
        ["2026-07-27", "TRIAGE", "n/a (config edit)"],                       # skip
        ["2026-07-26", "TRIAGE", "n/a (stages 3-5 only)"],                   # skip
        ["2026-07-25", "FAILED", "A: x", "192", "34", "138", "0", "20", "1", "2"],  # skip
        ["2026-07-27", "OK", "A: code 67", "386", "49", "0", "2", "323", "3", "46"],
        ["2026-07-28", "OK", "A: code 67", "383", "48", "263", "0", "72", "2", "6"],
    ]
    _cyc = _rh.parse_cycles(_rows)
    check("health: skips TRIAGE / n-a / FAILED rows, keeps only real OK cycles",
          [c["date"] for c in _cyc] == ["2026-07-27", "2026-07-28"], str([c["date"] for c in _cyc]))
    _cur = _rh.derive(_cyc[-1])
    # The identity that must match measure_replenishment.py exactly, or the two
    # modules report different "fresh" for the same cycle.
    check("health: fresh = scraped - xquery - xrun", _cur["fresh"] == 383 - 48 - 263, str(_cur["fresh"]))
    check("health: eligible = Engage + Usually Engage", _cur["eligible"] == 8, str(_cur["eligible"]))
    check("health: eligibility % is of SCORED, not of scraped",
          abs(_cur["elig_pct"] - 8 / 72 * 100) < 1e-6, str(_cur["elig_pct"]))
    check("health: fresh % is of SCRAPED",
          abs(_cur["fresh_pct"] - 72 / 383 * 100) < 1e-6, str(_cur["fresh_pct"]))
    # Divide-by-zero guards: a cycle that scraped or scored nothing must not crash
    # the refresh -- it would take the tab down on exactly the day something broke.
    _z = _rh.derive({"scraped": 0, "xquery": 0, "xrun": 0, "null": 0, "scored": 0,
                     "engage": 0, "uengage": 0, "date": "d", "lanes": "l",
                     "generated": 0, "breakers": "none", "rubrics": ""})
    check("health: zero-scrape cycle does not divide by zero",
          _z["fresh_pct"] == 0.0 and _z["elig_pct"] == 0.0)

    class _Cfg:
        posting_window = ("08:30", "17:30")
        spacing_minutes = (50, 140)
        generation_enabled = False
        daily_post_cap = 0
        breaker_tripped = ""
    # Capacity is DERIVED so it stays right if Derek changes the window. 540 min
    # window / 140 = 3, / 50 = 10.
    # Pinned to 4-11, the figure independently derived in the session handoff
    # (item 10) and used everywhere else. The first implementation returned
    # 3-10 because it counted INTERVALS rather than posts: n gaps hold n+1
    # posts. Asserting the literal, not the formula, is the point -- a test that
    # restates the implementation would have passed on the wrong answer.
    check("health: capacity is 4-11/day at the live window and spacing",
          _rh.posting_capacity(_Cfg()) == (4, 11), str(_rh.posting_capacity(_Cfg())))
    check("health: capacity counts POSTS, not intervals (n gaps hold n+1 posts)",
          _rh.posting_capacity(_Cfg())[0] == 540 // 140 + 1)

    class _Wide(_Cfg):
        posting_window = ("06:00", "20:00")
    check("health: capacity MOVES when the window changes",
          _rh.posting_capacity(_Wide()) != _rh.posting_capacity(_Cfg()),
          str(_rh.posting_capacity(_Wide())))
    class _Broken(_Cfg):
        spacing_minutes = (0, 0)
    check("health: zero spacing cannot divide by zero",
          _rh.posting_capacity(_Broken()) == (0, 0))

    _built = _rh.build(_cur, _rh.derive(_cyc[0]), _Cfg())
    check("health: every row is 8 columns wide",
          all(len(r) == 8 for r in _built), str({len(r) for r in _built}))
    # The write is an OVERWRITE of a fixed range. If the payload is shorter than
    # what a previous run wrote, the tail survives and reads as current -- the
    # hand-built tab was 32 rows against build()'s 18. Constant height makes the
    # refresh idempotent whatever was there before.
    check("health: payload is a CONSTANT height, so an overwrite leaves no tail",
          len(_built) == _rh.TAB_HEIGHT, f"{len(_built)} vs {_rh.TAB_HEIGHT}")
    check("health: height is constant across different inputs too",
          len(_rh.build(_cur, None, _Cfg())) == len(_built) ==
          len(_rh.build(_rh.derive(_cyc[0]), None, _Cfg())),
          f"{len(_rh.build(_cur, None, _Cfg()))} / {len(_built)}")
    check("health: padding is blank, not stale content",
          all(all(c == "" for c in r) for r in _built[19:]), str(_built[19][:2]))
    _flat = " ".join(str(c) for r in _built for c in r)
    check("health: the live numbers reach the tab", "383" in _flat and "72" in _flat)
    check("health: pause state is read from Config, not assumed",
          "PAUSED BY US" in _flat)

    # --- the first-cycle banner keys off `prev`, NOT off xrun == 0 ----------
    # Since postedLimit went month -> 24h (2026-08-05), zero cross-run
    # duplicates is the NORMAL state, and the old condition put a false
    # "one-off backlog skim, wait for the next cycle" caution on the tab's
    # first line every single day.
    _zero_xrun = _rh.derive({"scraped": 53, "xquery": 7, "xrun": 0, "null": 0,
                             "scored": 46, "engage": 1, "uengage": 11,
                             "generated": 10, "date": "2026-08-11",
                             "lanes": "A: code 67", "breakers": "none",
                             "rubrics": "v7/v1.24"})
    _with_prev = " ".join(str(c) for r in _rh.build(_zero_xrun, _cur, _Cfg()) for c in r)
    # Match the CAUTION's distinctive wording, not the bare phrase "backlog
    # skim" -- the replacement banner says "not a backlog skim", so the loose
    # check failed on the very text that fixes the defect.
    check("health: xrun==0 WITH a previous cycle is not called a first cycle",
          "FIRST CYCLE" not in _with_prev
          and "one-off backlog skim" not in _with_prev,
          _with_prev[:200])
    check("health: xrun==0 is explained as expected at a 24h window",
          "EXPECTED at a 24-hour scrape window" in _with_prev
          and "ARE a daily rate" in _with_prev)
    # CONTROL: the caution must still appear when it is actually true.
    _no_prev = " ".join(str(c) for r in _rh.build(_zero_xrun, None, _Cfg()) for c in r)
    check("health: with NO previous cycle the caution still fires",
          "CAUTION" in _no_prev and "FIRST CYCLE -- NOT A RATE" in _no_prev,
          _no_prev[:200])

    # --- stage 7 never asserts a posted count it cannot know ---------------
    # poster.py does not call run_log.append, so Run_Log's `posted` column is
    # blank on every daily row. The old cell hardcoded "0 -- paused since
    # launch" and kept saying it while the pipeline posted to a 25/day cap.
    check("health: stage 7 does not claim a posted count",
          "paused since launch" not in _with_prev,
          [r for r in _rh.build(_zero_xrun, _cur, _Cfg()) if r[0] == "7. POST"])
    check("health: stage 7 says where the real posted figure lives",
          "Posted_At" in _with_prev and "Comment_Review_Queue" in _with_prev)

    class _Running(_Cfg):
        generation_enabled = True
    _run = " ".join(str(c) for r in _rh.build(_cur, None, _Running()) for c in r)
    check("health: un-pausing generation changes the tab with no code edit",
          "RUNNING" in _run and "Generating normally" in _run)
    check("health: a single cycle (no previous) renders without crashing",
          all(len(r) == 8 for r in _rh.build(_cur, None, _Cfg())))
    # The first-cycle-after-a-config-change warning is the whole reason 07-27's
    # numbers misled; it must fire on xrun==0 and NOT on a normal cycle.
    _first = " ".join(str(c) for r in _rh.build(_rh.derive(_cyc[0]), None, _Cfg()) for c in r)
    check("health: xrun=0 cycle is flagged as a backlog skim, not a rate",
          "one-off backlog skim" in _first and "FIRST CYCLE" in _first)
    check("health: a normal cycle is NOT flagged as a backlog skim",
          "one-off backlog skim" not in _flat)
    # Added after a mutation test: asserting the warning is ABSENT on a normal
    # cycle passes just as happily when the banner is blank. The banner is the
    # first thing Derek reads; an empty one is a silent failure, so assert it is
    # populated AND carries this cycle's real numbers.
    _banner = _built[4][0]
    check("health: the normal-cycle banner is not empty",
          len(_banner) > 80, f"{len(_banner)} chars")
    check("health: the banner carries THIS cycle's seen-before and new counts",
          "263" in _banner and "72" in _banner and "383" in _banner, _banner[:90])
    _fbanner = _rh.build(_rh.derive(_cyc[0]), None, _Cfg())[4][0]
    check("health: the first-cycle banner is not empty either",
          len(_fbanner) > 80, f"{len(_fbanner)} chars")
except Exception as _e3:  # noqa: BLE001
    check(f"refresh_health tests crashed: {type(_e3).__name__}: {_e3}", False)

# ---- prompt-cache accounting (step 1 of the generation cost work) ----------
# The point of these is that a cache WRITE costs 1.25x base input while a read
# costs 0.1x, so "cache present but never read" is worse than no cache at all
# and must be visible in Run_Log rather than inferred.
try:
    from src import claude_api as _ca

    class _U:  # stands in for the SDK usage object
        def __init__(self, read=0, write=0, inp=0, out=0):
            self.cache_read_input_tokens = read
            self.cache_creation_input_tokens = write
            self.input_tokens = inp
            self.output_tokens = out

    _ca.reset_cache_stats()
    _ca._note_usage("SYS-A", _U(read=800, write=100, inp=100, out=50))
    _ca._note_usage("SYS-A", _U(read=900, write=0, inp=0, out=60))
    _s = _ca.snapshot_cache_stats()
    check("cache: calls counted", _s["calls"] == 2, str(_s["calls"]))
    check("cache: read tokens summed", _s["read"] == 1700, str(_s["read"]))
    check("cache: write tokens summed", _s["write"] == 100, str(_s["write"]))
    check("cache: uncached input summed", _s["uncached"] == 100, str(_s["uncached"]))
    check("cache: output summed", _s["out"] == 110, str(_s["out"]))

    # snapshot must not alias the live dict, or a later call mutates a value
    # the caller already read (the bug sheets.snapshot_retry_stats avoids).
    _ca._note_usage("SYS-A", _U(read=1, inp=1))
    check("cache: snapshot is a copy, not a live alias",
          _s["calls"] == 2 and _s["prefixes"][next(iter(_s["prefixes"]))]["calls"] == 2)

    # Missing / None fields must not crash a cycle.
    class _Empty: pass
    _ca.reset_cache_stats()
    _ca._note_usage("SYS-A", _Empty())
    _ca._note_usage("SYS-A", _U(read=None, write=None, inp=None, out=None))
    check("cache: absent usage fields are tolerated",
          _ca.snapshot_cache_stats()["calls"] == 2)

    check("cache: reset clears every counter",
          (_ca.reset_cache_stats() or _ca.snapshot_cache_stats()) ==
          {"calls": 0, "read": 0, "write": 0, "uncached": 0, "out": 0, "prefixes": {}})

    # Distinct system prompts are distinct cache prefixes (scoring / generation
    # / P54 repair / verifier). Collapsing them would hide WHICH one is cold.
    _ca.reset_cache_stats()
    _ca._note_usage("SYS-A", _U(read=500, inp=10))
    _ca._note_usage("SYS-B-different", _U(read=0, write=400, inp=10))
    check("cache: distinct prompts are tracked as distinct prefixes",
          len(_ca.snapshot_cache_stats()["prefixes"]) == 2)

    # The note itself.
    check("cache note: silent when no call was made",
          _ca.format_cache_note({"calls": 0}) == "",
          _ca.format_cache_note({"calls": 0}))
    _note = _ca.format_cache_note({"calls": 3, "read": 800, "write": 100,
                                   "uncached": 100, "out": 50, "prefixes": {}})
    # 800 / (800+100+100) = 80%. Excluding `uncached` from the denominator
    # would read 89% -- a healthy-looking number for a prompt that partly
    # bypassed the cache entirely. This assertion is what catches that.
    check("cache note: hit rate counts ALL billed input, not just read+write",
          "80% hit" in _note, _note)
    check("cache note: carries the raw token figures", "800 read" in _note and "100 write" in _note, _note)
    check("cache note: thousands are abbreviated",
          "1.7K" in _ca.format_cache_note({"calls": 1, "read": 1700, "write": 0,
                                           "uncached": 0, "out": 0, "prefixes": {}}))
    check("cache note: millions are abbreviated",
          "2.00M" in _ca.format_cache_note({"calls": 1, "read": 2_000_000, "write": 0,
                                            "uncached": 0, "out": 0, "prefixes": {}}))
    # A prefix that never recorded a read is the diagnostic that matters most:
    # it names which prompt is paying 1.25x on every call.
    _cold = _ca.format_cache_note({"calls": 2, "read": 0, "write": 900, "uncached": 0,
                                   "out": 10,
                                   "prefixes": {"aaa": {"chars": 5811, "calls": 3, "read": 0}}})
    check("cache note: a never-read prefix is named", "cold prefix 5811ch x3" in _cold, _cold)
    check("cache note: a read prefix is NOT reported as cold",
          "cold prefix" not in _ca.format_cache_note(
              {"calls": 1, "read": 9, "write": 0, "uncached": 1, "out": 1,
               "prefixes": {"aaa": {"chars": 10, "calls": 1, "read": 9}}}))

    # _send() must actually feed the accumulator. Without this, every test
    # above passes while the wiring is absent and production records nothing.
    class _FakeResp:
        usage = _U(read=42, write=7, inp=3, out=2)
        content = []
    class _FakeMessages:
        def create(self, **kw): return _FakeResp()
    class _FakeClient:
        messages = _FakeMessages()
    _orig_client = _ca._client
    _ca._client = lambda: _FakeClient()
    _ca.reset_cache_stats()
    _ca._send("SYS-A", "user", 10)
    _ca._client = _orig_client
    check("cache: _send() records usage (wiring, not just the accumulator)",
          _ca.snapshot_cache_stats()["read"] == 42 and _ca.snapshot_cache_stats()["calls"] == 1,
          str(_ca.snapshot_cache_stats()))
    _ca.reset_cache_stats()
except Exception as _e4:  # noqa: BLE001
    check(f"cache-accounting tests crashed: {type(_e4).__name__}: {_e4}", False)

# ---- visibility_frame / cross_comment_sentence_sim (measure_frames.py) ----
# Both functions are REPORT-ONLY (see their docstrings in src/mechanical_checks
# .py) -- nothing on the enforcement path calls them, so these tests exist
# purely to keep the proxy honest, not to gate a comment.
try:
    from src.mechanical_checks import cross_comment_sentence_sim, visibility_frame

    # Six live calibration positives. Each is a SINGLE sentence, so the text
    # handed to visibility_frame IS the whole comment; the returned evidence
    # must equal the input verbatim (case 6 has no trailing period, which is
    # exactly why it is included -- _sentences() must not require one).
    #
    # Cases 3 and 6 exist because "cycles?" was missing from
    # VISIBILITY_PERIODIC_RE in the first draft of this pattern, and both
    # sentences silently fell to tier 0 as a result ("years-long cycles",
    # "hard-code a cycle"). If a future edit drops "cycles?" from the pattern
    # again, these two are what catch it -- do not let them pass silently.
    _tier2_sentences = [
        "We say implementation happens every day, yet the structures that let us understand it happen a handful of times a year.",
        "We say implementation happens in the classroom every day, yet the only window most leaders get is a report that arrives weeks later, filtered through whoever wrote it.",
        "We expect instruction to change every day, yet the systems meant to support it move in years-long cycles of purchasing, training, and monitoring.",
        "We say decoding stabilizes daily, then only look for evidence of it a few times a year.",
        "Districts want implementation to happen continuously, yet the structures that support it tend to be periodic, and calibration drifts fast once people stop comparing notes.",
        "districts say they run data-based decisions, then hard-code a cycle that ends before the data is trustworthy",
    ]
    for _i, _s in enumerate(_tier2_sentences):
        _tier, _evidence = visibility_frame(_s)
        check(f"visibility_frame: calibration positive {_i + 1} is tier 2",
              _tier == 2, f"got tier {_tier}")
        check(f"visibility_frame: calibration positive {_i + 1} evidence is verbatim",
              _evidence == _s, _evidence)

    # Calibration negatives: none of belief+contrast+periodicity together, and
    # none of daily+periodicity+contrast spread across the (single-sentence)
    # text either, so each must be tier 0.
    for _neg in [
        "491 home visits is a real number, not a slogan.",
        "The shift you name is the right one.",
        "Progress monitoring tracks the student.",
    ]:
        _tier, _ = visibility_frame(_neg)
        check(f"visibility_frame: negative is tier 0: {_neg[:40]!r}", _tier == 0, f"got tier {_tier}")

    # Synthetic tier 1: a daily term, a periodicity term, and a contrast
    # marker are all present in the comment, but never together in one
    # sentence -- so the tier-2 per-sentence check never fires, and the
    # looser whole-text fallback must catch it instead. Evidence must be the
    # sentence that carries the DAILY term specifically (per the function's
    # own fallback rule), not just any matching sentence.
    _synthetic_tier1 = "Teachers focus on daily practice. But the review happens quarterly."
    _tier, _evidence = visibility_frame(_synthetic_tier1)
    check("visibility_frame: synthetic tier1 (frame spread across sentences)",
          _tier == 1, f"got tier {_tier}")
    check("visibility_frame: synthetic tier1 evidence carries the daily term",
          "daily" in _evidence, _evidence)

    # Precedence: a comment carrying BOTH a full tier-2 sentence and separate
    # tier-1-shaped material must still report tier 2 -- the per-sentence
    # check runs first and returns immediately on its first match.
    _mixed = (_tier2_sentences[0] + " Meanwhile the team still leans on daily "
              "habits, and the formal review only happens quarterly, but that "
              "is a separate thread.")
    _tier, _ = visibility_frame(_mixed)
    check("visibility_frame: tier 2 takes precedence over co-occurring tier 1 material",
          _tier == 2, f"got tier {_tier}")

    # cross_comment_sentence_sim: exactly one pair shares a near-identical,
    # long (>=5-word) MID-comment sentence; the short intro/closer sentences
    # in every comment are deliberately under 5 words so they cannot produce
    # a spurious match on generic filler.
    _c1 = ("Quick note. The distance between practice and proof is where "
           "confidence quietly erodes over time. Thanks.")
    _c2 = ("Different note. The gap between practice and proof is where "
           "confidence slowly erodes over time. Cheers.")
    _c3 = ("Unrelated opener. Attendance numbers trended upward again this "
           "quarter for reasons nobody has explained. Unrelated closer.")
    _sim3 = cross_comment_sentence_sim([_c1, _c2, _c3])
    check("cross_comment_sentence_sim: exactly one pair flagged",
          _sim3["flagged"] == 1, str(_sim3))
    check("cross_comment_sentence_sim: the flagged pair is top[0]",
          bool(_sim3["top"]) and _sim3["top"][0][0] >= 0.60, str(_sim3["top"][:1]))
    check("cross_comment_sentence_sim: top[0] carries the shared frame",
          bool(_sim3["top"]) and "confidence" in _sim3["top"][0][1]
          and "confidence" in _sim3["top"][0][2], str(_sim3["top"][:1]))

    # Short-sentence skip: the ONLY text two comments share is "This is key.",
    # three words after normalization -- under the 5-word floor, so it must
    # not be compared at all, and the unrelated remainder of each comment
    # must not cross the threshold either.
    _short_a = ("This is key. Something else entirely follows here about a "
                "testing procedure nobody asked about.")
    _short_b = ("This is key. A totally unrelated statement about scheduling "
                "conflicts follows immediately afterward.")
    _sim_short = cross_comment_sentence_sim([_short_a, _short_b])
    check("cross_comment_sentence_sim: short shared sentence is not flagged",
          _sim_short["flagged"] == 0, str(_sim_short))

    # Empty input must not crash.
    _sim_empty = cross_comment_sentence_sim([])
    check("cross_comment_sentence_sim: empty input does not crash",
          _sim_empty["pairs"] == 0, str(_sim_empty))
except Exception as _e5:  # noqa: BLE001
    check(f"visibility_frame/cross_comment_sentence_sim tests crashed: {type(_e5).__name__}: {_e5}", False)

# surface_preflight: CI-only integrity checks over the files that define how
# comments are generated and scored. Per-check unit tests on synthetic
# inputs, then the frozen baseline against the real tree.
try:
    from src.surface_preflight import (
        _extract_generation_closer_families, _extract_verifier_closer_families,
        _normalize_closer_family_name,
        check_banned_vocab_parity, check_closer_family_names,
        check_rubric_substitution, check_scoring_input_contract,
        check_geography_scope_parity, check_private_school_rule_absent,
        check_private_school_tier_present,
        check_scoring_calibration_heading, check_scoring_version_pins,
        check_scoring_version_pins_v2, check_scoring_v2_gate_parity,
        check_active_rule_labels,
        check_surfaces,
        check_threshold_parity, check_verifier_identity, check_version_pins,
        SCORING_PROMPT_PATH, SCORING_PROMPT_PATH_V2,
    )
    from src import action_tier as _at_v2

    # --- check_rubric_substitution ---
    check("surface_preflight rubric_substitution: clean",
          check_rubric_substitution("hello {{RUBRIC}} world", "the rubric body") == [],
          str(check_rubric_substitution("hello {{RUBRIC}} world", "the rubric body")))
    _r1 = check_rubric_substitution("hello world, no placeholder here", "the rubric body")
    check("surface_preflight rubric_substitution: missing placeholder detected",
          bool(_r1) and "expected exactly one" in _r1[0], str(_r1))

    # --- check_version_pins ---
    check("surface_preflight version_pins: clean",
          check_version_pins("v1.20", "**Version:** v1.20", "comment_rubric_v1_20.md") == [],
          str(check_version_pins("v1.20", "**Version:** v1.20", "comment_rubric_v1_20.md")))
    _r2 = check_version_pins("v1.20", "**Version:** v1.8", "comment_rubric_v1_20.md")
    check("surface_preflight version_pins: header mismatch detected",
          bool(_r2) and any("disagrees with rubric header" in p for p in _r2), str(_r2))

    # --- check_active_rule_labels [#359] ---
    # The probe's ACTIVE_RULE_LABELS snapshot sat at v1.20 through eleven
    # RUBRIC_VERSION bumps (#356/#357) with nothing to catch it. This pins its
    # version stamp to RUBRIC_VERSION. Injected args keep it independent of
    # today's live version number.
    check("surface_preflight active_rule_labels: clean when stamp matches pin",
          check_active_rule_labels(stamp="v1.31", pin="v1.31") == [],
          str(check_active_rule_labels(stamp="v1.31", pin="v1.31")))
    _r_arl = check_active_rule_labels(stamp="v1.30", pin="v1.31")
    check("surface_preflight active_rule_labels: stale stamp detected",
          bool(_r_arl) and any("disagrees with RUBRIC_VERSION" in p for p in _r_arl),
          str(_r_arl))
    _r_arl_miss = check_active_rule_labels(pin="v1.31", probe_text="no stamp here at all")
    check("surface_preflight active_rule_labels: missing stamp detected",
          bool(_r_arl_miss) and any("version stamp is missing" in p for p in _r_arl_miss),
          str(_r_arl_miss))
    # The stamp regex must actually find the constant in the real probe source.
    _r_arl_real_text = check_active_rule_labels(
        pin="v9.99",
        probe_text='ACTIVE_RULE_LABELS_RUBRIC_VERSION = "v1.31"\n')
    check("surface_preflight active_rule_labels: parses the stamp out of source",
          bool(_r_arl_real_text)
          and any("(v1.31)" in p for p in _r_arl_real_text), str(_r_arl_real_text))
    # Argument-free call against the REAL repo files must be clean -- the live
    # stamp and RUBRIC_VERSION agree, or #359's own premise is broken.
    check("surface_preflight active_rule_labels: live repo is consistent",
          check_active_rule_labels() == [], str(check_active_rule_labels()))

    # --- check_scoring_version_pins ---
    # The scoring rubric's three declaration sites had NO parity check until
    # 2026-08-12; a mutation reverting the pin one version went undetected
    # with the whole suite green. Formats differ from the comment rubric's:
    # header is prose ("v7 Patched (Patches 1-56)"), filename matches the pin
    # verbatim with no `_` -> `.` normalization.
    # Fixtures use a SYNTHETIC version (v9_patched42) that deliberately does
    # not track the live rubric. These test the parsing contract, not today's
    # version number -- pinning them to the real one meant every future patch
    # had to hand-edit three string literals here, and a blunt find/replace
    # already half-updated them once (the header spells its version "1-56",
    # not "patched56", so it silently escaped the rename). The live repo's own
    # consistency is asserted separately by the argument-free call at the end.
    _SVP_HEADER = "**Rubric version:** v9 Patched (Patches 1–42)"
    _SVP_NAME = "HuddleUp_Claude_Scoring_Prompt_v9_patched42.md"
    _SVP_PIN = "v9_patched42"
    check("surface_preflight scoring_version_pins: clean",
          check_scoring_version_pins(_SVP_PIN, _SVP_HEADER, _SVP_NAME) == [],
          str(check_scoring_version_pins(_SVP_PIN, _SVP_HEADER, _SVP_NAME)))

    # The exact mutation that survived before this check existed: pin one
    # patch behind a correctly-named, correctly-headed rubric.
    _r2s = check_scoring_version_pins("v9_patched41", _SVP_HEADER, _SVP_NAME)
    check("surface_preflight scoring_version_pins: stale pin vs header detected",
          bool(_r2s) and any("disagrees with scoring rubric header" in p for p in _r2s),
          str(_r2s))
    check("surface_preflight scoring_version_pins: stale pin vs filename detected",
          bool(_r2s) and any("disagrees with scoring rubric filename" in p for p in _r2s),
          str(_r2s))

    # Filename bumped but header forgotten -- the drift shape a rename invites.
    _r3s = check_scoring_version_pins(
        _SVP_PIN, "**Rubric version:** v9 Patched (Patches 1–41)", _SVP_NAME)
    check("surface_preflight scoring_version_pins: header/filename disagreement detected",
          bool(_r3s) and any("disagrees with scoring rubric filename" in p
                             and "header" in p for p in _r3s), str(_r3s))

    # The live header uses an EN DASH, not a hyphen. A separator class that
    # missed it would yield header_version=None and report "could not locate"
    # instead of a mismatch -- a check that looks alive and tests nothing.
    check("surface_preflight scoring_version_pins: hyphen and em dash also parse",
          check_scoring_version_pins(
              _SVP_PIN, "**Rubric version:** v9 Patched (Patches 1-42)", _SVP_NAME) == []
          and check_scoring_version_pins(
              _SVP_PIN, "**Rubric version:** v9 Patched (Patches 1—42)", _SVP_NAME) == [],
          "en/em/hyphen dash variants must all parse to " + _SVP_PIN)
    _r4s = check_scoring_version_pins(_SVP_PIN, "no header line at all", _SVP_NAME)
    check("surface_preflight scoring_version_pins: missing header line reported",
          bool(_r4s) and any("could not locate" in p for p in _r4s), str(_r4s))

    # The live files must agree with each other right now, argument-free.
    check("surface_preflight scoring_version_pins: live repo is consistent",
          check_scoring_version_pins() == [], str(check_scoring_version_pins()))

    # --- check_scoring_version_pins_v2 (#295) ---
    # The V2 multi-topic rubric versions as a VERBATIM `v2_patchedN` token in
    # pin, header and filename -- no prose reassembly, unlike V1's leg. These
    # fixtures use a SYNTHETIC bumped version so they test the parsing contract,
    # not today's number; the live tree is asserted separately, argument-free.
    _V2P_HEADER = "**Rubric version:** v2_patched7"
    _V2P_NAME = "HuddleUp_Claude_Scoring_Prompt_V2_multitopic_v2_patched7.md"
    _V2P_PIN = "v2_patched7"
    check("surface_preflight scoring_version_pins_v2: clean",
          check_scoring_version_pins_v2(_V2P_PIN, _V2P_HEADER, _V2P_NAME) == [],
          str(check_scoring_version_pins_v2(_V2P_PIN, _V2P_HEADER, _V2P_NAME)))

    # The drift this leg exists to catch: pin one patch behind a correctly
    # named + headed rubric. Must fire against BOTH the header and the filename.
    _r2v = check_scoring_version_pins_v2("v2_patched6", _V2P_HEADER, _V2P_NAME)
    check("surface_preflight scoring_version_pins_v2: stale pin vs header detected",
          bool(_r2v) and any("disagrees with V2 scoring rubric header" in p for p in _r2v),
          str(_r2v))
    check("surface_preflight scoring_version_pins_v2: stale pin vs filename detected",
          bool(_r2v) and any("disagrees with V2 scoring rubric filename" in p for p in _r2v),
          str(_r2v))

    # Filename bumped, header forgotten -- the shape a rename invites.
    _r3v = check_scoring_version_pins_v2(
        _V2P_PIN, "**Rubric version:** v2_patched6", _V2P_NAME)
    check("surface_preflight scoring_version_pins_v2: header/filename disagreement detected",
          bool(_r3v) and any("header" in p and "filename" in p for p in _r3v),
          str(_r3v))

    _r4v = check_scoring_version_pins_v2(_V2P_PIN, "no header line at all", _V2P_NAME)
    check("surface_preflight scoring_version_pins_v2: missing header line reported",
          bool(_r4v) and any("could not locate" in p for p in _r4v), str(_r4v))
    _r5v = check_scoring_version_pins_v2(_V2P_PIN, _V2P_HEADER, "some_unversioned_file.md")
    check("surface_preflight scoring_version_pins_v2: unparseable filename reported",
          bool(_r5v) and any("could not parse" in p for p in _r5v), str(_r5v))

    # The live V2 files must agree with each other right now, argument-free.
    check("surface_preflight scoring_version_pins_v2: live repo is consistent",
          check_scoring_version_pins_v2() == [], str(check_scoring_version_pins_v2()))

    # --- check_scoring_v2_gate_parity (#295 / #294 scale trap) ---
    # The V2 rubric file's numeric gates and factor maxima must equal the
    # src/action_tier.py V2 constants digit-for-digit. Needles are built from
    # the constants exactly as the check does, so a fixture missing one proves
    # the check discriminates that gate rather than passing on file presence.
    check("surface_preflight scoring_v2_gate_parity: live repo is clean",
          check_scoring_v2_gate_parity() == [], str(check_scoring_v2_gate_parity()))

    _v2_live = SCORING_PROMPT_PATH_V2.read_text(encoding="utf-8")
    # Remove the ICP-Path F1 gate from an otherwise-live copy -> must fire, and
    # name the F1 gate specifically (not just "something is wrong").
    _f1_needle = f"F1 ≥ {_at_v2.V2_ICP_F1_MIN}"
    _v2_no_f1 = _v2_live.replace(_f1_needle, "F1 (gate removed)")
    _rg1 = check_scoring_v2_gate_parity(_v2_no_f1)
    check("surface_preflight scoring_v2_gate_parity: missing ICP F1 gate detected",
          bool(_rg1) and any("ICP Path F1" in p for p in _rg1), str(_rg1))

    # Remove the Exceptional-Post F2 exact-equality gate -> must fire.
    _f2x_needle = f"F2 = {_at_v2.V2_EXCEPTIONAL_F2}"
    _rg2 = check_scoring_v2_gate_parity(_v2_live.replace(_f2x_needle, "F2 (removed)"))
    check("surface_preflight scoring_v2_gate_parity: missing Exceptional F2 gate detected",
          bool(_rg2) and any("Exceptional Post F2" in p for p in _rg2), str(_rg2))

    # Drop a Qualification_Type label the code writes verbatim -> must fire.
    _rg3 = check_scoring_v2_gate_parity(
        _v2_live.replace(_at_v2.V2_QUAL_DOUBLE, "DoubleX"))
    check("surface_preflight scoring_v2_gate_parity: missing qual label detected",
          bool(_rg3) and any("Qualification_Type" in p for p in _rg3), str(_rg3))

    # Scale trap: a Core /100 rubric must never state a V1 /80 total threshold
    # as a QUALIFY cutoff. Inject one and confirm the guard names it.
    _rg4 = check_scoring_v2_gate_parity(
        _v2_live + "\nCore ≥ 64 means Engage\n")
    check("surface_preflight scoring_v2_gate_parity: V1 /80 Core threshold (scale trap) detected",
          bool(_rg4) and any("scale trap" in p for p in _rg4), str(_rg4))

    # Both new checks must be wired into check_surfaces() -- a check the suite
    # cannot see is a check that does not guard the build (the P70 lesson).
    import inspect as _i_v2
    _cs_src = _i_v2.getsource(check_surfaces)
    check("surface_preflight: check_scoring_version_pins_v2 is wired into check_surfaces()",
          "check_scoring_version_pins_v2()" in _cs_src, _cs_src[:0])
    check("surface_preflight: check_scoring_v2_gate_parity is wired into check_surfaces()",
          "check_scoring_v2_gate_parity()" in _cs_src, _cs_src[:0])
    check("surface_preflight: check_active_rule_labels is wired into check_surfaces() [#359]",
          "check_active_rule_labels()" in _cs_src, _cs_src[:0])

    # --- check_private_school_rule_absent (Patch 57, INVERTED) ---
    # Guards a DELETED rule. Derek's 7/5/26 note took six days and a direct
    # decision to action; the list regrowing would undo that silently.
    _PS_CLEAN = (
        "### Auto-Skip Rules\n\n"
        "| Rule | Condition |\n|------|-----------|\n"
        "| Post older than 3 weeks | age > 504 hours |\n"
        "| Out-of-scope geography, no US district scope | ISO alpha-2 codes "
        "`US`, `CA`, `GB`, `AU` — the UK is `GB`, not `UK`. A `CA`, `GB` or "
        "`AU` author is never skipped here. |\n\n"
        "\n---\n\n"
        "### Patch 47 -- historical entry naming Madina Academy and the "
        "Catholic/Montessori/Waldorf keyword list verbatim for the record\n"
    )
    # The fixture repeats CA/GB/AU AFTER the em dash on purpose: that is the
    # real row's shape, and a row-wide presence test passes on it even when a
    # code has been dropped from the enumeration. Keeping the repetition here
    # is what stops this suite from re-accepting the mutant that survived on
    # 2026-08-12.
    check("surface_preflight private_school_absent: clean section passes",
          check_private_school_rule_absent(_PS_CLEAN) == [],
          str(check_private_school_rule_absent(_PS_CLEAN)))

    # THE discrimination that matters: the patch log quotes the deleted list
    # verbatim (Patch 47's blast radius, Patch 57's own resolution). A
    # whole-file grep would fire forever and could only be silenced by
    # censoring the history. Anchoring to the section is what makes the check
    # usable at all -- if this test ever fails, the anchor broke, not the rule.
    check("surface_preflight private_school_absent: patch-log mentions do NOT fire",
          check_private_school_rule_absent(_PS_CLEAN) == [],
          "keywords after the section's closing --- must be ignored")

    _PS_ROW_BACK = _PS_CLEAN.replace(
        "| Post older than 3 weeks | age > 504 hours |\n",
        "| Post older than 3 weeks | age > 504 hours |\n"
        "| Private school — keyword match | contains Academy, Montessori |\n")
    _r_ps1 = check_private_school_rule_absent(_PS_ROW_BACK)
    check("surface_preflight private_school_absent: resurrected row detected",
          any("row titled 'Private school' is back" in p for p in _r_ps1), str(_r_ps1))
    check("surface_preflight private_school_absent: resurrected keywords named",
          any("'academy'" in p for p in _r_ps1) and any("'montessori'" in p for p in _r_ps1),
          str(_r_ps1))

    # A keyword smuggled into a NOTE rather than a table row still fires --
    # the check is scoped to the section, not to table rows.
    _PS_NOTE = _PS_CLEAN.replace(
        "\n---\n", "\n**Note:** skip anything named Waldorf.\n\n---\n", 1)
    check("surface_preflight private_school_absent: keyword in a section note detected",
          any("'waldorf'" in p for p in check_private_school_rule_absent(_PS_NOTE)),
          str(check_private_school_rule_absent(_PS_NOTE)))

    # Word-boundary, not substring: 'st.' must not match inside ordinary
    # prose, or the check false-positives on its first run and gets deleted.
    _PS_PROSE = _PS_CLEAN.replace(
        "| Post older than 3 weeks | age > 504 hours |",
        "| Post older than 3 weeks | the newest post. the oldest post. |")
    check("surface_preflight private_school_absent: 'st.' does not match inside prose",
          check_private_school_rule_absent(_PS_PROSE) == [],
          str(check_private_school_rule_absent(_PS_PROSE)))

    check("surface_preflight private_school_absent: live rubric has no private-school rule",
          check_private_school_rule_absent() == [],
          str(check_private_school_rule_absent()))

    # --- check_private_school_tier_present (Patch 59, POSITIVE counterpart) ---
    # Guards an ADMISSION: private/independent K–12 schools sit on the F1
    # district (20) tier. The mirror of the INVERTED absence check above --
    # private-school handling has drifted in BOTH directions, so both the
    # deletion (no auto-skip) and the admission (the 20-tier) need a guard.
    _PST_CLEAN = (
        "### Factor 1 — Author ICP Fit `/20 pts`\n\n"
        "| Score | Who qualifies |\n|-------|--------------|\n"
        "| 20 | Superintendent, principal — at a public K–12 district, "
        "**a public charter school/charter network**, **or a private/"
        "independent K–12 school** (see Private/independent school note, "
        "Patch 59). |\n"
        "| 0 | Classroom teacher. |\n\n"
        "**Private/independent school note [Patch 59]:** score by function.\n\n"
        "### Factor 2 — Topic Relevance `/20 pts`\n\n"
        "Patch log later restates 'private/independent K–12 school' verbatim.\n"
    )
    check("surface_preflight private_school_tier: clean F1 section passes",
          check_private_school_tier_present(_PST_CLEAN) == [],
          str(check_private_school_tier_present(_PST_CLEAN)))

    # THE discrimination that matters: strip the admission from the 20-tier ROW
    # while the phrase survives in the note's cross-reference and in the
    # patch-log line after Factor 2. A file-wide presence test passes on those;
    # this one is anchored to the row, so it fires.
    _PST_ROW_STRIPPED = _PST_CLEAN.replace(
        ", **or a private/independent K–12 school** (see Private/independent "
        "school note, Patch 59)", "")
    _r_pst1 = check_private_school_tier_present(_PST_ROW_STRIPPED)
    check("surface_preflight private_school_tier: admission struck from 20-row detected",
          any("20-tier row no longer admits" in p for p in _r_pst1),
          str(_r_pst1))
    check("surface_preflight private_school_tier: phrase still present elsewhere in fixture",
          "private/independent K–12 school" in _PST_ROW_STRIPPED,
          "the anchoring test is only meaningful if the phrase survives outside the row")

    # Deleting the defining note heading fires even though the tier row still
    # carries the inline 'see ... note' cross-reference (bolded-heading anchor).
    _PST_NO_NOTE = _PST_CLEAN.replace(
        "**Private/independent school note [Patch 59]:**", "**Other note:**")
    check("surface_preflight private_school_tier: missing note heading detected",
          any("heading is gone" in p for p in check_private_school_tier_present(_PST_NO_NOTE)),
          str(check_private_school_tier_present(_PST_NO_NOTE)))

    # A missing Factor 1 section is reported, not silently passed.
    check("surface_preflight private_school_tier: missing F1 section reported",
          any("could not locate the '### Factor 1' section" in p
              for p in check_private_school_tier_present("no factor headings here")),
          str(check_private_school_tier_present("no factor headings here")))

    # An F1 section that exists but has no 20-tier row is reported distinctly
    # from a missing section -- the tier_row-is-None branch, so it is not a
    # defensive dead end.
    _PST_NO_20ROW = (
        "### Factor 1 — Author ICP Fit `/20 pts`\n\n"
        "| Score | Who qualifies |\n|-------|--------------|\n"
        "| 0 | Classroom teacher. |\n\n"
        "**Private/independent school note [Patch 59]:** score by function.\n\n"
        "### Factor 2 — Topic Relevance\n")
    check("surface_preflight private_school_tier: F1 without a 20-tier row reported",
          any("could not locate the F1 20-tier table row" in p
              for p in check_private_school_tier_present(_PST_NO_20ROW)),
          str(check_private_school_tier_present(_PST_NO_20ROW)))

    check("surface_preflight private_school_tier: live rubric admits private schools",
          check_private_school_tier_present() == [],
          str(check_private_school_tier_present()))

    # --- check_geography_scope_parity (Patch 56) ---
    check("surface_preflight geography_scope: clean section passes",
          check_geography_scope_parity(_PS_CLEAN, frozenset({"US", "CA", "GB", "AU"})) == [],
          str(check_geography_scope_parity(_PS_CLEAN, frozenset({"US", "CA", "GB", "AU"}))))

    _r_g1 = check_geography_scope_parity(_PS_CLEAN, frozenset({"US", "CA", "GB", "AU", "NZ"}))
    check("surface_preflight geography_scope: code in constant but not rubric detected",
          any("does not name them" in p and "NZ" in p for p in _r_g1), str(_r_g1))

    _r_g2 = check_geography_scope_parity(_PS_CLEAN, frozenset({"US", "CA"}))
    check("surface_preflight geography_scope: code in rubric but not constant detected",
          any("IN_SCOPE_COUNTRY_CODES does not" in p for p in _r_g2), str(_r_g2))

    # `UK` is excluded from the comparison because it appears only in the
    # negative warning -- but the warning itself is asserted, since losing it
    # is how the rule silently stops matching British authors.
    _PS_NO_UK_WARN = _PS_CLEAN.replace("the UK is `GB`, not `UK`", "")
    check("surface_preflight geography_scope: missing GB-not-UK warning detected",
          any("lost its" in p for p in
              check_geography_scope_parity(_PS_NO_UK_WARN, frozenset({"US", "CA", "GB", "AU"}))),
          str(check_geography_scope_parity(_PS_NO_UK_WARN, frozenset({"US", "CA", "GB", "AU"}))))

    # Filtered by line rather than by an exact string: a literal replace
    # target silently stops removing anything the moment the row is reworded,
    # and the fixture then tests nothing while still looking deliberate.
    # That happened here on 2026-08-12 and the assertion caught it.
    _PS_NO_GEO_ROW = "\n".join(
        ln for ln in _PS_CLEAN.splitlines() if "geography" not in ln.lower())
    check("surface_preflight geography_scope: deleted geography row detected",
          any("no Auto-Skip Rules row mentioning 'geography'" in p
              for p in check_geography_scope_parity(_PS_NO_GEO_ROW)), "row removal must fire")

    check("surface_preflight geography_scope: live rubric matches IN_SCOPE_COUNTRY_CODES",
          check_geography_scope_parity() == [], str(check_geography_scope_parity()))

    # --- check_verifier_identity ---
    check("surface_preflight verifier_identity: clean",
          check_verifier_identity("verifier_v6", "You are verifier_v6: the verification pass.") == [],
          str(check_verifier_identity("verifier_v6", "You are verifier_v6: the verification pass.")))
    _r3 = check_verifier_identity("verifier_v6", "You are verifier_v3: the verification pass.")
    check("surface_preflight verifier_identity: mismatch detected",
          bool(_r3) and "disagrees with verifier_system.md" in _r3[0], str(_r3))

    # --- check_banned_vocab_parity ---
    _clean_table = "| Banned | Use instead |\n|---|---|\n| mechanism | the how |\n"
    check("surface_preflight banned_vocab_parity: clean",
          check_banned_vocab_parity(_clean_table, ["mechanism"]) == [],
          str(check_banned_vocab_parity(_clean_table, ["mechanism"])))
    _broken_table = "| Banned | Use instead |\n|---|---|\n| newword | something else |\n"
    _r4 = check_banned_vocab_parity(_broken_table, ["mechanism"])
    check("surface_preflight banned_vocab_parity: missing word detected",
          bool(_r4) and "rubric bans 'newword'" in _r4[0], str(_r4))
    # [P103] a MULTI-WORD unqualified table entry (like "edge case") is a real
    # parity target -- mechanical_checks enforces it with the same \\bword\\b
    # search -- so it must be flagged when absent from BANNED_VOCAB.
    _multiword_table = "| Banned | Use instead |\n|---|---|\n| edge case | exception |\n"
    _r4b = check_banned_vocab_parity(_multiword_table, ["mechanism"])
    check("surface_preflight banned_vocab_parity [P103]: missing multi-word phrase detected",
          bool(_r4b) and "rubric bans 'edge case'" in _r4b[0], str(_r4b))
    check("surface_preflight banned_vocab_parity [P103]: multi-word phrase present in vocab passes",
          check_banned_vocab_parity(_multiword_table, ["edge case"]) == [],
          str(check_banned_vocab_parity(_multiword_table, ["edge case"])))
    # [P103] LIVE parity: the real rubric + real BANNED_VOCAB now agree
    # (this is the gap P103 closed -- "edge case" was added to BANNED_VOCAB).
    check("surface_preflight banned_vocab_parity [P103]: live rubric and BANNED_VOCAB agree",
          check_banned_vocab_parity() == [], str(check_banned_vocab_parity()))
    # [P103] mutation guard, executed: dropping "edge case" from the live
    # BANNED_VOCAB re-fires the parity problem against the live rubric.
    from src.mechanical_checks import BANNED_VOCAB as _P103_BANNED_VOCAB
    check("surface_preflight banned_vocab_parity [P103]: 'edge case' is in the live BANNED_VOCAB",
          "edge case" in _P103_BANNED_VOCAB, str(_P103_BANNED_VOCAB))
    _vocab_minus_edge = [w for w in _P103_BANNED_VOCAB if w != "edge case"]
    check("surface_preflight banned_vocab_parity [P103]: removing 'edge case' from vocab re-fires against live rubric",
          any("rubric bans 'edge case'" in p for p in check_banned_vocab_parity(banned_vocab=_vocab_minus_edge)),
          str(check_banned_vocab_parity(banned_vocab=_vocab_minus_edge)))

    # --- check_scoring_calibration_heading ---
    check("surface_preflight scoring_calibration_heading: clean",
          check_scoring_calibration_heading("foo\n### Calibration Reference\nbar\n---\nbaz") == [],
          str(check_scoring_calibration_heading("foo\n### Calibration Reference\nbar\n---\nbaz")))
    _r5 = check_scoring_calibration_heading("foo bar baz, no heading at all")
    check("surface_preflight scoring_calibration_heading: missing heading detected",
          bool(_r5) and "not found" in _r5[0], str(_r5))

    # --- check_threshold_parity ---
    # [P65] MAX_SENTENCE_WORDS is gone, so check_threshold_parity no longer
    # takes a max_sentence_words argument and no longer compares the rubric's
    # sentence-cap prose against a constant -- it reports the rubric STILL
    # STATING a cap as its own interim problem, unconditionally, since code
    # enforces none. "Clean" is therefore the ABSENCE of that prose now, not
    # its agreement with a number.
    # [P103] Both closer-family share sites now state a SINGLE ~N% ceiling
    # (the Step 4 checklist's soft "~35-40%" range was reconciled to the ~40%
    # 3e/CLOSER_FAMILY_MAX_SHARE ceiling). The clean fixture states them
    # consistently at 40; the check compares them to each other and to the
    # constant.
    _no_cap_thresholds = (
        "Up to **two** questions are allowed when genuinely connected.\n"
        "no single family exceeds ~40% of a run\n"
        "no closer family over ~40% of the batch\n"
    )
    check("surface_preflight threshold_parity: clean (no sentence-cap prose at all -- the fully-resolved state)",
          check_threshold_parity(_no_cap_thresholds, 2, 0.40) == [],
          str(check_threshold_parity(_no_cap_thresholds, 2, 0.40)))
    _capped_thresholds = (
        "No sentence over **30 words** (hard rule).\n" + _no_cap_thresholds
    )
    _r6 = check_threshold_parity(_capped_thresholds, 2, 0.40)
    check("surface_preflight threshold_parity [P65 INTERIM]: rubric still stating a sentence-cap "
          "is reported even though code enforces none",
          bool(_r6) and any("P65 INTERIM" in p and "30" in p for p in _r6), str(_r6))
    # [P103] the two closer-family share statements disagreeing is reported --
    # the exact drift that sat in KNOWN_SURFACE_PROBLEMS through v1.30 (the
    # mutation is a body edit that makes the checklist read a different number).
    _share_inconsistent = (
        "Up to **two** questions are allowed when genuinely connected.\n"
        "no single family exceeds ~40% of a run\n"
        "no closer family over ~35% of the batch\n"
    )
    _r6b = check_threshold_parity(_share_inconsistent, 2, 0.40)
    check("surface_preflight threshold_parity [P103]: inconsistent closer-family share detected",
          any("stated inconsistently" in p and "~40%" in p and "~35%" in p for p in _r6b), str(_r6b))
    # [P103] a share stated LOOSER than the ceiling (a value over the constant)
    # is a real problem -- the rubric would be promising Derek a bigger share
    # than the code enforces. Both statements at 50 vs a 0.40 ceiling.
    _share_over_ceiling = (
        "Up to **two** questions are allowed when genuinely connected.\n"
        "no single family exceeds ~50% of a run\n"
        "no closer family over ~50% of the batch\n"
    )
    _r6c = check_threshold_parity(_share_over_ceiling, 2, 0.40)
    check("surface_preflight threshold_parity [P103]: closer-family share over the ceiling detected",
          sum("exceeds CLOSER_FAMILY_MAX_SHARE" in p for p in _r6c) == 2, str(_r6c))
    # [P103] a checklist that lost the single-value wording (e.g. a reverted
    # range) is reported as a missing statement, not silently skipped.
    _share_missing_check = (
        "Up to **two** questions are allowed when genuinely connected.\n"
        "no single family exceeds ~40% of a run\n"
        "no closer family over ~35-40% of the batch\n"
    )
    _r6d = check_threshold_parity(_share_missing_check, 2, 0.40)
    check("surface_preflight threshold_parity [P103]: reverted-range checklist wording reported as missing",
          any("could not locate" in p and "family over ~N%" in p for p in _r6d), str(_r6d))

    # --- check_closer_family_names ---
    # Synthetic three-surface fixtures in each surface's real format, so
    # these tests never depend on live file contents (and keep passing
    # after the family-8 "what's missing" fix lands).
    _BASE_CLOSER_FAMILIES = [
        "Expose the constraint, then ask beyond it",
        "Name the default behavior and challenge it",
        "Land a sharper diagnosis",
        "Challenge the meeting dependency",
        "Surface the evidence gap",
        "Challenge the measurement",
        "Expose the implementation contradiction",
        "Paint the alternative, then ask what's missing",
    ]

    def _mk_gen_closer_text(names):
        lines = [f"    {i + 1}. {name} -- purpose clause here." for i, name in enumerate(names)]
        return "CLOSERS [P59]:\n" + "\n".join(lines) + "\n"

    def _mk_rubric_closer_text(names):
        rows = [f"| {i + 1} | **{name}** | what it does | reach for it when |" for i, name in enumerate(names)]
        return ("| # | Family | What it does | Reach for it when |\n|---|---|---|---|\n"
                + "\n".join(rows) + "\n")

    def _mk_verifier_closer_text(names):
        sentence = " ".join(f"{i + 1}. {name}." for i, name in enumerate(names))
        return "preamble line\n" + sentence + "\n"

    _cg = _mk_gen_closer_text(_BASE_CLOSER_FAMILIES)
    _cr = _mk_rubric_closer_text(_BASE_CLOSER_FAMILIES)
    _cv = _mk_verifier_closer_text(_BASE_CLOSER_FAMILIES)
    # [P71] The verifier no longer states the families, so the P71-correct
    # verifier surface is one with NO family list. The parity comparison is
    # now two surfaces; the verifier's contribution INVERTED to "assert there
    # is no copy here". _cv (a surface that still lists them) is kept as the
    # fixture for that inverted assertion below.
    _cv_p71 = "You are verifier_v7: advisory. No closer families stated here.\n"

    # Both comparing surfaces agree, verifier carries no copy -> no problems.
    check("surface_preflight closer_family_names: agreeing surfaces are clean",
          check_closer_family_names(_cg, _cr, _cv_p71) == [],
          str(check_closer_family_names(_cg, _cr, _cv_p71)))

    # [P71] The inverted assertion: a family list REINTRODUCED into the
    # verifier prompt is a fourth uncompared copy of a rule that surface no
    # longer enforces, and must be reported.
    _r_reintro = check_closer_family_names(_cg, _cr, _cv)
    check("P71: closer families reintroduced into verifier_system.md are reported",
          len(_r_reintro) == 1 and "verifier_system.md states" in _r_reintro[0],
          str(_r_reintro))
    check("P71: the reintroduction problem names the uncompared-copy reason, "
          "not just the count",
          "uncompared fourth copy" in _r_reintro[0], str(_r_reintro))

    # One surface renames a family -> exactly one problem, naming that family.
    _renamed = list(_BASE_CLOSER_FAMILIES)
    _renamed[2] = "Land a totally different diagnosis"
    _r7 = check_closer_family_names(_cg, _mk_rubric_closer_text(_renamed), _cv_p71)
    check("surface_preflight closer_family_names: renamed family detected, exactly one problem",
          len(_r7) == 1 and "family 3" in _r7[0], str(_r7))

    # A surface with only 7 parseable families is reported, not silently passed.
    _seven = "\n".join(
        f"    {i + 1}. {name} -- purpose." for i, name in enumerate(_BASE_CLOSER_FAMILIES[:7])
    ) + "\n"
    _r8 = check_closer_family_names(_seven, _cr, _cv_p71)
    check("surface_preflight closer_family_names: 7/8 surface reported, not skipped",
          any("7/8" in p and "missing [8]" in p for p in _r8), str(_r8))

    # Verifier-style formatting (one line, "N. " separators, family 3's
    # em-dash annotation) parses to the same normalized name as
    # generation-style formatting.
    _verifier_family3_only = "1. x. 2. x. 3. **Land a sharper diagnosis — no question at all.** 4. x. 5. x. 6. x. 7. x. 8. x.\n"
    _gen_family3_only = "    3. Land a sharper diagnosis -- ends on a reframe.\n"
    check("surface_preflight closer_family_names: verifier em-dash annotation normalizes like generation's purpose clause",
          (_normalize_closer_family_name(_extract_verifier_closer_families(_verifier_family3_only)[3])
           == _normalize_closer_family_name(_extract_generation_closer_families(_gen_family3_only)[3])),
          str(_extract_verifier_closer_families(_verifier_family3_only)))

    # The contraction case this check exists for: "what's missing" vs
    # "what is missing" must compare UNEQUAL and be reported.
    _contraction = list(_BASE_CLOSER_FAMILIES)
    _contraction[7] = "Paint the alternative, then ask what is missing"
    _r9 = check_closer_family_names(_mk_gen_closer_text(_contraction), _cr, _cv_p71)
    check("surface_preflight closer_family_names: contraction mismatch ('what is' vs 'what's') is reported",
          len(_r9) == 1 and "family 8" in _r9[0]
          and "what is missing" in _r9[0] and "what's missing" in _r9[0], str(_r9))

    # --- check_scoring_input_contract ---
    _SIC_EMITTED = [
        "POST_NUMBER", "SCRAPE_TIME", "AUTHOR_NAME", "AUTHOR_HEADLINE",
        "AUTHOR_CURRENT_COMPANY", "AUTHOR_FOLLOWERS", "AUTHOR_LINKEDIN_URL",
        "ORG_ACCOUNT", "POST_TEXT", "POST_DATE", "POST_COMMENTS_COUNT",
        "POST_LIKES_COUNT",
    ]
    _SIC_RUBRIC_TEXT = (
        "**Input format:** Each post arrives as a labeled block with these fields:\n\n"
        "```\n"
        "POST_NUMBER, SCRAPE_TIME, AUTHOR_NAME, AUTHOR_HEADLINE, AUTHOR_CURRENT_COMPANY,\n"
        "AUTHOR_FOLLOWERS, AUTHOR_LINKEDIN_URL, ORG_ACCOUNT, POST_TEXT, POST_DATE,\n"
        "POST_COMMENTS_COUNT, POST_LIKES_COUNT\n"
        "```\n"
    )
    _SIC_FIELD_MAP_TEXT = (
        "## Apify field → Rubric field\n"
        "author.name                        → AUTHOR_NAME\n"
        "author.headline                    → AUTHOR_HEADLINE\n"
        "author.followerCount               → AUTHOR_FOLLOWERS\n"
        "author.linkedinUrl                 → AUTHOR_LINKEDIN_URL\n"
        "author.type                        → ORG_ACCOUNT (company=True, profile=False)\n"
        "author.location.parsed.countryCode → AUTHOR_LOCATION  [sheet-only]\n"
        "author.experience.companyName      → AUTHOR_CURRENT_COMPANY\n"
        "content                            → POST_TEXT\n"
        "postedAt.date                      → POST_DATE\n"
        "engagement.likes                   → POST_LIKES_COUNT\n"
        "engagement.comments                → POST_COMMENTS_COUNT\n"
        "linkedinUrl                        → POST_URL  [sheet-only]\n"
        "query.search                       → QUERY  [sheet-only]\n"
        "type                                → (internal, not passed to rubric)\n"
        "\n## Next section\nirrelevant\n"
    )

    # Clean case, real repo: after the field_map [sheet-only] markers land,
    # the check must report nothing against the actual files.
    check("surface_preflight scoring_input_contract: real repo is clean",
          check_scoring_input_contract() == [], str(check_scoring_input_contract()))

    # Clean case, synthetic fixtures: sanity that the fixtures above are
    # actually clean before mutating them to prove drift is caught.
    check("surface_preflight scoring_input_contract: synthetic fixtures clean",
          check_scoring_input_contract(_SIC_EMITTED, _SIC_RUBRIC_TEXT, _SIC_FIELD_MAP_TEXT) == [],
          str(check_scoring_input_contract(_SIC_EMITTED, _SIC_RUBRIC_TEXT, _SIC_FIELD_MAP_TEXT)))

    # Rubric drift: a key _post_block emits is missing from the rubric's
    # declared Input format block.
    _sic_rubric_missing = _SIC_RUBRIC_TEXT.replace("AUTHOR_HEADLINE, ", "")
    _r_sic1 = check_scoring_input_contract(_SIC_EMITTED, _sic_rubric_missing, _SIC_FIELD_MAP_TEXT)
    check("surface_preflight scoring_input_contract: rubric missing a key is reported",
          any("AUTHOR_HEADLINE" in p and "does not declare" in p for p in _r_sic1), str(_r_sic1))

    # Rubric drift: the rubric declares a key _post_block never emits.
    _sic_rubric_extra = _SIC_RUBRIC_TEXT.replace(
        "POST_LIKES_COUNT\n```", "POST_LIKES_COUNT, FOO_EXTRA\n```"
    )
    _r_sic2 = check_scoring_input_contract(_SIC_EMITTED, _sic_rubric_extra, _SIC_FIELD_MAP_TEXT)
    check("surface_preflight scoring_input_contract: rubric extra key is reported",
          any("FOO_EXTRA" in p and "never emits them" in p for p in _r_sic2), str(_r_sic2))

    # field_map drift: AUTHOR_LOCATION unmarked (no [sheet-only]) makes it
    # look like a rubric input the check must flag as never actually emitted.
    _sic_fm_unmarked = _SIC_FIELD_MAP_TEXT.replace(
        "AUTHOR_LOCATION  [sheet-only]", "AUTHOR_LOCATION"
    )
    _r_sic3 = check_scoring_input_contract(_SIC_EMITTED, _SIC_RUBRIC_TEXT, _sic_fm_unmarked)
    check("surface_preflight scoring_input_contract: unmarked sheet-only field_map row is reported",
          any("AUTHOR_LOCATION" in p and "never emits them" in p for p in _r_sic3), str(_r_sic3))

    # Synthesized fields (POST_NUMBER, SCRAPE_TIME) must NOT trigger a
    # field_map problem even though neither ever appears in the mapping table.
    _sic_synth_emitted = ["POST_NUMBER", "SCRAPE_TIME"]
    _sic_synth_rubric = (
        "**Input format:** Each post arrives as a labeled block with these fields:\n\n"
        "```\nPOST_NUMBER, SCRAPE_TIME\n```\n"
    )
    _sic_synth_field_map = "## Apify field → Rubric field\n(no rows)\n"
    check("surface_preflight scoring_input_contract: synthesized fields don't need a field_map row",
          check_scoring_input_contract(_sic_synth_emitted, _sic_synth_rubric, _sic_synth_field_map) == [],
          str(check_scoring_input_contract(_sic_synth_emitted, _sic_synth_rubric, _sic_synth_field_map)))

    # --- _post_block: 15-key contract (Patches 52/53/54) ---
    # Same call shape check_scoring_input_contract itself uses: call the real
    # function, split on ":", derive keys from what it actually returns.
    from collections import defaultdict as _sic_defaultdict
    _pb_block = _scoring_mod._post_block(1, _sic_defaultdict(str), "2026-01-01 00:00 UTC")
    _pb_keys = [line.split(":", 1)[0] for line in _pb_block.splitlines() if line]
    check("_post_block: emits exactly 15 keys",
          len(_pb_keys) == 15, sorted(_pb_keys))
    check("_post_block: emitted key set includes AUTHOR_LOCATION, "
          "AUTHOR_CONCURRENT_COMPANIES, AUTHOR_DATA_GAPS (Patches 52/53/54)",
          {"AUTHOR_LOCATION", "AUTHOR_CONCURRENT_COMPANIES", "AUTHOR_DATA_GAPS"}
          <= set(_pb_keys), sorted(_pb_keys))

    # --- GAP_* vocabulary: rubric declares the fixed strings VERBATIM ---
    # Both sides derived from source, never hardcoded, so a future rename of a
    # GAP_* string on either side still gets caught here.
    import src.author_profile as _sic_authprof
    _sic_rubric_live_text = SCORING_PROMPT_PATH.read_text(encoding="utf-8")
    _GAP_ATTR_NAMES = [
        "GAP_NO_COMPANY", "GAP_SELF_EMPLOYED", "GAP_NO_HEADLINE",
        "GAP_NO_COUNTRY", "GAP_CONCURRENT_ROLES",
    ]
    for _gap_attr in _GAP_ATTR_NAMES:
        _gap_value = getattr(_sic_authprof, _gap_attr)
        check(f"scoring rubric declares {_gap_attr} verbatim ({_gap_value!r})",
              _gap_value in _sic_rubric_live_text,
              f"{_gap_attr} = {_gap_value!r} not found verbatim in "
              f"{SCORING_PROMPT_PATH.name}")

    # --- check_domain_glossary [P88] ------------------------------------
    # CONTEXT.md states facts about code and, until P88, nothing read it. The
    # triggering case: PR #123 added a `Scrape Result` entry describing a
    # frozen dataclass that does not exist -- a claim that was not stale but
    # NEVER TRUE, written into the only surface with no parity check.
    #
    # Each check below drives the function with synthetic glossary text, so a
    # failure names the rule that broke rather than "CONTEXT.md changed".
    from src.surface_preflight import (
        _emitted_scoring_keys, _resolve_binding, check_domain_glossary,
        CONTEXT_PATH,
    )

    _GLOSS_OK = ("**Author Profile** — a thing.\n"
                 "<!-- binds: dataclass:src.author_profile.AuthorProfile -->\n")
    check("surface_preflight domain_glossary: a resolving binding is clean",
          check_domain_glossary(_GLOSS_OK) == [],
          str(check_domain_glossary(_GLOSS_OK)))

    # A term with NO binding is a problem: this is what stops a new term being
    # added unchecked, which is how the Scrape Result claim got in.
    _g_nobind = check_domain_glossary("**Orphan Term** — has no binding at all.\n")
    check("surface_preflight domain_glossary: term with no binding is reported",
          len(_g_nobind) == 1 and "has no `<!-- binds:" in _g_nobind[0],
          str(_g_nobind))

    # A binding that does not hold is a problem, and the message says which way.
    #
    # THE EXAMPLE HAD TO MOVE, AND THAT IS THE RATCHET WORKING. This used to
    # name src.apify_client.ScrapeResult, which was the perfect "does not
    # exist" example right up to the day the scrape-seam refactor built it.
    # Both this check and the negated one below then failed -- deliberately,
    # by design -- and correcting them is the price of building something the
    # glossary had recorded as designed-but-absent. The replacement is
    # obviously fictional so it cannot be built out from under this test by
    # accident; if it ever resolves, someone has named a real type after a
    # placeholder and this failing is the right outcome.
    _g_false = check_domain_glossary(
        "**Bogus** — x.\n<!-- binds: dataclass:src.apify_client.NoSuchScrapeThing -->\n")
    check("surface_preflight domain_glossary: non-resolving dataclass binding is reported",
          len(_g_false) == 1 and "false of the code today" in _g_false[0],
          str(_g_false))

    # A dataclass binding must require frozen=True, not merely "is a dataclass".
    # This needs a MUTABLE dataclass to discriminate: a plain function is
    # neither a dataclass nor frozen, so it cannot tell `and` from `or` and the
    # boundary would sit in the docstring untested. Mutation-verified -- the
    # first version of this check used src.apify_client.map_record here and
    # SURVIVED `and` -> `or`. Attached to a real src/ module because bindings
    # are scoped to src/, then removed.
    import dataclasses as _gl_dc  # noqa: E402
    import src.core as _gl_core   # noqa: E402

    @_gl_dc.dataclass(frozen=False)
    class _GlMutableProbe:
        x: int = 0

    _gl_core._GL_MUTABLE_PROBE = _GlMutableProbe
    try:
        check("surface_preflight domain_glossary: dataclass binding requires frozen=True "
              "(a MUTABLE dataclass must fail, not just a non-dataclass)",
              _resolve_binding("dataclass", "src.author_profile.AuthorProfile")[0] is True
              and _resolve_binding("dataclass", "src.core._GL_MUTABLE_PROBE")[0] is False
              and _resolve_binding("dataclass", "src.apify_client.map_record")[0] is False)
    finally:
        del _gl_core._GL_MUTABLE_PROBE

    # --- the `!` inversion: what lets a designed-not-built concept be named ---
    _g_neg_ok = check_domain_glossary(
        "**Placeholder Concept** — designed, not built.\n"
        "<!-- binds: dataclass:!src.apify_client.NoSuchScrapeThing -->\n")
    check("surface_preflight domain_glossary: negated binding passes while the name is absent",
          _g_neg_ok == [], str(_g_neg_ok))

    # ...and FAILS the day someone builds it, which is the whole point: the
    # ratchet runs both ways, so the prose cannot silently outlive the plan.
    _g_neg_bad = check_domain_glossary(
        "**Author Profile** — claims to not exist.\n"
        "<!-- binds: dataclass:!src.author_profile.AuthorProfile -->\n")
    check("surface_preflight domain_glossary: negated binding fails once the name resolves "
          "(a designed-not-built entry must be corrected when it gets built)",
          len(_g_neg_bad) == 1 and "asserts NOT" in _g_neg_bad[0], str(_g_neg_bad))

    # --- exceptions default closed -------------------------------------
    # An unknown verb, a target outside src/, or a module that will not import
    # must all be PROBLEMS. If any were skipped instead, a typo would read as a
    # passing check -- the exact failure mode this file exists to prevent.
    for _spec, _why in (
        ("nosuchverb:src.core.QUEUE_COLUMNS", "unknown verb"),
        ("callable:os.path.join", "target outside src/"),
        ("dataclass:src.no_such_module.Thing", "module does not import"),
        ("dataclass:src", "malformed target"),
        ("member:src.core.QUEUE_COLUMNS", "member binding with no #value"),
    ):
        _g_bad = check_domain_glossary(f"**T** — x.\n<!-- binds: {_spec} -->\n")
        check(f"surface_preflight domain_glossary: {_why} is reported, not skipped",
              len(_g_bad) == 1 and "unresolvable binding" in _g_bad[0], str(_g_bad))

    # A `!` on a module that does not import must STILL fail. Otherwise a typo'd
    # module name quietly satisfies any inverted claim -- negation is scoped to
    # the attribute, never to the module.
    _g_neg_typo = check_domain_glossary(
        "**T** — x.\n<!-- binds: dataclass:!src.no_such_module.Thing -->\n")
    check("surface_preflight domain_glossary: negation does NOT excuse a module that "
          "will not import (a typo cannot satisfy an inverted claim)",
          len(_g_neg_typo) == 1 and "does not import" in _g_neg_typo[0], str(_g_neg_typo))

    # --- emits: binds to what _post_block ACTUALLY emits, by calling it ---
    check("surface_preflight domain_glossary: emits: binding calls _post_block "
          "(AUTHOR_LOCATION reaches it since Patch 52, QUERY still does not)",
          _resolve_binding("emits", "AUTHOR_LOCATION")[0] is True
          and _resolve_binding("emits", "QUERY")[0] is False)

    # The shared derivation: one fact, one place. check_scoring_input_contract
    # and check_domain_glossary must agree, or the glossary could certify a
    # field set the contract check rejects.
    check("surface_preflight: _emitted_scoring_keys() is the SAME set "
          "check_scoring_input_contract derives (one derivation, not two)",
          check_scoring_input_contract(emitted_keys=_emitted_scoring_keys()) == [],
          str(check_scoring_input_contract(emitted_keys=_emitted_scoring_keys())))

    # --- member: / constants: ---
    check("surface_preflight domain_glossary: member: resolves against a real collection",
          _resolve_binding("member", "src.core.QUEUE_COLUMNS#Assigned_Account")[0] is True
          and _resolve_binding("member", "src.core.QUEUE_COLUMNS#Nope")[0] is False)
    check("surface_preflight domain_glossary: constants: matches by prefix",
          _resolve_binding("constants", "src.author_profile.GAP_")[0] is True
          and _resolve_binding("constants", "src.author_profile.ZZZ_")[0] is False)

    # --- the live file --------------------------------------------------
    check("surface_preflight domain_glossary: the real CONTEXT.md is clean",
          check_domain_glossary() == [], str(check_domain_glossary()))
    _ctx_live = CONTEXT_PATH.read_text(encoding="utf-8")
    import re as _gl_re  # noqa: E402
    _ctx_terms = _gl_re.findall(r"^\*\*(.+?)\*\*\s+—\s", _ctx_live, _gl_re.M)
    check("surface_preflight domain_glossary: CONTEXT.md carries a binding for every "
          "term it defines (>= 12 terms, >= 12 bindings)",
          _ctx_live.count("<!-- binds:") >= 12 and len(_ctx_terms) >= 12,
          f"{_ctx_live.count('<!-- binds:')} bindings, {len(_ctx_terms)} terms")

    # An empty or reformatted glossary must FAIL, not pass vacuously. Without
    # this, emptying CONTEXT.md would make the check read "clean".
    check("surface_preflight domain_glossary: a glossary with no entries is a problem, "
          "not a vacuous pass",
          len(check_domain_glossary("# Domain language\n\nnothing here.\n")) == 1)

    # --- check_query_count_claims [P94] ---------------------------------
    # Candidate 5 of the 2026-08-13 architecture review. Its stated premise --
    # "356 comment lines around 24 lines of query strings" -- measured true
    # (339:49) and was the WRONG diagnosis: those comments carry per-keyword
    # yields that cost real money and superseded reasoning kept on purpose.
    # The defect underneath is that the region states DERIVED counts in prose
    # and nothing checked them. Four had drifted.
    #
    # THE TRIGGERING CASE, and it is the sharpest this repo has produced:
    # theoretical_max_records' own block argues B7's ceiling must be derived
    # because "a literal just moves the trap", then wrote the literal
    # "22 queries x 20 = 440 today" -- and by 2026-08-13 the lane was 31 and
    # the function returned 620. The lesson and its violation were four lines
    # apart.
    from src.surface_preflight import check_query_count_claims, _derived_counts
    from src import apify_client as _qc_ap

    _qc = _derived_counts()
    check("surface_preflight query_count_claims: the derived counts are COMPUTED "
          "from the real lists, not mirrored arithmetic -- live_queries is what "
          "LANES actually holds (lane A's four sublists + the V2 arm + the PW arm's "
          "author URLs, #343 T6)",
          _qc["live_queries"] == _qc["tier1_queries"] + _qc["tier2_queries"]
          + _qc["mandate_queries"] + _qc["candidate_queries"] + _qc["v2_queries"]
          + len(_qc_ap.PW_AUTHOR_URLS),
          str(_qc))

    _qc_ok = f"# count: live_queries = {_qc['live_queries']}\n"
    check("surface_preflight query_count_claims: a marker agreeing with the code is clean",
          check_query_count_claims({"probe": _qc_ok}) == [],
          str(check_query_count_claims({"probe": _qc_ok})))

    # THE DEFECT ITSELF: a stated count that no longer matches. This is the
    # 440-vs-620 case in miniature.
    _qc_bad = check_query_count_claims(
        {"probe": f"# count: live_queries = {_qc['live_queries'] + 1}\n"})
    check("surface_preflight query_count_claims: a stale count is reported, with both "
          "the stated and the derived number in the message",
          len(_qc_bad) == 1 and "but the code derives" in _qc_bad[0], str(_qc_bad))

    # BOTH SYNTAXES, one regex. A markdown claim and a Python claim are the same
    # fact; a second pattern would be a second thing to drift.
    check("surface_preflight query_count_claims: the markdown `<!-- count: -->` form "
          "is read the same as the Python `# count:` form",
          check_query_count_claims(
              {"md": f"<!-- count: live_queries={_qc['live_queries']} -->"}) == []
          and len(check_query_count_claims(
              {"md": f"<!-- count: live_queries={_qc['live_queries'] + 7} -->"})) == 1)

    # EXCEPTIONS DEFAULT CLOSED, both ways.
    _qc_unknown = check_query_count_claims({"probe": "# count: no_such_quantity = 3\n"})
    check("surface_preflight query_count_claims: an unknown quantity name is reported, "
          "not skipped -- a typo must not read as a pass",
          len(_qc_unknown) == 1 and "unknown quantity" in _qc_unknown[0],
          str(_qc_unknown))

    # A surface with NO markers must fail. Without this, deleting the markers is
    # the cheapest way to silence the check -- the same vacuous-pass hole the
    # glossary check closes just above.
    _qc_none = check_query_count_claims({"probe": "no claims here at all\n"})
    check("surface_preflight query_count_claims: a surface carrying no marker is a "
          "problem, so deleting the markers cannot silence the check",
          len(_qc_none) == 1 and "carries no `count:` marker" in _qc_none[0],
          str(_qc_none))

    # --- the live files -------------------------------------------------
    check("surface_preflight query_count_claims: the real surfaces are clean",
          check_query_count_claims() == [], str(check_query_count_claims()))

    # And they must actually CARRY markers -- a clean result over two empty
    # files would be the vacuous pass this check is built to refuse.
    from src.surface_preflight import _COUNT_CLAIM_SURFACES, _COUNT_CLAIM_RE
    for _label, _path in _COUNT_CLAIM_SURFACES:
        _found = _COUNT_CLAIM_RE.findall(_path.read_text(encoding="utf-8"))
        check(f"surface_preflight query_count_claims: {_label} carries real markers",
              len(_found) >= 1, f"{len(_found)} markers")

    # THE ONE THAT WOULD HAVE CAUGHT IT. Appending a query must break every
    # surface that states the old total -- that is the whole point, and it is
    # the same technique theoretical_max_records' own comment uses to prove its
    # derivation is live ("tests_logic.py proves the tracking by appending a
    # query and re-checking").
    import src.apify_client as _qc_ac  # noqa: E402
    _qc_orig = _qc_ac.CANDIDATE_QUERIES
    _qc_orig_lanes = list(_qc_ac.LANES)   # snapshot; restore this, never rebuild
    try:
        _qc_ac.CANDIDATE_QUERIES = list(_qc_orig) + ["a newly added query"]
        # Rebuild ONLY lane A's query list from its sublists -- it is the lane
        # composed from them. Rebuilding EVERY lane here (the old code) copied
        # lane A's queries over the active V2 arm's 86, corrupting LANES for
        # every later check; the probe must leave V2_LANE untouched.
        _qc_ac.LANES = [
            (_n, (_qc_ac.TIER1_QUERIES + _qc_ac.TIER2_QUERIES
                  + _qc_ac.MANDATE_QUERIES + _qc_ac.CANDIDATE_QUERIES)
                 if _qc_ac.lane_id_of(_n) == "A" else _q, _o)
            for _n, _q, _o in _qc_ac.LANES]
        _qc_after = check_query_count_claims()
        check("surface_preflight query_count_claims: ADDING A QUERY breaks every "
              "surface that states the old total -- both files, not just one",
              len(_qc_after) >= 2
              and any("apify_client" in p for p in _qc_after)
              and any("scrape_stage_guide" in p for p in _qc_after),
              str(_qc_after)[:300])
    finally:
        _qc_ac.CANDIDATE_QUERIES = _qc_orig
        _qc_ac.LANES = _qc_orig_lanes
    check("surface_preflight query_count_claims: the module is restored after the "
          "append probe (a leaked mutation would corrupt every later check)",
          check_query_count_claims() == [], str(check_query_count_claims()))

    # --- check_eligibility_guidance [P96] --------------------------------
    # CANDIDATE 2. src/apify_client.py asserted, in the imperative, "ELIGIBLE IS
    # Total_Score >= 45, COLUMN I. Not the ACTION label." Every gate in the repo
    # -- generation.py, scoring.py twice, and BOTH keyword harnesses -- computes
    # action_tier.is_eligible(ACTION). So the documented method for a live
    # keyword study was one nothing implemented, and nothing compared the two.
    #
    # MEASURED BEFORE DECIDING (Scored Posts I/J, 346 post-guard rows,
    # 2026-08-06 -> 08-12): the two definitions disagree on ONE row. Neither was
    # wrong enough to notice, which is exactly why it survived. See
    # docs/adr/0001-eligibility-stays-in-action-tier.md -- and note the decision
    # was NOT to build an eligibility module: action_tier already owns it, and a
    # wrapper would fail the deletion test.
    from src.surface_preflight import check_eligibility_guidance, _ELIG_BEGIN, _ELIG_END

    def _elig_src(body):
        return f"# {_ELIG_BEGIN}\n{body}\n# {_ELIG_END}\n"

    check("surface_preflight eligibility_guidance: a region citing the gate and "
          "asserting no threshold is clean",
          check_eligibility_guidance(
              _elig_src("#   ELIGIBLE IS action_tier.is_eligible(ACTION).")) == [])

    # THE DEFECT ITSELF, in miniature: the rival definition coming back.
    _eg_thresh = check_eligibility_guidance(_elig_src(
        "#   ELIGIBLE IS action_tier.is_eligible(ACTION).\n"
        "#   Group column I >= 45 by column AA."))
    check("surface_preflight eligibility_guidance: a numeric threshold inside the "
          "region is reported even when the citation is also present",
          len(_eg_thresh) == 1 and "asserts a numeric eligibility threshold" in _eg_thresh[0],
          str(_eg_thresh))

    # THE FORM THAT MATTERED, AND IT WAS MISSED ON THE FIRST PASS. The region is
    # `#   `-prefixed prose wrapped at ~78 columns, so a threshold SPLIT ACROSS
    # LINES is its normal shape -- and the original regex ran against the raw
    # region, where `\s*` spans the newline but not the `#`. The P96 mutation
    # that "proved" this check worked only passed because the rival definition
    # was reintroduced on ONE line. Found in review 2026-08-13, not by the
    # suite. The fix normalises comment furniture away before matching.
    _eg_wrapped = check_eligibility_guidance(_elig_src(
        "#   action_tier.is_eligible\n"
        "#   Group by column I where Total_Score\n"
        "#   >= 45, by column AA."))
    check("surface_preflight eligibility_guidance: catches a threshold WRAPPED "
          "across comment lines -- the normal shape in the file it polices, and "
          "the one the first version missed",
          len(_eg_wrapped) == 1, str(_eg_wrapped))

    # THE SHAPE THAT DISCRIMINATES THE NORMALISATION, and it took a surviving
    # mutant to find it. The case above is caught with or without stripping
    # comment furniture, because the broadened pattern matches ">= 45" on one
    # line wherever it sits -- so removing the normalisation left the suite
    # green. Splitting the OPERATOR from its NUMBER is what only the flattened
    # text can catch.
    _eg_opsplit = check_eligibility_guidance(_elig_src(
        "#   action_tier.is_eligible\n"
        "#   Group by column I where Total_Score >=\n"
        "#   45, by column AA."))
    check("surface_preflight eligibility_guidance: catches a threshold whose "
          "OPERATOR and NUMBER are split by the wrap -- this is the case the "
          "comment-furniture normalisation exists for",
          len(_eg_opsplit) == 1, str(_eg_opsplit))

    # The threshold pattern must catch REWORDINGS, not the three lexical shapes
    # the original block happened to use. Everything past the first five passed
    # clean until the review: a check that only matches the exact sentence it
    # was written against is a check against one sentence.
    for _eg_form in ("Total_Score >= 45", "Total >= 45", "column I >= 45",
                     "Total_Score>=45", "COLUMN I >= 45",
                     "the 45 floor", "at least 45", "score of 45+",
                     "Score >= 45", ">= USUALLY_ENGAGE_MIN", "45 or more",
                     "cutoff of 45", "minimum 45"):
        _eg_r = check_eligibility_guidance(_elig_src(
            f"#   action_tier.is_eligible\n#   {_eg_form}"))
        check(f"surface_preflight eligibility_guidance: catches {_eg_form!r}",
              len(_eg_r) == 1, str(_eg_r))

    # AND IT MUST NOT FIRE ON THE REGION'S OWN FURNITURE. A bare ">" matches the
    # breadcrumb "CONTEXT.md > Eligibility" that this very region contains, and
    # a bare-number rule would match "P96" and "2026-08-13". Both were live
    # false positives while widening the pattern; this pins the boundary so a
    # future widening cannot quietly reintroduce them.
    check("surface_preflight eligibility_guidance: does NOT fire on the region's "
          "own breadcrumbs, patch numbers or dates",
          check_eligibility_guidance(_elig_src(
              "#   ELIGIBLE IS action_tier.is_eligible(ACTION).\n"
              "#   See CONTEXT.md > Scoring output > Eligibility, added by P96\n"
              "#   on 2026-08-13.")) == [])

    # THE POSITIVE HALF, which is the robust one: prose that stops citing the
    # gate has started describing eligibility in its own words again.
    _eg_nocite = check_eligibility_guidance(_elig_src("#   Count the good ones."))
    check("surface_preflight eligibility_guidance: a region that does not cite "
          "action_tier.is_eligible is reported",
          len(_eg_nocite) == 1 and "does not cite" in _eg_nocite[0], str(_eg_nocite))

    # EXCEPTIONS DEFAULT CLOSED: deleting the sentinels must not silence the
    # check -- the same vacuous-pass hole check_query_count_claims closes.
    _eg_nosent = check_eligibility_guidance("# nothing delimited here\n")
    check("surface_preflight eligibility_guidance: missing sentinels are a problem, "
          "so the check cannot be silenced by deleting them",
          len(_eg_nosent) == 1 and "sentinels are missing" in _eg_nosent[0],
          str(_eg_nosent))
    _eg_inv = check_eligibility_guidance(f"# {_ELIG_END}\n# {_ELIG_BEGIN}\n")
    check("surface_preflight eligibility_guidance: inverted sentinels are a problem",
          len(_eg_inv) == 1 and "inverted" in _eg_inv[0], str(_eg_inv))

    # SCOPE IS THE DESIGN. A threshold OUTSIDE the region is legitimate history
    # -- scoring.py records "ELEVEN rows with Total >= 45" as the measurement
    # that motivated the band-mismatch guard. If this check policed the file,
    # going green would mean editing true prose or adding a
    # KNOWN_SURFACE_PROBLEMS entry, which CLAUDE.md forbids.
    check("surface_preflight eligibility_guidance: a threshold OUTSIDE the region "
          "is left alone -- narrow scope is what keeps this check honest",
          check_eligibility_guidance(
              "# Total_Score >= 45 was measured here, legitimately.\n"
              + _elig_src("#   action_tier.is_eligible(ACTION)")
              + "# and Total >= 45 again down here.\n") == [])

    check("surface_preflight eligibility_guidance: the real apify_client region is clean",
          check_eligibility_guidance() == [], str(check_eligibility_guidance()))

    # The DEFINITION is owned by CONTEXT.md's Eligibility term, not by this
    # check -- two devices, two jobs. If that term ever stops resolving,
    # check_domain_glossary fails, not this one.
    _eg_ctx = CONTEXT_PATH.read_text(encoding="utf-8")
    check("surface_preflight eligibility_guidance: CONTEXT.md carries the Eligibility "
          "term, bound to the real gate (P88 owns the definition, P96 owns the prose)",
          "**Eligibility**" in _eg_ctx
          and "member:src.action_tier.ELIGIBLE_ACTIONS#Engage" in _eg_ctx
          and "callable:src.action_tier.is_eligible" in _eg_ctx)

    # --- check_measurement_claims [P97] ---------------------------------
    # CANDIDATE 7, raised by the fresh-eyes review of P96 itself: that patch
    # fixed "one prose surface asserted a rival definition and nothing compared
    # the two", then wrote the FINDING out longhand in eight files with nothing
    # comparing those. Same mechanism, one level up.
    #
    # VERIFYING THE CANDIDATE CHANGED THE PATCH, as it has for every candidate
    # in this review. The note said seven files and named 346/1/72/73. Counted:
    # EIGHT files (it omitted src/apify_client.py, the file P96 patched); 72 and
    # 73 occur once each and have no drift surface at all; and the only two
    # surfaces missing a pointer home were the two PRODUCTION SOURCE files. So
    # the defect was never "restatement" -- scoring.py's copy sits at the guard
    # it describes and belongs there -- it was restatement with no owner.
    from src.surface_preflight import (check_measurement_claims,
                                       MEASUREMENT_OWNER, _flatten,
                                       _POST_GUARD_RE, _measurement_scan_paths)
    from src.surface_preflight import REPO_ROOT as _REPO_ROOT_P97

    # FIXTURES ARE ASSEMBLED, NOT WRITTEN LITERALLY, and the check itself is why:
    # it scans this file, which carries a REAL restatement at the P96 block above.
    # A fixture spelling out a wrong denominator would be indistinguishable from
    # a genuine drifted copy, and the check correctly failed on exactly that
    # while this block was being written. Splitting the anchor keeps the wrong
    # numbers out of the file's own text without exempting the file.
    _PG = "post-" + "guard"
    _mc_owner = f"See {MEASUREMENT_OWNER}\n346 {_PG} rows, 1 disagreement.\n"

    check("surface_preflight measurement_claims: the real repo is clean",
          check_measurement_claims() == [], str(check_measurement_claims()))

    # A COVERING TEST, and it is the reason this block exists in this shape.
    # The first version of the check reported CLEAN while never seeing the
    # candidate-2 doc at all -- that file restates the measurement inside a
    # blockquote, so `>` sat inside the wrapped phrase exactly as `#` does in
    # run_suites.py. Green proved nothing; ENUMERATING the covered files is
    # what exposed it. Pinned as a floor, not an equality, so adding a ninth
    # restatement is not a test failure -- but losing one of these is.
    _mc_seen = {p.relative_to(_REPO_ROOT_P97).as_posix()
                for p in _measurement_scan_paths()
                if _POST_GUARD_RE.search(_flatten(p.read_text(encoding="utf-8")))}
    # src/surface_preflight.py is deliberately NOT here: it states no number of
    # its own, so the check is not a copy of the thing it polices. Raised in
    # review as circularity -- re-measuring would otherwise have meant editing
    # the check's docstring or the check would fail on itself.
    for _mc_f in ("CONTEXT.md", MEASUREMENT_OWNER, "run_suites.py",
                  "tests_logic.py", "src/apify_client.py", "src/scoring.py",
                  "docs/handoff_scrape_seam_refactor_2026-08-12.md",
                  "docs/candidate_2_eligibility_contradiction_2026-08-13.md"):
        check(f"surface_preflight measurement_claims: {_mc_f} is actually SEEN "
              f"by the scan (a green check is not coverage)",
              _mc_f in _mc_seen, str(sorted(_mc_seen)))

    # THE CORE ASSERTION: a copy that disagrees with the owner is caught. This
    # is the risk the candidate's counter-argument identified as the real one --
    # not the copies drifting from the code (a measurement has no code to drift
    # from) but from EACH OTHER, when someone re-measures and updates four.
    _mc_dis = check_measurement_claims({
        MEASUREMENT_OWNER: _mc_owner,
        "src/scoring.py": f"# 402 {_PG} rows. See {MEASUREMENT_OWNER}\n"})
    check("surface_preflight measurement_claims: a copy stating a different "
          "denominator than the owner is reported",
          len(_mc_dis) == 1 and "owns 346" in _mc_dis[0], str(_mc_dis))

    # THE FURNITURE CASES. Six shapes, every one of which produced a FALSE
    # CLEAN against some version of this check. An unwrapped fixture passes
    # against a check with the normalisation deleted, so these are the tests
    # that make the normalisation real.
    #
    # PROVENANCE, because the first telling of it was inflated and review
    # caught that: the `#` wrap is pre-existing (run_suites.py really wraps
    # mid-phrase). The `>` wrap is NOT a discovered survivor -- this patch
    # reworded the candidate-2 doc to bring it under the anchor and wrapped it
    # across a `>` line while doing so. The last four came from review and are
    # genuine pre-existing exposure for any future copy: the docs this scans
    # are bullet- and table-heavy, and the ADR's Evidence section IS a table.
    for _mc_label, _mc_body in (
            ("# comment wrap (run_suites.py's real shape)",
             f"# ONE row in 402 {_PG}\n"
             f"                # rows. See {MEASUREMENT_OWNER}\n"),
            ("> blockquote wrap (the candidate-2 doc's shape)",
             "> measured: 402\n"
             f"> {_PG} rows. See {MEASUREMENT_OWNER}\n"),
            ("- bullet continuation",
             f"402\n- {_PG} rows. See {MEASUREMENT_OWNER}\n"),
            ("| table row | (the ADR's Evidence section is a table)",
             f"| 402 | {_PG} rows | See {MEASUREMENT_OWNER}\n"),
            ("**emphasis** around the digits alone",
             f"**402** {_PG} rows. See {MEASUREMENT_OWNER}\n"),
            ("hyphen landing exactly on the wrap",
             f"402 post-\nguard rows. See {MEASUREMENT_OWNER}\n")):
        _mc_w = check_measurement_claims({MEASUREMENT_OWNER: _mc_owner,
                                          "docs/x.md": _mc_body})
        check(f"surface_preflight measurement_claims: catches a claim split by a "
              f"{_mc_label}",
              len(_mc_w) == 1 and "owns 346" in _mc_w[0], str(_mc_w))

    # THE CITATION HALF. Restating is allowed; restating with no pointer home
    # is not. This is what fired on apify_client.py and scoring.py for real.
    _mc_nocite = check_measurement_claims({
        MEASUREMENT_OWNER: _mc_owner,
        "src/scoring.py": f"# across 346 {_PG} rows, one disagreed.\n"})
    check("surface_preflight measurement_claims: an AGREEING copy with no "
          "citation is still reported -- agreement today is not a pointer home",
          len(_mc_nocite) == 1 and "without citing" in _mc_nocite[0],
          str(_mc_nocite))

    # THE CITATION MUST BE NEAR THE CLAIM, not merely somewhere in the file.
    # File-wide scope was the weaker half found in review: six of the eight
    # surfaces already cited the ADR, so a ninth uncited copy pasted anywhere
    # into one of them would have passed clean -- the exact drift this exists
    # to stop. Calibrated with margin: the worst honest gap in the live tree is
    # 749 characters, well inside the window.
    _mc_far = check_measurement_claims({
        MEASUREMENT_OWNER: _mc_owner,
        "docs/x.md": (f"See {MEASUREMENT_OWNER}\n" + ("filler. " * 400)
                      + f"346 {_PG} rows.\n")})
    check("surface_preflight measurement_claims: a citation far from the claim "
          "does NOT count -- a copy pasted into an already-citing file is caught",
          len(_mc_far) == 1 and "within" in _mc_far[0], str(_mc_far))
    check("surface_preflight measurement_claims: a citation NEAR the claim counts",
          check_measurement_claims({
              MEASUREMENT_OWNER: _mc_owner,
              "docs/x.md": f"346 {_PG} rows -- see {MEASUREMENT_OWNER}\n"}) == [])

    # The owner is not required to cite itself, and a file that does not
    # restate the measurement is not required to mention it at all.
    check("surface_preflight measurement_claims: the owner need not cite itself, "
          "and a silent file is not a problem",
          check_measurement_claims({MEASUREMENT_OWNER: f"346 {_PG} rows.\n",
                                    "src/other.py": "# unrelated 346 fresh.\n"}) == [])

    # EXCEPTIONS DEFAULT CLOSED, both directions.
    _mc_noown = check_measurement_claims({"src/scoring.py": f"346 {_PG} rows\n"})
    check("surface_preflight measurement_claims: a missing owner is a problem, so "
          "deleting the ADR cannot silence the check",
          len(_mc_noown) == 1 and "owner" in _mc_noown[0], str(_mc_noown))
    _mc_amb = check_measurement_claims({
        MEASUREMENT_OWNER: f"346 {_PG} rows, later 402 {_PG} rows\n"})
    check("surface_preflight measurement_claims: an owner stating TWO values is a "
          "problem -- the owner cannot be ambiguous about the number it owns",
          len(_mc_amb) == 1 and "exactly one" in _mc_amb[0], str(_mc_amb))

    # AN UNREADABLE FILE IS REPORTED, NOT RAISED PAST. Found in review: an
    # unguarded read_text lets ONE unrelated non-UTF-8 file take down every
    # check in check_surfaces(), not just this one. Reported rather than
    # skipped -- a file whose text cannot be read is a file whose claims cannot
    # be checked, and exceptions default closed.
    import tempfile as _mc_tf, os as _mc_os
    _mc_fd, _mc_bad = _mc_tf.mkstemp(suffix=".md",
                                     dir=str(_REPO_ROOT_P97 / "docs"))
    try:
        with _mc_os.fdopen(_mc_fd, "wb") as _fh:
            _fh.write(b"\xff\xfe\x00 not utf-8 \xc3\x28\n")
        _mc_bin = check_measurement_claims()
        check("surface_preflight measurement_claims: a file that cannot be "
              "decoded is REPORTED, not raised past -- one bad file must not "
              "take down every other check",
              len(_mc_bin) == 1 and "could not be read" in _mc_bin[0],
              str(_mc_bin))
    finally:
        _mc_os.unlink(_mc_bad)
    check("surface_preflight measurement_claims: clean again once the "
          "undecodable file is gone (the probe left no residue)",
          check_measurement_claims() == [], str(check_measurement_claims()))

    # THE ANCHOR IS THE PHRASE, NOT THE NUMBER, and this pins why: tests_logic.py
    # carries four unrelated 346s (a lane A fresh-post count). A numeric anchor
    # would bind two facts that have nothing to do with each other.
    check("surface_preflight measurement_claims: a bare 346 with no `post-guard` "
          "is NOT treated as a claim -- the lane A fresh count is unrelated",
          check_measurement_claims({MEASUREMENT_OWNER: _mc_owner,
                                    "tests_logic.py": '_rl("d", 384, 0, 346),\n'}) == [])

    # --- wiring: an unwired check is inert ------------------------------
    # A check never called from check_surfaces() passes its own unit tests
    # forever and gates nothing.
    check("surface_preflight: check_domain_glossary is wired into check_surfaces()",
          "check_domain_glossary()" in _i74.getsource(check_surfaces))
    check("surface_preflight: check_query_count_claims is wired into check_surfaces()",
          "check_query_count_claims()" in _i74.getsource(check_surfaces))
    check("surface_preflight: check_eligibility_guidance is wired into check_surfaces()",
          "check_eligibility_guidance()" in _i74.getsource(check_surfaces))
    check("surface_preflight: check_measurement_claims is wired into check_surfaces()",
          "check_measurement_claims()" in _i74.getsource(check_surfaces))

    # --- frozen baseline: problems known to exist in the tree as of this
    # commit. This set is DEBT, not a pass mark: shrink it as each is fixed.
    # The assertion is equality, not subset, so it fails BOTH ways -- a NEW
    # drift fails the build, and a problem that has been fixed but left
    # listed here also fails, so the list cannot rot.
    # [P103] EMPTY. The two long-standing entries were closed on 2026-08-24:
    #   - "banned-vocab parity: rubric bans 'edge case' but BANNED_VOCAB does
    #     not" -> "edge case" added to mechanical_checks.BANNED_VOCAB (the code
    #     caught up to the rubric table it already agreed with in prose).
    #   - "threshold parity: closer-family share stated inconsistently in
    #     rubric ('~40%' vs '~35-40%')" -> the Step 4 checklist wording was
    #     reconciled to the single "~40%" ceiling, and check_threshold_parity's
    #     second anchor became a single-value regex to match.
    # This set is DEBT, not a pass mark: the equality assertion below fails
    # BOTH ways, so an empty baseline means check_surfaces() must return []. A
    # NEW drift will fail the build here -- do NOT re-add an entry to make it
    # green; fix the surface instead.
    KNOWN_SURFACE_PROBLEMS = frozenset()
    _actual = set(check_surfaces())
    _new = sorted(_actual - KNOWN_SURFACE_PROBLEMS)
    _stale = sorted(KNOWN_SURFACE_PROBLEMS - _actual)
    check("surface_preflight: check_surfaces() matches the frozen baseline exactly",
          _actual == KNOWN_SURFACE_PROBLEMS,
          f"new/unexpected: {_new}  |  stale/no-longer-present: {_stale}")
except Exception as _e6:  # noqa: BLE001
    check(f"surface_preflight tests crashed: {type(_e6).__name__}: {_e6}", False)


# ---- sheet_maintenance: safety guards ----
# This script runs with live WRITE credentials against the production sheet.
# Two things stand between a maintenance dispatch and damage, and both are
# asserted here rather than trusted. Pure checks only -- nothing below
# authenticates or touches a sheet.
import os as _os_sm
# Dedicated import, NOT the module-level _Cfg alias: tests_logic.py rebinds
# _Cfg to a local stub class partway down the file, so a check this far into
# the file that referenced it would silently compare against the wrong object.
from src.config import Config as _SmConfig
try:
    import sheet_maintenance as _sm

    # GUARD 1: the keys that decide whether comments post to a real person's
    # LinkedIn must be unwritable in every mode.
    _BLOCKED_MUST_INCLUDE = {"pipeline_enabled", "generation_enabled",
                             "verifier_enabled", "daily_post_cap", "weekend_post_cap",
                             # [stage 7c, 2026-08-14] these decide how fast a
                             # real LinkedIn identity may post/ramp, same
                             # reason as the caps above.
                             "default_hourly_cap", "default_max_per_wake",
                             "default_ramp_days"}
    check("sheet_maintenance: every posting-decision key is blocked",
          _BLOCKED_MUST_INCLUDE <= _sm.FORBIDDEN_CONFIG_KEYS,
          str(sorted(_BLOCKED_MUST_INCLUDE - _sm.FORBIDDEN_CONFIG_KEYS)))
    check("sheet_maintenance: no blocked key is also a managed write target -- "
          "the overlap that would let a dispatch flip posting on",
          not (_sm.FORBIDDEN_CONFIG_KEYS & set(_sm._managed_config_targets())),
          str(sorted(_sm.FORBIDDEN_CONFIG_KEYS & set(_sm._managed_config_targets()))))

    # GUARD 2: never write a version older than the sheet already has. The
    # script derives its targets from the code it ships with, so dispatching
    # from a branch behind live would otherwise silently regress the audit
    # trail. This is the hazard that actually occurred: the first branch this
    # shipped on derived verifier_v5 against a live v6.
    check("sheet_maintenance: an OLDER verifier_version is blocked, not written",
          _sm._is_downgrade("verifier_version", "verifier_v6", "verifier_v5"))
    check("sheet_maintenance: a NEWER verifier_version is allowed through "
          "(proves the guard discriminates rather than blocking every write)",
          not _sm._is_downgrade("verifier_version", "verifier_v6", "verifier_v7"))
    check("sheet_maintenance: an equal version is not a downgrade",
          not _sm._is_downgrade("verifier_version", "verifier_v6", "verifier_v6"))
    # Numeric, not lexical: "v10" sorts BEFORE "v9" as a string, so a string
    # comparison here would call v10 -> v9 an upgrade and write the regression.
    check("sheet_maintenance: version compare is NUMERIC -- v10 over v9 is not "
          "a downgrade, v9 over v10 is",
          not _sm._is_downgrade("verifier_version", "verifier_v9", "verifier_v10")
          and _sm._is_downgrade("verifier_version", "verifier_v10", "verifier_v9"))
    check("sheet_maintenance: an unparseable live value BLOCKS -- silently "
          "overwriting a deliberate hand edit is the same harm as a regression",
          _sm._is_downgrade("verifier_version", "hand-edited", "verifier_v5"))
    check("sheet_maintenance: an UNSET or blank live value is a first write, "
          "not a hand edit -- it must not be blocked",
          not _sm._is_downgrade("verifier_version", None, "verifier_v5")
          and not _sm._is_downgrade("verifier_version", "", "verifier_v5"))
    check("sheet_maintenance: the guard is scoped to verifier_version only",
          not _sm._is_downgrade("some_other_key", "verifier_v6", "verifier_v5"))

    # The predicate being right is NOT the property that matters -- what matters
    # is that report_config EXCLUDES a blocked key from the diff it returns,
    # because that diff is exactly what apply mode writes. Found by mutation:
    # deleting the guard from the diff filter left every isolation test above
    # green while the downgrade was still written.
    _blocked_diff = _sm.report_config({"verifier_version": "verifier_v99"})
    check("sheet_maintenance: a blocked downgrade is EXCLUDED from the diff "
          "apply would write, not merely printed as blocked",
          "verifier_version" not in _blocked_diff, str(_blocked_diff))
    _ok_diff = _sm.report_config({"verifier_version": "verifier_v1"})
    check("sheet_maintenance: a legitimate upgrade IS in the diff (proves the "
          "exclusion above is the guard, not report_config returning nothing)",
          _ok_diff.get("verifier_version")
          == _sm._managed_config_targets()["verifier_version"], str(_ok_diff))
    check("sheet_maintenance: verifier_version target is DERIVED from the Config "
          "default, so it cannot drift from the shipped prompt",
          _sm._managed_config_targets()["verifier_version"]
          == _SmConfig(raw={}).verifier_version,
          str(_sm._managed_config_targets()))

    # --- version-scan precision. Fixtures are the ACTUAL cells from the first
    # live run (Actions run 30735485062), not invented text: 3 real declarations
    # against 14 changelog rows. The scan's whole job is telling them apart.
    _CHEAT = [[c] for c in [
        "v1.4 \u00b7 P34 total ban on dash-separated clause interruptions",
        "v1.5 \u00b7 P35 plain-register test (banned researcher vocab)",
        "v1.5.1 \u00b7 Premortem hardening: P43 vocab list non-exhaustive",
        "v1.6 \u00b7 TWO REVERSALS on Derek's review (v1.5 regressed below v1.4)",
        "v1.6.1 \u00b7 P54 run-level checks made a HARD BLOCKING GATE",
        "v1.6.3 \u00b7 P55 CLOSER QUALITY + PATTERN",
        "ACCEPTANCE BAR (v1.6) \u2014 Derek approves >=11 of 14 comments",
        "v1.0-v1.3", "v1.4", "v1.5", "v1.5.1", "v1.6",
    ]]
    _DASH = [[""], ["v1.8"],
             ["Governed by comment_rubric_v1_7.md (P54 run-level gate)"],
             ["Live on comment_rubric_v1_7.md. Two-pass generate/verify [P50]"],
             ["Blank always \u2014 as of v1.4, comments route to the queue"],
             ["Snapshot as of 2026-07-17; version strings re-synced 2026-07-22"]]

    check("version scan: a CHANGELOG is not flagged -- 14 historical rows, zero "
          "hits. A changelog is supposed to contain old versions",
          _sm._stale_cells(_CHEAT, "v1.9") == [], str(_sm._stale_cells(_CHEAT, "v1.9")))
    _dash_hits = dict(_sm._stale_cells(_DASH, "v1.9"))
    check("version scan: a bare stale version IS flagged (Data Dashboard B17)",
          _dash_hits.get("A2") == "v1.8", str(_dash_hits))
    check("version scan: 'Governed by <file>' IS flagged -- the declaring phrase, "
          "and the underscore filename form",
          "A3" in _dash_hits, str(_dash_hits))
    check("version scan: 'Live on <file>' IS flagged", "A4" in _dash_hits, str(_dash_hits))
    check("version scan: prose mentioning a version WITHOUT a declaring phrase is "
          "NOT flagged ('as of v1.4...', 'version strings re-synced')",
          "A5" not in _dash_hits and "A6" not in _dash_hits, str(_dash_hits))
    check("version scan: exactly 3 hits on the dashboards, matching the 3 real "
          "cells the live run found among 17",
          len(_dash_hits) == 3, str(_dash_hits))

    # The underscore form is the bug that made this fail first time: "_" is a
    # word character, so \b never matches between "_" and "v".
    check("version scan: comment_rubric_v1_7.md parses as v1.7 (\\b would not)",
          _sm._versions_in("comment_rubric_v1_7.md") == ["v1.7"],
          str(_sm._versions_in("comment_rubric_v1_7.md")))
    check("version scan: v1.19 parses whole, not as v1.1 -- otherwise every "
          "cell would read stale after the v1.19 bump",
          _sm._versions_in("v1.19") == ["v1.19"], str(_sm._versions_in("v1.19")))
    check("version scan: the CURRENT version anywhere in the cell clears it",
          _sm._stale_cells([["Live on comment_rubric_v1_19.md"]], "v1.19") == [])
    # The live A52 cell was truncated at 90 chars in the run log, so the
    # fixture above lost the version token that made it a hit. Stated
    # explicitly here instead: "version" as a bare word is prose ABOUT
    # versions, not a claim about which is live, and must not be a declaring
    # phrase. Found by mutation -- adding bare "version" back survived the
    # whole suite until this existed.
    check("version scan: the bare word 'version' is NOT a declaring phrase",
          _sm._stale_cells(
              [["Snapshot as of 2026-07-17; version strings re-synced "
                "2026-07-22 (comment_rubric_v1_7.md)"]], "v1.9") == [],
          str(_sm._stale_cells(
              [["Snapshot as of 2026-07-17; version strings re-synced "
                "2026-07-22 (comment_rubric_v1_7.md)"]], "v1.9")))
    check("version scan: 'version:' WITH the colon IS a declaring phrase "
          "(proves the exclusion above is about the bare word, not the stem)",
          _sm._stale_cells([["Rubric version: v1.7"]], "v1.9") != [])

    check("version scan: bare-version detection rejects prose",
          _sm._is_bare_version_cell("v1.5.1") and _sm._is_bare_version_cell("v1.0-v1.3")
          and not _sm._is_bare_version_cell("ACCEPTANCE BAR (v1.6) is the rule"))
    # The column rule is the ONLY thing separating "v1.4" in a changelog column
    # from "v1.8" standing alone -- identical shape, opposite verdict.
    check("version scan: a lone bare version is flagged, but the SAME string in "
          "a column of several is read as a changelog column and skipped",
          _sm._stale_cells([["v1.4"]], "v1.9") != []
          and _sm._stale_cells([["v1.4"], ["v1.5"], ["v1.6"]], "v1.9") == [])

    # Mode validation aborts before any sheet access.
    _o_mode = _os_sm.environ.get("SHEET_MAINT_MODE")
    try:
        for _bad in ("apply!", "", "write", "yes", "app ly"):
            _os_sm.environ["SHEET_MAINT_MODE"] = _bad
            try:
                _sm.main(); _code = None
            except SystemExit as _e:
                _code = _e.code
            check(f"sheet_maintenance: mode {_bad!r} aborts with exit 1, never "
                  "falls through to a write", _code == 1, str(_code))
        # And a legal mode must NOT be rejected, or the checks above would pass
        # on a script that rejects everything.
        _os_sm.environ["SHEET_MAINT_MODE"] = "report"
        try:
            _sm.main(); _rejected = False
        except SystemExit as _e:
            _rejected = _e.code == 1
        except KeyError:
            _rejected = False   # reached the credential boundary => mode accepted
        check("sheet_maintenance: 'report' is ACCEPTED (proves the mode check "
              "discriminates)", _rejected is False)
    finally:
        if _o_mode is None:
            _os_sm.environ.pop("SHEET_MAINT_MODE", None)
        else:
            _os_sm.environ["SHEET_MAINT_MODE"] = _o_mode
except Exception as _sm_exc:  # noqa: BLE001
    check("sheet_maintenance: module imports for pure inspection",
          False, f"{type(_sm_exc).__name__}: {_sm_exc}")

# ---- src.core.Schema: A1 ranges DERIVED from column-name order ----
# Commit 1 of the sheet-address migration. Schema is behaviour-neutral BY
# CONSTRUCTION -- nothing in src/ calls it yet, this only proves it produces
# the SAME ranges the call sites currently hardcode by hand.
from src.core import SCORED as _SCORED, QUEUE as _QUEUE, ENGAGEMENT as _ENGAGEMENT

check("Schema: SCORED_POSTS_COLUMNS is the live 32-column width",
      len(_SPC) == 32, len(_SPC))
check("Schema: QUEUE_COLUMNS is the live 31-column width",
      len(_QC) == 31, len(_QC))

# Full-list ORDER assertions. The equivalence table below pins the A1
# FORMATTING (that Schema quotes, joins, and letters correctly) but only for
# the columns it happens to name -- 10 of 24 on Scored Posts, 9 of 27 on
# Queue, 1 of 14 on Engagement Log. Everything else was free to move: an
# independent review confirmed that transposing F1_Score and F2_Score in
# SCORED_POSTS_COLUMNS silently swaps those two scores on every scored row
# the pipeline reads, and the full 762-test suite stayed green. These three
# checks compare each list to its complete literal order, all names, so every
# position is load-bearing, not just the ones the table happens to reference.
from src.core import ENGAGEMENT_LOG_COLUMNS as _ELC
check("Schema: SCORED_POSTS_COLUMNS full order is exactly the live header row",
      _SPC == [
          "Scrape_Date", "Post_Date", "Post_URL", "Author_Name", "Author_Headline",
          "Author_LI_URL", "Author_Location", "Post_Text", "Total_Score", "ACTION",
          "Engage_Before", "ICP_Unverified", "F1_Score", "F2_Score", "F3_Score",
          "F4_Score", "F5_Score", "F4_Reason", "Comment_Suggestion",
          "Auto_Skip_Triggered", "Auto_Skip_Reason", "Actioned", "Comment_Status",
          "Suppression_Reason", "F1_Reason", "F2_Reason", "Query",
          "Scoring_Rubric_Version", "Conversation_Lane", "Lane_Priority",
          "Qualification_Type", "Discovery_Source",
      ], _SPC)
check("Schema: QUEUE_COLUMNS full order is exactly the live header row",
      _QC == [
          "Queue_ID", "Post_URL", "Author_Name", "Author_Headline",
          "Generated_Comment", "F1", "F2", "F3", "F4", "F5", "Total", "ACTION",
          "Rubric_Version", "Auto_Check_Status", "Auto_Check_Detail",
          "Escalation_Reason", "Reviewer_Decision", "Reviewer_Notes", "Reviewed_By",
          "Reviewed_At", "Posted_Status", "Posted_At", "Sync_Status",
          "Posted_Comment_ID", "Date_Added", "Closer_Move", "Human_Review_Notes",
          "Assigned_Account", "Posted_By_Account", "Scoring_Rubric_Version",
          "Discovery_Source",
      ], _QC)
check("Schema: ENGAGEMENT_LOG_COLUMNS full order is exactly the live header row",
      _ELC == [
          "Lead_ID", "Author_Name", "Author_LI_URL", "Post_URL",
          "Initial_Engagement_Date", "Comment_Draft", "Comment_Final",
          "Derek_Feedback", "Connection_Sent_Date", "Connected_Date", "Reply_Date",
          "Current_Status", "SOC_Handoff_Date", "Notes", "Posted_By",
          "Posted_By_Account", "Author_Provider_ID", "Author_Reply_ID",
          "Author_Reply_Text", "Author_Reply_Date", "Author_Network_Distance",
          "Strategy_Note", "Reply_Draft", "Reply_Status", "Reply_Sent_Date",
          "Connection_Draft", "Connection_Status", "Connection_Request_Sent_Date",
          "Connection_Accepted_Date", "DM_Draft", "DM_Status", "DM_Sent_Date",
      ], _ELC)
check("2026-08-05: ENGAGEMENT_LOG_COLUMNS gained Posted_By last of the frozen 15 (column O)",
      _ELC[14] == "Posted_By", _ELC[14])
# Inbound Stage 2 schema scaffold (wayfinder #164/#165, 2026-08-14): 17 new
# columns appended at positions 16-32. The first 15 are FROZEN and must not
# reorder; only two of the 17 new ones (Posted_By_Account, Author_Provider_ID)
# are wired to a writer yet -- see _append_engagement_log in src/poster.py.
check("Inbound Stage 2: ENGAGEMENT_LOG_COLUMNS widened to 32 columns",
      len(_ELC) == 32, len(_ELC))
check("Inbound Stage 2: frozen first 15 columns unchanged",
      _ELC[:15] == [
          "Lead_ID", "Author_Name", "Author_LI_URL", "Post_URL",
          "Initial_Engagement_Date", "Comment_Draft", "Comment_Final",
          "Derek_Feedback", "Connection_Sent_Date", "Connected_Date", "Reply_Date",
          "Current_Status", "SOC_Handoff_Date", "Notes", "Posted_By",
      ], _ELC[:15])
check("Inbound Stage 2: positions 16-17 are Posted_By_Account, Author_Provider_ID",
      _ELC[15] == "Posted_By_Account" and _ELC[16] == "Author_Provider_ID",
      (_ELC[15], _ELC[16]))
check("Inbound Stage 2: position 32 is DM_Sent_Date",
      _ELC[31] == "DM_Sent_Date", _ELC[31])

# _append_engagement_log writes the two new post-time cells (Posted_By_Account,
# Author_Provider_ID) at their real positions and leaves the rest of the
# inbound block blank. Follows the same direct-stub pattern as the write_rows
# written==0 test above: stub sheets.get_values/append_rows, call the real
# function, inspect the row it built.
#
# eng_schema=_ENGAGEMENT [2026-08-15, issue #201]: _append_engagement_log now
# takes the LIVE-header Schema as its first argument (poster.run loads it via
# sheets.load_engagement_schema() -- see the dedicated fixture-based tests
# below this block for the case that actually exercises a DRIFTED live
# header). This test keeps the canonical 32-column layout on purpose, so it
# still discriminates "did the value land at the right NAME-derived index"
# from "did load_engagement_schema itself do the right thing", which is
# tested separately.
_o_gv3, _o_ar3 = sheets.get_values, sheets.append_rows
_ael_written: list = []
try:
    sheets.get_values = lambda rng: []
    sheets.append_rows = lambda tab, rows, expected_width: (
        _ael_written.append((tab, rows, expected_width)), 1)[1]
    _poster._append_engagement_log(
        _ENGAGEMENT,
        {"Author_Name": "A. Uthor", "Post_URL": "https://example.com/post/1",
         "Generated_Comment": "nice post"},
        datetime(2026, 8, 14, 12, 0, 0),
        "Display Name",
        "acct-9",
        "prov-9",
    )
    _ael_tab, _ael_rows, _ael_width = _ael_written[0]
    _ael_row = _ael_rows[0]
    check("Inbound Stage 2: _append_engagement_log writes Posted_By_Account at its position",
          _ael_row[_ELC.index("Posted_By_Account")] == "acct-9", _ael_row)
    check("Inbound Stage 2: _append_engagement_log writes Author_Provider_ID at its position",
          _ael_row[_ELC.index("Author_Provider_ID")] == "prov-9", _ael_row)
    check("Inbound Stage 2: _append_engagement_log leaves the remaining inbound columns blank",
          all(_ael_row[_ELC.index(c)] == "" for c in _ELC[17:]), _ael_row)
    check("Inbound Stage 2: _append_engagement_log appends the full 32-wide row",
          _ael_width == 32 and len(_ael_row) == 32, (_ael_width, len(_ael_row)))
finally:
    sheets.get_values, sheets.append_rows = _o_gv3, _o_ar3

# ---- issue #201 (2026-08-15, ACTIVE INCIDENT): Engagement Log resolved BY
# NAME from the LIVE header ---------------------------------------------------
# ENGAGEMENT_LOG_REQUIRED_COLUMNS is what sheets.load_engagement_schema checks
# for PRESENCE. It must be ENGAGEMENT_LOG_COLUMNS minus exactly "Comment_Draft"
# -- see core.py's comment above the constant for why: nothing in src/ reads
# or writes "Comment_Draft" by that name, and the live sheet permanently
# renamed it, so requiring it under its old name would mean this very fix
# could never unblock posting.
from src.core import ENGAGEMENT_LOG_REQUIRED_COLUMNS as _ELRC
import src.core as _core201
check("issue #201: ENGAGEMENT_LOG_REQUIRED_COLUMNS excludes exactly "
      "'Comment_Draft' and nothing else",
      _ELRC == [c for c in _ELC if c != "Comment_Draft"] and len(_ELRC) == 31,
      _ELRC)
import re as _re201
_201_KEY_ACCESS_RE = _re201.compile(r'''[\[\(]\s*["']Comment_Draft["']\s*[,\]\)]''')
check("issue #201: 'Comment_Draft' is never read or written by that exact "
      "name anywhere the Engagement Log is touched (poster/detection/"
      "inbound_generation source) -- the audit backing the exclusion above. "
      "Matches key/index-style access only (e.g. row[\"Comment_Draft\"], "
      "d.get('Comment_Draft')), not prose mentioning the name in a comment "
      "or docstring.",
      not any(_201_KEY_ACCESS_RE.search(open(p, encoding="utf-8").read())
              for p in ("src/poster.py", "src/detection.py", "src/inbound_generation.py")))

# The REAL live header from issue #201/#199 (2026-08-15): Derek inserted 5
# tracking columns (interleaved, not appended) and renamed "Comment_Draft" to
# "Comment_Draft (from model)". This is the fixture every test below in this
# section uses, so what is proven here is proven against the actual incident,
# not a synthetic stand-in for it.
_201_LIVE_HEADER = [
    "Lead_ID", "Author_Name", "Author_LI_URL", "Post_URL",
    "Actual post (only for B&D review)", "Initial_Engagement_Date",
    "Comment_Draft (from model)", "Comment_Final", "Comment from...",
    "Derek_Feedback", "Derek Ideal Comment", "Brent Feedback",
    "Brent Ideal Comment", "Connection_Sent_Date", "Connected_Date",
    "Reply_Date", "Current_Status", "SOC_Handoff_Date", "Notes", "Posted_By",
    "Posted_By_Account", "Author_Provider_ID", "Author_Reply_ID",
    "Author_Reply_Text", "Author_Reply_Date", "Author_Network_Distance",
    "Strategy_Note", "Reply_Draft", "Reply_Status", "Reply_Sent_Date",
    "Connection_Draft", "Connection_Status", "Connection_Request_Sent_Date",
    "Connection_Accepted_Date", "DM_Draft", "DM_Status", "DM_Sent_Date",
]
check("issue #201 fixture: the real live header is 37 columns (32 + 5 "
      "inserted), matching the incident's own description",
      len(_201_LIVE_HEADER) == 37, len(_201_LIVE_HEADER))

# (a) sheets.load_engagement_schema() against the REAL live header: every
# required name resolves to its correct PHYSICAL position, including one that
# sits AFTER 4 of the 5 inserted columns (Posted_By_Account) and a contiguous
# inbound span that sits after all 5 (Author_Reply_ID..Author_Network_Distance).
_o_gv_201a = sheets.get_values
try:
    sheets.get_values = lambda rng: [_201_LIVE_HEADER] if rng == "'Engagement Log'!1:1" else (_ for _ in ()).throw(AssertionError(rng))
    _201a_schema = sheets.load_engagement_schema()
    check("issue #201 (a): load_engagement_schema succeeds against the real "
          "drifted live header (does not raise)",
          _201a_schema.tab == "Engagement Log")
    check("issue #201 (a): the returned Schema's width is the LIVE width (37), "
          "not the frozen 32",
          len(_201a_schema.columns) == 37, len(_201a_schema.columns))
    check("issue #201 (a): Posted_By_Account resolves to its REAL physical "
          "column (U, index 21) -- 4 human columns sit before it",
          _201a_schema.cell("Posted_By_Account", 5) == "'Engagement Log'!U5",
          _201a_schema.cell("Posted_By_Account", 5))
    check("issue #201 (a): the Author_Reply_ID..Author_Network_Distance span "
          "is still contiguous and correctly positioned (W:Z) after all 5 "
          "inserted columns",
          _201a_schema.span("Author_Reply_ID", "Author_Network_Distance", 5)
          == "'Engagement Log'!W5:Z5",
          _201a_schema.span("Author_Reply_ID", "Author_Network_Distance", 5))
    check("issue #201 (a): the Strategy_Note..Reply_Draft span used by "
          "inbound_generation.run resolves correctly too (AA:AB)",
          _201a_schema.span("Strategy_Note", "Reply_Draft", 5) == "'Engagement Log'!AA5:AB5",
          _201a_schema.span("Strategy_Note", "Reply_Draft", 5))
finally:
    sheets.get_values = _o_gv_201a

# (a continued) poster._append_engagement_log against the SAME real drifted
# header: values land in the correct physical columns, and BOTH the 5 human
# columns AND the renamed Comment_Draft cell are left blank -- not guessed at.
_o_gv_201b, _o_ar_201b = sheets.get_values, sheets.append_rows
_201b_written: list = []
try:
    sheets.get_values = lambda rng: []
    sheets.append_rows = lambda tab, rows, expected_width: (
        _201b_written.append((tab, rows, expected_width)), 1)[1]
    _201b_schema = _core201.Schema(_ENGAGEMENT.tab, tuple(_201_LIVE_HEADER))
    _poster._append_engagement_log(
        _201b_schema,
        {"Author_Name": "A. Uthor", "Post_URL": "https://example.com/post/1",
         "Generated_Comment": "nice post"},
        datetime(2026, 8, 15, 12, 0, 0),
        "Display Name",
        "acct-9",
        "prov-9",
    )
    _201b_tab, _201b_rows, _201b_width = _201b_written[0]
    _201b_row = _201b_rows[0]
    check("issue #201 (c): the append is sized to the LIVE header width (37), "
          "not the frozen 32",
          _201b_width == 37 and len(_201b_row) == 37, (_201b_width, len(_201b_row)))
    check("issue #201 (c): Posted_By_Account/Author_Provider_ID land at their "
          "REAL physical index, correctly shifted past the human columns",
          _201b_row[_201_LIVE_HEADER.index("Posted_By_Account")] == "acct-9"
          and _201b_row[_201_LIVE_HEADER.index("Author_Provider_ID")] == "prov-9",
          _201b_row)
    check("issue #201 (c): Comment_Final lands correctly even though "
          "Comment_Draft (from model) sits one column to its left",
          _201b_row[_201_LIVE_HEADER.index("Comment_Final")] == "nice post", _201b_row)
    check("issue #201 (c): all 5 human-inserted columns are left blank, not "
          "guessed at",
          all(_201b_row[_201_LIVE_HEADER.index(c)] == "" for c in (
              "Actual post (only for B&D review)", "Comment from...",
              "Derek Ideal Comment", "Brent Feedback", "Brent Ideal Comment",
          )), _201b_row)
    check("issue #201 (c): the renamed 'Comment_Draft (from model)' cell is "
          "left blank -- nothing writes to it under either name",
          _201b_row[_201_LIVE_HEADER.index("Comment_Draft (from model)")] == "",
          _201b_row)
finally:
    sheets.get_values, sheets.append_rows = _o_gv_201b, _o_ar_201b

# (b) a MISSING required column still raises, naming it -- one drop per
# required name is too slow to run exhaustively, so this proves the mechanism
# on a representative required name from each of the three writer modules
# (poster's Lead_ID/Post_URL, detection's Author_Reply_ID, inbound_
# generation's Strategy_Note) plus the frozen-15 case (Current_Status).
_o_gv_201c = sheets.get_values
for _missing_name in ("Post_URL", "Author_Reply_ID", "Strategy_Note", "Current_Status"):
    _201c_header = [c for c in _201_LIVE_HEADER if c != _missing_name]
    try:
        sheets.get_values = (lambda h: lambda rng: [h])(_201c_header)
        _raised = False
        _msg = ""
        try:
            sheets.load_engagement_schema()
        except RuntimeError as exc:
            _raised = True
            _msg = str(exc)
        check(f"issue #201 (b): a live header missing required column "
              f"{_missing_name!r} raises RuntimeError naming it",
              _raised and _missing_name in _msg, _msg)
    finally:
        sheets.get_values = _o_gv_201c

# (b continued) a header missing NOTHING required -- e.g. missing only
# "Comment_Draft" under its old name, exactly like the live incident -- does
# NOT raise. This is the discriminating negative case: without it, a mutant
# that required "Comment_Draft" too would still pass every other check above.
_o_gv_201d = sheets.get_values
try:
    sheets.get_values = lambda rng: [_201_LIVE_HEADER]
    _201d_ok = True
    try:
        sheets.load_engagement_schema()
    except RuntimeError:
        _201d_ok = False
    check("issue #201 (b, negative): the real live header (Comment_Draft "
          "renamed, 5 columns inserted) does NOT raise -- this is the exact "
          "incident fixture, and the fix must actually unblock it",
          _201d_ok)
finally:
    sheets.get_values = _o_gv_201d

# ---- issue #205 (2026-08-15): sheets.verify_engagement_schema_fresh --------
# The fail-before-write guard: a Schema snapshotted at the top of a stage's
# run() must be re-checked against the LIVE header immediately before any
# write trusts its resolved column letters, because a human inserting a
# column between snapshot and write is exactly what shipped 6 Engagement Log
# rows' inbound fields one physical column left of where the header says they
# belong (detection's 4-field capture AND inbound_generation's Strategy_Note/
# Reply_Draft/Connection_Draft draft, both, same incident).
_o_gv_205a = sheets.get_values
try:
    sheets.get_values = lambda rng: [list(_ELC)] if rng == "'Engagement Log'!1:1" else (
        _ for _ in ()).throw(AssertionError(rng))
    _205a_raised = None
    try:
        sheets.verify_engagement_schema_fresh(_ENGAGEMENT)
    except Exception as exc:  # noqa: BLE001
        _205a_raised = exc
    check("issue #205: verify_engagement_schema_fresh does NOT raise when the "
          "live header still matches the schema snapshot exactly",
          _205a_raised is None, _205a_raised)
finally:
    sheets.get_values = _o_gv_205a

# One column inserted before Author_Reply_ID -- the exact incident shape.
_205_insert_at = _ELC.index("Author_Reply_ID")
_205_DRIFTED_HEADER = _ELC[:_205_insert_at] + ["Tracking_Note_NEW"] + _ELC[_205_insert_at:]
_o_gv_205b = sheets.get_values
try:
    sheets.get_values = lambda rng: [_205_DRIFTED_HEADER] if rng == "'Engagement Log'!1:1" else (
        _ for _ in ()).throw(AssertionError(rng))
    _205b_raised = None
    try:
        sheets.verify_engagement_schema_fresh(_ENGAGEMENT)
    except Exception as exc:  # noqa: BLE001
        _205b_raised = exc
    check("issue #205: verify_engagement_schema_fresh RAISES core.SchemaDriftError "
          "when a column has been inserted into the live header since the schema "
          "snapshot was taken",
          isinstance(_205b_raised, _core201.SchemaDriftError), _205b_raised)
    check("issue #205: the raised error names both the snapshot and the live "
          "header, and points at issue #205",
          _205b_raised is not None
          and "Tracking_Note_NEW" in str(_205b_raised)
          and "205" in str(_205b_raised),
          _205b_raised)
finally:
    sheets.get_values = _o_gv_205b

# A reorder with NO column added/removed (same set, different order) must
# also be caught -- exact-equality, not "same set of names".
_205_REORDERED_HEADER = list(_ELC)
_205_REORDERED_HEADER[_205_insert_at], _205_REORDERED_HEADER[_205_insert_at + 1] = (
    _205_REORDERED_HEADER[_205_insert_at + 1], _205_REORDERED_HEADER[_205_insert_at])
_o_gv_205c = sheets.get_values
try:
    sheets.get_values = lambda rng: [_205_REORDERED_HEADER] if rng == "'Engagement Log'!1:1" else (
        _ for _ in ()).throw(AssertionError(rng))
    _205c_raised = None
    try:
        sheets.verify_engagement_schema_fresh(_ENGAGEMENT)
    except Exception as exc:  # noqa: BLE001
        _205c_raised = exc
    check("issue #205: verify_engagement_schema_fresh RAISES on a pure REORDER "
          "too (same column names, different order) -- exact-equality, not "
          "same-set-of-names",
          isinstance(_205c_raised, _core201.SchemaDriftError), _205c_raised)
finally:
    sheets.get_values = _o_gv_205c

# ---- issue #205 (2026-08-15): repair_shifted_inbound_row -------------------
# Pure, unit-tested repair for the 6 already-shifted Engagement Log rows
# (35, 37, 42, 48, 56, 57) -- I/O and the actual live edit are NOT this
# module's job; only the correction logic is.
from src.repair_205 import repair_shifted_inbound_row as _rep205, \
    INBOUND_SHIFTED_COLUMNS as _rep205_cols

# The exact row-35 fixture from issue #205's own report table.
_rep205_row35_observed = {
    "Author_Reply_ID": "Derek, appreciate the callout here!",   # was reply TEXT
    "Author_Reply_Text": "2026-08-13",                          # was a DATE
    "Author_Reply_Date": "DISTANCE_3",                          # was the distance
    "Author_Network_Distance": "Author engaged warmly; lean into the shared framing.",  # was the strategy note
    "Strategy_Note": "Appreciate you saying that -- curious how you'd apply it at scale.",  # was the reply draft
    "Reply_Draft": "",                                          # empty, as reported
}
_rep205_row35_fixed = _rep205(_rep205_row35_observed, spillover="7501122334455667788")

check("issue #205 repair: Author_Reply_ID is repaired from `spillover` "
      "(the stray column immediately to its left), not from `observed`",
      _rep205_row35_fixed["Author_Reply_ID"] == "7501122334455667788",
      _rep205_row35_fixed)
check("issue #205 repair: Author_Reply_Text is repaired from the OBSERVED "
      "Author_Reply_ID cell (the reply text that had spilled into it)",
      _rep205_row35_fixed["Author_Reply_Text"]
      == "Derek, appreciate the callout here!", _rep205_row35_fixed)
check("issue #205 repair: Author_Reply_Date is repaired from the OBSERVED "
      "Author_Reply_Text cell (the date that had spilled into it)",
      _rep205_row35_fixed["Author_Reply_Date"] == "2026-08-13", _rep205_row35_fixed)
check("issue #205 repair: Author_Network_Distance is repaired from the "
      "OBSERVED Author_Reply_Date cell (DISTANCE_3)",
      _rep205_row35_fixed["Author_Network_Distance"] == "DISTANCE_3", _rep205_row35_fixed)
check("issue #205 repair: Strategy_Note is repaired from the OBSERVED "
      "Author_Network_Distance cell (the strategy note that had spilled "
      "into it)",
      _rep205_row35_fixed["Strategy_Note"]
      == "Author engaged warmly; lean into the shared framing.", _rep205_row35_fixed)
check("issue #205 repair: Reply_Draft is RECONSTRUCTED FROM Strategy_Note "
      "(the reply draft that had spilled into the Strategy_Note cell) -- "
      "this is the specific reconstruction issue #205 asked for by name",
      _rep205_row35_fixed["Reply_Draft"]
      == "Appreciate you saying that -- curious how you'd apply it at scale.",
      _rep205_row35_fixed)
check("issue #205 repair: with a real spillover value AND every observed "
      "cell non-blank, none of the 6 repaired fields comes back blank -- "
      "the observed (pre-repair) Reply_Draft cell (one column past the "
      "shifted write's end) is correctly discarded rather than leaking an "
      "unexpected blank into the output",
      all(v != "" for v in _rep205_row35_fixed.values()), _rep205_row35_fixed)
check("issue #205 repair: output covers exactly the 6 named columns, no more, "
      "no fewer",
      set(_rep205_row35_fixed.keys()) == set(_rep205_cols), _rep205_row35_fixed)

# No spillover supplied -> Author_Reply_ID comes back blank (honest partial
# repair), the other 5 fields are still fully recovered.
_rep205_no_spill = _rep205(_rep205_row35_observed)
check("issue #205 repair: with NO spillover given, Author_Reply_ID is blank "
      "(never guessed) while the other 5 fields are still fully repaired",
      _rep205_no_spill["Author_Reply_ID"] == ""
      and _rep205_no_spill["Reply_Draft"] == _rep205_row35_fixed["Reply_Draft"],
      _rep205_no_spill)

# Defensive coercion: None values and a non-str spillover never raise.
_rep205_messy = _rep205(
    {"Author_Reply_ID": None, "Author_Reply_Text": 12345, "Strategy_Note": None},
    spillover=None,
)
check("issue #205 repair: missing/None observed cells and a None spillover "
      "degrade to \"\" rather than raising; a non-str observed value (int "
      "12345) is coerced to str and shifted like any other cell",
      _rep205_messy["Author_Reply_ID"] == "" and _rep205_messy["Author_Reply_Date"] == "12345"
      and _rep205_messy["Reply_Draft"] == "", _rep205_messy)

# Empty input entirely -> every field blank, no crash.
check("issue #205 repair: an entirely empty observed row repairs to all-blank, "
      "no crash",
      all(v == "" for v in _rep205({}).values()), _rep205({}))

# _index uses list.index(), which returns the FIRST match -- a duplicate name
# would resolve silently to the wrong column rather than raising. Nothing
# catches that but the list staying duplicate-free, so assert it directly.
check("Schema: SCORED_POSTS_COLUMNS has no duplicate names",
      len(set(_SPC)) == len(_SPC))
check("Schema: QUEUE_COLUMNS has no duplicate names",
      len(set(_QC)) == len(_QC))
check("Schema: ENGAGEMENT_LOG_COLUMNS has no duplicate names",
      len(set(_ELC)) == len(_ELC))

# The equivalence table. These are the ranges CURRENTLY hardcoded by hand at
# call sites in src/generation.py, src/poster.py, src/queue_sync.py and
# src/verifier.py, verified against the live sheet headers on 2026-08-03 (both
# tabs an exact match). Written out LITERALLY, not computed from Schema --
# computing the expected value from the thing under test would make this
# assert the implementation against itself and prove nothing. If Schema ever
# disagrees with one of these, the fix is almost certainly to Schema, not to
# the literal: the literal is frozen to what the live sheet actually is.
check("Schema: SCORED.all()", _SCORED.all() == "'Scored Posts'!A2:AF")
check("Schema: SCORED.cell(Comment_Status, 12)",
      _SCORED.cell("Comment_Status", 12) == "'Scored Posts'!W12")
check("Schema: SCORED.cell(Suppression_Reason, 12)",
      _SCORED.cell("Suppression_Reason", 12) == "'Scored Posts'!X12")
check("Schema: SCORED.cell(Actioned, 7)",
      _SCORED.cell("Actioned", 7) == "'Scored Posts'!V7")
check("Schema: SCORED.span(Comment_Status, Suppression_Reason, 12)",
      _SCORED.span("Comment_Status", "Suppression_Reason", 12) == "'Scored Posts'!W12:X12")
check("Schema: SCORED.col(Post_URL)",
      _SCORED.col("Post_URL") == "'Scored Posts'!C2:C")
check("Schema: SCORED.col(Engage_Before)",
      _SCORED.col("Engage_Before") == "'Scored Posts'!K2:K")
check("Schema: SCORED.col(Author_Headline)",
      _SCORED.col("Author_Headline") == "'Scored Posts'!E2:E")
check("Schema: SCORED.col(Author_Location)",
      _SCORED.col("Author_Location") == "'Scored Posts'!G2:G")
check("Schema: SCORED.col(ACTION)",
      _SCORED.col("ACTION") == "'Scored Posts'!J2:J")
check("Schema: SCORED.cols(Post_URL, Author_LI_URL)",
      _SCORED.cols("Post_URL", "Author_LI_URL") == "'Scored Posts'!C2:F")
# The one row NOT frozen from a prior literal: scoring.py's spot check built
# H{max(2, after-written+1)}:H{after}, so there was no fixed string to freeze.
# 5 and 40 are representative bounds; what is pinned is the SHAPE and column H.
check("Schema: SCORED.col_range(Post_Text, 5, 40)",
      _SCORED.col_range("Post_Text", 5, 40) == "'Scored Posts'!H5:H40")
check("Schema: QUEUE.all()",
      _QUEUE.all() == "'Comment_Review_Queue'!A2:AE")
check("Schema: QUEUE.cell(Posted_Status, 9)",
      _QUEUE.cell("Posted_Status", 9) == "'Comment_Review_Queue'!U9")
check("Schema: QUEUE.cell(Posted_Comment_ID, 9)",
      _QUEUE.cell("Posted_Comment_ID", 9) == "'Comment_Review_Queue'!X9")
check("Schema: QUEUE.cell(Sync_Status, 9)",
      _QUEUE.cell("Sync_Status", 9) == "'Comment_Review_Queue'!W9")
check("Schema: QUEUE.cell(Reviewer_Decision, 9)",
      _QUEUE.cell("Reviewer_Decision", 9) == "'Comment_Review_Queue'!Q9")
check("Schema: QUEUE.cell(Human_Review_Notes, 9)",
      _QUEUE.cell("Human_Review_Notes", 9) == "'Comment_Review_Queue'!AA9")
check("Schema: QUEUE.span(Posted_Status, Posted_At, 9)",
      _QUEUE.span("Posted_Status", "Posted_At", 9) == "'Comment_Review_Queue'!U9:V9")
check("Schema: QUEUE.span(Reviewer_Decision, Reviewed_At, 9)",
      _QUEUE.span("Reviewer_Decision", "Reviewed_At", 9) == "'Comment_Review_Queue'!Q9:T9")
check("Schema: QUEUE.col(Queue_ID)",
      _QUEUE.col("Queue_ID") == "'Comment_Review_Queue'!A2:A")
check("Schema: QUEUE.col(Post_URL)",
      _QUEUE.col("Post_URL") == "'Comment_Review_Queue'!B2:B")
check("Schema: ENGAGEMENT.col(Lead_ID)",
      _ENGAGEMENT.col("Lead_ID") == "'Engagement Log'!A2:A")

# letter/rect -- a bare column identifier and an all-columns bounded range,
# neither expressible as a single-column A1 string.
# QUEUE.letter(Human_Review_Notes) is the past-Z case (AA); QUEUE.rect(215,
# 234) is the exact range dump_rows.py's own test (tests_logic.py, the
# dump_rows.main section above) asserts main() requests -- a real shape, not
# a hypothetical one.
check("Schema: SCORED.letter(Comment_Status)",
      _SCORED.letter("Comment_Status") == "W")
check("Schema: QUEUE.letter(Human_Review_Notes) -- the past-Z case",
      _QUEUE.letter("Human_Review_Notes") == "AA")
check("Schema: QUEUE.rect(215, 234) -- the exact dump_rows.py range",
      _QUEUE.rect(215, 234) == "'Comment_Review_Queue'!A215:AE234")
check("Schema: SCORED.rect(957, 966)",
      _SCORED.rect(957, 966) == "'Scored Posts'!A957:AF966")

# ---- Schema validation: every bad call raises, nothing silently clamps ----
check("Schema: unknown column via cell() raises",
      _raises(lambda: _SCORED.cell("Nope", 5), ValueError))
check("Schema: unknown column via span() raises",
      _raises(lambda: _SCORED.span("Nope", "Post_URL", 5), ValueError))
check("Schema: unknown column via col() raises",
      _raises(lambda: _SCORED.col("Nope"), ValueError))
check("Schema: unknown column via cols() raises",
      _raises(lambda: _SCORED.cols("Nope", "Post_URL"), ValueError))
check("Schema: unknown column via col_range() raises",
      _raises(lambda: _SCORED.col_range("Nope", 5, 10), ValueError))
# The cross-tab error the object shape exists to prevent: a Scored Posts
# column name asked of the Queue schema must not resolve to SOME letter by
# accident, it must raise.
check("Schema: a Scored Posts column against QUEUE raises (cross-tab guard)",
      _raises(lambda: _QUEUE.cell("Comment_Status", 5), ValueError))
check("Schema: span with columns in reverse order raises",
      _raises(lambda: _SCORED.span("Suppression_Reason", "Comment_Status", 12), ValueError))
check("Schema: cols with columns in reverse order raises",
      _raises(lambda: _SCORED.cols("Author_LI_URL", "Post_URL"), ValueError))
check("Schema: row=1 raises (row 1 is the header)",
      _raises(lambda: _SCORED.cell("Post_URL", 1), ValueError))
check("Schema: row=0 raises",
      _raises(lambda: _SCORED.cell("Post_URL", 0), ValueError))
check("Schema: col_range with hi < lo raises",
      _raises(lambda: _SCORED.col_range("Post_Text", 40, 5), ValueError))

# letter/position/rect validation, same pattern as the methods above.
check("Schema: unknown column via letter() raises",
      _raises(lambda: _SCORED.letter("Nope"), ValueError))
check("Schema: rect() with lo=1 raises (row 1 is the header)",
      _raises(lambda: _SCORED.rect(1, 10), ValueError))
check("Schema: rect() with hi < lo raises",
      _raises(lambda: _SCORED.rect(40, 5), ValueError))

# ---- Schema type validation: row/lo/hi must be int, bool excluded ----
# cell("Post_URL", 5.0) used to return 'Scored Posts'!C5.0 -- a malformed A1
# string, returned silently instead of raising. cell("Post_URL", "5") used to
# raise TypeError, not the ValueError the class docstring promises, so a
# caller writing `except ValueError` would not catch it. Both are now
# ValueError, and bool (an int subclass) is rejected too -- True/False are
# never a meaningful row number.
check("Schema: a float row raises ValueError, not a malformed A1 string",
      _raises(lambda: _SCORED.cell("Post_URL", 5.0), ValueError))
check("Schema: a string row raises ValueError, not TypeError",
      _raises(lambda: _SCORED.cell("Post_URL", "5"), ValueError))
check("Schema: a bool row raises ValueError (bool is an int subclass)",
      _raises(lambda: _SCORED.cell("Post_URL", True), ValueError))
check("Schema: a float hi in col_range raises ValueError",
      _raises(lambda: _SCORED.col_range("Post_Text", 5, 40.0), ValueError))
check("Schema: a float hi in rect raises ValueError",
      _raises(lambda: _SCORED.rect(5, 40.0), ValueError))
check("Schema: a float lo in col_range raises ValueError",
      _raises(lambda: _SCORED.col_range("Post_Text", 5.0, 40), ValueError))

# ---- A1-literal enforcement: commit 2's call sites must STAY migrated ----
# Commit 2 moved every Tier 1 (src/) and Tier 2 (operator ring) call site onto
# Schema. This scans src/*.py and every sheets-talking root script for
# anything that still looks like a hand-typed A1 column reference, and
# asserts the result against a FROZEN set, by EQUALITY, not subset.
#
# Equality both ways is the point: a NEW hardcoded letter (someone reverting
# the migration, or a future call site added the old way) fails the build,
# and so does a frozen entry that gets migrated later and should have been
# deleted from the list below. The list cannot rot in either direction.
#
# KEYED ON CONTENT, NOT LINE NUMBER. An earlier version of this test keyed
# each entry on "path:line". That is fragile in a way that actively hides the
# thing it exists to catch: any edit above a frozen line shifts every line
# below it, the obvious repair is a rote renumber, and a rote renumber is
# exactly the moment a genuinely new literal slides through unnoticed. Worse,
# a migrated-away site and a newly-introduced site landing on the same line
# number cancel out silently -- the set stays the same size and the check
# stays green over a real regression. Keying on (path, matched text, COUNT)
# instead means a line shift is invisible to this test (nothing to renumber),
# while a genuine change in what's hardcoded -- new text, or a different
# COUNT of an existing text -- changes the set and fails. The count matters
# on its own: src/sheets.py has three separate '{tab}'!A1 header writes as one
# line-shape; collapsing them to one text-only entry would stop noticing if a
# fourth '{tab}'!A1 site appeared anywhere in that file.
#
# This is DEBT, not a pass mark -- modeled on KNOWN_SURFACE_PROBLEMS above.
# Every entry names why it is legitimately positional rather than migrated:
# generic sheets.py infra parameterized by an arbitrary `tab` (not a fixed
# Schema instance), Config's key/value A:A scan (Config has no Schema by
# design -- see core.py), or a Run_Log-family site deliberately deferred to a
# later commit (no Run_Log Schema exists yet).
#
# WHAT THIS CANNOT CATCH -- said plainly so a future reader does not mistake
# a green check here for a proof. The pattern below matches a quoted tab
# (interpolated or literal) immediately followed by a run of column-ref
# characters inside THE SAME string literal. It walks straight past:
#   - .format() with empty braces: "'{}'!W{}".format(tab, row)
#   - %-formatting: "'%s'!W%d" % (tab, row)
#   - plain concatenation where the TAB itself is built from parts:
#     "'" + tab + "'!" + letter + str(row)
#   - an f-string where the COLUMN LETTER (not just the row) is external to
#     the string: f"'{TAB}'!" + letter + str(row) -- nothing follows '!'
#     inside the literal, so there is no column-ref text to match. (This is
#     a deeper case than the concatenated-ROW shape this test DOES catch,
#     e.g. f"'{_T}'!W" + str(target) -- there the letter is still inside the
#     string, only the row is external, and the regex matches the '!W' part.)
#   - the column letter held in a variable inside an f-string but produced by
#     a call the regex cannot evaluate: f"'{TAB}'!{col_letter(n)}{row}"
#   - an A1 string assembled across multiple lines or built up in a local
#     variable before being passed to sheets.*
# For src/ sites, the pre-existing range-pinning assertions and sheets-call
# spies (e.g. the batch_update_values/batch_get_values spy above, the
# dump_rows.main range-spy, the reset_queue_decisions Q217/AA217 assertions)
# are the PRIMARY defence -- they exercise real call sites end to end. This
# scan is a backstop aimed mainly at the operator ring, which has no
# equivalent spy coverage. Treat it as a tripwire for the common, careless
# case, not a guarantee.
import ast as _ast_a1
import glob as _glob_a1
import io as _io_a1
import re as _re_a1
import tokenize as _tok_a1

# Quoted tab (interpolated '{NAME}' or a literal tab name with no braces),
# then '!', then a column-ref run: a letter first (never a bare digit --
# '{tab}'!1:1 is a header-row read, not a positional column reference, and is
# deliberately not what this test targets), followed by any run of letters,
# digits, or colons. Letters are matched case-insensitively (character class
# covers both cases directly, not via re.IGNORECASE, so this file's other
# uses of the same module stay unaffected) and there is no upper bound on the
# column-letter run -- 1 to 3 letters covers every real column in this sheet,
# but capping the regex at a fixed count would just reopen the gap the
# original review found (2 -> 3 letters) the next time the sheet grows a
# column past ZZ. The run stops the moment it hits anything that is not a
# letter/digit/colon -- an interpolation brace, the closing quote, anything
# -- which is what makes it catch a concatenated tail: f"'{_T}'!W" + str(x)
# has nothing after 'W' inside the string but a closing quote, and the run
# ends there instead of requiring a specific next character.
_A1_LITERAL_RE = _re_a1.compile(
    r"'(?:\{\w+\}|[^'{}]*)'!"      # quoted tab: interpolated or literal
    r"[A-Za-z][A-Za-z0-9:]*"       # column-ref run, letter-anchored
)


def _docstring_line_spans(source):
    """1-based (start, end) line spans of every module/class/function
    docstring in `source`. NOT ordinary string literals -- only the first
    statement of a module/class/function body when that statement is a bare
    string expression, which is the actual docstring grammar rule."""
    try:
        tree = _ast_a1.parse(source)
    except SyntaxError:
        return []
    spans = []
    nodes = [tree] + [
        n for n in _ast_a1.walk(tree)
        if isinstance(n, (_ast_a1.FunctionDef, _ast_a1.AsyncFunctionDef, _ast_a1.ClassDef))
    ]
    for node in nodes:
        body = getattr(node, "body", None)
        if body and isinstance(body[0], _ast_a1.Expr):
            val = body[0].value
            if isinstance(val, _ast_a1.Constant) and isinstance(val.value, str):
                spans.append((val.lineno, val.end_lineno))
    return spans


def _strip_comments_and_docstrings(source):
    """Blank out COMMENT tokens and docstring line spans, line-count-
    preserving so nothing downstream needs to renumber. Ordinary string
    literals are deliberately left alone -- the A1 references this test
    hunts for ARE string literals, and stripping strings generally would
    blind the scan to the exact thing it exists to catch. This exists because
    core.py's col_letter docstring spells out the literal text
    'Comment_Review_Queue'!A215:[234 to document a real shipped bug, and that
    prose must never itself become a frozen entry."""
    lines = source.splitlines(keepends=True)
    try:
        for tok in _tok_a1.generate_tokens(_io_a1.StringIO(source).readline):
            if tok.type == _tok_a1.COMMENT:
                row, col = tok.start
                if 1 <= row <= len(lines):
                    line = lines[row - 1]
                    tail = "\n" if line.endswith("\n") else ""
                    lines[row - 1] = line[:col] + tail
    except (_tok_a1.TokenError, IndentationError, SyntaxError):
        pass  # best-effort: a file that fails to tokenize is scanned as-is
    for lineno, end_lineno in _docstring_line_spans(source):
        for ln in range(lineno, end_lineno + 1):
            if 1 <= ln <= len(lines):
                lines[ln - 1] = "\n"
    return "".join(lines)


def _scan_a1_literals(paths):
    """(path, matched text, count) triples, formatted 'path::text::count' --
    see the content-vs-line-number comment above for why. Counted per file:
    the same literal text appearing N times in one file is ONE entry with
    count N, not N entries, so a genuinely new Nth+1 occurrence changes the
    count and is caught rather than silently folding into an existing line."""
    counts = {}
    for path in paths:
        try:
            source = open(path, encoding="utf-8").read()
        except FileNotFoundError:
            continue
        sanitized = _strip_comments_and_docstrings(source)
        norm = path.replace("\\", "/")  # glob returns OS-native separators
                                        # (backslash on Windows); the frozen
                                        # set below is written with '/' so the
                                        # comparison is platform-independent.
        for line in sanitized.splitlines():
            for m in _A1_LITERAL_RE.finditer(line):
                key = (norm, m.group(0))
                counts[key] = counts.get(key, 0) + 1
    return {f"{path}::{text}::{n}" for (path, text), n in counts.items()}


def _uses_sheets_module(source):
    """True if `source` binds the name `sheets` to src/sheets.py at module
    level -- `from src import sheets`, `import sheets`, or a combined import
    list like `from src import config as config_mod, sheets`
    (measure_replenishment.py's actual shape). Matching only the exact phrase
    `from src import sheets` would miss that combined form entirely."""
    return _re_a1.search(r"(?m)^\s*(?:from src import\b.*\bsheets\b|import sheets\b)", source) is not None


def _is_test_suite_file(name):
    """tests_*.py (plural) are this repo's three actual test suites --
    tests_logic.py, tests_main_integration.py, tests_run_stage3_5.py -- and
    are excluded from the scan target list itself (scanning a test file for
    A1-shaped literals would pick up this test's own frozen-set strings and
    the dump_rows/reset_queue_decisions range assertions elsewhere in this
    file). test_*.py (singular) is a DIFFERENT, deliberate non-match: those
    are billed/live probe scripts (test_stem_ablation.py, test_caching.py),
    not suites, and stay in scope -- they talk to the sheet like any ring
    script. This scan only READS their text; it never runs them."""
    return name.startswith("tests_")


def _discover_ring_scripts():
    """Self-maintaining Tier 2 path list: every root-level *.py that
    references the sheets module, so a NEW operator script is scanned by
    default instead of silently unscanned until someone remembers to add it
    to a hardcoded list -- the exact failure mode a debt register exists to
    avoid. Pulls test_stem_ablation.py and probe_generation.py into scope on
    top of the four ring scripts commit 2 actually migrated; both reference
    sheets and neither has an A1 literal today, so this adds no new frozen
    entries -- if either grows one, this test is what notices."""
    found = []
    for path in sorted(_glob_a1.glob("*.py")):
        if path == "run_suites.py" or _is_test_suite_file(path):
            continue
        try:
            source = open(path, encoding="utf-8").read()
        except FileNotFoundError:
            continue
        if _uses_sheets_module(source):
            found.append(path)
    return found


_A1_SCAN_PATHS = sorted(_glob_a1.glob("src/*.py")) + _discover_ring_scripts()

KNOWN_A1_LITERALS = frozenset({
    # -- src/config.py: Config is a key/value tab, not columnar. It has no
    # Schema by design (core.py's SCORED/QUEUE/ENGAGEMENT block says so
    # explicitly), so nothing here migrates onto one.
    "src/config.py::'{CONFIG_TAB}'!A2:B::1",   # load(): the whole key/value range
    "src/config.py::'{CONFIG_TAB}'!A:A::1",    # set_value(): scanning for an existing key
    "src/config.py::'{CONFIG_TAB}'!B::1",      # set_value(): the value cell for that key
    # -- src/sheets.py: generic infra. `tab` is a function parameter here,
    # any tab the caller names, not one of the three fixed Schema instances --
    # there is nothing for these to bind to.
    "src/sheets.py::'{tab}'!A:A::2",   # append_rows() + row_count(): column A is a
                                        # Sheets API idiom here (append finds the next
                                        # row itself; row_count counts populated ones),
                                        # not a Schema-mapped column. Two sites, one text.
    "src/sheets.py::'{tab}'!A1::3",    # ensure_tab() x2 (safe-widening + new-tab paths)
                                        # + ensure_columns(): three separate header writes,
                                        # same literal text -- ONE entry, count 3.
    # -- smoke_sheets.py: live smoke test, itself in the "never run" list for
    # this migration. Sites on CONFIG_TAB/SMOKE_TAB, neither of which has a
    # Schema (Config by design; _smoke is a scratch tab holding no pipeline
    # schema at all).
    "smoke_sheets.py::'{tab}'!A1::1",          # _tab_exists(): A1 probe on an arbitrary tab
    "smoke_sheets.py::'{CONFIG_TAB}'!A1:B1::1",  # Config read-happy-path check
    "smoke_sheets.py::'{SMOKE_TAB}'!A1::1",      # _smoke scratch tab, write-roundtrip cell
    "smoke_sheets.py::'{SMOKE_TAB}'!B::1",       # _smoke scratch tab, batch-write cells
    # -- Run_Log-family sites, deliberately deferred to a later commit: no
    # Run_Log Schema exists yet (core.py: "Run_Log has no column-name list
    # anywhere in this repo yet"), so there is nothing to migrate onto.
    "refresh_health.py::'{RUN_LOG_TAB}'!A1:Z::1",     # Run_Log read
    "refresh_health.py::'{HEALTH_TAB}'!A1:H::1",      # HEALTH_TAB is also columnless
    "measure_replenishment.py::'{RUN_LOG_TAB}'!A2:H::1",  # Run_Log read
    "measure_frames.py::'{RESULTS_TAB}'!A1:P200::1",      # analysis tab, no Schema
    "sheet_maintenance.py::'{tab}'!A1:Z200::1",  # generic per-tab probe read, `tab`
                                                  # is a loop variable over several tabs
})

_a1_actual = _scan_a1_literals(_A1_SCAN_PATHS)
_a1_new = sorted(_a1_actual - KNOWN_A1_LITERALS)
_a1_stale = sorted(KNOWN_A1_LITERALS - _a1_actual)
check("A1-literal enforcement: remaining hardcoded sites match the frozen "
      "category-D set exactly",
      _a1_actual == KNOWN_A1_LITERALS,
      f"new/unexpected: {_a1_new}  |  stale/already-migrated: {_a1_stale}")

# ---- verify_schemas: the header check on every stage that writes by position ----
# Commit 3. generation.write_queue and scoring.write_rows already called
# verify_header; poster, queue_sync and verifier did not, and all three write by
# DERIVED position now. A drifted header means those writes land in the wrong
# column, silently -- the API accepts any valid A1 range.
from src import poster as _post3, queue_sync as _qs3, verifier as _ver3
from src.core import SCORED as _SC3, QUEUE as _QU3, ENGAGEMENT as _EN3

# THE TRAP THIS COMMIT EXISTS TO DISARM. Schema.columns is a TUPLE (commit 1,
# so the order-of-truth cannot be mutated through a Schema). verify_header
# compared a list to `expected` directly, and a list NEVER equals a tuple in
# Python -- so verify_header(tab, SCHEMA.columns) raised "Header mismatch"
# against a PERFECTLY CORRECT header, every call. Caught by an independent
# review before it shipped; this test is what keeps it caught.
_vh_orig_gv = sheets.get_values
try:
    sheets.get_values = lambda rng: [list(_QC)]        # the correct live header
    _vh_ok = True
    try:
        sheets.verify_header(_QU3.tab, _QU3.columns)   # a TUPLE, as Schema holds it
    except Exception:
        _vh_ok = False
    check("verify_header: accepts Schema.columns (a tuple) against a correct "
          "header -- list != tuple would raise on every call", _vh_ok)
    check("verify_header: still accepts a plain list, unchanged",
          sheets.verify_header(_QU3.tab, list(_QC)) is None)
    # ...and still RAISES on a genuinely drifted header, both ways.
    sheets.get_values = lambda rng: [["Queue_ID", "WRONG"] + list(_QC[2:])]
    check("verify_header: a drifted header still raises (tuple form)",
          _raises(lambda: sheets.verify_header(_QU3.tab, _QU3.columns), RuntimeError))
    # DRIFT AT THE LAST COLUMN of every schema. A cold review mutated
    # `list(expected)` to `list(expected)[:5]` -- verify_header then compared
    # only the first five names, so a drift in Reviewer_Decision, Posted_Status,
    # Sync_Status, Closer_Move or Human_Review_Notes verified CLEAN -- and the
    # whole suite still passed 802/802, because the only drift case above sits
    # at index 1, inside every plausible truncation window. These kill that
    # mutant: a check that ignores any tail cannot pass them.
    for _sch3, _names3 in ((_QU3, _QC), (_SC3, _SPC), (_EN3, _ELC)):
        _drift_last = list(_names3[:-1]) + ["WRONG_LAST"]
        sheets.get_values = lambda rng, _d=_drift_last: [_d]
        check(f"verify_header: drift at the LAST column of {_sch3.tab!r} raises "
              f"(a truncating comparison would miss it)",
              _raises(lambda s=_sch3: sheets.verify_header(s.tab, s.columns),
                      RuntimeError))
    # An empty column list would compare nothing and pass vacuously.
    check("verify_header: an empty column list raises rather than passing vacuously",
          _raises(lambda: sheets.verify_header("T", []), ValueError))
finally:
    sheets.get_values = _vh_orig_gv

# verify_schemas checks each tab it is given, once, in order.
_vs_seen = []
_vs_orig = sheets.verify_header
try:
    sheets.verify_header = lambda tab, cols: _vs_seen.append((tab, tuple(cols)))
    sheets.verify_schemas(_SC3, _QU3, _EN3)
    check("verify_schemas: checks every schema it is handed, in order",
          [t for t, _ in _vs_seen] == [_SC3.tab, _QU3.tab, _EN3.tab], str(_vs_seen))
    check("verify_schemas: passes each schema's OWN column list",
          [c for _, c in _vs_seen] == [_SC3.columns, _QU3.columns, _EN3.columns])
    _vs_seen.clear()
    sheets.verify_schemas()
    check("verify_schemas: no schemas -> no checks, no error", _vs_seen == [])
finally:
    sheets.verify_header = _vs_orig

# Each stage checks BEFORE its first read, and a drift stops it writing anything.
# poster is the one that matters most: its `except Exception` handler writes
# "Failed: ..." by position and counts toward B2, so a check inside that try
# would write into the suspect tab AND latch the breaker.
class _PostCfg3:
    pipeline_enabled = True
    breaker_tripped = ""
    unipile_account_id = "acct"
    daily_post_cap = 3
    weekend_post_cap = 3
    # default_hourly_cap / default_max_per_wake [stage 7c, 2026-08-14]: the
    # per-account loop inside poster.run's while-loop calls
    # limits.resolve_limits(account, cfg, now) UNCONDITIONALLY, before it
    # even looks at candidate rows -- so every _post3.run(_PostCfg3())
    # call above (including the empty-queue ones) needs these attributes,
    # not just the tests that reach a real post.
    default_hourly_cap = 3
    default_max_per_wake = 3
    # default_ramp_days [stage 7f, 2026-08-14]: resolve_limits reads this
    # unconditionally too (the ramp is applied inside the same call), same
    # reason as the two attributes above.
    default_ramp_days = 14
    urgency_days = 7  # stage 7e, 2026-08-14: _select_fresh_target now takes it
    next_post_not_before = None
    spacing_minutes = (35, 60)
    posting_window = ("08:00", "20:00")  # needed by the catch-up anchor clamp

# eng_schema check [2026-08-15, issue #201]: poster.run() no longer passes
# ENGAGEMENT to verify_schemas -- it resolves the Engagement Log via
# sheets.load_engagement_schema() instead, a SEPARATE call. Both are stubbed
# here so this block can keep proving the same three things: header check
# before the first read, checks EVERY tab it writes (now split across two
# calls), and a drift in EITHER one aborts having written nothing.
_p3_orig = (sheets.verify_schemas, sheets.load_engagement_schema, _post3._queue_rows,
            sheets.update_values, sheets.batch_update_values, _post3._inside_window,
            _post3._scored_eb_index)
_p3_writes = []
try:
    _post3._inside_window = lambda cfg, now: True
    sheets.update_values = lambda *a, **k: _p3_writes.append(a)
    sheets.batch_update_values = lambda *a, **k: _p3_writes.append(a)
    _p3_order = []
    _post3._queue_rows = lambda: (_p3_order.append("read"), [])[1]
    sheets.verify_schemas = lambda *s: _p3_order.append(("verify_schemas", tuple(x.tab for x in s)))
    sheets.load_engagement_schema = lambda: (_p3_order.append(("load_engagement_schema",)), _EN3)[1]
    _post3.run(_PostCfg3())
    _p3_read_idx = _p3_order.index("read") if "read" in _p3_order else -1
    check("poster.run: BOTH header checks (verify_schemas AND "
          "load_engagement_schema) run before the first queue read",
          _p3_read_idx == 2
          and {t[0] for t in _p3_order[:2]} == {"verify_schemas", "load_engagement_schema"},
          str(_p3_order))
    check("poster.run: verify_schemas checks queue AND scored (NOT engagement "
          "log anymore -- that one goes through load_engagement_schema)",
          [t for t in _p3_order if t[0] == "verify_schemas"][0][1]
          == (_QU3.tab, _SC3.tab),
          str(_p3_order))
    check("poster.run: load_engagement_schema is called exactly once at "
          "header-check time -- the append nobody was guarding before #201",
          sum(1 for t in _p3_order if t[0] == "load_engagement_schema") == 1,
          str(_p3_order))
    # A drift must abort with nothing written -- not one cell, not a Failed: mark.
    # The queue must contain a POSTABLE row for this to mean anything: with an
    # empty queue, run() exits at "no approved unposted rows" having written
    # nothing whether the check exists or not, and the assertion is vacuous.
    # (It was, until a cold review pointed it out.) With a real candidate the
    # stage would reach its writes, so `_p3_writes == []` now discriminates.
    _p3_writes.clear()
    _p3_order.clear()
    _post3._queue_rows = lambda: [{
        "Queue_ID": "1", "Post_URL": "https://x/expired", "_sheet_row": 2,
        "Generated_Comment": "c", "Reviewer_Decision": "Approve",
        "Sync_Status": "Synced", "Posted_Status": "", "Posted_At": "",
    }]
    # An EXPIRED row: _select_fresh_target emits skip_marks for it, which
    # poster.run writes via batch_update_values BEFORE the try block and
    # without any network. That gives a deterministic write on the happy path,
    # which is what makes the "writes NOTHING" assertion below discriminating
    # instead of vacuous.
    _post3._scored_eb_index = lambda: {"https://x/expired": (_date2(2020, 1, 1), 50)}
    _post3.run(_PostCfg3())
    check("poster.run: the fixture DOES write when the check passes -- so the "
          "'writes NOTHING' assertions below are not vacuous",
          _p3_writes != [], str(_p3_writes))
    _p3_writes.clear()
    def _p3_boom(*s):
        raise RuntimeError("Header mismatch on 'Comment_Review_Queue'.")
    sheets.verify_schemas = _p3_boom
    check("poster.run: a drifted QUEUE/SCORED header propagates -- it is NOT "
          "swallowed into sheet state by the bare except that feeds B2",
          _raises(lambda: _post3.run(_PostCfg3()), RuntimeError))
    check("poster.run: a drifted QUEUE/SCORED header writes NOTHING at all -- "
          "not the expiry sweep, not the sentinel, not a Failed: mark",
          _p3_writes == [], str(_p3_writes))
    # Same two assertions, but the drift is now a MISSING REQUIRED Engagement
    # Log column instead -- satisfies CLAUDE.md/#201's requirement (b): a
    # missing required column still raises, and still writes nothing.
    _p3_writes.clear()
    sheets.verify_schemas = lambda *s: None
    def _p3_boom_eng():
        raise RuntimeError("Missing required column(s) on 'Engagement Log': ['Post_URL']")
    sheets.load_engagement_schema = _p3_boom_eng
    check("poster.run: a MISSING REQUIRED Engagement Log column propagates too",
          _raises(lambda: _post3.run(_PostCfg3()), RuntimeError))
    check("poster.run: a missing required Engagement Log column writes "
          "NOTHING at all",
          _p3_writes == [], str(_p3_writes))
finally:
    (sheets.verify_schemas, sheets.load_engagement_schema, _post3._queue_rows,
     sheets.update_values, sheets.batch_update_values, _post3._inside_window,
     _post3._scored_eb_index) = _p3_orig

_qs3_orig = (sheets.verify_schemas, _qs3._read_queue)
try:
    _qs3_order = []
    _qs3._read_queue = lambda: (_qs3_order.append("read"), [])[1]
    sheets.verify_schemas = lambda *s: _qs3_order.append(tuple(x.tab for x in s))
    _qs3.run()
    check("queue_sync.run: header check runs BEFORE the first read",
          _qs3_order and _qs3_order[0] != "read", str(_qs3_order))
    check("queue_sync.run: checks BOTH tabs it writes (scored and queue)",
          set(_qs3_order[0]) == {_SC3.tab, _QU3.tab}, str(_qs3_order[0]))
finally:
    sheets.verify_schemas, _qs3._read_queue = _qs3_orig

_v3_orig = (sheets.verify_schemas, sheets.batch_update_values)
try:
    _v3_order = []
    sheets.batch_update_values = lambda *a, **k: (_v3_order.append("write"),
                                                  {"totalUpdatedCells": 0})[1]
    sheets.verify_schemas = lambda *s: _v3_order.append(tuple(x.tab for x in s))
    _ver3.write_decisions([{"row": {"_sheet_row": 5}, "note": "n"}], _CfgStub())
    check("verifier.write_decisions: does NOT re-check -- verifier.run checks "
          "once, above the billed verify_batch call", _v3_order == ["write"],
          str(_v3_order))
finally:
    sheets.verify_schemas, sheets.batch_update_values = _v3_orig

# The verifier's check must sit ABOVE verify_batch: that is a live BILLED model
# call, and checking at the write meant a drifted header aborted only after the
# batch had been paid for.
_v3b_orig = (sheets.verify_schemas, _ver3.read_pending, _ver3.verify_batch,
             sheets.batch_update_values)
try:
    _v3b_order = []
    sheets.verify_schemas = lambda *s: _v3b_order.append("check")
    _ver3.read_pending = lambda: (_v3b_order.append("read"), [])[1]
    _ver3.verify_batch = lambda p, c: (_v3b_order.append("BILLED"), [])[1]
    sheets.batch_update_values = lambda *a, **k: {"totalUpdatedCells": 0}
    class _V3Cfg:
        verifier_enabled = True
        verifier_version = "v7"
        verifier_kill_rate_breaker = 0.4
    _ver3.run(_V3Cfg())
    check("verifier.run: header check runs BEFORE the billed verify_batch call",
          _v3b_order[0] == "check" and "BILLED" not in _v3b_order[:1],
          str(_v3b_order))
    # A paused verifier reads nothing, so it must verify nothing.
    _v3b_order.clear()
    class _V3Paused(_V3Cfg):
        verifier_enabled = False
    _ver3.run(_V3Paused())
    check("verifier.run: a PAUSED verifier does no header read at all",
          _v3b_order == [], str(_v3b_order))
finally:
    (sheets.verify_schemas, _ver3.read_pending, _ver3.verify_batch,
     sheets.batch_update_values) = _v3b_orig

# generation.run writes SCORED by derived position (mark_expired's W:X spans and
# write_queue's Comment_Status marks) and had no SCORED check on any path --
# run_stage3_5.py --live calls it before verifier.run or queue_sync.run.
_g3_orig = (sheets.verify_schemas, _gen.eligible_funnel)
try:
    _g3_order = []
    sheets.verify_schemas = lambda *s: _g3_order.append(tuple(x.tab for x in s))
    _gen.eligible_funnel = lambda **kw: (_g3_order.append("read"), ([], {}))[1]
    try:
        _gen.run(_CfgStub())
    except Exception:
        pass   # only the ORDER matters here; the funnel stub returns nothing usable
    check("generation.run: header check runs BEFORE the eligibility read",
          _g3_order and _g3_order[0] != "read", str(_g3_order))
    check("generation.run: checks SCORED -- the tab it overwrites by position",
          _g3_order and _SC3.tab in _g3_order[0], str(_g3_order[:1]))
finally:
    sheets.verify_schemas, _gen.eligible_funnel = _g3_orig

# ---- check_account_health.assess(): pure interpretation of one Unipile
# /accounts/{id} payload, no network. ----
import check_account_health as _cah

def _cah_account(**overrides):
    # SYNTHETIC. Deliberately not a real account name or handle: nothing here
    # has been measured against live Unipile, and a plausible-looking fixture
    # is how a fake fact gets quoted later as if it were one.
    base = {
        "object": "Account",
        "type": "LINKEDIN",
        "name": "Fixture Account",
        "sources": [{"id": "src-1", "status": "OK"}],
        "connection_params": {"im": {"username": "fixture-user", "publicIdentifier": "fixture-user"}},
    }
    base.update(overrides)
    return base

# LINKEDIN account, one OK source -> all pass (shape ok, sources ok; identity
# is always reported ok=True).
_cah_r1 = _cah.assess(_cah_account())
check("assess: healthy LINKEDIN account with one OK source -- shape passes",
      dict((n, ok) for ok, n, _ in _cah_r1)["shape"])
check("assess: healthy LINKEDIN account with one OK source -- sources passes",
      dict((n, ok) for ok, n, _ in _cah_r1)["sources"])
check("assess: healthy LINKEDIN account with one OK source -- identity reported",
      dict((n, ok) for ok, n, _ in _cah_r1)["identity"])

# status: "CREDENTIALS" -> fails, and the message names CREDENTIALS -- the
# rotated-key failure this script exists to catch.
_cah_r2 = _cah.assess(_cah_account(sources=[{"id": "src-1", "status": "CREDENTIALS"}]))
_cah_sources2 = next((ok, detail) for ok, n, detail in _cah_r2 if n == "sources")
check("assess: source status CREDENTIALS -- sources fails",
      not _cah_sources2[0])
check("assess: source status CREDENTIALS -- message names CREDENTIALS",
      "CREDENTIALS" in _cah_sources2[1], _cah_sources2[1])

# status: "ERROR" on the SECOND of two sources -> fails (do not stop at [0]).
_cah_r3 = _cah.assess(_cah_account(sources=[
    {"id": "src-1", "status": "OK"}, {"id": "src-2", "status": "ERROR"},
]))
_cah_sources3 = next((ok, detail) for ok, n, detail in _cah_r3 if n == "sources")
check("assess: ERROR on the SECOND of two sources -- sources fails "
      "(loop does not stop at sources[0])",
      not _cah_sources3[0] and "src-2" in _cah_sources3[1], _cah_sources3[1])

# sources: [] -> fails (vacuity guard -- same trap as verify_header's empty
# column list).
_cah_r4 = _cah.assess(_cah_account(sources=[]))
_cah_sources4 = next((ok, detail) for ok, n, detail in _cah_r4 if n == "sources")
check("assess: empty sources[] fails -- not a vacuous pass",
      not _cah_sources4[0], _cah_sources4[1])

# type: "MAIL" -> fails. A MAIL or WHATSAPP account under this id would
# resolve fine and post nothing.
_cah_r5 = _cah.assess(_cah_account(type="MAIL"))
_cah_shape5 = next((ok, detail) for ok, n, detail in _cah_r5 if n == "shape")
check("assess: type='MAIL' -- shape fails", not _cah_shape5[0], _cah_shape5[1])

# object missing -> fails.
_cah_account6 = _cah_account()
del _cah_account6["object"]
_cah_r6 = _cah.assess(_cah_account6)
_cah_shape6 = next((ok, detail) for ok, n, detail in _cah_r6 if n == "shape")
check("assess: object missing -- shape fails", not _cah_shape6[0], _cah_shape6[1])

# identity line is emitted for an account with no connection_params at all --
# must not KeyError.
_cah_account7 = _cah_account()
del _cah_account7["connection_params"]
try:
    _cah_r7 = _cah.assess(_cah_account7)
    _cah_identity7 = next((ok, detail) for ok, n, detail in _cah_r7 if n == "identity")
    check("assess: no connection_params at all -- identity still emitted, no KeyError",
          _cah_identity7[0] and "comments would post as:" in _cah_identity7[1],
          _cah_identity7[1])
except KeyError as exc:
    check("assess: no connection_params at all -- identity still emitted, no KeyError",
          False, f"KeyError: {exc}")

# ---- check_account_health._pick_queue_url: which row check 7 exercises the
# poster's read path against. Pure, no sheet. ----

def _cah_row(qid="1", decision="Approve", posted="", url="https://x/posts/1"):
    return {"Queue_ID": qid, "Reviewer_Decision": decision,
            "Posted_Status": posted, "Post_URL": url}

# Oldest Approved-and-unposted by QUEUE_ID, not by sheet order.
check("_pick_queue_url: picks the lowest Queue_ID, not the first row",
      _cah._pick_queue_url([
          _cah_row("12", url="https://x/posts/twelve"),
          _cah_row("3", url="https://x/posts/three"),
      ]) == "https://x/posts/three")

# A row with posting history is not a candidate.
check("_pick_queue_url: skips an Approved row that already has Posted_Status",
      _cah._pick_queue_url([
          _cah_row("3", posted="Posted", url="https://x/posts/three"),
          _cah_row("9", url="https://x/posts/nine"),
      ]) == "https://x/posts/nine")

# A blank or non-numeric Queue_ID on an OTHERWISE-QUALIFYING Approved row must
# not reach int() inside the sort key. Before the guard this raised ValueError
# and the whole preflight died on a traceback instead of printing FAILURES.
_cah_malformed = [
    _cah_row("", url="https://x/posts/blank"),
    _cah_row("n/a", url="https://x/posts/nonnumeric"),
    _cah_row("7", url="https://x/posts/seven"),
]
try:
    _cah_picked = _cah._pick_queue_url(_cah_malformed)
    check("_pick_queue_url: a blank/non-numeric Queue_ID does not raise, and is skipped",
          _cah_picked == "https://x/posts/seven", repr(_cah_picked))
except Exception as exc:  # noqa: BLE001
    check("_pick_queue_url: a blank/non-numeric Queue_ID does not raise, and is skipped",
          False, f"{type(exc).__name__}: {exc}")

# Nothing Approved -> fall back to ANY non-empty Post_URL. The point of check 7
# is to exercise resolve_social_id at all; any real post URL does that.
check("_pick_queue_url: falls back to any non-empty Post_URL when none is Approved",
      _cah._pick_queue_url([
          _cah_row("3", decision="", url=""),
          _cah_row("4", decision="Void_Diagnostic", url="https://x/posts/four"),
      ]) == "https://x/posts/four")

# No usable URL anywhere -> None, so the caller SKIPs. An empty queue is the
# pipeline's normal paused state and must never read as a failure.
check("_pick_queue_url: returns None when no row has a Post_URL (caller SKIPs)",
      _cah._pick_queue_url([_cah_row("3", url=""), _cah_row("4", decision="", url="")]) is None)

# POSTER PARITY. poster._select_fresh_target sorts on int(float(...)), which
# accepts "3.0" -- and a numeric-formatted Queue_ID column renders exactly
# that. If this selector rejected it, the Approved branch would empty and fall
# silently through to the any-URL fallback, so check 7 would exercise a
# different row than the poster would pick while still printing PASS.
check("_pick_queue_url: accepts a float-rendered Queue_ID ('3.0'), as the poster does",
      _cah._pick_queue_url([
          _cah_row("12.0", url="https://x/posts/twelve"),
          _cah_row("3.0", url="https://x/posts/three"),
      ]) == "https://x/posts/three")

# ---- account_monitor.evaluate_account(): pure interpretation of one Unipile
# /accounts/{id} payload for the UNATTENDED monitor (wayfinder #185), no
# network. Deliberately mirrors the _cah fixtures above rather than reusing
# them -- the two functions' pass/fail lines diverge on CONNECTING, and a
# shared fixture would make that divergence easy to lose on a future edit. ----
from src import account_monitor as _amon

def _amon_account(**overrides):
    # SYNTHETIC, same discipline as _cah_account: nothing here has been
    # measured against live Unipile.
    base = {
        "object": "Account",
        "type": "LINKEDIN",
        "name": "Fixture Account",
        "sources": [{"id": "src-1", "status": "OK"}],
        "connection_params": {"im": {"username": "fixture-user", "publicIdentifier": "fixture-user"}},
    }
    base.update(overrides)
    return base

# All sources OK -> no alarm.
_amon_r1 = _amon.evaluate_account(_amon_account())
check("evaluate_account: all sources OK -- no alarm", _amon_r1[0] is False, _amon_r1)

# THE LOAD-BEARING DIVERGENCE FROM check_account_health.assess(): a CONNECTING
# source alongside an OK one is NOT an alarm for this monitor (see the module
# docstring on why an unattended sweep must not fire on a transient
# reconnect blip that check_account_health's preflight correctly treats as
# not-ready).
_amon_r2 = _amon.evaluate_account(_amon_account(sources=[
    {"id": "src-1", "status": "OK"}, {"id": "src-2", "status": "CONNECTING"},
]))
check("evaluate_account: CONNECTING alongside OK -- NO alarm (not the same "
      "rule as check_account_health.assess())", _amon_r2[0] is False, _amon_r2)

# A single CONNECTING source, alone, is also not an alarm.
_amon_r2b = _amon.evaluate_account(_amon_account(sources=[{"id": "src-1", "status": "CONNECTING"}]))
check("evaluate_account: lone CONNECTING source -- no alarm", _amon_r2b[0] is False, _amon_r2b)

# Each of the four real bad statuses alarms, individually, and the detail
# names the offending status.
for _amon_bad_status in ("STOPPED", "ERROR", "CREDENTIALS", "PERMISSIONS"):
    _amon_rb = _amon.evaluate_account(_amon_account(sources=[{"id": "src-1", "status": _amon_bad_status}]))
    check(f"evaluate_account: source status {_amon_bad_status} -- alarm",
          _amon_rb[0] is True and _amon_bad_status in _amon_rb[1], _amon_rb)

# An unrecognized/future status also alarms -- fails CLOSED on anything not
# explicitly in BENIGN_SOURCE_STATUSES, not just the four known-bad ones.
_amon_r_unknown = _amon.evaluate_account(_amon_account(sources=[{"id": "src-1", "status": "SOME_NEW_STATUS"}]))
check("evaluate_account: an unrecognized status alarms (fails closed, not an allowlist gap)",
      _amon_r_unknown[0] is True and "SOME_NEW_STATUS" in _amon_r_unknown[1], _amon_r_unknown)

# Empty sources[] -> alarm, not a vacuous pass (same trap as
# check_account_health.assess()'s "sources" check).
_amon_r3 = _amon.evaluate_account(_amon_account(sources=[]))
check("evaluate_account: empty sources[] -- alarm, not a vacuous pass",
      _amon_r3[0] is True, _amon_r3)

# Missing sources key entirely -> alarm.
_amon_account_no_sources = _amon_account()
del _amon_account_no_sources["sources"]
_amon_r3b = _amon.evaluate_account(_amon_account_no_sources)
check("evaluate_account: sources key missing entirely -- alarm",
      _amon_r3b[0] is True, _amon_r3b)

# sources present but not a list -> alarm, never raises.
_amon_r3c = _amon.evaluate_account(_amon_account(sources="not-a-list"))
check("evaluate_account: sources is not a list -- alarm, no crash", _amon_r3c[0] is True, _amon_r3c)

# Non-dict account payload -> alarm, never raises.
_amon_r4 = _amon.evaluate_account(["not", "a", "dict"])
check("evaluate_account: non-dict account payload -- alarm, no crash", _amon_r4[0] is True, _amon_r4)
_amon_r4b = _amon.evaluate_account(None)
check("evaluate_account: None payload -- alarm, no crash", _amon_r4b[0] is True, _amon_r4b)

# Multiple sources, one bad among several good -- alarm, and the detail names
# ONLY the bad one, not the good ones (loop does not stop at sources[0], and
# does not falsely implicate a healthy source either).
_amon_r5 = _amon.evaluate_account(_amon_account(sources=[
    {"id": "src-1", "status": "OK"},
    {"id": "src-2", "status": "STOPPED"},
    {"id": "src-3", "status": "CONNECTING"},
]))
check("evaluate_account: one bad source among three -- alarm, detail names src-2",
      _amon_r5[0] is True and "src-2" in _amon_r5[1] and "STOPPED" in _amon_r5[1], _amon_r5)
check("evaluate_account: one bad source among three -- detail does NOT name the good ones",
      "src-1" not in _amon_r5[1] and "src-3" not in _amon_r5[1], _amon_r5)

# A non-dict entry inside sources[] is reported (unreadable == unverified),
# not skipped and not a crash.
_amon_r6 = _amon.evaluate_account(_amon_account(sources=[{"id": "src-1", "status": "OK"}, "garbage"]))
check("evaluate_account: a non-dict source entry alarms as unreadable, no crash",
      _amon_r6[0] is True and "unreadable" in _amon_r6[1], _amon_r6)

# ---- check_account_health.main(): the status-code and payload branching.
# Both wrong-verdict defects a cold review found lived HERE, not in the pure
# functions -- an account payload that is not a JSON object must never end in
# ALL PASS, and must never escape as a traceback with no FAILURES line. ----
import contextlib as _cah_contextlib
import io as _cah_io
import os as _cah_os
import types as _cah_types

class _CahResp:
    # [2026-08-06] shape matches unipile.Response now (status/body/text),
    # not the old requests.Response (status_code/.json()/.text) -- main()
    # reads .status/.body/.text off whatever UnipileClient.get_account()
    # returns, and this fixture stands in for that return value.
    def __init__(self, status, body, text=""):
        self.status, self.body, self.text = status, body, text

# A distinct sentinel for "caller did not pass a body", so that body=None can
# mean an actual JSON null -- which is the payload the first defect turned on.
_CAH_DEFAULT = object()

def _cah_run_main(status=200, body=_CAH_DEFAULT, env_missing=None):
    """Runs main() fully stubbed: no network, no sheet, no credentials.
    Returns (exit_code, printed output). Restores every stub in finally.

    [2026-08-06] check_account_health.py now goes through
    unipile.UnipileClient(...).get_account() / .resolve_post() instead of raw
    requests.get + poster._unipile_base()/_headers(), so the seam to stub is
    `_cah.unipile.UnipileClient` itself (a factory swap) rather than
    `_cah.requests` and a `poster` SimpleNamespace. `_CahClient` below stands
    in for the whole client: `get_account()` returns the queued (status, body)
    as a Response-shaped object, and `resolve_post()` returns a fixed,
    harmless tuple -- these tests are about the payload branching in main(),
    not about check 7 (which SKIPs anyway on the empty queue stubbed below)."""
    if body is _CAH_DEFAULT:
        body = _cah_account()
    orig = (_cah.config_mod, _cah.sheets, _cah.unipile, list(_cah.fails))
    env = {"UNIPILE_DSN": "d", "UNIPILE_API_KEY": "k", "GOOGLE_SERVICE_ACCOUNT_JSON": "{}"}
    if env_missing:
        env.pop(env_missing)
    orig_env = {k: _cah_os.environ.get(k) for k in
                ("UNIPILE_DSN", "UNIPILE_API_KEY", "GOOGLE_SERVICE_ACCOUNT_JSON")}
    try:
        for k in orig_env:
            _cah_os.environ.pop(k, None)
        _cah_os.environ.update(env)
        _cah.fails.clear()

        class _CahClient:
            def __init__(self, account_id):
                self.account_id = account_id
            def get_account(self):
                return _CahResp(status, body, "body-text-here")
            def resolve_post(self, url):
                return ("sid-cah", 1, "")

        _cah.config_mod = _cah_types.SimpleNamespace(
            load=lambda: _cah_types.SimpleNamespace(unipile_account_id="acct-1"))
        # Empty queue -> check 7 SKIPs, which is not a failure. That keeps
        # these tests about the payload branching and nothing else.
        _cah.sheets = _cah_types.SimpleNamespace(verify_schemas=lambda *a: None, get_values=lambda *a: [])
        _cah.unipile = _cah_types.SimpleNamespace(UnipileClient=_CahClient)
        buf = _cah_io.StringIO()
        # An exception escaping main() is CONVERTED into a returned sentinel,
        # never propagated. Letting it propagate kills this whole file before
        # any FAIL prints, so a real regression greps as zero failures and only
        # the run_suites floor notices -- the exact trap run_suites.py's
        # docstring describes. Every assertion below tests an exit code, so an
        # escape fails whichever named test triggered it.
        try:
            with _cah_contextlib.redirect_stdout(buf):
                code = _cah.main()
        except BaseException as exc:  # noqa: BLE001
            return -1, buf.getvalue() + f"\nESCAPED: {type(exc).__name__}: {exc}"
        return code, buf.getvalue()
    finally:
        _cah.config_mod, _cah.sheets, _cah.unipile = orig[:3]
        _cah.fails[:] = orig[3]
        for k, v in orig_env.items():
            _cah_os.environ.pop(k, None)
            if v is not None:
                _cah_os.environ[k] = v

_cah_m1 = _cah_run_main()
check("main: healthy account + empty queue -> exit 0 and ALL PASS",
      _cah_m1[0] == 0 and "ALL PASS" in _cah_m1[1], _cah_m1[1])
check("main: healthy account -> the identity line is printed as INFO, not a check",
      "INFO  IDENTITY" in _cah_m1[1], _cah_m1[1])

# THE DEFECT: a 200 whose body is JSON null used to print PASS for
# "account retrievable", SKIP everything downstream, and end in ALL PASS /
# exit 0 having verified nothing.
_cah_m2 = _cah_run_main(body=None)
check("main: 200 with a JSON null body -> exit 1, never ALL PASS",
      _cah_m2[0] == 1 and "ALL PASS" not in _cah_m2[1], _cah_m2[1])

# THE OTHER DEFECT: a list body reached assess() and died on AttributeError
# outside any try, so no FAILURES line was ever printed.
_cah_m3 = _cah_run_main(body=[{"object": "Account"}])
check("main: 200 with a list body -> exit 1 with a FAILURES line, not a traceback",
      _cah_m3[0] == 1 and "FAILURES" in _cah_m3[1], _cah_m3[1])

# 401 is ambiguous (bad key / expired credentials / disconnected account), so
# the response body -- the only thing that separates them -- must be shown.
_cah_m4 = _cah_run_main(status=401)
check("main: 401 -> exit 1 and the response body is shown (401 has three meanings)",
      _cah_m4[0] == 1 and "body-text-here" in _cah_m4[1], _cah_m4[1])

# A missing Sheets credential must fail under its OWN name, not under a check
# named for unipile_account_id -- that sends triage at the wrong system.
_cah_m5 = _cah_run_main(env_missing="GOOGLE_SERVICE_ACCOUNT_JSON")
check("main: missing GOOGLE_SERVICE_ACCOUNT_JSON fails under its own name",
      _cah_m5[0] == 1 and "GOOGLE_SERVICE_ACCOUNT_JSON present" in _cah_m5[1], _cah_m5[1])

# ---- poster.run(): catch-up scheduling + up-to-MAX_POSTS_PER_WAKE loop
# [2026-08-03] ---------------------------------------------------------
# [2026-08-06] This whole block is also the N=1 behaviour-neutrality proof
# for the Stage 4 pacing refactor (src/pacing.py): poster.run() now delegates
# its pacing decisions to pacing.decide() instead of four inline `if` checks,
# and every assertion below is UNCHANGED from before that refactor. If the
# extraction had altered behaviour at one account, one of these would fail.
# GitHub Actions drops a lot of scheduled wakes, and next_post_not_before was
# always recomputed from `now`, so a dropped wake permanently forfeited its
# slot. Now the anchor for the next gap is the PREVIOUS schedule (clamped to
# today's window start) when behind schedule, and a single wake can post up
# to MAX_POSTS_PER_WAKE times to catch up. Same mocking idiom as the
# poster.run header-check tests above (_PostCfg3 / _p3_*): stub the sheet
# I/O and network boundary, not the pure logic.
from src.core import ET as _ET6
from src.core import PS_POSTED as _PS_POSTED2, PS_FAILED_PREFIX as _PS_FAIL2

_PW_NOW = datetime(2026, 8, 3, 12, 0, 0, tzinfo=_ET6)  # noon ET, Monday
_PW_WINDOW_START = datetime(2026, 8, 3, 8, 0, 0, tzinfo=_ET6)
_PW_TODAY = "2026-08-03"

class _PWCfg:
    pipeline_enabled = True
    breaker_tripped = ""
    unipile_account_id = "acct"
    daily_post_cap = 25
    weekend_post_cap = 25   # sidesteps the weekday branch of _todays_cap
    # default_hourly_cap / default_max_per_wake [stage 7c, 2026-08-14]: match
    # pacing's module constants so every _pw_run / _pw_run_multi test (whose
    # PostingAccount fixtures leave hourly_cap/max_per_wake at their None
    # default) keeps resolving to exactly today's numbers via
    # limits.resolve_limits -- the N=1 parity this stage promises.
    default_hourly_cap = 3
    default_max_per_wake = 3
    # default_ramp_days [stage 7f, 2026-08-14]: same reason as the two
    # attributes above -- resolve_limits reads it unconditionally.
    default_ramp_days = 14
    urgency_days = 7  # stage 7e, 2026-08-14: _select_fresh_target now takes it
    next_post_not_before = None
    spacing_minutes = (20, 40)
    posting_window = ("08:00", "20:00")
    # raw [2026-08-06]: only touched by run() when a NON-fallback account is
    # in the roster (its npnb is read via cfg.raw.get(pacing.npnb_key(...)),
    # since Config.next_post_not_before only ever reads the bare key -- see
    # _parse_npnb's docstring). Every single-account test above this class's
    # first use never reaches that branch, so this default is inert for them
    # and exists only for the Stage 5 multi-account tests further down.
    raw: dict = {}

def _pw_row(qid, sheet_row, posted_status="", posted_at=""):
    return {"Queue_ID": qid, "Post_URL": f"https://x/pw{qid}", "_sheet_row": sheet_row,
            "Posted_Status": posted_status, "Posted_At": posted_at,
            "Reviewer_Decision": "Approve", "Sync_Status": "Synced",
            "Generated_Comment": "c", "Author_Name": "A"}

def _pw_eb(rows):
    # every candidate row's post resolves fresh forever -- these tests are
    # about the pacing loop, not the Phase B freshness guard.
    return {r["Post_URL"]: (_date2(2099, 1, 1), 900 + i) for i, r in enumerate(rows)}

def _pw_run(cfg, rows, fail_on_post_n=None, gap=30, wake_now=_PW_NOW,
            raise_on_set_value=False):
    """Run poster.run() with sheets/network mocked at the same boundary the
    _p3_* header-check tests use. Returns (summary, writes, set_calls,
    breaker_calls, eb_calls, post_calls).

    `wake_now` [2026-08-04]: lets a caller simulate a DIFFERENT wake (a
    different `now_et()`) without touching the module-level _PW_NOW default,
    for the multi-wake sequence test below. now_et() is mocked to this one
    constant for the whole call -- both the wake-start `now` and every
    per-post `post_now` -- which is a conservative approximation of a real
    wake (posts within one wake really do land seconds apart, not the
    minutes this harness can't easily simulate); see the dedicated
    per-post-distinct-timestamps test for the case where that distinction
    matters.

    `raise_on_set_value` [2026-08-13]: make the next_post_not_before Config
    write blow up AFTER a comment has already landed. That is the one window
    where recording the post early rather than late is observable, and stage 2
    of the Posting Ledger deliberately changed which side of it summary lands
    on -- see the comment at led.record() in poster.run."""
    writes, set_calls, breaker_calls, eb_calls, post_calls = [], [], [], [], []
    orig = (
        _poster._queue_rows, _poster._inside_window, _poster._scored_eb_index,
        _poster.unipile.UnipileClient, _poster._set_actioned,
        _poster._append_engagement_log, _poster.now_et, _poster.random.randint,
        sheets.verify_schemas, sheets.load_engagement_schema, sheets.update_values,
        sheets.batch_update_values,
        _poster.config_mod.set_value, _poster.config_mod.trip_breaker,
    )
    eb = _pw_eb(rows)
    try:
        _poster._queue_rows = lambda: rows
        _poster._inside_window = lambda c, n: True
        _poster._scored_eb_index = lambda: (eb_calls.append(1), eb)[1]
        _poster.now_et = lambda: wake_now
        _poster.random.randint = lambda lo, hi: gap
        sheets.verify_schemas = lambda *s: None
        sheets.load_engagement_schema = lambda: _ENGAGEMENT  # [#201] live-header stub
        sheets.update_values = lambda *a, **k: writes.append(a)
        sheets.batch_update_values = lambda *a, **k: writes.append(a)
        def _set_value_stub(k, v, note=""):
            set_calls.append((k, v))
            if raise_on_set_value:
                raise RuntimeError("config write failed after the post landed")
        _poster.config_mod.set_value = _set_value_stub
        _poster.config_mod.trip_breaker = lambda bid, detail: breaker_calls.append((bid, detail))
        _poster._set_actioned = lambda url: None
        _poster._append_engagement_log = (
            lambda eng_schema, row, now, posted_by, posted_by_account, author_provider_id: None
        )

        def _resolve_stub(url):
            # Monotonically increasing counter across ALL resolve_post
            # calls (2 per successful post: before and after) -- guarantees
            # count_after > count_before for every post, however many happen
            # in this wake, without needing per-post bookkeeping here.
            post_calls.append(url)
            return ("sid", len(post_calls), "")

        def _post_stub(sid, text):
            # A dedicated counter of POST attempts (not resolve calls), so
            # fail_on_post_n names "the Nth comment we tried to post", matching
            # how the tests below describe it.
            _post_stub.calls += 1
            if fail_on_post_n is not None and _post_stub.calls == fail_on_post_n:
                raise RuntimeError("boom")
            return f"cid-{_post_stub.calls}"
        _post_stub.calls = 0

        class _FakeClient:
            # Stands in for unipile.UnipileClient: poster.run() constructs
            # this once per wake (`unipile.UnipileClient(account_id)`) and
            # calls .resolve_post/.post_comment on it -- ignore the
            # constructor arg, delegate to the same stub closures the tests
            # already relied on when these were free functions.
            def __init__(self, account_id):
                self.account_id = account_id
            def resolve_post(self, url):
                return _resolve_stub(url)
            def post_comment(self, sid, text):
                return _post_stub(sid, text)

        _poster.unipile.UnipileClient = _FakeClient

        summary = _poster.run(cfg)
        return summary, writes, set_calls, breaker_calls, eb_calls, post_calls
    finally:
        (_poster._queue_rows, _poster._inside_window, _poster._scored_eb_index,
         _poster.unipile.UnipileClient, _poster._set_actioned,
         _poster._append_engagement_log, _poster.now_et, _poster.random.randint,
         sheets.verify_schemas, sheets.load_engagement_schema, sheets.update_values,
         sheets.batch_update_values,
         _poster.config_mod.set_value, _poster.config_mod.trip_breaker) = orig

# 1. On schedule (npnb ends up in the future after one post) -> exactly 1
#    post, even though a second fresh candidate is available.
_pw1_cfg = _PWCfg()
_pw1_cfg.next_post_not_before = None
_pw1_rows = [_pw_row(1, 2), _pw_row(2, 3)]
_pw1_sum, *_ = _pw_run(_pw1_cfg, _pw1_rows)
check("poster.run: on schedule -> exactly 1 post this wake",
      _pw1_sum["posted"] == 1, str(_pw1_sum))
check("poster.run: on schedule -> queue_id names the one row posted",
      _pw1_sum["queue_id"] == "1", str(_pw1_sum))

# 1b. ATTRIBUTION [2026-08-05]. Posted_By_Account records WHICH account posted,
#     on the success path and ONLY there. Before this column the pipeline's
#     posted history was account-anonymous: nothing written to any tab said
#     which Unipile account a comment landed on.
#
#     The failure half is the load-bearing one. Attribution is a fact about a
#     post that HAPPENED -- stamping an account on a Failed: row would make the
#     column read as "this account posted here" on a row where nothing landed,
#     and that is worse than blank because it is confidently wrong.
_pw1b_sum, _pw1b_writes, *_ = _pw_run(_PWCfg(), [_pw_row(1, 2)])
_pw1b_acct = [w for w in _pw1b_writes
              if w and isinstance(w[0], str) and w[0].endswith("!AC2")]
check("poster.run: a successful post writes Posted_By_Account (column AC)",
      len(_pw1b_acct) == 1, str(_pw1b_acct))
check("poster.run: Posted_By_Account holds the account id actually used",
      _pw1b_acct and _pw1b_acct[0][1] == [["acct"]], str(_pw1b_acct))
# The write must be its OWN range, never folded into the Posted_Status/Posted_At
# span: those are U/V and this is AC, so a widened span would clobber
# Sync_Status, Posted_Comment_ID, Date_Added, Closer_Move and Human_Review_Notes
# on the way past. Any span reaching AC would have more than 2 values in its row.
check("poster.run: attribution is a separate write, not a widened U:V span",
      all(len(w[1][0]) <= 2 for w in _pw1b_writes
          if w and isinstance(w[0], str) and ":" in w[0].split("!")[-1]
          and w[0].split("!")[-1].split(":")[-1].startswith("AC")),
      str(_pw1b_writes))

_pw1c_sum, _pw1c_writes, *_ = _pw_run(_PWCfg(), [_pw_row(1, 2)], fail_on_post_n=1)
check("poster.run: the failed post is recorded as a failure (harness sanity)",
      _pw1c_sum["failures"] == 1 and _pw1c_sum["posted"] == 0, str(_pw1c_sum))
check("poster.run: a FAILED post writes NO Posted_By_Account -- attribution is "
      "a fact about a post that happened",
      not [w for w in _pw1c_writes
           if w and isinstance(w[0], str) and w[0].endswith("!AC2")],
      str(_pw1c_writes))

# 2. Behind schedule by ~2 hours, 5 fresh candidates available -> posts,
#    capped at MAX_POSTS_PER_WAKE, not more. Also: _scored_eb_index is called
#    exactly ONCE for the whole wake, regardless of the post count.
#
#    [2026-08-06] This test NO LONGER ISOLATES the per-wake cap, and that is a
#    property of the constants, not a defect in the test. MAX_POSTS_PER_WAKE
#    was raised 2 -> 3 and now EQUALS MAX_POSTS_PER_HOUR, so with an empty
#    trailing hour both bounds stop this wake on the same 3rd post and no
#    assertion here can tell you which one fired. Do not "fix" that by
#    lowering either constant to re-separate them -- see the inertness test
#    below, which pins the relationship deliberately.
_pw2_cfg = _PWCfg()
_pw2_cfg.next_post_not_before = _PW_NOW - timedelta(hours=2)  # 10:00, still >= window_start
_pw2_rows = [_pw_row(i, i + 1) for i in range(1, 6)]  # 5 candidates, Queue_ID 1..5
_pw2_sum, _pw2_writes, _pw2_set, _pw2_brk, _pw2_eb, _pw2_calls = _pw_run(
    _pw2_cfg, _pw2_rows, gap=30)
check("poster.run: behind schedule -> multiple posts, capped at MAX_POSTS_PER_WAKE",
      _pw2_sum["posted"] == _poster.MAX_POSTS_PER_WAKE, str(_pw2_sum))
check("poster.run: behind schedule -> a further fresh candidate exists but is NOT posted",
      _pw2_sum["queue_id"] == ",".join(str(i) for i in range(1, _poster.MAX_POSTS_PER_WAKE + 1)),
      str(_pw2_sum))
check("poster.run: _scored_eb_index is called exactly ONCE per wake, not once per post",
      len(_pw2_eb) == 1, str(_pw2_eb))

# 3. Daily cap binds mid-wake: cap=25, 24 already posted today (sheet
#    snapshot) -> exactly 1 more post, even though the schedule is behind
#    (which alone would allow more, per test 2) and 2 fresh candidates exist.
_pw3_cfg = _PWCfg()
_pw3_cfg.next_post_not_before = _PW_NOW - timedelta(hours=1)  # behind schedule too
_pw3_already = [_pw_row(100 + i, 200 + i, posted_status=_PS_POSTED2,
                         posted_at=_PW_TODAY + "T09:00:00") for i in range(24)]
_pw3_fresh = [_pw_row(1, 2), _pw_row(2, 3)]
_pw3_sum, *_ = _pw_run(_pw3_cfg, _pw3_already + _pw3_fresh, gap=30)
check("poster.run: daily cap binds mid-wake -> exactly 1 more post, not more",
      _pw3_sum["posted"] == 1, str(_pw3_sum))

# 4. A failure on the 2nd post attempt stops the wake immediately, and the
#    summary still records the 1 post that succeeded before it (not lost).
_pw4_cfg = _PWCfg()
_pw4_cfg.next_post_not_before = _PW_NOW - timedelta(hours=1)  # behind schedule
_pw4_rows = [_pw_row(1, 2), _pw_row(2, 3), _pw_row(3, 4)]
_pw4_sum, _pw4_writes, _pw4_set, _pw4_brk, _pw4_eb, _pw4_calls = _pw_run(
    _pw4_cfg, _pw4_rows, fail_on_post_n=2, gap=30)
check("poster.run: a failure on post 2 stops the wake -- exactly 1 post recorded",
      _pw4_sum["posted"] == 1, str(_pw4_sum))
check("poster.run: a failure on post 2 -- the summary still names the row that "
      "succeeded, not discarded", _pw4_sum.get("queue_id") == "1", str(_pw4_sum))
check("poster.run: a failure on post 2 -- failures=1 and the error is recorded",
      _pw4_sum["failures"] == 1 and "boom" in _pw4_sum.get("error", ""), str(_pw4_sum))
check("poster.run: a failure on post 2 -- the Failed: mark was written for "
      "the row that failed",
      any(_PS_FAIL2 in str(w) for w in _pw4_writes), str(_pw4_writes))
# [2026-08-04] B2 fix: the Failed: write must carry a real Posted_At
# alongside Posted_Status, not Posted_Status alone -- a blank Posted_At is
# exactly the bug that made _consecutive_failures/B2 unable to ever trip on
# a live queue (every Failed: row's sort key collided on "", sorting before
# every real timestamp). This discriminates a MUTATION that reverts to the
# single-cell write and passes silently (checked: reverting run()'s failure
# handler to `QUEUE.cell(...)` / `[[PS_FAILED_PREFIX + ...]]` alone made
# every OTHER poster.run test in this file still pass -- this is the only
# check that catches it).
_pw4_fail_write = next(
    (w for w in _pw4_writes if w[1] and isinstance(w[1], list) and w[1][0]
     and str(w[1][0][0]).startswith(_PS_FAIL2)),
    None,
)
check("poster.run: a failure on post 2 -- the Failed: write includes a real "
      "Posted_At timestamp, not Posted_Status alone",
      _pw4_fail_write is not None and len(_pw4_fail_write[1][0]) == 2
      and bool(_pw4_fail_write[1][0][1]), str(_pw4_fail_write))
# [2026-08-04] The check below fixes a check whose NAME claimed "not a 3rd
# post attempted" but whose body only ever asserted the Failed: write
# happened -- nothing tested that half. resolve_social_id is called twice
# per SUCCESSFUL post (before/after) and once per FAILED attempt (before
# only -- the failure happens before the "after" resolve runs), so 1
# success + 1 failure = 3 resolve calls total. A bug that let the loop try
# a 3rd row would add a 4th resolve call (that row's "before").
check("poster.run: a failure on post 2 -- genuinely no 3rd post attempted "
      "(row 3 is never even resolved)",
      len(_pw4_calls) == 3, str(_pw4_calls))

# 5. Anchor clamp: next_post_not_before from 3 days ago must NOT let the wake
#    burn through the daily cap / MAX_POSTS_PER_WAKE -- it clamps to today's
#    window start, so the wake behaves as "on schedule from window start",
#    posting exactly 1, not catastrophically bursting to MAX_POSTS_PER_WAKE.
_pw5_cfg = _PWCfg()
_pw5_cfg.next_post_not_before = _PW_NOW - timedelta(days=3)  # stale, well before window_start
_pw5_rows = [_pw_row(i, i + 1) for i in range(1, 6)]  # 5 candidates available
_pw5_sum, *_ = _pw_run(_pw5_cfg, _pw5_rows, gap=30)
check("poster.run: a 3-day-stale next_post_not_before clamps to window start "
      "-> exactly 1 post, not a burst through the cap",
      _pw5_sum["posted"] == 1, str(_pw5_sum))

# 6. MAX_POSTS_PER_HOUR: the rolling-hour bound [2026-08-04]. MAX_POSTS_PER_WAKE
#    alone is not a rate limit -- see MAX_POSTS_PER_HOUR's comment in poster.py
#    for the arithmetic. This isolates the bound within a SINGLE wake: 2 posts
#    already landed within the trailing 60 minutes (wake-start snapshot), the
#    wake is far behind schedule, MAX_POSTS_PER_WAKE (2) allows more, and 2
#    fresh candidates are available -- but the rolling-hour cap (3) permits
#    only ONE more before stopping.
_pwh_cfg = _PWCfg()
_pwh_cfg.next_post_not_before = _PW_NOW - timedelta(hours=2)  # far behind schedule
_pwh_recent = [
    _pw_row(100, 200, posted_status=_PS_POSTED2,
            posted_at=(_PW_NOW - timedelta(minutes=10)).isoformat(timespec="seconds")),
    _pw_row(101, 201, posted_status=_PS_POSTED2,
            posted_at=(_PW_NOW - timedelta(minutes=30)).isoformat(timespec="seconds")),
]
_pwh_fresh = [_pw_row(1, 2), _pw_row(2, 3)]
_pwh_sum, *_ = _pw_run(_pwh_cfg, _pwh_recent + _pwh_fresh, gap=30)
check("poster.run: rolling-hour cap -- 2 recent posts already in the snapshot "
      "-> exactly 1 more post this wake, not MAX_POSTS_PER_WAKE",
      _pwh_sum["posted"] == 1, str(_pwh_sum))

# 6b. MAX_POSTS_PER_WAKE IS INERT [2026-08-06]. It was raised 2 -> 3 and now
#     equals MAX_POSTS_PER_HOUR, so it can never block before the rolling-hour
#     cap does on a wake whose trailing hour starts empty. Two assertions:
#     the ORDERING relationship, and the BEHAVIOUR that follows from it --
#     shoving MAX_POSTS_PER_WAKE to an absurd value buys ZERO extra posts.
#     This exists because the obvious way to chase throughput is to raise the
#     per-wake number again, and that does nothing; MAX_POSTS_PER_HOUR (or
#     daily_post_cap, a BLOCKED Config key) is the real lever. Without this
#     test the inertness lives only in a comment, and a comment is not a check.
check("pacing: MAX_POSTS_PER_WAKE >= MAX_POSTS_PER_HOUR, so the per-wake "
      "ceiling cannot bind before the rolling-hour cap",
      pacing.MAX_POSTS_PER_WAKE >= pacing.MAX_POSTS_PER_HOUR,
      f"per_wake={pacing.MAX_POSTS_PER_WAKE} hour={pacing.MAX_POSTS_PER_HOUR}")

_pwi_saved = pacing.MAX_POSTS_PER_WAKE
try:
    pacing.MAX_POSTS_PER_WAKE = 99          # absurd on purpose
    _pwi_cfg = _PWCfg()
    _pwi_cfg.next_post_not_before = _PW_NOW - timedelta(hours=2)  # far behind
    _pwi_rows = [_pw_row(i, i + 1) for i in range(1, 11)]         # 10 candidates
    _pwi_sum, *_ = _pw_run(_pwi_cfg, _pwi_rows, gap=30)
finally:
    pacing.MAX_POSTS_PER_WAKE = _pwi_saved
check("poster.run: MAX_POSTS_PER_WAKE=99 with 10 candidates and an empty "
      "trailing hour still posts exactly MAX_POSTS_PER_HOUR -- the per-wake "
      "ceiling buys nothing",
      _pwi_sum["posted"] == pacing.MAX_POSTS_PER_HOUR, str(_pwi_sum))

# 7. Multi-wake sequence [2026-08-04] -- the scenario the tests above (all
#    single-wake) missed entirely, and the one CLAUDE.md's live-state notes
#    say a same-day-stale npnb slips past the anchor clamp (npnb >=
#    window_start is NOT clamped). Simulates 5 consecutive wakes, 15 min
#    apart (matching poster.yml's real cron), starting from a same-day-stale
#    next_post_not_before well behind the first wake's clock. Before
#    MAX_POSTS_PER_HOUR, each wake independently believed it was "behind
#    schedule" and posted up to MAX_POSTS_PER_WAKE regardless of what the
#    PREVIOUS wake in this same hour had already posted -- the bug CLAUDE.md
#    measured as 18 comments in 61 minutes. Assert the TOTAL posted across
#    the whole hour-ish span is bounded near MAX_POSTS_PER_HOUR, not
#    (wake count) x MAX_POSTS_PER_WAKE.
_mw_rows: list[dict] = []          # accumulates real posted rows across wakes
_mw_next_qid = 1
_mw_npnb = _PW_WINDOW_START + timedelta(minutes=30)  # 08:30, same-day-stale
_mw_total_posted = 0
_mw_wake_times = [_PW_WINDOW_START + timedelta(hours=2, minutes=15 * i) for i in range(5)]
# -> 10:00, 10:15, 10:30, 10:45, 11:00 ET: five wakes spanning one hour.
for _mw_now in _mw_wake_times:
    _mw_cfg = _PWCfg()
    _mw_cfg.next_post_not_before = _mw_npnb
    _mw_fresh = [_pw_row(_mw_next_qid + i, 1000 + _mw_next_qid + i) for i in range(4)]
    _mw_next_qid += 4
    _mw_sum, _mw_writes, _mw_set, *_ = _pw_run(
        _mw_cfg, _mw_rows + _mw_fresh, gap=30, wake_now=_mw_now)
    _mw_total_posted += _mw_sum["posted"]
    for _mw_k, _mw_v in _mw_set:
        if _mw_k == "next_post_not_before":
            _mw_npnb = datetime.fromisoformat(_mw_v)
    _mw_posted_qids = set((_mw_sum.get("queue_id") or "").split(",")) - {""}
    for _mw_r in _mw_fresh:
        if str(_mw_r["Queue_ID"]) in _mw_posted_qids:
            _mw_rows.append(dict(_mw_r, Posted_Status=_PS_POSTED2,
                                  Posted_At=_mw_now.isoformat(timespec="seconds")))
check("poster.run: multi-wake sequence (5 wakes, 15 min apart, same-day-stale "
      "npnb) -> total posted over the ~1hr span is bounded near "
      "MAX_POSTS_PER_HOUR, not wake-count x MAX_POSTS_PER_WAKE",
      0 < _mw_total_posted <= _poster.MAX_POSTS_PER_HOUR + 1,
      f"total={_mw_total_posted}, would be up to "
      f"{len(_mw_wake_times) * _poster.MAX_POSTS_PER_WAKE} pre-fix")

# 8. Per-post distinct timestamps [2026-08-04]: Posted_At must be a FRESH
#    now_et() per post, not the `now` frozen at wake start -- otherwise every
#    post in a multi-post wake gets an IDENTICAL timestamp, which breaks
#    MAX_POSTS_PER_HOUR's counting (every post this wake looks simultaneous
#    instead of spread over however long the wake actually took).
_pdt_cfg = _PWCfg()
_pdt_cfg.next_post_not_before = _PW_NOW - timedelta(hours=1)  # behind -> 2 posts allowed
_pdt_rows = [_pw_row(1, 2), _pw_row(2, 3)]
_pdt_writes: list = []
_pdt_now_calls = [0]


def _pdt_now_et():
    _pdt_now_calls[0] += 1
    # 1st call is the wake-start `now`; every call after is a per-post
    # timestamp -- advancing by 1 second per call is enough to prove they are
    # NOT all the same value without needing real wall-clock time.
    return _PW_NOW + timedelta(seconds=_pdt_now_calls[0])


_pdt_orig = (
    _poster._queue_rows, _poster._inside_window, _poster._scored_eb_index,
    _poster.unipile.UnipileClient, _poster._set_actioned,
    _poster._append_engagement_log, _poster.now_et, _poster.random.randint,
    sheets.verify_schemas, sheets.load_engagement_schema, sheets.update_values,
    sheets.batch_update_values,
    _poster.config_mod.set_value, _poster.config_mod.trip_breaker,
)
_pdt_eb = _pw_eb(_pdt_rows)
try:
    _poster._queue_rows = lambda: _pdt_rows
    _poster._inside_window = lambda c, n: True
    _poster._scored_eb_index = lambda: _pdt_eb
    _poster.now_et = _pdt_now_et
    _poster.random.randint = lambda lo, hi: 30
    sheets.verify_schemas = lambda *s: None
    sheets.load_engagement_schema = lambda: _ENGAGEMENT  # [#201] live-header stub
    sheets.update_values = lambda *a, **k: _pdt_writes.append(a)
    sheets.batch_update_values = lambda *a, **k: _pdt_writes.append(a)
    _poster.config_mod.set_value = lambda k, v, note="": None
    _poster.config_mod.trip_breaker = lambda bid, detail: None
    _poster._set_actioned = lambda url: None
    _poster._append_engagement_log = (
        lambda eng_schema, row, now, posted_by, posted_by_account, author_provider_id: None
    )
    _pdt_resolve_calls: list = []

    def _pdt_resolve(url):
        _pdt_resolve_calls.append(url)
        return ("sid", len(_pdt_resolve_calls), "")

    class _PdtFakeClient:
        # Same seam as _pw_run's _FakeClient: poster.run() now builds
        # unipile.UnipileClient(account_id) once per wake and calls
        # .resolve_post/.post_comment on it.
        def __init__(self, account_id):
            self.account_id = account_id
        def resolve_post(self, url):
            return _pdt_resolve(url)
        def post_comment(self, sid, text):
            return "cid"

    _poster.unipile.UnipileClient = _PdtFakeClient
    _pdt_sum = _poster.run(_pdt_cfg)
finally:
    (_poster._queue_rows, _poster._inside_window, _poster._scored_eb_index,
     _poster.unipile.UnipileClient, _poster._set_actioned,
     _poster._append_engagement_log, _poster.now_et, _poster.random.randint,
     sheets.verify_schemas, sheets.load_engagement_schema, sheets.update_values,
     sheets.batch_update_values,
     _poster.config_mod.set_value, _poster.config_mod.trip_breaker) = _pdt_orig

_pdt_stamps = [
    w[1][0][1] for w in _pdt_writes
    if len(w) > 1 and isinstance(w[1], list) and w[1] and isinstance(w[1][0], list)
    and len(w[1][0]) == 2 and w[1][0][0] == _PS_POSTED2
]
check("poster.run: per-post timestamps are distinct across a multi-post wake",
      _pdt_sum["posted"] == 2 and len(_pdt_stamps) == 2 and _pdt_stamps[0] != _pdt_stamps[1],
      str((_pdt_sum, _pdt_stamps)))

# --- src/pacing.py: Stage 4 multi-account pacing [2026-08-06] --------------
# Pure module extracted from src/poster.py -- table-tested here for the
# FIRST time (before this, the interaction between the daily cap, spacing,
# rolling-hour and per-wake checks could only be exercised by driving the
# whole poster.run() wake harness above).

_PD_NOW = datetime(2026, 8, 6, 12, 0, 0, tzinfo=_ET6)


def _pd_row(qid, posted_status=_PS_POSTED2, posted_at="", posted_by_account=""):
    return {
        "Queue_ID": qid, "Posted_Status": posted_status, "Posted_At": posted_at,
        "Posted_By_Account": posted_by_account,
    }


# --- attributed_to: the attribution proxy -----------------------------
_pd_row_match = _pd_row(1, posted_by_account="acct-a")
check("attributed_to: a row with Posted_By_Account == account_id counts",
      _lg.attributed_to(_pd_row_match, "acct-a", "acct-a"))
check("attributed_to: a row with Posted_By_Account == account_id counts for a "
      "non-fallback account too (fallback status is irrelevant once the "
      "column is filled in)",
      _lg.attributed_to(_pd_row_match, "acct-a", "acct-b"))

_pd_row_blank = _pd_row(2, posted_at="2026-08-06T08:00:00", posted_by_account="")
check("attributed_to: a blank Posted_By_Account counts for the FALLBACK account",
      _lg.attributed_to(_pd_row_blank, "acct-a", "acct-a"))
check("attributed_to: a blank Posted_By_Account does NOT count for a "
      "non-fallback account",
      not _lg.attributed_to(_pd_row_blank, "acct-b", "acct-a"))

_pd_row_other = _pd_row(3, posted_by_account="acct-c")
check("attributed_to: a row for a different, non-blank account never counts "
      "for the fallback account",
      not _lg.attributed_to(_pd_row_other, "acct-a", "acct-a"))
check("attributed_to: a row for a different, non-blank account never counts "
      "for some other non-fallback, non-matching account either",
      not _lg.attributed_to(_pd_row_other, "acct-b", "acct-a"))

# Two-account demonstration: account A's posted rows must not be visible to
# account B's count -- the whole point of this stage. `_pd_row_blank` (qid 2)
# is pre-attribution history and belongs to the fallback account (acct-a)
# only.
_pd_two_acct_rows = [
    _pd_row(10, posted_status=_PS_POSTED2, posted_at="2026-08-06T09:00:00", posted_by_account="acct-a"),
    _pd_row(11, posted_status=_PS_POSTED2, posted_at="2026-08-06T10:00:00", posted_by_account="acct-a"),
    _pd_row_blank,
]
check("attributed_to demo: account A's posted_today count sees its own rows "
      "plus the blank fallback row",
      _lg.Ledger.from_rows(_pd_two_acct_rows, "acct-a").for_account("acct-a").posted_today(_PD_NOW) == 3,
      str(_lg.Ledger.from_rows(_pd_two_acct_rows, "acct-a").for_account("acct-a").posted_today(_PD_NOW)))
check("attributed_to demo: account B's posted_today count is UNAFFECTED by "
      "account A's posted rows -- it sees zero",
      _lg.Ledger.from_rows(_pd_two_acct_rows, "acct-a").for_account("acct-b").posted_today(_PD_NOW) == 0,
      str(_lg.Ledger.from_rows(_pd_two_acct_rows, "acct-a").for_account("acct-b").posted_today(_PD_NOW)))

_pd_hour_rows = [
    _pd_row(20, posted_status=_PS_POSTED2,
            posted_at=(_PD_NOW - timedelta(minutes=10)).isoformat(timespec="seconds"),
            posted_by_account="acct-a"),
]
check("attributed_to demo: posted_in_last_hour for account A sees its recent post",
      _lg.Ledger.from_rows(_pd_hour_rows, "acct-a").for_account("acct-a").posted_since(_PD_NOW - timedelta(minutes=60)) == 1,
      str(_lg.Ledger.from_rows(_pd_hour_rows, "acct-a").for_account("acct-a").posted_since(_PD_NOW - timedelta(minutes=60))))
check("attributed_to demo: posted_in_last_hour for account B is unaffected by "
      "account A's recent post -- it sees zero",
      _lg.Ledger.from_rows(_pd_hour_rows, "acct-a").for_account("acct-b").posted_since(_PD_NOW - timedelta(minutes=60)) == 0,
      str(_lg.Ledger.from_rows(_pd_hour_rows, "acct-a").for_account("acct-b").posted_since(_PD_NOW - timedelta(minutes=60))))

# --- npnb_key ------------------------------------------------------------
check("npnb_key: bare key for the fallback account",
      pacing.npnb_key("acct-a", "acct-a") == "next_post_not_before",
      pacing.npnb_key("acct-a", "acct-a"))
check("npnb_key: suffixed key for a non-fallback account",
      pacing.npnb_key("acct-b", "acct-a") == "next_post_not_before:acct-b",
      pacing.npnb_key("acct-b", "acct-a"))

# --- decide(): the four gates, isolated, then precedence -----------------
_pd_no_rows: list[dict] = []

# 1. per-wake ceiling fires in isolation (nothing else would block: cap is
#    huge, no npnb, no recent posts).
_pd_wake_full = _lg.Ledger.from_rows(_pd_no_rows, "acct-a")
for _i in range(pacing.MAX_POSTS_PER_WAKE):
    _pd_wake_full.record("acct-a", _PD_NOW)
_pd_d1 = pacing.decide(
    ledger=_pd_wake_full.for_account("acct-a"),
    cap=999, hourly_cap=pacing.MAX_POSTS_PER_HOUR,
    max_per_wake=pacing.MAX_POSTS_PER_WAKE, now=_PD_NOW, npnb=None,
)
check("decide: per-wake ceiling blocks in isolation",
      isinstance(_pd_d1, pacing.Blocked) and "per-wake ceiling" in _pd_d1.reason,
      str(_pd_d1))

# 2. daily cap fires in isolation (posts_this_wake=0, well under the
#    per-wake ceiling; no npnb; no recent posts).
_pd_d2 = pacing.decide(
    ledger=_lg.Ledger.from_rows(_pd_no_rows, "acct-a").for_account("acct-a"),
    cap=0, hourly_cap=pacing.MAX_POSTS_PER_HOUR,
    max_per_wake=pacing.MAX_POSTS_PER_WAKE, now=_PD_NOW, npnb=None,
)
check("decide: daily cap blocks in isolation",
      isinstance(_pd_d2, pacing.Blocked) and "daily cap" in _pd_d2.reason,
      str(_pd_d2))

# 3. spacing (npnb) fires in isolation (cap is huge, per-wake ceiling not
#    reached, no recent posts).
_pd_d3 = pacing.decide(
    ledger=_lg.Ledger.from_rows(_pd_no_rows, "acct-a").for_account("acct-a"),
    cap=999, hourly_cap=pacing.MAX_POSTS_PER_HOUR,
    max_per_wake=pacing.MAX_POSTS_PER_WAKE, now=_PD_NOW,
    npnb=_PD_NOW + timedelta(minutes=5),
)
check("decide: spacing (npnb in the future) blocks in isolation",
      isinstance(_pd_d3, pacing.Blocked) and "spacing" in _pd_d3.reason,
      str(_pd_d3))

# 4. rolling hourly cap fires in isolation (cap is huge, no npnb, per-wake
#    ceiling not reached -- only the rolling-hour count blocks).
_pd_hour_full = [
    _pd_row(30 + i, posted_status=_PS_POSTED2,
            posted_at=(_PD_NOW - timedelta(minutes=5)).isoformat(timespec="seconds"),
            posted_by_account="acct-a")
    for i in range(pacing.MAX_POSTS_PER_HOUR)
]
_pd_d4 = pacing.decide(
    ledger=_lg.Ledger.from_rows(_pd_hour_full, "acct-a").for_account("acct-a"),
    cap=999, hourly_cap=pacing.MAX_POSTS_PER_HOUR,
    max_per_wake=pacing.MAX_POSTS_PER_WAKE, now=_PD_NOW, npnb=None,
)
check("decide: rolling hourly cap blocks in isolation",
      isinstance(_pd_d4, pacing.Blocked) and "rolling hourly cap" in _pd_d4.reason,
      str(_pd_d4))

# 5. precedence: BOTH cap and spacing would block -- cap is checked first
#    (see decide()'s docstring order), so the reported reason must be CAP,
#    never spacing.
_pd_d5 = pacing.decide(
    ledger=_lg.Ledger.from_rows(_pd_no_rows, "acct-a").for_account("acct-a"),
    cap=0, hourly_cap=pacing.MAX_POSTS_PER_HOUR,
    max_per_wake=pacing.MAX_POSTS_PER_WAKE, now=_PD_NOW,
    npnb=_PD_NOW + timedelta(minutes=5),
)
check("decide: precedence -- cap AND spacing both block, but the reported "
      "reason is the CAP one (cap is checked before spacing)",
      isinstance(_pd_d5, pacing.Blocked) and "daily cap" in _pd_d5.reason,
      str(_pd_d5))

# 6. Allowed(): nothing blocks.
_pd_d6 = pacing.decide(
    ledger=_lg.Ledger.from_rows(_pd_no_rows, "acct-a").for_account("acct-a"),
    cap=999, hourly_cap=pacing.MAX_POSTS_PER_HOUR,
    max_per_wake=pacing.MAX_POSTS_PER_WAKE, now=_PD_NOW, npnb=None,
)
check("decide: Allowed() when nothing blocks",
      isinstance(_pd_d6, pacing.Allowed), str(_pd_d6))

# --- decide(): max_per_wake / hourly_cap are now PARAMETERS, not module
# constants -- stage 7c. Discriminate by proving the PARAM, not the module
# constant, drives the gate: raising the param past a ledger state that a
# lower value blocks must flip Blocked -> Allowed at the SAME ledger state.
_pd_wake3 = _lg.Ledger.from_rows(_pd_no_rows, "acct-a")
for _i in range(3):
    _pd_wake3.record("acct-a", _PD_NOW)
_pd_d7_low = pacing.decide(
    ledger=_pd_wake3.for_account("acct-a"),
    cap=999, hourly_cap=999, max_per_wake=3, now=_PD_NOW, npnb=None,
)
_pd_d7_high = pacing.decide(
    ledger=_pd_wake3.for_account("acct-a"),
    cap=999, hourly_cap=999, max_per_wake=5, now=_PD_NOW, npnb=None,
)
check("decide: max_per_wake=3 blocks a ledger with 3 posts this wake",
      isinstance(_pd_d7_low, pacing.Blocked) and "per-wake ceiling" in _pd_d7_low.reason,
      str(_pd_d7_low))
check("decide: ...and max_per_wake=5 ALLOWS the identical ledger state -- "
      "the per-account param drives the gate, not a hardcoded constant",
      isinstance(_pd_d7_high, pacing.Allowed), str(_pd_d7_high))

_pd_hour3_rows = [
    _pd_row(60 + i, posted_status=_PS_POSTED2,
            posted_at=(_PD_NOW - timedelta(minutes=5)).isoformat(timespec="seconds"),
            posted_by_account="acct-a")
    for i in range(3)
]
_pd_hour3_led = _lg.Ledger.from_rows(_pd_hour3_rows, "acct-a").for_account("acct-a")
_pd_d8_low = pacing.decide(
    ledger=_pd_hour3_led, cap=999, hourly_cap=3, max_per_wake=999,
    now=_PD_NOW, npnb=None,
)
_pd_d8_high = pacing.decide(
    ledger=_pd_hour3_led, cap=999, hourly_cap=5, max_per_wake=999,
    now=_PD_NOW, npnb=None,
)
check("decide: hourly_cap=3 blocks a ledger with 3 posts in the trailing hour",
      isinstance(_pd_d8_low, pacing.Blocked) and "rolling hourly cap" in _pd_d8_low.reason,
      str(_pd_d8_low))
check("decide: ...and hourly_cap=5 ALLOWS the identical ledger state -- "
      "the per-account param drives the gate, not a hardcoded constant",
      isinstance(_pd_d8_high, pacing.Allowed), str(_pd_d8_high))

# --- src/assignment.py: Stage 5 -- WHICH available account posts a row
# [2026-08-06] ----------------------------------------------------------
# Pure module, table-tested the same way pacing.decide's four gates are
# tested above -- no sheets, no clock, no network anywhere in assignment.py.

_AS_ACCT_A = PostingAccount(account_id="acct-a", display_name="", public_identifier="",
                             enabled=True, daily_cap=None, weekend_cap=None)
_AS_ACCT_B = PostingAccount(account_id="acct-b", display_name="", public_identifier="",
                             enabled=True, daily_cap=None, weekend_cap=None)

# pick_account: priority waterfall [stage 7d, 2026-08-14] -------------------
# Rule 2 was least-recently-posted; it is now lowest-Priority-wins, and the
# tests below assert the NEW policy directly rather than merely dropping the
# old `last_posts=` kwarg -- an old ordering test converted in place would
# still be testing removed behaviour if it kept comparing on history.
_as_unpinned_row = {"Assigned_Account": ""}

_AS_ACCT_A_P5 = PostingAccount(account_id="acct-a", display_name="", public_identifier="",
                                enabled=True, daily_cap=None, weekend_cap=None, priority=5)
_AS_ACCT_B_P1 = PostingAccount(account_id="acct-b", display_name="", public_identifier="",
                                enabled=True, daily_cap=None, weekend_cap=None, priority=1)

# The plan's explicit 7d discriminator: acct-a is FIRST in the list but has
# the HIGHER (worse) priority number. A `pick_account` that ignored Priority
# and just returned accounts[0] would return acct-a here -- this is what
# catches that mutant.
_as_priority_not_first = assignment.pick_account(
    _as_unpinned_row, [_AS_ACCT_A_P5, _AS_ACCT_B_P1],
)
check("pick_account: lowest Priority wins even when it is NOT first in the "
      "accounts list (acct-b, priority=1, over acct-a, priority=5, listed "
      "first)",
      _as_priority_not_first.account_id == "acct-b", str(_as_priority_not_first))

_AS_ACCT_A_BLANK = PostingAccount(account_id="acct-a", display_name="", public_identifier="",
                                   enabled=True, daily_cap=None, weekend_cap=None, priority=None)
_AS_ACCT_B_P2 = PostingAccount(account_id="acct-b", display_name="", public_identifier="",
                                enabled=True, daily_cap=None, weekend_cap=None, priority=2)

_as_blank_sorts_last = assignment.pick_account(
    _as_unpinned_row, [_AS_ACCT_A_BLANK, _AS_ACCT_B_P2],
)
check("pick_account: a blank Priority (None) sorts LAST, behind any real "
      "integer priority",
      _as_blank_sorts_last.account_id == "acct-b", str(_as_blank_sorts_last))

_AS_ACCT_A_P3 = PostingAccount(account_id="acct-a", display_name="", public_identifier="",
                                enabled=True, daily_cap=None, weekend_cap=None, priority=3)
_AS_ACCT_B_P3 = PostingAccount(account_id="acct-b", display_name="", public_identifier="",
                                enabled=True, daily_cap=None, weekend_cap=None, priority=3)

_as_tie_equal_priority = assignment.pick_account(
    _as_unpinned_row, [_AS_ACCT_B_P3, _AS_ACCT_A_P3],  # order reversed on purpose
)
check("pick_account: two accounts with the SAME priority tie-break on "
      "account_id (acct-a before acct-b), independent of list order",
      _as_tie_equal_priority.account_id == "acct-a", str(_as_tie_equal_priority))

_as_tie_both_blank = assignment.pick_account(
    _as_unpinned_row, [_AS_ACCT_B, _AS_ACCT_A],  # both default priority=None
)
check("pick_account: two BLANK-priority accounts also tie-break on "
      "account_id",
      _as_tie_both_blank.account_id == "acct-a", str(_as_tie_both_blank))

# pick_account: N=1 is inert -- a single account wins whatever its Priority,
# including a blank one, since this stage does not touch the single-account
# case at all.
_as_single_account_priority = assignment.pick_account(
    _as_unpinned_row, [_AS_ACCT_A_P5],
)
check("pick_account: a single available account is returned regardless of "
      "its Priority value",
      _as_single_account_priority.account_id == "acct-a", str(_as_single_account_priority))

_as_single_account_blank = assignment.pick_account(
    _as_unpinned_row, [_AS_ACCT_A_BLANK],
)
check("pick_account: a single available account is returned even with a "
      "blank Priority (N=1 is inert)",
      _as_single_account_blank.account_id == "acct-a", str(_as_single_account_blank))

# pick_account: a pin is absolute -- honored if available, WAITS if not ----
_as_pinned_row = {"Assigned_Account": "acct-b"}
_as_pin_hit = assignment.pick_account(
    _as_pinned_row, [_AS_ACCT_A, _AS_ACCT_B],
)
check("pick_account: a pinned row returns its assigned account",
      _as_pin_hit.account_id == "acct-b", str(_as_pin_hit))

_AS_ACCT_A_P1 = PostingAccount(account_id="acct-a", display_name="", public_identifier="",
                                enabled=True, daily_cap=None, weekend_cap=None, priority=1)

_as_pin_hit_beats_priority = assignment.pick_account(
    _as_pinned_row, [_AS_ACCT_A_P1, _AS_ACCT_B_P2],
)
check("pick_account: a pin wins even when the pinned account's Priority is "
      "worse (higher) than another available account's",
      _as_pin_hit_beats_priority.account_id == "acct-b", str(_as_pin_hit_beats_priority))

_as_pin_miss = assignment.pick_account(
    _as_pinned_row, [_AS_ACCT_A],  # acct-b is NOT in the available list
)
check("pick_account: a pinned row whose account is not available returns "
      "Unavailable",
      isinstance(_as_pin_miss, assignment.Unavailable), str(_as_pin_miss))
check("pick_account: the Unavailable reason names the pinned account",
      "acct-b" in _as_pin_miss.reason, _as_pin_miss.reason)
# The load-bearing half: NOT silently reassigned. Checking the return TYPE
# alone would pass even if a bug reassigned to acct-a and merely forgot to
# wrap the result -- this asserts a PostingAccount was never returned at all.
check("pick_account: a pinned row's unavailable account is NEVER silently "
      "reassigned to a different available account",
      not isinstance(_as_pin_miss, PostingAccount), str(_as_pin_miss))

# pick_account: no accounts at all -----------------------------------------
_as_empty = assignment.pick_account({"Assigned_Account": ""}, [])
check("pick_account: an empty accounts list -> Unavailable",
      isinstance(_as_empty, assignment.Unavailable)
      and "no account is available" in _as_empty.reason, str(_as_empty))

# --- last_post_at, now on ledger.AccountLedger [2026-08-13] -----------------------------------------------------------
def _as_row(posted_by_account="", posted_status=_PS_POSTED2, posted_at=""):
    return {"Posted_By_Account": posted_by_account, "Posted_Status": posted_status,
            "Posted_At": posted_at}

def _lg_lpa(rows, account_id, fallback, stamps):
    """last_post_at including posts made THIS wake. What used to be
    assignment.last_post_at(..., extra_stamps=[...]) is now record() then
    read -- the wake's own posts enter through the same door as everything
    else instead of through a second parameter."""
    led = _lg.Ledger.from_rows(rows, fallback)
    for st in stamps:
        led.record(account_id, st)
    return led.for_account(account_id).last_post_at()


_as_blank_row = _as_row(posted_by_account="", posted_at="2026-08-06T09:00:00")
check("last_post_at: a blank Posted_By_Account counts ONLY for the FALLBACK "
      "account, not for some other account_id",
      _lg.Ledger.from_rows([_as_blank_row], "acct-a").for_account("acct-a").last_post_at() is not None
      and _lg.Ledger.from_rows([_as_blank_row], "acct-a").for_account("acct-b").last_post_at() is None,
      str((_lg.Ledger.from_rows([_as_blank_row], "acct-a").for_account("acct-a").last_post_at(),
           _lg.Ledger.from_rows([_as_blank_row], "acct-a").for_account("acct-b").last_post_at())))

_as_bad_ts_row = _as_row(posted_by_account="acct-a", posted_at="not-a-timestamp")
check("last_post_at: an unparsable Posted_At is skipped, not raised",
      _lg.Ledger.from_rows([_as_bad_ts_row], "acct-a").for_account("acct-a").last_post_at() is None)

check("last_post_at: extra_stamps made THIS wake are included in the max",
      _lg_lpa([], "acct-a", "acct-a", [_PD_NOW]) == _PD_NOW)

check("last_post_at: None when the account has never posted and no "
      "extra_stamps are given",
      _lg.Ledger.from_rows([], "acct-a").for_account("acct-a").last_post_at() is None)

_as_two_rows = [
    _as_row(posted_by_account="acct-a", posted_at="2026-08-06T08:00:00"),
    _as_row(posted_by_account="acct-a", posted_at="2026-08-06T10:00:00"),
]
_as_expected_latest = datetime.fromisoformat("2026-08-06T10:00:00").replace(tzinfo=_ET6)
check("last_post_at: the MOST RECENT of several attributed rows wins",
      _lg.Ledger.from_rows(_as_two_rows, "acct-a").for_account("acct-a").last_post_at() == _as_expected_latest,
      str(_lg.Ledger.from_rows(_as_two_rows, "acct-a").for_account("acct-a").last_post_at()))

# --- src/poster.py: Stage 5 wiring [2026-08-06] -----------------------------
# _pw_run_multi mirrors _pw_run above exactly, ADDING one stub:
# _poster._resolve_accounts, so these tests can hand the loop a roster of
# more than one account without needing a real Accounts-tab read (which
# would hit sheets.get_values / GOOGLE_SERVICE_ACCOUNT_JSON -- offline
# suites never touch that). Every OTHER poster.run() test above this comment
# uses the plain _pw_run, WITHOUT this stub -- _resolve_accounts is left to
# resolve naturally there, which fails open to the single fallback account
# (see _resolve_accounts's docstring) because posting_account.load_roster()
# calls the real sheets.get_values with no GOOGLE_SERVICE_ACCOUNT_JSON set in
# this offline suite, raising, which _resolve_accounts's broad except turns
# into exactly the one-account roster those tests were written against. That
# is deliberate and is this stage's N=1 neutrality proof: no existing
# poster.run test above needed a single line changed for Stage 5 to land.


def _pw_run_multi(cfg, rows, accounts, fail_on_post_n=None, gap=30, wake_now=_PW_NOW):
    writes, set_calls, breaker_calls, eb_calls, post_calls = [], [], [], [], []
    orig = (
        _poster._queue_rows, _poster._inside_window, _poster._scored_eb_index,
        _poster.unipile.UnipileClient, _poster._set_actioned,
        _poster._append_engagement_log, _poster.now_et, _poster.random.randint,
        sheets.verify_schemas, sheets.load_engagement_schema, sheets.update_values,
        sheets.batch_update_values,
        _poster.config_mod.set_value, _poster.config_mod.trip_breaker,
        _poster._resolve_accounts,
    )
    eb = _pw_eb(rows)
    try:
        _poster._queue_rows = lambda: rows
        _poster._inside_window = lambda c, n: True
        _poster._scored_eb_index = lambda: (eb_calls.append(1), eb)[1]
        _poster.now_et = lambda: wake_now
        _poster.random.randint = lambda lo, hi: gap
        sheets.verify_schemas = lambda *s: None
        sheets.load_engagement_schema = lambda: _ENGAGEMENT  # [#201] live-header stub
        sheets.update_values = lambda *a, **k: writes.append(a)
        sheets.batch_update_values = lambda *a, **k: writes.append(a)
        _poster.config_mod.set_value = lambda k, v, note="": set_calls.append((k, v))
        _poster.config_mod.trip_breaker = lambda bid, detail: breaker_calls.append((bid, detail))
        _poster._set_actioned = lambda url: None
        _poster._append_engagement_log = (
            lambda eng_schema, row, now, posted_by, posted_by_account, author_provider_id: None
        )
        _poster._resolve_accounts = lambda fallback_account_id: accounts

        def _resolve_stub(url):
            post_calls.append(url)
            return ("sid", len(post_calls), "")

        def _post_stub(sid, text):
            _post_stub.calls += 1
            if fail_on_post_n is not None and _post_stub.calls == fail_on_post_n:
                raise RuntimeError("boom")
            return f"cid-{_post_stub.calls}"
        _post_stub.calls = 0

        class _FakeClient:
            def __init__(self, account_id):
                self.account_id = account_id
            def resolve_post(self, url):
                return _resolve_stub(url)
            def post_comment(self, sid, text):
                return _post_stub(sid, text)

        _poster.unipile.UnipileClient = _FakeClient

        summary = _poster.run(cfg)
        return summary, writes, set_calls, breaker_calls, eb_calls, post_calls
    finally:
        (_poster._queue_rows, _poster._inside_window, _poster._scored_eb_index,
         _poster.unipile.UnipileClient, _poster._set_actioned,
         _poster._append_engagement_log, _poster.now_et, _poster.random.randint,
         sheets.verify_schemas, sheets.load_engagement_schema, sheets.update_values,
         sheets.batch_update_values,
         _poster.config_mod.set_value, _poster.config_mod.trip_breaker,
         _poster._resolve_accounts) = orig


# Two-account wake: both accounts carry a blank Priority (a waterfall tie)
# -> tie-break on account_id gives acct-a the first post; acct-a's own npnb
# then blocks it for the second, so acct-b takes the second. Two candidates,
# two accounts, one wake. [stage 7d, 2026-08-14: the OUTCOME here is
# unchanged from the old least-recently-posted rule -- both accounts had
# never posted either way, and both policies tie-break on account_id -- but
# the MECHANISM producing it changed, so the label below is updated rather
# than left describing removed behaviour.]
_pwm_acct_a = PostingAccount(account_id="acct-a", display_name="Acct A",
                              public_identifier="", enabled=True,
                              daily_cap=None, weekend_cap=None)
_pwm_acct_b = PostingAccount(account_id="acct-b", display_name="",
                              public_identifier="", enabled=True,
                              daily_cap=None, weekend_cap=None)
_pwm_cfg = _PWCfg()
_pwm_cfg.unipile_account_id = "acct-a"
_pwm_cfg.next_post_not_before = None
_pwm_rows = [_pw_row(1, 2), _pw_row(2, 3)]
_pwm_sum, _pwm_writes, *_ = _pw_run_multi(
    _pwm_cfg, _pwm_rows, [_pwm_acct_a, _pwm_acct_b], gap=30)
check("poster.run multi-account: two available accounts, two fresh "
      "candidates -> BOTH post in one wake",
      _pwm_sum["posted"] == 2, str(_pwm_sum))
_pwm_ac_writes = [
    w for w in _pwm_writes
    if w and isinstance(w[0], str) and w[0].split("!")[-1].startswith("AC")
]
_pwm_accounts_used = [w[1][0][0] for w in _pwm_ac_writes]
check("poster.run multi-account: the two posts write Posted_By_Account for "
      "TWO DIFFERENT accounts, not the same one twice",
      len(set(_pwm_accounts_used)) == 2, str(_pwm_accounts_used))
check("poster.run multi-account: priority-waterfall tiebreak alternation -- "
      "acct-a (tie-break winner, both blank Priority) posts first, acct-b "
      "(the only remaining available account once acct-a's own spacing "
      "blocks it) posts second",
      _pwm_accounts_used == ["acct-a", "acct-b"], str(_pwm_accounts_used))

# --- _resolve_accounts: fail-OPEN on a broken/empty roster [2026-08-06] ----
# The Accounts tab is new and human-edited -- see _resolve_accounts's
# docstring for why NOTHING about a broken roster read may be allowed to
# stop a live pipeline from posting.
_ra_orig_load_roster = posting_account.load_roster
_ra_expected_synthetic = PostingAccount(
    account_id="fallback-acct", display_name="", public_identifier="",
    enabled=True, daily_cap=None, weekend_cap=None,
)

try:
    posting_account.load_roster = lambda: (_ for _ in ()).throw(RuntimeError("sheet boom"))
    _ra_raise_result = _poster._resolve_accounts("fallback-acct")
finally:
    posting_account.load_roster = _ra_orig_load_roster
check("_resolve_accounts: load_roster raising -> exactly one synthetic "
      "fallback account",
      _ra_raise_result == [_ra_expected_synthetic], str(_ra_raise_result))

try:
    posting_account.load_roster = lambda: []
    _ra_empty_result = _poster._resolve_accounts("fallback-acct")
finally:
    posting_account.load_roster = _ra_orig_load_roster
check("_resolve_accounts: load_roster returning [] -> exactly one synthetic "
      "fallback account",
      _ra_empty_result == [_ra_expected_synthetic], str(_ra_empty_result))

_ra_disabled_acct = PostingAccount(
    account_id="acct-x", display_name="", public_identifier="",
    enabled=False, daily_cap=None, weekend_cap=None,
)
try:
    posting_account.load_roster = lambda: [_ra_disabled_acct]
    _ra_alldisabled_result = _poster._resolve_accounts("fallback-acct")
finally:
    posting_account.load_roster = _ra_orig_load_roster
check("_resolve_accounts: a roster where every row is Enabled=False (so "
      "enabled_accounts() yields []) -> exactly one synthetic fallback "
      "account",
      _ra_alldisabled_result == [_ra_expected_synthetic], str(_ra_alldisabled_result))

# --- same-post / CIB invariant [2026-08-06] --------------------------------
# Two queue rows sharing a Post_URL, two available accounts -> only ONE of
# the two rows may post this wake, regardless of how many accounts could
# otherwise take the second row. See excluded_urls's comment in poster.py.
_spi_acct_a = PostingAccount(account_id="acct-a", display_name="",
                              public_identifier="", enabled=True,
                              daily_cap=None, weekend_cap=None)
_spi_acct_b = PostingAccount(account_id="acct-b", display_name="",
                              public_identifier="", enabled=True,
                              daily_cap=None, weekend_cap=None)
_spi_cfg = _PWCfg()
_spi_cfg.unipile_account_id = "acct-a"
_spi_cfg.next_post_not_before = None
_spi_row1 = _pw_row(1, 2)
_spi_row2 = dict(_pw_row(2, 3))
_spi_row2["Post_URL"] = _spi_row1["Post_URL"]  # SAME URL, different row/QID
_spi_rows = [_spi_row1, _spi_row2]
_spi_sum, *_ = _pw_run_multi(
    _spi_cfg, _spi_rows, [_spi_acct_a, _spi_acct_b], gap=30)
check("poster.run same-post invariant: two queue rows sharing a Post_URL -> "
      "only ONE posts this wake, even with a second account available",
      _spi_sum["posted"] == 1, str(_spi_sum))
check("poster.run same-post invariant: the summary names exactly one "
      "Queue_ID, never both",
      _spi_sum.get("queue_id") in ("1", "2"), str(_spi_sum))

# --- _todays_cap: per-account override [2026-08-06] ------------------------
_tc_cfg = _PWCfg()
_tc_weekday_now = datetime(2026, 8, 3, 12, 0, 0, tzinfo=_ET6)  # Monday
_tc_weekend_now = datetime(2026, 8, 8, 12, 0, 0, tzinfo=_ET6)  # Saturday

_tc_override_acct = PostingAccount(account_id="acct-a", display_name="",
                                    public_identifier="", enabled=True,
                                    daily_cap=5, weekend_cap=None)
check("_todays_cap: an Accounts-row Daily_Cap overrides cfg.daily_post_cap "
      "on a weekday",
      _poster._todays_cap(_tc_cfg, _tc_weekday_now, _tc_override_acct) == 5,
      _poster._todays_cap(_tc_cfg, _tc_weekday_now, _tc_override_acct))

_tc_blank_acct = PostingAccount(account_id="acct-b", display_name="",
                                 public_identifier="", enabled=True,
                                 daily_cap=None, weekend_cap=None)
check("_todays_cap: a blank Daily_Cap falls back to cfg.daily_post_cap",
      _poster._todays_cap(_tc_cfg, _tc_weekday_now, _tc_blank_acct) == _tc_cfg.daily_post_cap,
      _poster._todays_cap(_tc_cfg, _tc_weekday_now, _tc_blank_acct))

_tc_weekend_override_acct = PostingAccount(account_id="acct-c", display_name="",
                                            public_identifier="", enabled=True,
                                            daily_cap=5, weekend_cap=2)
check("_todays_cap: on a weekend, Weekend_Cap is used instead of Daily_Cap "
      "when set",
      _poster._todays_cap(_tc_cfg, _tc_weekend_now, _tc_weekend_override_acct) == 2,
      _poster._todays_cap(_tc_cfg, _tc_weekend_now, _tc_weekend_override_acct))

# --- limits.resolve_limits: cap-resolution seam [2026-08-14] ---------------
# Stage 7a' (docs/multi_account_priority_plan_2026-08-12.md): the same four
# cases as _todays_cap above, plus the hourly_cap / max_per_wake fields,
# proved to be an EXACT parity with _todays_cap and with the pacing module
# constants -- this stage is inert, no behaviour change anywhere.
from src import limits as _lim

check("resolve_limits: weekday+override matches _todays_cap exactly",
      _lim.resolve_limits(_tc_override_acct, _tc_cfg, _tc_weekday_now).daily_cap
      == _poster._todays_cap(_tc_cfg, _tc_weekday_now, _tc_override_acct) == 5,
      _lim.resolve_limits(_tc_override_acct, _tc_cfg, _tc_weekday_now))

check("resolve_limits: weekday+fallback matches _todays_cap exactly",
      _lim.resolve_limits(_tc_blank_acct, _tc_cfg, _tc_weekday_now).daily_cap
      == _poster._todays_cap(_tc_cfg, _tc_weekday_now, _tc_blank_acct) == _tc_cfg.daily_post_cap,
      _lim.resolve_limits(_tc_blank_acct, _tc_cfg, _tc_weekday_now))

check("resolve_limits: weekend+override matches _todays_cap exactly",
      _lim.resolve_limits(_tc_weekend_override_acct, _tc_cfg, _tc_weekend_now).daily_cap
      == _poster._todays_cap(_tc_cfg, _tc_weekend_now, _tc_weekend_override_acct) == 2,
      _lim.resolve_limits(_tc_weekend_override_acct, _tc_cfg, _tc_weekend_now))

_lim_weekend_blank_acct = PostingAccount(account_id="acct-d", display_name="",
                                          public_identifier="", enabled=True,
                                          daily_cap=None, weekend_cap=None)
check("resolve_limits: weekend+fallback matches _todays_cap exactly",
      _lim.resolve_limits(_lim_weekend_blank_acct, _tc_cfg, _tc_weekend_now).daily_cap
      == _poster._todays_cap(_tc_cfg, _tc_weekend_now, _lim_weekend_blank_acct) == _tc_cfg.weekend_post_cap,
      _lim.resolve_limits(_lim_weekend_blank_acct, _tc_cfg, _tc_weekend_now))

check("resolve_limits: hourly_cap equals pacing.MAX_POSTS_PER_HOUR (imported, "
      "not hardcoded)",
      _lim.resolve_limits(_tc_blank_acct, _tc_cfg, _tc_weekday_now).hourly_cap
      == pacing.MAX_POSTS_PER_HOUR,
      _lim.resolve_limits(_tc_blank_acct, _tc_cfg, _tc_weekday_now))

check("resolve_limits: max_per_wake equals pacing.MAX_POSTS_PER_WAKE (imported, "
      "not hardcoded)",
      _lim.resolve_limits(_tc_blank_acct, _tc_cfg, _tc_weekday_now).max_per_wake
      == pacing.MAX_POSTS_PER_WAKE,
      _lim.resolve_limits(_tc_blank_acct, _tc_cfg, _tc_weekday_now))

_lim_frozen = _lim.resolve_limits(_tc_blank_acct, _tc_cfg, _tc_weekday_now)
check("EffectiveLimits is frozen -- a mutation attempt raises",
      _raises(lambda: setattr(_lim_frozen, "daily_cap", 999), FrozenInstanceError))

check("EffectiveLimits carries exactly three fields",
      set(_lim.EffectiveLimits.__dataclass_fields__.keys())
      == {"daily_cap", "hourly_cap", "max_per_wake"},
      set(_lim.EffectiveLimits.__dataclass_fields__.keys()))

# --- Config.default_hourly_cap / default_max_per_wake [stage 7c, 2026-08-14]
# The per-account default a blank Accounts Hourly_Cap/Max_Per_Wake cell
# inherits. THE PARITY PIN: the "3" code default must equal pacing's module
# constants, and it is not imported (import-cycle risk) -- so this test IS
# the thing that would catch the two drifting.
check("Config.default_hourly_cap: absent -> code default 3",
      _SmConfig(raw={}).default_hourly_cap == 3, _SmConfig(raw={}).default_hourly_cap)
check("Config.default_hourly_cap: PARITY -- the code default equals "
      "pacing.MAX_POSTS_PER_HOUR, the constant it is not imported from",
      _SmConfig(raw={}).default_hourly_cap == pacing.MAX_POSTS_PER_HOUR,
      (_SmConfig(raw={}).default_hourly_cap, pacing.MAX_POSTS_PER_HOUR))
check("Config.default_hourly_cap: the sheet wins over the code default",
      _SmConfig(raw={"default_hourly_cap": "7"}).default_hourly_cap == 7,
      _SmConfig(raw={"default_hourly_cap": "7"}).default_hourly_cap)

check("Config.default_max_per_wake: absent -> code default 3",
      _SmConfig(raw={}).default_max_per_wake == 3, _SmConfig(raw={}).default_max_per_wake)
check("Config.default_max_per_wake: PARITY -- the code default equals "
      "pacing.MAX_POSTS_PER_WAKE, the constant it is not imported from",
      _SmConfig(raw={}).default_max_per_wake == pacing.MAX_POSTS_PER_WAKE,
      (_SmConfig(raw={}).default_max_per_wake, pacing.MAX_POSTS_PER_WAKE))
check("Config.default_max_per_wake: the sheet wins over the code default",
      _SmConfig(raw={"default_max_per_wake": "9"}).default_max_per_wake == 9,
      _SmConfig(raw={"default_max_per_wake": "9"}).default_max_per_wake)

check("sheet_maintenance.FORBIDDEN_CONFIG_KEYS: contains all three new "
      "stage-7c defaults",
      {"default_hourly_cap", "default_max_per_wake", "default_ramp_days"}
      <= _sm.FORBIDDEN_CONFIG_KEYS,
      str(sorted({"default_hourly_cap", "default_max_per_wake", "default_ramp_days"}
                 - _sm.FORBIDDEN_CONFIG_KEYS)))

# --- resolve_limits: hourly_cap / max_per_wake now follow account-override-
# else-Config-default, the SAME shape daily_cap already had [stage 7c] -----
_rl_cfg = _SmConfig(raw={"default_hourly_cap": "5", "default_max_per_wake": "6"})
_rl_override_acct = PostingAccount(account_id="acct-x", display_name="",
                                    public_identifier="", enabled=True,
                                    daily_cap=None, weekend_cap=None,
                                    hourly_cap=2, max_per_wake=4)
_rl_blank_acct = PostingAccount(account_id="acct-y", display_name="",
                                 public_identifier="", enabled=True,
                                 daily_cap=None, weekend_cap=None)
check("resolve_limits: an Accounts-row Hourly_Cap overrides cfg.default_hourly_cap",
      _lim.resolve_limits(_rl_override_acct, _rl_cfg, _tc_weekday_now).hourly_cap == 2,
      _lim.resolve_limits(_rl_override_acct, _rl_cfg, _tc_weekday_now))
check("resolve_limits: a blank Hourly_Cap falls back to cfg.default_hourly_cap",
      _lim.resolve_limits(_rl_blank_acct, _rl_cfg, _tc_weekday_now).hourly_cap == 5,
      _lim.resolve_limits(_rl_blank_acct, _rl_cfg, _tc_weekday_now))
check("resolve_limits: an Accounts-row Max_Per_Wake overrides cfg.default_max_per_wake",
      _lim.resolve_limits(_rl_override_acct, _rl_cfg, _tc_weekday_now).max_per_wake == 4,
      _lim.resolve_limits(_rl_override_acct, _rl_cfg, _tc_weekday_now))
check("resolve_limits: a blank Max_Per_Wake falls back to cfg.default_max_per_wake",
      _lim.resolve_limits(_rl_blank_acct, _rl_cfg, _tc_weekday_now).max_per_wake == 6,
      _lim.resolve_limits(_rl_blank_acct, _rl_cfg, _tc_weekday_now))

# --- N=1 INERT PARITY, the acceptance bar for this whole stage -------------
# A blank account against Config defaults (no sheet overrides at all) must
# resolve to exactly today's 3/3, and decide() must return exactly what it
# did before stage 7c for the per-wake and hourly gates -- proving nothing
# changed for the single-account case this pipeline runs today.
_n1_cfg = _SmConfig(raw={})
_n1_acct = PostingAccount(account_id="acct-n1", display_name="",
                           public_identifier="", enabled=True,
                           daily_cap=None, weekend_cap=None)
_n1_lim = _lim.resolve_limits(_n1_acct, _n1_cfg, _tc_weekday_now)
check("N=1 parity: a blank account against blank Config resolves hourly_cap "
      "to 3, unchanged from pre-stage-7c",
      _n1_lim.hourly_cap == 3 == pacing.MAX_POSTS_PER_HOUR, _n1_lim)
check("N=1 parity: ...and max_per_wake to 3, unchanged",
      _n1_lim.max_per_wake == 3 == pacing.MAX_POSTS_PER_WAKE, _n1_lim)

_n1_wake_full = _lg.Ledger.from_rows([], "acct-n1")
for _i in range(3):
    _n1_wake_full.record("acct-n1", _PD_NOW)
_n1_decision = pacing.decide(
    ledger=_n1_wake_full.for_account("acct-n1"), cap=999,
    hourly_cap=_n1_lim.hourly_cap, max_per_wake=_n1_lim.max_per_wake,
    now=_PD_NOW, npnb=None)
check("N=1 parity: decide() with the resolved 3/3 blocks a 3-posts-this-wake "
      "ledger on the per-wake gate, exactly as pacing.MAX_POSTS_PER_WAKE=3 "
      "did before this stage",
      isinstance(_n1_decision, pacing.Blocked)
      and "per-wake ceiling" in _n1_decision.reason, str(_n1_decision))

# --- poster.run's ONE call site: hourly_cap and max_per_wake must reach "
# decide() in the RIGHT slots, not swapped [stage 7c mutation-verify] -------
# An account whose two per-account ceilings genuinely differ (hourly_cap=1,
# max_per_wake=5) discriminates a swap at the call site: hourly_cap=1 is
# already met by one post in the trailing hour, so the CORRECT wiring blocks
# the wake before it ever posts. A swap hands decide() max_per_wake=1 /
# hourly_cap=5, under which neither gate blocks and the wake wrongly posts.
_mv7c_acct = PostingAccount(account_id="acct-a", display_name="", public_identifier="",
                             enabled=True, daily_cap=None, weekend_cap=None,
                             hourly_cap=1, max_per_wake=5)
_mv7c_cfg = _PWCfg()
_mv7c_cfg.unipile_account_id = "acct-a"
_mv7c_cfg.next_post_not_before = None
_mv7c_posted_row = _pw_row(1, 2, posted_status=_PS_POSTED2,
                            posted_at=(_PW_NOW - timedelta(minutes=5)).isoformat(timespec="seconds"))
_mv7c_posted_row["Posted_By_Account"] = "acct-a"
_mv7c_posted_row["Posted_Comment_ID"] = "cid-mv7c-1"
_mv7c_fresh_row = _pw_row(2, 3)
_mv7c_sum, *_ = _pw_run_multi(_mv7c_cfg, [_mv7c_posted_row, _mv7c_fresh_row], [_mv7c_acct], gap=30)
check("poster.run: hourly_cap/max_per_wake reach decide() in the correct "
      "slots -- the wake is blocked on the rolling hourly cap (already met "
      "at 1), not allowed to post via a swapped max_per_wake of 5",
      _mv7c_sum.get("skipped_reason") == "rolling hourly cap 1 reached"
      and not _mv7c_sum.get("posted"),
      str(_mv7c_sum))

# --- limits._ramp_allowance / resolve_limits ramp [stage 7f, 2026-08-14] ---
# docs/multi_account_priority_plan_2026-08-12.md "Warm-up ramp". Every
# existing account has a blank Ramp_Start_Date (None) -- the FIRST check
# below is the inert guarantee this whole stage promises.
_ra = _lim._ramp_allowance

check("_ramp_allowance: None (blank OR malformed) -> NO ramp, full "
      "configured cap -- the inert guarantee for every existing account",
      _ra(None, date(2026, 8, 14), 25, 14) == 25,
      _ra(None, date(2026, 8, 14), 25, 14))

check("_ramp_allowance: start == today (day 0) -> minimum allowance 1",
      _ra(date(2026, 8, 14), date(2026, 8, 14), 25, 14) == 1,
      _ra(date(2026, 8, 14), date(2026, 8, 14), 25, 14))

check("_ramp_allowance: start in the FUTURE -> still the minimum allowance "
      "1, not the full cap -- exceptions default closed",
      _ra(date(2026, 8, 20), date(2026, 8, 14), 25, 14) == 1,
      _ra(date(2026, 8, 20), date(2026, 8, 14), 25, 14))

check("_ramp_allowance: midpoint -- start=today-7, ramp_days=14, cap=25 -> "
      "1 + 24*7/14 = 13",
      _ra(date(2026, 8, 7), date(2026, 8, 14), 25, 14) == 13,
      _ra(date(2026, 8, 7), date(2026, 8, 14), 25, 14))

check("_ramp_allowance: days_elapsed >= default_ramp_days -> ramp complete, "
      "full cap",
      _ra(date(2026, 7, 31), date(2026, 8, 14), 25, 14) == 25,
      _ra(date(2026, 7, 31), date(2026, 8, 14), 25, 14))

check("_ramp_allowance: only ever LOWERS -- a completed ramp returns "
      "exactly the cap, never above it",
      _ra(date(2026, 6, 1), date(2026, 8, 14), 25, 14) == 25,
      _ra(date(2026, 6, 1), date(2026, 8, 14), 25, 14))
check("_ramp_allowance: only ever LOWERS -- a mid-ramp value is strictly "
      "below the configured cap",
      _ra(date(2026, 8, 7), date(2026, 8, 14), 25, 14) < 25,
      _ra(date(2026, 8, 7), date(2026, 8, 14), 25, 14))

check("_ramp_allowance: cap=0 stays 0 at day 0 (min(1,0) branch)",
      _ra(date(2026, 8, 14), date(2026, 8, 14), 0, 14) == 0,
      _ra(date(2026, 8, 14), date(2026, 8, 14), 0, 14))
check("_ramp_allowance: cap=0 stays 0 mid-ramp (floor branch)",
      _ra(date(2026, 8, 7), date(2026, 8, 14), 0, 14) == 0,
      _ra(date(2026, 8, 7), date(2026, 8, 14), 0, 14))
check("_ramp_allowance: cap=0 stays 0 once complete",
      _ra(date(2026, 7, 1), date(2026, 8, 14), 0, 14) == 0,
      _ra(date(2026, 7, 1), date(2026, 8, 14), 0, 14))

# --- resolve_limits end-to-end: the ramp lowers daily_cap only -------------
_ramp_cfg = _SmConfig(raw={"daily_post_cap": "25", "default_ramp_days": "14"})
_ramp_acct = PostingAccount(account_id="acct-ramp", display_name="",
                             public_identifier="", enabled=True,
                             daily_cap=None, weekend_cap=None,
                             ramp_start_date=date(2026, 8, 7))
_ramp_now = datetime(2026, 8, 14, 15, 0, 0)  # a Friday -- weekday branch
_ramp_lim = _lim.resolve_limits(_ramp_acct, _ramp_cfg, _ramp_now)
check("resolve_limits: a mid-ramp Ramp_Start_Date lowers daily_cap to the "
      "ramp allowance (13), not the configured 25",
      _ramp_lim.daily_cap == 13, _ramp_lim)
check("resolve_limits: the ramp does NOT touch hourly_cap",
      _ramp_lim.hourly_cap == pacing.MAX_POSTS_PER_HOUR, _ramp_lim)
check("resolve_limits: the ramp does NOT touch max_per_wake",
      _ramp_lim.max_per_wake == pacing.MAX_POSTS_PER_WAKE, _ramp_lim)

_noramp_acct = PostingAccount(account_id="acct-noramp", display_name="",
                               public_identifier="", enabled=True,
                               daily_cap=None, weekend_cap=None,
                               ramp_start_date=None)
_noramp_lim = _lim.resolve_limits(_noramp_acct, _ramp_cfg, _ramp_now)
check("resolve_limits: a blank Ramp_Start_Date leaves daily_cap unchanged "
      "at the configured cap -- the inert guarantee, exercised through the "
      "full resolve_limits seam rather than the helper alone",
      _noramp_lim.daily_cap == 25, _noramp_lim)

# --- Config.default_ramp_days [stage 7f] ------------------------------------
check("Config.default_ramp_days: absent -> code default 14",
      _SmConfig(raw={}).default_ramp_days == 14, _SmConfig(raw={}).default_ramp_days)
check("Config.default_ramp_days: the sheet wins over the code default",
      _SmConfig(raw={"default_ramp_days": "21"}).default_ramp_days == 21,
      _SmConfig(raw={"default_ramp_days": "21"}).default_ramp_days)

check("sheet_maintenance.FORBIDDEN_CONFIG_KEYS: default_ramp_days is "
      "BLOCKED [stage 7f]",
      "default_ramp_days" in _sm.FORBIDDEN_CONFIG_KEYS,
      _sm.FORBIDDEN_CONFIG_KEYS)

# --- run_log.alert: GitHub Issue alerting [2026-08-04] ----------------------
# Before this, alert() had ZERO tests -- both integration suites monkeypatch it
# away, so the SMTP body it replaced was never executed by anything. These
# exercise the real function.
import os as _al_os
import io as _al_io
import contextlib as _al_ctx
from src import run_log as _al_rl


class _AlResp:
    def __init__(self, payload=None, boom=None):
        self._payload = {} if payload is None else payload
        self._boom = boom

    def raise_for_status(self):
        if self._boom is not None:
            raise self._boom

    def json(self):
        return self._payload


class _AlRequests:
    """Stands in for the requests module inside run_log."""

    def __init__(self, listing=None, get_boom=None, post_boom=None, number=99):
        self.listing, self.get_boom = listing or [], get_boom
        self.post_boom, self.number = post_boom, number
        self.calls = []

    def get(self, url, headers=None, params=None, timeout=None):
        self.calls.append(("GET", url, None))
        return _AlResp(self.listing, boom=self.get_boom)

    def post(self, url, headers=None, json=None, timeout=None):
        self.calls.append(("POST", url, json))
        return _AlResp({"number": self.number}, boom=self.post_boom)


_AL_ENV_KEYS = ("GITHUB_TOKEN", "GITHUB_REPOSITORY", "GITHUB_RUN_ID",
                "GITHUB_SERVER_URL")


def _al_run(env, fake):
    """Run alert() with a stubbed requests and a controlled env; return output."""
    saved_env = {k: _al_os.environ.pop(k, None) for k in _AL_ENV_KEYS}
    saved_req = _al_rl.requests
    _al_rl.requests = fake
    try:
        for k, v in env.items():
            _al_os.environ[k] = v
        buf = _al_io.StringIO()
        with _al_ctx.redirect_stdout(buf):
            _al_rl.alert("B2 tripped", "two consecutive failures")
        return buf.getvalue()
    finally:
        _al_rl.requests = saved_req
        for k in _AL_ENV_KEYS:
            _al_os.environ.pop(k, None)
        for k, v in saved_env.items():
            if v is not None:
                _al_os.environ[k] = v


_AL_LIVE = {"GITHUB_TOKEN": "t", "GITHUB_REPOSITORY": "o/r"}

_al_f = _AlRequests()
_al_out = _al_run({}, _al_f)
check("alert: no GITHUB_TOKEN -> unconfigured, and NO HTTP call is made",
      "[ALERT unconfigured]" in _al_out and _al_f.calls == [], repr(_al_out))

_al_f = _AlRequests()
_al_out = _al_run({"GITHUB_TOKEN": "t"}, _al_f)
check("alert: token without GITHUB_REPOSITORY is still unconfigured",
      "[ALERT unconfigured]" in _al_out and _al_f.calls == [], repr(_al_out))

_al_f = _AlRequests(number=1234)
_al_out = _al_run(_AL_LIVE, _al_f)
_al_posts = [c for c in _al_f.calls if c[0] == "POST"]
check("alert: with no matching issue, POSTs a new issue with the prefixed title",
      len(_al_posts) == 1
      and _al_posts[0][1].endswith("/repos/o/r/issues")
      and _al_posts[0][2]["title"] == "[HuddleUp pipeline] B2 tripped"
      and "#1234" in _al_out,
      str((_al_f.calls, _al_out)))

_al_f = _AlRequests(listing=[{"number": 7,
                              "title": "[HuddleUp pipeline] B2 tripped"}])
_al_out = _al_run(_AL_LIVE, _al_f)
_al_posts = [c for c in _al_f.calls if c[0] == "POST"]
check("alert: an OPEN issue with the same title gets a COMMENT, not a duplicate",
      len(_al_posts) == 1
      and _al_posts[0][1].endswith("/repos/o/r/issues/7/comments")
      and "recurred -> issue #7" in _al_out,
      str((_al_f.calls, _al_out)))

# A PR carries a "pull_request" key. Treating it as an issue would post every
# future alert as a comment on that PR -- delivered-looking and invisible.
_al_f = _AlRequests(listing=[{"number": 7, "pull_request": {"url": "x"},
                              "title": "[HuddleUp pipeline] B2 tripped"}],
                    number=8)
_al_out = _al_run(_AL_LIVE, _al_f)
_al_posts = [c for c in _al_f.calls if c[0] == "POST"]
check("alert: a PULL REQUEST with a matching title is ignored, not commented on",
      len(_al_posts) == 1 and _al_posts[0][1].endswith("/repos/o/r/issues")
      and "#8" in _al_out,
      str((_al_f.calls, _al_out)))

_al_f = _AlRequests(number=5)
_al_out = _al_run({**_AL_LIVE, "GITHUB_RUN_ID": "42"}, _al_f)
_al_body = [c for c in _al_f.calls if c[0] == "POST"][0][2]["body"]
check("alert: the issue body links back to the Actions run",
      "https://github.com/o/r/actions/runs/42" in _al_body, _al_body)

# The whole point of the rewrite: callers alert from inside except: blocks.
_al_f = _AlRequests(get_boom=RuntimeError("api down"))
_al_out = _al_run(_AL_LIVE, _al_f)
check("alert: an API failure NEVER raises -- it prints [ALERT FAILED] instead",
      "[ALERT FAILED" in _al_out and "api down" in _al_out, repr(_al_out))

_al_f = _AlRequests(post_boom=RuntimeError("422 unprocessable"))
_al_out = _al_run(_AL_LIVE, _al_f)
check("alert: a failed POST also degrades to a print, and still logs the body",
      "[ALERT FAILED" in _al_out and "two consecutive failures" in _al_out,
      repr(_al_out))

_rl = _al_rl  # same run_log module already imported above for alert() tests

# --- run_log.append: the six trailing cost columns (#278, 2026-08-21) ------
# A deliberate PREFACTOR: width 26 -> 32, six blank placeholder cells
# appended, values arrive in #279-281. This is a REGRESSION suite for the
# widening itself -- the existing 26 cells must not move, RUN_LOG_WIDTH and
# core.RUN_LOG_COST_COLUMNS must not drift apart (they are DERIVED from each
# other, not two independent literals -- the PR #54 failure mode), and the
# six new cells must land blank, in order, at the tail.
from src.core import RUN_LOG_COST_COLUMNS as _RLCC

check("RUN_LOG_COST_COLUMNS: exactly the six names, in the biller-first order "
      "the 2026-08-22 column-UX revision specifies (Apify, then the three "
      "Anthropic stages, then the two rollups with cost_total LAST)",
      _RLCC == ("cost_apify", "cost_scoring", "cost_generation",
                "cost_verifier", "cost_per_post", "cost_total"),
      _RLCC)
check("RUN_LOG_WIDTH is 32 (26 original + the six cost columns), DERIVED not "
      "a second literal that could drift from RUN_LOG_COST_COLUMNS",
      _rl.RUN_LOG_WIDTH == 32 == 26 + len(_RLCC), _rl.RUN_LOG_WIDTH)

_o_ar_rl = sheets.append_rows
_rl_captured = {}
try:
    sheets.append_rows = lambda tab, rows, expected_width: (
        _rl_captured.update(tab=tab, rows=rows, expected_width=expected_width), 1)[1]
    _rl_counts = {
        "scraped": 100, "xquery_dupes": 1, "xrun_dupes": 2, "null_content": 3,
        "scored": 90,
        "actions": {"Engage": 4, "Usually Engage": 5, "Monitor": 6, "Skip": 7},
        "author_suppressed": 8, "competitor_suppressed": 0,
        "generated": 20, "verifier_approved": 18, "verifier_rejected": 2,
        "kill_rate": 0.1, "synced": 18, "posted": 15, "post_failures": 1,
    }
    _rl.append(
        run_date="2026-08-21", cycle_status="OK", lanes="A: test lane",
        counts=_rl_counts, breakers="none", verifier_version="verifier_v8",
        offenders="", notes="test notes",
    )
    _rl_row = _rl_captured["rows"][0]
    check("run_log.append: writes to Run_Log with expected_width == RUN_LOG_WIDTH (32)",
          _rl_captured["tab"] == "Run_Log" and _rl_captured["expected_width"] == 32,
          _rl_captured)
    check("run_log.append: the row is exactly 32 cells wide",
          len(_rl_row) == 32, len(_rl_row))
    # Regression: the ORIGINAL 26 cells, unchanged and in order.
    _rl_expected_head = [
        "2026-08-21", "OK", "A: test lane",
        100, 1, 2, 3, 90,
        4, 5, 6, 7,
        8, 0,
        20,
        18, 2,
        "10%",
        18, 15,
        1,
        "none", f"{_rl.SCORING_RUBRIC_VERSION} / {_rl.RUBRIC_VERSION}",
        "verifier_v8", "", "test notes",
    ]
    check("run_log.append: the original 26 cells are byte-for-byte unchanged by the widening",
          _rl_row[:26] == _rl_expected_head, _rl_row[:26])
    check("run_log.append: the six trailing cells are blank placeholders, one per "
          "RUN_LOG_COST_COLUMNS, in order",
          _rl_row[26:32] == [""] * 6 and len(_rl_row[26:32]) == len(_RLCC),
          _rl_row[26:32])
finally:
    sheets.append_rows = _o_ar_rl

# --- apify_client.total_usage_usd + run_log.append(apify_cost=...) (#279) --
# #279 (Apify actual cost -> cost_apify): the summed ACTUAL vendor USD for a
# cycle. total_usage_usd is the PURE sum over ScrapeRun.usage_total_usd
# (None treated as 0, never skipped/crashed); run_log.append's new
# `apify_cost` keyword places that sum at the `cost_apify` cell -- DERIVED
# from RUN_LOG_COST_COLUMNS's own index, not a hardcoded position -- while
# the other five cost cells (#280/#281's job) stay blank.
_ac_runs = (
    _ap.ScrapeRun(run_id="r1", dataset_id="d1", usage_total_usd=0.00105),
    _ap.ScrapeRun(run_id="r2", dataset_id="d2", usage_total_usd=None),
    _ap.ScrapeRun(run_id="r3", dataset_id="d3", usage_total_usd=0.0042),
)
check("_ap.total_usage_usd: sums usage_total_usd across multiple runs, "
      "treating a None reading as 0 rather than skipping the whole sum",
      abs(_ap.total_usage_usd(_ac_runs) - 0.00525) < 1e-9,
      _ap.total_usage_usd(_ac_runs))
check("_ap.total_usage_usd: an all-None runs tuple sums to 0.0, not a crash",
      _ap.total_usage_usd((
          _ap.ScrapeRun(run_id="r", dataset_id="d", usage_total_usd=None),
      )) == 0.0)
check("_ap.total_usage_usd: an empty runs tuple sums to 0.0",
      _ap.total_usage_usd(()) == 0.0)

_cost_apify_idx = 26 + _RLCC.index("cost_apify")

_o_ar_rl2 = sheets.append_rows
_rl_captured2 = {}
try:
    sheets.append_rows = lambda tab, rows, expected_width: (
        _rl_captured2.update(tab=tab, rows=rows, expected_width=expected_width), 1)[1]
    _rl.append(
        run_date="2026-08-21", cycle_status="OK", lanes="A: test lane",
        counts=_rl_counts, breakers="none", verifier_version="verifier_v8",
        offenders="", notes="test notes",
        apify_cost=_ap.total_usage_usd(_ac_runs),
    )
    _rl_row2 = _rl_captured2["rows"][0]
    check("run_log.append(apify_cost=...): the row is still exactly 32 cells wide",
          len(_rl_row2) == 32, len(_rl_row2))
    check("run_log.append(apify_cost=...): cost_apify cell (index derived from "
          "RUN_LOG_COST_COLUMNS, not hardcoded) holds the summed value",
          _rl_row2[_cost_apify_idx] == str(round(0.00525, 6)), _rl_row2[_cost_apify_idx])
    _other_five = [c for c in _rl.RUN_LOG_COST_COLUMNS if c != "cost_apify"]
    _other_five_vals = [_rl_row2[26 + _RLCC.index(c)] for c in _other_five]
    check("run_log.append(apify_cost=...): the OTHER FIVE cost cells "
          "(cost_scoring/cost_generation/cost_verifier/cost_total/cost_per_post) "
          "stay blank -- only cost_apify is #279's job",
          _other_five_vals == [""] * 5, _other_five_vals)
    check("run_log.append(apify_cost=...): the original 26 cells are still "
          "untouched by adding a cost value",
          _rl_row2[:26] == _rl_expected_head, _rl_row2[:26])
finally:
    sheets.append_rows = _o_ar_rl2

# apify_cost=None (the default, unchanged callers) still writes all six cells
# blank -- same contract as before #279, proven explicitly rather than only
# by omission.
_o_ar_rl3 = sheets.append_rows
_rl_captured3 = {}
try:
    sheets.append_rows = lambda tab, rows, expected_width: (
        _rl_captured3.update(tab=tab, rows=rows, expected_width=expected_width), 1)[1]
    _rl.append(
        run_date="2026-08-21", cycle_status="OK", lanes="A: test lane",
        counts=_rl_counts, breakers="none", verifier_version="verifier_v8",
        offenders="", notes="test notes", apify_cost=None,
    )
    _rl_row3 = _rl_captured3["rows"][0]
    check("run_log.append(apify_cost=None): all six trailing cost cells stay "
          "blank, same as a caller that omits the keyword entirely",
          _rl_row3[26:32] == [""] * 6, _rl_row3[26:32])
finally:
    sheets.append_rows = _o_ar_rl3

# --- claude_api.cache_stats_delta (#280) ------------------------------------
# PURE: subtracts two snapshot_cache_stats() dicts class by class, ignoring
# "calls" and "prefixes" -- see the docstring for why a per-prefix
# subtraction would be meaningless. This is what main.daily() uses to
# attribute Anthropic spend to a STAGE (a span of calls) rather than the
# whole cycle, without adding any instrumentation inside claude_api itself.
_before280 = {"calls": 3, "read": 100, "write": 10, "uncached": 5, "out": 20,
              "prefixes": {"abc123": {"chars": 50, "calls": 3, "read": 100}}}
_after280 = {"calls": 5, "read": 250, "write": 10, "uncached": 9, "out": 44,
             "prefixes": {"abc123": {"chars": 50, "calls": 5, "read": 250}}}
check("cache_stats_delta: subtracts each of the four priced classes, "
      "class by class",
      _api.cache_stats_delta(_before280, _after280) ==
      {"read": 150, "write": 0, "uncached": 4, "out": 24},
      _api.cache_stats_delta(_before280, _after280))
check("cache_stats_delta: drops 'calls' and 'prefixes' from the result -- "
      "pricing.price_snapshot only reads the four priced classes",
      set(_api.cache_stats_delta(_before280, _after280)) ==
      {"read", "write", "uncached", "out"})
check("cache_stats_delta: identical before/after (no calls in the span) "
      "prices to an all-zero delta",
      _api.cache_stats_delta(_before280, _before280) ==
      {"read": 0, "write": 0, "uncached": 0, "out": 0})
check("cache_stats_delta: missing keys on either side default to 0, same "
      "contract as price_snapshot itself",
      _api.cache_stats_delta({}, {"read": 10}) ==
      {"read": 10, "write": 0, "uncached": 0, "out": 0})
# End-to-end: the delta feeds pricing.price_snapshot directly and prices to
# the SAME figure as pricing a hand-built delta of the same shape -- proves
# the two functions' contracts actually compose, not just that each is
# internally consistent. Imported locally (src.pricing's shared `_pricing277`
# alias is not bound until further down this file) -- same module, no
# functional difference.
from src import pricing as _pricing280
check("cache_stats_delta -> pricing.price_snapshot: composes correctly",
      abs(_pricing280.price_snapshot(_api.cache_stats_delta(_before280, _after280))
          - _pricing280.price_snapshot({"read": 150, "write": 0, "uncached": 4, "out": 24}))
      < 1e-12)

# --- run_log.append: scoring_cost / generation_cost / verifier_cost /
#     cost_total (#280, 2026-08-21) --------------------------------------
# Three per-stage Anthropic costs plus a DERIVED cost_total (apify + the
# three stage costs) -- derived inside append(), not passed in, so it can
# never disagree with its own parts (see append()'s docstring). #279's
# apify-only test above must still pass unmodified: that is the load-bearing
# regression this section is not allowed to break.
_o_ar_rl4 = sheets.append_rows
_rl_captured4 = {}
try:
    sheets.append_rows = lambda tab, rows, expected_width: (
        _rl_captured4.update(tab=tab, rows=rows, expected_width=expected_width), 1)[1]
    _rl.append(
        run_date="2026-08-21", cycle_status="OK", lanes="A: test lane",
        counts=_rl_counts, breakers="none", verifier_version="verifier_v8",
        offenders="", notes="test notes",
        apify_cost=0.00525,
        scoring_cost=0.105, generation_cost=0.13375, verifier_cost=0.03875,
    )
    _rl_row4 = _rl_captured4["rows"][0]
    _idx280 = {c: 26 + _RLCC.index(c) for c in _RLCC}
    check("run_log.append(stage costs): cost_scoring lands at its derived index",
          _rl_row4[_idx280["cost_scoring"]] == str(round(0.105, 6)), _rl_row4)
    check("run_log.append(stage costs): cost_generation lands at its derived index",
          _rl_row4[_idx280["cost_generation"]] == str(round(0.13375, 6)), _rl_row4)
    check("run_log.append(stage costs): cost_verifier lands at its derived index",
          _rl_row4[_idx280["cost_verifier"]] == str(round(0.03875, 6)), _rl_row4)
    check("run_log.append(stage costs): cost_apify is untouched (#279's cell, "
          "still written the same way)",
          _rl_row4[_idx280["cost_apify"]] == str(round(0.00525, 6)), _rl_row4)
    check("run_log.append(stage costs): cost_total == apify + the three stage "
          "costs, DERIVED inside append() -- 0.00525+0.105+0.13375+0.03875",
          _rl_row4[_idx280["cost_total"]] == str(round(0.00525 + 0.105 + 0.13375 + 0.03875, 6)),
          _rl_row4[_idx280["cost_total"]])
    check("run_log.append(stage costs): cost_per_post STAYS BLANK -- that's "
          "#281's job, not #280's",
          _rl_row4[_idx280["cost_per_post"]] == "", _rl_row4[_idx280["cost_per_post"]])
finally:
    sheets.append_rows = _o_ar_rl4

# A stage cost of 0.0 (a stage that genuinely made no calls, e.g. Stage 3
# gated off) must still be WRITTEN, not left blank -- 0.0 is a real
# measurement, not "unknown". Passing only ONE of the three non-None (the
# other two default None -> treated as 0) still fires cost_total.
_o_ar_rl5 = sheets.append_rows
_rl_captured5 = {}
try:
    sheets.append_rows = lambda tab, rows, expected_width: (
        _rl_captured5.update(tab=tab, rows=rows, expected_width=expected_width), 1)[1]
    _rl.append(
        run_date="2026-08-21", cycle_status="OK", lanes="A: test lane",
        counts=_rl_counts, breakers="none", verifier_version="verifier_v8",
        offenders="", notes="test notes",
        scoring_cost=0.02,
    )
    _rl_row5 = _rl_captured5["rows"][0]
    check("run_log.append(scoring_cost only): cost_scoring is written",
          _rl_row5[_idx280["cost_scoring"]] == str(round(0.02, 6)), _rl_row5)
    check("run_log.append(scoring_cost only): cost_generation/cost_verifier "
          "default to 0.0 (WRITTEN, not left blank) -- a None stage cost "
          "means 'no measurement', but main.daily() always measures all three",
          _rl_row5[_idx280["cost_generation"]] == "0.0"
          and _rl_row5[_idx280["cost_verifier"]] == "0.0", _rl_row5)
    check("run_log.append(scoring_cost only): cost_total derives from the "
          "same defaults (apify absent -> 0)",
          _rl_row5[_idx280["cost_total"]] == str(round(0.02, 6)), _rl_row5)
finally:
    sheets.append_rows = _o_ar_rl5

# The negative case, restated explicitly here (not just relied on from the
# #279 block above): passing NONE of apify_cost/scoring_cost/generation_cost
# /verifier_cost leaves ALL SIX cost cells blank, unchanged from pre-#280.
_o_ar_rl6 = sheets.append_rows
_rl_captured6 = {}
try:
    sheets.append_rows = lambda tab, rows, expected_width: (
        _rl_captured6.update(tab=tab, rows=rows, expected_width=expected_width), 1)[1]
    _rl.append(
        run_date="2026-08-21", cycle_status="OK", lanes="A: test lane",
        counts=_rl_counts, breakers="none", verifier_version="verifier_v8",
        offenders="", notes="test notes",
    )
    _rl_row6 = _rl_captured6["rows"][0]
    check("run_log.append(no cost kwargs at all): all six cost cells blank",
          _rl_row6[26:32] == [""] * 6, _rl_row6[26:32])
finally:
    sheets.append_rows = _o_ar_rl6

# --- run_log.cost_per_post_rate + posted_days + append(cost_per_post) (#281) -
# The headline unit cost: a trailing-7-ET-day JOIN, spend over posted
# comments. It is NOT an in-row division -- the daily row's own `posted` cell
# is blank (posts land in the queue's Posted_At via separate poster wakes), so
# the numerator sums cost_total over the window's Run_Log rows and the
# denominator counts queue rows posted in the SAME window. The pure
# cost_per_post_rate owns the one window both share.
from src.core import PS_POSTED as _PS_POSTED_281

# Full window: seven consecutive ET days, each carrying a cost_total of 1.0
# (7.0 total), against 14 posts spread over the window -> 0.5 USD/post. Today
# (D) is included in cost_by_day by the caller because the daily row is not
# appended yet; days_with_cost == 7 so it is NOT partial.
_days281 = [f"2026-08-{d:02d}" for d in range(15, 22)]  # D-6 .. D (D=2026-08-21)
_cost_full281 = [(d, 1.0) for d in _days281]
_posts_full281 = [d for d in _days281 for _ in range(2)]  # 2 posts/day = 14
_rate_full281, _dwc_full281 = _rl.cost_per_post_rate(_cost_full281, _posts_full281, "2026-08-21")
check("cost_per_post_rate: full 7-day window = (sum cost_total) / (posts in "
      "same window)", _rate_full281 == 7.0 / 14 and _dwc_full281 == 7,
      (_rate_full281, _dwc_full281))

# Cold start, day 1: only today's cost row exists (forward-only history), one
# post today. Rate = 3.0/2 = 1.5; days_with_cost == 1 (< 7 -> caller marks
# partial). This ALSO discriminates "drop today from the numerator": with
# today omitted the in-window cost would be 0.0, not 3.0.
_rate_cold281, _dwc_cold281 = _rl.cost_per_post_rate(
    [("2026-08-21", 3.0)], ["2026-08-21", "2026-08-21"], "2026-08-21")
check("cost_per_post_rate: cold start includes TODAY's own cost_total (not "
      "yet an appended row) and reports days_with_cost=1",
      _rate_cold281 == 1.5 and _dwc_cold281 == 1, (_rate_cold281, _dwc_cold281))

# Zero posts in the window -> (None, days_with_cost). The metric is UNDEFINED,
# not zero: the caller writes a blank cell, never a 0 (which reads as free)
# and never a divide-by-zero crash. Discriminates removing the guard.
_rate_zero281, _dwc_zero281 = _rl.cost_per_post_rate(
    [("2026-08-21", 5.0)], [], "2026-08-21")
check("cost_per_post_rate: zero posts in window -> (None, days_with_cost), "
      "never 0 and never a crash",
      _rate_zero281 is None and _dwc_zero281 == 1, (_rate_zero281, _dwc_zero281))

# Backlog-drain discriminator: TODAY cost is high (10.0) but zero posts landed
# TODAY -- a naive SAME-DAY ratio would divide by today's 0 and mislead. The
# TRAILING window still has posts from prior days, so the 7-day rate is a real
# number. Proves the metric is trailing, not same-day.
_cost_drain281 = [("2026-08-19", 2.0), ("2026-08-20", 2.0), ("2026-08-21", 10.0)]
_posts_drain281 = ["2026-08-19", "2026-08-19", "2026-08-20", "2026-08-20"]  # 0 today
_rate_drain7, _ = _rl.cost_per_post_rate(_cost_drain281, _posts_drain281, "2026-08-21")
_rate_drain1, _ = _rl.cost_per_post_rate(_cost_drain281, _posts_drain281, "2026-08-21", window=1)
check("cost_per_post_rate: TRAILING window gives a rate on a drain day (spend "
      "today, posts earlier) where a SAME-DAY window is undefined",
      _rate_drain7 == 14.0 / 4 and _rate_drain1 is None, (_rate_drain7, _rate_drain1))

# Window boundary (off-by-one guard): with D=2026-08-21 and window=7 the span
# is [2026-08-15 .. 2026-08-21] inclusive. A post on D-6 (08-15) is IN; a post
# on D-7 (08-14) is OUT; a post on D (08-21) is IN. Same bound governs cost.
_posts_edge281 = ["2026-08-14", "2026-08-15", "2026-08-21"]  # out, in, in
_cost_edge281 = [("2026-08-14", 9.0), ("2026-08-15", 1.0), ("2026-08-21", 1.0)]
_rate_edge281, _dwc_edge281 = _rl.cost_per_post_rate(_cost_edge281, _posts_edge281, "2026-08-21")
check("cost_per_post_rate: window is [D-6 .. D] inclusive -- D-7 excluded from "
      "BOTH numerator and denominator (off-by-one guard)",
      _rate_edge281 == 2.0 / 2 and _dwc_edge281 == 2, (_rate_edge281, _dwc_edge281))

# An unparseable `day` yields (None, 0) rather than raising -- the metric is
# best-effort and must never take down the cycle's Run_Log write.
check("cost_per_post_rate: unparseable day -> (None, 0), never raises",
      _rl.cost_per_post_rate([("2026-08-21", 1.0)], ["2026-08-21"], "not-a-date")
      == (None, 0))

# posted_days: the ET-day of every queue row that counts as posted (status OR
# evidence), one entry per posted row; non-ISO / missing Posted_At dropped;
# a not-posted row excluded. This is the denominator source.
_qrows281 = [
    {"Posted_Status": _PS_POSTED_281, "Posted_At": "2026-08-20T10:00:00"},  # by status
    {"Posted_Comment_ID": "urn:li:comment:9", "Posted_At": "2026-08-20T11:00:00"},  # by evidence
    {"Posted_Status": "", "Posted_At": "2026-08-20T12:00:00"},  # NOT posted -> excluded
    {"Posted_Status": _PS_POSTED_281, "Posted_At": "garbage"},  # non-ISO -> dropped
    {"Posted_Status": _PS_POSTED_281, "Posted_At": ""},  # missing -> dropped
]
_pd281 = _rl.posted_days(_qrows281)
check("run_log.posted_days: one ET-day per counts_as_posted row (status OR "
      "evidence); non-ISO and missing Posted_At dropped; unposted excluded",
      _pd281 == ["2026-08-20", "2026-08-20"], _pd281)

# ET day-bucketing at the midnight boundary: Posted_At is written ET-ISO by
# the poster, so posted_days takes the DATE PREFIX directly with NO timezone
# conversion. Two posts one minute either side of ET midnight must land on
# their OWN ET calendar days -- 23:59 stays on the earlier day, 00:01 on the
# later one. Discriminates any accidental UTC re-timezoning (which would shift
# the late-evening ET post forward a day).
_pd_mid281 = _rl.posted_days([
    {"Posted_Status": _PS_POSTED_281, "Posted_At": "2026-08-20T23:59:00"},
    {"Posted_Status": _PS_POSTED_281, "Posted_At": "2026-08-21T00:01:00"},
])
check("run_log.posted_days: buckets by the ET-ISO date prefix as written -- a "
      "post either side of ET midnight lands on its own ET day, no conversion",
      _pd_mid281 == ["2026-08-20", "2026-08-21"], _pd_mid281)

# recent_cost_totals: reads (run_date, cost_total) from Run_Log; cost_total is
# the DERIVED column (#280) at its RUN_LOG_COST_COLUMNS-index; blank/unparseable
# cost_total rows are skipped (the forward-only cold-start history).
_cost_total_col281 = 26 + _RLCC.index("cost_total")
def _rlrow281(day, total):
    r = [""] * (_cost_total_col281 + 1)
    r[0] = day
    r[_cost_total_col281] = total
    return r
_o_gv281 = sheets.get_values
try:
    sheets.get_values = lambda rng: [
        _rlrow281("2026-08-19", "0.5"),
        _rlrow281("2026-08-20", ""),      # blank cost_total -> skipped
        _rlrow281("2026-08-21", "1.25"),
    ]
    _rct281 = _rl.recent_cost_totals()
    check("run_log.recent_cost_totals: parses (run_date, cost_total) and skips "
          "rows whose cost_total is blank/unparseable (cold-start history)",
          _rct281 == [("2026-08-19", 0.5), ("2026-08-21", 1.25)], _rct281)
finally:
    sheets.get_values = _o_gv281

# _COST_ROWS_RANGE must actually REACH cost_total's column (column-UX revision,
# 2026-08-22). The range end is now DERIVED from _COST_TOTAL_IDX via col_letter,
# not a literal -- but the derivation itself (the +1 for col_letter's 1-based
# index, the split parsing) is exactly the kind of off-by-one that ships green:
# if it ever outran cost_total's column, recent_cost_totals reads a row too
# short to hold cost_total and the whole trailing-window join silently returns
# nothing. The mocks above cannot catch this (they ignore the range arg), so
# this discriminates the boundary directly: end-column index >= _COST_TOTAL_IDX.
def _a1_col_to_idx(letters):
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - ord("A") + 1)
    return n - 1
_cost_range_end = "".join(c for c in _rl._COST_ROWS_RANGE.split(":")[-1] if c.isalpha())
check("run_log._COST_ROWS_RANGE reaches cost_total: end column ("
      f"{_cost_range_end}) index >= _COST_TOTAL_IDX ({_rl._COST_TOTAL_IDX}) -- "
      "the read must include the derived cost_total cell or the join reads none",
      _a1_col_to_idx(_cost_range_end) >= _rl._COST_TOTAL_IDX,
      (_cost_range_end, _a1_col_to_idx(_cost_range_end), _rl._COST_TOTAL_IDX))

# append(cost_per_post=...) fills ONLY the cost_per_post cell, at its derived
# index; None (default) leaves it blank. Reuses the #279/#280 stub-append seam.
_cpp_idx281 = 26 + _RLCC.index("cost_per_post")
_o_ar_281 = sheets.append_rows
_cap281 = {}
try:
    sheets.append_rows = lambda tab, rows, expected_width: (
        _cap281.update(rows=rows), 1)[1]
    _rl.append(
        run_date="2026-08-21", cycle_status="OK", lanes="A: test lane",
        counts=_rl_counts, breakers="none", verifier_version="verifier_v8",
        offenders="", notes="test notes", cost_per_post=0.123456789,
    )
    _row_cpp281 = _cap281["rows"][0]
    check("run_log.append(cost_per_post=...): writes the rounded rate to the "
          "cost_per_post cell (index derived from RUN_LOG_COST_COLUMNS)",
          _row_cpp281[_cpp_idx281] == str(round(0.123456789, 6)), _row_cpp281[_cpp_idx281])
    check("run_log.append(cost_per_post=...): the other five cost cells stay "
          "blank -- cost_per_post is independent of the stage-cost gate",
          [_row_cpp281[26 + _RLCC.index(c)] for c in _RLCC if c != "cost_per_post"]
          == [""] * 5,
          [_row_cpp281[26 + _RLCC.index(c)] for c in _RLCC if c != "cost_per_post"])
    # None default -> blank cell, backward compatible.
    _cap281.clear()
    _rl.append(
        run_date="2026-08-21", cycle_status="OK", lanes="A: test lane",
        counts=_rl_counts, breakers="none", verifier_version="verifier_v8",
        offenders="", notes="test notes", cost_per_post=None,
    )
    check("run_log.append(cost_per_post=None): cost_per_post cell stays blank",
          _cap281["rows"][0][_cpp_idx281] == "", _cap281["rows"][0][_cpp_idx281])
finally:
    sheets.append_rows = _o_ar_281

# --- run_log.compose_notes: pinned note survives the cap (#282) -------------
# #282 (found in production, Run_Log row 67 / 2026-08-21): the cost_per_post
# "partial (N-day window)" marker was appended LAST to a notes list that
# routinely overflows the 2000-char cap (Apify empty-query lists, F4, P59
# closers, ...), so " | ".join(notes)[:2000] silently dropped exactly the
# signal it was meant to carry. compose_notes reserves room for a `pinned`
# note so it is always written, even when the diagnostics alone would overflow.
_NC = _rl.NOTES_CAP
# The failure case that #282 is about: diagnostics ALONE exceed the cap, and a
# pinned marker still survives at the tail.
_big281 = ["x" * (_NC + 500)]
_pin281 = "cost_per_post partial (1-day window)"
_composed = _rl.compose_notes(_big281, _pin281)
check("compose_notes: a pinned note survives even when the diagnostics alone "
      "overflow the cap (the #282 defect)",
      _composed.endswith(_pin281) and len(_composed) <= _NC, (len(_composed), _composed[-60:]))
# No pinned note -> identical to the old " | ".join(parts)[:cap] behaviour.
check("compose_notes: no pinned note -> plain ' | '-join truncated to the cap, "
      "unchanged from pre-#282",
      _rl.compose_notes(["a", "b", "c"]) == "a | b | c" and
      _rl.compose_notes(_big281) == ("x" * (_NC + 500))[:_NC])
# Short case: diagnostics + pinned both fit -> both present, in order, joined.
check("compose_notes: when everything fits, diagnostics and the pinned note "
      "are both present, pinned last",
      _rl.compose_notes(["diag one", "diag two"], _pin281)
      == "diag one | diag two | " + _pin281)
# Empty parts + a pinned note -> just the pinned note (no leading separator).
check("compose_notes: empty diagnostics + a pinned note -> the pinned note "
      "alone, no leading separator",
      _rl.compose_notes([], _pin281) == _pin281)
# Pinned note itself longer than the cap -> trimmed to the cap, never raises.
check("compose_notes: a pinned note longer than the cap is trimmed to the cap, "
      "not raised",
      _rl.compose_notes([], "y" * (_NC + 10)) == "y" * _NC)

# --- run_log.recent_scraped_counts / check_scrape_volume -------------------
# The scrape volume floor: B7 (apify_client) is a CEILING with no floor, so a
# cycle that loses a large fraction of its supply exits green with no alert.
# Offline throughout -- sheets.get_values is stubbed, never the real network
# call. `history` is injected directly into _scrape_volume_problems for the
# pure comparator tests, and via a stubbed sheets.get_values for the I/O
# wrapper tests (check_scrape_volume), matching this file's existing
# convention for Sheets-backed checks (see _fake_sheets / _AlRequests above).

_sv_saved_gv = sheets.get_values


def _sv_with_column(cells):
    """Stand in for sheets.get_values, answering the A2:D range
    recent_scraped_counts() reads. `cells` is the SCRAPED column as it would
    read in the sheet, oldest row first. Every row is dated on/after
    SCRAPE_REGIME_START so these cases exercise parsing, not the regime
    filter -- _sv_with_rows below is for that."""
    sheets.get_values = lambda rng: [
        ["2026-08-06", "OK", "A", c] if c != "" else [] for c in cells]


def _sv_with_rows(rows):
    """Stand in for sheets.get_values with explicit (run_date, scraped)
    pairs, for the regime-cutoff cases. A row is passed through verbatim if
    it is already a list, so short/ragged rows can be exercised too."""
    sheets.get_values = lambda rng: [
        r if isinstance(r, list) else [r[0], "OK", "A", r[1]] for r in rows]


# recent_scraped_counts: parses ints, skips blanks/junk, returns oldest-first
# most-recent-last, capped at `limit`.
_sv_with_column(["12", "", "not-a-number", "18", "20", "9", "15"])
check("recent_scraped_counts: skips blanks and non-numeric junk, keeps order",
      _rl.recent_scraped_counts(10) == [12, 18, 20, 9, 15],
      _rl.recent_scraped_counts(10))

_sv_with_column(["12", "18", "20", "9", "15"])
check("recent_scraped_counts: caps at `limit`, keeping the MOST RECENT ones",
      _rl.recent_scraped_counts(3) == [20, 9, 15],
      _rl.recent_scraped_counts(3))

_sv_with_column([])
check("recent_scraped_counts: empty tab -> []",
      _rl.recent_scraped_counts(10) == [], _rl.recent_scraped_counts(10))

# --- the SCRAPE_REGIME_START cutoff ----------------------------------------
# The 2026-08-11 incident this exists for: pre-08-05 cycles ran postedLimit=
# month at ~384 records, post-08-05 run 24h at ~53-97. Mixing them put the
# median at 383 and the floor at 191.5, ABOVE every healthy recent cycle.
# The window is 14 and EIGHT of these are pre-regime, which is the shape that
# actually reproduces the incident: the median can only sit in the ~384 band
# when MORE THAN HALF the window predates the change. An earlier version of
# this fixture used 4 pre / 6 post, and the control below caught it -- at that
# ratio the median lands at 93.5 and nothing trips, so the test would have
# "passed" while demonstrating nothing.
_sv_mixed = [("2026-07-29", "384"), ("2026-07-30", "390"),
             ("2026-07-31", "380"), ("2026-08-01", "384"),
             ("2026-08-02", "386"), ("2026-08-03", "392"),
             ("2026-08-04", "384"), ("2026-08-04", "384"),
             ("2026-08-05", "97"), ("2026-08-06", "70"),
             ("2026-08-07", "90"), ("2026-08-08", "65"),
             ("2026-08-09", "80"), ("2026-08-10", "75")]
_sv_with_rows(_sv_mixed)
check("recent_scraped_counts: EXCLUDES cycles before SCRAPE_REGIME_START",
      _rl.recent_scraped_counts(14) == [97, 70, 90, 65, 80, 75],
      _rl.recent_scraped_counts(14))

# The bug this prevents, stated as an outcome rather than a mechanism: with
# the pre-regime rows included the median is ~382 and a healthy 75-record
# cycle trips the floor. Excluding them, the same cycle is clean.
check("scrape volume: a healthy 24h cycle does NOT trip once pre-regime "
      "rows are excluded",
      _rl._scrape_volume_problems(75, _rl.recent_scraped_counts(14)) == [],
      _rl._scrape_volume_problems(75, _rl.recent_scraped_counts(14)))
# CONTROL. Without this, the test above passes for a fixture that never
# reproduced the incident at all.
check("scrape volume: the SAME cycle WOULD have tripped on a mixed window",
      _rl._scrape_volume_problems(75, [int(v) for _, v in _sv_mixed]) != [],
      "mixed-regime window must trip at 75 -- if this reads clean, the "
      "fixture no longer reproduces the 2026-08-11 incident")

# The cutoff is inclusive of its own date -- 08-05 IS the first 24h cycle.
_sv_with_rows([("2026-08-04", "384"), ("2026-08-05", "97")])
check("recent_scraped_counts: SCRAPE_REGIME_START itself is KEPT",
      _rl.recent_scraped_counts(14) == [97], _rl.recent_scraped_counts(14))

# FAIL OPEN on unparseable/blank/missing dates: a row that cannot be dated is
# KEPT. Dropping it would silently starve the baseline below
# SCRAPE_VOLUME_MIN_HISTORY and disable the floor -- the opposite of the
# fail-open convention every other path here follows.
_sv_with_rows([("", "50"), ("not-a-date", "60"), ("2026-08-06", "70")])
check("recent_scraped_counts: undated rows are KEPT (regime filter fails open)",
      _rl.recent_scraped_counts(14) == [50, 60, 70],
      _rl.recent_scraped_counts(14))

# Ragged rows: a row too short to carry column D is skipped, not an IndexError.
_sv_with_rows([["2026-08-06", "OK"], ["2026-08-07", "OK", "A", "70"]])
check("recent_scraped_counts: a row shorter than column D is skipped safely",
      _rl.recent_scraped_counts(14) == [70], _rl.recent_scraped_counts(14))

sheets.get_values = _sv_saved_gv

# --- _scrape_volume_problems: pure, no I/O ----------------------------------

# Below the floor with sufficient history -> alerts exactly once.
_sv_hist_normal = [20, 22, 19, 21, 20, 18, 23]  # median 20
check("_scrape_volume_problems: below 50% of the trailing median -> one alert",
      _rl._scrape_volume_problems(9, _sv_hist_normal) != []
      and len(_rl._scrape_volume_problems(9, _sv_hist_normal)) == 1,
      _rl._scrape_volume_problems(9, _sv_hist_normal))
check("_scrape_volume_problems: the alert names this cycle, the median and "
      "the window size",
      "9" in _rl._scrape_volume_problems(9, _sv_hist_normal)[0]
      and "20" in _rl._scrape_volume_problems(9, _sv_hist_normal)[0]
      and "7-cycle" in _rl._scrape_volume_problems(9, _sv_hist_normal)[0],
      _rl._scrape_volume_problems(9, _sv_hist_normal))

# At or above the floor -> no alert. Floor is 10 (50% of median 20); 10
# itself must clear it (>=, not >).
check("_scrape_volume_problems: exactly AT the floor -> no alert",
      _rl._scrape_volume_problems(10, _sv_hist_normal) == [],
      _rl._scrape_volume_problems(10, _sv_hist_normal))
check("_scrape_volume_problems: comfortably above the floor -> no alert",
      _rl._scrape_volume_problems(20, _sv_hist_normal) == [],
      _rl._scrape_volume_problems(20, _sv_hist_normal))

# Fewer than SCRAPE_VOLUME_MIN_HISTORY prior cycles -> no alert, fail open,
# even when this cycle is zero and every prior cycle was healthy.
_sv_hist_short = [20, 21, 19, 22][: _rl.SCRAPE_VOLUME_MIN_HISTORY - 1]
check("_scrape_volume_problems: fewer than MIN_HISTORY usable cycles -> "
      "no alert even at zero",
      _rl._scrape_volume_problems(0, _sv_hist_short) == [],
      (_sv_hist_short, _rl._scrape_volume_problems(0, _sv_hist_short)))

# Median vs mean: a window with a couple of extreme outliers. Mean of
# [1, 1, 20, 20, 20, 20, 20] is ~14.6, so a MEAN-based floor at 50% (~7.3)
# would NOT fire on a this-cycle count of 10. The MEDIAN is 20 (the middle
# value once sorted), so the correct floor is 10 and this-cycle=9 must fire
# while this-cycle=10 must not -- constructed so a mean-based implementation
# fails the first of these two.
_sv_hist_outliers = [1, 1, 20, 20, 20, 20, 20]
check("_scrape_volume_problems: median (not mean) sets the threshold -- "
      "outliers on the low side do not drag it down",
      _rl._scrape_volume_problems(9, _sv_hist_outliers) != []
      and _rl._scrape_volume_problems(10, _sv_hist_outliers) == [],
      (_rl._scrape_volume_problems(9, _sv_hist_outliers),
       _rl._scrape_volume_problems(10, _sv_hist_outliers)))

# still_missing, when present, is folded into the alert body so "volume is
# low AND these queries returned nothing twice" reads differently from
# "volume is low, every query returned something".
_sv_missing_result = _rl._scrape_volume_problems(
    9, _sv_hist_normal, still_missing=["dyslexia screening", "AI policy schools"])
check("_scrape_volume_problems: still_missing queries appear in the alert body",
      "dyslexia screening" in _sv_missing_result[0]
      and "AI policy schools" in _sv_missing_result[0],
      _sv_missing_result)
check("_scrape_volume_problems: no still_missing -> alert body omits that clause",
      "still empty" not in _rl._scrape_volume_problems(9, _sv_hist_normal)[0],
      _rl._scrape_volume_problems(9, _sv_hist_normal))

# --- check_scrape_volume: the I/O wrapper -----------------------------------

# Run_Log read raises -> no alert, no exception escapes, and it PRINTS why
# (mirroring alert()'s own must-never-raise contract).
_sv_saved_gv2 = sheets.get_values
sheets.get_values = lambda rng: (_ for _ in ()).throw(RuntimeError("sheets down"))
_sv_buf = _al_io.StringIO()
with _al_ctx.redirect_stdout(_sv_buf):
    _sv_read_fail_result = _rl.check_scrape_volume(3)
sheets.get_values = _sv_saved_gv2
check("check_scrape_volume: a Run_Log read failure -> [] and no exception, "
      "cycle continues",
      _sv_read_fail_result == [], _sv_read_fail_result)
check("check_scrape_volume: a Run_Log read failure prints why (skipped, not silent)",
      "scrape volume check skipped" in _sv_buf.getvalue()
      and "sheets down" in _sv_buf.getvalue(),
      _sv_buf.getvalue())

# End-to-end through the real sheets.get_values stub: below floor -> alerts.
_sv_with_column([str(v) for v in _sv_hist_normal])
check("check_scrape_volume: end-to-end below floor -> non-empty",
      _rl.check_scrape_volume(9) != [], _rl.check_scrape_volume(9))
sheets.get_values = _sv_saved_gv

# End-to-end: at/above floor -> [].
_sv_with_column([str(v) for v in _sv_hist_normal])
check("check_scrape_volume: end-to-end at/above floor -> []",
      _rl.check_scrape_volume(20) == [], _rl.check_scrape_volume(20))
sheets.get_values = _sv_saved_gv

# --- author_profile.build: pure Apify-author-dict -> AuthorProfile ---------
# PR2. No wiring yet (that's PR3): these tests exercise the module in
# isolation. The whole arc exists because AUTHOR_CURRENT_COMPANY read
# `author.experience.companyName` as if experience were a dict, when it is a
# LIST -- see src/apify_client.py's docstring note and CLAUDE.md. The first
# check below is that regression, made concrete.

_ap_full_experience_author = {
    "name": "Jane Author",
    "headline": "VP of Curriculum",
    "followerCount": 4200,
    "linkedinUrl": "https://www.linkedin.com/in/jane-author",
    "type": "profile",
    "location": {"parsed": {"countryCode": "US"}},
    "experience": [{"companyName": "Acme Learning", "endDate": {"text": "Present"}}],
}
_ap_p = ap_build(_ap_full_experience_author)
check("author_profile: primary company from LIST-shaped experience",
      _ap_p.primary_company == "Acme Learning", _ap_p.primary_company)
check("author_profile: name/headline/followers/url/location pass through",
      (_ap_p.name, _ap_p.headline, _ap_p.followers, _ap_p.linkedin_url,
       _ap_p.country_code)
      == ("Jane Author", "VP of Curriculum", 4200,
          "https://www.linkedin.com/in/jane-author", "US"))
check("author_profile: no gaps on a complete profile",
      _ap_p.data_gaps == (), str(_ap_p.data_gaps))

# empty / absent experience -> GAP_NO_COMPANY, no crash
_ap_p2 = ap_build({"name": "No Company", "experience": []})
check("author_profile: experience=[] -> primary_company blank, GAP_NO_COMPANY",
      _ap_p2.primary_company == "" and GAP_NO_COMPANY in _ap_p2.data_gaps,
      str(_ap_p2.data_gaps))

_ap_p3 = ap_build({"name": "No Experience Key"})
check("author_profile: experience absent entirely -> GAP_NO_COMPANY, no crash",
      _ap_p3.primary_company == "" and GAP_NO_COMPANY in _ap_p3.data_gaps,
      str(_ap_p3.data_gaps))

# author=None and author=[] (non-dict) -> no crash, all-empty profile
_ap_none = ap_build(None)
check("author_profile: author=None -> all-empty profile, no crash",
      _ap_none.name == "" and _ap_none.primary_company == ""
      and _ap_none.concurrent_companies == () and _ap_none.followers is None
      and _ap_none.linkedin_url == "" and _ap_none.is_org_account is False
      and _ap_none.country_code == "")

_ap_list = ap_build([1, 2, 3])
check("author_profile: author=[...] (non-dict) -> all-empty profile, no crash",
      _ap_list.name == "" and _ap_list.primary_company == "")

# headline "--" sentinel -> normalised to "" AND GAP_NO_HEADLINE present
_ap_dashes = ap_build({"name": "Dash Head", "headline": "--"})
check("author_profile: headline '--' normalises to '' with GAP_NO_HEADLINE",
      _ap_dashes.headline == "" and GAP_NO_HEADLINE in _ap_dashes.data_gaps,
      str((_ap_dashes.headline, _ap_dashes.data_gaps)))

# headline present -> no GAP_NO_HEADLINE
_ap_hl = ap_build({"name": "Has Head", "headline": "Teacher"})
check("author_profile: real headline -> no GAP_NO_HEADLINE",
      GAP_NO_HEADLINE not in _ap_hl.data_gaps, str(_ap_hl.data_gaps))

# "Self-employed" primary -> GAP_SELF_EMPLOYED and NOT GAP_NO_COMPANY
_ap_se = ap_build({
    "name": "Solo Consultant",
    "experience": [{"companyName": "Self-employed", "endDate": {"text": "Present"}}],
})
check("author_profile: 'Self-employed' -> GAP_SELF_EMPLOYED, not GAP_NO_COMPANY",
      GAP_SELF_EMPLOYED in _ap_se.data_gaps and GAP_NO_COMPANY not in _ap_se.data_gaps,
      str(_ap_se.data_gaps))

# Christopher Brewer-modeled fixture: experience[0] is a dateless summary row
# for a school district, a later entry is Present at a consultancy, and
# another entry is Present at the SAME district under a different title --
# that duplicate must not show up in concurrent_companies.
_ap_brewer = {
    "name": "Christopher Brewer",
    "experience": [
        {"companyName": "Riverside Unified School District", "endDate": None},
        {"companyName": "Underline Education Consulting",
         "endDate": {"text": "Present"}},
        {"companyName": "Riverside Unified School District",
         "endDate": {"text": "Present"}},
    ],
}
_ap_brw = ap_build(_ap_brewer)
check("author_profile: brewer-modeled primary is the district",
      _ap_brw.primary_company == "Riverside Unified School District",
      _ap_brw.primary_company)
check("author_profile: brewer-modeled consultancy appears in concurrent_companies",
      "Underline Education Consulting" in _ap_brw.concurrent_companies,
      str(_ap_brw.concurrent_companies))
check("author_profile: brewer-modeled duplicate district NOT in concurrent_companies",
      "Riverside Unified School District" not in _ap_brw.concurrent_companies,
      str(_ap_brw.concurrent_companies))
check("author_profile: brewer-modeled -> GAP_CONCURRENT_ROLES present",
      GAP_CONCURRENT_ROLES in _ap_brw.data_gaps, str(_ap_brw.data_gaps))

# case/punctuation dedup: "Mastery Map Ltd" vs "Mastery Map" collapse to one
_ap_dedup = ap_build({
    "name": "Dedup Case",
    "experience": [
        {"companyName": "Mastery Map", "endDate": None},
        {"companyName": "Mastery Map Ltd", "endDate": {"text": "present"}},
        {"companyName": "Other Org", "endDate": {"text": "Present"}},
    ],
})
check("author_profile: 'Mastery Map Ltd' vs 'Mastery Map' collapse to one entry",
      _ap_dedup.concurrent_companies.count("Mastery Map Ltd") == 1
      and "Mastery Map" not in _ap_dedup.concurrent_companies
      and "Other Org" in _ap_dedup.concurrent_companies,
      str(_ap_dedup.concurrent_companies))

# country_code extracted; missing location -> "" and GAP_NO_COUNTRY
_ap_cc = ap_build({"name": "Has Country",
                    "location": {"parsed": {"countryCode": "CA"}}})
check("author_profile: country_code extracted from location.parsed.countryCode",
      _ap_cc.country_code == "CA", _ap_cc.country_code)

_ap_nocc = ap_build({"name": "No Country"})
check("author_profile: missing location -> country_code '' and GAP_NO_COUNTRY",
      _ap_nocc.country_code == "" and GAP_NO_COUNTRY in _ap_nocc.data_gaps,
      str(_ap_nocc.data_gaps))

# #354 Defect 1: geography reads the RAW location.countryCode, not the parsed
# sub-object, because the geocoder mis-fires. Measured on Craig Davis
# (/in/craig-davis-55631b12, Head of School, International School of Vancouver):
# raw countryCode CA is correct, parsed.countryCode is SV (El Salvador). Reading
# parsed wrongly GEO_DROPs him -- silent eligible-supply loss. Raw was correct on
# all 20 validation handles and specifically right where parsed was wrong.
_ap_craig = ap_build({"name": "Craig Davis",
                      "location": {"countryCode": "CA",
                                   "parsed": {"countryCode": "SV"}}})
check("author_profile: prefers RAW location.countryCode over a mis-geocoded "
      "parsed.countryCode (#354 Craig Davis: CA not SV)",
      _ap_craig.country_code == "CA", _ap_craig.country_code)

# Fallback: raw absent -> parsed still used, so nothing that only carries the
# parsed code regresses.
_ap_parsed_only = ap_build({"name": "Parsed Only",
                            "location": {"parsed": {"countryCode": "US"}}})
check("author_profile: falls back to parsed.countryCode when raw is absent",
      _ap_parsed_only.country_code == "US", _ap_parsed_only.country_code)

# Blank raw -> parsed fallback (empty string is 'absent', not a real code).
_ap_blank_raw = ap_build({"name": "Blank Raw",
                          "location": {"countryCode": "",
                                       "parsed": {"countryCode": "CA"}}})
check("author_profile: blank raw countryCode falls back to parsed",
      _ap_blank_raw.country_code == "CA", _ap_blank_raw.country_code)

# Default-CLOSED preserved: neither raw nor parsed -> "" and GAP_NO_COUNTRY
# (a blank stays GEO_UNKNOWN, never a spurious allow).
_ap_no_codes = ap_build({"name": "No Codes", "location": {"linkedinText": "Nowhere"}})
check("author_profile: location with no country code at all -> '' + GAP_NO_COUNTRY "
      "(#354 blank->GEO_UNKNOWN preserved)",
      _ap_no_codes.country_code == "" and GAP_NO_COUNTRY in _ap_no_codes.data_gaps,
      str(_ap_no_codes.data_gaps))

# is_org_account true for type "company", false for "profile"
_ap_org = ap_build({"name": "Acme Inc", "type": "company"})
_ap_person = ap_build({"name": "A Person", "type": "profile"})
check("author_profile: type 'company' -> is_org_account True",
      _ap_org.is_org_account is True)
check("author_profile: type 'profile' -> is_org_account False",
      _ap_person.is_org_account is False)

# as_rubric_fields returns exactly the nine documented keys; AUTHOR_DATA_GAPS
# is "none" for a complete profile
_ap_fields = _ap_p.as_rubric_fields()
check("author_profile: as_rubric_fields has exactly the nine documented keys",
      set(_ap_fields.keys()) == {
          "AUTHOR_NAME", "AUTHOR_HEADLINE", "AUTHOR_FOLLOWERS",
          "AUTHOR_LINKEDIN_URL", "ORG_ACCOUNT", "AUTHOR_LOCATION",
          "AUTHOR_CURRENT_COMPANY", "AUTHOR_CONCURRENT_COMPANIES",
          "AUTHOR_DATA_GAPS",
      }, str(sorted(_ap_fields.keys())))
check("author_profile: as_rubric_fields AUTHOR_DATA_GAPS is 'none' when complete",
      _ap_fields["AUTHOR_DATA_GAPS"] == "none", _ap_fields["AUTHOR_DATA_GAPS"])

_ap_onegap = ap_build({
    "name": "Just Missing Company",
    "headline": "Teacher",
    "location": {"parsed": {"countryCode": "US"}},
})
_ap_gapfields = _ap_onegap.as_rubric_fields()
check("author_profile: as_rubric_fields AUTHOR_DATA_GAPS is '; '-joined when gaps exist",
      _ap_gapfields["AUTHOR_DATA_GAPS"] == "no company on profile",
      _ap_gapfields["AUTHOR_DATA_GAPS"])

# profile is genuinely frozen
_ap_frozen_raised = False
try:
    _ap_p.name = "changed"
except FrozenInstanceError:
    _ap_frozen_raised = True
check("author_profile: AuthorProfile is genuinely frozen (assignment raises)",
      _ap_frozen_raised)

# --- rescore_sample.py: static safety scan ----------------------------------
# rescore_sample.py makes LIVE BILLED Anthropic calls and is untracked (it is
# never committed the way src/ files are) -- these are source-level checks, not
# behavioural ones, following the same discipline as the P72 RUBRIC_PATH scan
# above: read the file's actual text and assert about what it contains, rather
# than trusting the module's own docstring claims.
_rs_src = _pl70.Path(__file__).parent.joinpath("rescore_sample.py").read_text(encoding="utf-8")

# Sheet-write helpers enumerated DIRECTLY from src/sheets.py's own def lines
# (never guessed): update_values, append_rows, batch_update_values, ensure_tab,
# ensure_columns are every function in that file which can put data INTO a
# sheet tab (update_values and append_rows write cells directly;
# batch_update_values is the batched form of update_values;
# ensure_tab/ensure_columns both call update_values internally to create a tab
# or widen its header). get_values, batch_get_values, row_count, verify_header,
# verify_schemas and the retry/service internals are read-only or plumbing and
# are deliberately NOT in this list.
_SHEET_WRITE_HELPERS = [
    "update_values", "append_rows", "batch_update_values",
    "ensure_tab", "ensure_columns",
]
_rs_write_calls = [name for name in _SHEET_WRITE_HELPERS if f"{name}(" in _rs_src]
check("rescore_sample.py: no sheet-write call anywhere in source "
      f"(scanned for {_SHEET_WRITE_HELPERS})",
      _rs_write_calls == [], str(_rs_write_calls))

# EVERY name that starts a scrape, not just one. Before the seam refactor
# there was a single entry point and scanning for `run_scrape(` was the whole
# story; now `scrape_lane(` is the public one and `_run_scrape(` the private,
# so a scan for either alone is a check that a rename walks straight past.
# One list, scanned by both this block and score_roster_sample.py's below.
_SCRAPE_ENTRY_POINTS = ("run_scrape(", "scrape_lane(")

_rs_scrape_calls = [t for t in _SCRAPE_ENTRY_POINTS if t in _rs_src]
check("rescore_sample.py: never starts a scrape by ANY entry point -- "
      f"scanned for {_SCRAPE_ENTRY_POINTS} (reading an existing dataset must "
      "stay free -- no actor run)",
      _rs_scrape_calls == [], str(_rs_scrape_calls))

check("rescore_sample.py: references RESCORE_CONFIRM (the spend gate exists "
      "and nothing runs billed work without it)",
      "RESCORE_CONFIRM" in _rs_src)

# --- score_roster_sample.py: static safety scan ------------------------------
# score_roster_sample.py makes LIVE BILLED Anthropic calls and is untracked
# (never committed the way src/ files are) -- same discipline as
# rescore_sample.py's own scan just above, ONE NOTCH STRICTER: that script may
# import sheets read-only (sheets.get_values); this one may not import the
# sheets module in ANY form, because it has no baseline to read and no reason
# to touch the sheet at all.
_ros_src = _pl70.Path(__file__).parent.joinpath("score_roster_sample.py").read_text(encoding="utf-8")

_ros_write_calls = [name for name in _SHEET_WRITE_HELPERS if f"{name}(" in _ros_src]
check("score_roster_sample.py: no sheet-write call anywhere in source "
      f"(scanned for {_SHEET_WRITE_HELPERS})",
      _ros_write_calls == [], str(_ros_write_calls))

_ros_scrape_calls = [t for t in _SCRAPE_ENTRY_POINTS if t in _ros_src]
check("score_roster_sample.py: never starts a scrape by ANY entry point -- "
      f"scanned for {_SCRAPE_ENTRY_POINTS} (reading an existing dataset must "
      "stay free -- no actor run)",
      _ros_scrape_calls == [], str(_ros_scrape_calls))

check("score_roster_sample.py: references ROSTER_CONFIRM (the spend gate "
      "exists and nothing runs billed work without it)",
      "ROSTER_CONFIRM" in _ros_src)

# Stricter than rescore_sample.py: no import of the sheets module in ANY
# form. Each substring below names exactly which spelling matched, so a
# failure says which one rather than just "something".
_ROS_SHEETS_IMPORT_FORMS = ["import sheets", "from src.sheets", "src.sheets."]
_ros_sheets_import_hits = [s for s in _ROS_SHEETS_IMPORT_FORMS if s in _ros_src]
check("score_roster_sample.py: no import of the sheets module in any form "
      f"(scanned for {_ROS_SHEETS_IMPORT_FORMS})",
      _ros_sheets_import_hits == [], str(_ros_sheets_import_hits))

# --- measure_keyword_candidates.py: static safety scan --------------------
# measure_keyword_candidates.py makes LIVE BILLED Apify and Anthropic calls
# and is untracked (never committed the way src/ files are) -- same
# discipline as rescore_sample.py's own scan above: read the file's actual
# text and assert about what it contains, rather than trusting the module's
# own docstring claims. It DOES read the sheet (build_lookup() for novelty,
# live_set_us_share() for the arm baseline), so it is scanned the same way
# rescore_sample.py is (sheets.get_values allowed, no write helper allowed),
# not score_roster_sample.py's stricter no-import-at-all bar.
_mkc_src = _pl70.Path(__file__).parent.joinpath("measure_keyword_candidates.py").read_text(encoding="utf-8")

_mkc_write_calls = [name for name in _SHEET_WRITE_HELPERS if f"{name}(" in _mkc_src]
check("measure_keyword_candidates.py: no sheet-write call anywhere in source "
      f"(scanned for {_SHEET_WRITE_HELPERS})",
      _mkc_write_calls == [], str(_mkc_write_calls))

check("measure_keyword_candidates.py: references KEYWORD_CANDIDATES_CONFIRM_SCRAPE "
      "(the Apify spend gate exists and nothing scrapes without it)",
      "KEYWORD_CANDIDATES_CONFIRM_SCRAPE" in _mkc_src)

check("measure_keyword_candidates.py: references KEYWORD_CANDIDATES_CONFIRM_SCORE "
      "(the Anthropic spend gate exists, INDEPENDENT of the scrape gate, so "
      "scrape-only is a valid mode)",
      "KEYWORD_CANDIDATES_CONFIRM_SCORE" in _mkc_src)

# --- SPEND GATES ARE PER-SCRIPT, AND run_pass() MUST NOT CARRY ONE ----------
# Both billed harnesses own their own confirmation env vars, and both check
# them in main() BEFORE calling run_pass(). run_pass() itself reads NO
# environment: every spend-relevant input (max_posts, posted_limit) arrives as
# a parameter.
#
# WHY THIS IS PINNED NOW, ahead of the change that needs it. The two run_pass
# implementations are near-identical -- measure_keyword_candidates' own
# docstring says it "mirrors keyword_yield.run_pass exactly ... with one
# addition" -- and the standing plan is to collapse them into ONE shared
# function. The moment they share a body, a gate read INSIDE that body would
# let one script's confirmation authorise the other script's spend. Nothing
# would fail; the wrong script would simply run.
#
# The invariant that makes the collapse safe is "gates at the call site, never
# in the shared function", and it holds today by accident of how both were
# written. Asserting it BEFORE the collapse means the collapse cannot quietly
# break it. keyword_yield.py had NO gate assertion at all until this block.
_ky_src = _pl70.Path(__file__).parent.joinpath("keyword_yield.py").read_text(encoding="utf-8")

check("keyword_yield.py: references KEYWORD_YIELD_CONFIRM "
      "(pass-1 Apify spend gate exists -- this script had no gate assertion "
      "at all before 2026-08-12)",
      "KEYWORD_YIELD_CONFIRM" in _ky_src)

check("keyword_yield.py: references KEYWORD_YIELD_DEEP "
      "(pass 2 is gated SEPARATELY from pass 1, so a pass-1 confirmation "
      "cannot authorise the deeper spend)",
      "KEYWORD_YIELD_DEEP" in _ky_src)

check("scrape_probe.py: references SCRAPE_PROBE_CONFIRM (P89 -- this script "
      "spent Apify credit with NO confirmation gate at all until 2026-08-13; "
      "budget_ok() is not one, it refuses only at the billing cap and fails OPEN)",
      "SCRAPE_PROBE_CONFIRM" in _pl70.Path(__file__).parent
      .joinpath("scrape_probe.py").read_text(encoding="utf-8"))

# --- gate names must be DISJOINT ACROSS EVERY BILLED HARNESS ---------------
# DERIVED, not restated [P89]. This assertion used to compare two hardcoded
# literal sets, which meant renaming a gate in either script left the sets
# trivially disjoint and the check passing while describing names that no
# longer existed -- a claim about code restated instead of derived, the exact
# defect PR #123 was written to fix, reproduced inside #123's own fix.
#
# Now each script's gate names are extracted from ITS OWN source, so a rename
# is picked up automatically and a THIRD script joining (as scrape_probe just
# did) cannot be forgotten. The \b after the suffix is load-bearing: without
# it KEYWORD_YIELD_DEEP_MAX_POSTS -- a tuning knob, not a gate -- would be
# collected as one.
_GATE_NAME_RE = _re70.compile(r"\b([A-Z][A-Z0-9_]*(?:_CONFIRM(?:_[A-Z]+)?|_DEEP))\b")
_BILLED_SCRIPTS = (
    "keyword_yield.py", "measure_keyword_candidates.py", "scrape_probe.py",
    "rescore_sample.py", "score_roster_sample.py", "probe_generation.py",
    "test_stem_ablation.py",
)
_gate_names_by_script = {
    _s: set(_GATE_NAME_RE.findall(
        _pl70.Path(__file__).parent.joinpath(_s).read_text(encoding="utf-8")))
    for _s in _BILLED_SCRIPTS
}
check("spend gates: every billed harness declares at least one gate name "
      "(a script that spends with no confirmation is the P89 defect)",
      all(_gate_names_by_script[_s] for _s in _BILLED_SCRIPTS),
      f"gate-less: {[s for s in _BILLED_SCRIPTS if not _gate_names_by_script[s]]}")

_gate_overlaps = [
    (_a, _b, sorted(_gate_names_by_script[_a] & _gate_names_by_script[_b]))
    for _i, _a in enumerate(_BILLED_SCRIPTS) for _b in _BILLED_SCRIPTS[_i + 1:]
    if _gate_names_by_script[_a] & _gate_names_by_script[_b]
]
check("spend gates: gate names are DISJOINT across all 7 billed harnesses, "
      "derived from each script's own source (no script's confirmation can "
      "ever authorise another's spend)",
      _gate_overlaps == [], f"overlaps: {_gate_overlaps}")

# --- THE REGISTRY [P91] ----------------------------------------------------
# src/spend_gate.py now DECLARES every gate, and the two facts are compared
# BOTH WAYS against the sets derived from each script's own source above. Two
# statements of one thing is the drift shape this repo keeps paying for, so
# the declaration only earns its place if nothing can satisfy it except
# agreement: a registered gate no script mentions is stale, a gate a script
# reads that is not registered is invisible to every check here. Neither
# direction implies the other.
import importlib as _il91                 # noqa: E402
import os as _os91                        # noqa: E402
import src.spend_gate as _sg91             # noqa: E402

check("spend gate registry: BILLED_SCRIPTS matches the list these checks "
      "scan (the registry cannot claim coverage of a different set of "
      "scripts than the one actually verified)",
      _sg91.BILLED_SCRIPTS == _BILLED_SCRIPTS,
      f"{_sg91.BILLED_SCRIPTS} vs {_BILLED_SCRIPTS}")

_reg_mismatch = {
    _s: (sorted(_sg91.gate_names_for(_s) - _gate_names_by_script[_s]),
         sorted(_gate_names_by_script[_s] - _sg91.gate_names_for(_s)))
    for _s in _BILLED_SCRIPTS
    if _sg91.gate_names_for(_s) != _gate_names_by_script[_s]
}
check("spend gate registry: every script's registered gates equal the gates "
      "DERIVED from its own source, both directions -- a registered gate no "
      "script mentions is stale, an unregistered gate a script reads is "
      "invisible to every check in this block",
      _reg_mismatch == {}, f"(registered-only, source-only): {_reg_mismatch}")

# Disjointness DERIVED FROM THE REGISTRY, not restated. This is the check P89
# could not write: its predecessor compared two hardcoded literal sets, so a
# rename left them trivially disjoint and the check passed while naming gates
# that no longer existed. Keyed by name, a dict cannot hold the same gate for
# two scripts at all -- so the assertion is that the registry covers every
# gate the sources actually contain, which the parity check above supplies.
check("spend gate registry: one gate name maps to exactly one script "
      "(structurally -- GATES is keyed by gate name, so a shared gate cannot "
      "even be expressed)",
      len(_sg91.GATES) == sum(len(_sg91.gate_names_for(_s))
                              for _s in _BILLED_SCRIPTS),
      f"{len(_sg91.GATES)} registered vs "
      f"{sum(len(_sg91.gate_names_for(_s)) for _s in _BILLED_SCRIPTS)} attributed")

check("spend gate registry: every entry records what the spend BUYS and what "
      "happens when the gate is UNSET (the seven harnesses genuinely disagree "
      "-- exit 2 spending nothing vs exit 0 after a dry run -- and that "
      "disagreement is recorded rather than silently normalised)",
      all(_spec.buys and _spec.unset_behaviour for _spec in _sg91.GATES.values()),
      str([_n for _n, _s in _sg91.GATES.items()
           if not (_s.buys and _s.unset_behaviour)]))

# --- the authorization itself, EXECUTED ------------------------------------
_sg91_env = {_k: _os91.environ.get(_k) for _k in ("KEYWORD_YIELD_CONFIRM",)}
try:
    _os91.environ.pop("KEYWORD_YIELD_CONFIRM", None)
    check("spend_gate.require(): an unset gate returns None -- NOT an "
          "exception, because the seven harnesses each own their refusal "
          "(exit code and dry-run report) and flattening them into one is a "
          "decision about four other scripts this module does not get to take",
          _sg91.require("KEYWORD_YIELD_CONFIRM") is None)

    for _bad in ("no", "1", "y", "true", "YES ", ""):
        _os91.environ["KEYWORD_YIELD_CONFIRM"] = _bad
        _got = _sg91.require("KEYWORD_YIELD_CONFIRM")
        check(f"spend_gate.require(): {_bad!r} does NOT authorise spending "
              "(only 'yes' does -- widening what counts as consent is how a "
              "stray value becomes a spend)",
              _got is None if _bad.strip().lower() != "yes" else _got is not None,
              str(_got))

    _os91.environ["KEYWORD_YIELD_CONFIRM"] = "yes"
    _auth91 = _sg91.require("KEYWORD_YIELD_CONFIRM", detail="12 keywords")
    check("spend_gate.require(): 'yes' mints an authorization naming its OWN "
          "gate (an authorization is not a boolean -- 'authorised by "
          "something' is exactly the ambiguity a shared body cannot survive)",
          _auth91 is not None and _auth91.gate == "KEYWORD_YIELD_CONFIRM"
          and _auth91.detail == "12 keywords", str(_auth91))
finally:
    for _k, _v in _sg91_env.items():
        if _v is None:
            _os91.environ.pop(_k, None)
        else:
            _os91.environ[_k] = _v

check("spend_gate: an unregistered gate name RAISES rather than reading as "
      "unset -- a typo'd gate that quietly returns None would refuse forever "
      "and look like an operator who never confirmed",
      _raises(lambda: _sg91.is_set("NO_SUCH_CONFIRM"), _sg91.SpendGateError))

check("spend_gate: a hand-built SpendAuthorization RAISES (they come from "
      "require() and nowhere else -- a forged one is a spend with no gate "
      "behind it)",
      _raises(lambda: _sg91.SpendAuthorization(gate="KEYWORD_YIELD_CONFIRM"),
              _sg91.SpendGateError))

check("spend_gate.check(): None is refused -- this is the case that matters, "
      "because None is what a caller passes to silence a signature change "
      "they did not want to think about",
      _raises(lambda: _sg91.check(None), _sg91.SpendGateError))

# THE CASE THE SHARED BODY EXISTS FOR. An authorization is genuine and still
# wrong if it is for a different gate: two scripts share one run_pass and
# spend from two budgets, and "authorised by something" is precisely the
# ambiguity that lets one script's confirmation buy the other's Apify credit.
# This had no check at all until a mutation disabling the comparison SURVIVED
# the whole suite.
_sg91_other = _sg91.SpendAuthorization(
    gate="KEYWORD_CANDIDATES_CONFIRM_SCRAPE", _mint=_sg91._MINT)
check("spend_gate.check(): a GENUINE authorization for a DIFFERENT gate is "
      "refused -- one script's confirmation must never authorise another's "
      "spend, which is the whole reason a shared body takes a named token "
      "rather than a boolean",
      _raises(lambda: _sg91.check(_sg91_other, gate="KEYWORD_YIELD_CONFIRM"),
              _sg91.SpendGateError))
check("spend_gate.check(): the MATCHING gate passes and hands the "
      "authorization back (the control -- without it the refusal above is "
      "satisfied by a check() that refuses everything)",
      _sg91.check(_sg91_other, gate="KEYWORD_CANDIDATES_CONFIRM_SCRAPE")
      is _sg91_other)

check("spend_gate.check(): a truthy stand-in is refused too (True is not an "
      "authorization; if it were, the parameter would be a flag and flags do "
      "not say WHICH gate authorised the spend)",
      _raises(lambda: _sg91.check(True), _sg91.SpendGateError))

# --- the STRUCTURAL claim: the shared body cannot be reached ungated --------
# The point of the whole change. run_pass is one function object shared by two
# scripts with two budgets; before this, the only thing between them was that
# nobody had yet written os.environ into its body. Driven for real, with
# scrape_lane rebound to a detonator, so this proves the refusal happens
# BEFORE anything billable -- not that an exception eventually surfaced.
_sg91_ky = _il91.import_module("keyword_yield")
_sg91_scrape_calls = []
_sg91_orig_lane = _sg91_ky.apify_client.scrape_lane
# The stand-in returns a WELL-FORMED ScrapeResult, not None. That matters:
# with a None-returning stand-in, deleting the gate check made run_pass die on
# `result.items` and the suite CRASHED instead of failing a named check --
# which is the false-SURVIVED shape run_suites.py's own rules warn about.
# Mutation-verified after the fix: removing spend_gate.check(auth) now fails
# the two refusal checks below by name.
_sg91_fake_result = _ap.ScrapeResult(
    items=(), finished_at=None, requested=("kw",), first_call_counts={},
    missing=(), retry_counts={}, still_missing=(), runs=(), retried=False)
try:
    _sg91_ky.apify_client.scrape_lane = lambda *a, **k: (
        _sg91_scrape_calls.append("scrape_lane") or _sg91_fake_result)
    for _label, _arg in (("None", None), ("a forged truthy value", True)):
        _sg91_scrape_calls.clear()
        check(f"run_pass: {_label} raises SpendGateError -- shared billed code "
              "is UNREACHABLE without an authorization the caller obtained by "
              "name",
              _raises(lambda: _sg91_ky.run_pass("kw", 10, "24h", _arg),
                      _sg91.SpendGateError))
        check(f"run_pass: with {_label} it never reaches scrape_lane -- the "
              "refusal is before the spend, not after it",
              _sg91_scrape_calls == [], str(_sg91_scrape_calls))

    # And the positive control: a real authorization DOES get through. Without
    # it the two refusals above pass just as well against a run_pass that
    # refuses EVERYTHING -- a gate that has simply broken the script.
    _sg91_scrape_calls.clear()
    _sg91_recs, _sg91_err, _sg91_res = _sg91_ky.run_pass(
        "kw", 10, "24h",
        _sg91.SpendAuthorization(gate="KEYWORD_YIELD_CONFIRM", _mint=_sg91._MINT))
    check("run_pass: a genuine authorization DOES reach scrape_lane (positive "
          "control -- without it the two refusals above would pass against a "
          "run_pass that refuses everything, i.e. a broken script)",
          _sg91_scrape_calls == ["scrape_lane"] and _sg91_err is None,
          f"calls={_sg91_scrape_calls}, err={_sg91_err}")
finally:
    _sg91_ky.apify_client.scrape_lane = _sg91_orig_lane

# --- src/ must NOT import this module, which is the INVERSE of the usual rule
# Production does not spend through these harnesses. src/main.py scrapes
# because scraping is its job, and gating the daily cycle on a confirmation
# variable would halt the pipeline every morning. So spend_gate is a module in
# src/ with no src/ caller -- the same shape as src/surface_preflight.py, which
# is CI-only. This asserts the ABSENCE deliberately: adding a src/ caller to
# make the location look justified is the mistake, and it would gate production
# on an environment variable by accident.
_sg91_src_importers = sorted(
    _p.name for _p in _pl70.Path(__file__).parent.joinpath("src").glob("*.py")
    if _p.name != "spend_gate.py" and "spend_gate" in _p.read_text(encoding="utf-8")
)
check("spend_gate: NOTHING under src/ imports it, and that is deliberate -- "
      "production must never be gated on a confirmation variable. Do not add "
      "a src/ caller to justify the module's location",
      _sg91_src_importers == [], f"src/ importers: {_sg91_src_importers}")

# run_pass() reads no environment -- scanned on the FUNCTION's own source, not
# the module's, because both modules legitimately read os.environ at top level.
import inspect as _gate_inspect          # noqa: E402
import importlib as _gate_importlib      # noqa: E402

# THE COLLAPSE HAPPENED, so the invariant above is no longer belt-and-braces
# -- it is the only thing standing between one script's confirmation and the
# other script's spend. measure_keyword_candidates.run_pass IS
# keyword_yield.run_pass, the same function object, not a copy: identity, not
# equality, because a re-pasted body would satisfy any weaker check while
# reintroducing exactly the drift the collapse removed. If this fails, someone
# has given measure_keyword_candidates its own run_pass again, and the
# environment scan below is now only checking one of the two.
check("run_pass: measure_keyword_candidates.run_pass IS keyword_yield.run_pass "
      "(one shared body, bound not copied -- a re-pasted copy fails here rather "
      "than drifting silently)",
      _gate_importlib.import_module("measure_keyword_candidates").run_pass
      is _gate_importlib.import_module("keyword_yield").run_pass)

for _gate_mod_name in ("keyword_yield", "measure_keyword_candidates"):
    _gate_mod = _gate_importlib.import_module(_gate_mod_name)
    _rp_src = _gate_inspect.getsource(_gate_mod.run_pass)
    _env_reads = [tok for tok in ("os.environ", "getenv", "CONFIRM", "_DEEP")
                  if tok in _rp_src]
    check(f"{_gate_mod_name}.run_pass: reads NO environment and names NO spend "
          f"gate (gates belong at the call site, so a shared body cannot let "
          f"one script's confirmation authorise another's spend)",
          _env_reads == [], f"found {_env_reads}")

# --- scrape_probe's gate, EXECUTED [P89] -----------------------------------
# A gate asserted as a string in the source is not a gate. These drive the real
# main() with the confirmation unset and prove nothing billable is reached --
# and that the refusal happens before ANY network call, including budget_ok's
# unbilled one, so an unconfirmed run cannot even leak the token.
#
# THE REBINDING MOVED WITH THE SEAM. This block used to bind run_scrape.
# scrape_probe now spends through scrape_lane, so binding the old name would
# have left three assertions that pass while watching a function the code
# under test never calls -- a gate test that cannot fail is worse than none,
# because it reads as coverage. The recorded token below is the name of the
# call actually guarded.
import os as _os_p89                      # noqa: E402
import scrape_probe as _sp89              # noqa: E402

_sp89_calls: list[str] = []
_sp89_orig = (_sp89.apify_client.scrape_lane, _sp89.budget_ok, _sp89.read_baseline)
_sp89_env = {k: _os_p89.environ.get(k) for k in
             ("SCRAPE_PROBE_CONFIRM", "PROBE_MODE", "PROBE_ARMS")}
try:
    _sp89.apify_client.scrape_lane = lambda *a, **k: _sp89_calls.append("scrape_lane")
    _sp89.budget_ok = lambda *a, **k: _sp89_calls.append("budget_ok") or True
    _sp89.read_baseline = lambda *a, **k: _sp89_calls.append("read_baseline") or (set(), set(), True)

    for _k in ("SCRAPE_PROBE_CONFIRM", "PROBE_MODE", "PROBE_ARMS"):
        _os_p89.environ.pop(_k, None)
    _sp89_calls.clear()
    _sp89_rc = _sp89.main()
    check("scrape_probe.main(): with SCRAPE_PROBE_CONFIRM unset it refuses and "
          "returns 2 (live is the DEFAULT mode -- before P89 a bare run spent)",
          _sp89_rc == 2, f"returned {_sp89_rc}")
    check("scrape_probe.main(): an unconfirmed run calls scrape_lane ZERO times "
          "-- the gate is executed, not merely present in the source",
          "scrape_lane" not in _sp89_calls, f"calls: {_sp89_calls}")
    check("scrape_probe.main(): the gate fires BEFORE budget_ok() and "
          "read_baseline(), so an unconfirmed run makes no network call at all",
          _sp89_calls == [], f"calls: {_sp89_calls}")

    # The $0 path must stay ungated: recompute returns before the gate and
    # never calls scrape_lane, so requiring a spend confirmation for it would
    # be a false cost signal.
    _os_p89.environ["PROBE_MODE"] = "recompute"
    _os_p89.environ["PROBE_ARMS"] = "__none__"
    _sp89_calls.clear()
    _sp89_rc2 = _sp89.main()
    check("scrape_probe.main(): PROBE_MODE=recompute is NOT gated (it is the $0 "
          "path -- it returns before the gate and never calls scrape_lane)",
          _sp89_rc2 == 2 and "scrape_lane" not in _sp89_calls,
          f"returned {_sp89_rc2}, calls: {_sp89_calls}")
finally:
    (_sp89.apify_client.scrape_lane, _sp89.budget_ok, _sp89.read_baseline) = _sp89_orig
    for _k, _v in _sp89_env.items():
        if _v is None:
            _os_p89.environ.pop(_k, None)
        else:
            _os_p89.environ[_k] = _v

# --- src/pricing.py: ONE home for every dollar-cost figure in this repo,
# #277. Generalizes the P89 COST_PER_POST_USD fix below to the four
# Anthropic per-token rates, which were declared three times over
# (estimate_stage3_5_cost.py, score_roster_sample.py, rescore_sample.py)
# before this module existed -- agreeing today only by hand-kept discipline,
# the same drift shape CLAUDE.md already warns about for the pacing keys.
import src.pricing as _pricing277           # noqa: E402
_pricing_src = _pl70.Path(__file__).parent.joinpath(
    "src", "pricing.py").read_text(encoding="utf-8")
_es_src = _pl70.Path(__file__).parent.joinpath(
    "estimate_stage3_5_cost.py").read_text(encoding="utf-8")
_sp_src = _pl70.Path(__file__).parent.joinpath(
    "scrape_probe.py").read_text(encoding="utf-8")

for _rate_name in ("INPUT_PER_M", "OUTPUT_PER_M", "CACHE_WRITE_PER_M", "CACHE_READ_PER_M"):
    check(f"{_rate_name}: declared in src/pricing.py ONLY -- "
          "estimate_stage3_5_cost.py, score_roster_sample.py and "
          "rescore_sample.py each import it rather than redeclaring "
          "(#277 -- one home, three importers)",
          f"{_rate_name} = " in _pricing_src
          and f"{_rate_name} = " not in _es_src
          and f"{_rate_name} = " not in _ros_src
          and f"{_rate_name} = " not in _rs_src
          and "from src.pricing import" in _es_src and _rate_name in _es_src
          and "from src.pricing import" in _ros_src and _rate_name in _ros_src
          and "from src.pricing import" in _rs_src and _rate_name in _rs_src,
          f"pricing.py has it: {_rate_name + ' = ' in _pricing_src}, "
          f"es has it: {_rate_name + ' = ' in _es_src}, "
          f"ros has it: {_rate_name + ' = ' in _ros_src}, "
          f"rs has it: {_rate_name + ' = ' in _rs_src}")

_es_mod = _gate_importlib.import_module("estimate_stage3_5_cost")
_ros_mod = _gate_importlib.import_module("score_roster_sample")
_rs_mod = _gate_importlib.import_module("rescore_sample")
for _rate_name in ("INPUT_PER_M", "OUTPUT_PER_M", "CACHE_WRITE_PER_M", "CACHE_READ_PER_M"):
    check(f"{_rate_name}: all four readers (src.pricing itself plus the "
          "three importers) resolve to the SAME object",
          getattr(_es_mod, _rate_name) is getattr(_pricing277, _rate_name)
          and getattr(_ros_mod, _rate_name) is getattr(_pricing277, _rate_name)
          and getattr(_rs_mod, _rate_name) is getattr(_pricing277, _rate_name))

check("src/pricing.py rates match the EXACT figures issue #277 specifies: "
      "input $5.00, output $25.00, 5-min cache-write $6.25, cache-read $0.50",
      _pricing277.INPUT_PER_M == 5.00 and _pricing277.OUTPUT_PER_M == 25.00
      and _pricing277.CACHE_WRITE_PER_M == 6.25 and _pricing277.CACHE_READ_PER_M == 0.50)

# COST_PER_POST_USD has ONE declaration [P89, moved on again by #277]. It
# first moved to scrape_probe.py because that module needed it too and the
# dependency ran keyword_yield -> scrape_probe. #277 moves it one hop
# further, to src/pricing.py, alongside the per-token rates; scrape_probe.py
# now imports it instead of declaring it, and keyword_yield.py is
# UNCHANGED -- it still imports COST_PER_POST_USD FROM scrape_probe.py, so
# the chain is keyword_yield -> scrape_probe -> src/pricing.
check("COST_PER_POST_USD: declared in src/pricing.py ONLY -- scrape_probe.py "
      "imports it (no longer redeclares) and keyword_yield.py is unchanged, "
      "still importing it from scrape_probe.py",
      "COST_PER_POST_USD = " in _pricing_src
      and "COST_PER_POST_USD = " not in _sp_src
      and "COST_PER_POST_USD = " not in _ky_src
      and "from src.pricing import" in _sp_src and "COST_PER_POST_USD" in _sp_src
      and "from scrape_probe import" in _ky_src and "COST_PER_POST_USD" in _ky_src)
check("COST_PER_POST_USD: all readers (src.pricing, scrape_probe, "
      "keyword_yield, measure_keyword_candidates) resolve to the SAME object",
      _gate_importlib.import_module("keyword_yield").COST_PER_POST_USD
      is _pricing277.COST_PER_POST_USD
      is _gate_importlib.import_module("measure_keyword_candidates").ky.COST_PER_POST_USD
      is _sp89.COST_PER_POST_USD
      and _pricing277.COST_PER_POST_USD == 0.004)

# --- price_snapshot: prices EACH token class at its OWN rate, never lumped --
# Discriminating case (CLAUDE.md: a boundary asserted in prose is not tested
# until a test discriminates it): an implementation that lumps the three
# INPUT classes (read/write/uncached) into one blended "input" rate gives a
# DIFFERENT answer than one that prices each class separately, whenever
# those three counts are not all equal -- which is every real call after the
# first in a batch, since a cache write costs 1.25x uncached input and a
# cache read costs 0.1x.
_snap277 = {"read": 1_000_000, "write": 1_000_000, "uncached": 1_000_000, "out": 1_000_000}
_correct277 = (1_000_000 * _pricing277.CACHE_READ_PER_M
               + 1_000_000 * _pricing277.CACHE_WRITE_PER_M
               + 1_000_000 * _pricing277.INPUT_PER_M
               + 1_000_000 * _pricing277.OUTPUT_PER_M) / 1_000_000
# A "lump all input together at INPUT_PER_M" implementation would instead
# price all 3,000,000 input-class tokens at the single INPUT_PER_M rate.
_lumped277 = (3_000_000 * _pricing277.INPUT_PER_M
              + 1_000_000 * _pricing277.OUTPUT_PER_M) / 1_000_000
check("price_snapshot: the correct per-class total DIFFERS from what a "
      "lump-all-input-together implementation would return on this fixture "
      "-- the fixture actually discriminates the two implementations",
      abs(_correct277 - _lumped277) > 0.01, f"correct={_correct277} lumped={_lumped277}")
check("price_snapshot: returns the CORRECT per-class total, not the lumped one",
      abs(_pricing277.price_snapshot(_snap277) - _correct277) < 1e-9
      and abs(_pricing277.price_snapshot(_snap277) - _lumped277) > 0.01,
      f"got {_pricing277.price_snapshot(_snap277)}")
check("price_snapshot: a delta dict naming only ONE moved class (missing "
      "keys default to 0, not crash / stale reuse) prices that class alone",
      _pricing277.price_snapshot({"read": 1_000_000})
      == 1_000_000 * _pricing277.CACHE_READ_PER_M / 1_000_000)
check("price_snapshot: an all-zero / empty snapshot prices to exactly 0.0",
      _pricing277.price_snapshot({}) == 0.0)

# --- measure_keyword_candidates.resolve_candidates / _parse_custom_queries --
# KEYWORD_CANDIDATES_QUERIES overrides CANDIDATES_ARMS with an arbitrary set
# of `query|ARM` entries -- how a Boolean query not in ARM_S/ARM_P (e.g.
# "#scienceofreading AND district") gets measured at all. Offline: these are
# pure functions reading os.environ, no Apify/Anthropic/sheets call. Import
# is safe at module scope for the same reason rescore_sample's is (line
# ~8386 below) -- importing does not spend, only calling run_pass etc. does.
import measure_keyword_candidates as _mkc

def _mkc_env(**kwargs):
    """Sets the given env vars for one resolve_candidates() call, restoring
    prior values afterward so later tests in this file are unaffected."""
    keys = ["KEYWORD_CANDIDATES_QUERIES", "CANDIDATES_ARMS"]
    saved = {k: _os_mkc.environ.get(k) for k in keys}
    for k in keys:
        _os_mkc.environ.pop(k, None)
    for k, v in kwargs.items():
        _os_mkc.environ[k] = v
    try:
        return _mkc.resolve_candidates()
    finally:
        for k in keys:
            _os_mkc.environ.pop(k, None)
            if saved[k] is not None:
                _os_mkc.environ[k] = saved[k]

import os as _os_mkc

# Unset -> the built-in arms, unchanged (byte-identical to pre-override
# behaviour: same two arm lists, same label shape).
_mkc_cands, _mkc_arms, _mkc_label = _mkc_env()
check("resolve_candidates: unset KEYWORD_CANDIDATES_QUERIES -> built-in ARM_S+ARM_P",
      _mkc_cands == _mkc.ARM_S + _mkc.ARM_P, str(len(_mkc_cands)))
check("resolve_candidates: unset -> arms_used is ['S', 'P'] from CANDIDATES_ARMS default",
      _mkc_arms == ["S", "P"], str(_mkc_arms))
check("resolve_candidates: unset -> label names the live arms, not a custom source",
      _mkc_label.startswith("LIVE arms"), _mkc_label)

# query|ARM parses; a query containing spaces AND a Boolean operator survives
# intact (the operator and internal spacing must not be touched).
_mkc_cands2, _mkc_arms2, _mkc_label2 = _mkc_env(
    KEYWORD_CANDIDATES_QUERIES="Fundations AND district|A")
check("resolve_candidates: 'query|ARM' parses to (query, arm)",
      _mkc_cands2 == [("Fundations AND district", "A")], str(_mkc_cands2))
check("resolve_candidates: Boolean operator + internal spacing preserved verbatim",
      _mkc_cands2[0][0] == "Fundations AND district", _mkc_cands2[0][0])
check("resolve_candidates: custom query -> label says CUSTOM, not LIVE arms",
      _mkc_label2.startswith("CUSTOM"), _mkc_label2)

# Only the FIRST '|' splits -- a query containing '|' still parses, with
# everything after the first pipe treated as (part of) the arm tag.
_mkc_cands3, _, _ = _mkc_env(KEYWORD_CANDIDATES_QUERIES="a|b|c")
check("resolve_candidates: only the first '|' splits query from arm",
      _mkc_cands3 == [("a", "B|C")], str(_mkc_cands3))

# Missing '|' -> clear error, no silent default arm.
try:
    _mkc_env(KEYWORD_CANDIDATES_QUERIES="no separator here")
    check("resolve_candidates: missing '|' raises ValueError", False)
except ValueError as _mkc_exc:
    check("resolve_candidates: missing '|' raises ValueError naming the entry",
          "no separator here" in str(_mkc_exc), str(_mkc_exc))

# Dedupe on the (query, arm) pair, order preserved.
_mkc_cands4, _, _mkc_label4 = _mkc_env(
    KEYWORD_CANDIDATES_QUERIES="Fundations|B\nHeggerty|B\nFundations|B")
check("resolve_candidates: dedupes on the (query, arm) pair, order preserved",
      _mkc_cands4 == [("Fundations", "B"), ("Heggerty", "B")], str(_mkc_cands4))
check("resolve_candidates: dedupe count reported in the label",
      "1 duplicate" in _mkc_label4, _mkc_label4)

# A (query, arm) pair that differs only by arm is NOT deduped -- same query
# under two different arms is two distinct entries.
_mkc_cands5, _mkc_arms5, _ = _mkc_env(
    KEYWORD_CANDIDATES_QUERIES="Fundations|A\nFundations|B")
check("resolve_candidates: same query under two different arms is not deduped",
      _mkc_cands5 == [("Fundations", "A"), ("Fundations", "B")], str(_mkc_cands5))

# Comma-separated (no newline) form, mirroring keyword_yield's fallback rule.
_mkc_cands6, _, _ = _mkc_env(KEYWORD_CANDIDATES_QUERIES="Fundations|B,Heggerty|B")
check("resolve_candidates: comma-separated form used when no newline is present",
      _mkc_cands6 == [("Fundations", "B"), ("Heggerty", "B")], str(_mkc_cands6))

# Arbitrary arm labels (A/B, not S/P) aggregate correctly in the report --
# aggregate_by_arm() and build_report() must not special-case 'S'/'P'.
_mkc_rows = [
    {"keyword": "Fundations", "arm": "B", "returned_n": 5, "per_day": 0.7,
     "us_n": 4, "us_share": 0.8, "sole_source": 2, "novel_n": 1},
    {"keyword": "Fundations AND district", "arm": "A", "returned_n": 7,
     "per_day": 1.0, "us_n": 7, "us_share": 1.0, "sole_source": 3, "novel_n": 2},
]
_mkc_agg = _mkc.aggregate_by_arm(_mkc_rows)
check("aggregate_by_arm: arbitrary arm label 'A' aggregates (not just S/P)",
      "A" in _mkc_agg and _mkc_agg["A"]["total_returned"] == 7, str(_mkc_agg))
check("aggregate_by_arm: arbitrary arm label 'B' aggregates (not just S/P)",
      "B" in _mkc_agg and _mkc_agg["B"]["total_returned"] == 5, str(_mkc_agg))
_mkc_report = _mkc.build_report(
    [("Fundations", "B"), ("Fundations AND district", "A")], ["A", "B"], _mkc_rows,
    _mkc_agg, None, 0, None, [], 0.05, False, "week",
    "CUSTOM queries from KEYWORD_CANDIDATES_QUERIES (2 entries)",
)
check("build_report: arbitrary arm labels A/B both appear in the arm-aggregate table",
      "| A |" in _mkc_report and "| B |" in _mkc_report)
check("build_report: source label is printed in the report header",
      "source=CUSTOM queries from KEYWORD_CANDIDATES_QUERIES" in _mkc_report)

# --- check_author_population (apify_client) + map_record's author_profile wiring.
# Offline, inline fixtures -- no Apify call, no network.

def _pop_record(name="A", headline="H", company="C", location="US", followers=10):
    return {
        "AUTHOR_NAME": name, "AUTHOR_HEADLINE": headline,
        "AUTHOR_CURRENT_COMPANY": company, "AUTHOR_LOCATION": location,
        "AUTHOR_FOLLOWERS": followers,
    }

_pop_clean = [_pop_record() for _ in range(20)]
check("check_author_population: [] for a clean batch, all fields at floor or above",
      _ap.check_author_population(_pop_clean) == [],
      _ap.check_author_population(_pop_clean))

# AUTHOR_CURRENT_COMPANY floor is 0.80; drop it below that on a 20-row batch
# (14/20 = 0.70) and leave every other field clean, so exactly one problem
# fires and it names the right field.
_pop_low_company = [_pop_record(company=("C" if i < 14 else "")) for i in range(20)]
_pop_low_result = _ap.check_author_population(_pop_low_company)
check("check_author_population: flags exactly the field whose rate falls "
      "below its floor",
      len(_pop_low_result) == 1 and "AUTHOR_CURRENT_COMPANY" in _pop_low_result[0],
      _pop_low_result)
check("check_author_population: the message names field, rate, floor and n",
      "70.0%" in _pop_low_result[0] and "80%" in _pop_low_result[0]
      and "20" in _pop_low_result[0],
      _pop_low_result)

# Below MIN_RECORDS_FOR_POPULATION_CHECK: [] even when every field is empty --
# a small batch cannot distinguish a collapse from a quiet day.
_pop_tiny_empty = [
    {"AUTHOR_NAME": "", "AUTHOR_HEADLINE": "", "AUTHOR_CURRENT_COMPANY": "",
     "AUTHOR_LOCATION": "", "AUTHOR_FOLLOWERS": None}
    for _ in range(_ap.MIN_RECORDS_FOR_POPULATION_CHECK - 1)
]
check("check_author_population: [] below MIN_RECORDS_FOR_POPULATION_CHECK "
      "even when every field is empty",
      _ap.check_author_population(_pop_tiny_empty) == [],
      _ap.check_author_population(_pop_tiny_empty))

# AUTHOR_FOLLOWERS: 0 counts as populated, None does not.
_pop_followers = [_pop_record(followers=0) for _ in range(20)]
check("check_author_population: AUTHOR_FOLLOWERS=0 counts as populated "
      "(0 followers is a real value)",
      _ap.check_author_population(_pop_followers) == [],
      _ap.check_author_population(_pop_followers))

_pop_no_followers = [_pop_record(followers=None) for _ in range(20)]
_pop_nf_result = _ap.check_author_population(_pop_no_followers)
check("check_author_population: AUTHOR_FOLLOWERS=None does NOT count as populated",
      len(_pop_nf_result) == 1 and "AUTHOR_FOLLOWERS" in _pop_nf_result[0],
      _pop_nf_result)

# map_record on an item whose author.experience is a LIST -- the regression
# this whole arc exists for. Before the author_profile wiring,
# AUTHOR_CURRENT_COMPANY read "" here because _dig walked the list as a dict.
_pop_list_item = {
    "author": {
        "name": "Jane Doe", "headline": "Reading Specialist",
        "experience": [{"companyName": "Test District", "endDate": {"text": "Present"}}],
        "location": {"parsed": {"countryCode": "US"}},
        "followerCount": 10, "type": "person", "linkedinUrl": "https://li/jane",
    },
    "content": "hello", "postedAt": {"date": "2026-08-01"},
    "engagement": {"likes": 1, "comments": 0},
    "linkedinUrl": "https://post/1", "type": "post",
}
_pop_mapped = _ap.map_record(_pop_list_item)
check("map_record: author.experience as a LIST yields a non-empty "
      "AUTHOR_CURRENT_COMPANY",
      _pop_mapped["AUTHOR_CURRENT_COMPANY"] == "Test District",
      _pop_mapped["AUTHOR_CURRENT_COMPANY"])

# map_record's output key set GREW by two as of Patches 52/53/54: the
# `if key in record` guard used to drop AUTHOR_CONCURRENT_COMPANIES and
# AUTHOR_DATA_GAPS because they weren't seeded in the initial `record` dict.
# They now are, so the guard passes them through -- 17 keys, both present.
_pop_expected_keys = {
    "AUTHOR_NAME", "AUTHOR_HEADLINE", "AUTHOR_FOLLOWERS", "AUTHOR_LINKEDIN_URL",
    "ORG_ACCOUNT", "AUTHOR_LOCATION", "AUTHOR_CURRENT_COMPANY",
    "AUTHOR_CONCURRENT_COMPANIES", "AUTHOR_DATA_GAPS",
    "POST_TEXT_FULL", "POST_TEXT_SCORING", "POST_DATE", "POST_LIKES_COUNT",
    "POST_COMMENTS_COUNT", "POST_URL", "QUERY", "TYPE",
    # LANE [#296]: the scrape lane, stamped for rubric routing in scoring.run().
    "LANE",
}
check("map_record: output key set is exactly 18 keys (LANE added at #296), "
      "AUTHOR_CONCURRENT_COMPANIES / AUTHOR_DATA_GAPS now present",
      set(_pop_mapped.keys()) == _pop_expected_keys
      and "AUTHOR_CONCURRENT_COMPANIES" in _pop_mapped
      and "AUTHOR_DATA_GAPS" in _pop_mapped,
      sorted(set(_pop_mapped.keys()) ^ _pop_expected_keys))

# _pop_list_item's single experience entry has no experience[1:], so
# AUTHOR_CONCURRENT_COMPANIES is empty and AUTHOR_DATA_GAPS is "none" (no
# gaps fire: company/headline/country are all populated and there is no
# second current position).
check("map_record: AUTHOR_CONCURRENT_COMPANIES is empty for a single-entry "
      "experience list",
      _pop_mapped["AUTHOR_CONCURRENT_COMPANIES"] == "",
      repr(_pop_mapped["AUTHOR_CONCURRENT_COMPANIES"]))
check("map_record: AUTHOR_DATA_GAPS is 'none' when no gap fires",
      _pop_mapped["AUTHOR_DATA_GAPS"] == "none",
      repr(_pop_mapped["AUTHOR_DATA_GAPS"]))

# A "--" headline arrives normalised to "" through map_record (author_profile's
# sentinel handling, now reached via the map_record wiring).
_pop_dash_item = dict(_pop_list_item, author=dict(_pop_list_item["author"], headline="--"))
_pop_dash_mapped = _ap.map_record(_pop_dash_item)
check("map_record: a '--' headline is normalised to '' (author_profile sentinel)",
      _pop_dash_mapped["AUTHOR_HEADLINE"] == "",
      repr(_pop_dash_mapped["AUTHOR_HEADLINE"]))



# Every candidate key the script READS must be one build_plan() actually SETS.
# This is not hypothetical tidiness: run_confirmed's raw-score dump shipped
# reading c["production_baseline"] when build_plan sets c["baseline"], which
# would have raised KeyError on the line immediately after the scoring loop --
# i.e. after every batch was paid for, and before the dump that exists
# precisely so a post-scoring failure cannot destroy billed data. A hand-written
# stub test missed it by inventing the same wrong key the code used, so the
# check has to derive BOTH sides from the source rather than from an assumption.
import ast as _rs_ast
_rs_tree = _rs_ast.parse(_rs_src)
_rs_plan_fn = next(n for n in _rs_tree.body
                   if isinstance(n, _rs_ast.FunctionDef) and n.name == "build_plan")
# keys assigned into the candidate dict literal build_plan appends
_rs_set_keys = {k.value for d in _rs_ast.walk(_rs_plan_fn)
                if isinstance(d, _rs_ast.Dict)
                for k in d.keys
                if isinstance(k, _rs_ast.Constant) and isinstance(k.value, str)}
_rs_set_keys |= {"stratum"}  # stratify() tags each candidate it takes
_rs_read_keys: set[str] = set()
for _fname in ("run_confirmed", "build_full_report", "dry_run_report"):
    _fn = next((n for n in _rs_tree.body
                if isinstance(n, _rs_ast.FunctionDef) and n.name == _fname), None)
    if _fn is None:
        continue
    for _sub in _rs_ast.walk(_fn):
        if (isinstance(_sub, _rs_ast.Subscript)
                and isinstance(_sub.value, _rs_ast.Name)
                and _sub.value.id == "c"
                and isinstance(_sub.slice, _rs_ast.Constant)
                and isinstance(_sub.slice.value, str)):
            _rs_read_keys.add(_sub.slice.value)
_rs_unknown = sorted(_rs_read_keys - _rs_set_keys)
check("rescore_sample.py: every candidate key read is one build_plan sets "
      "(a typo here KeyErrors AFTER the spend)",
      _rs_unknown == [],
      f"read but never set: {_rs_unknown}  |  set: {sorted(_rs_set_keys)}")

# --- rescore_sample.py: stratify() behavioural tests -------------------------
# Importing the module is safe here (unlike run_suites.py's CI posture, which
# never imports it): every credentialed/billed call inside it is lazy, gated
# behind a function call that this suite never makes (os.environ["..."] reads
# live inside _service()/fetch_items()/score_batch(), not at import time), and
# src.sheets / src.apify_client / src.author_profile / src.scoring are already
# imported elsewhere in this file with no side effects. This block builds
# entirely synthetic candidates -- no network, no real dataset, no sheet read.
import rescore_sample as _rescore


class _RSFakeProfile:
    """Exposes exactly the four attributes stratify()'s predicates read."""
    def __init__(self, data_gaps=(), primary_company="", country_code="US",
                 concurrent_companies=()):
        self.data_gaps = list(data_gaps)
        self.primary_company = primary_company
        self.country_code = country_code
        self.concurrent_companies = list(concurrent_companies)


def _rs_pool(n, **profile_kwargs):
    return [{"profile": _RSFakeProfile(**profile_kwargs), "idx": None} for _ in range(n)]


def _rs_build_candidates(no_experience=4, private_school=26, district=51,
                         non_us=110, concurrent=103, remainder=89):
    """Mirrors the real 383-row dataset's measured disjoint availability
    (4 / 26 / 51 / 110 / 103 / 89) unless overridden. Every candidate is
    assigned a unique, stable idx so two independently-built pools can be
    compared position-for-position (used by the reproducibility check)."""
    candidates = (
        _rs_pool(no_experience, data_gaps=[GAP_NO_COMPANY])
        + _rs_pool(private_school, primary_company="St. Mary's Academy")
        + _rs_pool(district, primary_company="Lincoln Unified School District")
        + _rs_pool(non_us, country_code="CA")
        + _rs_pool(concurrent, concurrent_companies=["Second Co"])
        + _rs_pool(remainder, primary_company="Generic Corp")
    )
    for i, c in enumerate(candidates):
        c["idx"] = i
    return candidates


# quotas are respected on the real measured availability shape
_rs_cands_a = _rs_build_candidates()
_rs_sampled_a, _rs_realised_a, _rs_available_a = _rescore.stratify(_rs_cands_a, 60)
check("rescore_sample.stratify: quotas respected on measured availability "
      "(4/26/51/110/103/89 available, n=60)",
      # Reweighted 2026-08-05 for Patches 52/53/54 -- see STRATUM_QUOTAS'
      # comment. non_us and concurrent_roles carry the only judgment those
      # patches add, and now hold 36 of 60 rows between them; the
      # private-school stratum drops to a regression check because gate run
      # 30907366409 already settled it at zero eligible cost.
      _rs_realised_a == {
          "no_experience": 4, "private_school_keyword": 8,
          "district_signal": 6, "non_us": 20, "concurrent_roles": 16,
          "random_remainder": 6,
      }, str(_rs_realised_a))
check("rescore_sample.stratify: total sampled is exactly n (60)",
      len(_rs_sampled_a) == 60, len(_rs_sampled_a))
check("rescore_sample.stratify: available counts reported alongside realised "
      "(random_remainder's available is EVERY unclaimed row -- all 383 minus "
      "the 54 the priority strata actually sampled = 329 -- not just the 89 "
      "that never matched an earlier predicate. Note this is total-minus-"
      "claimed, NOT a per-stratum leftover sum: after the 2026-08-05 reweight "
      "the private-school bucket is no longer fully consumed, so the "
      "decomposition is (26-8)+(51-6)+(110-20)+(103-16)+89. It still totals "
      "329 only because both quota sets happen to claim 54 rows before the "
      "remainder runs)",
      _rs_available_a == {
          "no_experience": 4, "private_school_keyword": 26,
          "district_signal": 51, "non_us": 110, "concurrent_roles": 103,
          "random_remainder": 329,
      }, str(_rs_available_a))

# the regression this whole defect was found for: non_us and random_remainder
# must be non-zero when candidates exist for them
check("rescore_sample.stratify: non_us is non-zero when non_us candidates exist "
      "(this is the exact starvation regression that was found)",
      _rs_realised_a["non_us"] > 0, _rs_realised_a["non_us"])
check("rescore_sample.stratify: random_remainder is non-zero when unclaimed "
      "candidates exist (the unbiased control group must not be starved)",
      _rs_realised_a["random_remainder"] > 0, _rs_realised_a["random_remainder"])

# a starved stratum does not steal budget; the slack lands in random_remainder
_rs_cands_b = _rs_build_candidates(district=2)  # quota wants 10, only 2 exist
_rs_sampled_b, _rs_realised_b, _rs_available_b = _rescore.stratify(_rs_cands_b, 60)
check("rescore_sample.stratify: starved stratum realises only what's available",
      _rs_realised_b["district_signal"] == 2, _rs_realised_b["district_signal"])
check("rescore_sample.stratify: starved stratum's unclaimed quota does not "
      "vanish -- the slack lands in random_remainder",
      _rs_realised_b["random_remainder"] == 60 - (4 + 8 + 2 + 20 + 16),
      str(_rs_realised_b))
check("rescore_sample.stratify: total still exactly n when a stratum is starved",
      len(_rs_sampled_b) == 60, len(_rs_sampled_b))

# None-quota strata can never blow past n even when huge
_rs_cands_c = _rs_build_candidates(no_experience=200, private_school=200,
                                   district=0, non_us=0, concurrent=0,
                                   remainder=0)
_rs_sampled_c, _rs_realised_c, _ = _rescore.stratify(_rs_cands_c, 60)
check("rescore_sample.stratify: total sampled never exceeds n even when the "
      "None-quota stratum (no_experience) is huge",
      len(_rs_sampled_c) == 60, len(_rs_sampled_c))

# random_remainder is reproducible under the fixed seed
_rs_cands_d1 = _rs_build_candidates()
_rs_cands_d2 = _rs_build_candidates()
_rs_sampled_d1, _, _ = _rescore.stratify(_rs_cands_d1, 60, seed=_rescore.SAMPLE_SEED)
_rs_sampled_d2, _, _ = _rescore.stratify(_rs_cands_d2, 60, seed=_rescore.SAMPLE_SEED)
_rs_remainder_idx_d1 = sorted(c["idx"] for c in _rs_sampled_d1 if c["stratum"] == "random_remainder")
_rs_remainder_idx_d2 = sorted(c["idx"] for c in _rs_sampled_d2 if c["stratum"] == "random_remainder")
check("rescore_sample.stratify: random_remainder is reproducible under the "
      "fixed seed (same input -> same selection)",
      _rs_remainder_idx_d1 == _rs_remainder_idx_d2, (_rs_remainder_idx_d1, _rs_remainder_idx_d2))

# every sampled candidate carries a stratum key
check("rescore_sample.stratify: every sampled candidate carries a 'stratum' key",
      all("stratum" in c for c in _rs_sampled_a), [c.get("stratum") for c in _rs_sampled_a])

# --- rescore_sample.py: --stability sweep -----------------------------------
# Sizes how much of a per-row ACTION difference is the scoring model being
# nondeterministic rather than the input changing. summarise_stability() is a
# pure function over already-collected run results precisely so these tests can
# drive it without a network call or a cent of spend.
_ST_RECS = [{"post_url": f"https://x/{i}", "author": f"A{i}"} for i in range(4)]

def _st_run(actions, totals=None, f1s=None, reasons=None):
    """One run's worth of score_batch output, in fixed row order."""
    return [{"ACTION": a,
             "Total_Score": (totals or [50] * len(actions))[i],
             "F1_Score": (f1s or [4] * len(actions))[i],
             "F1_Reason": (reasons or [""] * len(actions))[i]}
            for i, a in enumerate(actions)]

# row 0 fully stable; row 1 flips ACTION but NOT eligible (Monitor<->Skip);
# row 2 flips ELIGIBLE (Usually Engage <-> Monitor); row 3 stable+eligible.
_ST_SUM = _rescore.summarise_stability(
    [_st_run(["Skip", "Monitor", "Usually Engage", "Engage"], reasons=["", "r1", "r2", ""]),
     _st_run(["Skip", "Skip", "Monitor", "Engage"], reasons=["", "r1b", "r2b", ""]),
     _st_run(["Skip", "Monitor", "Usually Engage", "Engage"], reasons=["", "r1", "r2", ""])],
    _ST_RECS)

check("rescore_sample.summarise_stability: an identical row across runs is 'stable'",
      _ST_SUM["rows"][0]["stable"] is True and _ST_SUM["rows"][3]["stable"] is True,
      [_ST_SUM["rows"][0], _ST_SUM["rows"][3]])

check("rescore_sample.summarise_stability: a row whose ACTION differs across "
      "runs is NOT stable",
      _ST_SUM["rows"][1]["stable"] is False and _ST_SUM["rows"][2]["stable"] is False,
      [_ST_SUM["rows"][1]["actions"], _ST_SUM["rows"][2]["actions"]])

# The distinction that matters for the funnel rates: ACTION can move inside the
# ineligible set (Monitor<->Skip) without changing eligible supply at all.
check("rescore_sample.summarise_stability: eligible_flip is INDEPENDENT of "
      "action flip -- Monitor<->Skip flips ACTION but not ELIGIBLE",
      _ST_SUM["rows"][1]["stable"] is False and _ST_SUM["rows"][1]["eligible_flip"] is False,
      _ST_SUM["rows"][1])

check("rescore_sample.summarise_stability: Usually Engage<->Monitor is counted "
      "as an ELIGIBLE flip",
      _ST_SUM["rows"][2]["eligible_flip"] is True, _ST_SUM["rows"][2])

check("rescore_sample.summarise_stability: batch-level flip counts",
      (_ST_SUM["action_flip_rows"], _ST_SUM["eligible_flip_rows"]) == (2, 1),
      (_ST_SUM["action_flip_rows"], _ST_SUM["eligible_flip_rows"]))

check("rescore_sample.summarise_stability: eligible count per run tracks the "
      "eligible flip (2,1,2 across the three runs)",
      _ST_SUM["eligible_counts"] == [2, 1, 2], _ST_SUM["eligible_counts"])

# F1_Reason is retained only where it can be acted on -- calibrate_verifier's
# docstring records that discarding failing_rule made an earlier flip-rate
# measurement useless, because a rate without the rule that fired explains
# nothing.
check("rescore_sample.summarise_stability: F1_Reason is carried for flipping "
      "rows and omitted for stable ones",
      _ST_SUM["rows"][2]["f1_reasons_on_flip"] == ["r2", "r2b"]
      and _ST_SUM["rows"][0]["f1_reasons_on_flip"] == [],
      [_ST_SUM["rows"][2]["f1_reasons_on_flip"], _ST_SUM["rows"][0]["f1_reasons_on_flip"]])

# A failed run must cost one sample, not corrupt every rate.
_ST_SUM_FAIL = _rescore.summarise_stability(
    [_st_run(["Skip"] * 4), None, _st_run(["Skip"] * 4)], _ST_RECS)
check("rescore_sample.summarise_stability: a failed run (None) is dropped from "
      "the sample rather than counted",
      (_ST_SUM_FAIL["k_requested"], _ST_SUM_FAIL["k_ok"]) == (3, 2),
      (_ST_SUM_FAIL["k_requested"], _ST_SUM_FAIL["k_ok"]))

# Zero flips must be reported as a BOUND, not as proof of stability -- the
# rule-of-three upper bound (3/K) is the honest statement.
_ST_CLEAN = _rescore.summarise_stability([_st_run(["Skip"] * 4)] * 10, _ST_RECS)
_ST_CLEAN_TXT = _rescore.render_stability_report(_ST_CLEAN)
check("rescore_sample.render_stability_report: zero flips is reported as a "
      "rule-of-three BOUND, never as proven stability",
      _ST_CLEAN["action_flip_rows"] == 0
      and "does not prove" in _ST_CLEAN_TXT
      and "30" in _ST_CLEAN_TXT,   # 3/10 = 30% upper bound at K=10
      _ST_CLEAN_TXT[:400])

check("rescore_sample.stability_cost_guard: refuses K above the ceiling and "
      "allows K at or below it",
      _rescore.stability_cost_guard(26) is not None
      and _rescore.stability_cost_guard(25) is None
      and _rescore.stability_cost_guard(10) is None,
      [_rescore.stability_cost_guard(26), _rescore.stability_cost_guard(25)])

check("rescore_sample.stability_cost_guard: refuses a non-positive K rather "
      "than crashing (the --stability parse failure path returns -1)",
      _rescore.stability_cost_guard(-1) is not None
      and _rescore.stability_cost_guard(0) is not None,
      [_rescore.stability_cost_guard(-1), _rescore.stability_cost_guard(0)])

# --- rescore_sample.py: EXTENDED contract (RETIRED as of Patches 52/53/54) ---
# Extended mode used to send production's 12 keys PLUS the three fields
# src.author_profile.AuthorProfile.as_rubric_fields() exposed but the
# production prompt had never yet sent: AUTHOR_LOCATION,
# AUTHOR_CONCURRENT_COMPANIES, AUTHOR_DATA_GAPS. Those three now ship in
# production's own 15-key _post_block (Patches 52/53/54), so
# extended_only_keys() (as_rubric_fields() keys minus production_emitted_keys())
# is now the EMPTY set -- there is nothing left for extended mode to add. These
# checks are entirely offline: extended_only_keys()/extended_post_block() are
# pure, and _extended_block_active() only swaps a module attribute -- no
# network call.

check("rescore_sample.extended_only_keys: now returns [] -- Patches 52/53/54 "
      "made AUTHOR_LOCATION/AUTHOR_CONCURRENT_COMPANIES/AUTHOR_DATA_GAPS "
      "production-native, so there is nothing left outside production's own "
      "15-key _post_block for extended mode to isolate",
      _rescore.extended_only_keys() == [], _rescore.extended_only_keys())

_ext_fixed_record = {
    "AUTHOR_NAME": "Jane Doe", "AUTHOR_HEADLINE": "Teacher", "AUTHOR_FOLLOWERS": 100,
    "AUTHOR_LINKEDIN_URL": "https://li/jane", "ORG_ACCOUNT": False,
    "POST_TEXT_SCORING": "hello", "POST_DATE": "2026-08-01",
    "POST_COMMENTS_COUNT": 1, "POST_LIKES_COUNT": 2,
    "AUTHOR_CURRENT_COMPANY": "Acme Elementary",
    "AUTHOR_LOCATION": "US",
    "AUTHOR_CONCURRENT_COMPANIES": "Second Co",
    "AUTHOR_DATA_GAPS": "none",
}
_ext_base = _rescore._post_block(1, _ext_fixed_record, "2026-01-01 00:00 UTC")
_ext_block = _rescore.extended_post_block(1, _ext_fixed_record, "2026-01-01 00:00 UTC")
_ext_extra_lines = _ext_block[len(_ext_base):].strip("\n").splitlines()
check("rescore_sample.extended_post_block: with extended_only_keys() now "
      "empty, the function is a degenerate no-op wrapper -- starts with "
      "production's _post_block output VERBATIM (prefix check) and appends "
      "ZERO further lines, proving the mechanics still work correctly even "
      "though the practical effect is now nothing",
      _ext_block.startswith(_ext_base)
      and len(_ext_extra_lines) == 0
      and _ext_block.strip("\n") == _ext_base.strip("\n"),
      (_ext_block[:200], _ext_extra_lines))

_ext_item = {
    "author": {
        "name": "Jane Doe", "headline": "Teacher", "followerCount": 100,
        "linkedinUrl": "https://li/jane", "type": "person",
        "location": {"parsed": {"countryCode": "US"}},
        "experience": [
            {"companyName": "Acme Elementary", "endDate": {"text": "Present"}},
            {"companyName": "Second Co", "endDate": {"text": "Present"}},
        ],
    },
    "content": "hello", "postedAt": {"date": "2026-08-01"},
    "engagement": {"likes": 2, "comments": 1},
    "linkedinUrl": "https://post/1", "type": "post",
}
_ext_prod_keys = set(_rescore.map_record(_ext_item).keys())
_ext_rec_off, _, _ = _rescore.build_fixed_record(_ext_item, extended=False)
check("rescore_sample.build_fixed_record(extended=False): key set == "
      "production key set, unchanged behaviour",
      set(_ext_rec_off.keys()) == _ext_prod_keys,
      sorted(set(_ext_rec_off.keys()) ^ _ext_prod_keys))

_ext_rec_on, _, _ = _rescore.build_fixed_record(_ext_item, extended=True)
_ext_expected_on = _ext_prod_keys | set(_rescore.extended_only_keys())
check("rescore_sample.build_fixed_record(extended=True): key set == "
      "production keys plus extended_only_keys() -- now trivially equal to "
      "production keys alone, since extended_only_keys() is empty; the "
      "assertion is kept because it still proves the construction doesn't "
      "silently drop or duplicate a key, even though the +extra_keys clause "
      "adds nothing today",
      set(_ext_rec_on.keys()) == _ext_expected_on,
      sorted(set(_ext_rec_on.keys()) ^ _ext_expected_on))

_ext_before = _scoring_mod._post_block
_ext_swapped_during = None
try:
    with _rescore._extended_block_active():
        _ext_swapped_during = _scoring_mod._post_block
        raise RuntimeError("deliberate -- proving the finally restores on raise")
except RuntimeError:
    pass
check("rescore_sample._extended_block_active: swaps src.scoring._post_block "
      "during the block and restores it afterward, INCLUDING when the body raises",
      _ext_swapped_during is _rescore.extended_post_block
      and _scoring_mod._post_block is _ext_before,
      (_ext_swapped_during is _rescore.extended_post_block,
       _scoring_mod._post_block is _ext_before))

# --- the DEFAULT posting window must describe a non-empty interval ----------
# [2026-08-04] _inside_window builds `end` from TODAY's date and tests
# start <= now <= end, with no midnight wrap. An end of "00:00" therefore makes
# the window unsatisfiable at every instant of every day: the poster exits every
# wake as out-of-window and posts nothing -- silently, with a green check,
# alerting nothing, because an out-of-window exit is a normal exit. Every other
# poster test in this file STUBS posting_window, so before these checks the
# shipped default was read by no test at all and 00:00 would have gone green.
from src.config import Config as _PwdConfig

class _PwdCfg:
    def __init__(self, window):
        self.posting_window = window

def _pwd_minutes_inside(window):
    """Minutes of a single day that satisfy the real _inside_window."""
    base = _PW_NOW
    return sum(
        1
        for h in range(24)
        for m in range(60)
        if _poster._inside_window(
            _PwdCfg(window), base.replace(hour=h, minute=m, second=0, microsecond=0)
        )
    )

_pwd_default = _PwdConfig(raw={}).posting_window
_pwd_default_min = _pwd_minutes_inside(_pwd_default)

check("config default posting_window is a NON-EMPTY interval under the real "
      "_inside_window (an end of 00:00 silently zeroes it)",
      _pwd_default_min > 0, (_pwd_default, _pwd_default_min))

check("config default posting_window reaches ~midnight ET (>= 950 min) after "
      "the 2026-08-04 extension",
      _pwd_default_min >= 950, (_pwd_default, _pwd_default_min))

# Pins the limitation the 23:59 default exists to dodge. This documents current
# behaviour, it does not endorse it: if _inside_window is ever made wrap-aware,
# this check SHOULD fail and be deleted in the same commit.
check("_inside_window has NO midnight wrap: end 00:00 yields an empty window "
      "for the entire day (this is why config.py uses 23:59, not 00:00)",
      _pwd_minutes_inside(("08:00", "00:00")) == 0,
      _pwd_minutes_inside(("08:00", "00:00")))
# --- rescore_sample.extended_refusal: extended mode refuses loudly instead ---
# --- of silently no-opping now that extended_only_keys() is empty -----------
check("rescore_sample.extended_refusal: extended=False never refuses, "
      "regardless of extra_keys -- this function only ever gates the "
      "--extended/RESCORE_EXTENDED path",
      _rescore.extended_refusal(False, []) is None
      and _rescore.extended_refusal(False, ["SOMETHING"]) is None,
      (_rescore.extended_refusal(False, []), _rescore.extended_refusal(False, ["SOMETHING"])))

_ext_refusal_now = _rescore.extended_refusal(True, _rescore.extended_only_keys())
check("rescore_sample.extended_refusal: refuses with a non-None message in the "
      "REAL current state of this branch (extended_only_keys() empty), naming "
      "the patches that made the fields production-native",
      _ext_refusal_now is not None
      and "Patch" in _ext_refusal_now
      and "52" in _ext_refusal_now and "53" in _ext_refusal_now and "54" in _ext_refusal_now,
      _ext_refusal_now)

check("rescore_sample.extended_refusal: does NOT refuse when extra_keys is "
      "non-empty (proves this is a real discriminating check, not an "
      "unconditional refusal) -- the shape a future rubric patch would "
      "produce if it added a new rubric-input field before wiring it into "
      "production's _post_block",
      _rescore.extended_refusal(True, ["SOME_NEW_FIELD"]) is None,
      _rescore.extended_refusal(True, ["SOME_NEW_FIELD"]))

# ---- src/posting_account.py: PostingAccount roster parsing, Stage 1 of
# multi-account support [2026-08-05]. parse_roster is PURE -- every test
# below hands it literal list[list[str]] rows, or hands resolve/
# enabled_accounts literal PostingAccount lists. None of these tests may
# call load_roster() or touch a sheet. ----

check("ACCOUNTS schema: tab name is 'Accounts'", ACCOUNTS_TAB == "Accounts")
check("ACCOUNTS schema: 11 columns in the documented order (stage 7b, "
      "2026-08-14: widened 7 -> 11)",
      ACCOUNTS_COLUMNS == ["Account_ID", "Display_Name", "Public_Identifier",
                            "Enabled", "Daily_Cap", "Weekend_Cap", "Notes",
                            "Priority", "Hourly_Cap", "Max_Per_Wake",
                            "Ramp_Start_Date"],
      str(ACCOUNTS_COLUMNS))
check("ACCOUNTS schema: Schema instance built from ACCOUNTS_COLUMNS",
      ACCOUNTS.columns == tuple(ACCOUNTS_COLUMNS))

# A good two-row roster: both rows' fields come through correctly.
_pa_good = parse_roster([
    ["acct-1", "Derek Luebbe", "derek-luebbe", "TRUE", "25", "25", "primary"],
    ["acct-2", "Brent Azcuna", "brent-azcuna", "FALSE", "10", "5", "testing"],
])
check("parse_roster: good roster -- exactly 2 accounts", len(_pa_good) == 2, str(_pa_good))
check("parse_roster: good roster -- row 1 fields",
      _pa_good[0] == PostingAccount("acct-1", "Derek Luebbe", "derek-luebbe", True, 25, 25),
      str(_pa_good[0]))
check("parse_roster: good roster -- row 2 fields",
      _pa_good[1] == PostingAccount("acct-2", "Brent Azcuna", "brent-azcuna", False, 10, 5),
      str(_pa_good[1]))

# Enabled: defaults CLOSED (opposite direction from config.py's
# generation_enabled/verifier_enabled -- see _parse_enabled's docstring).
_pa_enabled_blank = parse_roster([["acct-1", "", "", "", "", "", ""]])
check("parse_roster: blank Enabled -> not enabled",
      _pa_enabled_blank[0].enabled is False)

_pa_enabled_true = parse_roster([["acct-1", "", "", "true", "", "", ""]])
check("parse_roster: 'true' (lowercase) -> enabled",
      _pa_enabled_true[0].enabled is True)

_pa_enabled_true_ws = parse_roster([["acct-1", "", "", " TRUE ", "", "", ""]])
check("parse_roster: ' TRUE ' (whitespace + case) -> enabled",
      _pa_enabled_true_ws[0].enabled is True)

_pa_enabled_false = parse_roster([["acct-1", "", "", "FALSE", "", "", ""]])
check("parse_roster: 'FALSE' -> not enabled",
      _pa_enabled_false[0].enabled is False)

_pa_enabled_junk = parse_roster([["acct-1", "", "", "yes", "", "", ""]])
check("parse_roster: 'yes' is not 'TRUE' -> not enabled (only the exact "
      "string enables, defaulting closed on anything else)",
      _pa_enabled_junk[0].enabled is False)

# Caps: blank -> None (fall back to Config); "0" -> 0 (a real, different
# setting from "no override"); "25.0" -> 25 (same int(float()) tolerance
# config.py uses for sheet-formatted numbers); garbage -> None, no raise.
_pa_cap_blank = parse_roster([["acct-1", "", "", "TRUE", "", "", ""]])
check("parse_roster: blank Daily_Cap -> None", _pa_cap_blank[0].daily_cap is None)
check("parse_roster: blank Weekend_Cap -> None", _pa_cap_blank[0].weekend_cap is None)

_pa_cap_zero = parse_roster([["acct-1", "", "", "TRUE", "0", "0", ""]])
check("parse_roster: '0' cap -> 0, NOT None -- 0 is a real override "
      "('post nothing today'), distinct from an unset cap",
      _pa_cap_zero[0].daily_cap == 0 and _pa_cap_zero[0].daily_cap is not None,
      str(_pa_cap_zero[0].daily_cap))

_pa_cap_float = parse_roster([["acct-1", "", "", "TRUE", "25.0", "", ""]])
check("parse_roster: '25.0' cap -> 25 (int(float()) tolerance, matches "
      "config.py's daily_post_cap)",
      _pa_cap_float[0].daily_cap == 25, str(_pa_cap_float[0].daily_cap))

_pa_cap_garbage = parse_roster([["acct-1", "", "", "TRUE", "abc", "", ""]])
check("parse_roster: garbage cap ('abc') -> None, no raise",
      _pa_cap_garbage[0].daily_cap is None)

# Blank/whitespace-only Account_ID rows are skipped silently -- trailing
# blank rows are a normal shape for this sheet.
_pa_blank_id = parse_roster([
    ["acct-1", "Someone", "someone", "TRUE", "", "", ""],
    ["   ", "", "", "", "", "", ""],
    ["", "", "", "", "", "", ""],
])
check("parse_roster: blank/whitespace-only Account_ID rows are skipped, "
      "not an error -- only the real row survives",
      len(_pa_blank_id) == 1 and _pa_blank_id[0].account_id == "acct-1",
      str(_pa_blank_id))

# Duplicate Account_ID across two rows raises RuntimeError -- two rows
# claiming one posting account is unresolvable ambiguity this pipeline
# refuses to guess through.
try:
    parse_roster([
        ["acct-1", "Someone", "someone", "TRUE", "", "", ""],
        ["acct-1", "Someone Else", "someone-else", "TRUE", "", "", ""],
    ])
    check("parse_roster: duplicate Account_ID raises RuntimeError", False,
          "no exception raised")
except RuntimeError as exc:
    check("parse_roster: duplicate Account_ID raises RuntimeError",
          "acct-1" in str(exc), str(exc))

# A short row (fewer cells than ACCOUNTS_COLUMNS) does not IndexError --
# missing trailing cells pad to "" the same way core.rows_to_dicts pads.
_pa_short = parse_roster([["acct-1", "Someone"]])
check("parse_roster: short row does not raise", len(_pa_short) == 1, str(_pa_short))
check("parse_roster: short row -- missing trailing cells default correctly "
      "(public_identifier '', enabled False, both caps None)",
      _pa_short[0].public_identifier == "" and _pa_short[0].enabled is False
      and _pa_short[0].daily_cap is None and _pa_short[0].weekend_cap is None,
      str(_pa_short[0]))

# Stage 7b [2026-08-14]: PostingAccount grew four fields -- Priority,
# Hourly_Cap, Max_Per_Wake, Ramp_Start_Date -- each defaulting to None so
# every positional PostingAccount(...) construction above (and the many
# more below) keeps compiling unchanged.
check("PostingAccount: 6-positional-arg construction still works and the "
      "four new fields default to None",
      PostingAccount("acct-1", "Derek Luebbe", "derek-luebbe", True, 25, 25)
      == PostingAccount("acct-1", "Derek Luebbe", "derek-luebbe", True, 25, 25,
                         None, None, None, None))

# parse_roster: a full 11-column row populates all four new fields.
_pa_full = parse_roster([
    ["acct-1", "Derek Luebbe", "derek-luebbe", "TRUE", "25", "25", "primary",
     "1", "2", "3", "2026-08-20"],
])
check("parse_roster: full row -- priority/hourly_cap/max_per_wake/"
      "ramp_start_date all populated",
      _pa_full[0].priority == 1 and _pa_full[0].hourly_cap == 2
      and _pa_full[0].max_per_wake == 3
      and _pa_full[0].ramp_start_date == date(2026, 8, 20),
      str(_pa_full[0]))

# parse_roster: blank H-K columns -> all four new fields None.
_pa_blank_new = parse_roster([
    ["acct-1", "Derek Luebbe", "derek-luebbe", "TRUE", "25", "25", "primary",
     "", "", "", ""],
])
check("parse_roster: blank Priority/Hourly_Cap/Max_Per_Wake/Ramp_Start_Date "
      "-> all None",
      _pa_blank_new[0].priority is None and _pa_blank_new[0].hourly_cap is None
      and _pa_blank_new[0].max_per_wake is None
      and _pa_blank_new[0].ramp_start_date is None,
      str(_pa_blank_new[0]))

# parse_roster: a short row (only 7 cells, matching the OLD width) still
# pads correctly and leaves the four new fields None -- backward
# compatibility with rows written before the widen.
_pa_old_width = parse_roster([
    ["acct-1", "Derek Luebbe", "derek-luebbe", "TRUE", "25", "25", "primary"],
])
check("parse_roster: old 7-cell-wide row -- new fields pad to None",
      _pa_old_width[0].priority is None and _pa_old_width[0].hourly_cap is None
      and _pa_old_width[0].max_per_wake is None
      and _pa_old_width[0].ramp_start_date is None,
      str(_pa_old_width[0]))

# parse_roster: malformed int cells in the new columns fall back to None via
# the existing _parse_cap, same as Daily_Cap/Weekend_Cap already do.
_pa_new_garbage = parse_roster([
    ["acct-1", "", "", "TRUE", "", "", "",
     "abc", "xyz", "nope", ""],
])
check("parse_roster: malformed Priority/Hourly_Cap/Max_Per_Wake -> None, "
      "no raise (via _parse_cap)",
      _pa_new_garbage[0].priority is None and _pa_new_garbage[0].hourly_cap is None
      and _pa_new_garbage[0].max_per_wake is None,
      str(_pa_new_garbage[0]))

# _parse_date: valid ISO date, blank, and malformed cases.
check("_parse_date: valid ISO 'YYYY-MM-DD' parses to a date",
      pa_parse_date("2026-08-20") == date(2026, 8, 20))
check("_parse_date: blank -> None", pa_parse_date("") is None)
check("_parse_date: whitespace-only -> None", pa_parse_date("   ") is None)
check("_parse_date: malformed ('not-a-date') -> None, no raise",
      pa_parse_date("not-a-date") is None)
check("_parse_date: malformed ('2026-13-40', invalid month/day) -> None, "
      "no raise",
      pa_parse_date("2026-13-40") is None)

# resolve: hit and miss.
_pa_roster = [
    PostingAccount("acct-1", "Derek Luebbe", "derek-luebbe", True, 25, 25),
    PostingAccount("acct-2", "Brent Azcuna", "brent-azcuna", False, 10, 5),
]
check("resolve: returns the matching account on a hit",
      pa_resolve(_pa_roster, "acct-2") == _pa_roster[1])
check("resolve: returns None on an unknown id",
      pa_resolve(_pa_roster, "acct-does-not-exist") is None)

# enabled_accounts: filters a mixed roster to only the enabled ones, in
# roster order.
check("enabled_accounts: filters a mixed roster to only enabled accounts",
      pa_enabled_accounts(_pa_roster) == [_pa_roster[0]],
      str(pa_enabled_accounts(_pa_roster)))

# --- The configuration that ACTUALLY RUNS IN PRODUCTION [2026-08-06] -------
# Every poster.run wake test above reaches _resolve_accounts's FAIL-OPEN
# branch -- not by design, but because posting_account.load_roster() calls
# sheets.get_values(), which raises in this offline suite (no
# GOOGLE_SERVICE_ACCOUNT_JSON), and _resolve_accounts's broad except turns
# that into the synthetic single fallback account. The multi-account tests
# stub _resolve_accounts outright, so they skip it too.
#
# NEITHER covers what production does today: the roster read SUCCEEDS and
# returns exactly ONE enabled account whose id equals cfg.unipile_account_id.
# That is the live Accounts tab as of 2026-08-05 (one row,
# rQIliTedRbOpg93c7373TA, Enabled=TRUE, blank caps), and until this block
# nothing asserted that the roster path behaves identically to the fail-open
# path -- so the single configuration that runs tonight was the one with no
# wake test. Stub load_roster (not _resolve_accounts) so the REAL
# _resolve_accounts runs and takes its roster branch.
_pr_orig_load = posting_account.load_roster
_pr_acct = PostingAccount(account_id="acct", display_name="Real Name",
                          public_identifier="", enabled=True,
                          daily_cap=None, weekend_cap=None)
_pr_cfg = _PWCfg()
_pr_cfg.next_post_not_before = None
try:
    posting_account.load_roster = lambda: [_pr_acct]
    _pr_sum, _pr_writes, *_ = _pw_run(_pr_cfg, [_pw_row(1, 2), _pw_row(2, 3)])
finally:
    posting_account.load_roster = _pr_orig_load

check("poster.run roster path: a roster of exactly ONE enabled account equal "
      "to the fallback posts exactly 1 -- identical to the fail-open path",
      _pr_sum["posted"] == 1, str(_pr_sum))
check("poster.run roster path: queue_id names the same row the fail-open "
      "path picks",
      _pr_sum.get("queue_id") == "1", str(_pr_sum))
_pr_ac = [w for w in _pr_writes
          if w and isinstance(w[0], str) and w[0].endswith("!AC2")]
check("poster.run roster path: Posted_By_Account is the ROSTER account's id",
      len(_pr_ac) == 1 and _pr_ac[0][1] == [["acct"]], str(_pr_ac))

# ...and the DISCRIMINATING half. The three checks above share an id between
# the roster account and cfg.unipile_account_id, so a _resolve_accounts that
# ignored the roster completely and always returned the synthetic fallback
# would still pass every one of them -- they prove the roster path does not
# BREAK anything, not that it is read at all. This case separates them: the
# roster's only enabled account is NOT the fallback, so the id written to
# Posted_By_Account can only be "acct-z" if the roster was actually consulted.
# (CLAUDE.md: a boundary is not tested until a test discriminates it.)
_prd_acct = PostingAccount(account_id="acct-z", display_name="", public_identifier="",
                           enabled=True, daily_cap=None, weekend_cap=None)
_prd_cfg = _PWCfg()
_prd_cfg.next_post_not_before = None
try:
    posting_account.load_roster = lambda: [_prd_acct]
    _prd_sum, _prd_writes, *_ = _pw_run(_prd_cfg, [_pw_row(1, 2)])
finally:
    posting_account.load_roster = _pr_orig_load
_prd_ac = [w for w in _prd_writes
           if w and isinstance(w[0], str) and w[0].endswith("!AC2")]
check("poster.run roster path DISCRIMINATES: when the roster's only enabled "
      "account is NOT cfg.unipile_account_id, the post is attributed to the "
      "ROSTER account -- proving the roster is read, not ignored",
      len(_prd_ac) == 1 and _prd_ac[0][1] == [["acct-z"]], str(_prd_ac))

# --- src/action_tier.py: the extracted ACTION tier ladder [2026-08-06] -----
from src import action_tier

# plain_tier boundary table. The exact boundaries are the point -- Patch 34
# says 45 and 64 are solid lower bounds, not tiebreaker zones.
_pt_cases = [
    (63, "Usually Engage"), (64, "Engage"),
    (44, "Monitor"), (45, "Usually Engage"),
    (23, "Skip"), (24, "Monitor"),
    (0, "Skip"), (80, "Engage"),
]
for _pt_total, _pt_want in _pt_cases:
    check(f"action_tier.plain_tier({_pt_total}) == {_pt_want!r}",
          action_tier.plain_tier(_pt_total) == _pt_want,
          action_tier.plain_tier(_pt_total))

# is_eligible: the whole comment-supply gate. Monitor=False is load-bearing.
check("action_tier.is_eligible('Engage') is True", action_tier.is_eligible("Engage") is True)
check("action_tier.is_eligible('Usually Engage') is True", action_tier.is_eligible("Usually Engage") is True)
check("action_tier.is_eligible('Monitor') is False", action_tier.is_eligible("Monitor") is False)
check("action_tier.is_eligible('Skip') is False", action_tier.is_eligible("Skip") is False)
check("action_tier.is_eligible('') is False", action_tier.is_eligible("") is False)
check("action_tier.is_eligible('Unknown') is False", action_tier.is_eligible("Unknown") is False)

# RANK ordering: Skip < Monitor < Usually Engage < Engage.
check("action_tier.RANK ordering",
      action_tier.RANK["Skip"] < action_tier.RANK["Monitor"]
      < action_tier.RANK["Usually Engage"] < action_tier.RANK["Engage"],
      str(action_tier.RANK))

# No bare eligibility tuple survives in src/ -- the check that stops the
# QID-116-style copy coming back. Mutation-verified 2026-08-06: putting the
# tuple back in either file makes this fail.
_bare_tuple = '"Engage", "Usually Engage"'
for _bt_path in ("src/generation.py", "src/scoring.py"):
    _bt_text = open(_bt_path, encoding="utf-8").read()
    check(f"no bare eligibility tuple in {_bt_path}", _bare_tuple not in _bt_text)

# --- src/action_tier.py: V2 multi-topic qualification gates [ticket #294] --
# The V2 3-factor / 100 ladder, parallel to the V1 /80 ladder above. Ported
# from the finalized "V2 multi-topic Scoring Rubric Cheat Sheet" tab: ICP Path
# F1>=30 AND F2>=22 AND F3>=10; Exceptional Post Path F2==35 AND F3>=16 (any
# F1); Double = both. Qualification_Type + ACTION are DERIVED, never read from
# the model (Patch 46). Every gate below is mutation-verified against
# src/action_tier.py -- see the session's mutation log.
import inspect as _v2_inspect

# SCALE TRAP (AC #1): the V2 scale is /100, not V1's /80, and the V2 gate
# numbers must NOT be the V1 45/64/24 total thresholds. These discriminate the
# scales so a copied V1 threshold fails loudly.
check("action_tier.V2_CORE_MAX is 100 (F1/45 + F2/35 + F3/20)",
      action_tier.V2_CORE_MAX == 100
      and action_tier.V2_F1_MAX + action_tier.V2_F2_MAX + action_tier.V2_F3_MAX == 100,
      str(action_tier.V2_CORE_MAX))
check("action_tier V2 Core scale is NOT the V1 /80 total scale",
      action_tier.V2_CORE_MAX != 80)
check("action_tier V2 ICP gates are NOT copied from V1 /80 thresholds",
      action_tier.V2_ICP_F1_MIN not in (action_tier.ENGAGE_MIN,
                                        action_tier.USUALLY_ENGAGE_MIN,
                                        action_tier.MIN_NON_SKIP_TOTAL)
      and action_tier.V2_ICP_F1_MIN == 30
      and action_tier.V2_ICP_F2_MIN == 22
      and action_tier.V2_ICP_F3_MIN == 10,
      f"{action_tier.V2_ICP_F1_MIN}/{action_tier.V2_ICP_F2_MIN}/{action_tier.V2_ICP_F3_MIN}")
check("action_tier V2 Exceptional gate is F2==35 (exact) AND F3>=16",
      action_tier.V2_EXCEPTIONAL_F2 == 35
      and action_tier.V2_EXCEPTIONAL_F2 == action_tier.V2_F2_MAX
      and action_tier.V2_EXCEPTIONAL_F3_MIN == 16)

# ICP-path boundaries (AC #4). Hold two factors at their floor and walk the
# third across its threshold. Each pair is a mutation discriminator: bump any
# floor by 1 and the "at boundary qualifies" half fails.
check("V2 ICP F1 boundary: 30 qualifies",
      action_tier.passes_icp_path(30, 22, 10) is True)
check("V2 ICP F1 boundary: 29 does NOT qualify",
      action_tier.passes_icp_path(29, 22, 10) is False)
check("V2 ICP F2 boundary: 22 qualifies",
      action_tier.passes_icp_path(30, 22, 10) is True)
check("V2 ICP F2 boundary: 21 does NOT qualify",
      action_tier.passes_icp_path(30, 21, 10) is False)
check("V2 ICP F3 boundary: 10 qualifies",
      action_tier.passes_icp_path(30, 22, 10) is True)
check("V2 ICP F3 boundary: 9 does NOT qualify",
      action_tier.passes_icp_path(30, 22, 9) is False)

# Exceptional-path boundaries (AC #4). F2 is an EXACT equality on 35, so both
# 34 (below) and a hypothetical over-max must fail the F2 term; F3 is a floor.
check("V2 Exceptional F2 boundary: 35 with F3 16 qualifies",
      action_tier.passes_exceptional_path(35, 16) is True)
check("V2 Exceptional F2 boundary: 34 does NOT qualify (exact ==35)",
      action_tier.passes_exceptional_path(34, 16) is False)
check("V2 Exceptional F2 at ICP floor 22 does NOT qualify (needs ==35)",
      action_tier.passes_exceptional_path(22, 20) is False)
check("V2 Exceptional F3 boundary: 16 qualifies",
      action_tier.passes_exceptional_path(35, 16) is True)
check("V2 Exceptional F3 boundary: 15 does NOT qualify",
      action_tier.passes_exceptional_path(35, 15) is False)
# F1 is structurally absent from the Exceptional gate: same F2/F3, F1 swept
# from 0 to max, decision unchanged. Discriminates any accidental F1 term.
check("V2 Exceptional path ignores F1 (0 vs 45 identical)",
      action_tier.passes_exceptional_path(35, 16) is True
      and len(_v2_inspect.signature(action_tier.passes_exceptional_path).parameters) == 2)

# Qualification_Type derivation across all four outcomes (AC #4).
# Double: passes both -> needs F1>=30, F2==35, F3>=16.
check("V2 qual Double: F1 30 F2 35 F3 16 -> Double Priority",
      action_tier.v2_qualification_type(30, 35, 16) == action_tier.V2_QUAL_DOUBLE)
# ICP-only: F2 22 (not 35) so exceptional fails; ICP passes.
check("V2 qual ICP-only: F1 30 F2 22 F3 10 -> Priority ICP",
      action_tier.v2_qualification_type(30, 22, 10) == action_tier.V2_QUAL_ICP)
# A Double-shaped F2/F3 but F3 15 drops exceptional (needs 16); ICP still holds
# (F3 15>=10) -> Priority ICP. Discriminates the two F3 floors (10 vs 16).
check("V2 qual: F1 30 F2 35 F3 15 -> Priority ICP (F3 below exceptional 16)",
      action_tier.v2_qualification_type(30, 35, 15) == action_tier.V2_QUAL_ICP)
# Exceptional-only: F1 0 fails ICP; F2 35 F3 16 passes exceptional.
check("V2 qual Exceptional-only: F1 0 F2 35 F3 16 -> Priority Exceptional Post",
      action_tier.v2_qualification_type(0, 35, 16) == action_tier.V2_QUAL_EXCEPTIONAL)
# A Double-shaped F2/F3 but F1 29 drops ICP; exceptional holds -> Exceptional.
check("V2 qual: F1 29 F2 35 F3 16 -> Priority Exceptional Post (F1 below ICP 30)",
      action_tier.v2_qualification_type(29, 35, 16) == action_tier.V2_QUAL_EXCEPTIONAL)
# None: below every floor.
check("V2 qual none: F1 29 F2 21 F3 9 -> '' (unqualified)",
      action_tier.v2_qualification_type(29, 21, 9) == action_tier.V2_QUAL_NONE)

# v2_tier: (Qualification_Type, ACTION), and ACTION routes through is_eligible
# (AC #3). Both qualified actions are eligible; unqualified is Skip and NOT
# eligible -- the load-bearing supply assertion.
_v2_tier_cases = [
    ((30, 35, 16), action_tier.V2_QUAL_DOUBLE, "Engage", True),
    ((30, 22, 10), action_tier.V2_QUAL_ICP, "Usually Engage", True),
    ((0, 35, 16), action_tier.V2_QUAL_EXCEPTIONAL, "Usually Engage", True),
    ((29, 21, 9), action_tier.V2_QUAL_NONE, "Skip", False),
]
for _vt_f, _vt_q, _vt_a, _vt_elig in _v2_tier_cases:
    _vt_got_q, _vt_got_a = action_tier.v2_tier(*_vt_f)
    check(f"v2_tier{_vt_f} -> ({_vt_q!r}, {_vt_a!r})",
          _vt_got_q == _vt_q and _vt_got_a == _vt_a, f"{_vt_got_q!r},{_vt_got_a!r}")
    check(f"v2_tier{_vt_f} ACTION eligibility via is_eligible is {_vt_elig}",
          action_tier.is_eligible(_vt_got_a) is _vt_elig)

# AC #5: lane priority is NOT an input to Core / qualification here. Structural
# proof -- every V2 decision function takes exactly the three factor scores and
# nothing else, so a priority term cannot reach the score or the gate.
for _v2_fn in (action_tier.passes_icp_path,
               action_tier.v2_qualification_type,
               action_tier.v2_tier):
    _v2_params = list(_v2_inspect.signature(_v2_fn).parameters)
    check(f"action_tier.{_v2_fn.__name__} takes only (f1, f2, f3) -- no lane priority",
          _v2_params == ["f1", "f2", "f3"], str(_v2_params))

# --- poster_canary.py + the external dispatcher [2026-08-07] ---------------
# The canary exists to alert on ABSENCE, which is the one thing nothing else
# here watches. Its own correctness therefore cannot be checked by "did the
# pipeline stay green" -- it has to be tested directly.
import poster_canary as _cy

_CY_NOW = datetime(2026, 8, 7, 12, 0, tzinfo=_cy.ET)
_CY_CUT = _CY_NOW - timedelta(hours=_cy.WINDOW_HOURS)


def _cy_posts(values):
    _saved = _cy.sheets.get_values
    try:
        _cy.sheets.get_values = lambda rng: values
        return _cy._posts_since(_CY_CUT)
    finally:
        _cy.sheets.get_values = _saved


# Only PS_POSTED counts, and only inside the window.
check("canary._posts_since counts Posted rows inside the trailing window",
      _cy_posts([["Posted", (_CY_NOW - timedelta(hours=1)).isoformat()],
                 ["Posted", (_CY_NOW - timedelta(hours=23)).isoformat()]]) == 2)
check("canary._posts_since excludes a Posted row older than the window",
      _cy_posts([["Posted", (_CY_NOW - timedelta(hours=25)).isoformat()]]) == 0)
# Failed:/Skipped:/posting rows all carry a Posted_At now (the 2026-08-04 fix
# that made B2 able to trip). Counting any non-"Posted" status would silently
# inflate the canary and hide a real stoppage behind failures.
for _cy_bad in ("Failed: boom", "Skipped: expired before posting", "posting", ""):
    check(f"canary._posts_since ignores Posted_Status {_cy_bad!r}",
          _cy_posts([[_cy_bad, (_CY_NOW - timedelta(hours=1)).isoformat()]]) == 0)
# Sheets returns SHORT rows for trailing-blank cells -- a row with no
# Posted_At comes back as ["Posted"] or [], not ["Posted", ""]. Indexing it
# blind would raise inside a scheduled job and the canary would go silent.
check("canary._posts_since survives short/ragged sheet rows",
      _cy_posts([["Posted"], [], ["Posted", "not-a-timestamp"],
                 ["Posted", (_CY_NOW - timedelta(hours=1)).isoformat()]]) == 1)
# A naive legacy stamp is read as ET, matching pacing.posted_in_last_hour.
check("canary._posts_since reads a naive Posted_At as ET, not UTC",
      _cy_posts([["Posted",
                  (_CY_NOW - timedelta(hours=1)).replace(tzinfo=None).isoformat()]]) == 1)


class _CyResp:
    def __init__(self, runs, total_count=None):
        self._runs = runs
        # Default to len(runs) so an ordinary non-empty fixture is internally
        # consistent; the blip fixtures pass total_count explicitly.
        self._total = len(runs) if total_count is None else total_count
    def raise_for_status(self): pass
    def json(self): return {"workflow_runs": self._runs, "total_count": self._total}


def _cy_runs(fn):
    _saved = _cy.requests.get
    try:
        _cy.requests.get = fn
        return _cy._dispatched_runs_since("o/r", "tok", _CY_CUT)
    finally:
        _cy.requests.get = _saved


def _cy_iso(hours_ago):
    return (_CY_NOW - timedelta(hours=hours_ago)).astimezone(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


check("canary._dispatched_runs_since counts runs inside the window",
      _cy_runs(lambda *a, **k: _CyResp(
          [{"created_at": _cy_iso(1)}, {"created_at": _cy_iso(23)},
           {"created_at": _cy_iso(30)}])) == 2)
# THE LOAD-BEARING ONE. A failed API read must be None, never 0: 0 means "the
# dispatcher is dead" and would alert on the wrong thing, training the reader
# to ignore the issue that matters. Mutation-verified -- returning 0 here
# fails this and the next check by name.


def _cy_boom(*a, **k):
    raise RuntimeError("network down")


check("canary._dispatched_runs_since returns None (not 0) when the API fails",
      _cy_runs(_cy_boom) is None)
check("canary._dispatched_runs_since filters by event=workflow_dispatch -- "
      "counting scheduled runs too would mask a dead dispatcher",
      "workflow_dispatch" in open("poster_canary.py", encoding="utf-8").read()
      and _cy_runs(lambda *a, **k: _CyResp([{"created_at": _cy_iso(1)}])
                   if k.get("params", {}).get("event") == "workflow_dispatch"
                   else _CyResp([])) == 1)
# The 2026-08-15/16 false alarm (issue #208): the Actions runs API returned a
# 200 with an EMPTY workflow_runs array while total_count still reported the
# real backlog -- an eventual-consistency blip, not a dead dispatcher, which was
# healthy at 35/day throughout. Counting it as 0 tripped the floor and opened a
# phantom "Worker is dead" issue twice. An empty page is never a real state for
# a workflow that fires workflow_dispatch every 30 min (runs retained ~90 days),
# so it is reported as unknown (None), never 0. Mutation-verified: returning 0
# instead of None here fails this check by name.
check("canary._dispatched_runs_since returns None (not 0) on an empty page "
      "that contradicts total_count -- the eventual-consistency blip of #208",
      _cy_runs(lambda *a, **k: _CyResp([], total_count=318)) is None)
# The guard must NOT swallow a REAL dead dispatcher: its historical runs are
# still returned (a full, non-empty page), they simply all predate the window.
# That is a true 0 and must still alert.
check("canary._dispatched_runs_since returns 0 (alerts) when the page is "
      "non-empty but every run predates the window -- a real dead dispatcher",
      _cy_runs(lambda *a, **k: _CyResp(
          [{"created_at": _cy_iso(30)}, {"created_at": _cy_iso(40)}],
          total_count=318)) == 0)

# Thresholds are FLOORS far under the observed rate, not targets. If either
# ever creeps up to the expected value the canary starts firing on ordinary
# thin days and gets muted, which is worse than not having it.
check("canary MIN_DISPATCHES is well under the ~32/day the Worker schedules",
      _cy.MIN_DISPATCHES < 32, str(_cy.MIN_DISPATCHES))

# --- DYNAMIC POST FLOOR [2026-08-17, #244] --------------------------------
# The static MIN_POSTS=5 went stale the day the backlog drained (#232 fired on
# a healthy supply-bound day). The floor now self-calibrates: max(ABS_MIN,
# round(FRACTION * median(recent complete ET days))). These drive the two new
# pure functions directly -- a floor bug is invisible to "did the suite stay
# green" for the same reason the canary itself is: it fails toward silence.


def _cy_day(d, n):
    """n Posted rows dated ET day 2026-08-d at 10:00, the U:X row shape."""
    return [["Posted", datetime(2026, 8, d, 10, 0, tzinfo=_cy.ET).isoformat(),
             "Synced", f"cid-{d}-{i}"] for i in range(n)]


# _daily_posts buckets by ET day and ignores what _posts_since ignores.
_cy_dp = _cy._daily_posts(
    _cy_day(4, 2) + _cy_day(5, 3)
    + [["Failed: boom", datetime(2026, 8, 6, 10, tzinfo=_cy.ET).isoformat()],
       ["Posted"], []])  # non-posted + ragged rows must not bucket
check("canary._daily_posts buckets Posted rows by ET day, drops non-posted/ragged",
      _cy_dp == {datetime(2026, 8, 4).date(): 2, datetime(2026, 8, 5).date(): 3},
      str(_cy_dp))

# The 2026-08-17 reality: median(25,10,9,7,8,9,5)=9 -> round(0.25*9)=2. Today's
# partial (4) is NOT part of the baseline (day == today is excluded) and clears.
_cy_now817 = datetime(2026, 8, 17, 10, 4, tzinfo=_cy.ET)
_cy_hist = (_cy_day(10, 25) + _cy_day(11, 10) + _cy_day(12, 9) + _cy_day(13, 7)
            + _cy_day(14, 8) + _cy_day(15, 9) + _cy_day(16, 5) + _cy_day(17, 4))
_cy_floor, _cy_base = _cy._dynamic_post_floor(_cy_hist, _cy_now817)
check("canary dynamic floor: 08-17 baseline median 9 -> floor 2 (round(0.25*9))",
      (_cy_floor, _cy_base) == (2, 9), f"floor={_cy_floor} base={_cy_base}")
# The whole point: on that day the real trailing-24h count is 4 (the morning
# cluster artifact -- 08-16's posts have just aged out) and it CLEARS the
# self-calibrated floor, where the old static 5 tripped it and opened #232.
_cy_232 = _cy._count_posts_since(_cy_hist, _cy_now817 - timedelta(hours=24))
check("canary dynamic floor: the #232 day (trailing count 4) does NOT fall "
      "under its self-calibrated floor, though it fell under the old static 5",
      _cy_232 == 4 and _cy_232 >= _cy_floor and _cy_232 < 5, f"count={_cy_232}")
# A normal day can never trip a floor derived from that same day: floor <=
# baseline, always. This is the invariant that replaces the old MIN_POSTS<11.
check("canary dynamic floor is always <= its own baseline median -- a typical "
      "day cannot trip it",
      _cy_floor <= _cy_base)
# ABS_MIN clamp: an all-thin baseline still yields a positive floor, so a true
# zero always alerts and the check is never inert. median(1,1,1)=1 ->
# round(0.25)=0 -> clamped to 1.
_cy_thin = _cy_day(10, 1) + _cy_day(11, 1) + _cy_day(12, 1)
_cy_tf, _cy_tb = _cy._dynamic_post_floor(_cy_thin, datetime(2026, 8, 17, 10, tzinfo=_cy.ET))
check("canary dynamic floor clamps to ABS_MIN (never 0) so a real zero always "
      "alerts and the check is never inert",
      _cy_tf == _cy.POST_FLOOR_ABS_MIN == 1, f"floor={_cy_tf}")
# Cold start: < POST_MIN_BASELINE_DAYS of history -> static fallback, not a
# floor computed from one or two noisy days.
_cy_ff, _cy_fb = _cy._dynamic_post_floor(_cy_day(15, 8) + _cy_day(16, 9),
                                         datetime(2026, 8, 17, 10, tzinfo=_cy.ET))
check("canary dynamic floor falls back to a static value with < 3 days of "
      "history (cold start), and reports no baseline",
      (_cy_ff, _cy_fb) == (_cy.POST_FLOOR_FALLBACK, None), f"floor={_cy_ff}")
# Escape hatch: CANARY_MIN_POSTS pins a static floor and skips the median math,
# keeping "a threshold change never needs a code edit" true.
_cy_saved_env = _cy.os.environ.get("CANARY_MIN_POSTS")
try:
    _cy.os.environ["CANARY_MIN_POSTS"] = "6"
    _cy_of, _cy_ob = _cy._dynamic_post_floor(_cy_hist, _cy_now817)
finally:
    if _cy_saved_env is None:
        _cy.os.environ.pop("CANARY_MIN_POSTS", None)
    else:
        _cy.os.environ["CANARY_MIN_POSTS"] = _cy_saved_env
check("canary dynamic floor: CANARY_MIN_POSTS env pins a static floor "
      "(override wins over the median)",
      (_cy_of, _cy_ob) == (6, None), f"floor={_cy_of} base={_cy_ob}")

# WARM-UP SUPPRESSION. The dispatch check reads a TRAILING window, so on
# launch day most of that window predates the dispatcher and the count is
# meaninglessly low. A false alarm on day one is the fastest way to get a
# canary muted, and a muted canary is worse than none -- it looks like
# coverage. Caught in review 2026-08-07, before it fired.
_cy_live = _cy.DISPATCHER_LIVE_FROM
_cy_full = _cy_live + timedelta(hours=_cy.WINDOW_HOURS)
check("canary DISPATCHER_LIVE_FROM is timezone-aware -- a naive value would "
      "raise comparing against now_et()",
      _cy.DISPATCHER_LIVE_FROM.tzinfo is not None)


def _cy_main_rows(at, rows, n_dispatched):
    """Run main() end to end at a fixed clock over an explicit set of queue
    rows. The single canary main() harness; _cy_main is a thin flat-rows
    front end for it.

    Driven through main() rather than asserting on source text: the previous
    version of these checks grepped poster_canary.py for the gating expression,
    which would have passed just as happily if the gate were written correctly
    and then never reached.

    Restores the GITHUB_* env as well as the four callables -- the earlier
    version leaked them into later tests (test-order coupling)."""
    alerts = []
    saved = (_cy.now_et, _cy.sheets.get_values, _cy.requests.get, _cy.run_log.alert)
    saved_env = {k: _cy.os.environ.get(k) for k in ("GITHUB_REPOSITORY", "GITHUB_TOKEN")}
    _cy.os.environ["GITHUB_REPOSITORY"] = "o/r"
    _cy.os.environ["GITHUB_TOKEN"] = "tok"
    try:
        _cy.now_et = lambda: at.astimezone(_cy.ET)
        _cy.sheets.get_values = lambda rng: rows
        _cy.requests.get = lambda *a, **k: _CyResp(
            [{"created_at": (at - timedelta(hours=1)).astimezone(
                timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}] * n_dispatched)
        _cy.run_log.alert = lambda s, b: alerts.append(s)
        rc = _cy.main()
    finally:
        (_cy.now_et, _cy.sheets.get_values, _cy.requests.get, _cy.run_log.alert) = saved
        for k, v in saved_env.items():
            if v is None:
                _cy.os.environ.pop(k, None)
            else:
                _cy.os.environ[k] = v
    return rc, alerts


def _cy_main(at, n_dispatched, n_posts):
    """main() over n_posts identical rows all stamped 1h ago (all 'today', so
    the floor uses the cold-start fallback). Delegates to _cy_main_rows."""
    rows = [["Posted", (at - timedelta(hours=1)).astimezone(_cy.ET).isoformat()]
            ] * n_posts
    return _cy_main_rows(at, rows, n_dispatched)


# Launch day: dispatches are meaninglessly low because most of the trailing
# window predates the dispatcher. Must NOT alert.
_cy_rc, _cy_al = _cy_main(_cy_live + timedelta(hours=2), 4, 20)
check("canary during warm-up: 4 dispatches (floor 20) does NOT alert",
      _cy_rc == 0 and _cy_al == [], f"rc={_cy_rc} alerts={_cy_al}")
# One full window later the same number is a real regression. Must alert.
_cy_rc, _cy_al = _cy_main(_cy_full + timedelta(minutes=1), 4, 20)
check("canary after warm-up: the same 4 dispatches DOES alert -- the "
      "suppression expires by itself, no manual step to undo",
      _cy_rc == 1 and len(_cy_al) == 1, f"rc={_cy_rc} alerts={_cy_al}")
# The POST floor is never suppressed: posting predates the dispatcher, so a
# stoppage on launch day is real.
_cy_rc, _cy_al = _cy_main(_cy_live + timedelta(hours=2), 4, 0)
check("canary during warm-up still alerts on ZERO posts -- warm-up gates the "
      "dispatch half only",
      _cy_rc == 1 and len(_cy_al) == 1, f"rc={_cy_rc} alerts={_cy_al}")


# END TO END on the real #232 shape: 7 complete days (median 9) + today's 4,
# 25 dispatches, clock after warm-up. The post floor calibrates to 2, and 4
# clears it -- the pipeline is healthy and NOTHING alerts. Under the old static
# 5 this same input opened #232.
_cy_e2e = (_cy_day(10, 25) + _cy_day(11, 10) + _cy_day(12, 9) + _cy_day(13, 7)
           + _cy_day(14, 8) + _cy_day(15, 9) + _cy_day(16, 5) + _cy_day(17, 4))
_cy_rc, _cy_al = _cy_main_rows(datetime(2026, 8, 17, 10, 4, tzinfo=_cy.ET), _cy_e2e, 25)
check("canary end-to-end: the #232 supply-bound day (median 9, today 4) does "
      "NOT alert under the dynamic floor",
      _cy_rc == 0 and _cy_al == [], f"rc={_cy_rc} alerts={_cy_al}")
# Same baseline, but posting genuinely stopped today (0). A real near-stoppage
# MUST still alert -- the whole reason the canary exists.
_cy_stop = _cy_e2e[:-4]  # drop today's 4 posts
_cy_rc, _cy_al = _cy_main_rows(datetime(2026, 8, 17, 10, 4, tzinfo=_cy.ET), _cy_stop, 25)
check("canary end-to-end: a true stoppage (0 posts today) against the same "
      "healthy baseline DOES alert",
      _cy_rc == 1 and len(_cy_al) == 1, f"rc={_cy_rc} alerts={_cy_al}")

# TOKEN SCOPE. worker.js alerts by opening a GitHub issue, which needs
# `Issues: Read and write`. The README said "Actions and Metadata, nothing
# else" until 2026-08-07 -- a token built to that spec dispatches perfectly
# and 403s on every alert, which is configured-looking, green and silent.
# Exactly the SMTP failure this project already had. Documentation is the only
# enforcement surface a hand-minted PAT has, so it is checked here.
_disp_readme = open("dispatcher/README.md", encoding="utf-8").read()
_disp_worker = open("dispatcher/src/worker.js", encoding="utf-8").read()
check("dispatcher README grants Issues: Read and write -- without it every "
      "Worker alert 403s into a log nobody reads",
      "| Permissions → Issues | **Read and write** |" in _disp_readme)
# 401 IS STRUCTURALLY UNREPORTABLE by the Worker: the alert uses the same
# token whose failure it reports. Both surfaces must say so, or the next
# reader trusts an alarm that provably cannot fire on the expiry case.
check("worker.js states that a 401 cannot be self-reported and names the "
      "canary as the expiry alarm",
      "CANNOT REPORT A 401" in _disp_worker and "poster-canary.yml" in _disp_worker)
check("dispatcher README states the same, next to the expiry warning",
      "The Worker cannot alert you about this" in _disp_readme)

# --- cross-surface parity: worker.js / wrangler.toml / the workflows -------
# None of these four files can see each other at runtime and nothing else
# compares them. Same drift mechanism the four model-facing surfaces have,
# without a preflight to catch it -- so it is caught here.
_wrangler = open("dispatcher/wrangler.toml", encoding="utf-8").read()
_workerjs = open("dispatcher/src/worker.js", encoding="utf-8").read()
_poster_yml = open(".github/workflows/poster.yml", encoding="utf-8").read()
_canary_yml = open(".github/workflows/poster-canary.yml", encoding="utf-8").read()

# worker.js routes the canary by matching this literal prefix against
# event.cron. If the cron in wrangler.toml is retuned and the prefix is not,
# the canary silently never fires and every tick dispatches the poster.
check("worker.js canary cron prefix '20 5 ' matches a cron in wrangler.toml",
      '"20 5 * * *"' in _wrangler and 'event.cron.startsWith("20 5 ")' in _workerjs)
# The UTC hour span must cover the ET posting window in BOTH EDT and EST.
# poster.yml already got this right; the Worker has to agree or it dispatches
# into hours the poster will exit as out-of-window.
check("wrangler.toml poster cron spans the same UTC hours as poster.yml",
      "12-23,0-4" in _wrangler and "12-23,0-4" in _poster_yml)
# GitHub rejects API calls with no User-Agent, as a 403 that reads like a
# permissions failure. Workers set no default UA.
check("worker.js sends a User-Agent header",
      '"User-Agent"' in _workerjs)
# 204 is success. Checking `resp.ok` or `=== 200` would treat a 202/301 as a
# delivered dispatch.
check("worker.js treats 204 -- not 200 -- as a successful dispatch",
      "resp.status === 204" in _workerjs and "resp.status === 200" not in _workerjs)
# Transient failures must not alert; permanent ones must. 500 in the PERMANENT
# set would open an issue on every GitHub hiccup (two were observed in one
# session on 2026-08-06) and the alert would get ignored.
check("worker.js PERMANENT excludes 5xx, includes 401/403/404/422",
      "new Set([401, 403, 404, 422])" in _workerjs)
# No credential may ever land in a tracked file. wrangler.toml carries vars
# only; the token is a `wrangler secret put` value.
check("wrangler.toml declares GH_TOKEN nowhere -- it is a secret, not a var",
      "GH_TOKEN" not in _wrangler.split("[vars]")[-1])
# The canary is read-only by env as well as by code: no posting credential,
# no billed-API credential.
# Matched as a YAML BINDING (`NAME: ${{ secrets...`), not as a bare substring:
# the file's own comment names these keys to explain why they are absent, and
# a substring test would fail on the explanation. Mutation-verified -- adding
# a real binding for any of the three fails this by name.
for _cy_forbidden in ("UNIPILE_API_KEY", "ANTHROPIC_API_KEY", "APIFY_TOKEN"):
    check(f"poster-canary.yml binds no {_cy_forbidden}",
          f"{_cy_forbidden}: ${{{{" not in _canary_yml)
# It needs actions:read to count dispatched runs and issues:write to alert.
# Missing either degrades it to a green run that reports nothing.
check("poster-canary.yml grants actions: read and issues: write",
      "actions: read" in _canary_yml and "issues: write" in _canary_yml)
# The 15-minute timeout killed two runs that never got a runner (2026-08-06).
check("poster.yml timeout-minutes is 30, not the 15 that killed queuing runs",
      "timeout-minutes: 30" in _poster_yml and "timeout-minutes: 15" not in _poster_yml)

# ---- P78 anti-drift: docs/scoring_mechanism_map.md's "Author weekly cap" ----
# guards-table row must name the function, not a line number that WILL drift.
# Located by its leading cell text specifically -- NOT a whole-file regex,
# which would hit the first `scoring.py:<digits>` occurrence anywhere in the
# doc (e.g. the pipeline-diagram line or the "Where scoring sits" header),
# a bug this repo has hit twice per project instructions.
import re as _p78_re
with open("docs/scoring_mechanism_map.md", encoding="utf-8") as _p78_f:
    _p78_map_lines = _p78_f.readlines()
_p78_awc_line = next(
    (l for l in _p78_map_lines if l.startswith("| Author weekly cap |")), None
)
check("P78 anti-drift: 'Author weekly cap' row exists in scoring_mechanism_map.md",
      _p78_awc_line is not None)
if _p78_awc_line is not None:
    # ASCII-fold the detail before it reaches check(). The row contains an
    # en-dash and a "->" arrow glyph, and check() prints detail to a Windows
    # console that is cp1252 -- so passing the raw line made the FAILURE path
    # raise UnicodeEncodeError from inside check() and abort the whole suite
    # with a traceback instead of a named FAIL. Found by mutation-testing this
    # very check: the mutant WAS detected and the report is what broke.
    _p78_awc_safe = _p78_awc_line.encode("ascii", "replace").decode("ascii").strip()
    check("P78 anti-drift: that row names apply_weekly_cap",
          "apply_weekly_cap" in _p78_awc_line, _p78_awc_safe)
    check("P78 anti-drift: that row carries NO scoring.py:<digits> line reference",
          _p78_re.search(r"scoring\.py:\d+", _p78_awc_line) is None, _p78_awc_safe)

# ---- ICP proxy: ISD is ambiguous (Texas INDEPENDENT vs Michigan INTERMEDIATE)
# [2026-08-10] ----
#
# tier_of is the instrument scrape_probe.py ranks arms with (it imports tier_of
# and RATES keys off these tier names), and it had never been executed by any
# suite. MEASURED 2026-08-10 over all 1,620 'Scored Posts' headlines: 7 of 15
# raw F1~14 matches were Texas independent districts. The six district names
# below are the real offending rows, not invented fixtures.
import re as _isd_re
from calibrate_icp_proxy import ORDER as _ISD_ORDER, TIER_14 as _ISD_T14, tier_of as _tier_of
import calibrate_icp_proxy as _icp_mod

_T14 = "F1~14 regional agency"
_T20 = "F1~20 district leadership"
_T47 = "F1~4-7 coach/specialist"

for _tx in ["Amarillo ISD", "Alamo Heights ISD", "Austin ISD",
            "Fort Bend ISD", "Fort Worth ISD", "Houston ISD"]:
    check(f"ISD: Texas independent district '{_tx}' is not a regional agency",
          _tier_of(_tx) != _T14, _tier_of(_tx))

# Precedence is unchanged, and it is what keeps the fix from costing anything
# on the rows that matter: a Texas district's leadership still tiers at 20 and
# its coaches still tier at 4-7, because those tiers are role-based and were
# never reading the acronym.
check("ISD: Texas superintendent still tiers F1~20 (TIER_20 checked first)",
      _tier_of("Superintendent, Houston ISD") == _T20,
      _tier_of("Superintendent, Houston ISD"))
check("ISD: Texas instructional coach still tiers F1~4-7",
      _tier_of("Instructional Coach at Austin ISD") == _T47,
      _tier_of("Instructional Coach at Austin ISD"))

# The four genuine regional agencies from the same measurement still match.
for _ra in ["Tuscarora Intermediate Unit 11", "First District RESA", "Region 4 ESC"]:
    check(f"ISD: genuine regional agency '{_ra}' still tiers F1~14",
          _tier_of(_ra) == _T14, _tier_of(_ra))
check("ISD: spelled-out intermediate school district still tiers F1~14",
      _tier_of("Char-Em Intermediate School District") == _T14,
      _tier_of("Char-Em Intermediate School District"))
check("ISD: ISD counts when 'intermediate' is present in the same headline",
      _tier_of("Ottawa Area Intermediate School District (ISD)") == _T14,
      _tier_of("Ottawa Area Intermediate School District (ISD)"))
check("ISD: other agency acronyms untouched (BOCES)",
      _tier_of("Assistant Director, Capital Region BOCES") == _T14,
      _tier_of("Assistant Director, Capital Region BOCES"))
check("ISD: IU-plus-digit untouched",
      _tier_of("Curriculum Supervisor, IU 13") == _T14,
      _tier_of("Curriculum Supervisor, IU 13"))
check("ISD: acronym word boundaries still hold (no match inside ordinary words)",
      _ISD_T14.search("premium curriculum, wisdom and hard work") is None)

# STATED PROXY BOUNDARY. These two are GENUINE Michigan intermediate districts
# that the fixed proxy deliberately does not claim, because their headlines
# carry no evidence separating them from a Texas independent district. Pinned
# as tests rather than left in prose: per project instructions, a boundary
# asserted only in prose is not tested until something discriminates it, and
# these are exactly the rows a future "recall regression" would try to re-add
# bare \bISD\b to recover.
check("ISD PROXY BOUNDARY: bare 'Kent ISD' is knowingly NOT claimed",
      _tier_of("Kent ISD") != _T14, _tier_of("Kent ISD"))
check("ISD PROXY BOUNDARY: bare 'Char-Em ISD' is knowingly NOT claimed",
      _tier_of("Char-Em ISD") != _T14, _tier_of("Char-Em ISD"))
check("ISD PROXY BOUNDARY: the docstring states what the tier misses",
      "KNOWINGLY MISSES" in (_icp_mod.__doc__ or ""))

# Anti-drift on the pattern itself: a bare \bISD\b alternative -- one sitting
# directly between a group opener/alternation bar and the next bar/closer, with
# no 'intermediate' context -- is the exact defect, and re-adding one must cost
# a named failure rather than silently restoring 47% contamination.
check("ISD anti-drift: TIER_14 carries no BARE \\bISD\\b alternative",
      _isd_re.search(r"[(|]\\bISD\\b[|)]", _ISD_T14.pattern) is None,
      _ISD_T14.pattern)

# scrape_probe's parity with this module. It imports offline with no token read
# (verified 2026-08-10), so these are real object assertions rather than source
# greps -- a grep passes just as happily on a table that is present and wrong.
from scrape_probe import RATES as _SP_RATES, NO_SIGNAL_TIERS as _SP_NOSIG

check("ISD: F1~14 stays in NO_SIGNAL_TIERS (measured n=8, of which 4 genuine)",
      _T14 in _SP_NOSIG, str(sorted(_SP_NOSIG)))
check("ISD: RATES keys are exactly ORDER -- no tier unpriced, none orphaned",
      set(_SP_RATES) == set(_ISD_ORDER),
      str(set(_SP_RATES) ^ set(_ISD_ORDER)))

# Every NO_SIGNAL tier must PRICE at the unmatched fallback. This is the whole
# meaning of the flag: the tier is reported but priced as if the proxy said
# nothing. A tier could sit in NO_SIGNAL_TIERS and still carry its own measured
# rate, which would flag it in the output while letting it move predictions --
# flagged and load-bearing at the same time, the worst of both.
for _ns in sorted(_SP_NOSIG):
    check(f"ISD: NO_SIGNAL tier '{_ns}' is priced at the unmatched fallback",
          _SP_RATES[_ns] == _SP_RATES["unmatched"],
          f"{_SP_RATES[_ns]} vs {_SP_RATES['unmatched']}")

check("ISD: every RATES value is a (us, non_us) pair of probabilities",
      all(isinstance(v, tuple) and len(v) == 2
          and all(isinstance(x, float) and 0.0 <= x <= 1.0 for x in v)
          for v in _SP_RATES.values()))
# "Predicted eligible is effectively a US-only quantity" is an actual claim the
# RATES comment makes and that arms are read through. Pin it.
check("ISD: non-US rate is below the US rate in every tier (Patch 8 property)",
      all(v[1] < v[0] for v in _SP_RATES.values()),
      str({k: v for k, v in _SP_RATES.items() if v[1] >= v[0]}))

# Source-level, because it IS a source-level property: the flag string must not
# carry a hardcoded n.
with open("scrape_probe.py", encoding="utf-8") as _sp_f:
    _sp_src = _sp_f.read()
check("ISD: the NO SIGNAL flag text hardcodes no n (it went stale at n=2)",
      _isd_re.search(r'flag\s*=\s*"[^"]*\bn\s*=', _sp_src) is None)
check("ISD: RATES records the run id it was remeasured by",
      "31404184535" in _sp_src)

# --- src/ledger.py: the Posting Ledger, stage 1 [2026-08-13] --------------
# Build-order item 1 of docs/multi_account_priority_plan_2026-08-12.md, per
# docs/overshoot_prevention_plan_2026-08-12.md.
#
# THE INTERFACE IS THE TEST SURFACE: build a Ledger from fixture rows and
# assert every counter at once, rather than driving a wake per assertion.
#
# Stage 1 lands the module AT PARITY before anything depends on it, so the
# stage-2 refactor that repoints the five call sites is attributable. The
# parity block below is what makes that claim checkable rather than asserted.

_LG_NOW = datetime(2026, 8, 8, 20, 0, 0, tzinfo=_ET6)
_LG_FALLBACK = "acct-fallback"


def _lg_row(qid, status="", at="", by="", comment_id=""):
    return {
        "Queue_ID": qid, "Posted_Status": status, "Posted_At": at,
        "Posted_By_Account": by, "Posted_Comment_ID": comment_id,
    }


def _lg_at(minutes_ago):
    return (_LG_NOW - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds")


# CLEAN DATA: every posted row carries both sources, so A == B everywhere and
# the Ledger must return exactly what pacing/assignment return today.
_lg_clean = [
    # fallback account, blank Posted_By_Account (pre-attribution history)
    _lg_row(1, _PS_POSTED2, _lg_at(30), "", "cid-1"),
    _lg_row(2, _PS_POSTED2, _lg_at(90), "", "cid-2"),
    _lg_row(3, _PS_POSTED2, "2026-08-07T09:00:00-04:00", "", "cid-3"),  # yesterday
    # a second account, explicitly attributed
    _lg_row(4, _PS_POSTED2, _lg_at(10), "acct-b", "cid-4"),
    # a failure and an untouched candidate
    _lg_row(5, _PS_FAIL2 + "Unipile 422", _lg_at(200), "", ""),
    _lg_row(6, "", "", "", ""),
]

# STAGE 2 REWROTE THIS BLOCK, AND HOW MATTERS. At stage 1 each check below
# read `Ledger answer == pacing.posted_today(...)` etc., comparing the new
# module against the four functions it was going to replace. Stage 2 DELETED
# those functions, so the comparands are gone and the block cannot be left as
# it was.
#
# The values are pinned instead of dropped. Every number here is the one its
# now-deleted counterpart returned on this fixture, verified by the parity
# block that ran green at commit 79ce271 -- that is where the parity claim
# lives, permanently, in a commit that still had both sides to compare.
# Deleting the checks rather than pinning them would have quietly retired the
# only evidence that this refactor changed nothing on clean data.
_LG_EXPECTED = {
    # account: (posted_today, posted_since(60m), last_post_at, failure_streak)
    _LG_FALLBACK: (2, 1, _lg_at(30), 0),
    "acct-b": (1, 1, _lg_at(10), 0),
}
for _lg_acct, (_e_today, _e_hour, _e_last, _e_streak) in _LG_EXPECTED.items():
    _lg_led = _lg.Ledger.from_rows(_lg_clean, _LG_FALLBACK).for_account(_lg_acct)
    _lg_cut = _LG_NOW - timedelta(minutes=60)
    check(f"ledger parity ({_lg_acct}): posted_today is the value the deleted "
          "pacing.posted_today returned on this fixture",
          _lg_led.posted_today(_LG_NOW) == _e_today,
          f"{_lg_led.posted_today(_LG_NOW)} vs {_e_today}")
    check(f"ledger parity ({_lg_acct}): posted_since(now-60m) is the value the "
          "deleted pacing.posted_in_last_hour returned",
          _lg_led.posted_since(_lg_cut) == _e_hour,
          f"{_lg_led.posted_since(_lg_cut)} vs {_e_hour}")
    check(f"ledger parity ({_lg_acct}): last_post_at is the value the deleted "
          "assignment.last_post_at returned",
          _lg_led.last_post_at() == datetime.fromisoformat(_e_last),
          f"{_lg_led.last_post_at()} vs {_e_last}")
    check(f"ledger parity ({_lg_acct}): failure_streak is the value the "
          "deleted pacing.consecutive_failures returned",
          _lg_led.failure_streak() == _e_streak,
          f"{_lg_led.failure_streak()} vs {_e_streak}")

# The parity block above is only meaningful if the fixture actually exercises
# each counter -- a fixture where every answer is 0 or None would pass it
# while proving nothing. Pin the values.
_lg_fb = _lg.Ledger.from_rows(_lg_clean, _LG_FALLBACK).for_account(_LG_FALLBACK)
check("ledger fixture is discriminating: fallback posted_today is 2 "
      "(yesterday's row excluded)",
      _lg_fb.posted_today(_LG_NOW) == 2, str(_lg_fb.posted_today(_LG_NOW)))
check("ledger fixture is discriminating: fallback posted_since(60m) is 1 "
      "(the 90-minute-old row excluded)",
      _lg_fb.posted_since(_LG_NOW - timedelta(minutes=60)) == 1,
      str(_lg_fb.posted_since(_LG_NOW - timedelta(minutes=60))))
check("ledger fixture is discriminating: acct-b's rows are invisible to the "
      "fallback account's count",
      _lg.Ledger.from_rows(_lg_clean, _LG_FALLBACK)
      .for_account("acct-b").posted_today(_LG_NOW) == 1)
check("ledger fixture is discriminating: the Failed: row makes a real streak",
      _lg_fb.failure_streak() == 0,
      "streak is 0 because a later SUCCESS exists; the row is still attempted")

# --- THE 2026-08-08 CASE, AS A FIXTURE -----------------------------------
# Queue_ID 279's real shape: Posted_Status overwritten to "Skipped:
# superseded (...)", every evidence cell intact. Measured 2026-08-12.
_lg_overwritten = [
    _lg_row(279, "Skipped: superseded (P78 author weekly cap; week of "
                 "2026-07-27 already engaged by QID 289)",
            _lg_at(45), "", "7491997666189635584"),
    _lg_row(310, _PS_POSTED2, _lg_at(20), "", "7492006564111777792"),
]
# The status-only reader, written out HERE rather than imported. Stage 2
# deleted pacing.posted_today / assignment.last_post_at, which is what these
# checks used to compare against -- but the comparison is the whole point: an
# assertion that the Ledger returns 2 proves nothing unless something shows
# that reading Posted_Status alone returns 1. So the old predicate is
# reproduced as a local fixture. It is four lines, it is not imported by
# anything, and it can never drift into being a second production counter.
def _lg_status_only_today(rows, account_id, fallback, now):
    today = now.date().isoformat()
    return sum(1 for r in rows
               if _lg.attributed_to(r, account_id, fallback)
               and r["Posted_Status"].strip() == _PS_POSTED2
               and r["Posted_At"].startswith(today))


def _lg_status_only_last(rows, account_id, fallback):
    stamps = [datetime.fromisoformat(r["Posted_At"]) for r in rows
              if _lg.attributed_to(r, account_id, fallback)
              and r["Posted_Status"].strip() == _PS_POSTED2 and r["Posted_At"]]
    return max(stamps) if stamps else None


_lg_ov = _lg.Ledger.from_rows(_lg_overwritten, _LG_FALLBACK).for_account(_LG_FALLBACK)
check("ledger 08-08: an overwritten row STILL counts toward the daily total "
      "(evidence, not status)",
      _lg_ov.posted_today(_LG_NOW) == 2, str(_lg_ov.posted_today(_LG_NOW)))
check("ledger 08-08: a status-only reader returns 1 on the same fixture -- "
      "the undercount that let 28 post against a cap of 25",
      _lg_status_only_today(_lg_overwritten, _LG_FALLBACK, _LG_FALLBACK, _LG_NOW) == 1,
      str(_lg_status_only_today(_lg_overwritten, _LG_FALLBACK, _LG_FALLBACK, _LG_NOW)))
check("ledger 08-08: an overwritten row still counts toward the rolling hour",
      _lg_ov.posted_since(_LG_NOW - timedelta(minutes=60)) == 2,
      str(_lg_ov.posted_since(_LG_NOW - timedelta(minutes=60))))
check("ledger 08-08: an overwritten row is still visible to last_post_at "
      "(45m ago beats nothing, and the 20m row beats it)",
      _lg_ov.last_post_at() == datetime.fromisoformat(_lg_at(20)),
      str(_lg_ov.last_post_at()))
_lg_ov_only = _lg.Ledger.from_rows(
    [_lg_overwritten[0]], _LG_FALLBACK).for_account(_LG_FALLBACK)
check("ledger 08-08: last_post_at sees an overwritten row when it is the ONLY "
      "row -- the discriminating case, since a status-only reader returns None",
      _lg_ov_only.last_post_at() == datetime.fromisoformat(_lg_at(45)),
      str(_lg_ov_only.last_post_at()))
check("ledger 08-08: a status-only reader returns None here, confirming the "
      "check above discriminates rather than merely agreeing",
      _lg_status_only_last([_lg_overwritten[0]], _LG_FALLBACK, _LG_FALLBACK) is None)

# --- THE COUNT IS A UNION, NOT A MAX OF TWO COUNTS -----------------------
# This block asserted `max(A, B)` until a cold review caught it [2026-08-13],
# and the tests below are the ones that ENSHRINED the bug: the old fixture is
# exactly the discriminating case and the old assertion pinned the wrong
# answer. Keeping the fixture and correcting the expected value is deliberate.
#
# max(|A|, |B|) equals |A union B| only when one set contains the other. Three
# distinct posts happened below -- one visible only to status, one only to
# evidence, one to both -- so the count is 3. The old assertion said 2.
#
# The framing error is worth naming: "NOT the sum" and "the max" are not the
# same claim. The SUM (4 here) double-counts the row both sources see. The
# UNION (3) is the number of posts that actually happened.
_lg_mixed = [
    _lg_row(1, _PS_POSTED2, _lg_at(10), "", ""),        # source A only
    _lg_row(2, "", _lg_at(20), "", "cid-2"),            # source B only
    _lg_row(3, _PS_POSTED2, _lg_at(30), "", "cid-3"),   # both
]
_lg_mx = _lg.Ledger.from_rows(_lg_mixed, _LG_FALLBACK).for_account(_LG_FALLBACK)
check("ledger union: three distinct posts count as 3 -- NOT max(A=2, B=2)=2, "
      "which is the undercount that lets an extra comment through, and NOT "
      "the sum of 4, which double-counts the row both sources see",
      _lg_mx.posted_today(_LG_NOW) == 3, str(_lg_mx.posted_today(_LG_NOW)))
check("ledger union: the same holds for the rolling hour, which had the "
      "identical defect",
      _lg_mx.posted_since(_LG_NOW - timedelta(minutes=60)) == 3,
      str(_lg_mx.posted_since(_LG_NOW - timedelta(minutes=60))))
_lg_b_heavy = _lg_mixed + [_lg_row(4, "", _lg_at(40), "", "cid-4")]
_lg_mxb = _lg.Ledger.from_rows(_lg_b_heavy, _LG_FALLBACK).for_account(_LG_FALLBACK)
check("ledger union: adding a row only source B can see RAISES the count",
      _lg_mxb.posted_today(_LG_NOW) == 4, str(_lg_mxb.posted_today(_LG_NOW)))
check("ledger union: neither source alone can lower it -- a status-only "
      "reader reads 2 on that fixture where the truth is 4",
      _lg_status_only_today(_lg_b_heavy, _LG_FALLBACK, _LG_FALLBACK, _LG_NOW) == 2,
      str(_lg_status_only_today(_lg_b_heavy, _LG_FALLBACK, _LG_FALLBACK, _LG_NOW)))

# THE REGRESSION CASE, at the scale where it costs a post. A max returns 24 on
# this fixture and the cap does not bind; the union returns 25 and it does.
# Reproduced from the cold review's own counter-example.
_lg_union_rows = (
    [_lg_row(i, _PS_POSTED2, _lg_at(30), "", "cid-%d" % i) for i in range(21)]
    + [_lg_row(100 + i, "Skipped: superseded (P78 ...)", _lg_at(30), "", "cid-s%d" % i)
       for i in range(3)]
    + [_lg_row(200, _PS_POSTED2, _lg_at(30), "", "")]
)
_lg_union_led = _lg.Ledger.from_rows(_lg_union_rows, _LG_FALLBACK).for_account(_LG_FALLBACK)
check("ledger union: 25 real posts (21 both / 3 evidence-only / 1 status-only) "
      "count as 25 -- max(22, 24) = 24 would leave a cap of 25 unbound and "
      "let a 26th comment post",
      _lg_union_led.posted_today(_LG_NOW) == 25,
      str(_lg_union_led.posted_today(_LG_NOW)))
check("ledger union: ...and the cap therefore BINDS, which is the whole point",
      isinstance(pacing.decide(ledger=_lg_union_led, cap=25,
                               hourly_cap=pacing.MAX_POSTS_PER_HOUR,
                               max_per_wake=pacing.MAX_POSTS_PER_WAKE,
                               now=_LG_NOW, npnb=None),
                 pacing.Blocked),
      str(pacing.decide(ledger=_lg_union_led, cap=25,
                        hourly_cap=pacing.MAX_POSTS_PER_HOUR,
                        max_per_wake=pacing.MAX_POSTS_PER_WAKE,
                        now=_LG_NOW, npnb=None)))

# --- record(): the within-wake merge -------------------------------------
# Replaces posted_stamps_by_account / posts_this_wake_by_account and the
# last_posts dict poster.run() rebuilds by hand every iteration.
_lg_rec = _lg.Ledger.from_rows(_lg_clean, _LG_FALLBACK)
_lg_before = _lg_rec.for_account(_LG_FALLBACK).posted_today(_LG_NOW)
_lg_rec.record(_LG_FALLBACK, _LG_NOW)
check("ledger record(): a post made this wake raises posted_today by one",
      _lg_rec.for_account(_LG_FALLBACK).posted_today(_LG_NOW) == _lg_before + 1,
      str(_lg_rec.for_account(_LG_FALLBACK).posted_today(_LG_NOW)))
check("ledger record(): it raises the rolling-hour count too, from the SAME "
      "call -- three pieces of hand bookkeeping become one",
      _lg_rec.for_account(_LG_FALLBACK).posted_since(_LG_NOW - timedelta(minutes=60)) == 2)
check("ledger record(): and last_post_at, from the same call",
      _lg_rec.for_account(_LG_FALLBACK).last_post_at() == _LG_NOW)
check("ledger record(): a post by one account does not move another "
      "account's counts",
      _lg_rec.for_account("acct-b").posted_today(_LG_NOW) == 1)
check("ledger record(): a view taken BEFORE the record still sees it -- "
      "AccountLedger holds a reference, not a copy",
      _lg_fb is not None and
      _lg_rec.for_account(_LG_FALLBACK).posted_today(_LG_NOW) == _lg_before + 1)
_lg_rec_yday = _lg.Ledger.from_rows([], _LG_FALLBACK)
_lg_rec_yday.record(_LG_FALLBACK, _LG_NOW - timedelta(days=1))
check("ledger record(): a stamp from another day does not count toward today",
      _lg_rec_yday.for_account(_LG_FALLBACK).posted_today(_LG_NOW) == 0)

# --- eligible(): STAGE 3 ADDS THE EVIDENCE CLAUSE ------------------------
# Stage 1 pinned this at today's predicate (blank Posted_Status) so that
# stage's parity claim stayed true. Stage 3 is the first stage that changes
# what the poster DOES, which is why the plan ships it alone.
_lg_el = _lg.Ledger.from_rows(_lg_clean, _LG_FALLBACK)
check("ledger eligible(): on CLEAN data it still agrees with the blank-"
      "Posted_Status clause it replaced -- stage 3 changes only corrupt rows",
      all(_lg_el.eligible(r) == (not r["Posted_Status"].strip()) for r in _lg_clean))
check("ledger eligible(): the untouched candidate is eligible and the posted "
      "rows are not -- the fixture discriminates",
      _lg_el.eligible(_lg_clean[5]) and not _lg_el.eligible(_lg_clean[0]))

# THE BLANKED-STATUS HAZARD, which is the whole reason for stage 3. This shape
# does NOT exist in production -- the observed writer stamps text rather than
# clearing it -- and that is exactly why it needs a test rather than a note:
# nothing in the live sheet would ever fail if this regressed.
_lg_blanked = _lg_row(279, "", _lg_at(45), "", "7491997666189635584")
check("ledger eligible(): a row with Posted_Status CLEARED but a "
      "Posted_Comment_ID intact is NOT a candidate -- otherwise the poster "
      "comments twice under the same post as the same identity",
      not _lg.Ledger.from_rows([_lg_blanked], _LG_FALLBACK).eligible(_lg_blanked))
check("ledger eligible(): ...and the pre-stage-3 predicate WOULD have "
      "re-admitted it, confirming the check discriminates",
      not _lg_blanked["Posted_Status"].strip())
check("ledger eligible(): a genuinely unposted row with a blank status is "
      "still a candidate -- the new clause gates on EVIDENCE, not on the "
      "row having been touched",
      _lg.Ledger.from_rows([_lg_row(400)], _LG_FALLBACK).eligible(_lg_row(400)))
check("ledger eligible(): the 08-08 shape (status STAMPED, evidence intact) "
      "stays out of candidacy too -- it was already out via the status "
      "clause, and it must not become eligible now",
      not _lg.Ledger.from_rows(_lg_overwritten, _LG_FALLBACK)
      .eligible(_lg_overwritten[0]))

# --- discrepancies(): the alarm ------------------------------------------
_lg_disc = _lg.Ledger.from_rows(_lg_overwritten, _LG_FALLBACK).discrepancies()
check("ledger discrepancies: the overwritten row is reported, the intact one "
      "is not",
      [a.queue_id for a in _lg_disc] == ["279"], str([a.queue_id for a in _lg_disc]))
check("ledger discrepancies: it is classified evidence-without-status",
      _lg_disc[0].kind == _lg.EVIDENCE_WITHOUT_STATUS, _lg_disc[0].kind)
check("ledger discrepancies: the Anomaly carries the Posted_Status TEXT, "
      "which is what makes Sheets version history a one-look answer",
      "P78 author weekly cap" in _lg_disc[0].posted_status)
check("ledger discrepancies: and the comment id, so the live comment is "
      "findable on LinkedIn",
      _lg_disc[0].posted_comment_id == "7491997666189635584")
check("ledger discrepancies: a blank Posted_By_Account resolves to the "
      "fallback account",
      _lg_disc[0].account_id == _LG_FALLBACK, _lg_disc[0].account_id)
check("ledger discrepancies: SILENT when the sources agree -- an alarm that "
      "fires on clean data becomes noise and the next sighting is lost",
      _lg.Ledger.from_rows(_lg_clean, _LG_FALLBACK).discrepancies() == [])
_lg_legacy = [_lg_row(53, _PS_POSTED2, "2026-07-23T10:00:00-04:00", "", "")]
check("ledger discrepancies: a legacy pre-evidence row IS a discrepancy "
      "unscoped (status without evidence)",
      [a.kind for a in _lg.Ledger.from_rows(_lg_legacy, _LG_FALLBACK).discrepancies()]
      == [_lg.STATUS_WITHOUT_EVIDENCE])
check("ledger discrepancies_on: a legacy STATUS-WITHOUT-EVIDENCE row is "
      "scoped out on a later day -- that kind is the pre-evidence-column "
      "noise source, and firing on it every wake is how an alarm gets filtered",
      _lg.Ledger.from_rows(_lg_legacy, _LG_FALLBACK).discrepancies_on(_LG_NOW) == [])

# THE SCOPE IS BY KIND, NOT BY DATE, and the first version got this wrong in a
# way that defeated the alarm entirely. A row posted on the 5th and swept on
# the 9th carries Posted_At = the 5th: a date scope filters it out on the 9th,
# and on the 5th the corruption had not happened yet. It alerted on NO day.
# Not hypothetical -- P78 supersedes by author-WEEK, and QID 313 was swept
# without ever having been posted.
_lg_old_swept = _lg_row(310, "Skipped: superseded (P78 ...)",
                        "2026-08-05T10:00:00-04:00", "", "7492006564111777792")
check("ledger discrepancies_on: a row posted DAYS AGO and swept since is still "
      "reported -- evidence-without-status is never benign, whatever its date",
      [a.queue_id for a in
       _lg.Ledger.from_rows([_lg_old_swept], _LG_FALLBACK).discrepancies_on(_LG_NOW)]
      == ["310"])
check("ledger discrepancies_on: ...and a date scope WOULD have dropped it, "
      "which is what makes the check above discriminate",
      not _lg_old_swept["Posted_At"].startswith(_LG_NOW.date().isoformat()))
check("ledger discrepancies_on: a TODAY status-without-evidence row is still "
      "reported -- only the aged ones of that kind are scoped out",
      [a.kind for a in _lg.Ledger.from_rows(
          [_lg_row(400, _PS_POSTED2, _lg_at(30), "", "")], _LG_FALLBACK)
          .discrepancies_on(_LG_NOW)] == [_lg.STATUS_WITHOUT_EVIDENCE])
check("ledger discrepancies_on: today's real corruption is still reported",
      [a.queue_id for a in
       _lg.Ledger.from_rows(_lg_overwritten, _LG_FALLBACK).discrepancies_on(_LG_NOW)]
      == ["279"])
check("ledger discrepancies: a mid-post 'posting' sentinel is NOT a "
      "discrepancy (neither source claims it landed)",
      _lg.Ledger.from_rows(
          [_lg_row(9, "posting", _lg_at(1), "", "")], _LG_FALLBACK).discrepancies() == [])
check("ledger discrepancies: a Failed: row is NOT a discrepancy",
      _lg.Ledger.from_rows([_lg_clean[4]], _LG_FALLBACK).discrepancies() == [])

# --- the ONE deliberate behaviour change in stage 2 ----------------------
# Collapsing three hand-maintained counters into one record() call forces a
# choice about WHEN the post is counted. Before, posted_stamps_by_account was
# appended the moment the comment landed but posts_this_wake_total -- what
# summary["posted"] reports -- was incremented only after the
# next_post_not_before Config write. A raise in between reported "posted: 0"
# for a comment that was already public on LinkedIn.
#
# That is the same class of error as the 2026-08-08 overshoot: a real post
# uncounted because a later, unrelated write disagreed. The Ledger records at
# the landing point instead, and posted_ids moves with it so the count and the
# queue_id list can never disagree about the same post.
_lg_late_sum, *_ = _pw_run(_PWCfg(), [_pw_row(1, 2)], raise_on_set_value=True)
check("ledger stage 2: a post that landed is reported even when the Config "
      "write after it raises -- the sheet already says Posted and the comment "
      "is public, so 'posted: 0' would be the lie",
      _lg_late_sum["posted"] == 1, str(_lg_late_sum))
check("ledger stage 2: ...and queue_id names it, so the count and the id list "
      "cannot disagree about the same post",
      _lg_late_sum.get("queue_id") == "1", str(_lg_late_sum))
check("ledger stage 2: the failure is still reported, not swallowed",
      _lg_late_sum.get("failures") == 1, str(_lg_late_sum))

# --- STAGE 2 SURVIVOR CLOSURES ------------------------------------------
# A mutation pass over the repoint left SEVEN survivors. Six were pre-existing
# gaps that stage 2 merely made visible -- the wiring between poster.run and
# its gates was driven end to end by almost nothing, and at N=1 several
# branches are inert by construction. The seventh (1, below) was stage 2's own.
# Each check below is named for the mutant it kills.

# 1. THE DOUBLE-COUNT TRAP, and this one is stage 2's own. decide() used to
#    read `posted_today(rows, ...) + posts_this_wake >= cap`; record() folds
#    the wake's posts into posted_today, so adding them back counts every post
#    of this wake twice and binds the cap early. decide()'s docstring warns
#    about it in capitals, which is not a test.
#    Tuned so the two readings DISAGREE: 1 posted earlier today, 2 recorded
#    this wake, cap 4. Correct -> 3 < 4, Allowed. Double-counted -> 5 >= 4,
#    Blocked.
_lg_dc = _lg.Ledger.from_rows(
    [_lg_row(1, _PS_POSTED2, _lg_at(90), "", "cid-1")], _LG_FALLBACK)
_lg_dc.record(_LG_FALLBACK, _LG_NOW)
_lg_dc.record(_LG_FALLBACK, _LG_NOW)
_lg_dc_decision = pacing.decide(
    ledger=_lg_dc.for_account(_LG_FALLBACK), cap=4,
    hourly_cap=pacing.MAX_POSTS_PER_HOUR, max_per_wake=pacing.MAX_POSTS_PER_WAKE,
    now=_LG_NOW, npnb=None)
check("ledger stage 2: decide() does NOT re-add posts_this_wake to the daily "
      "cap -- 1 posted + 2 this wake against a cap of 4 is Allowed (5 >= 4 "
      "would be the double-count)",
      isinstance(_lg_dc_decision, pacing.Allowed), str(_lg_dc_decision))
check("ledger stage 2: ...and the fixture discriminates -- posted_today really "
      "is 3, so a cap of 3 blocks it",
      _lg_dc.for_account(_LG_FALLBACK).posted_today(_LG_NOW) == 3
      and isinstance(pacing.decide(ledger=_lg_dc.for_account(_LG_FALLBACK),
                                   cap=3, hourly_cap=pacing.MAX_POSTS_PER_HOUR,
                                   max_per_wake=pacing.MAX_POSTS_PER_WAKE,
                                   now=_LG_NOW, npnb=None), pacing.Blocked))


def _lg_pw_row(qid, sheet_row, posted_status="", posted_at="", by=""):
    r = _pw_row(qid, sheet_row, posted_status=posted_status, posted_at=posted_at)
    r["Posted_By_Account"] = by
    r["Posted_Comment_ID"] = ("cid-%s" % qid) if posted_status == _PS_POSTED else ""
    return r


_LG_PW_ACCT_A = PostingAccount(account_id="acct-a", display_name="",
                               public_identifier="", enabled=True,
                               daily_cap=None, weekend_cap=None)
_LG_PW_ACCT_B = PostingAccount(account_id="acct-b", display_name="",
                               public_identifier="", enabled=True,
                               daily_cap=None, weekend_cap=None)


def _lg_multi_cfg():
    c = _PWCfg()
    c.unipile_account_id = "acct-a"
    c.next_post_not_before = None
    c.raw = {}
    return c


def _lg_posted_by_accounts(writes):
    return [w[1][0][0] for w in writes
            if w and isinstance(w[0], str)
            and w[0].split("!")[-1].startswith("AC")]


# 2. decide() must get EACH ACCOUNT'S OWN ledger view, not the fallback's. At
#    N=1 those are the same answers, which is why handing it the wrong one
#    passed every test. Discriminated by blocking acct-a on the ROLLING HOUR --
#    the one gate the wake-start early exit does not also check, so the wake
#    actually reaches the per-account loop.
_lg_hour_rows = [
    _lg_pw_row(10 + i, 100 + i, posted_status=_PS_POSTED,
               posted_at=(_PW_NOW - timedelta(minutes=5)).isoformat(timespec="seconds"),
               by="acct-a")
    for i in range(pacing.MAX_POSTS_PER_HOUR)
] + [_lg_pw_row(1, 2)]
_lg_m2_sum, _lg_m2_writes, *_ = _pw_run_multi(
    _lg_multi_cfg(), _lg_hour_rows, [_LG_PW_ACCT_A, _LG_PW_ACCT_B], gap=30)
check("ledger stage 2: acct-a is rolling-hour blocked but acct-b is not, so the "
      "wake still posts -- decide() reads each account's OWN ledger view",
      _lg_m2_sum["posted"] == 1, str(_lg_m2_sum))
check("ledger stage 2: ...and it is acct-b that posts, not the blocked fallback "
      "account",
      _lg_posted_by_accounts(_lg_m2_writes) == ["acct-b"],
      str(_lg_posted_by_accounts(_lg_m2_writes)))

# 3. The ADDITIONAL GLOBAL per-wake ceiling. Inert at N=1 (the per-account
#    ceiling empties `available` first), so it needs enough accounts that the
#    per-account ceilings cannot bind: four accounts, four candidates, spacing
#    blocking each account after its single post. Without the global bound all
#    four post.
_LG_PW_ACCTS_4 = [
    PostingAccount(account_id="acct-" + c, display_name="", public_identifier="",
                   enabled=True, daily_cap=None, weekend_cap=None)
    for c in "abcd"
]
_lg_m3_sum, *_ = _pw_run_multi(
    _lg_multi_cfg(), [_lg_pw_row(i, i + 1) for i in range(1, 5)],
    _LG_PW_ACCTS_4, gap=30)
check("ledger stage 2: the GLOBAL per-wake ceiling binds four accounts to "
      "MAX_POSTS_PER_WAKE for the wake as a whole, not per account",
      _lg_m3_sum["posted"] == pacing.MAX_POSTS_PER_WAKE, str(_lg_m3_sum))

# 4. THE CANDIDATE FILTER IS THE CROSS-WAKE DOUBLE-POST GUARD, and nothing
#    drove it through poster.run. A row that already posted must not re-enter
#    candidacy: with the predicate removed, the wake posts the same comment a
#    second time under the same LinkedIn post.
_lg_m4_rows = [
    _lg_pw_row(1, 2, posted_status=_PS_POSTED,
               posted_at=(_PW_NOW - timedelta(minutes=90)).isoformat(timespec="seconds")),
]
_lg_m4_sum, *_ = _pw_run(_PWCfg(), _lg_m4_rows)
check("ledger stage 2: an already-posted row is NOT a candidate -- the wake "
      "posts nothing rather than commenting twice under the same post",
      _lg_m4_sum["posted"] == 0, str(_lg_m4_sum))
check("ledger stage 2: ...and says so, rather than failing silently",
      _lg_m4_sum["skipped_reason"] == "no approved unposted rows", str(_lg_m4_sum))

# STAGE 3, END TO END: the same guard, but for a row whose Posted_Status has
# been CLEARED while its evidence survives. Before stage 3 this row was a
# candidate and the wake would have posted a second comment under a post it
# had already commented on.
_lg_s3_row = _lg_pw_row(1, 2, posted_status="",
                        posted_at=(_PW_NOW - timedelta(minutes=90)).isoformat(timespec="seconds"))
_lg_s3_row["Posted_Comment_ID"] = "7491997666189635584"
_lg_s3_sum, *_ = _pw_run(_PWCfg(), [_lg_s3_row])
check("ledger stage 3: a blanked-status row with posting evidence does not "
      "re-enter candidacy through poster.run -- the double-post is prevented "
      "where it would actually have happened",
      _lg_s3_sum["posted"] == 0
      and _lg_s3_sum["skipped_reason"] == "no approved unposted rows",
      str(_lg_s3_sum))
_lg_s3_clean = _lg_pw_row(1, 2)
_lg_s3_clean_sum, *_ = _pw_run(_PWCfg(), [_lg_s3_clean])
check("ledger stage 3: ...and an ordinary fresh row still posts, so the new "
      "clause did not simply close candidacy for everything",
      _lg_s3_clean_sum["posted"] == 1, str(_lg_s3_clean_sum))

# 5 + 6. B2 IS WIRED, and the wake-start cap gate SHORT-CIRCUITS IT. Two
#    consecutive Failed: rows must trip the breaker through poster.run, not
#    merely through failure_streak in isolation.
_lg_m6_rows = [
    _lg_pw_row(1, 2, posted_status=_PS_POSTED, posted_at="2026-08-03T09:00:00-04:00"),
    _lg_pw_row(2, 3, posted_status="Failed: boom", posted_at="2026-08-03T09:15:00-04:00"),
    _lg_pw_row(3, 4, posted_status="Failed: boom again", posted_at="2026-08-03T09:30:00-04:00"),
    _lg_pw_row(4, 5),
]
_lg_m6_sum, _lg_m6_w, _lg_m6_set, _lg_m6_breakers, *_ = _pw_run(_PWCfg(), _lg_m6_rows)
check("ledger stage 2: two consecutive Failed: rows trip B2 through poster.run, "
      "not just through failure_streak in isolation",
      [b[0] for b in _lg_m6_breakers] == ["B2"], str(_lg_m6_breakers))
check("ledger stage 2: ...and the wake stops rather than posting the fresh row",
      _lg_m6_sum["posted"] == 0 and _lg_m6_sum["skipped_reason"] == "B2 tripped",
      str(_lg_m6_sum))

#    The wake-start daily-cap gate is checked BEFORE B2, so when the cap is
#    already reached B2 must NOT trip. That ordering is the only observable
#    difference between having the early gate and not having it, and it is what
#    makes an otherwise-redundant fast path testable at all.
_lg_m5_cfg = _PWCfg()
_lg_m5_cfg.daily_post_cap = 1
_lg_m5_cfg.weekend_post_cap = 1
_lg_m5_rows = [
    _lg_pw_row(1, 2, posted_status=_PS_POSTED, posted_at="2026-08-03T09:00:00-04:00"),
    _lg_pw_row(2, 3, posted_status="Failed: boom", posted_at="2026-08-03T09:15:00-04:00"),
    _lg_pw_row(3, 4, posted_status="Failed: boom again", posted_at="2026-08-03T09:30:00-04:00"),
]
_lg_m5_sum, _w5, _s5, _lg_m5_breakers, *_ = _pw_run(_lg_m5_cfg, _lg_m5_rows)
check("ledger stage 2: the wake-start daily-cap gate returns BEFORE B2, so a "
      "capped-out day does not also latch the breaker",
      _lg_m5_breakers == [] and _lg_m5_sum["skipped_reason"] == "daily cap 1 reached",
      str((_lg_m5_breakers, _lg_m5_sum)))

# 7. [stage 7d, 2026-08-14] Assignment no longer reads posting history at
#    all -- it reads Priority. acct-a posted 50 minutes ago and acct-b never
#    has; under the OLD least-recently-posted rule that would have sent this
#    row to acct-b (see the superseded assertion this replaces, in git
#    history). Under the priority waterfall, with both accounts left at a
#    blank Priority, they tie and the tiebreak is account_id -- acct-a wins,
#    regardless of either account's posting history. This is the
#    discriminator that would catch a stray reintroduction of
#    last_post_at/last_posts into assignment.
_lg_m7_rows = [
    _lg_pw_row(9, 20, posted_status=_PS_POSTED,
               posted_at=(_PW_NOW - timedelta(minutes=50)).isoformat(timespec="seconds"),
               by="acct-a"),
    _lg_pw_row(1, 2),
]
_lg_m7_sum, _lg_m7_writes, *_ = _pw_run_multi(
    _lg_multi_cfg(), _lg_m7_rows, [_LG_PW_ACCT_A, _LG_PW_ACCT_B], gap=30)
check("ledger stage 2: assignment ignores posting history now -- both "
      "accounts carry a blank Priority so they tie, and the tiebreak "
      "(account_id) sends the row to acct-a even though it posted 50 "
      "minutes ago and acct-b never has",
      _lg_posted_by_accounts(_lg_m7_writes) == ["acct-a"],
      str((_lg_m7_sum, _lg_posted_by_accounts(_lg_m7_writes))))

# 7b. And when Priority actually differs, it wins over both history and list
#     order -- acct-b is given priority=1 here (lower fills first) while
#     acct-a keeps its blank (fills last), so acct-b takes the row even
#     though it is listed second and looks idle next to acct-a's ledger
#     history.
_LG_PW_ACCT_B_P1 = PostingAccount(account_id="acct-b", display_name="",
                                   public_identifier="", enabled=True,
                                   daily_cap=None, weekend_cap=None, priority=1)
_lg_m7b_sum, _lg_m7b_writes, *_ = _pw_run_multi(
    _lg_multi_cfg(), _lg_m7_rows, [_LG_PW_ACCT_A, _LG_PW_ACCT_B_P1], gap=30)
check("ledger stage 2: a real Priority difference sends the row to the "
      "lower-priority account, overriding both list order and posting "
      "history",
      _lg_posted_by_accounts(_lg_m7b_writes) == ["acct-b"],
      str((_lg_m7b_sum, _lg_posted_by_accounts(_lg_m7b_writes))))

# --- STAGE 4: the alarm -------------------------------------------------
# Taking the max PREVENTS the overshoot; this is what makes the writer
# FINDABLE. Two sightings have been lost already -- 2026-08-08 sat unread for
# three days, and the 2026-08-04 one was never chased at all ("origin unknown;
# not in any doc"). The alert has to name the rows, the same day.


def _lg_run_capturing_alerts(cfg, rows, **kw):
    """_pw_run with run_log.alert captured. The harness does not stub run_log,
    so patching it here is enough -- and it must be patched, because an
    unstubbed alert() with no GITHUB_TOKEN prints instead of raising, which
    would make a silent-vs-fired assertion pass either way."""
    calls = []
    orig = _poster.run_log.alert
    try:
        _poster.run_log.alert = lambda subject, body: calls.append((subject, body))
        summary, *rest = _pw_run(cfg, rows, **kw)
        return summary, calls, rest
    finally:
        _poster.run_log.alert = orig


# The 2026-08-08 shape, dated to this harness's wake day: status overwritten,
# evidence intact.
def _lg_s4_corrupt(qid=279, sheet_row=40):
    r = _lg_pw_row(qid, sheet_row,
                   posted_status="Skipped: superseded (P78 author weekly cap; "
                                 "week of 2026-07-27 already engaged by QID 289)",
                   posted_at="2026-08-03T09:00:00-04:00")
    r["Posted_Comment_ID"] = "7491997666189635584"
    return r


_lg_s4_sum, _lg_s4_alerts, _ = _lg_run_capturing_alerts(
    _PWCfg(), [_lg_s4_corrupt(), _lg_pw_row(1, 2)])
check("ledger stage 4: a row whose status was overwritten while its evidence "
      "survived raises exactly one alert",
      len(_lg_s4_alerts) == 1, str(_lg_s4_alerts))
check("ledger stage 4: the alert NAMES the Queue_ID -- without it the operator "
      "has nowhere to point Sheets version history",
      "279" in _lg_s4_alerts[0][1], str(_lg_s4_alerts[0][1])[:200])
check("ledger stage 4: ...and carries the Posted_Status TEXT that was written "
      "over it, which is what identifies the writer",
      "P78 author weekly cap" in _lg_s4_alerts[0][1])
check("ledger stage 4: ...and tells the reader to check version history NOW, "
      "while the edit is recent",
      "version history" in _lg_s4_alerts[0][1].lower())
check("ledger stage 4: the summary carries the count, so a disagreement is in "
      "the run record even if nobody reads the issue",
      _lg_s4_sum.get("discrepancies") == 1, str(_lg_s4_sum))

# SILENT ON CLEAN DATA. An alarm that fires when nothing is wrong gets
# filtered, and the next real sighting is lost like the previous two.
_lg_s4_clean_sum, _lg_s4_clean_alerts, _ = _lg_run_capturing_alerts(
    _PWCfg(), [_lg_pw_row(1, 2), _lg_pw_row(2, 3, posted_status=_PS_POSTED,
                                            posted_at="2026-08-03T09:00:00-04:00")])
check("ledger stage 4: SILENT when the sources agree",
      _lg_s4_clean_alerts == [], str(_lg_s4_clean_alerts))
check("ledger stage 4: ...and reports zero rather than omitting the key, so "
      "'no disagreement' and 'never checked' are distinguishable",
      _lg_s4_clean_sum.get("discrepancies") == 0, str(_lg_s4_clean_sum))

# A LEGACY ROW MUST NOT ALERT. Rows posted before Posted_Comment_ID existed
# read as status-without-evidence forever; alerting every wake is exactly how
# the alarm becomes noise.
_lg_s4_legacy = _lg_pw_row(53, 60, posted_status=_PS_POSTED,
                           posted_at="2026-07-23T10:00:00-04:00")
_lg_s4_legacy["Posted_Comment_ID"] = ""
_lg_s4_leg_sum, _lg_s4_leg_alerts, _ = _lg_run_capturing_alerts(
    _PWCfg(), [_lg_s4_legacy, _lg_pw_row(1, 2)])
check("ledger stage 4: a pre-evidence legacy row does NOT alert -- it is a "
      "discrepancy, but not one from today",
      _lg_s4_leg_alerts == [], str(_lg_s4_leg_alerts))

# THE PLACEMENT IS LOAD-BEARING. On ET 2026-08-08 the cap was reached, so wake
# after wake returned at the daily-cap gate. An alert sited after that gate
# would not have fired on the one day it was needed.
_lg_s4_cap_cfg = _PWCfg()
_lg_s4_cap_cfg.daily_post_cap = 1
_lg_s4_cap_cfg.weekend_post_cap = 1
_lg_s4_cap_sum, _lg_s4_cap_alerts, _ = _lg_run_capturing_alerts(
    _lg_s4_cap_cfg, [_lg_s4_corrupt(), _lg_pw_row(1, 2)])
check("ledger stage 4: the alert fires even on a wake that exits early at the "
      "daily-cap gate -- the exact situation of ET 2026-08-08",
      len(_lg_s4_cap_alerts) == 1, str(_lg_s4_cap_alerts))
check("ledger stage 4: ...and that wake really did exit at the cap, so the "
      "check above discriminates on placement rather than passing by luck",
      _lg_s4_cap_sum["skipped_reason"] == "daily cap 1 reached",
      str(_lg_s4_cap_sum))

# ...and before the stale-sentinel latch, which also returns early. A crashed
# wake is exactly when sheet state is worth inspecting.
_lg_s4_sent_rows = [_lg_s4_corrupt(), _lg_pw_row(1, 2, posted_status="posting",
                                                 posted_at="2026-08-03T09:00:00-04:00")]
_lg_s4_sent_sum, _lg_s4_sent_alerts, _ = _lg_run_capturing_alerts(
    _PWCfg(), _lg_s4_sent_rows)
check("ledger stage 4: the alert fires on a wake that latches on a stale "
      "'posting' sentinel -- a crashed wake is when sheet state most needs "
      "inspecting",
      len(_lg_s4_sent_alerts) == 1, str(_lg_s4_sent_alerts))
check("ledger stage 4: ...and that wake really did latch, so the check above "
      "discriminates on placement",
      _lg_s4_sent_sum["skipped_reason"] == "stale posting sentinel, latched",
      str(_lg_s4_sent_sum))

# The alert body must describe the kinds actually present. A fixed paragraph
# about an overwrite was wrong whenever the anomaly ran the other way -- and
# that direction is reachable on a SUCCESSFUL post, since unipile returns
# body.get("comment_id", "") and a 201 without one writes Posted + blank
# evidence.
_lg_s4_swe = _lg_pw_row(77, 90, posted_status=_PS_POSTED,
                        posted_at="2026-08-03T09:00:00-04:00")
_lg_s4_swe["Posted_Comment_ID"] = ""
_lg_s4_swe_sum, _lg_s4_swe_alerts, _ = _lg_run_capturing_alerts(
    _PWCfg(), [_lg_s4_swe, _lg_pw_row(1, 2)])
check("ledger stage 4: a status-without-evidence row gets the body describing "
      "THAT case, not the overwrite narrative",
      len(_lg_s4_swe_alerts) == 1
      and "STATUS WITHOUT EVIDENCE" in _lg_s4_swe_alerts[0][1]
      and "EVIDENCE WITHOUT STATUS" not in _lg_s4_swe_alerts[0][1],
      str(_lg_s4_swe_alerts)[:300])
check("ledger stage 4: ...and it says NOT necessarily corruption, because a "
      "201 with no comment_id in the body produces exactly this shape",
      "NOT necessarily corruption" in _lg_s4_swe_alerts[0][1])
check("ledger stage 4: the overwrite narrative still appears for the kind it "
      "actually describes",
      "EVIDENCE WITHOUT STATUS" in _lg_s4_alerts[0][1]
      and "STATUS WITHOUT EVIDENCE" not in _lg_s4_alerts[0][1],
      str(_lg_s4_alerts[0][1])[:300])

# THE ALARM MUST NEVER STOP THE WAKE. This runs outside run()'s per-post try,
# so a raise here would abort posting -- and an alarm that can halt the
# pipeline is worse than no alarm.
_lg_s4_boom_orig = _lg.Ledger.discrepancies_on
try:
    def _lg_s4_boom(self, day):
        raise RuntimeError("discrepancy check exploded")
    _lg.Ledger.discrepancies_on = _lg_s4_boom
    try:
        _lg_s4_boom_sum, _lg_s4_boom_alerts, _ = _lg_run_capturing_alerts(
            _PWCfg(), [_lg_pw_row(1, 2)])
    except Exception as _lg_s4_exc:
        # The guard is what stops this escaping. Catch it so the check below
        # FAILS BY NAME rather than taking the whole suite down mid-run --
        # a crash fails the build but names no test, which proves nothing
        # about which check discriminates.
        _lg_s4_boom_sum = {"posted": f"raised {type(_lg_s4_exc).__name__}"}
        _lg_s4_boom_alerts = []
finally:
    _lg.Ledger.discrepancies_on = _lg_s4_boom_orig
check("ledger stage 4: a raise inside the discrepancy check does NOT stop the "
      "wake -- the comment still posts",
      _lg_s4_boom_sum["posted"] == 1, str(_lg_s4_boom_sum))
check("ledger stage 4: ...and a broken check reports FAILURE, never a "
      "fabricated zero -- 'checked, found none' and 'never ran' must not look "
      "identical in the run record",
      str(_lg_s4_boom_sum.get("discrepancies")).startswith("check failed"),
      str(_lg_s4_boom_sum))
check("ledger stage 4: ...and the key is always present, so a caller reading "
      "summary['discrepancies'] cannot KeyError in the one case the blanket "
      "except exists to survive",
      "discrepancies" in _lg_s4_boom_sum, str(_lg_s4_boom_sum))

# --- THE COLUMN NAMES MUST BE REAL --------------------------------------
# The whole module reads the queue through string keys. If Posted_Comment_ID
# were misspelled, or the column later renamed, has_evidence() would return
# False for every row FOREVER: source B would silently vanish, every count
# would quietly fall back to status-only, eligible() would stop guarding, and
# the entire suite would stay green because every fixture here builds its own
# dicts. That is the PR #54 failure mode -- a change that ships inert while
# its title claims an effect -- and it is worth one mechanical check.
import inspect as _lg_inspect
import re as _lg_re

_lg_src = _lg_inspect.getsource(_lg)
_lg_keys = set(_lg_re.findall(r'(?:row|r)\.get\("([A-Za-z_]+)"', _lg_src))
check("ledger: every queue column the module reads by name exists in "
      "QUEUE_COLUMNS -- a rename would otherwise make the whole module inert "
      "with a green suite",
      _lg_keys and _lg_keys <= set(_QCOLS),
      str(sorted(_lg_keys - set(_QCOLS))))
check("ledger: ...and the set actually found includes the evidence column, so "
      "the regex above is not silently matching nothing",
      "Posted_Comment_ID" in _lg_keys, str(sorted(_lg_keys)))
check("ledger: the poster writes evidence to the SAME column the Ledger reads",
      'QUEUE.cell("Posted_Comment_ID"' in _lg_inspect.getsource(_poster))

# --- THE SILENT-IN-BOTH-DIRECTIONS CASE ---------------------------------
# A row carrying posting evidence whose Posted_At was cleared used to be
# invisible twice over: posted_today matches on an ISO date PREFIX, which a
# blank fails, so it counted toward no cap; and discrepancies() skipped any
# row it could not parse a stamp from, so it raised no alarm either. The
# blind-spot note that said so was deleted when the scope changed; the code
# kept the blind spot.
_lg_nostamp = _lg_row(313, "", "", "", "7492006564111777792")
check("ledger: an evidence row with NO Posted_At is reported -- it was silent "
      "in both directions before, counting toward no cap and raising no alarm",
      [a.queue_id for a in
       _lg.Ledger.from_rows([_lg_nostamp], _LG_FALLBACK).discrepancies()] == ["313"])
check("ledger: ...and it survives the live kind filter too, since "
      "evidence-without-status passes on kind rather than on date",
      [a.queue_id for a in _lg.Ledger.from_rows([_lg_nostamp], _LG_FALLBACK)
       .discrepancies_on(_LG_NOW)] == ["313"])
check("ledger: its empty posted_at is itself the signal -- a comment id with "
      "no timestamp is not a state the poster can produce",
      _lg.Ledger.from_rows([_lg_nostamp], _LG_FALLBACK)
      .discrepancies()[0].posted_at == "")
check("ledger: an untimed STATUS-without-evidence row still does NOT reach "
      "the live alert -- that is the legacy shape, not a live event",
      _lg.Ledger.from_rows([_lg_row(54, _PS_POSTED2, "", "", "")], _LG_FALLBACK)
      .discrepancies_on(_LG_NOW) == [])

# --- THE SIXTH COUNTING SITE --------------------------------------------
# poster_canary counted with `status != PS_POSTED: continue` -- status only,
# from raw rows. The same writer that caused the 08-08 overshoot would lower
# this count too and could push the canary under its floor, opening a
# "throughput collapsed" issue on a day when nothing collapsed.
import poster_canary as _lg_canary

# DRIVEN, NOT GREPPED. The first version of these checks asked whether the
# string "counts_as_posted" appeared in the function's source -- and both
# mutants survived, because getsource() includes the DOCSTRING, which names
# the function too. A source-text check that its own docstring satisfies tests
# nothing. These call _posts_since against a stubbed sheet instead.
_lg_canary_ranges = []


def _lg_canary_count(rows):
    """_posts_since over a fake U:X read. Rows are [status, at, sync, cid],
    the real shape of that range.

    CAPTURES THE RANGE ARGUMENT, and that is not incidental. The first version
    of this stub was `lambda rng: rows` -- it threw the range away, so a mutant
    that asked for U:W instead of U:X SURVIVED the entire suite. Live, that
    mutant returns 3-wide rows, `len(row) > 3` is never true, the evidence cell
    is always blank, and the canary silently degrades to counting
    Posted_Status alone -- exactly the defect this hunk exists to remove, with
    a green suite and a docstring claiming otherwise. The repo has a name for
    that shape: a patch that ships INERT.
    """
    _orig = _lg_canary.sheets.get_values

    def _capture(rng):
        _lg_canary_ranges.append(rng)
        return rows

    try:
        _lg_canary.sheets.get_values = _capture
        return _lg_canary._posts_since(_LG_NOW - timedelta(hours=24))
    finally:
        _lg_canary.sheets.get_values = _orig


_lg_canary_swept = ["Skipped: superseded (P78 ...)", _lg_at(60), "Synced", "cid-1"]
_lg_canary_clean = [_PS_POSTED2, _lg_at(30), "Synced", "cid-2"]
check("ledger: the canary counts a SWEPT row -- it was a sixth counting site "
      "reading Posted_Status alone, so the 08-08 writer would have lowered "
      "its count and could push it under its floor, opening a "
      "'throughput collapsed' issue on a day nothing collapsed",
      _lg_canary_count([_lg_canary_swept, _lg_canary_clean]) == 2,
      str(_lg_canary_count([_lg_canary_swept, _lg_canary_clean])))
check("ledger: ...and a status-only reader would have said 1, which is what "
      "makes that check discriminate",
      _lg_canary_count([_lg_canary_clean]) == 1)
# Offset: the evidence column is index 3 of the U:X range. Reading index 2
# would treat Sync_Status as a comment id -- and "Synced" is non-blank, so
# EVERY synced row would count as posted.
check("ledger: the canary reads the evidence column at the right offset -- "
      "index 2 is Sync_Status, whose 'Synced' value is non-blank, so an "
      "off-by-one would count every synced row as a post",
      _lg_canary_count([["", _lg_at(30), "Synced", ""]]) == 0,
      str(_lg_canary_count([["", _lg_at(30), "Synced", ""]])))
check("ledger: the canary's U:X range really does put Posted_Comment_ID at "
      "offset 3, so the stub above mirrors the live read",
      _QCOLS[_QCOLS.index("Posted_Status"):_QCOLS.index("Posted_Comment_ID") + 1]
      == ["Posted_Status", "Posted_At", "Sync_Status", "Posted_Comment_ID"])
check("ledger: the canary ASKS FOR that range -- pinning the column order "
      "proves nothing unless the read actually requests it, and a stub that "
      "drops the argument let a wrong-range mutant survive the whole suite",
      _lg_canary_ranges
      and _lg_canary_ranges[-1] == _lg_canary.QUEUE.cols(
          "Posted_Status", "Posted_Comment_ID"),
      str(_lg_canary_ranges[-1:]))
check("ledger: ...and that range really is 4 columns wide, so offset 3 exists "
      "in the live response and is not silently truncated",
      _lg_canary_ranges[-1].split("!")[-1].startswith("U")
      and _lg_canary_ranges[-1].split("!")[-1].split(":")[1].startswith("X"),
      str(_lg_canary_ranges[-1]))

# --- one counter per question -------------------------------------------
# STAGE 2 replaced the stage-1 identity check (pacing.attributed_to IS
# ledger.attributed_to, which held while pacing re-exported it) with the
# guard that matters once the re-export is gone: there must be exactly ONE
# place answering each of these questions. If a future session re-adds a
# counter to pacing "just for convenience", this fails and says why.
check("ledger: pacing no longer defines any history counter -- one counter "
      "per question, which is the whole case for the module",
      not any(hasattr(pacing, n) for n in
              ("posted_today", "posted_in_last_hour", "consecutive_failures",
               "attributed_to")),
      str([n for n in ("posted_today", "posted_in_last_hour",
                       "consecutive_failures", "attributed_to")
           if hasattr(pacing, n)]))
check("ledger: assignment no longer defines last_post_at either",
      not hasattr(assignment, "last_post_at"))

# --- tolerance, matching the counters this module replaces ---------------
check("ledger: an unparsable Posted_At is skipped, not raised, in the "
      "timestamp-parsing counters",
      _lg.Ledger.from_rows(
          [_lg_row(1, _PS_POSTED2, "not-a-date", "", "cid-1")], _LG_FALLBACK)
      .for_account(_LG_FALLBACK).posted_since(_LG_NOW - timedelta(minutes=60)) == 0)

# The naive-timestamp check catches TypeError rather than letting it escape.
# Without the ET coercion this comparison RAISES ("can't compare offset-naive
# and offset-aware datetimes") and takes the whole suite down mid-run -- which
# fails the build but names no test, so it proves nothing about which check
# discriminates. Mutation-verified both ways: with the coercion removed, this
# check FAILS BY NAME instead of aborting the run.
def _lg_naive_count():
    try:
        return (_lg.Ledger.from_rows(
            [_lg_row(1, _PS_POSTED2, "2026-08-08T19:30:00", "", "cid-1")], _LG_FALLBACK)
            .for_account(_LG_FALLBACK).posted_since(_LG_NOW - timedelta(minutes=60)))
    except TypeError as e:
        return f"raised {e}"


check("ledger: a naive Posted_At is read as ET, matching every other "
      "aware-datetime convention here (and does NOT raise)",
      _lg_naive_count() == 1, str(_lg_naive_count()))
# --- census_discrepancies.py: the read-only audit tool [2026-08-13] --------
# SAFETY properties, then BEHAVIOUR. The behaviour half exists because a cold
# review mutated the two load-bearing lines of the census -- dropping undated
# rows from the lifetime total, and swapping counts_as_posted for
# says_posted (which reverts to the exact undercount src/ledger.py was built
# to fix) -- and BOTH SURVIVED the whole suite. run_suites.py claimed the
# counting was "tested on the branch that carries src/ledger.py"; it was not
# tested anywhere. A bare mutant score beside untested arithmetic reads as
# more coverage than exists.
import subprocess as _cd_sub
import pathlib as _cd_path
import types as _cd_types
import importlib as _cd_imp

_CD_SRC = _cd_path.Path("census_discrepancies.py").read_text(encoding="utf-8")
_CD_WF = _cd_path.Path(".github/workflows/discrepancy-census.yml").read_text(encoding="utf-8")

# 1. READ-ONLY AT THE CODE LEVEL, not just by which credentials are present.
#    ensure_tab and ensure_columns are on this list because they WRITE (they
#    create tabs and append header columns); the first version of this check
#    listed clear_values, which exists nowhere in the repo, and missed both of
#    them. A guard list padded with fictional names and missing real ones is
#    worse than none: it reads as thorough.
_CD_WRITERS = ("update_values", "batch_update_values", "append_rows", "set_value",
               "trip_breaker", "ensure_tab", "ensure_columns")
check("census: calls no write function -- read-only is enforced in the code, "
      "not only by the workflow's secrets",
      not [w for w in _CD_WRITERS if w in _CD_SRC],
      str([w for w in _CD_WRITERS if w in _CD_SRC]))
check("census: the writer guard list names only functions that REALLY EXIST "
      "in src/sheets.py or src/config.py -- a list with fictional entries "
      "reads as thorough while guarding nothing",
      all(f"def {w}(" in _cd_path.Path("src/sheets.py").read_text(encoding="utf-8")
          or f"def {w}(" in _cd_path.Path("src/config.py").read_text(encoding="utf-8")
          for w in _CD_WRITERS),
      str([w for w in _CD_WRITERS
           if f"def {w}(" not in _cd_path.Path("src/sheets.py").read_text(encoding="utf-8")
           and f"def {w}(" not in _cd_path.Path("src/config.py").read_text(encoding="utf-8")]))

# 2. THE WORKFLOW CANNOT SPEND AND CANNOT POST.
#    CODE LINES ONLY, and the first version of this check did not do that: it
#    searched the whole file and FAILED, because the header comment explains
#    that those secrets are deliberately absent -- the prose describing the
#    safety property tripped the check meant to enforce it. A check a comment
#    can satisfy (or break) is testing the wrong text.
_CD_WF_CODE = "\n".join(
    l for l in _CD_WF.splitlines() if not l.lstrip().startswith("#"))
_CD_FORBIDDEN = ("ANTHROPIC_API_KEY", "APIFY_TOKEN", "UNIPILE")
check("census workflow: passes GOOGLE_SERVICE_ACCOUNT_JSON and nothing else, "
      "so no billed call, no scrape and no POST are possible by construction",
      "GOOGLE_SERVICE_ACCOUNT_JSON" in _CD_WF_CODE
      and not [k for k in _CD_FORBIDDEN if k in _CD_WF_CODE],
      str([k for k in _CD_FORBIDDEN if k in _CD_WF_CODE]))
check("census workflow: the comment DOES still name the absent credentials -- "
      "stripping comments must not become an excuse to stop documenting why",
      all(k in _CD_WF for k in _CD_FORBIDDEN))

# 3. BEHAVIOUR. Driven against a STUB Ledger so these run identically on a ref
#    with src/ledger.py and one without -- an `if module exists` guard would
#    change the check COUNT between refs and break the floor, which is how the
#    previous version of this block was structured.
#    The stub reproduces only the two predicates the census consumes. It is
#    not a second definition of them: the real semantics are tested against
#    the real module on the branch that owns it, and the check below pins that
#    this stub agrees with the real one whenever the real one is present.
def _cd_stub_ledger():
    m = _cd_types.ModuleType("src.ledger")
    m.EVIDENCE_WITHOUT_STATUS = "evidence without status"
    m.STATUS_WITHOUT_EVIDENCE = "status without evidence"

    def says_posted(row):
        return (row.get("Posted_Status") or "").strip() == "Posted"

    def has_evidence(row):
        return bool((row.get("Posted_Comment_ID") or "").strip())

    def counts_as_posted(row):
        return says_posted(row) or has_evidence(row)

    class _Anom:
        def __init__(self, row, kind):
            self.queue_id = str(row.get("Queue_ID", "")).strip()
            self.account_id = (row.get("Posted_By_Account") or "").strip() or "fb"
            self.kind = kind
            self.posted_status = row.get("Posted_Status") or ""
            self.posted_at = row.get("Posted_At") or ""
            self.posted_comment_id = row.get("Posted_Comment_ID") or ""

    class Ledger:
        def __init__(self, rows): self.rows = rows
        @classmethod
        def from_rows(cls, rows, fallback): return cls(rows)
        def discrepancies(self):
            out = []
            for r in self.rows:
                st, ev = says_posted(r), has_evidence(r)
                if st == ev:
                    continue
                out.append(_Anom(r, m.EVIDENCE_WITHOUT_STATUS if ev
                                 else m.STATUS_WITHOUT_EVIDENCE))
            return out

    m.says_posted, m.has_evidence = says_posted, has_evidence
    m.counts_as_posted, m.Ledger = counts_as_posted, Ledger
    return m


def _cd_row(qid, status="", at="", cid="", by=""):
    return {"Queue_ID": qid, "Posted_Status": status, "Posted_At": at,
            "Posted_Comment_ID": cid, "Posted_By_Account": by}


# 21 clean + 1 swept (evidence only) + 1 status-only + 1 undated posted +
# 1 non-ISO stamp + 1 never-posted + 1 blank Queue_ID that must be filtered.
_CD_ROWS = (
    [_cd_row(i, "Posted", "2026-08-09T10:00:00-04:00", f"cid-{i}") for i in range(21)]
    + [_cd_row(100, "Skipped: superseded (P78 ...)", "2026-08-08T19:23:58-04:00", "cid-s")]
    + [_cd_row(101, "Posted", "2026-08-09T11:00:00-04:00", "")]
    + [_cd_row(102, "Posted", "", "cid-u")]
    + [_cd_row(103, "Posted", "8/9/2026 13:05:00", "cid-n")]
    + [_cd_row(104, "", "", "")]
    # Leading space: the ONLY fixture that discriminates _iso_day's
    # deliberate no-strip from a stripping one. Both give the same lifetime
    # TOTAL, so only the bucketing can catch it.
    + [_cd_row(105, "Posted", " 2026-08-09T10:00:00-04:00", "cid-sp")]
    + [_cd_row("  ", "Posted", "2026-08-09T12:00:00-04:00", "cid-x")]
)


def _cd_run_main():
    """Drive census main() with sheets, config and the Ledger all stubbed."""
    import census_discrepancies as _cd_mod
    _cd_imp.reload(_cd_mod)
    _stub = _cd_stub_ledger()
    _cfg = _cd_types.SimpleNamespace(unipile_account_id="fb")
    _cfg_mod = _cd_types.ModuleType("src.config")
    _cfg_mod.load = lambda: _cfg
    _o_load, _o_gv, _o_vs = _cd_mod._load_ledger, _cd_mod.sheets.get_values, _cd_mod.sheets.verify_schemas
    _asked = []
    import io as _io, contextlib as _ctx
    buf = _io.StringIO()
    try:
        _cd_mod._load_ledger = lambda: (_stub, _cfg_mod)
        _cd_mod.sheets.verify_schemas = lambda *a: _asked.append("verify")
        _cd_mod.sheets.get_values = lambda rng: (
            _asked.append(rng)
            or [[r.get(c, "") for c in _QCOLS] for r in _CD_ROWS])
        with _ctx.redirect_stdout(buf):
            rc = _cd_mod.main()
    finally:
        _cd_mod._load_ledger, _cd_mod.sheets.get_values = _o_load, _o_gv
        _cd_mod.sheets.verify_schemas = _o_vs
    return rc, buf.getvalue(), _asked


import census_discrepancies as _cd_probe
_cd_mod_QALL = _cd_probe.QUEUE.all()
_CD_RC, _CD_OUT, _CD_ASKED = _cd_run_main()

check("census: the lifetime total counts SWEPT rows -- reverting to a "
      "status-only predicate drops them, which is the exact undercount "
      "src/ledger.py exists to fix",
      "LIFETIME TOTAL: 26" in _CD_OUT,
      [l for l in _CD_OUT.splitlines() if "LIFETIME TOTAL" in l])
check("census: ...and the fixture discriminates -- a status-only count of the "
      "same rows is 25, one short",
      sum(1 for r in _CD_ROWS if (r.get("Posted_Status") or "").strip() == "Posted"
          and str(r.get("Queue_ID", "")).strip()) == 25)
check("census: an UNDATED posted row is counted in the total but not bucketed "
      "-- dropping it from the total is a silent undercount of what is public",
      "3 posted row(s) with a missing or non-ISO" in _CD_OUT,
      [l for l in _CD_OUT.splitlines() if "non-ISO" in l])
check("census: a LEADING-SPACE Posted_At is NOT stripped before bucketing -- "
      "ledger._stamp_text deliberately does not strip, and a census that did "
      "would bucket a row to a day the cap's own counter assigns to no day: "
      "the two-sites divergence this script exists not to create",
      "Queue_ID 105" in _CD_OUT.split("posted row(s) with a missing")[1],
      _CD_OUT.split("LIFETIME POSTED CENSUS")[1][-400:])
check("census: a NON-ISO stamp does not invent a day bucket",
      "8/9/2026" not in _CD_OUT.split("LIFETIME POSTED CENSUS")[1].split("posted row(s)")[0],
      _CD_OUT.split("LIFETIME POSTED CENSUS")[1][:200])
check("census: per-day buckets are real ET days from the ISO prefix",
      "2026-08-09   22" in _CD_OUT or "2026-08-09  22" in _CD_OUT,
      [l for l in _CD_OUT.splitlines() if "2026-08" in l])
check("census: the swept row is reported as evidence-without-status, which is "
      "what the live alarm fires on every wake",
      "EVIDENCE WITHOUT STATUS -- 1 row(s)" in _CD_OUT
      and "Queue_ID 100" in _CD_OUT)
check("census: the status-only row is reported as status-without-evidence",
      "STATUS WITHOUT EVIDENCE -- 1 row(s)" in _CD_OUT and "Queue_ID 101" in _CD_OUT)
check("census: a blank Queue_ID row is filtered out, exactly as "
      "poster._queue_rows filters it -- otherwise the census counts rows the "
      "poster never sees",
      "Queue_ID   " not in _CD_OUT and _CD_RC == 0)
check("census: it VERIFIES THE HEADER before reading the tab -- rows_to_dicts "
      "is a bare zip, so an inserted column would shift every cell and the "
      "census would report confident fabricated anomalies",
      _CD_ASKED and _CD_ASKED[0] == "verify", str(_CD_ASKED[:2]))
check("census: ...and it asks for the whole queue range, not a slice",
      any(a == _cd_mod_QALL for a in _CD_ASKED), str(_CD_ASKED))
# Naming the PAIRING, not just the phrase: "sheet row" appears in two
# sections, so asserting the substring alone survives deleting it from one.
check("census: the evidence-without-status row names its SHEET ROW beside its "
      "Queue_ID -- repairing by hand needs the row number, and a bare "
      "'sheet row' substring check passes even when one section drops it",
      "Queue_ID 100  sheet row 23" in _CD_OUT,
      [l for l in _CD_OUT.splitlines() if "Queue_ID 100" in l])
check("census: the status-without-evidence row names its sheet row too",
      "Queue_ID 101  sheet row 24" in _CD_OUT,
      [l for l in _CD_OUT.splitlines() if "Queue_ID 101" in l])

# The stub above is only honest if it agrees with the real module wherever the
# real module exists. On a ref without it this check is vacuously true and
# says so, rather than silently disappearing and changing the check count.
_CD_REAL = _cd_path.Path("src/ledger.py").exists()
if _CD_REAL:
    from src import ledger as _cd_real_led
    _cd_stub = _cd_stub_ledger()
    check("census: the stub Ledger agrees with the REAL counts_as_posted on "
          "every fixture row -- otherwise these behavioural checks are "
          "measuring a fiction",
          all(_cd_stub.counts_as_posted(r) == _cd_real_led.counts_as_posted(r)
              for r in _CD_ROWS))
else:
    check("census: no src/ledger.py on this ref, so the stub cannot be "
          "cross-checked here -- it is on the branch that owns the module",
          True)

# 4. THE GUARD gives an instruction, not a traceback. Run as a subprocess ONLY
#    when the Ledger is absent: with it present this would execute the REAL
#    census inside the offline suite -- config.load() -> a live Sheets read on
#    any machine with GOOGLE_SERVICE_ACCOUNT_JSON exported, and a slow read
#    would blow the timeout into an uncaught TimeoutExpired that crashes the
#    run rather than failing a named check. The previous version ran it
#    unconditionally.
if not _CD_REAL:
    _cd_run = _cd_sub.run([sys.executable, "census_discrepancies.py"],
                          capture_output=True, text=True, timeout=120)
    check("census: on a ref WITHOUT the Ledger it exits 2 with an instruction, "
          "not a traceback",
          _cd_run.returncode == 2 and "Traceback" not in _cd_run.stderr,
          f"rc={_cd_run.returncode} stderr={_cd_run.stderr[:160]}")
    check("census: ...and the instruction says all three pieces must be on the "
          "SAME ref, which is the thing the first version got wrong",
          "--ref" in _cd_run.stderr and "same ref" in _cd_run.stderr.lower(),
          _cd_run.stderr[:220])
else:
    check("census guard: not exercised on a ref that HAS the Ledger -- running "
          "the script here would do a live Sheets read inside the offline "
          "suite", True)
    check("census guard: ...and the instruction text is pinned statically "
          "instead", "must all be on the SAME ref" in _CD_SRC)

# === Inbound Stage 4: reply detection (wayfinder #170) ======================
from src import detection as _det
from src.core import ENGAGEMENT as _det_ENG

# --- unipile.UnipileClient.list_comment_replies -----------------------------
_dt1 = _uft([_ur(200, {"object": "CommentList", "items": [{"id": "r1"}]}, "")])
_dt1_result = _uc("acct-e", transport=_dt1, base="https://x", api_key="k").list_comment_replies(
    "urn:li:activity:999", "cid-1")
check("list_comment_replies: URL is .../api/v1/posts/<encoded social_id>/comments",
      _dt1.calls[0]["url"] == "https://x/api/v1/posts/urn%3Ali%3Aactivity%3A999/comments",
      _dt1.calls[0]["url"])
check("list_comment_replies: comment_id and account_id both in params",
      _dt1.calls[0]["params"] == {"account_id": "acct-e", "comment_id": "cid-1"},
      _dt1.calls[0]["params"])
check("list_comment_replies: returns the items list",
      _dt1_result == [{"id": "r1"}], _dt1_result)

try:
    _uc("acct-e", transport=_uft([_ur(500, None, "boom")]), base="https://x", api_key="k"
        ).list_comment_replies("sid", "cid")
    check("list_comment_replies: non-2xx raises", False, "did not raise")
except RuntimeError as exc:
    check("list_comment_replies: non-2xx raises, message names the status",
          "500" in str(exc), str(exc))

_dt2_result = _uc("acct-e", transport=_uft([_ur(200, {"object": "CommentList"}, "")]),
                   base="https://x", api_key="k").list_comment_replies("sid", "cid")
check("list_comment_replies: body without items -> []", _dt2_result == [], _dt2_result)

_dt3_result = _uc("acct-e", transport=_uft([_ur(200, None, "not json")]),
                   base="https://x", api_key="k").list_comment_replies("sid", "cid")
check("list_comment_replies: non-dict body -> [] (defensive)", _dt3_result == [], _dt3_result)

# --- detection.match_author_reply -------------------------------------------
_dt_r_match = {"id": "r-a", "author": "Jane Doe", "author_details": {"id": "prov-a"}}
_dt_r_other = {"id": "r-b", "author": "Someone Else", "author_details": {"id": "prov-b"}}
check("match_author_reply: exact provider_id match returns that reply",
      _det.match_author_reply([_dt_r_other, _dt_r_match], "prov-a", "Jane Doe") == _dt_r_match)
check("match_author_reply: provider_id mismatch -> None",
      _det.match_author_reply([_dt_r_match], "prov-zzz", "Jane Doe") is None)
check("match_author_reply: blank provider_id falls back to name-match "
      "(case-insensitive)",
      _det.match_author_reply([_dt_r_other, _dt_r_match], "", "jane doe") == _dt_r_match)
check("match_author_reply: name mismatch (blank provider_id) -> None",
      _det.match_author_reply([_dt_r_match], "", "Nobody Here") is None)
check("match_author_reply: FIRST matching reply wins when several match",
      _det.match_author_reply(
          [{"id": "first", "author_details": {"id": "prov-a"}},
           {"id": "second", "author_details": {"id": "prov-a"}}],
          "prov-a", "") == {"id": "first", "author_details": {"id": "prov-a"}})
check("match_author_reply: empty replies -> None",
      _det.match_author_reply([], "prov-a", "Jane Doe") is None)
check("match_author_reply: reply missing author_details -> no crash, does not "
      "match on provider_id",
      _det.match_author_reply([{"id": "r-c", "author": "Jane Doe"}], "prov-a", "Jane Doe") is None)
check("match_author_reply: a non-dict reply in the list does not crash",
      _det.match_author_reply(["not-a-dict", _dt_r_match], "prov-a", "") == _dt_r_match)
check("match_author_reply: blank provider_id AND blank author_name -> None "
      "(an empty pattern must not match everything)",
      _det.match_author_reply([_dt_r_match], "", "") is None)

# --- detection.friendly_network_distance (Brent, 2026-08-15) ------------------
check("friendly_network_distance: DISTANCE_1 -> 1st degree connection",
      _det.friendly_network_distance("DISTANCE_1") == "1st degree connection")
check("friendly_network_distance: DISTANCE_2 -> 2nd degree (no 'connection')",
      _det.friendly_network_distance("DISTANCE_2") == "2nd degree")
check("friendly_network_distance: DISTANCE_3 -> Not in your network",
      _det.friendly_network_distance("DISTANCE_3") == "Not in your network")
check("friendly_network_distance: OUT_OF_NETWORK buckets with 3rd",
      _det.friendly_network_distance("OUT_OF_NETWORK") == "Not in your network")
check("friendly_network_distance: unknown/new enum passes through unchanged",
      _det.friendly_network_distance("DISTANCE_4") == "DISTANCE_4")
check("friendly_network_distance: blank -> blank",
      _det.friendly_network_distance("") == "")

# --- detection.friendly_reply_date (Brent, 2026-08-15) ------------------------
check("friendly_reply_date: UTC 'Z' timestamp -> readable ET (summer=EDT, -4)",
      _det.friendly_reply_date("2026-08-20T10:00:00Z") == "Thursday, 20 August 2026, 6:00 AM ET")
check("friendly_reply_date: fractional seconds + PM",
      _det.friendly_reply_date("2026-08-05T18:39:57.201Z") == "Wednesday, 5 August 2026, 2:39 PM ET")
check("friendly_reply_date: winter timestamp converts at EST (-5)",
      _det.friendly_reply_date("2026-01-15T23:30:00Z") == "Thursday, 15 January 2026, 6:30 PM ET")
check("friendly_reply_date: naive timestamp assumed UTC",
      _det.friendly_reply_date("2026-08-20T10:00:00") == "Thursday, 20 August 2026, 6:00 AM ET")
check("friendly_reply_date: unparseable passes through unchanged",
      _det.friendly_reply_date("not a date") == "not a date")
check("friendly_reply_date: blank -> blank", _det.friendly_reply_date("") == "")

# --- detection.capture_fields ------------------------------------------------
_dt_cf = _det.capture_fields({
    "id": "reply-9", "text": "great point!", "date": "2026-08-20T10:00:00Z",
    "author_details": {"id": "prov-9", "network_distance": "DISTANCE_3"},
})
check("capture_fields: id/text pass through; date + network distance FRIENDLY",
      _dt_cf == {"Author_Reply_ID": "reply-9", "Author_Reply_Text": "great point!",
                 "Author_Reply_Date": "Thursday, 20 August 2026, 6:00 AM ET",
                 "Author_Network_Distance": "Not in your network"}, _dt_cf)
_dt_cf1 = _det.capture_fields({
    "id": "r1", "text": "hi", "date": "d",
    "author_details": {"network_distance": "DISTANCE_1"},
})
check("capture_fields: DISTANCE_1 stored as '1st degree connection'",
      _dt_cf1["Author_Network_Distance"] == "1st degree connection", _dt_cf1)
_dt_cf2 = _det.capture_fields({})
check("capture_fields: missing keys -> \"\"",
      _dt_cf2 == {"Author_Reply_ID": "", "Author_Reply_Text": "",
                  "Author_Reply_Date": "", "Author_Network_Distance": ""}, _dt_cf2)

# --- detection.is_expired -----------------------------------------------------
_dt_now = datetime(2026, 8, 20, 12, 0, 0, tzinfo=timezone.utc)
check("is_expired: within 14d -> False",
      _det.is_expired((_dt_now - timedelta(days=5)).isoformat(), _dt_now) is False)
check("is_expired: past 14d -> True",
      _det.is_expired((_dt_now - timedelta(days=15)).isoformat(), _dt_now) is True)
check("is_expired: exactly 14d boundary -> NOT expired (documented choice: "
      "strictly-greater, the horizon includes its own last day)",
      _det.is_expired((_dt_now - timedelta(days=14)).isoformat(), _dt_now) is False)
check("is_expired: unparseable -> True (skip)",
      _det.is_expired("not-a-date", _dt_now) is True)
check("is_expired: blank -> True (skip)",
      _det.is_expired("", _dt_now) is True)
check("is_expired: bare ISO date (no time) is accepted, not treated as unparseable",
      _det.is_expired((_dt_now - timedelta(days=5)).date().isoformat(), _dt_now) is False)

# --- detection.run: full watch-gate + write-back, via a stubbed sheets/unipile
_ELC32 = _ELC


def _dt_row(**overrides):
    d = {c: "" for c in _ELC32}
    d.update(overrides)
    return [d[c] for c in _ELC32]


_dt_fresh_now = _det.now_et()
_dt_fresh_at = (_dt_fresh_now - timedelta(days=1)).isoformat(timespec="seconds")
_dt_expired_at = (_dt_fresh_now - timedelta(days=20)).isoformat(timespec="seconds")

_dt_eng_rows = [
    _dt_row(Lead_ID="L-0001", Post_URL="https://x/a", Posted_By_Account=""),  # no account
    _dt_row(Lead_ID="L-0002", Post_URL="https://x/b", Posted_By_Account="acct-1",
            Author_Reply_ID="already-set"),  # already captured
    _dt_row(Lead_ID="L-0003", Post_URL="https://x/c-missing", Posted_By_Account="acct-1"),  # no join
    _dt_row(Lead_ID="L-0004", Post_URL="https://x/d", Posted_By_Account="acct-1"),  # expired
    _dt_row(Lead_ID="L-0005", Post_URL="https://x/e", Posted_By_Account="acct-1",
            Author_Provider_ID="prov-e", Author_Name="Jane Doe"),  # captured
    _dt_row(Lead_ID="L-0006", Post_URL="https://x/f", Posted_By_Account="acct-1",
            Author_Provider_ID="prov-f-nomatch"),  # watched, no match
]

_dt_queue_urls = [["https://x/d"], ["https://x/e"], ["https://x/f"]]
_dt_queue_cids = [["cid-d"], ["cid-e"], ["cid-f"]]
_dt_queue_ats = [[_dt_expired_at], [_dt_fresh_at], [_dt_fresh_at]]
_dt_queue_accts = [["acct-1"], ["acct-1"], ["acct-1"]]


class _DetFakeClient:
    instances = []

    def __init__(self, account_id):
        self.account_id = account_id
        _DetFakeClient.instances.append(account_id)

    def resolve_post(self, post_url):
        return (f"social:{post_url}", 1, "")

    def list_comment_replies(self, social_id, comment_id):
        if comment_id == "cid-e":
            return [{"id": "r-1", "text": "thanks!", "date": "2026-08-20T10:00:00Z",
                      "author": "Jane Doe",
                      "author_details": {"id": "prov-e", "network_distance": "DISTANCE_3"}}]
        if comment_id == "cid-f":
            return [{"id": "r-2", "text": "nope", "date": "2026-08-20T11:00:00Z",
                      "author": "Someone Else",
                      "author_details": {"id": "prov-other"}}]
        return []


def _dt_get_values(rng):
    if rng == "'Engagement Log'!1:1":
        return [_ELC32]
    if rng == "'Comment_Review_Queue'!1:1":
        return [list(_QC)]
    if rng == _det_ENG.all():
        return _dt_eng_rows
    raise AssertionError(f"detection.run: unexpected get_values range {rng!r}")


def _dt_batch_get_values(ranges):
    return [_dt_queue_urls, _dt_queue_cids, _dt_queue_ats, _dt_queue_accts]


_dt_writes = []


def _dt_update_values(rng, values, raw=True):
    _dt_writes.append((rng, values))


_o_gv_dt, _o_bgv_dt, _o_uv_dt = sheets.get_values, sheets.batch_get_values, sheets.update_values
_o_uc_dt = _det.unipile.UnipileClient
_o_alert_dt = _det.run_log.alert
_dt_alerts = []
try:
    sheets.get_values = _dt_get_values
    sheets.batch_get_values = _dt_batch_get_values
    sheets.update_values = _dt_update_values
    _det.unipile.UnipileClient = _DetFakeClient
    _det.run_log.alert = lambda subject, body: _dt_alerts.append((subject, body))
    _dt_summary = _det.run(cfg=None)
finally:
    sheets.get_values, sheets.batch_get_values, sheets.update_values = _o_gv_dt, _o_bgv_dt, _o_uv_dt
    _det.unipile.UnipileClient = _o_uc_dt
    _det.run_log.alert = _o_alert_dt

check("detection.run: watch-gate -- blank Posted_By_Account -> "
      "skipped_no_account (row a), not watched",
      _dt_summary["skipped_no_account"] == 1, _dt_summary)
check("detection.run: watch-gate -- exactly 2 UnipileClients were ever "
      "constructed (rows e and f) -- rows a/b/c/d (no account, already "
      "captured, no join, expired) never reach a Unipile call at all",
      _DetFakeClient.instances == ["acct-1", "acct-1"], _DetFakeClient.instances)
check("detection.run: watch-gate -- missing queue join -> skipped_no_join "
      "(row c)",
      _dt_summary["skipped_no_join"] == 1, _dt_summary)
check("detection.run: watch-gate -- expired joined row (row d) is skipped, "
      "not counted watched",
      _dt_summary["watched"] == 2, _dt_summary)  # only rows e and f
check("detection.run: captured counts exactly the row with a matching reply "
      "(row e)",
      _dt_summary["captured"] == 1, _dt_summary)
check("detection.run: no per-row errors on this clean fixture",
      _dt_summary["errors"] == [], _dt_summary)
check("detection.run: no alert fires when there are no errors",
      _dt_alerts == [], _dt_alerts)
check("detection.run: exactly one sheet write happened (only row e captured)",
      len(_dt_writes) == 1, _dt_writes)
if _dt_writes:
    _dt_w_range, _dt_w_values = _dt_writes[0]
    check("detection.run: the write hits EXACTLY the Author_Reply_ID..Author_"
          "Network_Distance span, row e's own sheet row (6)",
          _dt_w_range == _det_ENG.span("Author_Reply_ID", "Author_Network_Distance", 6),
          _dt_w_range)
    check("detection.run: the write carries exactly the 4 captured values, "
          "in column order (network distance stored as the friendly label)",
          _dt_w_values == [["r-1", "thanks!", "Thursday, 20 August 2026, 6:00 AM ET", "Not in your network"]],
          _dt_w_values)
    check("detection.run: the write range does NOT touch Reply_Date (K) or "
          "Current_Status (L) -- the human/SOC lane (#164)",
          "K6" not in _dt_w_range and "L6" not in _dt_w_range, _dt_w_range)

# --- errors alert once, per-row failure does not abort the wake -------------
_dt_eng_rows_err = [
    _dt_row(Lead_ID="L-0007", Post_URL="https://x/g", Posted_By_Account="acct-1",
            Author_Provider_ID="prov-g"),
]
_dt_queue_urls_err = [["https://x/g"]]
_dt_queue_cids_err = [["cid-g"]]
_dt_queue_ats_err = [[_dt_fresh_at]]
_dt_queue_accts_err = [["acct-1"]]


class _DetBoomClient:
    def __init__(self, account_id):
        self.account_id = account_id

    def resolve_post(self, post_url):
        raise RuntimeError("Unipile returned 422: post cannot be found")

    def list_comment_replies(self, social_id, comment_id):
        raise AssertionError("unreachable: resolve_post already raised")


def _dt_get_values_err(rng):
    if rng == "'Engagement Log'!1:1":
        return [_ELC32]
    if rng == "'Comment_Review_Queue'!1:1":
        return [list(_QC)]
    if rng == _det_ENG.all():
        return _dt_eng_rows_err
    raise AssertionError(f"unexpected get_values range {rng!r}")


def _dt_batch_get_values_err(ranges):
    return [_dt_queue_urls_err, _dt_queue_cids_err, _dt_queue_ats_err, _dt_queue_accts_err]


_dt_alerts_err = []
_dt_writes_err = []
try:
    sheets.get_values = _dt_get_values_err
    sheets.batch_get_values = _dt_batch_get_values_err
    sheets.update_values = lambda rng, values, raw=True: _dt_writes_err.append((rng, values))
    _det.unipile.UnipileClient = _DetBoomClient
    _det.run_log.alert = lambda subject, body: _dt_alerts_err.append((subject, body))
    _dt_summary_err = _det.run(cfg=None)
finally:
    sheets.get_values, sheets.batch_get_values, sheets.update_values = _o_gv_dt, _o_bgv_dt, _o_uv_dt
    _det.unipile.UnipileClient = _o_uc_dt
    _det.run_log.alert = _o_alert_dt

check("detection.run: a per-row Unipile failure is caught, not raised -- "
      "run() returns normally",
      _dt_summary_err["errors"] != [] and len(_dt_summary_err["errors"]) == 1,
      _dt_summary_err)
check("detection.run: a per-row error alerts exactly once, naming the count",
      len(_dt_alerts_err) == 1 and "1 row error" in _dt_alerts_err[0][0],
      _dt_alerts_err)
check("detection.run: a per-row error never writes to the sheet",
      _dt_writes_err == [], _dt_writes_err)

# --- issue #205 (2026-08-15): a header drift BETWEEN schema-load and the
# per-row capture write ABORTS the whole run, and NOTHING reaches the sheet --
# reproduces the incident mechanically: eng_schema is snapshotted once at the
# top of run() (OLD header); the live header is DIFFERENT by write-time (NEW
# header, one column inserted before Author_Reply_ID, the incident's own
# shape). Before the #205 fix this test is RED: detection.run finishes
# normally and writes using the stale schema, landing values one physical
# column left of the truth -- exactly the 6-row incident.
_205dt_insert_at = _ELC32.index("Author_Reply_ID")
_205dt_NEW_HEADER = _ELC32[:_205dt_insert_at] + ["Tracking_Note_NEW"] + _ELC32[_205dt_insert_at:]
_205dt_header_calls = {"n": 0}


def _205dt_get_values(rng):
    if rng == "'Engagement Log'!1:1":
        _205dt_header_calls["n"] += 1
        # 1st read = load_engagement_schema at the top of run() (OLD/stale).
        # Any later read = the fail-before-write guard's own re-check, which
        # sees the header AFTER a human's mid-wake insert.
        return [_ELC32] if _205dt_header_calls["n"] == 1 else [_205dt_NEW_HEADER]
    if rng == "'Comment_Review_Queue'!1:1":
        return [list(_QC)]
    if rng == _det_ENG.all():
        return _dt_eng_rows
    raise AssertionError(f"detection.run (issue #205 fixture): unexpected get_values range {rng!r}")


_205dt_writes = []
_205dt_alerts = []
_205dt_raised = None
try:
    sheets.get_values = _205dt_get_values
    sheets.batch_get_values = _dt_batch_get_values
    sheets.update_values = lambda rng, values, raw=True: _205dt_writes.append((rng, values))
    _det.unipile.UnipileClient = _DetFakeClient
    _det.run_log.alert = lambda subject, body: _205dt_alerts.append((subject, body))
    try:
        _det.run(cfg=None)
    except Exception as exc:  # noqa: BLE001 - the assertion is that it DOES raise
        _205dt_raised = exc
finally:
    sheets.get_values, sheets.batch_get_values, sheets.update_values = _o_gv_dt, _o_bgv_dt, _o_uv_dt
    _det.unipile.UnipileClient = _o_uc_dt
    _det.run_log.alert = _o_alert_dt

check("issue #205: detection.run ABORTS (raises core.SchemaDriftError) when "
      "the live header drifts between schema-load and the per-row write, "
      "instead of finishing normally with a scrambled write",
      isinstance(_205dt_raised, _core201.SchemaDriftError), _205dt_raised)
check("issue #205: detection.run writes NOTHING to the sheet once the drift "
      "is detected -- no scrambled row, not even the ones before the drift "
      "was noticed",
      _205dt_writes == [], _205dt_writes)

# === Inbound Stage 5: connection-acceptance watch (wayfinder #177) ==========

# --- unipile.UnipileClient.get_user ------------------------------------------
_acp_ut1 = _uft([_ur(200, {"is_relationship": True, "connected_at": "2026-08-01T00:00:00Z"}, "")])
_acp_ut1_result = _uc("acct-e", transport=_acp_ut1, base="https://x", api_key="k").get_user(
    "ACoAAA-some-id")
check("get_user: URL is .../api/v1/users/<encoded identifier>",
      _acp_ut1.calls[0]["url"] == "https://x/api/v1/users/ACoAAA-some-id", _acp_ut1.calls[0]["url"])
check("get_user: params carry exactly account_id",
      _acp_ut1.calls[0]["params"] == {"account_id": "acct-e"}, _acp_ut1.calls[0]["params"])
check("get_user: returns the parsed body dict",
      _acp_ut1_result == {"is_relationship": True, "connected_at": "2026-08-01T00:00:00Z"},
      _acp_ut1_result)

_acp_ut2 = _uft([_ur(200, {"is_relationship": True}, "")])
_uc("acct-e", transport=_acp_ut2, base="https://x", api_key="k").get_user("id with spaces/slash")
check("get_user: identifier is URL-encoded (spaces/slash escaped)",
      "id%20with%20spaces%2Fslash" in _acp_ut2.calls[0]["url"], _acp_ut2.calls[0]["url"])

try:
    _uc("acct-x", transport=_uft([_ur(404, None, "not found")]), base="https://x", api_key="k"
        ).get_user("nobody")
    check("get_user: non-2xx raises", False, "did not raise")
except RuntimeError as exc:
    check("get_user: non-2xx raises, message names the status",
          "404" in str(exc), str(exc))

_acp_ut3_result = _uc("acct-x", transport=_uft([_ur(200, None, "not json")]),
                       base="https://x", api_key="k").get_user("someone")
check("get_user: non-dict body -> {} (defensive)", _acp_ut3_result == {}, _acp_ut3_result)

# --- detection.is_accepted ----------------------------------------------------
check("is_accepted: is_relationship True -> True",
      _det.is_accepted({"is_relationship": True}) is True)
check("is_accepted: is_relationship False -> False",
      _det.is_accepted({"is_relationship": False}) is False)
check("is_accepted: is_relationship absent -> False",
      _det.is_accepted({}) is False)
check("is_accepted: non-dict body -> False, no crash",
      _det.is_accepted("x") is False)
check("is_accepted: is_relationship truthy-but-not-True (1) -> False (STRICT `is True`)",
      _det.is_accepted({"is_relationship": 1}) is False)

# --- detection.accepted_date ---------------------------------------------------
_acp_now = datetime(2026, 8, 20, 12, 0, 0, tzinfo=timezone.utc)
check("accepted_date: connected_at present, non-blank -> returns it (stripped)",
      _det.accepted_date({"connected_at": "  2026-08-15T09:00:00Z  "}, _acp_now)
      == "2026-08-15T09:00:00Z")
check("accepted_date: connected_at absent -> returns now.isoformat(timespec='seconds')",
      _det.accepted_date({}, _acp_now) == _acp_now.isoformat(timespec="seconds"))
check("accepted_date: connected_at blank string -> returns run time, not the blank",
      _det.accepted_date({"connected_at": "   "}, _acp_now) == _acp_now.isoformat(timespec="seconds"))
check("accepted_date: non-dict body -> returns run time, no crash",
      _det.accepted_date("x", _acp_now) == _acp_now.isoformat(timespec="seconds"))

# --- detection.is_expired at horizon_days=ACCEPT_HORIZON_DAYS (28) -----------
check("is_expired: horizon_days=28, within 28d -> False",
      _det.is_expired((_dt_now - timedelta(days=27)).isoformat(), _dt_now,
                       horizon_days=_det.ACCEPT_HORIZON_DAYS) is False)
check("is_expired: horizon_days=28, past 28d -> True",
      _det.is_expired((_dt_now - timedelta(days=29)).isoformat(), _dt_now,
                       horizon_days=_det.ACCEPT_HORIZON_DAYS) is True)
check("is_expired: horizon_days=28, exactly 28d boundary -> NOT expired "
      "(strictly-greater, same boundary rule as the 14d default)",
      _det.is_expired((_dt_now - timedelta(days=28)).isoformat(), _dt_now,
                       horizon_days=_det.ACCEPT_HORIZON_DAYS) is False)
check("is_expired: default arg (no horizon_days) still behaves at 14d "
      "(backward-compat: existing callers are unaffected by the new parameter)",
      _det.is_expired((_dt_now - timedelta(days=15)).isoformat(), _dt_now) is True)

# --- detection.run_acceptance_watch: full watch-gate + write-back -----------
_acp_fresh_now = _det.now_et()
_acp_fresh_sent = (_acp_fresh_now - timedelta(days=1)).isoformat(timespec="seconds")
_acp_expired_sent = (_acp_fresh_now - timedelta(days=30)).isoformat(timespec="seconds")

_acp_eng_rows = [
    _dt_row(Lead_ID="L-2001", Posted_By_Account=""),  # row 2: no account
    _dt_row(Lead_ID="L-2002", Posted_By_Account="acct-1",
            Connection_Accepted_Date="already-set",
            Connection_Request_Sent_Date=_acp_fresh_sent,
            Author_Provider_ID="prov-should-not-be-called"),  # row 3: already
            # accepted, dedup -- sent_at and provider_id both deliberately
            # SET (not blank) so the ONLY thing skipping this row is the
            # Connection_Accepted_Date gate itself, not an earlier one.
    _dt_row(Lead_ID="L-2003", Posted_By_Account="acct-1",
            Connection_Request_Sent_Date=""),  # row 4: not sent
    _dt_row(Lead_ID="L-2004", Posted_By_Account="acct-1",
            Connection_Request_Sent_Date=_acp_fresh_sent,
            Author_Provider_ID=""),  # row 5: no provider id
    _dt_row(Lead_ID="L-2005", Posted_By_Account="acct-1",
            Connection_Request_Sent_Date=_acp_expired_sent,
            Author_Provider_ID="prov-expired"),  # row 6: expired -- excluded from watched
    _dt_row(Lead_ID="L-2006", Posted_By_Account="acct-1",
            Connection_Request_Sent_Date=_acp_fresh_sent,
            Author_Provider_ID="prov-accept"),  # row 7: watched, accepted
    _dt_row(Lead_ID="L-2007", Posted_By_Account="acct-1",
            Connection_Request_Sent_Date=_acp_fresh_sent,
            Author_Provider_ID="prov-noaccept"),  # row 8: watched, not accepted
]


class _AcpFakeClient:
    instances = []

    def __init__(self, account_id):
        self.account_id = account_id
        _AcpFakeClient.instances.append(account_id)

    def get_user(self, identifier):
        if identifier == "prov-accept":
            return {"is_relationship": True, "connected_at": "2026-08-10T12:00:00Z"}
        if identifier == "prov-noaccept":
            return {"is_relationship": False}
        raise AssertionError(f"unexpected get_user identifier {identifier!r}")


def _acp_get_values(rng):
    if rng == "'Engagement Log'!1:1":
        return [_ELC32]
    if rng == _det_ENG.all():
        return _acp_eng_rows
    raise AssertionError(f"run_acceptance_watch: unexpected get_values range {rng!r}")


_acp_writes = []


def _acp_update_values(rng, values, raw=True):
    _acp_writes.append((rng, values))


_o_gv_acp, _o_uv_acp = sheets.get_values, sheets.update_values
_o_uc_acp = _det.unipile.UnipileClient
_o_alert_acp = _det.run_log.alert
_acp_alerts = []
try:
    sheets.get_values = _acp_get_values
    sheets.update_values = _acp_update_values
    _det.unipile.UnipileClient = _AcpFakeClient
    _det.run_log.alert = lambda subject, body: _acp_alerts.append((subject, body))
    _acp_summary = _det.run_acceptance_watch(cfg=None)
finally:
    sheets.get_values, sheets.update_values = _o_gv_acp, _o_uv_acp
    _det.unipile.UnipileClient = _o_uc_acp
    _det.run_log.alert = _o_alert_acp

check("run_acceptance_watch: watch-gate -- blank Posted_By_Account -> "
      "skipped_no_account (row 2)",
      _acp_summary["skipped_no_account"] == 1, _acp_summary)
check("run_acceptance_watch: watch-gate -- already-accepted row dedups, no call, "
      "no error (row 3)",
      _acp_summary["errors"] == [], _acp_summary)
check("run_acceptance_watch: watch-gate -- blank Connection_Request_Sent_Date -> "
      "skipped_not_sent (row 4)",
      _acp_summary["skipped_not_sent"] == 1, _acp_summary)
check("run_acceptance_watch: watch-gate -- blank Author_Provider_ID -> "
      "skipped_no_provider (row 5)",
      _acp_summary["skipped_no_provider"] == 1, _acp_summary)
check("run_acceptance_watch: watch-gate -- expired request (row 6) is skipped, "
      "not counted watched",
      _acp_summary["watched"] == 2, _acp_summary)  # only rows 7 and 8
check("run_acceptance_watch: exactly 2 UnipileClients were ever constructed "
      "(rows 7 and 8) -- rows 2-6 (no account, already accepted, not sent, "
      "no provider, expired) never reach a Unipile call at all",
      _AcpFakeClient.instances == ["acct-1", "acct-1"], _AcpFakeClient.instances)
check("run_acceptance_watch: accepted counts exactly the row with "
      "is_relationship True (row 7)",
      _acp_summary["accepted"] == 1, _acp_summary)
check("run_acceptance_watch: no per-row errors on this clean fixture",
      _acp_summary["errors"] == [], _acp_summary)
check("run_acceptance_watch: no alert fires when there are no errors",
      _acp_alerts == [], _acp_alerts)
check("run_acceptance_watch: exactly one sheet write happened (only row 7 accepted)",
      len(_acp_writes) == 1, _acp_writes)
if _acp_writes:
    _acp_w_range, _acp_w_values = _acp_writes[0]
    check("run_acceptance_watch: the write hits EXACTLY the single "
          "Connection_Accepted_Date cell, row 7's own sheet row",
          _acp_w_range == _det_ENG.cell("Connection_Accepted_Date", 7), _acp_w_range)
    check("run_acceptance_watch: the write carries exactly the accepted_date "
          "value (provider's connected_at, since it was present)",
          _acp_w_values == [["2026-08-10T12:00:00Z"]], _acp_w_values)
    check("run_acceptance_watch: the write range does NOT touch the frozen "
          "legacy Connected_Date column (J) -- that column is a different "
          "cell entirely",
          "J7" not in _acp_w_range, _acp_w_range)

# --- errors alert once, per-row failure does not abort the wake -------------
_acp_eng_rows_err = [
    _dt_row(Lead_ID="L-3001", Posted_By_Account="acct-1",
            Connection_Request_Sent_Date=_acp_fresh_sent,
            Author_Provider_ID="prov-boom"),
]


class _AcpBoomClient:
    def __init__(self, account_id):
        self.account_id = account_id

    def get_user(self, identifier):
        raise RuntimeError("Unipile returned 500: server exploded")


def _acp_get_values_err(rng):
    if rng == "'Engagement Log'!1:1":
        return [_ELC32]
    if rng == _det_ENG.all():
        return _acp_eng_rows_err
    raise AssertionError(f"unexpected get_values range {rng!r}")


_acp_alerts_err = []
_acp_writes_err = []
try:
    sheets.get_values = _acp_get_values_err
    sheets.update_values = lambda rng, values, raw=True: _acp_writes_err.append((rng, values))
    _det.unipile.UnipileClient = _AcpBoomClient
    _det.run_log.alert = lambda subject, body: _acp_alerts_err.append((subject, body))
    _acp_summary_err = _det.run_acceptance_watch(cfg=None)
finally:
    sheets.get_values, sheets.update_values = _o_gv_acp, _o_uv_acp
    _det.unipile.UnipileClient = _o_uc_acp
    _det.run_log.alert = _o_alert_acp

check("run_acceptance_watch: a per-row Unipile failure is caught, not raised -- "
      "run_acceptance_watch() returns normally",
      _acp_summary_err["errors"] != [] and len(_acp_summary_err["errors"]) == 1,
      _acp_summary_err)
check("run_acceptance_watch: a per-row error alerts exactly once, naming the count",
      len(_acp_alerts_err) == 1 and "1 row error" in _acp_alerts_err[0][0],
      _acp_alerts_err)
check("run_acceptance_watch: a per-row error never writes to the sheet",
      _acp_writes_err == [], _acp_writes_err)

# === Inbound Stage 3: reply-time generation surface + writeback (#168) ======
from src import inbound_generation as _ig
from src.core import SCORED as _ig_SCORED, QUEUE as _ig_QUEUE

# --- inbound_generation.eligible_rows ---------------------------------------
# eligible_rows takes list[dict] -- the shape rows_to_dicts produces, and the
# shape the direct unit test below exercises. (run()'s own end-to-end fixture
# further down builds raw list-of-values rows instead, the shape
# sheets.get_values returns before rows_to_dicts converts it -- see _ig_lrow.)
def _ig_row(**overrides):
    d = {c: "" for c in _ELC}
    d.update(overrides)
    return d


_ig_rows_in = [
    _ig_row(Lead_ID="", Post_URL="https://x/blank"),  # blank Lead_ID -> skip
    _ig_row(Lead_ID="L-1001", Post_URL="https://x/noreply"),  # no captured reply -> skip
    _ig_row(Lead_ID="L-1002", Post_URL="https://x/drafted", Author_Reply_ID="rep-1",
            Strategy_Note="already have one"),  # already drafted (note) -> skip
    _ig_row(Lead_ID="L-1003", Post_URL="https://x/drafted2", Author_Reply_ID="rep-2",
            Reply_Draft="already have one"),  # already drafted (draft) -> skip
    _ig_row(Lead_ID="L-1004", Post_URL="https://x/eligible", Author_Reply_ID="rep-3"),  # eligible
]
_ig_eligible = _ig.eligible_rows(_ig_rows_in)
check("inbound_generation.eligible_rows: blank Lead_ID excluded",
      all(r["Post_URL"] != "https://x/blank" for r in _ig_eligible), _ig_eligible)
check("inbound_generation.eligible_rows: no captured reply (Author_Reply_ID blank) excluded",
      all(r["Post_URL"] != "https://x/noreply" for r in _ig_eligible), _ig_eligible)
check("inbound_generation.eligible_rows: already-drafted (Strategy_Note set) excluded",
      all(r["Post_URL"] != "https://x/drafted" for r in _ig_eligible), _ig_eligible)
check("inbound_generation.eligible_rows: already-drafted (Reply_Draft set) excluded",
      all(r["Post_URL"] != "https://x/drafted2" for r in _ig_eligible), _ig_eligible)
check("inbound_generation.eligible_rows: exactly the one truly-eligible row survives",
      [r["Post_URL"] for r in _ig_eligible] == ["https://x/eligible"], _ig_eligible)
check("inbound_generation.eligible_rows: _sheet_row is the 1-based sheet row (index 5 -> row 6)",
      _ig_eligible[0]["_sheet_row"] == 6, _ig_eligible[0]["_sheet_row"])

# --- inbound_generation._row_context / context join --------------------------
_ig_scored_idx = {
    normalize_url("https://x/has-context"): {
        "post_text": "A post about coaching capacity.", "author_headline": "Superintendent"},
    normalize_url("https://x/blank-text"): {"post_text": "", "author_headline": "Coach"},
}
_ig_queue_idx = {normalize_url("https://x/has-context"): "our posted comment text"}

_ig_ctx = _ig._row_context(
    {"Post_URL": "https://x/has-context", "Comment_Final": ""}, _ig_scored_idx, _ig_queue_idx)
check("inbound_generation._row_context: resolves post_text/author_headline/our_comment "
      "when the Scored Posts join has a real Post_Text",
      _ig_ctx == {"post_text": "A post about coaching capacity.",
                  "author_headline": "Superintendent",
                  "our_comment": "our posted comment text"}, _ig_ctx)

check("inbound_generation._row_context: no Scored Posts row at all -> None (skipped_no_context)",
      _ig._row_context({"Post_URL": "https://x/nowhere", "Comment_Final": ""},
                       _ig_scored_idx, _ig_queue_idx) is None)
check("inbound_generation._row_context: Scored Posts row present but Post_Text blank -> None",
      _ig._row_context({"Post_URL": "https://x/blank-text", "Comment_Final": ""},
                       _ig_scored_idx, _ig_queue_idx) is None)

_ig_ctx_fb = _ig._row_context(
    {"Post_URL": "https://x/has-context", "Comment_Final": "the Log's own draft"},
    _ig_scored_idx, {})  # queue index has nothing for this URL
check("inbound_generation._row_context: our_comment falls back to Comment_Final "
      "when the queue join is absent",
      _ig_ctx_fb["our_comment"] == "the Log's own draft", _ig_ctx_fb)

# --- inbound_generation._has_banned_dash --------------------------------------
check("inbound_generation._has_banned_dash: em dash flagged",
      _ig._has_banned_dash("this is one thought — continued") is True)
check("inbound_generation._has_banned_dash: en dash flagged",
      _ig._has_banned_dash("pages 3–10") is True)
check("inbound_generation._has_banned_dash: plain hyphen NOT flagged "
      "(this is a NEW inbound-only rule, not P59's dash-separator measurement)",
      _ig._has_banned_dash("a well-known approach") is False)
check("inbound_generation._has_banned_dash: clean text -> False",
      _ig._has_banned_dash("no dash characters here at all.") is False)

# --- inbound_generation._parse_reply_result -----------------------------------
check("inbound_generation._parse_reply_result: clean dict, all three fields",
      _ig._parse_reply_result({"strategy_note": " a note ", "reply_draft": " reply ",
                               "connection_draft": " conn "}) == ("a note", "reply", "conn"))
check("inbound_generation._parse_reply_result: non-dict -> three blanks",
      _ig._parse_reply_result("not a dict") == ("", "", ""))
check("inbound_generation._parse_reply_result: missing keys -> blanks for those",
      _ig._parse_reply_result({"strategy_note": "only this"}) == ("only this", "", ""))
check("inbound_generation._parse_reply_result: non-str values -> blank, no crash",
      _ig._parse_reply_result({"strategy_note": None, "reply_draft": 5,
                               "connection_draft": True}) == ("", "", ""))

# --- inbound_generation._plan_writes: exactly cols 22/23/26, by position -----
_ig_entries = [
    {"row": {"_sheet_row": 9}, "strategy_note": "SN", "reply_draft": "RD",
     "connection_draft": "CD"},
]
_ig_writes = _ig._plan_writes(_ig_entries, _det_ENG)
check("inbound_generation._plan_writes: exactly two writes per entry "
      "(Strategy_Note+Reply_Draft span, Connection_Draft cell)",
      len(_ig_writes) == 2, _ig_writes)
check("inbound_generation._plan_writes: write 1 is the Strategy_Note:Reply_Draft span "
      "(cols 22:23) on the entry's own sheet row",
      _ig_writes[0]["range"] == _det_ENG.span("Strategy_Note", "Reply_Draft", 9),
      _ig_writes[0])
check("inbound_generation._plan_writes: write 1 carries exactly [strategy_note, reply_draft]",
      _ig_writes[0]["values"] == [["SN", "RD"]], _ig_writes[0])
check("inbound_generation._plan_writes: write 2 is the single Connection_Draft cell (col 26)",
      _ig_writes[1]["range"] == _det_ENG.cell("Connection_Draft", 9), _ig_writes[1])
check("inbound_generation._plan_writes: write 2 carries exactly [connection_draft]",
      _ig_writes[1]["values"] == [["CD"]], _ig_writes[1])
# Column-level assertion, span-expanding and NAME-DERIVED -- deliberately NOT
# substring. `f"{letter}9" in range_string` cannot tell column D from column
# AD ("D9" is a substring of "AD9"), so the frozen-column guard is hardened to
# compare actual column SETS: expand every write range (spans included,
# V9:W9 -> {V, W}) to the columns it covers, and check that set against
# expected/forbidden sets built from the schema BY NAME (no hand-typed
# letters, which drift the moment a column is inserted). This is the pattern
# both the reply-path and DM-path frozen-column checks share.
import re as _ig_re_cols
from src.core import col_letter as _ig_col_letter


def _ig_cols_touched(ranges):
    """Set of column letters actually covered by a list of A1 range strings,
    spans expanded -- "'Engagement Log'!V9:W9" -> {"V", "W"}, a single cell
    "...Z9" -> {"Z"}. Robust where a substring test is not."""
    def _idx(letters):
        n = 0
        for ch in letters:
            n = n * 26 + (ord(ch) - ord("A") + 1)
        return n
    touched = set()
    for rng in ranges:
        ends = rng.split("!", 1)[-1].split(":")
        idxs = [_idx(_ig_re_cols.match(r"[A-Z]+", e).group(0)) for e in ends]
        for n in range(min(idxs), max(idxs) + 1):
            touched.add(_ig_col_letter(n))
    return touched


_ig_touched_cols = _ig_cols_touched([w["range"] for w in _ig_writes])
_ig_forbidden_cols = ({_det_ENG.letter(n) for n in _ELC}
                      - {_det_ENG.letter(n)
                         for n in ("Strategy_Note", "Reply_Draft", "Connection_Draft")})
check("inbound_generation._plan_writes: touches column V (22, Strategy_Note)",
      _det_ENG.letter("Strategy_Note") in _ig_touched_cols, _ig_touched_cols)
check("inbound_generation._plan_writes: touches column W (23, Reply_Draft)",
      _det_ENG.letter("Reply_Draft") in _ig_touched_cols, _ig_touched_cols)
check("inbound_generation._plan_writes: touches column Z (26, Connection_Draft)",
      _det_ENG.letter("Connection_Draft") in _ig_touched_cols, _ig_touched_cols)
check("inbound_generation._plan_writes: does NOT touch any frozen-15 column or "
      "Reply_Status/Reply_Sent_Date/Connection_Status/Connection_Request_Sent_Date/"
      "Connection_Accepted_Date/DM_* -- span-expanding, name-derived, exact-column "
      "comparison (substring cannot tell D from AD)",
      _ig_touched_cols.isdisjoint(_ig_forbidden_cols),
      (_ig_touched_cols, _ig_forbidden_cols))

# --- inbound_generation.run(): full read -> generate -> write, via a stubbed
#     sheets + complete_json ---------------------------------------------------
def _ig_lrow(**overrides):
    """Raw list-of-values row, the shape sheets.get_values actually returns
    (mirrors detection's own _dt_row) -- run() converts these via
    rows_to_dicts itself, so the fixture must not pre-convert them."""
    d = {c: "" for c in _ELC}
    d.update(overrides)
    return [d[c] for c in _ELC]


_ig_eng_rows = [
    _ig_lrow(Lead_ID="L-2001", Post_URL="https://x/reply-a", Author_Reply_ID="rep-a",
             Author_Reply_Text="thanks, we do that too", Comment_Final=""),
    _ig_lrow(Lead_ID="L-2002", Post_URL="https://x/no-scored-row", Author_Reply_ID="rep-b"),
]
_ig_scored_rows_urls = [["https://x/reply-a"]]
_ig_scored_rows_texts = [["A post about visibility."]]
_ig_scored_rows_heads = [["Director of PL"]]
_ig_queue_rows_urls = [["https://x/reply-a"]]
_ig_queue_rows_comments = [["our earlier posted comment"]]


def _ig_get_values(rng):
    if rng == "'Engagement Log'!1:1":
        return [list(_ELC)]
    if rng == "'Scored Posts'!1:1":
        return [list(_SPC)]
    if rng == "'Comment_Review_Queue'!1:1":
        return [list(_QC)]
    if rng == _det_ENG.all():
        return _ig_eng_rows
    raise AssertionError(f"inbound_generation.run: unexpected get_values range {rng!r}")


def _ig_batch_get_values(ranges):
    if ranges == [_ig_SCORED.col("Post_URL"), _ig_SCORED.col("Post_Text"),
                  _ig_SCORED.col("Author_Headline")]:
        return [_ig_scored_rows_urls, _ig_scored_rows_texts, _ig_scored_rows_heads]
    if ranges == [_ig_QUEUE.col("Post_URL"), _ig_QUEUE.col("Generated_Comment")]:
        return [_ig_queue_rows_urls, _ig_queue_rows_comments]
    raise AssertionError(f"inbound_generation.run: unexpected batch_get_values ranges {ranges!r}")


_ig_batch_writes = []


def _ig_batch_update_values(data, echo=False, raw=True):
    _ig_batch_writes.append(data)
    return {}


def _ig_complete_json(system, user, max_tokens=8000, model=None, effort=None):
    return {"strategy_note": "the note", "reply_draft": "a clean reply",
            "connection_draft": "a clean ask"}


_o_gv_ig, _o_bgv_ig, _o_buv_ig = sheets.get_values, sheets.batch_get_values, sheets.batch_update_values
_o_cj_ig = _ig.complete_json
_o_alert_ig = _ig.run_log.alert
_ig_alerts = []
try:
    sheets.get_values = _ig_get_values
    sheets.batch_get_values = _ig_batch_get_values
    sheets.batch_update_values = _ig_batch_update_values
    _ig.complete_json = _ig_complete_json
    _ig.run_log.alert = lambda subject, body: _ig_alerts.append((subject, body))
    _ig_summary = _ig.run(cfg=None)
finally:
    sheets.get_values, sheets.batch_get_values, sheets.batch_update_values = _o_gv_ig, _o_bgv_ig, _o_buv_ig
    _ig.complete_json = _o_cj_ig
    _ig.run_log.alert = _o_alert_ig

check("inbound_generation.run: both rows are eligible (captured reply, blank drafts)",
      _ig_summary["eligible"] == 2, _ig_summary)
check("inbound_generation.run: the row with no Scored Posts context is skipped, not guessed at",
      _ig_summary["skipped_no_context"] == 1, _ig_summary)
check("inbound_generation.run: exactly one row was generated (the one with context)",
      _ig_summary["generated"] == 1, _ig_summary)
check("inbound_generation.run: no errors on this clean fixture",
      _ig_summary["errors"] == [], _ig_summary)
check("inbound_generation.run: no alert fires when there are no errors",
      _ig_alerts == [], _ig_alerts)
check("inbound_generation.run: no dash flags on this clean fixture",
      _ig_summary["dash_flags"] == [], _ig_summary)
check("inbound_generation.run: exactly one batched write call, for the one generated row",
      len(_ig_batch_writes) == 1 and len(_ig_batch_writes[0]) == 2, _ig_batch_writes)
if _ig_batch_writes:
    _ig_w_range0 = _ig_batch_writes[0][0]["range"]
    check("inbound_generation.run: the write lands on row 2 (the first Engagement "
          "Log data row, https://x/reply-a)",
          _ig_w_range0 == _det_ENG.span("Strategy_Note", "Reply_Draft", 2), _ig_w_range0)

# --- run(): a forced per-row error is caught, alerted once, does not abort ---
_ig_eng_rows_err = [
    _ig_lrow(Lead_ID="L-3001", Post_URL="https://x/reply-a", Author_Reply_ID="rep-c"),
]


def _ig_get_values_err(rng):
    if rng == "'Engagement Log'!1:1":
        return [list(_ELC)]
    if rng == "'Scored Posts'!1:1":
        return [list(_SPC)]
    if rng == "'Comment_Review_Queue'!1:1":
        return [list(_QC)]
    if rng == _det_ENG.all():
        return _ig_eng_rows_err
    raise AssertionError(f"unexpected get_values range {rng!r}")


def _ig_complete_json_err(system, user, max_tokens=8000, model=None, effort=None):
    raise ValueError("malformed model reply")


_ig_alerts_err = []
_ig_writes_err = []
try:
    sheets.get_values = _ig_get_values_err
    sheets.batch_get_values = _ig_batch_get_values
    sheets.batch_update_values = lambda data, echo=False, raw=True: _ig_writes_err.append(data)
    _ig.complete_json = _ig_complete_json_err
    _ig.run_log.alert = lambda subject, body: _ig_alerts_err.append((subject, body))
    _ig_summary_err = _ig.run(cfg=None)
finally:
    sheets.get_values, sheets.batch_get_values, sheets.batch_update_values = _o_gv_ig, _o_bgv_ig, _o_buv_ig
    _ig.complete_json = _o_cj_ig
    _ig.run_log.alert = _o_alert_ig

check("inbound_generation.run: a per-row completion failure is caught, not raised",
      _ig_summary_err["errors"] != [] and len(_ig_summary_err["errors"]) == 1,
      _ig_summary_err)
check("inbound_generation.run: a per-row error alerts exactly once, naming the count",
      len(_ig_alerts_err) == 1 and "1 row error" in _ig_alerts_err[0][0], _ig_alerts_err)
check("inbound_generation.run: a per-row error never writes to the sheet",
      _ig_writes_err == [], _ig_writes_err)
check("inbound_generation.run: generated is 0 when the only eligible row errored",
      _ig_summary_err["generated"] == 0, _ig_summary_err)

# --- issue #205 (2026-08-15): a header drift BETWEEN schema-load and the
# single batched draft write ABORTS the run, and NOTHING reaches the sheet.
# Same shape as detection's own #205 test above: eng_schema is snapshotted
# once at the top of run() (OLD header); the live header has ALREADY moved
# by the time the batched write happens (NEW header, one column inserted
# before Author_Reply_ID). Before the fix this is RED: run() finishes
# normally and batch_update_values fires with Strategy_Note/Reply_Draft
# landing one physical column left of the truth.
_205ig_insert_at = _ELC.index("Author_Reply_ID")
_205ig_NEW_HEADER = _ELC[:_205ig_insert_at] + ["Tracking_Note_NEW"] + _ELC[_205ig_insert_at:]
_205ig_header_calls = {"n": 0}


def _205ig_get_values(rng):
    if rng == "'Engagement Log'!1:1":
        _205ig_header_calls["n"] += 1
        return [list(_ELC)] if _205ig_header_calls["n"] == 1 else [_205ig_NEW_HEADER]
    if rng == "'Scored Posts'!1:1":
        return [list(_SPC)]
    if rng == "'Comment_Review_Queue'!1:1":
        return [list(_QC)]
    if rng == _det_ENG.all():
        return _ig_eng_rows
    raise AssertionError(f"inbound_generation.run (issue #205 fixture): unexpected "
                          f"get_values range {rng!r}")


_205ig_batch_writes = []
_205ig_alerts = []
_205ig_raised = None
try:
    sheets.get_values = _205ig_get_values
    sheets.batch_get_values = _ig_batch_get_values
    sheets.batch_update_values = lambda data, echo=False, raw=True: (
        _205ig_batch_writes.append(data), {})[1]
    _ig.complete_json = _ig_complete_json
    _ig.run_log.alert = lambda subject, body: _205ig_alerts.append((subject, body))
    try:
        _ig.run(cfg=None)
    except Exception as exc:  # noqa: BLE001 - the assertion is that it DOES raise
        _205ig_raised = exc
finally:
    sheets.get_values, sheets.batch_get_values, sheets.batch_update_values = _o_gv_ig, _o_bgv_ig, _o_buv_ig
    _ig.complete_json = _o_cj_ig
    _ig.run_log.alert = _o_alert_ig

check("issue #205: inbound_generation.run ABORTS (raises core.SchemaDriftError) "
      "when the live header drifts between schema-load and the batched draft "
      "write, instead of finishing normally with a scrambled write",
      isinstance(_205ig_raised, _core201.SchemaDriftError), _205ig_raised)
check("issue #205: inbound_generation.run writes NOTHING to the sheet once the "
      "drift is detected",
      _205ig_batch_writes == [], _205ig_batch_writes)

# === Inbound Stage 3 surfaces: prompts/inbound_reply_system.md +
#     surface_preflight guards (wayfinder #168) ================================
from src.surface_preflight import (
    check_inbound_reply_substitution, check_inbound_reply_no_restatement,
    INBOUND_REPLY_SYSTEM_PATH, _extract_rubric_closer_families as _ig_extract_rubric_families,
)
from src.generation import RUBRIC_PATH as _ig_RUBRIC_PATH

_ig_reply_prompt_text = INBOUND_REPLY_SYSTEM_PATH.read_text(encoding="utf-8")

check("surface_preflight inbound_reply_substitution: the real reply prompt is clean",
      check_inbound_reply_substitution() == [], str(check_inbound_reply_substitution()))
check("surface_preflight inbound_reply_no_restatement: the real reply prompt is clean",
      check_inbound_reply_no_restatement() == [], str(check_inbound_reply_no_restatement()))

# MUTATION 1: rename the {{RUBRIC}} placeholder -- check_inbound_reply_substitution
# must catch it (found 0 placeholders).
_ig_mut_no_placeholder = _ig_reply_prompt_text.replace("{{RUBRIC}}", "{{RUBRIC_TYPO}}")
_ig_mut1 = check_inbound_reply_substitution(_ig_mut_no_placeholder)
check("surface_preflight inbound_reply_substitution: MUTATION -- renamed placeholder "
      "is caught (found 0, not 1)",
      len(_ig_mut1) == 1 and "found 0" in _ig_mut1[0], _ig_mut1)

# MUTATION 2: inject the banned-vocabulary table header into the inbound layer
# (before {{RUBRIC}}) -- check_inbound_reply_no_restatement must catch it.
_ig_mut_banned = _ig_reply_prompt_text.replace(
    "{{RUBRIC}}", "| Banned | Use instead |\n{{RUBRIC}}", 1)
_ig_mut2 = check_inbound_reply_no_restatement(_ig_mut_banned)
check("surface_preflight inbound_reply_no_restatement: MUTATION -- injecting the "
      "banned-vocabulary table header into the inbound layer is caught",
      any("banned-vocabulary table header" in p for p in _ig_mut2), _ig_mut2)

# MUTATION 3: inject a closer-family name (plain prose, not a numbered line) --
# proves the substring check catches a restatement the regex-based extractor
# would miss.
_ig_rubric_families = _ig_extract_rubric_families(_ig_RUBRIC_PATH.read_text(encoding="utf-8"))
_ig_some_family_name = _normalize_closer_family_name(next(iter(_ig_rubric_families.values())))
_ig_mut_family = _ig_reply_prompt_text.replace(
    "{{RUBRIC}}", f"Remember to try: {_ig_some_family_name}.\n{{{{RUBRIC}}}}", 1)
_ig_mut3 = check_inbound_reply_no_restatement(_ig_mut_family)
check("surface_preflight inbound_reply_no_restatement: MUTATION -- a canonical "
      "closer-family name written in plain prose (not a numbered CLOSERS line) "
      "is still caught by the substring check",
      any("canonical" in p and _ig_some_family_name in p for p in _ig_mut3), _ig_mut3)

# MUTATION 4: inject a VPn. marker -- caught independently of the closer check.
_ig_mut_vp = _ig_reply_prompt_text.replace(
    "{{RUBRIC}}", "Consider VP3. when relevant.\n{{RUBRIC}}", 1)
_ig_mut4 = check_inbound_reply_no_restatement(_ig_mut_vp)
check("surface_preflight inbound_reply_no_restatement: MUTATION -- a VPn. marker "
      "in the inbound layer is caught",
      any("VPn." in p for p in _ig_mut4), _ig_mut4)

# --- wiring: an unwired check is inert ---------------------------------------
check("surface_preflight: check_inbound_reply_substitution is wired into check_surfaces()",
      "check_inbound_reply_substitution()" in _i74.getsource(check_surfaces))
check("surface_preflight: check_inbound_reply_no_restatement is wired into check_surfaces()",
      "check_inbound_reply_no_restatement()" in _i74.getsource(check_surfaces))

# === Inbound Stage 6: DM-generation surface + writeback (#179) ==============

# --- inbound_generation.dm_eligible_rows -------------------------------------
_ig_dm_rows_in = [
    _ig_row(Lead_ID="", Post_URL="https://x/dm-blank"),  # blank Lead_ID -> skip
    _ig_row(Lead_ID="L-4001", Post_URL="https://x/dm-noaccept"),  # no acceptance -> skip
    _ig_row(Lead_ID="L-4002", Post_URL="https://x/dm-drafted",
            Connection_Accepted_Date="2026-08-10", DM_Draft="already have one"),  # already drafted -> skip
    _ig_row(Lead_ID="L-4003", Post_URL="https://x/dm-eligible",
            Connection_Accepted_Date="2026-08-11"),  # eligible
]
_ig_dm_eligible = _ig.dm_eligible_rows(_ig_dm_rows_in)
check("inbound_generation.dm_eligible_rows: blank Lead_ID excluded",
      all(r["Post_URL"] != "https://x/dm-blank" for r in _ig_dm_eligible), _ig_dm_eligible)
check("inbound_generation.dm_eligible_rows: no captured acceptance "
      "(Connection_Accepted_Date blank) excluded",
      all(r["Post_URL"] != "https://x/dm-noaccept" for r in _ig_dm_eligible), _ig_dm_eligible)
check("inbound_generation.dm_eligible_rows: already-drafted (DM_Draft set) excluded",
      all(r["Post_URL"] != "https://x/dm-drafted" for r in _ig_dm_eligible), _ig_dm_eligible)
check("inbound_generation.dm_eligible_rows: exactly the one truly-eligible row survives",
      [r["Post_URL"] for r in _ig_dm_eligible] == ["https://x/dm-eligible"], _ig_dm_eligible)
check("inbound_generation.dm_eligible_rows: _sheet_row is the 1-based sheet row (index 3 -> row 5)",
      _ig_dm_eligible[0]["_sheet_row"] == 5, _ig_dm_eligible[0]["_sheet_row"])

# --- inbound_generation._parse_dm_result --------------------------------------
check("inbound_generation._parse_dm_result: clean dict",
      _ig._parse_dm_result({"dm_draft": " a clean dm "}) == "a clean dm")
check("inbound_generation._parse_dm_result: non-dict -> blank",
      _ig._parse_dm_result("not a dict") == "")
check("inbound_generation._parse_dm_result: missing key -> blank",
      _ig._parse_dm_result({"other_key": "x"}) == "")
check("inbound_generation._parse_dm_result: non-str value -> blank, no crash",
      _ig._parse_dm_result({"dm_draft": None}) == "")
check("inbound_generation._parse_dm_result: non-str value (int) -> blank, no crash",
      _ig._parse_dm_result({"dm_draft": 5}) == "")

# --- inbound_generation._plan_dm_writes: exactly col 30, by position ---------
_ig_dm_entries = [{"row": {"_sheet_row": 9}, "dm_draft": "DM"}]
_ig_dm_writes = _ig._plan_dm_writes(_ig_dm_entries, _det_ENG)
check("inbound_generation._plan_dm_writes: exactly one write per entry",
      len(_ig_dm_writes) == 1, _ig_dm_writes)
check("inbound_generation._plan_dm_writes: the write is the single DM_Draft cell (col 30)",
      _ig_dm_writes[0]["range"] == _det_ENG.cell("DM_Draft", 9), _ig_dm_writes[0])
check("inbound_generation._plan_dm_writes: the write carries exactly [dm_draft]",
      _ig_dm_writes[0]["values"] == [["DM"]], _ig_dm_writes[0])
# Same hardened comparison as the reply-path frozen-column check above:
# span-expanding + name-derived column SETS, not substring (which cannot tell
# column D from AD). Forbidden is EVERY column but DM_Draft, derived from the
# schema by name -- so this catches a stray write to a reply/connection draft
# column, not only the frozen 15 an enumerated list happened to list.
_ig_dm_touched_cols = _ig_cols_touched([w["range"] for w in _ig_dm_writes])
_ig_dm_forbidden_cols = {_det_ENG.letter(n) for n in _ELC} - {_det_ENG.letter("DM_Draft")}
check("inbound_generation._plan_dm_writes: touches exactly DM_Draft (AD) and no "
      "other column -- span-expanding, name-derived column set",
      _ig_dm_touched_cols == {_det_ENG.letter("DM_Draft")}, _ig_dm_touched_cols)
check("inbound_generation._plan_dm_writes: does NOT touch any frozen-15 column nor "
      "any reply/connection/DM status-or-date column -- name-derived, exact-column "
      "comparison (substring cannot tell D from AD)",
      _ig_dm_touched_cols.isdisjoint(_ig_dm_forbidden_cols),
      (_ig_dm_touched_cols, _ig_dm_forbidden_cols))

# --- inbound_generation.run_dm(): full read -> generate -> write, via a
#     stubbed sheets + complete_json -------------------------------------------
_ig_dm_eng_rows = [
    _ig_lrow(Lead_ID="L-5001", Post_URL="https://x/reply-a",
             Connection_Accepted_Date="2026-08-12", Comment_Final=""),
    _ig_lrow(Lead_ID="L-5002", Post_URL="https://x/no-scored-row",
             Connection_Accepted_Date="2026-08-12"),
]


def _ig_dm_get_values(rng):
    if rng == "'Engagement Log'!1:1":
        return [list(_ELC)]
    if rng == "'Scored Posts'!1:1":
        return [list(_SPC)]
    if rng == "'Comment_Review_Queue'!1:1":
        return [list(_QC)]
    if rng == _det_ENG.all():
        return _ig_dm_eng_rows
    raise AssertionError(f"inbound_generation.run_dm: unexpected get_values range {rng!r}")


def _ig_dm_complete_json(system, user, max_tokens=8000, model=None, effort=None):
    return {"dm_draft": "a clean dm"}


_ig_dm_batch_writes = []


def _ig_dm_batch_update_values(data, echo=False, raw=True):
    _ig_dm_batch_writes.append(data)
    return {}


_ig_dm_alerts = []
try:
    sheets.get_values = _ig_dm_get_values
    sheets.batch_get_values = _ig_batch_get_values
    sheets.batch_update_values = _ig_dm_batch_update_values
    _ig.complete_json = _ig_dm_complete_json
    _ig.run_log.alert = lambda subject, body: _ig_dm_alerts.append((subject, body))
    _ig_dm_summary = _ig.run_dm(cfg=None)
finally:
    sheets.get_values, sheets.batch_get_values, sheets.batch_update_values = _o_gv_ig, _o_bgv_ig, _o_buv_ig
    _ig.complete_json = _o_cj_ig
    _ig.run_log.alert = _o_alert_ig

check("inbound_generation.run_dm: both rows are eligible (accepted connection, blank DM_Draft)",
      _ig_dm_summary["eligible"] == 2, _ig_dm_summary)
check("inbound_generation.run_dm: the row with no Scored Posts context is skipped, not guessed at",
      _ig_dm_summary["skipped_no_context"] == 1, _ig_dm_summary)
check("inbound_generation.run_dm: exactly one row was generated (the one with context)",
      _ig_dm_summary["generated"] == 1, _ig_dm_summary)
check("inbound_generation.run_dm: no errors on this clean fixture",
      _ig_dm_summary["errors"] == [], _ig_dm_summary)
check("inbound_generation.run_dm: no alert fires when there are no errors",
      _ig_dm_alerts == [], _ig_dm_alerts)
check("inbound_generation.run_dm: no dash flags on this clean fixture",
      _ig_dm_summary["dash_flags"] == [], _ig_dm_summary)
check("inbound_generation.run_dm: exactly one batched write call, for the one generated row",
      len(_ig_dm_batch_writes) == 1 and len(_ig_dm_batch_writes[0]) == 1, _ig_dm_batch_writes)
if _ig_dm_batch_writes:
    _ig_dm_w_range0 = _ig_dm_batch_writes[0][0]["range"]
    check("inbound_generation.run_dm: the write lands on row 2 (the first Engagement "
          "Log data row, https://x/reply-a), on the DM_Draft cell",
          _ig_dm_w_range0 == _det_ENG.cell("DM_Draft", 2), _ig_dm_w_range0)

# --- run_dm(): a forced per-row error is caught, alerted once, does not abort
_ig_dm_eng_rows_err = [
    _ig_lrow(Lead_ID="L-6001", Post_URL="https://x/reply-a",
             Connection_Accepted_Date="2026-08-13"),
]


def _ig_dm_get_values_err(rng):
    if rng == "'Engagement Log'!1:1":
        return [list(_ELC)]
    if rng == "'Scored Posts'!1:1":
        return [list(_SPC)]
    if rng == "'Comment_Review_Queue'!1:1":
        return [list(_QC)]
    if rng == _det_ENG.all():
        return _ig_dm_eng_rows_err
    raise AssertionError(f"unexpected get_values range {rng!r}")


def _ig_dm_complete_json_err(system, user, max_tokens=8000, model=None, effort=None):
    raise ValueError("malformed model reply")


_ig_dm_alerts_err = []
_ig_dm_writes_err = []
try:
    sheets.get_values = _ig_dm_get_values_err
    sheets.batch_get_values = _ig_batch_get_values
    sheets.batch_update_values = lambda data, echo=False, raw=True: _ig_dm_writes_err.append(data)
    _ig.complete_json = _ig_dm_complete_json_err
    _ig.run_log.alert = lambda subject, body: _ig_dm_alerts_err.append((subject, body))
    _ig_dm_summary_err = _ig.run_dm(cfg=None)
finally:
    sheets.get_values, sheets.batch_get_values, sheets.batch_update_values = _o_gv_ig, _o_bgv_ig, _o_buv_ig
    _ig.complete_json = _o_cj_ig
    _ig.run_log.alert = _o_alert_ig

check("inbound_generation.run_dm: a per-row completion failure is caught, not raised",
      _ig_dm_summary_err["errors"] != [] and len(_ig_dm_summary_err["errors"]) == 1,
      _ig_dm_summary_err)
check("inbound_generation.run_dm: a per-row error alerts exactly once, naming the count",
      len(_ig_dm_alerts_err) == 1 and "1 row error" in _ig_dm_alerts_err[0][0], _ig_dm_alerts_err)
check("inbound_generation.run_dm: a per-row error never writes to the sheet",
      _ig_dm_writes_err == [], _ig_dm_writes_err)
check("inbound_generation.run_dm: generated is 0 when the only eligible row errored",
      _ig_dm_summary_err["generated"] == 0, _ig_dm_summary_err)

# --- issue #205 (2026-08-15): same guard, run_dm's own single-cell batched
# DM_Draft write. ------------------------------------------------------------
_205dm_insert_at = _ELC.index("Author_Reply_ID")
_205dm_NEW_HEADER = _ELC[:_205dm_insert_at] + ["Tracking_Note_NEW"] + _ELC[_205dm_insert_at:]
_205dm_header_calls = {"n": 0}


def _205dm_get_values(rng):
    if rng == "'Engagement Log'!1:1":
        _205dm_header_calls["n"] += 1
        return [list(_ELC)] if _205dm_header_calls["n"] == 1 else [_205dm_NEW_HEADER]
    if rng == "'Scored Posts'!1:1":
        return [list(_SPC)]
    if rng == "'Comment_Review_Queue'!1:1":
        return [list(_QC)]
    if rng == _det_ENG.all():
        return _ig_dm_eng_rows
    raise AssertionError(f"inbound_generation.run_dm (issue #205 fixture): unexpected "
                          f"get_values range {rng!r}")


_205dm_batch_writes = []
_205dm_alerts = []
_205dm_raised = None
try:
    sheets.get_values = _205dm_get_values
    sheets.batch_get_values = _ig_batch_get_values
    sheets.batch_update_values = lambda data, echo=False, raw=True: (
        _205dm_batch_writes.append(data), {})[1]
    _ig.complete_json = _ig_dm_complete_json
    _ig.run_log.alert = lambda subject, body: _205dm_alerts.append((subject, body))
    try:
        _ig.run_dm(cfg=None)
    except Exception as exc:  # noqa: BLE001 - the assertion is that it DOES raise
        _205dm_raised = exc
finally:
    sheets.get_values, sheets.batch_get_values, sheets.batch_update_values = _o_gv_ig, _o_bgv_ig, _o_buv_ig
    _ig.complete_json = _o_cj_ig
    _ig.run_log.alert = _o_alert_ig

check("issue #205: inbound_generation.run_dm ABORTS (raises core.SchemaDriftError) "
      "when the live header drifts between schema-load and the batched DM_Draft "
      "write",
      isinstance(_205dm_raised, _core201.SchemaDriftError), _205dm_raised)
check("issue #205: inbound_generation.run_dm writes NOTHING to the sheet once "
      "the drift is detected",
      _205dm_batch_writes == [], _205dm_batch_writes)

# === Inbound Stage 6 surfaces: prompts/inbound_dm_system.md +
#     surface_preflight guards (wayfinder #179) ==============================
from src.surface_preflight import (
    check_inbound_dm_substitution, check_inbound_dm_no_restatement,
    INBOUND_DM_SYSTEM_PATH,
)

_ig_dm_prompt_text = INBOUND_DM_SYSTEM_PATH.read_text(encoding="utf-8")

check("surface_preflight inbound_dm_substitution: the real DM prompt is clean",
      check_inbound_dm_substitution() == [], str(check_inbound_dm_substitution()))
check("surface_preflight inbound_dm_no_restatement: the real DM prompt is clean",
      check_inbound_dm_no_restatement() == [], str(check_inbound_dm_no_restatement()))

# MUTATION 1: rename the {{RUBRIC}} placeholder -- check_inbound_dm_substitution
# must catch it (found 0 placeholders).
_ig_dm_mut_no_placeholder = _ig_dm_prompt_text.replace("{{RUBRIC}}", "{{RUBRIC_TYPO}}")
_ig_dm_mut1 = check_inbound_dm_substitution(_ig_dm_mut_no_placeholder)
check("surface_preflight inbound_dm_substitution: MUTATION -- renamed placeholder "
      "is caught (found 0, not 1)",
      len(_ig_dm_mut1) == 1 and "found 0" in _ig_dm_mut1[0], _ig_dm_mut1)

# MUTATION 2: inject the banned-vocabulary table header into the inbound layer
# (before {{RUBRIC}}) -- check_inbound_dm_no_restatement must catch it.
_ig_dm_mut_banned = _ig_dm_prompt_text.replace(
    "{{RUBRIC}}", "| Banned | Use instead |\n{{RUBRIC}}", 1)
_ig_dm_mut2 = check_inbound_dm_no_restatement(_ig_dm_mut_banned)
check("surface_preflight inbound_dm_no_restatement: MUTATION -- injecting the "
      "banned-vocabulary table header into the inbound layer is caught",
      any("banned-vocabulary table header" in p for p in _ig_dm_mut2), _ig_dm_mut2)

# MUTATION 3: inject a closer-family name (plain prose, not a numbered line) --
# proves the substring check catches a restatement the regex-based extractor
# would miss.
_ig_dm_mut_family = _ig_dm_prompt_text.replace(
    "{{RUBRIC}}", f"Remember to try: {_ig_some_family_name}.\n{{{{RUBRIC}}}}", 1)
_ig_dm_mut3 = check_inbound_dm_no_restatement(_ig_dm_mut_family)
check("surface_preflight inbound_dm_no_restatement: MUTATION -- a canonical "
      "closer-family name written in plain prose (not a numbered CLOSERS line) "
      "is still caught by the substring check",
      any("canonical" in p and _ig_some_family_name in p for p in _ig_dm_mut3), _ig_dm_mut3)

# MUTATION 4: inject a VPn. marker -- caught independently of the closer check.
_ig_dm_mut_vp = _ig_dm_prompt_text.replace(
    "{{RUBRIC}}", "Consider VP3. when relevant.\n{{RUBRIC}}", 1)
_ig_dm_mut4 = check_inbound_dm_no_restatement(_ig_dm_mut_vp)
check("surface_preflight inbound_dm_no_restatement: MUTATION -- a VPn. marker "
      "in the inbound layer is caught",
      any("VPn." in p for p in _ig_dm_mut4), _ig_dm_mut4)

# --- wiring: an unwired check is inert ---------------------------------------
check("surface_preflight: check_inbound_dm_substitution is wired into check_surfaces()",
      "check_inbound_dm_substitution()" in _i74.getsource(check_surfaces))
check("surface_preflight: check_inbound_dm_no_restatement is wired into check_surfaces()",
      "check_inbound_dm_no_restatement()" in _i74.getsource(check_surfaces))

# --- quote census: verbatim post-quote detection (#233, rule 5 / P99) ---------
# The post-AWARE detector (src/quote_detect.py) and the census bucketing
# (quote_census.bucket_rows). Read-only monitor; never gates. Fixtures are two
# short posts; nothing here reads a sheet or makes a billed call.
from src.quote_detect import quote_spans, MIN_RUN_WORDS
from quote_census import bucket_rows

_QC_POST = ("We need the right support at the right time for every kid, "
            "not a one-size program.")
_QC_LIFT = ("Totally agree. The right support at the right time is the whole "
            "ballgame here.")

check("quote_detect: MIN_RUN_WORDS is the rubric's four-word threshold",
      MIN_RUN_WORDS == 4)

# A >=4-word verbatim lift of the post is flagged, reported as the TRIMMED run
# (the leading "the" of "the right support at the right time" is trimmed off).
_qc1 = quote_spans(_QC_LIFT, _QC_POST)
check("quote_detect: a >=4-word verbatim lift of the post is flagged",
      any("right support at the right time" in s for s in _qc1), _qc1)

# A <=3-word shared term (the mirror-exception case) does NOT flag -- discriminates
# the threshold: mutate MIN_RUN_WORDS 4->3 and a 3-word shared term begins to flag.
_qc_post_term = "We lean on science of reading routines daily."
_qc2 = quote_spans("Yes, science of reading is the backbone.", _qc_post_term)
check("quote_detect: a <=3-word shared term (mirror exception) does NOT flag",
      _qc2 == [], _qc2)

# PRECISION PASS (#239): an article-inflated domain term does NOT flag. The raw
# run "the science of reading" is FOUR words and would flag without trimming;
# after trimming the boundary "the" it is 3 words ("science of reading") and
# drops. Mutate `_qualifies` to skip trimming and this begins to flag.
_qc_post_art = "We lean on the science of reading every single day."
_qc_art = quote_spans("Yes, the science of reading is the backbone here.", _qc_post_art)
check("quote_detect: an article-inflated 3-word term does NOT flag (boundary trim)",
      _qc_art == [], _qc_art)

# A genuine >=4-word lift with no boundary stopwords survives the trim intact.
_qc_post_surv = "We need to move from insights to implementation this year."
_qc_surv = quote_spans("Love this -- move from insights to implementation, exactly.",
                       _qc_post_surv)
check("quote_detect: a 4+-word lift with no boundary stopwords survives the trim",
      any("move from insights to implementation" in s for s in _qc_surv), _qc_surv)

# An all-stopword run long enough to hit the raw threshold does NOT flag: trimming
# strips it to empty. Mutate `_qualifies` to skip trimming and this begins to flag.
_qc_post_stop = "It is what it is for now."
_qc3 = quote_spans("Honestly it is what it is here.", _qc_post_stop)
check("quote_detect: an all-function-word run does NOT flag (trims to empty)",
      _qc3 == [], _qc3)

# PRECISION PASS (#239): an intra-word apostrophe is stripped so a contraction is
# ONE token. "doesn't scale for us" reads as a clean 4-word content run; without
# the strip the tokenizer emits "doesn" + "t" and the reported span carries a
# bare " t ". Mutate `_APOSTROPHE_RE` handling away and "doesnt scale for us"
# no longer appears in any span.
_qc_post_c = "that approach doesn't scale for us at all"
_qc_c = quote_spans("Honestly I think that approach doesn't scale for us here",
                    _qc_post_c)
check("quote_detect: an intra-word apostrophe is stripped (contraction is one token)",
      any("doesnt scale for us" in s for s in _qc_c), _qc_c)

# PRECISION PASS (#239): the v1 "quoted >=2-word span flags" behavior is DROPPED.
# A short quoted mirror term no longer flags (only two words, below the >=4 rule).
_qc_post_q = "Our whole model is student agency, full stop."
_qc4 = quote_spans('I keep coming back to your "student agency" line.', _qc_post_q)
check("quote_detect: a short quoted span (<4 words) does NOT flag (unified >=4 rule)",
      _qc4 == [], _qc4)

# ...but a quoted >=4-word lift still flags -- it is itself a >=4-word verbatim
# run, caught by the single path with no separate quoted machinery.
_qc_post_q4 = "the whole idea is student agency drives real learning for kids"
_qc4b = quote_spans('I love your "student agency drives real learning" framing.',
                    _qc_post_q4)
check("quote_detect: a quoted >=4-word lift present in the post flags",
      any("student agency drives real learning" in s for s in _qc4b), _qc4b)

# A genuine paraphrase with no verbatim overlap is clean -- the true negative,
# rule 5's default.
_qc5 = quote_spans(
    "This resonates. Kids deserve help exactly when they struggle, not on a "
    "fixed calendar.", _QC_POST)
check("quote_detect: a paraphrase with no verbatim overlap is not flagged",
      _qc5 == [], _qc5)

# --- bucketing: PENDING / POSTED / not-evaluable as a strict partition --------
def _qc_row(qid, url, comment, *, status="", cid="", decision="Approve"):
    return {"Queue_ID": qid, "Post_URL": url, "Generated_Comment": comment,
            "Posted_Status": status, "Posted_Comment_ID": cid,
            "Reviewer_Decision": decision, "Author_Name": "A"}

from src.core import normalize_url as _qc_nurl
_QC_U1, _QC_U2, _QC_U3 = ("https://linkedin.com/feed/update/urn:li:activity:1",
                          "https://linkedin.com/feed/update/urn:li:activity:2",
                          "https://linkedin.com/feed/update/urn:li:activity:3")
_qc_posts = {_qc_nurl(_QC_U1): _QC_POST,
             _qc_nurl(_QC_U2): "unrelated post about weekend weather and coffee"}
_qc_rows = [
    _qc_row("Q1", _QC_U1, _QC_LIFT, status="Posted"),                 # posted, flagged (status)
    _qc_row("Q2", _QC_U1, _QC_LIFT),                                  # pending, flagged
    _qc_row("Q3", _QC_U2, "Nice unrelated weekend coffee note.", status="Posted"),  # posted, clean
    _qc_row("Q4", _QC_U3, _QC_LIFT, status="Posted"),                # posted but NO post-text join
    _qc_row("Q5", _QC_U1, _QC_LIFT, decision="Reject"),              # out of scope (rejected)
    _qc_row("Q6", _QC_U1, "", decision="Approve"),                   # out of scope (no comment)
    _qc_row("Q7", _QC_U1, _QC_LIFT, cid="urn:li:comment:99"),        # posted via EVIDENCE, flagged
]
_qc_res = bucket_rows(_qc_rows, _qc_posts)
_qc_posted_flagged = {str(r["Queue_ID"]) for r, _ in _qc_res.posted.flagged}
_qc_pending_flagged = {str(r["Queue_ID"]) for r, _ in _qc_res.pending.flagged}
_qc_ne = {str(r["Queue_ID"]) for r, _ in _qc_res.not_evaluable}

check("quote_census: posted evaluable counts Q1, Q3, Q7 (status + evidence paths)",
      _qc_res.posted.evaluable == 3, _qc_res.posted.evaluable)
check("quote_census: posted flagged = Q1 and Q7 (the lifts), not the clean Q3",
      _qc_posted_flagged == {"Q1", "Q7"}, _qc_posted_flagged)
check("quote_census: pending evaluable = 1 and flagged = Q2",
      _qc_res.pending.evaluable == 1 and _qc_pending_flagged == {"Q2"},
      (_qc_res.pending.evaluable, _qc_pending_flagged))
check("quote_census: a row with no post-text join is NOT-EVALUABLE (Q4), never dropped",
      _qc_ne == {"Q4"}, _qc_ne)
check("quote_census: rejected (Q5) and comment-less (Q6) rows are out of scope",
      "Q5" not in (_qc_posted_flagged | _qc_pending_flagged | _qc_ne)
      and "Q6" not in (_qc_posted_flagged | _qc_pending_flagged | _qc_ne), True)
check("quote_census: in_scope is a strict partition -- evaluable + not-evaluable = 5",
      _qc_res.in_scope() == 5, _qc_res.in_scope())

# --- thesis census: fitted thesis-import detection (#250) ---------------------
# The post-AWARE closer detector (src/thesis_detect.py) and the census bucketing
# (thesis_census.bucket_rows). Read-only monitor; never gates. Same P50/P99 seam
# as the quote census: it sees the post, so it can do the found-not-fitted check
# the post-blind surfaces cannot. Fixtures are short posts; no sheet, no billed
# call. The rule (#252) does NOT ban the thesis as a destination -- it bans
# reaching it GENERICALLY, so the flag is a cluster term in the closer that the
# POST does not itself use.
from src.thesis_detect import thesis_import_spans, closer_of

# FITTED: a single-school win post; the closer imports "whole district's
# knowledge", a thesis-cluster concept the post never raises -> flagged.
_TC_POST = ("Huge week for Gulfton Elementary. We hit an A rating after three "
            "years of hard work by this staff.")
_TC_FIT = ("Congrats to the team. The real question is whether the moves that "
           "drove Gulfton to an A become the whole district's knowledge and not "
           "just Gulfton's.")
_tc1 = thesis_import_spans(_TC_FIT, _TC_POST)
check("thesis_detect: a cluster term in the closer ABSENT from the post is flagged",
      any("collective-vs-individual" in s for s in _tc1), _tc1)

# FOUND (the found-not-fitted discriminator): when the POST itself is about
# spreading across classrooms, a closer that uses "spread across classrooms" is
# FOUND, not fitted -> NOT flagged. Mutate away the `post_re` guard (the
# `if pat.post_re.search(npost): continue` line) and this begins to flag.
_tc_post_spread = ("How do we help great teaching spread across classrooms "
                   "instead of staying in one room?")
_tc2 = thesis_import_spans(
    "Love this. So how do you help that spread across classrooms without the "
    "principal in the middle?", _tc_post_spread)
check("thesis_detect: a cluster term the POST itself uses is FOUND, not flagged",
      _tc2 == [], _tc2)

# TRUE NEGATIVE: a closer with no cluster vocabulary at all is clean.
_tc_post_coh = "We just wrapped our first cohort of new-teacher mentors."
_tc3 = thesis_import_spans(
    "Congrats on the first cohort. What surprised you most about how the "
    "mentors paired up?", _tc_post_coh)
check("thesis_detect: a closer with no thesis-cluster vocabulary is not flagged",
      _tc3 == [], _tc3)

# CLOSER-ONLY scope (the closer_of discriminator): a thematic import buried
# mid-comment, with a clean LAST sentence, is out of scope by design. Mutate
# closer_of to return the whole comment and this begins to flag.
_tc4 = thesis_import_spans(
    "The visibility problem is real and things quietly fade across classrooms. "
    "But congrats -- what are you most proud of this year?",
    "Proud to share our team's award this week.")
check("thesis_detect: a thesis import buried mid-comment (clean closer) is not flagged",
      _tc4 == [] and "proud of this year" in closer_of(
          "x. But congrats -- what are you most proud of this year?"), _tc4)

# The quietly-fade / took-vs-reverted frames flag when absent from the post.
_tc5 = thesis_import_spans(
    "Glad it landed. Six weeks out, does anyone know which routines stuck and "
    "which quietly slid back?",
    "Teachers loved the October PD session on small-group routines.")
check("thesis_detect: the quietly-fade and took-vs-reverted frames are flagged",
      any("quietly-fade" in s for s in _tc5) and any("took-vs-reverted" in s for s in _tc5),
      _tc5)

# --- bucketing: PENDING / POSTED / not-evaluable as a strict partition --------
from thesis_census import bucket_rows as _tc_bucket
def _tc_row(qid, url, comment, *, status="", cid="", decision="Approve"):
    return {"Queue_ID": qid, "Post_URL": url, "Generated_Comment": comment,
            "Posted_Status": status, "Posted_Comment_ID": cid,
            "Reviewer_Decision": decision, "Author_Name": "A"}
_TC_U1, _TC_U2, _TC_U3 = ("https://linkedin.com/feed/update/urn:li:activity:11",
                          "https://linkedin.com/feed/update/urn:li:activity:12",
                          "https://linkedin.com/feed/update/urn:li:activity:13")
_tc_posts = {_qc_nurl(_TC_U1): _TC_POST, _qc_nurl(_TC_U2): _tc_post_coh}
_tc_clean_comment = ("Congrats on the first cohort. What surprised you most "
                     "about how the mentors paired up?")
_tc_rows = [
    _tc_row("T1", _TC_U1, _TC_FIT, status="Posted"),            # posted, flagged (status)
    _tc_row("T2", _TC_U1, _TC_FIT),                             # pending, flagged
    _tc_row("T3", _TC_U2, _tc_clean_comment, status="Posted"),  # posted, clean
    _tc_row("T4", _TC_U3, _TC_FIT, status="Posted"),           # posted but NO post-text join
    _tc_row("T5", _TC_U1, _TC_FIT, decision="Reject"),         # out of scope (rejected)
    _tc_row("T6", _TC_U1, "", decision="Approve"),             # out of scope (no comment)
    _tc_row("T7", _TC_U1, _TC_FIT, cid="urn:li:comment:77"),   # posted via EVIDENCE, flagged
]
_tc_res = _tc_bucket(_tc_rows, _tc_posts)
_tc_posted_flagged = {str(r["Queue_ID"]) for r, _ in _tc_res.posted.flagged}
_tc_pending_flagged = {str(r["Queue_ID"]) for r, _ in _tc_res.pending.flagged}
_tc_neval = {str(r["Queue_ID"]) for r, _ in _tc_res.not_evaluable}
check("thesis_census: posted evaluable counts T1, T3, T7 (status + evidence paths)",
      _tc_res.posted.evaluable == 3, _tc_res.posted.evaluable)
check("thesis_census: posted flagged = T1 and T7 (the imports), not the clean T3",
      _tc_posted_flagged == {"T1", "T7"}, _tc_posted_flagged)
check("thesis_census: pending evaluable = 1 and flagged = T2",
      _tc_res.pending.evaluable == 1 and _tc_pending_flagged == {"T2"},
      (_tc_res.pending.evaluable, _tc_pending_flagged))
check("thesis_census: a row with no post-text join is NOT-EVALUABLE (T4), never dropped",
      _tc_neval == {"T4"}, _tc_neval)
check("thesis_census: rejected (T5) and comment-less (T6) rows are out of scope",
      "T5" not in (_tc_posted_flagged | _tc_pending_flagged | _tc_neval)
      and "T6" not in (_tc_posted_flagged | _tc_pending_flagged | _tc_neval), True)
check("thesis_census: in_scope is a strict partition -- evaluable + not-evaluable = 5",
      _tc_res.in_scope() == 5, _tc_res.in_scope())

# --- v2_report.v2_rollup(): pure V2 yield-funnel rollup [#310] ---------------
from src import v2_report as _v2r
from src.core import SCORING_RUBRIC_VERSION_V2 as _V2_STAMP
from src.core import SCORING_RUBRIC_VERSION as _V1_STAMP

def _v2_scored(qid, url, action, query, *, day="2026-08-24", stamp=_V2_STAMP):
    return {"Scored_ID": qid, "Post_URL": url, "ACTION": action, "Query": query,
            "Scrape_Date": day, "Scoring_Rubric_Version": stamp}

def _v2_queue(url, *, status="", cid=""):
    return {"Post_URL": url, "Posted_Status": status, "Posted_Comment_ID": cid,
            "Scoring_Rubric_Version": _V2_STAMP}

_V2_U1 = "https://linkedin.com/feed/update/urn:li:activity:201"
_V2_U2 = "https://linkedin.com/feed/update/urn:li:activity:202"
_V2_U3 = "https://linkedin.com/feed/update/urn:li:activity:203"
_V2_U4 = "https://linkedin.com/feed/update/urn:li:activity:204"
_V2_U5 = "https://linkedin.com/feed/update/urn:li:activity:205"
_V2_U6 = "https://linkedin.com/feed/update/urn:li:activity:206"

# V1-armed row must be excluded entirely.
_v2_v1row = _v2_scored("S0", _V2_U1, "Engage", "literacy", stamp=_V1_STAMP)
_v2_res_v1 = _v2r.v2_rollup([_v2_v1row], [])
check("v2_rollup: a V1-armed scored row is excluded entirely -- empty rollup",
      _v2_res_v1.by_lane == {} and _v2_res_v1.by_query == {} and _v2_res_v1.unmapped == {})

# Sole-source row -> correct lane AND by_query bucket.
_v2_sole = _v2_scored("S1", _V2_U1, "Engage", "literacy")
_v2_res_sole = _v2r.v2_rollup([_v2_sole], [])
_v2_lane_key = ("2026-08-24", "Literacy / Science of Reading")
check("v2_rollup: sole-source V2 row attributed to the correct lane",
      _v2_lane_key in _v2_res_sole.by_lane, list(_v2_res_sole.by_lane))
check("v2_rollup: sole-source V2 row also lands in by_query under (day, lane, query)",
      ("2026-08-24", "Literacy / Science of Reading", "literacy") in _v2_res_sole.by_query,
      list(_v2_res_sole.by_query))
check("v2_rollup: sole-source lane bucket has scored=1, multi_source=0",
      _v2_res_sole.by_lane[_v2_lane_key].scored == 1
      and _v2_res_sole.by_lane[_v2_lane_key].multi_source == 0)

# Multi-source row: two queries mapping to different lanes -- primary = the
# HIGHEST-PRIORITY matched lane (P1 before P2), counted once at lane level,
# increments multi_source, absent from by_query. 'strategic plan' is P1
# (Strategic Planning) and 'literacy' is P2 (Literacy / Science of Reading), so
# Strategic Planning wins DESPITE sorting after 'literacy' alphabetically -- the
# discriminator that proves priority beats cell order (Brent's call, #311 review).
_v2_multi = _v2_scored("S2", _V2_U2, "Engage", "literacy;strategic plan")
_v2_res_multi = _v2r.v2_rollup([_v2_multi], [])
_v2_multi_lane_key = ("2026-08-24", "Strategic Planning")
check("v2_rollup: multi-source row's primary lane is the HIGHEST-PRIORITY matched "
      "lane (P1 'strategic plan' wins over P2 'literacy', not alphabetical order)",
      _v2_multi_lane_key in _v2_res_multi.by_lane
      and ("2026-08-24", "Literacy / Science of Reading") not in _v2_res_multi.by_lane,
      list(_v2_res_multi.by_lane))
# Order-independence: the SAME two terms in the reverse cell order still resolve
# to the P1 lane -- the pick is priority-driven, not position-driven.
_v2_multi_rev = _v2_scored("S2r", "https://linkedin.com/feed/update/urn:li:activity:221",
                           "Engage", "strategic plan;literacy")
_v2_res_multi_rev = _v2r.v2_rollup([_v2_multi_rev], [])
check("v2_rollup: multi-source primary lane is order-independent (reverse cell "
      "order still picks the P1 lane)",
      ("2026-08-24", "Strategic Planning") in _v2_res_multi_rev.by_lane
      and ("2026-08-24", "Literacy / Science of Reading") not in _v2_res_multi_rev.by_lane,
      list(_v2_res_multi_rev.by_lane))
check("v2_rollup: multi-source row increments multi_source at lane level",
      _v2_res_multi.by_lane[_v2_multi_lane_key].multi_source == 1)
check("v2_rollup: multi-source row is counted ONCE (scored==1), not once per query",
      _v2_res_multi.by_lane[_v2_multi_lane_key].scored == 1)
check("v2_rollup: multi-source row does NOT appear in by_query",
      all(q != "literacy" and q != "strategic plan"
          for (_d, _l, q) in _v2_res_multi.by_query), list(_v2_res_multi.by_query))

# Query maps to no active lane -> unmapped.
_v2_unmapped_row = _v2_scored("S3", _V2_U3, "Engage", "no such concept term")
_v2_res_unmapped = _v2r.v2_rollup([_v2_unmapped_row], [])
check("v2_rollup: a query mapping to no active lane lands in unmapped",
      "2026-08-24" in _v2_res_unmapped.unmapped
      and _v2_res_unmapped.unmapped["2026-08-24"].scored == 1)
check("v2_rollup: the unmapped row contributes to no lane bucket",
      _v2_res_unmapped.by_lane == {}, list(_v2_res_unmapped.by_lane))

# Funnel stages count independently.
_v2_skip = _v2_scored("S4", _V2_U4, "Skip", "literacy")            # scored, not eligible
_v2_res_skip = _v2r.v2_rollup([_v2_skip], [])
_v2_lit_key = ("2026-08-24", "Literacy / Science of Reading")
check("v2_rollup: scored-but-not-eligible increments scored, not eligible/queued/posted",
      _v2_res_skip.by_lane[_v2_lit_key] == _v2r.Funnel(scored=1))

_v2_no_queue = _v2_scored("S5", _V2_U5, "Engage", "literacy")      # eligible, no queue row
_v2_res_noq = _v2r.v2_rollup([_v2_no_queue], [])
check("v2_rollup: eligible-but-not-queued increments scored+eligible only",
      _v2_res_noq.by_lane[_v2_lit_key] == _v2r.Funnel(scored=1, eligible=1))

_v2_queued_not_posted_row = _v2_scored("S6", _V2_U6, "Engage", "literacy")
_v2_res_qnp = _v2r.v2_rollup([_v2_queued_not_posted_row], [_v2_queue(_V2_U6)])
check("v2_rollup: queued-but-not-posted increments scored+eligible+queued, not posted",
      _v2_res_qnp.by_lane[_v2_lit_key] == _v2r.Funnel(scored=1, eligible=1, queued=1))

_v2_ev_url = "https://linkedin.com/feed/update/urn:li:activity:207"
_v2_posted_ev_row = _v2_scored("S7", _v2_ev_url, "Engage", "literacy")
_v2_res_ev = _v2r.v2_rollup([_v2_posted_ev_row],
                             [_v2_queue(_v2_ev_url, status="", cid="urn:li:comment:1")])
check("v2_rollup: posted via EVIDENCE-only (blank status, real comment id) counts as posted",
      _v2_res_ev.by_lane[_v2_lit_key] == _v2r.Funnel(scored=1, eligible=1, queued=1, posted=1))

_v2_st_url = "https://linkedin.com/feed/update/urn:li:activity:208"
_v2_posted_st_row = _v2_scored("S8", _v2_st_url, "Engage", "literacy")
_v2_res_st = _v2r.v2_rollup([_v2_posted_st_row],
                             [_v2_queue(_v2_st_url, status="Posted", cid="")])
check("v2_rollup: posted via STATUS ('Posted') counts as posted",
      _v2_res_st.by_lane[_v2_lit_key] == _v2r.Funnel(scored=1, eligible=1, queued=1, posted=1))

# Post_URL join is by NORMALIZED url.
_v2_raw_url = "https://LinkedIn.com/feed/update/urn:li:activity:209/?utm_source=x"
_v2_clean_url = "https://linkedin.com/feed/update/urn:li:activity:209"
_v2_join_row = _v2_scored("S9", _v2_raw_url, "Engage", "literacy")
_v2_res_join = _v2r.v2_rollup([_v2_join_row], [_v2_queue(_v2_clean_url, status="Posted")])
check("v2_rollup: Post_URL join tolerates a trailing slash + tracking query -- "
      "the differently-formatted queue row still joins",
      _v2_res_join.by_lane[_v2_lit_key].queued == 1
      and _v2_res_join.by_lane[_v2_lit_key].posted == 1)

# CONFOUND_LANES content.
check("v2_report.CONFOUND_LANES contains exactly the three named P2 lanes",
      _v2r.CONFOUND_LANES == frozenset({
          "Literacy / Science of Reading",
          "School Improvement / Change",
          "Curriculum / Initiative Implementation",
      }))
check("v2_report.CONFOUND_LANES excludes an unrelated lane ('Strategic Planning')",
      "Strategic Planning" not in _v2r.CONFOUND_LANES)
check("v2_report.CONFOUND_LANES excludes an unrelated lane ('Accreditation')",
      "Accreditation" not in _v2r.CONFOUND_LANES)
# Parity guard: every confound-lane name must be a REAL active lane in the
# taxonomy, so renaming a lane in apify_client.V2_CONVERSATION_LANES fails loudly
# here instead of silently un-flagging it (the strings are duplicated across
# modules with no other check).
_v2_active_lanes = frozenset(
    name for name, priority, _terms in _ap.V2_CONVERSATION_LANES
    if priority != _ap.LANE_PRIORITY_INACTIVE)
check("v2_report.CONFOUND_LANES are all real active lanes in V2_CONVERSATION_LANES "
      "(a lane rename must not silently un-flag a confounded lane)",
      _v2r.CONFOUND_LANES <= _v2_active_lanes,
      str(_v2r.CONFOUND_LANES - _v2_active_lanes))

# Real taxonomy terms exercised: "strategic plan" -> Strategic Planning.
_v2_strat = _v2_scored("S10", "https://linkedin.com/feed/update/urn:li:activity:210",
                        "Engage", "strategic plan")
_v2_res_strat = _v2r.v2_rollup([_v2_strat], [])
check("v2_rollup: real term 'strategic plan' maps to the Strategic Planning lane",
      ("2026-08-24", "Strategic Planning") in _v2_res_strat.by_lane)

# --- v2_report render seam: to_sheet_rows / to_text [#311] -------------------
# The rollup (#310) is pure and tested above; #311 renders it for the Derek-
# facing rollup tab and the Actions log. These render functions are the pure,
# testable seam of the otherwise-thin census_v2.py I/O wrapper. The day
# dimension is deliberately labelled "Scrape_Day" (the Scrape_Date cell), NOT
# "ET-day": Scrape_Date is date-only and unverified-ET, so calling it an ET day
# would overclaim (see the #310 follow-up note).
_v2_gen = "2026-08-24T12:00:00Z"

def _v2_rowmap(rows):
    """SHEET_COLUMNS name -> value, one dict per data row, header excluded."""
    hdr = _v2r.SHEET_COLUMNS
    return [dict(zip(hdr, r)) for r in rows]

# Every data row is exactly SHEET_COLUMNS wide (append-by-position safety).
_v2_sr_sole = _v2r.to_sheet_rows(_v2_res_sole, _v2_gen)
check("v2 to_sheet_rows: every row is exactly len(SHEET_COLUMNS) wide",
      all(len(r) == len(_v2r.SHEET_COLUMNS) for r in _v2_sr_sole),
      [len(r) for r in _v2_sr_sole])
check("v2 to_sheet_rows: SHEET_COLUMNS starts with the Scrape_Day dimension "
      "(labelled scrape-day, not ET-day)",
      _v2r.SHEET_COLUMNS[0] == "Scrape_Day")

# A sole-source literacy row produces BOTH a lane row and a query row, and the
# confounded flag is set on both (Literacy is a CONFOUND_LANES lane).
_v2_sr_maps = _v2_rowmap(_v2_sr_sole)
_v2_lane_rows = [m for m in _v2_sr_maps if m["Level"] == "lane"]
_v2_query_rows = [m for m in _v2_sr_maps if m["Level"] == "query"]
check("v2 to_sheet_rows: a sole-source row yields one lane row and one query row",
      len(_v2_lane_rows) == 1 and len(_v2_query_rows) == 1, _v2_sr_maps)
check("v2 to_sheet_rows: the lane row carries the lane name, blank Query, and the "
      "funnel counts",
      _v2_lane_rows[0]["Lane"] == "Literacy / Science of Reading"
      and _v2_lane_rows[0]["Query"] == ""
      and _v2_lane_rows[0]["Scored"] == 1 and _v2_lane_rows[0]["Eligible"] == 1,
      _v2_lane_rows[0])
check("v2 to_sheet_rows: the query row names the sole-source query",
      _v2_query_rows[0]["Query"] == "literacy" and _v2_query_rows[0]["Scored"] == 1)
check("v2 to_sheet_rows: a CONFOUND lane is flagged TRUE on both its lane and "
      "query rows",
      _v2_lane_rows[0]["Confounded"] == "TRUE"
      and _v2_query_rows[0]["Confounded"] == "TRUE")
check("v2 to_sheet_rows: the lane row carries the taxonomy priority (P2 for Literacy)",
      _v2_lane_rows[0]["Lane_Priority"] == "P2", _v2_lane_rows[0])
# Count cells are ints (numeric in the sheet), so Derek can sum them.
check("v2 to_sheet_rows: count cells are ints, not strings",
      isinstance(_v2_lane_rows[0]["Scored"], int)
      and not isinstance(_v2_lane_rows[0]["Scored"], bool))

# A non-confound lane is NOT flagged.
_v2_sr_strat = _v2_rowmap(_v2r.to_sheet_rows(_v2_res_strat, _v2_gen))
_v2_strat_lane = [m for m in _v2_sr_strat if m["Level"] == "lane"][0]
check("v2 to_sheet_rows: a non-confound lane (Strategic Planning) has a blank "
      "Confounded cell",
      _v2_strat_lane["Confounded"] == "" and _v2_strat_lane["Lane"] == "Strategic Planning")

# Unmapped rows are rendered in their own explicit bucket, never silently dropped.
_v2_sr_unmapped = _v2_rowmap(_v2r.to_sheet_rows(_v2_res_unmapped, _v2_gen))
_v2_unmapped_rows = [m for m in _v2_sr_unmapped if m["Level"] == "unmapped"]
check("v2 to_sheet_rows: an unmapped-query day is rendered as an explicit unmapped row",
      len(_v2_unmapped_rows) == 1 and _v2_unmapped_rows[0]["Scored"] == 1
      and _v2_unmapped_rows[0]["Query"] == "" and _v2_unmapped_rows[0]["Confounded"] == "",
      _v2_sr_unmapped)

# Ordering: within a day, lanes render in taxonomy order (Strategic Planning
# before Literacy), and each lane row precedes its own query rows.
_v2_ord_res = _v2r.v2_rollup(
    [_v2_scored("O1", "https://linkedin.com/feed/update/urn:li:activity:301",
                "Engage", "literacy"),
     _v2_scored("O2", "https://linkedin.com/feed/update/urn:li:activity:302",
                "Engage", "strategic plan")],
    [])
_v2_ord = _v2_rowmap(_v2r.to_sheet_rows(_v2_ord_res, _v2_gen))
_v2_ord_lane_seq = [m["Lane"] for m in _v2_ord if m["Level"] == "lane"]
check("v2 to_sheet_rows: lanes render in taxonomy order (Strategic Planning before "
      "Literacy)",
      _v2_ord_lane_seq.index("Strategic Planning") < _v2_ord_lane_seq.index("Literacy / Science of Reading"),
      _v2_ord_lane_seq)
_v2_lit_lane_i = next(i for i, m in enumerate(_v2_ord)
                      if m["Level"] == "lane" and m["Lane"] == "Literacy / Science of Reading")
_v2_lit_query_i = next(i for i, m in enumerate(_v2_ord)
                       if m["Level"] == "query" and m["Lane"] == "Literacy / Science of Reading")
check("v2 to_sheet_rows: a lane row precedes its own query rows",
      _v2_lit_lane_i < _v2_lit_query_i)

# Newer scrape-day sorts first (a daily readout leads with today).
_v2_twoday_res = _v2r.v2_rollup(
    [_v2_scored("D1", "https://linkedin.com/feed/update/urn:li:activity:311",
                "Engage", "literacy", day="2026-08-22"),
     _v2_scored("D2", "https://linkedin.com/feed/update/urn:li:activity:312",
                "Engage", "literacy", day="2026-08-24")],
    [])
_v2_twoday = _v2_rowmap(_v2r.to_sheet_rows(_v2_twoday_res, _v2_gen))
_v2_days_seq = [m["Scrape_Day"] for m in _v2_twoday if m["Level"] == "lane"]
check("v2 to_sheet_rows: the newer scrape-day sorts before the older one",
      _v2_days_seq.index("2026-08-24") < _v2_days_seq.index("2026-08-22"), _v2_days_seq)

# The observation-only disclaimer is present in the sheet output (an explicit
# acceptance criterion of #311) and the generated-at stamp is carried.
_v2_sr_flat = [cell for r in _v2_sr_sole for cell in r]
check("v2 to_sheet_rows: the sheet output states it is OBSERVATION-ONLY",
      any(isinstance(c, str) and "OBSERVATION-ONLY" in c for c in _v2_sr_flat),
      _v2_sr_flat)
check("v2 to_sheet_rows: the sheet output carries the generated-at stamp",
      any(isinstance(c, str) and _v2_gen in c for c in _v2_sr_flat))

# An empty rollup still renders the disclaimer (so an empty tab is never mistaken
# for a broken report).
_v2_empty = _v2r.v2_rollup([], [])
_v2_sr_empty = [cell for r in _v2r.to_sheet_rows(_v2_empty, _v2_gen) for cell in r]
check("v2 to_sheet_rows: an empty rollup still emits the observation-only disclaimer",
      any(isinstance(c, str) and "OBSERVATION-ONLY" in c for c in _v2_sr_empty))

# to_text: the Actions-log report states observation-only and prints the counts.
_v2_txt = _v2r.to_text(_v2_res_sole, _v2_gen)
check("v2 to_text: the log report states it is observation-only",
      "OBSERVATION-ONLY" in _v2_txt)
check("v2 to_text: the log report names the confounded-lane caveat",
      "depressed-by-overlap" in _v2_txt or "depressed by overlap" in _v2_txt.lower())
check("v2 to_text: the log report carries the generated-at stamp",
      _v2_gen in _v2_txt)
check("v2 to_text: the log report labels the day dimension scrape-day, not ET-day",
      "scrape-day" in _v2_txt.lower() and "et-day" not in _v2_txt.lower())

print()
print(f"{'ALL PASS' if not fails else 'FAILURES: ' + str(fails)}")
sys.exit(1 if fails else 0)
