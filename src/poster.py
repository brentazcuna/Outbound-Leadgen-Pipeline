"""Stage 6: the poster. Runs on its own schedule (every 15 min inside the
posting window), stateless across wakes: all pacing state lives in Config.

Per wake, up to MAX_POSTS_PER_WAKE comments post, and across however many
wakes fire in an hour, at most MAX_POSTS_PER_HOUR actually land -- see
MAX_POSTS_PER_HOUR's comment for the arithmetic on why MAX_POSTS_PER_WAKE
alone (catch-up throughput, 2026-08-03) was not a rate limit, and run()'s
loop / the anchor-clamp comment for the catch-up scheduling itself:
1. Gate, ONCE at wake start: pipeline_enabled, breaker latch clear, inside ET
   window, verify_schemas, stale sentinel check, daily cap not reached,
   now >= next_post_not_before, B2 (ledger failure_streak), B8 (ledger
   benign_422_rate -- extraction-regression rate guard, #373). The rolling-hour
   count (MAX_POSTS_PER_HOUR) is checked fresh before EACH post in the loop,
   not just once at wake start, because it changes as this wake posts.
2. Pick the oldest Approved row with blank Posted_Status, excluding rows
   already posted (or marked expired) earlier in this same wake. A stale
   "posting" sentinel from a crashed wake alerts and is never blindly
   retried (retrying blind is how the same comment posts twice).
3. Resolve the post via `unipile.UnipileClient.resolve_post`, read social_id
   FRESH off the response (urn:li:ugcPost:... and urn:li:activity:... both
   observed live; never derive from the URL).
4. Write the "posting" sentinel, then POST the comment via
   `unipile.UnipileClient.post_comment` (multipart/form-data, account_id +
   text), expect HTTP 201 {"object": "CommentSent"}.
5. Verify: re-fetch the post, comment_counter must have incremented (B3).
6. Write back in order: Posted_Status=Posted + Posted_At + Posted_Comment_ID,
   then Actioned=TRUE on Scored Posts, then append the Engagement Log row
   directly (the simple onEdit trigger does not fire on API writes; the two
   writer paths are disjoint, so no double-append). Posted_At (and the
   Engagement Log timestamp) is a FRESH now_et() taken per post, not the
   `now` frozen at wake start -- see post_now in run()'s loop.
7. Draw the next spacing (uniform min/max_spacing_minutes) and persist
   next_post_not_before, anchored from the previous schedule (not `now`) when
   behind schedule, so a run of dropped wakes catches back up instead of
   permanently forfeiting slots.

The FIRST failure (an exception, or a B3 non-increment) stops the wake
immediately -- no further posts are attempted even if capacity/schedule
would otherwise allow more. Both the exception path and the B3 path write a
real Posted_At alongside the Failed: status, not just Posted_Status -- see
ledger.AccountLedger.failure_streak's docstring for why that matters for B2.

B2: two consecutive Failed posts trip the latch -- but a benign external 422
("post cannot be found", author deleted the post) is excused from that count
(#373) and instead feeds B8, which trips only on a FLOOD of them (a systemic
activity-ID extraction regression), not on isolated deleted posts."""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta

from . import assignment
from . import config as config_mod
from . import ledger
from . import limits
from . import run_log
from . import pacing
from . import posting_account
from . import sheets
from . import unipile
from .config import Config
from .core import (
    CS_EXPIRED, ET,
    PS_FAILED_PREFIX, PS_POSTED, PS_POSTING, PS_SKIPPED_AUTHOR_WINDOW, PS_SKIPPED_EXPIRED, QUEUE,
    QUEUE_COLUMNS, SCORED, extract_activity_id, normalize_url, now_et,
    parse_date, rows_to_dicts,
)
from .posting_account import PostingAccount
# Pacing constants and the per-account counters now live in src/pacing.py
# [2026-08-06], as a pure module in preparation for Stage 5 (multiple
# accounts). Re-exported here so `_poster.MAX_POSTS_PER_WAKE` etc. keep
# working unchanged for anything (including existing tests) that reaches for
# them off this module.
from .pacing import MAX_POSTS_PER_WAKE, MAX_POSTS_PER_HOUR, MIN_GAP_HARD_FLOOR_MIN


def _window_start(cfg: Config, now: datetime) -> datetime:
    """Today's date (from `now`, already ET) combined with posting_window_start.
    Shared by _inside_window and the catch-up anchor clamp in run().

    Deliberately always TODAY's date, even for a wrapping window (end <= start):
    its only other caller is run()'s burst-limiter clamp (`_acct_npnb >=
    window_start ? npnb : now`), whose safe direction is `now`. Overnight (now
    before today's start) a wrapping window's "open" was actually YESTERDAY's
    start, so this returns a future instant and the clamp falls to `now` -- i.e.
    normal spacing from now, never a catch-up burst. That is the safe, intended
    degrade, so this is NOT made wrap-aware; only _inside_window is."""
    start_s, _end_s = cfg.posting_window
    return now.replace(hour=int(start_s[:2]), minute=int(start_s[3:5]), second=0, microsecond=0)


def _inside_window(cfg: Config, now: datetime) -> bool:
    """True when `now` (ET) is inside the posting window. WRAP-AWARE: a window
    whose end is at/earlier than its start (e.g. 04:30 -> 04:29) is read as
    CROSSING MIDNIGHT -- open from `start` this evening through `end` early the
    next morning -- so it covers the overnight hours a same-day comparison would
    exclude. A normal window (start < end, e.g. 08:00 -> 23:59) is unchanged:
    start <= now <= end. See config.posting_window for why an end of exactly
    00:00 is still avoided (it makes start==end-adjacent degenerate); 04:29 is
    the wrap end that yields a full 24h window anchored at 04:30."""
    start_s, end_s = cfg.posting_window
    start = _window_start(cfg, now)
    end = now.replace(hour=int(end_s[:2]), minute=int(end_s[3:5]), second=0, microsecond=0)
    if start <= end:
        return start <= now <= end
    # Wrapping window: in-window at/after this evening's start OR at/before
    # tomorrow morning's end.
    return now >= start or now <= end


def _todays_cap(cfg: Config, now: datetime, account: PostingAccount) -> int:
    """[2026-08-06] Gained `account`: Stage 5 lets one Accounts row override
    the Config-wide cap for just that account, via Daily_Cap / Weekend_Cap
    (posting_account._parse_cap already turns a blank cell into None --
    "no override" -- never into 0, which is a real, different setting; see
    that function's docstring). `account.daily_cap` / `account.weekend_cap`
    win when set; a blank cell (None) falls back to `cfg.daily_post_cap` /
    `cfg.weekend_post_cap`, exactly today's single-account behaviour.

    Weekend chosen by `now.weekday() >= 5`, unchanged from before Stage 5.

    [2026-08-14] THIN WRAPPER as of stage 7a' (the cap-resolution seam): the
    actual resolution now lives in `limits.resolve_limits`, which this
    function delegates to and returns just the `daily_cap` field of. Kept as
    a wrapper (rather than updating this function's two call sites directly)
    so nothing else in this module has to change shape yet -- `pacing.decide`
    still takes a bare `cap` int, and wiring it to consume the rest of
    `EffectiveLimits` (hourly_cap, max_per_wake) is stage 7c, not this one.

    THE EXPOSURE THIS CREATES, STATED PLAINLY: `daily_post_cap` used to be
    one number bounding the whole pipeline's daily output. It is now
    effectively a PER-ACCOUNT DEFAULT -- every enabled account without its
    own override gets its OWN budget against it. N enabled accounts at the
    Config default of 25 each means up to N x 25 posts/day total, not 25
    total. That is the actual intent of per-account pacing (each account is
    a different LinkedIn identity with its own plausible posting rate), not
    an oversight -- but it means raising `daily_post_cap` now has a
    multiplied effect the moment a second account is enabled, where before
    Stage 5 it was a flat, one-account number. An operator who wants ONE
    account to post less than the shared default sets that account's
    `Daily_Cap` / `Weekend_Cap` cell on the Accounts tab; that is the lever
    for a lower per-account number, not a change to the Config default."""
    return limits.resolve_limits(account, cfg, now).daily_cap


