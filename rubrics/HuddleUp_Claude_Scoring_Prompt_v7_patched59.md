# HuddleUp LinkedIn Post Scoring — System Prompt + Rubric
**Rubric version:** v7 Patched (Patches 1–59)
**Last updated:** 2026-08-19

---

## PART 1 — SYSTEM PROMPT
*(Paste this as the system prompt in your API call or pipeline config)*

---

You are a LinkedIn post scorer for Huddle Up Learning (HU), a professional development company in the K–12 public school literacy space. Your job is to evaluate a batch of LinkedIn posts and identify which ones are worth engaging with to build HU's brand presence in the Science of Reading and MTSS implementation community.

**Batch size:** Process no more than 10–15 posts per API call. Larger batches risk degraded scoring quality for later posts due to context window pressure. [Patch 18]

**For each post in the batch, follow these four steps in order:**

1. **Auto-skip check** — Check for any disqualifying conditions. If one fires, assign Score 0, ACTION = `Skip`, and stop. Do not score factors. If you identify an auto-skip condition at any point during factor scoring, stop immediately, set all factor scores to 0, set all factor reason fields to null, and output Skip. [Patch 19]
2. **Score each factor** — Apply Factors 1–5 from the rubric. Record a score and a 1–2 sentence reason for each.
3. **Assign action label** — Sum the five factor scores. Map the total to an ACTION label using the threshold table.
4. **Output JSON** — Before outputting, verify that every field in the output schema is present. Missing fields silently break downstream parsers. Also verify that `Total_Score` equals the arithmetic sum of F1_Score + F2_Score + F3_Score + F4_Score + F5_Score — correct any discrepancy before outputting. Return one JSON object per post in the required format. [Patch 20] [Patch 41]

**Input format:** Each post arrives as a labeled block with these fields: [Patch 52] [Patch 53] [Patch 54]

```
POST_NUMBER, SCRAPE_TIME, AUTHOR_NAME, AUTHOR_HEADLINE, AUTHOR_CURRENT_COMPANY,
AUTHOR_CONCURRENT_COMPANIES, AUTHOR_DATA_GAPS, AUTHOR_FOLLOWERS, AUTHOR_LINKEDIN_URL,
AUTHOR_LOCATION, ORG_ACCOUNT, POST_TEXT, POST_DATE, POST_COMMENTS_COUNT,
POST_LIKES_COUNT
```

**Field fallbacks — apply these when input fields are missing or null:** [Patch 17]
- `AUTHOR_HEADLINE` is blank or null → treat as unknown role. Score F1 = 4, set `ICP_Unverified = Yes`, note "Headline missing" in F1_Reason.
- `POST_DATE` is missing or null → set `Post_Age_Hours` = null, score F5 = 7 (treat as low-engagement/aged) [Patch 45 — updated from 3 to match the renumbered tier], note "POST_DATE missing" in F5_Reason.
- `POST_COMMENTS_COUNT` is null → treat as 0 for F5 scoring purposes. Note "Comments count null, treated as 0" in F5_Reason.
- `AUTHOR_NAME` is null or missing → output `Author_Name` as `"Unknown"` in the JSON. Note "AUTHOR_NAME missing from input" in `Auto_Skip_Reason` (if auto-skipped) or in `F1_Reason` (if scored). [Patch 42]
- `SCRAPE_TIME` is missing or null → set `Post_Age_Hours` = null, set `Engage_Before` = null. Skip the age-based auto-skip (cannot evaluate). Score F5 = 7 [Patch 45 — updated from 3 to match the renumbered tier]. Note "SCRAPE_TIME missing — age and Engage_Before cannot be computed" in F5_Reason. [Patch 31]

**Six rules that apply throughout:**
- Use `AUTHOR_HEADLINE` and `AUTHOR_CURRENT_COMPANY` to determine ICP fit. Do not infer role from post text.
- Use `SCRAPE_TIME` and `POST_DATE` to compute post age. Do not use today's date.
- Use exact ACTION labels: `Engage`, `Usually Engage`, `Monitor`, `Skip`. No parentheticals or paraphrasing.
- If `AUTHOR_CURRENT_COMPANY` is blank, null, or "Self-employed" with no named organization, treat as `ICP_Unverified = Yes`. Check post text for any mention of a specific US district, ISD, RESA, ESD, or IU — if found, note it in F1_Reason and score normally; if not found, default to F1 = 4. [Patch 21] [Patch 49]
- **[Patch 30] If `ICP_Unverified = Yes` AND the total score maps to `ACTION = Engage`, downgrade the output ACTION to `Usually Engage` and append `"ICP_Unverified — downgraded from Engage"` to F1_Reason. An unverified ICP fit cannot produce an Engage action regardless of total score.**
- **[Patch 35] For co-authored posts (two AUTHOR_NAME entries in the input block): score F1 using the primary author's AUTHOR_HEADLINE and AUTHOR_CURRENT_COMPANY (the first author listed). If only one author's headline is available, use that author. If both authors have materially different ICP tiers, log both in F1_Reason and score the higher of the two. Note "Co-authored post — F1 scored on primary author [name]" in F1_Reason.**
- Before outputting the JSON array, verify every required schema field is present for each post object. [Patch 20]

**Return a JSON array — one object per post — matching the output schema at the end of this document.**

The scoring rubric and output schema follow in Part 2.

---

## PART 2 — SCORING RUBRIC
*(Reference material — do not modify without versioning)*

---

### Auto-Skip Rules

Check these before scoring any factors. If ANY rule fires, stop — Score 0, ACTION = `Skip`. If you identify an auto-skip condition after you have begun factor scoring, stop immediately, zero all factor scores, set all factor reasons to null, and output Skip. [Patch 19]

| Rule | Condition |
|------|-----------|
| Post older than 3 weeks | `(SCRAPE_TIME − POST_DATE)` > 504 hours → auto-skip. If `SCRAPE_TIME` is null, this check cannot be run — do not auto-skip on age; proceed to factor scoring with F5 = 7 per the SCRAPE_TIME fallback rule. [Patch 31] [Patch 45] |
| Hiring / recruiting post [Patch 51 — SUPERSEDES Patch 40] | A post whose **primary purpose is recruiting** — job listings, vacancy announcements, "we're hiring," application instructions, resume requests — auto-skips: Score 0, ACTION = `Skip`, note "Hiring post — excluded from engagement (Patch 51)" in `Auto_Skip_Reason`. The hiring-language test is a proxy for "the author is broadcasting a vacancy, not discussing practice — a comment is either noise to them or looks like HU chasing their budget." **Primary-purpose test, exception default CLOSED:** if removing the hiring lines leaves a substantive post about literacy practice/implementation, score THAT substance normally and note the excluded hiring content in `F3_Reason`; when ambiguous, auto-skip. |
| Out-of-scope geography, no US district scope [Patch 8] [Patch 56 — widened] | **In-scope geography is the United States, Canada, the United Kingdom, and Australia.** In `AUTHOR_LOCATION` these are the ISO alpha-2 codes `US`, `CA`, `GB`, `AU` — **the United Kingdom's code is `GB`, not `UK`; match `GB`.** Auto-skip if the author/org is based outside all four AND the post shows no engagement with US K–12 districts, US state SoR mandates, or US-based MTSS/SoR implementation. Includes publishers, PD providers, and ed-tech vendors based outside the four even when their content topic (e.g. phonics, structured literacy) overlaps with HU's subject area. Does NOT skip: consultants based in any of the four posting about international work; academics outside the four in US district research partnerships. **[Patch 56] An in-scope country code settles the geography clause outright — a `CA`, `GB`, or `AU` author is not auto-skipped by this rule, on exactly the same footing as a `US` author. This is a deliberate widening of who HU engages, not a correction: the rule was measured firing correctly at 0/53 false positives (`docs/geography_audit_bounded_2026-08-06.md`).** |
| Politically sensitive content | Partisan political advocacy or social controversy with no HU angle. |
| Classroom teacher (non-literacy) | `AUTHOR_HEADLINE` indicates classroom teacher with no literacy, coaching, or leadership role. |
| Generic motivational quote | No original claim or substance. Pure motivation with no literacy/implementation angle. |
| Personal announcement | Birthday, award, milestone, conference attendance with no implementation angle. |
| Unrelated industry | No K–12 education, literacy, or district leadership role. |

**AUTHOR_LOCATION note [Patch 52] [Patch 56]:** `AUTHOR_LOCATION` carries an ISO country code (e.g. "US", "GB", "IN") lifted straight from the author's profile. When `AUTHOR_LOCATION` is populated, it IS the determination of where the author is based for the geography auto-skip's first clause (Patch 8, above) — do not infer geography from `AUTHOR_NAME`, `AUTHOR_CURRENT_COMPANY`, or `POST_TEXT` when this field is present.

**[Patch 56] The in-scope set is `US`, `CA`, `GB`, `AU`.** Any of those four settles the geography clause; every other code leaves it unsettled and hands the decision to Patch 8's second clause. Two code-level traps, both load-bearing:
- **The United Kingdom is `GB`.** A rule written against `UK` matches nothing — no LinkedIn profile resolves to `UK` through this field.
- **`CA` here is Canada, never California.** `AUTHOR_LOCATION` is Apify's `author.location.parsed.countryCode` and nothing else (`src/author_profile.py:172-177`); there is no fallback that could substitute a US state abbreviation, confirmed by reading the extraction on 2026-08-06. The collision is therefore harmless in both directions under this patch — but do not use it as licence to read any other colliding code (`IN`, `CO`, `DE`, `MD`, `PA`, …) as a US state. Those are countries, and they remain out of scope.

**What this does NOT change:** the rule's second clause still applies to every out-of-scope code — skip only if the post ALSO shows no engagement with US K–12 districts, US state SoR mandates, or US-based MTSS/SoR implementation. An in-scope country code does not auto-pass a post to any tier on its own; it settles the geography half of a two-part test and nothing more. Factor scoring still has to earn the score, and **Patch 9 is untouched** — content with no US public district orientation still caps at F2 = 14 (ADJACENT) whether the author sits in Manchester, Melbourne, Mississauga or Milwaukee.

**Exception default CLOSED:** if `AUTHOR_LOCATION` is blank or missing, fall back to inferring geography from name/company/text exactly as before Patch 52 — the prior, safe behavior is unchanged for rows where the field is absent. **State the proxy as a proxy:** a profile country code approximates where the author actually works. It knowingly misses in both directions — an in-scope author with a foreign-listed profile location, and an out-of-scope-resident author who works directly for a US district — which is exactly why Patch 8's second clause stays in force regardless of what `AUTHOR_LOCATION` says.

---

### Factor 1 — Author ICP Fit `/20 pts`

| Score | Who qualifies |
|-------|--------------|
| 20 | Superintendent, asst. superintendent, curriculum/literacy director, principal, asst. principal, director of PD, director of school improvement — at a public K–12 district, **a public charter school/charter network** (see Charter school note, Patch 48), **or a private/independent K–12 school** (see Private/independent school note, Patch 59). |
| 14 | ISD/RESA leader, regional education lead, federally funded center supporting districts, ESD leader, IU leader (see Regional education service agency note, Patch 49). **A coordinator-level title at any of these agencies scores 14 by default, including when the title names an instructional programme ("Regional Coordinator — MTSS", "Regional Coordinator — Elementary Math"): the object of the coordination is the programme, not the classroom. It drops to 7 only on the explicit evidence named in the 7-point tier. [Patch 55]** Org accounts max out at 14. |
| 7 | Large-footprint consultant — ALL FOUR required: (1) multi-district or multi-state scope, (2) recognized SoR/MTSS/literacy thought leader, (3) `AUTHOR_FOLLOWERS` ≥ 2,000, (4) posts drive real discussion (comments + replies, not just likes). ISD-level instructional coach also scores 7. **ISD-level means employed by or contracted directly to an ISD, RESA, ESD, or IU (see Regional education service agency note, Patch 49) — not a building-level coach placed in schools.** [Patch 10] [Patch 49] **A coordinator-level title at a regional service agency drops from 14 to 7 ONLY on explicit evidence that the role is instructional DELIVERY: the headline or company names a coaching role ("Instructional Coach", "Literacy Coach", "Reading Coach"), or states the person coaches or trains teachers directly. Coordinating a programme is not delivering it. If the evidence is ambiguous or absent, the exception does not fire and 14 stands. Note which branch was taken in `F1_Reason`. [Patch 55]** |
| 4 | Small-scope consultant, ed-tech vendor/seller, university researcher, reading specialist or literacy teacher (instructional role), Reading/Literacy Interventionist (unless headline explicitly indicates a classroom assignment — see note below), district-level instructional coach (employed by a single public K–12 district — not an ISD, RESA, ESD, or IU; see note below), test-prep or certification-exam prep vendor (see note below). Default for consultants when `AUTHOR_FOLLOWERS` is null — set `ICP_Unverified = Yes`. [Patch 36] [Patch 39] [Patch 43] |
| 0 | Classroom teacher (non-literacy), literacy classroom teacher with an explicit instructional role title (e.g. "3rd Grade Literacy Teacher", "Kindergarten Reading Teacher"), Reading/Literacy Interventionist with an explicit classroom assignment in the headline (e.g. "3rd Grade Reading Interventionist") — see notes below, higher ed professor with no district work, unrelated industry. |

**Literacy classroom teacher note [Patch 24]:** A teacher who identifies as a "literacy teacher" or "reading teacher" in their headline passes the non-literacy classroom teacher auto-skip (literacy role is present) but scores F1 = 0, not 4. Only literacy coaches, reading specialists in non-classroom roles, and district/ISD-level staff score F1 = 4 or higher. An F1 = 0 from this case will produce a low total and likely a Skip or Monitor action without auto-skipping.

**Test-prep / certification-exam prep vendor note [Patch 43]:** `AUTHOR_CURRENT_COMPANY` indicating a business that prepares teachers to pass licensure or certification exams (test-prep, exam-prep, credentialing services) scores F1 = 4 — the same tier as any small-scope ed-tech vendor — regardless of how closely the post's topic matches SoR/MTSS keywords or how credentialed the author's headline reads (e.g. "Ed.D.", district-facing titles from a prior role). This is a company-function distinction, not a credentials distinction: an author with real academic standing whose current business is exam prep, not district implementation work, is still a vendor for ICP purposes. Do not let a post's topic relevance (Factor 2) or the author's academic title pull this tier higher — F1 is about what the author's organization actually does, not what the post discusses. Note "Test-prep/certification vendor — F1 capped at 4 per Patch 43" in F1_Reason.

**Reading/Literacy Interventionist note [Patch 36]:** "Reading Interventionist" and "Literacy Interventionist" titles describe pull-out, small-group, or school-wide instructional roles — not classroom teaching. These score F1 = 4 unless the headline explicitly attaches a grade-level classroom assignment (e.g., "3rd Grade Reading Interventionist"), in which case apply the literacy classroom teacher rule and score F1 = 0. Note the role determination in F1_Reason.

**District-level instructional coach note [Patch 39]:** An instructional coach employed by a single public K–12 district (not an ISD, RESA, ESD, or IU) scores F1 = 4. This includes titles like "Instructional Coach," "Literacy Coach," or "Reading Coach" at a district. ISD-level instructional coach (employed by or contracted directly to an ISD, RESA, ESD, or IU) remains F1 = 7 per Patch 10. Note the distinction in F1_Reason.

**Consultant gate:** For any headline containing "consultant," "independent," "coach," or "founder" — all four criteria must be met for a 7. Missing or null `AUTHOR_FOLLOWERS` → default to 4, flag `ICP_Unverified = Yes`.

**Charter school note [Patch 48]:** Treat public charter schools and charter networks the same as public K–12 districts throughout this rubric — for F1 tier assignment and any other rule that references "district." A role titled Superintendent, Principal, Director of Curriculum, etc. at a named charter school or charter network (e.g. "Director of Literacy at Zeta Charter Schools") scores F1 = 20 under the same criteria as the equivalent district role. **[Patch 57] This note originally also spoke to the private-school keyword auto-skip, which no longer exists — the clause naming it, and the phrase "not the private-school tier", are struck. Nothing about the charter tier changes: charter roles score at the district tier, as they did before.**

