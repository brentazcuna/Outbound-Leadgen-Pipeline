import { test } from "node:test";
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import { csvCell, handle, toCsv } from "../src/worker.js";
import { AUD, NOW_S, TEAM, claims, makeD1, makeSigner, seed } from "./helpers.mjs";

const ORIGIN = "https://d1-view.example.workers.dev";
const signer = await makeSigner("k1");
const deps = { getKeys: async () => [signer.jwk], nowS: NOW_S };

function env(over = {}) {
  const db = makeD1();
  seed(db, "Scored Posts", [["Post_URL", "Comment_Status", "Actioned"], ["https://p/1", "Queued", "FALSE"]]);
  seed(db, "Comment_Review_Queue", [["Post_URL", "Human_Review_Notes"], ["https://p/1", "old note"]]);
  return { DB: db, ACCESS_TEAM_DOMAIN: TEAM, ACCESS_AUD: AUD, EDITORS: "editor@example.com", D1_TABS: "Run_Log, Scored Posts", ...over };
}

async function req(path, { method = "GET", token, body, headers = {} } = {}) {
  const h = new Headers(headers);
  if (token !== null) h.set("Cf-Access-Jwt-Assertion", token ?? (await signer.sign(claims())));
  return new Request(ORIGIN + path, { method, headers: h, body });
}

function post(body, headers = {}, token) {
  return req("/api/cell", {
    method: "POST",
    token,
    body: JSON.stringify(body),
    headers: { "content-type": "application/json", origin: ORIGIN, ...headers },
  });
}

const CELL = { tab: "Scored Posts", r: 2, col: "Comment_Status", old: "Queued", new: "Not_Queued" };

test("closed (503) when Access is not configured, for every route", async () => {
  for (const e of [env({ ACCESS_AUD: "" }), env({ ACCESS_TEAM_DOMAIN: "" }), env({ ACCESS_TEAM_DOMAIN: "https://evil.example.com" })]) {
    const res = await handle(await req("/"), e, deps);
    assert.equal(res.status, 503);
  }
});

test("401 without a token; the page is never served unauthenticated", async () => {
  const res = await handle(await req("/", { token: null }), env(), deps);
  assert.equal(res.status, 401);
  assert.doesNotMatch(await res.text(), /<html/i);
});

test("page, assets and security headers", async () => {
  const res = await handle(await req("/"), env(), deps);
  assert.equal(res.status, 200);
  assert.match(res.headers.get("content-type"), /text\/html/);
  assert.match(res.headers.get("content-security-policy"), /script-src 'self'/);
  assert.match(res.headers.get("content-security-policy"), /frame-ancestors 'none'/);
  assert.equal(res.headers.get("x-content-type-options"), "nosniff");
  assert.equal(res.headers.get("cache-control"), "no-store");
  assert.equal((await handle(await req("/app.js"), env(), deps)).status, 200);
  assert.equal((await handle(await req("/app.css"), env(), deps)).status, 200);
  assert.equal((await handle(await req("/nope"), env(), deps)).status, 404);
});

test("/api/me reports the verified email and edit right", async () => {
  const me = await (await handle(await req("/api/me"), env(), deps)).json();
  assert.deepEqual(me, { email: "editor@example.com", canEdit: true });
  const ro = await (await handle(await req("/api/me"), env({ EDITORS: "" }), deps)).json();
  assert.equal(ro.canEdit, false);
});

test("/api/tabs, /api/tab and /api/tab.csv", async () => {
  const e = env();
  assert.deepEqual(await (await handle(await req("/api/tabs"), e, deps)).json(), {
    tabs: [
      { tab: "Comment_Review_Queue", rows: 1, routed: false },
      { tab: "Scored Posts", rows: 1, routed: true },
    ],
  });
  const tab = await (await handle(await req("/api/tab?tab=Scored%20Posts"), e, deps)).json();
  assert.equal(tab.total, 1);
  assert.equal(tab.routed, true);
  // Actioned is held back: the Engagement Log is not routed in this env.
  assert.deepEqual(Object.keys(tab.editable), ["Comment_Status"]);
  const both = await (await handle(await req("/api/tab?tab=Scored%20Posts"), env({ D1_TABS: "Scored Posts,Engagement Log" }), deps)).json();
  assert.deepEqual(Object.keys(both.editable).sort(), ["Actioned", "Comment_Status"]);
  assert.equal((await handle(await req("/api/tab"), e, deps)).status, 400);
  assert.equal((await handle(await req("/api/tab?tab=Nope"), e, deps)).status, 404);
  const csv = await handle(await req("/api/tab.csv?tab=Scored%20Posts"), e, deps);
  assert.match(csv.headers.get("content-disposition"), /filename="Scored_Posts\.csv"/);
  assert.equal(await csv.text(), "Post_URL,Comment_Status,Actioned\r\nhttps://p/1,Queued,FALSE\r\n");
});

