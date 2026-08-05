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

**Primary Company** — the author's current main employer, taken as
`experience[0].companyName`. **A proxy, and documented as one** in the module
docstring: LinkedIn orders `experience` with the current/most-prominent role
first, which is what the field approximates. Recoverable on 99.0% of rows
(measured 2026-08-04, 383 rows).

**Concurrent Position** — a further `experience` entry whose `endDate.text` is
`Present`. 46% of authors have at least one. Note the word: a *position*, not
an organization. Code cannot tell whether two company strings name the same
employer, and deliberately does not try — that reading is the scoring model's.

**Data Gap** — a named absence in an Author Profile, drawn from a fixed
vocabulary (the `GAP_*` constants). Descriptive, never a verdict: a gap says
what is missing, and the scoring model decides what that means. Gaps exist
because a blank field is otherwise indistinguishable between "genuinely
absent" and "our parser broke" — which is exactly how a 100%-blank
`AUTHOR_CURRENT_COMPANY` went unnoticed for weeks.

**ICP_Unverified** — the scoring model's verdict that an author's fit could
not be confirmed. Decided in the rubric, enforced as a downgrade in
`src/scoring.py:_verify_scores` (Patch 30). Costs no throughput: the
generation gate accepts both `Engage` and `Usually Engage`. **Not** the same
thing as a Data Gap — a gap is an input to this decision, not the decision.

## Posting identity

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

## Scoring input

**Scoring Input Contract** — the exact field set sent to the scoring model.
It has three statements that must agree: what `src/scoring.py:_post_block`
emits, what the rubric's `**Input format:**` block declares, and what
`rubrics/field_map.md` maps. `surface_preflight.check_scoring_input_contract`
enforces the agreement; the emitted set is obtained by *calling* `_post_block`,
never by reading its source.

**Rubric Input vs. Sheet-only Field** — a scraped field either reaches the
scoring prompt (rubric input) or only the Scored Posts sheet (`[sheet-only]`
in `field_map.md`). The distinction was invisible until 2026-08-04 and the
confusion was load-bearing: `AUTHOR_LOCATION` is scraped and stored, and the
model still performs Patch 8's non-US auto-skip by inference because the field
never reaches it.
