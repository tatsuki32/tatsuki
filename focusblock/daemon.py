#!/usr/bin/env python3
"""FocusBlock daemon.

Runs as root under launchd. It
  * serves the settings UI on http://127.0.0.1:47800
  * runs a filtering HTTP/HTTPS proxy on 127.0.0.1:47801 and points the system
    proxy at it while website blocking is active (works for every browser that
    follows the macOS proxy settings: Safari, Chrome, Arc, Edge, Brave, Firefox...)
  * quits blocked apps while app blocking is active
  * starts sessions from recurring schedules

Only standard library, compatible with the Python 3.9 shipped with macOS.
"""
import argparse
import asyncio
import datetime
import hashlib
import hmac
import json
import os
import plistlib
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

UI_PORT = 47800
PROXY_PORT = 47801
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT_DATA_DIR = "/Library/Application Support/FocusBlock"
MAX_SESSION_SECONDS = 30 * 24 * 3600

# Apps that are never quit, whatever the settings say.
ALWAYS_ALLOWED_APPS = {"FocusBlock", "Claude", "System Settings", "System Preferences", "Finder"}
# Hosts (and their subdomains) that always pass through the proxy, whatever the settings say.
ALWAYS_ALLOWED_HOSTS = ["localhost", "127.0.0.1", "::1",
                        "claude.ai", "claude.com", "anthropic.com", "claudeusercontent.com",
                        # Cloudflare (2026-12-25, his decision: work tool, open 24 hours). Its sign-in host oidc.iam.cfapi.net
                        # held "fap" and was taken for an adult site by the word patterns.
                        "cloudflare.com", "cfapi.net", "cloudflareaccess.com", "workers.dev", "pages.dev"]
ALLOWLIST_EXTRA_HOSTS = ["apple.com", "icloud.com", "apple-cloudkit.com", "aaplimg.com",
                         "mzstatic.com", "apple-dns.net", "cdn-apple.com"]

DEFAULT_CONFIG = {
    "password": None,
    "apps": {"mode": "block", "list": []},
    "web": {"mode": "block", "list": ["youtube.com", "x.com", "twitter.com", "instagram.com",
                                      "tiktok.com", "facebook.com", "reddit.com", "netflix.com"]},
    "schedules": [],
    # While the front browser tab is one of "front", these hosts pass even if a schedule blocks them
    # (Native Camp's Daily Topics play YouTube inside the lesson page). Read from Tab Watch's log.
    "frontAllow": [{"front": ["nativecamp.net"], "hosts": ["youtube.com", "youtu.be", "youtube-nocookie.com"]}],
    # Rationed sites: open only between hours[0] and hours[1]; each visit opens `use` seconds,
    # then they stay shut for `rest` seconds. Only apply-rules.sh changes this.
    "ration": None,
    # One-time openings: [{"hosts": [...], "apps": [...], "until": "YYYY-MM-DD HH:MM"}] (Mac clock). They pass even a locked
    # schedule and end by themselves. Only apply-rules.sh changes this.
    "openUntil": [],
    # The same kind of openings, made by Claude when he asks for them in chat (see /api/claudeuntil).
    "grants": [],
    "session": None,
    "claude": None,  # the running Claude pass: {"start", "end", "what", "why"}
    "skips": {},
    "saved_proxies": None,
}

DEV = False
DATA_DIR = ROOT_DATA_DIR
LOCK = threading.RLock()
CFG = {}
# Snapshot read by the proxy without taking the lock.
POLICY = {"active": False, "global": False, "mode": "block", "list": [], "extra": []}


def log(*args):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), *args, file=sys.stderr, flush=True)


def run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout
    except Exception as e:
        log("command failed", cmd, e)
        return ""


# ---------------------------------------------------------------- config

def config_path():
    return os.path.join(DATA_DIR, "config.json")


def with_lists(part):
    """apps / web keep one list per mode ("lists": {"block": [...], "allow": [...]}), so switching the mode
    does not throw the other list away. "list" is always the list of the current mode."""
    mode = "allow" if part.get("mode") == "allow" else "block"
    lists = part.get("lists") if isinstance(part.get("lists"), dict) else {}
    lists = {m: list(lists.get(m) or []) for m in ("block", "allow")}
    if not part.get("lists"):  # a config from before 2026-11-30: its one list belongs to the mode it was in
        lists[mode] = list(part.get("list") or [])
    part.update({"mode": mode, "lists": lists, "list": list(lists[mode])})
    return part


def load_config():
    global CFG
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        with open(config_path()) as f:
            cfg.update(json.load(f))
    except FileNotFoundError:
        pass
    except Exception as e:
        log("config unreadable, using defaults:", e)
    with_lists(cfg["apps"])
    with_lists(cfg["web"])
    CFG = cfg


def save_config():
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = config_path() + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(CFG, f, ensure_ascii=False, indent=1)
    os.replace(tmp, config_path())


def hash_password(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200000).hex()
    return {"salt": salt, "hash": h}


UNLOCK_TRIES = 5  # the unlock password is typed this many times (2026-12-22)


def check_unlock(body):
    """The unlock password typed UNLOCK_TRIES times, all the same and correct."""
    pws = body.get("passwords")
    if not isinstance(pws, list) or len(pws) != UNLOCK_TRIES:
        return False
    if not all(isinstance(x, str) and x == pws[0] for x in pws):
        return False
    return check_password(pws[0])


def check_password(pw):
    stored = CFG.get("password")
    if not stored or not isinstance(pw, str):
        return False
    ok = hmac.compare_digest(hash_password(pw, stored["salt"])["hash"], stored["hash"])
    if not ok:
        time.sleep(1)  # slow down guessing
    return ok


def normalize_domain(s):
    s = s.strip().lower()
    if "://" in s:
        s = s.split("://", 1)[1]
    s = s.split("/", 1)[0].split("?", 1)[0].split(":", 1)[0].strip(".")
    if s.startswith("www."):
        s = s[4:]
    return s


# ---------------------------------------------------------------- scheduling

def parse_hm(s):
    h, m = s.split(":")
    return datetime.time(int(h), int(m))


# ---------------------------------------------------------------- 5-minute site pass
# The Mac login password, typed 3 times, opens websites (not apps) for 5 minutes.
# The password is checked with PAM (the same check as the Mac login), in memory only:
# never saved, logged, or passed as a command-line argument.
PASS_SECONDS = 5 * 60
PASS_TRIES = 3
PASS_WAIT = 30  # seconds to wait after a wrong password
_pass_fail_until = 0
_pam = None


