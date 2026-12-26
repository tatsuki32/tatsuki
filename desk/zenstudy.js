/* Video timer for every site (ZEN Study, YouTube, ...). Part of the Site Timer extension; this file is the original,
   the extension holds a copy. A small pill counts down to the end of the video that is playing. One short chime when
   it ends; a lower one when it stops by itself. The time comes from the player, so skipping, pausing and speed are
   always right. ZEN Study puts its player in a same-origin iframe, so the top page reads it; a player from another
   site (an embedded YouTube) runs its own copy inside its frame.
   A stop he did not make is kept in the extension (the last 50) and listed in its popup.
   Nothing is pressed or changed on the site, and nothing is sent anywhere. */
(function () {
  "use strict";

  // ---- zen-pure: the decisions, no DOM (desk/tests/zenstudy.test.mjs) ----
  const AUTO_STOP = 5000;    // paused and he did not touch the player: ring after 5 s
  const HAND_STOP = 60000;   // he paused a lecture himself: a minute of peace first (other sites: never)
  const FROZEN = 8000;       // "playing" but the picture does not move
  const AGAIN = 30000;       // stopped: once more after 30 s. The end rings once only.
  const MIN_LEN = 60;        // other sites: shorter ones are ads, previews and clips

  function newState() {
    return { key: null, armed: false, mode: "idle", since: 0, lastTime: -1, movedAt: 0, rung: 0, rangAt: 0, quiet: false };
  }
  // s: {key, duration, time, paused, ended, rate, byHand}. Returns {mode, left, ring: null | "end" | "stop", log}.
  // log: true once for each stop he did not make himself (it goes into the list in the popup)
  function step(st, s, now) {
    if (!s || !(s.duration > 0) || !isFinite(s.duration)) {
      if (st.key !== null) Object.assign(st, newState());
      return { mode: "idle", left: 0, ring: null };
    }
    if (s.key !== st.key) Object.assign(st, newState(), { key: s.key, movedAt: now });
    const left = Math.max(0, (s.duration - s.time) / (s.rate > 0 ? s.rate : 1));
    if (Math.abs(s.time - st.lastTime) > 0.01) { st.lastTime = s.time; st.movedAt = now; }

    let mode;
    if (s.ended || (s.paused && s.duration - s.time < 0.5)) mode = "ended";
    else if (s.paused) mode = "paused";
    else mode = now - st.movedAt >= FROZEN ? "frozen" : "playing";
    if (mode === "playing") st.armed = true;
    if (mode !== st.mode) { st.mode = mode; st.since = now; st.rung = 0; st.rangAt = 0; st.quiet = false; }
    if (!st.armed) return { mode: "idle", left, ring: null }; // opened, not played yet

    let due = false;
    if (mode === "ended" || mode === "frozen") due = true;
    else if (mode === "paused") due = now - st.since >= (!s.byHand ? AUTO_STOP : s.lecture ? HAND_STOP : Infinity);
    let ring = null;
    if (due && !st.quiet && st.rung < (mode === "ended" ? 1 : 2) && (!st.rung || now - st.rangAt >= AGAIN)) {
      st.rung++; st.rangAt = now;
      ring = mode === "ended" ? "end" : "stop";
    }
    return { mode, left, ring, log: ring === "stop" && st.rung === 1 && (mode === "frozen" || !s.byHand) };
  }
  // is this a video he watches? v: {duration, muted, loop, w, h, ad}; site: "zen" | "youtube" | ""
  function worth(v, site) {
    if (!(v.duration > 0) || !isFinite(v.duration)) return false; // a live stream or a call
    if (site === "zen") return true;
    if (v.duration < MIN_LEN || v.loop || v.ad || v.w < 240 || v.h < 135) return false;
    return site === "youtube" || !v.muted; // muted videos elsewhere play by themselves in feeds
  }
  function clock(sec) {
    const n = Math.max(0, Math.ceil(sec)), h = Math.floor(n / 3600), m = Math.floor((n % 3600) / 60), s = String(n % 60).padStart(2, "0");
    return h ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
  }
  // the title as a short thing to say: no site name, brackets, links or emoji, 40 characters at most
  function spoken(title, name) {
    let t = String(title || "").replace(/https?:\/\/\S+/g, " ").replace(/[【\[(（〔].*?[】\])）〕]/g, " ").replace(/[\p{Extended_Pictographic}\uFE0F#]/gu, " ");
    t = t.split(/\s[|｜–—]\s|[|｜]/)[0].replace(/\s+/g, " ").trim();
    if (name && t.toLowerCase().endsWith(name.toLowerCase())) t = t.slice(0, -name.length).replace(/[\s\-:・]+$/, "");
    if (t.length > 40) { const cut = t.slice(0, 40); t = /\s\S*$/.test(cut) ? cut.replace(/\s\S*$/, "") : cut; }
    return t;
  }
  function howLong(sec) {
    const n = Math.max(1, Math.round(sec / 60)), h = Math.floor(n / 60), m = n % 60, u = (x, w) => `${x} ${w}${x === 1 ? "" : "s"}`;
    return [h && u(h, "hour"), m && u(m, "minute")].filter(Boolean).join(" ");
  }
  // ---- end zen-pure ----
  if (typeof window === "undefined") { globalThis.ZenTimer = { newState, step, clock, worth, spoken, howLong }; return; } // the tests
  if (window.__zenTimer) return;
  const inFrame = window !== window.top;
  if (inFrame) { try { if (window.top.document) return; } catch { /* another site's page: this frame looks after itself */ } }
  const site = /(^|\.)nnn\.ed\.nico$/.test(location.hostname) ? "zen" : /(^|\.)youtube(-nocookie)?\.com$/.test(location.hostname) ? "youtube" : "";
  window.__zenTimer = true;

  const st = newState();
  let sound = "voice", touchedAt = 0, byHand = false, video = null, seq = 0, ringing = false, timer = null, ui = null;
  const said = new Set(); // videos whose start was said (an ad in the middle must not say it again)

  const store = chrome.storage && chrome.storage.local;
  store.get("zenAlarm").then((x) => { sound = x.zenAlarm === false ? "off" : x.zenAlarm === "chime" ? "chime" : "voice"; tick(); });

  function findVideo() {
    const docs = [document];
    for (const f of document.querySelectorAll("iframe")) {
      try { if (f.contentDocument) docs.push(f.contentDocument); } catch { /* another site's frame */ }
    }
    let first = null, same = null;
    for (const d of docs) for (const v of d.querySelectorAll("video")) {
      const b = v.getBoundingClientRect();
      if (!worth({ duration: v.duration, muted: v.muted || !v.volume, loop: v.loop, w: b.width, h: b.height, ad: !!v.closest(".ad-showing") }, site)) continue;
      if (!v.paused) return v;
      if (v === video) same = v;
      first = first || v;
    }
    return same || first;
  }
  const touch = () => { touchedAt = Date.now(); };
  const onPause = () => { byHand = Date.now() - touchedAt < 1500; tick(); };
  function watch(v) {
    if (v === video) return;
    if (video) for (const e of ["play", "ended", "seeked", "ratechange", "loadedmetadata"]) video.removeEventListener(e, tick);
    if (video) { video.removeEventListener("pause", onPause); video.removeEventListener("emptied", fresh); }
    video = v;
    seq++;
    if (!v) return;
    for (const e of ["play", "ended", "seeked", "ratechange", "loadedmetadata"]) v.addEventListener(e, tick);
    v.addEventListener("pause", onPause);
    v.addEventListener("emptied", fresh);
    const d = v.ownerDocument;
    for (const e of ["pointerdown", "keydown"]) d.addEventListener(e, touch, true);
  }
  function fresh() { seq++; } // the same player got another video

  function siteName() {
    if (site) return site === "zen" ? "ZEN Study" : "YouTube";
    const m = document.querySelector('meta[property="og:site_name"]');
    return (m && m.content.trim().slice(0, 30)) || location.hostname.replace(/^www\./, "");
  }
  function title() {
    if (site === "zen" && video) { // the lesson's own name; the page title is only the chapter
      const h = video.ownerDocument.querySelector("header h3");
      if (h && h.textContent.trim()) return h.textContent.trim();
    }
    const t = document.title.replace(/\s*-\s*(ZEN Study|YouTube)\s*$/, "").replace(/^\(\d+\)\s*/, "").trim();
    return t || location.hostname;
  }

  function tick() {
    if (!chrome.runtime || !chrome.runtime.id) { // the extension was updated: this old copy steps aside
      clearInterval(timer); if (ui) ui.host.remove(); return;
    }
    watch(findVideo());
    const v = video;
    const r = step(st, v && { key: seq, duration: v.duration, time: v.currentTime, paused: v.paused, ended: v.ended, rate: v.playbackRate, byHand, lecture: site === "zen" }, Date.now());
    if (r.log) { // kept even when the sound is off
      chrome.runtime.sendMessage({ type: "zenStopped", title: title(), site: siteName(), at: clock(Math.floor(v.currentTime)), of: clock(v.duration),
        when: r.mode === "frozen" ? st.movedAt : st.since, froze: r.mode === "frozen" }).catch(() => {});
    }
    if (r.ring && sound !== "off") {
      ringing = true;
      chrome.runtime.sendMessage({ type: "zenAlert", what: r.ring, title: title(), left: clock(r.left), site: siteName(), say: sound === "voice" ? spoken(title(), siteName()) : null }).catch(() => {});
    }
    if (r.mode === "playing" && Date.now() - st.since >= 2000) {
      const id = location.pathname + location.search + Math.round(v.duration);
      if (!said.has(id)) {
        said.add(id);
        if (sound === "voice") chrome.runtime.sendMessage({ type: "zenStart", long: howLong(r.left) }).catch(() => {});
      }
    }
    if (ringing && (r.mode === "playing" || r.mode === "idle")) hush();
    draw(r, v);
  }
  function hush() {
    ringing = false; st.quiet = true;
    chrome.runtime.sendMessage({ type: "zenHush" }).catch(() => {});
  }

  function build() {
    const host = document.createElement("div");
    host.id = "zen-timer-host";
    host.style.cssText = "all:initial;position:fixed;z-index:2147483646;right:16px;" + (inFrame ? "top:16px;" : "bottom:56px;"); // above ZEN Study's own 認証中 badge; off an embedded player's buttons
    const root = host.attachShadow({ mode: "open" });
    root.innerHTML = `<style>
      .p{display:flex;align-items:center;gap:8px;padding:4px 8px 4px 16px;border-radius:16px;background:#1c1d21;color:#f2f2f4;
        font:400 14px/1.4 -apple-system,"Hiragino Sans",sans-serif;box-shadow:0 4px 16px rgba(0,0,0,.35)}
      .p.ask{background:#e8c069;color:#1c1d21}
      .r{display:flex;align-items:baseline;gap:8px;white-space:nowrap}
      .t{font-size:20px;font-weight:700;line-height:1.2;font-variant-numeric:tabular-nums}
      .s{font-size:12px;opacity:.85}
      .bar{height:3px;border-radius:2px;background:rgba(127,127,127,.4);margin:2px 0 4px;overflow:hidden}
      .bar i{display:block;height:100%;background:#e8c069}
      .ask .bar{display:none}
      button{font:700 12px/1 -apple-system,sans-serif;color:inherit;background:transparent;border:0;
        border-radius:8px;padding:8px;cursor:pointer;white-space:nowrap}
      button:focus-visible{outline:2px solid #e8c069;outline-offset:2px}
    </style><div class="p"><div><div class="r"><span class="t"></span><span class="s"></span></div><div class="bar"><i></i></div></div><button></button></div>`;
    const q = (x) => root.querySelector(x);
    q("button").addEventListener("click", () => {
      if (ringing) hush();
      else {
        sound = { voice: "chime", chime: "off", off: "voice" }[sound];
        store.set({ zenAlarm: { voice: true, chime: "chime", off: false }[sound] });
      }
      tick();
    });
    return { host, p: q(".p"), t: q(".t"), s: q(".s"), i: q(".bar i"), b: q("button") };
  }
  function draw(r, v) {
    if (r.mode === "idle" || (r.mode === "ended" && Date.now() - st.since > 60000)) { if (ui) ui.host.style.display = "none"; return; }
    if (!ui) ui = build();
    const full = document.fullscreenElement, home = full && !/^(VIDEO|IFRAME)$/.test(full.tagName) ? full : document.documentElement;
    if (ui.host.parentNode !== home) home.appendChild(ui.host);
    ui.host.style.display = "";
    const ends = new Date(Date.now() + r.left * 1000).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
    ui.p.classList.toggle("ask", ringing);
    ui.t.textContent = r.mode === "ended" ? "Done" : clock(r.left);
    ui.s.textContent = { playing: `ends ${ends}`, paused: "paused", frozen: "stuck", ended: "video finished" }[r.mode];
    ui.i.style.width = `${Math.min(100, (v.currentTime / v.duration) * 100)}%`;
    ui.b.textContent = ringing ? "OK" : { voice: "🔔", chime: "🎵", off: "🔕" }[sound];
    ui.b.title = ringing ? "Got it" : { voice: "Chime and voice. Press for the chime only", chime: "Chime only. Press to turn it off", off: "Off. Press to turn it on" }[sound];
    ui.b.setAttribute("aria-label", ui.b.title);
  }

  for (const e of ["pointerdown", "keydown"]) document.addEventListener(e, touch, true);
  timer = setInterval(tick, 1000);
})();
