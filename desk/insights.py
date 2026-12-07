"""Insights (#insights): every number the Desk keeps, on one screen, measured against the 2027 plan.

Requirements: https://claude.ai/artifact/9dYGdzRN1eY5BNZRufaHr7

Two kinds of numbers:
- flows happen on a day (page views, posts, income, tracked time). They are counted from the records the other screens
  already keep, for any day, so their 60-day lines exist from the start. A finished day is kept in days/<date>.json.
- levels are read at a moment (followers, readers, words learned). They are written into today's file once a day
  (after 5:00, desk/server.py's watch) and on Refresh, so their lines grow from the first day.

Nothing here writes to a social site or a service. Follower counts come from go.tany.im's GET /api/counts (tokens stay
on the Worker) and YouTube's channels.list (youtube.readonly). note and LinkedIn are typed in by hand.
Files: desk/data/insights/ (kept out of the GitHub backup: it holds money numbers).
"""

import datetime as dt
import json
import os
import statistics
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LOCK = threading.Lock()
FLOW_V = 1  # raise when a flow is counted differently: cached days are counted again
FRESH_DAYS = 3  # today and the two days before are always counted again (sleep lands the next morning, Wise imports late)
HISTORY = 60
PULL_GAP = 3600  # social counts are asked at most once an hour, whatever Refresh is pressed


def data_dir():
    return os.environ.get("INSIGHTS_DIR") or os.path.join(os.environ.get("DESK_DATA_DIR") or os.path.join(HERE, "data"), "insights")


def desk_data():
    return os.environ.get("DESK_DATA_DIR") or os.path.join(HERE, "data")


def fake():
    return os.environ.get("INSIGHTS_FAKE") == "1"


def _read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(path, value):
    d = os.path.dirname(path)
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".in", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def today():
    return dt.date.today()  # the Mac's clock, like the rest of the Desk


def local_day(ms):
    try:
        return dt.datetime.fromtimestamp(ms / 1000).date().isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def day_list(n, end=None):
    end = end or today()
    return [(end - dt.timedelta(days=i)).isoformat() for i in range(n - 1, -1, -1)]


def _day_path(d):
    return os.path.join(data_dir(), "days", d + ".json")


def load_day(d):
    return _read(_day_path(d), {"day": d})


def save_day(rec):
    _write(_day_path(rec["day"]), rec)


# ---------- the plan ----------

GOALS = {  # from the 2027 plan (desk/data/plan/plan-2027.txt); Edit goals changes them
    "igFollowers": 70000, "igSteps": [1000, 10000, 70000],
    "incomeJpy": 500000, "incomeSteps": [250000, 500000],
    "weekHours": 25, "monthPosts": 10, "hourlyJpy": 4600, "usdJpy": 150,
}


def goals():
    g = _read(os.path.join(data_dir(), "goals.json"), {})
    return {**GOALS, **{k: v for k, v in g.items() if k in GOALS}}


def put_goals(rec):
    g = goals()
    for k in GOALS:
        if k in rec:
            v = rec[k]
            if isinstance(GOALS[k], list):
                v = sorted({int(x) for x in v if isinstance(x, (int, float)) and x > 0})[:6]
                if not v:
                    continue
            elif not isinstance(v, (int, float)) or v <= 0:
                return 400, {"error": f"{k} needs a number above 0"}
            g[k] = v
    with LOCK:
        _write(os.path.join(data_dir(), "goals.json"), g)
    _memo.clear()
    return 200, {"goals": g}


# ---------- flows: one value per day ----------

def _site(days):
    import site_sync
    out = {}
    for d in days:
        rows = site_sync.read_days(d, d)
        pv = [r for r in rows if r.get("e") == "pv"]
        people = {r["v"] for r in rows if r.get("v") and r.get("e") not in ("bot", "nf")}
        anon = sum(1 for r in pv if not r.get("s"))
        out[d] = {"site.pv": len(pv), "site.people": len(people) + anon,
                  "blog.pv": sum(1 for r in pv if str(r.get("p") or "").startswith("/blog/")),
                  "site.contacts": len({r.get("s") for r in rows if r.get("e") == "contact"})}
    return out


