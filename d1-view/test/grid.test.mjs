import { test } from "node:test";
import assert from "node:assert/strict";
import { editCell, etDate, exportTab, listTabs, normalizeUrl, pyDumps, readTab, recentAudit, trimRow } from "../src/grid.js";
import { editRule, editableFor, routedTabs, valueProblem } from "../src/policy.js";
import { auditRows, makeD1, rowOf, seed } from "./helpers.mjs";

const SP_HEADER = ["Post_URL", "Author_Name", "Author_LI_URL", "Score", "Discovery_Source", "Comment_Status", "Actioned"];
const EL_HEADER = ["Lead_ID", "Author_Name", "Author_LI_URL", "Post_URL", "Initial_Engagement_Date", "Comment_Final",
  "Current_Status", "Posted_By", "Notes", "Discovery_Source"];
const NOW = new Date("2026-11-25T03:30:00Z"); // 22:30 ET on 11-24
const EMAIL = "editor@example.com";
const ROUTED = new Set(["Scored Posts", "Engagement Log", "Comment_Review_Queue"]);

function fixture({ elog = true, elogRows = [] } = {}) {
  const db = makeD1();
  seed(db, "Scored Posts", [
    SP_HEADER,
    ["https://www.linkedin.com/posts/a-1", "Ann", "https://li/ann", "8", "search", "Queued", "FALSE"],
    ["https://www.linkedin.com/posts/b-2", "Bob", "https://li/bob", "7", "feed"],
  ]);
  if (elog) {
    seed(db, "Engagement Log", [
      EL_HEADER,
      ["L-0001", "Old", "", "https://x/1"],
      ["L-0003", "Old", "", "https://x/3"],
      ["L-abc", "Junk"],
      ...elogRows,
    ]);
  }
  return db;
}
const edit = (db, over) =>
  editCell(db, { tab: "Scored Posts", r: 2, col: "Comment_Status", oldValue: "Queued", newValue: "Not_Queued", email: EMAIL, now: NOW, routed: ROUTED, ...over });
const parsed = (db, tab, r) => JSON.parse(rowOf(db, tab, r));
const count = (db, tab) => db.raw.prepare("SELECT COUNT(*) AS n FROM grid_rows WHERE tab = ?").get(tab).n;

test("pyDumps writes the bytes Python's json.dumps(ensure_ascii=False) writes", () => {
  assert.equal(pyDumps(["a", "", "b"]), '["a", "", "b"]');
  assert.equal(
    pyDumps(['he said "hi"\n', "back\\slash", "tab\t", "café ✓"]),
    '["he said \\"hi\\"\\n", "back\\\\slash", "tab\\t", "café ✓"]',
  );
  assert.equal(pyDumps([]), "[]");
});

test("trimRow drops trailing blanks only", () => {
  assert.deepEqual(trimRow(["a", "", "b", "", ""]), ["a", "", "b"]);
  assert.deepEqual(trimRow(["", ""]), []);
});

test("normalizeUrl matches core.normalize_url", () => {
  assert.equal(normalizeUrl(" HTTPS://LinkedIn.com/Posts/X/?utm=1 "), "https://linkedin.com/posts/x");
  assert.equal(normalizeUrl("https://a/b//"), "https://a/b");
  assert.equal(normalizeUrl(""), "");
  assert.equal(normalizeUrl(null), "");
});

test("etDate is the America/New_York calendar day", () => {
  assert.equal(etDate(NOW), "2026-11-24");
  assert.equal(etDate(new Date("2026-07-01T05:00:00Z")), "2026-07-01");
});

test("policy: pipeline-owned and unlisted columns are not editable", () => {
  assert.equal(editRule("Comment_Review_Queue", "Posted_Status"), null);
  assert.equal(editRule("Comment_Review_Queue", "Posted_Comment_ID"), null);
  assert.equal(editRule("Config", "daily_post_cap"), null);
  assert.equal(editRule("Scored Posts", "Score"), null);
  assert.equal(editRule("Scored Posts", "toString"), null);
  assert.equal(editRule("constructor", "x"), null);
  assert.ok(editRule("Engagement Log", "Derek_Feedback"));
  assert.ok(editRule("Comment_Review_Queue", "Human_Review_Notes"));
});

test("policy: value checks", () => {
  const actioned = editRule("Scored Posts", "Actioned");
  assert.equal(valueProblem(actioned, "TRUE"), "");
  assert.match(valueProblem(actioned, "yes"), /allowed values/);
  assert.match(valueProblem(editRule("Scored Posts", "Comment_Status"), "Approved"), /allowed values/);
  assert.match(valueProblem({}, "=IMPORTXML(1)"), /may not start with '='/);
  assert.match(valueProblem({}, "x".repeat(50001)), /longer than/);
  assert.equal(valueProblem({}, "x".repeat(50000)), "");
  assert.match(valueProblem({}, 5), /string/);
});

