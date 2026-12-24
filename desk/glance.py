#!/usr/bin/env python3
"""Tatsuki's Desk — Glance. Two ways, chosen in the Desk (mode):

- "video" (the default since 2026-11-30, requirements https://claude.ai/artifact/1KJSgautoDNWqpUtDfkZn1):
  4:00-20:00 by the Mac's clock (weekends too, unless switched off), the capture app counts the whole day without the
  camera (glance_day.py: the app in front, switches, keys, clicks, what pulls away from work). Twice an hour, at
  minutes picked at random and at least 15 minutes apart, it checks that there is one face in front (and, only if a face
  was registered, that it is that one) and then records 5 minutes of camera and screen as numbers only (glance_track.py: where the eyes are on the screen,
  looking away, blinks, the app). Once an hour, three small screen and three small camera pictures go to Claude for one
  remark, then they are deleted; after it, a small window asks "How focused were you? 1-5". From the 15th day on,
  every other week, a silent nudge after 3 minutes away from work. Every day at 20:15 a summary goes into the owner's
  own Gmail inbox (messages.import: nothing is sent to anyone), and on Mondays last week's too.
- "photo" (the first version): every 15 minutes or so, one photo from the Mac's camera and one picture of the screen,
  and one short remark about what they show (what I am doing, drifting from today's tasks, how I am sitting).

server.py runs watch() every 60 seconds, on 4747 only. Off until it is turned on in the Desk (Today > Glance).

- When: 6:00-22:00 by this Mac's own clock (after that, desk/bedtime.py speaks instead), only while the Mac is in use
  (a key or the mouse in the last 10 minutes, or a video playing; screen not locked), not while paused.
- Taking the pictures: ~/Applications/TatsukiGlance.app (desk/app/glance.swift), started with `open` so Camera and
  Screen Recording belong to that app alone. It takes nothing while one of the "never capture" apps is in front, while
  a private browser window is on screen, or while another app uses a camera or a microphone (a call or a recording),
  and leaves the never-capture apps' windows out of the picture. Built once, on Set up.
- Reading them: one request to the Claude API with the two small pictures, the titles of today's tasks and the last
  few remarks. The key is the keychain item the photo import uses (lifelog.py). Nothing else leaves this Mac.
- The remark is the model's text about a screen that anyone's web page or message can put words on, so it is treated
  as untrusted: cleaned to one plain line (clean_text) and handed to the notification as a value, never as code.
- The remark goes out as a silent Mac notification and into log.json (kept 90 days). During a FocusBlock session only
  a drift remark is shown; the rest is only logged.
- The pictures stay in desk/data/glance/shots/ for 24 hours, then they are deleted (also on the first run after the
  server was down). A request that failed keeps no picture. All of desk/data/glance/ is outside the GitHub copy and
  the private backup, and only this Mac's user can open it.
- A monthly limit in dollars stops it for the rest of the month, "Take one now" included. The month's spend is counted
  in state.json apart from the log, so deleting a remark does not lower it.

  python3 desk/glance.py plan     whether it would take one now, and why not (takes nothing)
  python3 desk/glance.py sweep    delete pictures older than 24 hours now
"""
import base64
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta

import random

import bedtime
import glance_day
import glance_track
sys.path.append(os.path.dirname(os.path.abspath(__file__))) if os.path.dirname(os.path.abspath(__file__)) not in sys.path else None
import claude_max  # noqa: E402  Claude calls go through Claude Code (Max), not the paid API (2026-12-18)
claude_max.install()

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DESK_DATA") or os.environ.get("DESK_DATA_DIR") or os.path.join(ROOT, "data")
DIR = os.environ.get("GLANCE_DIR") or os.path.join(DATA, "glance")
APP = os.environ.get("GLANCE_APP") or os.path.expanduser("~/Applications/TatsukiGlance.app")
SRC = os.path.join(ROOT, "app", "glance.swift")
PLIST = os.path.join(ROOT, "app", "glance-info.plist")
API = "https://api.anthropic.com/v1/messages"
API_VERSION = "2026-10-21"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0)}  # USD per million tokens, read 2026-11-05
MODELS = tuple(PRICES)
APP_VERSION = 3  # `version` in desk/app/glance.swift: an app that answers with less is missing rules and is not used
MIN = 60
DAY = 86400
KEEP_SHOTS = DAY
KEEP_LOG = 90 * DAY
IN_USE = 10 * MIN  # a key or the mouse this recently; a playing video stretches it (bedtime.in_use)
SLACK = 45  # the watch wakes about once a minute: due this many seconds early rather than a minute late
EVERY = (10, 15, 20)
RECENT = 3  # earlier remarks the model sees, so it does not say the same thing again
TEXT_MAX = 160
SHOT = re.compile(r"^\d{9,11}-(face|screen)\.jpg$")
BUNDLE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,119}$")
# LINE, password managers, Keychain Access, System Settings. A prefix covers an app's versions and helpers.
SKIP = ["jp.naver.line.mac", "com.1password", "com.agilebits.onepassword", "com.apple.Passwords", "com.apple.keychainaccess",
        "com.bitwarden.desktop", "com.apple.systempreferences"]
DEFAULTS = {"on": False, "camera": True, "mic": True, "every": 15, "from": 6 * 60, "to": 22 * 60, "skip": SKIP, "model": "claude-haiku-5-5",
            "monthlyLimitUsd": 3.0, "lang": "ja", "notify": "all", "pauseUntil": 0,
            # video
            "mode": "video", "vfrom": 4 * 60, "vto": 20 * 60, "weekends": True, "rate": True, "mail": True, "mailAt": 20 * 60 + 15, "nudge": True}
MODES = ("video", "photo", "off")
SESSION_SECS = 300
CALIB_SECS = 45
SLOT_WINDOW = 10 * MIN  # a session may start up to this long after its minute
VIDEO_IN_USE = 5 * MIN
WHY = {"locked": "Screen locked", "app": "A never-capture app was in front", "private": "A private browser window was open",
       "call": "A camera or microphone was in use"}
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["kind", "text", "activity"],
          "properties": {"kind": {"type": "string", "enum": ["doing", "drift", "body"]}, "text": {"type": "string"}, "activity": {"type": "string"}}}
LANG = {"ja": ("Write the remark in natural, friendly Japanese (です・ます).", "80 characters at most"),
        "en": ("Write the remark in plain American English.", "25 words at most")}
GUIDE = """You are Glance, a small part of one person's private dashboard on their own Mac. They asked for it themselves: every 15 minutes or so the Mac takes one photo with its own camera and one picture of the screen, and you tell them in one short remark what you see. While they work they lose track of what they are doing and how they are sitting, and a remark from outside helps them notice. They read it as a Mac notification, so it has to fit in one or two short lines.

What to look for, most important first:
1. Drift. You get the titles of the tasks they planned for today. If the screen clearly shows something that has nothing to do with any of them and looks like a distraction (videos, social media, shopping, news), say so as a plain fact and name the task they could return to. When you are not sure, it is not drift: looking something up, a short reply to a message, or a break after long work is normal. With no tasks given, do not call anything drift.
2. Their body, from the camera photo: a face very close to the screen, a slumped or twisted posture, the head resting on a hand, visible tiredness such as yawning or rubbing the eyes, or nobody in the seat. Mention it only when the photo shows it clearly. If the photo is dark, blurred or missing, or the face is out of frame, leave the body out and do not guess. Describe what is visible, not how they feel and not their health.
3. What they are doing right now, from the screenshot, in plain words at the level of "writing an email" or "arranging ad images".

Choose what is worth saying this time. Usually that is what they are doing, plus drift or the body when there is something to notice. If nothing has changed since your last remark, say so briefly instead of repeating it.

How to say it:
- {language}
- One or two short sentences, {limit}. No greeting, no emoji, no exclamation mark.
- Calm and on their side. Never blame or judge, and never say what they should have done.
- Keep what is on the screen private, because the remark is stored and shown as a notification: no names of other people, no words from messages or documents, no email addresses, no amounts of money, account numbers or passwords. Say "replying to a chat", not to whom or about what. If other people are in the photo, say nothing about them.

Answer with:
- kind: "drift" when you point out drift, "body" when the remark is mainly about their body, otherwise "doing".
- text: the remark.
- activity: two or three English words for what is on the screen ("Email", "Ad design", "YouTube"), used for a daily summary. The same privacy rule applies."""
LOCK = threading.Lock()  # the files
RUN = threading.Lock()  # one picture at a time


class Failed(Exception):
    """This Glance gives no remark. The text is shown on the Glance screen. `usage` is set when Anthropic answered
    and the request was billed anyway."""

    def __init__(self, why, usage=None):
        super().__init__(why)
        self.usage = usage


