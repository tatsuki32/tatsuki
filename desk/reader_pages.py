"""The Reader's "Pages" view of a PDF book: the pages as they are printed, with notes written on top.

The original PDF stays where the Reader keeps it (data/reader/books/<id>.pdf) and is never changed. A small Swift helper
(app/pdfpages.swift, built once on this Mac with PDFKit) turns a page into a PNG, tells where each word sits, and writes a
copy with the notes as PDF annotations. Pictures are kept in data/reader/pages/<book>/<page>@<scale>.png (not backed up,
like the books) and the ones not opened for 30 days are removed. Nothing here goes off this Mac.

The notes themselves are the collection "readmarks" (the page reads and writes them through /api/readmarks/<id>), with
   kind  text | sticky | bookmark | shape | highlight | underline | strike | lookup
   pdf   {page, rects:[[x,y,w,h]]} for marks on words, {page, box:[x,y,w,h]} for notes, stickies and bookmarks,
         {page, from:[x,y], to:[x,y]} for shapes — all from 0 to 1, measured from the top left of the page as it is seen.
"""
import json
import os
import re
import subprocess
import tempfile
import threading
import time

import reader

ROOT = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(ROOT, "app", "pdfpages.swift")
TOOL = os.path.expanduser("~/Library/Application Support/TatsukiDesk/pdfpages")
PAGES = os.path.join(reader.DIR, "pages")
SCALES = (1.0, 1.5, 2.0, 3.0, 4.0)  # pixels per point; the page asks for the smallest one sharp enough
KEEP_DAYS = 30
_lock = threading.Lock()
_info = {}  # book id -> (mtime of the pdf, info)


class Unavailable(Exception):
    pass


def tool():
    with _lock:
        if os.path.exists(TOOL) and os.path.getmtime(TOOL) >= os.path.getmtime(SOURCE):
            return TOOL
        os.makedirs(os.path.dirname(TOOL), exist_ok=True)
        try:
            subprocess.run(["swiftc", "-O", "-framework", "Cocoa", "-framework", "PDFKit", "-framework", "Vision", SOURCE, "-o", TOOL],
                           check=True, capture_output=True, timeout=300)
        except (OSError, subprocess.SubprocessError):
            raise Unavailable("The PDF helper could not be built. Run xcode-select --install, then try again")
        return TOOL


def _pdf(book_id):
    if not re.fullmatch(r"[a-z0-9]{1,40}", book_id or ""):
        return None
    p = os.path.join(reader.BOOKS, book_id + ".pdf")
    return p if os.path.exists(p) else None


def _run(args, timeout=120):
    r = subprocess.run([tool(), *args], capture_output=True, timeout=timeout)
    if r.returncode == 2:
        raise ValueError("This PDF is locked with a password")
    if r.returncode != 0:
        raise ValueError("Could not read this PDF")
    return r.stdout


def info(book_id):
    """GET /api/reader/books/<id>/pdfinfo → {pages: [[w, h], …]} in points."""
    p = _pdf(book_id)
    if not p:
        return 404, {"error": "This book has no PDF"}
    mt = os.path.getmtime(p)
    hit = _info.get(book_id)
    if hit and hit[0] == mt:
        return 200, hit[1]
    try:
        v = json.loads(_run(["info", p]))
    except Unavailable as e:
        return 503, {"error": str(e)}
    except (ValueError, subprocess.SubprocessError) as e:
        return 400, {"error": str(e) or "Could not read this PDF"}
    _info[book_id] = (mt, v)
    return 200, v


def _page_no(book_id, n):
    code, v = info(book_id)
    if code != 200:
        return code, v
    if not 0 <= n < len(v["pages"]):
        return 404, {"error": "No such page"}
    return 200, v


def pick_scale(want):
    try:
        want = float(want)
    except (TypeError, ValueError):
        want = 2.0
    for s in SCALES:
        if s >= want - 0.01:
            return s
    return SCALES[-1]


def render(book_id, n, scale):
    """The page as a PNG (bytes), made once per scale. Returns (code, bytes or error dict)."""
    code, v = _page_no(book_id, n)
    if code != 200:
        return code, v
    s = pick_scale(scale)
    folder = os.path.join(PAGES, book_id)
    out = os.path.join(folder, f"{n}@{s:g}.png")
    if not os.path.exists(out) or os.path.getmtime(out) < os.path.getmtime(_pdf(book_id)):
        os.makedirs(folder, mode=0o700, exist_ok=True)
        tmp = out + f".{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            _run(["render", _pdf(book_id), str(n), f"{s:g}", tmp], timeout=120)
            os.replace(tmp, out)
        except Unavailable as e:
            return 503, {"error": str(e)}
        except (ValueError, subprocess.SubprocessError, OSError):
            try:
                os.unlink(tmp)
            except OSError:
                pass
            return 500, {"error": "Could not draw this page"}
    try:
        os.utime(out)  # "opened lately": sweep() keeps it
        with open(out, "rb") as f:
            return 200, f.read()
    except OSError:
        return 500, {"error": "Could not draw this page"}


