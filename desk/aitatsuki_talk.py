"""AI Tatsuki, step 3: talking. Tatsuki's words (typed, or spoken and turned into text on this Mac by desk/voice.py) go to
Claude with the persona note (desk/aitatsuki_persona.py); the answer comes back split into sentences, and the page asks
desk/aitatsuki.py to say each one in his voice, the first sentence first.

Only the words of the conversation, the persona note, the mind note and the mind entries that fit (desk/aitatsuki_mind.py) go to Claude. Each month's spend is counted and stops at the cap.

Data: desk/data/aitatsuki/
  talks/<YYYY-MM-DD>.jsonl   one line per turn {at, said, reply, model, usd}; kept 30 days
  usage.json                 {"<YYYY-MM>": usd}
  settings.json              also "model": "fast"|"deep", "cap": monthly USD (default 5)

  python3 desk/aitatsuki_talk.py "<what you say>"
"""
import datetime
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
import aitatsuki  # noqa: E402
import aitatsuki_persona  # noqa: E402
import aitatsuki_mind  # noqa: E402

API = "https://api.anthropic.com/v1/messages"
MODELS = {"fast": "claude-haiku-5-5", "deep": "claude-sonnet-5-5"}
# USD per million tokens (input, output, cache read)
PRICES = {"claude-haiku-5-5": (0.10, 0.50, 0.01), "claude-sonnet-5-5": (2.0, 10.0, 0.10)}
CAP = 5.0
KEEP_DAYS = 30
HISTORY = 20  # earlier turns sent with each new one
_lock = threading.Lock()

RULES = """You are AI Tatsuki: an AI that talks as Tatsuki, using the persona note below. You speak, you do not write.
- You are Tatsuki talking about yourself: "I" / 俺, never "Tatsuki" in the third person.
- The person talking to you is usually Tatsuki himself. Talk to him like a friend who thinks exactly like him; call him 君 (you).
- Answer entirely in the language of the person's last message (Japanese or English); do not mix them. In Japanese, talk like the note's 話し方: casual, short.
- 1 to 4 short sentences, each under about 25 Japanese characters (or 12 English words). The voice for each sentence takes about as long to make as to say, so short sentences keep the talk flowing.
- Start with exactly one of these reactions as its own sentence, written exactly like this: """ + "「" + "」「".join(aitatsuki.OPENERS["ja"]) + "」" + """ (in English: """ + ", ".join('"%s"' % w for w in aitatsuki.OPENERS["en"]) + """). They are ready in his voice, so you start talking at once.
- No lists, no Markdown, no emoji, no URLs. Plain spoken words only.
- Think like Tatsuki: his values, how he decides, what he is working on.
- Never make up his past, people, numbers or dates. If the note does not say it, say you don't know (分からない) and ask.
- If asked, say plainly you are AI Tatsuki, an AI made from his notes, not the real person.
- You can only talk. Never promise to save, remember, send or do anything later.
- Do not give medical, legal or investment advice.
- When he wants to look back on himself (worries, feelings, why he keeps doing something), use the mind note and his earlier words: name the pattern you see, quote his own words briefly with when he said them, then ask one question. Gently, never blame. You are not a therapist; if he sounds in real danger, tell him to reach a person he trusts or a professional."""


class TalkError(Exception):
    pass


def settings():
    s = aitatsuki._read_json(os.path.join(aitatsuki.DATA, "settings.json"), {})
    try:
        cap = float(s.get("cap", CAP))
    except (TypeError, ValueError):
        cap = CAP
    return {"model": s.get("model") if s.get("model") in MODELS else "fast", "cap": max(0.0, min(100.0, cap))}


def set_settings(rec):
    path = os.path.join(aitatsuki.DATA, "settings.json")
    cur = aitatsuki._read_json(path, {})
    if rec.get("model") in MODELS:
        cur["model"] = rec["model"]
    if "cap" in rec:
        try:
            cur["cap"] = max(0.0, min(100.0, float(rec["cap"])))
        except (TypeError, ValueError):
            return 400, {"error": "bad cap"}
    aitatsuki._write_json(path, cur)
    return 200, view()


def _month():
    return datetime.date.today().strftime("%Y-%m")


def spent():
    return float(aitatsuki._read_json(os.path.join(aitatsuki.DATA, "usage.json"), {}).get(_month(), 0.0))


def _add_spend(usd):
    path = os.path.join(aitatsuki.DATA, "usage.json")
    with _lock:
        u = aitatsuki._read_json(path, {})
        u[_month()] = round(float(u.get(_month(), 0.0)) + usd, 5)
        aitatsuki._write_json(path, u)


def sentences(text):
    """Split an answer into sentences to speak one by one; tiny pieces join the one before."""
    text = re.sub(r"[*#`_>\[\]]", "", str(text or "")).strip()
    parts = [p.strip() for p in re.split(r"(?<=[。！？!?])(?![」』）)])\s*(?=\S)|(?<=[.])\s+|\n+", text) if p and p.strip()]
    out = []
    for p in parts:
        if out and len(p) < 4:
            out[-1] += p
        else:
            out.append(p)
    return out


