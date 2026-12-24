#!/usr/bin/env python3
"""Tatsuki's Desk — Glance (video): the whole day without the camera, what pulls away from work, and the daily mail.

The capture app's `activity` writes one file a minute (glance/.act-live/m-<minute>.json): for each second the app in
front, its window title, key / click / scroll counts, how far the pointer moved, idle seconds, whether a notification
banner was up. ingest() folds those into glance/activity/<date>.json and deletes them:
- "mins": per minute the counts and the seconds per app or site ("app:<bundle>" or "site:<domain>"; the site comes
  from Tab Watch's per-minute log, desk/data/screentime/tabs/<date>.log, never a page address);
- "segs": runs of the same app or site, [start, end, key, name, title];
- "pulls": each move from a Work app or site to a Not-work one, with what came just before it (pull_reason).

Work / Not work / Either is in glance/apps.json. Claude proposes a class from the name alone (never a title, never a
page), and what the person sets wins ("by": "me").
"""
import html
import json
import os
import re
import statistics
import tempfile
import threading
import time
from datetime import datetime, timedelta

LOCK = threading.Lock()
CLASSES = ("work", "not", "either")
BROWSERS = {"com.google.Chrome": "chrome", "com.brave.Browser": "brave"}
PULLS = ("notification", "waiting", "task done", "looked away", "long stretch", "other")
PULL_WORDS = {"notification": "A notification came in", "waiting": "Waiting (no input for a while)", "task done": "Just finished a task",
              "looked away": "Looked away from the screen", "long stretch": "After a long stretch of work", "other": "Nothing clear"}
LONG_STRETCH = 25 * 60
NUDGE_AFTER = 180
BASELINE_DAYS = 14
IDLE = 60  # a second with no input for this long is not counted as using the Mac


def day_of(t):
    return datetime.fromtimestamp(t).strftime("%Y-%m-%d")


class Store:
    """The day files and apps.json, in one folder (glance/)."""

    def __init__(self, folder):
        self.dir = folder

    def p(self, *parts):
        return os.path.join(self.dir, *parts)

    def read(self, rel, default):
        try:
            with open(self.p(rel), encoding="utf-8") as f:
                v = json.load(f)
            return v if isinstance(v, type(default)) else default
        except (OSError, ValueError):
            return default

    def write(self, rel, value):
        full = self.p(rel)
        os.makedirs(os.path.dirname(full), mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(full), prefix=".", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False)
        os.replace(tmp, full)

    def day(self, d):
        v = self.read(os.path.join("activity", f"{d}.json"), {})
        for k, default in (("mins", {}), ("segs", []), ("pulls", []), ("nudges", [])):
            v.setdefault(k, default)
        return v

    def put_day(self, d, v):
        self.write(os.path.join("activity", f"{d}.json"), v)

    def apps(self):
        return self.read("apps.json", {})


def cls_of(apps, key):
    c = (apps.get(key) or {}).get("c")
    return c if c in CLASSES else "either"


# ---------- sites from Tab Watch ----------

