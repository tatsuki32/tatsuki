"""The Mac's side of the Calendar kept in Secretary's cloud (desk/calhome.py). Made-up data only; no network."""
import io
import json
import os
import sys
import tempfile
import time
import unittest
import urllib.error

ROOT = tempfile.mkdtemp(prefix="calhome-")
os.environ["DESK_DATA_DIR"] = ROOT
os.environ["SECRETARY_DIR"] = os.path.join(ROOT, "secretary")
os.environ["SECRETARY_FAKE"] = "1"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import calhome  # noqa: E402
import gcal_ics  # noqa: E402
import secretary  # noqa: E402

if not secretary.DATA.startswith(ROOT) or not calhome.DATA.startswith(ROOT):
    raise SystemExit("test_calhome: bound to another data folder; run this file on its own")

NOW = time.mktime((*time.localtime()[:3], 12, 0, 0, 0, 0, -1))
MS = int(NOW * 1000)
H = 3600000


def ev(i, t, h, n=1, **kw):
    return {"id": f"{i}_{(MS + h * H) // 1000}", "t": t, "s": MS + h * H, "e": MS + (h + n) * H, "src": "google", "mine": True, **kw}


class Cloud:
    def __init__(self, events):
        self.events, self.at, self.live, self.sent, self.fail = events, 5, True, [], None

    def __call__(self, method, path, body=None):
        if self.fail:
            raise self.fail
        if path == "/api/cal/export":
            return {"at": self.at, "live": self.live, "events": self.events}
        if path == "/api/cal/backup":
            return {"backup": {"v": 1, "rows": [1], "over": []}}
        if path == "/api/cal/act":
            self.sent.append(body)
            return {"ok": True}
        raise AssertionError(path)


