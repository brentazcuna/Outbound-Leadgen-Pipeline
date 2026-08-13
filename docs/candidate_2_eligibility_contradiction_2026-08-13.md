# Candidate 2 — "eligible" is defined two incompatible ways. **DECIDED, P96.**

> **RESOLVED 2026-08-13, same day.** The deferral below was lifted once the
> disagreement rate was actually measured: **1 disagreement across 346
> post-guard rows**, inside the stated
> error bar, so neither choice re-based the in-flight P86 read. Decision and
> evidence: `docs/adr/0001-eligibility-stays-in-action-tier.md`.
>
> - **`is_eligible(ACTION)` is canonical.** Zero call-site changes.
> - **`Total_Score >= 45` is MEASURED EQUIVALENT, not rejected.**
> - **NO eligibility module was built.** The architecture review recommended
>   one; it fails the deletion test, because `action_tier` already owns the
>   question. The defect was one prose surface, not scattered code.
> - `CONTEXT.md` gains an **Eligibility** term (P88-bound);
>   `apify_client`'s block becomes a sentinel-delimited citation guarded by
>   `check_eligibility_guidance`; `scoring.py`'s seed sentence is corrected.
> - **Candidate C of the same review loses its motivation** — both harnesses
>   already compute the canonical definition, so nothing changes in either.
>
> The original write-up follows unchanged, because its measurements were right
> and its framing is what the ADR argues against.

---

**Written 2026-08-13. Brent's call: report only, decide later — deliberately
not mid-flight, because the P86 three-cycle keyword read is running right now
on one of the two definitions.** No code was changed. Master `ca8c524`,
suites 1465 / 78 / 25.

This file exists so the decision can be made from measurements rather than
re-derived, and so the contradiction is not lost the way the supersede-writer
sighting was lost twice.

---

## The candidate, and where its framing is wrong

From `docs/handoff_scrape_seam_refactor_2026-08-12.md`:

> **Eligibility is stated five times in four modules and the statements
> disagree** (`Total_Score >= 45` is read by nothing downstream;
> `is_eligible(ACTION)` is the real gate). *Strong.*

**The parenthetical is right. The headline is wrong, and the difference
matters for what the fix would be.**

**THE CODE DOES NOT DISAGREE WITH ITSELF.** Every gate — production and
harness alike — computes the same thing:

| Site | What it does |
|---|---|
| `src/generation.py:110` | `action_tier.is_eligible(r["ACTION"])` |
| `src/scoring.py:228` | same |
| `src/scoring.py:581` | same |
| `keyword_yield.py:404` | same, against the joined sheet row |
| `measure_keyword_candidates.py:393` | same, against the scored result |

Five call sites, one definition, already centralized in `src/action_tier.py`
— which exists precisely because the ladder used to be stated four times and
compared zero times. **That consolidation already happened.** There is no
scattered-copies defect left to fix.

**`Total_Score >= 45` is read by nothing downstream: CONFIRMED.** The only
`45` in production code is `action_tier.USUALLY_ENGAGE_MIN`, consumed inside
`plain_tier`. No gate reads a Total threshold.

---

## What IS wrong: one prose surface contradicts every call site, in the imperative

`src/apify_client.py:430-439`, in the block headed *"HOW TO READ THE RESULT --
and this is the part to get right"*:

> **ELIGIBLE IS `Total_Score >= 45`, COLUMN I. Not the ACTION label.**
> `src/scoring.py:324` — "the only threshold that decides anything." ACTION is
> derived from the score and the two have a documented history of disagreeing
> [...] Auto-skips write `Total_Score = 0` rather than overriding the label, so
> `>= 45` excludes them for free — no separate filter needed [...]
> Group column I >= 45 by column AA.

**No harness implements this.** Both read `ACTION`.

**This is not archival.** It is the stated method for the **P86 three-cycle
keyword read that is mid-flight as of 2026-08-13** — so the plan and the tools
currently disagree about what the study is measuring.

### Three defects inside that block

1. **The cited line reference is stale.** It points at `src/scoring.py:324`.
   The quoted sentence — *"the only threshold that decides anything"* — is at
   **line 388**, and P93 moved it further down the file. A line number in prose
   is a claim with no owner; this is the P94 family exactly.
