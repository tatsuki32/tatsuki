// node --test secretary/test/*.mjs — the relay with node:sqlite standing in for D1. Made-up data only.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { api, vapidHeader, cron, isNight, nextAlarm } from "../src/worker.js";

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
const env = () => ({ DB: d1(), SYNC_KEY: KEY, FAKE_CLAUDE: "1" });
const call = async (e, method, path, body, key = KEY) => {
  const r = await api(new Request("https://x" + path, { method, headers: { "x-sync-key": key, "content-type": "application/json" }, body: body ? JSON.stringify(body) : undefined }), e, path.split("?")[0]);
  return { status: r.status, body: await r.json() };
};

test("needs the passphrase", async () => {
  assert.equal((await call(env(), "GET", "/api/ring", null, "wrong")).status, 403);
});

test("a ring answered on the phone reaches the Mac once", async () => {
  const e = env();
  assert.equal((await call(e, "POST", "/api/ring", { id: "c0123456789ab", text: "In progress for 4 days", ctx: "Why you called: stuck", task: "t1" })).status, 200);
  assert.equal((await call(e, "GET", "/api/ring")).body.ring.id, "c0123456789ab");
  assert.equal((await call(e, "POST", "/api/ring/c0123456789ab/answer", { action: "accept" })).status, 200);
  assert.equal((await call(e, "POST", "/api/ring/c0123456789ab/answer", { action: "decline" })).status, 409);  // first answer wins
  const p1 = await call(e, "POST", "/api/mac/poll", {});
  assert.deepEqual(p1.body.ring, { id: "c0123456789ab", answer: "accept" });
  assert.equal((await call(e, "POST", "/api/mac/poll", {})).body.ring, null);
  assert.equal((await call(e, "GET", "/api/ring")).body.ring, null);
});

test("a call on the phone is thought in the cloud, even with the Mac asleep, and lands in the outbox", async () => {
  const e = env();
  assert.equal((await call(e, "POST", "/api/call", { id: "cabcdefabcdef" })).status, 200);  // no Mac seen: still fine
  await call(e, "POST", "/api/call/cabcdefabcdef/say", { text: "", history: [] });
  let g = await call(e, "GET", "/api/call/cabcdefabcdef?after=0");
  assert.match(g.body.turns[0].say, /秘書/);
  await call(e, "POST", "/api/call/cabcdefabcdef/say", { text: "Ken に聞くのをタスクに入れて", history: [] });
  await call(e, "POST", "/api/call/cabcdefabcdef/say", { text: "請求書の道具を Claude に調べてもらって", history: [] });
  g = await call(e, "GET", "/api/call/cabcdefabcdef?after=0");
  assert.deepEqual(g.body.turns.map(t => t.did.map(d => d.kind)).flat(), ["added", "claude"]);
  assert.equal((await call(e, "POST", "/api/mac/poll", {})).body.outbox.length, 0);  // nothing until it ends
  await call(e, "POST", "/api/call/cabcdefabcdef/say", { kind: "hangup", history: [] });
  g = await call(e, "GET", "/api/call/cabcdefabcdef");
  assert.equal(g.body.state, "ended");
  assert.match(g.body.minutes, /テスト/);
  const p = await call(e, "POST", "/api/mac/poll", {});
  assert.equal(p.body.outbox.length, 1);
  const o = p.body.outbox[0];
  assert.deepEqual([o.kind, o.id, o.acts.add, o.acts.claude], ["call", "cabcdefabcdef", ["Ask Ken for the numbers"], ["Look into the invoice tool"]]);
  assert.equal((await call(e, "POST", "/api/mac/poll", { ack: o.oid })).body.outbox.length, 0);  // acked: gone
  assert.equal((await call(e, "POST", "/api/call/cabcdefabcdef/say", { text: "hi" })).status, 409);
});

test("the cron rings 3 minutes before a meeting only while the Mac sleeps, once", async () => {
  const e = env(), t = Date.UTC(2026, 11, 25, 3, 0);  // 10:00 at UTC+7
  await call(e, "POST", "/api/mac/poll", { snapshot: { rules: "r", tz: 420, meetings: [{ id: "ev1", title: "Client sync", start: t + 180000 }] } });
  assert.equal((await cron(e, Date.now())).rang, 0);  // the Mac was just seen: the Mac rings
  await e.DB.prepare("UPDATE kv SET v='1' WHERE k='mac'").run();
  assert.equal((await cron(e, t)).rang, 1);
  assert.equal((await cron(e, t + 30000)).rang, 0);  // once
  const r = await e.DB.prepare("SELECT origin, text FROM calls").first();
  assert.deepEqual([r.origin, r.text], ["cloud", 'Your meeting "Client sync" starts in 3 minutes']);
  assert.deepEqual((await call(e, "POST", "/api/mac/poll", {})).body.meetRung, ["ev1"]);
});

test("the morning call rings from the cloud while the Mac sleeps, once", async () => {
  const e = env(), t = Date.UTC(2026, 11, 24, 21, 45);  // 4:45 at UTC+7
  await call(e, "POST", "/api/mac/poll", { snapshot: { rules: "r", tz: 420, meetings: [], morning: { at: t, date: "2026-12-25", ctx: "Why you called: the morning call." } } });
  await e.DB.prepare("UPDATE kv SET v='1' WHERE k='mac'").run();
  assert.equal((await cron(e, t - 60000)).rang, 0);
  assert.equal((await cron(e, t)).rang, 1);
  assert.equal((await cron(e, t + 60000)).rang, 0);
  assert.deepEqual((await call(e, "POST", "/api/mac/poll", {})).body.morningRung, ["2026-12-25"]);
  assert.equal(nextAlarm({ meetings: [], morning: { at: t } }, t - 600000), t);
});

test("the Clock wakes 3 minutes before the next meeting", () => {
  const t = 1_000_000_000_000;
  assert.equal(nextAlarm({ meetings: [{ start: t + 600000 }, { start: t + 3600000 }, { start: t + 60000 }] }, t), t + 420000);
  assert.equal(nextAlarm({ meetings: [] }, t), 0);
});

test("night is his clock", () => {
  assert.equal(isNight(Date.UTC(2026, 11, 25, 15, 0), 420), true);   // 22:00 at UTC+7
  assert.equal(isNight(Date.UTC(2026, 11, 25, 3, 0), 420), false);   // 10:00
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
