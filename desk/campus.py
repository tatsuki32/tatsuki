#!/usr/bin/env python3
"""Tatsuki's Desk — 三橋龍起のSNSでは言えないこと (Campus Letter; 地球キャンパス通信 until 2026-12-19), the free weekly newsletter.

Issues are written on the Desk screen #campus and kept on this Mac (desk/data/campus/issues/<id>.json).
Readers live only in Cloudflare (the tany.im Worker's D1, tables campus_*): this Mac never holds their addresses.

Sending, only when the person presses a button:
- Send test: the Worker sends the issue to the test address in settings.
- Send to readers: the issue's teaser page goes up on tany.im/campus/<no>/ (with its photos), the site is deployed,
  then the Worker sends the issue to every confirmed reader who has not had it. The issue is locked after that.
Nothing here sends on its own; no scheduled task calls send().

Settings (desk/data/campus/settings.json, never in git): the sender's name, postal address and contact address
(the law on commercial e-mail asks for them in every issue), and the test address.
The Worker's passphrase is in the keychain as tatsuki-desk-campus (the Worker has it as CAMPUS_KEY).
"""
import html
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

import lifelog
import site_news

ROOT = os.path.dirname(os.path.abspath(__file__))
DIR = os.environ.get("DESK_CAMPUS_DIR") or os.path.join(ROOT, "data", "campus")
ISSUES = os.path.join(DIR, "issues")
SETTINGS = os.path.join(DIR, "settings.json")
WELCOME = os.path.join(DIR, "welcome.json")  # the thank-you letter a new reader gets once: {"title", "body"} (markdown)
STEP2 = os.path.join(DIR, "step2.json")  # optional words for the day-2 letter: {"title", "intro", "outro"}; the posts are picked here
STEPS_STATE = os.path.join(DIR, "steps.json")  # what was last handed to tany.im: {"<name>": {"fp", "at"}}
OTAYORI = "https://tany.im/f/otayori"
UPLOADS = os.path.join(ROOT, "data", "uploads")
KEYCHAIN = "tatsuki-desk-campus"
WORKER = os.environ.get("DESK_CAMPUS_WORKER") or "https://tany.im"
TITLE = "三橋龍起のSNSでは言えないこと"
SUBTITLE = "ブログにもインスタにも書かない、かっこつけてない方の話。毎週土曜日"
MODEL = "claude-opus-5-5"
TEASER_MAX = 200
ID = re.compile(r"^[0-9a-f]{12}$")
HCM = timezone(timedelta(hours=7))
_lock = threading.Lock()


# ---------- storage ----------

def _read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(path, data):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def settings():
    s = _read(SETTINGS, {})
    return {"fromName": str(s.get("fromName") or TITLE), "address": str(s.get("address") or ""),
            "contact": str(s.get("contact") or ""), "testTo": str(s.get("testTo") or "")}


EMAIL = re.compile(r"^[^@\s<>\"']+@[^@\s<>\"']+\.[A-Za-z]{2,}$")


def save_settings(rec):
    s = settings()
    for k in ("fromName", "address", "contact", "testTo"):
        if k in rec:
            v = re.sub(r"\s+", " ", str(rec.get(k) or "")).strip()[:200]
            if k in ("contact", "testTo") and v and not EMAIL.match(v):
                return 400, {"error": f"{'Contact' if k == 'contact' else 'Test'} address doesn't look like an email address"}
            s[k] = v
    _write(SETTINGS, s)
    return 200, s


def _path(iid):
    return os.path.join(ISSUES, iid + ".json")


def get(iid):
    if not ID.match(iid or ""):
        return None
    d = _read(_path(iid), None)
    return d if d and not d.get("deleted") else None


def _all():
    out = []
    if os.path.isdir(ISSUES):
        for name in os.listdir(ISSUES):
            if name.endswith(".json") and ID.match(name[:-5]):
                d = _read(os.path.join(ISSUES, name), None)
                if d and not d.get("deleted"):
                    out.append(d)
    return out


def count(text):
    """Characters a reader reads (spaces and markdown marks left out) and minutes at about 500 a minute."""
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text or "")
    t = re.sub(r"\]\([^)]*\)", "", t)
    t = re.sub(r"[#>*_`\-\[\]\s]", "", t)
    n = len(t)
    return n, max(1, round(n / 500)) if n else 0


def summary(d):
    n, mins = count(d.get("body"))
    return {k: d.get(k) for k in ("id", "title", "status", "no", "series", "updatedAt", "createdAt", "sentAt", "sentCount", "testAt", "url", "sendAt", "pushedAt")} | {"chars": n, "minutes": mins}


def view():
    items = sorted(_all(), key=lambda d: (d.get("status") == "sent", -(d.get("sentAt") or d.get("updatedAt") or 0)))
    s = settings()
    return {"issues": [summary(d) for d in items], "settings": s, "ready": ready(), "stats": stats(force=True) if key() else None,
            "nextNo": next_no(), "title": TITLE, "subtitle": SUBTITLE}


def ready():
    """What is missing before a send can work. Empty lists = ready."""
    s = settings()
    need = []
    if not key():
        need.append("worker")
    if not s["address"] or not s["contact"]:
        need.append("sender")
    if not site_news.ready():
        need.append("site")
    return {"send": not need, "test": bool(key() and s["testTo"]), "need": need}


def next_no():
    return max([d.get("no") or 0 for d in _all()] + [0]) + 1


def new():
    with _lock:
        iid = secrets.token_hex(6)
        now = int(time.time() * 1000)
        d = {"id": iid, "title": "", "body": "", "teaser": "", "series": "", "tags": [], "status": "draft",
             "createdAt": now, "updatedAt": now}
        _write(_path(iid), d)
    return 200, d


