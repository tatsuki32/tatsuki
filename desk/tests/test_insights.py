"""python3 -m unittest desk.tests.test_insights — made-up data only (this repository is public)."""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def ms(d, h=12):
    return int(dt.datetime.combine(d, dt.time(h)).timestamp() * 1000)


class InsightsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"DESK_DATA_DIR": self.tmp.name, "INSIGHTS_FAKE": "1"})
        self.env.start()
        os.environ.pop("INSIGHTS_DIR", None)
        import insights
        self.m = insights
        self.m._memo.clear()
        self.today = dt.date.today()
        # the sources that read fixed folders of the real Desk are replaced; the rest read DESK_DATA_DIR
        self.money = {}
        fake = {"site": lambda days: {}, "money": lambda days: {d: v for d, v in self.money.items() if d in days},
                "co2": lambda days: {}, "links": lambda days: {}, "claude": lambda days: {}}
        self.sources = mock.patch.object(insights, "FLOW_SOURCES", [(n, k, fake.get(n, f)) for n, k, f in insights.FLOW_SOURCES])
        self.sources.start()
        self.rate = mock.patch.object(insights, "usd_jpy", lambda g: (g["usdJpy"], "set"))
        self.rate.start()

    def tearDown(self):
        self.rate.stop()
        self.sources.stop()
        self.env.stop()
        self.tmp.cleanup()

    def put(self, name, value):
        path = os.path.join(self.tmp.name, *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(value, f)

    def day(self, n):
        return self.today - dt.timedelta(days=n)

    def row(self, v, rid):
        return next(r for r in v["rows"] if r["id"] == rid)

    def test_flows_sum_by_period_and_average_where_it_reads_better(self):
        self.put("posts/posts.json", {"a": {"posted": {"x": ms(self.today), "note": ms(self.day(1))}}, "b": {"posted": {"x": ms(self.day(9))}}})
        self.put("timelog.json", [{"id": "t1", "start": ms(self.today, 9), "end": ms(self.today, 9) + 90 * 60000},
                                  {"id": "sf-1", "start": ms(self.today, 10), "end": ms(self.today, 11)},
                                  {"id": "t2", "start": ms(self.day(2), 9), "end": ms(self.day(2), 9) + 30 * 60000, "deleted": True}])
        self.put("body/records.json", {"s1": {"kind": "steps", "date": self.day(1).isoformat(), "status": "confirmed", "values": {"steps": 8000}, "at": 1},
                                       "s2": {"kind": "steps", "date": self.day(3).isoformat(), "status": "confirmed", "values": {"steps": 12000}, "at": 1}})
        v = self.m.view()
        posts = self.row(v, "posts.n")
        self.assertEqual((posts["today"], posts["d7"], posts["p7"]), (1, 2, 1))
        self.assertEqual(self.row(v, "time.min")["today"], 90)  # Study Focus's own timer and deleted rows are left out
        steps = self.row(v, "steps.n")
        self.assertEqual(steps["kind"], "avg")
        self.assertEqual(steps["d7"], 10000)
        self.assertEqual(len(posts["series"]), 30)

    def test_finished_days_are_kept_and_recent_days_counted_again(self):
        old = self.day(10)
        self.put("posts/posts.json", {"a": {"posted": {"x": ms(old), "y": ms(self.today)}}})
        self.m.view()
        rec = self.m.load_day(old.isoformat())
        self.assertEqual(rec["flow"]["posts.n"], 1)
        self.assertFalse(os.path.exists(self.m._day_path(self.today.isoformat())))  # today is never frozen
        self.put("posts/posts.json", {"a": {"posted": {"y": ms(self.today), "z": ms(self.today, 13)}}})
        self.m._memo.clear()
        v = self.m.view()
        self.assertEqual(self.row(v, "posts.n")["series"][-11], 1)  # the kept day stays
        self.assertEqual(self.row(v, "posts.n")["today"], 2)

    def test_levels_typed_in_and_their_change(self):
        self.assertEqual(self.m.put_manual({"key": "instagram", "value": 3})[0], 400)
        self.assertEqual(self.m.put_manual({"key": "note.followers", "value": "x"})[0], 400)
        self.assertEqual(self.m.put_manual({"key": "note.followers", "value": 100, "day": self.day(8).isoformat()})[0], 200)
        self.assertEqual(self.m.put_manual({"key": "note.followers", "value": 130})[0], 200)
        v = self.m.view()
        r = self.row(v, "note.followers")
        self.assertEqual((r["today"], r["d7"], r["d30"], r["group"]), (130, 30, 30, "audience"))
        self.assertEqual(r["d30From"], self.day(8).isoformat())  # under 30 days of counts: the change since the first one
        self.assertEqual(next(m for m in v["manual"] if m["key"] == "note.followers")["value"], 130)

    def test_record_once_a_day_and_keeps_typed_numbers(self):
        self.m.put_manual({"key": "linkedin.followers", "value": 50})
        with mock.patch.object(self.m, "read_levels", return_value=({"campus.readers": {"v": 4, "label": "Newsletter readers", "link": "campus"}}, {})) as rl:
            self.m.record()
            self.m.record()
            self.assertEqual(rl.call_count, 1)
            self.assertTrue(self.m.record(force=True)["skipped"])  # an hour has not passed
        lv = self.m.load_day(self.today.isoformat())["level"]
        self.assertEqual((lv["campus.readers"]["v"], lv["linkedin.followers"]["v"]), (4, 50))

    def test_plan_against_goals(self):
        self.assertEqual(self.m.put_goals({"weekHours": -1})[0], 400)
        self.assertEqual(self.m.put_goals({"usdJpy": 100, "igSteps": [10000, 1000, "x"]})[0], 200)
        self.money = {self.today.isoformat(): {"money.in": 50.0, "money.out": 0.0}}
        start = ms(self.today, 8)
        self.put("timelog.json", [{"id": "t", "start": start, "end": start + 2 * 3600000}])
        self.put(f"insights/days/{self.today.isoformat()}.json", {"day": self.today.isoformat(), "level": {
            "sns.instagram.1.followers": {"v": 900, "label": "Instagram @a followers"},
            "sns.instagram.2.followers": {"v": 1200, "label": "Instagram @b followers"}}})
        plan = {p["id"]: p for p in self.m.view()["plan"]}
        self.assertEqual(plan["ig"]["value"], 1200)  # the bigger account
        self.assertEqual(plan["ig"]["steps"], [1000, 10000])
        self.assertEqual(plan["income"]["value"], 5000)
        self.assertEqual(plan["hourly"]["value"], 2500)
        self.assertEqual(plan["week"]["value"], 2.0)

    def test_a_broken_source_does_not_blank_the_rest(self):
        bad = [(n, k, (lambda days: 1 / 0) if n == "posts" else f) for n, k, f in self.m.FLOW_SOURCES]
        with mock.patch.object(self.m, "FLOW_SOURCES", bad):
            self.put("timelog.json", [{"id": "t", "start": ms(self.today, 8), "end": ms(self.today, 9)}])
            v = self.m.view()
        self.assertTrue(any("division" in e for e in v["errors"]))
        self.assertEqual(self.row(v, "time.min")["today"], 60)
        self.assertFalse(any(r["id"] == "posts.n" for r in v["rows"]))

    def test_blog_counts_only_posts_on_the_site(self):
        folder = os.path.join(self.tmp.name, "blog", "posts")
        os.makedirs(folder)
        d = self.today.isoformat()
        for name, extra in (("a", ""), ("b", "draft: yes\n"), ("c", "publish_at: 2999-01-01T19:00+09:00\n")):
            with open(os.path.join(folder, name + ".md"), "w", encoding="utf-8") as f:
                f.write(f"---\ntitle: {name}\ndate: {d}\n{extra}---\nbody\n")
        self.assertEqual(self.m._blog_count(), 1)
        self.assertEqual(self.m._posts([d])[d]["posts.n"], 1)


if __name__ == "__main__":
    unittest.main()
