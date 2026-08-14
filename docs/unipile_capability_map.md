# Unipile capability map — what we can observe

**Written 2026-08-04.** Input for the feedback-signal architecture review.
Nothing here has been built.

**Read this before designing the feedback signal.** It exists so the review
argues about design rather than re-deriving the API surface from chat.

## Provenance, and what is NOT verified

Everything below is read from the **OpenAPI spec** served by the Unipile MCP
server (`list-endpoints`, `get-endpoint`). That is a primary source for the
*contract*, but:

- **No call in this document has been executed against the live API** — with
  one exception, **§1a (2026-08-14), which is LIVE-VERIFIED** against one real
  post and now governs where it disagrees with the spec. Everywhere else,
  response shapes are as specified, not as observed. The spec and the provider
  have disagreed before in this project — and §1a found one such disagreement
  (`network_distance` values).
- Where the spec marks a field optional, it is recorded as optional here. Do not
  design a metric on a field that is not `required` without checking it is
  actually populated on a real LinkedIn comment first.

Auth is `X-API-KEY` on `https://{subdomain}.unipile.com:{port}` (defaults
`api1` / `13111`). We already hold `UNIPILE_API_KEY` and `UNIPILE_DSN`.

---

## 1. The comment feedback signal

`GET /api/v1/posts/{post_id}/comments`

Query params: `account_id` (required), `cursor`, `limit` (1-100),
`sort_by` (`MOST_RECENT` | `MOST_RELEVANT`), `comment_id`.

**`post_id` must be the `social_id`** from the post object — the id visible in
the LinkedIn URL "will not work in all case" per the spec. We already do this
correctly: `unipile.UnipileClient.resolve_post()` resolves it fresh from
`Post_URL` on every post.

### The `Comment` object

| Field | Required by spec | Use |
|---|---|---|
| `reaction_counter` | **yes** | likes on our comment |
| `reply_counter` | **yes** | replies to our comment |
| `impressions_counter` | **no** | reach denominator — **may be absent** |
| `author_details.network_distance` | yes | **on `/comments` the observed value is `DISTANCE_3`, NOT the spec's `THIRD_DEGREE` (see §1a). ⚠️ ENDPOINT-SPECIFIC: `GET /users` returns `THIRD_DEGREE` for the same person (§1b) — prefer `/users`' boolean `is_relationship` to gate** |
| `id`, `post_id`, `post_urn`, `author`, `date`, `text` | yes | identity, attribution |
| `thread_id`, `picture_url`, `user_reacted` | no | |

**This is the main finding.** The original proposal was a binary — *did the
author reply*. Two graded counters are guaranteed on every comment instead, and
a reach figure is available when populated.

That matters because of the objection raised against the binary: a
few-percent-base-rate yes/no needs weeks of volume to distinguish signal from
noise. `reaction_counter` moves on every comment, and `impressions_counter`
turns counts into a **rate**, which is the only form in which a comparison
across rubric versions means anything.

**State it as a proxy** (per CLAUDE.md): reactions measure whether a comment
read as worth acknowledging. They do **not** measure whether it produced a lead.
Nothing in this API does.

### Replies specifically

The same endpoint with `comment_id` set *"returns a list of either comments on a
given post or replies on a given comment."* Pass our `Posted_Comment_ID` to get
the reply thread, each reply carrying its own author and `network_distance`.

So the original binary is available as a sub-case of a richer call, not as a
separate mechanism.

---

## 1a. LIVE-VERIFIED reply shape (2026-08-14) — the Stage-6 gate