def _gsc(days):
    g = _read(os.path.join(desk_data(), "site", "gsc.json"), {})
    rows = {r[0]: r for r in g.get("date") or [] if isinstance(r, list) and len(r) >= 3}
    last = g.get("to") or ""
    # Search Console is 2-3 days behind: days after its last date are unknown, not zero
    return {d: ({"gsc.clicks": rows[d][1], "gsc.impr": rows[d][2]} if d in rows else {"gsc.clicks": 0, "gsc.impr": 0}) for d in days if d <= last}


def _links(days):
    import golinks
    if fake() or not golinks.key():
        return {}
    s = golinks.stats(days=HISTORY + 1)
    out = {d: {"links.clicks": 0} for d in days}
    for link in s["links"]:
        for d, n in (link.get("days") or {}).items():
            if d in out:
                out[d]["links.clicks"] += n
    return out


def _posts(days):
    posts = _read(os.path.join(desk_data(), "posts", "posts.json"), {})
    out = {d: {"posts.n": 0} for d in days}
    for p in posts.values() if isinstance(posts, dict) else []:
        for at in (p.get("posted") or {}).values():
            d = local_day(at) if isinstance(at, (int, float)) else ""
            if d in out:
                out[d]["posts.n"] += 1
    for head in _blog_live() or []:
        d = str(head.get("date") or "")[:10]
        if d in out:
            out[d]["posts.n"] += 1
    return out


def _blog_live():
    """Blog posts that are on the site: the same rule as blog.posts() (no drafts, no slot still ahead), or None."""
    import blog
    folder = os.path.join(desk_data(), "blog", "posts")
    try:
        names = [n for n in os.listdir(folder) if n.endswith(".md")]
    except OSError:
        return None
    out = []
    for n in names:
        head = _front(os.path.join(folder, n))
        if head.get("draft", "").lower() in ("yes", "true", "1") or not blog._due(head):
            continue
        out.append(head)
    return out


def _front(path):
    """The few front-matter lines of a blog post we need (date, draft)."""
    out = {}
    try:
        with open(path, encoding="utf-8") as f:
            if f.readline().strip() != "---":
                return out
            for line in f:
                if line.strip() == "---":
                    break
                k, _, v = line.partition(":")
                out[k.strip()] = v.strip()
    except OSError:
        pass
    return out


def wise_items(first, last):
    import wise_report
    import wise_sync
    if not os.path.exists(os.path.join(wise_sync.wise_dir(), "activities.json")):
        return None
    return wise_report.labelled(wise_sync.summary(start=first, end=last)["items"])


def _money(days):
    import wise_analysis
    items = wise_items(days[0], days[-1])
    if items is None:
        return {}
    out = {d: {"money.in": 0.0, "money.out": 0.0} for d in days}
    for a in items:
        if a.get("date") in out:
            if a.get("kind") == "income" and a.get("usd") is not None:
                out[a["date"]]["money.in"] = round(out[a["date"]]["money.in"] + a["usd"], 2)
            out[a["date"]]["money.out"] = round(out[a["date"]]["money.out"] + wise_analysis.spent_amount(a), 2)
    return out


def _time(days):
    out = {d: {"time.min": 0, "study.min": 0, "tasks.done": 0} for d in days}
    logs = _read(os.path.join(desk_data(), "timelog.json"), [])
    for t in logs if isinstance(logs, list) else list(logs.values()):
        if not isinstance(t, dict) or t.get("deleted") or str(t.get("id", "")).startswith("sf-") or not t.get("end"):
            continue
        d = local_day(t.get("start") or 0)
        if d in out:
            out[d]["time.min"] += max(0, (t["end"] - t["start"] - (t.get("pausedMs") or 0))) / 60000
    logs = _read(os.path.join(desk_data(), "studylog.json"), [])
    for s in logs if isinstance(logs, list) else list(logs.values()):
        if isinstance(s, dict) and s.get("status") in ("done", "stopped"):
            d = local_day(s.get("start") or 0)
            if d in out:
                out[d]["study.min"] += (s.get("workMs") or 0) / 60000
    for t in _read(os.path.join(desk_data(), "tasks.json"), []):
        if isinstance(t, dict) and t.get("status") == "done" and not t.get("deleted") and t.get("by") != "claude":
            d = local_day(t.get("doneAt") or 0)
            if d in out:
                out[d]["tasks.done"] += 1
    for v in out.values():
        v["time.min"], v["study.min"] = round(v["time.min"]), round(v["study.min"])
    return out


