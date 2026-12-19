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


class Genres(unittest.TestCase):
    def test_genres_from_words_and_override(self):
        p = {"title": "キルギスの生活費と家賃", "lead": "物価の話", "keywords": "生活費", "body": "お金。"}
        self.assertEqual(blog.auto_genres(p)[0], "money")
        self.assertEqual(blog.auto_genres(dict(p, genre="言葉, health")), ["language", "health"])
        self.assertEqual(blog.auto_genres({"title": "雑記", "body": "なにも"}), ["mind"])

    def test_cloud_colors_only_the_top_five(self):
        counts = [(f"t{i}", 10 - i) for i in range(8)]
        html = blog.cloud(counts, "tag", label="タグ")
        self.assertEqual(html.count(" plain"), 3)
        for i in range(5):
            self.assertIn(f" c{i}", html)
        self.assertIn('class="t4 c0"', html)

    def test_year_lines_and_writer_on_cards(self):
        blog.set_lang("ja")
        ps = [{"slug": "a", "title": "A", "date": "2026-01-02", "body": "x"}, {"slug": "b", "title": "B", "date": "2025-05-01", "body": "x"}]
        out = blog.year_list(ps)
        self.assertLess(out.index('data-year="2026" id="y2026"'), out.index('href="/blog/a/"'))
        self.assertIn('id="y2025"', out)
        self.assertIn('class="by"', out)

    def test_photo_credit_is_a_safe_link(self):
        html = blog._inline("写真：作者（[リンク](https://commons.wikimedia.org/wiki/File:X.jpg)）/ [CC BY-SA 4.0](javascript:x)", {})
        self.assertIn('href="https://commons.wikimedia.org/wiki/File:X.jpg"', html)
        self.assertNotIn("javascript", html)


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


class Photos(unittest.TestCase):
    def test_book_pages_split_by_day_and_nine(self):
        a = {"photos": [{"date": "2026-01-01"}] * 11 + [{"date": "2026-01-02"}] * 2}
        self.assertEqual([len(p) for p in blog._book_pages(a)], [9, 2, 2])

    def test_screenshots_and_others_photos_stay_out(self):
        import os, struct, tempfile
        root = tempfile.mkdtemp()
        os.makedirs(os.path.join(root, "trip", "img"))

        def png(name, w, h):
            with open(os.path.join(root, "trip", "img", name), "wb") as f:
                f.write(b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", w, h) + b"\0" * 9)
        png("1.png", 400, 300)   # a photo
        png("2.png", 400, 900)   # a phone screenshot
        png("3.png", 400, 300)   # someone else's photo
        old = blog.POSTS
        blog.POSTS = root
        try:
            p = {"slug": "trip", "title": "旅", "date": "2026-01-05", "when": "2024年5月", "place": "ベトナム・フエ", "_genres": [],
                 "body": '![海](img/1.png)\n\n![](img/2.png)\n\n![橋](img/3.png "写真：だれか")\n\n![](https://example.com/x.jpg)'}
            got = blog.blog_photos([p])
        finally:
            blog.POSTS = old
        self.assertEqual([x["src"] for x in got], ["/blog/trip/img/1.png"])
        self.assertEqual((got[0]["year"], got[0]["country"]), ("2024", "ベトナム"))
