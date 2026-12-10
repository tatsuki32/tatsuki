"""Reader audio tracks and Done pages (desk/reader_audio.py, reader.set_done). A fake Drive, no real data."""
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp()
os.environ["DESK_READER_DIR"] = TMP
os.environ["READER_DRIVE_URL"] = "http://127.0.0.1:8781"
sys.path.insert(0, os.path.dirname(HERE))

import reader  # noqa: E402
import reader_audio  # noqa: E402


class T(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.drive = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_drive.py"), "8781"])
        time.sleep(0.6)

    @classmethod
    def tearDownClass(cls):
        cls.drive.terminate()

    def book(self, title="エスペラント語　ニューエクスプレス", text="Saluton.\n\nMi lernas."):
        code, out = reader.add_text(text, title, "", "ja")
        self.assertEqual(code, 200)
        return out["id"]

    def test_numbers_and_titles(self):
        self.assertEqual(reader_audio.track_no("07 Pronunciation 6.mp3"), 7)
        self.assertEqual(reader_audio.track_title("21 Lesson_1.mp3"), "Lesson 1")
        self.assertIsNone(reader_audio.track_no("Song.mp3"))

    def test_find_puts_the_fitting_folder_first(self):
        bid = self.book()
        code, out = reader_audio.find(bid)
        self.assertEqual(code, 200)
        self.assertEqual(out["folders"][0]["id"], "aud0")
        self.assertEqual(out["folders"][0]["tracks"], 3)
        code, out = reader_audio.find(bid, "music")
        self.assertEqual([f["id"] for f in out["folders"]], ["song0"])

    def test_attach_sorts_by_number_and_plays(self):
        bid = self.book()
        code, out = reader_audio.attach(bid, {"folder": "aud0"})
        self.assertEqual(code, 200)
        self.assertEqual([t["n"] for t in out["audio"]["tracks"]], [1, 2, 10])
        got = reader_audio.track(bid, "aud10")
        self.assertTrue(got[0].endswith(".mp3"))
        with open(got[0], "rb") as f:
            self.assertEqual(f.read(), b"ID3ten")
        code, a = reader_audio.settings(bid, {"last": "aud2", "rate": 9, "auto": False})
        self.assertEqual((a["last"], a["rate"], a["auto"]), ("aud2", 2.0, False))
        self.assertEqual(reader_audio.track(bid, "nope")[0], 404)
        code, out = reader_audio.attach(bid, {"off": True})
        self.assertIsNone(out["audio"])
        self.assertEqual(reader_audio.attach(bid, {"folder": "song0/../x"})[0], 400)

    def test_done_chapters(self):
        bid = self.book(text="Chapter 1\n\nA.\n\nChapter 2\n\nB.")
        code, out = reader.set_done(bid, {"n": 0})
        self.assertEqual(code, 200)
        self.assertEqual(out["doneUnit"], "chapter")
        self.assertEqual(out["done"], [0])
        self.assertGreater(out["donePct"], 0)
        code, out = reader.set_done(bid, {"n": 0, "done": False})
        self.assertEqual(out["done"], [])
        self.assertEqual(reader.set_done(bid, {"n": 99})[0], 400)
        reader.set_pos(bid, {"ch": 0})  # moving does not lose the done list
        reader.set_done(bid, {"n": 0})
        reader.set_pos(bid, {"ch": 0})
        self.assertEqual(reader.meta(reader.read_book(bid))["done"], [0])


if __name__ == "__main__":
    unittest.main()


class StudyAndSearch(unittest.TestCase):
    def test_study_language_is_suggested_and_saved(self):
        import unicodedata
        code, out = reader.add_text("Saluton.", unicodedata.normalize("NFD", "エスペラント語 ニューエクスプレス"), "", "ja")
        self.assertEqual(out["studySuggest"], "eo")  # a macOS file name keeps ペ as ヘ + ゜
        code, m = reader.edit(out["id"], {"studyLang": "eo"})
        self.assertEqual((m["studyLang"], m["studySuggest"]), ("eo", ""))
        code, m = reader.edit(out["id"], {"studyLang": "xx"})
        self.assertEqual(m["studyLang"], "eo")
        code, m = reader.edit(out["id"], {"studyLang": ""})
        self.assertEqual(m["studyLang"], "")

    def test_search_sends_only_the_typed_words(self):
        import io
        import json
        import reader_search
        sent = {}

        class R(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(req, timeout=0):
            sent["body"] = json.loads(req.data)
            ans = {"understood": "saluton", "items": [{"term": "saluton", "reading": "サルートン", "meaning_ja": "こんにちは",
                   "meaning_en": "hello", "pos": "interjection", "example": "Saluton, Maria!", "example_ja": "こんにちは、マリア！", "note": ""}]}
            return R(json.dumps({"content": [{"type": "text", "text": json.dumps(ans)}]}).encode())

        code, out = reader_search.search({"q": " サルートン ", "lang": "eo", "to": "eo"}, key="k", opener=opener)
        self.assertEqual(code, 200)
        self.assertEqual(out["items"][0]["term"], "saluton")
        self.assertIn("Typed: サルートン", sent["body"]["messages"][0]["content"])
        self.assertIn("Esperanto", sent["body"]["messages"][0]["content"])
        self.assertEqual(reader_search.search({"q": "  "}, key="k", opener=opener)[0], 400)

    def test_area_line_keeps_latin_accents(self):
        import reader_pages
        fix = lambda t: t.translate(reader_pages.EO_FIX)
        self.assertEqual(reader_pages._fix_line("ankau ～も", "ankaŭ", fix), "ankaŭ ～も")
        self.assertEqual(reader_pages._fix_line("ciam いつも", "êiam", fix), "ĉiam いつも")


class PageWords(unittest.TestCase):
    def test_columns_split_and_accents_from_cards(self):
        import reader_pages
        ws = [{"t": "fartas", "r": [.04, .5, .06, .015], "l": 0}, {"t": "体", "r": [.17, .5, .02, .015], "l": 0},
              {"t": "ja", "r": [.45, .5, .02, .015], "l": 0}, {"t": "vi", "r": [.04, .52, .02, .015], "l": 1}]
        self.assertEqual([w["l"] for w in reader_pages.split_columns(ws)], [0, 1, 2, 3])
        fix = reader_pages.spell_fixer(["ĉiam", "ĉar", "ankaŭ"])
        self.assertEqual(fix("Ciam iam car ankau ja"), "Ĉiam ĉiam ĉar ankaŭ ja")
