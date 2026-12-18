#!/usr/bin/env python3
"""Tatsuki's Desk — the bridge to the long-recording transcriber in desk/transcribe/.

The transcriber is its own server on 127.0.0.1:8791, so a Desk restart (pull.sh) never cuts a recording.
The Desk server starts it, keeps it running, and reads its sessions for the Transcribe view. Audio and text
stay in desk/data/transcribe/; backup_data.py never sends that folder anywhere.

  python3 transcribe_desk.py          what the page shows
  python3 transcribe_desk.py start    start the transcriber if it is not running
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(ROOT, "transcribe")
DIR = os.environ.get("TRANSCRIBE_DIR") or os.path.join(ROOT, "data", "transcribe")
PORT = int(os.environ.get("TRANSCRIBE_PORT", "8791"))
URL = f"http://localhost:{PORT}/"
ENGINE_FILES = ("whisper-cli", "models/ggml-large-v3-turbo.bin", "models/ggml-silero-v5.1.2.bin")
ACTIVE = ("queued", "converting", "transcribing", "splitting")
STALE = 30  # seconds without audio before a recording counts as stopped (the same rule as transcribe/server.py)
_lock = threading.Lock()


def running():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/status", timeout=2) as r:
            return r.status == 200
    except OSError:
        return False


def engine_ready():
    engine = os.environ.get("TRANSCRIBE_ENGINE") or os.path.join(APP, "engine")
    return all(os.path.exists(os.path.join(engine, f)) for f in ENGINE_FILES)


def start():
    """Starts the transcriber in its own session, so it outlives the Desk server. Returns True when it answers."""
    with _lock:
        if running():
            return True
        os.makedirs(DIR, exist_ok=True)
        env = {**os.environ, "PORT": str(PORT), "TRANSCRIBE_DIR": DIR}
        with open(os.path.join(DIR, "server.log"), "ab") as log:
            subprocess.Popen([sys.executable, os.path.join(APP, "server.py")], cwd=APP, env=env,
                             stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        for _ in range(40):
            time.sleep(0.25)
            if running():
                return True
        return False


def watch():
    """Run by the Desk server on 4747: start the transcriber, and start it again if it ever stops.
    That is also what resumes a transcription cut off by a restart of the Mac."""
    while True:
        try:
            if not running():
                start()
        except OSError:
            pass
        time.sleep(60)


def _letter_state(folder):
    """A Letter recording's issue (transcribe/newsletter.py): none | draft | sent. Read from its files only."""
    try:
        with open(os.path.join(folder, "letter", "state.json"), encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {}
    if st.get("sentAt"):
        return "sent"
    return "draft" if os.path.exists(os.path.join(folder, "letter", "issue.json")) else "none"


def _blog_state(folder):
    """A Blog recording's post (transcribe/blogpost.py): none | draft | sent | queued. Read from its files only."""
    try:
        with open(os.path.join(folder, "blog", "state.json"), encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {}
    if st.get("queuedAt"):
        return "queued"
    if st.get("sentAt"):
        return "sent"
    return "draft" if os.path.exists(os.path.join(folder, "blog", "post.md")) else "none"


def _lesson_state(folder):
    """An English lesson's report (transcribe/lesson.py): none | making | waiting | ready | error. Read from its files only."""
    d = os.path.join(folder, "lesson")
    try:
        with open(os.path.join(d, "state.json"), encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {}
    rep, vo = os.path.exists(os.path.join(d, "report.json")), os.path.exists(os.path.join(d, "voice.json"))
    if rep and (vo or (st.get("voice") or {}).get("state") in ("error", "off")):
        return "ready"
    if (st.get("claude") or {}).get("state") == "error" and not rep:
        return "error"
    if "waiting" in ((st.get("voice") or {}).get("state"), (st.get("claude") or {}).get("state")):
        return "waiting"
    return "making" if st.get("startedAt") else "none"


def sessions(limit=60):
    out = []
    base = os.path.join(DIR, "sessions")
    try:
        names = os.listdir(base)
    except FileNotFoundError:
        names = []
    for sid in names:
        try:
            with open(os.path.join(base, sid, "meta.json"), encoding="utf-8") as f:
                m = json.load(f)
            size = os.path.getsize(os.path.join(base, sid, "audio.pcm"))
        except (OSError, ValueError):
            continue
        status = m.get("status")
        if status == "deleted":
            continue
        if status == "recording" and time.time() - m.get("last_chunk", 0) > STALE:
            status = "interrupted"
        out.append({"id": m["id"], "title": m.get("title", ""), "created": m.get("created", 0),
                    "duration": size / 32000, "status": status, "done": m.get("done_chunks", 0),
                    "total": m.get("total_chunks", 0), "auto": bool(m.get("auto")), "failed": len(m.get("failed_chunks") or []),
                    "blog": _blog_state(os.path.join(base, sid)) if m.get("purpose") == "blog" else "",
                    "lesson": _lesson_state(os.path.join(base, sid)) if m.get("purpose") == "lesson" else "",
                    "letter": _letter_state(os.path.join(base, sid)) if m.get("purpose") == "letter" else ""})
    out.sort(key=lambda x: x["created"], reverse=True)
    return out if limit is None else out[:limit]


def text(sid):
    """The whole transcript with times and speakers (Copy text on the Desk's list): (code, {text} or {error})."""
    if not re.match(r"^[0-9a-f]{32}$", sid or ""):
        return 400, {"error": "Not a recording"}
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/sessions/{sid}/transcript.txt?ts=1", timeout=20) as r:
            return 200, {"text": r.read().decode("utf-8")}
    except urllib.error.HTTPError:
        return 404, {"error": "No text for this one yet"}
    except OSError:
        return 503, {"error": "The recorder is off. Open Record or import once"}


def copy(sid):
    """Copy text on the list: the whole transcript straight onto the Mac's clipboard. The page cannot do it itself, because
    the click's right to copy is gone once the text has arrived. (code, {ok, chars} or {error})."""
    code, got = text(sid)
    if code != 200:
        return code, got
    env = dict(os.environ, LANG="en_US.UTF-8", LC_ALL="en_US.UTF-8", __CF_USER_TEXT_ENCODING=f"{os.getuid():#x}:0x8000100:0x8000100")
    board = os.environ.get("DESK_TRANSCRIBE_PBOARD")  # a test copies to another pasteboard
    try:
        subprocess.run(["/usr/bin/pbcopy"] + (["-pboard", board] if board else []), input=got["text"].encode("utf-8"), env=env,
                       check=True, timeout=10, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return 500, {"error": "Could not copy"}
    return 200, {"ok": True, "chars": len(got["text"])}


def month(now=None):
    """This month's recordings (the Mac's own time): how many, and how long they are together."""
    first = time.mktime(time.localtime(now or time.time())[:2] + (1, 0, 0, 0, 0, 0, -1))
    mine = [s for s in sessions(None) if s["created"] >= first]
    return {"n": len(mine), "secs": round(sum(s["duration"] for s in mine))}


def auto(body=None, check=False):
    """Auto-recording (desk/transcribe/auto.py), passed on: (status, answer). The page talks only to the Desk server."""
    url = f"http://127.0.0.1:{PORT}/api/auto" + ("?check=1" if check else "")
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="GET" if body is None else "POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.load(e)
        except ValueError:
            return e.code, {"error": "The recorder did not answer"}
    except (OSError, ValueError):
        return 503, {"error": "The recorder is not running", "off": True}


def view():
    return {"running": running(), "engine": engine_ready(), "url": URL, "sessions": sessions(), "month": month()}


if __name__ == "__main__":
    if sys.argv[1:] == ["start"]:
        print("running" if start() else "did not start")
    else:
        print(json.dumps(view(), ensure_ascii=False, indent=2))
