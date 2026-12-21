// 🏠 Room: a 3D room that shows the state of life (money, spending, sleep, tasks).
// Step 1 (2026-12-21): empty room, orbit camera, status bar slots. Data comes in later steps.
// Uses the three.js copy in desk/vendor (import map in index.html). No CDN.
import * as THREE from "three";

const S = {
  host: null, renderer: null, scene: null, camera: null, raf: 0,
  yaw: 0.7, pitch: 0.55, dist: 10, drag: null, period: "week",
  ro: null, pinned: false,
};

// "Last period" here means last month (the whole month before). The week-before comparison is in the pop-ups (step 5).
const PERIODS = [["week", "This week"], ["month", "This month"], ["prevmonth", "Last month"]];

let cssDone = false;
function injectCss() {
  if (cssDone) return;
  cssDone = true;
  const st = document.createElement("style");
  st.id = "rmCss";
  st.textContent = `
  .rmWrap{max-width:1100px;margin:0 auto;padding:8px 0 24px}
  .rmTop{display:flex;flex-direction:column;gap:12px;margin-bottom:16px}
  .rmPeriods{display:flex;gap:8px;flex-wrap:wrap}
  .rmPer{background:#26282d;color:#a0a1aa;border:1px solid #3a3d46;border-radius:999px;padding:8px 16px;font-size:14px;cursor:pointer}
  .rmPer.on{color:#1c1d21;background:#d9b25f;border-color:#d9b25f;font-weight:700}
  .rmBars{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px}
  .rmBar{background:#26282d;border-radius:12px;padding:10px 14px;display:flex;flex-direction:column;gap:2px}
  .rmBar span{font-size:12px;color:#a0a1aa}
  .rmBar b{font-size:20px;color:#f2f2f4;font-weight:700}
  .rmStage{position:relative}
  .rmCanvas{width:100%;height:min(62vh,560px);min-height:360px;border-radius:16px;overflow:hidden;background:#1c1d21}
  .rmCanvas canvas{display:block}
  .rmGauge{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;background:#1c1d21;border-radius:16px}
  .rmGauge[hidden]{display:none}
  .rmGaugeBar{height:6px;width:0;max-width:60%;background:#d9b25f;border-radius:999px;transition:width .2s}
  .rmGaugeText{font-size:13px;color:#a0a1aa;margin:0}
  .rmHint{font-size:12px;color:#a0a1aa;margin:10px 0 0}
  .rmPick{position:absolute;left:50%;bottom:14px;transform:translateX(-50%);width:min(92%,460px);background:#26282d;border:1px solid #3a3d46;border-radius:14px;padding:12px 14px;display:flex;align-items:center;gap:10px;box-shadow:0 8px 24px rgba(0,0,0,.4)}
  .rmPick[hidden]{display:none}
  .rmPick p{margin:0;flex:1;min-width:0;font-size:14px;color:#f2f2f4;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .rmPick button{border-radius:999px;padding:7px 14px;font-size:13px;cursor:pointer;border:1px solid #3a3d46;background:#30323a;color:#f2f2f4}
  .rmPick .rmDone{background:#d9b25f;border-color:#d9b25f;color:#1c1d21;font-weight:700}
  .rmPick button:disabled{opacity:.5;cursor:default}
  .rmInfo{position:absolute;left:12px;top:12px;width:min(300px,calc(100% - 24px));max-height:calc(100% - 24px);overflow:auto;background:#26282d;border:1px solid #3a3d46;border-radius:14px;padding:14px 14px 12px;box-shadow:0 8px 24px rgba(0,0,0,.4)}
  .rmInfo[hidden]{display:none}
  .rmInfo h3{margin:0 0 8px;font-size:16px;color:#f2f2f4;padding-right:24px}
  .rmInfo .rmX{position:absolute;top:8px;right:10px;background:none;border:0;color:#a0a1aa;font-size:20px;cursor:pointer;line-height:1}
  .rmRow{display:flex;justify-content:space-between;gap:8px;font-size:13px;color:#a0a1aa;margin:6px 0 0}
  .rmRow b{color:#f2f2f4;font-weight:700}
  .rmDiff{font-size:12px;color:#d9b25f;text-align:right;margin-top:1px}
  .rmListHead{font-size:12px;color:#a0a1aa;margin:12px 0 4px}
  .rmList{list-style:none;margin:0;padding:0}
  .rmList li{display:grid;grid-template-columns:44px 1fr auto;gap:8px;font-size:12px;color:#a0a1aa;padding:4px 0;border-top:1px solid #30323a}
  .rmList .rmName{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#f2f2f4}
  .rmList b{color:#f2f2f4}
  .rmFoot{font-size:11px;color:#8d8f98;margin:10px 0 0;line-height:1.5}
  .rmBar{cursor:pointer}
  @media (max-width:375px){.rmBar b{font-size:17px}}`;
  document.head.appendChild(st);
}

