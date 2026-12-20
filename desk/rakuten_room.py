#!/usr/bin/env python3
"""Rakuten ROOM posts on the Money screen: likes per post and followers, week by week.

Rakuten's affiliate report says what sold, not which ROOM post got the click.
ROOM's own public pages show each post's likes and the follower list without
signing in, so once a day the Desk server reads them (room.rakuten.co.jp/api,
the same calls the ROOM web page makes) and keeps a small snapshot.
It only reads. It never likes, follows, posts or edits.

Files in desk/data/rakuten/room/ (RAKUTEN_DIR/room):
  settings.json  {"user": "<ROOM user number>", "handle": "room_…"}
  posts.json     {id: {"text","item","price","created","likes","history":{date: likes}}}
  state.json     {"followers", "followersHistory": {date: n}, "lastRead", "error"}

  python3 desk/rakuten_room.py read      read now
  python3 desk/rakuten_room.py status
"""
import datetime as dt
import http.client
import json
import os
import re
import sys
import time
import urllib.request

import rakuten_aff

API = "https://room.rakuten.co.jp/api/"
UA = "Mozilla/5.0 (Macintosh) TatsukiDesk"
DEFAULT = {"user": "1000007069175418", "handle": "room_2216b6ccdf"}


def folder():
    d = os.path.join(rakuten_aff.folder(), "room")
    os.makedirs(d, exist_ok=True)
    return d


def _read(name, default):
    try:
        with open(os.path.join(folder(), name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(name, value):
    p = os.path.join(folder(), name)
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(p + ".tmp", p)


def settings():
    s = dict(DEFAULT)
    s.update(_read("settings.json", {}))
    return s


def _get(path, fetch=None):
    if fetch:
        return fetch(path)
    req = urllib.request.Request(API + path, headers={"User-Agent": UA, "Accept": "application/json"})
    for tries in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except http.client.IncompleteRead:
            if tries == 2:
                raise
            time.sleep(3)


def _pages(path, fetch=None, cap=100):
    """All rows, page by page. Stops when a page brings nothing new (ROOM repeats the last page)."""
    out, seen, after = [], set(), ""
    for _ in range(cap):
        sep = "&" if "?" in path else "?"
        j = _get(path + sep + "api_version=1&limit=20" + ("&after_id=" + after if after else ""), fetch)
        d = [x for x in (j.get("data") or []) if str(x.get("id")) not in seen]
        if not d:
            break
        seen.update(str(x.get("id")) for x in d)
        out += d
        nxt = (j.get("meta") or {}).get("after_id") or str(d[-1].get("id"))
        if len(j.get("data") or []) < 20 or nxt == after:
            break
        after = str(nxt)
        time.sleep(1)
    return out


def _count(t):
    t = t.replace(",", "")
    return int(float(t[:-1]) * 1000) if t.endswith("K") else int(float(t))


def followers(handle, fetch=None):
    """The follower count shown on the public ROOM page ("フォロー 2 フォロワー 27")."""
    if fetch:
        html = fetch("page:" + handle)
    else:
        req = urllib.request.Request("https://room.rakuten.co.jp/%s/items" % handle, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=30) as r:
            html = r.read().decode("utf-8", "replace")
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"<script[\s\S]*?</script>", " ", html)))
    m = re.search(r"フォロワー ([\d.,]+K?)", text)
    if not m:
        raise ValueError("follower count not found on the ROOM page")
    return _count(m.group(1))


def read(fetch=None, today=None):
    """Read posts and followers once and store a snapshot for today."""
    s = settings()
    day = today or dt.date.today().isoformat()
    st = _read("state.json", {})
    try:
        posts = _pages(s["user"] + "/collects", fetch)
        fans = followers(s["handle"], fetch)
    except Exception as e:  # network, Rakuten changed the page
        st["error"] = str(e)[:200]
        st["errorAt"] = day
        _write("state.json", st)
        return {"ok": False, "error": st["error"]}
    old = _read("posts.json", {})
    new = {}
    for p in posts:
        pid = str(p.get("id"))
        item = p.get("item") or {}
        rec = old.get(pid, {"history": {}})
        rec.update({"text": p.get("content") or "", "item": (p.get("name") or item.get("name") or "")[:120],
                    "price": item.get("price") or 0, "created": (p.get("created_at") or "")[:10],
                    "likes": p.get("likes") or 0, "url": item.get("url") or ""})
        rec["history"][day] = rec["likes"]
        new[pid] = rec
    _write("posts.json", new)
    st.setdefault("followersHistory", {})[day] = fans
    st.update({"followers": fans, "posts": len(new), "lastRead": day, "error": ""})
    _write("state.json", st)
    return {"ok": True, "posts": len(new), "followers": fans}


def _ago(hist, days, today):
    """Likes as of `days` ago (the latest snapshot on or before that day)."""
    cut = (dt.date.fromisoformat(today) - dt.timedelta(days=days)).isoformat()
    past = [k for k in hist if k <= cut]
    return hist[max(past)] if past else None


def view(today=None):
    today = today or dt.date.today().isoformat()
    s, st, posts = settings(), _read("state.json", {}), _read("posts.json", {})
    rows = []
    for pid, p in posts.items():
        was = _ago(p.get("history", {}), 7, today)
        rows.append({"id": pid, "item": p.get("item", ""), "text": p.get("text", "")[:140], "price": p.get("price", 0),
                     "likes": p.get("likes", 0), "week": (p.get("likes", 0) - was) if was is not None else None,
                     "url": "https://room.rakuten.co.jp/%s/%s" % (s["handle"], pid)})
    rows.sort(key=lambda r: (-(r["week"] or 0), -r["likes"]))
    fh = st.get("followersHistory", {})
    fw = _ago(fh, 7, today)
    short = sum(1 for p in posts.values() if len(p.get("text", "")) < 150)
    return {"handle": s["handle"], "url": "https://room.rakuten.co.jp/%s/items" % s["handle"],
            "followers": st.get("followers", 0), "followersWeek": (st.get("followers", 0) - fw) if fw is not None else None,
            "posts": len(posts), "likes": sum(r["likes"] for r in rows), "top": rows[:5],
            "short": short, "lastRead": st.get("lastRead", ""), "error": st.get("error", "")}


def due(now=None):
    now = now or dt.datetime.now()
    return now.hour >= 5 and _read("state.json", {}).get("lastRead") != now.date().isoformat()


def watch():
    """server.py starts this (4747 only): read once a day after 5:00."""
    time.sleep(90)
    while True:
        try:
            if due():
                read()
        except Exception:
            pass
        time.sleep(1800)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "read":
        print(json.dumps(read(), ensure_ascii=False))
    else:
        print(json.dumps(view(), ensure_ascii=False, indent=1))