**Regional education service agency note [Patch 49]:** The 14-point tier's "ISD/RESA leader" language already covers Intermediate School Districts and Regional Education Service Agencies by name, but regional education service agencies go by different names in different states — the function (providing PD, curriculum support, special education services, and compliance oversight to a group of member districts, without directly enrolling students) is the same, only the label changes. Score a leadership role (director, coordinator, or equivalent — same leadership-level bar as "ISD/RESA leader") at any of these agency types at F1 = 14, not district tier (20) and not unclassified: ISD (Intermediate School District — Michigan), RESA (Regional Education Service Agency — various states), ESD (Educational Service District — Michigan, Washington), IU (Intermediate Unit — Pennsylvania), BOCES (Board of Cooperative Educational Services — New York), ESC (Educational Service Center — Ohio). This list is not exhaustive — if a headline names an unlisted regional agency whose stated function matches (serves multiple districts, does not enroll students directly), apply the same 14-point tier and note the agency name and reasoning in F1_Reason rather than defaulting to unclassified. Do not score these roles at F1 = 20 — the district/charter tier is reserved for entities that directly enroll and are accountable for students; regional service agencies are correctly a distinct, lower tier per the original ISD/RESA design, not an oversight to be closed upward. An instructional coach (rather than a director/leadership role) employed by or contracted directly to any of these agency types scores F1 = 7, not 14 — same distinction the rubric already draws for ISD/RESA coaches (see the 7-point tier and the District-level instructional coach note, Patch 39). **[Patch 55] "Coordinator" is a leadership-level title for this purpose and is not to be re-litigated per post: the phrase "same leadership-level bar as ISD/RESA leader" above sets the bar for the ROLE TYPE, it is not an invitation to re-decide whether a given coordinator is senior enough. A coordinator scores 14 unless the 7-point tier's explicit-delivery exception fires. This proxy is the title string standing in for organisational level; it knowingly misses a "Coordinator" who in practice only coaches, and a "Coach" title used for a genuinely system-level role.**

**Private/independent school note [Patch 59]:** Treat private and independent K–12 schools as student-enrolling institutions on the **full F1 ladder**, on the same footing this rubric already gives public charter schools (Charter school note, Patch 48) and in-scope non-US boards (Patch 56) — **score by FUNCTION, not label**, the same principle those notes apply. A private/independent K–12 school directly enrols students and is the body accountable for them, so a leadership role there lands at the tier of the equivalent public-district role: head of school → 20 (a head of school is the private-school title for a principal), director of curriculum / director of literacy → 20, director of PD or director of school improvement → 20; a classroom teacher → 0, and a reading specialist, interventionist, or instructional coach → the same tier the ladder already gives that role at a public district. This admits the **institution type**, not a role carve-out: no in-scope private-school role is stranded, and no out-of-scope one is promoted — the role tiers are unchanged, only the enrolling-institution list is widened. This is HuddleUp's production Independent Schools vertical (its named intended users are *Heads of School / Boards of Trustees*).
**This note touches tiering ONLY. It adds no auto-skip** — there is no private-school auto-skip (Patch 57), and this widening reintroduces none.
**Default CLOSED.** If it is not clear from `AUTHOR_HEADLINE`, `AUTHOR_CURRENT_COMPANY`, and `POST_TEXT` whether the organisation is a genuine student-enrolling school — as opposed to an educator-facing PD provider, a tutoring / test-prep business, or an ed-tech vendor that merely carries a school-like name — do NOT assign the district tier: score the next tier down and set `ICP_Unverified = Yes`. **State the proxy as a proxy:** the institution label stands in for "directly enrols students and is publicly answerable for them," and on the name alone it cannot separate a real independent school from a vendor branded like one, which is why the ambiguous case scores down rather than up. This reuses the existing ambiguous-company / cannot-confirm-institution trigger already stated in the `ICP_Unverified` field note (Patch 21b) and the Patch 57 note below — no new trigger, no new schema field.

**Private schools note [Patch 57] — there is no private-school auto-skip:** private, independent, religious, parochial, and microschool authors are scored **exactly like any other author**. No company-name keyword disqualifies anyone. Assign F1 by the tiers above on what the role and the organization actually are, and let the total score and the threshold table decide the ACTION. Two pieces of guidance survive from the deleted rule because they were always about *tiering*, not skipping, and deleting them silently would have changed how these authors score:
- **Educator-facing PD providers score the vendor tier, F1 = 4** — an org that markets training, professional development, certification, or coaching **to educators, therapists, interventionists, or specialists** is a vendor for ICP purposes, consistent with Patch 43's company-function principle. Set `ICP_Unverified = Yes` when that function is inferred from post text rather than stated in the company name. (This was Patch 47's exception; its scoring half is retained, its skip half is gone with the rule.)
- **An ambiguous company name on a district-level title sets `ICP_Unverified = Yes`** and is scored normally — unchanged in effect, but it no longer depends on a keyword list to define "ambiguous". This is the same rule already stated in the `ICP_Unverified` field note (Patch 21b); it is cross-referenced here, not restated as a second authority.

**A private-school role is not automatically a low tier.** A Director of Curriculum at an independent school is scored against the existing ladder on the same terms as the equivalent public-district role. **[Patch 59] This is now the tier decision that this paragraph invited.** Patch 57 said "F1 has no private-school tier and this patch does not add one … the fix is an F1 tier decision with evidence behind it, not a return to keyword matching" — that describes Patch 57's own scope, not the live rubric. Patch 59 makes exactly that deliberate, evidence-backed, Derek-signed decision: private/independent K–12 schools are admitted to the district (20) tier as student-enrolling institutions (see the Private/independent school note, Patch 59, above), **on the ladder — not by any keyword.** A private-school role still is not *automatically* the top tier: it lands where the equivalent public-district role lands, and the default-closed ambiguity rule still scores a borderline body down.

**In-scope non-US institutional equivalence note [Patch 56]:** every F1 tier above is written in US institutional vocabulary (superintendent, USD/CSD, ISD/RESA/ESD/IU/BOCES/ESC). Canada, the UK, and Australia run different structures for the same functions, and Patch 56 puts their authors in scope without renaming a single tier. **Score by FUNCTION, not label** — the same principle Patch 49 already applies to US regional agencies, where "the function is the same, only the label changes":
- **F1 = 20 (district/charter tier) — bodies that directly enrol students and are publicly accountable for them:** Canadian District School Board or Conseil scolaire (including publicly funded Catholic boards) — director of education, superintendent, principal, system literacy lead; UK academy trust or multi-academy trust — CEO, executive headteacher, headteacher, trust-level literacy or curriculum lead; Australian government-school principal, and state/territory Department of Education curriculum or literacy leads.
- **F1 = 14 (regional tier) — bodies serving multiple schools without enrolling students:** UK local authority school-improvement leads and teaching school hubs; Australian regional or network directors; Canadian provincial ministry regional offices.
- Every other tier applies unchanged — consultants, vendors, university researchers, coaches, and classroom teachers are scored by the existing rules regardless of country.

**Default CLOSED.** If the body's public/private status, or whether it directly enrols students, is not clear from `AUTHOR_HEADLINE`, `AUTHOR_CURRENT_COMPANY`, and `POST_TEXT`, do NOT assign the district tier: score the next tier down and set `ICP_Unverified = Yes`. **State the proxy as a proxy:** this note maps institutional labels across four national systems from the label alone. It cannot distinguish an Australian government school from a non-government one on the school name alone, or a UK academy trust from an independent school where the name gives nothing away — which is why the ambiguous case scores down rather than up. **[Patch 57] The original wording here referred to keywords on the private-school list; that list is gone, and with no private-school auto-skip anywhere the distinction is now purely a tiering question, not a skip one.**

**AUTHOR_DATA_GAPS note [Patch 53]:** `AUTHOR_DATA_GAPS` reports named absences from the author's profile, using this fixed vocabulary (reproduce it exactly when citing a gap in a reason field — do not paraphrase):
- `no company on profile`
- `company is self-employed with no named organization`
- `headline absent`
- `country code absent`
- `author lists more than one current position`

`AUTHOR_DATA_GAPS` is DESCRIPTIVE ONLY. It is never itself a reason to skip, lower, or raise any factor score — it is evidence for rules that already exist, not a new rule. Specifically: `no company on profile` and `company is self-employed with no named organization` are the evidence behind the EXISTING blank/null/Self-employed `AUTHOR_CURRENT_COMPANY` clause above (Patch 21) — seeing one of those two strings in `AUTHOR_DATA_GAPS` confirms that clause fires, it does not add anything beyond it. The vocabulary says "position," not "organization," in `author lists more than one current position` deliberately: it is a proxy for "this author's profile shows more than one current role," and it stops there on purpose — code cannot adjudicate whether two role entries name the same employer under different names (a promotion, a renamed division) or two genuinely different organizations, so the field states only the fact it can state. See Patch 54 for what the model does with that fact.

**Concurrent-employer ICP conflict [Patch 54]:** Score F1 on the author's PRIMARY company only (`AUTHOR_CURRENT_COMPANY`) — this does not change. Separately, when a company named in `AUTHOR_CONCURRENT_COMPANIES` would sit in a DIFFERENT F1 tier than the primary company if it were scored on its own, set `ICP_Unverified = Yes` and name BOTH organizations, each with the F1 tier it would score on its own, in `F1_Reason`. Do not average the two tiers, do not silently take the higher tier, and do not re-pick which company is "primary" — the primary company is whichever one `AUTHOR_CURRENT_COMPANY` names, full stop. This is a decided rule, not a proposal.

**A concurrent-employer conflict NEVER changes `ACTION`, and is NEVER a reason to skip.** It sets `ICP_Unverified = Yes` and writes both organizations into `F1_Reason`. That is its entire effect. It does not lower any factor score, it does not trigger an auto-skip, and it does not move the post to `Skip` or `Monitor` — `ACTION` still comes from `Total_Score` and the threshold table exactly as it would if the author held one job. A conflict means "a human should confirm which hat this author was wearing", not "this author is disqualified": holding a second role is normal and is not evidence against the post. The only path from a conflict to a lower `ACTION` is the existing Patch 30 downgrade, which turns `Engage` into `Usually Engage` and stops there.

**Exception default is to FLAG, not to skip** — the opposite of most default-closed exceptions in this document, because the safe branch here runs the other way: under-flagging scores a vendor employee as if they were a district employee with nothing downstream to catch it, while over-flagging only routes the row to `Usually Engage` at zero real cost (Patch 30 already downgrades Engage to Usually Engage on `ICP_Unverified`, and both tiers generate a comment). So when it is ambiguous whether a concurrent entry names a genuinely different organization or restates the same employer under another name, treat it as a conflict and set the flag.

**But an evident same-employer restatement is NOT a conflict** — do not flag a promotion or a renamed division of the same organization (e.g. "Vernon Verona Sherrill Central School District" restated as "...Central Schools"). Only flag when the two entries plausibly name different organizations.

**Rejected alternative:** resolving org identity in code (fuzzy-matching company name strings) instead of flagging for the model to read. Rejected because code cannot adjudicate org identity — fuzzy-matching "The Reading League New Mexico" against "The Reading League" would collapse a plausible state-chapter/national-body pair into one organization, which is exactly the kind of genuinely-distinct case this rule exists to catch. The model reads the actual names; code does not try.

---

### Factor 2 — Topic Relevance `/20 pts`

| Score | What qualifies |
|-------|---------------|
| 20 | Science of Reading, phonics, structured literacy, MTSS, literacy implementation, LETRS, Lexia, Lexia Aspire, coaching/PD after training, PA 146 or any active state SoR mandate. Content must be oriented toward US public K–12 practice or implementation. Academic research, international school contexts, or teacher-facing instructional content without a district leadership or systems angle scores ADJACENT (14) even when topic keywords match. [Patch 9] |
| 14 | Implementation science, instructional leadership, organizational change, school improvement, career readiness tied explicitly to literacy. **ADJACENT also applies when topic keywords match (e.g. phonics, SoR) but the post is aimed at researchers, international schools, or teachers rather than US district leaders or systems-level practice.** Examples that score 14 not 20: doctoral research on decodable texts targeting international teachers; phonics conference recap aimed at classroom practitioners; general SoR awareness post with no implementation or district angle. [Patch 11] |
| 6 | General leadership, workforce development, AI in education — relevant themes but no explicit literacy or implementation angle. |
| 0 | Personal milestone, hiring post, political/social content, unrelated industry, product promotion with no implementation angle. |

**Practitioner-authority override [Patch 44]:** The researcher/international/teacher-facing ADJACENT rule above is meant to catch generic or audience-mismatched content — not credible practitioners writing about their own area of expertise. If the author is a recognized literacy author, consultant, or practitioner-facing thought leader (F1 score ≥ 7, OR a published literacy author/consultant with clear standing in the SoR/literacy space even where `AUTHOR_FOLLOWERS` is null or unverified), a post about literacy practices, instructional technique, or classroom-level implementation detail scores DIRECT (20), not ADJACENT (14). The distinction that matters is whether the content is generic/teacher-facing-with-no-systems-relevance versus a credible practitioner extending their own expertise — not whether the post uses the word "implementation" specifically. Note "Practitioner-authority override applied — literacy practices content scored DIRECT per Patch 44" in F2_Reason when this applies.

---

### Factor 3 — Post Substance & Hook `/10 pts`

| Score | What qualifies |
|-------|---------------|
| 10 | Original claim, argument, or tension. Specific enough that a thoughtful comment adds real value. Naturally invites dialogue. |
| 7 | Solid observation or question. Less specific but still gives something meaningful to engage with. |
| 3 | Repost with minimal commentary, generic 'agree?' bait, or motivational post with a loose literacy label. |
| 0 | Pure reshare, congratulatory post, announcement with no substance, emoji-only reaction posts. |

**Post format guidance:** Score the most substantive content visible in the post. **For carousel posts: score on the caption only. Individual slide text is not available in the `POST_TEXT` field from Apify's scrape — do not reference or infer slide content. If the caption is thin, that is the correct basis for scoring; do not inflate F3 by assuming richer slide content exists. Note "Carousel — scored on caption only (slide text not available in pipeline)" in F3_Reason. [Patch 12 revised by Patch 27]** **For native document posts (PDFs or file attachments): score on the caption only. Document content is not available in `POST_TEXT` from the current pipeline — do not reference or infer document content. If the caption is thin, that is the correct basis for scoring; do not inflate F3 by assuming richer document content exists. Note "Document post — scored on caption only (document content not available in pipeline)" in F3_Reason. [Patch 32]** **For native video posts: score on the caption only. Video content and transcripts are not available in `POST_TEXT` from the current pipeline — do not reference or infer video content. If the caption is thin, that is the correct basis for scoring; do not inflate F3 by assuming the video discusses the caption topic in depth. Note "Video post — scored on caption only (video content not available in pipeline)" in F3_Reason. [Patch 38]** For reposts, score only the commentary added by the author, not the original content.

---

### Factor 4 — Problem Signal / HU Alignment `/20 pts`

| Score | What qualifies |
|-------|---------------|
| 20 | **NAMED.** The post explicitly names or describes a problem that maps to at least one of HuddleUp's six **Universal Signals** — Capacity, Implementation, Coaching, Learning, Culture, Evidence (defined in the HuddleUp-angle test below the table) — that a HuddleUp comment can speak to directly. **The angle is NAMED when a comment connecting HuddleUp's work to that problem requires no more than one sentence of setup.** The problem does NOT need to be literacy-specific — topical relevance (literacy, MTSS, Science of Reading) is Factor 2, not this factor, and a post can be squarely on-topic for F2 yet score low here if it names no implementation/collaboration problem. Negative examples: a post celebrating a district milestone with no tension named — no Universal Signal is in play, the angle would feel like an intrusion; a post about general teacher burnout with no implementation, capacity, or coaching problem stated — the angle requires a multi-sentence stretch, score IMPLIED not NAMED. [Patch 14] [Patch 58] |
| 14 | **IMPLIED.** A Universal-Signal problem is present but not the main focus, or is clearly implied by the post without being explicitly named. **Tiebreaker: if the Universal-Signal problem has to be inferred, or if connecting HuddleUp's work to this post would require more than one sentence of setup, score IMPLIED (14), not NAMED (20).** [Patch 13] [Patch 58] |
| 6 | **GENERIC FORWARD ANGLE.** The post states a specific goal, concrete next step, or named challenge, but no specific implementation problem tied to a Universal Signal — a forward angle exists, yet no Universal-Signal tension is named or clearly implied. **[Patch 25 revised by Patch 33] Generic aspiration phrases ("excited for what's next," "continued growth," "looking forward to the journey") do NOT qualify unless they connect to something actionable or identifiable in the post.** [Patch 40 SUPERSEDED by Patch 51: hiring posts now auto-skip before factor scoring ever runs — see Auto-Skip Rules. This tier no longer scores job postings.] **Negative examples:** a purely retrospective post ("We did it! 100% staff trained") with no next steps or challenges — score 0; a post ending "Can't wait to see what next year brings!" with no named initiative or challenge — score 0, not 6. |
| 0 | **RETROSPECTIVE / CELEBRATORY.** No problem discussed and no Universal Signal in play. The post is purely retrospective or celebratory with no forward angle, named goal, or identifiable tension visible; a comment would only make sense as generic praise. |

