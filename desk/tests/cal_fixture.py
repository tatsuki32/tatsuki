"""A made-up day for the Calendar page (secretary/public/cal.html): events, tasks and one task placed on a time.
Nothing here is real. Used by desk/tests/test_secretary_cal.py and the `desk-secretary-test` server."""
import json
import os
import time


def _iso(ts):
    lt = time.localtime(ts)
    off = -(time.altzone if lt.tm_isdst > 0 else time.timezone)
    return time.strftime("%Y-%m-%dT%H:%M:%S", lt) + "%s%02d:%02d" % ("+" if off >= 0 else "-", abs(off) // 3600, abs(off) % 3600 // 60)


def day0(now=None):
    lt = time.localtime(now or time.time())
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))


def events(now=None):
    d = day0(now)

    def ev(i, title, h1, m1, h2, m2, day=0, **x):
        s = d + day * 86400 + h1 * 3600 + m1 * 60
        return {"id": "fx%d_%d" % (i, int(s)), "title": title, "start": _iso(s), "end": _iso(d + day * 86400 + h2 * 3600 + m2 * 60),
                "allDay": False, "location": "", "meet": False, "mine": True, "url": "", **x}
    return [ev(1, "Morning walk", 4, 45, 5, 45), ev(2, "Replies + messages", 6, 0, 6, 30),
            ev(3, "Client call", 9, 0, 9, 50, meet=True, url="https://meet.example/abc-defg-hij"),
            ev(4, "Lunch", 12, 0, 12, 40), ev(5, "Dinner with a friend (booked)", 18, 0, 20, 0, location="Riverside Cafe"),
            ev(6, "Evening wind-down", 20, 45, 21, 30), ev(7, "10 min Get ready", 1, 0, 1, 10),
            ev(8, "Saturday morning out (booked)", 7, 0, 9, 0, day=1, location="Old Market"), ev(9, "Evening wind-down", 20, 45, 21, 30, day=1),
            {"id": "fxall", "title": "Rent due", "start": time.strftime("%Y-%m-%d", time.localtime(d)),
             "end": time.strftime("%Y-%m-%d", time.localtime(d + 86400 + 3600)), "allDay": True, "mine": True}]


def tasks(now=None):
    n = int((now or time.time()) * 1000)
    d = int(day0(now) * 1000)
    base = {"status": "notyet", "createdAt": n - 3 * 86400000, "updatedAt": n - 86400000, "deleted": False}
    return [{**base, "id": "fxt1", "title": "Write the proposal draft", "status": "doing", "estMin": 50, "slot": {"start": d + 10 * 3600000 + 600000, "min": 50},
             "clear": {"first": "Open the outline."}},
            {**base, "id": "fxt2", "title": "Read chapter 3", "due": d + 12 * 3600000, "estMin": 25, "clear": {"first": "Open the book at the bookmark."}},
            {**base, "id": "fxt3", "title": "Book one lesson", "planDate": d + 12 * 3600000, "estAi": 15},
            {**base, "id": "fxt4", "title": "Tidy the desk", "status": "doing"}]


def write(root, now=None):
    os.makedirs(os.path.join(root, "docs", "calendar"), exist_ok=True)
    with open(os.path.join(root, "docs", "calendar", "upcoming.json"), "w") as f:
        json.dump({"events": events(now)}, f)
    path = os.path.join(root, "tasks.json")
    have = []
    if os.path.exists(path):
        with open(path) as f:
            have = json.load(f)
    with open(path, "w") as f:
        json.dump(have + tasks(now), f)
