"""python3 -m unittest desk.tests.test_team   (made-up names only, a throwaway folder, no network)"""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import team  # noqa: E402


def ts(*a):
    return dt.datetime(*a).timestamp()


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        for p in (mock.patch.object(team, "DIR", t.name + "/team"), mock.patch.object(team.champon, "BASE", t.name + "/champon")):
            p.start()
            self.addCleanup(p.stop)


class Roster(Base):
    def test_a_hundred_roles_that_can_all_be_read(self):
        rows = team.champon.roster()
        self.assertEqual(len(rows), 100)
        self.assertEqual(len({x["id"] for x in rows}), 100)
        for x in rows:
            self.assertTrue(all(x.values()), x["id"])
            text = team.champon.role(x["id"])
            self.assertIn("Do not send", text)
            self.assertNotIn("See agents/", text)

    def test_used_and_retired(self):
        team.champon.used(["pricing", "pricing", "reviewer"], now=100)
        team.champon.used(["pricing"], now=200)
        self.assertEqual(team.handle("PUT", ["roles", "pricing"], {"retired": True})[0], 200)
        r = {x["id"]: x for x in team.view()["roles"]}
        self.assertEqual((r["pricing"]["n"], r["pricing"]["last"], r["pricing"]["retired"]), (2, 200, True))
        self.assertEqual(r["reviewer"]["n"], 1)
        with self.assertRaises(team.champon.Stop):
            team.champon.used(["nobody"])
        self.assertEqual(team.handle("PUT", ["roles", "nobody"], {"retired": True})[0], 404)
        self.assertEqual(team.handle("PUT", ["briefs", "../x"], {"seen": True})[0], 400)


class Briefs(Base):
    def test_put_twice_keeps_one_and_seen(self):
        a = team.put_brief("lead", {"title": "T", "body": "B", "day": "2099-01-01"})
        team.handle("PUT", ["briefs", a["id"]], {"seen": True})
        team.put_brief("lead", {"title": "T", "body": "B2", "day": "2099-01-01"})
        rows = team.briefs()
        self.assertEqual([(x["body"], x["seen"]) for x in rows], [("B2", True)])
        for bad in ({}, {"title": "x"}, []):
            with self.assertRaises(ValueError):
                team.put_brief("lead", bad)
        with self.assertRaises(ValueError):
            team.put_brief("../x", {"title": "x", "body": "y"})


class Meetings(unittest.TestCase):
    now = ts(2026, 12, 21, 8)

    def due(self, title, past, client="", hours=5, **more):
        e = dict({"id": "new_1", "title": title, "start": dt.datetime.fromtimestamp(self.now + hours * 3600).astimezone().isoformat()}, **more)
        m = [{"id": "m1", "at": self.now - 86400, "client": client, "event": {"uid": "old", "title": past}}]
        return bool(team.due_meetings([e], m, {"clients": [{"id": "c", "name": "山川商店"}]}, self.now))

    def test_same_people_written_differently(self):
        self.assertTrue(self.due("山川商店様", "山川商店さん 打ち合わせ"))
        self.assertTrue(self.due("ACME Weekly Meeting with Bo", "Acme meeting with Al"))
        self.assertTrue(self.due("山川商店 定例", "別の題", client="c"))
        self.assertTrue(self.due("x", "y", id="old_99"))

    def test_not_a_match(self):
        self.assertFalse(self.due("Weekly meeting", "Meeting with Tatsuki"))
        self.assertFalse(self.due("田中さん", "山川さん"))
        self.assertFalse(self.due("Acme", "Acme", hours=40))
        self.assertFalse(self.due("Acme", "Acme", hours=-1))
        self.assertFalse(self.due("Acme", "Acme", allDay=True))
        self.assertFalse(self.due("[Task] Acme form", "Acme"))


class Watchman(unittest.TestCase):
    def test_last_due(self):
        now = ts(2026, 12, 21, 8)  # a Monday
        for cron, want in (("30 4,15 * * *", (2026, 12, 21, 4, 30)), ("0 15 * * 5", (2026, 12, 18, 15)), ("0 8 28 * *", (2026, 11, 28, 8)),
                           ("0 9 * * 1-5", (2026, 12, 18, 9)), ("7 */3 * * *", (2026, 12, 21, 6, 7)), ("0 6 * * 7", (2026, 12, 20, 6))):
            self.assertEqual(team.last_due(cron, now), ts(*want), cron)
        for bad in ("", "x * * * *", "* * *", None):
            self.assertIsNone(team.last_due(bad, now))

    def test_tasks(self):
        now = ts(2026, 12, 21, 12)
        j = {"id": "a", "cron": "0 7 * * *", "enabled": True}
        iso = lambda *a: dt.datetime(*a).astimezone().isoformat()
        self.assertEqual(team.check_tasks([dict(j, lastRun=iso(2026, 12, 21, 7, 11))], now), [])
        self.assertEqual(len(team.check_tasks([dict(j, lastRun=iso(2026, 12, 20, 7))], now)), 1)
        self.assertEqual(len(team.check_tasks([j], now)), 1)
        self.assertEqual(team.check_tasks([j], now, lambda t: now), [])          # made after its last due time
        self.assertEqual(team.check_tasks([dict(j, enabled=False)], now), [])
        self.assertEqual(team.check_tasks([dict(j, lastRun=iso(2026, 12, 20, 7))], ts(2026, 12, 21, 9)), [])  # only 2 hours late

    def test_launchd(self):
        text = "PID\tStatus\tLabel\n10\t0\tok\n-\t0\tdone\n-\t1\tbroke\n-\t-9\tkilled\n-\t0\tserver\n"
        got = team.check_launchd(text, [("ok", True), ("done", False), ("broke", False), ("killed", False), ("server", True), ("gone", False)])
        self.assertEqual([x["name"] for x in got], ["broke", "server", "gone"])
        self.assertEqual(team.check_launchd("", [("ok", True)]), [])


class Tell(Base):
    def test_once_and_only_in_the_day(self):
        shown = []
        show = lambda n, sound: shown.append(n) or True
        out = {"problems": [{"key": "a", "name": "A"}], "told": {}}
        team.tell(out, show, ts(2026, 12, 21, 6))
        self.assertEqual(shown, [])
        team.tell(out, show, ts(2026, 12, 21, 9))
        team.tell(out, show, ts(2026, 12, 21, 10))
        self.assertEqual(len(shown), 1)


if __name__ == "__main__":
    unittest.main()
