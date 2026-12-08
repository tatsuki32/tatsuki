"""Post Queue (#queue): moving a waiting post and trying a failed one again. go.tany.im is replaced by a fake."""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ["DESK_POSTS_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import posts  # noqa: E402


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.pid = "p-20261208-abc123"
        posts._save({"id": self.pid, "createdAt": 1, "memo": "m", "photos": [], "targets": ["x"],
                     "drafts": {"x": {"text": "hello"}},
                     "queue": {"x": {"id": "q-0000000000000001", "at": 1, "status": "waiting", "link": "", "error": ""}}})

    def test_move_updates_time(self):
        at = int(time.time() * 1000) + 3600000
        with mock.patch.object(posts.golinks, "queue_do") as do:
            code, v = posts.move_queued(self.pid, "x", at)
        self.assertEqual(code, 200)
        do.assert_called_once_with("q-0000000000000001", "move", {"at": at})
        self.assertEqual(posts.get(self.pid)["queue"]["x"]["at"], at)

    def test_move_refuses_the_past(self):
        with mock.patch.object(posts.golinks, "queue_do") as do:
            code, _ = posts.move_queued(self.pid, "x", 1000)
        self.assertEqual(code, 400)
        do.assert_not_called()

    def test_retry_only_failed(self):
        code, _ = posts.retry(self.pid, "x")
        self.assertEqual(code, 400)

    def test_retry_requeues_failed(self):
        p = posts.get(self.pid)
        p["queue"]["x"]["status"] = "failed"
        posts._save(p)
        with mock.patch.object(posts, "approve", return_value=(200, {})) as ap:
            code, _ = posts.retry(self.pid, "x")
        self.assertEqual(code, 200)
        self.assertNotIn("x", posts.get(self.pid)["queue"])
        rec = ap.call_args[0][1]
        self.assertEqual(rec["when"], "at")
        self.assertGreater(rec["at"], time.time() * 1000)

    def test_regen_all_places(self):
        with mock.patch.object(posts, "_start") as st:
            code, _ = posts.regen(self.pid, {"target": "*", "hint": "shorter"})
        self.assertEqual(code, 200)
        st.assert_called_once_with(self.pid, None, "shorter")

    def test_hint_keeps_the_rest(self):
        t = {"id": "x", "kind": "post", "fixedTags": ""}
        with mock.patch.object(posts, "full_text", return_value="hello"):
            out = posts._current_for_hint(posts.get(self.pid), [t])
        self.assertIn("hello", out)
        self.assertIn("Change only what the person asked", out)

    def test_first_one_then_the_rest(self):
        with mock.patch.object(posts, "_start") as st:
            code, v = posts.create({"memo": "a day at the cafe", "targets": ["x", "ig-en-post", "threads-en"]})
        self.assertEqual(code, 200)
        self.assertEqual(v["first"], "ig-en-post")
        st.assert_called_once_with(v["id"], "ig-en-post")
        p = posts.get(v["id"])
        p["drafts"]["ig-en-post"] = {"text": "approved words", "hashtags": []}
        posts._save(p)
        with mock.patch.object(posts, "_start") as st:
            code, _ = posts.rest_from_first(v["id"], {"hint": "X shorter"})
        self.assertEqual(code, 200)
        st.assert_called_once_with(v["id"], ["x", "threads-en"], "X shorter")
        ts = [posts.target("x")]
        self.assertIn("approved words", posts._from_first(posts.get(v["id"]), ts))

    def test_rest_needs_the_first_draft(self):
        with mock.patch.object(posts, "_start"):
            _, v = posts.create({"memo": "m", "targets": ["x", "ig-en-post"]})
        self.assertEqual(posts.rest_from_first(v["id"], {})[0], 400)


if __name__ == "__main__":
    unittest.main()
