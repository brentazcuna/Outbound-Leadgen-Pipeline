"""Tests for the Accreditation campaign (src/campaign_*.py). Offline: every
sheet, Unipile and alert call is stubbed. Run: python test_campaign.py"""
import sys
from datetime import datetime, timedelta

sys.path.insert(0, ".")
from src import campaign_common as cc
from src import campaign_connect as conn
from src import campaign_detect as det
from src import campaign_followup as fu
from src.config import Config
from src.core import ET
from src.unipile import FakeTransport, Response, UnipileClient

_failures = 0


def check(label, cond, detail=""):
    global _failures
    if cond:
        print(f"PASS {label}")
    else:
        _failures += 1
        print(f"FAIL {label}  {detail}")


NOW = datetime(2026, 10, 5, 10, 0, tzinfo=ET)
TODAY = NOW.date()
LIVE = Config(raw={"campaign_accred_live": "TRUE"})
OFF = Config(raw={})

# --- copy ------------------------------------------------------------------------------
t1 = cc.render(cc.TOUCH1, {"first_name": "Maria"})
check("touch1: Derek's text verbatim with the first name",
      t1 == "Hi Maria, I noticed your accreditation work. Having led accreditation processes myself, I'm "
            "exploring a model to make institution-wide accreditation more visible and collaborative across "
            "teams—with fewer meetings and less coordination. Would like to connect.", t1)
check("touch1: under the Premium note cap for a typical name", len(t1) < cc.NOTE_CAP, str(len(t1)))
check("touch2: ends with the sign-off on its own line", cc.render(cc.TOUCH2, {"first_name": "Maria"}).endswith("help with that.\n\n- Derek"))
check("touch3: carries the one-pager link and sign-off",
      "huddleuplearning.com/docs-pro/18projects\n\nBest, Derek" in cc.render(cc.TOUCH3, {"first_name": "Maria"}))
check("render: blank first_name -> None", cc.render(cc.TOUCH1, {"first_name": "  "}) is None)
check("config: campaign_accred_live defaults FALSE", OFF.campaign_accred_live is False)
check("config: campaign_accred_live TRUE when set", LIVE.campaign_accred_live is True)
check("config: campaign_accred_live 'yes' is not TRUE", Config(raw={"campaign_accred_live": "yes"}).campaign_accred_live is False)
check("columns: Derek's 13 first, in order",
      cc.COLUMNS[:13] == ["contact_id", "first_name", "last_name", "linkedin_url", "job_title", "company",
                          "touch_status", "invited_at", "connected_at", "touch2_sent_at", "touch3_sent_at",
                          "last_reply_at", "notes"])

# --- daily budget ------------------------------------------------------------------------
for c_today, p_today, want in [(0, 0, 10), (0, 15, 3), (0, 18, 0), (0, 25, 0), (5, 10, 3), (10, 0, 0),
                               (3, 20, 0), (2, 6, 8), (8, 8, 2), (0, 8, 10), (0, 9, 9)]:
    got = conn.daily_budget(c_today, p_today)
    check(f"budget: campaign {c_today} + pipeline {p_today} -> {want}", got == want, str(got))
check("budget: combined total never exceeds 18 across the grid",
      all(c + p + conn.daily_budget(c, p) <= 18 for c in range(11) for p in range(25) if c + p <= 18))
check("budget: campaign total never exceeds 10 across the grid",
      all(c + conn.daily_budget(c, p) <= 10 for c in range(11) for p in range(25)))

rows_today = [{"invited_at": "2026-10-05T09:00:00-04:00"}, {"invited_at": "2026-10-05T03:30:00Z"},
              {"invited_at": "2026-10-04T23:00:00-04:00"}, {"invited_at": ""}, {"invited_at": "garbage"}]
check("campaign_sent_today: counts only today's ET stamps (03:30Z is yesterday ET)",
      conn.campaign_sent_today(rows_today, TODAY) == 1, str(conn.campaign_sent_today(rows_today, TODAY)))

