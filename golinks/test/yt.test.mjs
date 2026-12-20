import { test } from "node:test";
import assert from "node:assert/strict";
import { parseFeed } from "../src/yt.js";

const XML = `<?xml version="1.0"?><feed xmlns:yt="http://www.youtube.com/xml/schemas/2015"><title>Ch</title><author><name>Test &amp; Ch</name></author>
<entry><yt:videoId>abcdefghijk</yt:videoId><title>First &lt;one&gt;</title><link rel="alternate" href="https://www.youtube.com/watch?v=abcdefghijk"/><published>2026-12-19T10:00:00+00:00</published></entry>
<entry><yt:videoId>bcdefghijkl</yt:videoId><title>Short</title><link rel="alternate" href="https://www.youtube.com/shorts/bcdefghijkl"/><published>2026-12-18T10:00:00+00:00</published></entry>
<entry><yt:videoId>bad</yt:videoId><title>x</title></entry></feed>`;

test("parses the channel feed", () => {
  const f = parseFeed(XML);
  assert.equal(f.name, "Test & Ch");
  assert.equal(f.videos.length, 2);
  assert.deepEqual(f.videos[0], { id: "abcdefghijk", title: "First <one>", published: "2026-12-19T10:00:00+00:00", short: false });
  assert.equal(f.videos[1].short, true);
});
