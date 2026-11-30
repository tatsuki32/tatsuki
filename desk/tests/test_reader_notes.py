"""python3 -m unittest desk.tests.test_reader_notes (from the repo root). No network: a fake Rhizome Box on a free port."""
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
PAGES = {"Book notes": {"title": "Book notes", "lines": ["Book notes", "a [Esperanto] line"], "rev": 3, "pub": False}}
SEEN = []


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def answer(self, code, body):
        b = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        SEEN.append(("GET", self.path, self.headers.get("Authorization")))
        if self.path.startswith("/_/api/desk/note/titles"):
            return self.answer(200, {"titles": [{"title": "Book notes", "pub": False, "updated": 1}]})
        t = self.path.split("title=", 1)[1].replace("+", " ") if "title=" in self.path else ""
        p = PAGES.get(t)
        return self.answer(200, {"page": p, "have": []}) if p else self.answer(404, {"error": "not_found"})

    def do_PUT(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append(("PUT", body, self.headers.get("X-RB")))
        p = PAGES.get(body["title"])
        if p and body.get("baseRev") != p["rev"]:
            return self.answer(409, {"error": "conflict", "page": p})
        PAGES[body["title"]] = {"title": body["title"], "lines": body["lines"], "rev": (p["rev"] + 1) if p else 1, "pub": p["pub"] if p else False}
        return self.answer(200, {"page": PAGES[body["title"]]})


SRV = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=SRV.serve_forever, daemon=True).start()
os.environ["READER_NOTES_URL"] = f"http://127.0.0.1:{SRV.server_port}"
os.environ["READER_NOTES_KEY"] = "k" * 40
os.environ["DESK_READER_DIR"] = tempfile.mkdtemp()
import reader  # noqa: E402
import reader_notes  # noqa: E402


class NotesTest(unittest.TestCase):
    def test_read_with_the_key_and_the_site(self):
        code, out = reader_notes.page("Book notes")
        self.assertEqual((code, out["page"]["rev"]), (200, 3))
        self.assertEqual(out["site"], os.environ["READER_NOTES_URL"])
        self.assertEqual(SEEN[-1][2], "Bearer " + "k" * 40)
        self.assertEqual(reader_notes.page("Nothing")[0], 404)
        self.assertEqual(reader_notes.page("")[0], 400)

    def test_write_keeps_the_title_and_passes_a_conflict_on(self):
        code, out = reader_notes.save({"title": "New one", "lines": ["whatever", "x"]})
        self.assertEqual(code, 200)
        self.assertEqual(PAGES["New one"]["lines"], ["New one", "x"])
        self.assertEqual(SEEN[-1][2], "1", "writes carry the X-RB header")
        self.assertEqual(reader_notes.save({"title": "Book notes", "lines": ["Book notes", "y"], "baseRev": 1})[0], 409)
        self.assertEqual(reader_notes.save({"title": "Book notes", "lines": "no"})[0], 400)

    def test_titles_and_the_book_keeps_its_page(self):
        self.assertEqual(reader_notes.titles("bo")[1]["titles"][0]["title"], "Book notes")
        code, b = reader.add_text("Saluton. Mi estas japano.", "A book")
        code, out = reader_notes.set_book_page(b["id"], "Book notes")
        self.assertEqual((code, out["rbPage"]), (200, "Book notes"))
        self.assertEqual(reader.get(b["id"])[1]["rbPage"], "Book notes")

    def test_no_key_says_how_to_connect(self):
        old = os.environ.pop("READER_NOTES_KEY")
        try:
            code, out = reader_notes.page("Book notes")
            self.assertEqual(code, 503)
            self.assertTrue(out["setup"])
        finally:
            os.environ["READER_NOTES_KEY"] = old


if __name__ == "__main__":
    unittest.main()