export function mount(host) {
  injectCss();
  unmount();
  S.host = host;
  host.innerHTML = frameHtml();
  bindFrame(host);
  setGauge(0.1, "Building the room…");

  const canvasBox = host.querySelector("#roomCanvas");
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  canvasBox.appendChild(renderer.domElement);
  S.renderer = renderer;

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x1c1d21);
  scene.fog = new THREE.Fog(0x1c1d21, 16, 30);
  const camera = new THREE.PerspectiveCamera(40, 1, 0.1, 100);
  S.scene = scene;
  S.camera = camera;

  buildRoom(scene);
  setGauge(0.7, "Placing the light…");
  addLights(scene);
  setGauge(0.9, "");

  bindOrbit(renderer.domElement);
  S.ro = new ResizeObserver(() => resize());
  S.ro.observe(canvasBox);
  resize();
  setGauge(1, "");
  hideGauge();
  loop();
  load(S.period);
}

// true while the room is on screen; the Desk page keeps it instead of rebuilding it on every redraw
export function live() {
  return !!(S.host && S.host.isConnected && S.renderer);
}

export function unmount() {
  cancelAnimationFrame(S.raf);
  S.raf = 0;
  if (S.ro) { S.ro.disconnect(); S.ro = null; }
  if (S.renderer) {
    S.renderer.dispose();
    S.renderer.forceContextLoss?.();
    S.renderer.domElement.remove();
    S.renderer = null;
  }
  if (S.scene) {
    S.scene.traverse((o) => {
      o.geometry?.dispose?.();
      const m = o.material;
      (Array.isArray(m) ? m : m ? [m] : []).forEach((x) => x.dispose?.());
    });
    S.scene = null;
  }
  S.camera = null;
}

// ---- the room -------------------------------------------------------------
function buildRoom(scene) {
  const floorMat = new THREE.MeshStandardMaterial({ color: 0xd8c6a8, roughness: 0.9 });
  const floor = new THREE.Mesh(new THREE.BoxGeometry(8, 0.2, 8), floorMat);
  floor.position.y = -0.1;
  floor.receiveShadow = true;
  floor.name = "floor";
  scene.add(floor);

  const wallMat = new THREE.MeshStandardMaterial({ color: 0xe9e2d6, roughness: 1 });
  const back = new THREE.Mesh(new THREE.BoxGeometry(8, 4, 0.2), wallMat);
  back.position.set(0, 2, -4);
  back.receiveShadow = true;
  back.name = "wall-back";
  scene.add(back);
  const left = new THREE.Mesh(new THREE.BoxGeometry(0.2, 4, 8), wallMat);
  left.position.set(-4, 2, 0);
  left.receiveShadow = true;
  left.name = "wall-left";
  scene.add(left);

  // window on the back wall (decor; the sky glows a little)
  const win = new THREE.Mesh(
    new THREE.PlaneGeometry(2.2, 1.6),
    new THREE.MeshStandardMaterial({ color: 0xbfe3f5, emissive: 0x6fb8d8, emissiveIntensity: 0.35 }),
  );
  win.position.set(-1.5, 2.2, -3.89);
  win.name = "window";
  scene.add(win);

  // rug
  const rug = new THREE.Mesh(
    new THREE.BoxGeometry(3.2, 0.04, 2.2),
    new THREE.MeshStandardMaterial({ color: 0xc9a46a, roughness: 1 }),
  );
  rug.position.set(0.4, 0.02, 0.6);
  rug.receiveShadow = true;
  rug.name = "rug";
  scene.add(rug);

  // placeholder slots for the furniture (filled in steps 2–4)
  const slot = (name, x, z) => {
    const g = new THREE.Group();
    g.name = name;
    g.position.set(x, 0, z);
    scene.add(g);
    return g;
  };
  slot("slot-bed", -2.6, -2.6);     // sleep (step 3)
  slot("slot-desk", 2.2, -2.8);     // tasks (step 4)
  slot("slot-wallet", 3.2, 0.8);    // money (step 2)
  slot("slot-spend", -2.9, 0.4);    // spending boxes along the left wall (step 2)
}

