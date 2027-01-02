"""Puts ONE named release of the Secretary's Worker (secretary/) on Cloudflare from this Mac, once.

Tatsuki says yes to each release by name (2027-01-01: the Chat; 2027-01-02: events added in the Calendar stay, and a task put on a time from the + button). It is not a general
auto-deploy: later changes to secretary/ are never published from here. Another release needs his yes again and a new
RELEASE line. It uses the Mac's own wrangler login. Only on 4747 and on main; at most 5 tries, an hour apart.
The result is in desk/data/secretary/cloud.json and in a Mac notification.

  python3 desk/secretary_cloud.py status
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(ROOT)
RELEASE = ("2027-01-02-calendar-task", "")  # the name, and the tables it needs first ("" = none)
WORDS = "Tasks in the Calendar"  # what the notification calls it
TRIES, WAIT = 5, 3600
_busy = threading.Lock()


def path():
    return os.path.join(os.environ.get("SECRETARY_DIR") or os.path.join(ROOT, "data", "secretary"), "cloud.json")


def state():
    try:
        with open(path(), encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(st):
    os.makedirs(os.path.dirname(path()), exist_ok=True)
    with open(path() + ".tmp", "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)
    os.replace(path() + ".tmp", path())


def _run(args, cwd=None):
    npx = shutil.which("npx") or next((p for p in ("/usr/local/bin/npx", "/opt/homebrew/bin/npx", os.path.expanduser("~/.local/bin/npx")) if os.path.exists(p)), "npx")
    env = {**os.environ, "PATH": os.pathsep.join([os.path.dirname(npx), "/usr/local/bin", "/opt/homebrew/bin", os.environ.get("PATH", "/usr/bin:/bin")])}
    r = subprocess.run([npx, "--yes", "wrangler", *args], cwd=cwd or os.path.join(REPO, "secretary"), env=env, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
    return r.returncode, " ".join((r.stderr or r.stdout or "").strip().splitlines()[-3:])[:300]


def due(now=None):
    st = state()
    if st.get("release") != RELEASE[0]:
        return True
    return not st.get("ok") and st.get("tries", 0) < TRIES and (now or time.time()) - st.get("at", 0) > WAIT


def release(run=_run, now=None):
    """The tables first, then the Worker that needs them. The try is written down before it starts, so a crash counts too."""
    now, old = int(now or time.time()), state()
    st = {"release": RELEASE[0], "tries": (old.get("tries", 0) if old.get("release") == RELEASE[0] else 0) + 1, "at": now, "ok": False, "error": "started"}
    _save(st)
    try:
        code, why = run(["d1", "execute", "tatsuki-secretary", "--remote", "--yes", "--file", RELEASE[1]]) if RELEASE[1] else (0, "")
        if not code:
            code, why = run(["deploy"])
        st.update(ok=not code, error=why if code else "")
    except (OSError, subprocess.SubprocessError) as e:
        st["error"] = f"{type(e).__name__}: {str(e)[:200]}"
    _save(st)
    return st


def _go():
    try:
        branch = subprocess.run(["git", "-C", REPO, "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, timeout=20).stdout.strip()
        if branch != "main":
            return
        st = release()
        print("secretary cloud:", json.dumps(st), file=sys.stderr, flush=True)
        words = WORDS + (" is online" if st["ok"] else " could not go online yet")
        subprocess.run(["/usr/bin/osascript", "-e", "on run argv", "-e", "display notification (item 1 of argv) with title \"Secretary\"", "-e", "end run", "--", words], capture_output=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as e:
        print("secretary cloud:", type(e).__name__, e, file=sys.stderr, flush=True)
    finally:
        _busy.release()


def tick(port=None):
    if (port or int(os.environ.get("DESK_PORT") or 4747)) != 4747 or os.environ.get("SECRETARY_DIR") or os.environ.get("DESK_DATA_DIR") or not due():
        return None
    if not os.path.exists(os.path.join(os.path.dirname(path()), "config.json")) or not _busy.acquire(blocking=False):
        return None  # the Secretary was never set up here, or the release is running
    threading.Thread(target=_go, daemon=True).start()  # a deploy takes a minute; the calls must not wait for it
    return True


if __name__ == "__main__":
    print(json.dumps({**state(), "due": due()}, indent=1))
