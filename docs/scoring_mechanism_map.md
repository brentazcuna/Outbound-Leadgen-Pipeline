# The scoring mechanism — what decides what, and where you can turn it

**Written:** 2026-08-02 · **Covers:** Stage 1 (scrape) → Stage 2 (scoring) → the
gate into Stage 3 (generation) · **Rubric:** `HuddleUp_Claude_Scoring_Prompt_v7_patched54.md`

Companion to `docs/scoring_review_957-966.md`, which is the evidence. This one is
the machine. Read it to decide what to change; read that one for what went wrong.

---

## 1. Where scoring sits

```
Stage 1  SCRAPE      Apify · 22 queries × 1 lane · industry code 67 · maxPosts 20
                         ↓  raw records
Stage 2  DEDUP       normalized URL  OR  activity id · within-run, then vs sheet
                         ↓  fresh records only
         NULL GUARD  empty post body → audit-trail Skip row, never scored
                         ↓
         SCORE       one Claude call per 12 posts · rubric v7_patched54
                         ↓  JSON per post
         CODE FIXUP  arithmetic re-check · ICP downgrade re-check
                         ↓
         WEEKLY CAP  one row per author per Mon–Sun week (cross-run, see apply_weekly_cap)
                         ↓
         WRITE       Scored Posts tab · gist guard · row-count verify
                         ↓
Stage 3  ELIGIBILITY ACTION ∈ {Engage, Usually Engage} · not Actioned ·
                     Comment_Status blank/Not_Queued · inside Engage_Before ·
                     not already in flight → sorted by Total_Score desc
```

`src/main.py:46-98` · `src/scoring.py:273` · `src/generation.py:48`

---

## 2. The single most useful fact about the four ACTION labels

There are **four labels and two outcomes.**

| ACTION | Score band | What actually happens |
|---|---|---|
| `Engage` | 64–80 | becomes a comment candidate |
| `Usually Engage` | 45–63 | becomes a comment candidate — **identical treatment** |
| `Monitor` | 24–43 | **nothing.** Counted in Run_Log column, never read again |
| `Skip` | 0–23 | nothing |

`generation.py:54` selects on `ACTION in ("Engage", "Usually Engage")` and nothing
else. Grepping the whole of `src/` for `Monitor` returns two hits: a Run_Log column
and a counter (`run_log.py:24`, `scoring.py:325`). **A Monitor row is functionally a
Skip.** The 24–43 band costs the model reasoning on every post and produces no
difference in behaviour.

Two consequences worth deciding on:

- **The only boundary that does anything is 45.** All the tiebreaker machinery at
  43–44 (Patch 16, 26, 34) is adjudicating a line between "nothing" and "nothing".
  The 62–63 machinery (Patch 46, content-maximal round-up) adjudicates a line
  between two identical outcomes.
- **A score of exactly 44 is in no band.** The threshold table jumps 43 → 45. It is
  only reachable via Patch 16's "round down to Monitor" prose. If that tiebreaker
  is ever edited out, 44 is unmapped and the model will improvise.

**And `Engage` is unreachable for an unverified author.** Patch 30 downgrades
`Engage → Usually Engage` whenever `ICP_Unverified = Yes`, enforced twice in code
(`scoring.py:147`, `generation.py:249`). In rows 957–966, every high scorer was
unverified — so the top band never fired once.

---

## 3. What the model is given (and what it is not)

`src/scoring.py:107-122` builds the per-post block. **Twelve fields, in full:**

| Sent to the model | Source |
|---|---|
| `POST_NUMBER` | loop index |
| `SCRAPE_TIME` | Apify run `finishedAt` — injected by code, not the wall clock |
| `AUTHOR_NAME` | `author.name` |
| `AUTHOR_HEADLINE` | `author.headline` |
| `AUTHOR_CURRENT_COMPANY` | `author.experience.companyName` |
| `AUTHOR_FOLLOWERS` | `author.followerCount` |
| `AUTHOR_LINKEDIN_URL` | `author.linkedinUrl` |
| `ORG_ACCOUNT` | `author.type` |
| `POST_TEXT` | **`content` truncated to 400 chars + `[...]`** |
| `POST_DATE` | `postedAt.date` |
| `POST_COMMENTS_COUNT` | `engagement.comments` |
| `POST_LIKES_COUNT` | `engagement.likes` |

**Scraped, stored, and NOT sent:**

