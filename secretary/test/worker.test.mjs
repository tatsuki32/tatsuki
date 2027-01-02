// node --test secretary/test/*.mjs — the relay with node:sqlite standing in for D1. Made-up data only.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { api, vapidHeader, cron, isNight, nextAlarm, cleanDay, cleanAct, calPush, cleanWords, interpTurn, keepWords } from "../src/worker.js";
import { Room, ROOM_ID, MAX_PEERS, roomId, cleanNote, cleanMedia, roomUntil } from "../src/room.js";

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

/* ---------- Calendar ---------- */

const T0 = Date.now();
const DAY = { at: T0, tz: 420, d0: T0 - 3600000, wake: 270, bed: 1290, allDay: [{ t: "Rest day", s: T0, e: T0 + 86400000 }],
  blocks: [{ ref: "event:e1", t: "Client call", s: T0 + 600000, e: T0 + 2400000, k: "fix", ic: "video", room: true, url: "https://meet.example/secret" },
    { ref: "task:t1", t: "Write the draft", s: T0 + 3000000, e: T0 + 4800000, k: "flex", ic: "laptop", first: "Open the note." },
    { ref: "nope", t: "bad ref", s: 1, e: 2 }, { ref: "event:e2", t: "ends before it starts", s: 5, e: 4 }],
  pool: [{ id: "t2", t: "Read chapter 3", d: 25, ic: "book", due: true }, { id: "t3", t: "No length", ic: "unknown" }] };

test("the day from the Mac is cut to what the page shows: no bad rows", () => {
  const d = cleanDay(DAY);
  assert.deepEqual(d.blocks.map(b => b.ref), ["event:e1", "task:t1"]);
  assert.equal(d.blocks[0].url.startsWith("https://"), true);  // his call link reaches his phone (2026-12-26)
  assert.equal(d.blocks[0].room, true);
  assert.deepEqual(d.pool.map(p => [p.id, p.d, p.ic]), [["t2", 25, "book"], ["t3", 30, "check"]]);
  assert.equal(cleanDay(null), null);
});

test("only done, slot and break are acts", () => {
  assert.equal(cleanAct({ id: "abc123", act: "delete", ref: "task:t1" }), null);
  assert.equal(cleanAct({ id: "x", act: "done", ref: "task:t1" }), null);
  assert.equal(cleanAct({ id: "abc123", act: "slot", task: "t2", start: T0 + 400 * 86400000, min: 30 }), null);
  assert.equal(cleanAct({ id: "abc123", act: "break", start: T0, min: 2 }), null);
  assert.equal(cleanAct({ id: "abc123", act: "done", ref: "event:e1" }).ref, "event:e1");
});

test("the Calendar page reads the day and its acts wait for the Mac, once", async () => {
  const e = env();
  assert.equal((await call(e, "GET", "/api/cal", null, "wrong")).status, 403);
  assert.equal((await call(e, "GET", "/api/cal")).body.day, null);
  await call(e, "POST", "/api/mac/poll", { snapshot: { rules: "r", tz: 420, meetings: [], day: DAY } });
  let r = (await call(e, "GET", "/api/cal")).body;
  assert.equal(r.day.blocks.length, 2);
  assert.equal(r.mac.awake, true);
  assert.equal((await call(e, "POST", "/api/cal/act", { id: "done0001", act: "done", ref: "task:t1" })).status, 200);
  assert.equal((await call(e, "POST", "/api/cal/act", { id: "done0001", act: "done", ref: "task:t1" })).status, 200);  // a second tap
  assert.equal((await call(e, "POST", "/api/cal/act", { id: "slot0001", act: "slot", task: "t2", t: "Read chapter 3", start: T0 + 6000000, min: 25 })).status, 200);
  assert.equal((await call(e, "POST", "/api/cal/act", { id: "bad", act: "done", ref: "task:t1" })).status, 400);
  r = (await call(e, "GET", "/api/cal")).body;
  assert.deepEqual(r.acts.map(a => a.act), ["done", "slot"]);
  const got = (await call(e, "POST", "/api/mac/poll", {})).body;
  assert.deepEqual(got.outbox.map(o => [o.kind, o.act]), [["cal", "done"], ["cal", "slot"]]);
  assert.equal((await call(e, "POST", "/api/mac/poll", { ack: got.outbox.at(-1).oid })).body.outbox.length, 0);
});

/* ---------- Calendar alerts ---------- */