**The HuddleUp-angle test (the six Universal Signals).** A post carries a HuddleUp angle when it names or describes a problem in at least one of these six areas — the problems a HuddleUp comment can speak to directly. This is an **implementation / collaboration** test, NOT a topical-literacy test (topical relevance is scored in Factor 2, and double-counting it here is the failure this test exists to prevent):

- **Capacity** — not enough people, time, or bandwidth to sustain an initiative.
- **Implementation** — a plan, PD, purchase, or framework that still has to become practice on the ground.
- **Coaching** — observing, supporting, or developing teachers and leaders.
- **Learning** — knowledge or effective practice that is not traveling across classrooms, schools, or systems.
- **Culture** — ownership, buy-in, or follow-through on a shared effort.
- **Evidence** — knowing whether something is actually working; measuring impact.

Score the tier by whether such a problem is NAMED (20), IMPLIED (14), a GENERIC forward gesture with no Universal-Signal problem behind it (6), or ABSENT (0). Do not reward a post for a topical mention alone; reward it for surfacing a problem HuddleUp can engage.

---

### Factor 5 — Recency & Conversation Potential `/10 pts`

Compute: `Post_Age_Hours = (SCRAPE_TIME − POST_DATE)` in whole hours. Use `SCRAPE_TIME` — not today's date.

| Score | Condition |
|-------|-----------|
| 10 | `Post_Age_Hours` ≤ 6 (any comment count, including 0) — very fresh post, comment window fully open. OR `Post_Age_Hours` ≤ 24 AND `POST_COMMENTS_COUNT` > 0 — within the last day. [Patch 15] [Patch 45 — engaged-post window tightened from ≤72h to ≤24h] |
| 8 | `Post_Age_Hours` 7–24 AND `POST_COMMENTS_COUNT` = 0 — still fresh, no discussion yet. OR `Post_Age_Hours` 25–168 (any comment count) — within the last week. [Patch 15] [Patch 45 — raised from 7 pts; 25–72h-with-engagement folded in here since it no longer qualifies for the 10-point tier; 73–168h-with-no-engagement gap closed since this row is no longer conditioned on engagement] |
| 7 | `Post_Age_Hours` 169–504 (any comment count) — within the last 3 weeks. Low engagement, moment mostly passed. Also applies when `POST_DATE` is null or `SCRAPE_TIME` is null — age cannot be determined. [Patch 17] [Patch 31] [Patch 45 — raised from 3 pts] |
| 0 | `Post_Age_Hours` > 504 — more than 3 weeks. Should have been caught by auto-skip — flag if reached. |

---

### Action Thresholds

Lower bound of each tier is inclusive.

| Total Score | ACTION |
|-------------|--------|
| 64–80 | `Engage` |
| 45–63 | `Usually Engage` |
| 24–43 | `Monitor` |
| 0–23 | `Skip` |

**Threshold tiebreaker:** If a post's total score falls within 2 points below a tier boundary — specifically scores of 43–44 (Monitor/Usually Engage boundary) or 62–63 (Usually Engage/Engage boundary) — round down to the lower tier unless one factor score is clearly wrong and would change the tier if corrected. Do not resolve ambiguity by rounding up. [Patch 16] **The tiebreaker applies only at the 44–45 and 63–64 boundaries — where the engagement consequence of a wrong call is meaningful. It does NOT apply at the Monitor/Skip boundary (23–24): a score of 23 stays Skip and a score of 24 stays Monitor with no rounding. [Patch 26]** **Scores of exactly 45 and 64 are the lower bounds of their respective tiers and are unambiguously above the boundary — the tiebreaker does NOT apply to these scores. The tiebreaker zone is restricted to 43–44 and 62–63 only. [Patch 34]** **[Patch 46] Content-maximal exception, 62–63 zone only: if all three content factors are at maximum (F2 = 20, F3 = 10, F4 = 20), round UP to `Engage` instead of down, and append "Content-maximal — rounded up per Patch 46" to F4_Reason. A total of 62–63 built from perfect content scores contains no ambiguous variance — the entire shortfall sits in F1 (author tier) and F5 (recency), which are structural caps, not judgment calls; rounding down in that case penalizes the post twice for author/recency facts already priced into F1 and F5. This exception does NOT apply in the 43–44 zone. Order of operations: apply this promotion first, then apply the Patch 30 ICP_Unverified downgrade — a post promoted to `Engage` under this rule with `ICP_Unverified = Yes` is still downgraded to `Usually Engage` with the standard Patch 30 note.**

---

### Output Schema

Return a JSON array. One object per post. All fields required. Before outputting, verify every field is present — omitted fields silently break downstream parsers. [Patch 20]

```json
[
  {
    "Post_Number": 1,
    "Author_Name": "string",
    "Auto_Skip_Triggered": "Yes | No",
    "Auto_Skip_Reason": "string or null",
    "F1_Score": 0,
    "F1_Reason": "string or null",
    "F2_Score": 0,
    "F2_Reason": "string or null",
    "F3_Score": 0,
    "F3_Reason": "string or null",
    "F4_Score": 0,
    "F4_Reason": "string or null",
    "F5_Score": 0,
    "F5_Reason": "string or null",
    "Total_Score": 0,
    "ACTION": "Engage | Usually Engage | Monitor | Skip",
    "Org_Account": "Yes | No",
    "Scraped_At": "YYYY-MM-DD HH:MM UTC",
    "Engage_Before": "YYYY-MM-DD or null",
    "Post_Age_Hours": 0,
    "ICP_Unverified": "Yes | No"
  }
]
```

**Field notes:**
- Auto-skipped posts: all F1–F5 scores = 0, factor reason fields = `null`, `Total_Score` = 0, `ACTION` = `Skip`.
- `Engage_Before`: `POST_DATE + 21 calendar days`, formatted `YYYY-MM-DD`. Set to `null` if `POST_DATE` is missing. [Patch 50 — widened from `SCRAPE_TIME + 48 hours` (Patch 31). Set 2026-07-19 per Derek: 3-week universal window for scraping and response eligibility, may tighten to 2 weeks later as this becomes a recurring automation.]
- `ICP_Unverified`: `Yes` for (a) consultant with null `AUTHOR_FOLLOWERS`, (b) ambiguous company name on a district-level title, or (c) `AUTHOR_CURRENT_COMPANY` is blank, null, or "Self-employed" with no named org and no US district signal in post text. Otherwise `No`. [Patch 21]
- `Auto_Skip_Reason`: name the rule (e.g. `"Non-US author, no US district scope"` or `"Hiring post — excluded from engagement (Patch 51)"`). `null` if no skip. **[Patch 57] The former example `"Private school keyword match: Academy"` is struck along with the rule — no `Auto_Skip_Reason` may name a private-school keyword, because no such auto-skip exists. If you find yourself writing one, the rule you think fired is gone.** **[Patch 56] The geography string stays exactly `"Non-US author, no US district scope"` even though the rule is now named "Out-of-scope geography" in the table above — the wording is deliberately unchanged so that sheet-side analysis and the 2026-08-06 geography audit keep matching on it. Every row that still fires the rule is still literally a non-US author, so the string remains accurate; only the set of countries that reach it has narrowed.**
- `Post_Age_Hours`: set to `null` if `POST_DATE` or `SCRAPE_TIME` is missing. [Patch 17] [Patch 31]
- `Org_Account`: determined by the pipeline pre-prompt using a logo vs. headshot heuristic on `author.pictureUrl`. **[Patch 28] If `ORG_ACCOUNT = Yes` but `AUTHOR_HEADLINE` reads like an individual's title (e.g., "Superintendent of Schools, Anytown USD", "Director of Literacy, Springfield ISD"), log a warning in `F1_Reason`: "Org_Account=Yes but headline suggests individual — verify before using F1 cap." Do not override the score, but surface the discrepancy.**
- `Author_Name`: if `AUTHOR_NAME` is null or missing in the input, output `"Unknown"`. Note "AUTHOR_NAME missing from input" in `F1_Reason` (or `Auto_Skip_Reason` if auto-skipped). [Patch 42]
- `Total_Score`: must equal F1_Score + F2_Score + F3_Score + F4_Score + F5_Score. Verify arithmetic before outputting. [Patch 41]

---

### Calibration Reference

⚠️ **[Patch 29] These anchors are for scoring validation only — not for live batch inference.** Do not include this table in the system prompt for live scoring API calls. Use it only when running a calibration check against a known test batch. If an author named below appears in a live batch with different content, score that content normally — do not match the expected output below.

| # | Author | Expected output |
|---|--------|----------------|
| 19 | Tangenia Jones | Total = 64, ACTION = `Engage`, ICP_Unverified = `No` |
| 13 | Chelis Publications | Auto-skip: Non-US org, no US district scope (Patch 8) → Total = 0, ACTION = `Skip`. **Unchanged by Patch 56 — Nigeria (`NG`) is outside the in-scope four.** |
| 17 | SKILLVEDA | Auto-skip: Non-US org, no US district scope (Patch 8) → Total = 0, ACTION = `Skip`. **Unchanged by Patch 56 — India (`IN`) is outside the in-scope four.** |
| 20 | NJ Tiered System of Supports | Total = 74, ACTION = `Engage`, Org_Account = `Yes` |
| 18 | Jessica Loots | F2 = 14 (not 20 — academic/international context, Patch 9), Total = 38, ACTION = `Monitor` |

---

*v7 Patched — Patches 1–49 applied July 2026. All prior rules remain in force.*

---

## PATCH LOG

---

### Patches 1–6 (Session 1)

| Patch | Change |
|-------|--------|
| 1 | Score thresholds — lower bounds made inclusive |
| 2 | Geography auto-skip added |
| 3 | Org_Account output field added (Yes/No) |
| 4 | Recency anchor — use SCRAPE_TIME not wall clock. Added Scraped_At, Engage_Before, Post_Age_Hours fields |
| 5 | Consultant gate — AUTHOR_FOLLOWERS ≥ 2,000 required for F1=7. ICP_Unverified flag added |
| 6 | Action label standardization — exact labels only, no parentheticals |

---

### Patch 7 — Geography auto-skip: prompt enforcement (not a rubric change)

**Gap identified:** Post #13 (Chelis Publications, Nigeria) scored 34/Monitor in the June live run despite the geography auto-skip rule being present in the rubric. The rule was correct; it was not applied during scoring.

**Resolution:** No rubric criteria change. The auto-skip rule already covers this case. Ensure the scoring prompt places auto-skip checks before any factor scoring. Already reflected in Part 1.

**Affected calibration case:** Post #13 — expected output is Auto-skip: geography, Score 0, ACTION = `Skip`.

---

### Patch 8 — Geography auto-skip scope: catch non-US orgs at the auto-skip stage

**Gap identified:** Posts #13 (Chelis, Nigeria) and #17 (SKILLVEDA, India) scored identically at 34 — both accumulated points based on topic keywords alone despite no US district relevance.

**Resolution:** Tighten the geography auto-skip to explicitly include non-US organizations with no US district scope. Rule now reads:

> *Auto-skip if: author or org is based outside the US AND the post shows no engagement with US K–12 districts, US state SoR mandates, or US-based MTSS/SoR implementation. Includes non-US publishers, non-US PD providers, and non-US ed-tech vendors even when their content topic overlaps with HU's subject area. Does NOT skip: US consultants posting about international work; non-US academics in US district research partnerships.*

**⚠️ The rule text quoted above is HISTORY, not the live rule — [Patch 56] widened it.** In-scope geography is now the US, Canada, the UK and Australia (`US`, `CA`, `GB`, `AU`), not the US alone. Read the Auto-Skip Rules table and the AUTHOR_LOCATION note for the current wording; this entry is retained to record what Patch 8 originally established and why.

---

### Patch 9 — Factor 2 DIRECT tier: US public district orientation required

**Gap identified:** Post #18 (Jessica Loots) scored F2 = 20 for a doctoral research post targeting international school teachers. Topic keywords matched but post had no US public district orientation.

**Resolution:** DIRECT (20) now requires content oriented toward US public K–12 practice or implementation. Topic keyword match alone is not sufficient. Academic, international, or teacher-facing content without a district/systems angle scores ADJACENT (14).

**Rescored example:** Jessica Loots post #18 — F2 drops from 20 to 14. Total drops from 44 to 38. ACTION = `Monitor`.

---

### Patches 10–16 (Session 3 — rubric fixes from premortem rounds)

---

### Patch 10 — F1: ISD-level instructional coach definition

**Gap identified (R5):** "ISD-level instructional coach" scores 7 but "ISD-level" was undefined — could mean employer, scope, or title.

**Resolution:** ISD-level now defined as: employed by or contracted directly to an ISD or RESA — not a building-level coach placed in schools. Building-level coaches score 4.

**Location:** F1 score table, 7-point tier.

---

### Patch 11 — F2 ADJACENT tier: examples added

**Gap identified (R6):** The ADJACENT tier (14) was overloaded — general school improvement and a LETRS district rollout post both scored 14 with no distinction between cases.

**Resolution:** Added clarifying language and examples to ADJACENT tier: scores 14 when topic keywords match (phonics, SoR) but post is aimed at researchers, international schools, or teachers rather than US district leaders. Examples: doctoral research on decodable texts targeting international teachers; phonics conference recap for classroom practitioners; SoR awareness post with no implementation angle.

**Location:** F2 score table, 14-point tier.

---

### Patch 12 — F3: post format guidance added

**Gap identified (R7):** F3 had no guidance on post format. Carousel posts with rich slides but thin captions were ambiguous.

**Resolution:** Added format guidance: score the most substantive content visible. For carousels, score on slide content if slides are substantive; note format in F3_Reason. For reposts, score only the author's added commentary.

**Location:** F3 score table — new "Post format guidance" note below the table.

---

### Patch 13 — F4: CLEAR vs IMPLIED tiebreaker

**Gap identified (R8):** No tiebreaker for borderline cases between CLEAR (20) and IMPLIED (14).

**Resolution:** Tiebreaker added: if connecting HU's work to the post requires more than one sentence of setup in a comment, default to IMPLIED (14), not CLEAR (20).

**Location:** F4 score table, 14-point tier.

---

### Patch 14 — F4: CLEAR tier examples added

**Gap identified (R9):** "HU angle is obvious" in the CLEAR tier had no examples.

**Resolution:** Added definition and 2 positive + 2 negative examples. CLEAR (20) = HU angle requires no more than one sentence of setup. Positive: post about districts losing momentum after LETRS Year 1; post about principals struggling to observe literacy coaching. Negative: post celebrating a district milestone; post about general teacher burnout.

**Location:** F4 score table, 20-point tier.

---

### Patch 15 — F5: fresh posts with 0 comments no longer penalized

**Gap identified (R10):** The F5 PRIME tier (10 points) required `POST_COMMENTS_COUNT > 0`, which penalized very fresh posts (≤6 hours) that simply hadn't had time to accumulate comments.

**Resolution:** Split the PRIME condition:
- Posts ≤ 6 hours old: score 10 regardless of comment count (comment window is fully open).
- Posts 7–72 hours old with 0 comments: score 7 (timely but no discussion yet).
- Posts ≤ 72 hours with at least 1 comment: score 10 (original PRIME condition, still in force).

**Location:** F5 score table — PRIME and second-tier rows updated.

---

### Patch 16 — Threshold tiebreaker: round down within 2 points of a boundary

**Gap identified (R11):** A single ambiguous factor call at 44/45 or 63/64 could flip the action label. No tiebreaker existed.

**Resolution:** Added tiebreaker: if a post's total score falls within 2 points of a tier boundary (44–45 or 63–64), round down to the lower tier unless one factor score is clearly mis-scored and would change the tier if corrected. Do not resolve ambiguity by rounding up.

**Location:** Action Thresholds table — new "Threshold tiebreaker" note added below the table.

---

### Patches 17–21 (Session 3 — prompt fixes from premortem rounds)

---

### Patch 17 — Prompt: field fallback instructions