def _body(days):
    records = list(_read(os.path.join(desk_data(), "body", "records.json"), {}).values())
    out = {}
    for d in days:
        after = (dt.date.fromisoformat(d) + dt.timedelta(days=1)).isoformat()
        row = {}
        sleep = [r for r in records if r.get("kind") == "sleep" and r.get("date") == after and r.get("status") == "confirmed"
                 and isinstance((r.get("values") or {}).get("total_min"), (int, float))]
        if sleep:
            row["sleep.min"] = max(sleep, key=lambda r: r.get("at", 0))["values"]["total_min"]
        steps = [r for r in records if r.get("kind") == "steps" and r.get("date") == d and r.get("status") == "confirmed"
                 and isinstance((r.get("values") or {}).get("steps"), (int, float))]
        if steps:
            row["steps.n"] = max(steps, key=lambda r: r.get("at", 0))["values"]["steps"]
        if row:
            out[d] = row
    return out


def _screen(days):
    data = _read(os.path.join(desk_data(), "screentime", "days.json"), {})
    out = {}
    for d in days:
        apps = ((data.get(d) or {}).get("mac") or {}).get("apps") or {}
        sec = sum(v for v in apps.values() if isinstance(v, (int, float)))
        if sec:
            out[d] = {"screen.min": round(sec / 60)}
    return out


def _claude(days):
    ledger = _read(os.path.expanduser("~/ClaudeUsage/ledger.json"), {}) if not fake() else {}
    rows = {r.get("day"): r.get("usd") for r in ledger.get("by_day") or [] if isinstance(r, dict)}
    out = {d: {"claude.usd": round(rows[d], 2)} for d in days if isinstance(rows.get(d), (int, float))}
    live = _read(os.path.join(desk_data(), "claude-usage", "live.json"), {})
    cards = live.get("cards") or {}
    if str(live.get("today") or "") in days and isinstance((cards.get("today") or {}).get("usd"), (int, float)):
        out[live["today"]] = {"claude.usd": round(cards["today"]["usd"], 2)}
    return out


def _co2(days):
    import footprint
    out = {}
    for row in footprint.view("30").get("dayRows") or []:
        if row.get("date") in days and isinstance(row.get("total"), (int, float)):
            out[row["date"]] = {"co2.kg": round(row["total"], 2)}
    return out


def _words(days, load):
    if load is None:
        return {}
    import words
    st = words.state(load)
    return {r["date"]: {"words.looked": r.get("looked", 0), "words.anki": r.get("anki", 0)} for r in st.get("days") or [] if r.get("date") in days}


# (source, keys it gives, function). A source that fails gives nothing; its keys stay unknown and are asked again later.
FLOW_SOURCES = [
    ("site", ("site.pv", "site.people", "blog.pv", "site.contacts"), _site),
    ("gsc", ("gsc.clicks", "gsc.impr"), _gsc),
    ("links", ("links.clicks",), _links),
    ("posts", ("posts.n",), _posts),
    ("money", ("money.in", "money.out"), _money),
    ("time", ("time.min", "study.min", "tasks.done"), _time),
    ("body", ("sleep.min", "steps.n"), _body),
    ("screen", ("screen.min",), _screen),
    ("claude", ("claude.usd",), _claude),
    ("co2", ("co2.kg",), _co2),
    ("words", ("words.looked", "words.anki"), _words),
]
# sources whose recent days may still be empty for a while (sleep is read the next morning, CO2 needs the day's records):
# an empty day there is kept as unknown, not as zero
SPARSE = {"body", "screen", "claude", "co2", "words", "gsc"}


