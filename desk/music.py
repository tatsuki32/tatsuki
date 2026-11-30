"""Music for Study Focus (#study): free recordings from around the world, picked separately for focus and for breaks.

Only free recordings from Wikimedia Commons: public domain, CC0, CC BY, CC BY-SA. The title, author and license are
read from Commons by this code, so a wrong credit cannot be typed in. A file without a known author is skipped.
Commons makes an MP3 copy of every sound file; that copy is what is saved (the Desk window cannot play Ogg).

Playlists: jazz, Christian chant and hymns, Quran recitation, Buddhist chant, folk songs of the world, deep techno
to wake up, calm classical, lost countries and old songs. The first fetch takes about 10 songs. After that, three
songs a day (two countries, one lost country or old era) from the next places on the list (music_places.json:
199 countries and 30 lost countries and old eras), only while the Desk runs on 4747 (watch()).

Files go to data/videos/<hash>.mp3 (out of the private backup with the videos, they can be fetched again) and are
played through /videos/<name>. The list is data/videos/music.json. A song removed on the screen is never fetched again.

  python3 desk/music.py fetch      # the first 10 (or what is missing), in this terminal
  python3 desk/music.py daily      # today's three songs now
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
                   r"\btest\b|sample|\bvoice\b|reading of|read by|narrat|audiobook|librivox|\.mid$|\.midi$|production in|documentary|field recording|"
                   r"nazi|wehrmacht|horst.wessel|third reich|\berika\b)", re.I)  # last line: no songs of the Nazi regime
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
    ("past", "Lost countries and old songs", [], 0, "either"),  # only from the daily songs
]
GENRE_IDS = [g[0] for g in GENRES]
# the songs of the day: 199 countries (the World Heritage list, desk/music_places.json) and lost countries and old eras
PLACES = os.path.join(ROOT, "music_places.json")
PER_DAY = 3          # two countries and one lost country or old era a day
MAX_ALL = 6 * 1024 ** 3  # all songs together; past this, no more daily songs


# words that say nothing about a place, and the adjectives a stem cannot find
PLAIN = {"south", "north", "east", "west", "central", "republic", "united", "kingdom", "islands", "island", "saint",
         "democratic", "federated", "states", "the", "and", "of", "new", "music", "song", "songs", "folk", "traditional",
         "march", "recording", "ancient", "music", "hymn", "court", "classical", "chant", "1900s", "1910", "1920s", "era", "early", "old", "empire", "dynasty"}
ALIAS = {"France": ["french"], "Netherlands": ["dutch"], "Spain": ["spanish"], "United Kingdom": ["british", "english", "scottish", "welsh"],
         "United States": ["american"], "Greece": ["greek"], "Turkey": ["turkish"], "Switzerland": ["swiss"], "Philippines": ["filipino"],
         "Ireland": ["irish"], "Denmark": ["danish"], "Sweden": ["swedish"], "Poland": ["polish"], "Finland": ["finnish"],
         "Norway": ["norwegian"], "Portugal": ["portuguese"], "Peru": ["peruvian"], "Thailand": ["thai"], "Vietnam": ["vietnamese"]}


def need(name, queries=()):
    """The words a song must show (title, description or categories) to belong to a place."""
    words = set(ALIAS.get(name, []))
    for w in re.findall(r"[A-Za-z]+", " ".join([name, *queries])):
        w = w.lower()
        if len(w) >= 4 and w not in PLAIN:
            words.add(w[:-1] if len(w) >= 5 else w)
    return words


def places():
    with open(PLACES, encoding="utf-8") as f:
        d = json.load(f)
    countries = [(name, ["%s folk music" % name, "%s traditional music" % name, "music of %s" % name, "%s song" % name])
                 for _, name in d["countries"]]
    return countries, [(name, qs) for name, qs in d["past"]]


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
        if not author or AVOID.search(author) or not FREE_LICENSE.match(lic) or not (MIN_SEC <= dur <= MAX_SEC):
            continue
        src = info.get("url", "") if str(info.get("mime")) == "audio/mpeg" else ""
        if not src:
            mp3 = next((x for x in info.get("derivatives") or [] if x.get("transcodekey") == "mp3"), None)
            src = (mp3 or {}).get("src", "")
        if not src:
            continue
        out.append({"id": "c:" + title, "src": src, "title": _title(title), "author": author[:120], "license": lic,
                    "page": info.get("descriptionurl", ""), "source": "Wikimedia Commons", "dur": round(dur),
                    "hay": " ".join([title, field("Categories")]).lower()})  # descriptions mention other places too often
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


def _take(d, genre, queries, n, log, extra=None, words=None):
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
        if words:  # a song with the place in its own title first, then one only filed under it
            cands.sort(key=lambda c: not any(w in c["title"].lower() for w in words))
        for c in cands:
            if got >= n:
                break
            if c["id"] in skip or (words and not any(w in c["hay"] for w in words)):
                continue
            skip.add(c["id"])
            STATE["current"] = c["title"]
            try:
                name, size = _download(c)
            except (OSError, ValueError) as e:
                log("skip:", c["title"], e)
                continue
            rec = {k: v for k, v in c.items() if k not in ("src", "hay")}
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


def _next_song(d, lst, key, genre, day, log, past=False):
    """One song from the next place on a list; a place with nothing usable is passed over (at most 8 tries)."""
    i = int(d["daily"].get(key) or 0)
    for k in range(min(8, len(lst))):
        name, queries = lst[(i + k) % len(lst)]
        extra = {"country": name, "daily": day, **({"past": True} if past else {})}
        if _take(d, genre, queries, 1, log, extra, need(name, queries if past else ())):
            d["daily"][key] = (i + k + 1) % len(lst)
            return True
    d["daily"][key] = (i + min(8, len(lst))) % len(lst)
    return False


def daily(log=print, force=False):
    """Three songs a day: two from the next countries, one from a lost country or an old era. Tried at most 3 times a day."""
    d = load()
    day = today()
    st = d["daily"]
    if st.get("date") != day or force:
        st.update(date=day, got=0, tries=0)
    st.setdefault("got", 0)  # a day begun by the first version (one song a day)
    st.setdefault("tries", 0)
    if st["got"] >= PER_DAY or st["tries"] >= 3:
        return d
    if sum(t.get("size", 0) for t in d["tracks"]) >= MAX_ALL:
        STATE["error"] = "The music folder is full (6 GB). Remove some songs to get new ones."
        return d
    st["tries"] += 1
    countries, past = places()
    STATE.update(want=PER_DAY - st["got"], done=0, error="")
    plan = ["c", "c", "p"][st["got"]:]
    for kind in plan:
        ok = _next_song(d, past, "nextP", "past", day, log, True) if kind == "p" else _next_song(d, countries, "nextC", "folk", day, log)
        d = {**load(), "daily": st}
        if ok:
            st["got"] += 1
        save(d)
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
    """On 4747: after 5:00 on the Mac's clock, the three songs of the day (only once the first set is in). Retried up to 3 times."""
    while True:
        try:
            d = load()
            st = d["daily"]
            due = st.get("date") != today() or (st.get("got", 0) < PER_DAY and st.get("tries", 0) < 3)
            if d["tracks"] and due and datetime.datetime.now().hour >= 5 and not STATE["running"]:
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
