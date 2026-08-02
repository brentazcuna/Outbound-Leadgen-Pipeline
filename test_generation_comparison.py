"""Standalone Opus vs. Sonnet comment-generation comparison. NOT part of the
pipeline -- not imported by tests_logic.py, not wired into any workflow
that runs automatically. Never writes to the Sheet, never touches Apify.

Test input: 5 real posts, pulled read-only from the live Scored Posts tab
(spreadsheetId 1B7V9o1SWgZBNl8TsVLvcRPP4qlGW1WJ7auxOtsgT5Rg) on 2026-07-20,
matched by the same 5 activity IDs used in calibrate_verifier.py.
calibrate_verifier.py's data (Author_Name, Post_URL, Generated_Comment only)
doesn't carry the P46 whitelist fields this script needs (Post_Text,
Author_Headline, Post_Date, Total_Score, ACTION, Engage_Before), so this is
a fresh pull rather than a reuse.

For each post, replicates generation.py's _generate_one() prompt-building
exactly: same system prompt (prompts/generation_system.md with {{RUBRIC}}
filled in from rubrics/comment_rubric_v1_6_4.md), same P46-whitelisted user
payload, same JSON response contract. Single-shot per model (no regen
loop) -- this script compares first-draft quality, not the full pipeline's
bounded-retry behavior.

Runs each draft through the real src.mechanical_checks.check_comment() so
mechanical failures are visible separately from tone/register judgment,
which this script does not attempt to automate.

LIVE CALLS: requires ANTHROPIC_API_KEY, makes 3 API requests per post
(15 requests total for 5 posts): one Opus call (default effort,
max_tokens=2000, unchanged from the first run), and two Sonnet 5 calls
(default effort and effort="low", both at max_tokens=4000). Benefits from
the explicit system-prompt caching in src/claude_api.py: the comment
rubric is identical across all 15 calls and gets cached after the first
request per model (cache_control is keyed by exact content, so Opus and
Sonnet calls each populate/hit their own cache).

Background: the first run of this script (2026-07-19, run 29700193193)
failed on every Sonnet 5 call with complete_json() raising
JSONDecodeError on an empty string. Root cause per Anthropic's docs
(platform.claude.com/docs/en/build-with-claude/effort): Sonnet 5 defaults
to "high" effort with adaptive thinking always on, and thinking tokens
count toward the same output_tokens budget as the response text. At
max_tokens=2000, thinking apparently consumed the whole budget before any
text block was emitted. This run raises Sonnet 5's max_tokens to 4000 and
adds an effort="low" comparison run to see the actual thinking_tokens /
output_tokens split at both settings.

Run: python3 test_generation_comparison.py
"""
from __future__ import annotations

import json
import sys

sys.path.insert(0, ".")
from src.claude_api import _FENCE_RE, _send
from src.generation import GEN_SYSTEM_PATH, P46_WHITELIST, RUBRIC_PATH, _rubric_for_model
from src.mechanical_checks import check_comment

# (label, model, max_tokens, effort, show_usage)
# Opus: single call, same settings as the first (successful) run.
# Sonnet 5: two calls -- default effort and effort="low" -- both with the
# raised max_tokens=4000 headroom for adaptive thinking.
RUNS = [
    ("claude-opus-4-8 (default effort)", "claude-opus-4-8", 2000, None),
    ("claude-sonnet-5 (default effort)", "claude-sonnet-5", 4000, None),
    ("claude-sonnet-5 (effort=low)", "claude-sonnet-5", 4000, "low"),
]

