# Fresh-eyes review — the Unipile + GitHub posting path

**Written 2026-08-05.** Commissioned to answer two questions before any
multi-account work is designed:

1. Is the existing single-account posting process doing its job correctly?
2. What does it assume that breaks when several Unipile accounts are connected,
   comments are assigned per account, and the sheet must show who posted what?

**Nothing here has been built or changed.** Every claim carries a `file:line`.
Runtime state claims are timestamped per the standing rule.

---

## 0. Verdict, in one paragraph

The posting path **does its job at N=1**, and it is unusually well-defended for
its size: the sentinel/expiry/breaker machinery is genuinely load-bearing and
several of its comments record real regressions. But it does that job while
holding the posting identity in exactly one place — a cell in the Config tab —
and **never writing that identity down anywhere durable**. Everything below
follows from that one absence. It is already an audit gap at one account; at
several accounts it is the whole problem.

The second structural finding is that **every rate limit in the poster encodes a
per-account safety property and is enforced as a global counter.** That is
correct today by coincidence (one account = one global). Connect a second
account without changing it and the two accounts *share* one account's
throughput — adding accounts would add exactly zero posting capacity.

---

## 1. What the path actually is

```
Config tab: unipile_account_id  ──┐
                                  ▼
poster.yml (cron 7,22,37,52)  →  src.main post  →  poster.run(cfg)
                                                        │
  UNIPILE_DSN  ─────────────────────────────────────────┤ _unipile_base()  :107
  UNIPILE_API_KEY  ─────────────────────────────────────┤ _headers()       :114
                                                        │
                                    account_id = cfg.unipile_account_id  :453
                                                        │
                          resolve_social_id(url, account_id)  :306  GET /posts/{aid}
                          post_comment(social_id, account_id, text)  :325  POST /comments
                          resolve_social_id(...) again  :536  ← B3 counter check
                                                        │
                     Comment_Review_Queue  U/V/X ← Posted_Status/At/Comment_ID
                     Scored Posts          V     ← Actioned=TRUE
                     Engagement Log              ← appended row
```

Two Python entry points can reach Unipile: `src/poster.py` and
`check_account_health.py`. Three workflows carry the secrets: `poster.yml:84-85`,
`daily_cycle.yml:45-46`, `account-health.yml:27-28`.

---

## 2. Findings

Ordered by consequence, not by area. Severity is about the *multi-account* goal
except where marked "already".

### F1 — The posting identity is never recorded. **High. Already a gap at N=1.**

The only code in the repo that knows *whose* account a comment posts from is
`check_account_health.py:124-135`, which formats it as a string:

> `comments would post as: {name} (@{username}) [publicIdentifier: {...}]`

and then **prints it to a workflow log** (`check_account_health.py:264`). It is
never written to a sheet, never stored, never compared against an expected value.
The workflow that runs it is `workflow_dispatch`-only.

Downstream, nothing records the account either:

- `QUEUE_COLUMNS` (`src/core.py:192-199`) — the post-related columns are
  `Posted_Status` (U), `Posted_At` (V), `Sync_Status` (W), `Posted_Comment_ID`
  (X). `Posted_Comment_ID` holds Unipile's opaque `comment_id`
  (`src/poster.py:340`), which is a comment handle, not an account.
- `ENGAGEMENT_LOG_COLUMNS` (`src/core.py:218-223`) — every `Author_*` field is
  the **lead's** identity, joined from Scored Posts (`src/poster.py:369-375`).
  `Current_Status = "Commented (auto)"` (`:367`) records *that* a machine posted,
  not *as whom*.
- `Reviewed_By` (S) looks like an actor field and is not — it holds the verifier
  *version* (`src/verifier.py:223`), and `src/config.py:71` states outright that
  it "has no consumers".

**Consequence today:** the eight comments already posted (CLAUDE.md's table, read
2026-08-04) cannot be attributed from the sheet. The only evidence of which
account they landed on is Unipile-side. If `unipile_account_id` moves to Derek's
account — one cell edit, and CLAUDE.md names it the highest-consequence cell in
the sheet — **no row written before or after that edit distinguishes the two.**

