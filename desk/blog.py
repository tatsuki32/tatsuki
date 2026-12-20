#!/usr/bin/env python3
"""Tatsuki's Desk — Tany Blog, built into tany.im/blog/.

Posts are small Markdown files in desk/data/blog/posts/<slug>.md (outside git, backed up privately). This script
turns them into static pages inside the tany.im site (desk/data/tany/site/public/blog/): the home page with the
moving world picture, one page per post, one page per tag, the profile, Travel chat, an RSS feed and the sitemap.
It never deploys by itself: `deploy` runs `npx wrangler deploy` only when the person asks for it.

  python3 desk/blog.py import-note <note key> <slug>   one note article -> posts/<slug>.md and its pictures
  python3 desk/blog.py new <slug> [題]                 a new post to write (a draft until "draft:" is removed)
  python3 desk/blog.py album <id> [写真のフォルダ] [題]   a new photo book (albums/<id>/, a draft until "draft" is removed)
  python3 desk/blog.py build                           all posts -> public/blog/ (and /blog/photos/, /blog/albums/; photos: desk/blog_gallery.py)
  python3 desk/blog.py status
  python3 desk/blog.py deploy                          (asks nothing: run it only after the person said yes)

Post file:
  ---
  title: ...            slug, date (YYYY-MM-DD, when first written), updated, place, when, cost, days
  tags: 持ち物, お金    optional; otherwise tags come from the words in the post (auto_tags)
  lead: ...             one line under the title; otherwise the first paragraph
  image: img/1.jpg      the picture for the top and for sharing; otherwise the first picture
  note: https://...     where the post first appeared
  publish_at: 2026-12-08T19:00+09:00   (posts from tany.im/blog/admin) not on the site before this time
  ---
  Body: "## " / "### " headings, paragraphs (one line break = <br>), "- " and "1. " lists, "> " quotes,
  "![caption](img/1.jpg)", "[text](url)", "**bold**", "---", footnotes "[^1]" with "[^1]: title | url | checked".
"""
import html
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import urllib.request
from datetime import date, datetime, timezone
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DESK_BLOG_DIR") or os.path.join(ROOT, "data", "blog")
POSTS = os.path.join(DATA, "posts")
ASSETS = os.path.join(DATA, "assets")      # blog.css, world.js, ui.js, avatar.svg, author.jpg
CONF = os.path.join(DATA, "site.json")     # bio, SNS links, profile page body (not in the public repo)
RECO = os.path.join(DATA, "recommend.json")  # the small "things I use" box under every post (not in the public repo)
SITE = os.environ.get("DESK_TANY_SITE") or os.path.join(ROOT, "data", "tany", "site")
PUBLIC = os.path.join(SITE, "public")
OUT = os.path.join(PUBLIC, "blog")
BASE = "https://tany.im"
TITLE = "Tany Blog"
SUB = "三橋龍起が世界を回って学んだこと"
# Every way people type the name into a search box. The titles, the visible byline and the structured data carry them,
# so "三橋龍起 ブログ", "みつはしたつき", "Tatsuki Mitsuhashi blog" and "たつきブログ" all lead here.
NAME_FORMS = ["三橋龍起", "みつはしたつき", "みつはし たつき", "ミツハシタツキ", "Tatsuki Mitsuhashi", "たつき"]
SITE_NAMES = ["三橋龍起のブログ", "たつきブログ", "みつはしたつきのブログ", "Tatsuki Mitsuhashi's blog"]
HOME_TITLE = {"ja": "三橋龍起（みつはしたつき）のブログ｜Tany Blog・海外に出たい学生へ"}
TITLE_TAIL = {"ja": "三橋龍起のブログ"}
UA = "Mozilla/5.0 (Macintosh) TanyBlog/1"

# Tags grow from the words in each post (Scrapbox style): a tag is used when its words show up often enough.
TAG_WORDS = {
    "持ち物": ["持ち物", "荷物", "リュック", "バックパック", "パッキング"],
    "お金": ["お金", "費用", "円", "ドル", "予算", "節約", "給料", "時給", "物価"],
    "言葉": ["言語", "語学", "単語", "発音", "文法", "ロシア語", "英語", "エスペラント"],
    "留学": ["留学", "奨学金"],
    "トビタテ": ["トビタテ"],
    "ワーホリ": ["ワーキングホリデー", "ワーホリ"],
    "オーストラリア": ["オーストラリア", "シドニー", "メルボルン", "ブリスベン"],
    "世界一周": ["世界一周"],
    "一人旅": ["一人旅", "1人旅", "ひとり旅"],
    "安全": ["ぼったくり", "詐欺", "トラブル", "安全", "スリ"],
    "ノマド": ["ノマド"],
    "ADHD": ["ADHD"],
    "経営": ["経営", "起業", "経営者"],
    "ZEN大学": ["ZEN大学"],
    "ベトナム": ["ベトナム", "ホーチミン", "ハノイ"],
    "キルギス": ["キルギス", "ビシュケク"],
}
# Genres: a fixed, small set of shelves (2026-12-07). Each post gets 1-2 of them from the words in its title,
# lead, keywords and place (strong) and its body (weak). `genre:` in the front matter (ids or names, comma-separated)
# overrides. Tags (above) stay as finer words under the genres.
GENRES = [
    ("travel", "旅・国", "Travel", ["旅", "一人旅", "旅行", "世界一周", "宿", "ホステル", "カウチサーフィン", "バス", "入国", "ぼったくり", "観光", "島",
                                    "持ち物", "荷物", "パッキング", "ニカラグア", "ペナン", "チェンマイ", "スリランカ", "セブ", "シンガポール", "キルギス",
                                    "ベトナム", "コスタリカ", "セルビア", "ドバイ"]),
    ("study", "留学・大学", "Study abroad", ["留学", "トビタテ", "ZEN大学", "大学", "奨学金", "授業", "通信制"]),
    ("language", "言葉", "Languages", ["言語", "語学", "英語", "ロシア語", "スペイン語", "エスペラント", "単語", "多言語", "日本語", "思考言語", "多読"]),
    ("work", "ワーホリ・働き方", "Work", ["ワーホリ", "ワーキングホリデー", "農園", "時給", "ノマド", "働き方", "就活", "バイト", "仕事", "イベント", "運営"]),
    ("money", "お金・暮らし費", "Money", ["お金", "費用", "生活費", "物価", "家賃", "円", "ドル", "予算", "節約", "貯金", "値段"]),
    ("business", "起業・経営", "Business", ["起業", "経営", "経営者", "株式会社", "会社", "バー", "出店", "事業", "海外進出", "ビジネス", "起業家"]),
    ("health", "体・健康", "Health", ["アトピー", "禁酒", "お酒", "グルテン", "うつ", "肌", "病院", "シーシャ", "健康", "痩せ"]),
    ("habits", "習慣・振り返り", "Habits", ["習慣", "ルーティン", "振り返り", "早起き", "朝4時", "朝5時", "目標", "規律", "記録", "後回し", "新年", "誕生日",
                                         "SNS", "ミュート"]),
    ("mind", "考え方", "Thinking", ["考え", "人生", "自分らしく", "陰口", "感情", "価値", "寛容", "ありがとう", "情熱", "AI時代", "書く", "文章"]),
]
GENRE_NAME = {g: n for g, n, _, _ in GENRES}

AD_LINKS = r"a\.r10\.to|hb\.afl\.rakuten|amzn\.to|amazon\.[a-z.]+/[^)]*tag=|px\.a8\.net|af\.moshimo|click\.linksynergy|valuecommerce"
# The language marks in the header. A language without a version of the page shows "準備中".
LANG_NAMES = [("ja", "JA", "日本語"), ("en", "EN", "English"), ("ru", "RU", "Русский"), ("eo", "EO", "Esperanto"), ("fr", "FR", "Français"),
              ("ar", "AR", "العربية"), ("ta", "TA", "தமிழ்"), ("sw", "SW", "Kiswahili")]


# ---------- languages ----------
# Translations live in desk/data/blog/i18n/<lang>/<slug>.md (same front matter, translated body) and
# i18n/<lang>/ui.json (the interface words). i18n/ui.source.json holds the Japanese words and an English reference.
I18N = os.path.join(DATA, "i18n")
ASSET_V = datetime.now().strftime("%Y%m%d%H%M")  # changes every build, so browsers load new css and js
_L = "ja"          # the language of the page being built
_UI = {}
_HOMES = {}        # lang -> /blog/<lang>/ for every language that has posts


def ui_words(lang):
    if lang in _UI:
        return _UI[lang]
    src = json.load(open(os.path.join(I18N, "ui.source.json"), encoding="utf-8")) if os.path.exists(os.path.join(I18N, "ui.source.json")) else {}
    words = {k: v[0] if lang == "ja" else v[1] for k, v in src.items() if isinstance(v, list)}
    path = os.path.join(I18N, lang, "ui.json")
    if lang != "ja" and os.path.exists(path):
        words.update({k: v for k, v in json.load(open(path, encoding="utf-8")).items() if isinstance(v, str) and v.strip()})
    _UI[lang] = words
    return words


def T(key, **kw):
    w = ui_words(_L).get(key, key)
    return w.format(**kw) if kw else w


# The other sites about the same person: the company, the work profile and the casual one. Every site links to the rest.
WORK_PROFILE = "https://tatsuki.tany.im/"
CASUAL_PROFILE = "https://tatsuki-about.tany.im/"


def family_links():
    """Links to the company, the work profile and the casual profile (for the footer and the menu)."""
    return (f'<a href="{BASE}/">{e(T("menu_company"))}</a><a href="{WORK_PROFILE}">{e(T("menu_work_profile"))}</a>'
            f'<a href="{CASUAL_PROFILE}">{e(T("menu_casual"))}</a>')


def set_lang(lang):
    global _L
    _L = lang


def home_url():
    return "/blog/" if _L == "ja" else f"/blog/{_L}/"


def post_url(slug):
    return f"{home_url()}{slug}/"


def translations(all_posts):
    """lang -> {slug: post} for every translated post whose Japanese original is published."""
    ja = {p["slug"]: p for p in all_posts}
    out = {}
    if not os.path.isdir(I18N):
        return out
    for lang in sorted(os.listdir(I18N)):
        folder = os.path.join(I18N, lang)
        if not os.path.isdir(folder) or lang not in dict((c, 1) for c, _, _ in LANG_NAMES):
            continue
        got = {}
        for name in os.listdir(folder):
            if not name.endswith(".md"):
                continue
            t = read_post(os.path.join(folder, name))
            src = ja.get(t["slug"])
            if not src or not t.get("title"):
                continue
            for k in ("date", "updated", "_img", "_views", "note", "_genres"):
                t[k] = src.get(k)
            if not t.get("image_credit"):
                t["image_credit"] = src.get("image_credit", "")
            t["_min"] = read_min(src["body"])
            got[t["slug"]] = t
        if got:
            out[lang] = got
    return out


# ---------- note -> Markdown ----------

