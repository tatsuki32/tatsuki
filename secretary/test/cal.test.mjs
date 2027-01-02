// node --test secretary/test/*.mjs — the Calendar's own store. Made-up data only.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { DatabaseSync } from "node:sqlite";
import { api, Cal, bookingCall, snapNow } from "../src/worker.js";
import { Room } from "../src/room.js";
import { times, toLocal, toUtc, dateMs } from "../src/calrule.js";
import { fromGoogle, expand, splitRef } from "../src/cal.js";
import { kindOf, iconOf, roleOf, checkOf } from "../src/calkind.js";

function d1() {
  const db = new DatabaseSync(":memory:");
  db.exec(readFileSync(new URL("../schema.sql", import.meta.url), "utf8"));
  const stmt = (sql, args = []) => ({ bind: (...a) => stmt(sql, a), first: async () => db.prepare(sql).get(...args) ?? null,
    all: async () => ({ results: db.prepare(sql).all(...args) }), run: async () => ({ meta: { changes: Number(db.prepare(sql).run(...args).changes) } }) });
  return { prepare: sql => stmt(sql), batch: async l => Promise.all(l.map(s => s.run())) };
}
const store = () => { const m = new Map(); let a = null; return { get: async k => structuredClone(m.get(k)), put: async (k, v) => void m.set(k, structuredClone(v)), delete: async k => [k].flat().forEach(x => m.delete(x)), deleteAll: async () => m.clear(),
  setAlarm: async t => { a = t; }, getAlarm: async () => a, deleteAlarm: async () => { a = null; }, m }; };
function space(make) { const all = new Map(); return { idFromName: n => n, get: n => { if (!all.has(n)) all.set(n, make()); const o = all.get(n); return { fetch: (u, i) => o.fetch(u instanceof Request ? u : new Request(u, i)) }; }, all }; }
function env(google = {}) {
  const e = { DB: d1(), SYNC_KEY: "k", g: { google: [], zen: [], ...google } };
  e.TANY = { googleEvents: async src => { if (e.g[src] instanceof Error) throw e.g[src]; return structuredClone(e.g[src]); } };
  e.CAL = space(() => new Cal({ storage: store() }, e));
  e.ROOM = space(() => new Room({ storage: store(), getWebSockets: () => [] }, e));
  return e;
}
const call = async (e, method, path, body, h = {}) => {
  const r = await api(new Request("https://x" + path, { method, headers: { "x-sync-key": "k", ...h }, body: body ? JSON.stringify(body) : undefined }), e, path.split("?")[0]);
  return { status: r.status, ...(await r.json()) };
};
const H = 3600000, D = 24 * H, HCM = "Asia/Ho_Chi_Minh";
const day0 = toUtc(Math.floor(toLocal(Date.now(), HCM) / D) * D, HCM), at = (d, h) => day0 + d * D + h * H;
const iso = t => new Date(t).toISOString();
const G = (id, t, s, e, x = {}) => ({ id, iCalUID: id + "@google.com", status: "confirmed", summary: t, start: { dateTime: iso(s), timeZone: HCM }, end: { dateTime: iso(e), timeZone: HCM }, ...x });
const live = async e => { const r = await call(e, "POST", "/api/cal/home", { op: "live", on: true }); assert.equal(r.ok, true, JSON.stringify(r)); await call(e, "GET", "/api/cal", null, { "x-tz": HCM }); };
const view = async e => (await call(e, "GET", "/api/cal/range")).events;
let n = 0; const act = (e, a) => call(e, "POST", "/api/cal/act", { act: "ev", id: "act" + String(++n).padStart(5, "0"), tz: HCM, ...a });

