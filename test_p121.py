"""Offline tests for rubric P121 / reply rules Patch 2 (Derek 2026-10-05): four
more hard comment fingerprints, and the reply sender's send-time hold on the
five banned voice phrases. No network: auto_reply.select is pure."""
from datetime import date

from src.auto_reply import REPLY_BANNED_LABELS, reply_banned_phrases, select
from src.mechanical_checks import COMMENT_FINGERPRINT_RES, check_comment
from src.surface_preflight import (REPLY_RULES_PATH, check_fingerprint_parity,
                                   check_reply_banned_parity)

_failures = 0


def check(label, cond, detail=""):
    global _failures
    print(("PASS " if cond else "FAIL ") + label + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        _failures += 1


PAD = (" This response stays specific to the author's concrete example and adds one useful"
       " observation in plain language without turning the reply into a lecture.")
LABELS = {label for label, _ in COMMENT_FINGERPRINT_RES}


def fails_with(text, label):
    r = check_comment(text + PAD)
    return (not r.ok) and any(f"P117 comment fingerprint: {label}" == f for f in r.failures)


# --- Comments: the four new labels, each rejected mid-sentence --------------
NEW = {
    "quietly": "The plan works until the support quietly fades by spring.",
    "cabinet": "That lands differently at the cabinet table than in a classroom.",
    "what's the read": "When teams meet, what's the read on whether it took?",
    "keep turning over": "The part I keep turning over is the follow-through.",
}
for label, text in NEW.items():
    check(f"P121: '{label}' is a hard fingerprint label", label in LABELS)
    check(f"P121: '{label}' rejected mid-sentence", fails_with(text, label))

# Close inflections the label promises.
for label, text in [
    ("cabinet", "Both cabinets met twice."),
    ("what's the read", "So what’s the read after a month?"),
    ("what's the read", "And what is the read from teachers?"),
    ("what's the read", "Whats the read from the building?"),
    ("keep turning over", "I keep turning it over in my head."),
    ("keep turning over", "She kept turning over the same question."),
    ("keep turning over", "He keeps turning that over."),
    ("quietly", "Quietly, the team adjusted."),
]:
    check(f"P121 inflection rejected: {text!r}", fails_with(text, label))

# "I keep coming back to" was already covered by P117 -- pinned, not re-added.
check("P121: 'I keep coming back to' rejected by the existing P117 label",
      fails_with("The piece I keep coming back to is the follow-through.", "keep coming back to"))
check("P121: no duplicate 'I keep coming back to' label added", "i keep coming back to" not in LABELS)

# Look-alikes that must NOT fire (word boundaries).
for text in ["The quiet hallway changed the tone.", "Cabinetry class was full.",
             "What's the reading list for next term?", "They turned over the keys in June.",
             "Keep turning the pages over time."]:
    r = check_comment(text + PAD)
    check(f"P121 look-alike passes: {text!r}", not any("P117 comment fingerprint" in f for f in r.failures),
          r.failures)

# Stated proxy cost: a legitimate K-12 "cabinet" is also rejected (Derek's call).
check("P121 PROXY COST: a superintendent's leadership cabinet is also rejected (stated trade-off)",
      fails_with("The superintendent's cabinet reviewed it.", "cabinet"))

# --- Parity: comment surfaces -----------------------------------------------
check("P121: fingerprint parity clean across rubric + generation + repair", check_fingerprint_parity() == [])
check("P121: parity fires if code drops 'quietly'",
      any("does not reject it" in p and "quietly" in p
          for p in check_fingerprint_parity(code_labels=sorted(LABELS - {"quietly"}))))

# --- Replies: the send-time hold --------------------------------------------
check("P121: REPLY_BANNED_LABELS is the five Derek named",
      set(REPLY_BANNED_LABELS) == {"quietly", "cabinet", "what's the read", "keep turning over",
                                   "keep coming back to"}, REPLY_BANNED_LABELS)
check("P121: every reply label is a comment fingerprint (one shared definition)",
      set(REPLY_BANNED_LABELS) <= LABELS)
check("P121: reply_banned_phrases finds two in one draft, in COMMENT_FINGERPRINT_RES order",
      reply_banned_phrases("It quietly breaks, and I keep coming back to that.") == ["keep coming back to", "quietly"],
      reply_banned_phrases("It quietly breaks, and I keep coming back to that."))
check("P121: reply_banned_phrases clean draft -> []", reply_banned_phrases("Thanks, Megan. What do you look for?") == [])
check("P121: reply_banned_phrases tolerates blank/None", reply_banned_phrases("") == [] and reply_banned_phrases(None) == [])
check("P121: replies do NOT inherit the rest of the comment list ('stands out' allowed in a reply)",
      reply_banned_phrases("That line stands out to me.") == [])


def row(n, draft, acct="A"):
    return {"_sheet_row": n, "Reply_Status": "ready", "Reply_Draft": draft, "Reply_Sent_Date": "",
            "Posted_By_Account": acct, "Author_Name": f"Author {n}", "Author_Provider_ID": f"P{n}"}


sel = select([row(2, "Plain and short. What do you look for?"),
              row(3, "Where the assumption quietly breaks."),
              row(4, "At the cabinet table, what's the read?")], date(2026, 10, 5), daily_cap=5)
check("P121: select never picks a banned ready reply", [p["_sheet_row"] for p in sel["picks"]] == [2],
      [p["_sheet_row"] for p in sel["picks"]])
check("P121: held rows reported by row with their phrases",
      sel["blocked_banned"] == [{"row": 3, "name": "Author 3", "phrases": ["quietly"]},
                                {"row": 4, "name": "Author 4", "phrases": ["cabinet", "what's the read"]}],
      sel["blocked_banned"])
check("P121: ready_candidates excludes held rows", sel["ready_candidates"] == 1, sel["ready_candidates"])
clean = select([row(2, "Plain."), row(3, "Also plain.")], date(2026, 10, 5), daily_cap=5)
check("P121: clean batch -> nothing held, all picked",
      clean["blocked_banned"] == [] and [p["_sheet_row"] for p in clean["picks"]] == [2, 3])
unready = select([{**row(5, "quietly"), "Reply_Status": ""}], date(2026, 10, 5))
check("P121: a non-ready banned draft is not reported as held (only ready rows are)",
      unready["blocked_banned"] == [])

# --- Parity: reply governor doc ---------------------------------------------
doc = REPLY_RULES_PATH.read_text(encoding="utf-8")
check("P121: reply doc list matches REPLY_BANNED_LABELS", check_reply_banned_parity() == [])
check("P121: reply parity fires when the doc drops a phrase",
      any("does not list it" in p and "cabinet" in p
          for p in check_reply_banned_parity(doc_text=doc.replace('"cabinet", ', "", 1))))
check("P121: reply parity fires when the doc lists a phrase code lacks",
      any("REPLY_BANNED_LABELS does not" in p
          for p in check_reply_banned_parity(code_labels=tuple(l for l in REPLY_BANNED_LABELS if l != "quietly"))))
check("P121: reply parity fires on a missing anchor",
      any("could not locate" in p for p in check_reply_banned_parity(doc_text="nothing here")))
check("P121: inflection examples in the note are not swept into the list",
      "i keep turning it over" not in {p for p in check_reply_banned_parity()} and check_reply_banned_parity() == [])

import inspect
from src import surface_preflight as _sp
check("P121: check_reply_banned_parity is wired into check_surfaces",
      "check_reply_banned_parity()" in inspect.getsource(_sp.check_surfaces))

raise SystemExit(1 if _failures else 0)
