import test from "node:test";
import assert from "node:assert/strict";
import { iceFor } from "../src/ice.js";

const ok = body => async () => new Response(JSON.stringify(body), { status: 200 });

test("no TURN secrets: STUN only, and Cloudflare is not asked", async () => {
  let asked = false;
  const ice = await iceFor({}, Date.now() + 3600e3, async () => { asked = true; });
  assert.equal(asked, false);
  assert.equal(ice.length, 1);
  assert.ok(ice[0].urls.every(u => u.startsWith("stun:")));
});

test("with secrets: relays are added, port 53 is dropped, ttl stays within the link and 4 hours", async () => {
  let sent;
  const f = async (url, init) => { sent = { url, init }; return ok({ iceServers: [
    { urls: ["stun:stun.cloudflare.com:3478", "stun:stun.cloudflare.com:53"] },
    { urls: ["turn:turn.cloudflare.com:3478?transport=udp", "turn:turn.cloudflare.com:53?transport=udp", "turns:turn.cloudflare.com:443?transport=tcp"], username: "u", credential: "c" }
  ] })(); };
  const ice = await iceFor({ TURN_KEY_ID: "kid", TURN_KEY_TOKEN: "tok" }, Date.now() + 999 * 3600e3, f);
  assert.match(sent.url, /\/turn\/keys\/kid\/credentials\/generate-ice-servers$/);
  assert.equal(sent.init.headers.Authorization, "Bearer tok");
  assert.equal(JSON.parse(sent.init.body).ttl, 4 * 3600);
  const relay = ice.find(x => x.username);
  assert.ok(relay);
  assert.ok(relay.urls.every(u => !/:53\?/.test(u)));
  assert.ok(relay.urls.some(u => u.startsWith("turns:")));
});

test("Cloudflare fails: falls back to STUN only", async () => {
  const ice = await iceFor({ TURN_KEY_ID: "kid", TURN_KEY_TOKEN: "tok" }, 0, async () => new Response("no", { status: 500 }));
  assert.ok(ice.every(x => !x.username));
  const ice2 = await iceFor({ TURN_KEY_ID: "kid", TURN_KEY_TOKEN: "tok" }, 0, async () => { throw new Error("down"); });
  assert.ok(ice2.every(x => !x.username));
});

test("revokeTurn cancels each username once, and nothing without the secrets", async () => {
  const { revokeTurn } = await import("../src/ice.js");
  const asked = [];
  const f = async (u, o) => { asked.push([u, o.method]); return { ok: true }; };
  assert.equal(await revokeTurn({}, ["a"], f), 0);
  assert.equal(await revokeTurn({ TURN_KEY_ID: "kid", TURN_KEY_TOKEN: "tok" }, ["user1", "bad user!"], f), 1);
  assert.match(asked[0][0], /\/keys\/kid\/credentials\/user1\/revoke$/);
});
