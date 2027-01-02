"""Moves Tatsuki's Calendar into Secretary's cloud, on this Mac, one stage per yes of his (2027-01-02).

STAGE is the last stage he said yes to. "" = nothing runs.
  "beside"  puts the new code online and lets the store fill itself beside the old calendar. He sees no change; bookings stay as they are.
  "live"    after the two were compared and he said yes: Secretary's own calendar is the one that counts, and bookings use its call rooms.
Each step is done once and written down in desk/data/secretary/move.json, so a sleep in the middle is no harm. A step that fails is
tried again an hour later, 5 times at most, and the next ones wait. Only on 4747 and on main.

The booking page's code is in desk/data/tany/site (private, outside this repository). Its change waits as one file on the branch PATCH_BRANCH
of the private data repository. It is put on only when its sum is PATCH_SUM and it fits without a doubt; the files before it go to .backup/.

  python3 desk/calendar_move.py status | compare
"""
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

import secretary_cloud as cloud

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
SITE = os.path.join(DATA, "tany", "site")
STAGE = "live"  # his yes to both stages: 2027-01-02
PATCH_BRANCH = "calendar-home"
PATCH_SUM = "4adb01c6d07cceaa29457cba3ada52ef3e974853cd7e8eb0ae3b7bed8304056b"
TABLES = "migrations/2027-01-02-calendar.sql"
TRIES, WAIT, DAY = 5, 3600, 86400000
_busy = threading.Lock()


def path():
    return os.path.join(os.environ.get("SECRETARY_DIR") or os.path.join(ROOT, "data", "secretary"), "move.json")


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
        json.dump(st, f, indent=1, ensure_ascii=False)
    os.replace(path() + ".tmp", path())


class Failed(RuntimeError):
    pass


def _sh(args, cwd, **kw):
    r = subprocess.run(args, cwd=cwd, capture_output=True, timeout=120, **kw)
    if r.returncode:
        raise Failed(f"{os.path.basename(args[0])}: " + (r.stderr or r.stdout or b"").decode("utf-8", "replace").strip()[-200:])
    return r.stdout


def _wrangler(args, cwd):
    code, why = cloud._run(args, cwd=cwd)
    if code:
        raise Failed(why or "wrangler failed")


# ---------- the steps ----------

def get_patch():
    _sh(["git", "fetch", "-q", "origin", PATCH_BRANCH], DATA)
    return _sh(["git", "show", "FETCH_HEAD:site.patch"], DATA)


def site_code():
    text = get_patch()
    if hashlib.sha256(text).hexdigest() != PATCH_SUM:
        raise Failed("the booking page's change is not the one that was checked")
    if os.path.exists(os.path.join(SITE, "main.js")):
        return  # on already
    _sh(["patch", "-p1", "--dry-run", "-F0", "-N"], SITE, input=text)
    for name in sorted(set(re.findall(rb"^--- a/(\S+)", text, re.M))):
        f = name.decode()
        if os.path.exists(os.path.join(SITE, f)):
            os.makedirs(os.path.join(SITE, ".backup"), exist_ok=True)
            shutil.copy2(os.path.join(SITE, f), os.path.join(SITE, ".backup", f"{f}.before-calendar-home"))
    _sh(["patch", "-p1", "-F0", "-N"], SITE, input=text)


def site_first():
    """The site with its door for Google, before the Secretary that it will call has one: the two point at each other."""
    first = os.path.join(SITE, "wrangler.first.jsonc")
    with open(os.path.join(SITE, "wrangler.jsonc"), encoding="utf-8") as f:
        text = f.read()
    cut = re.sub(r'^\s*"services": \[.*\],\n', "", text, flags=re.M)
    if cut == text:
        raise Failed("the site's settings do not look as expected")
    with open(first, "w", encoding="utf-8") as f:
        f.write(cut)
    try:
        _wrangler(["deploy", "-c", "wrangler.first.jsonc"], SITE)
    finally:
        os.remove(first)


def secretary_online():
    here = os.path.join(cloud.REPO, "secretary")
    _wrangler(["d1", "execute", "tatsuki-secretary", "--remote", "--yes", "--file", TABLES], here)
    _wrangler(["deploy"], here)


def site_both():
    _wrangler(["deploy"], SITE)


def _home(method, body=None):
    import secretary
    r = secretary.relay(method, "/api/cal/home", body)
    if not isinstance(r, dict):
        raise Failed("Secretary did not answer")
    return r


def fill():
    r = _home("POST", {"op": "import"})
    bad = [k for k in ("google", "zen") if not (r.get("imp") or {}).get(k, {}).get("ok") or (r["imp"][k].get("err"))]
    if bad:
        raise Failed("could not read: " + ", ".join(bad))


