import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import blog_gear  # noqa: E402

LINKS = {"hgc": "aaaa.bbbb.cccc.dddd", "items": {
    "x1": {"brand": "B", "rakuten": "https://item.rakuten.co.jp/shop/1/"},
    "x2": {"brand": "B", "rakuten_search": "B 1"},
    "x3": {"brand": "B", "official": "https://example.com/"},
    "x4": {"generic": True},
}}


class GearTest(unittest.TestCase):
    def test_links(self):
        label, url = blog_gear.buy_link({"id": "x1"}, LINKS)
        self.assertEqual(label, "楽天で見る")
        self.assertTrue(url.startswith("https://hb.afl.rakuten.co.jp/hgc/aaaa.bbbb.cccc.dddd/?pc=https%3A%2F%2Fitem.rakuten.co.jp"))
        tagged = blog_gear.rakuten({"hgc": "aaaa.bbbb.cccc.dddd", "rtlink": "_RTLink1"}, "https://item.rakuten.co.jp/x/y/")
        self.assertEqual(tagged, "https://hb.afl.rakuten.co.jp/hgc/aaaa.bbbb.cccc.dddd/_RTLink1?pc=https%3A%2F%2Fitem.rakuten.co.jp%2Fx%2Fy%2F&link_type=text&ut=" + blog_gear.RAKUTEN_UT)
        self.assertIn("search.rakuten.co.jp", blog_gear.buy_link({"id": "x2"}, LINKS)[1])
        self.assertEqual(blog_gear.buy_link({"id": "x3"}, LINKS)[1], "https://example.com/")
        self.assertEqual(blog_gear.buy_link({"id": "x4"}, LINKS), (None, None))

    def test_chart(self):
        svg = blog_gear.bar_svg([("a", 300, "#000"), ("b", 100, "#111"), ("c", 0, "#222")], "t", blog_gear.grams, "all")
        self.assertIn("75%", svg)
        self.assertNotIn(">c<", svg)
        self.assertNotIn("%", blog_gear.bar_svg([("a", 3, "#000")], "t", str, "x", share=False).split("</text>", 2)[-1])

    def test_units(self):
        self.assertEqual(blog_gear.grams(1290), "1.29kg")
        self.assertEqual(blog_gear.yen(126800), "126,800円")


if __name__ == "__main__":
    unittest.main()