This is the finding everything else depends on. An identifier is not an optional
convenience for multi-account; it is a missing record that already exists.

### F2 — The account is late-bound, so a comment's identity can change while it waits. **High. Already a hazard.**

`account_id` is resolved **once per wake**, immediately before the loop
(`src/poster.py:453`), and closed over for every post in that wake (`:524, :526,
:536`). There is no per-row account lookup. `cfg` is re-read fresh each wake.

Meanwhile the *voice* is fixed at generation time and is a hardcoded string:
`prompts/generation_system.md:1` — "writing LinkedIn comments in Derek Luebbe's
voice". There is no template variable, no substitution point. `src/generation.py`
has zero references to `account_id` or `unipile`.

Measured queue latency is 7–9 days (`src/poster.py:246-257`). So a comment is
written in one named person's voice, waits over a week, and posts as whoever the
Config cell names at that moment — **currently Brent Azcuna's testing account**
(measured 2026-08-03, `account-health.yml` run `30826389396`).

**The voice a comment is written in and the account it posts from are two
independent, unlinked facts, and nothing in the code compares them.** That is
tolerable while the mismatch is a deliberate, documented testing decision. It
stops being tolerable the moment more than one real identity is in play.

### F3 — Credentials are process-global, but they do not need to change. **High — and this is the good news.**

`_unipile_base()` (`src/poster.py:107`) and `_headers()` (`:114`) read
`os.environ` directly and take no account argument. They read like formatting
helpers; they are actually the credential seam, and it is hardcoded to one value.

**Checked against the live Unipile OpenAPI spec, 2026-08-05:**
`GET /api/v1/accounts` — *"Returns a list of the accounts linked to Unipile"* —
is authed by the same single `X-API-KEY` header, paginates to 250, and returns
`items[]`, `total_count`, and a `status_counts` object
(`{OK, CONNECTING, CREDENTIALS, STOPPED}`). Each LinkedIn item carries `id`,
`name`, `connection_params.im.username`, `.publicIdentifier`, `.premiumFeatures`,
an optional `.proxy`, and `sources[].status`.

**So multi-account requires no new secret, no new DSN, and no change to the
credential layer at all.** One tenant key covers every connected account; the
only thing that varies per account is the `account_id` **string already passed as
a parameter** at `:314` and `:332`.

This is the single most load-bearing fact for the project, and it makes the
change far smaller than it looks. The work is threading one value, not plumbing
credentials.

### F4 — Every rate limit is a per-account safety property enforced as a global counter. **High.**

| State | Where | Shape |
|---|---|---|
| `next_post_not_before` | `src/config.py:186-193`, written `src/poster.py:579` | one Config cell |
| `daily_post_cap` / `weekend_post_cap` | `src/config.py:77-82`, `src/poster.py:131-132` | one int each |
| `_posted_today` | `src/poster.py:141-146` | counts every `Posted` row on the queue |
| `MAX_POSTS_PER_HOUR = 3` | `src/poster.py:87`, counted `:149-174` | module constant, queue-wide count |
| `MAX_POSTS_PER_WAKE = 2` | `src/poster.py:98` | module constant, per process |
| `breaker_tripped` | `src/config.py:182`, `:213-219` | one latch string |
| `_consecutive_failures` | `src/poster.py:177-200` | scans the whole queue unfiltered |

Every one of these is *shaped* like a per-account limit. `MAX_POSTS_PER_HOUR = 3`
is a LinkedIn-safety number about how fast one human plausibly comments. Spacing
of 20–40 minutes is about one person's rhythm. The daily cap is about one
account's exposure.

**Shared across N accounts, they divide one account's safe throughput by N.**
Concretely: with the code as written, connecting a second account would let the
poster alternate between two identities and post exactly the same 25 comments/day
in total — because `_posted_today` counts both, `next_post_not_before` delays
both, and the rolling-hour count sees both. Adding accounts would add zero
capacity. This is precisely the thing a load balancer is supposed to deliver, and
the current code actively cancels it.