| Field | Where it goes instead |
|---|---|
| `AUTHOR_LOCATION` (`author.location.parsed.countryCode`) | Scored Posts column G — and `field_map.md:25` documents it as a *rubric input field* |
| `QUERY` (which of the 22 searches surfaced this post) | mapped in `map_record`, never placed in the prompt |

These two omissions are the mechanism behind the Patch 8 failures in rows 957 and
964. The rubric asks the model to decide whether an author is US-based; the input
contains no country. The country code is in the sheet.

**The 400-character cut** (`apify_client.py:354`) is deliberate and documented —
`field_map.md:39`, *"exists only to protect scoring-context budget."* It is not the
gist bug that contract was written to prevent; that one is fixed, and the sheet
correctly stores the full text. What it means mechanically: **F3 and F4 — 30 of 80
points — are graded on an excerpt**, and on LinkedIn's hook → problem → pitch shape,
400 characters captures the hook and the problem and misses the pitch.

---

## 4. The 80 points

| Factor | Max | What it is scored from | Judgment or lookup? |
|---|---|---|---|
| **F1** Author ICP fit | 20 | `AUTHOR_HEADLINE` + `AUTHOR_CURRENT_COMPANY` only — the rubric explicitly forbids inferring role from post text | tier lookup with 8 exception notes |
| **F2** Topic relevance | 20 | post text (first 400 chars) | judgment |
| **F3** Substance & hook | 10 | post text (first 400 chars) | judgment |
| **F4** Problem signal / HU angle | 20 | post text (first 400 chars) | judgment — "one sentence of setup" test |
| **F5** Recency | 10 | `SCRAPE_TIME − POST_DATE`, comment count | **pure arithmetic** |

F5 is the only factor a human would compute identically every time. F1 is a lookup
table the model has to route through nine notes and exceptions. F2/F3/F4 — 50 of 80
points — are taste, applied to a third of the post.

**The F1 tiers, and how reachable each is:**

| F1 | Who | Seen in rows 957–966 |
|---|---|---|
| 20 | Superintendent, curriculum/literacy director, principal, director of PD — public district or charter | **0 of 10** |
| 14 | ISD / RESA / ESD / IU / BOCES / ESC leader. Org accounts cap here | **0 of 10** |
| 7 | Large-footprint consultant — needs **all four**: multi-district scope, recognised thought leader, ≥2,000 followers, posts drive real discussion | 1 |
| 4 | Small-scope consultant, ed-tech vendor, university researcher, reading specialist, district instructional coach, test-prep vendor. **Also the default when followers are null** | 6 |
| 0 | Classroom teacher, literacy classroom teacher, professor with no district work | 0 (3 auto-skipped before scoring) |

---

## 5. Code vs model — who actually enforces what

The rubric has **56 patches**. Grepping `src/` for patch enforcement returns **six** (**Patch 46 added 2026-08-11** — see the row below and the note after this table):

| Patch | What code enforces | Where |
|---|---|---|
| 18 | batch size ≤ 12 posts per call | `config.py:107`, `scoring.py:282` |
| 29 | Calibration Reference stripped from the live prompt | `scoring.py:42-50` |
| 30 | `ICP_Unverified = Yes` + `Engage` → `Usually Engage` | `scoring.py:147`, again `generation.py:249` |
| 41 | `Total_Score` = sum of factors, corrected if not | `scoring.py:143-146` |
| 50 | `Engage_Before = POST_DATE + 21 days`, null if no date | `scoring.py:152-165` |
| **46** | **content-maximal 62–63 (F2=20 ∧ F3=10 ∧ F4=20) promoted `Usually Engage` → `Engage`, before the Patch 30 downgrade** | `scoring.py` `_verify_scores` |

