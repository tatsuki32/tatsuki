// node --test desk/tests/zenstudy.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import "../zenstudy.js";
const { newState, step, clock, worth, spoken, howLong } = globalThis.ZenTimer;

const vid = (o) => ({ key: 1, duration: 470, time: 0, paused: false, ended: false, rate: 1, byHand: false, lecture: true, ...o });
// run one sample a second; f(second) gives the player's state
function run(st, from, to, f) {
  const rings = [];
  let last;
  for (let s = from; s <= to; s++) { last = step(st, f(s), s * 1000); if (last.ring) rings.push([s, last.ring]); }
  return { rings, last };
}

test("7:50 counts down and rings once at the end", () => {
  const st = newState();
  assert.equal(clock(step(st, vid(), 0).left), "7:50");
  assert.deepEqual(run(st, 1, 469, (s) => vid({ time: s })).rings, []);
  const { rings, last } = run(st, 470, 700, () => vid({ time: 470, paused: true, ended: true }));
  assert.deepEqual(rings, [[470, "end"]]);
  assert.equal(last.mode, "ended");
});
test("speed and skipping change the time left", () => {
  const st = newState();
  assert.equal(step(st, vid({ rate: 2 }), 0).left, 235);
  assert.equal(step(st, vid({ time: 370 }), 1000).left, 100);
});
test("stops by itself: rings after 5 s", () => {
  const st = newState();
  run(st, 0, 10, (s) => vid({ time: s }));
  assert.deepEqual(run(st, 11, 17, () => vid({ time: 10, paused: true })).rings, [[16, "stop"]]);
});
test("paused by hand: waits a minute", () => {
  const st = newState();
  run(st, 0, 10, (s) => vid({ time: s }));
  assert.deepEqual(run(st, 11, 72, () => vid({ time: 10, paused: true, byHand: true })).rings, [[71, "stop"]]);
});
test("frozen while loading rings; playing again resets", () => {
  const st = newState();
  run(st, 0, 10, (s) => vid({ time: s }));
  assert.deepEqual(run(st, 11, 18, () => vid({ time: 10 })).rings, [[18, "stop"]]);
  assert.equal(step(st, vid({ time: 11 }), 19000).mode, "playing");
  assert.deepEqual(run(st, 20, 27, () => vid({ time: 11 })).rings, [[27, "stop"]]);
});
test("a page that is only opened stays quiet; Stop alarm keeps quiet", () => {
  const st = newState();
  assert.deepEqual(run(st, 0, 300, () => vid({ paused: true })).rings, []);
  step(st, vid({ time: 1 }), 301000);
  step(st, vid({ time: 470, paused: true, ended: true }), 302000);
  st.quiet = true;
  assert.deepEqual(run(st, 303, 400, () => vid({ time: 470, paused: true, ended: true })).rings, []);
});
test("a new video starts a new count", () => {
  const st = newState();
  step(st, vid({ time: 1 }), 0);
  step(st, vid({ time: 470, paused: true, ended: true }), 1000);
  assert.equal(step(st, vid({ key: 2, duration: 615, paused: true }), 2000).mode, "idle");
  assert.equal(clock(step(st, vid({ key: 2, duration: 615, time: 0.5 }), 3000).left), "10:15");
  assert.equal(step(st, null, 4000).mode, "idle");
});
test("only a stop he did not make is logged, once", () => {
  const logs = (o) => {
    const st = newState();
    run(st, 0, 10, (s) => vid({ time: s }));
    let n = 0;
    for (let s = 11; s <= 200; s++) if (step(st, vid({ time: 10, ...o }), s * 1000).log) n++;
    return n;
  };
  assert.equal(logs({ paused: true }), 1);
  assert.equal(logs({}), 1); // frozen
  assert.equal(logs({ paused: true, byHand: true }), 0);
  assert.equal(logs({ time: 470, paused: true, ended: true }), 0);
});
test("clock", () => { assert.equal(clock(3725), "1:02:05"); assert.equal(clock(-1), "0:00"); });
test("stopped: twice at most; other sites never ring for his own pause", () => {
  let st = newState();
  run(st, 0, 10, (s) => vid({ time: s }));
  assert.deepEqual(run(st, 11, 200, () => vid({ time: 10, paused: true })).rings, [[16, "stop"], [46, "stop"]]);
  st = newState();
  run(st, 0, 10, (s) => vid({ time: s, lecture: false }));
  assert.deepEqual(run(st, 11, 400, () => vid({ time: 10, paused: true, byHand: true, lecture: false })).rings, []);
});
test("which videos count", () => {
  const v = { duration: 600, muted: false, loop: false, w: 640, h: 360, ad: false };
  assert.ok(worth(v, ""));
  for (const o of [{ duration: Infinity }, { duration: NaN }, { duration: 20 }, { loop: true }, { w: 100 }, { ad: true }, { muted: true }]) assert.ok(!worth({ ...v, ...o }, ""), JSON.stringify(o));
  assert.ok(worth({ ...v, muted: true }, "youtube"));
  assert.ok(worth({ ...v, duration: 30, muted: true }, "zen"));
});
test("what is said", () => {
  assert.equal(spoken("オリエンテーション", "ZEN Study"), "オリエンテーション");
  assert.equal(spoken("【公式】🎬 How to learn faster | Some Channel", "YouTube"), "How to learn faster");
  assert.equal(spoken("My talk - Vimeo", "Vimeo"), "My talk");
  assert.ok(spoken("a very long title that goes on and on and on and never ends", "").length <= 40);
  assert.equal(spoken("", "x"), "");
  assert.equal(howLong(557), "9 minutes"); assert.equal(howLong(60), "1 minute"); assert.equal(howLong(3900), "1 hour 5 minutes"); assert.equal(howLong(3600), "1 hour");
});
