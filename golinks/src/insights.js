// Reading the person's own Instagram account for the Desk's Followers screen (desk/igfans.py): who commented, who wrote,
// who tagged, the audience counts, and the public numbers of one professional account looked up by ID.
// Read only. The text of comments and messages is dropped here and never leaves this Worker; tokens neither.
// The one exception is "talk": the comments on one of the person's own posts, with their words, for the Desk's
// Post Stats screen (desk/poststats.py, 2026-12-08, the person's choice). They stay on the Mac.
// Every answer carries what Meta says about the rate limit, so the Desk can measure what one account costs.

import { open } from "./accounts.js";

const GRAPH = "https://graph.facebook.com/v23.0";
const enc = encodeURIComponent;

export class MetaError extends Error {
  constructor(message, code, sub, meter) { super(message); this.code = code; this.sub = sub; this.meter = meter; }
}

const parse = (h) => { try { return h ? JSON.parse(h) : null; } catch { return null; } };

// the highest percentage in each header: app = the whole app's hour, buc = this Instagram account; wait = minutes until Meta answers again
function read(meter, res) {
  meter.calls++;
  const app = parse(res.headers.get("x-app-usage"));
  if (app) meter.app = Math.max(meter.app || 0, ...["call_count", "total_cputime", "total_time"].map((k) => Number(app[k]) || 0));
  const buc = parse(res.headers.get("x-business-use-case-usage"));
  if (buc) for (const list of Object.values(buc)) for (const x of Array.isArray(list) ? list : []) {
    meter.buc = Math.max(meter.buc || 0, ...["call_count", "total_cputime", "total_time"].map((k) => Number(x[k]) || 0));
    meter.wait = Math.max(meter.wait || 0, Number(x.estimated_time_to_regain_access) || 0);
  }
}

async function get(path, params, token, meter) {
  const u = new URL(`${GRAPH}/${path}`);
  for (const [k, v] of Object.entries(params)) if (v !== "" && v != null) u.searchParams.set(k, v);
  let r, v;
  try {
    r = await fetch(u, { headers: { authorization: `Bearer ${token}` } });
  } catch {
    meter.calls++;
    throw new MetaError("Could not reach Meta", 0, 0, meter);
  }
  read(meter, r);
  v = await r.json().catch(() => ({}));
  if (!r.ok || v.error) {
    const e = v.error || {};
    throw new MetaError(String(e.error_user_msg || e.message || `Meta answered ${r.status}`).slice(0, 300), Number(e.code) || r.status, Number(e.error_subcode) || 0, meter);
  }
  return v;
}

async function tokenOf(env, igId) {
  const row = await env.DB.prepare("SELECT token FROM accounts WHERE id = ?").bind(`instagram:${igId}`).first();
  if (!row) throw new MetaError("That Instagram account is not connected", 1001, 0, { calls: 0 });
  return open(env, row.token);
}

const TOO_MUCH = /reduce the amount of data|unknown error/i;
const after = (v) => (v.paging && v.paging.next && v.paging.cursors && v.paging.cursors.after) || "";
const who = (c) => c.username || (c.from && c.from.username) || "";
const when = (t) => Date.parse(t) || 0;

