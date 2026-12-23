"""Keep the daily "Replies + messages" calendar events at 5:00 and 16:00 local time when the Mac changes country.

The Mac sets its time zone from where it is. Google pins an event to one time zone, so an event made in
Ho Chi Minh would show up at 23:00 in Berlin. Every 5 minutes (port 4747 only) this reads the Mac's time
zone and, when it changed, moves the events in desk/data/replywin/calendar.json to the same hours in the
new zone. It only touches those event ids. Writing uses the Google Calendar permission of Minutes
(keychain tatsuki-desk-gcal-write, `python3 desk/minutes.py auth`).

    python3 desk/tz_follow.py status|once
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
CONF = os.path.join(os.environ.get("DESK_DATA_DIR") or os.path.join(HERE, "data"), "replywin", "calendar.json")
EVERY = 300
RETRY = 3600


def mac_tz():
    try:
        p = os.readlink("/etc/localtime")
    except OSError:
        return ""
    return p.split("zoneinfo/", 1)[1] if "zoneinfo/" in p else ""


def _load():
    try:
        with open(CONF, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(c):
    tmp = CONF + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(c, f, ensure_ascii=False, indent=1)
    os.replace(tmp, CONF)


def _end(hm, minutes):
    h, m = map(int, hm.split(":"))
    t = h * 60 + m + minutes
    return f"{t // 60 % 24:02d}:{t % 60:02d}"


def once(now=None):
    """Move the events if the Mac's time zone differs from the one they were set in. Returns a short note."""
    now = now or time.time()
    c = _load()
    tz = mac_tz()
    if not c.get("events") or not tz:
        return "nothing to do"
    if c.get("tz") == tz:
        return "same time zone: " + tz
    if c.get("failedAt") and c.get("failedTz") == tz and now - c["failedAt"] < RETRY:
        return "waiting to retry"
    import minutes
    first = c.get("first", "2026-12-24")
    mins = int(c.get("minutes", 30))
    try:
        for key, eid in c["events"].items():
            hm = c.get("hours", {}).get(key)
            if not hm:
                continue
            minutes._api("PATCH", f"{minutes.CAL_API}/calendars/primary/events/{eid}?sendUpdates=none", {
                "start": {"dateTime": f"{first}T{hm}:00", "timeZone": tz},
                "end": {"dateTime": f"{first}T{_end(hm, mins)}:00", "timeZone": tz}})
    except Exception as e:  # no permission yet, offline, event deleted: keep the old zone and try again later
        c.update(failedAt=now, failedTz=tz, error=str(e)[:200])
        _save(c)
        return "not moved: " + c["error"]
    old = c.get("tz")
    c.update(tz=tz, movedAt=now, movedFrom=old)
    for k in ("failedAt", "failedTz", "error"):
        c.pop(k, None)
    _save(c)
    return f"moved from {old} to {tz}"


def watch():
    while True:
        try:
            once()
        except Exception:
            pass
        time.sleep(EVERY)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "once":
        print(once())
    else:
        print(json.dumps({"mac": mac_tz(), **_load()}, ensure_ascii=False, indent=1))
