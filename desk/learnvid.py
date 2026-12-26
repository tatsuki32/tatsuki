#!/usr/bin/env python3
"""Tatsuki's Desk — Learn videos: YouTube videos to learn from, with a summary to read before watching.

Videos come in two ways: Claude Code finds them for a topic (/learn-video) and adds them with `add`, or Tatsuki
pastes one link in the Desk. Either way the page shows the summary first; the player loads only on Watch.
The summary is made by the Gemini API, which reads a public YouTube video from its URL on Google's side
(the YouTube site stays blocked on this Mac). Only the URL and a fixed instruction are sent.

Data: desk/data/learnvid/videos.json (one row per video, id = the YouTube video id).
Key: keychain tatsuki-desk-gemini, account api. It never reaches the page.

  python3 desk/learnvid.py add <url> [--title T] [--channel C] [--why W] [--ask A]   (asks the running Desk, by Claude)
  python3 desk/learnvid.py status
  python3 desk/learnvid.py summarize <id>
"""
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
DIR = os.environ.get("LEARNVID_DIR") or os.path.join(os.environ.get("DESK_DATA_DIR") or os.path.join(ROOT, "data"), "learnvid")
FAKE = os.environ.get("LEARNVID_FAKE") == "1"
KEYCHAIN = ("tatsuki-desk-gemini", "api")
MODELS = ("gemini-flash-latest", "gemini-3.5-flash", "gemini-flash-lite-latest")  # the first that answers; the aliases follow Google's current Flash
RETRY_MS = 10 * 60 * 1000  # Gemini busy: try again this much later
RETRIES = 12  # about two hours of tries
QUOTA_MS = 60 * 60 * 1000  # free limit used up: try again this much later
QUOTA_RETRIES = 26  # about a day of hourly tries (the free limit resets once a day)
API = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent"
DESK = os.environ.get("LEARNVID_DESK") or "http://127.0.0.1:4747"
TIMEOUT = 240  # per model; a slow model hands over to the next one
STATUSES = ("new", "summary", "watched")

_lock = threading.Lock()
_running = set()
_slots = threading.Semaphore(2)  # videos Claude added: two at a time (12 at once timed out, 2026-12-26)

ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


class LearnError(Exception):
    pass


class BusyError(LearnError):
    """Gemini is busy (503 etc.): worth trying again later by itself."""
    wait = None  # ms until the next try; None = RETRY_MS


class QuotaError(BusyError):
    """The free daily limit is used up (429): try again in an hour, for about a day."""
    wait = QUOTA_MS


def video_id(url):
    """The 11-character id from a YouTube link (watch, youtu.be, shorts, embed, live), or None."""
    if not isinstance(url, str):
        return None
    url = url.strip()
    if ID_RE.match(url):
        return None  # a bare id is not a link
    if "://" not in url:
        url = "https://" + url
    try:
        u = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    if host.startswith("www.") or host.startswith("m."):
        host = host.split(".", 1)[1]
    vid = None
    if host == "youtu.be":
        vid = u.path.strip("/").split("/")[0]
    elif host in ("youtube.com", "youtube-nocookie.com", "music.youtube.com"):
        parts = [p for p in u.path.split("/") if p]
        if parts[:1] == ["watch"]:
            vid = (urllib.parse.parse_qs(u.query).get("v") or [""])[0]
        elif len(parts) >= 2 and parts[0] in ("shorts", "embed", "live", "v"):
            vid = parts[1]
    return vid if vid and ID_RE.match(vid) else None


def _path():
    return os.path.join(DIR, "videos.json")


def _read():
    try:
        with open(_path(), encoding="utf-8") as f:
            rows = json.load(f)
        return [r for r in rows if isinstance(r, dict) and r.get("id")] if isinstance(rows, list) else []
    except (OSError, ValueError):
        return []


def _write(rows):
    os.makedirs(DIR, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=DIR, prefix=".", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _path())


def _now():
    return int(time.time() * 1000)


def _clip(s, n):
    s = s.strip() if isinstance(s, str) else ""
    return s[:n]


