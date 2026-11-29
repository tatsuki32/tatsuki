"""python3 -m unittest desk.tests.test_wise_sort — the お金 page's new categories, To sort, the cash wallet and the income goal.
Uses a temporary data folder; nothing real is read or written."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import wise_report  # noqa: E402
import wise_sort  # noqa: E402
import wise_sync  # noqa: E402


def pay(i, title, usd, cat, date="2026-11-12", kind="spend", typ="CARD_PAYMENT"):
    return {"id": i, "title": title, "usd": usd, "category": cat, "date": date, "kind": kind, "flow": "out", "type": typ, "amountText": f"{usd} USD"}


class WiseSortTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = mock.patch.object(wise_sync, "DATA", self.tmp.name)
        self.dir.start()

    def tearDown(self):
        self.dir.stop()
        self.tmp.cleanup()

    def test_new_categories_by_name(self):
        cat = lambda t, **kw: wise_report.category_of({"title": t, **kw})
        self.assertEqual(cat("VietJet"), "航空券")
        self.assertEqual(cat("Grab A-A2su238wxx94av"), "交通")
        self.assertEqual(cat("Tap to Ride Japan Kant"), "交通")
        self.assertEqual(cat("Booking.com"), "宿泊")
        self.assertEqual(cat("Garden Apart Hotel"), "宿泊")
        self.assertEqual(cat("Ministop 0001"), "コンビニ")
        self.assertEqual(cat("Highlands 0001"), "外食・カフェ")
        self.assertEqual(cat("X"), "年払い・ツール")
        self.assertEqual(cat("Xero"), "未分類")  # "x" only as the whole name
        self.assertEqual(cat("Spaceship.com Awv5yb"), "年払い・ツール")
        self.assertEqual(cat("Anthropic Claude Subscription"), "サブスク・ツール")
        self.assertEqual(cat("Sample Shop"), "未分類")

    def test_one_payment_can_differ_from_its_shop(self):
        overrides = {"booking.com": "宿泊", "id:p1": "航空券"}
        self.assertEqual(wise_report.category_of({"id": "p1", "title": "Booking.com"}, overrides), "航空券")
        self.assertEqual(wise_report.category_of({"id": "p2", "title": "Booking.com"}, overrides), "宿泊")

    def test_to_sort_asks_unknowns_big_first_then_cafes(self):
        items = [pay("a", "Shop 0001", 0.9, "未分類"), pay("b", "Sample Clinic Co", 300.0, "未分類"), pay("c", "Highlands 0001", 1.2, "外食・カフェ"),
                 pay("d", "Noodle Bar", 2.0, "外食・カフェ"), pay("e", "Some shop", 5, "未分類", kind="self")]
        rows = wise_sort.to_sort(items)
        self.assertEqual([(r["id"], r["why"]) for r in rows], [("b", "category"), ("a", "category"), ("c", "cafe")])
        wise_sort.put_purpose("c", "work")
        self.assertEqual([r["id"] for r in wise_sort.to_sort(items)], ["b", "a"])
        with self.assertRaises(ValueError):
            wise_sort.put_purpose("c", "party")

    def test_wallet_counts_cash_receipts_only(self):
        items = [pay("w1", "Bank | ATM", 200.0, "現金", "2031-03-28", typ="CASH_WITHDRAWAL"), pay("w2", "ATM", 100.5, "現金", "2031-03-17", typ="CASH_WITHDRAWAL"),
                 pay("w0", "ATM", 50, "現金", "2031-02-27", typ="CASH_WITHDRAWAL")]
        wise_sync.write_json("receipts.json", {
            "mb-1": {"date": "2031-03-26", "pay": "cash", "status": "confirmed", "values": {"usd": 17.36}},
            "mb-2": {"date": "2031-03-27", "pay": "card", "status": "confirmed", "values": {"usd": 26.3}},
            "mb-3": {"date": "2031-03-27", "pay": "cash", "status": "discarded", "values": {"usd": 9}}})
        self.assertEqual(wise_sort.wallet(items, "2031-03"), {"month": "2031-03", "withdrawn": 300.5, "recorded": 17.36, "left": 283.14, "count": 1})

    def test_income_needed_adds_budget_saving_and_investing(self):
        self.assertIsNone(wise_sort.income_needed(None, 100)["needed"])
        wise_sort.put_plan({"invest": "150"})
        self.assertEqual(wise_sort.income_needed(600, 100)["needed"], 850)
        wise_sort.put_plan({"invest": ""})
        self.assertEqual(wise_sort.income_needed(600, None)["needed"], 600)
        with self.assertRaises(ValueError):
            wise_sort.put_plan({"invest": "-5"})


if __name__ == "__main__":
    unittest.main()
