"""A call room made for a calendar event puts its link into the Google event, like Meet (a fake Google API, made-up data)."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("SECRETARY_DIR", tempfile.mkdtemp())
sys.path.insert(0, HERE)
import secretary  # noqa: E402

ROOM = {"id": "r" + "b" * 16, "ref": "event:abc-event-uid_1798426800", "start": 1798426800000}


class RoomLink(unittest.TestCase):
    def setUp(self):
        secretary.DIR = tempfile.mkdtemp()
        secretary.relay_config = lambda: "https://secretary.example"
        self.calls = []

    def api(self, items):
        def go(m, u, b=None):
            self.calls.append((m, u, b))
            return {"items": items} if m == "GET" else {}
        return go

    def test_writes_once_and_keeps_the_description(self):
        api = self.api([{"id": "g1", "start": {"dateTime": "2026-12-28T10:00:00+07:00"}, "description": "Agenda\nJoin the video call: old", "location": "Cafe"}])
        r = secretary.gcal_link(ROOM, api=api)
        self.assertTrue(r["ok"])
        body = self.calls[1][2]
        self.assertEqual(body["description"], "Agenda\n\nJoin the video call: https://secretary.example/j/" + ROOM["id"])
        self.assertNotIn("location", body)  # a real place stays
        self.assertIn("sendUpdates=none", self.calls[1][1])
        secretary.gcal_link(ROOM, api=api)
        self.assertEqual(len(self.calls), 2)

    def test_not_an_event_or_not_found(self):
        self.assertIsNone(secretary.gcal_link({"id": ROOM["id"], "ref": "task:x"}, api=self.api([])))
        r = secretary.gcal_link(ROOM, api=self.api([]))
        self.assertFalse(r["ok"])


if __name__ == "__main__":
    unittest.main()