test("repeats: daily, weekdays, nth weekday, the 31st, COUNT, UNTIL, every other week", () => {
  const L = (s, h = 9) => dateMs(s) + h * H, f = (s, r, lo, hi) => times(L(s), r, "UTC", dateMs(lo), dateMs(hi)).map(x => new Date(x).toISOString().slice(0, 10));
  assert.deepEqual(f("2027-01-01", "RRULE:FREQ=DAILY;INTERVAL=2", "2027-01-04", "2027-01-08"), ["2027-01-05", "2027-01-07"]);
  assert.deepEqual(f("2027-01-01", "RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR", "2027-01-01", "2027-01-06"), ["2027-01-01", "2027-01-04", "2027-01-05"]);
  assert.deepEqual(f("2027-01-04", "RRULE:FREQ=MONTHLY;BYDAY=1MO", "2027-01-01", "2027-04-01"), ["2027-01-04", "2027-02-01", "2027-03-01"]);
  assert.deepEqual(f("2027-01-29", "RRULE:FREQ=MONTHLY;BYDAY=-1FR", "2027-01-01", "2027-03-01"), ["2027-01-29", "2027-02-26"]);
  assert.deepEqual(f("2027-01-31", "RRULE:FREQ=MONTHLY", "2027-01-01", "2027-06-01"), ["2027-01-31", "2027-03-31", "2027-05-31"]);
  assert.deepEqual(f("2027-01-01", "RRULE:FREQ=DAILY;COUNT=3", "2027-01-02", "2027-02-01"), ["2027-01-02", "2027-01-03"]);
  assert.deepEqual(f("2027-01-01", "RRULE:FREQ=DAILY;UNTIL=20270103T235959Z", "2026-12-01", "2027-02-01"), ["2027-01-01", "2027-01-02", "2027-01-03"]);
  assert.deepEqual(f("2027-01-05", "RRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=TU,TH", "2027-01-01", "2027-01-25"), ["2027-01-05", "2027-01-07", "2027-01-19", "2027-01-21"]);
  assert.deepEqual(f("2020-02-29", "RRULE:FREQ=YEARLY", "2024-01-01", "2029-01-01"), ["2024-02-29", "2028-02-29"]);
});

test("9:00 in Berlin stays 9:00 when summer time begins", () => {
  const tz = "Europe/Berlin", s = Date.parse("2027-03-26T08:00:00Z");  // 9:00 CET
  const r = expand([{ id: "a", src: "own", uid: "a", t: "x", s, len: H, tz, rr: "RRULE:FREQ=DAILY" }], new Map(), s, s + 3.5 * D);
  assert.deepEqual(r.map(x => iso(x.s).slice(5, 16)), ["03-26T08:00", "03-27T08:00", "03-28T07:00", "03-29T07:00"]);
});

test("kinds and icons are the same as the Mac's", () => {
  const ts = ["Client call", "Sleep", "zzz", "📞 Evening contact", "Play day: no meetings", "Dinner (booked)", "返信タイム", "面接", "Money: check", "Plan the week", "Worry time", "Esperanto class", "CC meeting", "散歩", "試験 締切", "Bedtime reading"];
  const cases = ts.flatMap(t => [[false, false, true], [true, false, true], [false, true, true], [false, false, false]].map(c => [t, ...c]));
  const py = "import sys,json\nsys.path.insert(0,sys.argv[1])\nimport secretary as s\nout=[]\nfor t,m,p,mi in json.loads(sys.argv[2]):\n k=s.cal_kind(t,m,p,mi)\n out.append([k,s.cal_icon(t,k,m,p),s.cal_role(t,m,p),s.cal_check(t,k,m,p,mi)])\nprint(json.dumps(out))";
  const want = JSON.parse(execFileSync("python3", ["-c", py, new URL("../../desk", import.meta.url).pathname, JSON.stringify(cases)], { env: { ...process.env, SECRETARY_DIR: "/tmp/none" } }));
  cases.forEach(([t, m, p, mi], i) => { const k = kindOf(t, m, p, mi); assert.deepEqual([k, iconOf(t, k, m, p), roleOf(t, m, p), checkOf(t, k, m, p, mi)], want[i], t + " " + [m, p, mi]); });
});

