// node --test secretary/test/*.mjs — the relay with node:sqlite standing in for D1. Made-up data only.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { api, vapidHeader } from "../src/worker.js";

function d1() {
  const db = new DatabaseSync(":memory:");
  db.exec(readFileSync(new URL("../schema.sql", import.meta.url), "utf8"));
  const stmt = (sql, args = []) => ({
    bind: (...a) => stmt(sql, a),
    first: async () => db.prepare(sql).get(...args) ?? null,
    all: async () => ({ results: db.prepare(sql).all(...args) }),
    run: async () => ({ meta: { changes: Number(db.prepare(sql).run(...args).changes) } }),
  });
  return { prepare: sql => stmt(sql), batch: async list => Promise.all(list.map(s => s.run())) };
}

const KEY = "test-pass";
const env = () => ({ DB: d1(), SYNC_KEY: KEY });
const call = async (e, method, path, body, key = KEY) => {
  const r = await api(new Request("https://x" + path, { method, headers: { "x-sync-key": key, "content-type": "application/json" }, body: body ? JSON.stringify(body) : undefined }), e, path.split("?")[0]);
  return { status: r.status, body: await r.json() };
};

test("needs the passphrase", async () => {
  assert.equal((await call(env(), "GET", "/api/ring", null, "wrong")).status, 403);
});

test("a ring answered on the phone reaches the Mac once", async () => {
  const e = env();
  assert.equal((await call(e, "POST", "/api/ring", { id: "c0123456789ab", text: "In progress for 4 days" })).status, 200);
  assert.equal((await call(e, "GET", "/api/ring")).body.ring.id, "c0123456789ab");
  assert.equal((await call(e, "POST", "/api/ring/c0123456789ab/answer", { action: "accept" })).status, 200);
  assert.equal((await call(e, "POST", "/api/ring/c0123456789ab/answer", { action: "decline" })).status, 409);  // first answer wins
  const p1 = await call(e, "POST", "/api/mac/poll", { talks: {} });
  assert.deepEqual(p1.body.ring, { id: "c0123456789ab", answer: "accept" });
  assert.equal((await call(e, "POST", "/api/mac/poll", { talks: {} })).body.ring, null);
  assert.equal((await call(e, "GET", "/api/ring")).body.ring, null);
});

test("a call he starts on the phone: words go to the Mac and the answer comes back", async () => {
  const e = env();
  assert.equal((await call(e, "POST", "/api/call", { id: "cabcdefabcdef" })).status, 503);  // the Mac has not been seen
  await call(e, "POST", "/api/mac/poll", { talks: {} });
  assert.equal((await call(e, "POST", "/api/call", { id: "cabcdefabcdef" })).status, 200);
  await call(e, "POST", "/api/call/cabcdefabcdef/say", { text: "", history: [] });
  const p = await call(e, "POST", "/api/mac/poll", { talks: { cabcdefabcdef: 0 } });
  assert.deepEqual(p.body.started, [{ id: "cabcdefabcdef" }], JSON.stringify(p.body));
  assert.equal(p.body.turns.cabcdefabcdef[0].n, 1);
  await call(e, "POST", "/api/call/cabcdefabcdef/reply", { n: 1, say: "秘書です。", lang: "ja", did: [], end: false });
  const g = await call(e, "GET", "/api/call/cabcdefabcdef?after=0");
  assert.equal(g.body.turns[0].say, "秘書です。");
  assert.equal(g.body.turns[0].n, 2);
  assert.equal((await call(e, "GET", "/api/call/cabcdefabcdef?after=2")).body.turns.length, 0);
});

test("VAPID header is a valid ES256 JWT", async () => {
  const kp = await crypto.subtle.generateKey({ name: "ECDSA", namedCurve: "P-256" }, true, ["sign", "verify"]);
  const jwk = JSON.stringify(await crypto.subtle.exportKey("jwk", kp.privateKey));
  const h = await vapidHeader("https://web.push.apple.com/abc", jwk, "PUB");
  const [, t] = h.match(/^vapid t=([^,]+), k=PUB$/);
  const [a, b, s] = t.split(".");
  const dec = x => Uint8Array.from(atob(x.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - x.length % 4) % 4)), c => c.charCodeAt(0));
  assert.equal(JSON.parse(new TextDecoder().decode(dec(b))).aud, "https://web.push.apple.com");
  assert.ok(await crypto.subtle.verify({ name: "ECDSA", hash: "SHA-256" }, kp.publicKey, dec(s), new TextEncoder().encode(a + "." + b)));
});
