#!/usr/bin/env python3
"""Tatsuki's Desk — the Mac side of tany.im/blog/admin: queued posts become real Tany Blog posts at their slot.

The admin page (desk/data/tany/site/blogadmin.js, outside git) keeps drafts and the weekly queue in D1 and photos in R2.
Every 5 minutes (server.py, port 4747 only) this:
  1. sends the list of published posts and two of them as Claude's examples (once an hour),
  2. takes the queued posts whose slot is within 2 hours: writes desk/data/blog/posts/<slug>.md with
     `publish_at:` (blog.py leaves it out of the site until then), the photos (metadata stripped again) and the
     translations into every language of blog.LANG_NAMES (Claude Sonnet; cached by the text, so a re-take costs nothing),
  3. at the slot: builds the site, deploys it, checks the page answers, and tells the Worker (which mails the owner).
When a post is made ready it is also saved as a note draft, and at the slot the owner is told to press 投稿する on note
(blog_note.py; BLOGADMIN_NOTE=0 turns it off).
A post more than 12 hours late (the Mac was off) is not published: the Worker moves it to the next open slot.
A post taken back to drafts, or moved later, has its files removed again until it is due.
Requirements: https://claude.ai/artifact/CwcfWBobbiGCMNeHYLJhvN

  python3 desk/blog_admin.py status | once | library
  python3 desk/blog_admin.py draft <post.md> [photo folder] [--into <id>]   a new draft (or that draft rewritten)
  python3 desk/blog_admin.py queue <id>   put that draft in the next free slot (only when the owner asked) in the admin page (for the owner to finish and queue)
  python3 desk/blog_admin.py translate <slug> [--force]   write the 7 translations of a post made on the Mac
Keys: keychain tatsuki-desk-blogadmin (= the Worker's BLOG_KEY); Claude's key is lifelog.api_key(). Tests use BLOGADMIN_URL and
BLOGADMIN_KEY, DESK_BLOG_DIR / DESK_TANY_SITE for the folders, BLOGADMIN_DEPLOY=echo and BLOGADMIN_FAKE_AI=1.
"""
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
sys.path.append(os.path.dirname(os.path.abspath(__file__))) if os.path.dirname(os.path.abspath(__file__)) not in sys.path else None
import claude_max  # noqa: E402  Claude calls go through Claude Code (Max), not the paid API (2026-12-18)
claude_max.install()

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import blog  # noqa: E402
import blog_note  # noqa: E402

JST = timezone(timedelta(hours=9))
AHEAD = 2 * 3600            # take a post this long before its slot
LATE = 12 * 3600            # later than this, the post goes to the next slot instead
EVERY = 300
LIBRARY_EVERY = 3600
MARK = "（出典が要る）"
MODEL = "claude-sonnet-5-5"
KEYCHAIN = "tatsuki-desk-blogadmin"
STATE = os.path.join(blog.DATA, "admin", "state.json")
CACHE = os.path.join(blog.DATA, "admin", "tr")
LOCK = threading.Lock()


def _url():
    return (os.environ.get("BLOGADMIN_URL") or blog.BASE).rstrip("/")


def _key():
    v = os.environ.get("BLOGADMIN_KEY")
    if v:
        return v
    if os.environ.get("DESK_BLOG_DIR"):
        return ""  # tests never read the keychain
    try:
        r = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN, "-w"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def api(method, path, body=None, raw=False):
    key = _key()
    if not key:
        raise RuntimeError("no key (keychain tatsuki-desk-blogadmin)")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(_url() + "/blog/api/desk/" + path, data=data, method=method,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "tatsuki-desk"})
    with urllib.request.urlopen(req, timeout=60) as r:
        out = r.read()
    return out if raw else json.loads(out or b"{}")


def _load():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except (OSError, ValueError):
        return {"prepared": {}, "library": 0, "last": 0, "error": ""}


def _save(s):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)


# ---------- the published list, for the admin page and Claude's examples ----------

def library():
    ps = blog.posts()
    out = [{"slug": p["slug"], "title": p.get("title", ""), "date": p.get("date", ""), "url": f"{blog.BASE}/blog/{p['slug']}/", "lead": p.get("lead", "")} for p in ps]
    # the two longest posts written by hand show Claude the voice; posts from the admin page are not used as examples
    mine = [p for p in ps if not p.get("admin")]
    ex = sorted(mine, key=lambda p: -len(p["body"]))[:2]
    api("PUT", "library", {"posts": out, "examples": [f"# {p.get('title', '')}\n\n{p['body'][:8000]}" for p in ex]})
    return len(out)


# ---------- files of one post ----------

