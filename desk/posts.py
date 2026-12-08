#!/usr/bin/env python3
"""Tatsuki's Desk — Post Studio: photos and a short memo become drafts for each social account.

What it does:
- keeps the photos on this Mac (desk/data/posts/, out of the GitHub copy) and cuts them to each platform's size with
  app/postcrop.swift (Vision finds the people, nothing leaves the Mac),
- asks Claude once for every draft (the memo and the photos are the only things sent), then counts the characters
  itself (X counts Japanese double) and asks again only for the drafts that are too long,
- never posts anything. The page copies the text, saves the pictures and opens each site; the person posts.
"""
import base64
import hashlib
import http.client
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime

import golinks  # go.tany.im short links, one per place a post goes
import lifelog  # the Anthropic key in the keychain and the API settings
import site_news  # the company site's news pages on tany.im
import youtube  # YouTube uploads straight from this Mac
import note_post  # note drafts (note has no public API; only drafts, never published from here)
import utilities  # downloads go through its one-hour file tokens (the Desk window hands those to the browser)

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DESK_POSTS_DIR") or os.path.join(ROOT, "data", "posts")
EXAMPLE = os.path.join(ROOT, "posts_targets.example.json")
TOOL_SOURCE = os.path.join(ROOT, "app", "postcrop.swift")
TOOL = os.environ.get("DESK_POSTCROP") or os.path.expanduser("~/Library/Application Support/TatsukiDesk/postcrop")
MODEL = "claude-opus-5-5"
PHOTO_MAX = 40 * 1024 * 1024
PHOTOS_PER_POST = 10
API_SIDE = 1568
KINDS = ("post", "story", "article", "news", "video")
NAME = re.compile(r"^[0-9a-f]{16}$")
POST_ID = re.compile(r"^p-\d{8}-[0-9a-f]{6}$")
TARGET_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}$")
URL = re.compile(r"https?://[^\s<>\"'）」』】]+")
# where a link can go: in the text, only as "link in profile" (Instagram captions do not make links), as a link sticker
# added by hand (stories), or nowhere
LINK_MODES = ("inline", "bio", "sticker", "none")
LINKS_PER_POST = 3

_lock = threading.RLock()
_build_lock = threading.Lock()
_running = set()


def dp(*parts):
    return os.path.join(DATA, *parts)


def _read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ---------- settings ----------

def settings():
    """The person's targets.json, made from the example the first time. Unknown fields are kept as they are."""
    p = dp("targets.json")
    s = _read(p, None)
    if not isinstance(s, dict) or not isinstance(s.get("targets"), list):
        s = _read(EXAMPLE, {"targets": []})
        s.pop("_note", None)
        _write(p, s)
    return s


def _link_defaults():
    return {t.get("id"): t.get("link") for t in _read(EXAMPLE, {}).get("targets", []) if isinstance(t, dict)}


def targets(only_on=False):
    out = []
    defaults = None
    for t in settings().get("targets", []):
        if isinstance(t, dict) and TARGET_ID.match(str(t.get("id", ""))) and t.get("kind") in KINDS:
            if t.get("link") not in LINK_MODES:  # settings made before links were handled
                defaults = defaults if defaults is not None else _link_defaults()
                t = {**t, "link": defaults.get(t["id"]) or ("sticker" if t["kind"] == "story" else "inline")}
            if not only_on or t.get("on"):
                out.append(t)
    return out


def target(tid):
    return next((t for t in targets() if t["id"] == tid), None)


def save_settings(rec):
    """Only the parts the page edits: which targets are on, and each one's style, tags, limit and name."""
    s = settings()
    by = {t.get("id"): t for t in s.get("targets", []) if isinstance(t, dict)}
    for change in rec.get("targets", []) if isinstance(rec.get("targets"), list) else []:
        t = by.get(change.get("id"))
        if not t:
            continue
        if isinstance(change.get("on"), bool):
            t["on"] = change["on"]
        if change.get("link") in LINK_MODES:
            t["link"] = change["link"]
        if isinstance(change.get("account"), str) and (change["account"] == "" or re.match(r"^((instagram|threads|facebook|x):\d{3,30}|youtube:UC[\w-]{20,30}|linkedin:[\w-]{3,40})$", change["account"])):
            t["account"] = change["account"]
        if isinstance(change.get("slots"), list):
            t["slots"] = [x for x in (clean_slot(v) for v in change["slots"][:14]) if x]
        for key, kind, top in (("style", str, 600), ("name", str, 60), ("fixedTags", str, 200), ("footer", str, 300)):
            if isinstance(change.get(key), kind):
                t[key] = change[key].strip()[:top]
        for key, lo, hi in (("tags", 0, 30), ("limit", 20, 20000)):
            if isinstance(change.get(key), int) and lo <= change[key] <= hi:
                t[key] = change[key]
    for lang in ("ja", "en", "ru"):
        for key in ("voice", "signature"):
            v = (rec.get(key) or {}).get(lang) if isinstance(rec.get(key), dict) else None
            if isinstance(v, str):
                s.setdefault(key, {})[lang] = v.strip()[:1500]
    _write(dp("targets.json"), s)
    return 200, view()


# ---------- counting ----------

def x_length(text):
    """X's weighted length (twitter-text v3): most Latin is 1, Japanese, emoji and the rest are 2, a link is 23."""
    n = 0
    rest = re.sub(r"https?://\S+", lambda m: "\x00", text)
    n += 23 * rest.count("\x00")
    for ch in rest.replace("\x00", ""):
        c = ord(ch)
        n += 1 if (c <= 4351 or 8192 <= c <= 8205 or 8208 <= c <= 8223 or 8242 <= c <= 8247) else 2
    return n


def full_text(t, d):
    """What is posted: the text, then the hashtags (the article and the news keep their own layout)."""
    text = (d.get("text") or "").strip()
    footer = (t.get("footer") or "").strip()  # a line the person always adds, like a link to their own profile
    if footer and t.get("kind") != "story" and footer not in text:
        text += "\n\n" + footer
    tags = [x for x in (d.get("hashtags") or []) if x]
    fixed = [x for x in re.split(r"[\s,]+", t.get("fixedTags") or "") if x.startswith("#")]
    tags = tags + [x for x in fixed if x not in tags]
    if tags and t.get("kind") != "story":
        text += "\n\n" + " ".join(tags)
    return text


def length(t, d):
    s = d.get("overlay", "") if t.get("kind") == "story" else full_text(t, d)
    return x_length(s) if t.get("count") == "x" else len(s)


# ---------- photos ----------

def tool():
    """The Swift helper, built the first time (or again when its source changes). None when this Mac cannot build it."""
    with _build_lock:
        try:
            if os.path.exists(TOOL) and os.path.getmtime(TOOL) >= os.path.getmtime(TOOL_SOURCE):
                return TOOL
            os.makedirs(os.path.dirname(TOOL), exist_ok=True)
            subprocess.run(["swiftc", "-O", TOOL_SOURCE, "-o", TOOL], check=True, capture_output=True, timeout=300)
            return TOOL
        except (OSError, subprocess.SubprocessError):
            return None


def photo_path(name, kind="orig"):
    if not NAME.match(name or ""):
        return None
    p = dp("photos", f"{name}.{'jpg' if kind == 'orig' else 'api.jpg'}")
    return p if os.path.exists(p) else None


PDF_MAX = 50 * 1024 * 1024
VIDEO_MAX = 1024 * 1024 * 1024
DOC_TEXT_MAX = 20000  # characters of a PDF's text that go to Claude
VIDEO_EXT = {"mp4": "mp4", "mov": "mov", "m4v": "m4v"}


def _kind_of(head, filename):
    """What an upload is, by its first bytes (the name only breaks a tie)."""
    if head.startswith(b"%PDF"):
        return "pdf"
    if head[4:8] == b"ftyp" and head[8:12] not in (b"heic", b"heix", b"mif1", b"msf1", b"avif", b"hevc"):
        return "video"
    if head[4:8] in (b"moov", b"mdat", b"wide", b"free") or filename.lower().rsplit(".", 1)[-1] in VIDEO_EXT:
        return "video"
    return "photo"