function addLights(scene) {
  scene.add(new THREE.HemisphereLight(0xfff6e6, 0x5a4a3a, 0.9));
  const lamp = new THREE.PointLight(0xffd9a0, 18, 12, 1.6);
  lamp.position.set(-1.2, 3.2, -1.0);
  lamp.castShadow = true;
  lamp.shadow.mapSize.set(1024, 1024);
  scene.add(lamp);
  const sun = new THREE.DirectionalLight(0xffffff, 0.5);
  sun.position.set(3, 6, 4);
  sun.castShadow = true;
  scene.add(sun);
}

// ---- camera ----------------------------------------------------------------
function bindOrbit(el) {
  el.style.touchAction = "none";
  el.addEventListener("pointerdown", (e) => {
    S.drag = { x: e.clientX, y: e.clientY, yaw: S.yaw, pitch: S.pitch };
    el.setPointerCapture?.(e.pointerId);
  });
  el.addEventListener("pointermove", (e) => {
    if (!S.drag) return;
    S.yaw = S.drag.yaw - (e.clientX - S.drag.x) * 0.008;
    S.pitch = clamp(S.drag.pitch + (e.clientY - S.drag.y) * 0.006, 0.2, 1.3);
  });
  el.addEventListener("pointerup", (e) => {
    const d = S.drag;
    S.drag = null;
    // a press that hardly moved is a click: it may pick a task on the desk
    if (d && Math.hypot(e.clientX - d.x, e.clientY - d.y) < 5) pickAt(e, el);
  });
  el.addEventListener("pointercancel", () => { S.drag = null; });
  el.addEventListener("wheel", (e) => {
    e.preventDefault();
    S.dist = clamp(S.dist + e.deltaY * 0.006, 5, 16);
  }, { passive: false });
}

function resize() {
  if (!S.renderer || !S.host) return;
  const box = S.host.querySelector("#roomCanvas");
  const w = Math.max(box.clientWidth, 1);
  const h = Math.max(box.clientHeight, 1);
  S.renderer.setSize(w, h, false);
  S.renderer.domElement.style.width = w + "px";
  S.renderer.domElement.style.height = h + "px";
  S.camera.aspect = w / h;
  S.camera.updateProjectionMatrix();
}

function loop() {
  S.raf = requestAnimationFrame(loop);
  // stop and clean up when the page is no longer on the Room view
  if (!S.host || !S.host.isConnected || !S.renderer) { unmount(); return; }
  const target = new THREE.Vector3(0, 1.2, 0);
  const d = S.dist;
  S.camera.position.set(
    target.x + d * Math.cos(S.pitch) * Math.sin(S.yaw),
    target.y + d * Math.sin(S.pitch),
    target.z + d * Math.cos(S.pitch) * Math.cos(S.yaw),
  );
  S.camera.lookAt(target);
  S.renderer.render(S.scene, S.camera);
}

// ---- frame: status bar, period switch, gauge --------------------------------
function frameHtml() {
  const periods = PERIODS.map(([id, label]) =>
    `<button class="rmPer${id === S.period ? " on" : ""}" data-period="${id}">${label}</button>`).join("");
  return `
  <section class="rmWrap">
    <div class="rmTop">
      <div class="rmPeriods" role="tablist">${periods}</div>
      <div class="rmBars">
        <div class="rmBar" data-stat="sleep"><span>Energy (sleep)</span><b>—</b></div>
        <div class="rmBar" data-stat="tasks"><span>Motivation (tasks)</span><b>—</b></div>
        <div class="rmBar" data-stat="money"><span>Money</span><b>—</b></div>
        <div class="rmBar" data-stat="day"><span>Today</span><b>—</b></div>
      </div>
    </div>
    <div class="rmStage">
      <div id="roomCanvas" class="rmCanvas"></div>
      <div class="rmGauge" id="rmGauge"><div class="rmGaugeBar"></div><p class="rmGaugeText"></p></div>
      <div class="rmPick" hidden>
        <p></p>
        <button class="rmDone" type="button">Mark done</button>
        <button class="rmCancel" type="button">Cancel</button>
      </div>
      <div class="rmInfo" hidden></div>
    </div>
    <p class="rmHint">Drag to turn the room. Scroll to zoom. Numbers show here once the data is connected.</p>
  </section>`;
}