def _paths(slug):
    return os.path.join(blog.POSTS, slug + ".md"), os.path.join(blog.POSTS, slug)


def _memo_credit(memo):
    """The cover's credit rides in the draft's private memo as an "image_credit: ..." line, because the
    Worker keeps only its own meta keys."""
    m = re.search(r"^image_credit: (.+)$", memo or "", re.M)
    return m.group(1).strip() if m else ""


def _front(d, slot):
    m = d.get("meta") or {}
    day = datetime.fromtimestamp(slot / 1000, JST)
    lines = ["---", f"title: {d['title'].strip()}", f"slug: {d['slug']}", f"date: {day:%Y-%m-%d}", f"updated: {day:%Y-%m-%d}"]
    for k in ("place", "when", "cost", "days", "lead", "image"):
        lines.append(f"{k}: {(m.get(k) or '').strip()}")
    credit = (m.get("image_credit") or "").strip() or _memo_credit(d.get("memo"))
    if credit and (m.get("image") or "").strip():  # a free photo's author and license (2026-12-19)
        lines.append(f"image_credit: {credit}")
    lines += [f"publish_at: {day.isoformat(timespec='minutes')}", f"admin: {d['id']}", "---"]
    return "\n".join(lines) + "\n"


def _clean_body(body):
    n = body.count(MARK)
    body = body.replace(MARK, "")
    return body.strip() + "\n", n


def _remove(slug, keep_cache=True):
    md, folder = _paths(slug)
    for p in [md] + [os.path.join(blog.I18N, lang, slug + ".md") for lang, _, _ in blog.LANG_NAMES if lang != "ja"]:
        if os.path.exists(p):
            os.remove(p)
    if os.path.isdir(folder):
        shutil.rmtree(folder)


def _owner(slug):
    md, _ = _paths(slug)
    if not os.path.exists(md):
        return None
    return blog.read_post(md).get("admin") or "hand"


# ---------- translations ----------

TR_RULES = """You translate one post of Tany Blog (a Japanese travel and life blog) into {name}.
Rules:
- Translate the whole post. Leave nothing out and add nothing.
- Output the file only: the same front matter block between --- lines, then the body. No comments before or after.
- Front matter: translate only title, place, when, cost, days, lead. Copy slug, date, updated, image, publish_at, admin as they are. Write `tags:` empty.
- Keep the Markdown as it is: "## " and "### " headings, "- " lists, "> " quotes, **bold**, links [text](url) (translate the text, keep the url),
  pictures ![caption](img/...) (translate the caption, keep the path), footnote marks [^n] exactly where they are.
- Footnote lines "[^n]: title | url | YYYY.MM.DD に確認": translate the title and "に確認" (checked on), keep the url and the date.
- Delete lines that are only hashtags.
- Money: readers abroad do not know yen, so write amounts in US dollars. Turn every yen amount (円, 万円, ¥, also in cost and the front matter)
  into dollars at 1 USD = {usd_jpy} JPY, rounded the way a person would say it ("about $35", "about $1,300", "about $20,000"),
  and keep the yen after it in brackets: "about $35 (¥5,000)". Amounts in other currencies stay as they are.
- Natural, plain {name}, in the writer's first person."""

# Yen per dollar for the translations (2026-12-08: Tatsuki asked for dollars, yen is hard to read abroad).
# site.json "usd_jpy" wins when set.
USD_JPY = 150


def usd_jpy():
    try:
        v = float(blog.conf().get("usd_jpy") or 0)
    except Exception:
        v = 0
    return v if 50 < v < 500 else USD_JPY


def _claude(system, text):
    if os.environ.get("BLOGADMIN_FAKE_AI") == "1":
        return f"FAKE\n{text}"
    import lifelog
    key = lifelog.api_key()
    if not key:
        raise RuntimeError("no Claude key")
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", method="POST",
                                 data=json.dumps({"model": MODEL, "max_tokens": 64000, "system": system, "messages": [{"role": "user", "content": text}]}).encode(),
                                 headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json", "user-agent": "tatsuki-desk"})
    with urllib.request.urlopen(req, timeout=900) as r:
        j = json.loads(r.read())
    return "".join(c.get("text", "") for c in j.get("content", []) if c.get("type") == "text").strip()


def _translate_one(lang, name, src):
    for _ in range(2):
        out = _claude(TR_RULES.format(name=name, usd_jpy=f"{usd_jpy():g}"), src)
        if out.startswith("FAKE\n"):
            out = out[5:].replace("title: ", f"title: [{lang}] ", 1)
        out = re.sub(r"^```[a-z]*\n|\n```\s*$", "", out.strip()) + "\n"
        if out.startswith("---") and out.count("[^") == src.count("[^") and out.count("![") == src.count("!["):
            out = re.sub(r"^tags:.*$", "tags:", out, count=1, flags=re.M)
            return out
    return ""


