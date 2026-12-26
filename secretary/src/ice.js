/* Cloudflare's TURN relay for people on different networks (a phone on mobile data and a Mac on Wi-Fi often can't reach each
   other directly). The room hands these out only to someone who has joined (its welcome), never longer than the link lives or
   4 hours, and cancels them when the link is removed (revokeTurn). Without the two secrets, or if Cloudflare doesn't answer,
   it stays STUN only. Port 53 is left out: browsers refuse it and stall. */
export const ICE = [{ urls: ["stun:stun.cloudflare.com:3478", "stun:stun.l.google.com:19302"] }];
const TURN = "https://rtc.live.cloudflare.com/v1/turn/keys/";

export async function iceFor(env, until, f = fetch) {
  if (!env.TURN_KEY_ID || !env.TURN_KEY_TOKEN) return ICE;
  const left = Math.round(((+until || 0) - Date.now()) / 1000);
  if (left <= 0 && until) return ICE;  // the link is already closed
  const ttl = Math.max(300, Math.min(4 * 3600, left > 0 ? left : 4 * 3600));  // a call, not a day: at most 4 hours and never past the link
  try {
    const r = await f(TURN + encodeURIComponent(env.TURN_KEY_ID) + "/credentials/generate-ice-servers", {
      method: "POST", headers: { Authorization: "Bearer " + env.TURN_KEY_TOKEN, "Content-Type": "application/json" }, body: JSON.stringify({ ttl })
    });
    if (!r.ok) return ICE;
    const list = ((await r.json()).iceServers || []).map(x => {
      const urls = (Array.isArray(x.urls) ? x.urls : [x.urls]).filter(u => typeof u === "string" && !/:53(\?|$)/.test(u));
      return urls.length ? { ...x, urls } : null;
    }).filter(Boolean);
    const relays = list.filter(x => x.username && x.credential);
    return relays.length ? [...ICE, ...relays] : ICE;
  } catch (e) { return ICE; }
}

export async function revokeTurn(env, users, f = fetch) {
  if (!env.TURN_KEY_ID || !env.TURN_KEY_TOKEN) return 0;
  const list = (users || []).filter(u => /^[\w.:=+/-]{1,200}$/.test(String(u))).slice(0, 50);
  const one = async u => {
    try {
      const r = await f(TURN + encodeURIComponent(env.TURN_KEY_ID) + "/credentials/" + encodeURIComponent(u) + "/revoke", {
        method: "POST", headers: { Authorization: "Bearer " + env.TURN_KEY_TOKEN }, signal: AbortSignal.timeout(5000) });
      return r.ok ? 1 : 0;
    } catch (e) { return 0; }  // it ends by itself within 4 hours anyway
  };
  return (await Promise.all(list.map(one))).reduce((a, b) => a + b, 0);
}
