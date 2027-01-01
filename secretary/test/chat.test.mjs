// The chat: made-up data only. FAKE_CLAUDE answers; node:sqlite stands in for D1.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { api } from "../src/worker.js";
import { cleanRec, digest, rules } from "../src/chat.js";

function d1() {
  const db = new DatabaseSync(":memory:");
  db.exec(readFileSync(new URL("../schema.sql", import.meta.url), "utf8"));
  const stmt = (sql, args = []) => ({ bind: (...a) => stmt(sql, a), first: async () => db.prepare(sql).get(...args) ?? null,
    all: async () => ({ results: db.prepare(sql).all(...args) }), run: async () => ({ meta: { changes: Number(db.prepare(sql).run(...args).changes) } }) });
  return { db, prepare: sql => stmt(sql), batch: async list => { for (const s of list) await s.run(); } };
}
const env = () => ({ DB: d1(), SYNC_KEY: "k", FAKE_CLAUDE: "1", FETCH: async () => ({ json: async () => ({ rates: { JPY: 150, VND: 25000 } }) }) });
const call = async (e, method, path, body) => {
  const r = await api(new Request("https://x" + path, { method, headers: { "x-sync-key": "k", "content-type": "application/json" }, body: body ? JSON.stringify(body) : undefined }), e, path);
  return { status: r.status, body: await r.json() };
};
let n = 0;
const send = (e, text, more = {}) => { const id = "m" + String(++n).padStart(9, "0"); return call(e, "POST", "/api/chat/send", { id, ch: "all", text, at: Date.now() - 1000 + n, tz: 540, ...more }).then(r => ({ ...r, id })); };
const all = async e => (await call(e, "GET", "/api/chat/0")).body;

test("a temperature is saved at once, filed under body, and the Mac takes it once", async () => {
  const e = env(), s = await send(e, "37.5だったよ");
  const a = await all(e);
  assert.deepEqual(a.msgs.map(m => [m.role, m.ch, m.state]), [["me", "body", "done"], ["sec", "body", "done"]]);
  assert.equal(a.recs[0].values.temp_c, 37.5);
  assert.equal(a.msgs[1].data.prev, undefined);
  const p = (await call(e, "POST", "/api/mac/poll", { chat: {} })).body.chat;
  assert.equal(p.recs[0].id, `ch-${s.id}-0`);
  assert.equal(p.msgs.length, 2);
  const q = (await call(e, "POST", "/api/mac/poll", { chat: { ack: { recs: p.recs.map(r => [r.id, r.up]), msgs: p.msgs.map(m => [m.id, m.up]) } } })).body.chat;
  assert.deepEqual([q.recs.length, q.msgs.length], [0, 0]);
});

test("the same message sent twice (after a lost answer) is one message and one record", async () => {
  const e = env(), b = { id: "abcdefgh12", ch: "body", text: "36.8", at: Date.now(), tz: 540 };
  await call(e, "POST", "/api/chat/send", b); await call(e, "POST", "/api/chat/send", b);
  const a = await all(e);
  assert.deepEqual([a.msgs.length, a.recs.length], [2, 1]);
});

test("a correction changes the record; undo puts the old number back; redo brings the correction", async () => {
  const e = env(), s = await send(e, "37.5"), rid = `ch-${s.id}-0`;
  const f = await send(e, `[fix ${rid}] 37.2`);
  const temp = async () => (await all(e)).recs.find(r => r.id === rid);
  assert.equal((await temp()).values.temp_c, 37.2);
  await call(e, "POST", "/api/chat/undo", { id: f.id + "r" });
  assert.equal((await temp()).values.temp_c, 37.5);
  assert.equal((await temp()).deleted, false);
  await call(e, "POST", "/api/chat/undo", { id: f.id + "r", on: false });
  assert.equal((await temp()).values.temp_c, 37.2);
  await call(e, "POST", "/api/chat/undo", { id: s.id + "r" });
  assert.equal((await temp()).deleted, true);
});

test("a photo of a meal: kept, read, and the day's total with the Mac's targets", async () => {
  const e = env();
  await call(e, "POST", "/api/mac/poll", { chat: { targets: { energy_kcal: [1850, "below"], weight_kg: [60, "near"] } } });
  const s = await send(e, "", { photo: { mime: "image/jpeg", data: "/9j/" + "A".repeat(400) } });
  await send(e, "フォー食べた");
  const a = await all(e), last = a.msgs.at(-1);
  assert.equal(last.data.food.sum.energy_kcal, 1040);
  assert.deepEqual(last.data.food.targets, { energy_kcal: [1850, "below"] });
  assert.equal(a.recs.find(r => r.photo).photo, s.id);
  assert.equal((await call(e, "GET", "/api/chat/photo/" + s.id)).body.mime, "image/jpeg");
  assert.equal((await send(e, "", { photo: { mime: "text/html", data: "A".repeat(400) } })).status, 400);
});

