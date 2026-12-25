/* A call room: up to 5 people, joined with a link and a name (https://secretary.tany.im/j/<room>).
   This Durable Object only introduces the browsers to each other (WebRTC signalling over a WebSocket) and passes the chat
   and the notes (a summary of each 5 minutes, the link of the minutes doc). Sound and picture never come here: they go
   straight between the browsers. Nothing said in the chat is stored. The notes are kept with the room.
   A socket's attachment is who it is: {id, owner, name, media}. A socket with no name has not joined yet. */
export const MAX_PEERS = 5;
export const ROOM_ID = /^r[a-hjkmnp-z2-9]{16}$/;
const NOTES_MAX = 40;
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
  async notes() { return (await this.ctx.storage.get("notes")) || []; }

  async fetch(req) {
    const path = new URL(req.url).pathname;
    if (path === "/note" && req.method === "POST") {
      const n = cleanNote(await req.json().catch(() => ({})));
      if (!n) return Response.json({ error: "bad note" }, { status: 400 });
      const list = (await this.notes()).filter(x => !(x.kind === n.kind && (n.kind === "doc" || x.from === n.from)));  // a redone summary replaces the first
      list.push(n);
      await this.ctx.storage.put("notes", list.slice(-NOTES_MAX));
      this.cast({ t: "note", note: n });
      return Response.json({ ok: true, peers: this.joined().length });
    }
    if (path === "/state") return Response.json({ peers: this.joined().map(s => { const w = this.who(s); return { name: w.name, owner: !!w.owner }; }), notes: (await this.notes()).length });
    if (path === "/end" && req.method === "POST") {  // the link was removed
      this.cast({ t: "closed" });
      for (const s of this.ctx.getWebSockets()) { try { s.close(4002, "closed"); } catch (e) { /* gone */ } }
      await this.ctx.storage.deleteAll();
      return Response.json({ ok: true });
    }
    if (req.headers.get("Upgrade") !== "websocket") return new Response("expected a websocket", { status: 426 });
    const pair = new WebSocketPair();
    this.ctx.acceptWebSocket(pair[1]);
    pair[1].serializeAttachment({ id: pid(), owner: req.headers.get("x-owner") === "1", name: "" });
    return new Response(null, { status: 101, webSocket: pair[0] });
  }

  async webSocketMessage(ws, raw) {
    if (typeof raw !== "string" || raw.length > 20000) return;
    let m;
    try { m = JSON.parse(raw); } catch (e) { return; }
    const me = this.who(ws);
    if (m?.t === "hello") {
      if (me.name) return;
      if (this.joined(ws).length >= MAX_PEERS) {
        ws.send(JSON.stringify({ t: "full", max: MAX_PEERS }));
        try { ws.close(4001, "full"); } catch (e) { /* gone */ }
        return;
      }
      me.name = line(m.name, 40) || "Guest";
      me.media = cleanMedia(m.media);
      ws.serializeAttachment(me);
      ws.send(JSON.stringify({ t: "welcome", you: me.id, owner: !!me.owner, max: MAX_PEERS, peers: this.joined(ws).map(s => pub(this.who(s))), notes: await this.notes() }));
      this.cast({ t: "join", peer: pub(me) }, ws);
      return;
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
    } else if (m?.t === "ping") ws.send('{"t":"pong"}');
  }

  gone(ws) {
    const me = this.who(ws);
    if (me.name) this.cast({ t: "leave", id: me.id }, ws);
  }
  async webSocketClose(ws, code) {
    this.gone(ws);
    try { ws.close(code >= 1000 && code < 5000 && code !== 1005 && code !== 1006 ? code : 1000, "bye"); } catch (e) { /* already closed */ }
  }
  async webSocketError(ws) { this.gone(ws); }
}
