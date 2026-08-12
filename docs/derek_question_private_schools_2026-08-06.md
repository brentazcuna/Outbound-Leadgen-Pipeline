# For Derek — the private-school auto-skip, one decision

> ## ✅ RESOLVED 2026-08-12 — Option 2, the auto-skip was dropped entirely.
>
> **Settled by Brent, asked and confirmed**, matching Derek's 7/5/26 note
> verbatim. Shipped as **Patch 57** in
> `rubrics/HuddleUp_Claude_Scoring_Prompt_v7_patched57.md`: both private-school
> rows are deleted from the Auto-Skip Rules table, the 23-word keyword list is
> gone, and all three exceptions (Patch 23/37, Patch 47's skip half, Patch 56's
> GB/CA carve-out) go with it. Private-school authors are now scored like any
> other author.
>
> Two pieces were deliberately retained as *tiering* rules under Factor 1:
> educator-facing PD providers still score F1 = 4, and an ambiguous company on a
> district-level title still sets `ICP_Unverified = Yes`.
>
> **Still open:** the Scoring Rubric Cheat Sheet tab has not been updated and
> now advertises a rule that no longer exists. No blast-radius rescore has been
> run. Everything below is the original 2026-08-06 question, kept as the record
> of how the decision was framed.

---

**Drafted 2026-08-06. Nothing has been changed. This is a taste call about who
HuddleUp talks to, not a defect, so it is yours to settle.**

## The question

Your note on the Scoring Rubric Cheat Sheet, dated 7/5/26, reads:

> **"We should not skip private schools."**

The private-school auto-skip is still live. Since you wrote that, two exceptions
were added to narrow it. **Do those two satisfy what you meant — in which case
we strike your note as resolved — or is the auto-skip still wrong and should it
come out entirely?**

## What the rule does today

A post is skipped before any scoring if `AUTHOR_CURRENT_COMPANY` contains any of:

> Academy, Christian, Montessori, Grace, Trinity, Covenant, Catholic, Lutheran,
> Baptist, Episcopal, Faith, Heritage, Providence, Calvary, Emmanuel, Sacred,
> St./Saint, Blessed, Immaculate, Notre Dame, Waldorf, Reggio

The keyword list is a **proxy** for "serves students at a private school." It is
not a judgment about the person.

### Exception 1 — public identifier (Patch 23)

> If a public district identifier (USD, CSD, ISD, RESA, Public Schools,
> Community School District, School District) appears in the same string — do
> NOT skip. Score normally, note the exception in `F1_Reason`.

### Exception 2 — educator-facing (Patch 47)

> If the keyword-matched org is educator-facing — markets PD/training/coaching/
> certification to educators, therapists, interventionists, or specialists, not
> enrollment to students/families — do NOT skip. Score normally, set
> `ICP_Unverified = Yes`, `F1 = 4` (vendor tier).

Both are evaluated per post, and **both default closed: if the evidence is
ambiguous, the skip stands.**

## What it actually costs — measured, and small

Sampled 200 rows (2–101 and 1216–1315, 15% of the tab) on 2026-08-06:
**one** private-school auto-skip. It was an org named "Madina Academy" — caught
on the keyword *Academy*, with no public-district identifier to trigger
Exception 1.

Extrapolated, that is roughly **5–10 rows across all 1,315** — real but not a
major supply lever. **Treat this as a sample estimate, not a census**; a full
count was not run because the number was small enough not to change the shape of
the decision.

Worth naming plainly: the keyword list is mostly religious-affiliation words, so
in practice the rule skips religious schools more often than secular private
ones. "Madina Academy" is exactly that pattern. That may be fine — a religious
private school genuinely may not be an ICP — but it is what the proxy does, and
you should decide it knowing that rather than discovering it later.

## The three options

1. **Exceptions are enough** — strike the 7/5/26 note as resolved. Costs the
   ~5–10 rows above, most of which would not be ICP anyway.
2. **Drop the auto-skip entirely** — private schools score normally like any
   other author. Recovers those rows, and lets F1 tiering decide instead of a
   keyword. Note that F1 has no private-school tier today, so they would score
   against the existing ladder as-is.
3. **Narrow further** — keep the skip but add a third exception you name.

## Recommendation

**No recommendation, deliberately.** The measurement says the cost is small
either way, which means this is a question about who HuddleUp wants to be
talking to, not an optimization. That is yours.

Whatever you decide, the change goes through the patch workflow — the rule lives
in the rubric's Auto-Skip Rules table, and the Cheat Sheet tab has no parity
check, so both have to move together or the tab goes stale again (it just did,
with the Patch 40 hiring rule, struck 2026-08-06).