def add_file(stream, size, filename=""):
    """One upload from the page: a photo, a PDF (its pages become photos, its text goes to the drafts) or a video.
    It is written to disk as it comes, so a long video never sits in memory."""
    if size <= 0 or size > VIDEO_MAX:
        return 413, {"error": "A file can be up to 1 GB"}
    os.makedirs(dp("in"), exist_ok=True)
    h = hashlib.sha256()
    with tempfile.NamedTemporaryFile(dir=dp("in"), delete=False) as f:
        tmp = f.name
        left = size
        while left > 0:
            chunk = stream.read(min(left, 1024 * 1024))
            if not chunk:
                break
            h.update(chunk)
            f.write(chunk)
            left -= len(chunk)
    try:
        if left > 0:
            return 400, {"error": "The upload stopped part way. Try again"}
        with open(tmp, "rb") as f:
            head = f.read(16)
        kind = _kind_of(head, filename)
        name = h.hexdigest()[:16]
        if kind == "pdf":
            return add_pdf(tmp, name, filename)
        if kind == "video":
            return add_video(tmp, name, filename)
        if size > PHOTO_MAX:
            return 413, {"error": "A photo can be up to 40 MB"}
        return _add_photo_file(tmp, name)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def add_photo(stream, size):
    return add_file(stream, size)


def _add_photo_file(path, name):
    """A photo already on disk: kept as a JPEG under its hash (HEIC and others converted), with a smaller copy for Claude."""
    final = dp("photos", f"{name}.jpg")
    os.makedirs(dp("photos"), exist_ok=True)
    if not os.path.exists(final):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out.jpg")
            # sips applies the camera rotation and reads HEIC; the copy for Claude is smaller
            r = subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "92", path, "--out", out], capture_output=True, timeout=120)
            if r.returncode or not os.path.exists(out):
                return 415, {"error": "This file is not a photo, PDF or video this Mac can read"}
            shutil.move(out, final)
        subprocess.run(["sips", "-Z", str(API_SIDE), "-s", "formatOptions", "85", final, "--out", dp("photos", f"{name}.api.jpg")], capture_output=True, timeout=120)
    meta = _read(dp("photos", f"{name}.json"), None)
    if not meta:
        meta = {"x": 0.5, "y": 0.45}
        helper = tool()
        if helper:
            r = subprocess.run([helper, "focus", final], capture_output=True, text=True, timeout=60)
            try:
                meta = {k: v for k, v in json.loads(r.stdout).items() if k in ("w", "h", "x", "y", "cam")}
            except ValueError:
                pass
        _write(dp("photos", f"{name}.json"), meta)
    return 200, {"kind": "photo", "id": name, **meta}


def _clean_name(filename, fallback):
    n = os.path.basename(str(filename or "")).strip()
    n = re.sub(r"[\x00-\x1f/\\]", "", n)[:120]
    return n or fallback


def add_pdf(path, name, filename=""):
    """A PDF: kept as it is (note and the company site can take it whole), each page (10 at most) becomes a photo,
    and its text is kept for the drafts."""
    if os.path.getsize(path) > PDF_MAX:
        return 413, {"error": "A PDF can be up to 50 MB"}
    helper = tool()
    if not helper:
        return 500, {"error": "The picture helper could not be built on this Mac"}
    os.makedirs(dp("docs"), exist_ok=True)
    keep = dp("docs", f"{name}.pdf")
    if not os.path.exists(keep):
        shutil.copyfile(path, keep)
    info = _read(dp("docs", f"{name}.json"), None)
    if not info:
        with tempfile.TemporaryDirectory() as out:
            r = subprocess.run([helper, "pdf", keep, out, str(PHOTOS_PER_POST)], capture_output=True, text=True, timeout=300)
            if r.returncode == 5:
                return 415, {"error": "This PDF is locked with a password. Save an unlocked copy and add that"}
            if r.returncode:
                return 415, {"error": "This PDF could not be read"}
            try:
                got = json.loads(r.stdout)
            except ValueError:
                return 415, {"error": "This PDF could not be read"}
            pages = []
            for i in range(got.get("pages", 0)):
                pg = os.path.join(out, f"page-{i}.jpg")
                with open(pg, "rb") as f:
                    pname = hashlib.sha256(f.read()).hexdigest()[:16]
                code, meta = _add_photo_file(pg, pname)
                if code == 200:
                    pages.append(meta)
            text = ""
            try:
                with open(os.path.join(out, "text.txt"), encoding="utf-8") as f:
                    text = f.read()
            except OSError:
                pass
        text = re.sub(r"[ \t]+\n", "\n", re.sub(r"\n{3,}", "\n\n", text)).strip()
        with open(dp("docs", f"{name}.txt"), "w", encoding="utf-8") as f:
            f.write(text)
        info = {"pages": pages, "total": got.get("total", len(pages)), "chars": len(text)}
        _write(dp("docs", f"{name}.json"), info)
    return 200, {"kind": "pdf", "id": name, "name": _clean_name(filename, "document.pdf"), **info}


def doc_path(name, ext="pdf"):
    if not NAME.match(name or ""):
        return None
    p = dp("docs", f"{name}.{ext}")
    return p if os.path.exists(p) else None


def doc_text(name):
    p = doc_path(name, "txt")
    if not p:
        return ""
    with open(p, encoding="utf-8") as f:
        return f.read()


def add_video(path, name, filename=""):
    """A video: kept as it is; four frames go to Claude for the drafts, and the first one's focus places the frame."""
    helper = tool()
    if not helper:
        return 500, {"error": "The picture helper could not be built on this Mac"}
    ext = VIDEO_EXT.get(str(filename).lower().rsplit(".", 1)[-1], "mp4")
    os.makedirs(dp("videos"), exist_ok=True)
    info = _read(dp("videos", f"{name}.json"), None)
    if not info:
        keep = dp("videos", f"{name}.{ext}")
        if not os.path.exists(keep):
            shutil.copyfile(path, keep)
        r = subprocess.run([helper, "video-info", keep], capture_output=True, text=True, timeout=120)
        try:
            vi = json.loads(r.stdout)
        except ValueError:
            os.remove(keep)
            return 415, {"error": "This video could not be read. MP4 and MOV work"}
        frames = []
        with tempfile.TemporaryDirectory() as out:
            r = subprocess.run([helper, "video-frames", keep, out, "4"], capture_output=True, timeout=300)
            for i in range(4):
                fp = os.path.join(out, f"frame-{i}.jpg")
                if os.path.exists(fp):
                    code, meta = _add_photo_file(fp, f"{name[:12]}f{i:03d}")
                    if code == 200:
                        frames.append(meta["id"])
        first = _read(dp("photos", f"{frames[0]}.json"), {}) if frames else {}
        info = {"file": f"{name}.{ext}", "w": vi["w"], "h": vi["h"], "sec": vi["sec"], "frames": frames,
                "x": first.get("x", 0.5), "y": first.get("y", 0.45), "mb": round(os.path.getsize(keep) / 1048576, 1)}
        _write(dp("videos", f"{name}.json"), info)
    return 200, {"kind": "video", "id": name, "name": _clean_name(filename, "video"), **info}


def video_path(name):
    if not NAME.match(name or ""):
        return None
    info = _read(dp("videos", f"{name}.json"), None)
    p = info and dp("videos", info["file"])
    return p if p and os.path.exists(p) else None


# ---------- video ----------

def uses_video(post, t):
    """A post with a video sends the video to every place that can show one; note and the site keep the pictures."""
    return bool(post.get("video")) and bool(t) and t["kind"] in ("post", "story", "video")


def video_size(post, t):
    """Stories and Instagram (Reels) are 9:16. Elsewhere the video keeps its own shape, at most 1920 on the long side."""
    v = post["video"]
    if t["kind"] == "story" or t["id"].startswith("ig-") or t["id"] == "yt-short":
        return 1080, 1920
    w, h = v.get("w") or 1080, v.get("h") or 1920
    k = min(1.0, 1920 / max(w, h))
    return int(w * k) // 2 * 2, int(h * k) // 2 * 2


def video_frame(post_id, tid):
    """The first frame cut the way the video will be cut, for the card."""
    post = get(post_id)
    t = target(tid)
    if not post or not uses_video(post, t):
        return None
    v = post["video"]
    src = photo_path((v.get("frames") or [""])[0])
    helper = tool()
    if not src or not helper:
        return None
    w, h = video_size(post, t)
    out = dp("out", post_id, f"{tid}-vf-{w}x{h}-{v.get('x')}-{v.get('y')}.jpg")
    if not os.path.exists(out):
        os.makedirs(os.path.dirname(out), exist_ok=True)
        subprocess.run([helper, "crop", src, out, str(w), str(h), str(v.get("x", 0.5)), str(v.get("y", 0.45))], capture_output=True, timeout=120)
    return out if os.path.exists(out) else None


_video_locks = {}


