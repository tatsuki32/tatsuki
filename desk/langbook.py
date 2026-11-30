#!/usr/bin/env python3
"""Language notebook: every word and sentence looked up, one private Rhizome Box page per language pair (2026-11-30).
Requirements: https://claude.ai/artifact/EAs9FncJ3srnN3Q75hLGsU

  - A pair is "<from> → <to>" of a lookup (Translate, the Reader, the in-place window, search): "Japanese → English".
    Words (1-3 words) and sentences get their own parts. Cards (Anki, textbooks, the Reader) join their language's page
    under "From cards" (lang → Japanese, or English when the card has no Japanese meaning).
  - The pages are made private and stay so: the Desk's notes key can write lines and make private pages, nothing more.
  - Only the lines below MARK belong to the Desk. What Tatsuki writes above it stays.
  - Once a night (after 4:10 on the Mac's clock, 4747 only) the pages whose lines changed are sent. "Send now" too.
  - State: desk/data/langbook/state.json (a fingerprint per page, when it was sent, the last error). Kept out of the backup.

  python3 desk/langbook.py preview [pair]   the lines that would be sent (nothing is sent)
  python3 desk/langbook.py push             send the changed pages now
  python3 desk/langbook.py status
Tests: LANGBOOK_DIR for the state; READER_NOTES_URL / READER_NOTES_KEY for a fake Rhizome Box (reader_notes reads them).
"""
import datetime as dt
import hashlib
import json
import os
import re
import sys
import threading
import time

import reader_notes

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = "Language notebook"
MARK = "The Desk writes the lines below by itself. Write your own notes above this line."
MAX_LINES = 4500  # Rhizome Box takes 5,000; the rest goes on "<pair> (2)"
MAX_BYTES = 900_000
NIGHT = (4, 10)  # 4:10 on the Mac's clock: after Translate's nightly word details (3:00-4:00)
NAMES = {"ja": "Japanese", "en": "English", "ru": "Russian", "zh": "Chinese", "vi": "Vietnamese", "ko": "Korean",
         "fr": "French", "de": "German", "es": "Spanish", "it": "Italian", "pt": "Portuguese", "th": "Thai",
         "id": "Indonesian", "ar": "Arabic", "hi": "Hindi", "tr": "Turkish", "uk": "Ukrainian", "pl": "Polish",
         "nl": "Dutch", "sv": "Swedish", "sr": "Serbian", "eo": "Esperanto", "tok": "Toki Pona", "la": "Latin",
         "el": "Greek", "he": "Hebrew", "fa": "Persian", "bg": "Bulgarian", "hr": "Croatian", "cs": "Czech"}
_lock = threading.Lock()


def _dir():
    return os.environ.get("LANGBOOK_DIR") or os.path.join(HERE, "data", "langbook")


