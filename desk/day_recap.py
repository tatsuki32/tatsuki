#!/usr/bin/env python3
"""Tatsuki's Desk: Today recap, the evening notification (2026-12-25, Idea Ears "daily-wrap-up").

The Home card and the #recap day list count on the page itself (wins, tasks, timelog it already has). This file
does the one thing the page cannot: once a day, by this Mac's clock from 20:30 (until bed at 21:30), a silent Mac
notification "Today: 7 done · 3h 05m worked". It is apart from the Notices ring hours (8:00-17:00) and never rings.

Reads desk/data/ only (wins, tasks, timelog, reports) and sends nothing anywhere. Keeps the day it last showed and
its two settings in desk/data/dayrecap/. Days are Ho Chi Minh days, the way the Desk keys wins.

  python3 desk/day_recap.py status     today's numbers and whether it would show now (shows nothing)
  python3 desk/day_recap.py test       show the notification now
"""
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DESK_DATA_DIR") or os.path.join(ROOT, "data")
DIR = os.environ.get("DAYRECAP_DIR") or os.path.join(DATA, "dayrecap")
HCMC = timezone(timedelta(hours=7))
DEFAULTS = {"on": True, "at": "20:30"}
UNTIL = "21:30"  # bed: nothing after this
NOT_DONE = {"dropped"}  # a decision not to do something is kept in Wins but is not "done"
REPLY_TITLE = re.compile(r"^(Email reply|Email nudge|メール返信|メール催促|WhatsApp返信|WhatsApp催促|LINE返信|WhatsApp reply|LINE reply|Follow up)", re.I)


def _read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, type(default)) else default
    except (OSError, ValueError):
        return default


def _write(name, value):
    os.makedirs(DIR, exist_ok=True)
    p = os.path.join(DIR, name)
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(p + ".tmp", p)


def _rows(name):
    v = _read(os.path.join(DATA, name), [])
    return [x for x in (v if isinstance(v, list) else []) if isinstance(x, dict)]


def hcmc_day(ms):
    try:
        return datetime.fromtimestamp(float(ms) / 1000, HCMC).date().isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def day_bounds(d):
    a = datetime.fromisoformat(d).replace(tzinfo=HCMC)
    return int(a.timestamp() * 1000), int((a + timedelta(days=1)).timestamp() * 1000)


def is_reply(t):
    try:
        import replywin
        return bool(replywin.reply_kind(t))
    except Exception:  # replywin missing in a test copy: fall back to the title words
        return t.get("source") in ("mail", "whatsapp", "line", "lifeos-02") or bool(REPLY_TITLE.match(str(t.get("title") or "")))


def done(d, wins=None, tasks=None, reports=None):
    """What counts as done on day d, the way the page's Wins list counts it: {tasks, events, self, claude, replies, total}."""
    wins = _rows("wins.json") if wins is None else wins
    tasks = _rows("tasks.json") if tasks is None else tasks
    if reports is None:
        rep = _read(os.path.join(DATA, "docs", "reports", d + ".json"), {})
        reports = [rep] if rep else []
    by_task = {t.get("id"): t for t in tasks}
    out = {"tasks": 0, "events": 0, "self": 0, "claude": 0, "replies": 0}
    seen = set()
    for w in wins:
        if w.get("deleted") or w.get("date") != d or w.get("kind") in NOT_DONE:
            continue
        seen.add(w.get("id"))
        k = w.get("kind")
        t = by_task.get(w.get("ref")) if k in ("task", "mail") else None
        if k == "event":
            out["events"] += 1
        elif k == "self":
            out["self"] += 1
        elif k == "claude" or (t and t.get("by") == "claude"):
            out["claude"] += 1
        elif k in ("mail", "replies") or (t and is_reply(t)):
            out["replies"] += 1
        else:
            out["tasks"] += 1
    for t in tasks:  # finished tasks that never got a win line (old ones, or done on another screen)
        if t.get("deleted") or t.get("status") != "done" or re.sub(r"[^\w-]", "_", "task-" + str(t.get("id")))[:140] in seen:
            continue
        if hcmc_day(t.get("updatedAt") or t.get("createdAt") or 0) != d:
            continue
        out["claude" if t.get("by") == "claude" else "replies" if is_reply(t) else "tasks"] += 1
    for r in reports:
        if str(r.get("date") or "")[:10] == d:
            out["claude"] += sum(1 for x in (r.get("done") or []) if isinstance(x, dict) and x.get("text"))
    out["total"] = sum(out.values())
    return out


