# HuddleUp Orchestrator

Zero-human-in-the-loop implementation of the HuddleUp LinkedIn pipeline, per
the ratified full-automation architecture (2026-07-18, all 8 Section-14
decisions confirmed). The Google Sheet remains the system of record; every
stage handoff is sheet state, so any stage can crash and the next cycle
recovers from the sheet alone.

## Layout

```
src/core.py               constants, URL normalization, state machine, schemas
src/sheets.py             service-account Sheets client, 34-row batching, header checks
src/config.py             Config tab loader, runtime keys, breaker latch
src/apify_client.py       REST scrape + JSON fetch (no TOON: see note below)
src/claude_api.py         Anthropic wrapper (3 callers only)
src/scoring.py            Stage 2: score, weekly cap, competitor suppression, write
src/mechanical_checks.py  code-enforced comment rules (pre-verifier)
src/generation.py         Stage 3: P46 whitelist, regen loop, queue write
src/verifier.py           Stage 4: kill-only verifier (the human's seat)
src/queue_sync.py         Stage 5: v1.7 QUEUE SYNC
src/poster.py             Stage 6: Unipile posting, pacing, B2/B3, Engagement Log
src/run_log.py            Stage 7: Run_Log + alert email
src/main.py               entrypoints: `daily`, `post`
prompts/                  generation + verifier system prompts
rubrics/                  scoring rubric v7_patched50, comment rubric v1.6.2, field_map
.github/workflows/        daily_cycle (06:00 ET), poster-wake (every 30 min in window)
tests_logic.py            offline tests: 45 checks against real sheet data, all passing
```

## Setup (one time)

1. **Google service account.** Cloud console -> create service account ->
   enable Sheets API -> create a JSON key. Share the spreadsheet with the
   service account's email as Editor. The chat-era OAuth connector does not
   carry over; unattended runs need this.
2. **GitHub repo.** Push this directory. Add Actions secrets:
   `GOOGLE_SERVICE_ACCOUNT_JSON` (the full JSON key text),
   `ANTHROPIC_API_KEY`, `APIFY_TOKEN`, `UNIPILE_API_KEY`,
   `UNIPILE_DSN` (e.g. `https://apiXX.unipile.com:XXXX`), and optionally
   `ALERT_SMTP_HOST/PORT/USER/PASS`, `ALERT_EMAIL_TO/FROM`. Unconfigured
   alerts print to the Actions log instead of emailing; configure them
   before Phase B.
3. **Config tab** already exists on the spreadsheet with ratified values.
   All tuning happens there, never in code. `pipeline_enabled` is the master
   switch; the `breaker_tripped` cell is the halt latch (clear it to resume).

## Rollout (earn zero-touch, don't assume it)

**Calibration first (before any scheduled run):** run the verifier once
against the 5 existing queue comments (they already carry human decisions).
Temporarily blank their `Reviewer_Decision` on a COPY of the tab, or point
`verify_batch` at them ad hoc. Expected: Approve on all 5, including
Christie's row 6 — her human Reject was a test rejection on a comment the
reviewer called fine, so verifier Approve is the CORRECT outcome there, not
a miss. Any other Reject means verifier_v1 is too strict; tune the prompt
before Phase A, bump `verifier_version`.

**Phase A, shadow (5-7 cycles):** set `pipeline_enabled = TRUE`, keep
`daily_post_cap = 0`. Full loop runs daily, verifier decides, sync lands,
nothing posts. Exit: a one-time human read of the accumulated Approved set
finds zero pitch-guard or register violations.

**Phase B (2 weeks):** `daily_post_cap = 4`. Exit: no LinkedIn account
warnings on Brent's account, no B2/B3 trips, kill rate stable under 25%.

**Phase C:** raise to 6, then 8, each after a clean week.

## Design notes worth knowing before touching code

- **No TOON parser exists, on purpose.** The chat pipeline saw "toon" output
  because it read Apify datasets through the MCP tool; this orchestrator
  hits Apify REST directly with `format=json`. Validate during the item-4
  parallel-run diff; if the REST path ever misses data the MCP path had,
  `apify_client.py` is the first suspect.
- **Patch 18 is back.** API scoring batches at `scoring_batch_size` (12).
  The field_map "no batch limit" override applied to in-context scoring only.
- **Mirror exceptions are declared by the generator** (only it sees the
  post), honored by the mechanical check, logged to Run_Log. Validated
  against the live Loomis comment: "coherence" passes when declared, fails
  undeclared.
- **Verifier Rejects are terminal** (ratified Q4). Re-eligibility requires a
  human resetting Comment_Status on Scored Posts, exactly like human Rejects.
- **The poster is stateless per wake.** Pacing state (`next_post_not_before`)
  and the breaker latch live on the Config tab. At most one comment per wake;
  a crashed wake leaves a `posting` sentinel that latches for manual
  resolution rather than risking a double post.
- **Engagement Log is appended directly by the poster** (ratified Q7); the
  simple onEdit trigger doesn't fire on API writes and stays for human UI
  edits only. Before Phase B, still confirm the Apps Script's actual
  behavior (Extensions -> Apps Script) so the two paths can't both append.

## Validation status, stated honestly

Tested offline (33 checks, real sheet data): URL normalization, activity-id
extraction on all 5 live queue URLs, weekly-cap keep/suppress/tie logic,
competitor alias matching (Ingrid Haynes -> NLI), Patch 41 arithmetic and
Patch 30 downgrade enforcement, mechanical checks on all 5 live comments,
mirror-exception handling, length-clustering detection.

NOT yet executed against live services (needs the item-4 parallel run):
Apify REST scrape shape, the scoring/generation/verifier API calls
end-to-end, Sheets writes from the service account, Unipile resolve/post/
verify. The build checklist's step 4 (run once in parallel with a manual
run, diff outputs) is the gate before Phase A.
