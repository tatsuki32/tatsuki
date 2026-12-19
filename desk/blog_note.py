#!/usr/bin/env python3
"""Tatsuki's Desk — a Tany Blog post goes to note on the same day.

When a post is queued in tany.im/blog/admin, the Mac makes it ready (blog_admin, 2 hours before its slot). At that
moment this module also saves a note draft of it. The note is a trailer (予告編, 2026-12-19): the opening of the post
(up to TEASER_MAX characters and TEASER_PICS photos), the headings the rest covers, and the link to the full post on
the blog; the cover is cut to note's 1280x670. One draft per post, ever (desk/data/blog/admin/note.json keeps
slug -> note id). `trailer <slug>` rewrites an existing note (draft or published) to the trailer form.

When the blog post is live, Desk publishes the trailer on note itself (Tatsuki's decision, 2026-12-19: "君が送って")
and then tells the owner once on the Mac and Telegram, with the note link. `watch` (4747 only, every 30 minutes)
compares the live blog posts from START on with note.json, so a post published any way (the admin page, or
`blog.py deploy` from the Mac) gets its note: draft if missing, then publish. Before publishing it checks that the
blog page answers 200 and that the note text is a trailer (short, with the blog link). note's publishing call is
not public (note_post.publish); when it fails, the note stays a draft, the reason goes to note.json and the owner
is told once. BLOGADMIN_NOTE=0 stops all of it.

A failure here never stops the blog post: it is written to note.json as `error` and the blog goes on.

  python3 desk/blog_note.py make <slug>       make the note draft of a post now (once; again with --force)
  python3 desk/blog_note.py trailer <slug>    rewrite that post's note to the trailer form (saved as a draft
                                              revision; a published note changes only when 更新する is pressed)
  python3 desk/blog_note.py link <slug> <note key>   remember a draft made by hand
  python3 desk/blog_note.py sweep             do now what watch does (make and publish the missing notes)
  python3 desk/blog_note.py status
"""
import html
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import blog  # noqa: E402

STATE = os.path.join(blog.DATA, "admin", "note.json")
START = "2026-12-11"  # posts before this came from note (or were moved from it) and get no trailer
EVERY = 1800
EDIT = "https://editor.note.com/notes/{key}/edit/"


def _load():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(s):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)


TEASER_MAX = 1200  # characters of the post's own words on note; the rest is on the blog
TEASER_PICS = 2     # photos on note at most


