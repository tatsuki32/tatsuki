"""Blog -> note draft: python3 -m unittest desk.tests.test_blog_note
No network: note_post is a fake, notifications are lists."""
import os
import sys
import tempfile
import unittest

TMP = tempfile.mkdtemp()
# never the real folders, whichever test module imports blog first
os.environ.setdefault("DESK_BLOG_DIR", os.path.join(TMP, "blog"))
os.environ.setdefault("DESK_TANY_SITE", os.path.join(TMP, "site"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import blog  # noqa: E402
import blog_note  # noqa: E402
import note_post  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200 + b"\xff\xd9"


class FakeNote:
    API = "https://note.com/api"
    to_html = staticmethod(note_post.to_html)
    _tag = staticmethod(note_post._tag)

    def __init__(self):
        self.uploads, self.reqs, self.eyecatch = [], [], []

    def upload_image(self, path):
        self.uploads.append(os.path.basename(path))
        return f"https://assets.example/{len(self.uploads)}.jpg"

    def me(self):
        return {"id": 7}

    def _req(self, method, url, body=None, ctype=None, editor=False):
        self.reqs.append((method, url, body))
        return 201, {"data": {"id": 99, "key": "nabc"}}

    def set_eyecatch(self, nid, path):
        self.eyecatch.append(nid)
        return True

    def note_info(self, key, draft=False):
        body = "".join(b["body"] for _, u, b in self.reqs if b and "draft_save" in u)
        return {"id": 99, "status": getattr(self, "status", "draft"), "body": body}

    def publish(self, key, hashtags=()):
        self.published = key
        return f"https://note.com/me/n/{key}"


def write_post(slug="mui-ne"):
    os.makedirs(os.path.join(blog.POSTS, slug, "img"), exist_ok=True)
    for n in ("a.jpg", "b.jpg"):
        open(os.path.join(blog.POSTS, slug, "img", n), "wb").write(JPEG)
    open(os.path.join(blog.POSTS, slug + ".md"), "w", encoding="utf-8").write(
        "---\ntitle: ムイネ\nslug: mui-ne\nimage: img/a.jpg\n---\n最初の段落。\n\n![海](img/a.jpg)\n\n## 見出し\n\n日食[^1]。\n\n![看板](img/b.jpg)\n\n#ムイネ #旅\n\n[^1]: 題（発行元）| https://example.com/x | 2026.12.11 に確認\n")


class T(unittest.TestCase):
    def setUp(self):
        self.old = (blog.POSTS, blog_note.STATE)
        blog.POSTS = os.path.join(TMP, "posts")
        blog_note.STATE = os.path.join(TMP, "note.json")
        if os.path.exists(blog_note.STATE):
            os.remove(blog_note.STATE)
        write_post()

    def tearDown(self):
        blog.POSTS, blog_note.STATE = self.old

    def test_text(self):
        t = blog_note.note_text("本文[^1]。\n\n#a #b\n\n[^1]: 題 | https://e.x | 確認", "https://tany.im/blog/x/")
        self.assertIn("https://tany.im/blog/x/", t.splitlines()[0])
        self.assertIn("本文。", t)
        self.assertNotIn("#a", t)
        self.assertNotIn("https://e.x", t)  # footnotes stay on the blog
        self.assertIn("出典1件", t)

    def test_trailer_is_short(self):
        body = "はじめ。\n\n" + "\n\n".join(f"## 見出し{i}\n\n" + "あ" * 300 for i in range(10))
        t = blog_note.note_text(body, "https://tany.im/blog/x/")
        self.assertIn("見出し0", t)
        self.assertNotIn("あ" * 300 + "\n\n## 見出し2", t)
        self.assertLess(len(t), 2200)
        self.assertIn("- 見出し8", t)  # the rest is listed, not given
        self.assertTrue(t.rstrip().endswith("https://tany.im/blog/x/"))

    def test_make_once(self):
        np = FakeNote()
        r = blog_note.make("mui-ne", np=np)
        self.assertEqual(r["key"], "nabc")
        self.assertEqual(np.uploads, ["a.jpg"])  # the trailer never ends on a photo
        saved = np.reqs[-1][2]["body"]
        self.assertIn("<figcaption>海</figcaption>", saved)
        self.assertLess(saved.index("海"), saved.index("見出し"))  # photos stay where they were
        self.assertIn("続きはブログで", saved)
        np2 = FakeNote()
        blog_note.make("mui-ne", np=np2)
        self.assertEqual(np2.reqs, [])  # never a second draft

    def test_trailer_rewrites_same_note(self):
        blog_note.make("mui-ne", np=FakeNote())
        np = FakeNote()
        r = blog_note.trailer("mui-ne", np=np)
        self.assertEqual(r["id"], 99)
        self.assertTrue(any("draft_save?id=99" in u for _, u, _ in np.reqs))
        self.assertFalse(any(u.endswith("text_notes?user_id=7") for _, u, _ in np.reqs))  # no new note

    def test_ensure_never_raises(self):
        class Bad(FakeNote):
            def me(self):
                raise RuntimeError("signed out")
        self.assertIsNone(blog_note.ensure("mui-ne", np=Bad()))
        self.assertIn("signed out", blog_note._load()["mui-ne"]["error"])

    def test_publish_once(self):
        np, mac, tg = FakeNote(), [], []
        link = blog_note.publish("mui-ne", "ムイネ", np=np, mac=mac.append, tg=tg.append, live=lambda u: True)
        self.assertEqual(link, "https://note.com/me/n/nabc")
        self.assertEqual(np.published, "nabc")
        self.assertIn("https://note.com/me/n/nabc", tg[0])
        np2 = FakeNote()
        self.assertEqual(blog_note.publish("mui-ne", "ムイネ", np=np2, mac=mac.append, tg=tg.append, live=lambda u: True), link)
        self.assertEqual(np2.reqs, [])  # never twice
        self.assertEqual(len(tg), 1)

    def test_not_live_not_published(self):
        np, tg = FakeNote(), []
        self.assertIsNone(blog_note.publish("mui-ne", "ムイネ", np=np, mac=lambda n: None, tg=tg.append, live=lambda u: False))
        self.assertFalse(hasattr(np, "published"))
        self.assertIn("answer", blog_note._load()["mui-ne"]["error"])
        blog_note.publish("mui-ne", "ムイネ", np=np, mac=lambda n: None, tg=tg.append, live=lambda u: False)
        self.assertEqual(len(tg), 1)  # told once per reason

    def test_never_publishes_the_whole_post(self):
        class Whole(FakeNote):
            def note_info(self, key, draft=False):
                return {"id": 99, "status": "draft", "body": "<p>" + "あ" * 9000 + "</p>"}
        np = Whole()
        self.assertIsNone(blog_note.publish("mui-ne", "ムイネ", np=np, mac=lambda n: None, tg=lambda t: None, live=lambda u: True))
        self.assertFalse(hasattr(np, "published"))

    def test_off_switch(self):
        os.environ["BLOGADMIN_NOTE"] = "0"
        try:
            self.assertIsNone(blog_note.publish("mui-ne", np=FakeNote(), live=lambda u: True))
        finally:
            del os.environ["BLOGADMIN_NOTE"]


if __name__ == "__main__":
    unittest.main()
