/* Tatsuki's Desk — Floating words (desk/floatcards.py).
   A round is `groups` popups (4) of `per` words (3): they pop up one after another ("pon pon pon") at random spots
   that do not overlap, and fade. Recall first: each word shows with its language, part of speech and IPA; the
   meaning stays hidden until he taps (never by itself). Tap 1: a short English definition (an English-English
   dictionary). Tap 2: the Japanese meaning. Later taps switch between the two. A clearly different second meaning
   (English "company": a business / being with someone) shows under it. Then he says how well he knew it, word by
   word: Know it (never again) / Not sure (back in 3 days) / Forgot it (4 hours) / New to me (10 minutes, then
   spaced repetition). Words have a speaker button when a voice exists (English American, Portuguese Brazilian; eo, sr, sw, ky, tg by OmniVoice). A popup goes once its words are all answered, or when its time is up.
   Every 3rd round the server adds `cheer`: after the words fade, a short note of praise (today / this month).
   One file for every surface: the Desk page, the Transcribe page and the Site Timer extension (a copy).

   FloatWords.start({
     surface: "desk" | "transcribe" | "chrome",
     request(method, path, body) -> Promise<json>   // optional; fetch() on the same origin by default
     skip() -> bool                                  // optional; true = stay quiet now (a dialog is open, ...)
     bottom() -> px                                  // optional; space to keep free at the bottom edge
     tokens: true                                    // optional; take the page's --surface/--ink/... colours
     always: true                                    // optional; ask even without page focus (the Mac app's overlay)
     onRects(rects)                                  // optional; where the popups are now, [{x,y,w,h}] (the Mac app
                                                     // lets clicks through everywhere else)
     speak: "server" | "browser"                     // optional; the Mac's voice from /api/floatcards/speak (default
                                                     // on the Desk's own pages; only card ids, never free text) or the browser's (default with request)
   })

   Only a page that is in front and visible asks the server, every 30 seconds. The server keeps one clock for
   all surfaces, so a round shows in one place only. Everything is drawn in shadow roots so no page's styles
   leak in or out; the Desk's colour tokens still reach them (CSS variables cross the shadow boundary). */
