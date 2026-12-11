#!/usr/bin/env python3
"""Tatsuki's Desk — a Tany Blog post goes to note on the same day.

When a post is queued in tany.im/blog/admin, the Mac makes it ready (blog_admin, 2 hours before its slot). At that
moment this module also saves the post as a note draft: the same text with the photos in place, the footnotes as a
"出典" list, a line on top that points to the blog, and the cover cut to note's 1280x670. One draft per post, ever
(desk/data/blog/admin/note.json keeps slug -> note id).

When the blog post goes live, the owner gets a Mac notification and a Telegram message with the note editor's link,
so publishing on note is one press of 投稿する. Desk does not press it: note has no public API for publishing, and
note's own scheduled posting (予約投稿) needs note premium. (2026-12-11)

A failure here never stops the blog post: it is written to note.json as `error` and the blog goes on.

  python3 desk/blog_note.py make <slug>       make the note draft of a post now (once; again with --force)
  python3 desk/blog_note.py link <slug> <note key>   remember a draft made by hand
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


def note_text(body, url):
    """The blog's Markdown as note will take it: footnotes become a 出典 list, a hashtag-only line goes, and the
    first line points to the blog post."""
    defs = re.findall(r"^\[\^(\d+)\]:\s*(.+)$", body, re.M)
    body = re.sub(r"^\[\^\d+\]:.*$\n?", "", body, flags=re.M)
    body = re.sub(r"\[\^(\d+)\]", r"［\1］", body)
    body = re.sub(r"^#\S+(\s+#\S+)*\s*$", "", body, flags=re.M)
    out = f"写真多め・出典つきの元の記事はブログにも置いています → {url}\n\n" + body.strip() + "\n"
    if defs:
        rows = []
        for n, d in defs:
            parts = [x.strip() for x in d.split("|")]
            rows.append(f"- ［{n}］{parts[0]}" + (f" {parts[1]}" if len(parts) > 1 else ""))
        out += "\n## 出典\n\n" + "\n".join(rows) + "\n"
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


def make(slug, force=False, np=None):
    """Saves the post as a note draft once. Returns the record {id, key, edit, at} (or the old one)."""
    s = _load()
    if s.get(slug, {}).get("key") and not force:
        return s[slug]
    if np is None:
        import note_post as np  # noqa: N813
    md = os.path.join(blog.POSTS, slug + ".md")
    folder = os.path.join(blog.POSTS, slug, "img")
    p = blog.read_post(md)
    url = f"{blog.BASE}/blog/{slug}/"
    parts = []
    for b in blocks(note_text(p["body"], url)):
        if b[0] == "md":
            parts.append(np.to_html(b[1]))
            continue
        path = os.path.join(folder, b[2])
        if not os.path.exists(path):
            continue
        u = np.upload_image(path)
        parts.append(np._tag("figure", f'<img src="{html.escape(u, quote=True)}" alt=""><figcaption>{html.escape(b[1])}</figcaption>'))
    body = "".join(parts)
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


def message(slug, title):
    rec = _load().get(slug) or {}
    url = f"{blog.BASE}/blog/{slug}/"
    if rec.get("key"):
        return f"ブログに「{title}」を公開しました。\n{url}\n\nnote の下書きもできています。開いて「公開に進む」→「投稿する」を押してください。\n{rec['edit']}"
    return f"ブログに「{title}」を公開しました。\n{url}\n\nnote の下書きは作れませんでした（{rec.get('error') or '理由不明'}）。"


def published(slug, title, mac=None, tg=None):
    """Tells the owner once that the blog post is live and the note draft waits. Never raises."""
    s = _load()
    rec = s.setdefault(slug, {})
    if rec.get("told"):
        return False
    text = message(slug, title)
    try:
        if mac is None:
            import notify
            mac = notify.show_mac
        mac({"title": "Tany Blog: published", "body": "note の下書きを公開してください" if rec.get("key") else title, "tier": "now"})
    except Exception:  # noqa: BLE001
        pass
    try:
        if tg is None:
            import tg_notify
            tg = tg_notify.send_telegram
        tg(text)
    except Exception:  # noqa: BLE001
        pass
    s = _load()
    s.setdefault(slug, {})["told"] = int(time.time() * 1000)
    _save(s)
    return True


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["make"] and len(a) >= 2:
        print(json.dumps(make(a[1], force="--force" in a), ensure_ascii=False))
    elif a[:1] == ["link"] and len(a) == 3:
        s = _load()
        s[a[1]] = {"id": 0, "key": a[2], "edit": EDIT.format(key=a[2]), "at": int(time.time() * 1000)}
        _save(s)
        print(json.dumps(s[a[1]], ensure_ascii=False))
    elif a[:1] == ["status"]:
        print(json.dumps(_load(), ensure_ascii=False, indent=1))
    else:
        print(__doc__)
        sys.exit(1)
