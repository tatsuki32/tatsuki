/* AI Secretary relay: the iPhone web app (public/) and the Mac (desk/secretary.py) talk through here.
   Every /api/ route but /api/vapid needs the header x-sync-key = the SYNC_KEY secret (the phone keeps it from the one-time
   setup link's # part). Nothing here thinks: the Mac answers. Pushes carry no payload (no text leaves for Apple's servers):
   the notification is always "📞 Secretary is calling". D1 keeps only the words of calls from the last day.

   Phone:  POST /api/push/subscribe {endpoint}      GET /api/ring            POST /api/ring/:id/answer {action}
           POST /api/call {id}  (he calls)          POST /api/call/:id/say {text, history, kind: say|hangup}
           GET  /api/call/:id?after=n               GET /api/mac             (is the Mac awake)
   Mac:    POST /api/ring {id, text}  (ring + push) POST /api/ring/:id/answer {action, by:"mac"}
           POST /api/mac/poll {talks:{id:lastN}}    POST /api/call/:id/reply {n, say, lang, did, end} */
const ID = /^c[0-9a-f]{12}$/;
const json = (v, status = 200) => new Response(JSON.stringify(v), { status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" } });
const now = () => Date.now();

async function same(a, b) {
  const enc = new TextEncoder();
  const [x, y] = await Promise.all([a, b].map(s => crypto.subtle.digest("SHA-256", enc.encode(String(s)))));
  const u = new Uint8Array(x), v = new Uint8Array(y);
  let d = 0;
  for (let i = 0; i < u.length; i++) d |= u[i] ^ v[i];
  return d === 0;
}

const b64u = buf => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const b64uText = s => b64u(new TextEncoder().encode(s));

/* VAPID (RFC 8292): an ES256 JWT signed with the private key (the VAPID_JWK secret), no payload needed */
export async function vapidHeader(endpoint, jwk, publicKey, t = now()) {
  const key = await crypto.subtle.importKey("jwk", JSON.parse(jwk), { name: "ECDSA", namedCurve: "P-256" }, false, ["sign"]);
  const head = b64uText(JSON.stringify({ typ: "JWT", alg: "ES256" }));
  const claims = b64uText(JSON.stringify({ aud: new URL(endpoint).origin, exp: Math.floor(t / 1000) + 12 * 3600, sub: "https://tany.im" }));
  const sig = await crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, key, new TextEncoder().encode(head + "." + claims));
  return `vapid t=${head}.${claims}.${b64u(sig)}, k=${publicKey}`;
}

async function pushAll(env) {
  if (!env.VAPID_JWK || !env.VAPID_PUBLIC) return 0;
  const { results } = await env.DB.prepare("SELECT endpoint FROM subs").all();
  let sent = 0;
  for (const { endpoint } of results || []) {
    try {
      const r = await fetch(endpoint, { method: "POST", headers: { TTL: "60", Urgency: "high", "Content-Length": "0",
        Authorization: await vapidHeader(endpoint, env.VAPID_JWK, env.VAPID_PUBLIC) } });
      if (r.status === 404 || r.status === 410) await env.DB.prepare("DELETE FROM subs WHERE endpoint=?").bind(endpoint).run();
      else if (r.ok) sent++;
    } catch (e) { /* one phone failing must not stop the others */ }
  }
  return sent;
}

async function nextN(env, id) {
  const r = await env.DB.prepare("SELECT COALESCE(MAX(n),0) AS n FROM turns WHERE call=?").bind(id).first();
  return (r?.n || 0) + 1;
}

async function body(req) {
  try { const v = await req.json(); return v && typeof v === "object" ? v : {}; } catch (e) { return {}; }
}

const clip = (s, n) => String(s ?? "").slice(0, n);

export async function api(req, env, path) {
  const m = req.method;
  if (path === "/api/vapid") return json({ key: env.VAPID_PUBLIC || "" });
  if (!env.SYNC_KEY || !(await same(req.headers.get("x-sync-key") || "", env.SYNC_KEY))) return json({ error: "forbidden" }, 403);
  const b = m === "GET" ? {} : await body(req);
  let p;
  if (path === "/api/push/subscribe" && m === "POST") {
    const ep = clip(b.endpoint, 1000);
    if (!/^https:\/\//.test(ep)) return json({ error: "bad endpoint" }, 400);
    await env.DB.prepare("INSERT OR REPLACE INTO subs (endpoint, at) VALUES (?, ?)").bind(ep, now()).run();
    return json({ ok: true });
  }
  if (path === "/api/ring" && m === "POST") {  // the Mac rings
    if (!ID.test(b.id)) return json({ error: "bad id" }, 400);
    await env.DB.prepare("INSERT OR REPLACE INTO calls (id, origin, state, text, at) VALUES (?, 'mac', 'ringing', ?, ?)").bind(b.id, clip(b.text, 300), now()).run();
    return json({ ok: true, pushed: await pushAll(env) });
  }
  if (path === "/api/ring" && m === "GET") {  // the phone: a call ringing now (45 s)
    const r = await env.DB.prepare("SELECT id, text, state FROM calls WHERE origin='mac' AND state='ringing' AND at>? ORDER BY at DESC LIMIT 1").bind(now() - 45000).first();
    return json({ ring: r || null });
  }
  if ((p = path.match(/^\/api\/ring\/(c[0-9a-f]{12})\/answer$/)) && m === "POST") {
    const action = ["accept", "decline", "later"].includes(b.action) ? b.action : "";
    if (!action) return json({ error: "bad action" }, 400);
    const by = b.by === "mac" ? "mac" : "phone";
    const state = by === "mac" ? "answered" : action === "accept" ? "talking" : "answered";
    const r = await env.DB.prepare("UPDATE calls SET state=?, answer=?, delivered=? WHERE id=? AND state='ringing'")
      .bind(state, action, by === "mac" ? 1 : 0, p[1]).run();
    return r.meta.changes ? json({ ok: true }) : json({ error: "This call was already answered" }, 409);
  }
  if (path === "/api/call" && m === "POST") {  // he calls the secretary from the phone
    if (!ID.test(b.id)) return json({ error: "bad id" }, 400);
    const mac = await env.DB.prepare("SELECT v FROM kv WHERE k='mac'").first();
    if (!mac || now() - +mac.v > 60000) return json({ error: "Your Mac is asleep or off. The secretary thinks on the Mac." }, 503);
    await env.DB.prepare("INSERT OR IGNORE INTO calls (id, origin, state, at) VALUES (?, 'phone', 'starting', ?)").bind(b.id, now()).run();
    return json({ ok: true });
  }
  if ((p = path.match(/^\/api\/call\/(c[0-9a-f]{12})\/say$/)) && m === "POST") {
    const kind = b.kind === "hangup" ? "hangup" : "say";
    const hist = Array.isArray(b.history) ? b.history.slice(-30).map(x => ({ role: x?.role === "assistant" ? "assistant" : "user", content: clip(x?.content, 2000) })) : [];
    const n = await nextN(env, p[1]);
    await env.DB.prepare("INSERT INTO turns (call, n, role, kind, body, at) VALUES (?, ?, 'user', ?, ?, ?)")
      .bind(p[1], n, kind, JSON.stringify({ text: clip(b.text, 2000), history: hist }), now()).run();
    return json({ n });
  }
  if ((p = path.match(/^\/api\/call\/(c[0-9a-f]{12})\/reply$/)) && m === "POST") {  // the Mac's answer
    const n = await nextN(env, p[1]);
    const bodyText = JSON.stringify({ say: clip(b.say, 1000), lang: b.lang === "en" ? "en" : "ja", did: Array.isArray(b.did) ? b.did.slice(0, 10) : [], end: !!b.end, to: +b.n || 0 });
    await env.DB.prepare("INSERT INTO turns (call, n, role, body, at) VALUES (?, ?, 'assistant', ?, ?)").bind(p[1], n, bodyText, now()).run();
    if (b.end) await env.DB.prepare("UPDATE calls SET state='ended' WHERE id=?").bind(p[1]).run();
    return json({ n });
  }
  if ((p = path.match(/^\/api\/call\/(c[0-9a-f]{12})$/)) && m === "GET") {
    const after = +new URL(req.url).searchParams.get("after") || 0;
    const { results } = await env.DB.prepare("SELECT n, body FROM turns WHERE call=? AND role='assistant' AND n>? ORDER BY n").bind(p[1], after).all();
    const c = await env.DB.prepare("SELECT state FROM calls WHERE id=?").bind(p[1]).first();
    return json({ state: c?.state || "", turns: (results || []).map(r => ({ n: r.n, ...JSON.parse(r.body) })) });
  }
  if (path === "/api/mac" && m === "GET") {
    const mac = await env.DB.prepare("SELECT v FROM kv WHERE k='mac'").first();
    return json({ seen: mac ? +mac.v : 0, awake: !!mac && now() - +mac.v < 60000 });
  }
  if (path === "/api/mac/poll" && m === "POST") {
    const t = now();
    await env.DB.prepare("INSERT OR REPLACE INTO kv (k, v) VALUES ('mac', ?)").bind(String(t)).run();
    if (Math.random() < 0.02) {  // now and then: forget yesterday's words
      await env.DB.batch([env.DB.prepare("DELETE FROM turns WHERE at<?").bind(t - 86400000), env.DB.prepare("DELETE FROM calls WHERE at<?").bind(t - 86400000)]);
    }
    const ring = await env.DB.prepare("SELECT id, answer FROM calls WHERE origin='mac' AND answer<>'' AND delivered=0 ORDER BY at DESC LIMIT 1").first();
    if (ring) await env.DB.prepare("UPDATE calls SET delivered=1 WHERE id=?").bind(ring.id).run();
    const { results: started } = await env.DB.prepare("SELECT id FROM calls WHERE origin='phone' AND state='starting' AND at>?").bind(t - 120000).all();
    for (const s of started || []) await env.DB.prepare("UPDATE calls SET state='talking' WHERE id=?").bind(s.id).run();
    const turns = {};
    for (const [id, last] of Object.entries(b.talks && typeof b.talks === "object" ? b.talks : {}).slice(0, 5)) {
      if (!ID.test(id)) continue;
      const { results } = await env.DB.prepare("SELECT n, kind, body FROM turns WHERE call=? AND role='user' AND n>? ORDER BY n").bind(id, +last || 0).all();
      turns[id] = (results || []).map(r => ({ n: r.n, kind: r.kind, ...JSON.parse(r.body) }));
    }
    return json({ ring: ring || null, started: started || [], turns });
  }
  return json({ error: "not found" }, 404);
}

export default {
  async fetch(req, env) {
    const path = new URL(req.url).pathname;
    if (path.startsWith("/api/")) return api(req, env, path);
    return env.ASSETS.fetch(req);
  },
};
