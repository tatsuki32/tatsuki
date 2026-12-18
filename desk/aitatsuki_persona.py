"""AI Tatsuki, step 2: the persona note (how Tatsuki thinks, what he values, how he talks).

Material (read on this Mac; nothing else is read):
  - public writing: the founder page and news on tany.im (desk/data/tany/site/public/), the public pages of Rhizome Box
    (desk/data/rhizomebox/pages.json, `pub` only), and the homepage tatsuki.tany.im
  - what Tatsuki himself typed to Claude Code (~/.claude/projects/*/*.jsonl, his own messages only: no tool results,
    no hook or system text, no pasted documents, nothing over 1,500 characters, which is mostly pasted material)
Before anything is sent, lines with an e-mail address, a phone number or a word from tools/banned-words.local.txt are dropped.
Claude (Opus 5.5) reads the material in parts and writes notes, then one note in Japanese. The note itself is checked the
same way; a line that slips through is dropped. The material is not kept, only the note.

Data: desk/data/aitatsuki/
  persona.json  {"note": the note Claude wrote (or Tatsuki edited), "by": "claude"|"me", "at", "counts", "usd"}
  mine.md       Tatsuki's own notes; never written by Claude, and they win over the note

  python3 desk/aitatsuki_persona.py gather|build|status
"""
import glob
import html
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
sys.path.append(os.path.dirname(os.path.abspath(__file__))) if os.path.dirname(os.path.abspath(__file__)) not in sys.path else None
import claude_max  # noqa: E402  Claude calls go through Claude Code (Max), not the paid API (2026-12-18)
claude_max.install()

ROOT = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(ROOT)
DATA = os.environ.get("AITATSUKI_DIR") or os.path.join(ROOT, "data", "aitatsuki")
PROJECTS = os.environ.get("AITATSUKI_PROJECTS") or os.path.expanduser("~/.claude/projects")
SITE = os.path.join(ROOT, "data", "tany", "site", "public")
RHIZOME = os.path.join(ROOT, "data", "rhizomebox", "pages.json")
HOMEPAGE = "https://tatsuki.tany.im/"
BANNED = os.path.join(REPO, "tools", "banned-words.local.txt")
API = "https://api.anthropic.com/v1/messages"
MODEL = "claude-opus-5-5"
PRICE = {"in": 4.0, "out": 20.0}  # USD per million tokens (Claude Opus 5.5)
CHUNK = 60000        # characters of material per call
MSG_MAX = 1500       # longer messages are mostly pasted documents, not his voice
TOTAL_MAX = 300000   # characters of his messages sent in all; the newest first

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"\+?\d[\d ()-]{8,}\d")
KEYISH = re.compile(r"(sk-ant-|ghp_|xox[bp]-|AKIA)[\w-]{8,}")

_lock = threading.Lock()
_job = {"running": False, "error": None, "step": "", "at": None}


class PersonaError(Exception):
    pass


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write_json(path, value):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ---------- keeping private things out ----------

def _banned():
    try:
        with open(BANNED, encoding="utf-8") as f:
            return [w.strip() for w in f if w.strip() and not w.startswith("#")]
    except OSError:
        return []


def clean_lines(text, banned=None):
    """Drop every line with an e-mail address, a phone number, a key or a banned word. URLs lose their path and query."""
    banned = _banned() if banned is None else banned
    out = []
    for line in str(text or "").splitlines():
        if EMAIL.search(line) or PHONE.search(line) or KEYISH.search(line):
            continue
        if any(w.lower() in line.lower() for w in banned):
            continue
        out.append(re.sub(r"(https?://[^/\s]+)[^\s]*", r"\1", line))
    return "\n".join(out).strip()


# ---------- material ----------

def _html_text(raw):
    raw = re.sub(r"<(script|style|nav|footer)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", raw)).split())


def public_texts(fetch=True):
    """[(title, text)] of what Tatsuki has published."""
    out = []
    for path in sorted(glob.glob(os.path.join(SITE, "founder", "index.html")) + glob.glob(os.path.join(SITE, "news", "*", "index.html"))):
        try:
            with open(path, encoding="utf-8") as f:
                out.append((os.path.relpath(path, SITE), _html_text(f.read())))
        except OSError:
            pass
    for p in (_read_json(RHIZOME, {}).get("pages") or []):
        if p.get("pub") and not p.get("deleted"):
            out.append(("Rhizome Box: " + str(p.get("title") or ""), "\n".join(str(x.get("text") if isinstance(x, dict) else x) for x in p.get("lines") or [])))
    if fetch:
        try:
            req = urllib.request.Request(HOMEPAGE, headers={"user-agent": "tatsuki-desk"})
            with urllib.request.urlopen(req, timeout=20) as r:
                out.append(("homepage", _html_text(r.read().decode("utf-8", "ignore"))))
        except (urllib.error.URLError, OSError, ValueError):
            pass
    return [(t, x) for t, x in out if x.strip()]