def _plain_len(md):
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", md)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    return len(re.sub(r"[#>*_`\-\s]", "", t))


def note_text(body, url, title=""):
    """The note version is a trailer (予告編), not the whole post (Tatsuki's decision, 2026-12-19): the opening of
    the post in its own words, at most TEASER_MAX characters and TEASER_PICS photos, then what the rest covers and
    the link to the full post on the blog. Footnotes and hashtag lines never go to note."""
    defs = re.findall(r"^\[\^(\d+)\]:", body, re.M)
    body = re.sub(r"^\[\^\d+\]:.*$\n?", "", body, flags=re.M)
    body = re.sub(r"\[\^(\d+)\]", "", body)
    body = re.sub(r"^#\S+(\s+#\S+)*\s*$", "", body, flags=re.M)
    pics_all = len(re.findall(r"^!\[[^\]]*\]\(img/[^)]+\)\s*$", body, re.M))
    paras = [p.strip() for p in re.split(r"\n\s*\n", body.strip()) if p.strip()]
    keep, used, pics, rest = [], 0, 0, []
    stop = False
    for p in paras:
        is_pic = bool(re.match(r"^!\[[^\]]*\]\(img/[^)]+\)\s*$", p))
        is_head = p.startswith("## ")
        if stop:
            if is_head:
                rest.append(p[3:].strip())
            continue
        if is_pic:
            if pics < TEASER_PICS:
                keep.append(p)
                pics += 1
            continue
        n = _plain_len(p)
        heads_kept = sum(1 for k in keep if k.startswith("## "))
        # the opening, plus the first section only when the opening is short; never past TEASER_MAX
        if (is_head and (heads_kept >= 1 or used >= 400)) or (used and used + n > TEASER_MAX):
            stop = True
            if is_head:
                rest.append(p[3:].strip())
            continue
        keep.append(p)
        used += n
    while keep and (keep[-1].startswith("## ") or keep[-1].startswith("!")):
        keep.pop()  # never end the trailer on a bare heading or picture
    out = f"この記事は予告編です。全文はブログに置いています → {url}\n\n" + "\n\n".join(keep) + "\n\n"
    out += "---\n\n## 続きはブログで\n\n"
    if rest:
        out += "この先で書いてること：\n\n" + "\n".join(f"- {h}" for h in rest[:8]) + "\n\n"
    extra = []
    if pics_all > pics:
        extra.append(f"写真{pics_all}枚")
    if defs:
        extra.append(f"出典{len(defs)}件")
    out += ("・".join(extra) + "つきの" if extra else "") + f"全文はこちら → {url}\n"
    return out


def blocks(text):
    """Splits the text into ("md", text) and ("img", caption, file) in order."""
    out, buf = [], []
    for line in text.split("\n"):
        m = re.match(r"^!\[([^\]]*)\]\(img/([^)]+)\)\s*$", line)
        if m:
            if buf:
                out.append(("md", "\n".join(buf)))
                buf = []
            out.append(("img", m.group(1), m.group(2)))
        else:
            buf.append(line)
    if buf:
        out.append(("md", "\n".join(buf)))
    return out


def cover(src, dst):
    """note's header picture must be 1280x670: cut from the middle of the post's cover."""
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return _cover_sips(src, dst)
    im = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
    w, h = im.size
    want = 670 / 1280
    if h / w > want:
        ch = int(w * want)
        top = max(0, min(h - ch, int(h * 0.45) - ch // 2))
        im = im.crop((0, top, w, top + ch))
    else:
        cw = int(h / want)
        left = (w - cw) // 2
        im = im.crop((left, 0, left + cw, h))
    im.resize((1280, 670)).save(dst, "JPEG", quality=88)
    return dst


def _cover_sips(src, dst):
    import subprocess
    r = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", src], capture_output=True, text=True)
    nums = [int(x) for x in re.findall(r"pixel(?:Width|Height):\s*(\d+)", r.stdout)]
    if len(nums) != 2:
        return None
    w, h = nums
    ch = min(h, int(w * 670 / 1280))
    cw = min(w, int(ch * 1280 / 670))
    subprocess.run(["sips", "-c", str(ch), str(cw), src, "--out", dst], capture_output=True)
    subprocess.run(["sips", "-z", "670", "1280", dst], capture_output=True)
    return dst if os.path.exists(dst) else None


def _body(slug, np):
    """(post, img folder, note HTML) of the trailer, photos uploaded to note."""
    md = os.path.join(blog.POSTS, slug + ".md")
    folder = os.path.join(blog.POSTS, slug, "img")
    p = blog.read_post(md)
    url = f"{blog.BASE}/blog/{slug}/"
    parts = []
    for b in blocks(note_text(p["body"], url, p.get("title") or "")):
        if b[0] == "md":
            parts.append(np.to_html(b[1]))
            continue
        path = os.path.join(folder, b[2])
        if not os.path.exists(path):
            continue
        u = np.upload_image(path)
        parts.append(np._tag("figure", f'<img src="{html.escape(u, quote=True)}" alt=""><figcaption>{html.escape(b[1])}</figcaption>'))
    return p, folder, "".join(parts)


def trailer(slug, np=None):
    """Rewrites the note already made for this post into the trailer form, on the same note. It is saved as a
    draft revision: a draft stays a draft, and a published note shows the new text only after 更新する is pressed
    on note (Desk never publishes)."""
    if np is None:
        import note_post as np  # noqa: N813
    s = _load()
    rec = s.get(slug) or {}
    if not rec.get("key"):
        raise RuntimeError(f"no note for {slug}")
    nid = rec.get("id")
    if not nid:
        _, v = np._req("GET", f"{np.API}/v3/notes/{rec['key']}")
        nid = (v.get("data") or {}).get("id")
        if not nid:
            raise RuntimeError("note did not say the id of " + rec["key"])
    p, _, body = _body(slug, np)
    title = (p.get("title") or slug).strip()[:100]
    plain = re.sub(r"<[^>]+>", "", body)
    np._req("POST", f"{np.API}/v1/text_notes/draft_save?id={int(nid)}&is_temp_saved=true",
            {"body": body, "body_length": len(plain), "name": title, "index": False, "is_lead_form": False}, editor=True)
    s = _load()
    s.setdefault(slug, {}).update(id=int(nid), trailer=int(time.time() * 1000))
    _save(s)
    return s[slug]


def make(slug, force=False, np=None):
    """Saves the post as a note draft once. Returns the record {id, key, edit, at} (or the old one)."""
    s = _load()
    if s.get(slug, {}).get("key") and not force:
        return s[slug]
    if np is None:
        import note_post as np  # noqa: N813
    p, folder, body = _body(slug, np)
    title = (p.get("title") or slug).strip()[:100]
    me = np.me()
    _, v = np._req("POST", f"{np.API}/v1/text_notes?user_id={me['id']}",
                   {"body": "<p></p>", "body_length": 0, "name": title, "index": False, "is_lead_form": False}, editor=True)
    d = v.get("data") or v
    n = d.get("note") or d.get("text_note") or d
    nid = n.get("id") or d.get("note_id")
    if not nid:
        raise RuntimeError("note did not make a draft")
    key = n.get("key") or d.get("note_key") or f"n{nid}"
    plain = re.sub(r"<[^>]+>", "", body)
    np._req("POST", f"{np.API}/v1/text_notes/draft_save?id={int(nid)}&is_temp_saved=true",
            {"body": body, "body_length": len(plain), "name": title, "index": False, "is_lead_form": False}, editor=True)
    cov = (p.get("image") or "").replace("img/", "")
    if cov and os.path.exists(os.path.join(folder, cov)):
        tmp = os.path.join(blog.DATA, "admin", f".note-cover-{slug}.jpg")
        os.makedirs(os.path.dirname(tmp), exist_ok=True)
        try:
            if cover(os.path.join(folder, cov), tmp):
                np.set_eyecatch(nid, tmp)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
    rec = {"id": int(nid), "key": key, "edit": EDIT.format(key=key), "at": int(time.time() * 1000)}
    s = _load()
    s[slug] = rec
    _save(s)
    return rec


def ensure(slug, np=None):
    """Called by blog_admin when a post is made ready. Never raises."""
    try:
        return make(slug, np=np)
    except Exception as e:  # noqa: BLE001 - the blog goes on whatever note does
        s = _load()
        s.setdefault(slug, {})["error"] = str(e)[:300]
        _save(s)
        print(f"blog_note: {slug}: {e}", flush=True)
        return None


def _live(url):
    import urllib.error
    import urllib.request
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "tatsuki-desk"}), timeout=20) as r:
            return r.status == 200
    except (urllib.error.URLError, OSError):
        return False


