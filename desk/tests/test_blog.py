"""Tany Blog (desk/blog.py): note -> Markdown, Markdown -> HTML, tags and photo metadata. Made-up text only."""
import unittest

from desk import blog


class NoteToMarkdown(unittest.TestCase):
    def test_headings_lists_links_pictures(self):
        html = ('<h2 id="a">見出し</h2><p>一行目<br>二行目</p><ul><li><p><a href="https://example.com/x">鍵</a> 1</p></li><li><p>靴 2</p></li></ul>'
                '<figure><img src="https://assets.example/1.jpg"><figcaption>荷物の写真</figcaption></figure>'
                '<figure data-src="https://drive.google.com/file/d/abc/view" embedded-service="googleDriveFile"> カードの文 </figure><hr>')
        md, imgs = blog.note_to_md(html)
        self.assertIn("## 見出し", md)
        self.assertIn("一行目\n二行目", md)
        self.assertIn("- [鍵](https://example.com/x) 1\n- 靴 2", md)
        self.assertIn("![荷物の写真](img/1.jpg)", md)
        self.assertIn("[資料を開く（Google ドライブ）](https://drive.google.com/file/d/abc/view)", md)
        self.assertNotIn("カードの文", md)
        self.assertEqual(imgs, ["https://assets.example/1.jpg"])


class Render(unittest.TestCase):
    def test_footnotes_toc_and_hashtag_lines(self):
        md = "## 一\n\n本文[^1]。\n\n## 二\n\n## 三\n\n#旅 #お金\n\n[^1]: 資料 | https://example.org/a | 2026.12.06 に確認"
        body, toc, notes, _ = blog.render(md)
        self.assertEqual([t for _, t in toc], ["一", "二", "三"])
        self.assertIn('<sup><a href="#s1">[1]</a></sup>', body)
        self.assertNotIn("#旅", body)
        self.assertIn("1", notes)

    def test_unsafe_links_are_dropped(self):
        body, *_ = blog.render("[押して](javascript:alert(1)) <b>x</b>")
        self.assertNotIn("javascript:", body)
        self.assertIn("&lt;b&gt;", body)

    def test_tags_from_words_and_hashtags(self):
        p = {"title": "ワーホリの話", "body": "お金 お金 お金。#農場"}
        tags = blog.auto_tags(p)
        self.assertIn("ワーホリ", tags)
        self.assertIn("お金", tags)
        self.assertIn("農場", tags)


class StripMeta(unittest.TestCase):
    def test_jpeg_exif_is_removed(self):
        exif = b"\xff\xe1\x00\x08Exif\x00\x00"
        jfif = b"\xff\xe0\x00\x04ab"
        data = b"\xff\xd8" + jfif + exif + b"\xff\xda\x00\x02picture"
        out = blog.strip_meta(data)
        self.assertNotIn(b"Exif", out)
        self.assertIn(jfif, out)
        self.assertTrue(out.endswith(b"picture"))


if __name__ == "__main__":
    unittest.main()


class DraftPreview(unittest.TestCase):
    def test_drafts_only_build_into_a_preview_site(self):
        import os
        import subprocess
        import sys
        env = dict(os.environ, BLOG_DRAFTS="1")
        env.pop("DESK_TANY_SITE", None)
        r = subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "..", "blog.py"), "build"],
                           env=env, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("preview", r.stderr + r.stdout)
