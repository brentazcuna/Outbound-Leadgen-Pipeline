"""Offline regression tests for rubric P119: the verdict-opener detector, its
never-drop repair route in the generation ladder, the kill switch, and the run
summary telemetry. No network: complete_json is scripted."""
from datetime import date

from src import generation as _gen
from src.config import Config
from src.mechanical_checks import check_comment, verdict_opener

_failures = 0


def check(label: str, condition: bool, detail: str = "") -> None:
    global _failures
    print(("PASS " if condition else "FAIL ") + label + (f"  [{detail}]" if detail and not condition else ""))
    if not condition:
        _failures += 1


# --- Detector: each shape fires, with a "The..." AND a "You..." subject -----
FIRES = {
    "is the [assessment]": "The two-rulebooks point is the one that would make a district stop cold.",
    "you-subject": "You naming this as something that belongs in a strategic plan is the part that catches me.",
    "is what [verb]s": "The sequencing claim is what makes this more than the usual SEL post.",
    "graded move": "The company comparison is a sharp way to name the gap.",
    "reflective tag (turning over)": "The finding I keep turning over is how the same app flopped in one room.",
    "reflective tag (I'd sit with)": "The 91% I'd sit with for a while before reading the rest.",
    "does a lot of work": "The 6:00 PM Tuesday line does a lot of work here.",
    "is the whole game": "Grouping by skill instead of score is the whole game.",
    "graded verb": "The line that the year of using a curriculum teaches the curriculum rings true.",
    "determiner That": "That 25/75 split is the honest reframe, because most plans are really just the retreat.",
    "non-The subject (row 869)": "Cross-department collaboration is the part that stands out here.",
}
for name, sent in FIRES.items():
    check(f"verdict_opener fires: {name}", verdict_opener(sent + " A second sentence follows.") is not None,
          str(verdict_opener(sent)))

# --- Detector: no fire on openers that are NOT a verdict about the post -----
QUIET = {
    "congratulations": "Congratulations on the kickoff, and on drawing a real turnout.",
    "reaction, a/an thing": "Day 1 of a full year is a great thing to be this fired up about.",
    "'lands as' is not a grade": "This lands as a launch announcement, so first off, congratulations.",
    "connection to own experience": "The reframe that the evidence already exists matches what I've seen in accreditation work.",
    "subordinate-clause claim (row 1017)": "You drew a line leaders blur, because alignment is the part you can show in a document.",
    "subordinate-clause claim (row 835)": "You're pointing at something leaders find out late, that the read on it was the thing missing.",
    "personal-experience 'is one I've'": "The distinction between listening and honoring is one I've watched break down.",
    "direct question": "What made you decide to put the math and English teachers in the same room?",
}
for name, sent in QUIET.items():
    check(f"verdict_opener quiet: {name}", verdict_opener(sent + " A second sentence follows.") is None,
          str(verdict_opener(sent)))
# Only the FIRST sentence is inspected.
check("verdict_opener ignores the shape in a LATER sentence",
      verdict_opener("Congratulations on the launch. The pairing is the part that matters.") is None)
check("verdict_opener: empty / None text -> None", verdict_opener("") is None and verdict_opener(None) is None)
# Stated misses, pinned so a future widening is a deliberate, visible edit.
check("KNOWN MISS pinned: 'is where this connects' is not detected",
      verdict_opener("The shift is where this connects to education most cleanly.") is None)
check("KNOWN MISS pinned: 'is one I don't see' is not detected",
      verdict_opener("The pretesting point is one I don't see leaders name often.") is None)

# --- Config kill switch -------------------------------------------------------
check("Config.verdict_opener_repair_enabled: missing -> TRUE (default ON)",
      Config(raw={}).verdict_opener_repair_enabled is True)
check("Config.verdict_opener_repair_enabled: FALSE (any case/space) -> OFF",
      Config(raw={"verdict_opener_repair_enabled": " false "}).verdict_opener_repair_enabled is False)