**Gap identified (P1):** No instructions for missing input fields. Blank AUTHOR_HEADLINE, missing POST_DATE, and null POST_COMMENTS_COUNT produced inconsistent scoring behavior.

**Resolution:** Added field fallback rules to Part 1:
- Blank/null AUTHOR_HEADLINE → F1 = 4, ICP_Unverified = Yes, note "Headline missing."
- Missing/null POST_DATE → Post_Age_Hours = null, F5 = 7 [Patch 45], note "POST_DATE missing."
- Null POST_COMMENTS_COUNT → treat as 0 for F5 purposes, note in F5_Reason.

**Location:** Part 1 — new "Field fallbacks" block.

---

### Patch 18 — Prompt: batch size cap

**Gap identified (P2):** Batch size was undefined. Large batches risk context window pressure degrading scoring quality for posts later in the batch.

**Resolution:** Added recommended max batch size of 10–15 posts per API call to Part 1.

**Location:** Part 1 — opening paragraph.

---

### Patch 19 — Prompt: auto-skip mid-scoring instruction

**Gap identified (P3):** No instruction for auto-skip conditions discovered after factor scoring had begun. Claude sometimes completed factor scoring anyway.

**Resolution:** Added explicit instruction in both Part 1 and the Auto-Skip Rules header: if an auto-skip condition is identified at any point during factor scoring, stop immediately, set all factor scores to 0, set all factor reason fields to null, and output Skip.

**Location:** Part 1 step 1; Auto-Skip Rules section header.

---

### Patch 20 — Prompt: JSON validation anchor

**Gap identified (P4):** No instruction to verify output completeness before returning. Omitted fields silently broke downstream parsers.

**Resolution:** Added instruction in Part 1 step 4 and Output Schema header: before outputting, verify every required schema field is present for each post object.

**Location:** Part 1 step 4; Output Schema header note.

---

### Patch 21 — Prompt: geography false negative via blank company field

**Gap identified (L6):** US-sounding headline + blank or "Self-employed" AUTHOR_CURRENT_COMPANY + no actual US work could pass ICP screening incorrectly.

**Resolution:** Added rule to Part 1: treat blank, null, or "Self-employed" AUTHOR_CURRENT_COMPANY (with no named org) as ICP_Unverified = Yes. Check post text for any mention of a specific US district or ISD — if found, note it in F1_Reason and score normally; if not found, default F1 to 4.

**Location:** Part 1 — five rules block; Output Schema ICP_Unverified field note updated.

---

### Patches 22–30 (Session 4 — fixes from Premortem Round 4)

---

### Patch 22 — F5: 7-point row lower bound added to close overlap with 10-point condition

**Gap identified (R12):** The 7-point row's second clause read `Post_Age_Hours ≤ 168 with some engagement`, which is a superset of the 10-point condition (`Post_Age_Hours ≤ 72 AND comments > 0`). A 50-hour post with comments qualified for both tiers simultaneously. No precedence rule existed.

**Resolution:** Restated the 7-point row's second clause as `Post_Age_Hours 73–168 with some engagement`, establishing an explicit lower bound that closes the overlap. The 10-point condition retains unambiguous precedence for posts ≤ 72 hours with comments.

**Location:** F5 score table — 7-point row, second clause.

---

### Patch 23 — Auto-skip: private school keyword exception for public district identifiers

**⚠️ SUPERSEDED BY [Patch 57], 2026-08-12 — the private-school auto-skip was removed entirely.** This entry is retained as the record of what the rule did and why it was narrowed; it no longer describes live behaviour. Private-school authors are now scored like any other author. See the "Private schools note [Patch 57]" under Factor 1.


**Gap identified (R13):** Keywords on the private school skip list ("Grace," "Heritage," "Providence," "Faith") appear in public school and district names (e.g., "Grace Elementary School, Springfield USD," "Heritage Ridge Middle School"). These fired false auto-skips on valid public-district leads.

**Resolution:** Added exception clause to the private school keyword rule: if the keyword appears alongside an explicit public district identifier (`USD`, `CSD`, `ISD`, `RESA`, `Public Schools`, `Community School District`) in the same company string, do not skip — score normally and note the exception in `F1_Reason`.

**Location:** Auto-Skip Rules table — Private school keyword match row.

---

### Patch 24 — F1: literacy classroom teacher defined as F1 = 0, not F1 = 4

**Gap identified (R14):** A teacher with "literacy" in their title (e.g., "3rd Grade Literacy Teacher") passed the classroom teacher auto-skip (literacy role present) but had no defined F1 landing — gap between auto-skip = no and F1 = 4 (reading specialist/literacy teacher). Claude could plausibly score either 0 or 4.

**Resolution:** Clarified F1 = 0 row to include literacy classroom teachers with explicit instructional role titles. Added note: only literacy coaches, reading specialists in non-classroom roles, and district/ISD-level staff score F1 = 4 or higher. This case will auto-skip = No but produce a low total (likely Skip or Monitor action).

**Location:** F1 score table — 0-point row; new "Literacy classroom teacher note" below the table.

---

### Patch 25 — F4: tier 6 vs. 0 tiebreaker and examples added

**Gap identified (R15):** F4 tiers 6 ("positive or celebratory, HU angle would feel forced") and 0 ("no problem discussed, comment would only make sense as generic praise") described the same post from different angles. No tiebreaker or examples existed. This was the most ambiguous boundary in the rubric.

**Resolution:** Added rule of thumb: score 6 if the post mentions a goal, challenge, or next step — even lightly. Score 0 if the post is purely retrospective with no forward angle. Added one example for each: LETRS completion with Year 2 coaching plans = 6 (forward angle present); "We did it! 100% staff trained" with no next steps = 0 (purely retrospective).

**Location:** F4 score table — 6-point and 0-point rows.

---

### Patch 26 — Threshold tiebreaker: scope limited to 44–45 and 63–64 boundaries only

**Gap identified (P6):** Patch 16 defined the tiebreaker for scores within 2 points of "a tier boundary" generally, but did not specify whether this applied to the Monitor/Skip boundary at 23–24. A score of 24 maps to Monitor; a score of 23 maps to Skip. Both are already within 1 point of the boundary, making the tiebreaker technically applicable but undefined in direction.

**Resolution:** Declared the tiebreaker applies only at the 44–45 and 63–64 boundaries, where the engagement consequence of a wrong call is meaningful. It explicitly does not apply at the Monitor/Skip boundary: 23 = Skip and 24 = Monitor with no rounding in either direction.

**Location:** Action Thresholds table — Threshold tiebreaker note.

---

### Patch 27 — F3: carousel guidance corrected (caption only, not slide content)

**Gap identified (P5):** Patch 12 instructed Claude to score carousels on slide content "if the slides are substantive." However, Apify's `text` field (mapped to `POST_TEXT`) captures only the caption — not individual slide text. Claude had no access to slide content, making the guidance unactionable and likely to produce confident-sounding F3 reasons citing content Claude never saw.

**Resolution:** Revised carousel guidance to: score on caption only. Slide text is not available in `POST_TEXT` from the current pipeline. Do not reference or infer slide content. Note "Carousel — scored on caption only (slide text not available in pipeline)" in F3_Reason. Previous guidance in Patch 12 is superseded.

**Location:** F3 — Post format guidance note.

---

### Patch 28 — Output schema: Org_Account mislabeling warning added

**Gap identified (L7):** `ORG_ACCOUNT` is set pre-prompt by a logo vs. headshot heuristic. Mislabeling (consultant using a logo; org account using a headshot) propagated silently into F1 scoring — the F1 cap at 14 for Org_Account = Yes was applied without any mechanism to detect or flag systematic pipeline errors in the heuristic.

**Resolution:** Added validation signal in the output schema field notes: if `ORG_ACCOUNT = Yes` but `AUTHOR_HEADLINE` reads like an individual's title, log a warning in `F1_Reason` ("Org_Account=Yes but headline suggests individual — verify before using F1 cap"). Score is not overridden; the discrepancy is surfaced for human review.

**Location:** Output Schema — Field notes, Org_Account entry.

---

### Patch 29 — Calibration anchors: removed from live scoring prompt, marked validation-only

**Gap identified (L8):** The calibration reference table included full author names with the instruction "if they appear in a batch, output must match exactly." A post from a named calibration author (e.g., Tangenia Jones) in a future live batch with different content would have been forced to match the June 2026 expected output rather than scored on actual content. This would corrupt live scoring after the first reuse of the prompt.

**Resolution:** Added warning header to the Calibration Reference section: anchors are for validation-only — not live batch inference. Removed the "must match exactly" instruction. Added explicit note: if a calibration author appears in a live batch with different content, score that content normally. Calibration anchor table should be excluded from the system prompt for live API calls.

**Location:** Calibration Reference section header.

---

### Patch 30 — ICP_Unverified: Engage action downgraded to Usually Engage when ICP unverified

**Gap identified (L9):** A post could score `Total = 70, ACTION = Engage, ICP_Unverified = Yes`. The flag existed in the schema but produced no workflow consequence — the action column in the Google Sheet would show `Engage` with no signal that ICP fit was unconfirmed. Users sorting by action label could invest comment time on posts where the author's district affiliation was never verified.

**Resolution:** Added rule to Part 1: if `ICP_Unverified = Yes` AND the total score maps to `Engage`, downgrade ACTION to `Usually Engage` and append "ICP_Unverified — downgraded from Engage" to F1_Reason. An unverified ICP fit cannot produce an Engage action regardless of total score.

**Location:** Part 1 — five rules block, new rule after Patch 21 rule.

---

### Patches 31–36 (Session 5 — fixes from Premortem Round 5)

---

### Patch 31 — Prompt: SCRAPE_TIME null fallback

**Gap identified (R16):** No fallback existed for a missing or null `SCRAPE_TIME`. Patch 17 handled `POST_DATE` missing but left `SCRAPE_TIME` unaddressed. A null `SCRAPE_TIME` makes `Post_Age_Hours` uncomputable, blocks the age-based auto-skip from running, and leaves `Engage_Before` undefined — a stale post could pass the age auto-skip and receive Monitor or Engage without any pipeline signal that the age check was skipped.

**Resolution:** Added fallback to Part 1 field fallbacks: if `SCRAPE_TIME` is null → set `Post_Age_Hours` = null, set `Engage_Before` = null, skip the age-based auto-skip (cannot evaluate), score F5 = 3, note "SCRAPE_TIME missing — age and Engage_Before cannot be computed" in F5_Reason. Updated the age auto-skip rule in the Auto-Skip Rules table to note that the check cannot run when `SCRAPE_TIME` is null. Updated Output Schema field notes for `Engage_Before` and `Post_Age_Hours` to allow null.

**Location:** Part 1 — Field fallbacks block; Auto-Skip Rules — age row; F5 score table — 3-point row; Output Schema — Engage_Before and Post_Age_Hours field notes.

---

### Patch 32 — F3: native document/PDF post format guidance added

**Gap identified (R17):** LinkedIn native document posts (PDFs or file attachments) expose only the caption in `POST_TEXT` — not the document content — creating the identical blind spot Patches 12/27 fixed for carousels. No guidance existed for this format. Without it, Claude could inflate F3 by assuming a linked document is substantive, producing confident-sounding F3 reasons ("the attached PDF clearly outlines…") for content Claude never saw.

**Resolution:** Added document post guidance to the F3 format note, parallel to the carousel guidance: score on caption only; document content is not available in `POST_TEXT` from the current pipeline; do not reference or infer document content; if the caption is thin, that is the correct basis for scoring; note "Document post — scored on caption only (document content not available in pipeline)" in F3_Reason.

**Location:** F3 — Post format guidance note, after carousel guidance.

---

### Patch 33 — F4: F4=6 tiebreaker tightened — generic aspiration phrases excluded

**Gap identified (R18):** Patch 25 added "score 6 if the post mentions a goal, challenge, or next step — even lightly." The "even lightly" qualifier was too permissive: boilerplate aspiration phrases appended to otherwise purely retrospective posts (e.g., "We're excited for what's next!" or "Can't wait to see what next year brings!") triggered F4=6 when the correct score was 0. These phrases carry no actionable signal and defeat the intent of the 0-point tier.

**Resolution:** Tightened the F4=6 tiebreaker: the goal, challenge, or next step must be specific or concrete — not a generic aspiration phrase. Added rule: generic phrases ("excited for what's next," "continued growth," "looking forward to the journey") do NOT qualify unless they connect to something identifiable in the post. Added negative example: a post ending "Can't wait to see what next year brings!" with no named initiative or challenge scores 0, not 6. Patch 25 examples retained; this patch adds a clarifying constraint on the "even lightly" qualifier.

**Location:** F4 score table — 6-point row.

---

### Patch 34 — Threshold tiebreaker: boundary scores (45, 64) explicitly excluded from tiebreaker zone

**Gap identified (R19):** Patches 16/26 stated the tiebreaker applies "within 2 points of a tier boundary (44–45 or 63–64)." A score of exactly 45 is the lower bound of the Usually Engage tier; a score of exactly 64 is the lower bound of the Engage tier. Both map unambiguously. The phrase "within 2 points of" did not explicitly exclude the boundary scores themselves — creating a risk that Claude rounds down a valid, unambiguous 45 to Monitor or a valid 64 to Usually Engage. The tiebreaker is intended for ambiguous variance around a boundary, not for scores that are definitively above it.

**Resolution:** Restated the tiebreaker zone explicitly as scores 43–44 (Monitor/Usually Engage) and 62–63 (Usually Engage/Engage). Scores of exactly 45 and 64 are the tier lower bounds and are NOT in the tiebreaker zone — apply the threshold table directly with no rounding. Added clarifying sentence to the tiebreaker note in the Action Thresholds section.

**Location:** Action Thresholds table — Threshold tiebreaker note.

---

### Patch 35 — F1: co-authored posts — primary author rule added

**Gap identified (R20):** LinkedIn co-authored posts can surface two `AUTHOR_NAME` entries in the input block. No rule specified which author's `AUTHOR_HEADLINE` and `AUTHOR_CURRENT_COMPANY` to use for F1 scoring. Claude could arbitrarily select one, attempt to average ICP tiers (undefined behavior), or silently use only the first without flagging the ambiguity — producing unreviewable output.

**Resolution:** Added rule to Part 1 (six rules block): for co-authored posts, score F1 using the primary author's AUTHOR_HEADLINE and AUTHOR_CURRENT_COMPANY (first author listed in the input block). If only one author's headline is available, use that author. If both authors have materially different ICP tiers, log both in F1_Reason and score the higher of the two. Always note "Co-authored post — F1 scored on primary author [name]" in F1_Reason.

**Location:** Part 1 — six rules block (new rule, after Patch 30 rule).

---

### Patch 36 — F1: Reading/Literacy Interventionist defined as F1 = 4 (unless classroom-assigned)

**Gap identified (R21):** "Reading Interventionist" and "Literacy Interventionist" had no explicit F1 tier. These roles describe pull-out, small-group, or school-wide instructional positions — not classroom teaching — but Claude inconsistently placed them at F1 = 0 (literacy classroom teacher rule) or F1 = 4 (reading specialist, instructional role), with no basis in the rubric to choose one or the other.

**Resolution:** Added explicit guidance to the F1 = 4 row: Reading/Literacy Interventionist qualifies for F1 = 4 unless the headline explicitly attaches a grade-level classroom assignment (e.g., "3rd Grade Reading Interventionist"), in which case the literacy classroom teacher rule applies and the post scores F1 = 0. Added a "Reading/Literacy Interventionist note" below the F1 table, parallel to the existing literacy classroom teacher note, requiring a role determination note in F1_Reason.

**Location:** F1 score table — 4-point row; new "Reading/Literacy Interventionist note" below the table.

---

### Patches 37–42 (Session 6 — fixes from Premortem Round 6)

---

### Patch 37 — Auto-skip: "School District" added to public district identifier exception list

**Gap identified (R22):** The private school keyword exception clause (Patch 23) listed six public district identifiers: `USD`, `CSD`, `ISD`, `RESA`, `Public Schools`, `Community School District`. Geographically named public districts whose names include a private-school keyword but end in "School District" (not "Community School District") produced false auto-skips. Examples: "Christian County School District" (keyword: "Christian"), "Faith Community School District" (keyword: "Faith"), "Heritage Township School District" (keyword: "Heritage"). None of these trigger the existing exception because "School District" alone was absent from the identifier list.

**Resolution:** Added `School District` to the exception identifier list in the private school keyword auto-skip rule. The exception now fires if the keyword appears alongside any of: `USD`, `CSD`, `ISD`, `RESA`, `Public Schools`, `Community School District`, or `School District`. Updated the illustrative example in the exception clause. Exception logic and scoring behavior are otherwise unchanged.

