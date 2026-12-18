#!/usr/bin/env python3
"""Tatsuki's Desk: the tabs open in Desk's own window (the tab bar at the top of desk/index.html).

Only the list of tabs and which one is active. A tab is a screen's hash (#tasks, #project/<id>, ...). It is saved as
desk/data/tabs/state.json so the tabs come back after Desk restarts. No text from the screens is kept.

2026-12-18: up to 50 tabs. A tab may be pinned, and `seen` (ms) is when it was last on show: the page closes tabs
not seen for `auto` minutes (30, 60, 120, or 0 = never; never the active or a pinned tab). The last 20 closed
tabs are kept in `closed` ({hash, at}) so they can be opened again (⌘⇧T).

Set DESK_TABS_DIR to keep a test run's file apart from the real one.
"""
import json
import os
import re
import tempfile

DIR = os.environ.get("DESK_TABS_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "tabs")
FILE = os.path.join(DIR, "state.json")
MAX = 50
CLOSED = 20
AUTO = (0, 30, 60, 120)
TAB_ID = re.compile(r"^t[a-z0-9]{1,24}$")


def _hash_ok(h):
    return isinstance(h, str) and h.startswith("#") and len(h) <= 200 and not re.search(r"[\x00-\x20\x7f]", h)


def _ms(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and 1e12 <= x < 1e14


def clean(v):
    """Keep only well-formed tabs, no duplicates, at most MAX; the active id must be one of them."""
    v = v if isinstance(v, dict) else {}
    tabs, seen = [], set()
    for t in v.get("tabs") if isinstance(v.get("tabs"), list) else []:
        if not isinstance(t, dict):
            continue
        i, h = t.get("id"), t.get("hash")
        if isinstance(i, str) and TAB_ID.match(i) and i not in seen and _hash_ok(h):
            seen.add(i)
            tab = {"id": i, "hash": h}
            if t.get("pinned") is True:
                tab["pinned"] = True
            if _ms(t.get("seen")):
                tab["seen"] = int(t["seen"])
            tabs.append(tab)
    tabs = tabs[:MAX]
    tabs = [t for t in tabs if t.get("pinned")] + [t for t in tabs if not t.get("pinned")]  # pinned tabs stay on the left
    act = v.get("active")
    if act not in seen:
        act = tabs[0]["id"] if tabs else None
    closed = []
    for c in v.get("closed") if isinstance(v.get("closed"), list) else []:
        if isinstance(c, dict) and _hash_ok(c.get("hash")) and _ms(c.get("at")):
            closed.append({"hash": c["hash"], "at": int(c["at"])})
    auto = v.get("auto")
    auto = auto if isinstance(auto, int) and not isinstance(auto, bool) and auto in AUTO else 60
    return {"tabs": tabs, "active": act, "closed": closed[:CLOSED], "auto": auto}


def read():
    try:
        with open(FILE, encoding="utf-8") as f:
            v = json.load(f)
    except (OSError, ValueError):
        v = {}
    return clean(v)


def write(rec):
    s = clean(rec)
    if not s["tabs"]:
        return {"ok": False, "error": "a tab is needed"}
    os.makedirs(DIR, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=DIR, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False)
    os.replace(tmp, FILE)
    return {"ok": True, **s}


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "show":
        print(json.dumps(read(), ensure_ascii=False, indent=2))
    else:
        print("usage: python3 desk/tabs.py show")