class _Note(HTMLParser):
    """note's article HTML -> our small Markdown. Keeps the writer's words as they are."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.buf, self.stack, self.lists = [], [], [], []
        self.links, self.imgs, self.fig, self.cap, self.inquote = [], [], None, None, False

    def _flush(self, prefix=""):
        text = "".join(self.buf).strip("\n")
        self.buf = []
        lines = [l.rstrip() for l in text.split("\n")]
        text = "\n".join(lines).strip()
        if not text.replace("　", "").strip():
            return
        if self.inquote:
            prefix = "> "
        self.out.append("\n".join(prefix + l for l in text.split("\n")))

    def handle_starttag(self, tag, a):
        a = dict(a)
        if tag in ("strong", "b"):
            self.buf.append("**")
        elif tag == "em":
            self.buf.append("*")
        elif tag == "br":
            self.buf.append("\n")
        elif tag == "a":
            self.links.append(a.get("href") or "")
            self.buf.append("[")
        elif tag in ("ul", "ol"):
            self.lists.append([tag, 0])
        elif tag == "li":
            self.lists[-1][1] += 1
        elif tag == "figure":
            self.fig = {"img": None, "cap": "", "src": a.get("data-src"), "kind": a.get("embedded-service") or ""}
        elif tag == "img" and self.fig is not None:
            self.fig["img"] = a.get("src")
        elif tag == "figcaption":
            self.cap = []
        elif tag == "blockquote":
            self.inquote = True
        elif tag == "hr":
            self.out.append("---")
        self.stack.append(tag)

    def handle_endtag(self, tag):
        while self.stack and self.stack[-1] != tag:
            self.stack.pop()
        if self.stack:
            self.stack.pop()
        if tag in ("strong", "b"):
            self.buf.append("**")
        elif tag == "em":
            self.buf.append("*")
        elif tag == "a":
            href = self.links.pop() if self.links else ""
            self.buf.append(f"]({href})" if href else "]")
        elif tag in ("h2", "h3"):
            t = "".join(self.buf).replace("\n", " ").strip()
            self.buf = []
            if t:
                self.out.append(("## " if tag == "h2" else "### ") + t)
        elif tag == "p":
            if self.lists and "li" in self.stack:
                return
            if self.cap is not None:
                return
            self._flush()
        elif tag == "li":
            kind, n = self.lists[-1]
            t = "".join(self.buf).strip().replace("\n", " ")
            self.buf = []
            if t:
                self.out.append(("1. " if kind == "ol" else "- ") + t)
        elif tag in ("ul", "ol"):
            self.lists.pop()
        elif tag == "figcaption":
            if self.fig is not None:
                self.fig["cap"] = "".join(self.cap).strip()
            self.cap = None
        elif tag == "blockquote":
            self._flush()
            self.inquote = False
        elif tag == "figure":
            f, self.fig = self.fig, None
            if f and f["img"]:
                self.imgs.append(f["img"])
                self.out.append(f"![{f['cap'].replace(']', '')}](img/{len(self.imgs)}.jpg)")
            elif f and f.get("src") and f["src"].startswith("http"):  # an embedded file or page: keep it as a link
                label = {"googleDriveFile": "資料を開く（Google ドライブ）"}.get(f["kind"], "リンクを開く")
                self.out.append(f"[{label}]({f['src']})")
            elif f and f["cap"]:
                self.out.append("> " + f["cap"])

    def handle_data(self, d):
        if "table-of-contents" in self.stack:
            return
        if self.fig is not None and self.fig.get("src") and self.cap is None:
            return  # the preview card of an embedded page: the link is kept, its text is not
        if self.cap is not None:
            self.cap.append(d)
        else:
            self.buf.append(d)


def note_to_md(body):
    p = _Note()
    p.feed(body)
    p.close()
    md = "\n\n".join(p.out)
    md = re.sub(r"\*\*\s*\*\*", "", md)
    md = re.sub(r"\n(- |1\. )([^\n]*)\n\n(?=- |1\. )", lambda m: "\n" + m.group(1) + m.group(2) + "\n", md)
    for _ in range(3):
        md = re.sub(r"^((?:- |1\. ).*)\n\n(?=(?:- |1\. ))", r"\1\n", md, flags=re.M)
    md = re.sub(r"\n{3,}", "\n\n", md).strip()
    return md, p.imgs


def strip_meta(data):
    """Drops EXIF and the like (where a photo was taken) from a JPEG or PNG. The picture itself is not touched."""
    if data[:2] == b"\xff\xd8":
        out, i = bytearray(b"\xff\xd8"), 2
        while i < len(data) - 4 and data[i] == 0xFF:
            marker = data[i + 1]
            if marker == 0xDA:  # start of scan: the picture data follows
                out += data[i:]
                return bytes(out)
            n = struct.unpack(">H", data[i + 2:i + 4])[0]
            if not (0xE1 <= marker <= 0xEF or marker == 0xFE):  # keep APP0 (JFIF) and the real segments
                out += data[i:i + 2 + n]
            i += 2 + n
        return bytes(out) if len(out) > 2 else data
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        out, i = bytearray(data[:8]), 8
        while i < len(data):
            n = struct.unpack(">I", data[i:i + 4])[0]
            kind = data[i + 4:i + 8]
            if kind not in (b"eXIf", b"tEXt", b"iTXt", b"zTXt"):
                out += data[i:i + 12 + n]
            i += 12 + n
        return bytes(out)
    return data


def _get(url, tries=4):
    import time
    for n in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except Exception:
            if n == tries - 1:
                raise
            time.sleep(2 * (n + 1))


def import_note(key, slug, force=False):
    if not re.fullmatch(r"n[0-9a-f]{12}", key) or not re.fullmatch(r"[a-z0-9-]{3,60}", slug):
        raise SystemExit("usage: import-note <note key like n0123456789ab> <slug like my-post>")
    path = os.path.join(POSTS, slug + ".md")
    if os.path.exists(path) and not force:
        raise SystemExit(f"{slug}.md is already there (it may have your edits). Use --force to write it again.")
    cache = os.path.join(DATA, "note", key + ".json")
    if os.path.exists(cache):
        d = json.load(open(cache, encoding="utf-8"))["data"]
    else:
        raw = _get(f"https://note.com/api/v3/notes/{key}")
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        open(cache, "wb").write(raw)
        d = json.loads(raw)["data"]
    md, imgs = note_to_md(d.get("body") or "")
    pics = os.path.join(POSTS, slug, "img")
    os.makedirs(pics, exist_ok=True)
    for n, src in enumerate(imgs, 1):
        url = src.split("?")[0] + "?width=1600"
        open(os.path.join(pics, f"{n}.jpg"), "wb").write(strip_meta(_get(url)))
    eye, cover = d.get("eyecatch"), ""
    if eye:
        data = strip_meta(_get(eye.split("?")[0] + "?width=1600"))
        cover = "cover.png" if data[:4] == b"\x89PNG" else "cover.jpg"
        open(os.path.join(pics, cover), "wb").write(data)
    when = (d.get("publish_at") or "")[:10]
    user = (d.get("user") or {}).get("urlname") or ""
    head = ["---", f"title: {d.get('name', '').strip()}", f"slug: {slug}", f"date: {when}", f"updated: {date.today():%Y-%m-%d}",
            "place: ", "when: ", "cost: ", "days: ", "tags: ", "lead: ", "image: " + ("img/" + cover if eye else ""),
            f"note: https://note.com/{user}/n/{key}" if user else "note: ", "---", ""]
    open(path, "w", encoding="utf-8").write("\n".join(head) + md + "\n")
    print(f"{slug}: {len(md)} chars, {len(imgs)} pictures")


# ---------- reading posts ----------

def read_post(path):
    src = open(path, encoding="utf-8").read()
    meta, body = {}, src
    m = re.match(r"---\n(.*?)\n---\n?(.*)", src, flags=re.S)
    if m:
        for line in m.group(1).split("\n"):
            k, _, v = line.partition(":")
            meta[k.strip()] = v.strip()
        body = m.group(2)
    meta.setdefault("slug", os.path.splitext(os.path.basename(path))[0])
    meta["body"] = body
    return meta


def _due(p):
    """A post from the admin page carries publish_at (its slot): it stays off the site until then."""
    v = p.get("publish_at", "")
    if not v:
        return True
    try:
        now = datetime.fromtimestamp(float(os.environ["BLOG_NOW"]), timezone.utc) if os.environ.get("BLOG_NOW") else datetime.now(timezone.utc)  # tests
        return datetime.fromisoformat(v) <= now
    except ValueError:
        return False


def posts():
    out = []
    if os.path.isdir(POSTS):
        for name in os.listdir(POSTS):
            if name.endswith(".md"):
                p = read_post(os.path.join(POSTS, name))
                if (p.get("draft", "").lower() in ("yes", "true", "1") and not os.environ.get("BLOG_DRAFTS")) or not _due(p):
                    continue  # BLOG_DRAFTS=1 shows drafts: only for a preview site (DESK_TANY_SITE), never the real one
                out.append(p)
    out.sort(key=lambda p: p.get("date", ""), reverse=True)
    return out


def plain(md):
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", md)
    t = re.sub(r"\[\^\d+\]:.*", "", t)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"[#>*`\-]|\[\^\d+\]", "", t)
    return re.sub(r"\s+", " ", t).strip()


def auto_tags(p, limit=6):
    if p.get("tags"):
        return [t.strip().lstrip("#") for t in re.split(r"[,、]", p["tags"]) if t.strip()]
    text = p.get("title", "") * 3 + plain(p["body"])
    found = re.findall(r"(?<![\w#])#([^\s#、。,]{1,20})", p["body"])  # tags written in the post itself
    score = {}
    for tag, words in TAG_WORDS.items():
        n = sum(text.count(w) for w in words)
        if n >= 3 or any(w in p.get("title", "") for w in words):
            score[tag] = n
    tags = list(dict.fromkeys(sorted(score, key=lambda t: -score[t]) + found))
    return tags[:limit]


def auto_genres(p):
    """1-2 genre ids for a post. The front matter's `genre:` wins; otherwise the best match, and a second one
    when it is at least half as strong. A post that matches nothing goes to 考え方."""
    if p.get("genre"):
        by_name = {n: g for g, n, _, _ in GENRES}
        got = [by_name.get(x.strip(), x.strip()) for x in re.split(r"[,、]", p["genre"]) if x.strip()]
        got = [g for g in got if g in GENRE_NAME]
        if got:
            return list(dict.fromkeys(got))[:2]
    title = p.get("title", "")
    meta = " ".join(p.get(k, "") for k in ("lead", "keywords", "place"))
    body = plain(p.get("body", ""))
    score = {}
    for g, _, _, words in GENRES:
        score[g] = sum(4 * title.count(w) + 2 * meta.count(w) for w in words) + min(6, sum(body.count(w) for w in words) / 4)
    best = sorted(score, key=lambda g: -score[g])
    if score[best[0]] <= 0:
        return ["mind"]
    out = [best[0]]
    if score[best[1]] >= max(8, score[best[0]] / 2):
        out.append(best[1])
    return out


def read_min(md):
    return max(1, round(len(plain(md)) / 500))


# ---------- Markdown -> HTML ----------

# the posts on the site in this build. A link to /blog/<slug>/ that is not one of them (a draft, or a post queued
# for a later slot in the admin page) stays plain text until it is published, so no post points at a missing
# page (2026-12-19). None outside a build: links are left alone.
LIVE = None
PAGES = {"about", "albums", "chat", "free", "letter", "photos", "posts", "works", "genre", "tags", "year", "assets", "admin", "feed.xml"}


def _inline(s, notes):
    e = html.escape(s, quote=False)
    e = re.sub(r"\[\^(\d+)\]", lambda m: f'<sup><a href="#s{m.group(1)}">[{m.group(1)}]</a></sup>' if m.group(1) in notes else "", e)

    def link(m):
        text, url = m.group(1), html.unescape(m.group(2)).strip()
        if not re.match(r"^(https?://|/|#|mailto:)", url):
            return text
        own = re.match(r"^/blog/(?:[a-z]{2}/)?([a-z0-9-]+)/?(?:#.*)?$", url)
        if own and LIVE is not None and own.group(1) not in LIVE and own.group(1) not in PAGES:
            return text
        ext = url.startswith("http") and not url.startswith(BASE)
        rel = ' target="_blank" rel="noopener"' if ext else ""
        return f'<a href="{html.escape(url)}"{rel}>{text or html.escape(url)}</a>'
    e = re.sub(r"\[([^\]]*)\]\(([^)\s]+)\)", link, e)
    e = re.sub(r"(?<![\"'=>])(https?://[^\s<>()]+)", lambda m: f'<a href="{m.group(1)}" target="_blank" rel="noopener">{m.group(1)}</a>', e)
    e = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", e)
    e = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", e)
    return e


def render(md, prefix="", credit="写真：筆者"):
    """Body HTML, the headings for the table of contents, the footnotes and the pictures."""
    notes = {}
    for m in re.finditer(r"^\[\^(\d+)\]:\s*(.+)$", md, flags=re.M):
        notes[m.group(1)] = m.group(2)
    md = re.sub(r"^\[\^\d+\]:.*$", "", md, flags=re.M)
    out, toc, pics, n_h = [], [], [], 0
    blocks = re.split(r"\n\s*\n", md.strip())
    for b in blocks:
        b = b.strip("\n")
        if not b.strip():
            continue
        lines = b.split("\n")
        if all(re.fullmatch(r"(#[^#\s]+\s*)+", l.strip()) for l in lines):
            continue  # a line of hashtags: they become the post's tags, not text
        if b.strip() == "---":
            out.append('<hr>')
        elif re.match(r"^#{2,3} ", b):
            for line in lines:
                lvl = 2 if line.startswith("## ") else 3
                t = line[lvl + 1:].strip()
                n_h += 1
                hid = f"h{n_h}"
                if lvl == 2:
                    toc.append((hid, plain(t)))
                out.append(f'<h{lvl} id="{hid}">{_inline(t, notes)}</h{lvl}>')
        elif all(re.match(r"^- ", l) for l in lines):
            out.append("<ul>" + "".join(f"<li>{_inline(l[2:], notes)}</li>" for l in lines) + "</ul>")
        elif all(re.match(r"^\d+\. ", l) for l in lines):
            out.append("<ol>" + "".join("<li>" + _inline(re.sub(r"^\d+\. ", "", l), notes) + "</li>" for l in lines) + "</ol>")
        elif all(l.startswith(">") for l in lines):
            out.append("<blockquote><p>" + "<br>".join(_inline(l.lstrip(">").strip(), notes) for l in lines) + "</p></blockquote>")
        elif re.fullmatch(r'!\[([^\]]*)\]\(([^)\s]+)(?:\s+"([^"]*)")?\)', b.strip()):
            # ![caption](src "credit"): a picture that is not the author's own names where it came from
            m = re.fullmatch(r'!\[([^\]]*)\]\(([^)\s]+)(?:\s+"([^"]*)")?\)', b.strip())
            cap, src, own = m.group(1).strip(), m.group(2), m.group(3)
            remote = src.startswith("https://")
            if not remote:
                pics.append(src)
            cap_html = (_inline(cap, notes) + " · " if cap else "") + html.escape(own or credit)
            ref = ' referrerpolicy="no-referrer"' if remote else ""
            out.append(f'<figure><img src="{html.escape(src if remote else prefix + src)}" alt="{html.escape(cap)}" loading="lazy" decoding="async"{ref}><figcaption>{cap_html}</figcaption></figure>')
        else:
            out.append("<p>" + "<br>".join(_inline(l.strip(), notes) for l in lines) + "</p>")
    return "\n".join(out), toc, notes, pics


# ---------- pages ----------

def conf():
    try:
        return json.load(open(CONF, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def e(s):
    return html.escape(str(s or ""))


def fmt(d):
    try:
        return datetime.strptime(d, "%Y-%m-%d").strftime("%Y.%m.%d")
    except ValueError:
        return d or ""


def lang_picker(have):
    """Language marks. Languages with a version are links; the others say "準備中" and do nothing."""
    items = []
    cur = dict((c, (m, n)) for c, m, n in LANG_NAMES).get(_L, ("JA", "日本語"))
    have = dict(have)
    have.setdefault("ja", "/blog/")
    for code, mark, name in LANG_NAMES:
        if code == _L:
            items.append(f'<li><a aria-current="true" href="{e(have.get(code, home_url()))}"><span class="lm">{mark}</span> {name}</a></li>')
        elif code in have:
            items.append(f'<li><a href="{e(have[code])}" hreflang="{code}" lang="{code}"><span class="lm">{mark}</span> {name}</a></li>')
        else:
            items.append(f'<li><span class="soon" lang="{code}"><span class="lm">{mark}</span> {name} <small>{e(T("lang_soon"))}</small></span></li>')
    return (f'<details class="lang"><summary aria-label="{e(T("choose_lang"))}"><span class="lm">{cur[0]}</span><span class="lname"> {cur[1]}</span></summary><ul>'
            + "".join(items) + "</ul></details>")


def shell(title, main, *, desc="", url="/blog/", image="", kind="website", body_class="", head_extra="", scripts=("deco.js", "ui.js"), up="/blog/", langs=None, alts=None):
    a = "/blog/assets/"
    c = conf()
    og = image or BASE + a + "og.png"
    hu = home_url()
    posts_u = "/blog/posts/" if _L == "ja" else hu
    if langs is None:  # a page with no translation: the other languages go to their home pages
        langs = dict(_HOMES)
    nav = (f'<nav><a href="{hu}">{e(T("nav_top"))}</a><a href="{posts_u}">{e(T("nav_posts"))}</a><a href="/blog/about/">{e(T("nav_about"))}</a><a href="/blog/photos/">{e(T("nav_photos"))}</a><a class="hide-s" href="/blog/chat/">{e(T("nav_consult"))}</a>{lang_picker(langs)}</nav>')
    menu = (f'<details class="burger"><summary aria-label="Menu"><span></span><span></span><span></span></summary><nav aria-label="Menu">'
            f'<a href="{hu}">{e(T("nav_top"))}</a><a href="{posts_u}">{e(T("menu_posts"))}</a><a href="/blog/about/">{e(T("nav_about"))}</a><a href="/blog/photos/">{e(T("menu_photos"))}</a><a href="/blog/works/">{e(T("menu_works"))}</a><a href="/blog/free/">{e(T("menu_free"))}</a>'
            f'<a href="/blog/letter/">{e(T("menu_letter"))}</a><a href="/blog/chat/">{e(T("menu_consult"))}</a>{family_links()}<a href="#top" data-up>{e(T("menu_up"))}</a></nav></details>')
    alt_links = ""
    if alts and len(alts) > 1:
        alt_links = "".join(f'<link rel="alternate" hreflang="{k}" href="{BASE}{v}">' for k, v in alts.items())
        alt_links += f'<link rel="alternate" hreflang="x-default" href="{BASE}{alts.get("ja", "/blog/")}">'
    words = {k: T(k) for k in ("goal", "congrats", "copied", "side_widen", "side_narrow")}
    i18n_js = '<script id="tb-i18n" type="application/json">' + json.dumps(words, ensure_ascii=False).replace("</", "<\\/") + "</script>"
    dir_attr = ' dir="rtl"' if _L == "ar" else ""
    locale = {"ja": "ja_JP", "en": "en_US", "ru": "ru_RU", "eo": "eo", "fr": "fr_FR", "ar": "ar_AR", "ta": "ta_IN", "sw": "sw_KE"}.get(_L, _L)
    if title == TITLE:
        full = HOME_TITLE.get(_L, f"{TITLE} · Tatsuki Mitsuhashi")
    else:
        full = f"{title} | {TITLE_TAIL.get(_L, TITLE + ' · Tatsuki Mitsuhashi')}"
    feed = f'<link rel="alternate" type="application/rss+xml" title="{TITLE}" href="{BASE}/blog/feed.xml">'
    js = "".join(f'<script src="{a}{s}?v={ASSET_V}" defer></script>' for s in scripts)
    foot_sns = " · ".join(f'<a href="{e(u)}" target="_blank" rel="noopener">{e(n)}</a>' for n, u in (c.get("sns") or {}).items())
    return f"""<!DOCTYPE html><html lang="{_L}"{dir_attr}><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(full)}</title><meta name="description" content="{e(desc)}"><link rel="canonical" href="{BASE}{url}">
