"""Reader: books from Google Drive (2026-11-30). Requirements: https://claude.ai/artifact/HfUNTwjhraEn4ym2fM6LrP

Pick a book in Drive from inside the Desk and read it in the Reader.
  - Reads only. It uses the Drive connection Transcribe already keeps (drive.readonly; the refresh token is in the
    keychain tatsuki-desk-gdrive, the OAuth client is the mail cleanup's). Nothing is written, moved or shared in Drive.
  - The list (names, kinds, sizes, dates) is not saved or logged. The token never reaches the page: only this server
    talks to Google.
  - A file is taken once, when pressed, through reader.add_file, so it becomes an ordinary book on this Mac.
    The book keeps `drive` {id, name, modified, at}; pressing the same file again opens that book instead of a copy.
  - PDF, EPUB and text come as they are; a Google Doc comes as its plain text.

Tests: READER_DRIVE_URL points at a fake Drive (desk/tests/fake_drive.py) and no keychain or token is used.

GET  /api/reader/drive?folder=<id>&view=mine|recent|shared&q=<words>
POST /api/reader/drive/import   {id}
POST /api/reader/drive/connect
"""
import importlib.util
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

import reader

HERE = os.path.dirname(os.path.abspath(__file__))
FAKE = os.environ.get("READER_DRIVE_URL", "").rstrip("/")
DRIVE = (FAKE + "/drive/v3/files") if FAKE else "https://www.googleapis.com/drive/v3/files"

FOLDER = "application/vnd.google-apps.folder"
GDOC = "application/vnd.google-apps.document"
KINDS = {  # Drive mime type → the kind shown and what the Reader keeps
    "application/pdf": "PDF",
    "application/epub+zip": "EPUB",
    "text/plain": "Text",
    "text/markdown": "Text",
    GDOC: "Doc",
}
EXTS = {".pdf": "PDF", ".epub": "EPUB", ".txt": "Text", ".md": "Text"}
FIELDS = "nextPageToken,files(id,name,mimeType,size,modifiedTime,shortcutDetails)"
PAGE = 200

_docs = None


def _trdocs():
    """Transcribe's Drive connection (desk/transcribe/docs.py), loaded once under its own name."""
    global _docs
    if _docs is None:
        spec = importlib.util.spec_from_file_location("transcribe_docs", os.path.join(HERE, "transcribe", "docs.py"))
        _docs = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_docs)
    return _docs


class DriveError(Exception):
    def __init__(self, msg, connect=False):
        super().__init__(msg)
        self.connect = connect


def _token():
    if FAKE:
        return "fake"
    d = _trdocs()
    try:
        return d.access_token()
    except d.NotConnected as e:
        raise DriveError(str(e), connect=True) from None
    except d.DocError as e:
        raise DriveError(str(e)) from None


def _get(path, query=None, raw=False, limit=None):
    url = f"{DRIVE}/{path}" if path else DRIVE
    if query:
        url += "?" + urllib.parse.urlencode(query)
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + _token()})
    try:
        with urllib.request.urlopen(req, timeout=120 if raw else 30) as r:
            body = r.read((limit or reader.BOOK_MAX) + 1) if raw else r.read()
    except urllib.error.HTTPError as e:
        if e.code == 401:
            if not FAKE:
                _trdocs().TOKEN.update(value="", until=0)
            raise DriveError("Google Drive needs to be connected again", connect=True) from None
        if e.code in (403, 404):
            raise DriveError("This file can't be opened with your Google account") from None
        raise DriveError(f"Google Drive returned an error ({e.code})") from None
    except OSError:
        raise DriveError("Can't reach Google Drive. Check the internet connection") from None
    return body if raw else json.loads(body)


def kind_of(f):
    mime = f.get("mimeType") or ""
    if mime == FOLDER:
        return "Folder"
    if mime in KINDS:
        return KINDS[mime]
    return EXTS.get(os.path.splitext(f.get("name") or "")[1].lower(), "")


def _q_escape(s):
    return s.replace("\\", "\\\\").replace("'", "\\'")


def _query(folder, view, q):
    """Drive's search for one screen: folders and readable files only, never the trash."""
    want = " or ".join([f"mimeType = '{FOLDER}'"] + [f"mimeType = '{m}'" for m in KINDS]
                       + ["name contains '.epub'", "name contains '.txt'"])
    parts = ["trashed = false", f"({want})"]
    if q:
        parts.append(f"name contains '{_q_escape(q)}'")
    elif view == "shared":
        parts.append("sharedWithMe = true")
    elif view != "recent":
        parts.append(f"'{_q_escape(folder or 'root')}' in parents")
    return " and ".join(parts)