def video_file(post_id, tid):
    """The video for one place: cut to its shape, H.264 with sound. Made once and kept (the same cut is shared)."""
    post = get(post_id)
    t = target(tid)
    if not post or not uses_video(post, t):
        return None
    v = post["video"]
    src = video_path(v["id"])
    helper = tool()
    if not src or not helper:
        return None
    w, h = video_size(post, t)
    most = 60 if t["kind"] == "story" else 0
    out = dp("out", post_id, f"video-{w}x{h}-{v.get('x')}-{v.get('y')}-{most}.mp4")
    lock = _video_locks.setdefault(out, threading.Lock())
    with lock:
        if not os.path.exists(out):
            os.makedirs(os.path.dirname(out), exist_ok=True)
            tmp = out + ".part.mp4"
            r = subprocess.run([helper, "video-crop", src, tmp, str(w), str(h), str(v.get("x", 0.5)), str(v.get("y", 0.45))] + ([str(most)] if most else []),
                               capture_output=True, timeout=3600)
            if r.returncode or not os.path.exists(tmp):
                return None
            os.replace(tmp, out)
    return out


def save_video(post_id, tid):
    p = video_file(post_id, tid)
    t = target(tid)
    if not p:
        return 500, {"error": "The video could not be made"}
    w, h = video_size(get(post_id), t)
    name = f"{datetime.now():%Y-%m-%d} {t['name']} ({w}x{h}).mp4"
    return 200, {"file": utilities._token({"path": p, "name": name, "ctype": "video/mp4"})}


def camera(photo_id):
    """True for a camera photo (the file names its camera), checked once (older photos the first time they are shown)."""
    meta = _read(dp("photos", f"{photo_id}.json"), {})
    if "cam" not in meta:
        helper, src = tool(), photo_path(photo_id)
        if not helper or not src:
            return True
        try:
            r = subprocess.run([helper, "focus", src], capture_output=True, text=True, timeout=60)
            meta["cam"] = bool(json.loads(r.stdout).get("cam"))
        except (ValueError, OSError, subprocess.SubprocessError):
            return True
        meta.pop("t", None)
        _write(dp("photos", f"{photo_id}.json"), meta)
    return meta["cam"]


# the shapes each place accepts through its publishing tools, the first is the suggested one, and how many pictures it takes
# (checked 2026-11-15 against the publishers' guides; Instagram's app takes 3:4 too, but its publishing API stops at 4:5)
RATIOS = {"4:5": [1080, 1350], "1:1": [1080, 1080], "1.91:1": [1200, 628], "16:9": [1600, 900], "3:4": [1080, 1440], "9:16": [1080, 1920]}


def shapes(t):
    """(the ratios this place accepts, best first; how many pictures it takes). targets.json may set ratios and maxPhotos."""
    if t.get("ratios"):
        rs = [r for r in t["ratios"] if r in RATIOS]
    elif t["kind"] in ("story", "video"):
        rs = ["9:16"]
    elif t["id"] == "x":
        rs = ["16:9", "1:1", "3:4"]
    elif t["id"] == "linkedin":
        rs = ["1:1", "4:5", "1.91:1"]
    elif t["kind"] in ("article", "news") and t["id"] != "reddit":
        rs = []  # the header picture has one size
    else:
        rs = ["4:5", "1:1", "1.91:1"]
    most = t.get("maxPhotos") or {"x": 4, "linkedin": 9}.get(t["id"], PHOTOS_PER_POST)
    return rs, most


def frame(post, t):
    """The picture size for this place: the ratio the person chose, else the place's own size."""
    r = (post.get("ratio") or {}).get(t["id"])
    rs, _ = shapes(t)
    return RATIOS[r] if r in rs else (t.get("size") or [1080, 1350])


def used(post, tid):
    """Which photos (their numbers in the post) go to this place: the ones not left out, up to what it takes."""
    t = target(tid)
    out = [n for n, ph in enumerate(post.get("photos") or []) if ph["id"] not in ((post.get("skip") or {}).get(tid) or [])]
    return out[: shapes(t)[1]] if t else out


def whole(post, tid, n):
    """True: the whole picture sits in the frame (nothing cut). The person's choice on the card, else camera photos
    fill the frame and everything else (slides, screenshots, PDF pages) is whole, so no words are cut."""
    ph = post["photos"][n]
    if (post.get("crop") or {}).get(f"{tid}/{ph['id']}"):
        return False
    v = (post.get("fit") or {}).get(f"{tid}/{ph['id']}")
    if isinstance(v, bool):
        return v
    return not camera(ph["id"])


def image(post_id, tid, n):
    """The picture for one target: cut around the photo's focus, at the target's size. Made once per focus and line."""
    post = get(post_id)
    t = target(tid)
    if not post or not t or not (0 <= n < len(post["photos"])):
        return None
    ph = post["photos"][n]
    src = photo_path(ph["id"])
    helper = tool()
    if not src or not helper:
        return None
    d = (post.get("drafts") or {}).get(tid) or {}
    words = (d.get("overlay") or "").strip() if t["kind"] == "story" and n == 0 and post.get("textOn", {}).get(tid, True) else ""
    w, h = frame(post, t)
    fit = whole(post, tid, n)
    box = (post.get("crop") or {}).get(f"{tid}/{ph['id']}")
    rot, light = ph.get("rot") or 0, ph.get("light") or [0, 1]
    key = hashlib.sha1(json.dumps([ph["id"], ph.get("x"), ph.get("y"), w, h, words, fit, box, rot, light]).encode()).hexdigest()[:12]
    out = dp("out", post_id, f"{tid}-{n}-{key}.jpg")
    if not os.path.exists(out):
        os.makedirs(os.path.dirname(out), exist_ok=True)
        for old in os.listdir(os.path.dirname(out)):
            if old.startswith(f"{tid}-{n}-"):
                os.remove(dp("out", post_id, old))
        args = [helper, "crop", src, out, str(w), str(h), str(ph.get("x", 0.5)), str(ph.get("y", 0.45))] + [words, "fit" if fit else "fill", f"rot={rot}", "light=%s,%s" % tuple(light)] + (["box=" + ",".join(str(v) for v in box)] if box else [])
        r = subprocess.run(args, capture_output=True, timeout=120)
        if r.returncode or not os.path.exists(out):
            return None
    return out


def source(post_id, n):
    """The whole photo as the crop box sees it: turned and lightened like the pictures, at most 1600 px."""
    post = get(post_id)
    if not post or not (0 <= n < len(post["photos"])):
        return None
    ph = post["photos"][n]
    src, helper = photo_path(ph["id"]), tool()
    if not src or not helper:
        return None
    rot, light = ph.get("rot") or 0, ph.get("light") or [0, 1]
    key = hashlib.sha1(json.dumps([ph["id"], rot, light]).encode()).hexdigest()[:12]
    out = dp("out", post_id, f"src-{n}-{key}.jpg")
    if not os.path.exists(out):
        os.makedirs(os.path.dirname(out), exist_ok=True)
        for old in os.listdir(os.path.dirname(out)):
            if old.startswith(f"src-{n}-"):
                os.remove(dp("out", post_id, old))
        r = subprocess.run([helper, "source", src, out, f"rot={rot}", "light=%s,%s" % tuple(light)], capture_output=True, timeout=120)
        if r.returncode or not os.path.exists(out):
            return None
    return out


def save_image(post_id, tid, n):
    p = image(post_id, tid, n)
    t = target(tid)
    if not p or not t:
        return 404, {"error": "The picture could not be made"}
    with open(p, "rb") as f:
        data = f.read()
    w, h = frame(get(post_id), t)
    name = f"{datetime.now():%Y-%m-%d} {t['name']} {n + 1} ({w}x{h}).jpg"
    return 200, {"file": utilities._token({"data": data, "name": name, "ctype": "image/jpeg"})}


# ---------- the company site (tany.im/news/) ----------

def _news(post):
    t = next((target(x) for x in post["targets"] if (target(x) or {}).get("kind") == "news"), None)
    d = t and (post.get("drafts") or {}).get(t["id"])
    return t, d


def news_preview(post_id):
    """The article page as it will look, for the page's preview (the site's style comes from tany.im)."""
    post = get(post_id)
    t, d = _news(post or {"targets": []})
    if not d:
        return None
    site = post.get("site") or {}
    pics = [f"/api/posts/{post_id}/img/{t['id']}/{n}.jpg" for n in used(post, t["id"])]
    doc = (post.get("docs") or [None])[0]
    date = datetime.fromtimestamp((site.get("at") or time.time() * 1000) / 1000).strftime("%Y-%m-%d")
    return site_news.page(d.get("title") or "お知らせ", date, site.get("tag") or site_news.TAGS[0], d.get("text") or "", pics,
                          ("#", "PDF を読む") if doc else None, preview=True)


