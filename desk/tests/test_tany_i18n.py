"""tany.im in other languages (desk/tany_i18n.py). Made-up pages in a temporary folder only."""
import json
import os
import tempfile
import unittest

from desk import tany_i18n as t

TOP = """<!doctype html>
<html lang="ja">
<head><title>テスト会社</title><meta name="description" content="小さく作る会社。">
<link rel="canonical" href="https://tany.im/"></head>
<body>
<header class="band"><div class="inner top"><nav aria-label="ページ内の項目"><a href="#work">事業</a><a href="founder/">代表</a><a href="blog/">ブログ</a></nav></div></header>
<main><p class="thesis"><em>小さく</em>始める。</p><p>Tany uses Python.</p>
<!-- blog:list -->
      <ul class="news"><li>古い</li></ul>
<!-- /blog:list -->
<a href="https://tatsuki.tany.im/?lang=ja">仕事</a></main>
<script>var a='コピーしました', b='ok';</script>
<script type="application/ld+json">{"name":"三橋龍起"}</script>
</body></html>
"""
FOUNDER = TOP.replace("<title>テスト会社</title>", "<title>代表</title>").replace('href="founder/"', 'href="./"').replace('href="blog/"', 'href="../blog/"')


class I18n(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.pub = os.path.join(self.dir, "public")
        os.makedirs(os.path.join(self.pub, "founder"))
        for rel, src in (("index.html", TOP), ("founder/index.html", FOUNDER)):
            open(os.path.join(self.pub, rel), "w", encoding="utf-8").write(src)
        open(os.path.join(self.pub, "sitemap.xml"), "w").write('<?xml version="1.0"?>\n<urlset>\n</urlset>\n')
        self.words = os.path.join(self.dir, "i18n")
        os.makedirs(self.words)
        self.old = (t.PUBLIC, t.WORDS, dict(t._BLOG))
        t.PUBLIC, t.WORDS = self.pub, self.words
        t._BLOG.clear()
        t._BLOG.update({"ja": [("/blog/a/", "2026-12-01", "日本語の記事")], "en": [("/blog/en/a/", "2026-12-01", "A post")]})
        en = {s: "EN:" + s for s in t.all_strings()}
        en.update({"小さく": "Start small", "始める。": ", then grow.", "ブログ": "Blog"})
        json.dump(en, open(os.path.join(self.words, "en.json"), "w"), ensure_ascii=False)
        json.dump({"事業": "عمل"}, open(os.path.join(self.words, "ar.json"), "w"), ensure_ascii=False)

    def tearDown(self):
        t.PUBLIC, t.WORDS = self.old[0], self.old[1]
        t._BLOG.clear()
        t._BLOG.update(self.old[2])

    def read(self, rel):
        return open(os.path.join(self.pub, rel), encoding="utf-8").read()

    def test_strings_skip_blog_list_and_json_ld(self):
        s = t.all_strings()
        self.assertIn("コピーしました", s)
        self.assertIn("小さく作る会社。", s)
        self.assertNotIn("古い", s)
        self.assertNotIn("三橋龍起", s)

    def test_build_english(self):
        report = t.build(quiet=True)
        en = self.read("en/index.html")
        self.assertIn('<html lang="en">', en)
        self.assertIn("<em>Start small</em>, then grow.", en)
        self.assertIn('content="EN:小さく作る会社。"', en)
        self.assertIn("var a='EN:コピーしました'", en)
        self.assertIn('href="/en/founder/"', en)       # relative link -> same language
        self.assertIn('href="/blog/en/"', en)          # the blog in English
        self.assertIn('href="https://tatsuki.tany.im/"', en)
        self.assertIn('href="https://tany.im/en/"', en)  # canonical
        self.assertIn("A post", en)
        self.assertNotIn("古い", en)
        self.assertIn('"三橋龍起"', en)                # JSON-LD untouched
        self.assertNotIn("en", report)
        f = self.read("en/founder/index.html")
        self.assertIn('href="/en/founder/"', f)
        self.assertIn('href="https://tany.im/en/founder/"', f)

    def test_rtl_and_missing(self):
        report = t.build(quiet=True)
        ar = self.read("ar/index.html")
        self.assertIn('<html lang="ar" dir="rtl">', ar)
        self.assertIn(">عمل<", ar)
        self.assertIn("ar", report)  # the rest stays Japanese and is reported

    def test_switcher_and_hreflang_once(self):
        t.build(quiet=True)
        t.build(quiet=True)
        ja = self.read("index.html")
        self.assertEqual(ja.count("<!-- langs -->"), 1)
        self.assertEqual(ja.count("<!-- hreflang -->"), 1)
        self.assertIn('hreflang="en" href="https://tany.im/en/"', ja)
        self.assertIn('<a href="/ar/" lang="ar" hreflang="ar">العربية</a>', ja)
        self.assertNotIn("/vi/", ja)  # no word list, no link
        sm = self.read("sitemap.xml")
        self.assertEqual(sm.count("https://tany.im/en/</loc>"), 1)
        self.assertIn("https://tany.im/ar/founder/", sm)


if __name__ == "__main__":
    unittest.main()
