# LinkedIn keyword research — US K-12 literacy — researched, not measured

**Researched 2026-08-12.** Desk research only. **No Apify actor was run, no billed
API call was made, no config was edited, no query list was changed.**

**What this is:** a source-cited candidate pool of query strings, phrases and
hashtags for lane A (`harvestapi/linkedin-post-search`), built from the *owners*
of each claim — Lexia's own product pages, state DOE and state legislature
sites, vendor first-party sites, The Reading League, Learning Forward, IDA.

**What this is NOT:**

- **Not measured yield.** Nothing here has been run against the actor. Every
  "Confidence" value below is my judgement about whether the string is real
  vocabulary that US K-12 people actually type — **not** a prediction of
  eligible posts. This project has been burned repeatedly by treating a
  well-cited hypothesis as a measurement (`keyword_candidates_research_2026-08-11.md`
  Limitations §1; the arm-S collapse in `keyword_candidates_measured_2026-08-11.md`).
- **Not a shipping proposal.** Shipping any string is a `src/apify_client.py`
  edit and routes through `rubric-patcher` (`scrape_stage_guide.md` §4).
- **Not a substitute for the three-cycle rule.** `scrape_stage_guide.md` §3a:
  three cycles of per-keyword yield before cutting or adding. The daily cycle
  is currently **disabled**, so zero cycles are accumulating. **Nothing in this
  document should be acted on before the cycle is re-enabled and §5's sequence
  is followed** — and §3d's cheaper target (6 live queries returning nothing)
  comes first.

**Provenance marks.** `[PRIMARY]` = read from the owner of the claim on this
date. `[GOV]` = read from a `.gov` / state legislature / state DOE source.
`[SEARCH]` = the fact was surfaced by a web search that quoted a primary page I
could not fetch directly (blocked, 403, or DNS failure from this environment) —
the URL is given and the fetch failure is stated. `INFERENCE` = my reasoning,
not anyone's claim.

**Fetch failures encountered, stated up front so nothing reads as stronger than
it is:** `dpi.wi.gov` (DNS failure from this machine), `michigan.gov`,
`education.ohio.gov`, `codes.ohio.gov`, `doe.virginia.gov`, `dyslexiaida.org`,
`learningforward.org`, `heggerty.org` (all HTTP 403 or connection refused),
`legislature.mi.gov` PDF (TLS certificate chain error). Facts from those
sources are marked `[SEARCH]` and carry the URL I could not open.

---

## 1. The most important framing finding

**Read this before the tables.** Six weeks of this project's own measurement
says query-string cleverness is nearly exhausted as a lever:

> `research_linkedin_post_sourcing_2026-08-11.md` §4.10: *"query-string precision
> has been tried in both directions and has produced at best a few eligible
> posts/week."*

And the state-mandate route specifically — which is the obvious home for most of
this brief — **was measured and failed**: arm S, 15 state-statute strings,
returned **1 post, 0 eligible** (`keyword_candidates_measured_2026-08-11.md`).

**So the honest positioning of this document is: it is a better-grounded pool to
draw from when §3d's dead-query work is done, and it is deliberately weighted
toward two categories the prior sweeps did NOT cover.**

| Category | Covered by prior repo research? | Covered here |
|---|---|---|
| State statute names | Yes — arm S, **measured, 1 post / 0 eligible** | Reframed: *who is posting*, not query strings |
| Named products | Partly — arm P, 11 strings, 3 eligible of 66 | **Broadened substantially** — LETRS internals, full Lexia line, ~40 verified brand strings |
| **LETRS internal vocabulary** (units, volumes, cohorts, Bridge to Practice) | **No** | **Yes — the biggest genuine gap** |
| **Post-training / "now what" language** | Only via dead coaching phrasings | **Yes** |
| **The Reading League chapters + Summit** | **No** | **Yes** |
| **Implementation-stage language** (year 2, fidelity, rollout) | Partly (`literacy implementation` is live) | **Yes** |
| Federal / funding (arm F) | Proposed, **never run** | Cross-referenced, not duplicated |
| Role vocabulary (arm R) | Proposed, **never run** | Cross-referenced, not duplicated |

**The LETRS-internals gap is the single best reason this document exists.** The
prior sweep tested `LETRS training` (returned 0 on one occasion) and `#LETRS`
(returned 0). It never tested the words a person actually types when they are
*inside* the program — `LETRS Unit 4`, `Bridge to Practice`, `LETRS Volume 2`,
`LETRS cohort`. Those are verified real terms (§4) and they are structurally
un-typeable by anyone who is not a US educator doing LETRS.

---

## 2. Already in use / already measured / already rejected

**Do not hand Brent any of these as new.**

### 2a. LIVE — the 18 production queries

`src/apify_client.py:187-340`. Any candidate below that duplicates one of these
is marked `[LIVE]` in its table row.

| Tier | Queries |
|---|---|
| `TIER1_QUERIES` | `#scienceofreading`, `MTSS literacy`, `literacy implementation`, `phonics instruction`, `#structuredliteracy` |
| `TIER2_QUERIES` | `classroom phonics instruction`, `district literacy team`, `elementary reading teacher`, `literacy coaching`, `Fundations AND district` |
| `MANDATE_QUERIES` | `chronic absenteeism district`, `school improvement plan`, `AI policy schools`, `MTSS implementation`, `dyslexia screening`, `sustaining implementation schools`, `teacher coaching cycles`, `district professional learning` |

**Six of these returned nothing after retry on the 08-11 cycle**
(`scrape_stage_guide.md` §3d): `MTSS literacy`, `classroom phonics instruction`,
`dyslexia screening`, `phonics instruction`, `sustaining implementation schools`,
`teacher coaching cycles`. **That is supply already paid for and not received,
and it is the cheaper target than anything in this document.**

### 2b. MEASURED — 26 candidates, 2026-08-11, run `31459474416`

`keyword_candidates_measured_2026-08-11.md`. Marked `[MEASURED]` below.

| String | Result | Do not re-propose as new |
|---|---|---|
| `Virginia Literacy Act`, `division literacy plan`, `Wisconsin Act 20`, `Right to Read Act`, `Massachusetts early literacy`, `Ohio science of reading`, `Georgia Early Literacy Act`, `Tennessee Literacy Success Act`, `Texas Reading Academies`, `IMRA`, `IREAD-3`, `third grade reading retention`, `individual reading plan`, `three-cueing` | **Arm S — 15 strings, 1 post total, 0 eligible** | ✅ |
| `foundational literacy skills plan` | 1 post, 0 eligible (Nigerian tutoring service) | ✅ |
| `LETRS training` | **0 on that occasion** — but a single zero is not a dead keyword (§3b of the guide) | ⚠️ retest-worthy, not new |
| `UFLI Foundations` | 2 posts, **2 eligible, 100% US** — n=2 | ⚠️ best signal in the sweep, far too small |
| `95 Percent Group` | 1 post, 1 eligible — n=1 | ⚠️ same |
| `Amplify CKLA` | 1 post, 0 eligible | ✅ |
| `Heggerty` | 0 | ✅ |
| `Really Great Reading` | 12 posts, 0 eligible (private-school skip) | ✅ |
| `Acadience Reading` | 0 | ✅ |
| `Fundations` (bare) | **50 posts/week, 0 of 50 eligible across three runs** — collides with Pakistani digital-marketing content | ✅ **REJECTED. Only the `AND district` form ships.** |
| `universal screener literacy` | 0 | ✅ |
| `#UFLI`, `#LETRS` | **both 0** | ✅ |