def _publish_now(post_id):
    post = get(post_id)
    t, d = _news(post)
    site = post.get("site") or {}
    try:
        pics = []
        for n in used(post, t["id"]):
            p = image(post_id, t["id"], n)
            if p:
                pics.append(p)
        doc = (post.get("docs") or [None])[0]
        pdf = (doc_path(doc["id"]), doc["name"]) if doc and doc_path(doc["id"]) else None
        date = datetime.now().strftime("%Y-%m-%d")
        url, err = site_news.publish(site["slug"], d.get("title") or "お知らせ", date, site.get("tag"), d.get("text") or "", pics, pdf)
    except Exception as e:  # the page shows the reason; nothing half-made stays hidden
        url, err = "", str(e) if isinstance(e, RuntimeError) else "Something went wrong while publishing"
    with _lock:
        post = get(post_id)
        post["site"] = {**post.get("site", {}), "status": "failed" if err else "live", "url": url, "error": err, "done": int(time.time() * 1000)}
        if not err:
            post.setdefault("posted", {})[t["id"]] = True
        _save(post)


def news_publish(post_id, rec):
    """The person pressed Publish (now or at a time) on the company-site card."""
    post = get(post_id)
    if not post:
        return 404, {"error": "not found"}
    t, d = _news(post)
    if not d:
        return 400, {"error": "There is no news draft yet"}
    if not site_news.ready():
        return 500, {"error": "The site's files are not on this Mac (desk/data/tany/site)"}
    if not (d.get("title") or "").strip():
        return 400, {"error": "Give the news a title first"}
    site = post.get("site") or {}
    if site.get("status") in ("publishing",):
        return 409, {"error": "Publishing now. Wait a moment"}
    tag = rec.get("tag") if rec.get("tag") in site_news.TAGS else site.get("tag") or site_news.TAGS[0]
    slug = site.get("slug") or site_news.new_slug(datetime.now().strftime("%Y-%m-%d"))
    now = int(time.time() * 1000)
    if rec.get("when") == "at":
        at = int(rec.get("at") or 0)
        if at < now - 60000:
            return 400, {"error": "Choose a time in the future"}
        status = "scheduled"
    else:
        at, status = now, "publishing"
    with _lock:
        post = get(post_id)
        post["site"] = {**site, "slug": slug, "tag": tag, "status": status, "at": at, "error": ""}
        _save(post)
    if status == "publishing":
        threading.Thread(target=_publish_now, args=(post_id,), daemon=True).start()
    return 200, public(get(post_id))


def news_unpublish(post_id):
    post = get(post_id)
    site = (post or {}).get("site") or {}
    if not site.get("slug"):
        return 404, {"error": "not found"}
    if site.get("status") == "scheduled":
        err = ""
    else:
        err = site_news.unpublish(site["slug"])
    with _lock:
        post = get(post_id)
        post["site"] = {**site, "status": "failed" if err else "off", "error": err, "url": ""}
        t, _ = _news(post)
        if t and not err:
            post.setdefault("posted", {}).pop(t["id"], None)
        _save(post)
    return 200, public(get(post_id))


def watch():
    """Every minute (Desk's own server only): scheduled company-site news whose time has come. The Mac must be awake."""
    while True:
        time.sleep(60)
        try:
            now = time.time() * 1000
            for p in list(_all().values()):
                site = p.get("site") or {}
                if not p.get("deleted") and site.get("status") == "scheduled" and site.get("at", 0) <= now:
                    with _lock:
                        q = get(p["id"])
                        q["site"]["status"] = "publishing"
                        _save(q)
                    _publish_now(p["id"])
        except Exception:
            pass


def save_doc(post_id, doc_id):
    """The PDF as it was given, for the places that take a PDF whole (note, the company site)."""
    post = get(post_id)
    d = next((x for x in (post or {}).get("docs") or [] if x["id"] == doc_id), None)
    p = d and doc_path(doc_id)
    if not p:
        return 404, {"error": "not found"}
    name = d["name"] if d["name"].lower().endswith(".pdf") else d["name"] + ".pdf"
    return 200, {"file": utilities._token({"path": p, "name": name, "ctype": "application/pdf"})}


# ---------- drafts ----------

SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["drafts", "namesLeftOut"],
    "properties": {
        "drafts": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["target", "title", "text", "overlay", "hashtags"],
            "properties": {"target": {"type": "string"}, "title": {"type": "string"}, "text": {"type": "string"},
                           "overlay": {"type": "string"}, "hashtags": {"type": "array", "items": {"type": "string"}}}}},
        "namesLeftOut": {"type": "array", "items": {"type": "string"}},
    },
}


def system_prompt(s):
    voice = s.get("voice") or {}
    sig = {k: v for k, v in (s.get("signature") or {}).items() if v}
    return "\n".join([
        "You write social media drafts for one person from their own memo and photos. They review and post every draft themselves.",
        "Rules:",
        "- Use only what the memo says and what the photos plainly show. Never add numbers, awards, names of events or claims that are not there.",
        "- Write each draft directly in its language, as the person would write it. Do not translate one draft from another.",
        "- No hype words (revolutionary, amazing, must, guaranteed, 革命的, 圧倒的, 必ず, 絶対). No pressure on the reader.",
        "- Do not write other people's full names. Refer to them by role (a professor, a friend). List any name you left out in namesLeftOut.",
        "- Hashtags go only in the hashtags list, each starting with #, never inside text. Keep within each target's tag count.",
        "- For a story, put one short line in overlay (it is written on the picture) and leave text empty.",
        "- For an article or news item, give a title and write text in Markdown. Do not repeat the title as a heading at the top of text.",
        "- For a YouTube video (kind video), give a title of at most 70 characters and the description in text. No Markdown.",
        "- Keep every draft within its limit. For X the limit is weighted: Japanese characters count 2.",
        "The person's voice by language:",
        *[f"- {lang}: {v}" for lang, v in voice.items() if v],
        *(["Signature lines to end posts with, when they fit the target (never in stories):", *[f"- {k}: {v}" for k, v in sig.items()]] if sig else []),
    ])


LINK_RULES = {
    "inline": "Put the link(s) in text exactly as given, once, where they read naturally.",
    "bio": "Write no URL: links in this caption cannot be tapped. If the link matters, say in the target's language that it is in the profile.",
    "sticker": "Write no URL: the person adds a link sticker by hand. The overlay may invite people to tap the link.",
    "none": "Write no URL.",
}


def target_lines(ts, per=None):
    """per: {target: [its links]}. Each place has its own short link, so the line says which one to use."""
    per = per or {}
    def link(t):
        mine = per.get(t["id"]) or []
        if not mine:
            return " Write no URL."
        return f" Link: {LINK_RULES[t.get('link', 'inline')]}" + (f" This target's link(s): {' '.join(mine)}" if t.get("link") == "inline" else "")
    return "\n".join(
        f"- target \"{t['id']}\" ({t['name']}): language {t['lang']}, kind {t['kind']}, limit {t['limit']}"
        f"{' weighted' if t.get('count') == 'x' else ''} characters including hashtags and links, hashtags {t.get('tags', 0)}. {t.get('style', '')}"
        + link(t) for t in ts)


def short_links(post_id, ts):
    """{target: [links to use]}: the go.tany.im ones, made once per post and kept; the originals when that fails."""
    post = get(post_id)
    links = post.get("links") or []
    if not links:
        return {}
    have = post.get("short") or {}
    need = [t["id"] for t in ts if t["id"] not in have or any(u not in have[t["id"]] for u in links)]
    if need:
        try:
            made = golinks.for_post(post_id, links, need)
            with _lock:
                post = get(post_id)
                post.setdefault("short", {}).update(made)
                post["shortError"] = ""
                _save(post)
            have = post["short"]
        except RuntimeError as e:
            with _lock:
                post = get(post_id)
                post["shortError"] = str(e)
                _save(post)
    return {t["id"]: [have.get(t["id"], {}).get(u, u) for u in links] for t in ts}


