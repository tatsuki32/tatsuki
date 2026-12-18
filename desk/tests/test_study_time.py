import datetime as dt
import importlib
import json
import os
import tempfile
import unittest


class StudyTimeTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        os.environ["SCREENTIME_DIR"] = self.dir
        import desk.screentime_sync as st
        importlib.reload(st)
        import desk.study_time as sut
        self.st = importlib.reload(sut)
        self.st.st = st
        os.makedirs(os.path.join(self.dir, "tabs"))
        days = {"2026-12-18": {"mac": {"apps": {"net.ankiweb.dtop": 1200, "com.google.Chrome": 3600},
                                         "sites": {"www.nativecamp.net": 900, "youtube.com": 600}, "hours": [0] * 24},
                                 "other": {"apps": {"net.ankiweb.dtop": 999}, "sites": {}, "hours": [0] * 24}}}
        with open(os.path.join(self.dir, "days.json"), "w") as f:
            json.dump(days, f)
        with open(os.path.join(self.dir, "names.json"), "w") as f:
            json.dump({"net.ankiweb.dtop": "Anki"}, f)
        with open(os.path.join(self.dir, "tabs", "2026-12-18.log"), "w") as f:
            f.write("10:00 Chrome nativecamp.net\n10:01 Chrome sub.nativecamp.net\n10:02 Chrome youtube.com\n")

    def test_day_adds_study_sites_and_apps_mac_only(self):
        d = self.st.day("2026-12-18")
        self.assertEqual(d["sec"], 1200 + 900 + 120)
        self.assertEqual({r["name"] for r in d["items"]}, {"Anki", "nativecamp.net"})

    def test_site_match_is_whole_domain(self):
        self.assertEqual(self.st.site_hit("app.nativecamp.net", ["nativecamp.net"]), "nativecamp.net")
        self.assertIsNone(self.st.site_hit("notnativecamp.net", ["nativecamp.net"]))

    def test_settings_clean_and_save(self):
        s = self.st.save({"sites": ["https://www.Example.com/path", "example.com", "<x>"], "apps": ["Anki"]})
        self.assertEqual(s, {"sites": ["example.com"], "apps": ["anki"]})
        self.assertEqual(self.st.settings(), s)
        self.assertEqual(self.st.day("2026-12-18")["sec"], 1200)

    def test_view(self):
        v = self.st.view(today=dt.date(2026, 12, 18))
        self.assertEqual(len(v["week"]), 7)
        self.assertEqual(v["today"]["sec"], 2220)
        self.assertEqual(v["yesterday"]["sec"], 0)


if __name__ == "__main__":
    unittest.main()
