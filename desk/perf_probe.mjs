// Desk performance probe (desk-lighten, 2026-12-25): headless Chrome over the DevTools protocol.
// Run through `python3 desk/perf.py run`, which starts a throwaway Desk server on a copy of the data first.
// Usage: node desk/perf_probe.mjs <url> <out.json>. It only reads the page; it never opens the real Desk on 4747.
import { spawn } from "node:child_process";
import fs from "node:fs";
const URL0 = process.argv[2] || "http://127.0.0.1:4755/";
const OUT = process.argv[3] || "probe.json";
if (/:4747\b/.test(URL0)) { console.error("Not the real Desk (4747): use python3 desk/perf.py run"); process.exit(2); }
const CHROME = process.env.CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const PORT = process.env.CDP_PORT || "9333";
const prof = (process.env.PERF_TMP || "/tmp") + "/desk-perf-chrome-" + process.pid;
const ch = spawn(CHROME, ["--headless=new", "--remote-debugging-port=" + PORT, "--user-data-dir=" + prof, "--window-size=1280,900", "--no-first-run", "about:blank"], { stdio: "ignore" });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let ws;
for (let i = 0; i < 50; i++) { try { const j = await (await fetch("http://127.0.0.1:" + PORT + "/json")).json(); const p = j.find(x => x.type === "page"); if (p) { ws = new WebSocket(p.webSocketDebuggerUrl); break; } } catch {} await sleep(200); }
if (!ws) { ch.kill(); console.error("Chrome did not start"); process.exit(3); }
setTimeout(() => { console.error("probe timed out"); ch.kill(); process.exit(4); }, 150000).unref();
await new Promise(r => ws.onopen = r);
let id = 0; const wait = new Map(); const events = [];
ws.onmessage = m => { const d = JSON.parse(m.data); if (d.id && wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } else events.push(d); };
const send = (method, params = {}) => new Promise(r => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (expr) => { const r = await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true }); if (r.result?.exceptionDetails) return { err: r.result.exceptionDetails.text + " " + (r.result.exceptionDetails.exception?.description || "") }; return r.result?.result?.value; };

try {
await send("Page.enable"); await send("Runtime.enable"); await send("Profiler.enable");
await send("Profiler.setSamplingInterval", { interval: 200 });
await send("Page.addScriptToEvaluateOnNewDocument", { source: `window.__lt=[];try{new PerformanceObserver(l=>{for(const e of l.getEntries())window.__lt.push([Math.round(e.startTime),Math.round(e.duration)])}).observe({type:'longtask',buffered:true})}catch(e){}` });

function hot(profile, top = 25) {
  const self = new Map(); const byId = new Map(profile.nodes.map(n => [n.id, n]));
  const dt = profile.timeDeltas; const cnt = new Map();
  profile.samples.forEach((s, i) => cnt.set(s, (cnt.get(s) || 0) + (dt[i] || 0)));
  for (const [nid, us] of cnt) { const n = byId.get(nid); const f = n.callFrame; const k = (f.functionName || "(anon)") + ":" + (f.lineNumber + 1) + " " + (f.url || "").split("/").pop().slice(0, 30); self.set(k, (self.get(k) || 0) + us); }
  return [...self].sort((a, b) => b[1] - a[1]).slice(0, top).map(([k, us]) => [k, Math.round(us / 1000)]);
}
const res = { url: URL0, at: new Date().toISOString() };
await send("Profiler.start");
const t0 = Date.now();
await send("Page.navigate", { url: URL0 });
for (let i = 0; i < 100; i++) { await sleep(100); if (events.find(e => e.method === "Page.loadEventFired")) break; }
res.loadMs = Date.now() - t0;
// wait until the main thread is quiet: a 50ms setTimeout comes back within 70ms
const quiet = `new Promise(r=>{const s=performance.now();let last=s;(function k(){const a=performance.now();setTimeout(()=>{const b=performance.now();if(b-a<70&&b-s>300){r(Math.round(a))}else k()},50)})()})`;
res.quietAt = await ev(quiet);
res.longTasksLoad = await ev("window.__lt.slice()");
const p1 = await send("Profiler.stop"); res.hotLoad = hot(p1.result.profile);
res.nodes = await ev("document.getElementsByTagName('*').length");

const views = (process.env.VIEWS || "#tasks,#home,#calendar,#notes,#cards,#words,#translate,#reflect,#tasks,#home").split(",");
res.switches = [];
await send("Profiler.start");
for (const v of views) {
  const r = await ev(`new Promise(r=>{window.__lt=[];const s=performance.now();location.hash=${JSON.stringify(v)};requestAnimationFrame(()=>setTimeout(()=>{r({ms:Math.round(performance.now()-s),nodes:document.getElementsByTagName('*').length})},0))})`);
  await sleep(600);
  const lt = await ev("window.__lt.slice()");
  res.switches.push({ view: v, ...r, longTasks: lt });
}
const p2 = await send("Profiler.stop"); res.hotSwitch = hot(p2.result.profile);
// typing in search
await ev(`location.hash='#home'`); await sleep(500);
res.search = await ev(`new Promise(async r=>{document.dispatchEvent(new KeyboardEvent('keydown',{key:'/',bubbles:true}));await new Promise(x=>setTimeout(x,300));const i=document.activeElement;if(!i||!('value' in i))return r({err:'no input',tag:i&&i.tagName});const out=[];for(const ch of 'meeting'){const s=performance.now();i.value+=ch;i.dispatchEvent(new Event('input',{bubbles:true}));await new Promise(x=>requestAnimationFrame(()=>setTimeout(x,0)));out.push(Math.round(performance.now()-s))}r(out)})`);
// idle CPU over 10s
await send("Profiler.start"); await sleep(10000); const p3 = await send("Profiler.stop");
const pr = p3.result.profile; const idleNode = pr.nodes.find(n => n.callFrame.functionName === "(idle)")?.id;
let busy = 0, all = 0; pr.samples.forEach((s, i) => { all += pr.timeDeltas[i] || 0; if (s !== idleNode && pr.nodes.find(n=>n.id===s).callFrame.functionName!=="(program)") busy += pr.timeDeltas[i] || 0; });
res.idleBusyMsPer10s = Math.round(busy / 1000); res.hotIdle = hot(pr, 10);
res.errors = events.filter(e => e.method === "Runtime.exceptionThrown").map(e => e.params.exceptionDetails.exception?.description?.slice(0, 200)).slice(0, 5);
fs.writeFileSync(OUT, JSON.stringify(res, null, 1));
console.log(JSON.stringify({ loadMs: res.loadMs, quietAt: res.quietAt, nodes: res.nodes, longLoad: res.longTasksLoad.slice(0, 8), switches: res.switches.map(s => [s.view, s.ms, s.longTasks.map(x => x[1])]), search: res.search, idleBusy: res.idleBusyMsPer10s, errors: res.errors }, null, 0));
} finally { try { ws.close(); } catch {} ch.kill(); }
