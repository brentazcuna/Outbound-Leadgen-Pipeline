# LinkedIn post sourcing at scale — primary-source research

**Written 2026-08-11.** Desk research only. **No Apify actor was run, no billed
API call was made, no config was edited.** Every external claim carries a URL and
the date of the source or the date I read it. Every internal claim is quoted from
a repo document with the date that document stamped on it.

**Companions, read first if you have not:**
`docs/keyword_effectiveness_2026-08-09.md` (the measured per-keyword study),
`docs/architecture_review_measurements.md` (the measured funnel),
`docs/apify_capability_map.md` (the scraper capability map),
`docs/lane_b_resa_isd_plan_2026-08-10.md` (the roster experiment and its verdict).

**Provenance discipline.** Marked `[PRIMARY]` = read from the owner of the claim
(LinkedIn help/product pages, Apify actor input schemas fetched live, vendor
first-party docs). `[OURS]` = measured by this project, with the repo citation.
`[UNVERIFIED]` = I could only reach a secondary write-up and could not follow it
back to the owner.

---

## 1. Summary — the five highest-leverage findings

### 1. The scraper exposes LinkedIn's native post-search filter set and nothing more — and neither has a geography filter.

`[PRIMARY]` LinkedIn's own help page for post search lists exactly these filters:
*Sort by, Date posted, Content type, From member, From company, Posted by,
Mentioning member, Mentioning company, Author industry, Author company*
([LinkedIn Help — Search for member posts](https://www.linkedin.com/help/linkedin/answer/a526104), read 2026-08-11).

`[PRIMARY]` `harvestapi/linkedin-post-search`'s live input schema (fetched via the
Apify actor-details API, 2026-08-11, 24 fields) maps onto that list essentially
one-to-one: `sortBy`, `postedLimit`/`postedLimitDate`, `contentType`,
`authorUrls`, `authorsCompanies`, `mentioningMember`, `mentioningCompany`,
`authorsIndustryId`, `authorKeywords`.

**Consequence:** there is no unused capability hiding in the actor that would let
us filter to US authors. `docs/keyword_candidates_research_2026-08-11.md` reached
this conclusion from the schema alone; this research confirms *why* — the actor
cannot offer a geography filter because **LinkedIn's post search does not have
one to expose**. `Non-US author, no US district scope` is the modal kill on 13 of
the 18 productive keywords `[OURS, keyword_effectiveness_2026-08-09.md]`, and it
is structurally unreachable from the post-search surface.

### 2. The geography filter DOES exist — one layer up, on profile search. This is the untried architecture.

`[PRIMARY]` `harvestapi/linkedin-profile-search` (schema fetched 2026-08-11) has
`locations`, **`excludeLocations`**, `industryIds`, `currentJobTitles`,
`seniorityLevelIds`, `functionIds` (7 = Education), `companyHeadcount`, and
**`recentlyPostedOnLinkedIn` — "Filter Profiles to only those who have posted on
LinkedIn in the last 30 days."**

That last field is LinkedIn's Sales Navigator *LinkedIn Activity* spotlight
exposed through a cookieless scraper `[PRIMARY]`
([Spotlights for Sales Navigator](https://www.linkedin.com/help/sales-navigator/answer/a105146), read 2026-08-11).

So a **roster-by-attribute lane** is buildable: search *people* who are
(US) × (K-12 education industry) × (literacy/instruction job titles) × (posted in
the last 30 days), then pull their posts. Cost of the roster step is $0.10 per
search page of 25 short profiles = **$0.004/profile, one-time-ish**; posts then
come from `harvestapi/linkedin-profile-posts` at **$0.002/post with no profile
enrichment event** — literally **half** our current $0.004/post, because the
author is already known.

**This is NOT what lane B tested.** Lane B was roster-by-*organization* (AESA
agency names into `authorsCompanies`) and it failed on topic/rubric fit, not on
geography — that lane measured **100% US** `[OURS, lane_b §9b]`. Roster-by-attribute
is a different instrument aimed at a different defect.

### 3. Boolean is officially supported, is passed through to LinkedIn, and has an undisclosed operator cap on the tier we are almost certainly on.

`[PRIMARY]` LinkedIn documents `AND`, `OR`, `NOT`, `"quoted phrases"` and
`(parentheses)`, all operators uppercase
([Use Boolean search on LinkedIn](https://www.linkedin.com/help/linkedin/answer/a524335), read 2026-08-11).
**Explicitly not supported:** braces, square brackets, angle brackets, `*`
wildcards; `+`/`-` "may appear to work in some cases" but "are not officially
supported."

`[PRIMARY]` The pass-through is confirmed by the vendor: HarvestAPI's
profile-search schema describes `searchQuery` as *"supports search operators"*
and **links directly to that LinkedIn help page**, and the post-search README says
*"The Actor supports Boolean search operators."*

`[OURS]` Verified end-to-end 2026-08-11: `#scienceofreading OR #structuredliteracy`
returned 50 against 43 and 18 for the terms alone — a real union
(`src/apify_client.py:212-214`); `Fundations AND district` returns a *different*
population, 32 of 37 sole-source, not a subset of bare `Fundations`.

**The catch:** `[PRIMARY]` LinkedIn caps the *number* of Boolean operators on
free search and does not say what the cap is; Sales Navigator is ~15, Recruiter is
unlimited ([Boolean Query Limitations](https://www.linkedin.com/help/linkedin/answer/a524411/boolean-query-limitations), read 2026-08-11).
A cookieless scraper is logged-out, i.e. at or below "free". **Do not design a
query that stacks many operators; the failure mode is silent truncation, not an
error.**

### 4. Hashtag feeds are dead as a surface. Our hashtag queries survive only because they are literal string matches.

`[UNVERIFIED as to exact date]` LinkedIn removed hashtag *following* and the
`/feed/hashtag/<tag>` page around **October 2024 – early 2025**; LinkedIn's feed
product lead is quoted saying hashtags are *"a nice to have, not a need to have"*
(July 2025). I could not reach a LinkedIn-owned announcement — the trail runs
through [Sprout Social](https://sproutsocial.com/insights/linkedin-hashtags/) and
[Digital Information World](https://www.digitalinformationworld.com/2025/07/linkedin-plans-to-remove-hashtag-feed.html),
and PhantomBuster's first-party blog repeats it
([PhantomBuster](https://phantombuster.com/blog/social-selling/how-to-follow-hashtags-on-linkedin/), read 2026-08-11).
`[OURS]` A direct fetch of the hashtag feed on 2026-08-11 returned a login wall
(`docs/keyword_candidates_research_2026-08-11.md`).

**So:** `#scienceofreading` is our single best query — ~20 of ~82 eligible
posts/week `[OURS, 08-09 study]` — and it works because authors still *type* the
string, not because a hashtag surface exists. There is no hashtag channel to
expand into, and no follower count is obtainable to rank candidate tags.

### 5. Commenter/reactor mining is the one high-yield practitioner technique that is cheap, fully compatible, and completely untried here.

`[PRIMARY]` `harvestapi/linkedin-post-comments` ($0.002/comment) and
`harvestapi/linkedin-post-reactions` ($0.002/reaction) both take post URLs and
return **the engager's profile**, with optional profile enrichment
(schemas/pricing read 2026-08-11). PhantomBuster names the same technique as its
recommended *replacement* for hashtag tracking `[PRIMARY, vendor first-party]`.

It does not directly produce posts — it produces **ICP humans**, which is exactly
the input finding #2's author lane needs. The two compose: mine the commenters on
our own best-performing target posts, filter them through profile search, feed the
survivors to `authorUrls`.

---

## 2. What LinkedIn search actually supports

### 2.1 Boolean operators — the deprecation status

| Operator | Officially supported? | Source |
|---|---|---|
| `AND`, `OR`, `NOT` (uppercase) | **Yes** | [a524335](https://www.linkedin.com/help/linkedin/answer/a524335) |
| `"exact phrase"` (straight quotes only) | **Yes** | a524335 |
| `(parentheses)` for grouping | **Yes** | a524335 |
| `+` / `-` | **No — "not officially supported"**, may appear to work | a524335 |
| `*` wildcard | **No** | a524335 |
| `{}`, `[]`, `<>` | **No** | a524335 |
| Curly/smart quotes | **No** | [Sales Nav a168061](https://www.linkedin.com/help/sales-navigator/answer/a168061) |

**On "LinkedIn deprecated some Boolean operators" — the honest answer is that
there is no dated LinkedIn deprecation announcement I could find, and the sources
conflict.**

- The only *documented* deprecation is `+`/`-`, stated as a standing fact with no
  date `[PRIMARY, a524335]`.
- The widely-cited "Boolean is dead on LinkedIn" claim traces back to Irina
  Shamaeva (a sourcing practitioner, primary for her own claim), **dated
  2016-11-04**, asserting `OR`/`NOT` were being pulled from premium accounts
  ([post](https://www.linkedin.com/pulse/boolean-search-dead-linkedin-only-irina-shamaeva)).
  Her evidence is a screenshot of an in-product alert; there is no LinkedIn
  announcement attached. **That claim is ten years old and is contradicted by
  LinkedIn's current help page**, which documents all three operators as working.
  Treat "Boolean was deprecated" as folklore.
- What *is* current and documented is a **quantitative** restriction, not a
  removal: free search accepts "a limited number of Boolean operators"
  (unspecified), Sales Navigator ~15, Recruiter unlimited — stated by LinkedIn as
  being partly "to secure our members by deterring profile scraping"
  `[PRIMARY, a524411]`.

**Content search specifically: LinkedIn's help pages never say whether Boolean
applies to post/content search.** a524335 presents Boolean as universal;
a168061 scopes it to "the keyword field in Recruiter and LinkedIn.com" and
Company/title/keyword in Sales Navigator. **Neither page mentions post search.**
The only evidence that Boolean works on *content* search is `[OURS]` — the
measured `OR` union and `AND` differential above, plus the actor vendor's own
README claim. **Say "measured to work", not "documented to work".**

### 2.2 Post-search filters

`[PRIMARY]` Full documented filter list, LinkedIn Help
[a526104](https://www.linkedin.com/help/linkedin/answer/a526104) (read
2026-08-11): **Sort by, Date posted, Content type, From member, From company,
Posted by, Mentioning member, Mentioning company, Author industry, Author
company.** The help page names the filters but does not enumerate each one's
options.

`[PRIMARY]` Options, from LinkedIn's product blog
([Tuesday Tip: Search Posts and Articles by Most Recent or Relevance](https://www.linkedin.com/blog/member/product/tuesday-tip-search-posts-and-articles-by-most-recent-or-relevance))
and the help corpus: **Sort by** = most recent / most relevant, toggleable;
**Date posted** = any time / past 24 hours / past week / past month.

**Note what is absent: no location, no country, no language filter on post
search.** This is the structural fact behind finding #1.

### 2.3 Sales Navigator

`[PRIMARY]` Sales Navigator has **no post/content search category**. Its search
is Lead search and Account search
([Search in Sales Navigator, a106027](https://www.linkedin.com/help/sales-navigator/answer/a106027)).
The post-adjacent capability is a **people filter**: the *LinkedIn Activity*
spotlight, "posted on LinkedIn in the past 30 days"
([Spotlights, a105146](https://www.linkedin.com/help/sales-navigator/answer/a105146)).
LinkedIn also records that the older **"Posted Content" filter in lead search is
no longer available** and recommends the "Posted on LinkedIn" filter instead — a
real, dated-by-implication deprecation, and the one people usually mean when they
say Sales Navigator lost content search.

**Relevance to us:** Sales Navigator is not a sourcing surface for posts. But the
spotlight it *does* offer is exactly the `recentlyPostedOnLinkedIn` field on the
profile-search actor — so we can have the useful half without the seat licence.

### 2.4 LinkedIn's official APIs

`[PRIMARY]` There is no public content-search API. The Community Management API
retrieves *your own organization's* posts, comments and reactions, gated on
`r_organization_social`; `r_member_social` is a **closed permission not accepting
access requests**
([Community Management overview](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/community-management-overview),
[Posts API](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api)).
The [API Terms of Use](https://www.linkedin.com/legal/l/api-terms-of-use)
additionally forbid redistributing member social activity to third parties.

**Conclusion: the scraper layer is not a shortcut around an API we could have
used. There is no such API.** Any change here stays in the scraper layer.

---

## 3. What the scraper layer exposes

All schemas below were **fetched live from the Apify actor-details API on
2026-08-11**. Nothing was run.

### 3.1 `harvestapi/linkedin-post-search` — what we use today

Actor `buIWk2uOUzTmcLsuB`. 22,579 total / 5,081 monthly users, 99.6% success,
rating 4.95 (44). Last modified 2026-07-29. **24 input fields.**

| Field | Type | Used by us? | Notes |
|---|---|---|---|
| `searchQueries` | array | ✅ 18 queries | "The same query as you would use in the LinkedIn search bar" |
| `maxPosts` | integer | ✅ 20 | per query; 0 = all. `[OURS]` not binding — top keyword is ~6.4/day |
| `postedLimit` | enum | ✅ `24h` | any/1h/24h/week/month/3months/6months/year |
| `postedLimitDate` | string | ❌ | exact ISO or epoch-ms cutoff |
| `sortBy` | enum | ✅ `date` | relevance \| date |
| `authorUrls` | array | ❌ | profile **or** company URLs. `[OURS]` works, incl. `/school/` pages (lane_b §8b) |
| `authorsCompanies` | array | ❌ | LinkedIn *company names*, returns employees. `[OURS]` works; **`maxPosts` is a GLOBAL cap here, not per-company** (lane_b §9a) |
| `mentioningMember` / `mentioningCompany` | array | ❌ | only route to catch mentions of HuddleUp/Derek |
| `contentType` | enum | ❌ | all/videos/images/jobs/live_videos/documents/collaborative_articles |
| `authorsIndustryId` | array | ✅ `["67"]` | [industry code list](https://github.com/HarvestAPI/linkedin-industry-codes-v2) |
| `authorKeywords` | **string** | ❌ | schema says headline/job-title match. `[OURS]` **mutually exclusive with `searchQueries` — supplying both returns 0** (lane_b §7a). Standalone it does not filter as documented. Dead end. |
| `profileScraperMode` | enum | ✅ `main` | short \| main. `[OURS]` `short` drops headline, followers **and location** — would break the US filter (apify_capability_map finding D) |
| `startPage` / `scrapePages` | integer | ❌ | **100 posts per page**, independent of `maxPosts`. Untested depth lever. |
| `scrapeReactions` / `maxReactions` / `reactionsProfileScraperMode` | — | ❌ | $0.002/reaction |
| `scrapeComments` / `maxComments` / `commentsPostedLimit` / `commentsProfileScraperMode` | — | ❌ | $0.002/comment |
| `postNestedReactions` / `postNestedComments` | boolean | ❌ | vendor marks legacy, not recommended |

**No `location`, no `authorLocation`, no `language`, no engagement-threshold
field.** That is the whole surface.

**Pricing (BRONZE, our tier):** Actor start $0.00005; Post $0.002; Main profile
$0.002; Full profile $0.004; Reaction $0.002; Comment $0.002; **0-result query
$0.001**. `[OURS]` reconciles to the cent against run history
(apify_capability_map §1). Effective **$0.004/post** in our configuration.

### 3.2 `harvestapi/linkedin-profile-search` — the untried instrument

Actor `M2FMdjRVeF1HPGFcc`. 35,686 total / 5,359 monthly users, 98.7% success,
4.8 (88). **41 input fields.** The ones that matter here:

| Field | Type | Why it matters |
|---|---|---|
| `locations` | array | **The geography filter that does not exist on post search.** Vendor warns LinkedIn mis-resolves ambiguous strings ("UK" → Ukraine); use "United States" |
| `excludeLocations` | array | negative geography |
| `industryIds` | array | same code list as post search — code 67 |
| `currentJobTitles` / `pastJobTitles` | array | e.g. "Literacy Coach", "Director of Curriculum" |
| `excludeCurrentJobTitles` | array | drop the marketing/comms dilution lane B measured at ~28% |
| `seniorityLevelIds` | enum array | 220 Director, 300 VP, 310 CXO, … |
| `functionIds` | enum array | **7 = Education** |
| `companyHeadcount` | enum array | proxy for district size |
| **`recentlyPostedOnLinkedIn`** | boolean | **"posted on LinkedIn in the last 30 days"** — the Sales Nav spotlight |
| `recentlyChangedJobs` | boolean | 90-day job change |
| `searchQuery` | string | fuzzy; **"supports search operators"**, links to LinkedIn's Boolean help page |
| `autoQuerySegmentation` + `autoQuerySegmentationTargetCountries` | — | vendor's documented workaround for LinkedIn's search-result ceiling: split a broad query by country → state → seniority → industry. `US` is an available target |
| `takePages` / `startPage` | integer | **25 profiles per page** |
| `profileDeduplicationMode` + `mongoDbConnectionString` | — | cross-run dedup, needs an external MongoDB. **Not compatible with our stack as-is** |

**Pricing (BRONZE):** *Search page results* **$0.10 per page of up to 25 short
profiles** ( = $0.004/profile); *Full profile* $0.004; *Full profile + email*
$0.01. **No per-post charge — this actor returns people, not posts.**

### 3.3 `harvestapi/linkedin-profile-posts` — the cheap author lane

Actor `A3cAPGpwBEG8RJwse`. 29,352 total / 7,763 monthly users, **99.9% success**.

| Field | Notes |
|---|---|
| `targetUrls` | profile **or** company URLs, **or post/activity URLs** |
| `maxPosts` | per input (overrides pagination); 0 = all |
| `postedLimit` / `postedLimitDate` | same buckets as post search |
| `includeQuotePosts` / `includeReposts` | **can exclude reposts** — post search cannot |
| `contextCountry` | `any/US/GB/DE/FR` — "affects the content you see"; **this is a request-context locale, NOT an author-location filter. Do not confuse the two.** |
| `scrapeReactions` / `scrapeComments` + limits | $0.002 each |

**Pricing:** Post **$0.002**, Actor start $0.00005, 0-result query $0.001.
**There is no profile-enrichment event** — so a post sourced this way costs
**half** what the same post costs through post search. The author fields we score
on (`AUTHOR_LOCATION`, `AUTHOR_FOLLOWERS`, `AUTHOR_HEADLINE`,
`author.experience`) would have to come from the roster step instead — **this is
an unvalidated assumption and is listed as open question H5 in §5.**

### 3.4 Engager actors (commenter/reactor mining)

| Actor | Input | Output | Price (BRONZE) |
|---|---|---|---|
| `harvestapi/linkedin-post-comments` | post URLs, `postedLimit`, `scrapeReplies`, `profileScraperMode` | commenters + comment text | $0.002/comment; +$0.002 main profile, +$0.004 full |
| `harvestapi/linkedin-post-reactions` | post URLs, `reactionTypeFilter`, `maxItems` | reactors | $0.002/reaction; +$0.002/+$0.004 profile |
| `scraping_solutions/linkedin-posts-engagers-…` | post URLs, `type` | likers + commenters | $0.0014/result |
| `atomus/linkedin-reactions-scraper-pro` | `postUrls`, **`headlineKeywords`**, `excludeCompanies` | reactors, headline-filtered actor-side | $0.004/result |

`atomus`'s `headlineKeywords` is notable: it is an **actor-side** filter, so it
does not inherit the `authorKeywords` mutual-exclusion defect. Unverified by us.

### 3.5 Non-Apify vendors

| Vendor | Post search? | Filters | Notes |
|---|---|---|---|
| **Unipile** | **Yes** — `POST /api/v1/linkedin/search` with `POSTS` category | `keywords`, `date_posted`, `sort_by`, `content_type`, `author` | `[PRIMARY]` [developer.unipile.com/docs/linkedin-search](https://developer.unipile.com/docs/linkedin-search.md). **Requires a connected LinkedIn account (`account_id`)** and runs on Classic. Its docs point at "LinkedIn limitations about this endpoint." **This is account-risk sourcing, unlike Apify's cookieless path** — and it would run against Brent's testing account, which is already at 25 posts/day. |
| **PhantomBuster** | Indirect — *LinkedIn Search Export* takes search URLs/keywords; *Post Commenters/Likers Export* takes post URLs | per-phantom | `[PRIMARY]` [support.phantombuster.com](https://support.phantombuster.com/hc/en-us/articles/26971046527762-How-to-Use-the-LinkedIn-Search-Export). Cookie/session based. |
| **Bright Data** | Posts scraper/dataset; discovery documented as **"discover posts by company or profile"** | dataset-level filters by geography/timeframe/field, post-hoc | `[PRIMARY]` [docs.brightdata.com/datasets/scrapers/linkedin/introduction](https://docs.brightdata.com/datasets/scrapers/linkedin/introduction), read 2026-08-11. **No keyword-discovery method is documented for posts**; pricing stated only as "pay per successful record", no rate published. `docs.brightdata.com/datasets/linkedin` 404s. |
| **HarvestAPI** | see above | — | The Apify actor *is* the first-party product surface. |

**Bright Data is the only vendor whose dataset offers post-hoc geography
filtering — but its documented post discovery is by company/profile, i.e. the
same roster shape as finding #2, with an undisclosed price.** Not obviously
better than the Apify path and much harder to price.

---

## 4. Technique catalog

### 4.1 Keyword / topic search into an unbounded population

**What it requires:** a query list; `searchQueries` + `authorsIndustryId`.
Cost `[OURS]` ~$0.35/cycle at the 24h window (derek_update 2026-08-08).

**Verdict: ALREADY TRIED — this is lane A, and it is measured to the keyword.**
- 18 live queries after P81/P83/P84 (`src/apify_client.py`).
- `[OURS]` ~272 distinct posts/week, ~30% qualified rate, ~82 eligible/week;
  `#scienceofreading` alone is ~20 of those 82 (08-09 study).
- `[OURS]` Cross-keyword overlap is only **15.3%** — keywords find *different*
  posts, so the list is additive, not redundant. That is the argument for
  *adding* strings rather than re-wording.
- `[OURS]` **The measurement instrument is unreliable and this is the single most
  important caveat in this document.** The actor intermittently returns zero rows
  for an individual query while the run SUCCEEDS. It deleted two working queries
  (`literacy coaching`, `district professional learning`, ~9-11 eligible/week
  between them) before P83/P84 caught it. **Within-run replicates are correlated
  and prove nothing** — repetition only counts across runs separated in time
  (`src/apify_client.py:321-334`). P82's `scrape_lane()` retry mitigates it in
  production.

### 4.2 Boolean query construction (`OR` unions, `AND` intersections)

**What it requires:** nothing new. Passed through to LinkedIn.

**Verdict: ALREADY TRIED, with a sharp measured lesson.**
- `[OURS]` `OR` genuinely unions (50 vs 43/18). `Fundations AND district`
  retrieves a **different population** — 37 posts, 75.7% US, 9 eligible, stable
  across four runs, 32/37 sole-source.
- `[OURS]` **But `AND district` as a US proxy failed 1-for-6.** Four variants
  returned 0; `career pathways students AND district` returned 10 posts at 90% US
  and 100% sole-source and **0 eligible**. *High US share and high sole-source
  were both present on the query that yielded nothing.* **Eligibility is the only
  acceptable test of a query.**
- `[PRIMARY]` New constraint this research adds: **there is an undisclosed cap on
  operator count for logged-out/free search.** Keep queries to one or two
  operators. A long `(a OR b OR c OR d) AND (e OR f)` string is exactly the shape
  that will silently truncate.

### 4.3 Author-list / roster sourcing, by ORGANIZATION

**What it requires:** a list of org names or LinkedIn URLs; `authorsCompanies` or
`authorUrls`. Cost `[OURS]` ~$0.004/post.

**Verdict: ALREADY TRIED — mechanism works, lane rejected on yield.**
- `[OURS]` `authorsCompanies` returns **humans, not org accounts** — 25/25
  individual profiles, **25/25 US** (lane_b §9b). `authorUrls` works including
  `/school/` pages. It **composes with `searchQueries`**, unlike `authorKeywords`
  — though loosely: precision ~7/9, and `query.authorsCompany` disappears from
  the output when both are supplied (§9c).
- `[OURS]` **`maxPosts` is a GLOBAL cap for `authorsCompanies`, not per-company**
  (§9a) — an easy way to mis-measure supply by ~8x.
- `[OURS]` **Verdict was: do not build.** One genuine, correctly-tiered, eligible
  post out of 33. Not a sourcing failure — the supply is largely low-substance
  institutional content (a procurement advert, an alumni mixer, CPR training
  recaps), which F4 scored 0 **correctly** (§11). Two structural dilutions:
  ~28% of a full-service agency's staff are marketing/comms/IT, and a regional
  agency's work is mostly not literacy.
- **The blocker is an F2/F4 positioning decision for Derek, not a query change.**

### 4.4 Author-list sourcing, by ATTRIBUTE (profile search → author lane)

**What it requires:** `harvestapi/linkedin-profile-search` for the roster
($0.004/profile) + `harvestapi/linkedin-profile-posts` or `authorUrls` for the
posts ($0.002/post). No new credentials — same Apify token.

**Verdict: NOT TRIED — APPLICABLE. This is the strongest untried option.**

Why it is not a repeat of §4.3: lane B rostered by *organization* and inherited
the organization's whole staff and whole subject matter. Rostering by *attribute*
selects the person directly — `locations: ["United States"]` ×
`industryIds: [67]` × `functionIds: [7]` × `currentJobTitles: [...literacy
roles...]` × `recentlyPostedOnLinkedIn: true`. Both of lane B's measured
dilutions are addressable at the roster step (`excludeCurrentJobTitles` for the
marketing 28%; job-title selection for the topic mismatch).

Why it attacks the actual defect: `[OURS]` the modal kill is non-US authorship on
13 of 18 productive keywords, and `[PRIMARY]` no post-search filter can touch it.
This is the only mechanism found in this research that can.

**Honest counter-arguments, stated because this project has been burned by
enthusiastic extrapolation:**
1. A roster is a *stock*, not a *flow*. It goes stale; `recentlyPostedOnLinkedIn`
   is a 30-day window, so refreshes have a real recurring cost.
2. `[OURS]` Lane B's supply *was* abundant and 100% US and still failed. Geography
   is necessary, not sufficient. **A US roster that posts about the wrong things
   yields nothing**, and this project has already paid to learn that once.
3. The dedup facility on the roster actor needs an external MongoDB we do not run.
4. `[OURS]` **Fresh → eligible is 17.5%** (architecture_review §2). Any new lane
   inherits a conversion rate, and lane A (code 67) already converts *worse* than
   the code-69 population it replaced (16.4% vs 23.6%). More volume at the same
   rate is not the same as more eligible posts.

### 4.5 Commenter mining (engagers on a relevant post are themselves ICP)

**What it requires:** post URLs we already have (our own 43+ posted targets, plus
every eligible post we scored), then `linkedin-post-comments` or
`-post-reactions` at $0.002/engager.

**Verdict: NOT TRIED — APPLICABLE, and it composes with §4.4.**
- `[PRIMARY]` PhantomBuster names it as the replacement for hashtag tracking, on
  the reasoning that engagers show intent that hashtag followers do not.
  Marked as vendor advocacy, not an independent measurement.
- `[PRIMARY]` Multiple Apify actors do it cookielessly at $0.0014–$0.0055/engager.
- **It yields people, not posts.** On its own it does nothing for supply; its
  value is as a *free-ish seed generator* for the author lane, using a signal
  (engaged with literacy content, in English, on a post we already judged
  on-topic) that no query string can encode.
- `[OURS]` We already have the input: 43+ posted comments and a corpus of 1,582+
  keyed Scored Posts rows.
- Non-obvious cost note: `scrapeComments` on post search returns **all** comments
  on a post, so we would pay for every sibling comment
  (apify_capability_map §4). Pointing the dedicated comments actor at chosen
  post URLs is the cheaper shape.

### 4.6 Competitor/peer-follower harvesting

**Verdict: NOT APPLICABLE as specified.** `[PRIMARY]` No Apify actor found in
this research exposes a *followers* endpoint for LinkedIn, and LinkedIn does not
surface follower lists for individuals. The nearest reachable substitutes are
**reactor lists on a competitor's posts** (§4.5) and
`harvestapi/linkedin-company-employees` for a named org — both of which are
already covered as other techniques. Do not go looking for a follower scraper.

### 4.7 Engagement-threshold filtering

**Verdict: NOT APPLICABLE at the scrape layer; ALREADY AVAILABLE downstream.**
`[PRIMARY]` Neither LinkedIn's post search nor the actor's 24 fields offer a
minimum-reactions or minimum-comments filter. Engagement counts *are* returned on
every post record, so any threshold is a downstream scoring decision we already
own — and it would cost nothing in Apify spend but also save nothing, since the
post is already paid for by the time we can see the count.

### 4.8 Recency windows

**Verdict: ALREADY TRIED, and it was the single best change made to sourcing.**
`[OURS]` `postedLimit` `month` → `24h` on 2026-08-05: posts pulled 384 → 65-97,
duplicates 85% → ~15%, **genuinely new posts UP** (53-78/day), cost ~78% down,
~2.6¢ → ~0.5¢ per novel post (derek_update 2026-08-08). It also killed the
"replenishment is decaying" scare — that was a re-scraping artifact.
**Standing risk to remember:** at `24h` **the window no longer self-heals**; a
cycle outage longer than 24h permanently loses that day's supply
(`src/apify_client.py:369-377`).

`postedLimitDate` (exact cutoff) remains **NOT TRIED — APPLICABLE but low value**
now that the window is 24h; its use case was approximating the 21-day eligibility
window, which the 24h change made moot.

### 4.9 Hashtag queries vs plain keywords

**Verdict: ALREADY TRIED, and hashtags win on our data — for a reason that has
nothing to do with hashtag surfaces.** `[OURS]` `#scienceofreading` is the
workhorse (0.49 qualified rate, n=41, ~20 eligible/wk) and `#structuredliteracy`
is marginal (0.18). `[OURS]` `#UFLI` and `#LETRS` both returned **0** in the
2026-08-11 candidate sweep while their non-hash forms returned posts. So the
`#` is not a magic prefix — it is a literal string, and it works only where the
community actually types it. `[PRIMARY]` There is no hashtag *feed* to exploit
(finding #4), and no follower count is obtainable to rank candidates.

### 4.10 Precision/recall — broad query + hard downstream filter vs. narrow query

**Verdict: ALREADY TRIED, both directions, and the measured answer is
counter-intuitive.**
- `[OURS]` **Narrowing failed.** `AND district` as a precision device: 1 for 6.
- `[OURS]` **Broadening failed too, when the broad term is ambiguous.** Bare
  `Fundations` returned 50 posts/week at 12-36% US with **0 of 50 eligible**
  across three runs — the string collides with Pakistani digital-marketing and
  motivational content.
- `[OURS]` The one thing that worked was **a term whose US-anchoring is
  structural, not probabilistic**: named US products and state statutes. A UK
  literacy lead does not type `Virginia Literacy Act`; they do type
  `phonics instruction`. That is the arm-S/arm-P hypothesis in
  `docs/keyword_candidates_research_2026-08-11.md`, and it is **partially
  falsified**: arm S returned 15 posts in one run and 1 in an identical run an
  hour later; arm P's `UFLI Foundations` was 2/2 eligible at 100% US but is tiny.
  **The volumes are too small to be a supply answer even if the precision holds.**
- **Synthesis:** query-string precision has been tried in both directions and has
  produced at best a few eligible posts/week. That is the empirical case for
  moving the filter from the *query* to the *author population* (§4.4).

### 4.11 Depth: pagination and per-query caps

**Verdict: `maxPosts` — ALREADY TRIED, settled, do not revisit.** `[OURS]` The
top keyword supplies ~6.4 posts/day against a cap of 20; ~3x headroom on every
keyword. The 08-09 study's `missed_qualified/day` column is an artifact of
comparing a 7-day haul against a per-run cap. **Raising `maxPosts` would move
nothing.**

**`scrapePages` / `startPage` — NOT TRIED — APPLICABLE but probably pointless.**
100 posts/page, independent of `maxPosts`. Since `maxPosts` is not binding, there
is by definition no truncated tail to paginate into at the 24h window. The one
exception `[OURS]`: `district professional learning` saturated `maxPosts=50` on
all three replicates at a *week* window, so its true volume is censored — if a
production cycle ever shows that query at exactly 20, the cap has started binding
there and pagination becomes a live question.

### 4.12 `authorKeywords` (headline targeting)

**Verdict: ALREADY TRIED — CLOSED.** `[OURS]` Mutually exclusive with
`searchQueries` (supplying both returns 0); standalone it does not filter as
documented (2 of 3 results had no headline match, 2 of 3 non-US); returns 0 for
`BOCES` and `intermediate school district` (lane_b §7). **Note `src/apify_client.py:389`
and `docs/apify_capability_map.md:106` both still carry stale explanations of the
zero** — the type-vs-array theory and the code-69-confound theory were both
disproven. Correcting them is a `rubric-patcher` item, not a drive-by edit.

### 4.13 Mention monitoring

**Verdict: NOT TRIED — APPLICABLE, but for a different goal.**
`mentioningMember` / `mentioningCompany` is `[PRIMARY]` the only documented route
to posts mentioning HuddleUp or Derek. That is brand monitoring, not supply. It
would produce a handful of very high-value targets, not volume. Cheap to try;
do not count it toward the 11→25 gap.

### 4.14 `contentType` filtering

**Verdict: NOT TRIED — APPLICABLE, and cheap.** `[PRIMARY]` enum includes `jobs`.
`[OURS]` **hiring/recruiting posts are the modal auto-skip for at least one
query** (`professional development follow through`), and lane B surfaced a job
advertisement that scored 57 → `Usually Engage` (a false positive that got
through the rubric's primary-purpose hiring test). We cannot *exclude* a content
type — the enum is single-select positive — so this cannot filter jobs out. **It
is only useful as a negative experiment**: run `contentType: "jobs"` once to size
how much of our haul is job posts, then decide whether the rubric's hiring test
needs strengthening. Do not expect a supply gain.

### 4.15 Excluding reposts

**Verdict: NOT TRIED — NOT APPLICABLE on the current actor.** `[PRIMARY]`
`includeReposts` / `includeQuotePosts` exist on `linkedin-profile-posts` and
`linkedin-company-posts` but **not** on `linkedin-post-search`. Worth knowing if
the author lane (§4.4) is ever built: a roster lane can drop reposts, which are
poor comment targets, and the search lane cannot.

### 4.16 Unipile as a second sourcing path

**Verdict: NOT TRIED — NOT APPLICABLE, and should stay that way.**
`[PRIMARY]` Unipile does expose a POSTS search with `keywords`, `date_posted`,
`sort_by`, `content_type`, `author`. But it **requires a connected LinkedIn
account** and runs against LinkedIn Classic — i.e. it spends account actions on
Brent's testing account, which is already posting 25/day, and its own docs point
at LinkedIn's limitations on the endpoint. Apify's cookieless path carries no
account risk. **The filter set is no better than what we have, and the risk is
strictly worse.**

---

## 5. Open questions only a test can answer

Each is a hypothesis with a stated measurement. **Every one of them must carry a
CONTROL query and must be repeated across runs separated in time**, because
`[OURS]` the actor's intermittent zero-return makes a single observation
worthless and within-run replicates do not fix it.

**H1 — Attribute-rostering finds a materially more US, materially more
on-topic author population than keyword search.**
*Measure:* one `linkedin-profile-search` run, `locations: ["United States"]`,
`industryIds: ["67"]`, `functionIds: ["7"]`, `recentlyPostedOnLinkedIn: true`,
2-3 `currentJobTitles` from the literacy vocabulary, `takePages: 2`
(~50 profiles, **~$0.20**). *Pass:* ≥80% of returned profiles are US K-12
literacy/instruction roles by eye. *Fail:* <50%, or the location filter does not
bind. **This is a does-it-work test, not a yield test — do not size it like one**
(the rule `docs/lane_b_resa_isd_plan_2026-08-10.md §1` was written to enforce).

**H2 — Posts from an attribute-roster convert to ELIGIBLE at a materially
higher rate than lane A's 17.5% fresh→eligible.**
*Measure:* only if H1 passes. Feed 25 roster profile URLs to
`linkedin-profile-posts`, `postedLimit: "week"`, `maxPosts: 2` (~50 posts,
**~$0.10**), score them (**~$0.60 Anthropic**). *Pass:* eligible rate ≥25% —
comfortably outside the `[OURS]` measured scoring flip rate. *Fail:* ≤17.5%, i.e.
no better than lane A, in which case the lane is not worth its complexity.
**Bound the claim:** n=50 at a 4-of-12 flip rate is not a precise estimate; this
test can only detect a large effect.

**H3 — `linkedin-profile-posts` returns enough author metadata to score, or it
does not.** This is a **blocking dependency of H2 and is currently an
assumption.** *Measure:* free — inspect the H2 dataset for
`author.location.parsed.countryCode`, `author.followerCount`, `author.headline`,
`author.experience[]`. *Fail:* any of them absent → the author lane needs a
separate `$0.004` profile fetch per author, which changes its economics from
"half price" to "same price", and the whole cost argument for §4.4 collapses.
**Read this before quoting the $0.002/post figure anywhere.**

**H4 — Commenters on our own eligible posts are themselves eligible authors.**
*Measure:* `linkedin-post-comments` against 10 of our highest-engagement scored
posts, `maxItems: 100`, `profileScraperMode: "main"` (**~$0.40**). *Pass:* ≥30%
of distinct commenters are US K-12 by headline+location. *Fail:* <15%. **This
measures the seed quality of §4.5 and nothing else** — it does not measure supply.

**H5 — The logged-out Boolean operator cap.** `[PRIMARY]` LinkedIn says free
search accepts "a limited number" and does not say how many. *Measure:* three
runs, same day, escalating operator counts on a query already measured stable
(e.g. `#scienceofreading` at 43): 1 operator, 3 operators, 6 operators
(**~$0.30**). *Pass:* returns scale sensibly with the union. *Fail:* returns
collapse at some N → we have found the cap, and every multi-operator query in
the config is suspect. **A collapse and an actor zero-return look identical —
this test is meaningless without repetition across runs separated in time.**

**H6 — How much of the haul is job/hiring content.** *Measure:* one run,
`contentType: "jobs"`, current query list, `maxPosts: 20`, `postedLimit: "week"`
(**~$0.15** at most, likely far less). *Outcome:* a number to hand the rubric,
not a config change. See §4.14.

**H7 — Does `district professional learning` bind at `maxPosts: 20` in
production?** Free. Read the per-query counts from any production cycle's
dataset; `[OURS]` `query.search` is populated on 383/383 rows, so per-keyword
yield is recomputable from a cached dataset **at no cost**. If it reads exactly
20, revisit `maxPosts` for that lane — the only live pagination question in §4.11.

**Total cost if H1→H4 all run and all pass: ~$1.30 Apify + ~$0.60 Anthropic.**
That is under one day of current Apify spend.

---

## 6. Sources

### LinkedIn (primary)
- [Use Boolean search on LinkedIn](https://www.linkedin.com/help/linkedin/answer/a524335) — help article, undated; read 2026-08-11. Supported operators; `+`/`-` not officially supported; no wildcards/brackets.
- [Boolean Query Limitations](https://www.linkedin.com/help/linkedin/answer/a524411/boolean-query-limitations) — read 2026-08-11. Free search operator cap unstated; Sales Nav ~15; Recruiter unlimited; anti-scraping rationale.
- [Using Boolean Search on Sales Navigator](https://www.linkedin.com/help/sales-navigator/answer/a168061) — page states "last updated 5 years ago"; read 2026-08-11. Boolean scoped to keyword/company/title fields; straight quotes only.
- [Search for member posts](https://www.linkedin.com/help/linkedin/answer/a526104) — read 2026-08-11. **The authoritative post-search filter list.**
- [Search on LinkedIn](https://www.linkedin.com/help/linkedin/answer/a523136) — read 2026-08-11.
- [Tuesday Tip: Search Posts and Articles by Most Recent or Relevance](https://www.linkedin.com/blog/member/product/tuesday-tip-search-posts-and-articles-by-most-recent-or-relevance) — LinkedIn product blog, undated on page; sort-by toggle.
- [Spotlights for Sales Navigator](https://www.linkedin.com/help/sales-navigator/answer/a105146) — read 2026-08-11. LinkedIn Activity spotlight = posted in past 30 days; **"Posted Content" lead filter no longer available.**
- [Search in Sales Navigator](https://www.linkedin.com/help/sales-navigator/answer/a106027) — read 2026-08-11. Lead/Account search only; no content category.
- [Community Management API overview](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/community-management-overview) and [Posts API](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api) — Microsoft Learn, versioned `li-lms-2026-04`/`2026-06`; read 2026-08-11. No public content search; `r_member_social` closed.
- [LinkedIn API Terms of Use](https://www.linkedin.com/legal/l/api-terms-of-use) — read 2026-08-11. Redistribution of member social activity prohibited.

### Apify actor schemas (primary — all fetched live 2026-08-11, none run)
- [harvestapi/linkedin-post-search](https://apify.com/harvestapi/linkedin-post-search) — actor `buIWk2uOUzTmcLsuB`, 24 fields, modified 2026-07-29, 99.6% success.
- [harvestapi/linkedin-profile-search](https://apify.com/harvestapi/linkedin-profile-search) — actor `M2FMdjRVeF1HPGFcc`, 41 fields, 98.7% success.
- [harvestapi/linkedin-profile-posts](https://apify.com/harvestapi/linkedin-profile-posts) — actor `A3cAPGpwBEG8RJwse`, 99.9% success.
- [harvestapi/linkedin-post-comments](https://apify.com/harvestapi/linkedin-post-comments), [harvestapi/linkedin-post-reactions](https://apify.com/harvestapi/linkedin-post-reactions), [harvestapi/linkedin-company-posts](https://apify.com/harvestapi/linkedin-company-posts), [harvestapi/linkedin-company-employees](https://apify.com/harvestapi/linkedin-company-employees).
- [scraping_solutions/linkedin-posts-engagers-likers-and-commenters-no-cookies](https://apify.com/scraping_solutions/linkedin-posts-engagers-likers-and-commenters-no-cookies), [atomus/linkedin-reactions-scraper-pro](https://apify.com/atomus/linkedin-reactions-scraper-pro), [unseenuser/linkedin-post-comment-reaction-extractor-no-cookies](https://apify.com/unseenuser/linkedin-post-comment-reaction-extractor-no-cookies), [supreme_coder/linkedin-post](https://apify.com/supreme_coder/linkedin-post), [apimaestro/linkedin-profile-posts](https://apify.com/apimaestro/linkedin-profile-posts).
- [HarvestAPI industry code list](https://github.com/HarvestAPI/linkedin-industry-codes-v2) — referenced by both actor schemas.

### Other vendors (primary)
- [Unipile — LinkedIn search docs](https://developer.unipile.com/docs/linkedin-search.md) and [search endpoint reference](https://developer.unipile.com/reference/linkedincontroller_search) — read 2026-08-11.
- [PhantomBuster — LinkedIn Search Export](https://support.phantombuster.com/hc/en-us/articles/26971046527762-How-to-Use-the-LinkedIn-Search-Export), [Post Commenters Export](https://support.phantombuster.com/hc/en-us/articles/26970963368338-How-to-Use-the-LinkedIn-Post-Commenters-Export), [Post Likers Export](https://support.phantombuster.com/hc/en-us/articles/26970934696210-How-to-Use-the-LinkedIn-Post-Likers-Export) — read 2026-08-11.
- [PhantomBuster blog — tracking LinkedIn topics without hashtags](https://phantombuster.com/blog/social-selling/how-to-follow-hashtags-on-linkedin/) — vendor first-party, undated on page; read 2026-08-11.
- [Bright Data — LinkedIn Scraper API introduction](https://docs.brightdata.com/datasets/scrapers/linkedin/introduction) — read 2026-08-11. `docs.brightdata.com/datasets/linkedin` returns 404.

### Secondary / unverified
- [Sprout Social — LinkedIn Hashtags](https://sproutsocial.com/insights/linkedin-hashtags/) and [Digital Information World, July 2025](https://www.digitalinformationworld.com/2025/07/linkedin-plans-to-remove-hashtag-feed.html) — **the hashtag-feed removal date and the "nice to have, not a need to have" quote come from these, not from LinkedIn. UNVERIFIED against a LinkedIn-owned source.**
- [Irina Shamaeva, "Boolean Search Is Dead. On LinkedIn Only", 2016-11-04](https://www.linkedin.com/pulse/boolean-search-dead-linkedin-only-irina-shamaeva) — practitioner primary for her own claim; **ten years old and contradicted by LinkedIn's current help documentation.** Cited only to name and date the folklore.

### Internal (this repo)
- `src/apify_client.py` — live query lists, `BASE_INPUT`, P81/P82/P83/P84 patch comments, the actor zero-return bug and the replicate warning.
- `docs/keyword_effectiveness_2026-08-09.md` — the 22-keyword sweep, its CORRECTION, and overlap/sole-source figures.
- `docs/keyword_candidates_measured_2026-08-11.md` — arms S and P, and the run-to-run volatility finding.
- `docs/keyword_candidates_research_2026-08-11.md` — the no-geography-filter finding and the hashtag-page check.
- `docs/architecture_review_measurements.md` — the funnel, fresh→eligible 17.5%, code 67 vs 69 conversion.
- `docs/apify_capability_map.md` — cost decomposition, `short` vs `main`, `postedLimitDate`, webhooks, `maxTotalChargeUsd`.
- `docs/lane_b_resa_isd_plan_2026-08-10.md` — `authorKeywords` closure, roster targeting results, the do-not-build verdict and its §11 correction.
- `docs/derek_update_2026-08-08_sourcing_and_scoring.md` — the 24h-window result.
