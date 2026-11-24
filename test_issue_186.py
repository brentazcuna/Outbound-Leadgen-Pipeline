"""Offline regression tests for issue #186 / rubric P117, extended by P118."""
from src.generation import GEN_SYSTEM_PATH, STYLE_MEMORY_RECENT_COMMENTS, build_recent_style_memory
from src.mechanical_checks import COMMENT_FINGERPRINT_RES, check_comment

_failures = 0

def check(label: str, condition: bool) -> None:
    global _failures
    print(("PASS " if condition else "FAIL ") + label)
    if not condition:
        _failures += 1

PAD = " This response stays specific to the author's concrete example and adds one useful observation in plain language without turning the reply into a lecture."
fingerprints = ["You put your finger on", "The part I'd add", "What I’d add", "You're naming the part", "You’ve named the part", "What lands for me", "I keep coming back to"]
for phrase in fingerprints:
    result = check_comment(phrase + PAD)
    check(f"hard fingerprint rejected: {phrase}", (not result.ok) and any("P117 comment fingerprint" in f for f in result.failures))

clean = check_comment("The example about teachers comparing drafts makes the collaboration concrete." + PAD)
check("ordinary post-specific response still passes", clean.ok)
fingerprint_labels = {label for label, _ in COMMENT_FINGERPRINT_RES}
# [P118] REVERSED. P117's implementation asserted these two were "over-broad"
# and left them out of code while the rubric said all nine were mechanically
# rejected. Every posted use (7, incl. queue row 1022 on 2026-09-20) was the
# verdict tell, so they are now hard fingerprints in ANY sentence position.
for phrase in ["worth sitting with", "worth staying with"]:
    check(f"P118: '{phrase}' is a hard fingerprint label", phrase in fingerprint_labels)
    mid = check_comment("The coaching data here is " + phrase + " for a while." + PAD)
    check(f"P118: '{phrase}' rejected MID-sentence (not only as a 'Worth ...ing' closer)",
          (not mid.ok) and any("P117 comment fingerprint: " + phrase in f for f in mid.failures))
# [P118, Derek 2026-09-25] "stands out" in any form, as a verdict.
for form in ["The part that stands out to me is the pairing.", "What stands out is the pairing.",
             "The pairing is what stand out here.", "That line stood out to me.",
             "The pairing is standing out in this plan.", "The part that STANDS OUT is the pairing."]:
    r = check_comment(form + PAD)
    check(f"P118: 'stands out' form rejected: {form[:40]!r}",
          (not r.ok) and any("P117 comment fingerprint: stands out" in f for f in r.failures))
# The proxy's stated cost, pinned so nobody "fixes" it silently: a non-verdict
# use is ALSO rejected (exception defaults closed; it regenerates, never posts).
r = check_comment("A student who stands out in class still needs the same support." + PAD)
check("P118 PROXY COST: a non-verdict 'stands out' is also rejected (accepted, stated trade-off)", not r.ok)
# Word-boundary discrimination: no false fire on look-alikes.
for ok_txt in ["The standout teacher led the session.", "Teachers stand outside the room at dismissal.",
               "The outstanding result came from the pairing."]:
    check(f"P118: no fire on look-alike: {ok_txt[:36]!r}", check_comment(ok_txt + PAD).ok)
# Parity: the code list and all three surfaces agree, and the check fires both ways.
from src.surface_preflight import check_fingerprint_parity, RUBRIC_PATH, GEN_SYSTEM_PATH, REPAIR_SYSTEM_PATH
check("P118 parity: code list matches rubric rule 5 + generation + repair prompts", check_fingerprint_parity() == [])
_gen = GEN_SYSTEM_PATH.read_text(encoding="utf-8")
_drop = _gen.replace('"worth staying with", ', "", 1)
check("P118 parity: FIRES when a surface drops a phrase the code rejects",
      any("does not list it" in p and "generation_system.md" in p for p in check_fingerprint_parity(gen_system_text=_drop)))
check("P118 parity: FIRES when the code drops a phrase the surfaces list",
      any("does not reject it" in p for p in check_fingerprint_parity(code_labels=sorted(fingerprint_labels - {"stands out"}))))
check("P118 parity: FIRES (cannot locate) when a surface loses its list anchor",
      any("could not locate" in p for p in check_fingerprint_parity(repair_text="no list here")))
_rub = RUBRIC_PATH.read_text(encoding="utf-8")  # RAW-RUBRIC-OK: fed to check_fingerprint_parity, which reads the raw FILE by design (parity is a property of the file; check_rubric_embed_integrity inspects the embed)
# The list may end with the period INSIDE the closing curly quote (the v1.44
# rubric's form: ...“worth staying with.” Existing named tells...). The
# live v1.45 rubric no longer ends that way, so pin the branch synthetically.
_synthetic = ("- **NO named AI-tells:** The measured fingerprints are hard backstops: "
              "\u201calpha one,\u201d and \u201cbeta two.\u201d Existing named tells remain banned: "
              "\u201cgamma three.\u201d Prefer plain sentences.")
check("P118 parity: a list ending in a period INSIDE the closing quote stops there (next sentence not swept in)",
      check_fingerprint_parity(rubric_text=_synthetic, gen_system_text='NO AI TELLS [x]: fingerprints "alpha one" and "beta two". Next.',
                               repair_text='No measured comment fingerprints: "alpha one" or "beta two". Next.',
                               code_labels=["alpha one", "beta two"]) == [])
check("P118 parity: the rubric's NEXT sentence of named tells is NOT swept into the fingerprint list",
      check_fingerprint_parity(rubric_text=_rub) == [] and "Existing named tells remain banned" in _rub)
comments = [f"Recent comment number {i} has its own distinct wording." for i in range(10)]
memory = build_recent_style_memory(comments)
check("style memory uses the configured bound", memory.count("RECENT ") == STYLE_MEMORY_RECENT_COMMENTS + 1)
check("style memory keeps newest comment", comments[-1] in memory)
check("style memory drops oldest comments", comments[0] not in memory and comments[1] not in memory)
check("blank style history adds no prompt text", build_recent_style_memory(["", "  "]) == "")
system = GEN_SYSTEM_PATH.read_text(encoding="utf-8")
check("prompt removed the mandatory you-first directive", "Use the you-first form" not in system)
check("prompt removed the preserve-scaffolding directive", "KEEP the scaffolding" not in system)
check("prompt carries the conversational-purpose rule", "CONVERSATIONAL PURPOSE AND VARIETY" in system)
raise SystemExit(1 if _failures else 0)
