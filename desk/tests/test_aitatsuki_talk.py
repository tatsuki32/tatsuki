"""AI Tatsuki step 3: talking. Claude is never called.

  python3 -m unittest desk.tests.test_aitatsuki_talk
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import aitatsuki  # noqa: E402
import aitatsuki_persona  # noqa: E402
import aitatsuki_talk as at  # noqa: E402


class Sentences(unittest.TestCase):
    def test_split(self):
        self.assertEqual(at.sentences("いいね。まず3件に絞ろう！それでいく？"), ["いいね。", "まず3件に絞ろう！", "それでいく？"])
        self.assertEqual(at.sentences("Sure. Let's start small.\nThen check."), ["Sure.", "Let's start small.", "Then check."])
        self.assertEqual(at.sentences("**Bold** text"), ["Bold text"])

    def test_tiny_pieces_join(self):
        self.assertEqual(at.sentences("そう。うん。"), ["そう。うん。"])


class History(unittest.TestCase):
    def test_starts_with_user_and_drops_junk(self):
        h = [{"role": "assistant", "content": "hi"}, {"role": "user", "content": "yo"}, {"role": "system", "content": "x"},
             {"role": "assistant", "content": ""}, "bad", {"role": "assistant", "content": "ok"}]
        self.assertEqual(at._clean_history(h), [{"role": "user", "content": "yo"}, {"role": "assistant", "content": "ok"}])


class Limits(unittest.TestCase):
    def setUp(self):
        self.old = (aitatsuki.DATA, aitatsuki_persona.DATA)
        aitatsuki.DATA = aitatsuki_persona.DATA = tempfile.mkdtemp()

    def tearDown(self):
        aitatsuki.DATA, aitatsuki_persona.DATA = self.old

    def test_empty_and_cap(self):
        self.assertEqual(at.talk("")[0], 400)
        at.set_settings({"cap": 0})
        code, out = at.talk("hello")
        self.assertEqual(code, 402)
        self.assertIn("limit", out["error"])

    def test_needs_a_note(self):
        at.set_settings({"cap": 5})
        self.assertEqual(at.talk("hello")[0], 503)

    def test_settings(self):
        self.assertEqual(at.set_settings({"model": "deep"})[1]["model"], "deep")
        self.assertEqual(at.set_settings({"model": "nope"})[1]["model"], "deep")
        self.assertEqual(at.set_settings({"cap": "x"})[0], 400)


if __name__ == "__main__":
    unittest.main()
