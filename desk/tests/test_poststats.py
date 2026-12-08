"""Post Stats: snapshots, growth between nights, new comments once, the morning lines. Made-up posts only."""
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp()
os.environ["POSTSTATS_DIR"] = TMP
sys.path.insert(0, HERE)
import poststats  # noqa: E402


def ig(likes, comments, talk=()):
    def read(before):
        posts = {"ig:1": {"place": "instagram", "account": "demo", "title": "A trip post", "link": "https://example.com/p/1",
                          "at": 1, "n": {"likes": likes, "comments": comments, "views": likes * 10}}}
        return posts, [dict(t, post="ig:1") for t in talk], {}
    return read


def broken(before):
    return {}, [], {"note": "note did not answer"}


def no_blog(day):
    return {"blog:x": {"place": "blog", "account": "tany.im", "title": "Blog post", "link": "https://example.com/b/",
                       "at": 0, "day": {"views": 4}}}, [], {}


def no_links(day):
    return {"abc": {"source": "x", "original": "https://example.com", "clicks": 2, "post": ""}}


class PostStatsTest(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(TMP, ignore_errors=True)

    def test_nights(self):
        first = poststats.run("2026-12-01", {"instagram": ig(5, 1)}, no_blog, no_links)
        self.assertTrue(first["first"])
        self.assertNotIn("ig:1", first["grew"])
        self.assertEqual(poststats.view("1")["first"], True)
        hi = {"id": "ig:c1", "u": "someone", "at": 5, "text": "Nice!", "reply": False}
        snap = poststats.run("2026-12-02", {"instagram": ig(8, 2, [hi]), "note": broken}, no_blog, no_links)
        self.assertEqual(snap["grew"]["ig:1"], {"likes": 3, "comments": 1, "views": 30})
        self.assertEqual(len(snap["talk"]), 1)
        self.assertIn("note", snap["errors"])
        again = poststats.run("2026-12-03", {"instagram": ig(8, 2, [hi])}, no_blog, no_links)
        self.assertEqual(again["talk"], [])  # the same comment is new only once
        self.assertNotIn("ig:1", again["grew"])
        v = poststats.view("7")
        self.assertEqual(v["total"]["likes"], 3)
        self.assertEqual(v["total"]["newComments"], 1)
        self.assertEqual(v["talk"][0]["title"], "A trip post")
        self.assertEqual(v["total"]["clicks"], 6)
        h = poststats.home()
        self.assertEqual(h["day"], "2026-12-03")
        lines = poststats.mail_lines()
        self.assertTrue(lines[0].startswith("閲覧"))
        self.assertFalse(any("Nice!" in l for l in lines))  # never other people's words in the mail

    def test_due(self):
        import datetime as dt
        self.assertFalse(poststats.due(dt.datetime(2026, 12, 9, 2, 0)))


if __name__ == "__main__":
    unittest.main()
