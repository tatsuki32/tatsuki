#!/usr/bin/env python3
"""The Mac's side of the Calendar that lives in Secretary's cloud (secretary/src/cal.js, 2027-01-02).

Once the cloud says it is `live` (the switch is thrown there, not here), the events come from it and not from Google's iCal address:
  - sync() takes them when they changed and writes the same two files gcal_ics.py writes (docs/calendar/upcoming.json and
    calendar-range.json), so the alerts, the minutes, the auto-recording and every other reader stay as they are.
  - act() sends a change made on this Mac straight to the cloud. Nothing here writes an event to Google Calendar.
  - once a day a full backup goes to desk/data/calendar-backup/, which the data backup sends to the private repository.
Until then, and if the cloud is never switched, live() is False and everything works the old way.

  python3 desk/calhome.py status    what this Mac knows
  python3 desk/calhome.py compare   the cloud's events beside the old ones (before the switch)
  python3 desk/calhome.py import | live-on | live-off     ask the cloud to read Google now / throw the switch
"""
import datetime
import json
import os
import re
import sys
import threading
import time
import urllib.error

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DESK_DATA_DIR") or os.path.join(ROOT, "data")
KEEP = 60
LOCK = threading.RLock()
writers = [None, None]  # (write the next 8 days, write the year): set by gcal_ics.watch
ZONE = re.compile(r"^[A-Za-z0-9_+/-]{1,60}$")


def _dir():
    return os.environ.get("SECRETARY_DIR") or os.path.join(DATA, "secretary")


def _read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False)
    os.replace(tmp, path)


def state():
    st = _read(os.path.join(_dir(), "home.json"), {})
    return st if isinstance(st, dict) else {}


def _save(**kw):
    with LOCK:
        _write(os.path.join(_dir(), "home.json"), {**state(), **kw})


def live():
    return state().get("live") is True


def _events():
    v = (_read(os.path.join(_dir(), "home-events.json"), {}) or {}).get("events")
    return [e for e in v if isinstance(e, dict) and e.get("id")] if isinstance(v, list) else []


def row(e):
    """One of the cloud's events in the shape gcal_ics.py writes, on this Mac's clock."""
    out = {"id": str(e["id"]), "title": str(e.get("t") or "(No title)"), "allDay": bool(e.get("ad")), "location": str(e.get("loc") or ""),
           "url": str(e.get("url") or ""), "src": str(e.get("src") or "")}
    if e.get("ad"):
        out.update(start=e["sd"], end=e["ed"])
    else:
        one = lambda ms: datetime.datetime.fromtimestamp(ms / 1000).astimezone().isoformat(timespec="seconds")
        out.update(start=one(e["s"]), end=one(e["e"]))
    for k in ("meet", "mine", "done"):
        if e.get(k):
            out[k] = True
    for k in ("link", "note"):
        if e.get(k):
            out[k] = e[k]
    if out["src"] in ("own", "book"):
        out["own"] = True  # made here: it stays at the time he picked, never a To do
    if out["src"] == "book":
        out["meet"] = True  # a call, in his own call room
    return out


def _span(r):
    f = lambda v: datetime.datetime.fromisoformat(v).timestamp()
    return f(r["start"]), f(r["end"])


def rows(lo=None, hi=None, only=None):
    out = []
    for e in _events():
        if only and e.get("src") not in only:
            continue
        r = row(e)
        a, b = _span(r)
        if (hi is None or a < hi) and (lo is None or max(b, a + 1) > lo):
            out.append(r)
    return out


def write(up=None, year=None, now=None):
    """The two files every reader on this Mac uses. The next 8 days move with the date, so this runs every 5 minutes too."""
    import gcal_ics
    up, year = up or writers[0], year or writers[1]
    if not up:
        return None
    now = now or time.time()
    lo, hi = gcal_ics.window(now)
    seen = int(float(state().get("seen") or now) * 1000)  # when the cloud last answered, not when the file was written
    near = gcal_ics.english_titles(rows(lo, hi))
    up({"events": near, "generated_at": time.strftime("%b %-d, %-I:%M %p", time.localtime(seen / 1000)), "fetchedAt": seen, "via": "secretary"})
    if year:
        year({"events": gcal_ics.english_titles(rows(lo - gcal_ics.RANGE_BACK * 86400, lo + gcal_ics.RANGE_AHEAD * 86400))[:gcal_ics.RANGE_MAX], "fetchedAt": seen})
    return len(near)


def sync(home, relay, now=None, force=False):
    """From every beat of the relay: `home` is what the cloud said about its Calendar. True when new events were taken."""
    now = now or time.time()
    if not isinstance(home, dict) or not home.get("live"):
        if live() and isinstance(home, dict):
            _save(live=False)  # switched back: the iCal address is read again
        return False
    st = state()
    if now - float(st.get("seen") or 0) > 60:
        _save(seen=now)
    took = False
    if force or not st.get("live") or st.get("at") != home.get("at"):
        d = relay("GET", "/api/cal/export")
        if not isinstance(d, dict) or not isinstance(d.get("events"), list) or not d.get("live"):
            return False  # what is here stays
        _write(os.path.join(_dir(), "home-events.json"), {"events": [{k: v for k, v in e.items() if k != "guests"} for e in d["events"]]})
        _save(live=True, at=d.get("at"), seen=now)
        write(now=now)
        took = True
    day = time.strftime("%Y-%m-%d", time.localtime(now))
    if st.get("backup") != day:
        try:
            backup(relay, day)
        except Exception as e:  # noqa: BLE001 -- tried again on the next beat of the next hour
            print("calendar backup:", type(e).__name__, file=sys.stderr, flush=True)
    return took