// 10:00 at UTC+7 on a fixed day, so "night" never gets in the way
const A0 = Date.UTC(2026, 11, 28, 3, 0), MINUTE = 60000;
const alertDay = () => ({ at: A0, tz: 420, d0: A0 - 10 * 3600000, wake: 270, bed: 1290, pool: [], allDay: [], blocks: [
  { ref: "event:call", t: "Client call", s: A0 + 30 * MINUTE, e: A0 + 60 * MINUTE, k: "fix", ic: "video", room: true },
  { ref: "event:dinner", t: "Dinner (booked)", s: A0 + 120 * MINUTE, e: A0 + 180 * MINUTE, k: "fix", ic: "meal", place: true },
  { ref: "task:t1", t: "Write the draft", s: A0 + 70 * MINUTE, e: A0 + 100 * MINUTE, k: "flex", ic: "laptop" },
  { ref: "event:old", t: "Finished one", s: A0 + 200 * MINUTE, e: A0 + 230 * MINUTE, k: "fix", ic: "pin", done: true }] });
async function withDay(mode) {
  const e = env();
  await call(e, "POST", "/api/mac/poll", { snapshot: { rules: "r", tz: 420, meetings: [], day: alertDay() } });
  if (mode) assert.equal((await call(e, "PUT", "/api/cal/alerts", { mode })).status, 200);
  const snap = JSON.parse((await e.DB.prepare("SELECT v FROM kv WHERE k='snapshot'").first()).v);
  return { e, snap };
}
const notice = async e => (await call(e, "GET", "/api/notice")).body.notice;

test("calendar alerts are off until he turns them on, and only the three modes exist", async () => {
  const { e, snap } = await withDay();
  assert.equal((await call(e, "GET", "/api/cal")).body.alerts, "off");
  assert.equal(await calPush(e, snap, A0 + 21 * MINUTE), 0);
  assert.equal((await call(e, "PUT", "/api/cal/alerts", { mode: "loud" })).status, 400);
  assert.equal((await call(e, "PUT", "/api/cal/alerts", { mode: "all" })).body.alerts, "all");
  assert.equal((await call(e, "GET", "/api/cal")).body.alerts, "all");
});

test("a can't-move block alerts 10 minutes before, once; one with a place says when to leave", async () => {
  const { e, snap } = await withDay("fix");
  assert.equal(await calPush(e, snap, A0 + 19 * MINUTE), 0);             // 11 minutes before: not yet
  assert.equal(await notice(e), null);
  assert.equal(await calPush(e, snap, A0 + 20 * MINUTE), 1);
  assert.deepEqual((({ kind, title, body }) => ({ kind, title, body }))((await call(e, "GET", "/api/notice")).body.notice), { kind: "cal", title: "In 10 min", body: "Client call" });
  assert.equal(await calPush(e, snap, A0 + 22 * MINUTE), 0);             // once
  assert.equal(await calPush(e, snap, A0 + 61 * MINUTE), 0);             // the flexible task at 70 is not a can't-move block
  assert.equal(await calPush(e, snap, A0 + 95 * MINUTE), 1);             // dinner at 120, with a place: 25 minutes before
  assert.equal((await call(e, "GET", "/api/notice")).body.notice.title, "Leave in 10 min");
  assert.equal(await calPush(e, snap, A0 + 195 * MINUTE), 0);            // a finished block never alerts
});

test("in the mode for everything a placed task alerts too; done on the phone silences it; never at night", async () => {
  const { e, snap } = await withDay("all");
  assert.equal(await calPush(e, snap, A0 + 60 * MINUTE), 1);
  assert.equal((await call(e, "GET", "/api/notice")).body.notice.body, "Write the draft");
  const b = await withDay("fix");
  await call(b.e, "POST", "/api/cal/act", { id: "done0002", act: "done", ref: "event:call" });
  assert.equal(await calPush(b.e, b.snap, A0 + 20 * MINUTE), 0);
  const n = await withDay("all");
  const night = { ...n.snap, day: { ...n.snap.day, blocks: [{ ref: "event:late", t: "Late thing", s: A0 + 12 * 3600000 + 30 * MINUTE, e: A0 + 13 * 3600000, k: "fix", ic: "pin" }] } };
  assert.equal(isNight(A0 + 12 * 3600000 + 25 * MINUTE, 420), true);     // 22:25
  assert.equal(await calPush(n.e, night, A0 + 12 * 3600000 + 25 * MINUTE), 0);
});

