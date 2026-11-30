"""python3 -m unittest desk.tests.test_glance_video (from the repo root).
Glance's video mode with fakes only: no camera, no screen, no Claude, no Gmail, no notification."""
import json
import math
import os
import random
import sys
import tempfile
import unittest
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import glance as gl  # noqa: E402
import glance_day as gd  # noqa: E402
import glance_track as gt  # noqa: E402

DISPLAY = {"x": 0, "y": 0, "w": 1440, "h": 900, "mmw": 300, "mmh": 190}


def at(hour, minute=0, day=23, sec=0):
    return int(datetime(2026, 11, day, hour, minute, sec).timestamp())


def frame(t, gx, gy, faces=1, yaw=0.0, eye=0.3, mouth=0.05, noise=0.0, rnd=None):
    """A camera row whose pupils sit where a gaze at (gx, gy) would put them (plus a little noise)."""
    n = (lambda: rnd.uniform(-noise, noise)) if rnd else (lambda: 0)
    lpx, lpy = 0.3 + 0.4 * gx + n(), 0.3 + 0.4 * gy + n()
    return [t, faces, 0.5, 0.5, 0.3, 0.4, yaw, 0.0, 0.0, lpx, lpy, lpx + 0.01, lpy, eye, eye, mouth]


def session(start, secs=120, clicks=(), look=None, calib=False, yaw_from=None, blink_every=None, noise=0.01):
    """A fake `track` result: 10 frames a second, the eyes on `look(t)` (default: the screen's centre)."""
    rnd = random.Random(7)
    cam, t = [], start
    while t < start + secs:
        gx, gy = look(t) if look else (0.5, 0.5)
        yaw = 0.8 if yaw_from and yaw_from[0] <= t < yaw_from[1] else 0.0
        eye = 0.05 if blink_every and int((t - start) * 10) % (blink_every * 10) == 0 else 0.3
        cam.append(frame(round(t, 2), gx, gy, yaw=yaw, eye=eye, noise=noise, rnd=rnd))
        t += 0.1
    cl = [[c[0], c[1] * DISPLAY["w"], c[2] * DISPLAY["h"]] for c in clicks]
    return {"ok": True, "start": start, "end": start + secs, "stop": "", "calib": calib, "display": DISPLAY, "cam": cam,
            "mouse": [], "clicks": cl, "screen": [], "front": [[start, "com.apple.Safari", "Safari"], [start + secs / 2, "com.google.Chrome", "Google Chrome"]],
            "counts": [[start + i, 2, 0, 1, 0.5] for i in range(int(secs))], "screens": [], "faces": [], "me": 0.2}


