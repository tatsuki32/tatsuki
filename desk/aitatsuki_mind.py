"""AI Tatsuki: the mind notes, a knowledge base Tatsuki uses to look back on himself (2026-12-01, his request).

Tatsuki asked for everything he types to go in, private feelings and worries included; only passwords and keys stay out.
Material (read on this Mac): what he typed to Claude Code (~/.claude/projects/*/*.jsonl, his own messages, longer ones
too, pasted documents and tool output left out) and what he said to AI Tatsuki (talks/*.jsonl).
A little at a time, the unread messages, oldest first, go to Claude (Sonnet 5.5) in parts of about PART characters.
Claude returns short entries: a worry, a feeling, a belief, a thinking habit, a wish or a decision, each with the day,
a topic and a short quote of his own words. Every so often, Claude merges all entries into one note (mind.md):
the worries that keep coming back, his thinking habits, what he values, how his feelings move, questions to ask himself.
AI Tatsuki talks from that note and from the entries closest to what he says now.

Before anything is sent, lines with a key or a password are dropped and e-mail addresses and phone numbers are blanked.
Data (this Mac only; desk/data/aitatsuki/ is out of every backup): desk/data/aitatsuki/mind/
  entries.jsonl  one entry per line {id, day, kind, topic, text, quote, src}
  state.json     {"done": [hash of each message read], "usd", "runs": {day: parts}, "synth": {at, entries, usd}}
  mind.md        the merged note (Claude writes it again; nothing of his is lost, the entries stay)

  python3 desk/aitatsuki_mind.py status|read [parts]|synth|search "<words>"
"""
import datetime
import glob
import hashlib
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
sys.path.insert(0, ROOT)
import aitatsuki_persona  # noqa: E402

DATA = os.path.join(aitatsuki_persona.DATA, "mind")
API = "https://api.anthropic.com/v1/messages"
MODEL = "claude-sonnet-5-5"
PRICE = (2.0, 10.0)   # USD per million tokens, in / out
PART = 20000          # characters of his words per call
MSG_MAX = 6000        # longer than this is pasted material
DAY_PARTS = 12        # parts read per day by the watch (the backlog was read once by hand)
SYNTH_EVERY = 40      # new entries before the note is written again
KINDS = ("worry", "feeling", "belief", "habit", "wish", "decision")

KEY = re.compile(r"(sk-ant-|ghp_|github_pat_|xox[bp]-|AKIA|AIza)[\w-]{8,}|-----BEGIN|(password|passwd|パスワード|暗証番号)\s*[:：=は]\s*\S", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"\+?\d[\d ()-]{8,}\d")

_lock = threading.Lock()
_job = {"running": False, "error": None, "step": ""}


class MindError(Exception):
    pass


def _path(name):
    return os.path.join(DATA, name)


def _read_json(path, default):
    return aitatsuki_persona._read_json(path, default)


def _write_json(path, value):
    aitatsuki_persona._write_json(path, value)


def scrub(text):
    """Only passwords and keys go (the whole line); addresses and phone numbers are blanked; everything else stays."""
    out = []
    for line in str(text or "").splitlines():
        if KEY.search(line):
            continue
        out.append(PHONE.sub("[phone]", EMAIL.sub("[email]", line)))
    return "\n".join(out).strip()