def view():
    rows = [r for r in _read() if not r.get("deleted")]
    rows.sort(key=lambda r: r.get("addedAt") or 0, reverse=True)
    return {"videos": rows, "key": bool(FAKE or _key())}


def get(vid):
    return next((r for r in _read() if r.get("id") == vid), None)


def add(rec):
    """Add one video. rec: url, by (claude|me), and from Claude title, channel, why, ask. Returns (row, created)."""
    rec = rec if isinstance(rec, dict) else {}
    vid = video_id(rec.get("url"))
    if not vid:
        raise LearnError("That is not a YouTube video link.")
    by = "claude" if rec.get("by") == "claude" else "me"
    with _lock:
        rows = _read()
        old = next((r for r in rows if r.get("id") == vid), None)
        if old and not old.get("deleted"):
            return old, False
        row = old or {"id": vid}
        row.update({
            "url": "https://www.youtube.com/watch?v=" + vid,
            "title": _clip(rec.get("title"), 200) or row.get("title") or "",
            "channel": _clip(rec.get("channel"), 120) or row.get("channel") or "",
            "why": _clip(rec.get("why"), 400),
            "ask": _clip(rec.get("ask"), 400),
            "by": by,
            "full": bool(rec.get("full")),
            "addedAt": _now(),
            "status": "new",
            "deleted": False,
        })
        if not (row.get("summary") or {}).get("state") == "done":
            row["summary"] = {"state": "pending"}
        if not old:
            rows.append(row)
        _write(rows)
    return row, True


def _update(vid, fn):
    with _lock:
        rows = _read()
        row = next((r for r in rows if r.get("id") == vid), None)
        if not row:
            raise LearnError("No such video.")
        fn(row)
        _write(rows)
        return row


def set_status(vid, status):
    if status not in STATUSES:
        raise LearnError("Unknown status.")

    def f(r):
        r["status"] = status
        r["doneAt"] = _now() if status != "new" else None
    return _update(vid, f)


def remove(vid):
    return _update(vid, lambda r: r.update({"deleted": True}))


# ---------------------------------------------------------------- Gemini

LANG = "en"  # 2026-12-20: summaries in English, harder words with (IPA, Japanese) the first time
VERSION = 2  # 2026-12-05: the content itself (scenes with who, when, what, numbers; facts; lessons; background), not a short gist

MORE = """
This reader usually watches this channel every day and wants to know everything in the video without opening it. So be fuller than above:
- sections: 10-20 items that cover the whole video from start to end with no gaps, 4-10 sentences each. Say who said what (in your own words), how each person reacted, the turning points, prices, numbers, recipes and amounts, and the jokes that matter.
- Do not tease or hold anything back: answer the question in the title, and say how it ended.
- overview: start with the answer to the title.
"""

