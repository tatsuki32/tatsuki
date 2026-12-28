// Mixed languages: where a line may go and which language it gets (desk/langmix.js), and the word file (desk/langmix.json)
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const js = readFileSync(new URL("../langmix.js", import.meta.url), "utf8");
const pure = js.slice(js.indexOf("*/", js.indexOf("/* mixed-pure")) + 2, js.indexOf("/* /mixed-pure"));
const { spot, pickLang, hits } = new Function('const GAP=3,FAV=["ru","es","eo","ar","ky","sr","vi"];' + pure + "return {spot,pickLang,hits}")();
const page = { x: 0, y: 0, w: 400, h: 400 }, label = { x: 10, y: 10, w: 60, h: 20 }, size = { w: 80, h: 14 };

test("goes under the label when it is free", () => {
  assert.deepEqual(spot(label, size, [label], page), { x: 10, y: 31, w: 80, h: 14 });
});
test("goes to the right when something is below", () => {
  assert.equal(spot(label, size, [label, { x: 0, y: 34, w: 300, h: 20 }], page).x, 82);
});
test("no free spot: no line", () => {
  assert.equal(spot(label, size, [label, { x: 0, y: 34, w: 300, h: 20 }, { x: 90, y: 5, w: 40, h: 30 }], page), null);
});
test("never leaves the page (375px phone)", () => {
  assert.equal(spot({ x: 330, y: 380, w: 40, h: 20 }, size, [], { x: 0, y: 0, w: 375, h: 400 }), null);
});
test("never on top of anything, 2,000 random pages", () => {
  const r = n => Math.random() * n;
  for (let i = 0; i < 2000; i++) {
    const taken = [label, ...Array.from({ length: 12 }, () => ({ x: r(380), y: r(380), w: 5 + r(120), h: 5 + r(40) }))];
    const b = spot(label, size, taken, page);
    if (b) for (const t of taken) assert.equal(hits(b, t, 0), false);
  }
});
test("a language needs the word and shows once", () => {
  const langs = { ru: { w: { Home: "a" } }, fi: { w: { Home: "b", Today: "c" } } };
  assert.equal(pickLang(langs, "Today", new Set(), () => 0), "fi");
  assert.equal(pickLang(langs, "Home", new Set(["ru"]), () => 0), "fi");
  assert.equal(pickLang(langs, "Nope", new Set(), () => 0), null);
});
test("the word file is clean", () => {
  const d = JSON.parse(readFileSync(new URL("../langmix.json", import.meta.url), "utf8")), words = new Set(d.words);
  assert.ok(!d.langs.en && !d.langs.ja);
  for (const c of ["ru", "es", "eo", "ar", "ky"]) assert.ok(Object.keys(d.langs[c].w).length > 60, c);
  for (const [c, l] of Object.entries(d.langs)) for (const [w, t] of Object.entries(l.w)) {
    assert.ok(words.has(w) && t && t.length <= 48 && !/[<>{}[\]]/.test(t), c + " " + w);
  }
});