test("an event he adds is there at once with the Mac asleep, and sending it twice makes one", async () => {
  const e = env(); await live(e);
  const a = { act: "ev", id: "addone1", op: "add", t: "Dentist", start: at(1, 9), min: 30, tz: HCM };
  assert.equal((await call(e, "POST", "/api/cal/act", a)).ok, true);
  await call(e, "POST", "/api/cal/act", a);
  const v = await view(e);
  assert.deepEqual(v.map(x => [x.t, x.s, x.src, !!x.chk]), [["Dentist", at(1, 9), "own", false]]);
  const g = await call(e, "GET", "/api/cal");
  assert.equal(g.acts.length, 0); assert.ok(g.rangeAt > 0);
  assert.equal((await call(e, "POST", "/api/mac/poll", {})).outbox.length, 0);  // nothing for the Mac to write into Google
});

test("Google and the university are read; what he changes here is never undone by the next import", async () => {
  const e = env({ google: [G("g1", "Lunch with Ken", at(1, 12), at(1, 13)), G("g2", "Talk", at(2, 9), at(2, 10), { organizer: { email: "x@y.z" }, attendees: [{ self: true, responseStatus: "accepted" }, { email: "x@y.z" }] })],
    zen: [G("z1", "CC面談", at(3, 12.5), at(3, 13))] });
  await live(e);
  let v = await view(e); const ref = t => v.find(x => x.t === t).ref;
  assert.deepEqual(v.map(x => x.src), ["google", "google", "zen"]);
  await act(e, { op: "del", ref: ref("Lunch with Ken") });
  await act(e, { op: "edit", ref: ref("Talk"), t: "Talk", start: at(2, 15), min: 90 });
  e.g.google[1].summary = "Talk (room 5)";  // the title was not his change: Google's new one shows
  e.g.google[1].start.dateTime = iso(at(2, 8));
  await call(e, "POST", "/api/cal/home", { op: "import" });
  v = await view(e);
  assert.deepEqual(v.map(x => [x.t, x.s, x.e]), [["Talk (room 5)", at(2, 15), at(2, 16.5)], ["CC面談", at(3, 12.5), at(3, 13)]]);
  const id = (await call(e, "GET", "/api/cal/export")).events[0];
  assert.equal(id.mine, true);
});

test("one of a series and all of a series; a changed one in Google; a day he deleted stays deleted after 'all' moves", async () => {
  const e = env({ google: [G("s1", "Class", at(0, 10), at(0, 11), { recurrence: ["RRULE:FREQ=DAILY;COUNT=5"] }),
    { ...G("s1_x", "Class moved", at(1, 14), at(1, 15)), iCalUID: "s1@google.com", recurringEventId: "s1", originalStartTime: { dateTime: iso(at(1, 10)) } },
    { id: "s1_y", iCalUID: "s1@google.com", status: "cancelled", recurringEventId: "s1", originalStartTime: { dateTime: iso(at(2, 10)) } }] });
  await live(e);
  let v = await view(e);
  assert.deepEqual(v.map(x => [x.t, x.s]), [["Class", at(0, 10)], ["Class moved", at(1, 14)], ["Class", at(3, 10)], ["Class", at(4, 10)]]);
  await act(e, { op: "del", ref: v[2].ref });
  await act(e, { op: "edit", ref: v[0].ref, t: "Class B", start: at(0, 16), min: 30, all: true });
  v = await view(e);
  assert.deepEqual(v.map(x => [x.t, x.s, x.e - x.s]), [["Class B", at(0, 16), H / 2], ["Class B", at(1, 16), H / 2], ["Class B", at(4, 16), H / 2]]);
  await act(e, { op: "del", ref: v[0].ref, all: true });
  assert.equal((await view(e)).length, 0);
});

