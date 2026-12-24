#!/usr/bin/env python3
"""Tatsuki's Desk — Screen Nudge: the screen turns gray while a Not-work app or site stays in front.

He asked for it on 2026-12-24: "when I am on YouTube or social media too long and do not notice (ADHD), bother me:
make the screen gray, get in the way, and give the colour back when I go back to work."

The work is split in two:
- this module decides the rules and writes them to desk/data/glance/nudge/rules.json every minute (server, 4747 only):
  which sites and apps are Not work (Glance's own Work / Not work list, glance/apps.json, plus a built-in list of
  video and social media sites; what he marked Work himself wins), the days and hours, the steps;
- ~/Applications/TatsukiNudge.app (desk/app/nudge.swift, launchd com.tatsuki.desk.nudge, `bash desk/nudge-setup.sh`)
  looks at the app in front every second and does the rest: grayscale after steps[0] minutes, a dark frame and a bar
  after steps[1], a dim after steps[2], the colour back about two seconds after leaving. It writes status.json and one
  line per run in events.jsonl, which view() reads for the Glance page.

No AI, no camera, nothing leaves the Mac. A site is its host name only.

  python3 desk/screen_nudge.py rules     write rules.json now and print it
  python3 desk/screen_nudge.py status    what the app is doing, and today's runs
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DESK_DATA") or os.environ.get("DESK_DATA_DIR") or os.path.join(ROOT, "data")
GLANCE = os.environ.get("GLANCE_DIR") or os.path.join(DATA, "glance")
DIR = os.environ.get("NUDGE_DIR") or os.path.join(GLANCE, "nudge")
APP = os.path.expanduser("~/Applications/TatsukiNudge.app")
SETUP = os.path.join(ROOT, "nudge-setup.sh")
LOCK = threading.Lock()

# Video and social media sites that count as Not work even before Glance has sorted them. He can mark any of them
# Work on the Glance page (Apps), and that wins (e.g. Instagram while posting for work, with "I need 10 min" too).
SITES = ["youtube.com", "youtu.be", "tiktok.com", "instagram.com", "facebook.com", "x.com", "twitter.com", "threads.net",
         "threads.com", "reddit.com", "nicovideo.jp", "nico.ms", "twitch.tv", "netflix.com", "primevideo.com", "abema.tv",
         "tver.jp", "9gag.com", "pinterest.com", "tumblr.com", "bilibili.com", "vk.com", "kick.com"]
APPS = ["com.valvesoftware.steam", "com.netflix.Netflix", "com.burbn.instagram", "com.atebits.Tweetie2"]
DAYS = (0, 1, 3, 4)  # Monday = 0. Wednesday, Saturday and Sunday are his rest days (.claude/rules/rest-days.md)
DEFAULTS = {"on": True, "days": list(DAYS), "from": 4 * 60, "to": 20 * 60, "steps": [5, 10, 15], "escapeMin": 10,
            "escapePerHour": 1, "resetSecs": 60, "pauseUntil": 0}
KEEP_EVENTS = 90 * 86400


def path(*parts):
    return os.path.join(DIR, *parts)


def read_json(p, default):
    try:
        with open(p, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, type(default)) else default
    except (OSError, ValueError):
        return default


def write_json(p, value):
    os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(p), prefix=".", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def clean_settings(raw, base=None):
    out = json.loads(json.dumps(base or DEFAULTS))
    raw = raw if isinstance(raw, dict) else {}
    isint = lambda v: isinstance(v, int) and not isinstance(v, bool)
    if isinstance(raw.get("on"), bool):
        out["on"] = raw["on"]
    if isinstance(raw.get("days"), list) and all(isint(d) and 0 <= d <= 6 for d in raw["days"]):
        out["days"] = sorted(set(raw["days"]))
    for k in ("from", "to"):
        if isint(raw.get(k)) and 0 <= raw[k] <= 24 * 60:
            out[k] = raw[k]
    st = raw.get("steps")
    if isinstance(st, list) and len(st) == 3 and all(isint(x) and 1 <= x <= 120 for x in st) and st[0] < st[1] < st[2]:
        out["steps"] = st
    if isint(raw.get("escapeMin")) and 1 <= raw["escapeMin"] <= 60:
        out["escapeMin"] = raw["escapeMin"]
    if isint(raw.get("escapePerHour")) and 0 <= raw["escapePerHour"] <= 6:
        out["escapePerHour"] = raw["escapePerHour"]
    if isinstance(raw.get("pauseUntil"), (int, float)) and not isinstance(raw.get("pauseUntil"), bool):
        out["pauseUntil"] = int(raw["pauseUntil"])
    return out


def settings():
    return clean_settings(read_json(path("settings.json"), {}))


def lists(apps):
    """(notSites, notApps, workSites) from Glance's Work / Not work list and the built-in one."""
    not_sites, not_apps, work_sites = set(SITES), set(APPS), set()
    for key, a in (apps or {}).items():
        a = a if isinstance(a, dict) else {}
        kind, mine = a.get("c"), a.get("by") == "me"
        if key.startswith("site:"):
            host = key[5:].lower()
            if kind == "not":
                not_sites.add(host)
            elif kind == "work" and mine:  # only his own choice overrides the built-in list
                work_sites.add(host)
                not_sites.discard(host)
        elif key.startswith("app:"):
            bundle = key[4:]
            if kind == "not":
                not_apps.add(bundle)
            elif kind == "work" and mine:
                not_apps.discard(bundle)
    return sorted(not_sites), sorted(not_apps), sorted(work_sites)