_ocr_lock = threading.Lock()
# the book's language first, then Japanese and English (textbooks explain in them). Vision has no Esperanto: its letters
# come through English and the Latin languages Vision reads.
VISION_LANGS = {"en": "en-US", "de": "de-DE", "fr": "fr-FR", "es": "es-ES", "it": "it-IT", "pt": "pt-BR", "ru": "ru-RU",
                "uk": "uk-UA", "zh": "zh-Hans", "ko": "ko-KR", "ja": "ja-JP", "vi": "vi-VT"}


def ocr_langs(lang):
    out = [VISION_LANGS.get(str(lang or "")), "ja-JP", "en-US"]
    return ",".join(dict.fromkeys(x for x in out if x))


LATIN = re.compile(r"[A-Za-zÀ-ɏ]")
# Esperanto letters Vision has no name for come back as look-alikes that Esperanto never uses
EO_FIX = str.maketrans({"ê": "ĉ", "Ê": "Ĉ", "ô": "ĉ", "Ô": "Ĉ", "й": "ŭ", "Й": "Ŭ", "ǔ": "ŭ", "Ǔ": "Ŭ", "ğ": "ĝ", "Ğ": "Ĝ",
                        "ǧ": "ĝ", "Ǧ": "Ĝ", "š": "ŝ", "Š": "Ŝ", "ȟ": "ĥ", "Ȟ": "Ĥ", "ǰ": "ĵ", "ǩ": "ĵ"})


def bad_layer(ws):
    """A text layer whose Latin words run together ("Masao,cuvitrinkaskafon?"): a third of them 14 letters or more."""
    latin = [w["t"] for w in ws if isinstance(w, dict) and len(LATIN.findall(w.get("t") or "")) >= 3]
    return len(latin) >= 12 and sum(len(t) >= 14 for t in latin) >= len(latin) / 3


def _bare(t):
    import unicodedata
    t = unicodedata.normalize("NFD", t.translate(EO_FIX))
    return "".join(c for c in t if unicodedata.category(c) != "Mn" and c.isalnum()).lower().replace("й", "u")


def _merge(base, latin):
    """Vision reads Japanese and English best with Japanese first, but then drops accents. A second pass with the
    book's language first keeps them: a Latin word of the first pass takes the second pass's spelling when the two
    are the same word without accents and sit in the same place."""
    out = []
    for w in base:
        t = w["t"]
        if LATIN.search(t):
            x, y, ww, hh = w["r"]
            for o in latin:
                ox, oy, ow, oh = o["r"]
                cx, cy = ox + ow / 2, oy + oh / 2
                if x - .005 <= cx <= x + ww + .005 and y - .005 <= cy <= y + hh + .005 and _bare(o["t"]) == _bare(t):
                    core = re.sub(r"^\W+|\W+$", "", o["t"])  # the letters of the second pass, the punctuation of the first
                    m = re.match(r"^(\W*).*?(\W*)$", t, re.S)
                    t = (m.group(1) + core + m.group(2)) if core else t
                    break
        out.append({**w, "t": t})
    return out


def ocr(book_id, n, lang):
    with _ocr_lock:  # Vision reads one page at a time on this Mac; nothing is sent anywhere
        out = json.loads(_run(["ocr", _pdf(book_id), str(n), ocr_langs(lang)], timeout=180))
        lang = str(lang or "")
        if lang not in ("ja", "zh", "ko") and LATIN.search(" ".join(w.get("t", "") for w in out.get("words") or [])):
            first = VISION_LANGS.get(lang, "en-US") if lang != "eo" else "en-US"
            second = json.loads(_run(["ocr", _pdf(book_id), str(n), ",".join(dict.fromkeys([first, "en-US"]))], timeout=180))
            fix = (lambda t: t.translate(EO_FIX)) if lang == "eo" else (lambda t: t)
            out["words"] = _merge(out.get("words") or [], [{**w, "t": fix(w["t"])} for w in second.get("words") or []])
        elif lang == "eo":
            out["words"] = [{**w, "t": w["t"].translate(EO_FIX)} for w in out.get("words") or []]
    return out


