import test from "node:test";
import assert from "node:assert/strict";
import { cleanRange } from "../src/worker.js";

test("cleanRange keeps only title, times, kind, icon and the four flags", () => {
  const r = cleanRange([{ ref: "event:a1", t: "Client call", s: 100, e: 200, k: "fix", ic: "video", room: true, url: "https://x", location: "Home" },
    { ref: "bad ref!", t: "x", s: 1, e: 2 }, { ref: "event:a2", t: "Trip", s: 300, e: 300, ad: true }]);
  assert.equal(r.length, 2);
  assert.deepEqual(Object.keys(r[0]).sort(), ["e", "ic", "k", "ref", "room", "s", "t", "url"]);  // his call link reaches his phone (2026-12-26)
  assert.equal(r[1].ad, true);
  assert.equal(cleanRange("nope").length, 0);
});

test("an event change from the page is cleaned like the Mac cleans it", async () => {
  const { cleanEv } = await import("../src/worker.js");
  const t = Date.parse("2026-12-26T09:00:00Z");
  assert.equal(cleanEv({ op: "add", t: "Dentist", start: t + 36e5, min: 45, rep: "weekly" }, "aaaaaa", t).rep, "weekly");
  assert.equal(cleanEv({ op: "add", t: " ", start: t, min: 30 }, "aaaaaa", t), null);
  assert.equal(cleanEv({ op: "del", ref: "event:new-x_0" }, "aaaaaa", t), null);
  assert.equal(cleanEv({ op: "edit", ref: "event:abc_1", t: "", start: t + 4e11, min: 30 }, "aaaaaa", t), null);
  assert.deepEqual(cleanEv({ op: "del", ref: "event:abc_1", all: true }, "aaaaaa", t), { id: "aaaaaa", act: "ev", op: "del", all: true, at: t, ref: "event:abc_1" });
});