<meta property="og:type" content="{kind}"><meta property="og:site_name" content="{TITLE}（{e(NAME_FORMS[0]) if _L == 'ja' else 'Tatsuki Mitsuhashi'}）"><meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc)}"><meta property="og:url" content="{BASE}{url}"><meta property="og:image" content="{e(og)}"><meta property="og:locale" content="{locale}"><meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="{a}avatar.svg" type="image/svg+xml">{feed}<link rel="stylesheet" href="{a}blog.css?v={ASSET_V}">{alt_links}{head_extra}{i18n_js}
<script src="/t.js" defer></script></head><body{' class="' + body_class + '"' if body_class else ''}>
<div class="jungle" aria-hidden="true" id="top"></div>
{menu}
<header class="wrap top"><a class="brand" href="{hu}"><img src="{a}avatar.svg" alt="" width="36" height="36"><span>{TITLE}<small>{e(T("site_sub"))}</small></span></a>{nav}</header>
{main}
<div class="ground" aria-hidden="true"></div>
<footer class="wrap foot"><p class="fam">{family_links().replace('</a><a', '</a> · <a')}</p><p>© {date.today().year} <a href="{BASE}/">Tany LLC</a> · <a href="{BASE}/privacy/">{e(T("privacy"))}</a> · <a href="/blog/feed.xml">RSS</a>{' · ' + foot_sns if foot_sns else ''}</p></footer>
{js}</body></html>
"""


def letter(src, title=None, text=None):
    if _L != "ja":  # outside Japanese the box always says the letter is in Japanese
        title, text = T("letter_title"), T("letter_text")
    title = title or "メルマガ（週に1回）"
    text = text or T("letter_text")
    more = ' <a href="/blog/letter/">メルマガについて</a>' if _L == "ja" else ""
    return (f'<section class="letter" id="letter"><h2>{e(title)}</h2><p>{e(text)}</p>'
            f'<form method="post" action="/campus/subscribe"><input type="email" name="email" required placeholder="{e(T("email_ph"))}" aria-label="{e(T("email_ph"))}" autocomplete="email">'
            f'<input class="hp" name="website" tabindex="-1" autocomplete="off" aria-hidden="true"><input type="hidden" name="from" value="{e(src)}">'
            f'<button class="btn-ink">{e(T("letter_btn"))}</button></form><small class="fine">{e(T("letter_fine"))}{more}</small></section>')


def memo(p, short=False):
    items = []
    if p.get("place"):
        items.append(f"<li>📍 <b>{e(p['place'])}</b></li>")
    if not short:
        for k, label in (("when", T("when")), ("days", T("days")), ("cost", T("cost"))):
            if p.get(k):
                items.append(f"<li>{label} <b>{e(p[k])}</b></li>")
    upd = ""
    if not short and p.get("updated") and p.get("updated") != p.get("date"):
        upd = (f'（{T("updated")}：' if _L == "ja" else f' ({T("updated")}: ') + f'<time datetime="{e(p["updated"])}">{fmt(p["updated"])}</time>' + ("）" if _L == "ja" else ")")
    items.append(f'<li><time datetime="{e(p.get("date"))}">{fmt(p.get("date"))}</time>{upd}</li>')
    n = p.get("_min") or read_min(p["body"])
    items.append(f"<li>{e(T('min', n=n) if short else T('read_min', n=n))}</li>")
    return '<ul class="memo">' + "".join(items) + "</ul>"


def thumb(p):
    img = p.get("_img")
    return f'<div class="thumb"><img src="/blog/{p["slug"]}/{e(img)}" alt="" loading="lazy" decoding="async"></div>' if img else '<div class="thumb"></div>'


def author_name():
    c = conf()
    return c.get("name", "三橋龍起") if _L == "ja" else c.get("name_plain", "Tatsuki Mitsuhashi")


def item(p):
    """One post card: picture, title, the writer, its genres (Japanese pages), date and reading time."""
    gs = "".join(f'<span class="gn">{e(GENRE_NAME[g])}</span>' for g in (p.get("_genres") or []) if g in GENRE_NAME) if _L == "ja" else ""
    who = f'<p class="who"><span class="by"><img src="/blog/assets/avatar.svg" alt="" width="16" height="16">{e(author_name())}</span>{gs}</p>'
    return (f'<li class="item" data-date="{e(p["date"])}" data-year="{e(p["date"][:4])}" data-views="{p.get("_views", 0)}"><a href="{post_url(p["slug"])}">{thumb(p)}'
            f'<div><h3>{e(p["title"])}</h3>{who}{memo(p, True)}</div></a></li>')


def year_list(ps):
    """The list with a year line before each year (newest year first). ui.js keeps the lines when re-sorting."""
    out, last = [], None
    for p in ps:
        y = p["date"][:4]
        if y != last:
            out.append(f'<li class="yr" data-year="{y}" id="y{y}"><a href="/blog/year/{y}/">{y}</a></li>')
            last = y
        out.append(item(p))
    return "".join(out)


def tag_slug(t):
    return urllib.request.quote(t, safe="")


def tagline(tags):
    return '<p class="tags">' + "".join(f'<a href="/blog/tags/{tag_slug(t)}/">#{e(t)}</a>' for t in tags) + "</p>"


def genreline(p):
    gs = [g for g in (p.get("_genres") or []) if g in GENRE_NAME]
    return ('<p class="genres">' + "".join(f'<a href="/blog/genre/{g}/">{e(GENRE_NAME[g])}</a>' for g in gs) + "</p>") if gs else ""


def person_ld():
    """The writer as schema.org Person. sameAs ties the blog, the profiles, the company and the SNS to one person for search engines."""
    c = conf()
    same = [WORK_PROFILE, CASUAL_PROFILE, BASE + "/founder/"] + list((c.get("sns") or {}).values())
    alt = [n for n in [c.get("name", "三橋龍起")] + NAME_FORMS if n != c.get("name_plain", "Tatsuki Mitsuhashi")]
    return {"@type": "Person", "name": c.get("name_plain", "Tatsuki Mitsuhashi"), "alternateName": list(dict.fromkeys(alt)),
            "url": BASE + "/blog/about/", "sameAs": same, "worksFor": {"@type": "Organization", "name": "Tany", "url": BASE + "/"}}


def author_box():
    c = dict(conf())
    if _L != "ja":
        c.update(name=c.get("name_plain", "Tatsuki Mitsuhashi"), titles=T("author_titles"), bio=T("author_bio"))
    sns = "".join(f'<a href="{e(u)}" target="_blank" rel="noopener">{e(n)}</a>' for n, u in (c.get("sns") or {}).items())
    en = f' <small class="en">{e(c["name_plain"])}</small>' if _L == "ja" and c.get("name_plain") else ""
    return (f'<section class="author"><img src="/blog/assets/avatar.svg" alt="" class="av" data-boing><div><p class="by">{e(T("written_by"))}</p><h2>{e(c.get("name", "三橋龍起"))}{en}</h2>'
            f'<p class="titles">{e(c.get("titles", ""))}</p><p>{e(c.get("bio", ""))}</p><div class="links"><a href="/blog/about/">{e(T("nav_about"))}</a><a href="{WORK_PROFILE}">{e(T("menu_work_profile"))}</a><a href="{CASUAL_PROFILE}">{e(T("menu_casual"))}</a>{sns}</div></div></section>'
            f'<section class="consult"><a class="btn-salmon" href="/blog/chat/">{e(T("consult_btn"))}</a><small>{e(T("consult_note") if _L != "ja" else "旅・留学・ワーホリ・言葉のこと。フォームから送ると、メールで返事が届きます。")}</small></section>')


def share(p, where):
    """Share links. Each carries utm_source so the site's numbers show where readers came from."""
    u = f"{BASE}{post_url(p['slug'])}"
    q = urllib.request.quote
    def to(src):
        return q(f"{u}?utm_source={src}&utm_medium=social&utm_campaign=share", safe="")
    t = q(p["title"], safe="")
    links = [("X", f"https://x.com/intent/post?text={t}&url={to('x')}", "x"),
             ("Facebook", f"https://www.facebook.com/sharer/sharer.php?u={to('facebook')}", "fb"),
             ("LINE", f"https://social-plugins.line.me/lineit/share?url={to('line')}", "line"),
             ("Threads", f"https://www.threads.net/intent/post?text={t}%20{to('threads')}", "th")]
    a = "".join(f'<a class="sh sh-{k}" href="{e(h)}" target="_blank" rel="noopener" data-share-to="{k}">{n}</a>' for n, h, k in links)
    a += f'<button type="button" class="sh sh-copy" data-copy="{e(u)}">{e(T("copy_link"))}</button>'
    a += f'<button type="button" class="sh sh-more" data-share="{e(u)}" data-title="{e(p["title"])}" hidden>{e(T("share_more"))}</button>'
    head = T("share_top") if where == "top" else T("share_end")
    return f'<div class="share share-{where}"><p>{head}</p><div class="sh-row">{a}</div></div>'


