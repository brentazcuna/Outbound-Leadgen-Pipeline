# Keyword candidates for lane A — researched, not measured

**Written 2026-08-11.** Desk research only. **No Apify run, no billed call, no
config edit.** Companion to `docs/keyword_effectiveness_2026-08-09.md`, which is
the measured study this proposal is built on top of; read that first, including
its CORRECTION and Confounds sections.

Every candidate below is a **hypothesis with a citation**, not a measurement.
The only numbers in this document that are measured are the ones quoted from the
08-09 study and from `docs/architecture_review_measurements.md`.

## Headline

**Three findings, in the order they should change what we do.**

1. **The actor has no geography filter at all.** Read from
   `harvestapi/linkedin-post-search`'s own input schema (fetched 2026-08-11 via
   the Apify actor-details API, 24 fields): there is no `location`, no
   `authorLocation`, no country parameter — `authorsIndustryId`, `authorUrls`,
   `authorsCompanies`, `mentioningMember/Company`, `contentType`, `authorKeywords`
   (a **string**, known-0 with our filters), and the paging/comment/reaction
   fields, and that is the whole surface. So **`Non-US author, no US district
   scope` — the modal kill on 13 of the 18 productive keywords — cannot be fixed
   with a filter. It can only be fixed in the query string.** The 08-09 study
   called the non-US problem "a sourcing-filter problem, not a keyword problem."
   That was the right diagnosis of the *cause* and, given this schema, the wrong
   place to look for the *fix*: there is no filter to reach for. Query wording is
   the only lever this actor gives us.

