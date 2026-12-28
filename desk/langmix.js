/* Tatsuki's Desk — Mixed languages (2026-12-28).
   A few English labels on every screen get the same word in another language next to them, small and in another
   colour. It is a comparison, not a translation to study: "this, or English?" and English wins.

   - Words: /langmix.json, made once by desk/langmix_build.py. Nothing is sent anywhere, no AI runs here.
   - Up to 4 lines per screen height of the page and 2 in the left menu.
   - Nothing moves: the lines are drawn on a layer over <main> (and the menu) that takes no clicks. A line is placed only where its
     whole box is free of text, buttons, pictures and other lines; with no free spot the label is left alone.
   - The pick is random, kept for a screen until he leaves it or 3 minutes pass, so background redraws do not flicker.
   - Off / on: Settings → Look (localStorage "desk-langmix"). */
(function () {
  "use strict";
  const BAND = 4, TOTAL = 16, MENU = 2, KEEP = 180000, GAP = 3;
  const FAV = ["ru", "es", "eo", "ar", "ky", "sr", "vi"]; // half of the lines come from the ones he named or studies
  const COLORS = 5;

  /* mixed-pure: no page needed (desk/tests/langmix.test.mjs) */
  const hits = (a, b, g) => a.x < b.x + b.w + g && b.x < a.x + a.w + g && a.y < b.y + b.h + g && b.y < a.y + a.h + g;
  // under the label first (as he asked), then to its right; null when neither is free
  function spot(label, size, taken, bounds, rightFirst) {
    const under = { x: label.x, y: label.y + label.h + 1 };
    const right = { x: label.x + label.w + 12, y: label.y + (label.h - size.h) / 2 };
    const tries = rightFirst ? [right, under] : [under, right];
    for (const t of tries) {
      const b = { x: t.x, y: t.y, w: size.w, h: size.h };
      if (b.x < bounds.x || b.y < bounds.y || b.x + b.w > bounds.x + bounds.w || b.y + b.h > bounds.y + bounds.h) continue;
      if (!taken.some(r => r !== label && hits(b, r, r.line ? 8 : t === under ? 0 : GAP))) return b;
    }
    return null;
  }
  // a language that has this word and is not on the screen yet
  function pickLang(langs, word, used, rnd) {
    const has = c => langs[c] && langs[c].w[word] && !used.has(c);
    const fav = FAV.filter(has), all = Object.keys(langs).filter(has);
    const pool = fav.length && rnd() < 0.5 ? fav : all;
    return pool.length ? pool[Math.floor(rnd() * pool.length)] : null;
  }
  function shuffle(a, rnd) {
    a = a.slice();
    for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; }
    return a;
  }
  /* /mixed-pure */

  if (typeof document === "undefined") return;
  let data = null, asked = false, timer = 0, soft = 0, frame = 0, cost = 0, drawn = 0, waiting = 0;
  const on = () => { try { return localStorage.getItem("desk-langmix") !== "off"; } catch (e) { return true; } };
  const quiet = () => /aimini|taferapp/.test(document.documentElement.className) || document.body.classList.contains("sffull");
  const makeLayer = () => {
    const l = document.createElement("div");
    l.className = "lmix"; l.setAttribute("aria-hidden", "true"); l.dataset.noauto = "";
    return l;
  };
  // the page and the left menu, each with its own layer so the lines scroll with it
  const areas = [{ sel: ".app>main" }, { sel: ".app>.rail", menu: true }]
    .map(a => Object.assign(a, { layer: makeLayer(), state: { key: "", at: 0, pairs: new Map() } }));
  const inLayer = n => areas.some(a => a.layer.contains(n));

  // every box that is taken, and the labels whose word we know
  function boxes(root, origin) {
    const out = [], labels = [], ctl = new Map(), add = r => {
      if (r.width < 1 || r.height < 1) return null;
      const b = { x: r.left - origin.left, y: r.top - origin.top, w: r.width, h: r.height };
      out.push(b); return b;
    };
    root.querySelectorAll("button,input,textarea,select,img,svg,canvas,video,iframe,progress,.btn,kbd,[role=img],[contenteditable]").forEach(e => {
      if (!inLayer(e)) ctl.set(e, add(e.getBoundingClientRect()));
    });
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), range = document.createRange();
    for (let n; (n = w.nextNode());) {
      const t = n.data.trim();
      if (!t || inLayer(n)) continue;
      const p = n.parentElement;
      if (!p || /^(STYLE|SCRIPT|OPTION)$/.test(p.tagName)) continue;
      range.selectNodeContents(n);
      const rs = range.getClientRects();
      let box = null;
      for (const r of rs) box = add(r) || box;
      if (!box || rs.length !== 1 || t.length > 24 || !data.wordSet.has(t)) continue;
      const btn = p.closest("button,.btn");
      if (btn) { // a button that says only this word: the line goes outside the button
        if (btn.textContent.trim() !== t || !(box = ctl.get(btn))) continue;
      }
      const room = roomFor(btn ? btn.parentElement : p, root, rs[0], origin);
      if (room) labels.push({ word: t, box, room, btn: !!btn });
    }
    return { out, labels };
  }
  /* The card the label sits in (the line stays inside it), or null when the label must be left alone: text he wrote,
     a box that scrolls or sticks by itself (the layer would not follow it), or a label that is cut off. */
  function roomFor(e, root, r, origin) {
    if (getComputedStyle(e).visibility === "hidden") return null;
    let room = null;
    for (; e && e !== root; e = e.parentElement) {
      if (e.matches("a.wl,[contenteditable],textarea,select,.tabbar,.backbar,[aria-hidden=true],[aria-modal=true]")) return null;
      const s = getComputedStyle(e);
      if (s.position === "sticky" || s.position === "fixed" || s.opacity === "0") return null;
      const ox = s.overflowX, oy = s.overflowY;
      if ((/auto|scroll/.test(ox) && e.scrollWidth > e.clientWidth + 1) || (/auto|scroll/.test(oy) && e.scrollHeight > e.clientHeight + 1)) return null;
      const clips = ox !== "visible" || oy !== "visible", edge = parseFloat(s.borderBottomWidth) > 0 || !/^(transparent|rgba\(0, 0, 0, 0\))$/.test(s.backgroundColor);
      if (!clips && !(edge && !room)) continue;
      const b = e.getBoundingClientRect();
      if (clips && (r.left < b.left - 1 || r.right > b.right + 1 || r.top < b.top - 1 || r.bottom > b.bottom + 1)) return null;
      if (edge && !room && !root.matches(".rail")) room = { x: b.left - origin.left, y: b.top - origin.top, w: b.width - 4, h: b.height - 1 };
    }
    if (room) return room;
    const b = root.getBoundingClientRect(), pad = parseFloat(getComputedStyle(root).paddingRight) || 0;
    return { x: b.left - origin.left, y: b.top - origin.top, w: b.width - Math.max(pad, 4), h: Math.max(b.height, root.scrollHeight) };
  }

  function drawArea(a, used) {
    const root = document.querySelector(a.sel), layer = a.layer, now = Date.now(), key = location.hash || "#home";
    if (!root || !root.getClientRects().length) return;
    if (layer.parentNode !== root) root.appendChild(layer);
    if (a.state.key !== key || now - a.state.at > KEEP) a.state = { key, at: now, pairs: new Map() };
    const pairs = a.state.pairs, origin = layer.getBoundingClientRect(), { out, labels } = boxes(root, origin);
    pairs.forEach(c => used.add(c));
    // what this screen already shows goes first, then random labels
    const order = labels.filter(l => pairs.has(l.word)).concat(shuffle(labels.filter(l => !pairs.has(l.word)), Math.random));
    const kids = [], words = new Set(), bands = {}, max = a.menu ? MENU : TOTAL;
    for (const l of order) {
      if (kids.length >= max) break;
      const band = Math.floor(l.box.y / Math.max(innerHeight, 500));
      if (words.has(l.word) || (bands[band] || 0) >= BAND) continue;
      const lang = pairs.get(l.word) || pickLang(data.langs, l.word, used, Math.random);
      if (!lang) continue;
      const el = document.createElement("span"), t = document.createElement("bdi"), n = document.createElement("i");
      t.textContent = data.langs[lang].w[l.word]; t.lang = lang; t.dir = "auto"; n.textContent = data.langs[lang].n;
      el.className = "c" + (hash(lang) % COLORS); el.append(t, " ", n);
      layer.appendChild(el);
      const s = el.getBoundingClientRect(), at = spot(l.box, { w: s.width, h: s.height }, out, l.room, a.menu);
      if (!at) { el.remove(); continue; }
      el.style.left = at.x + "px"; el.style.top = at.y + "px";
      out.push(Object.assign({ line: true }, at));
      pairs.set(l.word, lang); used.add(lang); words.add(l.word); kids.push(el); bands[band] = (bands[band] || 0) + 1;
    }
    layer.replaceChildren(...kids);
  }
  function draw() {
    timer = 0;
    if (!on() || quiet()) { areas.forEach(a => a.layer.replaceChildren()); return; }
    if (!data) { load(); return; }
    if (document.hidden) return;
    const used = new Set(), t0 = performance.now();
    areas.forEach(a => drawArea(a, used));
    drawn = performance.now(); cost = drawn - t0;
  }
  const hash = s => [...s].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7);

  // hide at once when the page changes under the lines, then place them again when it is still
  const show = v => areas.forEach(a => { a.layer.style.visibility = v ? "" : "hidden"; });
  /* The page changed. When placing is quick, do it before the next paint, so nothing blinks; when it is slow, or changes
     come one after another, hide the lines and place them once the page is still. */
  function later() {
    clearTimeout(soft); soft = 0;
    if (frame) return;
    if (!timer && data && cost < 16 && performance.now() - drawn > 300) {
      frame = requestAnimationFrame(() => { frame = 0; draw(); quietly(); });
      return;
    }
    show(false);
    if (!timer) waiting = performance.now();
    else if (performance.now() - waiting > 1200) return; // a page that never rests still gets its lines
    clearTimeout(timer);
    timer = setTimeout(() => { draw(); show(true); quietly(); }, 350);
  }
  // a clock that ticks or a small text change: place again quietly, no blink
  const quietly = () => { if (!soft && !timer) soft = setTimeout(() => { soft = 0; draw(); }, Math.max(1000, cost * 40)); };
  function changed(ms) {
    let any = false;
    for (const m of ms) {
      if (inLayer(m.target)) continue;
      const nodes = [...m.addedNodes, ...m.removedNodes];
      if (nodes.length && nodes.every(inLayer)) continue;
      if (nodes.some(n => n.nodeType === 1) || m.attributeName === "hidden" || m.attributeName === "open") return later();
      any = true;
    }
    if (any) quietly();
  }
  function load() {
    if (asked) return;
    asked = true;
    fetch("/langmix.json").then(r => { if (!r.ok) throw 0; return r.json(); }).then(d => {
      data = d; data.wordSet = new Set(d.words); later();
    }).catch(() => { setTimeout(() => { asked = false; }, 60000); });
  }
  function start() {
    const roots = areas.map(a => document.querySelector(a.sel)).filter(Boolean);
    const css = document.createElement("style");
    css.textContent = `
.app>main{position:relative}
.lmix{position:absolute;left:0;top:0;width:0;height:0;z-index:1;pointer-events:none;user-select:none;-webkit-user-select:none}
.lmix span{position:absolute;white-space:nowrap;font-family:-apple-system,BlinkMacSystemFont,"Helvetica Neue",sans-serif;font-size:12px;line-height:14px;font-weight:400;color:var(--lm)}
.lmix i{font-style:normal;color:var(--muted)}
.lmix .c0{--lm:#7fd1c7}.lmix .c1{--lm:#c3a6ff}.lmix .c2{--lm:#ff9fc2}.lmix .c3{--lm:#8fc7ff}.lmix .c4{--lm:#b5d67a}
html[data-dtheme] .lmix .c0,body.rdth-paper .lmix .c0,body.rdth-sepia .lmix .c0{--lm:#0b6b61}
html[data-dtheme] .lmix .c1,body.rdth-paper .lmix .c1,body.rdth-sepia .lmix .c1{--lm:#6a3fc0}
html[data-dtheme] .lmix .c2,body.rdth-paper .lmix .c2,body.rdth-sepia .lmix .c2{--lm:#a32a63}
html[data-dtheme] .lmix .c3,body.rdth-paper .lmix .c3,body.rdth-sepia .lmix .c3{--lm:#1d5c9c}
html[data-dtheme] .lmix .c4,body.rdth-paper .lmix .c4,body.rdth-sepia .lmix .c4{--lm:#4c6410}
body.rdth-night .lmix span{--lm:#8fc7ff!important}
@media print{.lmix{display:none}}`;
    document.head.appendChild(css);
    const mo = new MutationObserver(changed), ro = new ResizeObserver(later);
    roots.forEach(e => {
      mo.observe(e, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["hidden", "open", "class"] });
      ro.observe(e);
    });
    addEventListener("hashchange", later);
    addEventListener("resize", later);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) later(); });
    document.addEventListener("load", later, true); // a picture that arrives late moves what is below it
    later();
  }
  window.LangMix = { on, set(v) { try { localStorage.setItem("desk-langmix", v ? "on" : "off"); } catch (e) {} areas.forEach(a => { a.state.key = ""; }); draw(); later(); }, start, cost: () => cost };
})();
