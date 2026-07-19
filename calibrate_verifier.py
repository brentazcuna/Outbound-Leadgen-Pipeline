"""Verifier calibration: run the real Stage 4 verifier against the 5 known-
decision queue comments and confirm it agrees with the human record -- with
one deliberate, documented inversion (Christie Schutz Vincelli's row).

PROVENANCE: the 5 rows below, including Queue_ID (1-5) and Generated_Comment
text, were confirmed live against the Comment_Review_Queue tab of the
production sheet (spreadsheetId 1B7V9o1SWgZBNl8TsVLvcRPP4qlGW1WJ7auxOtsgT5Rg)
on 2026-07-20: headers matched QUEUE_COLUMNS exactly, Generated_Comment was
diffed character-for-character against these strings (identical, including
whitespace), and Queue_ID/Reviewer_Decision were pulled directly (1-5;
Approve, Approve, Approve, Approve, Reject). Not inferred from tests_logic.py
or docs -- this is the authoritative live source.

Uses the real src.verifier.verify_batch() -- same input shape as
production: only Generated_Comment (keyed by Queue_ID) crosses the API
boundary, per the P50 context-isolation contract (no post text, no scores,
no drafting reasoning). Does NOT call write_decisions() -- this script
never writes to the sheet. Standalone: not wired into any workflow.

Run: python3 calibrate_verifier.py   (requires ANTHROPIC_API_KEY -- LIVE CALL)
"""
from __future__ import annotations

import sys

sys.path.insert(0, ".")
from src.config import Config
from src.verifier import verify_batch

CALIBRATION_SET = [
    {
        "Queue_ID": "1",
        "Author_Name": "Allan Feltes",
        "Post_URL": "https://www.linkedin.com/posts/allan-feltes_scienceofreading-nycreads-readingrope-activity-7483587371322671104-K-2V",
        "Generated_Comment": "Three days of unpacking Scarborough's Rope is real work. Pairing word recognition with language comprehension is the right frame, not treating them as parallel tracks. Come September, the harder test starts. A teacher who nodded along in the training still has to decide whether this week's plan actually weaves both strands. Most weeks, it's easier to default back to a phonics worksheet instead. Training gives everyone the same map. What happens to it once the room empties out?",
        "known_human_decision": "Approve",
        "expected_verifier_decision": "Approve",
        "note": "",
    },
    {
        "Queue_ID": "2",
        "Author_Name": "Douglas Loomis",
        "Post_URL": "https://www.linkedin.com/posts/douglas-loomis-875ab768_for-years-education-has-often-swung-between-activity-7483266660880130048-s662",
        "Generated_Comment": "On paper, a theory of coherence is easy to write. It's much harder to keep coherent once it reaches a thousand different classrooms with a thousand different starting points. In practice, the real test isn't whether the state and the district agree on paper. By October, a walkthrough either looks like the theory or like whatever each building already knew how to do. Trust doesn't get built by a memo. It gets built the first time a district sees the state hold its own side of the deal.",
        "known_human_decision": "Approve",
        "expected_verifier_decision": "Approve",
        "note": "",
    },
    {
        "Queue_ID": "3",
        "Author_Name": "Leah Mermelstein",
        "Post_URL": "https://www.linkedin.com/posts/leahmermelsteinconsulting_literacyinstruction-curriculumdevelopment-activity-7483830822282813440-LlvP",
        "Generated_Comment": "Most curriculum doesn't get revisited. It gets adopted once and then defended, not re-examined. In most places, reopening it costs more than districts want to spend twice. Making a unit earn its place every single year is the harder, less common choice. Underneath all of it, the real fight is whether that habit survives past this one team and this one document. A district can build a mentor unit. Building a mentor process is a different question. One that outlasts the people who wrote it.",
        "known_human_decision": "Approve",
        "expected_verifier_decision": "Approve",
        "note": "",
    },
    {
        "Queue_ID": "4",
        "Author_Name": "Diana P.",
        "Post_URL": "https://www.linkedin.com/posts/diana-p-865666151_prepped-posted-deepatrissi592-stan-activity-7483562272435544064-eBK2",
        "Generated_Comment": "Structured, low-prep, and predictable is exactly the routine that survives a real school year. Most vocabulary resources fail long before they get evaluated on results. They fail because they take too much prep time to sustain past week three. Once a routine survives that filter, the next question isn't whether it works in one classroom. It's whether it becomes the default for every teacher in that grade, not just one person's good idea. One that leaves when she does.",
        "known_human_decision": "Approve",
        "expected_verifier_decision": "Approve",
        "note": "",
    },
    {
        "Queue_ID": "5",
        "Author_Name": "Christie M. Schutz Vincelli, Ed.D.",
        "Post_URL": "https://www.linkedin.com/posts/christie-m-schutz-vincelli-ed-d-668aa03b_the-middlesex-county-curriculum-council-is-activity-7483284144400035840-faoO",
        "Generated_Comment": "Good sign when a whole curriculum council shows up ready to move from collecting data to actually using it. One strong session doesn't make a habit, though. The real signal isn't today's energy. It's whether Katie's data analysis tomorrow turns into a standing Tuesday routine instead of a one-time follow-up.",
        "known_human_decision": "Reject",
        "expected_verifier_decision": "Approve",
        "note": (
            "Historical sheet decision is Reject, but that was a TEST rejection "
            "during dev/review -- the reviewer at the time called the comment "
            "fine and rejected it only to exercise the workflow, not because "
            "the comment was bad. Correct calibration target is Approve, not "
            "a match against the raw historical Reject."
        ),
    },
]


def main() -> int:
    cfg = Config(raw={})
    pending = [
        {
            "Queue_ID": r["Queue_ID"],
            "Generated_Comment": r["Generated_Comment"],
            "Author_Name": r["Author_Name"],
        }
        for r in CALIBRATION_SET
    ]
    decisions = verify_batch(pending, cfg)
    by_id = {d["row"]["Queue_ID"]: d for d in decisions}

    print(f"{'Queue_ID':8} {'Author':36} {'Known':10} {'Expected':10} {'Verifier':10} Result")
    all_pass = True
    for r in CALIBRATION_SET:
        d = by_id.get(r["Queue_ID"])
        verifier_decision = d["decision"] if d else "MISSING"
        ok = verifier_decision == r["expected_verifier_decision"]
        all_pass = all_pass and ok
        print(
            f"{r['Queue_ID']:8} {r['Author_Name']:36} {r['known_human_decision']:10} "
            f"{r['expected_verifier_decision']:10} {verifier_decision:10} "
            f"{'PASS' if ok else 'FAIL'}"
        )
        if r["note"]:
            print(f"    note: {r['note']}")
        if not ok and d and d.get("failing_rule"):
            print(f"    verifier failing_rule: {d['failing_rule']}")

    print()
    if all_pass:
        print("ALL PASS -- verifier matches the calibration set (5/5 Approve, Christie inversion honored).")
    else:
        print("CALIBRATION FAILURE -- see FAIL rows above. Do not proceed to Phase A until resolved.")
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