def translate(d, src):
    """lang -> file text, from the cache when the Japanese file is the same."""
    h = hashlib.sha256(src.encode()).hexdigest()[:16]
    folder = os.path.join(CACHE, d["id"])
    os.makedirs(folder, exist_ok=True)
    langs = [(l, n) for l, _, n in blog.LANG_NAMES if l != "ja"]
    out, todo = {}, []
    for lang, name in langs:
        p = os.path.join(folder, f"{lang}.{h}.md")
        if os.path.exists(p):
            out[lang] = open(p, encoding="utf-8").read()
        else:
            todo.append((lang, name, p))
    with ThreadPoolExecutor(max_workers=4) as ex:
        for (lang, name, p), text in zip(todo, ex.map(lambda t: _safe_tr(t[0], t[1], src), todo)):
            if text:
                with open(p, "w", encoding="utf-8") as f:
                    f.write(text)
                out[lang] = text
    return out


def _safe_tr(lang, name, src):
    try:
        return _translate_one(lang, name, src)
    except Exception as e:  # one language failing does not stop the post
        print(f"blog_admin: {lang} translation failed: {e}", flush=True)
        return ""


def translate_post(slug, force=False):
    """Writes i18n/<lang>/<slug>.md for every language that has none yet (or all, with force).
    For posts written on the Mac, such as the monthly packing list. Returns {lang: "ok"|"failed"|"kept"}."""
    md, _ = _paths(slug)
    src = open(md, encoding="utf-8").read()
    langs = [(l, n) for l, _, n in blog.LANG_NAMES if l != "ja"]
    res, todo = {}, []
    for lang, name in langs:
        p = os.path.join(blog.I18N, lang, slug + ".md")
        if os.path.exists(p) and not force:
            res[lang] = "kept"
        else:
            todo.append((lang, name, p))
    with ThreadPoolExecutor(max_workers=4) as ex:
        for (lang, name, p), text in zip(todo, ex.map(lambda t: _safe_tr(t[0], t[1], src), todo)):
            if text:
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w", encoding="utf-8") as f:
                    f.write(text)
            res[lang] = "ok" if text else "failed"
    return res


def prepare(d):
    """Writes the post, its photos and translations. Returns (fixes, languages) or raises with the reason."""
    slug = d["slug"]
    if not re.fullmatch(r"[a-z0-9-]{3,60}", slug or ""):
        raise RuntimeError("the URL (slug) is not set")
    who = _owner(slug)
    if who and who != d["id"]:
        raise RuntimeError(f"a post with the URL {slug} already exists")
    body, fixes = _clean_body(d["body"])
    md, folder = _paths(slug)
    img = os.path.join(folder, "img")
    if os.path.isdir(folder):
        shutil.rmtree(folder)
    os.makedirs(img, exist_ok=True)
    for m in d.get("media") or []:
        name = m["name"]
        if not re.fullmatch(r"[0-9a-f]{10}\.jpg", name) or f"img/{name}" not in body + json.dumps(d.get("meta") or {}):
            continue  # photos not used in the text stay out
        raw = api("GET", f"media/{d['id']}/{name}", raw=True)
        if raw[:2] != b"\xff\xd8":
            raise RuntimeError(f"photo {name} is not a JPEG")
        with open(os.path.join(img, name), "wb") as f:
            f.write(blog.strip_meta(raw))
    src = _front(d, d["slot"]) + body
    os.makedirs(blog.POSTS, exist_ok=True)
    with open(md, "w", encoding="utf-8") as f:
        f.write(src)
    langs = translate(d, src)
    for lang, text in langs.items():
        os.makedirs(os.path.join(blog.I18N, lang), exist_ok=True)
        with open(os.path.join(blog.I18N, lang, slug + ".md"), "w", encoding="utf-8") as f:
            f.write(text)
    return fixes, sorted(langs)


def deploy():
    if os.environ.get("BLOGADMIN_DEPLOY") == "echo":
        return ""
    npx = shutil.which("npx") or ("/usr/local/bin/npx" if os.path.exists("/usr/local/bin/npx") else "/opt/homebrew/bin/npx")
    env = {**os.environ, "PATH": os.pathsep.join([os.path.dirname(npx), "/usr/local/bin", "/opt/homebrew/bin", os.environ.get("PATH", "/usr/bin:/bin")])}
    try:
        r = subprocess.run([npx, "--yes", "wrangler", "deploy"], cwd=blog.SITE, env=env, capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as e:
        return f"could not run wrangler: {e}"
    if r.returncode:
        return "deploy failed: " + " ".join((r.stderr or r.stdout or "").strip().splitlines()[-3:])[:300]
    return ""


def _live(url):
    if os.environ.get("BLOGADMIN_DEPLOY") == "echo":
        return True
    for _ in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "tatsuki-desk"}), timeout=20) as r:
                if r.status == 200:
                    return True
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(10)
    return False


