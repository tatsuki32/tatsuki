import test from "node:test";
import assert from "node:assert/strict";
import { cleanRange } from "../src/worker.js";

test("cleanRange keeps only title, times, kind, icon and the four flags", () => {
  const r = cleanRange([{ ref: "event:a1", t: "Client call", s: 100, e: 200, k: "fix", ic: "video", room: true, url: "https://x", location: "Home" },
    { ref: "bad ref!", t: "x", s: 1, e: 2 }, { ref: "event:a2", t: "Trip", s: 300, e: 300, ad: true }]);
  assert.equal(r.length, 2);
  assert.deepEqual(Object.keys(r[0]).sort(), ["e", "ic", "k", "ref", "room", "s", "t"]);
  assert.equal(r[1].ad, true);
  assert.equal(cleanRange("nope").length, 0);
});
