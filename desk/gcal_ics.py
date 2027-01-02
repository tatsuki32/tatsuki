#!/usr/bin/env python3
"""The Desk's Calendar, read straight from Google Calendar's secret iCal address (no Claude, no connector).

The address(es) live in the keychain (service tatsuki-desk-gcal-ics, one or more https URLs separated by spaces), the same
ones tg_notify.py uses. The server (4747 only) reads them every 5 minutes and writes docs/calendar/upcoming.json,
in the same shape write_feed.py makes: today and the next 7 days, title, start, end, all-day, location.
No description and no guests are kept: from them only two marks come out, `meet` (there is a Meet, Zoom, Teams or Webex link)
and `mine` (the calendar's own address made the event or said yes to it, or it has no guests on that same calendar), for Transcribe's auto-recording:
anyone can put an invitation on a calendar, so one nobody answered never starts anything. Without an address nothing is written and the last calendar stays.
If one address fails, the last good calendar stays and the reason is kept in memory only (the URL is a secret).

  python3 desk/gcal_ics.py once     read now and write the Desk's calendar
  python3 desk/gcal_ics.py status   is an address saved, when it was last read, and the last error

English titles (2026-11-30): the Desk's screen is in English, so a title with Japanese or Chinese letters is shown in
English (`english_titles`, Translate's engine and cache: a title is translated once). The original stays in `titleOrig`.
Google itself is not changed here (the user's own events were renamed once, by hand, on 2026-11-30).
"""
import json
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

import tg_notify as ics  # unfold, parse_dt, occurrences, keychain

EVERY = 5 * 60
DAYS = 8  # today + the next 7 days, like the old hourly import
RANGE_BACK, RANGE_AHEAD, RANGE_MAX = 31, 366, 12000  # the Secretary's Calendar views (week, month, list): a month back, a year ahead
_state = {"at": 0, "ok": 0, "error": "", "count": 0}


GUEST = re.compile(r"mailto:([^\s;,:]+@[^\s;,:]+)\s*$", re.I)
# a link to join, not a link about the service (a help page in an invitation is not a meeting)
MEET = re.compile(r"https?://(?:[\w-]+\.)*(?:meet\.google\.com/[a-z]{3}-|meet\.google\.com/lookup/|zoom\.us/(?:j|my|w|s)/|teams\.microsoft\.com/(?:l/meetup-join|meet/)"
                  r"|teams\.live\.com/meet/|webex\.com/(?:meet/|[\w./-]*j\.php))", re.I)
MEET_FIELDS = ("LOCATION", "DESCRIPTION", "X-GOOGLE-CONFERENCE", "X-GOOGLE-HANGOUT", "URL")


OWN_URL = re.compile(r"^/calendar/ical/([^/]+)/private-[^/]+/basic\.ics$")


def owner_of(url):
    """Whose calendar a saved address is: Google writes it in the secret address itself. "" for anything else (another host,
    a public or shared calendar). Never taken from the feed's own text, which whoever makes the feed can choose."""
    u = urllib.parse.urlsplit(url)
    m = OWN_URL.match(u.path)
    who = urllib.parse.unquote(m.group(1)).lower() if m and u.scheme == "https" and u.netloc == "calendar.google.com" else ""
    return who if re.fullmatch(r"[^@\s]+@[^@\s]+", who) and not who.endswith("calendar.google.com") else ""


