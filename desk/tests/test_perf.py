"""desk/perf.py: the performance log (desk-lighten). The probe itself needs Chrome and is run by hand."""
import json
import os
import re
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
DESK = os.path.dirname(HERE)


class PerfLog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["PERF_DIR"] = self.tmp
        import importlib
        import desk.perf as perf
        self.perf = importlib.reload(perf)

    def tearDown(self):
        os.environ.pop("PERF_DIR", None)

    def probe(self):
        return {"quietAt": 740, "nodes": 1400, "idleBusyMsPer10s": 16,
                "switches": [{"view": "#tasks", "ms": 60, "longTasks": [[10, 90]]}, {"view": "#home", "ms": 25, "longTasks": []}],
                "search": [60, 40, 30], "hotSwitch": [["(idle):0 ", 900], ["tbRender:1 ", 50]], "errors": []}

    def test_summary_numbers(self):
        e = self.perf.summarize(self.probe(), at="2026-12-25T12:00:00")
        self.assertEqual(e["readyMs"], 740)
        self.assertEqual(e["switchMs"], 90)  # the stall after the paint counts: that is what a person feels
        self.assertEqual(e["keyMs"], 40)
        self.assertEqual(e["idleMs"], 16)
        self.assertEqual([o["op"] for o in e["ops"]][:3], ["ready", "switch #tasks", "switch #home"])
        self.assertEqual(e["hot"], [["tbRender:1 ", 50]])  # idle and program time are not functions

    def test_log_keeps_runs_and_public_view(self):
        self.assertIsNone(self.perf.public()["last"])
        for i in range(3):
            self.perf.add(self.perf.summarize(self.probe(), at="2026-12-2%dT12:00:00" % i))
        p = self.perf.public()
        self.assertEqual(p["runs"], 3)
        self.assertEqual(p["last"]["at"], "2026-12-22T12:00:00")
        self.assertNotIn("ops", p["last"])
        with open(os.path.join(self.tmp, "log.json"), encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)), 3)

    def test_broken_log_reads_as_empty(self):
        with open(os.path.join(self.tmp, "log.json"), "w") as f:
            f.write("{not json")
        self.assertEqual(self.perf.read(), [])

    def test_probe_refuses_the_real_desk(self):
        with open(os.path.join(DESK, "perf_probe.mjs"), encoding="utf-8") as f:
            self.assertIn(":4747", f.read())


class PageGuards(unittest.TestCase):
    """The three fixes stay in the page."""
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(DESK, "index.html"), encoding="utf-8") as f:
            cls.page = f.read()

    def test_sentence_index_not_keyed_on_board(self):
        deps = re.search(r"const sentDeps=\(\)=>\[(.*?)\];", self.page).group(1)
        self.assertNotIn("S.board", deps)
        self.assertIn("S.tasks", deps)
        self.assertIn("x.links.has(t)", self.page)

    def test_task_dropdowns_are_lazy(self):
        self.assertIn('data-tstatus="${esc(t.id)}" aria-label="Status"${o.attr}>${o.one}', self.page)
        self.assertIn("function fillOpts(", self.page)

    def test_no_favicon_canvas_in_app_window(self):
        body = self.page[self.page.index("function updateBadges(){"):self.page.index("function drawFavicon(")]
        self.assertIn("deskWindow", body)


if __name__ == "__main__":
    unittest.main()
