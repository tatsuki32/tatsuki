"""Music for Study Focus (#study): free recordings from around the world, picked separately for focus and for breaks.

Only free recordings from Wikimedia Commons: public domain, CC0, CC BY, CC BY-SA. The title, author and license are
read from Commons by this code, so a wrong credit cannot be typed in. A file without a known author is skipped.
Commons makes an MP3 copy of every sound file; that copy is what is saved (the Desk window cannot play Ogg).

Playlists: jazz, Christian chant and hymns, Quran recitation, Buddhist chant, folk songs of the world, deep techno
to wake up, calm classical. The first fetch takes about 10 songs. After that, one "Song of the day" a day from the
next country on the list (COUNTRIES), only while the Desk runs on 4747 (watch()).

Files go to data/videos/<hash>.mp3 (out of the private backup with the videos, they can be fetched again) and are
played through /videos/<name>. The list is data/videos/music.json. A song removed on the screen is never fetched again.

  python3 desk/music.py fetch      # the first 10 (or what is missing), in this terminal
  python3 desk/music.py daily      # today's country song now
  python3 desk/music.py status
"""
import datetime
import hashlib
import html
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
DIR = os.environ.get("MUSIC_DIR") or os.path.join(ROOT, "data", "videos")
LIST = os.path.join(DIR, "music.json")
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
HOSTS = ("commons.wikimedia.org", "upload.wikimedia.org")
USER_AGENT = "TatsukiDesk/1.0 (personal dashboard; music for a focus timer)"
FREE_LICENSE = re.compile(r"^(cc0|cc[ -]by([ -]sa)?([ -]\d(\.\d)?.*)?|public domain|pd\b.*)$", re.I)
# pronunciations, speech and noise are not music
AVOID = re.compile(r"(^File:LL-|pronunciation|\bspoken\b|interview|lecture|speech|podcast|news|ringtone|sound effect|"
                   r"\btest\b|sample|\bvoice\b|reading of|audiobook|librivox|\.mid$|\.midi$)", re.I)
MIN_SEC, MAX_SEC = 90, 30 * 60
MAX_ONE = 60 * 1024 ** 2

# id, name on the screen, Commons searches, how many in the first fetch, what it suits
GENRES = [
    ("jazz", "Jazz (early recordings)", ["jazz band 1920s", "ragtime piano", "jazz 1917", "swing jazz", "jazz"], 2, "break"),
    ("christian", "Christian: chant and hymns", ["Gregorian chant", "hymn choir", "Ave Maria choir", "Orthodox chant"], 1, "focus"),
    ("quran", "Quran recitation", ["Quran recitation", "Surah recitation", "Quran"], 1, "focus"),
    ("buddhist", "Buddhist chant", ["Buddhist chant", "sutra chanting", "Buddhist mantra", "Tibetan chant"], 1, "focus"),
    ("folk", "Folk songs of the world", ["Azerbaijani mugham", "Azerbaijani folk music"], 2, "either"),
    ("techno", "Deep techno (wake up)", ["deep techno", "techno music", "minimal techno", "electronic dance music"], 2, "focus"),
    ("classical", "Calm classical", ["Bach prelude", "Chopin nocturne", "Satie Gymnopedie", "Debussy piano"], 1, "focus"),
]
GENRE_IDS = [g[0] for g in GENRES]
# the "Song of the day": one country a day, in this order, then round again
COUNTRIES = [
    ("Azerbaijan", "Azerbaijani folk music"), ("Japan", "Japanese folk song"), ("Georgia", "Georgian polyphony"),
    ("Mongolia", "Mongolian music"), ("Ireland", "Irish traditional music"), ("Turkey", "Turkish folk music"),
    ("India", "Indian classical music raga"), ("Serbia", "Serbian folk music"), ("Russia", "Russian folk song"),
    ("Vietnam", "Vietnamese traditional music"), ("Greece", "Greek folk music"), ("Iran", "Persian classical music"),
    ("Mexico", "Mexican folk music"), ("Ghana", "Ghana traditional music"), ("Armenia", "Armenian duduk"),
    ("Kazakhstan", "Kazakh dombra"), ("Scotland", "Scottish bagpipe"), ("Spain", "flamenco"),
    ("Brazil", "Brazilian choro"), ("Indonesia", "gamelan"), ("Ukraine", "Ukrainian folk song"),
    ("China", "Chinese traditional music guqin"), ("Korea", "Korean traditional music"), ("Mali", "kora music"),
    ("Hungary", "Hungarian folk music"), ("Peru", "Andean music"), ("Finland", "Finnish folk music"),
    ("Egypt", "Egyptian music oud"), ("Poland", "Polish folk music"), ("Uzbekistan", "Uzbek music"),
]
STATE = {"running": False, "done": 0, "want": 0, "error": "", "at": 0, "current": ""}
_lock = threading.Lock()