def save(iid, rec):
    """Words from the page. A sent issue keeps its title and body; only its teaser can still change."""
    with _lock:
        d = get(iid)
        if not d:
            return 404, {"error": "not found"}
        sent = d.get("status") == "sent"
        keys = ("teaser",) if sent else ("title", "body", "teaser", "series", "tags")
        for k in keys:
            if k not in rec:
                continue
            v = rec[k]
            if k == "tags":
                v = [re.sub(r"\s+", " ", str(x)).strip()[:30] for x in (v if isinstance(v, list) else str(v).split(",")) if str(x).strip()][:8]
            elif k == "body":
                v = str(v or "")[:200000]
            elif k == "teaser":
                v = str(v or "").strip()[:TEASER_MAX * 2]
            else:
                v = re.sub(r"\s+", " ", str(v or "")).strip()[:120]
            d[k] = v
        d["updatedAt"] = int(time.time() * 1000)
        _write(_path(iid), d)
    if sent and "teaser" in rec:
        err = publish_issue(d)
        if err:
            return 502, {"error": err, "issue": d}
    return 200, d


def remove(iid):
    with _lock:
        d = get(iid)
        if not d:
            return 404, {"error": "not found"}
        if d.get("status") == "sent":
            return 409, {"error": "A sent issue stays"}
        if d.get("status") == "scheduled":
            return 409, {"error": "Take it back first: it is waiting to go out on Saturday"}
        d["deleted"] = True
        d["updatedAt"] = int(time.time() * 1000)
        _write(_path(iid), d)
    return 200, {"ok": True}


# ---------- markdown -> HTML (email and preview) ----------

# ---------- the look of the mails (2026-12-19, Tatsuki: like a paper book, green and quiet, easy to read) ----------
INK = "#2B2A26"        # the words
SOFT = "#6B675E"       # small notes
GREEN = "#3F6B4A"      # headings, links, the masthead
LINE = "#DDD6C6"       # rules
PAPER = "#FBF8F1"      # the page
DESK = "#EEF1E4"       # around the page: pale sage
BOOK = "'Hiragino Mincho ProN','Hiragino Mincho Pro','Yu Mincho','YuMincho','Noto Serif JP','Noto Serif CJK JP',serif"
SANS = "-apple-system,BlinkMacSystemFont,'Hiragino Sans','Noto Sans JP',sans-serif"
ART = f"{site_news.BASE}/campus/mail/hills.gif"  # desk/campus_art/make.py draws it


def _inline(s, pics):
    s = html.escape(s, quote=True)
    s = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)\)", lambda m: _img(m.group(2), m.group(1), pics), s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2" style="color:' + GREEN + r';text-decoration:underline">\1</a>', s)
    s = re.sub(r"(?<![\"'>=])(https?://[^\s<]+)", r'<a href="\1" style="color:' + GREEN + r';text-decoration:underline;word-break:break-all">\1</a>', s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![*\w])\*(?!\s)(.+?)(?<!\s)\*(?![*\w])", r"<em>\1</em>", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    return s


def _img(src, alt, pics):
    src = html.unescape(src)
    u = pics(src) if pics else src
    if not u:
        return ""
    return f'<img src="{html.escape(u)}" alt="{alt}" style="display:block;width:100%;max-width:600px;height:auto;border-radius:2px;margin:24px 0">'


def to_html(text, pics=None):
    """The issue's words as plain, email-safe HTML: ## headings, paragraphs, - lists, 1. lists, > quotes, --- rules,
    **bold**, *italic*, [links](https://), ![photos](/uploads/...). pics maps a photo's local path to its address."""
    out, block, kind = [], [], None
    P = 'style="margin:0 0 24px;line-height:2.05"'

    def flush():
        nonlocal block, kind
        if not block:
            return
        if kind == "ul":
            out.append('<ul style="margin:0 0 24px;padding-left:24px;line-height:2.05">' + "".join(f"<li>{_inline(x, pics)}</li>" for x in block) + "</ul>")
        elif kind == "ol":
            out.append('<ol style="margin:0 0 24px;padding-left:24px;line-height:2.05">' + "".join(f"<li>{_inline(x, pics)}</li>" for x in block) + "</ol>")
        elif kind == "quote":
            out.append('<blockquote style="margin:0 0 24px;padding:4px 16px;border-left:2px solid #93B387;color:#55524a;line-height:2.05">'
                       + "<br>".join(_inline(x, pics) for x in block) + "</blockquote>")
        else:
            out.append(f"<p {P}>" + "<br>".join(_inline(x, pics) for x in block) + "</p>")
        block, kind = [], None

    for raw in (text or "").replace("\r", "").split("\n"):
        line = raw.rstrip()
        h = re.match(r"^(#{1,4})\s+(.+)$", line)
        if h:
            flush()
            size = {1: 22, 2: 20, 3: 18, 4: 17}[len(h.group(1))]
            out.append(f'<h{min(len(h.group(1)) + 1, 4)} style="font-size:{size}px;font-weight:700;color:{GREEN};margin:40px 0 16px;line-height:1.6">{_inline(h.group(2), pics)}</h{min(len(h.group(1)) + 1, 4)}>')
            continue
        if re.fullmatch(r"\s*(-{3,}|\*{3,})\s*", line):
            flush()
            out.append(f'<p style="margin:32px 0;text-align:center;color:#93B387;letter-spacing:12px">・・・</p>')
            continue
        if not line.strip():
            flush()
            continue
        for k, pat in (("ul", r"^\s*[-*・]\s+(.*)$"), ("ol", r"^\s*\d+[.)]\s+(.*)$"), ("quote", r"^\s*>\s?(.*)$")):
            m = re.match(pat, line)
            if m:
                if kind != k:
                    flush()
                    kind = k
                block.append(m.group(1))
                break
        else:
            if kind not in (None, "p"):
                flush()
            kind = "p"
            block.append(line.strip())
    flush()
    return "\n".join(out)