def clean_text(text, limit):
    """The model's words, made safe to show and to store: one line, no control characters, never starting with "-"
    (a value that starts with "-" could be read as an option by a command it is handed to)."""
    text = "".join(c if c.isprintable() else " " for c in str(text or ""))
    return " ".join(text.split()).lstrip("-–— ")[:limit]


# ---------- files ----------

def path(*parts):
    return os.path.join(DIR, *parts)


def private_dir(p):
    """A folder only this Mac's user can open: the remarks and the pictures say what was on the screen."""
    os.makedirs(p, mode=0o700, exist_ok=True)
    try:
        os.chmod(p, 0o700)
    except OSError:
        pass


def read_json(name, default):
    try:
        with open(path(name), encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, type(default)) else default
    except (OSError, ValueError):
        return default


def write_json(name, value):
    private_dir(DIR)
    fd, tmp = tempfile.mkstemp(dir=DIR, prefix=".", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path(name))


def clean_settings(raw, base=None):
    """Only known keys, only sane values. Anything else keeps what was there."""
    out = json.loads(json.dumps(base or DEFAULTS))
    raw = raw if isinstance(raw, dict) else {}
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    for k in ("on", "camera", "mic", "weekends", "rate", "mail", "nudge"):
        if isinstance(raw.get(k), bool):
            out[k] = raw[k]
    if raw.get("mode") in MODES:
        out["mode"] = raw["mode"]
    for k in ("vfrom", "vto", "mailAt"):
        if isinstance(raw.get(k), int) and not isinstance(raw.get(k), bool) and 0 <= raw[k] <= 24 * 60:
            out[k] = raw[k]
    if num(raw.get("every")) and raw["every"] in EVERY:
        out["every"] = int(raw["every"])
    for k in ("from", "to"):
        if isinstance(raw.get(k), int) and not isinstance(raw.get(k), bool) and 0 <= raw[k] <= 24 * 60:
            out[k] = raw[k]
    if isinstance(raw.get("skip"), list):
        out["skip"] = sorted({b for b in raw["skip"] if isinstance(b, str) and BUNDLE.match(b)})[:80]
    out["skip"] = sorted(set(out["skip"]) | set(SKIP))  # the built-in ones cannot be taken off: the app refuses them anyway
    if raw.get("model") in MODELS:
        out["model"] = raw["model"]
    if num(raw.get("monthlyLimitUsd")) and 0 <= raw["monthlyLimitUsd"] <= 100:
        out["monthlyLimitUsd"] = round(float(raw["monthlyLimitUsd"]), 2)
    if raw.get("lang") in LANG:
        out["lang"] = raw["lang"]
    if raw.get("notify") in ("all", "some"):
        out["notify"] = raw["notify"]
    if num(raw.get("pauseUntil")):
        out["pauseUntil"] = int(raw["pauseUntil"])
    return out


def settings():
    return clean_settings(read_json("settings.json", {}))


def read_log(now):
    return [e for e in read_json("log.json", []) if isinstance(e, dict) and now - e.get("at", 0) < KEEP_LOG]


def add_log(entry, now):
    """Appends, or moves the last entry forward when the same thing went wrong again (no wall of the same line)."""
    with LOCK:
        log = read_log(now)
        last = log[-1] if log else {}
        if entry["status"] != "ok" and (last.get("status"), last.get("why")) == (entry["status"], entry.get("why")):
            log[-1] = {**entry, "times": last.get("times", 1) + 1}
        else:
            log.append(entry)
        write_json("log.json", log)
    return entry


def shot_path(name):
    """The file for a name the page asked for, or None. Only this folder, only names this program gives."""
    if not isinstance(name, str) or not SHOT.match(name):
        return None
    p = path("shots", name)
    return p if os.path.isfile(p) else None


def sweep(now=None):
    """Deletes pictures older than 24 hours, and work folders a stopped run left behind. Returns how many it deleted."""
    now = now or time.time()
    gone = 0
    try:
        names = os.listdir(path("shots"))
    except OSError:
        names = []
    for n in names:
        m = SHOT.match(n)
        p = path("shots", n)
        try:
            taken = int(n.split("-", 1)[0]) if m else os.path.getmtime(p)
            if now - taken >= KEEP_SHOTS:
                os.remove(p)
                gone += 1
        except (OSError, ValueError):
            pass
    try:
        for n in os.listdir(DIR):
            p = path(n)
            if n.startswith(".shot-") and now - os.path.getmtime(p) > 10 * MIN:
                shutil.rmtree(p, ignore_errors=True)
    except OSError:
        pass
    return gone


def month_usage(now):
    """What this month has cost so far: {"usd", "count"}. Kept in state.json apart from the log, so deleting a remark
    does not lower it, and a billed answer that gave no remark still counts."""
    m = (read_json("state.json", {}).get("spend") or {}).get(datetime.fromtimestamp(now).strftime("%Y-%m")) or {}
    num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else 0
    return {"usd": round(num(m.get("usd")), 6), "count": int(num(m.get("count")))}


def add_spend(now, usd):
    month = datetime.fromtimestamp(now).strftime("%Y-%m")
    with LOCK:
        st = read_json("state.json", {})
        spend = st.get("spend") if isinstance(st.get("spend"), dict) else {}
        cur = spend.get(month) if isinstance(spend.get(month), dict) else {}
        spend[month] = {"usd": round((cur.get("usd") or 0) + usd, 6), "count": (cur.get("count") or 0) + 1}
        st["spend"] = {k: spend[k] for k in sorted(spend)[-12:]}
        write_json("state.json", st)


# ---------- the app that takes the pictures ----------

def binary():
    return os.path.join(APP, "Contents", "MacOS", "TatsukiGlance")


def app_version():
    """The `version` the built app answers with, 0 when it gives none. Asked once per build (the answer is kept with the
    binary's modification time), so an app built from an older glance.swift is never asked to take a picture."""
    try:
        mtime = int(os.path.getmtime(binary()))
    except OSError:
        return 0
    known = read_json("state.json", {}).get("app") or {}
    if known.get("mtime") == mtime and isinstance(known.get("v"), int):
        return known["v"]
    res, work = run_app("status", timeout=30)
    shutil.rmtree(work, ignore_errors=True)
    if res.get("error"):
        return 0  # no answer this time: ask again next time, use nothing now
    v = res.get("v") if isinstance(res.get("v"), int) and not isinstance(res.get("v"), bool) else 0
    remember_permissions(res)
    with LOCK:
        st = read_json("state.json", {})
        st["app"] = {"mtime": mtime, "v": v}
        write_json("state.json", st)
    return v


def stale():
    """True when an app is there but is older than this file needs. Looks only at what is already known."""
    try:
        mtime = int(os.path.getmtime(binary()))
    except OSError:
        return False
    known = read_json("state.json", {}).get("app") or {}
    return known.get("mtime") == mtime and isinstance(known.get("v"), int) and known["v"] < APP_VERSION