test("money gets its USD and the month's total", async () => {
  const e = env();
  await send(e, "カフェ 600円");
  const a = await all(e);
  assert.equal(a.recs[0].values.usd, 4);
  assert.equal(a.msgs[1].data.month.usd, 4);
  assert.equal(a.msgs[0].ch, "money");
});

test("when Claude can't be asked the message is kept and read later, never refused", async () => {
  const e = env(), s = await send(e, "落ちてる 37.1");
  assert.equal(s.status, 200);
  assert.equal((await all(e)).msgs[0].state, "waiting");
  e.DB.db.exec("UPDATE chat_msgs SET due=0, text='37.1'");
  const a = (await call(e, "POST", "/api/mac/poll", { chat: {} })).body.chat;
  assert.equal(a.recs[0].values.temp_c, 37.1);
});

test("a feature request: a plan first, the Mac gets it only after OK, and he hears when it starts", async () => {
  const e = env(), s = await send(e, "水を飲むお知らせ作ってほしい");
  const poll = async c => (await call(e, "POST", "/api/mac/poll", { chat: c || {} })).body.chat;
  assert.equal((await poll()).jobs.length, 0);
  e.DB.db.exec("UPDATE kv SET v='0' WHERE k='mac'");  // the Mac is off
  await call(e, "POST", "/api/chat/job", { id: "j" + s.id, ok: true });
  assert.match((await all(e)).msgs.at(-1).text, /つながったら始めます/);
  const j = (await poll()).jobs[0];
  assert.match(j.plan, /水を飲む/);
  assert.equal((await poll({ jobs: [{ id: j.id, state: "queued" }] })).jobs.length, 0);
  await poll({ jobs: [{ id: j.id, state: "started" }] });
  await poll({ jobs: [{ id: j.id, state: "started" }] });
  const a = await all(e);
  assert.equal(a.msgs.filter(m => /始めました/.test(m.text)).length, 1);
  assert.equal(a.jobs[0].state, "started");
});

test("the Mac's old records are all kept and answer questions; his newer version wins", async () => {
  const e = env(), recs = Array.from({ length: 120 }, (_, i) => ({ id: "old-" + i, kind: "temperature", date: i < 60 ? "2026-08-01" : "2026-09-02", values: { temp_c: i < 60 ? 36 : 37 }, at: 1 }));
  await call(e, "POST", "/api/mac/poll", { chat: { recs } });
  assert.equal(e.DB.db.prepare("SELECT COUNT(*) AS n FROM chat_recs").get().n, 120);
  await send(e, "8月と9月の平均は？");
  assert.match((await all(e)).msgs.at(-1).text, /2 day\(s\).*average per recorded day 36.5/);
  e.DB.db.exec("UPDATE chat_recs SET mac=0, body='{\"values\":{\"temp_c\":38}}' WHERE id='old-1'");
  await call(e, "POST", "/api/mac/poll", { chat: { recs: recs.slice(0, 2) } });
  assert.match(e.DB.db.prepare("SELECT body FROM chat_recs WHERE id='old-1'").get().body, /38/);
});

test("a task and a job for the Mac from plain words", async () => {
  const e = env();
  await send(e, "切手をタスクに入れて");
  assert.equal((await call(e, "GET", "/api/tasks")).body.acts[0].fields.title, "Buy stamps");
  await send(e, "パソコンのフォルダ整理して");
  assert.equal((await call(e, "POST", "/api/mac/poll", { chat: {} })).body.chat.jobs[0].kind, "work");
});

test("numbers outside the table are dropped, Fahrenheit is turned, a future day is today", () => {
  const at = Date.UTC(2027, 0, 1, 20), rec = (values, more) => cleanRec({ kind: "temperature", values: Object.entries(values).map(([key, number]) => ({ key, number })), ...more }, at, 540);
  assert.equal(rec({ temp_c: 375 }), null);
  assert.equal(rec({ temp_c: 99.5 }).values.temp_c, 37.5);
  assert.equal(rec({ temp_c: 36.5 }, { date: "2031-01-01" }).date, "2027-01-02");  // 20:00 UTC is already the 2nd at UTC+9
  assert.equal(cleanRec({ kind: "receipt", values: [{ key: "amount", number: 5 }] }, at, 0), null);  // no currency
});

test("sums are computed per currency, and the prompt knows the clock", () => {
  const d = digest([{ id: "a", kind: "receipt", date: "2027-01-01", values: { amount: 500, currency: "JPY", usd: 3.3, category: "交通" } },
    { id: "b", kind: "receipt", date: "2027-01-01", values: { amount: 5, currency: "AUD", usd: 3.2, category: "交通" } }], "2027-01-01", "2027-01-01");
  assert.match(d, /receipt amount JPY: 1 day\(s\), total 500/);
  assert.match(d, /receipt usd: 1 day\(s\), total 6.5/);
  assert.match(rules(Date.UTC(2027, 0, 1, 0), 0), /Yesterday was 2026-12-31/);
});
