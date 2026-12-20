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

    def test_links_to_posts_not_yet_published_stay_text(self):
        blog.LIVE = {"live-post"}
        try:
            out = blog._inline("[later](/blog/later-post/) [en](/blog/en/later-post/) [live](/blog/live-post/) [tag](/blog/tags/x/)", {})
        finally:
            blog.LIVE = None
        self.assertIn('href="/blog/tags/x/"', out)
        self.assertNotIn('href="/blog/later-post/"', out)
        self.assertNotIn('href="/blog/en/later-post/"', out)
        self.assertIn('href="/blog/live-post/"', out)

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
    def test_book_pages_split_by_day_about_four(self):
        a = {"photos": [{"date": "2026-01-01"}] * 11 + [{"date": "2026-01-02"}] * 2}
        self.assertEqual([len(p) for p in blog._book_pages(a)], [4, 4, 3, 2])
        self.assertEqual([len(p) for p in blog._book_pages({"photos": [{"date": "d"}] * 5})], [5])
        self.assertEqual([len(p) for p in blog._book_pages({"photos": [{"date": "d"}] * 6})], [3, 3])

    def test_gallery_place_from_folder_or_date(self):
        from desk import blog_gallery as G
        self.assertEqual(G.folder_place("2025-11 マレーシア・ペナン島/DSC001.JPG"), "マレーシア・ペナン島")
        self.assertEqual(G.folder_place("inbox/100MEDIA/DSC001.JPG"), "")
        self.assertEqual(G.date_place("2025-11-10", [{"from": "2025-11-08", "to": "2025-11-12", "place": "ペナン"}]), "ペナン")
        self.assertEqual(G.date_place("2025-11-13", [{"from": "2025-11-08", "to": "2025-11-12", "place": "ペナン"}]), "")

    def test_gallery_words(self):
        from desk import blog_gallery as G
        self.assertEqual(G.stamp("2025-11-03"), "'25 11 3")
        self.assertEqual(G.day_ja("2025-11-10", "14:32"), "2025年11月10日（月） 14:32")
        self.assertEqual(G.flag("マレーシア"), "\U0001F1F2\U0001F1FE")
        self.assertEqual(G.flag("どこか"), "")

    def test_month_books(self):
        from desk import blog_gallery as G
        ps = [{"rel": f"a/{i}.jpg", "id": f"x{i}", "date": d, "time": "", "place": pl, "country": pl.split("・")[0], "cap": "", "title": "",
               "memo": "", "big": "", "small": ""} for i, (d, pl) in enumerate([("2025-11-02", "マレーシア・ペナン島"), ("2025-11-20", "タイ"), ("2025-12-01", "タイ")])]
        books = G.month_books(ps)
        self.assertEqual([b["id"] for b in books], ["2025-12", "2025-11"])
        self.assertEqual(books[1]["title"], "2025年11月")
        self.assertEqual(len(books[1]["photos"]), 2)


class PhotoPicker(unittest.TestCase):
    def test_pick_and_memo(self):
        import json, os, tempfile
        from desk import blog_gallery as G
        with tempfile.TemporaryDirectory() as d:
            old = G.META
            G.META = os.path.join(d, "photos.json")
            try:
                with open(G.META, "w") as f:
                    json.dump({"a/1.jpg": {"pick": ""}}, f)
                pid = G.photo_id("a/1.jpg")
                self.assertEqual(G.desk_put(pid, {"pick": "yes", "memo": "  朝の  港 "})[0], 200)
                m = json.load(open(G.META))["a/1.jpg"]
                self.assertEqual((m["pick"], m["memo"], m["pickBy"]), ("yes", "朝の 港", "me"))
                self.assertEqual(G.desk_put(pid, {"memo": "あ" * (G.MEMO_MAX + 1)})[0], 400)
                self.assertEqual(G.desk_put(pid, {"pick": "maybe"})[0], 400)
            finally:
                G.META = old

    def test_photo_names_only_from_scan(self):
        from desk import blog_gallery as G
        self.assertIsNone(G.desk_photo("../photos.json"))
        self.assertIsNone(G.desk_photo("abc.jpg"))

    def test_remind_plan(self):
        from datetime import datetime
        from desk import blog_gallery as G
        mon = datetime(2026, 12, 21, 9, 0)  # Monday
        wed = datetime(2026, 12, 23, 9, 0)  # rest day
        self.assertEqual(G.remind_plan(40, False, None, 0, mon), ("add", "Pick blog photos: 40 waiting"))
        self.assertEqual(G.remind_plan(40, False, None, 0, wed), (None, None))
        self.assertEqual(G.remind_plan(40, False, None, 0, mon.replace(hour=20)), (None, None))
        self.assertEqual(G.remind_plan(40, False, None, mon.timestamp() - 86400, mon), (None, None))  # asked yesterday
        self.assertEqual(G.remind_plan(40, False, None, mon.timestamp() - 4 * 86400, mon)[0], "add")
        self.assertEqual(G.remind_plan(0, True, None, 0, mon), ("add", "Publish the photos you picked"))
        t = {"title": "Pick blog photos: 40 waiting"}
        self.assertEqual(G.remind_plan(12, False, t, 0, wed), ("retitle", "Pick blog photos: 12 waiting"))
        self.assertEqual(G.remind_plan(0, False, t, 0, wed), ("close", None))
        self.assertEqual(G.remind_plan(0, False, None, 0, mon), (None, None))

    def test_theme_covers_and_highlights(self):
        import blog_gallery as G
        ps = [{"id": f"p{i}", "date": f"2026-11-{i+1:02d}", "time": "10:00", "memo": "", "themes": th}
              for i, th in enumerate([["sea", "sky"], ["sea"], ["street"], ["night", "street"], ["food"]])]
        cov = G.theme_covers(ps)
        self.assertEqual(cov[0][:2], ("sea", 2))
        self.assertEqual(len({c[2]["id"] for c in cov}), len(cov))  # no two tiles share a cover
        hl = G.highlights(ps, 3)
        self.assertEqual(len(hl), 3)
        self.assertEqual(hl, sorted(hl, key=lambda p: p["date"]))
        self.assertIn("2026年12月", G.month_nav("2026-11", ["2026-11", "2026-12"]))

    def test_city_search_related(self):
        from desk import blog_gallery as G
        self.assertEqual(G.city_of("ベトナム・ムイネー行きのバス", "ベトナム"), "ムイネー")
        self.assertEqual(G.city_of("ベトナム・ダラット", "ベトナム"), "ダラット")
        self.assertEqual(G.norm("ニャチャン ＡＢ"), "にゃちゃん ab")
        a = {"id": "a", "themes": ["sea", "sky"], "city": "X", "date": "2026-12-01", "time": "10:00"}
        b = {"id": "b", "themes": ["sea", "sky"], "city": "Y", "date": "2026-11-01", "time": "10:00"}
        c = {"id": "c", "themes": ["food"], "city": "Y", "date": "2026-11-01", "time": "11:00"}
        r = G.related([a, b, c])
        self.assertEqual(r["a"], ["b"])
        self.assertEqual(r["c"], [])  # same town and month alone (2 + 1) is not close enough