def recommend(slug, side=False):
    """The small box of things the writer uses (and Tany's own things first), Japanese pages only."""
    if _L != "ja":
        return ""
    try:
        r = json.load(open(RECO, encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    items = [i for i in r.get("items", []) if i.get("url") and slug not in i["url"]]
    own = [i for i in items if i.get("kind") == "tany"]
    gear = [i for i in items if i.get("kind") != "tany"]
    if gear:  # a different few on each post, the same on every build
        k = sum(ord(ch) for ch in slug) % len(gear)
        gear = gear[k:] + gear[:k]
    pick = (own + gear)[: int(r.get("show", 3))]
    if not pick:
        return ""

    def link(i):
        ext = i["url"].startswith("http")
        return f'href="{e(i["url"])}"' + (' target="_blank" rel="noopener sponsored"' if i.get("pr") else (' target="_blank" rel="noopener"' if ext else ""))

    def pic(i):
        if i.get("img"):
            return f'<img src="{e(i["img"])}" alt="" width="64" height="64" loading="lazy" decoding="async">'
        return f'<span class="reco-ini" aria-hidden="true">{e(i["name"][:1])}</span>'

    more = "".join(f'<a {link(m)}>{e(m["label"])}</a>' for m in r.get("more", []))
    if side:
        lis = "".join(f'<li><a {link(i)}>{pic(i)}<span><b>{e(i["name"])}</b><small>{e(i["say"])}</small></span></a></li>' for i in pick)
        return f'<section class="side-reco"><h2>ちょこっとおすすめ</h2><ul>{lis}</ul><p class="reco-more">{more}</p></section>'
    lis = "".join(f'<li class="{"own" if i.get("kind") == "tany" else ""}">{pic(i)}<div><b>{e(i["name"])}</b><p>{e(i["say"])}</p>'
                  f'<a class="reco-go" {link(i)}>{e(i.get("label") or "見る")} →</a></div></li>' for i in pick)
    pr = '<p class="reco-pr">楽天アフィリエイトのリンクも入ってる。</p>' if any(i.get("pr") for i in pick) else ""
    return f'<section class="reco"><h2 class="sec-h">ちょこっとおすすめ</h2><p class="reco-sub">僕が実際に使ってて、これはいいよってやつ。</p><ul>{lis}</ul><p class="reco-more">{more}</p>{pr}</section>'


def post_page(p, all_posts, tags_of, have=None):
    tr = _L != "ja"
    body, toc, notes, pics = render(p["body"], prefix=f"/blog/{p['slug']}/" if tr else "", credit=T("photo_by"))
    tags = [] if tr else tags_of[p["slug"]]
    lead = p.get("lead") or ""
    hero = ""
    if p.get("_img"):
        who = _inline(p["image_credit"], {}) if p.get("image_credit") else e(T("photo_by"))
        hero = f'<figure class="hero"><img src="{e(("/blog/" + p["slug"] + "/") if tr else "")}{e(p["_img"])}" alt="" decoding="async"><figcaption>{e(p.get("place") or "")}{" · " if p.get("place") else ""}<span class="credit">{who}</span></figcaption></figure>'
    elif p.get("image_credit"):
        hero = f'<p class="credit">{_inline(p["image_credit"], {})}</p>'
    pr = ""
    if re.search(AD_LINKS, p["body"]):
        pr = f'<p class="pr">{e(T("pr"))}</p>\n'
    toc_html = ""
    if len(toc) >= 3:
        toc_html = f'<nav class="toc" aria-label="{e(T("toc"))}"><h2>{e(T("toc"))}</h2><ol>' + "".join(f'<li><a href="#{i}">{e(t)}</a></li>' for i, t in toc) + "</ol></nav>"
    # the letter box goes in the middle, before the heading nearest the half of the post
    heads = [m.start() for m in re.finditer(r"<h2 ", body)]
    if len(heads) >= 3:
        mid = min(heads, key=lambda x: abs(x - len(body) / 2))
        body = body[:mid] + letter("blog-" + p["slug"] + ("" if not tr else "-" + _L), "続きの話はメルマガで", "ブログに書かない話を、週に1回の手紙で届けます。") + "\n" + body[mid:]
    src_items = []
    for n, v in sorted(notes.items(), key=lambda x: int(x[0])):
        parts = [x.strip() for x in v.split("|")]
        t = e(parts[0])
        if len(parts) > 1 and parts[1].startswith("http"):
            t = f'<a href="{e(parts[1])}" target="_blank" rel="noopener">{t}</a>'
        if len(parts) > 2 and parts[2]:
            t += f" {e(parts[2])}"
        src_items.append(f'<li id="s{n}">{t}</li>')
    if p.get("note"):
        if tr:
            src_items.append(f'<li><a href="{e(p["note"])}" target="_blank" rel="noopener">{e(T("first_on_note", date=fmt(p.get("date"))))}</a></li>')
        else:
            src_items.append(f'<li>初出：<a href="{e(p["note"])}" target="_blank" rel="noopener">note（{fmt(p.get("date"))}）</a>。このブログに移すときに見出しと写真を整えました。</li>')
    sources = f'<section class="sources" id="src"><h2>{e(T("sources"))}</h2><ol>{"".join(src_items)}</ol></section>' if src_items else ""
    i = all_posts.index(p)
    newer, older = (all_posts[i - 1] if i > 0 else None), (all_posts[i + 1] if i + 1 < len(all_posts) else None)
    pager = '<nav class="pager">' + (f'<a href="{post_url(older["slug"])}">{e(T("prev"))}<br><b>{e(older["title"])}</b></a>' if older else "<span></span>") + \
        (f'<a href="{post_url(newer["slug"])}">{e(T("next"))}<br><b>{e(newer["title"])}</b></a>' if newer else "<span></span>") + "</nav>"
    jt = set(tags_of[p["slug"]])
    rel = [q for q in all_posts if q is not p and set(tags_of[q["slug"]]) & jt]
    rel.sort(key=lambda q: -len(set(tags_of[q["slug"]]) & jt))
    related = ""
    if rel:
        related = f'<section class="related"><h2 class="sec-h">{e(T("related"))}</h2><ul class="list">{"".join(item(q) for q in rel[:4])}</ul></section>'
    ld = {"@context": "https://schema.org", "@type": "BlogPosting", "headline": p["title"], "datePublished": p.get("date"), "dateModified": p.get("updated") or p.get("date"),
          "author": person_ld(), "inLanguage": _L,
          "mainEntityOfPage": f"{BASE}{post_url(p['slug'])}", "keywords": ", ".join([k.strip() for k in (p.get("keywords") or "").split(",") if k.strip()] + tags),
          "description": p.get("lead", ""), "publisher": {"@type": "Organization", "name": "Tany", "url": BASE + "/"}}
    if not tr and conf().get("name") and conf().get("name") != ld["author"]["name"]:
        ld["author"]["alternateName"] = conf()["name"]
    if p.get("_img"):
        ld["image"] = f"{BASE}/blog/{p['slug']}/{p['_img']}"
    pop = sorted([q for q in all_posts if q is not p], key=lambda q: (-q.get("_views", 0), q["date"]), reverse=False)[:4]
    side_toc = (f'<nav class="side-toc" aria-label="{e(T("toc"))}"><h2>{e(T("toc"))}</h2><ol>' + "".join(f'<li><a href="#{i}">{e(t)}</a></li>' for i, t in toc) + "</ol></nav>") if toc else ""
    c = dict(conf())
    if tr:
        c.update(name=c.get("name_plain", "Tatsuki Mitsuhashi"), titles=T("author_titles"))
    side = (f'<aside class="side" aria-label="Side"><button type="button" class="widen" data-widen aria-pressed="false">{e(T("side_widen"))}</button>{side_toc}'
            f'<section class="side-me"><img src="/blog/assets/avatar.svg" alt="" width="56" height="56" data-boing><b>{e(c.get("name", "三橋龍起"))}</b><small>{e(c.get("titles", ""))}</small><a href="/blog/about/">{e(T("nav_about"))}</a></section>'
            f'<section class="side-pop"><h2>{e(T("side_popular"))}</h2><ol>' + "".join(f'<li><a href="{post_url(q["slug"])}">{e(q["title"])}</a></li>' for q in pop) + '</ol></section>'
            + recommend(p["slug"], side=True) +
            f'<a class="side-letter" href="/blog/letter/">{e(T("side_letter"))}</a></aside>')
    ai_note = ""
    if tr:
        ai_note = f'<p class="ai-note">{e(T("ai_note"))} <a href="/blog/{p["slug"]}/" hreflang="ja" lang="ja">{e(T("original"))}</a></p>'
    crumb = (f'<p class="crumb"><a href="/blog/">トップ</a> › <a href="/blog/posts/">記事</a>' + (' › <a href="/blog/genre/' + p["_genres"][0] + '/">' + e(GENRE_NAME[p["_genres"][0]]) + '</a>' if p.get("_genres") else '') + '</p>') if not tr else \
        f'<p class="crumb"><a href="{home_url()}">{e(T("nav_top"))}</a></p>'
    main = f"""<main class="wrap with-side"><article class="narrow">
<header class="article-head">{crumb}<h1 class="art-h1">{e(p["title"])}</h1>
{memo(p)}{genreline(p) if not tr else ''}{tagline(tags) if tags else ''}{share(p, "top")}</header>
{ai_note}
{hero}
<div class="body art-body">
{'<p class="lead">' + e(lead) + '</p>' if lead else ''}
{pr}{toc_html}
{body}
{sources}
</div>
{share(p, "end")}
{author_box()}
{recommend(p["slug"])}
{pager}
{related}
</article>
{side}</main>"""
    desc = lead or plain(p["body"])[:110]
    img = f"{BASE}/blog/{p['slug']}/{p['_img']}" if p.get("_img") else ""
    crumbs = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": "Tany Blog", "item": f"{BASE}{home_url()}"},
        {"@type": "ListItem", "position": 2, "name": p["title"], "item": f"{BASE}{post_url(p['slug'])}"}]}
    head = "".join('<script type="application/ld+json">' + json.dumps(x, ensure_ascii=False).replace("</", "<\\/") + "</script>" for x in (ld, crumbs))
    have = have or {}
    return shell(p["title"], main, desc=desc, url=post_url(p["slug"]), image=img, kind="article", body_class="is-article", head_extra=head, langs=have, alts=have)


def isles():
    if _L != "ja":
        return (f'<nav class="isles" aria-label="Tatsania">'
                f'<a data-isle="posts" href="{home_url()}"><b>{e(T("nav_posts"))}</b><small></small></a>'
                f'<a data-isle="about" href="/blog/about/"><b>{e(T("nav_about"))}</b><small>日本語</small></a>'
                f'<a data-isle="chat" href="/blog/chat/"><b>{e(T("nav_consult"))}</b><small></small></a>'
                f'<a data-isle="works" href="/blog/works/"><b>{e(T("menu_works"))}</b><small>日本語</small></a>'
                f'<a data-isle="made" href="{BASE}/"><b>{e(T("menu_company"))}</b><small></small></a></nav>')
    return """<h2 class="sec-h">島めぐり</h2>
<nav class="isles" aria-label="ブログの島">
<a data-isle="posts" href="/blog/posts/"><b>記事の島</b><small>記事の一覧</small></a>
<a data-isle="about" href="/blog/about/"><b>たつきの家</b><small>プロフィール</small></a>
<a data-isle="chat" href="/blog/chat/"><b>相談の島</b><small>旅の無料相談</small></a>
<a data-isle="letter" href="/blog/letter/"><b>メルマガ</b><small>週に1回の手紙</small></a>
<a data-isle="photos" href="/blog/photos/"><b>写真の島</b><small>写真とフォトブック</small></a>
<a data-isle="works" href="/blog/works/"><b>アジト</b><small>作ったもの</small></a>
<a data-isle="free" href="/blog/free/"><b>道具箱</b><small>無料の資料・道具</small></a>
<a data-isle="made" href="https://tany.im/"><b>会社</b><small>Tany</small></a>
</nav>"""