def to_text(text):
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text or "")
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"\1 (\2)", t)
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)
    t = re.sub(r"^#{1,4}\s+", "", t, flags=re.M)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def photos(d):
    """Local photos the issue uses, in order: [(markdown src, file path, published name)]."""
    out = []
    for m in re.finditer(r"!\[[^\]]*\]\((/uploads/([A-Za-z0-9._-]+))\)", d.get("body") or ""):
        p = os.path.join(UPLOADS, m.group(2))
        if os.path.isfile(p) and all(o[0] != m.group(1) for o in out):
            out.append((m.group(1), p, f"{len(out) + 1}{os.path.splitext(p)[1].lower() or '.jpg'}"))
    return out


def subject(d, no=None):
    return f"{TITLE} #{no or d.get('no') or next_no()} {d.get('title') or ''}".strip()


def footer_html(s):
    e = html.escape
    contact = f'<a href="mailto:{e(s["contact"])}" style="color:{GREEN}">{e(s["contact"])}</a>' if s["contact"] else ""
    return (f'<div style="border-top:1px solid {LINE};margin:40px 0 16px"></div>'
            f'<p style="margin:0 0 8px;font-family:{SANS};font-size:12px;color:{SOFT};line-height:1.8">'
            f'このメールは「{TITLE}」に登録した方にお送りしています。<br>'
            f'発行：{e(s["fromName"])}<br>{e(s["address"])}<br>お問い合わせ：{contact}<br>'
            f'過去の号：<a href="{site_news.BASE}/campus/" style="color:{GREEN}">{site_news.BASE}/campus/</a></p>'
            f'<p style="margin:0;font-family:{SANS};font-size:12px;color:{SOFT}">配信の停止：<a href="{{{{STOP}}}}" style="color:{GREEN}">ここを押すと止まります</a></p>')


def footer_text(s):
    return (f"\n\n――\nこのメールは「{TITLE}」に登録した方にお送りしています。\n発行：{s['fromName']}\n{s['address']}\n"
            f"お問い合わせ：{s['contact']}\n過去の号：{site_news.BASE}/campus/\n配信の停止：{{{{STOP}}}}\n")


LETTERS_MD = f"""## お便り募集

質問、相談、ツッコミ、なんでもいい。送ってくれたら、次の号で答える。

[お便りを送る]({OTAYORI})"""


def with_letters(body):
    """Every issue asks for letters (2026-12-19, Tatsuki). Bodies that already have the link are left as they are."""
    body = body or ""
    return body if OTAYORI in body else body.rstrip() + "\n\n" + LETTERS_MD


def where_now():
    """The newest blog post with a photo and a place: shown at the end of every mail as 「最近いた場所」."""
    try:
        import blog
        for p in blog.posts():
            if p.get("image") and p.get("place") and p.get("slug"):
                img = p["image"] if p["image"].startswith("http") else f"{site_news.BASE}/blog/{p['slug']}/{p['image'].lstrip('/')}"
                return {"place": p["place"], "img": img, "url": f"{site_news.BASE}/blog/{p['slug']}/", "title": p.get("title") or ""}
    except Exception:
        pass
    return None


def where_html(w):
    if not w:
        return ""
    e = html.escape
    return (f'<div style="margin:40px 0 0"><p style="margin:0 0 8px;font-family:{SANS};font-size:12px;letter-spacing:.12em;color:{GREEN}">最近いた場所</p>'
            f'<a href="{e(w["url"])}" style="text-decoration:none;color:{INK}"><img src="{e(w["img"])}" alt="{e(w["place"])}" width="520" '
            f'style="display:block;width:100%;max-width:520px;height:auto;border-radius:2px;margin:0 0 8px">'
            f'<span style="font-size:14px;line-height:1.8;color:{SOFT}">{e(w["place"])}</span></a></div>')


def paper(masthead, title, body_html, s, series=""):
    """One page of the newsletter: the green hills on top, then the words like a page of a book."""
    e = html.escape
    sr = f'<p style="margin:0 0 8px;font-family:{SANS};font-size:12px;letter-spacing:.08em;color:{GREEN}">{e(series)}</p>' if series else ""
    return (f'<div style="background:{DESK};padding:24px 8px">'
            f'<div style="max-width:600px;margin:0 auto;background:{PAPER};border:1px solid {LINE}">'
            f'<img src="{ART}" alt="" width="600" style="display:block;width:100%;max-width:600px;height:auto;border:0">'
            f'<div style="padding:32px 28px 32px;font-family:{BOOK};font-size:17px;color:{INK};letter-spacing:.02em">'
            f'<p style="margin:0 0 24px;font-family:{SANS};font-size:12px;letter-spacing:.12em;color:{GREEN}">{e(masthead)}</p>'
            f'{sr}<h1 style="font-size:26px;font-weight:700;line-height:1.6;margin:0 0 32px;color:{INK}">{e(title)}</h1>'
            f'{body_html}{where_html(where_now())}{footer_html(s)}</div></div></div>')


def _doc(title, body):
    return (f'<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta name="color-scheme" content="light"><title>{html.escape(title)}</title></head><body style="margin:0;background:{DESK}">{body}</body></html>')


def email(d, no, pics=None):
    """(subject, html, text). {{STOP}} is filled by the Worker with each reader's own stop link."""
    s = settings()
    d = dict(d, body=with_letters(d.get("body")))
    body = paper(f"{TITLE}　#{no}", d.get("title") or "", to_html(d.get("body"), pics), s, d.get("series") or "")
    page = _doc(d.get("title") or "", body)
    text = f"{TITLE} #{no}\n\n{d.get('title') or ''}\n\n{to_text(d.get('body'))}{footer_text(s)}"
    return subject(d, no), page, text