# ---------- one round ----------

def once(now=None):
    with LOCK:
        return _once(now)


def _once(now=None):
    now_ms = int((now or time.time()) * 1000)
    s = _load()
    s["last"] = now_ms
    if now_ms - s.get("library", 0) > LIBRARY_EVERY * 1000:
        library()
        s["library"] = now_ms
    due = api("GET", f"due?ahead={AHEAD}").get("due", [])
    seen, done = set(), []
    for d in due:
        seen.add(d["id"])
        p = s["prepared"].get(d["id"])
        if p and p.get("slug") != d["slug"]:
            _remove(p["slug"])
            p = None
        late = now_ms - (d.get("slot") or now_ms)
        try:
            if d["status"] == "queued" and late > LATE * 1000:
                if p:
                    _remove(p["slug"])
                s["prepared"].pop(d["id"], None)
                api("POST", f"{d['id']}/state", {"state": "requeue"})
                done.append((d["id"], "requeued"))
                continue
            if not p or p.get("updated") != d["updated"] or p.get("slot") != d["slot"]:
                fixes, langs = prepare(d)
                p = s["prepared"][d["id"]] = {"slug": d["slug"], "updated": d["updated"], "slot": d["slot"], "fixes": fixes, "langs": langs}
                _save(s)
                if os.environ.get("BLOGADMIN_NOTE", "1") != "0":
                    blog_note.ensure(d["slug"])  # the same post as a note draft, once (never stops the blog)
            if late >= 0:
                if d["status"] == "queued":
                    api("POST", f"{d['id']}/state", {"state": "publishing"})
                blog.build()
                err = deploy()
                if err:
                    raise RuntimeError(err)
                url = f"{blog.BASE}/blog/{d['slug']}/"
                if not _live(url):
                    raise RuntimeError("the page did not answer after the deploy")
                api("POST", f"{d['id']}/state", {"state": "published", "url": url, "late": int(late / 1000) if late > 600000 else 0, "fixes": p.get("fixes", 0)})
                p["published"] = now_ms
                done.append((d["id"], "published"))
                if os.environ.get("BLOGADMIN_NOTE", "1") != "0":
                    blog_note.published(d["slug"], d.get("title") or d["slug"])  # Mac + Telegram: press 投稿する on note
        except Exception as e:
            reason = str(e)[:300]
            print(f"blog_admin: {d['id']} {d.get('slug')}: {reason}", flush=True)
            if p and not p.get("published"):
                _remove(p["slug"])
            s["prepared"].pop(d["id"], None)
            try:
                api("POST", f"{d['id']}/state", {"state": "failed", "error": reason})
            except Exception:
                pass
            done.append((d["id"], "failed: " + reason))
    # taken back to drafts or moved later: its files go away until it is due again (the translations stay cached)
    for i, p in list(s["prepared"].items()):
        if i not in seen and not p.get("published"):
            _remove(p["slug"])
            del s["prepared"][i]
        elif p.get("published") and now_ms - p["published"] > 7 * 864e5:
            del s["prepared"][i]
    s["error"] = ""
    _save(s)
    return done


def watch():
    time.sleep(90)
    while True:
        try:
            if _key():
                r = once()
                if r:
                    print("blog_admin:", r, flush=True)
        except Exception as e:
            s = _load()
            s["error"] = str(e)[:300]
            _save(s)
            print("blog_admin:", e, flush=True)
        time.sleep(EVERY)


# ---------- a draft started on the Mac (from a voice memo, say) ----------

def _orientation(data):
    """The EXIF orientation of a JPEG (1 = upright), read by hand: sips does not always report it."""
    i = data.find(b"Exif\x00\x00")
    if data[:2] != b"\xff\xd8" or i < 0:
        return 1
    t = data[i + 6:]
    e = "<" if t[:2] == b"II" else ">"
    try:
        off = struct.unpack(e + "I", t[4:8])[0]
        for k in range(struct.unpack(e + "H", t[off:off + 2])[0]):
            tag, _, _, val = struct.unpack(e + "HHI4s", t[off + 2 + 12 * k:off + 14 + 12 * k])
            if tag == 0x112:
                return struct.unpack(e + "H", val[:2])[0]
    except struct.error:
        pass
    return 1


