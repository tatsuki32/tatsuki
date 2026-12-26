import test from "node:test";
import assert from "node:assert/strict";
import { Room } from "../src/room.js";
import { cleanAsk } from "../src/joseph.js";

function fakeRoom(env = { FAKE_CLAUDE: "1" }) {
  const socks = [], store = new Map([["meta", { id: "rtesttesttesttest", name: "Planning", start: 0, end: 0, at: Date.now() }]]);
  const ctx = { getWebSockets: () => socks.filter(s => !s.closed), acceptWebSocket: s => socks.push(s),
    storage: { get: async k => store.get(k), put: async (k, v) => { store.set(k, v); }, delete: async ks => { for (const k of [].concat(ks)) store.delete(k); }, deleteAll: async () => store.clear() } };
  const room = new Room(ctx, env);
  const sock = (owner = false) => {
    const s = { out: [], closed: false, att: { id: "p" + (socks.length + 1), owner, name: "" },
      send(m) { this.out.push(JSON.parse(m)); }, close() { this.closed = true; },
      serializeAttachment(a) { this.att = JSON.parse(JSON.stringify(a)); }, deserializeAttachment() { return this.att; } };
    socks.push(s);
    return s;
  };
  const say = (s, m) => room.webSocketMessage(s, JSON.stringify(m));
  return { room, sock, say, store };
}

test("a question for Joseph is cleaned: one line, a few chat lines, nothing empty", () => {
  assert.equal(cleanAsk({ text: "   " }), null);
  const q = cleanAsk({ text: " what   did we decide? ", chat: [{ n: "Mika", t: " the price " }, { n: "x", t: "" }], lang: "ja<>" });
  assert.deepEqual(q, { text: "what did we decide?", chat: [{ n: "Mika", t: "the price", s: false }], lang: "ja", cal: false, spoken: false });
});

test("only the host can ask Joseph; everyone sees the thinking and the answer", async () => {
  const { sock, say } = fakeRoom();
  const host = sock(true), guest = sock();
  await say(host, { t: "hello", name: "Tatsuki" });
  await say(guest, { t: "hello", name: "Mika" });
  await say(guest, { t: "ask", text: "summary please" });
  assert.ok(!guest.out.some(m => m.t === "joseph"));
  await say(host, { t: "ask", text: "summary please", chat: [{ n: "Mika", t: "hi" }], lang: "en" });
  const seen = guest.out.filter(m => m.t === "joseph");
  assert.deepEqual(seen.map(m => m.state), ["thinking", "say"]);
  assert.equal(seen[0].by, "Tatsuki");
  assert.equal(seen[1].text, "[Joseph] summary please");
});

test("the host's recording pieces are kept, listed, read back and forgotten; a guest can't send any", async () => {
  const { room, sock, say, store } = fakeRoom();
  const host = sock(true), guest = sock();
  await say(host, { t: "hello", name: "Tatsuki" });
  await say(guest, { t: "hello", name: "Mika" });
  await say(guest, { t: "rec", id: "abcdefgh12", seq: 0, b64: "AAAA" });
  assert.equal(store.get("recs"), undefined);
  await say(host, { t: "rec", id: "abcdefgh12", seq: 0, b64: "QUJD", mime: "audio/webm;codecs=opus", people: 2 });
  await say(host, { t: "rec", id: "abcdefgh12", seq: 1, b64: "REVG", final: true });
  assert.deepEqual(host.out.filter(m => m.t === "recok").map(m => m.seq), [0, 1]);
  const list = await (await room.fetch(new Request("https://room/recs"))).json();
  assert.equal(list.recs[0].n, 2);
  assert.equal(list.recs[0].done, true);
  assert.equal(list.recs[0].people, 2);
  assert.equal((await (await room.fetch(new Request("https://room/rec?id=abcdefgh12&seq=1"))).json()).b64, "REVG");
  await room.fetch(new Request("https://room/recdone", { method: "POST", body: JSON.stringify({ id: "abcdefgh12" }) }));
  assert.equal(store.has("rec:abcdefgh12:0"), false);
  assert.deepEqual(store.get("recs"), []);
});

test("recording pieces are wiped a day after the link closes, and none are taken once it has closed", async () => {
  const { room, sock, say, store } = fakeRoom();
  let alarm = 0; room.ctx.storage.setAlarm = async t => { alarm = t; }; room.ctx.storage.getAlarm = async () => alarm;
  const host = sock(true);
  await say(host, { t: "hello", name: "Tatsuki" });
  await say(host, { t: "rec", id: "abcdefgh12", seq: 0, b64: "QUJD" });
  assert.ok(alarm > Date.now() + 86400000);
  await room.alarm();
  assert.equal(store.has("rec:abcdefgh12:0"), false);
  assert.equal(store.has("recs"), false);
  store.set("meta", { id: "rtesttesttesttest", name: "Old", start: 0, end: Date.now() - 48 * 3600000, at: 0 });
  await say(host, { t: "rec", id: "abcdefgh13", seq: 0, b64: "QUJD" });
  assert.equal(store.has("rec:abcdefgh13:0"), false);
});

test("Joseph gets today's plan only when the host shared it", async () => {
  const { sock, say } = fakeRoom();
  const host = sock(true);
  await say(host, { t: "hello", name: "Tatsuki" });
  await say(host, { t: "ask", text: "what's next?" });
  await say(host, { t: "ask", text: "what's next?", cal: true });
  await say(host, { t: "ask", text: "tell everyone a joke", cal: true });
  assert.deepEqual(host.out.filter(m => m.t === "joseph" && m.state === "say").map(m => m.text), ["[Joseph] what's next?", "[Joseph] what's next? +plan", "[Joseph] tell everyone a joke"]);
  assert.equal(cleanAsk({ text: "x", cal: "yes" }).cal, false);
});

test("Joseph's plan holds only today's all-day items, labelled", async () => {
  const { todayForJoseph } = await import("../src/worker.js");
  const tz = 420, t = Date.parse("2026-12-26T05:00:00Z");
  const d0 = Date.parse("2026-12-26T00:00:00Z") - tz * 60000;
  const store = { snapshot: JSON.stringify({ day: { tz, blocks: [], pool: [], allDay: [
    { t: "Play day", s: d0, e: d0 + 864e5, k: "off" }, { t: "Replies", s: d0, e: d0 + 864e5, k: "todo" },
    { t: "Tomorrow trip", s: d0 + 864e5, e: d0 + 2 * 864e5 }] } }) };
  const env = { DB: { prepare: () => ({ bind: k => ({ first: async () => store[k] ? { v: store[k] } : null }) }) } };
  const out = await todayForJoseph(env, t);
  assert.match(out, /day off: Play day/);
  assert.match(out, /to do: Replies/);
  assert.doesNotMatch(out, /Tomorrow trip/);
});