def known_terms(lang):
    """The person's own cards in this language: words they already know the spelling of."""
    lang = str(lang or "")
    if not lang:
        return []
    try:
        with open(os.path.join(os.environ.get("DESK_DATA_DIR") or os.path.join(ROOT, "data"), "cards.json"), encoding="utf-8") as f:
            cs = json.load(f)
    except (OSError, ValueError):
        return []
    cs = cs.values() if isinstance(cs, dict) else cs
    return [c.get(k) for c in cs if isinstance(c, dict) and not c.get("deleted") and (c.get("lang") or "en") == lang
            for k in ("term", "lemma")]


def spell_fixer(known):
    """"Ciam" -> "ĉiam", "car" -> "ĉar": a word Vision read without its accents takes the spelling of the person's card
    when only the accents (and dropped hat letters) differ."""
    spell = {}
    for t in known or ():
        if isinstance(t, str) and t.strip() and " " not in t.strip():
            spell.setdefault(_bare(t), t.strip())
            spell.setdefault("~" + _bare(t)[1:], t.strip())  # Vision often drops a first ĉ/ĝ entirely: "iam" for ĉiam
    def fix_word(m):
        w = m.group(0)
        k = spell.get(_bare(w))
        if not k and len(w) >= 3:
            k = spell.get("~" + _bare(w))
            if k and not re.match(r"[ĉĝĥĵŝŭĈĜĤĴŜŬ]", k):
                k = None
        if not k or k == w or k.lower() == w.lower():
            return w
        return k[0].upper() + k[1:] if w[:1].isupper() else k
    return lambda t: re.sub(r"[A-Za-zÀ-ɏ~]{2,}", fix_word, t)


def _fix_line(base, latin, fix):
    """One line of the Japanese-first pass with its Latin words spelled as the Latin-first pass read them."""
    alt = {}
    for w in latin.split():
        alt.setdefault(_bare(fix(w)), re.sub(r"^\W+|\W+$", "", fix(w)))
    out = []
    for w in base.split(" "):
        k = _bare(w)
        if LATIN.search(w) and k in alt and alt[k]:
            m = re.match(r"^(\W*).*?(\W*)$", w, re.S)
            w = m.group(1) + alt[k] + m.group(2)
        out.append(fix(w) if LATIN.search(w) else w)
    return " ".join(out)


def read_area(book_id, n, rect, lang, known=()):
    """POST /api/reader/books/<id>/area {page, rect, lang}: the text in a boxed area of a page, read by Vision on this
    Mac (nothing is sent). Japanese first for the Japanese, then the study language first for the accents."""
    code, v = _page_no(book_id, n)
    if code != 200:
        return code, v
    try:
        x, y, w, h = [max(0.0, min(1.0, float(t))) for t in rect]
    except (TypeError, ValueError):
        return 400, {"error": "Box an area of the page"}
    w, h = min(w, 1 - x), min(h, 1 - y)
    if w < .01 or h < .005:
        return 400, {"error": "Box an area of the page"}
    lang = str(lang or "")
    box = ",".join(f"{t:.4f}" for t in (x, y, w, h))
    fix = (lambda t: t.translate(EO_FIX)) if lang == "eo" else (lambda t: t)
    try:
        with _ocr_lock:
            first = json.loads(_run(["ocrbox", _pdf(book_id), str(n), box, "ja-JP,en-US"], timeout=60)).get("lines") or []
            second = []
            if lang not in ("ja", "zh", "ko") and any(LATIN.search(l.get("t", "")) for l in first):
                head = VISION_LANGS.get(lang, "en-US") if lang != "eo" else "en-US"
                second = json.loads(_run(["ocrbox", _pdf(book_id), str(n), box, ",".join(dict.fromkeys([head, "en-US"]))], timeout=60)).get("lines") or []
    except Unavailable as e:
        return 503, {"error": str(e)}
    except (ValueError, subprocess.SubprocessError):
        return 400, {"error": "Could not read this area"}
    lines = []
    for l in first:
        t = l.get("t") or ""
        lx, ly, lw, lh = l.get("r") or [0, 0, 0, 0]
        cy = ly + lh / 2
        twin = [o for o in second if (o.get("r") or [0, 0, 0, 0])[1] <= cy <= sum((o.get("r") or [0, 0, 0, 0])[1::2])]
        t = _fix_line(t, " ".join(o.get("t") or "" for o in twin), fix)
        t = " ".join(t.split())
        if t:
            lines.append({"t": t, "r": [round(x + lx * w, 4), round(y + ly * h, 4), round(lw * w, 4), round(lh * h, 4)]})
    lines = pair_rows(lines)
    fix = spell_fixer(known or known_terms(lang))
    for l in lines:
        l["t"] = fix(l["t"])
    return 200, {"lines": lines, "text": "\n".join(l["t"] for l in lines)}


