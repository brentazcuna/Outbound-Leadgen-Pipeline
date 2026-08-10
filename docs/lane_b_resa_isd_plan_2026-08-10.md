# Lane B — RESA/ISD leaders. Plan v2.

Written 2026-08-10. v1 of this plan (same file, earlier today) is superseded;
§1 records what it got wrong, because the error is the reason this version
exists.

> **PHASES 0–4 HAVE RUN — see §6, §7, §8, §9, §10. Measured 2026-08-10.**
> Total spend **~$0.62** (~$0.21 Apify + ~$0.41 Anthropic).
>
> **VERDICT: do not build lane B on current evidence.** Roster targeting works
> and supply is abundant, enumerable and 100% US — but only **one genuine,
> correctly-tiered, eligible post came out of 33** (§10e).
>
> **§10d's explanation of WHY was wrong and §11 corrects it.** The cap is not
> a literacy gate unfairly rejecting substantive posts; it is that this lane's
> supply is largely **low-substance institutional content** — a procurement
> advert, an alumni mixer, two CPR-training recaps, and "Hit that subscribe
> button!". F4 scored those 0 correctly. **Read §11 before §10d.**
>
> **One real defect survives: the F1 coordinator instability (§12)** — two rows
> with the byte-identical headline `"Regional Coordinator, Region 4 ESC"`
> scored F1 = 7 and F1 = 14. That is the subject of scoring Patch 55.
> §10c (the `experience[0]` mismatch) also stands, and §9e records a build
> landmine if the lane is ever revived.

---

## 1. What v1 got wrong

v1 proposed re-running probe arms — a discovery arm and a role-anchored arm —
against candidate industry codes, at ~$2–4 each.

**That was a clone of the arm A/B experiment, and arms A and B already
answered it.** Code 69 returned 26 US authors of 266 and 32 of 126. Paying
Apify again to re-rank the same population with different words is spending
credit to re-learn a measured result.

The deeper mistake: **v1 inherited the probe's cost shape without asking
whether the question needed it.** Every arm in `scrape_probe.py` was sized to
*rank populations* — 200+ posts, so novelty and US-rate have a real
denominator. But the first question about a new lane is not "how much does it
yield," it is "**does this filter return anything at all**." That question is
answered by 5 posts, not 250. v1 priced every step at ranking scale.

**The rule this plan runs on:** separate the *does-it-work* question (cents)
from the *how-much-does-it-yield* question (dollars), and never pay for the
second until the first has passed.

---

## 2. What the free research turned up

I read the actor's live input schema and the public agency rosters instead of
assuming either. Four findings, and three of them are new to this project.

### Finding 1 — the population is a bounded, published roster

Educational service agencies are not an open search space like "people who post
about literacy." They are enumerable:

