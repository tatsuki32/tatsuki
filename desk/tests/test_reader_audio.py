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
