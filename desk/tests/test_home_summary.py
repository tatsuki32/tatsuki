"""python3 -m unittest desk.tests.test_home_summary — made-up data only (this repository is public)."""
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def ms(y, mo, d, h=12):
    return int(datetime(y, mo, d, h).timestamp() * 1000)


class HomeSummaryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"DESK_DATA_DIR": self.tmp.name})
        self.env.start()
        import home_summary
        self.h = home_summary
        self.put("body/targets.json", {"total_min": {"target": 450}, "energy_kcal": {"target": 1800}})
        self.put("body/records.json", {
            "s": {"kind": "sleep", "date": "2026-12-18", "status": "confirmed", "at": 1, "values": {"total_min": 420, "bedtime": "22:00", "wake_time": "05:00"}},
            "m": {"kind": "meal_photo", "date": "2026-12-18", "status": "confirmed", "at": 1, "label": "Breakfast: Rice", "values": {"energy_kcal": 500, "protein_g": 20}},
            "x": {"kind": "meal_photo", "date": "2026-12-17", "status": "confirmed", "at": 1, "label": "Old", "values": {"energy_kcal": 900}},
        })
        self.put("studylog.json", [{"id": "s1", "status": "done", "start": ms(2026, 12, 18, 9), "workMs": 25 * 60000}])

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def put(self, name, value):
        p = os.path.join(self.tmp.name, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            json.dump(value, f)

    def test_numbers_from_the_desk_files(self):
        with mock.patch.object(self.h, "money", lambda today: {"yesterday": 12.5, "month": 300.0}):
            s = self.h.summary(date(2026, 12, 18))
        self.assertEqual(s["sleep"]["min"], 420)
        self.assertEqual(s["sleepGoal"], 450)
        self.assertEqual(s["meals"]["count"], 1)
        self.assertEqual(s["meals"]["kcal"], 500)
        self.assertEqual(s["meals"]["target"], 1800)
        self.assertEqual(s["focus"]["study"], 25)
        self.assertEqual(s["money"]["month"], 300.0)

    def test_money_missing_or_broken_does_not_break_home(self):
        self.assertIsNone(self.h.summary(date(2026, 12, 18))["money"])  # no Wise files: no money tile numbers
        def boom(today):
            raise ValueError("bad file")
        with mock.patch.object(self.h, "money", boom):
            s = self.h.summary(date(2026, 12, 18))
        self.assertIsNone(s["money"])
        self.assertEqual(s["moneyError"], "ValueError")

    def test_yen_rate(self):
        self.assertEqual(self.h.usd_jpy(), 150)
        self.put("blog/site.json", {"usd_jpy": 155})
        self.assertEqual(self.h.usd_jpy(), 155)


if __name__ == "__main__":
    unittest.main()