def _pam_lib():
    global _pam
    if _pam is None:
        import ctypes
        import ctypes.util
        from ctypes import c_char_p, c_int, c_void_p, POINTER, Structure, CFUNCTYPE

        class Msg(Structure):
            _fields_ = [("msg_style", c_int), ("msg", c_char_p)]

        class Resp(Structure):
            _fields_ = [("resp", c_void_p), ("resp_retcode", c_int)]

        conv_t = CFUNCTYPE(c_int, c_int, POINTER(POINTER(Msg)), POINTER(POINTER(Resp)), c_void_p)

        class Conv(Structure):
            _fields_ = [("conv", conv_t), ("appdata_ptr", c_void_p)]

        lib = ctypes.CDLL("/usr/lib/libpam.2.dylib")
        libc = ctypes.CDLL(ctypes.util.find_library("c"))
        libc.calloc.restype = c_void_p
        libc.calloc.argtypes = [ctypes.c_size_t, ctypes.c_size_t]
        libc.strdup.restype = c_void_p
        libc.strdup.argtypes = [c_char_p]
        lib.pam_start.argtypes = [c_char_p, c_char_p, POINTER(Conv), POINTER(c_void_p)]
        lib.pam_authenticate.argtypes = [c_void_p, c_int]
        lib.pam_end.argtypes = [c_void_p, c_int]
        _pam = (ctypes, lib, libc, Msg, Resp, conv_t, Conv)
    return _pam


def mac_password_ok(user, pw):
    ctypes, lib, libc, Msg, Resp, conv_t, Conv = _pam_lib()
    pwb = pw.encode("utf-8")

    @conv_t
    def conv(n, msgs, resp, _):
        arr = ctypes.cast(libc.calloc(n, ctypes.sizeof(Resp)), ctypes.POINTER(Resp))
        for i in range(n):
            if msgs[i].contents.msg_style == 1:  # PAM_PROMPT_ECHO_OFF
                arr[i].resp = libc.strdup(pwb)
        resp[0] = arr
        return 0

    h = ctypes.c_void_p()
    c = Conv(conv, None)
    if lib.pam_start(b"chkpasswd", user.encode(), ctypes.byref(c), ctypes.byref(h)) != 0:
        return False
    rc = lib.pam_authenticate(h, 0)
    lib.pam_end(h, rc)
    return rc == 0


def pass_end(now=None):
    p = CFG.get("pass") or {}
    end = p.get("end", 0)
    return end if end > (now or time.time()) else 0


# ---------------------------------------------------------------- Claude pass
# While Claude does a task he asked for, it may open the services below for a few minutes, without a
# password, even when a locked schedule blocks them (his decision, 2026-12-26). Everything else stays
# blocked: only these names work, so YouTube, manga and adult sites can never be opened this way.
# It closes by itself, shows a notification, and every use is logged with its reason.
CLAUDE_MAX = 10 * 60
CLAUDE_DAY_MAX = 60 * 60  # all passes of one local day together
CLAUDE_SERVICES = {
    "whatsapp": {"apps": ["WhatsApp"], "hosts": ["whatsapp.com", "whatsapp.net", "wa.me"]},
    "telegram": {"apps": ["Telegram"], "hosts": ["telegram.org", "t.me"]},
    "slack": {"apps": ["Slack"], "hosts": ["slack.com"]},
    "discord": {"apps": ["Discord"], "hosts": ["discord.com"]},
    "zalo": {"apps": ["Zalo"], "hosts": ["zalo.me"]},
    "gmail": {"apps": ["Mail"], "hosts": ["mail.google.com", "gmail.com"]},
    "linkedin": {"apps": ["LinkedIn"], "hosts": ["linkedin.com"]},
    # 2026-12-31, his decision: Claude opens these too, without asking each time.
    "instagram": {"apps": [], "hosts": ["instagram.com", "cdninstagram.com"]},
    "facebook": {"apps": ["Messenger"], "hosts": ["facebook.com", "messenger.com", "fbcdn.net"]},
    "line": {"apps": ["LINE"], "hosts": ["line.me"]},
    "x": {"apps": [], "hosts": ["x.com", "twitter.com", "twimg.com"]},
    "threads": {"apps": [], "hosts": ["threads.com", "threads.net"]},
}

# Long openings (his decision, 2026-12-31: "make it so you can open it for me"). When he asks in chat to
# have something open until a time, Claude sets it here, without his password. Manga and adult sites
# are not on the list, so they still need rules.json and the Mac password.
GRANT_MAX = 7 * 86400
GRANT_SERVICES = dict(CLAUDE_SERVICES, **{
    "youtube": {"apps": [], "hosts": ["youtube.com", "youtu.be", "youtube-nocookie.com"]},
    "tiktok": {"apps": [], "hosts": ["tiktok.com"]},
    "reddit": {"apps": [], "hosts": ["reddit.com"]},
    "signal": {"apps": ["Signal"], "hosts": ["signal.org"]},
    "viber": {"apps": ["Viber"], "hosts": ["viber.com"]},
    "skype": {"apps": ["Skype"], "hosts": ["skype.com"]},
    "teams": {"apps": ["Microsoft Teams"], "hosts": ["teams.microsoft.com"]},
    "browsers": {"apps": ["Arc", "Firefox", "Microsoft Edge", "Opera", "Safari", "Vivaldi", "Yandex"], "hosts": []},
})


def openings():
    """Every one-time opening: the ones from rules.json and the ones Claude made."""
    return list(CFG.get("openUntil") or []) + list(CFG.get("grants") or [])


def grants_set(value):
    """Save Claude's openings; nothing changes if they cannot be saved."""
    old = CFG.get("grants")
    CFG["grants"] = value
    try:
        save_config()
    except Exception:
        CFG["grants"] = old
        raise


def claude_pass(now=None):
    """The running pass with its apps and hosts, or None."""
    c = CFG.get("claude") or {}
    if c.get("end", 0) <= (now or time.time()):
        return None
    known = [CLAUDE_SERVICES[w] for w in c.get("what", []) if w in CLAUDE_SERVICES]
    return dict(c, apps=[a for k in known for a in k["apps"]], hosts=[h for k in known for h in k["hosts"]])


def claude_used(now):
    """Seconds of passes used today, without the unused rest of a pass that is still running."""
    u = CFG.get("claudeUsed") or {}
    used = u.get("secs", 0) if u.get("day") == datetime.date.fromtimestamp(now).isoformat() else 0
    c = claude_pass(now)
    return max(0, used - (c["end"] - now if c else 0))


