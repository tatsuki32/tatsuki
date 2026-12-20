"""Rakuten ROOM posts tracker (desk/rakuten_room.py). Made-up posts only."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def fake(pages, fans="フォロワー 1.2K"):
    def fetch(path):
        if path.startswith("page:"):
            return "<div>フォロー 3</div><div>%s</div>" % fans
        after = path.split("after_id=")[1] if "after_id=" in path else ""
        return pages.get(after, pages[""])  # ROOM repeats the last page when the cursor runs out
    return fetch


def post(i, likes, text="短い文"):
    return {"id": str(i), "content": text, "name": "Item %d" % i, "created_at": "2026-12-08 10:00:00",
            "likes": likes, "item": {"price": 1000 + i}}


class RoomTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["RAKUTEN_DIR"] = self.tmp
        import rakuten_room
        self.r = rakuten_room

    def test_read_pages_until_nothing_new(self):
        first = [post(i, i) for i in range(20)]
        last = [post(20 + i, 1) for i in range(5)]
        pages = {"": {"data": first, "meta": {"after_id": "19"}}, "19": {"data": last, "meta": {"after_id": "24"}}}
        res = self.r.read(fetch=fake(pages), today="2026-12-20")
        self.assertEqual(res, {"ok": True, "posts": 25, "followers": 1200})

    def test_week_growth_and_order(self):
        pages = {"": {"data": [post(1, 2), post(2, 5)]}}
        self.r.read(fetch=fake(pages), today="2026-12-13")
        pages = {"": {"data": [post(1, 10), post(2, 6, "x" * 200)]}}
        self.r.read(fetch=fake(pages, "フォロワー 30"), today="2026-12-20")
        v = self.r.view(today="2026-12-20")
        self.assertEqual([p["id"] for p in v["top"]], ["1", "2"])
        self.assertEqual(v["top"][0]["week"], 8)
        self.assertEqual(v["short"], 1)
        self.assertEqual(v["followers"], 30)

    def test_failure_keeps_old_numbers(self):
        self.r.read(fetch=fake({"": {"data": [post(1, 3)]}}), today="2026-12-19")

        def broken(path):
            raise OSError("offline")
        res = self.r.read(fetch=broken, today="2026-12-20")
        self.assertFalse(res["ok"])
        v = self.r.view(today="2026-12-20")
        self.assertEqual(v["posts"], 1)
        self.assertIn("offline", v["error"])


if __name__ == "__main__":
    unittest.main()