# --- helpers --------------------------------------------------------------------------------
for url, want in [("https://www.linkedin.com/in/maria-lopez/", "maria-lopez"),
                  ("https://linkedin.com/in/maria-lopez?trk=x", "maria-lopez"),
                  ("linkedin.com/in/maria-lopez/details/experience", "maria-lopez"),
                  ("maria-lopez", "maria-lopez"), ("", "")]:
    check(f"public_identifier: {url!r} -> {want!r}", cc.public_identifier(url) == want, cc.public_identifier(url))

check("precheck: no linkedin_url -> skip", conn.precheck({"first_name": "A", "linkedin_url": ""}) == (None, conn.SKIP_BAD_URL))
check("precheck: no first_name -> skip",
      conn.precheck({"first_name": "", "linkedin_url": "https://linkedin.com/in/a"}) == (None, conn.SKIP_NO_FIRST_NAME))
check("precheck: a name long enough to reach 300 chars -> skip",
      conn.precheck({"first_name": "X" * 47, "linkedin_url": "https://linkedin.com/in/a"}) == (None, cc.SKIP_NOTE_TOO_LONG))
check("precheck: 46-char name still fits",
      conn.precheck({"first_name": "X" * 46, "linkedin_url": "https://linkedin.com/in/a"})[1] is None)

for label, body, pid, invited, denied, want in [
    ("denylisted", {}, "P1", set(), True, cc.SKIP_DENYLIST),
    ("pipeline already invited", {}, "P1", {"P1"}, False, cc.SKIP_PIPELINE_INVITED),
    ("already connected", {"is_relationship": True}, "P1", set(), False, cc.SKIP_ALREADY_CONNECTED),
    ("invite pending", {"is_relationship": False, "invitation": {"type": "SENT", "status": "PENDING"}}, "P1", set(), False, cc.SKIP_INVITE_PENDING),
    ("ignored invite does not block", {"is_relationship": False, "invitation": {"status": "IGNORED"}}, "P1", set(), False, None),
    ("is_relationship 'true' string is not connected", {"is_relationship": "true"}, "P1", set(), False, None),
    ("clean profile", {"is_relationship": False}, "P1", set(), False, None),
]:
    check(f"profile_skip: {label}", conn.profile_skip(body, pid, invited, denied) == want)

msgs = [{"is_sender": 1, "timestamp": "2026-10-03T10:00:00Z"},
        {"is_sender": 0, "timestamp": "2026-10-02T10:00:00Z"},
        {"is_sender": 0, "timestamp": "2026-10-04T10:00:00.000Z"}]
since = cc.parse_ts("2026-10-01T00:00:00-04:00")
check("latest_inbound: newest message from the contact", cc.latest_inbound(msgs, since) == cc.parse_ts("2026-10-04T10:00:00Z"))
check("latest_inbound: our own messages are not replies", cc.latest_inbound(msgs[:1], since) is None)
check("latest_inbound: replies before `since` are ignored",
      cc.latest_inbound(msgs, cc.parse_ts("2026-10-05T00:00:00Z")) is None)
check("latest_inbound: is_sender False counts as inbound",
      cc.latest_inbound([{"is_sender": False, "timestamp": "2026-10-04T10:00:00Z"}], since) is not None)
for label, bad in [("missing is_sender", [{"timestamp": "2026-10-04T10:00:00Z"}]),
                   ("inbound with unreadable timestamp", [{"is_sender": 0, "timestamp": "soon"}])]:
    try:
        cc.latest_inbound(bad, since)
        check(f"latest_inbound: {label} raises", False)
    except cc.MessageShapeError:
        check(f"latest_inbound: {label} raises", True)

check("chat_index: provider -> newest chat, blanks dropped",
      cc.chat_index([{"id": "C2", "attendee_provider_id": "P1"}, {"id": "C1", "attendee_provider_id": "P1"},
                     {"id": "C3", "attendee_provider_id": ""}, {"id": "", "attendee_provider_id": "P9"}]) == {"P1": "C2"})