def build(replace=False):
    """Builds TatsukiGlance.app. Returns "" or what went wrong. An app that is there is left alone (a rebuild loses its
    permissions) unless `replace`: an out-of-date app is replaced, and macOS asks for the permissions again."""
    if os.path.exists(binary()) and not replace:
        return ""
    swiftc = shutil.which("swiftc") or "/usr/bin/swiftc"
    work = tempfile.mkdtemp(prefix="glanceapp.")
    try:
        app = os.path.join(work, "TatsukiGlance.app")
        os.makedirs(os.path.join(app, "Contents", "MacOS"))
        r = subprocess.run([swiftc, "-O", "-parse-as-library", "-framework", "AppKit", "-framework", "AVFoundation", "-framework", "ScreenCaptureKit",
                            "-framework", "CoreMedia", "-framework", "CoreAudio", "-framework", "Vision", "-framework", "CoreImage", SRC, "-o", os.path.join(app, "Contents", "MacOS", "TatsukiGlance")],
                           capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            return "Could not build the capture app. Run xcode-select --install in Terminal, then try again."
        shutil.copy(PLIST, os.path.join(app, "Contents", "Info.plist"))
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", app], capture_output=True, timeout=120)
        os.makedirs(os.path.dirname(APP), exist_ok=True)
        if os.path.isdir(APP) and os.path.basename(APP) == "TatsukiGlance.app":  # only ever this one bundle
            shutil.rmtree(APP)
        shutil.move(app, APP)
    except (OSError, subprocess.SubprocessError) as e:
        return f"Could not build the capture app ({type(e).__name__})."
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return ""


def run_app(cmd, extra=(), timeout=45):
    """Starts the app through `open` and waits for it. Returns (its result.json, the folder it wrote into).
    The caller removes the folder."""
    private_dir(DIR)
    work = tempfile.mkdtemp(dir=DIR, prefix=".shot-")
    try:
        subprocess.run(["/usr/bin/open", "-W", "-g", "-n", "-a", APP, "--args", cmd, work, *extra], capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"error": "timeout"}, work
    except OSError:
        return {"error": "could not start"}, work
    try:
        with open(os.path.join(work, "result.json"), encoding="utf-8") as f:
            res = json.load(f)
    except (OSError, ValueError):
        res = None
    return (res if isinstance(res, dict) else {"error": "no answer"}), work


def remember_permissions(res, now=None):
    """Keeps what the app last said about Camera and Screen Recording, for the Glance screen. `status` and `setup` answer
    with the two values; `shoot` puts them under "permissions" (not when it skipped before looking)."""
    perm = res.get("permissions") if isinstance(res.get("permissions"), dict) else res
    if not isinstance(perm.get("screen"), bool) or perm.get("camera") not in ("allowed", "denied", "ask"):
        return
    with LOCK:
        st = read_json("state.json", {})
        st["permissions"] = {"camera": perm["camera"], "screen": perm["screen"], "at": int(now or time.time())}
        write_json("state.json", st)


def check(cmd="status"):
    """`status` only looks; `setup` builds the app if needed and lets macOS ask for Camera and Screen Recording."""
    if cmd == "setup":
        app_version()  # learn what is there; an app that merely did not answer is not replaced
        problem = build(replace=stale())
        if problem:
            return 503, {"error": problem}
    if not os.path.exists(binary()):
        return 200, view()
    if app_version() < APP_VERSION:
        return 200, view()  # out of date: nothing is asked of it; the page offers Set up again
    res, work = run_app(cmd, timeout=130 if cmd == "setup" else 30)
    shutil.rmtree(work, ignore_errors=True)
    remember_permissions(res)
    return 200, view()


def shoot(s):
    """Asks the app for the pictures. An out-of-date app is not asked; and should one answer anyway, its pictures are
    deleted here, unread and unsent."""
    if app_version() < APP_VERSION:
        return {"error": "old app"}, None
    extra = ["--skip", ",".join(s["skip"])] if s["skip"] else []
    res, work = run_app("shoot", extra + ([] if s["camera"] else ["--no-face"]) + ([] if s["mic"] else ["--allow-mic"]))
    v = res.get("v")
    if not isinstance(v, int) or isinstance(v, bool) or v < APP_VERSION:
        shutil.rmtree(work, ignore_errors=True)
        return {"error": "old app"}, None
    return res, work


# ---------- reading the pictures ----------

def api_key():
    import lifelog  # the same keychain item as the photo import; tests never touch the keychain
    return lifelog.api_key()


def today_tasks():
    """Titles only: what is in progress, then the order the Desk would start today's tasks in."""
    try:
        import kickoff
        tasks = kickoff.candidates()["tasks"]
    except Exception:  # the list is a help, not a need
        return []
    doing = [t for t in tasks if t.get("status") == "doing"]
    rest = [t for t in tasks if t.get("status") != "doing"]
    out = []
    for t in doing + rest:
        title = " ".join(str(t.get("title") or "").split())[:80]
        if title and title not in out:
            out.append(title)
    return out[:8]


def context_text(now, shot, tasks, recent, has_face):
    dt = datetime.fromtimestamp(now)
    lines = [f"Local time: {dt.strftime('%A %-I:%M %p')}."]
    front = (shot.get("front") or {}).get("name")
    if front:
        lines.append(f"App in front: {front}.")
    if shot.get("hidden"):
        lines.append("Left out of the screenshot on purpose (private apps): " + ", ".join(str(n) for n in shot["hidden"][:6]) + ".")
    if not has_face:
        lines.append("There is no camera photo this time, so say nothing about their body.")
    lines.append("Today's tasks:\n" + "\n".join(f"- {t}" for t in tasks) if tasks else "No tasks are planned for today.")
    if recent:
        lines.append("Your last remarks, oldest first:\n" + "\n".join(
            f"- {datetime.fromtimestamp(e['at']).strftime('%-I:%M %p')} [{e.get('kind')}] {e.get('text')}" for e in recent))
    return "\n\n".join(lines)


def image_block(p):
    with open(p, "rb") as f:
        return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(f.read()).decode()}}