**Read-only probe run `31772370701`** (`reply-shape-probe.yml` /
`probe_reply_shape.py`), against **QID 391, Keisha Averett's post**
(`activity:7492565205286137856`), account `rQIliTedRbOpg93c7373TA` (Brent's
testing account). Wayfinder [#160]. This is the confirmation
`src/unipile.py`'s docstring requires before `list_comments` is built. Two
GET calls, no post, no sheet write.

`resolve_post` → `social_id = "urn:li:activity:7492565205286137856"` (full URN
form; URL-encoded into the comments path and accepted), `comment_counter = 2`.

**Both calls returned `{ "object": "CommentList", "items": [...], "cursor",
"total_items", "paging": {start, page_count, total_count} }`.** On the
`comment_id`-filtered call `total_items` and `paging.total_count` are **`null`**
— only the unfiltered top-level call populates the counts.

**The four open questions (see §5), now RESOLVED:**

1. **Q1 — id equality: YES.** The top-level list returned our comment with
   `id == "7492928129771077632"`, byte-for-byte our `Posted_Comment_ID`. **The
   clean join key works; the fragile author+text fallback is not needed.**
2. **Q2 — `comment_id` filter returns replies-UNDER-ours: YES.**
   `?comment_id=<ours>` returned exactly one row — Keisha's reply
   (`id 7493699111410626561`), **not** our own comment and **not** the post's
   other top-level comments. Independent confirmation: **each reply carries
   `thread_id == our comment id`** (`"7492928129771077632"`), a second usable
   join key.
3. **Q3 — which `anyOf` shape: the LinkedIn-flavored one.** Keys observed:
   `object, id, post_id, post_urn, date, author, author_details{ id,
   is_company, headline, profile_url, network_distance, profile_picture_url },
   text, reaction_counter, reply_counter`. **`date` is ISO-8601 with ms + `Z`;
   there is NO `created_at` and NO `parent_comment_id`** — replies link upward
   via `thread_id`, not the Instagram-flavored `parent_comment_id`.
4. **Q4 — optional fields, populated selectively:**
   - `impressions_counter` — **present on our own top-level comment (value 4),
     ABSENT on the reply.** Do not assume it on a replier's comment.
   - `thread_id` — **absent on top-level, present on the reply** (= parent
     comment id). It only appears on replies.
   - `network_distance` — **present, but on THIS endpoint (`/comments`) the
     observed value is `DISTANCE_3`, NOT the spec's `THIRD_DEGREE`.** ⚠️ **The
     spelling is ENDPOINT-SPECIFIC — see §1b: the SAME replier read
     `THIRD_DEGREE` on `GET /users`.** So a gate keyed on `network_distance`
     must know which endpoint produced the value; on `/comments` use the
     `DISTANCE_1|2|3` form, on `/users` use the spec `FIRST_/SECOND_/THIRD_DEGREE`
     form. **Better: gate on `GET /users`'s boolean `is_relationship` instead
     (§1b), which sidesteps the enum entirely.** Caveat: our OWN comment's
     `author_details.network_distance` also read `DISTANCE_3`, which is
     nonsensical as a self-distance — so the field's *meaning* on a
     self-authored row needs interpretation before it gates anything; on the
     *replier's* row it is the value we want.

**Bonus finding for the DM/connection path (wayfinder #156, and the
"recipient resolution" fog):** the replier's `author_details.id`
(`"ACoAAAm3AHoB082k80H97HnWSxTyw48UQgFAoQA"`) **is the LinkedIn `provider_id`**
that `POST /chats` and `POST /users/invite` need — returned **inline on the
reply object**. So provider_id comes free with the reply; a separate
`GET /users/{identifier}` is only needed for the fields the reply does NOT
carry (`is_relationship`, `can_send_inmail`, `invitation`).

**Still unverified** (this post had one reply from one 3rd-degree replier):
the out-of-network `network_distance` form, the batch path (§3 /
open-Q2), impressions on a *reply*, and any multi-reply / paging behaviour
(`cursor` was `null` here).

---

## 1b. LIVE-VERIFIED connection/relationship shape (2026-08-15) — the connection/InMail gate

**Read-only probe run `31833477913`** (`connection-shape-probe.yml` /
`probe_connection_shape.py`, wayfinder #174), `GET /api/v1/users/{identifier}`
for the **same DISTANCE_3 replier** §1a observed (Keisha Averett,
`provider_id ACoAAAm3AHoB082k80H97HnWSxTyw48UQgFAoQA`), account
`rQIliTedRbOpg93c7373TA`, `notify` unset (no viewee notification). One GET, no
post/invite/DM/sheet-write. HTTP 200. Authorized by Brent 2026-08-15.

**The four connection/InMail gate fields are ALL spec-optional; here is what a
NOT-connected (DISTANCE_3, no-invite) profile actually returns:**

| Field | Present? | Value | Use |
|---|---|---|---|
| `is_relationship` | **yes** | `false` | **THE gate.** Boolean, always present. `false` = not connected → connection request is the bridge; `true` = 1st-degree → DM unblocked. Gate on THIS, not `network_distance`. |
| `network_distance` | yes | **`THIRD_DEGREE`** | ⚠️ **spec spelling here — DIFFERENT from `/comments`'s `DISTANCE_3` for the SAME person.** The enum is endpoint-specific; do not carry §1a's `DISTANCE_*` spelling to this endpoint. |
| `invitation` | **NO** (absent) | — | **Absent at baseline.** Per the spec it is `{type: SENT/RECEIVED, status: PENDING/IGNORED/WITHDRAWN}` — so it materializes only once an invite exists. This is how the **acceptance-watch** reads state: send invite → `invitation` appears (`SENT`/`PENDING`) → on acceptance it clears and `is_relationship` flips `true`. |
| `can_send_inmail` | **NO** (absent) | — | **Not returned on the free test account.** InMail bypass (#156) is NOT gateable here; treat InMail as unavailable until a paid seat returns this field. |

Also: `connected_at` **absent** (present only once connected — the acceptance
timestamp source), `is_self` = **`false`** (the clean self-discriminator §1a
lacked — resolves the "our own comment read DISTANCE_3" caveat). 21 top-level
keys total; the rest are profile basics (name, headline, location, counts),
deliberately not gate-relevant.

**Decisions this settles (wayfinder #174):**
1. **Gate the connection-request + DM on `GET /users` → `is_relationship`**, not
   on the reply's `network_distance`. One extra GET per candidate, but it is the
   only source of the connection state, is a clean boolean, and dodges the
   cross-endpoint enum trap.
2. **The connection-acceptance-watch CAN be built on this endpoint** — #170
   deferred it because the acceptance read-call was "unverified against the live
   provider"; it is now verified (HTTP 200, interpretable fields).

**Still unverified — the ONE residual (needs a real accepted connection the test
account does not have):** the exact ACCEPTED-state values. We have inferred the
transition (`is_relationship: true`, `invitation` cleared, `connected_at`
populated) from the baseline + spec, but never OBSERVED it, because all repliers
are DISTANCE_3 and no invite has been sent. Confirming it is a HITL setup (send
+ accept one invite on the test account, then re-probe) — the same spec-vs-
observed discipline that produced this section.

---

## 2. Webhooks — and the one that does not exist

Sources: `messaging`, `users`, `account_status`, `email`, `email_tracking`,
`calendar_event`. `POST /api/v1/webhooks` returns a `webhook_id`. Supports
`account_ids` scoping, custom `headers`, and field renaming via `data`.

> **THERE IS NO COMMENT OR POST WEBHOOK.** Comment-level feedback **must be
> polled.** This is a hard constraint and the most important line in this
> document for the architecture review: the loop cannot be event-driven
> end-to-end, and any design assuming push for comment outcomes is wrong.

What can be pushed:

| Source | Events | Relevance |
|---|---|---|
| `users` | `new_relation` | A real funnel event — someone became a connection. Fields include `user_provider_id`, `user_full_name`, `user_public_identifier`, `user_profile_url`. |
| `messaging` | `message_received`, `message_read`, `message_reaction`, `message_edited`, `message_deleted`, `message_delivered` | Inbound DM is a real funnel event. Rich payload (`chat_id`, `sender`, `message`, `reply_to`, `quoted`, …). |
| `account_status` | `creation_fail`, `deleted`, `reconnected`, `sync_success`, `stopped`, `error`, `credentials`, `permissions` | **Account health.** See below. |
| `email`, `email_tracking`, `calendar_event` | — | Not applicable to this pipeline. |

### `account_status` is worth considering on its own merits

Independent of the feedback signal. On 2026-08-04 posting went from ~6/day to a
target of 25/day, **seven days a week**, on a testing account, with spacing
tightened from 50-140 min to 20-40. If LinkedIn restricts that account, this
webhook reports it immediately. Without it, the symptom is silent failure
discovered days later.

Note the interaction with `run_log.alert()`, which now opens a GitHub Issue: an
`account_status` webhook needs a **public HTTPS endpoint to receive the POST**,
which this project does not currently have anywhere. That is a real
infrastructure question, not a code question — see open question 5.

---

## 3. Other endpoints that may matter

| Endpoint | Note |
|---|---|
| `GET /api/v1/users/{identifier}/comments` | **Possible batch path** — list all comments by a user. If it returns the same `Comment` objects, one call could replace one-call-per-posted-comment. Response shape **unverified**. See open question 2. |
| `GET /api/v1/users/relations` | Full relation list — a poll-based alternative to `new_relation`. |
| `GET /api/v1/users/invite/sent` / `received` | Invitation state. |
| `GET /api/v1/posts/{post_id}/reactions` | Reactions on the *post*, not on our comment. |
| `GET /api/v1/users/{identifier}` | Profile retrieval. |
| `POST /api/v1/linkedin` | **Raw escape hatch** — "get raw data from any endpoint". Last resort; carries no schema guarantee. |
| `GET /api/v1/chats`, `/api/v1/messages` | Poll-based DM read, if webhooks are not viable. |

---

## 4. What the pipeline already has

The plumbing is largely in place:

- `unipile.UnipileClient.resolve_post(post_url)` → `(social_id,
  comment_count)`. Fresh resolve on every post, never cached.
- `poster.py:290 post_comment()` returns Unipile's `comment_id`.
- `poster.py:514` writes it to `Posted_Comment_ID` (queue column 23).
- `Post_URL` (column 1) is retained, so `social_id` is always re-derivable.

Both identifiers a feedback job needs are already captured or recoverable. The
queue has **no outcome column of any kind** — it ends at `Posted_Comment_ID`,
`Date_Added`, `Closer_Move`, `Human_Review_Notes`.

---

## 5. Open questions for the architecture review

1. **~~Is the `comment_id` returned by `POST` the same identifier the comments
   list returns as `id`?~~ RESOLVED 2026-08-14 (§1a): YES, byte-for-byte.** The
   clean join key works; the author+text fallback is not needed.
2. **Per-post polling or batch?** ~25 calls/day versus ~1. Depends entirely on
   whether `GET /api/v1/users/{identifier}/comments` returns the counters.
   Verify before designing. **(Still open — §1a verified only the per-post
   path; the batch path is untouched.)**
3. **When is the counter sampled?** Counters keep rising. A reading at 48h and
   one at 7d are *different metrics*. Pick one sampling age and freeze it, or
   cross-version comparison is meaningless. This is a measurement-design
   decision, not an implementation detail.
4. **What is stored?** A single snapshot per comment, or a time series? A series
   costs more rows and answers "when did engagement arrive"; a snapshot is
   cheaper and answers only "how much".
5. **Webhook receiver.** `new_relation`, `message_received` and `account_status`
   all need a public HTTPS endpoint. This project is GitHub Actions and a Google
   Sheet — there is nowhere to receive a POST today. Either stand something up,
   or fall back to polling `users/relations` and `chats` on a schedule.
6. **Rate limits and cost.** Not documented in the spec surface read here.
   Unknown, and needs an answer before committing to a polling cadence.

## 6. The limitation that outranks all of the above

**`unipile_account_id` resolves to Brent Azcuna's testing account**, confirmed
by measurement on 2026-08-03 (`account-health.yml`, run `30826389396`) and by
Config row `unipile_account_id`. Staying there is Brent's deliberate decision.

Consequently `new_relation` and `message_received` on that account are **not
HuddleUp's lead funnel.** They measure whether comments read as worth responding
to — genuinely useful for rubric work, and the right thing to build first — but
no amount of instrumentation on a testing account produces funnel data for
Derek. Any plan that promises funnel measurement is promising something this
account cannot deliver.
