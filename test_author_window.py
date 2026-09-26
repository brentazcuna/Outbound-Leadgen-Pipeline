"""Offline tests for the AUTHOR WINDOW rule [2026-09-26]: the same posting
account may not comment on the same author twice within author_window_days
(default 7, rolling, measured from Posted_At). Per account only. Pure logic in
src/assignment.py; wiring in src/poster.run. No network: sheets, Unipile, the
clock and the roster are stubbed at the same boundary tests_logic's
_pw_run_multi uses."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from src import assignment, poster as _poster, sheets
from src.config import Config
from src.core import CS_EXPIRED, ENGAGEMENT, PS_SKIPPED_AUTHOR_WINDOW
from src.posting_account import PostingAccount
from src.scoring import _author_key

_failures = 0


def check(label, cond, detail=""):
    global _failures
    print(("PASS " if cond else "FAIL ") + label + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        _failures += 1


ET = ZoneInfo("America/New_York")
NOW = datetime(2026, 9, 26, 12, 0, 0, tzinfo=ET)

# --- Identity: mirrors scoring._author_key exactly, plus provider id -------
for li, name in [("https://www.linkedin.com/in/Krista-Leh/", "Krista Leh"),
                 ("https://linkedin.com/in/chereeraymsed?x=1", "Cheree R."),
                 ("", "  Rhonda Lawson "), ("https://example.com/profile", "No Handle")]:
    ids = assignment.author_identities(li, name)
    check(f"identity parity with scoring._author_key: {li or name!r}",
          ids == frozenset({_author_key({"Author_LI_URL": li, "Author_Name": name})}), str(ids))
check("identity: provider id adds a pid: key alongside the handle key",
      assignment.author_identities("https://x/in/a", "A", "ACoP1") == frozenset({"li:a", "pid:ACoP1"}))
check("identity: nothing known -> empty set", assignment.author_identities("", "", "") == frozenset())

# --- Pure window logic --------------------------------------------------------
H: dict = {}
assignment.record_author_post(H, "A", frozenset({"li:x"}), NOW - timedelta(days=3))
assignment.record_author_post(H, "A", frozenset({"li:x"}), NOW - timedelta(days=5))  # older: must not win
check("record keeps the LATEST post per (account, identity)", H["A"]["li:x"] == NOW - timedelta(days=3))
r = assignment.author_window_reopens_at(H, "A", frozenset({"li:x"}), NOW, 7)
check("blocked inside the window; reopens 7 days after the latest comment", r == NOW + timedelta(days=4), str(r))
check("SAME ACCOUNT ONLY: another account is clear for the same author",
      assignment.author_window_reopens_at(H, "B", frozenset({"li:x"}), NOW, 7) is None)
check("clear once the window has passed (8 days)",
      assignment.author_window_reopens_at(H, "A", frozenset({"li:x"}), NOW + timedelta(days=5), 7) is None)
check("boundary: exactly 7 days later is clear (window is strict)",
      assignment.author_window_reopens_at(H, "A", frozenset({"li:x"}), NOW + timedelta(days=4), 7) is None)
# (A mutant that drops the `window_days <= 0` test is EQUIVALENT: a 0-day window
# reopens at the last comment's own time, which is never in the future. Kept
# explicit in the code for readability; no test can distinguish it.)
check("window 0 disables the rule",
      assignment.author_window_reopens_at(H, "A", frozenset({"li:x"}), NOW, 0) is None)
check("ANY identity match blocks (union): a pid match with a different handle still blocks",
      assignment.author_window_reopens_at({"A": {"pid:P1": NOW - timedelta(days=1)}}, "A",
                                          frozenset({"li:new-handle", "pid:P1"}), NOW, 7) is not None)

# --- Config -------------------------------------------------------------------
check("Config.author_window_days: missing -> 7", Config(raw={}).author_window_days == 7)
check("Config.author_window_days: '0' disables", Config(raw={"author_window_days": "0"}).author_window_days == 0)
check("Config.author_window_days: blank / garbage -> 7 (rule stays ON)",
      Config(raw={"author_window_days": ""}).author_window_days == 7
      and Config(raw={"author_window_days": "seven"}).author_window_days == 7)
check("Config.author_window_days: negative -> 0", Config(raw={"author_window_days": "-2"}).author_window_days == 0)
check("Config.author_window_days: '10' -> 10", Config(raw={"author_window_days": "10"}).author_window_days == 10)


# --- poster.run end to end ----------------------------------------------------
class _Cfg:
    pipeline_enabled = True
    breaker_tripped = ""
    unipile_account_id = "A"
    daily_post_cap = 25
    weekend_post_cap = 25
    default_hourly_cap = 3
    default_max_per_wake = 3
    default_ramp_days = 14
    urgency_days = 7
    next_post_not_before = None
    spacing_minutes = (20, 40)
    posting_window = ("08:00", "20:00")
    mention_author_enabled = False
    raw: dict = {}

    def __init__(self, window=7):
        self.author_window_days = window


def _acct(aid, priority=None):
    return PostingAccount(account_id=aid, display_name=aid, public_identifier="", enabled=True,
                          daily_cap=None, weekend_cap=None, priority=priority)


def _cand(qid, sheet_row, author_li, name="Auth", pinned=""):
    return {"Queue_ID": qid, "Post_URL": f"https://x/c{qid}", "_sheet_row": sheet_row,
            "Posted_Status": "", "Posted_At": "", "Reviewer_Decision": "Approve", "Sync_Status": "Synced",
            "Generated_Comment": "c", "Author_Name": name, "Assigned_Account": pinned, "_li": author_li}


def _hist(qid, sheet_row, account, days_ago, author_li, pid="", name="Auth", status="Posted", cid="cid"):
    return {"Queue_ID": qid, "Post_URL": f"https://x/h{qid}", "_sheet_row": sheet_row,
            "Posted_Status": status, "Posted_At": (NOW - timedelta(days=days_ago)).isoformat(timespec="seconds"),
            "Posted_Comment_ID": cid, "Posted_By_Account": account, "Reviewer_Decision": "Approve",
            "Sync_Status": "Synced", "Generated_Comment": "c", "Author_Name": name, "_li": author_li, "_pid": pid}


def run(rows, accounts, window=7, eb_days=30, resolve_pid="", bgv_raises=False):
    writes, alerts, resolved = [], [], []
    sp = [[r["Post_URL"]] for r in rows], [[r.get("_li", "")] for r in rows]
    el = ([[r["Post_URL"]] for r in rows if r.get("Posted_By_Account")],
          [[r.get("_li", "")] for r in rows if r.get("Posted_By_Account")],
          [[r.get("_pid", "")] for r in rows if r.get("Posted_By_Account")])
    eb = {r["Post_URL"]: (NOW.date() + timedelta(days=eb_days), 500 + r["_sheet_row"]) for r in rows}
    orig = (_poster._queue_rows, _poster._inside_window, _poster._scored_eb_index, _poster.unipile.UnipileClient,
            _poster._set_actioned, _poster._append_engagement_log, _poster.now_et, _poster.random.randint,
            sheets.verify_schemas, sheets.load_engagement_schema, sheets.update_values, sheets.batch_update_values,
            sheets.batch_get_values, _poster.config_mod.set_value, _poster.config_mod.trip_breaker,
            _poster._resolve_accounts, _poster.run_log.alert)

    def _bgv(ranges):
        if bgv_raises:
            raise RuntimeError("sheets down")
        return list(sp) if len(ranges) == 2 else list(el)

    class _Client:
        def __init__(self, account_id):
            self.account_id = account_id

        def resolve_post(self, url):
            resolved.append((self.account_id, url))
            if len(resolved) > 10:  # watchdog: a runaway loop fails loudly instead of hanging
                raise RuntimeError("watchdog: resolve_post called more than 10 times in one wake")
            return ("sid", len(resolved), resolve_pid)

        def post_comment(self, sid, text, mentions=None):
            return "cid-new"
    try:
        _poster._queue_rows = lambda: rows
        _poster._inside_window = lambda c, n: True
        _poster._scored_eb_index = lambda: eb
        _poster.now_et = lambda: NOW
        _poster.random.randint = lambda lo, hi: 30
        sheets.verify_schemas = lambda *s: None
        sheets.load_engagement_schema = lambda: ENGAGEMENT
        sheets.update_values = lambda *a, **k: writes.append(a)
        sheets.batch_update_values = lambda *a, **k: writes.append(a)
        sheets.batch_get_values = _bgv
        _poster.config_mod.set_value = lambda k, v, note="": None
        _poster.config_mod.trip_breaker = lambda b, d: None
        _poster._set_actioned = lambda url: None
        _poster._append_engagement_log = lambda *a, **k: None
        _poster._resolve_accounts = lambda fb: accounts
        _poster.run_log.alert = lambda title, detail: alerts.append((title, detail))
        _poster.unipile.UnipileClient = _Client
        summary = _poster.run(_Cfg(window))
    finally:
        (_poster._queue_rows, _poster._inside_window, _poster._scored_eb_index, _poster.unipile.UnipileClient,
         _poster._set_actioned, _poster._append_engagement_log, _poster.now_et, _poster.random.randint,
         sheets.verify_schemas, sheets.load_engagement_schema, sheets.update_values, sheets.batch_update_values,
         sheets.batch_get_values, _poster.config_mod.set_value, _poster.config_mod.trip_breaker,
         _poster._resolve_accounts, _poster.run_log.alert) = orig
    posted_by = [w[1][0][0] for w in writes if w and isinstance(w[0], str) and w[0].split("!")[-1].startswith("AC")]
    return summary, writes, posted_by, alerts, resolved


# A has Priority 1 so the waterfall picks it OUTRIGHT: B can only win when the
# author window filters A out. (With tied blank priorities, round-robin by
# least-recently-posted would pick B anyway once A has history -- which would
# make every "B posts" assertion prove nothing.)
A, B, C = _acct("A", priority=1), _acct("B"), _acct("C")
X = "https://www.linkedin.com/in/author-x"
Y = "https://www.linkedin.com/in/author-y"

# 1. A commented on X 3 days ago -> A is filtered, B (next in the tie-break) takes the post.
s, w, by, *_ = run([_hist(1, 2, "A", 3, X), _cand(2, 3, X)], [A, B])
check("poster: the account that commented on this author inside the window is skipped; another posts it",
      by == ["B"] and s["posted"] == 1 and s.get("author_window_filtered") == 1, f"{by} {s}")
# 1b. Control: without history, A (tie-break winner) posts -- so case 1 is the rule, not the tie-break.
s, w, by, *_ = run([_cand(2, 3, X)], [A, B])
check("control: with no history the priority-1 account A posts", by == ["A"], str(by))

# 1c. Control: A has recent history on a DIFFERENT author and still posts -> priority, not round-robin, decides.
s, w, by, *_ = run([_hist(1, 2, "A", 1, Y), _cand(2, 3, X)], [A, B])
check("control: A with recent unrelated history still wins (priority decides, so B-wins proves the window)",
      by == ["A"], str(by))

# 2. Outside the window (8 days) -> A posts.
s, w, by, *_ = run([_hist(1, 2, "A", 8, X), _cand(2, 3, X)], [A, B])
check("poster: a comment 8 days ago does not block (rolling 7-day window)", by == ["A"], str(by))

# 3. Window 0 disables the rule.
s, w, by, *_ = run([_hist(1, 2, "A", 1, X), _cand(2, 3, X)], [A, B], window=0)
check("poster: author_window_days = 0 turns the rule off", by == ["A"], str(by))

# 4. Only a DIFFERENT author's history -> no effect.
s, w, by, *_ = run([_hist(1, 2, "A", 1, Y), _cand(2, 3, X)], [A, B])
check("poster: history for a different author does not block", by == ["A"], str(by))

# 5. Every account blocked, Engage_Before far out -> DEFERRED, and the wake CONTINUES to the next post.
s, w, by, *_ = run([_hist(1, 2, "A", 1, X), _hist(2, 3, "B", 2, X), _cand(3, 4, X), _cand(4, 5, Y)], [A, B])
check("poster: a post blocked on every account is DEFERRED and the wake does NOT stop -- the next post still goes",
      s.get("author_window_deferred") == 1 and s["posted"] == 1 and by == ["A"], f"{by} {s}")
check("poster: a deferred post gets NO status write (it stays a candidate for a later wake)",
      not any(PS_SKIPPED_AUTHOR_WINDOW in str(x) for x in w), str(w)[:200])

# 6. Every account blocked and no account reopens before Engage_Before -> SKIPPED, both tabs marked.
s, w, by, *_ = run([_hist(1, 2, "A", 1, X), _hist(2, 3, "B", 2, X), _cand(3, 4, X)], [A, B], eb_days=0)
flat = str(w)
check("poster: blocked past Engage_Before -> queue marked 'Skipped: author window'",
      s.get("author_window_skipped") == 1 and PS_SKIPPED_AUTHOR_WINDOW in flat, f"{s} {flat[:200]}")
check("poster: ...and the Scored Posts row marked Expired with an author-window reason (tabs agree)",
      CS_EXPIRED in flat and "Author window" in flat, flat[:300])

# 7. The window OVERRIDES a pin: pinned to A, A blocked, B clear -> NOT reassigned to B; it waits.
s, w, by, *_ = run([_hist(1, 2, "A", 1, X), _cand(2, 3, X, pinned="A")], [A, B])
check("poster: a pinned post whose account is window-blocked WAITS (window overrides pin; no reassignment)",
      by == [] and s.get("author_window_deferred") == 1, f"{by} {s}")

# 8. Provider-id guard: A's past comment carries pid P1 under an OLD handle; the target's handle differs but
#    resolve_post returns P1 -> A is stopped BEFORE the sentinel, then B posts it.
s, w, by, _al, resolved = run([_hist(1, 2, "A", 1, "https://www.linkedin.com/in/old-handle", pid="P1"),
                               _cand(2, 3, "https://www.linkedin.com/in/new-handle")], [A, B], resolve_pid="P1")
sentinels = [x for x in w if "posting" in str(x)]
check("poster: provider-id guard stops A after resolve_post (handle changed, same LinkedIn id)",
      s.get("author_window_guard") == 1 and by == ["B"], f"{by} {s}")
check("poster: ...before ANY write for A's attempt (one sentinel, from B's successful attempt only)",
      len(sentinels) == 1 and [a for a, _ in resolved] == ["A", "B", "B"], f"{sentinels} {resolved}")

# 9. Union rule for history: a row with evidence (Posted_Comment_ID) but a hand-cleared status still counts.
s, w, by, *_ = run([_hist(1, 2, "A", 1, X, status="", cid="cid-9"), _cand(2, 3, X)], [A, B])
check("poster: history counts a row that posted by EVIDENCE even with a blank status (union rule)", by == ["B"], str(by))
# 10. A Failed: attempt is not a comment and does not block.
s, w, by, *_ = run([_hist(1, 2, "A", 1, X, status="Failed: 422", cid=""), _cand(2, 3, X)], [A, B])
check("poster: a Failed attempt does not count as a comment", by == ["A"], str(by))

# 11. Fail OPEN on a history read error: the post goes out and an alert is raised.
try:
    s, w, by, al, _ = run([_hist(1, 2, "A", 1, X), _cand(2, 3, X)], [A, B], bgv_raises=True)
    _fo = (by == ["A"] and len(al) == 1 and "unreadable" in s.get("author_window_note", ""), f"{by} {al} {s}")
except Exception as exc:  # a history error that escapes poster.run IS the fail-closed regression
    _fo = (False, f"poster.run raised {type(exc).__name__}: {exc}")
check("poster: history read failure FAILS OPEN (posting continues, no crash) and alerts", *_fo)

# 13. TERMINATION BACKSTOP: simulate a regressed filter that ignores the guard's blocked pairs. The wake must
#     still END (the repeat trip sets the post aside), not re-pick A forever. A watchdog makes resolve_post raise
#     after 10 calls, so a missing backstop FAILS here instead of hanging CI.
_orig_split = assignment.split_by_author_window
_orig_client_calls = []
try:
    assignment.split_by_author_window = (
        lambda accts, hist, ids, now, days, blocked_ids=frozenset(): _orig_split(accts, hist, ids, now, days, frozenset()))
    s, w, by, _al, resolved = run([_hist(1, 2, "A", 1, "https://www.linkedin.com/in/old-handle", pid="P1"),
                                   _cand(2, 3, "https://www.linkedin.com/in/new-handle")], [A], resolve_pid="P1")
    _term = (len(resolved) <= 3 and s.get("failures", 0) == 0 and by == [], f"resolves={len(resolved)} {s}")
except Exception as exc:
    _term = (False, f"{type(exc).__name__}: {exc}")
finally:
    assignment.split_by_author_window = _orig_split
check("poster: with a regressed filter the provider-id guard still TERMINATES the wake (backstop sets the post aside)",
      *_term)

# 12. Rule off (fake cfg with no key, as older harnesses) -> no extra sheet reads at all.
_reads = []
_o = sheets.batch_get_values
try:
    sheets.batch_get_values = lambda ranges: (_reads.append(ranges), [[], []])[1]
    run([_cand(2, 3, X)], [A, B], window=0)
finally:
    sheets.batch_get_values = _o
check("poster: with the rule off, no author-history sheet reads happen", _reads == [], str(_reads))

raise SystemExit(1 if _failures else 0)