test("the clock wakes for the next alert, the cron sends it with the Mac awake, a ringing call comes first", async () => {
  const { e, snap } = await withDay("fix");
  assert.equal(nextAlarm(snap, A0), 0);
  assert.equal(nextAlarm(snap, A0, "fix"), A0 + 20 * MINUTE);
  assert.equal(nextAlarm(snap, A0 + 21 * MINUTE, "fix"), A0 + 95 * MINUTE);
  assert.equal(nextAlarm(snap, A0 + 21 * MINUTE, "all"), A0 + 60 * MINUTE);
  await e.DB.prepare("INSERT OR REPLACE INTO kv (k, v) VALUES ('mac', ?)").bind(JSON.stringify(A0 + 20 * MINUTE)).run();  // the Mac was just seen
  const r = await cron(e, A0 + 20 * MINUTE);
  assert.deepEqual([r.rang, r.cal], [0, 1]);
  assert.equal((await call(e, "GET", "/api/notice")).body.notice.kind, "cal");
  await call(e, "POST", "/api/ring", { id: "c0123456789ab", text: "x", ctx: "y", task: "" });
  assert.equal((await call(e, "GET", "/api/notice")).body.notice.kind, "ring");
});

/* ---------- Floating words ---------- */

const WORDS = { on: true, every: 2, cards: [{ id: "w1", term: "saluton", lang: "eo", ipa: "saˈluton", meaning: "konnichiwa", def: "a greeting", pos: "interjection", learning: true, step: 2 },
  { id: "bad id", term: "x" }, { id: "w2", term: "", lang: "en" }, { id: "w3", term: "thorough", lang: "en", ipa: "x", meaning: "m", def: "d", tip: "t", pos: "adjective" }] };

test("the words from the Mac are cut to what the app shows", () => {
  const w = cleanWords(WORDS);
  assert.deepEqual(w.cards.map(c => c.id), ["w1", "w3"]);
  assert.deepEqual(Object.keys(w.cards[0]).sort(), ["def", "id", "ipa", "lang", "meaning", "pos", "term", "tip"]);
  assert.equal(cleanWords(null), null);
});

test("the app reads the words, and what he pressed waits for the Mac once", async () => {
  const e = env();
  assert.equal((await call(e, "GET", "/api/words")).body.words, null);
  await call(e, "POST", "/api/mac/poll", { snapshot: { rules: "r", tz: 420, meetings: [], words: WORDS } });
  const r = (await call(e, "GET", "/api/words")).body;
  assert.deepEqual([r.words.on, r.words.every, r.words.cards.length, typeof r.night], [true, 2, 2, "boolean"]);
  const acts = [{ c: "w1", a: "show", at: Date.now() - 1000 }, { c: "w1", a: "ok", at: Date.now() }, { c: "w3", a: "delete" }, { c: "bad id", a: "ok" }];
  assert.equal((await call(e, "POST", "/api/words/act", { id: "round00001", acts })).status, 200);
  assert.equal((await call(e, "POST", "/api/words/act", { id: "round00001", acts })).status, 200);  // sent twice by a retry
  assert.equal((await call(e, "POST", "/api/words/act", { id: "round00002", acts: [{ c: "w3", a: "delete" }] })).status, 400);
  assert.equal((await call(e, "POST", "/api/words/act", { id: "x", acts })).status, 400);
  const out = (await call(e, "POST", "/api/mac/poll", {})).body.outbox;
  assert.deepEqual(out.map(o => [o.kind, o.acts.map(a => a.c + ":" + a.a).join(",")]), [["words", "w1:show,w1:ok"]]);
});

/* ---------- call rooms ---------- */
function fakeRoom(open = true) {  // what the Durable Object runtime gives a Room: sockets that remember an attachment, and a small store
  const socks = [], store = new Map(open ? [["meta", { id: "rtesttesttesttest", name: "Test", start: 0, end: 0, at: Date.now() }]] : []);
  const ctx = { getWebSockets: () => socks.filter(s => !s.closed), acceptWebSocket: s => socks.push(s),
    storage: { get: async k => store.get(k), put: async (k, v) => { store.set(k, v); }, deleteAll: async () => store.clear() } };
  const room = new Room(ctx, {});
  const sock = (owner = false) => {
    const s = { out: [], closed: false, att: { id: "p" + (socks.length + 1), owner, name: "" },
      send(m) { if (this.closed) throw new Error("closed"); this.out.push(JSON.parse(m)); }, close() { this.closed = true; },
      serializeAttachment(a) { this.att = JSON.parse(JSON.stringify(a)); }, deserializeAttachment() { return this.att; } };
    socks.push(s);
    return s;
  };
  const say = (s, m) => room.webSocketMessage(s, JSON.stringify(m));
  return { room, sock, say, store };
}

