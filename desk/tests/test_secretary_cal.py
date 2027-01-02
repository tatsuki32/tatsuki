"""The Calendar page's day and its three acts (desk/secretary.py: day, apply_cal). Made-up data only."""
import json
import os
import sys
import tempfile
import urllib.error
import datetime
import time
import unittest

ROOT = tempfile.mkdtemp(prefix="seccal-")
os.environ["DESK_DATA_DIR"] = ROOT
os.environ["SECRETARY_DIR"] = os.path.join(ROOT, "secretary")
os.environ["SECRETARY_FAKE"] = "1"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
import cal_fixture  # noqa: E402
import secretary  # noqa: E402

if not secretary.DATA.startswith(ROOT):
    raise SystemExit("test_secretary_cal: the secretary module is bound to another data folder; run this file on its own")


def read(name):
    with open(os.path.join(ROOT, name + ".json")) as f:
        return json.load(f)


class Day(unittest.TestCase):
    def setUp(self):
        for n in ("tasks.json", "wins.json", "evmoves.json", os.path.join("secretary", "cal.json")):
            p = os.path.join(ROOT, n)
            if os.path.exists(p):
                os.remove(p)
        os.makedirs(os.path.join(ROOT, "secretary"), exist_ok=True)
        # noon of the Mac's day, so "today" never flips during the test
        self.now = cal_fixture.day0() + 12 * 3600 + 5 * 60
        cal_fixture.write(ROOT, self.now)
        self.d0 = int(cal_fixture.day0(self.now) * 1000)

    def day(self, **kw):
        return secretary.day(self.now, **kw)

    def by_title(self, d, title):
        return next(b for b in d["blocks"] if b["t"] == title)

    def test_blocks_are_today_and_tomorrow_in_time_order(self):
        d = self.day()
        self.assertEqual([b["s"] for b in d["blocks"]], sorted(b["s"] for b in d["blocks"]))
        titles = [b["t"] for b in d["blocks"]]
        self.assertIn("Client call", titles)
        self.assertIn("Saturday morning out (booked)", titles)
        self.assertNotIn("10 min Get ready", titles)  # the leftover he said to leave out
        # replies are a to-do on the day's line, not a block (2026-12-26)
        self.assertNotIn("Replies + messages", titles)
        self.assertEqual([(a["t"], a.get("k")) for a in d["allDay"]], [("Replies + messages", "todo"), ("Rent due", None)])
        self.assertEqual((d["wake"], d["bed"], d["d0"]), (270, 1290, self.d0))

    def test_kinds_and_icons(self):
        d = self.day()
        call, dinner, walk = (self.by_title(d, t) for t in ("Client call", "Dinner with a friend (booked)", "Morning walk"))
        self.assertEqual((call["k"], call["ic"], call["room"]), ("fix", "video", True))
        self.assertEqual((dinner["k"], dinner["ic"], dinner["place"]), ("fix", "meal", True))
        self.assertEqual((walk["k"], walk["ic"]), ("care", "sun"))

    def test_roles(self):
        for t, want in (("Play day (booked)", "off"), ("Day off", "off"), ("Replies + messages", "todo"), ("📞 Evening contact check", "todo"),
                        ("Pick and book this Saturday's play day", "todo"), ("Saturday morning out (booked)", ""), ("Bus to the airport", "")):
            self.assertEqual(secretary.cal_role(t), want, t)
        self.assertEqual(secretary.cal_role("Replies + messages", meet=True), "")  # a call link keeps it an event

    def test_the_phone_gets_the_place_but_no_call_link(self):
        d = self.day()
        self.assertEqual(self.by_title(d, "Client call")["url"], "https://meet.example/abc-defg-hij")  # his call link reaches his phone (2026-12-26)
        # the place name reaches his phone since 2026-12-26 (he asked: tap it to open Google Maps)
        self.assertEqual(self.by_title(d, "Dinner with a friend (booked)")["loc"], "Riverside Cafe")
        self.assertEqual(self.by_title(self.day(local=True), "Client call")["url"], "https://meet.example/abc-defg-hij")

    def test_a_placed_task_is_a_block_and_leaves_the_pool(self):
        d = self.day()
        b = self.by_title(d, "Write the proposal draft")
        self.assertEqual((b["ref"], b["k"], b["first"], (b["e"] - b["s"]) // 60000), ("task:fxt1", "flex", "Open the outline.", 50))
        pool = {p["id"]: p for p in d["pool"]}
        self.assertNotIn("fxt1", pool)
        self.assertEqual((pool["fxt2"]["d"], pool["fxt2"]["due"], pool["fxt3"]["d"], pool["fxt4"]["d"]), (25, True, 15, 30))

    def test_a_moved_event_shows_at_its_new_time(self):
        d = self.day()
        lunch = self.by_title(d, "Lunch")
        eid = lunch["ref"].split(":", 1)[1]
        with open(os.path.join(ROOT, "evmoves.json"), "w") as f:
            json.dump([{"id": "ev-x", "eventId": eid, "start": lunch["s"] + 3600000, "end": lunch["e"] + 3600000, "deleted": False}], f)
        self.assertEqual(self.by_title(self.day(), "Lunch")["s"], lunch["s"] + 3600000)

    def test_done_on_a_task_closes_it_and_adds_a_win(self):
        self.assertTrue(secretary.apply_cal({"act": "done", "ref": "task:fxt1"}, self.now))
        t = next(t for t in read("tasks") if t["id"] == "fxt1")
        self.assertEqual(t["status"], "done")
        w = read("wins")
        self.assertEqual([(x["id"], x["kind"], x["title"]) for x in w], [("task-fxt1", "task", "Write the proposal draft")])
        self.assertTrue(secretary.apply_cal({"act": "done", "ref": "task:fxt1"}, self.now))  # a second tap adds nothing
        self.assertEqual(len(read("wins")), 1)
        self.assertTrue(self.by_title(self.day(), "Write the proposal draft")["done"])

    def test_done_on_an_event_adds_the_same_win_the_desk_writes(self):
        b = self.by_title(self.day(), "Lunch")
        self.assertTrue(secretary.apply_cal({"act": "done", "ref": b["ref"]}, self.now))
        w = read("wins")[0]
        self.assertEqual((w["kind"], w["title"], w["at"]), ("event", "Lunch", b["e"]))
        self.assertRegex(w["id"], r"^event-fx4_\d+$")
        self.assertTrue(self.by_title(self.day(), "Lunch")["done"])
        self.assertFalse(secretary.apply_cal({"act": "done", "ref": "event:nope"}, self.now))

    def test_slot_puts_a_task_on_a_time(self):
        start = self.d0 + 13 * 3600000
        self.assertTrue(secretary.apply_cal({"act": "slot", "task": "fxt2", "start": start, "min": 25}, self.now))
        t = next(t for t in read("tasks") if t["id"] == "fxt2")
        self.assertEqual(t["slot"], {"start": start, "min": 25})
        d = self.day()
        self.assertEqual(self.by_title(d, "Read chapter 3")["s"], start)
        self.assertNotIn("fxt2", [p["id"] for p in d["pool"]])

    def test_a_task_on_another_day_and_off_again(self):
        add = {"act": "slot", "task": "tcal1", "t": "Call the bank", "neu": True, "plan": "2027-02-01", "min": 30, "start": self.d0 + 20 * 86400000}
        self.assertTrue(secretary.apply_cal(add, now=self.now))
        self.assertTrue(secretary.apply_cal(add, now=self.now))  # sent twice
        mine = [t for t in read("tasks") if t["id"] == "tcal1"]
        self.assertEqual([(t["title"], t["planDate"], t["estMin"]) for t in mine], [("Call the bank", "2027-02-01", 30)])
        d = self.day()
        self.assertEqual([(b["ref"], b["s"]) for b in d["slots"]], [("task:tcal1", self.d0 + 20 * 86400000)])
        self.assertNotIn("task:tcal1", [b["ref"] for b in d["blocks"]])
        self.assertTrue(secretary.apply_cal({"act": "unslot", "task": "tcal1"}, now=self.now))
        self.assertEqual(self.day()["slots"], [])
        self.assertEqual(len([t for t in read("tasks") if t["id"] == "tcal1"]), 1)  # the task stays

    def test_bad_acts_change_nothing(self):
        start = self.d0 + 13 * 3600000
        for bad in ({"act": "slot", "task": "fxt2", "start": start, "min": 2}, {"act": "slot", "task": "fxt2", "start": start + 400 * 86400000, "min": 25},
                    {"act": "slot", "task": "nope", "start": start, "min": 25}, {"act": "break", "id": "BAD ID", "start": start, "min": 10},
                    {"act": "delete", "ref": "task:fxt1"}, {"act": "done", "ref": "task:nope"}):
            self.assertFalse(secretary.apply_cal(bad, self.now), bad)
        self.assertFalse(os.path.exists(os.path.join(ROOT, "wins.json")))

    def test_a_break_is_kept_once_and_can_be_done(self):
        start = self.d0 + 14 * 3600000
        a = {"act": "break", "id": "brk0000001", "t": "Make tea, no phone", "ic": "cup", "start": start, "min": 10}
        self.assertTrue(secretary.apply_cal(a, self.now))
        self.assertTrue(secretary.apply_cal(a, self.now))
        br = [b for b in self.day()["blocks"] if b["ref"].startswith("break:")]
        self.assertEqual([(b["t"], b["k"], b["ic"], b["done"]) for b in br], [("Make tea, no phone", "care", "cup", False)])
        self.assertTrue(secretary.apply_cal({"act": "done", "ref": "break:brk0000001"}, self.now))
        self.assertTrue(next(b for b in self.day()["blocks"] if b["ref"] == "break:brk0000001")["done"])

    def test_the_snapshot_carries_the_day_and_the_page_routes_answer(self):
        self.assertTrue(secretary.snapshot(self.now)["day"]["blocks"])
        code, body = secretary.handle("GET", ["cal"], {})
        self.assertEqual((code, body["local"]), (200, True))
        b = next(x for x in body["day"]["blocks"] if x["t"] == "Client call")
        code, body = secretary.handle("POST", ["cal", "act"], {"act": "done", "ref": b["ref"]})
        self.assertEqual(code, 200)
        self.assertEqual(secretary.handle("POST", ["cal", "act"], {"act": "nope"})[0], 400)

    def test_the_outbox_sends_calendar_acts_to_apply_cal(self):
        with open(secretary.__file__) as f:
            src = f.read()
        self.assertIn('item.get("kind") == "cal"', src)



class Rooms(unittest.TestCase):
    """The Mac's Calendar page makes and joins call rooms through the Desk: the cloud is a stub here."""

    def setUp(self):
        self.sent = []
        self.keep = (secretary.relay, secretary.relay_config, secretary.relay_key)
        secretary.relay_config = lambda: "https://sec.example"
        secretary.relay_key = lambda: "k"
        secretary.relay = self.cloud

    def tearDown(self):
        secretary.relay, secretary.relay_config, secretary.relay_key = self.keep

    def cloud(self, method, path, body=None):
        self.sent.append((method, path, body))
        if path == "/api/rooms" and method == "GET":
            return {"rooms": [{"id": "rabcdefghjkmnpqrs", "name": "Planning", "ref": "event:e1", "start": 5}]}
        if path == "/api/rooms":
            return {"room": {"id": "rabcdefghjkmnpqrs", **body}}
        if path.endswith("/ticket"):
            return {"ticket": "0123456789abcdef0123456789abcdef"}
        return {"ok": True}

    def test_list_make_join_remove(self):
        code, d = secretary.handle("GET", ["rooms"], {})
        self.assertEqual((code, d["base"], d["rooms"][0]["ref"]), (200, "https://sec.example", "event:e1"))
        code, d = secretary.handle("POST", ["rooms"], {"name": "N" * 200, "ref": "event:e1", "start": 5, "end": 9, "extra": "x"})
        self.assertEqual(code, 200)
        self.assertEqual(self.sent[-1][2], {"name": "N" * 80, "ref": "event:e1", "start": 5, "end": 9})
        code, d = secretary.handle("POST", ["rooms", "rabcdefghjkmnpqrs", "ticket"], {})
        self.assertEqual(d["url"], "https://sec.example/j/rabcdefghjkmnpqrs#t=0123456789abcdef0123456789abcdef")
        self.assertEqual(secretary.handle("POST", ["rooms", "rabcdefghjkmnpqrs", "remove"], {}), (200, {"ok": True}))
        self.assertEqual(secretary.handle("POST", ["rooms", "../../x", "ticket"], {})[0], 404)  # only a room id goes into the path

    def test_no_phone_app_or_no_network(self):
        secretary.relay_key = lambda: ""
        self.assertEqual(secretary.handle("GET", ["rooms"], {})[0], 400)
        secretary.relay_key = lambda: "k"

        def down(*a):
            raise OSError("offline")
        secretary.relay = down
        self.assertEqual(secretary.handle("GET", ["rooms"], {}), (502, {"error": "Can't reach the cloud right now."}))


if __name__ == "__main__":
    unittest.main()


class Events(unittest.TestCase):
    """Add, change and delete an event from the page: Google gets it, the page shows it at once."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp()
        self._dir, secretary.DIR = secretary.DIR, self.tmp
        self.calls = []
        self.now = time.time()
        self.ms = int(self.now * 1000)

    def tearDown(self):
        secretary.DIR = self._dir

    def api(self, m, p, b=None):
        self.calls.append((m, p.split("?")[0], b))
        if m == "POST":
            return {"id": "g1", "iCalUID": "g1-uid"}
        if m == "GET" and "iCalUID" in p:
            return {"items": [{"id": "abc_inst", "recurringEventId": "abc", "start": {"dateTime": "2026-12-27T09:00:00+07:00"}}]}
        if m == "GET":
            return {"start": {"dateTime": "2026-12-01T09:00:00+07:00"}}
        return {}

    def test_clean(self):
        ok = {"act": "ev", "op": "add", "id": "aaaaaa", "t": "Dentist", "start": self.ms + 3600e3, "min": 45, "rep": "weekly"}
        self.assertEqual(secretary.clean_ev(ok, self.ms)["rep"], "weekly")
        self.assertIsNone(secretary.clean_ev({**ok, "t": " "}, self.ms))  # a new event needs a name
        self.assertIsNone(secretary.clean_ev({**ok, "start": self.ms + 400 * 86400e3}, self.ms))
        self.assertIsNone(secretary.clean_ev({"op": "del", "ref": "event:new-x_0"}, self.ms))  # not in Google yet
        self.assertEqual(secretary.clean_ev({**ok, "rep": "hourly"}, self.ms)["rep"], "")

    def test_add_edit_delete_go_to_google(self):
        self.assertTrue(secretary.apply_ev({"act": "ev", "op": "add", "id": "aaaaaa", "t": "Dentist", "start": self.ms + 3600e3, "min": 45,
                                            "rep": "weekly"}, api=self.api, now=self.now))
        m, path, body = self.calls[-1]
        self.assertEqual((m, path, body["summary"], body["recurrence"]), ("POST", "/calendars/primary/events", "Dentist", ["RRULE:FREQ=WEEKLY"]))
        self.assertTrue(secretary.apply_ev({"act": "ev", "op": "edit", "ref": "event:abc-uid_1798336800", "t": "Gym",
                                            "start": self.ms + 7200e3, "min": 60, "all": True}, api=self.api, now=self.now))
        self.assertEqual(self.calls[-1][:2], ("PATCH", "/calendars/primary/events/abc"))  # the series, not one
        self.assertTrue(secretary.apply_ev({"act": "ev", "op": "del", "ref": "event:abc-uid_1798336800"}, api=self.api, now=self.now))
        self.assertEqual(self.calls[-1][:2], ("DELETE", "/calendars/primary/events/abc_inst"))  # only this one

    def test_shown_before_the_feed_has_it(self):
        secretary.apply_ev({"act": "ev", "op": "add", "id": "aaaaaa", "t": "Dentist", "start": self.ms + 3600e3, "min": 45, "rep": "weekly"},
                           api=self.api, now=self.now)
        secretary.apply_ev({"act": "ev", "op": "del", "ref": "event:old-uid_1"}, api=lambda m, p, b=None: {"items": [{"id": "old"}]} if m == "GET" else {},
                           now=self.now)
        items = [{"ref": "event:old-uid_1", "t": "Old", "s": self.ms, "e": self.ms + 1}]
        out = secretary._ev_overlay(items, self.ms - 86400e3, self.ms + 15 * 86400e3, self.ms,
                                    lambda x, s0, e0, i: {"ref": f"event:new-{x['gid']}_{i}", "t": x["t"], "s": s0, "e": e0})
        self.assertEqual([o["t"] for o in out], ["Dentist", "Dentist", "Dentist"])  # weekly, two weeks ahead; the deleted one gone

    def test_google_says_no(self):
        def no(m, p, b=None):
            raise urllib.error.HTTPError("x", 403, "no", {}, None)
        self.assertFalse(secretary.apply_ev({"act": "ev", "op": "add", "id": "aaaaaa", "t": "X", "start": self.ms, "min": 30}, api=no, now=self.now))
        self.assertTrue(secretary.ev_notes(self.ms))
        secretary.ev_retry(api=self.api, now=self.now + 120)
        self.assertEqual(self.calls, [])  # a real no is not tried again

    def _mk(self, x, s0, e0, i):
        return {"ref": f"event:new-{x['gid']}_{i}", "t": x["t"], "s": s0, "e": e0}

    def test_offline_is_kept_shown_and_tried_again_once_it_works(self):
        def off(m, p, b=None):
            raise OSError("offline")
        add = {"act": "ev", "op": "add", "id": "aaaaaa", "t": "Lunch with Ken", "start": self.ms + 3600e3, "min": 60}
        show = lambda: [o["t"] for o in secretary._ev_overlay([], self.ms - 86400e3, self.ms + 86400e3, self.ms, self._mk)]
        self.assertTrue(secretary.apply_ev(add, api=off, now=self.now))
        self.assertEqual(show(), ["Lunch with Ken"])  # not in Google yet, still on the page
        secretary.ev_retry(api=off, now=self.now + 61)
        self.assertEqual(show(), ["Lunch with Ken"])
        secretary.ev_retry(api=self.api, now=self.now + 90)
        self.assertEqual(self.calls, [])  # once a minute at most
        secretary.ev_retry(api=self.api, now=self.now + 130)
        secretary.ev_retry(api=self.api, now=self.now + 300)
        self.assertEqual([c[0] for c in self.calls], ["POST"])
        self.assertEqual(show(), ["Lunch with Ken"])

    def test_the_same_add_twice_is_one_event(self):
        add = {"act": "ev", "op": "add", "id": "aaaaaa", "t": "Lunch with Ken", "start": self.ms + 3600e3, "min": 60}
        seen = set()

        def google(m, p, b=None):
            if b["id"] in seen:
                raise urllib.error.HTTPError("x", 409, "duplicate", {}, None)
            seen.add(b["id"])
            return {"id": b["id"], "iCalUID": b["id"] + "@google.com"}
        self.assertTrue(secretary.apply_ev(add, api=google, now=self.now))
        self.assertTrue(secretary.apply_ev(add, api=google, now=self.now))
        self.assertEqual(len(seen), 1)
        self.assertRegex(seen.pop(), r"^[a-v0-9]{5,}$")  # the letters Google allows in an event id
        self.assertEqual(len(secretary._ev_overlay([], self.ms - 86400e3, self.ms + 86400e3, self.ms, self._mk)), 1)

    def test_what_he_added_is_never_folded_into_to_do(self):
        secretary.apply_ev({"act": "ev", "op": "add", "id": "aaaaaa", "t": "Lunch with Ken", "start": self.ms + 3600e3, "min": 60}, api=self.api, now=self.now)
        iso = lambda ms: datetime.datetime.fromtimestamp(ms / 1000).astimezone().isoformat()
        ev = lambda uid: {"id": f"{uid}_1", "title": "Lunch with Ken", "start": iso(self.ms + 3600e3), "end": iso(self.ms + 7200e3)}
        old, secretary._cal_events = secretary._cal_events, lambda: [(ev(u), False, self.ms + 3600000, self.ms + 7200000) for u in ("g1-uid", "other")]
        try:
            got = {b["ref"]: bool(b.get("chk")) for b in secretary.day(self.now)["blocks"] if b["ref"].startswith("event:")}
        finally:
            secretary._cal_events = old
        self.assertEqual(got, {"event:g1-uid_1": False, "event:other_1": True})


class OddIds(unittest.TestCase):
    def test_split_takes_ascii_digits_only(self):
        self.assertEqual(secretary._ev_split("event:abc_1798336800"), ("abc", 1798336800000))
        self.assertEqual(secretary._ev_split("event:abc_\u00b2"), ("abc_\u00b2", 0))  # a superscript two: no crash
        self.assertEqual(secretary._ev_split("event:abc"), ("abc", 0))


class Checkable(unittest.TestCase):
    def test_check_only_for_things_to_do(self):
        self.assertTrue(secretary.cal_check("Worry time (15 min)", "flex"))
        self.assertTrue(secretary.cal_check("Money: check today's spending", "care"))
        self.assertFalse(secretary.cal_check("Sleep", "care"))
        self.assertFalse(secretary.cal_check("Team call", "flex", meet=True))
        self.assertFalse(secretary.cal_check("Lunch at the cafe", "care", place=True))
        self.assertFalse(secretary.cal_check("Bus to the airport (booked)", "fix"))
        self.assertFalse(secretary.cal_check("Invite", "flex", mine=False))

    def test_all_day_ids_carry_their_date(self):
        uid, ms = secretary._ev_split("event:abc_2026-12-26")
        self.assertEqual(uid, "abc")
        self.assertGreater(ms, 0)


class Stays(unittest.TestCase):
    def test_booking_then_his_own_words(self):
        bk = [{"title": "Old Hostel", "place": "Da Nang", "date": "2026-12-24", "end": "2026-12-26", "booked": "2026-12-01"},
              {"title": "City Hostel", "place": "Hanoi", "date": "2026-12-26", "end": "2026-12-28", "booked": "2026-12-25"}]
        self.assertEqual(secretary._stay_for("2026-12-26", bk, {})["t"], "City Hostel")
        self.assertEqual(secretary._stay_for("2026-12-25", bk, {})["t"], "Old Hostel")
        self.assertIsNone(secretary._stay_for("2026-12-28", bk, {}))  # checkout day: no booking that night
        self.assertEqual(secretary._stay_for("2026-12-28", bk, {"2026-12-28": {"t": "Friend's flat", "place": "Hanoi"}})["src"], "me")


class PlaceText(unittest.TestCase):
    def test_no_links_or_passcodes_reach_the_phone(self):
        self.assertEqual(secretary._place_text("https://zoom.us/j/123?pwd=abc"), "")
        self.assertEqual(secretary._place_text("Room 4, https://zoom.us/j/123 Passcode: 9911"), "Room 4")
        self.assertEqual(secretary._place_text("Old Market, Hanoi"), "Old Market, Hanoi")


class Notes(unittest.TestCase):
    def test_whole_notes_reach_his_phone(self):
        t = secretary._note_text("Bring passport\nZoom: https://zoom.us/j/1\nPasscode: 22")
        self.assertEqual(t, "Bring passport\nZoom: https://zoom.us/j/1\nPasscode: 22")

    def test_new_notes_replace_the_old(self):
        import tempfile
        old, secretary.DIR = secretary.DIR, tempfile.mkdtemp()
        calls = []

        def api(m, p, b=None):
            calls.append((m, b))
            return {"items": [{"id": "abc", "description": "old words"}]} if m == "GET" else {}
        try:
            ms = int(time.time() * 1000)
            self.assertTrue(secretary.apply_ev({"act": "ev", "op": "edit", "ref": "event:abc-uid_1798336800", "t": "",
                                                "start": ms + 3600e3, "min": 60, "note": "Bring the poster"}, api=api))
            self.assertEqual(calls[-1][1]["description"], "Bring the poster")
        finally:
            secretary.DIR = old