def cloud(counts, kind, here=None, label=""):
    """A cloud of genres or tags: bigger when more posts have it. Only the 5 biggest get a color; the rest
    are white, so the eye finds the main shelves first."""
    if not counts:
        return ""
    top = max(n for _, n in counts)
    a = f'<nav class="filters cloud" aria-label="{e(label)}">'
    if kind == "genre":
        cur0 = ' aria-current="true"' if here == "" else ""
        a += f'<a class="t2" href="/blog/posts/"{cur0}>すべて</a>'
    for i, (k, n) in enumerate(counts):
        cur = ' aria-current="true"' if k == here else ""
        r = n / top if top else 0
        size = 4 if r >= .75 else 3 if r >= .45 else 2 if r >= .2 else 1
        color = f" c{i}" if i < 5 else " plain"
        if kind == "genre":
            href, text = f"/blog/genre/{k}/", GENRE_NAME.get(k, k)
        else:
            href, text = f"/blog/tags/{tag_slug(k)}/", "#" + k
        a += f'<a class="t{size}{color}" href="{href}"{cur}>{e(text)} <small>{n}</small></a>'
    return a + "</nav>"


def years_nav(year_counts, here=None):
    a = '<nav class="filters years" aria-label="年">'
    for y, n in year_counts:
        cur = ' aria-current="true"' if y == here else ""
        a += f'<a href="/blog/year/{y}/"{cur}>{y} <small>{n}</small></a>'
    return a + "</nav>"


def browse(idx, genre=None, tag=None, year=None):
    """The way in, near the top of every list page: genres first, then years, then the finer tags."""
    return (f'<section class="browse" aria-label="記事を探す">'
            f'<h2 class="sec-h">ジャンル</h2>{cloud(idx["genres"], "genre", genre, "ジャンル")}'
            f'<h2 class="sec-h small">年</h2>{years_nav(idx["years"], year)}'
            f'<h2 class="sec-h small">タグ</h2>{cloud(idx["tags"], "tag", tag, "タグ")}</section>')


def home(all_posts, idx):
    main = f"""<section class="worldwrap" aria-label="タッツァニア共和国">
<div class="worldbox"><svg id="world" role="img" aria-label="赤い髪の龍起といろいろな人が、顔のある建物の並ぶ小さな星を歩いている絵"></svg></div>
<div class="wrap hello"><p class="by">三橋龍起（みつはしたつき）のブログ<span>Tatsuki Mitsuhashi</span></p><h1>世界を回りながら、<br>学んだことを手紙のように。</h1><p>ようこそ、タッツァニア共和国へ。持ち物、お金、言葉、人。旅と留学とノマド生活の、本当の数字と失敗をそのまま書いています。</p></div>
</section>
<main class="wrap">
{browse(idx)}
{order_row("新着")}
<ul class="list cap" id="list" data-cap="3">{"".join(item(p) for p in all_posts)}</ul>
<p class="more"><a class="btn-ink" href="/blog/posts/">記事の一覧を開く（{len(all_posts)}本）</a></p>
{home_photos()}
{isles()}
{letter("blog-home", text="新しい記事と、ブログに書かない話を手紙で届けます。")}
</main>"""
    return shell(TITLE, main, desc=HOME_DESC, url="/blog/", scripts=("world.js", "deco.js", "ui.js"), alts=dict(_HOMES), head_extra=site_ld())


def home_photos():
    """The newest photos he picked, on the top page (2026-12-20: the blog is posts and photos)."""
    if _L != "ja":
        return ""
    import blog_gallery as G
    return G.home_strip([p for p in G.scan(make_copies=False) if p["pick"] == "yes"])


HOME_DESC = ("三橋龍起（みつはし たつき / Tatsuki Mitsuhashi）のブログ。海外に出たい学生へ。"
             "トビタテ留学・ワーホリ・ノマド生活・リュック1つの持ち物・多言語の勉強法・お金の、本当の数字と失敗。")


def site_ld():
    """The blog as schema.org WebSite with every name people search for, written by the Person."""
    ld = {"@context": "https://schema.org", "@type": "WebSite", "name": TITLE, "alternateName": SITE_NAMES,
          "url": BASE + "/blog/", "inLanguage": "ja", "author": person_ld(), "publisher": person_ld()}
    return '<script type="application/ld+json">' + json.dumps(ld, ensure_ascii=False).replace("</", "<\\/") + "</script>"


def order_row(title):
    return (f'<div class="sec-row"><h2 class="sec-h" data-title-new="{e(title)}" data-title-pop="人気">{e(title)}</h2><div class="order" role="group" aria-label="並べ方">'
            '<button type="button" aria-pressed="true" data-order="new">新しい順</button><button type="button" aria-pressed="false" data-order="old">古い順</button>'
            '<button type="button" aria-pressed="false" data-order="pop">人気順</button></div></div>')


def posts_page(all_posts, idx):
    main = f"""<main class="wrap"><h1 class="tag-h">記事の一覧 <small>{len(all_posts)}本</small></h1>
{browse(idx, genre="")}
{order_row("すべての記事")}
<ul class="list" id="list">{year_list(all_posts)}</ul>
{letter("blog-posts")}
</main>"""
    return shell("記事の一覧", main, desc=f"Tany Blog の記事 {len(all_posts)} 本。ジャンル・年・タグで探せます。", url="/blog/posts/")


def list_page(h1, ps, idx, *, url, desc, src, crumb, **here):
    main = f"""<main class="wrap"><p class="crumb"><a href="/blog/">トップ</a> › <a href="/blog/posts/">記事</a> › {e(crumb)}</p><h1 class="tag-h">{e(h1)} <small>{len(ps)}本</small></h1>
{browse(idx, **here)}
{order_row(h1)}
<ul class="list" id="list">{year_list(ps)}</ul>
{letter(src)}
</main>"""
    return shell(h1, main, desc=desc, url=url)


def letter_page():
    main = f"""<main class="wrap"><article class="narrow">
<header class="article-head"><h1 class="art-h1">メルマガ「三橋龍起のSNSでは言えないこと」</h1>
<p class="lead">週に1回、世界のどこかから手紙を送ります。無料です。</p></header>
<div class="body">
<h2>届くもの</h2>
<ul class="checks"><li>ブログの新しい記事のお知らせ</li><li>ブログには書かない、旅の途中の話と本当の数字</li><li>メルマガだけで読めるもの（限定の記事や資料）</li></ul>
<h2>受け取り方</h2>
<p>メールアドレスを入れて送ると、確認のメールが届きます。中のボタンを押すと登録が終わります。止めるときは、毎回のメールの下から1クリックです。</p>
</div>
{letter("blog-letter", "手紙を受け取る", "週に1回。いつでも止められます。")}
<p>これまでの号は <a href="{BASE}/campus/">tany.im/campus</a> で読めます。</p>
</article></main>"""
    return shell("メルマガ", main, desc="週に1回の無料のメルマガ「三橋龍起のSNSでは言えないこと」。新しい記事と、ブログに書かない話。", url="/blog/letter/")


WORK_STATES = {"open": "開業中", "sleep": "休眠中", "closed": "閉じた", "done": "終わった", "handed": "引き継いだ"}
WORK_KINDS = {"shop": "お店", "company": "会社", "event": "イベント", "service": "サービス", "tool": "道具"}
WORKS_IMG = os.path.join(DATA, "works")   # photos for the works page: desk/data/blog/works/<file>


def work_cover(kind, i):
    """A drawn cover in the blog's sticker style, used until a real photo is added."""
    sky = ["#CFE9F7", "#FFF3C4", "#F9D3DF", "#D7E9D9", "#E6DBF6"][i % 5]
    ink = "#22201C"
    face = (f'<circle cx="150" cy="118" r="7" fill="#fff" stroke="{ink}" stroke-width="3"/><circle cx="178" cy="118" r="7" fill="#fff" stroke="{ink}" stroke-width="3"/>'
            f'<circle cx="151" cy="118" r="3" fill="{ink}"/><circle cx="179" cy="118" r="3" fill="{ink}"/><path d="M156 132 Q164 140 172 132" fill="none" stroke="{ink}" stroke-width="3" stroke-linecap="round"/>'
            '<ellipse cx="138" cy="130" rx="6" ry="3.5" fill="#F29CB7"/><ellipse cx="190" cy="130" rx="6" ry="3.5" fill="#F29CB7"/>')
    if kind == "shop":
        art = (f'<rect x="96" y="80" width="136" height="110" rx="6" fill="#FFF8E8" stroke="{ink}" stroke-width="4"/>'
               f'<path d="M86 82 L242 82 L232 52 L96 52 Z" fill="#E8735A" stroke="{ink}" stroke-width="4" stroke-linejoin="round"/>'
               f'<path d="M112 52 L106 82 M138 52 L134 82 M164 52 L164 82 M190 52 L194 82 M216 52 L222 82" stroke="#FFF8E8" stroke-width="7"/>'
               f'<rect x="146" y="148" width="36" height="42" fill="#7FC8B8" stroke="{ink}" stroke-width="4"/>'
               f'<path d="M60 190 Q70 150 80 190 M248 190 Q258 140 268 190" fill="#B9DFA8" stroke="{ink}" stroke-width="3"/>' + face)
    elif kind == "event":
        art = (f'<path d="M70 190 L258 190 L240 150 L88 150 Z" fill="#B48CE0" stroke="{ink}" stroke-width="4" stroke-linejoin="round"/>'
               f'<rect x="120" y="70" width="88" height="60" rx="8" fill="#F5D34A" stroke="{ink}" stroke-width="4"/>'
               + "".join(f'<circle cx="{x}" cy="172" r="12" fill="{c}" stroke="{ink}" stroke-width="3"/>' for x, c in ((100, "#F29CB7"), (134, "#7DB3F0"), (168, "#7FC8B8"), (202, "#E8735A"), (236, "#F5D34A")))
               + face.replace('cy="118"', 'cy="98"').replace("M156 132 Q164 140 172 132", "M156 110 Q164 118 172 110").replace('cy="130"', 'cy="108"'))
    elif kind in ("service", "tool"):
        art = (f'<rect x="104" y="60" width="120" height="130" rx="18" fill="#7DB3F0" stroke="{ink}" stroke-width="4"/>'
               f'<rect x="118" y="78" width="92" height="70" rx="8" fill="#FFF8E8" stroke="{ink}" stroke-width="3"/>'
               f'<circle cx="164" cy="170" r="9" fill="#F5D34A" stroke="{ink}" stroke-width="3"/>' + face.replace('cy="118"', 'cy="108"').replace("M156 132 Q164 140 172 132", "M156 122 Q164 130 172 122").replace('cy="130"', 'cy="120"'))
    else:  # company
        art = (f'<rect x="110" y="50" width="108" height="140" rx="6" fill="#7DB3F0" stroke="{ink}" stroke-width="4"/>'
               + "".join(f'<rect x="{x}" y="{y}" width="18" height="14" fill="#FFF8E8" stroke="{ink}" stroke-width="2"/>' for x in (124, 155, 186) for y in (64, 86))
               + f'<rect x="150" y="160" width="28" height="30" fill="#E8735A" stroke="{ink}" stroke-width="4"/>' + face.replace('cy="118"', 'cy="126"').replace("M156 132 Q164 140 172 132", "M156 140 Q164 148 172 140").replace('cy="130"', 'cy="138"'))
    return (f'<svg viewBox="0 0 328 220" role="img" aria-hidden="true" preserveAspectRatio="xMidYMid slice"><rect width="328" height="220" fill="{sky}"/>'
            f'<circle cx="280" cy="40" r="18" fill="#F5D34A" stroke="{ink}" stroke-width="3"/><path d="M0 190 H328 V220 H0 Z" fill="#B9DFA8" stroke="{ink}" stroke-width="3"/>{art}</svg>')


