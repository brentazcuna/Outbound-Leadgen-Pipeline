// The page itself: one HTML shell plus one script and one stylesheet, served
// from this Worker so the CSP can stay `default-src 'self'`. Every value from
// D1 reaches the DOM through textContent or a form control's value, never
// innerHTML: these cells hold scraped LinkedIn text.

export const HTML = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Pipeline Grid</title>
<link rel="stylesheet" href="/app.css">
<script src="/app.js" defer></script>
</head>
<body>
<header class="bar">
  <h1>Pipeline grid <span class="sub">D1</span></h1>
  <div class="who" id="who">…</div>
</header>
<nav class="controls">
  <label>Tab <select id="tab"></select></label>
  <form id="searchForm" class="search">
    <input id="q" type="search" placeholder="Search this tab" autocomplete="off">
    <button type="submit">Search</button>
  </form>
  <div class="pager">
    <button id="prev" type="button">‹ Prev</button>
    <span id="range"></span>
    <button id="next" type="button">Next ›</button>
  </div>
  <a id="csv" class="link" href="#">CSV</a>
  <button id="auditBtn" type="button" class="ghost">Recent edits</button>
</nav>
<p id="status" class="status" role="status"></p>
<p id="note" class="note"></p>
<main class="wrap"><table id="grid"><thead></thead><tbody></tbody></table></main>
<dialog id="cellDlg">
  <form method="dialog" class="dlg">
    <h2 id="dlgTitle"></h2>
    <p id="dlgHint" class="hint"></p>
    <textarea id="dlgText" rows="12"></textarea>
    <select id="dlgSelect"></select>
    <p id="dlgErr" class="err"></p>
    <div class="actions">
      <button value="cancel" type="submit" class="ghost">Close</button>
      <button id="dlgSave" type="button">Save</button>
    </div>
  </form>
</dialog>
<dialog id="auditDlg">
  <form method="dialog" class="dlg wide">
    <h2>Recent edits made on this page</h2>
    <div class="auditWrap"><table id="audit"><thead><tr>
      <th>When (UTC)</th><th>Who</th><th>Tab</th><th>Row</th><th>Column</th><th>Old</th><th>New</th><th>Note</th>
    </tr></thead><tbody></tbody></table></div>
    <div class="actions"><button value="close" type="submit">Close</button></div>
  </form>
