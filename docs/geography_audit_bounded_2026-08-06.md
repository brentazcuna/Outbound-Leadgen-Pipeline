# Geography auto-skip — bounded audit

**Measured 2026-08-06.** Timestamp this or do not carry it forward; the tab
changes under you.

**Purpose:** size the miss rate of the Non-US auto-skip before committing a
whole session to the full 1,315-row audit that `docs/scored_posts_review_2026-08-05.md`
§8 and `docs/scoring_review_957-966.md` both said was owed and neither did.

**Verdict: the rule is firing correctly. The full audit is not worth a session.**

## Method

Two 100-row slices, chosen to straddle the one change that could plausibly have
altered behaviour — Patch 52 (2026-08-05), which made `AUTHOR_LOCATION` decide
the geography half of the test instead of leaving the model to infer it:

| Slice | Rows | Era |
|---|---|---|
| Recent | 1216–1315 | after Patch 52 — country code decides |
| Early | 2–101 | before Patch 52 — geography inferred from text |

Columns read: `Author_Location` (G), `ACTION` (J), `Auto_Skip_Reason` (U).
200 of 1,315 rows = **15% sample**.

**`Auto_Skip_Reason` came back SHORT in both slices** — `columnCount` 92 and 87
against 100 rows — because the API trims trailing blanks. Alignment was taken
from the API's own `columnCount`, not assumed to be 100. In the early slice the
count disambiguated an off-by-one in the blank run: four Non-US reasons only
line up with their country codes under the 87-length reading, and that reading
is the one the API reported. **This is why the standing method says to assert
slice length against `columnCount`.**

## Result 1 — zero false positives

| Slice | Non-US auto-skips | Country code says US | Miss rate |
|---|---|---|---|
| Recent (1216–1315) | 27 | **0** | 0/27 |
| Early (2–101) | 26 | **0** | 0/26 |
| **Total** | **53** | **0** | **0/53** |

Every row auto-skipped as "Non-US author, no US district scope" carries a
non-US country code, in both eras. The reason strings also name a country
consistent with the code on essentially every row (NG/Nigeria, GB/UK, AU/NSW
and Victoria, EG/Egypt, PK/Pakistan, QA/Qatar, SA/Saudi, CA/Toronto DSB,
ZA/South Africa, NZ, BR/Brazil, IN/India, VN/Vietnam).

**One reason/code disagreement**, recent slice: a row coded `GB` whose reason
names the *Turkish* Ministry of National Education. Both readings are non-US so
the skip stands either way; it is a provenance oddity, not a defect.

## Result 2 — almost no eligible-tier leakage

Non-US authors that were **not** skipped and reached a scoring tier:

| Slice | Reached `Monitor` | Reached `Engage`/`Usually Engage` |
|---|---|---|
| Recent | 4 (GB, AE, ZA, GB) | **0** |
| Early | 0 | **1** |

`Monitor` costs nothing — it generates no comment. The single eligible-tier row
is **row 22**: an Early Literacy Specialist / Consultant for Multilingual
Learners, code `CO`, Total 46, `ICP_Unverified = Yes`, `Comment_Status = Expired`
(past `Engage_Before` at generation on 2026-07-22). **It produced no comment.**

This is defensible as the two-part test working: a literacy consultant is
plausibly serving US districts, the rule is deliberately not code-only, and
`ICP_Unverified = Yes` fired exactly as designed for an unclear ICP.

## `CO` — asked and answered: it cannot be a US state code

`CO` appears twice in the early slice. One row was skipped with a reason naming
Colombia explicitly ("post is entirely about Latin America"); the other is row 22
above, whose headline reads US-typical. That raised an obvious worry — `CO`,
`IN`, `DE`, `LA`, `MD`, `MT`, `PA`, `MS`, `AL`, `AR`, `ID`, `MO`, `NE`, `OK`,
`OR`, `SC`, `VA`, `WA` are all simultaneously valid US state codes and ISO
country codes, and `IN` recurs in both slices read as India throughout. If the
scraper could ever put a state abbreviation in that field, the geography rule
would inherit a silent misfire against exactly the scarce high-ICP author this
pipeline is starved of.

**Checked 2026-08-06 by reading the extraction. It cannot happen.**
`src/author_profile.py:172-177`:

```python
country_code = ""
location = author.get("location")
if isinstance(location, dict):
    parsed = location.get("parsed")
    if isinstance(parsed, dict):
        country_code = _clean_str(parsed.get("countryCode"))
```

`AUTHOR_LOCATION` is Apify's **`location.parsed.countryCode`** and nothing else.
It is not parsed out of a free-text location string, and no state, region, or
admin-area field appears anywhere in the path. When `parsed` or `countryCode` is
missing the value stays `""` and `GAP_NO_COUNTRY` fires — **there is no fallback
that could substitute a state code.** So `CO` is Colombia and `IN` is India by
construction, and a Colorado author cannot arrive as `CO` through this code.

**This section previously said the opposite was an open risk worth checking.**
That was a worry inferred from the *shape* of the data — two `CO` rows, one
US-looking headline — and written down before anyone read the twelve lines that
settle it. Recorded rather than quietly deleted, because the failure mode is
worth remembering: a plausible mechanism, stated with a real consequence and a
long list of colliding codes, reads as a finding and is not one. The list was
accurate; the premise it hung on was never checked.

### The residual risk, which is much narrower

Whether Apify's own parser ever returns a **wrong** `countryCode` for a given
profile. That is upstream data quality, not a schema collision, and it is not
checkable from this repo — the only evidence would be a profile whose parsed
country disagrees with where the person demonstrably works.

One instance of that shape is already recorded above: a row coded `GB` whose
skip reason names the *Turkish* Ministry of National Education. Both readings
are non-US, so it cost nothing, but it is the one observed case of the code and
the evident location disagreeing. **Two disagreements in 200 rows, neither with
a cost, is not a rate worth acting on** — it is a note for whoever next sees a
US author skipped as non-US and needs somewhere to start.

## What this closes

The full retroactive geography audit was scoped as its own session on the
assumption the rule might be misfiring at volume. **At 0/53 across both eras it
is not**, so that session should not be spent.

**And the state-code hypothesis that briefly looked like the residual risk is
dead** — `AUTHOR_LOCATION` is Apify's `countryCode` field by construction, so a
US author cannot arrive coded as a non-US country through a state abbreviation.
Worth noting a whole-tab join would not have settled that either: it would have
shown `CO` and `IN` as non-US and moved on, exactly as the model did. **Twelve
lines of `author_profile.py` answered what 1,315 rows could not.** When the
question is "what can this field contain", read the writer, not the data.

Supply remains the binding constraint (~11 eligible/day vs ~25/day capacity),
but the Non-US auto-skip is not where the missing supply is.
