"""The language notebook (desk/langbook.py) and English calendar titles (gcal_ics.english_titles). Made-up data only."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ["LANGBOOK_DIR"] = tempfile.mkdtemp()

import gcal_ics  # noqa: E402
import langbook  # noqa: E402

LOOKUPS = [
    {"id": "a", "text": "使う", "from": "ja", "to": "en", "result": "to use", "at": 1_700_000_000_000, "word": True,
     "info": {"lemma": "使う", "reading": "つかう", "pos": "verb", "gloss": "employ", "examples": [{"text": "ペンを使う。", "translation": "Use a pen."}]}},
    {"id": "b", "text": "使う", "from": "ja", "to": "en", "result": "use", "at": 1_700_000_100_000, "word": True},
    {"id": "c", "text": "The cat sat on the [mat] quietly.", "from": "en", "to": "ja", "result": "猫は静かにマットに座った。", "at": 1_700_000_200_000, "word": False},
    {"id": "d", "text": "gone", "from": "en", "to": "ja", "result": "x", "deleted": True},
    {"id": "e", "text": "wait", "from": "en", "to": "ja", "result": "", "pending": True},
    {"id": "f", "text": "same", "from": "en", "to": "en", "result": "same"},
]
CARDS = [
    {"id": "k1", "term": "hundo", "lang": "eo", "meaning": {"ja": "犬"}, "status": "active", "source": {"kind": "book"}},
    {"id": "k2", "term": "kato", "lang": "eo", "meaning": {"en": "cat"}, "status": "active", "source": {"kind": "anki"}},
    {"id": "k3", "term": "use", "lang": "en", "meaning": {"ja": "使う"}, "source": {"kind": "translate"}},
    {"id": "k4", "term": "maybe", "lang": "eo", "meaning": {"ja": "たぶん"}, "status": "suggested"},
]


class FakeBox:
    def __init__(self):
        self.pages, self.calls = {}, []

    def __call__(self, method, path, body=None):
        self.calls.append((method, path))
        if method == "GET":
            from urllib.parse import parse_qs, urlsplit
            t = parse_qs(urlsplit(path).query)["title"][0]
            p = self.pages.get(t)
            return (200, {"page": p}) if p else (404, {"error": "not_found"})
        t = body["title"]
        old = self.pages.get(t)
        if old and body.get("baseRev") != old["rev"]:
            return 409, {"error": "conflict"}
        self.pages[t] = {"title": t, "lines": body["lines"], "rev": (old["rev"] + 1 if old else 1)}
        return 200, {"page": self.pages[t]}


class NotebookTest(unittest.TestCase):
    def setUp(self):
        langbook._save_state({})

    def test_pairs_and_parts(self):
        book = langbook.collect(LOOKUPS, CARDS)
        self.assertEqual(set(book), {("ja", "en"), ("en", "ja"), ("eo", "ja"), ("eo", "en")})
        w = book[("ja", "en")]["words"]
        self.assertEqual(len(w), 1)
        self.assertEqual((w[0]["n"], w[0]["result"]), (2, "use"))  # the latest translation, counted twice
        self.assertEqual(len(book[("en", "ja")]["sentences"]), 1)
        self.assertEqual([c["text"] for c in book[("eo", "ja")]["cards"]], ["hundo"])

    def test_lines_have_no_links_from_text(self):
        body = "\n".join(langbook.desk_lines("en", "ja", langbook.collect(LOOKUPS)[("en", "ja")]))
        self.assertIn("［mat］", body)
        self.assertNotIn("[mat]", body)

    def test_titles(self):
        titles = [t for t, _ in langbook.pages(langbook.collect(LOOKUPS, CARDS))]
        self.assertEqual(titles[0], "Language notebook")
        self.assertIn("Japanese → English", titles)
        self.assertIn("Esperanto → Japanese", titles)

    def test_push_keeps_my_notes_and_skips_unchanged(self):
        box = FakeBox()
        st = langbook.push(LOOKUPS, CARDS, call=box)
        self.assertEqual(st["error"], "")
        page = box.pages["Japanese → English"]
        self.assertEqual(page["lines"][0], "Japanese → English")
        self.assertIn(langbook.MARK, page["lines"])
        # Tatsuki writes above the line; the next send keeps it
        i = page["lines"].index(langbook.MARK)
        page["lines"] = page["lines"][:i] + ["my own note"] + page["lines"][i:]
        more = LOOKUPS + [{"id": "g", "text": "食べる", "from": "ja", "to": "en", "result": "to eat", "at": 1_700_000_300_000, "word": True}]
        box.calls.clear()
        langbook.push(more, CARDS, call=box)
        lines = box.pages["Japanese → English"]["lines"]
        self.assertIn("my own note", lines)
        self.assertLess(lines.index("my own note"), lines.index(langbook.MARK))
        self.assertTrue(any("食べる" in x for x in lines))
        puts = [p for m, p in box.calls if m == "PUT"]
        self.assertEqual(len(puts), 2)  # that pair and the index only; the other pairs did not change

    def test_never_writes_a_public_page(self):
        box = FakeBox()
        box.pages["Japanese → English"] = {"title": "Japanese → English", "lines": ["Japanese → English", "mine"], "rev": 3, "pub": True}
        st = langbook.push(LOOKUPS, CARDS, call=box)
        self.assertIn("public", st["error"])
        self.assertEqual(box.pages["Japanese → English"]["lines"], ["Japanese → English", "mine"])
        self.assertIn("English → Japanese", box.pages)  # the other pages still went

    def test_split_long_pair(self):
        many = [{"id": str(i), "text": f"w{i}", "from": "en", "to": "ja", "result": "x", "at": i, "word": True} for i in range(3000)]
        titles = [t for t, _ in langbook.pages(langbook.collect(many))]
        self.assertIn("English → Japanese (2)", titles)
        for _, lines in langbook.pages(langbook.collect(many)):
            self.assertLessEqual(len(lines), langbook.MAX_LINES + 4)


class CalendarTitlesTest(unittest.TestCase):
    def test_english_titles(self):
        rows = [{"title": "睡眠"}, {"title": "Close loops"}, {"title": "睡眠"}, {"title": "会議"}]
        calls = []

        def tr(t):
            calls.append(t)
            if t == "会議":
                raise OSError("offline")
            return {"睡眠": "Sleep"}[t]
        out = gcal_ics.english_titles(rows, tr=tr)
        self.assertEqual([r["title"] for r in out], ["Sleep", "Close loops", "Sleep", "会議"])
        self.assertEqual(out[0]["titleOrig"], "睡眠")
        self.assertNotIn("titleOrig", out[3])
        self.assertEqual(calls, ["睡眠", "会議"])  # once per title


if __name__ == "__main__":
    unittest.main()