function bindFrame(host) {
  host.querySelectorAll(".rmPer").forEach((b) => {
    b.addEventListener("click", () => {
      S.period = b.dataset.period;
      host.querySelectorAll(".rmPer").forEach((x) => x.classList.toggle("on", x === b));
      load(S.period);
    });
  });
  host.querySelectorAll(".rmBar").forEach((b) => b.addEventListener("click", () => showStat(b.dataset.stat)));
  host.querySelector(".rmCancel").addEventListener("click", () => hidePick());
  host.querySelector(".rmDone").addEventListener("click", () => finishPicked());
}

// ---- tasks on the desk: press one to pick it, then Mark done (the only write this room makes) ----
function pickAt(e, el) {
  if (!S.camera || !S.scene) return;
  const r = el.getBoundingClientRect();
  const ndc = new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  const ray = new THREE.Raycaster();
  ray.setFromCamera(ndc, S.camera);
  // the nearest thing hit: a task card, or a piece of furniture with a pop-up
  const hit = ray.intersectObjects(S.scene.children, true).find((h) => h.object.userData.taskId || h.object.userData.info);
  if (hit?.object.userData.taskId) { hideInfo(); showPick(hit.object.userData.taskId); }
  else if (hit?.object.userData.info) { hidePick(); showInfo(hit.object.userData.info); }
  else { hidePick(); hideInfo(); }
}

// ---- pop-ups: one panel for money, a category, sleep or tasks (numbers, the difference from the range before, the list)
function showStat(stat) {
  const map = { money: { type: "money" }, sleep: { type: "sleep" }, tasks: { type: "tasks" }, day: null };
  const info = map[stat];
  if (info) showInfo(info);
}

function showInfo(info) {
  const v = S.data;
  const box = S.host?.querySelector(".rmInfo");
  if (!v || !box) return;
  const m = v.money, s = v.sleep, t = v.tasks;
  const prevLabel = v.previousLabel ? `vs ${v.previousLabel}` : "vs the range before";
  let title = "", rows = [], list = null, foot = "";
  if (info.type === "money") {
    title = "Money";
    rows = [
      ["Balance now", fmtUsd(m.balanceUsd)],
      ["In (" + v.label + ")", fmtUsd(m.inUsd), diffUsd(m.inUsd, m.previous?.inUsd, prevLabel)],
      ["Spent (" + v.label + ")", fmtUsd(m.spentUsd), diffUsd(m.spentUsd, m.previous?.spentUsd, prevLabel)],
      ["Net (in − spent)", fmtUsd(m.netUsd)],
    ];
    foot = "Balance is today’s, across all accounts, in USD. Spent leaves out transfers between your own accounts.";
  } else if (info.type === "cat") {
    const c = (m.categories || []).find((x) => x.name === info.name);
    if (!c) return;
    title = c.name;
    rows = [
      ["Spent (" + v.label + ")", fmtUsd(c.usd), diffUsd(c.usd, c.prevUsd, prevLabel)],
      ["Payments", String(c.count)],
    ];
    list = { head: "Largest payments", items: (c.top || []).map((p) => [p.date.slice(5), p.title, fmtUsd(p.usd)]) };
  } else if (info.type === "sleep") {
    title = "Sleep";
    const goal = s.goalMin;
    rows = [
      ["Average (" + v.label + ")", s.avgMin == null ? "No record" : `${Math.floor(s.avgMin / 60)}h ${String(s.avgMin % 60).padStart(2, "0")}m`,
        s.avgMin == null || s.previous?.avgMin == null ? "" : diffMin(s.avgMin - s.previous.avgMin, prevLabel)],
      ["Goal", `${Math.floor(goal / 60)}h ${String(goal % 60).padStart(2, "0")}m a night`],
      ["Nights written", String(s.nights), s.nights ? `${s.metGoal} at goal` : ""],
    ];
    foot = s.avgMin == null
      ? `No sleep written down in this period. Last record: ${s.lastRecord || "none"}.`
      : "Only the nights written down are counted.";
  } else if (info.type === "tasks") {
    title = "Tasks";
    rows = [
      ["Finished (" + v.label + ")", String(t?.done ?? "—"), t?.previousDone == null ? "" : diffNum(t.done - t.previousDone, prevLabel)],
      ["Open now", String(t?.open ?? "—")],
    ];
    list = { head: "Today", items: (t?.today || []).map((x) => [x.status === "doing" ? "in progress" : x.due ? "due " + x.due.slice(5) : "today", x.title, ""]) };
    foot = t && t.todayCount > t.today.length ? `+${t.todayCount - t.today.length} more on the list in Tasks.` : "Press a card on the desk to finish it.";
  }
  box.replaceChildren(...buildInfo(title, rows, list, foot));
  box.hidden = false;
}

