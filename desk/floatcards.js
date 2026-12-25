/* Tatsuki's Desk — Floating words (desk/floatcards.py).
   Words to learn pop up one by one ("pon pon pon"), each in its own small popup at a random spot, and fade.
   Recall first: a popup shows the word and its IPA; the meaning (Japanese, then English) stays hidden until he taps
   the popup, or until 40% of its time has passed. Then OK (learn it: it comes back) / Got it (never again).
   Every 3rd round the server adds `cheer`: after the words fade, a short note of praise (today / this month).
   One file for every surface: the Desk page, the Transcribe page and the Site Timer extension (a copy).

   FloatWords.start({
     surface: "desk" | "transcribe" | "chrome",
     request(method, path, body) -> Promise<json>   // optional; fetch() on the same origin by default
     skip() -> bool                                  // optional; true = stay quiet now (a dialog is open, ...)
     bottom() -> px                                  // optional; space to keep free at the bottom edge
     tokens: true                                    // optional; take the page's --surface/--ink/... colours
   })

   Only a page that is in front and visible asks the server, every 30 seconds. The server keeps one clock for
   all surfaces, so a round shows in one place only. Everything is drawn in shadow roots so no page's styles
   leak in or out; the Desk's colour tokens still reach them (CSS variables cross the shadow boundary). */
