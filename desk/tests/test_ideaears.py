"""Idea Ears (desk/ideaears.py): words heard -> ideas -> research and mocks -> notify -> Build in its own talk.
A scripted Claude, no microphone, no Terminal (IDEAEARS_FAKE=1). Run: python3 -m unittest desk.tests.test_ideaears"""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))


class IdeaEars(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["IDEAEARS_FAKE"] = "1"
        os.environ["IDEAEARS_DIR"] = os.path.join(self.tmp, "ie")
        os.environ["CHAMPON_DIR"] = os.path.join(self.tmp, "ch")
        import importlib
        import ideaears
        self.m = importlib.reload(ideaears)
        self.m.night = lambda now=None: False

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        for k in ("IDEAEARS_FAKE", "IDEAEARS_DIR", "CHAMPON_DIR"):
            os.environ.pop(k, None)

    def log(self):
        p = os.path.join(self.m.DIR, "log.jsonl")
        if not os.path.exists(p):
            return []
        with open(p) as f:
            return [json.loads(x) for x in f]

    def test_only_real_quotes_become_ideas(self):
        got = self.m.heard("今日は暑い。録音から日報を作る道具を作りたい。あとは寝る。", src="typed")
        self.assertEqual(len(got), 1)
        self.assertIn("日報", got[0]["quote"])
        self.assertEqual(self.m.heard("何も作らない日だった。", src="typed"), [])

    def test_pipeline_draws_mocks_and_notifies_once(self):
        self.m.heard("家計簿を自動でまとめるやつを作りたい", src="typed")
        self.m.work()
        x = self.m.ideas()[0]
        self.assertEqual(x["status"], "ready")
        self.assertEqual([s["ok"] for s in x["screens"]], [True, True])
        self.assertTrue(x["systemOk"])
        self.assertTrue(os.path.exists(os.path.join(self.m.MOCKS, x["id"], "01.png")))
        self.assertEqual(self.m.mock_file(x["id"], "01.png") is not None, True)
        self.assertIsNone(self.m.mock_file(x["id"], "../ideas.json"))
        self.m.notify_pass()
        self.m.notify_pass()
        sent = [r for r in self.log() if r["kind"] == "notify"]
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["hash"], "heard/" + x["id"])       # a click opens this idea
        self.assertTrue(sent[0]["title"].startswith("💡 "))
        self.m.notify_pass(time.time() + 100)    # not answered: back after the others (here none), not within 5 minutes
        self.assertEqual(sum(1 for r in self.log() if r["kind"] == "notify"), 1)
        self.m.notify_pass(time.time() + 400)
        self.assertEqual(sum(1 for r in self.log() if r["kind"] == "notify"), 2)
        self.m.answer(x["id"], "skip")           # Not doing: never again
        self.m.notify_pass(time.time() + 5000)
        self.assertEqual(sum(1 for r in self.log() if r["kind"] == "notify"), 2)

    def test_cards_come_one_by_one_build_first(self):
        for t in ("日報を作りたい", "メモアプリを作りたい"):
            self.m.heard(t, src="typed")
        self.m.work()
        rows = self.m.ideas()
        rows[1].setdefault("research", {})["recommend"] = "build"
        rows[0].setdefault("research", {})["recommend"] = "park"
        self.m.save_ideas(rows)
        self.m.notify_pass()
        self.m.notify_pass()                     # the first card is still on screen: wait
        sent = [r for r in self.log() if r["kind"] == "notify"]
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["hash"], "heard/" + rows[1]["id"])   # Claude's "Build" first
        self.m.notify_pass(time.time() + 30)
        self.assertEqual(sum(1 for r in self.log() if r["kind"] == "notify"), 2)

    def test_build_opens_its_own_talk(self):
        self.m.heard("メモを自動で分類するのを作りたい", src="typed")
        self.m.work()
        iid = self.m.ideas()[0]["id"]
        out = self.m.build(iid)
        x = self.m.ideas()[0]
        self.assertEqual(x["status"], "building")
        self.assertEqual(x["talk"], out["talk"])
        term = [r for r in self.log() if r["kind"] == "terminal"]
        self.assertEqual(term[-1]["args"][:2], ["--session-id", out["talk"]])
        self.assertTrue(term[-1]["args"][2].startswith("/champon " + out["project"]))
        self.assertTrue(os.path.exists(os.path.join(self.m.CHAMPON, "projects", out["project"], "mocks", "01.png")))
        self.m.open_talk(iid)
        self.assertEqual(self.log()[-1]["args"], ["--resume", out["talk"]])

    def test_same_idea_again_is_added_to_it(self):
        self.m.heard("日報の道具を作りたい", src="typed")
        iid = self.m.ideas()[0]["id"]
        orig = self.m._fake
        self.m._fake = lambda s, u, sc: {"ideas": [{"title": "日報", "what": "続き", "quote": "日報はメールでも送りたい", "same": iid}]} if "PICK" in s else orig(s, u, sc)
        self.m.heard("それと日報はメールでも送りたいな", src="typed")
        rows = self.m.ideas()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["more"][0]["quote"], "日報はメールでも送りたい")

    def test_meetings_only_my_lines(self):
        t = "[00:00:01] Me: 議事録から請求書を作るのを作りたい\n[00:00:05] Them: 顧客管理を作りたい"
        self.assertEqual(self.m.mine(t), "[00:00:01] Me: 議事録から請求書を作るのを作りたい")
        self.assertIn("Them", self.m.mine("A: x\nThem: y") or "Them")
        os.makedirs(self.m.DIR, exist_ok=True)
        with open(os.path.join(self.m.DIR, "fake-meetings.json"), "w") as f:
            json.dump([["s1", "done", t]], f)
        self.m._meeting_pass()
        self.assertEqual([x["quote"] for x in self.m.ideas()], ["議事録から請求書を作るのを作りたい"])
        self.m._meeting_pass()   # read once only
        self.assertEqual(len(self.m.ideas()), 1)

    def test_listening_hour_and_night(self):
        L = self.m.start(minutes=60)
        self.assertTrue(self.m.listening())
        self.assertEqual(L["until"] - L["since"], 3600)
        self.m.tick(L["until"] + 1)
        time.sleep(0.3)
        self.assertIsNone(self.m.listening())
        self.m.night = lambda now=None: True
        with self.assertRaises(self.m.Stop):
            self.m.start()

    def test_chunk_text_is_heard(self):
        L = self.m.start(minutes=60)
        folder = os.path.join(self.m.SESS, L["id"])
        with open(os.path.join(folder, "audio.pcm"), "wb") as f:
            f.write(b"\0" * (32000 * 10))
        with open(os.path.join(folder, "audio.pcm.fake.txt"), "w") as f:
            f.write("写真を自動で並べる道具を作りたい")
        self.m._hear_chunk(self.m.listening(), final=True)
        self.assertEqual(len(self.m.ideas()), 1)
        self.assertTrue(os.path.exists(os.path.join(folder, "transcript.txt")))

    def _pcm(self, parts):
        """parts: [(seconds, amplitude)] -> a file of a square-ish tone at that loudness."""
        import array
        a = array.array("h")
        for sec, amp in parts:
            a.extend(([amp, -amp] * 8000) * int(sec) if amp else [0] * (16000 * int(sec)))
        p = os.path.join(self.tmp, "t.pcm")
        with open(p, "wb") as f:
            f.write(a.tobytes())
        return p

    def test_quiet_tail_counts_pause_and_ignores_a_cough(self):
        self.assertEqual(self.m.quiet_tail(self._pcm([(30, 3000), (25, 0)])), 25.0)
        self.assertEqual(self.m.quiet_tail(self._pcm([(40, 3000), (2, 0)])), 2.0)       # still talking
        import array
        p = self._pcm([(20, 3000), (30, 20)])
        a = array.array("h", open(p, "rb").read())
        for i in range(len(a) - 16000 * 10, len(a) - 16000 * 10 + 3200):   # a 0.2 s knock in the quiet
            a[i] = 4000 if i % 2 else -4000
        open(p, "wb").write(a.tobytes())
        self.assertGreaterEqual(self.m.quiet_tail(p), 29.0)

    def test_waits_while_he_talks_then_reads_at_a_pause(self):
        L = self.m.start(minutes=60)
        folder = os.path.join(self.m.SESS, L["id"])
        pcm = os.path.join(folder, "audio.pcm")
        with open(os.path.join(folder, "audio.pcm.fake.txt"), "w") as f:
            f.write("Desk を軽くしてほしい。あと日報の道具を作りたい")
        os.replace(self._pcm([(200, 3000)]), pcm)               # over 3 minutes, still talking
        self.m._hear_chunk(self.m.listening())
        self.assertEqual(self.m.ideas(), [])
        os.replace(self._pcm([(185, 3000), (22, 0)]), pcm)     # now a 22-second pause
        self.m._hear_chunk(self.m.listening())
        self.assertEqual(len(self.m.ideas()), 1)


    def test_wrap_up_makes_doc_and_one_mail(self):
        L = self.m.start(minutes=60)
        folder = os.path.join(self.m.SESS, L["id"])
        with open(os.path.join(folder, "transcript.txt"), "w") as f:
            f.write("Desk を軽くしてほしい。")
        w = self.m.wrap_up(L["id"])
        self.assertTrue(w["mailed"])
        self.assertIn("docs.google.com", w["doc"]["url"])
        self.m.wrap_up(L["id"])                                   # done once
        self.assertEqual(sum(1 for r in self.log() if r["kind"] == "mail"), 1)

if __name__ == "__main__":
    unittest.main()
