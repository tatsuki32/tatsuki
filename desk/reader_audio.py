"""Reader: audio tracks from Google Drive on a book (2026-12-10).

A textbook often comes with its recordings ("01 Title.mp3", "21 Lesson 1.mp3" …). Any book can get them:
  - "Find audio in Drive" lists the Drive folders that hold audio files, the ones whose name fits the book first.
    A search word narrows it. Reads only, with the Reader's Drive connection (reader_drive: drive.readonly).
  - Choosing a folder keeps its audio files on the book (`audio` {folder, name, at, tracks[], last, auto, rate}),
    sorted by the number at the front of the name. Nothing in Drive changes.
  - A track is fetched from Drive the first time it is played (and the rest quietly after that), then kept in
    data/reader/audio/<book>/ (the whole reader/ folder stays out of the backup: the recordings are copyrighted).

GET  /api/reader/books/<id>/audio/find?q=
POST /api/reader/books/<id>/audio        {folder} | {off: true}
PUT  /api/reader/books/<id>/audio        {last?, auto?, rate?}
GET  /api/reader/books/<id>/audio/<track id>   (the sound, with byte ranges)
"""
import os
import re
import threading
import time
import unicodedata

import reader
import reader_drive

AUDIO_DIR = os.path.join(reader.DIR, "audio")
TRACK_MAX = 300 * 1024 * 1024
EXTS = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".wav": "audio/wav", ".ogg": "audio/ogg",
        ".oga": "audio/ogg", ".opus": "audio/ogg", ".flac": "audio/flac"}
# a Japanese book title says the language in katakana; Drive folder names are usually in English
ALIAS = {"エスペラント": "esperanto", "ニューエクスプレス": "newexpress", "セルビア": "serbian", "クロアチア": "croatian",
         "イタリア": "italian", "インドネシア": "indonesian", "ベトナム": "vietnamese", "ギリシャ": "greek", "ヘブライ": "hebrew",
         "アイヌ": "ainu", "シンハラ": "sinhala", "アラビア": "arabic", "ロシア": "russian", "フランス": "french", "ドイツ": "german",
         "スペイン": "spanish", "ポルトガル": "portuguese", "中国": "chinese", "韓国": "korean", "英語": "english", "英会話": "english"}
LANGS = {"eo": "esperanto", "sr": "serbian", "hr": "croatian", "it": "italian", "id": "indonesian", "vi": "vietnamese",
         "el": "greek", "he": "hebrew", "ru": "russian", "fr": "french", "de": "german", "es": "spanish", "pt": "portuguese",
         "ar": "arabic", "zh": "chinese", "ko": "korean", "en": "english"}
_lock = threading.Lock()
_busy = set()


def _book(book_id):
    try:
        return reader.read_book(book_id)
    except ValueError:
        return None


def _save(b):
    reader._write(reader._path(b["id"]), {k: v for k, v in b.items() if k != "id"})


def _flat(s):
    return re.sub(r"[\s_\-.・　]+", "", unicodedata.normalize("NFKC", s or "").lower())


def words_of(book):
    """The words a folder name may share with this book: the title's own, their English names, the language."""
    title = unicodedata.normalize("NFKC", book.get("title") or "")
    out = {w.lower() for w in re.findall(r"[A-Za-z]{3,}", title)} - {"the", "and", "pdf", "book", "audio"}
    for k, v in ALIAS.items():
        if k in title:
            out.add(v)
    lang = LANGS.get(book.get("lang") or "")
    if lang and lang != "english":
        out.add(lang)
    return out


def score(name, words, hint=True):
    flat = _flat(name)
    return sum(2 if len(w) > 6 else 1 for w in words if w in flat) + (1 if hint and ("audio" in flat or "cd" in flat) else 0)


def track_no(name):
    m = re.match(r"\s*(\d{1,4})", name or "")
    return int(m.group(1)) if m else None


def track_title(name):
    base = os.path.splitext(name or "")[0]
    t = re.sub(r"^\s*\d{1,4}[\s._\-]*", "", base).replace("_", " ").strip()
    return t or base


def _list(q, fields):
    rows, token = [], None
    for _ in range(10):  # at most 10 × 1000 files
        query = {"q": q, "fields": "nextPageToken,files(" + fields + ")", "pageSize": 1000, "spaces": "drive",
                 "supportsAllDrives": "true", "includeItemsFromAllDrives": "true"}
        if token:
            query["pageToken"] = token
        data = reader_drive._get("", query)
        rows += data.get("files") or []
        token = data.get("nextPageToken")
        if not token:
            break
    return rows


def find(book_id, q=""):
    """GET …/audio/find: the folders in Drive that hold audio, the best fits for this book first (not saved)."""
    b = _book(book_id)
    if not b:
        return 404, {"error": "not found"}
    st = reader_drive.status()
    if not st["connected"]:
        return 200, {"connected": False, "connecting": st.get("connecting", False), "error": st.get("error", ""), "folders": []}
    q = str(q or "").strip()[:100]
    try:
        files = _list("trashed = false and mimeType contains 'audio/'", "id,name,parents")
        count = {}
        for f in files:
            for p in f.get("parents") or []:
                count[p] = count.get(p, 0) + 1
        names = {}
        if count:
            for f in _list("trashed = false and mimeType = '%s'" % reader_drive.FOLDER, "id,name"):
                if f["id"] in count:
                    names[f["id"]] = f.get("name") or "Folder"
    except reader_drive.DriveError as e:
        return 200, {"connected": not e.connect, "error": str(e), "folders": []}
    words = {w.lower() for w in re.findall(r"\w{2,}", q)} if q else words_of(b)
    rows = []
    for fid, n in count.items():
        name = names.get(fid, "")
        if not name:  # a folder Drive did not list (shared from someone else, or My Drive itself)
            continue
        s = score(name, words, hint=not q)
        if q and s == 0:
            continue
        rows.append({"id": fid, "name": name, "tracks": n, "score": s})
    rows.sort(key=lambda r: (-r["score"], -r["tracks"], r["name"].lower()))
    cur = (b.get("audio") or {}).get("folder") or ""
    return 200, {"connected": True, "q": q, "words": sorted(words), "folders": rows[:30], "current": cur}


