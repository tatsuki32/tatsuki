"""Day screen (#day): the pure timeline logic in index.html (the dayview-pure block), run in node,
plus the Desk wiring around it. Made-up events and tasks only."""
import json
import os
import re
import shutil
import subprocess
import unittest

DESK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HTML = open(os.path.join(DESK, "index.html"), encoding="utf-8").read()
NODE = shutil.which("node")
M = 60000
H = 3600000
D0 = 1766595600000  # some midnight; only differences matter


def block():
    m = re.search(r"/\* dayview-pure:start.*?\*/(.*?)/\* dayview-pure:end \*/", HTML, re.S)
    assert m, "the dayview-pure block is missing"
    return m.group(1)


def run(expr):
    """Evaluate a JS expression after the pure block; returns its JSON value."""
    src = block() + "\nprocess.stdout.write(JSON.stringify((()=>{" + expr + "})()));"
    out = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=30)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


def ev(i, start_h, end_h, **kw):
    return {"id": "e%d" % i, "title": "Event %d" % i, "startMs": D0 + int(start_h * H), "endMs": D0 + int(end_h * H), **kw}


def task(i, start_h=None, min_=30, **kw):
    t = {"id": "t%d" % i, "title": "Task %d" % i, "status": "notyet", **kw}
    if start_h is not None:
        t["slot"] = {"start": D0 + int(start_h * H), "min": min_}
    return t


def js(v):
    return json.dumps(v)


@unittest.skipUnless(NODE, "node is not installed")
class PureTimeline(unittest.TestCase):
    def items(self, evs, tasks):
        return run("return dvItems(%s,%s,%d,%d)" % (js(evs), js(tasks), D0, D0 + 24 * H))

    def test_events_and_placed_tasks_in_time_order(self):
        xs = self.items([ev(1, 10, 10.5), ev(2, 8, 8.25)], [task(1, 9, 25), task(2)])
        self.assertEqual([(x["kind"], x["id"]) for x in xs], [("event", "e2"), ("task", "t1"), ("event", "e1")])
        self.assertEqual(xs[1]["end"] - xs[1]["start"], 25 * M)

    def test_all_day_and_other_days_are_left_out(self):
        xs = self.items([ev(1, 0, 24, allDay=True), ev(2, 30, 31)], [task(1, -5), task(2, 26)])
        self.assertEqual(xs, [])

    def test_bad_slots_are_ignored(self):
        bad = [dict(task(1), slot={"start": "x", "min": 30}), dict(task(2), slot={"start": D0 + H, "min": 2}),
               dict(task(3), slot={"start": D0 + H, "min": 9999}), dict(task(4), slot="9:00"),
               dict(task(5, 9), deleted=True)]
        self.assertEqual(self.items([], bad), [])

    def test_dropped_paused_archived_leave_and_done_events_are_not_now(self):
        xs = self.items([ev(1, 9, 10, done=True)], [task(1, 9, 30, status="dropped"), task(2, 9, 30, status="paused"), task(3, 9, 30, status="archived"), task(4, 9, 30, status="doing")])
        self.assertEqual(sorted(x["id"] for x in xs), ["e1", "t4"])
        nn = run("return dvNowNext(%s,%d)" % (js(xs), D0 + int(9.2 * H)))
        self.assertEqual(nn["now"]["id"], "t4")

    def test_overlaps_go_side_by_side(self):
        xs = self.items([ev(1, 9, 10)], [task(1, 9.5, 30), task(2, 11, 30)])
        by = {x["id"]: x for x in xs}
        self.assertEqual((by["e1"]["lane"], by["t1"]["lane"]), (0, 1))
        self.assertEqual(by["e1"]["lanes"], 2)
        self.assertEqual((by["t2"]["lane"], by["t2"]["lanes"]), (0, 1))  # a later block starts a new group

    def test_now_and_next(self):
        xs = self.items([ev(1, 10, 10.5)], [task(1, 8.5, 60), task(2, 7, 30, status="done")])
        nn = run("return dvNowNext(%s,%d)" % (js(xs), D0 + 9 * H))
        self.assertEqual(nn["now"]["id"], "t1")
        self.assertEqual(nn["next"]["id"], "e1")
        nn = run("return dvNowNext(%s,%d)" % (js(xs), D0 + 7 * H + 10 * M))
        self.assertIsNone(nn["now"])  # the done task does not count as now
        nn = run("return dvNowNext(%s,%d)" % (js(xs), D0 + 11 * H))
        self.assertEqual((nn["now"], nn["next"]), (None, None))

    def test_now_prefers_the_block_that_started_last(self):
        xs = self.items([ev(1, 9, 11)], [task(1, 9.5, 30)])
        self.assertEqual(run("return dvNowNext(%s,%d)" % (js(xs), D0 + int(9.75 * H)))["now"]["id"], "t1")

    def test_gaps(self):
        xs = self.items([ev(1, 10, 10.5)], [task(1, 9, 30)])
        gaps = run("return dvGaps(%s,%d,%d,15)" % (js(xs), D0 + 8 * H, D0 + 12 * H))
        self.assertEqual([(g["start"] - D0, g["min"]) for g in gaps], [(8 * H, 60), (int(9.5 * H), 30), (int(10.5 * H), 90)])
        tiny = run("return dvGaps(%s,%d,%d,15)" % (js(self.items([ev(1, 9, 10), ev(2, 10.1, 11)], [])), D0 + 9 * H, D0 + 11 * H))
        self.assertEqual(tiny, [])  # a 6-minute hole is not a gap

    def test_fit_picks_one_task_that_fits(self):
        ts = [task(1, estMin=45), task(2, estAi=20), task(3, estMin=15, deadline=D0 + 20 * H), task(4)]
        self.assertEqual(run("return dvFit(%s,30).id" % js(ts)), "t3")  # soonest deadline first
        self.assertEqual(run("return dvFit(%s,30).id" % js(ts[:2])), "t2")
        self.assertIsNone(run("return dvFit(%s,10)" % js(ts)))
        self.assertIsNone(run("return dvFit(%s,60)" % js([task(9)])))  # unknown length is never suggested

    def test_snap_and_positions(self):
        self.assertEqual(run("return dvSnap(%d,15)" % (D0 + 9 * H + 8 * M)) - D0, 9 * H + 15 * M)
        self.assertEqual(run("return dvTop(%d,%d)" % (D0 + 5 * H, D0)), 72)  # 1 h after 4:00 at 1.2 px a minute
        self.assertEqual(run("return dvAt(72,%d)" % D0) - D0, 5 * H)
        self.assertEqual(run("return dvLeft(%d)" % (80 * M)), "1h 20m")