def _tell(text, mac=None, tg=None):
    try:
        if mac is None:
            import notify
            mac = notify.show_mac
        mac({"title": "note", "body": text.split("\n")[0][:120], "tier": "now"})
    except Exception:  # noqa: BLE001
        pass
    try:
        if tg is None:
            import tg_notify
            tg = tg_notify.send_telegram
        tg(text)
    except Exception:  # noqa: BLE001
        pass


def is_trailer(htmlbody, url):
    """The last check before anything goes public on note: short, and points to the blog post."""
    plain = re.sub(r"<[^>]+>", "", htmlbody or "")
    return url in (htmlbody or "") and "続きはブログで" in plain and len(plain) < TEASER_MAX * 4


def publish(slug, title="", np=None, mac=None, tg=None, live=None):
    """Publishes the post's note trailer (making the draft first if there is none). Once per post. Returns the note
    URL, or None when it could not (the reason is in note.json; the owner is told once)."""
    if os.environ.get("BLOGADMIN_NOTE", "1") == "0":
        return None
    rec = _load().get(slug) or {}
    if rec.get("posted"):
        return rec["posted"]
    if np is None:
        import note_post as np  # noqa: N813
    url = f"{blog.BASE}/blog/{slug}/"
    title = title or slug
    try:
        if not (live or _live)(url):
            raise RuntimeError("the blog page does not answer yet")
        if not rec.get("key"):
            rec = make(slug, np=np)
        elif not rec.get("trailer") and rec.get("at", 0) < 1797670000000:
            rec = trailer(slug, np=np)  # made before 2026-12-19 as the whole post
        d = np.note_info(rec["key"], draft=True)
        body = (d.get("note_draft") or {}).get("body") or d.get("body") or ""
        if d.get("status") != "published" and not is_trailer(body, url):
            raise RuntimeError("the note text is not a trailer; not published")
        link = d.get("status") == "published" and f"https://note.com/{np.me()['urlname']}/n/{rec['key']}" or np.publish(rec["key"])
    except Exception as e:  # noqa: BLE001 - the blog goes on whatever note does
        reason = str(e)[:300]
        s = _load()
        r = s.setdefault(slug, {})
        first = r.get("error") != reason
        r["error"] = reason
        _save(s)
        if first:
            _tell(f"note に「{title}」を出せませんでした（{reason}）。下書きのまま残っています。", mac, tg)
        print(f"blog_note: {slug}: {reason}", flush=True)
        return None
    s = _load()
    r = s.setdefault(slug, {})
    r.update(posted=link, postedAt=int(time.time() * 1000), told=int(time.time() * 1000))
    r.pop("error", None)
    _save(s)
    _tell(f"note に予告編を投稿しました：「{title}」\n{link}\n全文のブログ → {url}", mac, tg)
    return link