def ask_claude(face, screen, text, s, key):
    """One request. Returns ({kind, text, activity}, usage). Raises Failed."""
    language, limit = LANG[s["lang"]]
    content = []
    if face:
        content += [{"type": "text", "text": "Photo from the Mac's camera:"}, image_block(face)]
    content += [{"type": "text", "text": "Picture of the screen:"}, image_block(screen), {"type": "text", "text": text}]
    model = s["model"]
    body = {"model": model, "max_tokens": 2000, "system": GUIDE.format(language=language, limit=limit),
            "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            "messages": [{"role": "user", "content": content}]}
    headers = {"x-api-key": key, "anthropic-version": API_VERSION, "content-type": "application/json", "user-agent": "tatsuki-desk"}
    if model.startswith(("claude-opus", "claude-sonnet")):  # Haiku has no server-side fallback
        body["fallbacks"] = "default"
        headers["anthropic-beta"] = FALLBACK_BETA
    req = urllib.request.Request(API, data=json.dumps(body).encode(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise Failed("Anthropic did not accept the API key") from None
        if e.code in (429, 500, 502, 503, 504, 529):
            raise Failed(f"Anthropic was busy ({e.code})") from None
        raise Failed(f"Anthropic returned an error ({e.code})") from None
    except (http.client.HTTPException, OSError, ValueError):
        raise Failed("Could not reach Anthropic") from None
    u = res.get("usage") if isinstance(res.get("usage"), dict) else {}
    usage = {"model": res.get("model") or model, "input": u.get("input_tokens", 0), "output": u.get("output_tokens", 0)}
    if res.get("stop_reason") == "refusal":
        raise Failed("Reading these pictures was declined", usage)
    out = next((b.get("text") for b in res.get("content", []) if b.get("type") == "text"), None)
    try:
        rec = json.loads(out)
        kind, remark = rec["kind"], clean_text(rec["text"], TEXT_MAX)
    except (TypeError, ValueError, KeyError):
        raise Failed("Could not make sense of the answer", usage) from None
    if kind not in ("doing", "drift", "body") or not remark:
        raise Failed("Could not make sense of the answer", usage)
    return {"kind": kind, "text": remark, "activity": clean_text(rec.get("activity"), 40)}, usage


def cost(usage):
    """Dollars for one answer. A model this file has no price for is counted at the highest price, never the lowest."""
    name = str(usage.get("model") or "")
    price = PRICES.get(name) or next((v for k, v in PRICES.items() if name.startswith(k)), max(PRICES.values()))
    tokens = lambda k: usage.get(k) if isinstance(usage.get(k), (int, float)) and not isinstance(usage.get(k), bool) and usage.get(k) > 0 else 0
    return round((tokens("input") * price[0] + tokens("output") * price[1]) / 1e6, 6)


# ---------- deciding ----------

def in_hours(minute, s):
    a, b = s["from"], s["to"]
    return a <= minute < b if a <= b else (minute >= a or minute < b)


def why_not(now, s, st, using, spent):
    """"" when a picture is due now, otherwise the reason. Pure."""
    dt = datetime.fromtimestamp(now)
    if s["mode"] != "photo" or not s["on"]:
        return "off"
    if now < s["pauseUntil"]:
        return "paused"
    if not in_hours(dt.hour * 60 + dt.minute, s):
        return "outside hours"
    if now - st.get("last", 0) < s["every"] * MIN - SLACK:
        return "not yet"
    if spent >= s["monthlyLimitUsd"]:
        return "monthly limit"
    if not using:
        return "nobody at the Mac"
    return ""


def show_mac(text):
    return bedtime.show_mac({"title": "Glance", "body": text, "tier": "quiet"}, True)  # "quiet": no sound


def focus_on():
    import notify
    return notify.focus_on()


def take(now=None, manual=False, shoot=shoot, ask=ask_claude, show=show_mac, key=api_key, focus=focus_on, tasks=today_tasks):
    """One Glance, start to finish. Returns the log entry, or None when another one is already running."""
    now = int(now or time.time())
    if not RUN.acquire(blocking=False):
        return None
    work = None
    try:
        s = settings()
        with LOCK:
            st = read_json("state.json", {})
            st["last"] = now  # before the pictures: a run that dies must not start again a minute later
            write_json("state.json", st)
        failed = lambda why: add_log({"at": now, "status": "failed", "why": why}, now)
        if month_usage(now)["usd"] >= s["monthlyLimitUsd"]:  # "Take one now" is held to the limit too
            return failed("This month's limit is reached")
        k = key()
        if not k:
            return failed("No Anthropic API key in the keychain")  # no picture is taken that nobody could read
        shot, work = shoot(s)
        remember_permissions(shot, now)
        if shot.get("skipped"):
            why = WHY.get(shot["skipped"], "Not taken")
            by = [clean_text(n, 40) for n in shot.get("by") or [] if isinstance(n, str)][:3]
            if shot["skipped"] == "call" and by:
                why += ": " + ", ".join(by)  # which program, so a wrong guess can be seen and the rule switched off
            return add_log({"at": now, "status": "skipped", "why": why, "front": clean_text((shot.get("front") or {}).get("name"), 60)}, now)
        screen = os.path.join(work, "screen.jpg") if work and shot.get("ok") else ""
        if not screen or not os.path.isfile(screen):
            err = clean_text(shot.get("error") or "no picture", 40)
            return failed({"screen permission": "Screen Recording is not allowed for TatsukiGlance", "timeout": "The capture app did not answer",
                           "could not start": "The capture app is missing. Press Set up",
                           "old app": "The capture app is out of date. Press Set up again"}.get(err, f"Could not take the picture ({err})"))
        face = os.path.join(work, "face.jpg") if shot.get("face") and os.path.isfile(os.path.join(work, "face.jpg")) else None
        recent = [e for e in read_log(now) if e.get("status") == "ok" and now - e.get("at", 0) < 2 * 3600][-RECENT:]
        try:
            remark, usage = ask(face, screen, context_text(now, shot, tasks(), recent, bool(face)), s, k)
        except Failed as e:
            if e.usage:
                add_spend(now, cost(e.usage))  # answered and billed, though it gave no remark
            return failed(str(e))  # the pictures go with the work folder, below
        usd = cost(usage)
        add_spend(now, usd)
        private_dir(path("shots"))
        entry = {"at": now, "status": "ok", **remark, "front": clean_text((shot.get("front") or {}).get("name"), 60), "screen": f"{now}-screen.jpg",
                 "model": clean_text(usage["model"], 60), "in": usage["input"], "out": usage["output"], "usd": usd}
        os.replace(screen, path("shots", entry["screen"]))
        if face:
            entry["face"] = f"{now}-face.jpg"
            os.replace(face, path("shots", entry["face"]))
        elif shot.get("faceWhy"):
            entry["faceWhy"] = shot["faceWhy"]
        quiet = (s["notify"] == "some" and remark["kind"] == "doing") or (not manual and remark["kind"] != "drift" and focus())
        entry["shown"] = not quiet
        add_log(entry, now)
        if not quiet:
            show(remark["text"])
        return entry
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
        RUN.release()


def tick(now=None, using=None, **fakes):
    now = now or time.time()
    try:
        time.tzset()  # the Mac may have moved to another time zone since the server started
    except AttributeError:
        pass
    sweep(now)
    s, st = settings(), read_json("state.json", {})
    if s["mode"] == "video" or os.path.isdir(path(".act-live")):
        video_tick(now, s, using=using)
    if why_not(now, s, st, True, 0):
        return None  # off, paused, night or not due: do not even ask macOS about the keyboard
    if using is None:
        using = bedtime.in_use(bedtime.idle_seconds(), bedtime.screen_locked(), bedtime.display_kept_awake(), IN_USE)
    if why_not(now, s, st, using, month_usage(now)["usd"]):
        return None
    return take(now, **fakes)


def watch():
    while True:
        try:
            tick()
        except Exception as e:  # one bad file must not end the watch
            print("glance:", type(e).__name__, e, file=sys.stderr, flush=True)
        time.sleep(60)


# ---------- for the page ----------

def running_apps():
    try:
        import pc_monitor
        apps = pc_monitor.registered_apps()
    except Exception:
        return []
    seen = {}
    for a in apps:
        if a.get("type") == "Foreground" and a.get("bundle") and BUNDLE.match(a["bundle"]):
            name = (a.get("name") or "").replace(chr(0x200E), "").strip()  # some app names start with an invisible left-to-right mark
            seen.setdefault(a["bundle"], name or a["bundle"])
    return [{"bundle": b, "name": n} for b, n in sorted(seen.items(), key=lambda x: x[1].lower())]


def view(now=None):
    now = now or time.time()
    s, st = settings(), read_json("state.json", {})
    every = read_log(now)
    spent = month_usage(now)
    log = sorted(every, key=lambda e: -e.get("at", 0))[:300]
    for e in log:  # a picture is offered only while its file is still there
        for k in ("face", "screen"):
            if e.get(k) and not shot_path(e[k]):
                e.pop(k)
    problem = ""
    if s["on"] and spent["usd"] >= s["monthlyLimitUsd"]:
        problem = f"This month's limit (${s['monthlyLimitUsd']:.2f}) is reached. Glance rests until next month, or raise the limit below."
    return {"settings": s, "bedtime": bedtime.view(now), "log": log, "now": int(now), "paused": now < s["pauseUntil"],
            "next": int(max(now, st.get("last", 0) + s["every"] * MIN)) if s["on"] and now >= s["pauseUntil"] else 0,
            "built": os.path.exists(binary()), "stale": stale(), "permissions": st.get("permissions") or {}, "month": spent, "problem": problem,
            "apps": running_apps(), "locked": SKIP, "models": [{"id": m, "in": PRICES[m][0], "out": PRICES[m][1]} for m in MODELS],
            "every": list(EVERY), "clock": datetime.fromtimestamp(now).strftime("%-I:%M %p"), "video": video_view(now, s, st)}


def put_settings(rec):
    with LOCK:
        s = clean_settings(rec, settings())
        write_json("settings.json", s)
    return 200, view()


def pause(rec, now=None):
    """{"minutes": 60}, {"tomorrow": true} until the hours begin again tomorrow, or {"minutes": 0} to resume."""
    now = now or time.time()
    rec = rec if isinstance(rec, dict) else {}
    if rec.get("tomorrow") is True:
        s = settings()
        start = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1, minutes=s["from"])
        until = int(start.timestamp())
    elif isinstance(rec.get("minutes"), int) and not isinstance(rec.get("minutes"), bool) and 0 <= rec["minutes"] <= 24 * 60:
        until = int(now + rec["minutes"] * 60) if rec["minutes"] else 0
    else:
        return 400, {"error": "minutes or tomorrow"}
    return put_settings({"pauseUntil": until})


def take_now():
    """The "Take one now" button. Works while Glance is off too, so it can be tried before it is turned on."""
    if not os.path.exists(binary()):
        return 409, {"error": "Press Set up first"}
    entry = take(manual=True)
    if entry is None:
        return 409, {"error": "One is being taken right now"}
    return 200, {**view(), "took": entry}


def forget(rec, now=None):
    """{"at": 1700000000} deletes that entry and its pictures; {"pictures": true} deletes every picture now."""
    now = now or time.time()
    rec = rec if isinstance(rec, dict) else {}
    if rec.get("face") is True:
        try:
            os.remove(path("face.json"))
        except OSError:
            pass
        return 200, view()
    if rec.get("pictures") is True:
        shutil.rmtree(path("shots"), ignore_errors=True)
        return 200, view()
    at = rec.get("at")
    if not isinstance(at, int) or isinstance(at, bool):
        return 400, {"error": "at or pictures"}
    with LOCK:
        log = read_log(now)
        for e in log:
            if e.get("at") == at:
                for k in ("face", "screen"):
                    p = shot_path(e.get(k))
                    if p:
                        os.remove(p)
        write_json("log.json", [e for e in log if e.get("at") != at])
    return 200, view()


# ---------- video ----------
# The state of video mode lives in state.json under "video": {start, slots, done, tries, hours, mailed, classified,
# nudged, calibAsked, actTry}. Sessions are in sessions/<date>.json (a list), pictures waiting for the hour's remark in
# .pending/<hour>/ (deleted once sent, or after two hours).

VGUIDE = """You are Glance, a small part of one person's private dashboard on their own Mac. They asked for it themselves to learn their own focus habits over one or two months. This hour the Mac recorded two short sessions with its camera and screen, turned them into numbers on the Mac, and kept three small screen pictures and three small camera pictures for you. Look at them with the numbers and tell them in one short remark what they were doing and how their attention went.

What to look at:
1. What they were doing, from the screen pictures, in plain words at the level of "writing an email" or "reading a PDF".
2. Attention, from the numbers: share of time looking at the screen, times they looked away, app switches. Compare only with the numbers given; never with other people, and never guess a diagnosis or a health matter.
3. If the screen shows something unrelated to the tasks they planned for today and it looks like a distraction, say so as a plain fact. When unsure, it is not.

How to say it:
- {language}
- One or two short sentences, {limit}. No greeting, no emoji, no exclamation mark.
- Calm and on their side. Never blame or judge.
- Keep what is on the screen private: no names of other people, no words from messages or documents, no email addresses, no amounts of money. If other people are in a photo, say nothing about them.

Answer with text (the remark) and activity (two or three English words for what was on the screen)."""
VSCHEMA = {"type": "object", "additionalProperties": False, "required": ["text", "activity"],
           "properties": {"text": {"type": "string"}, "activity": {"type": "string"}}}
CGUIDE = """Sort the apps and websites one person uses on their Mac into three groups, from the name alone. They are a student who is also starting a small company, so work includes study, writing, coding, email, calendars, documents, design, research, AI assistants and their own dashboard ("Tatsuki's Desk").
- "work": used for work or study almost always.
- "not": used for leisure almost always (video, games, social media feeds, shopping, entertainment news).
- "either": both, or impossible to tell from the name (a web browser, messages, Finder, YouTube can be either).
Answer with items: one per key given, with its class."""
CSCHEMA = {"type": "object", "additionalProperties": False, "required": ["items"],
           "properties": {"items": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["key", "c"],
                                                                "properties": {"key": {"type": "string"}, "c": {"type": "string", "enum": ["work", "not", "either"]}}}}}}