@unittest.skipUnless(NODE, "node is not installed")
class PureTimelineEdges(unittest.TestCase):
    """Edge cases for the finish lines: midnight, other days, three-way overlaps, gaps at the window edges, fit ties."""

    def items(self, evs, tasks, day=0):
        d0 = D0 + day * 24 * H
        return run("return dvItems(%s,%s,%d,%d)" % (js(evs), js(tasks), d0, d0 + 24 * H))

    def test_block_crossing_midnight_shows_on_both_days(self):
        evs, ts = [ev(1, 23, 25)], [task(1, 23.5, 60)]
        today = self.items(evs, ts)
        tomorrow = self.items(evs, ts, day=1)
        self.assertEqual(sorted(x["id"] for x in today), ["e1", "t1"])
        self.assertEqual(sorted(x["id"] for x in tomorrow), ["e1", "t1"])
        e = next(x for x in tomorrow if x["id"] == "e1")
        self.assertEqual((e["start"] - D0, e["end"] - D0), (23 * H, 25 * H))  # times are kept, not cut at midnight
        self.assertEqual(self.items(evs, ts, day=2), [])

    def test_slot_on_another_day_is_left_out_at_the_edges(self):
        ts = [task(1, -0.5, 30),   # ends exactly at midnight: yesterday only
              task(2, 24, 30),     # starts exactly at the next midnight: tomorrow only
              task(3, -0.5, 31),   # one minute into today: shows
              task(4, 50, 30)]     # two days ahead
        self.assertEqual([x["id"] for x in self.items([], ts)], ["t3"])
        self.assertEqual([x["id"] for x in self.items([], ts, day=1)], ["t2"])

    def test_three_overlapping_blocks_get_three_lanes(self):
        xs = self.items([ev(1, 9, 11)], [task(1, 9.5, 60), task(2, 10, 120)])
        by = {x["id"]: x for x in xs}
        self.assertEqual([by[k]["lane"] for k in ("e1", "t1", "t2")], [0, 1, 2])
        self.assertEqual({x["lanes"] for x in xs}, {3})

    def test_same_start_three_blocks_longest_first(self):
        xs = self.items([ev(1, 9, 10), ev(2, 9, 12)], [task(1, 9, 30)])
        self.assertEqual([(x["id"], x["lane"], x["lanes"]) for x in xs], [("e2", 0, 3), ("e1", 1, 3), ("t1", 2, 3)])

    def test_a_freed_lane_is_used_again(self):
        xs = self.items([ev(1, 9, 12), ev(2, 9, 10)], [task(1, 10, 60)])
        by = {x["id"]: x for x in xs}
        self.assertEqual((by["e1"]["lane"], by["e2"]["lane"], by["t1"]["lane"]), (0, 1, 1))
        self.assertEqual({x["lanes"] for x in xs}, {2})

    def test_back_to_back_blocks_do_not_share_a_group(self):
        xs = self.items([ev(1, 9, 10), ev(2, 10, 11)], [])
        self.assertEqual([(x["lane"], x["lanes"]) for x in xs], [(0, 1), (0, 1)])

    def test_gaps_ignore_blocks_outside_the_window(self):
        xs = self.items([ev(1, 6, 7), ev(2, 13, 14)], [])
        gaps = run("return dvGaps(%s,%d,%d,15)" % (js(xs), D0 + 8 * H, D0 + 12 * H))
        self.assertEqual([(g["start"] - D0, g["end"] - D0, g["min"]) for g in gaps], [(8 * H, 12 * H, 240)])

    def test_gaps_with_blocks_across_the_window_edges(self):
        xs = self.items([ev(1, 7, 9), ev(2, 11.5, 13)], [])
        gaps = run("return dvGaps(%s,%d,%d,15)" % (js(xs), D0 + 8 * H, D0 + 12 * H))
        self.assertEqual([(g["start"] - D0, g["min"]) for g in gaps], [(9 * H, 150)])
        whole = self.items([ev(1, 7, 13)], [])
        self.assertEqual(run("return dvGaps(%s,%d,%d,15)" % (js(whole), D0 + 8 * H, D0 + 12 * H)), [])

    def test_gaps_with_a_block_inside_another(self):
        xs = self.items([ev(1, 9, 11), ev(2, 9.5, 10)], [])
        gaps = run("return dvGaps(%s,%d,%d,15)" % (js(xs), D0 + 8 * H, D0 + 12 * H))
        self.assertEqual([(g["start"] - D0, g["min"]) for g in gaps], [(8 * H, 60), (11 * H, 60)])

    def test_gaps_exactly_the_minimum_count(self):
        xs = self.items([ev(1, 9.25, 10)], [])
        gaps = run("return dvGaps(%s,%d,%d,15)" % (js(xs), D0 + 9 * H, D0 + 10 * H))
        self.assertEqual([(g["start"] - D0, g["min"]) for g in gaps], [(9 * H, 15)])
        self.assertEqual(run("return dvGaps([],%d,%d,15)" % (D0 + 9 * H, D0 + 10 * H))[0]["min"], 60)

    def test_fit_ties(self):
        dl = D0 + 20 * H
        same_dl = [task(1, estMin=25, deadline=dl), task(2, estMin=10, deadline=dl)]
        self.assertEqual(run("return dvFit(%s,30).id" % js(same_dl)), "t2")  # same deadline: the shorter one
        same_all = [task(1, estMin=20, deadline=dl), task(2, estMin=20, deadline=dl)]
        self.assertEqual(run("return dvFit(%s,30).id" % js(same_all)), "t1")  # full tie: the first in the list
        null_dl = [task(1, estMin=20, deadline=None), task(2, estMin=15)]
        self.assertEqual(run("return dvFit(%s,30).id" % js(null_dl)), "t2")  # no deadline: shortest
        self.assertEqual(run("return dvFit(%s,20).id" % js([task(1, estMin=20)])), "t1")  # exactly fits
        self.assertEqual(run("return dvFit(%s,30).id" % js([task(1, estMin=40, estAi=10), task(2, estAi=25)])), "t2")  # your own length wins over the AI guess


