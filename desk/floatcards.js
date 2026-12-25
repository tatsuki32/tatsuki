/* Tatsuki's Desk — Floating words (desk/floatcards.py).
   A few words to learn drift up at a random spot on the screen and fade by themselves.
   Every 3rd round the server adds `cheer`: after the words fade, a short note of praise (today / this month).
   One file for every surface: the Desk page, the Transcribe page and the Site Timer extension (a copy).

   FloatWords.start({
     surface: "desk" | "transcribe" | "chrome",
     request(method, path, body) -> Promise<json>   // optional; fetch() on the same origin by default
     skip() -> bool                                  // optional; true = stay quiet now (a dialog is open, ...)
     bottom() -> px                                  // optional; distance from the bottom edge
     tokens: true                                    // optional; take the page's --surface/--ink/... colours
   })

   Only a page that is in front and visible asks the server, every 30 seconds. The server keeps one clock for
   all surfaces, so a round shows in one place only. Everything is drawn in a shadow root so no page's styles
   leak in or out; the Desk's colour tokens still reach it (CSS variables cross the shadow boundary). */
(function () {
  "use strict";
  if (window.FloatWords) return;
  const POLL = 30000;
  const LANGS = { en: "English", ru: "Russian", eo: "Esperanto", de: "German", sr: "Serbian", es: "Spanish", fr: "French",
    vi: "Vietnamese", ja: "Japanese", zh: "Chinese", ko: "Korean", it: "Italian", pt: "Portuguese", ar: "Arabic", uk: "Ukrainian" };
  const STEP_TEXT = ["10 min", "1 hour", "4 hours", "1 day", "3 days", "7 days"];
  const CSS = `
:host{all:initial;--fw-bg:#26282d;--fw-bg2:#30323a;--fw-ink:#f2f2f4;--fw-muted:#a0a1aa;--fw-line:#3b3d45;--fw-accent:#e2b866}
.fw{position:fixed;z-index:2147483000;width:min(288px,calc(100vw - 32px));box-sizing:border-box;
  font:14px/1.4 -apple-system,BlinkMacSystemFont,system-ui,"Helvetica Neue","Segoe UI","Hiragino Sans","Hiragino Kaku Gothic ProN",sans-serif;
  color:var(--fw-ink);background:var(--fw-bg);border:1px solid var(--fw-line);border-radius:12px;
  box-shadow:0 8px 24px rgba(0,0,0,.35);padding:8px 16px 8px;opacity:0;transform:translateY(16px);
  transition:opacity .6s ease,transform .8s cubic-bezier(.2,.8,.2,1)}
.fw.in{opacity:1;transform:none}
.fw.out{opacity:0;transform:translateY(-12px);transition:opacity 1.2s ease,transform 1.4s ease}
.top{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:0 -8px 0 0}
.lbl{font-size:12px;color:var(--fw-muted);letter-spacing:.02em}
.x{all:unset;cursor:pointer;color:var(--fw-muted);font-size:16px;line-height:1;width:32px;height:32px;display:grid;place-items:center;border-radius:8px}
.x:hover,.x:focus-visible{background:var(--fw-bg2);color:var(--fw-ink)}
.w{padding:8px 0;border-top:1px solid var(--fw-line);opacity:0;transform:translateY(10px);
  transition:opacity .7s ease,transform .9s cubic-bezier(.2,.8,.2,1)}
.w:first-of-type{border-top:0}
.fw.in .w{opacity:1;transform:none}
.fw.in .w:nth-of-type(2){transition-delay:.15s}.fw.in .w:nth-of-type(3){transition-delay:.3s}
.fw.in .w:nth-of-type(4){transition-delay:.45s}.fw.in .w:nth-of-type(5){transition-delay:.6s}
.w.gone{opacity:.45}
.t{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}
.term{font-size:20px;font-weight:700;overflow-wrap:anywhere}
.lang{font-size:12px;color:var(--fw-muted)}
.ipa{font-size:14px;color:var(--fw-muted)}
.m{font-size:14px;overflow-wrap:anywhere}
.m .en{color:var(--fw-muted)}
.b{display:flex;gap:8px;margin-top:8px;align-items:center}
button.k{all:unset;cursor:pointer;font-size:12px;font-weight:700;padding:4px 12px;min-height:24px;border-radius:999px;
  border:1px solid var(--fw-line);color:var(--fw-ink);text-align:center}
button.k.ok{border-color:var(--fw-accent);color:var(--fw-accent)}
button.k:hover,button.k:focus-visible{background:var(--fw-bg2)}
.done{font-size:12px;color:var(--fw-muted)}
.cheer .big{font-size:20px;font-weight:700;margin:4px 0 0}
.cheer .nums{display:flex;gap:16px;margin:8px 0 4px}
.cheer .n{font-size:28px;font-weight:700;color:var(--fw-accent);line-height:1.1}
.cheer .u{font-size:12px;color:var(--fw-muted)}
@media (prefers-reduced-motion:reduce){.fw,.w,.fw.out{transform:none!important;transition:opacity .3s ease!important}}`;

  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]); }

  function start(cfg) {
    cfg = cfg || {};
    const surface = cfg.surface || "desk";
    const request = cfg.request || ((method, path, body) => fetch(path, {
      method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined, cache: "no-store"
    }).then(r => r.ok ? r.json() : null));
    const skip = cfg.skip || (() => false);
    const bottom = cfg.bottom || (() => 16);
    let host = null, timer = 0, left = 0, paused = false, ticking = 0, cheerNext = null;

    function close(fade) {
      if (!host) return;
      const h = host; host = null; clearInterval(ticking);
      if (cheerNext) { const c = cheerNext; cheerNext = null; setTimeout(() => showCheer(c), fade ? 1500 : 0); }
      const el = h.shadowRoot && h.shadowRoot.querySelector(".fw");
      if (fade && el) { el.classList.remove("in"); el.classList.add("out"); setTimeout(() => h.remove(), 1400); }
      else h.remove();
    }

    // a random spot that stays on screen; narrow screens (a phone) keep the bottom edge
    function place(box) {
      const vw = window.innerWidth, vh = window.innerHeight, w = box.offsetWidth || 288, h = box.offsetHeight || 200;
      const low = bottom() || 16;
      if (vw < 700 || vh < h + low + 48) { box.style.right = "16px"; box.style.bottom = low + "px"; return; }
      const x = 16 + Math.random() * Math.max(0, vw - w - 32);
      const y = 16 + Math.random() * Math.max(0, vh - h - low - 16);
      box.style.left = Math.round(x) + "px"; box.style.top = Math.round(y) + "px";
    }

    function frame() {
      host = document.createElement("div");
      host.setAttribute("data-floatwords", "");
      if (cfg.tokens) host.style.cssText = "--fw-bg:var(--surface,#26282d);--fw-bg2:var(--surface-2,#30323a);--fw-ink:var(--ink,#f2f2f4);--fw-muted:var(--muted,#a0a1aa);--fw-line:var(--line,#3b3d45);--fw-accent:var(--accent,#e2b866)";
      return host.attachShadow({ mode: "open" });
    }

    function timed(box, ms) {
      document.documentElement.appendChild(host);
      place(box);
      box.addEventListener("mouseenter", () => { paused = true; });
      box.addEventListener("mouseleave", () => { paused = false; });
      requestAnimationFrame(() => requestAnimationFrame(() => box.classList.add("in")));
      left = ms;
      clearInterval(ticking);
      ticking = setInterval(() => {
        if (paused || document.visibilityState !== "visible") return;
        left -= 250;
        if (left <= 0) close(true);
      }, 250);
    }

    function showCheer(c) {
      if (host) return;
      const root = frame();
      root.innerHTML = `<style>${CSS}</style><div class="fw cheer" role="status" aria-live="polite" aria-label="Your progress">
        <div class="top"><span class="lbl">Floating words</span><button class="x" aria-label="Close" title="Close">✕</button></div>
        <div class="big">${esc(c.text || "Nice work.")}</div>
        <div class="nums"><div><div class="n">${Number(c.today) || 0}</div><div class="u">words today</div></div>
          <div><div class="n">${Number(c.month) || 0}</div><div class="u">words this month</div></div>
          ${c.ok ? `<div><div class="n">${Number(c.ok)}</div><div class="u">OK today</div></div>` : ""}</div></div>`;
      const box = root.querySelector(".fw");
      root.querySelector(".x").onclick = () => close(true);
      timed(box, 7000);
    }

    function show(data) {
      cheerNext = null;
      close(false);
      const cards = data.cards || [];
      if (!cards.length) return;
      cheerNext = data.cheer || null;
      const root = frame();
      const rows = cards.map(c => `<div class="w" data-id="${esc(c.id)}">
        <div class="t"><span class="term" lang="${esc(c.lang)}">${esc(c.term)}</span><span class="lang">${esc(LANGS[c.lang] || c.lang)}</span></div>
        ${c.ipa ? `<div class="ipa">/${esc(String(c.ipa).replace(/^\/|\/$/g, ""))}/</div>` : ""}
        <div class="m">${esc(c.meaning)}${c.meaningEn ? ` <span class="en">· ${esc(c.meaningEn)}</span>` : ""}</div>
        <div class="b"><button class="k ok" data-act="ok" title="I want to learn this: it comes back a few more times">OK</button>
          <button class="k" data-act="known" title="I know this: it will not float again">Got it</button></div></div>`).join("");
      root.innerHTML = `<style>${CSS}</style><div class="fw" role="status" aria-live="polite" aria-label="Words to learn">
        <div class="top"><span class="lbl">${c0(cards)}</span><button class="x" aria-label="Close" title="Close">✕</button></div>${rows}</div>`;
      const box = root.querySelector(".fw");
      root.querySelector(".x").onclick = () => close(true);
      box.addEventListener("focusin", () => { paused = true; });
      box.addEventListener("focusout", () => { paused = false; });
      root.querySelectorAll("[data-act]").forEach(b => b.onclick = async () => {
        const w = b.closest(".w"), id = w.dataset.id, act = b.dataset.act;
        w.querySelector(".b").innerHTML = `<span class="done">Saving…</span>`;
        let r = null;
        try { r = await request("POST", `/api/floatcards/${encodeURIComponent(id)}/${act}`, { surface }); } catch (e) { r = null; }
        const txt = !r ? "Could not save" : act === "known" ? "Won't show again"
          : r.state === "done" ? "Learned. Back to the usual order" : `Back in ${STEP_TEXT[r.step] || "a while"}`;
        w.querySelector(".b").innerHTML = `<span class="done">${txt}</span>`;
        w.classList.add("gone");
        if (!root.querySelector(".w:not(.gone)")) setTimeout(() => close(true), 1500);
      });
      timed(box, (data.seconds || 15) * 1000);
    }

    function c0(cards) { return cards.length === 1 ? "A word to learn" : `${cards.length} words to learn`; }

    async function poll(force) {
      if (host && !force) return;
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
    return { showNow: () => poll(true), close: () => close(true) };
  }

  window.FloatWords = { start };
})();