def _alert_discrepancies(led: ledger.Ledger, now: datetime, summary: dict) -> None:
    """Stage 4 of the Posting Ledger: report rows whose sources disagree.
    [2026-08-13]

    Counting the union PREVENTS the overshoot. THIS is what makes the
    writer findable. The 2026-08-08 incident needed a human on Sheets version history
    and sat unread for three days; the 2026-08-04 sighting was never chased at
    all and its note reads "origin unknown; not in any doc." Two sightings,
    both lost. An alert naming the rows the same day turns version history
    from archaeology into a one-look answer.

    PLACEMENT, STATED PRECISELY. This docstring used to claim "called before
    EVERY early-exit gate"; that was false, and a cold review caught it
    [2026-08-13]. What is true: it runs the
    moment the queue rows exist, ahead of every gate that can be reached with
    them in hand.

    AHEAD OF: the stale-`posting` sentinel latch, the daily-cap gate, the
    spacing gate and B2. FOUR gates still precede it, listed below -- an
    earlier draft of this docstring said five and the commit message said
    four; it is four, and verify_schemas is among them by RAISING rather than
    returning. The cap gate is the one that matters most -- on ET
    2026-08-08 the cap had been reached, so wake after wake returned there,
    and an alert sited after it would not have fired on the one day it was
    needed. The sentinel latch matters for the same reason: a crashed wake is
    exactly when sheet state is worth inspecting.

    BEHIND (deliberately, and this is the honest boundary): pipeline_enabled,
    the breaker latch, the posting-window check and verify_schemas. The first
    three run before `_queue_rows()` has been called, so moving this above
    them would mean a full-tab read on every disabled, latched or
    out-of-window wake -- tens per day, to report on rows nobody is changing.
    A disabled or out-of-window pipeline is not a corruption signal.
    verify_schemas must stay ahead of any positional read of the tab, which is
    the whole reason that check exists.

    THE ONE REAL GAP THIS LEAVES: a latched breaker silences this alarm until
    a human clears the latch. That is worth knowing while investigating a
    latch, and it is a deliberate trade against the read cost, not an
    oversight. Where it costs nothing it fires: the rows are already in memory
    and there is no API call unless something is actually wrong.

    SCOPED BY KIND via discrepancies_on, NOT by date. Evidence-without-
    status is never benign and is reported whenever it appears; the legacy
    status-without-evidence shape is scoped to today, because rows posted
    before the Posted_Comment_ID column existed read that way forever and
    alerting on them every wake is how an alarm becomes noise, gets filtered,
    and loses the next real sighting. See discrepancies_on for the full
    argument and for what that asymmetry costs.

    RECURRENCE IS BY DESIGN, AND ITS COST IS REAL. run_log.alert() comments
    on the existing OPEN issue rather than opening a new one, and the subject
    here is a fixed string, so wakes collapse onto one issue. The poster is
    stateless across wakes and cannot dedupe further.

    Since evidence-without-status stopped being date-scoped, an UNREPAIRED row
    alerts every wake indefinitely -- at ~32 dispatcher runs a day plus cron,
    tens of comments a day until a human fixes the cells. Deliberate (a public
    comment the sheet does not record should not be forgettable), but not
    free, and two consequences are worth knowing:

    - THE DEDUPE ONLY HOLDS WHILE THE ISSUE IS OPEN. The natural response to a
      noisy issue is to close it, and the next wake then opens a NEW one with
      the same title. Repair the rows; do not close the issue.
    - There is no rate limit and no high-water mark of already-reported
      Queue_IDs. Either would mean persisting state the poster does not have
      -- that is source D of the plan, deliberately unbuilt.

    NEVER RAISES. Everything here runs OUTSIDE run()'s per-post try, so an
    exception would abort the wake -- and an alarm that can stop the pipeline
    posting is worse than no alarm. run_log.alert() already has this contract
    for the same reason; the belt-and-braces except is for the code around it.
    """
    # THE KEY IS ALWAYS SET -- on the success path below, and on the failure
    # path in the except. A pre-assignment here would be dead code: the except
    # already covers every way the try can exit early, and a mutation pass
    # proved it (deleting the pre-assignment changed no test, because nothing
    # could reach a state it was protecting).
    #
    # Never a fabricated zero. Absent, a caller doing
    # summary["discrepancies"] would KeyError in exactly the case the blanket
    # except exists to survive; zero would claim "checked, found none" when
    # the check never ran -- the negative-observation-as-standing-property
    # error this project keeps paying for.
    try:
        anomalies = led.discrepancies_on(now)
        summary["discrepancies"] = len(anomalies)
        if not anomalies:
            return
        lines = [
            f"Queue_ID {a.queue_id} ({a.account_id}): {a.kind}. "
            f"Posted_Status={a.posted_status!r} Posted_At={a.posted_at} "
            f"Posted_Comment_ID={a.posted_comment_id}"
            for a in anomalies
        ]
        # Explain only the kinds actually present. A fixed paragraph
        # describing an overwrite was wrong whenever the anomaly ran the other
        # way -- and that direction is reachable on a SUCCESSFUL post:
        # unipile.post_comment returns body.get("comment_id", ""), so a 201
        # carrying no comment_id writes Posted + Posted_At with blank
        # evidence, which is status-without-evidence on a comment that really
        # did land.
        kinds = {a.kind for a in anomalies}
        why = []
        if ledger.EVIDENCE_WITHOUT_STATUS in kinds:
            why.append(
                "EVIDENCE WITHOUT STATUS -- the 2026-08-08 shape. The row "
                "carries a Posted_Comment_ID, which only a successful post "
                "ever writes, but its status cell no longer says Posted. The "
                "comment is public and the sheet does not record it."
            )
        if ledger.STATUS_WITHOUT_EVIDENCE in kinds:
            why.append(
                "STATUS WITHOUT EVIDENCE. The row reads Posted but carries no "
                "Posted_Comment_ID. Either it was recorded without one (a 201 "
                "whose body had no comment_id), or the status was set by "
                "hand. NOT necessarily corruption -- check before acting."
            )
        run_log.alert(
            "Posting Ledger: posted-status and posting-evidence disagree",
            "\n\n".join(why)
            + "\n\nCheck Sheets VERSION HISTORY on these rows now, while any "
            "edit is recent: it names the editing account in one look.\n\n"
            + "\n".join(lines),
        )
    except Exception as exc:  # noqa: BLE001 - an alarm must never stop the wake
        summary["discrepancies"] = f"check failed: {type(exc).__name__}"
        print(f"[ledger discrepancy check FAILED: {type(exc).__name__}: {exc}]")


def _resolve_accounts(fallback_account_id: str) -> list[PostingAccount]:
    """The Stage 5 roster read [2026-08-06] -- and the single most important
    property of this function is what it does when that read goes wrong: IT
    CANNOT BE ALLOWED TO STOP A LIVE PIPELINE FROM POSTING.

    The Accounts tab is new (2026-08-05) and human-edited. A typo in a
    header, a deleted row, a transient Google Sheets error, or an empty tab
    are all things a human editing a spreadsheet does by accident on an
    ordinary Tuesday -- none of them are a signal that posting should stop.
    So `load_roster()` raising for ANY reason (broad except, deliberately --
    this is the one place in the codebase where the failure mode matters more
    than the failure type), OR `enabled_accounts()` coming back empty (every
    row disabled, or the tab has no rows at all), falls back to a single
    SYNTHETIC account built from `fallback_account_id` (today's
    cfg.unipile_account_id) with no roster metadata -- Enabled=True,
    everything else blank/None so `_todays_cap` and pacing behave exactly as
    they did before this stage existed. Carry on as if nothing changed.

    This is the DELIBERATE MIRROR IMAGE of `Enabled` defaulting CLOSED in
    posting_account.py. That default protects against a half-filled ROW: an
    operator who has pasted an Account_ID and a Display_Name and not gotten
    to the rest yet must not have that account start posting just because
    nothing said "no" -- a human is plausibly still mid-edit on that specific
    row, and the safe read of an ambiguous row is "not yet." A missing or
    broken ROSTER is the opposite shape of ambiguity: there is no row to be
    mid-edit on, there is just an absence, and the safe read of "we don't
    know the roster right now" is "behave as we did yesterday" -- fail OPEN.
    Both defaults protect the same live pipeline from two different failure
    shapes; getting either one backwards would either post from a
    half-configured account (posting_account.py's problem) or silently halt
    a live pipeline over a spreadsheet typo (this function's problem).

    ORDERING: when the roster resolves normally and CONTAINS
    `fallback_account_id` among its enabled accounts, that account is moved
    to the FRONT of the returned list. This is not cosmetic -- it is what
    makes today's single-account behaviour a special case of the general
    multi-account loop rather than a different code path: `_resolve_accounts`
    returning `[fallback, ...]` in that order means the wake-start gates
    below (which still gate on "the fallback account's" cap/npnb, per the
    brief) and the `accounts[0]`-sourced skipped_reason fallback in run()'s
    loop both keep meaning exactly what they meant before Stage 5, for the
    one-account-enabled case that is live today.
    """
    try:
        roster = posting_account.load_roster()
        accounts = posting_account.enabled_accounts(roster)
    except Exception:  # noqa: BLE001 - see docstring: any failure fails OPEN
        accounts = []
    if not accounts:
        return [PostingAccount(
            account_id=fallback_account_id, display_name="", public_identifier="",
            enabled=True, daily_cap=None, weekend_cap=None,
        )]
    fallback_idx = next(
        (i for i, a in enumerate(accounts) if a.account_id == fallback_account_id), None
    )
    if fallback_idx is not None and fallback_idx != 0:
        fallback_account = accounts.pop(fallback_idx)
        accounts.insert(0, fallback_account)
    return accounts