def _plain(text):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(text or ""))).split())


def load():
    try:
        with open(LIST, encoding="utf-8") as f:
            d = json.load(f)
        return {"tracks": d.get("tracks") or [], "hidden": d.get("hidden") or [], "daily": d.get("daily") or {}}
    except (OSError, ValueError):
        return {"tracks": [], "hidden": [], "daily": {}}


def save(d):
    os.makedirs(DIR, exist_ok=True)
    tmp = LIST + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, LIST)


def _open(url, timeout=30):
    host = urllib.parse.urlsplit(url).hostname or ""
    if host not in HOSTS:
        raise ValueError("Not an allowed host: " + host)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for wait in (20, 60, None):  # Commons answers 429 when asked too fast
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code != 429 or wait is None:
                raise
            time.sleep(wait)


def _title(t):
    t = re.sub(r"^File:", "", t)
    t = re.sub(r"\.(ogg|oga|opus|flac|wav|mp3|webm)$", "", t, flags=re.I)
    return t.replace("_", " ").strip()[:120]


def pick(pages):
    """Commons search results → songs that can be used: free, credited, 1.5 to 30 minutes, with an MP3 copy."""
    out = []
    for p in pages:
        info = (p.get("videoinfo") or [None])[0]
        title = p.get("title", "")
        if not info or AVOID.search(title):
            continue
        if not str(info.get("mime") or "").startswith(("audio/", "application/ogg")):
            continue
        meta = info.get("extmetadata") or {}
        field = lambda k: _plain((meta.get(k) or {}).get("value"))
        author, lic = field("Artist"), field("LicenseShortName")
        dur = float(info.get("duration") or 0)
        if not author or not FREE_LICENSE.match(lic) or not (MIN_SEC <= dur <= MAX_SEC):
            continue
        src = info.get("url", "") if str(info.get("mime")) == "audio/mpeg" else ""
        if not src:
            mp3 = next((x for x in info.get("derivatives") or [] if x.get("transcodekey") == "mp3"), None)
            src = (mp3 or {}).get("src", "")
        if not src:
            continue
        out.append({"id": "c:" + title, "src": src, "title": _title(title), "author": author[:120], "license": lic,
                    "page": info.get("descriptionurl", ""), "source": "Wikimedia Commons", "dur": round(dur)})
    return out


def candidates(query, limit=25):
    q = urllib.parse.urlencode({"action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
                                "gsrsearch": query + " filetype:audio", "gsrlimit": limit, "prop": "videoinfo",
                                "viprop": "url|size|mime|extmetadata|derivatives"})
    with _open(COMMONS_API + "?" + q) as r:
        pages = ((json.load(r).get("query") or {}).get("pages") or {})
    # Commons returns pages keyed by id; keep the search order
    return pick(sorted(pages.values(), key=lambda p: p.get("index", 0)))


