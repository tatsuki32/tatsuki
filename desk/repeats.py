"""Repeats: his solo recurring things, kept on the Desk instead of Google Calendar (2026-12-26).

- every day: on the To do list each day. Missed days pile up as "N days behind".
- every week / month: on the To do list from 2 days before ("in 2 days", "tomorrow", "today"), late ones stay ("2 days late").
- 3 or more days behind: Claude writes one small change to try, once per slip, on its own. It shows under the item
  on the phone and the Mac, and the Mac says it once (8:00-17:00).

Data: desk/data/secretary/repeats.json  {"items": [{id, t, every: day|week|month, on: [weekday 0=Mon] | day of month,
months: [1-12] (month only, empty = every month), part: m|a|e, lead, start, done: [YYYY-MM-DD], fix: {key, text, at}, off}]}
"""
import datetime
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("SECRETARY_DIR") or os.path.join(HERE, "data", "secretary")
PART_H = {"m": 8, "a": 13, "e": 18}
BEHIND_DAYS = 3
LOOKBACK = 14


def _path():
    return os.path.join(DATA, "repeats.json")


def load():
    try:
        with open(_path(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {"items": []}
    except (OSError, ValueError):
        return {"items": []}


def save(d):
    os.makedirs(DATA, exist_ok=True)
    tmp = _path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _path())


def _day(s):
    return datetime.date.fromisoformat(s)


def occurs(it, d):
    """True when the item falls on date d."""
    if it.get("start") and d < _day(it["start"]):
        return False
    ev = it.get("every")
    if ev == "day":
        return True
    if ev == "week":
        return d.weekday() in (it.get("on") or [])
    if ev == "month":
        months = it.get("months") or []
        if months and d.month not in months:
            return False
        on = it.get("on")
        if isinstance(on, dict):  # {"nth": 1, "wd": 0} = the first Monday of the month
            return d.weekday() == int(on.get("wd", 0)) and (d.day - 1) // 7 + 1 == int(on.get("nth", 1))
        return d.day == int(on or 1)
    return False


def status(it, today):
    """What to show today: None, or {date, label, behind, done}."""
    done = set(it.get("done") or [])
    if it.get("every") == "day":
        if not occurs(it, today):
            return None
        missed = 0
        d = today - datetime.timedelta(days=1)
        for _ in range(LOOKBACK):  # days in a row, back from yesterday
            if not occurs(it, d) or d.isoformat() in done:
                break
            missed += 1
            d -= datetime.timedelta(days=1)
        lab = f"{missed} day{'s' if missed > 1 else ''} behind" if missed else ""
        return {"date": today.isoformat(), "label": lab, "behind": missed, "done": today.isoformat() in done}
    late = [today - datetime.timedelta(days=i) for i in range(LOOKBACK, 0, -1)]
    late = [d for d in late if occurs(it, d) and d.isoformat() not in done]
    if late:
        d = late[0]
        n = (today - d).days
        return {"date": d.isoformat(), "label": f"{n} day{'s' if n > 1 else ''} late", "behind": n, "done": False}
    for i in range(int(it.get("lead", 2)) + 1):
        d = today + datetime.timedelta(days=i)
        if occurs(it, d):
            lab = "today" if i == 0 else "tomorrow" if i == 1 else f"in {i} days"
            return {"date": d.isoformat(), "label": lab, "behind": 0, "done": d.isoformat() in done}
    return None


def blocks(now=None):
    """To do blocks for the Calendar page (the same shape as a solo event with a check)."""
    now = now or time.time()
    lt = time.localtime(now)
    today = datetime.date(lt.tm_year, lt.tm_mon, lt.tm_mday)
    out = []
    for it in load().get("items") or []:
        if it.get("off") or not it.get("id"):
            continue
        st = status(it, today)
        if not st:
            continue
        h = PART_H.get(it.get("part") or "m", 8)
        s = int(time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, h, 0, 0, 0, 0, -1)) * 1000)
        t = str(it.get("t") or "")[:120] + (f" · {st['label']}" if st["label"] and not st["done"] else "")
        b = {"ref": f"rep:{it['id']}:{st['date']}", "t": t[:160], "s": s, "e": s + 15 * 60000, "k": "flex", "ic": it.get("ic") or "check",
             "place": False, "room": False, "done": st["done"], "chk": True, "rep": True}
        fx = it.get("fix") or {}
        if fx.get("text") and st["behind"] >= BEHIND_DAYS and not st["done"]:
            b["note"] = "Try this: " + str(fx["text"])[:600]
        out.append(b)
    return out