test("listTabs counts data rows only", async () => {
  const db = fixture();
  assert.deepEqual(await listTabs(db), [{ tab: "Engagement Log", rows: 3 }, { tab: "Scored Posts", rows: 2 }]);
});

test("readTab pages, searches case-insensitively, and 404s an unknown tab", async () => {
  const db = fixture();
  const all = await readTab(db, "Scored Posts", {});
  assert.deepEqual(all.header, SP_HEADER);
  assert.equal(all.total, 2);
  assert.deepEqual(all.rows.map((x) => x.r), [2, 3]);
  const p2 = await readTab(db, "Scored Posts", { offset: 1, limit: 1 });
  assert.deepEqual(p2.rows.map((x) => x.r), [3]);
  assert.equal(p2.total, 2);
  const hit = await readTab(db, "Scored Posts", { q: "BOB" });
  assert.deepEqual(hit.rows.map((x) => x.r), [3]);
  assert.equal(hit.total, 1);
  assert.equal((await readTab(db, "Scored Posts", { limit: 99999 })).limit, 500);
  await assert.rejects(readTab(db, "Nope", {}), (e) => e.status === 404);
  assert.equal((await exportTab(db, "Scored Posts")).length, 3);
});

test("edit lands as Python-format bytes, with one audit row", async () => {
  const db = fixture();
  assert.deepEqual(await edit(db), { ok: true, changed: true });
  assert.equal(
    rowOf(db, "Scored Posts", 2),
    '["https://www.linkedin.com/posts/a-1", "Ann", "https://li/ann", "8", "search", "Not_Queued", "FALSE"]',
  );
  const a = auditRows(db);
  assert.equal(a.length, 1);
  assert.deepEqual(
    [a[0].email, a[0].tab, a[0].r, a[0].col, a[0].old, a[0].new, a[0].ts],
    [EMAIL, "Scored Posts", 2, "Comment_Status", "Queued", "Not_Queued", NOW.toISOString()],
  );
  assert.equal((await recentAudit(db, 10)).length, 1);
  assert.deepEqual(await recentAudit(makeD1(), 10), []);
});

test("blanking the last cell trims the row; editing past the row's end pads it", async () => {
  const db = fixture();
  await edit(db, { col: "Actioned", oldValue: "FALSE", newValue: "" });
  assert.equal(parsed(db, "Scored Posts", 2).length, 6);
  await edit(db, { r: 3, oldValue: "", newValue: "Not_Queued" });
  assert.deepEqual(parsed(db, "Scored Posts", 3), ["https://www.linkedin.com/posts/b-2", "Bob", "https://li/bob", "7", "feed", "Not_Queued"]);
});

test("stale old value: 409 with the current value, nothing written", async () => {
  const db = fixture();
  const before = rowOf(db, "Scored Posts", 2);
  await assert.rejects(edit(db, { oldValue: "Rejected" }), (e) => e.status === 409 && e.extra.current === "Queued");
  assert.equal(rowOf(db, "Scored Posts", 2), before);
  assert.equal(auditRows(db).length, 0);
});

test("a write between read and save loses the race cleanly: 409, no audit", async () => {
  const db = makeD1({
    beforeBatch: (n, raw) => {
      if (n === 1) raw.prepare("UPDATE grid_rows SET vals = ? WHERE tab = 'Scored Posts' AND r = 2").run('["changed"]');
    },
  });
  seed(db, "Scored Posts", [SP_HEADER, ["u", "Ann", "", "", "", "Queued"]]);
  await assert.rejects(edit(db), (e) => e.status === 409);
  assert.equal(rowOf(db, "Scored Posts", 2), '["changed"]');
  assert.equal(auditRows(db).length, 0);
});

test("a concurrent write of the very same bytes still leaves no audit row", async () => {
  const same = '["u", "Ann", "", "", "", "Not_Queued"]';
  const db = makeD1({
    beforeBatch: (n, raw) => {
      if (n === 1) raw.prepare("UPDATE grid_rows SET vals = ? WHERE tab = 'Scored Posts' AND r = 2").run(same);
    },
  });
  seed(db, "Scored Posts", [SP_HEADER, ["u", "Ann", "", "", "", "Queued"]]);
  await assert.rejects(edit(db), (e) => e.status === 409);
  assert.equal(rowOf(db, "Scored Posts", 2), same);
  assert.equal(auditRows(db).length, 0);
});

