"""Screen Nudge: the rules the Mac app reads (desk/screen_nudge.py). Run: python3 -m unittest desk.tests.test_screen_nudge"""
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


class ScreenNudge(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["GLANCE_DIR"] = self.tmp
        os.environ["NUDGE_DIR"] = os.path.join(self.tmp, "nudge")
        import importlib
        import screen_nudge
        self.m = importlib.reload(screen_nudge)

    def test_builtin_sites_and_glance_list(self):
        apps = {"site:rawkuma.net": {"c": "not", "by": "claude"}, "site:docs.google.com": {"c": "work", "by": "claude"},
                "app:com.valvesoftware.steam.helper": {"c": "not"}}
        sites, appl, work = self.m.lists(apps)
        self.assertIn("youtube.com", sites)
        self.assertIn("rawkuma.net", sites)
        self.assertNotIn("docs.google.com", sites)
        self.assertIn("com.valvesoftware.steam.helper", appl)
        self.assertEqual(work, [])

    def test_his_own_work_choice_wins(self):
        sites, _, work = self.m.lists({"site:instagram.com": {"c": "work", "by": "me"}})
        self.assertNotIn("instagram.com", sites)
        self.assertIn("instagram.com", work)
        sites, _, work = self.m.lists({"site:instagram.com": {"c": "work", "by": "claude"}})
        self.assertIn("instagram.com", sites)  # Claude's guess does not take a built-in site off

    def test_settings_are_checked(self):
        s = self.m.clean_settings({"steps": [10, 5, 15], "days": [0, 9], "from": -1, "escapeMin": 30, "on": "yes"})
        self.assertEqual(s["steps"], [5, 10, 15])
        self.assertEqual(s["days"], [0, 1, 3, 4])
        self.assertEqual(s["from"], 240)
        self.assertEqual(s["escapeMin"], 30)
        self.assertTrue(s["on"])
        self.assertEqual(self.m.clean_settings({"steps": [3, 6, 9]})["steps"], [3, 6, 9])

    def test_rules_file_and_demo(self):
        with open(os.path.join(self.tmp, "apps.json"), "w") as f:
            json.dump({"site:x.com": {"c": "not"}}, f)
        r = self.m.write_rules()
        self.assertIn("x.com", r["notSites"])
        self.assertEqual(r["days"], [0, 1, 3, 4])
        now = time.time()
        self.m.demo(now)
        self.assertEqual(json.load(open(self.m.path("rules.json")))["demoUntil"], int(now) + 15)

    def test_view_counts_today(self):
        now = time.time()
        os.makedirs(self.m.DIR, exist_ok=True)
        with open(self.m.path("events.jsonl"), "w") as f:
            f.write(json.dumps({"start": int(now) - 900, "end": int(now) - 100, "key": "site:youtube.com", "peak": 2, "secs": 720}) + "\n")
            f.write("not json\n")
        v = self.m.view(now)
        self.assertEqual(v["today"]["runs"], 1)
        self.assertEqual(v["today"]["grayS"], 420)
        self.assertEqual(v["today"]["top"][0][0], "youtube.com")
        self.assertFalse(v["running"])


if __name__ == "__main__":
    unittest.main()
