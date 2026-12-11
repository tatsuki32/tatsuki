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
        self.assertIn("本文［1］。", t)
        self.assertNotIn("#a", t)
        self.assertIn("- ［1］題 https://e.x", t)

    def test_make_once(self):
        np = FakeNote()
        r = blog_note.make("mui-ne", np=np)
        self.assertEqual(r["key"], "nabc")
        self.assertEqual(np.uploads, ["a.jpg", "b.jpg"])
        saved = np.reqs[-1][2]["body"]
        self.assertIn("<figcaption>看板</figcaption>", saved)
        self.assertLess(saved.index("海"), saved.index("見出し"))  # photos stay where they were
        self.assertIn("出典", saved)
        np2 = FakeNote()
        blog_note.make("mui-ne", np=np2)
        self.assertEqual(np2.reqs, [])  # never a second draft

    def test_ensure_never_raises(self):
        class Bad(FakeNote):
            def me(self):
                raise RuntimeError("signed out")
        self.assertIsNone(blog_note.ensure("mui-ne", np=Bad()))
        self.assertIn("signed out", blog_note._load()["mui-ne"]["error"])

    def test_published_once(self):
        blog_note.make("mui-ne", np=FakeNote())
        mac, tg = [], []
        self.assertTrue(blog_note.published("mui-ne", "ムイネ", mac=mac.append, tg=tg.append))
        self.assertIn("https://editor.note.com/notes/nabc/edit/", tg[0])
        self.assertFalse(blog_note.published("mui-ne", "ムイネ", mac=mac.append, tg=tg.append))
        self.assertEqual(len(tg), 1)


if __name__ == "__main__":
    unittest.main()