VRUN = threading.Lock()  # one camera session at a time (the photo mode's RUN is separate: modes never run together)
STOPS = {"locked": "Screen locked", "app": "A never-capture app came to the front", "call": "A call or recording began", "no camera": "The lid was closed",
         "away": "Nobody in front for 2 minutes", "private": "A private window opened", "stopped": "Stopped"}
VSKIPS = {"not me": "Someone else was in front", "others": "More than one person was in front", "no face": "No face in front",
          "no camera": "The lid is closed", **WHY}
store = glance_day.Store(DIR)


def vstate():
    st = read_json("state.json", {})
    v = st.get("video")
    return v if isinstance(v, dict) else {}


def put_vstate(change):
    with LOCK:
        st = read_json("state.json", {})
        v = st.get("video") if isinstance(st.get("video"), dict) else {}
        change(v)
        st["video"] = v
        write_json("state.json", st)
        return v


def vday(now):
    return datetime.fromtimestamp(now).strftime("%Y-%m-%d")


def video_hours(now, s):
    dt = datetime.fromtimestamp(now)
    if not s["weekends"] and dt.weekday() >= 5:
        return False
    return in_hours(dt.hour * 60 + dt.minute, {"from": s["vfrom"], "to": s["vto"]})


def hours_end(now, s):
    dt = datetime.fromtimestamp(now)
    end = dt.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(minutes=s["vto"])
    return int(end.timestamp()) if end.timestamp() > now else int(now + 3600)


def face_ready():
    rec = read_json("face.json", {})
    return bool(rec.get("prints"))


def match_limit():
    """How far a face may be from the registered one and still count as the same person: well above how far the five
    registered pictures are from each other."""
    spread = read_json("face.json", {}).get("spread") or 0
    return round(min(0.9, max(0.45, spread * 2.2)), 3)


# ---------- the day-long counting ----------

def act_dir():
    return path(".act-live")


def activity_running(now):
    try:
        return now - os.path.getmtime(os.path.join(act_dir(), "alive")) < 30
    except OSError:
        return False


def ensure_activity(now, s, start=None):
    if activity_running(now) or app_version() < APP_VERSION:
        return False
    v = vstate()
    if now - (v.get("actTry") or 0) < 120:
        return False
    put_vstate(lambda x: x.update(actTry=int(now)))
    private_dir(DIR)
    os.makedirs(act_dir(), mode=0o700, exist_ok=True)
    try:
        os.remove(os.path.join(act_dir(), "stop"))
    except OSError:
        pass
    extra = ["--skip", ",".join(s["skip"])] if s["skip"] else []
    cmd = ["/usr/bin/open", "-g", "-n", "-a", APP, "--args", "activity", act_dir(), "--until", str(hours_end(now, s)), *extra]
    try:
        (start or subprocess.run)(cmd, capture_output=True, timeout=20)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def stop_activity():
    if os.path.isdir(act_dir()):
        try:
            with open(os.path.join(act_dir(), "stop"), "w") as f:
                f.write("stop")
        except OSError:
            pass


def wins_times(now):
    """When tasks were finished in the last hour (for "just finished a task")."""
    try:
        with open(os.path.join(DATA, "wins.json"), encoding="utf-8") as f:
            wins = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for w in wins if isinstance(wins, list) else []:
        at = (w.get("at") or 0) / 1000 if isinstance(w, dict) else 0
        if w.get("kind") == "task" and not w.get("deleted") and now - 3600 <= at <= now:
            out.append(at)
    return out


def camera_off_today(now):
    """Looking-away episodes from today's camera sessions, as (start, end) — used for "looked away"."""
    out = []
    for sess in sessions(vday(now)):
        for m in sess.get("minutes") or []:
            if m.get("offN"):
                out.append((m["at"], m["at"] + 60))
    return out


# ---------- sessions ----------

def sessions(d):
    return [x for x in read_json(os.path.join("sessions", f"{d}.json"), []) if isinstance(x, dict)]


def put_session(rec):
    d = vday(rec["start"])
    with LOCK:
        private_dir(path("sessions"))
        rows = [x for x in sessions(d) if x.get("start") != rec["start"]] + [rec]
        write_json(os.path.join("sessions", f"{d}.json"), sorted(rows, key=lambda x: x["start"]))


def slots_for(v, now):
    """The two minutes of this hour a session may start at, picked once at random and kept."""
    dt = datetime.fromtimestamp(now)
    key = dt.strftime("%Y-%m-%dT%H")
    slots = v.setdefault("slots", {})
    if key not in slots:
        rnd = random.SystemRandom()
        prev = slots.get((dt - timedelta(hours=1)).strftime("%Y-%m-%dT%H")) or [0, 0]
        lo = max(0, prev[-1] + 15 - 60)
        a = rnd.randint(lo, max(lo, 22))
        b = rnd.randint(a + 20, 52)
        slots[key] = [a, b]
        v["slots"] = {k: slots[k] for k in sorted(slots)[-48:]}
    return key, v["slots"][key]


def due_slot(now, v):
    """("<hour>:<i>", start time) of a session that should start now, or None."""
    key, mins = slots_for(v, now)
    base = datetime.fromtimestamp(now).replace(minute=0, second=0, microsecond=0).timestamp()
    done = set(v.get("done") or [])
    for i, m in enumerate(mins):
        at = base + m * MIN
        sk = f"{key}:{i}"
        if sk not in done and at - SLACK <= now < at + SLOT_WINDOW:
            return sk, at
    return None


def mark_slot(sk, why=None, retry=False):
    def ch(v):
        if retry:
            v.setdefault("tries", {})[sk] = (v.get("tries") or {}).get(sk, 0) + 1
            v["retryAt"] = {**(v.get("retryAt") or {}), sk: int(time.time() + 5 * MIN)}
        else:
            v["done"] = ((v.get("done") or []) + [sk])[-96:]
    return put_vstate(ch)


def run_track(s, calib=False, run=None):
    """Runs one session in the capture app. Returns (result, work folder)."""
    extra = ["--seconds", str(CALIB_SECS if calib else SESSION_SECS)] + (["--match", str(match_limit())] if face_ready() else [])
    extra += ["--skip", ",".join(s["skip"])] if s["skip"] else []
    extra += ["--calib"] if calib else []
    extra += [] if s["mic"] else ["--allow-mic"]
    return (run or run_app)("track", extra, timeout=(CALIB_SECS if calib else SESSION_SECS) + 90)


def pending_dir(hour):
    return path(".pending", hour)


def keep_pictures(work, res, hour, first):
    """Moves this session's small pictures to the hour's folder: from the first session screens 0 and 2 and face 1,
    from the second screen 1 and faces 0 and 2, so the hour has three of each."""
    want_s, want_f = ([0, 2], [1]) if first else ([1], [0, 2])
    d = pending_dir(hour)
    private_dir(path(".pending"))
    private_dir(d)
    for kind, want in (("screen", want_s), ("face", want_f)):
        names = res.get("screens" if kind == "screen" else "faces") or []
        have = [n for n in names if re.match(rf"^{kind}-[0-2]\.jpg$", str(n))]
        pick = [n for n in have if int(n[-5]) in want] or have[:len(want)]
        for n in pick:
            src = os.path.join(work, n)
            if os.path.isfile(src):
                os.replace(src, os.path.join(d, f"{'a' if first else 'b'}-{n}"))


def session_entry(res, summary, sk):
    return {**summary, "slot": sk, "rating": None, "remark": None, "me": res.get("me")}


