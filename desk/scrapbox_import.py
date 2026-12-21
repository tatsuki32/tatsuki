#!/usr/bin/env python3
"""Move the Scrapbox (Cosense) pages into Rhizome Box (2026-12-21).

Everything goes to the owner's own notebook ("Personal"). Public Scrapbox projects come in public, private ones private.
A title already in Rhizome Box, or already taken by a project earlier in ORDER, gets the project in full-width
brackets, e.g. "集中（rutatsuki）". Links inside the same project follow the rename. [/project/page] to one of our projects becomes
[page] (or its renamed title); to someone else's project it becomes a link to scrapbox.io.
Pictures and files stay where they are (scrapbox.io/files, gyazo); the plan counts them.

Data:  desk/data/rhizomebox/scrapbox/<project>.json  (the official export: Settings → Page Data → Export Pages,
       or `fetch <project>` for a public one)
       desk/data/rhizomebox/scrapbox/log.jsonl       one line per page sent: project, title, new title, id, status
Key:   keychain tatsuki-desk-rhizomebox-import (= the Worker's IMPORT_KEY, bash desk/scrapbox_import_setup.sh)

  python3 desk/scrapbox_import.py fetch <project>     public projects only, via the Scrapbox API
  python3 desk/scrapbox_import.py plan [project]      dry run: what would be made, renamed, skipped (writes nothing there)
  python3 desk/scrapbox_import.py run <project>       send it, 20 pages at a time; again = carries on where it stopped
  python3 desk/scrapbox_import.py undo <project>      delete what this project sent (only pages not edited since)
  python3 desk/scrapbox_import.py files <project>     move a public project's scrapbox.io/files to Rhizome Box
  python3 desk/scrapbox_import.py files-from <json>   the same for files read in the browser ({url: base64})
  python3 desk/scrapbox_import.py files-zip <zip>     the same for a zip of <scrapbox id>.<ext>
  python3 desk/scrapbox_import.py audit [zip...]      check files that were moved before the check for place data existed
  python3 desk/scrapbox_import.py relink              point the imported pages at the moved files
  python3 desk/scrapbox_import.py drop-old            delete the copies that cleaning replaced
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DIR = os.environ.get("SCRAPBOX_IMPORT_DIR") or os.path.join(HERE, "data", "rhizomebox", "scrapbox")
LOG = os.path.join(DIR, "log.jsonl")
KEYCHAIN = "tatsuki-desk-rhizomebox-import"
UA = "TatsukiDesk-import/1"

# The order decides who keeps a plain title when two projects share one. Public first, the main one first.
ORDER = ["tatsuki3284", "rutatsuki", "jptatsuki", "kokosei-inc", "entatsuki", "gknd",
         "tatsuki3284me", "brainforfun", "language-labo-tatsuki"]
PUBLIC = {"tatsuki3284", "rutatsuki", "jptatsuki", "kokosei-inc", "entatsuki", "gknd"}
BATCH = 20
PAUSE = 1.0


def site():
    u = os.environ.get("RHIZOMEBOX_URL", "")
    p = os.path.join(HERE, "data", "rhizomebox", "config.json")
    if not u and os.path.exists(p):
        with open(p) as f:
            u = json.load(f).get("url", "")
    return (u or "https://rhizomebox.tany.im").rstrip("/")


def key():
    k = os.environ.get("RHIZOMEBOX_IMPORT_KEY", "")
    if k:
        return k
    r = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", KEYCHAIN, "-w"], capture_output=True, text=True, timeout=10)
    if r.returncode or not r.stdout.strip():
        sys.exit("No import key. Run: bash desk/scrapbox_import_setup.sh")
    return r.stdout.strip()


def api(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(site() + "/_/api/" + path, data=data, method=method, headers={
        "Authorization": "Bearer " + key(), "X-RB": "1", "Content-Type": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


# ---------- reading Scrapbox ----------

def _get(url, tries=5):
    for n in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429 or n == tries - 1:
                raise
        except Exception:
            if n == tries - 1:
                raise
        time.sleep(3 * (n + 1))


def fetch(project):
    """A public project through the Scrapbox API, written in the export's shape."""
    q = urllib.parse.quote
    pages, skip = [], 0
    while True:
        j = json.loads(_get(f"https://scrapbox.io/api/pages/{q(project)}?limit=1000&skip={skip}"))
        pages += j.get("pages", [])
        skip += 1000
        if skip >= j.get("count", 0):
            break
    out = []
    for p in pages:
        text = _get(f"https://scrapbox.io/api/pages/{q(project)}/{q(p['title'], safe='')}/text").decode("utf-8")
        out.append({"title": p["title"], "created": p.get("created"), "updated": p.get("updated"), "lines": text.split("\n")})
        time.sleep(0.3)
    os.makedirs(DIR, exist_ok=True)
    with open(os.path.join(DIR, project + ".json"), "w") as f:
        json.dump({"name": project, "pages": out}, f, ensure_ascii=False)
    print(f"{project}: {len(out)} pages saved")


