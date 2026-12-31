#!/usr/bin/env python3
"""Small client for the FocusBlock daemon, used by FocusBlock.app so that a block
can be lifted even when every browser is blocked.

  focusctl.py status        prints "idle" or a short description of the running block
  focusctl.py stop          reads the password from stdin and stops the block
  focusctl.py claude-open <service,...> <minutes> <why>   opens them for up to 10 minutes (no password)
  focusctl.py claude-until <service,...> "YYYY-MM-DD HH:MM" <why>   opens them until then (no password)
  focusctl.py claude-shut <service,...>   ends that opening now
  focusctl.py claude-close  closes them again now
"""
import json
import sys
import time
import urllib.error
import urllib.request

URL = "http://127.0.0.1:47800"
# Never go through the system proxy: while websites are blocked it points at the daemon itself.
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(URL + path, data=data, headers={"Content-Type": "application/json"})
    with OPENER.open(req, timeout=10) as r:
        return json.load(r)


def status():
    st = call("/api/state")
    a = st["active"]
    if not a["active"]:
        print("idle")
        return
    targets = "・".join(t for t, on in (("アプリ", a["apps"]), ("Webサイト", a["web"])) if on)
    left = max(0, a["end"] - st["now"])
    h, m = int(left // 3600), int(left % 3600 // 60)
    print("%s：残り %s%d分" % (targets, "%d時間" % h if h else "", m))


def stop():
    try:
        call("/api/stop", {"password": sys.stdin.read()})
    except urllib.error.HTTPError as e:
        sys.exit(json.load(e).get("error", "解除できませんでした"))


def claude_open():
    try:
        c = call("/api/claude", {"what": sys.argv[2].split(","), "minutes": float(sys.argv[3]),
                                 "why": " ".join(sys.argv[4:])})["claude"]
    except urllib.error.HTTPError as e:
        sys.exit(json.load(e).get("error", "could not open"))
    print("open: %s until %s" % (", ".join(c["what"]), time.strftime("%H:%M:%S", time.localtime(c["end"]))))


def claude_close():
    call("/api/claudeend", {})
    print("closed")


def claude_until(shut=False):
    body = {"what": sys.argv[2].split(",")}
    if not shut:
        body.update(until=sys.argv[3], why=" ".join(sys.argv[4:]))
    try:
        st = call("/api/claudeuntil", body)
    except urllib.error.HTTPError as e:
        sys.exit(json.load(e).get("error", "could not open"))
    for o in st["openUntil"]:
        print("open until %s: %s" % (o["until"], o.get("name") or ", ".join(o.get("apps", []) + o.get("hosts", []))))


if __name__ == "__main__":
    {"status": status, "stop": stop, "claude-open": claude_open, "claude-close": claude_close,
     "claude-until": claude_until, "claude-shut": lambda: claude_until(True)}[sys.argv[1]]()
