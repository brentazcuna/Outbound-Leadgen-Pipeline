# PWC (Watchlist Cluster) author seed — DRAFT, UNVERIFIED

⚠️ **DRAFT — NOT wired into any scrape config.** These candidate LinkedIn profile
URLs were web-research-derived (public SERP titles + org sites; no LinkedIn login
or scrape). Every one must be **Derek-verified** (open the profile, confirm
person↔org↔role) before it enters the `PWC` lane (T5-4). Feeds the T5 spec
(`docs/spec_t5_watchlist_priority.md`).

**FINAL SCOPE — one leader per org (Derek 2026-09-18): the 10 kept are #1, 3, 5,
6, 7, 8, 9, 10, 11, 12.** Dropped for one-per-org: **#2 Joseph South** (ISTE — keep
Culatta) and **#4 Chaula Gupta** (Digital Promise — keep Brizard). #10 Fallon/SETDA
kept as placeholder but STILL needs URL-verify (likely departed). URL verification
gate remains before any of these enter a live scrape (ticket T5-4).

Verify column: mark ✅ / ✏️(fix) / ❌(drop) per row.

| # | Person | Org | Role | Profile URL | Conf | Verify |
|---|--------|-----|------|-------------|------|:--:|
| 1 | Richard Culatta | ISTE+ASCD | CEO | https://www.linkedin.com/in/rculatta/ | High | ⬜ |
| 2 | Joseph South | ISTE+ASCD | Chief Innovation Officer | https://www.linkedin.com/in/southjoseph/ | High | ⬜ |
| 3 | Jean-Claude Brizard | Digital Promise | President & CEO | https://www.linkedin.com/in/jean-claude-brizard-0080a810/ | High | ⬜ |
| 4 | Chaula Gupta | Digital Promise | VP & Chief Program Officer | https://www.linkedin.com/in/chaulagupta/ | High | ⬜ |
| 5 | Erin Mote | InnovateEDU | CEO & Founder | https://www.linkedin.com/in/erinmote/ | High | ⬜ |
| 6 | Demi Edwards | Education Reimagined | CEO & Co-Founder | https://www.linkedin.com/in/demi-edwards-06b4b964/ | High | ⬜ |
| 7 | Amy (Perry) DelCorvo | NYSCATE | CEO / Executive Director | https://www.linkedin.com/in/amyperrydelcorvo/ | High | ⬜ |
| 8 | Joan Wade | AESA | Executive Director | https://www.linkedin.com/in/joan-wade-668b4610/ | High | ⬜ |
| 9 | Denise Glyn Borders | Learning Forward | President & CEO | https://www.linkedin.com/in/denise-glyn-borders/ | High | ⬜ |
| 10 | Julia Fallon | SETDA | Executive Director | https://www.linkedin.com/in/juliafallon/ | **Med** | ⬜ |
| 11 | Tammy Maginity | MACUL | Executive Director | https://www.linkedin.com/in/tammy-maginity-23645351/ | High | ⬜ |
| 12 | Craig Spraggins | VSTE | Executive Director | https://www.linkedin.com/in/craig-spraggins-86b142256/ | High | ⬜ |

## Verifier flags
- **#10 Fallon (SETDA):** one source suggested SETDA may be searching for its next
  ED — confirm she still holds the seat, or replace with the current ED.
- **#12 Spraggins (VSTE):** THREE same-name profiles exist. Correct slug is
  `-86b142256` (ED, VSTE, started 1 Jul 2025). The others (`-087890130` Arlington
  Public Schools; `…-spraggins` DAF Digital Transformation) are the wrong people.
- **#2 South:** title updated to Chief Innovation Officer post ISTE/ASCD merger
  (was Chief Learning Officer) — cosmetic, confirm wording.
- ISTE and ASCD merged; #1/#2 public tags still read "ISTE."

