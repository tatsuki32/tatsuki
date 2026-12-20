// Desk Learn videos: the newest videos of a YouTube channel, read on Cloudflare's side
// (YouTube is blocked on Tatsuki's Mac on purpose, so the Mac never opens it).
// Only public data: YouTube's own channel feed (feeds/videos.xml). Nothing is stored here.

const UA = "Mozilla/5.0 (compatible; TatsukiDesk/1.0)";
const ID_RE = /^UC[A-Za-z0-9_-]{22}$/;
const HANDLE_RE = /^@?[A-Za-z0-9._\-\u0080-￿]{2,100}$/;

const unxml = (s) => String(s || "")
  .replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, "$1")
  .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, "&");

const tag = (xml, name) => { const m = xml.match(new RegExp(`<${name}[^>]*>([\\s\\S]*?)</${name}>`)); return m ? unxml(m[1]).trim() : ""; };

// "@handle" or "UC…" -> channel id, or "" when it cannot be found.
export async function resolve(c) {
  c = String(c || "").trim();
  if (ID_RE.test(c)) return c;
  if (!HANDLE_RE.test(c)) return "";
  const handle = c.startsWith("@") ? c : "@" + c;
  const r = await fetch(`https://www.youtube.com/${encodeURIComponent(handle).replace(/%40/, "@")}`, {
    headers: { "user-agent": UA, "accept-language": "en" },
  });
  if (!r.ok) return "";
  const html = await r.text();
  const m = html.match(/<link rel="canonical" href="https:\/\/www\.youtube\.com\/channel\/(UC[A-Za-z0-9_-]{22})"/)
    || html.match(/"externalId":"(UC[A-Za-z0-9_-]{22})"/)
    || html.match(/"channelId":"(UC[A-Za-z0-9_-]{22})"/);
  return m ? m[1] : "";
}

export function parseFeed(xml) {
  const name = tag(xml.split("<entry>")[0], "name");
  const videos = [];
  for (const part of xml.split("<entry>").slice(1)) {
    const id = tag(part, "yt:videoId");
    if (!/^[A-Za-z0-9_-]{11}$/.test(id)) continue;
    const link = (part.match(/<link rel="alternate" href="([^"]+)"/) || [])[1] || "";
    videos.push({ id, title: tag(part, "title").slice(0, 300), published: tag(part, "published"), short: link.includes("/shorts/") });
  }
  return { name, videos };
}

export async function feed(params) {
  const c = params.get("c") || "";
  const id = await resolve(c);
  if (!id) return { error: "channel not found" };
  const r = await fetch(`https://www.youtube.com/feeds/videos.xml?channel_id=${id}`, { headers: { "user-agent": UA } });
  if (!r.ok) return { error: `feed ${r.status}`, channelId: id };
  return { channelId: id, ...parseFeed(await r.text()) };
}
