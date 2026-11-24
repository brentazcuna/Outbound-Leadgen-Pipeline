// Reads and guarded writes against the D1 grid store that src/d1_store.py
// keeps (docs/d1_migration_plan.md):
//
//   grid_tabs (tab TEXT PRIMARY KEY)
//   grid_rows (tab TEXT, r INTEGER, vals TEXT, PRIMARY KEY (tab, r))
//
// `vals` is a JSON array of strings, trailing "" trimmed; row 1 is the header.
// This page adds one table of its own, grid_audit: one row per change made
// here, written in the same transaction as the change.
//
// EDITS ARE COMPARE-AND-SET. The browser sends the value it was showing; the
// write lands only if the stored row is still byte-for-byte what was read
// (`... WHERE vals = <what we read>`), so an edit never silently overwrites a
// pipeline write made in between. The reverse is NOT guaranteed:
// d1_store.update_values is a plain read-modify-write, so a pipeline write
// racing a page edit on the same row can still drop the page's edit. The
// window is two HTTP round trips wide. Columns editable here are ones the
// pipeline does not write, which keeps that rare; it is a known gap, not a
// guarantee.

import { ENGAGEMENT_LOG, editRule, isRouted, valueProblem } from "./policy.js";

export const SCORED_POSTS_TAB = "Scored Posts";
export const ENGAGEMENT_LOG_TAB = ENGAGEMENT_LOG;
export const MAX_PAGE_ROWS = 500;
export const MAX_EXPORT_ROWS = 50000;

export class GridError extends Error {
  constructor(status, msg, extra = {}) {
    super(msg);
    this.status = status;
    this.extra = extra;
  }
}

const AUDIT_SQL =
  "CREATE TABLE IF NOT EXISTS grid_audit (" +
  "id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, email TEXT NOT NULL, " +
  "tab TEXT NOT NULL, r INTEGER, col TEXT NOT NULL, old TEXT, new TEXT, note TEXT NOT NULL DEFAULT '')";

// Same bytes Python's json.dumps(vals, ensure_ascii=False) writes, so a row
// this page rewrites looks like one d1_store wrote.
export function pyDumps(vals) {
  return "[" + vals.map((v) => JSON.stringify(String(v))).join(", ") + "]";
}

export function trimRow(vals) {
  const out = vals.slice();
  while (out.length && (out[out.length - 1] ?? "") === "") out.pop();
  return out;
}

// src/core.normalize_url, THE matching rule for two rows naming one post.
export function normalizeUrl(url) {
  if (!url) return "";
  return String(url).split("?", 1)[0].trim().toLowerCase().replace(/\/+$/, "");
}

// The same rule in SQL, over an expression yielding the URL text. (trim()
// strips spaces only, where Python's strip() strips all whitespace.)
function normSql(expr) {
  const u = `COALESCE(${expr}, '')`;
  return `lower(rtrim(trim(CASE WHEN instr(${u}, '?') > 0 THEN substr(${u}, 1, instr(${u}, '?') - 1) ELSE ${u} END), '/'))`;
}

export function isTrue(v) {
  return String(v ?? "").trim().toUpperCase() === "TRUE";
}

export function etDate(now) {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/New_York",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(now);
}

function parseVals(raw) {
  const v = JSON.parse(raw);
  return Array.isArray(v) ? v.map((x) => (x == null ? "" : String(x))) : [];
}

// Header name -> 0-based index. A missing or duplicated name throws: a write
// placed by an ambiguous header would land in the wrong column.
function columnIndex(header, name, tab) {
  const hits = [];
  header.forEach((h, i) => {
    if (String(h).trim() === name) hits.push(i);
  });
  if (hits.length === 0) throw new GridError(409, `${tab} has no '${name}' column in its header row`);
  if (hits.length > 1) throw new GridError(409, `${tab} has '${name}' twice in its header row`);
  return hits[0];
}

// ------------------------------------------------------------------ reads

export async function listTabs(db) {
  const { results } = await db
    .prepare(
      "SELECT t.tab AS tab, " +
        "(SELECT COUNT(*) FROM grid_rows g WHERE g.tab = t.tab AND g.r > 1) AS rows " +
        "FROM grid_tabs t ORDER BY t.tab",
    )
    .all();
  return results.map((x) => ({ tab: x.tab, rows: Number(x.rows) }));
}