## Apify probe findings (2026-09-18, ~$0.45 spend)
Ran `harvestapi/linkedin-company-employees` (VP/CXO/Owner filter) across the 10
cluster orgs to gauge leadership depth. Conclusion: **sourcing is unlimited —
~30–40 credible top leaders across the cluster (85 raw rows), far more than the
~10 watchlist slots.** Capacity, not sourcing, is the constraint. So the curated
list above stands; the probe is confirmation, not a replacement.
- Depth per org (real leaders): ISTE ~6-8, Learning Forward ~8-10, Education
  Reimagined ~5, Digital Promise ~5, AESA ~3; small orgs (NYSCATE, MACUL, VSTE)
  = ED only.
- ⚠️ **SETDA didn't resolve and Julia Fallon (#10) was ABSENT** from the pull —
  corroborates she may have departed. **Re-verify SETDA's current ED before use.**
- ⚠️ The actor returns **URN-form URLs** (`/in/ACwAAA…`), not vanity slugs.
  Confirm our post-search actor accepts URN form, or resolve to vanity, before
  wiring any probe-sourced URL.
- Optional credible extras the probe surfaced (2nd leader per org), if we want
  more than one person/org: D'Andre Weaver (Digital Promise, Chief), Emily
  Liebtag (Education Reimagined). Both need vanity-URL resolution + verify.

## VERIFICATION (2026-09-18, public-source pass)
Verified current role + slug against each org's own site / reliable 2026 sources.
- ✅ **CONFIRMED (8):** #1 Culatta, #3 Brizard, #5 Mote, #6 Edwards, #7 DelCorvo,
  #8 Wade, #11 Maginity, #12 Spraggins. (Row numbers = original table above.)
  - #12 Spraggins: slug `-86b142256` CONFIRMED as the VSTE ED; `-087890130`
    (Arlington Public Schools) is the WRONG person — do not use.
  - #3 Brizard: high confidence but on aggregators + a 2021 appointment (no 2026
    staff-page hit) — spot-check if zero-risk wanted.
- ⚠️ **STALE — role changed, DROP as listed:**
  - #9 Denise Glyn Borders (Learning Forward) — **RETIRED.** Current Pres & CEO =
    **Frederick Brown** (slug TBD — needs resolution).
  - #10 Julia Fallon (SETDA) — **DEPARTED.** Current = **Greg Wilson, INTERIM ED**
    (Aug 2026; permanent search underway; slug not found).

### Decisions (Derek 2026-09-18): swap to Brown ✓, defer SETDA ✓
- **SETDA — DEFERRED** (Wilson is interim only). Add when a permanent ED is named.
- **Learning Forward → Frederick Brown** — person CONFIRMED current Pres & CEO
  (org consulting/conference pages, X @fbrownLF), **but his LinkedIn `/in/` slug
  could NOT be resolved from any reliable source** — the only `/in/` hit
  (`/in/brownfrederick`) is a DIFFERENT Frederick Brown (custom homes). Guessing
  = the wrong-person error we refuse to make. **Brown is HELD pending his verified
  slug** (Derek may have it, or resolve later); NOT wired until confirmed.

### FINAL LIVE LIST FOR T5-4 = 8 verified leaders (vanity slugs, ✅):
1. Richard Culatta — ISTE+ASCD — https://www.linkedin.com/in/rculatta
2. Jean-Claude Brizard — Digital Promise — https://www.linkedin.com/in/jean-claude-brizard-0080a810
3. Erin Mote — InnovateEDU — https://www.linkedin.com/in/erinmote
4. Demi Edwards — Education Reimagined — https://www.linkedin.com/in/demi-edwards-06b4b964
5. Amy DelCorvo — NYSCATE — https://www.linkedin.com/in/amyperrydelcorvo
6. Joan Wade — AESA — https://www.linkedin.com/in/joan-wade-668b4610
7. Tammy Maginity — MACUL — https://www.linkedin.com/in/tammy-maginity-23645351
8. Craig Spraggins — VSTE — https://www.linkedin.com/in/craig-spraggins-86b142256  (the -86b142256 slug ONLY)

PENDING (add later, not in T5-4 v1): Frederick Brown (Learning Forward, slug TBD),
SETDA permanent ED (deferred).

## On verify
Once Derek marks the rows, the ✅ URLs become the `PWC` author list in T5-4 (the
swap), replacing this DRAFT with a clean provenance doc.