test("refusals: column, value, header row, bad inputs, missing row, unknown tab", async () => {
  const db = fixture();
  await assert.rejects(edit(db, { col: "Score", oldValue: "8", newValue: "9" }), (e) => e.status === 403);
  await assert.rejects(edit(db, { newValue: "Approved" }), (e) => e.status === 400);
  await assert.rejects(edit(db, { r: 1 }), (e) => e.status === 400);
  await assert.rejects(edit(db, { r: "2" }), (e) => e.status === 400);
  await assert.rejects(edit(db, { oldValue: undefined }), (e) => e.status === 400);
  await assert.rejects(edit(db, { r: 99 }), (e) => e.status === 409);
  await assert.rejects(
    edit(db, { tab: "Engagement Log", col: "Notes", oldValue: "", newValue: "=1+1" }),
    (e) => e.status === 400,
  );
  await assert.rejects(edit(makeD1()), (e) => e.status === 404);
  assert.equal(auditRows(db).length, 0);
});

test("a duplicated header name refuses the edit", async () => {
  const db = makeD1();
  seed(db, "Scored Posts", [["Comment_Status", "Comment_Status "], ["Queued", "x"]]);
  await assert.rejects(edit(db), (e) => e.status === 409 && /twice/.test(e.message));
});

test("an unchanged value is a no-op with no audit row", async () => {
  const db = fixture();
  await edit(db);
  assert.deepEqual(await edit(db, { oldValue: "Not_Queued", newValue: "Not_Queued" }), { ok: true, changed: false });
  assert.equal(auditRows(db).length, 1);
});

// ------------------------------------------------ Actioned -> Engagement Log

const flip = (db, over) => edit(db, { col: "Actioned", oldValue: "FALSE", newValue: "TRUE", ...over });

test("Actioned TRUE appends an Engagement Log row by header name, with the next Lead_ID", async () => {
  const db = fixture();
  const res = await flip(db);
  assert.equal(res.engagement.appended, true);
  assert.equal(res.engagement.leadId, "L-0004");
  assert.equal(res.engagement.r, 5);
  const row = parsed(db, "Engagement Log", 5);
  const by = Object.fromEntries(EL_HEADER.map((h, i) => [h, row[i] ?? ""]));
  assert.deepEqual(by, {
    Lead_ID: "L-0004",
    Author_Name: "Ann",
    Author_LI_URL: "https://li/ann",
    Post_URL: "https://www.linkedin.com/posts/a-1",
    Initial_Engagement_Date: "2026-11-24",
    Comment_Final: "",
    Current_Status: "Commented (manual)",
    Posted_By: EMAIL,
    Notes: "",
    Discovery_Source: "search",
  });
  assert.equal(parsed(db, "Scored Posts", 2)[6], "TRUE");
  const a = auditRows(db).map((x) => [x.tab, x.r, x.col, x.new]);
  assert.deepEqual(a, [["Scored Posts", 2, "Actioned", "TRUE"], ["Engagement Log", 5, "Lead_ID", "L-0004"]]);
});

test("Lead_ID starts at L-0001 on an empty log", async () => {
  const db = makeD1();
  seed(db, "Scored Posts", [SP_HEADER, ["https://p/1", "Ann", "", "", "", "", "FALSE"]]);
  seed(db, "Engagement Log", [EL_HEADER]);
  const res = await flip(db);
  assert.equal(res.engagement.leadId, "L-0001");
  assert.equal(res.engagement.r, 2);
});

test("Engagement Log header in another order: values follow the names", async () => {
  const db = makeD1();
  seed(db, "Scored Posts", [SP_HEADER, ["https://p/1", "Ann", "https://li/ann", "", "src", "", "FALSE"]]);
  seed(db, "Engagement Log", [["Current_Status", "Post_URL", "Extra", "Lead_ID"], ["", "https://other", "", "L-0009"]]);
  await flip(db);
  assert.deepEqual(parsed(db, "Engagement Log", 3), ["Commented (manual)", "https://p/1", "", "L-0010"]);
});

test("no append when the log already has the post (normalised URL match)", async () => {
  const db = fixture({ elogRows: [["L-0007", "Ann", "", " HTTPS://www.LinkedIn.com/posts/a-1/?utm_source=x"]] });
  const res = await flip(db);
  assert.equal(res.engagement.appended, false);
  assert.equal(res.engagement.leadId, "L-0007");
  assert.equal(res.engagement.r, 5);
  assert.equal(parsed(db, "Scored Posts", 2)[6], "TRUE");
  assert.equal(rowOf(db, "Engagement Log", 6), null);
  assert.equal(auditRows(db).length, 1);
});

test("no append for TRUE -> FALSE, or when the cell was already true in another case", async () => {
  const db = fixture();
  await flip(db);
  const n = count(db, "Engagement Log");
  const off = await flip(db, { oldValue: "TRUE", newValue: "FALSE" });
  assert.equal(off.engagement, undefined);
  assert.equal(count(db, "Engagement Log"), n);

  const db2 = makeD1();
  seed(db2, "Scored Posts", [SP_HEADER, ["https://p/1", "", "", "", "", "", "true"]]);
  seed(db2, "Engagement Log", [EL_HEADER]);
  const res = await flip(db2, { oldValue: "true" });
  assert.equal(res.engagement, undefined);
  assert.equal(count(db2, "Engagement Log"), 1);
});

