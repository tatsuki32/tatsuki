"""python3 -m unittest desk.tests.test_wise_bookings — flights and stays from booking mail, matched to Wise payments.
A temporary data folder; nothing real is read or written."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import wise_bookings  # noqa: E402
import wise_sync  # noqa: E402


def pay(i, value, cur, date, usd, cat="未分類"):
    return {"id": i, "value": value, "currency": cur, "date": date, "usd": usd, "flow": "out", "category": cat}


BOOKINGS = {"items": [
    {"id": "f1", "kind": "flight", "title": "Lisbon to Oslo", "date": "2031-03-17", "route": ["lis", "OSL"], "flights": ["XQ820"],
     "price": {"value": 120.5, "currency": "EUR"}, "booked": "2031-03-14", "pay": "card", "via": "Sample Travel", "confirmation": "XYZ", "body": "mail text"},
    {"id": "s1", "kind": "stay", "title": "Harbor Hostel", "place": "Sample City", "date": "2031-03-10", "end": "2031-03-13",
     "price": {"value": 600000, "currency": "VND"}, "booked": "2031-03-10", "pay": "property"},
    {"id": "s2", "kind": "stay", "title": "Garden Apartment", "date": "2031-03-16", "end": "2031-03-17", "price": {"value": 500000, "currency": "VND"}, "pay": "property"},
    {"id": "s3", "kind": "stay", "title": "Beach Guesthouse", "date": "2031-03-29", "end": "2031-04-02", "price": {"value": 400000, "currency": "VND"}, "pay": "property"},
    {"id": "bad", "kind": "stay", "date": "2031-03-20", "end": "2031-03-19"},
]}


class BookingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = mock.patch.object(wise_sync, "DATA", self.tmp.name)
        self.dir.start()
        self.out = wise_bookings.put(BOOKINGS)

    def tearDown(self):
        self.dir.stop()
        self.tmp.cleanup()

    def test_only_short_fields_are_kept(self):
        self.assertEqual(self.out, {"saved": 4, "dropped": 1, "total": 4})
        f = wise_bookings.saved()["items"]["f1"]
        self.assertNotIn("confirmation", f)
        self.assertNotIn("body", f)
        self.assertEqual(f["route"], ["LIS", "OSL"])
        self.assertEqual(wise_bookings.saved()["items"]["s3"]["nights"], 4)

    def test_payments_get_their_trip_and_the_wrong_ones_do_not(self):
        items = [pay("p1", 120.5, "EUR", "2031-03-14", 130.1), pay("p2", 515000, "VND", "2031-03-16", 20.05, "宿泊"),
                 pay("dentist", 590000, "VND", "2031-03-11", 23.0, "医療"),  # near a hostel's price, but the owner said medical
                 pay("p4", 610000, "VND", "2031-03-20", 24, "未分類")]        # near a hostel's price, but after that stay
        matched = wise_bookings.match(items)
        self.assertEqual(matched, {"f1": "p1", "s2": "p2"})
        self.assertEqual(items[0]["trip"], "LIS → OSL · XQ820 · Mar 17")
        self.assertEqual(items[1]["trip"], "Garden Apartment · 1 night · Mar 16–Mar 17")
        self.assertNotIn("trip", items[2])
        self.assertNotIn("trip", items[3])

    def test_nights_in_the_month_and_how_they_were_paid(self):
        items = [pay("p2", 515000, "VND", "2031-03-16", 20.05, "宿泊")]
        s = wise_bookings.stays(items, "2031-03", {"VND": 1 / 25700})
        rows = {r["id"]: r for r in s["rows"]}
        self.assertEqual(rows["s2"]["paid"], "card")
        self.assertEqual(rows["s2"]["usd"], 20.05)              # what the card was charged, not the booking price
        self.assertEqual(rows["s1"]["paid"], "cash")
        self.assertEqual(rows["s3"]["nights"], 3)               # Mar 29, 30 and 31; Apr 1 belongs to April
        self.assertEqual(s["nights"], 7)
        self.assertEqual(s["cash"], round(rows["s1"]["usd"] + rows["s3"]["usd"], 2))
        self.assertEqual(wise_bookings.stays(items, "2031-04", {"VND": 1 / 25700})["nights"], 1)


if __name__ == "__main__":
    unittest.main()
