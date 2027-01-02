"""The Calendar's move (desk/calendar_move.py): made-up site, no network, no Cloudflare."""
import hashlib
import os
import sys
import tempfile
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
        m._home = lambda method, body=None: {"compare": self.compare} if method == "GET" else self.ran.append(("home", body["op"])) or {"ok": True, "imp": {"google": {"ok": 1}, "zen": {"ok": 1}}}
        m.STAGE = "beside"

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
