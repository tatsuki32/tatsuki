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


class Stream(unittest.TestCase):
    def setUp(self):
        self.old = (aitatsuki.DATA, aitatsuki_persona.DATA, at._ask_stream)
        aitatsuki.DATA = aitatsuki_persona.DATA = tempfile.mkdtemp()
        at.set_settings({"cap": 5})

    def tearDown(self):
        aitatsuki.DATA, aitatsuki_persona.DATA, at._ask_stream = self.old

    def test_splitter_cuts_as_text_arrives(self):
        c, out = at._Splitter(), []
        for piece in ["おけ、", "こんにちは！俺も", "今日は作業", "だった。\nなんか", "楽しい。", "君は？"]:
            out += c.feed(piece)
        self.assertEqual(out, ["おけ、こんにちは！", "俺も今日は作業だった。", "なんか楽しい。"])
        self.assertEqual(c.end(), ["君は？"])

    def test_tiny_english_piece_keeps_its_space(self):
        c, out = at._Splitter(), []
        for piece in ["Hi. ", "Sure, I was coding all ", "day. What about you?"]:
            out += c.feed(piece)
        self.assertEqual(out + c.end(), ["Hi. Sure, I was coding all day.", "What about you?"])

    def test_events_in_order_and_spend(self):
        def fake(messages, model):
            yield "text", "いいね。まず"
            yield "text", "3件に絞ろう！それで"
            yield "text", "いく？"
            yield "usd", 0.001
        at._ask_stream = fake
        evs = list(at.talk_stream("やること多い"))
        self.assertEqual([e.get("s") for e in evs if "s" in e], ["いいね。", "まず3件に絞ろう！", "それでいく？"])
        self.assertTrue(evs[-1]["done"])
        self.assertEqual(evs[-1]["lang"], "ja")
        self.assertGreater(at.spent(), 0)

    def test_long_first_sentence_is_cut_at_a_comma(self):
        self.assertEqual(at._head("ベトナムを拠点に、ノマド生活しながら学んでるのが今の俺の日常だよ。"),
                         ["ベトナムを拠点に、", "ノマド生活しながら学んでるのが今の俺の日常だよ。"])
        self.assertEqual(at._head("おけ、こんにちは！"), ["おけ、こんにちは！"])
        def fake(messages, model):
            yield "text", "ベトナムを拠点に、ノマド生活しながら学んでるのが今の俺の日常だよ。君は？"
            yield "usd", 0.0
        at._ask_stream = fake
        self.assertEqual([e["s"] for e in at.talk_stream("最近どう？") if "s" in e],
                         ["ベトナムを拠点に、", "ノマド生活しながら学んでるのが今の俺の日常だよ。", "君は？"])

    def test_errors(self):
        self.assertIn("error", next(at.talk_stream("")))
        at.set_settings({"cap": 0})
        self.assertIn("limit", next(at.talk_stream("hi"))["error"])

    def test_claude_down_before_any_text(self):
        def fake(messages, model):
            raise at.TalkError("Couldn't reach Claude")
            yield  # noqa
        at._ask_stream = fake
        self.assertEqual(list(at.talk_stream("hi")), [{"error": "Couldn't reach Claude"}])


class Pieces(unittest.TestCase):
    def test_long_sentences_are_voiced_in_comma_pieces(self):
        s = "あと、社会のためにやるんじゃなくて、結果として社会のためになればいいって感じかな。"
        self.assertEqual(at._parts(s), ["あと、社会のためにやるんじゃなくて、", "結果として社会のためになればいいって感じかな。"])
        self.assertEqual("".join(at._parts(s)), s)
        self.assertEqual(at._parts("短い文。"), ["短い文。"])

    def test_openers_are_named_in_the_rules(self):
        for w in aitatsuki.OPENERS["ja"] + aitatsuki.OPENERS["en"]:
            self.assertIn(w, at.RULES)


class Takes(unittest.TestCase):
    def test_a_take_far_too_long_is_taken_again(self):
        import io
        import wave

        def wav(sec):
            b = io.BytesIO()
            with wave.open(b, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(32000)
                w.writeframes(b"\0\0" * int(32000 * sec))
            return b.getvalue()
        seeds, lengths = [], [6.0, 1.5]
        old = aitatsuki._gsv_speak
        aitatsuki._gsv_speak = lambda text, lang, seed=1234: (seeds.append(seed), wav(lengths[len(seeds) - 1]))[1]
        try:
            out = aitatsuki._gsv_take("へえ、そうなんだ。", "ja")
        finally:
            aitatsuki._gsv_speak = old
        self.assertEqual(len(seeds), 2)
        self.assertAlmostEqual(aitatsuki._wav_seconds(out), 1.5, places=2)


if __name__ == "__main__":
    unittest.main()