function hideInfo() {
  const box = S.host?.querySelector(".rmInfo");
  if (box) { box.hidden = true; box.replaceChildren(); }
}

// build the panel with DOM calls (text is never parsed as HTML)
function buildInfo(title, rows, list, foot) {
  const out = [];
  const close = document.createElement("button");
  close.className = "rmX";
  close.type = "button";
  close.setAttribute("aria-label", "Close");
  close.textContent = "×";
  close.addEventListener("click", hideInfo);
  out.push(close);
  const h = document.createElement("h3");
  h.textContent = title;
  out.push(h);
  rows.forEach(([k, val, diff]) => {
    const r = document.createElement("div");
    r.className = "rmRow";
    const kk = document.createElement("span");
    kk.textContent = k;
    const vv = document.createElement("b");
    vv.textContent = val;
    r.append(kk, vv);
    out.push(r);
    if (diff) {
      const d = document.createElement("div");
      d.className = "rmDiff";
      d.textContent = diff;
      out.push(d);
    }
  });
  if (list && list.items.length) {
    const lh = document.createElement("p");
    lh.className = "rmListHead";
    lh.textContent = list.head;
    out.push(lh);
    const ul = document.createElement("ul");
    ul.className = "rmList";
    list.items.forEach(([a, b, c]) => {
      const li = document.createElement("li");
      const s1 = document.createElement("span");
      s1.textContent = a;
      const s2 = document.createElement("span");
      s2.className = "rmName";
      s2.textContent = b;
      const s3 = document.createElement("b");
      s3.textContent = c;
      li.append(s1, s2, s3);
      ul.append(li);
    });
    out.push(ul);
  }
  if (foot) {
    const f = document.createElement("p");
    f.className = "rmFoot";
    f.textContent = foot;
    out.push(f);
  }
  return out;
}

function diffUsd(now, prev, label) {
  if (prev == null) return "No record " + label;
  const d = Math.round((now - prev) * 100) / 100;
  return `${d >= 0 ? "+" : "−"}${fmtUsd(Math.abs(d))} ${label}`;
}
function diffMin(d, label) {
  return `${d >= 0 ? "+" : "−"}${Math.abs(Math.round(d))} min ${label}`;
}
function diffNum(d, label) {
  return `${d >= 0 ? "+" : "−"}${Math.abs(d)} ${label}`;
}

function showPick(id) {
  const t = (S.data?.tasks?.today || []).find((x) => x.id === id);
  const box = S.host?.querySelector(".rmPick");
  if (!t || !box) return;
  S.picked = id;
  box.querySelector("p").textContent = t.title;
  box.querySelector(".rmDone").disabled = false;
  box.hidden = false;
}

function hidePick() {
  S.picked = null;
  const box = S.host?.querySelector(".rmPick");
  if (box) box.hidden = true;
}

async function finishPicked() {
  const id = S.picked;
  if (!id) return;
  const box = S.host.querySelector(".rmPick");
  box.querySelector(".rmDone").disabled = true;
  try {
    const r = await fetch("/api/room/tasks/" + encodeURIComponent(id) + "/done", { method: "POST" });
    if (!r.ok) throw new Error("HTTP " + r.status);
    hidePick();
    load(S.period);
  } catch (e) {
    box.querySelector(".rmDone").disabled = false;
    setHint("Could not mark that task done. Check that the Desk server is running.");
  }
}

