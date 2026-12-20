"""Learn videos (desk/learnvid.py). Gemini is never called: LEARNVID_FAKE or a stub."""
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ["LEARNVID_DIR"] = tempfile.mkdtemp(prefix="learnvid-test-")
os.environ["LEARNVID_FAKE"] = "1"
import learnvid  # noqa: E402

URL = "https://www.youtube.com/watch?v=abcdefghijk"


class VideoId(unittest.TestCase):
    def test_links(self):
        for u in ("https://www.youtube.com/watch?v=abcdefghijk&t=30s", "youtu.be/abcdefghijk?si=x",
                  "https://m.youtube.com/watch?v=abcdefghijk", "https://www.youtube.com/shorts/abcdefghijk",
                  "https://www.youtube-nocookie.com/embed/abcdefghijk", "https://youtube.com/live/abcdefghijk"):
            self.assertEqual(learnvid.video_id(u), "abcdefghijk", u)

    def test_not_links(self):
        for u in ("abcdefghijk", "https://vimeo.com/123", "https://evil.com/watch?v=abcdefghijk",
                  "https://www.youtube.com/watch?v=short", "", None, "https://www.youtube.com/@channel"):
            self.assertIsNone(learnvid.video_id(u), u)


class Store(unittest.TestCase):
    def setUp(self):
        learnvid._write([])

    def test_add_and_duplicate(self):
        row, created = learnvid.add({"url": URL, "by": "claude", "title": "T", "why": "good"})
        self.assertTrue(created)
        self.assertEqual(row["by"], "claude")
        self.assertEqual(row["summary"]["state"], "pending")
        _, again = learnvid.add({"url": "https://youtu.be/abcdefghijk"})
        self.assertFalse(again)
        self.assertEqual(len(learnvid.view()["videos"]), 1)

    def test_page_is_me(self):
        row, _ = learnvid.add({"url": URL, "by": "anything"})
        self.assertEqual(row["by"], "me")

    def test_bad_link(self):
        with self.assertRaises(learnvid.LearnError):
            learnvid.add({"url": "https://example.com/x"})

    def test_remove_then_add_again(self):
        learnvid.add({"url": URL})
        learnvid.remove("abcdefghijk")
        self.assertEqual(learnvid.view()["videos"], [])
        _, created = learnvid.add({"url": URL})
        self.assertTrue(created)
        self.assertEqual(len(learnvid.view()["videos"]), 1)

    def test_status(self):
        learnvid.add({"url": URL})
        self.assertEqual(learnvid.set_status("abcdefghijk", "summary")["status"], "summary")
        with self.assertRaises(learnvid.LearnError):
            learnvid.set_status("abcdefghijk", "nope")