async function requireTab(db, tab) {
  const hit = await db.prepare("SELECT 1 AS n FROM grid_tabs WHERE tab = ?1").bind(tab).first();
  if (!hit) throw new GridError(404, `no tab '${tab}' in D1`);
}

export async function readTab(db, tab, { offset = 0, limit = 100, q = "" } = {}) {
  await requireTab(db, tab);
  limit = Math.max(1, Math.min(MAX_PAGE_ROWS, Math.floor(Number(limit) || 100)));
  offset = Math.max(0, Math.floor(Number(offset) || 0));
  const needle = String(q || "").trim().toLowerCase();
  // Search matches the stored JSON text, case-insensitively for ASCII.
  // Characters JSON escapes (quotes, newlines) do not match as typed.
  const filter = needle ? " AND instr(lower(vals), ?2) > 0" : "";
  const binds = needle ? [tab, needle] : [tab];
  const n = binds.length;
  const [hdr, page, count] = await db.batch([
    db.prepare("SELECT vals FROM grid_rows WHERE tab = ?1 AND r = 1").bind(tab),
    db
      .prepare(
        `SELECT r, vals FROM grid_rows WHERE tab = ?1 AND r > 1${filter} ORDER BY r LIMIT ?${n + 1} OFFSET ?${n + 2}`,
      )
      .bind(...binds, limit, offset),
    db.prepare(`SELECT COUNT(*) AS n FROM grid_rows WHERE tab = ?1 AND r > 1${filter}`).bind(...binds),
  ]);
  const header = hdr.results.length ? parseVals(hdr.results[0].vals) : [];
  return {
    tab,
    header,
    rows: page.results.map((x) => ({ r: Number(x.r), vals: parseVals(x.vals) })),
    total: Number(count.results[0].n),
    offset,
    limit,
  };
}

export async function exportTab(db, tab) {
  await requireTab(db, tab);
  const { results } = await db
    .prepare("SELECT r, vals FROM grid_rows WHERE tab = ?1 ORDER BY r LIMIT ?2")
    .bind(tab, MAX_EXPORT_ROWS)
    .all();
  return results.map((x) => ({ r: Number(x.r), vals: parseVals(x.vals) }));
}

export async function recentAudit(db, limit = 50) {
  try {
    const { results } = await db
      .prepare("SELECT id, ts, email, tab, r, col, old, new, note FROM grid_audit ORDER BY id DESC LIMIT ?1")
      .bind(Math.max(1, Math.min(500, Number(limit) || 50)))
      .all();
    return results;
  } catch (e) {
    if (/no such table/i.test(String(e && e.message))) return [];
    throw e;
  }
}

// ------------------------------------------------------------------ writes

