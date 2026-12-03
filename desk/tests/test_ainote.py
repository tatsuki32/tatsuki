"""AI notebook: conversations -> articles in Rhizome Box's AI project. No real Claude, no real Rhizome Box."""
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def line(**d):
    return json.dumps(d, ensure_ascii=False) + "\n"


def iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(ts))


class AinoteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["AINOTE_DIR"] = os.path.join(self.tmp, "data")
        os.environ["AINOTE_PROJECTS"] = os.path.join(self.tmp, "projects")
        import importlib
        import ainote
        self.m = importlib.reload(ainote)
        self.pages = {}

        def rb(method, path, body=None):
            if method == "GET" and "/titles" in path:
                return 200, {"titles": [{"title": t} for t in self.pages]}
            if method == "GET":
                import urllib.parse
                t = urllib.parse.parse_qs(path.split("?", 1)[1])["title"][0]
                assert "project=ai" in path
                p = self.pages.get(t)
                return (200, {"page": p}) if p else (404, {"error": "not_found"})
            assert body["project"] == "ai"
            old = self.pages.get(body["title"])
            if old and body.get("baseRev") != old["rev"]:
                return 409, {"error": "conflict"}
            p = {"title": body["title"], "lines": body["lines"], "rev": (old["rev"] + 1) if old else 1}
            self.pages[body["title"]] = p
            return 200, {"page": p}
        self.m._rb = rb
        self.asked = []

        def ask(text):
            self.asked.append(text)
            return {"title": "Rhizome Box に漫画の頁を設く", "kind": "tool", "conclusion": "六つの作を選んだのである。",
                    "did": ["ゆえよし（理由）を添えた"], "made": ["desk/ainote.py"], "learned": ["鍵は sk-ant-abcdefghijk を使う", "Esperanto は言の葉（ことば）だ"],
                    "left": [], "tools": ["AI notebook"], "terms": ["Esperanto"]}, 0.05
        self.m._ask = ask

    def session(self, name, msgs, hours_ago=5, scheduled=False, cwd="/Users/x/TatsukiDesk"):
        d = os.path.join(self.tmp, "projects", "-Users-x")
        os.makedirs(d, exist_ok=True)
        t = time.time() - hours_ago * 3600
        with open(os.path.join(d, name + ".jsonl"), "w") as f:
            for i, m in enumerate(msgs):
                c = ("<scheduled-task name='x'>" + m) if scheduled and i == 0 else m
                f.write(line(type="user", timestamp=iso(t + i * 60), cwd=cwd, message={"role": "user", "content": c}))
                f.write(line(type="assistant", timestamp=iso(t + i * 60 + 30), message={"content": [
                    {"type": "text", "text": "わかった。mail me at a@b.com"},
                    {"type": "tool_use", "name": "Edit", "input": {"file_path": "/Users/x/TatsukiDesk/desk/ainote.py"}},
                    {"type": "tool_use", "name": "Bash", "input": {"command": 'git commit -q -m "AI の書庫を作る"'}}]}))
                f.write(line(type="user", timestamp=iso(t + i * 60 + 40), message={"content": [{"type": "tool_result", "content": "SECRET OUTPUT"}]}))

    def test_choose_and_write(self):
        self.session("aaaa1111", ["漫画を選んで", "Rhizome Box に入れて"])
        self.session("bbbb2222", ["one message only"])
        self.session("cccc3333", ["run the morning task", "again"], scheduled=True)
        self.session("dddd4444", ["still going", "yes"], hours_ago=0.5)
        self.assertEqual([s["id"] for _, s in self.m.plan()], ["aaaa1111"])
        out = self.m.run()
        self.assertEqual(out["wrote"], 1)
        sent = self.asked[0]
        self.assertIn("本人: 漫画を選んで", sent)
        self.assertNotIn("SECRET OUTPUT", sent, "tool output is never sent")
        self.assertNotIn("a@b.com", sent)
        self.assertIn("desk/ainote.py", sent)
        self.assertIn("AI の書庫を作る", sent)
        art = self.pages["Rhizome Box に漫画の頁を設く"]["lines"]
        body = "\n".join(art)
        self.assertNotIn("である", body)
        self.assertIn("六つの作を選んだのだ。", body)
        self.assertNotIn("sk-ant-", body)
        self.assertIn("`claude --resume aaaa1111`", body)
        self.assertIn("フォルダ `/Users/x/TatsukiDesk`", body)
        # the Desk's pages
        day = [t for t in self.pages if t.startswith("日録 ")][0]
        self.assertIn(" [Rhizome Box に漫画の頁を設く]", self.pages[day]["lines"])
        self.assertIn(" [AI notebook] ← [Rhizome Box に漫画の頁を設く]", self.pages["作った道具"]["lines"])
        self.assertIn("AI の書庫", self.pages)
        # written once: nothing waits now
        self.assertEqual(self.m.plan(), [])

    def test_owner_lines_stay_and_titles_do_not_clash(self):
        self.pages["作った道具"] = {"title": "作った道具", "lines": ["作った道具", "my own line"], "rev": 3}
        self.pages["Rhizome Box に漫画の頁を設く"] = {"title": "x", "lines": ["x"], "rev": 1}
        self.session("aaaa1111", ["a", "b"])
        self.m.run()
        tools = self.pages["作った道具"]["lines"]
        self.assertEqual(tools[:2], ["作った道具", "my own line"])
        self.assertIn(self.m.MARK, tools)
        self.assertIn("Rhizome Box に漫画の頁を設く（2）", self.pages)

    def test_money_stops(self):
        os.makedirs(os.environ["AINOTE_DIR"], exist_ok=True)
        with open(os.path.join(os.environ["AINOTE_DIR"], "settings.json"), "w") as f:
            json.dump({"cap": 0.01, "backfillCap": 0.0}, f)
        self.session("aaaa1111", ["a", "b"])
        self.assertEqual(self.m.run()["wrote"], 0)

    def test_link_known(self):
        self.assertEqual(self.m.link_known("Esperanto を学ぶ [Esperanto]", ["Esperanto"]), "Esperanto を学ぶ [Esperanto]")
        self.assertEqual(self.m.link_known("今日は Reader で Esperanto", ["Esperanto", "Reader"]), "今日は [Reader] で [Esperanto]")
        self.assertEqual(self.m.link_known("`Reader` だけ", ["Reader"]), "`Reader` だけ")


if __name__ == "__main__":
    unittest.main()