(function () {
  "use strict";
  if (window.FloatWords) return;
  const POLL = 30000;
  const GAP = 220; // ms between popups of one round
  const LANGS = { en: "English", ru: "Russian", eo: "Esperanto", de: "German", sr: "Serbian", es: "Spanish", fr: "French",
    vi: "Vietnamese", ja: "Japanese", zh: "Chinese", ko: "Korean", it: "Italian", pt: "Portuguese", ar: "Arabic", uk: "Ukrainian",
    tok: "Toki Pona" };
  // every popup of a round gets its own colour (a fun mix; the text on the colour band stays dark for contrast)
  const COLORS = ["#ff7a7a", "#ffb35c", "#ffd84d", "#5fd39a", "#4fc3d9", "#6d9bff", "#b48cff", "#ff8ccf"];
  const POS_SHORT = { noun: "noun", verb: "verb", adjective: "adj.", adverb: "adv.", pronoun: "pron.", preposition: "prep.",
    conjunction: "conj.", interjection: "interj.", numeral: "num.", particle: "particle", article: "article", affix: "affix",
    phrase: "phrase", sentence: "sentence" };
  const STEP_TEXT = ["10 min", "1 hour", "4 hours", "1 day", "3 days", "7 days", "3 weeks", "2 months"];
  const GRADES = [["know", "Know it", "I know it 100%: it will not float again"],
    ["mostly", "Not sure", "I know it but not surely: back in a few days"],
    ["seen", "Forgot it", "I have seen it but forgot the meaning: back in a few hours"],
    ["new", "New to me", "I never met it: back in 10 minutes, then less and less often"]];
  const SPEAKER = `<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path fill="currentColor" d="M2 6h2.5L8 3v10L4.5 10H2z"/><path fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" d="M10.5 5.5a3.5 3.5 0 0 1 0 5M12.5 3.5a6.3 6.3 0 0 1 0 9"/></svg>`;
  const CSS = `
:host{all:initial;--fw-c:#e2b866;--fw-bg:#26282d;--fw-bg2:#30323a;--fw-ink:#f2f2f4;--fw-muted:#a0a1aa;--fw-line:#3b3d45;--fw-accent:#e2b866}
.fw{position:fixed;z-index:2147483000;width:min(248px,calc(100vw - 32px));box-sizing:border-box;cursor:default;
  font:14px/1.4 -apple-system,BlinkMacSystemFont,system-ui,"Helvetica Neue","Segoe UI","Hiragino Sans","Hiragino Kaku Gothic ProN",sans-serif;
  color:var(--fw-ink);background:var(--fw-bg);border:1px solid var(--fw-line);border-radius:12px;
  box-shadow:0 8px 24px rgba(0,0,0,.35);padding:8px 16px 8px;opacity:0;transform:scale(.6);
  transition:opacity .25s ease,transform .45s cubic-bezier(.34,1.56,.64,1)}
.fw.in{opacity:1;transform:none}
.fw.out{opacity:0;transform:translateY(-12px) scale(.96);transition:opacity 1s ease,transform 1.2s ease}
.fw{border-color:var(--fw-c);border-width:2px;overflow:hidden}
.top{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:-8px -16px 4px;padding:4px 8px 4px 16px;
  background:var(--fw-c);color:#1c1d21}
.lbl{font-size:12px;font-weight:700;letter-spacing:.02em}
.top .x{color:#1c1d21}
.top .x:hover,.top .x:focus-visible{background:rgba(0,0,0,.12);color:#1c1d21}
.term{color:var(--fw-c)}
.x{all:unset;cursor:pointer;color:var(--fw-muted);font-size:14px;line-height:1;width:24px;height:24px;display:grid;place-items:center;border-radius:8px}
.x:hover,.x:focus-visible{background:var(--fw-bg2);color:var(--fw-ink)}
.w{padding:6px 0;border-top:1px solid var(--fw-line)}
.w:first-of-type{border-top:0;padding-top:4px}
.w.gone{opacity:.45}
.t{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}
.term{font-size:18px;font-weight:700;overflow-wrap:anywhere}
.lang{font-size:12px;color:var(--fw-muted)}
.ipa{font-size:14px;color:var(--fw-muted)}
.m{font-size:14px;overflow-wrap:anywhere;margin-top:4px;padding:4px 8px;border-radius:8px;
  background:color-mix(in srgb,var(--fw-c) 16%,var(--fw-bg2));
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;
  transition:filter .3s ease,color .3s ease}
.m .en{color:var(--fw-muted)}
.m{cursor:pointer}
.w:not(.s1):not(.s2) .m{filter:blur(6px);color:transparent;user-select:none}
.m .j{display:none}
.w.s2 .m .d{display:none}
.w.s2 .m .j{display:inline}
.tag{font-size:10px;font-weight:700;letter-spacing:.04em;padding:0 4px;margin-right:4px;border-radius:4px;
  background:var(--fw-c);color:#1c1d21;vertical-align:1px}
.pos{font-size:12px;color:var(--fw-c);font-style:italic}
.hint{font-size:12px;color:var(--fw-muted)}
.b{display:none;grid-template-columns:1fr 1fr;gap:4px;margin-top:8px;align-items:center}
.w.s1 .b,.w.s2 .b{display:grid}
.b .done{grid-column:1/-1}
.alt{display:none;font-size:12px;color:var(--fw-muted);margin-top:4px;overflow-wrap:anywhere}
.alt b{color:var(--fw-ink);font-weight:700}
.w.s1 .alt.d,.w.s2 .alt.j{display:block}
.say{all:unset;cursor:pointer;color:var(--fw-c);width:24px;height:24px;display:inline-grid;place-items:center;border-radius:8px;align-self:center}
.say:hover,.say:focus-visible{background:var(--fw-bg2)}
.w.s1 .m,.w.s2 .m{-webkit-line-clamp:4}
button.k{all:unset;cursor:pointer;font-size:12px;font-weight:700;padding:4px 8px;min-height:24px;border-radius:999px;
  border:1px solid var(--fw-line);color:var(--fw-ink);text-align:center}
button.k.ok{border-color:var(--fw-c);background:var(--fw-c);color:#1c1d21}
button.k.ok:hover,button.k.ok:focus-visible{background:var(--fw-c);filter:brightness(1.1)}
button.k:hover,button.k:focus-visible{background:var(--fw-bg2)}
.done{font-size:12px;color:var(--fw-muted)}
.cheer{width:min(288px,calc(100vw - 32px))}
.cheer .big{font-size:20px;font-weight:700;margin:4px 0 0}
.cheer .nums{display:flex;gap:16px;margin:8px 0 4px}
.cheer .n{font-size:28px;font-weight:700;line-height:1.1}
.cheer .nums>div:nth-child(1) .n{color:#ffd84d}.cheer .nums>div:nth-child(2) .n{color:#5fd39a}.cheer .nums>div:nth-child(3) .n{color:#ff8ccf}
.cheer .u{font-size:12px;color:var(--fw-muted)}
@media (prefers-reduced-motion:reduce){.fw,.fw.out{transform:none!important;transition:opacity .3s ease!important}}`;

  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]); }

  function start(cfg) {
    cfg = cfg || {};
    const surface = cfg.surface || "desk";
    const request = cfg.request || ((method, path, body) => fetch(path, {
      method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined, cache: "no-store"
    }).then(r => r.ok ? r.json() : null));
    const work = /(^|\.)(meet\.google\.com|zoom\.us)$/.test(location.hostname);  // a work call: never here
    const skip = () => work || !!(cfg.skip && cfg.skip());
    const bottom = cfg.bottom || (() => 16);
    const speakMode = cfg.speak || (cfg.request ? "browser" : "server");
    let audio = null;
    const BCP = { en: "en-US", ru: "ru-RU", de: "de-DE", es: "es-ES", fr: "fr-FR", pt: "pt-BR", id: "id-ID", vi: "vi-VN",
      zh: "zh-CN", cmn: "zh-CN", hi: "hi-IN", ar: "ar", eo: "eo", sr: "sr", sw: "sw", ky: "ky", tg: "tg" };
    function play(src, c) {
      try { if (audio) audio.pause(); } catch (e) {}
      audio = new Audio(src);
      audio.play().catch(() => browserSay(c.term, c.lang));
    }
    function say(c) {
      if (cfg.audio) cfg.audio(c.id).then(u => u ? play(u, c) : browserSay(c.term, c.lang), () => browserSay(c.term, c.lang));  // Chrome: the Desk's voice through the extension
      else if (speakMode === "server") play(`/api/floatcards/speak?id=${encodeURIComponent(c.id)}`, c);
      else browserSay(c.term, c.lang);
    }
    function browserSay(text, lang) {
      if (!window.speechSynthesis) return;
      const want = BCP[lang] || lang;
      const vs = speechSynthesis.getVoices().filter(v => v.lang.replace("_", "-").startsWith(want));
      if (!vs.length) return;  // never read a word with another language's voice
      const best = vs.find(v => /google|premium|enhanced|samantha|milena/i.test(v.name)) || vs[0];
      const u = new SpeechSynthesisUtterance(text);
      u.lang = want; u.rate = 0.9; if (best) u.voice = best;
      speechSynthesis.cancel(); speechSynthesis.speak(u);
    }
    let pops = [], timer = 0, cheerNext = null, placed = [], waits = [], rectTimer = 0;

    function rects() {
      if (!cfg.onRects) return;
      cfg.onRects(pops.map(p => { const r = p.box.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height }; }));
    }
    function watchRects() {
      if (!cfg.onRects) return;
      clearInterval(rectTimer);
      rectTimer = setInterval(() => { rects(); if (!pops.length && !waits.length) clearInterval(rectTimer); }, 150);
    }

    // one popup: its own shadow host, its own timer (paused while the pointer is on it)
    function makePop(html, cls, ms, onTick, color) {
      const host = document.createElement("div");
      host.setAttribute("data-floatwords", "");
      if (cfg.tokens) host.style.cssText = "--fw-bg:var(--surface,#26282d);--fw-bg2:var(--surface-2,#30323a);--fw-ink:var(--ink,#f2f2f4);--fw-muted:var(--muted,#a0a1aa);--fw-line:var(--line,#3b3d45);--fw-accent:var(--accent,#e2b866)";
      const root = host.attachShadow({ mode: "open" });
      root.innerHTML = `<style>${CSS}</style><div class="fw ${cls}" role="status" aria-live="polite">${html}</div>`;
      const box = root.querySelector(".fw");
      box.style.setProperty("--fw-c", color || COLORS[Math.floor(Math.random() * COLORS.length)]);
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
        if (pop.paused || (!cfg.always && document.visibilityState !== "visible")) return;
        pop.left -= 250;
        if (onTick) onTick(pop);
        keepIn(pop);
        if (pop.left <= 0) closePop(pop, true);
      }, 250);
      pops.push(pop);
      watchRects();
      return pop;
    }

    // a popup grows when its meanings open; slide it up so its bottom never leaves the screen
    function keepIn(pop) {
      const r = pop.box.getBoundingClientRect(), vh = window.innerHeight, vw = window.innerWidth;
      if (r.bottom > vh - 8) pop.box.style.top = Math.max(8, Math.round(vh - 8 - r.height)) + "px";
      if (r.right > vw - 8) pop.box.style.left = Math.max(8, Math.round(vw - 8 - r.width)) + "px";
    }

    function closePop(pop, fade) {
      if (!pops.includes(pop)) return;
      pops = pops.filter(p => p !== pop);
      clearInterval(pop.tick);
      placed = placed.filter(p => p !== pop.spot);
      if (fade) { pop.box.classList.remove("in"); pop.box.classList.add("out"); setTimeout(() => pop.host.remove(), 1200); }
      else pop.host.remove();
      if (!pops.length) setTimeout(rects, 1300);
      if (!pops.length && !waits.length && cheerNext) { const c = cheerNext; cheerNext = null; setTimeout(() => showCheer(c), fade ? 1200 : 0); }
    }

    function closeAll(fade) {
      waits.forEach(clearTimeout); waits = [];
      pops.slice().forEach(p => closePop(p, fade));
    }

    // the screen is split into a grid (3 x 2 for 6 popups) and the cells shuffled each round; each popup drops at a
    // random spot inside its own cell, so they look scattered but never pile up. Narrow screens just stack lower.
    let cells = [];
    function layout(n) {
      const vw = window.innerWidth, vh = window.innerHeight;
      const cols = Math.max(1, Math.min(n, Math.round(Math.sqrt(n * vw / Math.max(vh, 1))))), rows = Math.ceil(n / cols);
      cells = [];
      for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) cells.push({ c, r, cols, rows });
      cells.sort(() => Math.random() - .5);
    }
    function place(box) {
      const vw = window.innerWidth, vh = window.innerHeight, w = box.offsetWidth || 248;
      const h = Math.round((box.offsetHeight || 300) * 1.3);  // room for the meanings and buttons that open later
      const low = bottom() || 16, top = 16, H = Math.max(h, vh - low - top);
      const cell = cells.shift();
      let x, y;
      if (cell) {
        const cw = (vw - 32) / cell.cols, ch = H / cell.rows;
        x = 16 + cell.c * cw + Math.random() * Math.max(0, cw - w);
        y = top + cell.r * ch + Math.random() * Math.max(0, ch - h);
      } else {
        x = 16 + Math.random() * Math.max(0, vw - w - 32);
        y = top + Math.random() * Math.max(0, H - h);
      }
      x = Math.round(Math.min(Math.max(8, x), Math.max(8, vw - w - 8)));
      y = Math.round(Math.min(Math.max(8, y), Math.max(8, vh - h - 8)));
      box.style.left = x + "px"; box.style.top = y + "px";
      const spot = { x, y, w, h };
      placed.push(spot);
      return spot;
    }

    function groupPop(words, seconds, color) {
      const rows = words.map((c, k) => `<div class="w" data-k="${k}">
        <div class="t"><span class="term" lang="${esc(c.lang)}">${esc(c.term)}</span>${c.voice ? `<button class="say" title="Listen${c.lang === "en" ? " (American)" : ""}" aria-label="Listen">${SPEAKER}</button>` : ""}<span class="lang">${esc(LANGS[c.lang] || c.lang)}</span>${c.pos ? `<span class="pos">${esc(POS_SHORT[c.pos] || c.pos)}</span>` : ""}</div>
        ${c.ipa ? `<div class="ipa">/${esc(String(c.ipa).replace(/^[\/\[\s]+|[\/\]\s]+$/g, ""))}/</div>` : ""}
        <div class="m" title="Tap: English, tap again: Japanese"><span class="d"><span class="tag">EN</span>${esc(c.def || c.meaningEn || c.meaning)}</span><span class="j"><span class="tag">JA</span>${esc(c.meaning)}${c.meaningEn ? ` <span class="en">· ${esc(c.meaningEn)}</span>` : ""}${c.tip ? `<br><span class="en">${esc(c.tip)}</span>` : ""}</span></div>
        ${c.other && c.other.def ? `<div class="alt d"><b>Also${c.other.pos ? ` (${esc(POS_SHORT[c.other.pos] || c.other.pos)})` : ""}:</b> ${esc(c.other.def)}</div><div class="alt j"><b>Also${c.other.pos ? ` (${esc(POS_SHORT[c.other.pos] || c.other.pos)})` : ""}:</b> ${esc(c.other.ja)}</div>` : ""}
        <div class="b">${GRADES.map(([a, label, tip], i) => `<button class="k${i === 3 ? " ok" : ""}" data-act="${a}" title="${esc(tip)}">${label}</button>`).join("")}</div></div>`).join("");
      const html = `<div class="top"><span class="lbl">Recall it, then tap</span><button class="x" aria-label="Close" title="Close">✕</button></div>${rows}`;
      const ms = (seconds || 60) * 1000;
      const pop = makePop(html, "", ms, null, color);  // the meaning opens only when he taps the word (never by itself)
      pop.box.setAttribute("aria-label", "Words to learn");
      pop.root.querySelectorAll(".w").forEach(w => {
        const c = words[Number(w.dataset.k)];
        w.addEventListener("click", e => {
          if (e.target.closest(".say")) { say(c); return; }
          if (e.target.closest("button")) return;
          if (w.classList.contains("s1")) { w.classList.replace("s1", "s2"); }           // English -> Japanese
          else if (w.classList.contains("s2")) { w.classList.replace("s2", "s1"); }      // and back
          else w.classList.add("s1");                                                     // the first tap: English
          keepIn(pop);
          if (pop.left < 8000) pop.left = 8000;
        });
        w.querySelectorAll("[data-act]").forEach(b => b.onclick = async () => {
          const act = b.dataset.act, row = w.querySelector(".b");
          row.innerHTML = `<span class="done">Saving…</span>`;
          let r = null;
          try { r = await request("POST", `/api/floatcards/${encodeURIComponent(c.id)}/${act}`, { surface }); } catch (e) { r = null; }
          row.innerHTML = `<span class="done">${!r ? "Could not save" : act === "know" ? "Won't show again"
            : r.state === "done" ? "Learned! It won't float again" : `Back in ${STEP_TEXT[r.step] || "a while"}`}</span>`;
          w.classList.add("gone");
          if (!pop.root.querySelector(".w:not(.gone)")) setTimeout(() => closePop(pop, true), 1200);
        });
      });
    }

    function showCheer(c) {
      if (pops.length) return;
      placed = [];
      layout(1);
      makePop(`<div class="top"><span class="lbl">Floating words</span><button class="x" aria-label="Close" title="Close">✕</button></div>
        <div class="big">${esc(c.text || "Nice work.")}</div>
        <div class="nums"><div><div class="n">${Number(c.today) || 0}</div><div class="u">words today</div></div>
          <div><div class="n">${Number(c.month) || 0}</div><div class="u">words this month</div></div>
          ${c.learned ? `<div><div class="n">${Number(c.learned)}</div><div class="u">words learned</div></div>` : c.ok ? `<div><div class="n">${Number(c.ok)}</div><div class="u">answered today</div></div>` : ""}</div>`, "cheer", 7000, null, "#ffd84d");
    }

    function show(data) {
      cheerNext = null;
      closeAll(false);
      placed = [];
      const cards = data.cards || [];
      if (!cards.length) return;
      cheerNext = data.cheer || null;
      const per = Math.max(1, Number(data.per) || 3), groups = [];
      for (let i = 0; i < cards.length; i += per) groups.push(cards.slice(i, i + per));
      const palette = COLORS.slice().sort(() => Math.random() - .5);  // a different mix each round
      layout(groups.length);
      groups.forEach((g, i) => {
        const t = setTimeout(() => { waits = waits.filter(x => x !== t); groupPop(g, data.seconds, palette[i % palette.length]); }, i * GAP);
        waits.push(t);
      });
    }

    async function poll(force) {
      if ((pops.length || waits.length) && !force) return;
      if (!force && (skip() || (!cfg.always && (document.visibilityState !== "visible" || !document.hasFocus())))) return;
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
