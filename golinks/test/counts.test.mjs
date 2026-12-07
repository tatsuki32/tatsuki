import test from "node:test";
import assert from "node:assert/strict";
import { counts } from "../src/counts.js";
import { seal } from "../src/accounts.js";

const env = { TOKEN_KEY: btoa("0".repeat(32)) };

test("counts: each account's numbers, no token in the answer, one failure does not stop the rest", async () => {
  const rows = [
    { id: "facebook:9", provider: "facebook", account: "9", handle: "Page", token: await seal(env, "SECRET-PAGE") },
    { id: "instagram:111", provider: "instagram", account: "111", handle: "me", token: await seal(env, "SECRET-IG") },
    { id: "threads:5", provider: "threads", account: "5", handle: "me", token: await seal(env, "SECRET-TH") },
    { id: "linkedin:3", provider: "linkedin", account: "3", handle: "Me", token: await seal(env, "SECRET-LI") },
  ];
  env.DB = { prepare: () => ({ all: async () => ({ results: rows }) }) };
  const seen = [];
  globalThis.fetch = async (u, o) => {
    const url = new URL(u);
    seen.push({ url, o });
    if (url.pathname.endsWith("/111")) return new Response(JSON.stringify({ followers_count: 1111, media_count: 194 }));
    if (url.pathname.endsWith("/9")) return new Response(JSON.stringify({ followers_count: 40 }));
    return new Response(JSON.stringify({ error: { message: "Application does not have permission for this action" } }), { status: 403 });
  };
  const r = await counts(env);
  const by = Object.fromEntries(r.accounts.map((a) => [a.provider, a]));
  assert.equal(by.instagram.followers, 1111);
  assert.equal(by.instagram.posts, 194);
  assert.equal(by.facebook.followers, 40);
  assert.match(by.threads.error, /permission/);
  assert.match(by.linkedin.error, /LinkedIn/);
  assert.ok(!JSON.stringify(r).includes("SECRET"));
  for (const s of seen) assert.ok(!s.url.href.includes("SECRET") && (s.o?.method || "GET") === "GET");
});
