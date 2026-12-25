"""python3 champon/tests/test_champon.py   (no network, no keychain, a throwaway folder)"""
import io
import os
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import champon as c  # noqa: E402

KEY = "sk-" + "a" * 30


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        for p in (mock.patch.object(c, "BASE", t.name), mock.patch.object(c, "banned", lambda: ["Himitsu"]),
                  mock.patch.object(c, "key", lambda s: "k")):
            p.start()
            self.addCleanup(p.stop)

    def write(self, name, file, text):
        with open(os.path.join(c.folder(name), file), "w", encoding="utf-8") as f:
            f.write(text)


class Gate(Base):
    def ready(self):
        c.new("tool", "Tool")
        self.write("tool", "PLAN.md", "plan")
        self.write("tool", "README.md", "how")
        self.write("tool", "test_a.py", "import unittest\nclass T(unittest.TestCase):\n    def test(self): pass\n")
        c.approve("tool")
        m = c.load("tool")
        m["test"] = [sys.executable, "-m", "unittest"]
        c.put("tool", m)

    def ok(self):
        return all(ok for ok, _ in c.check("tool"))

    def test_passes_then_done(self):
        self.ready()
        self.assertTrue(self.ok())
        self.assertEqual(c.load("tool")["status"], "done")

    def test_new_takes_a_folder_idea_ears_made(self):
        os.makedirs(os.path.join(c.folder("idea"), "mocks"))
        self.write("idea", "IDEA.md", "idea")
        c.new("idea", "Idea")
        self.assertEqual(c.load("idea")["title"], "Idea")
        with self.assertRaises(c.Stop):
            c.new("idea", "Again")

    def test_changed_plan_needs_a_new_ok(self):
        self.ready()
        self.write("tool", "PLAN.md", "a bigger plan")
        self.assertFalse(self.ok())

    def test_failing_missing_and_empty_tests(self):
        self.ready()
        self.write("tool", "test_a.py", "import unittest\nclass T(unittest.TestCase):\n    def test(self): self.fail()\n")
        self.assertFalse(self.ok())
        os.remove(os.path.join(c.folder("tool"), "test_a.py"))
        self.assertFalse(self.ok())
        m = c.load("tool")
        m["test"] = []
        c.put("tool", m)
        self.assertFalse(self.ok())

    def test_secret_in_a_file(self):
        self.ready()
        self.write("tool", ".env", "X=" + KEY)
        self.assertFalse(self.ok())

    def test_names_and_no_plan(self):
        for bad in ("../x", "A", "", "-a", "a/b"):
            with self.assertRaises(c.Stop):
                c.new(bad, "t")
        c.new("empty", "t")
        with self.assertRaises(c.Stop):
            c.approve("empty")
        with self.assertRaises(c.Stop):
            c.new("empty", "t")


