/* A call room: up to 5 people, joined with a link and a name (https://secretary.tany.im/j/<room>).
   This Durable Object only introduces the browsers to each other (WebRTC signalling over a WebSocket) and passes the chat
   and the notes (a summary of each 5 minutes, the link of the minutes doc). Sound and picture never come here: they go
   straight between the browsers. Nothing said in the chat is stored. The notes are kept with the room.
   A socket's attachment is who it is: {id, owner, name, media}. A socket with no name has not joined yet.
   Everything about a room lives in its own object's storage (what it is called and until when, the host's tickets, the notes),
   and the list of his rooms lives in one more object named "index": no D1, so a call never waits on the database.
   A room made for a booking has `wait` on: anyone may book, so a guest stands at the door (only the host sees the name) until the
   host lets them in. Once let in, a pass brings the same guest back after a dropped line without asking again.
   A room that was never made, or whose time is over, answers 404 to everyone. */
import { cleanAsk, josephReply, plain } from "./joseph.js";
import { iceFor, revokeTurn } from "./ice.js";
export const MAX_PEERS = 5;
export const ROOM_ID = /^r[a-hjkmnp-z2-9]{16}$/;
const WAIT_MAX = 10;  // people at the door at once
const NOTES_MAX = 40, ROOMS_MAX = 100, ASKS_PER_HOUR = 40;
/* the host's page records everyone's voice for the minutes: 30-second pieces, kept here until the Mac takes them */
const REC_ID = /^[a-z0-9]{8,24}$/, REC_PIECES = 720, REC_B64 = 700000;
const GONE = () => Response.json({ error: "This call link is not open any more." }, { status: 404 });
/* a link stops 12 hours after its block ends; one without an end, 7 days after it was made */
export const roomUntil = r => (r.end ? r.end + 12 * 3600000 : r.at + 7 * 86400000);
const clip = (s, n) => String(s ?? "").slice(0, n);
const line = (s, n) => clip(String(s ?? "").replace(/\s+/g, " ").trim(), n);
const sid = s => (/^[\w{}-]{1,64}$/.test(String(s ?? "")) ? String(s) : "");
const pid = () => "p" + [...crypto.getRandomValues(new Uint8Array(6))].map(b => b.toString(16).padStart(2, "0")).join("");

export function roomId() {
  const abc = "abcdefghjkmnpqrstuvwxyz23456789";
  let out = "";
  while (out.length < 16) for (const b of crypto.getRandomValues(new Uint8Array(32))) if (b < 248 && out.length < 16) out += abc[b % 31];
  return "r" + out;
}

/* what a browser says about its own sound and picture: the others draw the tile from it */
export const cleanMedia = m => ({ mic: !!m?.mic, cam: !!m?.cam, camId: sid(m?.camId), screenId: sid(m?.screenId) });