def load(project):
    p = os.path.join(DIR, project + ".json")
    if not os.path.exists(p):
        return None
    with open(p) as f:
        j = json.load(f)
    pages = []
    for pg in j.get("pages", []):
        lines = [l["text"] if isinstance(l, dict) else str(l) for l in pg.get("lines", [])]
        title = (pg.get("title") or (lines[0] if lines else "")).strip()
        if lines and lines[0].strip() == title:
            lines = lines[1:]
        pages.append({"title": title, "lines": lines, "created": pg.get("created"), "updated": pg.get("updated")})
    return pages


def skip_why(p):
    if not p["title"]:
        return "no title"
    if p["title"].lower() == "settings":
        return "settings page"
    if not any(l.strip() for l in p["lines"]):
        return "empty"
    if any("Welcome to your new Cosense project" in l or "Welcome to your new Scrapbox project" in l for l in p["lines"][:4]):
        return "Scrapbox's own tutorial"
    if p["title"].startswith("_/"):
        return "title starts with _/"
    if len(p["title"]) > 190:
        return "title too long"
    return ""


# ---------- the plan ----------

def plan(existing):
    """{project: [page with new title]} for every export on disk, and the rename map. Stable: it depends only on ORDER."""
    taken = {t.lower() for t in existing}
    out, names = {}, {}
    for proj in ORDER:
        pages = load(proj)
        if pages is None:
            continue
        names[proj] = {}
        for p in pages:
            p["skip"] = skip_why(p)
            if p["skip"]:
                continue
            base = re.sub(r"[\x00-\x1f]+", " ", p["title"]).strip()  # a tab in a title is not allowed here
            new = base
            if new.lower() in taken:
                new = f"{base}（{proj}）"
                if new.lower() in taken:
                    p["skip"] = "renamed title is taken too"
                    continue
            p["new"] = new
            taken.add(new.lower())
            names[proj][p["title"].lower()] = new
        out[proj] = pages
    return out, names


TOKEN = re.compile(r"`[^`]+`|\[\[[^\[\]]+\]\]|\[([^\[\]]+)\]|(^|\s)#([^\s\[\]#]+)")