class Outside(Base):
    def test_client_project_sends_nothing(self):
        c.new("shop", "Shop", client=True)
        self.write("shop", "PLAN.md", "plan")
        with mock.patch.object(c, "_post") as post:
            self.assertIn("nothing was sent", c.review("shop", "plan"))
            m = c.load("shop")
            del m["client"]
            c.put("shop", m)
            self.assertIn("nothing was sent", c.review("shop", "plan"))
        post.assert_not_called()

    def test_scrub(self):
        t = c.scrub("mail a.b@example.com\ntel +84 90 123 4567 / 090-1234-5678\nkey %s\nHimitsu came\n2026-12-21 is fine" % KEY)
        for gone in ("example.com", "4567", "5678", KEY, "Himitsu"):
            self.assertNotIn(gone, t)
        self.assertIn("2026-12-21 is fine", t)

    def test_private_key_block(self):
        def edge(word, kind="", tail=""):  # made from pieces, so the commit hook does not take this test for a real key
            return "-----%s %sPRIVATE %s%s-----" % (word, kind, "KEY", tail)
        t = c.scrub("\n".join(["a", edge("BEGIN", "RSA "), "MIIEabc", "xyz", edge("END", "RSA "), "b", edge("BEGIN", "PGP ", " BLOCK"), "pgpbody", edge("END", "PGP ", " BLOCK"), edge("BEGIN"), "cut off"]))
        for gone in ("MIIEabc", "xyz", "pgpbody", "cut off"):
            self.assertNotIn(gone, t)
        self.assertTrue(t.startswith("a") and "\nb\n" in t)

    def test_nested_env_never_leaves(self):
        c.new("tool", "Tool")
        self.write("tool", "main.py", "print(1)")
        os.makedirs(os.path.join(c.folder("tool"), "backend"))
        self.write("tool", "backend/.env", "GREETING=bonjour")
        self.assertNotIn("bonjour", c.material("tool", "code")[0])

    def test_unquoted_secrets_stop_the_review(self):
        c.new("tool", "Tool")
        for file, line in (("a.yml", "password: hunter2hunter2"), ("b.sh", "export API_KEY=abcd1234efgh"), (".env", "DB_PASSWORD=correcthorse"),
                           ("d.yml", "password: $a,b;c(d)efgh"), (".env", "SECRET=${A}tail-of-it"), (".env", "PASSWORD='ab, cd; ef gh'"), ("e.toml", "token = <x>realvalue"),
                           ("f.sh", "TOKEN=${TOKEN:-literal-value}"), ("g.sh", "TOKEN=$(echo literal-value)"),
                           ("h.sh", "TOKEN=$(security find-generic-password -s x -w || echo literal-value)"), ("i.sh", "TOKEN=$(security x; echo literal-value)"), ("c.py", "k = '%s'" % KEY)):
            self.write("tool", file, line)
            with mock.patch.object(c, "_post") as post, self.assertRaises(c.Stop):
                c.review("tool", "code")
            post.assert_not_called()
            os.remove(os.path.join(c.folder("tool"), file))
        self.write("tool", "ok.sh", "API_KEY=$FROM_KEYCHAIN\nTOKEN=${TOKEN_VALUE}\nSECRET=$(security find-generic-password -s x -w)\nPASSWORD=<your-password>")
        self.write("tool", "ok.py", "token = os.environ['TOKEN_VALUE']")
        self.assertEqual(c.secrets("tool"), [])
        self.assertIn("os.environ", c.material("tool", "code")[0])  # ordinary code still reaches the reviewer

    def test_readme_password_and_private_file_name(self):
        c.new("tool", "Tool")
        self.write("tool", "README.md", "Start it\npassword: hunter2hunter2")
        self.write("tool", "Himitsu.py", "print(1)")
        sent = []
        with mock.patch.object(c, "_post", lambda url, body, headers: sent.append(str(body)) or {}):
            c.review("tool", "code")
        self.assertTrue(sent)
        self.assertIn("Start it", sent[0])
        for gone in ("hunter2", "Himitsu"):
            self.assertNotIn(gone, "".join(sent))

    def test_key_in_the_plan_sends_nothing(self):
        c.new("tool", "Tool")
        self.write("tool", "PLAN.md", "use " + KEY)
        with mock.patch.object(c, "_post") as post, self.assertRaises(c.Stop):
            c.review("tool", "plan")
        post.assert_not_called()

    def test_answers_and_fallback(self):
        c.new("tool", "Tool")
        self.write("tool", "PLAN.md", "plan")
        seen = []

        def post(url, body, headers):
            seen.append(body.get("model") or url)
            if len(seen) == 1:
                raise urllib.error.HTTPError(url, 503, "busy", {}, io.BytesIO())
            if "model" in body:
                return {"choices": [{"message": {"content": "too big"}}]}
            return {"candidates": [{"content": {"parts": [{"text": "hidden", "thought": True}, {"text": "fine"}]}}]}
        with mock.patch.object(c, "_post", post):
            out = c.review("tool", "plan")
        self.assertIn("fine", out)
        self.assertNotIn("hidden", out)
        self.assertEqual(len(seen), 4)  # gemini twice (busy, then the next model), openrouter two opinions
        self.assertTrue(all(m.endswith(":free") for m in seen[2:]))

    def test_never_a_paid_model(self):
        self.assertTrue(all(m.endswith(":free") for m in c.OPENROUTER))
        with self.assertRaises(c.Stop):
            c.ask_openrouter("k", "x-ai/grok-4.7", "hi")


class Heard(unittest.TestCase):
    def test_only_real_quotes(self):
        text = "[00:01] 予約の 一覧を作りたい\n[00:05] ok"
        got = c.pick_ideas(text, [{"title": "a", "what": "b", "quote": "予約の一覧を作りたい"}, {"title": "x", "what": "y", "quote": "言っていない"}, {"title": "z", "what": "", "quote": ""}])
        self.assertEqual([x["title"] for x in got], ["a"])


if __name__ == "__main__":
    unittest.main()