/* a note comes from the Mac only: the summary of minutes from..to of the call, or the link of the minutes doc */
export function cleanNote(b, t = Date.now()) {
  if (b?.kind === "summary") {
    const text = clip(String(b.text ?? "").trim(), 1200), from = Math.max(0, Math.round(+b.from || 0)), to = Math.round(+b.to || 0);
    return text && to > from && to <= 24 * 60 ? { kind: "summary", from, to, text, lang: clip(b.lang, 8).replace(/[^a-zA-Z-]/g, ""), at: t } : null;
  }
  if (b?.kind === "doc") {
    const url = clip(b.url, 300);
    return /^https:\/\/docs\.google\.com\/document\/d\/[\w-]+(\/[\w?=&.#-]*)?$/.test(url) ? { kind: "doc", url, at: t } : null;
  }
  return null;
}

const pub = w => ({ id: w.id, name: w.name, owner: !!w.owner, media: w.media || cleanMedia() });

export class Room {
  constructor(ctx, env) { this.ctx = ctx; this.env = env; }
  who(ws) { try { return ws.deserializeAttachment() || {}; } catch (e) { return {}; } }
  joined(but) { return this.ctx.getWebSockets().filter(s => s !== but && this.who(s).name); }
  cast(msg, but) {
    const m = JSON.stringify(msg);
    for (const s of this.joined(but)) { try { s.send(m); } catch (e) { /* that one is gone */ } }
  }
  /* the relay (TURN) for people inside: one set of credentials per room, reused while it has 15+ minutes left, so a room
     can't mint them without end. Every username is kept until it expires, for revokeTurn when the link is removed. */
  async relay(t = Date.now()) {
    const meta = await this.meta(t);
    if (!meta) return [];
    const have = await this.ctx.storage.get("relay");
    if (have && have.exp - t > 15 * 60000) return have.ice;
    const until = Math.min(roomUntil(meta), t + 4 * 3600000), ice = await iceFor(this.env, until);
    const users = ice.map(x => x.username).filter(Boolean);
    if (users.length) {
      await this.ctx.storage.put("relay", { ice, exp: until });
      const keep = ((await this.ctx.storage.get("turn")) || []).filter(x => x.exp > t);
      await this.ctx.storage.put("turn", [...keep, ...users.map(u => ({ u, exp: until }))]);
    }
    return ice;
  }

  async notes() { return (await this.ctx.storage.get("notes")) || []; }
  async meta(t = Date.now()) { const m = await this.ctx.storage.get("meta"); return m && roomUntil(m) > t ? m : null; }

  /* null: no such room. Otherwise whether this one comes in as the host (a ticket made a moment ago, good once) */
  async admit(ticket, t = Date.now()) {
    if (!(await this.meta(t))) return null;
    if (!/^[0-9a-f]{32}$/.test(ticket || "")) return { owner: false };
    const tk = (await this.ctx.storage.get("tickets")) || {}, at = tk[ticket] || 0;
    if (at) { delete tk[ticket]; await this.ctx.storage.put("tickets", tk); }
    return { owner: t - at < 120000 };
  }

  /* the object named "index": the list of his rooms */
  async index(op, req) {
    const t = Date.now(), list = ((await this.ctx.storage.get("rooms")) || []).filter(r => roomUntil(r) > t);
    if (op === "list") return Response.json({ rooms: list, max: MAX_PEERS });
    const b = await req.json().catch(() => ({}));
    if (op === "make") {  // one link for one block: asking again gives the same one
      const name = line(b.name, 80) || "Call", ref = clip(b.ref, 80), start = Math.round(+b.start) || 0, end = Math.round(+b.end) || 0;
      if (end && (end <= start || end < t - 12 * 3600000)) return Response.json({ error: "That block is over." }, { status: 400 });
      let room = ref ? list.find(r => r.ref === ref && r.start === start) : null;
      if (!room) {
        if (list.length >= ROOMS_MAX) return Response.json({ error: "Too many call links. Remove one first." }, { status: 409 });
        room = { id: roomId(), name, ref, start, end, at: t };
        await this.ctx.storage.put("rooms", [...list, room]);
      }
      return Response.json({ room });
    }
    if (op === "remove") {
      await this.ctx.storage.put("rooms", list.filter(r => r.id !== b.id));
      return Response.json({ ok: true });
    }
    return GONE();
  }

  async fetch(req) {
    const url = new URL(req.url), path = url.pathname, post = req.method === "POST";
    if (path.startsWith("/index/")) return this.index(path.slice(7), req);
    if (path === "/init" && post) {  // from the Worker, right after the index made it
      const b = await req.json().catch(() => ({}));
      if (ROOM_ID.test(b.id) && !(await this.ctx.storage.get("meta"))) await this.ctx.storage.put("meta", { id: b.id, name: line(b.name, 80) || "Call", start: +b.start || 0, end: +b.end || 0, at: +b.at || Date.now(), ...(b.wait ? { wait: true } : {}) });
      return Response.json({ ok: true });
    }
    if (path === "/end" && post) {  // the link was removed. Before the "is it still open" check: a room past its time must close too
      const turn = (await this.ctx.storage.get("turn")) || [];
      await this.ctx.storage.deleteAll();  // first, so nobody new gets in even if a socket below misbehaves
      this.cast({ t: "closed" });
      for (const s of this.ctx.getWebSockets()) { try { s.close(4002, "closed"); } catch (e) { /* gone */ } }
      await revokeTurn(this.env, turn.map(x => x.u));  // then the relay passwords handed out here stop working
      return Response.json({ ok: true });
    }
    if (path === "/ws") {
      const who = await this.admit(url.searchParams.get("t"));
      if (!who) return GONE();
      if (req.headers.get("Upgrade") !== "websocket") return new Response("expected a websocket", { status: 426 });
      const pair = new WebSocketPair();
      this.ctx.acceptWebSocket(pair[1]);
      pair[1].serializeAttachment({ id: pid(), owner: who.owner, name: "" });
      return new Response(null, { status: 101, webSocket: pair[0] });
    }
    if (path === "/recs") {  // the Mac: which recordings wait here
      const mm = await this.ctx.storage.get("meta");
      return Response.json({ name: mm?.name || "Call", recs: (await this.ctx.storage.get("recs")) || [] });
    }
    if (path === "/rec") {
      const id = url.searchParams.get("id") || "", seq = Math.round(+url.searchParams.get("seq"));
      if (!REC_ID.test(id) || !(seq >= 0 && seq < REC_PIECES)) return Response.json({ error: "bad piece" }, { status: 400 });
      const b64 = await this.ctx.storage.get(`rec:${id}:${seq}`);
      return b64 ? Response.json({ b64 }) : Response.json({ error: "no such piece" }, { status: 404 });
    }
    if (path === "/recdone" && post) {  // the Mac has it: forget it here
      const b = await req.json().catch(() => ({})), recs = (await this.ctx.storage.get("recs")) || [], r = recs.find(x => x.id === b.id);
      if (!r) return Response.json({ ok: true });
      await this.ctx.storage.delete(Array.from({ length: r.n }, (_, i) => `rec:${r.id}:${i}`).slice(0, 128));
      for (let i = 128; i < r.n; i += 128) await this.ctx.storage.delete(Array.from({ length: Math.min(128, r.n - i) }, (_, k) => `rec:${r.id}:${i + k}`));
      await this.ctx.storage.put("recs", recs.filter(x => x.id !== b.id));
      return Response.json({ ok: true });
    }
    const meta = await this.meta();
    if (!meta) return GONE();
    if (path === "/meta") return Response.json({ name: meta.name, max: MAX_PEERS, start: meta.start || 0, end: meta.end || 0 });
    if (path === "/ticket" && post) {
      const t = Date.now(), tk = Object.fromEntries(Object.entries((await this.ctx.storage.get("tickets")) || {}).filter(([, at]) => t - at < 120000).slice(-20));
      const ticket = [...crypto.getRandomValues(new Uint8Array(16))].map(x => x.toString(16).padStart(2, "0")).join("");
      tk[ticket] = t;
      await this.ctx.storage.put("tickets", tk);
      return Response.json({ ticket });
    }
    if (path === "/note" && post) {
      const n = cleanNote(await req.json().catch(() => ({})));
      if (!n) return Response.json({ error: "bad note" }, { status: 400 });
      const list = (await this.notes()).filter(x => !(x.kind === n.kind && (n.kind === "doc" || x.from === n.from)));  // a redone summary replaces the first
      list.push(n);
      await this.ctx.storage.put("notes", list.slice(-NOTES_MAX));
      this.cast({ t: "note", note: n });
      return Response.json({ ok: true, peers: this.joined().length });
    }
    if (path === "/state") return Response.json({ peers: this.joined().map(s => { const w = this.who(s); return { name: w.name, owner: !!w.owner }; }), notes: (await this.notes()).length });
    return GONE();
  }

  async webSocketMessage(ws, raw) {
    const me = this.who(ws);
    if (typeof raw !== "string" || raw.length > (me.owner ? REC_B64 + 2000 : 20000)) return;  // only the host sends recording pieces
    let m;
    try { m = JSON.parse(raw); } catch (e) { return; }
    if (m?.t !== "ping" && !(await this.meta())) {  // the link was removed or ran out: nothing more happens here
      try { ws.send(JSON.stringify({ t: "closed" })); ws.close(4002, "closed"); } catch (e) { /* gone */ }
      return;
    }
    if (m?.t === "hello") {
      if (me.name) return;
      if (this.joined(ws).length >= MAX_PEERS) {
        ws.send(JSON.stringify({ t: "full", max: MAX_PEERS }));
        try { ws.close(4001, "full"); } catch (e) { /* gone */ }
        return;
      }
      me.name = line(plain(m.name), 40) || "Guest";
      if (!me.owner && /joseph|ジョセフ/i.test(me.name)) me.name = "Guest";  // nobody else may pass as Joseph (the role in Joseph's prompt is set by code, not by names)
      me.media = cleanMedia(m.media);
      if (!me.owner && (await this.meta())?.wait && !(/^[0-9a-f]{32}$/.test(m.pass || "") && ((await this.ctx.storage.get("passes")) || []).includes(m.pass))) {
        if (me.knock) return;
        if (this.door().length >= WAIT_MAX) { ws.send(JSON.stringify({ t: "full", max: MAX_PEERS })); try { ws.close(4001, "full"); } catch (e) { /* gone */ } return; }
        me.knock = me.name; me.name = "";  // no name yet: nothing in the room reaches them
        ws.serializeAttachment(me);
        ws.send('{"t":"wait"}');
        return this.tellDoor();
      }
      return this.enter(ws, me);
    }
    if (m?.t === "ping") return ws.send('{"t":"pong"}');
    if (m?.t === "admit" && me.owner && me.name) {  // the host: let this one in, or not
      const g = this.door().find(s => this.who(s).id === m.id);
      if (!g) return this.tellDoor();
      const w = this.who(g);
      if (!m.ok) { try { g.send('{"t":"no"}'); g.close(4003, "no"); } catch (e) { /* gone */ } }
      else if (this.joined().length >= MAX_PEERS) { ws.send(JSON.stringify({ t: "doorfull", max: MAX_PEERS })); }
      else {
        const pass = [...crypto.getRandomValues(new Uint8Array(16))].map(x => x.toString(16).padStart(2, "0")).join("");
        await this.ctx.storage.put("passes", [...((await this.ctx.storage.get("passes")) || []), pass].slice(-50));
        w.name = w.knock; delete w.knock;
        await this.enter(g, w, pass);
      }
      return this.tellDoor(g);
    }
    if (!me.name) return;
    if (m?.t === "sig") {  // an offer, an answer or a network candidate, for one other person
      const to = this.joined(ws).find(s => this.who(s).id === m.to);
      if (to) { try { to.send(JSON.stringify({ t: "sig", from: me.id, data: m.data })); } catch (e) { /* gone */ } }
    } else if (m?.t === "media") {
      me.media = cleanMedia(m.media);
      ws.serializeAttachment(me);
      this.cast({ t: "media", id: me.id, media: me.media }, ws);
    } else if (m?.t === "chat") {
      const text = clip(String(m.text ?? "").trim(), 1000);
      if (text) this.cast({ t: "chat", id: me.id, name: me.name, text, at: Date.now() });
    } else if (m?.t === "ask" && me.owner) {
      await this.askJoseph(ws, me, m);
    } else if (m?.t === "rec" && me.owner) {
      await this.recPiece(ws, m);
    }
  }

  door(but) { return this.ctx.getWebSockets().filter(s => s !== but && this.who(s).knock); }
  tellDoor(but) {  // the host's list of who is waiting
    const m = JSON.stringify({ t: "door", list: this.door(but).map(s => ({ id: this.who(s).id, name: this.who(s).knock })) });
    for (const s of this.joined()) if (this.who(s).owner) { try { s.send(m); } catch (e) { /* gone */ } }
  }
  async enter(ws, me, pass = "") {
    ws.serializeAttachment(me);
    const ice = await this.relay();
    if (!(await this.meta())) {  // closed while the relay was asked for
      try { ws.send(JSON.stringify({ t: "closed" })); ws.close(4002, "closed"); } catch (e) { /* gone */ }
      return;
    }
    ws.send(JSON.stringify({ t: "welcome", you: me.id, owner: !!me.owner, max: MAX_PEERS, peers: this.joined(ws).map(s => pub(this.who(s))), notes: await this.notes(), ice, ...(pass ? { pass } : {}) }));
    this.cast({ t: "join", peer: pub(me) }, ws);
    if (me.owner && this.door().length) this.tellDoor();
  }

  /* the host asked Joseph: one at a time, 40 an hour, and everyone sees the question, the thinking and the answer */
  async askJoseph(ws, me, m) {
    const q = cleanAsk(m), t = Date.now();
    if (!q) return;
    const tell = (text) => { try { ws.send(JSON.stringify({ t: "joseph", state: "error", text })); } catch (e) { /* gone */ } };
    if (this.busy && t - this.busy < 60000) return tell("Joseph is still answering the last question.");
    const asks = ((await this.ctx.storage.get("asks")) || []).filter(x => t - x < 3600000);
    if (asks.length >= ASKS_PER_HOUR) return tell("Joseph has answered a lot this hour. Try again a little later.");
    await this.ctx.storage.put("asks", [...asks, t]);
    this.busy = t;
    this.cast({ t: "joseph", state: "thinking", q: q.text, by: me.name });
    try {
      const meta = await this.meta(), a = await josephReply(this.env, meta?.name || "Call", q, await this.notes());
      this.cast({ t: "joseph", state: "say", text: a.say, lang: a.lang, q: q.text, by: me.name, at: Date.now() });
    } catch (e) {
      this.cast({ t: "joseph", state: "error", text: "Joseph can't answer right now. " + clip(e?.message || "", 120) });
    } finally { this.busy = 0; }
  }

  /* one 30-second piece of the host's recording (base64). The list says how far each recording got and whether it ended */
  async recPiece(ws, m) {
    const meta = await this.meta();
    if (!meta) return;  // the link closed: take nothing more
    const id = String(m.id || ""), seq = Math.round(+m.seq), b64 = typeof m.b64 === "string" ? m.b64 : "";
    if (!REC_ID.test(id) || !(seq >= 0 && seq < REC_PIECES) || b64.length > REC_B64 || !/^[A-Za-z0-9+/=]*$/.test(b64.slice(0, 200))) return;
    const recs = (await this.ctx.storage.get("recs")) || [];
    let r = recs.find(x => x.id === id);
    if (!r) {
      if (recs.length >= 20) return;
      r = { id, at: Date.now(), mime: clip(m.mime, 60).replace(/[^\w/;=.,+ -]/g, ""), n: 0, done: false, people: 1 };
      recs.push(r);
    }
    if (b64) { await this.ctx.storage.put(`rec:${id}:${seq}`, b64); r.n = Math.max(r.n, seq + 1); }
    r.last = Date.now();
    r.people = Math.max(r.people || 1, Math.min(6, Math.round(+m.people) || 1), this.joined().length);
    if (m.final) r.done = true;
    await this.ctx.storage.put("recs", recs);
    /* whatever the Mac has not taken is gone a day after the link closes */
    const wipe = roomUntil(meta) + 86400000;
    if ((await this.ctx.storage.getAlarm?.()) !== wipe) await this.ctx.storage.setAlarm?.(wipe);
    try { ws.send(JSON.stringify({ t: "recok", id, seq })); } catch (e) { /* gone */ }
  }

  async alarm() {  // a day after the link closed: forget every recording piece still here
    const recs = (await this.ctx.storage.get("recs")) || [];
    for (const r of recs) for (let i = 0; i < r.n; i += 128) await this.ctx.storage.delete(Array.from({ length: Math.min(128, r.n - i) }, (_, k) => `rec:${r.id}:${i + k}`));
    await this.ctx.storage.delete("recs");
  }

  gone(ws) {
    const me = this.who(ws);
    if (me.name) this.cast({ t: "leave", id: me.id }, ws);
    if (me.knock) this.tellDoor(ws);
  }
  async webSocketClose(ws, code) {
    this.gone(ws);
    try { ws.close(code >= 1000 && code < 5000 && code !== 1005 && code !== 1006 ? code : 1000, "bye"); } catch (e) { /* already closed */ }
  }
  async webSocketError(ws) { this.gone(ws); }
}