class Wiring(unittest.TestCase):
    def test_server_keeps_the_newer_slot(self):
        import sys
        sys.path.insert(0, DESK)
        from server import keep_slot
        new = {"title": "x"}
        keep_slot({"slot": {"start": 1, "min": 30}, "slotAt": 5}, new)  # an older page saves without the slot
        self.assertEqual(new["slot"], {"start": 1, "min": 30})
        new = {"slot": {"start": 1, "min": 30}, "slotAt": 5}
        keep_slot({"slotAt": 9}, new)  # taken off later: an older copy must not bring it back
        self.assertNotIn("slot", new)
        new = {"slotAt": 7}
        keep_slot({"slot": {"start": 1, "min": 30}, "slotAt": 5}, new)  # taken off now
        self.assertNotIn("slot", new)

    def test_slot_is_kept_when_a_task_is_saved(self):
        self.assertIn("if(dvSlot(t))r.slot=dvSlot(t);", HTML)
        self.assertIn("function dvSlot(t)", HTML)  # hoisted: taskRecord runs before the Day block

    def test_screen_is_registered(self):
        self.assertIn('{id:"day",e:"🕒",label:"Day",g:"today"}', HTML)
        self.assertIn('if(viewId()==="day"){', HTML)
        self.assertTrue(re.search(r'const VG_OF=\{[^\n]*\bday:"do"', HTML))
        self.assertIn("  day:\"Today on one timeline", HTML)

    def test_nothing_goes_to_google(self):
        start = HTML.index("/* ---------- Day: today's events")
        end = HTML.index("/* ---------- claude log", start)
        body = HTML[start:end]
        self.assertNotIn("googleapis", body)
        self.assertNotIn("fetch(", body)
        self.assertNotIn("--red", body)  # no red on this screen


if __name__ == "__main__":
    unittest.main()