def do_session(now, s, sk, run=None, notify=None, remark=None, rate=None):
    """One 5-minute session, start to finish. Returns the session record or a log entry."""
    if not VRUN.acquire(blocking=False):
        return None
    work = None
    try:
        res, work = run_track(s, run=run)
        if res.get("skipped"):
            why = VSKIPS.get(res["skipped"], "Not recorded")
            if res["skipped"] == "call" and res.get("by"):
                why += ": " + ", ".join(clean_text(n, 40) for n in res["by"][:3])
            retry = res["skipped"] in ("not me", "others", "no face") and (vstate().get("tries") or {}).get(sk, 0) < 1
            mark_slot(sk, retry=retry)
            return add_log({"at": int(now), "status": "skipped", "why": why, "video": True}, now)
        if not res.get("ok"):
            mark_slot(sk)
            err = clean_text(res.get("error") or "no answer", 40)
            return add_log({"at": int(now), "status": "failed", "why": {"timeout": "The capture app did not answer", "camera permission": "Camera is not allowed for TatsukiGlance",
                                                                       "screen permission": "Screen Recording is not allowed for TatsukiGlance",
                                                                       "face unreadable": "The registered face could not be read. Forget it in Accuracy"}.get(err, f"Could not record ({err})"), "video": True}, now)
        mark_slot(sk)
        summary = glance_track.learn(DIR, res)
        rec = session_entry(res, summary, sk)
        hour = sk.rsplit(":", 1)[0]
        first = sk.endswith(":0") or not any(x.get("slot", "").startswith(hour) for x in sessions(vday(rec["start"])))
        keep_pictures(work, res, hour, first)
        put_session(rec)
        add_log({"at": int(now), "status": "ok", "kind": "session", "text": f"{round(summary['onShare'] * 100)}% on screen, looked away {summary['offN']} times",
                 "activity": (summary["apps"][0]["name"] if summary["apps"] else ""), "video": True}, now)
        if not first or sk.endswith(":1"):
            (remark or hour_remark)(hour, now, s)
            if s["rate"]:
                bg(rate or ask_rating, rec["start"])
        return rec
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
        VRUN.release()


def calibrate(run=None):
    """The "Calibrate" button: 45 seconds in which the person clicks the nine dots the page shows."""
    s = settings()
    if app_version() < APP_VERSION:
        return 409, {"error": "Press Set up again first"}
    if not VRUN.acquire(blocking=False):
        return 409, {"error": "A session is being recorded right now"}
    work = None
    try:
        res, work = run_track(s, calib=True, run=run)
        if not res.get("ok"):
            return 409, {"error": VSKIPS.get(res.get("skipped"), "") or STOPS.get(res.get("skipped"), "") or f"Could not record ({clean_text(res.get('error') or 'no answer', 40)})"}
        summary = glance_track.learn(DIR, res)
        put_session({**summary, "slot": "calib", "rating": None, "remark": None})
        return 200, {**view(), "calibrated": summary["clickSamples"]}
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
        VRUN.release()


def record_now():
    """The "Record 5 min now" button: one session outside the random times (works outside the hours too)."""
    if app_version() < APP_VERSION:
        return 409, {"error": "Press Set up again first"}
    if VRUN.locked():
        return 409, {"error": "A session is being recorded right now"}
    now = int(time.time())
    bg(do_session, now, settings(), datetime.fromtimestamp(now).strftime("%Y-%m-%dT%H") + ":now")
    return 200, {"started": True, "seconds": SESSION_SECS}


def mail_test():
    """"Send today's mail now" (a test): the evening mail still comes."""
    subj = mail_today(time.time(), settings(), test=True)
    return (200, {"subject": subj}) if subj else (502, {"error": "The mail did not go in. See the log on this screen"})


def calibrate_start():
    threading.Thread(target=calibrate, daemon=True).start()
    return 200, {"started": True, "seconds": CALIB_SECS}


def enroll(run=None):
    """The "Register my face" button: five frames with one face, kept as numbers in face.json."""
    if app_version() < APP_VERSION:
        return 409, {"error": "Press Set up again first"}
    res, work = (run or run_app)("enroll", (), timeout=60)
    try:
        src = os.path.join(work, "face.json")
        if res.get("ok") and os.path.isfile(src):
            os.replace(src, path("face.json"))
            os.chmod(path("face.json"), 0o600)
            return 200, view()
        why = {"others": "More than one person was in front", "no face": "No face was found. Sit in front of the camera with light on your face",
               "no frames": "The camera gave no picture. Is the lid open?", "camera permission": "Camera is not allowed for TatsukiGlance",
               "call": "Another app is using the camera"}.get(res.get("skipped") or res.get("error"), "Could not register the face")
        return 409, {"error": why}
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------- the hour's remark and the 1-5 question ----------

def ask_video(images, text, s, key):
    language, limit = LANG[s["lang"]]
    content = []
    for label, p in images:
        content += [{"type": "text", "text": label}, image_block(p)]
    content.append({"type": "text", "text": text})
    body = {"model": s["model"], "max_tokens": 2000, "system": VGUIDE.format(language=language, limit=limit),
            "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": VSCHEMA}},
            "messages": [{"role": "user", "content": content}]}
    res = post_claude(body, s["model"], key)
    u = res.get("usage") if isinstance(res.get("usage"), dict) else {}
    usage = {"model": res.get("model") or s["model"], "input": u.get("input_tokens", 0), "output": u.get("output_tokens", 0)}
    out = next((b.get("text") for b in res.get("content", []) if b.get("type") == "text"), None)
    try:
        rec = json.loads(out)
        return {"text": clean_text(rec["text"], TEXT_MAX), "activity": clean_text(rec.get("activity"), 40)}, usage
    except (TypeError, ValueError, KeyError):
        raise Failed("Could not make sense of the answer", usage) from None


def post_claude(body, model, key):
    headers = {"x-api-key": key, "anthropic-version": API_VERSION, "content-type": "application/json", "user-agent": "tatsuki-desk"}
    if model.startswith(("claude-opus", "claude-sonnet")):
        body["fallbacks"] = "default"
        headers["anthropic-beta"] = FALLBACK_BETA
    req = urllib.request.Request(API, data=json.dumps(body).encode(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise Failed(f"Anthropic returned an error ({e.code})") from None
    except (http.client.HTTPException, OSError, ValueError):
        raise Failed("Could not reach Anthropic") from None


def hour_text(rows, tasks):
    lines = []
    for r in rows:
        apps = ", ".join(f"{a['name'] or a['key']} {a['secs']}s" for a in r.get("apps", [])[:4])
        lines.append(f"- {datetime.fromtimestamp(r['start']).strftime('%-I:%M %p')}, {r['secs']}s: looking at the screen {round(r['onShare'] * 100)}%, "
                     f"looked away {r['offN']} times, app switches {r['switches']}, keys {r['keys']}, clicks {r['clicks']}. Apps: {apps}")
    t = "Today's tasks:\n" + "\n".join(f"- {x}" for x in tasks) if tasks else "No tasks are planned for today."
    return "This hour's sessions:\n" + "\n".join(lines) + "\n\n" + t


BUSY_HOURS = set()


def hour_remark(hour, now, s, ask=None, key=None, tasks=None):
    """One remark for the hour from its pictures and numbers. The pictures are deleted whatever happens."""
    if hour in BUSY_HOURS:
        return None
    BUSY_HOURS.add(hour)
    try:
        return _hour_remark(hour, now, s, ask, key, tasks)
    finally:
        BUSY_HOURS.discard(hour)


def _hour_remark(hour, now, s, ask=None, key=None, tasks=None):
    d = pending_dir(hour)
    try:
        names = sorted(n for n in os.listdir(d) if n.endswith(".jpg"))
    except OSError:
        names = []
    try:
        rows = [x for x in sessions(hour[:10]) if str(x.get("slot", "")).startswith(hour)]
        if not rows or month_usage(now)["usd"] >= s["monthlyLimitUsd"]:
            return None
        k = (key or api_key)()
        if not k:
            return None
        imgs = [("Screen picture:" if "screen" in n else "Camera photo:", os.path.join(d, n)) for n in names][:6]
        try:
            remark, usage = (ask or ask_video)(imgs, hour_text(rows, (tasks or today_tasks)()), s, k)
        except Failed as e:
            if e.usage:
                add_spend(now, cost(e.usage))
            return None
        add_spend(now, cost(usage))
        last = rows[-1]
        last["remark"] = remark["text"]
        last["activity"] = remark["activity"]
        put_session(last)
        return remark
    finally:
        shutil.rmtree(d, ignore_errors=True)


RATE_SCRIPT = ['on run argv', 'set r to choose from list {"1", "2", "3", "4", "5"} with title "Glance" with prompt (item 1 of argv) OK button name "Save" cancel button name "Skip"',
               'if r is false then return ""', 'return item 1 of r', 'end run']


def ask_rating(start, answer=None):
    """A small macOS window: 1-5. It closes itself after 3 minutes. Pressing Skip, or nothing, keeps no rating."""
    if answer is None:
        cmd = ["/usr/bin/osascript"]
        for line in RATE_SCRIPT:
            cmd += ["-e", line]
        cmd += ["--", "How focused were you just now? 1 = not at all, 5 = fully"]
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=180).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return None
    else:
        out = str(answer)
    if out not in ("1", "2", "3", "4", "5"):
        return None
    return rate_session(start, int(out))


def rate_session(start, n):
    if not isinstance(start, int) or isinstance(start, bool) or n not in (1, 2, 3, 4, 5):
        return None
    for x in sessions(vday(start)):
        if x.get("start") == start:
            x["rating"] = n
            put_session(x)
            return x
    return None


def put_rating(rec):
    x = rate_session(rec.get("start"), rec.get("rating"))
    return (200, view()) if x else (400, {"error": "start and a rating 1-5"})


# ---------- Work / Not work ----------

def classify(now, s, ask=None, key=None, apps=None):
    """Asks Claude for a class for apps and sites seen today for a minute or more and not sorted yet (names only).
    Once an hour, 40 at most."""
    v = vstate()
    if now - (v.get("classified") or 0) < 3600:
        return 0
    put_vstate(lambda x: x.update(classified=int(now)))
    apps = store.apps() if apps is None else apps
    day = store.day(vday(now))
    seen = {}
    for rec in day["mins"].values():
        for k, secs in (rec.get("a") or {}).items():
            seen[k] = seen.get(k, 0) + secs
    names = {sg[2]: sg[3] for sg in day["segs"]}
    new = [k for k, secs in sorted(seen.items(), key=lambda kv: -kv[1]) if secs >= 60 and k not in apps][:40]
    if not new or month_usage(now)["usd"] >= s["monthlyLimitUsd"]:
        return 0
    k = (key or api_key)()
    if not k:
        return 0
    items = "\n".join(f"- key: {x} — {'website' if x.startswith('site:') else 'app'}: {names.get(x) or x.split(':', 1)[1]}" for x in new)
    body = {"model": "claude-haiku-5-5", "max_tokens": 3000, "system": CGUIDE,
            "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": CSCHEMA}},
            "messages": [{"role": "user", "content": items}]}
    try:
        res = (ask or post_claude)(body, "claude-haiku-5-5", k)
    except Failed:
        return 0
    u = res.get("usage") if isinstance(res.get("usage"), dict) else {}
    add_spend(now, cost({"model": "claude-haiku-5-5", "input": u.get("input_tokens", 0), "output": u.get("output_tokens", 0)}))
    try:
        got = json.loads(next(b.get("text") for b in res.get("content", []) if b.get("type") == "text"))["items"]
    except (TypeError, ValueError, KeyError, StopIteration):
        return 0
    n = 0
    with glance_day.LOCK:
        cur = store.apps()
        for it in got:
            if it.get("key") in new and it.get("c") in glance_day.CLASSES and (cur.get(it["key"]) or {}).get("by") != "me":
                cur[it["key"]] = {"c": it["c"], "by": "claude", "name": clean_text(names.get(it["key"]) or it["key"].split(":", 1)[1], 60)}
                n += 1
        store.write("apps.json", cur)
    return n