class Summary(unittest.TestCase):
    def setUp(self):
        learnvid._write([])
        learnvid.add({"url": URL})

    def test_fake_summary(self):
        r = learnvid.summarize("abcdefghijk")
        s = r["summary"]
        self.assertEqual(s["state"], "done")
        self.assertTrue(s["text"])
        self.assertEqual(s["v"], learnvid.VERSION)
        self.assertEqual([x["t"] for x in s["sections"]], [0, 120])
        self.assertIn("62万人", s["sections"][1]["detail"])
        self.assertEqual(s["facts"], ["1861年4月12日に開戦した。"])
        self.assertTrue(s["lessons"] and s["background"])
        self.assertEqual(r["title"], "Test video")
        self.assertEqual(r["duration"], 600)

    def test_title_from_claude_wins(self):
        learnvid._write([])
        learnvid.add({"url": URL, "title": "From Claude"})
        self.assertEqual(learnvid.summarize("abcdefghijk")["title"], "From Claude")

    def test_busy_waits_then_gives_up(self):
        with mock.patch.object(learnvid, "_ask_gemini", side_effect=learnvid.BusyError("busy")):
            for i in range(learnvid.RETRIES - 1):
                s = learnvid.summarize("abcdefghijk")["summary"]
                self.assertEqual(s["state"], "waiting")
                self.assertEqual(s["tries"], i + 1)
            self.assertEqual(learnvid.summarize("abcdefghijk")["summary"]["state"], "error")

    def test_free_limit_waits_an_hour(self):
        learnvid._write([])
        learnvid.add({"url": URL})
        with mock.patch.object(learnvid, "_ask_gemini", side_effect=learnvid.QuotaError("limit")):
            s = learnvid.summarize("abcdefghijk")["summary"]
        self.assertEqual(s["state"], "waiting")
        self.assertGreater(s["nextAt"] - s["at"], learnvid.RETRY_MS)
        self.assertGreater(learnvid.QUOTA_RETRIES, learnvid.RETRIES)

    def test_403_tries_every_model(self):
        import io
        import urllib.error
        calls = []

        def deny(req, timeout=None):
            calls.append(req.full_url)
            raise urllib.error.HTTPError(req.full_url, 403, "no", {}, io.BytesIO(b'{"error":{"message":"The caller does not have permission"}}'))
        with mock.patch.object(learnvid, "FAKE", False), mock.patch.object(learnvid, "_key", return_value="k"), \
                mock.patch.object(learnvid.urllib.request, "urlopen", side_effect=deny):
            with self.assertRaises(learnvid.LearnError) as cm:
                learnvid._ask_gemini(URL)
        self.assertEqual(len(calls), len(learnvid.MODELS))
        self.assertNotIsInstance(cm.exception, learnvid.BusyError)

    def test_error_is_kept(self):
        with mock.patch.object(learnvid, "_ask_gemini", side_effect=learnvid.LearnError("Gemini key is not set.")):
            s = learnvid.summarize("abcdefghijk")["summary"]
        self.assertEqual(s, {"state": "error", "error": "Gemini key is not set.", "at": s["at"]})

    def test_due(self):
        self.assertEqual(learnvid.due(), ["abcdefghijk"])  # pending
        learnvid._update("abcdefghijk", lambda r: r.update({"summary": {"state": "waiting", "nextAt": 10 ** 15}}))
        self.assertEqual(learnvid.due(), [])
        self.assertEqual(learnvid.due(now=10 ** 15 + 1), ["abcdefghijk"])

    def test_clean_drops_bad_rows(self):
        s = learnvid._clean({"overview": "x", "sections": [{"t": "a", "title": "x"}, {"t": 30, "title": "", "detail": ""},
                                                           {"t": 90, "title": "b", "detail": "d"}, {"t": 10, "title": "a"}],
                             "facts": ["f", "", 3], "durationSec": "zz"}, "m")
        self.assertEqual(s["sections"], [{"t": 10, "title": "a", "detail": ""}, {"t": 90, "title": "b", "detail": "d"}])
        self.assertEqual(s["facts"], ["f"])
        self.assertEqual(s["durationSec"], 0)

    def test_old_short_summary_is_made_again(self):
        learnvid._update("abcdefghijk", lambda r: r.update({"summary": {"state": "done", "text": "old", "toc": []}}))
        self.assertEqual(learnvid.due(), ["abcdefghijk"])
        learnvid.summarize("abcdefghijk")
        self.assertEqual(learnvid.due(), [])


class Handle(unittest.TestCase):
    def setUp(self):
        learnvid._write([])

    def test_routes(self):
        with mock.patch.object(learnvid, "kick") as k:
            code, out = learnvid.handle("POST", ["learnvids", "add"], {"url": URL})
            self.assertEqual(code, 200)
            self.assertTrue(out["created"])
            k.assert_called_once_with("abcdefghijk")
            self.assertEqual(learnvid.handle("GET", ["learnvids"], {})[0], 200)
            self.assertEqual(learnvid.handle("PUT", ["learnvids", "abcdefghijk"], {"status": "watched"})[1]["video"]["status"], "watched")
            self.assertEqual(learnvid.handle("POST", ["learnvids", "abcdefghijk", "summarize"], {})[0], 200)
            self.assertEqual(learnvid.handle("POST", ["learnvids", "../etc", "remove"], {})[0], 404)
            self.assertEqual(learnvid.handle("POST", ["learnvids", "add"], {"url": "nope"})[0], 400)
            self.assertEqual(learnvid.handle("POST", ["learnvids", "abcdefghijk", "remove"], {})[0], 200)
            self.assertEqual(learnvid.view()["videos"], [])


if __name__ == "__main__":
    unittest.main()