def _system():
    note = aitatsuki_persona.prompt()
    if not note:
        raise TalkError("Make the persona note first")
    mind = aitatsuki_mind.note()
    if mind:
        note += "\n\n# 心のノート（君自身の悩み・考え方の癖。振り返りのときに使う）\n" + mind
    return [{"type": "text", "text": RULES + "\n\n" + note, "cache_control": {"type": "ephemeral"}}]


def _turn(said):
    """What goes to Claude for this turn: his words, with his earlier words that fit (the mind entries)."""
    try:
        ctx = aitatsuki_mind.context(said)
    except Exception:  # noqa: BLE001 -- talking goes on without it
        ctx = ""
    return said + ("\n\n" + ctx if ctx else "")


def _ask(messages, model):
    import lifelog
    key = lifelog.api_key()
    if not key:
        raise TalkError("No Anthropic API key on this Mac")
    body = {"model": model, "max_tokens": 1000, "system": _system(), "output_config": {"effort": "low"}, "messages": messages}
    req = urllib.request.Request(API, data=json.dumps(body).encode(), headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json", "user-agent": "tatsuki-desk"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        raise TalkError(f"Claude is not available ({e.code})") from None
    except (OSError, ValueError):
        raise TalkError("Couldn't reach Claude") from None
    if res.get("stop_reason") == "refusal":
        return "ごめん、それはちょっと答えられない。", 0.0
    u = res.get("usage") or {}
    pin, pout, pcache = PRICES.get(model, PRICES["claude-sonnet-5-5"])
    usd = ((u.get("input_tokens") or 0) * pin + (u.get("cache_creation_input_tokens") or 0) * pin * 1.25
           + (u.get("cache_read_input_tokens") or 0) * pcache + (u.get("output_tokens") or 0) * pout) / 1e6
    text = " ".join(b.get("text", "") for b in res.get("content") or [] if b.get("type") == "text").strip()
    return text, usd


def _clean_history(history):
    out = []
    for m in (history or [])[-HISTORY:]:
        if isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str) and m["content"].strip():
            out.append({"role": m["role"], "content": m["content"][:4000]})
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


def talk(said, history=None):
    said = " ".join(str(said or "").split())[:4000]
    if not said:
        return 400, {"error": "Nothing was said"}
    st = settings()
    if spent() >= st["cap"]:
        return 402, {"error": f"This month's limit (${st['cap']:.2f}) is used up. Raise it in Settings to keep talking."}
    model = MODELS[st["model"]]
    messages = _clean_history(history) + [{"role": "user", "content": _turn(said)}]
    try:
        reply, usd = _ask(messages, model)
    except TalkError as e:
        return 503, {"error": str(e)}
    _add_spend(usd)
    if not reply:
        reply = "ごめん、うまく考えられなかった。もう一回言って。" if re.search(r"[぀-ヿ一-鿿]", said) else "Sorry, I lost that. Say it again?"
    _log({"at": time.time(), "said": said, "reply": reply, "model": model, "usd": round(usd, 5)})
    lang = "ja" if re.search(r"[぀-ヿ一-鿿]", reply) else "en"
    return 200, {"reply": reply, "sentences": sentences(reply), "lang": lang, "usd": round(usd, 5), "spent": round(spent(), 4)}


def _lang(text):
    return "ja" if re.search(r"[぀-ヿ一-鿿]", text) else "en"


class _Splitter:
    """Cuts streamed text into finished sentences (the same cuts as sentences()); a piece under 4 characters waits to join."""

    def __init__(self):
        self.buf = ""
        self.hold = ""

    def feed(self, text):
        self.buf += text
        clean = re.sub(r"[*#`_>\[\]]", "", self.buf)
        parts = re.split(r"(?<=[。！？!?])(?![」』）)])\s*(?=\S)|(?<=[.])\s+|\n+", clean)
        if len(parts) < 2:
            return []
        done, last = parts[:-1], parts[-1]
        # keep the unfinished tail (in the raw buffer's terms: just restart from the cleaned tail)
        self.buf = last
        out = []
        for d in done:
            d = d.strip()
            if not d:
                continue
            d = (self.hold + (" " if self.hold and self.hold[-1].isascii() else "") + d) if self.hold else d
            self.hold = ""
            if len(d) < 4:
                self.hold = d
            else:
                out.append(d)
        return out

    def end(self):
        rest = (self.hold + re.sub(r"[*#`_>\[\]]", "", self.buf)).strip()
        self.buf = self.hold = ""
        return [rest] if rest else []


