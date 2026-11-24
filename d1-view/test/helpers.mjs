// Test doubles: a D1 binding over node:sqlite, and Access-style JWTs signed
// with a key generated per run. Nothing here touches the network or real D1.
import { DatabaseSync } from "node:sqlite";

// Same DDL as src/d1_store.py.
const DDL = [
  "CREATE TABLE IF NOT EXISTS grid_tabs (tab TEXT PRIMARY KEY)",
  "CREATE TABLE IF NOT EXISTS grid_rows (tab TEXT NOT NULL, r INTEGER NOT NULL, vals TEXT NOT NULL, PRIMARY KEY (tab, r))",
];

// The D1 surface grid.js uses: prepare().bind().first/all/run, and batch()
// as one transaction. `hooks.beforeBatch(n)` runs before the n-th batch call
// (0-based), so a test can slip a concurrent write in between read and write.
export function makeD1(hooks = {}) {
  const raw = new DatabaseSync(":memory:");
  for (const s of DDL) raw.exec(s);
  let batches = 0;
  const stmt = (sql, args = []) => ({
    bind: (...a) => stmt(sql, a),
    _exec() {
      const s = raw.prepare(sql);
      if (s.columns().length) return { results: s.all(...args), meta: { changes: 0 } };
      const info = s.run(...args);
      return { results: [], meta: { changes: Number(info.changes) } };
    },
    async first() {
      return this._exec().results[0] ?? null;
    },
    async all() {
      return this._exec();
    },
    async run() {
      return this._exec();
    },
  });
  return {
    raw,
    prepare: (sql) => stmt(sql),
    async batch(list) {
      if (hooks.beforeBatch) hooks.beforeBatch(batches, raw);
      batches++;
      raw.exec("BEGIN");
      try {
        const out = list.map((s) => s._exec());
        raw.exec("COMMIT");
        return out;
      } catch (e) {
        raw.exec("ROLLBACK");
        throw e;
      }
    },
  };
}

// Rows as d1_store.py writes them: json.dumps(ensure_ascii=False) spacing.
export function seed(db, tab, rows) {
  db.raw.prepare("INSERT OR IGNORE INTO grid_tabs (tab) VALUES (?)").run(tab);
  rows.forEach((vals, i) => {
    db.raw
      .prepare("INSERT INTO grid_rows (tab, r, vals) VALUES (?, ?, ?)")
      .run(tab, i + 1, "[" + vals.map((v) => JSON.stringify(v)).join(", ") + "]");
  });
}

export function rowOf(db, tab, r) {
  const hit = db.raw.prepare("SELECT vals FROM grid_rows WHERE tab = ? AND r = ?").get(tab, r);
  return hit ? hit.vals : null;
}

export function auditRows(db) {
  try {
    return db.raw.prepare("SELECT * FROM grid_audit ORDER BY id").all();
  } catch {
    return [];
  }
}

const b64u = (bytes) => Buffer.from(bytes).toString("base64url");
const b64uJson = (o) => b64u(new TextEncoder().encode(JSON.stringify(o)));

export const TEAM = "https://huddleup-test.cloudflareaccess.com";
export const AUD = "aud-tag-0123456789";

export async function makeSigner(kid = "k1") {
  const pair = await crypto.subtle.generateKey(
    { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" },
    true,
    ["sign", "verify"],
  );
  const jwk = await crypto.subtle.exportKey("jwk", pair.publicKey);
  return {
    jwk: { kid, kty: jwk.kty, n: jwk.n, e: jwk.e, alg: "RS256" },
    async sign(claims, header = {}) {
      const h = b64uJson({ alg: "RS256", kid, typ: "JWT", ...header });
      const p = b64uJson(claims);
      const sig = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", pair.privateKey, new TextEncoder().encode(`${h}.${p}`));
      return `${h}.${p}.${b64u(new Uint8Array(sig))}`;
    },
  };
}

export const NOW_S = 1_800_000_000;

export function claims(over = {}) {
  return { aud: [AUD], iss: TEAM, email: "Editor@Example.com", exp: NOW_S + 600, nbf: NOW_S - 10, ...over };
}
