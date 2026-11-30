"""AI Tatsuki step 2: the persona note. Made-up material only; Claude is never called.

  python3 -m unittest desk.tests.test_aitatsuki_persona
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import aitatsuki_persona as ap  # noqa: E402


class Clean(unittest.TestCase):
    def test_drops_private_lines(self):
        fake_key = "sk" + "-ant-" + "x" * 16  # built here so the commit hook does not take it for a real key
        text = "I like walking\nmail me at someone@example.com\ncall +81 90 1234 5678\nkey " + fake_key + "\nAlice said hi\nsee https://example.com/secret/path?x=1"
        out = ap.clean_lines(text, banned=["alice"]).splitlines()
        self.assertEqual(out, ["I like walking", "see https://example.com"])


class Messages(unittest.TestCase):
    def test_only_his_own_short_messages(self):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "proj"))
        rows = [
            {"type": "user", "timestamp": "2026-11-01T00:00:00Z", "message": {"content": "めっちゃいいじゃん、作ってみて"}},
            {"type": "user", "timestamp": "2026-11-02T00:00:00Z", "message": {"content": [{"type": "tool_result", "content": "x"}]}},
            {"type": "user", "isMeta": True, "message": {"content": "meta text that is long enough"}},
            {"type": "user", "message": {"content": "<command-name>/x</command-name>"}},
            {"type": "user", "message": {"content": "A" * 2000}},
            {"type": "assistant", "message": {"content": "assistant words here"}},
            {"type": "user", "timestamp": "2026-11-03T00:00:00Z",
             "message": {"content": [{"type": "text", "text": "次に進んでやる<system-reminder>hook says things</system-reminder>"}]}},
            {"type": "user", "timestamp": "2026-11-04T00:00:00Z", "message": {"content": "めっちゃいいじゃん、作ってみて"}},
        ]
        with open(os.path.join(d, "proj", "a.jsonl"), "w") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        old = ap.PROJECTS
        ap.PROJECTS = d
        try:
            got = ap.my_messages()
        finally:
            ap.PROJECTS = old
        self.assertEqual([c for _, c in got], ["めっちゃいいじゃん、作ってみて", "次に進んでやる"])
        self.assertTrue(got[0][0].startswith("2026-11-04"))


class Parts(unittest.TestCase):
    def test_chunks_keep_everything(self):
        pub = [("founder", "x" * 100)]
        msgs = [("2026-11-0%d" % i, "m%d " % i + "y" * 40000) for i in range(1, 4)]
        parts = ap.chunks(pub, msgs)
        self.assertGreater(len(parts), 1)
        joined = "".join(parts)
        for i in range(1, 4):
            self.assertIn("m%d " % i, joined)
        self.assertTrue(parts[0].startswith("## Published: founder"))


class Notes(unittest.TestCase):
    def test_his_notes_win_and_are_kept(self):
        old = ap.DATA
        ap.DATA = tempfile.mkdtemp()
        try:
            ap._write_json(os.path.join(ap.DATA, "persona.json"), {"note": "# note\n- likes tea", "by": "claude"})
            ap.save({"mine": "コーヒーは飲まない"})
            self.assertIn("コーヒーは飲まない", ap.prompt())
            self.assertIn("likes tea", ap.prompt())
            ap.save({"note": "# note\n- likes walking"})
            v = ap.view()
            self.assertEqual(v["by"], "me")
            self.assertEqual(v["mine"], "コーヒーは飲まない")
        finally:
            ap.DATA = old


if __name__ == "__main__":
    unittest.main()