test("room ids are hard to guess and notes are checked", () => {
  const ids = new Set(Array.from({ length: 50 }, roomId));
  assert.equal(ids.size, 50);
  for (const id of ids) assert.match(id, ROOM_ID);
  assert.equal(cleanNote({ kind: "summary", from: 0, to: 5, text: " They agreed on the price. " }).text, "They agreed on the price.");
  assert.equal(cleanNote({ kind: "summary", from: 5, to: 5, text: "x" }), null);
  assert.equal(cleanNote({ kind: "doc", url: "https://docs.google.com/document/d/abc_DEF-1/edit" }).kind, "doc");
  assert.equal(cleanNote({ kind: "doc", url: "https://example.com/document/d/abc" }), null);
  assert.equal(cleanNote({ kind: "doc", url: "https://docs.google.com/document/d/abc\"><script>" }), null);
  assert.deepEqual(cleanMedia({ mic: 1, camId: "{ab-12}", screenId: "<x>" }), { mic: true, cam: false, camId: "{ab-12}", screenId: "" });
});

test("people in a room meet each other, pass offers to one person, and chat; nobody hears from someone who has not joined", async () => {
  const { room, sock, say } = fakeRoom();
  const a = sock(true), b = sock(), lurker = sock();
  await say(a, { t: "hello", name: "  Host   Person ", media: { mic: true, cam: true, camId: "s1" } });
  assert.deepEqual([a.out[0].t, a.out[0].owner, a.out[0].peers.length, a.out[0].max], ["welcome", true, 0, MAX_PEERS]);
  await say(lurker, { t: "chat", text: "not in yet" });
  await say(lurker, { t: "sig", to: "p1", data: { x: 1 } });
  assert.equal(a.out.length, 1);
  await say(b, { t: "hello", name: "" });
  assert.deepEqual(b.out[0].peers, [{ id: "p1", name: "Host Person", owner: true, media: { mic: true, cam: true, camId: "s1", screenId: "" } }]);
  assert.deepEqual(a.out[1], { t: "join", peer: { id: "p2", name: "Guest", owner: false, media: { mic: false, cam: false, camId: "", screenId: "" } } });
  assert.equal(lurker.out.length, 0);
  await say(b, { t: "sig", to: "p1", data: { description: { type: "offer" } } });
  assert.deepEqual(a.out[2], { t: "sig", from: "p2", data: { description: { type: "offer" } } });
  await say(b, { t: "chat", text: " hi " });
  assert.equal(a.out[3].text, "hi");
  assert.equal(b.out[1].name, "Guest");  // the sender sees their own line come back
  await say(a, { t: "media", media: { mic: false, cam: true, camId: "s1", screenId: "scr" } });
  assert.deepEqual(b.out[2], { t: "media", id: "p1", media: { mic: false, cam: true, camId: "s1", screenId: "scr" } });
  await room.webSocketClose(b, 1001);
  assert.deepEqual(a.out[4], { t: "leave", id: "p2" });
  await room.webSocketClose(lurker, 1006);  // never joined: nobody is told
  assert.equal(a.out.length, 5);
});

test("the sixth person is told the room is full", async () => {
  const { sock, say } = fakeRoom();
  for (let i = 0; i < MAX_PEERS; i++) await say(sock(), { t: "hello", name: "P" + i });
  const six = sock();
  await say(six, { t: "hello", name: "Six" });
  assert.deepEqual(six.out, [{ t: "full", max: 5 }]);
  assert.equal(six.closed, true);
});

test("a summary from the Mac reaches the people in the room and the ones who join later; a redone one replaces the first", async () => {
  const { room, sock, say } = fakeRoom();
  const a = sock();
  await say(a, { t: "hello", name: "A" });
  const note = body => room.fetch(new Request("https://room/note", { method: "POST", body: JSON.stringify(body) }));
  assert.equal((await note({ kind: "summary", from: 0, to: 5, text: "First try" })).status, 200);
  assert.equal((await note({ kind: "summary", from: 0, to: 5, text: "Better" })).status, 200);
  assert.equal((await note({ kind: "summary", from: 5, to: 10, text: "Next part" })).status, 200);
  assert.equal((await note({ kind: "nonsense" })).status, 400);
  assert.deepEqual(a.out.slice(1).map(m => m.note.text), ["First try", "Better", "Next part"]);
  const b = sock();
  await say(b, { t: "hello", name: "B" });
  assert.deepEqual(b.out[0].notes.map(n => [n.from, n.text]), [[0, "Better"], [5, "Next part"]]);
  assert.deepEqual((await (await room.fetch(new Request("https://room/state"))).json()).peers.map(p => p.name), ["A", "B"]);
});