PROMPT = """You help someone read the content of a YouTube video before deciding to watch it. Watch the whole video (sound and picture) and write in English (American spelling).
Do not summarize abstractly. Do not write impressions of how the video is made ("well-paced", "clearly explained"); write what is actually said and shown.
For history or explainers: the events, names, years, places, numbers, causes and results, as the video says them.
For stories, films, entertainment and vlogs: the people, what happened and how it ended, the structure, the background and the point.
Do not add anything the video does not say. Put doubts about accuracy in trust.

Vocabulary help (the reader is a Japanese learner of English): for each word or phrase at about Eiken Grade Pre-1 or above (roughly CEFR B2 and harder; not everyday words), add the IPA and a short Japanese translation in parentheses right after it, the first time it appears only. Example: "a lingering (/ˈlɪŋɡərɪŋ/, なかなか消えない) doubt". Proper names get no parentheses.

- overview: what the video is and its main point. 2-3 sentences.
- sections: the content scene by scene, in order, 5-12 items. t is the start in whole seconds, title a short heading, detail 3-8 concrete sentences on what is actually said there (who, when, where, what, what happened, numbers).
- facts: concrete facts or data from the video (for stories, the key events), one sentence each, 5-15 items. Keep years, numbers and names as they are.
- lessons: 3-5 things to learn or think about, tied to this video, 1-2 sentences each.
- background: the time, society or people needed to understand it, within what the video touches. 2-5 sentences, or an empty string.
- verdict: is it worth watching, what you gain and what is shallow. 1-2 sentences.
- trust: who made it (university, museum, expert, individual, as far as known), whether it shows sources, exaggeration, bias or gaps. Say "unknown" when unknown. 1-3 sentences.
- title, channel: as shown on screen.
- durationSec: the length in whole seconds.
"""

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "channel": {"type": "STRING"},
        "durationSec": {"type": "INTEGER"},
        "overview": {"type": "STRING"},
        "sections": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
            "t": {"type": "INTEGER"}, "title": {"type": "STRING"}, "detail": {"type": "STRING"}},
            "required": ["t", "title", "detail"]}},
        "facts": {"type": "ARRAY", "items": {"type": "STRING"}},
        "lessons": {"type": "ARRAY", "items": {"type": "STRING"}},
        "background": {"type": "STRING"},
        "verdict": {"type": "STRING"},
        "trust": {"type": "STRING"},
    },
    "required": ["overview", "sections", "facts", "lessons", "background", "verdict", "trust", "title", "channel", "durationSec"],
}


def _key():
    if FAKE:
        return "fake"
    try:
        out = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", KEYCHAIN[0], "-a", KEYCHAIN[1], "-w"],
                             capture_output=True, text=True, timeout=10)
        return out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _fake(url):
    return {"title": "Test video", "channel": "Test channel", "durationSec": 600,
            "overview": "テストの動画です。言いたいことは一つ。",
            "sections": [{"t": 0, "title": "はじめに", "detail": "1861年に始まった。"}, {"t": 120, "title": "本題", "detail": "62万人が亡くなった。"}],
            "facts": ["1861年4月12日に開戦した。"], "lessons": ["妥協の先送りは高くつく。"], "background": "奴隷制をめぐる対立。",
            "verdict": "テストなので見なくてよい。", "trust": "テスト用の偽物。"}, "fake"


def _ask_gemini(url, more=False):
    """(answer dict, model) or raises LearnError with a sentence for the page."""
    if FAKE:
        return _fake(url)
    key = _key()
    if not key:
        raise LearnError("Gemini key is not set. Add it to the keychain as tatsuki-desk-gemini.")
    body = json.dumps({
        "contents": [{"parts": [{"file_data": {"file_uri": url}}, {"text": PROMPT + (MORE if more else "")}]}],
        "generationConfig": {"responseMimeType": "application/json", "responseSchema": SCHEMA,
                             "mediaResolution": "MEDIA_RESOLUTION_LOW", "temperature": 0.3, "maxOutputTokens": 32768},
    }).encode()
    last = "Gemini did not answer."
    denied = ""
    quota = False
    for model in MODELS:
        req = urllib.request.Request(API % model, data=body, method="POST",
                                     headers={"Content-Type": "application/json", "x-goog-api-key": key})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                data = json.load(r)
        except urllib.error.HTTPError as e:
            msg = ""
            try:
                msg = json.load(e).get("error", {}).get("message", "")
            except (ValueError, AttributeError):
                pass
            if e.code in (404, 500, 503):
                last = "Gemini is busy or unavailable right now (%d). Try again later." % e.code
                continue  # try the next model
            if e.code == 429:
                quota = True
                continue  # the free limit is counted per model
            if e.code in (400, 403) and ("private" in msg.lower() or "unavailable" in msg.lower()):
                raise LearnError("Gemini can only read public videos.")
            if e.code == 403:
                denied = "Google does not let Gemini read this video (403 with every model; often the owner limits it). Watch it, or try another video."
                continue  # another model may be allowed to read it
            raise LearnError("Gemini said no (%d). %s" % (e.code, msg[:160]))
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            if isinstance(e, socket.timeout) or isinstance(getattr(e, "reason", None), socket.timeout):
                last = "Gemini took too long. The Desk tries again by itself."
                continue  # the bigger models can hang for minutes when Google is busy; the light one often answers
            raise BusyError("Could not reach Gemini, or it took too long. The Desk tries again by itself.")
        try:
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(text), model
        except (KeyError, IndexError, TypeError, ValueError):
            reason = ((data.get("candidates") or [{}])[0] or {}).get("finishReason") or (data.get("promptFeedback") or {}).get("blockReason")
            raise LearnError("Gemini's answer could not be read%s." % (" (%s)" % reason if reason else ""))
    if quota:
        raise QuotaError("Gemini's free limit is used up for now. The Desk tries again every hour.")
    if denied:
        raise LearnError(denied)
    raise BusyError(last)