check("invite_expired: 29 days -> expired", det.invite_expired({"invited_at": (NOW - timedelta(days=29)).isoformat()}, NOW))
check("invite_expired: 27 days -> watched", not det.invite_expired({"invited_at": (NOW - timedelta(days=27)).isoformat()}, NOW))
check("invite_expired: unreadable stamp -> expired", det.invite_expired({"invited_at": ""}, NOW))


def r(status, **kw):
    return {"_sheet_row": kw.pop("_sheet_row", 2), "touch_status": status, "provider_id": "P1", "first_name": "Maria", **kw}


days_ago = lambda d: (NOW - timedelta(days=d)).isoformat(timespec="seconds")
due_rows = [r("Connected", connected_at=days_ago(3)), r("Connected", connected_at=days_ago(2.9)),
            r("Touch 2 Sent", touch2_sent_at=days_ago(7)), r("Touch 2 Sent", touch2_sent_at=days_ago(6.9)),
            r("Replied", connected_at=days_ago(30)), r("Touch 3 Sent", touch3_sent_at=days_ago(30)),
            r("Connected", connected_at="", ), r("Connected", connected_at=days_ago(5), provider_id=""),
            r("connected", connected_at=days_ago(4))]
got_due = [(row["touch_status"], t) for row, t in fu.due(due_rows, NOW)]
check("due: touch2 at exactly 3 days, touch3 at exactly 7, case-insensitive status, nothing else",
      got_due == [("Connected", "touch2"), ("Touch 2 Sent", "touch3"), ("connected", "touch2")], str(got_due))

# --- Unipile messaging methods over FakeTransport ------------------------------------------
t = FakeTransport([Response(201, {"object": "ChatStarted", "chat_id": "CH1"}, "")])
api = UnipileClient("ACC", transport=t, base="https://x.unipile.com", api_key="k")
body = api.start_chat("ACoP1", "hello")
call = t.calls[0]
check("start_chat: POST /api/v1/chats multipart with account, text, attendee",
      call["method"] == "POST" and call["url"] == "https://x.unipile.com/api/v1/chats"
      and call["files"] == {"account_id": (None, "ACC"), "text": (None, "hello"), "attendees_ids": (None, "ACoP1")}
      and body["chat_id"] == "CH1", str(call))
t = FakeTransport([Response(201, {"object": "MessageSent"}, "")])
UnipileClient("ACC", transport=t, base="https://x.unipile.com", api_key="k").send_chat_message("a/b", "hi")
check("send_chat_message: chat id URL-encoded, text-only multipart",
      t.calls[0]["url"] == "https://x.unipile.com/api/v1/chats/a%2Fb/messages" and t.calls[0]["files"] == {"text": (None, "hi")})
t = FakeTransport([Response(200, {"items": [{"id": "C1"}], "cursor": "n2"}, ""),
                   Response(200, {"items": [{"id": "C2"}, "junk"], "cursor": None}, "")])
chats = UnipileClient("ACC", transport=t, base="https://x.unipile.com", api_key="k").list_chats(after="2026-10-01T00:00:00")
check("list_chats: follows the cursor, drops non-dict items, passes account and after",
      [c["id"] for c in chats] == ["C1", "C2"] and t.calls[0]["params"] == {"account_id": "ACC", "limit": 100, "after": "2026-10-01T00:00:00"}
      and t.calls[1]["params"]["cursor"] == "n2", str([c["params"] for c in t.calls]))
for name, fn in [("start_chat", lambda a: a.start_chat("P", "x")), ("send_chat_message", lambda a: a.send_chat_message("C", "x")),
                 ("list_chat_messages", lambda a: a.list_chat_messages("C"))]:
    t = FakeTransport([Response(422, None, "nope")])
    try:
        fn(UnipileClient("ACC", transport=t, base="https://x.unipile.com", api_key="k"))
        check(f"{name}: non-2xx raises", False)
    except RuntimeError as exc:
        check(f"{name}: non-2xx raises with the raw text", "422" in str(exc) and "nope" in str(exc))