def published(slug, title, mac=None, tg=None):
    """Called by blog_admin right after the blog post went live: the note trailer and the X set go out now."""
    link = publish(slug, title, mac=mac, tg=tg)
    try:
        import blog_x
        blog_x.post(slug, title, mac=mac, tg=tg)
    except Exception as e:  # noqa: BLE001
        print("blog_x:", e, flush=True)
    return link


def pending():
    """Live blog posts from START on whose note is not out yet."""
    s = _load()
    return [p for p in blog.posts() if str(p.get("date", "")) >= START and not (s.get(p["slug"]) or {}).get("posted")]


def sweep(np=None, mac=None, tg=None, live=None):
    return {p["slug"]: publish(p["slug"], p.get("title") or "", np=np, mac=mac, tg=tg, live=live) for p in pending()}


def watch():
    time.sleep(240)
    last = {}
    while True:
        try:
            for slug, link in sweep().items():
                if link != last.get(slug):
                    print("blog_note:", slug, link, flush=True)
                last[slug] = link
        except Exception as e:  # noqa: BLE001
            print("blog_note:", e, flush=True)
        try:
            import blog_x  # X: the set of two for each new post (desk/blog_x.py)
            blog_x.sweep()
        except Exception as e:  # noqa: BLE001
            print("blog_x:", e, flush=True)
        time.sleep(EVERY)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["make"] and len(a) >= 2:
        print(json.dumps(make(a[1], force="--force" in a), ensure_ascii=False))
    elif a[:1] == ["trailer"] and len(a) == 2:
        print(json.dumps(trailer(a[1]), ensure_ascii=False))
    elif a[:1] == ["link"] and len(a) == 3:
        s = _load()
        s[a[1]] = {"id": 0, "key": a[2], "edit": EDIT.format(key=a[2]), "at": int(time.time() * 1000)}
        _save(s)
        print(json.dumps(s[a[1]], ensure_ascii=False))
    elif a[:1] == ["sweep"]:
        print(json.dumps(sweep(), ensure_ascii=False, indent=1))
    elif a[:1] == ["status"]:
        print(json.dumps(_load(), ensure_ascii=False, indent=1))
    else:
        print(__doc__)
        sys.exit(1)