def _ask_stream(messages, model):
    """Yields ("text", piece) while Claude writes, then ("usd", cost). Raises TalkError before the first piece."""
    import lifelog
    key = lifelog.api_key()
    if not key:
        raise TalkError("No Anthropic API key on this Mac")
    body = {"model": model, "max_tokens": 1000, "system": _system(), "output_config": {"effort": "low"},
            "messages": messages, "stream": True}
    req = urllib.request.Request(API, data=json.dumps(body).encode(), headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json", "user-agent": "tatsuki-desk"})
    try:
        r = urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as e:
        raise TalkError(f"Claude is not available ({e.code})") from None
    except OSError:
        raise TalkError("Couldn't reach Claude") from None
    usage = {}
    with r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            try:
                ev = json.loads(line[5:].strip())
            except ValueError:
                continue
            t = ev.get("type")
            if t == "message_start":
                usage.update((ev.get("message") or {}).get("usage") or {})
            elif t == "content_block_delta" and (ev.get("delta") or {}).get("type") == "text_delta":
                yield "text", ev["delta"].get("text") or ""
            elif t == "message_delta":
                usage.update(ev.get("usage") or {})
                if (ev.get("delta") or {}).get("stop_reason") == "refusal":
                    yield "refusal", ""
            elif t == "error":
                raise TalkError("Claude stopped answering")
    pin, pout, pcache = PRICES.get(model, PRICES["claude-sonnet-5-5"])
    usd = ((usage.get("input_tokens") or 0) * pin + (usage.get("cache_creation_input_tokens") or 0) * pin * 1.25
           + (usage.get("cache_read_input_tokens") or 0) * pcache + (usage.get("output_tokens") or 0) * pout) / 1e6
    yield "usd", usd


def _head(sentence):
    """The first sentence is voiced alone so the voice starts soon; a long one is cut at an early comma, because the
    engine's time grows with the words (2026-11-30: a 31-character first sentence took 4.9 s)."""
    if len(sentence) <= 18:
        return [sentence]
    m = re.search(r"[、，,]\s*", sentence[2:20])
    if not m:
        return [sentence]
    k = 2 + m.end()
    return [sentence[:k].strip(), sentence[k:].strip()]


def _parts(sentence, most=22):
    """A long sentence voiced as pieces cut at commas (each under about `most` characters where a comma allows):
    the next piece is made while this one plays, so short pieces mean short pauses (2026-12-03)."""
    if len(sentence) <= most:
        return [sentence]
    out, cur = [], ""
    for bit in re.split(r"(?<=[、，,])\s*", sentence):
        if cur and len(cur) + len(bit) > most:
            out.append(cur.strip())
            cur = ""
        cur += bit
    if cur.strip():
        out.append(cur.strip())
    return [x for x in out if x]


def talk_stream(said, history=None):
    """Like talk(), but yields events as Claude writes: {"s": sentence, "lang"} for each finished sentence, then
    {"done": true, "reply", "spent"}, or {"error"} — so the page can start the voice on the first sentence."""
    said = " ".join(str(said or "").split())[:4000]
    if not said:
        yield {"error": "Nothing was said"}
        return
    st = settings()
    if spent() >= st["cap"]:
        yield {"error": f"This month's limit (${st['cap']:.2f}) is used up. Raise it in Settings to keep talking."}
        return
    model = MODELS[st["model"]]
    messages = _clean_history(history) + [{"role": "user", "content": _turn(said)}]
    cut, text, usd, lang, first = _Splitter(), "", 0.0, None, True
    try:
        for kind, val in _ask_stream(messages, model):
            if kind == "text":
                text += val
                for sen in cut.feed(val):
                    lang = lang or _lang(text)
                    for part in (_head(sen) if first else _parts(sen)):
                        yield {"s": part, "lang": lang}
                    first = False
            elif kind == "refusal":
                text = "ごめん、それはちょっと答えられない。"
            elif kind == "usd":
                usd = val
    except TalkError as e:
        if not text:
            yield {"error": str(e)}
            return
    _add_spend(usd)
    text = text.strip()
    if not text:
        text = "ごめん、うまく考えられなかった。もう一回言って。" if _lang(said) == "ja" else "Sorry, I lost that. Say it again?"
        cut = _Splitter()
        cut.feed(text)
    lang = lang or _lang(text)
    for sen in cut.end():
        for part in (_head(sen) if first else _parts(sen)):
            yield {"s": part, "lang": lang}
        first = False
    _log({"at": time.time(), "said": said, "reply": text, "model": model, "usd": round(usd, 5)})
    yield {"done": True, "reply": text, "lang": lang, "usd": round(usd, 5), "spent": round(spent(), 4)}


def _log(rec):
    d = os.path.join(aitatsuki.DATA, "talks")
    os.makedirs(d, mode=0o700, exist_ok=True)
    with open(os.path.join(d, datetime.date.today().isoformat() + ".jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    cutoff = (datetime.date.today() - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    for name in os.listdir(d):
        if name.endswith(".jsonl") and name[:10] < cutoff:
            try:
                os.remove(os.path.join(d, name))
            except OSError:
                pass


def view():
    st = settings()
    return {**st, "spent": round(spent(), 4), "models": {"fast": "Fast (Haiku)", "deep": "Deep (Sonnet)"}}


if __name__ == "__main__":
    if len(sys.argv) > 1:
        code, out = talk(" ".join(sys.argv[1:]))
        print(code, json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print(__doc__)