def flows(days, load=None):
    """{day: {key: value}} for the days, from the cache where a day is finished, counted again otherwise."""
    fresh = set(day_list(FRESH_DAYS))
    recs = {d: load_day(d) for d in days}
    out, errors = {d: dict(recs[d].get("flow") or {}) if recs[d].get("fv") == FLOW_V else {} for d in days}, {}
    done = {d: set(recs[d].get("fsrc") or []) if recs[d].get("fv") == FLOW_V else set() for d in days}  # sources a day is finished for
    for name, keys, fn in FLOW_SOURCES:
        need = [d for d in days if d in fresh or name not in done[d]]
        if not need:
            continue
        try:
            got = fn(need, load) if name == "words" else fn(need)
        except Exception as e:  # one source never blanks the screen
            errors[name] = str(e)[:160]
            continue
        for d in need:
            for k in keys:
                out[d].pop(k, None)
            out[d].update((got or {}).get(d) or {})
            if d not in fresh and (d in (got or {}) or name not in SPARSE):
                done[d].add(name)
    with LOCK:
        for d in days:
            if d in fresh:
                continue
            rec = load_day(d)
            if rec.get("fv") != FLOW_V or rec.get("flow") != out[d] or rec.get("fsrc") != sorted(done[d]):
                rec.update(fv=FLOW_V, flow=out[d], fsrc=sorted(done[d]))
                save_day(rec)
    return out, errors


# ---------- levels: read once a day ----------

PROVIDER = {"instagram": "Instagram", "facebook": "Facebook page", "threads": "Threads", "x": "X", "linkedin": "LinkedIn", "youtube": "YouTube"}
MANUAL = {"note.followers": "note followers", "linkedin.followers": "LinkedIn followers"}


def _youtube():
    import youtube
    if not youtube._kc_get(youtube.SERVICE, "refresh"):
        return None  # not connected: nothing to read, not an error
    import urllib.request
    # youtube.channel() hides a lapsed sign-in; asking for the token here lets that error reach the screen
    req = urllib.request.Request(f"{youtube.API}/channels?part=statistics&mine=true", headers={"Authorization": "Bearer " + youtube._token()})
    with urllib.request.urlopen(req, timeout=20) as r:
        items = json.load(r).get("items") or []
    if not items:
        return None
    s = items[0].get("statistics") or {}
    return {"subs": int(s["subscriberCount"]) if s.get("subscriberCount") is not None and not s.get("hiddenSubscriberCount") else None,
            "views": int(s.get("viewCount") or 0), "videos": int(s.get("videoCount") or 0)}


def _ig_from_followers_screen():
    """The Followers screen's own daily profile read (desk/igfans.py), used when go.tany.im does not answer."""
    out = {}
    base = os.path.join(desk_data(), "igfans", "accounts")
    try:
        names = os.listdir(base)
    except OSError:
        return out
    for n in names:
        p = (_read(os.path.join(base, n, "state.json"), {}) or {}).get("profile") or {}
        if isinstance(p.get("followers"), int):
            out[n] = {"followers": p["followers"], "posts": p.get("posts")}
    return out


def _blog_count():
    live = _blog_live()
    return None if live is None else len(live)