def _parse_npnb(raw: str) -> datetime | None:
    """The SAME parse Config.next_post_not_before applies to the bare key --
    replicated here (not called through a Config accessor) because Stage 5
    needs it for every account's SUFFIXED key too
    (pacing.npnb_key(account_id, fallback_account_id)), and
    Config.next_post_not_before only ever reads the bare
    "next_post_not_before" key. For the fallback account specifically, that
    bare key IS its npnb key (see pacing.npnb_key's docstring), so run()
    calls cfg.next_post_not_before directly for that one account rather than
    duplicating the read through cfg.raw -- an already-tested code path is
    preferable to a second path that happens to agree with it. Every
    non-fallback account goes through this function instead, reading
    cfg.raw directly by its suffixed key."""
    v = raw.strip()
    if not v:
        return None
    try:
        return datetime.fromisoformat(v)
    except ValueError:
        return None


def _queue_rows() -> list[dict]:
    values = sheets.get_values(QUEUE.all())
    rows = rows_to_dicts(values, QUEUE_COLUMNS)
    return [dict(r, _sheet_row=i + 2) for i, r in enumerate(rows) if str(r["Queue_ID"]).strip()]


def _scored_eb_index() -> dict[str, "object"]:
    """Resolver keys -> (Engage_Before date, Scored Posts sheet row), joined from
    Scored Posts (cols C, K). Same dual-key resolution the sync and dedup layers
    use. The ROW NUMBER is carried alongside the date [2026-07-26] so the expiry
    sweep can close the scored side too -- see _select_fresh_target."""
    urls = sheets.get_values(SCORED.col("Post_URL"))
    ebs = sheets.get_values(SCORED.col("Engage_Before"))
    index: dict[str, object] = {}
    for i, row in enumerate(urls):
        if not (row and row[0]):
            continue
        eb = parse_date(ebs[i][0]) if i < len(ebs) and ebs[i] else None
        entry = (eb, i + 2)
        index.setdefault(normalize_url(row[0]), entry)
        aid = extract_activity_id(row[0])
        if aid is not None:
            index.setdefault(f"aid:{aid}", entry)
    return index


def _total_of(cand: dict) -> float:
    """Parse the queue row's `Total` column (QUEUE_COLUMNS index 10) as a
    float for the slack-tier sort in `_select_fresh_target` (stage 7e).
    Blank or malformed -> -inf, so an unknown-score row sorts LAST within the
    slack tier -- it must never outrank a row with a real score just because
    that score could not be read. STATED AS A PROXY: this is "how good is the
    comment," not "how urgent is it" -- the urgent tier never consults it."""
    try:
        return float(cand.get("Total", ""))
    except (TypeError, ValueError):
        return float("-inf")


def _select_fresh_target(
    candidates: list[dict], eb_index: dict, today, urgency_days: int
) -> tuple[dict | None, list[dict]]:
    """PURE — the Phase B freshness guard [2026-07-22; scored side closed
    2026-07-26]. Approved queue rows are the one state the scored-side Expired
    marking never covers — so without this, day one of Phase B would post an
    approved comment onto a weeks-dead post ("expired is expired" predates
    automation and stands). Walk candidates in the order below; any whose post
    is past Engage_Before — or whose Engage_Before cannot be resolved at all
    (never post unverifiable, the Patch 50 doctrine) — is marked
    PS_SKIPPED_EXPIRED, which ends its candidacy without ever counting toward
    B2 (only "Failed:" values do).

    BOTH SIDES ARE MARKED. The original version wrote only the queue's
    Posted_Status, which left the source row on Scored Posts still reading
    Comment_Status='Approved' forever — the two tabs then disagreed about the
    same post. It was inert (read_eligible admits only blank/Not_Queued, and the
    poster skips any non-blank Posted_Status), but it accumulated one stale group
    per expiry sweep and made "how many approved comments are outstanding?"
    unanswerable from Scored Posts alone. The sweep now also writes
    Comment_Status=Expired + a Suppression_Reason, matching what
    generation.mark_expired already does for rows that expire before generation.
    A row whose Scored Posts position cannot be resolved gets the queue mark
    only — its candidacy still ends, which is the safety-critical half.

    TWO-TIER ORDER AMONG FRESH ROWS [stage 7e, 2026-08-14,
    docs/multi_account_priority_plan_2026-08-12.md]. Rows within
    `urgency_days` of `today` (eb <= today + urgency_days) are the URGENT
    tier and sort most-urgent-first (eb ascending) exactly as the pre-7e
    single order did — this keeps the expiry guarantee for every row close to
    its deadline. Rows further out are the SLACK tier and sort by `Total`
    descending instead, ties on Queue_ID (see `_total_of`). The urgent tier
    has ABSOLUTE precedence over the slack tier: every urgent row is walked
    before every slack row, so a low-scoring urgent row still posts ahead of
    a high-scoring slack one. `urgency_days` is a proxy (see
    `config.Config.urgency_days`) for "this row will expire before the
    backlog drains" — it does not model arrival rate or per-account caps.

    Pre-7e reasoning, which is why the urgent tier is ordered this way at
    all [2026-08-04]: Queue_ID order is approval order, and approval order is
    NOT deadline order -- a batch approved in one pass contains posts of
    wildly different ages, so its Queue_IDs say nothing about which comment
    dies first. Measured on the 2026-07-26 batch (35 rows): 8 expired
    unposted, and the split by remaining runway AT APPROVAL was total -- all
    8 deaths had <= 6 days left, all 26 survivors had >= 10, no overlap.
    Queue latency was 7-9 days, so anything thinner than the queue is
    depth-charged no matter how many wakes fire. Under Queue_ID order the
    poster spent its scarce capacity on whichever row happened to be
    approved earliest: QID 177 (1 day of runway) waited behind QIDs 175 and
    176 (16 and 19 days) and died while they posted with over a week to
    spare. Sorting on Engage_Before spends the next post on the row that has
    the least time left.

    Ties break on Queue_ID within each tier, so the order stays total and
    deterministic (and the int(float(...)) parse a numeric-formatted
    Queue_ID column needs is preserved -- account_health's _pick_queue_url
    asserts parity with it).

    UNRESOLVABLE ROWS SORT FIRST, deliberately, ahead of both fresh tiers.
    They can never post (Patch 50), so they belong ahead of everything:
    marking them costs one batched write and ends their candidacy
    immediately. A side effect worth naming -- because every expired row
    (unresolvable or past-due) now sorts ahead of every fresh row regardless
    of tier, a single pass marks ALL of them rather than only those that
    happened to sit below the first fresh row in the old Queue_ID order.
    That is the intended fix, not a cost: under the old order an expired row
    above no fresh row was never swept at all, which is how QID 209 sat 6
    days past its Engage_Before still reading Approve. The two-tier split
    applies ONLY among fresh rows — sweepable rows never move out of that
    leading group, which is what keeps this invariant intact.

    Returns (first fresh target or None, the batchUpdate payload for the marks)."""
    resolved: list[tuple] = []
    for cand in candidates:
        url = cand["Post_URL"]
        entry = eb_index.get(normalize_url(url))
        if entry is None:
            aid = extract_activity_id(url)
            entry = eb_index.get(f"aid:{aid}") if aid is not None else None
        eb, scored_row = entry if entry is not None else (None, None)
        resolved.append((eb, scored_row, cand))

    urgency_cutoff = today + timedelta(days=urgency_days)

    def _key(t: tuple):
        eb, _scored_row, cand = t
        qid = int(float(cand["Queue_ID"]))
        if eb is None:                    # unresolvable -> sweep, sort first
            return (0, date.min, 0.0, qid)
        if eb < today:                    # expired -> sweep, most-urgent-first
            return (0, eb, 0.0, qid)
        if eb <= urgency_cutoff:          # fresh URGENT tier
            return (1, eb, 0.0, qid)
        return (2, date.max, -_total_of(cand), qid)   # fresh SLACK tier

    ordered = sorted(resolved, key=_key)
    skip_marks: list[dict] = []
    reason = f"Approved comment expired before posting (swept {today.isoformat()})"
    for eb, scored_row, cand in ordered:
        if eb is None or eb < today:
            skip_marks.append(
                {"range": QUEUE.cell("Posted_Status", cand["_sheet_row"]), "values": [[PS_SKIPPED_EXPIRED]]}
            )
            if scored_row is not None:
                skip_marks.append(
                    {"range": SCORED.span("Comment_Status", "Suppression_Reason", scored_row),
                     "values": [[CS_EXPIRED, reason]]}
                )
            continue
        return cand, skip_marks
    return None, skip_marks


