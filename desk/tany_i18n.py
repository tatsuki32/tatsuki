"""tany.im in other languages (2026-12-11).

The Japanese pages (public/index.html, public/founder/index.html) stay the source. Each language has a word list
desk/data/tany/i18n/<lang>.json ({"日本語の文": "訳"}); this builds /<lang>/ and /<lang>/founder/ from them:
the Japanese text, attributes and script strings are swapped, links are made absolute and point at the same
language, and the blog list shows that language's posts. A string with no translation stays Japanese and is reported.

  python3 desk/tany_i18n.py strings          every Japanese string of the pages, as JSON (for translating)
  python3 desk/tany_i18n.py missing [lang]   strings a word list does not have yet
  python3 desk/tany_i18n.py build            write the pages, the language links and the sitemap lines

blog.py build calls build() at the end, so a new blog post shows up on every language's page too.
"""
import json
import os
import posixpath
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
SITE = os.environ.get("DESK_TANY_SITE") or os.path.join(ROOT, "data", "tany", "site")
PUBLIC = os.path.join(SITE, "public")
WORDS = os.environ.get("TANY_I18N_DIR") or os.path.join(ROOT, "data", "tany", "i18n")
BASE = "https://tany.im"

# code, the name in its own language, text direction
LANGS = [("ja", "日本語", "ltr"), ("en", "English", "ltr"), ("ru", "Русский", "ltr"), ("vi", "Tiếng Việt", "ltr"),
         ("ar", "العربية", "rtl"), ("fr", "Français", "ltr"), ("eo", "Esperanto", "ltr")]
PAGES = [("index.html", "/"), ("founder/index.html", "/founder/")]
BLOG_KEEP = {"index.html": 3, "founder/index.html": 5}

JA = re.compile(r"[぀-ヿ㐀-鿿！-～　-〿]")
TOKEN = re.compile(r"(<!--.*?-->|<script\b.*?</script>|<style\b.*?</style>|<[^>]+>)", re.S | re.I)
ATTR = re.compile(r'(\s(alt|aria-label|title|content|placeholder)=")([^"]*)(")', re.I)
LINK = re.compile(r'(\s(?:href|src)=")([^"]*)(")', re.I)
JS_STR = re.compile(r"'([^'\\\n]*)'")
BLOG_LIST = re.compile(r"(<!-- blog:list -->).*?(\s*<!-- /blog:list -->)", re.S)
LANGS_MARK = re.compile(r"\s*<!-- langs -->.*?<!-- /langs -->", re.S)
HREFLANG_MARK = re.compile(r"\s*<!-- hreflang -->.*?<!-- /hreflang -->", re.S)


def has_ja(s):
    return bool(JA.search(s or ""))


def _read(rel):
    with open(os.path.join(PUBLIC, rel), encoding="utf-8") as f:
        return f.read()


def _source(rel):
    """The Japanese page without the parts this file writes itself."""
    src = _read(rel)
    src = LANGS_MARK.sub("", src)
    src = HREFLANG_MARK.sub("", src)
    return src


def _pieces(src):
    """Yield (kind, text): kind is 'tag', 'script', 'skip' or 'text'."""
    pos = 0
    for m in TOKEN.finditer(src):
        if m.start() > pos:
            yield "text", src[pos:m.start()]
        t = m.group(0)
        low = t[:8].lower()
        if t.startswith("<!--") or low.startswith("<style"):
            yield "skip", t
        elif low.startswith("<script"):
            yield ("skip" if "ld+json" in t[:80] else "script"), t
        else:
            yield "tag", t
        pos = m.end()
    if pos < len(src):
        yield "text", src[pos:]


def strings(rel):
    """Every Japanese string of a page in order (outside the blog list, which is rebuilt per language)."""
    src = BLOG_LIST.sub(r"\1\2", _source(rel))
    out = []

    def add(s):
        s = s.strip()
        if has_ja(s) and s not in out:
            out.append(s)

    for kind, t in _pieces(src):
        if kind == "text":
            add(t)
        elif kind == "tag":
            for m in ATTR.finditer(t):
                add(m.group(3))
        elif kind == "script":
            for m in JS_STR.finditer(t):
                add(m.group(1))
    return out


def all_strings():
    seen, out = set(), []
    for rel, _ in PAGES:
        for s in strings(rel):
            if s not in seen:
                seen.add(s)
                out.append(s)
    out.append("ブログ")  # the tag on each blog row
    return out