def claude_set(value, used, now):
    """Save the pass and today's total together; nothing opens if it cannot be saved."""
    old = CFG.get("claude"), CFG.get("claudeUsed")
    CFG["claude"] = value
    CFG["claudeUsed"] = {"day": datetime.date.fromtimestamp(now).isoformat(), "secs": used}
    try:
        save_config()
    except Exception:
        CFG["claude"], CFG["claudeUsed"] = old
        raise


def claude_open(host):
    c = POLICY.get("claude")
    return bool(c) and c["end"] > time.time() and _match(host.lower().strip("[]").rstrip("."), c["hosts"])


# ---------------------------------------------------------------- attempts
# How many times a blocked site or app was opened, per local day. Only the
# list entry (e.g. "youtube.com") and a count are kept; never full URLs.
ATTEMPT_GAP = 60  # one page opens many connections; count once a minute per item
ATTEMPT_DAYS = 14
_attempt_last = {}


def attempts_path():
    return os.path.join(DATA_DIR, "attempts.json")


def load_attempts():
    try:
        with open(attempts_path()) as f:
            return json.load(f)
    except Exception:
        return {}


ATTEMPTS = {}


def record_attempt(kind, name):
    now = time.time()
    key = (kind, name)
    if kind != "passes" and now - _attempt_last.get(key, 0) < ATTEMPT_GAP:
        _attempt_last[key] = now
        return
    _attempt_last[key] = now
    day = datetime.date.fromtimestamp(now).isoformat()
    with LOCK:
        d = ATTEMPTS.setdefault(day, {"sites": {}, "apps": {}})
        d.setdefault(kind, {})
        d[kind][name] = d[kind].get(name, 0) + 1
        for old in sorted(ATTEMPTS)[:-ATTEMPT_DAYS]:
            del ATTEMPTS[old]
        try:
            tmp = attempts_path() + ".tmp"
            with open(tmp, "w") as f:
                json.dump(ATTEMPTS, f)
            os.replace(tmp, attempts_path())
        except Exception as e:
            log("attempts save error:", repr(e))


def attempts_today():
    day = datetime.date.today().isoformat()
    d = ATTEMPTS.get(day) or {"sites": {}, "apps": {}}
    return {"date": day, "sites": dict(d["sites"]), "apps": dict(d["apps"]),
            "passes": dict(d.get("passes", {})).get("count", 0)}


def schedule_window(sch, now):
    """Return (start, end) epochs of this schedule's window containing `now`, or None."""
    try:
        start_t, end_t = parse_hm(sch["start"]), parse_hm(sch["end"])
    except Exception:
        return None
    today = datetime.datetime.fromtimestamp(now).date()
    for day in (today, today - datetime.timedelta(days=1)):
        if day.weekday() not in sch.get("days", []):
            continue
        start = datetime.datetime.combine(day, start_t)
        end = datetime.datetime.combine(day, end_t)
        if end <= start:
            end += datetime.timedelta(days=1)  # overnight window
        s, e = start.timestamp(), end.timestamp()
        if s <= now < e:
            return s, e
    return None


def active_state(now=None):
    now = now or time.time()
    # appsGlobal/webGlobal: use the main lists. appsExtra/webExtra: a schedule's own
    # block lists (appList/siteList), which leave the main lists alone.
    st = {"apps": False, "web": False, "end": None, "sources": [],
          "appsGlobal": False, "webGlobal": False, "appsExtra": [], "webExtra": [], "webLocked": [],
          "webPatterns": [], "patternsLocked": []}
    sess = CFG.get("session")
    if sess and sess.get("end", 0) > now:
        st["appsGlobal"] |= bool(sess.get("apps"))
        st["webGlobal"] |= bool(sess.get("web"))
        st["sources"].append({"type": "session", "name": "手動セッション", "end": sess["end"]})
    for sch in CFG.get("schedules", []):
        if not sch.get("enabled", True):
            continue
        win = schedule_window(sch, now)
        locked = bool(sch.get("locked"))
        if not win or (not locked and CFG.get("skips", {}).get(sch.get("id"), 0) >= win[1]):
            continue
        if sch.get("apps"):
            if sch.get("appList"):
                st["appsExtra"] += sch["appList"]
            else:
                st["appsGlobal"] = True
        if sch.get("web"):
            if sch.get("siteList"):
                st["webExtra"] += sch["siteList"]
                if locked:
                    st["webLocked"] += sch["siteList"]
            if sch.get("sitePatterns"):
                st["webPatterns"] += sch["sitePatterns"]
                if locked:
                    st["patternsLocked"] += sch["sitePatterns"]
            if not sch.get("siteList") and not sch.get("sitePatterns"):
                st["webGlobal"] = True
        st["sources"].append({"type": "schedule", "id": sch.get("id"),
                              "name": sch.get("name") or "スケジュール", "end": win[1]})
    if st["sources"]:
        st["end"] = max(s["end"] for s in st["sources"])
    st["passEnd"] = pass_end(now)
    if st["passEnd"]:  # 5-minute pass: websites open, apps stay blocked (locked schedules stay on)
        st["webGlobal"], st["webExtra"] = False, list(st["webLocked"])
        st["webPatterns"] = list(st["patternsLocked"])
    st["appsExtra"] = sorted(set(st["appsExtra"]))
    st["webExtra"] = sorted(set(st["webExtra"]))
    st["apps"] = st["appsGlobal"] or bool(st["appsExtra"])
    st["webPatterns"] = sorted(set(st["webPatterns"]))
    st["web"] = st["webGlobal"] or bool(st["webExtra"]) or bool(st["webPatterns"])
    st["active"] = st["apps"] or st["web"]
    return st


# ---------------------------------------------------------------- system proxy

def network_services():
    out = run(["networksetup", "-listallnetworkservices"])
    return [l for l in out.splitlines()[1:] if l.strip() and not l.startswith("*")]


def get_proxy(kind, svc):
    info = {"enabled": False, "server": "", "port": 0}
    for line in run(["networksetup", "-get%sproxy" % kind, svc]).splitlines():
        k, _, v = line.partition(":")
        v = v.strip()
        if k == "Enabled":
            info["enabled"] = v == "Yes"
        elif k == "Server":
            info["server"] = v
        elif k == "Port":
            info["port"] = int(v) if v.isdigit() else 0
    return info


def is_ours(p):
    return p["enabled"] and p["server"] == "127.0.0.1" and p["port"] == PROXY_PORT