test("his own repeating event: add, move one, make one repeat", async () => {
  const e = env(); await live(e);
  await act(e, { op: "add", t: "Run", start: at(1, 6), min: 30, rep: "daily" });
  let v = (await view(e)).slice(0, 3);
  await act(e, { op: "edit", ref: v[1].ref, t: "", start: at(2, 7), min: 30 });
  v = (await view(e)).slice(0, 3);
  assert.deepEqual(v.map(x => x.s), [at(1, 6), at(2, 7), at(3, 6)]);
  await act(e, { op: "add", t: "Call Ann", start: at(1, 20), min: 15 });
  await act(e, { op: "edit", ref: (await view(e)).find(x => x.t === "Call Ann").ref, t: "Call Ann", start: at(1, 20), min: 15, rep: "weekly" });
  assert.deepEqual((await view(e)).filter(x => x.t === "Call Ann").slice(0, 2).map(x => x.s), [at(1, 20), at(8, 20)]);
});

test("whole days keep their date in any time zone", async () => {
  const e = env({ google: [{ id: "h", iCalUID: "h@google.com", summary: "Stay", start: { date: "2027-01-10" }, end: { date: "2027-01-12" } }] });
  await live(e);
  await act(e, { op: "add", t: "Trip", start: toUtc(dateMs("2027-01-20"), HCM), min: 1440, ad: true });
  assert.deepEqual((await view(e)).map(x => [x.t, x.sd, x.days]), [["Stay", "2027-01-10", 2], ["Trip", "2027-01-20", 1]]);
});

test("Google not answering keeps what was read, and the switch waits for a first good read", async () => {
  const e = env({ google: [G("g1", "A", at(1, 9), at(1, 10))], zen: new Error("GOOGLE 404") });
  e.g.google = new Error("NOT_CONNECTED");
  assert.equal((await call(e, "POST", "/api/cal/home", { op: "live", on: true })).status, 409);
  e.g.google = [G("g1", "A", at(1, 9), at(1, 10))];
  await live(e);
  e.g.google = new Error("down");
  await call(e, "POST", "/api/cal/home", { op: "import" });
  assert.equal((await view(e)).length, 1);
  const h = await call(e, "GET", "/api/cal");
  assert.equal(h.home.imp.google.err, "down"); assert.ok(h.home.imp.google.ok > 0); assert.match(h.home.imp.zen.err, /404/);
  e.g.google = [];  // really gone in Google
  await call(e, "POST", "/api/cal/home", { op: "import" });
  assert.equal((await view(e)).length, 0);
});

test("the switch takes along what was still waiting for the Mac, and what was checked off", async () => {
  const e = env({ google: [G("g1", "Tidy", at(1, 9), at(1, 10))] });
  await act(e, { op: "add", t: "Waiting one", start: at(2, 9), min: 30 });
  await call(e, "POST", "/api/mac/poll", { range: { events: [{ ref: `event:g1@google.com_${at(1, 9) / 1000}`, t: "Tidy", s: at(1, 9), e: at(1, 10), k: "flex", done: true }] } });
  assert.equal((await call(e, "GET", "/api/cal")).home, undefined);  // the old way until the switch
  await live(e);
  assert.deepEqual((await view(e)).map(x => [x.t, !!x.done]), [["Tidy", true], ["Waiting one", false]]);
  assert.equal((await call(e, "POST", "/api/mac/poll", {})).outbox.length, 0);
});

