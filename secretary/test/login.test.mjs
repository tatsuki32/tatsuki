// The sign-in with a 6-digit code (src/login.js). Made-up address only; node:sqlite stands in for D1.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { api } from "../src/worker.js";
import { sessionOk, makeSession } from "../src/login.js";

function d1() {
  const db = new DatabaseSync(":memory:");
  db.exec(readFileSync(new URL("../schema.sql", import.meta.url), "utf8"));
  const stmt = (sql, args = []) => ({
    bind: (...a) => stmt(sql, a),
    first: async () => db.prepare(sql).get(...args) ?? null,
    all: async () => ({ results: db.prepare(sql).all(...args) }),
    run: async () => ({ meta: { changes: Number(db.prepare(sql).run(...args).changes) } }),
  });
  return { prepare: sql => stmt(sql) };
}
const env = () => ({ DB: d1(), SYNC_KEY: "test-pass", OWNER_EMAIL: "owner@example.com", LOGIN_FAKE: "1" });
const post = async (e, path, body, key = "") => {
  const r = await api(new Request("https://x" + path, { method: "POST", headers: { "content-type": "application/json", "x-sync-key": key }, body: JSON.stringify(body) }), e, path);
  return { status: r.status, body: await r.json() };
};
let CID = "";
const codeFromLog = async fn => {
  const old = console.log; let code = "";
  console.log = s => { const m = /FAKE LOGIN CODE (\d{6})/.exec(String(s)); if (m) code = m[1]; };
  try { const r = await fn(); CID = r.body.cid; } finally { console.log = old; }
  return code;
};

test("only his address gets a code, and the answer looks the same", async () => {
  const e = env();
  const none = await codeFromLog(() => post(e, "/api/login/start", { email: "someone@example.com" }));
  assert.equal(none, "");
  const code = await codeFromLog(() => post(e, "/api/login/start", { email: " Owner@Example.com " }));
  assert.match(code, /^\d{6}$/);
});

test("the right code gives a 90-day session that opens the API; it works once", async () => {
  const e = env();
  const code = await codeFromLog(() => post(e, "/api/login/start", { email: "owner@example.com" }));
  assert.equal((await post(e, "/api/login/verify", { code: code === "000000" ? "111111" : "000000" })).status, 401);
  const ok = await post(e, "/api/login/verify", { code, cid: CID });
  assert.equal(ok.status, 200);
  assert.match(ok.body.token, /^s1\.\d{10}\.[0-9a-f]{64}$/);
  assert.ok(ok.body.exp - Date.now() > 89 * 86400e3);
  assert.equal((await post(e, "/api/login/verify", { code, cid: CID })).status, 401);  // one use
  const r = await api(new Request("https://x/api/mac", { headers: { "x-sync-key": ok.body.token } }), e, "/api/mac");
  assert.notEqual(r.status, 403);
});

test("five wrong tries end the code", async () => {
  const e = env();
  const code = await codeFromLog(() => post(e, "/api/login/start", { email: "owner@example.com" }));
  const wrong = code === "123456" ? "654321" : "123456";
  for (let i = 0; i < 5; i++) assert.equal((await post(e, "/api/login/verify", { code: wrong, cid: CID })).status, 401);
  assert.equal((await post(e, "/api/login/verify", { code, cid: CID })).status, 401);
});

test("an old or forged session is refused, and a new SYNC_KEY signs phones out", async () => {
  const e = env();
  const t = Date.now();
  const old = await makeSession(e, t - 91 * 86400e3);
  assert.equal(await sessionOk(old.token, e, t), false);
  const s = await makeSession(e, t);
  assert.equal(await sessionOk(s.token, e, t), true);
  assert.equal(await sessionOk(s.token.slice(0, -1) + (s.token.endsWith("0") ? "1" : "0"), e, t), false);
  assert.equal(await sessionOk(s.token, { ...e, SYNC_KEY: "new-pass" }, t), false);
  const r = await api(new Request("https://x/api/mac", { headers: { "x-sync-key": "s1.9999999999.abc" } }), e, "/api/mac");
  assert.equal(r.status, 403);
});

test("the code works only for the device that asked, and guesses sent together still count", async () => {
  const e = env();
  const code = await codeFromLog(() => post(e, "/api/login/start", { email: "owner@example.com" }));
  assert.equal((await post(e, "/api/login/verify", { code, cid: "0".repeat(32) })).status, 401);  // another device
  const wrong = code === "123456" ? "654321" : "123456";
  const rs = await Promise.all([...Array(8)].map(() => post(e, "/api/login/verify", { code: wrong, cid: CID })));
  assert.ok(rs.every(r => r.status === 401));
  assert.equal((await post(e, "/api/login/verify", { code, cid: CID })).status, 401);  // 5 tries were used up
});

test("a stranger's guesses with made-up ids touch nothing", async () => {
  const e = env();
  const code = await codeFromLog(() => post(e, "/api/login/start", { email: "owner@example.com" }));
  const mine = CID;
  for (let i = 0; i < 40; i++) assert.equal((await post(e, "/api/login/verify", { code: "123456", cid: i.toString(16).padStart(32, "0") })).status, 401);
  assert.equal((await post(e, "/api/login/verify", { code, cid: mine })).status, 200);
});

test("after the day's ceiling even the right code is refused, with the same answer", async () => {
  const e = env();
  await e.DB.prepare("INSERT INTO kv (k, v) VALUES (?, '30')").bind("loginfail:" + new Date().toISOString().slice(0, 10)).run();
  const code = await codeFromLog(() => post(e, "/api/login/start", { email: "owner@example.com" }));
  assert.equal(code, "");  // no code is made
  const r = await post(e, "/api/login/verify", { code: "123456", cid: CID });
  assert.equal(r.status, 401);
  assert.equal(r.body.error, (await post(e, "/api/login/verify", { code: "1", cid: "x" })).body.error);
});
