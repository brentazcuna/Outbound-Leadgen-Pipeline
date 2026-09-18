# Profile Watchlist — curated author allow-list (T5 / #262)

> **T5-4 UPDATE (2026-09-18): LANE IS LIVE; list TRIMMED 20 → 12.** The lane
> activated at #343 T6 (this header's "inert" framing predates that). At T5-4 the
> **8 hard-zero non-producers** were REMOVED per the T6 yield readout (never
> landed a comment + zero inbound over the lane's life): **Sean Elgut (#3),
> Dr. Chris Hobbs (#7), Jonathan Schoenwald (#9), Krishna R. D. (#10), Craig Davis
> (#11), Michel Lafrance (#13), Sarah (Wright) Sims (#15), Wade Hackl (#19)** in the
> table below. The two proven inbound converters (Dr. Nick Angel #6, Jackie
> Westerfield #12) and the rest of the producers stayed. The freed slots went to
> the new **cluster lane** (`PWC_AUTHOR_URLS`, see `docs/pwc_cluster_authors_seed.md`),
> so the ~20-author / 60-record footprint (and `theoretical_max_records`) is
> unchanged. The live `PW_AUTHOR_URLS` is now the 12 non-struck rows below.

**Status: LIVE (activated #343 T6; trimmed to 12 at T5-4).** This is the artifact
`apify_client.PW_AUTHOR_URLS` is sourced from. The "inert / still-a-draft" framing
that used to sit here is HISTORICAL; the "Open decisions" and "Activation contract"
sections below are likewise kept only for the record (marked DONE).

## Scope is settled — do not re-litigate

Private/independent/religious/international-school heads are **in-ICP** under the
V2 Profile-Watchlist rubric (Derek, finalized V2 tab 2026-08-23). The #262
"Derek must decide private-school scope" gate is **DISSOLVED** — that gate was
against the V1 literacy rubric; this feed scores on V2, which explicitly ratifies
these heads (auto-skip line 99; F1 Tier A Head-of-School = 45; geography does not
lower F1). So all producers below count, not just the public-district ones.

## Provenance

Every handle here is a **measured eligible-producer** — from #260's 123-author
ceiling probe (ranked by eligible-post count) plus the 2026-08-27 net-new run.
This is not an invented list; it is the concentrated ~19-of-118 tail that produced
**all** the eligible content in the probe (the other ~99 authors yielded zero).
The earlier "profile URLs are gone" note was wrong — #262's own seed table
carries them; they are transcribed below.

## The list — 12 LIVE handles (8 struck through = ❌ REMOVED at T5-4)

LinkedIn profile URLs, one per curated author. `_run_profile_scrape` chunks them
≤10 per actor call (`PROFILE_AUTHOR_URLS_MAX`). The 12 non-struck rows are the live
`PW_AUTHOR_URLS`; the 8 struck rows were dropped at T5-4 (zero producers, per the
T6 yield readout) and their slots went to the cluster lane.

| # | Elig | Author | URL | Role / scope |
|---|---|---|---|---|
| 1 | 9 | Kristy Lundström | https://www.linkedin.com/in/kristylundstrom | CEO & Head of School (private) |
| 2 | 4 | Shawn Joseph | https://www.linkedin.com/in/shawn-joseph-7217b32b | Superintendent, PGCPS (public) |
| 3 | 2 | ~~Sean Elgut~~ | ~~/in/sean-elgut-54a64731~~ | ❌ REMOVED T5-4 (zero producer) |
| 4 | 2 | Amy Foley | https://www.linkedin.com/in/amycatherinefoley | Deputy Head of School (private) |
| 5 | 2 | Joseph Carver | https://www.linkedin.com/in/josephcarver | Head of School, Academy of the Sacred Heart, Bloomfield Hills MI (private) |
| 6 | 2 | Dr. Nick Angel | https://www.linkedin.com/in/dr-nick-angel-879a583b1 | Superintendent, Grass Lake Community Schools (public) — ✅ inbound converter |
| 7 | 1 | ~~Dr. Chris Hobbs~~ | ~~/in/dr-chris-hobbs~~ | ❌ REMOVED T5-4 (zero producer) |
| 8 | 1 | Dr. Barrett Mosbacker | https://www.linkedin.com/in/bmosbacker | Head of School, Westminster Christian (private) |
| 9 | 1 | ~~Jonathan Schoenwald~~ | ~~/in/jonathan-schoenwald-3530398~~ | ❌ REMOVED T5-4 (zero producer) |
| 10 | 1 | ~~Krishna R. D.~~ | ~~/in/krishna-r-d-794a7811~~ | ❌ REMOVED T5-4 (zero producer) |
| 11 | 1 | ~~Craig Davis~~ | ~~/in/craig-davis-55631b12~~ | ❌ REMOVED T5-4 (zero producer) |
| 12 | 1 | Jackie Westerfield | https://www.linkedin.com/in/jackie-westerfield-544b0821 | Head of School, Grandview Preparatory (private) — ✅ inbound converter |
| 13 | 1 | ~~Michel Lafrance~~ | ~~/in/michel-lafrance~~ | ❌ REMOVED T5-4 (zero producer) |
| 14 | 1 | Kevin Lewis | https://www.linkedin.com/in/kevin-lewis-1b73b822 | Head of School, St. Andrew's Episcopal (private) |
| 15 | 1 | ~~Sarah (Wright) Sims~~ | ~~/in/sarah-wright-sims-2104b551~~ | ❌ REMOVED T5-4 (zero producer) |
| 16 | 1 | Dr. Cinde Lock | https://www.linkedin.com/in/dr-cinde-lock-014275112 | Head of School, Pickering College (private) |
| 17 | 1 | Emmanuel Texier | https://www.linkedin.com/in/emmanuel-texier-a54846b9 | CEO/Head, French-American School (private) |
| 18 | 1 | Joshua J. Clark | https://www.linkedin.com/in/joshua-j-clark-635581173 | Head of School, Landmark School (private) |
| 19 | 1 | ~~Wade Hackl~~ | ~~/in/wbhackl~~ | ❌ REMOVED T5-4 (zero producer) |
| 20 | — | Brian Graham | https://www.linkedin.com/in/brian-graham-ed-d | Superintendent, Grand Island Central SD, US (public) |

### Both former gaps resolved (2026-08-27, no billed scrape)

Recovered from the existing 08-27 `main`-mode run datasets (a **free** read of
stored Apify output, no new run):
- **Joseph Carver** → `/in/josephcarver` (Head of School, Academy of the Sacred
  Heart, Bloomfield Hills MI). The #260 "org/null id" was a Sales-Nav lead-URL
  artifact; his real member profile resolved cleanly under `main` mode.
- **Brian Graham** → `/in/brian-graham-ed-d` (Superintendent, Grand Island Central
  SD; the 08-27 net-new eligible). Author enrichment confirms US, F1-Tier-A role.

## Open decisions (gates on finalization / activation) — HISTORICAL (T6 gate DONE)

*Kept for the record; the lane is live and #1 is satisfied.*

1. ~~**Derek's eyeball** on the finalized 20~~ — DONE (T6 activation + the T5-4
   trim/verify pass). Who-belongs stays his taste call.
2. **Validation scrape (#262 AC) — optional, billed.** A one-off `main`-mode
   scrape of the full 20 to confirm F1 resolves to 45 under enrichment and the
   eligible rate matches the #260 ceiling. The 08-27 run already answered the
   F1-enrichment half (H5 = YES) for the authors it hit; a full-list confirmation
   is nice-to-have, not a blocker. **Cost decision — ask before running.**
3. **Expansion to ~30–40** by adding near-miss SoR/MTSS/literacy voices
   (Mosbacker, Lundström, Weiss near-misses surfaced in scoring).
   Explicitly ongoing, not one-shot — do not block the pilot on it.

## Activation contract (T6) — DONE (historical)

*This happened at #343 T6 (activation) and T5-4 (the trim). The `count:` markers
are now maintained by `surface_preflight.check_query_count_claims` against the
real lists, not hand-bumped; the numbers here (117/20/878) are stale and left only
as the original record.*
1. ~~Replace `PW_AUTHOR_URLS`~~ — done; now the 12 live rows above.
2. ~~Uncomment `PW_LANE` in `LANES`~~ — done (`PW_LANE` is ACTIVE).
3. ~~Bump the three `count:` markers~~ — superseded by the preflight check.
4. The lane never activated with a `PLACEHOLDER` URL — all 12 are real.
