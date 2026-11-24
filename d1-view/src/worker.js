// huddleup-d1-view: a small authenticated page over the D1 grid store.
//
// Deliberately a separate Worker from dispatcher/: the dispatcher drives the
// pipeline's schedule, and a bug in a UI must not be able to stop that.
//
// Routes (all behind identify(); nothing is served unauthenticated):
//   GET  /               the page          GET /app.js, /app.css
//   GET  /api/me         { email, canEdit }
//   GET  /api/tabs       tabs in D1 with data-row counts, and which are routed
//   GET  /api/tab        ?tab=&offset=&limit=&q=  one page of rows
//
// Only tabs in D1_TABS (routed: the pipeline writes them in D1) are editable.
// Every other tab in D1 is a snapshot and is served read-only (policy.js).
//   GET  /api/tab.csv    ?tab=  the whole tab as CSV
//   GET  /api/audit      ?limit=  recent edits made here
//   POST /api/cell       { tab, r, col, old, new }  one compare-and-set edit

import { AuthError, identify } from "./auth.js";
import { GridError, editCell, exportTab, listTabs, readTab, recentAudit } from "./grid.js";
import { CSS, HTML, JS } from "./page.js";
import { editableFor, isRouted, routedTabs } from "./policy.js";

const SECURITY_HEADERS = {
  "content-security-policy":
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; " +
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
  "x-content-type-options": "nosniff",
  "referrer-policy": "no-referrer",
  "x-frame-options": "DENY",
  "cache-control": "no-store",
};

function respond(body, status, type, extra = {}) {
  return new Response(body, { status, headers: { "content-type": type, ...SECURITY_HEADERS, ...extra } });
}

function json(obj, status = 200) {
  return respond(JSON.stringify(obj), status, "application/json; charset=utf-8");
}

// Spreadsheet apps evaluate a leading = + - @ as a formula; the export
// prefixes those with an apostrophe so opening the CSV runs nothing.
export function csvCell(v) {
  let s = String(v ?? "");
  if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
  return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export function toCsv(rows) {
  return rows.map((row) => row.vals.map(csvCell).join(",")).join("\r\n") + "\r\n";
}

function tabParam(url) {
  const tab = url.searchParams.get("tab") || "";
  if (!tab) throw new GridError(400, "tab is required");
  return tab;
}

async function route(request, env, who) {
  const url = new URL(request.url);
  const path = url.pathname;
  const db = env.DB;
  const routed = routedTabs(env);

  if (request.method === "GET" || request.method === "HEAD") {
    switch (path) {
      case "/":
        return respond(HTML, 200, "text/html; charset=utf-8");
      case "/app.js":
        return respond(JS, 200, "text/javascript; charset=utf-8");
      case "/app.css":
        return respond(CSS, 200, "text/css; charset=utf-8");
      case "/api/me":
        return json(who);
      case "/api/tabs":
        return json({ tabs: (await listTabs(db)).map((t) => ({ ...t, routed: isRouted(routed, t.tab) })) });
      case "/api/tab": {
        const tab = tabParam(url);
        const page = await readTab(db, tab, {
          offset: url.searchParams.get("offset"),
          limit: url.searchParams.get("limit"),
          q: url.searchParams.get("q"),
        });
        return json({ ...page, routed: isRouted(routed, tab), editable: editableFor(tab, routed) });
      }
      case "/api/tab.csv": {
        const tab = tabParam(url);
        const rows = await exportTab(db, tab);
        const name = tab.replace(/[^A-Za-z0-9_-]+/g, "_") || "tab";
        return respond(toCsv(rows), 200, "text/csv; charset=utf-8", {
          "content-disposition": `attachment; filename="${name}.csv"`,
        });
      }
      case "/api/audit":
        return json({ rows: await recentAudit(db, url.searchParams.get("limit")) });
      default:
        return json({ error: "not found" }, 404);
    }
  }

  if (request.method === "POST" && path === "/api/cell") {
    // Same-origin JSON only. A cross-site form cannot send this content type
    // without a preflight, and the Origin check refuses what slips past.
    const ctype = (request.headers.get("content-type") || "").split(";")[0].trim().toLowerCase();
    if (ctype !== "application/json") return json({ error: "content-type must be application/json" }, 415);
    if (request.headers.get("origin") !== url.origin) return json({ error: "cross-origin write refused" }, 403);
    if (!who.canEdit) return json({ error: `${who.email} is not on the editors list; this page is read-only for you` }, 403);
    let body;
    try {
      body = await request.json();
    } catch {
      return json({ error: "body is not JSON" }, 400);
    }
    if (!body || typeof body !== "object") return json({ error: "body must be an object" }, 400);
    const result = await editCell(db, {
      tab: String(body.tab ?? ""),
      r: body.r,
      col: String(body.col ?? ""),
      oldValue: body.old,
      newValue: body.new,
      email: who.email,
      routed,
    });
    return json(result);
  }

  return json({ error: "method not allowed" }, 405);
}

export async function handle(request, env, deps = {}) {
  try {
    const who = await identify(request, env, deps);
    return await route(request, env, who);
  } catch (e) {
    if (e instanceof AuthError) return json({ error: e.message }, e.status);
    if (e instanceof GridError) return json({ error: e.message, ...e.extra }, e.status);
    console.error("d1-view error", e && e.stack ? e.stack : e);
    return json({ error: "internal error" }, 500);
  }
}

export default {
  fetch(request, env, ctx) {
    return handle(request, env);
  },
};
