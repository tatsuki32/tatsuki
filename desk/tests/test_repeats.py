"""Repeats: every day piles up, week/month show 2 days ahead, 3 days behind gets one Claude idea (made-up items only)."""
import datetime
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class Repeats(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        os.environ["SECRETARY_DIR"] = self.dir
        import importlib
        import repeats
        self.r = importlib.reload(repeats)

    def at(self, y, m, d, h=10):
        return time.mktime((y, m, d, h, 0, 0, 0, 0, -1))

    def test_daily_piles_up(self):
        it = {"id": "walk", "t": "Walk", "every": "day", "start": "2030-01-01", "done": ["2030-01-02"]}
        st = self.r.status(it, datetime.date(2030, 1, 6))
        self.assertEqual(st["behind"], 3)
        self.assertEqual(st["label"], "3 days behind")

    def test_weekly_two_days_ahead_then_late(self):
        it = {"id": "blog", "t": "Blog", "every": "week", "on": [0], "start": "2030-01-01", "lead": 2}  # Mon 2030-01-07
        self.assertIsNone(self.r.status(it, datetime.date(2030, 1, 4)))
        self.assertEqual(self.r.status(it, datetime.date(2030, 1, 5))["label"], "in 2 days")
        self.assertEqual(self.r.status(it, datetime.date(2030, 1, 7))["label"], "today")
        self.assertEqual(self.r.status(it, datetime.date(2030, 1, 9))["label"], "2 days late")

    def test_month_list(self):
        it = {"id": "pay", "t": "Pay", "every": "month", "on": 25, "months": [2], "start": "2030-01-01"}
        self.assertIsNone(self.r.status(it, datetime.date(2030, 1, 24)))
        self.assertEqual(self.r.status(it, datetime.date(2030, 2, 24))["label"], "tomorrow")

    def test_first_monday(self):
        it = {"id": "m", "t": "Mentor", "every": "month", "on": {"nth": 1, "wd": 0}, "start": "2030-01-01"}
        self.assertTrue(self.r.occurs(it, datetime.date(2030, 1, 7)))
        self.assertFalse(self.r.occurs(it, datetime.date(2030, 1, 14)))

    def test_done_and_idea_once(self):
        self.r.save({"items": [{"id": "walk", "t": "Walk", "every": "day", "start": "2030-01-01", "done": []}]})
        asked = []
        n = self.r.improve(self.at(2030, 1, 6), ask=lambda it, b: asked.append(b) or "Do 2 minutes after waking.", say=lambda *a: None)
        self.assertEqual(n, 1)
        self.assertEqual(self.r.improve(self.at(2030, 1, 6), ask=lambda it, b: "again", say=lambda *a: None), 0)
        b = self.r.blocks(self.at(2030, 1, 6))[0]
        self.assertTrue(b["chk"] and b["note"].startswith("Try this:"))
        self.assertTrue(self.r.mark_done(b["ref"]))
        self.assertTrue(self.r.blocks(self.at(2030, 1, 6))[0]["done"])
        self.assertIsNone(self.r.mark_done("rep:../x:2030-01-01"))

    def test_quiet_at_night(self):
        self.r.save({"items": [{"id": "walk", "t": "Walk", "every": "day", "start": "2030-01-01", "done": []}]})
        self.assertEqual(self.r.improve(self.at(2030, 1, 6, 22), ask=lambda *a: "x", say=lambda *a: None), 0)


if __name__ == "__main__":
    unittest.main()
