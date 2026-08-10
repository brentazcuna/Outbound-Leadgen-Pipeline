# Scoring stability — measured 2026-08-11

**Run [31438246567](https://github.com/brentazcuna/huddleup-pipeline/actions/runs/31438246567)**,
`rescore_sample.py --stability 10` against **master, `v7_patched55`** (the live
rubric). One fixed batch of 12 production records, scored **10 times at fixed
configuration** — same batch, same order, same prompt, every run. Cost ~$1.50.

## Headline

**4 of 12 rows (33%) return a different `ACTION` on identical input.
2 of 12 (17%) flip ELIGIBILITY — the decision that gates whether we comment.**

```
rows with ANY Total_Score variation      8 / 12
mean per-row standard deviation          2.84 points
mean range across varying rows          12.5 points
largest observed range                  35 points
```

| Author | Total range | sd | F1 range | distinct ACTIONs |
|---|---|---|---|---|
| **Chelsea Malacara** | **0–35** | 10.8 | **0–20** | 2 |
| **Tracy Cannella** | **39–53** | 4.2 | 4–4 | 2 — **eligibility flip** |
| **Tenesha Wells-Eason** | **41–53** | 4.9 | 4–4 | 2 — **eligibility flip** |
| Britt Tillman | 31–44 | 4.7 | 4–4 | 1 |
| Patricia Salinas | 45–56 | 4.0 | 4–4 | 1 |
| Mark Shinn | 53–62 | 3.7 | 4–4 | 1 |
| Chris J. Layton | 27–31 | 1.2 | 4–4 | 1 |
| Krista Leh | 53–55 | 0.6 | 4–4 | 1 |
| **Cydney Turner** | **62–62** | 0.0 | 4–4 | **2** |
| Blessinger / Eaton / Narang | 0–0 | 0.0 | 0–0 | 1 |

## Three findings, in order of what they should change

### 1. A post near the floor is close to a coin flip

**Two rows straddle the 45 eligibility floor** — 39–53 and 41–53. Whether the
pipeline comments on them is decided by which sample it happened to draw. The
`ACTION` is not a property of the post; within ~±5 points of the floor it is a
property of the run.

Consequence: **every funnel number in this project carries an unquoted error
bar.** "~11 eligible/day" and everything derived from it inherits a ~17%
per-row eligibility flip rate. This does not mean those numbers are wrong; it
means differences of a few percent between them were never real.

### 2. The ACTION mapping is non-deterministic even when the score is not — and this one is mechanically fixable

**Cydney Turner returned `Total_Score = 62` on all ten runs and still split
`Engage: 7 / Usually Engage: 3`.** Identical arithmetic, two answers.

62 sits in the Patch 16 tiebreaker zone (62–63 rounds **down** to `Usually
Engage`, unless the Patch 46 content-maximal exception applies: F2 = 20 **and**
F3 = 10 **and** F4 = 20 rounds **up**). That is **pure arithmetic over values
the model already returns** — F2, F3 and F4 are in the output object.

`src/scoring.py` already corrects two related things in code — Patch 41
(`Total_Score` must equal the sum) and Patch 30 (`ICP_Unverified` downgrade) —
and the audit trail shows a band-mismatch corrector firing in production
(*"[Band mismatch corrected by orchestrator: Total 64 ranks above Usually
Engage; set to Engage]"*). **The gap is that nothing resolves the two tiebreaker
zones**, 43–44 and 62–63, which are exactly where the rubric's rule is most
intricate and the model is least reliable.

**This is the P34 pattern again**: replace a judgment (the model remembering to
apply Patch 16, then Patch 46, then Patch 30, in order) with a construction
(code applying them). It would remove ACTION nondeterminism for every row whose
`Total_Score` is stable — one of the four flipping rows here, and an unknown
share in production.

### 3. The variance lives in F2/F3/F4, not F1

Ten of twelve rows held `F1` perfectly constant. On Tracy Cannella the
`F1_Reason` is near-verbatim identical across all ten runs — *"AUTHOR_FOLLOWERS
962 (< 2,000), consultant gate not met, F1 = 4"* — while the total moved 14
points. The swing is entirely in the content factors.

That matches `docs/scoring_mechanism_map.md`: *"F2/F3/F4 — 50 of 80 points —
are taste, applied to a third of the post."* This measurement puts a number on
that taste: **sd ≈ 2.8 points per row, and up to 14 points on a single row with
F1 pinned.**

**Do not over-generalise "F1 is stable."** Ten of the twelve rows sit at F1 = 4
or 0, so this sample barely exercises the tier ladder. **Chelsea Malacara, the
one row where F1 could move, swung 0 ↔ 20** — an auto-skip firing on some runs
and not others, taking the total 0 ↔ 35 with it. F1 stability here is partly a
property of the sample.

## What this does to the work that produced it

- **It retroactively justifies the control discipline.** The Patch 55
  verification used a control run and the Patch 56 one did not have a usable
  population; both readings hold up. A single paired before/after against this
  scorer measures mostly noise.
- **It corrects the Patch 55 entry's claim that noise does not flip tiers.**
  It does — 4 of 12 here. Patch 55's conclusion survives because it rested on
  three rows reproducing F1 = 7 across two independent unpatched runs and
  moving to 14 under the patch, not on a flip count.
- **It explains why Patch 56 could not be verified on 33 rows.** At sd ≈ 2.8
  per row, a handful of rows cannot resolve a 3-point tier change.

## Residuals — what this run does NOT establish

- **K = 10, n = 12, one batch, one dataset.** The repo's own precedent for a
  settled rate is the K = 25 verifier sweep. Treat 33% / 17% as first
  estimates with wide intervals, not as constants.
- **All twelve rows come from one batch scored in a single call each run.**
  Batch composition may itself affect scores; this design cannot separate that
  from per-row variance.
- **No temperature or sampling parameter was varied or inspected.** "Fixed
  configuration" means the same prompt and the same batch, not a claim about
  what the API did with them.

## Recommended next step

**Enforce the threshold table and both tiebreaker zones in `src/scoring.py`,
alongside the existing Patch 41 and Patch 30 corrections.** It is the only one
of the three findings that is fully mechanizable, it needs no rubric change,
and it can be verified offline with unit tests rather than billed runs — which
matters precisely because the thing being fixed is that billed runs are noisy.
