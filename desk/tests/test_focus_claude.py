"""The Claude pass in FocusBlock: python3 -m unittest desk.tests.test_focus_claude"""
import importlib.util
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

    def test_locked_schedule_is_untouched(self):
        self.post("/api/claude", {"what": ["whatsapp"], "minutes": 5, "why": "x"})
        self.assertEqual(fb.CFG["schedules"], [LOCKED])


if __name__ == "__main__":
    unittest.main()