def mark_done(ref):
    """ref 'rep:<id>:<YYYY-MM-DD>' -> the item and date, or None."""
    m = re.fullmatch(r"rep:([a-z0-9-]{2,40}):(\d{4}-\d{2}-\d{2})", str(ref or ""))
    if not m:
        return None
    d = load()
    for it in d.get("items") or []:
        if it.get("id") == m.group(1):
            if m.group(2) not in (it.get("done") or []):
                it["done"] = sorted(set(it.get("done") or []) | {m.group(2)})[-120:]
                save(d)
            return it, m.group(2)
    return None


# ---------- 3 days behind: Claude writes one change to try ----------

def _ask_claude(it, behind):
    """One small change, in plain English, from Claude (Max, through claude -p). '' when it can't."""
    hist = ", ".join((it.get("done") or [])[-10:]) or "none yet"
    when = {"day": "every day", "week": "every week on " + ",".join("Mon Tue Wed Thu Fri Sat Sun".split()[i] for i in it.get("on") or []),
            "month": "every month" + (" on the first " + "Mon Tue Wed Thu Fri Sat Sun".split()[int(it["on"].get("wd", 0))] if isinstance(it.get("on"), dict) else " on day " + str(it.get("on")))}.get(it.get("every"), "")
    prompt = (f"A person with ADHD has a repeating thing: \"{it.get('t')}\" ({when}, {dict(m='morning', a='afternoon', e='evening').get(it.get('part') or 'm')}). "
              f"It is {behind} days behind. Days it was done: {hist}. "
              "Write ONE small, concrete change he can try this week, in 1-2 short sentences of plain English. "
              "Pick one: make it smaller (a 2-minute version), tie it to something he already does (after waking, after a meeting, "
              "arriving at a cafe or his lodging), move it to another day or time, or stop it if it no longer matters. No blame, no lists.")
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    try:
        r = subprocess.run(["claude", "-p", "--safe-mode", "--no-session-persistence", "--model", "claude-haiku-5-5", prompt],
                           capture_output=True, text=True, timeout=120, env=env)
        txt = " ".join((r.stdout or "").split())
        return txt[:400] if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def improve(now=None, ask=None, say=None):
    """Once an hour from the server: one Claude idea per slip (key = the last done day). Returns how many were written."""
    now = now or time.time()
    lt = time.localtime(now)
    if not (8 <= lt.tm_hour < 17):
        return 0
    today = datetime.date(lt.tm_year, lt.tm_mon, lt.tm_mday)
    d = load()
    n = 0
    for it in d.get("items") or []:
        if it.get("off"):
            continue
        st = status(it, today)
        if not st or st["behind"] < BEHIND_DAYS:
            continue
        key = (it.get("done") or ["start"])[-1]
        if (it.get("fix") or {}).get("key") == key:
            continue
        text = (ask or _ask_claude)(it, st["behind"])
        if not text:
            continue
        it["fix"] = {"key": key, "text": text, "at": int(now)}
        n += 1
        try:
            (say or _say)(f"{it.get('t')}: {st['label']}", text)
        except Exception as e:  # noqa: BLE001
            print("repeats say:", e, file=sys.stderr, flush=True)
    if n:
        save(d)
    return n


def _say(title, text):
    subprocess.run(["osascript", "-e", "on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv)\nend run",
                    "--", title[:80], text[:200]], timeout=10, capture_output=True)


_last = [0]


def watch():
    if time.time() - _last[0] < 3600:
        return
    _last[0] = time.time()
    try:
        improve()
    except Exception as e:  # noqa: BLE001
        print("repeats:", e, file=sys.stderr, flush=True)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "status":
        for b in blocks():
            print(("★ " if b["done"] else "□ ") + b["t"] + ("  — " + b["note"] if b.get("note") else ""))
    elif cmd == "improve":
        print(improve())