SKIP_START = ("<", "Caveat", "[Request interrupted", "This session is being continued", "Base directory for this skill")


def my_messages():
    """What Tatsuki typed to Claude Code: [(iso time, text)], newest first, each text once."""
    seen = {}
    for path in glob.glob(os.path.join(PROJECTS, "*", "*.jsonl")):
        try:
            f = open(path, encoding="utf-8", errors="ignore")
        except OSError:
            continue
        with f:
            for line in f:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if d.get("type") != "user" or d.get("isMeta") or d.get("isSidechain"):
                    continue
                c = (d.get("message") or {}).get("content")
                if isinstance(c, list):
                    if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
                        continue
                    c = " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
                if not isinstance(c, str):
                    continue
                c = re.sub(r"<system-reminder>.*?</system-reminder>", "", c, flags=re.S)
                c = re.sub(r"<pasted_content.*?</pasted_content[^>]*>", "", c, flags=re.S).strip()
                if not c or c.startswith(SKIP_START) or len(c) > MSG_MAX or len(c) < 4:
                    continue
                t = str(d.get("timestamp") or "")
                if c not in seen or t > seen[c]:
                    seen[c] = t
    return sorted(((t, c) for c, t in seen.items()), reverse=True)


def gather(fetch=True):
    banned = _banned()
    pub = [(t, clean_lines(x, banned)) for t, x in public_texts(fetch)]
    msgs, total = [], 0
    for t, c in my_messages():
        c = clean_lines(c, banned)
        if not c:
            continue
        if total + len(c) > TOTAL_MAX:
            break
        msgs.append((t[:10], c))
        total += len(c)
    return pub, msgs


def chunks(pub, msgs):
    """Material in parts of about CHUNK characters: public writing first, then his messages oldest to newest."""
    parts, cur = [], ""
    items = [f"## Published: {t}\n{x}" for t, x in pub] + [f"[{d}] {c}" for d, c in reversed(msgs)]
    for it in items:
        if cur and len(cur) + len(it) > CHUNK:
            parts.append(cur)
            cur = ""
        cur += it + "\n\n"
    if cur:
        parts.append(cur)
    return parts


# ---------- asking Claude ----------

NOTES_SYSTEM = """You read material by one person, Tatsuki: his published writing and short messages he typed to an AI assistant while working.
Write notes for an AI that will talk as him. Only what the material shows; no guessing.
Write in Japanese, as short bullet points under these headings:
価値観 / 考え方と決め方 / 話し方（口調・口ぐせ・よく使う言い回しの短い例）/ 今やっていること（仕事・学び・作っているもの）/ 決めたこと・自分のルール / 好きなこと・苦手なこと
Never write: other people's names, contact details, health or medical matters, money amounts, addresses, passwords or keys, or anything about a third person's private life."""

FINAL_SYSTEM = """You merge notes about one person, Tatsuki, into one persona note for an AI that talks as him (AI Tatsuki).
Write in Japanese Markdown with exactly these sections:
# AI Tatsuki の人物ノート
## ひとことで
## 大事にしていること
## 考え方と決め方
## 話し方
## 今やっていること
## 自分で決めたルール
## 好きなこと・苦手なこと
## 知らないこと（作り話をしない）
Under each, 3 to 10 short bullet points. Keep what the notes agree on, drop one-off details. In 話し方, give real short phrases he uses.
In 知らないこと, say the AI must answer "分からない" about his past, people and facts the note does not cover.
Never include other people's names, contact details, health or medical matters, money amounts, addresses, or keys."""