// One cell, compare-and-set, audited. `oldValue` is what the editor saw.
// `routed` is policy.routedTabs(env): edits land only on routed tabs, and a
// missing set refuses everything (see policy.js, routing).
export async function editCell(db, { tab, r, col, oldValue, newValue, email, routed, now = new Date() }) {
  const rule = editRule(tab, col);
  if (!rule) throw new GridError(403, `${tab} / ${col} is not editable on this page`);
  if (!isRouted(routed, tab)) {
    throw new GridError(
      409,
      `${tab} is a snapshot copy in D1: the pipeline still writes it in Google Sheets. Edit it in the sheet.`,
    );
  }
  if (typeof oldValue !== "string") throw new GridError(400, "old value missing");
  const problem = valueProblem(rule, newValue);
  if (problem) throw new GridError(400, problem);
  if (!Number.isInteger(r) || r < 2) throw new GridError(400, "row must be a data row (2 or more)");
  if (newValue === oldValue) return { ok: true, changed: false };

  const actioned = tab === SCORED_POSTS_TAB && col === "Actioned";
  if (actioned && isTrue(newValue) && !isRouted(routed, ENGAGEMENT_LOG_TAB)) {
    throw new GridError(
      409,
      "Actioned can be ticked here only once the Engagement Log is routed to D1; " +
        "until then tick it in the sheet, where the Apps Script logs it.",
    );
  }
  const reads = [
    db.prepare("SELECT 1 AS n FROM grid_tabs WHERE tab = ?1").bind(tab),
    db.prepare("SELECT vals FROM grid_rows WHERE tab = ?1 AND r = 1").bind(tab),
    db.prepare("SELECT vals FROM grid_rows WHERE tab = ?1 AND r = ?2").bind(tab, r),
  ];
  if (actioned) {
    reads.push(db.prepare("SELECT 1 AS n FROM grid_tabs WHERE tab = ?1").bind(ENGAGEMENT_LOG_TAB));
    reads.push(db.prepare("SELECT vals FROM grid_rows WHERE tab = ?1 AND r = 1").bind(ENGAGEMENT_LOG_TAB));
  }
  const got = await db.batch(reads);
  if (!got[0].results.length) throw new GridError(404, `no tab '${tab}' in D1`);
  if (!got[1].results.length) throw new GridError(409, `${tab} has no header row`);
  if (!got[2].results.length) throw new GridError(409, `row ${r} of ${tab} is empty`);
  const header = parseVals(got[1].results[0].vals);
  const idx = columnIndex(header, col, tab);
  const oldRaw = got[2].results[0].vals;
  const row = parseVals(oldRaw);
  const current = row[idx] ?? "";
  if (current !== oldValue) {
    throw new GridError(409, "the cell changed since the page loaded it", { current });
  }

  const next = row.slice();
  while (next.length <= idx) next.push("");
  next[idx] = newValue;
  const trimmed = trimRow(next);
  if (!trimmed.length) throw new GridError(400, "that edit would empty the whole row");
  const newRaw = pyDumps(trimmed);
  const ts = now.toISOString();

  await db.prepare(AUDIT_SQL).run();
  // One transaction, chained on changes(): each statement runs only if the
  // one before it wrote exactly one row. So the audit row exists only if this
  // edit's own compare-and-set landed (not merely "the row now holds these
  // bytes", which a concurrent identical write would also satisfy), and the
  // append only if that audit row was written.
  const stmts = [
    db.prepare("UPDATE grid_rows SET vals = ?1 WHERE tab = ?2 AND r = ?3 AND vals = ?4").bind(newRaw, tab, r, oldRaw),
    db
      .prepare(
        "INSERT INTO grid_audit (ts, email, tab, r, col, old, new, note) " +
          "SELECT ?1, ?2, ?3, ?4, ?5, ?6, ?7, '' WHERE changes() = 1",
      )
      .bind(ts, email, tab, r, col, current, newValue),
  ];

  let append = null;
  if (actioned && isTrue(newValue) && !isTrue(current)) {
    append = actionedAppend(db, {
      sp: { header, row, r },
      elog: { exists: got[3].results.length > 0, header: got[4].results.length ? parseVals(got[4].results[0].vals) : null },
      email,
      now,
    });
    stmts.push(append.insert, append.audit, append.readBack);
  }

  const res = await db.batch(stmts);
  if (Number(res[0].meta.changes) !== 1) {
    throw new GridError(409, "the row changed while saving; nothing was written", {});
  }
  const out = { ok: true, changed: true };
  if (append) {
    const appended = Number(res[2].meta.changes) === 1;
    const back = res[res.length - 1].results[0] || null;
    out.engagement = {
      appended,
      r: back ? Number(back.r) : null,
      leadId: back ? back.lead : null,
      note: appended
        ? "Engagement Log row appended"
        : "Engagement Log already has a row for this post; nothing appended",
    };
  }
  return out;
}