# --- sheet I/O through SCHEMA (no hand-typed A1 ranges) -------------------------------------
import src.sheets as _sh
_real_load, _real_write = cc.load_tab, cc.write_cells
_io = {"calls": []}
_saved = (_sh.verify_header, _sh.get_values, _sh.batch_update_values)
_sh.verify_header = lambda tab, cols: _io["calls"].append(("verify", tab, tuple(cols)))
_sh.get_values = lambda rng: (_io["calls"].append(("get", rng)), [["C1", "Ana"], ["C2", "Bo"]])[1]
_sh.batch_update_values = lambda data: _io["calls"].append(("write", [d["range"] for d in data]))
try:
    _tab = cc.load_tab()
    cc.write_cells(_tab, 5, {"touch_status": "Invited", "chat_id": "X"})
finally:
    _sh.verify_header, _sh.get_values, _sh.batch_update_values = _saved
check("io: load_tab verifies the header against SCHEMA, then reads SCHEMA.all()",
      _io["calls"][:2] == [("verify", cc.TAB, tuple(cc.COLUMNS)), ("get", "'Campaign_Accreditation'!A2:O")], str(_io["calls"][:2]))
check("io: rows carry their sheet row and named fields",
      [(r["_sheet_row"], r["contact_id"], r["first_name"], r["chat_id"]) for r in _tab.rows] == [(2, "C1", "Ana", ""), (3, "C2", "Bo", "")])
check("io: write_cells re-verifies the header before writing",
      _io["calls"][2] == ("verify", cc.TAB, tuple(cc.COLUMNS)), str(_io["calls"][2:]))
check("io: cells resolve by column name (touch_status = G, chat_id = O)",
      _io["calls"][3] == ("write", ["'Campaign_Accreditation'!G5", "'Campaign_Accreditation'!O5"]), str(_io["calls"][3:]))

# --- run() harness ---------------------------------------------------------------------------
class FakeTab(cc.Tab):
    pass


class FakeApi:
    def __init__(self, users=None, chats=None, messages=None, invite_error=None, fail_users=()):
        self.users, self.chats, self.messages = users or {}, chats or [], messages or {}
        self.invite_error, self.fail_users = invite_error, set(fail_users)
        self.invites, self.started, self.sent, self.chat_reads = [], [], [], 0

    def get_user(self, ident):
        if ident in self.fail_users:
            raise RuntimeError("Unipile returned 500")
        return dict(self.users.get(ident, {}))

    def send_invite(self, pid, note):
        if self.invite_error:
            raise RuntimeError(self.invite_error)
        self.invites.append((pid, note))

    def list_chats(self, after=None):
        self.chat_reads += 1
        return self.chats

    def list_chat_messages(self, chat_id):
        return self.messages.get(chat_id, [])

    def start_chat(self, pid, text):
        self.started.append((pid, text))
        return {"chat_id": f"NEW-{pid}"}

    def send_chat_message(self, chat_id, text):
        self.sent.append((chat_id, text))


def harness(rows, api, *, pipeline_today=0, pipeline_invited=(), denied_urls=()):
    state = {"writes": {}, "alerts": [], "client_made": 0}
    rows = [dict(x) for x in rows]
    for i, x in enumerate(rows):
        x.setdefault("_sheet_row", i + 2)
    tab = FakeTab(cc.COLUMNS, rows)
    cc.load_tab = lambda: tab

    def write(t, sheet_row, values):
        state["writes"].setdefault(sheet_row, {}).update(values)
    cc.write_cells = write

    def make():
        state["client_made"] += 1
        return api
    cc.client = make
    conn._pipeline_state = lambda today: (pipeline_today, set(pipeline_invited))

    class Deny:
        def row_denied(self, row):
            return row["Author_LI_URL"] in denied_urls
    import src.denylist as dl
    import src.run_log as rl
    dl.load = lambda: Deny()
    rl.alert = lambda subj, body: state["alerts"].append(subj)
    return state