2. **The auto-skip argument does not survive checking.** It offers `>= 45` as
   excluding auto-skips "for free — no separate filter needed." But
   `is_eligible(ACTION)` **already excludes them**: an auto-skipped row is
   `ACTION = Skip`, which is not in `ELIGIBLE_ACTIONS`. The stated advantage
   over the alternative is not an advantage over the alternative.
3. **The stability argument is conceded in the same block.** It cites a ~16.7%
   ACTION flip rate at identical input, then writes *"with the 45 floor sitting
   exactly where the variance is."* Both instruments are noisy at the boundary;
   the block does not establish that one is less so.

---

## The two definitions genuinely disagree, in BOTH directions

Not hypothetical — the mechanism is in the code and one direction is measured.

| Case | `Total >= 45` | `is_eligible(ACTION)` |
|---|---|---|
| 43-44 rounded UP to `Usually Engage` (Patch 34) | ineligible | **eligible** |
| 62 labelled `Monitor` | **eligible** | ineligible |
| Auto-skip (factors zeroed) | ineligible | ineligible — **agree** |
| Patch 46 promotion, Patch 30 downgrade | eligible | eligible — **agree** |

**The band-mismatch guard cannot close this**, by design: it skips
`TIEBREAKER_ZONES` wholesale and honours the `Auto_Skip_Reason` escape hatch,
which is exactly where the two disagreements live. It also never promotes.

**Measured, one direction:** `docs/scored_posts_review_2026-08-05.md` — *"Eleven
rows earned an eligible score and never became comment candidates"*, Totals up
to 53, ten of them `Monitor`. That review is what motivated the band-mismatch
guard. Its own heading is a **third** framing of the word: "eligible score",
meaning the Total sense.

**Not measured:** the residual disagreement rate *since* the guard shipped.
Nobody has counted it. That number is the single most useful input to the
decision and it does not exist yet.

---

## What each definition actually answers

They are not competing answers to one question. They are answers to two.

- **`is_eligible(ACTION)` — "did this row become a comment?"** It is the literal
  supply gate; `action_tier.py:48` calls it *"the whole comment-supply gate --
  the only place 'does this row make a comment' gets decided."* For measuring
  supply, it is true by construction.
- **`Total_Score >= 45` — "did this row deserve to become a comment?"** A
  scoring-quality question. It counts rows the pipeline *should* have used,
  including ones it dropped.

**A keyword study can legitimately want either**, and that is why this is a
decision rather than a bug. What is not legitimate is the current state: one
name, two meanings, and a prose block instructing a method nothing implements.

---

## The options, as they stood when this was written

1. **`is_eligible(ACTION)` canonical.** Matches all five call sites; the
   in-flight P86 read stays valid and needs no re-run. Correct the
   `apify_client` block, withdraw the auto-skip argument, fix the line
   reference, and bind the definition mechanically (a `count:`-style marker
   against `action_tier.ELIGIBLE_ACTIONS` would do it — P94's device already
   exists). Keeps the noisier instrument.
2. **`Total_Score >= 45` canonical.** Change both harnesses to join column I.
   **Invalidates the in-flight P86 cycles**, which were measured the other way,
   so that read restarts.
3. **Both, named separately** — "scored-eligible" vs "supply-eligible", with
   every surface saying which it means. Most honest, most work, forces a
   decision at every call site.

**Whichever wins, two things need doing that no option avoids:** the stale
`scoring.py:324` reference, and the fact that the memory note
`measure-keywords-in-production-not-sweeps` currently records the
`Total_Score >= 45` version as settled fact.

---

## Do not lose this

**The contradiction is invisible from any single file.** `action_tier.py` reads
as authoritative and is; `apify_client.py`'s block reads as authoritative and
contradicts it; the harnesses quietly follow the first. Nothing compares them,
which is why this survived long enough to become the documented method for a
live study.

**Nothing here is urgent and nothing here is safe to guess at.** Settle it when
the P86 read completes — and re-read this file rather than re-deriving it, since
the residual-disagreement rate it flags as missing will still be missing.