check("Config.verdict_opener_repair_enabled: blank or a typo leaves it ON (only FALSE disables)",
      Config(raw={"verdict_opener_repair_enabled": ""}).verdict_opener_repair_enabled is True
      and Config(raw={"verdict_opener_repair_enabled": "no"}).verdict_opener_repair_enabled is True)

# --- Ladder: the never-drop repair route -------------------------------------
VERD = ("The two-rulebooks point is the one that would make a district stop cold. Most boards never see both "
        "documents side by side, so the gap only shows up when a family asks which rule applies to their kid.")
YOU = ("You naming this as something that belongs in a strategic plan is the part that catches me. Most plans "
       "list the goal and skip the owner, so the work drifts the moment the retreat ends and nobody is sure who holds it.")
CLEAN = ("Two rulebooks for the same building would make a district stop cold. Most boards never see both "
         "documents side by side, so the gap only shows up when a family asks which rule applies to their kid.")
HARD_FAIL_VERD = VERD.replace("stop cold.", "stop cold!")  # verdict + a HARD failure (P27)
ROW = {"Post_Text": "Two rulebooks, one building. " + "x" * 400, "Author_Name": "A", "Author_Headline": "",
       "Post_Date": "2026-07-01", "Post_URL": "https://x/p119", "Total_Score": "50", "ACTION": "Engage",
       "Engage_Before": "2099-01-01", "_sheet_row": 2, "Qualification_Type": "",
       "Scrape_Date": date.today().isoformat()}

_calls = []


def _script(outputs):
    outs = list(outputs)

    def f(system, user, max_tokens=2000):
        _calls.append((system, user))
        return {"comment": outs.pop(0)}
    return f


_orig = _gen.complete_json
try:
    # 1. Verdict draft -> REPAIR with the first-sentence fix -> clean -> accepted in 2 calls.
    _calls.clear(); stats = {}
    _gen.complete_json = _script([VERD, CLEAN])
    c, note, *_ = _gen._generate_one("GENSYS", ROW, 2, verdict_repair=True, verdict_stats=stats)
    check("ladder: verdict draft is repaired and the clean repair is accepted (2 calls)",
          c == CLEAN and len(_calls) == 2, f"{note} calls={len(_calls)}")
    check("ladder: the 2nd call is the REPAIR pass (repair prompt, not the rubric embed)",
          len(_calls) > 1 and "mechanical-repair" in _calls[1][0])
    check("ladder: the repair instruction names the FIRST SENTENCE only, and the detected shape",
          len(_calls) > 1 and "rewrite ONLY the first sentence" in _calls[1][1]
          and "is the [assessment]" in _calls[1][1], _calls[1][1][:160] if len(_calls) > 1 else "")
    check("ladder: verdict_stats records the route", stats.get("seen") is True, str(stats))

    # 2. The you-subject form is routed identically.
    _calls.clear()
    _gen.complete_json = _script([YOU, CLEAN])
    c, *_ = _gen._generate_one("GENSYS", ROW, 2, verdict_repair=True, verdict_stats={})
    check("ladder: a 'You...' verdict opener is routed and repaired too", c == CLEAN and len(_calls) == 2)

    # 3. NEVER DROP: repair and regen both keep the shape -> the draft is QUEUED, not dropped.
    _calls.clear(); stats = {}
    # [P146] 4 calls: fresh, repair, fresh, then ONE extra repair of the last
    # fresh draft (the last budgeted attempt was a fresh generation, hard-clean, unfixed).
    _gen.complete_json = _script([VERD, VERD, VERD, VERD])
    c, note, *_ = _gen._generate_one("GENSYS", ROW, 2, verdict_repair=True, verdict_stats=stats)
    check("ladder NEVER DROPS: an unfixable verdict opener is QUEUED (comment returned, not None)",
          c == VERD and len(_calls) == 4 and "mechanical-repair" in _calls[3][0],
          f"c={c!r} note={note!r} calls={len(_calls)}")
    check("ladder: the later full regen carries the same named fix as feedback",
          len(_calls) == 4 and _calls[2][0] == "GENSYS" and "rewrite ONLY the first sentence" in _calls[2][1])

    # 4. A repair that ADDS a hard failure does not lose the queued fallback.
    _calls.clear()
    _gen.complete_json = _script([VERD, HARD_FAIL_VERD, HARD_FAIL_VERD])
    c, *_ = _gen._generate_one("GENSYS", ROW, 2, verdict_repair=True, verdict_stats={})
    check("ladder: a repair that breaks a hard check still queues the earlier hard-clean draft",
          c == VERD, repr(c))

    # 5. The route never RESCUES a hard failure: verdict + hard fail on every attempt -> dropped.
    _calls.clear()
    _gen.complete_json = _script([HARD_FAIL_VERD, HARD_FAIL_VERD, HARD_FAIL_VERD])
    c, note, *_ = _gen._generate_one("GENSYS", ROW, 2, verdict_repair=True, verdict_stats={})
    check("ladder: a HARD failure is still a drop (the verdict route is not in hard_ok and rescues nothing)",
          c is None and "exclamation" in note, f"c={c!r} note={note!r}")

    # 6. Kill switch OFF: the verdict draft is accepted on the first call, no repair.
    _calls.clear(); stats = {}
    _gen.complete_json = _script([VERD, CLEAN, CLEAN])  # spares: a leak must FAIL, not crash
    c, *_ = _gen._generate_one("GENSYS", ROW, 2, verdict_repair=False, verdict_stats=stats)
    check("kill switch OFF: verdict draft accepted in 1 call, never routed",
          c == VERD and len(_calls) == 1 and not stats.get("seen"))

    # 7. A clean draft takes the fast path (no extra call) with the switch ON.
    _calls.clear(); stats = {}
    _gen.complete_json = _script([CLEAN])
    c, *_ = _gen._generate_one("GENSYS", ROW, 2, verdict_repair=True, verdict_stats=stats)
    check("switch ON: a clean opener costs no extra call and is not routed",
          c == CLEAN and len(_calls) == 1 and not stats.get("seen"))