def fix_links(t, text, links):
    """The links follow the target's rule whatever came back: no made-up URLs, none where they cannot be tapped,
    and every given link once where they can."""
    keep = t.get("link") == "inline"
    text = URL.sub(lambda m: m.group(0) if keep and m.group(0).rstrip(".,!?、。") in links else "", text)
    text = re.sub(r"[ \t]+\n", "\n", re.sub(r"\n{3,}", "\n\n", re.sub(r"(?<=\S)[ \t]{2,}", " ", text))).strip()
    if keep:
        missing = [u for u in links if u not in text]
        if missing:
            text = (text + "\n\n" + "\n".join(missing)).strip()
    return text


def call(content, max_tokens=16000):
    key = lifelog.api_key()
    if not key:
        raise RuntimeError("No Anthropic API key is registered on this Mac")
    s = settings()
    body = {"model": s.get("model") or MODEL, "max_tokens": max_tokens, "system": system_prompt(s),
            "output_config": {"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
            "messages": [{"role": "user", "content": content}]}
    headers = {"x-api-key": key, "anthropic-version": lifelog.API_VERSION, "content-type": "application/json", "user-agent": "tatsuki-desk"}
    if body["model"].startswith(("claude-opus", "claude-sonnet")):
        body["fallbacks"] = "default"
        headers["anthropic-beta"] = lifelog.FALLBACK_BETA
    req = urllib.request.Request(lifelog.API, data=json.dumps(body).encode(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise RuntimeError("Anthropic did not accept the API key") from None
        raise RuntimeError(f"Anthropic returned an error ({e.code}). Try again in a moment") from None
    except (http.client.HTTPException, OSError, ValueError):
        raise RuntimeError("Could not reach Anthropic. Check the connection and try again") from None
    if res.get("stop_reason") == "refusal":
        raise RuntimeError("Claude declined to write these drafts")
    text = next((b.get("text") for b in res.get("content", []) if b.get("type") == "text"), None)
    try:
        out = json.loads(text)
    except (TypeError, ValueError):
        raise RuntimeError("The drafts came back unreadable. Try again") from None
    u = res.get("usage") or {}
    return out, {"input": u.get("input_tokens", 0), "output": u.get("output_tokens", 0)}


def photo_blocks(post):
    blocks = []
    ids = [ph["id"] for ph in post["photos"]] + list((post.get("video") or {}).get("frames") or [])
    for pid in ids:
        p = photo_path(pid, "api") or photo_path(pid)
        if p:
            with open(p, "rb") as f:
                blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(f.read()).decode()}})
    return blocks


def clean_draft(t, d, links=()):
    tags = []
    for x in d.get("hashtags") or []:
        x = "#" + re.sub(r"[\s#]+", "", str(x))
        if len(x) > 1 and x not in tags:
            tags.append(x[:60])
    out = {"title": str(d.get("title") or "").strip()[:100 if t["kind"] == "video" else 200], "text": str(d.get("text") or "").strip(),
           "overlay": str(d.get("overlay") or "").strip()[:200], "hashtags": tags[: t.get("tags", 0)]}
    if t["kind"] == "story":
        out["text"] = ""
    out["text"] = fix_links(t, out["text"], links)
    out["overlay"] = fix_links({"link": "none"}, out["overlay"], links)
    out["length"] = length(t, out)
    return out


def _from_first(post, ts):
    """The person read and kept the first place's draft: the others are made from it, not from the memo alone."""
    fid = post.get("first")
    d = (post.get("drafts") or {}).get(fid) if fid else None
    t = target(fid) if fid else None
    if not d or not t or any(x["id"] == fid for x in ts):
        return ""
    return (f"The person already approved this draft for \"{t['name']}\". Make the other drafts from it: keep what it says, "
            "the order of its points and its voice; change only what each place needs (length, language, hashtags, links, line breaks).\n"
            f"<approved>\n{full_text(t, d)}\n</approved>\n")


def rest_from_first(post_id, rec):
    """'Make the others from this': every place except the first one, from its approved draft."""
    post = get(post_id)
    if not post:
        return 404, {"error": "not found"}
    fid = post.get("first")
    if not fid or not (post.get("drafts") or {}).get(fid):
        return 400, {"error": "Write the first one before the others"}
    if post_id in _running:
        return 409, {"error": "Still writing. Wait a moment"}
    rest = [x for x in post["targets"] if x != fid]
    if not rest:
        return 400, {"error": "There is no other place in this post"}
    post["stage"], post["regen"] = "rest", "*"
    _save(post)
    _start(post_id, rest, str(rec.get("hint") or "")[:1000])
    return 200, public(post)


def _current_for_hint(post, ts):
    """With a change request, the drafts as they are now: only what was asked changes, the rest stays word for word."""
    rows = []
    for t in ts:
        d = (post.get("drafts") or {}).get(t["id"])
        if d:
            now = d.get("overlay") if t["kind"] == "story" else full_text(t, d)
            rows.append(f"- target \"{t['id']}\":\n{now}")
    if not rows:
        return ""
    return ("The drafts as they are now. Change only what the person asked for and keep everything else exactly as it is "
            "(same words, same order, same hashtags):\n" + "\n".join(rows) + "\n")


def write_drafts(post_id, only=None, hint=""):
    """Runs in the background. Every chosen target in one request; then only the long ones again, twice at most."""
    try:
        post = get(post_id)
        only_ids = {only} if isinstance(only, str) else set(only or [])
        ts = [t for t in (target(x) for x in post["targets"]) if t and (not only_ids or t["id"] in only_ids)]
        when = datetime.fromtimestamp(post["createdAt"] / 1000).strftime("%Y-%m-%d")
        n = len(post["photos"])
        seen = "There is 1 photo above." if n == 1 else f"There are {n} photos above." if n else "There is no photo."
        vid = post.get("video")
        if vid:
            seen += (f" After them come {len(vid.get('frames') or [])} frames from the person's video ({round(vid.get('sec') or 0)} seconds), "
                     "which is posted as the video itself: write about what the video shows.")
        for doc in post.get("docs") or []:
            text = doc_text(doc["id"])[:DOC_TEXT_MAX]
            if text:
                seen += (f"\n\nThe person's PDF \"{doc['name']}\" ({doc.get('total', 0)} pages; its pages may also be among the pictures). "
                         f"Its text, as material only (use what it says, add nothing):\n<pdf>\n{text}\n</pdf>")
        links = post.get("links") or []
        per = short_links(post_id, ts)
        ask = (f"Date: {when}.\nThe person's memo:\n{post['memo']}\n\n{seen}\n"
               + (f"Link(s) to share (you cannot open them; the memo says what they are): {' '.join(links)}. Each target has its own short version of it, listed on its line; use that one.\n" if links else "")
               + (f"What the person wants changed this time: {hint}\n" if hint else "")
               + (_current_for_hint(post, ts) if hint else "")
               + _from_first(post, ts)
               + "Write one draft for each of these targets:\n" + target_lines(ts, per))
        out, use = call(photo_blocks(post) + [{"type": "text", "text": ask}])
        got = {d.get("target"): d for d in out.get("drafts", []) if isinstance(d, dict)}
        drafts = {t["id"]: clean_draft(t, got.get(t["id"]) or {}, per.get(t["id"], [])) for t in ts}
        for _ in range(2):
            long = [t for t in ts if drafts[t["id"]]["length"] > t["limit"]]
            if not long:
                break
            again = "These drafts are too long. Rewrite each one shorter, keeping the meaning:\n" + "\n".join(
                f"- target \"{t['id']}\": now {drafts[t['id']]['length']}, limit {t['limit']}"
                f"{' weighted (Japanese counts 2)' if t.get('count') == 'x' else ''}.\nCurrent text:\n{full_text(t, drafts[t['id']]) if t['kind'] != 'story' else drafts[t['id']]['overlay']}"
                for t in long) + "\n\nTargets:\n" + target_lines(long, per)
            more, u2 = call([{"type": "text", "text": f"The person's memo:\n{post['memo']}\n\n{again}"}], max_tokens=8000)
            use = {k: use[k] + u2[k] for k in use}
            for d in more.get("drafts", []):
                t = target(d.get("target"))
                if t and t in long:
                    drafts[t["id"]] = clean_draft(t, d, per.get(t["id"], []))
        with _lock:
            post = get(post_id)
            for tid, d in drafts.items():
                post.setdefault("drafts", {})[tid] = {**d, "at": int(time.time() * 1000)}
            post["namesLeftOut"] = sorted(set((post.get("namesLeftOut") or []) + [str(x)[:60] for x in out.get("namesLeftOut", [])]))[:10]
            post["status"], post["error"] = "ready", ""
            post["regen"] = None
            post.setdefault("usage", []).append({**use, "at": int(time.time() * 1000)})
            _save(post)
    except Exception as e:  # anything goes back to the page as a sentence, and the drafts already made stay
        with _lock:
            post = get(post_id)
            if post:
                post["status"] = "ready" if post.get("drafts") else "error"
                post["error"] = str(e) if isinstance(e, RuntimeError) else "Something went wrong while writing. Try again"
                post["regen"] = None
                _save(post)
    finally:
        _running.discard(post_id)