function drawTasks(t) {
  const desk = S.scene.getObjectByName("slot-desk");
  clearGroup(desk);
  const wood = new THREE.MeshStandardMaterial({ color: 0x7a5c3e, roughness: 0.8 });
  const top = new THREE.Mesh(new THREE.BoxGeometry(2.2, 0.12, 1.2), wood);
  top.position.set(0, 0.9, 0);
  top.castShadow = true;
  top.userData.info = { type: "tasks" };
  desk.add(top);
  [[-1.0, -0.5], [1.0, -0.5], [-1.0, 0.5], [1.0, 0.5]].forEach(([x, z]) => {
    const leg = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.9, 0.1), wood);
    leg.position.set(x, 0.45, z);
    desk.add(leg);
  });
  if (!t) return;
  // two columns, three rows; small labels so neighbours do not pile up
  t.today.slice(0, 6).forEach((it, i) => {
    const x = (i % 2 === 0 ? -0.55 : 0.55);
    const z = -0.45 + Math.floor(i / 2) * 0.45;
    const card = new THREE.Mesh(
      new THREE.BoxGeometry(0.5, 0.02, 0.36),
      new THREE.MeshStandardMaterial({ color: it.status === "doing" ? 0xd9b25f : 0xf2ead8, roughness: 0.9 }),
    );
    card.position.set(x, 0.98, z);
    card.userData.taskId = it.id;
    desk.add(card);
    const tag = labelSprite(it.title, it.status === "doing" ? "in progress" : it.due ? "due " + it.due : "today", 1.05, 11);
    tag.position.set(x, 1.55, z);
    tag.userData.taskId = it.id;
    desk.add(tag);
  });
  if (t.todayCount > t.today.length) {
    const more = labelSprite("More tasks", "+" + (t.todayCount - t.today.length));
    more.position.set(1.4, 1.5, -0.6);
    desk.add(more);
  }
}

// ---- numbers: read from the Desk server (read only) ----------------------------
async function load(period) {
  const token = (S.token = Symbol());
  setBar("money", "…");
  let v;
  try {
    const r = await fetch("/api/room?period=" + encodeURIComponent(period), { cache: "no-store" });
    if (!r.ok) throw new Error("HTTP " + r.status);
    v = await r.json();
  } catch (e) {
    if (S.token !== token) return;
    setBar("money", "—");
    setHint("The numbers could not be read. Check that the Desk server is running.");
    return;
  }
  if (S.token !== token || !S.scene) return; // a newer choice or a closed view wins
  S.data = v;
  drawMoney(v.money);
  drawSleep(v.sleep);
  drawTasks(v.tasks);
  setBar("money", fmtUsd(v.money.balanceUsd));
  setBar("sleep", sleepText(v.sleep));
  setBar("tasks", v.tasks ? `${v.tasks.done} done` : "—");
  setBar("day", v.today);
  if (S.picked && !(v.tasks?.today || []).some((x) => x.id === S.picked)) hidePick();
  const sleepNote = v.sleep.avgMin == null
    ? ` No sleep written down in this period (last record ${v.sleep.lastRecord || "none"}).`
    : "";
  setHint(`${v.label}: in ${fmtUsd(v.money.inUsd)} · spent ${fmtUsd(v.money.spentUsd)}.${sleepNote} Drag to turn the room. Scroll to zoom.`);
}

function sleepText(s) {
  if (s.avgMin == null) return "No record";
  return `${Math.floor(s.avgMin / 60)}h ${String(s.avgMin % 60).padStart(2, "0")}m`;
}

function drawSleep(s) {
  // the bed: gold blanket when the average reaches the goal, cool blue when it does not, grey with no record
  const bed = S.scene.getObjectByName("slot-bed");
  clearGroup(bed);
  const blanketColor = s.avgMin == null ? 0x6f7380 : s.avgMin >= s.goalMin ? 0xd9b25f : 0x7f9bc4;
  const parts = [
    [2.0, 0.4, 1.3, 0x6b5a48, 0, 0.2, 0],     // frame
    [1.9, 0.25, 1.2, 0xf2ead8, 0, 0.52, 0],   // mattress
    [0.5, 0.16, 0.8, 0xffffff, -0.7, 0.7, 0], // pillow
    [1.1, 0.12, 1.3, blanketColor, 0.35, 0.66, 0], // blanket
  ];
  parts.forEach(([w, h, d, c, x, y, z]) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), new THREE.MeshStandardMaterial({ color: c, roughness: 0.8 }));
    m.position.set(x, y, z);
    m.castShadow = true;
    m.userData.info = { type: "sleep" };
    bed.add(m);
  });
  const tag = labelSprite("Sleep", sleepText(s));
  tag.position.set(0, 1.9, 0);
  tag.userData.info = { type: "sleep" };
  bed.add(tag);
}