def pair_rows(lines):
    """A word list is two columns: the word and its meaning sit on the same height. Lines whose middles are at the
    same height become one row, left to right ("ankaŭ  ～も")."""
    rows = []
    for l in sorted(lines, key=lambda l: l["r"][1] + l["r"][3] / 2):
        cy, h = l["r"][1] + l["r"][3] / 2, l["r"][3]
        row = next((r for r in rows if abs(r["cy"] - cy) < min(r["h"], h) * 0.55), None)
        if row:
            row["parts"].append(l)
        else:
            rows.append({"cy": cy, "h": h, "parts": [l]})
    latin = lambda t: len(LATIN.findall(t)) > len(re.findall(r"[\u3040-\u30ff\u3400-\u9fff]", t))
    out = []
    for r in rows:
        ps, groups = sorted(r["parts"], key=lambda l: l["r"][0]), []
        for p in ps:  # a word in Latin letters takes the Japanese just right of it; anything else stays its own line
            if groups and len(groups[-1]) == 1 and latin(groups[-1][0]["t"]) and not latin(p["t"]):
                groups[-1].append(p)
            else:
                groups.append([p])
        for g in groups:
            x0, y0 = min(p["r"][0] for p in g), min(p["r"][1] for p in g)
            x1, y1 = max(p["r"][0] + p["r"][2] for p in g), max(p["r"][1] + p["r"][3] for p in g)
            out.append({"t": "  ".join(p["t"] for p in g), "r": [x0, y0, round(x1 - x0, 4), round(y1 - y0, 4)]})
    return out


WORDS_V = 2  # 2: lines split where the columns of a word list part


def split_columns(ws):
    """A line of the page that crosses a wide empty gap is two lines ("fartas 体調が〜である | ja まったく"): a drag
    then stays in its own column. Words keep their order; only the line numbers change."""
    out, last, line, prev = [], None, -1, None
    for w in ws:
        x, y, ww, hh = (w.get("r") or [0, 0, 0, 0])[:4]
        if w.get("l") != last or prev is None or x - (prev[0] + prev[2]) > max(.03, 2.5 * max(hh, prev[3])) or x < prev[0] - .02:
            line += 1
        last, prev = w.get("l"), (x, y, ww, hh)
        out.append({**w, "l": line})
    return out


def words(book_id, n):
    """GET /api/reader/books/<id>/page/<n>/words → {words: [{t, r: [x, y, w, h], l: line}]}; kept next to the pictures."""
    code, v = _page_no(book_id, n)
    if code != 200:
        return code, v
    cache = os.path.join(PAGES, book_id, f"{n}.words.json")
    book = reader.read_book(book_id) or {}
    try:
        if os.path.getmtime(cache) >= max(os.path.getmtime(_pdf(book_id)), os.path.getmtime(SOURCE)):  # a newer helper reads again
            with open(cache, encoding="utf-8") as f:
                got = json.load(f)
            if got.get("ocr") and not book.get("ocrAll"):  # read by Vision before the book-wide rule existed
                reader.mark_ocr_all(book_id)
            if got.get("v") == WORDS_V and (got.get("ocr") or not book.get("ocrAll")):
                return 200, got
    except (OSError, ValueError):
        pass
    try:
        out = json.loads(_run(["words", _pdf(book_id), str(n)]))
        bad = bad_layer(out.get("words") or [])
        if bad and not book.get("ocrAll"):  # one page with a broken text layer: the whole book's layer is not trusted
            reader.mark_ocr_all(book_id)
        if (not out.get("words") and book.get("scanned")) or bad or book.get("ocrAll"):
            lang = book.get("studyLang") or book.get("lang")
            out = ocr(book_id, n, lang)  # Vision reads it, the learned language second
            fix = spell_fixer(known_terms(lang))
            out["words"] = [{**w, "t": fix(w["t"])} if LATIN.search(w.get("t") or "") else w for w in out.get("words") or []]
    except Unavailable as e:
        return 503, {"error": str(e)}
    except (ValueError, subprocess.SubprocessError) as e:
        return 400, {"error": str(e) or "Could not read this page"}
    out = {"v": WORDS_V, "words": split_columns([w for w in out.get("words") or [] if isinstance(w, dict) and w.get("t")]),
           **({"ocr": True} if out.get("ocr") else {})}
    try:
        os.makedirs(os.path.dirname(cache), mode=0o700, exist_ok=True)
        with open(cache, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False)
    except OSError:
        pass
    return 200, out