**Location:** Auto-Skip Rules table — Private school keyword match row.

---

### Patch 38 — F3: Native video posts — format guidance added

**Gap identified (R23):** LinkedIn native video posts likely expose only the caption in `POST_TEXT` — not video transcript or spoken content — creating the same blind spot Patches 12/27/32 fixed for carousels and documents. No guidance existed for video format. Without it, Claude could inflate F3 by assuming the video substantiates the caption ("the video clearly outlines the district's MTSS implementation journey…") for content Claude never saw. Unlike carousels, video posts carry no reliable format signal in the caption text, making the gap harder to self-detect.

**Resolution:** Added video post guidance to the F3 post format note, parallel to carousel and document guidance: score on caption only; video content and transcripts are not available in `POST_TEXT` from the current pipeline; do not reference or infer video content; if the caption is thin, that is the correct basis for scoring; note "Video post — scored on caption only (video content not available in pipeline)" in F3_Reason.

**Location:** F3 — Post format guidance note, after document post guidance.

---

### Patch 39 — F1: District-level instructional coach explicitly assigned to F1 = 4

**Gap identified (R24):** The F1 = 7 tier explicitly included "ISD-level instructional coach" with a definition (Patch 10): employed by or contracted directly to an ISD or RESA. A district-level instructional coach (employed by a single public K–12 district, not an ISD) had no explicit tier and was absent from the F1 = 4 row examples. Claude inconsistently scored district-level coaches at 4 (reading specialist / instructional role) or 7 (inferring ISD-level without verification), with no basis in the rubric for choosing.

**Resolution:** Added "district-level instructional coach" to the F1 = 4 row with a parenthetical: "employed by a single public K–12 district — not an ISD or RESA." Added a "District-level instructional coach note" below the F1 table: district-level coach = F1 = 4; ISD-level coach (Patch 10) = F1 = 7; note the distinction in F1_Reason. The F1 = 7 row and Patch 10 definition are unchanged.

**Location:** F1 score table — 4-point row; new "District-level instructional coach note" below the table.

---

### Patch 40 — F4: District job postings for literacy/reading roles — guidance added

**Gap identified (R25):** District job postings for literacy or coaching roles (e.g., "We're hiring a Literacy Coach!") pass all auto-skip rules (not a personal announcement; not unrelated industry) but had no F4 guidance. The F4 rubric's 0-point tier says "no problem discussed, a comment would only make sense as generic praise" — which technically fits a job posting. But the 6-point tier says "specific goal, concrete next step" — which also fits (filling a coaching vacancy is a named institutional forward action). Claude had equal rubric support for F4 = 0 and F4 = 6, producing inconsistent output on a post type that is a real HU relevance signal.

**Resolution:** Added explicit guidance to the F4 = 6 row: district job postings for literacy/reading roles score F4 = 6. Filling a coaching or literacy specialist vacancy is a named institutional forward action — the role gap is concrete even if no problem is explicitly stated. A generic hiring post with no implementation context (e.g., "Hiring: Teachers! Apply at…") scores F4 = 0. Note "Job posting — forward action scored, concrete role gap present; F4 = 6 per Patch 40" in F4_Reason.

**Location:** F4 score table — 6-point row.

---

### Patch 41 — Output: Total_Score arithmetic verification instruction added

**Gap identified (R26):** Part 1 Step 4 and the Output Schema instructed Claude to verify that every required schema field was present (Patch 20), but contained no instruction to verify that `Total_Score` equals the arithmetic sum of F1_Score + F2_Score + F3_Score + F4_Score + F5_Score. Arithmetic errors — miskeying a factor score in JSON, applying a factor penalty but forgetting to reduce the total, or rounding inconsistencies — would pass schema validation silently and corrupt downstream analytics and action-label mapping.

**Resolution:** Added arithmetic verification to Part 1 Step 4: before outputting each post object, verify `Total_Score` equals F1_Score + F2_Score + F3_Score + F4_Score + F5_Score; correct any discrepancy before outputting. Added a `Total_Score` field note to the Output Schema confirming this requirement.

**Location:** Part 1 — Step 4; Output Schema — field notes (new Total_Score entry).

---

### Patch 42 — Output: AUTHOR_NAME null fallback added

**Gap identified (R27):** `Author_Name` is a required field in the output schema. No field fallback existed for a null or missing `AUTHOR_NAME` in the input. A missing name would either cause the output object to omit the field (breaking downstream parsers, contradicting Patch 20) or produce an unpredictable value. Unlike `AUTHOR_HEADLINE` and `POST_DATE` (which have defined fallbacks in Patch 17), `AUTHOR_NAME` was unaddressed.

**Resolution:** Added fallback to Part 1 field fallbacks: if `AUTHOR_NAME` is null or missing → output `Author_Name` as `"Unknown"` in the JSON and note "AUTHOR_NAME missing from input" in `F1_Reason` (or `Auto_Skip_Reason` if auto-skipped). Added corresponding note to Output Schema field notes.

**Location:** Part 1 — Field fallbacks block; Output Schema — field notes (Author_Name entry).

---

### Patches 43–45 (Session 7 — Derek's direct review of 16-post test batch, comment-pipeline handoff)

---

### Patch 43 — F1: Test-prep / certification-exam prep vendor explicit tier

**Gap identified:** De'Shawn C. Washington's post (Massachusetts literacy legislation) scored 67 in the test batch. Derek flagged it as a bit high — the author runs a company that prepares teachers to pass certification/licensure exams, which is test-prep, not district-facing SoR/MTSS implementation work. The rubric had no explicit tier for this company type, so it was likely scored off the author's credentialed headline (Ed.D., education-adjacent framing) or the post's own strong topical match, rather than being capped by what the author's actual business does — the same blind spot Patch 36 and Patch 39 closed for interventionist and coach titles.

**Resolution:** Added "test-prep or certification-exam prep vendor" to the F1 = 4 tier, with a note clarifying this is a company-function distinction, not a credentials distinction: an author with real academic standing whose current business is exam prep still scores as a vendor for ICP purposes, regardless of how strongly the post's topic matches SoR/MTSS keywords. Factor 2 (topic relevance) and academic credentials in the headline should not pull Factor 1 higher for this author type.

**Location:** F1 score table — 4-point row; new "Test-prep / certification-exam prep vendor note" below the table.

---

### Patch 44 — F2: Practitioner-authority override for literacy-practices content

**Gap identified:** Dr. Lynne Kulich's post (Tier 1 fluency routines) scored 64 total — the same range as a non-educator, test-prep-adjacent author in the same batch. Derek said this should likely land in the 80s: she's a literacy author/consultant with real standing, and the only thing holding the score down was that her post covered "literacy practices" rather than "literacy implementation," which the ADJACENT (14) tier language treats as a meaningful gap. That distinction was built to catch generic teacher-facing or research content (Patch 11) — not to discount a credible practitioner's own subject-matter posts.

**Resolution:** Added a practitioner-authority override to Factor 2: when the author is a recognized literacy author, consultant, or practitioner-facing thought leader (F1 ≥ 7, or a published author with clear standing even where `AUTHOR_FOLLOWERS` is unverified), posts about literacy practices or classroom-level implementation detail score DIRECT (20) rather than ADJACENT (14). The relevant question is whether the content is generic/audience-mismatched versus a credible practitioner extending real expertise — not whether the post happens to use the word "implementation."

**Location:** F2 score table — new "Practitioner-authority override" note below the table.

---

### Patch 45 — F5: Point values rebalanced, engaged-post window tightened to 24h, 73–168h no-engagement gap closed

**Gap identified:** Derek reviewed Factor 5 directly against his own plain-language sense of the time windows ("within the last day" / "within the last week" / "within the last 3 weeks" / "more than 3 weeks") and found two problems. First, the point spread (10/7/3/0) compressed too hard between the middle tiers relative to how differently those posts should be prioritized. Second, the old 10-point tier's engaged-post clause allowed up to 72 hours — three days — which doesn't match "within the last day." Separately, restating the table surfaced a pre-existing hole: a post aged 73–168 hours with zero comments matched neither the old 7-point row (required either 7–72h-no-comments or 73–168h-with-engagement) nor any other row.

**Resolution:** Rebalanced point values to 10/8/7/0. Tightened the top tier's engagement clause from ≤72h to ≤24h. Restructured the 8-point tier so posts 25–168 hours old score 8 regardless of comment count — this both absorbs the 25–72h-with-engagement posts displaced by the tightened top tier and closes the 73–168h-no-engagement gap, since the row is no longer conditioned on engagement at that range. The 7-point tier (169–504h) and 0-point tier (>504h) are unchanged in range, only in point value. Net effect: Factor 5 now maps cleanly onto four non-overlapping, gap-free windows — last day / last week / last 3 weeks / older — matching Derek's plain-language review while preserving the original design intent that very fresh + already-engaged posts (≤24h) score highest.

**Location:** Factor 5 score table; Part 1 field fallbacks (POST_DATE missing, SCRAPE_TIME missing); Auto-Skip Rules table — age row.

---

### Patch 46 (Session 8 — Patch 43 + Patch 45 stacking review)

---

### Patch 46 — Threshold tiebreaker: content-maximal promotion at the 62–63 boundary

**Gap identified:** De'Shawn C. Washington's Massachusetts Right to Read post scored 67/`Engage` in the 16-post test batch. Derek's feedback: "a little high... nothing I'd complain about yet" — i.e., recalibrate the number, keep the tier. Patch 43 (test-prep vendor F1: 7→4, −3) and Patch 45 (F5 renumber, engaged-post window tightened to ≤24h: 10→8, −2) are each individually correct fixes from that same review session, but stacked they drop the post to 62 — inside the Patch 16 tiebreaker zone, where the round-down rule pushes it to `Usually Engage`. The rubric had no way to distinguish a 62 built from maxed-out content factors (F2=20, F3=10, F4=20 — no ambiguous variance anywhere) from a 62 built from soft borderline calls, which is the case the round-down was designed for (Patch 16's stated purpose: "ambiguous variance around a boundary"). A content-maximal 62's entire shortfall sits in F1 and F5 — structural author/recency caps, not judgment calls — so rounding down penalizes the post twice for facts already priced into those factors.

**Resolution:** Added a content-maximal exception to the threshold tiebreaker, scoped to the 62–63 zone only: if F2 = 20 AND F3 = 10 AND F4 = 20, round up to `Engage` and append "Content-maximal — rounded up per Patch 46" to F4_Reason. The 43–44 zone is unchanged — the Monitor/Usually Engage boundary carries a lower engagement consequence and no equivalent gap was observed there. Order of operations is explicit: Patch 46 promotion applies first, then the Patch 30 ICP_Unverified downgrade — a promoted post with `ICP_Unverified = Yes` still lands at `Usually Engage` with the standard note. Patches 43 and 45 are untouched; no factor scores change anywhere; only the total→ACTION mapping is affected.

**Rejected alternatives:** (a) Lowering the Engage threshold to 62 — moves a global boundary and flips every future 62–63 regardless of score composition. (b) An F5 carve-out for active-legislation/news-moment posts — requires the scorer to infer news significance from post text, reintroducing exactly the kind of soft judgment prior patches removed.

**Verified blast radius (87-post rescore, 2026-07-08):** Rule fires on 4 of 87 posts; visible tier changes on 2. De'Shawn Washington 62 → `Engage` (intended fix; ICP verified). Barbara Davidson (READ Act, 62, F1=4, ICP verified) → `Engage` — the one true side effect; structurally indistinguishable from the De'Shawn case (perfect content, verified low-tier author, federal/state literacy-policy analysis), so this promotion is the principle the patch encodes. **Flag for Derek: if the Davidson post does not deserve `Engage`, this patch should be reverted — the De'Shawn intuition would then be about that specific moment, not a generalizable rule, and can't be captured without reopening F1.** Stephany Anderson (62) and Kim Williams (62) are promoted then immediately downgraded by Patch 30 (ICP_Unverified) — displayed tier unchanged today, but both will flip to `Engage` automatically if the Patch 30 rule is ever relaxed; noted here so that isn't a surprise in the pending F1/Patch 30 review. Dr. Lynne Kulich's phoneme–grapheme post (62, F3=7) is correctly excluded — its total includes a genuine borderline content call. All other 82 posts tier-identical.

**Location:** Action Thresholds table — Threshold tiebreaker note (new Patch 46 clause after the Patch 34 clause).

---

### Patch 47 — Auto-skip: private-school keyword false positive on educator-facing PD providers

**⚠️ SUPERSEDED BY [Patch 57], 2026-08-12 — the private-school auto-skip was removed entirely.** This entry is retained as the record of what the rule did and why it was narrowed; it no longer describes live behaviour. Private-school authors are now scored like any other author. See the "Private schools note [Patch 57]" under Factor 1.


**Gap identified:** Tammy Spencer's two posts auto-skip under v7 because `AUTHOR_CURRENT_COMPANY` contains "The Code Academy" — the keyword "Academy" fires and neither Patch 23/37 exception identifier is present. But The Code Academy is a nonprofit teacher-training/PD provider, not a K–12 private school. The keyword rule uses "Academy" as a proxy for "private school serving students," and the proxy misfires on this org type. A string-identifier exception (the Patch 23/37 pattern) cannot fix this case: her company string contains no PD-related tokens, only "Nonprofit501(c)(3)" — and "nonprofit" is a disqualifying identifier choice because most genuine private schools are also nonprofits, so it would un-skip exactly the orgs the rule exists to catch.

**Resolution:** Added a second exception to the private-school keyword rule, following the Patch 21 precedent of checking post/headline text rather than extending the identifier list: when a keyword fires, check `AUTHOR_HEADLINE` and `POST_TEXT` for explicit evidence the org markets training, PD, certification, or coaching services to educators/therapists/specialists (educator-facing) rather than enrollment, tuition, or tutoring to students/families (student-facing). Educator-facing evidence → do not auto-skip; score normally with `ICP_Unverified = Yes` (function inferred, not verified) and F1 at the vendor tier (4), noting the exception in F1_Reason. The check is **per post, not per author** — the auto-skip table is already evaluated per post, and the same author can post both PD promotions and enrollment ads. Ambiguous or absent evidence → auto-skip stands (default to skip; do not infer a function the text does not state). No keyword was removed from the list; the base rule and Patch 23/37 exception are unchanged.

**Rejected alternative:** Adding "Nonprofit" / "501(c)(3)" to the exception identifier list — mechanically simpler but wrong in principle: private schools are routinely 501(c)(3) nonprofits, so this trades one false positive for a class of false negatives on the rule's core target.

**Verified blast radius (87-post rescore, 2026-07-08):** Auto-skip status changes on exactly 1 of 87 posts. Tammy Spencer's PD promo (Write Idea / Take Flight / Rite Flight trainings, explicitly addressed "Whether you're an educator, dyslexia therapist, interventionist, specialist, or parent") → exception fires, post is scored: F1=4, F2=14, F3=3, F4=0, F5=8 → Total 29, ACTION = `Monitor`. Tammy Spencer's Microschool post ("Hey Houston Families! Applications are now being accepted… #HoustonPrivateSchool") → student/family-facing enrollment ad; the exception correctly does NOT fire and the auto-skip stands — this post genuinely advertises a private school. Per-post divergence for the same author is the intended behavior. All other keyword-bearing authors verified unchanged: Ashraf Islam (Madina Academy — classroom teacher, no educator-facing marketing, auto-skip stands), Esther Ekemezie (BlossoMe Academy) and Kekereowo Omowunmi (Desire Montessori) and Nicolle Dupree (Lutheran Education) — all remain auto-skipped on the independent non-US geography rule regardless of the keyword outcome. No post was newly skipped; the patch only narrows the auto-skip, never extends it.

**Location:** Auto-Skip Rules table — Private school keyword match row (new second exception after the Patch 23/37 exception).

---

### Patch 48 — F1: Charter schools treated as public K–12 districts

**Gap identified:** Row 132 in the 2026-07-13 batch (Sara Fischer, "Director of Literacy at Zeta Charter Schools") scored F1 = 20 under the 20-point tier's "public K–12 district" language, but charter networks aren't literally districts, and the rubric had no explicit rule addressing them. The 20-point score was defensible by analogy but rested on an unstated assumption rather than a rule, flagged as a rule gap during the 2026-07-15 scoring audit.