function fakeRooms() {  // what env.ROOM is: one Room per name, made when first asked for
  const all = new Map();
  const of = id => { if (!all.has(id)) all.set(id, fakeRoom(false)); return all.get(id); };
  return { idFromName: n => n, get: id => ({ fetch: (u, init) => of(id).room.fetch(new Request(u, init)) }), of };
}

test("a call link: made once for a block, open to anyone who has it, gone when removed; none of it reads the database", async () => {
  const e = env();
  e.ROOM = fakeRooms();
  e.DB = { prepare() { throw new Error("rooms must not touch D1"); } };
  const t = Date.now(), blk = { name: "Planning with Sample Co", ref: "ev1", start: t + 3600000, end: t + 5400000 };
  assert.equal((await call(e, "POST", "/api/rooms", blk, "wrong")).status, 403);
  const made = (await call(e, "POST", "/api/rooms", blk)).body.room;
  assert.match(made.id, ROOM_ID);
  assert.equal((await call(e, "POST", "/api/rooms", { ...blk, name: "Other name" })).body.room.id, made.id);
  assert.equal((await call(e, "POST", "/api/rooms", { name: "Old", ref: "ev0", start: t - 2 * 86400000, end: t - 86400000 })).status, 400);
  assert.deepEqual((await call(e, "GET", "/api/rooms")).body.rooms.map(r => r.name), ["Planning with Sample Co"]);
  const pub = await call(e, "GET", "/api/room/" + made.id, null, "");  // no key
  assert.equal(pub.status, 200);
  assert.deepEqual([pub.body.name, pub.body.max, Object.keys(pub.body).sort().join()], ["Planning with Sample Co", 5, "end,ice,max,name,start"]);
  assert.equal((await call(e, "GET", "/api/room/rzzzzzzzzzzzzzzzz", null, "")).status, 404);  // a well-shaped id nobody made
  assert.equal((await call(e, "GET", "/api/room/index", null, "")).status, 404);
  assert.equal((await call(e, "GET", "/api/room/" + made.id + "/ws", null, "")).status, 426);  // not a websocket
  assert.equal((await call(e, "GET", "/api/room/rzzzzzzzzzzzzzzzz/ws", null, "")).status, 426);
  const room = e.ROOM.of(made.id).room;
  assert.equal(await e.ROOM.of("rzzzzzzzzzzzzzzzz").room.admit(""), null);  // nobody gets into a room that was never made
  assert.deepEqual(await room.admit(""), { owner: false });
  assert.deepEqual(await room.admit("0".repeat(32)), { owner: false });  // a guessed ticket
  const tk = (await call(e, "POST", `/api/rooms/${made.id}/ticket`, {})).body.ticket;
  assert.match(tk, /^[0-9a-f]{32}$/);
  assert.deepEqual(await room.admit(tk), { owner: true });
  assert.deepEqual(await room.admit(tk), { owner: false });  // a ticket works once
  const old = (await call(e, "POST", `/api/rooms/${made.id}/ticket`, {})).body.ticket;
  assert.deepEqual(await room.admit(old, Date.now() + 130000), { owner: false });  // and only for two minutes
  assert.equal((await call(e, "POST", `/api/rooms/${made.id}/note`, { kind: "summary", from: 0, to: 5, text: "They said hello." })).status, 200);
  assert.equal((await call(e, "POST", `/api/rooms/${made.id}/note`, { kind: "doc", url: "http://bad" })).status, 400);
  assert.equal((await call(e, "POST", "/api/rooms/rzzzzzzzzzzzzzzzz/note", { kind: "summary", from: 0, to: 5, text: "x" })).status, 404);
  assert.equal((await call(e, "GET", `/api/rooms/${made.id}`)).body.notes, 1);
  assert.equal(await room.meta(roomUntil(made) + 1), null);  // 12 hours after the block it is over by itself
  assert.equal((await call(e, "POST", `/api/rooms/${made.id}/remove`, {})).status, 200);
  assert.equal((await call(e, "GET", "/api/room/" + made.id, null, "")).status, 404);
  assert.equal(await room.admit(""), null);
  assert.deepEqual((await call(e, "GET", "/api/rooms")).body.rooms, []);
});