def _start(post_id, only=None, hint=""):
    if post_id in _running:
        return
    _running.add(post_id)
    threading.Thread(target=write_drafts, args=(post_id, only, hint), daemon=True).start()



# ---------- automatic posting ----------

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
POSTABLE = {"instagram": ("post", "story"), "threads": ("post",), "facebook": ("post", "story"), "youtube": ("video",),
            "linkedin": ("post",), "x": ("post",)}


def clean_slot(v):
    """One routine slot: {days: "daily" or "mon,fri", time: "HH:MM", tz: an IANA zone}. None when it is not one."""
    from zoneinfo import ZoneInfo
    if not isinstance(v, dict):
        return None
    days = str(v.get("days") or "daily").lower().replace(" ", "")
    if days != "daily" and not all(d in DAYS for d in days.split(",") if d):
        return None
    if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", str(v.get("time") or "")):
        return None
    try:
        ZoneInfo(str(v.get("tz") or "Asia/Tokyo"))
    except Exception:
        return None
    return {"days": days, "time": v["time"], "tz": str(v.get("tz") or "Asia/Tokyo")}


def next_slot(t, taken, after=None):
    """The next routine time for this target that has no post yet (milliseconds), or None when it has no routine."""
    from datetime import timedelta
    from zoneinfo import ZoneInfo
    after = after or time.time() + 120
    best = None
    for sl in t.get("slots") or []:
        z = ZoneInfo(sl["tz"])
        hh, mm = map(int, sl["time"].split(":"))
        start = datetime.fromtimestamp(after, z)
        for i in range(0, 60):
            d = (start + timedelta(days=i)).replace(hour=hh, minute=mm, second=0, microsecond=0)
            if d.timestamp() < after:
                continue
            if sl["days"] != "daily" and DAYS[d.weekday()] not in sl["days"].split(","):
                continue
            ms = int(d.timestamp() * 1000)
            if any(abs(ms - x) < 60000 for x in taken):
                continue
            best = ms if best is None or ms < best else best
            break
    return best


def schedule(days=7):
    """The Buffer-like queue (#queue): what goes out, when and where, the routine times still empty (next `days` days),
    each place's account, and the drafts ready to drop into an empty time."""
    days = max(1, min(int(days or 7), 28))
    now = int(time.time() * 1000)
    items = golinks.queue_list()
    ts = {t["id"]: t for t in targets()}
    posts_all = {k: v for k, v in _all().items() if not v.get("deleted")}
    thumb = lambda pid: ((posts_all.get(pid) or {}).get("photos") or [{}])[0].get("id", "")
    out = []
    for q in items:
        st = q.get("status")
        if st == "cancelled":
            continue
        if st not in ("waiting", "sending", "processing") and now - int(q.get("done") or q.get("at") or 0) > 3 * 864e5:
            continue
        t = ts.get(q.get("target")) or {}
        out.append({"kind": "post", "id": q.get("id"), "at": q.get("at"), "status": st, "target": q.get("target"),
                    "name": t.get("name") or q.get("target"), "post": q.get("post"), "text": (q.get("text") or "")[:600],
                    "media": len(q.get("media") or []), "thumb": thumb(q.get("post")), "link": q.get("link") or "",
                    "error": q.get("error") or ""})
    end = time.time() + days * 86400
    for tid, t in ts.items():
        if not t.get("slots") or not can_post(t):
            continue
        taken = [q["at"] for q in items if q.get("target") == tid and q.get("status") in ("waiting", "sending", "processing", "posted")]
        after = time.time() + 120
        while True:
            ms = next_slot(t, taken, after)
            if not ms or ms / 1000 > end:
                break
            out.append({"kind": "empty", "at": ms, "target": tid, "name": t.get("name") or tid})
            taken.append(ms)
            after = ms / 1000 + 60
    out.sort(key=lambda x: x["at"] or 0)
    places = [{"id": tid, "name": t.get("name") or tid, "provider": provider_of(t), "account": t.get("account") or "",
               "lang": t.get("lang") or "", "kind": t.get("kind") or "", "on": can_post(t), "slots": t.get("slots") or []}
              for tid, t in ts.items() if t.get("on", True)]
    ready = {}
    for p in sorted(posts_all.values(), key=lambda p: -p.get("createdAt", 0))[:60]:
        for tid, d in (p.get("drafts") or {}).items():
            q = (p.get("queue") or {}).get(tid) or {}
            if tid not in p.get("targets", []) or q.get("status") in ("waiting", "sending", "processing", "posted", "preparing"):
                continue
            if tid in (p.get("posted") or {}):
                continue
            txt = d.get("text") if isinstance(d, dict) else ""
            ready.setdefault(tid, []).append({"post": p["id"], "memo": (p.get("memo") or "")[:120],
                                             "text": (txt or "")[:200], "thumb": thumb(p["id"]), "createdAt": p.get("createdAt", 0)})
    return {"items": out, "days": days, "places": places, "ready": ready}


def move_queued(post_id, tid, at):
    """Moves a waiting post to another time (Week view drag, or Move). The words and pictures stay as they are."""
    post = get(post_id)
    q = (post or {}).get("queue", {}).get(tid)
    if not q or not q.get("id"):
        return 404, {"error": "not found"}
    try:
        at = int(at)
    except (TypeError, ValueError):
        return 400, {"error": "No time"}
    if at < int(time.time() * 1000) + 60000:
        return 400, {"error": "Choose a time in the future"}
    try:
        golinks.queue_do(q["id"], "move", {"at": at})
    except RuntimeError as e:
        return 400, {"error": str(e)}
    with _lock:
        post = get(post_id)
        post["queue"][tid]["at"] = at
        _save(post)
    return 200, {"ok": True, "at": at}


def retry(post_id, tid):
    """A failed post goes into the queue again: at its old time when that is still ahead, else in a minute."""
    post = get(post_id)
    q = (post or {}).get("queue", {}).get(tid)
    if not q or q.get("status") != "failed":
        return 400, {"error": "Only a failed post can be tried again"}
    at = max(int(q.get("at") or 0), int(time.time() * 1000) + 90000)
    with _lock:
        post = get(post_id)
        post["queue"].pop(tid, None)
        _save(post)
    return approve(post_id, {"target": tid, "when": "at", "at": at})


def provider_of(t):
    return (t.get("account") or "").split(":")[0]


def can_post(t):
    return provider_of(t) in POSTABLE and t["kind"] in POSTABLE[provider_of(t)]


def approve(post_id, rec):
    """The person pressed Post now, Schedule or Next slot: the pictures go up, the words go exactly as shown."""
    post = get(post_id)
    tid = rec.get("target")
    t = target(tid)
    if not post or not t or tid not in post["targets"]:
        return 404, {"error": "not found"}
    if not can_post(t):
        return 400, {"error": "This place is not connected for automatic posting. Choose an account in Settings"}
    d = (post.get("drafts") or {}).get(tid)
    if not d:
        return 400, {"error": "There is no draft to post yet"}
    old = (post.get("queue") or {}).get(tid)
    if old and old.get("status") in ("waiting", "sending", "posted", "preparing"):
        return 409, {"error": "This one is already scheduled or posted"}
    when = rec.get("when")
    now = int(time.time() * 1000)
    if when == "at":
        at = int(rec.get("at") or 0)
        if at < now - 60000:
            return 400, {"error": "Choose a time in the future"}
    elif when == "slot":
        try:
            taken = [q["at"] for q in golinks.queue_list() if q.get("target") == tid and q["status"] in ("waiting", "sending")]
        except RuntimeError as e:
            return 502, {"error": str(e)}
        at = next_slot(t, taken)
        if not at:
            return 400, {"error": "This place has no routine yet. Add one in Settings"}
    else:
        at = now
    text = "" if t["kind"] == "story" else full_text(t, d)
    if provider_of(t) == "youtube" and not post.get("video"):
        return 400, {"error": "YouTube needs a video. Add one to the post"}
    if uses_video(post, t):
        # cutting and sending a video takes a while: it happens in the background and the card shows "Preparing"
        with _lock:
            post = get(post_id)
            post.setdefault("queue", {})[tid] = {"id": "", "at": at, "status": "preparing", "link": "", "error": ""}
            _save(post)
        threading.Thread(target=_send_video, args=(post_id, tid, t, text, at, when not in ("at", "slot")), daemon=True).start()
        return 200, public(get(post_id))
    try:
        keys = []
        for n in used(post, tid):
            p = image(post_id, tid, n)
            if not p:
                return 500, {"error": "The picture could not be made"}
            keys.append(golinks.upload(p))
        r = golinks.queue_add({"account": t["account"], "kind": t["kind"], "text": text, "media": keys, "at": at, "post": post_id, "target": tid})
    except RuntimeError as e:
        return 502, {"error": str(e)}
    with _lock:
        post = get(post_id)
        post.setdefault("queue", {})[tid] = {"id": r["id"], "at": at, "status": "waiting", "link": "", "error": ""}
        _save(post)
    if when not in ("at", "slot"):
        threading.Thread(target=_send_now, args=(post_id, tid, r["id"]), daemon=True).start()
    return 200, public(get(post_id))


