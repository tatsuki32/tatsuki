#!/usr/bin/env python3
"""Tatsuki's Desk — Learn videos: watch chosen YouTube channels and add their new videos every 3 days.

YouTube stays blocked on this Mac, so the channel feed is read on Cloudflare's side by go.tany.im
(GET /api/yt/feed?c=<@handle or UC id>, the Desk key). New videos go into Learn videos, where the
summary is made as usual, so Tatsuki reads the summary instead of opening YouTube.

The list is desk/data/learnvid/channels.json (not in the repo): [{"c": "@handle", "name", "kind": fav|lang, "lang"}].
State: channels-state.json ({last, seen: {c: [ids]}, errors: {c: text}}).

  python3 desk/learnvid_channels.py status
  python3 desk/learnvid_channels.py check      (now, even if 3 days have not passed)
"""
import json
import os
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import learnvid  # noqa: E402

EVERY_MS = 3 * 24 * 3600 * 1000
NEW_DAYS = 7          # only videos from the last week count as new
PER_CHANNEL = 2       # at most this many new videos per channel per check
PER_RUN = 12          # and this many in all (Gemini's free limit)
_feed = None          # test hook: a function c -> feed dict


def _path(name):
    return os.path.join(learnvid.DIR, name)


def _load(name, default):
    try:
        with open(_path(name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save(name, data):
    os.makedirs(learnvid.DIR, exist_ok=True)
    tmp = _path(name) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _path(name))


def channels():
    return [c for c in _load("channels.json", []) if isinstance(c, dict) and c.get("c") and not c.get("off")]


def _get_feed(c):
    if _feed:
        return _feed(c)
    import golinks
    return golinks._call("GET", "/api/yt/feed?c=" + urllib.parse.quote(c, safe="@"), timeout=30)


def _ts(iso):
    try:
        from datetime import datetime
        return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)
    except (ValueError, AttributeError):
        return 0


def check(force=False, now=None):
    """Read every channel once and add its new videos. Returns {added: [...], errors: {...}} or {skipped: True}."""
    now = now or learnvid._now()
    st = _load("channels-state.json", {})
    if not force and now - (st.get("last") or 0) < EVERY_MS:
        return {"skipped": True}
    seen = st.get("seen") or {}
    known = {r["id"] for r in learnvid._read()}  # removed videos too: never add them back
    added, errors = [], {}
    for ch in channels():
        c = ch["c"]
        try:
            f = _get_feed(c)
        except Exception as e:  # one channel failing does not stop the others
            errors[c] = str(e)[:200]
            continue
        if f.get("error"):
            errors[c] = str(f["error"])[:200]
            continue
        vids = [v for v in f.get("videos") or [] if not v.get("short")]
        first = c not in seen
        old = set(seen.get(c) or [])
        fresh = [v for v in vids if v["id"] not in old and v["id"] not in known
                 and now - _ts(v.get("published", "")) < NEW_DAYS * 86400000]
        if first:
            fresh = fresh[:1]  # the first time: just the newest one, not the whole back catalog
        for v in fresh[:PER_CHANNEL]:
            if len(added) >= PER_RUN:
                break
            name = ch.get("name") or f.get("name") or c
            row, created = learnvid.add({
                "url": "https://www.youtube.com/watch?v=" + v["id"], "by": "claude", "title": v.get("title"),
                "channel": f.get("name") or name,
                "why": "New from %s%s" % (name, " (%s)" % ch["lang"] if ch.get("lang") else ""),
                "ask": "channel:" + c,
            })
            if created:
                added.append({"id": v["id"], "channel": name, "title": v.get("title")})
                known.add(v["id"])
        seen[c] = [v["id"] for v in vids][:30]
    _save("channels-state.json", {"last": now, "seen": seen, "errors": errors})
    return {"added": added, "errors": errors}


def tick():
    """Called from learnvid.watch every minute; does the work only every 3 days."""
    try:
        r = check()
        for v in r.get("added") or []:
            learnvid.kick(v["id"])
    except Exception:
        pass


def status():
    st = _load("channels-state.json", {})
    return {"channels": channels(), "last": st.get("last"), "errors": st.get("errors") or {},
            "next": (st.get("last") or 0) + EVERY_MS}


def main(argv):
    cmd = argv[0] if argv else "status"
    if cmd == "check":
        r = check(force=True)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0
    if cmd == "status":
        s = status()
        print("channels:", len(s["channels"]), "last:", time.strftime("%Y-%m-%d %H:%M", time.localtime((s["last"] or 0) / 1000)))
        for c, e in s["errors"].items():
            print("  error", c, e)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