def _ask(system, user, max_tokens=8000):
    import lifelog
    key = lifelog.api_key()
    if not key:
        raise PersonaError("No Anthropic API key on this Mac")
    body = {"model": MODEL, "max_tokens": max_tokens, "system": system, "output_config": {"effort": "medium"},
            "fallbacks": "default", "messages": [{"role": "user", "content": user}]}
    req = urllib.request.Request(API, data=json.dumps(body).encode(), headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "anthropic-beta": "server-side-fallback-2026-07-01",
        "content-type": "application/json", "user-agent": "tatsuki-desk"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        raise PersonaError(f"Claude is not available ({e.code})") from None
    except (OSError, ValueError):
        raise PersonaError("Couldn't reach Claude") from None
    if res.get("stop_reason") == "refusal":
        raise PersonaError("Claude declined to write this note")
    u = res.get("usage") or {}
    usd = ((u.get("input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0)) * PRICE["in"] / 1e6 \
        + (u.get("cache_read_input_tokens") or 0) * PRICE["in"] * 0.05 / 1e6 + (u.get("output_tokens") or 0) * PRICE["out"] / 1e6
    text = "\n".join(b.get("text", "") for b in res.get("content") or [] if b.get("type") == "text").strip()
    if not text:
        raise PersonaError("Claude's answer was empty")
    return text, usd


def build(fetch=True):
    pub, msgs = gather(fetch)
    parts = chunks(pub, msgs)
    if not parts:
        raise PersonaError("No material found")
    notes, usd = [], 0.0
    for i, part in enumerate(parts):
        _job["step"] = f"Reading part {i + 1} of {len(parts)}"
        text, cost = _ask(NOTES_SYSTEM, part, 6000)
        notes.append(text)
        usd += cost
    _job["step"] = "Writing the note"
    note, cost = _ask(FINAL_SYSTEM, "\n\n---\n\n".join(notes), 8000)
    usd += cost
    note = clean_lines(note)  # anything private that slipped through goes, line by line
    rec = {"note": note, "by": "claude", "at": time.time(), "usd": round(usd, 3),
           "counts": {"published": len(pub), "messages": len(msgs), "parts": len(parts)}}
    _write_json(os.path.join(DATA, "persona.json"), rec)
    return rec


def start():
    with _lock:
        if _job["running"]:
            return
        _job.update(running=True, error=None, step="Gathering material")

    def run():
        try:
            build()
        except PersonaError as e:
            _job["error"] = str(e)
        except Exception as e:  # noqa: BLE001 -- shown on the page
            _job["error"] = str(e)[:200]
        finally:
            _job.update(running=False, step="", at=time.time())
    threading.Thread(target=run, daemon=True).start()


# ---------- what the conversation uses ----------

def note():
    return _read_json(os.path.join(DATA, "persona.json"), {})


def mine():
    try:
        with open(os.path.join(DATA, "mine.md"), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def save(rec):
    """Tatsuki's edits: the note itself (then it is his) and his own notes."""
    if "mine" in rec:
        os.makedirs(DATA, mode=0o700, exist_ok=True)
        with open(os.path.join(DATA, "mine.md"), "w", encoding="utf-8") as f:
            f.write(str(rec.get("mine") or "")[:20000])
    if "note" in rec:
        cur = note()
        cur.update(note=str(rec.get("note") or "")[:40000], by="me", edited=time.time())
        _write_json(os.path.join(DATA, "persona.json"), cur)
    return 200, view()


def prompt():
    """The text AI Tatsuki talks from: his own notes win over the note."""
    parts = []
    n = note().get("note")
    if n:
        parts.append(n)
    m = mine().strip()
    if m:
        parts.append("# Tatsuki が自分で書いたこと（ノートと違うときはこちらが正しい）\n" + m)
    return "\n\n".join(parts)


def view():
    n = note()
    return {"note": n.get("note", ""), "by": n.get("by"), "at": n.get("at"), "usd": n.get("usd"), "counts": n.get("counts"),
            "mine": mine(), "job": dict(_job)}


if __name__ == "__main__":
    cmd = sys.argv[1:2]
    if cmd == ["gather"]:
        pub, msgs = gather()
        print(json.dumps({"published": [t for t, _ in pub], "messages": len(msgs), "chars": sum(len(c) for _, c in msgs),
                          "parts": len(chunks(pub, msgs))}, ensure_ascii=False, indent=1))
    elif cmd == ["build"]:
        rec = build()
        print(rec["note"])
        print("\nUSD", rec["usd"], rec["counts"])
    elif cmd == ["status"]:
        print(json.dumps(view(), ensure_ascii=False, indent=1)[:3000])
    else:
        print(__doc__)