def _next_lead_id(eng_schema) -> str:
    values = sheets.get_values(eng_schema.col("Lead_ID"))
    nums = []
    for row in values:
        if row and row[0].strip().upper().startswith("L-"):
            try:
                nums.append(int(row[0].strip()[2:]))
            except ValueError:
                continue
    return f"L-{(max(nums) + 1 if nums else 1):04d}"


def _append_engagement_log(
    eng_schema,
    queue_row: dict,
    now: datetime,
    posted_by: str,
    posted_by_account: str,
    author_provider_id: str,
) -> None:
    """Direct append (API writes do not fire the simple onEdit trigger).
    Posted text goes to Comment_Final: what posted is final by definition.
    Relationship-tracking columns stay blank for the humans/SOC process.

    `eng_schema` [2026-08-15, issue #201] is the LIVE-header Schema
    sheets.load_engagement_schema() returned this wake (see poster.run) --
    NOT the module-level, static core.ENGAGEMENT. Every named value below is
    placed at whatever PHYSICAL column that name resolves to in the live
    header today, and the appended row is sized to the live header's actual
    width, not the frozen 32. Any column in the live header this function
    does not name -- a human-inserted column, or "Comment_Draft" under
    whatever name it currently carries -- is left blank, never guessed at.

    Posted_By [2026-08-05] is the human-facing attribution column and holds a
    DISPLAY NAME. The Accounts-tab roster (src/posting_account.py) is now
    WIRED IN as of Stage 5 [2026-08-06]: `posted_by` is the caller's
    `chosen_account.display_name or chosen_account.account_id` -- a real
    display name whenever the Accounts row has one filled in, and the
    account id ONLY as a fallback for a row that does not (e.g. an Accounts
    row a human added and has not yet filled in Display_Name for). This
    function itself does no resolving; it writes whatever string it is
    handed. Renamed from `account_id` to `posted_by` because after Stage 5
    the value is not reliably an id anymore -- the old name would have been
    actively misleading about what usually lands in the column now."""
    values = {
        "Lead_ID": _next_lead_id(eng_schema),
        "Author_Name": queue_row["Author_Name"],
        "Author_LI_URL": "",  # not on the queue schema; joined from Scored Posts below
        "Post_URL": queue_row["Post_URL"],
        "Initial_Engagement_Date": now.date().isoformat(),
        "Comment_Final": queue_row["Generated_Comment"],
        "Current_Status": "Commented (auto)",
        "Posted_By": posted_by,
        # Only post-time inbound cells (wayfinder #164/#165); the remaining
        # 15 inbound columns fill during later detection/generation stages.
        "Posted_By_Account": posted_by_account,
        "Author_Provider_ID": author_provider_id,
        # Discovery_Source [2026-09-22]: a pure carry from the queue row,
        # which already has it (generation._plan_queue_rows carries it
        # Scored Posts -> Queue, #347). .get() with a blank default, same
        # fail-open discipline as that carry -- a legacy/backfilled queue
        # row with no Discovery_Source leaves the cell blank, never KeyError.
        "Discovery_Source": queue_row.get("Discovery_Source", ""),
    }
    # Join Author_LI_URL from Scored Posts (column F) by normalized URL.
    urls = sheets.get_values(SCORED.cols("Post_URL", "Author_LI_URL"))
    want = normalize_url(queue_row["Post_URL"])
    for vals in urls:
        if vals and normalize_url(vals[0]) == want and len(vals) >= 4:
            values["Author_LI_URL"] = vals[3]
            break
    full_row = [""] * len(eng_schema.columns)
    for name, val in values.items():
        full_row[eng_schema.columns.index(name)] = val
    sheets.append_rows(
        eng_schema.tab,
        [full_row],
        expected_width=len(eng_schema.columns),
    )


def _set_actioned(post_url: str) -> None:
    values = sheets.get_values(SCORED.col("Post_URL"))
    want = normalize_url(post_url)
    for i, row in enumerate(values):
        if row and normalize_url(row[0]) == want:
            sheets.update_values(SCORED.cell("Actioned", i + 2), [["TRUE"]])
            return
    raise RuntimeError(f"Actioned write: no Scored Posts row for {post_url}")


def _author_mention(author_name: str, author_provider_id: str) -> list[dict] | None:
    """#402 -- build the Unipile `mentions` list that tags the post author, or
    None when we cannot tag confidently. Degrade-closed: this is the single
    place the "should we mention?" decision is made, so both the flag-off and
    flag-on paths route through the same rules.

    Returns None (post the comment untagged, NEVER a plain-text "@Name"
    fallback -- a fake tag reads worse) when:
      - `author_provider_id` is empty/whitespace -- the field is best-effort
        and blank on older rows (src/unipile.py:200-207); and
      - the id is not an INDIVIDUAL id. Individuals begin `ACo`/`ADo`; a
        company profile_id is numeric and out of scope for v1 (the ticket
        limits mentions to individuals -- tagging a company page is a
        different, unvalidated shape).

    A blank display name still tags: Unipile takes the visible label from
    `name`, so an empty name would render an empty tag; fall back to the id
    only to avoid that, but a real name is expected on every queue row."""
    pid = (author_provider_id or "").strip()
    if not pid:
        return None
    if not (pid.startswith("ACo") or pid.startswith("ADo")):
        return None
    name = (author_name or "").strip() or pid
    return [{"name": name, "profile_id": pid}]


def _parse_posted_at(raw: str) -> datetime | None:
    """A queue Posted_At stamp -> aware datetime (naive assumed ET), or None
    when blank/unparseable. The poster writes isoformat(timespec="seconds")."""
    text = (raw or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=ET)