def _letter(head, title, body_md):
    """The same paper as an issue, for letters that are not numbered issues."""
    s = settings()
    page = _doc(title, paper(f"{TITLE}　{head}", title, to_html(body_md), s))
    return page, f"{TITLE}\n\n{title}\n\n{to_text(body_md)}{footer_text(s)}"


def welcome_email():
    """(subject, html, text) of the thank-you letter, or None when it isn't written yet."""
    d = _read(WELCOME, None)
    if not d or not (d.get("title") and d.get("body")):
        return None
    page, text = _letter("ご登録のお礼", d["title"], d["body"])
    return f"【{TITLE}】{d['title']}", page, text


def push_welcome():
    """Hands the letter to tany.im. From then on every reader who presses the confirm button gets it once."""
    w = welcome_email()
    if not w:
        raise RuntimeError("No letter yet (" + WELCOME + ")")
    return worker("PUT", "/campus/api/welcome", {"subject": w[0], "html": w[1], "text": w[2]})


def test_welcome():
    w = welcome_email()
    to = settings().get("testTo")
    if not w or not to:
        raise RuntimeError("Write the letter and set a test address first")
    return worker("POST", "/campus/api/send", {"test": True, "to": to, "subject": "[Test] " + w[0], "html": w[1], "text": w[2]})


def step2_posts(n=3):
    """The most read posts of the last 90 days (the site's own counter), newest first when nothing was read yet."""
    import blog
    all_posts = [p for p in blog.posts() if p.get("slug") and p.get("slug") != "about"]
    views = blog.page_views(90)
    all_posts.sort(key=lambda p: (views.get(p["slug"], 0), p.get("date", "")), reverse=True)
    return all_posts[:n]


def step2_email():
    """(subject, html, text) of the day-2 letter: the posts people read most."""
    d = _read(STEP2, {}) or {}
    picks = step2_posts()
    if not picks:
        return None
    title = d.get("title") or "よく読まれてる記事3本"
    lines = [d.get("intro") or "登録して2日。土曜日の号を待つ間に、ブログでよく読まれてる記事を3本だけ置いとく。", ""]
    for p in picks:
        lines.append(f"## [{p.get('title') or p['slug']}](https://tany.im/blog/{p['slug']}/)")
        if p.get("lead"):
            lines.append(p["lead"].strip())
        lines.append("")
    lines.append(d.get("outro") or "じゃあ、土曜日に。\n\nたつき")
    page, text = _letter("登録して2日目", title, "\n".join(lines))
    return f"【{TITLE}】{title}", page, text


def push_step2():
    w = step2_email()
    if not w:
        raise RuntimeError("No posts to pick yet")
    return worker("PUT", "/campus/api/step/2", {"subject": w[0], "html": w[1], "text": w[2]})


def test_step2():
    w = step2_email()
    to = settings().get("testTo")
    if not w or not to:
        raise RuntimeError("No posts or no test address")
    return worker("POST", "/campus/api/send", {"test": True, "to": to, "subject": "[Test] " + w[0], "html": w[1], "text": w[2]})


def sync_letters():
    """Hands the welcome and day-2 letters to tany.im when their words changed (at most once a day for day 2,
    whose posts move with the counter). Returns what was pushed."""
    import hashlib
    st = _read(STEPS_STATE, {}) or {}
    done = []
    now = time.time()
    for name, make, push, gap in (("welcome", welcome_email, push_welcome, 0), ("step2", step2_email, push_step2, 86400)):
        w = make()
        if not w:
            continue
        fp = hashlib.sha256(json.dumps(w, ensure_ascii=False).encode()).hexdigest()[:16]
        old = st.get(name) or {}
        if old.get("fp") == fp or now - old.get("at", 0) < gap:
            continue
        r = push()
        if r and r.get("ok"):
            st[name] = {"fp": fp, "at": now}
            done.append(name)
    if done:
        _write(STEPS_STATE, st)
    return done


def watch():
    """Desk's server (4747 only): keeps tany.im's letters up to date, checking every hour."""
    time.sleep(120)
    while True:
        try:
            if ready():
                sync_letters()
                settle()
        except Exception:
            pass
        time.sleep(1200)


def preview(iid):
    d = get(iid)
    if not d:
        return None
    no = d.get("no") or next_no()
    _, page, _ = email(d, no)
    return page.replace("{{STOP}}", "#")


# ---------- tany.im pages ----------

def _shell(title, desc, main, depth, canonical, image=None):
    """A page in the site's own look: the head, header and footer of a hand-written article, with our main part."""
    t = site_news._template()
    e = html.escape
    t = re.sub(r"<title>.*?</title>", f"<title>{e(title)}</title>", t, count=1, flags=re.S)
    for prop, val in (('name="description"', desc), ('property="og:title"', title), ('property="og:description"', desc)):
        t = re.sub(rf'(<meta {prop} content=")[^"]*', lambda m: m.group(1) + e(val), t, count=1)
    t = re.sub(r'(<meta property="og:image" content=")[^"]*', lambda m: m.group(1) + e(image or f"{site_news.BASE}/og.png"), t, count=1)
    if "rel=\"canonical\"" not in t:
        t = t.replace("</head>", f'<link rel="canonical" href="{e(canonical)}">\n</head>', 1)
    up = "../" * depth
    t = t.replace('href="../../', f'href="{up}').replace('src="../../', f'src="{up}')
    if f'href="{up}blog/"' not in t:  # the menu links to the blog and the founder page (the newsletter left the menu on 2026-12-07)
        t = t.replace(f'<a href="{up}news/">お知らせ</a>', f'<a href="{up}news/">お知らせ</a><a href="{up}blog/">ブログ</a><a href="{up}founder/">代表</a>', 1)
    return re.sub(r"<main id=\"top\">.*?</main>", lambda m: f'<main id="top">\n{main}\n</main>', t, count=1, flags=re.S)