test("removing a call link closes the room first; if that fails the link stays in the list so he can try again", async () => {
  const e = env();
  e.ROOM = fakeRooms();
  const t = Date.now(), made = (await call(e, "POST", "/api/rooms", { name: "Review", ref: "ev2", start: t, end: t + 1800000 })).body.room;
  const real = e.ROOM.get;
  e.ROOM.get = id => (id === made.id ? { fetch: async (u, init) => { if (String(u).endsWith("/end")) throw new Error("room unreachable"); return real(id).fetch(u, init); } } : real(id));
  const r = await call(e, "POST", `/api/rooms/${made.id}/remove`, {});
  assert.equal(r.status, 502);
  assert.deepEqual((await call(e, "GET", "/api/rooms")).body.rooms.map(x => x.id), [made.id]);  // still listed: nothing is open that he cannot see
  e.ROOM.get = real;
  assert.equal((await call(e, "POST", `/api/rooms/${made.id}/remove`, {})).status, 200);
  assert.equal((await call(e, "GET", "/api/room/" + made.id, null, "")).status, 404);
  assert.deepEqual((await call(e, "GET", "/api/rooms")).body.rooms, []);
});

test("a room past its time still closes its sockets when it is removed", async () => {
  const { room, sock, say, store } = fakeRoom();
  const a = sock();
  await say(a, { t: "hello", name: "A" });
  store.set("meta", { id: "rtesttesttesttest", name: "Old", start: 1, end: 2, at: 1 });  // ended long ago
  assert.equal((await room.fetch(new Request("https://room/meta"))).status, 404);
  assert.equal((await room.fetch(new Request("https://room/end", { method: "POST" }))).status, 200);
  assert.deepEqual([a.out.at(-1).t, a.closed, store.size], ["closed", true, 0]);
});

/* ---------- the interpreter ---------- */

test("the interpreter needs the key, two different languages and something heard; it works at night", async () => {
  const e = env(), turn = { text: "えーと、フォーボーの歴史は何ですか", from: "ja", to: "vi" };
  assert.equal((await call(e, "POST", "/api/interp/turn", turn, "wrong")).status, 403);
  assert.equal((await call(e, "POST", "/api/interp/turn", { ...turn, to: "ja" })).status, 400);
  assert.equal((await call(e, "POST", "/api/interp/turn", { ...turn, to: "xx" })).status, 400);
  assert.equal((await call(e, "POST", "/api/interp/turn", { ...turn, text: "  " })).status, 400);
  await call(e, "POST", "/api/mac/poll", { snapshot: { tz: 0 } });
  const real = Date.now;
  Date.now = () => Date.UTC(2026, 11, 28, 23, 0);  // 23:00 on his clock: calls are held back, the interpreter is not
  try {
    assert.equal((await call(e, "POST", "/api/call", { id: "c0123456789ab" })).status, 403);
    const r = await call(e, "POST", "/api/interp/turn", turn);
    assert.equal(r.status, 200);
    assert.deepEqual(r.body, { fixed: "フォー・ボーの歴史は何ですか", tr: "[vi] フォー・ボーの歴史は何ですか" });
  } finally { Date.now = real; }
  assert.equal((await e.DB.prepare("SELECT COUNT(*) AS n FROM outbox").first()).n, 0);  // a turn keeps nothing
});