### 2c. MEASURED DEAD or CUT — `keyword_effectiveness_2026-08-09.md` + P81/P83/P84

- **Killed and stayed killed:** `Title I reading intervention` (0 on three
  separate occasions), `literacy coach interventionist` (0 on two),
  `career pathways students` (0.02 rate), `professional development follow
  through` (modal skip = hiring posts), `instructional coaching implementation`
  (0 eligible), `cell phone policy school district`.
- **Killed wrongly, then restored:** `literacy coaching` (P83),
  `district professional learning` (P84, **92.0% US — the highest US share
  measured anywhere in this project**).
- **`AND district` is a proxy that mostly fails — 1 for 6.** Do not bolt it onto
  candidates below (`src/apify_client.py`, P83 block).

### 2d. EXPLICITLY REJECTED in `keyword_candidates_research_2026-08-11.md` "Do not bother"

Reproduced so this document does not resurrect them: more coaching phrasings,
`Orton-Gillingham` (UK/CA/AU heavy + private tutors = two auto-skips at once),
`dyslexia awareness` / `#dyslexia`, **`synthetic phonics` and `phonics screening
check` (England's vocabulary — actively anti-targeted)**, `NAEP results` /
`Nation's Report Card` (wrong month; results due early 2027), `Science of
Reading Act of 2026` / `H.R. 7890` (policy advocates, not implementers),
**bare bill numbers** (`HB 538`, `SB 19` — repeat across 50 states),
`#education` / `#teaching` / `#edtech` / `#k12`, `ESSER`.

**I re-checked the Orton-Gillingham rejection and I am not overturning it** —
see §9 anti-patterns. IMSE and IDA vocabulary below is offered as a *narrower*
alternative, not as a reversal.

### 2e. PROPOSED but NEVER RUN — arms F and R

`keyword_candidates_research_2026-08-11.md` arms F (11 strings: `HQIM`,
`high-quality instructional materials`, `Comprehensive Literacy State
Development`, `CLSD grant`, `Title II professional learning`, `ESSA
accountability`, `RTI intervention tiers`, `curriculum adoption committee`,
`instructional materials adoption`, `#MTSS`, `#HQIM`) and R (8 strings: district
job titles, `BOCES`, `intermediate unit literacy`, `education service center
literacy`, `regional education service agency`, `#edleaders`).

**These are unmeasured and still live proposals. I have NOT duplicated them
below.** If a sweep is funded, run arm F/R alongside the new candidates rather
than instead of them.

---

## 3. SoR core, phonics and structured literacy

Confidence key: **high** = verified vocabulary from a primary owner *and* a
plausible US-practitioner posting habit; **medium** = verified vocabulary,
posting habit unverified; **low/variant** = a phrasing variant included because
a search engine treats it differently, with no independent evidence of use.

| Query string | Why it should surface strong posts | Source URL | Confidence |
|---|---|---|---|
| `#scienceofreading` | `[LIVE]` — the workhorse, ~20 of ~82 eligible/wk | `keyword_effectiveness_2026-08-09.md` | **measured** |
| `#structuredliteracy` | `[LIVE]` — marginal, rate 0.18 | same | **measured** |
| `structured literacy implementation` | IDA's umbrella term is *"Structured Literacy"*, chosen by the IDA Board to unify approaches conforming to its Knowledge and Practice Standards. Pairing it with `implementation` targets the rollout stage rather than the definition. | [dyslexiaida.org/ida-approach](https://dyslexiaida.org/ida-approach/) `[SEARCH]` | medium |
| `Structured Literacy classroom` | Variant of the above; different retrieval. Marked as a variant, not independent evidence. | same | low/variant |
| `Knowledge and Practice Standards` | IDA's own artefact name — *"Knowledge and Practice Standards for Teachers of Reading"*. Nobody outside the SoR/dyslexia professional world types this. | [dyslexiaida.org/what-is-structured-literacy](https://dyslexiaida.org/what-is-structured-literacy/) `[SEARCH]` | medium |
| `explicit systematic phonics` | Wisconsin Act 20's statutory phrase for the required instruction is *"systematic and explicit"*; Colorado's READ Act training criteria enumerate *phonemic awareness, phonics, vocabulary development, reading fluency… reading comprehension*. This is legislative-register vocabulary US educators repeat. | [docs.legis.wisconsin.gov/2023/related/lcactmemo/act020](https://docs.legis.wisconsin.gov/2023/related/lcactmemo/act020) `[SEARCH]`; [cde.state.co.us READ Act teacher training](https://www.cde.state.co.us/coloradoliteracy/teacher-training) `[SEARCH]` | medium |
| `science-based early literacy instruction` | **Wisconsin's exact statutory term** under Act 20 — not "science of reading". A distinct string that Wisconsin districts will use and that nobody else will. | [dpi.wi.gov/wi-reads/act-20-faq](https://dpi.wi.gov/wi-reads/act-20-faq) `[SEARCH — DNS failure from this machine]` | medium |
| `science of teaching reading` | **Texas's exact term** (TEA: TRA *"supports implementation of the Science of Teaching Reading"*). Distinct from "science of reading" as a string. Texas is the largest K-3 trained population in the country. | [tea.texas.gov/…/texas-reading-academies](https://tea.texas.gov/academics/learning-support-and-programs/texas-reading-academies) `[GOV]` | **high** |
| `phonological awareness instruction` | One of the six LETRS-named skill areas Lexia lists verbatim: *"phonological awareness, phonics, fluency, vocabulary, comprehension, and written language."* | [lexialearning.com/letrs](https://www.lexialearning.com/letrs) `[PRIMARY]` | medium |
| `phonemic awareness intervention` | Same source; `95 Percent Group` and Heggerty both brand around it, so the phrase carries product-adjacent chatter. | same; [95percentgroup.com](https://www.95percentgroup.com/) `[PRIMARY]` | medium |
| `decoding and encoding instruction` | LETRS Volume 1 Unit 4 is *"Advanced Decoding, Spelling, and Word Recognition"*; the decoding/encoding pairing is SoR-practitioner register. | [lexialearning.com LETRS Volume 1 agendas](https://www.lexialearning.com/resources/guides/letrs-volume-1-units-1-4-agendas) `[SEARCH]` | medium |
| `word recognition language comprehension` | The Volume 1 / Volume 2 split in LETRS is literally *Word Recognition* and *Language Comprehension* (Scarborough/Simple View framing). A person typing both is almost certainly an SoR practitioner. | same `[SEARCH]` | medium |
| `orthographic mapping` | SoR-practitioner term with essentially no non-education usage. **INFERENCE** on posting volume — I did not verify LinkedIn usage. | INFERENCE, grounded in IDA's structured-literacy component list ([dyslexiaida.org](https://dyslexiaida.org/what-is-structured-literacy/)) `[SEARCH]` | low |
| `six syllable types` | Really Great Reading's HD Word teaches *"six syllable types"* verbatim; the phrase is common structured-literacy PD vocabulary. | [reallygreatreading.com](https://www.reallygreatreading.com/curriculum/foundational-skills) `[SEARCH]` | medium |

---

## 4. LETRS — the largest genuine gap

**LETRS is published by Lexia. VERIFIED.** Lexia's own products page lists
*Lexia® LETRS® Professional Learning*, *Lexia LETRS Administrators*,
*Lexia LETRS ECE*, *Lexia LETRS Coaching* and *Lexia LETRS Connect* alongside
Core5, PowerUp and Aspire
([lexialearning.com/products](https://www.lexialearning.com/products) `[PRIMARY]`).
The LETRS page describes it as *"comprehensive professional learning… to be
literacy and language experts in the science of reading"*, developed by
**Drs. Lucy Hart Paulson, Louisa Moats and Carol Tolman**
([lexialearning.com/letrs](https://www.lexialearning.com/letrs) `[PRIMARY]`).

**Structure, verified from Lexia's own resource pages:** two volumes —
**Volume 1 (Units 1–4)** = Word Recognition, **Volume 2 (Units 5–8)** =
Language Comprehension. Each unit has an **Online Learning Platform**, a
**Bridge to Practice**, a **Participant Manual**, and **Unit Trainings**
([Volume 1 agendas](https://www.lexialearning.com/resources/guides/letrs-volume-1-units-1-4-agendas),
[Volume 2 agendas](https://www.lexialearning.com/resources/guides/letrs-volume-2-units-5-8-agendas),
[Outcomes by Unit](https://www.lexialearning.com/resources/guides/lexia-letrs-outcomes-by-unit)) `[SEARCH]`.
Named units confirmed: Unit 1 *The Challenge of Learning to Read*, Unit 2
*The Speech Sounds of English*, Unit 4 *Advanced Decoding, Spelling, and Word
Recognition*.

| Query string | Why it should surface strong posts | Source URL | Confidence |
|---|---|---|---|
| `LETRS training` | `[MEASURED — 0 on 2026-08-11]` but a single zero is not a dead keyword. Listed so it is not re-proposed as new. | `keyword_candidates_measured_2026-08-11.md` | **measured, retest** |
| `#LETRS` | `[MEASURED — 0]`. Same caveat. | same | **measured, retest** |
| `LETRS Volume 2` | Names the *second year* of a two-year program. A person typing this is mid-cohort, in the exact "we're deep in it" moment. Volume 2 = Units 5–8 = Language Comprehension. | [Volume 2 agendas](https://www.lexialearning.com/resources/guides/letrs-volume-2-units-5-8-agendas) `[SEARCH]` | **high** |
| `LETRS Volume 1` | Same, first year. Variant of the above. | [Volume 1 agendas](https://www.lexialearning.com/resources/guides/letrs-volume-1-units-1-4-agendas) `[SEARCH]` | medium |
| `LETRS Unit 4` | Unit-level posting ("just finished Unit 4") is the natural progress-update genre. Unit 4 is the advanced-decoding unit and a common sticking point. | same `[SEARCH]` | medium |
| `LETRS Unit 6`, `LETRS Unit 8` | Volume 2 units — later-cohort variants. Marked as variants; no independent usage evidence. | [Outcomes by Unit](https://www.lexialearning.com/resources/guides/lexia-letrs-outcomes-by-unit) `[SEARCH]` | low/variant |
| `Bridge to Practice` | **The strongest LETRS-internal string.** It is LETRS's own name for the classroom-application task between sessions — i.e. exactly the implementation moment this pipeline wants to comment on. Nobody outside LETRS uses this phrase. | same `[SEARCH]` | **high** |
| `LETRS cohort` | Districts run LETRS in cohorts (NC ran three statewide). Cohort language marks a district-scale rollout, not an individual. | [dpi.nc.gov press release, 2024-06-04](https://www.dpi.nc.gov/news/press-releases/2024/06/04/over-44000-elementary-educators-master-science-reading-professional-development) `[GOV]` | **high** |
| `LETRS facilitator` | Lexia sells **LETRS Unit Trainings** delivered by facilitators, and a live LinkedIn profile surfaced in this repo's own B1 roster reads *"Wilson Dyslexia Practitioner / LETRS Facilitator"*. That is direct evidence the title exists on LinkedIn. | `scrape_supply_plan_2026-08-11.md` §3g `[OURS]`; [lexialearning.com/letrs](https://www.lexialearning.com/letrs) `[PRIMARY]` | **high** |
| `LETRS for Administrators` | Lexia's exact product name — *"designed specifically for school leadership, coaches, principals, and district administrators."* Targets the F1=20 tier by construction. | [lexialearning.com/letrs](https://www.lexialearning.com/letrs) `[PRIMARY]` | medium |
| `LETRS Coaching` | Exact Lexia product name (*Lexia® LETRS® Coaching™*) **and** it sits precisely on the brief's "after the training ends" theme. | same `[PRIMARY]` | medium |
| `LETRS Connect` | Exact Lexia product name — *"continued access to… professional learning resources"*, i.e. the explicit post-training product. Narrow. | same `[PRIMARY]` | low |
| `LETRS for Early Childhood Educators` | Exact product name. Narrow; pre-K skews outside the K-12 ICP. | same `[PRIMARY]` | low |
| `finished LETRS` | The brief's own "now what" moment stated as a person would type it. **INFERENCE — no source verifies this phrasing is used.** Cheap to test, but it is exactly the shape of phrasing that died as `literacy coaching` did. | INFERENCE | low |
| `completed LETRS training` | Variant of the above. Same caveat. | INFERENCE | low/variant |

---

## 5. Lexia and other named programs

**All brand spellings below were read from the vendor's own site**, because
`keyword_candidates_research_2026-08-11.md` is right that a misspelled brand
returns nothing.

### 5a. Lexia line `[PRIMARY — lexialearning.com/products]`

| Query string | Note | Confidence |
|---|---|---|
| `Lexia Core5` | Exact: *Lexia® Core5® Reading*, Pre-K–5. **Note the "5" is part of the word, no space.** | medium |
| `Lexia Core5 Reading` | Full product name variant. | low/variant |
| `Lexia PowerUp` | Exact: *Lexia® PowerUp Literacy®*, 6–12. **One word, capital U.** | medium |
| `Lexia Aspire` | Exact: *Lexia Aspire® Professional Learning*, upper elementary–HS. **Named at the 20-point F2 tier in our own scoring rubric.** | medium |
| `Lexia English Language Development` | Exact product name, K–6. Narrow. | low |
| `Voyager Sopris Learning` | Lexia's sister brand, listed on the same products page. Historically the LETRS publisher. | low |

Source: [lexialearning.com/products](https://www.lexialearning.com/products) `[PRIMARY]`

### 5b. Other named programs — exact spelling verified from the owner

| Query string | Owner's exact styling | Source | Confidence |
|---|---|---|---|
| `UFLI Foundations` | `[MEASURED — 2/2 eligible, 100% US, n=2]`. UF styles it *UFLI Foundations*, all-caps UFLI. | [ufli.education.ufl.edu/foundations](https://ufli.education.ufl.edu/foundations/) `[PRIMARY]` | **measured, tiny n** |
| `UFLI Foundations Toolbox` | Real UF product name; narrower variant. | same `[PRIMARY]` | low/variant |
| `Wilson Reading System` | Exact, with ®. Wilson's flagship intervention program. | [wilsonlanguage.com/programs](https://www.wilsonlanguage.com/programs/) `[PRIMARY]` | medium |
| `Just Words` | Exact Wilson program name. **Warning: two very common English words** — expect heavy non-education collision, same failure mode as bare `Fundations`. | same `[PRIMARY]` | low |
| `Fundations AND district` | `[LIVE]` — the only `Fundations` form that ships. Bare `Fundations` is **measured 0 of 50 eligible**. | `src/apify_client.py` P83 | **measured** |
| `Wilson Dyslexia Practitioner` | Wilson's credential program is real (site lists *Wilson Reading System® Certifications* / *Wilson® Professional Credentials*); the exact practitioner title was confirmed on a live LinkedIn headline in this repo's B1 roster. **I could NOT verify the full credential list on Wilson's own site — the credentials page 404'd.** | [wilsonlanguage.com/programs](https://www.wilsonlanguage.com/programs/) `[PRIMARY]`; `scrape_supply_plan_2026-08-11.md` §3g `[OURS]` | medium |
| `Amplify CKLA` | `[MEASURED — 1 post, 0 eligible]`. Exact: *Amplify CKLA* = Amplify Core Knowledge Language Arts. | [amplify.com/programs/amplify-ckla](https://amplify.com/programs/amplify-ckla/) `[PRIMARY]` | **measured** |
| `mCLASS DIBELS 8th Edition` | Exact Amplify product name, K–8. Screening/benchmark chatter, three times a year. **Lowercase m, capital CLASS.** | same `[PRIMARY]` | medium |
| `Amplify Caminos` | Exact Amplify Spanish literacy program, K–5. Narrow but strongly US-district. | same `[PRIMARY]` | low |
| `Boost Reading` | Exact Amplify product, K–5. **Warning: extremely generic as a string.** | same `[PRIMARY]` | low |
| `SIPPS Fifth Edition` | Collaborative Classroom's exact current styling is *SIPPS, Fifth Edition*. **The site does not expand the acronym.** Edition-naming makes it a strong adoption/rollout signal. | [collaborativeclassroom.org/programs/sipps](https://www.collaborativeclassroom.org/programs/sipps/) `[PRIMARY]` | medium |
| `Being a Reader` | Collaborative Classroom core program. Generic-phrase collision risk. | same `[PRIMARY]` | low |
| `HMH Into Reading` | Exact: *HMH Into Reading*, K–6. The `HMH` prefix disambiguates from the bare phrase. | [hmhco.com/programs/into-reading](https://www.hmhco.com/programs/into-reading) `[PRIMARY]` | medium |
| `Amira Learning` | Exact HMH product name, PreK–8. AI reading tutor — currently high district chatter. | same `[PRIMARY]` | medium |
| `95 Phonics Core Program` | `[MEASURED as `95 Percent Group` — 1/1 eligible, n=1]`. This is the **product**, not the company: exact *95 Phonics Core Program®*. Untested as a string. | [95percentgroup.com](https://www.95percentgroup.com/) `[PRIMARY]` | medium |
| `One95 Literacy Ecosystem` | Exact 95 Percent Group platform name — *One95 Literacy Ecosystem™*. Distinctive, zero collision risk. | same `[PRIMARY]` | medium |
| `95 Phonics Screener for Intervention` | Exact, abbreviated *PSI™* by the vendor. | same `[PRIMARY]` | low |
| `Blast Foundations` | `[MEASURED as `Really Great Reading` — 12 posts, 0 eligible]`. Exact RGR product name for grades 1–3 intervention; the *product* string is untested. | [reallygreatreading.com](https://www.reallygreatreading.com/curriculum/foundational-skills) `[SEARCH]` | low |
| `Phonics Blitz`, `Phonics Boost`, `HD Word` | Exact RGR product names. `HD Word` is distinctive; the other two collide. | same `[SEARCH]` | low/variant |
| `Acadience Reading` | `[MEASURED — 0]`. Now a Wilson-listed brand (*Acadience Learning* appears on Wilson's programs page). **acadiencelearning.org 403'd; I could not verify the full assessment-name list.** | [wilsonlanguage.com/programs](https://www.wilsonlanguage.com/programs/) `[PRIMARY]` | **measured** |
| `IMSE Orton-Gillingham` | IMSE's exact course is *Comprehensive Orton-Gillingham Plus*. The `IMSE` prefix is what makes this usable — see §9, bare `Orton-Gillingham` is a rejected anti-pattern. | [imse.com](https://imse.com/training/private/8704/) `[SEARCH]`; [TEA IMRA report naming IMSE](https://tea.texas.gov/state-board-of-education/imra/imra-2024-institute-for-multisensory-education-comprehensive-orton-gillingham-plus-elar-phonics-grade-2-report.pdf) `[GOV]` | medium |
| `Comprehensive Orton-Gillingham Plus` | IMSE's exact 30-hour course name. Narrow, US-vendor-anchored, and avoids the generic-OG problem. | same `[SEARCH]` | medium |
| `Heggerty Phonemic Awareness` | `[MEASURED as `Heggerty` — 0]`. Heggerty's own heading is *"Heggerty Phonemic Awareness & Early Literacy Programs"*. **heggerty.org returned only that heading; I could NOT verify the individual program names (e.g. "Bridge the Gap").** | [heggerty.org](https://heggerty.org/) `[PRIMARY, partial]` | low |

---

## 6. MTSS / RTI and implementation-stage language

**The implementation-stage rows are the second real gap this document fills.**
The live set has `literacy implementation` (rate 0.33, n=27) and
`sustaining implementation schools` (0 eligible, currently returning nothing).
Nothing targets *which year* of an implementation someone is in — and Learning
Forward's 2022 standards give that vocabulary a primary owner.

Learning Forward's 11 Standards for Professional Learning include an
**Implementation** standard whose statement covers *"research on change
management theory, engage in feedback processes, and implement and sustain
professional learning"*, plus **Learning Designs**, **Professional Expertise**,
**Culture of Collaborative Inquiry**, **Leadership**, **Resources**,
**Equity Foundations**, **Equity Practices**, **Curriculum, Assessment, and
Instruction**
([standards.learningforward.org](https://standards.learningforward.org/standards-for-professional-learning/),
[list-of-standards PDF](https://learningforward.org/wp-content/uploads/2022/06/List-of-standards-and-statements.pdf))
`[SEARCH — learningforward.org returned 403 to direct fetch]`.

| Query string | Why it should surface strong posts | Source URL | Confidence |
|---|---|---|---|
| `MTSS implementation` | `[LIVE]` — rate 1.00, n=5 | `keyword_effectiveness_2026-08-09.md` | **measured** |
| `MTSS literacy` | `[LIVE]` — rate 0.50, n=10; currently in the dead-after-retry six | same; `scrape_stage_guide.md` §3d | **measured** |
| `literacy implementation` | `[LIVE]` — rate 0.33, n=27 | same | **measured** |
| `RTI intervention tiers` | **Arm F, proposed 2026-08-11, never run.** Not new. | `keyword_candidates_research_2026-08-11.md` | proposed |
| `year two of implementation` | Names the exact moment the brief asks for. **INFERENCE on phrasing**, but grounded: NC's LETRS was *"a two-year professional development program"* run in three cohorts, so "year two" is real district vocabulary. | [dpi.nc.gov](https://www.dpi.nc.gov/news/press-releases/2024/06/04/over-44000-elementary-educators-master-science-reading-professional-development) `[GOV]` | medium |
| `year 2 implementation` | Numeral variant — a search engine treats these differently. | same | low/variant |
| `implementation fidelity` | Program-evaluation register that district and RESA staff use about rollouts. **INFERENCE on LinkedIn usage.** | INFERENCE, grounded in Learning Forward's Implementation standard `[SEARCH]` | medium |
| `curriculum rollout` | Adoption-cycle vocabulary; pairs with the IMRA/HQIM procurement chatter arm F targets. | INFERENCE | medium |
| `sustaining professional learning` | **Learning Forward's own standard wording** — *"implement and sustain professional learning"*. Note the live `sustaining implementation schools` currently returns nothing, so this is the re-phrasing test for that dead string. | [standards.learningforward.org](https://standards.learningforward.org/standards-for-professional-learning/) `[SEARCH]` | medium |
| `learning designs` | Learning Forward standard name. **Very generic outside that context** — high collision risk with UX/instructional-design content. | same `[SEARCH]` | low |
| `personal reading plan` | **Wisconsin Act 20's exact statutory artefact.** Every WI district writes these for at-risk K-3 students, with 10-week progress updates to parents. Distinct from the already-measured `individual reading plan` (NC/VA's term, arm S, 0 posts). | [docs.legis.wisconsin.gov Act 20 memo](https://docs.legis.wisconsin.gov/2023/related/lcactmemo/act020) `[SEARCH]`; [dpi.wi.gov early literacy assessment](https://dpi.wi.gov/wi-reads/early-literacy-assessment-and-act-20) `[SEARCH — DNS failure]` | medium |
| `universal screening literacy` | Re-phrasing of the **measured-zero** `universal screener literacy`. Screener→screening is exactly the kind of phrasing difference that killed `literacy coaching` while `teacher coaching cycles` lived. | [cde.state.co.us READ Act](https://www.cde.state.co.us/coloradoliteracy/teacher-training) `[SEARCH]` | medium |
| `progress monitoring literacy` | Statutory term in both WI Act 20's personal reading plans and CO's READ Act framing. | [docs.legis.wisconsin.gov](https://docs.legis.wisconsin.gov/2023/related/lcactmemo/act020) `[SEARCH]` | medium |
| `Tier 2 reading intervention` | US MTSS tier vocabulary; targets interventionists specifically, who are named in the brief's ICP list. **INFERENCE on posting habit.** | INFERENCE | medium |
| `reading interventionist` | Role string. **Overlaps arm R** (proposed, never run) and carries the hiring-post risk arm R was flagged for. | `keyword_candidates_research_2026-08-11.md` arm R | low |

---

## 7. Coaching and PD *after* the training ends

**This is the brief's most distinctive ask and the thinnest evidence base in
this document. Read the warning first.**

> `keyword_candidates_research_2026-08-11.md`, "Do not bother": *"Three of the
> four measured zero-return keywords were coaching phrasings… This vein is
> mined out."*

That verdict was partly overturned — `literacy coaching` was restored at P83
(18 posts/wk, 72.2% US) — but the underlying warning stands. **Everything in
this table is a re-phrasing bet, and the base rate on re-phrasing bets in this
project is poor.**

| Query string | Why it should surface strong posts | Source URL | Confidence |
|---|---|---|---|
| `teacher coaching cycles` | `[LIVE]` — rate 0.50, n=8; currently dead-after-retry | `scrape_stage_guide.md` §3d | **measured** |
| `literacy coaching` | `[LIVE, restored P83]` — 18/wk, 72.2% US | `src/apify_client.py` P83 | **measured** |
| `district professional learning` | `[LIVE, restored P84]` — 50+/wk, **92.0% US** | `src/apify_client.py` P84 | **measured** |
| `LETRS Coaching` | Duplicated from §4 deliberately — it is the one *product-anchored* string that lands exactly on this theme. | [lexialearning.com/letrs](https://www.lexialearning.com/letrs) `[PRIMARY]` | medium |
| `job-embedded professional learning` | Learning Forward register: PD *"embedded as part of a continuous culture of learning that includes theory, modeling, applied practice, and coaching."* | [standards.learningforward.org](https://standards.learningforward.org/standards-for-professional-learning/) `[SEARCH]` | medium |
| `instructional coaching cycle` | Singular/word-order variant of the live `teacher coaching cycles`. Note `instructional coaching implementation` was **cut at P81 for 0 eligible** — this is a different string but the same neighbourhood. | `keyword_effectiveness_2026-08-09.md` | low/variant |
| `coaching for implementation` | Directly names the post-training moment. **INFERENCE.** | INFERENCE | low |
| `after the training` | The brief's phrasing. **Pure INFERENCE, no source, and two extremely common English words.** Included only so it is on the record as considered; I would not run it. | INFERENCE | **do not run** |
| `professional learning community literacy` | PLC is durable US district vocabulary and pairs the structure with the subject. | [standards.learningforward.org](https://standards.learningforward.org/standards-for-professional-learning/) `[SEARCH]` | medium |
| `literacy leadership team` | Near-variant of the live `district literacy team` (rate 0.33, n=15). Different string, likely overlapping population. | `keyword_effectiveness_2026-08-09.md` | low/variant |

---

## 8. Hashtags

**Ground the advice honestly first.**

- **There is no hashtag surface to exploit.** LinkedIn removed hashtag
  following and the `/feed/hashtag/<tag>` page; I **re-verified on 2026-08-12**
  that `https://www.linkedin.com/feed/hashtag/scienceofreading/` returns a
  **login wall**, not a feed and not a follower count `[PRIMARY]`.
- **LinkedIn does not document this.** I could not find a LinkedIn-owned page
  describing hashtag search behaviour, hashtag feeds, or any per-post hashtag
  limit. The only LinkedIn help page surfaced was
  [a551407, "Manage LinkedIn Trending Employee Content hashtags"](https://www.linkedin.com/help/linkedin/answer/a551407),
  which is about employee-advocacy content, not discovery. **Say so; do not
  repeat folk wisdom about "3–5 hashtags" as if LinkedIn published it.**
- **Therefore a hashtag in our config is a literal string match on post text**,
  nothing more — which is why `#scienceofreading` works (people type it) and
  `#UFLI` / `#LETRS` returned **0** (they do not).
- **VOLUME IS UNVERIFIABLE. Every row below is marked "unverified volume" and
  no follower count appears anywhere in this document.** Any number that shows
  up in a future revision of this file without a stated method should be
  treated as fabricated.

### 8a. Higher confidence — evidence the community types it

| Hashtag | Evidence | Volume | Confidence |
|---|---|---|---|
| `#scienceofreading` | `[LIVE]` — **measured**: ~43-45 posts/week, 0.49 qualified rate, ~20 of ~82 eligible/wk | **unverified volume** (measured *return count*, which is not the same thing) | **measured — the workhorse** |
| `#structuredliteracy` | `[LIVE]` — **measured**: ~17-18/week, rate 0.18 | **unverified volume** | **measured, marginal** |
| `#thereadingleague` | TRL has **46+ state chapters** and runs a named annual Summit; chapter-level social activity is the mechanism. **Chapter existence verified; hashtag usage NOT verified.** | **unverified volume** | medium |
| `#TRLSummit` | TRL's 2026 event is *The Reading League Summit 2026*, "From Confusion to Clarity: Turning Data Into Instructional Impact", May 5–6 2026, Syracuse NY. Conference hashtags reliably spike around the event. **Note: May 2026 has passed** — this is a Q1-Q2 2027 candidate, not an August one. | **unverified volume** | medium, **seasonal** |
| `#MTSS` | **Arm F, proposed 2026-08-11, never run.** Repo research checked indexed posts using it. Not new. | **unverified volume** | proposed |
| `#HQIM` | **Arm F, proposed, never run.** Not new. | **unverified volume** | proposed |

TRL sources: [thereadingleague.org/chapter](https://www.thereadingleague.org/chapter/) `[PRIMARY]`,
[thereadingleague.org/trl-summit](https://www.thereadingleague.org/trl-summit/) `[SEARCH]`,
[PRNewswire 2026 Summit release](https://www.prnewswire.com/news-releases/literacy-leaders-to-convene-in-syracuse-for-2026-reading-league-summit-302731578.html) `[SEARCH]`.

### 8b. Speculative — no evidence anyone types these

**These are named so a future session does not "discover" them.** Each is a
plausible construction from a verified underlying term, and that is *all* the
evidence there is.

| Hashtag | Underlying verified term | Volume | Confidence |
|---|---|---|---|
| `#LETRS` | `[MEASURED — 0]` | unverified volume | **measured dead once** |
| `#UFLI` | `[MEASURED — 0]` | unverified volume | **measured dead once** |
| `#LexiaCore5`, `#LexiaLETRS` | Lexia product names `[PRIMARY]` | unverified volume | speculative |
| `#Fundations`, `#WilsonReadingSystem` | Wilson program names `[PRIMARY]` | unverified volume | speculative |
| `#CKLA` | Amplify product name `[PRIMARY]` | unverified volume | speculative |
| `#SoR` | Common abbreviation. **Two characters — near-certain collision.** | unverified volume | **do not run** |
| `#ReadingLeague` | TRL brand, alternate form of `#thereadingleague` | unverified volume | speculative |
| `#Act20`, `#VLA`, `#ReadingAcademies` | State-mandate shorthand | unverified volume | speculative — **and arm S measured the non-hash forms at 1 post total** |

---

## 9. State mandates — verified entries only

**Purpose of this section is NOT to produce query strings.** Arm S measured 15
state-statute strings at **1 post, 0 eligible**
(`keyword_candidates_measured_2026-08-11.md`). **That route is measured and it
failed.** This table exists to answer the brief's actual question — *which
states' educators are most likely to be posting implementation content right
now* — so that other levers (arm R role targeting, TRL chapter names, the B1
roster instrument that survived Phase B) can be pointed at the right places.

Only entries I verified on a `.gov`, state legislature, or state DOE source are
listed. Where the direct fetch failed, the row says so.

| State | Statute / bill | Year | What it requires | Source | Verification |
|---|---|---|---|---|---|
| **Texas** | House Bill 3 (HB 3), 86th Legislature — "Texas Reading Academies" | 2019 | All K–3 teachers (incl. SPED) **and K–3 principals** must complete a *"teacher literacy achievement academy."* **Deadline was end of 2023–24 school year.** New hires must enroll in year one or may not serve as teacher of record. Delivery is Comprehensive ($3,000/participant, coach-supported, ≤60 participants), Blended ($400), or Local Implementation ($12,000 facilitator fee). **Cohort Leader screener windows run through 2026.** | [tea.texas.gov Texas Reading Academies](https://tea.texas.gov/academics/learning-support-and-programs/texas-reading-academies) | `[GOV]` **fetched directly** |
| **North Carolina** | Excellent Public Schools Act | signed Apr 2021 | All K–5 literacy educators trained in the science of reading; **LETRS**, a two-year program. **Over 44,000 educators across three cohorts, final cohort completed June 2024**, all 115 districts. 6.5M+ PD hours. | [dpi.nc.gov press release 2024-06-04](https://www.dpi.nc.gov/news/press-releases/2024/06/04/over-44000-elementary-educators-master-science-reading-professional-development) | `[GOV]` **fetched directly** |
| **Ohio** | ORC 3313.6028 (via HB 33) | 2023 | Districts must use the science of reading. **All teachers and administrators had to complete the state's SoR PD course by June 30, 2025** — 79% / **93,000+** completed Feb 2024–Jun 2025. From 2024–25, core ELA materials PreK–5 and reading intervention programs PreK–12 must come **only from state-approved lists**. | [codes.ohio.gov ORC 3313.6028](https://codes.ohio.gov/ohio-revised-code/section-3313.6028); [education.ohio.gov Science of Reading Report 2026](https://education.ohio.gov/getattachment/About/Annual-Reports/Science-of-Reading-Report-2026.pdf.aspx?lang=en-US) | `[SEARCH]` — **both URLs refused connection / rejected the request; content quoted via search of those pages** |
| **Wisconsin** | 2023 Wisconsin Act 20 | 2023 | *"Science-based early literacy instruction"* (systematic + explicit) in universal and intervention settings. 4K: 2 screenings/yr; **5K–3: ≥3 universal screenings/yr**. At-risk students get a **"personal reading plan"** with deficiencies, goals, interventions, progress monitoring, parent strategies; copy to parents + updates every 10 weeks. | [docs.legis.wisconsin.gov Act 20 memo](https://docs.legis.wisconsin.gov/2023/related/lcactmemo/act020); [dpi.wi.gov WI Act 20 FAQ](https://dpi.wi.gov/wi-reads/act-20-faq) | `[SEARCH]` — **legis.wisconsin.gov refused connection; dpi.wi.gov failed DNS from this machine** |
| **Michigan** | HB 5697 (educator training) + HB 5646 (prep programs); signed by Gov. Whitmer | **July 2026 — the newest in the country** | K–5 reading/ELA instructors must complete science of reading training; **deadline start of 2031–32 school year**. MDE selects ≥2 vendors/year. **$75M appropriated, specifically for LETRS.** | [michigan.gov/mde press release 2026-06-18](https://www.michigan.gov/mde/news-and-information/press-releases/2026/06/18/michigan-children-would-benefit-from-science-of-reading-bills-approved-today); [legislature.mi.gov HFA analysis HB 5646](https://legislature.mi.gov/documents/2025-2026/billanalysis/House/pdf/2026-HLA-5646-BLZST78F.pdf) | `[SEARCH]` — **michigan.gov 403; legislature.mi.gov PDF failed TLS cert validation.** **Public Act number NOT found — see §11.** |
| **Colorado** | READ Act, as amended by SB 19-199 and SB 22-004 | 2019 / 2022 | **All K–3 teachers and 4–12 reading interventionists** must complete evidence-based reading training. **From the 2024–25 budget year, districts must also evidence that every principal and administrator completed it** (SB 22-004). CDE maintains an **Advisory List** of approved PD and of instructional programming. | [cde.state.co.us READ Act Teacher Training](https://www.cde.state.co.us/coloradoliteracy/teacher-training); [ed.cde.state.co.us Colorado READ Act](https://ed.cde.state.co.us/coloradoliteracy) | `[SEARCH]` — content quoted via search of those `.state.co.us` pages |
| **Indiana** | HEA 1558 (2023); SEA 1 (2024); HEA 1499/SEA 1 (retention) | 2023–2025 | **Bans three-cueing.** New PreK–5/SPED licensees need an **early literacy endorsement** aligned to the science of reading (initial licenses after **June 30, 2025**); **current teachers must add it at license renewal on or after July 1, 2027.** Grade-3 retention on IREAD-3 began 2025 — of 84,000 test-takers, **3,040 (3.6%) retained**. | [in.gov/doe Literacy Development](https://www.in.gov/doe/students/indiana-academic-standards/literacy-development/); [in.gov/doe Science of Reading early-childhood/elementary PDF](https://www.in.gov/doe/files/Science-of-Reading-Early-Childhood_Elementary_Exceptional-Needs-FINAL.pdf) | `[SEARCH]` — content quoted via search of those `in.gov` pages |

**Not re-verified by me, but cited with URLs in
`keyword_candidates_research_2026-08-11.md`:** Virginia Literacy Act (VDOE —
`doe.virginia.gov` returned **403** to my fetch), Massachusetts Right to Read
Act / H.4683, Georgia Early Literacy Act HB 538, Tennessee Literacy Success
Act. **I am not restating those as my own verification.**

### 9a. Which states' educators are most likely posting implementation content right now (August 2026)

**Ranked, and each rank states its mechanism.**

1. **Michigan — highest.** Law signed **July 2026**, one month ago. A brand-new
   mandate with a $75M LETRS appropriation and a five-year runway means
   districts are *starting* now: vendor selection, cohort planning, "what does
   this mean for us" posts. **This is the freshest large-state trigger in the
   country and it post-dates every prior sweep in this repo.**
2. **Texas — highest volume of "now what".** The K–3 deadline passed in
   2023–24, so the entire K–3 teaching corps plus principals is **post-training**
   — precisely the brief's target moment — while Cohort Leader screener windows
   keep running through 2026 for new hires. Largest affected population of any
   state.
3. **North Carolina — the cleanest "we trained everyone, now what" case.**
   44,000 educators, all 115 districts, **finished June 2024**. Two years past
   completion. If the post-training theme exists anywhere as a posting habit, it
   exists here.
4. **Ohio.** 93,000+ completed by **June 30, 2025** — one year past — *and* a
   live materials-adoption constraint (approved lists only). Both a
   post-training population and an active procurement conversation.
5. **Indiana.** Two live deadlines with different populations: new licensees
   since June 2025, and **every renewing teacher from July 2027** — the second
   is close enough that endorsement chatter should be building now.
6. **Wisconsin.** Act 20 screening and personal-reading-plan operations are
   ongoing and recurring (3 screenings/yr, 10-week parent updates), so the
   posting is operational rather than milestone-shaped.
7. **Colorado.** Administrator-training evidence requirement began 2024–25;
   ongoing Advisory List churn.

**INFERENCE, clearly labelled:** this ranking is reasoning from statutory
deadlines and cohort sizes to *likely posting behaviour*. **Nothing in this
repo or on any source I read measures posting volume by state.** Arm S's result
is a warning that state-anchored strings did not convert; this ranking should
be used to aim *other* instruments (the B1 roster's `locations`, TRL chapter
names, arm R role strings), not to resurrect arm S.

---

## 10. Anti-patterns — queries likely to pull junk

**This pipeline's known failure mode is junk supply.** The measured modal kill
is `Non-US author, no US district scope` on 13 of 18 productive keywords, and
the top skip in the 08-11 candidate sweep was the **private-school** match.

| Anti-pattern | Why it fails here | Evidence |
|---|---|---|
| **Bare product names that are also ordinary words** | `Fundations` returned **50 posts/week, 0 of 50 eligible, three runs** — it collides with Pakistani digital-marketing and motivational content. `Just Words`, `Boost Reading`, `Countdown`, `Being a Reader` are the same shape. | `src/apify_client.py` P83 `[OURS]` |
| **Vendor brand names generally** | A product search surfaces the vendor's own marketing. Vendor authors score **F1 = 4** under Patch 43 — they do not auto-skip, so they **cost scoring money without converting.** | `keyword_candidates_research_2026-08-11.md` Limitations §8 |
| **`Orton-Gillingham` bare** | Heavily UK/Canada/Australia **and** dominated by private tutors and training academies — hits `Non-US author` and `Private school — keyword match: Academy` **simultaneously.** Already rejected; I am not overturning it. Use `IMSE Orton-Gillingham` if anything. | `keyword_candidates_research_2026-08-11.md` "Do not bother" |
| **England's phonics vocabulary** | `synthetic phonics` and `phonics screening check` are DfE statutory terms. These would **increase** the non-US kill rate — the exact problem being solved. | same |
| **Role/job-title strings** | `director of curriculum and instruction` and friends match **job postings**, which auto-skip under Patch 51. `professional development follow through` was cut at P81 because its modal skip was hiring posts. | same, arm R warning |
| **Consultant-magnet phrasings** | Coaching- and PD-flavoured strings pull independent consultants, who tier at F1 = 4. Lane B and the B1 roster both surfaced them (American Reading Company, Parsec Education, and *"LinkedIn Top Resume Writer for Transitioning Educators"* at 47k followers). | `scrape_supply_plan_2026-08-11.md` §3g `[OURS]` |
| **Private-school-adjacent strings** | `Academy` in an author's org name triggers Patch 47. `Really Great Reading` died this way (EF Academy). Anything naming an "Academy" program — including **Texas Reading Academies** — carries this risk. | `keyword_candidates_measured_2026-08-11.md` |
| **Advocacy / awareness framings** | `dyslexia awareness`, `#dyslexia` are global, parent- and advocacy-heavy, October-seasonal; modal post hits the `Generic motivational quote` auto-skip. | `keyword_candidates_research_2026-08-11.md` |
| **Federal-policy framings** | `Science of Reading Act of 2026` pulls policy advocates, not implementers, and collides with the `Politically sensitive content` auto-skip. | same |
| **Bare bill numbers** | `HB 5697`, `SB 19`, `HB 33` repeat across 50 states and every session. Unusable as free text. **This applies to Michigan's HB 5697/5646 in §9 — do not turn those into queries.** | same |
| **Stacked Boolean** | LinkedIn caps operator count on logged-out search and does not disclose the limit; **failure mode is silent truncation, indistinguishable from the actor's zero-return bug.** Keep to one operator. **Do not build `(a OR b OR c) AND (d OR e)` from this document's tables.** | `research_linkedin_post_sourcing_2026-08-11.md` finding 3 `[PRIMARY]`; `scrape_stage_guide.md` §3e |
| **`AND district` as a US proxy** | **Measured 1 for 6.** High US share and high sole-source were both present on the variant that yielded zero eligible. Do not bolt it onto candidates here. | `src/apify_client.py` P83 |
| **August seasonality** | Back-to-school inflates mandate and adoption chatter; IREAD-3-style testing vocabulary is at its annual low. **An August measurement is not a steady-state rate.** | `keyword_candidates_research_2026-08-11.md` Limitations §4 |

---

## 11. Not verified / open questions

1. **Nothing here is measured.** No string in this document has been run against
   the actor. Every confidence value is judgement about vocabulary, not a yield
   prediction.
2. **Hashtag volume is unobtainable and no number appears in this document.**
   The `/feed/hashtag/` page is login-walled — re-verified 2026-08-12. **If a
   follower count ever appears in a revision of this file without a stated
   method, treat it as fabricated.**
3. **LinkedIn does not document hashtag search behaviour or any per-post
   hashtag limit** anywhere I could find. The "3–5 hashtags" advice that
   saturates the web is third-party. **I found no LinkedIn-owned page on it and
   I am not asserting one exists.**
4. **Six `.gov` sources refused direct fetch** — `michigan.gov`,
   `education.ohio.gov`, `codes.ohio.gov`, `doe.virginia.gov`,
   `dpi.wi.gov` (DNS), `docs.legis.wisconsin.gov` (connection refused) — and
   `legislature.mi.gov`'s PDF failed TLS validation. Those rows are marked
   `[SEARCH]`: the content was quoted by a search engine *from those pages*, not
   read by me. **The Michigan and Ohio rows in §9 are the weakest and should be
   re-verified before being quoted to Derek.**
5. **Michigan's Public Act number was not found.** Bills HB 5697 and HB 5646
   are identified; the enacted PA number is not. Anyone citing this to Derek
   should look it up.
6. **Wilson's credential names are only partly verified.** `wilsonlanguage.com`
   confirms *Wilson Reading System® Certifications* and *Wilson® Professional
   Credentials* exist; the credentials page 404'd, so `Wilson Dyslexia
   Practitioner` rests on a live LinkedIn headline observed in this repo's own
   B1 roster, not on Wilson's site.
7. **Heggerty's program names are not verified.** heggerty.org returned only
   the heading *"Heggerty Phonemic Awareness & Early Literacy Programs"*. Any
   sub-program name (e.g. "Bridge the Gap") is **unverified** and is not listed.
8. **Acadience's assessment names are not verified** — acadiencelearning.org
   403'd. Only the brand's presence on Wilson's programs page is confirmed.
9. **UFLI's acronym expansion is not stated on UF's own page.** I did not find
   it there and am not guessing.
10. **SIPPS's acronym expansion is not stated on Collaborative Classroom's own
    page.** Same.
11. **The Reading League chapter count is inconsistent between two TRL pages** —
    one says *"46 state chapters"*, the chapter listing reads as all 50 + DC.
    **I did not reconcile it.** The chapter-name hashtag idea does not depend on
    the count.
12. **`#TRLSummit` is out of season.** The 2026 Summit was May 5–6 2026. An
    August probe measures its floor, not its ceiling.
13. **No state's LinkedIn posting volume is measured anywhere.** §9a's ranking
    is INFERENCE from statutory deadlines and cohort sizes. Arm S's failure is
    the standing warning against assuming mandate salience converts to supply.
14. **Overlap against the live 18 is unmeasured for every candidate here.**
    Measured cross-keyword overlap was 15.3% across the 22-keyword sweep, which
    argues for breadth — but `classroom phonics instruction` was 0-of-8
    sole-source, i.e. pure redundancy. **A candidate with high volume and low
    sole-source is not new supply.**
15. **The `LETRS` internals hypothesis has one specific risk I cannot price:**
    unit-level posts ("just finished Unit 4! 🎉") may be exactly the
    `Personal announcement` / `Generic motivational` auto-skip genre. **The
    string could work perfectly and still yield zero eligible.** That is the
    same trap `career pathways students` fell into — 90% US, 100% sole-source,
    0 eligible. **Eligibility is the only acceptable test.**

---

## 12. If this is ever tested

**Not a recommendation to test it now.** `scrape_stage_guide.md` §5 owns the
sequence and this document sits at step 5, behind: catch up the lost scrape day,
re-enable `daily-cycle`, three cycles of per-keyword yield, and attack the six
dead queries. Restating the constraints that would govern a sweep:

- **Repetition across runs separated in time.** Within-run replicates are
  correlated and prove nothing (`src/apify_client.py`, P84 block).
- **Every arm carries a CONTROL** with a known stable count — `#scienceofreading`
  at ~43, `AI policy schools` at ~50.
- **The scoring flip rate (~16.7%) is the error bar.** Any eligible-rate
  difference smaller than that is not a finding.
- **The highest-value single sub-arm here is LETRS internals** (`Bridge to
  Practice`, `LETRS Volume 2`, `LETRS cohort`, `LETRS facilitator`) — four
  strings, structurally un-typeable by non-US-educators, and the only category
  in this document that no prior sweep touched.
- **Read the artifact, not the aggregate.** A zero is only attributable when the
  control fired and the returned posts were actually read.