</dialog>
</body>
</html>`;

export const CSS = `:root {
  --bg: #f7f7f5; --panel: #ffffff; --ink: #1d1d1b; --muted: #6b6b66;
  --line: #e2e1dc; --accent: #2c5fb3; --accent-ink: #ffffff;
  --edit: #eef4ff; --warn: #9a3412; --warn-bg: #fff4ec; --ok: #166534;
  --head: #efeee9;
  color-scheme: light;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #161615; --panel: #1f1f1d; --ink: #ecebe6; --muted: #a3a29b;
    --line: #34332f; --accent: #7aa5ef; --accent-ink: #10141c;
    --edit: #1d2638; --warn: #fdba74; --warn-bg: #2d1e12; --ok: #86efac;
    --head: #262623;
    color-scheme: dark;
  }
}
:root[data-theme="dark"] {
  --bg: #161615; --panel: #1f1f1d; --ink: #ecebe6; --muted: #a3a29b;
  --line: #34332f; --accent: #7aa5ef; --accent-ink: #10141c;
  --edit: #1d2638; --warn: #fdba74; --warn-bg: #2d1e12; --ok: #86efac;
  --head: #262623;
  color-scheme: dark;
}
* { box-sizing: border-box; }
html, body { margin: 0; }
body { background: var(--bg); color: var(--ink); font: 14px/1.4 system-ui, -apple-system, "Segoe UI", sans-serif; }
.bar { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; padding: 12px 16px; border-bottom: 1px solid var(--line); background: var(--panel); }
h1 { font-size: 17px; margin: 0; }
h1 .sub { color: var(--muted); font-weight: 400; font-size: 13px; }
.who { color: var(--muted); font-size: 13px; overflow-wrap: anywhere; text-align: right; }
.controls { display: flex; flex-wrap: wrap; gap: 8px 14px; align-items: center; padding: 10px 16px; }
.search { display: flex; gap: 6px; flex: 1 1 220px; }
.search input { flex: 1; min-width: 0; }
input, select, textarea, button { font: inherit; color: var(--ink); background: var(--panel); border: 1px solid var(--line); border-radius: 6px; padding: 5px 8px; }
button { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); cursor: pointer; }
button.ghost { background: transparent; color: var(--accent); }
button:disabled { opacity: .45; cursor: default; }
.link { color: var(--accent); }
.pager { display: flex; gap: 6px; align-items: center; }
.status { margin: 0 16px; min-height: 1.4em; color: var(--muted); }
.status.bad { color: var(--warn); }
.status.good { color: var(--ok); }
.note { margin: 4px 16px 8px; color: var(--muted); font-size: 13px; }
.wrap { overflow: auto; max-height: calc(100vh - 180px); margin: 0 16px 16px; border: 1px solid var(--line); border-radius: 8px; background: var(--panel); }
table { border-collapse: collapse; font-size: 13px; }
th, td { border-bottom: 1px solid var(--line); border-right: 1px solid var(--line); padding: 5px 8px; vertical-align: top; text-align: left; }
thead th { position: sticky; top: 0; background: var(--head); z-index: 1; white-space: nowrap; }
th.rn, td.rn { position: sticky; left: 0; background: var(--head); color: var(--muted); text-align: right; z-index: 2; }
thead th.rn { z-index: 3; }
td .cell { max-width: 320px; max-height: 5.6em; overflow: hidden; white-space: pre-wrap; overflow-wrap: anywhere; }
td.long { cursor: zoom-in; }
td.editable { background: var(--edit); cursor: pointer; }
th.editable::after { content: " ✎"; color: var(--accent); }
td.flash { outline: 2px solid var(--ok); }
td.conflict { outline: 2px solid var(--warn); }
dialog { border: 1px solid var(--line); border-radius: 10px; background: var(--panel); color: var(--ink); padding: 0; width: min(720px, calc(100vw - 32px)); }
dialog::backdrop { background: rgba(0,0,0,.35); }
.dlg { padding: 16px; display: flex; flex-direction: column; gap: 10px; }
.dlg.wide { width: auto; }
.dlg h2 { font-size: 15px; margin: 0; overflow-wrap: anywhere; }
.dlg textarea { width: 100%; resize: vertical; }
.hint { margin: 0; color: var(--muted); font-size: 13px; white-space: pre-wrap; }
.err { margin: 0; color: var(--warn); background: var(--warn-bg); border-radius: 6px; padding: 0; white-space: pre-wrap; }
.err:not(:empty) { padding: 6px 8px; }
.actions { display: flex; justify-content: flex-end; gap: 8px; }
.auditWrap { overflow: auto; max-height: 60vh; }
@media (max-width: 600px) {
  .bar { flex-direction: column; align-items: flex-start; }
  .who { text-align: left; }
  .wrap { margin: 0 8px 12px; max-height: none; }
  td .cell { max-width: 220px; }
}
`;

export const JS = `"use strict";
(() => {
  const PAGE = 100;
  const $ = (id) => document.getElementById(id);
  const st = { me: null, tab: "", offset: 0, q: "", data: null, editing: null };

  function status(msg, kind) {
    const el = $("status");
    el.textContent = msg || "";
    el.className = "status" + (kind ? " " + kind : "");
  }

  async function api(path, opts) {
    const res = await fetch(path, Object.assign({ credentials: "same-origin" }, opts || {}));
    let body = null;
    try { body = await res.json(); } catch (e) { body = null; }
    if (!res.ok) {
      const err = new Error((body && body.error) || ("HTTP " + res.status));
      err.status = res.status;
      err.body = body || {};
      throw err;
    }
    return body;
  }

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  async function init() {
    try {
      st.me = await api("/api/me");
    } catch (e) {
      status(e.message, "bad");
      return;
    }
    $("who").textContent = st.me.email + (st.me.canEdit ? " · can edit" : " · read-only");
    const tabs = await api("/api/tabs");
    const sel = $("tab");
    for (const t of tabs.tabs) {
      const o = el("option", null, t.tab + " (" + t.rows + ")" + (t.routed ? "" : " · snapshot"));
      o.value = t.tab;
      sel.appendChild(o);
    }
    const want = decodeURIComponent((location.hash || "").slice(1));
    if (want && tabs.tabs.some((t) => t.tab === want)) sel.value = want;
    sel.addEventListener("change", () => { st.offset = 0; st.q = ""; $("q").value = ""; load(); });
    $("searchForm").addEventListener("submit", (ev) => { ev.preventDefault(); st.q = $("q").value; st.offset = 0; load(); });
    $("prev").addEventListener("click", () => { st.offset = Math.max(0, st.offset - PAGE); load(); });
    $("next").addEventListener("click", () => { st.offset += PAGE; load(); });
    $("auditBtn").addEventListener("click", showAudit);
    $("dlgSave").addEventListener("click", save);
    if (tabs.tabs.length) load(); else status("No tabs in D1 yet.");
  }

  async function load() {
    st.tab = $("tab").value;
    history.replaceState(null, "", "#" + encodeURIComponent(st.tab));
    $("csv").href = "/api/tab.csv?tab=" + encodeURIComponent(st.tab);
    status("Loading…");
    try {
      const qs = new URLSearchParams({ tab: st.tab, offset: String(st.offset), limit: String(PAGE), q: st.q });
      st.data = await api("/api/tab?" + qs.toString());
    } catch (e) {
      status(e.message, "bad");
      return;
    }
    render();
    const d = st.data;
    const first = d.total ? d.offset + 1 : 0;
    const last = Math.min(d.offset + d.rows.length, d.total);
    $("range").textContent = first + "–" + last + " of " + d.total + (st.q ? " matching" : "");
    $("prev").disabled = d.offset === 0;
    $("next").disabled = d.offset + d.rows.length >= d.total;
    status("");
    const editable = Object.keys(d.editable || {});
    $("note").textContent = !d.routed
      ? "Snapshot copy: the pipeline still writes this tab in Google Sheets, so it is read-only here."
      : !editable.length
      ? "This tab is read-only here."
      : (st.me.canEdit ? "Shaded columns are editable: " : "Editable columns (you are read-only): ") + editable.join(", ") + ".";
  }

  function render() {
    const d = st.data;
    const thead = $("grid").tHead;
    const tbody = $("grid").tBodies[0];
    thead.textContent = "";
    tbody.textContent = "";
    const width = Math.max(d.header.length, ...d.rows.map((r) => r.vals.length), 0);
    const hr = el("tr");
    hr.appendChild(el("th", "rn", "#"));
    for (let i = 0; i < width; i++) {
      const name = d.header[i] || "";
      const th = el("th", d.editable && d.editable[name.trim()] ? "editable" : "", name);
      hr.appendChild(th);
    }
    thead.appendChild(hr);
    for (const row of d.rows) {
      const tr = el("tr");
      tr.appendChild(el("td", "rn", String(row.r)));
      for (let i = 0; i < width; i++) {
        const name = (d.header[i] || "").trim();
        const v = row.vals[i] || "";
        const td = el("td");
        td.appendChild(el("div", "cell", v));
        const rule = d.editable ? d.editable[name] : null;
        if (rule && st.me.canEdit) {
          td.classList.add("editable");
          td.addEventListener("click", () => openEditor(row, i, name, rule, td));
        } else if (v.length > 120 || v.indexOf("\\n") >= 0) {
          td.classList.add("long");
          td.addEventListener("click", () => openViewer(row, name, v));
        }
        tr.appendChild(td);
      }
      tbody.appendChild(tr);
    }
  }

  function openViewer(row, name, v) {
    st.editing = null;
    $("dlgTitle").textContent = st.tab + " · row " + row.r + " · " + (name || "(no header)");
    $("dlgHint").textContent = "";
    $("dlgErr").textContent = "";
    const ta = $("dlgText");
    ta.hidden = false;
    ta.readOnly = true;
    ta.value = v;
    $("dlgSelect").hidden = true;
    $("dlgSave").hidden = true;
    $("cellDlg").showModal();
  }

  function openEditor(row, idx, name, rule, td) {
    const old = row.vals[idx] || "";
    st.editing = { row, idx, name, rule, td, old };
    $("dlgTitle").textContent = st.tab + " · row " + row.r + " · " + name;
    $("dlgErr").textContent = "";
    $("dlgSave").hidden = false;
    $("dlgSave").disabled = false;
    let hint = "Saves only if nobody changed this cell since the page loaded it.";
    if (st.tab === "Scored Posts" && name === "Actioned") {
      hint += "\\nSetting Actioned to TRUE also appends an Engagement Log row for this post" +
        " (Current_Status 'Commented (manual)', next Lead_ID), unless the log already has one. " +
        "This replaces the sheet's Apps Script trigger.";
    }
    $("dlgHint").textContent = hint;
    const ta = $("dlgText");
    const sel = $("dlgSelect");
    if (rule.values) {
      ta.hidden = true;
      sel.hidden = false;
      sel.textContent = "";
      const vals = rule.values.indexOf(old) >= 0 ? rule.values : [old].concat(rule.values);
      for (const v of vals) {
        const o = el("option", null, v === "" ? "(blank)" : v);
        o.value = v;
        sel.appendChild(o);
      }
      sel.value = old;
    } else {
      sel.hidden = true;
      ta.hidden = false;
      ta.readOnly = false;
      ta.value = old;
    }
    $("cellDlg").showModal();
  }

  async function save() {
    const e = st.editing;
    if (!e) return;
    const value = e.rule.values ? $("dlgSelect").value : $("dlgText").value;
    if (value === e.old) { $("cellDlg").close(); return; }
    if (st.tab === "Scored Posts" && e.name === "Actioned" && value === "TRUE" &&
        !confirm("Mark this post Actioned and log it to the Engagement Log?")) return;
    $("dlgSave").disabled = true;
    $("dlgErr").textContent = "";
    try {
      const res = await api("/api/cell", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ tab: st.tab, r: e.row.r, col: e.name, old: e.old, new: value }),
      });
      e.row.vals[e.idx] = value;
      e.td.firstChild.textContent = value;
      e.td.classList.remove("conflict");
      e.td.classList.add("flash");
      setTimeout(() => e.td.classList.remove("flash"), 1500);
      $("cellDlg").close();
      let msg = res.changed ? "Saved row " + e.row.r + " · " + e.name + "." : "No change.";
      if (res.engagement) {
        msg += " " + res.engagement.note + (res.engagement.leadId ? " (" + res.engagement.leadId + ", row " + res.engagement.r + ")." : ".");
      }
      status(msg, "good");
    } catch (err) {
      $("dlgSave").disabled = false;
      if (err.status === 409 && err.body && typeof err.body.current === "string") {
        e.row.vals[e.idx] = err.body.current;
        e.old = err.body.current;
        e.td.firstChild.textContent = err.body.current;
        e.td.classList.add("conflict");
        $("dlgErr").textContent = err.message + ". It now reads:\\n" + (err.body.current || "(blank)") +
          "\\nYour text is still in the box; Save again to overwrite that value.";
      } else {
        $("dlgErr").textContent = err.message;
      }
    }
  }

  async function showAudit() {
    const tbody = $("audit").tBodies[0];
    tbody.textContent = "";
    try {
      const res = await api("/api/audit?limit=100");
      if (!res.rows.length) {
        const tr = el("tr");
        const td = el("td", null, "No edits yet.");
        td.colSpan = 8;
        tr.appendChild(td);
        tbody.appendChild(tr);
      }
      for (const a of res.rows) {
        const tr = el("tr");
        for (const v of [a.ts, a.email, a.tab, a.r, a.col, a.old, a.new, a.note]) {
          const td = el("td");
          td.appendChild(el("div", "cell", v == null ? "" : String(v)));
          tr.appendChild(td);
        }
        tbody.appendChild(tr);
      }
    } catch (e) {
      status(e.message, "bad");
      return;
    }
    $("auditDlg").showModal();
  }

  init();
})();
`;
