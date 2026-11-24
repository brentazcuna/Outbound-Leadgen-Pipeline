# B4 regeneration exhaustion — root cause + fix options (2026-09-14)

Prompted by the 2026-09-14 alert: **dropped 28 of 39, queued 11**. Not an
outage — B4 is non-fatal since PR #444 (survivors verify/sync/post, cycle stays
green). So the live cost is (a) wasted regen spend on doomed drafts and (b)
alert noise — and, newly, (c) **a survivor count that is ratcheting down daily**.

## What is actually dropping (4 straight days, from the alert histograms)

| ET day | workable | survived | dropped | drop rate | dominant rule |
|---|---|---|---|---|---|
| 09-11 | 45 | 20 | 25 | 56% | P57 scaffold ~10+ |
| 09-12 | 45 | 17 | 28 | 62% | P57 scaffold ~24 |
| 09-13 | 41 | 13 | 28 | 68% | P57 scaffold ~24 |
| 09-14 | 39 | 11 | 28 | 72% | **P57 scaffold ~26 of 28** |

**~85–90% of every drop is P57 closer-scaffold reuse** (`check_closer_novelty`).
vp_anchor/#371 (2), P74 thesis (1), banned-vocab (2) are noise. The P59
closer-family lines in the histogram ride along on drops a P57 failure already
caused — family budget is advisory (#247), it cannot drop by itself.

This is **not** the scrape-supply constraint. **Run_Log confirms supply has been
healthy all September** — fresh eligible (Engage+Usually_Engage) ran 27–41 on
most days, and the backlog pool fed to `generation.run` has been 39–45 daily.
(An earlier "~11 eligible/day" figure was stale scrape-era memory; it does not
describe September.) Yet survivors have ratcheted **down** on that flat, healthy
input:

| ET day | generated / survived |
|---|---|
| ~09-04 | 30 |
| ~09-05 | 32 |
| (mid) | 25 |
| 09-11 | 20 |
| 09-12 | 17 |
| 09-13 | 13 |
| 09-14 | 11 |

A falling output off a flat, plentiful input is definitionally **not** a supply
problem. It is a **closer-wording** constraint firing downstream — the P57
ratchet consuming a larger fraction of a good input each day.

## Root cause: P57 is a ratchet, and it's tightening

`check_closer_novelty` fails a comment whose closer opening-bigram (e.g. "what
have", "curious what", "when you", "what's the") has already appeared **≥2
times** (`CLOSER_MAX_REUSE=2`) in the **last 100 approved** comments
(`CLOSER_CENSUS_RECENT_COMMENTS=100`).

Two facts combine into a ratchet:
1. The generator closes with a **small set of ~5–8 Wh-question stems**. The same
   openings recur ("What have you…", "What's the…", "When you…", "Curious what…").
2. Each day's survivors are appended to the approved corpus, so they **saturate
   their own bigrams** in the rolling-100 window. At ~11–20 approvals/day the
   100-window holds only ~5–7 days, so it doesn't recycle fast enough.

Structural ceiling: **P57 lets through at most ≈ 2 × (distinct closer openings
the generator actually produces) comments per ~100-comment window.** With a
narrow stem set that ceiling is low, and survivors decay toward it — the
20→17→13→11 slide, drop rate 56→72% and still climbing. Left alone it keeps
tightening.

Confirmed already-shipped, so NOT the fix:
- Batch is capped: `generation.run(cfg, limit=cfg.daily_post_cap)` (main.py:335).
- B4 is non-fatal (PR #444). Denominator = the cap, not the whole backlog.

## Fix options (ranked; none change a cap without Derek)

### A. Raise the numerator — make the generator produce more distinct closers *(durable, recommended)*
The ceiling rises directly with the number of distinct closer openings. Two
sub-levers, both rule-preserving:

- **A1 — feed the saturated openings to the model up front.** `closer_counts`
  is already computed and passed to the *gate* but never shown to the
  *generator* (`_generate_one` injects it into `check_closer_novelty`, not the
  user prompt). The model discovers a stem is dead only via regen feedback, one
  wasted attempt at a time, and starts every fresh comment blind. Injecting
  "these closer openings are over-used, avoid them: […]" lets it dodge them on
  attempt 1. This is a **negative/avoid list → safe under P61** (positive
  examples become templates; banned lists don't). Attacks waste *and* the
  ratchet. Cheapest high-leverage change.
- **A2 — broaden the closer repertoire / cut the reflex to Wh-question closers**
  in the rubric/generation prompt. The stems that saturate are exactly the
  "Wh- starter" question-closers that generic anti-slop guidance also flags (see
  the stop-slop reference Brent shared — it independently bans Wh- starters and
  question openers). This is a **voice call → rubric-patcher, Derek-gated.**

### B. Lower the *generation* limit toward realistic survivor count *(stops the bleeding, no throughput loss)*
Survivors are diversity-bound (~11), not batch-bound: feeding 39 vs ~15 yields
roughly the same ~11 survivors — the extra 24 only generate, fail regen, and get
dropped **after we pay for them**. Lowering `limit` from `daily_post_cap` (45)
toward the empirical survivor count saves the doomed-regen spend and quiets B4,
and loses zero real posts (throughput is already ~11–20/day, far under 45). Pure
config/arg pacing; touches no voice guard. Does **not** fix the ratchet — pair
with A.

### C. Loosen P57 itself *(Derek voice call — evidence now exists)*
P57's own exit criterion: *"If the scaffold check is still a top drop reason
after a clean cycle, revisit it then, with evidence."* We now have 4 days of it
being ~90% of drops. Legitimate to revisit:
- `CLOSER_MAX_REUSE` 2→3: raises the ceiling ~50%.
- census window 100→~40: recycles in ~2.7 days instead of ~6.7, so stale
  saturation clears faster.
Both weaken a real variety guard → **rubric-patcher + Derek**, not a unilateral
edit. Note these are CODE constants (`mechanical_checks.py`), not sheet keys.

### D. Raise scrape supply (V2 lanes) — CONCLUSIVELY NOT the fix
Run_Log settles this: supply has been 27–41 fresh / 39–45 backlog all September
while survivors fell to 11. We already cannot diversify the supply we have.
Adding more makes B4 trip **more**, not less (per #168). Not a B4 fix.

## Recommendation
1. **A1 now** (feed saturated openings to the generator) — rule-preserving,
   attacks both the spend waste and the ratchet. Route via rubric-patcher
   (touches the generation surface).
2. **B** alongside — lower the generation `limit` to ~15–20; recovers spend,
   no throughput cost.
3. Put **A2 / C** to Derek as the voice/taste decision (the closer repertoire
   and the P57 caps are his call, #433/#319). We now have the evidence C's own
   exit criterion asked for.

Non-solutions: raising the B4 0.5 threshold (hides the gauge), or draining a
bigger backlog (worsens it).

---

## Anti-slop steal from stop-slop (shipped 2026-09-14)

Measured the whole stop-slop catalogue against 888 live `Generated_Comment`
cells before stealing anything. Its headline tells are **essay** tells and
occur ~0 times in our 85–95-word replies: throat-clearing openers, emphasis
crutches, filler, false-agency, dramatic fragmentation. The one real, pervasive
tell is **intensifier adverbs**: `actually` 589, `just` 215, `really` 49.

Shipped (report-only + prevention, NO new hard gate — a hard drop mid-B4-ratchet
is the exact thing to avoid):
- `mechanical_checks.slop_flags()` — REPORT-ONLY intensifier-adverb flag, same
  posture as `rule5_flags`; wired into `generate_comments` → `family_note`
  (`SLOP FLAGS (report-only) …`) so the per-batch adverb rate shows in Run_Log.
- `generation_system.md` — a **CUT INTENSIFIER ADVERBS** negative note (P61-safe)
  so the adverbs are prevented at write-time, not dropped for.
- 9 tests, mutation-verified; `surface_preflight` 0 problems (no fork).

Deliberately NOT done: the absent essay-tells (speculative-rule mistake), any
hard gate, and the verifier surface (advisory since P71; its calibration harness
is retired). Wh-question-closer reduction remains a Derek voice call — it would
cut slop AND relieve the P57 ratchet, since our reflexive question-closers are
both at once.