const READS = {
  async profile(id, q, token, m) {
    const v = await get(id, { fields: "username,name,followers_count,follows_count,media_count" }, token, m);
    return { username: v.username || "", name: v.name || "", followers: v.followers_count ?? null, following: v.follows_count ?? null, posts: v.media_count ?? null };
  },
  async media(id, q, token, m) {
    const v = await get(`${id}/media`, { fields: "id,timestamp,permalink,media_type,like_count,comments_count", limit: "50", after: q.after }, token, m);
    return { items: (v.data || []).map((x) => ({ id: x.id, at: when(x.timestamp), link: x.permalink || "", type: x.media_type || "", likes: x.like_count ?? null, comments: x.comments_count ?? null })), after: after(v) };
  },
  async comments(id, q, token, m) {
    const v = await get(`${q.media}/comments`, { fields: "id,username,from,timestamp,replies.limit(50){id,username,from,timestamp}", limit: "50", after: q.after }, token, m);
    const items = [];
    for (const c of v.data || []) {
      items.push({ id: c.id, u: who(c), at: when(c.timestamp) });
      for (const r of (c.replies && c.replies.data) || []) items.push({ id: r.id, u: who(r), at: when(r.timestamp) });
    }
    return { items, after: after(v) };
  },
  // the person's own posts with a short caption, for Post Stats
  async posts(id, q, token, m) {
    const v = await get(`${id}/media`, { fields: "id,timestamp,permalink,media_type,caption,like_count,comments_count", limit: "50", after: q.after }, token, m);
    return { items: (v.data || []).map((x) => ({ id: x.id, at: when(x.timestamp), link: x.permalink || "", type: x.media_type || "", text: String(x.caption || "").slice(0, 200), likes: x.like_count ?? null, comments: x.comments_count ?? null })), after: after(v) };
  },
  // one post's numbers; Meta refuses metrics a post type does not have, so smaller sets are tried
  async stats(id, q, token, m) {
    let last;
    for (const metric of ["views,reach,saved,shares,total_interactions", "views,reach,saved", "reach"]) {
      try {
        const v = await get(`${q.media}/insights`, { metric }, token, m);
        const out = {};
        for (const d of v.data || []) out[d.name] = Number(((d.values || [])[0] || {}).value ?? (d.total_value || {}).value) || 0;
        return { stats: out };
      } catch (e) { last = e; }
    }
    throw last;
  },
  // the comments on one own post, with their words (see the top of this file)
  async talk(id, q, token, m) {
    const v = await get(`${q.media}/comments`, { fields: "id,username,from,timestamp,text,replies.limit(50){id,username,from,timestamp,text}", limit: "50", after: q.after }, token, m);
    const items = [];
    for (const c of v.data || []) {
      items.push({ id: c.id, u: who(c), at: when(c.timestamp), text: String(c.text || "").slice(0, 2000) });
      for (const r of (c.replies && c.replies.data) || []) items.push({ id: r.id, u: who(r), at: when(r.timestamp), text: String(r.text || "").slice(0, 2000), reply: c.id });
    }
    return { items, after: after(v) };
  },
  async tags(id, q, token, m) {
    const v = await get(`${id}/tags`, { fields: "id,username,timestamp,permalink", limit: "50", after: q.after }, token, m);
    return { items: (v.data || []).map((x) => ({ id: x.id, u: x.username || "", at: when(x.timestamp), link: x.permalink || "" })), after: after(v) };
  },
  // who wrote and when, never what
  async dms(id, q, token, m) {
    const pages = await get("me/accounts", { fields: "id,access_token,instagram_business_account", limit: "100" }, token, m);
    const page = (pages.data || []).find((p) => p.instagram_business_account && p.instagram_business_account.id === id);
    const tok = page ? page.access_token : token, root = page ? page.id : id;
    // asking for chats and their messages in one go is refused ("reduce the amount of data"): first the list, then each chat
    let v, last;
    for (const n of [5, 1]) {
      try {
        v = await get(`${root}/conversations`, { platform: "instagram", fields: "id,updated_time", limit: String(n), after: q.after }, tok, m);
        break;
      } catch (e) {
        last = e;
        if (!TOO_MUCH.test(e.message)) throw e;
      }
    }
    if (!v) throw last;
    const items = await Promise.all((v.data || []).map(async (c) => {
      const updated = when(c.updated_time);
      if (updated && updated < Number(q.since || 0)) return { id: c.id, updated, items: [] }; // nothing new: not asked for
      for (const n of [20, 5, 1]) {
        try {
          const t = await get(c.id, { fields: `participants,messages.limit(${n}){id,from,created_time}` }, tok, m);
          const people = Object.fromEntries(((t.participants && t.participants.data) || []).map((p) => [p.id, p.username || ""]));
          return { id: c.id, updated, items: ((t.messages && t.messages.data) || []).filter((x) => x.from && x.from.id !== id)
            .map((x) => ({ id: x.id, u: x.from.username || people[x.from.id] || "", at: when(x.created_time) })) };
        } catch (e) {
          if (!TOO_MUCH.test(e.message)) throw e;
        }
      }
      return { id: c.id, updated, items: [], skipped: true };
    }));
    return { items, after: after(v) };
  },
  async audience(id, q, token, m) {
    const v = await get(`${id}/insights`, { metric: "follower_demographics", period: "lifetime", metric_type: "total_value", breakdown: q.by }, token, m);
    const b = (((v.data || [])[0] || {}).total_value || {}).breakdowns || [];
    return { by: q.by, items: ((b[0] || {}).results || []).map((x) => ({ k: (x.dimension_values || []).join(" "), n: Number(x.value) || 0 })) };
  },
  // a personal, private, age-gated or missing account is not an error: Meta just does not show it
  async discover(id, q, token, m) {
    const media = q.media === "1" ? ",media.limit(12){timestamp,media_type,like_count,comments_count,permalink}" : "";
    let v;
    try {
      v = await get(id, { fields: `business_discovery.username(${q.u}){username,name,biography,website,followers_count,follows_count,media_count${media}}` }, token, m);
    } catch (e) {
      if (e.code === 110 || e.sub === 2207013) return { found: false };
      throw e;
    }
    const d = v.business_discovery;
    if (!d) return { found: false };
    return { found: true, u: d.username || q.u, name: d.name || "", bio: d.biography || "", web: d.website || "", followers: d.followers_count ?? null, following: d.follows_count ?? null, posts: d.media_count ?? null,
      media: ((d.media && d.media.data) || []).map((x) => ({ at: when(x.timestamp), type: x.media_type || "", likes: x.like_count ?? null, comments: x.comments_count ?? null, link: x.permalink || "" })) };
  },
};