CSS = """<style>
.cp-form{display:flex;flex-wrap:wrap;gap:8px;margin:24px 0 8px}
.cp-form input[type=email]{flex:1 1 220px;min-width:0;font:inherit;font-size:16px;padding:12px 14px;border:1px solid #c9c3b4;border-radius:8px;background:#fff;color:#1B1B18}
.cp-form button{font:inherit;font-size:16px;font-weight:700;padding:12px 20px;border:0;border-radius:8px;background:#8A5A2B;color:#fff;cursor:pointer}
.cp-form .hp{position:absolute;left:-9999px;width:1px;height:1px;overflow:hidden}
.cp-note{font-size:13px;color:#6d685e;margin:0 0 24px}
.cp-list{list-style:none;padding:0;margin:0}
.cp-list li{border-top:1px solid #e3ddcf;padding:16px 0}
.cp-list a{text-decoration:none;color:inherit;display:block}
.cp-list time{font-size:13px;color:#6d685e}
.cp-list .t{display:block;font-weight:700;margin:4px 0}
.cp-list .s{display:block;font-size:14px;color:#55524a;line-height:1.8}
.article ul.cp-topics{display:flex;flex-wrap:wrap;gap:8px;list-style:none;padding:0;margin:8px 0 24px}
.article ul.cp-topics li{border:1px solid #d8d1c0;border-radius:999px;padding:4px 12px;font-size:14px;margin:0;width:auto;list-style:none}
.article ul.cp-topics li::before,.article ul.cp-list li::before{content:none}
.article ul.cp-list{list-style:none;padding:0;margin:0}
.article ul.cp-list li{margin:0;padding:16px 0}
.cp-box{border:1px solid #e3ddcf;border-radius:12px;padding:24px 16px;margin:32px 0;background:#fffdf8}
</style>"""


def _form(where):
    return (f'<form class="cp-form" method="post" action="/campus/subscribe">'
            f'<label class="hp" aria-hidden="true">Website<input name="website" tabindex="-1" autocomplete="off"></label>'
            f'<input type="hidden" name="from" value="{html.escape(where)}">'
            f'<input type="email" name="email" required autocomplete="email" placeholder="メールアドレス" aria-label="メールアドレス">'
            f'<button type="submit">無料で登録する</button></form>'
            f'<p class="cp-note">確認のメールが届きます。中のボタンを押すと登録が終わります。配信はいつでも止められます。</p>')


TOPICS = ("人類の進歩と文明", "理想の社会と平和", "文学と言語", "旅先の日々", "お金", "出会いと別れ", "文化の違い", "食べたもの")


def _sent():
    return sorted([d for d in _all() if d.get("status") == "sent"], key=lambda d: -(d.get("no") or 0))


def _teaser(d):
    t = (d.get("teaser") or "").strip()
    if not t:
        plain = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"\1", d.get("body") or "")
        plain = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", plain)
        plain = re.sub(r"^\s*(?:(?:#{1,4}|[-*・]|\d+[.)])\s+|>\s?)", "", plain, flags=re.M)
        plain = re.sub(r"\*\*(.+?)\*\*|\*(.+?)\*|`([^`]+)`", lambda m: m.group(1) or m.group(2) or m.group(3), plain)
        t = re.sub(r"\s+", " ", plain).strip()
        t = t[:TEASER_MAX].rstrip() + ("…" if len(t) > TEASER_MAX else "")
    return t[:TEASER_MAX * 2]


def _date(ms):
    return datetime.fromtimestamp((ms or 0) / 1000, HCM).strftime("%Y-%m-%d")


def landing_page():
    e = html.escape
    rows = "".join(
        f'<li><a href="{d["no"]}/"><time datetime="{_date(d.get("sentAt"))}">{_date(d.get("sentAt")).replace("-", ".")}　#{d["no"]}</time>'
        f'<span class="t">{e(d.get("title") or "")}</span><span class="s">{e(_teaser(d))}</span></a></li>' for d in _sent())
    latest = ""
    if rows:
        latest = f'<h2 style="font-size:20px;margin:40px 0 8px">これまでの号</h2><ul class="cp-list">{rows}</ul>'
    topics = "".join(f"<li>{t}</li>" for t in TOPICS)
    main = f"""{CSS}
  <section class="band page" style="background:var(--paper)">
    <div class="inner">
      <p class="meta">無料のメールマガジン　週1回</p>
      <h1>{TITLE}</h1>
      <p style="font-size:18px;margin:0 0 8px">{SUBTITLE}</p>
      <div class="article">
<p>通信制大学に在籍しながら、世界のどこかにいます。歩いた国で見たもの、読んだもの、話した人から、人類はどこまで来たのか、理想の社会や平和はどんな形なのかを考えて書きます。日々の暮らしや、考えたこと、悩んだことも、そのまま書きます。</p>
{_form("landing")}
<h2 style="font-size:20px;margin:40px 0 8px">こんなことが届きます</h2>
<ul class="cp-topics">{topics}</ul>
<p>週に1回、日本語でお届けします。登録も購読も無料です。各号のあらすじは、このページでも読めます。</p>
{latest}
<div class="cp-box"><p style="margin:0 0 8px;font-weight:700">続きはメールで読めます</p>{_form("landing-bottom")}</div>
      </div>
      <p class="back"><a href="../">Tany のトップへ</a></p>
    </div>
  </section>"""
    return _shell(f"{TITLE} | 無料のメールマガジン", f"{SUBTITLE}。週1回、無料でお届けする日本語のメールマガジンです。", main, 1, f"{site_news.BASE}/campus/")