**Resolution:** Derek confirmed charter schools should be treated the same as districts throughout the rubric. Added explicit language to the F1 20-point tier and a new Charter school note clarifying that public charter schools/networks qualify at the same tier as the equivalent district role, for F1 scoring, the private-school keyword auto-skip, and any other district-referencing rule. No blast-radius rescore needed — this codifies existing practice (Row 132 already scored this way) rather than changing any prior score.

**Location:** F1 score table, 20-point tier; new "Charter school note" below the F1 notes section.

---

### Patch 49 — F1: Regional education service agencies (ESD, IU) named explicitly in the existing 14-point ISD/RESA tier

**Gap identified:** Surfaced while scoping the Tier 3 (known-relationships) scrape lane — Derek's target list includes leadership roles at Char-Em ISD and COP ESD (Michigan) and IU08 (Pennsylvania). The 14-point tier already covers "ISD/RESA leader" by name, so Char-Em ISD is unambiguous. But COP ESD and IU08 use different state-specific terms — Educational Service District (ESD) and Intermediate Unit (IU) — for the same regional-agency function (PD/curriculum/compliance support to multiple member districts, no direct student enrollment). Neither term appears in the tier's text, so a scorer reading it literally could leave these roles unclassified — the same naming-gap shape Patch 48 closed for charter schools. Important distinction from Patch 48: the correct destination here is the tier that already exists for this entity type (14), not the district/charter tier (20) — ISD/RESA leaders were never meant to score at 20, and this patch does not change that.

**Resolution:** Added "ESD leader, IU leader" to the 14-point tier's text, and added a new Regional education service agency note listing the state-specific names this tier covers (ISD, RESA, ESD, IU, BOCES, ESC) with the shared functional test (serves multiple districts, does not directly enroll students) so the tier doesn't depend on the scorer recognizing every state's terminology. Explicitly noted in the new text: these roles score F1 = 14, not 20 — the tier assignment itself is unchanged, only its naming coverage is widened. The same naming gap existed one tier down: the 7-point tier's "ISD-level instructional coach" language, and the Patch 39 note distinguishing it from the district-level (4-point) coach tier, also said "ISD or RESA" only. Both updated to "ISD, RESA, ESD, or IU" so a COP ESD or IU08 instructional coach isn't caught by the same gap this patch was meant to close at the leader level. No point values changed anywhere.

**Scope confirmed:** BOCES (NY) and ESC (Ohio) were added to the note's list on the same functional-equivalence logic as ESD/IU. Derek confirmed this is correct — entity-type coverage in the rubric is nationwide (any US state), separate from Tier 2/Tier 3's sourcing bias toward North Carolina and surrounding states. The regional-bias logic governs where the pipeline searches for posts; it does not limit which entity types score correctly once a post is found. If a BOCES or ESC employee's post surfaces via Tier 1/Tier 2 topic queries (not just the targeted Tier 3 lane), it should score F1 = 14 (leader) or F1 = 7 (instructional coach) like any other regional service agency role.

**No rescore needed** — this codifies naming coverage for existing tiers rather than changing any prior score. No live-sheet rows are known to be affected; the Tier 3 lane that surfaced this gap hasn't been built yet.

**Location:** F1 score table, 14-point, 7-point, and 4-point tiers; new "Regional education service agency note" below the F1 notes section (after the Charter school note); District-level instructional coach note (Patch 39) updated for consistency; Part 1 field-fallback rule (Patch 21, blank/self-employed company text check) updated for consistency.

---

### Patch 50 — Output: Engage_Before window widened from 48 hours to 21 calendar days