def _send_video(post_id, tid, t, text, at, now):
    if provider_of(t) == "youtube":
        return _send_youtube(post_id, tid, t, at)
    try:
        p = video_file(post_id, tid)
        if not p:
            raise RuntimeError("The video could not be made")
        key = golinks.upload_video(p)
        r = golinks.queue_add({"account": t["account"], "kind": t["kind"], "text": text, "media": [key], "at": at, "post": post_id, "target": tid})
        q = {"id": r["id"], "at": at, "status": "waiting", "link": "", "error": ""}
    except RuntimeError as e:
        q = {"id": "", "at": at, "status": "failed", "link": "", "error": str(e)}
    with _lock:
        post = get(post_id)
        post.setdefault("queue", {})[tid] = q
        _save(post)
    if now and q["id"]:
        _send_now(post_id, tid, q["id"])


def _send_youtube(post_id, tid, t, at):
    """YouTube takes the video from this Mac. A later time is kept by YouTube itself (private until then)."""
    d = (get(post_id).get("drafts") or {}).get(tid) or {}
    try:
        p = video_file(post_id, tid)
        if not p:
            raise RuntimeError("The video could not be made")
        tags = [x for x in (d.get("hashtags") or []) if x]
        desc = (d.get("text") or "").strip() + ("\n\n" + " ".join(tags) if tags else "")
        vid = youtube.upload(p, d.get("title") or "", desc, tags, at)
        q = {"id": "yt-" + vid, "at": at, "status": "posted", "link": ("https://youtube.com/shorts/" if tid == "yt-short" else "https://youtu.be/") + vid,
             "error": "", "public": at if at > time.time() * 1000 + 120000 else 0}
    except RuntimeError as e:
        q = {"id": "", "at": at, "status": "failed", "link": "", "error": str(e)}
    with _lock:
        post = get(post_id)
        post.setdefault("queue", {})[tid] = q
        if q["status"] == "posted":
            post.setdefault("posted", {})[tid] = int(time.time() * 1000)
        _save(post)


def _send_now(post_id, tid, qid):
    try:
        golinks.queue_do(qid, "now")
    except RuntimeError:
        pass  # the cron on go.tany.im picks it up within 5 minutes
    sync(post_id)


def cancel_queued(post_id, tid):
    post = get(post_id)
    q = (post or {}).get("queue", {}).get(tid)
    if not q:
        return 404, {"error": "not found"}
    try:
        golinks.queue_do(q["id"], "cancel")
    except RuntimeError as e:
        return 400, {"error": str(e)}
    with _lock:
        post = get(post_id)
        post["queue"].pop(tid, None)
        _save(post)
    return 200, public(post)


def sync(post_id):
    """Brings back what go.tany.im did: posted (with the link), failed (with why), or still waiting."""
    post = get(post_id)
    if not post or not any(q.get("status") in ("waiting", "sending", "processing") for q in (post.get("queue") or {}).values()):
        return post
    try:
        items = {q["id"]: q for q in golinks.queue_list()}
    except RuntimeError:
        return post
    with _lock:
        post = get(post_id)
        for tid, q in (post.get("queue") or {}).items():
            it = items.get(q["id"])
            if not it:
                continue
            q.update(status=it["status"], link=it.get("link") or "", error=it.get("error") or "", at=it["at"])
            if it["status"] == "posted":
                post.setdefault("posted", {})[tid] = it.get("done") or int(time.time() * 1000)
        _save(post)
    return post


# ---------- note (a draft only) ----------

def note_save(post_id):
    """The person pressed Save to note as draft. The first picture becomes the header; the rest go after the lead.
    Pressing it again updates the same draft. Publishing stays on note's page."""
    post = get(post_id)
    t = target("note")
    d = post and (post.get("drafts") or {}).get("note")
    if not post or not t or not d:
        return 404, {"error": "There is no note draft yet"}
    try:
        ns = used(post, "note")
        cover = image(post_id, "note", ns[0]) if ns else None
        more = [x for x in (source(post_id, n) for n in ns[1:]) if x]
        prev = (post.get("noteDraft") or {}).get("id")
        try:
            r = note_post.save_draft(d.get("title") or "", full_text(t, d), cover, more, prev)
        except note_post.NoteError:
            if not prev:
                raise
            r = note_post.save_draft(d.get("title") or "", full_text(t, d), cover, more)  # the old draft was deleted on note
    except note_post.NoteError as e:
        return 502, {"error": str(e)}
    with _lock:
        post = get(post_id)
        post["noteDraft"] = {**r, "at": int(time.time() * 1000)}
        _save(post)
    return 200, post


# ---------- the posts ----------

def _all():
    return _read(dp("posts.json"), {})


def get(post_id):
    return _all().get(post_id) if POST_ID.match(post_id or "") else None


def _save(post):
    with _lock:
        posts = _all()
        post["updatedAt"] = int(time.time() * 1000)
        posts[post["id"]] = post
        _write(dp("posts.json"), posts)


def create(rec):
    memo = str(rec.get("memo") or "").strip()
    photos = [p for p in rec.get("photos") or [] if isinstance(p, str) and photo_path(p)][:PHOTOS_PER_POST]
    on = {t["id"] for t in targets()}
    chosen = [t for t in rec.get("targets") or [] if t in on]
    docs = []
    for d in rec.get("docs") or []:
        if isinstance(d, dict) and doc_path(str(d.get("id"))):
            info = _read(dp("docs", f"{d['id']}.json"), {})
            docs.append({"id": d["id"], "name": _clean_name(d.get("name"), "document.pdf"), "total": info.get("total", 0), "chars": info.get("chars", 0)})
    docs = docs[:3]
    video = None
    v = rec.get("video")
    if isinstance(v, dict) and video_path(str(v.get("id"))):
        info = _read(dp("videos", f"{v['id']}.json"), {})
        video = {"id": v["id"], "name": _clean_name(v.get("name"), "video"), **{k: info.get(k) for k in ("w", "h", "sec", "frames", "x", "y", "mb")}}
    if not video:
        chosen = [x for x in chosen if (target(x) or {}).get("kind") != "video"]
    if not memo and not photos and not docs and not video:
        return 400, {"error": "Add a photo, a PDF, a video or a few words about what you did"}
    if not chosen:
        return 400, {"error": "Choose at least one place to post" + (" (YouTube needs a video)" if rec.get("targets") else "")}
    if len(memo) > 4000:
        return 413, {"error": "The memo can be up to 4,000 characters"}
    given = rec.get("links") if isinstance(rec.get("links"), list) else [rec.get("links") or ""]
    links = []
    for u in URL.findall(" ".join(str(x) for x in given) + " " + memo):
        u = u.rstrip(".,!?、。")[:500]
        if u not in links:
            links.append(u)
    links = links[:LINKS_PER_POST]
    pid = f"p-{datetime.now():%Y%m%d}-{secrets.token_hex(3)}"
    metas = [{"id": p, **{k: v for k, v in _read(dp("photos", f"{p}.json"), {}).items() if k in ("w", "h", "x", "y")}} for p in photos]
    post = {"id": pid, "createdAt": int(time.time() * 1000), "memo": memo, "photos": metas, "targets": chosen,
            "docs": docs, "video": video, "links": links, "status": "making", "error": "", "drafts": {}, "posted": {}, "namesLeftOut": []}
    # one place first (an Instagram post when there is one): the person reads it, and the others are made from it afterwards
    first = None
    if len(chosen) > 1 and rec.get("firstOnly", True):
        first = next((x for x in chosen if x.startswith("ig-") and (target(x) or {}).get("kind") == "post"), chosen[0])
        post["first"], post["stage"] = first, "first"
    _save(post)
    _start(pid, first)
    return 200, public(post)


