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

**Status: REVIEW-READY DRAFT for the #348 PW lane (still wired inert).** This is
the artifact `apify_client.PW_AUTHOR_URLS` is sourced from. The lane is commented
out of the active `LANES` list, so nothing here is scraped yet — activation is the
**T6 / #343 human gate** (uncomment `PW_LANE`, bump the three `count:` markers).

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

## The list (20 confirmed handles)

LinkedIn profile URLs, one per curated author. `_run_profile_scrape` chunks them
≤10 per actor call (`PROFILE_AUTHOR_URLS_MAX`). Both former gaps (Carver, Graham)
are now resolved — see the note under the table.

| # | Elig | Author | URL | Role / scope |
|---|---|---|---|---|
| 1 | 9 | Kristy Lundström | https://www.linkedin.com/in/kristylundstrom | CEO & Head of School (private) |
| 2 | 4 | Shawn Joseph | https://www.linkedin.com/in/shawn-joseph-7217b32b | Superintendent, PGCPS (public) |
| 3 | 2 | Sean Elgut | https://www.linkedin.com/in/sean-elgut-54a64731 | Headmaster/Supt, Veritas Collegiate (private) |
| 4 | 2 | Amy Foley | https://www.linkedin.com/in/amycatherinefoley | Deputy Head of School (private) |
| 5 | 2 | Joseph Carver | https://www.linkedin.com/in/josephcarver | Head of School, Academy of the Sacred Heart, Bloomfield Hills MI (private) |
| 6 | 2 | Dr. Nick Angel | https://www.linkedin.com/in/dr-nick-angel-879a583b1 | Superintendent, Grass Lake Community Schools (public) |
| 7 | 1 | Dr. Chris Hobbs | https://www.linkedin.com/in/dr-chris-hobbs | Head of School, Indian Rocks Christian (private) |
| 8 | 1 | Dr. Barrett Mosbacker | https://www.linkedin.com/in/bmosbacker | Head of School, Westminster Christian (private) |
| 9 | 1 | Jonathan Schoenwald | https://www.linkedin.com/in/jonathan-schoenwald-3530398 | Head of School, Dawson School (private) |
| 10 | 1 | Krishna R. D. | https://www.linkedin.com/in/krishna-r-d-794a7811 | Head of School, Chesapeake Bay Academy (private) |
| 11 | 1 | Craig Davis | https://www.linkedin.com/in/craig-davis-55631b12 | Head of School, Mulgrave / Intl School of Vancouver (private) |
| 12 | 1 | Jackie Westerfield | https://www.linkedin.com/in/jackie-westerfield-544b0821 | Head of School, Grandview Preparatory (private) |
| 13 | 1 | Michel Lafrance | https://www.linkedin.com/in/michel-lafrance | Head of School (private) |
| 14 | 1 | Kevin Lewis | https://www.linkedin.com/in/kevin-lewis-1b73b822 | Head of School, St. Andrew's Episcopal (private) |
| 15 | 1 | Sarah (Wright) Sims | https://www.linkedin.com/in/sarah-wright-sims-2104b551 | Strategic Education Leader (ambiguous) |
| 16 | 1 | Dr. Cinde Lock | https://www.linkedin.com/in/dr-cinde-lock-014275112 | Head of School, Pickering College (private) |
| 17 | 1 | Emmanuel Texier | https://www.linkedin.com/in/emmanuel-texier-a54846b9 | CEO/Head, French-American School (private) |
| 18 | 1 | Joshua J. Clark | https://www.linkedin.com/in/joshua-j-clark-635581173 | Head of School, Landmark School (private) |
| 19 | 1 | Wade Hackl | https://www.linkedin.com/in/wbhackl | Supt of Education Services, Regina Catholic SD (public) |
| 20 | — | Brian Graham | https://www.linkedin.com/in/brian-graham-ed-d | Superintendent, Grand Island Central SD, US (public) |

### Both former gaps resolved (2026-08-27, no billed scrape)

Recovered from the existing 08-27 `main`-mode run datasets (a **free** read of
stored Apify output, no new run):
- **Joseph Carver** → `/in/josephcarver` (Head of School, Academy of the Sacred
  Heart, Bloomfield Hills MI). The #260 "org/null id" was a Sales-Nav lead-URL
  artifact; his real member profile resolved cleanly under `main` mode.
- **Brian Graham** → `/in/brian-graham-ed-d` (Superintendent, Grand Island Central
  SD; the 08-27 net-new eligible). Author enrichment confirms US, F1-Tier-A role.

## Open decisions (gates on finalization / activation)

1. **Derek's eyeball** on the finalized 20 (the curation sign-off). Scope is
   settled; who-belongs is a taste call that stays his. This is the T6 gate.
2. **Validation scrape (#262 AC) — optional, billed.** A one-off `main`-mode
   scrape of the full 20 to confirm F1 resolves to 45 under enrichment and the
   eligible rate matches the #260 ceiling. The 08-27 run already answered the
   F1-enrichment half (H5 = YES) for the authors it hit; a full-list confirmation
   is nice-to-have, not a blocker. **Cost decision — ask before running.**
3. **Expansion to ~30–40** by adding near-miss SoR/MTSS/literacy voices
   (Mosbacker, Lundström, Weiss near-misses surfaced in scoring).
   Explicitly ongoing, not one-shot — do not block the pilot on it.

## Activation contract (T6)

When this list is finalized and Derek signs off:
1. Replace `PW_AUTHOR_URLS` in `src/apify_client.py` with these confirmed URLs.
2. Uncomment `PW_LANE` in `LANES`.
3. Bump the three `count:` markers (117/20/878) in the same edit (as #312 did for
   V2) — the B7 ceiling auto-derives PW as `N_authors × maxPosts`.
4. The lane must **never** activate while any `PLACEHOLDER` URL remains in the list.
