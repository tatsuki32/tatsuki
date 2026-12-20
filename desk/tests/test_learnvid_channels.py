"""Learn videos channel watch (desk/learnvid_channels.py). No network: the feed is a stub."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ["LEARNVID_DIR"] = tempfile.mkdtemp(prefix="learnvid-ch-test-")
os.environ["LEARNVID_FAKE"] = "1"
import learnvid  # noqa: E402
import learnvid_channels as lc  # noqa: E402

DAY = 86400000
NOW = 1_800_000_000_000


def iso(ms):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat()


def vid(n, age_days, short=False):
    return {"id": ("v%010d" % n)[:11], "title": "T%d" % n, "published": iso(NOW - age_days * DAY), "short": short}


class Watch(unittest.TestCase):
    def setUp(self):
        learnvid._write([])
        lc._save("channels.json", [{"c": "@a", "name": "A", "kind": "fav"}, {"c": "@b", "name": "B", "kind": "lang", "lang": "Serbian"}])
        lc._save("channels-state.json", {})
        self.feeds = {"@a": {"name": "A ch", "videos": [vid(1, 1), vid(2, 2), vid(3, 1, short=True)]},
                      "@b": {"error": "channel not found"}}
        lc._feed = lambda c: self.feeds[c]

    def tearDown(self):
        lc._feed = None

    def test_first_time_adds_only_the_newest(self):
        r = lc.check(now=NOW)
        self.assertEqual([v["id"] for v in r["added"]], [vid(1, 1)["id"]])
        self.assertIn("@b", r["errors"])

    def test_waits_three_days_then_adds_new(self):
        lc.check(now=NOW)
        self.feeds["@a"]["videos"].insert(0, vid(4, 0))
        self.assertTrue(lc.check(now=NOW + DAY)["skipped"])
        r = lc.check(now=NOW + 3 * DAY)
        self.assertEqual([v["id"] for v in r["added"]], [vid(4, 0)["id"]])

    def test_removed_video_is_not_added_back(self):
        lc._save("channels-state.json", {"last": 0, "seen": {"@a": []}})
        learnvid.add({"url": "https://www.youtube.com/watch?v=" + vid(1, 1)["id"]})
        learnvid.remove(vid(1, 1)["id"])
        r = lc.check(now=NOW)
        self.assertNotIn(vid(1, 1)["id"], [v["id"] for v in r["added"]])

    def test_old_and_short_videos_skipped(self):
        lc._save("channels-state.json", {"last": 0, "seen": {"@a": []}})
        self.feeds["@a"]["videos"] = [vid(5, 30), vid(6, 1, short=True)]
        self.assertEqual(lc.check(now=NOW)["added"], [])


if __name__ == "__main__":
    unittest.main()