def read_levels(load=None):
    """{key: {v, label, link, note?}} read now, and {source: error}. Social sites are asked here only."""
    levels, errors = {}, {}

    def put(key, v, label, link, note=""):
        if isinstance(v, (int, float)):
            levels[key] = {"v": v, "label": label, "link": link, **({"note": note} if note else {})}

    if not fake():
        try:
            import golinks
            if golinks.key():
                c = golinks._call("GET", "/api/counts", timeout=40)
                for a in c.get("accounts") or []:
                    who = a.get("handle") or a.get("account")
                    name = f"{PROVIDER.get(a['provider'], a['provider'])} {'@' if a['provider'] in ('instagram', 'threads', 'x') else ''}{who}"
                    base = f"sns.{a['provider']}.{a.get('account')}"
                    if a.get("error"):
                        if a["provider"] != "linkedin":  # LinkedIn never shares a personal count: typed in by hand instead
                            errors[base] = f"{name}: {a['error']}"
                        continue
                    put(base + ".followers", a.get("followers"), name + " followers", "followers" if a["provider"] == "instagram" else "post")
                    put(base + ".posts", a.get("posts"), name + " posts", "post")
        except Exception as e:
            msg = str(e)[:160]
            errors["sns"] = ("go.tany.im does not have the follower-count route yet (Instagram, Facebook, Threads, X)"
                             if msg == "not found" else "go.tany.im: " + msg)
        if not any(k.startswith("sns.instagram.") for k in levels):  # the Followers screen's own read, already on this Mac
            for handle, p in _ig_from_followers_screen().items():
                put(f"sns.instagram.{handle}.followers", p["followers"], f"Instagram @{handle} followers", "followers")
        try:
            y = _youtube()
            if y:
                put("sns.youtube.subs", y["subs"], "YouTube subscribers", "post")
                put("sns.youtube.views", y["views"], "YouTube views (all time)", "post")
                put("sns.youtube.videos", y["videos"], "YouTube videos", "post")
        except Exception as e:
            errors["youtube"] = "YouTube: " + str(e)[:160]
        try:
            import campus
            if campus.key():
                s = campus.stats(force=True) or {}
                if s.get("error"):
                    errors["campus"] = "Newsletter: " + s["error"]
                n = s.get("active", s.get("readers"))
                put("campus.readers", n, "Newsletter readers", "campus")
        except Exception as e:
            errors["campus"] = "Newsletter: " + str(e)[:160]
    put("blog.posts", _blog_count(), "Blog posts published", "site")
    if load is not None:
        try:
            import words
            t = words.state(load).get("totals") or {}
            put("words.learned", t.get("learned"), "Words learned (Anki)", "words")
            put("words.inAnki", t.get("inAnki"), "Words in Anki", "words")
        except Exception as e:
            errors["words"] = "Words: " + str(e)[:160]
    return levels, errors


def record(load=None, force=False):
    """Writes today's levels into today's file. Without force: once a day. With force: at most once an hour."""
    d = today().isoformat()
    rec = load_day(d)
    gap = PULL_GAP if force else 86400
    if rec.get("levelAt") and time.time() * 1000 - rec["levelAt"] < gap * 1000:
        return {"skipped": True, "at": rec["levelAt"]}
    levels, errors = read_levels(load)
    with LOCK:
        rec = load_day(d)
        old = rec.get("level") or {}
        manual = {k: v for k, v in old.items() if k in MANUAL}  # typed today: keep
        rec.update(level={**old, **levels, **manual}, levelAt=int(time.time() * 1000), levelErrors=errors)
        save_day(rec)
    _memo.clear()
    return {"at": rec["levelAt"], "errors": errors, "count": len(levels)}


def put_manual(rec):
    key, v = rec.get("key"), rec.get("value")
    if key not in MANUAL:
        return 400, {"error": "Only note and LinkedIn are typed in"}
    if not isinstance(v, (int, float)) or v < 0 or v > 1e9:
        return 400, {"error": "Type a number"}
    d = str(rec.get("day") or today().isoformat())
    try:
        if dt.date.fromisoformat(d) > today():
            return 400, {"error": "Not a future day"}
    except ValueError:
        return 400, {"error": "Bad day"}
    with LOCK:
        r = load_day(d)
        r.setdefault("level", {})[key] = {"v": int(v), "label": MANUAL[key], "link": "post", "note": "typed in"}
        save_day(r)
    _memo.clear()
    return 200, {"ok": True}


# ---------- the screen ----------