def attach(book_id, rec):
    """POST …/audio {folder}: this folder's audio files become the book's tracks. {off: true} takes them off."""
    b = _book(book_id)
    if not b:
        return 404, {"error": "not found"}
    if rec.get("off"):
        b.pop("audio", None)
        _save(b)
        _clear(book_id, keep=set())
        return 200, reader.meta(b)
    fid = str(rec.get("folder") or "").strip()
    if not fid or len(fid) > 200 or not all(c.isalnum() or c in "-_" for c in fid):
        return 400, {"error": "Choose a folder"}
    try:
        info = reader_drive._get(fid, {"fields": "id,name,mimeType", "supportsAllDrives": "true"})
        files = _list("trashed = false and '%s' in parents" % fid, "id,name,mimeType,size")
    except reader_drive.DriveError as e:
        return (401 if e.connect else 502), {"error": str(e), "connect": e.connect}
    tracks = []
    for f in files:
        ext = os.path.splitext(f.get("name") or "")[1].lower()
        if not ((f.get("mimeType") or "").startswith("audio/") or ext in EXTS):
            continue
        size = int(f["size"]) if str(f.get("size") or "").isdigit() else 0
        if size > TRACK_MAX:
            continue
        tracks.append({"id": f["id"], "name": f.get("name") or "", "n": track_no(f.get("name")), "title": track_title(f.get("name")),
                       "size": size, "ext": ext if ext in EXTS else ".mp3"})
    if not tracks:
        return 400, {"error": "No audio files in this folder"}
    tracks.sort(key=lambda t: (t["n"] is None, t["n"] or 0, t["name"].lower()))
    old = b.get("audio") or {}
    keep = old.get("folder") == fid
    b["audio"] = {"folder": fid, "name": info.get("name") or "", "at": reader.now_ms(), "tracks": tracks,
                  "last": old.get("last", "") if keep else "", "auto": old.get("auto", True), "rate": old.get("rate", 1)}
    _save(b)
    _clear(book_id, keep={t["id"] for t in tracks})
    prefetch(book_id)
    return 200, reader.meta(b)


def settings(book_id, rec):
    """PUT …/audio {last, auto, rate}: the track last played, play on by itself, speed."""
    b = _book(book_id)
    if not b or not (b.get("audio") or {}).get("tracks"):
        return 404, {"error": "No audio on this book"}
    a = b["audio"]
    if "last" in rec and any(t["id"] == rec["last"] for t in a["tracks"]):
        a["last"] = rec["last"]
    if "auto" in rec:
        a["auto"] = bool(rec["auto"])
    if "rate" in rec:
        try:
            a["rate"] = max(0.5, min(2.0, round(float(rec["rate"]), 2)))
        except (TypeError, ValueError):
            pass
    _save(b)
    return 200, reader.audio_info(b)


def _dir(book_id):
    return os.path.join(AUDIO_DIR, book_id)


def _clear(book_id, keep):
    d = _dir(book_id)
    for name in os.listdir(d) if os.path.isdir(d) else []:
        if os.path.splitext(name)[0] not in keep:
            try:
                os.remove(os.path.join(d, name))
            except OSError:
                pass


def _fetch(book_id, t):
    """The track's file on this Mac, taken from Drive once. Returns its path."""
    path = os.path.join(_dir(book_id), t["id"] + t.get("ext", ".mp3"))
    if os.path.isfile(path):
        return path
    data = reader_drive._get(t["id"], {"alt": "media", "supportsAllDrives": "true"}, raw=True, limit=TRACK_MAX)
    os.makedirs(_dir(book_id), mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    return path


def track(book_id, tid):
    """GET …/audio/<track>: (path, content type) or (code, error)."""
    b = _book(book_id)
    t = next((t for t in ((b or {}).get("audio") or {}).get("tracks") or [] if t["id"] == tid), None)
    if not t:
        return 404, {"error": "not found"}
    try:
        return _fetch(book_id, t), EXTS.get(t.get("ext"), "audio/mpeg")
    except reader_drive.DriveError as e:
        return (401 if e.connect else 502), {"error": str(e)}
    except OSError:
        return 500, {"error": "Could not keep the track"}


def prefetch(book_id):
    """Fetch every track in the background, one at a time, so the next one plays without waiting."""
    with _lock:
        if book_id in _busy:
            return
        _busy.add(book_id)

    def run():
        try:
            b = _book(book_id)
            for t in ((b or {}).get("audio") or {}).get("tracks") or []:
                try:
                    _fetch(book_id, t)
                except (reader_drive.DriveError, OSError):
                    time.sleep(2)
        finally:
            with _lock:
                _busy.discard(book_id)

    threading.Thread(target=run, daemon=True).start()


def kept(book_id):
    """How many tracks are already on this Mac."""
    b = _book(book_id)
    ts = ((b or {}).get("audio") or {}).get("tracks") or []
    return sum(1 for t in ts if os.path.isfile(os.path.join(_dir(book_id), t["id"] + t.get("ext", ".mp3"))))