test("POST /api/cell: an editor's same-origin JSON edit lands", async () => {
  const e = env();
  const res = await handle(await post(CELL), e, deps);
  assert.equal(res.status, 200);
  assert.deepEqual(await res.json(), { ok: true, changed: true });
  const audit = await (await handle(await req("/api/audit"), e, deps)).json();
  assert.equal(audit.rows[0].email, "editor@example.com");
});

test("POST /api/cell refusals", async () => {
  const e = env();
  assert.equal((await handle(await post(CELL, { "content-type": "text/plain" }), e, deps)).status, 415);
  assert.equal((await handle(await post(CELL, { origin: "https://evil.example" }), e, deps)).status, 403);
  const noOrigin = await req("/api/cell", { method: "POST", body: JSON.stringify(CELL), headers: { "content-type": "application/json" } });
  assert.equal((await handle(noOrigin, e, deps)).status, 403);
  const viewer = await signer.sign(claims({ email: "viewer@example.com" }));
  assert.equal((await handle(await post(CELL, {}, viewer), e, deps)).status, 403);
  const bad = await req("/api/cell", { method: "POST", body: "{", headers: { "content-type": "application/json", origin: ORIGIN } });
  assert.equal((await handle(bad, e, deps)).status, 400);
  assert.equal((await handle(await post({ ...CELL, col: "Post_URL", old: "https://p/1" }), e, deps)).status, 403);
  const stale = await handle(await post({ ...CELL, old: "Rejected" }), e, deps);
  assert.equal(stale.status, 409);
  assert.equal((await stale.json()).current, "Queued");
  assert.equal((await handle(await req("/api/cell", { method: "DELETE" }), e, deps)).status, 405);
  assert.equal((await handle(await req("/api/cell"), e, deps)).status, 404);
});

test("an unexpected error is a bare 500, not a stack trace", async () => {
  const e = env({ DB: { prepare() { throw new Error("secret detail"); } } });
  const orig = console.error;
  console.error = () => {};
  try {
    const res = await handle(await req("/api/tabs"), e, deps);
    assert.equal(res.status, 500);
    assert.deepEqual(await res.json(), { error: "internal error" });
  } finally {
    console.error = orig;
  }
});

test("CSV export neutralises formula-looking cells", () => {
  assert.equal(csvCell("=HYPERLINK(1)"), "'=HYPERLINK(1)");
  assert.equal(csvCell("+1"), "'+1");
  assert.equal(csvCell("-1"), "'-1");
  assert.equal(csvCell("@x"), "'@x");
  assert.equal(csvCell('a,"b"'), '"a,""b"""');
  assert.equal(csvCell("line\nbreak"), '"line\nbreak"');
  assert.equal(csvCell(null), "");
  assert.equal(toCsv([{ vals: ["a", "b"] }]), "a,b\r\n");
});

test("snapshot tabs are served read-only and refuse edits", async () => {
  const e = env();
  const snap = await (await handle(await req("/api/tab?tab=Comment_Review_Queue"), e, deps)).json();
  assert.equal(snap.routed, false);
  assert.deepEqual(snap.editable, {});
  assert.equal(snap.total, 1);
  const note = { tab: "Comment_Review_Queue", r: 2, col: "Human_Review_Notes", old: "old note", new: "new note" };
  const res = await handle(await post(note), e, deps);
  assert.equal(res.status, 409);
  assert.match((await res.json()).error, /snapshot copy/);
  // D1_TABS unset: nothing is editable, not even a tab the page can show.
  for (const off of [env({ D1_TABS: "" }), env({ D1_TABS: undefined })]) {
    assert.equal((await handle(await post(CELL), off, deps)).status, 409);
    const t = await (await handle(await req("/api/tab?tab=Scored%20Posts"), off, deps)).json();
    assert.deepEqual(t.editable, {});
  }
  // Routing it makes the same edit land.
  const ok = await handle(await post(note), env({ D1_TABS: "Comment_Review_Queue" }), deps);
  assert.equal(ok.status, 200);
});

test("the deploy passes the pipeline's D1_TABS to the Worker", () => {
  // Without this --var the page deploys with nothing editable (fail closed),
  // and nothing else would notice.
  const wf = readFileSync(new URL("../../.github/workflows/deploy-d1-view.yml", import.meta.url), "utf8");
  const cmd = wf.slice(wf.indexOf("command:"));
  assert.match(cmd, /--var "D1_TABS:\$\{\{ vars\.D1_TABS \}\}"/);
});