class Track(unittest.TestCase):
    def test_the_model_learns_from_clicks_and_finds_where_the_eyes_are(self):
        pts = [(0.1 + 0.8 * (i % 5) / 4, 0.1 + 0.8 * (i // 5) / 3) for i in range(20)]
        t0 = 1000.0
        clicks = [(t0 + 2 + i * 3, x, y) for i, (x, y) in enumerate(pts)]

        def look(t):
            for c in clicks:
                if c[0] - 1.0 <= t <= c[0] + 0.5:
                    return c[1], c[2]
            return 0.5, 0.5
        res = session(t0, secs=70, clicks=clicks, look=look)
        summary, samples, acc = gt.analyze(res, {})
        self.assertEqual(len(samples), 20)
        self.assertTrue(summary["gazed"])
        m = gt.fit(samples)
        px, py = gt.predict(m, samples[7]["f"])
        self.assertAlmostEqual(px, samples[7]["x"], delta=0.05)
        self.assertAlmostEqual(py, samples[7]["y"], delta=0.05)
        self.assertGreater(sum(summary["heat3"]), 0)

    def test_accuracy_is_measured_on_clicks_kept_out_of_learning(self):
        model = {}
        rnd = random.Random(3)
        for k in range(3):
            t0 = 1000.0 + k * 1000
            clicks = [(t0 + 2 + i * 2, rnd.random(), rnd.random()) for i in range(24)]

            def look(t, clicks=clicks):
                for c in clicks:
                    if c[0] - 1.0 <= t <= c[0] + 0.2:
                        return c[1], c[2]
                return 0.5, 0.5
            summary, samples, acc = gt.analyze(session(t0, secs=60, clicks=clicks, look=look), model)
            model = gt.remember(model, samples)
        self.assertIsNotNone(acc)
        self.assertEqual(acc["n"], 6)  # every 4th of 24
        self.assertLess(acc["cm"], 2.0)

    def test_a_turned_head_counts_as_looking_away(self):
        res = session(1000.0, secs=60, yaw_from=(1010, 1015))
        summary, _, _ = gt.analyze(res, {})
        self.assertEqual(summary["offN"], 1)
        self.assertAlmostEqual(summary["offS"], 5, delta=0.3)
        self.assertLess(summary["onShare"], 1)

    def test_blinks_and_minutes(self):
        res = session(1000.0, secs=120, blink_every=4)
        summary, _, _ = gt.analyze(res, {})
        self.assertAlmostEqual(summary["blinksPerMin"], 15, delta=1.5)
        self.assertEqual(len(summary["minutes"]), 2)
        self.assertEqual(summary["switches"], 1)
        self.assertEqual(summary["keys"], 240)

    def test_frames_with_two_faces_do_not_teach_the_model(self):
        res = session(1000.0, secs=10, clicks=[(1005, 0.5, 0.5)])
        for r in res["cam"]:
            r[1] = 2
        self.assertEqual(gt.click_samples(res), [])

    def test_learn_keeps_samples_and_accuracy_in_the_file(self):
        with tempfile.TemporaryDirectory() as d:
            clicks = [(1002 + i * 2, (i % 4) / 3, (i // 4) / 3) for i in range(16)]
            res = session(1000.0, secs=40, clicks=clicks, calib=True)
            gt.learn(d, res)
            st = gt.status(d)
            self.assertEqual(st["samples"], 16)
            self.assertGreater(st["calibAt"], 0)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tabs = os.path.join(self.tmp.name, "tabs")
        os.makedirs(self.tabs)
        for target, value in ((gl, "DIR"), (gl, "TABS"), (gl, "DATA")):
            p = mock.patch.object(target, value, {"DIR": os.path.join(self.tmp.name, "glance"), "TABS": self.tabs, "DATA": self.tmp.name}[value])
            p.start()
            self.addCleanup(p.stop)
        os.makedirs(gl.DIR)
        p = mock.patch.object(gl, "store", gd.Store(gl.DIR))
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(gl, "bg", lambda fn, *a: fn(*a))
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(gl, "app_version", lambda: gl.APP_VERSION)
        p.start()
        self.addCleanup(p.stop)
        gl.write_json("settings.json", {**gl.DEFAULTS, "mail": False})

    def minute_file(self, minute, secs):
        live = gl.act_dir()
        os.makedirs(live, exist_ok=True)
        with open(os.path.join(live, f"m-{minute}.json"), "w") as f:
            json.dump({"v": 3, "m": minute, "s": secs}, f)


class Day(Base):
    def test_minutes_fold_into_the_day_and_moves_away_from_work_are_counted(self):
        gl.store.write("apps.json", {"app:com.microsoft.VSCode": {"c": "work", "by": "me"}, "site:youtube.com": {"c": "not", "by": "me"}})
        with open(os.path.join(self.tabs, "2026-11-23.log"), "w") as f:
            f.write("chrome youtube.com\n")
        m = at(10, 0) // 60
        code = [{"t": i, "b": "com.microsoft.VSCode", "n": "Code", "w": "main.py", "k": 3, "c": 0, "s": 0, "d": 5, "i": 0} for i in range(40)]
        code[35]["nt"] = 1  # a notification just before the move
        yt = [{"t": i, "b": "com.google.Chrome", "n": "Google Chrome", "w": "Video", "k": 0, "c": 1, "s": 2, "d": 9, "i": 0} for i in range(40, 60)]
        self.minute_file(m, code + yt)
        pulls = gd.ingest(gl.store, gl.act_dir(), self.tabs, {}, now=at(10, 2))
        self.assertEqual([(p["from"], p["to"], p["why"]) for p in pulls], [("app:com.microsoft.VSCode", "site:youtube.com", "notification")])
        day = gl.store.day("2026-11-23")
        self.assertEqual([s[2] for s in day["segs"]], ["app:com.microsoft.VSCode", "site:youtube.com"])
        self.assertEqual(day["mins"][str(m)]["a"], {"app:com.microsoft.VSCode": 40, "site:youtube.com": 20})
        self.assertEqual(os.listdir(gl.act_dir()), [])  # the minute file is gone
        sm = gl.day_summary("2026-11-23")
        self.assertAlmostEqual(sm["workShare"], 40 / 60, places=3)
        self.assertEqual(sm["pullWhy"]["notification"], 1)

    def test_the_minute_still_being_written_is_left_alone(self):
        m = at(10, 0) // 60
        self.minute_file(m, [{"t": 0, "b": "x.y.z", "n": "X"}])
        self.assertEqual(gd.ingest(gl.store, gl.act_dir(), self.tabs, {}, now=at(10, 0, sec=30)), [])
        self.assertEqual(os.listdir(gl.act_dir()), [f"m-{m}.json"])

    def test_locked_and_hidden_seconds_keep_no_app(self):
        m = at(10, 0) // 60
        self.minute_file(m, [{"t": 0, "l": 1}, {"t": 1, "x": 1}, {"t": 2, "b": "a.b.c", "n": "A", "k": 1}])
        gd.ingest(gl.store, gl.act_dir(), self.tabs, {}, now=at(10, 5))
        rec = gl.store.day("2026-11-23")["mins"][str(m)]
        self.assertEqual((rec["locked"], rec["hidden"], rec["a"]), (1, 1, {"app:a.b.c": 1}))

    def test_waiting_and_long_stretch(self):
        gl.store.write("apps.json", {"app:w.w.w": {"c": "work"}, "app:n.n.n": {"c": "not"}})
        base = at(9, 0) // 60
        for k in range(30):  # 30 minutes of work
            self.minute_file(base + k, [{"t": i, "b": "w.w.w", "n": "W", "i": 0} for i in range(60)])
        idle = [{"t": i, "b": "w.w.w", "n": "W", "i": 20} for i in range(30)]
        self.minute_file(base + 30, idle + [{"t": i, "b": "n.n.n", "n": "N", "i": 0} for i in range(30, 60)])
        pulls = gd.ingest(gl.store, gl.act_dir(), self.tabs, {}, now=at(9, 40))
        self.assertEqual(pulls[0]["why"], "waiting")
        self.minute_file(base + 31, [{"t": i, "b": "w.w.w", "n": "W", "i": 0} for i in range(60)])
        gd.ingest(gl.store, gl.act_dir(), self.tabs, {}, now=at(9, 40))

    def test_nudge_weeks(self):
        s = at(8, 0, day=1)
        self.assertFalse(gd.nudge_week(s, s + 13 * 86400))
        self.assertTrue(gd.nudge_week(s, s + 14 * 86400))
        self.assertFalse(gd.nudge_week(s, s + 21 * 86400))
        self.assertTrue(gd.nudge_week(s, s + 28 * 86400))
        self.assertFalse(gd.nudge_week(0, s))


class Slots(Base):
    def test_two_random_minutes_an_hour_at_least_20_apart(self):
        for h in range(4, 20):
            v = {}
            _, (a, b) = gl.slots_for(v, at(h, 0))
            self.assertGreaterEqual(b - a, 20)
            self.assertLessEqual(b, 52)

    def test_a_slot_is_due_for_ten_minutes(self):
        v = {"slots": {"2026-11-23T10": [12, 40]}}
        self.assertIsNone(gl.due_slot(at(10, 5), v))
        self.assertEqual(gl.due_slot(at(10, 12), v)[0], "2026-11-23T10:0")
        self.assertEqual(gl.due_slot(at(10, 21), v)[0], "2026-11-23T10:0")
        self.assertIsNone(gl.due_slot(at(10, 23), v))
        v["done"] = ["2026-11-23T10:1"]
        self.assertIsNone(gl.due_slot(at(10, 41), v))

    def test_nothing_before_four_or_after_eight(self):
        s = gl.settings()
        self.assertFalse(gl.video_hours(at(3, 59), s))
        self.assertTrue(gl.video_hours(at(4, 0), s))
        self.assertFalse(gl.video_hours(at(20, 1), s))
        self.assertTrue(gl.video_hours(at(10, 0, day=22), s))  # a Sunday
        self.assertFalse(gl.video_hours(at(10, 0, day=22), {**s, "weekends": False}))


class Sessions(Base):
    def fake_run(self, res, pics=True):
        def run(cmd, extra=(), timeout=0):
            work = tempfile.mkdtemp(dir=gl.DIR, prefix=".shot-")
            out = dict(res)
            if pics and res.get("ok"):
                for n in ("screen-0.jpg", "screen-1.jpg", "screen-2.jpg", "face-0.jpg", "face-1.jpg", "face-2.jpg"):
                    with open(os.path.join(work, n), "wb") as f:
                        f.write(b"x")
                out["screens"], out["faces"] = ["screen-0.jpg", "screen-1.jpg", "screen-2.jpg"], ["face-0.jpg", "face-1.jpg", "face-2.jpg"]
            self.cmds.append((cmd, list(extra)))
            return out, work
        return run

    def setUp(self):
        super().setUp()
        self.cmds, self.asked, self.rated = [], [], []
        gl.write_json("face.json", {"prints": ["x"], "spread": 0.2})

    def ask(self, images, text, s, key):
        self.asked.append((sorted(os.path.basename(p) for _, p in images), text))
        return {"text": "PDF を読んでいます。画面をよく見ていました。", "activity": "Reading"}, {"model": "claude-haiku-5-5", "input": 5000, "output": 60}

    def both(self, hour=10):
        s = gl.settings()
        with mock.patch.object(gl, "ask_video", self.ask), mock.patch.object(gl, "api_key", lambda: "k"), mock.patch.object(gl, "today_tasks", lambda: []):
            r1 = gl.do_session(at(hour, 12), s, f"2026-11-23T{hour}:0", run=self.fake_run(session(at(hour, 12), 60)), rate=self.rated.append)
            r2 = gl.do_session(at(hour, 40), s, f"2026-11-23T{hour}:1", run=self.fake_run(session(at(hour, 40), 60)), rate=self.rated.append)
        return r1, r2

    def test_two_sessions_make_one_remark_with_six_pictures_then_none_are_left(self):
        r1, r2 = self.both()
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(self.asked[0][0], ["a-face-1.jpg", "a-screen-0.jpg", "a-screen-2.jpg", "b-face-0.jpg", "b-face-2.jpg", "b-screen-1.jpg"])
        rows = gl.sessions("2026-11-23")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["remark"], "PDF を読んでいます。画面をよく見ていました。")
        self.assertEqual(self.rated, [rows[1]["start"]])  # the 1-5 question after the hour's second session
        jpgs = [f for root, _, fs in os.walk(gl.DIR) for f in fs if f.endswith((".jpg", ".mov", ".mp4"))]
        self.assertEqual(jpgs, [])
        self.assertIn("--match", self.cmds[0][1])

    def test_someone_else_in_front_skips_and_tries_once_more(self):
        s = gl.settings()
        e = gl.do_session(at(10, 12), s, "2026-11-23T10:0", run=self.fake_run({"skipped": "not me", "me": 0.9}, pics=False))
        self.assertEqual(e["why"], "Someone else was in front")
        v = gl.vstate()
        self.assertEqual(v["tries"]["2026-11-23T10:0"], 1)
        self.assertNotIn("2026-11-23T10:0", v.get("done", []))
        gl.do_session(at(10, 17), s, "2026-11-23T10:0", run=self.fake_run({"skipped": "not me"}, pics=False))
        self.assertIn("2026-11-23T10:0", gl.vstate()["done"])
        self.assertEqual(gl.sessions("2026-11-23"), [])

    def test_a_call_is_skipped_with_the_programs_name(self):
        e = gl.do_session(at(10, 12), gl.settings(), "2026-11-23T10:0", run=self.fake_run({"skipped": "call", "by": ["zoom.us"]}, pics=False))
        self.assertEqual(e["why"], "A camera or microphone was in use: zoom.us")

    def test_rating(self):
        self.both()
        start = gl.sessions("2026-11-23")[1]["start"]
        self.assertEqual(gl.ask_rating(start, answer="4")["rating"], 4)
        self.assertIsNone(gl.ask_rating(start, answer=""))
        self.assertEqual(gl.put_rating({"start": start, "rating": 9})[0], 400)

    def test_the_watch_starts_a_session_only_when_due_and_in_use(self):
        started = []
        v = {"slots": {"2026-11-23T10": [12, 40]}, "start": at(8, 0)}
        gl.put_vstate(lambda x: x.update(v))
        with mock.patch.object(gl, "do_session", lambda *a: started.append(a[2])), mock.patch.object(gl, "ensure_activity", lambda *a, **k: True):
            gl.video_tick(at(10, 5), gl.settings(), using=True)
            self.assertEqual(started, [])
            gl.video_tick(at(10, 13), gl.settings(), using=False)
            self.assertEqual(started, [])
            gl.video_tick(at(10, 14), gl.settings(), using=True)
            self.assertEqual(started, ["2026-11-23T10:0"])
            gl.video_tick(at(3, 0), gl.settings(), using=True)  # before 4:00
            self.assertEqual(started, ["2026-11-23T10:0"])

    def test_nobody_at_the_mac_until_the_end_of_the_window_skips_the_slot(self):
        gl.put_vstate(lambda x: x.update({"slots": {"2026-11-23T10": [12, 40]}, "start": at(8, 0)}))
        with mock.patch.object(gl, "ensure_activity", lambda *a, **k: True):
            gl.video_tick(at(10, 21), gl.settings(), using=False)
        self.assertIn("2026-11-23T10:0", gl.vstate()["done"])
        self.assertEqual(gl.read_log(at(10, 21))[-1]["why"], "Nobody was using the Mac")

    def test_no_registered_face_is_needed(self):
        os.remove(gl.path("face.json"))
        started = []
        gl.put_vstate(lambda x: x.update({"slots": {"2026-11-23T10": [12, 40]}}))
        with mock.patch.object(gl, "do_session", lambda *a: started.append(a[2])), mock.patch.object(gl, "ensure_activity", lambda *a, **k: True):
            gl.video_tick(at(10, 13), gl.settings(), using=True)
        self.assertEqual(started, ["2026-11-23T10:0"])
        gl.do_session(at(10, 13), gl.settings(), "2026-11-23T10:0", run=self.fake_run(session(at(10, 13), 60)), rate=self.rated.append)
        self.assertNotIn("--match", self.cmds[-1][1])  # nothing to compare with: any one face in front is recorded

    def test_forget_my_face(self):
        gl.forget({"face": True})
        self.assertFalse(gl.face_ready())

    def test_photo_mode_does_not_run_the_video_watch(self):
        gl.put_settings({"mode": "photo"})
        with mock.patch.object(gl, "ensure_activity", lambda *a, **k: self.fail("counted")):
            gl.video_tick(at(10, 13), gl.settings(), using=True)


class Sorting(Base):
    def test_claude_sorts_new_apps_by_name_and_my_choice_wins(self):
        gl.store.write("apps.json", {"app:com.google.Chrome": {"c": "either", "by": "me", "name": "Chrome"}})
        m = at(10, 0) // 60
        self.minute_file(m, [{"t": i, "b": "com.google.Chrome" if i < 30 else "com.microsoft.VSCode", "n": "Chrome" if i < 30 else "Code", "w": "secret title"}
                             for i in range(60)] )
        self.minute_file(m + 1, [{"t": i, "b": "com.microsoft.VSCode", "n": "Code"} for i in range(60)])
        gd.ingest(gl.store, gl.act_dir(), self.tabs, {}, now=at(10, 5))
        sent = []

        def ask(body, model, key):
            sent.append(body["messages"][0]["content"])
            return {"content": [{"type": "text", "text": json.dumps({"items": [{"key": "app:com.microsoft.VSCode", "c": "work"}, {"key": "app:com.google.Chrome", "c": "not"}]})}],
                    "usage": {"input_tokens": 100, "output_tokens": 20}}
        n = gl.classify(at(10, 5), gl.settings(), ask=ask, key=lambda: "k")
        self.assertEqual(n, 1)
        apps = gl.store.apps()
        self.assertEqual(apps["app:com.microsoft.VSCode"]["c"], "work")
        self.assertEqual(apps["app:com.google.Chrome"]["c"], "either")  # set by me: not replaced
        self.assertNotIn("secret title", sent[0])  # names only, never a window title
        self.assertEqual(gl.classify(at(10, 30), gl.settings(), ask=ask, key=lambda: "k"), 0)  # once an hour

    def test_put_app(self):
        self.assertEqual(gl.put_app({"key": "app:x.y.z", "c": "work"})[0], 200)
        self.assertEqual(gl.store.apps()["app:x.y.z"]["by"], "me")
        self.assertEqual(gl.put_app({"key": "../etc", "c": "work"})[0], 400)
        self.assertEqual(gl.put_app({"key": "app:x.y.z", "c": "maybe"})[0], 400)


class Mail(Base):
    def test_one_mail_a_day_in_japanese_into_my_own_inbox(self):
        gl.store.write("apps.json", {"app:w.w.w": {"c": "work"}, "app:n.n.n": {"c": "not"}})
        m = at(10, 0) // 60
        self.minute_file(m, [{"t": i, "b": "w.w.w" if i < 45 else "n.n.n", "n": "W" if i < 45 else "N"} for i in range(60)])
        gd.ingest(gl.store, gl.act_dir(), self.tabs, {}, now=at(10, 5))
        got = []
        subj = gl.mail_today(at(20, 20), gl.settings(), deliver=lambda *a: got.append(a))
        self.assertEqual(subj, "Focus today: 75% on work apps")
        self.assertIn("作業の割合は 75% でした。", got[0][1])
        self.assertIn("作業のアプリとサイト", got[0][1])
        self.assertIsNone(gl.mail_today(at(20, 30), gl.settings(), deliver=lambda *a: got.append(a)))
        self.assertEqual(len(got), 1)

    def test_the_mail_says_whether_recording_worked(self):
        m = at(10, 0) // 60
        self.minute_file(m, [{"t": i, "b": "w.w.w", "n": "W"} for i in range(60)])
        gd.ingest(gl.store, gl.act_dir(), self.tabs, {}, now=at(10, 5))
        gl.add_log({"at": at(10, 12), "status": "skipped", "why": "A call or recording began", "video": True}, at(10, 12))
        got = []
        gl.mail_today(at(20, 20), gl.settings(), deliver=lambda *a: got.append(a))
        self.assertIn("ちゃんと動いたか", got[0][1])
        self.assertIn("アプリの記録：1分", got[0][1])
        self.assertIn("A call or recording began 1回", got[0][1])

    def test_a_test_mail_does_not_take_the_evening_one(self):
        got = []
        subj = gl.mail_today(at(11, 0), gl.settings(), deliver=lambda *a: got.append(a), test=True)
        self.assertTrue(subj.startswith("[Test] "))
        self.assertNotEqual(gl.vstate().get("mailed"), "2026-11-23")

    def test_a_day_with_nothing_sends_nothing(self):
        self.assertIsNone(gl.mail_today(at(20, 20), gl.settings(), deliver=lambda *a: self.fail("sent")))


class View(Base):
    def test_the_view_has_the_video_part(self):
        v = gl.view(at(10, 0))
        self.assertIn("video", v)
        self.assertEqual(v["settings"]["mode"], "video")
        self.assertFalse(v["video"]["ready"]["face"])


if __name__ == "__main__":
    unittest.main()