The breaker is the sharper version of the same problem: `breaker_tripped` is one
cell, and `src/main.py`'s preflight refuses to run while it is non-empty. **One
account's expired credentials would halt scoring and generation for every
account.** And `_consecutive_failures` would trip B2 on a streak of two failures
that is not consecutive for *either* account individually.

### F5 — B3 verification is a proxy, and multiple accounts make it wrong. **Medium.**

Proof that a comment landed is `comment_counter` incrementing between two reads
of the same post (`src/poster.py:524` before, `:536` after). Any third party
commenting inside that window makes a **failed** post look successful. Any
failure of ours inside a busy post's window is invisible.

At N=1 this is an acceptable proxy on a low-traffic post. With two of our own
accounts able to target the same post, it is systematically unreliable — and it
is the input to B3, which trips the global latch.

Worth naming because a real check exists and is already documented:
`GET /api/v1/posts/{post_id}/comments` returns comment objects carrying `id` and
`author` (`docs/unipile_capability_map.md:31-48`). Looking for **our own returned
`comment_id`** in that list is verification rather than inference. Not in scope
here; recorded so the next design does not re-derive it.

### F6 — Two accounts must never comment on the same post, and nothing would stop them. **Medium. Needs a decision, then an invariant.**

Deduplication is by `Post_URL` today (`src/queue_sync.py:27-47`,
`src/poster.py:203-220`), and the pipeline generates at most one comment per post,
so the question has never arisen. Once rows carry accounts, nothing in the code
prevents two accounts commenting on the same post, and nothing enforces that they
must not.

Two identities from the same organisation appearing under one post is visible to
any human reader and is exactly the pattern platforms classify as coordinated
inauthentic behaviour. **This should be an explicit invariant with a test, not an
emergent property of there only ever being one candidate.**

### F7 — `_next_lead_id` is read-max-write and only safe because wakes serialize. **Medium.**

`src/poster.py:343-352` reads the whole `Lead_ID` column, takes `max + 1`, and
appends. It is safe today solely because `poster.yml:66-67` pins
`concurrency.group: poster-wake` with `cancel-in-progress: false`, so at most one
wake runs at a time.

If multi-account is delivered by **parallel** per-account jobs, this silently
produces duplicate `Lead_ID`s. If it is delivered by **one wake iterating
accounts**, it stays safe. That is a real fork in the design, and this function is
one of the things that decides it.

### F8 — The workflow layer has no account dimension. **Medium.**

`poster.yml:56` is one cron. `poster.yml:66` is one concurrency group whose key
contains no account. `account-health.yml` checks exactly one account, on manual
dispatch only — so a disconnected account is discovered at post time, as a B2
trip, rather than by a preflight.

Encouragingly, `check_account_health.assess()` (`check_account_health.py:69`) is
already shaped one-account-dict → verdicts. It generalizes to N accounts
unchanged; **only its caller is singular.**

### F9 — Multi-account will not raise throughput, and should not be sold as doing so. **Worth stating plainly before anything is built.**

Supply is the binding constraint: ~11 eligible rows/day against ~25/day of
posting capacity (CLAUDE.md; `docs/architecture_review_measurements.md`, measured
2026-08-04/05). Connecting a second account raises capacity to ~50/day against the
same ~11/day of supply.

**So the honest case for multi-account is identity and attribution — being able to
say who said what, and spreading a fixed volume across several identities so no
single account carries all of it — not throughput.** Volume only rises if each
account also gets its own scrape lane and its own eligible pool, which is a
separate piece of work in the scrape layer (`src/apify_client.py`), not in the
poster.

This does not argue against building it. It argues for building it as an
attribution feature with per-account limits, and for not expecting the comment
count to move.

### F10 — Alerts and Run_Log do not name an account. **Low, but cheap to fix now.**