def works_page():
    """Things he made (shops, companies, events, and later services), as a picture gallery. From works.json (not in the public repo)."""
    path = os.path.join(DATA, "works.json")
    items = [w for w in (json.load(open(path, encoding="utf-8")) if os.path.exists(path) else []) if not w.get("hide")]
    items.sort(key=lambda w: (not w.get("featured"), w.get("state") != "open"))
    cards = []
    for i, w in enumerate(items):
        st = WORK_STATES.get(w.get("state", ""), "")
        badge = f'<span class="st st-{e(w.get("state"))}">{e(st)}</span>' if st else ""
        kind = WORK_KINDS.get(w.get("kind", ""), "")
        img = w.get("image") or ""
        cover = (f'<img src="/blog/works/{e(img)}" alt="{e(w.get("name"))}" loading="lazy" decoding="async">'
                 if img and os.path.exists(os.path.join(WORKS_IMG, img)) else work_cover(w.get("kind", ""), i))
        link = f'<a class="work-link" href="{e(w["url"])}" target="_blank" rel="noopener">{e(w.get("link") or "くわしく見る")}</a>' if w.get("url") else ""
        cls = "work featured" if w.get("featured") else "work"
        cards.append(f'<li class="{cls}"><div class="work-cover">{cover}{badge}</div><div class="work-body">'
                     f'<p class="work-kind">{e(kind)}</p><h2>{e(w.get("name"))}</h2>'
                     f'<p class="work-meta">📍 {e(w.get("place", ""))}{" · " if w.get("place") and w.get("years") else ""}{e(w.get("years", ""))}</p>'
                     f'<p>{e(w.get("what", ""))}</p>{link}</div></li>')
    main = f"""<main class="wrap"><header class="article-head"><h1 class="art-h1">作ったもの・アジト</h1>
<p class="lead">これまでに開いた店や会社、イベント。閉じたものも、アジトとして残しています。これから作る道具やサービスも、ここに並べていきます。</p></header>
<ul class="works gallery">{"".join(cards) or "<li>準備中です。</li>"}</ul>
<p>お仕事の相談は <a href="{BASE}/">tany.im</a> から。</p>
</main>"""
    return shell("作ったもの・アジト", main, desc="三橋龍起がこれまでに開いた店や会社、イベント。", url="/blog/works/")


FREE_KINDS = {"slides": "スライド", "worksheet": "ワークシート", "template": "テンプレート", "tool": "道具", "pdf": "PDF"}


def free_page(published=()):
    """Materials and tools he made, free to use. From free.json (not in the public repo): one item per material,
    each linked to the post that explains why and how to use it."""
    path = os.path.join(DATA, "free.json")
    items = [w for w in (json.load(open(path, encoding="utf-8")) if os.path.exists(path) else []) if not w.get("hide") and (not w.get("post") or w["post"] in published)]  # an item waits for its post
    items.sort(key=lambda w: w.get("date", ""), reverse=True)
    cards = []
    for i, w in enumerate(items):
        cover = (f'<img src="{e(w["cover"])}" alt="{e(w.get("name"))}" loading="lazy" decoding="async">'
                 if w.get("cover") else work_cover("tool", i))
        links = "".join(f'<a class="work-link" href="{e(u)}" target="_blank" rel="noopener">{e(t)}</a> '
                        for t, u in (w.get("links") or []))
        post = f'<a class="work-link" href="/blog/{e(w["post"])}/">使い方と作った理由を読む</a>' if w.get("post") else ""
        cards.append(f'<li class="work"><div class="work-cover">{cover}</div><div class="work-body">'
                     f'<p class="work-kind">{e(" · ".join(FREE_KINDS.get(k, k) for k in w.get("kinds", [])))}</p><h2>{e(w.get("name"))}</h2>'
                     f'<p class="work-meta">{e(w.get("date", "").replace("-", "."))}</p>'
                     f'<p>{e(w.get("what", ""))}</p><p>{post}</p><p>{links}</p></div></li>')
    main = f"""<main class="wrap"><header class="article-head"><h1 class="art-h1">無料の資料・道具</h1>
<p class="lead">僕が作った資料や道具を、ここに置いていきます。どれも無料で、自由に使ってください。使ったら「使ったよ」の一言や、もっとこうした方がいいというアドバイスをもらえるとうれしいです。</p></header>
<ul class="works gallery">{"".join(cards) or "<li>準備中です。</li>"}</ul>
<p>感想やアドバイスは <a href="/blog/chat/">無料相談のフォーム</a> から送れます。</p>
</main>"""
    return shell("無料の資料・道具", main, desc="三橋龍起が作った資料や道具。無料で自由に使えます。", url="/blog/free/")


def lang_home(lang_posts, have):
    """The home page of one language: the world, a hello, and the posts translated into it."""
    main = f"""<section class="worldwrap" aria-label="Tatsania">
<div class="worldbox"><svg id="world" role="img" aria-label="Tatsania"></svg></div>
<div class="wrap hello"><h1>{e(T("home_h1"))}</h1><p>{e(T("home_intro"))}</p></div>
</section>
<main class="wrap">
<div class="sec-row"><h2 class="sec-h" data-title-new="{e(T("posts_in_lang"))}" data-title-pop="{e(T("popular"))}">{e(T("posts_in_lang"))}</h2><div class="order" role="group">
<button type="button" aria-pressed="true" data-order="new">{e(T("sort_new"))}</button><button type="button" aria-pressed="false" data-order="old">{e(T("sort_old"))}</button><button type="button" aria-pressed="false" data-order="pop">{e(T("sort_pop"))}</button></div></div>
<ul class="list" id="list">{"".join(item(p) for p in lang_posts)}</ul>
<p class="more"><a class="btn-ink" href="/blog/" hreflang="ja">{e(T("jp_only_more"))}</a></p>
{isles()}
{letter("blog-home-" + _L)}
</main>"""
    return shell(TITLE, main, desc=T("home_desc"), url=home_url(), scripts=("world.js", "deco.js", "ui.js"), langs=have, alts=have)


def tag_page(t, ps, idx):
    return list_page(f"#{t} の記事", ps, idx, url=f"/blog/tags/{tag_slug(t)}/", desc=f"Tany Blog の #{t} の記事 {len(ps)} 本。", src="blog-tag", crumb="タグ", tag=t)


def genre_page(g, ps, idx):
    n = GENRE_NAME[g]
    return list_page(f"{n} の記事", ps, idx, url=f"/blog/genre/{g}/", desc=f"Tany Blog の「{n}」の記事 {len(ps)} 本。", src="blog-genre", crumb="ジャンル", genre=g)


def year_page(y, ps, idx):
    return list_page(f"{y}年の記事", ps, idx, url=f"/blog/year/{y}/", desc=f"Tany Blog の {y}年に書いた記事 {len(ps)} 本。", src="blog-year", crumb="年", year=y)


def about_page():
    c = conf()
    body = c.get("about_html") or "<p>準備中です。</p>"
    main = f'<main class="wrap"><article class="narrow">{body}{letter("blog-about")}</article></main>'
    ld = {"@context": "https://schema.org", "@type": "ProfilePage", "mainEntity": person_ld()}
    head = '<script type="application/ld+json">' + json.dumps(ld, ensure_ascii=False).replace("</", "<\\/") + "</script>"
    return shell("三橋龍起（みつはし たつき）について", main, desc="三橋龍起（みつはし たつき / Tatsuki Mitsuhashi）のプロフィール。" + c.get("bio", ""), url="/blog/about/", body_class="is-about", head_extra=head)


def chat_page():
    main = """<main class="wrap"><article class="narrow">
<header class="article-head"><h1 class="art-h1">旅の無料相談</h1><p class="lead">旅、留学、ワーホリ、ノマド生活、言葉の勉強のことを気軽に送ってください。読んだらメールで返事をします。お金はかかりません。</p></header>
<form class="chatform" method="post" action="/blog/chat">
<label>お名前<input name="name" autocomplete="name" maxlength="80"></label>
<label>メールアドレス<input type="email" name="email" autocomplete="email" required maxlength="254"></label>
<label>どんなこと<select name="topic"><option>旅・バックパック</option><option>留学・トビタテ</option><option>ワーホリ</option><option>ノマド・お金</option><option>言葉の勉強</option><option>そのほか</option></select></label>
<label>聞きたいこと<textarea name="msg" rows="6" required minlength="10" maxlength="4000" placeholder="例：来年の春にベトナムへ1か月行きます。予算の目安を知りたいです。"></textarea></label>
<input class="hp" name="website" tabindex="-1" autocomplete="off" aria-hidden="true">
<button class="btn-salmon">送る</button>
<small class="fine">送った内容は返事をするためだけに使います。送ったことの控えがメールで届きます。</small>
</form>
</article></main>"""
    return shell("旅の無料相談", main, desc="旅・留学・ワーホリ・ノマド生活・言葉の勉強の相談を、無料で送れるフォーム。", url="/blog/chat/")


def chat_thanks():
    main = """<main class="wrap"><article class="narrow"><header class="article-head"><h1 class="art-h1">届きました</h1>
<p class="lead">ありがとうございます。読んだらメールで返事をします。数日かかることがあります。</p></header>
<p><a href="/blog/">記事に戻る</a></p></article></main>"""
    return shell("届きました", main, url="/blog/chat/thanks/").replace('<link rel="canonical"', '<meta name="robots" content="noindex"><link rel="canonical"', 1)


def feed(all_posts):
    items = []
    for p in all_posts[:30]:
        d = datetime.strptime(p["date"], "%Y-%m-%d").strftime("%a, %d %b %Y 09:00:00 +0900")
        desc = p.get("lead") or plain(p["body"])[:200]
        items.append(f"<item><title>{e(p['title'])}</title><link>{BASE}/blog/{p['slug']}/</link><guid>{BASE}/blog/{p['slug']}/</guid><pubDate>{d}</pubDate><description>{e(desc)}</description></item>")
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel><title>{TITLE}</title><link>{BASE}/blog/</link><description>{SUB}</description><language>ja</language>'
            + "".join(items) + "</channel></rss>\n")


def _sitemap(urls):
    path = os.path.join(PUBLIC, "sitemap.xml")
    src = open(path, encoding="utf-8").read()
    src = re.sub(r"[ \t]*<url><loc>https://tany\.im/blog/[^<]*</loc>.*?</url>\n?", "", src)
    add = "".join(f"  <url><loc>{BASE}{u}</loc><lastmod>{d}</lastmod></url>\n" for u, d in urls)
    src = src.replace("</urlset>", add + "</urlset>")
    open(path, "w", encoding="utf-8").write(src)


def _write(rel, text):
    path = os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def page_views(days=90):
    """Page views per post in the last 90 days, from the site's own counter (desk/data/site/events). Used for 人気順."""
    folder = os.path.join(ROOT, "data", "site", "events")
    out = {}
    if not os.path.isdir(folder):
        return out
    since = f"{date.fromordinal(date.today().toordinal() - days):%Y-%m-%d}"
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".jsonl") or name[:10] < since:
            continue
        for line in open(os.path.join(folder, name), encoding="utf-8"):
            if '"pv"' not in line:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            m = re.fullmatch(r"/blog/([a-z0-9-]+)/?", (r.get("p") or "").split("?")[0])
            if r.get("e") == "pv" and m:
                out[m.group(1)] = out.get(m.group(1), 0) + 1
    return out


def index(all_posts, tags_of):
    """Counts for the ways in: genres and tags (most posts first) and years (newest first)."""
    def tally(lists):
        c = {}
        for xs in lists:
            for x in xs:
                c[x] = c.get(x, 0) + 1
        return c
    g = tally(p["_genres"] for p in all_posts)
    t = tally(tags_of.values())
    y = tally([p["date"][:4]] for p in all_posts)
    order = {gid: i for i, (gid, *_rest) in enumerate(GENRES)}
    return {"genres": sorted(g.items(), key=lambda x: (-x[1], order[x[0]])),
            "tags": sorted(t.items(), key=lambda x: (-x[1], x[0])),
            "years": sorted(y.items(), reverse=True)}


BLOG_LIST = re.compile(r"(<!-- blog:list -->).*?(\s*<!-- /blog:list -->)", re.S)


def _company_list(all_posts):
    """The newest posts between <!-- blog:list --> markers on tany.im's top page and the founder page.
    A page without the markers is left as it is."""
    for rel, keep in (("index.html", 3), ("founder/index.html", 5)):
        path = os.path.join(PUBLIC, rel)
        try:
            src = open(path, encoding="utf-8").read()
        except OSError:
            continue
        if not BLOG_LIST.search(src):
            continue
        rows = "\n".join(
            f'        <li><a href="/blog/{p["slug"]}/"><time datetime="{p["date"]}">{p["date"].replace("-", ".")}</time>'
            f'<span><span class="tag">ブログ</span><span class="nt">{e(p["title"])}</span></span></a></li>' for p in all_posts[:keep])
        src = BLOG_LIST.sub(lambda m: m.group(1) + f'\n      <ul class="news">\n{rows}\n      </ul>' + m.group(2), src, count=1)
        with open(path, "w", encoding="utf-8") as f:
            f.write(src)