def rules(s=None, apps=None, demo_until=0):
    s = s or settings()
    apps = read_json(os.path.join(GLANCE, "apps.json"), {}) if apps is None else apps
    not_sites, not_apps, work_sites = lists(apps)
    return {**s, "notSites": not_sites, "notApps": not_apps, "workSites": work_sites,
            "demoUntil": demo_until or read_json(path("rules.json"), {}).get("demoUntil", 0)}


def write_rules(demo_until=0):
    r = rules(demo_until=demo_until)
    old = read_json(path("rules.json"), None)
    if old != r:  # the app rereads the file when it changes; same content, no write
        with LOCK:
            write_json(path("rules.json"), r)
    return r


# ---------- what the app did ----------

def events(now=None, days=1):
    now = now or time.time()
    out = []
    try:
        with open(path("events.jsonl"), encoding="utf-8") as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if isinstance(e, dict) and now - e.get("end", 0) < days * 86400:
                    out.append(e)
    except OSError:
        pass
    return out


def trim(now=None):
    """Keep 90 days of events.jsonl."""
    now = now or time.time()
    keep = events(now, 90)
    try:
        if os.path.getsize(path("events.jsonl")) < 200_000:
            return
    except OSError:
        return
    with LOCK:
        with open(path("events.jsonl"), "w", encoding="utf-8") as f:
            for e in keep:
                f.write(json.dumps(e) + "\n")


def running(st, now):
    return bool(st) and now - st.get("at", 0) < 30


def view(now=None):
    now = now or time.time()
    s = settings()
    st = read_json(path("status.json"), {})
    midnight = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    today = [e for e in events(now, 1) if e.get("end", 0) >= midnight]
    gray = sum(max(0, e.get("secs", 0) - s["steps"][0] * 60) for e in today)
    by = {}
    for e in today:
        k = (e.get("key") or "").split(":", 1)[-1]
        by[k] = by.get(k, 0) + 1
    return {"settings": s, "installed": os.path.isdir(APP), "running": running(st, now),
            "grayOK": st.get("grayOK", True), "level": st.get("level", 0) if running(st, now) else 0,
            "notSecs": st.get("notSecs", 0), "escapeUntil": st.get("escapeUntil", 0),
            "today": {"runs": len(today), "grayS": int(gray), "top": sorted(by.items(), key=lambda kv: -kv[1])[:3]},
            "sites": rules(s)["notSites"]}


def put_settings(rec):
    with LOCK:
        s = clean_settings(rec, settings())
        write_json(path("settings.json"), s)
    write_rules()
    return 200, view()


def demo(now=None):
    """15 seconds: gray, then the frame and the bar, then the dim. The app does it by itself and stops."""
    now = now or time.time()
    write_rules(demo_until=int(now) + 15)
    return 200, view(now)


def setup():
    """Builds the app when it is missing or older and starts it (launchd). A minute at most."""
    try:
        r = subprocess.run(["bash", SETUP], capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 500, {"error": f"Could not set it up: {type(e).__name__}"}
    if r.returncode != 0:
        return 500, {"error": (r.stderr or r.stdout).strip()[-300:] or "Could not set it up"}
    write_rules()
    return 200, view()


def watch():
    """The server's loop (4747 only): rules every minute, the event log trimmed once a day."""
    last_trim = 0
    while True:
        try:
            write_rules()
            if time.time() - last_trim > 86400:
                trim()
                last_trim = time.time()
        except Exception as e:  # one bad file must not end the watch
            print("screen_nudge:", type(e).__name__, e, file=sys.stderr, flush=True)
        time.sleep(60)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "rules":
        print(json.dumps(write_rules(), ensure_ascii=False, indent=1))
    elif cmd == "status":
        print(json.dumps(view(), ensure_ascii=False, indent=1))
    else:
        print(__doc__)