def parse(text, guests=False, owner=""):
    """VEVENTs with what the calendar shows: uid, summary, start, end, all_day, location, rrule, exdates, rid, cancelled.
    owner is owner_of(the address it came from). guests=True (minutes_mail only, in memory) adds the invited addresses; the Desk's calendar never keeps them."""
    out, cur = [], None
    for line in ics.unfold(text):
        if line == "BEGIN:VEVENT":
            cur = {"exdates": set(), "own": owner}
        elif line == "END:VEVENT":
            if cur and cur.get("start"):
                out.append(cur)
            cur = None
        elif cur is not None and ":" in line:
            head, value = line.split(":", 1)
            name, *ps = head.split(";")
            if name in MEET_FIELDS and MEET.search(value):
                cur["meet"] = True
                mu = re.search(MEET.pattern + r"[^\s<>\"\\]*", value, re.I)
                if mu and (name == "X-GOOGLE-CONFERENCE" or "meeturl" not in cur):
                    cur["meeturl"] = mu.group(0)[:500]  # the link to join (2026-12-26: he wants it on his phone)
            if name == "DESCRIPTION":
                cur["desc"] = _desc_text(value)
            if name == "DESCRIPTION" and "link" not in cur:
                # only the "Link: https://…" line the Secretary writes for him (2026-12-26); other links in invitations are not kept
                m = re.search(r"(?:^|\\n)Link: (https://[^\s<>\"\\]+)", value)
                if m and not MEET.search(m.group(1)):
                    cur["link"] = m.group(1)[:500]
            if name in ("ATTENDEE", "ORGANIZER"):
                cur["people"] = True
                g = GUEST.search(line)
                if g and owner and g.group(1).lower() == owner:
                    up = re.sub(r'"[^"]*"', "", line[:g.start()]).upper()
                    st = re.search(r"PARTSTAT=([A-Z-]+)", up)
                    cur.setdefault("answers", set()).add("ORGANIZER" if name == "ORGANIZER" else st.group(1) if st else "")
                cur["organizers"] = cur.get("organizers", 0) + (name == "ORGANIZER")
            params = dict(p.split("=", 1) for p in ps if "=" in p)
            text_value = value.replace("\\,", ",").replace("\\;", ";").replace("\\n", " ").replace("\\\\", "\\")
            if guests and name in ("ATTENDEE", "ORGANIZER"):
                g = GUEST.search(line)
                if g:
                    up = re.sub(r'"[^"]*"', "", line[:g.start()]).upper()  # a name in quotes cannot pretend to be an answer
                    st = re.search(r"PARTSTAT=([A-Z-]+)", up)
                    cur.setdefault("guests", []).append({"email": g.group(1).lower(), "status": "ORGANIZER" if name == "ORGANIZER" else st.group(1) if st else "",
                                                         "room": bool(re.search(r"CUTYPE=(RESOURCE|ROOM|GROUP)", up))})
                continue
            try:
                if name == "UID":
                    cur["uid"] = value
                elif name == "SUMMARY":
                    cur["summary"] = text_value
                elif name == "LOCATION":
                    cur["location"] = text_value
                elif name == "DTSTART":
                    cur["start"], cur["all_day"] = ics.parse_dt(value, params)
                elif name == "DTEND":
                    cur["end"] = ics.parse_dt(value, params)[0]
                elif name == "RRULE":
                    cur["rrule"] = dict(p.split("=", 1) for p in value.split(";") if "=" in p)
                elif name == "EXDATE":
                    for v in value.split(","):
                        cur["exdates"].add(int(ics.parse_dt(v, params)[0].timestamp()))
                elif name == "RECURRENCE-ID":
                    cur["rid"] = int(ics.parse_dt(value, params)[0].timestamp())
                elif name == "STATUS":
                    cur["cancelled"] = value.strip().upper() == "CANCELLED"
            except ValueError:
                continue
    return out


def _desc_text(v):
    """An event's notes as plain text with line breaks (Google puts simple HTML in them)."""
    import html as _h
    t = v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")
    t = re.sub(r'(?is)<a\s[^>]*href="(https?://[^"]+)"[^>]*>(.*?)</a>',
               lambda m: m.group(1) if re.sub(r"<[^>]+>", "", m.group(2)).strip() in ("", m.group(1)) else re.sub(r"<[^>]+>", "", m.group(2)).strip() + " " + m.group(1), t)
    t = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", t)
    t = _h.unescape(re.sub(r"<[^>]+>", "", t))
    return "\n".join(ln.rstrip() for ln in t.splitlines()).strip()[:4000]


def _his(e):
    """Made by him (or nobody else on it): only then are its notes his words, not someone else's invitation."""
    if not e.get("own"):
        return False
    return not e.get("people") or "ORGANIZER" in (e.get("answers") or set())


def _mine(e):
    """Made or accepted by the calendar's own address, or an event with no one else on it. Anything unclear is a no."""
    said = e.get("answers") or set()
    if not e.get("own"):  # a shared or subscribed calendar: whose answers these are is not known
        return False
    if not e.get("people"):
        return True
    return bool(said) and said <= {"ACCEPTED", "ORGANIZER"} and e.get("organizers", 0) <= 1  # every answer is a yes


def _row(e, ts):
    row = _plain_row(e, ts)
    return {**row, "guests": e["guests"], "owner": e.get("own", "")} if e.get("guests") else row


def _plain_row(e, ts):
    start = datetime.fromtimestamp(ts, e["start"].tzinfo)
    length = (e["end"] - e["start"]) if e.get("end") else timedelta(0)
    end = start + length
    uid = e.get("uid") or "event"
    if e.get("all_day"):
        s, en = start.date().isoformat(), end.date().isoformat()
        return {"id": f"{uid}_{s}", "title": e.get("summary") or "(No title)", "start": s, "end": en or s,
                "allDay": True, "location": e.get("location", ""), "url": "", **({"link": e["link"]} if e.get("link") and _mine(e) else {}), **({"note": e["desc"]} if e.get("desc") and _his(e) else {})}
    s, en = start.astimezone(), end.astimezone()  # the Mac's own time zone, like the rest of the Desk
    marks = {k: True for k, v in (("meet", e.get("meet")), ("mine", _mine(e))) if v}
    if e.get("link") and _mine(e):
        marks["link"] = e["link"]
    if e.get("desc") and _his(e):
        marks["note"] = e["desc"]
    return {"id": f"{uid}_{int(ts)}", "title": e.get("summary") or "(No title)", "start": s.isoformat(timespec="seconds"),
            "end": en.isoformat(timespec="seconds"), "allDay": False, "location": e.get("location", ""),
            "url": e.get("meeturl", "") if _mine(e) else "", **marks}


