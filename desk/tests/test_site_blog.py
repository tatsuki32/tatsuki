import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import site_sync  # noqa: E402


class BlogPostViews(unittest.TestCase):
    def setUp(self):
        self._titles = site_sync.blog_titles
        site_sync.blog_titles = lambda: {"trip-a": "Trip A", "trip-b": "Trip B"}

    def tearDown(self):
        site_sync.blog_titles = self._titles

    def test_counts_each_post_across_languages_and_skips_other_pages(self):
        pv = [{"p": "/blog/trip-a/", "s": "x"}, {"p": "/blog/ru/trip-a/", "s": "y"},
              {"p": "/blog/trip-a/", "s": "x"}, {"p": "/blog/ru/", "s": "x"},
              {"p": "/blog/posts/", "s": "x"}, {"p": "/blog/", "s": "x"}, {"p": "/", "s": "x"}]
        rows = site_sync.blog_posts(pv)
        a = rows[0]
        self.assertEqual((a["slug"], a["n"], a["people"]), ("trip-a", 3, 2))
        self.assertEqual(a["langs"], {"ja": 2, "ru": 1})
        self.assertEqual([r["slug"] for r in rows], ["trip-a", "trip-b"])
        self.assertEqual(rows[1]["n"], 0)


if __name__ == "__main__":
    unittest.main()
