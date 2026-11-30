"""python3 -m unittest desk.tests.test_daily_mail — made-up data only (this repository is public)."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def ms(y, mo, d, h=12):
    return int(datetime(y, mo, d, h).timestamp() * 1000)


class DailyMailTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"DESK_DATA_DIR": self.tmp.name})
        self.env.start()
        import daily_mail
        self.m = daily_mail
        self.money = mock.patch.object(daily_mail, "money_day", lambda d: {"usd": 12.5, "count": 3, "top": [{"name": "食事", "usd": 10.0}]})
        self.fresh = mock.patch.object(daily_mail, "wise_fresh", lambda today: True)
        self.money.start()
        self.fresh.start()
        self.put("body/targets.json", {"total_min": {"target": 480, "dir": "above"}, "steps": {"target": 10000, "dir": "above"}, "energy_kcal": {"target": 1800, "dir": "below"}})
        self.put("tasks.json", [
            {"id": "a", "title": "Write the report", "status": "done", "doneAt": ms(2026, 11, 29)},
            {"id": "b", "title": "Email reply: about the visit", "source": "mail", "status": "done", "doneAt": ms(2026, 11, 29)},
            {"id": "c", "title": "Other day", "status": "done", "doneAt": ms(2026, 11, 28)},
            {"id": "d", "title": "Claude's", "status": "done", "by": "claude", "doneAt": ms(2026, 11, 29)},
        ])
        self.put("screentime/days.json", {"2026-11-29": {"mac": {"apps": {"com.example.a": 3600, "com.example.b": 600}}}})
        self.put("screentime/names.json", {"com.example.a": "Alpha"})
        self.put("studylog.json", [{"id": "s1", "status": "done", "start": ms(2026, 11, 29, 9), "workMs": 50 * 60000}])
        self.put("timelog.json", [{"id": "t1", "start": ms(2026, 11, 29, 10), "end": ms(2026, 11, 29, 11), "pausedMs": 0},
                                  {"id": "sf-s1", "start": ms(2026, 11, 29, 9), "end": ms(2026, 11, 29, 10)}])

    def tearDown(self):
        self.money.stop()
        self.fresh.stop()
        self.env.stop()
        self.tmp.cleanup()

    def put(self, name, value):
        p = os.path.join(self.tmp.name, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            json.dump(value, f)

    def records(self, sleep=True, steps=True, meal=True):
        r = {}
        if sleep:
            r["s"] = {"kind": "sleep", "date": "2026-11-30", "status": "confirmed", "at": 1, "values": {"total_min": 450, "bedtime": "22:00", "wake_time": "05:30"}}
        if steps:
            r["p"] = {"kind": "steps", "date": "2026-11-29", "status": "confirmed", "at": 1, "values": {"steps": 8200}}
        if meal:
            r["m"] = {"kind": "meal_photo", "date": "2026-11-29", "status": "confirmed", "at": 1, "label": "Lunch: Noodle soup", "values": {"energy_kcal": 600, "protein_g": 30}}
        self.put("body/records.json", r)

    def test_full_day_words(self):
        self.records()
        subject, text, page = self.m.compose(self.m.gather("2026-11-29"))
        self.assertEqual(subject, "昨日の記録 11/29（日）")
        self.assertIn("7時間30分（目標 8時間00分まで あと30分）　22:00 就寝 → 05:30 起床", text)
        self.assertIn("8,200歩（目標 10,000歩）", text)
        self.assertIn("・昼：Noodle soup — 600 kcal", text)
        self.assertIn("合計 600 kcal（目標 1,800 kcal以下）", text)
        self.assertIn("支出 $12.50（3件）", text)
        self.assertIn("終わったタスク 2件（うち返信 1件）", text)
        self.assertIn("・Write the report", text)
        self.assertNotIn("Claude's", text)
        self.assertNotIn("Other day", text)
        self.assertIn("1時間10分　Alpha 1時間00分 / b 10分", text)
        self.assertIn("Study Focus 50分 · タスクの計測 1時間00分", text)
        self.assertIn("<p", page)

    def test_waits_until_answers_then_noon(self):
        self.records(sleep=False)
        d, why = self.m.due(datetime(2026, 11, 30, 7, 0))
        self.assertEqual((d, why), ("2026-11-29", None))
        self.assertEqual(self.m.missing(self.m.gather(d)), ["sleep"])
        self.assertEqual(self.m.due(datetime(2026, 11, 30, 12, 5))[1], "noon")
        self.assertIn("未入力", self.m.compose(self.m.gather(d))[1])
        self.records()
        self.assertEqual(self.m.due(datetime(2026, 11, 30, 7, 0))[1], "ready")

    def test_not_at_night_not_twice_not_when_off(self):
        self.records()
        self.assertIsNone(self.m.due(datetime(2026, 11, 30, 4, 30))[1])
        self.assertIsNone(self.m.due(datetime(2026, 11, 30, 17, 30))[1])
        self.m.send("2026-11-29", "ready")
        self.assertEqual(self.m.status()["lastDay"], "2026-11-29")
        self.assertIsNone(self.m.due(datetime(2026, 11, 30, 7, 0))[1])
        self.m.put_settings({"on": False})
        self.assertIsNone(self.m.due(datetime(2026, 12, 1, 7, 0))[1])

    def test_waits_for_wise(self):
        self.records()
        with mock.patch.object(self.m, "wise_fresh", lambda today: False):
            self.assertIsNone(self.m.due(datetime(2026, 11, 30, 6, 0))[1])
            self.assertEqual(self.m.due(datetime(2026, 11, 30, 12, 0))[1], "noon")

    def test_a_test_desk_never_touches_gmail(self):
        with self.assertRaises(self.m.MailError):
            self.m._gmail("GET", "/profile")


if __name__ == "__main__":
    unittest.main()