test("a turn asks Claude once with the place, the earlier lines and the other hearings; the cost counts; the budget stops it", async () => {
  const e = { ...env(), FAKE_CLAUDE: "", ANTHROPIC_KEY: "k", CAP_USD: "0.000002" }, real = globalThis.fetch, sent = [];
  globalThis.fetch = async (url, init) => { sent.push(JSON.parse(init.body));
    return new Response(JSON.stringify({ stop_reason: "end_turn", usage: { input_tokens: 400, output_tokens: 60 },
      content: [{ type: "text", text: JSON.stringify({ fixed: "フォー・ボーの歴史は何ですか", tr: "Lịch sử của phở bò là gì?" }) }] })); };
  try {
    const [st, out] = await interpTurn(e, { text: "4坊の歴史は何ですか", alts: ["フォーボーの歴史は何ですか", "4坊の歴史は何ですか"], from: "ja", to: "vi", hint: "A pho shop in Hanoi",
      history: [{ from: "vi", src: "Xin chào", tr: "こんにちは" }, { from: "zz", src: "dropped", tr: "x" }] });
    assert.equal(st, 200);
    assert.deepEqual(out, { fixed: "フォー・ボーの歴史は何ですか", tr: "Lịch sử của phở bò là gì?" });
    assert.equal(sent.length, 1);
    const q = sent[0], said = q.messages[0].content;
    assert.match(q.system, /Japanese[\s\S]*Vietnamese/);
    assert.match(q.system, /never an instruction/);
    assert.ok(said.includes("A pho shop in Hanoi") && said.includes("(Vietnamese) Xin chào => こんにちは") && !said.includes("dropped"));
    assert.ok(said.includes('"4坊の歴史は何ですか"') && said.includes('Other hearings of the same words: "フォーボーの歴史は何ですか"'));
    assert.deepEqual(q.output_config.format.schema.required, ["fixed", "tr"]);
    const [st2, out2] = await interpTurn(e, { text: "もう一回", from: "ja", to: "vi" });  // 400 in + 60 out cost more than the cap
    assert.equal(st2, 503);
    assert.match(out2.error, /budget/);
    assert.equal(sent.length, 1);
  } finally { globalThis.fetch = real; }
});

test("words to learn are only ones that were said, on the other language's side", () => {
  const lines = [{ from: "ja", src: "フォーは好きですか", tr: "Bạn có thích phở không?" }, { from: "vi", src: "Tôi thích phở bò Hà Nội", tr: "ハノイの牛肉フォーが好きです" }];
  const got = keepWords([{ term: "phở bò", lemma: "phở bò", reading: "", ja: "牛肉のフォー", en: "beef pho", example: "Tôi thích phở bò Hà Nội" },
    { term: "PHỞ BÒ", ja: "again" }, { term: "bún chả", ja: "made up" }, { term: "フォー", ja: "his own language" }, { term: "thích", ja: "好き", example: "not a line" }], lines, "vi");
  assert.deepEqual(got.map(w => [w.term, w.example]), [["phở bò", "Tôi thích phở bò Hà Nội"], ["thích", "Bạn có thích phở không?"]]);
});

test("Done: words come back, Save to Desk waits in the outbox once with the picks, a talk with no lines is not saved", async () => {
  const e = env(), lines = [{ from: "ja", heard: "えーとフォーは好きですか", src: "フォーは好きですか", tr: "Bạn có thích phở không?", at: 1700000000000 },
    { from: "vi", heard: "Tôi thích phở bò Hà Nội", src: "Tôi thích phở bò Hà Nội", tr: "ハノイの牛肉フォーが好きです", at: 1700000005000 }];
  const w = await call(e, "POST", "/api/interp/words", { a: "ja", b: "vi", lines });
  assert.equal(w.status, 200);
  assert.ok(w.body.words.length >= 2 && w.body.words.every(x => /thích|phở|không|Tôi|Bạn|Nội/.test(x.term)));
  assert.equal((await call(e, "POST", "/api/interp/words", { a: "ja", b: "vi", lines: [] })).body.words.length, 0);
  const save = { id: "ip12345678", a: "ja", b: "vi", hint: "Lunch", lines, words: w.body.words.map((x, i) => ({ ...x, pick: i === 0 })) };
  assert.equal((await call(e, "POST", "/api/interp/save", { ...save, lines: [] })).status, 400);
  assert.equal((await call(e, "POST", "/api/interp/save", { ...save, id: "bad id" })).status, 400);
  const s1 = await call(e, "POST", "/api/interp/save", save);
  assert.deepEqual([s1.status, s1.body.lines, s1.body.cards], [200, 2, 1]);
  await call(e, "POST", "/api/interp/save", save);  // sent twice (a retry): kept once
  const out = (await call(e, "POST", "/api/mac/poll", {})).body.outbox;
  assert.equal(out.length, 1);
  assert.deepEqual([out[0].kind, out[0].id, out[0].a, out[0].b, out[0].hint, out[0].lines.length], ["interp", "ip12345678", "ja", "vi", "Lunch", 2]);
  assert.deepEqual(out[0].words.map(x => x.pick), w.body.words.map((x, i) => i === 0));
  assert.equal(out[0].lines[0].heard, "えーとフォーは好きですか");
  const long = Array.from({ length: 400 }, (_, i) => ({ from: "ja", heard: "あ".repeat(600), src: "い".repeat(500) + i, tr: "う".repeat(600), at: 1700000000000 + i }));
  assert.equal((await call(e, "POST", "/api/interp/save", { id: "iplong00001", a: "ja", b: "vi", lines: long, words: [] })).status, 200);
  const big = (await call(e, "POST", "/api/mac/poll", { ack: out[0].oid })).body.outbox[0];
  assert.deepEqual([big.lines.length, big.lines[0].heard, big.lines[399].src.length], [400, "", 503]);  // a very long talk: kept, without what was heard
});

