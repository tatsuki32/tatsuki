"""python3 -m unittest desk.tests.test_menubar  (from the repository root)"""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import menubar as mb  # noqa: E402

H7 = timezone(timedelta(hours=7))
ms = lambda *a: int(datetime(*a, tzinfo=H7).timestamp() * 1000)
NOW = ms(2026, 11, 30, 9, 30)


class Tasks(unittest.TestCase):
    def test_due_then_plan_like_today(self):
        items = [
            {"id": "a", "title": "Late", "status": "notyet", "due": ms(2026, 11, 17, 12)},
            {"id": "b", "title": "Soon", "status": "notyet", "due": ms(2026, 11, 30, 11)},
            {"id": "c", "title": "Planned", "status": "notyet", "planDate": "2026-11-30"},
            {"id": "d", "title": "Doing", "status": "doing"},
            {"id": "e", "title": "Later", "status": "notyet", "planDate": "2026-12-05"},
            {"id": "f", "title": "Done", "status": "done", "due": ms(2026, 11, 30, 11)},
            {"id": "g", "title": "Email reply: x", "status": "notyet", "source": "mail", "due": ms(2026, 11, 30, 10)},
            {"id": "h", "title": "By Claude", "status": "notyet", "by": "claude", "planDate": "2026-11-30"},
            {"id": "i", "title": "Gone", "status": "notyet", "deleted": True, "planDate": "2026-11-30"},
            {"id": "j", "title": "Old", "status": "notyet", "clear": {"title": "Clear name"}, "planDate": "2026-11-29"},
        ]
        due, plan = mb.tasks(items, NOW)
        self.assertEqual([t["id"] for t in due], ["a", "b"])
        self.assertEqual(sorted(t["id"] for t in plan), ["c", "d", "j"])
        self.assertEqual(next(t for t in plan if t["id"] == "j")["title"], "Clear name")


class Events(unittest.TestCase):
    def test_today_and_tomorrow_only(self):
        doc = {"events": [
            {"id": "1", "title": "Call", "start": "2026-11-30T13:30:00+07:00", "end": "2026-11-30T14:30:00+07:00"},
            {"id": "2", "title": "Far", "start": "2026-12-09T13:30:00+07:00", "end": "2026-12-09T14:30:00+07:00"},
            {"id": "3", "title": "Trip", "start": "2026-11-29", "end": "2026-12-03", "allDay": True},
            {"id": "4", "title": "Broken", "start": "x", "end": "y"},
        ]}
        ev = mb.events(doc, NOW)
        self.assertEqual([e["id"] for e in ev], ["3", "1"])
        self.assertEqual(ev[1]["start"], ms(2026, 11, 30, 13, 30))


if __name__ == "__main__":
    unittest.main()