# ---------- photos and photo books (2026-12-19) ----------
# /blog/photos/: his photo record (desk/blog_gallery.py; not the posts' pictures since 2026-12-19). /blog/albums/: a book
# per month from that record, and photo books he puts together by hand.
# One folder per book: albums/<id>/ with the photos and album.json (title, date, place, kind, note, cover, draft,
# photos: [{file, date, place, cap}]). Without a photos list every picture in the folder is used, in the order taken.
ALBUMS = os.path.join(DATA, "albums")      # not in the public repo
ALBUM_KINDS = {"travel": "旅", "daily": "日常", "event": "イベント", "people": "人", "food": "ごはん", "nature": "自然"}
PER_PAGE = 5  # the most photos on one album page
PHOTO_EXT = (".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp")
WEEK_JA = "月火水木金土日"
MONTH_EN = ("JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER", "OCTOBER", "NOVEMBER", "DECEMBER")


def _country(place):
    return re.split(r"[・、,，（(　 /]", place or "")[0].strip()


def _size(path):
    """(width, height) of a JPEG or PNG, read from its header; (0, 0) when unknown."""
    with open(path, "rb") as f:
        d = f.read(512 * 1024)
    if d[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", d[16:24])
    i = 2
    while d[:2] == b"\xff\xd8" and i < len(d) - 9:
        if d[i] != 0xFF:
            break
        m, n = d[i + 1], struct.unpack(">H", d[i + 2:i + 4])[0]
        if m in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", d[i + 5:i + 9])
            return w, h
        i += 2 + n
    return 0, 0


def _screenshot(path):
    """A phone screenshot (very tall) or a cut-out strip (very wide) is not a photo: the gallery leaves it out."""
    w, h = _size(path)
    return bool(w and h) and (h / w > 1.85 or w / h > 2.6)


def _taken(path):
    """When a photo was taken (YYYY-MM-DD), from its own data; the file date when it has none."""
    r = subprocess.run(["sips", "-g", "creation", path], capture_output=True, text=True)
    m = re.search(r"creation:\s*(\d{4})[:\-](\d\d)[:\-](\d\d)(?:\s+(\d\d:\d\d:\d\d))?", r.stdout or "")
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}", m.group(4) or ""
    t = datetime.fromtimestamp(os.path.getmtime(path))
    return f"{t:%Y-%m-%d}", f"{t:%H:%M:%S}"


def _web(src, out, size):
    """A photo -> an upright JPEG at most `size` px, with no location or other data. Done once; redone when the photo changes."""
    if os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(src):
        return True
    from blog_admin import _TURN, _orientation  # the same turning as the admin page's photos
    with open(src, "rb") as f:
        turn = _TURN.get(_orientation(f.read(256 * 1024)), [])
    os.makedirs(os.path.dirname(out), exist_ok=True)
    tmp = out + ".tmp.jpg"  # next to the result: sips cannot always write to the system's temp folder
    r = subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "82", "-Z", str(size), *turn, src, "--out", tmp], capture_output=True, text=True)
    if r.returncode or not os.path.exists(tmp):
        print(f"  skipped {src}: could not read it")
        return False
    data = strip_meta(open(tmp, "rb").read())
    os.remove(tmp)
    if data[:2] != b"\xff\xd8":
        return False
    with open(out, "wb") as f:
        f.write(data)
    return True


def albums():
    """The photo books, newest first. Each photo gets a big (1600 px) and a small (640 px) copy in <book>/.web/."""
    out = []
    if not os.path.isdir(ALBUMS):
        return out
    for aid in sorted(os.listdir(ALBUMS)):
        d = os.path.join(ALBUMS, aid)
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", aid) or not os.path.isdir(d):
            continue
        meta = {}
        if os.path.exists(os.path.join(d, "album.json")):
            meta = json.load(open(os.path.join(d, "album.json"), encoding="utf-8"))
        if meta.get("hide") or (meta.get("draft") and not os.environ.get("BLOG_DRAFTS")):
            continue
        listed = meta.get("photos") or [{"file": n} for n in os.listdir(d) if n.lower().endswith(PHOTO_EXT) and not n.startswith(".")]
        photos = []
        for ph in listed:
            src = os.path.join(d, ph.get("file", ""))
            if not ph.get("file") or not os.path.isfile(src):
                continue
            day, clock = _taken(src)
            base = re.sub(r"[^A-Za-z0-9_-]", "-", os.path.splitext(ph["file"])[0])
            big, small = os.path.join(d, ".web", base + ".jpg"), os.path.join(d, ".web", base + "-s.jpg")
            if not (_web(src, big, 1600) and _web(src, small, 640)):
                continue
            photos.append({"file": ph["file"], "web": base, "date": ph.get("date") or day, "clock": clock,
                           "place": ph.get("place") or meta.get("place", ""), "cap": ph.get("cap", "")})
        if not meta.get("photos"):
            photos.sort(key=lambda x: (x["date"], x["clock"], x["file"]))
        if not photos:
            continue
        days = sorted({x["date"] for x in photos})
        cover = next((x for x in photos if x["file"] == meta.get("cover")), photos[0])
        out.append({"id": aid, "dir": d, "title": meta.get("title") or aid, "note": meta.get("note", ""),
                    "place": meta.get("place", ""), "kind": meta.get("kind", ""), "photos": photos, "cover": cover,
                    "start": meta.get("date") or days[0], "end": days[-1], "year": (meta.get("date") or days[0])[:4]})
    out.sort(key=lambda a: a["start"], reverse=True)
    return out


def _js(v):
    return json.dumps(v, ensure_ascii=False).replace("</", "<\\/")


def _dot(d):
    return d.replace("-", ".")


def _day_ja(d):
    try:
        return f"{_dot(d)}（{WEEK_JA[date.fromisoformat(d).weekday()]}）"
    except ValueError:
        return _dot(d)


def _span(a):
    return _dot(a["start"]) if a["start"] == a["end"] else f"{_dot(a['start'])} – {_dot(a['end'])[5 if a['start'][:4] == a['end'][:4] else 0:]}"


def _count(vals):
    c = {}
    for v in vals:
        if v:
            c[v] = c.get(v, 0) + 1
    return sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))