class Home(unittest.TestCase):
    def setUp(self):
        for base, _, files in os.walk(ROOT):
            for f in files:
                os.remove(os.path.join(base, f))
        self.up, self.year = [], []
        os.makedirs(os.path.join(ROOT, "docs", "calendar"), exist_ok=True)

        def up(d):
            self.up.append(d)
            calhome._write(os.path.join(ROOT, "docs", "calendar", "upcoming.json"), d)

        def year(d):
            self.year.append(d)
            calhome._write(os.path.join(ROOT, "calendar-range.json"), d)
        calhome.writers[:] = [up, year]
        self.cloud = Cloud([ev("a@x", "Dinner with Ken", 2, note="bring the book"), ev("s-1@secretary", "Reply to Ann", 4, src="own"),
                            ev("book-b1", "Chat · Ann", 6, src="book", url="https://secretary.tany.im/j/rabcdefghjkmnpqrs", guests=[{"email": "Ann@example.com", "name": "Ann"}]),
                            ev("far@x", "Later", 24 * 40), {"id": "h@x_2027-01-10", "t": "Trip", "ad": True, "sd": "2027-01-10", "ed": "2027-01-12", "s": MS, "e": MS + H, "src": "zen"}])
        self.old = secretary.relay, secretary._gapi
        secretary.relay = self.cloud
        secretary._gapi = lambda *a, **k: self.fail("nothing may be written to Google once the cloud keeps the events")

    def tearDown(self):
        secretary.relay, secretary._gapi = self.old

    def test_nothing_changes_until_the_cloud_is_switched(self):
        self.assertFalse(calhome.sync({"live": False}, self.cloud, NOW))
        self.assertFalse(calhome.sync(None, self.cloud, NOW))
        self.assertFalse(calhome.live())
        self.assertEqual(self.up, [])

    def test_the_two_files_come_from_the_cloud_once_per_change(self):
        self.assertTrue(calhome.sync({"live": True, "at": 5}, self.cloud, NOW))
        self.assertFalse(calhome.sync({"live": True, "at": 5}, self.cloud, NOW))
        self.assertTrue(calhome.sync({"live": True, "at": 6}, self.cloud, NOW))
        near = [e["title"] for e in self.up[-1]["events"]]
        self.assertIn("Dinner with Ken", near)
        self.assertNotIn("Later", near)
        self.assertIn("Later", [e["title"] for e in self.year[-1]["events"]])
        b = next(e for e in self.up[-1]["events"] if e["src"] == "book")
        self.assertEqual((b["meet"], b["mine"], b["own"]), (True, True, True))
        self.assertNotIn("example.com", json.dumps([self.up, self.year]) + open(os.path.join(ROOT, "secretary", "home-events.json")).read())  # no guest's address in a file
        self.assertTrue(os.path.exists(os.path.join(ROOT, "calendar-backup", time.strftime("%Y-%m-%d", time.localtime(NOW)) + ".json")))

    def test_the_old_reader_stands_down_and_comes_back(self):
        calhome.sync({"live": True, "at": 5}, self.cloud, NOW)
        gcal_ics.urls = lambda: self.fail("Google's address must not be read")
        self.assertGreater(gcal_ics.once(*calhome.writers), 0)
        calhome.sync({"live": False}, self.cloud, NOW)
        self.assertFalse(calhome.live())
        gcal_ics.urls = lambda: []
        self.assertIsNone(gcal_ics.once(*calhome.writers))

    def test_the_page_on_the_mac(self):
        calhome.sync({"live": True, "at": 5}, self.cloud, NOW)
        d = secretary.day(NOW, local=True)
        by = {b["t"]: b for b in d["blocks"]}
        self.assertIn("Reply to Ann", by)  # his own event is a block, though its words read like a to-do
        self.assertEqual((by["Dinner with Ken"]["src"], by["Chat · Ann"]["k"]), ("google", "fix"))
        self.assertEqual([m["title"] for m in secretary.meetings(NOW, ahead=86400)], ["Chat · Ann"])  # the Mac rings 3 minutes before a booking

    def test_a_change_on_the_mac_goes_to_the_cloud_and_waits_when_it_cannot(self):
        calhome.sync({"live": True, "at": 5}, self.cloud, NOW)
        add = {"act": "ev", "op": "add", "id": "abcdef1", "t": "Gym", "start": MS + H, "min": 30}
        self.assertTrue(secretary.apply_cal(add, now=NOW))
        self.assertEqual(self.cloud.sent[-1]["t"], "Gym")
        self.cloud.fail = OSError("offline")
        self.assertTrue(secretary.apply_cal({**add, "id": "abcdef2", "t": "Swim"}, now=NOW))
        self.assertIn("Swim", [b["t"] for b in secretary.day(NOW)["blocks"]])  # it shows while it waits
        self.cloud.fail = None
        secretary.ev_retry(now=NOW + 120)
        self.assertEqual(self.cloud.sent[-1]["t"], "Swim")
        self.cloud.fail = urllib.error.HTTPError("u", 400, "no", {}, io.BytesIO(b'{"error":"That event is not here any more."}'))
        self.assertFalse(secretary.apply_cal({**add, "id": "abcdef3"}, now=NOW))

    def test_a_move_on_the_desk_is_sent_once_and_does_not_fight_the_phone(self):
        calhome.sync({"live": True, "at": 5}, self.cloud, NOW)
        a = self.cloud.events[0]
        calhome._write(os.path.join(ROOT, "evmoves.json"), [{"id": "ev-a", "eventId": a["id"], "start": a["s"] + H, "end": a["e"] + H, "updatedAt": 7}])
        self.assertTrue(calhome.moves(secretary._change, secretary._col, self.cloud, NOW))
        self.assertEqual((self.cloud.sent[-1]["op"], self.cloud.sent[-1]["start"]), ("edit", a["s"] + H))
        a["s"], a["e"] = a["s"] + H, a["e"] + H
        calhome.sync({"live": True, "at": 6}, self.cloud, NOW)
        n = len(self.cloud.sent)
        calhome.moves(secretary._change, secretary._col, self.cloud, NOW)
        self.assertEqual(len(self.cloud.sent), n)
        a["s"], a["e"] = a["s"] + 3 * H, a["e"] + 3 * H  # the phone moved it again
        calhome.sync({"live": True, "at": 7}, self.cloud, NOW)
        calhome.moves(secretary._change, secretary._col, self.cloud, NOW)
        self.assertTrue(secretary._col("evmoves")[0]["deleted"])
        calhome.moves(secretary._change, secretary._col, self.cloud, NOW)
        self.assertEqual(len(self.cloud.sent), n)

    def test_who_was_invited_to_a_booking(self):
        r = calhome.booked(NOW, NOW + 86400, self.cloud, "me@example.com")
        self.assertEqual([[g["email"] for g in x["guests"]] for x in r], [["me@example.com", "ann@example.com"]])

    def test_the_minutes_link_goes_into_the_event_here(self):
        import minutes
        calhome.sync({"live": True, "at": 5}, self.cloud, NOW)
        a, kept = self.cloud.events[0], []
        old = minutes.get, minutes._wrote, minutes._api
        minutes.get = lambda mid: {"event": {"id": a["id"], "uid": "a@x", "start": ""}}
        minutes._wrote = lambda mid, gid: kept.append((mid, gid)) or {}
        minutes._api = lambda *x, **k: self.fail("not to Google")
        try:
            minutes.write_calendar("m1")
        finally:
            minutes.get, minutes._wrote, minutes._api = old
        self.assertEqual((self.cloud.sent[-1]["op"], self.cloud.sent[-1]["ref"], kept), ("line", "event:" + a["id"], [("m1", "")]))
        self.assertTrue(self.cloud.sent[-1]["line"].startswith("Minutes (Desk): http"))


if __name__ == "__main__":
    unittest.main()