def drive_index():
    """Drive file id → book id, for the books that came from Drive."""
    out = {}
    for name in os.listdir(reader.BOOKS) if os.path.isdir(reader.BOOKS) else []:
        if name.endswith(".json") and not name.startswith("."):
            b = reader.read_book(name[:-5])
            if b and (b.get("drive") or {}).get("id"):
                out[b["drive"]["id"]] = b["id"]
    return out


def status():
    if FAKE:
        return {"connected": True, "connecting": False, "error": ""}
    s = _trdocs().drive_status()
    return {"connected": s.get("connected", False), "connecting": s.get("connecting", False), "error": s.get("error", ""),
            "client": s.get("client", False)}


def listing(folder="", view="mine", q=""):
    """GET /api/reader/drive. One page of up to 200 rows: folders first, then the files, by name (recent: newest first)."""
    view = view if view in ("mine", "recent", "shared") else "mine"
    q = str(q or "").strip()[:100]
    folder = str(folder or "").strip()[:100]
    st = status()
    if not st["connected"]:
        return 200, {"connected": False, "connecting": st["connecting"], "error": st["error"], "files": []}
    query = {"q": _query(folder, view, q), "fields": FIELDS, "pageSize": PAGE, "spaces": "drive",
             "supportsAllDrives": "true", "includeItemsFromAllDrives": "true",
             "orderBy": "modifiedTime desc" if (view == "recent" or q) else "folder,name"}
    try:
        data = _get("", query)
        path = _path(folder) if folder and not q and view == "mine" else []
    except DriveError as e:
        return 200, {"connected": not e.connect, "error": str(e), "files": []}
    have = drive_index()
    rows = []
    for f in data.get("files") or []:
        k = kind_of(f)
        if not k:
            continue
        rows.append({"id": f["id"], "name": f.get("name") or "Untitled", "kind": k,
                     "size": int(f["size"]) if str(f.get("size") or "").isdigit() else 0,
                     "modified": f.get("modifiedTime") or "", "book": have.get(f["id"], "")})
    rows.sort(key=lambda r: (r["kind"] != "Folder",) + ((r["name"].lower(),) if view == "mine" and not q else ()))
    return 200, {"connected": True, "view": view, "folder": folder, "q": q, "path": path, "files": rows,
                 "more": bool(data.get("nextPageToken"))}


def _path(folder):
    """The folders from My Drive down to this one, for the breadcrumb (at most 8 steps)."""
    out, fid = [], folder
    for _ in range(8):
        if not fid or fid == "root":
            break
        f = _get(fid, {"fields": "id,name,parents", "supportsAllDrives": "true"})
        out.insert(0, {"id": f["id"], "name": f.get("name") or "Folder"})
        fid = (f.get("parents") or [""])[0]
    if out and len(out) == 8:
        out.insert(0, {"id": "", "name": "…"})
    return out


def take(fid):
    """POST /api/reader/drive/import {id}. Returns the book (an existing one when this file is already in the Reader)."""
    fid = str(fid or "").strip()
    if not fid or len(fid) > 200 or not all(c.isalnum() or c in "-_" for c in fid):
        return 400, {"error": "Choose a file"}
    have = drive_index()
    if fid in have:
        b = reader.read_book(have[fid])
        if b:
            return 200, {**reader.meta(b), "existing": True}
    try:
        info = _get(fid, {"fields": "id,name,mimeType,size,modifiedTime", "supportsAllDrives": "true"})
        kind = kind_of(info)
        if kind in ("", "Folder"):
            return 415, {"error": "Only PDF, EPUB, text and Google Docs can be read"}
        if str(info.get("size") or "0").isdigit() and int(info.get("size") or 0) > reader.BOOK_MAX:
            return 413, {"error": "A file can be up to 50 MB"}
        name = info.get("name") or "Untitled"
        if kind == "Doc":
            data = _get(f"{fid}/export", {"mimeType": "text/plain"}, raw=True)
            name += ".txt"
        else:
            data = _get(fid, {"alt": "media", "supportsAllDrives": "true"}, raw=True)
    except DriveError as e:
        return (401 if e.connect else 502), {"error": str(e), "connect": e.connect}
    if len(data) > reader.BOOK_MAX:
        return 413, {"error": "A file can be up to 50 MB"}
    code, out = reader.add_file(data, name)
    if code != 200:
        return code, out
    b = reader.read_book(out["id"])
    if b:
        rec = {k: v for k, v in b.items() if k != "id"}
        rec["drive"] = {"id": fid, "name": info.get("name") or "", "modified": info.get("modifiedTime") or "", "at": int(time.time() * 1000)}
        reader._write(reader._path(out["id"]), rec)
    return 200, out


def connect():
    """POST /api/reader/drive/connect: Google's sign-in opens in the browser (the same connection as Transcribe)."""
    if FAKE:
        return 200, {"ok": True}
    d = _trdocs()
    try:
        d.start_connect()
    except d.DocError as e:
        return 400, {"error": str(e)}
    return 200, {"ok": True}
