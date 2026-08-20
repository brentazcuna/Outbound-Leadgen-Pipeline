# Domain language

The words this pipeline's code and docs should use for its own concepts, so
that a module, a rubric rule and a commit message all mean the same thing by
the same term.

**This file is new and deliberately partial.** It was started 2026-08-04 while
introducing the author-profile module, and seeds only the terms that arc
needed plus the few existing ones required to make those make sense. Add terms
when you name something, not in a big sweep. Nothing here is a rule — the
rules live in the four model-facing surfaces (see CLAUDE.md, "do not add a
fifth surface"). **This file must never state a comment or scoring rule**; it
names concepts, and points at where each is enforced.

## Author

**Author Profile** — everything known about the person behind a post, derived
purely from the Apify `author` object. Lives in `src/author_profile.py` as the
frozen `AuthorProfile` dataclass. It reports *facts and named absences only*
and contains no ICP judgment: no tiering, no ICP_Unverified verdict, no
knowledge of what a school district is. If it ever grows a keyword list of
organization types, that is a design regression.
<!-- binds: dataclass:src.author_profile.AuthorProfile -->

**Primary Company** — the author's current main employer, taken as
`experience[0].companyName`. **A proxy, and documented as one** in the module
docstring: LinkedIn orders `experience` with the current/most-prominent role
first, which is what the field approximates. Recoverable on 99.0% of rows
(measured 2026-08-04, 383 rows).
<!-- binds: emits:AUTHOR_CURRENT_COMPANY -->

**Concurrent Position** — a further `experience` entry whose `endDate.text` is
`Present`. 46% of authors have at least one. Note the word: a *position*, not
an organization. Code cannot tell whether two company strings name the same
employer, and deliberately does not try — that reading is the scoring model's.
<!-- binds: emits:AUTHOR_CONCURRENT_COMPANIES -->

**Data Gap** — a named absence in an Author Profile, drawn from a fixed
vocabulary (the `GAP_*` constants). Descriptive, never a verdict: a gap says
what is missing, and the scoring model decides what that means. Gaps exist
because a blank field is otherwise indistinguishable between "genuinely
absent" and "our parser broke" — which is exactly how a 100%-blank
`AUTHOR_CURRENT_COMPANY` went unnoticed for weeks.
<!-- binds: constants:src.author_profile.GAP_ -->

**ICP_Unverified** — the scoring model's verdict that an author's fit could
not be confirmed. Decided in the rubric, enforced as a downgrade in
`src/scoring.py:_verify_scores` (Patch 30). Costs no throughput: the
generation gate accepts both `Engage` and `Usually Engage`. **Not** the same
thing as a Data Gap — a gap is an input to this decision, not the decision.

## Posting identity
<!-- binds: callable:src.scoring._verify_scores -->

**Posting Account** — an account this pipeline posts *from*. Lives in
`src/posting_account.py` as the frozen `PostingAccount` dataclass, one per row of
the `Accounts` tab. **Not** an `Author Profile`: that describes the *lead* we are
commenting at, this describes *us*, the identity we are commenting as. Both use
the word "author" (LinkedIn's API names a post's author `author`), and nothing
mechanical would catch the two being confused.

Reports facts and named absences only, in the same register as `Author Profile`:
a blank per-account cap is `None` ("fall back to Config"), never `0` ("post
nothing"), and `Enabled` **defaults closed** — the opposite direction from
`config.generation_enabled`, because a half-filled account row must never
silently start posting as a real person.
<!-- binds: dataclass:src.posting_account.PostingAccount -->

**Assignment vs. Attribution** — two different facts about one comment, and they
are deliberately two columns on `Comment_Review_Queue`, not one.
*Assignment* (`Assigned_Account`, AB) is **intent**: which account a comment is
meant for. Optional; blank means "no preference, the poster picks".
*Attribution* (`Posted_By_Account`, AC) is **fact**: which account it actually
posted from, written by `poster.run` on success only — a failed attempt has
nothing to attribute. A row where the two disagree is a comment that posted from
an account it was not meant to; collapsing them into one column makes that
unobservable. Both hold the Unipile account id; the Engagement Log's `Posted_By`
holds the display name instead, because that tab is the human-facing one.
<!-- binds: member:src.core.QUEUE_COLUMNS#Assigned_Account -->
<!-- binds: member:src.core.QUEUE_COLUMNS#Posted_By_Account -->

## Scraping

**Scrape Result** — what one `scrape_lane` call produced: the raw records, the
finish time (the **max** across every actor call the request made, never the
last one), the per-run metadata — run id, dataset id, `usageTotalUsd`, one
entry per actor call rather than one per request — and the Empty Returns as
its named absences. It reports; it decides nothing. Returned as a frozen
dataclass in the same register as `Author Profile` and `Posting Account`.

**BUILT 2026-08-13**, as decision 3 of
`docs/handoff_scrape_seam_refactor_2026-08-12.md`. This entry was written on
2026-08-12 describing the concept in the present tense while `scrape_lane`
still returned a 3-tuple, so the binding below was inverted to assert the
type's **absence** — which meant the P88 glossary check failed the moment the
dataclass landed, forcing whoever built it to come back and correct these
words. That is what happened, and the inversion is now gone: the binding
asserts the type exists and is frozen.

`retried` is the field that carries the least obvious fact. `still_missing`
being empty is ambiguous on its own — it means "nothing stayed empty" after a
retry and "no retry was attempted" under `raw=True` — so the flag is what
separates a clean result from an un-retried one. Reading `still_missing`
without it is how a raw reading gets mistaken for a production one.

Per-run metadata belongs in the result rather than somewhere a caller digs out
of the Apify run-list API afterwards, because it carries a measurement that is
otherwise expensive to recover: a zero-result run costs exactly `$0.00105`
(vendor pay-per-event schedule), which makes per-query zero rates readable for
free and retention-proof.
<!-- binds: dataclass:src.apify_client.ScrapeResult -->

**Empty Return** — a query that came back with **zero rows while the actor run
SUCCEEDED**. Not an error, and that is the whole point of naming it: the run is
green, the dataset is simply short, and nothing raises. That is why it went
unseen long enough to produce a corpus of keywords recorded as "measured dead"
that were never shown to be dead — the same reason `Data Gap` exists, one stage
earlier.

An Empty Return that the retry fixed is **recovered**; one that survives the
retry is **still empty**. Only the second is evidence about the query, and even
then weakly: measured 2026-08-12, the serial zero rate on demonstrably-alive
keywords is 30.0%, so a single Empty Return leaves a ~30% chance the string is
simply a lost draw.
<!-- binds: callable:src.apify_client.scrape_lane -->

**Retried vs raw** — a scrape request either retries its Empty Returns once
(production's behaviour, and the default) or does not (**raw**). The two answer
different questions: retried tells you what a string is worth *in production*,
raw tells you how unreliable the actor is. Both are wanted, which is why the
choice is an argument at one seam rather than two functions — for three weeks
every measurement harness took the raw path without ever deciding to, and every
keyword verdict this project holds was recorded from it.

## Scoring input
<!-- binds: callable:src.apify_client.scrape_lane -->

**Scoring Input Contract** — the exact field set sent to the scoring model.
It has three statements that must agree: what `src/scoring.py:_post_block`
emits, what the rubric's `**Input format:**` block declares, and what
`rubrics/field_map.md` maps. `surface_preflight.check_scoring_input_contract`
enforces the agreement; the emitted set is obtained by *calling* `_post_block`,
never by reading its source.
<!-- binds: callable:src.surface_preflight.check_scoring_input_contract -->

**Rubric Input vs. Sheet-only Field** — a scraped field either reaches the
scoring prompt (rubric input) or only the Scored Posts sheet (`[sheet-only]`
in `field_map.md`). The distinction was invisible until 2026-08-04.

**The example this entry used to give is now WRONG, and the correction is the
better illustration.** It read: *"`AUTHOR_LOCATION` is scraped and stored, and
the model still performs Patch 8's non-US auto-skip by inference because the
field never reaches it."* That was true when written and **Patch 52 ended it**
(2026-08-05, `field_map.md` v1.7): the `[sheet-only]` marker was removed,
`_post_block` emits `AUTHOR_LOCATION` (`src/scoring.py:255`), and the emitted
set went 12 keys to 15. A test pins it.

Keep the entry, because the *distinction* is still real and still enforced —
`POST_URL` and `QUERY` are genuine `[sheet-only]` fields today. But note what
the stale example demonstrates: a field's side of this line **moves**, and a
claim about which side it is on has a shelf life. Three places stated the old
version as fact — this file, `surface_preflight.check_scoring_input_contract`'s
docstring, and `rescore_sample.py` — and the preflight docstring had already
self-corrected `QUERY`'s half of the same sentence while leaving
`AUTHOR_LOCATION`'s standing. **Half-corrected is the shape to watch for.**
<!-- binds: emits:!QUERY -->

## Scoring output

**Eligibility** — whether a scored row becomes a comment candidate. It is
`action_tier.is_eligible(ACTION)`, i.e. `ACTION in {Engage, Usually Engage}`,
and nothing else. This is the whole comment-supply gate — no other rule
decides supply. Its readers are `generation.py`, `scoring.py` (twice), both
keyword harnesses, and `calibrate_icp_proxy.py`. **That list is descriptive,
not a count to rely on:** an earlier version of this entry said "five call
sites" and missed `calibrate_icp_proxy.py`. Nothing derives the number, so do
not cite one — grep for the symbol.

**`Total_Score >= 45` is NOT this, and the distinction cost a real
contradiction.** 45 is `USUALLY_ENGAGE_MIN`: the threshold deciding which
*tier* a Total plainly earns, consumed inside `plain_tier` and read by no gate.
Until 2026-08-13 `src/apify_client.py` instructed the opposite in the
imperative — *"ELIGIBLE IS `Total_Score >= 45`, COLUMN I. Not the ACTION
label."* — and that instruction was the documented method for a live keyword
study while every harness computed the other thing.

**MEASURED EQUIVALENT, which is why the contradiction survived: 346 post-guard
rows (2026-08-06 → 08-12, Scored Posts I/J, read 2026-08-13) disagree on ONE
row** — a Total of 43 labelled `Usually Engage`, inside the zone the
band-mismatch guard deliberately skips. Zero rows disagreed the other way, so
that guard fully closed the eleven-row defect that motivated it. Both
definitions were nearly right, which is exactly why neither being canonical was
noticed.

The **count** is complete on two columns, because each definition reads only
one of them. *Why* that row disagrees was **not** adjudicated — that needs
`ICP_Unverified` and the factor columns, per the standing two-column rule.

`Total_Score >= 45` is recorded as **measured equivalent, not rejected** — a
future session should not reopen it as an untested alternative. See
`docs/adr/0001-eligibility-stays-in-action-tier.md`.
<!-- binds: callable:src.action_tier.is_eligible -->
<!-- binds: member:src.action_tier.ELIGIBLE_ACTIONS#Engage -->
<!-- binds: member:src.action_tier.ELIGIBLE_ACTIONS#Usually Engage -->
<!-- binds: member:!src.action_tier.ELIGIBLE_ACTIONS#Monitor -->

## Spending

**Pricing Home** — the one place every dollar-cost figure this pipeline uses
is declared: `src/pricing.py` (#277). The four `claude-opus-4-8` per-M-token
rates (input, output, 5-minute cache write, cache read) and the flat Apify
`COST_PER_POST_USD` used to be declared repeatedly across the billed-estimate
scripts — the same drift shape `daily_post_cap`'s sheet-vs-code doubling
warns about in CLAUDE.md, agreeing today only because someone kept three
copies in sync by hand. Every caller now imports from here instead. Pure: no
I/O, no sheet reads, safe to import from a script that is itself forbidden
from importing the sheets module.

`price_snapshot` prices a `src.claude_api` token-usage snapshot (or delta)
by summing each of the four token classes — cache-read, cache-write,
uncached-input, output — at its OWN rate. It never lumps the three input
classes into a single blended rate: a cache write costs 1.25x uncached
input and a cache read costs 0.1x, so averaging them would misprice any
call that ever touches the cache, which in this pipeline is nearly all of
them after the first call in a batch.
<!-- binds: callable:src.pricing.price_snapshot -->

**Cost Capture** — how a daily cycle's Anthropic spend is attributed to a
STAGE without instrumenting the client (#280). `src/claude_api.py` accumulates
token counts into one process-global counter, reset once per cycle and
hash-keyed so it cannot say which stage a call belonged to. `main.daily()`
runs the three model stages (scoring, generation+repair, verifier) in
sequence, so a `snapshot_cache_stats()` DELTA taken tightly around each stage
call — `cache_stats_delta(before, after)`, fed to `pricing.price_snapshot` —
is that stage's spend, with no new state inside the client. Apify's side needs
no proxy: `ScrapeRun.usage_total_usd` is the vendor's ACTUAL charge (#279), so
`cost_apify` is real dollars while the three Anthropic cells are a token×rate
estimate — only the latter can drift from the Console.
<!-- binds: callable:src.claude_api.cache_stats_delta -->

**`cost_per_post`** — the headline unit cost: a trailing-7-ET-day rate, spend
over posted comments (#281). It is a JOIN, not an in-row division — the daily
Run_Log row's own `posted` cell is blank, because posts land in the queue's
`Posted_At` (written by separate poster wakes), so the numerator is a sum of
`cost_total` over the window's Run_Log rows and the denominator is a count of
queue rows posted in the SAME window (`ledger.counts_as_posted`, bucketed by
ET day). `cost_per_post_rate` owns the one window both share. Blank — never 0 —
when no post falls in the window (undefined, not free) and marked partial in
the notes during the forward-only cold start, when fewer than seven days of
cost history exist yet.
<!-- binds: callable:src.run_log.cost_per_post_rate -->

**Spend Gate** — a named environment variable one billed harness refuses to run
without. Seven scripts in this repo can spend real money (Apify credit or
Anthropic tokens) and each owns its own gate; the registry is
`src/spend_gate.py`, which records for every gate the script that owns it, what
the spending buys, and what happens when it is unset. **The unset behaviours
genuinely disagree** — the scrape-side scripts exit 2 having spent nothing, the
Anthropic-side ones exit 0 after printing a dry-run report — and the registry
records that disagreement rather than normalising it, because making seven
scripts uniform is a real decision with real blast radius and not a thing to do
on the way past.

Gate names are **disjoint across every script, by construction**: the registry
is keyed by gate name, so one confirmation authorising two scripts cannot even
be expressed. Membership is checked both ways against the names derived from
each script's own source, so a registered gate no script mentions is stale and
a gate a script reads that is not registered is invisible to every check.

**Nothing under `src/` imports this module, and a test asserts that absence.**
Production does not spend through these harnesses — `main.daily` scrapes
because scraping is its job — so gating the daily cycle on a confirmation
variable would halt the pipeline every morning. It is a `src/` module with no
`src/` caller, the same shape as `src/surface_preflight.py`.
<!-- binds: constants:src.spend_gate.GATES -->

**Spend Authorization** — proof that a gate was set *at the call site*, before
any billed work was reached, carried as an object rather than a boolean. It
names the gate that minted it, because "authorised by something" is exactly the
ambiguity a shared body cannot survive: `keyword_yield` and
`measure_keyword_candidates` share one `run_pass` and spend from two budgets.

The rule it enforces — *gates at the call site, never in shared code* — was
previously enforced by scanning `run_pass`'s source for four literal tokens.
That check is still there and still correct, but it is a property of **text**:
it tells you afterwards that nobody wrote an environment read into the shared
body. Requiring an authorization makes the billed call **unreachable** without
one the caller obtained by name. **It is not a security boundary**, and the
module says so: Python will let a determined caller reach the private mint,
exactly as `scrape_probe.py` already imports `apify_client._token`. What it buys
is that spending without a gate stops being an omission and becomes a statement
that shows up in a diff.
<!-- binds: dataclass:src.spend_gate.SpendAuthorization -->
