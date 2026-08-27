"""Author profile extraction: a PURE function of the Apify author dict.

Owns exactly one question: who is this author, and what do we NOT know about
them? Nothing here decides whether that author is a good fit -- it reports
facts and named absences only. Tiering, ICP_Unverified, "is this a school
district", any keyword list of org types -- none of that belongs in this
module. That judgment stays entirely in the scoring model, which is handed
the facts via `as_rubric_fields()` and decides what they mean. If this module
ever grows a district/private-school/vendor keyword list, that is a design
regression, not a feature.

No I/O, no network, no imports from src.sheets / src.scoring /
src.apify_client. `build()` never raises -- a malformed or missing author
degrades to an all-empty profile carrying the appropriate gaps, because a
single author record must never be able to take down a scoring run.

THE PROXY THIS MODULE RELIES ON, STATED AS A PROXY: `experience[0]` is read
as the author's current primary role, on the theory that LinkedIn itself
orders `experience` with the author's current/most-prominent position first
and displays it that way. That is what it approximates. What it knowingly
misses, measured 2026-08-04 over the real 383-row production dataset:
  - primary_company is recoverable this way on 99.0% of rows;
  - experience[0] carries no dates on 4.2% of rows -- it is a LinkedIn
    "summary" row (e.g. an aggregate headline position), not a dated position,
    so "first entry" is sometimes not a role at all, just the row LinkedIn
    puts on top;
  - 45.1% of authors hold more than one CURRENT (Present) employer, so
    "the" primary company is already a simplification of a real multi-org
    reality for nearly half of authors -- concurrent_companies exists
    specifically to not hide that;
  - the alternative of picking "the first entry tagged Present" was
    considered and rejected: 50.7% of rows have MORE THAN ONE Present entry,
    so that rule would be picking arbitrarily among ties at almost the same
    rate experience[0] is approximating a single answer today. It trades one
    proxy for a different, not-better one.
  - `author.currentPosition` looks purpose-built for exactly this and was
    checked first for that reason. It is EMPTY on 0.0% populated -- i.e. on
    all 383 rows -- so it is not a usable source at all, not even a partial
    one.

A SECOND, SMALLER PROXY, ALSO STATED: `_SELF_EMPLOYED_MARKERS` is a substring
test standing in for "this author named no real employer". It approximates the
rubric's existing blank-or-Self-employed rule. It knowingly misses in both
directions -- an org genuinely named e.g. "Freelance Teachers Network" would
trip it, and a bespoke way of writing "no employer" would not. It fires on
3.1% of production rows. It is a gap FLAG, never a score, so a false positive
costs a review signal rather than a wrong tier.

This module does not resolve that tension; it names it, via
`concurrent_companies` and the gap vocabulary below, so the scoring layer can
decide what to do with an author who structurally does not have one clean
answer.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Fixed gap vocabulary. These strings are the contract a later PR names in the
# rubric and tests pin literally -- no interpolated values, ever, so a gap
# string is either exactly this or it is a bug.
GAP_NO_COMPANY = "no company on profile"
GAP_SELF_EMPLOYED = "company is self-employed with no named organization"
GAP_NO_HEADLINE = "headline absent"
GAP_NO_COUNTRY = "country code absent"
# Deliberately says "position", not "organization". Code cannot tell whether
# two company strings name the same employer, and must not pretend to: on the
# real dataset 12 of the 176 rows with concurrent entries restate ONE employer
# under a slightly different name ("Vernon Verona Sherrill Central School
# District" / "...Central Schools"), which is a promotion, not a second job.
# Fuzzy-matching them in code would also collapse "The Reading League New
# Mexico" into "The Reading League" -- plausibly a state chapter and a national
# body, i.e. genuinely different orgs, and an ICP-relevant difference. Both
# calls belong to the scoring model, which is handed the names and can read
# them. This string asserts only what is true in all 176 cases.
GAP_CONCURRENT_ROLES = "author lists more than one current position"

# Sentinel headline values harvestapi emits that are not blank text but mean
# "no headline". Measured: literal "--" on 2.3% of rows. A plain-blank check
# (`not headline`) does not catch this, which is why the rubric's Patch 17
# blank-headline fallback never fires today -- this module fixes that at the
# source instead of teaching the rubric a sentinel list of its own.
_HEADLINE_SENTINELS = {"--", "-"}

_SELF_EMPLOYED_MARKERS = ("self-employed", "self employed", "freelance")

_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def _dedup_key(name: str) -> str:
    """Case- and punctuation-insensitive key for dedup. "Mastery Map Ltd" and
    "Mastery Map" collapse to the same key; this is a normalization key for
    comparison only, never a display value."""
    return _ALNUM_RE.sub("", name.lower())


def _clean_str(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()


@dataclass(frozen=True)
class AuthorProfile:
    """Everything this module knows about one author, and nothing it had to
    guess. Every field is either a fact lifted straight from the Apify author
    dict or a named absence in `data_gaps` -- never an inferred judgment."""
    name: str
    headline: str                          # "" when absent OR literal "--"/"-"
    primary_company: str                   # "" when unavailable
    concurrent_companies: tuple[str, ...]   # distinct OTHER current orgs, primary excluded
    followers: int | None
    linkedin_url: str
    is_org_account: bool
    country_code: str                      # e.g. "US"; "" when absent
    data_gaps: tuple[str, ...]

    def as_rubric_fields(self) -> dict[str, object]:
        """The nine fields the scoring prompt reads. Field names are the
        contract; a rubric or prompt change that renames one of these must
        change both sides together (see CLAUDE.md, "do not add a fifth
        surface" -- this dict is not itself a model-facing surface, but the
        keys it emits become one wherever a caller embeds them)."""
        return {
            "AUTHOR_NAME": self.name,
            "AUTHOR_HEADLINE": self.headline,
            "AUTHOR_FOLLOWERS": self.followers,
            "AUTHOR_LINKEDIN_URL": self.linkedin_url,
            "ORG_ACCOUNT": self.is_org_account,
            "AUTHOR_LOCATION": self.country_code,
            "AUTHOR_CURRENT_COMPANY": self.primary_company,
            "AUTHOR_CONCURRENT_COMPANIES": ", ".join(self.concurrent_companies),
            "AUTHOR_DATA_GAPS": "; ".join(self.data_gaps) if self.data_gaps else "none",
        }


def _empty_profile(gaps: tuple[str, ...]) -> AuthorProfile:
    return AuthorProfile(
        name="",
        headline="",
        primary_company="",
        concurrent_companies=(),
        followers=None,
        linkedin_url="",
        is_org_account=False,
        country_code="",
        data_gaps=gaps,
    )


def build(author: dict | None) -> AuthorProfile:
    """PURE: Apify author dict -> AuthorProfile. Never raises. `author` being
    None or any non-dict (e.g. Apify occasionally hands back a list) degrades
    to an all-empty profile carrying the same gaps a present-but-empty dict
    would carry, rather than blowing up the caller."""
    if not isinstance(author, dict):
        return _empty_profile((GAP_NO_COMPANY, GAP_NO_HEADLINE, GAP_NO_COUNTRY))

    name = _clean_str(author.get("name"))

    headline = _clean_str(author.get("headline"))
    if headline in _HEADLINE_SENTINELS:
        headline = ""

    followers = author.get("followerCount")
    if not isinstance(followers, int) or isinstance(followers, bool):
        followers = None

    linkedin_url = _clean_str(author.get("linkedinUrl"))

    is_org_account = str(author.get("type", "")).lower() == "company"

    # Geography (#354 Defect 1): prefer the RAW `location.countryCode` (the ISO
    # code the actor carries) over `location.parsed.countryCode`. The `parsed`
    # sub-object is a geocode that can mis-fire while the raw sibling is correct
    # -- measured on Craig Davis (raw CA, parsed SV/El Salvador), whom the parsed
    # read wrongly GEO_DROPs. Raw was correct on all 20 validation handles and
    # specifically right where parsed was wrong, so it is strictly better. Fall
    # back to parsed only when raw is absent/blank; a total blank stays "" ->
    # GAP_NO_COUNTRY (default-CLOSED: blank is GEO_UNKNOWN, never a spurious allow).
    country_code = ""
    location = author.get("location")
    if isinstance(location, dict):
        country_code = _clean_str(location.get("countryCode"))
        if not country_code:
            parsed = location.get("parsed")
            if isinstance(parsed, dict):
                country_code = _clean_str(parsed.get("countryCode"))

    experience = author.get("experience")
    primary_company = ""
    if isinstance(experience, list) and experience:
        first = experience[0]
        if isinstance(first, dict):
            primary_company = _clean_str(first.get("companyName"))

    is_self_employed = any(
        marker in primary_company.lower() for marker in _SELF_EMPLOYED_MARKERS
    )

    concurrent_companies: list[str] = []
    if isinstance(experience, list):
        seen_keys = set()
        primary_key = _dedup_key(primary_company) if primary_company else ""
        if primary_key:
            seen_keys.add(primary_key)
        for entry in experience[1:]:
            if not isinstance(entry, dict):
                continue
            company_name = _clean_str(entry.get("companyName"))
            if not company_name:
                continue
            end_date = entry.get("endDate")
            end_text = ""
            if isinstance(end_date, dict):
                end_text = _clean_str(end_date.get("text"))
            if end_text.lower() != "present":
                continue
            key = _dedup_key(company_name)
            if not key or key in seen_keys:
                continue
            seen_keys.add(key)
            concurrent_companies.append(company_name)

    gaps: list[str] = []
    if is_self_employed:
        gaps.append(GAP_SELF_EMPLOYED)
    elif not primary_company:
        gaps.append(GAP_NO_COMPANY)
    if not headline:
        gaps.append(GAP_NO_HEADLINE)
    if not country_code:
        gaps.append(GAP_NO_COUNTRY)
    if concurrent_companies:
        gaps.append(GAP_CONCURRENT_ROLES)

    return AuthorProfile(
        name=name,
        headline=headline,
        primary_company=primary_company,
        concurrent_companies=tuple(concurrent_companies),
        followers=followers,
        linkedin_url=linkedin_url,
        is_org_account=is_org_account,
        country_code=country_code,
        data_gaps=tuple(gaps),
    )