# Real rows pulled from the live Scored Posts tab, 2026-07-20 -- same 5
# posts (by activity ID) as calibrate_verifier.py's calibration set.
TEST_POSTS = [
    {
        "Author_Name": "Allan Feltes",
        "Author_Headline": "District Literacy & AI Systems Leader | Secondary MTSS & Intervention Specialist | Ed.D. Candidate",
        "Post_Date": "2026-07-16",
        "Post_URL": "https://www.linkedin.com/posts/allan-feltes_scienceofreading-nycreads-readingrope-activity-7483587371322671104-K-2V",
        "Total_Score": "74",
        "ACTION": "Engage",
        "Engage_Before": "2026-07-19",
        "Post_Text": "We have officially wrapped up our intensive three-day professional learning series focused on the Science of Reading... For years, the education world has relied heavily on the Five Pillars of Literacy... treating them as isolated, check-the-box silos doesn't automatically create skilled readers. Reading is not a set of parallel tracks; as modeled by Scarborough's Reading Rope, it is a complex, active process... We Unpacked: The Six NYC Reads Secondary Literacy Shifts... Cognitive Load & Scarborough's Rope... Morphology & Orthographic Mapping... Thank you to Superintendent Robert Hernandez for his visionary leadership, to the incredible Secondary Literacy Team for facilitating this powerful series, and to our phenomenal District 10 educators and school leaders. Together, we are All Lighting the Way! NYC Public Schools #ScienceOfReading #NYCReads #ReadingRope #District10 #LiteracyMatters #EducationLeadership #CSD10 #ExplicitInstruction #SecondaryLiteracy #CognitiveScience",
    },
    {
        "Author_Name": "Douglas Loomis",
        "Author_Headline": "Retired Superintendent | Amarillo ISD",
        "Post_Date": "2026-07-15",
        "Post_URL": "https://www.linkedin.com/posts/douglas-loomis-875ab768_for-years-education-has-often-swung-between-activity-7483266660880130048-s662",
        "Total_Score": "59",
        "ACTION": "Usually Engage",
        "Engage_Before": "2026-07-19",
        "Post_Text": "For years, education has often swung between competing ideas. Phonics versus whole language. Knowledge versus skills. Teacher autonomy versus state direction... Texas appears to be building an education system around a clear theory of learning... Students build knowledge over time. Knowledge strengthens reading comprehension. Strong literacy supports critical thinking, problem solving, and lifelong learning... However, as the state exercises greater authority, local districts should remain empowered to make decisions that reflect the strengths, challenges, and priorities of the communities they know best… Balance matters! Coherence should not mean uniformity in every detail... After nearly four decades in public education, I have learned that a sound theory is only the starting point... The question is whether we will pair statewide coherence with the local judgment required to make it work for every child. Trust is a two-way street!",
    },
    {
        "Author_Name": "Leah Mermelstein Consulting",
        "Author_Headline": "Literacy Solutions with a Lasting Impact",
        "Post_Date": "2026-07-17",
        "Post_URL": "https://www.linkedin.com/posts/leahmermelsteinconsulting_literacyinstruction-curriculumdevelopment-activity-7483830822282813440-LlvP",
        "Total_Score": "58",
        "ACTION": "Usually Engage",
        "Engage_Before": "2026-07-19",
        "Post_Text": "This is the cover page of our Grade 3, Unit 2 curriculum — Character, Story, and Realistic Fiction. Look closely and you'll notice something: there's a whole section called \"Ongoing Reflection.\" That's not decorative. That's the point.\n\nThis unit is doing three things at once: building reading skill, building writing skill, and building students' knowledge of character and what motivates people in the world around them. All of it grounded in the best research we currently have on how kids learn to read, write, and think.\n\nYesterday and today I've been sitting with a group of brilliant educators, doing something that shouldn't feel rare, but does: slowing down, looking closely at student work, and asking this document to earn its place for another year.\n\nWe revisit it as much as we can, all year long. These two days were a close look — studying student work, returning to the research, updating it as we go.\n\nAnd it's become something bigger than one update. We're now using this unit as a mentor — a model for how to update and build units across the entire district.\n\nHere's what I keep coming back to: this work is not as complicated as the loudest voices make it sound. Somewhere along the way, literacy became a battleground — laws, mandates, fighting over what should be a shared, evolving craft.\n\nI'm fortunate to work somewhere this hasn't been legislated. It leaves room to just do the work. Well. Together.\n\nLast year, that meant studying research, trying new approaches in real classrooms, and — my favorite part — teaching alongside teachers, in their rooms, with their kids. Then studying what happened, together.\n\nNext year, it continues — curriculum and coaching across K-5, teaching lessons straight from this revised work in real classrooms, with this unit as the model guiding the rest.\n\nThe narrative that teachers don't want to be part of this work? I don't see it. I see educators showing up, again and again, ready to make something better for kids. That's the story that doesn't get told loud enough.\n\n#LiteracyInstruction #CurriculumDevelopment #ReadingWriting #TeacherLeadership",
    },
    {
        "Author_Name": "Diana P.",
        "Author_Headline": "Reading Coach | Elementary Education, Staff Development",
        "Post_Date": "2026-07-16",
        "Post_URL": "https://www.linkedin.com/posts/diana-p-865666151_prepped-posted-deepatrissi592-stan-activity-7483562272435544064-eBK2",
        "Total_Score": "47",
        "ACTION": "Usually Engage",
        "Engage_Before": "2026-07-19",
        "Post_Text": "One of the biggest challenges in elementary literacy instruction is helping students move beyond memorizing vocabulary words to truly understanding how words work. To address that challenge, I created an 18-Week Greek & Latin Roots Word Study Program designed specifically for upper elementary students. The program includes 17 high-impact Greek and Latin base words and a built-in review week... As a classroom teacher, I wanted a routine that was predictable for students, low-prep for teachers, and effective for long-term retention... If you teach vocabulary, reading intervention, or upper elementary ELA, I'd love to hear: What strategies have you found most effective for helping students retain academic vocabulary?",
    },
    {
        "Author_Name": "Christie M. Schutz Vincelli, Ed.D",
        "Author_Headline": "Administrator & Consultant in Education Pre-K-12 | Magnolia Consulting Group Partner | Education Consulting in the Tri-State Area and throughout the US",
        "Post_Date": "2026-07-15",
        "Post_URL": "https://www.linkedin.com/posts/christie-m-schutz-vincelli-ed-d-668aa03b_the-middlesex-county-curriculum-council-is-activity-7483284144400035840-faoO",
        "Total_Score": "45",
        "ACTION": "Usually Engage",
        "Engage_Before": "2026-07-19",
        "Post_Text": "Excited to see this partnership come to life! Thank you to Dr. Martin Gurczeski Jr. and the Middlesex County Curriculum Council for the opportunity to work with such an engaged and thoughtful group of school leaders. Today's session focused on helping leaders move beyond simply collecting data to truly using it to drive instructional decisions, strengthen Tier 1 systems, and ensure that every student receives the support they need to succeed. Building data literacy among school and district leaders is one of the most impactful investments we can make in creating sustainable MTSS systems and improving outcomes for students... Katie Leo is going to continue the data analysis tomorrow! #EducationalLeadership #DataDrivenDecisionMaking #MTSS #SchoolLeadership #InstructionalLeadership #Education #ProfessionalLearning #DataTeams #MagnoliaConsultingGroup",
    },
]