def _text(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def other():
    """Daily series the old calendar reads from an address the cloud does not read (his "Sleep", 2027-01-02): written down here, made again
    in Secretary by bring() right after the switch. Anything else that is missing still counts against the switch in same()."""
    c = _home("GET").get("compare")
    if c is None:
        return
    gone = {(e["t"], e["s"]) for e in c.get("missing") or []}
    series, now = {}, time.time() * 1000
    for e in json.loads(_text(os.path.join(DATA, "calendar-range.json")))["events"]:
        if not e.get("allDay"):
            a, b = (int(datetime.datetime.fromisoformat(e[k]).timestamp() * 1000) for k in ("start", "end"))
            series.setdefault((e["id"].rsplit("_", 1)[0], e["title"]), []).append((a, b - a))
    out = []
    for (_, t), times in sorted(series.items()):
        times.sort()
        near = [a for a, _ in times if now - 6 * DAY < a < now + 28 * DAY]
        daily = len(times) > 60 and len({n for _, n in times}) == 1 and all(y[0] - x[0] == DAY for x, y in zip(times, times[1:]))
        first = next((a for a, _ in times if a > now - 30 * DAY), None)
        if daily and first and len(near) > 20 and all((t, a) in gone for a in near):
            out.append({"t": t, "start": first, "min": times[0][1] // 60000})
    _save({**state(), "bring": out})


def _brought(e):
    return any(e["t"] == b["t"] and (e["s"] - b["start"]) % DAY == 0 for b in state().get("bring") or [])


def bring():
    if _home("GET").get("compare") is not None:
        raise Failed("the switch is not on")  # before it, an added event would go to Google
    import calhome
    import secretary
    for b in state().get("bring") or []:
        aid = "mv" + hashlib.sha1(f"{b['t']}|{b['start']}".encode()).hexdigest()[:14]  # the same id again adds nothing
        ok, why = calhome.act({"id": aid, "act": "ev", "op": "add", "t": b["t"], "start": b["start"], "min": b["min"], "rep": "daily"}, secretary.relay)
        if not ok:
            raise Failed(f"could not add {b['t']}: {why}")


def same():
    """Before the switch: the events the old calendar shows are in the new one (by their times; a title may be put into English anew)."""
    c = _home("GET").get("compare")
    if c is None:
        return  # switched already
    here = {e["s"] for e in c.get("extra") or []}
    gone = [e for e in c.get("missing") or [] if e["s"] not in here and not _brought(e)]
    _save({**state(), "compare": {"old": c.get("old"), "here": c.get("here"), "gone": gone[:20]}})
    if len(gone) > max(3, 0.05 * (c.get("old") or 0)) or (c.get("here") or 0) < 0.9 * (c.get("old") or 0):
        raise Failed(f"{len(gone)} events of the old calendar are not in the new one")


def switch():
    r = _home("POST", {"op": "live", "on": True})
    if not r.get("ok"):
        raise Failed(str(r.get("error") or "the switch was refused"))


STEPS = {"beside": [site_code, site_first, secretary_online, site_both, fill], "live": [other, same, switch, bring]}


def todo():
    if not STAGE:
        return []
    names = list(STEPS)
    done = state().get("done") or []
    return [f for s in names[:names.index(STAGE) + 1] for f in STEPS[s] if f.__name__ not in done]


def due(now=None):
    st, left = state(), todo()
    if not left:
        return False
    return st.get("step") != left[0].__name__ or not st.get("error") or (st.get("tries", 0) < TRIES and (now or time.time()) - st.get("at", 0) > WAIT)


def run(now=None):
    """Every step that is left, in order; stops at the first that fails. The try is written down before it starts."""
    for f in todo():
        st, name = state(), f.__name__
        st.update(step=name, tries=(st.get("tries", 0) if st.get("step") == name else 0) + 1, at=int(now or time.time()), error="started")
        _save(st)
        try:
            f()
        except (Failed, OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
            _save({**state(), "error": f"{type(e).__name__}: {str(e)[:250]}"})
            return False
        _save({**state(), "error": "", "done": [*(st.get("done") or []), name]})
    return True


def _go():
    try:
        branch = subprocess.run(["git", "-C", cloud.REPO, "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, timeout=20).stdout.strip()
        if branch != "main":
            return
        ok = run()
        words = {"beside": "The new Calendar is filling beside the old one", "live": "Your Calendar lives in Secretary now"}[STAGE] if ok else "The Calendar move stopped at a step. Your old Calendar still works"
        print("calendar move:", json.dumps(state()), file=sys.stderr, flush=True)
        subprocess.run(["/usr/bin/osascript", "-e", "on run argv", "-e", "display notification (item 1 of argv) with title \"Secretary\"", "-e", "end run", "--", words], capture_output=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as e:
        print("calendar move:", type(e).__name__, e, file=sys.stderr, flush=True)
    finally:
        _busy.release()


def tick(port=None):
    if (port or int(os.environ.get("DESK_PORT") or 4747)) != 4747 or os.environ.get("SECRETARY_DIR") or os.environ.get("DESK_DATA_DIR") or not due():
        return None
    if not os.path.exists(os.path.join(os.path.dirname(path()), "config.json")) or not _busy.acquire(blocking=False):
        return None
    threading.Thread(target=_go, daemon=True).start()
    return True


if __name__ == "__main__":
    if sys.argv[1:] == ["compare"]:
        print(json.dumps(_home("GET"), ensure_ascii=False, indent=1))
    else:
        print(json.dumps({**state(), "stage": STAGE, "left": [f.__name__ for f in todo()]}, indent=1))