def _state():
    try:
        with open(os.path.join(_dir(), "state.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_state(st):
    os.makedirs(_dir(), exist_ok=True)
    tmp = os.path.join(_dir(), "state.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(_dir(), "state.json"))


def lang(code):
    return str(code or "").split("-")[0].rstrip("?").lower()


def name(code):
    c = lang(code)
    return NAMES.get(c) or c.upper()


def pair_title(src, dst):
    return f"{name(src)} → {name(dst)}"


def clean(text):
    """One line of plain text: no brackets (they would make links), no line breaks."""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    return t.replace("[", "［").replace("]", "］")


def _day(ms):
    try:
        return dt.datetime.fromtimestamp((ms or 0) / 1000).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        return ""


def is_word(lk):
    if "word" in lk:
        return bool(lk["word"])
    return len(str(lk.get("text") or "").split()) <= 3 and len(str(lk.get("text") or "")) <= 30


def collect(lookups, cards=()):
    """{(from, to): {"words": [...], "sentences": [...], "cards": [...]}}"""
    out = {}
    words = {}
    for lk in lookups:
        if lk.get("deleted") or lk.get("pending") or not lk.get("result") or not lk.get("text"):
            continue
        a, b = lang(lk.get("from")), lang(lk.get("to"))
        if not a or not b or a == b:
            continue
        box = out.setdefault((a, b), {"words": [], "sentences": [], "cards": []})
        if is_word(lk):
            k = (a, b, clean(lk["text"]).lower())
            w = words.get(k)
            if not w:
                w = words[k] = {"text": clean(lk["text"]), "result": "", "info": None, "n": 0, "first": 0, "last": 0}
                box["words"].append(w)
            w["n"] += 1
            at = lk.get("at") or 0
            if at >= w["last"]:
                w["last"], w["result"] = at, clean(lk["result"])
            w["first"] = min(w["first"] or at, at)
            if lk.get("info") and not w["info"]:
                w["info"] = lk["info"]
        else:
            box["sentences"].append({"text": clean(lk["text"]), "result": clean(lk["result"]), "at": lk.get("at") or 0})
    seen = set()
    for c in cards:
        if c.get("deleted") or c.get("status") not in (None, "active") or not c.get("term"):
            continue
        if (c.get("source") or {}).get("kind") == "translate":  # already a lookup
            continue
        m = c.get("meaning") or {}
        a = lang(c.get("lang"))
        b, mean = ("ja", m.get("ja")) if m.get("ja") else ("en", m.get("en"))
        if not a or not mean or a == b:
            continue
        k = (a, b, clean(c.get("lemma") or c["term"]).lower())
        if k in seen:
            continue
        seen.add(k)
        out.setdefault((a, b), {"words": [], "sentences": [], "cards": []})["cards"].append(
            {"text": clean(c.get("lemma") or c["term"]), "result": clean(mean), "example": clean(c.get("example")),
             "from": clean(((c.get("book") or {}).get("title")) or ""), "at": c.get("createdAt") or c.get("updatedAt") or 0})
    for box in out.values():
        box["words"].sort(key=lambda w: -w["last"])
        box["sentences"].sort(key=lambda s: -s["at"])
        box["cards"].sort(key=lambda s: (-(s["at"] or 0), s["text"].lower()))
    return out


def word_lines(w):
    info = w.get("info") or {}
    head = w["text"]
    extra = [x for x in (clean(info.get("lemma")) if info.get("lemma") and clean(info["lemma"]).lower() != w["text"].lower() else "",
                         clean(info.get("reading")), clean(info.get("pos"))) if x]
    if extra:
        head += " (" + " · ".join(extra) + ")"
    out = [f" {head} — {w['result']}"]
    if info.get("gloss"):
        out.append(f"  {clean(info['gloss'])}")
    if info.get("senses"):
        out.append("  Also: " + " · ".join(clean(s) for s in info["senses"][:4]))
    for e in (info.get("examples") or [])[:2]:
        if isinstance(e, dict) and e.get("text"):
            out.append(f"  e.g. {clean(e['text'])} → {clean(e.get('translation'))}")
    seen = f"×{w['n']} · " if w["n"] > 1 else ""
    out.append(f"  {seen}last looked up {_day(w['last'])}")
    return out


def desk_lines(src, dst, box):
    """The Desk's part of one pair page (below MARK)."""
    lines = [f"[{INDEX}]", ""]
    if box["words"]:
        lines.append(f"[** Words ({len(box['words'])})]")
        for w in box["words"]:
            lines += word_lines(w)
        lines.append("")
    if box["sentences"]:
        lines.append(f"[** Sentences ({len(box['sentences'])})]")
        for s in box["sentences"]:
            lines += [f" {s['text']}", f"  → {s['result']} · {_day(s['at'])}"]
        lines.append("")
    if box["cards"]:
        lines.append(f"[** From cards ({len(box['cards'])})]")
        for c in box["cards"]:
            lines.append(f" {c['text']} — {c['result']}")
            if c["example"]:
                lines.append(f"  e.g. {c['example']}")
        lines.append("")
    while lines and lines[-1] == "":
        lines.pop()
    return lines


def pages(book):
    """[(title, desk lines)] for every pair page plus the index. A long pair goes on more than one page."""
    out, index = [], []
    for (a, b) in sorted(book, key=lambda p: (-sum(len(v) for v in book[p].values()), p)):
        box = book[(a, b)]
        if not any(box.values()):
            continue
        base = pair_title(a, b)
        body = desk_lines(a, b, box)
        parts = _split(body)
        for i, part in enumerate(parts):
            t = base if i == 0 else f"{base} ({i + 1})"
            if len(parts) > 1:
                part = part + ["", "Continued: " + " · ".join(f"[{base if j == 0 else f'{base} ({j + 1})'}]" for j in range(len(parts)) if j != i)]
            out.append((t, part))
        pl = lambda k, one, many: (f"{len(box[k])} {one if len(box[k]) == 1 else many}" if box[k] else "")  # noqa: E731
        n = [pl("words", "word", "words"), pl("sentences", "sentence", "sentences"), pl("cards", "from cards", "from cards")]
        index.append(f" [{base}] · " + ", ".join(x for x in n if x))
    out.insert(0, (INDEX, ["Every word and sentence looked up on the Desk, one page per language pair. Updated once a night.", ""] + index))
    return out


def _split(lines):
    """Cut at a section or entry start so that each part fits."""
    parts, cur, size = [], [], 0
    for ln in lines:
        b = len(ln.encode()) + 4
        if cur and (len(cur) >= MAX_LINES or size + b > MAX_BYTES) and not ln.startswith("  "):
            parts.append(cur)
            cur, size = [f"[{INDEX}]", ""], 0
        cur.append(ln)
        size += b
    if cur:
        parts.append(cur)
    return parts


def fingerprint(lines):
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]


def merged(title, old_lines, desk):
    """The page's new lines: Tatsuki's part (above MARK) kept, the Desk's part replaced."""
    if not old_lines:
        return [title, "", MARK] + desk
    lines = list(old_lines)
    if MARK in lines:
        keep = lines[:lines.index(MARK)]
    else:
        keep = lines + [""]
    keep[0] = title
    return keep + [MARK] + desk


def send_page(title, desk, call=None):
    """GET, merge, PUT with the revision; one retry on a conflict. Returns (ok, error)."""
    call = call or reader_notes._call
    for _ in range(2):
        code, out = call("GET", "/_/api/desk/note?" + _q(title))
        if code == 404:
            code, out = call("PUT", "/_/api/desk/note", {"title": title, "lines": merged(title, None, desk)})
        elif code == 200:
            page = out.get("page") or {}
            if page.get("pub"):  # the pages hold sentences from tasks and mail: never write onto a page someone made public
                return False, f"“{title}” is public in Rhizome Box, so the Desk did not write to it. Make it private to keep it updated"
            code, out = call("PUT", "/_/api/desk/note", {"title": title, "lines": merged(title, page.get("lines"), desk), "baseRev": page.get("rev")})
        if code == 409:
            continue
        return (code == 200, "" if code == 200 else (out.get("error") or f"Error {code}"))
    return False, "Someone was editing the page; it is tried again next time"


def _q(title):
    import urllib.parse
    return urllib.parse.urlencode({"title": title})


def push(lookups, cards=(), force=False, call=None, now=None):
    """Send the pages whose lines changed. Returns the state."""
    with _lock:
        st = _state()
        fps = st.get("pages") or {}
        sent, err = 0, ""
        for title, desk in pages(collect(lookups, cards)):
            fp = fingerprint(desk)
            if not force and (fps.get(title) or {}).get("fp") == fp:
                continue
            ok, e = send_page(title, desk, call=call)
            if not ok:
                err = e
                if "not connected" in e or "key" in e:
                    break
                continue
            fps[title] = {"fp": fp, "at": int((now or time.time()) * 1000)}
            sent += 1
        st.update(pages=fps, lastRun=int((now or time.time()) * 1000), sent=sent, error=err)
        if not err:
            st["lastOk"] = st["lastRun"]
        _save_state(st)
        return st


def status(lookups=(), cards=()):
    st = _state()
    book = collect(lookups, cards)
    return {"pages": len(st.get("pages") or {}), "lastRun": st.get("lastRun", 0), "lastOk": st.get("lastOk", 0),
            "sent": st.get("sent", 0), "error": st.get("error", ""), "day": st.get("day", ""),
            "pairs": [{"title": pair_title(a, b), "words": len(v["words"]), "sentences": len(v["sentences"]), "cards": len(v["cards"])}
                      for (a, b), v in sorted(book.items(), key=lambda kv: -sum(len(x) for x in kv[1].values()))],
            "site": reader_notes.site(), "index": INDEX}


def due(now=None):
    t = dt.datetime.fromtimestamp(now or time.time())
    return (t.hour, t.minute) >= NIGHT and _state().get("day") != t.strftime("%Y-%m-%d")


def tick(load, now=None):
    if not due(now):
        return None
    st = push(load("lookups"), load("cards"), now=now)
    if not st.get("error"):
        st = _state()
        st["day"] = dt.datetime.fromtimestamp(now or time.time()).strftime("%Y-%m-%d")
        _save_state(st)
    return st


def watch(load):
    """The server's background thread (4747 only): once a night, after 4:10."""
    time.sleep(120)
    while True:
        try:
            tick(load)
        except Exception as e:  # noqa: BLE001 - keep the loop alive
            print("langbook:", type(e).__name__, e, file=sys.stderr, flush=True)
        time.sleep(600)


def _from_desk(col):
    """The CLI reads through the running Desk (importing server.py here would start a circular import)."""
    import urllib.request
    with urllib.request.urlopen(f"http://127.0.0.1:4747/api/{col}", timeout=30) as r:
        return json.loads(r.read())


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    lk, cd = _from_desk("lookups"), _from_desk("cards")
    if cmd == "preview":
        want = " ".join(sys.argv[2:])
        for t, lines in pages(collect(lk, cd)):
            if not want or want.lower() in t.lower():
                print("=== " + t)
                print("\n".join(lines[:80]) + ("\n…" if len(lines) > 80 else ""))
    elif cmd == "push":
        print(json.dumps(push(lk, cd, force="--force" in sys.argv), ensure_ascii=False, indent=1))
    elif cmd == "status":
        print(json.dumps(status(lk, cd), ensure_ascii=False, indent=1))
    else:
        print(__doc__)
