"""python3 -m unittest desk.tests.test_reader_pages (from the repo root). The Reader's Pages view of a PDF.
Books go to a temp folder. The Swift helper is not built here: the parts that need it are replaced."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
TMP = tempfile.mkdtemp()
os.environ["DESK_READER_DIR"] = TMP
import reader  # noqa: E402
import reader_pages  # noqa: E402

PDF = b"%PDF-1.4\n%fake\n"


def tearDownModule():
    """Run with test_reader, both share one books folder (reader reads it once): the books made here go again."""
    import shutil
    shutil.rmtree(reader.BOOKS, ignore_errors=True)


class ScannedTest(unittest.TestCase):
    def test_a_pdf_without_text_is_kept_to_write_on(self):
        with mock.patch.object(reader, "pdf_text", return_value="\f\f"):
            code, b = reader.add_file(PDF, "scan.pdf")
        self.assertEqual(code, 200)
        self.assertEqual(b["file"], ".pdf")
        self.assertTrue(b["scanned"])
        self.assertEqual(b["words"], 0)
        self.assertTrue(os.path.exists(os.path.join(reader.BOOKS, b["id"] + ".pdf")))

    def test_a_pdf_with_text_is_not_marked_scanned(self):
        with mock.patch.object(reader, "pdf_text", return_value="It was a bright cold day in April. The clocks were striking.\f"):
            code, b = reader.add_file(PDF, "book.pdf")
        self.assertEqual(code, 200)
        self.assertFalse(b["scanned"])


class PositionTest(unittest.TestCase):
    def setUp(self):
        with mock.patch.object(reader, "pdf_text", return_value="One sentence here. Another one there.\f"):
            self.book = reader.add_file(PDF, "pos.pdf")[1]

    def test_the_page_is_kept_and_counts_as_progress(self):
        code, m = reader.set_pos(self.book["id"], {"ch": 0, "para": 0, "page": 9, "pages": 20})
        self.assertEqual(code, 200)
        self.assertEqual(m["pos"]["page"], 9)
        self.assertEqual(m["pages"], 20)
        self.assertAlmostEqual(m["progress"], 0.5)

    def test_a_page_past_the_end_is_the_last_page(self):
        m = reader.set_pos(self.book["id"], {"page": 99, "pages": 10})[1]
        self.assertEqual(m["pos"]["page"], 9)

    def test_reading_in_read_mode_keeps_the_page(self):
        reader.set_pos(self.book["id"], {"page": 4, "pages": 10})
        m = reader.set_pos(self.book["id"], {"ch": 0, "para": 1})[1]
        self.assertEqual(m["pos"]["page"], 4)


class ExportMarksTest(unittest.TestCase):
    def test_only_this_books_live_marks_on_real_pages(self):
        marks = [
            {"id": "a", "bookId": "b1", "kind": "highlight", "color": "green", "pdf": {"page": 0, "rects": [[0.1, 0.2, 0.3, 0.02]]}, "note": "why"},
            {"id": "b", "bookId": "b1", "kind": "highlight", "deleted": True, "pdf": {"page": 0, "rects": [[0.1, 0.2, 0.3, 0.02]]}},
            {"id": "c", "bookId": "other", "kind": "text", "text": "x", "pdf": {"page": 0, "box": [0.1, 0.1, 0.2, 0.05]}},
            {"id": "d", "bookId": "b1", "kind": "text", "text": "far", "pdf": {"page": 7, "box": [0.1, 0.1, 0.2, 0.05]}},
            {"id": "e", "bookId": "b1", "kind": "highlight", "ch": 2, "para": 1, "start": 0, "end": 4},  # a Read-mode mark: no pdf part
            {"id": "f", "bookId": "b1", "kind": "lookup", "pdf": {"page": 0, "rects": [[0.1, 0.2, 0.3, 0.02]]}},
        ]
        out = reader_pages.export_marks(marks, "b1", 3)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["kind"], "highlight")
        self.assertEqual(out[0]["note"], "why")

    def test_each_kind_takes_its_own_fields(self):
        marks = [
            {"bookId": "b", "kind": "text", "text": "ここが大事", "size": 24, "color": "blue", "pdf": {"page": 1, "box": [0.5, 0.1, 0.3, 0.04]}},
            {"bookId": "b", "kind": "sticky", "note": "Review", "pdf": {"page": 1, "box": [0.05, 0.5]}},
            {"bookId": "b", "kind": "bookmark", "name": "Stopped here", "pdf": {"page": 2, "box": [0, 0]}},
            {"bookId": "b", "kind": "shape", "shape": "arrow", "width": 4, "pdf": {"page": 0, "from": [0.1, 0.1], "to": [0.4, 0.3]}},
            {"bookId": "b", "kind": "shape", "shape": "star", "pdf": {"page": 0, "from": [0.1, 0.1], "to": [0.4, 0.3]}},
            {"bookId": "b", "kind": "underline", "text": "w", "pdf": {"page": 0, "rects": [[0.1, 0.2, 0.3, "x"]]}},
            {"bookId": "b", "kind": "text", "text": "", "pdf": {"page": 0}},
        ]
        out = reader_pages.export_marks(marks, "b", 3)
        kinds = [(o["kind"], o.get("shape")) for o in out]
        self.assertEqual(kinds, [("text", None), ("sticky", None), ("bookmark", None), ("shape", "arrow"), ("shape", "line")])
        self.assertEqual(out[0]["text"], "ここが大事")
        self.assertEqual(out[0]["size"], 24)
        self.assertEqual(out[1]["text"], "Review")
        self.assertEqual(out[2]["text"], "Stopped here")
        self.assertEqual(out[3]["width"], 4)


class ScaleAndSafetyTest(unittest.TestCase):
    def test_the_smallest_sharp_enough_scale(self):
        self.assertEqual(reader_pages.pick_scale(1.2), 1.5)
        self.assertEqual(reader_pages.pick_scale("2"), 2.0)
        self.assertEqual(reader_pages.pick_scale(9), 4.0)
        self.assertEqual(reader_pages.pick_scale("x"), 2.0)

    def test_a_book_id_cannot_leave_the_folder(self):
        self.assertIsNone(reader_pages._pdf("../../etc/passwd"))
        self.assertEqual(reader_pages.info("../x")[0], 404)

    def test_a_book_without_a_pdf(self):
        code, _ = reader_pages.info("nosuchbook")
        self.assertEqual(code, 404)


class OcrTest(unittest.TestCase):
    """The parts of the scan reading that need no Vision: when to read, and how two passes are joined."""
    def w(self, t, x=0.1, y=0.1):
        return {"t": t, "r": [x, y, 0.05, 0.02], "l": 0}

    def test_a_run_together_layer_is_read_again(self):
        bad = [self.w(t) for t in ["Masao,cuvitrinkaskafon?", "Milegasnuntreinteresan", "Viamasdetektivajn", "Nunhieraumihazarde"] * 4]
        good = [self.w(t) for t in ["Masao,", "cu", "vi", "trinkas", "kafon", "Jes,", "volonte", "Dankon"] * 3]
        self.assertTrue(reader_pages.bad_layer(bad))
        self.assertFalse(reader_pages.bad_layer(good))
        self.assertFalse(reader_pages.bad_layer([self.w("猫")] * 40))

    def test_merge_keeps_the_accents_and_the_first_punctuation(self):
        base = [self.w("Cu"), self.w("Maria", x=0.3), self.w("猫", x=0.6)]
        second = [self.w("êu".translate(reader_pages.EO_FIX)), self.w("Maria:", x=0.3), self.w("x", x=0.6)]
        self.assertEqual([w["t"] for w in reader_pages._merge(base, second)], ["ĉu", "Maria", "猫"])

    def test_a_different_word_in_the_same_place_is_not_taken(self):
        self.assertEqual(reader_pages._merge([self.w("kato")], [self.w("hundo")])[0]["t"], "kato")

    def test_esperanto_look_alikes(self):
        self.assertEqual("Ôu hieraй fianêinon".translate(reader_pages.EO_FIX), "Ĉu hieraŭ fianĉinon")

    def test_languages_for_vision(self):
        self.assertEqual(reader_pages.ocr_langs("eo"), "ja-JP,en-US")
        self.assertEqual(reader_pages.ocr_langs("de"), "de-DE,ja-JP,en-US")
        self.assertEqual(reader_pages.ocr_langs("ja"), "ja-JP,en-US")


if __name__ == "__main__":
    unittest.main()