test("the booking page: his busy times, a booking makes an event and a waiting room, cancelling removes both", async () => {
  const e = env({ google: [G("g1", "Secret lunch", at(1, 12), at(1, 13)), G("g2", "Free thing", at(1, 15), at(1, 16), { transparency: "transparent" })], zen: [G("z1", "Seminar", at(1, 17), at(1, 18))] });
  assert.equal(await bookingCall(e, "busy", { from: at(1, 0), to: at(2, 0) }), null);
  await live(e);
  const busy = await bookingCall(e, "busy", { from: at(1, 0), to: at(2, 0) });
  assert.deepEqual(busy.map(x => [x.s, x.e]), [[at(1, 12), at(1, 13)], [at(1, 17), at(1, 18)]]);
  assert.equal((await bookingCall(e, "book", { id: "bb", title: "Chat · Ann", start: at(1, 12.5), end: at(1, 13.5) })).error, "BUSY");
  const r = await bookingCall(e, "book", { id: "b1", title: "Chat · Ann", start: at(1, 9), end: at(1, 9.5), note: "hi", guests: [{ email: "ann@example.com", name: "Ann" }] });
  assert.match(r.url, /^https:\/\/secretary\.tany\.im\/j\/r/);
  let ev = (await view(e)).find(x => x.src === "book");
  assert.deepEqual([ev.t, ev.url, ev.k, ev.room], ["Chat · Ann", r.url, "fix", true]);
  const rooms = (await call(e, "GET", "/api/rooms")).rooms;
  assert.deepEqual(rooms.map(x => [x.ref, x.start]), [[ev.ref, ev.s]]);  // so the sheet shows "Your call room" with Join
  // moved to a time that overlaps the old one
  assert.equal((await bookingCall(e, "book", { id: "b2", title: "Chat · Ann", start: at(1, 9.25), end: at(1, 9.75), ignore: "b1" })).ok, true);
  await bookingCall(e, "unbook", { id: "b1", room: r.id.slice(4) });
  assert.equal((await view(e)).filter(x => x.src === "book").length, 1);
  assert.equal((await call(e, "GET", "/api/rooms")).rooms.length, 1);
});

test("alerts and meeting calls use the events kept here, not the Mac's old day", async () => {
  const e = env({ google: [G("m1", "Team sync", Date.now() + 2 * H, Date.now() + 3 * H, { hangoutLink: "https://meet.google.com/abc-defg-hij" })] });
  await call(e, "POST", "/api/mac/poll", { snapshot: { tz: 420, day: { tz: 420, blocks: [{ ref: "event:old_1", t: "Old", s: 1, e: 2, k: "fix" }, { ref: "task:t1", t: "Task", s: at(0, 9), e: at(0, 10), k: "flex" }] } } });
  await live(e);
  const s = await snapNow(e);
  assert.deepEqual(s.day.blocks.map(b => b.t), ["Task", "Team sync"]);
  assert.deepEqual(s.meetings.map(m => m.title), ["Team sync"]);
});

test("a backup from the cloud fills an empty place with everything, changes included", async () => {
  const e = env({ google: [G("g1", "A", at(1, 9), at(1, 10)), G("g2", "B", at(2, 9), at(2, 10))] }); await live(e);
  await act(e, { op: "add", t: "Mine", start: at(3, 9), min: 30 });
  await act(e, { op: "del", ref: (await view(e))[0].ref });
  const before = await view(e), full = await call(e, "GET", "/api/cal/backup");
  const days = (await call(e, "GET", "/api/cal/backups")).backups;
  assert.ok(days.length >= 1); assert.ok((await call(e, "GET", "/api/cal/backup?day=" + days[0].day)).backup.rows.length);
  const t = env(); await live(t);
  assert.equal((await call(t, "POST", "/api/cal/restore", { backup: full.backup })).ok, true);
  assert.deepEqual(await view(t), before);
  assert.equal((await call(t, "POST", "/api/cal/restore", { backup: { rows: 1 } })).status, 400);
});

test("a year of 200 series is worked out quickly", () => {
  const rows = Array.from({ length: 200 }, (_, i) => ({ id: "r" + i, src: "google", uid: "u" + i, t: "T", s: at(-300, 5 + i % 15), len: H, tz: i % 3 ? HCM : "Europe/Berlin", ...(i % 10 ? {} : { rr: "RRULE:FREQ=DAILY" }) }));
  const t = performance.now(), k = expand(rows, new Map(), at(-31, 0), at(366, 0)).length;
  assert.ok(k > 7000); console.log("expand ms", Math.round(performance.now() - t), k);
});

