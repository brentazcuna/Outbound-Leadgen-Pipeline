# Resume prompt — paste this into the new session

Copy everything inside the fence.

---

```
Resuming work on the HuddleUp pipeline, scrape stage. Read these in order
before doing anything:

1. docs/session_handoff_2026-08-12_keyword_expansion.md   <- start here
2. docs/keyword_expansion_plan_2026-08-12.md              <- the deliverable, v2
3. docs/scrape_stage_guide.md                             <- standing guide

Branch: patches-56-57-geography-private-schools-2026-08-12
Recent commits: d293046, f43a4bc, 2b8ade2, c0e2918 (all local, not pushed)

GOAL: get more QUALIFIED posts out of harvestapi/linkedin-post-search by
adding keywords.

STATE, measured 2026-08-12 09:57 ET (13:57 UTC):
- THE PIPELINE IS DRY. Approve + blank Posted_Status = 0 across all 400
  Comment_Review_Queue rows. The 83-row backlog from 08-06 has fully drained.
- daily-cycle is disabled_manually. Last successful scrape Tue 08-11 06:55 ET
  (10:55 UTC), run 31484319955. The 24h window does not self-heal, so every
  hour off is supply permanently lost.
- poster-wake is still active, cap 25, with nothing to select.

TWO ACTIONS ARE AGREED AND WAITING ON MY EXPLICIT GO. Do not run them until
I say so, but raise them first thing:
  a) gh workflow enable daily-cycle   (restarts a live pipeline that posts
     publicly)
  b) one backdated postedLimitDate catch-up run to Tue 08-11 06:55 ET
     (billed, ~$0.30-0.60)
Note (a) only needs gh, which is already authed as brentazcuna.

DECIDED IN A GRILLING PASS — DO NOT RE-LITIGATE:
- Step 0 (re-enable + catch-up) is split out and unblocked by every gate.
- Step 1 is a FREE serial-baseline reconstruction from Apify run metadata.
- Step 2 is a concurrency ablation with arms retargeted to 18 vs 24
  (not 6/3/1), ~$2.00-2.50.
- Step 3 (dead-query read) is free and parallel, but cannot authorise any
  cut until Step 2 reports.
- Step 4 is the candidate sweep, scoring each post under BOTH patched55 and
  patched57; the same-rubric rescore doubles as the CONTROL arm.
- The LETRS arm is six strings, lead/tail: LEAD Bridge to Practice +
  LETRS cohort; RETEST LETRS training + #LETRS; TAIL LETRS Volume 2 +
  LETRS facilitator with mandatory post-text reading.
- Hold the Patch 56/57 merge until the sweep has run.

KEY FINDINGS FROM LAST SESSION (do not re-derive):
- A zero-result single-keyword Apify run costs exactly usageTotalUsd ==
  $0.00105. So per-query zero rates are recoverable FREE from run metadata,
  no dataset, no retention limit. First sample: ~25% zero rate at
  concurrency 1 -- which makes every single-observation "measured dead"
  keyword suspect, including LETRS training and #LETRS.
- "Concurrency" is the LENGTH of searchQueries in one actor call
  (apify_client.py:477), not a client setting.
- measure_keyword_candidates.run_pass() takes ONE keyword
  (run_scrape([keyword])), so it is structurally the serial arm and needs to
  accept a list before any ablation can run.
- Patch 56/57 are ONE MERGE from live, not documentation-only:
  src/scoring.py:36 loads patched55 on master and patched57 on this branch.
- Patch 9 caps international content at F2=14, so Patch 56's geography
  widening is not free upside.
- contentType can never exclude job posts (vendor confirmed); filtering must
  happen downstream or in map_record.

STANDING RULES: work in ET; all scrape-config edits route through the
rubric-patcher skill; every rescore needs a CONTROL arm (scoring flips ACTION
on 4 of 12 rows at identical input); probe_generation.py and
test_stem_ablation.py make live billed calls -- never run them casually.

FIRST: confirm the Apify and Google Sheets connectors work on this account,
re-read the live backlog and daily-cycle state, and tell me whether anything
has changed since 2026-08-12 13:57 UTC. Then ask me about Step 0.
```

---

**Optional follow-up once you're up and running** — the original step 2 of the
plan that never ran, because the skill is hidden from the model
(`disable-model-invocation: true`) and has to be typed:

```
/improve-codebase-architecture
```
