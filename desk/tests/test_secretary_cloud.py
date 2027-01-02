"""The one release: the tables first, once, and a stop after five tries. Nothing is really deployed here."""
import os
import tempfile
import unittest

from desk import secretary_cloud as c


class Release(unittest.TestCase):
    def setUp(self):
        os.environ["SECRETARY_DIR"] = tempfile.mkdtemp()
        self._release, c.RELEASE = c.RELEASE, ("test", "migrations/test.sql")

    def tearDown(self):
        os.environ.pop("SECRETARY_DIR", None)
        c.RELEASE = self._release

    def test_tables_then_worker_then_never_again(self):
        ran = []
        st = c.release(run=lambda a: (ran.append(a[0]), (0, ""))[1], now=1)
        self.assertEqual((ran, st["ok"]), (["d1", "deploy"], True))
        self.assertFalse(c.due(now=10**10))

    def test_a_release_without_tables_only_deploys(self):
        c.RELEASE, ran = ("test2", ""), []
        self.assertTrue(c.release(run=lambda a: (ran.append(a[0]), (0, ""))[1], now=1)["ok"])
        self.assertEqual(ran, ["deploy"])

    def test_an_earlier_release_does_not_block_the_next(self):
        c._save({"release": "older", "tries": 1, "at": 1, "ok": True, "error": ""})
        self.assertTrue(c.due(now=2))

    def test_no_worker_without_its_tables_and_five_tries_at_most(self):
        ran, now = [], 0
        for _ in range(8):
            now += 4000
            if c.due(now):
                c.release(run=lambda a: (ran.append(a[0]), (1, "no login"))[1], now=now)
                self.assertFalse(c.due(now + 60))
        self.assertEqual(ran, ["d1"] * 5)
        self.assertEqual(c.state()["error"], "no login")

    def test_a_test_server_never_deploys(self):
        self.assertIsNone(c.tick())


if __name__ == "__main__":
    unittest.main()
