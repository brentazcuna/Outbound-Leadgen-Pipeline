import { test } from "node:test";
import assert from "node:assert/strict";
import { accessConfig, editors, identify, verifyAccessJwt, fetchAccessKeys, resetKeyCache } from "../src/auth.js";
import { AUD, NOW_S, TEAM, claims, makeSigner } from "./helpers.mjs";

const ENV = { ACCESS_TEAM_DOMAIN: TEAM, ACCESS_AUD: AUD, EDITORS: "editor@example.com, other@example.com" };
const req = (token) => new Request("https://x.workers.dev/", { headers: token ? { "Cf-Access-Jwt-Assertion": token } : {} });

async function rejects(p, status, re) {
  await assert.rejects(p, (e) => {
    assert.equal(e.status, status, `status for: ${e.message}`);
    if (re) assert.match(e.message, re);
    return true;
  });
}

test("accessConfig is null unless both settings are present and the team is an Access domain", () => {
  assert.equal(accessConfig({}), null);
  assert.equal(accessConfig({ ACCESS_TEAM_DOMAIN: TEAM }), null);
  assert.equal(accessConfig({ ACCESS_AUD: AUD }), null);
  assert.equal(accessConfig({ ACCESS_TEAM_DOMAIN: "https://evil.example.com", ACCESS_AUD: AUD }), null);
  assert.equal(accessConfig({ ACCESS_TEAM_DOMAIN: "http://huddleup-test.cloudflareaccess.com", ACCESS_AUD: AUD }), null);
  assert.deepEqual(accessConfig({ ACCESS_TEAM_DOMAIN: TEAM + "/", ACCESS_AUD: ` ${AUD} ` }), { team: TEAM, aud: AUD });
});

test("editors list is trimmed, lower-cased, empty entries dropped", () => {
  assert.deepEqual(editors({ EDITORS: " A@x.com,, b@Y.com " }), ["a@x.com", "b@y.com"]);
  assert.deepEqual(editors({}), []);
});

test("unconfigured page is closed (503) even with a valid-looking token", async () => {
  const s = await makeSigner();
  const tok = await s.sign(claims());
  await rejects(identify(req(tok), {}, { getKeys: async () => [s.jwk], nowS: NOW_S }), 503, /closed/);
});

test("valid token: email lower-cased, editor gets canEdit", async () => {
  const s = await makeSigner();
  const tok = await s.sign(claims());
  const who = await identify(req(tok), ENV, { getKeys: async () => [s.jwk], nowS: NOW_S });
  assert.deepEqual(who, { email: "editor@example.com", canEdit: true });
});

test("valid token, not on EDITORS: read-only", async () => {
  const s = await makeSigner();
  const tok = await s.sign(claims({ email: "viewer@example.com" }));
  const who = await identify(req(tok), ENV, { getKeys: async () => [s.jwk], nowS: NOW_S });
  assert.equal(who.canEdit, false);
  const none = await identify(req(tok), { ...ENV, EDITORS: "" }, { getKeys: async () => [s.jwk], nowS: NOW_S });
  assert.equal(none.canEdit, false);
});

test("no token on the request: 401", async () => {
  await rejects(identify(req(null), ENV, { getKeys: async () => [], nowS: NOW_S }), 401, /no Cloudflare Access token/);
});

test("rejected tokens", async () => {
  const s = await makeSigner();
  const other = await makeSigner("k1"); // same kid, different key
  const deps = { getKeys: async () => [s.jwk], nowS: NOW_S };
  const cfg = accessConfig(ENV);
  const cases = [
    ["wrong audience", await s.sign(claims({ aud: ["someone-else"] })), /different application/],
    ["wrong issuer", await s.sign(claims({ iss: "https://other.cloudflareaccess.com" })), /different Access team/],
    ["expired", await s.sign(claims({ exp: NOW_S - 61 })), /expired/],
    ["no exp", await s.sign(claims({ exp: undefined })), /expired/],
    ["not yet valid", await s.sign(claims({ nbf: NOW_S + 61 })), /not yet valid/],
    ["no email (service token)", await s.sign(claims({ email: "" })), /no email/],
    ["forged signature", await other.sign(claims()), /bad token signature/],
    ["alg none", (await s.sign(claims(), { alg: "none" })), /unexpected token algorithm/],
    ["garbage", "a.b", /malformed/],
    ["bad base64 json", "e30.!!!.x", /malformed/],
  ];
  for (const [name, tok, re] of cases) {
    await rejects(verifyAccessJwt(tok, cfg, deps), 401, re).catch((e) => {
      throw new Error(`${name}: ${e.message}`);
    });
  }
});

test("clock skew: 60s either side is tolerated", async () => {
  const s = await makeSigner();
  const cfg = accessConfig(ENV);
  const deps = { getKeys: async () => [s.jwk], nowS: NOW_S };
  assert.equal(await verifyAccessJwt(await s.sign(claims({ exp: NOW_S - 59 })), cfg, deps), "editor@example.com");
  assert.equal(await verifyAccessJwt(await s.sign(claims({ nbf: NOW_S + 59 })), cfg, deps), "editor@example.com");
});

test("unknown kid forces exactly one key refetch", async () => {
  const s = await makeSigner("new-kid");
  const calls = [];
  const getKeys = async (force) => {
    calls.push(force);
    return force ? [s.jwk] : [];
  };
  const email = await verifyAccessJwt(await s.sign(claims()), accessConfig(ENV), { getKeys, nowS: NOW_S });
  assert.equal(email, "editor@example.com");
  assert.deepEqual(calls, [false, true]);
  const never = async () => [];
  await rejects(verifyAccessJwt(await s.sign(claims()), accessConfig(ENV), { getKeys: never, nowS: NOW_S }), 401, /unknown key/);
});

test("Access keys are fetched from the team certs URL and cached", async () => {
  resetKeyCache();
  const urls = [];
  const fetchFn = async (u) => {
    urls.push(u);
    return new Response(JSON.stringify({ keys: [{ kid: "a" }] }));
  };
  await fetchAccessKeys(TEAM, { fetchFn, nowMs: 1000 });
  await fetchAccessKeys(TEAM, { fetchFn, nowMs: 2000 });
  assert.deepEqual(urls, [`${TEAM}/cdn-cgi/access/certs`]);
  await fetchAccessKeys(TEAM, { fetchFn, nowMs: 2000, force: true });
  await fetchAccessKeys(TEAM, { fetchFn, nowMs: 1000 + 11 * 60 * 1000 });
  assert.equal(urls.length, 3);
  resetKeyCache();
  await rejects(fetchAccessKeys(TEAM, { fetchFn: async () => new Response("no", { status: 500 }), nowMs: 0 }), 503, /Access keys/);
  resetKeyCache();
});