(function () {
  "use strict";
  if (window.FloatWords) return;
  const POLL = 30000;
  const GAP = 180; // ms between popups of one round
  const LANGS = { en: "English", ru: "Russian", eo: "Esperanto", de: "German", sr: "Serbian", es: "Spanish", fr: "French",
    vi: "Vietnamese", ja: "Japanese", zh: "Chinese", ko: "Korean", it: "Italian", pt: "Portuguese", ar: "Arabic", uk: "Ukrainian",
    tok: "Toki Pona" };
  const STEP_TEXT = ["10 min", "1 hour", "4 hours", "1 day", "3 days", "7 days"];
  const CSS = `
:host{all:initial;--fw-bg:#26282d;--fw-bg2:#30323a;--fw-ink:#f2f2f4;--fw-muted:#a0a1aa;--fw-line:#3b3d45;--fw-accent:#e2b866}
.fw{position:fixed;z-index:2147483000;width:min(232px,calc(100vw - 32px));box-sizing:border-box;cursor:default;
  font:14px/1.4 -apple-system,BlinkMacSystemFont,system-ui,"Helvetica Neue","Segoe UI","Hiragino Sans","Hiragino Kaku Gothic ProN",sans-serif;
  color:var(--fw-ink);background:var(--fw-bg);border:1px solid var(--fw-line);border-radius:12px;
  box-shadow:0 8px 24px rgba(0,0,0,.35);padding:8px 16px 8px;opacity:0;transform:scale(.6);
  transition:opacity .25s ease,transform .45s cubic-bezier(.34,1.56,.64,1)}
.fw.in{opacity:1;transform:none}
.fw.out{opacity:0;transform:translateY(-12px) scale(.96);transition:opacity 1s ease,transform 1.2s ease}
.top{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:0 -8px 0 0}
.lbl{font-size:12px;color:var(--fw-muted);letter-spacing:.02em}
.x{all:unset;cursor:pointer;color:var(--fw-muted);font-size:14px;line-height:1;width:24px;height:24px;display:grid;place-items:center;border-radius:8px}
.x:hover,.x:focus-visible{background:var(--fw-bg2);color:var(--fw-ink)}
.term{display:block;font-size:20px;font-weight:700;overflow-wrap:anywhere;margin-top:4px}
.ipa{font-size:14px;color:var(--fw-muted)}
.m{font-size:14px;overflow-wrap:anywhere;margin-top:4px;padding:4px 8px;border-radius:8px;background:var(--fw-bg2);
  transition:filter .3s ease,color .3s ease}
.m .en{color:var(--fw-muted)}
.fw:not(.shown) .m{filter:blur(6px);color:transparent;cursor:pointer;user-select:none}
.hint{font-size:12px;color:var(--fw-muted);margin-top:4px}
.fw.shown .hint{display:none}
.b{display:none;gap:8px;margin-top:8px;align-items:center}
.fw.shown .b{display:flex}
button.k{all:unset;cursor:pointer;font-size:12px;font-weight:700;padding:4px 12px;min-height:24px;border-radius:999px;
  border:1px solid var(--fw-line);color:var(--fw-ink);text-align:center}
button.k.ok{border-color:var(--fw-accent);color:var(--fw-accent)}
button.k:hover,button.k:focus-visible{background:var(--fw-bg2)}
.done{font-size:12px;color:var(--fw-muted)}
.cheer{width:min(288px,calc(100vw - 32px))}
.cheer .big{font-size:20px;font-weight:700;margin:4px 0 0}
.cheer .nums{display:flex;gap:16px;margin:8px 0 4px}
.cheer .n{font-size:28px;font-weight:700;color:var(--fw-accent);line-height:1.1}
.cheer .u{font-size:12px;color:var(--fw-muted)}
@media (prefers-reduced-motion:reduce){.fw,.fw.out{transform:none!important;transition:opacity .3s ease!important}}`;

  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]); }

  function start(cfg) {
    cfg = cfg || {};
    const surface = cfg.surface || "desk";
    const request = cfg.request || ((method, path, body) => fetch(path, {
      method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined, cache: "no-store"
    }).then(r => r.ok ? r.json() : null));
    const skip = cfg.skip || (() => false);
    const bottom = cfg.bottom || (() => 16);
    let pops = [], timer = 0, cheerNext = null, placed = [], waits = [];

    // one popup: its own shadow host, its own timer (paused while the pointer is on it)
    function makePop(html, cls, ms, onTick) {
      const host = document.createElement("div");
      host.setAttribute("data-floatwords", "");
      if (cfg.tokens) host.style.cssText = "--fw-bg:var(--surface,#26282d);--fw-bg2:var(--surface-2,#30323a);--fw-ink:var(--ink,#f2f2f4);--fw-muted:var(--muted,#a0a1aa);--fw-line:var(--line,#3b3d45);--fw-accent:var(--accent,#e2b866)";
      const root = host.attachShadow({ mode: "open" });
      root.innerHTML = `<style>${CSS}</style><div class="fw ${cls}" role="status" aria-live="polite">${html}</div>`;
      const box = root.querySelector(".fw");
      const pop = { host, root, box, left: ms, total: ms, paused: false, tick: 0 };
      box.addEventListener("mouseenter", () => { pop.paused = true; });
      box.addEventListener("mouseleave", () => { pop.paused = false; });
      box.addEventListener("focusin", () => { pop.paused = true; });
      box.addEventListener("focusout", () => { pop.paused = false; });
      const x = root.querySelector(".x"); if (x) x.onclick = e => { e.stopPropagation(); closePop(pop, true); };
      document.documentElement.appendChild(host);
      pop.spot = place(box);
      requestAnimationFrame(() => requestAnimationFrame(() => box.classList.add("in")));
      pop.tick = setInterval(() => {
        if (pop.paused || document.visibilityState !== "visible") return;
        pop.left -= 250;
        if (onTick) onTick(pop);
        if (pop.left <= 0) closePop(pop, true);
      }, 250);
      pops.push(pop);
      return pop;
    }

    function closePop(pop, fade) {
      if (!pops.includes(pop)) return;
      pops = pops.filter(p => p !== pop);
      clearInterval(pop.tick);
      placed = placed.filter(p => p !== pop.spot);
      if (fade) { pop.box.classList.remove("in"); pop.box.classList.add("out"); setTimeout(() => pop.host.remove(), 1200); }
      else pop.host.remove();
      if (!pops.length && !waits.length && cheerNext) { const c = cheerNext; cheerNext = null; setTimeout(() => showCheer(c), fade ? 1200 : 0); }
    }

    function closeAll(fade) {
      waits.forEach(clearTimeout); waits = [];
      pops.slice().forEach(p => closePop(p, fade));
    }

    // a random free spot that stays on screen and does not cover another popup of this round
    function place(box) {
      const vw = window.innerWidth, vh = window.innerHeight, w = box.offsetWidth || 232, h = box.offsetHeight || 140;
      const low = bottom() || 16;
      let best = null;
      for (let i = 0; i < 40; i++) {
        const x = Math.round(16 + Math.random() * Math.max(0, vw - w - 32));
        const y = Math.round(16 + Math.random() * Math.max(0, vh - h - low - 16));
        const hit = placed.filter(p => x < p.x + p.w + 8 && p.x < x + w + 8 && y < p.y + p.h + 8 && p.y < y + h + 8).length;
        if (!best || hit < best.hit) best = { x, y, hit };
        if (!hit) break;
      }
      box.style.left = best.x + "px"; box.style.top = best.y + "px";
      const spot = { x: best.x, y: best.y, w, h };
      placed.push(spot);
      return spot;
    }

    function reveal(pop) { pop.box.classList.add("shown"); }

    function wordPop(c, seconds) {
      const ipa = c.ipa ? `<div class="ipa">/${esc(String(c.ipa).replace(/^\/|\/$/g, ""))}/</div>` : "";
      const html = `<div class="top"><span class="lbl">${esc(LANGS[c.lang] || c.lang)}</span><button class="x" aria-label="Close" title="Close">✕</button></div>
        <span class="term" lang="${esc(c.lang)}">${esc(c.term)}</span>${ipa}
        <div class="m" title="Tap to see the meaning">${esc(c.meaning)}${c.meaningEn ? ` <span class="en">· ${esc(c.meaningEn)}</span>` : ""}</div>
        <div class="hint">Say the meaning, then tap</div>
        <div class="b"><button class="k ok" data-act="ok" title="I want to learn this: it comes back a few more times">OK</button>
          <button class="k" data-act="known" title="I know this: it will not float again">Got it</button></div>`;
      const ms = (seconds || 25) * 1000;
      const pop = makePop(html, "", ms, p => { if (p.left <= p.total * 0.6) reveal(p); });
      pop.box.setAttribute("aria-label", `Word to learn: ${c.term}`);
      pop.box.addEventListener("click", e => { if (!e.target.closest("button")) { reveal(pop); if (pop.left < 6000) pop.left = 6000; } });
      pop.root.querySelectorAll("[data-act]").forEach(b => b.onclick = async () => {
        const act = b.dataset.act, row = pop.root.querySelector(".b");
        row.innerHTML = `<span class="done">Saving…</span>`;
        let r = null;
        try { r = await request("POST", `/api/floatcards/${encodeURIComponent(c.id)}/${act}`, { surface }); } catch (e) { r = null; }
        row.innerHTML = `<span class="done">${!r ? "Could not save" : act === "known" ? "Won't show again"
          : r.state === "done" ? "Learned. Back to the usual order" : `Back in ${STEP_TEXT[r.step] || "a while"}`}</span>`;
        setTimeout(() => closePop(pop, true), 1200);
      });
    }

    function showCheer(c) {
      if (pops.length) return;
      placed = [];
      makePop(`<div class="top"><span class="lbl">Floating words</span><button class="x" aria-label="Close" title="Close">✕</button></div>
        <div class="big">${esc(c.text || "Nice work.")}</div>
        <div class="nums"><div><div class="n">${Number(c.today) || 0}</div><div class="u">words today</div></div>
          <div><div class="n">${Number(c.month) || 0}</div><div class="u">words this month</div></div>
          ${c.ok ? `<div><div class="n">${Number(c.ok)}</div><div class="u">OK today</div></div>` : ""}</div>`, "cheer", 7000);
    }

    function show(data) {
      cheerNext = null;
      closeAll(false);
      placed = [];
      const cards = data.cards || [];
      if (!cards.length) return;
      cheerNext = data.cheer || null;
      cards.forEach((c, i) => {
        const t = setTimeout(() => { waits = waits.filter(x => x !== t); wordPop(c, data.seconds); }, i * GAP);
        waits.push(t);
      });
    }

    async function poll(force) {
      if ((pops.length || waits.length) && !force) return;
      if (!force && (document.visibilityState !== "visible" || !document.hasFocus() || skip())) return;
      let data = null;
      try { data = await request("GET", `/api/floatcards/next?surface=${encodeURIComponent(surface)}${force ? "&force=1" : ""}`); } catch (e) { data = null; }
      if (data && data.cards && data.cards.length) show(data);
      return data;
    }

    clearInterval(timer);
    timer = setInterval(() => poll(false), POLL);
    setTimeout(() => poll(false), 4000);
    document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") setTimeout(() => poll(false), 1500); });
    return { showNow: () => poll(true), close: () => closeAll(true) };
  }

  window.FloatWords = { start };
})();