function drawMoney(m) {
  // spending: one box per top category, the taller the more was spent
  const spend = S.scene.getObjectByName("slot-spend");
  clearGroup(spend);
  const cats = (m.categories || []).slice(0, 6);
  const max = Math.max(1, ...cats.map((c) => c.usd));
  const palette = [0xd9b25f, 0x8fb8a8, 0xc98a6b, 0x9aa9c9, 0xb3a0c4, 0xa5c27a];
  cats.forEach((c, i) => {
    const h = 0.35 + 1.8 * (c.usd / max);
    const box = new THREE.Mesh(
      new THREE.BoxGeometry(0.6, h, 0.6),
      new THREE.MeshStandardMaterial({ color: palette[i % palette.length], roughness: 0.7 }),
    );
    // one line along the left wall, so the labels do not pile up
    const z = i * 1.0 - (cats.length - 1) * 0.5;
    box.position.set(0, h / 2, z);
    box.castShadow = true;
    box.userData.info = { type: "cat", name: c.name };
    spend.add(box);
    const tag = labelSprite(c.name, fmtUsd(c.usd));
    tag.position.set(0, h + 0.4, z);
    tag.userData.info = { type: "cat", name: c.name };
    spend.add(tag);
  });

  // money: a shelf with coins, one coin stack per $50 of balance (up to 20)
  const wallet = S.scene.getObjectByName("slot-wallet");
  clearGroup(wallet);
  const shelf = new THREE.Mesh(
    new THREE.BoxGeometry(1.2, 0.12, 0.6),
    new THREE.MeshStandardMaterial({ color: 0x6b5a48, roughness: 0.8 }),
  );
  shelf.position.set(0, 1.0, 0);
  shelf.castShadow = true;
  shelf.userData.info = { type: "money" };
  wallet.add(shelf);
  const coins = Math.min(20, Math.max(0, Math.round(m.balanceUsd / 50)));
  const coinMat = new THREE.MeshStandardMaterial({ color: 0xd9b25f, metalness: 0.6, roughness: 0.3 });
  for (let i = 0; i < coins; i++) {
    const coin = new THREE.Mesh(new THREE.CylinderGeometry(0.2, 0.2, 0.05, 20), coinMat);
    coin.position.set(-0.3 + (i % 2) * 0.6, 1.1 + Math.floor(i / 2) * 0.06, 0);
    coin.userData.info = { type: "money" };
    wallet.add(coin);
  }
  const tag = labelSprite("Money", fmtUsd(m.balanceUsd));
  tag.position.set(0, 2.2, 0);
  tag.userData.info = { type: "money" };
  wallet.add(tag);
}

function labelSprite(title, sub, w = 1.5, maxLen = 14) {
  const c = document.createElement("canvas");
  c.width = 512;
  c.height = 160;
  const g = c.getContext("2d");
  g.fillStyle = "rgba(28,29,33,0.88)";
  g.beginPath();
  g.roundRect?.(8, 8, 496, 144, 24);
  g.fill();
  g.textAlign = "center";
  g.fillStyle = "#f2f2f4";
  g.font = "bold 46px -apple-system, 'Hiragino Sans', sans-serif";
  g.fillText(String(title).slice(0, maxLen), 256, 72);
  g.fillStyle = "#d9b25f";
  g.font = "bold 44px -apple-system, 'Hiragino Sans', sans-serif";
  g.fillText(String(sub), 256, 128);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true, depthWrite: false }));
  sp.scale.set(w, w * 0.31, 1);
  return sp;
}

function clearGroup(g) {
  while (g.children.length) {
    const o = g.children.pop();
    o.geometry?.dispose?.();
    const m = o.material;
    if (m) (m.map?.dispose?.(), m.dispose?.());
  }
}

function setBar(stat, text) {
  const el = S.host?.querySelector(`.rmBar[data-stat="${stat}"] b`);
  if (el) el.textContent = text;
}
function setHint(text) {
  const el = S.host?.querySelector(".rmHint");
  if (el) el.textContent = text;
}
function fmtUsd(n) {
  const v = Number(n) || 0;
  return (v < 0 ? "−$" : "$") + Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function setGauge(p, text) {
  const g = S.host?.querySelector("#rmGauge");
  if (!g) return;
  g.hidden = false;
  g.querySelector(".rmGaugeBar").style.width = Math.round(p * 100) + "%";
  g.querySelector(".rmGaugeText").textContent = text || "";
}
function hideGauge() {
  const g = S.host?.querySelector("#rmGauge");
  if (g) g.hidden = true;
}

function clamp(v, a, b) { return Math.min(b, Math.max(a, v)); }
