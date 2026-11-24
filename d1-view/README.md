# d1-view: a page over the D1 grid store

Phase 4 of `docs/d1_migration_plan.md`. A small Cloudflare Worker
(`huddleup-d1-view`) that shows every tab the pipeline keeps in D1 and lets
named editors change a short list of human-owned columns. It exists so the tabs
people edit by hand (Scored Posts, Comment_Review_Queue, Engagement Log) can
leave Google Sheets later. **Deploying it does not move any of those tabs.** It
edits only what is already in D1.

It is a separate Worker from `dispatcher/` on purpose. The dispatcher is at the
cron ceiling and drives posting, so a bug in this page must not be able to touch
scheduling.

## Routes

| Route | What |
|---|---|
| `GET /` (`/app.js`, `/app.css`) | the page |
| `GET /api/me` | the verified email, and whether it can edit |
| `GET /api/tabs` | tabs in D1, their data-row counts, and whether each is routed |
| `GET /api/tab?tab=&offset=&limit=&q=` | one page of rows, plus the editable columns |
| `GET /api/tab.csv?tab=` | the whole tab as CSV (formula-looking cells prefixed with `'`) |
| `GET /api/audit` | the latest changes made through this page |
| `POST /api/cell` | `{tab, r, col, old, new}`, one cell |

## Who can see and edit

- **Every request needs a Cloudflare Access token.** The Worker checks it itself
  (`src/auth.js`: RS256 signature against the team's certs, `aud`, `iss`,
  `exp`/`nbf`, and the email). It does not rely on Access sitting in front.
- **It fails closed.** If `ACCESS_TEAM_DOMAIN` or `ACCESS_AUD` is unset, or the
  team domain is not `https://<team>.cloudflareaccess.com`, every route answers
  503.
- **Edits need the email to be in `EDITORS`** (comma-separated, case-insensitive).
  Everyone else Access lets in can only read.
- A POST also has to be `application/json` and come from the page's own origin.

## Routed tabs only (`D1_TABS`)

**Only tabs in the `D1_TABS` repo variable can be edited.** Those are the tabs the
pipeline itself writes in D1. Every other tab in D1 is a **snapshot**: a copy
made by `d1-tab.yml mode=copy-all` while the pipeline still writes that tab in
Google Sheets. An edit to a snapshot would never be read, and the next
`copy-all replace=true` would overwrite it, so snapshots are read-only here: the
tab picker marks them `· snapshot`, `/api/tab` returns no editable columns for
them, and `POST /api/cell` answers 409.

- **It fails closed.** `D1_TABS` unset or empty means nothing is editable.
- **Ticking `Actioned` also needs the Engagement Log routed**, because it appends
  a row there. With only Scored Posts routed, `Comment_Status` is editable and
  `Actioned` is not.
- **The page reads `D1_TABS` at deploy time.** After changing the variable,
  redeploy. Routing a tab without redeploying leaves it read-only here (safe).
  Un-routing a tab without redeploying would leave a now-stale copy editable,
  so redeploy straight after un-routing.

As of 2026-11-25 none of the three tabs below is routed, so the page is
read-only for every tab until one of them moves.

## What can be edited (`src/policy.js`)

Only columns that a person owned in the Sheet. Pipeline-owned columns (status,
IDs, evidence, scores) are read-only here, because hand edits to them are
breaker-triage's job.

| Tab | Columns |
|---|---|
| Scored Posts | `Actioned` (TRUE / FALSE / blank), `Comment_Status` (blank / `Not_Queued`) |
| Comment_Review_Queue | `Human_Review_Notes` |
| Engagement Log | `Comment_Draft`, `Comment_Final`, `Derek_Feedback`, `Connection_Sent_Date`, `Connected_Date`, `Reply_Date`, `Current_Status`, `SOC_Handoff_Date`, `Notes`, `Strategy_Note` |

A value starting with `=` is refused (no formulas), as is anything over 50,000
characters.

Every edit is **compare-and-set**: the page sends the value it showed you, and
the write happens only if the row still holds exactly those bytes. Otherwise it
answers 409 with the current value and writes nothing. Each landed edit writes
one row to `grid_audit` (who, when, tab, row, column, old, new) in the same
transaction.

