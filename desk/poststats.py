"""Tatsuki's Desk — Post Stats: the numbers of the person's own posts, gathered once a night, read each morning.

Once a day (after 3:30 on the Mac's clock, or the first time the Mac is awake after that) the server reads:
  Instagram  every connected account, through go.tany.im (likes, comments; views, reach, saves and shares where
             Meta gives them), and the words of new comments on the person's own posts (2026-12-08, the person's
             choice: they stay on this Mac; desk/data/poststats is left out of the GitHub backup)
  Threads    every connected account, through go.tany.im (the posts; numbers only if the account allows insights)
  note       the person's signed-in note account (views, likes, comments per article, and new comments' words)
  blog       tany.im/blog views per post, from the Site screen's events
  links      go.tany.im clicks per short link
X is not read (it costs money; the person's choice). Nothing is written anywhere but this Mac.

Each run is one snapshot, days/<the day it covers>.json: what every post stands at, and how much it grew since
the snapshot before. "Yesterday" on the screen and in the morning mail is the newest snapshot.

  python3 desk/poststats.py run      gather now
  python3 desk/poststats.py status   the newest snapshot, in short
"""
import datetime as dt
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
DATA = os.environ.get("POSTSTATS_DIR") or os.path.join(HERE, "data", "poststats")
DAYS = os.path.join(DATA, "days")
STATE = os.path.join(DATA, "state.json")
SEEN = os.path.join(DATA, "seen.json")  # ids of comments already shown (or there before the first night)
RUN_AFTER = (3, 30)  # local time; before the morning mail (4:45)
IG_STATS_DAYS = 30   # per-post insights only for posts this young (one call each)
IG_PAGES = 4         # 50 posts a page
NOTE_PAGES = 40
COUNTS = ("views", "reach", "likes", "comments", "saved", "shares", "reposts", "quotes", "clicks")
PLACES = {"instagram": "Instagram", "threads": "Threads", "note": "note", "blog": "Blog", "x": "X"}
_lock = threading.Lock()


