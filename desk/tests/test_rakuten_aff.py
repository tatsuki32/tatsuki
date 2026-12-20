"""Rakuten Affiliate on the Money screen. Made-up orders only (this repository is public)."""
import datetime as dt
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import rakuten_aff as ra  # noqa: E402


def sample(status="未確定"):
    return {"months": {"2030-05": {
        "days": [{"date": "2030-05-03", "clicks": 9, "sales": 1, "price": "2,000", "reward": 400},
                 {"date": "2030-05-04", "clicks": 1, "sales": 0, "price": 0, "reward": 0}],
        "orders": [{"at": "2030-05-03 21:10", "item": "Test card case", "shop": "Test shop",
                    "genre": "Bags", "price": "2,000", "reward": "400", "status": status, "link": "item"}],
        "by": {"via": {"楽天ROOM": 100}, "device": {"phone": 100}}}},
        "paid": [{"month": "2030-02", "amount": 30, "date": "2030-04-10"}]}


class RakutenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["RAKUTEN_DIR"] = self.tmp.name

    def tearDown(self):
        os.environ.pop("RAKUTEN_DIR", None)
        self.tmp.cleanup()

    def test_put_and_view(self):
        r = ra.put(sample())
        self.assertEqual(r["added"], 1)
        v = ra.view("2030-05")
        self.assertEqual(v["now"]["clicks"], 10)
        self.assertEqual(v["now"]["sales"], 1)
        self.assertEqual(v["now"]["pending"], 400)
        self.assertEqual(v["now"]["confirmed"], 0)
        self.assertEqual(v["now"]["cvr"], 10.0)
        self.assertEqual(v["orders"][0]["status"], "pending")
        self.assertEqual(v["by"]["via"], {"楽天ROOM": 100})
        self.assertEqual(v["paidTotal"], 30)

    def test_same_order_twice_is_one(self):
        ra.put(sample())
        r = ra.put(sample())
        self.assertEqual(r["added"], 0)
        self.assertEqual(r["orders"], 1)

    def test_confirmed_later(self):
        ra.put(sample())
        r = ra.put(sample("確定"))
        self.assertEqual(r["changed"], 1)
        v = ra.view("2030-05")
        self.assertEqual(v["now"]["confirmed"], 400)
        self.assertEqual(v["now"]["pending"], 0)

    def test_void_not_counted(self):
        ra.put(sample("破棄"))
        v = ra.view("2030-05")
        self.assertEqual(v["now"]["sales"], 0)
        self.assertEqual(v["now"]["void"], 1)

    def test_fail_keeps_numbers(self):
        ra.put(sample())
        ra.fail("signed out")
        v = ra.view("2030-05")
        self.assertEqual(v["error"], "signed out")
        self.assertEqual(v["now"]["clicks"], 10)
        ra.put(sample())
        self.assertEqual(ra.view("2030-05")["error"], "")

    def test_home(self):
        ra.put(sample())
        h = ra.home(dt.date(2030, 5, 6))
        self.assertEqual(h["sales"], 1)
        self.assertTrue(h["pending"])
        self.assertEqual(ra.home(dt.date(2030, 6, 30))["sales"], 0)

    def test_bad_month(self):
        with self.assertRaises(ValueError):
            ra.put({"months": {"May": {}}})


if __name__ == "__main__":
    unittest.main()