def _download(c):
    name = hashlib.sha256(c["id"].encode("utf-8")).hexdigest()[:32] + ".mp3"
    path = os.path.join(DIR, name)
    if os.path.exists(path):
        return name, os.path.getsize(path)
    tmp, n = path + ".part", 0
    os.makedirs(DIR, exist_ok=True)
    try:
        with _open(c["src"], timeout=60) as r, open(tmp, "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                n += len(chunk)
                if n > MAX_ONE:
                    raise ValueError("too large")
                f.write(chunk)
        with open(tmp, "rb") as f:
            head = f.read(3)
        if not (head == b"ID3" or head[:1] == b"\xff"):
            raise ValueError("not an mp3")
        os.replace(tmp, path)
        return name, n
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _take(d, genre, queries, n, log, extra=None):
    """Up to n new songs for one playlist, from the searches in order."""
    skip = {t["id"] for t in d["tracks"]} | set(d["hidden"])
    got = 0
    for q in queries:
        if got >= n:
            break
        try:
            cands = candidates(q)
        except (OSError, ValueError) as e:
            log("commons:", q, e)
            continue
        time.sleep(1)
        for c in cands:
            if got >= n:
                break
            if c["id"] in skip:
                continue
            skip.add(c["id"])
            STATE["current"] = c["title"]
            try:
                name, size = _download(c)
            except (OSError, ValueError) as e:
                log("skip:", c["title"], e)
                continue
            rec = {k: v for k, v in c.items() if k != "src"}
            d["tracks"].append({**rec, "genre": genre, "file": name, "size": size, "at": int(time.time() * 1000), **(extra or {})})
            save(d)
            got += 1
            STATE["done"] += 1
            log("saved:", genre, c["title"], round(size / 1e6, 1), "MB")
    return got


def fetch(log=print):
    """The first set: each playlist up to its starting number (about 10 songs in all)."""
    d = load()
    have = {g: sum(1 for t in d["tracks"] if t.get("genre") == g) for g in GENRE_IDS}
    need = [(g, qs, max(0, n - have[g])) for g, _, qs, n, _ in GENRES]
    STATE.update(want=sum(x[2] for x in need), done=0, error="")
    for g, qs, n in need:
        if n:
            _take(d, g, qs, n, log)
    STATE["current"] = ""
    if not d["tracks"]:
        STATE["error"] = "No songs could be fetched. Check the internet and try again."
    return d


def today():
    return datetime.date.today().isoformat()  # the Mac's own clock, wherever Tatsuki is


def daily(log=print, force=False):
    """One song from the next country on the list, once a day. A country with nothing usable is passed over."""
    d = load()
    day = today()
    if d["daily"].get("date") == day and not force:
        return d
    i = int(d["daily"].get("next") or 0)
    STATE.update(want=1, done=0, error="")
    for k in range(len(COUNTRIES)):
        country, query = COUNTRIES[(i + k) % len(COUNTRIES)]
        if _take(d, "folk", [query, country + " music"], 1, log, {"country": country, "daily": day}):
            d = load()
            d["daily"] = {"date": day, "next": (i + k + 1) % len(COUNTRIES), "country": country}
            save(d)
            break
    STATE["current"] = ""
    return d


def start(what="fetch"):
    """Fetches in the background (the screen polls view())."""
    with _lock:
        if STATE["running"]:
            return
        STATE.update(running=True, at=int(time.time() * 1000))

    def run():
        try:
            (daily if what == "daily" else fetch)(log=lambda *a: None)
        except Exception as e:  # noqa: BLE001 - shown on the screen, the server keeps running
            STATE["error"] = "Fetching stopped: %s" % e.__class__.__name__
        finally:
            STATE["running"] = False
    threading.Thread(target=run, daemon=True).start()


def hide(tid):
    d = load()
    keep = []
    for t in d["tracks"]:
        if t["id"] == tid:
            try:
                os.remove(os.path.join(DIR, t["file"]))
            except OSError:
                pass
        else:
            keep.append(t)
    d["tracks"] = keep
    if tid not in d["hidden"]:
        d["hidden"].append(tid)
    save(d)
    return view()


def view():
    d = load()
    tracks = [{k: t.get(k) for k in ("id", "file", "title", "author", "license", "page", "dur", "genre", "country", "daily")}
              for t in d["tracks"] if os.path.exists(os.path.join(DIR, t.get("file") or "-"))]
    return {"tracks": tracks, "state": dict(STATE), "daily": d["daily"],
            "genres": [{"id": g, "name": n, "suits": s} for g, n, _, _, s in GENRES]}


def watch():
    """On 4747: after 5:00 on the Mac's clock, once a day, the song of the day (only once the first set is in)."""
    while True:
        try:
            d = load()
            if d["tracks"] and d["daily"].get("date") != today() and datetime.datetime.now().hour >= 5 and not STATE["running"]:
                start("daily")
        except Exception as e:  # noqa: BLE001 - the watch must keep going
            print("music:", type(e).__name__, e, file=sys.stderr, flush=True)
        time.sleep(600)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "fetch":
        fetch()
    elif cmd == "daily":
        daily(force=True)
    v = view()
    print(json.dumps({**v, "tracks": [f"{t['genre']}: {t['title']} · {t['author']} · {t['license']}" for t in v["tracks"]]},
                     ensure_ascii=False, indent=1))