## Actioned → Engagement Log (the Apps Script port)

In the Sheet, an Apps Script `onEdit` trigger appended an Engagement Log row when
someone ticked `Actioned` on Scored Posts. This page does the same when
`Actioned` goes from not-true to `TRUE`:

- The row is appended to the Engagement Log in D1, with fields placed by header
  name, so the column order does not matter.
- `Lead_ID` is the next `L-NNNN` after the highest one present.
- `Current_Status` is `Commented (manual)`. `Posted_By` is the editor's email.
  The date is today in US Eastern.
- **No duplicate.** If a row with the same normalised `Post_URL` already exists,
  nothing is appended. Normalising strips the query, the fragment and any
  trailing `/`.
- **Refused while the Engagement Log is not routed.** Ticking `Actioned` then
  answers 409, so a tick here can never silently skip the append or land it in a
  snapshot.
- `FALSE`, blank, or re-saving an already-true cell appends nothing.

**This is an approximation.** The Apps Script source could not be read (403), so
the port is modelled on the pipeline's own equivalent,
`poster._append_engagement_log`. It differs in three ways: `Comment_Final` stays
blank, because the page does not know what text was posted; the status is
`(manual)` rather than `(auto)`; and `Posted_By` is an email, not an account
name. Check the first few appended rows against what the script used to write
before relying on it.

## Setup (once, by hand)

1. **Repo secret `D1_DATABASE_ID`** must already be set. It is the same D1
   database the pipeline uses.
2. **Create a Cloudflare Access application** (Zero Trust → Access →
   Applications → Self-hosted) for `huddleup-d1-view.<subdomain>.workers.dev`.
   Add a policy that allows only the people who should see the page, then copy
   the application's **AUD tag**.
3. **Set these repo variables** (Settings → Secrets and variables → Actions →
   Variables). They are not secrets.
   - `D1_VIEW_ACCESS_TEAM_DOMAIN`: `https://<team>.cloudflareaccess.com`
   - `D1_VIEW_ACCESS_AUD`: the AUD tag from step 2
   - `D1_VIEW_EDITORS`: comma-separated emails that may edit
   - `D1_TABS` is the pipeline's routing variable and is already set; the
     deploy passes it through.
4. **Dispatch `deploy-d1-view.yml`.** It runs the offline tests first, then
   deploys. It never runs on merge.

If step 2 or 3 is skipped, the deploy still succeeds and the page answers 503 to
everything. That is intended.

## Tests

```
node --test "d1-view/test/*.test.mjs"     # Node 22.13+; CI uses 24
python tests_d1_view.py                   # the same tests, as run_suites.py counts them
```

The tests run offline. D1 is stood in for by `node:sqlite`, and Access tokens
are signed by a locally generated RSA key. There is no network, no secret and no
spend. Use the glob, not the directory: `test/helpers.mjs` is not a test file.

## Known limits and open risks

- **Lost update against the pipeline.** `d1_store` (Python) does a
  read-modify-write of whole rows, and it is not atomic. If the pipeline
  rewrites a row between its own read and write, an edit made here in that gap
  is overwritten. The page's compare-and-set protects this page's writes, not the
  pipeline's. Edit the held tabs only once they have moved, and preferably
  outside a cycle.
- **`changes()` inside a D1 batch** is relied on to chain the audit and the
  append on the UPDATE. That behaviour is verified on `node:sqlite` only. **Check
  it on the first live edit:** a stale edit must answer 409 and leave no audit
  row.
- **The appended Engagement Log row is compact JSON** (it is built by SQL
  `json_replace`), not Python's `", "` spacing. The values are the same and the
  bytes differ. Byte-exact consumers (the d1-tab prefix check) will notice.
- **Search** (`q`) matches the stored JSON text, so it misses characters JSON
  escapes, such as quotes, backslashes and newlines.
- **Deploy token and account.** The workflow uses the dispatcher's
  `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`. If that token lacks D1
  edit rights, or the D1 database lives in another account (there is a separate
  `D1_ACCOUNT_ID` secret), `wrangler deploy` fails at the binding step. That is
  loud, not silent. The fix is a token with D1 rights on the right account.
