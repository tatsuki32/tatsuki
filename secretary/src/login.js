/* Sign in to the Secretary app with a 6-digit code sent to his email (2026-12-26, his words: "メアドを入れて6桁認証、90日でログアウト").
   POST /api/login/start {email}  -> always {ok:true}; only when the address is OWNER_EMAIL is a code sent (Cloudflare Email Routing
                                     can only deliver to his own verified address anyway). 5 codes an hour, 30 s apart.
   POST /api/login/verify {code}  -> {token, exp}: a session of 90 days. 5 wrong tries end that code, 20 a day close sign-in for the day.
   The token is "s1.<expiry seconds>.<HMAC>" signed with a key made from SYNC_KEY, so no database read on each request,
   and changing SYNC_KEY signs every phone out. The Mac keeps using SYNC_KEY itself. */

export const SESSION_DAYS = 90;
const CODE_MIN = 10, SENDS_HOUR = 5, TRIES = 5, FAILS_DAY = 20;
const enc = new TextEncoder();
const hex = buf => [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, "0")).join("");

async function eq(a, b) {
  const [x, y] = await Promise.all([a, b].map(s => crypto.subtle.digest("SHA-256", enc.encode(String(s)))));
  const u = new Uint8Array(x), v = new Uint8Array(y);
  let d = 0;
  for (let i = 0; i < u.length; i++) d |= u[i] ^ v[i];
  return d === 0;
}

async function sign(env, msg) {
  const key = await crypto.subtle.importKey("raw", enc.encode(env.SYNC_KEY + "|session"), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return hex(await crypto.subtle.sign("HMAC", key, enc.encode(msg)));
}

export async function makeSession(env, t = Date.now()) {
  const exp = Math.floor(t / 1000) + SESSION_DAYS * 86400;
  return { token: `s1.${exp}.${await sign(env, "s1." + exp)}`, exp: exp * 1000 };
}

export async function sessionOk(k, env, t = Date.now()) {
  const m = /^s1\.(\d{10})\.([0-9a-f]{64})$/.exec(String(k || ""));
  if (!m || !env.SYNC_KEY || +m[1] * 1000 <= t) return false;
  return eq(m[2], await sign(env, "s1." + m[1]));
}

/* the Mac (SYNC_KEY) or a phone that signed in */
export async function keyOk(k, env) {
  if (!env.SYNC_KEY || !k) return false;
  return (await eq(k, env.SYNC_KEY)) || sessionOk(k, env);
}

const kvGet = async (env, k) => { const r = await env.DB.prepare("SELECT v FROM kv WHERE k=?").bind(k).first(); try { return r ? JSON.parse(r.v) : null; } catch (e) { return null; } };
const kvPut = (env, k, v) => env.DB.prepare("INSERT OR REPLACE INTO kv (k, v) VALUES (?, ?)").bind(k, JSON.stringify(v)).run();
const kvDel = (env, k) => env.DB.prepare("DELETE FROM kv WHERE k=?").bind(k).run();
const codeHash = (env, code) => sign(env, "code:" + code);
const day = t => new Date(t).toISOString().slice(0, 10);

function b64(s) { const b = enc.encode(s); let bin = ""; for (let i = 0; i < b.length; i += 0x8000) bin += String.fromCharCode(...b.subarray(i, i + 0x8000)); return btoa(bin); }

async function mail(env, to, code) {
  const text = `Your Secretary sign-in code is ${code}\r\n\r\nIt works for ${CODE_MIN} minutes. If you did not ask for it, you can ignore this email.`;
  if (env.LOGIN_FAKE) { console.log("FAKE LOGIN CODE " + code); return; }
  const from = env.MAIL_FROM;
  const raw = [`From: Secretary <${from}>`, `To: <${to}>`, `Subject: Secretary code: ${code}`, `Date: ${new Date().toUTCString()}`,
    `Message-ID: <${crypto.randomUUID()}@tany.im>`, "MIME-Version: 1.0", "Content-Type: text/plain; charset=UTF-8",
    "Content-Transfer-Encoding: base64", "", b64(text).replace(/.{1,76}/g, "$&\r\n"), ""].join("\r\n");
  const { EmailMessage } = await import("cloudflare:email");  // only on Cloudflare (the tests run in node)
  await env.MAIL.send(new EmailMessage(from, to, raw));
}

const json = (v, s = 200) => new Response(JSON.stringify(v), { status: s, headers: { "content-type": "application/json", "cache-control": "no-store" } });

export async function login(req, env, path, t = Date.now()) {
  if (req.method !== "POST") return json({ error: "not found" }, 404);
  if (!env.SYNC_KEY || !env.OWNER_EMAIL || (!env.LOGIN_FAKE && (!env.MAIL || !env.MAIL_FROM))) return json({ error: "Sign-in is not set up yet." }, 503);
  let b = {};
  try { b = await req.json(); } catch (e) { /* empty */ }
  if (path === "/api/login/start") {
    const email = String(b.email || "").trim().toLowerCase().slice(0, 200);
    if (email && email === String(env.OWNER_EMAIL).trim().toLowerCase()) {
      const rec = (await kvGet(env, "login")) || {};
      const sends = (rec.sends || []).filter(x => t - x < 3600e3);
      if (sends.length < SENDS_HOUR && !(sends.length && t - sends[sends.length - 1] < 30e3)) {
        const n = crypto.getRandomValues(new Uint32Array(1))[0] % 1e6, code = String(n).padStart(6, "0");
        await kvPut(env, "login", { h: await codeHash(env, code), exp: t + CODE_MIN * 60e3, tries: 0, sends: [...sends, t] });
        await mail(env, email, code);
      }
    }
    return json({ ok: true });  // the same answer for any address
  }
  if (path === "/api/login/verify") {
    const code = String(b.code || "").replace(/\D/g, "");
    const failKey = "loginfail:" + day(t), fails = +((await kvGet(env, failKey)) || 0);
    if (fails >= FAILS_DAY) return json({ error: "Too many tries today. Try again tomorrow." }, 429);
    const rec = await kvGet(env, "login");
    if (!rec || !rec.h || rec.exp < t || rec.tries >= TRIES) return json({ error: "That code has run out. Ask for a new one." }, 401);
    if (code.length !== 6 || !(await eq(await codeHash(env, code), rec.h))) {
      await kvPut(env, "login", { ...rec, tries: (rec.tries || 0) + 1 });
      await kvPut(env, failKey, fails + 1);
      return json({ error: "That code is not right." }, 401);
    }
    await kvPut(env, "login", { sends: rec.sends || [] });  // one use
    await kvDel(env, failKey);
    return json(await makeSession(env, t));
  }
  return json({ error: "not found" }, 404);
}