`run_log.alert()` opens a GitHub issue and de-duplicates recurrences onto the
existing open issue (CLAUDE.md). With N accounts, a latched breaker or a failed
post produces an issue that does not say which identity is affected, and triage
becomes guesswork. The de-duplication makes it worse, not better: two accounts
failing for different reasons would collapse into one thread.

### F11 — Sheet-read cost per post is already high and scales with accounts. **Low.**

`_set_actioned` (`src/poster.py:383-390`) and `_append_engagement_log`
(`:369-375`) each do a **full-column read of Scored Posts per post**, plus
`_scored_eb_index` (`:203-220`) reads two full columns per wake. That is ~9 Sheets
calls per post. Fine at 25/day; worth knowing before multiplying by accounts.

### F12 — Documentation drift found while reading. **Low. Recorded so it is not carried forward.**

- `CLAUDE.md` records `posting_window_end` as `20:00` and the cron as
  `7,22,37,52 12-23,0-1`. `src/config.py:113` now defaults to `23:59` and
  `poster.yml:56` is `7,22,37,52 12-23,0-4`. Both moved 2026-08-04, after that
  section was written. **Re-read the Config tab before trusting either.**
- `CLAUDE.md` says `surface_preflight.check_surfaces()` performs **7** checks; the
  module's own docstring and `check_surfaces` both say **nine**, and nine exist.
- `docs/unipile_capability_map.md:128` cites `poster.py:271 resolve_social_id`;
  it is at `:306`.

---

## 3. What is genuinely right, and should survive any redesign

Recorded because a redesign that quietly drops these would be a regression, and
each one was paid for:

- **The `posting` sentinel** (`src/poster.py:525`, checked `:419-429`). A crashed
  wake latches rather than blindly retrying. Retrying blind is how one comment
  posts twice.
- **Expiry swept on both tabs** (`_select_fresh_target`, `:223-303`). Writing only
  the queue side left the two tabs disagreeing about the same post.
- **Most-urgent-first ordering** (`:246-270`), with the measured evidence for it:
  on the 2026-07-26 batch of 35 rows, all 8 deaths had ≤6 days of runway and all
  26 survivors had ≥10, no overlap.
- **`verify_schemas` placed after the cheap returns and before the try**
  (`:407-415`) — so a header drift aborts having written nothing, rather than
  writing `Failed:` by position into the tab whose header is suspect.
- **Failure path writes a real `Posted_At`** (`:592-596`) — without it, B2 could
  never trip on a live queue.
- **`assess()` is already per-account-pure** (`check_account_health.py:69`).

---

## 4. The design questions this review does not settle

These are decisions, not defects. They belong to Brent and Derek.

1. **Assignment policy.** What decides which account gets a comment — round-robin,
   least-recently-posted, ICP/topic match, or an explicit column a human sets?
2. **Voice per account.** `prompts/generation_system.md:1` hardcodes one named
   person's voice. If two accounts post, does each get its own voice — and
   therefore its own generation surface — or do all accounts post copy written in
   one voice? The second is simpler and is also the thing a reader would notice.
3. **Parallel or serial.** One wake iterating accounts (safe with the current
   `_next_lead_id`, simple, slower) versus per-account jobs in a matrix (needs
   F7 fixed and per-account concurrency groups).
4. **Blast radius of the breaker.** Should one account's failure halt only that
   account's posting, or the whole pipeline as it does today?
5. **Same-post exclusion** (F6) — near-certainly yes, but say so and test it.

---

## 5. Method note

Read directly: `src/poster.py`, `src/queue_sync.py`, `src/config.py`,
`docs/unipile_capability_map.md`. Inventory of every account touchpoint gathered
by a read-only sweep across `src/`, root scripts, `.github/workflows/`, `tests_*`
and `docs/`. The `GET /api/v1/accounts` contract in F3 was read from the Unipile
OpenAPI spec via the MCP server on 2026-08-05 — that is the *specification*, not
an observed response; no live Unipile call was made for this review. Nothing was
edited, no workflow was dispatched, no billed call was made.
