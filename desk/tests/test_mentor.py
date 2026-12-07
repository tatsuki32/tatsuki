"""Tests for desk/mentor.py (fictional personas only, throwaway data dir)."""
import datetime as dt
import importlib
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))


class MentorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["DESK_DATA_DIR"] = self.tmp
        import mentor
        self.m = importlib.reload(mentor)
        os.makedirs(os.path.join(self.tmp, "mentor", "personas"))
        for mid, head in (("money", "# お金のメンター：山田 花（やまだ はな）"),
                          ("mind", "# メンター：心のケアのコーチ「川口 光（かわぐち ひかり）」")):
            with open(os.path.join(self.tmp, "mentor", "personas", mid + ".md"), "w", encoding="utf-8") as f:
                f.write(head + "\n本文\n")
        with open(os.path.join(self.tmp, "mentor", "schedule.json"), "w") as f:
            json.dump({"mentors": {"money": {"rule": "1MO", "start": "11:30", "min": 50}}}, f)

    def tearDown(self):
        os.environ.pop("DESK_DATA_DIR", None)

    def test_names(self):
        self.assertEqual(self.m.name_of("money"), "山田 花（やまだ はな）")
        self.assertEqual(self.m.name_of("mind"), "川口 光（かわぐち ひかり）")

    def test_next_date_starts_in_2027(self):
        self.assertEqual(self.m.next_date("1MO", "09:30", dt.date(2026, 12, 7)), "2027-01-04 09:30")
        self.assertEqual(self.m.next_date("1TH", "10:30", dt.date(2027, 1, 8)), "2027-02-04 10:30")

    def test_save_and_context(self):
        self.assertTrue(self.m.context("money")["first_talk"])
        self.assertEqual(self.m.context("money")["minutes"], 30)
        note = os.path.join(self.tmp, "n.md")
        with open(note, "w", encoding="utf-8") as f:
            f.write("# test\n- 話したこと\n")
        self.m.save("money", note)
        self.m.save("money", note)
        ctx = self.m.context("money")
        self.assertFalse(ctx["first_talk"])
        self.assertEqual(ctx["minutes"], 50)
        self.assertEqual(ctx["past_notes"][0]["text"].count("# test"), 2)

    def test_unknown_mentor(self):
        with self.assertRaises(SystemExit):
            self.m.context("nobody")

    def test_plan_text(self):
        doc = {"content": {"title": "T", "tabs": [{"tabProperties": {"title": "Tab 1"}, "documentTab": {"body": {"content": [
            {"paragraph": {"elements": [{"textRun": {"content": "見出し\n"}}], "paragraphStyle": {"namedStyleType": "HEADING_2"}}},
            {"table": {"tableRows": [{"tableCells": [{"content": [{"paragraph": {"elements": [{"textRun": {"content": "a"}}]}}]}]}]}},
        ]}}}]}}
        text = self.m.plan_text(doc)
        self.assertIn("#2 見出し", text)
        self.assertIn("| a |", text)


if __name__ == "__main__":
    unittest.main()
