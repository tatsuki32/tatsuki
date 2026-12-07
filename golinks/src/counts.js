// The Desk's Insights screen (desk/insights.py): the follower counts of every connected account, once a day.
// Read only. Tokens never leave this Worker; only numbers go back. One failing account never stops the others.

import { open } from "./accounts.js";
import { xCall } from "./xauth.js";

const GRAPH = "https://graph.facebook.com/v23.0";
const THREADS = "https://graph.threads.net/v1.0";
const enc = encodeURIComponent;

async function getJson(url, token) {
  const r = await fetch(url, token ? { headers: { authorization: `Bearer ${token}` } } : {});
  const v = await r.json().catch(() => ({}));
  if (!r.ok || v.error) {
    const e = v.error || {};
    throw new Error(String(e.error_user_msg || e.message || `answered ${r.status}`).slice(0, 200));
  }
  return v;
}

// one reader per platform: (env, row, token) -> {followers, posts?, views?}
export const READERS = {
  async instagram(env, row, token) {
    const v = await getJson(`${GRAPH}/${enc(row.account)}?fields=followers_count,media_count`, token);
    return { followers: v.followers_count ?? null, posts: v.media_count ?? null };
  },
  async facebook(env, row, token) {
    const v = await getJson(`${GRAPH}/${enc(row.account)}?fields=followers_count,fan_count`, token);
    return { followers: v.followers_count ?? v.fan_count ?? null };
  },
  async threads(env, row, token) {
    // needs threads_manage_insights; without it Meta says so and the Desk shows that line
    const v = await getJson(`${THREADS}/me/threads_insights?metric=followers_count`, token);
    const f = (v.data || []).find((x) => x.name === "followers_count");
    return { followers: f && f.total_value ? f.total_value.value ?? null : null };
  },
  async x(env) {
    const v = await xCall(env, "GET", "https://api.x.com/2/users/me?user.fields=public_metrics");
    if (!v.data) throw new Error(v.title || v.detail || "X did not answer");
    const m = v.data.public_metrics || {};
    return { followers: m.followers_count ?? null, posts: m.tweet_count ?? null };
  },
  async linkedin() {
    throw new Error("LinkedIn does not share a personal account's follower count");
  },
};

export async function counts(env) {
  const rows = (await env.DB.prepare("SELECT id, provider, account, handle, token FROM accounts WHERE provider != 'meta' ORDER BY provider, handle").all()).results;
  const out = [];
  for (const row of rows) {
    const read = READERS[row.provider];
    if (!read) continue;
    const item = { provider: row.provider, account: row.account, handle: row.handle || "" };
    try {
      const token = row.provider === "x" ? "" : await open(env, row.token);
      Object.assign(item, await read(env, row, token));
    } catch (e) {
      item.error = String(e.message || e).slice(0, 200);
    }
    out.push(item);
  }
  return { at: Date.now(), accounts: out };
}