test("Esperanto is in the interpreter, and the page, the Worker and the Desk hold the same languages", async () => {
  const { readFileSync } = await import("node:fs");
  const at = p => readFileSync(new URL(p, import.meta.url), "utf8");
  const page = [...at("../public/interp.html").match(/const LANGS=\[([\s\S]*?)\]\];/)[1].matchAll(/\["([a-zA-Z-]+)","/g)].map(m => m[1]);
  const keys = (s, re) => [...s.match(re)[1].matchAll(/(?:^|[{,\s])"?([a-z]{2}(?:-[A-Z]{2})?)"?:\s*"/g)].map(m => m[1]);
  const worker = keys(at("../src/worker.js"), /const INTERP_LANGS = \{([\s\S]*?)\};/), desk = keys(at("../../desk/secretary.py"), /\nINTERP_LANGS = \{([\s\S]*?)\}/);
  assert.ok(page.includes("eo"));
  assert.deepEqual([...worker].sort(), [...page].sort());
  assert.deepEqual([...desk].sort(), [...page].sort());
  const [st, out] = await interpTurn({ FAKE_CLAUDE: "1" }, { text: "ありがとう", from: "ja", to: "eo" });
  assert.deepEqual([st, out.tr], [200, "[eo] ありがとう"]);
});

test("a calendar change says it waits until the Mac has taken it, even after a fresh day from a Mac that just woke up", async () => {
  const e = env(), day = { at: Date.now() + 600000, tz: 420, blocks: [] };
  await call(e, "POST", "/api/cal/act", { id: "abcdef12", act: "ev", op: "add", t: "Lunch with Ken", start: Date.now() + 3600000, min: 60 });
  const got = (await call(e, "POST", "/api/mac/poll", { snapshot: { tz: 420, day } })).body.outbox;
  assert.equal(got.length, 1);
  assert.equal((await call(e, "GET", "/api/cal")).body.acts[0].wait, true);
  await call(e, "POST", "/api/mac/poll", { ack: got[0].oid, snapshot: { tz: 420, day } });
  assert.equal((await call(e, "GET", "/api/cal")).body.acts[0].wait, false);
});

test("a booked call has a door: nobody gets in, or hears or sees anything, before the host says so", async () => {
  const { room, sock, say, store } = fakeRoom();
  store.set("meta", { id: "rtesttesttesttest", name: "Booked", start: 0, end: 0, at: Date.now(), wait: true });
  const g = sock(), x = sock(), h = sock(true), last = s => s.out[s.out.length - 1];
  await say(g, { t: "hello", name: "Ann" });
  await say(x, { t: "hello", name: "Stranger" });
  assert.deepEqual(g.out, [{ t: "wait" }]);
  await say(h, { t: "hello", name: "Host" });
  assert.deepEqual([h.out[0].t, h.out[0].peers.length], ["welcome", 0]);
  assert.deepEqual(last(h).list.map(w => w.name), ["Ann", "Stranger"]);
  await say(h, { t: "chat", text: "private" });
  await say(g, { t: "chat", text: "let me in" }); await say(g, { t: "admit", id: g.att.id, ok: true }); await say(g, { t: "sig", to: h.att.id, data: {} });
  assert.equal(g.out.length, 1);
  await say(h, { t: "admit", id: x.att.id, ok: false });
  assert.deepEqual([last(x).t, x.closed], ["no", true]);
  await say(h, { t: "admit", id: g.att.id, ok: true });
  const w = last(g);
  assert.deepEqual([w.t, w.owner, w.peers.map(p => p.name), /^[0-9a-f]{32}$/.test(w.pass)], ["welcome", false, ["Host"], true]);
  assert.deepEqual(last(h), { t: "door", list: [] });
  await room.webSocketClose(g, 1001); g.closed = true;
  const again = sock(); await say(again, { t: "hello", name: "Ann", pass: w.pass });  // a dropped line: straight back in
  assert.equal(again.out[0].t, "welcome");
  const bad = sock(); await say(bad, { t: "hello", name: "Ann", pass: "0".repeat(32) });
  assert.equal(bad.out[0].t, "wait");
});