def _nums(a, n):
    if not isinstance(a, list) or len(a) != n:
        return None
    try:
        return [round(float(x), 5) for x in a]
    except (TypeError, ValueError):
        return None


def export_marks(marks, book_id, pages):
    """The readmarks of one book, flattened to what pdfpages export reads; anything odd is left out."""
    out = []
    for m in marks:
        if not isinstance(m, dict) or m.get("deleted") or m.get("bookId") != book_id:
            continue
        pdf = m.get("pdf") if isinstance(m.get("pdf"), dict) else None
        if not pdf:
            continue
        try:
            page = int(pdf.get("page"))
        except (TypeError, ValueError):
            continue
        if not 0 <= page < pages:
            continue
        kind = m.get("kind")
        rec = {"page": page, "color": str(m.get("color") or "")[:12]}
        if kind in ("highlight", "underline", "strike", "lookup"):
            rects = [r for r in (_nums(x, 4) for x in (pdf.get("rects") or [])[:200]) if r]
            if not rects:
                continue
            if kind == "lookup":  # a translation left on the page as a note is exported as that note; the word itself is not marked
                continue
            rec.update(kind=kind, rects=rects, note=str(m.get("note") or "")[:4000])
        elif kind in ("text", "sticky", "bookmark"):
            box = _nums(pdf.get("box"), 4) or _nums(pdf.get("box"), 2)
            if not box and kind != "bookmark":
                continue
            text = str((m.get("note") if kind == "sticky" else m.get("name") if kind == "bookmark" else m.get("text")) or "")[:4000]
            rec.update(kind=kind, box=box or [0, 0], text=text)
            if kind == "text":
                try:
                    rec["size"] = float(m.get("size") or 14)
                except (TypeError, ValueError):
                    rec["size"] = 14
        elif kind == "shape":
            a, b = _nums(pdf.get("from"), 2), _nums(pdf.get("to"), 2)
            if not a or not b:
                continue
            try:
                width = float(m.get("width") or 3)
            except (TypeError, ValueError):
                width = 3
            rec.update(kind="shape", shape=m.get("shape") if m.get("shape") in ("line", "arrow", "rect", "oval") else "line",
                       **{"from": a, "to": b}, width=width)
        else:
            continue
        out.append(rec)
    return out


def export(book_id, marks):
    """POST /api/reader/books/<id>/export → {file: token}: a copy of the PDF with the notes in, saved by the default browser."""
    p = _pdf(book_id)
    if not p:
        return 404, {"error": "This book has no PDF"}
    code, v = info(book_id)
    if code != 200:
        return code, v
    flat = export_marks(marks, book_id, len(v["pages"]))
    import utilities
    with tempfile.TemporaryDirectory() as tmp:
        mf, of = os.path.join(tmp, "marks.json"), os.path.join(tmp, "out.pdf")
        with open(mf, "w", encoding="utf-8") as f:
            json.dump(flat, f, ensure_ascii=False)
        try:
            _run(["export", p, mf, of], timeout=300)
            with open(of, "rb") as f:
                data = f.read()
        except Unavailable as e:
            return 503, {"error": str(e)}
        except (ValueError, subprocess.SubprocessError, OSError):
            return 500, {"error": "Could not write the PDF"}
    try:
        title = (reader.read_book(book_id) or {}).get("title") or "book"
    except ValueError:
        title = "book"
    base = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", title).strip()[:80] or "book"
    return 200, {"file": utilities._token({"data": data, "name": f"{base} (with notes).pdf", "ctype": "application/pdf"}), "marks": len(flat)}


def sweep(now=None):
    """Pictures not opened for 30 days go (they are made again when a page is opened)."""
    now = now or time.time()
    gone = 0
    if not os.path.isdir(PAGES):
        return 0
    for book in os.listdir(PAGES):
        folder = os.path.join(PAGES, book)
        if not os.path.isdir(folder):
            continue
        for name in os.listdir(folder):
            f = os.path.join(folder, name)
            try:
                if name.endswith(".png") and now - os.path.getmtime(f) > KEEP_DAYS * 86400:
                    os.unlink(f)
                    gone += 1
            except OSError:
                pass
        if not _pdf(book):  # the book was removed
            for name in os.listdir(folder):
                try:
                    os.unlink(os.path.join(folder, name))
                except OSError:
                    pass
            try:
                os.rmdir(folder)
            except OSError:
                pass
    return gone