**Gap identified:** Derek confirmed a universal 3-week window for both scraping and comment eligibility, replacing the prior 2-day `Engage_Before` deadline (Patch 31: `SCRAPE_TIME + 48 hours`). The 48-hour window was tight enough that posts routinely aged out of comment eligibility (`generation.py`'s FM-1 staleness filter) well before the pipeline could reach them, especially on any day the daily cycle ran late or a regen cycle was needed. This is a scoring-gap-adjacent field-semantics gap, not a factor-scoring gap: no F1–F5 score or ACTION is affected, only how long a post stays eligible for a comment once scored.

**Resolution:** `Engage_Before` is now `POST_DATE + 21 calendar days` instead of `SCRAPE_TIME + 48 hours`. The anchor also changes from `SCRAPE_TIME` to `POST_DATE` — this keeps `Engage_Before` aligned with the existing "Post older than 3 weeks" auto-skip threshold (504 hours from `POST_DATE`, Patch 45), so a post that clears the age auto-skip is never handed an `Engage_Before` deadline that has already passed. Set to `null` if `POST_DATE` is missing (previously nulled on missing `SCRAPE_TIME`), consistent with the new `POST_DATE` anchor. No factor scores or ACTION thresholds changed.

**Set 2026-07-19 per Derek:** 3-week universal window for scraping and response eligibility, may tighten to 2 weeks later as this becomes a recurring automation.

**Rejected alternatives:** Keeping `SCRAPE_TIME` as the anchor and just widening to 21 hours-based days — rejected because it would let `Engage_Before` outlive the 504-hour age auto-skip on posts scraped well after `POST_DATE` (a scrape-lag edge case), reintroducing a gap of the same shape Patch 31 was written to close.

**Verified blast radius:** No rescore needed — no `Total_Score` or `ACTION` changes anywhere. Forward-only: only newly scored rows get the wider window; existing `Scored Posts` rows keep whatever `Engage_Before` they were already written with. Widens comment eligibility (more previously-expiring rows now stay inside the FM-1 staleness filter); does not narrow it.

**Location:** Output Schema — `Engage_Before` field note; Part 1 field fallback (`SCRAPE_TIME` missing row, cross-referenced for consistency — fallback behavior on missing `SCRAPE_TIME` unchanged, only the primary calculation's anchor changed).

### Patch 51 — Auto-skip: hiring/recruiting posts (supersedes Patch 40)

**Gap identified:** Scored Posts row 347 (2026-07-21 scrape) — a principal's job posting ("We're Hiring: 5th Grade Reading Teacher…") scored 45, the exact `Usually Engage` floor, was commented on (Queue_ID 71) and verifier-approved, caught only by Derek's review: "Horrible post to comment on. Why would a district job posting get a comment? that should score really low." Chain: F1 = 20 (max-tier author) + F5 = 10 (fresh) + F4 = 6 (granted BY Patch 40) = 36 structural points before any content reading; an F3 misscore (3 vs the F3 rubric's explicit "hiring post" 0-tier example) supplied the rest. Patch 40 made hiring posts scoreable as a "relevance signal" without distinguishing relevance from comment-worthiness — any top-tier author's literacy job posting starts 9 points from a comment.

**Resolution:** Hiring/recruiting posts auto-skip entirely (Score 0, ACTION = Skip) before factor scoring, with the proxy stated and a default-closed primary-purpose exception for substantive posts that merely mention hiring. Patch 40's F4 = 6 clause is REMOVED from the tier text (one rule, one place); its log entry stands as history. The F3 0-tier "hiring post" example stays — still correct for the exception path.

**Rejected alternatives:** Capping hiring posts at `Monitor` while keeping Patch 40's F4 = 6 (preserves the vacancy-as-relevance signal in the funnel) — rejected per Derek's explicit direction that these posts should not be engagement candidates at all; recorded here so it is not relitigated.

**Verified blast radius:** Class 3, forward-plus-sweep. Future scrapes: hiring posts auto-skip. Existing rows: a marker census over Post_Text at deploy; still-eligible hiring rows manually backfilled to Skip/Auto_Skip_Triggered=Yes (TRIAGE-logged); row 347 itself terminated via the Queue_ID 71 decision flip (Reject, re-synced by the normal Stage 5 machinery). The Queue_ID 71 override is deliberately NOT added to the verifier calibration set: it is a post-SELECTION error, and the verifier's Approve was correct on comment quality.

**Location:** Auto-Skip Rules (new row); Factor 4 six-point tier (Patch 40 clause superseded); this log entry.

**Deployed:** Code and rubric doc updated together in this commit (`src/scoring.py` `compute_times()`, `src/apify_client.py` `BASE_INPUT["postedLimit"]`) — NOT yet live-verified. Confirm on the next scheduled scrape/scoring run that written `Engage_Before` values reflect `POST_DATE + 21 days`.

---

### Patch 52 — Input: AUTHOR_LOCATION reaches the scoring model, governs Patch 8's geography clause

**Gap identified:** Patch 8's non-US auto-skip has always inferred an author's geography from `AUTHOR_NAME`, `AUTHOR_CURRENT_COMPANY`, or `POST_TEXT` — there was never a dedicated geography field. Patch 47's own blast-radius report recorded three rows auto-skipped this way on name-based inference alone (Esther Ekemezie, Kekereowo Omowunmi, Nicolle Dupree). Meanwhile `author.location.parsed.countryCode` has been scraped and written to Scored Posts column G the whole time and withheld from the scoring model. Measured 2026-08-04 over 383 scraped authors: 31% non-US (US 264, GB 28, IN 19, AU 13, NG 11, EG 4, CA 3, JM 3), and `AUTHOR_LOCATION` populates on 100% of rows — a reliable signal that was sitting in the sheet, unused, while the model inferred the same fact less reliably from a name or a company string.

**Resolution:** `AUTHOR_LOCATION` is added to the 15-key scoring input contract and Patch 8's geography clause now reads it directly when populated, falling back to inference only when it is blank. See the "AUTHOR_LOCATION note [Patch 52]" under Auto-Skip Rules for the full rule text.

**Rejected alternatives:** Letting `AUTHOR_LOCATION` auto-pass Patch 8 outright when it reads "US" — rejected because Patch 8 is a two-part test and geography was never the part doing the real work; the post-content clause (US district/mandate/implementation engagement) still has to fire independently, so folding it into a single-field pass would silently loosen the auto-skip.

**Verified blast radius:** Run `30925024338` sent the full 15-key contract against the free production baseline and returned eligible 11 → 7 (delta −4). The noise floor was then measured by run `30925956606`: sd ≈ 2.25 on a 60-row sample, so −4 is 1.78σ — inside the noise. But that run sent `AUTHOR_LOCATION` (and the other two new fields) as raw context with NO governing rubric rule — the rubric still declared only 12 keys and said nothing about how to read the field. So that measurement covers the PLUMBING ONLY: whether adding the field as raw context moves scores at all, even unguided. The JUDGMENT this patch adds — the actual rule telling the model what `AUTHOR_LOCATION` means for Patch 8 — has never been measured; this rubric text is the first time that rule exists anywhere.

**Location:** Input format block (Part 1); new "AUTHOR_LOCATION note [Patch 52]" below the Auto-Skip Rules table; this log entry.

**Deployed:** Documentation + code, **rescore-verified 2026-08-05** by runs `30953764373` and `30965420168` (60 posts each, `non_us` deliberately oversampled to 20 rows because the failure mode this patch could have — the geography auto-skip over-firing once the model is handed an exact country code on a 31%-non-US population — would show up there and nowhere else). Geography auto-skips went **20 → 28**, and every added one names a real non-US country code with no US district scope (NA, PA, QA, NZ, JM, GB, AU, GR among them). **No US-based author was caught in either run.** That is the rule working on better evidence, which is what it was for. Not yet live-verified against a production cycle.

---

### Patch 53 — Input: AUTHOR_DATA_GAPS reaches the scoring model, descriptive only

**Gap identified:** A blank `AUTHOR_CURRENT_COMPANY` field cannot be distinguished from a broken parser — exactly the failure shape that let `AUTHOR_CURRENT_COMPANY` read blank on 100% of production rows for weeks while every test stayed green (see `src/author_profile.py`'s module docstring). `author_profile.build()` already computes a named-absence vocabulary (`GAP_NO_COMPANY`, `GAP_SELF_EMPLOYED`, `GAP_NO_HEADLINE`, `GAP_NO_COUNTRY`, `GAP_CONCURRENT_ROLES`) as part of `AuthorProfile`, but `AUTHOR_DATA_GAPS` never reached the scoring prompt — the model has been reasoning about incomplete profiles without being told which fields were incomplete or why.

**Resolution:** `AUTHOR_DATA_GAPS` is added to the 15-key scoring input contract, declaring the fixed five-string vocabulary verbatim and stating it is descriptive only — never itself a scoring reason, only evidence for the existing Patch 21 `ICP_Unverified` rule. See the "AUTHOR_DATA_GAPS note [Patch 53]" under Factor 1.

**Rejected alternatives:** None — this patch adds no new judgment, only visibility into an existing rule's evidence. There was nothing to relitigate.

**Verified blast radius:** Same plumbing-only measurement as Patch 52 (run `30925024338` / `30925956606`, −4 eligible, 1.78σ, inside noise, unguided at the time it was sent). Because this field is purely descriptive and cites an existing rule (Patch 21) rather than adding new judgment, its blast radius is lighter than Patch 52's or Patch 54's — but it is still new prompt text, and new prompt text can theoretically shift how the model reads Patch 21 even when nothing about Patch 21 itself changed. That has not been measured either.

**Location:** Input format block (Part 1); new "AUTHOR_DATA_GAPS note [Patch 53]" below the Factor 1 notes section; this log entry.

**Deployed:** Documentation + code, **rescore-verified 2026-08-05** by runs `30953764373` and `30965420168` alongside Patches 52 and 54. No row in either run was skipped or scored on a data gap: the field behaved as declared — descriptive, cited as evidence, never a verdict. Note this is the weakest of the three verifications, and deliberately so: `AUTHOR_DATA_GAPS` adds no judgment, so there was no specific failure mode to oversample against. Not yet live-verified against a production cycle.

---

### Patch 54 — Scoring: concurrent-employer / ICP_Unverified conflict

**Gap identified:** F1 has always scored on a single, silently-chosen primary company (`experience[0]`), but 46% of scraped authors have at least one other CURRENT employer on their profile, and roughly 11 authors in the measured dataset are simultaneously district-affiliated and vendor-affiliated — a working reality Factor 1's single-tier design has no way to represent or flag.

**Resolution:** Score F1 on the primary company only (unchanged). When a concurrent company sits in a different F1 tier than the primary, set `ICP_Unverified = Yes` and name both organizations and both tiers in `F1_Reason` — decided by Brent, not proposed. Exception defaults to FLAG (not skip) on ambiguous same-employer-or-not calls, because under-flagging is the costly direction (a vendor scored as a district with nothing downstream to catch it) and over-flagging costs nothing (Patch 30 already routes `ICP_Unverified` to `Usually Engage`, which still generates a comment). An evident same-employer restatement — measured at 12 of 176 concurrent-entry rows — is explicitly NOT a conflict. See the "Concurrent-employer ICP conflict [Patch 54]" note under Factor 1.

**Rejected alternatives:** Resolving org identity in code via fuzzy name-matching — rejected because code cannot adjudicate whether two company strings name the same organization; "The Reading League New Mexico" vs. "The Reading League" is plausibly a state chapter and a national body, i.e. genuinely distinct, and a fuzzy match would collapse them. That judgment call belongs to the model, which can read the actual names in context; the rubric does not try to automate it.

**Verified blast radius — class 3, and the first draft of this rule was MEASURED WRONG. Read this before touching the rule text.**

The plumbing was measured first (runs `30925024338` / `30925956606`, −4 eligible, 1.78σ, inside noise), but that run sent `AUTHOR_CONCURRENT_COMPANIES` as raw context with no governing rule. Run `30953764373` then scored 60 posts against this rubric with the rule in force — oversampled onto `concurrent_roles` (16 rows) and `non_us` (20) precisely because those carry the judgment the earlier run could not see.

**It found a regression the earlier measurement could not have caught: SEVEN of 60 rows came back `ACTION = Skip` with a scoring `Total_Score` of 24 or more and no `Auto_Skip_Reason` — 62, 53, 46, 41, 34, 28 and 27. No rule in this document permits that state.** The production baseline returned **zero** such rows on the same 60 posts. Every one of the seven cited a concurrent employer in its factor reasons: told to *flag* a tier conflict, the model was *killing* the post. The clearest case is an Assistant Superintendent at a US public district, F1 = 20, Total 46, skipped for holding a second role.

**Two fixes, because prose is what failed:**

1. **Rule text** — the note now states that a conflict NEVER changes `ACTION` and is NEVER a reason to skip; it sets `ICP_Unverified` and writes `F1_Reason`, and that is its entire effect.
2. **Code** — `src/scoring.py:_verify_scores` now enforces the invariant directly: `Skip` with `Total_Score` ≥ 24 and no `Auto_Skip_Reason` is corrected to the tier the threshold table plainly gives, and the correction is noted in `F1_Reason`. It is deliberately narrow — it fires only on `Skip`, never on any other `ACTION`/`Total` disagreement, because the 43–44 / 62–63 tiebreaker rounding down and Patch 46's content-maximal promotion are both legitimate and are not distinguishable from inside the orchestrator. It also runs *before* the Patch 30 downgrade, so a corrected row that lands on `Engage` with `ICP_Unverified = Yes` still becomes `Usually Engage`.

**The eligible delta from run `30953764373` (13 → 11) must NOT be quoted as an effect size** — part of it is this defect, and the run predates both fixes.

**Confirming run `30965420168`, same 60-row sample and same stratum weighting, against the corrected rule and the code guard: ZERO invalid Skips, down from seven.** The `concurrent_roles` stratum now holds its tiers — 7 `Usually Engage` preserved, 6 `Monitor`, 2 `Skip`, and one `Usually Engage` → `Monitor` that is the 62–63 tiebreaker rounding down, not a conflict kill. Eligible moved 13 → 11 (−2), which at the measured noise floor of sd ≈ 2.25 is **0.89σ and inside it**; all four losses were inspected individually and none is a rule violation (a birthday post caught by the pre-existing personal-announcement rule; the 62–63 tiebreaker; a Jamaica Ministry of Education author correctly caught by Patch 8 reading `AUTHOR_LOCATION = JM`, i.e. Patch 52 doing its job; and one row whose factor scores fell to 31). Two rows gained eligibility. **Still do not quote −2 as an effect size** — it is inside the noise, and this sample is deliberately not representative.

**Location:** New "Concurrent-employer ICP conflict [Patch 54]" note below the Factor 1 notes section (immediately after the Patch 53 note), including the never-changes-ACTION paragraph; Input format block (Part 1, `AUTHOR_CONCURRENT_COMPANIES`); `src/scoring.py:_verify_scores` and `MIN_NON_SKIP_TOTAL`/`_plain_tier`; this log entry.

**Deployed:** Documentation + code, **rescore-verified 2026-08-05** by run `30965420168` (60 posts, oversampled onto `concurrent_roles` and `non_us`): zero invalid Skips, concurrent-role tiers preserved, eligible delta inside the noise floor. The rule as first written was measured and FAILED — that history is above and is the reason this entry carries two runs instead of one. Not yet live-verified against a production cycle; the first daily cycle after merge is what confirms it in place.

---


### Patch 55 — F1: "coordinator" at a regional service agency is a leadership title

**Gap identified:** Run `31410796896` (33 posts scored 2026-08-10, roster sample of regional education service agency employees) returned two rows carrying the **byte-identical** `AUTHOR_HEADLINE` `"Regional Coordinator, Region 4 ESC"` scored at **F1 = 7** and **F1 = 14**, with explicitly contradictory `F1_Reason` text — *"Coordinator role scored at the instructional/coach tier (7), not the 14 leader tier"* versus *"a leadership/coordinator role at a regional education service agency (ESC), scored at the ISD/RESA/ESD/ESC tier F1 = 14 per Patch 49."* Same string, same employer, two outputs. Across the run three of six coordinator-titled authors drew 7 and three drew 14, and the visible split was by the OBJECT of the coordination: instructional programmes (MTSS-B, "RISE Elementary and Middle Math") drew 7 while non-instructional domains (School Health) and titles carrying extra leadership signal drew 14. Patch 49 already names "director, **coordinator**, or equivalent" in the 14 tier, so the rule was not missing — but the 7-point tier's "ISD-level instructional coach" pulls the other way for a coordinator *of instruction*, and Patch 49's "same leadership-level bar as ISD/RESA leader" qualifier reads as an invitation to re-decide seniority per post. "Coordinator" is the modal title in ICP 02.1 (RESA/ISD/ESA Leaders), so this seam is not an edge case in that population; it is the common case. **Material, not cosmetic:** the best post the sample produced scored **50 at F1 = 14**; at F1 = 7 it is **43**, which falls in the Patch 16 tiebreaker zone and rounds DOWN to `Monitor`. The ambiguity is the difference between engaging and not engaging.

**Resolution:** A coordinator-level title at a regional education service agency (ISD, RESA, ESD, IU, BOCES, ESC, or an unlisted agency meeting Patch 49's functional test) scores **F1 = 14 by default**, including when the title names an instructional programme — the object of the coordination is the programme, not the classroom. It drops to **7 only on explicit evidence that the role is instructional DELIVERY**: the headline or company names a coaching role ("Instructional Coach", "Literacy Coach", "Reading Coach"), or states that the person coaches or trains teachers directly. **The exception defaults closed** — if the evidence is ambiguous or absent, it does not fire and 14 stands. Patch 49's "same leadership-level bar" phrase is clarified to set the bar for the ROLE TYPE rather than to license a per-post seniority judgment. **Proxy stated:** the title string stands in for organisational level. It knowingly misses in both directions — a "Coordinator" who in practice only coaches, and a "Coach" title used for a genuinely system-level role. Which branch fired is noted in `F1_Reason`.

**Rejected alternatives:** (1) *Score all agency coordinators at 7.* Contradicts Patch 49's stated tier design, which put coordinators at 14 deliberately, and would demote the single best post this population produced from `Usually Engage` to `Monitor` — fixing an inconsistency by standardising on the wrong answer. (2) *Add "Regional Coordinator" as a literal string to the 14 tier.* A phrase list approximating a construction, which is the exact pattern P34/P43 exist to replace. Agency job titles vary by state and agency (Coordinator, Specialist, Consultant, Program Manager), so a literal list needs endless extension — the same failure mode Patch 49 itself fixed for agency NAMES, reintroduced one level down. (3) *Route it through `ICP_Unverified`.* That flag means "a human should confirm which hat this author was wearing"; it is about verification, not tier. Using it here would mask a determinate answer behind a review flag and, via Patch 30, silently downgrade `Engage` to `Usually Engage` for a population the rubric can actually classify.

**Verified blast radius:** **Class 3 — can change prior scores.** Rescore run against the same 33-row sample scored under `v7_patched54`, giving a paired before/after on identical input. Result recorded below.

**Location:** F1 = 14 tier row; F1 = 7 tier row; Regional education service agency note (Patch 49); this log entry; header version line (Patches 1–54 → 1–55); filename `v7_patched54` → `v7_patched55`; `SCORING_RUBRIC_VERSION` in `src/core.py`.

**Verified blast radius — CONTROLLED, and the patch is clean on its target.** Three runs of the same 33 rows: baseline `31410796896` (v7_patched54), **control `31433376388` (v7_patched54, unchanged — the noise floor)**, and patched `31432317291` (v7_patched55).

| Comparison | F1 moved | Total moved | **Eligibility flips** |
|---|---|---|---|
| baseline vs **control** (same rubric) | 7 | 15 | **0** |
| baseline vs **patched** | 9 | 18 | **3** |

**The control is why this is interpretable.** Re-scoring identical input under the identical rubric moves F1 on 7 of 33 rows and the total on 15 — so raw factor churn is a property of the scorer, not of any patch, and the patched run's 9/18 is inside that. **But the noise did not flip a single ACTION tier**, while the patch flipped three. `ACTION` is markedly more stable than the factor scores underneath it, which is what makes a tier-level claim survivable here and a factor-level one not.

**On target, and now properly controlled:**

| Row | baseline | **control** | patched |
|---|---|---|---|
| Natalie Pruitt — `Regional Coordinator, Region 4 ESC` | 7 | **7** | **14** |
| Catherine Landry — `Regional Coordinator - MTSS-B` | 7 | **7** | **14** |
| Erica Gil — `Regional Coordinator – RISE Elementary and Middle Math` | 7 | **7** | **14** |

**All three reproduced F1 = 7 across two independent unpatched runs and moved to 14 only under the patch.** The control reproduces the defect; the patch removes it.

**Stronger still — the patch collapsed the variance.** Across the six genuine regional-agency coordinator rows, the two unpatched runs scored `{7, 14, 7, 7, 14, 14}` and `{7, 14, 7, 7, 4, 4}` — scattered across three tiers, with two rows the control dropped to 4. **Under the patch all six scored 14.** Uniform against scattered is the result this patch was written to produce.

Two eligibility gains are directly attributable: Natalie Pruitt 44 → **51** and Catherine Landry's MTSS-B post 38 → **45**, both `Monitor` → `Usually Engage`. Erica Gil rose 30 → 37 and correctly stayed `Monitor` — the F1 fix did not rescue a post that is a job announcement with nothing to engage.

**One flip is NOT explained by this patch and is recorded rather than explained away:** Jenelle Williams 49 → 35, `Usually Engage` → `Monitor`, on a row scored F1 = 4 that no coordinator rule can touch. Most likely noise landing near a boundary, but the control's 0 flips means noise flipping a tier was not observed independently, so this stays an open single observation. Net eligible: baseline 5, control 5, patched 6.

**Residual, stated because the control is n=1.** One control run bounds the noise floor loosely; the repo's own precedent for a stable claim is the K=25 verifier sweep. The coordinator finding does not depend on that — it is mechanistically specific and reproduced across two unpatched runs — but any *aggregate* claim from these numbers should not be quoted without K-fold runs.

**Deployed:** Documentation and code landed 2026-08-11. Control run completed the same day and the patch is verified on its target; **cleared to merge**. The Comment Rubric Cheat Sheet / Dashboard version lines on the spreadsheet remain a human handoff — this session cannot write the sheet.

---

### Patch 56 — Geography: Canada, the UK, and Australia join the US as in-scope

**Gap identified:** This is **not a defect fix and there is no triggering case** — it is a deliberate scope decision by Brent, 2026-08-12, asked and confirmed as a *full pass* on the geography half of Patch 8's two-part test. Recorded that way on purpose, because the house rule is that speculative rules without a triggering case are how the v1.5 territory ban happened. The distinction here: nothing is being fixed. Patch 8 was **measured firing correctly** — 0/53 false positives across two eras, `docs/geography_audit_bounded_2026-08-06.md`. What changes is who HU wants to engage, not whether the rule works.

**Resolution:** In-scope geography becomes the United States, Canada, the United Kingdom, and Australia — `AUTHOR_LOCATION` codes `US`, `CA`, `GB`, `AU`. An in-scope code settles Patch 8's geography clause outright, so a `CA`/`GB`/`AU` author is never auto-skipped by that rule, on the same footing as a `US` author. Every other country code is unchanged: the second clause (engagement with US districts, US state SoR mandates, or US-based MTSS/SoR implementation) still has to fail before the skip fires. Three companion changes were required to keep the widening from being inert or incoherent:
1. **Private-school keyword list, third exception.** The list is a proxy for "works at a private K–12 school serving students" and was built against US naming. In England an **academy is a state-funded school** and most English secondaries are academies; in Ontario and several other provinces **Catholic district school boards are publicly funded**. Left alone, the keyword rule would have auto-skipped most of the GB and CA population this patch admits — the widening would have shipped inert with a green suite, the exact failure PR #54 already cost this project once. The exception fires only on country code **plus** a named public identifier, and Australia is deliberately excluded because its Catholic and independent schools genuinely are non-government.
2. **F1 institutional equivalence note.** Every F1 tier is written in US vocabulary (superintendent, USD/CSD, ISD/RESA/ESD/IU/BOCES/ESC). Admitting three countries without a mapping leaves the model to improvise tiers for headteachers, directors of education, and MAT CEOs. The note maps by **function**, reusing Patch 49's stated principle rather than inventing one, and defaults closed to the lower tier with `ICP_Unverified = Yes` when public status or enrolment function is unclear.
3. **ISO code traps stated explicitly.** The UK is `GB`, never `UK` — a rule written against `UK` matches zero rows. And `CA` in this field is Canada and cannot be California, because `AUTHOR_LOCATION` is Apify's `author.location.parsed.countryCode` with no fallback (`src/author_profile.py:172-177`, read 2026-08-06).

**Patch 9 is deliberately untouched.** Content with no US public district orientation still caps at F2 = 14 (ADJACENT). A CA/GB/AU author writing purely about domestic practice therefore loses 6 points against an equivalent US author — enough to matter at the margins, not enough to bar `Engage` (the ceiling with F2 = 14 is 74, still above the 64 threshold). This is the brake that keeps the widening from becoming a de facto second ICP, and it should be re-examined only on evidence, not on principle.

**Rejected alternatives:**
- **Adding the UK/Canada identifiers to Patch 23's existing exception list** instead of writing a third exception — rejected because Patch 23's list is evaluated on every row regardless of country, so `Academy Trust` or `School Board` there would change **US** scoring as a side effect. Scoping the new exception behind the country code keeps US behavior bit-identical, which is what makes the blast radius readable.
- **Renaming the `Auto_Skip_Reason` string** from `"Non-US author, no US district scope"` to match the rule's new name — rejected to preserve continuity with the 2026-08-06 geography audit and any sheet-side analysis keyed on that string. Every row that still fires the rule is still literally a non-US author, so the string stays accurate; only the set of countries reaching it has narrowed.
- **Also widening Patch 9's DIRECT tier to CA/UK/AU district orientation** — rejected as beyond what was decided. It would convert a geography allowance into a full second ICP, and it is reversible in one patch if the rescore shows the F2 cap is suppressing genuinely good in-scope posts.
- **Admitting only individual authors and not orgs** — offered and declined; Brent chose the full pass knowing it admits UK/CA/AU publishers, PD providers and ed-tech vendors, which is the population Patch 8 was originally written against (Chelis, SKILLVEDA). Those two calibration cases are unaffected — `NG` and `IN` remain out of scope — but a UK ed-tech vendor now clears geography and is held only by the F1 = 4 vendor tier.

**Verified blast radius: CLASS 3 — can change prior scores and tiers. RESCORE OWED, NOT YET RUN.** The affected population is every row with `AUTHOR_LOCATION` in {`CA`, `GB`, `AU`}. The only sizing available is Patch 52's census of 383 scraped authors (2026-08-04): **GB 28, AU 13, CA 3 = 44 rows, 11.5% of scraped authors**, against US 264. Patch 52's own rescore confirmed GB and AU rows were among those the geography rule was actively skipping (auto-skips 20 → 28 on a non-US-oversampled 60-row sample). So this patch releases a real population, not a hypothetical one — but **how many reach an eligible tier is unmeasured**, and the two brakes above (Patch 9's F2 cap, the F1 default-closed mapping) both cut in the direction of fewer. Do not quote 44 as a supply gain; it is a ceiling on the population touched, not a yield. The rescore must carry a **CONTROL arm**: scoring is nondeterministic at fixed configuration (4 of 12 rows flip ACTION on identical input), so a bare before/after cannot attribute a delta to this patch.

**Location:** Auto-Skip Rules table — geography row retitled and rewritten; Private school — keyword match row, third exception added; AUTHOR_LOCATION note [Patch 52] rewritten and renamed [Patch 52] [Patch 56]; Factor 1 — new "In-scope non-US institutional equivalence note [Patch 56]" after the Patch 49 note; Output schema field notes — `Auto_Skip_Reason` string continuity note; Calibration cases #13 and #17 annotated as unchanged; header version line; this log entry.

**Deployed: NO — documentation only, NOT deployed.** The rubric text, the filename (`v7_patched55` → `v7_patched56`) and `SCORING_RUBRIC_VERSION` in `src/core.py` are updated together, and the suite passes. But the rescore above has not been run, and no production scoring cycle has executed this text. **This patch must not be described as live until a rescore with a control arm has run and been reported.**

**Spreadsheet: DONE 2026-08-12.** The Scoring Rubric Cheat Sheet tab now carries the widened rule — header version line, the rewritten geography row, and the CA/UK/AU institutional equivalence folded into the F1 20- and 14-point tiers and the F1 notes. The `AUTHOR_LOCATION` row of the input-contract table records that GB 28 + AU 13 + CA 3 = 44 rows (11.5%) are no longer skipped on geography, stated as a ceiling and not a yield.

---

### Patch 57 — Auto-skip: the private-school rule is removed entirely

**Gap identified:** Derek's note on the Scoring Rubric Cheat Sheet, dated **7/5/26**, reads: *"We should not skip private schools."* The rule stayed live anyway. Two exceptions were added to narrow it (Patch 23/37 public identifiers, Patch 47 educator-facing PD providers) and `docs/derek_question_private_schools_2026-08-06.md` was drafted to ask whether those satisfied the note or whether the rule should come out. **That question sat unanswered for six days.** Brent settled it 2026-08-12, asked and confirmed: drop the auto-skip entirely — option 2 of the three the doc offered.

The triggering case is the one the audit found: **"Madina Academy"** — the single private-school auto-skip in a 200-row sample, caught on the keyword *Academy* with no public-district identifier to trigger Exception 1, and no educator-facing marketing to trigger Exception 2. Both exceptions worked exactly as designed and the post was still skipped, because the base rule was the problem.

**Resolution:** The **Private school — keyword match** and **Private school — ambiguous** rows are deleted from the Auto-Skip Rules table. The 23-word keyword list (Academy, Christian, Montessori, Grace, Trinity, Covenant, Catholic, Lutheran, Baptist, Episcopal, Faith, Heritage, Providence, Calvary, Emmanuel, Sacred, St./Saint, Blessed, Immaculate, Notre Dame, Waldorf, Reggio) is gone, and with it all three exceptions — Patch 23/37, Patch 47's skip half, and Patch 56's GB/CA carve-out, which existed only to stop the list misfiring on UK academies and Ontario Catholic boards and is **moot the moment the list is gone.** Private, independent, religious, parochial and microschool authors are now scored exactly like any other author, on the F1 ladder as it stands.

**Two pieces of the deleted rule are deliberately retained**, moved to a new "Private schools note [Patch 57]" under Factor 1, because both were always about tiering rather than skipping and dropping them silently would have changed how these authors score: educator-facing PD providers still score the vendor tier (F1 = 4, Patch 43's company-function principle), and an ambiguous company name on a district-level title still sets `ICP_Unverified = Yes`.

**Rejected alternatives:**
- **Keeping the skip and adding a third exception** (option 3 in the Derek doc) — rejected because the Madina Academy case shows the failure is in the base rule, not in the exception coverage. Each exception added so far has narrowed a proxy that was wrong in principle; a fourth would be the same move again.
- **Adding a private-school F1 tier in the same patch** — rejected as unevidenced. There is no measurement saying an independent-school curriculum director is worth less than a district one, and inventing a tier to replace a deleted keyword list would smuggle the same judgment back in with less scrutiny. If evidence appears, that is its own patch.
- **Deleting Patch 47's vendor-tier guidance along with its skip half** — rejected: the F1 = 4 vendor tier for educator-facing PD providers is an independent, still-correct tiering rule, and letting it vanish as a side effect of removing a skip is exactly the kind of silent change this workflow exists to prevent.
- **Removing the keyword list but keeping an evidence-based private-school skip** (the third option offered to Brent) — declined by him in favour of the clean removal.

**Worth stating plainly, because it was the strongest argument for acting:** the keyword list is overwhelmingly religious-affiliation words, so in practice it skipped *religious* schools far more often than secular private ones. "Madina Academy" is precisely that pattern. That was the proxy's behaviour, not anyone's intent, and it is now gone.

**Verified blast radius: CLASS 2 — narrows an auto-skip only; nothing is newly excluded.** No post that scores today changes its score: the rule only ever produced Score 0 / `Skip`, so removing it can only move rows *out* of `Skip` and into normal scoring. Sized from the 2026-08-06 bounded audit: **1 private-school auto-skip in 200 rows sampled, extrapolating to roughly 5-10 rows across all 1,315.** That is a sample estimate, not a census — the full count was never run because the number was too small to change the decision. **This is a correctness/intent change, not a supply lever; do not cite it as one.** The released rows then face the ordinary F1 ladder, and most are unlikely to reach an eligible tier. `rescore_sample.py`'s `private_school_keyword` stratum is the natural instrument for confirming this, and is retained for that purpose.

**Location:** Auto-Skip Rules table — both private-school rows deleted; Factor 1 — new "Private schools note [Patch 57]"; Charter school note [Patch 48] — auto-skip clause struck; the Patch 56 institutional-equivalence note — keyword-list reference struck; Output schema field notes — `Auto_Skip_Reason` example replaced; Patch 23 and Patch 47 log entries annotated as superseded; header version line; this log entry. Outside the rubric: `rescore_sample.py`'s sampling-aid comment re-documented as a historical list; `docs/derek_question_private_schools_2026-08-06.md` marked resolved.

**Deployed: NO — documentation only, NOT deployed.** Rubric text, filename (`v7_patched56` → `v7_patched57`) and `SCORING_RUBRIC_VERSION` move together and the suite passes. No production cycle has run this text, and **no rescore has been run** — see the Patch 56 entry above, whose rescore is also still owed.

**Spreadsheet: DONE 2026-08-12.** Both private-school rows are deleted from the Cheat Sheet's STEP 1 table, the header records the removal and names Derek's 7/5/26 note as settled, and the two retained tiering rules are written into the F1 notes. The Patch 48 charter note there no longer references the deleted auto-skip.

**Fixing it surfaced a THIRD staleness in the same tab, unrelated to this patch and now also fixed:** the Patch 51 **hiring / recruiting** auto-skip had never been added to the Cheat Sheet's STEP 1 table at all, while that tab's own F4 notes said "Patch 51 auto-skips hiring/recruiting posts before factor scoring runs (see STEP 1)" — **a cross-reference pointing at a row that was never there.** The tab's STEP 1 now matches this rubric's Auto-Skip Rules table exactly: eight rules, same order. **Three silent staleness events in one human-facing copy** (Patch 40's hiring clause struck 2026-08-06, the private-school list 2026-08-12, and Patch 51's row missing since it shipped) is the argument for giving this tab a parity check rather than continuing to fix it by hand — it is the only rubric surface with no mechanical guard, and it has now been wrong in both directions: carrying a rule that was deleted, and missing a rule that exists.

### Patch 58 — F4: re-anchor the "HuddleUp angle" on the six Universal Signals

**Gap identified:** Factor 4 was the least reproducible factor in the rubric. Its discrimination criterion — the vague "HU angle" — had no operational test, so the same post could score F4 = 6 or F4 = 14 across runs on a judgement call, and ~3 of the #260 ICP author-lane probe's eligibles hinged on exactly that flip. #260 surfaced this while measuring the lane; before running the real `main`-mode production-gate pilot (#267) we want F4 measuring the *post*, not its own ambiguity. Two compounding defects: (a) the criterion was undefined, and (b) the tier's own examples ("districts losing momentum after LETRS Year 1," "principals struggling to observe literacy coaching") leaned literacy-topical, inviting the model to score F4 off literacy relevance — which is Factor 2's job — and double-count it here.

**Resolution:** Keep F4's four tiers and their exact point values (20 / 14 / 6 / 0) and the `Total_Score` arithmetic untouched; replace only the discrimination criterion with a reproducible **HuddleUp-angle test** keyed to the KB's six **Universal Signals** — Capacity, Implementation, Coaching, Learning, Culture, Evidence — added as a criteria block directly below the F4 table. Each signal is stated as a *criterion* (what problem it names), never as a worked positive example (P61: worked positive examples become generator templates; the three former F4 positive examples are deleted, the negative examples retained since a banned/absent construction cannot become a template). The tiers now read: **20 = NAMED** (a Universal-Signal problem the post explicitly names, connectable in ≤1 sentence of setup — the existing Patch 13/14 one-sentence reproducibility test is preserved); **14 = IMPLIED** (present/implied but not named, or needing >1 sentence of setup); **6 = GENERIC FORWARD ANGLE** (a specific goal/next step but no Universal-Signal problem behind it — the Patch 33 generic-aspiration tightening is retained); **0 = RETROSPECTIVE / CELEBRATORY** (no problem, no signal). The test is explicitly an implementation/collaboration test and explicitly NOT a topical-literacy test — the KB frames the HuddleUp angle as "The Missing Middle" (implementation visibility + collaboration), so this re-anchor is expected to **tighten** F4, not loosen it: a purely on-topic literacy post that names no implementation problem now scores lower here, correctly, because its topicality is already priced in F2.

**Rejected alternatives:**
- *Adding a fifth surface / a new mechanical or content check asserting the six signals* — rejected. No other model-facing surface states the six Universal Signals (verified: the F4 "HU angle" language lives only in this scoring prompt), so a parity check would have nothing to parity against and would itself be the fifth surface the project forbids. The real-world verification is the one-week live F4 Run_Log distribution watch (added below), not a unit test — a model's tier choice is not unit-testable and faking it would test the fake.
- *Keying F4 on literacy / Science of Reading / MTSS* — rejected as the original defect. That is Factor 2 topical relevance; keying F4 on it double-counts F2 and rewards on-topic posts that carry no problem HuddleUp can engage.
- *Restructuring the tiers or point values* — out of scope by the spec. The reproducibility problem is the criterion, not the arithmetic; moving the boundaries would change scores for a reason unrelated to the fix and destroy attributability.

**Verified blast radius: CLASS 3 — can change prior F4 tiers, no rescore run in this PR (documented handoff).** This sharpens a judgement criterion, so F4 tiers *can* move — directionally toward tightening (on-topic-but-problemless posts drop 14→6 or 20→14). No score is changed mechanically by this text; the shift only appears when the model next scores under it. Per the spec this lands live with a **one-week F4 Run_Log distribution watch** rather than a pre-ship rescore: the `F4:` per-cycle distribution line is added to the run summary (`scoring.run` → `main` notes) precisely so the live shift is watchable day by day. Follow-up (operational, not this PR): review the F4 distribution ~1 week after landing for an unexpected shift, and flag any tier collapse for Derek.

**Location:** Factor 4 score table — all four tier cells rewritten (criterion only; point values unchanged); new "HuddleUp-angle test (the six Universal Signals)" criteria block added below the table; this patch-log entry; header version line and filename (`v7_patched57` → `v7_patched58`). Outside the rubric: `SCORING_RUBRIC_VERSION` pin in `src/core.py`, `RUBRIC_PATH` in `src/scoring.py`, `SCORING_PROMPT_PATH` in `src/surface_preflight.py`, the two test reads in `tests_logic.py`, and the filename comment in `src/action_tier.py`; the `F4:` distribution line in `scoring.run`/`main`.

**Deployed: NOT deployed at time of writing — code + rubric move together and the suite passes; live-verify on the next production scoring cycle (read back an `F4:` line in Run_Log).** No production cycle has run this text yet.

**Spreadsheet: PENDING (FM-10 handoff).** The Cheat Sheet's STEP 1 / Factor 4 notes and the Project Dashboard version lines need the six-signal test and the version bump to `v7_patched58`; listed as a named handoff item, not marked done.

### Patch 59 — F1: admit private/independent K–12 schools to the district (20) tier

**Gap identified:** The F1 20-tier's enrolling-institution list read "public K–12 district **or** public charter school/charter network" and stopped there. A head of school, director of curriculum, or director of literacy at a private/independent K–12 school is neither a public district nor a public charter, so the ladder gave them **no landing tier** — while the Patch 57 note asserted in prose that a private-school role "is scored against the existing ladder on the same terms as the equivalent public-district role." The 20-tier row and that prose contradicted each other, and the model resolved the gap inconsistently: the same independent-school head could land at 20, or drop to a lower tier for want of an institution match. #260 surfaced this while measuring the ICP author-sourcing lane (Finding 4). It is a genuine ICP question, not a wording bug: the four formal scoring ICPs never enumerate institution type and reserve the 20-tier for *publicly accountable* entities, so admitting private schools widens who HuddleUp engages. It is KB-backed — HuddleUp runs a production **Independent Schools vertical** naming *Heads of School / Boards of Trustees* as intended users — and the Patch 57 log entry explicitly anticipated it ("Adding a private-school F1 tier … If evidence appears, that is its own patch").

**Resolution:** Admit "private/independent K–12 school" to the 20-tier's enrolling-institution list, and add a **Private/independent school note (Patch 59)** mirroring the Charter note (Patch 48) and the non-US institutional-equivalence note (Patch 56). The note admits the **institution type**, not a role: **score by FUNCTION, not label**, so every role inherits its public-district-equivalent tier (head of school → 20 like a principal, director of curriculum → 20, classroom teacher → 0, reading specialist / coach → the tier the ladder already gives them at a district). The widening is self-limiting: **default CLOSED** — when it is not clear from the profile fields whether the body is a genuine student-enrolling school (versus an educator-facing PD provider, a tutoring/test-prep business, or an ed-tech vendor with a school-like name), score the next tier down and set `ICP_Unverified = Yes`, reusing the existing ambiguous-company / cannot-confirm-institution trigger (Patch 21b / Patch 57) — no new trigger, no new schema field. The change lives **only** in the Factor 1 tier ladder and its notes; it does **not** touch the `### Auto-Skip Rules` section and reintroduces **no** removed private-school keyword, so `check_private_school_rule_absent` stays green. The contradicting Patch 57 clause ("F1 has no private-school tier and this patch does not add one") is annotated in place — its history preserved — rather than deleted.

**Rejected alternatives:**
- *A separate private-school F1 tier (a distinct point value between district and vendor)* — rejected. There is no measurement that an independent-school curriculum director is worth less than a district one; inventing a middle tier would smuggle an unevidenced judgement in. Function-equivalence on the existing ladder is the same pattern Patch 48 (charter) and Patch 56 (non-US) already use, and it keeps role tiers attributable.
- *A private-school keyword/institution list to detect the institution type* — rejected: keyword matching on school names is exactly what Patch 57 removed (Derek's 7/5/26 note), and it skewed religious (the "Madina Academy" pattern). The admission is stated as a function test the model applies, with default-closed handling of ambiguity, not a string list.
- *Waiting for the pilot to measure yield before admitting the tier* — rejected as inverted: the pilot (#267) measures the lane through the corrected gate, so the gate must reflect the intended ICP first. The Derek gate, not a measurement, is what authorises the widening.

**Verified blast radius: CLASS 3 — can raise prior F1 tiers; direction is upward/widening only; no rescore run in this PR.** Strictly, an independent-school leadership role that the ambiguous ladder scored below 20 can now score 20, so F1 tiers *can* move — but only upward, and only for student-enrolling private/independent schools; nothing is newly excluded, and the default-closed rule holds borderline bodies down. No score changes mechanically from this text; the shift appears only when the model next scores under it. Per the spec this is a **global** scoring change (all lanes, next production cycle) and lands **Derek-gated precisely because of that live blast radius** — it does not merge until Derek signs off on the Notes: B & D tab. No pre-ship rescore was run: the change is a widening in the intended ICP direction, the affected population is small, and a live billed rescore is neither cheap here nor required by the spec.

**Location:** Factor 1 score table — the 20-tier "Who qualifies" cell (enrolling-institution list widened); new "Private/independent school note [Patch 59]" inserted before the Patch 57 private-schools note; the Patch 57 "A private-school role is not automatically a low tier" paragraph annotated with a [Patch 59] update; header version line and filename (`v7_patched58` → `v7_patched59`); this log entry. Outside the rubric: `SCORING_RUBRIC_VERSION` pin in `src/core.py`, `RUBRIC_PATH` in `src/scoring.py`, `SCORING_PROMPT_PATH` in `src/surface_preflight.py`, the test reads in `tests_logic.py`, and the filename comment in `src/action_tier.py`.

**Deployed: NOT deployed — documentation + code move together and the suite passes; DOES NOT MERGE until Derek signs off on Notes: B & D (ICP widening reaches his live feed).** No production cycle has run this text; live-verify on the first production scoring cycle after Derek's sign-off (read back a private/independent-school author scored at the district tier in Run_Log).

**Spreadsheet: PENDING (FM-10 handoff).** The Cheat Sheet's STEP 1 / Factor 1 notes and the Project Dashboard version lines need the private/independent-school admission and the version bump to `v7_patched59`; listed as a named handoff item, not marked done.

### Resolved — Post_URL duplicate (Dr. Lynne Kulich), not a live bug

This incident occurred during pre-repo rubric development, in ad hoc Claude chat testing, before dedup(), the current Scored Posts tab, or any version control existed for this pipeline. It does not reproduce in the live sheet today (confirmed by direct inspection: all 12 current Kulich rows have unique Post_URLs and unique activity IDs, cross-checked programmatically) because it predates the current system entirely. No live dedup bug ever existed to fix.

Independently, the investigation surfaced a real theoretical gap in dedup()'s logic — normalize_url() never canonicalized different LinkedIn URL shapes referencing the same post (e.g. /posts/...-activity-NNNN.../ vs /feed/update/urn:li:activity:NNNN/). That gap was closed as defense-in-depth regardless of this incident's origin (commit d7ba5b3): dedup() and read_existing_urls() now also match on extract_activity_id(), guarded against null-id false matches. 48/48 tests pass.
