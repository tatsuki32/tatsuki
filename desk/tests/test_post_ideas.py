"""Tafer ideas (desk/post_ideas.py). Run: python3 -m unittest desk.tests.test_post_ideas"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


class IdeasTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        import posts
        posts.DATA = self.tmp
        import post_ideas
        self.pi = post_ideas
        self.posts = posts

    def test_add_patch_delete(self):
        code, x = self.pi.add({"title": "A test idea", "hook": "First line"})
        self.assertEqual(code, 200)
        self.assertEqual(x["status"], "idea")
        self.assertEqual(self.pi.add({"title": " "})[0], 400)
        code, y = self.pi.patch(x["id"], {"status": "shot", "scriptUrl": "javascript:alert(1)"})
        self.assertEqual((y["status"], y["scriptUrl"]), ("shot", ""))
        self.pi.patch(x["id"], {"deleted": True})
        self.assertEqual(self.pi.view()["items"], [])
        with open(self.posts.dp("ideas.json"), encoding="utf-8") as f:
            self.assertTrue(json.load(f)[x["id"]]["deleted"])

    def test_import_once_and_status_from_post(self):
        rows = [{"no": 1, "title": "One"}, {"no": 2, "title": "Two", "status": "editing", "postId": "p-20261208-abcdef"}]
        self.assertEqual(self.pi.import_rows(rows), 2)
        self.assertEqual(self.pi.import_rows(rows), 0)
        self.posts._write(self.posts.dp("posts.json"), {"p-20261208-abcdef": {"id": "p-20261208-abcdef", "queue": {"x": {"status": "waiting"}}}})
        two = [x for x in self.pi.view()["items"] if x["no"] == 2][0]
        self.assertEqual(two["status"], "queued")
        self.posts._write(self.posts.dp("posts.json"), {"p-20261208-abcdef": {"id": "p-20261208-abcdef", "queue": {}}})
        two = [x for x in self.pi.view()["items"] if x["no"] == 2][0]
        self.assertEqual(two["status"], "queued")  # only forward
        self.posts._write(self.posts.dp("posts.json"), {"p-20261208-abcdef": {"id": "p-20261208-abcdef", "posted": {"x": True}}})
        self.assertEqual([x for x in self.pi.view()["items"] if x["no"] == 2][0]["status"], "posted")


if __name__ == "__main__":
    unittest.main()