def words(lang):
    try:
        with open(os.path.join(WORDS, f"{lang}.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _swap(text, w, miss):
    core = text.strip()
    if not has_ja(core):
        return text
    if core not in w:
        miss.add(core)
        return text
    lead = text[:len(text) - len(text.lstrip())]
    tail = text[len(text.rstrip()):]
    return lead + w[core] + tail


def _attr_esc(s):
    return s.replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")


def _url_for(lang, path):
    """Where a link on the Japanese page should go on the <lang> page."""
    if path.startswith("https://tatsuki.tany.im/"):
        return "https://tatsuki.tany.im/"
    if not path.startswith("/"):
        return path
    frag = ""
    if "#" in path:
        path, frag = path.split("#", 1)
        frag = "#" + frag
    if path in ("", "/"):
        return f"/{lang}/{frag}"
    if path == "/founder/":
        return f"/{lang}/founder/{frag}"
    if path == "/blog/":
        return _blog_home(lang) + frag
    return path + frag


def _absolute(page_url, href):
    if not href or href.startswith(("#", "/", "http:", "https:", "mailto:", "tel:", "data:", "javascript:")):
        return href
    frag = ""
    if "#" in href:
        href, frag = href.split("#", 1)
        frag = "#" + frag
    p = posixpath.normpath(posixpath.join(page_url, href)) if href else page_url
    if href.endswith("/") and not p.endswith("/"):
        p += "/"
    if p == ".":
        p = "/"
    return p + frag


_BLOG = {}


def _blog():
    """lang -> newest posts [(url, date, title)], from blog.py (empty when it cannot be read)."""
    if _BLOG:
        return _BLOG
    try:
        sys.path.insert(0, ROOT)
        import blog
        ps = blog.posts()
        _BLOG["ja"] = [(f"/blog/{p['slug']}/", p["date"], p["title"]) for p in ps]
        for lang, got in blog.translations(ps).items():
            rows = sorted(got.values(), key=lambda p: (p.get("date") or "", p["slug"]), reverse=True)
            _BLOG[lang] = [(f"/blog/{lang}/{p['slug']}/", p.get("date") or "", p["title"]) for p in rows]
    except Exception as ex:  # the pages still build without the blog list
        print(f"blog list skipped: {ex}", file=sys.stderr)
        _BLOG.setdefault("ja", [])
    return _BLOG


def _blog_lang(lang):
    b = _blog()
    return lang if b.get(lang) else ("en" if b.get("en") and lang != "ja" else "ja")


def _blog_home(lang):
    bl = _blog_lang(lang)
    return "/blog/" if bl == "ja" else f"/blog/{bl}/"


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _blog_rows(lang, keep, tag):
    rows = _blog().get(_blog_lang(lang), [])[:keep]
    li = "\n".join(f'        <li><a href="{u}"><time datetime="{d}">{d.replace("-", ".")}</time>'
                   f'<span><span class="tag">{_esc(tag)}</span><span class="nt">{_esc(t)}</span></span></a></li>' for u, d, t in rows)
    return f'\n      <ul class="news">\n{li}\n      </ul>'


def _switcher(cur, page_url, have):
    links = []
    for code, name, _ in LANGS:
        if code not in have:
            continue
        href = page_url if code == "ja" else f"/{code}{page_url}"
        mark = ' aria-current="true"' if code == cur else f' hreflang="{code}"'
        links.append(f'<a href="{href}" lang="{code}"{mark}>{name}</a>')
    return ('\n  <!-- langs --><div class="inner langs-row"><nav class="langs" aria-label="Language">' + "".join(links)
            + "</nav></div><!-- /langs -->")


def _hreflang(page_url, have):
    tags = [f'<link rel="alternate" hreflang="{c}" href="{BASE}{page_url if c == "ja" else f"/{c}{page_url}"}">'
            for c, _, _ in LANGS if c in have]
    tags.append(f'<link rel="alternate" hreflang="x-default" href="{BASE}{page_url}">')
    return "\n<!-- hreflang -->" + "".join(tags) + "<!-- /hreflang -->"


def _decorate(src, cur, page_url, have):
    """Add the language links under the header and the hreflang tags in <head>."""
    src = LANGS_MARK.sub("", src)
    src = HREFLANG_MARK.sub("", src)
    src = src.replace("</head>", _hreflang(page_url, have) + "\n</head>", 1)
    i = src.find("</header>")
    if i >= 0:
        src = src[:i] + _switcher(cur, page_url, have).lstrip("\n") + "\n" + src[i:]
    return src


def render(rel, page_url, lang, w):
    """The <lang> version of one Japanese page. Returns (html, missing strings)."""
    miss = set()
    src = BLOG_LIST.sub(r"\1\2", _source(rel))  # the list is rebuilt below in this language
    out = []
    for kind, t in _pieces(src):
        if kind == "text":
            out.append(_swap(t, w, miss))
        elif kind == "tag":
            t = ATTR.sub(lambda m: m.group(1) + (_attr_esc(w[m.group(3).strip()]) if has_ja(m.group(3)) and m.group(3).strip() in w
                                                   else (miss.add(m.group(3).strip()) if has_ja(m.group(3)) else None) or m.group(3)) + m.group(4), t)
            t = LINK.sub(lambda m: m.group(1) + _url_for(lang, _absolute(page_url, m.group(2))) + m.group(3), t)
            if t.lower().startswith("<html"):
                d = dict((c, di) for c, _, di in LANGS).get(lang, "ltr")
                t = re.sub(r'\slang="[^"]*"', f' lang="{lang}"', t)
                t = re.sub(r'\sdir="[^"]*"', "", t)
                if d == "rtl":
                    t = t[:-1] + ' dir="rtl">'
            elif 'rel="canonical"' in t:
                t = re.sub(r'href="[^"]*"', f'href="{BASE}/{lang}{page_url}"', t)
            out.append(t)
        elif kind == "script":
            out.append(JS_STR.sub(lambda m: "'" + (w.get(m.group(1).strip(), m.group(1)).replace("'", "’")) + "'"
                                  if has_ja(m.group(1)) else m.group(0), t))
            for m in JS_STR.finditer(t):
                if has_ja(m.group(1)) and m.group(1).strip() not in w:
                    miss.add(m.group(1).strip())
        else:
            out.append(t)
    html = "".join(out)
    # The founder's heading becomes the name in Latin letters, so the line under it shows the Japanese name instead.
    html = html.replace('margin-top:8px">Tatsuki Mitsuhashi</span>', 'margin-top:8px" lang="ja">三橋 龍起</span>')
    tag = w.get("ブログ", "Blog")
    if BLOG_LIST.search(html):
        html = BLOG_LIST.sub(lambda m: m.group(1) + _blog_rows(lang, BLOG_KEEP.get(rel, 3), tag) + m.group(2), html, count=1)
    return html, miss


def languages():
    """Languages that have a word list."""
    return ["ja"] + [c for c, _, _ in LANGS[1:] if words(c)]


def _sitemap(have):
    path = os.path.join(PUBLIC, "sitemap.xml")
    try:
        src = open(path, encoding="utf-8").read()
    except OSError:
        return
    codes = "|".join(c for c, _, _ in LANGS[1:])
    src = re.sub(rf"[ \t]*<url><loc>{re.escape(BASE)}/(?:{codes})/(?:founder/)?</loc>.*?</url>\n?", "", src)
    from datetime import date
    today = f"{date.today():%Y-%m-%d}"
    add = "".join(f"  <url><loc>{BASE}/{c}{u}</loc><lastmod>{today}</lastmod></url>\n" for c in have if c != "ja" for _, u in PAGES)
    open(path, "w", encoding="utf-8").write(src.replace("</urlset>", add + "</urlset>"))


def build(quiet=False):
    have = languages()
    report = {}
    for rel, page_url in PAGES:
        if not os.path.exists(os.path.join(PUBLIC, rel)):
            continue
        for lang in have[1:]:
            html, miss = render(rel, page_url, lang, words(lang))
            html = _decorate(html, lang, page_url, have)
            dest = os.path.join(PUBLIC, lang, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "w", encoding="utf-8") as f:
                f.write(html)
            if miss:
                report.setdefault(lang, set()).update(miss)
        ja = _read(rel)
        new = _decorate(ja, "ja", page_url, have)
        if new != ja:
            with open(os.path.join(PUBLIC, rel), "w", encoding="utf-8") as f:
                f.write(new)
    _sitemap(have)
    if not quiet:
        print(f"tany.im languages: {', '.join(have)}")
    for lang, miss in report.items():
        print(f"  {lang}: {len(miss)} strings not translated yet (python3 desk/tany_i18n.py missing {lang})", file=sys.stderr)
    return report


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "build"
    if cmd == "strings":
        print(json.dumps(all_strings(), ensure_ascii=False, indent=1))
    elif cmd == "missing":
        langs = argv[2:] or languages()[1:]
        for lang in langs:
            w = words(lang)
            miss = [s for s in all_strings() if s not in w]
            print(json.dumps({lang: miss}, ensure_ascii=False, indent=1))
    elif cmd == "build":
        build()
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv)