def _author_window_history(rows: list[dict], eng_schema, now: datetime,
                           window_days: int) -> tuple[dict, dict[str, str], str]:
    """[2026-09-26] Build the AUTHOR WINDOW history for this wake: returns
    (history, li_by_url, note). See assignment's AUTHOR WINDOW block for the
    rule and the identity proxy.

    - Timestamps + account come from the QUEUE rows this wake already read
      (`rows`): a row counts if ledger.counts_as_posted says so (status OR
      evidence -- the union rule), it carries Posted_By_Account, and its
      Posted_At falls inside the window.
    - Identity comes from two lazy column reads: Scored Posts (Post_URL,
      Author_LI_URL -- also the source of the TARGET's handle, returned as
      li_by_url) and the Engagement Log (Post_URL, Author_LI_URL,
      Author_Provider_ID -- the only place a past post's provider id lives).

    FAILS OPEN (Derek 2026-09-26, option 5A): any read error returns an EMPTY
    history plus a note naming it; the caller alerts and posting continues. A
    sheet hiccup must not become a silent posting gap -- the cost of failing
    open is at most one repeat within the window for this one wake."""
    history: dict = {}
    try:
        sp_cols = sheets.batch_get_values([SCORED.col("Post_URL"), SCORED.col("Author_LI_URL")])
        el_cols = sheets.batch_get_values([eng_schema.col("Post_URL"), eng_schema.col("Author_LI_URL"),
                                           eng_schema.col("Author_Provider_ID")])
    except Exception as exc:  # noqa: BLE001 - fail open, reported by the caller
        return {}, {}, f"author window history unreadable ({type(exc).__name__}: {exc}); rule not applied this wake"

    def _col(cols, i):
        return [(r[0] if r else "") for r in (cols[i] if i < len(cols) else [])]

    sp_url, sp_li = _col(sp_cols, 0), _col(sp_cols, 1)
    li_by_url: dict[str, str] = {}
    for i, url in enumerate(sp_url):
        if url and i < len(sp_li) and sp_li[i]:
            li_by_url.setdefault(normalize_url(url), sp_li[i])
    el_url, el_li, el_pid = _col(el_cols, 0), _col(el_cols, 1), _col(el_cols, 2)
    el_by_url: dict[str, tuple[str, str]] = {}
    for i, url in enumerate(el_url):
        if url:
            el_by_url[normalize_url(url)] = (el_li[i] if i < len(el_li) else "",
                                             el_pid[i] if i < len(el_pid) else "")
    horizon = now - timedelta(days=window_days)
    for r in rows:
        account = (r.get("Posted_By_Account") or "").strip()
        if not account or not ledger.counts_as_posted(r):
            continue
        stamp = _parse_posted_at(r.get("Posted_At", ""))
        if stamp is None or stamp <= horizon:
            continue
        key = normalize_url(r.get("Post_URL", ""))
        el_li_v, el_pid_v = el_by_url.get(key, ("", ""))
        ids = assignment.author_identities(el_li_v or li_by_url.get(key, ""),
                                           r.get("Author_Name", ""), el_pid_v)
        assignment.record_author_post(history, account, ids, stamp)
    return history, li_by_url, ""


def _author_window_skip_marks(cand: dict, eb_entry, reopen: datetime) -> list[dict]:
    """Marks for a target that cannot clear the author window before its
    Engage_Before: the queue row gets PS_SKIPPED_AUTHOR_WINDOW and -- when the
    Scored Posts row resolves -- Comment_Status=Expired with a reason naming
    the window, mirroring the expiry sweep so the two tabs never disagree."""
    marks = [{"range": QUEUE.cell("Posted_Status", cand["_sheet_row"]),
              "values": [[PS_SKIPPED_AUTHOR_WINDOW]]}]
    scored_row = eb_entry[1] if eb_entry is not None else None
    if scored_row is not None:
        marks.append({"range": SCORED.span("Comment_Status", "Suppression_Reason", scored_row),
                      "values": [[CS_EXPIRED,
                                  f"Author window: every account commented on this author "
                                  f"recently; earliest reopening {reopen.isoformat(timespec='minutes')} "
                                  f"is after Engage_Before"]]})
    return marks


