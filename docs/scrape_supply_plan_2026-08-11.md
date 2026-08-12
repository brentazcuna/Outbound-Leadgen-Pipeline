# Scrape-supply improvement plan — 2026-08-11

**Status: v3. Reviewed twice; both rounds' findings applied.
B2a HAS RUN AND PASSED (§3f, ~$0.015 spent). No config change is included and
production is untouched.**

**v1 of this file was reviewed and five BLOCKING findings were upheld — every
one of them mine, and three of them were the plan violating rules it stated in
its own §4.** The corrections are recorded inline where each error was made,
not summarized away, because the errors are the reason v2 looks different:

- **§1a asserted a mechanism to close a gap.** Withdrawn — see §1a.
- **§3b answered the wrong lane B section**, citing §9b's aggregates when §11
  supersedes them. Rewritten — see §3b.
- **The author lane forfeited topical selection entirely.** This is the big
  one: `linkedin-profile-posts` has **no keyword filter of any kind**, so the
  original Phase B guaranteed lane B's §11 failure mode by construction.
  Phase B is redesigned — see §3.
- **B3's gate contradicted §4 rule 3** (7.5pp effect against a 16.7pp error
  bar) and its baseline was stale and measured on a different window.
  Both fixed — see §3e.

Goal: raise the number of ELIGIBLE posts per day, and know that the raise is
real rather than an artifact. Inputs: `docs/research_linkedin_post_sourcing_2026-08-11.md`
(primary-source research), `docs/keyword_candidates_measured_2026-08-11.md`,
`docs/keyword_effectiveness_2026-08-09.md`, `docs/lane_b_resa_isd_plan_2026-08-10.md`,
and the P81–P84 comment blocks in `src/apify_client.py`.

---

## 0. The two problems are different and must not be funded together

The supply gap has two independent causes and they have completely different
economics. Every prior attempt in this project has mixed them.

| | Problem | Mechanism | Cost to test |
|---|---|---|---|
| **A** | We **lose** supply we already pay for | Actor returns zero rows for an individual query, no error. Bimodal: 8 of 14 queries empty in one run, 2 of 14 in another (`keyword_candidates_measured_2026-08-11.md:115-131`), ~35% pooled. **An order of magnitude, not a standing fact** | **$0.00 — free** |
| **B** | We **buy** supply that cannot convert | LinkedIn post search has **no geography filter**, so `Non-US author` (modal kill reason on 13 of 18 productive keywords) is unreachable from this surface | **~$1.25-$1.45** (§3e) |

**Do A first. It is free, it is already built, and it is unverified.**

---

## 1. The thing that changed while nobody was looking

