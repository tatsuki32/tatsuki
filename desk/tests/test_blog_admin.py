"""Tany Blog admin, the Mac side: python3 -m unittest desk.tests.test_blog_admin
No network: the Worker is a stub, Claude is fake (BLOGADMIN_FAKE_AI), deploy is echo."""
import os
import shutil
import sys
import tempfile
import unittest

TMP = tempfile.mkdtemp()
os.environ.update({"DESK_BLOG_DIR": os.path.join(TMP, "blog"), "DESK_TANY_SITE": os.path.join(TMP, "site"),
                   "BLOGADMIN_KEY": "k", "BLOGADMIN_DEPLOY": "echo", "BLOGADMIN_FAKE_AI": "1", "BLOGADMIN_NOTE": "0"})
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import blog  # noqa: E402
import blog_admin  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200 + b"\xff\xd9"
SLOT = 1796544600000  # 2026-12-06 17:10 JST


def draft(**kw):
    d = {"id": "a" * 16, "title": "ホテル暮らし", "slug": "hotel-life", "status": "queued", "slot": SLOT, "updated": 1,
         "body": "本文です。\n\n## 見出し\n\n1泊20ドル（出典が要る）。\n\n![部屋](img/0123456789.jpg)\n\n注[^1]。\n\n[^1]: 題 | https://example.com | 2026.12.06 に確認",
         "meta": {"place": "ホーチミン", "lead": "一行"}, "media": [{"name": "0123456789.jpg"}, {"name": "abcdefabcd.jpg"}]}
    d.update(kw)
    return d


class Stub:
    def __init__(self, due):
        self.due, self.calls = due, []

    def __call__(self, method, path, body=None, raw=False):
        self.calls.append((method, path, body))
        if path.startswith("due"):
            return {"due": self.due}
        if path.startswith("media/"):
            return JPEG
        return {"ok": True}


class T(unittest.TestCase):
    def setUp(self):
        # blog may have been imported by another test module first: use its folders, but never real ones
        tmp = os.path.realpath(tempfile.gettempdir())
        for d in (blog.DATA, blog.SITE):
            if not os.path.realpath(d).startswith(tmp):
                raise RuntimeError(f"refusing to test against a real folder: {d}")
            shutil.rmtree(d, ignore_errors=True)
        os.makedirs(blog.POSTS)
        os.makedirs(os.path.join(blog.SITE, "public"))
        os.environ.pop("BLOG_NOW", None)

    def test_publish_at_keeps_a_post_off_the_site(self):
        p = os.path.join(blog.POSTS, "x.md")
        with open(p, "w") as f:
            f.write("---\ntitle: X\ndate: 2026-12-06\npublish_at: 2026-12-06T17:10+09:00\n---\nbody\n")
        os.environ["BLOG_NOW"] = str(SLOT / 1000 - 60)
        self.assertEqual([q["slug"] for q in blog.posts()], [])
        os.environ["BLOG_NOW"] = str(SLOT / 1000 + 60)
        self.assertEqual([q["slug"] for q in blog.posts()], ["x"])

    def test_prepare_writes_post_photos_and_languages(self):
        blog_admin.api = Stub([])
        fixes, langs = blog_admin.prepare(draft())
        self.assertEqual(fixes, 1)
        src = open(os.path.join(blog.POSTS, "hotel-life.md"), encoding="utf-8").read()
        self.assertIn("publish_at: 2026-12-06T17:10+09:00", src)
        self.assertIn("date: 2026-12-06", src)
        self.assertNotIn("出典が要る", src)
        # only the photo used in the text is taken
        self.assertEqual(os.listdir(os.path.join(blog.POSTS, "hotel-life", "img")), ["0123456789.jpg"])
        self.assertEqual(sorted(langs), sorted(l for l, _, _ in blog.LANG_NAMES if l != "ja"))
        self.assertTrue(os.path.exists(os.path.join(blog.I18N, "en", "hotel-life.md")))

    def test_slug_of_a_hand_written_post_is_refused(self):
        with open(os.path.join(blog.POSTS, "hotel-life.md"), "w") as f:
            f.write("---\ntitle: mine\ndate: 2026-01-01\n---\nx\n")
        blog_admin.api = Stub([])
        with self.assertRaises(RuntimeError):
            blog_admin.prepare(draft())

    def test_round_prepares_then_publishes_at_the_slot(self):
        stub = blog_admin.api = Stub([draft()])
        blog_admin.library = lambda: 0
        self.assertEqual(blog_admin.once(now=SLOT / 1000 - 3600), [])
        self.assertTrue(os.path.exists(os.path.join(blog.POSTS, "hotel-life.md")))
        blog.build = lambda: None
        os.environ["BLOG_NOW"] = str(SLOT / 1000 + 60)
        self.assertEqual(blog_admin.once(now=SLOT / 1000 + 60), [("a" * 16, "published")])
        states = [b["state"] for m, p, b in stub.calls if p.endswith("/state")]
        self.assertEqual(states, ["publishing", "published"])

    def test_late_post_goes_to_the_next_slot(self):
        stub = blog_admin.api = Stub([draft()])
        blog_admin.library = lambda: 0
        self.assertEqual(blog_admin.once(now=SLOT / 1000 + 13 * 3600), [("a" * 16, "requeued")])
        self.assertFalse(os.path.exists(os.path.join(blog.POSTS, "hotel-life.md")))
        self.assertIn(("POST", "a" * 16 + "/state", {"state": "requeue"}), stub.calls)

    def test_taken_back_post_loses_its_files(self):
        blog_admin.api = Stub([draft()])
        blog_admin.library = lambda: 0
        blog_admin.once(now=SLOT / 1000 - 3600)
        blog_admin.api = Stub([])
        blog_admin.once(now=SLOT / 1000 - 3000)
        self.assertFalse(os.path.exists(os.path.join(blog.POSTS, "hotel-life.md")))
        self.assertFalse(os.path.exists(os.path.join(blog.I18N, "en", "hotel-life.md")))

    def test_orientation_is_read_so_photos_are_turned_upright(self):
        import struct
        ifd = struct.pack("<H", 1) + struct.pack("<HHI4s", 0x112, 3, 1, struct.pack("<H", 6) + b"\x00\x00") + b"\x00" * 4
        exif = b"Exif\x00\x00" + b"II*\x00" + struct.pack("<I", 8) + ifd
        jpeg = b"\xff\xd8\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif + b"\xff\xd9"
        self.assertEqual(blog_admin._orientation(jpeg), 6)
        self.assertEqual(blog_admin._TURN[6], ["-r", "90"])
        self.assertEqual(blog_admin._orientation(JPEG), 1)


if __name__ == "__main__":
    unittest.main()


class MemoCredit(unittest.TestCase):
    def test_cover_credit_comes_back_from_the_memo(self):
        from desk import blog_admin as ba
        front = ba._front({"title": "t", "slug": "s", "id": "x", "memo": "note\nimage_credit: Photo by A, CC BY 4.0", "meta": {"image": "img/a.jpg"}}, 1798000000000)
        self.assertIn("image_credit: Photo by A, CC BY 4.0\n", front)
        self.assertNotIn("image_credit", ba._front({"title": "t", "slug": "s", "id": "x", "memo": "", "meta": {}}, 1798000000000))

