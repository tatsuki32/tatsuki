"""Reader: look a word up yourself (2026-12-10).

The box at the top of the Reader's side panel. Whatever is typed: a misspelled word (kafe), a Japanese reading
(サルートン), a Japanese word (ありがとう), English, or a question ("how do you say I'm hungry"). Claude Haiku answers with
the 1-5 words or phrases that are most likely meant, in the language asked for, each with its reading, its meaning in
Japanese and English, and one short example. Only the typed words and the language names are sent: nothing from the book.

POST /api/reader/search {q, lang, to}   lang = the language being learned; to = the language of the answer words
"""
import http.client
import json
import urllib.error
import urllib.request

import cards
import lifelog

SYSTEM = """You help a language learner whose first language is Japanese and who also reads English.
The learner types something they want to find in or say in a language. It may be: a word in that language spelled wrong
or without accents (Esperanto "cxiam", "ciam" -> ĉiam); how it sounds written in katakana (サルートン -> saluton); a Japanese
or English word or phrase they want in that language; or a question in natural words ("お腹すいたって何て言う?").
Give the words or short phrases they most likely mean, best first, in the TARGET language only, spelled correctly with
all accents. 1 to 5 items; 1 when it is clear. For each:
- term: the word or phrase written in the TARGET language (dictionary form for a single word). When the typed text is in
  another language, term is its translation into the TARGET language (typed "dankon", TARGET Japanese -> ありがとう).
- reading: how it sounds, in katakana for a Japanese reader. For a Japanese term, its hiragana reading.
- meaning_ja: its meaning in natural, short Japanese. meaning_en: its meaning in plain, short English.
- pos: part of speech in one English word.
- example: one short, natural sentence in the target language using it. example_ja: that sentence in Japanese.
- note: under 60 Japanese characters, only when useful (a difference between the items, a common mistake). Else empty.
Also give `understood`: in short Japanese, what you took the request to be.
Never invent words that do not exist in the target language."""

ITEM = {"type": "object", "properties": {k: {"type": "string"} for k in
        ("term", "reading", "meaning_ja", "meaning_en", "pos", "example", "example_ja", "note")},
        "required": ["term", "reading", "meaning_ja", "meaning_en", "pos", "example", "example_ja", "note"], "additionalProperties": False}
SCHEMA = {"type": "object", "properties": {"understood": {"type": "string"}, "items": {"type": "array", "items": ITEM}},
          "required": ["understood", "items"], "additionalProperties": False}
Q_MAX = 200


def search(rec, key=None, opener=None, timeout=30):
    q = " ".join(str(rec.get("q") or "").split())[:Q_MAX]
    if not q:
        return 400, {"error": "Type a word or a question"}
    lang = str(rec.get("lang") or "en")[:8]
    to = str(rec.get("to") or lang)[:8]
    key = key or lifelog.api_key()
    if not key:
        return 503, {"error": "No Anthropic API key is registered"}
    name = lambda c: cards.LANG_NAMES.get(c, c)
    text = f"Language being learned: {name(lang)}\nTARGET language of the answer words: {name(to)}\nTyped: {q}"
    body = {"model": cards.MODEL, "max_tokens": 1500, "system": SYSTEM,
            "output_config": {"format": {"type": "json_schema", "schema": SCHEMA}},
            "messages": [{"role": "user", "content": text}]}
    req = urllib.request.Request(cards.API, data=json.dumps(body).encode(), headers={
        "x-api-key": key, "anthropic-version": cards.API_VERSION, "content-type": "application/json", "user-agent": "tatsuki-desk"})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=timeout) as r:
            res = json.load(r)
        out = json.loads(next(b.get("text") for b in res.get("content", []) if b.get("type") == "text"))
    except urllib.error.HTTPError as e:
        return 502, {"error": f"Claude could not answer now ({e.code})"}
    except (http.client.HTTPException, OSError, ValueError, StopIteration, TypeError):
        return 502, {"error": "Claude could not answer now. Try again in a moment"}
    items = []
    for it in (out.get("items") or [])[:5]:
        if isinstance(it, dict) and str(it.get("term") or "").strip():
            items.append({k: " ".join(str(it.get(k) or "").split())[:300] for k in ITEM["properties"]})
    return 200, {"q": q, "lang": lang, "to": to, "understood": " ".join(str(out.get("understood") or "").split())[:200], "items": items}