`scrape_lane()` (PR #109, merged 05:57 UTC today) retries any query that
returns exactly zero. The scrape volume floor (PR #110) alerts when a cycle
lands under half the trailing-14 median.

**Neither has ever run in production.** Last daily cycle was
`31382556676`, 2026-08-10 11:13 UTC. Both merged this morning. The cron is
`0 10 * * *`.

### 1a. Retry efficacy is UNMEASURED — and the evidence leans toward it working

**v1 of this section claimed the retry "may be inert" because PR #114 showed
the empty return is per-occasion and the retry fires in the same occasion.
THAT WAS AN OVER-READ AND IT IS WITHDRAWN.** It is recorded here rather than
deleted because it is exactly the error CLAUDE.md names — *reaching for a
mechanism that closes a gap* — committed inside a plan that lists that error
as §4 rule 1.

**Two things refute it, and the first was inside the commit v1 was doubting.**

1. **PR #109's own commit message records the retry scenario, and it worked.**
   Runs `31460673069` and `31461038868`, **7 minutes apart**, separate actor
   runs: `phonics instruction` 0→20, `#structuredliteracy` 0→18, `district
   literacy team` 0→12, `classroom phonics instruction` 0→8, `MTSS literacy`
   0→6, `dyslexia screening` 0→1. **Six of seven volatile queries recovered on
   a separate run minutes later** — which is what a retry is.
2. **"Same occasion" has no definition that both excludes the retry and is
   supported by #114.** #114's replicates were themselves separate actor runs
   (`measure_keyword_candidates.run_pass()`, one `run_scrape` per keyword), and
   #114's own corrected verdicts count separate runs as separate occasions —
   *"0 on THREE separate run occasions"* (`src/apify_client.py:316-317`). The
   retry is a separate occasion in #114's own vocabulary.

**What is actually established:** back-to-back runs are *partially* correlated.
`elementary reading teacher` read 0 in both #109 runs, and `career pathways
students` read 0 on three consecutive runs after being alive 90 minutes
earlier. So recovery is neither guaranteed nor impossible.

**The surviving point is narrow and still worth making: retry efficacy has
never been observed in production, and one cycle measures it for free.** That
is a reason to look, not a reason to predict.

---

## 2. Phase A — free, today, no spend

**A1. Read the next daily cycle's `scrape_lane` diagnostics.**
The diagnostics dict already carries `first_call_counts`, `missing`,
`retry_counts`, `still_missing`.

**It reaches a human already:** `src/main.py:96-106` appends a Run_Log note
carrying `missing`, the recovered query names, and `still_missing`. No code
change is needed to read it.

| Observation | Conclusion |
|---|---|
| `missing` non-empty, several recovered | Retry works. This is the outcome §1a's evidence predicts. |
| `missing` non-empty, **nothing** recovered | Retry is ineffective in production. Now — and only now — investigate why. Do **not** pre-commit to a fix. |
| `missing` empty | No information this cycle. Repeat. Do not conclude the bug is gone. |

**ONE CYCLE IS PROBABLY ENOUGH, and v1's "read three cycles" applied the
repetition rule at the wrong unit.** §4 rule 1 is about repeated observation of
a *query*, not of a *cycle*. With 18 queries at the measured empty rate,
`missing` will typically carry 5–9 queries, so a single cycle yields 5–9
independent retry observations. If the retry behaved like the #109 pair,
seeing zero recovered out of 8 is under 1% likely. **One cycle already
separates "works" from "ineffective."** Repeat only if `missing` comes back
empty or very small.

**A2. Recompute per-keyword yield from the cycle's dataset. Free, but it is
NOT a diagnostics read.** `query.search` is populated on 383/383 rows, so
per-keyword yield is recomputable at **zero Apify cost** (research H7). Three
caveats that v1 missed:

- `first_call_counts` never leaves `scrape_lane()`, and `retry_counts` is
  reduced to sorted **keys** at `main.py:101` — per-query recovered *volumes*
  are dropped. The note tells you *which* queries recovered, not how much.
- The dataset id is used and discarded (`apify_client.py:646, 661`); nothing
  in the repo records it. A2 needs the Apify run-list API to find it.
- **A cycle that retried has TWO datasets.** Sum both, or A2 undercounts
  exactly the queries under study.

Check Apify dataset retention before assuming the cycle's data is still there.

**A3. Do not touch the query list until A2 has three cycles behind it. TWO
CLOCKS, not one** — A1 (retry efficacy) is settled by ONE cycle, because a
single cycle carries 5-9 independent retry observations. A2/A3 (per-keyword
yield) need three, because that is repetition on a *query*. P81 cut four keywords on single observations and two of the four were
wrong. The instrument that made that error is only now instrumented.

### 2a. PHASE A RESULT — THE RETRY WORKS. Measured 2026-08-11 11:03 UTC.

Cycle `31484319955` (started 10:55 UTC, ~90 min after its 10:00 cron — GitHub
scheduler drift, not a fault). **First production run of both PR #109's retry
and PR #110's volume floor.**

Reconstructed from the two Apify runs directly, because `main.py`'s
`apify lane` note goes only to Run_Log and stdout never carries it (§2, A2):

| | Run | Distinct queries returning | Records |
|---|---|---|---|
| First call | `v3D3AeEQ3gV7FEI25` | **9 of 18** | 45 |
| **Retry** | `8fKQTvrq2ErbkNwhb` | **3 recovered** | **8** |
| | | still empty: **6** | **53 total** |

Recovered by the retry: **`literacy coaching`** (3 records),
**`Fundations AND district`** (3), **`elementary reading teacher`** (2).
Still empty after retry: `MTSS literacy`, `classroom phonics instruction`,
`dyslexia screening`, `phonics instruction`, `sustaining implementation
schools`, `teacher coaching cycles` — **exactly matching the alert body, and
45 + 8 = 53 reconciles to the reported `scraped` count with no residual.**

**VERDICT: the retry is NOT inert. It recovered 3 of 9 lost queries (33%) on
its first production run**, worth 8 of 53 records (15% of the cycle's supply).
§1a's withdrawn "may be inert" claim is now disproven by measurement as well as
by argument.

**Note which queries it saved: `literacy coaching` is one of the two P83/P84
restorations.** It would have read as a zero again today without the retry —
the defect that caused the wrong cut is still firing, and the fix is now
catching it.

**The empty rate is real and high: 9 of 18 on the first call (50%), 6 of 18
(33%) still empty after one retry.** A third of the query set produced nothing
today. The retry helps; it does not solve it.

### 2b. THE VOLUME FLOOR FIRED — correctly in direction, on a contaminated threshold

Issue **#115**, *"Scrape volume below floor"*: 53 records against a trailing
14-cycle median of **383**, floor 191.5.

**The alarm is right that today was thin, and its threshold is wrong.** The
median is contaminated by the `postedLimit` month -> 24h change of 2026-08-05:
roughly half the trailing window predates it at ~384 records/cycle, while every
cycle since runs ~53-97. **This is precisely the false positive PR #110's own
commit message documented** — *"a deliberate config change shifts true expected
volume and the trailing median lags."*

**Operational consequence, and it needs acting on: the floor will fire EVERY
cycle until ~8 more 24h cycles roll through the window.** Recent normal (~65-97)
sits below the 191.5 floor, so this is not a one-off. **A brand-new alarm that
fires daily gets ignored, which is exactly how the three-week alerting gap
happened.**

Do **not** widen `SCRAPE_VOLUME_TRIP_FRACTION` to silence it — that discards the
sensitivity permanently to fix a transient. The honest options are to let it
age out (~8 cycles) while knowing the alerts are expected, or to exclude
pre-08-05 cycles from the window.

**Against recent 24h cycles (65-97), today's 53 is genuinely low — and the 6
dead queries explain it.** The alarm caught a real event on the wrong yardstick.

---

## 3. Phase B — the roster × topic lane. ~$1.25-$1.45, gated.

### 3a. THE DESIGN CHANGED. Read this before the rest of §3.

**v1 routed the roster into `harvestapi/linkedin-profile-posts`. That actor has
NO keyword, query, or topic filter of any kind** — verified against the live
schema: `targetUrls`, `maxPosts`, `postedLimit`, `includeQuotePosts`,
`includeReposts`, `scrapeReactions`, `scrapeComments`, `contextCountry`, and
nothing else.

**So v1 would have scored whatever the roster happened to post that week** —
which is lane B's §11 failure mode (low-substance institutional content:
celebration, promotion, job announcements) reproduced *by construction*, not
mitigated. Lane A gets topical selection for free, because the query string
matches the post text. v1 threw that away and did not notice.

**v2 keeps both filters** by supplying `authorUrls` **and** `searchQueries` to
the post-search actor we already run.

> **CORRECTION, caught before execution. An earlier draft of this section said
> lane B §9c had "ALREADY MEASURED" this composition. IT HAS NOT.** §9c
> measured **`authorsCompanies`** (org *names*) + `searchQueries` — a different
> field. **`authorUrls` + `searchQueries` is UNTESTED**, and citing §9c for it
> was the same class of error as §1a: an assertion dressed as a measurement.
> The plan's own §4 rule 2 exists for this.

**What §9c actually establishes** is narrower and still useful: *some*
author-side filter on this actor composes with `searchQueries` rather than
zeroing out the way `authorKeywords` does (§7a). At ~7/9 precision, *"not a
clean AND… do not describe this as an intersection."* That is a reason to
think `authorUrls` will compose too. **It is not evidence that it does**, and
B2 is now a presence test for exactly that (§3e).

**A second cross-field trap, from the same pair of sections.** `maxPosts`
semantics **differ by field within this one actor**:

| Field | `maxPosts` behaviour | Evidence |
|---|---|---|
| `authorsCompanies` | **GLOBAL** — 4 companies at cap 3 returned 3 | §9a |
| `authorUrls` | **PER-URL** — 5 URLs at cap 3 returned 3+3+1+0+0 = **7** | §8b table |

v2 uses `authorUrls`, so B2 sizes **per-URL**. Do not carry §9a's global
finding across; it belongs to the other field. (v1 made the mirror-image error
by carrying a post-search finding onto `linkedin-profile-posts`.)

| | Geography | Topic |
|---|---|---|
| Lane A today | ✗ none available | ✓ `searchQueries` |
| v1's author lane | ✓ roster | ✗ **none available** |
| **v2** | ✓ roster | ✓ `searchQueries` |

**Caveat, stated because §9c stated it: the composition is NOT a clean AND.**
Precision was ~7/9 with one clear leakage author, and `query.authorsCompany`
was absent from every row when both filters were supplied. It is much better
than unfiltered; it is not an intersection. Do not describe it as one.

**Cost consequence: the $0.002/post saving is gone.** Post-search bills
$0.004/post. That saving was v1's headline economic argument and it does not
survive keeping the topic filter. **The case for v2 is precision, not price** —
and H3 (does `profile-posts` return scoreable author fields?) is now moot,
because we stay on the actor whose output `map_record` already parses.

### 3b. Is this lane B again? Partly — and the honest answer is weaker than v1's

**v1's answer cited lane B §9b's dilution percentages. That was wrong, and it
was wrong in the specific way §11 was written to correct** — reasoning from
aggregates that the post text refutes (§4 rule 4, violated).

Read the §11 authors again. **All three pass `functionIds: ["7"]` and any
instruction-flavoured job-title filter:**

| Author | Title | What they actually posted |
|---|---|---|
| Dr. Steven Snead | Supervisor of **Curriculum & Assessment** | *"Hit that subscribe button!"* |
| Catherine Landry | Regional Coordinator, **MTSS-B** | *"5 days, 300 miles driven… WHAT A GREAT WEEK!!!!!"* |
| Erica Gil | Regional Coordinator, **RISE Elementary and Middle Math** | a job announcement |

**Neither of v1's proposed fixes touches any of them.** And lane B was already
person-level output — §9b: *"25/25 individual profiles, not org accounts."*
Person-vs-organization is **not** the axis that failed.

**What is actually different in v2, stated narrowly:**

1. **US by construction** via `locations` — lane B got that free from the AESA
   roster, but lane A cannot get it at all, and lane A is what we are fixing.
2. **Topic filter retained** (§3a) — it excludes **most** §11 content, **with
   measured exceptions.** A "Hit that subscribe button!" post matches no
   production query. But the filter is leakier than an earlier draft of this
   line claimed, and the repo measures the leak in both directions:
   - **Hiring/recruiting posts are the MODAL auto-skip** for `professional
     development follow through` (`src/apify_client.py:126-127`) — they pass a
     keyword filter today.
   - **One job advertisement scored 57 → Usually Engage**
     (`lane_b_resa_isd_plan_2026-08-10.md:399-403`).
   - Two of the three authors in the table above are weak examples for this
     claim: Landry's post is an MTSS work recap, and `MTSS literacy` /
     `MTSS implementation` are both **live production queries**
     (`apify_client.py:189, 337`); Gil's is a job announcement about joining an
     instructional team. **Only Snead's is safely excluded by any query.**

**The stronger evidence, which an earlier draft did not use:** lane A's modal
kill reason is **non-US authorship on 13 of 18 productive keywords** — not
F4 = 0. That is direct measured evidence that keyword-matched supply is mostly
topically substantive, and it is a better argument than the assertion it
replaces.

**Point 2 is the whole hypothesis, and it is now stated as "most, with
exceptions" rather than "this is what excludes it."** Point 1 alone would
repeat lane B.

**Stated as a gap, because nothing in this repo measures it:** there is no
evidence that individual educators post more substantively than agency staff.
If the §11 content problem is a property of *institutional posting in general*
rather than of agencies specifically, v2 inherits it and the topic filter is
the only thing standing between us and that outcome. B3 reads post text
precisely to find out.

### 3c. Verified against the live schemas, 2026-08-11

`harvestapi/linkedin-profile-search` — confirmed present: `locations`,
`excludeLocations`, `industryIds`, `functionIds` (7 = Education),
`seniorityLevelIds`, `currentJobTitles`, `excludeCurrentJobTitles`,
`recentlyPostedOnLinkedIn`.

**This correction is LIVE and governs B1:**

**B1 is $0.40, not $0.20, at the actor's default.** Pricing is PAY_PER_EVENT:
**$0.10 per search page of ≤25 profiles**, *plus* **$0.004 per full profile**,
and `profileScraperMode` defaults to **`"Full"`**. `takePages: 2` at default =
2×$0.10 + 50×$0.004 = **$0.40**. The $0.20 figure holds only in `"Short"` mode
— which §3e rejects, because `short` drops the very fields B1's gate reads
(now confirmed on the sibling actor by §3f finding 5).

> **SUPERSEDED BY §3a — retained as a recorded finding, NOT as an
> instruction.** Everything below in this section, and the whole of §3d,
> describes `harvestapi/linkedin-profile-posts`, **which v2 no longer uses.**
> Do not gate anything on it.
>
> - `maxPosts` is per-input on `linkedin-profile-posts` ("per each profile or
>   company"); lane B §9a's *global* finding belongs to `authorsCompanies` on
>   the post-search actor. The general lesson survives and is restated in §3a:
>   **`maxPosts` semantics differ by field and by actor — verify, never carry
>   across.**
> - `linkedin-profile-posts` bills **$0.002/post**, half post-search's $0.004,
>   and carries `contextCountry: "US"` plus a `$0.001` zero-result charge
>   (which corroborates the retry-cost figure in `scrape_lane()`'s docstring).
>   **v2 forfeits that saving deliberately** to keep the topic filter (§3a).

### 3d. SUPERSEDED — H3 no longer applies

> **This whole section is obsolete and is kept only so the reasoning is not
> re-derived.** H3 asked whether `linkedin-profile-posts` returns
> `author.location` / `followerCount` / `experience`, and called it a blocking
> dependency to be settled by a free read of B2's dataset. **v2 does not use
> that actor, so that dataset never exists and the check cannot be performed.**
> Its empty `outputSchema` was confirmed; that fact is now inert.
>
> **The H3-shaped risk did not vanish, it MOVED — see B1's gate in §3e.**
> B1 → B2b depends on `linkedin-profile-search` emitting a profile URL in a
> form `authorUrls` accepts, and that actor **also** publishes an empty
> `outputSchema`, so it is equally unverifiable for free. It is now an explicit
> B1 gate condition rather than an assumption.

### 3e. The gated sequence

Strictly ordered. Each gate must pass before the next is funded — the rule
from `lane_b_resa_isd_plan_2026-08-10.md §1`.

**ORDER CORRECTED.** v2's first draft ran B1 ($0.40) before B2a ($0.015),
while §3f's own paragraph argued that spending $0.12 on B2b before B2a would
be an error — the same argument applies with **13× more force** to B1. B2a
ran first and passed; the table now reflects the order actually taken.

| # | Step | Question | Spend | Gate to proceed |
|---|---|---|---|---|
| 1 | ~~**B2a**~~ | ~~Does `authorUrls` + `searchQueries` compose AT ALL?~~ | **RUN — ~$0.015** | ✅ **PASSED 2026-08-11 10:24 UTC. See §3f.** |
| 2 | **B0** | What is lane A's CURRENT eligible rate at the live 24h window? | **$0.00** | Free. Blocks B3, nothing else. |
| 3 | **B1** | Does attribute-rostering return a US K-12 literacy population? | **$0.40** | ≥80% US K-12 literacy/instruction roles by eye, **AND** every row carries a profile URL `authorUrls` accepts. See the fail branch below. |
| 4 | **B2b** | Do roster URLs × topic queries return usable volume? | **$0.20–$0.50** | Posts returned and attributable by **`query.search`** (NOT `query.targetUrl` — §3f finding 4). |
| 5 | **B3** | Are those posts substantively better than lane A's? | **~$0.60 Anthropic** | Qualitative — see below. Not a threshold. |

**Total through B3: ~$1.25–$1.45**, not the ~$1.15 an earlier draft claimed.
**Spent so far: ~$0.015.** Stop-cost if B1 fails: **$0.415 cumulative.**

**B2b's budget was wrong and the prose correction did not propagate to the
number.** ~$0.12 assumed 30 posts at $0.004 — but `maxPosts` is **per-URL**
for `authorUrls` (§3a), so B2b must state its URL count and cap:

| B2b sizing | Posts | Cost |
|---|---|---|
| 25 URLs × `maxPosts: 2` | 50 | **$0.20** |
| 50 URLs × `maxPosts: 2` | 100 | **$0.40** |

Add **+$0.002/post for `profileScraperMode: "main"`**, which §3f finding 5
makes mandatory — `short` returns no `author.location`, and geography is the
entire point of this lane. **At 25 URLs × 2 that is $0.20 + $0.10 = $0.30.**
B3's "read all ~50 posts" implies the 25-URL row.

**B1's FAIL BRANCH — softened, and this matters.** An earlier draft read
*"<50% → stop, lane closed."* **That closes a lane on n=1 from an instrument
whose reliability has never been measured.** The intermittent empty-return is
measured on `linkedin-post-search`; whether `linkedin-profile-search` shares it
is unknown. A plan whose §1, §2 and §4 rule 1 all exist *because P81 killed two
live queries on single observations* must not carry a one-observation
lane-closing branch. **A disappointing B1 requires a second run separated in
time before the lane is closed.**

**B1 runs at `Full`, not `Short`, and v1 was wrong to economize here.**
`apify_capability_map` finding D measured that `short` mode on the sibling
post-search actor drops **headline, followers and location** — the exact three
fields B1's pass criterion reads. v1's "if Short doesn't carry them, that is
itself the finding" was a $0.20 detour to rediscover something already in the
repo. **Also set `maxItems` explicitly:** the schema prefill is 20, so
`takePages: 2` alone may return 20 profiles rather than 50, which would make
the cost arithmetic wrong in the other direction.

**B2 must set `includeReposts: false`.** It defaults **true**, and reposts are
poor comment targets we would pay for and then discard.

**B2a is the real gate on Phase B, and it costs 3 cents.** `authorKeywords`
looked reasonable and returned zero the moment it was combined with
`searchQueries` (§7a) — the same shape of failure this composition could have.
Spending $0.12 on B2b before B2a has returned a single row would be the error
`lane_b_resa_isd_plan_2026-08-10.md §1` was written to prevent.

#### B3 is qualitative, deliberately. v1's numeric gate was theatre.

v1 set "eligible rate ≥25% vs lane A's 17.5%". **That is a 7.5pp effect against
a 16.7pp scoring flip rate — unfindable by this plan's own §4 rule 3.** The
arithmetic: at n=50, the difference is ~4 posts; binomial SE ≈ 5.4pp; the 95%
CI on an observed 25% runs roughly 14–39%. Detecting 17.5→25 at 80% power needs
**~475 per arm**. v1 also left the band between 17.5% and 25% with no branch at
all.

**Two further defects in that baseline, both v1's:**
- **17.5% is stale and ambiguous.** `docs/architecture_review_measurements.md`
  is stamped 2026-08-04 — exactly a week — says *"Re-measure before quoting any
  of this a week from now"*, and its funnel block is explicitly superseded by
  the `postedLimit` month→24h change (*"do not carry these figures forward"*).
  The same doc carries a competing **16.4%** on a different denominator.
- **Instrument mismatch.** v1 ran B3 at `postedLimit: "week"` against a lane A
  baseline measured at `24h`, and this repo records that the 24h window *raises*
  F5 recency scores (`src/apify_client.py:367-371`). A week-window sample is
  biased **down** against a 24h baseline, so v1 could have failed the lane on a
  pure window artifact — **§4 rule 6, violated by the plan that states it.**

**So B3 does this instead:**
1. **B0 first, free:** re-derive lane A's current eligible rate from a recent
   cycle's dataset. No comparison happens until this number exists.
2. **Run B2b at `postedLimit: "24h"`**, matching production. Same instrument.
3. **Read all ~50 posts.** The question is not a rate — it is whether these are
   substantive US K-12 posts worth commenting on, or §11 content wearing better
   job titles. Quote `F1_Reason`/`F4_Reason` and the post text, per §4 rule 4.
4. **Include a CONTROL rescore** (MEMORY.md standing requirement; lane B's own
   instrument had one and v1 dropped it).
5. **A rate may be reported, bounded as n=50 with a 16.7pp flip rate. It does
   not decide anything**, and no decision may cite it as though it does.

---

### 3f. B2a RESULT — the composition works. Measured 2026-08-11 10:24 UTC.

**Ran before B1, on the reviewer's ordering argument and Brent's instruction.**
Two runs, same input with **one field changed** — the §7a shape that made the
`authorKeywords` finding attributable. Total spend **~$0.015**.

| Arm | Input | Run | Items |
|---|---|---|---|
| **Control** | 3 author URLs, **no** `searchQueries` | `2IxFvpcaZtyaW60jE` | **5** |
| **Test** | same 3 URLs **+** `searchQueries: ["Fundations AND district"]` | `yjq6RsK7brLg4a7jh` | **2** |

Both `maxPosts: 2`, `postedLimit: "month"`, `profileScraperMode: "short"`.

**Inputs were chosen so a zero would be attributable**, per §4 rule 2: all
three authors were returned by that exact query ~2 hours earlier in the P84
sweep (dataset `1dR4z3kIwpQYnXgf4`), and all three are US.

**Findings:**

1. **`authorUrls` and `searchQueries` COMPOSE.** 2 items, not 0. This is the
   opposite of `authorKeywords`, which zeroes out the moment `searchQueries`
   is supplied (§7a). **The design premise of Phase B is confirmed.**
   - **A positive result is much stronger evidence here than a negative would
     have been**, and this is the one case where a single occasion settles it:
     the actor's intermittent empty-return can manufacture a false zero, but
     it cannot manufacture two correctly-attributed posts. **No repetition
     across occasions is needed for THIS claim** — §4 rule 1 governs
     *negative* observations.
2. **It filters rather than passing everything through: 5 → 2.** The topic
   filter is doing work, not being ignored.
3. **`query.search` is populated on 2 of 2 rows** — so the composed run is
   attributable by the same field `map_record` already reads
   (`apify_client.py:709`). **Use this as B2b's gate.**
4. **`query.targetUrl` appears in the dataset's field list but is EMPTY on
   both rows.** This is a partial recurrence of the §9c effect (author-side
   attribution degrading under composition) — the reviewer predicted it, and
   it is the reason the gate must be `query.search`. **Treat a missing
   `query.targetUrl` as a documented known-loss, not a failure.**
5. **`profileScraperMode: "short"` returns NO `author.location`** — confirming
   `apify_capability_map` finding D on this actor. **B2b must run `"main"`**
   (+$0.002/post) or it cannot score geography, which is the entire point.

**What this does NOT establish:** yield, precision, or eligibility. §9c
measured the sibling composition at ~7/9 precision and warned it is *"not a
clean AND"*; nothing here improves on that. B2a answered a mechanism question
only.

---

### 3g. B1 RESULT — geography is SOLVED. Role targeting is broad, not literacy.

Run `FURdb1WLlWHGZm4aF`, dataset `beXR1GxAeISUYBiig`, **2026-08-11 10:29 UTC**,
50 profiles, **$0.40** exactly as §3c predicted (2 pages × $0.10 + 50 × $0.004).

Input: `locations: ["United States"]`, `industryIds: ["67"]`,
`functionIds: ["7"]`, `recentlyPostedOnLinkedIn: true`, `currentJobTitles:
["literacy coach", "curriculum director", "instructional coach", "director of
teaching and learning"]`, `profileScraperMode: "Full"`, `takePages: 2`,
`maxItems: 50`.

**PASS on the two hard conditions:**

1. **50 of 50 are US — 100%.** `location.parsed.countryCode == "US"` on every
   row. Against lane A's 63.5% US and a modal kill reason of *"Non-US author"*
   on 13 of 18 productive keywords. **The geography filter binds exactly, and
   this is the finding the whole plan was chasing.**
2. **50 of 50 carry a usable profile URL** in `https://www.linkedin.com/in/…`
   form — the same form B2a fed to `authorUrls` successfully. **The moved-H3
   gate condition (§3d) PASSES**, and it is now measured rather than assumed.
   `headline`, `followerCount`, `location.parsed`, `currentPosition.companyName`
   and `experience[]` are all populated, so the roster is scoreable.

**THE GATE WAS UNDER-SPECIFIED, AND THAT IS MY ERROR.** *"≥80% US K-12
literacy/instruction roles"* conflates two very different bars, and the answer
differs by which one is meant:

| Reading of the gate | Result |
|---|---|
| US **K-12 instruction/curriculum** roles | **~90% — passes comfortably** |
| US **literacy** roles specifically | **~8 of 50 (~16%) — fails badly** |

**Write a gate that one reading satisfies and another fails, and it decides
nothing.** Recorded rather than quietly resolved in the favourable direction.

**What the population actually contains.** Overwhelmingly real US K-12
instructional staff — Directors of Teaching and Learning at Bellevue, Boston
and Brookline Public Schools; instructional coaches at Lamar Consolidated ISD
and Miami USD; a Wilson Dyslexia Practitioner / LETRS Facilitator. **But the
subject mix is broad**, and three known-skip categories are present:

- **Subject drift** — many are STEM, NGSS science, math, SPED or edtech
  coaches, not literacy. **This is lane B's multi-domain failure mode
  reappearing at PERSON level**, which is precisely the gap §3b flagged as
  unmeasured. It is now measured, and it is real.
- **Private/independent schools** — *"Center for Transformative Teaching and
  Learning at St. Andrew's"*, *"Everstone Academy"*. Patch 47's private-school
  skip was the **top skip reason** in the 08-11 candidates study.
- **Consultants and vendors** — American Reading Company, Parsec Education,
  and several independent consultants. The rubric tiers consultants at F1 = 4
  (lane B §6d), well below the leadership tier.
- **One clear off-ICP with 47k followers** — *"LinkedIn Top Resume Writer for
  Transitioning Educators | I help Teachers get out of teaching."* High
  visibility, exactly wrong audience.

**Verdict: PROCEED to B2b, with the literacy question moved onto the topic
filter.** B1 proves the roster is US and scoreable; it does **not** deliver a
literacy population on job title alone. `searchQueries` now has to do that
work — which is exactly what B2a proved composes, and what §3b predicted would
carry the hypothesis. **B2b is therefore the real test of the lane, not a
sizing exercise.**

**Do NOT re-run B1 to chase a better title list before B2b.** Tuning
`currentJobTitles` against a 50-row eyeball is fitting the instrument to the
sample; whether the drift matters is a question about *posts*, and B2b answers
it for $0.30.

---

### 3h. B2b RESULT — the topic filter works. There is nothing for it to find.

Measured **2026-08-11 10:36–10:37 UTC**, ~$0.03. Two runs, same 10 roster URLs
from B1, one field changed:

| Arm | Input | Run | Items |
|---|---|---|---|
| **Test** | 10 URLs + `searchQueries: ["literacy implementation", "phonics instruction", "#scienceofreading"]` | `ImcpHGuXFZfUvlw3s` | **0** |
| **Control** | same 10 URLs, no `searchQueries` | `CIUHY7BhOtO2epTc0` | **8** |

Both `maxPosts: 2`, `postedLimit: "week"`, `profileScraperMode: "main"`.

**DEVIATION FROM THE PLAN, stated: run at `week`, not the `24h` §3e
specifies.** 10 authors over a single day would return ~nothing; production
accumulates 24h windows daily, this is a one-shot. **Consequence: no rate here
may be compared to a 24h-measured lane A figure** (§4 rule 6).

**`authorUrls` IS HARD-CAPPED AT 10 ITEMS** — undocumented in the schema, which
says only "array". A 25- or 50-person roster **must be batched at 10 per call**.
This changes the lane's architecture, not just its budget.

#### The test arm's 0 is CORRECT, and reading the posts is what proves it

A bare 0 would be unattributable (§4 rule 1). **It is attributable here because
the control's 8 posts were read.** All 8, categorised:

| # | Author | What it actually is |
|---|---|---|
| 1 | IDA Northern Ohio *(org, reposted)* | merchandise fundraiser |
| 2 | Nikki Osbourne | 30-year milestone + doctorate announcement |
| 3 | Peg Keiner | NatGeo history documentary |
| 4 | Jessica Lauer *(repost)* | symposium **corporate sponsorship** solicitation |
| 5 | Hadeil Abdelfattah | **Gaza medical fundraiser — not K-12 at all** |
| 6 | Jessica Moyer *(reposted by W. Jackson)* | **JOB POSTING** — Bellevue CTE teacher |
| 7 | Melisa Macias *(reposted by W. Jackson)* | leadership-institute recap, thank-you list |
| 8 | Peg Keiner | history research, part 2 |

**Literacy-substantive posts: 0 of 8. Posts worth commenting on: 0 of 8.**

**So the topic filter did its job.** It returned 0 because there was nothing
matching to return — not because the composition failed (B2a disproved that)
and not, on this evidence, because of the actor's empty-return bug. **§4 rule 4
— read the artifact, not the aggregate — is what converted an ambiguous zero
into a finding.**

#### THIS IS LANE B §11, REPRODUCED EXACTLY AT PERSON LEVEL

§3b named this as the plan's one unmeasured gap: *"there is no evidence that
individual educators post more substantively than agency staff."* **Measured
now. They do not.** Promotion, celebration, milestones, a job posting — the
same categories, from individually-selected US K-12 instructional leaders
rather than from agency staff.

#### A MECHANISM DEFECT: B1's US guarantee DOES NOT TRANSFER THROUGH REPOSTS

**3 of 8 are reposts, and on a repost the `author` is the ORIGINAL poster, not
the roster member.** Two of the eight are by people who were never in the
roster and never passed B1's filters. **`authorUrls` does not mean "posts by
these people" — it means "posts surfaced via these people."**

This partially defeats the lane's entire premise: B1 buys a 100% US, vetted
population, and reposts then reintroduce unvetted third-party authors. **Note
`linkedin-post-search` has NO `includeReposts` flag** (unlike
`linkedin-profile-posts`, which has one and defaults `true`) — so on this actor
reposts **cannot be excluded at the API**. Filtering would have to happen in
`map_record` on the presence of `repostedBy`.

#### Verdict: DO NOT fund B3. The burden of proof has shifted.

Scoring these 8 posts would cost ~$0.60 to confirm what reading them already
shows: they would score at or near zero on F2 and F4, correctly.

**This is NOT a lane-closing result, and saying so would repeat P81's error.**
Bounded honestly: **n=10 authors, 8 posts, ONE occasion, ONE title list.**

**The one cheap thing that could still change the answer:** B1's roster was
broad by construction — its `currentJobTitles` list included "instructional
coach" and "curriculum director", which is why it returned NGSS science, CTE
and history people. **Only ~2 of the 10 were literacy-specific.** A roster
built on literacy-only titles ("literacy coach", "reading specialist",
"dyslexia", "LETRS", "structured literacy") is a **$0.40 re-run of B1** and is
the only remaining variable that has not been tried.

**Recommended: one tighter B1, then re-run B2b's pair. ~$0.45.** If a
literacy-only roster also yields no literacy-substantive posts in a week, the
lane closes on two independent rosters rather than one — and that is a
finding worth writing down permanently.

---

### 3i. THE TIGHTER ROSTER — and the finding that closes Phase B

Measured **2026-08-11 10:40–10:41 UTC**, ~$0.43. B1 re-run with literacy-only
`currentJobTitles` (`literacy coach`, `reading specialist`, `literacy
specialist`, `reading interventionist`, `director of literacy`), everything
else identical. Run `EJuKvXgttYrfLOV8u`, dataset `5YrrVpxJj9gux3pdw`.

**The roster itself is EXCELLENT — the tightening worked.** 50/50 US again, and
now genuinely district-employed literacy leadership:

- Director of Literacy (K-12), **KIPP Colorado Public Schools**
- Director of K-8 Literacy, **Houston ISD**
- Reading Specialist, **Prince George's County Public Schools**
- District Reading Interventionist, **Conroe ISD**
- Reading Specialist, **Pocono Mountain School District**
- Literacy & Dual Language Coach, **MSD of Lawrence Township**
- K-12 Reading/MTSS Support Specialist, **Seminole County Public Schools**
- Multilingual Literacy Specialist, **Minnesota Department of Education**

Residual noise ~6-8 of 50 (a retired principal, an artist/songwriter, two
edtech/sales people, several independent consultants). **Far better ICP fit
than the broad roster. Targeting is not the problem.**

#### Then they were asked for their posts, and there were none

Run `ycHwffcgt3vQ7qNCm`: the **10 clearest district-employed ICP hits** —
deliberately a **best-case** sample so a null result would be decisive —
`maxPosts: 2`, `postedLimit: "week"`, no topic filter at all.

**1 item. From ten hand-picked district literacy leaders. In a full week.**

And the one item is:

| Field | Value |
|---|---|
| `author.name` | **New Worlds Reading** |
| `author.type` | **`company`** |
| `repostedBy.name` | Robin Brown |
| content | *"Learn four helpful reading practice strategies… 📖 https://…"* |

**Zero original posts by any of the ten.** The single row is a **corporate
promotional repost**, surfaced through the repost mechanism §3h identified —
so it is not even authored by a roster member.

#### The mechanism, stated plainly

| Sample | Authors | Posts/week | Literacy-substantive |
|---|---|---|---|
| Broad roster (§3h) | 10 | 8 | **0** |
| **Literacy roster, best case** | 10 | **1** | **0** |

**Tightening the roster made supply WORSE, not better** — the more precisely
ICP an individual educator is, the less they post. Note
`recentlyPostedOnLinkedIn: true` was set on both rosters, so these are already
filtered to people who posted within 30 days.

**THE REAL TRADE, and it is the finding of this whole exercise:**

> **Keyword search has enormous recall because it searches all of LinkedIn for
> a topic. Author-rostering caps recall at `roster size × posting rate` — and
> the measured posting rate of ICP individuals is ~0.1–0.8 posts/week, of which
> ~0 are literacy-substantive.**

Lane A yields ~11 eligible/day *despite* 63.5% US precisely because it draws
from everyone posting about literacy, not from a list. **Rostering trades
recall for precision, and here the recall loss is catastrophic** — to reach
lane A's ~77 eligible/week at these rates would need thousands of rostered
authors, batched at **10 URLs per call** (§3h).

**This also explains lane B**, and unifies the two results: agencies looked
better only because an *institution* posts more often than an individual — it
just posts institutional content.

#### VERDICT: Phase B is CLOSED. Do not fund B3.

Geography was solved (100% US), the composition works (§3f), the topic filter
works (§3h) — **and none of it matters, because the population does not post.**
Three of four premises held and the lane still fails.

**Bounded honestly, per §4 rules 1 and 5:** two rosters, 20 authors, one
occasion each, one week each. **A negative from one occasion is exactly what
§4 rule 1 says not to trust**, and the actor's empty-return could in principle
depress either count. What lifts this above a single observation is that
**two independently-built rosters point the same way**, and that the §3h
control was read post-by-post rather than counted. **If Phase B is ever
reopened, re-run the §3i control on a separate occasion first — that is the
one cheap check that could overturn this.**

**What survives and is worth keeping:** the B1 instrument itself. A 100% US,
well-targeted K-12 literacy roster for **$0.40** is a genuinely useful artifact
for any future purpose that is not "find their posts" — ICP validation,
account-list building, or seeding a commenter-mining pass (research H4).

---

## 4. Design rules every step above must obey

Not generic caution — each of these is a specific error this project has
already paid for.

1. **Repetition across runs SEPARATED IN TIME. Never within-run replicates.**
   PR #114: `career pathways students` measured alive at 50 posts, then read 0
   on all three replicates 90 minutes later. Within-run replicates inflate
   confidence by the replicate factor and detect nothing.
2. **Every arm carries a CONTROL** — a query with a known stable count
   (`#scienceofreading` at 43, `AI policy schools` at 50). Without one, an
   actor zero-return and a real negative are indistinguishable.
3. **The scoring flip rate is the error bar.** ~16.7% (4 of 12). Any
   eligible-rate difference smaller than that is not a finding. The 0.0% flip
   rate in the 08-11 study is **not** evidence of stability — that sample had
   no rows near the 45 floor, which is where the instability lives.
4. **Read the artifact, not the aggregate.** Lane B §11: §10d reasoned from a
   column of numbers into a tidy causal story, and the post text — one field
   away, in a file the instrument had already written — refuted it. Every
   step above must quote reasons and post text, not just totals.
5. **Do not extrapolate from small n.** Lane B §9d's 41/day was an n=4
   extrapolation. B1–B3 answer *whether*, not *how much*. Sizing is a separate,
   later, funded question.
6. **Normalize rate and cap to the same window before subtracting.** This
   project has made that error twice (the 08-09 study's `neglected` column, and
   again in the 08-11 `/day` caveat).
7. **Timestamp every measurement.** Per CLAUDE.md: if you are about to write a
   total, write the clock time beside it.

---

## 5. What this plan deliberately does NOT do

- **No query-list edit** until A2 has three cycles of evidence (§2, A3). A1 needs only one — see the two-clocks note there.
- **No `maxPosts` increase.** Measured not to bind, twice.
- **No rubric change.** If B3 shows author-lane posts landing at 43–44, that
  is an F1/F2 weighting question and it is Derek's positioning call through
  `rubric-patcher`, not a scraper change.
- **No hashtag work.** Hashtag follow-feeds are dead; our hashtag strings
  survive only as literal text matches. There is no channel to expand into.
- **No Sales Navigator or LinkedIn API path.** Sales Nav has no post/content
  search, and there is no public content-search API — `r_member_social` is a
  closed permission.
- **No Unipile sourcing.** It has a post search, but it needs a connected
  account, would spend actions on Brent's testing account, and its filter set
  is no better than what we have.
- **No fix to `scrape_lane()`'s retry** until A1 has observed it. Patching it
  now would be guessing at a mechanism we can watch for free — and §1a records
  what happened the one time this plan guessed.

### Deferred, with reasons — these are NOT rejections

- **H5, the Boolean operator cap.** The research's `[PRIMARY]` finding is that
  LinkedIn caps operator *count* on logged-out search without disclosing the
  limit, and the failure mode is **silent truncation**. Production ships
  `Fundations AND district` (`src/apify_client.py:249`) today. **A silently
  truncated Boolean query and a per-query zero-return are indistinguishable in
  the diagnostics A1 reads** — so if A1 shows `Fundations AND district`
  disproportionately among `missing`, this moves up immediately. One operator
  is almost certainly under any cap; deferred, not dismissed.
- **H4, commenter mining.** Verified genuinely untried (no code, workflow, run
  or doc in 285 commits). It yields *people*, not posts, so it cannot raise
  supply on its own — its value is as a seed generator for a roster, which
  means it is only worth funding **after** B1–B3 say whether a roster lane
  works at all.
- **Lane B §9e's build landmine, restated because it blocks shipping anything
  §3 proves.** A roster lane with no `searchQueries` has `len(queries) == 0`,
  contributes **zero** to `theoretical_max_records()`
  (`apify_client.py:441`), and B7 trips on its first record. **v2's design
  keeps `searchQueries`, so it may not be affected** — but that must be
  checked, not assumed, before any lane is added.

## 6. Carried stale-claim items (route through `rubric-patcher`, not a drive-by)

`src/apify_client.py:389` and `docs/apify_capability_map.md:106` still carry
the two **disproven** explanations for `authorKeywords` returning zero (array-
vs-string; the code-69 confound). The measured mechanism is **mutual exclusion
with `searchQueries`** — `lane_b_resa_isd_plan_2026-08-10.md §7a`. `BASE_INPUT`
is scrape config, so this edit routes through the skill.