# orientation -> sips steps that make the pixels upright (sips turns clockwise)
_TURN = {2: ["-f", "horizontal"], 3: ["-r", "180"], 4: ["-f", "vertical"], 5: ["-r", "90", "-f", "horizontal"],
         6: ["-r", "90"], 7: ["-r", "270", "-f", "horizontal"], 8: ["-r", "270"]}


def _jpeg(path):
    """Any photo -> an upright JPEG at most 1600 px on the long side, metadata stripped (sips, then strip_meta).
    The pixels are turned first, because stripping the metadata also drops the "turn me" tag."""
    import tempfile
    out = os.path.join(tempfile.mkdtemp(), "p.jpg")
    with open(path, "rb") as f:
        turn = _TURN.get(_orientation(f.read(256 * 1024)), [])
    r = subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "85", "-Z", "1600", *turn, path, "--out", out], capture_output=True, text=True)
    if r.returncode or not os.path.exists(out):
        raise RuntimeError(f"could not read the photo {path}")
    data = blog.strip_meta(open(out, "rb").read())
    if data[:2] != b"\xff\xd8":
        raise RuntimeError(f"not a JPEG after converting: {path}")
    return data


def _upload(draft_id, data):
    req = urllib.request.Request(_url() + f"/blog/api/desk/drafts/{draft_id}/media", data=data, method="POST",
                                 headers={"Authorization": f"Bearer {_key()}", "Content-Type": "image/jpeg", "User-Agent": "tatsuki-desk"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())["name"]


def draft(md_path, photo_dir="", into=""):
    """A post file (front matter + body) -> a new draft in tany.im/blog/admin (or, with into=<id>, that draft rewritten).
    Pictures written as ![..](img/<file>) are taken from photo_dir (or <md folder>/img), redrawn as JPEG, uploaded,
    and the text points at their new names."""
    p = blog.read_post(md_path)
    body = p.pop("body")
    meta = {k: p.get(k, "") for k in ("place", "when", "cost", "days", "lead")}
    memo = p.get("memo", "")
    if p.get("image_credit"):
        memo = (memo + "\n" if memo else "") + "image_credit: " + p["image_credit"]
    if into:
        r, did = {"slug": p.get("slug")}, into
    else:
        r = api("POST", "drafts", {"title": p.get("title", ""), "slug": p.get("slug", ""), "body": "", "memo": memo, "meta": meta})
        did = r["id"]
    folder = photo_dir or os.path.join(os.path.dirname(os.path.abspath(md_path)), "img")
    names = {}
    for ref in dict.fromkeys(re.findall(r"!\[[^\]]*\]\(img/([^)]+)\)", body + "\n![](img/" + (p.get("image") or "").replace("img/", "") + ")")):
        src = os.path.join(folder, ref)
        if ref and os.path.exists(src):
            names[ref] = _upload(did, _jpeg(src))
    for old, new in names.items():
        body = body.replace(f"(img/{old})", f"(img/{new})")
    img = (p.get("image") or "").replace("img/", "")
    if img in names:
        meta["image"] = "img/" + names[img]
    api("PUT", f"drafts/{did}", {"title": p.get("title", ""), "body": body.strip() + "\n", "meta": meta})
    return {"id": did, "slug": r.get("slug"), "photos": len(names), "url": _url() + "/blog/admin#d-" + did}


def status():
    s = _load()
    return {"key": bool(_key()), "last": s.get("last"), "error": s.get("error"), "prepared": s.get("prepared")}


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "draft" and len(a) >= 2:
        into = a[a.index("--into") + 1] if "--into" in a else ""
        rest = [x for i, x in enumerate(a) if x != "--into" and (i == 0 or a[i - 1] != "--into")]
        print(json.dumps(draft(rest[1], rest[2] if len(rest) > 2 else "", into), ensure_ascii=False, indent=1))
        sys.exit(0)
    if a and a[0] == "translate" and len(a) >= 2:  # python3 desk/blog_admin.py translate <slug> [--force]
        print(json.dumps(translate_post(a[1], "--force" in a), ensure_ascii=False))
        sys.exit(0)
    if a and a[0] == "queue" and len(a) == 2:  # only when the owner asked to post it
        print(json.dumps(api("POST", f"drafts/{a[1]}/queue", {}), ensure_ascii=False))
        sys.exit(0)
    if not a or a[0] not in ("status", "once", "library"):
        print(__doc__)
        sys.exit(1)
    print(json.dumps({"status": status, "once": once, "library": library}[a[0]](), ensure_ascii=False, indent=1))