**Patch 46 is enforced in code as of 2026-08-11, and the reason is measured.** Stability
sweep [31438246567](https://github.com/brentazcuna/huddleup-pipeline/actions/runs/31438246567)
scored one fixed batch ten times at fixed configuration: a row returned
`F1=4 F2=20 F3=10 F4=20 F5=8`, `Total 62`, `ICP_Unverified=No` on **all ten
runs** — every input to the decision byte-identical — and split
`Engage: 7 / Usually Engage: 3`. Patch 46 has no judgment in it (three
equalities), so three runs in ten simply failed to apply it.

**Only the mechanical half moved.** Patch 16's rounding carries *"unless one
factor score is clearly wrong"*, which needs a reader and stays with the model;
the band-mismatch guard still skips `TIEBREAKER_ZONES` wholesale. And the
promotion fires **only on `Usually Engage`** — Patch 46 corrects the round-DOWN,
whose outcome is that label. A content-maximal 62 marked `Monitor` is a
different defect and is deliberately left alone, pinned by its own test.

**Five of those six are mechanical** — batch size, string strip, arithmetic, date
maths. **Patch 30 is the only judgment code re-checks.**

The other 46 patches — every auto-skip rule, every F1 tier note, the practitioner
override, the carousel/video/document guidance, the primary-purpose hiring test, the
whole geography rule — exist **only as prose in the prompt**. Nothing verifies the
model applied them. There is no scoring equivalent of `mechanical_checks.py`, no
scoring equivalent of the verifier, and no parity check like
`surface_preflight.check_surfaces()`.

That is the honest answer to "what is the mechanism": **for 46 of 51 rules, the
mechanism is that we asked nicely.** Rows 957 and 958 are what that looks like when
it goes right-ish, and row 964 is what it looks like when it goes wrong.

### The audit trail was thrown away — F1_Reason/F2_Reason fixed this 2026-08-06

The rubric tells the model to record its reasoning **37 times** into fields the sheet
did not have:

| Field | Instructions to write there | Stored? |
|---|---|---|
| `F1_Reason` | 23 | ✓ (2026-08-06) |
| `F3_Reason` | 8 | ✗ |
| `F5_Reason` | 5 | ✗ |
| `F2_Reason` | 1 | ✓ (2026-08-06) |
| `F4_Reason` | 1 | ✓ |

Scored Posts grew from 24 columns (A-X) to 26 (A-Z) 2026-08-06: `core.py` now has
`F1_Reason`/`F2_Reason` appended at the end (never inserted — that broke the probe
tab at P67), and `scoring.py`'s `assemble_row` copies both into the row dict. Before
this, `scoring.py`'s Patch 41 and Patch 30 **code override notices**, appended to
`obj["F1_Reason"]`, were dropped one function later because `assemble_row` never
copied the key. `F3_Reason` and `F5_Reason` are still not stored.

---

## 6. The guards that DO exist (all structural, none about scoring quality)

| Guard | Fires on | Where |
|---|---|---|
| Dedup L1/L2 | same post within run, or already on the sheet — matched on URL **and** activity id | `scoring.py:53-104` |
| Null-content guard | empty post body → audit-trail Skip, never billed | `scoring.py:230` |
| Gist guard | about to write 400-char strings or `[Post about …]` into Post_Text | `scoring.py:241` |
| Post-write check | sampled Post_Text cells all ≤400 chars | `scoring.py:268` |
| Row-count verify | append wrote fewer rows than expected | `scoring.py:263` |
| Header verify | Scored Posts columns moved | `scoring.py:257` |
| Per-batch isolation | one batch fails → its records defer to tomorrow, siblings keep their paid work | `scoring.py:291-301` |
| **FM-2** | >50% of scoring batches failed → raise loudly | `scoring.py:313` |
| **B7** | scrape returned more than the derived ceiling | `main.py:83` |
| **FM-1** | >50% of *freshly scraped* rows already past `Engage_Before` | `generation.py:115` |
| Author weekly cap | 2+ eligible rows, same author, same Mon–Sun week → keep highest score within-run, THEN suppress any survivor matching an already-written prior week (cross-run) | `apply_weekly_cap` (src/scoring.py) |

Every one protects **plumbing**. Not one asks whether a score was reasonable.
Competitor suppression used to sit here and was **removed 2026-07-22 on Derek's
call** (`scoring.py:12-14`) — competitor authors now score and flow normally, which
is why rows 959/964/966 are candidates.

### P78 — the weekly cap only saw one scoring run [2026-08-08]

Before P78, `apply_weekly_cap` only ever grouped rows within the CURRENT
scoring run, so two posts by the same author in the same Mon–Sun week,
scraped on different days (different runs), could both survive and both get
commented on. Triggering case: Krista Leh, Ed.D., QIDs 331 and 332
(Post_Date 2026-07-27 and 2026-07-29, same week), both eligible, both posted
ET 2026-08-07. Fix and full mechanics live in `apply_weekly_cap`'s own
docstring in `src/scoring.py` — this section is a pointer, not a restatement.
**Not retroactive:** existing same-week duplicate rows already in the sheet
(the Krista Leh queue rows included) are untouched by this fix — cleaning
those up is a manual queue-state decision for a human, out of scope here.

### P79 — author identity keyed by LinkedIn handle, not display name [2026-08-09]

P78's cross-run key was exact string equality on `Author_Name`, a known,
documented gap: the same person can appear under two display names ("Cheree
C. R." vs "Cheree R.", both `linkedin.com/in/chereeraymsed`) and evade the
cap. `_author_key` (`src/scoring.py`) now derives the key from the LinkedIn
handle parsed out of `Author_LI_URL`, falling back to `Author_Name` when no
handle is parseable. Both `apply_weekly_cap` and `_load_prior_author_weeks`
use this same helper for the author half of their tuple keys, so the two
passes can never key differently. Full mechanics — the normalization rule,
what P79 fixes in each direction, and what it still misses — live in
`_author_key`'s and `apply_weekly_cap`'s own docstrings in `src/scoring.py`;
this section is a pointer, not a restatement.

---

## 7. The knobs, and what each one costs

| # | Knob | Where | Effect | Cost / risk |
|---|---|---|---|---|
| 1 | **Scoring text cut** 400 → full | `apify_client.py:354` | F3/F4 see the pitch, the CTA, the whole argument | Moves **every** score → needs a rescore run + token cost estimate |
| 2 | **Send `AUTHOR_LOCATION`** | `scoring.py:107-122` + rubric Input format | Patch 8 becomes a lookup instead of a guess | Small. Auditable backwards — the column is already populated |
| 3 | **Patch 8 default for blank country** | rubric auto-skip table | Removes the invented-default behaviour seen in 957 vs 964 | Must be stated explicitly; recommend fail-open (score + `ICP_Unverified = Yes`) |
| 4 | **Store `F1_Reason` / `F2_Reason`** — DONE 2026-08-06 | `core.py` (Scored Posts now 26 cols, A-Z) + `scoring.py`'s `assemble_row` | The Patch 41/30/band-mismatch override trail is now auditable | Small — appended at end of schema, never inserted (that broke the probe tab at P67) |
| 5 | **F1 weight or a district floor** | rubric Factor 1 | Whether a real district leader can outrank a well-written vendor post | **Blocked on the founder question** — see §8 |
| 6 | **Collapse Monitor into Skip** | rubric threshold table | Removes a band that does nothing; frees the model from a distinction with no consequence | Low risk; loses a Run_Log signal you may be using as a health metric |
| 7 | **Competitor-promo auto-skip** | rubric auto-skip table | Generalises Patch 51's logic ("looks like HU chasing their budget") from hiring posts to sales posts | **Requires knob 1 first** — today the pitch is past char 400 and undetectable |
| 8 | **Scrape lanes B and C** | `apify_client.py:176` | Lane B = code 69 for the F1≈14 RESA/ISD tier. Lane C = code 105 for consultants | Already measured, already written up, both parked — **C is explicitly blocked on the F1=4 question** |

---

## 8. The one decision everything else waits behind

`apify_client.py:172-175`, in the code, unprompted:

> *"…once lane B (code 69, for the F1~14 RESA/ISD tier) or lane C (code 105, for the
> ICP 02.2 consultants) lands on a different code. Both are measured and pending — B
> needs the replenishment measurement, **C needs the F1=4 rubric question settled**."*

That is the same question rows 957–966 surfaced from the other end. **Are
consultants and vendors a target population or a leak?**

- If **target**: F1 = 4 stops being a penalty, lane C ships, and the rubric should
  say plainly that commenting inside a competitor's audience is the strategy.
- If **leak**: F1 needs weight or a floor, knob 7 (competitor-promo skip) becomes
  right, and lane B — the tier that would actually produce F1 = 14 and 20 authors —
  becomes the priority.

Every other knob is reversible and cheap. This one sets the direction of knobs 5, 7
and 8 simultaneously, and they point opposite ways depending on the answer.

---

## 9. Suggested order

1. **Knobs 2, 3, 4** — cheap, no rescore, and they turn the next review from
   inference into measurement. Do them regardless of §8.
2. **Answer §8.**
3. **Knob 1** — its own change, its own before/after run, its own cost estimate.
   It moves every score, so it must not ride along with anything else.
4. **Knobs 5, 7, 8** — only after §8, and only in the direction §8 chose.
5. **Knob 6** whenever convenient.

Nothing in this document changes live config. `generation_enabled = FALSE`,
`daily_post_cap = 0`, unchanged.