def convert(lines, proj, names):
    """Fix links: renames inside the project, and [/project/page]. Code blocks and `code` are left alone."""
    own = names.get(proj, {})
    out, code_indent = [], None
    for line in lines:
        ind = len(line) - len(line.lstrip(" \t"))
        if code_indent is not None and (ind > code_indent or not line.strip()):
            out.append(line)
            continue
        code_indent = None
        body = line.lstrip(" \t")
        if body.startswith("code:") or body.startswith("table:"):
            code_indent = ind
            out.append(line)
            continue

        def fix(m):
            if m.group(1) is not None:
                c = m.group(1)
                if c.startswith("/") and len(c) > 1 and c[1] != " ":
                    parts = c[1:].split("/", 1)
                    if parts[0] in names:
                        if len(parts) == 1 or not parts[1].strip():
                            return m.group(0)
                        t = parts[1].strip()
                        return "[" + names[parts[0]].get(t.lower(), t) + "]"
                    url = "https://scrapbox.io/" + "/".join(urllib.parse.quote(x, safe="") for x in parts)
                    return "[" + (parts[1] if len(parts) > 1 and parts[1] else parts[0]) + " " + url + "]"
                new = own.get(c.strip().lower())
                return "[" + new + "]" if new and new != c.strip() else m.group(0)
            if m.group(3) is not None:
                new = own.get(m.group(3).lower())
                if new and new != m.group(3):
                    return m.group(2) + ("#" + new if not re.search(r"\s", new) else "[" + new + "]")
            return m.group(0)
        out.append(TOKEN.sub(fix, line))
    return out


FILES = re.compile(r"https?://(?:scrapbox\.io/files|gyazo\.com|i\.gyazo\.com)/\S+")


def existing_titles():
    """Titles in Rhizome Box, without the ones this import made (so a second run plans the same as the first)."""
    mine = {r["new"].lower() for r in sent().values() if r.get("status") == "made"}
    return [t["title"] for t in api("GET", "desk/import/titles")["titles"] if t["title"].lower() not in mine]


def show(project=None):
    existing = existing_titles()
    pl, names = plan(existing)
    done = sent()
    have = set(t.lower() for t in existing)
    for proj, pages in pl.items():
        if project and proj != project:
            continue
        made = [p for p in pages if not p["skip"]]
        renamed = [p for p in made if p["new"] != p["title"]]
        skipped = [p for p in pages if p["skip"]]
        already = [p for p in made if (proj, p["title"]) in done]
        files = sum(len(FILES.findall(l)) for p in made for l in p["lines"])
        print(f"\n== {proj} ({'public' if proj in PUBLIC else 'private'}) ==")
        print(f"  pages: {len(pages)}  to make: {len(made) - len(already)}  already sent: {len(already)}  skipped: {len(skipped)}  renamed: {len(renamed)}")
        print(f"  picture/file links (scrapbox.io/files, gyazo): {files}")
        for p in renamed:
            why = "in Rhizome Box" if p["title"].lower() in have else "another project"
            print(f"  rename: {p['title']} -> {p['new']}  ({why})")
        for p in skipped:
            print(f"  skip:   {p['title'] or '(no title)'}  ({p['skip']})")
    missing = [p for p in ORDER if p not in pl]
    if missing:
        print("\nNo export yet:", ", ".join(missing))


# ---------- sending ----------

def sent():
    out = {}
    if os.path.exists(LOG):
        with open(LOG) as f:
            for l in f:
                try:
                    r = json.loads(l)
                except ValueError:
                    continue
                if r.get("status") in ("made", "taken"):
                    out[(r["project"], r["title"])] = r
                elif r.get("status") == "undone":
                    out.pop((r["project"], r["title"]), None)
    return out