def contact(n, **kw):
    return {"contact_id": f"C{n}", "first_name": f"Name{n}", "last_name": "L", "touch_status": "Not Started",
            "linkedin_url": f"https://www.linkedin.com/in/p{n}", **kw}


users = {f"p{n}": {"provider_id": f"P{n}", "is_relationship": False} for n in range(1, 30)}
nosleep = lambda s: None

# connect: budget with pipeline at 15 -> 3 sends
api = FakeApi(users=users)
st = harness([contact(n) for n in range(1, 13)], api, pipeline_today=15)
s = conn.run(LIVE, dry_run=False, clock=lambda: NOW, sleep=nosleep)
check("connect: pipeline 15 today -> exactly 3 invites", s["sent"] == 3 and len(api.invites) == 3, str(s))
check("connect: invites go in sheet order with Derek's note",
      [p for p, _ in api.invites] == ["P1", "P2", "P3"] and api.invites[0][1] == cc.render(cc.TOUCH1, {"first_name": "Name1"}))
check("connect: sent rows marked Invited with invited_at and provider_id",
      st["writes"][2]["touch_status"] == "Invited" and st["writes"][2]["provider_id"] == "P1"
      and st["writes"][2]["invited_at"].startswith("2026-10-05T10:00:00"), str(st["writes"].get(2)))
check("connect: row 5 (4th contact) untouched", 5 not in st["writes"])

# connect: skips do not consume budget
users_skip = dict(users, p1={"provider_id": "P1", "is_relationship": True},
                  p2={"provider_id": "P2", "is_relationship": False, "invitation": {"status": "PENDING"}})
api = FakeApi(users=users_skip)
st = harness([contact(1), contact(2), contact(3), contact(4), contact(5, first_name=""), contact(6), contact(7)], api,
             pipeline_today=16, pipeline_invited={"P3"}, denied_urls={"https://www.linkedin.com/in/p4"})
s = conn.run(LIVE, dry_run=False, clock=lambda: NOW, sleep=nosleep)
check("connect: connected / pending / pipeline-invited / denylisted / no-name rows skipped with terminal status",
      [st["writes"][i]["touch_status"] for i in (2, 3, 4, 5, 6)]
      == [cc.SKIP_ALREADY_CONNECTED, cc.SKIP_INVITE_PENDING, cc.SKIP_PIPELINE_INVITED, cc.SKIP_DENYLIST,
          conn.SKIP_NO_FIRST_NAME], str(st["writes"]))
check("connect: skipped rows used no budget (2 of 2 still sent)", [p for p, _ in api.invites] == ["P6", "P7"], str(api.invites))

# connect: today's campaign invites count; combined cap holds
api = FakeApi(users=users)
st = harness([contact(1, touch_status="Invited", invited_at=NOW.isoformat())] * 1 + [contact(n) for n in range(2, 12)], api,
             pipeline_today=8)
s = conn.run(LIVE, dry_run=False, clock=lambda: NOW, sleep=nosleep)
check("connect: 1 campaign + 8 pipeline already today -> 9 more (total 18)", s["sent"] == 9, str(s))

# connect: already-invited 422 is terminal, not an error
api = FakeApi(users=users, invite_error="Unipile returned 422: cannot_resend_yet")
st = harness([contact(1)], api)
s = conn.run(LIVE, dry_run=False, clock=lambda: NOW, sleep=nosleep)
check("connect: 422 already-invited -> terminal skip, no alert",
      st["writes"][2]["touch_status"] == cc.SKIP_ALREADY_INVITED and not st["alerts"] and not s["errors"], str(s))

# connect: other error -> alert, row left Not Started, loop continues
api = FakeApi(users=users, fail_users={"p1"})
st = harness([contact(1), contact(2)], api)
s = conn.run(LIVE, dry_run=False, clock=lambda: NOW, sleep=nosleep)
check("connect: profile-read error is alerted, row 2 untouched, next contact still invited",
      2 not in st["writes"] and st["alerts"] and [p for p, _ in api.invites] == ["P2"], str(s))