def apply_proxy():
    if DEV:
        log("[dev] would set system proxy to 127.0.0.1:%d" % PROXY_PORT)
        return
    with LOCK:
        if CFG.get("saved_proxies") is None:
            saved = {}
            for svc in network_services():
                saved[svc] = {k: get_proxy(k, svc) for k in ("web", "secureweb")}
            CFG["saved_proxies"] = saved
            save_config()
    for svc in network_services():
        for kind in ("web", "secureweb"):
            run(["networksetup", "-set%sproxy" % kind, svc, "127.0.0.1", str(PROXY_PORT)])
    log("system proxy on")


def proxy_still_applied():
    if DEV:
        return True
    return all(is_ours(get_proxy("secureweb", svc)) for svc in network_services())


def restore_proxy():
    if DEV:
        log("[dev] would restore system proxy")
        return
    with LOCK:
        saved = CFG.get("saved_proxies") or {}
    for svc in network_services():
        for kind in ("web", "secureweb"):
            orig = saved.get(svc, {}).get(kind)
            if orig and orig["enabled"] and not is_ours(orig):
                run(["networksetup", "-set%sproxy" % kind, svc, orig["server"], str(orig["port"])])
            elif is_ours(get_proxy(kind, svc)) or orig is not None:
                run(["networksetup", "-set%sproxystate" % kind, svc, "off"])
    with LOCK:
        CFG["saved_proxies"] = None
        save_config()
    log("system proxy restored")


# ---------------------------------------------------------------- apps

_bundle_cache = {}


def bundle_is_regular_app(bundle):
    """True for normal Dock apps in /Applications, ~/Applications or /System/Applications."""
    if bundle in _bundle_cache:
        return _bundle_cache[bundle]
    ok = bundle.startswith(("/Applications/", "/System/Applications/")) or (
        bundle.startswith("/Users/") and "/Applications/" in bundle)
    if ok:
        try:
            with open(os.path.join(bundle, "Contents", "Info.plist"), "rb") as f:
                info = plistlib.load(f)
            if str(info.get("LSUIElement", "")).lower() in ("1", "true", "yes") or \
                    str(info.get("LSBackgroundOnly", "")).lower() in ("1", "true", "yes"):
                ok = False
        except Exception:
            pass
    _bundle_cache[bundle] = ok
    return ok


def running_apps():
    """Yield (pid, uid, bundle_path, app_name) for processes inside a .app bundle."""
    for line in run(["ps", "-axo", "pid=,uid=,comm="]).splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) != 3:
            continue
        pid, uid, path = parts
        i = path.find(".app/")
        if i < 0:
            continue
        bundle = path[:i + 4]
        yield int(pid), int(uid), bundle, os.path.basename(bundle)[:-4]


def console_user():
    out = run(["stat", "-f", "%Su %u", "/dev/console"]).split()
    return (out[0], out[1]) if len(out) == 2 else (None, None)


