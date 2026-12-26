/* ZEN Study video timer (part of the Site Timer extension; this file is the original, the extension holds a copy).
   When a lecture video plays, a small pill counts down to its end. It rings when the video ends, and when it
   stops partway (paused, or frozen while loading). The time comes from the player itself, so skipping, pausing and
   playback speed are always right. The site puts the player in a same-origin iframe, so the top page can read it.
   Nothing is pressed or changed on the site, and nothing is sent anywhere. */
(function () {
  "use strict";

  // ---- zen-pure: the decisions, no DOM (desk/tests/zenstudy.test.mjs) ----
  const AUTO_STOP = 5000;    // paused and he did not touch the player: ring after 5 s
  const HAND_STOP = 60000;   // he paused it himself: a minute of peace first
  const FROZEN = 8000;       // "playing" but the picture does not move
  const AGAIN = 15000;       // ring again every 15 s...
  const TIMES = 4;           // ...4 times at most

  function newState() {
    return { key: null, armed: false, mode: "idle", since: 0, lastTime: -1, movedAt: 0, rung: 0, rangAt: 0, quiet: false };
  }
  // s: {key, duration, time, paused, ended, rate, byHand}. Returns {mode, left, ring: null | "end" | "stop"}.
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
    else if (mode === "paused") due = now - st.since >= (s.byHand ? HAND_STOP : AUTO_STOP);
    let ring = null;
    if (due && !st.quiet && st.rung < TIMES && (!st.rung || now - st.rangAt >= AGAIN)) {
      st.rung++; st.rangAt = now;
      ring = mode === "ended" ? "end" : "stop";
    }
    return { mode, left, ring };
  }
  function clock(sec) {
    const n = Math.max(0, Math.ceil(sec)), h = Math.floor(n / 3600), m = Math.floor((n % 3600) / 60), s = String(n % 60).padStart(2, "0");
    return h ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
  }
  // ---- end zen-pure ----
  if (typeof window === "undefined") { globalThis.ZenTimer = { newState, step, clock }; return; } // the tests
  if (window !== window.top || window.__zenTimer) return;
  window.__zenTimer = true;

  const st = newState();
  let on = true, touchedAt = 0, byHand = false, video = null, seq = 0, ringing = false, timer = null, ui = null;

  const store = chrome.storage && chrome.storage.local;
  store.get("zenAlarm").then((x) => { on = x.zenAlarm !== false; tick(); });

  function findVideo() {
    const docs = [document];
    for (const f of document.querySelectorAll("iframe")) {
      try { if (f.contentDocument) docs.push(f.contentDocument); } catch { /* another site's frame */ }
    }
    let first = null;
    for (const d of docs) for (const v of d.querySelectorAll("video")) {
      if (!v.paused) return v;
      first = first || v;
    }
    return first;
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

  function title() {
    const t = document.title.replace(/\s*-\s*ZEN Study\s*$/, "").trim();
    return t || "ZEN Study";
  }

  function tick() {
    if (!chrome.runtime || !chrome.runtime.id) { // the extension was updated: this old copy steps aside
      clearInterval(timer); if (ui) ui.host.remove(); return;
    }
    watch(findVideo());
    const v = video;
    const r = step(st, v && { key: seq, duration: v.duration, time: v.currentTime, paused: v.paused, ended: v.ended, rate: v.playbackRate, byHand }, Date.now());
    if (r.ring && on) {
      ringing = true;
      chrome.runtime.sendMessage({ type: "zenAlert", what: r.ring, title: title(), left: clock(r.left) }).catch(() => {});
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
    host.style.cssText = "all:initial;position:fixed;z-index:2147483646;right:16px;bottom:56px;"; // above the site's own 認証中 badge
    const root = host.attachShadow({ mode: "open" });
    root.innerHTML = `<style>
      .p{display:flex;align-items:center;gap:16px;padding:8px 16px;border-radius:16px;background:#1c1d21;color:#f2f2f4;
        font:400 14px/1.4 -apple-system,"Hiragino Sans",sans-serif;box-shadow:0 4px 16px rgba(0,0,0,.35)}
      .p.ask{background:#e8c069;color:#1c1d21}
      .t{font-size:28px;font-weight:700;line-height:1.1;font-variant-numeric:tabular-nums}
      .s{font-size:12px;opacity:.85}
      .bar{height:4px;border-radius:2px;background:rgba(127,127,127,.4);margin-top:4px;overflow:hidden}
      .bar i{display:block;height:100%;background:#e8c069}
      .ask .bar{display:none}
      button{font:700 12px/1 -apple-system,sans-serif;color:inherit;background:transparent;border:1px solid currentColor;
        border-radius:8px;padding:8px;cursor:pointer;white-space:nowrap}
      button:focus-visible{outline:2px solid #e8c069;outline-offset:2px}
    </style><div class="p"><div><div class="t"></div><div class="s"></div><div class="bar"><i></i></div></div><button></button></div>`;
    const q = (x) => root.querySelector(x);
    q("button").addEventListener("click", () => {
      if (ringing) hush();
      else { on = !on; store.set({ zenAlarm: on }); }
      tick();
    });
    document.documentElement.appendChild(host);
    return { host, p: q(".p"), t: q(".t"), s: q(".s"), i: q(".bar i"), b: q("button") };
  }
  function draw(r, v) {
    if (r.mode === "idle") { if (ui) ui.host.style.display = "none"; return; }
    if (!ui || !ui.host.isConnected) ui = build();
    ui.host.style.display = "";
    const ends = new Date(Date.now() + r.left * 1000).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
    ui.p.classList.toggle("ask", ringing);
    ui.t.textContent = r.mode === "ended" ? "Done" : clock(r.left);
    ui.s.textContent = { playing: `left · ends ${ends}`, paused: "left · paused", frozen: "left · video is stuck", ended: "This video is over" }[r.mode];
    ui.i.style.width = `${Math.min(100, (v.currentTime / v.duration) * 100)}%`;
    ui.b.textContent = ringing ? "Stop alarm" : on ? "Alarm on" : "Alarm off";
    ui.b.setAttribute("aria-pressed", String(on));
  }

  for (const e of ["pointerdown", "keydown"]) document.addEventListener(e, touch, true);
  timer = setInterval(tick, 1000);
})();