const OK = {
  after: /^[A-Za-z0-9_=-]{0,600}$/, media: /^\d{0,30}$/, u: /^[A-Za-z0-9._]{1,30}$/, by: /^(country|city|age|gender)$/, since: /^\d{0,14}$/,
};

// always 200 with ok: true or false, so the Desk also gets the rate-limit numbers of a call that failed
export async function handle(env, igId, what, params) {
  const run = Object.hasOwn(READS, what) ? READS[what] : null;
  const q = { after: params.get("after") || "", media: params.get("media") || "", u: params.get("u") || "", by: params.get("by") || "", since: params.get("since") || "" };
  if (!run || !OK.after.test(q.after) || !OK.media.test(q.media) || !OK.since.test(q.since) || (["comments", "stats", "talk"].includes(what) && !q.media) || (what === "discover" && !OK.u.test(q.u)) || (what === "audience" && !OK.by.test(q.by))) {
    return { ok: false, error: "Not a question this Worker can ask", code: 1000, meter: { calls: 0 } };
  }
  const meter = { calls: 0, app: null, buc: null, wait: 0 };
  try {
    return { ok: true, ...(await run(igId, q, await tokenOf(env, igId), meter)), meter };
  } catch (e) {
    return { ok: false, error: e instanceof MetaError ? e.message : "go.tany.im had a problem", code: e.code || 0, sub: e.sub || 0, meter };
  }
}

// Threads: the person's own posts for Post Stats. With threads_basic only the list comes; numbers need
// threads_manage_insights, so a refusal there is answered as stats: null, not as an error.
const THREADS = "https://graph.threads.net/v1.0";
export async function threadsPosts(env, thId, params) {
  const meter = { calls: 0, app: null, buc: null, wait: 0 };
  const after_ = params.get("after") || "";
  if (!OK.after.test(after_)) return { ok: false, error: "Not a question this Worker can ask", code: 1000, meter };
  try {
    const row = await env.DB.prepare("SELECT token FROM accounts WHERE id = ?").bind(`threads:${thId}`).first();
    if (!row) throw new MetaError("That Threads account is not connected", 1001, 0, meter);
    const token = await open(env, row.token);
    const call = async (path, p) => {
      const u = new URL(`${THREADS}/${path}`);
      for (const [k, v] of Object.entries(p)) if (v) u.searchParams.set(k, v);
      u.searchParams.set("access_token", token);
      meter.calls++;
      const r = await fetch(u);
      const v = await r.json().catch(() => ({}));
      if (!r.ok || v.error) throw new MetaError(String((v.error && v.error.message) || `Threads answered ${r.status}`).slice(0, 300), Number(v.error && v.error.code) || r.status, 0, meter);
      return v;
    };
    const v = await call(`${thId}/threads`, { fields: "id,text,timestamp,permalink,media_type", limit: "50", after: after_ });
    const items = [];
    for (const x of v.data || []) {
      let stats = null;
      try {
        const s = await call(`${x.id}/insights`, { metric: "views,likes,replies,reposts,quotes" });
        stats = {};
        for (const d of s.data || []) stats[d.name] = Number(((d.values || [])[0] || {}).value ?? (d.total_value || {}).value) || 0;
      } catch { stats = null; }
      items.push({ id: x.id, at: when(x.timestamp), link: x.permalink || "", type: x.media_type || "", text: String(x.text || "").slice(0, 200), stats });
      if (stats === null) { for (const y of (v.data || []).slice(items.length)) items.push({ id: y.id, at: when(y.timestamp), link: y.permalink || "", type: y.media_type || "", text: String(y.text || "").slice(0, 200), stats: null }); break; }
    }
    return { ok: true, items, after: after(v), meter };
  } catch (e) {
    return { ok: false, error: e instanceof MetaError ? e.message : "go.tany.im had a problem", code: e.code || 0, meter };
  }
}