def build_system() -> str:
    """Exact replica of generation.py's system-prompt assembly.

    [P72] The word "exact" is the contract: this stopped being true the moment
    generation.py began stripping the patch log, and a comparison harness
    running a prompt production does not send measures nothing. Uses the same
    stripper rather than a second read of the file."""
    _rubric, _ = _rubric_for_model(RUBRIC_PATH.read_text(encoding="utf-8"))
    return GEN_SYSTEM_PATH.read_text(encoding="utf-8").replace(
        "{{RUBRIC}}", _rubric
    )


def build_user(row: dict) -> str:
    """Exact replica of _generate_one()'s user payload (first attempt,
    no regen feedback), using only the P46-whitelisted fields."""
    payload = {k: row[k] for k in P46_WHITELIST}
    return (
        "Write ONE comment for this post per the rubric. Return JSON: "
        '{"comment": "...", "mirrored_terms": ["<any technical/banned-list '
        "word you used ONLY because the post itself uses it (P35 mirror "
        'exception); empty list if none>"]}\n\n'
        + "\n".join(f"{k}: {v}" for k, v in payload.items())
    )


def _extract_json(text: str):
    """Same extraction algorithm as claude_api.complete_json(), reimplemented
    here (not imported) because this script needs the raw response object
    for usage.* -- complete_json()'s signature/return type stays unchanged
    for its real callers, so it can't hand back both the parsed JSON and
    the response in one call."""
    text = text.strip()
    text = _FENCE_RE.sub("", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = min((i for i in (text.find("["), text.find("{")) if i >= 0), default=-1)
        if start < 0:
            raise
        depth = 0
        opener = text[start]
        closer = "]" if opener == "[" else "}"
        for i in range(start, len(text)):
            if text[i] == opener:
                depth += 1
            elif text[i] == closer:
                depth -= 1
                if depth == 0:
                    return json.loads(text[start : i + 1])
        raise


def print_usage(usage) -> None:
    thinking = None
    details = getattr(usage, "output_tokens_details", None)
    if details is not None:
        thinking = getattr(details, "thinking_tokens", None)
    print(f"    input_tokens                = {usage.input_tokens}")
    print(f"    output_tokens (total, billed) = {usage.output_tokens}")
    print(f"    output_tokens_details.thinking_tokens = {thinking}")
    print(f"    cache_creation_input_tokens = {getattr(usage, 'cache_creation_input_tokens', None)}")
    print(f"    cache_read_input_tokens     = {getattr(usage, 'cache_read_input_tokens', None)}")


def generate_one(system: str, row: dict, model: str, max_tokens: int, effort: str | None):
    user = build_user(row)
    resp = _send(system, user, max_tokens, model=model, effort=effort)
    text = "".join(b.text for b in resp.content if b.type == "text")
    try:
        result = _extract_json(text)
    except json.JSONDecodeError:
        return "", [], resp.usage, text  # empty text surfaced verbatim, not swallowed
    comment = (result or {}).get("comment", "").strip() if isinstance(result, dict) else ""
    mirrored = result.get("mirrored_terms", []) if isinstance(result, dict) else []
    mirrored = [m for m in mirrored if isinstance(m, str)]
    return comment, mirrored, resp.usage, text


def main() -> int:
    system = build_system()
    print(f"System prompt (generation_system.md + comment rubric): {len(system.split())} words\n")
    print(f"{len(TEST_POSTS)} posts x {len(RUNS)} calls = {len(TEST_POSTS) * len(RUNS)} generation calls\n")
    print("=" * 100)

    for row in TEST_POSTS:
        print(f"\nPOST: {row['Author_Name']}  |  Score {row['Total_Score']}  |  ACTION {row['ACTION']}")
        print(f"  {row['Post_URL']}")
        print("-" * 100)
        for label, model, max_tokens, effort in RUNS:
            comment, mirrored, usage, raw_text = generate_one(system, row, model, max_tokens, effort)
            print(f"\n[{label}]  max_tokens={max_tokens}")
            print_usage(usage)
            if not comment:
                print(f"  EMPTY/UNPARSEABLE RESPONSE -- raw text: {raw_text!r}")
                continue
            check = check_comment(comment, set(mirrored))
            status = "PASS" if check.ok else "FAIL"
            print(f"  mechanical check: {status}")
            if not check.ok:
                print(f"  failures: {'; '.join(check.failures)}")
            if mirrored:
                print(f"  mirrored_terms declared: {mirrored}")
            print(f"  draft: {comment}")
        print("\n" + "=" * 100)

    return 0


if __name__ == "__main__":
    sys.exit(main())