def _clean(ans, model):
    secs = []
    for row in ans.get("sections") or []:
        if not isinstance(row, dict):
            continue
        try:
            t = max(0, int(row.get("t") or 0))
        except (TypeError, ValueError):
            continue
        title, detail = _clip(row.get("title"), 120), _clip(row.get("detail"), 2000)
        if title or detail:
            secs.append({"t": t, "title": title, "detail": detail})
    secs.sort(key=lambda x: x["t"])
    lines = lambda k, n, m: [x for x in (_clip(v, m) for v in (ans.get(k) or []) if isinstance(v, str)) if x][:n]
    try:
        dur = max(0, int(ans.get("durationSec") or 0))
    except (TypeError, ValueError):
        dur = 0
    return {"state": "done", "v": VERSION, "text": _clip(ans.get("overview"), 1000), "sections": secs[:24],
            "facts": lines("facts", 20, 300), "lessons": lines("lessons", 6, 400), "background": _clip(ans.get("background"), 1500),
            "verdict": _clip(ans.get("verdict"), 400), "trust": _clip(ans.get("trust"), 600),
            "title": _clip(ans.get("title"), 200), "channel": _clip(ans.get("channel"), 120),
            "durationSec": dur, "model": model, "lang": LANG, "at": _now()}


def summarize(vid):
    """Make the summary now (blocking). Returns the row."""
    row = get(vid)
    if not row:
        raise LearnError("No such video.")
    tries = (row.get("summary") or {}).get("tries") or 0
    _update(vid, lambda r: r.update({"summary": {"state": "running", "tries": tries, "at": _now()}}))
    try:
        ans, model = _ask_gemini(row["url"], bool(row.get("full")))
        s = _clean(ans, model)
        if not s["text"] and not s["sections"]:
            raise LearnError("Gemini's answer was empty.")
    except BusyError as e:
        tries = ((row.get("summary") or {}).get("tries") or 0) + 1
        if tries < (QUOTA_RETRIES if isinstance(e, QuotaError) else RETRIES):
            return _update(vid, lambda r: r.update({"summary": {"state": "waiting", "error": str(e), "tries": tries,
                                                                  "nextAt": _now() + (e.wait or RETRY_MS), "at": _now()}}))
        return _update(vid, lambda r: r.update({"summary": {"state": "error", "error": str(e), "at": _now()}}))
    except LearnError as e:
        return _update(vid, lambda r: r.update({"summary": {"state": "error", "error": str(e), "at": _now()}}))

    def f(r):
        r["summary"] = s
        r["title"] = r.get("title") or s["title"]
        r["channel"] = r.get("channel") or s["channel"]
        if s["durationSec"]:
            r["duration"] = s["durationSec"]
    return _update(vid, f)


def kick(vid):
    """Summarize in the background, once at a time per video."""
    with _lock:
        if vid in _running:
            return
        _running.add(vid)

    def run():
        try:
            if (get(vid) or {}).get("by") == "me":
                summarize(vid)  # a link he pasted himself does not wait in line
            else:
                with _slots:
                    summarize(vid)
        except LearnError:
            pass
        finally:
            with _lock:
                _running.discard(vid)
    threading.Thread(target=run, daemon=True).start()


