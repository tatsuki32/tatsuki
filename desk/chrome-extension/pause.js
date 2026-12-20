// Pause before distracting sites (like the one sec app). Loaded by background.js.
// SNS and sites that are clearly not work get a wait screen once they have been opened 5 times today.
// The first wait is 15 s and every wait you sit through adds 15 s (up to 2 min) for that site today.
// After "Open", the site stays open for PASS_MIN minutes: switching tabs does not ask again.
const PAUSE_AFTER = 5;          // opens today before the wait starts
const WAIT_FIRST = 15, WAIT_STEP = 15, WAIT_MAX = 120;  // seconds
const PASS_MIN = 10;
const SNS = ["x.com", "twitter.com", "instagram.com", "threads.com", "threads.net", "tiktok.com", "facebook.com",
             "reddit.com", "linkedin.com", "pinterest.com"];
const NOT_WORK = [/(^|\.)amazon\./, /(^|\.)mercari\./, /(^|\.)shopee\./, /(^|\.)lazada\./, /(^|\.)aliexpress\./,
  /(^|\.)temu\./, /(^|\.)ebay\./, /(^|\.)netflix\./, /(^|\.)twitch\./, /(^|\.)nicovideo\./, /(^|\.)abema\./,
  /(^|\.)tver\./, /(^|\.)5ch\./, /(^|\.)2ch\./, /matome/, /(^|\.)9gag\./, /(^|\.)news\.yahoo\./, /^news\./];
// Never paused, whatever the counts say.
const NEVER = ["business.facebook.com", "adsmanager.facebook.com", "developers.facebook.com",
               "accountscenter.facebook.com"];

const today = () => new Date().toLocaleDateString("sv");  // YYYY-MM-DD on this Mac's clock
const siteOf = (host) => host.replace(/^www\.|^m\.|^mobile\./, "");
const under = (h, d) => h === d || h.endsWith("." + d);
function kindOf(site) {
  if (NEVER.some(d => under(site, d))) return null;
  const sns = SNS.find(d => under(site, d));
  if (sns) return {key: sns};
  if (NOT_WORK.some(rx => rx.test(site))) return {key: site};
  return null;
}

async function pState() {
  const {pause} = await chrome.storage.local.get("pause");
  let st = pause && pause.day === today() ? pause : {day: today(), opens: {}, waits: {}, quits: {}, passes: {}};
  return st;
}
const pSave = (st) => chrome.storage.local.set({pause: st});

function waitFor(st, key) {
  return Math.min(WAIT_MAX, WAIT_FIRST + WAIT_STEP * (st.waits[key] || 0));
}

// One redirect rule per paused site, one allow rule per open pass (higher priority).
async function pRules() {
  const st = await pState();
  const now = Date.now();
  for (const [k, end] of Object.entries(st.passes)) if (end <= now) delete st.passes[k];
  await pSave(st);
  const ext = chrome.runtime.getURL("wait.html");
  const rules = [];
  let id = 1;
  for (const [key, n] of Object.entries(st.opens)) {
    if (n < PAUSE_AFTER) continue;
    if (!kindOf(key) || !/^[a-z0-9.-]+$/.test(key)) continue;  // only sites we pause, plain hostnames
    const rx = "^https?://([^/]*\\.)?" + key.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "(/.*)?$";
    if (st.passes[key]) {
      rules.push({id: id++, priority: 2, action: {type: "allow"},
                  condition: {requestDomains: [key], resourceTypes: ["main_frame"]}});
      continue;
    }
    rules.push({id: id++, priority: 1,
      action: {type: "redirect", redirect: {regexSubstitution: ext + "#\\0"}},
      condition: {regexFilter: rx, resourceTypes: ["main_frame"], excludedRequestDomains: NEVER}});
  }
  const old = await chrome.declarativeNetRequest.getDynamicRules();
  await chrome.declarativeNetRequest.updateDynamicRules({removeRuleIds: old.map(r => r.id), addRules: rules});
  const next = Math.min(...Object.values(st.passes), Infinity);
  if (next !== Infinity) chrome.alarms.create("pause-pass", {when: next + 500});
}

// Count arrivals at a site (a new site in the tab, not reloads or moves inside the same site).
const lastSite = {};
chrome.webNavigation.onCommitted.addListener(async (d) => {
  if (d.frameId !== 0 || d.transitionType === "reload") return;
  let host;
  try { host = new URL(d.url).hostname; } catch { return; }
  if (!/^https?:/.test(d.url)) return;
  const site = siteOf(host), k = kindOf(site);
  const before = lastSite[d.tabId];
  lastSite[d.tabId] = k ? k.key : site;
  if (!k || before === k.key) return;
  const st = await pState();
  st.opens[k.key] = (st.opens[k.key] || 0) + 1;
  await pSave(st);
  if (st.opens[k.key] === PAUSE_AFTER) await pRules();
});
chrome.tabs.onRemoved.addListener((tabId) => { delete lastSite[tabId]; });

chrome.alarms.onAlarm.addListener((a) => { if (a.name === "pause-pass" || a.name === "pause-day") pRules(); });
chrome.alarms.create("pause-day", {periodInMinutes: 30});
chrome.runtime.onStartup.addListener(pRules);
chrome.runtime.onInstalled.addListener(pRules);

// The wait page talks to us.
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  (async () => {
    const st = await pState();
    let host = "";
    try { host = new URL(msg.url || "").hostname; } catch {}
    const k = kindOf(siteOf(host));
    const fromWait = sender.id === chrome.runtime.id && sender.frameId === 0
      && (sender.url || "").startsWith(chrome.runtime.getURL("wait.html"));
    if (!k || !fromWait) { reply({key: siteOf(host), wait: WAIT_FIRST, opens: 0, quits: 0}); return; }
    if (msg.type === "pause-info") {
      st.opens[k.key] = (st.opens[k.key] || 0) + 1;
      if (sender.tab) lastSite[sender.tab.id] = k.key;
      await pSave(st);
      reply({key: k.key, wait: waitFor(st, k.key), opens: st.opens[k.key], quits: st.quits[k.key] || 0});
    } else if (msg.type === "pause-open") {
      st.waits[k.key] = (st.waits[k.key] || 0) + 1;
      st.passes[k.key] = Date.now() + PASS_MIN * 60000;
      await pSave(st);
      await pRules();
      reply({ok: true});
    } else if (msg.type === "pause-quit") {
      st.quits[k.key] = (st.quits[k.key] || 0) + 1;
      await pSave(st);
      reply({ok: true});
      if (sender.tab) chrome.tabs.remove(sender.tab.id);
    }
  })();
  return true;
});
