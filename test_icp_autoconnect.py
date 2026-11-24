"""Offline tests for the auto ICP non-replier connect lane (src/icp_autoconnect.py,
Derek 2026-09-30): the headline keyword rule (fixtures are REAL Engagement Log
headlines, including the false positives and misses found in the read-only
simulation), the scoring F1 gate, the row trigger, per-person dedup, the account
exclusion, first-name parsing, topic checks, note assembly, the four-cell write
plan, the Config key, and run() end to end over stubbed sheets/model/denylist.
No network: every sheet, model and denylist call is stubbed."""
from collections import Counter
from datetime import date

from src import icp_autoconnect as ia
from src.config import Config

_failures = 0


def check(label, cond, detail=""):
    global _failures
    print(("PASS " if cond else "FAIL ") + label + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        _failures += 1


DEREK, ADAM, BRENT = "eKQKCexvSMGP3V5ss9GbQQ", "jdyHpu_eTqeQbQWoQoaUaA", "rQIliTedRbOpg93c7373TA"
TODAY = date(2026, 9, 30)

# --- icp_rank: real headlines -------------------------------------------------
RANK_CASES = [
    ("Superintendent at The School District of Philadelphia", 1),
    ("Superintendent of Proviso Township High School District 209", 1),
    ("Head of School", 1),
    ("Head of School at Lycée Français de New York", 1),
    ("Executive Headteacher at Bath and Wells Multi-Academy Trust", 1),
    ("Depute Head Teacher at Westhill Academy", 2),                       # sim false rank 1
    ("Community Superintendent at Jeffco Public Schools - Colorado", 2),
    ("Assistant Superintendent of Curriculum and Instruction", 2),
    ("Principal @ Buckeye Union High School", 2),
    ("Assistant Principal at Lincoln Middle School", 2),
    ("Director of Curriculum and Instruction @ Saugerties Central Schools | Educational Leader", 2),
    ("Managing Director of Teaching & Learning", 2),
    ("Chief Academic Officer, Metro Nashville Public Schools", 2),
    ("Executive Director at Edinburg C.I.S.D.", 2),                         # sim miss
    ("Proud Superintendent for Community School District 31(Staten Island)/Former Principal/Special Ed", 1),  # sim miss
    ("Executive Director at Collaborative for Exceptional Education", None),
    ("Transformational Superintendent/Founder & CEO of ALIGN Consultant Group/Graduate Professor", None),
    ("Account Executive @ MagicSchool AI | Educator", None),
    ("Founder & Principal Educational Intervention Specialist at MultiModality", None),
    ("Director of Strategic Partnerships @ engage2learn", None),
    ("SVP of Growth | Education Innovator", None),
    ("Former Superintendent | Author and Speaker", None),
    ("Aspiring Principal | Instructional Coach", None),
    ("Retired Head of School", None),
    ("Principal Engineer at EdCo", None),
    ("Designing What Students Deserve | The Principal School Counselor | Student Support Infrastructure", None),  # live preview false positive
    ("Principal Coach | Leadership Development", None),
    ("Superintendent, CCSD | Focused on Academic Achievement, Student Success & Community Trust", 1),
    ("Educator | Leader | Lifelong Learner", None),
    ("", None),
]
for headline, want in RANK_CASES:
    got = ia.icp_rank(headline)
    check(f"icp_rank {headline[:60]!r} -> {want}", got == want, f"got {got}")

# --- f1_top_tier ---------------------------------------------------------------
def scored(f1, unv="No", ver="v2_patched1"):
    return {"F1_Score": f1, "ICP_Unverified": unv, "Scoring_Rubric_Version": ver}


check("f1: V2 45 verified -> top", ia.f1_top_tier(scored("45")))
check("f1: V2 30 verified -> top", ia.f1_top_tier(scored("30")))
check("f1: V2 38 (accreditation body) -> not this lane", not ia.f1_top_tier(scored("38")))
check("f1: V2 15 -> not top", not ia.f1_top_tier(scored("15")))
check("f1: V2 45 but ICP_Unverified=Yes -> closed", not ia.f1_top_tier(scored("45", "Yes")))
check("f1: V2 45 with blank ICP_Unverified -> closed", not ia.f1_top_tier(scored("45", "")))
check("f1: v7 20 verified -> top", ia.f1_top_tier(scored("20", ver="v7_patched59")))
check("f1: v7 14 -> not top", not ia.f1_top_tier(scored("14", ver="v7_patched59")))
check("f1: v7 30 is NOT top on the v7 scale", not ia.f1_top_tier(scored("30", ver="v7_patched59")))
check("f1: unknown rubric version -> closed", not ia.f1_top_tier(scored("45", ver="v9_x")))
check("f1: BLANK version = pre-column v7 row; F1 20 -> top (Jhone Ebert)", ia.f1_top_tier(scored("20", ver="")))
check("f1: BLANK version, F1 45 is not a v7 tier -> closed", not ia.f1_top_tier(scored("45", ver="")))
check("f1: unparseable F1 -> closed", not ia.f1_top_tier(scored("n/a")))
check("f1: '45.0' parses", ia.f1_top_tier(scored("45.0")))

# --- is_trigger_row --------------------------------------------------------------
def row(n, **kw):
    base = {"_sheet_row": n, "Lead_ID": f"L-{n}", "Author_Provider_ID": f"P{n}", "Posted_By_Account": DEREK,
            "Posted_By": "Derek Luebbe", "Initial_Engagement_Date": "2026-09-25", "Author_Name": "Sam Uzwack",
            "Post_URL": f"https://www.linkedin.com/posts/p{n}"}
    base.update(kw)
    return base


check("trigger: Derek row 5 days old, clean -> yes", ia.is_trigger_row(row(1), TODAY, 4))
check("trigger: Adam row -> yes", ia.is_trigger_row(row(1, Posted_By_Account=ADAM), TODAY, 4))
check("trigger: Brent row -> NO (excluded by account id)", not ia.is_trigger_row(row(1, Posted_By_Account=BRENT, Posted_By="Brent Azcuna"), TODAY, 4))
check("trigger: Brent id with Derek's display name -> still NO (keyed on id)",
      not ia.is_trigger_row(row(1, Posted_By_Account=BRENT, Posted_By="Derek Luebbe"), TODAY, 4))
check("trigger: exactly N days -> yes", ia.is_trigger_row(row(1, Initial_Engagement_Date="2026-09-26"), TODAY, 4))
check("trigger: N-1 days -> no", not ia.is_trigger_row(row(1, Initial_Engagement_Date="2026-09-27"), TODAY, 4))
check("trigger: days=0 disables", not ia.is_trigger_row(row(1), TODAY, 0))
check("trigger: ISO timestamp date parses", ia.is_trigger_row(row(1, Initial_Engagement_Date="2026-09-20T10:00:00"), TODAY, 4))
check("trigger: bad date -> no", not ia.is_trigger_row(row(1, Initial_Engagement_Date="last week"), TODAY, 4))
for key in ("Author_Reply_ID", "Connection_Draft", "Connection_Request_Sent_Date", "Connection_Status"):
    check(f"trigger: non-blank {key} -> no", not ia.is_trigger_row(row(1, **{key: "x"}), TODAY, 4))
check("trigger: no provider id -> no", not ia.is_trigger_row(row(1, Author_Provider_ID=""), TODAY, 4))
check("trigger: no Lead_ID -> no", not ia.is_trigger_row(row(1, Lead_ID=""), TODAY, 4))

# --- select_candidates -----------------------------------------------------------
def scored_rec(headline, f1="45", unv="No", ver="v2_patched1", text="Our district is getting more fingerprints on the plan this fall."):
    return {"Author_Headline": headline, "F1_Score": f1, "ICP_Unverified": unv,
            "Scoring_Rubric_Version": ver, "Post_Text": text}


def index_for(rows_and_heads):
    return {ia.normalize_url(r["Post_URL"]): s for r, s in rows_and_heads}


class _Deny:
    def __init__(self, pids): self.pids = set(pids)
    def row_denied(self, r): return r.get("Author_Provider_ID") in self.pids


r_sup = row(10, Author_Provider_ID="SUP")
r_prin = row(11, Author_Provider_ID="PRIN", Posted_By_Account=ADAM, Posted_By="Adam Spencer")
r_vendor = row(12, Author_Provider_ID="VEN")
r_touched = row(13, Author_Provider_ID="TOUCH")
r_touched_other = row(90, Author_Provider_ID="TOUCH", Connection_Status="Skipped: already connected", Initial_Engagement_Date="2026-08-01")
r_replied = row(14, Author_Provider_ID="REP")
r_replied_other = row(91, Author_Provider_ID="REP", Author_Reply_ID="999", Initial_Engagement_Date="2026-08-02")
r_dup_old = row(15, Author_Provider_ID="DUP", Initial_Engagement_Date="2026-09-10")
r_dup_new = row(16, Author_Provider_ID="DUP", Initial_Engagement_Date="2026-09-20")
r_nojoin = row(17, Author_Provider_ID="NOJ")
r_denied = row(18, Author_Provider_ID="DENY")
r_lowf1 = row(19, Author_Provider_ID="LOW")
all_rows = [r_sup, r_prin, r_vendor, r_touched, r_touched_other, r_replied, r_replied_other, r_dup_old, r_dup_new, r_nojoin, r_denied, r_lowf1]
idx = index_for([
    (r_sup, scored_rec("Superintendent of ZCSD")),
    (r_prin, scored_rec("School Principal | Doctor of Education", f1="30")),
    (r_vendor, scored_rec("Account Executive @ MagicSchool AI", f1="30")),
    (r_touched, scored_rec("Head of School")),
    (r_replied, scored_rec("Head of School")),
    (r_dup_old, scored_rec("Principal at Oak Elementary", f1="30")),
    (r_dup_new, scored_rec("Principal at Oak Elementary", f1="30")),
    (r_denied, scored_rec("Superintendent")),
    (r_lowf1, scored_rec("Principal at Pine High", f1="15")),
])
cands, skips = ia.select_candidates(all_rows, idx, TODAY, 4, denied=_Deny({"DENY"}))
pids = [c["Author_Provider_ID"] for c in cands]
check("select: superintendent + Adam principal + one DUP survive", sorted(pids) == ["DUP", "PRIN", "SUP"], str(pids))
check("select: rank 1 ordered first", cands[0]["Author_Provider_ID"] == "SUP" and cands[0]["_rank"] == 1)
check("select: vendor headline skipped as headline_not_icp", skips["headline_not_icp"] == 1, str(skips))
check("select: person with a status on ANOTHER row is skipped", "TOUCH" not in pids and skips["person_already_touched"] >= 1)
check("select: person who replied on ANOTHER row is skipped (replier lane)", "REP" not in pids)
check("select: two trigger rows for one person -> ONE candidate, the most recent",
      pids.count("DUP") == 1 and next(c for c in cands if c["Author_Provider_ID"] == "DUP")["_sheet_row"] == 16)
check("select: duplicate row counted", skips["duplicate_person_row"] == 1, str(skips))
check("select: no Scored Posts join -> skipped, counted", "NOJ" not in pids and skips["no_scored_join"] == 1)
check("select: denylisted -> skipped, counted", "DENY" not in pids and skips["denylisted"] == 1)
check("select: F1 below top tier -> skipped, counted", "LOW" not in pids and skips["f1_below_top_tier"] == 1)
check("select: candidate carries its reason", cands[0]["_reason"] == "F1=45")

# --- first_name ------------------------------------------------------------------
for name, want in [("Dr. Christian Sawyer", "Christian"), ("J. Thomas Woelper", "Thomas"),
                   ("Marnie Hazelton, Ed.D.", "Marnie"), ("Anisa B.", "Anisa"), ("Jérémie Bourdon", "Jérémie"),
                   ("Shannon White- Cleveland", "Shannon"), ("Prof. Ann O'Neil", "Ann"), ("", None), ("123 Org", None)]:
    check(f"first_name {name!r} -> {want}", ia.first_name(name) == want, str(ia.first_name(name)))

# --- clean_topic / validate_topic ------------------------------------------------------
check("clean_topic: lowercases first letter, strips period",
      ia.clean_topic("  Getting more fingerprints on the plan. ") == "getting more fingerprints on the plan")
check("clean_topic: keeps a leading acronym", ia.clean_topic("MTSS rollout across buildings") == "MTSS rollout across buildings")
POST = "Great instructional leadership starts with calibration around what strong instruction looks like."
check("validate: grounded 5-word topic passes", ia.validate_topic("calibrating on instructional expectations", POST) is None,
      str(ia.validate_topic("calibrating on instructional expectations", POST)))
check("validate: 2 words -> word count", ia.validate_topic("instructional calibration", POST) == "topic_word_count")
check("validate: 9 words -> word count", ia.validate_topic("a b c d e f g h instructional", POST) == "topic_word_count")
check("validate: em dash -> dash", ia.validate_topic("calibration — what strong instruction", POST) == "topic_dash")
check("validate: question mark -> forbidden", ia.validate_topic("what strong instruction looks like?", POST) == "topic_forbidden_char_or_term")
check("validate: HuddleUp mention -> forbidden", ia.validate_topic("instruction calibration with HuddleUp", POST) == "topic_forbidden_char_or_term")
check("validate: link -> forbidden", ia.validate_topic("calibration at https://x.co today", POST) == "topic_forbidden_char_or_term")
check("validate: invented topic not in post -> not grounded",
      ia.validate_topic("budget cuts and bus routes", POST) == "topic_not_grounded")
check("validate: stopwords alone do not ground a topic",
      ia.validate_topic("about your work with students", POST) == "topic_not_grounded")

# --- build_note ------------------------------------------------------------------------
note = ia.build_note("Jane", "calibrating on instructional expectations")
check("build_note: exact approved wording",
      note == "Hi Jane, I appreciated your post about calibrating on instructional expectations. I'd like to connect and learn more about your work.", note)
check("build_note: under 200", len(note) < 200)
long_topic = "x" * 120
short = ia.build_note("Jane", long_topic)
check("build_note: falls back to the approved shorter ending when the long one won't fit",
      short is not None and short.endswith(". I'd like to connect.") and len(short) < 200, str(short))
check("build_note: None when nothing fits", ia.build_note("Jane", "y" * 170) is None)

# --- plan_writes -----------------------------------------------------------------------
class _Schema:
    columns = ("Lead_ID", "Author_Name", "Author_Provider_ID", "Posted_By", "Posted_By_Account", "Post_URL",
               "Initial_Engagement_Date", "Author_Reply_ID", "Strategy_Note", "Connection_Draft",
               "Connection_Status", "Connection_Request_Sent_Date", "ICP_Rank")
    def cell(self, name, r): return f"{name}!{r}"
    def all(self): return "ALL"


writes = ia.plan_writes([{"_sheet_row": 7, "_note": "N", "_rank": 1, "_strategy_note": "S", "Posted_By_Account": DEREK}], _Schema())
check("plan_writes: exactly four cells per row", len(writes) == 4)
check("plan_writes: only the four allowed columns",
      {w["range"].split("!")[0] for w in writes} == {"Connection_Draft", "ICP_Rank", "Connection_Status", "Strategy_Note"})
check("plan_writes: status is exactly 'ready'", {w["range"]: w["values"][0][0] for w in writes}["Connection_Status!7"] == "ready")
check("plan_writes: rank written as a string", {w["range"]: w["values"][0][0] for w in writes}["ICP_Rank!7"] == "1")

# --- scope guard: Derek + Adam only, rank 1-2 only ----------------------------------------
def _entry(r, acct, rank, name="Derek Luebbe"):
    return {"_sheet_row": r, "_note": "N", "_rank": rank, "_strategy_note": "S", "Posted_By_Account": acct, "Posted_By": name}


for label, e, want in [
    ("Derek rank 1", _entry(2, DEREK, 1), True),
    ("Adam rank 2", _entry(2, ADAM, 2, "Adam Spencer"), True),
    ("Brent rank 1", _entry(2, BRENT, 1, "Brent Azcuna"), False),
    ("Brent id under Derek's display name", _entry(2, BRENT, 1), False),
    ("Derek rank 3", _entry(2, DEREK, 3), False),
    ("Adam rank 5", _entry(2, ADAM, 5, "Adam Spencer"), False),
    ("Derek no rank", _entry(2, DEREK, None), False),
    ("Derek rank as string '1'", _entry(2, DEREK, "1"), False),
    ("unknown account rank 1", _entry(2, "someoneElse", 1), False),
    ("blank account rank 1", _entry(2, "", 1), False),
]:
    check(f"in_lane_scope: {label} -> {want}", ia.in_lane_scope(e) is want)

mixed = ia.plan_writes([_entry(2, DEREK, 1), _entry(3, BRENT, 1, "Brent Azcuna"), _entry(4, ADAM, 3, "Adam Spencer"),
                        _entry(5, ADAM, 2, "Adam Spencer")], _Schema())
check("plan_writes: Brent and rank-3 entries get no cells; in-scope rows keep all four",
      sorted({int(w["range"].split("!")[1]) for w in mixed}) == [2, 5] and len(mixed) == 8,
      str([w["range"] for w in mixed]))
check("plan_writes: an all-out-of-scope batch writes nothing",
      ia.plan_writes([_entry(3, BRENT, 2, "Brent Azcuna"), _entry(4, DEREK, 4)], _Schema()) == [])

# --- Config key -------------------------------------------------------------------------
for raw, want in [({}, 4), ({"auto_connect_nonreplier_days": ""}, 4), ({"auto_connect_nonreplier_days": "0"}, 0),
                  ({"auto_connect_nonreplier_days": "7"}, 7), ({"auto_connect_nonreplier_days": "4.0"}, 4),
                  ({"auto_connect_nonreplier_days": "-3"}, 0), ({"auto_connect_nonreplier_days": "four"}, 0)]:
    got = Config(raw=raw).auto_connect_nonreplier_days
    check(f"config auto_connect_nonreplier_days {raw} -> {want}", got == want, str(got))

# --- run(): end to end over stubs ---------------------------------------------------------
def to_values(rows):
    return [[str(r.get(c, "")) for c in _Schema.columns] for r in rows]


def scored_values(pairs):
    cols = ia._SCORED_COLS
    out = [[] for _ in cols]
    for r, s in pairs:
        vals = {"Post_URL": r["Post_URL"], "Post_Text": s["Post_Text"], "Author_Headline": s["Author_Headline"],
                "F1_Score": s["F1_Score"], "ICP_Unverified": s["ICP_Unverified"], "Scoring_Rubric_Version": s["Scoring_Rubric_Version"]}
        for i, c in enumerate(cols):
            out[i].append([vals[c]])
    return out


def run_with(rows, pairs, topics, *, reread_rows=None, days="4"):
    """rows are sheet rows 2..; topics maps Author_Provider_ID -> topic str or Exception."""
    state = {"writes": None, "alerts": [], "model_calls": 0, "reads": 0}
    reads = [to_values(rows), to_values(reread_rows if reread_rows is not None else rows)]

    def get_values(rng):
        state["reads"] += 1
        return reads[min(state["reads"] - 1, 1)]

    ia.sheets.load_engagement_schema = lambda: _Schema()
    ia.sheets.get_values = get_values
    ia.sheets.batch_get_values = lambda ranges: scored_values(pairs)
    ia.sheets.verify_engagement_schema_fresh = lambda s: None
    ia.sheets.batch_update_values = lambda data: state.__setitem__("writes", data)
    ia.denylist_mod.load = lambda: _Deny(set())
    ia.run_log.alert = lambda subj, body: state["alerts"].append(subj)

    def fake_model(system, user, max_tokens=0):
        state["model_calls"] += 1
        for pid, t in topics.items():
            if f"PID:{pid}" in user:
                if isinstance(t, Exception):
                    raise t
                return {"topic": t}
        return {"topic": ""}
    ia.complete_json = fake_model
    real_build = ia._build_user_message
    ia._build_user_message = lambda r, s: real_build(r, s) + f"PID:{r['Author_Provider_ID']}"
    try:
        summary = ia.run(Config(raw={"auto_connect_nonreplier_days": days}), today=TODAY)
    finally:
        ia._build_user_message = real_build
    return summary, state


TEXT = "Our district is getting more fingerprints on the plan this fall."
rr_sup = row(2, Author_Provider_ID="A1", Author_Name="Brian Graham, Ed.D.")
rr_prin = row(3, Author_Provider_ID="A2", Author_Name="Dr. Claudia C. Ortiz", Posted_By_Account=ADAM, Posted_By="Adam Spencer",
              Strategy_Note="Existing note.")
rr_brent = row(4, Author_Provider_ID="A3", Author_Name="Jane Perez", Posted_By_Account=BRENT, Posted_By="Brent Azcuna")
pairs = [(rr_sup, scored_rec("Superintendent of the Grand Island Central School District", text=TEXT)),
         (rr_prin, scored_rec("School Principal | Doctor of Education - EdD", f1="45", text=TEXT)),
         (rr_brent, scored_rec("Instructional Leader | Principal", f1="30", text=TEXT))]
topics = {"A1": "getting more fingerprints on the plan", "A2": "more fingerprints on the district plan", "A3": "the plan"}

s1, st1 = run_with([rr_sup, rr_prin, rr_brent], pairs, topics)
w1 = {w["range"]: w["values"][0][0] for w in (st1["writes"] or [])}
check("run: stamps the Derek superintendent and the Adam principal", s1["stamped"] == 2 and sorted(s1["stamped_rows"]) == [2, 3], str(s1))
check("run: Brent row never considered, never written, never sent to the model",
      not any(k.endswith("!4") for k in w1) and st1["model_calls"] == 2, f"{w1} calls={st1['model_calls']}")
check("run: Derek row gets the exact approved note",
      w1.get("Connection_Draft!2") == "Hi Brian, I appreciated your post about getting more fingerprints on the plan. I'd like to connect and learn more about your work.",
      str(w1.get("Connection_Draft!2")))
check("run: rank 1 written for the superintendent", w1.get("ICP_Rank!2") == "1")
check("run: both stamped ready", w1.get("Connection_Status!2") == "ready" and w1.get("Connection_Status!3") == "ready")
check("run: existing Strategy_Note is kept and the audit tag appended",
      w1.get("Strategy_Note!3", "").startswith("Existing note. Auto ICP lane 2026-09-30: non-replier 5d, rank 2"), str(w1.get("Strategy_Note!3")))
check("run: by_account counted", s1["by_account"] == Counter({"Derek Luebbe": 1, "Adam Spencer": 1}), str(s1["by_account"]))
check("run: no alert on a clean run", st1["alerts"] == [])

s2, st2 = run_with([rr_sup, rr_prin], pairs[:2], {"A1": RuntimeError("overloaded"), "A2": topics["A2"]})
w2 = {w["range"]: w["values"][0][0] for w in (st2["writes"] or [])}
check("run: a model error on one row is recorded and alerted", len(s2["errors"]) == 1 and st2["alerts"], str(s2["errors"]))
check("run: ... and the other row is still stamped (fail-soft per row)", s2["stamped"] == 1 and "Connection_Status!3" in w2)

s3, st3 = run_with([rr_sup], pairs[:1], {"A1": "budget cuts and bus routes"})
check("run: ungrounded topic -> skipped, nothing written", s3["stamped"] == 0 and st3["writes"] is None and s3["skips"]["topic_not_grounded"] == 1, str(s3))

rr_sup_changed = dict(rr_sup, Connection_Status="ready", Connection_Draft="plan pass wrote this")
s4, st4 = run_with([rr_sup, rr_prin], pairs[:2], topics, reread_rows=[rr_sup_changed, rr_prin])
w4 = {w["range"]: w["values"][0][0] for w in (st4["writes"] or [])}
check("run: a row a plan pass touched mid-run is dropped, never overwritten",
      "Connection_Draft!2" not in w4 and s4["skips"]["changed_before_write"] == 1 and s4["stamped"] == 1, str(s4))

s5, st5 = run_with([rr_sup], pairs[:1], topics, days="0")
check("run: days=0 -> disabled, no sheet read, no model call",
      s5.get("disabled") and st5["reads"] == 0 and st5["model_calls"] == 0, str(s5))

s6, st6 = run_with([row(2, Author_Provider_ID="A9", Author_Name="123 Org")], [(row(2), scored_rec("Superintendent", text=TEXT))], {})
check("run: no reliable first name -> skipped before any model call",
      s6["skips"]["no_reliable_first_name"] == 1 and st6["model_calls"] == 0, str(s6))

# Write-time guard: force out-of-scope candidates PAST selection (as a future
# selection regression would) and confirm run() still never writes them.
real_select = ia.select_candidates
rr_brent_r1 = dict(rr_brent, _sheet_row=4, _rank=1, _reason="forced")
rr_sup_r3 = dict(rr_sup, _sheet_row=2, _rank=3, _reason="forced")
rr_prin_ok = dict(rr_prin, _sheet_row=3, _rank=2, _reason="F1=45")
ia.select_candidates = lambda rows, idx, today, days, denied=None: ([rr_sup_r3, rr_prin_ok, rr_brent_r1], Counter())
try:
    s7, st7 = run_with([rr_sup, rr_prin, rr_brent], pairs,
                       {"A1": topics["A1"], "A2": topics["A2"], "A3": "more fingerprints on the plan"})
finally:
    ia.select_candidates = real_select
w7 = {w["range"]: w["values"][0][0] for w in (st7["writes"] or [])}
check("run guard: Brent row and rank-3 row reaching the write step are never written",
      not any(k.endswith("!4") or k.endswith("!2") for k in w7), str(w7))
check("run guard: the in-scope Adam rank-2 row is still stamped",
      w7.get("Connection_Status!3") == "ready" and s7["stamped"] == 1 and s7["stamped_rows"] == [3], str(s7))
check("run guard: blocked rows are counted and alerted",
      s7["skips"]["out_of_scope_at_write"] == 2
      and "ICP auto-connect: out-of-scope rows blocked at write" in st7["alerts"], f"{s7['skips']} {st7['alerts']}")

# --- summary_note --------------------------------------------------------------------------
check("summary_note: disabled -> empty", ia.summary_note({"disabled": True}) == "")
check("summary_note: idle -> empty", ia.summary_note({"stamped": 0, "errors": []}) == "")
check("summary_note: stamped run is described",
      ia.summary_note(s1) == "icp auto-connect: 2 stamped ready (r1 x1, r2 x1; Adam x1, Derek x1) rows [2, 3]", ia.summary_note(s1))

print()
print(f"{'ALL PASS' if not _failures else f'FAILURES: {_failures}'}")
raise SystemExit(1 if _failures else 0)
