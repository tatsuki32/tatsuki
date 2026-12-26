"""30 minutes before an event: only events that can't move, unless event30Fixed is off."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import notify  # noqa: E402

NOW = 1_800_000_000


def ev(i, title, **kw):
    from datetime import datetime, timezone
    st = datetime.fromtimestamp(NOW + 20 * 60, timezone.utc).isoformat()
    return {"id": f"e{i}", "title": title, "start": st, "mine": True, **kw}


DATA = {"events": [ev(1, "Morning walk"), ev(2, "Edit the reel"), ev(3, "Team call", meet="https://example.test/x"),
                   ev(4, "Bus to the airport", location="Station"), ev(5, "Lunch with a client", mine=False)],
        "tasks": [], "bookings": [], "mail": [], "whatsapp": {}, "line": {}}


class Event30(unittest.TestCase):
    def alerts(self, fixed):
        s = {**notify.DEFAULTS, "event30Fixed": fixed}
        try:
            out = notify.instant(NOW, DATA, s)
        except KeyError:
            out = notify.instant(NOW, {**DATA, "replies": []}, s)
        return sorted(x["id"].split(":")[1] for x in out if x["kind"] == "event30")

    def test_fixed_only(self):
        self.assertEqual(self.alerts(True), ["e3", "e4", "e5"])

    def test_all_when_off(self):
        self.assertEqual(self.alerts(False), ["e1", "e2", "e3", "e4", "e5"])

    def test_setting_kept(self):
        self.assertFalse(notify.clean_settings({"event30Fixed": False})["event30Fixed"])
        self.assertTrue(notify.clean_settings({})["event30Fixed"])


if __name__ == "__main__":
    unittest.main()
