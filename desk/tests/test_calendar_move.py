"""The Calendar's move (desk/calendar_move.py): made-up site, no network, no Cloudflare."""
import hashlib
import os
import sys
import json
import tempfile
import time
import unittest

ROOT = tempfile.mkdtemp(prefix="calmove-")
os.environ["SECRETARY_DIR"] = os.path.join(ROOT, "secretary")
os.environ["DESK_DATA_DIR"] = ROOT
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import calendar_move as m  # noqa: E402

STAGE0 = m.STAGE
PATCH = b'''diff -ruN -U1 a/main.js b/main.js
--- a/main.js\t1970-01-01 00:00:00.000000000 +0000
+++ b/main.js\t2027-01-02 00:00:00.000000000 +0000
@@ -0,0 +1 @@
+export {};
diff -ruN -U1 a/wrangler.jsonc b/wrangler.jsonc
--- a/wrangler.jsonc\t2027-01-02 00:00:00.000000000 +0000
+++ b/wrangler.jsonc\t2027-01-02 00:00:00.000000000 +0000
@@ -2,2 +2,3 @@
-  "main": "worker.js",
+  "main": "main.js",
+  "services": [ { "binding": "SECRETARY" } ],
   "x": 1
'''


class Move(unittest.TestCase):
    def setUp(self):
        if os.path.exists(m.path()):
            os.remove(m.path())
        m.SITE = tempfile.mkdtemp(dir=ROOT)
        with open(os.path.join(m.SITE, "wrangler.jsonc"), "w") as f:
            f.write('{\n  "main": "worker.js",\n  "x": 1\n}\n')
        self.ran, self.fail = [], None
        m.get_patch = lambda: PATCH
        m.PATCH_SUM = hashlib.sha256(PATCH).hexdigest()

        def wr(args, cwd):
            conf = next((a for a in args if a.endswith(".jsonc")), "wrangler.jsonc")
            two = b"SECRETARY" in m._sh(["cat", conf], cwd) if cwd == m.SITE else False
            self.ran.append(("site" + ("+" if two else "") if cwd == m.SITE else "secretary", args[0]))
            if self.fail == len(self.ran):
                raise m.Failed("no")
        m._wrangler = wr
        self.compare = {"old": 40, "here": 40, "missing": [{"t": "昼", "s": 5}], "extra": [{"t": "Lunch", "s": 5}]}

        def home(method, body=None):
            if method == "GET":
                return {"compare": self.compare}
            self.ran.append(("home", body["op"]))
            if body["op"] == "live":
                self.compare = None  # the cloud has nothing to compare any more
            return {"ok": True, "imp": {"google": {"ok": 1}, "zen": {"ok": 1}}}
        m._home = home
        m.STAGE, m.DATA = "beside", ROOT
        self.old([])

    def old(self, events):
        with open(os.path.join(ROOT, "calendar-range.json"), "w") as f:
            json.dump({"events": events}, f)

    def test_nothing_runs_without_his_yes(self):
        self.assertIn(STAGE0, ("", "beside", "live"))
        m.STAGE = ""
        self.assertFalse(m.due())
        self.assertTrue(m.run())
        self.assertEqual(self.ran, [])

    def test_the_order_and_no_switch_in_the_first_stage(self):
        self.assertTrue(m.run())
        self.assertEqual(self.ran, [("site", "deploy"), ("secretary", "d1"), ("secretary", "deploy"), ("site+", "deploy"), ("home", "import")])
        self.assertTrue(os.path.exists(os.path.join(m.SITE, ".backup", "wrangler.jsonc.before-calendar-home")))
        self.assertFalse(os.path.exists(os.path.join(m.SITE, "wrangler.first.jsonc")))
        self.assertFalse(m.due())
        m.STAGE = "live"
        self.assertTrue(m.run())
        self.assertEqual(self.ran[5:], [("home", "live")])

    def test_a_step_that_fails_stops_the_rest_and_goes_on_from_there(self):
        self.fail = 3
        self.assertFalse(m.run(now=1000))
        self.assertEqual(len(self.ran), 3)
        self.assertFalse(m.due(now=1100))
        self.assertTrue(m.due(now=9000))
        self.fail = None
        self.assertTrue(m.run(now=9000))
        self.assertEqual(self.ran[3:], [("secretary", "d1"), ("secretary", "deploy"), ("site+", "deploy"), ("home", "import")])

    def test_events_missing_from_the_new_calendar_stop_the_switch(self):
        m.STAGE = "live"
        self.compare = {"old": 40, "here": 36, "missing": [{"t": "x", "s": i} for i in range(4)], "extra": []}
        self.assertFalse(m.run())
        self.assertNotIn(("home", "live"), self.ran)
        self.assertEqual(len(m.state()["compare"]["gone"]), 4)
        self.compare = {"old": 40, "here": 40, "missing": [], "extra": []}
        self.assertTrue(m.run())
        self.assertEqual(self.ran[-1], ("home", "live"))

    def test_a_daily_series_from_another_address_is_made_again_after_the_switch(self):
        import calhome
        t0 = int(time.time()) * 1000
        iso = lambda ms: m.datetime.datetime.fromtimestamp(ms / 1000, m.datetime.timezone.utc).isoformat()
        days = [t0 + d * m.DAY for d in range(-31, 360)]
        self.old([{"id": f"u-1_{a}", "title": "Sleep", "start": iso(a), "end": iso(a + 7 * 3600000)} for a in days]
                 + [{"id": f"g-{i}_1", "title": "x", "start": iso(t0 + i), "end": iso(t0 + i + 1)} for i in range(0, 5000, 1000)])
        sleep = [{"t": "Sleep", "s": a} for a in days if -7 * m.DAY <= a - t0 <= 31 * m.DAY]
        self.compare = {"old": 134, "here": 137, "missing": sleep + [{"t": "Flight", "s": 7}], "extra": []}
        sent, act0 = [], calhome.act
        calhome.act = lambda item, relay: (sent.append((item, self.compare)), (True, ""))[1]
        try:
            m.STAGE = "live"
            self.assertTrue(m.run())
        finally:
            calhome.act = act0
        self.assertEqual([e["t"] for e in m.state()["compare"]["gone"]], ["Flight"])
        self.assertEqual(len(sent), 1)
        self.assertIsNone(sent[0][1])  # only after the switch, never to Google
        self.assertEqual((sent[0][0]["t"], sent[0][0]["min"], sent[0][0]["rep"], sent[0][0]["start"]), ("Sleep", 420, "daily", days[2]))

    def test_many_single_events_that_are_missing_still_stop_it(self):
        m.STAGE = "live"
        self.compare = {"old": 134, "here": 137, "missing": [{"t": "Sleep", "s": i} for i in range(39)], "extra": []}
        self.assertFalse(m.run())
        self.assertNotIn(("home", "live"), self.ran)

    def test_another_patch_or_changed_files_are_left_alone(self):
        m.PATCH_SUM = "0"
        self.assertFalse(m.run())
        m.PATCH_SUM = hashlib.sha256(PATCH).hexdigest()
        with open(os.path.join(m.SITE, "wrangler.jsonc"), "w") as f:
            f.write('{\n  "main": "other.js",\n  "x": 1\n}\n')
        self.assertFalse(m.run())
        self.assertEqual(self.ran, [])
        self.assertFalse(os.path.exists(os.path.join(m.SITE, "main.js")))


if __name__ == "__main__":
    unittest.main()