def _book_pages(a):
    """Pages like an old photo album: one day per page run, 1 to 5 photos a page (a day of 6 or more is shared out
    evenly, about 4 a page: 6 → 3+3, 9 → 3+3+3, 11 → 4+4+3), so every page can have a laid-out design."""
    days, pages = [], []
    for x in a["photos"]:
        if days and days[-1][0]["date"] == x["date"]:
            days[-1].append(x)
        else:
            days.append([x])
    for d in days:
        k = 1 if len(d) <= PER_PAGE else -(-len(d) // 4)
        base, extra, i = len(d) // k, len(d) % k, 0
        for j in range(k):
            n = base + (1 if j < extra else 0)
            pages.append(d[i:i + n])
            i += n
    return pages


def album_page(a, i0):
    """One photo book: a cover, then pages to swipe like paper, then the last page."""
    pages = _book_pages(a)
    lb, n, html_pages = [], 0, []
    for k, pg in enumerate(pages, 1):
        places = _count(x["place"] for x in pg)
        where = places[0][0] if places else ""
        cells = ""
        for x in pg:
            import blog_gallery as G
            month = a["kind"] == "month"  # his photo record: no words but his own memo (2026-12-20)
            lb.append({"src": f"/blog/albums/{a['id']}/{x['web']}.jpg", "title": "" if month else x.get("title", ""),
                       "cap": x.get("memo", "") if month else x["cap"], "href": "", "from": a["title"],
                       "kind": "album", "when": G.day_ja(x["date"], x.get("clock", "")[:5]), "place": x["place"],
                       "flag": G.flag(_country(x["place"])), "stamp": G.stamp(x["date"])})
            words = "" if month else (x.get("title") or x["cap"])
            cap = f'<figcaption>{e(words)}</figcaption>' if words else ""
            cells += (f'<figure><a href="{x["web"]}.jpg" data-lb="{n}"><img src="{x["web"]}-s.jpg" alt="{e(x.get("title") or a["title"])}" loading="eager" decoding="async">'
                      f'<span class="stamp" aria-hidden="true">{e(G.stamp(x["date"]))}</span></a>{cap}</figure>')
            n += 1
        if a["kind"] == "month":  # only the month and the place on a page (2026-12-20)
            head = f'<b>{int(a["id"][5:])}月</b><span>{e(G.flag(_country(where)))} {e(where)}</span>'
        else:
            head = f'<b>{e(_day_ja(pg[0]["date"]))}</b><span>{e(where)}</span>'
        html_pages.append(f'<section class="bk-page" data-p="{k}" aria-label="{k}ページ"><header class="bk-date">{head}</header>'
                          f'<div class="bk-photos n{len(pg)} v{k % 2}">{cells}</div><footer class="bk-no">{k}</footer></section>')
    kind = ALBUM_KINDS.get(a["kind"], "")
    if a["kind"] == "month":
        y, m = a["id"].split("-")
        cover = (f'<section class="bk-page bk-cover bk-month" aria-label="表紙"><img src="{a["cover"]["web"]}.jpg" alt="" decoding="async">'
                 f'<div class="bk-title"><p class="bk-mn">{int(m)}<small>月</small></p><p class="bk-yr">{y} · {e(MONTH_EN[int(m) - 1])}</p>'
                 f'<p>{e(a.get("flags", ""))} {e(a["place"])}</p><p>{len({x["date"] for x in a["photos"]})}日分 · {len(a["photos"])}枚</p></div></section>')
    else:
        cover = (f'<section class="bk-page bk-cover" aria-label="表紙"><img src="{a["cover"]["web"]}.jpg" alt="" decoding="async">'
                 f'<div class="bk-title"><p>{e(kind)}{" · " if kind else ""}{e(_span(a))}</p><h1>{e(a["title"])}</h1>'
                 f'<p>{e(a["place"])}{" · " if a["place"] else ""}{len(a["photos"])}枚</p></div></section>')
    note = f'<p class="bk-note">{e(a["note"])}</p>' if a["note"] else ""
    end = (f'<section class="bk-page bk-end" aria-label="おわり"><div><p class="bk-fin">おわり</p>{note}'
           f'<p><a class="btn-ink" href="/blog/albums/">ほかの本</a></p><p><a href="/blog/photos/">フォトギャラリーへ</a></p></div></section>')
    main = f"""<main class="wrap book-wrap">
<div class="book" id="book" tabindex="0" aria-roledescription="フォトブック" aria-label="{e(a['title'])}">
<div class="bk-pages" id="bk-pages">{cover}{"".join(html_pages)}{end}</div></div>
<nav class="bk-nav" aria-label="ページ"><button type="button" data-bk="-1" aria-label="前のページ">‹</button><span id="bk-at">表紙</span><button type="button" data-bk="1" aria-label="次のページ">›</button><button type="button" class="bk-fs" aria-label="全画面で読む">全画面</button></nav>
<button type="button" class="bk-close" aria-label="閉じる">×</button>
<p class="bk-hint">スワイプか、ページの右と左を押してめくる。写真を押すと大きくなるよ。</p>
<script id="ph-data" type="application/json">{_js(lb)}</script>
</main>"""
    return shell(a["title"], main, desc=f"{a['title']}（{_span(a)}{'、' + a['place'] if a['place'] else ''}）。三橋龍起のフォトブック、{len(a['photos'])}枚。",
                 url=f"/blog/albums/{a['id']}/", image=f"{BASE}/blog/albums/{a['id']}/{a['cover']['web']}.jpg", body_class="bookbody",
                 scripts=("deco.js", "ui.js", "photos.js"))


def albums_page(books):
    """The shelf: one row per year, newest first. Month books from the photo record, and the hand-made albums."""
    import blog_gallery as G
    rows = {}
    for a in books:
        rows.setdefault(a["year"], []).append(a)
    shelves = ""
    for y in sorted(rows, reverse=True):
        cards = ""
        for a in rows[y]:
            if a["kind"] == "month":
                m = int(a["id"][5:])
                label = f'<span class="sb-mn">{m}<small>月</small></span>'
                sub = f'{e(a.get("flags", ""))} {e(a["place"])}'
            else:
                label = f'<b>{e(a["title"])}</b>'
                sub = f'{e(ALBUM_KINDS.get(a["kind"], ""))} · {e(_span(a))}'
            cards += (f'<li><a class="shelf-book" href="/blog/albums/{a["id"]}/#full"><span class="sb-cover">'
                      f'<img src="/blog/albums/{a["id"]}/{a["cover"]["web"]}-s.jpg" alt="" loading="lazy" decoding="async">{label}</span>'
                      f'<span class="sb-body"><small>{sub}</small><small>{len(a["photos"])}枚</small></span></a></li>')
        shelves += f'<section class="shelf-row"><h2 class="shelf-y">{y}</h2><ul class="shelf">{cards}</ul></section>'
    main = f"""<main class="wrap rec"><header class="rec-head"><p class="rec-kick">PHOTO BOOKS</p><h1 class="art-h1">本で見る</h1>
<p class="lead">ひと月がまるごと1冊。ページをめくると、1日ずつ、いつ・どこにいたかが出てくる。</p>
<nav class="rec-tabs" aria-label="見かた"><a href="/blog/photos/">ならべて見る</a><a aria-current="page" href="/blog/albums/">本で見る</a></nav></header>
{shelves or "<p class='shelf-empty'>最初の1冊を準備中。</p>"}
</main>"""
    return shell("本で見る", main, desc="三橋龍起の旅の写真を、ひと月ずつ1冊の本にした棚。", url="/blog/albums/", scripts=("deco.js", "ui.js", "photos.js"))


def build_photos(all_posts):
    """Writes /blog/photos/ (his photo record: the photos he puts in data/blog/gallery/, not the posts' pictures,
    2026-12-19) and /blog/albums/ (a book per month, plus the hand-made albums). Returns their URLs."""
    import blog_gallery as G
    photos, months = G.build(OUT)
    hand = albums()
    for a in hand:
        dst = os.path.join(OUT, "albums", a["id"])
        os.makedirs(dst, exist_ok=True)
        for x in a["photos"]:
            for suf in ("", "-s"):
                shutil.copy2(os.path.join(a["dir"], ".web", x["web"] + suf + ".jpg"), os.path.join(dst, x["web"] + suf + ".jpg"))
    books = sorted(months + hand, key=lambda a: a["start"], reverse=True)
    for a in books:
        _write(f"albums/{a['id']}/index.html", album_page(a, 0))
    _write("photos/index.html", G.photos_page(photos, months))
    _write("photos/months/index.html", G.months_page(photos, months))
    by_month = {}
    for p in photos:
        by_month.setdefault(p["date"][:7], []).append(p)
    keep = set(by_month)
    pdir = os.path.join(OUT, "photos")
    for d in os.listdir(pdir) if os.path.isdir(pdir) else []:  # a month with no photo left must not stay up
        if re.fullmatch(r"\d{4}-\d{2}", d) and d not in keep:
            shutil.rmtree(os.path.join(pdir, d))
    for ym, ps in by_month.items():
        _write(f"photos/{ym}/index.html", G.month_page(ym, ps, next(b for b in months if b["id"] == ym), sorted(by_month)))
    _write("albums/index.html", albums_page(books))
    today = f"{date.today():%Y-%m-%d}"
    return ([("/blog/photos/", today), ("/blog/photos/months/", today), ("/blog/albums/", today)] + [(f"/blog/albums/{a['id']}/", a["end"]) for a in books] +
            [(f"/blog/photos/{ym}/", ps[-1]["date"]) for ym, ps in by_month.items()], len(photos), len(books))


def build():
    if not os.path.isdir(PUBLIC):
        raise SystemExit(f"No site folder at {PUBLIC}")
    if os.environ.get("BLOG_DRAFTS") and not os.environ.get("DESK_TANY_SITE"):
        raise SystemExit("BLOG_DRAFTS=1 builds a preview: set DESK_TANY_SITE to a preview folder, not the real site")
    all_posts = posts()
    global LIVE
    LIVE = {p["slug"] for p in all_posts}
    for p in all_posts:
        if not p.get("title") or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.get("date", "")):
            raise SystemExit(f"{p['slug']}: needs title and date")
        img = p.get("image") or next(iter(re.findall(r"!\[[^\]]*\]\(([^)]+)\)", p["body"])), "")
        p["_img"] = img if img and os.path.exists(os.path.join(POSTS, p["slug"], img)) else ""
    views = page_views()
    for p in all_posts:
        p["_views"] = views.get(p["slug"], 0)
    tags_of = {p["slug"]: auto_tags(p) for p in all_posts}
    for p in all_posts:
        p["_genres"] = auto_genres(p)
    idx = index(all_posts, tags_of)
    counts = idx["tags"]
    # start clean so removed posts and tags go away; keep nothing else in /blog/
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(os.path.join(OUT, "assets"))
    for name in os.listdir(ASSETS):
        if name.startswith(".") or not os.path.isfile(os.path.join(ASSETS, name)):
            continue
        shutil.copy2(os.path.join(ASSETS, name), os.path.join(OUT, "assets", name))
    trans = translations(all_posts)
    _HOMES.clear()
    _HOMES.update({l: f"/blog/{l}/" for l in trans})
    _HOMES["ja"] = "/blog/"
    set_lang("ja")
    _write("index.html", home(all_posts, idx))

    def have_for(slug):
        h = {"ja": f"/blog/{slug}/"}
        h.update({l: f"/blog/{l}/{slug}/" for l, ps in trans.items() if slug in ps})
        return h
    for p in all_posts:
        _write(f"{p['slug']}/index.html", post_page(p, all_posts, tags_of, have_for(p["slug"])))
        pics = os.path.join(POSTS, p["slug"], "img")
        if os.path.isdir(pics):
            shutil.copytree(pics, os.path.join(OUT, p["slug"], "img"))
    today_s = f"{date.today():%Y-%m-%d}"
    for t, _ in counts:
        _write(f"tags/{t}/index.html", tag_page(t, [p for p in all_posts if t in tags_of[p["slug"]]], idx))
    for g, _ in idx["genres"]:
        _write(f"genre/{g}/index.html", genre_page(g, [p for p in all_posts if g in p["_genres"]], idx))
    for y, _ in idx["years"]:
        _write(f"year/{y}/index.html", year_page(y, [p for p in all_posts if p["date"][:4] == y], idx))
    _write("about/index.html", about_page())
    _write("posts/index.html", posts_page(all_posts, idx))
    _write("letter/index.html", letter_page())
    if os.path.isdir(WORKS_IMG):
        for name in os.listdir(WORKS_IMG):
            # only JPEG and PNG, whose location data strip_meta can remove; anything else is not published
            if not name.startswith(".") and name.lower().endswith((".jpg", ".jpeg", ".png")):
                with open(os.path.join(WORKS_IMG, name), "rb") as f:
                    raw = f.read()
                if not (raw[:2] == b"\xff\xd8" or raw[:8] == b"\x89PNG\r\n\x1a\n"):
                    print(f"  skipped works/{name}: not a real JPEG or PNG")
                    continue
                data = strip_meta(raw)
                os.makedirs(os.path.join(OUT, "works"), exist_ok=True)
                with open(os.path.join(OUT, "works", name), "wb") as f:
                    f.write(data)
    _write("works/index.html", works_page())
    _write("free/index.html", free_page({p["slug"] for p in all_posts}))
    _write("chat/index.html", chat_page())
    _write("chat/thanks/index.html", chat_thanks())
    photo_urls, n_photos, n_books = build_photos(all_posts)
    lang_urls = []
    for lang, ps in trans.items():
        set_lang(lang)
        lp = [ps[p["slug"]] for p in all_posts if p["slug"] in ps]  # same order as Japanese (newest first)
        _write(f"{lang}/index.html", lang_home(lp, dict(_HOMES)))
        lang_urls.append((f"/blog/{lang}/", today_s))
        for t in lp:
            _write(f"{lang}/{t['slug']}/index.html", post_page(t, lp, tags_of, have_for(t["slug"])))
            lang_urls.append((f"/blog/{lang}/{t['slug']}/", t.get("updated") or t["date"]))
    set_lang("ja")
    _write("feed.xml", feed(all_posts))
    today = f"{date.today():%Y-%m-%d}"
    urls = [("/blog/", today), ("/blog/posts/", today), ("/blog/about/", today), ("/blog/chat/", today), ("/blog/letter/", today), ("/blog/works/", today), ("/blog/free/", today)]
    urls += [(f"/blog/{p['slug']}/", p.get("updated") or p["date"]) for p in all_posts]
    urls += [(f"/blog/tags/{tag_slug(t)}/", today) for t, _ in counts]
    urls += [(f"/blog/genre/{g}/", today) for g, _ in idx["genres"]]
    urls += [(f"/blog/year/{y}/", today) for y, _ in idx["years"]]
    _sitemap(urls + photo_urls + lang_urls)
    _company_list(all_posts)
    try:  # tany.im's own pages in the other languages show the new posts too
        import tany_i18n
        tany_i18n.build(quiet=True)
    except Exception as ex:
        print(f"tany.im languages skipped: {ex}")
    print(f"built {len(all_posts)} posts, {n_photos} photos, {n_books} photo books, {len(idx['genres'])} genres ({', '.join(f'{GENRE_NAME[g]} {n}' for g, n in idx['genres'])}), {len(counts)} tags, languages: {', '.join(f'{l}({len(ps)})' for l, ps in trans.items()) or 'ja only'} -> {OUT}")
    for p in all_posts:
        print(f"  {p['slug']}: [{', '.join(GENRE_NAME[g] for g in p['_genres'])}] {', '.join(tags_of[p['slug']])}")


TEMPLATE = """---
title: {title}
slug: {slug}
date: {today}
updated: {today}
place:
when:
cost:
days:
tags:
lead:
image:
note:
draft: yes
---
最初の段落。ここに書いた文がそのまま記事になります。
改行1つは、そのまま改行になります。

空の行で、段落が分かれます。

## 大きい見出し（目次に出ます）

### 小さい見出し

- 箇条書きは「- 」で始めます
- **太字** と [リンクの文字](https://example.com)

1. 番号つきの箇条書き
1. 2つめ

> 引用は「> 」で始めます

![写真の説明（場所、年月）](img/1.jpg)

数字や制度には出典の番号を付けます[^1]。

#ハッシュタグ を書くと、記事のタグになります

[^1]: 資料の題（発行元、年月） | https://example.com | {today_dot} に確認
"""


def new_post(slug, title=""):
    """A new post file with every field and a short example of each way of writing. It stays a draft until draft: is removed."""
    if not re.fullmatch(r"[a-z0-9-]{3,60}", slug):
        raise SystemExit("slug: 半角の小文字・数字・ハイフンで3〜60字（例：vietnam-budget）")
    path = os.path.join(POSTS, slug + ".md")
    if os.path.exists(path):
        raise SystemExit(f"{slug}.md はもうあります")
    os.makedirs(os.path.join(POSTS, slug, "img"), exist_ok=True)
    t = date.today()
    open(path, "w", encoding="utf-8").write(TEMPLATE.format(title=title or "題をここに", slug=slug, today=f"{t:%Y-%m-%d}", today_dot=f"{t:%Y.%m.%d}"))
    print(path)
    print(f"写真は {os.path.join(POSTS, slug, 'img')} に入れて ![説明](img/ファイル名) と書きます。")
    print("書けたら draft: yes の行を消して、python3 desk/blog.py build で http://localhost:4765/blog/ に出ます。")


def new_album(aid, src="", title=""):
    """A new photo book: albums/<aid>/ with the photos copied from `src` (a folder, optional) and an album.json to
    fill in. It stays a draft (only the preview site shows it) until "draft" is removed."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", aid):
        raise SystemExit("アルバムの名前は英小文字・数字・- だけ（例: 2026-12-hcmc）")
    d = os.path.join(ALBUMS, aid)
    os.makedirs(d, exist_ok=True)
    n = 0
    if src:
        for name in sorted(os.listdir(src)):
            if name.lower().endswith(PHOTO_EXT) and not name.startswith("."):
                shutil.copy2(os.path.join(src, name), os.path.join(d, name))
                n += 1
    path = os.path.join(d, "album.json")
    if not os.path.exists(path):
        json.dump({"title": title or aid, "place": "", "kind": "travel", "note": "", "cover": "", "draft": True}, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{d}: 写真 {n} 枚。album.json に題・場所・種類（{', '.join(ALBUM_KINDS)}）を書いて、出すときは draft を消します。")


def status():
    for p in posts():
        print(p.get("date"), p["slug"], read_min(p["body"]), "min", "|", ", ".join(auto_tags(p)))


def deploy():
    # The Desk server (launchd) has a short PATH without /usr/local/bin: find npx and node the same way blog_admin does
    npx = shutil.which("npx") or ("/usr/local/bin/npx" if os.path.exists("/usr/local/bin/npx") else "/opt/homebrew/bin/npx")
    env = {**os.environ, "PATH": os.pathsep.join([os.path.dirname(npx), "/usr/local/bin", "/opt/homebrew/bin", os.environ.get("PATH", "/usr/bin:/bin")])}
    subprocess.run([npx, "--yes", "wrangler", "deploy"], cwd=SITE, env=env, check=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a or a[0] not in ("import-note", "new", "album", "build", "status", "deploy"):
        print(__doc__)
        sys.exit(1)
    if a[0] == "import-note":
        import_note(a[1], a[2], force="--force" in a)
    elif a[0] == "new":
        new_post(a[1], " ".join(a[2:]))
    elif a[0] == "album":
        new_album(a[1], a[2] if len(a) > 2 else "", " ".join(a[3:]))
    else:
        {"build": build, "status": status, "deploy": deploy}[a[0]]()