def log(rows):
    os.makedirs(DIR, exist_ok=True)
    with open(LOG, "a") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def ms(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return int(x * 1000) if x < 1e11 else int(x)


def run(project):
    if project not in ORDER:
        sys.exit("Unknown project: " + project)
    existing = existing_titles()
    pl, names = plan(existing)
    if project not in pl:
        sys.exit(f"No export for {project} in {DIR}")
    done = sent()
    todo = [p for p in pl[project] if not p["skip"] and (project, p["title"]) not in done]
    print(f"{project}: {len(todo)} to send")
    made = taken = bad = 0
    for i in range(0, len(todo), BATCH):
        part = todo[i:i + BATCH]
        body = [{"lines": [p["new"]] + convert(p["lines"], project, names), "pub": project in PUBLIC,
                 "created": ms(p["created"]), "updated": ms(p["updated"])} for p in part]
        res = api("POST", "desk/import", {"pages": body})["results"]
        rows = []
        for p, r in zip(part, res):
            rows.append({"project": project, "title": p["title"], "new": p["new"], "id": r.get("id", ""), "status": r["status"],
                         "error": r.get("error", ""), "at": int(time.time())})
            made += r["status"] == "made"
            taken += r["status"] == "taken"
            bad += r["status"] == "bad"
        log(rows)
        print(f"  {min(i + BATCH, len(todo))}/{len(todo)}  made {made}  taken {taken}  bad {bad}")
        time.sleep(PAUSE)
    print(f"Done: made {made}, title taken {taken}, refused {bad}. Log: {LOG}")


def undo(project):
    done = sent()
    rows = [r for (proj, _), r in done.items() if proj == project and r["status"] == "made" and r.get("id")]
    n = 0
    for i in range(0, len(rows), 100):
        part = rows[i:i + 100]
        res = api("POST", "desk/import/undo", {"ids": [r["id"] for r in part]})
        gone = set(res.get("ids", []))
        n += len(gone)
        log([{**r, "status": "undone", "at": int(time.time())} for r in part if r["id"] in gone])
    print(f"{project}: asked {len(rows)}, deleted {n} (pages edited since were kept)")


# ---------- pictures and files ----------
FLOG = os.path.join(DIR, "files.jsonl")
SETTLED = ("ok", "hold")  # a held file stays held: only the owner lets it go
SBFILE = re.compile(r"https://scrapbox\.io/files/([0-9a-f]{24})\.([A-Za-z0-9]{1,8})")


def file_urls(project):
    made = {(r["project"], r["title"]) for r in sent().values() if r.get("status") == "made"}
    out = {}
    for pg in load(project) or []:
        if (project, pg["title"]) not in made:
            continue
        for l in pg["lines"]:
            for m in SBFILE.finditer(l):
                out[m.group(0)] = (m.group(1), m.group(2))
    return out


def files_done():
    out = {}
    if os.path.exists(FLOG):
        with open(FLOG) as f:
            for l in f:
                r = json.loads(l)
                out[r["url"]] = r
    return out


def put_file(sid, ext, data):
    req = urllib.request.Request(site() + f"/_/api/desk/import/file/{sid}.{ext}", data=data, method="PUT", headers={
        "Authorization": "Bearer " + key(), "X-RB": "1", "Content-Type": "application/octet-stream", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)


def flog(row):
    os.makedirs(DIR, exist_ok=True)
    with open(FLOG, "a") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def files(project):
    """A public project's files: from scrapbox.io straight to Rhizome Box."""
    done = files_done()
    todo = {u: v for u, v in file_urls(project).items() if done.get(u, {}).get("status") not in SETTLED}
    print(f"{project}: {len(todo)} files to move")
    for u, (sid, ext) in todo.items():
        try:
            move(u, sid, ext, _get(u), project=project)
        except Exception as e:
            flog({"url": u, "project": project, "status": "fail", "error": str(e)[:200]})
            print("  fail", u, str(e)[:80])
        time.sleep(0.3)


def files_from(path):
    """Files read in the browser (private projects): a JSON {url: base64} file."""
    import base64
    with open(path) as f:
        got = json.load(f)
    done = files_done()
    for u, b64 in got.items():
        m = SBFILE.fullmatch(u)
        if not m or done.get(u, {}).get("status") in SETTLED:
            continue
        if not b64:
            flog({"url": u, "status": "fail", "error": "not readable in the browser"})
            continue
        move(u, m.group(1), m.group(2), base64.b64decode(b64))
    print("sent from", path)


def files_zip(path):
    """Files read in the browser and packed in a zip (names <scrapbox id>.<ext>)."""
    import zipfile
    done = files_done()
    n = 0
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            m = re.fullmatch(r"([0-9a-f]{24})\.([A-Za-z0-9]{1,8})", name)
            if not m:
                continue
            u = "https://scrapbox.io/files/" + name
            if done.get(u, {}).get("status") in SETTLED:
                continue
            data = z.read(name)
            try:
                n += move(u, m.group(1), m.group(2), data)
            except Exception as e:
                flog({"url": u, "status": "fail", "error": str(e)[:200]})
                print("  fail", name, str(e)[:80])
    print(f"sent {n} from {path}")


def clean_jpeg(b):
    """The same picture without Exif, XMP and IPTC (place, camera); only the orientation is kept. No re-encoding.
    None when the bytes are not a JPEG this can read."""
    import struct
    if b[:2] != b"\xff\xd8":
        return None
    i, keep, orient = 2, [], 1
    while i + 4 <= len(b):
        if b[i] != 0xFF:
            return None
        mark = b[i + 1]
        if mark == 0xFF:
            i += 1
            continue
        if mark == 0xDA:
            break
        n = struct.unpack(">H", b[i + 2:i + 4])[0]
        seg = b[i:i + 2 + n]
        if mark == 0xE1 and seg[4:10] == b"Exif\0\0":
            t = seg[10:]
            e = "<" if t[:2] == b"II" else ">"
            try:
                o = struct.unpack(e + "I", t[4:8])[0]
                for k in range(struct.unpack(e + "H", t[o:o + 2])[0]):
                    q = o + 2 + 12 * k
                    if struct.unpack(e + "H", t[q:q + 2])[0] == 0x0112:
                        orient = struct.unpack(e + "H", t[q + 8:q + 10])[0]
            except struct.error:
                pass
        elif mark not in (0xE1, 0xED, 0xFE):
            keep.append(seg)
        i += 2 + n
    else:
        return None
    # cut at the end of the picture: phones append a second picture with its own Exif after it
    end, j = len(b), i
    while True:
        j = b.find(b"\xff", j + 2)
        if j < 0 or j + 1 >= len(b):
            break
        if b[j + 1] == 0xD9:
            end = j + 2
            break
        if b[j + 1] not in (0x00, 0xFF) and not 0xD0 <= b[j + 1] <= 0xD7:
            j += struct.unpack(">H", b[j + 2:j + 4])[0]
    exif = b""
    if 2 <= orient <= 8:
        t = b"Exif\0\0MM\0*\0\0\0\x08\0\x01\x01\x12\0\x03\0\0\0\x01" + struct.pack(">H", orient) + b"\0\0\0\0\0\0"
        exif = b"\xff\xe1" + struct.pack(">H", len(t) + 2) + t
    return b"\xff\xd8" + exif + b"".join(keep) + b[i:end]


def clean_png(b):
    """The same PNG without its Exif and text chunks (place, camera, XMP). The picture data is not touched."""
    import struct
    i, out = 8, [b[:8]]
    while i + 12 <= len(b):
        n = struct.unpack(">I", b[i:i + 4])[0]
        if i + 12 + n > len(b):
            return None
        kind = b[i + 4:i + 8]
        if kind not in (b"eXIf", b"tEXt", b"iTXt", b"zTXt"):
            out.append(b[i:i + 12 + n])
        i += 12 + n
        if kind == b"IEND":
            return b"".join(out)
    return None


def has_place(b):
    """Any sign of a place in the bytes: a GPS block in Exif, GPS or location in XMP, a video's location."""
    import struct
    for m, l in ((b"Exif\0\0", 6), (b"eXIf", 4), (b"EXIF", 8)):
        i = b.find(m)
        while i >= 0:
            t = b[i + l:]
            if t[:4] in (b"II*\0", b"MM\0*"):
                e = "<" if t[:2] == b"II" else ">"
                try:
                    o = struct.unpack(e + "I", t[4:8])[0]
                    for k in range(struct.unpack(e + "H", t[o:o + 2])[0]):
                        if struct.unpack(e + "H", t[o + 2 + 12 * k:o + 4 + 12 * k])[0] == 0x8825:
                            return True
                except struct.error:
                    return True  # cannot be read: treat as a place
            i = b.find(m, i + l)
    if b[4:8] == b"ftyp" and b"\xa9xyz" in b:  # only in a video: four bytes can turn up by chance in a picture's data
        return True
    return any(x in b for x in (b"exif:GPS", b"photoshop:City", b"Iptc4xmpCore:Location", b"location.ISO6709"))


def prepare(b):
    """The bytes to send, judged by what they are and not by their ending. None = do not send, hold it."""
    if b[:2] == b"\xff\xd8":
        return clean_jpeg(b)
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return clean_png(b)
    return None if has_place(b) else b


def move(u, sid, ext, data, **more):
    """Clean, send and note one file. "checked" is what relink asks for."""
    c = prepare(data)
    if not c:
        flog({"url": u, "status": "hold", "error": "place data could not be removed", **more})
        print("  held", u)
        return False
    r = put_file(sid, ext, c)
    if r.get("had"):
        # an earlier copy is there and stays; it may not be the cleaned one
        flog({"url": u, "status": "hold", "error": "a copy was there before; not checked", "to": r["url"], **more})
        print("  held (already there)", u)
        return False
    flog({"url": u, "status": "ok", "to": r["url"], "size": len(c), "checked": True, **more})
    return True


def audit(paths):
    """Files moved before every file was checked on the way: look at the bytes, then mark them checked or hold them."""
    import zipfile
    zips = {}
    for z in (zipfile.ZipFile(x) for x in paths):
        zips.update({n: z for n in z.namelist()})
    good = held = 0
    for u, r in list(files_done().items()):
        if r.get("status") != "ok" or r.get("checked"):
            continue
        name = u.rsplit("/", 1)[1]
        try:
            b = zips[name].read(name) if name in zips else _get(u)
            if r.get("clean"):
                b = clean_jpeg(b)
            why = "size differs from what was sent" if not b or len(b) != r.get("size") else "place data" if has_place(b) else ""
        except Exception as e:
            why = str(e)[:200]
        if why:
            held += 1
            print("  held", name, why)
            flog({**r, "status": "hold", "error": why})
        else:
            good += 1
            flog({**r, "checked": True})
    print(f"checked {good}, held {held}")


def relink():
    ok = [(u, r["to"]) for u, r in files_done().items() if r.get("status") == "ok" and r.get("checked")]
    pages = 0
    for i in range(0, len(ok), 100):
        res = api("POST", "desk/import/relink", {"pairs": ok[i:i + 100]})
        pages += res.get("pages", 0)
    print(f"relinked {len(ok)} files on {pages} page updates")


def drop_old():
    """Delete the first copies that cleaning replaced (the server refuses any that a page still uses)."""
    n = kept = 0
    for r in files_done().values():
        if not r.get("old"):
            continue
        try:
            api("DELETE", "desk/import/file/" + r["old"].rsplit("/", 1)[1])
            n += 1
        except urllib.error.HTTPError as e:
            kept += 1
            print("  kept", r["old"], e.code)
    print(f"deleted {n} replaced copies, kept {kept}")


def main(a):
    if len(a) >= 2 and a[0] == "fetch":
        fetch(a[1])
    elif a and a[0] == "plan":
        show(a[1] if len(a) > 1 else None)
    elif len(a) >= 2 and a[0] == "run":
        run(a[1])
    elif len(a) >= 2 and a[0] == "files":
        files(a[1])
    elif len(a) >= 2 and a[0] == "files-from":
        files_from(a[1])
    elif len(a) >= 2 and a[0] == "files-zip":
        files_zip(a[1])
    elif a and a[0] == "audit":
        audit(a[1:])
    elif a and a[0] == "drop-old":
        drop_old()
    elif a and a[0] == "relink":
        relink()
    elif a and a[0] == "file-urls":
        print(json.dumps(sorted(u for p in a[1:] for u in file_urls(p))))
    elif len(a) >= 2 and a[0] == "undo":
        undo(a[1])
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
