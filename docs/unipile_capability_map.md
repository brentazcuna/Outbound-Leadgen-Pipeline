# Unipile capability map — what we can observe

**Written 2026-08-04.** Input for the feedback-signal architecture review.
Nothing here has been built.

**Read this before designing the feedback signal.** It exists so the review
argues about design rather than re-deriving the API surface from chat.

## Provenance, and what is NOT verified

Everything below is read from the **OpenAPI spec** served by the Unipile MCP
server (`list-endpoints`, `get-endpoint`). That is a primary source for the
*contract*, but:

- **No call in this document has been executed against the live API.** Response
  shapes are as specified, not as observed. The spec and the provider have
  disagreed before in this project.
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
correctly: `poster.py:271 resolve_social_id()` resolves it fresh from
`Post_URL` on every post.

### The `Comment` object

| Field | Required by spec | Use |
|---|---|---|
| `reaction_counter` | **yes** | likes on our comment |
| `reply_counter` | **yes** | replies to our comment |
| `impressions_counter` | **no** | reach denominator — **may be absent** |
| `author_details.network_distance` | yes | `FIRST_DEGREE`/`SECOND_DEGREE`/`THIRD_DEGREE`/`OUT_OF_NETWORK` |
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

- `poster.py:271 resolve_social_id(post_url, account_id)` → `(social_id,
  comment_count)`. Fresh resolve on every post, never cached.
- `poster.py:290 post_comment()` returns Unipile's `comment_id`.
- `poster.py:514` writes it to `Posted_Comment_ID` (queue column 23).
- `Post_URL` (column 1) is retained, so `social_id` is always re-derivable.

Both identifiers a feedback job needs are already captured or recoverable. The
queue has **no outcome column of any kind** — it ends at `Posted_Comment_ID`,
`Date_Added`, `Closer_Move`, `Human_Review_Notes`.

---

## 5. Open questions for the architecture review

1. **Is the `comment_id` returned by `POST` the same identifier the comments
   list returns as `id`?** Unverified, and load-bearing. If they differ, our
   comment has to be located by author + text match, which is fragile against
   the repair pass and against LinkedIn truncation.
2. **Per-post polling or batch?** ~25 calls/day versus ~1. Depends entirely on
   whether `GET /api/v1/users/{identifier}/comments` returns the counters.
   Verify before designing.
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