def backup(relay, day):
    if time.time() - float(state().get("backupTry") or 0) < 3600:
        return
    _save(backupTry=time.time())
    b = (relay("GET", "/api/cal/backup") or {}).get("backup")
    if not isinstance(b, dict) or not isinstance(b.get("rows"), list):
        return
    folder = os.path.join(DATA, "calendar-backup")
    _write(os.path.join(folder, day + ".json"), b)
    for old in sorted(f for f in os.listdir(folder) if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.json", f))[:-KEEP]:
        os.remove(os.path.join(folder, old))
    _save(backup=day)


def zone():
    try:
        import tz_follow
        z = str(tz_follow.mac_tz() or "")
    except Exception:  # noqa: BLE001
        z = ""
    return z if ZONE.match(z) else ""


def act(item, relay):
    """A change made on this Mac. (True, "") when the cloud kept it, (False, why) when it never will, (None, why) for a trouble that passes."""
    try:
        r = relay("POST", "/api/cal/act", {**{k: v for k, v in item.items() if k not in ("kind", "oid")}, "tz": zone()})
    except urllib.error.HTTPError as e:
        try:
            why = str(json.load(e).get("error") or "")
        except (ValueError, OSError, AttributeError):
            why = ""
        return (False if e.code == 400 else None), why
    except (OSError, ValueError) as e:
        return None, type(e).__name__
    return (True, "") if r and r.get("ok") else (None, "offline")


def booked(lo, hi, relay, me):
    """Bookings with who was invited, for the thank-you mail (minutes_mail.py). Asked for each time: addresses are not kept in the files."""
    out = []
    for e in (relay("GET", "/api/cal/export") or {}).get("events") or []:
        if e.get("src") != "book" or not e.get("guests") or not (e["s"] < hi * 1000 and e["e"] > lo * 1000):
            continue
        gs = [{"email": str(g.get("email") or "").lower(), "status": "ACCEPTED", "room": False} for g in e["guests"] if isinstance(g, dict)]
        out.append({**row(e), "owner": me, "guests": [{"email": me, "status": "ORGANIZER", "room": False}, *gs]})
    return out


def moves(change, col, relay, now=None):
    """"Later" and "Change time" on the Desk's own screens (evmoves) become a change of the event in the cloud, once. A move the
    phone has changed since is dropped here, so the Desk does not put the old time back."""
    sent, rec = dict(state().get("moves") or {}), {str(e["id"]): e for e in _events()}
    drop, dirty = [], False
    for m in col("evmoves"):
        mid, eid, ver = str(m.get("id") or ""), str(m.get("eventId") or ""), m.get("updatedAt") or 0
        e = rec.get(eid)
        if not mid or not e or e.get("ad"):
            continue
        if sent.get(mid) != ver:
            aid = "mv" + re.sub(r"[^a-z0-9]", "", f"{ver:x}" if isinstance(ver, int) else "")[-14:]
            if m.get("deleted"):
                if mid not in sent:
                    continue
                item = {"act": "ev", "op": "back", "id": aid, "ref": "event:" + eid}
            elif isinstance(m.get("start"), (int, float)) and isinstance(m.get("end"), (int, float)):
                item = {"act": "ev", "op": "edit", "id": aid, "ref": "event:" + eid, "t": "", "start": int(m["start"]), "min": max(5, round((m["end"] - m["start"]) / 60000))}
            else:
                continue
            ok, _ = act(item, relay)
            if ok is not None:
                sent[mid], dirty = ver, True
        elif not m.get("deleted") and (abs(e["s"] - m.get("start", 0)) >= 60000):
            drop.append(mid)
    if dirty:
        _save(moves=dict(list(sent.items())[-300:]))
    elif drop:
        ms = int((now or time.time()) * 1000)

        def gone(items):
            for m in items:
                if str(m.get("id")) in drop:
                    m.update(deleted=True, updatedAt=ms)
                    sent[str(m["id"])] = ms
        change(gone, "evmoves")
        _save(moves=sent)
    return dirty


if __name__ == "__main__":
    import secretary
    cmd = (sys.argv[1:] or ["status"])[0]
    if cmd == "status":
        print(json.dumps({**{k: v for k, v in state().items() if k != "moves"}, "events": len(_events())}, indent=1))
    elif cmd == "compare":
        print(json.dumps(secretary.relay("GET", "/api/cal/home"), ensure_ascii=False, indent=1))
    elif cmd in ("import", "live-on", "live-off"):
        print(json.dumps(secretary.relay("POST", "/api/cal/home", {"op": "import"} if cmd == "import" else {"op": "live", "on": cmd == "live-on"}), ensure_ascii=False, indent=1))
    else:
        print(__doc__)
        sys.exit(2)