# connect: gates
api = FakeApi(users=users)
st = harness([contact(1)], api)
s = conn.run(OFF, dry_run=False, clock=lambda: NOW, sleep=nosleep)
check("connect: live mode with campaign_accred_live off -> refused, no client, no writes",
      s.get("refused") and st["client_made"] == 0 and not st["writes"] and not api.invites, str(s))
st = harness([contact(1)], api)
s = conn.run(LIVE, dry_run=True, clock=lambda: NOW, sleep=nosleep)
check("connect: dry-run with the flag on -> no client, no writes", st["client_made"] == 0 and not st["writes"])

# detect
inv_rows = [contact(1, touch_status="Invited", invited_at=days_ago(2), provider_id="P1"),
            contact(2, touch_status="Invited", invited_at=days_ago(2), provider_id="P2"),
            contact(3, touch_status="Invited", invited_at=days_ago(40), provider_id="P3"),
            contact(4, touch_status="Touch 2 Sent", connected_at=days_ago(5), touch2_sent_at=days_ago(2), provider_id="P4", chat_id="CH4"),
            contact(5, touch_status="Connected", connected_at=days_ago(1), provider_id="P5"),
            contact(6, touch_status="Replied", connected_at=days_ago(9), provider_id="P6")]
api = FakeApi(users={"P1": {"is_relationship": True, "connected_at": "2026-10-04T08:00:00Z"}, "P2": {"is_relationship": False}},
              chats=[{"id": "CH5", "attendee_provider_id": "P5"}],
              messages={"CH4": [{"is_sender": 1, "timestamp": days_ago(2)}, {"is_sender": 0, "timestamp": days_ago(1)}],
                        "CH5": [{"is_sender": 1, "timestamp": days_ago(0.5)}]})
st = harness(inv_rows, api)
s = det.run(LIVE, dry_run=False, clock=lambda: NOW)
w = st["writes"]
check("detect: accepted invite -> Connected with the provider's connected_at",
      w[2] == {"touch_status": "Connected", "connected_at": "2026-10-04T08:00:00Z"}, str(w.get(2)))
check("detect: pending invite untouched", 3 not in w)
check("detect: 40-day invite -> Invite expired", w[4] == {"touch_status": cc.INVITE_EXPIRED}, str(w.get(4)))
check("detect: reply after Touch 2 -> Replied with last_reply_at",
      w[5]["touch_status"] == "Replied" and w[5]["last_reply_at"] == cc.stamp(cc.parse_ts(days_ago(1))), str(w.get(5)))
check("detect: chat found via the chat list is recorded, no reply yet", w[6] == {"chat_id": "CH5"}, str(w.get(6)))
check("detect: Replied rows are not re-read", 7 not in w)
check("detect: newly Connected row is watched for replies in the same run", s["watched_replies"] == 3, str(s))
st = harness(inv_rows, api)
det.run(LIVE, dry_run=True, clock=lambda: NOW)
check("detect: dry-run writes nothing", not st["writes"])

# follow-up
fu_rows = [contact(1, touch_status="Connected", connected_at=days_ago(4), provider_id="P1"),
           contact(2, touch_status="Connected", connected_at=days_ago(4), provider_id="P2", chat_id="CH2"),
           contact(3, touch_status="Touch 2 Sent", connected_at=days_ago(12), touch2_sent_at=days_ago(8), provider_id="P3", chat_id="CH3"),
           contact(4, touch_status="Touch 2 Sent", connected_at=days_ago(12), touch2_sent_at=days_ago(8), provider_id="P4", chat_id="CH4"),
           contact(5, touch_status="Connected", connected_at=days_ago(4), provider_id="P5", chat_id="CH5"),
           contact(6, touch_status="Connected", connected_at=days_ago(1), provider_id="P6")]