def issue_page(d, pics=()):
    e = html.escape
    no = d["no"]
    date = _date(d.get("sentAt"))
    img = f'<p><img src="{e(pics[0])}" alt="" style="width:100%;height:auto;border-radius:8px"></p>' if pics else ""
    series = f'<span class="tag">{e(d["series"])}</span>' if d.get("series") else ""
    main = f"""{CSS}
  <section class="band page" style="background:var(--paper)">
    <div class="inner">
      <p class="meta"><time datetime="{date}">{date.replace("-", ".")}</time>　{TITLE} #{no}　{series}</p>
      <h1>{e(d.get("title") or "")}</h1>
      <div class="article">
{img}<p>{e(_teaser(d))}</p>
<div class="cp-box"><p style="margin:0 0 8px;font-weight:700">この号の続きは、メールで読めます</p><p style="margin:0">{TITLE}は、週1回届く無料のメールマガジンです。登録すると、次の号から届きます。</p>{_form(f"issue-{no}")}</div>
      </div>
      <p class="back"><a href="../">{TITLE}のページへ</a></p>
    </div>
  </section>"""
    image = f"{site_news.BASE}/campus/{no}/{pics[0]}" if pics else None
    return _shell(f"{d.get('title') or ''} | {TITLE} #{no}", _teaser(d)[:110], main, 2, f"{site_news.BASE}/campus/{no}/", image)


def thanks_page():
    main = f"""{CSS}
  <section class="band page" style="background:var(--paper)">
    <div class="inner">
      <h1>登録ありがとう！</h1>
      <div class="article">
<p>登録はこれで完了。登録完了のメールを送ったよ。毎週土曜日に届く。</p>
<p>数分たっても届かないときは、メールアドレスの打ち間違いか、迷惑メールのフォルダに入ってないか見てみて。Gmail なら「プロモーション」タブに入ることもある。</p>
<p>届かなかったら、<a href="../">登録のページ</a>からもう一度入れてみて。</p>
      </div>
      <p class="back"><a href="../">{TITLE}のページへ</a></p>
    </div>
  </section>"""
    return _shell(f"登録ありがとう | {TITLE}", "登録が完了しました。", main, 2, f"{site_news.BASE}/campus/thanks/")


CAMPUS = os.path.join(site_news.PUBLIC, "campus")


