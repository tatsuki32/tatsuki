"""Blog -> X set of two: python3 -m unittest desk.tests.test_blog_x
No network: Claude, go.tany.im and the notifications are fakes."""
import io
import json
import os
import sys
import tempfile
import unittest

TMP = tempfile.mkdtemp()
os.environ.setdefault("DESK_BLOG_DIR", os.path.join(TMP, "blog"))
os.environ.setdefault("DESK_TANY_SITE", os.path.join(TMP, "site"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import blog  # noqa: E402
import blog_x  # noqa: E402

POST = {"slug": "mui-ne", "title": "ムイネ", "lead": "安い", "date": "2026-12-25", "image": "", "body": "1泊750円。\n\n![海](img/a.jpg)\n"}


def claude(text):
    def opener(req, timeout=0):
        return io.BytesIO(json.dumps({"content": [{"type": "text", "text": json.dumps({"text": text})}]}).encode())
    return opener


class FakeGo:
    def __init__(self, answer=None):
        self.added, self.answer = [], answer or {"ok": True, "link": "https://x.com/i/web/status/1", "replyLink": "https://x.com/i/web/status/2"}

    def shorten(self, url, *a):
        return "https://go.tany.im/abc"

    def upload(self, path):
        return "k"

    def queue_add(self, rec):
        self.added.append(rec)
        return {"id": "q-1"}

    def queue_list(self):
        return [{"id": "q-1", "reply": "" if getattr(self, "old", False) else self.added[-1]["reply"]}]

    def queue_do(self, qid, action):
        self.did = getattr(self, "did", []) + [action]
        return self.answer


class T(unittest.TestCase):
    def setUp(self):
        blog_x.STATE = os.path.join(TMP, "x.json")
        if os.path.exists(blog_x.STATE):
            os.remove(blog_x.STATE)
        self.old = (blog_x._post, blog_x._account)
        blog_x._post = lambda slug: dict(POST)
        blog_x._account = lambda: "x:1"

    def tearDown(self):
        blog_x._post, blog_x._account = self.old

    def test_problem(self):
        self.assertEqual(blog_x.problem("1泊750円のホステル。\n全文はリプに"), "")
        self.assertIn("link", blog_x.problem("読んで https://tany.im/blog/x/"))
        self.assertIn("hashtag", blog_x.problem("旅 #ベトナム"))
        self.assertIn("long", blog_x.problem("あ" * 141))
        self.assertIn("絶対", blog_x.problem("絶対行くべき"))

    def test_post_once_with_reply(self):
        go, tg = FakeGo(), []
        link = blog_x.post("mui-ne", go=go, opener=claude("1泊750円だった。\n続きはリプで"), live=lambda u: True, mac=lambda n: None, tg=tg.append)
        self.assertEqual(link, "https://x.com/i/web/status/1")
        rec = go.added[0]
        self.assertNotIn("http", rec["text"])  # post 1 has no link
        self.assertIn("https://go.tany.im/abc", rec["reply"])  # the link is in the reply
        self.assertEqual(len(tg), 1)
        go2 = FakeGo()
        blog_x.post("mui-ne", go=go2, opener=claude("x"), live=lambda u: True, mac=lambda n: None, tg=tg.append)
        self.assertEqual(go2.added, [])  # never twice

    def test_bad_text_never_sent(self):
        go, tg = FakeGo(), []
        self.assertIsNone(blog_x.post("mui-ne", go=go, opener=claude("見て https://tany.im/blog/mui-ne/"), live=lambda u: True, mac=lambda n: None, tg=tg.append))
        self.assertEqual(go.added, [])
        blog_x.post("mui-ne", go=go, opener=claude("見て https://tany.im/blog/mui-ne/"), live=lambda u: True, mac=lambda n: None, tg=tg.append)
        self.assertEqual(len(tg), 1)  # told once per reason

    def test_old_worker_never_half(self):
        go = FakeGo()
        go.old = True
        self.assertIsNone(blog_x.post("mui-ne", go=go, opener=claude("ok"), live=lambda u: True, mac=lambda n: None, tg=lambda t: None))
        self.assertEqual(go.did, ["cancel"])

    def test_not_live(self):
        go = FakeGo()
        self.assertIsNone(blog_x.post("mui-ne", go=go, opener=claude("ok"), live=lambda u: False, mac=lambda n: None, tg=lambda t: None))
        self.assertEqual(go.added, [])

    def test_off_switch(self):
        os.environ["BLOG_X"] = "0"
        try:
            self.assertIsNone(blog_x.post("mui-ne", go=FakeGo(), opener=claude("ok"), live=lambda u: True))
        finally:
            del os.environ["BLOG_X"]


if __name__ == "__main__":
    unittest.main()