api = FakeApi(messages={"CH2": [], "CH3": [{"is_sender": 1, "timestamp": days_ago(8)}],
                        "CH4": [{"is_sender": 1, "timestamp": days_ago(8)}, {"is_sender": 0, "timestamp": days_ago(3)}],
                        "CH5": [{"timestamp": days_ago(2)}]})
st = harness(fu_rows, api)
s = fu.run(LIVE, dry_run=False, clock=lambda: NOW, sleep=nosleep)
w = st["writes"]
check("follow-up: Touch 2 with no chat yet -> start_chat, chat_id recorded",
      api.started == [("P1", cc.render(cc.TOUCH2, {"first_name": "Name1"}))] and w[2]["touch_status"] == "Touch 2 Sent"
      and w[2]["chat_id"] == "NEW-P1" and w[2]["touch2_sent_at"].startswith("2026-10-05"), str(w.get(2)))
check("follow-up: Touch 2 into an existing chat -> send_chat_message",
      ("CH2", cc.render(cc.TOUCH2, {"first_name": "Name2"})) in api.sent and w[3]["touch_status"] == "Touch 2 Sent")
check("follow-up: Touch 3 after 7 days with no reply",
      ("CH3", cc.render(cc.TOUCH3, {"first_name": "Name3"})) in api.sent and w[4]["touch_status"] == "Touch 3 Sent"
      and "touch3_sent_at" in w[4], str(w.get(4)))
check("follow-up: a reply to Touch 2 blocks Touch 3 and marks Replied",
      not any(c == "CH4" for c, _ in api.sent) and w[5]["touch_status"] == "Replied", str(w.get(5)))
check("follow-up: unreadable message shape blocks the send and alerts",
      not any(c == "CH5" for c, _ in api.sent) and 6 not in w and st["alerts"], str(s["errors"]))
check("follow-up: not yet due -> untouched", 7 not in w)
check("follow-up: counts", s["sent"] == {"touch2": 2, "touch3": 1} and s["replied"] == 1, str(s))
api = FakeApi()
st = harness(fu_rows, api)
s = fu.run(OFF, dry_run=False, clock=lambda: NOW, sleep=nosleep)
check("follow-up: flag off -> refused, nothing sent or written",
      s.get("refused") and st["client_made"] == 0 and not st["writes"] and not api.sent and not api.started)

# --- scheduling: Cloudflare Worker is the sole scheduler (2026-09-13) ----------------------
_wrangler = open("dispatcher/wrangler.toml", encoding="utf-8").read()
_workerjs = open("dispatcher/src/worker.js", encoding="utf-8").read()
for job, var, hour in (("detect", "CAMPAIGN_DETECT_WORKFLOW", 13), ("connect", "CAMPAIGN_CONNECT_WORKFLOW", 14),
                       ("followup", "CAMPAIGN_FOLLOWUP_WORKFLOW", 15)):
    wf = open(f".github/workflows/campaign-{job}.yml", encoding="utf-8").read()
    check(f"campaign-{job}.yml: no GitHub cron (Cloudflare is the sole scheduler)", "cron:" not in wf and "schedule:" not in wf)
    check(f"campaign-{job}.yml: workflow_dispatch defaults to live (the Worker sends no inputs)",
          "workflow_dispatch:" in wf and 'default: "live"' in wf
          and f"campaign-{job}${{{{ inputs.mode != 'dry-run' && '-live' || '' }}}}" in wf)
    check(f"wrangler.toml declares {var} = campaign-{job}.yml", f'{var}' in _wrangler and f'"campaign-{job}.yml"' in _wrangler)
    check(f"worker.js dispatches env.{var} on the hour-{hour} poster tick",
          f"if (env.{var} && h === {hour}) {{\n        ctx.waitUntil(dispatch(env, token, env.{var}));" in _workerjs)

print()
print(f"{'ALL PASS' if not _failures else f'FAILURES: {_failures}'}")
raise SystemExit(1 if _failures else 0)