test("Actioned is refused while the Engagement Log is not in D1", async () => {
  const db = fixture({ elog: false });
  const before = rowOf(db, "Scored Posts", 2);
  await assert.rejects(flip(db), (e) => e.status === 409 && /Engagement Log is also in D1/.test(e.message));
  assert.equal(rowOf(db, "Scored Posts", 2), before);
  assert.equal(auditRows(db).length, 0);
});

test("Actioned is refused when the post has no URL or the log lacks Lead_ID", async () => {
  const db = makeD1();
  seed(db, "Scored Posts", [SP_HEADER, ["", "Ann", "", "", "", "", "FALSE"]]);
  seed(db, "Engagement Log", [EL_HEADER]);
  await assert.rejects(flip(db), (e) => e.status === 409 && /no Post_URL/.test(e.message));
  const db2 = makeD1();
  seed(db2, "Scored Posts", [SP_HEADER, ["https://p/1", "", "", "", "", "", "FALSE"]]);
  seed(db2, "Engagement Log", [["Post_URL"]]);
  await assert.rejects(flip(db2), (e) => e.status === 409 && /Lead_ID/.test(e.message));
  assert.equal(auditRows(db).length + auditRows(db2).length, 0);
});

test("Actioned race: if the Scored Posts write loses, nothing is appended or audited", async () => {
  // The concurrent writer stores the very bytes this edit would have written.
  const db = makeD1({
    beforeBatch: (n, raw) => {
      if (n === 1) {
        raw.prepare("UPDATE grid_rows SET vals = ? WHERE tab = 'Scored Posts' AND r = 2").run(
          '["https://p/1", "", "", "", "", "", "TRUE"]',
        );
      }
    },
  });
  seed(db, "Scored Posts", [SP_HEADER, ["https://p/1", "", "", "", "", "", "FALSE"]]);
  seed(db, "Engagement Log", [EL_HEADER]);
  await assert.rejects(flip(db), (e) => e.status === 409);
  assert.equal(count(db, "Engagement Log"), 1);
  assert.equal(auditRows(db).length, 0);
});

// ------------------------------------------------ routing (snapshot guard)

test("routedTabs parses D1_TABS like src/sheets._d1_tabs, and fails closed", () => {
  assert.deepEqual([...routedTabs({ D1_TABS: " Run_Log , ,Scored Posts,," })], ["Run_Log", "Scored Posts"]);
  assert.equal(routedTabs({ D1_TABS: "" }).size, 0);
  assert.equal(routedTabs({}).size, 0);
  assert.equal(routedTabs(undefined).size, 0);
});

test("editableFor: snapshot tabs offer nothing; Actioned needs the Engagement Log routed", () => {
  assert.deepEqual(editableFor("Scored Posts", new Set()), {});
  assert.deepEqual(editableFor("Scored Posts", undefined), {});
  assert.deepEqual(Object.keys(editableFor("Scored Posts", new Set(["Scored Posts"]))), ["Comment_Status"]);
  assert.deepEqual(Object.keys(editableFor("Scored Posts", ROUTED)).sort(), ["Actioned", "Comment_Status"]);
  assert.deepEqual(Object.keys(editableFor("Engagement Log", new Set(["Scored Posts"]))), []);
  assert.ok(editableFor("Engagement Log", ROUTED).Derek_Feedback);
});

test("an edit to a snapshot tab (in D1, not routed) is refused and writes nothing", async () => {
  for (const routed of [new Set(["Engagement Log"]), new Set(), undefined]) {
    const db = fixture();
    const before = rowOf(db, "Scored Posts", 2);
    await assert.rejects(edit(db, { routed }), (e) => e.status === 409 && /snapshot copy/.test(e.message));
    assert.equal(rowOf(db, "Scored Posts", 2), before);
    assert.equal(auditRows(db).length, 0);
  }
});

test("ticking Actioned is refused while the Engagement Log is only a snapshot", async () => {
  const db = fixture(); // the Engagement Log IS in D1, as a snapshot
  const before = rowOf(db, "Scored Posts", 2);
  const logRows = count(db, "Engagement Log");
  await assert.rejects(
    flip(db, { routed: new Set(["Scored Posts"]) }),
    (e) => e.status === 409 && /Engagement Log is routed/.test(e.message),
  );
  assert.equal(rowOf(db, "Scored Posts", 2), before);
  assert.equal(count(db, "Engagement Log"), logRows);
  assert.equal(auditRows(db).length, 0);
  // Other Scored Posts edits still land with only Scored Posts routed.
  assert.deepEqual(await edit(db, { routed: new Set(["Scored Posts"]) }), { ok: true, changed: true });
});
