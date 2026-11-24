// Who is asking, and may they write? Cloudflare Access, verified here too.
//
// Cloudflare Access sits in front of this Worker and only lets the people in
// its policy through. The Worker does NOT trust that alone: a request that
// reaches it some other way (Access switched off, a route added without a
// policy) would otherwise be served. So every request must carry the
// `Cf-Access-Jwt-Assertion` header, and the token is checked here: RS256
// signature against the team's published keys, `aud` = ACCESS_AUD, `iss` = the
// team domain, not expired.
//
// FAILS CLOSED. If ACCESS_TEAM_DOMAIN or ACCESS_AUD is unset or malformed, the
// page serves nothing (503). Writing needs one more thing: the verified email
// must be listed in EDITORS. An empty EDITORS makes the page read-only for
// everyone.

const CERTS_TTL_MS = 10 * 60 * 1000;
const CLOCK_SKEW_S = 60;
const TEAM_RE = /^https:\/\/[a-z0-9][a-z0-9-]*\.cloudflareaccess\.com$/;

export class AuthError extends Error {
  constructor(msg, status = 401) {
    super(msg);
    this.status = status;
  }
}

// null when the page must stay closed.
export function accessConfig(env) {
  const team = String(env.ACCESS_TEAM_DOMAIN || "").trim().replace(/\/+$/, "").toLowerCase();
  const aud = String(env.ACCESS_AUD || "").trim();
  if (!team || !aud || !TEAM_RE.test(team)) return null;
  return { team, aud };
}

export function editors(env) {
  return String(env.EDITORS || "")
    .split(",")
    .map((s) => s.trim().toLowerCase())
    .filter(Boolean);
}

function b64urlBytes(s) {
  let t = s.replace(/-/g, "+").replace(/_/g, "/");
  while (t.length % 4) t += "=";
  const bin = atob(t);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function b64urlJson(s) {
  return JSON.parse(new TextDecoder().decode(b64urlBytes(s)));
}

// Keys are cached per isolate. A token signed with a kid we have not seen
// forces one refetch (Access rotates keys).
let _cache = { url: "", at: 0, keys: [] };

export function resetKeyCache() {
  _cache = { url: "", at: 0, keys: [] };
}

export async function fetchAccessKeys(team, { fetchFn = fetch, nowMs = Date.now(), force = false } = {}) {
  const url = `${team}/cdn-cgi/access/certs`;
  if (!force && _cache.url === url && nowMs - _cache.at < CERTS_TTL_MS) return _cache.keys;
  const res = await fetchFn(url);
  if (!res.ok) throw new AuthError(`could not load Access keys (${res.status})`, 503);
  const body = await res.json();
  const keys = Array.isArray(body.keys) ? body.keys : [];
  _cache = { url, at: nowMs, keys };
  return keys;
}

// Returns the verified, lower-cased email. Throws AuthError otherwise.
export async function verifyAccessJwt(token, cfg, { getKeys, nowS = Math.floor(Date.now() / 1000) }) {
  if (!token) throw new AuthError("no Cloudflare Access token on the request");
  const parts = token.split(".");
  if (parts.length !== 3) throw new AuthError("malformed token");
  let header, payload;
  try {
    header = b64urlJson(parts[0]);
    payload = b64urlJson(parts[1]);
  } catch {
    throw new AuthError("malformed token");
  }
  if (header.alg !== "RS256") throw new AuthError("unexpected token algorithm");

  let keys = await getKeys(false);
  let jwk = keys.find((k) => k.kid === header.kid);
  if (!jwk) {
    keys = await getKeys(true);
    jwk = keys.find((k) => k.kid === header.kid);
  }
  if (!jwk) throw new AuthError("token signed by an unknown key");

  const key = await crypto.subtle.importKey(
    "jwk",
    { kty: jwk.kty, n: jwk.n, e: jwk.e, alg: "RS256", ext: true },
    { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" },
    false,
    ["verify"],
  );
  const ok = await crypto.subtle.verify(
    "RSASSA-PKCS1-v1_5",
    key,
    b64urlBytes(parts[2]),
    new TextEncoder().encode(`${parts[0]}.${parts[1]}`),
  );
  if (!ok) throw new AuthError("bad token signature");

  const auds = Array.isArray(payload.aud) ? payload.aud : [payload.aud];
  if (!auds.includes(cfg.aud)) throw new AuthError("token is for a different application");
  if (String(payload.iss || "").toLowerCase().replace(/\/+$/, "") !== cfg.team) {
    throw new AuthError("token from a different Access team");
  }
  if (typeof payload.exp !== "number" || payload.exp + CLOCK_SKEW_S < nowS) throw new AuthError("token expired");
  if (typeof payload.nbf === "number" && payload.nbf - CLOCK_SKEW_S > nowS) throw new AuthError("token not yet valid");
  const email = String(payload.email || "").trim().toLowerCase();
  if (!email) throw new AuthError("token carries no email (service tokens cannot use this page)");
  return email;
}

// The one entry point the router uses: { email, canEdit } or an AuthError.
export async function identify(request, env, deps = {}) {
  const cfg = accessConfig(env);
  if (!cfg) {
    throw new AuthError(
      "This page is closed: ACCESS_TEAM_DOMAIN and ACCESS_AUD are not configured.",
      503,
    );
  }
  const getKeys =
    deps.getKeys || ((force) => fetchAccessKeys(cfg.team, { fetchFn: deps.fetchFn || fetch, force }));
  const email = await verifyAccessJwt(request.headers.get("Cf-Access-Jwt-Assertion"), cfg, {
    getKeys,
    nowS: deps.nowS ?? Math.floor(Date.now() / 1000),
  });
  return { email, canEdit: editors(env).includes(email) };
}