def worked_ms(d, logs=None, now_ms=None):
    """Time measured on day d: each record cut to the day, overlaps counted once (several timers can run at once)."""
    logs = _rows("timelog.json") if logs is None else logs
    now_ms = now_ms or int(time.time() * 1000)
    a, b = day_bounds(d)
    spans = []
    for r in logs:
        if r.get("deleted") or r.get("id") == "_calendar" or not isinstance(r.get("start"), (int, float)):
            continue
        s, e = r["start"], r.get("end") or now_ms
        paused = (r.get("pausedMs") or 0) + ((e - r["pausedAt"]) if r.get("pausedAt") and not r.get("end") else 0)
        e = max(s, e - paused)  # a pause is taken off the end; close enough for a day's total
        s, e = max(s, a), min(e, b)
        if e > s:
            spans.append((s, e))
    total, cur = 0, None
    for s, e in sorted(spans):
        if cur and s <= cur[1]:
            cur[1] = max(cur[1], e)
        else:
            if cur:
                total += cur[1] - cur[0]
            cur = [s, e]
    if cur:
        total += cur[1] - cur[0]
    return total


def hm(ms):
    m = int(round(ms / 60000))
    return "%dh %02dm" % (m // 60, m % 60) if m >= 60 else "%d min" % m


def settings():
    s = {**DEFAULTS, **_read(os.path.join(DIR, "settings.json"), {})}
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(s.get("at"))):
        s["at"] = DEFAULTS["at"]
    s["on"] = bool(s.get("on"))
    return {"on": s["on"], "at": s["at"]}


def put_settings(rec):
    s = settings()
    if "on" in rec:
        s["on"] = bool(rec["on"])
    if "at" in rec and re.fullmatch(r"(1[6-9]|2[01]):[0-5]\d", str(rec["at"])) and str(rec["at"]) < UNTIL:
        s["at"] = rec["at"]
    _write("settings.json", s)
    return view()


def message(d, now_ms=None):
    n, ms = done(d), worked_ms(d, now_ms=now_ms)
    body = "Today: %d done" % n["total"] + (" · %s worked" % hm(ms) if ms >= 60000 else "")
    sub = "Small steps count. Pick one first step for tomorrow." if n["total"] else "A quiet day is fine. Pick one small step for tomorrow."
    return {"title": "Today recap", "body": body, "sub": sub, "done": n, "workedMs": ms}


def due(now=None):
    """(show?, why). By this Mac's own clock, so a change of country needs no setting."""
    now = now or datetime.now()
    s, st = settings(), _read(os.path.join(DIR, "state.json"), {})
    hhmm = now.strftime("%H:%M")
    if not s["on"]:
        return False, "off"
    if hhmm < s["at"] or hhmm >= UNTIL:
        return False, "not the time"
    if st.get("shown") == now.date().isoformat():
        return False, "already shown today"
    return True, "time"


def show_mac(m):
    """Silent. The text goes in as arguments after "--", never into the script."""
    cmd = ["/usr/bin/osascript", "-e", "on run argv", "-e",
           "display notification (item 1 of argv) with title (item 2 of argv) subtitle (item 3 of argv)", "-e", "end run",
           "--", m["body"], "Desk", m["sub"]]
    try:
        return subprocess.run(cmd, capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def tick(now=None, show=show_mac):
    now = now or datetime.now()
    ok, _ = due(now)
    if not ok:
        return None
    m = message(hcmc_day(time.time() * 1000))
    _write("state.json", {"shown": now.date().isoformat(), "at": int(time.time()), "body": m["body"]})
    show(m)
    return m


def watch():
    while True:
        try:
            try:
                time.tzset()
            except AttributeError:
                pass
            tick()
        except Exception as e:  # one bad file must not end the watch
            print("day_recap:", type(e).__name__, e, file=sys.stderr, flush=True)
        time.sleep(60)


def view():
    d = hcmc_day(time.time() * 1000)
    ok, why = due()
    return {"settings": settings(), "today": d, "message": message(d), "wouldShow": ok, "why": why,
            "last": _read(os.path.join(DIR, "state.json"), {}).get("shown")}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "test":
        m = message(hcmc_day(time.time() * 1000))
        print(json.dumps(m, ensure_ascii=False), show_mac(m))
    else:
        print(json.dumps(view(), ensure_ascii=False, indent=1))