def due(now=None):
    """Ids whose summary should start now: cut off (pending, running) or waiting and past nextAt."""
    now = now or _now()
    out = []
    for r in sorted(_read(), key=lambda r: (not r.get("full"), -(r.get("addedAt") or 0))):  # the daily channels first, newest first
        s = r.get("summary") or {}
        if r.get("deleted"):
            continue
        if s.get("state") in ("pending", "running") or (s.get("state") == "waiting" and (s.get("nextAt") or 0) <= now) \
                or (s.get("state") == "done" and (s.get("v") or 1) < VERSION):  # a summary in the old short form is made again
            out.append(r["id"])
    return out


def watch():
    """In the server (4747): every minute, start the summaries that are due (after a restart, after Gemini was busy)."""
    while True:
        try:
            for vid in due():
                kick(vid)
        except Exception:
            pass
        try:
            import learnvid_channels  # the chosen channels: daily ones at 22:00 Japan time, the rest every 3 days
            learnvid_channels.tick()
        except Exception:
            pass
        time.sleep(60)


# ---------------------------------------------------------------- server

def handle(method, parts, rec):
    """parts after /api/: ["learnvids"] | ["learnvids","add"] | ["learnvids",<id>] | ["learnvids",<id>,<action>]."""
    rec = rec if isinstance(rec, dict) else {}
    try:
        if method == "GET" and parts == ["learnvids"]:
            return 200, view()
        if method == "POST" and parts == ["learnvids", "add"]:
            row, created = add(rec)
            if created or (row.get("summary") or {}).get("state") in ("pending", "error"):
                kick(row["id"])
            return 200, {"video": get(row["id"]), "created": created}
        if len(parts) >= 2 and not ID_RE.match(parts[1]):
            return 404, {"error": "no such video"}
        if method == "PUT" and len(parts) == 2:
            return 200, {"video": set_status(parts[1], rec.get("status"))}
        if method == "POST" and len(parts) == 3 and parts[2] == "summarize":
            if not get(parts[1]):
                return 404, {"error": "no such video"}
            _update(parts[1], lambda r: r.update({"summary": {"state": "pending"}}))  # Try again: the count starts over
            kick(parts[1])
            return 200, {"video": get(parts[1])}
        if method == "POST" and len(parts) == 3 and parts[2] == "remove":
            return 200, {"video": remove(parts[1])}
    except LearnError as e:
        return 400, {"error": str(e)}
    return 405, {"error": "method not allowed"}


# ---------------------------------------------------------------- CLI

def _cli_add(argv):
    if not argv:
        print("usage: learnvid.py add <url> [--title T] [--channel C] [--why W] [--ask A]")
        return 2
    rec = {"url": argv[0], "by": "claude"}
    i = 1
    while i < len(argv) - 1:
        k = argv[i].lstrip("-")
        if k in ("title", "channel", "why", "ask"):
            rec[k] = argv[i + 1]
        i += 2
    if not video_id(rec["url"]):
        print("not a YouTube video link: " + rec["url"])
        return 2
    req = urllib.request.Request(DESK + "/api/learnvids/add", data=json.dumps(rec).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Origin": DESK})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            out = json.load(r)
    except (urllib.error.URLError, OSError) as e:
        print("the Desk is not running on " + DESK + " (" + str(e) + ")")
        return 1
    v = out.get("video") or {}
    print(("added: " if out.get("created") else "already there: ") + v.get("id", "") + " " + (v.get("title") or ""))
    return 0


def main(argv):
    cmd = argv[0] if argv else "status"
    if cmd == "add":
        return _cli_add(argv[1:])
    if cmd == "status":
        for r in view()["videos"]:
            s = r.get("summary") or {}
            print(r["id"], r.get("status"), s.get("state"), r.get("by"), (r.get("title") or "")[:60])
        return 0
    if cmd == "summarize" and len(argv) > 1:
        r = summarize(argv[1])
        s = r.get("summary") or {}
        print(json.dumps(s, ensure_ascii=False, indent=1))
        return 0 if s.get("state") == "done" else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
