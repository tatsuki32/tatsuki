#!/usr/bin/env python3
"""Tatsuki's Desk: study time done on the Mac, from screen time (2026-12-18).

No new tracking: it adds up the minutes desk/screentime_sync.py already keeps (apps from knowledgeC, sites from
Safari and the Chrome/Brave tab log) for the sites and apps on a study list. The list is
desk/data/screentime/study.json ({"sites": [...], "apps": [...]}) and can be changed on the Study & Screen Time
screen. A site matches itself and its subdomains; an app matches by bundle id or shown name (any part, any case).
This is kept apart from the Study log (what was written down by hand or read from a photo): they are shown side by side.
"""
import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screentime_sync as st  # noqa: E402

FILE = "study.json"
DEFAULT = {
    "sites": ["nativecamp.net", "ankiweb.net", "zen.ac.jp", "zen-univ.jp", "duolingo.com", "coursera.org",
              "udemy.com", "khanacademy.org", "italki.com", "cambly.com", "lingq.com", "edx.org"],
    "apps": ["anki", "duolingo", "native camp", "nativecamp"],
}
WORD = re.compile(r"^[a-z0-9][a-z0-9.\- ]{0,60}$")


def settings():
    v = st.read_json(FILE, None)
    return clean(v) if isinstance(v, dict) else {k: list(x) for k, x in DEFAULT.items()}


def clean(v):
    out = {}
    for k in ("sites", "apps"):
        seen = []
        for x in v.get(k) if isinstance(v.get(k), list) else []:
            x = str(x).strip().lower()
            if k == "sites":
                x = re.sub(r"^https?://", "", x).split("/")[0].removeprefix("www.")
            if x and WORD.match(x) and x not in seen:
                seen.append(x)
        out[k] = seen[:60]
    return out


def save(v):
    s = clean(v if isinstance(v, dict) else {})
    st.write_json(FILE, s)
    return s


def site_hit(site, sites):
    site = (site or "").lower().removeprefix("www.")
    return next((s for s in sites if site == s or site.endswith("." + s)), None)


def app_hit(bundle, name, apps):
    b, n = (bundle or "").lower(), (name or "").lower()
    return next((a for a in apps if a in b or a in n), None)


def day(date, days=None, names=None, conf=None):
    """{sec, items:[{name, sec}]} for one date (YYYY-MM-DD), Mac only."""
    days = st.read_json("days.json", {}) if days is None else days
    names = st.read_json("names.json", {}) if names is None else names
    conf = conf or settings()
    got = {}
    mac = (days.get(date) or {}).get("mac") or {}
    sites = dict(mac.get("sites") or {})
    for k, v in st.tab_seconds(date).items():
        sites[k] = sites.get(k, 0) + v
    for site, sec in sites.items():
        s = site_hit(site, conf["sites"])
        if s:
            got[s] = got.get(s, 0) + sec
    for bundle, sec in (mac.get("apps") or {}).items():
        name = st.app_name(bundle, names)
        a = app_hit(bundle, name, conf["apps"])
        if a:
            got[name] = got.get(name, 0) + sec
    items = sorted(({"name": k, "sec": round(v)} for k, v in got.items() if v >= 30), key=lambda r: -r["sec"])
    return {"date": date, "sec": sum(r["sec"] for r in items), "items": items}


def view(today=None):
    """GET /api/studytime: today, yesterday and the last 7 days, plus the list."""
    today = today or dt.datetime.now(st.TZ).date()
    days, names, conf = st.read_json("days.json", {}), st.read_json("names.json", {}), settings()
    week = [day((today - dt.timedelta(days=i)).isoformat(), days, names, conf) for i in range(6, -1, -1)]
    return {"today": week[-1], "yesterday": week[-2], "week": week, "weekSec": sum(d["sec"] for d in week),
            "settings": conf, "hasData": bool(days) or bool(st.tab_status())}


if __name__ == "__main__":
    print(json.dumps(view(), ensure_ascii=False, indent=1))