// ------------------------------------------- Actioned -> Engagement Log
//
// STANDS IN FOR the sheet's Apps Script onEdit trigger, which appends an
// Engagement Log row when a human flips Scored Posts `Actioned` in the Sheets
// UI. That script's source could not be read (2026-11-24: the sheet answers
// 403 to Brent's Google account), so this is MODELLED ON the pipeline's own
// documented equivalent, poster._append_engagement_log, not copied from the
// script. What it knowingly differs on:
//   - Comment_Final stays blank: this page does not know what text a human
//     posted. The poster fills it because it posted the text itself.
//   - Current_Status is "Commented (manual)" (the poster writes "Commented
//     (auto)"); Posted_By is the editor's Access email, not an account name.
//   - Initial_Engagement_Date is today's ET date.
//
// Guards (all inside the same transaction as the Actioned write):
//   - the append happens only if the Actioned compare-and-set landed
//     (chained through changes(); see editCell);
//   - it is skipped if the Engagement Log already has a row whose Post_URL
//     normalises to this post's (the poster also appends one when it posts:
//     that is the double-append the triage skill warns about);
//   - Lead_ID continues the L-#### sequence, computed in SQL at insert time.
// Flipping Actioned when the Engagement Log is not in D1 is refused outright:
// the trigger lives in Sheets and would never see this write.
function actionedAppend(db, { sp, elog, email, now }) {
  if (!elog.exists || !elog.header) {
    throw new GridError(
      409,
      "Actioned can be flipped here only once the Engagement Log is also in D1; " +
        "until then flip it in the sheet, where the Apps Script logs it.",
    );
  }
  const spUrl = sp.row[columnIndex(sp.header, "Post_URL", SCORED_POSTS_TAB)] ?? "";
  const key = normalizeUrl(spUrl);
  if (!key) throw new GridError(409, "this Scored Posts row has no Post_URL to log");
  const spGet = (name) => {
    const i = sp.header.findIndex((h) => String(h).trim() === name);
    return i >= 0 ? sp.row[i] ?? "" : "";
  };

  const leadIdx = columnIndex(elog.header, "Lead_ID", ENGAGEMENT_LOG_TAB);
  const urlIdx = columnIndex(elog.header, "Post_URL", ENGAGEMENT_LOG_TAB);
  const values = {
    Author_Name: spGet("Author_Name"),
    Author_LI_URL: spGet("Author_LI_URL"),
    Post_URL: spUrl,
    Initial_Engagement_Date: etDate(now),
    Current_Status: "Commented (manual)",
    Posted_By: email,
    Discovery_Source: spGet("Discovery_Source"),
  };
  const out = [];
  for (const [name, v] of Object.entries(values)) {
    const hits = elog.header.map((h, i) => (String(h).trim() === name ? i : -1)).filter((i) => i >= 0);
    if (hits.length > 1) throw new GridError(409, `Engagement Log has '${name}' twice in its header row`);
    if (hits.length === 1) {
      while (out.length <= hits[0]) out.push("");
      out[hits[0]] = v;
    }
  }
  while (out.length <= leadIdx) out.push("");
  out[leadIdx] = "L-?"; // replaced in SQL with the next L-#### at insert time
  const rowJson = JSON.stringify(trimRow(out));

  const lead = `json_extract(vals, '$[${leadIdx}]')`;
  const url = `json_extract(vals, '$[${urlIdx}]')`;
  const nextLead =
    `(SELECT printf('L-%04d', COALESCE(MAX(CAST(substr(trim(${lead}), 3) AS INTEGER)), 0) + 1) ` +
    `FROM grid_rows WHERE tab = ?1 AND r > 1 AND upper(trim(${lead})) LIKE 'L-%')`;
  const ts = now.toISOString();
  return {
    // changes() here is the Scored Posts audit insert's, which runs just
    // before and is itself 1 only if the Actioned UPDATE landed.
    insert: db
      .prepare(
        "INSERT INTO grid_rows (tab, r, vals) " +
          `SELECT ?1, (SELECT COALESCE(MAX(r), 0) + 1 FROM grid_rows WHERE tab = ?1), json_replace(?2, '$[${leadIdx}]', ${nextLead}) ` +
          "WHERE changes() = 1 " +
          "AND EXISTS (SELECT 1 FROM grid_tabs WHERE tab = ?1) " +
          `AND NOT EXISTS (SELECT 1 FROM grid_rows WHERE tab = ?1 AND r > 1 AND ${normSql(url)} = ?3)`,
      )
      .bind(ENGAGEMENT_LOG_TAB, rowJson, key),
    // changes() here is the append's.
    audit: db
      .prepare(
        "INSERT INTO grid_audit (ts, email, tab, r, col, old, new, note) " +
          "SELECT ?1, ?2, ?3, (SELECT MAX(r) FROM grid_rows WHERE tab = ?3), 'Lead_ID', '', " +
          `(SELECT ${lead} FROM grid_rows WHERE tab = ?3 ORDER BY r DESC LIMIT 1), ?4 ` +
          "WHERE changes() = 1",
      )
      .bind(ts, email, ENGAGEMENT_LOG_TAB, `appended for Scored Posts row ${sp.r} (Actioned)`),
    readBack: db
      .prepare(
        `SELECT r, ${lead} AS lead FROM grid_rows WHERE tab = ?1 AND r > 1 AND ${normSql(url)} = ?2 ORDER BY r DESC LIMIT 1`,
      )
      .bind(ENGAGEMENT_LOG_TAB, key),
  };
}
