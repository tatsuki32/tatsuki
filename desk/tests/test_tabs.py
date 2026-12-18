import importlib
import os
import tempfile
import unittest


class TabsTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        os.environ["DESK_TABS_DIR"] = self.dir
        import desk.tabs as tabs
        self.tabs = importlib.reload(tabs)

    def test_fifty_tabs(self):
        many = [{"id": "t%d" % i, "hash": "#tasks"} for i in range(60)]
        s = self.tabs.clean({"tabs": many})
        self.assertEqual(len(s["tabs"]), 50)

    def test_pinned_and_seen_kept_pinned_first(self):
        now = 1797600000000
        s = self.tabs.clean({"tabs": [{"id": "ta", "hash": "#home", "seen": now},
                                      {"id": "tb", "hash": "#tasks", "pinned": True, "seen": "x"}],
                             "active": "tb"})
        self.assertEqual([t["id"] for t in s["tabs"]], ["tb", "ta"])
        self.assertTrue(s["tabs"][0]["pinned"])
        self.assertNotIn("seen", s["tabs"][0])
        self.assertEqual(s["tabs"][1]["seen"], now)

    def test_closed_and_auto(self):
        now = 1797600000000
        closed = [{"hash": "#notes", "at": now}] * 25 + [{"hash": "bad", "at": now}]
        s = self.tabs.clean({"tabs": [{"id": "ta", "hash": "#home"}], "closed": closed, "auto": 120})
        self.assertEqual(len(s["closed"]), 20)
        self.assertEqual(s["auto"], 120)
        self.assertEqual(self.tabs.clean({"auto": 7})["auto"], 60)
        self.assertEqual(self.tabs.clean({"auto": 0})["auto"], 0)
        self.assertEqual(self.tabs.clean({"auto": True})["auto"], 60)

    def test_write_read_roundtrip(self):
        r = self.tabs.write({"tabs": [{"id": "ta", "hash": "#home", "pinned": True}], "active": "ta", "auto": 30})
        self.assertTrue(r["ok"])
        self.assertEqual(self.tabs.read()["auto"], 30)
        self.assertTrue(self.tabs.read()["tabs"][0]["pinned"])


if __name__ == "__main__":
    unittest.main()