def put_app(rec):
    key, c = rec.get("key"), rec.get("c")
    if not isinstance(key, str) or not re.match(r"^(app|site):[A-Za-z0-9._-]{2,120}$", key) or c not in glance_day.CLASSES:
        return 400, {"error": "key and c (work, not, either)"}
    with glance_day.LOCK:
        cur = store.apps()
        cur[key] = {"c": c, "by": "me", "name": clean_text(rec.get("name") or (cur.get(key) or {}).get("name") or key.split(":", 1)[1], 60)}
        store.write("apps.json", cur)
    return 200, view()


# ---------- nudges, the mail ----------

def maybe_nudge(now, s, show=None):
    v = vstate()
    if not s["nudge"] or not glance_day.nudge_week(v.get("start"), now):
        return None
    secs, key = glance_day.not_work_run(store, now)
    if secs < glance_day.NUDGE_AFTER:
        return None
    if now - (v.get("nudged") or 0) < secs + 60:
        return None  # one per run
    put_vstate(lambda x: x.update(nudged=int(now)))
    name = (store.apps().get(key) or {}).get("name") or key.split(":", 1)[-1]
    text = f"{int(secs // 60)} minutes on {clean_text(name, 40)}. Back to what you were doing?"
    with glance_day.LOCK:
        d = store.day(vday(now))
        d["nudges"].append({"at": int(now), "key": key, "secs": int(secs)})
        store.put_day(vday(now), d)
    (show or show_mac)(text)
    return text


def day_summary(d):
    return glance_day.summarize(store, d, sessions(d))


def health_lines(now, s):
    """How the day's recording went, so the mail shows whether it works: what ran, what was skipped and why."""
    d = vday(now)
    start = datetime.strptime(d, "%Y-%m-%d").timestamp()
    log = [e for e in read_log(now) if e.get("video") and e.get("at", 0) >= start]
    ok = sum(1 for e in log if e.get("status") == "ok")
    why = {}
    for e in log:
        if e.get("status") in ("skipped", "failed"):
            w = e.get("why") or "?"
            why[w] = why.get(w, 0) + e.get("times", 1)
    day = store.day(d)
    mins = sorted(int(m) for m in day["mins"])
    rows = [x for x in sessions(d) if not x.get("calib")]
    short = [x for x in rows if x.get("secs", 0) < SESSION_SECS - 30]
    out = [f"アプリの記録：{len(mins)}分（{datetime.fromtimestamp(mins[0] * 60).strftime('%H:%M')}〜{datetime.fromtimestamp(mins[-1] * 60).strftime('%H:%M')}）" if mins
           else "アプリの記録：今日はありません（撮影アプリが動いていない可能性）"]
    out.append(f"カメラの記録：{ok}回（うち途中で止まった {len(short)}回）")
    if why:
        out.append("記録しなかった・できなかった回：" + "、".join(f"{w} {n}回" for w, n in sorted(why.items(), key=lambda kv: -kv[1])[:5]))
    out.append(f"Claude の一言：{sum(1 for x in rows if x.get('remark'))}回／集中 1〜5 の答え：{sum(1 for x in rows if isinstance(x.get('rating'), int))}回")
    st = read_json("state.json", {}).get("permissions") or {}
    m = glance_track.status(DIR)
    acc = (m.get("acc") or [{}])[-1].get("cm")
    out.append(f"許可：カメラ {'OK' if st.get('camera') == 'allowed' else 'なし'}・画面収録 {'OK' if st.get('screen') else 'なし'}／撮影アプリ {'OK' if app_known_ok() else '要 Set up again'}")
    out.append(f"9点合わせ：{'済み（' + datetime.fromtimestamp(m['calibAt']).strftime('%m/%d') + '）' if m.get('calibAt') else 'まだ'}"
               + (f"／視線のずれ 約{acc}cm" if acc else "") + f"／今月の費用 ${month_usage(now)['usd']:.3f}")
    return out


def mail_today(now, s, deliver=None, test=False):
    """Once a day after mailAt: today's summary (and last week's on Mondays) into the owner's own inbox.
    test=True: now, marked as a test, and the evening mail still comes."""
    v = vstate()
    d = vday(now)
    if v.get("mailed") == d and not test:
        return None
    if not test:
        put_vstate(lambda x: x.update(mailed=d))
    sm = day_summary(d)
    if not sm["usedS"] and not sm["sessions"] and not test:
        return None
    avg = glance_day.average(glance_day.last_days(store, sessions, d, 30))
    remarks = [x["remark"] for x in sessions(d) if x.get("remark")][-3:]
    week = glance_day.week_lines(glance_day.last_days(store, sessions, d, 7)) if datetime.fromtimestamp(now).weekday() == 0 else None
    try:
        import screen_nudge  # Screen Nudge's title check: what was read that had nothing to do with work
        reads = screen_nudge.mail_lines(d)
    except Exception:
        reads = []
    subject, text, page, _ = glance_day.compose(sm, avg, remarks, "http://localhost:4747/#glance", week, health_lines(now, s), reads)
    if test:
        subject = "[Test] " + subject
    try:
        (deliver or deliver_mail)(subject, text, page, d + ("-test-" + str(int(now)) if test else ""))
    except Exception as e:  # the mail is a convenience: a failure is logged and tried again tomorrow
        add_log({"at": int(now), "status": "failed", "why": f"The daily mail did not go in ({clean_text(str(e), 60)})", "video": True}, now)
        return None
    return subject


def deliver_mail(subject, text, page, d):
    import base64 as b64
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText
    from email.utils import formataddr, formatdate
    import minutes_mail
    me = minutes_mail.own_addresses()[0]
    msg = MIMEMultipart("alternative")
    msg["From"] = formataddr(("Tatsuki's Desk", me))
    msg["To"] = me
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = f"<glance-{d}@tatsuki-desk.invalid>"
    msg["Auto-Submitted"] = "auto-generated"
    msg.attach(MIMEText(text, "plain", "utf-8"))
    msg.attach(MIMEText(page, "html", "utf-8"))
    raw = b64.urlsafe_b64encode(msg.as_bytes()).decode()
    minutes_mail._gmail("POST", "/messages/import?neverMarkSpam=true&internalDateSource=receivedTime", {"raw": raw, "labelIds": ["INBOX", "UNREAD"]}, tries=1)


# ---------- the watch ----------

