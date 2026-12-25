"""Today recap: counting the day, time worked, and the once-a-day 20:30 notification (made-up data only)."""
import importlib
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)


def ms(s):
    return int(datetime.fromisoformat(s).timestamp() * 1000)


class DayRecapTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["DESK_DATA_DIR"] = self.tmp
        os.environ["DAYRECAP_DIR"] = os.path.join(self.tmp, "dayrecap")
        import day_recap
        self.r = importlib.reload(day_recap)

    def test_counts_by_kind(self):
        tasks = [{"id": "a", "title": "Write the plan", "status": "done", "updatedAt": ms("2026-12-25T10:00:00+07:00")},
                 {"id": "b", "title": "Email reply: about the date", "source": "mail", "status": "done", "updatedAt": ms("2026-12-25T11:00:00+07:00")},
                 {"id": "c", "title": "Sort files", "by": "claude", "status": "done", "updatedAt": ms("2026-12-25T12:00:00+07:00")},
                 {"id": "d", "title": "Yesterday's", "status": "done", "updatedAt": ms("2026-12-24T12:00:00+07:00")},
                 {"id": "e", "title": "Still open", "status": "notyet", "updatedAt": ms("2026-12-25T12:00:00+07:00")}]
        wins = [{"id": "task-a", "kind": "task", "ref": "a", "date": "2026-12-25"},
                {"id": "event-x", "kind": "event", "date": "2026-12-25"},
                {"id": "self-1", "kind": "self", "date": "2026-12-25"},
                {"id": "drop-z", "kind": "dropped", "date": "2026-12-25"},
                {"id": "self-2", "kind": "self", "date": "2026-12-25", "deleted": True}]
        reports = [{"date": "2026-12-25", "done": [{"text": "Fixed a bug"}, {"text": ""}]}]
        n = self.r.done("2026-12-25", wins, tasks, reports)
        self.assertEqual(n, {"tasks": 1, "events": 1, "self": 1, "claude": 2, "replies": 1, "total": 6})

    def test_worked_cuts_to_day_and_counts_overlap_once(self):
        logs = [{"id": "1", "start": ms("2026-12-25T09:00:00+07:00"), "end": ms("2026-12-25T10:00:00+07:00")},
                {"id": "2", "start": ms("2026-12-25T09:30:00+07:00"), "end": ms("2026-12-25T10:30:00+07:00")},
                {"id": "3", "start": ms("2026-12-24T23:30:00+07:00"), "end": ms("2026-12-25T00:30:00+07:00")},
                {"id": "4", "start": ms("2026-12-25T14:00:00+07:00"), "end": ms("2026-12-25T15:00:00+07:00"), "pausedMs": 30 * 60000},
                {"id": "_calendar", "start": 0},
                {"id": "5", "start": ms("2026-12-25T16:00:00+07:00"), "end": ms("2026-12-25T17:00:00+07:00"), "deleted": True}]
        self.assertEqual(self.r.worked_ms("2026-12-25", logs), (90 + 30 + 30) * 60000)
        self.assertEqual(self.r.hm(150 * 60000), "2h 30m")
        self.assertEqual(self.r.hm(5 * 60000), "5 min")

    def test_notification_once_between_2030_and_bed(self):
        shown = []
        self.assertIsNone(self.r.tick(datetime(2026, 12, 25, 20, 29), show=shown.append))
        self.assertIsNotNone(self.r.tick(datetime(2026, 12, 25, 20, 31), show=shown.append))
        self.assertIsNone(self.r.tick(datetime(2026, 12, 25, 20, 40), show=shown.append))
        self.assertIsNone(self.r.tick(datetime(2026, 12, 26, 21, 31), show=shown.append))  # after bed
        self.assertEqual(len(shown), 1)
        self.assertTrue(shown[0]["body"].startswith("Today: 0 done"))

    def test_settings_off_and_time(self):
        self.r.put_settings({"on": False})
        self.assertEqual(self.r.due(datetime(2026, 12, 25, 20, 45))[1], "off")
        self.r.put_settings({"on": True, "at": "19:00"})
        self.assertTrue(self.r.due(datetime(2026, 12, 25, 19, 5))[0])
        self.r.put_settings({"at": "23:00"})  # after bed: refused
        self.r.put_settings({"at": "x; rm"})
        self.assertEqual(self.r.settings()["at"], "19:00")


if __name__ == "__main__":
    unittest.main()