# flow rows: key, group, label, unit, link (the screen it comes from)
FLOW_ROWS = [
    ("site.pv", "traffic", "tany.im page views", "n", "site"),
    ("site.people", "traffic", "tany.im people", "n", "site"),
    ("blog.pv", "traffic", "Blog page views", "n", "site"),
    ("site.contacts", "traffic", "Contacts from the site", "n", "site"),
    ("gsc.impr", "traffic", "Google search impressions", "n", "site"),
    ("gsc.clicks", "traffic", "Google search clicks", "n", "site"),
    ("links.clicks", "traffic", "Short link clicks (go.tany.im)", "n", "post"),
    ("posts.n", "output", "Posts published", "n", "post"),
    ("money.in", "money", "Income (Wise)", "usd", "money"),
    ("money.out", "money", "Spending (Wise)", "usd", "money"),
    ("time.min", "money", "Tracked time", "min", "timelog"),
    ("tasks.done", "money", "Tasks done", "n", "tasks"),
    ("study.min", "learn", "Study Focus", "min", "study"),
    ("words.looked", "learn", "New words looked up", "n", "words"),
    ("words.anki", "learn", "Words sent to Anki", "n", "words"),
    ("sleep.min", "learn", "Sleep", "min", "bodysleep"),
    ("steps.n", "learn", "Steps", "n", "bodysteps"),
    ("claude.usd", "mac", "Claude (at list prices)", "usd", "claudeusage"),
    ("screen.min", "mac", "Mac screen time", "min", "screentime"),
    ("co2.kg", "mac", "CO2e (rough)", "kg", "footprint"),
]
AVG = {"sleep.min", "steps.n", "screen.min"}  # a week of these reads better as a daily average than a sum
GROUPS = [("audience", "Audience"), ("traffic", "Traffic"), ("output", "Output"), ("money", "Money & time"),
          ("learn", "Learning & body"), ("mac", "Claude & Mac")]
_memo = {}


def usd_jpy(g):
    """Yen per dollar from Wise's own yen payments of the last 90 days (median), else the goal file's number."""
    try:
        items = wise_items((today() - dt.timedelta(days=90)).isoformat(), today().isoformat()) or []
    except Exception:
        items = []
    rates = [a["settledValue"] / a["usd"] for a in items
             if a.get("settledCurrency") == "JPY" and a.get("usd") and a.get("settledValue") and a["usd"] > 1]
    if len(rates) >= 3:
        return round(statistics.median(rates), 1), "Wise"
    return g["usdJpy"], "set"


def _sum(vals):
    known = [v for v in vals if isinstance(v, (int, float))]
    return round(sum(known), 2) if known else None


def _avg(vals):
    known = [v for v in vals if isinstance(v, (int, float))]
    return round(sum(known) / len(known), 1) if known else None