def tab_sites(tabs_dir, d, state):
    """The newest site seen per browser in today's Tab Watch log, reading only lines added since last time."""
    seen = state.setdefault("tabs", {})
    if seen.get("day") != d:
        seen.clear()
        seen.update({"day": d, "lines": 0, "site": {}})
    try:
        with open(os.path.join(tabs_dir, f"{d}.log"), encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return seen["site"]
    for line in lines[seen["lines"]:]:
        parts = line.split()
        if len(parts) >= 2 and re.match(r"^[a-z0-9.-]{3,80}$", parts[1]):
            seen["site"][parts[0]] = parts[1]
    seen["lines"] = len(lines)
    return seen["site"]


def key_of(rec, sites):
    b = rec.get("b") or ""
    if not b:
        return ""
    browser = BROWSERS.get(b)
    if browser and sites.get(browser):
        return "site:" + sites[browser]
    return "app:" + b


# ---------- folding the minute files in ----------

def pull_reason(day, at, wins_at, camera_off):
    """Why work was left at `at`: what the 30 seconds before it show. One of PULLS."""
    m0, m1 = int((at - 30) // 60), int(at // 60)
    secs = []
    for m in range(m0, m1 + 1):
        secs += [s for s in day["mins"].get(str(m), {}).get("sec", []) if at - 30 <= s[0] < at]
    if any(s[2] for s in secs):
        return "notification"
    if sum(1 for s in secs if s[0] >= at - 15 and s[1] >= 10) >= 8:
        return "waiting"
    if any(at - 120 <= w <= at for w in wins_at):
        return "task done"
    if any(s - 30 <= at <= e + 5 for s, e in camera_off):
        return "looked away"
    work_since = None
    for seg in reversed(day["segs"]):
        if seg[1] < at - 5:
            break
        work_since = seg[0]
    if work_since is not None and at - work_since >= LONG_STRETCH:
        return "long stretch"
    return "other"


def ingest(store, live, tabs_dir, state, now=None, wins_at=(), camera_off=(), apps=None):
    """Folds every finished minute file in `live` into its day. Returns the new pulls (Work -> Not work moves)."""
    now = now or time.time()
    apps = store.apps() if apps is None else apps
    try:
        names = sorted(n for n in os.listdir(live) if re.match(r"^m-\d{8,10}\.json$", n))
    except OSError:
        return []
    pulls = []
    with LOCK:
        for n in names:
            minute = int(n[2:-5])
            if minute >= int(now // 60):
                continue  # still being written
            full = os.path.join(live, n)
            try:
                with open(full, encoding="utf-8") as f:
                    rec = json.load(f)
            except (OSError, ValueError):
                rec = {}
            try:
                os.remove(full)
            except OSError:
                pass
            secs = [s for s in rec.get("s") or [] if isinstance(s, dict)]
            if not secs:
                continue
            d = day_of(minute * 60)
            day = store.day(d)
            sites = tab_sites(tabs_dir, d, state)
            mrec = {"k": 0, "c": 0, "s": 0, "d": 0, "idle": 0, "locked": 0, "hidden": 0, "notice": 0, "a": {}, "sec": []}
            day["mins"][str(minute)] = mrec  # in place before the seconds, so pull_reason sees this minute too
            for s in secs:
                t = minute * 60 + int(s.get("t") or 0)
                if s.get("l"):
                    mrec["locked"] += 1
                    continue
                if s.get("x"):
                    mrec["hidden"] += 1
                    continue
                for k in ("k", "c", "s", "d"):
                    mrec[k] += int(s.get(k) or 0)
                idle = int(s.get("i") or 0)
                if s.get("nt"):
                    mrec["notice"] += 1
                mrec["sec"].append([t, idle, 1 if s.get("nt") else 0])
                key = key_of(s, sites)
                if not key:
                    continue
                if idle >= IDLE:
                    mrec["idle"] += 1
                else:
                    mrec["a"][key] = mrec["a"].get(key, 0) + 1
                last = day["segs"][-1] if day["segs"] else None
                if last and last[2] == key and t - last[1] <= 5:
                    last[1] = t
                    continue
                name = (s.get("n") or "")[:60]
                if key.startswith("site:"):
                    name = key[5:]
                day["segs"].append([t, t, key, name, (s.get("w") or "")[:120]])
                if last and cls_of(apps, last[2]) == "work" and cls_of(apps, key) == "not":
                    pull = {"at": t, "from": last[2], "to": key, "why": pull_reason(day, t, wins_at, camera_off)}
                    day["pulls"].append(pull)
                    pulls.append(pull)
            day["mins"][str(minute)] = mrec
            for old in [m for m in day["mins"] if int(m) < minute - 5 and "sec" in day["mins"][m]]:
                del day["mins"][old]["sec"]  # the seconds are only needed for a few minutes (pull_reason)
            store.put_day(d, day)
    return pulls


# ---------- nudges (from the 15th day, every other week) ----------

def nudge_week(start, now):
    """True when this is a week with nudges: never in the first 14 days, then weeks 3, 5, 7… (counted from `start`)."""
    if not start:
        return False
    days = int((now - start) // 86400)
    if days < BASELINE_DAYS:
        return False
    return ((days - BASELINE_DAYS) // 7) % 2 == 0


def not_work_run(store, now, apps=None):
    """(seconds, key) of the Not-work run going on right now, or (0, "")."""
    apps = store.apps() if apps is None else apps
    segs = store.day(day_of(now))["segs"]
    total, key = 0, ""
    for seg in reversed(segs):
        if cls_of(apps, seg[2]) != "not":
            break
        if total and seg[1] < now - total - 30:
            break
        total = now - seg[0]
        key = key or seg[2]
    if segs and now - segs[-1][1] > 90:
        return 0, ""  # nothing seen for a while: the Mac is not being used
    return total, key


# ---------- the day in numbers ----------

def summarize(store, d, sessions, apps=None):
    """The day's numbers for the page and the mail."""
    apps = store.apps() if apps is None else apps
    day = store.day(d)
    by = {"work": 0, "not": 0, "either": 0}
    per_key, hours = {}, {}
    keys = clicks = scroll = 0
    for m, rec in day["mins"].items():
        h = datetime.fromtimestamp(int(m) * 60).hour
        hr = hours.setdefault(h, {"work": 0, "not": 0, "either": 0, "switches": 0})
        keys, clicks, scroll = keys + rec.get("k", 0), clicks + rec.get("c", 0), scroll + rec.get("s", 0)
        for k, secs in (rec.get("a") or {}).items():
            c = cls_of(apps, k)
            by[c] += secs
            hr[c] += secs
            per_key[k] = per_key.get(k, 0) + secs
    for seg in day["segs"][1:]:
        hours.setdefault(datetime.fromtimestamp(seg[0]).hour, {"work": 0, "not": 0, "either": 0, "switches": 0})["switches"] += 1
    used = sum(by.values())
    names = {k: (a or {}).get("name") for k, a in apps.items() if (a or {}).get("name")}
    names.update({s[2]: s[3] for s in day["segs"] if s[3]})
    top = sorted(per_key.items(), key=lambda kv: -kv[1])[:12]
    pulls = day["pulls"]
    why = {w: sum(1 for p in pulls if p["why"] == w) for w in PULLS}
    dest = {}
    for p in pulls:
        dest[p["to"]] = dest.get(p["to"], 0) + 1
    hour_rows = []
    for h in sorted(hours):
        v = hours[h]
        wn = v["work"] + v["not"]
        hour_rows.append({"h": h, "work": v["work"], "not": v["not"], "either": v["either"], "switches": v["switches"],
                          "workShare": round(v["work"] / wn, 3) if wn >= 300 else None})
    ranked = [r for r in hour_rows if r["workShare"] is not None]
    cams = [s for s in sessions if not s.get("calib")]
    rated = [s["rating"] for s in sessions if isinstance(s.get("rating"), int)]
    wn = by["work"] + by["not"]
    return {
        "day": d, "usedS": used, "work": by["work"], "not": by["not"], "either": by["either"],
        "workShare": round(by["work"] / wn, 3) if wn else None,
        "switchesPerHour": round(max(0, len(day["segs"]) - 1) * 3600 / used, 1) if used >= 600 else None,
        "keys": keys, "clicks": clicks, "scroll": scroll,
        "top": [{"key": k, "name": names.get(k) or k.split(":", 1)[-1], "secs": s, "c": cls_of(apps, k)} for k, s in top],
        "hours": hour_rows,
        "best": max(ranked, key=lambda r: r["workShare"])["h"] if ranked else None,
        "worst": min(ranked, key=lambda r: r["workShare"])["h"] if ranked else None,
        "pulls": len(pulls), "pullWhy": why, "pullTo": [{"key": k, "name": names.get(k) or k.split(":", 1)[-1], "n": n}
                                                      for k, n in sorted(dest.items(), key=lambda kv: -kv[1])[:5]],
        "sessions": len(cams),
        "onShare": round(statistics.mean(s["onShare"] for s in cams), 3) if cams else None,
        "offPer10": round(statistics.mean(s["per10"]["off"] for s in cams), 1) if cams else None,
        "blinksPerMin": round(statistics.mean(s["blinksPerMin"] for s in cams), 1) if cams else None,
        "rating": round(statistics.mean(rated), 1) if rated else None, "ratedN": len(rated),
    }


def average(days):
    """The mean of each number over earlier days that have it (for "compared with your 30-day average")."""
    out = {}
    for k in ("workShare", "switchesPerHour", "onShare", "offPer10", "blinksPerMin", "rating", "pulls"):
        vals = [d[k] for d in days if isinstance(d.get(k), (int, float))]
        out[k] = round(statistics.mean(vals), 3) if vals else None
    return out


# ---------- the mail ----------

def hm(secs):
    secs = int(secs or 0)
    return f"{secs // 3600}h {secs % 3600 // 60}m" if secs >= 3600 else f"{secs // 60}m"


def pct(v):
    return "—" if v is None else f"{round(v * 100)}%"


def diff(v, avg, as_pct=False, unit=""):
    if v is None or avg is None:
        return ""
    dlt = (v - avg) * (100 if as_pct else 1)
    if abs(dlt) < (1 if as_pct else 0.1):
        return "（30日の平均と同じくらい）"
    sign = "+" if dlt > 0 else "−"
    return f"（30日の平均より {sign}{abs(dlt):.0f}{'ポイント' if as_pct else unit}）" if as_pct else f"（30日の平均より {sign}{abs(dlt):.1f}{unit}）"


def compose(sm, avg, remarks, link, week=None, health=None, reads=None):
    """(subject, text, html). Japanese, calm, no blame."""
    head = f"今日の集中：作業 {pct(sm['workShare'])}"
    if sm.get("switchesPerHour") is not None:
        head += f"・切り替え 1時間に{sm['switchesPerHour']:.0f}回"
    subject = f"Focus today: {pct(sm['workShare'])} on work apps" + (f", {sm['switchesPerHour']:.0f} switches an hour" if sm.get("switchesPerHour") is not None else "")
    lines = [("今日の数字", [
        f"作業のアプリとサイト：{hm(sm['work'])}／関係ないもの：{hm(sm['not'])}／どちらでも：{hm(sm['either'])}",
        f"作業の割合：{pct(sm['workShare'])}{diff(sm['workShare'], avg.get('workShare'), True)}",
    ] + ([f"切り替え：1時間に{sm['switchesPerHour']:.0f}回{diff(sm['switchesPerHour'], avg.get('switchesPerHour'), unit='回')}"] if sm.get("switchesPerHour") is not None else [])
      + ([f"カメラの{sm['sessions']}回：画面を見ていた割合 {pct(sm['onShare'])}{diff(sm['onShare'], avg.get('onShare'), True)}、画面の外を見た回数 10分に{sm['offPer10']:.0f}回、まばたき 1分に{sm['blinksPerMin']:.0f}回"] if sm.get("sessions") else [])
      + ([f"自分でつけた集中：平均 {sm['rating']}（{sm['ratedN']}回）"] if sm.get("rating") is not None else []))]
    if sm["pulls"]:
        why = sorted(((n, w) for w, n in sm["pullWhy"].items() if n), reverse=True)[:3]
        lines.append(("作業から離れたきっかけ（多い順）", [f"{PULL_WORDS_JA[w]}：{n}回" for n, w in why]))
        lines.append(("離れた先（多い順）", [f"{x['name']}：{x['n']}回" for x in sm["pullTo"][:3]]))
    if reads:
        lines.append(("無駄っぽい閲覧（ページの題から Claude が判定）", reads))
    if sm.get("best") is not None:
        lines.append(("時間帯", [f"いちばん作業に向いていた時間：{sm['best']}時台", f"いちばん離れやすかった時間：{sm['worst']}時台"]))
    if remarks:
        lines.append(("Claude の一言", remarks[:3]))
    if week:
        lines.append(("先週のまとめ", week))
    if health:
        lines.append(("ちゃんと動いたか", health))
    first = f"作業の割合は {pct(sm['workShare'])} でした。" if sm["workShare"] is not None else "今日は数えられる時間がほとんどありませんでした。"
    text = [first, ""]
    for h, items in lines:
        text += [f"■ {h}"] + [f"- {x}" for x in items] + [""]
    text += [f"Desk で見る：{link}", ""]
    e = html.escape
    page = [f'<div style="max-width:600px;font-family:-apple-system,\'Hiragino Sans\',Arial,sans-serif;color:#1f2024">'
            f'<p style="margin:0 0 16px;font-size:18px;line-height:1.5;font-weight:700">{e(first)}</p>']
    for h, items in lines:
        page.append(f'<p style="margin:0 0 4px;font-size:13px;font-weight:700;color:#5c5d66">{e(h)}</p><ul style="margin:0 0 20px;padding-left:20px">'
                    + "".join(f'<li style="margin:0 0 4px;font-size:15px;line-height:1.6">{e(x)}</li>' for x in items) + "</ul>")
    page.append(f'<p style="margin:16px 0 0;font-size:13px"><a href="{e(link)}" style="color:#5c5d66">Desk で見る</a></p></div>')
    return subject, "\n".join(text), "".join(page), head


PULL_WORDS_JA = {"notification": "通知が来た", "waiting": "待ち時間（操作が止まっていた）", "task done": "タスクを終えた直後",
                 "looked away": "画面の外を見た", "long stretch": "長く作業を続けたあと", "other": "はっきりしない"}


def week_lines(days):
    """A few lines about the last 7 days, for Monday's mail."""
    ws = [d["workShare"] for d in days if d.get("workShare") is not None]
    if not ws:
        return []
    out = [f"作業の割合の平均：{pct(statistics.mean(ws))}（{len(ws)}日）"]
    sw = [d["switchesPerHour"] for d in days if d.get("switchesPerHour") is not None]
    if sw:
        out.append(f"切り替えの平均：1時間に{statistics.mean(sw):.0f}回")
    why = {}
    for d in days:
        for w, n in (d.get("pullWhy") or {}).items():
            why[w] = why.get(w, 0) + n
    top = [w for w, n in sorted(why.items(), key=lambda kv: -kv[1]) if n][:2]
    if top:
        out.append("多かったきっかけ：" + "、".join(PULL_WORDS_JA[w] for w in top))
    return out


def last_days(store, sessions_of, d, n):
    """Summaries of the n days before d (not d itself)."""
    out = []
    base = datetime.strptime(d, "%Y-%m-%d")
    for i in range(1, n + 1):
        dd = (base - timedelta(days=i)).strftime("%Y-%m-%d")
        if os.path.exists(store.p("activity", f"{dd}.json")):
            out.append(summarize(store, dd, sessions_of(dd)))
    return out