def _load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def _ms(text):
    if not text:
        return 0
    try:
        return int(dt.datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        return 0


# ---------- the places ----------

def _ig_accounts():
    import golinks
    return [(a["account"] if "account" in a else a["id"].split(":", 1)[1], a.get("handle") or "")
            for a in golinks.accounts() if a.get("provider") == "instagram" and not a.get("problem")]


def _th_accounts():
    import golinks
    return [(a["account"] if "account" in a else a["id"].split(":", 1)[1], a.get("handle") or "")
            for a in golinks.accounts() if a.get("provider") == "threads" and not a.get("problem")]


def _go(path):
    import golinks
    return golinks._call("GET", path, timeout=90)


def read_instagram(before):
    """Posts of every connected account; new comments' words only where the count went up."""
    posts, talk, errors = {}, [], {}
    now = time.time() * 1000
    for acc, handle in _ig_accounts():
        try:
            after, items = "", []
            for _ in range(IG_PAGES):
                r = _go(f"/api/ig/{acc}/posts" + (f"?after={after}" if after else ""))
                if not r.get("ok"):
                    raise RuntimeError(r.get("error") or "Instagram did not answer")
                items += r.get("items") or []
                after = r.get("after") or ""
                if not after:
                    break
            for x in items:
                key = f"ig:{x['id']}"
                n = {"likes": x.get("likes"), "comments": x.get("comments")}
                if now - (x.get("at") or 0) < IG_STATS_DAYS * 86400000:
                    s = _go(f"/api/ig/{acc}/stats?media={x['id']}")
                    if s.get("ok"):
                        for k, v in (s.get("stats") or {}).items():
                            n["saved" if k == "saved" else k] = v
                posts[key] = {"place": "instagram", "account": handle, "title": (x.get("text") or "").split("\n")[0][:80],
                              "link": x.get("link") or "", "at": x.get("at") or 0, "n": {k: v for k, v in n.items() if v is not None}}
                old = ((before.get(key) or {}).get("n") or {}).get("comments", 0)
                if (x.get("comments") or 0) > old:
                    c = _go(f"/api/ig/{acc}/talk?media={x['id']}")
                    for t in (c.get("items") or []) if c.get("ok") else []:
                        talk.append({"post": key, "id": f"ig:{t['id']}", "u": t.get("u") or "", "at": t.get("at") or 0, "text": t.get("text") or "", "reply": bool(t.get("reply"))})
        except Exception as e:  # one account failing never stops the others
            errors[f"instagram:{handle}"] = str(e)[:200]
    return posts, talk, errors


def read_threads(before):
    posts, errors = {}, {}
    for acc, handle in _th_accounts():
        try:
            r = _go(f"/api/th/{acc}/posts")
            if not r.get("ok"):
                raise RuntimeError(r.get("error") or "Threads did not answer")
            for x in r.get("items") or []:
                posts[f"th:{x['id']}"] = {"place": "threads", "account": handle, "title": (x.get("text") or "").split("\n")[0][:80],
                                          "link": x.get("link") or "", "at": x.get("at") or 0, "n": dict(x.get("stats") or {})}
        except Exception as e:
            errors[f"threads:{handle}"] = str(e)[:200]
    return posts, [], errors


def _note_text(node):
    """note's comment is a tree of tags; paragraphs become lines."""
    if not isinstance(node, dict):
        return ""
    if node.get("type") == "text":
        return node.get("value") or ""
    inner = "".join(_note_text(c) for c in node.get("children") or [])
    return inner + "\n" if node.get("tag_name") in ("p", "br") else inner


def read_note(before):
    import note_post
    posts, talk = {}, []
    st = note_post.status()
    if not st.get("connected"):
        return {}, [], {"note": "note is not connected"}
    urlname = st.get("handle") or ""
    try:
        page = 1
        while page <= NOTE_PAGES:
            _, v = note_post._req("GET", f"https://note.com/api/v1/stats/pv?filter=all&page={page}&sort=pv")
            d = v.get("data") or {}
            for x in d.get("note_stats") or []:
                key = f"note:{x['key']}"
                posts[key] = {"place": "note", "account": urlname, "title": (x.get("name") or "")[:80],
                              "link": f"https://note.com/{urlname}/n/{x['key']}", "at": (before.get(key) or {}).get("at") or 0,
                              "n": {"views": x.get("read_count") or 0, "likes": x.get("like_count") or 0, "comments": x.get("comment_count") or 0}}
                old = ((before.get(key) or {}).get("n") or {}).get("comments", 0)
                if (x.get("comment_count") or 0) > old:
                    try:  # an article put back to draft or deleted answers 404; its numbers still count
                        _, c = note_post._req("GET", f"https://note.com/api/v3/notes/{x['key']}/note_comments")
                    except Exception:
                        c = {}
                    for t in c.get("data") or []:
                        talk.append({"post": key, "id": f"note:{t.get('key')}", "u": (t.get("user") or {}).get("nickname") or "",
                                     "at": _ms(t.get("created_at")), "text": _note_text(t.get("comment") or {}).strip()[:2000], "reply": not t.get("is_root", True)})
            if d.get("last_page", True) or not d.get("note_stats"):
                break
            page += 1
    except Exception as e:
        return posts, talk, {"note": str(e)[:200]}
    return posts, talk, {}


def read_blog(day):
    """Views of each blog post on that day (all languages together)."""
    import site_sync
    rows = [r for r in site_sync.read_days(day, day) if r.get("e") == "pv"]
    out = {}
    for b in site_sync.blog_posts(rows):
        out[f"blog:{b['slug']}"] = {"place": "blog", "account": "tany.im", "title": b["title"][:80],
                                    "link": f"https://tany.im/blog/{b['slug']}/", "at": 0, "day": {"views": b["n"]}}
    return out, [], {}


def read_links(day):
    import golinks
    out = {}
    for l in golinks.stats(3).get("links") or []:
        n = (l.get("days") or {}).get(day, 0)
        out[l["code"]] = {"source": l.get("source") or "", "original": l.get("original") or "", "clicks": n, "post": l.get("campaign") or ""}
    return out


SOURCES = {"instagram": read_instagram, "threads": read_threads, "note": read_note}


# ---------- one night ----------

def _day_files():
    try:
        return sorted(f[:-5] for f in os.listdir(DAYS) if f.endswith(".json"))
    except OSError:
        return []


def snapshot(day):
    return _load(os.path.join(DAYS, day + ".json"), None)


def run(day=None, sources=None, blog=None, links=None):
    """Gather once. day = the day the numbers cover (yesterday by default)."""
    with _lock:
        day = day or (dt.date.today() - dt.timedelta(days=1)).isoformat()
        prev_day = next((d for d in reversed(_day_files()) if d < day), None)
        prev = (snapshot(prev_day) or {}) if prev_day else {}
        before = prev.get("posts") or {}
        posts, talk, errors = {}, [], {}
        for place, fn in (sources or SOURCES).items():
            p, t, e = fn(before)
            if e and not p:  # keep the last numbers of a place that failed, so its growth is not counted twice later
                posts.update({k: v for k, v in before.items() if v.get("place") == place})
            posts.update(p)
            talk += t
            errors.update(e)
        try:
            b, _, _ = (blog or read_blog)(day)
        except Exception as e:
            b, errors["blog"] = {}, str(e)[:200]
        try:
            ln = (links or read_links)(day)
        except Exception as e:
            ln, errors["links"] = {}, str(e)[:200]
        grew = {}
        for key, p in posts.items():
            old = (before.get(key) or {}).get("n") or {}
            if not prev_day or key not in before and p.get("at") and p["at"] < _ms(day + "T00:00:00+00:00") - 86400000:
                continue  # first night, or an old post seen for the first time: nothing to compare yet
            d = {k: v - (old.get(k) or 0) for k, v in (p.get("n") or {}).items() if isinstance(v, (int, float)) and v - (old.get(k) or 0) > 0}
            if d:
                grew[key] = d
        for key, p in b.items():
            if p["day"]["views"]:
                grew[key] = {"views": p["day"]["views"]}
            posts[key] = {k: v for k, v in p.items() if k != "day"} | {"n": (before.get(key) or {}).get("n") or {}}
            posts[key]["n"] = {"views": (posts[key]["n"].get("views") or 0) + p["day"]["views"]}
        seen = set(_load(SEEN, []))
        new_talk = [] if not prev_day else [c for c in talk if c["id"] not in seen]
        _save(SEEN, sorted(seen | {c["id"] for c in talk}))
        snap = {"day": day, "at": int(time.time() * 1000), "first": not prev_day, "posts": posts, "grew": grew,
                "talk": sorted(new_talk, key=lambda c: c["at"]), "links": ln, "errors": errors}
        _save(os.path.join(DAYS, day + ".json"), snap)
        _save(STATE, {"lastRun": snap["at"], "lastDay": day, "errors": errors})
        return snap


# ---------- reading ----------

def _sum(d):
    out = {}
    for g in d.values():
        for k, v in g.items():
            out[k] = out.get(k, 0) + v
    return out


def view(period="1"):
    days = _day_files()
    n = {"1": 1, "7": 7, "30": 30}.get(str(period), 1)
    snaps = [s for s in (snapshot(d) for d in days[-n:]) if s]
    if not snaps:
        return {"empty": True, "state": _load(STATE, {})}
    last = snaps[-1]
    posts = last["posts"]
    grew, talk, clicks = {}, [], {}
    for s in snaps:
        for k, d in (s.get("grew") or {}).items():
            g = grew.setdefault(k, {})
            for m, v in d.items():
                g[m] = g.get(m, 0) + v
        talk += s.get("talk") or []
        for code, l in (s.get("links") or {}).items():
            c = clicks.setdefault(code, {**l, "clicks": 0})
            c["clicks"] += l["clicks"]
    places = {}
    for k, d in grew.items():
        pl = (posts.get(k) or {}).get("place") or "?"
        p = places.setdefault(pl, {})
        for m, v in d.items():
            p[m] = p.get(m, 0) + v
    rows = []
    for k, p in posts.items():
        rows.append({"key": k, "place": p["place"], "account": p.get("account") or "", "title": p.get("title") or "",
                     "link": p.get("link") or "", "at": p.get("at") or 0, "n": p.get("n") or {}, "grew": grew.get(k) or {}})
    talk.sort(key=lambda c: -c["at"])
    for c in talk:
        c["title"] = (posts.get(c["post"]) or {}).get("title") or ""
        c["place"] = (posts.get(c["post"]) or {}).get("place") or ""
        c["link"] = (posts.get(c["post"]) or {}).get("link") or ""
    total = _sum(grew)
    total["clicks"] = sum(c["clicks"] for c in clicks.values())
    total["newComments"] = len(talk)
    return {"period": str(period), "from": snaps[0]["day"], "to": last["day"], "first": bool(last.get("first")) and n == 1,
            "total": total, "places": places, "posts": rows, "talk": talk[:200],
            "links": sorted([{"code": k, **v} for k, v in clicks.items() if v["clicks"]], key=lambda x: -x["clicks"]),
            "errors": last.get("errors") or {}, "lastRun": last["at"]}


def home():
    """Home's one line: yesterday's views and new comments, or nothing before the first night."""
    v = view("1")
    if v.get("empty"):
        return {}
    t = v["total"]
    return {"day": v["to"], "views": t.get("views", 0), "likes": t.get("likes", 0), "comments": t.get("newComments", 0),
            "clicks": t.get("clicks", 0), "first": v["first"]}


def mail_lines(day=None):
    """The morning mail's section (Japanese, numbers and post titles only, never other people's words).
    With day, nothing unless the newest snapshot is that day's."""
    v = view("1")
    if v.get("empty") or (day and v["to"] != day):
        return []
    t = v["total"]
    lines = [f"閲覧 {t.get('views', 0):,}・いいね {t.get('likes', 0):,}・新しいコメント {t.get('newComments', 0)}・リンク {t.get('clicks', 0)}"]
    top = sorted((r for r in v["posts"] if r["grew"]), key=lambda r: -(r["grew"].get("views") or 0) - 10 * (r["grew"].get("likes") or 0))[:3]
    for r in top:
        g = r["grew"]
        bits = [f"閲覧 +{g['views']}" if g.get("views") else "", f"いいね +{g['likes']}" if g.get("likes") else "", f"コメント +{g['comments']}" if g.get("comments") else ""]
        lines.append(f"・{PLACES.get(r['place'], r['place'])}「{(r['title'] or '（題なし）')[:30]}」{' '.join(b for b in bits if b)}")
    if v["first"]:
        lines.append("（集め始めた日なので、増えた分は明日から出ます）")
    if v["errors"]:
        lines.append("読めなかった所：" + "、".join(v["errors"]))
    return lines


def due(now=None):
    now = now or dt.datetime.now()
    want = (now.date() - dt.timedelta(days=1)).isoformat()
    return (now.hour, now.minute) >= RUN_AFTER and _load(STATE, {}).get("lastDay") != want


def watch():
    time.sleep(60)
    while True:
        try:
            if due():
                run()
        except Exception:
            pass
        time.sleep(600)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "run":
        s = run(sys.argv[2] if len(sys.argv) > 2 else None)
        print(json.dumps({"day": s["day"], "posts": len(s["posts"]), "grew": len(s["grew"]), "talk": len(s["talk"]), "errors": s["errors"]}, ensure_ascii=False))
    else:
        print(json.dumps(home(), ensure_ascii=False))
        print("\n".join(mail_lines()))