def notify(text, sound=None):
    user, uid = console_user()
    if not user or user == "root":
        return
    script = 'display notification "%s" with title "FocusBlock"' % text.replace('"', "'")
    if sound:
        script += ' sound name "%s"' % sound
    subprocess.Popen(["launchctl", "asuser", uid, "sudo", "-u", user, "osascript", "-e", script],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


_kill_seen = {}
_last_notice = {}


def enforce_apps(mode, names, open_apps=()):
    names = set(names)
    now = time.time()
    for pid, uid, bundle, name in running_apps():
        if uid == 0 or name in ALWAYS_ALLOWED_APPS or name in open_apps or pid == os.getpid():
            continue
        if mode == "block":
            blocked = name in names
        else:
            blocked = name not in names and bundle_is_regular_app(bundle)
        if not blocked:
            continue
        if DEV:
            if now - _last_notice.get(name, 0) > 10:
                log("[dev] would quit", name, pid)
                _last_notice[name] = now
            continue
        if pid not in _kill_seen:
            record_attempt("apps", name)
        first = _kill_seen.setdefault(pid, now)
        try:
            os.kill(pid, signal.SIGKILL if now - first > 3 else signal.SIGTERM)
        except ProcessLookupError:
            pass
        if now - _last_notice.get(name, 0) > 10:
            _last_notice[name] = now
            log("blocked app", name)
            notify("%s はブロック中です" % name)
    for pid in [p for p, t in _kill_seen.items() if now - t > 60]:
        del _kill_seen[pid]


def installed_apps():
    user, _ = console_user()
    roots = ["/Applications", "/Applications/Utilities", "/System/Applications",
             "/System/Applications/Utilities"]
    if user:
        roots.append(os.path.join("/Users", user, "Applications"))
    names = set()
    for root in roots:
        try:
            entries = os.listdir(root)
        except OSError:
            continue
        for e in entries:
            p = os.path.join(root, e)
            if e.endswith(".app"):
                names.add(e[:-4])
            elif os.path.isdir(p) and not e.startswith("."):
                try:
                    names.update(x[:-4] for x in os.listdir(p) if x.endswith(".app"))
                except OSError:
                    pass
    for _, _, bundle, name in running_apps():
        if bundle_is_regular_app(bundle):
            names.add(name)
    return sorted(names, key=str.lower)


# ---------------------------------------------------------------- enforcement loop

_TZ_AT = [0.0]


def follow_tz():
    """Re-read the Mac's time zone (at most every 30 s). The Mac sets it from its location, so in
    another country 4:00-7:00 means 4:00-7:00 there. Python keeps the old zone until tzset()."""
    if time.monotonic() - _TZ_AT[0] >= 30:
        _TZ_AT[0] = time.monotonic()
        time.tzset()


def enforcer():
    proxy_on = False
    last_check = 0
    while True:
        try:
            follow_tz()
            with LOCK:
                st = active_state()
                apps_cfg = dict(CFG["apps"])
                web_cfg = dict(CFG["web"])
                cp = claude_pass()
            open_apps = list(cp["apps"] if cp else ()) + apps_open_until(openings())
            want_global = st["webGlobal"] and (web_cfg["mode"] == "allow" or bool(web_cfg["list"]))
            want_web = want_global or bool(st["webExtra"]) or bool(st["webPatterns"]) or bool(CFG.get("ration"))
            hosts = list(web_cfg["list"])
            if web_cfg["mode"] == "allow":
                hosts += ALLOWLIST_EXTRA_HOSTS
            POLICY.update({"active": want_web, "global": want_global, "mode": web_cfg["mode"],
                           "list": hosts, "extra": list(st["webExtra"]),
                           "frontAllow": list(CFG.get("frontAllow") or []),
                           "openUntil": openings(),
                           "patterns": list(st["webPatterns"]), "ration": CFG.get("ration"), "claude": cp})
            if want_web and (not proxy_on or time.time() - last_check > 15):
                if not proxy_on or not proxy_still_applied():
                    apply_proxy()
                proxy_on, last_check = True, time.time()
            elif not want_web and proxy_on:
                restore_proxy()
                proxy_on = False
            if st["appsGlobal"] and (apps_cfg["mode"] == "allow" or apps_cfg["list"]):
                enforce_apps(apps_cfg["mode"], apps_cfg["list"], open_apps)
            if st["appsExtra"]:
                enforce_apps("block", st["appsExtra"], open_apps)
        except Exception as e:
            log("enforcer error:", repr(e))
        time.sleep(1)


# ---------------------------------------------------------------- filtering proxy

BLOCK_PAGE = """<!doctype html><meta charset="utf-8"><title>ブロック中</title>
<body style="font-family:-apple-system,sans-serif;display:grid;place-items:center;height:90vh;
background:#111;color:#eee"><div style="text-align:center"><h1>🔒 ブロック中</h1>
<p>%s は FocusBlock によってブロックされています。</p></div></body>"""


_front = {"at": 0, "site": None}
FRONT_FRESH = 100  # Tab Watch writes one line a minute while a browser is in front


def front_site():
    """The front browser tab's site from Tab Watch (~/TatsukiDesk/desk/data/screentime/tabs/<day>.log),
    or None when the log is older than FRONT_FRESH seconds. Cached for 3 seconds."""
    now = time.time()
    if now - _front["at"] < 3:
        return _front["site"]
    site = None
    try:
        user, _ = console_user()
        if user and user != "root":
            path = os.path.join(os.path.expanduser("~" + user), "TatsukiDesk", "desk", "data", "screentime",
                                "tabs", time.strftime("%Y-%m-%d") + ".log")
            if now - os.path.getmtime(path) < FRONT_FRESH:
                with open(path, "rb") as f:
                    f.seek(max(0, os.path.getsize(path) - 400))
                    last = f.read().decode("utf-8", "replace").strip().splitlines()[-1].split()
                site = last[-1].lower() if len(last) >= 2 else None
    except Exception:
        site = None
    _front.update({"at": now, "site": site})
    return site


def _match(h, domains):
    return any(h == d or h.endswith("." + d) for d in domains)


def _openings(rules, now=None):
    """The one-time openings (see "openUntil") still running. A bad or missing time never opens."""
    now = now or time.time()
    out = []
    for r in rules or []:
        try:
            if now < datetime.datetime.strptime(r["until"], "%Y-%m-%d %H:%M").timestamp():
                out.append(r)
        except (KeyError, TypeError, ValueError):
            continue
    return out


def open_until(host, now=None):
    h = host.lower().strip("[]").rstrip(".")
    return any(_match(h, r.get("hosts", [])) for r in _openings(POLICY.get("openUntil"), now))


def apps_open_until(rules, now=None):
    return [a for r in _openings(rules, now) for a in r.get("apps", [])]


def front_allowed(host):
    """True when host is let through because of the front tab (see "frontAllow")."""
    h = host.lower().strip("[]").rstrip(".")
    rules = [r for r in POLICY.get("frontAllow", []) if _match(h, r.get("hosts", []))]
    if not rules:
        return False
    site = front_site()
    return bool(site) and any(_match(site, r.get("front", [])) for r in rules)


RATION = {"start": 0, "told": 0, "toldOpen": 0}
_pat_cache = {}


def _pattern_hit(h):
    for p in POLICY.get("patterns", []):
        rx = _pat_cache.get(p)
        if rx is None:
            try:
                rx = _pat_cache[p] = re.compile(p)
            except re.error:
                continue
        if rx.search(h):
            return "pattern:" + p
    return None


def _in_hours(hours, now):
    try:
        a, b = parse_hm(hours[0]), parse_hm(hours[1])
    except Exception:
        return False
    t = datetime.datetime.fromtimestamp(now).time()
    return a <= t < b if a < b else (t >= a or t < b)


def _ration_file():
    return os.path.join(DATA_DIR, "ration.json")


def ration_save():
    """Keep the window's start on disk, so restarting FocusBlock does not hand out a fresh 5 minutes."""
    try:
        with open(_ration_file() + ".tmp", "w") as f:
            json.dump({"start": RATION["start"]}, f)
        os.replace(_ration_file() + ".tmp", _ration_file())
    except OSError as e:
        log("ration save error:", repr(e))


def ration_load():
    try:
        with open(_ration_file()) as f:
            start = float(json.load(f).get("start") or 0)
    except (OSError, ValueError, AttributeError):
        return
    if 0 < start <= time.time():
        RATION.update({"start": start, "told": start, "toldOpen": 0})


def ration_blocked(h, record=True, now=None):
    """None when h is not rationed. Otherwise True/False. A new visit (record=True) after the rest opens
    a fresh `use` window; record=False only looks."""
    r = POLICY.get("ration") or {}
    if not r or not _match(h, r.get("hosts", [])) or _match(h, r.get("except", [])):
        return None
    now = now or time.time()
    if not _in_hours(r.get("hours", ["00:00", "00:00"]), now):
        return True
    use, rest = int(r.get("use", 300)), int(r.get("rest", 600))
    since = now - RATION["start"]
    if since < use:
        return False
    if since < use + rest:
        return True
    if record:
        RATION["start"] = now
        ration_save()
        log("ration: %d-minute window opened by %s" % (use // 60, h))
        return False
    return False


def ration_status(now=None):
    """Where the SNS timer is, for the menu bar: phase off (no rule) | closed (outside the hours) |
    open (free to start a window) | use (window running) | rest (break), and when that phase ends."""
    r = POLICY.get("ration") or CFG.get("ration") or {}
    if not r:
        return {"phase": "off", "until": None}
    now = now or time.time()
    if not _in_hours(r.get("hours", ["00:00", "00:00"]), now):
        return {"phase": "closed", "until": None, "opens": r.get("hours", ["", ""])[0]}
    use, rest = int(r.get("use", 300)), int(r.get("rest", 600))
    since = now - RATION["start"]
    if since < use:
        return {"phase": "use", "until": RATION["start"] + use}
    if since < use + rest:
        return {"phase": "rest", "until": RATION["start"] + use + rest}
    return {"phase": "open", "until": None}


def ration_tick(now=None):
    """Tell once when the window closes (with a sound), and once when the break is over."""
    r = POLICY.get("ration") or {}
    if not r or not RATION["start"]:
        return
    now = now or time.time()
    use, rest = int(r.get("use", 300)), int(r.get("rest", 600))
    if use <= now - RATION["start"] < use + rest and RATION["told"] != RATION["start"]:
        RATION["told"] = RATION["start"]
        notify("SNS time is up. Open again in %d min." % (rest // 60), sound="Glass")
    if now - RATION["start"] >= use + rest and RATION.get("toldOpen") != RATION["start"]:
        RATION["toldOpen"] = RATION["start"]
        if now - RATION["start"] < use + rest + 120:
            notify("SNS break is over. You can open it again.")


def host_blocked(host, record=True, front=True):
    if not POLICY["active"] and not POLICY.get("ration"):
        return False
    h = host.lower().strip("[]").rstrip(".")
    if _match(h, ALWAYS_ALLOWED_HOSTS) or claude_open(h) or open_until(h):
        return False
    if POLICY["active"] and (_match(h, POLICY.get("extra", [])) or _pattern_hit(h)):
        pass  # a schedule blocks it: fall through below
    else:
        rb = ration_blocked(h, record)
        if rb is not None:
            if rb and record:
                record_attempt("sites", "ration")
            return rb
        if not POLICY["active"]:
            return False
    hit = next((d for d in POLICY.get("extra", []) if _match(h, [d])), None) or _pattern_hit(h)
    if hit is None and POLICY.get("global", True):
        g = next((d for d in POLICY["list"] if _match(h, [d])), None)
        if POLICY["mode"] == "block":
            hit = g
        elif not g:
            return not (front and front_allowed(h))
    if not hit:
        return False
    if front and front_allowed(h):
        return False
    if record:
        record_attempt("sites", hit)
    return True


# Tunnels opened only because of the front tab. Closed as soon as that tab is no longer in front,
# so a YouTube tab cannot keep a connection opened from inside Native Camp.
FRONT_TUNNELS = set()


async def front_watch():
    while True:
        await asyncio.sleep(5)
        try:
            follow_tz()
            ration_tick()
        except Exception as e:
            log("ration tick error:", repr(e))
        if not FRONT_TUNNELS:
            continue
        for item in list(FRONT_TUNNELS):
            host, writers = item
            if host_blocked(host, record=False):
                FRONT_TUNNELS.discard(item)
                for w in writers:
                    try:
                        w.close()
                    except Exception:
                        pass


PIPE_IDLE = 15 * 60  # close a tunnel that has been silent this long (frees its sockets)


async def pipe(reader, writer):
    try:
        while True:
            data = await asyncio.wait_for(reader.read(65536), PIPE_IDLE)
            if not data:
                break
            writer.write(data)
            await writer.drain()
    except Exception:
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def handle_proxy(reader, writer):
    w2 = None
    track = None
    try:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 30)
        lines = head.decode("latin-1").split("\r\n")
        method, target, version = lines[0].split(" ", 2)
        if method.upper() == "CONNECT":
            host, _, port = target.rpartition(":")
            host = host.strip("[]")
            if host_blocked(host):
                writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                await writer.drain()
                writer.close()
                return
            r2, w2 = await asyncio.wait_for(asyncio.open_connection(host, int(port or 443)), 15)
            r = POLICY.get("ration") or {}
            if claude_open(host) or open_until(host) or host_blocked(host, record=False, front=False) or _match(host.lower(), r.get("hosts", [])):
                track = (host, (writer, w2))
                FRONT_TUNNELS.add(track)
            writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await writer.drain()
        else:
            url = urlsplit(target)
            host = url.hostname
            if not host:
                raise ValueError("no host")
            if host_blocked(host):
                body = (BLOCK_PAGE % host).encode()
                writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Type: text/html; charset=utf-8\r\n"
                             b"Content-Length: %d\r\nConnection: close\r\n\r\n" % len(body) + body)
                await writer.drain()
                writer.close()
                return
            path = (url.path or "/") + ("?" + url.query if url.query else "")
            headers = [l for l in lines[1:] if l and not l.lower().startswith(
                ("proxy-connection:", "connection:", "keep-alive:"))]
            req = "%s %s %s\r\n%s\r\nConnection: close\r\n\r\n" % (method, path, version, "\r\n".join(headers))
            r2, w2 = await asyncio.wait_for(asyncio.open_connection(host, url.port or 80), 15)
            w2.write(req.encode("latin-1"))
        try:
            await asyncio.gather(pipe(reader, w2), pipe(r2, writer))
        finally:
            FRONT_TUNNELS.discard(track)
            for w in (w2, writer):
                try:
                    w.close()
                except Exception:
                    pass
    except Exception:
        if w2 is not None:
            try:
                w2.close()
            except Exception:
                pass
        try:
            writer.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            await writer.drain()
            writer.close()
        except Exception:
            pass


def proxy_thread():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    server = loop.run_until_complete(asyncio.start_server(handle_proxy, "127.0.0.1", PROXY_PORT,
                                                          limit=1 << 16))
    log("proxy listening on 127.0.0.1:%d" % PROXY_PORT)
    loop.create_task(front_watch())
    loop.run_until_complete(server.serve_forever())


# ---------------------------------------------------------------- UI / API

def public_state():
    st = active_state()
    return {
        "now": time.time(),
        "hasPassword": bool(CFG.get("password")),
        "active": st,
        "apps": CFG["apps"],
        "web": CFG["web"],
        "schedules": CFG["schedules"],
        "attempts": attempts_today(),
        "claude": claude_pass(),
        "openUntil": _openings(openings()),
        "dev": DEV,
    }


def _valid_rx(p):
    try:
        re.compile(p)
        return bool(p)
    except re.error:
        return False


def clean_settings(body):
    apps = body.get("apps") or {}
    web = body.get("web") or {}
    clean_app = lambda xs: sorted({str(a).strip() for a in xs or [] if str(a).strip()})
    clean_web = lambda xs: sorted({normalize_domain(str(d)) for d in xs or [] if normalize_domain(str(d))})

    def part(got, old, clean):
        mode = "allow" if got.get("mode") == "allow" else "block"
        sent = got.get("lists") if isinstance(got.get("lists"), dict) else {}
        kept = (old or {}).get("lists") or {}
        # a list the page did not send stays as it was; "list" (older pages) is the current mode's list
        lists = {m: clean(sent[m]) if m in sent else list(kept.get(m) or []) for m in ("block", "allow")}
        if "list" in got and mode not in sent:
            lists[mode] = clean(got.get("list"))
        return {"mode": mode, "lists": lists, "list": list(lists[mode])}

    out = {
        "apps": part(apps, CFG.get("apps"), clean_app),
        "web": part(web, CFG.get("web"), clean_web),
        "schedules": [],
    }
    for s in body.get("schedules", []):
        parse_hm(s["start"]), parse_hm(s["end"])
        out["schedules"].append({
            "id": str(s.get("id") or secrets.token_hex(4)),
            "name": str(s.get("name", ""))[:60],
            "days": sorted({int(d) for d in s.get("days", []) if 0 <= int(d) <= 6}),
            "start": s["start"], "end": s["end"],
            "apps": bool(s.get("apps")), "web": bool(s.get("web")),
            "enabled": bool(s.get("enabled", True)),
            # Optional own block lists. Empty = use the main lists.
            "appList": sorted({str(a).strip()[:80] for a in s.get("appList", []) or [] if str(a).strip()}),
            "siteList": sorted({normalize_domain(str(d)) for d in s.get("siteList", []) or []
                                if normalize_domain(str(d))}),
            "sitePatterns": [p for p in (str(x)[:200] for x in s.get("sitePatterns", []) or []) if _valid_rx(p)],
            "locked": bool(s.get("locked")),
        })
    # A locked schedule cannot be changed, turned off or removed from the page or Desk:
    # only `sudo .../apply-rules.sh` (the Mac password) changes it.
    old_locked = {x["id"]: x for x in CFG.get("schedules", []) if x.get("locked")}
    out["schedules"] = [old_locked.get(x["id"], x) for x in out["schedules"]]
    have = {x["id"] for x in out["schedules"]}
    out["schedules"] += [x for i, x in old_locked.items() if i not in have]
    return out


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _host_ok(self):
        return self.headers.get("Host") in ("127.0.0.1:%d" % UI_PORT, "localhost:%d" % UI_PORT)

    def _own_page(self):
        """False for a request another website could make a browser send. The type must be exactly JSON
        ("text/plain; application/json" needs no CORS preflight), and an Origin must be our own page."""
        kind = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        origin = self.headers.get("Origin")
        return (kind == "application/json" and self.headers.get("Sec-Fetch-Site") != "cross-site"
                and origin in (None, "http://127.0.0.1:%d" % UI_PORT, "http://localhost:%d" % UI_PORT))

    def _send(self, code, obj=None, raw=None, ctype="application/json"):
        data = raw if raw is not None else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "forbidden"})
        if self.path in ("/", "/index.html"):
            with open(os.path.join(HERE, "ui.html"), "rb") as f:
                return self._send(200, raw=f.read(), ctype="text/html")
        if self.path == "/api/state":
            with LOCK:
                return self._send(200, public_state())
        if self.path == "/api/ration":  # the SNS timer for the menu bar (small, read only)
            with LOCK:
                return self._send(200, ration_status())
        if self.path == "/api/apps":
            return self._send(200, {"apps": installed_apps()})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._host_ok() or not self._own_page():
            return self._send(403, {"error": "forbidden"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except Exception:
            return self._send(400, {"error": "bad json"})
        with LOCK:
            try:
                code, res = self.route(body)
            except Exception as e:
                code, res = 400, {"error": "入力が正しくありません (%s)" % e}
        self._send(code, res)

    def route(self, body):
        p = self.path
        now = time.time()
        if p == "/api/setup":
            if CFG.get("password"):
                return 400, {"error": "パスワードは設定済みです"}
            pw = body.get("password") or ""
            if len(pw) < 4:
                return 400, {"error": "4文字以上にしてください"}
            CFG["password"] = hash_password(pw)
            save_config()
            return 200, public_state()
        if not CFG.get("password"):
            return 400, {"error": "先にパスワードを設定してください"}
        if p == "/api/start":
            end = float(body["end"])
            if not (now + 30 <= end <= now + MAX_SESSION_SECONDS):
                return 400, {"error": "終了時刻が正しくありません"}
            apps, web = bool(body.get("apps")), bool(body.get("web"))
            if not (apps or web):
                return 400, {"error": "アプリかWebサイトを選んでください"}
            sess = CFG.get("session")
            if sess and sess["end"] > now:  # extending: never weaken a running session
                end = max(end, sess["end"])
                apps, web = apps or sess["apps"], web or sess["web"]
            CFG["session"] = {"start": now, "end": end, "apps": apps, "web": web}
            save_config()
            log("session started until", time.ctime(end), "apps" if apps else "", "web" if web else "")
            return 200, public_state()
        if p == "/api/pass":
            global _pass_fail_until
            if now < _pass_fail_until:
                return 429, {"error": "Wait %d seconds and try again" % (_pass_fail_until - now + 1)}
            pws = body.get("passwords")
            if not isinstance(pws, list) or len(pws) != PASS_TRIES or not all(isinstance(x, str) and x for x in pws):
                return 400, {"error": "Type the Mac password 3 times"}
            if len(set(pws)) != 1:
                _pass_fail_until = now + PASS_WAIT
                return 403, {"error": "The 3 passwords do not match"}
            user, _ = console_user()
            ok = bool(user) and user != "root" and mac_password_ok(user, pws[0])
            pws = body = None
            if not ok:
                _pass_fail_until = now + PASS_WAIT
                return 403, {"error": "Wrong Mac password"}
            CFG["pass"] = {"start": now, "end": now + PASS_SECONDS}
            save_config()
            record_attempt("passes", "count")
            log("site pass for 5 minutes")
            return 200, public_state()
        if p == "/api/claude":
            what = body.get("what")
            why = "".join(ch if ch.isprintable() else " " for ch in str(body.get("why") or ""))
            why = " ".join(why.split())[:120]
            if not isinstance(what, list) or not what or any(w not in CLAUDE_SERVICES for w in what):
                return 400, {"error": "what must be from: " + ", ".join(sorted(CLAUDE_SERVICES))}
            if not why:
                return 400, {"error": "why is needed"}
            secs = float(body.get("minutes") or 5) * 60
            if not 0 < secs <= CLAUDE_MAX:
                return 400, {"error": "minutes must be 1 to %d" % (CLAUDE_MAX // 60)}
            what = sorted(set(what))
            running = claude_pass(now)
            start = running["start"] if running else now
            if now + secs > start + CLAUDE_MAX:  # opening again cannot stretch a running pass
                return 429, {"error": "a running pass ends at most %d minutes after it opened" % (CLAUDE_MAX // 60)}
            used = claude_used(now)
            if used + secs > CLAUDE_DAY_MAX:
                return 429, {"error": "only %d minutes are left today" % max(0, (CLAUDE_DAY_MAX - used) // 60)}
            claude_set({"start": start, "end": now + secs, "what": what, "why": why}, used + secs, now)
            log("claude pass: %s for %d s: %s" % (",".join(what), secs, why))
            notify("Claude opened %s for %d min" % (", ".join(what), round(secs / 60) or 1))
            return 200, public_state()
        if p == "/api/claudeuntil":  # what: names to open until `until`; without `until` they close now
            what = body.get("what")
            why = " ".join("".join(ch if ch.isprintable() else " " for ch in str(body.get("why") or "")).split())[:120]
            if not isinstance(what, list) or not what or any(w not in GRANT_SERVICES for w in what):
                return 400, {"error": "what must be from: " + ", ".join(sorted(GRANT_SERVICES))}
            keep = [g for g in _openings(CFG.get("grants"), now) if g.get("name") not in what]
            until = body.get("until")
            if until:
                if not why:
                    return 400, {"error": "why is needed"}
                end = datetime.datetime.strptime(str(until), "%Y-%m-%d %H:%M").timestamp()
                if not now < end <= now + GRANT_MAX:
                    return 400, {"error": "until must be in the next %d days" % (GRANT_MAX // 86400)}
                keep += [dict(GRANT_SERVICES[w], name=w, until=str(until), why=why) for w in sorted(set(what))]
            grants_set(keep)
            names = ", ".join(sorted(set(what)))
            log("claude opening: %s until %s: %s" % (names, until, why) if until else "claude opening closed: " + names)
            notify("Claude opened %s until %s" % (names, until) if until else "Claude closed " + names)
            return 200, public_state()
        if p == "/api/claudeend":
            if CFG.get("claude"):
                claude_set(None, claude_used(now), now)
                log("claude pass closed")
            return 200, public_state()
        if p == "/api/passend":
            CFG["pass"] = None
            save_config()
            return 200, public_state()
        if p == "/api/stop":
            if not check_unlock(body):
                return 403, {"error": "パスワードを5回、同じものを正しく入れてください"}
            CFG["session"] = None
            # scope "focus" (from Desk) lifts the session and schedules that use the
            # main lists, and leaves schedules with their own lists running.
            own = {x.get("id") for x in CFG.get("schedules", []) if x.get("appList") or x.get("siteList")}
            for src in active_state(now)["sources"]:
                locked = any(x.get("id") == src.get("id") and x.get("locked") for x in CFG.get("schedules", []))
                if src["type"] == "schedule" and not locked and not (body.get("scope") == "focus" and src["id"] in own):
                    CFG["skips"][src["id"]] = src["end"]
            CFG["skips"] = {k: v for k, v in CFG["skips"].items() if v > now}
            save_config()
            log("session stopped with password")
            return 200, public_state()
        if p == "/api/settings":
            if active_state(now)["active"] and not check_unlock(body):
                return 403, {"error": "ブロック中の設定変更にはパスワードを5回入れてください"}
            CFG.update(clean_settings(body))
            save_config()
            return 200, public_state()
        if p == "/api/password":
            if not check_password(body.get("old")):
                return 403, {"error": "現在のパスワードが違います"}
            if len(body.get("new") or "") < 4:
                return 400, {"error": "4文字以上にしてください"}
            CFG["password"] = hash_password(body["new"])
            save_config()
            return 200, {"ok": True}
        return 404, {"error": "not found"}


# ---------------------------------------------------------------- main

def main():
    global DEV, DATA_DIR
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev", action="store_true", help="run as a normal user: no proxy changes, no app quitting")
    ap.add_argument("--restore-proxy", action="store_true", help="restore the original proxy settings and exit")
    ap.add_argument("--reset-password", action="store_true", help="clear the password and any running session")
    ap.add_argument("--apply-rules", metavar="JSON", help="put the schedules in this file into the config and exit")
    args = ap.parse_args()
    DEV = args.dev
    DATA_DIR = os.path.join(HERE, "dev-data") if DEV else ROOT_DATA_DIR
    if not DEV and os.geteuid() != 0:
        sys.exit("root で実行してください (sudo)")
    # launchd gives 256 open files. Every page goes through the proxy while a schedule
    # is on (two sockets per connection), so raise it or the proxy stops accepting.
    try:
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        want = 16384 if hard == resource.RLIM_INFINITY else min(16384, hard)
        if soft < want:
            resource.setrlimit(resource.RLIMIT_NOFILE, (want, hard))
    except Exception as e:
        log("could not raise the open-file limit:", repr(e))
    load_config()
    ATTEMPTS.update(load_attempts())

    if args.restore_proxy:
        restore_proxy()
        return
    if args.apply_rules:
        with open(args.apply_rules) as f:
            rules = json.load(f)
        scheds = {x.get("id"): x for x in CFG.get("schedules", [])}
        for s in rules.get("schedules", []):
            scheds[s["id"]] = dict(scheds.get(s["id"], {}), **s)
        for i in rules.get("lock", []):
            if i in scheds:
                scheds[i]["locked"] = True
        CFG["schedules"] = list(scheds.values())
        CFG["schedules"] = clean_settings({"apps": CFG["apps"], "web": CFG["web"],
                                           "schedules": CFG["schedules"]})["schedules"]
        if "frontAllow" in rules:
            CFG["frontAllow"] = rules["frontAllow"]
        CFG["openUntil"] = rules.get("openUntil") or []
        if "ration" in rules:
            CFG["ration"] = rules["ration"]
        CFG["skips"] = {}
        save_config()
        for s in CFG["schedules"]:
            print("%-24s %s-%s locked=%s apps=%s sites=%d patterns=%d" % (
                s["name"], s["start"], s["end"], s.get("locked"), ",".join(s["appList"]), len(s["siteList"]),
                len(s.get("sitePatterns", []))))
        if CFG.get("ration"):
            r = CFG["ration"]
            print("ration %s-%s use %ds rest %ds: %s" % (r["hours"][0], r["hours"][1], r["use"], r["rest"],
                                                         ", ".join(r["hosts"])))
        return
    if args.reset_password:
        CFG.update({"password": None, "session": None, "skips": {}})
        save_config()
        print("パスワードとセッションをリセットしました")
        return

    if CFG.get("saved_proxies") is not None:
        restore_proxy()  # left over from a crash; the enforcer re-applies it if still needed

    def shutdown(*_):
        if CFG.get("saved_proxies") is not None:
            restore_proxy()
        os._exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    ration_load()
    threading.Thread(target=proxy_thread, daemon=True).start()
    threading.Thread(target=enforcer, daemon=True).start()
    ThreadingHTTPServer.allow_reuse_address = True
    httpd = ThreadingHTTPServer(("127.0.0.1", UI_PORT), Handler)
    log("FocusBlock UI on http://127.0.0.1:%d%s" % (UI_PORT, " (dev mode)" if DEV else ""))
    httpd.serve_forever()


if __name__ == "__main__":
    main()
