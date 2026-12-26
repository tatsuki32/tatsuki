"""Learn videos channel watch (desk/learnvid_channels.py). No network: the feed is a stub."""
import os
import sys
import tempfile
import unittest
from unittest import mock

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

    def daily(self):
        lc._save("channels.json", [{"c": "@a", "name": "A", "kind": "fav", "daily": True}])

    def test_daily_checked_every_night_at_22_japan(self):
        self.daily()
        t = lc.slot(NOW) + 60000
        self.assertEqual(t // 3600000 % 24, 13)
        self.assertEqual(len(lc.check(now=t)["added"]), 1)
        self.feeds["@a"]["videos"].insert(0, dict(vid(4, 0), published=iso(t)))
        self.assertTrue(lc.check(now=t + DAY - 120000)["skipped"])
        self.assertEqual(len(lc.check(now=t + DAY)["added"]), 1)
        self.assertTrue(learnvid.get(vid(4, 0)["id"])["full"])

    def test_daily_channel_that_failed_is_tried_again(self):
        self.daily()
        good, self.feeds["@a"] = self.feeds["@a"], {"error": "feed 429"}
        self.assertIn("@a", lc.check(now=NOW)["errors"])
        self.feeds["@a"] = good
        self.assertTrue(lc.check(now=NOW + 60000)["skipped"])
        r = lc.check(now=NOW + lc.DAILY_RETRY_MS)
        self.assertEqual((len(r["added"]), r["errors"]), (1, {}))

    def test_over_the_limit_comes_next_time(self):
        self.daily()
        lc.check(now=NOW)
        self.feeds["@a"]["videos"] = [vid(n, 0) for n in (11, 12, 13)]
        self.assertEqual(len(lc.check(now=NOW + DAY)["added"]), 2)
        self.assertEqual([v["id"] for v in lc.check(now=NOW + 2 * DAY)["added"]], [vid(13, 0)["id"]])

    def test_tells_once_when_ready_and_never_at_night(self):
        from datetime import datetime
        self.daily()
        sent = []
        lc._send = lambda title, text: sent.append((title, text))
        self.addCleanup(setattr, lc, "_send", None)
        at = lambda h, m=0: int(datetime(2027, 1, 15, h, m).timestamp() * 1000)
        self.feeds["@a"]["videos"] = [dict(vid(1, 0), published=iso(at(9)))]
        lc.check(now=at(20))
        self.assertFalse(lc.tell(now=at(20, 5)))  # still being written
        learnvid.summarize(vid(1, 0)["id"])
        self.assertFalse(lc.tell(now=at(22)))     # bedtime
        self.assertTrue(lc.tell(now=at(20, 10)))
        self.assertFalse(lc.tell(now=at(20, 11)))
        self.assertEqual(len(sent), 1)
        self.assertIn("1 new video to read", sent[0][0])

    def test_no_answer_from_gemini_is_tried_again(self):
        learnvid.add({"url": "https://www.youtube.com/watch?v=" + vid(1, 1)["id"]})
        real = learnvid._ask_gemini
        self.addCleanup(setattr, learnvid, "_ask_gemini", real)

        def slow(url, more=False):
            raise learnvid.BusyError("took too long")
        learnvid._ask_gemini = slow
        self.assertEqual(learnvid.summarize(vid(1, 1)["id"])["summary"]["state"], "waiting")

    def test_slow_model_hands_over_to_the_next(self):
        import io
        import json
        import socket
        asked = []

        def opener(req, timeout=None):
            asked.append(req.full_url)
            if len(asked) == 1:
                raise socket.timeout("slow")
            return io.BytesIO(json.dumps({"candidates": [{"content": {"parts": [{"text": '{"overview": "ok"}'}]}}]}).encode())
        with mock.patch.object(learnvid, "FAKE", False), mock.patch.object(learnvid, "_key", lambda: "k"), \
                mock.patch.object(learnvid.urllib.request, "urlopen", opener):
            ans, model = learnvid._ask_gemini("https://www.youtube.com/watch?v=x")
        self.assertEqual((ans["overview"], model), ("ok", learnvid.MODELS[1]))


if __name__ == "__main__":
    unittest.main()
