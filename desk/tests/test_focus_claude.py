"""The Claude pass in FocusBlock: python3 -m unittest desk.tests.test_focus_claude"""
import importlib.util
import json
import os
import tempfile
import time
import unittest
from unittest import mock

PATH = os.path.join(os.path.dirname(__file__), "..", "..", "focusblock", "daemon.py")
spec = importlib.util.spec_from_file_location("focus_daemon", PATH)
fb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fb)

LOCKED = {"id": "x", "name": "all day", "days": list(range(7)), "start": "00:00", "end": "00:00", "apps": True,
          "web": True, "enabled": True, "locked": True, "appList": ["WhatsApp", "Telegram"],
          "siteList": ["whatsapp.com", "telegram.org", "youtube.com"], "sitePatterns": ["porn"]}


class ClaudePass(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in (mock.patch.object(fb, "DATA_DIR", self.tmp.name), mock.patch.object(fb, "notify"),
                  mock.patch.object(fb, "log"), mock.patch.object(fb, "record_attempt")):
            p.start()
            self.addCleanup(p.stop)
        fb.load_config()
        fb.CFG.update(password={"salt": "00", "hash": "x"}, schedules=[dict(LOCKED)])
        self.policy()

    def policy(self):
        st = fb.active_state()
        fb.POLICY.update({"active": True, "global": False, "mode": "block", "list": [], "extra": st["webExtra"],
                          "patterns": st["webPatterns"], "ration": None, "claude": fb.claude_pass()})

    def post(self, path, body):
        h = fb.Handler.__new__(fb.Handler)
        h.path = path
        res = h.route(body)
        self.policy()
        return res

    def killed(self):
        apps = [(11, 501, "/Applications/WhatsApp.app", "WhatsApp"), (12, 501, "/Applications/Telegram.app", "Telegram")]
        c = fb.claude_pass()
        fb._kill_seen.clear()
        with mock.patch.object(fb, "running_apps", return_value=apps), mock.patch.object(fb.os, "kill") as k:
            fb.enforce_apps("block", fb.active_state()["appsExtra"], c["apps"] if c else ())
        return [x.args[0] for x in k.call_args_list]

    def test_opens_only_what_was_asked(self):
        self.assertTrue(fb.host_blocked("web.whatsapp.com"))
        self.assertEqual(self.killed(), [11, 12])
        code, _ = self.post("/api/claude", {"what": ["whatsapp"], "minutes": 5, "why": "send a reply"})
        self.assertEqual(code, 200)
        self.assertFalse(fb.host_blocked("web.whatsapp.com"))
        for h in ("web.telegram.org", "youtube.com", "porn.example", "notwhatsapp.com.youtube.com"):
            self.assertTrue(fb.host_blocked(h), h)
        self.assertEqual(self.killed(), [12])

    def test_instagram_and_line_open_through_the_schedule_and_the_ration(self):
        fb.CFG["schedules"] = [dict(LOCKED, siteList=["instagram.com", "x.com", "youtube.com"], appList=["LINE"])]
        self.policy()
        rest = {"hours": ["00:00", "00:00"], "use": 300, "rest": 600, "hosts": ["instagram.com", "x.com"], "except": []}
        with mock.patch.dict(fb.RATION, {"start": time.time() - 400}):  # in the break of the SNS timer
            fb.POLICY["ration"] = rest
            self.assertTrue(fb.host_blocked("www.instagram.com"))
            self.assertEqual(self.post("/api/claude", {"what": ["instagram", "line"], "minutes": 5, "why": "x"})[0], 200)
            fb.POLICY["ration"] = rest
            self.assertFalse(fb.host_blocked("www.instagram.com"))
            for h in ("x.com", "youtube.com", "porn.example"):
                self.assertTrue(fb.host_blocked(h), h)
        self.assertEqual(fb.claude_pass()["apps"], ["LINE"])

    def test_closes_by_itself_and_by_hand(self):
        self.post("/api/claude", {"what": ["whatsapp"], "minutes": 5, "why": "x"})
        with mock.patch.object(fb.time, "time", return_value=time.time() + 301):
            self.assertTrue(fb.host_blocked("web.whatsapp.com"))
            self.assertIsNone(fb.claude_pass())
        self.post("/api/claudeend", {})
        self.assertTrue(fb.host_blocked("web.whatsapp.com"))
        self.assertEqual(self.killed(), [11, 12])

    def test_refuses(self):
        for body in ({"what": ["youtube"], "why": "x"}, {"what": [], "why": "x"}, {"what": ["whatsapp"]},
                     {"what": ["whatsapp"], "why": "x", "minutes": 11}, {"what": ["whatsapp"], "why": "x", "minutes": -1},
                     {"what": ["whatsapp"], "why": "x", "minutes": "nan"}):
            self.assertEqual(self.post("/api/claude", body)[0], 400, body)
        self.assertIsNone(fb.claude_pass())

    def test_a_running_pass_cannot_be_stretched(self):
        ask = {"what": ["whatsapp"], "minutes": 10, "why": "x"}
        t = time.time()
        self.post("/api/claude", ask)
        with mock.patch.object(fb.time, "time", return_value=t + 300):
            self.assertEqual(self.post("/api/claude", ask)[0], 429)
            self.assertEqual(self.post("/api/claude", dict(ask, minutes=4))[0], 200)

    def test_day_limit_survives_closing_and_restart(self):
        ask = {"what": ["whatsapp"], "minutes": 10, "why": "x"}
        t = time.mktime((2026, 12, 28, 9, 0, 0, 0, 0, -1))
        for i in range(6):
            with mock.patch.object(fb.time, "time", return_value=t + i * 700):
                self.assertEqual(self.post("/api/claude", ask)[0], 200)
        fb.load_config()
        with mock.patch.object(fb.time, "time", return_value=t + 4300):
            self.post("/api/claudeend", {})
            self.assertEqual(self.post("/api/claude", ask)[0], 429)
        with mock.patch.object(fb.time, "time", return_value=t + 86400):
            self.assertEqual(self.post("/api/claude", ask)[0], 200)

    def test_closing_early_gives_the_time_back(self):
        t = time.mktime((2026, 12, 28, 9, 0, 0, 0, 0, -1))
        with mock.patch.object(fb.time, "time", return_value=t):
            self.post("/api/claude", {"what": ["whatsapp"], "minutes": 10, "why": "x"})
        with mock.patch.object(fb.time, "time", return_value=t + 60):
            self.post("/api/claudeend", {})
            self.assertEqual(fb.claude_used(t + 60), 60)

    def test_bad_reason_or_failed_save_opens_nothing(self):
        self.assertEqual(self.post("/api/claude", {"what": ["whatsapp"], "why": "\ud800\n"})[0], 400)
        with mock.patch.object(fb, "save_config", side_effect=OSError), self.assertRaises(OSError):
            self.post("/api/claude", {"what": ["whatsapp"], "why": "x"})
        self.assertIsNone(fb.claude_pass())

    def test_open_until_a_time_without_a_password(self):
        t = time.mktime((2026, 12, 31, 17, 0, 0, 0, 0, -1))
        def at(sec):
            return mock.patch.object(fb.time, "time", return_value=t + sec)
        def policy():
            fb.POLICY["openUntil"] = fb.openings()
        self.addCleanup(fb.POLICY.pop, "openUntil", None)
        ask = {"what": ["whatsapp", "youtube"], "until": "2027-01-01 23:59", "why": "he asked"}
        with at(0):
            self.assertEqual(self.post("/api/claudeuntil", ask)[0], 200)
            fb.load_config()  # a restart keeps it
            policy()
            self.assertFalse(fb.host_blocked("web.whatsapp.com"))
            self.assertFalse(fb.host_blocked("www.youtube.com"))
            self.assertEqual(fb.apps_open_until(fb.openings()), ["WhatsApp"])
            for h in ("web.telegram.org", "porn.example"):
                self.assertTrue(fb.host_blocked(h), h)
        with at(31 * 3600):
            self.assertTrue(fb.host_blocked("www.youtube.com"))
        with at(0):
            self.post("/api/claudeuntil", {"what": ["youtube"]})
            policy()
            self.assertTrue(fb.host_blocked("www.youtube.com"))
            self.assertFalse(fb.host_blocked("web.whatsapp.com"))
            for bad in (dict(ask, what=["porn"]), dict(ask, what=[]), dict(ask, why=""), dict(ask, until="2026-12-31 16:00"),
                        dict(ask, until="2027-02-01 10:00")):
                self.assertEqual(self.post("/api/claudeuntil", bad)[0], 400, bad)

    def test_everything_blocked_for_messages_is_open_in_the_current_rules(self):
        """No name in the message schedules may be forgotten when Claude opens everything."""
        with open(os.path.join(os.path.dirname(PATH), "rules.json")) as f:
            rules = json.load(f)
        hosts = [h for v in fb.GRANT_SERVICES.values() for h in v["hosts"]]
        apps = [a for v in fb.GRANT_SERVICES.values() for a in v["apps"]]
        for s in rules["schedules"]:
            if s["name"].startswith(("Messages", "Night")):
                self.assertEqual([h for h in s["siteList"] if not fb._match(h, hosts)], [])
                self.assertEqual([a for a in s["appList"] if a not in apps and a != "Brave Browser"], [])
        self.assertEqual([h for h in rules["ration"]["hosts"] if not fb._match(h, hosts)], [])

    def test_another_website_cannot_call_it(self):
        def ok(**headers):
            h = fb.Handler.__new__(fb.Handler)
            h.headers = {k.replace("_", "-"): v for k, v in headers.items()}
            return h._own_page()
        js = "application/json"
        self.assertTrue(ok(Content_Type=js))
        self.assertTrue(ok(Content_Type=js + "; charset=utf-8", Origin="http://127.0.0.1:%d" % fb.UI_PORT))
        for bad in ({"Content_Type": "text/plain; application/json"}, {}, {"Content_Type": js, "Origin": "https://evil.example"},
                    {"Content_Type": js, "Origin": "null"}, {"Content_Type": js, "Sec_Fetch_Site": "cross-site"}):
            self.assertFalse(ok(**bad), bad)

    def test_locked_schedule_is_untouched(self):
        self.post("/api/claude", {"what": ["whatsapp"], "minutes": 5, "why": "x"})
        self.assertEqual(fb.CFG["schedules"], [LOCKED])


class OpenUntil(unittest.TestCase):
    def setUp(self):
        fb.POLICY.update({"active": True, "global": False, "mode": "block", "list": [], "patterns": ["manga"],
                          "extra": ["youtube.com"], "ration": None, "claude": None,
                          "openUntil": [{"hosts": ["youtube.com"], "until": "2026-12-30 21:30"}, {"hosts": ["mangadex.org"]}]})
        self.addCleanup(fb.POLICY.pop, "openUntil", None)

    def at(self, clock):
        return mock.patch.object(fb.time, "time", return_value=time.mktime(time.strptime(clock, "%Y-%m-%d %H:%M")))

    def test_apps_open_and_close_by_themselves(self):
        rules = [{"apps": ["Yandex"], "until": "2026-12-30 21:30"}, {"apps": ["LINE"]}]
        with self.at("2026-12-30 21:29"):
            self.assertEqual(fb.apps_open_until(rules), ["Yandex"])
        with self.at("2026-12-30 21:30"):
            self.assertEqual(fb.apps_open_until(rules), [])

    def test_opens_only_its_hosts_and_ends_by_itself(self):
        with self.at("2026-12-30 21:29"):
            self.assertFalse(fb.host_blocked("www.youtube.com", record=False))
            self.assertTrue(fb.host_blocked("mangadex.org", record=False))
        for later in ("2026-12-30 21:30", "2026-12-31 10:00"):
            with self.at(later):
                self.assertTrue(fb.host_blocked("www.youtube.com", record=False))


if __name__ == "__main__":
    unittest.main()
