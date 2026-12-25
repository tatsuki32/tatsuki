// Quick row on Home: the saved list is read safely (desk/index.html, qrParse)
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
const head = html.match(/const QR_MAX=4,[^\n]*\n/)[0];
const fn = html.match(/function qrParse\(raw,valid\)\{[\s\S]*?\n\}\n/)[0];
const qrParse = new Function(head + fn + "return qrParse;")();
const ok = id => ["wifi", "pc", "notes", "tasks", "calendar"].includes(id);

test("nothing saved gives QR and Info", () => {
  assert.deepEqual(qrParse(null, ok), [{ id: "wifi", label: "QR" }, { id: "pc", label: "Info" }]);
});
test("broken JSON or not a list falls back to the defaults", () => {
  assert.equal(qrParse("{oops", ok).length, 2);
  assert.equal(qrParse('{"id":"notes"}', ok).length, 2);
});
test("at most 4, no repeats, unknown screens dropped", () => {
  const raw = JSON.stringify([{ id: "notes" }, { id: "notes" }, { id: "nope" }, { id: "tasks" }, { id: "calendar" }, { id: "wifi" }, { id: "pc" }]);
  assert.deepEqual(qrParse(raw, ok).map(x => x.id), ["notes", "tasks", "calendar", "wifi"]);
});
test("an empty list stays empty (the row hides)", () => {
  assert.deepEqual(qrParse("[]", ok), []);
});
test("bad items are skipped and labels are short", () => {
  const raw = JSON.stringify([null, 5, { id: 3 }, { id: "pc", label: "x".repeat(99) }]);
  const r = qrParse(raw, ok);
  assert.equal(r.length, 1);
  assert.equal(r[0].label.length, 24);
});