finally:
    _gen.complete_json = _orig

# --- Caller: kill switch is threaded from cfg, and the run summary reports it --
class _Cfg:
    regen_max_cycles = 2
    stance_critique_enabled = False

    def __init__(self, on):
        self.verdict_opener_repair_enabled = on


_seen_kwargs = []
_orig_one = _gen._generate_one


def _fake_one(system, row, max_cycles, closer_counts=None, family_counts=None, allowance=10 ** 6,
              recent_families=None, recent_value_props=None, recent_thesis=None,
              stance_critique=False, recent_style_comments=None, opener_counts=None,
              verdict_repair=False, verdict_stats=None):
    _seen_kwargs.append(verdict_repair)
    out = row["_out"]
    if verdict_repair and row.get("_routed") and verdict_stats is not None:
        verdict_stats["seen"] = True
    return out, "", [], None, None, 0, False


try:
    _gen._generate_one = _fake_one
    rows = [dict(ROW, Author_Name="Fixed", _out=CLEAN, _routed=True),
            dict(ROW, Author_Name="Stuck", _out=VERD, _routed=True, Post_URL="https://x/2")]
    ents, dropped, _m, _p36, fam, _vp = _gen.generate_comments(rows, _Cfg(True))
    check("caller threads cfg.verdict_opener_repair_enabled into the ladder", _seen_kwargs[-2:] == [True, True],
          str(_seen_kwargs))
    check("run summary: VERDICT OPENER segment counts routed / fixed / queued-with-shape",
          "VERDICT OPENER: 2 routed, 1 fixed, 1 queued with the shape" in fam and "Stuck" in fam, fam[-220:])
    _seen_kwargs.clear()
    ents, dropped, _m, _p36, fam, _vp = _gen.generate_comments(
        [dict(ROW, Author_Name="Off", _out=VERD, _routed=False)], _Cfg(False))
    check("kill switch OFF: ladder gets verdict_repair=False and the summary says report-only",
          _seen_kwargs == [False] and "VERDICT OPENER (repair OFF, report-only): 0 routed, 0 fixed, 1 queued" in fam,
          fam[-200:])
finally:
    _gen._generate_one = _orig_one

raise SystemExit(1 if _failures else 0)