def regen(post_id, rec):
    post = get(post_id)
    tid = rec.get("target")
    # "*" rewrites every place of the post at once (the editor's "Change all")
    if not post or (tid != "*" and tid not in post["targets"]):
        return 404, {"error": "not found"}
    if post_id in _running:
        return 409, {"error": "Still writing. Wait a moment"}
    post["regen"] = tid
    _save(post)
    _start(post_id, None if tid == "*" else tid, str(rec.get("hint") or "")[:1000])
    return 200, public(post)


def change(post_id, rec):
    """The page's edits: a draft's words, posted marks, a photo's focus, the story text on or off, or deleting."""
    with _lock:
        post = get(post_id)
        if not post:
            return 404, {"error": "not found"}
        if rec.get("deleted") is True:
            post["deleted"] = True
            shutil.rmtree(dp("out", post_id), ignore_errors=True)
        for tid, d in (rec.get("drafts") or {}).items():
            t = target(tid)
            old = (post.get("drafts") or {}).get(tid)
            if t and old and isinstance(d, dict):
                for k in ("text", "title", "overlay"):
                    if isinstance(d.get(k), str):
                        old[k] = d[k][:20000]
                if isinstance(d.get("hashtags"), list):
                    old["hashtags"] = [str(x)[:60] for x in d["hashtags"]][:30]
                old["edited"] = True
                old["length"] = length(t, old)
        for tid, v in (rec.get("posted") or {}).items():
            if tid in post["targets"]:
                if v:
                    post.setdefault("posted", {})[tid] = int(time.time() * 1000)
                else:
                    post.get("posted", {}).pop(tid, None)
        for tid, v in (rec.get("textOn") or {}).items():
            if tid in post["targets"] and isinstance(v, bool):
                post.setdefault("textOn", {})[tid] = v
        for k, v in (rec.get("fit") or {}).items():
            tid, _, pid = str(k).partition("/")
            if tid in post["targets"] and any(ph["id"] == pid for ph in post["photos"]) and isinstance(v, bool):
                post.setdefault("fit", {})[f"{tid}/{pid}"] = v
        if isinstance(rec.get("photos"), list):  # the order, with pictures added or taken out
            have = {ph["id"]: ph for ph in post["photos"]}
            out = []
            for pid in rec["photos"][:PHOTOS_PER_POST]:
                pid = str(pid)
                if pid in have:
                    out.append(have[pid])
                elif photo_path(pid) and pid not in [x["id"] for x in out]:
                    out.append({"id": pid, **{k: v for k, v in _read(dp("photos", f"{pid}.json"), {}).items() if k in ("w", "h", "x", "y")}})
            post["photos"] = out
        for tid, r in (rec.get("ratio") or {}).items():
            t = target(tid)
            if t and tid in post["targets"]:
                if r in shapes(t)[0]:
                    post.setdefault("ratio", {})[tid] = r
                    # a box drawn for another shape no longer fits
                    post["crop"] = {k: v for k, v in (post.get("crop") or {}).items() if not k.startswith(tid + "/")}
                elif r is None:
                    (post.get("ratio") or {}).pop(tid, None)
        for k, box in (rec.get("crop") or {}).items():
            tid, _, pid = str(k).partition("/")
            if tid not in post["targets"] or not any(ph["id"] == pid for ph in post["photos"]):
                continue
            if box is None:
                (post.get("crop") or {}).pop(f"{tid}/{pid}", None)
                if k not in (rec.get("fit") or {}):  # Reset: back to the automatic choice
                    (post.get("fit") or {}).pop(f"{tid}/{pid}", None)
                continue
            try:
                x, y, w, h = [min(max(float(v), 0), 1) for v in box]
            except (TypeError, ValueError):
                continue
            if w > 0.02 and h > 0.02:
                post.setdefault("crop", {})[f"{tid}/{pid}"] = [round(x, 4), round(y, 4), round(min(w, 1 - x), 4), round(min(h, 1 - y), 4)]
        for pid, e in (rec.get("edit") or {}).items():  # turning and light, for every place
            ph = next((x for x in post["photos"] if x["id"] == pid), None)
            if not ph or not isinstance(e, dict):
                continue
            if e.get("rot") in (0, 90, 180, 270):
                if (ph.get("rot") or 0) != e["rot"]:
                    post["crop"] = {k: v for k, v in (post.get("crop") or {}).items() if not k.endswith("/" + pid)}
                ph["rot"] = e["rot"]
            if isinstance(e.get("light"), list) and len(e["light"]) == 2:
                try:
                    ph["light"] = [round(min(max(float(e["light"][0]), -0.4), 0.4), 2), round(min(max(float(e["light"][1]), 0.6), 1.6), 2)]
                except (TypeError, ValueError):
                    pass
        for tid, ids in (rec.get("skip") or {}).items():
            if tid in post["targets"] and isinstance(ids, list):
                post.setdefault("skip", {})[tid] = [str(x) for x in ids if any(ph["id"] == str(x) for ph in post["photos"])]
        for n, xy in (rec.get("focus") or {}).items():
            try:
                ph = post["photos"][int(n)]
                ph["x"], ph["y"] = min(max(float(xy[0]), 0), 1), min(max(float(xy[1]), 0), 1)
            except (ValueError, IndexError, TypeError, KeyError):
                continue
        _save(post)
    return 200, public(post)


def public(post):
    """What the page needs. The text of the drafts is in it; the pictures come by their own URLs."""
    ts = {t["id"]: t for t in targets()}
    return {**{k: v for k, v in post.items() if k != "usage"}, "running": post["id"] in _running,
            "limits": {tid: ts[tid]["limit"] for tid in post["targets"] if tid in ts},
            "shapes": {tid: {"ratios": shapes(ts[tid])[0], "max": shapes(ts[tid])[1], "size": frame(post, ts[tid])} for tid in post["targets"] if tid in ts},
            "used": {tid: used(post, tid) for tid in post["targets"] if tid in ts},
            "whole": {f"{tid}/{ph['id']}": whole(post, tid, n) for tid in post["targets"] for n, ph in enumerate(post.get("photos") or [])}}


def view():
    posts = sorted((p for p in _all().values() if not p.get("deleted")), key=lambda p: -p.get("createdAt", 0))
    try:
        acc = [{k: a[k] for k in ("id", "provider", "handle", "problem")} for a in golinks.accounts()]
    except RuntimeError:
        acc = []
    note = note_post.status()
    if note.get("connected"):
        acc.append({"id": "note:" + note["handle"], "provider": "note", "handle": note["handle"], "problem": ""})
    ch = youtube.channel()
    if ch:
        acc.append({"id": "youtube:" + ch["id"], "provider": "youtube", "handle": ch["title"], "problem": ""})
    return {"targets": targets(), "accounts": acc, "voice": settings().get("voice", {}), "signature": settings().get("signature", {}),
            "key": bool(lifelog.api_key()), "tool": os.path.exists(TOOL),
            "posts": [{"id": p["id"], "createdAt": p["createdAt"], "memo": p["memo"][:120], "photo": (p["photos"][0]["id"] if p["photos"] else ""),
                       "targets": len(p["targets"]), "posted": len(p.get("posted") or {}), "status": p.get("status")} for p in posts[:40]]}


def copy_html(html, plain):
    """note keeps headings and bold only when the clipboard holds formatted text, so the helper sets both kinds."""
    helper = tool()
    if not helper or not isinstance(html, str) or not isinstance(plain, str) or len(html) > 400000:
        return 400, {"error": "Could not copy"}
    with tempfile.TemporaryDirectory() as tmp:
        a, b = os.path.join(tmp, "a.html"), os.path.join(tmp, "b.txt")
        with open(a, "w", encoding="utf-8") as f:
            f.write(html)
        with open(b, "w", encoding="utf-8") as f:
            f.write(plain)
        r = subprocess.run([helper, "clip-html", a, b], capture_output=True, timeout=30)
    return (200, {"ok": True}) if r.returncode == 0 else (500, {"error": "Could not copy"})


if __name__ == "__main__":
    import sys
    if sys.argv[1:2] == ["count"]:
        print(x_length(sys.argv[2]))
    else:
        print(json.dumps(view(), ensure_ascii=False, indent=1))
