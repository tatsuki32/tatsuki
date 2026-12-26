#!/usr/bin/env python3
"""Tatsuki's Desk — Learn videos: watch chosen YouTube channels and add their new videos.

YouTube stays blocked on this Mac, so the channel feed is read on Cloudflare's side by go.tany.im
(GET /api/yt/feed?c=<@handle or UC id>, the Desk key). New videos go into Learn videos, where the
summary is made as usual, so Tatsuki reads the summary instead of opening YouTube.

Channels with "daily": true are checked every night at 22:00 Japan time (the ones he would open every day). They get
a fuller write-up, and when that is ready one message goes to Telegram and the Mac. The others: every 3 days, no message.

The list is desk/data/learnvid/channels.json (not in the repo): [{"c": "@handle", "name", "kind": fav|lang, "lang", "daily", "off"}].
State: channels-state.json ({last, seen: {c: [ids]}, ids: {c: UC id}, errors: {c: text},
daily: {slot, tries, next}, tell: {id: ms}}).

  python3 desk/learnvid_channels.py status
  python3 desk/learnvid_channels.py check      (every channel now)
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
DAILY_HOUR_UTC = 13   # 22:00 in Japan
DAILY_TRIES = 4       # a daily channel that could not be read is tried again
DAILY_RETRY_MS = 30 * 60 * 1000
TELL_WAIT_MS = 75 * 60 * 1000  # do not hold the message for one slow video longer than this
QUIET = (4 * 60 + 30, 21 * 60 + 30)  # messages only between these minutes of the day, on this Mac's clock
PER_CHANNEL = 2       # at most this many new videos per channel per check
PER_RUN = 12          # and this many in all (Gemini's free limit)
_send = None          # test hook: a function (title, text)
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


def slot(now):
    """The last 22:00 in Japan before now, in ms."""
    day, at = 86400000, DAILY_HOUR_UTC * 3600000
    return (now - at) // day * day + at


def check(force=False, now=None):
    """Read the channels that are due and add their new videos. Returns {added, errors} or {skipped: True}."""
    now = now or learnvid._now()
    st = _load("channels-state.json", {})
    chans, d = channels(), st.get("daily") or {}
    errors = dict(st.get("errors") or {})
    tonight = slot(now)
    fresh_night = d.get("slot") != tonight
    todo = []
    if force or fresh_night:
        todo += [c for c in chans if c.get("daily")]
        d = {"slot": tonight, "tries": 1, "next": now + DAILY_RETRY_MS}
    elif d.get("tries", 1) < DAILY_TRIES and now >= d.get("next", 0):
        todo += [c for c in chans if c.get("daily") and c["c"] in errors]
        d = {"slot": tonight, "tries": d.get("tries", 1) + 1, "next": now + DAILY_RETRY_MS}
    if force or now - (st.get("last") or 0) >= EVERY_MS:
        todo += [c for c in chans if not c.get("daily")]
        st["last"] = now
    if not todo:
        return {"skipped": True}
    seen, ids, tell = st.get("seen") or {}, st.get("ids") or {}, st.get("tell") or {}
    known = {r["id"] for r in learnvid._read()}  # removed videos too: never add them back
    added = []
    for ch in todo:
        c, daily = ch["c"], bool(ch.get("daily"))
        errors.pop(c, None)
        try:
            f = _get_feed(ids.get(c) or c)
        except Exception as e:  # one channel failing does not stop the others
            errors[c] = str(e)[:200]
            continue
        if f.get("error"):
            errors[c] = str(f["error"])[:200]
            continue
        if f.get("channelId"):
            ids[c] = f["channelId"]  # next time YouTube is asked once, not twice
        vids = [v for v in f.get("videos") or [] if not v.get("short")]
        first = c not in seen
        old = set(seen.get(c) or [])
        fresh = [v for v in vids if v["id"] not in old and v["id"] not in known
                 and now - _ts(v.get("published", "")) < NEW_DAYS * 86400000]
        if first:
            fresh = fresh[:1]  # the first time: just the newest one, not the whole back catalog
        later = set()
        for n, v in enumerate(fresh):
            if len(added) >= PER_RUN or n >= PER_CHANNEL:
                later.add(v["id"])  # over the limit: left for the next check
                continue
            name = ch.get("name") or f.get("name") or c
            row, created = learnvid.add({
                "url": "https://www.youtube.com/watch?v=" + v["id"], "by": "claude", "title": v.get("title"),
                "channel": f.get("name") or name,
                "why": "New from %s%s" % (name, " (%s)" % ch["lang"] if ch.get("lang") else ""),
                "ask": "channel:" + c, "full": daily,
            })
            if created:
                added.append({"id": v["id"], "channel": name, "title": v.get("title")})
                known.add(v["id"])
                if daily:
                    tell[v["id"]] = now
        seen[c] = [v["id"] for v in vids if v["id"] not in later][:30]
    st.update({"seen": seen, "ids": ids, "errors": errors, "daily": d, "tell": tell})
    _save("channels-state.json", st)
    return {"added": added, "errors": errors}


def message(ready, failed):
    """(title, text) for the videos that are written up, and those that could not be."""
    n = len(ready)
    title = "%d new video%s to read" % (n, "" if n == 1 else "s") if n else "New videos, but no write-up"
    parts = ["%s: %s\n%s" % (r.get("channel") or "", r.get("title") or "", (r["summary"].get("text") or "")[:450]) for r in ready]
    parts += ["%s: %s\nCould not be written up." % (r.get("channel") or "", r.get("title") or "") for r in failed]
    return title, "\n\n".join(parts)


def _deliver(title, text, names):
    if _send:
        return _send(title, text)
    if learnvid.FAKE:
        return None
    import notify
    import tg_notify
    try:
        tg_notify.send_telegram("%s\n\n%s\n\nThe whole story: Desk > Learn videos" % (title, text))
    except Exception as e:
        print("learnvid: Telegram failed:", e, flush=True)
    notify.show_mac({"title": title, "body": ", ".join(names) + ". Open Learn videos on the Desk.", "tier": "digest"})


def tell(now=None):
    """One message when tonight's write-ups are ready. Slow ones come in a later message; nothing at night."""
    now = now or learnvid._now()
    st = _load("channels-state.json", {})
    wait = st.get("tell") or {}
    if not wait:
        return False
    lt = time.localtime(now / 1000)
    if not QUIET[0] <= lt.tm_hour * 60 + lt.tm_min < QUIET[1]:
        return False
    rows = {r["id"]: r for r in learnvid._read() if r["id"] in wait and not r.get("deleted")}
    state = lambda r: (r.get("summary") or {}).get("state")
    ready = [r for r in rows.values() if state(r) == "done"]
    failed = [r for r in rows.values() if state(r) == "error"]
    working = {r["id"] for r in rows.values() if state(r) not in ("done", "error")}
    if any(now - wait[i] < TELL_WAIT_MS for i in working):
        return False
    st["tell"] = {i: wait[i] for i in working}
    _save("channels-state.json", st)  # saved first: a failed send never repeats every minute
    if not ready and not failed:
        return False
    title, text = message(ready, failed)
    _deliver(title, text, sorted({r.get("channel") or "" for r in ready + failed}))
    return True


def tick():
    """Called from learnvid.watch every minute."""
    try:
        r = check()
        for v in r.get("added") or []:
            learnvid.kick(v["id"])
        tell()
    except Exception as e:
        print("learnvid channels:", e, flush=True)


def status():
    st = _load("channels-state.json", {})
    return {"channels": channels(), "last": st.get("last"), "errors": st.get("errors") or {},
            "next": (st.get("last") or 0) + EVERY_MS,
            "nextDaily": slot(learnvid._now()) + 86400000, "tell": st.get("tell") or {}}


def main(argv):
    cmd = argv[0] if argv else "status"
    if cmd == "check":
        r = check(force=True)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0
    if cmd == "status":
        s = status()
        print("channels:", len(s["channels"]), "last:", time.strftime("%Y-%m-%d %H:%M", time.localtime((s["last"] or 0) / 1000)))
        print("daily:", ", ".join(c["name"] for c in s["channels"] if c.get("daily")),
              "| next:", time.strftime("%Y-%m-%d %H:%M", time.localtime(s["nextDaily"] / 1000)), "| to tell:", len(s["tell"]))
        for c, e in s["errors"].items():
            print("  error", c, e)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
