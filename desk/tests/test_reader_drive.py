"""python3 -m unittest desk.tests.test_reader_drive (from the repo root). A fake Drive on a free port, books in a temp folder."""
import os
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import fake_drive  # noqa: E402

SRV = fake_drive.serve(0)
threading.Thread(target=SRV.serve_forever, daemon=True).start()
os.environ["READER_DRIVE_URL"] = f"http://127.0.0.1:{SRV.server_port}"
os.environ["DESK_READER_DIR"] = tempfile.mkdtemp()
import reader  # noqa: E402
import reader_drive  # noqa: E402


class ListTest(unittest.TestCase):
    def test_my_drive_shows_folders_first_and_readable_files_only(self):
        code, out = reader_drive.listing()
        self.assertEqual(code, 200)
        self.assertEqual([f["id"] for f in out["files"]], ["fold1", "big1", "doc1"])
        self.assertEqual([f["kind"] for f in out["files"]], ["Folder", "PDF", "Doc"])

    def test_a_folder_and_its_path(self):
        code, out = reader_drive.listing("fold1")
        self.assertEqual({f["id"] for f in out["files"]}, {"pdf1", "txt1"})
        self.assertEqual(out["path"], [{"id": "fold1", "name": "Esperanto"}])

    def test_search_and_shared(self):
        self.assertEqual([f["id"] for f in reader_drive.listing(q="story")[1]["files"]], ["shr1"])
        self.assertEqual([f["id"] for f in reader_drive.listing(view="shared")[1]["files"]], ["shr1"])

    def test_quotes_in_a_search_are_escaped(self):
        self.assertIn("name contains 'it\\'s'", reader_drive._query("", "mine", "it's"))


class TakeTest(unittest.TestCase):
    def test_text_then_the_same_file_again_opens_the_same_book(self):
        code, b = reader_drive.take("txt1")
        self.assertEqual(code, 200)
        self.assertEqual(reader.read_book(b["id"])["drive"]["id"], "txt1")
        code, again = reader_drive.take("txt1")
        self.assertEqual((code, again["id"], again.get("existing")), (200, b["id"], True))
        row = [f for f in reader_drive.listing("fold1")[1]["files"] if f["id"] == "txt1"][0]
        self.assertEqual(row["book"], b["id"])

    def test_google_doc_comes_as_text(self):
        code, b = reader_drive.take("doc1")
        self.assertEqual(code, 200)
        self.assertEqual(b["file"], ".txt")
        self.assertEqual(b["title"], "Notes on grammar")

    def test_too_big_and_wrong_kind_and_bad_id(self):
        self.assertEqual(reader_drive.take("big1")[0], 413)
        self.assertEqual(reader_drive.take("img1")[0], 415)
        self.assertEqual(reader_drive.take("../x")[0], 400)
        self.assertEqual(reader_drive.take("nope00")[0], 502)


if __name__ == "__main__":
    unittest.main()