def _put(rel, src):
    p = os.path.join(CAMPUS, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(src)


def _sitemap():
    p = os.path.join(site_news.PUBLIC, "sitemap.xml")
    try:
        with open(p, encoding="utf-8") as f:
            src = f.read()
    except OSError:
        return
    src = re.sub(r"\s*<url><loc>https://tany\.im/campus/[^<]*</loc>.*?</url>", "", src)
    today = datetime.now(HCM).strftime("%Y-%m-%d")
    src = re.sub(r"\s*<url><loc>https://tany\.im/founder/</loc>.*?</url>", "", src)
    lines = [f"  <url><loc>{site_news.BASE}/campus/</loc><lastmod>{today}</lastmod></url>"]
    if os.path.exists(os.path.join(site_news.PUBLIC, "founder", "index.html")):
        lines.append(f"  <url><loc>{site_news.BASE}/founder/</loc><lastmod>{today}</lastmod></url>")
    lines += [f"  <url><loc>{site_news.BASE}/campus/{d['no']}/</loc><lastmod>{_date(d.get('sentAt'))}</lastmod></url>" for d in _sent()]
    src = src.replace("</urlset>", "\n".join(lines) + "\n</urlset>")
    with open(p, "w", encoding="utf-8") as f:
        f.write(src)


LIST = re.compile(r"(<!-- campus:list -->).*?(\s*<!-- /campus:list -->)", re.S)
LISTS = (("index.html", "campus/", 3), ("founder/index.html", "../campus/", 5))  # pages on tany.im that show the newest issues


def _lists():
    """The newest issues between <!-- campus:list --> markers on the top page and the founder page (separate from the news).
    A page without the markers is left as it is."""
    e = html.escape
    sent = _sent()
    for rel, prefix, keep in LISTS:
        p = os.path.join(site_news.PUBLIC, rel)
        try:
            with open(p, encoding="utf-8") as f:
                src = f.read()
        except OSError:
            continue
        if not LIST.search(src):
            continue
        if sent:
            rows = "\n".join(
                f'        <li><a href="{prefix}{d["no"]}/"><time datetime="{_date(d.get("sentAt"))}">{_date(d.get("sentAt")).replace("-", ".")}</time>'
                f'<span><span class="tag">#{d["no"]}</span><span class="nt">{e(d.get("title") or "")}</span></span></a></li>' for d in sent[:keep])
            block = f'\n      <ul class="news">\n{rows}\n      </ul>'
        else:
            block = '\n      <p>第1号を準備しています。登録すると、最初の号から届きます。</p>'
        src = LIST.sub(lambda m: m.group(1) + block + m.group(2), src, count=1)
        with open(p, "w", encoding="utf-8") as f:
            f.write(src)


def write_pages(d=None):
    """The landing page, the thanks page and (with d) one issue's page with its photos. Nothing is deployed here."""
    if not site_news.ready():
        raise RuntimeError("The tany.im site files are not on this Mac")
    pics = []
    if d:
        folder = os.path.join(CAMPUS, str(d["no"]))
        os.makedirs(folder, exist_ok=True)
        for src, path, name in photos(d):
            shutil.copyfile(path, os.path.join(folder, name))
            pics.append(name)
        _put(f"{d['no']}/index.html", issue_page(d, pics))
    _put("index.html", landing_page())
    _put("thanks/index.html", thanks_page())
    _lists()
    _sitemap()
    return pics


def publish_issue(d):
    """Writes the pages and deploys. Returns '' or the reason."""
    try:
        with site_news._lock:
            write_pages(d)
            return site_news.deploy()
    except (OSError, RuntimeError) as e:
        return str(e)


def publish_landing():
    try:
        with site_news._lock:
            write_pages()
            return site_news.deploy()
    except (OSError, RuntimeError) as e:
        return str(e)


# ---------- the Worker ----------

def key():
    v = os.environ.get("DESK_CAMPUS_KEY")
    if v is not None:
        return v
    try:
        r = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", KEYCHAIN, "-w"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def worker(method, path, body=None, timeout=60):
    k = key()
    if not k:
        raise RuntimeError("The newsletter isn't connected yet (keychain: tatsuki-desk-campus)")
    req = urllib.request.Request(WORKER + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Bearer " + k, "Content-Type": "application/json", "User-Agent": "TatsukiDesk"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            msg = json.load(e).get("error")
        except (ValueError, AttributeError):
            msg = ""
        raise RuntimeError(msg or f"The newsletter server answered {e.code}") from None
    except (OSError, ValueError):
        raise RuntimeError("Could not reach tany.im. Check the connection and try again") from None


_stats = {"at": 0, "v": None}


def stats_cached():
    return _stats["v"]


def stats(force=False):
    if not force and _stats["v"] and time.time() - _stats["at"] < 300:
        return _stats["v"]
    try:
        v = worker("GET", "/campus/api/stats", timeout=20)
    except RuntimeError as e:
        return {"error": str(e)}
    _stats.update(at=time.time(), v=v)
    return v


def send_test(iid):
    d = get(iid)
    if not d:
        return 404, {"error": "not found"}
    s = settings()
    if not s["testTo"]:
        return 400, {"error": "Add a test address in Settings first"}
    if not (d.get("title") or "").strip() or not (d.get("body") or "").strip():
        return 400, {"error": "Write a title and some text first"}
    no = d.get("no") or next_no()
    # photos in a test come from the Mac, so they show only on this Mac; the real send uses tany.im
    subj, page, text = email(d, no, pics=lambda src: None)
    try:
        r = worker("POST", "/campus/api/send", {"test": True, "to": s["testTo"], "subject": "[Test] " + subj, "html": page, "text": text})
    except RuntimeError as e:
        return 502, {"error": str(e)}
    with _lock:
        d = get(iid)
        d["testAt"] = int(time.time() * 1000)
        _write(_path(iid), d)
    return 200, {"ok": True, "to": s["testTo"], "result": r}


JST = timezone(timedelta(hours=9))
SEND_AT = (5, 8)  # Saturday (weekday 5) 8:00 in Japan time: every issue goes out then (2026-12-19, Tatsuki)


def next_slot(now=None):
    """The next Saturday 8:00 JST, as ms. Less than 15 minutes away counts as missed: then the week after."""
    now = now or datetime.now(JST)
    day = now.replace(hour=SEND_AT[1], minute=0, second=0, microsecond=0) + timedelta(days=(SEND_AT[0] - now.weekday()) % 7)
    if day - now < timedelta(minutes=15):
        day += timedelta(days=7)
    return int(day.timestamp() * 1000)


def slot_label(ms):
    return datetime.fromtimestamp(ms / 1000, JST).strftime("%a %b %-d, 8:00 JST")


def send(iid, expect):
    """Since 2026-12-19 this does not send: it puts the issue on tany.im's queue for the next Saturday 8:00 JST
    (pressing again with new words replaces the waiting copy; the time stays). The page and photos go up now,
    because the mail's photos point at them; the issue joins the list on tany.im/campus/ after it goes out (watch)."""
    d = get(iid)
    if not d:
        return 404, {"error": "not found"}
    if d.get("status") == "sent":
        return 409, {"error": "This issue was already sent"}
    rd = ready()
    if not rd["send"]:
        return 400, {"error": "Not ready to send: " + ", ".join(rd["need"])}
    if not (d.get("title") or "").strip() or not (d.get("body") or "").strip():
        return 400, {"error": "Write a title and some text first"}
    with _lock:
        d = get(iid)
        d["no"] = d.get("no") or next_no()
        if d.get("status") != "scheduled" or not d.get("sendAt") or d["sendAt"] < time.time() * 1000:
            d["sendAt"] = next_slot()
        d["status"] = "scheduled"
        d["scheduledAt"] = int(time.time() * 1000)
        _write(_path(iid), d)
    err = publish_issue(d)
    if err:
        return 502, {"error": "The page on tany.im did not go up: " + err, "issue": d}
    base = f"{site_news.BASE}/campus/{d['no']}/"
    names = {src: base + name for src, _, name in photos(d)}
    subj, page, text = email(d, d["no"], pics=lambda src: names.get(src))
    try:
        worker("PUT", "/campus/api/schedule", {"no": d["no"], "subject": subj, "html": page, "text": text, "at": d["sendAt"]}, timeout=60)
    except RuntimeError as e:
        return 502, {"error": str(e), "issue": d}
    with _lock:
        d = get(iid)
        d["url"] = base
        d["pushedAt"] = d.get("updatedAt")  # the words tany.im is holding
        _write(_path(iid), d)
    return 200, {"issue": d, "when": slot_label(d["sendAt"])}


def unschedule(iid):
    """Takes a waiting issue back to a draft. Its number stays."""
    d = get(iid)
    if not d or d.get("status") != "scheduled":
        return 400, {"error": "Not waiting to be sent"}
    try:
        worker("DELETE", f"/campus/api/schedule/{d['no']}")
    except RuntimeError as e:
        return 502, {"error": str(e)}
    with _lock:
        d = get(iid)
        d["status"] = "draft"
        d.pop("sendAt", None)
        _write(_path(iid), d)
    return 200, {"issue": d}


def settle():
    """Waiting issues whose Saturday has passed and that tany.im has sent become 'sent', and join the list on tany.im."""
    waiting = [d for d in _all() if d.get("status") == "scheduled" and (d.get("sendAt") or 0) <= time.time() * 1000]
    if not waiting:
        return []
    r = worker("GET", "/campus/api/schedule")
    sent = {x["no"]: x["sent"] for x in r.get("sent") or []}
    done = []
    for d in waiting:
        if d.get("no") in sent:
            with _lock:
                d = get(d["id"])
                d["status"] = "sent"
                d["sentAt"] = d.get("sendAt")
                d["sentCount"] = sent[d["no"]]
                _write(_path(d["id"]), d)
            done.append(d)
    if done:
        publish_issue(done[-1])
        stats(force=True)
    return [d["no"] for d in done]


# ---------- Tidy up (Claude) ----------

TIDY_SYSTEM = """You tidy a Japanese newsletter issue written quickly by its author, a correspondence-course university student travelling the world.
Rules:
- Keep the author's words, voice, opinions and order. Do not add ideas, facts, numbers, names or conclusions. Do not soften or strengthen claims.
- Only: fix typos and obvious slips, split very long paragraphs, add short "## " headings where the text changes topic (at most one per 600 characters), and fix markdown.
- Keep every photo line ![...](...) and every link exactly as written.
- Keep です・ます or だ・である as the author used it; do not mix them.
- Teaser: up to 200 Japanese characters, in the author's voice, that makes a reader want the rest. No exaggeration, no clickbait, no emoji. Do not reveal the ending.
- notes: up to 5 short notes in Japanese on what you changed."""

TIDY_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["body", "teaser", "notes"],
               "properties": {"body": {"type": "string"}, "teaser": {"type": "string"},
                              "notes": {"type": "array", "items": {"type": "string"}}}}


def tidy(iid):
    """A suggestion only: nothing is saved until the page sends the accepted words back."""
    d = get(iid)
    if not d:
        return 404, {"error": "not found"}
    if not (d.get("body") or "").strip():
        return 400, {"error": "Write something first"}
    k = lifelog.api_key()
    if not k:
        return 400, {"error": "No Anthropic API key is registered on this Mac"}
    body = {"model": MODEL, "max_tokens": 16000, "system": TIDY_SYSTEM,
            "output_config": {"effort": "medium", "format": {"type": "json_schema", "schema": TIDY_SCHEMA}},
            "messages": [{"role": "user", "content": f"Title: {d.get('title') or ''}\n\n---\n{d['body']}"}]}
    req = urllib.request.Request(lifelog.API, data=json.dumps(body).encode(),
                                 headers={"x-api-key": k, "anthropic-version": lifelog.API_VERSION, "content-type": "application/json", "user-agent": "tatsuki-desk"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        return 502, {"error": f"Anthropic returned an error ({e.code}). Try again in a moment"}
    except (OSError, ValueError):
        return 502, {"error": "Could not reach Anthropic. Check the connection and try again"}
    text = next((b.get("text") for b in res.get("content", []) if b.get("type") == "text"), None)
    try:
        out = json.loads(text)
    except (TypeError, ValueError):
        return 502, {"error": "The suggestion came back unreadable. Try again"}
    # photos and links must survive: if any went missing, keep the author's text
    keep = re.findall(r"!\[[^\]]*\]\([^)]*\)|https?://[^\s)]+", d["body"])
    lost = [x for x in keep if x not in out.get("body", "")]
    if lost:
        return 502, {"error": "The suggestion dropped a photo or link, so it was not used. Try again"}
    return 200, {"body": out["body"], "teaser": out["teaser"][:TEASER_MAX], "notes": out.get("notes", [])[:5]}


# ---------- requests from server.py ----------

def handle(method, parts, rec):
    """parts: the path after /api/campus/. Returns (status, body)."""
    if method == "GET" and not parts:
        return 200, view()
    if method == "GET" and parts == ["stats"]:
        return 200, stats(force=True)
    if method == "PUT" and parts == ["settings"]:
        return save_settings(rec)
    if method == "POST" and parts == ["publish-landing"]:
        err = publish_landing()
        return (502, {"error": err}) if err else (200, {"url": f"{site_news.BASE}/campus/"})
    if method == "POST" and parts == ["issues"]:
        return new()
    if len(parts) >= 2 and parts[0] == "issues":
        iid = parts[1]
        if method == "GET" and len(parts) == 2:
            d = get(iid)
            return (200, d) if d else (404, {"error": "not found"})
        if method == "PUT" and len(parts) == 2:
            return save(iid, rec)
        if method == "POST" and parts[2:] == ["remove"]:
            return remove(iid)
        if method == "POST" and parts[2:] == ["tidy"]:
            return tidy(iid)
        if method == "POST" and parts[2:] == ["test"]:
            return send_test(iid)
        if method == "POST" and parts[2:] == ["send"]:
            return send(iid, rec.get("expect"))
        if method == "POST" and parts[2:] == ["unschedule"]:
            return unschedule(iid)
    return 404, {"error": "not found"}


if __name__ == "__main__":
    import sys
    if sys.argv[1:2] == ["step2"]:
        act = (sys.argv[2:3] or ["preview"])[0]
        if act == "push":
            print(json.dumps(push_step2(), ensure_ascii=False))
        elif act == "test":
            print(json.dumps(test_step2(), ensure_ascii=False))
        elif act == "status":
            print(json.dumps(worker("GET", "/campus/api/step/2"), ensure_ascii=False))
        else:
            w = step2_email()
            print(w[0] + "\n\n" + w[2] if w else "No posts yet")
    elif sys.argv[1:2] == ["sync"]:
        print(json.dumps(sync_letters(), ensure_ascii=False))
    elif sys.argv[1:2] == ["welcome"]:
        act = (sys.argv[2:3] or ["preview"])[0]
        if act == "push":
            print(json.dumps(push_welcome(), ensure_ascii=False))
        elif act == "test":
            print(json.dumps(test_welcome(), ensure_ascii=False))
        elif act == "status":
            print(json.dumps(worker("GET", "/campus/api/welcome"), ensure_ascii=False))
        else:
            w = welcome_email()
            print(w[0] + "\n\n" + w[2] if w else "No letter yet: " + WELCOME)
    else:
        print(json.dumps(view(), ensure_ascii=False, indent=1))
