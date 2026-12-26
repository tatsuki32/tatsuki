import test from "node:test";
import assert from "node:assert/strict";
import { cleanTasks, cleanTaskAct } from "../src/tasks.js";

test("cleanTasks keeps only known fields and drops bad ids", () => {
  const d = cleanTasks({ tasks: [{ id: "t1", title: "Buy stamps", status: "doing", due: "2026-12-28", est: 9999, secret: "x" }, { id: "bad id!", title: "no" }],
    projects: [{ id: "p1", name: "Home", emoji: "🏠" }], types: ["Reply", 5] });
  assert.equal(d.tasks.length, 1);
  assert.equal(d.tasks[0].est, 1440);
  assert.equal(d.tasks[0].secret, undefined);
  assert.deepEqual(d.types, ["Reply", "5"]);
});

test("cleanTaskAct checks op, ids and fields", () => {
  assert.equal(cleanTaskAct({ op: "add", id: "t1", aid: "abcdef12", fields: {} }, 1), null);  // add needs a title
  assert.equal(cleanTaskAct({ op: "edit", id: "t1", aid: "abcdef12", fields: { nope: 1 } }, 1), null);
  assert.equal(cleanTaskAct({ op: "drop", id: "t1", aid: "abcdef12", fields: { title: "x" } }, 1), null);
  assert.equal(cleanTaskAct({ op: "edit", id: "t1", aid: "short", fields: { title: "x" } }, 1), null);
  const a = cleanTaskAct({ op: "edit", id: "t1", aid: "abcdef12", fields: { status: "done", due: "soon", plan: "2026-12-30", urgent: 1 } }, 5);
  assert.deepEqual(a, { op: "edit", id: "t1", aid: "abcdef12", fields: { status: "done", due: "", plan: "2026-12-30", urgent: true }, at: 5 });
});
