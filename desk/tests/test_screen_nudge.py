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

    def test_fast_gray_and_critters(self):
        d = self.m.clean_settings({})
        self.assertEqual((d["graySecs"], d["critters"], d["critterSecs"], d["flockMax"], d["meow"]), (15, True, 10, 150, True))
        self.assertEqual(self.m.clean_settings({"flockMax": 999})["flockMax"], 150)
        s = self.m.clean_settings({"graySecs": 0, "critterSecs": 30, "critters": False, "escalate": False})
        self.assertEqual((s["graySecs"], s["critters"], s["critterSecs"], s["escalate"]), (0, False, 30, False))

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
        self.assertEqual(v["today"]["grayS"], 705)  # gray from 15 s on (graySecs), not 5 min
        self.assertEqual(v["today"]["top"][0][0], "youtube.com")
        self.assertFalse(v["running"])

    def _reads(self, recs):
        d = self.m.today()
        os.makedirs(self.m.path("reads"), exist_ok=True)
        with open(self.m.path("reads", f"{d}.json"), "w") as f:
            json.dump({f"{h}\t{t}": {"s": h, "t": t, "secs": secs} for h, t, secs in recs}, f)

    def test_title_check(self):
        self._reads([("news.example.jp", "Star's secret wedding", 400), ("docs.example.com", "Visa form guide", 300),
                     ("youtube.com", "Funny cats", 900), ("blog.example.com", "Short glance", 10)])
        cands = self.m.candidates()
        self.assertEqual([c[1] for c in cands], ["news.example.jp", "docs.example.com"])  # YouTube is Not work already, 10 s is too short
        seen = {}

        def fake(items, tasks):
            seen["tasks"] = tasks
            return {items[0][0]: {"v": "waste", "g": "celebrity news", "why": "gossip"},
                    items[1][0]: {"v": "work", "g": "visa forms", "why": "study abroad"}}
        self.assertEqual(self.m.judge(ask=fake, tasks=["Apply for visa"]), 2)
        self.assertEqual(seen["tasks"], ["Apply for visa"])
        self.assertEqual(self.m.candidates(), [])
        r = json.load(open(self.m.path("rules.json")))
        self.assertEqual(r["wasteTitles"], {"news.example.jp\tStar's secret wedding": "celebrity news"})
        sm = self.m.read_summary(self.m.today())
        self.assertEqual(sm["waste"][0]["genre"], "celebrity news")
        self.assertEqual(sm["totals"]["work"], 300)
        lines = self.m.mail_lines(self.m.today())
        self.assertIn("6分", lines[0])
        # he says it was work: it stops counting, and Claude does not overwrite it
        code, _ = self.m.put_title({"key": "news.example.jp\tStar's secret wedding", "v": "work"})
        self.assertEqual(code, 200)
        self.assertEqual(json.load(open(self.m.path("rules.json")))["wasteTitles"], {})
        self.assertEqual(self.m.put_title({"key": "no tab", "v": "work"})[0], 400)

    def test_title_check_off_and_limit(self):
        self._reads([("news.example.jp", "Gossip", 400)])
        self.m.put_settings({"checkTitles": False})
        self.assertEqual(self.m.judge(ask=lambda i, t: self.fail("no call when off")), 0)
        self.m.put_settings({"checkTitles": True})
        self.m.write_json(self.m.path("judge.json"), {"day": self.m.today(), "calls": self.m.PER_DAY})
        self.assertEqual(self.m.judge(ask=lambda i, t: self.fail("no call past the limit")), 0)

    def test_private_sites_and_redaction(self):
        self._reads([("mail.google.com", "Inbox (3)", 900), ("mybank.example.com", "Balance", 900), ("192.168.1.1", "Router", 900),
                     ("news.example.jp", "Gossip", 400)])
        self.assertEqual([c[1] for c in self.m.candidates()], ["news.example.jp"])
        self.assertEqual(self.m.redact("Mail a@b.co about +84 123 456 789 token abcdefghijklmnopqrstuvwxyz12"),
                         "Mail [email] about [number] token [code]")
        self.assertEqual(self.m.redact("トークンabcdefghijklmnopqrstuvwxyz12です"), "トークン[code]です")  # next to Japanese
        self.assertFalse(self.m.title_allowed("outlook.com"))
        self.assertFalse(self.m.title_allowed("app.slack.com"))
        r = json.load(open(self.m.path("rules.json"))) if os.path.exists(self.m.path("rules.json")) else self.m.write_rules()
        self.assertIn("gmail.com", self.m.write_rules()["neverTitles"])


if __name__ == "__main__":
    unittest.main()