- **553 agencies across 45 states** ([AESA](https://www.aesa.us/about-aesa/)).
  Seven states have none (DE, ID, LA, ME, NV, SC, TN).
- **AESA's member directory is public — no login** — and currently shows
  **480 results** with name, address, and website
  ([members.aesa.us/directory](https://members.aesa.us/directory/Find)).
  Paginated at 50, filterable by state.
- State counts are individually documented: **MI 56 ISDs**, **NY 38 BOCES**,
  **NE 17 ESUs**, **WA 9 ESDs**, and so on.

This is the difference between lane A and lane B, and it is why lane B should
**not** imitate lane A. Lane A is topic-anchored discovery into an unbounded
population. Lane B can be **roster-anchored** against a list we can obtain for
free.

### Finding 2 — `authorKeywords` filters on the HEADLINE, and our one test of it is suspect

From the actor's live schema, read today:

> **authorKeywords** — *"Scrape posts of profile-authors whose profiles contain
> at least one of these keywords in the **headline or job title** sections."*
> Type: **string**, not array.

This matters more than any industry code, because **F1 is scored from
`AUTHOR_HEADLINE` + `AUTHOR_CURRENT_COMPANY` and the rubric explicitly forbids
inferring role from post text** (`docs/scoring_mechanism_map.md` §4).
`authorKeywords` is the only filter on the actor that reads the same field the
rubric reads. It maps 1:1 onto the definition of the tier we are trying to find.

We have used it once. [src/apify_client.py:230](src/apify_client.py:230):

> `# NEVER add authorKeywords (0 results with these filters, tested 2026-06).`

**Two independent reasons that zero is likely a false negative:**

1. **"with these filters."** June 2026 predates the code-67 discovery
   (2026-07-27) by a month, so that test ran on top of `authorsIndustryId: 69`
   — the code we now know excludes our ICP by construction. A zero from
   `69 AND keyword` says nothing about `keyword` alone.
2. **The type is `string`, not `array`.** `docs/apify_capability_map.md:106`
   already flags this: *"if we did [pass an array], that alone could explain
   the zero."* Everything else in `BASE_INPUT` that takes a list is an array,
   so an array is the natural thing to have passed.

That doc concluded "not worth re-testing without a reason." **This lane is the
reason.** And the retest costs about **$0.02**.

### Finding 3 — two roster-targeting fields exist and have never been used

| Field | Schema description (read today) |
|---|---|
| `authorsCompanies` | *"posts of profile-authors assigned to LinkedIn **Company Names** of these companies"* |
| `authorUrls` | *"List of LinkedIn **profile or company URLs**"* |

Either turns the AESA roster directly into a scrape target. `authorUrls` is the
stronger of the two — it takes URLs, which are unambiguous, whereas
`authorsCompanies` takes *names* and name-matching is where this will get soft.

**Concrete feasibility risk, found in one search and worth stating before we
rely on it:** agency LinkedIn pages are inconsistently typed. Oakland Schools
(MI ISD) is `linkedin.com/company/oakland-schools`, but Capital Region BOCES is
`linkedin.com/school/capital-region-boces/` — a **School** page, not a Company
page. Whether the actor's author-company matching spans both page types is
unknown and is a Phase 2 test, not an assumption.

### Finding 4 — the industry-code space is smaller than assumed, and two codes were never tried

From the actor's own referenced code list, the education-adjacent codes in full:

| Code | Label | Tried? |
|---|---|---|
| 67 | Primary and Secondary Education | ✅ lane A |
| 69 | Education Administration Programs | ✅ arms A, B — lost |
| 105 | Professional Training and Coaching | ✅ arms F, G — lost to 67 |
| **1999** | **Education** | ❌ **never** — the umbrella code |
| 68 | Higher Education | ❌ never (probably not our ICP) |
| 132, 2018–2029 | e-learning, vocational, cosmetology, flight, language… | not applicable |

**There is no dedicated code for regional service agencies.** So "find the right
industry code" has a bounded answer set of essentially one untried candidate,
**1999**, and the honest expectation is that industry code is simply the wrong
axis for this population. That is a finding, not a failure — it redirects the
lane onto headline and roster targeting, which is where §2's other findings
point anyway.

---

## 3. The replanned approach

Three instruments, each answering a different question, ordered strictly by
cost. **Total spend through Phase 2 is under $1.**

### Phase 0 — free, no Apify spend at all

**0a. Mine the corpus we already paid for.** ~1,582 keyed Scored Posts rows,
each with a headline, an ACTION, and — since P80 — a real `Query` string.
Apply `calibrate_icp_proxy.TIER_14` to every headline and report: how many
regional-agency authors has lane A *already* surfaced, what did they score, and
which query found them?

Three outcomes, all decisive and all free:
- Lane A already finds them → the lane's marginal value is small; redesign
  around what lane A misses, or drop it.
- Zero in 1,582 → strong evidence this population barely posts, which is a
  reason to stop before spending anything.
- A handful, all from one or two queries → those queries are the seed for
  Phase 2 and we did not guess them.

**0b. Re-run `calibrate-icp-proxy.yml`** (free, read-only). It was calibrated on
488 rows; the corpus is now ~3.2x that. The `F1~14 regional agency` rate is
currently `n=2, NO SIGNAL: unmatched fallback` — a number that looks like a
measurement and is not one. Everything downstream that quotes "predicted
eligible" for this tier is uninterpretable until this has a denominator.

**0c. Pull the AESA roster.** 480 public entries, paginated by state, no login.
Free. Produces the agency-name list and the state distribution.

### Phase 1 — the ~$0.02 question: does `authorKeywords` work at all?

One run. `authorKeywords: "BOCES"` (a **string**), **no industry filter**,
`maxPosts: 3`, `postedLimit: week`.

Read: does it return posts, and do the returned authors' headlines actually
contain the keyword? Then repeat for `"intermediate school district"` and
`"educational service"`.

Three runs, ~9 posts, **~$0.04 total**, plus $0.001 per zero-result query.

**This single test is the highest-information-per-dollar step in the plan.** If
`authorKeywords` works, lane B becomes a headline-targeted lane that hits the
exact field F1 is scored from, and the industry-code question mostly evaporates.
If it returns zero *without* an industry filter and passed as a string, the June
result is confirmed rather than suspected, and we close it for good with a
corrected code comment.

### Phase 2 — the ~$0.10 question: does roster targeting work?

Only if Phase 1 is inconclusive or we want the roster anyway.

`authorUrls: [<5 agency LinkedIn URLs from the AESA roster>]`, `maxPosts: 3`,
no other filter. **Deliberately include one `/school/` page and one `/company/`
page** — that is the Finding-3 risk and this is what tests it.

Then the same 5 agencies via `authorsCompanies` with plain names, to see
whether name-matching or URL-matching is the usable path.

~30 posts, **~$0.12**.

### Phase 3 — only now, the yield question (~$2–5)

Whichever instrument survived Phases 1–2, run at ranking scale against a
control. This is the *only* step priced like a probe arm, and it runs against a
mechanism already proven to return rows — which is exactly what v1 got backwards.

Report **US rate first** (code 69's ~10% is the thing that killed it), then
`TIER_14` share, then novelty against the sheet.

### Phase 4 — real scoring, ~$5–15

The ICP proxy is blind to F2/F4, which are **40 of the 80 points**, and this
lane's whole question is whether F1=14 authors clear the 45 floor **on
content**. Ceiling is 14+20+10+20+10 = 74, so they need 31 of 60 content points
— reachable, unmeasured. Score ~30 posts live.

Plus **Derek's eyeball on 10 headlines**. He knows whether these are his buyers.

### Phase 5 — build, only if 1–4 pass

Small by design: one `LANES` tuple, its own queries and overrides.
`theoretical_max_records()` and `b7_ceiling()` re-derive automatically — verify,
do not edit. Extend the existing two-lane test at
[tests_main_integration.py:321](tests_main_integration.py:321). **Decide the
Anthropic scoring-cost guard before merge** — every post this lane returns gets
scored on Opus whether or not it qualifies.

### Phase 6 — verify it added *steady-state* supply

`measure_replenishment.py` reads Run_Log, no scraping needed. The recurring
error in this project is reading a first-cycle backlog skim as a rate: arm D's
100% novelty was a 30-day backlog, and the famous `~84 eligible/day` was two
proxy predictions summed and quoted as an outcome. Measure a week.

---

## 4. What this plan will not do

- **No re-test of code 69 at ranking scale.** Measured, lost, closed.
- **No cloning of lane A's shape.** Different population, different instrument
  (headline/roster, not topic), different filter axis.
- **No `maxPosts` increase.** Measured not to bind.
- **No rubric change.** If Phase 4 shows F1=14 authors landing at 43–44, that is
  the F1-weight question (`docs/scoring_mechanism_map.md` §8) and it routes
  through `rubric-patcher` as Derek's positioning call, not through the scraper.

## 5. Cost

| Phase | Spend |
|---|---|
| 0 — corpus mining, proxy recalibration, AESA roster | **$0.00** |
| 1 — `authorKeywords` presence test | ~$0.04 |
| 2 — roster targeting presence test | ~$0.12 |
| 3 — yield at ranking scale | $2–5 |
| 4 — live scoring sample | $5–15 |

**Under $0.20 buys the answer to "is there a working instrument for this
population."** Everything expensive sits behind that gate.

---

## 6. PHASE 0 RESULTS — measured 2026-08-10, $0.00 spent

### 6a/6b — proxy recalibration, run [31401515482](https://github.com/brentazcuna/huddleup-pipeline/actions/runs/31401515482)

**1,620 rows** (was 488 at the 2026-07-26 calibration). Headline numbers:

```
F1~14 regional agency          4/13 =  30.8%      US rows: 4/13 = 30.8%
F1~20 district leadership     48/111 = 43.2%
F1~4 consultant/PD (02.2)    154/591 = 26.1%
base rate (all rows)         315/1620 = 19.4%
```

Read naively that is encouraging — the tier converts at 30.8% against a 19.4%
base rate, and 13/13 are US against a 63.5% US base. **Do not read it naively.
It does not survive looking at the rows.**

### 6c — the AESA roster is obtainable, and it exposed a vocabulary gap

The public directory is server-side rendered, 480 entries, no login, filterable
by state. A first page confirms the naming conventions and shows the roster
carries names our vocabulary does not: **`COE` (California County Offices of
Education)**, `Education Collaborative` (MA), `ACES` (CT), `ESU` (NE),
`Area Education Agency` (IA), `Regional Computing Consortium` (MN).

`calibrate_icp_proxy.TIER_14` covers none of those. So the 13 above is a
**floor**, and the natural next question was how much it undercounts.

### 6d — the scan that undercut everything above

All 1,620 headlines were pulled and scanned against the live `TIER_14` regex
plus a wider AESA-derived vocabulary. Two findings, both decisive.

**Finding 1 — the wider vocabulary found essentially nothing.** One additional
row, and it is a false positive (an India-based principal, "CBSE Resource
Person CoE Pune"). **Zero BOCES, zero County Office of Education, zero AEA,
zero ESU, zero ESD** in 1,620 scored rows. The blind spot was real as a concern
and empty in practice.

**Finding 2 — `TIER_14` is a broken instrument, and `\bISD\b` is why.** In
Texas, ISD means ***Independent* School District** — an ordinary local
district. In Michigan it means ***Intermediate* School District** — the
regional agency we want. The regex cannot tell them apart. Of the 15 raw
matches, **7 are Texas independent districts** (Amarillo, Alamo Heights,
Austin, Fort Bend ×2, Fort Worth, Houston).

Resolving all 15 by hand:

| Row | Headline (abbrev.) | F1 | Score | ACTION | Genuine regional agency? |
|---|---|---|---|---|---|
| 549 | First District RESA Literacy Leadership | 14 | 51 | Usually Engage | ✅ **GA RESA — the only eligible one** |
| 1172 | First District RESA Literacy Leadership | 14 | 31 | Monitor | ✅ same author |
| 692 | Regional Coordinator, Region 4 ESC | 7 | 44 | Monitor | ✅ TX ESC — one point under the floor |
| 297 | Director, Tuscarora Intermediate Unit 11 | 0 | 0 | Skip | ✅ PA IU — post was off-topic (CS standards) |
| 603 | Wilson Dyslexia Therapist, Bucks County IU | 7 | 67 | **Engage** | ⚠️ independent practitioner |
| 900 | " (same author) | 7 | 61 | Usually Engage | ⚠️ same |
| 618 | " (same author) | 7 | 59 | Usually Engage | ⚠️ same |
| 1120 | " (same author) | 7 | 42 | Monitor | ⚠️ same |
| 195 | Retired Superintendent, Amarillo ISD | 7 | 59 | Usually Engage | ❌ TX district |
| 285 | Asst Superintendent, Alamo Heights ISD | 20 | 57 | Usually Engage | ❌ TX district |
| 1592 | Curriculum Designer, Houston ISD | 4 | 37 | Monitor | ❌ TX district |
| 950 | Educator, Fort Bend ISD | 4 | 27 | Monitor | ❌ TX district |
| 1209 | Educator, Fort Bend ISD | 4 | 31 | Monitor | ❌ TX district |
| 378 | Austin ISD Teacher of the Year | 0 | 0 | Skip | ❌ TX district |
| 1207 | Teacher (HST), Fort Worth ISD | 0 | 0 | Skip | ❌ TX district |

(195 and 285 land in the `F1~20` bucket because `TIER_20` matches
"superintendent" first — which is why the calibration reports 13, not 15. The
reconciliation is exact and is a useful check that the scan and the workflow
agree.)

### 6e — what the 30.8% actually was

The four "eligible regional agency" rows are **549, 603, 618, 900**. Three of
those four are **the same person** — an independent Wilson Dyslexia Therapist
running his own practice, whose headline merely *mentions* Bucks County
Intermediate Unit. He is correctly scored F1 = 7, a consultant, not an agency
leader.

**Exactly one genuine regional-agency author has ever produced an eligible
post, in 1,620 scored rows: row 549, First District RESA, score 51.**

The tier's apparent above-base-rate conversion is an artifact of one prolific
consultant appearing four times. This is precisely the failure mode CLAUDE.md
warns about — a rate on a small denominator that dissolves when you read the
rows — and it is why `NO_SIGNAL_TIERS` exists. **n went 2 → 13 and the tier is
still not measuring what its name says.**

### 6f — what this does and does not establish

**Establishes:** lane A (code 67 + 15 literacy/mandate topic queries) surfaces
roughly **three distinct genuine regional-agency authors per 1,620 posts
scored** — Tuscarora IU 11, First District RESA, Region 4 ESC — and one of them
has ever cleared the eligibility floor. Whatever else is true, **this lane
cannot be built by re-weighting or re-wording lane A.**

**Does NOT establish that the population is absent from LinkedIn.** 553
agencies exist and we have never once searched for them by name or by headline.
The measurement says our current instrument does not reach them; it says
nothing about whether they post.

**The `TIER_14` defect was a live problem for any future arm — FIXED
2026-08-10, PR #103.** Any probe ranked on the old regex would have counted
Texas independent districts as regional agencies and mis-ranked the result —
the same class of error as the code-69 mistake the instrument was built to
detect. The fix disambiguates `ISD`, states the proxy boundary it knowingly
gives up (Michigan districts named only "…Schools"), and **remeasured `RATES`
under the corrected regex** (run `31404184535`) rather than leaving the old
conversion table in place — which matters, because §6e's contaminated 30.8%
came out of that table.

One detail from that work worth carrying forward: its first mutation reported
a **false SURVIVED** because the mutated regex was unbalanced, so `re.compile`
raised at import and the suite died before printing any `FAIL`. That is
exactly the trap CLAUDE.md names under Verification, and the diff is what
caught it.

### 6g — recommendation

**Proceed to Phase 1, and only Phase 1.** The $0.04 `authorKeywords` test is now
the *only* remaining way to answer whether this population is reachable, because
Phase 0 has ruled out finding them through the corpus we already have. If
`authorKeywords` works, the lane is viable and cheap to target. If it returns
zero as a bare string with no industry filter, the June 2026 result is confirmed
rather than suspected, and **lane B should be closed** — with the finding
written down so it is not reopened a third time.

**Do not fund Phases 3–4 on current evidence.** One eligible post in 1,620 rows
is not a basis for a $5–15 scoring run.

**Side observation, out of scope, worth someone's attention:** row 285 is a
**job advertisement** ("Join Our Team: Dyslexia Teacher at Woodridge
Elementary") that scored **57 → Usually Engage**. The rubric has a
primary-purpose hiring test and the keyword study found hiring posts are the
modal auto-skip for one query. This one got through.

---

## 7. PHASE 1 RESULTS — `authorKeywords` is not a usable instrument

Measured 2026-08-10 15:43–15:45 UTC, five actor runs, **~$0.03 total**.

| # | Input | Run | Items |
|---|---|---|---|
| 1 | `searchQueries:["literacy"]` **+** `authorKeywords:"teacher"` | `4ot48hLbOtyHz3lG4` | **0** |
| 2 | `searchQueries:["literacy"]`, no `authorKeywords` — **CONTROL** | `OHYNYL3OqjCYZTSrz` | **3** |
| 3 | `authorKeywords:"teacher"` alone, no `searchQueries` | `b8KRwx0KzLkAnfgrJ` | 3 |
| 4 | `authorKeywords:"BOCES"` alone | `G0ltmzQeFaIS7dYCe` | **0** |
| 5 | `authorKeywords:"intermediate school district"` alone | `dhSaupXKr92ilcq72` | **0** |

### 7a — the June 2026 zero is explained, and BOTH of my hypotheses were wrong

Runs 1 and 2 are the same input with one field changed. Adding
`authorKeywords` takes 3 items to 0. So **`authorKeywords` and `searchQueries`
are mutually exclusive** — supplying both returns nothing.

That is the mechanism behind `apify_client.py:230`. It is **not** the
array-vs-string type issue that `docs/apify_capability_map.md:106` speculated
about (run 1 passed a bare string and still returned 0), and it is **not** the
code-69 confound I proposed in §2 Finding 2 (run 1 carried no industry filter
at all). The original code comment's *conclusion* was right; nobody had
identified the *reason*, and the two reasons that got written down were both
wrong.

**Both stale claims need correcting** — `src/apify_client.py:230` and
`docs/apify_capability_map.md:106`. `apify_client.py`'s `BASE_INPUT` is scrape
config, so per CLAUDE.md that edit routes through `rubric-patcher`, not a
drive-by fix.

### 7b — standalone, it does not filter on the headline as documented

Run 3 returned 3 authors for `"teacher"`. Only **one** has "teacher" in the
headline ("Teacher at Pak future Quran academy"). The other two:

- *"President/Executive Director of Wave Brand Enterprise Inc. …"* (US)
- *"Advocate, Comparative Legal system of Islam and British (Sharia & Law)"* (PK)

Neither contains the keyword anywhere in the headline, and 2 of 3 are non-US.
The schema promises *"headline or job title sections"*; the behaviour is looser
than that, and the returned set looks closer to recent global posts than to a
filtered population.

### 7c — on the target vocabulary it returns nothing

`BOCES` → 0. `intermediate school district` → 0. Both standalone, both in a
month window, both on the configuration that *does* return items for
`"teacher"`.

### 7d — verdict

**The headline-targeting path for lane B is closed.** `authorKeywords` cannot
be combined with topic queries, does not filter precisely when used alone, and
returns nothing for the vocabulary this lane needs. §6g's stated close
condition is met for this path.

**This does NOT close lane B.** Phase 2 — `authorUrls` / `authorsCompanies`
roster targeting — is a *different mechanism* and remains untested. Closing the
lane on Phase 1 alone would conflate "the headline filter doesn't work" with
"roster targeting doesn't work," and the roster path has the better prior:
`authorUrls` takes unambiguous URLs rather than fuzzy strings, and the AESA
roster (§6c) is already obtainable for free.

**Recommendation: run Phase 2 (~$0.12). It is now the deciding test for the
whole lane.** If roster targeting also fails, lane B closes with two
independent mechanisms measured and the finding written down. If it works, the
lane becomes a roster lane — which was always the design that made it *not* a
clone of lane A.

---

## 8. PHASE 2 RESULTS — roster targeting WORKS. The lane is viable.

Measured 2026-08-10 15:51 UTC, two runs, **~$0.04** (10 posts). Test targets
were chosen deliberately: **three of the five agencies are ones that already
appear in our own Scored Posts** (Region 4 ESC, Tuscarora IU 11, First District
RESA), so a zero would be attributable to the mechanism rather than to supply.

### 8a — `authorsCompanies` finds EMPLOYEES, and they are the right people

Run `rU0wyGc6UmbDGEHbd`, 4 agency names, no `searchQueries`, no industry
filter, `maxPosts: 3`, month window → **3 posts, 3 individual authors, 3 US.**

| Author | Headline |
|---|---|
| Jenelle Williams, EdS | *Disciplinary Literacy Task Force Co-Chair, Literacy Consultant, and Leadership and Continuous Improvement Specialist* |
| Jack Mann, CTPTO | *Department Director, Business Operations* |
| Dandridge Floyd | *CHRO \| Enterprise Operations, Organizational Performance and Governance* |

All three are employees of the four named agencies by construction of the
filter. **Jenelle Williams is exactly the target ICP** — regional-agency
literacy leadership. **100% US**, against code 69's ~10% and lane A's 63.5%.

Note the field the filter returns: `query.authorsCompany`. It works standalone,
with no `searchQueries` — unlike `authorKeywords`, it is not mutually exclusive
with anything, it simply works.

### 8b — `authorUrls` works, and the `/school/` page risk is resolved

Run `Fx2gZa8uKEde4n6bY`, 5 agency URLs → **7 posts**, attributed by
`query.targetUrl`:

| Target | Returned | Type |
|---|---|---|
| `/company/oakland-schools` | 3 | org account (**hit `maxPosts` cap**) |
| `/company/region-4-esc` | 3 | org account (**hit `maxPosts` cap**) |
| `/school/capital-region-boces/` | 1 | **a profile** — Michelle K. Chank, *Deputy Director for the Northeastern Regional Information Center (NERIC) at Capital Region BOCES* |
| `/company/tuscarora-intermediate-unit-11` | 0 | — |
| `/company/first-district-resa-educational-technology-center` | 0 | — |

**The `/school/` page type works** — §2 Finding 3 flagged this as the concrete
feasibility risk and it is now closed. It even returned an employee profile
rather than the org account.

`authorUrls` mostly returns the **org's own posts** (`author.type: "company"`).
The rubric caps org accounts at F1 = 14 — the exact tier this lane targets — so
those are eligible-capable, though org marketing content will likely score
poorly on F4 (problem signal). **`authorsCompanies` is the more valuable of the
two** because it returns the humans.

### 8c — supply signal: better than expected, and the cap bound

**Two of five targets saturated `maxPosts: 3` in a month window.** Oakland
Schools and Region 4 ESC both returned exactly 3, meaning their true monthly
volume is higher and was truncated. Two small agencies returned 0.

So per-agency supply is **highly uneven** — big ISDs post regularly, small ones
barely. Against **553 agencies**, even a low per-agency rate multiplies into
real volume, but **do not extrapolate from n=5 with a binding cap.** Sizing this
properly is Phase 3's job, and it is now worth funding.

### 8d — WITHDRAWN. There is no Finding B blocker; it was fixed six days ago.

> **This section was wrong and is kept because the error is instructive.
> Corrected 2026-08-10.**
>
> It claimed `AUTHOR_CURRENT_COMPANY` is blank on every scraped row and that
> lane B was therefore blocked. **That stopped being true before this session
> started.** `src/author_profile.py` is on master, wired into `map_record`, and
> reads the `experience` list correctly. Verified: `map_record` against the
> recorded Melinda Mavros shape returns the company; suites green (1209/74/25).
>
> **How the error happened, because it is the exact failure CLAUDE.md keeps
> naming.** I read Finding B out of `docs/apify_capability_map.md` — a document
> dated 2026-08-04 — and treated a dated measurement as current state. The file
> itself said "[MEASURED 2026-08-04]". Nothing about it claimed to be live.
>
> **The "independent corroboration" was not corroboration.** I reported that
> projecting `author.experience.companyName` out of the Phase 2 dataset came
> back empty, and called it the defect reproducing on new data. It was not:
> that was the *Apify MCP's* dot-notation projection failing to flatten an
> array — a different tool, with a superficially identical symptom, telling us
> nothing about `_dig` or `author_profile`. **A second symptom is not a second
> measurement when it comes from a different instrument.**
>
> The surviving concern is real but different, and it is relocated to §8d′.

### 8d′ — the real risk: agency names that carry no agency-type token

The observation that prompted §8d still matters, once the wrong cause is
stripped out. Two of the three `authorsCompanies` authors have headlines with
no agency signal — *"Department Director, Business Operations"* and *"CHRO |
Enterprise Operations…"*. With `AUTHOR_CURRENT_COMPANY` working, the scorer now
*does* see the employer, so the pipeline is not blind. The question is whether
the employer **name** is enough.

Patch 49 keys the F1 = 14 tier off agency-type tokens — ISD, RESA, ESD, IU,
BOCES, ESC — plus a functional test for unlisted agencies. Against the roster:

| Agency | Name carries a token? |
|---|---|
| Capital Region BOCES | ✅ BOCES |
| First District RESA | ✅ RESA |
| Tuscarora Intermediate Unit 11 | ✅ Intermediate Unit |
| Region 4 ESC | ✅ ESC |
| **Oakland Schools** | ❌ — a Michigan ISD whose name says only "Schools" |
| **ACES** (CT), **ACCEPT Education Collaborative** (MA) | ❌ |

**This is the same shape as the COE gap in §6c** and as the `\bISD\b`
ambiguity in §6d: the vocabulary is state-specific and the rubric's list is not
exhaustive. Patch 49's functional test ("serves multiple districts, does not
enroll students") is the intended catch, and it fails open — but it relies on
the model recognizing an unfamiliar agency name, which is not a mechanism.

**This is a rubric question, not a code defect**, and it routes through
`rubric-patcher`. It should be settled with Phase 4's live scoring — score a
roster sample and read the `F1_Reason` values to see whether the agency was
recognized — rather than argued in advance.

Look again at the §8a headlines. Two of the three — *"Department Director,
Business Operations"* and *"CHRO | Enterprise Operations…"* — **contain no
signal that the author works at a regional service agency at all.**

F1 is scored from `AUTHOR_HEADLINE` **+ `AUTHOR_CURRENT_COMPANY`**. And per
`docs/apify_capability_map.md` Finding B, **`AUTHOR_CURRENT_COMPANY` is blank
on every row this pipeline has ever scraped** — `_dig` bails because
`author.experience` is a list, not a dict, so the field silently returns `""`
forever.

**Roster targeting delivers precisely the authors whose headline does not
identify them but whose company does.** Feed these three into scoring today and
the agency affiliation — the entire basis for F1 = 14 — is invisible. They
would score on headline alone: one plausibly at the consultant tier, two
unclassifiable.

**Independent corroboration, found in passing:** projecting
`author.experience.companyName` out of the Phase 2 dataset returned *empty for
all three rows*, for the same reason `_dig` fails — the field is an array. The
defect reproduces on brand-new data, not just on history.

**Lane B and Finding B are the same project.** Building the lane first would
ship a scrape that works into a scorer that cannot see what it found.

### 8e — verdict and recommendation

**Phase 2 passes. The lane is viable and it is genuinely not a clone of lane
A** — no topic queries, no industry code, a bounded published roster, and a
100% US population by construction.

Recommended order (**revised 2026-08-10** after §8d was withdrawn — there is no
prerequisite fix, so the lane is not blocked on anything):

1. **Phase 3** — size real supply against a proper roster sample with a
   non-binding `maxPosts`. Worth the $2–5 now. Two of five targets saturated at
   `maxPosts: 3`, so the current numbers are a floor, not an estimate.
2. **Phase 4** — live scoring on a roster sample. Read the `F1_Reason` values,
   not just the totals: that is what answers §8d′, whether an agency whose name
   carries no type token (Oakland Schools, ACES) gets recognized at F1 = 14.
   Plus Derek's eyeball on whether these are his buyers.
3. **Build**, if 3 and 4 hold.

Carry into whatever `rubric-patcher` run comes out of this: the two stale
explanations for `authorKeywords` (§7a), and §8d′'s agency-naming question.

---

## 9. PHASE 3 RESULTS — supply is abundant. The literacy gate is the constraint.

Measured 2026-08-10 16:04–16:06 UTC, two runs, **~$0.14** (34 posts).

### 9a — Phase 2's supply number was a cap artifact, ~8x low

Same four agencies, same window, `maxPosts` 3 → 25:

| `maxPosts` | Items | Run |
|---|---|---|
| 3 | 3 | `rU0wyGc6UmbDGEHbd` |
| **25** | **25** | `jmfqtG8SM1yZqmvmV` |

**`maxPosts` is a GLOBAL cap for `authorsCompanies`, not per-company** — 4
companies at a cap of 3 returned 3, not 12. So §8a's "3 posts from 4 agencies"
measured the cap, not the population, and 25 is *also* cap-bound: the 25 posts
span only **2026-08-05 → 08-10, about 5 days**, inside a month window.

**True supply is therefore ≥ 5 posts/day from four agencies (~1.25 per agency
per day), and the real figure is higher than that** — still truncated.

### 9b — the population quality is excellent on every axis except one

Of the 25: **25/25 US** (against lane A's 63.5% and code 69's ~10%), and
**25/25 individual profiles**, not org accounts. `authorsCompanies` returns
humans, which is what the F1 = 14 tier is about.

Roles found include **five Regional Coordinators**, two Deputy Directors
(Capital Region BOCES), a Director of AI Strategy and a Learning Design
Consultant (Oakland Schools), and a Director of Innovation (Tuscarora IU 11).
These are exactly the tier the lane was built for.

**Two dilutions, both real:**

1. **Job function.** `authorsCompanies` returns *everyone who works there*.
   Seven of 25 are marketing, communications, PR, graphic design, event
   planning, or IT infrastructure — a digital marketing specialist, a graphic
   designer, an event planner. Their posts are org promotion and will score
   near zero. **~28% structural waste, and it is paid-for waste** — every one
   gets scraped at $0.004 and scored on Opus.
2. **Topic — and this is the binding one.** Read the on-target roles again:
   Regional Coordinator **MTSS-B**, Regional Coordinator **RISE Elementary and
   Middle Math**, Regional Coordinator **School Health**, Assistant Director
   **Emergency Management & School Safety**, Deputy Director **NERIC**
   (information center), Director of **AI Strategy**. **A full-service regional
   agency does everything, and almost none of it is literacy.**

### 9c — `authorsCompanies` DOES compose with `searchQueries` (unlike `authorKeywords`)

Run `BRjcTBHk7WxjSCo2N`: 4 agencies **+** `searchQueries: ["literacy"]` →
**9 items**, dataset carrying `query.search`. It does not zero out. **This is
the design the lane wants: roster × topic**, and it is the single most useful
thing Phase 3 found.

**But it is not a clean AND, and the evidence is on the face of it.** Of the 9,
about 7 are attributable to the four agencies (Justin Bruno and Jenelle
Williams ×2 at Oakland Schools, Natalie Pruitt at Region 4 ESC, Jigar Patel at
Tuscarora IU 11, an Oakland Schools event manager). But **Michelle Slater
appears twice** — *"Occupational Therapist … Founder, Eye Learn Pro |
Healthcare Tech"* — who is plainly not employed by any of the four. And
`query.authorsCompany`, which the roster-only run emitted, is **absent from
every row here**.

So when both filters are supplied the company constraint is applied loosely, or
on some pages only. Precision is roughly **7/9**, far better than an unfiltered
topic search but not exact. **Do not describe this as an intersection.** It
needs its own measurement at larger n before any lane is built on it.

### 9d — the honest supply estimate, stated as an extrapolation

4 agencies produced **9 literacy-topic posts in a month** ≈ 2.25 per agency per
month. Against 553 agencies that is ~1,245/month ≈ **41/day raw** — a number
that would dwarf lane A.

**Do not believe that number, and do not put it in front of Derek.** It is an
extrapolation from **n=4**, and this project has been burned by exactly this
shape before (the `~84 eligible/day` that was two proxy predictions summed and
quoted as an outcome). Four specific reasons it is too high:

1. **The sample is biased upward.** Oakland Schools and Region 4 ESC are among
   the largest ESAs in the country (Region 4 alone: 201–500 employees, 1.2M
   students). AESA's 553 includes many tiny agencies. Two of the five Phase 2
   targets returned **zero**.
2. **~2 of 9 are leakage** (§9c), so the literacy count is inflated.
3. **Name-matching at scale is unsolved.** `authorsCompanies` takes *LinkedIn
   company names*, and the AESA roster carries legal names. "Oakland Schools"
   worked; nobody has tested how many of 553 resolve.
4. **Eligibility is unmeasured.** Raw posts are not eligible posts. That is
   Phase 4 and nothing here substitutes for it.

**The defensible claim is the qualitative one:** supply from this population is
real, abundant, 100% US, and reachable — and the binding constraint has moved
from "can we find them" (answered: yes) to "will their posts clear a
literacy-gated rubric" (unanswered).

### 9e — BUILD LANDMINE: `theoretical_max_records()` would trip B7 immediately

`apify_client.theoretical_max_records()` computes:

```python
sum(len(queries) * (overrides or {}).get("maxPosts", BASE_INPUT["maxPosts"])
    for _, queries, overrides in LANES)
```

A roster lane using `authorsCompanies` **with no `searchQueries`** has
`len(queries) == 0`, contributing **zero** to the ceiling. B7 would then trip on
the first record the lane returns — a breaker firing on a completely legitimate
configuration, which is the exact trap the derived ceiling was written to
remove.

The derivation assumes queries are the only thing that multiplies volume. A
roster lane breaks that assumption. **Whoever builds Phase 5 must fix the
derivation before adding the lane** — and note the existing comment says the
derived form is "structurally untrippable by any legitimate config change,"
which is true only for query-shaped lanes. Found by reading, not by running;
worth a test that appends a query-less lane and asserts the ceiling moves.

### 9f — recommendation

**Phase 3 passes on supply and raises one serious question on topic.**

Go to **Phase 4**, and design it around the thing that is actually uncertain:

- Score **~30 roster posts** live — deliberately mixed: some literacy-topic
  (from the combined filter), some the agency's general output (MTSS, math,
  safety, AI). The question is not "do these score" but **"where is the
  cliff"** — how far from literacy can a regional-agency post drift and still
  clear 45.
- **Read `F1_Reason`, not just totals.** It answers §8d′: does the scorer
  recognize "Oakland Schools" as a regional agency at F1 = 14, or miss it for
  lack of a type token?
- **Derek's eyeball on 10 headlines.** Five Regional Coordinators at a Texas
  ESC is a concrete thing to react to, and his answer may be that the
  non-literacy ones are fine to engage — which would be an F2/F4 positioning
  decision (`rubric-patcher`, Phase D of the 2026-07-27 plan), not a scraper
  question.

**If the literacy gate kills most of this supply, the lane is not the answer —
the rubric is**, and that is Derek's call rather than ours.

---

## 10. PHASE 4 RESULTS — the roster works. The rubric is what caps this lane.

Measured 2026-08-10, run
[31410796896](https://github.com/brentazcuna/huddleup-pipeline/actions/runs/31410796896),
33 posts, 3 batches, 0 batch failures. Estimated **$0.41** (the dry-run
heuristic errs high). Instrument: `score_roster_sample.py`, production's own
`map_record` + `score_batch`.

```
ACTION:  Skip 15 | Monitor 13 | Usually Engage 5
Clears the 45 floor: 5 of 33 (15.2%)
F1:  14 -> 11 rows | 7 -> 3 | 4 -> 11 | 0 -> 8
```

### 10a — Q1 ANSWERED: the no-token agency name IS recognized. §8d′ is refuted.

The worry was that "Oakland Schools" — a Michigan ISD whose name carries no
agency-type token — would be missed. It is not. Verbatim `F1_Reason`:

> *"Director of AI Strategy at Oakland Schools (**Oakland Schools is a Michigan
> ISD**) — director-level leadership at a regional/intermediate education
> agency, scores 14 per Patch 49."*

> *"Supervisor of Curriculum & Assessment at Oakland Schools (**a Michigan
> ISD/regional education service agency**) — leadership/curriculum role scored
> F1=14 per Patch 49."*

**Patch 49's functional test works, and the model supplies the world knowledge
the token list does not.** No rubric patch is needed for the naming question.
The COE/ACES concern in §6c and §8d′ should be considered closed unless
contrary evidence appears — and note this was settled by *reading the reasons*,
which is exactly why the instrument quotes them.

### 10b — but F1 is UNSTABLE on this population, and it is a real rubric gap

**Natalie Pruitt, same person, same employer, two posts, two different tiers**
— with explicitly contradictory reasoning:

> *"Regional Coordinator at Region 4 ESC … Coordinator role scored at the
> **instructional/coach tier (7)**, not the 14 leader tier."*

> *"Regional Coordinator at Region 4 ESC — a **leadership/coordinator role** at
> a regional education service agency (ESC), scored at the ISD/RESA/ESD/ESC
> tier **F1=14** per Patch 49."*

Across the sample, three Regional Coordinators scored 7 and three scored 14.
Patch 49 puts "director, coordinator, or equivalent" at 14 and an
*instructional coach* at 7 — and **"Regional Coordinator" sits exactly on that
seam.** It is the single most common title this population carries, so the
ambiguity is not an edge case here; it is the modal case.

**This is a well-evidenced `rubric-patcher` item.** It is worth 7 points on the
most common title in the lane, and 7 points is the difference between 38 and
45.

### 10c — the `experience[0]` proxy fails hardest on exactly this population

**Jenelle Williams is the most on-target author in the entire sample** —
*"Disciplinary Literacy Task Force Co-Chair, Literacy Consultant, and
Leadership and Continuous Improvement Specialist."* Her
`AUTHOR_CURRENT_COMPANY` resolved to **Grand Valley State University**, so she
scored **F1 = 4**, not 14.

The model saw the problem and said so:

> *"Concurrent companies **MAISA GELN and Oakland Schools** would sit at a
> higher regional/ISD tier (14) — ICP_Unverified set and both flagged per
> Patch 54."*

So `AUTHOR_CONCURRENT_COMPANIES` is doing its job; the *tier* still comes from
the primary, and `experience[0]` picked the university. `author_profile.py`'s
docstring predicted this precisely — **45.1% of authors hold more than one
current employer** — and this lane's population is disproportionately
multi-affiliated: agency staff who also teach at universities and sit on state
task forces (MAISA GELN is Michigan's literacy network).

**The stated proxy is behaving as documented. It is simply a worse fit here
than in lane A**, and that is a finding about the lane, not a defect in the
module.

### 10d — Q2 ANSWERED: the literacy cliff is structural, not marginal

F1 = 14 plus a typical F5 = 8 gives a **22-point floor**. Clearing 45 needs 23
more from F2 + F3 + F4, and F2/F4 are literacy-gated. Observed:

| Post topic (all genuine agency staff) | F2 | Total | ACTION |
|---|---|---|---|
| Literacy (Natalie Pruitt) | **20** | **50** | **Usually Engage** |
| MTSS-B (Catherine Landry) | 14 | 38 | Monitor |
| Elementary/middle math (Erica Gil) | 6 | 30 | Monitor |
| CS standards (Jigar Patel) | 0 | 28 | Monitor |
| School safety / emergency mgmt (Max Toliver ×2) | 0 | 25 | Monitor |
| School health (Brandy Bowlen) | 0 | 25 | Monitor |
| Finance & operations (Jorgannie Carter) | 0 | 25 | Monitor |
| Curriculum & Assessment (Steven Snead) | 0 | 22 | Skip |
| Regional information center / IT (Michelle Chank) | 0 | 22 | Skip |

**A regional-agency leader posting about anything other than literacy is
structurally incapable of clearing 45.** With F2 = 0 and F4 = 0 the ceiling is
~32 even with a perfect F3.

**MTSS is the sharpest data point.** It is named explicitly in the Drive KB's
own `Post_Quality_Screening_Criteria.md` as a HuddleUp sourcing area, it is one
of our own production queries, and an MTSS post from a Region 4 ESC coordinator
scored **38 — seven points short.**

### 10e — who actually cleared the floor, and why it is worse than 5/33

Of the 5 rows above 45:

| Author | Total | Genuine roster hit? |
|---|---|---|
| Natalie Pruitt, Region 4 ESC | 50 | ✅ **the only one** |
| Michelle Slater ×2, *Eye Learn Pro* | 55, 55 | ❌ §9c leakage — not agency staff |
| Jenelle Williams ×2, *Grand Valley State University* | 49, 49 | ⚠️ agency-affiliated, scored as a university consultant (§10c) |

**One genuine, correctly-tiered, eligible regional-agency post out of 33.**
Two of the five are the leakage author the combined filter let through, and two
are eligible *despite* their F1, not because of it.

### 10f — VERDICT: do not build lane B on current evidence

The sourcing question is answered and the answer is good: the roster is
enumerable, reachable, 100% US, and supplies ~5 posts/day from four agencies.
**None of that helps, because the rubric will not score what the roster
finds.**

The lane's yield is gated by a constraint that has nothing to do with sourcing:
**F2 + F4 are 40 of 80 points and literacy-gated, while regional service
agencies are multi-domain by definition.** That was Phase D of the 2026-07-27
execution plan, written ten months of pipeline-time ago and never resolved:

> *"If Derek wants non-literacy verticals as such … that is an F2/F4 rubric
> patch, i.e. a positioning decision about what HuddleUp sells, not a query
> change."*

**Phase 4 has now measured that plan's prediction and confirmed it**, on a real
population, with numbers. A pure accreditation post by a superintendent was
projected at ~43; an MTSS post by an ESC coordinator measured 38.

**Two things are worth doing regardless of whether the lane ever ships**, both
`rubric-patcher` items and both well-evidenced by this run:

1. **Resolve "Regional Coordinator" at 7 vs 14** (§10b). Modal title in this
   population, 7 points, currently decided by coin-flip.
2. **Decide whether a multi-affiliated author should tier on the *highest*
   concurrent employer rather than the primary** (§10c). The data to do it is
   already flagged in `AUTHOR_CONCURRENT_COMPANIES` and already surfaced in
   `F1_Reason`; nothing reads it.

**The question for Derek is not "should we add lane B."** It is: *do we want to
engage regional-agency leaders on MTSS, school safety, career pathways and
operations — the things they actually post about — or only on literacy?* If the
answer is only literacy, this population is small and lane A already reaches
the literacy half of it. If the answer is broader, that is an F2/F4 decision,
and lane B becomes worth building the moment it lands.

---

## 11. CORRECTION to §10d — F4 was right. I misread which factor was gating.

Written 2026-08-11 during the `rubric-patcher` run, from the **post text** in
`roster_report.raw.json` rather than the factor scores alone.

§10d said the literacy gate caps this population and presented F4 = 0 as
evidence. **That conflated two different factors.** F2 is the literacy gate.
F4 is a problem-signal test that says, in its own tier text, *"Does not need
to be literacy-specific."* Reading the posts F4 scored 0:

| Author | The actual post |
|---|---|
| Dr. Steven Snead, Oakland Schools | *"Hit that subscribe button!"* |
| Dr. Jorgannie Carter, Region 4 ESC | *"Learn more about how to become a Region 4 and/or OMNIA Partners vendor. #procurement #suppliers"* |
| Michelle K. Chank, Capital Region BOCES | RPI Alumni Association "Summer Sendoff" welcome event |
| Max Toliver Jr., Region 4 ESC | CPR / Stop the Bleed training recap — *"It was an honor to partner with…"* |
| Brandy Bowlen, Region 4 ESC | *"Well said!! I'm so proud… transportation team… completing their CPR certification"* |
| Catherine Landry, Region 4 ESC (F4=6) | *"5 days, 300 miles driven… WHAT A GREAT WEEK!!!!!"* |
| Erica Gil, Region 4 ESC (F4=6) | *"I'm excited to announce that beginning Monday, I'll be joining…"* — a job announcement |

**F4 = 0 is correct on every one of these.** They are celebratory recaps,
a procurement advert, an alumni mixer, and a subscribe prompt. F4 did not
reject them for not being about literacy; it recorded that they contain no
problem to engage. Across all 33 rows only three have `F3 >= 7` with `F4 <= 6`,
and reading them, at most one (Jigar Patel's CS-standards keynote, which does
gesture at rural districts being left out) is arguable. That is judgment
noise, not a rule gap.

**So the finding inverts.** The lane's supply is not "substantive non-literacy
professional content unfairly gated by a literacy rubric." It is
**mostly low-substance organizational content** — celebration, promotion,
announcements. A full-service regional agency posts like an institution,
because much of what its staff post *is* institutional.

**What survives from §10:** the F1 instability (§10b) — strengthened, see §12
— and the `experience[0]` proxy mismatch (§10c). **What does not survive:**
the claim that F2/F4 unfairly cap this population, and with it the §10f
framing that the lane is waiting on an F2/F4 positioning decision. **The
positioning question is still worth asking Derek, but this run is not evidence
for it.**

**The lesson, and it is the same one this file keeps recording.** §10d reasoned
from a column of numbers and produced a tidy causal story that fit them. The
posts were one field away the whole time, in a file the instrument had already
written. **Read the artifact, not the aggregate** — the instrument was built
to quote `F4_Reason` verbatim for exactly this reason, and §10d still managed
to summarize past it.

## 12. The F1 coordinator instability — the one real defect this run found

Strengthened by re-reading the raw scores. **Two rows carry the byte-identical
headline `"Regional Coordinator, Region 4 ESC"` and were scored F1 = 7 and
F1 = 14.** Same person, same employer, same string. That is not a judgment
difference; it is the same input producing two outputs.

| F1 | Headline |
|---|---|
| **7** | Regional Coordinator, Region 4 ESC |
| **14** | Regional Coordinator, Region 4 ESC |
| 7 | Regional Coordinator - MTSS-B |
| 7 | Regional Coordinator – RISE Elementary and Middle Math |
| 14 | Regional Coordinator- School Health at Region 4 ESC |
| 14 | Regional Coordinator @ Region 4 ESC \| District Advancement Champion |
| 0 | Managing Program Coordinator II - Student Services |

The visible pattern: coordinators of an **instructional** programme (MTSS,
math) draw 7; coordinators of a non-instructional domain (school health) or
with extra leadership signal draw 14. Patch 49 names "director, **coordinator**,
or equivalent" at 14 and "instructional coach" at 7 — so a coordinator *of
instruction* sits precisely on that seam, and "same leadership-level bar as
ISD/RESA leader" invites re-litigating it per post.

**It is material, not cosmetic.** Natalie Pruitt's literacy post — the single
best post this lane produced — scored **50 at F1 = 14**. At F1 = 7 it is **43**,
which lands in the Patch 16 tiebreaker zone and **rounds down to Monitor**.
The ambiguity is exactly the difference between engaging and not engaging on
the one post that worked.

---

## 13. The `experience[0]` proxy — the CODE IS CORRECT. This is a Patch 54 question.

Investigated 2026-08-11. **Nothing in `src/author_profile.py` needs fixing**, and
the evidence is the mapped record for the triggering author:

```
HEADLINE:    Disciplinary Literacy Task Force Co-Chair, Literacy Consultant,
             and Leadership and Continuous Improvement Specialist
PRIMARY:     Grand Valley State University
CONCURRENT:  MAISA GELN, Oakland Schools
GAPS:        author lists more than one current position
```

**Every current employer was extracted, the gap flag fired, and all of it
reached the model** (Patches 52/53/54 ship the 15-key contract). The module is
doing exactly what its docstring promises. "The primary employer" is simply not
a well-defined concept for this person — which that docstring already says:
**45.1% of authors hold more than one current employer**, and picking "the first
entry tagged Present" was considered and rejected because 50.7% have more than
one of those too.

**So the fix cannot live in the extractor**, and `author_profile.py` forbids it
explicitly: *"Tiering, ICP_Unverified, 'is this a school district', any keyword
list of org types — none of that belongs in this module… a design regression,
not a feature."* Choosing among employers requires knowing the tier ladder. That
lives in the rubric.

### 13a — measured: it DOES change ACTION, reproducibly

Substituting the agency tier for the primary on the affected rows, across all
three runs:

| Run | Actions that would flip |
|---|---|
| baseline v54 | 1 — Jenelle Williams 37 → 47 |
| control v54 | 1 — Jenelle Williams 37 → 47 |
| patched v55 | 2 — Jenelle Williams 43 → 53 and 35 → 45 |

**Reproduced in all three independent runs, so it is not noise.** This is a real
defect with a real cost: the most on-target author the lane found is scored as a
university consultant and loses `Usually Engage`.

### 13b — measured: the false-positive risk is far smaller than it looks

Of 33 rows, **16 (48%)** hold multiple current employers — corroborating the
45.1% in the docstring. Four have an institutional-looking concurrent employer
and a non-institutional primary:

| Author | Primary | Concurrent |
|---|---|---|
| Meghan Warren | **VENT Fitness** | Capital Region BOCES |
| Michelle Slater ×2 | **Eye Learn Pro** (healthcare tech) | Capital Region BOCES |
| Kimberly D. Parrott | Houston Christian University | Region IV ESC |

A naive "score the highest employer" rule promotes a fitness-company employee
and a healthcare-tech founder to the regional-agency tier. **But none of them
changes an ACTION** — their posts fail on content regardless. **F1 is 14 of 80;
it can only flip a post already close on content.** The false positives are
absorbed by the factors that actually decide eligibility.

**And my own detector reproduced the §6c naming gap:** the regex above misses
"Oakland Schools" — no type token — so it did not flag the one true positive it
was written to find. Jenelle Williams was found by hand. A rule written on that
regex would have shipped with the same blind spot.

### 13c — the design that falls out, and why it is safe by construction

**Do not take the max tier and stop there.** Instead: on a concurrent-employer
conflict, score F1 on the **highest-tiering current employer**, and leave
Patch 54's `ICP_Unverified = Yes` untouched — so **Patch 30 caps the result at
`Usually Engage`**. No row can reach `Engage` through this path.

That cap does the safety work for free. Michelle Slater would rise 55 → 65 and
**still land on `Usually Engage`** — her outcome does not change at all. Jenelle
Williams reaches `Usually Engage`, which is the intended effect. The rule can
only move rows *into* the eligible band, never past it.

It also honours the module boundary: the code keeps reporting facts, and the
model does the tiering.

### 13d — what this changes about Patch 54, stated plainly

Patch 54 decided a concurrent-employer conflict **never** changes a factor
score — *"a human should confirm which hat this author was wearing."* That was
right for a workflow with a human in it. **Under full automation the flag
reaches nobody**, so the conflict currently resolves silently in whichever
direction `experience[0]` happens to point. Patch 56 would replace "flag it" with
"resolve it upward, capped."

### 13e — NOT PATCHED YET, and the gate is representativeness

Class 3, and the population is **~48% of all authors** — this is not a narrow
rule. The 33-row sample is deliberately enriched for agency staff, so its
benefit-to-cost ratio (1 real gain, 0 outcome-changing false positives) **does
not transfer to production**. Required before writing Patch 56: a
production-representative stratified rescore. `rescore_sample.py` already
does exactly this shape and was built for this exact field.

### 13f — PRODUCTION SIZING: the rule would mostly promote consultants. Do not ship it.

Run [31434967338](https://github.com/brentazcuna/huddleup-pipeline/actions/runs/31434967338),
**free**, against dataset `ZCnLAn19TGz0qr1Gc` — 383 items from a real daily
cycle, 2026-08-03, production queries under code 67.

```
rows examined                                     339
authors with MORE THAN ONE current position       154   (45.4%)
institutional CONCURRENT, non-institutional PRIMARY 20   (5.9%, a FLOOR)
```

**45.4% independently reproduces `author_profile.py`'s measured 45.1%** on a
different sample — the docstring's figure holds.

The affected population is **~6% of production rows**, far more tractable than
the enriched roster sample's 12%. But the composition is what matters, and it
is the opposite of the roster sample's:

| Author | Primary | Institutional concurrent |
|---|---|---|
| **Rob Mitchell** | **Mitchell Structured Literacy** | Bucks County Intermediate Unit |
| Kelly Maxwell | **Elevating Fluency** | Blaine County School District No. 61 |
| John Collins Ed.D | Southwest Baptist University | MVBT School District |
| karen maas | SNHU's Global Education Movement | Gilbert Public Schools, + 2 |

**These are consultants and vendors with a district affiliation, not ICP whose
employers came back in the wrong order.** Rob Mitchell is decisive: he is the
independent Wilson Dyslexia Therapist from §6e whose four rows inflated the
F1≈14 tier's apparent conversion rate in the first place. Promoting him to
agency-leader tier would be wrong — and he already reaches `Engage` on content
without any help from F1.

**So the roster sample's benefit-to-cost ratio did not transfer, exactly as
§13e warned it might not.** In the enriched sample the rule recovered one real
ICP and harmed nobody. In production it would promote a handful of consultants
to the tier reserved for district and agency leadership, corrupting the one
factor that encodes "this is our buyer."

**Recommendation: do NOT ship Patch 56 as designed.** The `max(current
employers)` rule is wrong for the population it actually meets.

**What remains defensible, for a later session with Derek's input:** the
tension is real — Jenelle Williams genuinely loses `Usually Engage` — but the
discriminator is *which role the post is written from*, and that is a judgment,
not a lookup. A rule that asks the model to make that judgment explicitly and
record it in `F1_Reason` is writable; a rule that mechanically takes the
highest tier is not. That is a bigger change than this thread should make on
its own evidence.

**Cost of finding this out: $0.00.** The sizing pass scores nothing.