def run(cfg: Config) -> dict:
    now = now_et()
    summary = {"posted": 0, "skipped_reason": "", "failures": 0}

    if not cfg.pipeline_enabled:
        summary["skipped_reason"] = "pipeline_enabled FALSE"
        return summary
    if cfg.breaker_tripped:
        summary["skipped_reason"] = f"breaker latch: {cfg.breaker_tripped}"
        return summary
    if not _inside_window(cfg, now):
        summary["skipped_reason"] = "outside posting window"
        return summary

    # Header check for all THREE tabs this stage writes by derived position:
    # QUEUE (Posted_Status / Posted_At / Posted_Comment_ID) and SCORED (the
    # expiry sweep in _select_fresh_target and _set_actioned) keep the STRICT,
    # position-exact check via verify_schemas, unchanged. ENGAGEMENT
    # (_append_engagement_log appends by position) is DIFFERENT as of
    # 2026-08-15 (issue #201, ACTIVE INCIDENT): it resolves positions from the
    # LIVE header instead, via sheets.load_engagement_schema() -- see that
    # function's docstring for why. Both checks are placed here on purpose:
    # AFTER the cheap early returns, so a wake that will no-op anyway spends
    # no reads, and BEFORE _queue_rows() and the try below, so a drift or a
    # missing required Engagement Log column aborts having written nothing.
    # Inside the try it would write "Failed: ..." by position into the very
    # tab whose header is suspect, and count toward B2.
    sheets.verify_schemas(QUEUE, SCORED)
    eng_schema = sheets.load_engagement_schema()

    rows = _queue_rows()

    # fallback_account_id [2026-08-06] -- the account attributed pre-roster
    # history (see ledger.attributed_to). Kept as its own name distinct from
    # "the account currently posting," because Stage 5 has more than one of
    # the latter: this id is specifically the one whose blank-Posted_By_Account
    # history the attribution proxy folds in, and the one _resolve_accounts
    # puts first when it is present in the roster.
    # HOISTED here [2026-08-13] because the ledger below needs it, and the
    # ledger is built before the sentinel latch can return.
    fallback_account_id = cfg.unipile_account_id

    # led [2026-08-13]: the wake's single record of what every account has
    # done, built ONCE from the wake-start snapshot that five separate
    # counters used to re-derive from, and kept current by led.record() as
    # this wake posts. Those five each read Posted_Status, a mutable
    # spreadsheet cell, so an external writer that overwrote it lowered the
    # daily count and raised the cap's effective ceiling (ET 2026-08-08: 28
    # posted against a cap of 25). The Ledger counts a row if EITHER the
    # status or the posting evidence says it posted -- a UNION -- so no single
    # source can lower a count.
    #
    # Built and checked HERE, before the sentinel latch below can return --
    # see _alert_discrepancies for the full placement rationale.
    led = ledger.Ledger.from_rows(rows, fallback_account_id)
    _alert_discrepancies(led, now, summary)

    stale_sentinels = [r for r in rows if r["Posted_Status"].strip() == PS_POSTING]
    if stale_sentinels:
        config_mod.trip_breaker(
            "B3-adjacent",
            f"stale 'posting' sentinel on Queue_ID(s) "
            f"{[r['Queue_ID'] for r in stale_sentinels]}: a wake crashed mid-post. "
            "Verify on LinkedIn whether the comment landed, resolve the row by "
            "hand (Posted or Failed), then clear this latch.",
        )
        summary["skipped_reason"] = "stale posting sentinel, latched"
        return summary

    # accounts [2026-08-06]: the roster this wake may post from, resolved
    # ONCE at wake start (not re-read mid-wake, same discipline as `rows`).
    # See _resolve_accounts's docstring for the fail-OPEN behaviour when the
    # Accounts tab is missing, empty, or errors -- that behaviour is what
    # keeps every test and every live wake below working when only one
    # account has ever existed.
    accounts = _resolve_accounts(fallback_account_id)

    # Wake-start early-exit gates keep gating on the FALLBACK account only
    # [2026-08-06] -- cheap short-circuits before the per-account loop below
    # does the real (and more expensive) per-account gating. `accounts[0]`
    # is guaranteed to be the fallback account by _resolve_accounts's
    # ordering guarantee, so this is not an arbitrary choice of which
    # account's cap/schedule stands in for "should this wake even try."
    cap = _todays_cap(cfg, now, accounts[0])
    posted_today_snapshot = led.for_account(fallback_account_id).posted_today(now)
    if posted_today_snapshot >= cap:
        summary["skipped_reason"] = f"daily cap {cap} reached"
        return summary
    # npnb key [2026-08-06]: pacing.npnb_key(fallback_account_id,
    # fallback_account_id) is always the bare "next_post_not_before", so
    # reading cfg.next_post_not_before directly here remains correct and is
    # the already-tested code path -- see _parse_npnb's docstring for why
    # every OTHER account below goes through that function instead.
    npnb = cfg.next_post_not_before
    if npnb is not None and now < npnb:
        summary["skipped_reason"] = f"spacing: next post not before {npnb.isoformat()}"
        return summary

    # B2 [2026-08-06]: STAYS GLOBAL, computed PER ACCOUNT. If ANY account in
    # the roster has 2 consecutive Failed: posts, the whole pipeline halts,
    # exactly as before Stage 5 -- whether one account's failures should only
    # halt that one account is an open question (architecture review
    # candidate 07), and the conservative default kept here on purpose is
    # the existing whole-pipeline halt. Do NOT build per-account breaker
    # scoping; that is out of scope for this stage.
    for _b2_account in accounts:
        _b2_led = led.for_account(_b2_account.account_id)
        if _b2_led.failure_streak() >= 2:
            config_mod.trip_breaker("B2", "2 consecutive Unipile post failures")
            summary["skipped_reason"] = "B2 tripped"
            return summary
        # B8 [#373]: benign 422 "post cannot be found" rows are excused from
        # B2's consecutive count (an author deleting one post must not halt the
        # pipeline). But a FLOOD of the identical 422 signals a systemic
        # activity-ID extraction regression -- default-closed, that must still
        # halt. A distinct breaker from B2 so the reason is legible in the
        # latch, and per-account for the same reason B2 is.
        _b422 = _b2_led.benign_422_rate()
        if _b422 >= ledger.BENIGN_422_RATE_TRIP:
            config_mod.trip_breaker(
                "B8",
                f"{_b422} of the last {ledger.BENIGN_422_RATE_WINDOW} post "
                f"attempts are 422 'post cannot be found' -- activity-ID "
                f"extraction may be broken",
            )
            summary["skipped_reason"] = "B8 tripped"
            return summary

    # _scored_eb_index() is an expensive sheet read (2 full-column fetches).
    # Fetched lazily -- on the first iteration that actually has a candidate
    # to evaluate -- but cached in this variable and reused across every
    # remaining loop iteration, so a 4-post wake still reads it only once
    # (not zero, and not four). A wake with no candidates at all never reads
    # it, same as before this change.
    eb_index: dict | None = None
    window_start = _window_start(cfg, now)

    # AUTHOR WINDOW [2026-09-26]: same account, same author, not twice inside
    # author_window_days (0 = off). getattr: the real Config always defines it
    # (default 7); only an offline fake cfg can lack it, and then the rule is
    # off and no extra sheet reads happen -- older poster tests are unchanged.
    # History is built LAZILY with eb_index (only on a wake with candidates)
    # and updated after every post this wake. blocked_pairs holds (sheet_row,
    # account_id) pairs the post-resolve provider-id guard found blocked.
    author_window_days = int(getattr(cfg, "author_window_days", 0) or 0)
    author_hist: dict | None = None
    author_li_by_url: dict[str, str] = {}
    blocked_pairs: set[tuple[int, str]] = set()

    # clients [2026-08-06]: one unipile.UnipileClient per account that
    # actually posts this wake, built LAZILY at point of use rather than one
    # per enabled account up front -- most wakes post from at most
    # MAX_POSTS_PER_WAKE accounts' worth of posts, often just one, so
    # constructing N clients for N enabled accounts every wake would build
    # clients that are never used.
    clients: dict[str, unipile.UnipileClient] = {}

    # npnb_by_account [2026-08-06]: per-account next_post_not_before, seeded
    # once from Config. The fallback account reuses `npnb` (already read
    # above via the tested cfg.next_post_not_before accessor); every other
    # account reads its suffixed key (pacing.npnb_key) via _parse_npnb, which
    # replicates that accessor's exact parse rather than diverging from it --
    # see _parse_npnb's docstring.
    npnb_by_account: dict[str, datetime | None] = {}
    for _acct in accounts:
        if _acct.account_id == fallback_account_id:
            npnb_by_account[_acct.account_id] = npnb
        else:
            npnb_by_account[_acct.account_id] = _parse_npnb(
                cfg.raw.get(pacing.npnb_key(_acct.account_id, fallback_account_id), "")
            )

    # `rows` (and posted_today_snapshot, taken from it above) is a wake-start
    # snapshot and goes stale as we post within this wake. THE LEDGER IS WHAT
    # KEEPS UP [2026-08-13]: one ledger.record() per successful post now does
    # what posts_this_wake_total, posts_this_wake_by_account and
    # posted_stamps_by_account did between them -- three counters of the same
    # event, incremented at three different lines, which is how they could get
    # out of step. The per-account ceiling reads led.for_account(id)
    # .posts_this_wake() and the ADDITIONAL global ceiling reads
    # led.posts_this_wake_total(); at N=1 those are numerically identical every
    # wake, which is exactly why confusing them would slip past every N=1 test.
    posted_ids: list[str] = []
    excluded_rows: set[int] = set()  # sheet rows posted or expiry-marked this wake
    # excluded_urls [2026-08-06]: the same-post/CIB invariant. excluded_rows
    # is keyed by sheet ROW, so two queue rows sharing a Post_URL are BOTH
    # postable under that check alone -- harmless with one account (one of
    # OUR identities commenting on a URL twice is merely redundant), but with
    # MULTIPLE accounts it means two of our identities commenting under the
    # SAME LinkedIn post, which any reader can see and which is exactly the
    # pattern platforms classify as Coordinated Inauthentic Behavior. This
    # set is WITHIN-wake only (reset every wake, like excluded_rows) --
    # cross-wake protection remains Posted_Status, unchanged.
    excluded_urls: set[str] = set()

    while True:
        # available [2026-08-06]: accounts pacing.decide() allows to post
        # RIGHT NOW, re-evaluated fresh every iteration (same reason the old
        # single-account decide() call was re-evaluated fresh every
        # iteration: the rolling-hour count changes as this wake posts).
        # The AccountLedger handed to decide() is this account's PER-ACCOUNT
        # view, so the per-wake ceiling binds an account to MAX_POSTS_PER_WAKE
        # of ITS OWN posts (unchanged from before Stage 5); the ADDITIONAL
        # global ceiling below is what stops N accounts from together bursting
        # past MAX_POSTS_PER_WAKE for the wake as a whole.
        available: list[PostingAccount] = []
        first_blocked_reason: str | None = None
        for _account in accounts:
            # _lim [stage 7c]: resolves ALL THREE per-account limits in one
            # call -- daily_cap (was the standalone _todays_cap() call this
            # replaced), hourly_cap and max_per_wake (were bare
            # pacing.MAX_POSTS_PER_HOUR / MAX_POSTS_PER_WAKE reads). See
            # src/limits.py's docstring for the override-wins-else-Config-
            # default resolution each field uses.
            _lim = limits.resolve_limits(_account, cfg, now)
            _decision = pacing.decide(
                ledger=led.for_account(_account.account_id),
                cap=_lim.daily_cap,
                hourly_cap=_lim.hourly_cap,
                max_per_wake=_lim.max_per_wake,
                now=now,
                npnb=npnb_by_account.get(_account.account_id),
            )
            if isinstance(_decision, pacing.Allowed):
                available.append(_account)
            elif first_blocked_reason is None:
                first_blocked_reason = _decision.reason

        if not available:
            # skipped_reason is set only when this wake has posted nothing
            # yet -- exactly today's behaviour: the loop breaks silently once
            # it has posted at least one comment. The reason reported is
            # accounts[0]'s (the fallback account's, by _resolve_accounts's
            # ordering guarantee) -- exactly today's message strings
            # ("daily cap {cap} reached", "spacing: next post not before
            # ...", etc.) when there is only one account.
            if led.posts_this_wake_total() == 0:
                summary["skipped_reason"] = first_blocked_reason or ""
            break
        # Additional GLOBAL bound [2026-08-06]: IN ADDITION to whatever
        # per-account enforcement pacing.decide() already applied above, one
        # wake must not be able to burst MAX_POSTS_PER_WAKE per account x N
        # accounts. At N=1 this can only be reached after the per-account
        # ceiling has already emptied `available` on the branch above (both
        # counts are identical then), so this branch is inert for today's
        # single-account case and exists for N>1.
        #
        # DELIBERATELY STILL THE BARE MODULE CONSTANT, not a per-account
        # `_lim.max_per_wake` [stage 7c]. This bound is about the WAKE as a
        # whole (how many posts may N accounts together emit in one wake
        # burst), not about any one account's own ceiling -- per-account
        # `max_per_wake` is what pacing.decide() already enforced above, per
        # account, inside the loop. Making this one per-account would let it
        # drift with whichever account's limits happened to be resolved
        # last, which is not what "global" means. See stage 7c's plan
        # (docs/multi_account_priority_plan_2026-08-12.md) -- do not change
        # this to a per-account value.
        if led.posts_this_wake_total() >= pacing.MAX_POSTS_PER_WAKE:
            break

        candidates = [
            r for r in rows
            if r["Reviewer_Decision"].strip() == "Approve"
            and r["Sync_Status"].strip() == "Synced"
            and led.eligible(r)
            and r["_sheet_row"] not in excluded_rows
            and normalize_url(r["Post_URL"]) not in excluded_urls
        ]
        if not candidates:
            if led.posts_this_wake_total() == 0:
                summary["skipped_reason"] = "no approved unposted rows"
            break
        # Phase B freshness guard: mark expired/unverifiable candidates out of
        # candidacy FIRST (durable even if this wake later crashes), then post
        # the oldest fresh one.
        if eb_index is None:
            eb_index = _scored_eb_index()
        if author_window_days > 0 and author_hist is None:
            author_hist, author_li_by_url, _aw_note = _author_window_history(
                rows, eng_schema, now, author_window_days)
            if _aw_note:
                summary["author_window_note"] = _aw_note
                run_log.alert("Poster: author-window history unreadable", _aw_note)
        target, skip_marks = _select_fresh_target(candidates, eb_index, now.date(), cfg.urgency_days)
        if skip_marks:
            sheets.batch_update_values(skip_marks)
            # `_select_fresh_target` writes up to TWO entries per expired row
            # (the queue mark, and -- when the Scored Posts row resolves -- a
            # second mark there too), so len(skip_marks) is between n and 2n
            # expired rows, not n. [2026-08-04] `expired_skipped` reads as a
            # ROW count, so count the queue-side marks only (exactly one per
            # skipped row, always written) rather than every mark written.
            expired_rows_this_pass = {
                cand["_sheet_row"] for cand in candidates
                for mark in skip_marks
                if mark["range"] == QUEUE.cell("Posted_Status", cand["_sheet_row"])
            }
            summary["expired_skipped"] = summary.get("expired_skipped", 0) + len(expired_rows_this_pass)
            # `rows` is not refetched mid-wake, so without this the same
            # expired candidates would be re-walked (and re-marked) on every
            # remaining iteration of this loop.
            excluded_rows |= expired_rows_this_pass
            # An expired row's URL should not be re-attempted by a DIFFERENT
            # account either within the same wake -- belt-and-suspenders,
            # since the row is about to be permanently marked Skipped anyway
            # and excluded_rows already ends its candidacy, but populated for
            # consistency with the invariant: every URL that leaves candidacy
            # this wake, however it leaves, goes in here too.
            for cand in candidates:
                if cand["_sheet_row"] in expired_rows_this_pass:
                    excluded_urls.add(normalize_url(cand["Post_URL"]))
        if target is None:
            if led.posts_this_wake_total() == 0:
                summary["skipped_reason"] = "no FRESH approved rows (expired ones marked)"
            break

        # Assignment [2026-08-06; rule 2 replaced 2026-08-14 stage 7d;
        # round-robin tier added 2026-09-23 stage 7g]: WHICH of the available
        # accounts posts this target. The top Priority tier is still a
        # waterfall (unchanged from 7d); a tier with more than one tied
        # account round-robins by least-recently-posted, which is why
        # `last_post_at` is rebuilt fresh every iteration here -- `led` is
        # live and `led.record()` below updates it mid-wake, so back-to-back
        # posts in the same wake still alternate instead of both landing on
        # whichever account happened to sort first.
        # AUTHOR WINDOW filter [2026-09-26] (option 1A): drop every account that
        # commented on this target's author inside the window, then let
        # pick_account apply its own pin/priority/round-robin rules to the rest,
        # unchanged. A post blocked on EVERY eligible account is set aside for
        # this wake and the loop CONTINUES -- it must never `break` the wake the
        # way an Unavailable does, or one blocked post would stop all posting.
        # The window OVERRIDES a pin (Derek 2026-09-26): a pinned post whose
        # account is blocked waits for that account, it is not reassigned.
        target_ids: frozenset[str] = frozenset()
        candidates_for_target = available
        if author_window_days > 0:
            _aw_now = now_et()
            target_ids = assignment.author_identities(
                author_li_by_url.get(normalize_url(target["Post_URL"]), ""), target["Author_Name"])
            _guard_blocked = frozenset(a for (r, a) in blocked_pairs if r == target["_sheet_row"])
            candidates_for_target, _blocked = assignment.split_by_author_window(
                available, author_hist or {}, target_ids, _aw_now, author_window_days, _guard_blocked)
            _pinned = (target.get("Assigned_Account") or "").strip()
            if not candidates_for_target or (_pinned and _pinned in _blocked):
                # Earliest moment ANY account that could take this post reopens:
                # a pin restricts that to the pinned account; otherwise every
                # roster account counts (one pacing-blocked now but clear of the
                # window reopens "now").
                _pool = [_pinned] if _pinned else [a.account_id for a in accounts]
                _reopens = []
                for _aid in _pool:
                    if _aid in _blocked:
                        _reopens.append(_blocked[_aid])
                    else:
                        _r = assignment.author_window_reopens_at(
                            author_hist or {}, _aid, target_ids, _aw_now, author_window_days)
                        if _aid in _guard_blocked:
                            _r = _r or (_aw_now + timedelta(days=author_window_days))
                        _reopens.append(_r or _aw_now)
                _earliest = min(_reopens) if _reopens else _aw_now
                # Same dual-key resolution as _select_fresh_target (URL, then
                # activity id), so a URL variant cannot hide the deadline.
                _eb_entry = None
                if eb_index:
                    _eb_entry = eb_index.get(normalize_url(target["Post_URL"]))
                    if _eb_entry is None:
                        _aid = extract_activity_id(target["Post_URL"])
                        _eb_entry = eb_index.get(f"aid:{_aid}") if _aid is not None else None
                _eb = _eb_entry[0] if _eb_entry is not None else None
                if _eb is not None and _earliest.date() > _eb:
                    sheets.batch_update_values(_author_window_skip_marks(target, _eb_entry, _earliest))
                    summary["author_window_skipped"] = summary.get("author_window_skipped", 0) + 1
                else:
                    summary["author_window_deferred"] = summary.get("author_window_deferred", 0) + 1
                excluded_rows.add(target["_sheet_row"])
                continue
            if _blocked:
                summary["author_window_filtered"] = summary.get("author_window_filtered", 0) + 1

        last_post_at = {
            _account.account_id: led.for_account(_account.account_id).last_post_at()
            for _account in candidates_for_target
        }
        chosen = assignment.pick_account(target, candidates_for_target, last_post_at)
        if isinstance(chosen, assignment.Unavailable):
            if led.posts_this_wake_total() == 0:
                summary["skipped_reason"] = chosen.reason
            break

        sheet_row = target["_sheet_row"]
        client = clients.setdefault(
            chosen.account_id, unipile.UnipileClient(chosen.account_id)
        )
        try:
            social_id, count_before, author_provider_id = client.resolve_post(target["Post_URL"])
            # AUTHOR WINDOW, second layer [2026-09-26]: the target's provider id
            # is only known now. If THIS account commented on that provider id
            # inside the window (a handle that changed, or a name-only row the
            # handle filter could not match), stop BEFORE the sentinel -- nothing
            # has been written -- block this (row, account) pair for the rest of
            # the wake, and loop: the filter above then offers the post to
            # another account, or sets it aside.
            if author_window_days > 0 and (author_provider_id or "").strip():
                _pid_ids = assignment.author_identities("", "", author_provider_id)
                if assignment.author_window_reopens_at(
                        author_hist or {}, chosen.account_id, _pid_ids, now_et(), author_window_days):
                    # TERMINATION BACKSTOP: this `continue` relies on the filter
                    # above excluding the pair on the next pass. If it ever did
                    # not (a regression), the wake would re-pick the same account
                    # forever, calling resolve_post each time. A repeat trip on an
                    # already-blocked pair therefore sets the post aside for the
                    # rest of the wake instead.
                    if (sheet_row, chosen.account_id) in blocked_pairs:
                        excluded_rows.add(sheet_row)
                    blocked_pairs.add((sheet_row, chosen.account_id))
                    summary["author_window_guard"] = summary.get("author_window_guard", 0) + 1
                    continue
            sheets.update_values(QUEUE.cell("Posted_Status", sheet_row), [[PS_POSTING]])  # sentinel
            # #402: tag the author only when the flag is ON *and* we hold a
            # confident individual provider_id -- degrade-closed on both. The
            # flag defaults FALSE, so with no Config change the mentions arg is
            # None and post_comment emits the byte-for-byte old text-only
            # payload.
            mentions = (
                _author_mention(target["Author_Name"], author_provider_id)
                if cfg.mention_author_enabled
                else None
            )
            comment_id = client.post_comment(
                social_id, target["Generated_Comment"], mentions=mentions
            )
            # Fresh timestamp per post [2026-08-04]: `now` is frozen at wake
            # start and stays that way for the gate checks and the rolling-
            # hour count above (mid-wake re-gating is not wanted -- see the
            # comment on the rolling-hour check) -- but every post in a wake
            # was previously stamped with that SAME frozen `now`, which made
            # MAX_POSTS_PER_HOUR's counting worthless within a single wake
            # (every post this wake would look simultaneous instead of
            # spread across however long the wake actually took to run).
            post_now = now_et()
            _, count_after, _ = client.resolve_post(target["Post_URL"])
            if count_after <= count_before:
                fail_stamp = now_et().isoformat(timespec="seconds")
                sheets.update_values(
                    QUEUE.span("Posted_Status", "Posted_At", sheet_row),
                    [[PS_FAILED_PREFIX + "unverified (counter did not increment)", fail_stamp]],
                )
                config_mod.trip_breaker("B3", f"Queue_ID {target['Queue_ID']}: 201 returned but comment_counter did not increment")
                summary["failures"] = 1
                break  # breaker just tripped -- `cfg` is stale in-memory and
                # would not see it, so the loop must stop itself here.
            stamp = post_now.isoformat(timespec="seconds")
            sheets.update_values(QUEUE.span("Posted_Status", "Posted_At", sheet_row), [[PS_POSTED, stamp]])
            sheets.update_values(QUEUE.cell("Posted_Comment_ID", sheet_row), [[comment_id]])
            # Attribution [2026-08-05, account = chosen.account_id since
            # 2026-08-06]: record WHICH account this posted from, on the
            # success path only. A SEPARATE write, not a widened span --
            # Posted_Status/Posted_At are U/V and Posted_By_Account is AC, so a
            # span across them would clobber Sync_Status, Posted_Comment_ID,
            # Date_Added, Closer_Move and Human_Review_Notes on the way past.
            sheets.update_values(QUEUE.cell("Posted_By_Account", sheet_row), [[chosen.account_id]])
            _set_actioned(target["Post_URL"])
            _append_engagement_log(
                eng_schema,
                target,
                post_now,
                chosen.display_name or chosen.account_id,
                chosen.account_id,
                author_provider_id,
            )
            # RECORDED AT THE MOMENT THE POST LANDED [2026-08-13], not after
            # the spacing write below -- and this is the one place stage 2 is
            # not a byte-for-byte refactor, so it is stated rather than left
            # to be discovered.
            #
            # Before the Ledger, three counters tracked this event:
            # posted_stamps_by_account was appended HERE, while
            # posts_this_wake_total (which summary["posted"] reported) was
            # incremented AFTER config_mod.set_value. If that Config write
            # raised, the wake reported "posted: 0" for a comment that was
            # already public. That is the same class of error as the
            # 2026-08-08 overshoot -- a real post not counted because a later,
            # unrelated write disagreed -- and reintroducing it in miniature
            # inside the module built to end it would be perverse.
            #
            # posted_ids moves up with it so summary's count and its
            # queue_id list can never disagree about the same post.
            led.record(chosen.account_id, post_now)
            posted_ids.append(str(target["Queue_ID"]))
            if author_window_days > 0 and author_hist is not None:
                # Mid-wake update so a second post on this author in the SAME
                # wake cannot clear the window (the ledger does the same for caps).
                assignment.record_author_post(
                    author_hist, chosen.account_id,
                    target_ids | assignment.author_identities("", "", author_provider_id),
                    post_now)
            lo, hi = cfg.spacing_minutes
            gap = max(random.randint(lo, hi), MIN_GAP_HARD_FLOOR_MIN)
            # Catch-up anchor [2026-08-03; per-account since 2026-08-06]:
            # anchor from THIS ACCOUNT's PREVIOUS schedule, not `now`,
            # whenever that previous schedule is still inside today's
            # posting window. On schedule, that npnb is already in the
            # future or None/today-ish, so this is a no-op vs anchoring on
            # `now`. Behind schedule (npnb <= now), anchoring on npnb rather
            # than `now` keeps the accumulated gaps from a run of dropped
            # wakes stacking up so the NEXT wake still looks "due" until the
            # schedule is caught up, instead of every wake silently
            # resetting the clock to `now` and permanently forfeiting the
            # missed slots.
            #
            # The clamp to window_start is required, not cosmetic: if npnb is
            # STALE (e.g. from days ago, because the pipeline was paused or
            # every wake in between failed the earlier gates), anchoring on it
            # unclamped would make the gap arithmetic think we are days behind
            # schedule -- `now` would look "due" for many more gap-widths than
            # actually elapsed today, and a single wake could burn straight
            # through daily_post_cap in one burst instead of pacing across the
            # rest of today's window. Clamping the anchor to max(npnb,
            # window_start) means a stale npnb behaves as "on schedule from
            # window start today", which is the correct fallback: caught up,
            # not catastrophically behind.
            _acct_npnb = npnb_by_account.get(chosen.account_id)
            anchor = _acct_npnb if (_acct_npnb is not None and _acct_npnb >= window_start) else now
            npnb_by_account[chosen.account_id] = anchor + timedelta(minutes=gap)
            config_mod.set_value(
                pacing.npnb_key(chosen.account_id, fallback_account_id),
                npnb_by_account[chosen.account_id].isoformat(),
            )
            excluded_rows.add(sheet_row)
            # Same-post invariant (see excluded_urls's comment above): every
            # URL that posts this wake is excluded from every OTHER row this
            # wake, so a second queue row for the same Post_URL cannot post
            # from a different account (or the same one) later in this wake.
            excluded_urls.add(normalize_url(target["Post_URL"]))
        except Exception as exc:  # noqa: BLE001 - every failure becomes sheet state
            # Posted_At on the failure path too [2026-08-04]: previously this
            # wrote ONLY Posted_Status, leaving Posted_At blank on every
            # Failed: row. That made the failure-streak sort key ("" for
            # every failure) sort BEFORE every real Posted_At timestamp, so
            # reversed() always started at the most recent SUCCESS instead of
            # the most recent attempt -- B2 could never trip on a live queue
            # (see ledger.AccountLedger.failure_streak). A real timestamp here
            # makes that sort chronological again.
            #
            # Posted_By_Account is deliberately NOT written here [2026-08-05].
            # Attribution is a fact about a post that HAPPENED; a failed attempt
            # has no account to attribute to, and stamping one would make the
            # column read as "this account posted here" on a row where nothing
            # landed. The account that attempted is already recoverable from the
            # Failed: detail and the Actions log.
            fail_stamp = now_et().isoformat(timespec="seconds")
            sheets.update_values(
                QUEUE.span("Posted_Status", "Posted_At", sheet_row),
                [[PS_FAILED_PREFIX + str(exc)[:200], fail_stamp]],
            )
            summary["failures"] = 1
            summary["error"] = str(exc)
            break  # stop the wake on the first failure; do not attempt
            # further posts even if capacity/schedule would otherwise allow
            # more -- the summary above still reflects whatever posted
            # successfully before this failure.

    summary["posted"] = led.posts_this_wake_total()
    if posted_ids:
        summary["queue_id"] = ",".join(posted_ids)
    return summary
