#!/usr/bin/env python3
"""Tatsuki's Desk — a QR code that joins the Wi-Fi this Mac is on.

The network name comes from networksetup, its kind of security from ipconfig, and the password from the macOS
keychain. macOS keeps Wi-Fi passwords in the System keychain and asks for an administrator password every time it is
read, so (2026-12-09, Tatsuki: "no more typing it every time") the first answer is copied into Desk's own item in the
login keychain (service `tatsuki-desk-wifi`, account = network name). That item is made by /usr/bin/security, so
security reads it back without a prompt. A password typed on the page is kept there too. Nothing else keeps it: no
file, no log. The page gets only the rows of the code to draw, never the password as text. The QR drawing itself is
utilities.qr_matrix.
"""
import os
import re
import subprocess

import utilities

KEYCHAIN_WAIT = 120  # seconds the macOS prompt may stay open
SERVICE = "tatsuki-desk-wifi"  # Desk's own copy in the login keychain: read back with no prompt
ESCAPED = re.compile(r'([\\;,:"])')
_device = None


def run(cmd, timeout=5):
    """(exit code, stdout). None as the code means it did not finish or could not start."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env={**os.environ, "LC_ALL": "C"})
        return r.returncode, r.stdout
    except (OSError, subprocess.SubprocessError):
        return None, ""


def device(run=run):
    """The Wi-Fi interface, usually en0."""
    global _device
    if _device:
        return _device
    _, out = run(["networksetup", "-listallhardwareports"])
    m = re.search(r"Hardware Port: (?:Wi-Fi|AirPort)\nDevice: (\S+)", out)
    if m:
        _device = m.group(1)
    return _device or "en0"


def parse_ssid(text):
    """networksetup -getairportnetwork: 'Current Wi-Fi Network: <name>', or a sentence when there is none."""
    m = re.match(r"Current (?:Wi-Fi|AirPort) Network: (.*)", text)
    return m.group(1).rstrip("\n") if m else ""


def parse_summary(text):
    """ipconfig getsummary: the name (a fallback) and the security line."""
    ssid = re.search(r"^\s+SSID : (.*)$", text, re.M)
    sec = re.search(r"^\s+Security : (.*)$", text, re.M)
    return (ssid.group(1) if ssid else ""), (sec.group(1).strip() if sec else "")


def kind_of(security):
    """open (no password), enterprise (a user name too, so no QR can join it), wep, or password (WPA, WPA2, WPA3)."""
    s = security.upper()
    if s in ("NONE", "OPEN", "OWE"):
        return "open"
    if "ENTERPRISE" in s or "802.1X" in s or "EAP" in s:
        return "enterprise"
    if "WEP" in s:
        return "wep"
    return "password"


def current(run=run):
    """{'connected', 'ssid', 'kind'} for the network this Mac is on right now."""
    dev = device(run)
    _, out = run(["networksetup", "-getairportnetwork", dev])
    _, summary = run(["ipconfig", "getsummary", dev])
    fallback, security = parse_summary(summary)
    ssid = parse_ssid(out) or fallback
    if not ssid or ssid == "<redacted>":  # newer macOS hides the name without Location permission
        return {"connected": False, "ssid": "", "kind": ""}
    return {"connected": True, "ssid": ssid, "kind": kind_of(security)}


def saved(ssid, run=run):
    """Desk's own copy, or '' when there is none. No prompt: the item trusts /usr/bin/security."""
    code, out = run(["security", "find-generic-password", "-s", SERVICE, "-a", ssid, "-w"])
    return out.rstrip("\n") if code == 0 else ""


def quoted(text):
    """One argument for `security -i`, which reads double quotes with backslash escapes."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def feed(line):
    """Run one `security -i` command from stdin, so the password never shows in the process list (ps). Exit code."""
    try:
        r = subprocess.run(["security", "-i"], input=line + "\n", capture_output=True, text=True, timeout=10)
        return r.returncode if "returned" not in r.stderr else 1
    except (OSError, subprocess.SubprocessError):
        return None


def keep(ssid, password, feed=feed):
    """Store (or replace) Desk's copy in the login keychain. True when it worked. The item trusts /usr/bin/security,
    which is what lets it be read with no prompt (the point: Tatsuki asked for no prompt every time)."""
    if any(c in ssid + password for c in "\r\n\0"):
        return False
    line = " ".join(["add-generic-password", "-U", "-s", SERVICE, "-a", quoted(ssid), "-l", quoted(f"Desk Wi-Fi QR: {ssid}"),
                     "-T", "/usr/bin/security", "-w", quoted(password)])
    return feed(line) == 0


def keychain(ssid, run=run):
    """('ok', password) or ('missing' | 'denied' | 'timeout', ''). Desk's copy first; only without it does macOS ask,
    and that one answer is copied so it never asks again for this network."""
    own = saved(ssid, run)
    if own:
        return "ok", own
    code, out = run(["security", "find-generic-password", "-D", "AirPort network password", "-a", ssid, "-w"], KEYCHAIN_WAIT)
    if code == 0 and out.rstrip("\n"):
        keep(ssid, out.rstrip("\n"))
        return "ok", out.rstrip("\n")
    if code == 44:  # errSecItemNotFound
        return "missing", ""
    if code is None:
        return "timeout", ""
    return "denied", ""


def escape(text):
    return ESCAPED.sub(r"\\\1", text)


def payload(ssid, kind, password=""):
    """The text phone cameras read as 'join this network'."""
    if kind == "open":
        return f"WIFI:T:nopass;S:{escape(ssid)};;"
    return f"WIFI:T:{'WEP' if kind == 'wep' else 'WPA'};S:{escape(ssid)};P:{escape(password)};;"


def make(password=None, ssid=None, now=current, read=keychain, store=keep):
    """(status, body) for the page. body['state'] is ok (with rows), offline, changed, enterprise or ask (with a reason).

    `password` is what the person typed after the keychain could not answer; `ssid` is the name the page was showing,
    so a code is never made for a network the Mac has moved to in the meantime.
    """
    cur = now()
    if not cur["connected"]:
        return 200, {"state": "offline"}
    name, kind = cur["ssid"], cur["kind"]
    if isinstance(ssid, str) and ssid and ssid != name:
        return 200, {"state": "changed"}
    if kind == "enterprise":
        return 200, {"state": "enterprise", "ssid": name}
    secret = ""
    if kind != "open":
        if isinstance(password, str) and password:
            if kind == "password" and len(password) < 8:
                return 200, {"state": "ask", "ssid": name, "reason": "short"}
            secret = password
        else:
            status, secret = read(name)
            if status != "ok":
                return 200, {"state": "ask", "ssid": name, "reason": status}
    try:
        rows = utilities.qr_matrix(payload(name, kind, secret))
    except ValueError:
        return 200, {"state": "ask", "ssid": name, "reason": "long"}
    if isinstance(password, str) and password and kind != "open":
        store(name, secret)  # typed once: the next time needs nothing
    return 200, {"state": "ok", "ssid": name, "kind": kind, "rows": ["".join(map(str, r)) for r in rows]}
