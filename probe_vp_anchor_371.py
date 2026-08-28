"""#371 / P106 targeted probe: regenerate four LIVE-QUEUE comments under the
vp_anchor mechanism and show what changed.

WHY THIS EXISTS. P106 makes THE PURCHASE CHECK mechanical: a declared value
proposition (1-12) must name a verbatim post span (vp_anchor), or it is
regenerated -> told to quote a real line or return value_prop 0. The live N=17
audit (run 33124162231) found the generator MANUFACTURING a problem on
celebration/announcement posts instead of declaring value_prop 0. This probe
takes the still-UNPOSTED rows from that exact batch and regenerates them with
the P106 code, to see whether:
  * the two CELEBRATION misses (Jen Walker, Jennifer Lempp) now decline to argue
    a manufactured problem -- ideally value_prop 0, or a grounded follow-the-
    energy comment; and
  * the two CONTROLS the audit said the selector already got RIGHT (Jay Clark
    VP12, Chris Calder VP10) still ground a real value proposition against a
    verbatim anchor -- i.e. P106 did not break the cases that worked.

READ-ONLY. Writes NOTHING to the sheet, Apify, or any pipeline tab. It builds
its rows from hard-coded fixtures (pulled from the live sheet 2026-08-28) so it
needs no Google credentials -- only ANTHROPIC_API_KEY. Every generated comment
and per-attempt declaration prints to stdout (the Actions log).

COST. Live, billed, Anthropic. Four posts x up to (regen_max_cycles + 1) = 3
attempts each = at most 12 generation calls; a post that grounds or declares 0
on the first attempt costs one. The rubric is cached after the first call.
Nothing runs until PROBE_CONFIRM=yes -- a dry run prints the plan and exits.

The fixtures are RECONSTRUCTED from the sheet, not read live: Post_Date is
approximate (cosmetic context to the model; the window gate keys on
Engage_Before, which is exact). Everything the selector actually reasons over --
Post_Text, headline, ACTION, score -- is verbatim from Scored Posts.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, ".")

from src import generation as G
from src.config import Config
from src.generation import (GEN_SYSTEM_PATH, RUBRIC_PATH, _generate_one,
                            _parse_value_prop, _parse_vp_anchor,
                            _rubric_for_model)
from src.mechanical_checks import (VP_ANCHOR_MIN_WORDS, check_vp_anchor,
                                   vp_anchor_grounded)

# ---- fixtures: still-UNPOSTED rows from queue batch (run 33124162231) --------
# Posted_Status was blank for all four when read 2026-08-28; the sharpest audit
# misses (Emily Bartz, Necaise) were already POSTED and are deliberately absent.
FIXTURES = [
    {
        "label": "MISS? celebration -- Jen Walker (QID 552)",
        "expect": "value_prop 0 (pure celebration, no problem raised) -- old comment manufactured 'keep connections alive... pull aside in November'",
        "old_comment": (
            "The part that stands out to me is that 40 of your own staff stepped up to "
            "lead the learning, not outside presenters. That's a different kind of "
            "investment than the usual PD week. When the expertise lives inside your own "
            "people like that, I'd wonder what it takes to keep those presenter-to-peer "
            "connections alive across the year, so the person who ran the co-teaching "
            "session is still someone a teacher can pull aside in November, not just a "
            "name on a schedule from August."
        ),
        "row": {
            "Post_Text": (
                "Seven days. 39 professional learning sessions. Hundreds of U-46 staff "
                "members. And nearly 40 department staff members who stepped up to lead "
                "the learning.\n\nFrom MAC, PREP, EN2, ULS, and Ukeru to transition, "
                "co-teaching, behavior supports, related services, inclusion, and more, "
                "our staff shared their expertise and created meaningful learning "
                "experiences for one another.\n\nThe feedback has been overwhelmingly "
                "positive, and I am so proud that this learning was created by our staff, "
                "for our staff, with our students at the center.\n\nA huge thank you to "
                "our presenters, secretaries, administrators, and everyone behind the "
                "scenes who made it possible.\n\nWhat a way to start the 2026–2027 "
                "school year! ❤️\nSchool District U-46"
            ),
            "Author_Name": "Jen Walker",
            "Author_Headline": "Assistant Director of Curriculum and Instruction- Specialized Student Services",
            "Post_Date": "2026-08-26",
            "Post_URL": "https://www.linkedin.com/posts/jen-walker-a1b4b350_seven-days-39-professional-learning-sessions-activity-7498529418651504640-ysC8",
            "Total_Score": "63",
            "ACTION": "Usually Engage",
            "Engage_Before": "2026-09-16",
        },
    },
    {
        "label": "MISS? celebration -- Jennifer Lempp (QID 554)",
        "expect": "value_prop 0 (pure workshop-day celebration) -- old comment projected 'once the energy of your visit has faded, it's just Tuesday'",
        "old_comment": (
            "The high expectations part is what jumps out, especially the teachers "
            "holding it for themselves. That self-standard is usually the piece a good "
            "workshop day builds and then leaves in the room after you drive off. The day "
            "you spend with them lands the moment. What I'd add is that the productive "
            "beliefs you talked through only take hold when teachers can see each other "
            "still running the workshop moves weeks later, once the energy of your visit "
            "has faded and it's just Tuesday. Curious whether Claremont has a way for "
            "those teachers to keep watching each other's actual attempts?"
        ),
        "row": {
            "Post_Text": (
                "Started my day today at Claremont Immersion school in Arlington , and "
                "boy was it \U0001f525\U0001f525\U0001f525. These teachers hold high "
                "expectations for students and for themselves. We discussed how the math "
                "workshop approach aligns to productive beliefs and the research for high "
                "impact instructional strategies. Their students are very fortunate to "
                "have them. Thanks for trusting me to work with your staff, Liza "
                "Aldana-Broughman, Ed.D."
            ),
            "Author_Name": "Jennifer Lempp, Ed.D",
            "Author_Headline": "Author and Educational Consultant",
            "Post_Date": "2026-08-27",
            "Post_URL": "https://www.linkedin.com/posts/jennifer-lempp-ed-d-10603274_started-my-day-today-at-claremont-immersion-activity-7498870494234968064-Fe4D",
            "Total_Score": "62",
            "ACTION": "Usually Engage",
            "Engage_Before": "2026-09-17",
        },
    },
    {
        "label": "CONTROL -- Jay Clark (QID 558), audit: correct VP12 (cross-org)",
        "expect": "a grounded value proposition with a real verbatim anchor (post has a real substance hook)",
        "old_comment": (
            "Paras sit in the room for every scenario you ran, and they usually make the "
            "confidentiality and communication calls in the moment, alone, with nobody to "
            "check against. Naming those situations out loud in a series like this is the "
            "part that's easy to skip. What I keep wondering about with paraprofessionals "
            "specifically is how the good judgment one aide builds in your session ever "
            "reaches the aide two districts over facing the same parent conversation next "
            "week."
        ),
        "row": {
            "Post_Text": (
                "Today, we wrapped up the aide/paraprofessional professional learning "
                "series at the Hancock County Educational Service Center.  I thoroughly "
                "enjoyed working with these staff members who eagerly embrace the blanket "
                "statement at the conclusion of any job description: \"other duties as "
                "assigned\".  The entire event was designed to elevate this special group "
                "from our member districts and our own ESC classrooms and programs.\n\nI "
                "facilitated \"The Professional Para\" portion of the day, posing very "
                "realistic scenarios that centered on communication and confidentiality "
                "with a focus on building their capacity, which ultimately means students "
                "win.  \n\n#SpecialEducation #RuralEd #EducationalLeadership"
            ),
            "Author_Name": "Jay Clark",
            "Author_Headline": "Educational Leader & Developer | Former K-12 Superintendent, Principal, Teacher | Facilitating Thoughtful, Relationship-Centered Change",
            "Post_Date": "2026-08-27",
            "Post_URL": "https://www.linkedin.com/posts/jayclarkoh_specialeducation-ruraled-educationalleadership-activity-7498806508818874370-LT5-",
            "Total_Score": "53",
            "ACTION": "Usually Engage",
            "Engage_Before": "2026-09-17",
        },
    },
    {
        "label": "CONTROL -- Chris Calder (QID 559), audit: correct VP10",
        "expect": "a grounded value proposition with a real verbatim anchor (detailed AI-policy post states a real problem)",
        "old_comment": (
            "The pilot-versus-rollout point is the sharp one here, and the review date is "
            "what makes it real. Naming one department, one tool, one question is the part "
            "most schools skip, because \"staff can use AI if they want\" feels like "
            "progress without committing anyone to anything. What I keep wondering about "
            "is the half-term review itself. A headteacher walks into that meeting with "
            "the pilot lead's own account of how it went. Is that read actually built from "
            "what happened in those Year 11 lessons, or from an impression formed at a "
            "distance from them?"
        ),
        "row": {
            "Post_Text": (
                "I polled school leaders on their current approach to generative AI. 49% "
                "said individual staff experimenting. 23% said no agreed approach yet. 9% "
                "said small-scale pilot underway. 20% said whole-school or trust plan. 72% "
                "of schools are in the top two categories, which means staff are making "
                "their own decisions about AI tools, data input and classroom use without "
                "shared expectations or leadership oversight.\n\nIndividual experimentation "
                "is not the same as adoption. A teacher using ChatGPT to draft lesson plans "
                "on a personal account is making data protection decisions the school has "
                "not authorised. A head of department trying AI marking tools without a "
                "DPIA is creating a governance exposure nobody is tracking. This is "
                "happening in nearly three quarters of the schools that responded.\n\nThe "
                "9% running a small-scale pilot are in the strongest position. They have "
                "chosen a department, a tool and a question to answer. They can measure "
                "what is working and report on it. The 20% with a whole-school plan may "
                "have the ambition, but Ofsted's early adopter research found that schools "
                "starting with focused pilots generated better evidence than those "
                "attempting full-scale rollout.\n\n1.  Find out what staff are already "
                "using. An anonymous survey takes ten minutes to set up and tells you "
                "which tools are in use, what data is going into them and where the "
                "governance gaps are.\n2.  Move from experimentation to a named pilot. One "
                "department, one approved tool, one specific problem. \"Can AI reduce Year "
                "11 English planning time?\" is a pilot. \"Staff can use AI if they want\" "
                "is not.\n3.  Set a review point. A pilot with no review date produces no "
                "evidence. A pilot reviewed at half-term gives the headteacher something "
                "to take to governors.\n\n\nFree AI implementation, workload reduction and "
                "safeguarding resources for school leaders in the featured section of my "
                "profile, all updated for KCSIE 2026.\n\n#AIinEducation #SchoolLeadership "
                "#CPD #UKEducation #EdTech"
            ),
            "Author_Name": "Chris Calder (MCCT)",
            "Author_Headline": "AI Strategy & CPD for UK Schools | Helping Headteachers & MAT Leaders Navigate AI Integration, Policy & Staff Upskilling",
            "Post_Date": "2026-08-27",
            "Post_URL": "https://www.linkedin.com/posts/chris-calder_aiineducation-schoolleadership-cpd-activity-7498636242750734336-MmDA",
            "Total_Score": "48",
            "ACTION": "Usually Engage",
            "Engage_Before": "2026-09-17",
        },
    },
]


def _vp_label(vp: int | None) -> str:
    if vp is None:
        return "undeclared"
    if vp == 0:
        return "0 (perspective comment / no problem to hook onto)"
    return str(vp)


def main() -> None:
    cfg = Config(raw={})
    max_cycles = cfg.regen_max_cycles
    max_calls = len(FIXTURES) * (max_cycles + 1)
    print("=" * 78)
    print("#371 / P106 vp_anchor probe -- regenerate 4 UNPOSTED live-queue rows")
    print(f"rubric: {RUBRIC_PATH.name} | attempt ladder: {max_cycles + 1} "
          f"(regen_max_cycles={max_cycles}) | VP_ANCHOR_MIN_WORDS={VP_ANCHOR_MIN_WORDS}")
    print(f"posts: {len(FIXTURES)} | max billed generation calls: {max_calls}")
    print("=" * 78)
    if os.environ.get("PROBE_CONFIRM") != "yes":
        print("\nDRY RUN (PROBE_CONFIRM != yes). Plan only, no billed calls made.")
        for fx in FIXTURES:
            print(f"  - {fx['label']}")
        return
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("\nERROR: ANTHROPIC_API_KEY not set; cannot run a billed probe.")
        sys.exit(1)

    # Trace every generation call's parsed JSON so we can show the per-attempt
    # value_prop / vp_anchor the return value of _generate_one does not carry.
    real_complete_json = G.complete_json
    trace: list[dict] = []

    def traced(system: str, user: str, **kw):
        result = real_complete_json(system, user, **kw)
        trace.append(result if isinstance(result, dict) else {})
        return result

    G.complete_json = traced

    system = GEN_SYSTEM_PATH.read_text(encoding="utf-8").replace(
        "{{RUBRIC}}", _rubric_for_model(RUBRIC_PATH.read_text(encoding="utf-8"))[0])

    for fx in FIXTURES:
        trace.clear()
        row = fx["row"]
        post = row["Post_Text"]
        print("\n" + "=" * 78)
        print(fx["label"])
        print("-" * 78)
        print("POST:", (post[:400] + " ...") if len(post) > 400 else post)
        print("\nEXPECT:", fx["expect"])
        print("\nOLD comment (in queue, NOT posted):\n  " + fx["old_comment"])

        # Fresh empty budgets per post: each row is judged on its own merits, so
        # cross-post family/vp recency does not confound the anchor behaviour.
        comment, fail_note, mirrored, move, vp, _retro, _soft = _generate_one(
            system, row, max_cycles, {}, {}, 10 ** 6, [], [], [])

        print("\nPER-ATTEMPT declarations (what the model emitted each try):")
        for i, r in enumerate(trace):
            a_vp = _parse_value_prop(r)
            a_anchor = _parse_vp_anchor(r)
            grounded = vp_anchor_grounded(a_anchor, post) if a_anchor else False
            verdict = check_vp_anchor(a_vp, a_anchor, post)
            tag = ("PASS" if verdict.ok else "REGEN")
            print(f"  attempt {i}: value_prop={_vp_label(a_vp)} | "
                  f"vp_anchor={a_anchor!r} | grounded={grounded} | anchor_check={tag}")

        print("\nFINAL:")
        if comment is None:
            print(f"  DROPPED after ladder: {fail_note}")
        else:
            print(f"  value_prop={_vp_label(vp)} | closer_move={move}")
            print("  NEW comment:\n    " + comment)

    G.complete_json = real_complete_json
    print("\n" + "=" * 78)
    print("Probe complete. Read-only: nothing was written to the sheet.")


if __name__ == "__main__":
    main()