def events(evs, lo, hi):
    """Rows for the Desk's calendar: events that overlap [lo, hi) (epoch seconds), sorted by start."""
    moved = {}
    for e in evs:
        if e.get("rid") is not None and e.get("uid"):
            moved.setdefault(e["uid"], set()).add(e["rid"])
    out = []
    for e in evs:
        if e.get("cancelled") or (e.get("summary") or "").startswith("☑️"):  # ☑️: Desk's own tasks (task_calendar.py)
            continue
        length = (e["end"] - e["start"]).total_seconds() if e.get("end") else 0
        if e.get("rid") is not None:
            ts = e["start"].timestamp()
            if ts < hi and ts + max(length, 1) > lo:
                out.append(_row(e, ts))
            continue
        for ts in ics.occurrences(e, lo - max(length, 0), hi):  # an event that began before lo can still be on today
            if ts + max(length, 1) <= lo or ts in moved.get(e.get("uid"), ()):
                continue
            out.append(_row(e, ts))
    out.sort(key=lambda r: (r["start"][:10], not r["allDay"], r["start"]))
    return out


CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
MAX_NEW = 20  # titles sent to the translator in one pass; the rest wait for the next one (5 minutes)


def english_titles(rows, tr=None):
    """Rows whose title has CJK letters get an English `title` and keep the original in `titleOrig`.
    `tr(text) -> str` translates; a failure keeps the original. Each distinct title is translated once."""
    if tr is None:
        tr = _translate_en
    done, new = {}, 0
    for r in rows:
        t = r.get("title") or ""
        if not CJK.search(t):
            continue
        if t not in done:
            if new >= MAX_NEW:
                continue
            try:
                done[t] = (tr(t) or "").strip()
            except Exception:  # noqa: BLE001 - a title that cannot be translated stays as it is
                done[t] = ""
            new += 1
        en = done[t]
        if en and en != t:
            r["titleOrig"], r["title"] = t, en
    return rows


def _translate_en(text):
    import translate
    return translate.translate(text, to="en", source=None)["result"]


def window(now=None):
    now = now or time.time()
    day = datetime.fromtimestamp(now).astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    return day.timestamp(), (day + timedelta(days=DAYS)).timestamp()


def urls():
    return [u for u in (ics.keychain(ics.ICS_SERVICE) or "").split() if u.startswith("https://")]


def once(write, write_range=None):
    """Read every saved address; write(doc) only when all of them were read. Returns the number of events or None.
    write_range(doc) gets the same events for a month back and a year ahead (the Secretary's week, month and list views)."""
    import calhome
    if calhome.live():  # the events live in Secretary now: its copy, not Google's address
        n = calhome.write(write, write_range)
        _state.update(at=time.time(), ok=time.time(), error="", count=n or 0)
        return n
    found = urls()
    _state["at"] = time.time()
    if not found:
        _state["error"] = "No iCal address in the keychain"
        return None
    evs = []
    for u in found:
        try:
            with urllib.request.urlopen(u, timeout=30) as r:
                evs += parse(r.read().decode("utf-8", "replace"), owner=owner_of(u))
        except (OSError, ValueError) as e:
            _state["error"] = f"Could not read the calendar ({type(e).__name__})"  # never the URL: it is the secret
            return None
    lo, hi = window()
    rows = english_titles(events(evs, lo, hi))
    write({"events": rows, "generated_at": time.strftime("%b %-d, %-I:%M %p"), "fetchedAt": int(time.time() * 1000),
           "via": "ical"})
    _state.update(ok=time.time(), error="", count=len(rows))
    if write_range:
        far = english_titles(events(evs, lo - RANGE_BACK * 86400, lo + RANGE_AHEAD * 86400))[:RANGE_MAX]
        write_range({"events": far, "fetchedAt": int(time.time() * 1000)})
    return len(rows)


def status():
    return {"saved": bool(urls()), "lastTry": int(_state["at"]), "lastOk": int(_state["ok"]),
            "events": _state["count"], "error": _state["error"]}


def watch(write, write_range=None):
    import calhome
    calhome.writers[:] = [write, write_range]
    while True:
        try:
            once(write, write_range)
        except Exception as e:  # noqa: BLE001 — one bad feed must not stop the thread
            _state["error"] = f"Calendar import failed ({type(e).__name__})"
        time.sleep(EVERY)


def _write_with_server(doc):
    from server import put_doc, rebuild_feed
    put_doc("calendar", "upcoming", doc)
    rebuild_feed("calendar")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "once":
        n = once(_write_with_server)
        print(json.dumps({"events": n, **status()}, ensure_ascii=False))
        sys.exit(0 if n is not None else 1)
    elif cmd == "status":
        print(json.dumps(status(), ensure_ascii=False))
    else:
        print(__doc__)
        sys.exit(2)