2. **The brief's premise about hashtags is stale — LinkedIn killed hashtag
   pages.** Following was removed and `/feed/hashtag/<tag>` stopped serving a
   public page around **October 2024**; LinkedIn's own feed product lead said in
   July 2025 that hashtags are *"a nice to have, not a need to have"*
   ([Sprout Social](https://sproutsocial.com/insights/linkedin-hashtags/),
   [Digital Information World](https://www.digitalinformationworld.com/2025/07/linkedin-plans-to-remove-hashtag-feed.html)).
   A direct fetch of `linkedin.com/feed/hashtag/scienceofreading` on 2026-08-11
   returned the login wall, not a follower count. **Follower counts are not
   obtainable, so no candidate below carries one.** This does *not* kill hashtag
   candidates — our scraper matches `#scienceofreading` as a literal string in
   post text, which is why it still returns ~45 posts/week — but it means the
   evidence for a hashtag is "authors still type it", never "N followers".

3. **What I would do first: run arms S and P only, ~20 strings, before touching
   the other two arms.** State-statute names and named US product names are the
   only two categories where US-anchoring is *structural* rather than
   probabilistic. A UK literacy lead does not type `Virginia Literacy Act` or
   `UFLI Foundations`. They will type `phonics instruction`.

**One blocker the test plan has to clear first:** `keyword_yield.py` reads its
query list straight out of `apify_client.TIER1_QUERIES + TIER2_QUERIES +
MANDATE_QUERIES` (line 409-411). **There is no env var for the query list, so the
harness cannot test a candidate keyword as written.** See the test plan.

---

## The four arms, and why they are arms

Grouping is not cosmetic. A per-string result does not generalise — 40 strings
give 40 anecdotes. A per-*category* result tells us where to spend the next
sweep. The arms are chosen so that each one tests a distinct **mechanism of
US-anchoring**:

| Arm | Mechanism | Anchoring strength |
|---|---|---|
| **S — state mandate** | names a US statute, agency artefact, or state programme that exists nowhere else | **structural** — a non-US author has no reason to type it |
| **P — named product** | names a US-market curriculum, screener, or PD programme | **structural** — distribution is US districts |
| **F — federal / funding / compliance** | names a US federal programme or accountability artefact | **structural**, but see the Title I warning |
| **R — role vocabulary** | matches how a US district *job* is titled, not what it is about | **weak-to-moderate** — titles differ by country but overlap |

Arm R is deliberately last. It is the arm with the weakest anchoring and the
most speculative evidence, and it is included mainly because a role-vocabulary
match targets the ICP (`F1 = 20` and `F1 = 14` tiers) rather than the topic, and
nothing in the live 15 does that.

---

## Candidate table

`Prior` is my judgement, not a measurement: **high** = I expect non-zero return
and a US-heavy author mix; **medium** = plausible but I would not be surprised by
zero; **speculative** = included to test a category, expect it to die.

`Used?` states the evidence class for "practitioners actually type this",
because the 08-09 study's cleanest finding was that `literacy coaching` returned
literally zero in a full week while `teacher coaching cycles` returned 8. A
phrase can be dead purely as phrasing.

### Arm S — state mandate and state-agency vocabulary

| Query string | Type | Targets | Why US-anchored | Used? (evidence) | Source | Prior |
|---|---|---|---|---|---|---|
| `Virginia Literacy Act` | phrase | VA division leaders mid-rollout | Named VA statute (2022). Cannot be typed about non-US work. | VDOE runs a public programme page under this exact name; VA divisions publish plans titled with it | [VDOE](https://www.doe.virginia.gov/teaching-learning-assessment/k-12-standards-instruction/english-reading-literacy/literacy/virginia-literacy-act) | **high** |
| `division literacy plan` | phrase | VA curriculum/literacy directors | "Division" is Virginia's statutory word for district. Almost uniquely VA. | VDOE hosts a "Division Literacy Plans" page; divisions publish PDFs with this literal title | [VDOE](https://www.doe.virginia.gov/teaching-learning-assessment/k-12-standards-instruction/english-reading-literacy/literacy/division-literacy-plans) | medium |
| `Wisconsin Act 20` | phrase | WI district staff, CESA staff | Named WI act (2023). | WI DPI runs an "Act 20 FAQ"; CESA 6 publishes an "Act 20 Guide" | [WI Legislature](https://docs.legis.wisconsin.gov/2023/related/acts/20), [DPI](https://dpi.wi.gov/wi-reads/act-20-faq) | medium |
| `Right to Read Act` | phrase | MA district leaders | MA statute signed **2026-06-26**, districts must use evidence-based instruction from **fall 2027** — the freshest large-state deadline in the country. | Signed and named in the Governor's own press release; bill H.4683 | [Mass.gov](https://www.mass.gov/news/governor-healey-signs-legislation-to-improve-early-literacy-instruction-in-massachusetts), [H.4683](https://malegislature.gov/Bills/194/H4683) | **high** |
| `Massachusetts early literacy` | phrase | MA district leaders | State name + the state's own programme framing. Disambiguates the row above. | DESE runs "Early Literacy Screening Guidance"; MA Literacy Launch is the HQIM programme | [DESE](https://www.doe.mass.edu/instruction/screening-assessments/guidance.html) | medium |
| `Ohio science of reading` | phrase | OH district staff | ORC 3313.6028 + HB 33; PD deadline was 2025-06-30 and SB 19 (2026) extends into math/intervention. | Ohio Revised Code section exists under this subject; ODEW ran a statewide PD course | [ORC 3313.6028](https://codes.ohio.gov/ohio-revised-code/section-3313.6028), [ExcelinEd, Jun 2026](https://excelinedinaction.org/2026/07/08/june-2026-state-actions-update/) | medium |
| `Georgia Early Literacy Act` | phrase | GA district + RESA staff | Named GA statute (HB 538). K-3 training deadline 2025; 3x/yr screening ongoing. | GOSA publishes an implementation document under this exact title; Metro RESA hosts a resource page | [GOSA](https://gosa.georgia.gov/document/literacy-resources/implementation-georgia-early-literacy-act-hb538/download), [Metro RESA](https://www.mresa.org/resourcescontent-areas/lets-read-georgia/georgias-early-literacy-act-information-resources) | medium |
| `Tennessee Literacy Success Act` | phrase | TN district staff | Named TN statute (2021), TCA Title 49 Ch. 1 Pt. 9. | TDOE and the TN Comptroller both use the full name as a page title | [TDOE](https://www.tn.gov/education/educators/licensing/educator-licensure/tlsa.html), [Comptroller](https://comptroller.tn.gov/office-functions/research-and-education-accountability/prek-12-collection/literacy-success-act--lsa-.html) | medium |
| `foundational literacy skills plan` | phrase | TN district literacy leads | TN's exact statutory artefact name — every TN district files one. | TDOE hosts a page with this literal title | [TDOE](https://www.tn.gov/education/districts/instruction/foundational-literacy-skills-plan.html) | medium |
| `Texas Reading Academies` | phrase | TX district + ESC staff | HB 3 (2019). Every TX K-3 teacher and principal must complete it; ESCs deliver it. | TEA runs a programme page under this exact name; multiple ESCs run branded HB3 Reading Academy sites | [TEA](https://tea.texas.gov/academics/early-childhood-education/reading/texas-reading-academies-hb-3) | **high** |
| `IMRA` | phrase | TX curriculum directors, publishers | Texas Instructional Materials Review and Approval, created by HB 1605 (2023). **Cycle 2026 rubrics approved Jan 2026** — live procurement chatter. | TEA runs `im.tea.texas.gov` under the name; vendors announce "IMRA approval" | [TEA IMRA](https://im.tea.texas.gov/), [SBOE HQIM/IMRA fact sheet](https://sboe.texas.gov/academics/instructional-materials/house-bill-1605/hqim-imra-fact-sheet-may-2024.pdf) | medium |
| `IREAD-3` | phrase | IN district staff | Indiana's grade-3 reading gate. Nowhere else. | IDOE runs an "IREAD-3 for educators" page | [IDOE](https://www.in.gov/doe/students/assessment/iread-3-for-educators) | medium — **seasonal**, testing windows are March/May/summer, so an August probe understates it |
| `third grade reading retention` | phrase | district leaders in retention states | Retention-on-reading-score is a US state-policy construct (MI HB 5520 2026, IN, FL, OH). | MI HB 5520 in the Jun 2026 roundup; IN/OH statutes | [ExcelinEd](https://excelinedinaction.org/2026/07/08/june-2026-state-actions-update/) | medium |
| `individual reading plan` | phrase | K-5 literacy leads | Statutory artefact in NC SB 257 (2026) and the Virginia Literacy Act. | Both statutes require plans under this name | [ExcelinEd](https://excelinedinaction.org/2026/07/08/june-2026-state-actions-update/), [VDOE](https://www.doe.virginia.gov/teaching-learning-assessment/k-12-standards-instruction/english-reading-literacy/literacy/virginia-literacy-act) | medium |
| `three-cueing` | phrase | SoR implementers | Banned by name in MA's Right to Read Act and IN HB 1558. | Named in the MA bill summary and IN statute text | [ExcelinEd](https://excelinedinaction.org/2026/07/08/june-2026-state-actions-update/), [IN HB1558](https://legiscan.com/IN/bill/HB1558/2023) | medium — **weak anchor**: the term is common in Canadian and Australian SoR discourse too |

### Arm P — named US curricula, screeners and PD programmes

A product name is the strongest available US anchor after a statute name,
because distribution is by US state adoption list. Two of these are **already
named in our own scoring rubric at the 20-point Factor 2 tier** (`LETRS`,
`Lexia`, `Lexia Aspire` — `rubrics/HuddleUp_Claude_Scoring_Prompt_v7_patched55.md`
line 129), which is as direct a statement as exists that a post about them is
on-topic.

| Query string | Type | Targets | Why US-anchored | Used? (evidence) | Source | Prior |
|---|---|---|---|---|---|---|
| `LETRS training` | phrase | district PD leads mid-rollout | Lexia's LETRS is the PD programme several state statutes effectively mandate. | Rubric F2 names LETRS at the 20-pt tier; LETRS posts are indexed on LinkedIn | rubric line 129; [Lexia via state PD requirements](https://education.ohio.gov/getattachment/Topics/Learning-in-Ohio/Literacy/The-Science-of-Reading/Professional-Development-in-the-Science-of-Reading/Science-of-Reading-PD-Requirements-Guidance-ORC-3319-2310.pdf.aspx?lang=en-US) | **high** |
| `UFLI Foundations` | phrase | K-2 curriculum adopters | University of Florida programme, US district distribution. | UF hosts the product page; GA districts publish UFLI adoption pages | [UFLI](https://ufli.education.ufl.edu/foundations/), [Paulding County GA](https://www.paulding.k12.ga.us/Page/46708) | **high** |
| `Amplify CKLA` | phrase | ELA curriculum adopters | US core ELA programme; submitted to Texas IMRA. | CKLA has an IMRA publisher response on TEA's own site; Aldine ISD adoption announcement | [TEA IMRA response](https://im.tea.texas.gov/sites/default/files/publishers/responses/TRR%20C1%20CKLA%203_5%20Response%20%282%29_0.pdf) | medium |
| `Heggerty` | phrase | K-2 phonemic-awareness adopters | US programme; appears on state approved-programme lists. | On Colorado READ Act and Utah approved-curriculum lists; FCRR research snapshot | [CDE READ Act programme list](https://www.cde.state.co.us/datapipeline/read_literacyprograms_filelayout), [Utah approved list](https://www.utah.gov/pmn/files/1094033.pdf) | medium |
| `95 Percent Group` | phrase | Tier 2/3 intervention leads | US intervention vendor; state list presence. | Vendor site; state approved-programme lists | [95 Percent Group](https://www.95percentgroup.com/phonemic-awareness/), [CDE list](https://www.cde.state.co.us/datapipeline/read_literacyprograms_filelayout) | medium |
| `Really Great Reading` | phrase | TX + intervention adopters | US programme; **IMRA-approved**, so TX procurement chatter attaches to it. | Vendor's own IMRA approval announcements against TEA's process | [RGR IMRA](https://www.reallygreatreading.com/news/texas-imra-approval-rgr) | speculative |
| `Acadience Reading` | phrase | screening/benchmark leads | US screener, state list presence. | Named on state assessment/programme lists | [CDE list](https://www.cde.state.co.us/datapipeline/read_literacyprograms_filelayout) | medium |
| `Fundations` | phrase | K-3 foundational-skills adopters | Wilson Language, US market. | State approved-programme lists | [Utah approved list](https://www.utah.gov/pmn/files/1094033.pdf) | medium |
| `universal screener literacy` | phrase | assessment leads | "Universal screener" is the term US state literacy statutes use (MA, GA, WI, NC). | MA DESE screening guidance; WI DPI early literacy screening | [DESE](https://www.doe.mass.edu/instruction/screening-assessments/guidance.html), [DPI](https://dpi.wi.gov/wi-reads/early-literacy-assessment-and-act-20) | medium — **see overlap warning vs `dyslexia screening`** |
| `#UFLI` | hashtag | practitioner posts | as above | indexed LinkedIn posts contain it (see hashtag note below) | LinkedIn indexed posts, 2026-08-11 | medium |
| `#LETRS` | hashtag | PD-rollout posts | as above | indexed LinkedIn posts contain it | LinkedIn indexed posts, 2026-08-11 | medium |

### Arm F — federal programme, funding and compliance vocabulary

**Read the Title I warning before betting on this arm.** The 08-09 study
measured `Title I reading intervention` at **0 posts in a full week**. Federal
funding vocabulary is genuinely US-only, and it also has one confirmed dead
phrasing already. That is exactly the pattern the study named: the topic is not
too narrow, the phrasing is dead. This arm is therefore a **phrasing experiment
as much as a topic experiment**, and its result should be read that way.

| Query string | Type | Targets | Why US-anchored | Used? (evidence) | Source | Prior |
|---|---|---|---|---|---|---|
| `high-quality instructional materials` | phrase | curriculum directors | HQIM is US state-DOE vocabulary (TX HB 1605, OH SB 19, MA Literacy Launch). | TEA/SBOE fact sheet uses the term as a defined category; MA Literacy Launch uses it | [SBOE fact sheet](https://sboe.texas.gov/academics/instructional-materials/house-bill-1605/hqim-imra-fact-sheet-may-2024.pdf), [ExcelinEd (OH SB 19)](https://excelinedinaction.org/2026/07/08/june-2026-state-actions-update/) | **high** |
| `HQIM` | phrase | curriculum directors | as above; the abbreviation is used almost exclusively by US district/SEA staff | **indexed LinkedIn posts use `#HQIM` and the bare term** in district-implementation context, checked 2026-08-11 | LinkedIn indexed posts; [SBOE fact sheet](https://sboe.texas.gov/academics/instructional-materials/house-bill-1605/hqim-imra-fact-sheet-may-2024.pdf) | **high** |
| `curriculum adoption committee` | phrase | curriculum directors, HQIM buyers | US districts run public adoption committees under open-meeting rules. | TEA describes the local open-meeting adoption requirement | [TEA IMRA overview](https://tea.texas.gov/academics/instructional-materials/publishers/imra-publisher-handbook/imra-process-overview) | medium |
| `instructional materials adoption` | phrase | as above | as above | as above | [TEA](https://tea.texas.gov/academics/instructional-materials/review-and-adoption-process/instructional-materials-review-and-approval-resources) | medium |
| `Comprehensive Literacy State Development` | phrase | SEA + district grant leads | US federal ESEA §2221-2225 grant; 23 states + DC hold one. | ED programme page; state CLSD pages (VA, CA, OR, DC) | [ED.gov CLSD](https://www.ed.gov/grants-and-programs/grants-birth-grade-12/well-rounded-education-grants/comprehensive-literacy-state-development) | medium — narrow but exactly on-ICP |
| `CLSD grant` | phrase | as above | as above | state pages use the abbreviation as a heading | [OSSE DC](https://osse.dc.gov/page/comprehensive-literacy-state-development-clsd), [CDE](https://www.cde.ca.gov/ci/pl/clsd.asp) | speculative |
| `Title II professional learning` | phrase | PD directors, federal programs directors | Title II-A is the US federal PD funding stream. | ED programme page; districts describe PD spend against it | [ED.gov Title II-A](https://www.ed.gov/grants-and-programs/formula-grants/school-improvement-grants/supporting-effective-instruction-state-grants-title-ii-part) | speculative — **`Title I reading intervention` already returned 0; treat this as the retest** |
| `ESSA accountability` | phrase | assessment/accountability leads | ESSA is US-only. | Statutory framework behind Title I/II | [ED.gov Title I-A](https://www.ed.gov/grants-and-programs/formula-grants/school-improvement-grants/title-i-part-improving-basic-programs-operated-local-educational-agencies) | medium |
| `RTI intervention tiers` | phrase | MTSS/RTI leads | RTI is US special-education/ESEA vocabulary. | Adjacent to the live `MTSS implementation` (rate 1.00, n=5) | 08-09 study | medium — **overlap warning below** |
| `#MTSS` | hashtag | MTSS practitioners | US framework vocabulary | **indexed LinkedIn posts use it**, including a district-leader post about "the 5 system levers of #MTSS … #EdLeaders", checked 2026-08-11 | LinkedIn indexed posts | medium |
| `#HQIM` | hashtag | curriculum directors | as HQIM above | **indexed LinkedIn posts use it** in HQIM-implementation context, checked 2026-08-11 | LinkedIn indexed posts | medium |

### Arm R — role vocabulary

Rationale: the live 15 are all *topic* queries. Nothing targets the ICP by how
the job is named. `F1 = 20` in our rubric is superintendent / assistant
superintendent / curriculum or literacy director / director of PD / director of
school improvement; `F1 = 14` is ISD / RESA / ESD / IU / BOCES / ESC leadership
(`rubrics/…patched55.md` lines 84-86, Patch 49). Those title strings are the
thing to search for.

**Anchoring is weaker here and I am saying so.** "Curriculum director" exists
outside the US. What does *not* is the regional-agency vocabulary — `BOCES`,
`intermediate unit`, `education service center`, `AEA` are US-state-specific
institutional names, and they map directly onto the rubric's own `F1 = 14` list.

| Query string | Type | Targets | Why US-anchored | Used? (evidence) | Source | Prior |
|---|---|---|---|---|---|---|
| `assistant superintendent teaching and learning` | phrase | `F1 = 20` tier | "Assistant superintendent" is a US district title; the "teaching and learning" portfolio phrasing is US-conventional | Appears as a standard district job title in US district HR catalogues and job-function code lists | [MDR K-12 job function codes](https://mdreducation.com/appResources/img/Jobfnctn.pdf), [Adams 12 job descriptions](https://www.adams12.org/our-district/human-resources/job-descriptions/administrative-job-descriptions) | medium |
| `director of curriculum and instruction` | phrase | `F1 = 20` tier | US-conventional district title | Same sources; WJCC Schools posts the title verbatim | [MDR codes](https://mdreducation.com/appResources/img/Jobfnctn.pdf), [WJCC](https://wjccschools.org/job/director-for-secondary-curriculum-and-instruction/) | medium — **hiring-post risk, see below** |
| `director of federal programs` | phrase | `F1 = 20` tier, Title-funded work | The role exists *because* Title I/II exist. No non-US equivalent. | "Federal Program Director" is a listed US K-12 job function | [MDR codes](https://mdreducation.com/appResources/img/Jobfnctn.pdf), [ED.gov Title II-A](https://www.ed.gov/grants-and-programs/formula-grants/school-improvement-grants/supporting-effective-instruction-state-grants-title-ii-part) | medium |
| `BOCES` | phrase | `F1 = 14` tier (NY) | New York-only institution | Named in our own rubric's Patch 49 agency list | rubric line 102 | medium |
| `intermediate unit literacy` | phrase | `F1 = 14` tier (PA) | Pennsylvania-only institution | Named in Patch 49 | rubric line 102 | medium |
| `education service center literacy` | phrase | `F1 = 14` tier (TX/OH) | TX ESCs and OH ESCs; TX ESCs also deliver the Reading Academies | Patch 49; ESC-run HB3 Reading Academy sites | rubric line 102; [ESC 14](https://www.esc14.net/53686_4) | medium |
| `regional education service agency` | phrase | `F1 = 14` tier | RESA is the generic US name for the tier | Patch 49; Metro RESA GA | rubric line 102; [Metro RESA](https://www.mresa.org/resourcescontent-areas/lets-read-georgia/georgias-early-literacy-act-information-resources) | medium |
| `#edleaders` | hashtag | district leadership posts | not US-anchored on its own — **pairs** with the topic queries rather than standing alone | **indexed LinkedIn posts use it**, in US district-leader MTSS context, checked 2026-08-11 | LinkedIn indexed posts | speculative |

**Total: 41 candidates** — 15 arm S, 11 arm P, 11 arm F, 8 arm R (hashtag rows
counted in their topical arm).

---

## Overlap warnings against the live 15

The live set is `#scienceofreading`, `MTSS literacy`, `literacy implementation`,
`phonics instruction`, `#structuredliteracy`, `classroom phonics instruction`,
`district literacy team`, `elementary reading teacher`,
`chronic absenteeism district`, `school improvement plan`, `AI policy schools`,
`MTSS implementation`, `dyslexia screening`, `sustaining implementation schools`,
`teacher coaching cycles` (`src/apify_client.py:139-181`).

Measured cross-keyword overlap in the 08-09 sweep was **15.3%**, which is the
argument for breadth generally. These specific pairs are where I expect the
exception:

| Candidate | Redundant with | Why, and what to do |
|---|---|---|
| `universal screener literacy` | `dyslexia screening` (live, rate 1.00 but **n=1** — no signal) | Same author population, adjacent phrasing. Keep both in the sweep: `dyslexia screening` has no usable n, so this is the row that would actually measure the screening topic. |
| `RTI intervention tiers` | `MTSS implementation`, `MTSS literacy` (both live, rates 1.00 n=5 and 0.50 n=10) | MTSS largely replaced RTI in US district vocabulary. Expect **high** overlap and low sole-source. If sole_source is near 0, cut it — this is the cleanest cut/keep test in the whole sweep. |
| `#MTSS` | `MTSS implementation`, `MTSS literacy` | Likely high overlap. Retained because the hashtag form selects a different author habit (practitioners who tag) than the phrase form. |
| `three-cueing` | `phonics instruction`, `#scienceofreading` | Same discourse. Expect moderate overlap. |
| `high-quality instructional materials` / `HQIM` | `literacy implementation` (live, rate 0.33, n=27) | Adjacent implementation vocabulary. The abbreviation and the full phrase will also overlap **each other** heavily — treat that pair as one test of "does the abbreviation surface a different author than the full phrase", which is a genuinely useful question and cheap to answer. |
| `Massachusetts early literacy` | `Right to Read Act` | Deliberate near-pair: one is the statute name, one is the state framing. Run both; the difference is the finding. |
| `education service center literacy` / `regional education service agency` / `BOCES` / `intermediate unit literacy` | each other | Four probes of one hypothesis (regional-agency vocabulary works). Read them as an arm, not four strings. |
| `LETRS training` | `#LETRS` | Same as the HQIM pair. |
| `UFLI Foundations` | `#UFLI` | Same. |

---

## Do not bother

Recorded so the next session does not re-propose them.

**Already measured dead — do not re-propose in any form.** From the 08-09 study
and the P81 cut (`src/apify_client.py:113-138`): `literacy coaching` (0 posts in
a full week), `Title I reading intervention` (0), `literacy coach interventionist`
(0), `district professional learning` (0), `career pathways students` (50+/week,
rate 0.02), `professional development follow through` (0 eligible, modal skip is
*hiring posts*), `instructional coaching implementation` (0 eligible),
`sustaining implementation schools` (0 eligible),
`cell phone policy school district` (0 in code 67, 1 in code 105, excluded before
it ever shipped).

| Rejected | Why |
|---|---|
| More coaching phrasings (`literacy coach PD`, `coaching for literacy`, …) | Three of the four measured zero-return keywords were coaching phrasings. The one that works, `teacher coaching cycles` (rate 0.50, n=8), is already live. This vein is mined out. |
| `Orton-Gillingham` | Real and US-used, but heavily UK/Canada/Australia **and** dominated by private tutors and training academies — which walks straight into two auto-skips at once (`Private school — keyword match` on "Academy", and `Non-US author`). Worst-of-both candidate. |
| `dyslexia awareness`, `#dyslexia` | Global, advocacy- and parent-heavy, and October-seasonal. Modal author is not the ICP; modal post is a `Generic motivational quote` or `Personal announcement` auto-skip. |
| `synthetic phonics`, `phonics screening check` | **Actively anti-targeted.** Both are England's vocabulary (the Phonics Screening Check is a DfE statutory assessment). These would *increase* the non-US kill rate, which is the problem we are trying to solve. |
| `NAEP results`, `Nation's Report Card` | Correct vocabulary, wrong month. The 2026 NAEP was administered Jan 26 – Mar 20 2026 and **reading/math results are scheduled for early 2027** ([NAGB](https://www.nagb.gov/news-and-events/news-releases/2026/release-board-meeting-actions-051526.html), [NCES calendar](https://nces.ed.gov/nationsreportcard/about/calendar.aspx)). August 2026 is the quietest possible moment for it. Revisit in Q1 2027. |
| `Science of Reading Act of 2026` / `H.R. 7890` | A federal bill in committee ([Congress.gov](https://www.congress.gov/bill/119th-congress/house-bill/7890/text)). The authors discussing it are policy advocates and associations, not district implementers — wrong ICP, and it collides with the `Politically sensitive content` auto-skip. |
| Bare bill numbers: `HB 538`, `SB 257`, `HB 33`, `SB 19` | Bill numbers repeat across 50 states and every session. `SB 19` alone is Ohio literacy in 2026 and something unrelated everywhere else. Unusable as free-text search. Always pair a number with its state name, or use the popular name. |
| `#education`, `#teaching`, `#edtech`, `#k12` | Enormous, global, and ICP-hostile. Third-party roundups put `#Education` at millions of uses; whatever the true figure, the author mix is exactly the one the non-US skip already eats. |
| `ESSER` | The funding cliff is past — liquidation deadlines ran out in 2024-25. Chatter is retrospective and largely vendor/consultant. CLSD is the live successor-shaped programme and is in arm F instead. |
| Anything relying on `authorKeywords` | Returns 0 with our filters (tested 2026-06, `src/apify_client.py:230`), and the schema confirms it is a **string**, not an array. |
| Anything relying on `authorsCompanyPublicIdentifiers` | Does not exist on this actor — confirmed again against the 24-field schema, 2026-08-11. |
| Raising `maxPosts` or using `scrapePages` for depth | Not binding. Re-measured 2026-08-11 (run `5XXc0OVTmjRxTvKDC`): `#scienceofreading` at `maxPosts=50` on the live 24h window returned **8 posts**. More queries, not deeper ones. |
| `authorsCompanies` with district names as a lane | Not rejected on merit — it is a genuinely interesting **different** lever (the schema supports it) and it would be perfectly US-anchored. It is out of scope here because it is a lane design, not a keyword. Worth a separate proposal. |

---

## Test plan for `keyword_yield.py`

### Prerequisite — the harness cannot run this as written

`keyword_yield.py:409-411` builds its query list from
`apify_client.TIER1_QUERIES + TIER2_QUERIES + MANDATE_QUERIES`. There is no env
var for it. **Testing candidates requires one small change to `keyword_yield.py`
only** — a `KEYWORD_YIELD_QUERIES` env var (newline- or comma-separated) that
overrides `all_queries`, defaulting to the live list when unset. That change is
**proposed, not made**: this document ships no code.

A second, optional addition worth making at the same time: `predict_eligible()`
already reads `AUTHOR_LOCATION` per record but the report never prints the
US share. **Per-keyword US share is the single most decision-relevant number for
this sweep** — see below — and it is free, computed from data already fetched.

### What this sweep can and cannot measure

**This is the most important paragraph in the test plan.** The 08-09 study's
headline metric, `qualified_rate`, is computed by joining returned posts to
already-scored rows in `Scored Posts` (`build_lookup`, `compute_keyword_metrics`).
That worked because all 22 keywords were **live** — production had already
scraped and scored their posts. **These 41 candidates are not live, so most of
their returns have never been scored and `in_sheet` will be near zero.**
`qualified_rate` will read `n/a (n=0)` for most rows, and `fmt_rate` will
correctly refuse to invent one.

So this sweep measures:

- **Volume** — does the string return anything at all? This is what killed 4 of
  the last 22 and is decisive on its own.
- **US share** — computable from `AUTHOR_LOCATION` on the returned records, free,
  and directly tests the arm hypotheses. This is the number to design the sweep
  around.
- **Overlap / sole-source** — against the other candidates and, if the live 15
  are included in the same run, against those too.
- **`pred_eligible`** — `scrape_probe`'s headline-tier × US-location proxy. It is
  labelled a **PROXY** everywhere the script prints it, and it must be quoted
  that way. It is not a qualified rate.

It does **not** measure eligibility. Getting a real qualified rate for a
candidate requires actually scoring its posts, which is Anthropic spend and a
separate decision.

### Invocation

Dispatch `keyword-yield.yml` with:

```
KEYWORD_YIELD_CONFIRM     = yes
KEYWORD_YIELD_DEEP        = no
KEYWORD_YIELD_MAX_POSTS   = 50
KEYWORD_YIELD_POSTED_LIMIT= week
KEYWORD_YIELD_QUERIES     = <the candidate list, one per line>
```

`postedLimit=week`, not `24h`, deliberately: it is what the 08-09 study used, so
the results are directly comparable, and a zero over a **week** is a real zero
whereas a zero over 24h might be an empty Tuesday. `KEYWORD_YIELD_DEEP=no`
because depth is not the lever.

### Staging, and what I would actually run

**Stage 1 — arms S and P only, 26 strings.** Highest priors, structural
US-anchoring, and the two arms whose result would change the live config.

**Stage 2 — arms F and R, 15 strings**, only if stage 1's US-share result
supports the anchoring hypothesis. If naming a US statute does *not* raise US
share, the whole thesis of this document is wrong and stage 2 should not be paid
for.

### Cost, with the arithmetic

The script's gate prints `len(queries) × KEYWORD_YIELD_MAX_POSTS × $0.004`:

| Run | Arithmetic | Gate estimate |
|---|---|---|
| Stage 1 (arms S + P) | 26 × 50 × $0.004 | **$5.20** |
| Stage 2 (arms F + R) | 15 × 50 × $0.004 | **$3.00** |
| Both at once | 41 × 50 × $0.004 | **$8.20** |

**That gate figure is a worst case and will overstate the bill substantially.**
Apify bills per post actually returned — reconciled to the cent in
`docs/apify_capability_map.md` §1 as `$0.002 Post + $0.002 Main profile` per
returned item — not per `maxPosts` slot. The 08-09 sweep's gate said $4.40 and it
returned **321 posts across 22 keywords**, i.e. `321 × $0.004 ≈ $1.28` of actual
post charges. **Note the discrepancy honestly: the 08-09 document records "Cost
~$4.40", which is the gate estimate, not a reconciled bill.** Nobody reconciled
that run against `usageTotalUsd`. **Do that this time** — read the Apify run's
`usageTotalUsd` afterwards and write the real number down, so the next session
inherits a measured cost-per-sweep instead of a third-hand estimate.

Zero-return queries are cheap but not free: **$0.001 per 0-result query**
(`apify_capability_map.md` §1), plus one Actor Start at $0.00005.

Scaling by the 08-09 actual: 41 candidates at the same ~15 posts/keyword/week
average would return ~600 posts ≈ **$2.40 actual**, against an $8.20 gate.

### The trap to avoid — normalize the window before comparing to a cap

The 08-09 study computed `neglected = available − 20`, subtracting a **per-run
cap** from a **7-day haul**, and that inflated every `missed_qualified/day`
figure in the run output. The correct comparison is `available / 7` against 20.
`keyword_yield.py` now divides by `POSTED_LIMIT_DAYS[posted_limit]` rather than a
hardcoded 7 (lines 68-82, 266-269), so `missed_qualified_per_day` is normalized —
**but `neglected` itself is still `available − live_cap` on raw weekly counts**
(line 239). **Do not quote `neglected` from this run.** Divide by 7 first.

The general rule, from the 08-09 correction: *a rate and a cap must be normalized
to the same window before they are subtracted, not after.* This is the second
time the project has made that error.

### Decision rules, pre-declared

Declaring these now so the result cannot be rationalised afterwards:

- **A candidate returning 0 posts over a full week is dead** and does not ship,
  regardless of how good its citation is. That is how `Title I reading
  intervention` died with a perfect rationale behind it.
- **An arm whose US share does not beat the live set's is a failed hypothesis**,
  and none of its strings should ship on individual merit — that would be
  cherry-picking a category result that did not hold.
- **A candidate with high volume and low sole-source is redundant**, not new
  supply. `classroom phonics instruction` is the live example: 0 of 8
  sole-source.
- Shipping any winner is a `src/apify_client.py` edit, which is out of scope
  here and goes through the normal patch discipline.

---

## Limitations

1. **Nothing here is measured.** Every prior is judgement. The document's value
   is the citations and the arm structure, not the rankings.
2. **LinkedIn hashtag usage cannot be quantified.** Hashtag pages and follower
   counts were removed around October 2024 and `/feed/hashtag/…` is login-walled
   (verified by direct fetch, 2026-08-11). The hashtag evidence in this document
   is **"indexed LinkedIn posts containing the tag exist"**, which establishes
   use but not volume. No follower number appears anywhere above, and any that
   appears in a future revision should be treated as fabricated unless it names
   how it was obtained. Third-party roundups quoting `#Education (4.8M+)` and
   similar are second-hand and were not used.
3. **US share on returned records is a proxy for the thing we care about.**
   `AUTHOR_LOCATION` is Apify's `location.parsed.countryCode` and nothing else
   (`src/author_profile.py:172-177`, confirmed in
   `docs/geography_audit_bounded_2026-08-06.md`). It knowingly misses a US-based
   author with a foreign profile location, and a non-US resident working for a US
   district — which is exactly why the rubric's Patch 8 keeps its second clause.
4. **Seasonality.** August is back-to-school. State-mandate and curriculum-
   adoption chatter peaks now. **Arm S's numbers will be at their annual high in
   an August probe**, and IREAD-3 will be at its annual low (March/May testing
   windows). Do not treat an August measurement as a steady-state rate — the
   project has made that mistake with point-in-time reads repeatedly.
5. **Scoring nondeterminism swamps small differences.** 4 of 12 rows flip
   ELIGIBLE across ten runs at fixed configuration
   (`docs/architecture_review_measurements.md` §10 item 4). Any eligibility-
   flavoured comparison between two candidates that differ by a couple of posts
   is noise.
6. **LinkedIn search ranking is not stable between runs**, and `sortBy: date`
   plus a per-query cap makes each sample recency-truncated. Re-running would not
   reproduce these sets. Same confound the 08-09 study recorded.
7. **State-mandate coverage is not exhaustive.** 42-44 states have passed
   evidence-based reading legislation since 2013 depending on which tracker you
   read; this document covers roughly a dozen, chosen for large districts,
   distinctive shorthand, or an imminent deadline. Florida, California, New York,
   Illinois, New Jersey and Colorado are all under-covered here and each could
   contribute candidates.
8. **Product-name candidates carry vendor-noise risk.** A search for a product
   name surfaces the vendor's own marketing as well as districts implementing it.
   Vendor authors score `F1 = 4` under Patch 43 rather than auto-skipping, so
   they cost scoring money without converting.
9. **Role-vocabulary candidates carry hiring-post risk.** `director of curriculum
   and instruction` will match job postings, and hiring posts auto-skip outright
   under Patch 51. This is a known, priced failure mode: `professional
   development follow through` was cut at P81 precisely because its modal
   auto-skip was hiring posts. Arm R may well die the same way, and that is a
   useful thing to learn once rather than guess at repeatedly.
