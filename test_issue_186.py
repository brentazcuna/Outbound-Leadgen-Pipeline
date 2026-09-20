"""Offline regression tests for issue #186 / rubric P117."""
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
check("worth sitting with is not an over-broad hard fingerprint", "worth sitting with" not in fingerprint_labels)
check("worth staying with is not an over-broad hard fingerprint", "worth staying with" not in fingerprint_labels)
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
