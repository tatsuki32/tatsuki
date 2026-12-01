"""AI Tatsuki: the mind notes. Made-up words only; Claude is never called.

  python3 -m unittest desk.tests.test_aitatsuki_mind
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import aitatsuki_mind as am  # noqa: E402


class Scrub(unittest.TestCase):
    def test_keys_and_passwords_go_feelings_stay(self):
        fake_key = "sk" + "-ant-" + "x" * 16
        text = "最近ちょっと疲れてる\npassword: hunter2\nパスワードは abc123\nkey " + fake_key + "\nmail a@example.com please"
        self.assertEqual(am.scrub(text).splitlines(), ["最近ちょっと疲れてる", "mail [email] please"])


class Keep(unittest.TestCase):
    def setUp(self):
        self.part = [("[2026-11-02] 作りたくなると止まらない、悪い癖だと思う", "h1", "作りたくなると止まらない、悪い癖だと思う"),
                     ("[2026-11-03] 次やって", "h2", "次やって")]

    def test_quote_must_be_his_words_and_day_must_be_real(self):
        raw = [{"day": "2026-11-02", "kind": "habit", "topic": "作りすぎ", "text": "自分は作りたくなると止まらない。", "quote": "作りたくなると止まらない"},
               {"day": "1999-01-01", "kind": "worry", "topic": "x", "text": "自分は不安。", "quote": "言っていない言葉"},
               {"day": "2026-11-02", "kind": "nonsense", "topic": "x", "text": "y", "quote": ""}]
        out = am.keep(raw, self.part)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["src"], "h1")
        self.assertEqual(out[1]["quote"], "")
        self.assertEqual(out[1]["day"], "2026-11-02")


class Search(unittest.TestCase):
    def test_finds_close_entries(self):
        d = tempfile.mkdtemp()
        old = am.DATA
        am.DATA = d
        try:
            with open(os.path.join(d, "entries.jsonl"), "w", encoding="utf-8") as f:
                for e in [{"id": "1", "day": "2026-11-01", "kind": "worry", "topic": "お金の不安", "text": "自分は今月の入金が少なくて不安。", "quote": ""},
                          {"id": "2", "day": "2026-11-02", "kind": "habit", "topic": "道具づくり", "text": "自分はすぐ新しい道具を作りたくなる。", "quote": ""}]:
                    f.write(json.dumps(e, ensure_ascii=False) + "\n")
            hits = am.search("お金が不安なんだよね")
            self.assertEqual(hits[0]["id"], "1")
            self.assertIn("前に言っていたこと", am.context("お金が不安"))
            self.assertEqual(am.context(""), "")
        finally:
            am.DATA = old


if __name__ == "__main__":
    unittest.main()
