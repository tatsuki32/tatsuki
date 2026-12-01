"""AI Tatsuki's evening talk. No Claude, no voice engine, no Google: the parts that decide things.

  python3 -m unittest desk.tests.test_aitatsuki_daily
"""
import datetime
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import aitatsuki_daily as ad  # noqa: E402


class Words(unittest.TestCase):
    def test_speakable_drops_what_the_engine_cannot_say(self):
        self.assertEqual(ad.speakable("今日は「Mac」で3時間（長め）だった"), "今日はマックで3時間長めだった。")
        self.assertEqual(ad.speakable("AIとfooの話"), "エーアイとの話。")
        self.assertEqual(ad.speakable("どう思う？"), "どう思う？")

    def test_long_sentences_are_cut_at_a_comma(self):
        s = "あ" * 30 + "、" + "い" * 30 + "。"
        out = ad.split_long([s])
        self.assertEqual(len(out), 2)
        self.assertTrue(all(len(x) <= 48 for x in out))

    def test_mail_has_link_and_topic(self):
        rec = {"day": "2026-12-01", "topic": "体とダイエット", "title": "歩いた日", "summary": ["a", "b"], "sentences": ["こんばんは。", "おやすみ。"], "seconds": 185}
        subject, text, page = ad.compose(rec, "https://drive.google.com/file/d/x/view")
        self.assertIn("12/1（火）体とダイエット", subject)
        self.assertIn("https://drive.google.com/file/d/x/view", text)
        self.assertIn("3分5秒", text)


class Timing(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.old = ad.DATA
        ad.DATA = self.d
        self.calls = []
        self.orig = (ad._run, ad.deliver)
        ad._run = lambda day, mail_after: (self.calls.append(("make", day)), ad._mark(day, made=1, drive={"url": "u"}))
        ad.deliver = lambda day: (self.calls.append(("mail", day)), ad._mark(day, mailed=1))

    def tearDown(self):
        ad.DATA = self.old
        ad._run, ad.deliver = self.orig

    def at(self, h, m):
        return datetime.datetime(2026, 12, 1, h, m)

    def test_made_at_19_mailed_at_2030_once(self):
        ad.tick(self.at(18, 59))
        self.assertEqual(self.calls, [])
        ad.tick(self.at(19, 0))
        self.assertEqual(self.calls, [("make", "2026-12-01")])
        ad.tick(self.at(20, 0))
        self.assertEqual(len(self.calls), 1)
        ad.tick(self.at(20, 30))
        ad.tick(self.at(20, 35))
        self.assertEqual(self.calls, [("make", "2026-12-01"), ("mail", "2026-12-01")])

    def test_nothing_after_bedtime(self):
        ad.tick(self.at(21, 30))
        self.assertEqual(self.calls, [])

    def test_off(self):
        ad.put_settings({"on": False})
        ad.tick(self.at(19, 5))
        self.assertEqual(self.calls, [])

    def test_topics_by_weekday(self):
        ad.put_settings({"topics": {"3": "人間関係"}})
        self.assertEqual(ad.topic_of("2026-12-03"), "人間関係")  # a Thursday
        self.assertEqual(ad.topic_of("2026-11-30"), "お金")        # a Monday


if __name__ == "__main__":
    unittest.main()
