/* Floating words in the Secretary web app (phone): every few minutes, while the app is open, four words to learn come up
   from the bottom. Press a word to see what it means (first a short English definition, then Japanese), then how well
   he knew it: Know it (never again) / Not sure (3 days) / Forgot it (4 hours) / New to me (10 minutes, then spaced
   repetition; desk/floatcards.py next_step). Close answers nothing; so does waiting.
   The words come from the Desk's cards: the Mac puts the next 40 in the Secretary's snapshot (desk/floatcards.py phone_pool,
   GET /api/words) and takes back what was shown and pressed (POST /api/words/act -> the outbox -> phone_acts).
   Keypad phones: arrows move, OK / Enter presses, 1-4 press that word, Back closes. Say reads the word with the
   phone's own voice for that language (no button when the phone has none).
   A page can say it is busy: window.wordsBusy = () => true (a call, an open sheet). ?demo=1 uses made-up words. */
(function () {
  "use strict";
  const QS = new URLSearchParams(location.search), DEMO = QS.has("demo");
  if (/^(localhost|127\.0\.0\.1)$/.test(location.hostname) && location.pathname.startsWith("/cal/")) return; // on the Mac the words already float over every app
  const N = 4, COOL = 2 * 3600e3, STAY = 60e3, POOL_EVERY = 5 * 60e3;
  const LANGS = { en: "English", eo: "Esperanto", ru: "Russian", sr: "Serbian", vi: "Vietnamese", es: "Spanish", fr: "French", de: "German", ja: "Japanese",
    ar: "Arabic", zh: "Chinese", ko: "Korean", it: "Italian", pt: "Portuguese", tok: "Toki Pona", sw: "Swahili", ta: "Tamil", tr: "Turkish" };
  const POS = { adjective: "adj.", adverb: "adv.", preposition: "prep.", conjunction: "conj.", interjection: "interj.", pronoun: "pron." };
  const key = () => localStorage.getItem("sec-key") || "";
  const read = (k, d) => { try { const v = JSON.parse(localStorage.getItem(k)); return v == null ? d : v; } catch (e) { return d; } };
  const write = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private mode: the round still shows */ } };
  const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const rid = () => [...crypto.getRandomValues(new Uint8Array(6))].map(b => (b % 36).toString(36)).join("") + Date.now().toString(36).slice(-4);
  const st = Object.assign({ seen: {}, last: 0, off: false }, read("words-st", {}));
  let queue = read("words-q", []), pool = null, poolAt = 0, snapAt = 0, every = 2, serverNight = false, cur = null, stay = 0;

  const save = () => write("words-st", st);
  const nightNow = () => { const d = new Date(), m = d.getHours() * 60 + d.getMinutes(); return m >= 21 * 60 + 30 || m < 4 * 60 + 30; };
  const demoPool = () => ({ on: true, every: 2, cards: [
    { id: "d1", term: "saluton", lang: "eo", ipa: "saˈluton", meaning: "こんにちは", def: "a word you say when you meet someone", pos: "interjection" },
    { id: "d2", term: "thorough", lang: "en", ipa: "ˈθɜːroʊ", meaning: "徹底的な", def: "done with great care, leaving nothing out", pos: "adjective" },
    { id: "d3", term: "спасибо", lang: "ru", ipa: "spɐˈsʲibə", meaning: "ありがとう", def: "what you say to thank someone", pos: "interjection" },
    { id: "d4", term: "lerni", lang: "eo", ipa: "ˈlerni", meaning: "学ぶ", def: "to get knowledge or a skill", pos: "verb" },
    { id: "d5", term: "reluctant", lang: "en", ipa: "rɪˈlʌktənt", meaning: "気が進まない", def: "not wanting to do something", pos: "adjective", tip: "" },
    { id: "d6", term: "hvala", lang: "sr", ipa: "ˈxʋaːla", meaning: "ありがとう", def: "what you say to thank someone", pos: "interjection" }] });

  async function api(method, path, body) {
    const r = await fetch(path, { method, headers: { "content-type": "application/json", "x-sync-key": key() }, body: body ? JSON.stringify(body) : undefined });
    if (!r.ok) throw new Error("Error " + r.status);
    return r.json();
  }
  async function flush() {
    for (const q of [...queue]) {
      try { await api("POST", "/api/words/act", q); queue = queue.filter(x => x.id !== q.id); }
      catch (e) { if (/Error 4/.test(e.message)) queue = queue.filter(x => x.id !== q.id); else break; }
    }
    write("words-q", queue.slice(-30));
  }
  async function getPool() {
    poolAt = Date.now();
    if (DEMO) { pool = pool || demoPool().cards; return; }
    if (!key()) return;
    try {
      await flush();
      const r = await api("GET", "/api/words");
      serverNight = !!r.night;
      if (r.words) {
        pool = r.words.on ? r.words.cards : []; every = r.words.every || 2;
        // the Mac made this list after it heard what was shown here: its order is the truth again
        if (!queue.length && r.at > snapAt) for (const id of Object.keys(st.seen)) if (st.seen[id].t < r.at - 60e3) delete st.seen[id];
        snapAt = r.at || 0; save();
      }
    } catch (e) { /* no signal: the words already here keep going */ }
  }
  const GRADES = [["know", "Know it"], ["mostly", "Not sure"], ["seen", "Forgot it"], ["new", "New to me"]];
  const SAID = { know: "Learned. You won't see it again.", mostly: "Back in 3 days.", seen: "Back in 4 hours.", new: "Back in 10 minutes." };
  const BCP = { en: "en-US", ru: "ru-RU", de: "de-DE", es: "es-ES", fr: "fr-FR", pt: "pt-BR", id: "id-ID", vi: "vi-VN",
    zh: "zh-CN", cmn: "zh-CN", hi: "hi-IN", ar: "ar", eo: "eo", sr: "sr", sw: "sw", ky: "ky", tg: "tg" };
  function voiceFor(lang) {   // the phone's own voices: never another language's voice
    if (!window.speechSynthesis) return null;
    const want = BCP[lang] || lang, vs = speechSynthesis.getVoices().filter(v => v.lang.replace("_", "-").startsWith(want));
    return vs.length ? (vs.find(v => /premium|enhanced|google/i.test(v.name)) || vs[0]) : null;
  }
  function sayWord(c) {
    const v = voiceFor(c.lang); if (!v) return;
    const u = new SpeechSynthesisUtterance(c.term); u.voice = v; u.lang = v.lang; u.rate = 0.9;
    speechSynthesis.cancel(); speechSynthesis.speak(u);
  }
  function choose() {
    const now = Date.now(), fresh = (pool || []).filter(c => { const s = st.seen[c.id]; return !s || (!s.a && now - s.t > COOL); });
    const out = [], langs = new Set();
    for (const c of fresh) if (out.length < N && !langs.has(c.lang)) { out.push(c); langs.add(c.lang); }   // different languages first
    for (const c of fresh) if (out.length < N && !out.includes(c)) out.push(c);
    return out;
  }

  /* ---------- the panel ---------- */
  const CSS = `
.wd-back{position:fixed;inset:0;background:rgba(15,16,20,.5);z-index:9998}
.wd{position:fixed;left:0;right:0;bottom:0;z-index:9999;max-width:460px;margin:0 auto;max-height:92%;overflow-y:auto;background:#24262c;color:#f2f2f4;
  border-radius:20px 20px 0 0;padding:8px 16px max(16px,env(safe-area-inset-bottom));font:400 16px/1.35 system-ui,-apple-system,"Hiragino Sans","Noto Sans",sans-serif;
  box-shadow:0 -8px 30px rgba(0,0,0,.4);animation:wd-up .28s cubic-bezier(.3,1.2,.6,1);text-align:left}
@keyframes wd-up{from{transform:translateY(40px);opacity:0}}
.wd *{box-sizing:border-box;margin:0}
.wd button{font:inherit;color:inherit;cursor:pointer;-webkit-tap-highlight-color:transparent}
.wd button:focus-visible{outline:3px solid #e3bd6a;outline-offset:2px}
.wd-head{display:flex;align-items:center;gap:8px;padding:8px 0}
.wd-head b{font-size:16px;font-weight:700}
.wd-hint{flex:1;font-size:12px;color:#a9abb5}
.wd-x{margin-left:auto;background:transparent;border:1px solid #4a4d57;border-radius:8px;padding:4px 16px;min-height:36px;font-size:14px}
.wd-list{list-style:none;padding:0;display:flex;flex-direction:column;gap:8px}
.wd-row{background:#30323a;border-radius:12px;overflow:hidden}
.wd-w{display:grid;grid-template-columns:24px 1fr;column-gap:8px;row-gap:0;width:100%;text-align:left;background:transparent;border:0;padding:8px 16px 8px 8px;min-height:48px;align-items:baseline}
.wd-n{grid-row:1/span 3;align-self:start;margin-top:4px;width:24px;height:24px;border-radius:50%;background:#3d404a;color:#e3bd6a;font-size:12px;font-weight:700;display:grid;place-items:center}
.wd-t{font-size:20px;font-weight:700;overflow-wrap:anywhere}
.wd-t i{font-style:normal;font-weight:400;font-size:14px;color:#c9cad2;margin-left:8px}
.wd-meta{font-size:12px;color:#a9abb5}
.wd-m{font-size:16px;margin-top:4px;overflow-wrap:anywhere}
.wd-m small{display:block;font-size:12px;color:#a9abb5;margin-top:4px}
.wd-m .wd-also{display:block;font-size:13px;color:#c9cad2;margin-top:4px}
.wd-m.wait{color:#8d8f99;font-size:14px}
.wd-acts{display:grid;grid-template-columns:1fr 1fr;gap:8px;padding:0 8px 8px 40px}
.wd-acts[hidden]{display:none}
.wd-acts button{min-height:40px;border-radius:8px;border:1px solid #4a4d57;background:transparent;font-size:14px;font-weight:700}
.wd-acts .wd-ok{background:#e3bd6a;border-color:#e3bd6a;color:#1a1408}
.wd-say{float:right;min-width:40px;min-height:36px;margin:8px 8px 0 0;border-radius:8px;border:1px solid #4a4d57;background:transparent;font-size:13px;font-weight:700}
.wd-row.done{opacity:.55}
.wd-row.done .wd-acts{display:none}
.wd-said{font-size:12px;color:#e3bd6a;padding:0 16px 8px 40px}
@media (max-width:300px){.wd{padding:4px 8px 8px;border-radius:16px 16px 0 0}.wd-hint{display:none}.wd-w{padding:4px 8px 4px 4px;min-height:40px}.wd-t{font-size:16px}.wd-m{font-size:14px}
  .wd-acts{padding:0 4px 4px 36px}.wd-acts button{min-height:32px}.wd-list{gap:4px}.wd-head{padding:4px 0}}
@media (prefers-reduced-motion:reduce){.wd{animation:none}}`;
  function closeRound(fromBack) {
    if (!cur) return;
    const c = cur; cur = null; clearTimeout(stay);
    c.back.remove(); c.el.remove();
    if (!fromBack && history.state && history.state.wd) history.back();
    const acts = c.cards.map(x => ({ c: x.id, a: "show", at: c.at })).concat(c.acts);
    if (!DEMO) { queue.push({ id: rid(), acts }); write("words-q", queue.slice(-30)); flush(); }
    try { c.from && c.from.focus(); } catch (e) { /* the element is gone */ }
  }
  const touch = () => { clearTimeout(stay); stay = setTimeout(() => closeRound(), STAY); };
  function press(i) {
    const c = cur.cards[i], row = cur.el.querySelector(`[data-i="${i}"]`), m = row.querySelector(".wd-m");
    const hasDef = c.def && c.def !== c.meaning;
    cur.stage[i] = cur.stage[i] === 1 && c.meaning ? 2 : cur.stage[i] === 2 && hasDef ? 1 : hasDef ? 1 : 2;
    m.className = "wd-m";
    const o = c.other && c.other.def ? c.other : null, also = o ? `<span class="wd-also"><b>Also${o.pos ? " (" + esc(POS[o.pos] || o.pos) + ")" : ""}:</b> ${esc(cur.stage[i] === 1 ? o.def : o.ja)}</span>` : "";
    m.innerHTML = (cur.stage[i] === 1 ? esc(c.def) : esc(c.meaning || c.def) + (c.tip ? `<small>${esc(c.tip)}</small>` : "")) + also;
    row.querySelector(".wd-acts").hidden = false;
    touch();
  }
  function answer(i, a) {
    const row = cur.el.querySelector(`[data-i="${i}"]`);
    if (row.classList.contains("done")) return;
    cur.acts.push({ c: cur.cards[i].id, a, at: Date.now() });
    st.seen[cur.cards[i].id] = { t: Date.now(), a }; save();
    row.classList.add("done");
    row.insertAdjacentHTML("beforeend", `<p class="wd-said">${SAID[a] || ""}</p>`);
    const next = cur.el.querySelector(".wd-row:not(.done) .wd-w");
    if (next) { next.focus(); touch(); } else { clearTimeout(stay); stay = setTimeout(() => closeRound(), 900); }
  }
  function round(cards) {
    if (cur || !cards.length) return false;
    if (!document.getElementById("wdCss")) { const s = document.createElement("style"); s.id = "wdCss"; s.textContent = CSS; document.head.appendChild(s); }
    const back = document.createElement("div"); back.className = "wd-back";
    const el = document.createElement("section"); el.className = "wd"; el.setAttribute("role", "dialog"); el.setAttribute("aria-label", "Words to learn");
    el.innerHTML = `<div class="wd-head"><b>${cards.length} ${cards.length === 1 ? "word" : "words"}</b><span class="wd-hint">Press a word to see what it means</span><button class="wd-x">Close</button></div>
      <ol class="wd-list">${cards.map((c, i) => `<li class="wd-row" data-i="${i}">${voiceFor(c.lang) ? `<button class="wd-say" data-s="${i}" aria-label="Say ${esc(c.term)}">Say</button>` : ""}
        <button class="wd-w" data-w="${i}"><span class="wd-n">${i + 1}</span><span class="wd-t" lang="${esc(c.lang)}">${esc(c.term)}${c.ipa ? `<i>/${esc(c.ipa)}/</i>` : ""}</span>
          <span class="wd-meta">${esc([LANGS[c.lang] || String(c.lang || "").toUpperCase(), POS[c.pos] || c.pos].filter(Boolean).join(" · "))}</span><span class="wd-m wait">Press to see</span></button>
        <div class="wd-acts" hidden>${GRADES.map(([a, t], k) => `<button${k === 3 ? ' class="wd-ok"' : ""} data-a="${a}" data-r="${i}">${t}</button>`).join("")}</div></li>`).join("")}</ol>`;
    cur = { el, back, cards, acts: [], stage: {}, at: Date.now(), from: document.activeElement };
    const now = Date.now();
    for (const c of cards) st.seen[c.id] = { t: now };
    st.last = now; save();
    document.body.append(back, el);
    back.onclick = () => closeRound();
    el.onclick = e => {
      const b = e.target.closest("button"); if (!b) return;
      if (b.classList.contains("wd-x")) closeRound();
      else if (b.dataset.s != null) { sayWord(cards[+b.dataset.s]); touch(); }
      else if (b.dataset.w != null) press(+b.dataset.w);
      else if (b.dataset.a) answer(+b.dataset.r, b.dataset.a);
    };
    try { history.pushState({ wd: 1 }, ""); } catch (e) { /* the hardware Back key then leaves the page as before */ }
    el.querySelector(".wd-w").focus();
    touch();
    return true;
  }
  addEventListener("popstate", () => { if (cur) closeRound(true); });
  addEventListener("keydown", e => {   // before the page's own keys: a keypad's OK must not start a call under the panel
    if (!cur) return;
    const f = [...cur.el.querySelectorAll("button")].filter(b => b.offsetParent !== null), i = f.indexOf(document.activeElement);
    if (["Escape", "Backspace", "GoBack", "BrowserBack", "EndCall"].includes(e.key)) { e.preventDefault(); closeRound(); }
    else if (["ArrowDown", "ArrowRight", "ArrowUp", "ArrowLeft"].includes(e.key)) {
      e.preventDefault(); const d = e.key === "ArrowDown" || e.key === "ArrowRight" ? 1 : -1, n = f[(i + d + f.length) % f.length];
      n.focus(); n.scrollIntoView({ block: "nearest" }); touch();
    } else if (/^[1-9]$/.test(e.key) && +e.key <= cur.cards.length) { e.preventDefault(); const b = cur.el.querySelector(`[data-w="${+e.key - 1}"]`); b.focus(); press(+e.key - 1); }
    else if (e.key === "Enter" && i < 0) { e.preventDefault(); f[0] && f[0].focus(); }
    e.stopImmediatePropagation();
  }, true);

  /* ---------- the clock ---------- */
  const quiet = () => st.off || document.hidden || nightNow() || serverNight || (window.wordsBusy && window.wordsBusy()) || (!DEMO && !key());
  async function tick(force) {
    if (cur || (!force && quiet())) return;
    if (queue.length && !DEMO) await flush();  // what a round without signal left behind
    if (!pool || Date.now() - poolAt > POOL_EVERY || (pool && choose().length < N && Date.now() - poolAt > 60e3)) await getPool();
    if (cur || (!force && (quiet() || Date.now() - st.last < every * 60e3))) return;
    return round(choose());
  }
  window.Words = { isOn: () => !st.off, set(on) { st.off = !on; save(); if (!on) closeRound(); }, now: () => tick(true), open: () => !!cur };
  setTimeout(tick, DEMO ? 600 : 15000);
  setInterval(tick, 15000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) setTimeout(tick, 3000); });
})();
