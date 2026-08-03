# Go-live readiness check

**Run:** 2026-08-02 · **Against:** `origin/master` c85b3c2 + live Config
(sheet-maintenance report, run `30758867013`)

> **PARTLY SUPERSEDED — see `docs/handoff_2026-08-02.md` § 2 for current state.**
> The staged path A–D at the foot of this file still holds and is still the
> recommendation. What has moved since this was written: the rubric is **v1.22**
> (not v1.20), the suites read **726 / 74 / 25** (not 629 / 74 / 11), Stage A has
> since been run several times so blockers 3 and 4 are no longer unknowns, and
> **B1 no longer latches at all** — it was demoted to a reported metric at PR #50
> after the flag rate was shown not to track quality (register V2). Blocker 6 (no
> feedback signal) is unchanged and is now the most load-bearing item on the list,
> because with B1 demoted there is no automated quality signal of any kind.

## Verdict

**No — not today.** Two of the blockers are credential problems that make "live"
either unsafe or pointless, and three are evidence problems: **not one comment has
ever been generated under the current rules.**

But this is not an all-or-nothing switch, and the useful answer is the staged path
at the foot of this file. **Stage A can be turned on right now with zero LinkedIn
risk** and converts three of the five blockers into evidence.

---

## What I checked, and what is genuinely healthy

| Check | Result |
|---|---|
| Offline suites | **629 / 74 / 11 PASS**, all floors met |
| `surface_preflight.check_surfaces()` | **exactly the 2 known problems** — no new drift |
| Queue schema | code expects 27 columns, sheet header has 27 — **`Human_Review_Notes` at AA landed** |
| `verifier_version` | Config `verifier_v7` **matches** code |
| Poster gate chain | layered and correctly ordered: `pipeline_enabled` → breaker latch → ET window → stale sentinel → daily cap → spacing → B2 |
| Workflow credential hygiene | the absent-secret pattern holds across all 19 files — a job that must not spend does not get the key |

Live Config, read this run:

```
daily_post_cap      = 0
weekend_post_cap    = 0
generation_enabled  = FALSE
pipeline_enabled    = TRUE
verifier_enabled    = (unset -> code default TRUE)
```

`cap = 0` is a hard stop *before* any Unipile call — `poster.py:281`,
`_posted_today(...) >= cap` is `0 >= 0`. Verified by reading, not assumed.

---

## The blockers

### 1. The Unipile credential is exposed and has not been rotated — HARD STOP

The API key was pasted into this chat. Your words: *"we wont be using the unipile
cred i have to switch account and change the repo secret later on."* Until the repo
secret is replaced, going live means posting to a real account with a credential
that is known-compromised. Nothing else on this list matters until this is done.

### 2. The account id points at the test account — going live would not do the thing

`unipile_account_id` resolves to Brent's testing account, not Derek's. So flipping
the caps today would post comments to the wrong LinkedIn. That is *safe*, but it is
not "live" — and it means blockers 1 and 2 have to be fixed in the same pass, since
fixing the key without fixing the account posts nothing useful, and fixing the
account without fixing the key posts with a compromised credential.

### 3. Zero comments have ever been generated under v1.20 — no evidence

The rubric went to v1.20 today (P72). `generation_enabled` has been `FALSE`
throughout. The A/B measured **prompt dilution**, not comment quality — its own
patch entry says so: *"the effect on comment quality is unmeasured."*

So the first comments written under the current rules would be the ones that post.
That is the wrong order.

### 4. The P71 advisory verifier has never run end to end

Auto-approve, the re-aimed B1 flag-rate breaker, and the Q:T write path were all
written today and are covered by unit tests and mutants — **not by a single live
run**. Stage 4's real path is unexercised. First exercise should not be on comments
that post.

### 5. The selector feeding it has documented defects

From today's review of rows 957–966: 3 of 10 scoring decisions were wrong, 3 more
were right for reasons that will not hold. The scorer cannot see past character 400
of a post, so it cannot distinguish a thought-leadership post from an advertisement;
it is asked to judge geography without being given the country; and it files a named
ICP in the vendor tier.

Going live posts comments on posts chosen by that selector. **This is a quality
blocker, not a safety one** — it argues for a low cap, not for waiting.

### 6. There is no feedback signal

Nothing downstream of `Posted_Status` is recorded. No reply, no connection, no DM.
If we go live we cannot tell whether it worked, and every scoring question stays
unanswerable. This is Q4 in the Derek question set for exactly this reason.

---

## Two things I could not verify, and will not guess

The maintenance report prints only the blocked keys plus `verifier_version`. It does
**not** print:

- **`breaker_tripped`** — if a latch is set, the poster returns at `poster.py:259`
  and nothing posts regardless of the caps. Needs checking before any go-live.
- **`next_post_not_before`** — a stale future value would silently delay the first
  post.

Both are two cells in the Config tab. Cheapest fix: add `Config` to `dump_rows.py`'s
`VIEWS` so they can be read read-only on demand, the same way we read Scored Posts.
Say the word and I will.

## Must fix before go-live, but not blocking today

Four human-facing cells still declare stale rubric versions — `Data Dashboard!B17`
(`v1.8`), `B18` (`v1.9 `), `Project Dashboard!B22` and `B25` (both still cite
`comment_rubric_v1_7.md` and the P54 gate that P71 removed). The dashboards are
currently lying about what governs the pipeline. Hand-edit to **v1.20**.

And **`verifier_enabled` is unset**, so the code default (`TRUE`) applies. It works,
but nobody has decided it — it should be written explicitly so the live state is a
choice rather than a fallback.

---

## The staged path

### Stage A — turn generation on with the cap at zero. **Safe to do now.**

```
generation_enabled = TRUE     daily_post_cap = 0     weekend_post_cap = 0
```

Comments generate into the queue under v1.20, Stage 4's auto-approve path runs for
real, Stage 5 syncs — and `poster.run()` stops at the cap before touching Unipile.
**Zero LinkedIn risk, by the gate chain verified above.**

This converts blockers 3, 4 and 5 from unknowns into a queue you can read. Cost is
generation spend only. It is the highest-value next step available and it needs
nothing from the credential work.

### Stage B — read the first ~20 comments

This is Derek's own model: review to improve the rules, not to gate. Feed what you
find back through `rubric-patcher`.

### Stage C — credentials, both in one pass

Rotate the `UNIPILE_API_KEY` repo secret **and** point `unipile_account_id` at the
right account. Then confirm with one deliberate post to the test account before
switching over.

### Stage D — cap at 1, for a week

`daily_post_cap = 1`. Not 2, not 5. With the retrospective-review posture there is
no human between generation and LinkedIn, so the cap is the only thing bounding a
systemic problem — at 1 you find out after one bad comment instead of twenty.
Raising it is a separate, later decision.

### Before Stage D, decide Q4

Pick one outcome to log per comment — recommended: *did the author reply*. Without
it, Stage D produces posts and no knowledge, and we are back here in three months
with the same questions.

---

**Nothing in this check changed any config.** `generation_enabled` is still `FALSE`
and both caps are still `0`.