def _hash(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


# ---------- his words ----------

def _talks():
    out = []
    for path in glob.glob(os.path.join(aitatsuki_persona.DATA, "talks", "*.jsonl")):
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    if d.get("said"):
                        out.append((datetime.datetime.utcfromtimestamp(d.get("at") or 0).isoformat(), str(d["said"])))
        except OSError:
            pass
    return out


_cache = {"at": 0, "items": []}


def messages():
    """[(day, text, hash)] oldest first: his messages to Claude Code and to AI Tatsuki, each once, scrubbed.
    Reading every conversation takes seconds, so the list is kept for 5 minutes."""
    if time.time() - _cache["at"] < 300:
        return _cache["items"]
    old = aitatsuki_persona.MSG_MAX
    aitatsuki_persona.MSG_MAX = MSG_MAX
    try:
        items = aitatsuki_persona.my_messages()
    finally:
        aitatsuki_persona.MSG_MAX = old
    seen, out = set(), []
    for t, c in sorted(items + _talks()):
        c = scrub(c)
        h = _hash(c)
        if len(c) < 4 or h in seen:
            continue
        seen.add(h)
        out.append((t[:10], c, h))
    _cache.update(at=time.time(), items=out)
    return out


def state():
    return _read_json(_path("state.json"), {})


def pending():
    done = set(state().get("done") or [])
    return [m for m in messages() if m[2] not in done]


def entries():
    out = []
    try:
        with open(_path("entries.jsonl"), encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


# ---------- asking Claude ----------

READ_SYSTEM = """You help one person, Tatsuki, build private notes for looking back on himself. He asked for this himself.
You get short messages he typed (mostly to an AI assistant while working, some spoken), each with its day.
Pull out only what shows his inner side: worries and stress (worry), feelings (feeling), beliefs and values (belief),
thinking habits and patterns, such as rushing to build, perfectionism, avoiding, overplanning (habit), wishes and goals (wish),
and decisions about how he wants to live or work (decision).
Skip plain work instructions with nothing personal in them; most messages have none, and returning few entries is fine.
For each entry: day (YYYY-MM-DD from the message), kind, topic (2 to 6 Japanese words), text (one or two Japanese sentences,
written about him as 「自分は…」 from his point of view, only what the words show, no diagnosis), quote (his own words, under 60 characters, copied exactly).
Never include passwords or keys. Do not judge him."""

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["entries"], "properties": {"entries": {"type": "array", "items": {
    "type": "object", "additionalProperties": False, "required": ["day", "kind", "topic", "text", "quote"], "properties": {
        "day": {"type": "string"}, "kind": {"type": "string", "enum": list(KINDS)}, "topic": {"type": "string"},
        "text": {"type": "string"}, "quote": {"type": "string"}}}}}}

SYNTH_SYSTEM = """You write one private note for Tatsuki, who reads it to look back on himself, from entries pulled out of his own words over time.
Write in Japanese Markdown, warm and plain, no blame, no diagnosis, no medical words. Use 自分 for him. Exactly these sections:
# 心のノート
## いまの自分（3〜5行）
## 何度も出てくる悩み（それぞれ：いつ頃から・きっかけ・本人の言葉を短く1つ）
## 思考の癖（気づいたパターン。役に立っている面と、つまずく面の両方）
## 大事にしていること
## 気持ちの波（どんなときに上がり、どんなときに下がるか）
## 決めたこと・やりたいこと
## 自分に聞いてみたい問い（5つ）
Only what the entries show. Quote his words exactly when you quote. Newer entries matter more when they disagree with older ones."""


def _ask(system, user, schema=None, max_tokens=16000):
    import lifelog
    key = lifelog.api_key()
    if not key:
        raise MindError("No Anthropic API key on this Mac")
    cfg = {"effort": "medium"}
    if schema:
        cfg["format"] = {"type": "json_schema", "schema": schema}
    body = {"model": MODEL, "max_tokens": max_tokens, "system": system, "output_config": cfg,
            "messages": [{"role": "user", "content": user}]}
    req = urllib.request.Request(API, data=json.dumps(body).encode(), headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json", "user-agent": "tatsuki-desk"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        raise MindError(f"Claude is not available ({e.code})") from None
    except (OSError, ValueError):
        raise MindError("Couldn't reach Claude") from None
    if res.get("stop_reason") == "refusal":
        raise MindError("Claude declined this part")
    u = res.get("usage") or {}
    usd = ((u.get("input_tokens") or 0) * PRICE[0] + (u.get("output_tokens") or 0) * PRICE[1]) / 1e6
    text = "".join(b.get("text", "") for b in res.get("content") or [] if b.get("type") == "text").strip()
    return text, usd


def _parts(items):
    parts, cur, n = [], [], 0
    for day, text, h in items:
        line = f"[{day}] {text}"
        if cur and n + len(line) > PART:
            parts.append(cur)
            cur, n = [], 0
        cur.append((line, h, text))
        n += len(line)
    if cur:
        parts.append(cur)
    return parts


def keep(raw, part):
    """Entries Claude returned that hold together: a known kind, a real day, a quote found in his words."""
    words = "\n".join(t for _, _, t in part)
    days = {l[1:11] for l, _, _ in part}
    out = []
    for e in raw or []:
        if e.get("kind") not in KINDS or not str(e.get("text") or "").strip():
            continue
        q = str(e.get("quote") or "").strip()
        q = q if q and q in words else ""
        day = e.get("day") if e.get("day") in days else min(days)
        src = next((h for l, h, t in part if q and q in t), "")
        text = scrub(e["text"])[:300]
        if not text:
            continue
        out.append({"id": _hash(day + text), "day": day, "kind": e["kind"], "topic": str(e.get("topic") or "")[:40],
                    "text": text, "quote": scrub(q)[:80], "src": src})
    return out


def read(max_parts=1):
    """Read up to max_parts parts of unread messages; returns how many entries were added."""
    parts = _parts(pending())[:max_parts]
    added = 0
    for i, part in enumerate(parts):
        _job["step"] = f"Reading part {i + 1} of {len(parts)}"
        text, usd = _ask(READ_SYSTEM, "\n\n".join(l for l, _, _ in part), SCHEMA)
        try:
            raw = json.loads(text).get("entries")
        except ValueError:
            raise MindError("Claude's answer could not be read") from None
        new = keep(raw, part)
        with _lock:
            have = {e["id"] for e in entries()}
            os.makedirs(DATA, mode=0o700, exist_ok=True)
            with open(_path("entries.jsonl"), "a", encoding="utf-8") as f:
                for e in new:
                    if e["id"] not in have:
                        f.write(json.dumps(e, ensure_ascii=False) + "\n")
                        added += 1
            st = state()
            st["done"] = sorted(set(st.get("done") or []) | {h for _, h, _ in part})
            st["usd"] = round(float(st.get("usd") or 0) + usd, 4)
            runs = st.get("runs") or {}
            today = datetime.date.today().isoformat()
            runs = {d: n for d, n in runs.items() if d >= (datetime.date.today() - datetime.timedelta(days=14)).isoformat()}
            runs[today] = runs.get(today, 0) + 1
            st["runs"] = runs
            _write_json(_path("state.json"), st)
    return added


def synth():
    es = entries()
    if not es:
        raise MindError("No entries yet")
    _job["step"] = "Writing the note"
    lines = [f"[{e['day']}] ({e['kind']}) {e['topic']}: {e['text']}" + (f" 「{e['quote']}」" if e.get("quote") else "") for e in sorted(es, key=lambda e: e["day"])]
    body = "\n".join(lines)[-150000:]
    note, usd = _ask(SYNTH_SYSTEM, body, None, 12000)
    note = scrub(note)
    if not note:
        raise MindError("Claude's note was empty")
    with open(_path("mind.md"), "w", encoding="utf-8") as f:
        f.write(note)
    with _lock:
        st = state()
        st["synth"] = {"at": time.time(), "entries": len(es), "usd": round(usd, 4)}
        st["usd"] = round(float(st.get("usd") or 0) + usd, 4)
        _write_json(_path("state.json"), st)
    return note


def note():
    try:
        with open(_path("mind.md"), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


# ---------- finding what fits now ----------

def _grams(text):
    t = re.sub(r"\s+", "", str(text or "").lower())
    return {t[i:i + 2] for i in range(len(t) - 1)}


def search(words, n=6):
    """The entries closest to what he says now (shared two-letter pieces, newer ones a little first)."""
    q = _grams(words)
    if not q:
        return []
    scored = []
    for e in entries():
        g = _grams(e["topic"] + e["text"] + e.get("quote", ""))
        s = len(q & g) / (len(q) ** 0.5 * (len(g) or 1) ** 0.5)
        if s > 0.08:
            scored.append((s + (0.02 if e["day"] >= (datetime.date.today() - datetime.timedelta(days=30)).isoformat() else 0), e))
    return [e for _, e in sorted(scored, key=lambda x: -x[0])[:n]]


def context(words):
    """Text added to what he said: his own earlier words that fit, so AI Tatsuki can point back to them."""
    hits = search(words)
    if not hits:
        return ""
    return "（参考：君が前に言っていたこと。必要なときだけ使う）\n" + "\n".join(
        f"- {e['day']} {e['topic']}: {e['text']}" + (f"「{e['quote']}」" if e.get("quote") else "") for e in hits)


# ---------- running ----------

def _run(max_parts, then_synth):
    try:
        read(max_parts)
        st = state()
        if then_synth or len(entries()) - int((st.get("synth") or {}).get("entries") or 0) >= SYNTH_EVERY:
            synth()
    except MindError as e:
        _job["error"] = str(e)
    except Exception as e:  # noqa: BLE001 -- shown on the page
        _job["error"] = str(e)[:200]
    finally:
        _job.update(running=False, step="")


def start(max_parts=DAY_PARTS, then_synth=True):
    with _lock:
        if _job["running"]:
            return
        _job.update(running=True, error=None, step="Starting")
    threading.Thread(target=_run, args=(max_parts, then_synth), daemon=True).start()


def watch():
    """Every 30 minutes: read one part of new words if today's share is not used up (4747 only)."""
    time.sleep(120)
    while True:
        try:
            today = datetime.date.today().isoformat()
            if not _job["running"] and (state().get("runs") or {}).get(today, 0) < DAY_PARTS and pending():
                _job.update(running=True, error=None, step="Reading new words")
                _run(1, False)
        except Exception as e:  # noqa: BLE001
            print("aitatsuki_mind:", e, file=sys.stderr)
        time.sleep(1800)


def view():
    es = entries()
    st = state()
    counts = {k: 0 for k in KINDS}
    for e in es:
        counts[e["kind"]] = counts.get(e["kind"], 0) + 1
    p = pending()
    recent = sorted(es, key=lambda e: e["day"], reverse=True)
    return {"note": note(), "entries": len(es), "kinds": counts, "pending": len(p), "pendingChars": sum(len(m[1]) for m in p),
            "read": len(st.get("done") or []), "usd": st.get("usd", 0), "synth": st.get("synth"),
            "worries": [e for e in recent if e["kind"] == "worry"][:8], "habits": [e for e in recent if e["kind"] == "habit"][:8],
            "job": dict(_job)}


if __name__ == "__main__":
    cmd = sys.argv[1:2]
    if cmd == ["read"]:
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 1
        print("added", read(n), "pending", len(pending()))
    elif cmd == ["synth"]:
        print(synth())
    elif cmd == ["search"]:
        print(json.dumps(search(" ".join(sys.argv[2:])), ensure_ascii=False, indent=1))
    elif cmd == ["status"]:
        v = view()
        v.pop("note")
        print(json.dumps(v, ensure_ascii=False, indent=1)[:3000])
    else:
        print(__doc__)