def view(load=None):
    hit = _memo.get("view")
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    days = day_list(HISTORY)
    fl, errors = flows(days, load)
    rows = []
    for key, group, label, unit, link in FLOW_ROWS:
        series = [fl[d].get(key) for d in days]
        if all(v is None for v in series):
            continue
        agg = _avg if key in AVG else _sum
        rows.append({"id": key, "group": group, "label": label, "unit": unit, "link": link, "kind": "avg" if key in AVG else "sum",
                     "today": series[-1], "d7": agg(series[-7:]), "p7": agg(series[-14:-7]),
                     "d30": agg(series[-30:]), "p30": agg(series[:30]), "series": series[-30:]})
    # levels: the newest value of each key, and how it moved in 7 and 30 days
    recs = {d: load_day(d) for d in days}
    keys = {}
    for d in days:
        for k, v in (recs[d].get("level") or {}).items():
            keys[k] = v
    for k, meta in keys.items():
        series = [((recs[d].get("level") or {}).get(k) or {}).get("v") for d in days]
        known = [(i, v) for i, v in enumerate(series) if isinstance(v, (int, float))]
        if not known:
            continue
        now_i, now = known[-1]

        def ago(n):
            """(change, the day it is counted from): from n days back, or from the first count when that is newer."""
            before = [(i, v) for i, v in known if i <= now_i - n] or [(i, v) for i, v in known if i < now_i][:1]
            return (now - before[-1][1], days[before[-1][0]]) if before else (None, None)

        group = "audience" if k.startswith(("sns.", "note.", "linkedin.", "campus.")) else "output" if k.startswith("blog.") else "learn"
        rows.append({"id": k, "group": group, "label": meta.get("label", k), "unit": "n", "link": meta.get("link", ""),
                     "kind": "level", "today": now, "asOf": days[now_i], "d7": ago(7)[0], "d7From": ago(7)[1], "d30": ago(30)[0], "d30From": ago(30)[1], "series": series[-30:],
                     "note": meta.get("note", "")})
    g = goals()
    rate, rate_from = usd_jpy(g)
    month = today().isoformat()[:7]
    monday = (today() - dt.timedelta(days=today().weekday())).isoformat()
    month_days = [d for d in days if d[:7] == month]
    income_usd = _sum([fl[d].get("money.in") for d in month_days])
    income_jpy = round(income_usd * rate) if income_usd is not None else None
    month_min = _sum([fl[d].get("time.min") for d in month_days]) or 0
    week_min = _sum([fl[d].get("time.min") for d in days if d >= monday]) or 0
    ig = max((r for r in rows if r["id"].startswith("sns.instagram.") and r["id"].endswith(".followers")), key=lambda r: r["today"], default=None)
    plan = [
        {"id": "ig", "label": "Instagram followers" + (f" ({ig['label'].split(' followers')[0].replace('Instagram ', '')})" if ig else ""),
         "value": ig["today"] if ig else None, "unit": "n", "goal": g["igFollowers"], "steps": g["igSteps"], "link": "followers"},
        {"id": "income", "label": "Income this month", "value": income_jpy, "unit": "jpy", "goal": g["incomeJpy"], "steps": g["incomeSteps"],
         "note": f"Wise income ${income_usd or 0:,.0f} at ¥{rate:g}/$" + (" (from Wise)" if rate_from == "Wise" else " (set in goals)"), "link": "money"},
        {"id": "week", "label": "Tracked hours this week", "value": round(week_min / 60, 1), "unit": "h", "goal": g["weekHours"], "cap": True, "link": "timelog"},
        {"id": "posts", "label": "Posts this month", "value": _sum([fl[d].get("posts.n") for d in month_days]) or 0, "unit": "n", "goal": g["monthPosts"], "link": "post"},
        {"id": "hourly", "label": "Income per tracked hour", "value": round(income_jpy / (month_min / 60)) if income_jpy and month_min >= 60 else None,
         "unit": "jpy", "goal": g["hourlyJpy"], "floor": True, "link": "timelog"},
    ]
    today_rec = recs[days[-1]]
    last_level = max((recs[d].get("levelAt") or 0 for d in days), default=0)
    level_errors = next((recs[d].get("levelErrors") for d in reversed(days) if recs[d].get("levelAt")), {}) or {}
    out = {"days": days[-30:], "plan": plan, "groups": [{"id": a, "label": b} for a, b in GROUPS], "rows": rows,
           "goals": g, "manual": [{"key": k, "label": v, "value": ((today_rec.get("level") or {}).get(k) or {}).get("v")} for k, v in MANUAL.items()],
           "levelAt": last_level, "errors": list(errors.values()) + list(level_errors.values()), "at": int(time.time() * 1000)}
    _memo["view"] = (time.time(), out)
    return out


def refresh(load=None):
    r = record(load, force=True)
    _memo.clear()
    return {**r, "view": view(load)}


def due(now=None):
    now = now or dt.datetime.now()
    if now.hour < 5:
        return False
    return not load_day(now.date().isoformat()).get("levelAt")


def watch(load=None):
    """Desk server (4747 only): today's levels once, after 5:00 by the Mac's clock."""
    time.sleep(90)
    while True:
        try:
            if due():
                record(load)
                view(load)  # also counts and keeps yesterday's flows
        except Exception:
            pass
        time.sleep(600)


if __name__ == "__main__":
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "record":
        print(json.dumps(record(force=True), ensure_ascii=False, indent=1))
    else:
        v = view()
        print(json.dumps({"plan": v["plan"], "rows": len(v["rows"]), "errors": v["errors"], "levelAt": v["levelAt"]}, ensure_ascii=False, indent=1))