test("a whole day marked busy in his Google closes the day for bookings; one made here or at the university does not; an empty Google is not believed", async () => {
  const day = (id, n, x = {}) => ({ id, iCalUID: id + "@g", status: "confirmed", summary: id, start: { date: iso(at(n, 7)).slice(0, 10) }, end: { date: iso(at(n + 1, 7)).slice(0, 10) }, ...x });
  const e = env({ google: [day("trip", 1), day("free", 2, { transparency: "transparent" }), ...[1, 2, 3, 4, 5].map(i => G("m" + i, "M", at(5, i), at(5, i + 1)))], zen: [day("term", 3)] }); await live(e);
  await act(e, { op: "add", t: "Stay", start: at(4, 0), min: 1440, ad: true });
  assert.deepEqual((await bookingCall(e, "busy", { from: at(0, 0), to: at(5, 0) })).filter(x => x.ad).map(x => [x.t, x.s, x.e]), [["trip", at(1, 0), at(2, 0)]]);
  const n = (await view(e)).length;
  e.g.google = []; await call(e, "POST", "/api/cal/home", { op: "import" });
  assert.equal((await view(e)).length, n);
});

test("from the Mac: an event goes back to its first time, and the minutes' link is one line in its notes", async () => {
  const e = env({ google: [G("a", "Chat", at(1, 9), at(1, 10), { description: "Bring the plan" })] }); await live(e);
  const ref = (await view(e)).find(x => x.t === "Chat").ref, one = async () => (await view(e)).find(x => x.t === "Chat");
  await act(e, { op: "edit", ref, t: "", start: at(1, 15), min: 60 });
  assert.equal((await one()).s, at(1, 15));
  await act(e, { op: "back", ref });
  assert.equal((await one()).s, at(1, 9));
  for (const x of ["m1", "m2"]) assert.equal((await act(e, { op: "line", ref, line: `Minutes (Desk): http://localhost:4747/#minutes/${x}` })).ok, true);
  const note = (await call(e, "GET", "/api/cal/export")).events.find(x => x.t === "Chat").note;
  assert.equal(note, "Bring the plan\nMinutes (Desk): http://localhost:4747/#minutes/m2");
  assert.equal((await act(e, { op: "line", ref, line: "anything else" })).status, 400);
});

test("a task on a time: one he has, a new one (on the task list too), up to a year ahead, and off again", async () => {
  const e = env(); await live(e);
  const put = (a, id) => call(e, "POST", "/api/cal/act", { id, t: "Call the bank", min: 30, ...a });
  assert.equal((await put({ act: "slot", task: "tnew1", neu: true, plan: "2027-02-01", start: at(20, 9) }, "slotnew1")).ok, true);
  assert.equal((await put({ act: "slot", task: "tnew1", neu: true, plan: "2027-02-01", start: at(20, 9) }, "slotnew1")).ok, true);  // sent twice
  assert.equal((await put({ act: "slot", task: "told", start: at(1, 9) }, "slotold1")).ok, true);
  assert.equal((await put({ act: "unslot", task: "told" }, "unslot01")).ok, true);
  assert.equal((await put({ act: "slot", task: "x", start: at(500, 9) }, "slotfar1")).status, 400);
  const { results } = await e.DB.prepare("SELECT body FROM outbox ORDER BY id").all(), o = results.map(r => JSON.parse(r.body));
  assert.deepEqual(o.map(x => [x.kind, x.op || x.act]), [["task", "add"], ["cal", "slot"], ["cal", "slot"], ["cal", "unslot"]]);  // the task before its time
  assert.deepEqual(o[0].fields, { title: "Call the bank", plan: "2027-02-01", est: 30 });
  assert.equal((await call(e, "GET", "/api/tasks")).acts.length, 1);
});