def bg(fn, *a):
    """Work that may take a while (a request to Claude, the mail, a 5-minute session) runs beside the watch.
    Tests replace this with a direct call."""
    threading.Thread(target=fn, args=a, daemon=True).start()


def video_tick(now, s, using=None, start=None, show=None):
    if s["mode"] != "video" or now < s["pauseUntil"]:
        stop_activity()
        glance_day.ingest(store, act_dir(), TABS, vstate(), now)
        return None
    if not vstate().get("start"):
        put_vstate(lambda x: x.update(start=int(now)))
    hours = video_hours(now, s)
    if hours:
        ensure_activity(now, s, start=start)
    else:
        stop_activity()
    tabs_state = vstate()
    pulls = glance_day.ingest(store, act_dir(), TABS, tabs_state, now, wins_at=wins_times(now), camera_off=camera_off_today(now))
    put_vstate(lambda x: x.update(tabs=tabs_state.get("tabs", {})))
    if hours:
        if now - (vstate().get("classified") or 0) >= 3600:
            bg(classify, now, s)
        maybe_nudge(now, s, show=show)
    dt = datetime.fromtimestamp(now)
    if s["mail"] and dt.hour * 60 + dt.minute >= s["mailAt"] and vstate().get("mailed") != vday(now):
        bg(mail_today, now, s)
    for h in os.listdir(path(".pending")) if os.path.isdir(path(".pending")) else []:  # an hour whose second session never came
        hdt = datetime.strptime(h, "%Y-%m-%dT%H") if re.match(r"^\d{4}-\d\d-\d\dT\d\d$", h) else None
        if hdt and now - hdt.timestamp() > 2 * 3600:
            shutil.rmtree(pending_dir(h), ignore_errors=True)
        elif hdt and now - hdt.timestamp() > 3600 + SLOT_WINDOW and not VRUN.locked():
            bg(hour_remark, h, now, s)
    if not hours or app_version() < APP_VERSION:
        return pulls
    v = vstate()
    due = due_slot(now, v)
    put_vstate(lambda x: x.update(slots=v.get("slots", {})))
    if not due:
        return pulls
    sk, _ = due
    if now < (v.get("retryAt") or {}).get(sk, 0):
        return pulls
    if using is None:
        using = bedtime.in_use(bedtime.idle_seconds(), bedtime.screen_locked(), bedtime.display_kept_awake(), VIDEO_IN_USE)
    if not using:
        if now >= due[1] + SLOT_WINDOW - 2 * MIN:
            mark_slot(sk)
            add_log({"at": int(now), "status": "skipped", "why": "Nobody was using the Mac", "video": True}, now)
        return pulls
    if VRUN.locked():
        return pulls
    bg(do_session, now, s, sk)
    return sk


TABS = os.environ.get("GLANCE_TABS") or os.path.join(DATA, "screentime", "tabs")


# ---------- for the page ----------

_trend_cache = {}


def trend_days(today, n=60):
    out = []
    base = datetime.strptime(today, "%Y-%m-%d")
    for i in range(n - 1, -1, -1):
        d = (base - timedelta(days=i)).strftime("%Y-%m-%d")
        f = store.p("activity", f"{d}.json")
        sf = path("sessions", f"{d}.json")
        if not os.path.exists(f) and not os.path.exists(sf):
            continue
        stamp = tuple(os.path.getmtime(x) if os.path.exists(x) else 0 for x in (f, sf, path("apps.json")))
        if d != today and _trend_cache.get(d, (None,))[0] == stamp:
            out.append(_trend_cache[d][1])
            continue
        sm = day_summary(d)
        _trend_cache[d] = (stamp, sm)
        out.append(sm)
    return out


def pearson(xs, ys):
    if len(xs) < 8:
        return None
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    sx = sum((x - mx) ** 2 for x in xs) ** 0.5
    sy = sum((y - my) ** 2 for y in ys) ** 0.5
    if not sx or not sy:
        return None
    return round(sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy), 2)


def app_known_ok():
    """True when the built app is known to be new enough. Looks only at what is already known (the page must not wait
    for the app to answer)."""
    try:
        mtime = int(os.path.getmtime(binary()))
    except OSError:
        return False
    known = read_json("state.json", {}).get("app") or {}
    return known.get("mtime") == mtime and isinstance(known.get("v"), int) and known["v"] >= APP_VERSION


def video_view(now, s, st):
    d = vday(now)
    v = st.get("video") if isinstance(st.get("video"), dict) else {}
    today = [x for x in sessions(d)]
    days = trend_days(d)
    all_sess = []
    for i in range(30):
        all_sess += sessions((datetime.fromtimestamp(now) - timedelta(days=i)).strftime("%Y-%m-%d"))
    rated = [x for x in all_sess if isinstance(x.get("rating"), int) and not x.get("calib")]
    links = {}
    for k in ("onShare", "offN", "switches", "blinksPerMin", "spread", "keys"):
        pairs = [(x["rating"], x[k]) for x in rated if isinstance(x.get(k), (int, float))]
        links[k] = pearson([a for a, _ in pairs], [b for _, b in pairs])
    heat = {"today": [0] * 96, "week": [0] * 96, "month": [0] * 96}
    for x in all_sess:
        if x.get("calib") or not x.get("heat12"):
            continue
        age = (now - x["start"]) / 86400
        for name, lim in (("today", 0 if vday(x["start"]) != d else 1), ("week", 7), ("month", 30)):
            if age < lim or (name == "today" and vday(x["start"]) == d):
                heat[name] = [a + b for a, b in zip(heat[name], x["heat12"])]
    nudge_on = glance_day.nudge_week(v.get("start"), now)
    weeks = {"on": [], "off": []}
    for dd in days:
        t = datetime.strptime(dd["day"], "%Y-%m-%d").timestamp() + 12 * 3600
        if v.get("start") and t - v["start"] >= glance_day.BASELINE_DAYS * 86400 and dd.get("workShare") is not None:
            weeks["on" if glance_day.nudge_week(v["start"], t) else "off"].append(dd["workShare"])
    hours_avg, wd_avg = {}, {}
    for dd in days:
        for r in dd["hours"]:
            if r["workShare"] is not None:
                hours_avg.setdefault(r["h"], []).append(r["workShare"])
        if dd.get("workShare") is not None:
            wd_avg.setdefault(datetime.strptime(dd["day"], "%Y-%m-%d").weekday(), []).append(dd["workShare"])
    mean = lambda xs: round(sum(xs) / len(xs), 3) if xs else None
    apps = store.apps()
    key, mins = slots_for(dict(v), now)
    base = datetime.fromtimestamp(now).replace(minute=0, second=0, microsecond=0).timestamp()
    nxt = [int(base + m * MIN) for i, m in enumerate(mins) if f"{key}:{i}" not in set(v.get("done") or []) and base + m * MIN + SLOT_WINDOW > now]
    start = v.get("start") or 0
    return {
        "ready": {"app": app_known_ok(), "face": face_ready(),
                  "calibrated": bool(glance_track.status(DIR)["calibAt"])},
        "running": activity_running(now), "recording": VRUN.locked(), "inHours": video_hours(now, s), "next": nxt[0] if nxt else 0,
        "start": start, "day": int((now - start) // 86400) + 1 if start else 0, "nudgeWeek": nudge_on,
        "baselineLeft": max(0, glance_day.BASELINE_DAYS - int((now - start) // 86400)) if start else glance_day.BASELINE_DAYS,
        "today": day_summary(d), "sessions": today[-40:], "days": days, "heat": heat, "links": links, "ratedN": len(rated),
        "weeks": {"on": mean(weeks["on"]), "off": mean(weeks["off"]), "nOn": len(weeks["on"]), "nOff": len(weeks["off"])},
        "byHour": {h: mean(xs) for h, xs in sorted(hours_avg.items())}, "byWeekday": {w: mean(xs) for w, xs in sorted(wd_avg.items())},
        "model": glance_track.status(DIR), "apps": [{"key": k, **a} for k, a in sorted(apps.items(), key=lambda kv: (kv[1].get("c", ""), kv[0]))],
        "unsorted": [t for t in day_summary(d)["top"] if t["key"] not in apps][:20],
        "calibDue": (now - (glance_track.status(DIR)["calibAt"] or 0)) > 7 * 86400,
        "pullWords": glance_day.PULL_WORDS,
    }


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "plan":
        t = time.time()
        idle, locked, watching = bedtime.idle_seconds(), bedtime.screen_locked(), bedtime.display_kept_awake()
        s, st = settings(), read_json("state.json", {})
        why = why_not(t, s, st, bedtime.in_use(idle, locked, watching, IN_USE), month_usage(t)["usd"])
        print(json.dumps({"take": not why, "why": why, "idle": idle, "locked": locked, "watching": watching, "built": os.path.exists(binary())}, indent=1))
    elif cmd == "sweep":
        print(sweep(), "pictures deleted")
    else:
        print(__doc__)
