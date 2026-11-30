"""Reader: notes on Rhizome Box beside the book (2026-11-30). Requirements: https://claude.ai/artifact/Qvu8eg3evfRPm3x8FB9H1t

The real Rhizome Box page cannot sit in a frame here (its sign-in cookie is SameSite=Lax, so a framed page is signed out),
so the Desk shows the page itself, with Rhizome Box's own notation.js, and reads and writes it with a key of its own:
  - key: keychain tatsuki-desk-rhizomebox-notes = the Worker's secret NOTES_KEY (desk/notes_setup.sh puts both).
    The key never reaches the page; only this server talks to Rhizome Box.
  - The Worker lets this key read any page as the owner, write the lines of a page (with its revision check) and make
    a new page (private). It cannot rename, publish, delete or add files.
  - The book keeps the title of the page chosen for it: `rbPage`.

GET  /api/reader/rb/page?title=     → {page:{title, lines, rev, pub, …}, have:[titles that lead to a page]} | 404
GET  /api/reader/rb/titles?q=       → {titles:[{title, pub, updated}]}
PUT  /api/reader/rb/page            {title, lines, baseRev?} → {page} | 409 {error:"conflict", page}
POST /api/reader/books/<id>/rbpage  {title} → the book (its rbPage set; "" clears it)
GET  /rb-notation.js                → rhizomebox/public/app/notation.js, so both draw a page the same way
Tests: READER_NOTES_URL and READER_NOTES_KEY point at a fake or a local Worker; then the keychain is not read.
"""
import json
import os
import subprocess
import urllib.error
import urllib.parse
import urllib.request

import reader
import rhizomebox_backup

HERE = os.path.dirname(os.path.abspath(__file__))
NOTATION = os.path.join(os.path.dirname(HERE), "rhizomebox", "public", "app", "notation.js")
KEYCHAIN = "tatsuki-desk-rhizomebox-notes"
UA = "tatsuki-desk-reader-notes"


def key():
    if os.environ.get("READER_NOTES_KEY"):
        return os.environ["READER_NOTES_KEY"]
    if os.environ.get("READER_NOTES_URL"):
        return ""
    try:
        r = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", KEYCHAIN, "-w"], capture_output=True, text=True, timeout=10)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def site():
    return (os.environ.get("READER_NOTES_URL") or rhizomebox_backup.site()).rstrip("/")


def _call(method, path, body=None):
    k = key()
    if not k:
        return 503, {"error": "Rhizome Box is not connected yet. Run bash desk/notes_setup.sh once", "setup": True}
    headers = {"Authorization": "Bearer " + k, "User-Agent": UA}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers.update({"Content-Type": "application/json", "X-RB": "1"})
    req = urllib.request.Request(site() + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            out = json.loads(e.read() or b"{}")
        except ValueError:
            out = {}
        if e.code == 401:
            return 503, {"error": "Rhizome Box did not accept the Desk's key. Run bash desk/notes_setup.sh again", "setup": True}
        if e.code == 404:
            return 404, {"error": "not_found"}
        if e.code == 409:
            return 409, {"error": out.get("error") or "conflict", "page": out.get("page")}
        if e.code == 400:
            return 400, {"error": {"too_big": "This page is too long", "lines": "Could not save these lines"}.get(out.get("error"), "Could not save")}
        return 502, {"error": f"Rhizome Box returned an error ({e.code})"}
    except (OSError, ValueError):
        return 502, {"error": "Can't reach Rhizome Box. Check the internet connection"}


def page(title):
    title = str(title or "").strip()[:200]
    if not title:
        return 400, {"error": "Choose a page"}
    code, out = _call("GET", "/_/api/desk/note?" + urllib.parse.urlencode({"title": title}))
    if code in (200, 404):
        out["site"] = site()
    return code, out


def titles(q):
    return _call("GET", "/_/api/desk/note/titles?" + urllib.parse.urlencode({"q": str(q or "").strip()[:100]}))


def save(rec):
    title = str(rec.get("title") or "").strip()[:200]
    lines = rec.get("lines")
    if not title or not isinstance(lines, list) or not lines or not all(isinstance(x, str) for x in lines):
        return 400, {"error": "Could not save these lines"}
    lines = [title] + [x[:10000] for x in lines[1:5000]]
    body = {"title": title, "lines": lines}
    if rec.get("baseRev") is not None:
        body["baseRev"] = int(rec["baseRev"])
    return _call("PUT", "/_/api/desk/note", body)


def set_book_page(book_id, title):
    b = reader.read_book(book_id)
    if not b:
        return 404, {"error": "not found"}
    rec = {k: v for k, v in b.items() if k != "id"}
    rec["rbPage"] = str(title or "").strip()[:200]
    reader._write(reader._path(book_id), rec)
    return 200, {**reader.meta({**rec, "id": book_id}), "rbPage": rec["rbPage"]}


def notation():
    try:
        with open(NOTATION, "rb") as f:
            return f.read()
    except OSError:
        return None
