"""python3 -m unittest desk.tests.test_teamboard   (a scripted team, a throwaway folder, no network)"""
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import claude_max  # noqa: E402
import teamboard as tb  # noqa: E402


def read(p):
    with open(p) as f:
        return f.read()


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = t.name
        for p in (mock.patch.object(tb, "DIR", t.name + "/board"), mock.patch.object(tb.champon, "BASE", t.name + "/champon"), mock.patch.object(tb, "FAKE", True)):
            p.start()
            self.addCleanup(p.stop)

    def drain(self, n=60):
        for _ in range(n):
            if not tb.run_one():
                return
        self.fail("the team never stopped")

    def planned(self, jobs, **kw):
        g = tb.create("Do it", **kw)
        _, kind, _, tok = tb.take()
        self.assertEqual(kind, "plan")
        tb.give(g["id"], "plan", None, tok, {"title": "T", "say": "s", "jobs": jobs})
        return g["id"]


def job(i, role="pricing", **kw):
    return dict({"id": i, "role": role, "title": "Job " + i, "ask": "a", "why": "w", "needs": []}, **kw)


class Flow(Base):
    def test_from_request_to_answer(self):
        g = tb.create("Plan a market day")
        self.drain()
        g = tb.full(tb.load(g["id"]))
        self.assertEqual(g["state"], "done")
        self.assertIn("30 cups", g["answer"]["body"])
        self.assertEqual({j["state"] for j in g["jobs"]}, {"done"})
        asked = [j for j in g["jobs"] if j["byAgent"]]
        self.assertEqual(len(asked), 1)
        self.assertEqual([t["by"] for t in asked[0]["trail"]], ["Pricing helper", "Planner", "You"])
        for j in g["jobs"]:  # every job leads back to the person
            self.assertEqual(j["trail"][-1]["by"], "You")
        self.assertEqual([j["redo"] for j in g["jobs"] if j["id"] == "j1"], [1])
        self.assertEqual(g["stats"]["byAgents"], 1)
        self.assertTrue(any(p["unclear"] == ["MOQ"] for p in g["posts"]))
        self.assertLessEqual(g["stats"]["runs"], tb.LIMITS["runs"])

    def test_one_job_one_agent_even_with_many_threads(self):
        self.planned([job("a"), job("b"), job("c")])
        got = []
        ts = [threading.Thread(target=lambda: got.append(tb.take())) for _ in range(12)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        got = [x[2] for x in got if x]
        self.assertEqual(sorted(got), ["j1", "j2"])  # two at a time, never the same one

    def test_a_job_waits_for_what_it_needs_and_sees_only_that(self):
        gid = self.planned([job("a"), job("b"), job("c", needs=["a"])])
        _, _, a, ta = tb.take()
        _, _, b, t2 = tb.take()
        self.assertIsNone(tb.take())
        out = {"say": "s", "evidence": [], "unsure": "", "asks": [], "wait": False}
        tb.give(gid, "job", a, ta, dict(out, result="RESULT-A"))
        tb.give(gid, "job", b, t2, dict(out, result="RESULT-B"))
        g, _, c, _ = tb.take()
        self.assertEqual(c, "j3")
        msg = tb.prompt(tb.load(gid), "job", "j3")[1]
        self.assertIn("RESULT-A", msg)
        self.assertNotIn("RESULT-B", msg)

    def test_second_goal_waits(self):
        a, b = tb.create("One"), tb.create("Two")
        self.assertEqual(tb.take()[0]["id"], a["id"])
        self.assertIsNone(tb.take())
        self.assertTrue(tb.full(tb.load(b["id"]))["queued"])


class Limits(Base):
    def test_too_many_too_deep_twice_and_unknown_are_refused(self):
        gid = self.planned([job("a"), job("x", role="nobody"), job("a")])
        g = tb.load(gid)
        self.assertEqual(len(g["jobs"]), 1)
        self.assertEqual(sum(p["kind"] == "refused" for p in g["posts"]), 2)
        up = g["jobs"][0]
        for i in range(tb.LIMITS["depth"]):
            up = tb.add_job(g, job("d%d" % i), up)
            self.assertTrue(up)
        self.assertIsNone(tb.add_job(g, job("deep"), up))
        for i in range(20):
            tb.add_job(g, job("m%d" % i))
        self.assertEqual(len(g["jobs"]), tb.LIMITS["jobs"])

    def test_run_limit_still_gives_an_answer(self):
        gid = self.planned([job("a"), job("b", needs=["a"])])
        _, k, j, t = tb.take()
        tb.give(gid, k, j, t, {"say": "s", "result": "r", "evidence": [], "unsure": "", "asks": [], "wait": False})
        g = tb.load(gid)
        g["runs"] = tb.LIMITS["runs"] - 2
        tb.save(g)
        self.drain()
        g = tb.load(gid)
        self.assertEqual((g["state"], g["jobs"][1]["state"]), ("done", "skipped"))
        self.assertLessEqual(g["runs"], tb.LIMITS["runs"])

    def test_agents_that_always_ask_come_to_an_end(self):
        n = [0]

        def greedy(g, kind, jid, token):
            out = tb.__dict__["_real_fake"](g, kind, jid, token)
            if kind == "job":
                n[0] += 1
                out.update(asks=[job("q%d" % n[0]), job("r%d" % n[0])], wait=True)
            if kind == "check":
                out["problems"] = [{"job": j["id"], "what": "again"} for j in g["jobs"]]
            return out
        with mock.patch.object(tb, "_real_fake", tb.run_fake, create=True), mock.patch.object(tb, "run_fake", greedy):
            gid = tb.create("Go wild")["id"]
            self.drain()
        g = tb.load(gid)
        self.assertEqual(g["state"], "done")
        self.assertLessEqual(g["runs"], tb.LIMITS["runs"])


class StopIt(Base):
    def fake_cli(self, body):
        p = os.path.join(self.tmp, "claude")
        with open(p, "w") as f:
            f.write("#!/bin/sh\n" + body)
        os.chmod(p, 0o755)
        return mock.patch.dict(os.environ, {"DESK_CLAUDE_BIN": p})

    def test_stop_ends_the_process_and_its_children(self):
        pidfile = os.path.join(self.tmp, "pid")
        with self.fake_cli("sleep 60 &\necho $! > %s\nwait\n" % pidfile), mock.patch.object(tb, "FAKE", False), mock.patch.object(tb, "tell"):
            gid = tb.create("Slow")["id"]
            t = threading.Thread(target=tb.run_one)
            t.start()
            for _ in range(100):
                if os.path.exists(pidfile) and read(pidfile).strip():
                    break
                time.sleep(0.05)
            tb.stop(gid)
            t.join(5)
            self.assertFalse(t.is_alive())
        time.sleep(0.2)
        with self.assertRaises(OSError):
            os.kill(int(read(pidfile)), 0)
        g = tb.load(gid)
        self.assertEqual((g["state"], g["runs"]), ("stopped", 0))
        self.assertIsNone(tb.take())

    def test_late_result_after_stop_and_go_on_is_thrown_away(self):
        gid = self.planned([job("a")])
        _, k, j, t = tb.take()
        tb.stop(gid)
        tb.resume(gid)
        self.assertFalse(tb.give(gid, k, j, t, {"result": "late"}))
        self.assertEqual(tb.take()[2], "j1")

    def test_a_restart_puts_the_job_back(self):
        self.planned([job("a")])
        tb.take()
        self.assertIsNone(tb.take())
        with mock.patch.object(tb, "BOOT", "another"):
            self.assertEqual(tb.take()[2], "j1")

    def test_only_web_search_and_sources_are_checked(self):
        body = r'''echo "$@" > %s/args
cat > /dev/null
echo '{"type":"user","message":{"content":"found https://a.example/x here"}}'
echo '{"type":"result","subtype":"success","structured_output":{"say":"s","result":"r","evidence":["https://a.example/x","https://b.example/y","javascript:alert(1)"],"unsure":"","asks":[],"wait":false}}'
''' % self.tmp
        gid = self.planned([job("a")])
        with self.fake_cli(body), mock.patch.object(tb, "FAKE", False), mock.patch.object(tb, "tell"):
            tb.run_one()
        self.assertEqual(tb.load(gid)["jobs"][0]["evidence"], [{"url": "https://a.example/x", "seen": True}, {"url": "https://b.example/y", "seen": False}])
        args = read(self.tmp + "/args")
        self.assertIn("--tools WebSearch --", args)
        self.assertIn("--safe-mode", args)

    def test_sources_handed_on_by_a_needed_job_count_as_seen(self):
        body = """cat > /dev/null
echo '{"type":"result","subtype":"success","structured_output":{"say":"s","result":"r","evidence":["https://a.example/x","https://a.example/other"],"unsure":"","asks":[],"wait":false}}'
"""
        gid = self.planned([job("a"), job("b", needs=["a"])])
        _, k, j, t = tb.take()
        tb.give(gid, k, j, t, {"say": "s", "result": "r", "unsure": "", "asks": [], "wait": False,
                               "evidence": [{"url": "https://a.example/x", "seen": True}, {"url": "https://a.example/other", "seen": False}]})
        with self.fake_cli(body), mock.patch.object(tb, "FAKE", False), mock.patch.object(tb, "tell"):
            tb.run_one()
        self.assertEqual([e["seen"] for e in tb.load(gid)["jobs"][1]["evidence"]], [True, False])

    def test_busy_claude_waits_and_signed_out_says_so(self):
        gid = tb.create("x")["id"]
        with mock.patch.object(tb, "run_fake", side_effect=urllib.error.HTTPError("u", 429, "", {}, None)):
            tb.run_one()
        g = tb.load(gid)
        self.assertEqual((g["state"], g["runs"]), ("running", 0))
        self.assertIsNone(tb.take())
        g["retryAt"] = 0
        tb.save(g)
        with mock.patch.object(tb, "run_fake", side_effect=urllib.error.HTTPError("u", 401, "", {}, None)):
            tb.run_one()
        self.assertIn("not signed in", tb.load(gid)["error"])

    def test_nothing_finished_is_an_error_and_go_on_tries_again(self):
        gid = self.planned([job("a")])
        with mock.patch.object(tb, "run_fake", side_effect=ValueError):
            self.drain()
        self.assertEqual(tb.load(gid)["state"], "error")
        tb.resume(gid)
        self.drain()
        self.assertEqual(tb.load(gid)["state"], "done")


class Words(Base):
    def test_unclear(self):
        self.assertEqual(tb.unclear("JICAのPDFとMOQ、j3はrun_id待ち", "JICAに出す"), ["MOQ", "j3", "run_id"])
        self.assertEqual(tb.unclear("最小注文数（MOQ）は30。MOQは交渉できる"), [])
        self.assertEqual(len(tb.short("あ" * 500)), tb.SAY)

    def test_api(self):
        self.assertEqual(tb.handle("POST", [], {"ask": " "})[0], 400)
        self.assertEqual(tb.handle("POST", [], {"ask": "password: hunter2hunter2"})[0], 400)
        for bad in ("../../x", "g-000000000000", ""):
            self.assertEqual(tb.handle("GET", [bad], {})[0], 404)
        gid = tb.handle("POST", [], {"ask": "x", "roles": ["pricing", 3, "nobody"]})[1]["goal"]["id"]
        self.assertEqual(tb.load(gid)["roles"], ["pricing"])
        self.assertEqual(tb.handle("POST", [gid, "note"], {"text": "Only Saturday"})[0], 200)
        self.assertIn("Only Saturday", tb.prompt(tb.load(gid), "plan")[1])
        self.assertEqual(tb.handle("POST", [gid, "remove"], {})[0], 200)
        self.assertEqual(tb.handle("GET", [], {})[1]["goals"], [])


if __name__ == "__main__":
    unittest.main()
